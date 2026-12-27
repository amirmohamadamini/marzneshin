"""The panel's own SQLite engine under parallel subscription requests."""

import os
import subprocess
import sys

import pytest

PARALLEL = """
import asyncio

from sqlalchemy import event, inspect

from app.db import GetDB, crud
from app.db.base import engine
from app.db.models import InboundHost, User
from app.marzneshin import app

with GetDB() as db:
    db.add(User(username="alice", key="a" * 32))
    db.add(
        InboundHost(
            remark="host",
            address="host.example.com",
            host_protocol="vless",
            host_network="tcp",
            port=443,
            uuid="8a5a4b0e-6d3c-4d63-9d0f-0f1a2b3c4d5e",
            universal=True,
        )
    )
    db.commit()


async def get():
    sent = []

    async def receive():
        return {"type": "http.request", "body": b""}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "method": "GET",
        "path": f"/sub/alice/{'a' * 32}/links",
        "query_string": b"",
        "headers": [],
        "scheme": "http",
        "server": ("test", 80),
    }
    try:
        await app(scope, receive, send)
    except Exception as error:
        return type(error).__name__
    return sent[0]["status"], b"vless://" in sent[1]["body"]


async def main():
    return await asyncio.gather(*(get() for _ in range(40)))


# Recording the visit needs no connection besides the request's own.
with GetDB() as db:
    user = crud.get_user(db, "alice")
    before = engine.pool.checkedout()
    checkouts = []
    event.listen(engine, "checkout", lambda *a: checkouts.append(1))
    crud.update_user_sub(db, user, "agent")
    assert not checkouts and engine.pool.checkedout() <= before
    assert "username" not in inspect(user).expired_attributes

results = asyncio.run(main())
assert results == [(200, True)] * 40, results
"""


def run(*args, url):
    return subprocess.run(
        [sys.executable, "-W", "ignore", *args],
        env={**os.environ, "SQLALCHEMY_DATABASE_URL": url},
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_parallel_links_requests_do_not_exhaust_the_pool(tmp_path):
    url = f"sqlite:///{tmp_path / 'panel.sqlite3'}"
    migrated = run("-m", "alembic", "upgrade", "head", url=url)
    assert migrated.returncode == 0, migrated.stderr[-500:]
    result = run("-c", PARALLEL, url=url)
    assert result.returncode == 0, result.stderr[-500:]


@pytest.mark.parametrize("url", ["sqlite://", "sqlite:///:memory:"])
def test_in_memory_database_still_loads(url):
    # Its pool type refuses max_overflow.
    result = run("-c", "import app.db.base", url=url)
    assert result.returncode == 0, result.stderr[-500:]
