from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.orm import Session

from app.db import crud, quotas
from app.db.models import Admin, AdminQuota, User
from app.models.user import UserCreate, UserExpireStrategy


def blocked_ids(db):
    return set(db.scalars(AdminQuota.blocked_owners(datetime.utcnow())))


def migration(engine):
    config = Config(attributes={"connection": engine})
    config.set_main_option(
        "script_location",
        str(Path(__file__).resolve().parents[1] / "app/db/migrations"),
    )
    return config


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    command.upgrade(migration(engine), "head")
    with Session(engine, autoflush=False) as session:
        session.add_all(
            [
                Admin(id=1, username="root", is_sudo=True),
                Admin(id=2, username="owner"),
                Admin(id=3, username="other"),
            ]
        )
        session.commit()
        yield session
    engine.dispose()


def add(db, owner, name, limit=None):
    return crud.create_user(
        db,
        UserCreate(username=name, expire_strategy="never", data_limit=limit),
        owner,
    )


def test_default_and_sudo_are_unrestricted(db):
    owner = db.get(Admin, 2)
    root = db.get(Admin, 1)
    assert quotas.summary(db, owner) is None
    with pytest.raises(quotas.QuotaError, match="quota_sudo"):
        quotas.configure(db, root, {"mode": "actual", "user_limit": 1})
    add(db, owner, "alpha")
    add(db, owner, "beta")
    assert not blocked_ids(db)


def test_user_cap_and_ownership_changes(db):
    owner = db.get(Admin, 2)
    quotas.configure(db, owner, {"mode": "actual", "user_limit": 2})
    disabled = add(db, owner, "disabled")
    disabled.enabled = False
    db.commit()
    expired = add(db, owner, "expired")
    expired.expire_strategy = UserExpireStrategy.FIXED_DATE
    expired.expire_date = datetime(2000, 1, 1)
    db.commit()
    assert quotas.summary(db, owner)["status"] == "capacity"
    with pytest.raises(quotas.QuotaError, match="quota_user_limit"):
        add(db, owner, "excess")
    db.rollback()
    other = add(db, db.get(Admin, 3), "other")
    with pytest.raises(quotas.QuotaError, match="quota_user_limit"):
        crud.set_owner(db, other, owner)
    db.rollback()
    assert other.admin_id == 3
    crud.remove_user(db, expired)
    crud.set_owner(db, other, owner)
    assert quotas.summary(db, owner)["user_count"] == 2


def test_allocation_reserves_remaining_bytes_without_refunds(db):
    owner = db.get(Admin, 2)
    settings = {"mode": "allocated", "traffic_limit": 100}
    quotas.configure(db, owner, settings)
    db.commit()
    with pytest.raises(quotas.QuotaError, match="quota_unlimited_user"):
        add(db, owner, "unlimited")
    db.rollback()
    user = add(db, owner, "capped", 80)
    owner.quota.used_traffic = user.used_traffic = 35
    db.commit()
    assert quotas.summary(db, owner)["reserved_traffic"] == 45
    assert quotas.summary(db, owner)["status"] == "warning"
    with pytest.raises(quotas.QuotaError, match="quota_allocation_exceeded"):
        crud.reset_user_data_usage(db, user)
    db.rollback()
    add(db, owner, "last", 20)
    assert quotas.summary(db, owner)["status"] == "capacity"
    assert user.is_active
    with pytest.raises(quotas.QuotaError, match="quota_allocation_exceeded"):
        add(db, owner, "over", 1)
    db.rollback()
    crud.remove_user(db, user)
    result = quotas.summary(db, owner)
    assert (result["used_traffic"], result["reserved_traffic"]) == (35, 20)
    quotas.configure(db, owner, {"mode": "actual", "traffic_limit": 100})
    assert quotas.summary(db, owner)["used_traffic"] == 35
    assert quotas.summary(db, owner)["reserved_traffic"] == 0


def test_mode_switch_checks_existing_assignments(db):
    owner = db.get(Admin, 2)
    user = add(db, owner, "existing")
    settings = {"mode": "allocated", "traffic_limit": 100}
    with pytest.raises(quotas.QuotaError, match="quota_unlimited_user"):
        quotas.configure(db, owner, settings)
    db.rollback()
    user.data_limit = 101
    db.commit()
    with pytest.raises(quotas.QuotaError, match="quota_allocation_exceeded"):
        quotas.configure(db, owner, settings)
    db.rollback()
    assert quotas.summary(db, owner) is None


def test_eligibility_sql_and_python_and_utc_expiry(db):
    owner = db.get(Admin, 2)
    member = add(db, owner, "member")
    db.add(User(username="unowned"))
    settings = {
        "mode": "actual",
        "expires_at": datetime(
            2020, 1, 1, 12, tzinfo=timezone(timedelta(hours=3))
        ),
    }
    q = quotas.configure(db, owner, settings)
    assert q.expires_at == datetime(2020, 1, 1, 9)
    assert blocked_ids(db) == {2}
    assert quotas.summary(db, owner)["status"] == "expired"
    assert not member.is_active
    assert list(db.scalars(select(User.username).where(User.is_active))) == [
        "unowned"
    ]
    owner.is_sudo = True
    db.flush()
    assert member.is_active
    assert not blocked_ids(db)
    assert quotas.summary(db, owner) is None


