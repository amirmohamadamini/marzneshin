import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.db import crud
from app.db.models import Admin, Node, NodeUserUsage, User
from app.dependencies import get_db
from app.models.user import UserExpireStrategy
from app.routes import api_router
from app.utils import auth


NOW = datetime(2026, 1, 7, 12, 30)
TODAY = NOW.replace(hour=0, minute=0)
THIS_HOUR = NOW.replace(minute=0)


def timestamp(value):
    return int(value.replace(tzinfo=timezone.utc).timestamp())


@pytest.fixture(scope="module")
def statistics_engine(tmp_path_factory):
    database = tmp_path_factory.mktemp("statistics") / "statistics.sqlite3"
    engine = create_engine(f"sqlite:///{database}")
    config = Config(attributes={"connection": engine})
    migrations = (
        Path(__file__).resolve().parents[1] / "app" / "db" / "migrations"
    )
    config.set_main_option("script_location", str(migrations))
    command.upgrade(config, "head")

    with Session(engine) as db:
        db.add_all(
            [
                Admin(id=1, username="root", is_sudo=True),
                Admin(id=2, username="alice"),
                Admin(id=3, username="bob"),
                Admin(id=4, username="empty"),
                Node(id=11, name="first"),
                Node(id=12, name="second"),
            ]
        )
        db.add_all(
            [
                User(
                    id=1,
                    username="alice-active",
                    admin_id=2,
                    online_at=NOW - timedelta(seconds=15),
                    used_traffic=9_000,
                ),
                User(
                    id=2,
                    username="alice-limited",
                    admin_id=2,
                    data_limit=100,
                    used_traffic=100,
                ),
                User(
                    id=3,
                    username="bob-expired",
                    admin_id=3,
                    expire_strategy=UserExpireStrategy.FIXED_DATE,
                    expire_date=datetime(2000, 1, 1),
                    data_limit=100,
                    used_traffic=100,
                    online_at=NOW - timedelta(seconds=29),
                ),
                User(
                    id=4,
                    username="alice-removed",
                    admin_id=2,
                    removed=True,
                    expire_strategy=UserExpireStrategy.START_ON_FIRST_USE,
                    online_at=NOW,
                ),
                User(id=5, username="unowned"),
                User(
                    id=6,
                    username="bob-on-hold-disabled",
                    admin_id=3,
                    enabled=False,
                    expire_strategy=UserExpireStrategy.START_ON_FIRST_USE,
                    online_at=NOW - timedelta(seconds=30),
                ),
                User(
                    id=7,
                    username="bob-on-hold-active",
                    admin_id=3,
                    expire_strategy=UserExpireStrategy.START_ON_FIRST_USE,
                    online_at=NOW - timedelta(seconds=31),
                ),
            ]
        )
        db.add_all(
            NodeUserUsage(
                user_id=user_id,
                node_id=node_id,
                created_at=created_at,
                used_traffic=traffic,
            )
            for user_id, node_id, created_at, traffic in [
                (1, 11, TODAY - timedelta(days=6, seconds=1), 400),
                (1, 11, TODAY - timedelta(days=6), 40),
                (1, 11, THIS_HOUR - timedelta(days=1, minutes=1), 8),
                (1, 11, THIS_HOUR - timedelta(hours=23), 10),
                (1, 12, THIS_HOUR, 20),
                (2, 12, THIS_HOUR, 5),
                (2, None, THIS_HOUR, 4),
                (3, 11, THIS_HOUR, 30),
                (4, 11, THIS_HOUR, 9),
                (5, 11, THIS_HOUR, 11),
                (1, 12, NOW + timedelta(minutes=1), 300),
            ]
        )
        db.commit()

    yield engine
    engine.dispose()


