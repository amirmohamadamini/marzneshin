"""Role and ownership boundaries exercised through the real API dependencies."""

import asyncio
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi_pagination import add_pagination
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.models import (
    Admin,
    AdminQuota,
    Node,
    NodeUserUsage,
    Service,
    User,
)
from app import dependencies
from app.db import crud
from app.dependencies import get_db
from app.models.admin import AdminPartialModify
from app.models.user import InvalidExpiry
from app.marzneshin import invalid_admin, invalid_expiry
from app.models.admin import InvalidAdmin
from app.routes import api_router
from app.utils import auth

USAGE_HOUR = datetime(2026, 1, 7, 12)


@pytest.fixture(scope="module")
def engine(tmp_path_factory):
    path = tmp_path_factory.mktemp("permissions") / "panel.sqlite3"
    engine = create_engine(f"sqlite:///{path}")
    config = Config(attributes={"connection": engine})
    config.set_main_option(
        "script_location",
        str(Path(__file__).resolve().parents[1] / "app/db/migrations"),
    )
    command.upgrade(config, "head")
    with Session(engine) as db:
        assigned = Service(id=10, name="assigned")
        db.add_all(
            [
                assigned,
                Service(id=11, name="other"),
                Admin(id=1, username="root", is_sudo=True),
                Admin(id=2, username="owner", services=[assigned]),
                Admin(
                    id=3,
                    username="viewer",
                    modify_users_access=False,
                    all_services_access=True,
                ),
                Admin(id=4, username="inactive", enabled=False),
                Admin(id=5, username="otherroot", is_sudo=True),
                AdminQuota(admin_id=2, traffic_limit=100, used_traffic=17),
                User(
                    id=1,
                    username="first",
                    key="abc",
                    admin_id=2,
                    services=[assigned],
                    protected_from_cleanup=True,
                ),
                User(
                    id=2,
                    username="second",
                    key="def",
                    admin_id=3,
                    services=[assigned],
                    used_traffic=12,
                    note="private note",
                    sub_last_user_agent="agent/1",
                ),
                # No owner: only sudo admins may open this user.
                User(id=3, username="ownerless", key="fed"),
                Node(id=21, name="node"),
                NodeUserUsage(
                    user_id=2,
                    node_id=21,
                    created_at=USAGE_HOUR,
                    used_traffic=12,
                ),
            ]
        )
        db.commit()
    yield engine
    engine.dispose()


@pytest.fixture(scope="module")
def api(engine):
    app = FastAPI()
    app.include_router(api_router)
    add_pagination(app)

    def session():
        with Session(engine, autoflush=False) as db:
            yield db

    app.dependency_overrides[get_db] = session
    app.add_exception_handler(InvalidExpiry, invalid_expiry)
    app.add_exception_handler(InvalidAdmin, invalid_admin)
    return app


@pytest.fixture
def call(api, monkeypatch):
    monkeypatch.setattr(auth, "get_secret_key", lambda: "permissions-fixture")

    def request(actor, path, method="GET", body=None):
        headers = [(b"content-type", b"application/json")]
        if actor:
            token = auth.create_admin_token(
                actor, None, is_sudo=actor in {"root", "otherroot"}
            )
            headers.append((b"authorization", f"Bearer {token}".encode()))
        messages = []
        route, _, query = path.partition("?")

        async def receive():
            return {"type": "http.request", "body": json.dumps(body).encode()}

        async def send(message):
            messages.append(message)

        asyncio.run(
            api(
                {
                    "type": "http",
                    "method": method,
                    "path": route if route[0] == "/" else f"/api/{route}",
                    "query_string": query.encode(),
                    "headers": headers,
                    "scheme": "http",
                    "server": ("test", 80),
                },
                receive,
                send,
            )
        )
        return messages[0]["status"], json.loads(messages[1]["body"])

    return request


@pytest.mark.parametrize(
    "path",
    [
        "admins",
        "nodes",
        "system/settings/subscription",
        "system/stats/admins",
        "system/stats/nodes",
        "services/10/users",
        "services/10/inbounds",
        "admins/owner/users",
    ],
)
def test_sudo_only_reads(call, path):
    assert call(None, path)[0] == 401
    assert call("owner", path)[0] == 403
    assert call("viewer", path)[0] == 403


@pytest.mark.parametrize(
    "path", ["users", "services", "admins/current", "system/stats/users"]
)
def test_disabled_admin_cannot_use_existing_session(call, path):
    assert call("inactive", path)[0] == 401


