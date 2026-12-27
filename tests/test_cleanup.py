import asyncio
import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI, HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db.models import Admin, AdminQuota, Service, User
from app.dependencies import get_db
from app.routes import api_router, cleanup
from app.utils import auth

OLD = datetime(2000, 1, 1)
DISABLED = dict(status="disabled", months=1, admin_id=None, service_id=None)
ALL = dict(DISABLED, status="all", months=None, admin_id=2)


@pytest.fixture
def engine(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'cleanup.sqlite3'}")
    config = Config(attributes={"connection": engine})
    config.set_main_option(
        "script_location",
        str(Path(__file__).resolve().parents[1] / "app/db/migrations"),
    )
    command.upgrade(config, "head")
    with Session(engine) as db:
        db.add_all(
            [
                Admin(id=1, username="root", is_sudo=True),
                Admin(id=2, username="owner"),
                Admin(id=3, username="other"),
                Admin(id=4, username="suspended"),
                AdminQuota(admin_id=4, traffic_limit=10, used_traffic=10),
            ]
        )
        service = Service(id=10, name="first")

        def add(uid, owner=2, **fields):
            db.add(
                User(
                    id=uid,
                    username=f"user{uid}",
                    key=f"key{uid}",
                    admin_id=owner,
                    **fields,
                )
            )

        disabled = dict(enabled=False, disabled_since=OLD)
        limited = dict(data_limit=5, used_traffic=5, limited_since=OLD)
        add(1, services=[service], **disabled)
        add(2, **disabled)
        add(3, owner=3, services=[service], **disabled)
        add(4, owner=4, **disabled)
        add(5, protected_from_cleanup=True, **disabled)
        add(6, removed=True, **disabled)
        add(7, enabled=False, disabled_since=None, created_at=OLD)
        add(
            8,
            enabled=False,
            disabled_since=datetime.utcnow() - timedelta(days=1),
        )
        add(9, **limited)
        add(10, data_limit_reset_strategy="month", **limited)
        add(
            11,
            data_limit=5,
            used_traffic=5,
            limited_since=None,
            created_at=OLD,
        )
        add(12, expire_strategy="FIXED_DATE", expire_date=OLD)
        add(13, used_traffic=42, lifetime_used_traffic=54)
        db.commit()
    yield engine
    engine.dispose()


@pytest.fixture
def post(engine, monkeypatch):
    monkeypatch.setattr(auth, "get_secret_key", lambda: "cleanup-test-key")
    app = FastAPI()
    app.include_router(api_router)

    def session():
        with Session(engine, autoflush=False) as db:
            yield db

    app.dependency_overrides[get_db] = session

    def request(endpoint, payload, username="root"):
        headers = [(b"content-type", b"application/json")]
        if username:
            token = auth.create_admin_token(
                username, None, is_sudo=username == "root"
            )
            headers.append((b"authorization", f"Bearer {token}".encode()))
        messages = []

        async def receive():
            return {
                "type": "http.request",
                "body": json.dumps(payload).encode(),
            }

        async def send(message):
            messages.append(message)

        asyncio.run(
            app(
                {
                    "type": "http",
                    "method": "POST",
                    "path": f"/api/cleanup/{endpoint}",
                    "query_string": b"",
                    "headers": headers,
                },
                receive,
                send,
            )
        )
        return messages[0]["status"], json.loads(messages[1]["body"])

    return request


def preview(post, filters):
    status, data = post("preview", filters)
    assert status == 200, data
    assert data["token"]
    return data


def execution(filters, data, ids):
    return dict(
        filters=filters,
        token=data["token"],
        ids=ids,
        confirm_count=len(ids),
        confirm_admin="owner" if filters["status"] == "all" else None,
    )


def removed(engine):
    with Session(engine) as db:
        return set(db.scalars(select(User.id).where(User.removed)))


def test_cleanup_requires_sudo_for_both_steps(post, engine):
    payload = execution(DISABLED, preview(post, DISABLED), [1])
    for endpoint, body in [("preview", DISABLED), ("execute", payload)]:
        assert post(endpoint, body, None)[0] == 401
        assert post(endpoint, body, "owner")[0] == 403
    assert removed(engine) == {6}


def test_cleanup_status_age_and_service_filters(post, engine):
    for filters, expected in [
        (DISABLED, {1, 2, 3}),
        (dict(DISABLED, admin_id=2, service_id=10), {1}),
        (dict(DISABLED, status="limited"), {9}),
        (dict(DISABLED, status="expired"), {12}),
    ]:
        data = preview(post, filters)
        assert {item["id"] for item in data["items"]} == expected
        for item in data["items"]:
            assert item["username"] == f"user{item['id']}"
            assert item["admin_username"] == (
                "other" if item["id"] == 3 else "owner"
            )
            assert item["status"] == filters["status"]
            assert item["since"].startswith("2000-01-01")
            assert "key" not in item
    assert removed(engine) == {6}


