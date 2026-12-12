import asyncio
import logging
from collections import defaultdict
from datetime import datetime
from itertools import batched

from sqlalchemy.exc import (
    OperationalError,
    IntegrityError,
    TimeoutError as PoolTimeout,
)
from sqlalchemy import and_, select, insert, update, bindparam

from sqlalchemy.orm.exc import StaleDataError

from app import marznode
from app.db import GetDB
from app.db.models import Node, NodeUsage, NodeUserUsage, User
from app.marznode import MarzNodeBase
from app.tasks.data_usage_percent_reached import (
    usage_notifications,
    send_notifications,
)

logger = logging.getLogger(__name__)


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


async def get_users_stats(
    node_id: int, node: MarzNodeBase
) -> tuple[int, list[dict], int] | None:
    try:
        stats = await asyncio.wait_for(node.fetch_users_stats(), 10)
    except Exception as exc:
        logger.warning(
            "Traffic poll failed for node %s (%s)", node_id, type(exc).__name__
        )
        return None

    raw = 0
    params = []
    for stat in stats:
        if stat.usage:
            raw += stat.usage
            params.append(
                {
                    "uid": stat.uid,
                    "value": int(stat.usage * node.usage_coefficient),
                }
            )
    return (node_id, params, raw) if params else None


async def record_user_usages():
    results = await asyncio.gather(
        *(get_users_stats(key, node) for key, node in marznode.nodes.items())
    )
    batches = [batch for batch in results if batch]
    if not batches:
        return
    now = datetime.utcnow()
    if await _save_usage(batches, now):
        return

    # Only a rolled-back write can reach this path. Never repoll the node.
    for batch in batches:
        if not await _save_usage([batch], now, recover=True):
            logger.error(
                "Traffic rejected for node %s (inconsistent records)", batch[0]
            )


def _write_usage(db, batches, now, recover):
    hour = now.replace(minute=0, second=0, microsecond=0)
    totals = defaultdict(int)
    for node_id, params, raw in batches:
        if recover:
            if db.scalar(select(Node.id).where(Node.id == node_id)) is None:
                logger.warning("Skipping traffic for missing node %s", node_id)
                continue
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

        record_node_stats(db, node_id, raw, hour)
        if params:
            record_user_usage_logs(db, params, node_id, hour)
            for param in params:
                totals[param["uid"]] += param["value"]

    if not totals:
        return []
    changes = [{"id": uid, "value": value} for uid, value in totals.items()]
    notifications = usage_notifications(db, changes)
    stmt = update(User).values(
        used_traffic=User.used_traffic + bindparam("value"),
        lifetime_used_traffic=User.lifetime_used_traffic + bindparam("value"),
        online_at=now,
    )
    db.execute(stmt, changes, execution_options={"synchronize_session": None})
    return notifications


async def _save_usage(batches, now, recover=False):
    for attempt in range(2):
        with GetDB() as db:
            try:
                notifications = _write_usage(db, batches, now, recover)
            except (IntegrityError, StaleDataError):
                db.rollback()
                return False
            except (OperationalError, PoolTimeout):
                db.rollback()
                if attempt:
                    raise
                logger.warning("Retrying rolled-back traffic write")
            else:
                # A failed commit may already have reached the database.
                try:
                    db.commit()
                except Exception:
                    logger.error(
                        "Traffic commit failed or unconfirmed; skipping replay"
                    )
                    raise
                send_notifications(notifications)
                return True
        await asyncio.sleep(0.25)