@pytest.mark.parametrize(
    "actor,users,services",
    [
        ("owner", {"first"}, {10}),
        ("viewer", {"second"}, {10, 11}),
        ("root", {"first", "second", "ownerless"}, {10, 11}),
    ],
)
def test_user_ownership_is_independent_of_service_permissions(
    call, actor, users, services
):
    status, page = call(actor, "users")
    assert status == 200
    assert {row["username"] for row in page["items"]} == users
    status, page = call(actor, "services")
    assert status == 200
    assert {row["id"] for row in page["items"]} == services
    for service_id in (10, 11):
        assert call(actor, f"services/{service_id}")[0] == (
            200 if service_id in services else 403
        )


@pytest.mark.parametrize(
    "actor,visible_ids", [("owner", {1}), ("viewer", {2}), ("root", {1, 2})]
)
def test_shared_service_membership_respects_user_ownership(
    call, actor, visible_ids
):
    status, page = call(actor, "services")
    assert status == 200
    shared = next(item for item in page["items"] if item["id"] == 10)
    assert set(shared["user_ids"]) == visible_ids
    status, detail = call(actor, "services/10")
    assert status == 200
    assert set(detail["user_ids"]) == visible_ids


def test_user_detail_and_owner_filter(call):
    assert call("owner", "users/first")[0] == 200
    assert call("viewer", "users/first")[0] == 403
    assert call("owner", "users/second/usage")[0] == 403
    path = "users?owner_username=viewer"
    assert call("owner", path)[0] == 403
    status, page = call("root", path)
    assert status == 200
    assert [row["username"] for row in page["items"]] == ["second"]


@pytest.mark.parametrize("actor", ["owner", "viewer"])
def test_cross_owner_and_modify_disabled_writes_leave_user_unchanged(
    call, engine, actor
):
    for action in ("disable", "reset", "revoke_sub"):
        assert call(actor, f"users/second/{action}", "POST")[0] == 403
    assert (
        call(
            actor,
            "users/second",
            "PUT",
            {"username": "second", "note": "changed"},
        )[0]
        == 403
    )
    assert call(actor, "users/second", "DELETE")[0] == 403
    with Session(engine) as db:
        user = db.get(User, 2)
        assert user.enabled and not user.removed
        assert user.key == "def" and user.used_traffic == 12
        assert user.note == "private note"


def test_owner_cannot_transfer_or_unprotect_own_user(call, engine):
    assert (
        call("owner", "users/first/set-owner?admin_username=viewer", "PUT")[0]
        == 403
    )
    assert (
        call(
            "owner",
            "users/first",
            "PUT",
            {"username": "first", "protected_from_cleanup": False},
        )[0]
        == 403
    )
    with Session(engine) as db:
        user = db.get(User, 1)
        assert user.protected_from_cleanup and user.admin_id == 2


def test_quota_visible_to_owner_and_sudo_but_only_sudo_can_write(call):
    path = "admins/owner/quota"
    status, quota = call("owner", path)
    assert status == 200 and quota["used_traffic"] == 17
    assert call("root", path) == (200, quota)
    assert call("viewer", path)[0] == 403
    assert call("owner", "system/stats/users")[1]["quota"] == quota
    assert call("viewer", "system/stats/users")[1]["quota"] is None
    settings = dict(
        mode="actual",
        traffic_limit=200,
        user_limit=None,
        expires_at=None,
        monthly=False,
        warning_percent=80,
    )
    assert call("owner", path, "PUT", settings)[0] == 403
    assert call("owner", path + "/reset", "POST")[0] == 403
    assert call("owner", path) == (200, quota)


def test_sudo_cannot_manage_another_sudo_account(call, engine):
    path = "admins/otherroot"
    assert call("root", path)[0] == 200
    assert call("root", path, "PUT", {"is_sudo": False})[0] == 403
    assert call("root", path + "/disable_users", "POST")[0] == 403
    assert call("root", path, "DELETE")[0] == 403
    with Session(engine) as db:
        assert db.get(Admin, 5).is_sudo


def test_protected_user_creation_is_sudo_only(call, engine):
    user = dict(
        username="protected",
        expire_strategy="never",
        protected_from_cleanup=True,
    )
    assert call("owner", "users", "POST", user)[0] == 403
    with Session(engine) as db:
        assert not db.query(User).filter_by(username="protected").first()


def test_creating_users_needs_modify_access(call, engine):
    user = dict(username="created", expire_strategy="never")
    assert call("viewer", "users", "POST", user)[0] == 403
    with Session(engine) as db:
        assert not db.query(User).filter_by(username="created").first()


def test_admin_with_users_is_not_deleted(call, engine):
    with Session(engine) as db:
        db.add(Admin(id=30, username="leaving"))
        db.flush()
        db.add(User(id=30, username="kept", key="aa", admin_id=30))
        db.commit()
    status, body = call("root", "admins/leaving", "DELETE")
    assert status == 409 and "1 users" in body["detail"]
    with Session(engine) as db:
        assert db.get(User, 30).admin_id == 30
        crud.remove_user(db, db.get(User, 30))
    assert call("root", "admins/leaving", "DELETE")[0] == 200
    with Session(engine) as db:
        assert not db.get(Admin, 30)
        db.delete(db.get(User, 30))
        db.commit()