def test_cleanup_all_requires_owner_and_exact_confirmation(post, engine):
    for invalid in [
        dict(ALL, admin_id=None),
        dict(ALL, months=1),
        dict(DISABLED, months=0),
        dict(DISABLED, months=121),
    ]:
        assert post("preview", invalid)[0] == 422
    data = preview(post, ALL)
    ids = {item["id"] for item in data["items"]}
    assert 13 in ids and data["active"] == 1
    assert ids.isdisjoint({3, 4, 5, 6, 10})
    assert data["excluded"] >= 2
    assert preview(post, dict(ALL, admin_id=4))["items"] == []
    payload = execution(ALL, data, [13])
    for name in (None, "other", "OWNER"):
        assert post("execute", dict(payload, confirm_admin=name))[0] == 422
    assert post("execute", dict(payload, confirm_count=2))[0] == 422
    for selection in ([], [13, 13], list(range(1, 202))):
        assert post("execute", execution(ALL, data, selection))[0] == 422
    assert removed(engine) == {6}
    assert post("execute", payload) == (
        200,
        {"deleted": 1, "pending_nodes": 0},
    )
    assert removed(engine) == {6, 13}
    with Session(engine) as db:
        deleted = db.get(User, 13)
        assert not deleted.activated and deleted.username is None
        assert (deleted.used_traffic, deleted.lifetime_used_traffic) == (
            42,
            54,
        )
    assert post("execute", payload)[0] == 409


def test_cleanup_rejects_tampering_and_stale_preview_atomically(post, engine):
    filters = dict(DISABLED, admin_id=2)
    data = preview(post, filters)
    payload = execution(filters, data, [1, 2])
    assert post("execute", dict(payload, token="malformed"))[0] == 422
    for change in [
        dict(filters=DISABLED),
        dict(filters=dict(filters, months=2)),
        dict(ids=[1, 3]),
        dict(ids=[1, 5]),
        dict(ids=[1, 999]),
        dict(token=data["token"].split(".")[0] + "." + "0" * 64),
    ]:
        assert post("execute", dict(payload, **change))[0] == 409
    with Session(engine) as db:
        db.get(User, 2).protected_from_cleanup = True
        db.commit()
    assert post("execute", execution(filters, data, [1]))[0] == 409
    assert post("execute", payload)[0] == 409
    assert removed(engine) == {6}
    fresh = preview(post, filters)
    assert post("execute", execution(filters, fresh, [1])) == (
        200,
        {"deleted": 1, "pending_nodes": 0},
    )
    assert removed(engine) == {1, 6}


def test_preview_expires_even_if_users_unchanged(post, engine, monkeypatch):
    from app.routes import cleanup

    data = preview(post, DISABLED)
    issued = int(data["token"].split(".")[0])
    monkeypatch.setattr(cleanup, "time", lambda: issued + 301)
    assert post("execute", execution(DISABLED, data, [1]))[0] == 409
    assert removed(engine) == {6}


def test_calendar_month_cutoff_clamps_to_last_day():
    from app.routes.cleanup import _cutoff

    assert _cutoff(datetime(2024, 8, 31, 12), 6) == datetime(2024, 2, 29, 12)


def test_cleanup_reports_pending_nodes_after_commit(engine, post, monkeypatch):
    from app import marznode
    from app.db.models import Node, Inbound

    with Session(engine) as db:
        node = Node(id=11, name="fixture")
        db.add(node)
        db.get(Service, 10).inbounds = [
            Inbound(tag=tag, node=node, config="{}")
            for tag in ("first", "second")
        ]
        db.commit()

    async def sync(node_ids):
        assert node_ids == {11}
        assert removed(engine) == {1, 6}
        return 1

    monkeypatch.setattr(marznode.operations, "resync_nodes", sync)
    data = preview(post, DISABLED)
    assert post("execute", execution(DISABLED, data, [1])) == (
        200,
        {"deleted": 1, "pending_nodes": 1},
    )


def test_refused_cleanup_ends_the_transaction(post, engine):
    data = preview(post, DISABLED)
    request = cleanup.Selection(**execution(DISABLED, data, [1, 2]))
    with Session(engine) as db:
        db.get(User, 1).enabled = True
        db.commit()
    with Session(engine) as db:
        with pytest.raises(HTTPException) as error:
            cleanup._remove(db, request, 1)
        assert error.value.status_code == 409
        assert not db.in_transaction()
