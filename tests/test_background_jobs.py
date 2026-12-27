"""One record that cannot be processed must not stop a job for the others."""

import asyncio
from datetime import datetime, timedelta
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import quotas
from app.db.models import (
    Admin,
    AdminQuota,
    Inbound,
    Node,
    PendingUsage,
    Service,
    User,
)
from app.tasks import (
    admin_quotas,
    data_usage_percent_reached as threshold,
)

# The package exports some functions under the names of their modules.
days_left = import_module("app.tasks.expire_days_reached")
record_usages = import_module("app.tasks.record_usages")
resets = import_module("app.tasks.reset_user_data_usage")
reviews = import_module("app.tasks.review_users")

LONG_AGO = datetime(2020, 1, 1)
# No model accepts this name, so sending or announcing this user fails.
BAD = {"id": 1, "username": "bad name", "key": "a1"}
GOOD = {"id": 2, "username": "good", "key": "a2"}


@pytest.fixture
def engine(monkeypatch):
    engine = create_engine("sqlite://")
    config = Config(attributes={"connection": engine})
    migrations = Path(__file__).resolve().parents[1] / "app/db/migrations"
    config.set_main_option("script_location", str(migrations))
    command.upgrade(config, "head")
    with Session(engine) as db:
        node = Node(id=11, name="node")
        service = Service(
            id=10,
            name="service",
            inbounds=[Inbound(tag="in", config="{}", node=node)],
        )
        db.add_all([node, service, Admin(id=1, username="owner"), Node(id=12)])
        db.commit()
    for module in (
        admin_quotas,
        days_left,
        record_usages,
        resets,
        reviews,
    ):
        monkeypatch.setattr(
            module, "GetDB", lambda: Session(engine, autoflush=False)
        )
    yield engine
    engine.dispose()


@pytest.fixture
def node(monkeypatch):
    """The node of every user. It remembers the last update of each."""
    node = SimpleNamespace(sent={}, accepts_updates=True)

    async def update_user(user, inbounds):
        node.sent[user.username] = list(inbounds)

    node.update_user = update_user
    monkeypatch.setattr(reviews.marznode, "nodes", {11: node})
    return node


@pytest.fixture
def notified(monkeypatch):
    names = []

    async def notify(action, user):
        names.append(user.username)

    for module in (reviews, days_left, threshold):
        monkeypatch.setattr(module, "notify", notify)
    return names


def add_users(engine, *rows, **common):
    with Session(engine) as db:
        service = db.get(Service, 10)
        db.add_all(
            User(**{**common, **row}, services=[service]) for row in rows
        )
        db.commit()


def run(job):
    async def task():
        await job()
        await asyncio.sleep(0)

    asyncio.run(task())


@pytest.mark.parametrize(
    "bad",
    [
        BAD,
        {**BAD, "username": "odd", "expire_strategy": "start_on_first_use"},
        {**BAD, "username": "odd", "expire_strategy": "fixed_date"},
    ],
)
def test_inactive_users_leave_the_nodes(engine, node, notified, bad):
    add_users(engine, bad, GOOD, enabled=False, activated=True)
    run(reviews.review_users)
    assert node.sent["good"] == []
    assert "good" in notified
    with Session(engine) as db:
        assert not db.get(User, 2).activated


@pytest.mark.parametrize("duration", [0, None, -5, -(2**62), 2**62])
def test_on_hold_users_start_to_expire(engine, node, notified, duration):
    add_users(
        engine,
        {**BAD, "username": "odd", "usage_duration": duration},
        {**GOOD, "usage_duration": 86400},
        expire_strategy="start_on_first_use",
        created_at=LONG_AGO,
        online_at=LONG_AGO + timedelta(days=1),
    )
    run(reviews.review_users)
    with Session(engine) as db:
        for user in db.get(User, 1), db.get(User, 2):
            assert user.expire_strategy == "fixed_date"
        assert timedelta(hours=23) < user.expire_date - datetime.utcnow()
        assert db.get(User, 1).expired is (duration != 2**62)


def test_on_hold_user_that_fails_is_skipped(engine, monkeypatch):
    add_users(
        engine,
        BAD,
        GOOD,
        expire_strategy="start_on_first_use",
        usage_duration=60,
        created_at=LONG_AGO,
        online_at=LONG_AGO,
    )
    real = Session.commit
    calls = iter([RuntimeError("first")])

    def commit(self):
        for error in calls:
            raise error
        real(self)

    monkeypatch.setattr(Session, "commit", commit)
    run(reviews.review_users)
    with Session(engine) as db:
        assert db.get(User, 1).expire_strategy == "start_on_first_use"
        assert db.get(User, 2).expire_strategy == "fixed_date"


