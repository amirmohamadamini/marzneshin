"""Regression coverage for session changes and subscription key validation."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from app import dependencies
from app.utils import auth


@pytest.fixture
def admin_session(monkeypatch):
    monkeypatch.setattr(auth, "get_secret_key", lambda: "test-only" * 5)
    account = SimpleNamespace(
        username="alice", enabled=True, is_sudo=True, password_reset_at=None
    )
    monkeypatch.setattr(
        dependencies.crud, "get_admin", lambda db, name: account
    )
    return account, auth.create_admin_token(account.username, is_sudo=True)


def test_password_reset_revokes_earlier_session(admin_session):
    account, token = admin_session
    assert dependencies.get_admin(None, token).username == account.username
    account.password_reset_at = datetime.now(UTC).replace(
        tzinfo=None
    ) + timedelta(seconds=1)
    with pytest.raises(HTTPException) as error:
        dependencies.get_current_admin(dependencies.get_admin(None, token))
    assert error.value.status_code == 401
    assert error.value.headers["WWW-Authenticate"] == "Bearer"


def test_demoted_admin_loses_sudo_on_existing_session(admin_session):
    account, token = admin_session
    account.is_sudo = False
    admin = dependencies.get_current_admin(dependencies.get_admin(None, token))
    with pytest.raises(HTTPException) as error:
        dependencies.sudo_admin(admin)
    assert error.value.status_code == 403


@pytest.mark.parametrize("key", ["", "invalid", "abc"])
def test_invalid_or_mismatched_subscription_key(monkeypatch, key):
    user = SimpleNamespace(key="def")
    lookup = Mock(return_value=user)
    monkeypatch.setattr(dependencies.crud, "get_user", lookup)
    with pytest.raises(HTTPException) as error:
        dependencies.get_subscription_user("alice", key, None)
    assert error.value.status_code == 404
    if key == "abc":
        lookup.assert_called_once_with(None, "alice")
    else:
        lookup.assert_not_called()
