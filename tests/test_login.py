"""Admin login: failed attempt limit, password length and token masking."""

import asyncio
import logging
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from uvicorn import Config

from app import marzneshin
from app.models.admin import AdminCreate, AdminPartialModify, _hash_password
from app.routes import admin as routes


@pytest.fixture
def clock(monkeypatch):
    now = SimpleNamespace(value=1000.0)
    monkeypatch.setattr(routes, "monotonic", lambda: now.value)
    monkeypatch.setattr(routes, "_failed_logins", {})
    return now


@pytest.fixture
def login(monkeypatch, clock):
    account = SimpleNamespace(
        username="admin", is_sudo=True, hashed_password=_hash_password("short")
    )
    monkeypatch.setattr(
        routes.crud,
        "get_admin",
        # Like MySQL, find the account regardless of case.
        lambda db, name: account if name.lower() == "admin" else None,
    )
    monkeypatch.setattr(routes, "create_admin_token", lambda *a, **k: "jwt")
    # bcrypt itself is covered by test_passwords.py and would slow this down.
    monkeypatch.setattr(
        routes.AdminInDB, "verify_password", lambda self, p: p == "short"
    )
    monkeypatch.setattr(
        routes.AdminInDB,
        "model_validate",
        lambda a: routes.AdminInDB(**vars(a)),
    )

    def attempt(password="wrong", username="admin", ip="192.0.2.1"):
        request = SimpleNamespace(client=SimpleNamespace(host=ip))
        form = SimpleNamespace(username=username, password=password)
        try:
            routes.admin_token(request, form, Mock())
        except HTTPException as error:
            return error.status_code
        return 200

    return attempt


def test_tenth_failure_blocks_that_ip_and_username(login, clock):
    assert [login() for _ in range(10)] == [401] * 10
    assert login() == 429
    assert login("short") == 429
    assert login("short", "ADMIN") == 429  # the same account
    assert login("short", ip="192.0.2.2") == 200
    assert login(username="someone") == 401
    clock.value += 299
    assert login("short") == 429
    clock.value += 2
    assert login("short") == 200


def test_ipv6_addresses_count_by_their_64_network(login):
    results = [login(ip=f"2001:db8:0:1::{i:x}") for i in range(1, 12)]
    assert results == [401] * 10 + [429]
    assert login(ip="2001:db8:0:1:ffff:ffff:ffff:ffff") == 429
    assert login(ip="2001:db8:0:2::1") == 401


def test_ipv4_mapped_addresses_count_as_ipv4(login):
    assert [login(ip="::ffff:192.0.2.1") for _ in range(10)] == [401] * 10
    assert login(ip="192.0.2.1") == 429
    assert login(ip="::ffff:192.0.2.2") == 401


def test_ipv6_zone_is_ignored(login):
    for i in range(10):
        assert login(ip=f"fe80::1%eth{i}") == 401
    assert login(ip="fe80::1") == 429


@pytest.mark.parametrize("ip", [None, "", "testclient", "192.0.2.1:443"])
def test_other_client_values_count_as_they_are(login, ip):
    assert [login(ip=ip) for _ in range(11)] == [401] * 10 + [429]
    assert login(ip="unrelated") == 401


def test_success_clears_the_count(login):
    for _ in range(3):
        assert [login() for _ in range(9)] == [401] * 9
        assert login("short") == 200
    assert not routes._failed_logins


def test_old_entries_are_dropped_and_memory_is_bounded(
    login, clock, monkeypatch
):
    for i in range(50):
        login(username=f"name-{i}")
    login(username="x" * 5000)
    assert len(routes._failed_logins) == 51
    assert max(len(name) for _, name in routes._failed_logins) == 64
    clock.value += 301
    login()
    assert list(routes._failed_logins) == [("192.0.2.1", "admin")]
    monkeypatch.setattr(routes, "LOGIN_MAX_TRACKED", 5)
    for i in range(50):
        login(username=f"name-{i}")
    assert len(routes._failed_logins) <= 6


def test_missing_client_address_is_accepted(login, monkeypatch):
    # uvicorn has no client address on a Unix socket.
    form = SimpleNamespace(username="admin", password="short")
    token = routes.admin_token(SimpleNamespace(client=None), form, Mock())
    assert token.access_token == "jwt"


def test_short_passwords_are_refused_only_when_set(login):
    for model in (AdminCreate, AdminPartialModify):
        values = dict(username="sample", is_sudo=False)
        with pytest.raises(ValidationError):
            model(**values, password="1234567")
        assert model(**values, password="12345678").password
    assert AdminPartialModify(password=None).password is None
    assert login("short") == 200


def test_token_is_masked_in_web_server_logs():
    Config(app=None)  # resets uvicorn's logging, as in main()
    marzneshin.hide_tokens_in_logs()
    lines = []

    class Keep(logging.Handler):
        def emit(self, record):
            lines.append(self.format(record))

    names = ("uvicorn.error", "uvicorn.access")
    keep = Keep()
    # The access formatter unpacks five arguments and must still work.
    keep.setFormatter(
        logging.getLogger("uvicorn.access").handlers[0].formatter
    )
    try:
        logging.getLogger("uvicorn.access").addHandler(keep)
        logging.getLogger("uvicorn.access").info(
            '%s - "%s %s HTTP/%s" %d',
            "192.0.2.1:1",
            "GET",
            "/api/x?token=ey.secret.sig&a=1",
            "1.1",
            200,
        )
        logging.getLogger("uvicorn.access").removeHandler(keep)
        keep.setFormatter(None)
        logging.getLogger("uvicorn.error").addHandler(keep)
        logging.getLogger("uvicorn.error").error(
            '%s - "WebSocket %s" [accepted]',
            ("192.0.2.1", 1),
            "/api/nodes/1/xray/logs?a=1&token=ey.secret.sig",
        )
        logging.getLogger("uvicorn.error").error("GET /?token=ey.secret.sig")
    finally:
        for name in names:
            logger = logging.getLogger(name)
            logger.removeHandler(keep)
            for f in list(logger.filters):
                logger.removeFilter(f)
    assert len(lines) == 3
    assert "secret" not in "".join(lines)
    assert "/api/x?token=***&a=1" in lines[0] and "200" in lines[0]
    assert lines[1].endswith('logs?a=1&token=***" [accepted]')


@pytest.mark.parametrize(
    "trusted,seen", [("172.18.0.2", "192.0.2.1"), ("*", "203.0.113.9")]
)
def test_proxy_guide_matches_uvicorn(monkeypatch, trusted, seen):
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", trusted)
    clients = []

    async def app(scope, receive, send):
        clients.append(scope["client"][0])

    config = Config(app, log_config=None)
    config.load()
    scope = {
        "type": "http",
        "client": ("172.18.0.2", 50000),
        # The visitor sent the first value, the proxy added the real address.
        "headers": [(b"x-forwarded-for", b"203.0.113.9, 192.0.2.1")],
    }
    asyncio.run(config.loaded_app(scope, None, None))
    assert clients == [seen]
    guide = Path(__file__).resolve().parents[1] / "docs/migration.md"
    text = guide.read_text(encoding="utf-8")
    assert "FORWARDED_ALLOW_IPS=*" not in text
    assert "Never set `FORWARDED_ALLOW_IPS` to `*`" in text
