"""Panel default templates: one transaction per change, one default per
format, also under concurrent requests.

Set TEMPLATES_TEST_DATABASE_URL to also run these against an empty
PostgreSQL, MySQL or MariaDB database (it is upgraded to the Alembic head
and its templates are deleted).
"""

import os
import threading
import time
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import Settings, SubscriptionTemplate
from app.models.subscription_template import (
    SubscriptionTemplateCreate,
    SubscriptionTemplateModify,
    TemplateFormat,
)
from app.routes import subscription_templates as routes
from app.utils.subscription_templates import builtin_template, default_template

MIGRATIONS = str(Path(__file__).resolve().parents[1] / "app/db/migrations")
XRAY = '{"outbounds": [{"protocol": "freedom"}]}'
CLASH = builtin_template(TemplateFormat.clash)[1]
URLS = ["sqlite"] + (
    [os.environ["TEMPLATES_TEST_DATABASE_URL"]]
    if os.getenv("TEMPLATES_TEST_DATABASE_URL")
    else []
)


@pytest.fixture(
    scope="module", params=URLS, ids=lambda u: u.split(":")[0].split("+")[0]
)
def engine(request, tmp_path_factory):
    url = request.param
    if url == "sqlite":
        path = tmp_path_factory.mktemp("defaults") / "panel.sqlite3"
        url = f"sqlite:///{path}"
    engine = create_engine(url)
    config = Config(attributes={"connection": engine})
    config.set_main_option("script_location", MIGRATIONS)
    command.upgrade(config, "head")
    yield engine
    engine.dispose()


@pytest.fixture
def session(engine):
    factory = sessionmaker(bind=engine, autoflush=False)
    yield factory
    with factory() as db:
        db.query(SubscriptionTemplate).delete()
        db.commit()


def create(factory, name, default=True, fmt="xray"):
    with factory() as db:
        return routes.create_template(
            SubscriptionTemplateCreate(
                name=name,
                format=fmt,
                content=XRAY if fmt == "xray" else CLASH,
                is_default=default,
            ),
            db,
        ).id


def update(factory, id, **changes):
    with factory() as db:
        return routes.update_template(
            id, SubscriptionTemplateModify(**changes), db
        )


def defaults(factory, fmt="xray"):
    with factory() as db:
        return sorted(
            name
            for (name,) in db.query(SubscriptionTemplate.name).filter(
                SubscriptionTemplate.format == fmt,
                SubscriptionTemplate.is_default.is_(True),
            )
        )


def names(factory):
    with factory() as db:
        return sorted(n for (n,) in db.query(SubscriptionTemplate.name))


def test_failure_before_commit_keeps_previous_default(session, monkeypatch):
    create(session, "old")

    def fail(db, template):
        raise RuntimeError("injected")

    monkeypatch.setattr(routes, "_clear_other_defaults", fail)
    with pytest.raises(RuntimeError):
        create(session, "new")
    assert names(session) == ["old"]
    assert defaults(session) == ["old"]
    other = create(session, "other", default=False)
    with pytest.raises(RuntimeError):
        update(session, other, is_default=True, name="renamed")
    assert defaults(session) == ["old"]
    assert names(session) == ["old", "other"]


def test_name_conflict_keeps_previous_default(session):
    create(session, "old")
    with pytest.raises(HTTPException) as error:
        create(session, "old")
    assert error.value.status_code == 409
    second = create(session, "second", default=False)
    with pytest.raises(HTTPException) as error:
        update(session, second, name="old", is_default=True)
    assert error.value.status_code == 409
    assert defaults(session) == ["old"]


def test_formats_are_independent(session):
    create(session, "x")
    create(session, "c", fmt="clash")
    create(session, "x2")
    assert defaults(session) == ["x2"]
    assert defaults(session, "clash") == ["c"]


def test_clearing_default_falls_back(session):
    a = create(session, "a")
    update(session, a, is_default=False)
    assert defaults(session) == []
    with session() as db:
        assert default_template(db, TemplateFormat.xray) == (
            builtin_template(TemplateFormat.xray)[1]
        )
    # Setting another one again works after there was none.
    b = create(session, "b", default=False)
    update(session, b, is_default=True)
    assert defaults(session) == ["b"]


def test_duplicate_defaults_resolve_deterministically(session):
    """Rows written before this fix may hold two defaults: the newest wins
    until someone saves a default again."""
    with session() as db:
        db.add_all(
            [
                SubscriptionTemplate(
                    name="first", format="xray", content=XRAY, is_default=True
                ),
                SubscriptionTemplate(
                    name="second",
                    format="xray",
                    content=XRAY.replace("freedom", "blackhole"),
                    is_default=True,
                ),
            ]
        )
        db.commit()
    with session() as db:
        assert "blackhole" in default_template(db, TemplateFormat.xray)
    create(session, "third")
    assert defaults(session) == ["third"]


