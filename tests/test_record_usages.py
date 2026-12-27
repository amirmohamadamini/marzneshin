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

from app.db.models import (
    Admin,
    AdminQuota,
    Inbound,
    Node,
    NodeUsage,
    NodeUserUsage,
    PendingUsage,
    Service,
    User,
)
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
    # Most samples here have no services. The check has its own tests below.
    monkeypatch.setattr(
        record_usages,
        "_served_users",
        lambda db, node_id, samples, now: samples,
    )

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


@pytest.mark.parametrize(
    "failure",
    ["transient", "persistent", "commit", "stage_commit", "stage_retry"],
)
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

    if failure in ("commit", "stage_commit"):
        commit = engine.dialect.do_commit

        def lose_reply(connection):
            nonlocal attempts
            attempts += 1
            commit(connection)
            if attempts == (1 if failure == "stage_commit" else 2):
                raise sqlite3.OperationalError("commit reply lost")

        monkeypatch.setattr(engine.dialect, "do_commit", lose_reply)
    else:

        @event.listens_for(engine, "after_cursor_execute")
        def fail_write(conn, cursor, statement, params, context, many):
            nonlocal attempts
            target = (
                "INSERT INTO pending_usage "
                if failure == "stage_retry"
                else "UPDATE node_user_usages "
            )
            if statement.startswith(target):
                attempts += 1
                if attempts == 1 or failure == "persistent":
                    raise OperationalError(
                        statement,
                        params,
                        sqlite3.OperationalError("database is locked"),
                    )

    async def record():
        if failure in ("transient", "stage_retry"):
            await record_usages.record_user_usages()
        else:
            with pytest.raises(OperationalError):
                await record_usages.record_user_usages()
        await asyncio.sleep(0)

    asyncio.run(record())
    node.fetch_users_stats.assert_awaited_once()
    assert attempts == (1 if failure == "stage_commit" else 2)
    assert notify.await_count == (
        1 if failure in ("transient", "stage_retry") else 0
    )
    with Session(engine) as db:
        user = db.get(User, 1)
        saved = failure not in ("persistent", "stage_commit")
        assert (db.get(PendingUsage, 11) is None) == saved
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
        user = db.get(User, 1)
        expected = 8 if missing == "node" else 3
        assert user.used_traffic == expected
        assert user.lifetime_used_traffic == expected
        assert db.get(PendingUsage, 73) is None
        totals = {
            row.node_id: row.downlink for row in db.scalars(select(NodeUsage))
        }
        assert totals == ({11: 3, 73: 5} if missing == "user" else {11: 3})
        assert db.scalars(select(NodeUserUsage.used_traffic)).all() == [3]


def test_recovery_respects_later_quota_reset(recorder_db, monkeypatch):
    engine, _ = recorder_db
    with Session(engine) as db:
        db.add(Node(id=11, name="first"))
        db.add(
            User(
                id=1,
                username="sample",
                key="sample-key",
                data_limit=100,
                lifetime_used_traffic=120,
            )
        )
        db.commit()
    asyncio.run(record_usages.get_users_stats(11, make_node(2, [(1, 45)])))
    newer = NOW + timedelta(hours=2)
    with Session(engine) as db:
        user = db.get(User, 1)
        user.traffic_reset_at = NOW + timedelta(hours=1)
        user.used_traffic = 5
        user.online_at = newer
        db.commit()
    notify = AsyncMock()
    monkeypatch.setattr(threshold, "get_notification_manager", object)
    monkeypatch.setattr(threshold, "notify", notify)

    asyncio.run(record_usages.drain_pending_usage())
    notify.assert_not_called()
    with Session(engine) as db:
        user = db.get(User, 1)
        assert user.used_traffic == 5
        assert user.lifetime_used_traffic == 210
        assert user.online_at == newer
        assert db.get(PendingUsage, 11) is None
        assert db.execute(
            select(NodeUsage.created_at, NodeUsage.downlink)
        ).one() == (HOUR, 45)
        assert db.execute(
            select(NodeUserUsage.created_at, NodeUserUsage.used_traffic)
        ).one() == (HOUR, 90)


