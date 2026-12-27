"""Regression coverage for session changes and subscription key validation."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import jwt
import pytest
from fastapi import HTTPException

from app import dependencies
from app.utils import auth


@pytest.fixture
def admin_session(monkeypatch):
    monkeypatch.setattr(auth, "get_secret_key", lambda: "test-only" * 5)
    account = SimpleNamespace(
        username="alice",
        enabled=True,
        is_sudo=True,
        password_reset_at=None,
        hashed_password="$2b$12$first",
    )
    monkeypatch.setattr(
        dependencies.crud, "get_admin", lambda db, name: account
    )
    return account, auth.create_admin_token(
        account.username, account.hashed_password, is_sudo=True
    )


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


def test_session_ends_when_another_password_is_stored(admin_session):
    account, token = admin_session
    account.hashed_password = "$2b$12$second"
    assert dependencies.get_admin(None, token) is None
    account.hashed_password = "$2b$12$first"
    assert dependencies.get_admin(None, token)


def test_session_of_an_older_panel_needs_a_new_login(admin_session):
    account, token = admin_session
    secret = auth.get_secret_key()
    claims = jwt.decode(token, secret, algorithms=["HS256"])
    # The hash itself must not leave the panel.
    assert "first" not in str(claims)
    # An older panel ignores the new claim and still finds its own.
    assert {"sub", "access", "iat"} <= claims.keys()
    del claims["cred"]
    old = jwt.encode(claims, secret, algorithm="HS256")
    assert dependencies.get_admin(None, old) is None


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
