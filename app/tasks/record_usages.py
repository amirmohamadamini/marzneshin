import asyncio
import logging
from collections import defaultdict
from datetime import datetime, timedelta
from itertools import batched
from uuid import uuid4

from sqlalchemy.exc import (
    OperationalError,
    IntegrityError,
    TimeoutError as PoolTimeout,
)
from sqlalchemy import case, delete, and_, select, insert, update, bindparam

from sqlalchemy.orm.exc import StaleDataError

from app import marznode
from app.db import GetDB
from app.db.models import (
    Admin,
    AdminQuota,
    Inbound,
    Node,
    NodeUsage,
    NodeUserUsage,
    PendingUsage,
    Service,
    User,
)
from app.db.quotas import reset_monthly
from app.marznode import MarzNodeBase
from app.tasks.data_usage_percent_reached import (
    usage_notifications,
    send_notifications,
)

logger = logging.getLogger(__name__)

# The most bytes that one reply of a node, by default every 30 seconds, may hold
# for one user and for all of them. This keeps the counters from overflowing. It
# does not stop a hostile node from charging the users it serves.
MAX_USER_SAMPLE = 2**47
MAX_NODE_SAMPLE = 2**50


def _plausible(node_id, samples):
    """Drop values that no user can have caused. They would block accounts
    and can overflow the counters."""
    kept = [s for s in samples if 0 <= s["value"] <= MAX_USER_SAMPLE]
    if len(kept) != len(samples):
        logger.error(
            "Node %s reported impossible traffic for %s users; ignored",
            node_id,
            len(samples) - len(kept),
        )
    return kept


def _served_users(db, node_id, samples, now):
    """Drop samples of unknown users and of users the node never served."""
    ids = {sample["uid"] for sample in samples}
    known = set()
    for batch in batched(ids, 900):
        known.update(
            db.scalars(
                select(User.id)
                .join(User.services)
                .join(Service.inbounds)
                .where(User.id.in_(batch), Inbound.node_id == node_id)
                .distinct()
            )
        )
    # The last traffic of a user can arrive after the node was taken away.
    for batch in batched(ids - known, 900):
        known.update(
            db.scalars(
                select(NodeUserUsage.user_id)
                .join(User, User.id == NodeUserUsage.user_id)
                .where(
                    NodeUserUsage.created_at >= now - timedelta(days=1),
                    NodeUserUsage.node_id == node_id,
                    NodeUserUsage.user_id.in_(batch),
                )
                .distinct()
            )
        )
    if ids - known:
        logger.warning(
            "Node %s reported traffic for %s users it does not serve; ignored",
            node_id,
            len(ids - known),
        )
    return [sample for sample in samples if sample["uid"] in known]


def record_user_usage_logs(db, params, node_id, created_at):
    # make user usage row if it doesn't exist
    select_stmt = select(NodeUserUsage.user_id).where(
        and_(
            NodeUserUsage.node_id == node_id,
            NodeUserUsage.created_at == created_at,
        )
    )
    existing_ids = set(db.scalars(select_stmt))
    uids_to_insert = {usage["uid"] for usage in params} - existing_ids

    if uids_to_insert:
        stmt = insert(NodeUserUsage).values(
            user_id=bindparam("uid"),
            created_at=created_at,
            node_id=node_id,
            used_traffic=0,
        )
        db.execute(stmt, [{"uid": uid} for uid in uids_to_insert])

    # record
    stmt = (
        update(NodeUserUsage)
        .values(used_traffic=NodeUserUsage.used_traffic + bindparam("value"))
        .where(
            and_(
                NodeUserUsage.user_id == bindparam("uid"),
                NodeUserUsage.node_id == node_id,
                NodeUserUsage.created_at == created_at,
            )
        )
    )
    db.connection().execute(
        stmt,
        params,
        execution_options={"synchronize_session": None},
    )


def record_node_stats(db, node_id, usage, created_at):
    # make node usage row if doesn't exist
    select_stmt = select(NodeUsage.node_id).where(
        and_(
            NodeUsage.node_id == node_id,
            NodeUsage.created_at == created_at,
        )
    )
    notfound = db.execute(select_stmt).first() is None
    if notfound:
        stmt = insert(NodeUsage).values(
            created_at=created_at, node_id=node_id, uplink=0, downlink=0
        )
        db.execute(stmt)

    # record
    stmt = (
        update(NodeUsage)
        .values(
            downlink=NodeUsage.downlink + usage,
        )
        .where(
            and_(
                NodeUsage.node_id == node_id,
                NodeUsage.created_at == created_at,
            )
        )
    )

    db.execute(stmt)


