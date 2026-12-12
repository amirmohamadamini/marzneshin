"""Run with CLEANUP_MARIADB_TESTS=1 pytest tests/test_cleanup_concurrency.py.

Requires Docker and PyMySQL. Only uses a fresh loopback-only MariaDB container.
"""

import os
import secrets
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from threading import Barrier

import pytest
from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from sqlalchemy import create_engine, delete, text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.db.models import Admin, AdminQuota, Service, User, users_services
from app.routes import cleanup

pytestmark = pytest.mark.skipif(
    os.getenv("CLEANUP_MARIADB_TESTS") != "1",
    reason="Requires opt-in disposable MariaDB container",
)


@pytest.fixture(scope="module")
def engine():
    password = secrets.token_hex(16)
    container = subprocess.check_output(
        [
            "docker",
            "run",
            "--rm",
            "-d",
            "-p",
            "127.0.0.1::3306",
            "-e",
            f"MARIADB_ROOT_PASSWORD={password}",
            "-e",
            "MARIADB_DATABASE=cleanup_tests",
            "mariadb:10.6",
        ],
        text=True,
    ).strip()
    try:
        port = (
            subprocess.check_output(
                ["docker", "port", container, "3306/tcp"], text=True
            )
            .strip()
            .split(":")[-1]
        )
        for _ in range(60):
            if (
                subprocess.run(
                    [
                        "docker",
                        "exec",
                        container,
                        "healthcheck.sh",
                        "--connect",
                        "--innodb_initialized",
                    ],
                    capture_output=True,
                ).returncode
                == 0
            ):
                break
            time.sleep(1)
        else:
            pytest.fail("MariaDB did not start")
        engine = create_engine(
            f"mysql+pymysql://root:{password}@127.0.0.1:{port}/cleanup_tests"
        )
        try:
            config = Config(attributes={"connection": engine})
            config.set_main_option(
                "script_location",
                str(Path(__file__).resolve().parents[1] / "app/db/migrations"),
            )
            command.upgrade(config, "head")
            yield engine
        finally:
            engine.dispose()
    finally:
        subprocess.run(["docker", "stop", container], check=True)


@pytest.fixture
def selection(engine):
    key = secrets.token_hex(8)
    with Session(engine) as db:
        owner = Admin(username=f"owner{key}")
        service = Service(name=key)
        user = User(
            username=f"user{key}",
            key=key,
            admin=owner,
            services=[service],
            expire_strategy="FIXED_DATE",
            expire_date=datetime(2000, 1, 1),
        )
        db.add(user)
        db.flush()
        db.add(AdminQuota(admin_id=owner.id, traffic_limit=10))
        db.commit()
        filters = cleanup.Filters(
            status="expired",
            months=1,
            admin_id=owner.id,
            service_id=service.id,
        )
        preview = cleanup._snapshot(db, filters, 1, int(time.time()))
        assert [row["id"] for row in preview["items"]] == [user.id]
        return cleanup.Selection(
            filters=filters,
            token=preview["token"],
            ids=[user.id],
            confirm_count=1,
        )


@pytest.fixture(params=["membership", "quota", "protection", "renewal"])
def change(request, selection):
    uid = selection.ids[0]
    return {
        "membership": delete(users_services).where(
            users_services.c.user_id == uid
        ),
        "quota": update(AdminQuota)
        .where(AdminQuota.admin_id == selection.filters.admin_id)
        .values(used_traffic=10),
        "protection": update(User)
        .where(User.id == uid)
        .values(protected_from_cleanup=True),
        "renewal": update(User)
        .where(User.id == uid)
        .values(expire_date=datetime(2099, 1, 1)),
    }[request.param]


def test_prior_change_invalidates_repeatable_read(engine, selection, change):
    uid = selection.ids[0]
    with Session(engine) as db:
        assert not db.get(User, uid).removed
        with Session(engine) as writer, writer.begin():
            assert writer.execute(change).rowcount == 1
        with pytest.raises(HTTPException) as stale:
            cleanup._remove(db, selection, 1)
        assert stale.value.status_code == 409
    with Session(engine) as check:
        assert not check.get(User, uid).removed


def test_scope_locked_through_delete(engine, selection, change, monkeypatch):
    snapshot = cleanup._snapshot
    checked = False

    def after_snapshot(*args, **kwargs):
        nonlocal checked
        result = snapshot(*args, **kwargs)
        # Try the other connection inside the gap between validation and deletion.
        with Session(engine) as writer:
            writer.execute(text("SET SESSION innodb_lock_wait_timeout=1"))
            with pytest.raises(OperationalError) as timeout:
                writer.execute(change)
            assert timeout.value.orig.args[0] == 1205
            checked = True
        return result

    monkeypatch.setattr(cleanup, "_snapshot", after_snapshot)
    with Session(engine) as db:
        cleanup._remove(db, selection, 1)
    assert checked
    with Session(engine) as check:
        assert check.get(User, selection.ids[0]).removed


def test_competing_deletes_commit_once(engine, selection):
    start = Barrier(2, timeout=10)

    def attempt():
        with Session(engine) as db:
            assert not db.get(User, selection.ids[0]).removed
            start.wait()
            try:
                cleanup._remove(db, selection, 1)
                return 200
            except HTTPException as error:
                return error.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [pool.submit(attempt) for _ in range(2)]
        assert sorted(task.result(timeout=15) for task in attempts) == [
            200,
            409,
        ]
    with Session(engine) as check:
        assert check.get(User, selection.ids[0]).removed
