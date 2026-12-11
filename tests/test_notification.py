from datetime import datetime, timezone

import pytest

from app.models.admin import Admin
from app.models.notification import (
    ReachedDaysLeft,
    UserCreated,
    UserDeactivated,
    UserNotification,
)
from app.models.user import UserExpireStrategy, UserResponse
from app.notification.factory import create_notification


@pytest.mark.parametrize(
    ("action", "expected_type", "with_admin"),
    [
        (UserNotification.Action.user_created, UserCreated, True),
        (UserNotification.Action.user_deactivated, UserDeactivated, False),
        (UserNotification.Action.reached_days_left, ReachedDaysLeft, False),
    ],
)
def test_create_notification(action, expected_type, with_admin):
    user = UserResponse(
        id=1,
        username="alice",
        expire_strategy=UserExpireStrategy.NEVER,
        activated=True,
        is_active=True,
        expired=False,
        data_limit_reached=False,
        enabled=True,
        used_traffic=0,
        lifetime_used_traffic=0,
        sub_revoked_at=None,
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        service_ids=[],
        subscription_url="https://example.com/sub",
        owner_username=None,
        traffic_reset_at=None,
    )
    admin = Admin(username="owner", is_sudo=True)

    notification = create_notification(
        action, user, **({"by": admin} if with_admin else {})
    )

    assert isinstance(notification, expected_type)
    assert notification.action == action
    assert notification.user == user
    if expected_type is ReachedDaysLeft:
        assert "by" not in notification.model_dump()
    else:
        assert notification.by == (admin if with_admin else None)
