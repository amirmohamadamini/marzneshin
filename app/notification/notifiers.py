from app.models.notification import UserNotification

from .factory import create_notification
from .services import get_notification_manager


async def notify(action: UserNotification.Action, **kwargs) -> None:
    try:
        manager = get_notification_manager()
    except ValueError:
        return

    notification = create_notification(action=action, **kwargs)
    await manager.send_notification(notification)
