"""Reconcile effective access without editing user-owned settings."""

import asyncio
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app import marznode
from app.db import GetDB, quotas
from app.db.models import Admin, AdminQuota, User
from app.models.notification import AdminQuotaWarning
from app.notification import get_notification_manager


def reconcile_users(db, admin_id=None):
    query = (
        select(User)
        .where(
            User.removed.is_(False),
            User.activated != User.is_active,
        )
        .options(selectinload(User.inbounds))
    )
    if admin_id is not None:
        query = query.where(User.admin_id == admin_id)
    else:
        # Also restore eligible users transferred by CLI to unrestricted owners.
        query = query.where(
            User.activated.is_(False)
            | User.admin_id.in_(select(AdminQuota.admin_id))
        )
    users = db.scalars(query).unique().all()
    for user in users:
        user.activated = user.is_active
        marznode.operations.update_user(user, remove=not user.activated)
    if users:
        db.commit()


async def review_admin_quotas():
    with GetDB() as db:
        if quotas.reset_monthly(db):
            db.commit()
        reconcile_users(db)
        try:
            manager = get_notification_manager()
        except ValueError:
            return

        accounts = (
            db.scalars(
                select(Admin)
                .join(AdminQuota)
                .where(
                    Admin.is_sudo.is_(False),
                    AdminQuota.traffic_limit.is_not(None),
                )
            )
            .unique()
            .all()
        )
        summaries = quotas.summaries(db, accounts)
        warnings = []
        for account in accounts:
            quota = account.quota
            charged = (
                quota.used_traffic + summaries[account.id]["reserved_traffic"]
            )
            percent = charged * 100 // quota.traffic_limit
            reached = percent >= quota.warning_percent
            if reached and not quota.last_notified:
                warnings.append(
                    AdminQuotaWarning(
                        username=account.username,
                        percent=percent,
                        created_at=datetime.now(timezone.utc).timestamp(),
                    )
                )
            quota.last_notified = reached
        db.commit()

    for warning in warnings:
        asyncio.create_task(manager.send_notification(warning))
