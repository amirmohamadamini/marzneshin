"""Role and ownership boundaries exercised through the real API dependencies."""

import asyncio
import json
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi_pagination import add_pagination
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.models import Admin, AdminQuota, Service, User
from app.dependencies import get_db
from app.routes import api_router
from app.utils import auth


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
    return app


@pytest.fixture
def call(api, monkeypatch):
    monkeypatch.setattr(auth, "get_secret_key", lambda: "permissions-fixture")

    def request(actor, path, method="GET", body=None):
        headers = [(b"content-type", b"application/json")]
        if actor:
            token = auth.create_admin_token(
                actor, is_sudo=actor in {"root", "otherroot"}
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
                    "path": f"/api/{route}",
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
        "system/settings/telegram",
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
        ("root", {"first", "second"}, {10, 11}),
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
        assert not user.note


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
