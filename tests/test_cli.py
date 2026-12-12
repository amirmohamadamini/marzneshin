from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from app.db.quotas import QuotaError
from cli import admin, user


@pytest.fixture
def db(monkeypatch):
    session = Mock()
    for module in (admin, user):
        monkeypatch.setattr(module, "GetDB", lambda: nullcontext(session))
    return session


def test_admin_create_uses_env_without_echoing_password(db, monkeypatch):
    create = Mock()
    monkeypatch.setattr(admin.crud, "create_admin", create)
    password = "only-for-cli-test"
    result = CliRunner().invoke(
        admin.app,
        ["create", "--username", "owner", "--no-sudo"],
        env={"MARZBAN_ADMIN_PASSWORD": password},
    )
    assert result.exit_code == 0, result.output
    assert password not in result.output
    create.assert_called_once()
    session, data = create.call_args.args
    assert session is db
    assert data.username == "owner" and data.is_sudo is False
    assert data.password == password


@pytest.mark.parametrize("confirm", [False, True])
def test_owner_transfer_cancel_or_quota_rejection(db, monkeypatch, confirm):
    account = SimpleNamespace(admin=SimpleNamespace(username="old"))
    owner = SimpleNamespace(username="new")
    transfer = Mock(side_effect=QuotaError("quota_user_limit"))
    monkeypatch.setattr(user.crud, "get_user", Mock(return_value=account))
    monkeypatch.setattr(user.crud, "get_admin", Mock(return_value=owner))
    monkeypatch.setattr(user.crud, "set_owner", transfer)
    result = CliRunner().invoke(
        user.app,
        ["set-owner", "--username", "alice", "--owner", "new"],
        input="y\n" if confirm else "n\n",
    )
    assert result.exit_code != 0
    assert "successfully" not in result.output
    db.commit.assert_not_called()
    if confirm:
        transfer.assert_called_once_with(db, account, owner)
        db.rollback.assert_called_once_with()
        assert "quota_user_limit" in result.output
    else:
        transfer.assert_not_called()
        assert "Aborted" in result.output