def test_quota_suspension_reaches_every_user(engine, node):
    with Session(engine) as db:
        db.add(AdminQuota(admin_id=1, traffic_limit=1, used_traffic=1))
        db.commit()
    add_users(engine, BAD, GOOD, admin_id=1)
    run(admin_quotas.review_admin_quotas)
    assert node.sent == {"good": []}
    with Session(engine) as db:
        assert db.get(User, 1).activated  # tried again at the next review
        assert not db.get(User, 2).activated


def test_quota_warnings_and_summaries_survive_huge_limits(
    engine, node, monkeypatch
):
    manager = SimpleNamespace(send_notification=AsyncMock())
    monkeypatch.setattr(
        admin_quotas, "get_notification_manager", lambda: manager
    )
    huge = 2**63 - 1
    with Session(engine) as db:
        db.add_all(
            [
                AdminQuota(admin_id=1, mode="allocated", traffic_limit=100),
                Admin(id=2, username="second"),
                AdminQuota(admin_id=2, traffic_limit=100, used_traffic=90),
            ]
        )
        db.commit()
    add_users(
        engine,
        *({"username": f"user{i}", "key": f"b{i}"} for i in range(3)),
        {"username": "used", "key": "c", "used_traffic": 7},
        data_limit=huge,
        admin_id=1,
    )
    run(admin_quotas.review_admin_quotas)
    warned = [
        call.args[0].username
        for call in manager.send_notification.await_args_list
    ]
    assert warned == ["owner", "second"]
    with Session(engine) as db:
        reserved = quotas.summary(db, db.get(Admin, 1))["reserved_traffic"]
        assert reserved == 4 * huge - 7


def test_days_left_warnings_skip_a_bad_user(engine, notified, monkeypatch):
    monkeypatch.setattr(days_left, "_last_end", None)
    monkeypatch.setattr(days_left, "NOTIFY_DAYS_LEFT", 3)
    add_users(
        engine,
        BAD,
        GOOD,
        expire_strategy="fixed_date",
        expire_date=datetime.utcnow() + timedelta(days=3, seconds=-5),
    )
    run(days_left.expire_days_reached)
    assert notified == ["good"]
    assert days_left._last_end


def test_traffic_resets_continue_after_a_bad_user(engine, node):
    add_users(
        engine,
        BAD,
        GOOD,
        {**GOOD, "id": 3, "username": "huge", "key": "a3"},
        data_limit=2**63 - 1,
        used_traffic=2**63 - 1,
        activated=False,
        created_at=LONG_AGO,
        data_limit_reset_strategy="day",
    )
    run(resets.reset_user_data_usage)
    assert set(node.sent) == {"good", "huge"}
    with Session(engine) as db:
        assert db.get(User, 2).used_traffic == 0
        assert db.get(User, 2).activated


def test_traffic_is_recorded_when_a_notification_fails(
    engine, notified, monkeypatch
):
    monkeypatch.setattr(threshold, "get_notification_manager", object)
    monkeypatch.setattr(threshold, "NOTIFY_REACHED_USAGE_PERCENT", 80)
    add_users(engine, BAD, GOOD, used_traffic=70, data_limit=100)
    usage = [
        SimpleNamespace(uid=1, usage=15),
        SimpleNamespace(uid=2, usage=15),
    ]
    polled = SimpleNamespace(
        usage_coefficient=1, fetch_users_stats=AsyncMock(return_value=usage)
    )
    monkeypatch.setattr(record_usages.marznode, "nodes", {11: polled})
    run(record_usages.record_user_usages)
    assert notified == ["good"]
    with Session(engine) as db:
        assert db.get(User, 1).used_traffic == 85
        assert db.get(User, 2).used_traffic == 85
        assert db.get(PendingUsage, 11) is None


def pending(engine):
    add_users(engine, GOOD)
    with Session(engine) as db:
        for node_id, at in (11, LONG_AGO), (12, LONG_AGO + timedelta(days=1)):
            db.add(
                PendingUsage(
                    node_id=node_id,
                    token=str(node_id),
                    recorded_at=at,
                    raw=5,
                    samples=[{"uid": 2, "value": 5}],
                )
            )
        db.commit()


def fail_for_first_node(monkeypatch, error):
    write = record_usages._write_usage

    def write_or_fail(db, batches, now, recover):
        if batches[0].node_id == 11:
            raise error
        return write(db, batches, now, recover)

    monkeypatch.setattr(record_usages, "_write_usage", write_or_fail)


def test_saved_traffic_that_fails_blocks_only_its_node(engine, monkeypatch):
    pending(engine)
    fail_for_first_node(monkeypatch, RuntimeError("cannot be written"))
    assert asyncio.run(record_usages.drain_pending_usage()) == {11}
    with Session(engine) as db:
        assert db.get(PendingUsage, 11)
        assert db.get(PendingUsage, 12) is None
        assert db.get(User, 2).used_traffic == 5


def test_saved_traffic_can_still_be_cancelled(engine, monkeypatch):
    pending(engine)
    fail_for_first_node(monkeypatch, asyncio.CancelledError())
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(record_usages.drain_pending_usage())
