from alembic import command
from alembic.config import Config
from datetime import datetime
import base64
import json
from urllib.parse import urlsplit

import yaml

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from app.db.models import Admin, User, InboundHost
from app.utils import share
from cli import user, subscription


@pytest.fixture
def runner(monkeypatch):
    engine = create_engine("sqlite://")
    cfg = Config(attributes={"connection": engine})
    cfg.set_main_option("script_location", "app/db/migrations")
    command.upgrade(cfg, "head")
    for module in (user, subscription, share):
        monkeypatch.setattr(module, "GetDB", lambda: Session(engine))
    with Session(engine) as db:
        owner = Admin(
            username="owner", subscription_url_prefix="https://example.org"
        )
        db.add_all(
            [
                owner,
                Admin(username="other"),
                User(
                    username="alice",
                    key="0123456789abcdef0123456789abcdef",
                    admin=owner,
                ),
                User(
                    username="bravo",
                    key="beta",
                    enabled=False,
                    expire_strategy="fixed_date",
                    expire_date=datetime(2024, 1, 1),
                ),
                InboundHost(
                    remark="fixture",
                    address="example.org",
                    host_protocol="trojan",
                    host_network="tcp",
                    password="test",
                    port=443,
                    universal=True,
                ),
            ]
        )
        db.commit()

    def invoke(app, *args, ok=True):
        result = CliRunner().invoke(app, list(args), env={"COLUMNS": "240"})
        if ok and result.exception:
            raise result.exception
        assert (result.exit_code == 0) == ok, result.output
        return result.stdout.strip()

    yield invoke
    engine.dispose()


def test_list(runner):
    def users(*args, **kwargs):
        return runner(user.app, "list", *args, **kwargs)

    assert "alice" in users("--status", "active", "--admin", "owner")
    assert "alice" not in users("--status", "inactive")
    assert "bravo" in users(
        "-u", "alice", "--username", "bravo", "-o", "1", "-l", "1"
    )
    assert "bravo" not in users("--offset", "0", "--limit", "1")
    users("--owner", "missing", ok=False)
    users("--limit", "0", ok=False)
    users("-o", "-1", ok=False)
    runner(user.app, "set-owner", "-u", "alice", "--admin", "other", "-y")
    assert "alice" in users("--owner", "other")
    runner(
        user.app,
        "set-owner",
        "--username",
        "alice",
        "--owner",
        "owner",
        "--yes",
    )
    assert "alice" in users("--owner", "owner")


def test_subscription(runner, tmp_path):
    app = subscription.app
    assert (
        runner(app, "get-link", "-u", "alice")
        == "https://example.org/sub/alice/0123456789abcdef0123456789abcdef"
    )
    runner(app, "get-link", "--username", "missing", ok=False)
    args = ("get-config", "--username", "alice")
    links = runner(app, *args, "--format", "v2ray")
    assert urlsplit(links).hostname == "example.org"
    assert (
        base64.b64decode(runner(app, *args, "-f", "links", "--base64"))
        .decode()
        .strip()
        == links
    )
    for fmt in ("clash", "clash-meta"):
        config = yaml.safe_load(runner(app, *args, "-f", fmt))
        assert config["proxies"][0]["server"] == "example.org"
    for fmt in ("xray", "sing-box"):
        config = json.loads(runner(app, *args, "-f", fmt))
        assert config
        assert "fixture" in json.dumps(config)
    output = tmp_path / "config"
    runner(app, *args, "-f", "links", "-o", str(output))
    assert output.stat().st_mode & 0o777 == 0o600
    runner(app, *args, "-f", "clash", "--output", str(output), ok=False)
    assert output.read_text().strip() == links