def test_staging_failure_applies_healthy_samples_before_raising(
    recorder_db, monkeypatch
):
    engine, _ = recorder_db
    with Session(engine) as db:
        db.add_all(
            [
                Node(id=11, name="one"),
                Node(id=12, name="two"),
                User(id=1, username="sample", key="sample-key"),
            ]
        )
        db.commit()
    nodes = {11: make_node(1, [(1, 7)]), 12: make_node(2, [(1, 9)])}
    monkeypatch.setattr(record_usages.marznode, "nodes", nodes)

    @event.listens_for(engine, "before_cursor_execute")
    def fail_stage(conn, cursor, statement, params, context, many):
        if (
            statement.startswith("INSERT INTO pending_usage ")
            and params[0] == 11
        ):
            raise OperationalError(
                statement, params, sqlite3.OperationalError("locked")
            )

    with pytest.raises(OperationalError):
        asyncio.run(record_usages.record_user_usages())
    for node in nodes.values():
        node.fetch_users_stats.assert_awaited_once()
    with Session(engine) as db:
        assert db.scalar(select(PendingUsage.node_id)) is None
        user = db.get(User, 1)
        assert user.used_traffic == user.lifetime_used_traffic == 18
        assert db.execute(
            select(NodeUsage.node_id, NodeUsage.downlink)
        ).one() == (12, 9)
        assert db.execute(
            select(NodeUserUsage.node_id, NodeUserUsage.used_traffic)
        ).one() == (12, 18)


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


def test_poll_failure_is_logged_without_details(
    recorder_db, monkeypatch, caplog
):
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


def test_poll_propagates_cancellation(recorder_db, monkeypatch):
    node = make_node(1, [])
    node.fetch_users_stats.side_effect = asyncio.CancelledError
    monkeypatch.setattr(record_usages.marznode, "nodes", {11: node})
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(record_usages.record_user_usages())


def test_pending_usage_recovery_is_idempotent(recorder_db, monkeypatch):
    engine, _ = recorder_db
    with Session(engine) as db:
        db.add_all(
            [
                Node(id=11, name="first"),
                User(id=1, username="sample", key="sample-key"),
            ]
        )
        db.commit()
    node = make_node(2, [(1, 7)])
    batch = asyncio.run(record_usages.get_users_stats(11, node))
    # Simulate a fresh recorder after the process stopped before applying.
    monkeypatch.setattr(record_usages.marznode, "nodes", {})
    asyncio.run(record_usages.record_user_usages())
    newer = asyncio.run(record_usages.get_users_stats(11, node))
    assert asyncio.run(record_usages._save_usage([batch], NOW))
    with Session(engine) as db:
        assert db.get(PendingUsage, 11).token == newer.token
        assert db.get(User, 1).used_traffic == 14
    asyncio.run(record_usages.drain_pending_usage())
    asyncio.run(record_usages.drain_pending_usage())
    assert node.fetch_users_stats.await_count == 2
    with Session(engine) as db:
        assert db.get(PendingUsage, 11) is None
        assert db.get(User, 1).used_traffic == 28
        assert db.scalar(select(NodeUsage.downlink)) == 14
        assert db.scalar(select(NodeUserUsage.used_traffic)) == 28


