from typing import Any

from app.models.admin import Admin
from app.models.notification import (
    UserNotification,
    UserCreated,
    UserUpdated,
    UserActivated,
    UserDeactivated,
    UserDeleted,
    UserEnabled,
    UserDisabled,
    UserDataUsageReset,
    UserSubscriptionRevoked,
    ReachedUsagePercent,
    ReachedDaysLeft,
)
from app.models.user import UserResponse


_NOTIFICATION_CLASSES: dict[
    UserNotification.Action, type[UserNotification]
] = {
    UserNotification.Action.user_created: UserCreated,
    UserNotification.Action.user_updated: UserUpdated,
    UserNotification.Action.user_activated: UserActivated,
    UserNotification.Action.user_deactivated: UserDeactivated,
    UserNotification.Action.user_deleted: UserDeleted,
    UserNotification.Action.user_enabled: UserEnabled,
    UserNotification.Action.user_disabled: UserDisabled,
    UserNotification.Action.data_usage_reset: UserDataUsageReset,
    UserNotification.Action.subscription_revoked: UserSubscriptionRevoked,
    UserNotification.Action.reached_usage_percent: ReachedUsagePercent,
    UserNotification.Action.reached_days_left: ReachedDaysLeft,
}


def create_notification(
    action: UserNotification.Action,
    user: UserResponse,
    by: Admin | None = None,
    **kwargs: Any,
) -> UserNotification:
    return _NOTIFICATION_CLASSES[action](user=user, by=by, **kwargs)
