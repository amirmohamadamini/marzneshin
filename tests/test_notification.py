import asyncio
from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock

import pytest

from app.models.admin import Admin
from app.models.notification import (
    AdminQuotaWarning,
    ReachedDaysLeft,
    UserCreated,
    UserDeactivated,
    UserNotification,
)
from app.models.user import UserExpireStrategy, UserResponse
from app.notification import notifiers, services, telegram, webhook
from app.notification.factory import create_notification
from app.notification.helper import create_text


@pytest.fixture
def user():
    return UserResponse(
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


@pytest.mark.parametrize(
    ("action", "expected_type", "with_admin"),
    [
        (UserNotification.Action.user_created, UserCreated, True),
        (UserNotification.Action.user_deactivated, UserDeactivated, False),
        (UserNotification.Action.reached_days_left, ReachedDaysLeft, False),
    ],
)
def test_create_notification(action, expected_type, with_admin, user):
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


@pytest.mark.parametrize(
    ("expired", "limited", "manual", "expected"),
    [
        (True, False, False, "#Expired"),
        (False, True, False, "#Limited"),
        (True, True, True, "#Deactivated"),
    ],
)
def test_deactivation_reason(user, expired, limited, manual, expected):
    user.expired = expired
    user.data_limit_reached = limited
    by = Admin(username="owner", is_sudo=True) if manual else None
    message = UserDeactivated(user=user, by=by)
    assert expected in create_text(message)


def test_quota_warning_escapes_telegram_and_keeps_webhook_json(monkeypatch):
    send_message = AsyncMock()
    send_req = AsyncMock(return_value=True)
    monkeypatch.setattr(telegram, "send_message", send_message)
    monkeypatch.setattr(webhook, "send_req", send_req)
    monkeypatch.setattr(webhook, "WEBHOOK_ADDRESS", "https://example.invalid")
    manager = services.NotificationManager(
        [
            services.TelegramNotificationService(),
            services.WebhookNotificationService(),
        ]
    )
    warning = AdminQuotaWarning(username="<owner>&", percent=85)
    asyncio.run(manager.send_notification(warning))
    send_message.assert_awaited_once()
    text = send_message.await_args.args[0]
    assert "&lt;owner&gt;&amp;" in text and "85%" in text
    send_req.assert_awaited_once_with(
        w_address="https://example.invalid",
        data=warning.model_dump(mode="json"),
    )


def test_notifications_disabled_skips_payload_creation(monkeypatch, user):
    monkeypatch.setattr(services, "TELEGRAM_API_TOKEN", None)
    monkeypatch.setattr(services, "WEBHOOK_ADDRESS", None)
    # Bypass the process-wide cache so no configured manager can be reused.
    monkeypatch.setattr(
        notifiers,
        "get_notification_manager",
        services.get_notification_manager.__wrapped__,
    )
    create = Mock()
    monkeypatch.setattr(notifiers, "create_notification", create)
    asyncio.run(
        notifiers.notify(UserNotification.Action.user_activated, user=user)
    )
    create.assert_not_called()