@pytest.mark.parametrize("mode", ["actual", "allocated"])
def test_saved_traffic_stays_with_original_owner(recorder_db, mode):
    engine, _ = recorder_db
    with Session(engine) as db:
        db.add(Node(id=11, name="first"))
        for owner in (1, 2):
            db.add(Admin(id=owner, username=f"owner{owner}"))
            db.add(
                AdminQuota(
                    admin_id=owner,
                    mode=mode,
                    traffic_limit=1000,
                    reset_at=HOUR,
                )
            )
        for uid in (1, 2):
            db.add(
                User(
                    id=uid,
                    username=f"sample{uid}",
                    key=f"key{uid}",
                    admin_id=1,
                    data_limit=100,
                )
            )
        db.commit()
    batch = asyncio.run(
        record_usages.get_users_stats(11, make_node(2, [(1, 3), (2, 4)]))
    )
    with Session(engine) as db:
        db.get(User, 1).admin_id = 2
        db.delete(db.get(User, 2))
        db.commit()
    asyncio.run(record_usages.drain_pending_usage())
    # A worker holding the previous token cannot charge it again.
    asyncio.run(record_usages._save_usage([batch], NOW))
    with Session(engine) as db:
        first = db.get(AdminQuota, 1)
        assert first.used_traffic == first.lifetime_used_traffic == 14
        assert db.get(AdminQuota, 2).used_traffic == 0
        assert db.get(User, 1).used_traffic == 6
    asyncio.run(record_usages.get_users_stats(11, make_node(1, [(1, 9)])))
    with Session(engine) as db:
        db.get(AdminQuota, 2).reset_at = NOW + timedelta(hours=1)
        db.commit()
    asyncio.run(record_usages.drain_pending_usage())
    with Session(engine) as db:
        second = db.get(AdminQuota, 2)
        assert second.used_traffic == 0
        assert second.lifetime_used_traffic == 9
        assert db.get(AdminQuota, 1).used_traffic == 14


def test_unmetered_samples_are_not_billed_retroactively(recorder_db):
    engine, _ = recorder_db
    with Session(engine) as db:
        db.add_all(
            [
                Node(id=11, name="first"),
                Admin(id=1, username="owner"),
                User(id=1, username="sample", key="sample-key", admin_id=1),
            ]
        )
        db.commit()
    asyncio.run(record_usages.get_users_stats(11, make_node(1, [(1, 9)])))
    with Session(engine) as db:
        db.add(AdminQuota(admin_id=1, mode="actual", reset_at=HOUR))
        db.commit()
    asyncio.run(record_usages.drain_pending_usage())
    with Session(engine) as db:
        assert db.get(AdminQuota, 1).lifetime_used_traffic == 0
        assert db.get(User, 1).used_traffic == 9


def test_admin_traffic_batches_and_monthly_rollover(recorder_db, monkeypatch):
    engine, statements = recorder_db
    with Session(engine) as db:
        db.add(Node(id=11, name="first"))
        db.add(Admin(id=1, username="owner"))
        db.add(
            AdminQuota(
                admin_id=1,
                monthly=True,
                reset_at=NOW - timedelta(days=31),
                used_traffic=50,
                lifetime_used_traffic=70,
            )
        )
        db.add_all(
            User(id=i, username=f"user{i}", key=f"key{i}", admin_id=1)
            for i in range(1, 1002)
        )
        db.commit()
        db.connection().connection.driver_connection.setlimit(
            sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 999
        )
    node = make_node(2, [(i, 1) for i in range(1, 1002)])
    monkeypatch.setattr(record_usages.marznode, "nodes", {11: node})
    statements.clear()
    asyncio.run(record_usages.record_user_usages())
    assert sum("JOIN admin_quotas" in sql for sql in statements) == 2
    with Session(engine) as db:
        quota = db.get(AdminQuota, 1)
        assert quota.used_traffic == 2002
        assert quota.lifetime_used_traffic == 2072
        assert quota.reset_at == datetime(2026, 1, 1)