def test_sudo_admin_cannot_be_disabled(call, engine):
    new = dict(username="pair", password="long-enough-1", is_sudo=True)
    assert call("root", "admins", "POST", {**new, "enabled": False})[0] == 422
    with Session(engine) as db:
        assert not db.query(Admin).filter_by(username="pair").first()
        db.add(Admin(id=31, username="pair", enabled=False))
        # Stored by an older panel.
        db.add(Admin(id=32, username="old", is_sudo=True, enabled=False))
        db.commit()
    try:
        path = "admins/pair"
        assert call("root", path, "PUT", {"is_sudo": True})[0] == 422
        both = {"is_sudo": True, "enabled": True}
        assert call("root", path, "PUT", both)[0] == 200
        with Session(engine) as db:
            with pytest.raises(InvalidAdmin):
                crud.update_admin(
                    db, db.get(Admin, 31), AdminPartialModify(enabled=False)
                )
            db.rollback()
            old = db.get(Admin, 32)
            crud.update_admin(
                db, old, AdminPartialModify(password="long-enough-2")
            )
            crud.update_admin(db, old, AdminPartialModify(enabled=True))
            assert old.enabled
    finally:
        with Session(engine) as db:
            for id in (31, 32):
                db.delete(db.get(Admin, id))
            db.commit()


def test_request_of_a_deleted_admin_is_unauthorized(call, engine, monkeypatch):
    find = crud.get_admin
    gone = []

    def get_admin(db, username):
        # The token was accepted; the account is deleted right after.
        return None if gone else find(db, username)

    monkeypatch.setattr(crud, "get_admin", get_admin)
    real = dependencies.get_db_admin

    def deleted(db, admin):
        gone.append(True)
        try:
            return real(db, admin)
        finally:
            gone.clear()

    monkeypatch.setattr("app.routes.user.get_db_admin", deleted)
    user = dict(username="late", expire_strategy="never")
    assert call("owner", "users")[0] == 401
    assert call("root", "users", "POST", user)[0] == 401
    assert call("root", "users/reset", "POST")[0] == 401
    with Session(engine) as db:
        assert not db.query(User).filter_by(username="late").first()


def test_user_without_owner_is_forbidden_to_regular_admins(call):
    assert call("owner", "users/ownerless")[0] == 403
    assert call("root", "users/ownerless")[0] == 200


def test_user_services_hide_other_services_and_owners(call, engine):
    with Session(engine) as db:
        first = db.get(User, 1)
        first.services = [db.get(Service, 10), db.get(Service, 11)]
        db.commit()
    try:
        status, page = call("owner", "users/first/services")
        assert status == 200
        assert [(s["id"], s["user_ids"]) for s in page["items"]] == [(10, [1])]
        _, page = call("root", "users/first/services")
        seen = {s["id"]: set(s["user_ids"]) for s in page["items"]}
        assert seen == {10: {1, 2}, 11: {1}}
    finally:
        with Session(engine) as db:
            db.get(User, 1).services = [db.get(Service, 10)]
            db.commit()


def test_subscription_info_hides_panel_details(call):
    status, info = call(None, "/sub/second/def/info")
    assert status == 200
    assert info["username"] == "second" and info["used_traffic"] == 12
    hidden = {"note", "owner_username", "sub_last_user_agent"}
    assert not hidden & info.keys()
    # The panel itself still shows them.
    assert call("root", "users/second")[1]["note"] == "private note"


USAGE_PATHS = [
    ("users/second/usage", lambda body: body["node_usages"][0]["usages"]),
    ("nodes/21/usage", lambda body: body["usages"]),
    ("system/stats/traffic", lambda body: body["usages"]),
    ("/sub/second/def/usage", lambda body: body["usages"]),
]


@pytest.fixture(params=["UTC", "Asia/Tehran"])
def server_timezone(request, monkeypatch):
    monkeypatch.setenv("TZ", request.param)
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.mark.parametrize("path,usages", USAGE_PATHS)
@pytest.mark.parametrize(
    "start,end",
    [
        ("2026-01-07T11:00:00", "2026-01-07T13:00:00"),
        ("2026-01-07T11:00:00Z", "2026-01-07T13:00:00Z"),
        ("2026-01-07T14:30:00%2B03:30", "2026-01-07T16:30:00%2B03:30"),
    ],
)
def test_usage_dates_mean_the_same_in_every_form(
    call, server_timezone, path, usages, start, end
):
    status, body = call("root", f"{path}?start={start}&end={end}")
    assert status == 200
    noon = 1767787200
    assert usages(body) == [[noon - 3600, 0], [noon, 12], [noon + 3600, 0]]
    assert body["total"] == 12