def paused_first_change(
    monkeypatch, first, second, hook="_clear_other_defaults", after=True
):
    """Run `first` until it reaches `hook` (after or before running it),
    hold its transaction open, then start `second` and let `first` finish a
    moment later."""
    real = getattr(routes, hook)
    held = threading.Event()
    owner = []

    def pause():
        if not owner:
            owner.append(threading.get_ident())
            held.set()
            time.sleep(1)

    def wrapper(*args):
        if not after:
            pause()
        result = real(*args)
        if after:
            pause()
        return result

    monkeypatch.setattr(routes, hook, wrapper)
    errors = []

    def run(action):
        try:
            action()
        except Exception as error:  # surfaced below
            errors.append(error)

    a = threading.Thread(target=run, args=(first,))
    a.start()
    assert held.wait(10)
    b = threading.Thread(target=run, args=(second,))
    b.start()
    a.join(30)
    b.join(30)
    assert not errors, errors


@pytest.mark.parametrize("after", [True, False], ids=["after", "before"])
@pytest.mark.parametrize("prior", [False, True])
def test_concurrent_creates_keep_one_default(
    session, monkeypatch, prior, after
):
    if prior:
        create(session, "prior")
    paused_first_change(
        monkeypatch,
        lambda: create(session, "first"),
        lambda: create(session, "second"),
        after=after,
    )
    assert defaults(session) == ["second"]


def test_concurrent_update_and_create_keep_one_default(session, monkeypatch):
    target = create(session, "target", default=False)
    paused_first_change(
        monkeypatch,
        lambda: update(session, target, is_default=True),
        lambda: create(session, "created"),
    )
    assert defaults(session) == ["created"]


def test_stale_read_cannot_leave_no_default(session, monkeypatch):
    """A request to make the current default the default again reads it
    while another request switches to a different template."""
    current = create(session, "current")
    other = create(session, "other", default=False)
    paused_first_change(
        monkeypatch,
        lambda: update(session, current, is_default=True, content=XRAY + " "),
        lambda: update(session, other, is_default=True),
        hook="_require_valid",
    )
    assert len(defaults(session)) == 1


def test_content_edit_keeps_other_defaults(session):
    """Editing a template that is already a default changes no other
    template's default flag, even when older data holds two."""
    with session() as db:
        db.add_all(
            [
                SubscriptionTemplate(
                    name="older", format="xray", content=XRAY, is_default=True
                ),
                SubscriptionTemplate(
                    name="newer", format="xray", content=XRAY, is_default=True
                ),
            ]
        )
        db.commit()
        older = db.query(SubscriptionTemplate.id).filter_by(name="older")
        older = older.scalar()
    update(session, older, content=XRAY + " ", name="older2")
    assert defaults(session) == ["newer", "older2"]


def test_missing_settings_row_refuses_default_change(session):
    with session() as db:
        saved = db.query(Settings).one()
        values = {"id": saved.id, "subscription": saved.subscription}
        db.delete(saved)
        db.commit()
    try:
        with pytest.raises(RuntimeError):
            create(session, "orphan")
        assert names(session) == []
    finally:
        with session() as db:
            db.add(Settings(**values))
            db.commit()


def delete(factory, id):
    with factory() as db:
        return routes.delete_template(id, db)


@pytest.mark.parametrize(
    "changes",
    [{"is_default": True}, {"name": "renamed"}],
    ids=["make-default", "rename"],
)
def test_update_of_concurrently_deleted_template_is_404(
    session, monkeypatch, changes
):
    """A delete racing an update of the same template never causes a server
    error: the update answers 404 (SQLite, where the delete wins) or
    finishes first and the delete then removes it (row-locking databases;
    a late reload of the deleted row also answers 404). Either way the data
    matches running them one after the other."""
    create(session, "kept")
    target = create(session, "target", default=False)
    outcome = []

    def update_target():
        try:
            update(session, target, content=XRAY + " ", **changes)
        except HTTPException as error:
            outcome.append(error.status_code)

    paused_first_change(
        monkeypatch,
        update_target,
        lambda: delete(session, target),
        hook="_require_valid",
    )
    assert outcome in ([404], [])
    assert names(session) == ["kept"]
    # Either the update never applied, or it made the deleted template the
    # default before the delete ran, so the built-in template applies.
    allowed = (["kept"], []) if "is_default" in changes else (["kept"],)
    assert defaults(session) in allowed