@pytest.fixture
def stats_request(statistics_engine, monkeypatch):
    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            if tz is None:
                return NOW
            return NOW.replace(tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(crud, "datetime", FrozenDateTime)
    monkeypatch.setattr(auth, "get_secret_key", lambda: "statistics-test-key")

    def test_db():
        with Session(statistics_engine) as db:
            yield db

    app = FastAPI()
    app.include_router(api_router)
    app.dependency_overrides[get_db] = test_db

    def request(username="root", *, stats="overview", **params):
        headers = []
        if username is not None:
            token = auth.create_admin_token(
                username, is_sudo=username == "root"
            )
            headers.append((b"authorization", f"Bearer {token}".encode()))
        messages = []

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            messages.append(message)

        asyncio.run(
            app(
                {
                    "type": "http",
                    "method": "GET",
                    "path": f"/api/system/stats/{stats}",
                    "query_string": urlencode(params).encode(),
                    "headers": headers,
                },
                receive,
                send,
            )
        )
        return messages[0]["status"], json.loads(messages[1]["body"])

    return request


def test_sudo_overview_aggregates_usage_and_status_counts(stats_request):
    status, data = stats_request()

    assert status == 200
    assert data["traffic"] == 137
    assert [(row["username"], row["traffic"]) for row in data["users"]] == [
        ("alice-active", 78),
        ("bob-expired", 30),
        ("unowned", 11),
        ("alice-limited", 9),
    ]
    assert [
        (row["id"], row["name"], row["traffic"]) for row in data["nodes"]
    ] == [
        (11, "first", 108),
        (12, "second", 25),
        (None, None, 4),
    ]
    admins = {row["id"]: row for row in data["admins"]}
    assert {key: row["traffic"] for key, row in admins.items()} == {
        1: 0,
        2: 96,
        3: 30,
        4: 0,
        None: 11,
    }
    assert admins[2] == {
        "id": 2,
        "username": "alice",
        "total": 2,
        "active": 1,
        "online": 1,
        "expired": 0,
        "limited": 1,
        "traffic": 96,
    }
    assert admins[3]["expired"] == 1
    assert admins[None]["total"] == 1
    assert data["series"] == [
        {
            "timestamp": timestamp(TODAY - timedelta(days=6 - i)),
            "traffic": value,
        }
        for i, value in enumerate([40, 0, 0, 0, 0, 18, 79])
    ]


def test_sudo_admin_filter_keeps_admin_comparison(stats_request):
    _, unfiltered = stats_request()
    status, data = stats_request(admin_id=2)

    assert status == 200
    assert data["admins"] == unfiltered["admins"]
    assert data["traffic"] == 96
    assert sum(row["traffic"] for row in data["series"]) == 96
    assert {row["username"] for row in data["users"]} == {
        "alice-active",
        "alice-limited",
    }
    assert {row["id"]: row["traffic"] for row in data["nodes"]} == {
        11: 67,
        12: 25,
        None: 4,
    }
    assert stats_request(admin_id=999)[0] == 404


def test_non_sudo_overview_only_exposes_own_statistics(stats_request):
    status, data = stats_request("alice")

    assert status == 200
    assert [row["id"] for row in data["admins"]] == [2]
    assert {row["username"] for row in data["users"]} == {
        "alice-active",
        "alice-limited",
    }
    assert data["nodes"] == []
    assert data["traffic"] == 96
    assert [row["traffic"] for row in data["series"]] == [
        40,
        0,
        0,
        0,
        0,
        18,
        38,
    ]
    assert stats_request("alice", admin_id=2) == (200, data)
    assert stats_request("alice", admin_id=3)[0] == 403
    assert stats_request("alice", admin_id=999)[0] == 403
    assert stats_request(None)[0] == 401


def test_one_day_overview_has_24_utc_hourly_buckets(stats_request):
    status, data = stats_request(days=1)

    assert status == 200
    assert data["traffic"] == 89
    assert data["series"] == [
        {
            "timestamp": timestamp(THIS_HOUR - timedelta(hours=23 - i)),
            "traffic": value,
        }
        for i, value in enumerate([10] + [0] * 22 + [79])
    ]


@pytest.mark.parametrize("days", [30, 90])
def test_long_overview_windows_use_utc_days(stats_request, days):
    status, data = stats_request(days=days)

    assert status == 200
    assert data["traffic"] == 537
    assert [row["timestamp"] for row in data["series"]] == [
        timestamp(TODAY - timedelta(days=days - 1 - i)) for i in range(days)
    ]


@pytest.mark.parametrize("days", [0, 2, 91, "week"])
def test_overview_rejects_unsupported_windows(stats_request, days):
    assert stats_request(days=days)[0] == 422


@pytest.mark.parametrize(
    "username, expected",
    [
        ("root", (6, 3, 2, 1, 2, 2)),
        ("alice", (2, 1, 0, 0, 1, 1)),
        ("bob", (3, 1, 2, 1, 1, 1)),
        ("empty", (0, 0, 0, 0, 0, 0)),
    ],
)
def test_users_stats_counts_visible_users_in_one_query(
    stats_request, statistics_engine, username, expected
):
    user_queries = []

    def record_user_query(conn, cursor, statement, params, context, many):
        statement = " ".join(statement.lower().split())
        if statement.startswith("select count(") and "from users" in statement:
            user_queries.append(statement)

    event.listen(statistics_engine, "before_cursor_execute", record_user_query)
    try:
        status, data = stats_request(username, stats="users")
    finally:
        event.remove(
            statistics_engine, "before_cursor_execute", record_user_query
        )

    assert status == 200
    keys = ("total", "active", "on_hold", "expired", "limited", "online")
    assert data == dict(zip(keys, expected, strict=True))
    assert len(user_queries) == 1


def test_users_stats_requires_authentication(stats_request):
    assert stats_request(None, stats="users")[0] == 401
