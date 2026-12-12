import asyncio
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.db.models import Node, NodeUsage, NodeUserUsage, User
from app.models.notification import UserNotification
from app.tasks import data_usage_percent_reached as threshold
from app.tasks import record_usages


NOW = datetime(2026, 1, 7, 12, 34, 56, 123456)
HOUR = datetime(2026, 1, 7, 12)


@pytest.fixture
def recorder_db(monkeypatch):
    engine = create_engine("sqlite://")
    config = Config(attributes={"connection": engine})
    migrations = (
        Path(__file__).resolve().parents[1] / "app" / "db" / "migrations"
    )
    config.set_main_option("script_location", str(migrations))
    command.upgrade(config, "head")

    class FrozenDateTime(datetime):
        @classmethod
        def utcnow(cls):
            return NOW

    statements = []

    @event.listens_for(engine, "before_cursor_execute")
    def capture_sql(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    monkeypatch.setattr(record_usages, "datetime", FrozenDateTime)
    monkeypatch.setattr(record_usages, "GetDB", lambda: Session(engine))
    monkeypatch.setattr(threshold, "NOTIFY_REACHED_USAGE_PERCENT", 80)

    yield engine, statements
    engine.dispose()


def make_node(coefficient, samples):
    return SimpleNamespace(
        usage_coefficient=coefficient,
        fetch_users_stats=AsyncMock(
            return_value=[
                SimpleNamespace(uid=uid, usage=usage) for uid, usage in samples
            ]
        ),
    )


def test_usage_accounting_skips_notification_query_without_channels(
    recorder_db, monkeypatch
):
    engine, statements = recorder_db
    previous_hour = HOUR - timedelta(hours=1)
    with Session(engine) as db:
        db.add_all(
            [
                Node(id=11, name="first"),
                Node(id=12, name="second"),
                User(
                    id=1,
                    username="first-user",
                    key="first-key",
                    used_traffic=75,
                    lifetime_used_traffic=155,
                    data_limit=100,
                ),
                User(
                    id=2,
                    username="second-user",
                    key="second-key",
                    used_traffic=10,
                    lifetime_used_traffic=15,
                ),
                NodeUsage(node_id=11, created_at=HOUR, downlink=9, uplink=2),
                NodeUserUsage(
                    user_id=1, node_id=11, created_at=HOUR, used_traffic=8
                ),
                NodeUserUsage(
                    user_id=2,
                    node_id=11,
                    created_at=previous_hour,
                    used_traffic=20,
                ),
            ]
        )
        db.commit()

    monkeypatch.setattr(
        record_usages.marznode,
        "nodes",
        {
            11: make_node(0.5, [(1, 3), (1, 3), (2, 3), (2, 3)]),
            12: make_node(2, [(1, 2), (2, 1)]),
        },
    )

    def missing_manager():
        raise ValueError("No notification services provided.")

    monkeypatch.setattr(threshold, "get_notification_manager", missing_manager)
    notify = AsyncMock()
    monkeypatch.setattr(threshold, "notify", notify)

    statements.clear()
    asyncio.run(record_usages.record_user_usages())

    assert not any("FROM users" in statement for statement in statements)
    notify.assert_not_called()
    with Session(engine) as db:
        assert [
            (
                user.id,
                user.used_traffic,
                user.lifetime_used_traffic,
                user.online_at,
            )
            for user in db.scalars(select(User).order_by(User.id)).unique()
        ] == [(1, 81, 161, NOW), (2, 14, 19, NOW)]
        assert {
            (row.node_id, row.created_at): (row.downlink, row.uplink)
            for row in db.scalars(select(NodeUsage))
        } == {(11, HOUR): (21, 2), (12, HOUR): (3, 0)}
        assert {
            (row.node_id, row.user_id, row.created_at): row.used_traffic
            for row in db.scalars(select(NodeUserUsage))
        } == {
            (11, 1, HOUR): 10,
            (11, 2, HOUR): 2,
            (11, 2, previous_hour): 20,
            (12, 1, HOUR): 4,
            (12, 2, HOUR): 2,
        }


def test_usage_threshold_batches_queries_and_records_traffic_once(
    recorder_db, monkeypatch
):
    engine, statements = recorder_db
    user_ids = range(1, 621)
    crossing_ids = {1, 300, 301, 620}
    starting_traffic = dict.fromkeys(crossing_ids, 79)
    starting_traffic.update({2: 78, 3: 80, 4: 81, 5: 79, 6: 79, 7: 79, 8: 77})
    custom_limits = {5: None, 6: 0, 7: -1}
    with Session(engine) as db:
        db.add(Node(id=11, name="first"))
        db.add_all(
            User(
                id=uid,
                username=f"user{uid}",
                key=f"key{uid}",
                used_traffic=starting_traffic.get(uid, 0),
                lifetime_used_traffic=100,
                data_limit=custom_limits.get(uid, 100),
            )
            for uid in user_ids
        )
        db.commit()
        db.connection().connection.driver_connection.setlimit(
            sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 999
        )

    monkeypatch.setattr(
        record_usages.marznode,
        "nodes",
        {11: make_node(1, [(uid, 2) for uid in user_ids])},
    )
    monkeypatch.setattr(threshold, "get_notification_manager", object)
    notify = AsyncMock()
    monkeypatch.setattr(threshold, "notify", notify)

    async def record():
        await record_usages.record_user_usages()
        await asyncio.sleep(0)

    statements.clear()
    asyncio.run(record())

    assert sum("CASE WHEN" in statement for statement in statements) > 1
    assert notify.await_count == len(crossing_ids)
    assert {
        (
            call.kwargs["action"],
            call.kwargs["user"].id,
            call.kwargs["user"].used_traffic,
            call.kwargs["user"].lifetime_used_traffic,
        )
        for call in notify.await_args_list
    } == {
        (UserNotification.Action.reached_usage_percent, uid, 81, 100)
        for uid in crossing_ids
    }
    with Session(engine) as db:
        assert {
            user.id: (user.used_traffic, user.lifetime_used_traffic)
            for user in db.scalars(select(User)).unique()
        } == {uid: (starting_traffic.get(uid, 0) + 2, 102) for uid in user_ids}


@pytest.mark.parametrize("failure", ["transient", "persistent", "commit"])
def test_usage_write_failures(recorder_db, monkeypatch, failure):
    engine, _ = recorder_db
    with Session(engine) as db:
        db.add(Node(id=11, name="first"))
        db.add(
            User(
                id=1,
                username="sample",
                key="sample-key",
                used_traffic=79,
                lifetime_used_traffic=100,
                data_limit=100,
            )
        )
        db.commit()

    node = make_node(2, [(1, 3)])
    monkeypatch.setattr(record_usages.marznode, "nodes", {11: node})
    monkeypatch.setattr(threshold, "get_notification_manager", object)
    notify = AsyncMock()
    monkeypatch.setattr(threshold, "notify", notify)
    attempts = 0

    if failure == "commit":
        commit = engine.dialect.do_commit

        def lose_reply(connection):
            nonlocal attempts
            attempts += 1
            commit(connection)
            raise sqlite3.OperationalError("commit reply lost")

        monkeypatch.setattr(engine.dialect, "do_commit", lose_reply)
    else:

        @event.listens_for(engine, "after_cursor_execute")
        def fail_write(conn, cursor, statement, params, context, many):
            nonlocal attempts
            if statement.startswith("UPDATE node_user_usages "):
                attempts += 1
                if attempts == 1 or failure == "persistent":
                    raise OperationalError(
                        statement,
                        params,
                        sqlite3.OperationalError("database is locked"),
                    )

    async def record():
        if failure == "transient":
            await record_usages.record_user_usages()
        else:
            with pytest.raises(OperationalError):
                await record_usages.record_user_usages()
        await asyncio.sleep(0)

    asyncio.run(record())
    node.fetch_users_stats.assert_awaited_once()
    assert attempts == (1 if failure == "commit" else 2)
    assert notify.await_count == (1 if failure == "transient" else 0)
    with Session(engine) as db:
        user = db.get(User, 1)
        saved = failure != "persistent"
        assert user.used_traffic == (85 if saved else 79)
        assert user.lifetime_used_traffic == (106 if saved else 100)
        assert db.scalars(select(NodeUsage.downlink)).all() == (
            [3] if saved else []
        )
        assert db.scalars(select(NodeUserUsage.used_traffic)).all() == (
            [6] if saved else []
        )


@pytest.mark.parametrize("missing", ["node", "user"])
def test_missing_record_does_not_discard_other_nodes_traffic(
    recorder_db, monkeypatch, caplog, missing
):
    engine, _ = recorder_db
    with Session(engine) as db:
        db.add(Node(id=11, name="first"))
        if missing == "user":
            db.add(Node(id=73, name="second"))
        db.add(User(id=1, username="sample", key="sample-key", used_traffic=0))
        db.commit()
        db.connection().exec_driver_sql("PRAGMA foreign_keys=ON")

    uid = 2 if missing == "user" else 1
    nodes = {11: make_node(1, [(1, 3)]), 73: make_node(1, [(uid, 5)])}
    monkeypatch.setattr(record_usages.marznode, "nodes", nodes)
    asyncio.run(record_usages.record_user_usages())
    assert "73" in caplog.text
    for node in nodes.values():
        node.fetch_users_stats.assert_awaited_once()
    with Session(engine) as db:
        assert db.get(User, 1).used_traffic == 3
        totals = {
            row.node_id: row.downlink for row in db.scalars(select(NodeUsage))
        }
        assert totals == ({11: 3, 73: 5} if missing == "user" else {11: 3})
        assert db.scalars(select(NodeUserUsage.used_traffic)).all() == [3]


@pytest.mark.parametrize("valid", [True, False], ids=["mixed", "all-missing"])
def test_missing_users_preserve_node_total_and_valid_usage(
    recorder_db, monkeypatch, caplog, valid
):
    engine, _ = recorder_db
    with Session(engine) as db:
        db.add(Node(id=73, name="sample"))
        db.add(
            User(
                id=1,
                username="sample",
                key="sample-key",
                used_traffic=7,
                lifetime_used_traffic=20,
            )
        )
        db.commit()
        db.connection().exec_driver_sql("PRAGMA foreign_keys=ON")

    samples = [(1 if valid else 98, 100), (99, 5)]
    node = make_node(2, samples)
    monkeypatch.setattr(record_usages.marznode, "nodes", {73: node})
    asyncio.run(record_usages.record_user_usages())

    node.fetch_users_stats.assert_awaited_once()
    assert "73" in caplog.text
    assert "user" in caplog.text.lower()
    with Session(engine) as db:
        user = db.get(User, 1)
        amount = 200 if valid else 0
        assert user.used_traffic == 7 + amount
        assert user.lifetime_used_traffic == 20 + amount
        assert user.online_at == (NOW if valid else None)
        assert [
            (row.node_id, row.created_at, row.downlink)
            for row in db.scalars(select(NodeUsage))
        ] == [(73, HOUR, 105)]
        assert [
            (row.node_id, row.user_id, row.created_at, row.used_traffic)
            for row in db.scalars(select(NodeUserUsage))
        ] == ([(73, 1, HOUR, 200)] if valid else [])


def test_poll_failure_is_logged_without_details(monkeypatch, caplog):
    node = make_node(1, [])
    node.fetch_users_stats.side_effect = ConnectionError("private details")
    healthy = make_node(1, [])
    monkeypatch.setattr(
        record_usages.marznode, "nodes", {73: node, 11: healthy}
    )
    asyncio.run(record_usages.record_user_usages())
    healthy.fetch_users_stats.assert_awaited_once()
    assert "73" in caplog.text
    assert "private details" not in caplog.text


def test_poll_propagates_cancellation(monkeypatch):
    node = make_node(1, [])
    node.fetch_users_stats.side_effect = asyncio.CancelledError
    monkeypatch.setattr(record_usages.marznode, "nodes", {11: node})
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(record_usages.record_user_usages())
