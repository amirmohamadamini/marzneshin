import asyncio
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from aiogram.exceptions import TelegramRetryAfter
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.models import User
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
from app.notification.helper import create_text, prepare_data

# app.tasks exports the function under the module's own name.
days_left = import_module("app.tasks.expire_days_reached")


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


def test_each_notification_gets_its_own_utc_time(monkeypatch):
    monkeypatch.setenv("TZ", "Asia/Tehran")
    time.tzset()
    try:
        before = time.time()
        first = AdminQuotaWarning(username="owner", percent=80)
        time.sleep(0.01)
        second = AdminQuotaWarning(username="owner", percent=80)
        assert before <= first.created_at < second.created_at <= time.time()
    finally:
        monkeypatch.undo()
        time.tzset()


def test_remaining_days_are_counted_in_utc(monkeypatch, user):
    user.expire_strategy = UserExpireStrategy.FIXED_DATE
    user.expire_date = datetime.utcnow() + timedelta(days=3, hours=1)
    monkeypatch.setenv("TZ", "Asia/Tehran")
    time.tzset()
    try:
        assert prepare_data(ReachedDaysLeft(user=user))["remaining_days"] == 3
    finally:
        monkeypatch.undo()
        time.tzset()


@pytest.fixture
def expiry_run(monkeypatch):
    """Run the days-left task at chosen seconds; return who was notified."""
    engine = create_engine("sqlite://")
    config = Config(attributes={"connection": engine})
    migrations = Path(__file__).resolve().parents[1] / "app/db/migrations"
    config.set_main_option("script_location", str(migrations))
    command.upgrade(config, "head")
    # Far ahead, so the real clock never counts these users as expired.
    start = datetime(2100, 1, 7, 12)
    with Session(engine) as db:
        db.add_all(
            User(
                username=f"at_{second}".replace("-", "minus"),
                key=str(second),
                expire_strategy=UserExpireStrategy.FIXED_DATE,
                expire_date=start + timedelta(days=3, seconds=second),
            )
            for second in (-30, -29, 0, 1, 45, 90, 91, 500)
        )
        db.commit()

    clock = SimpleNamespace(now=start)

    class Clock(datetime):
        @classmethod
        def utcnow(cls):
            return clock.now

    @contextmanager
    def get_db():
        with Session(engine) as db:
            yield db

    sent = []

    async def notify(action, user):
        assert action == UserNotification.Action.reached_days_left
        sent.append(user.username)

    monkeypatch.setattr(days_left, "datetime", Clock)
    monkeypatch.setattr(days_left, "GetDB", get_db)
    monkeypatch.setattr(days_left, "notify", notify)
    monkeypatch.setattr(days_left, "NOTIFY_DAYS_LEFT", 3)
    monkeypatch.setattr(days_left, "_last_end", None, raising=False)
    monkeypatch.setattr(
        days_left, "TASKS_EXPIRE_DAYS_REACHED_INTERVAL", 30, raising=False
    )

    def run(second):
        clock.now = start + timedelta(seconds=second)
        sent.clear()

        async def task():
            await days_left.expire_days_reached()
            await asyncio.sleep(0)

        asyncio.run(task())
        return sorted(sent)

    yield run
    engine.dispose()


def test_days_left_windows_neither_skip_nor_repeat(expiry_run):
    # The first run looks back one interval, without its left edge.
    assert expiry_run(0) == ["at_0", "at_minus29"]
    assert expiry_run(20) == ["at_1"]  # early
    assert expiry_run(20) == []
    assert expiry_run(90) == ["at_45", "at_90"]  # late
    assert expiry_run(80) == []  # the clock was set back
    assert expiry_run(91) == ["at_91"]


def test_days_left_repeats_a_failed_check(expiry_run, monkeypatch):
    assert expiry_run(0)
    works = days_left.GetDB
    monkeypatch.setattr(
        days_left, "GetDB", Mock(side_effect=RuntimeError("database down"))
    )
    with pytest.raises(RuntimeError):
        expiry_run(20)
    monkeypatch.setattr(days_left, "GetDB", works)
    assert expiry_run(45) == ["at_1", "at_45"]


def test_owner_name_is_escaped(user):
    user.owner_username = "<b>&"
    text = create_text(UserDeactivated(user=user))
    assert "&lt;b&gt;&amp;" in text


@pytest.fixture
def bot(monkeypatch):
    bot = SimpleNamespace(send_message=AsyncMock())
    monkeypatch.setattr(
        telegram.BotManager, "get_instance", AsyncMock(return_value=bot)
    )
    monkeypatch.setattr(telegram, "TELEGRAM_API_TOKEN", "123:token")
    monkeypatch.setattr(telegram, "TELEGRAM_ADMIN_ID", [1, 2])
    monkeypatch.setattr(telegram, "TELEGRAM_LOGGER_CHANNEL_ID", None)
    monkeypatch.setattr(
        telegram, "TELEGRAM_PROXY_URL", "socks5://localhost:1080"
    )
    return bot


def test_telegram_errors_hide_credentials(bot, monkeypatch, caplog):
    monkeypatch.setattr(
        telegram,
        "TELEGRAM_PROXY_URL",
        "socks5://name:{}@localhost:1080".format("pass-word"),
    )
    bot.send_message.side_effect = OSError("bot123:token via pass-word")
    asyncio.run(telegram.send_message("text"))
    # The second recipient is tried too.
    assert bot.send_message.await_count == 2
    assert "bot*** via ***" in caplog.text
    assert "123:token" not in caplog.text and "pass-word" not in caplog.text


def test_telegram_limit_is_respected_once(bot, monkeypatch, caplog):
    def limited(seconds):
        return TelegramRetryAfter(Mock(), "Too Many Requests", seconds)

    sleep = AsyncMock()
    monkeypatch.setattr(telegram.asyncio, "sleep", sleep)
    bot.send_message.side_effect = [limited(7), None, limited(9), limited(9)]
    asyncio.run(telegram.send_message("text"))
    assert [c.args[0] for c in sleep.await_args_list] == [7, 9]
    assert [c.args[0] for c in bot.send_message.await_args_list] == [
        1,
        1,
        2,
        2,
    ]
    assert caplog.text.count("Cannot send to Telegram") == 1

    # Not for longer than a message is worth.
    bot.send_message.side_effect = [limited(86400), None]
    asyncio.run(telegram.send_message("text"))
    assert sleep.await_count == 2


def test_webhook_follows_no_redirect_and_logs_little(monkeypatch, caplog):
    requests = []

    async def handle(reader, writer):
        head = await reader.readuntil(b"\r\n\r\n")
        path = head.split()[1].decode()
        requests.append(path)
        status = {
            "/ok": b"200 OK\r\nContent-Length: 0",
            "/moved": b"307 Moved\r\nLocation: /ok\r\nContent-Length: 0",
            "/error": b"500 Error\r\nContent-Length: 5000000",
        }[path]
        writer.write(b"HTTP/1.1 " + status + b"\r\n\r\n")
        if path == "/error":
            writer.write(b"line\nWARNING: forged " + b"x" * 5000)
        await writer.drain()
        writer.close()

    async def run():
        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        async with server:
            return [
                await webhook.send_req(f"http://127.0.0.1:{port}{path}", [])
                for path in ("/ok", "/moved", "/error")
            ]

    assert asyncio.run(run()) == [True, False, False]
    assert requests == ["/ok", "/moved", "/error"]
    record = caplog.records[-1].getMessage()
    assert "line\\nWARNING" in record and "\n" not in record
    assert len(record) < 700