@pytest.mark.parametrize("path,usages", USAGE_PATHS)
def test_usage_without_dates_covers_thirty_days(
    call, engine, server_timezone, path, usages
):
    hour = datetime.utcnow().replace(minute=0, second=0, microsecond=0)
    with Session(engine) as db:
        db.add(
            NodeUserUsage(
                user_id=2, node_id=21, created_at=hour, used_traffic=3
            )
        )
        db.commit()
    try:
        status, body = call("root", path)
    finally:
        with Session(engine) as db:
            db.query(NodeUserUsage).filter_by(created_at=hour).delete()
            db.commit()
    assert status == 200
    points = usages(body)
    assert points[-1][1] == 3
    assert len(points) in (31, 30 * 24 + 1)


@pytest.mark.parametrize("path", [path for path, _ in USAGE_PATHS])
@pytest.mark.parametrize(
    "query",
    [
        "start=yesterday",
        "end=2026-13-01",
        "start=0001-01-01T00:00:00%2B03:30",
        "start=2026-01-08&end=2026-01-07",
        "start=2026-01-08T00:00:00Z&end=2026-01-08T01:00:00%2B03:30",
        "start=2024-01-01&end=2026-01-01",
        "start=2000-01-01",
    ],
)
def test_bad_usage_ranges_are_refused(call, path, query):
    assert call("root", f"{path}?{query}")[0] == 422


@pytest.mark.parametrize("path,usages", USAGE_PATHS)
def test_usage_without_start_covers_thirty_days_before_the_end(
    call, path, usages
):
    status, body = call("root", f"{path}?end=2026-01-07T13:00:00")
    assert status == 200
    points = usages(body)
    # Subscription links count whole days, the others count hours.
    first = datetime.fromtimestamp(points[0][0], timezone.utc)
    assert first.date().isoformat() == "2025-12-08"
    assert len(points) in (31, 30 * 24 + 1)
    assert body["total"] == 12
    assert call("root", f"{path}?end=0001-01-02")[0] == 422


@pytest.mark.parametrize("path", [path for path, _ in USAGE_PATHS])
def test_usage_end_far_in_the_future_is_refused(call, path):
    for query in (
        "end=9999-12-31T23:59:59",
        "start=9999-12-01&end=9999-12-31T23:59:59",
    ):
        assert call("root", f"{path}?{query}")[0] == 422
    tomorrow = (datetime.utcnow() + timedelta(days=1)).isoformat()
    assert call("root", f"{path}?end={tomorrow}")[0] == 200


def test_usage_range_limit_is_400_days(call):
    end = datetime(2026, 1, 7)
    for days, expected in ((400, 200), (401, 422)):
        start = (end - timedelta(days=days)).isoformat()
        query = f"start={start}&end={end.isoformat()}"
        status, _ = call("root", f"/sub/second/def/usage?{query}")
        assert status == expected


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "system/settings/telegram"),
        ("PUT", "system/settings/telegram"),
        ("POST", "nodes/21/resync"),
    ],
)
def test_removed_endpoints(call, method, path):
    assert call("root", path, method)[0] in (404, 405)


def test_partial_edit_must_leave_a_valid_expiry(call, engine):
    values = {
        "expire_strategy": "start_on_first_use",
        "usage_duration": 3600,
        "expire_date": None,
    }
    with Session(engine) as db:
        db.add(User(id=60, username="partial", key="6060", **values))
        db.add(User(id=61, username="undated", key="6161"))
        db.commit()
        db.get(User, 61).expire_strategy = "fixed_date"
        db.get(User, 60).usage_duration = None
        db.commit()
    # Neither edit names the strategy, so only the stored user shows the gap.
    for name in ("partial", "undated"):
        status, body = call(
            "root",
            f"users/{name}",
            "PUT",
            {"username": name, "note": "changed"},
        )
        assert status == 422 and "expire_strategy" in body["detail"]
    with Session(engine) as db:
        assert db.get(User, 60).note is db.get(User, 61).note is None
    # The list and a repair still work.
    status, body = call("root", "users")
    assert status == 200
    assert {"partial", "undated"} <= {u["username"] for u in body["items"]}
    status, body = call(
        "root",
        "users/partial",
        "PUT",
        {"username": "partial", "usage_duration": 60},
    )
    assert status == 200 and body["usage_duration"] == 60
    status, _ = call(
        "root",
        "users/partial",
        "PUT",
        {"username": "partial", "usage_duration": 0},
    )
    assert status == 422
    with Session(engine) as db:
        for user_id in (60, 61):
            db.delete(db.get(User, user_id))
        db.commit()
