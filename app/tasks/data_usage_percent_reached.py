import asyncio
import logging
from itertools import batched

from sqlalchemy import case
from sqlalchemy.orm import Session

from app.config import NOTIFY_REACHED_USAGE_PERCENT
from app.db.models import User
from app.models.notification import UserNotification
from app.models.user import UserResponse
from app.notification import get_notification_manager, notify

logger = logging.getLogger(__name__)

# Each user adds three bind parameters. Leave room below SQLite's 999 limit.
_USAGE_CHECK_BATCH_SIZE = 300


def usage_notifications(
    db: Session, users_usage: dict[int, int], recorded_at
) -> list[UserResponse]:
    """Prepare notifications for users crossing the usage threshold."""

    if not users_usage:
        return []
    try:
        get_notification_manager()
    except ValueError:
        return []

    notifications = []

    # The projected usage is for notification payloads. The recorder writes it.
    with db.no_autoflush:
        for batch in batched(users_usage.items(), _USAGE_CHECK_BATCH_SIZE):
            increases = dict(batch)
            case_stmt = case(
                *[
                    (User.id == user_id, User.used_traffic + increase_amount)
                    for user_id, increase_amount in increases.items()
                ],
                else_=User.used_traffic,
            )
            exceeding_users = (
                db.query(User)
                .filter(
                    User.id.in_(increases),
                    User.traffic_reset_at.is_(None)
                    | (User.traffic_reset_at <= recorded_at),
                    User.data_limit.isnot(None),
                    User.data_limit > 0,
                    (User.used_traffic / User.data_limit) * 100
                    < NOTIFY_REACHED_USAGE_PERCENT,
                    (case_stmt / User.data_limit) * 100
                    > NOTIFY_REACHED_USAGE_PERCENT,
                )
                .all()
            )

            for user in exceeding_users:
                # The traffic itself must be recorded in any case.
                try:
                    user.used_traffic += increases[user.id]
                    notifications.append(UserResponse.model_validate(user))
                except Exception as exc:
                    logger.error(
                        "Usage notification failed for user %s (%s)",
                        user.id,
                        type(exc).__name__,
                    )

    db.expunge_all()
    return notifications


def send_notifications(users: list[UserResponse]) -> None:
    for user in users:
        asyncio.ensure_future(
            notify(
                action=UserNotification.Action.reached_usage_percent, user=user
            )
        )
