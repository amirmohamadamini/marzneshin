import asyncio
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.db import crud, quotas
from app.db.models import Admin, User
from app.models.user import UserCreate, UserModify, UserResponse
from app.routes import admin as admins, user as users


def migrations(engine):
    config = Config(attributes={"connection": engine})
    config.set_main_option(
        "script_location",
        str(Path(__file__).resolve().parents[1] / "app/db/migrations"),
    )
    return config


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    command.upgrade(migrations(engine), "head")
    with Session(engine, autoflush=False) as session:
        yield session
    engine.dispose()


def test_upgrade_preserves_unknown_dates_until_real_transition():
    engine = create_engine("sqlite://")
    config = migrations(engine)
    command.upgrade(config, "27d1f6c2a8b3")
    with engine.begin() as conn:
        conn.execute(
            text(
                """INSERT INTO users
            (id, username, data_limit_reset_strategy, ip_limit, enabled,
             data_limit, used_traffic)
            VALUES (1, 'legacy', 'no_reset', -1, 0, 100, 101)"""
            )
        )
    command.upgrade(config, "head")
    with Session(engine) as db:
        row = db.get(User, 1)
        assert not row.protected_from_cleanup
        assert row.disabled_since is row.limited_since is None
        row.note = "unrelated edit"
        row.enabled = False
        row.used_traffic += 5
        row.data_limit = 80
        db.commit()
        assert row.disabled_since is row.limited_since is None
        row.enabled = True
        row.data_limit = None
        db.commit()
        # The previous state must also be loaded for expired ORM attributes.
        row.enabled = False
        row.data_limit = 50
        db.commit()
        assert row.disabled_since and row.limited_since
    command.downgrade(config, "27d1f6c2a8b3")
    with engine.connect() as conn:
        assert (
            conn.scalar(text("SELECT used_traffic FROM users WHERE id=1"))
            == 106
        )
    engine.dispose()


def test_limit_dates_follow_limits_and_resets(db):
    row = User(username="sample", data_limit=100, used_traffic=90)
    db.add(row)
    db.commit()
    assert row.limited_since is None
    row.used_traffic = 100
    db.commit()
    first = row.limited_since
    assert first
    row.used_traffic = 120
    db.commit()
    assert row.limited_since == first
    crud.update_user(db, row, UserModify(username="sample", data_limit=200))
    assert row.limited_since is None
    crud.update_user(db, row, UserModify(username="sample", data_limit=110))
    assert row.limited_since
    crud.reset_user_data_usage(db, row)
    assert row.limited_since is None
    row.used_traffic = 200
    db.commit()
    assert row.limited_since
    crud.reset_all_users_data_usage(db)
    assert row.limited_since is None


def test_bulk_disable_and_enable_ignore_quota_suspension(db):
    owner = Admin(username="owner")
    row = User(username="sample", admin=owner, activated=False)
    db.add(row)
    db.commit()
    quotas.configure(
        db, owner, {"mode": "actual", "expires_at": datetime(2020, 1, 1)}
    )
    db.commit()
    assert not row.is_active
    assert row.disabled_since is row.limited_since is None
    actor = SimpleNamespace(username="sudo", is_sudo=True)
    asyncio.run(admins.disable_users("owner", db, actor))
    first = row.disabled_since
    assert first
    asyncio.run(admins.disable_users("owner", db, actor))
    assert row.disabled_since == first
    asyncio.run(admins.enable_users("owner", db, actor))
    assert row.disabled_since is None
    assert not row.is_active


def test_protection_is_writable_only_by_sudo(db, monkeypatch):
    root = Admin(username="sudo", is_sudo=True)
    reseller = Admin(username="owner")
    db.add_all([root, reseller])
    db.commit()
    sudo = SimpleNamespace(id=root.id, username="sudo", is_sudo=True)
    owner = SimpleNamespace(
        id=reseller.id, username="owner", is_sudo=False, all_services_access=True
    )
    monkeypatch.setattr(users, "notify", AsyncMock())
    request = UserCreate(
        username="sample", expire_strategy="never", protected_from_cleanup=True
    )
    with pytest.raises(HTTPException) as exc:
        asyncio.run(users.add_user(request, db, owner, None))
    assert exc.value.status_code == 403
    response = asyncio.run(users.add_user(request, db, sudo, None))
    assert response.protected_from_cleanup
    assert response.disabled_since is response.limited_since is None
    row = db.get(User, response.id)
    row.admin = reseller
    db.commit()
    omitted = UserModify(username="sample", note="retain")
    asyncio.run(users.modify_user(row, omitted, db, owner, None))
    assert row.protected_from_cleanup
    remove = UserModify(username="sample", protected_from_cleanup=False)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(users.modify_user(row, remove, db, owner, None))
    assert exc.value.status_code == 403
    asyncio.run(users.modify_user(row, remove, db, sudo, None))
    assert not UserResponse.model_validate(row).protected_from_cleanup
    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            users.modify_user(
                row,
                UserModify(username="sample", protected_from_cleanup=True),
                db,
                owner,
                None,
            )
        )
    assert exc.value.status_code == 403


def test_bulk_expiry_deletion_skips_protected_users(db):
    actor = SimpleNamespace(username="sudo", is_sudo=True)
    for name, flag in [("kept", True), ("removed", False)]:
        db.add(
            User(
                username=name,
                expire_strategy="fixed_date",
                expire_date=datetime(2000, 1, 1),
                protected_from_cleanup=flag,
            )
        )
    db.commit()
    asyncio.run(users.delete_expired(1, db, actor, None))
    assert crud.get_user(db, "kept") is not None
    assert crud.get_user(db, "removed") is None


def test_legacy_expiry_cleanup_respects_owner_and_automatic_reset(db):
    actor = SimpleNamespace(id=1, username="owner", is_sudo=False)
    db.add_all([Admin(id=1, username="owner"), Admin(id=2, username="other")])
    for name, owner, reset in (
        ("own", 1, "no_reset"),
        ("monthly", 1, "month"),
        ("foreign", 2, "no_reset"),
    ):
        db.add(
            User(
                username=name,
                admin_id=owner,
                expire_strategy="fixed_date",
                expire_date=datetime(2000, 1, 1),
                data_limit_reset_strategy=reset,
            )
        )
    db.commit()
    with pytest.raises(HTTPException) as error:
        asyncio.run(users.delete_expired(-1, db, actor, None))
    assert error.value.status_code == 422
    asyncio.run(users.delete_expired(1, db, actor, None))
    assert crud.get_user(db, "own") is None
    assert crud.get_user(db, "monthly") is not None
    assert crud.get_user(db, "foreign") is not None