def _capture_quota_owners(db, samples):
    # Snapshot ownership in the durable reply. Later transfers or deletions
    # cannot move already reported traffic to another admin.
    if db.scalar(select(AdminQuota.admin_id).limit(1)) is None:
        return
    owners = {}
    for ids in batched({sample["uid"] for sample in samples}, 900):
        rows = db.execute(
            select(User.id, User.admin_id)
            .join(AdminQuota, AdminQuota.admin_id == User.admin_id)
            .join(Admin, Admin.id == User.admin_id)
            .where(User.id.in_(ids), Admin.is_sudo.is_(False))
        )
        owners.update(rows.all())
    for sample in samples:
        if sample["uid"] in owners:
            sample["admin_id"] = owners[sample["uid"]]


def _samples(usage):
    return [{"uid": uid, "value": value} for uid, value in usage.items()]


async def get_users_stats(
    node_id: int, node: MarzNodeBase, recorded_at=None
) -> PendingUsage | None:
    try:
        stats = await asyncio.wait_for(node.fetch_users_stats(), 10)
    except Exception as exc:
        logger.warning(
            "Traffic poll failed for node %s (%s)", node_id, type(exc).__name__
        )
        return None

    # One sample per user, so that many small values cannot pass the limits.
    raw_usage = defaultdict(int)
    values = defaultdict(int)
    for stat in stats:
        if stat.usage:
            raw_usage[stat.uid] += stat.usage
            values[stat.uid] += int(stat.usage * node.usage_coefficient)
    raw_usage = _plausible(node_id, _samples(raw_usage))
    accepted = {sample["uid"] for sample in raw_usage}
    params = _plausible(
        node_id,
        [s for s in _samples(values) if s["uid"] in accepted],
    )
    raw = sum(sample["value"] for sample in raw_usage)
    if not params:
        return None
    if raw > MAX_NODE_SAMPLE:
        logger.error("Node %s reported impossible traffic; ignored", node_id)
        return None
    batch = PendingUsage(
        node_id=node_id,
        token=uuid4().hex,
        recorded_at=recorded_at or datetime.utcnow(),
        raw=raw,
        samples=params,
    )

    # Store each reply immediately, without waiting for slower nodes.
    captured = False

    def stage(db):
        nonlocal captured
        if not captured:
            params[:] = _served_users(db, node_id, params, batch.recorded_at)
            _capture_quota_owners(db, params)
            captured = True
        db.add(batch)
        db.flush()
        db.expunge(batch)

    await _transaction(stage)
    return batch


async def _transaction(write):
    """Retry only writes known to have rolled back, never a failed commit."""
    for attempt in range(2):
        with GetDB() as db:
            try:
                result = write(db)
            except (OperationalError, PoolTimeout):
                db.rollback()
                if attempt:
                    raise
                logger.warning("Retrying rolled-back traffic write")
            else:
                if not db.in_transaction():
                    return result
                try:
                    db.commit()
                except Exception:
                    logger.error("Traffic commit unconfirmed; skipping replay")
                    raise
                return result
        await asyncio.sleep(0.25)


async def drain_pending_usage() -> set[int]:
    """Return nodes whose saved sample still prevents a fresh poll."""
    with GetDB() as db:
        pending = list(
            db.scalars(select(PendingUsage).order_by(PendingUsage.recorded_at))
        )
        db.expunge_all()
    blocked = set()
    for batch in pending:
        if not await _recover(batch, batch.recorded_at):
            logger.error(
                "Cannot apply pending traffic for node %s", batch.node_id
            )
            blocked.add(batch.node_id)
    return blocked


async def record_user_usages():
    blocked = await drain_pending_usage()
    # Use one cutoff for quota resets and the hourly bucket across this poll.
    now = datetime.utcnow()
    results = await asyncio.gather(
        *(
            get_users_stats(key, node, now)
            for key, node in marznode.nodes.items()
            if key not in blocked
        ),
        return_exceptions=True,
    )
    batches = [item for item in results if isinstance(item, PendingUsage)]
    if batches and not await _save_usage(batches, now):
        for batch in batches:
            if not await _recover(batch, now):
                logger.error("Traffic pending for node %s", batch.node_id)

    # Propagate staging errors only after accounting for the healthy replies.
    for result in results:
        if isinstance(result, BaseException):
            raise result


