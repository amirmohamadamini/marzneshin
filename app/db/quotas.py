"""Quota mutations share the caller's transaction with user and owner edits."""

from datetime import datetime, timezone
from typing import NamedTuple

from sqlalchemy import case, func, select, update

from .models import Admin, AdminQuota, User

_HALF = 2**32


class QuotaError(ValueError):
    """Stable reason code for rejected admin or user changes."""


class _Usage(NamedTuple):
    count: int = 0
    reserved: int = 0
    unlimited: int = 0


def _usage(db, ids, *, lock=False):
    if not ids:
        return {}
    remaining = User.data_limit - func.coalesce(User.used_traffic, 0)
    unspent = case((remaining > 0, remaining), else_=0)
    # SQLite cannot add up integers beyond 64 bits. Sum two halves instead.
    low = unspent % _HALF
    query = (
        select(
            User.admin_id,
            func.count(),
            func.sum((unspent - low) // _HALF),
            func.sum(low),
            func.count(case((User.data_limit.is_(None), 1))),
        )
        .where(User.admin_id.in_(ids), User.removed.is_(False))
        .group_by(User.admin_id)
    )
    # A previous authentication read may have opened a repeatable-read
    # snapshot. Use a current read after taking the owner lock on InnoDB.
    if lock and db.get_bind().dialect.name in ("mysql", "mariadb"):
        query = query.with_for_update()
    return {
        owner: _Usage(count, int(high) * _HALF + int(low), unlimited)
        for owner, count, high, low, unlimited in db.execute(query)
    }


def _status(q, count, reserved, now):
    if q.expires_at is not None and q.expires_at <= now:
        return "expired"
    if q.traffic_limit is not None and q.used_traffic >= q.traffic_limit:
        return "limited"
    budget = q.used_traffic + reserved
    if (q.user_limit is not None and count >= q.user_limit) or (
        q.traffic_limit is not None and budget >= q.traffic_limit
    ):
        return "capacity"
    if (
        q.traffic_limit is not None
        and budget * 100 >= q.traffic_limit * q.warning_percent
    ):
        return "warning"
    return "active"


def summaries(db, admins):
    owners = {
        admin.id: None if admin.is_sudo else admin.quota for admin in admins
    }
    usage = _usage(db, [key for key, q in owners.items() if q is not None])
    now = datetime.utcnow()
    result = {}
    for key, q in owners.items():
        if q is None:
            result[key] = None
            continue
        stats = usage.get(key, _Usage())
        reserved = stats.reserved if q.mode == "allocated" else 0
        result[key] = dict(
            mode=q.mode,
            traffic_limit=q.traffic_limit,
            user_limit=q.user_limit,
            expires_at=(
                q.expires_at.replace(tzinfo=timezone.utc)
                if q.expires_at
                else None
            ),
            monthly=q.monthly,
            warning_percent=q.warning_percent,
            used_traffic=q.used_traffic,
            reserved_traffic=reserved,
            user_count=stats.count,
            status=_status(q, stats.count, reserved, now),
        )
    return result


def summary(db, admin):
    return summaries(db, [admin])[admin.id]


def _lock(db, admin_id):
    # SQLite ignores FOR UPDATE, so acquire its writer lock before counting.
    if db.get_bind().dialect.name == "sqlite":
        db.execute(
            update(Admin.__table__)
            .where(Admin.id == admin_id)
            .values(id=Admin.id)
        )
    sudo = db.execute(
        select(Admin.is_sudo).where(Admin.id == admin_id).with_for_update()
    ).scalar_one()
    q = db.scalar(
        select(AdminQuota)
        .where(AdminQuota.admin_id == admin_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return sudo, q


def _clear(q, now):
    q.used_traffic = 0
    q.last_notified = False
    q.reset_at = now


def reset_monthly(db, now=None):
    now = now or datetime.utcnow()
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    rows = db.scalars(
        select(AdminQuota)
        .where(AdminQuota.monthly.is_(True), AdminQuota.reset_at < start)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    changed = False
    for q in rows:
        _clear(q, start)
        changed = True
    db.flush()
    return changed


def reset(db, admin):
    sudo, q = _lock(db, admin.id)
    if sudo:
        raise QuotaError("quota_sudo")
    if q is None:
        raise QuotaError("quota_missing")
    _clear(q, datetime.utcnow())
    db.flush()
    return q


def configure(db, admin, settings):
    sudo, q = _lock(db, admin.id)
    if sudo:
        raise QuotaError("quota_sudo")
    mode = settings["mode"]
    limit = settings.get("traffic_limit")
    if mode not in ("actual", "allocated"):
        raise QuotaError("quota_invalid_mode")
    reserved = 0
    if mode == "allocated":
        if not limit:
            raise QuotaError("quota_allocation_limit_required")
        stats = _usage(db, [admin.id], lock=True).get(admin.id, _Usage())
        reserved = stats.reserved
        if stats.unlimited:
            raise QuotaError("quota_unlimited_user")
        if (q.used_traffic if q else 0) + reserved > limit:
            raise QuotaError("quota_allocation_exceeded")
    if q is None:
        q = AdminQuota(admin_id=admin.id)
    admin.quota = q
    q.mode = mode
    q.traffic_limit = limit
    q.user_limit = settings.get("user_limit")
    q.monthly = settings.get("monthly", False)
    q.warning_percent = settings.get("warning_percent", 80)
    expiry = settings.get("expires_at")
    if expiry and expiry.tzinfo:
        expiry = expiry.astimezone(timezone.utc).replace(tzinfo=None)
    q.expires_at = expiry
    if (
        not limit
        or ((q.used_traffic or 0) + reserved) * 100 < limit * q.warning_percent
    ):
        q.last_notified = False
    db.flush()
    return q


def before_change(db, admin_id):
    """Lock the receiving owner before creating, transferring or editing a user."""
    if admin_id is None:
        return None
    sudo, q = _lock(db, admin_id)
    if sudo or q is None:
        return None
    return q, _usage(db, [admin_id], lock=True).get(admin_id, _Usage())


def after_change(db, token):
    """Enforce increases only, so an over-limit account can reduce its usage."""
    if token is None:
        return
    q, previous = token
    db.flush()
    current = _usage(db, [q.admin_id], lock=True).get(q.admin_id, _Usage())
    added = current.count > previous.count
    increased = q.mode == "allocated" and current.reserved > previous.reserved
    if added or increased:
        if q.expires_at is not None and q.expires_at <= datetime.utcnow():
            raise QuotaError("quota_expired")
        if q.traffic_limit is not None and q.used_traffic >= q.traffic_limit:
            raise QuotaError("quota_traffic_limit")
    if added and q.user_limit is not None and current.count > q.user_limit:
        raise QuotaError("quota_user_limit")
    if q.mode == "allocated":
        if current.unlimited > previous.unlimited:
            raise QuotaError("quota_unlimited_user")
        if increased and q.used_traffic + current.reserved > q.traffic_limit:
            raise QuotaError("quota_allocation_exceeded")