def test_reset_is_idempotent_and_preserves_lifetime(db):
    owner = db.get(Admin, 2)
    user = add(db, owner, "active")
    q = quotas.configure(
        db, owner, {"mode": "actual", "traffic_limit": 100, "monthly": True}
    )
    q.reset_at = datetime(2026, 1, 5)
    q.used_traffic = 100
    q.lifetime_used_traffic = 200
    q.last_notified = True
    db.flush()
    assert not user.is_active
    assert quotas.summary(db, owner)["status"] == "limited"
    assert quotas.reset_monthly(db, datetime(2026, 2, 2)) is True
    assert user.is_active and not q.last_notified
    assert q.reset_at == datetime(2026, 2, 1)
    q.used_traffic = 10
    db.flush()
    assert quotas.reset_monthly(db, datetime(2026, 2, 3)) is False
    assert q.used_traffic == 10
    quotas.reset(db, owner)
    assert q.used_traffic == 0 and q.lifetime_used_traffic == 200


def test_quota_summary_reads_in_one_query(db):
    for owner in [db.get(Admin, 2), db.get(Admin, 3)]:
        quotas.configure(db, owner, {"mode": "actual", "user_limit": 10})
        add(db, owner, "user" + str(owner.id))
    admins = db.query(Admin).all()
    statements = []
    event.listen(
        db.get_bind(),
        "before_cursor_execute",
        lambda *args: statements.append(args[2]),
    )
    values = quotas.summaries(db, admins)
    assert values[1] is None
    assert values[2]["user_count"] == values[3]["user_count"] == 1
    assert len(statements) == 1


def test_quota_downgrade_restores_only_eligible_users(db):
    engine = db.get_bind()
    owner = db.get(Admin, 2)
    quotas.configure(db, owner, {"mode": "actual", "traffic_limit": 100})
    for name, attrs in [
        ("ok", {}),
        ("disabled", {"enabled": False}),
        ("removed", {"removed": True}),
        (
            "expired",
            {
                "expire_strategy": UserExpireStrategy.FIXED_DATE,
                "expire_date": datetime(2000, 1, 1),
            },
        ),
        ("limited", {"used_traffic": 5, "data_limit": 5}),
    ]:
        db.add(User(admin=owner, username=name, activated=False, **attrs))
    db.add(User(username="unrelated", admin_id=3, activated=False))
    db.commit()
    command.downgrade(migration(engine), "bc728ddc061e")
    with engine.connect() as conn:
        assert list(
            conn.scalars(text("SELECT username FROM users WHERE activated"))
        ) == ["ok"]
    command.upgrade(migration(engine), "head")
    assert quotas.summary(db, db.get(Admin, 2)) is None


def test_suspend_reconcile_and_restore(db, monkeypatch):
    from app.tasks import admin_quotas as task
    from unittest.mock import Mock

    owner = db.get(Admin, 2)
    member = add(db, owner, "member")
    disabled = add(db, owner, "disabled")
    disabled.enabled = disabled.activated = False
    capped = add(db, owner, "capped", 5)
    capped.used_traffic = 5
    capped.activated = False
    q = quotas.configure(db, owner, {"mode": "actual", "traffic_limit": 100})
    q.used_traffic = 100
    db.commit()
    update = Mock()
    monkeypatch.setattr(task.marznode.operations, "update_user", update)
    task.reconcile_users(db, owner.id)
    assert member.enabled and not member.activated
    update.assert_called_once_with(member, remove=True)
    task.reconcile_users(db, owner.id)
    assert update.call_count == 1
    quotas.reset(db, owner)
    db.commit()
    task.reconcile_users(db, owner.id)
    update.assert_called_with(member, remove=False)
    assert member.activated and not disabled.activated and not capped.activated


def test_quota_warning_once_and_rearm(db, monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock
    from contextlib import nullcontext
    from app.tasks import admin_quotas as task
    from app.notification.helper import create_text

    owner = db.get(Admin, 2)
    q = quotas.configure(db, owner, {"mode": "actual", "traffic_limit": 100})
    q.used_traffic = 80
    db.commit()
    service = AsyncMock()
    monkeypatch.setattr(task, "GetDB", lambda: nullcontext(db))
    monkeypatch.setattr(task, "get_notification_manager", lambda: service)

    async def check():
        await task.review_admin_quotas()
        await task.review_admin_quotas()
        await asyncio.sleep(0)
        service.send_notification.assert_awaited_once()
        warning = service.send_notification.await_args.args[0]
        assert warning.username == "owner" and "80%" in create_text(warning)
        quotas.reset(db, owner)
        q.used_traffic = 82
        db.commit()
        await task.review_admin_quotas()
        await asyncio.sleep(0)
        assert service.send_notification.await_count == 2

    asyncio.run(check())


def test_expiry_filter_uses_utc_on_every_server(db):
    """The database clock can be in local time, so it is not asked."""
    now = datetime.utcnow()
    for name, minutes in (("past", -1), ("future", 1)):
        db.add(
            User(
                username=name,
                key=name,
                expire_strategy=UserExpireStrategy.FIXED_DATE,
                expire_date=now + timedelta(minutes=minutes),
            )
        )
    db.commit()
    query = select(User.username).where(User.expired)
    assert db.scalars(query).all() == ["past"]
    assert "CURRENT_TIMESTAMP" not in str(query).upper()
    assert "NOW()" not in str(query).upper()