def _write_usage(db, batches, now, recover):
    hour = now.replace(minute=0, second=0, microsecond=0)
    totals = defaultdict(int)
    admin_totals = defaultdict(int)
    for batch in batches:
        node_id = batch.node_id
        # Also for samples that an older version saved unchecked.
        params = _plausible(node_id, batch.samples)
        raw = batch.raw if 0 <= batch.raw <= MAX_NODE_SAMPLE else 0
        # The delete and increments commit together. A stale worker cannot
        # claim a newer sample from the same node or apply this one twice.
        claimed = db.execute(
            delete(PendingUsage).where(
                PendingUsage.node_id == node_id,
                PendingUsage.token == batch.token,
            )
        )
        if not claimed.rowcount:
            continue
        # Both modes charge consumption once. Allocated quotas additionally
        # reserve the unspent part of each user's allowance at read time.
        for sample in params:
            if "admin_id" in sample:
                admin_totals[sample["admin_id"]] += sample["value"]
        node_exists = True
        if recover:
            node_exists = (
                db.scalar(select(Node.id).where(Node.id == node_id))
                is not None
            )
            if not node_exists:
                logger.warning(
                    "Preserving user traffic for missing node %s", node_id
                )
            ids = {p["uid"] for p in params}
            existing = set()
            for group in batched(ids, 900):
                existing.update(
                    db.scalars(select(User.id).where(User.id.in_(group)))
                )
            if len(existing) != len(ids):
                logger.warning(
                    "Node %s reported %s missing users",
                    node_id,
                    len(ids) - len(existing),
                )
                params = [p for p in params if p["uid"] in existing]

        if node_exists:
            record_node_stats(db, node_id, raw, hour)
            if params:
                record_user_usage_logs(db, params, node_id, hour)
        for param in params:
            totals[param["uid"]] += param["value"]

    if admin_totals:
        # A previous month's pending batch only affects lifetime consumption.
        reset_monthly(db, datetime.utcnow())
        stmt = (
            update(AdminQuota)
            .where(
                AdminQuota.admin_id == bindparam("owner"),
                AdminQuota.admin_id.in_(
                    select(Admin.id).where(Admin.is_sudo.is_(False))
                ),
            )
            .values(
                used_traffic=case(
                    (AdminQuota.reset_at > now, AdminQuota.used_traffic),
                    else_=AdminQuota.used_traffic + bindparam("value"),
                ),
                lifetime_used_traffic=AdminQuota.lifetime_used_traffic
                + bindparam("value"),
            )
        )
        db.connection().execute(
            stmt,
            [
                {"owner": owner, "value": value}
                for owner, value in sorted(admin_totals.items())
            ],
        )
    if not totals:
        return []
    notifications = usage_notifications(db, totals, now)
    # MySQL evaluates assignments left-to-right. Check the original counter
    # before incrementing it, even when replaying a previously saved sample.
    crossing = and_(
        User.used_traffic < User.data_limit,
        User.used_traffic + bindparam("value") >= User.data_limit,
        (User.traffic_reset_at.is_(None) | (User.traffic_reset_at <= now)),
    )
    stmt = (
        update(User.__table__)
        .where(User.id == bindparam("uid"))
        .ordered_values(
            (
                User.limited_since,
                case((crossing, datetime.utcnow()), else_=User.limited_since),
            ),
            (
                User.used_traffic,
                case(
                    (User.traffic_reset_at > now, User.used_traffic),
                    else_=User.used_traffic + bindparam("value"),
                ),
            ),
            (
                User.lifetime_used_traffic,
                User.lifetime_used_traffic + bindparam("value"),
            ),
            (
                User.online_at,
                case((User.online_at > now, User.online_at), else_=now),
            ),
        )
    )
    db.connection().execute(
        stmt, [{"uid": uid, "value": value} for uid, value in totals.items()]
    )
    return notifications


async def _recover(batch, now) -> bool:
    """Apply one saved sample. A failure concerns only its node."""
    try:
        return await _save_usage([batch], now, recover=True)
    except Exception as exc:
        logger.error(
            "Traffic write failed for node %s (%s)",
            batch.node_id,
            type(exc).__name__,
        )
        return False


async def _save_usage(batches, now, recover=False):
    def write(db):
        try:
            return _write_usage(db, batches, now, recover)
        except (IntegrityError, StaleDataError):
            db.rollback()
            return None

    notifications = await _transaction(write)
    if notifications is None:
        return False
    send_notifications(notifications)
    return True
