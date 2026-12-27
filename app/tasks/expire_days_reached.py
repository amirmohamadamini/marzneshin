import asyncio
from datetime import datetime, timedelta

from app.config import NOTIFY_DAYS_LEFT, TASKS_EXPIRE_DAYS_REACHED_INTERVAL
from app.db import GetDB
from app.db.models import User
from app.models.notification import UserNotification
from app.models.user import UserResponse
from app.notification.notifiers import notify
from app.tasks.isolation import isolated

# End of the last checked window. The next run continues from here, so a late
# or early run neither skips a user nor notifies one twice.
_last_end: datetime | None = None


async def expire_days_reached():
    """
    Notify about active users who now have `NOTIFY_DAYS_LEFT` days left.

    Each run checks the expiration dates in (last end, now], shifted by
    `NOTIFY_DAYS_LEFT`. The first run after a start looks back one
    `TASKS_EXPIRE_DAYS_REACHED_INTERVAL`.
    """
    global _last_end

    now = datetime.utcnow()
    start = _last_end or now - timedelta(
        seconds=TASKS_EXPIRE_DAYS_REACHED_INTERVAL
    )
    if now <= start:  # the clock was set back
        return
    shift = timedelta(days=NOTIFY_DAYS_LEFT)
    with GetDB() as db:
        users = []
        for user_id, user in [
            (user.id, user)
            for user in db.query(User).filter(
                User.is_active == True,
                User.activated == True,
                User.expire_date > start + shift,
                User.expire_date <= now + shift,
            )
        ]:
            with isolated(db, "Expiry warning", user_id):
                users.append(UserResponse.model_validate(user))
    # Only a finished check moves the window; a failed one is repeated.
    _last_end = now
    for user in users:
        asyncio.ensure_future(
            notify(action=UserNotification.Action.reached_days_left, user=user)
        )
