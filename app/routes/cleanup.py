"""Sudo-only manual cleanup. A preview never authorizes newly matched users."""

import calendar
import hashlib
import hmac
import json
import logging
from time import time
from datetime import datetime, timedelta
from itertools import batched
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, PositiveInt, model_validator
from sqlalchemy import and_, case, literal, func, or_, select, text, update
from starlette.concurrency import run_in_threadpool

from app import marznode
from app.db import crud
from app.db.models import (
    Admin,
    AdminQuota,
    User,
    Service,
    users_services,
    Inbound,
    inbounds_services,
)
from app.dependencies import DBDep, SudoAdminDep

router = APIRouter(prefix="/cleanup", tags=["Cleanup"])
logger = logging.getLogger(__name__)
MAX_ROWS = 2000


class Filters(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    status: Literal["disabled", "expired", "limited", "all"]
    admin_id: PositiveInt | None = None
    months: int | None = Field(None, ge=1, le=120)
    service_id: PositiveInt | None = None

    @model_validator(mode="after")
    def check_scope(self):
        if self.status == "all":
            if self.admin_id is None or self.months is not None:
                raise ValueError(
                    "All statuses requires one admin and no duration"
                )
        elif self.months is None:
            raise ValueError("Choose a duration")
        return self


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    filters: Filters
    token: str = Field(pattern=r"^[0-9]{10}\.[a-f0-9]{64}$")
    ids: list[PositiveInt] = Field(min_length=1, max_length=200)
    confirm_count: int
    confirm_admin: str | None = None


def _cutoff(now, months):
    year, month = divmod(now.year * 12 + now.month - 1 - months, 12)
    last = calendar.monthrange(year, month + 1)[1]
    return now.replace(year=year, month=month + 1, day=min(now.day, last))


def _eligibility(now):
    return [
        User.protected_from_cleanup.is_(False),
        User.data_limit_reset_strategy == "no_reset",
        or_(
            User.admin_id.is_(None),
            User.admin_id.not_in(AdminQuota.blocked_owners(now)),
        ),
    ]


def _snapshot(db, filters, actor, issued):
    now = datetime.utcnow()
    disabled = User.enabled.is_(False)
    expired = and_(
        User.expire_strategy == "fixed_date", User.expire_date < now
    )
    limited = User.data_limit_reached
    rules = {
        "disabled": (disabled, User.disabled_since),
        "expired": (expired, User.expire_date),
        "limited": (limited, User.limited_since),
    }
    scope = [User.removed.is_(False), User.username.is_not(None)]
    if filters.admin_id:
        scope.append(User.admin_id == filters.admin_id)
    if filters.service_id:
        scope.append(User.services.any(Service.id == filters.service_id))
    eligible = _eligibility(now)
    if filters.status == "all":
        status = case(
            *[(condition, name) for name, (condition, _) in rules.items()],
            else_="active",
        )
        since = case(*rules.values(), else_=None)
    else:
        condition, since = rules[filters.status]
        cutoff = _cutoff(now, filters.months)
        scope.extend([condition, or_(since.is_(None), since < cutoff)])
        eligible.append(since.is_not(None))
        status = literal(filters.status)

    excluded = db.scalar(
        select(func.count(User.id)).where(*scope, ~and_(*eligible))
    )
    query = (
        select(
            User.id,
            User.username,
            Admin.username.label("admin_username"),
            status.label("status"),
            since.label("since"),
            User.admin_id,
            User.edit_at,
            User.expire_date,
            User.data_limit,
            User.traffic_reset_at,
        )
        .outerjoin(Admin, Admin.id == User.admin_id)
        .where(*scope, *eligible)
        .order_by(User.id)
        .limit(MAX_ROWS + 1)
    )
    rows = db.execute(query).mappings().all()
    # Sign the exact membership and revision fields, without including live traffic counters.
    digest = hmac.new(
        crud.get_jwt_secret_key(db).encode(), digestmod=hashlib.sha256
    )
    digest.update(
        json.dumps(
            ["cleanup-v1", actor, issued, filters.model_dump()]
        ).encode()
    )
    items = []
    for row in rows[:MAX_ROWS]:
        digest.update(json.dumps(list(row.values()), default=str).encode())
        items.append(
            {
                key: row[key]
                for key in (
                    "id",
                    "username",
                    "admin_username",
                    "status",
                    "since",
                )
            }
        )
    return dict(
        items=items,
        excluded=excluded,
        active=sum(i["status"] == "active" for i in items),
        truncated=len(rows) > MAX_ROWS,
        token=f"{issued}.{digest.hexdigest()}",
    )


@router.post("/preview")
def preview(filters: Filters, db: DBDep, admin: SudoAdminDep):
    return _snapshot(db, filters, admin.id, int(time()))


def _remove(db, request, actor):
    ids = set(request.ids)
    if len(ids) != len(request.ids) or request.confirm_count != len(ids):
        raise HTTPException(422, "Confirm the exact number of distinct users")
    stale = HTTPException(409, "Selection changed or expired. Preview again.")
    issued = int(request.token.split(".", 1)[0])
    if not 0 <= time() - issued <= 300:
        raise stale
    _lock_scope(db, ids, request.filters.service_id)
    if time() - issued > 300:
        raise stale
    current = _snapshot(db, request.filters, actor, issued)
    approved = {item["id"]: item for item in current["items"]}
    if not hmac.compare_digest(
        current["token"], request.token
    ) or not ids.issubset(approved):
        raise stale
    if request.filters.status == "all" and (
        not request.confirm_admin
        or any(
            approved[i]["admin_username"] != request.confirm_admin for i in ids
        )
    ):
        raise HTTPException(422, "Confirm the admin username")

    return _delete_locked(db, ids)


def _lock_scope(db, ids, service_id=None):
    """Match the owner-first lock order used by quota and user edits."""
    stale = HTTPException(409, "Selection changed. Preview again.")
    if db.get_bind().dialect.name == "sqlite":
        db.rollback()
        db.execute(text("BEGIN IMMEDIATE"))
        return

    # Discard the authentication snapshot before taking current reads on
    # InnoDB. Recheck ownership under lock in case of a concurrent transfer.
    owners_query = (
        select(User.id, User.admin_id)
        .where(User.id.in_(ids))
        .order_by(User.id)
    )
    previous = db.execute(owners_query).all()
    db.rollback()
    owners = {owner for _, owner in previous if owner is not None}
    if owners:
        for column in (Admin.id, AdminQuota.admin_id):
            db.execute(
                select(column)
                .where(column.in_(owners))
                .order_by(column)
                .with_for_update()
            ).all()
    if service_id is not None:
        db.execute(
            select(Service.id)
            .where(Service.id == service_id)
            .with_for_update()
        ).all()
    if db.execute(owners_query.with_for_update()).all() != previous:
        raise stale
    links = users_services.c
    db.execute(
        select(links.user_id, links.service_id)
        .where(links.user_id.in_(ids))
        .order_by(links.user_id, links.service_id)
        .with_for_update()
    ).all()


def _delete_locked(db, ids):
    stale = HTTPException(409, "Selection changed. Preview again.")
    node_ids = set(
        db.scalars(
            select(Inbound.node_id)
            .join(
                inbounds_services, inbounds_services.c.inbound_id == Inbound.id
            )
            .join(
                users_services,
                users_services.c.service_id == inbounds_services.c.service_id,
            )
            .where(
                users_services.c.user_id.in_(ids), Inbound.node_id.is_not(None)
            )
            .distinct()
        )
    )
    changed = db.execute(
        update(User)
        .where(
            User.id.in_(ids),
            User.removed.is_(False),
            User.protected_from_cleanup.is_(False),
        )
        .values(username=None, removed=True, activated=False)
        .execution_options(synchronize_session=False)
    )
    if changed.rowcount != len(ids):
        db.rollback()
        raise stale
    db.commit()
    return node_ids


@router.post("/execute")
async def execute(request: Selection, db: DBDep, admin: SudoAdminDep):
    node_ids = await run_in_threadpool(_remove, db, request, admin.id)
    pending = await marznode.operations.sync_removed_users(node_ids)
    logger.info(
        "Manual cleanup by admin %s removed user IDs %s", admin.id, request.ids
    )
    return {"deleted": len(request.ids), "pending_nodes": pending}


async def remove_expired(db, admin, passed_time):
    # Preserve the legacy owner scope and seconds-based cutoff. Never let
    # later batches pick up accounts added after the initial selection.
    if passed_time < 0:
        raise HTTPException(422, "Duration must be non-negative")
    now = datetime.utcnow()
    try:
        cutoff = now - timedelta(seconds=passed_time)
    except OverflowError:
        raise HTTPException(422, "Duration too large")
    scope = [
        User.removed.is_(False),
        User.username.is_not(None),
        User.expire_strategy == "fixed_date",
        User.expire_date <= cutoff,
    ]
    if not admin.is_sudo:
        scope.append(User.admin_id == admin.id)
    query = select(User.id).where(*scope)
    ids = db.scalars(query.where(*_eligibility(now)).order_by(User.id)).all()
    if not ids:
        raise HTTPException(404, "No expired user found.")
    for batch in batched(ids, 200):
        _lock_scope(db, batch)
        current = db.scalars(
            query.where(User.id.in_(batch), *_eligibility(datetime.utcnow()))
        ).all()
        if current:
            node_ids = _delete_locked(db, current)
            await marznode.operations.sync_removed_users(node_ids)
            logger.info(
                "Expired user cleanup by %s removed IDs %s",
                admin.username,
                current,
            )
        else:
            db.rollback()
    return {}