def test_sudo_promotion_before_replay_skips_billing(recorder_db):
    engine, _ = recorder_db
    with Session(engine) as db:
        db.add_all(
            [
                Node(id=11, name="first"),
                Admin(id=1, username="owner"),
                AdminQuota(admin_id=1, reset_at=HOUR),
                User(id=1, username="sample", key="sample-key", admin_id=1),
            ]
        )
        db.commit()
    asyncio.run(record_usages.get_users_stats(11, make_node(1, [(1, 9)])))
    with Session(engine) as db:
        db.get(Admin, 1).is_sudo = True
        db.commit()
    asyncio.run(record_usages.drain_pending_usage())
    with Session(engine) as db:
        assert db.get(AdminQuota, 1).lifetime_used_traffic == 0
        assert db.get(User, 1).used_traffic == 9


def test_downgrade_requires_empty_pending_table(recorder_db):
    engine, _ = recorder_db
    config = Config(attributes={"connection": engine})
    config.set_main_option(
        "script_location",
        str(Path(__file__).resolve().parents[1] / "app/db/migrations"),
    )
    asyncio.run(record_usages.get_users_stats(11, make_node(1, [(1, 5)])))
    with pytest.raises(RuntimeError, match="Drain pending"):
        command.downgrade(config, "57eba0a293f2")
    with Session(engine) as db:
        assert db.get(PendingUsage, 11).raw == 5
    asyncio.run(record_usages.drain_pending_usage())
    command.downgrade(config, "57eba0a293f2")
    command.upgrade(config, "head")


def test_blocked_sample_does_not_stop_other_nodes(recorder_db, monkeypatch):
    engine, _ = recorder_db
    with Session(engine) as db:
        db.add_all(
            [
                Node(id=11, name="one"),
                Node(id=12, name="two"),
                User(id=1, username="sample", key="sample-key"),
            ]
        )
        db.commit()
    first = make_node(1, [(1, 7)])
    second = make_node(1, [(1, 9)])
    asyncio.run(record_usages.get_users_stats(11, first))
    monkeypatch.setattr(
        record_usages.marznode, "nodes", {11: first, 12: second}
    )
    original = record_usages._write_usage

    def fail_one(db, batches, now, recover):
        if batches[0].node_id == 11:
            raise record_usages.StaleDataError()
        return original(db, batches, now, recover)

    monkeypatch.setattr(record_usages, "_write_usage", fail_one)
    asyncio.run(record_usages.record_user_usages())
    first.fetch_users_stats.assert_awaited_once()
    second.fetch_users_stats.assert_awaited_once()
    with Session(engine) as db:
        assert db.get(PendingUsage, 11).raw == 7
        assert db.get(PendingUsage, 12) is None
        assert db.get(User, 1).used_traffic == 9


def test_cleanup_limit_date_starts_only_on_crossing(recorder_db):
    engine, _ = recorder_db
    with Session(engine) as db:
        db.add(Node(id=11, name="first"))
        db.add(
            User(
                id=1,
                username="sample",
                key="key",
                data_limit=10,
                used_traffic=6,
            )
        )
        db.commit()

    def charge(amount):
        asyncio.run(
            record_usages.get_users_stats(11, make_node(1, [(1, amount)]))
        )
        asyncio.run(record_usages.drain_pending_usage())
        with Session(engine) as db:
            return db.get(User, 1).limited_since

    assert charge(3) is None
    crossing = charge(1)
    assert crossing is not None
    assert charge(5) == crossing
    with Session(engine) as db:
        user = db.get(User, 1)
        user.used_traffic = 0
        user.traffic_reset_at = datetime.utcnow()
        db.commit()
        assert user.limited_since is None


REAL_SERVED_USERS = record_usages._served_users


@pytest.fixture
def served(recorder_db, monkeypatch):
    """Node 11 serves user 1, and served user 2 until an hour ago."""
    monkeypatch.setattr(record_usages, "_served_users", REAL_SERVED_USERS)
    engine, _ = recorder_db
    with Session(engine) as db:
        inbound = Inbound(id=5, tag="in", config="{}", node_id=11)
        service = Service(id=6, name="plan", inbounds=[inbound])
        db.add_all([Node(id=11, name="first"), Node(id=12, name="second")])
        db.flush()
        db.add(service)
        db.add_all(
            [
                User(id=1, username="now", key="a1", services=[service]),
                User(id=2, username="before", key="a2"),
                User(id=3, username="never", key="a3"),
                User(id=4, username="long-ago", key="a4"),
            ]
        )
        db.flush()
        for uid, node_id, age in ((2, 11, 1), (3, 12, 1), (4, 11, 48)):
            db.add(
                NodeUserUsage(
                    user_id=uid,
                    node_id=node_id,
                    created_at=HOUR - timedelta(hours=age),
                    used_traffic=1,
                )
            )
        db.commit()
    return engine


def poll(monkeypatch, coefficient, samples):
    node = make_node(coefficient, samples)
    monkeypatch.setattr(record_usages.marznode, "nodes", {11: node})
    asyncio.run(record_usages.record_user_usages())


def used(engine):
    with Session(engine) as db:
        rows = db.execute(select(User.id, User.used_traffic).order_by(User.id))
        return dict(rows.all())


def test_node_counts_traffic_only_for_its_users(served, monkeypatch, caplog):
    samples = [(uid, 10) for uid in (1, 2, 3, 4, 99)]
    poll(monkeypatch, 1, samples)
    assert used(served) == {1: 10, 2: 10, 3: 0, 4: 0}
    assert "traffic for 3 users it does not serve" in caplog.text
    with Session(served) as db:
        recorded = select(NodeUserUsage.user_id).where(
            NodeUserUsage.created_at == HOUR
        )
        assert set(db.scalars(recorded)) == {1, 2}
        assert not db.scalar(select(PendingUsage.node_id))
        # The node's own total still shows what it reported.
        assert db.scalar(select(NodeUsage.downlink)) == 50


LIMIT = record_usages.MAX_USER_SAMPLE


@pytest.mark.parametrize(
    "coefficient,bad",
    [
        (1, [(1, LIMIT + 1)]),
        (1, [(1, 2**64 - 1)]),
        # The limit holds for the counted traffic of one user in one reply.
        (4, [(1, LIMIT // 2)]),
        (1, [(1, LIMIT // 2 + 1)] * 2),
    ],
)
def test_impossible_traffic_is_ignored(
    served, monkeypatch, caplog, coefficient, bad
):
    poll(monkeypatch, coefficient, [*bad, (2, 10)])
    assert used(served) == {1: 0, 2: 10 * coefficient, 3: 0, 4: 0}
    assert "impossible traffic for 1 users" in caplog.text


def test_largest_possible_traffic_counts(served, monkeypatch):
    poll(monkeypatch, 1, [(1, LIMIT)])
    assert used(served)[1] == LIMIT


def test_impossible_node_total_is_ignored(served, monkeypatch):
    monkeypatch.setattr(record_usages, "MAX_NODE_SAMPLE", 15)
    poll(monkeypatch, 1, [(1, 8), (2, 8)])
    assert used(served) == {1: 0, 2: 0, 3: 0, 4: 0}


def test_saved_sample_with_impossible_traffic_is_ignored(served, monkeypatch):
    with Session(served) as db:
        # Saved by an older panel.
        db.add(
            PendingUsage(
                node_id=11,
                token="old",
                recorded_at=NOW,
                raw=2**62,
                samples=[
                    {"uid": 1, "value": 2**62},
                    {"uid": 2, "value": 10},
                    {"uid": 3, "value": -5},
                ],
            )
        )
        db.commit()
    monkeypatch.setattr(record_usages.marznode, "nodes", {})
    asyncio.run(record_usages.record_user_usages())
    assert used(served) == {1: 0, 2: 10, 3: 0, 4: 0}
    with Session(served) as db:
        assert not db.scalar(select(PendingUsage.node_id))
        assert db.scalar(select(NodeUsage.downlink)) == 0
