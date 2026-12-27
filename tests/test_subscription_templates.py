"""Panel-managed subscription templates and per-host client overrides."""

import asyncio
import base64
import json
import re
from contextlib import contextmanager
from pathlib import Path

import pytest
import yaml
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi_pagination import add_pagination
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session

from app.db.models import Admin, InboundHost, SubscriptionTemplate, User
from app.dependencies import get_db
from app.models.proxy import InboundHostSecurity
from app.models.subscription_template import TemplateFormat
from app.routes import api_router
from app.utils import auth, share
from app.utils.subscription_templates import (
    builtin_template,
    lint_override,
    lint_template,
    merge_override,
)

MIGRATIONS = str(Path(__file__).resolve().parents[1] / "app/db/migrations")


def alembic_config(engine):
    config = Config(attributes={"connection": engine})
    config.set_main_option("script_location", MIGRATIONS)
    return config


@pytest.fixture(scope="module")
def engine(tmp_path_factory):
    path = tmp_path_factory.mktemp("templates") / "panel.sqlite3"
    engine = create_engine(f"sqlite:///{path}")
    command.upgrade(alembic_config(engine), "head")
    with Session(engine) as db:
        db.add_all(
            [
                Admin(id=1, username="root", is_sudo=True),
                Admin(id=2, username="limited"),
                User(id=1, username="alice", key="a" * 32, admin_id=2),
                InboundHost(
                    id=1,
                    remark="first",
                    address="one.example.com",
                    host_protocol="vmess",
                    host_network="ws",
                    port=443,
                    path="/ws",
                    security=InboundHostSecurity.tls,
                    universal=True,
                    weight=1,
                ),
                InboundHost(
                    id=2,
                    remark="second",
                    address="two.example.com",
                    host_protocol="vmess",
                    host_network="ws",
                    port=8443,
                    path="/ws",
                    security=InboundHostSecurity.tls,
                    universal=True,
                    weight=2,
                ),
            ]
        )
        db.commit()
    yield engine
    engine.dispose()


@pytest.fixture
def use_engine(engine, monkeypatch):
    @contextmanager
    def get_db():
        with Session(engine) as db:
            yield db

    monkeypatch.setattr(share, "GetDB", get_db)
    yield engine
    with Session(engine) as db:
        db.query(InboundHost).update(
            {
                InboundHost.xray_template_id: None,
                InboundHost.sing_box_override: None,
                InboundHost.clash_override: None,
            }
        )
        db.query(SubscriptionTemplate).delete()
        db.commit()


@pytest.fixture
def call(use_engine, monkeypatch):
    app = FastAPI()
    app.include_router(api_router)
    add_pagination(app)

    def session():
        with Session(use_engine, autoflush=False) as db:
            yield db

    app.dependency_overrides[get_db] = session
    monkeypatch.setattr(auth, "get_secret_key", lambda: "templates-fixture")

    def request(actor, path, method="GET", body=None):
        headers = [(b"content-type", b"application/json")]
        if actor:
            token = auth.create_admin_token(
                actor, None, is_sudo=actor == "root"
            )
            headers.append((b"authorization", f"Bearer {token}".encode()))
        messages = []
        route, _, query = path.partition("?")

        async def receive():
            return {"type": "http.request", "body": json.dumps(body).encode()}

        async def send(message):
            messages.append(message)

        asyncio.run(
            app(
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


def user(engine):
    db = Session(engine)
    return db, db.query(User).filter(User.username == "alice").one()


XRAY_ALT = json.dumps(
    {"log": {"loglevel": "debug"}, "outbounds": [{"protocol": "freedom"}]}
)


# ------------------------------------------------------------- migration


def test_migration_round_trip(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'm.sqlite3'}")
    config = alembic_config(engine)
    command.upgrade(config, "head")
    cols = {c["name"] for c in inspect(engine).get_columns("hosts")}
    assert {"xray_template_id", "sing_box_override", "clash_override"} <= cols
    command.downgrade(config, "162f0baf374f")
    insp = inspect(engine)
    assert "subscription_templates" not in insp.get_table_names()
    assert "xray_template_id" not in {
        c["name"] for c in insp.get_columns("hosts")
    }
    command.upgrade(config, "head")
    engine.dispose()


# --------------------------------------------------------------- linting


@pytest.mark.parametrize("fmt", list(TemplateFormat))
def test_builtin_templates_pass_lint(fmt):
    result = lint_template(fmt, builtin_template(fmt)[1])
    assert result.valid, result.issues


def test_json_syntax_error_has_position():
    result = lint_template(TemplateFormat.xray, '{\n  "outbounds": [,]\n}')
    assert not result.valid
    assert result.issues[0].line == 2
    assert "JSON syntax error" in result.issues[0].message


def test_structure_errors():
    assert not lint_template(TemplateFormat.xray, '{"outbounds": {}}').valid
    assert not lint_template(TemplateFormat.xray, "[]").valid
    sing = lint_template(
        TemplateFormat.sing_box, '{"outbounds": [{"type": "direct"}]}'
    )
    assert not sing.valid and sing.issues[0].path == "outbounds[0].tag"
    assert not lint_template(TemplateFormat.clash, "mode: rule\n").valid


def test_yaml_anchors_rejected():
    content = "a: &x [1]\nb: *x\nproxy-groups:\n- name: g\n  type: select\n"
    result = lint_template(TemplateFormat.clash, content)
    assert not result.valid
    assert "anchors" in result.issues[0].message


def test_yaml_syntax_error_has_line():
    result = lint_template(TemplateFormat.clash, "a: [1\nb: 2\n")
    assert not result.valid and result.issues[0].line


def test_size_cap():
    big = '{"outbounds": [], "x": "' + "a" * 70000 + '"}'
    assert not lint_template(TemplateFormat.xray, big).valid


def test_override_locked_keys():
    result = lint_override(
        TemplateFormat.sing_box, {"tag": "x", "uuid": "y", "udp": True}
    )
    assert not result.valid
    assert {i.path for i in result.issues} == {"tag", "uuid"}
    assert lint_override(TemplateFormat.clash, {"udp": False}).valid
    assert not lint_override(TemplateFormat.clash, [1]).valid


def test_merge_override():
    base = {"a": 1, "tls": {"enabled": True, "server_name": "x"}, "b": 2}
    merged = merge_override(
        base, {"tls": {"server_name": "y"}, "b": None, "c": [1]}
    )
    assert merged == {
        "a": 1,
        "tls": {"enabled": True, "server_name": "y"},
        "c": [1],
    }
    assert base["tls"]["server_name"] == "x"


# -------------------------------------------------------------- rendering


def test_fallback_to_bundled(use_engine):
    db, alice = user(use_engine)
    out = json.loads(share.generate_subscription(alice, "xray"))
    bundled = json.loads(builtin_template(TemplateFormat.xray)[1])
    assert [c["remarks"] for c in out] == ["first", "second"]
    assert out[0]["routing"] == bundled["routing"]
    db.close()


def test_panel_default_and_host_template(use_engine):
    with Session(use_engine) as db:
        default = SubscriptionTemplate(
            name="d", format="xray", content=XRAY_ALT, is_default=True
        )
        own = SubscriptionTemplate(
            name="own",
            format="xray",
            content=json.dumps({"outbounds": [], "dns": {"tag": "own"}}),
        )
        db.add_all([default, own])
        db.commit()
        db.get(InboundHost, 2).xray_template_id = own.id
        db.commit()
    db, alice = user(use_engine)
    first, second = json.loads(share.generate_subscription(alice, "xray"))
    assert first["log"] == {"loglevel": "debug"}
    assert first["outbounds"][-1] == {"protocol": "freedom"}
    assert second["dns"] == {"tag": "own"} and "log" not in second
    db.close()


def test_sing_box_and_clash_overrides(use_engine):
    with Session(use_engine) as db:
        db.get(InboundHost, 1).sing_box_override = {
            "tcp_fast_open": True,
            "tag": "hijack",
        }
        db.get(InboundHost, 1).clash_override = {"udp": False}
        db.commit()
    db, alice = user(use_engine)
    sing = json.loads(share.generate_subscription(alice, "sing-box"))
    outs = {o["tag"]: o for o in sing["outbounds"]}
    assert outs["first"]["tcp_fast_open"] is True
    assert "hijack" not in outs  # locked keys are ignored even if stored
    assert "tcp_fast_open" not in outs["second"]
    assert "first" in outs["proxy"]["outbounds"]
    clash = yaml.safe_load(share.generate_subscription(alice, "clash-meta"))
    nodes = {p["name"]: p for p in clash["proxies"]}
    assert nodes["first"]["udp"] is False and nodes["second"]["udp"] is True
    db.close()


@pytest.mark.parametrize("client", ["clash", "clash-meta"])
def test_clash_override_applies_to_both_clash_formats(use_engine, client):
    with Session(use_engine) as db:
        db.get(InboundHost, 1).clash_override = {
            "udp": False,
            "name": "hijack",
            "skip-cert-verify": True,
        }
        db.commit()
    db, alice = user(use_engine)
    clash = yaml.safe_load(share.generate_subscription(alice, client))
    nodes = {p["name"]: p for p in clash["proxies"]}
    assert "hijack" not in nodes  # locked keys are ignored
    assert nodes["first"]["udp"] is False
    assert nodes["first"]["skip-cert-verify"] is True
    assert nodes["second"]["udp"] is True
    assert "skip-cert-verify" not in nodes["second"]
    db.close()


def test_draft_preview_does_not_touch_saved(use_engine):
    db, alice = user(use_engine)
    out = json.loads(
        share.generate_subscription(
            alice,
            "xray",
            draft_template={"format": "xray", "content": XRAY_ALT},
            host_draft={"host_id": 2, "xray_template_id": None},
        )
    )
    assert out[0]["log"] == {"loglevel": "debug"}
    db.close()
    with Session(use_engine) as db:
        assert db.query(SubscriptionTemplate).count() == 0


# --------------------------------------------------------------------- API


@pytest.mark.parametrize(
    "path, method, body",
    [
        ("subscription-templates", "GET", None),
        (
            "subscription-templates",
            "POST",
            {"name": "x", "format": "xray", "content": XRAY_ALT},
        ),
        ("subscription-templates/builtin/xray", "GET", None),
        (
            "subscription-templates/preview",
            "POST",
            {"username": "alice", "client": "xray"},
        ),
        ("subscription-templates/hosts/1/generated", "GET", None),
    ],
)
def test_sudo_only(call, path, method, body):
    assert call(None, path, method, body)[0] == 401
    assert call("limited", path, method, body)[0] == 403


def test_crud_default_and_delete(call, use_engine):
    status, a = call(
        "root",
        "subscription-templates",
        "POST",
        {
            "name": "a",
            "format": "xray",
            "content": XRAY_ALT,
            "is_default": True,
        },
    )
    assert status == 200 and a["is_default"]
    status, b = call(
        "root",
        "subscription-templates",
        "POST",
        {
            "name": "b",
            "format": "xray",
            "content": XRAY_ALT,
            "is_default": True,
        },
    )
    assert status == 200
    assert (
        call("root", f"subscription-templates/{a['id']}")[1]["is_default"]
        is False
    )
    assert (
        call(
            "root",
            "subscription-templates",
            "POST",
            {"name": "b", "format": "xray", "content": XRAY_ALT},
        )[0]
        == 409
    )
    status, err = call(
        "root",
        f"subscription-templates/{b['id']}",
        "PUT",
        {"content": "{bad"},
    )
    assert status == 422 and not err["detail"]["valid"]

    with Session(use_engine) as db:
        db.get(InboundHost, 1).xray_template_id = b["id"]
        db.commit()
    assert call("root", f"subscription-templates/{b['id']}")[1][
        "host_ids"
    ] == [1]
    assert (
        call("root", f"subscription-templates/{b['id']}", "DELETE")[0] == 200
    )
    with Session(use_engine) as db:
        assert db.get(InboundHost, 1).xray_template_id is None


def test_lint_endpoint(call):
    status, result = call(
        "root",
        "subscription-templates/lint",
        "POST",
        {"format": "sing-box", "content": "{"},
    )
    assert status == 200 and not result["valid"]
    assert result["issues"][0]["line"] == 1


def test_preview_matches_rules_and_formats(call):
    status, out = call(
        "root",
        "subscription-templates/preview",
        "POST",
        {"username": "alice", "client": "base64-links"},
    )
    assert status == 200 and out["media_type"] == "text/plain"
    assert base64.b64decode(out["body"]).decode().startswith("vmess://")
    assert "subscription-userinfo" in out["headers"]

    status, out = call(
        "root",
        "subscription-templates/preview",
        "POST",
        {"username": "alice", "user_agent": "SFA/1.9"},
    )
    assert status == 200 and out["client"] == "sing-box"
    assert out["matched_rule"]

    status, out = call(
        "root",
        "subscription-templates/preview",
        "POST",
        {"username": "alice", "user_agent": "NoSuchClient"},
    )
    # The default rules end with a catch-all.
    assert status == 200 and out["client"] == "base64-links"
    assert out["matched_rule"] == ".*"


def test_preview_with_host_draft(call):
    status, out = call(
        "root",
        "subscription-templates/preview",
        "POST",
        {
            "username": "alice",
            "client": "sing-box",
            "host": {
                "host_id": 2,
                "sing_box_override": {"udp_fragment": True},
            },
        },
    )
    assert status == 200
    outs = {o["tag"]: o for o in json.loads(out["body"])["outbounds"]}
    assert outs["second"]["udp_fragment"] is True

    status, _ = call(
        "root",
        "subscription-templates/preview",
        "POST",
        {
            "username": "alice",
            "client": "sing-box",
            "host": {"host_id": 2, "sing_box_override": {"password": "x"}},
        },
    )
    assert status == 422


def test_host_generated(call):
    status, out = call(
        "root", "subscription-templates/hosts/1/generated?username=alice"
    )
    assert status == 200
    assert out["sing_box"]["tag"] == "first"
    assert out["clash"]["name"] == "first"
    assert json.loads(out["xray"])[0]["tag"] == "first"


def test_host_rejects_bad_override_and_template(call):
    host = {
        "remark": "h",
        "address": "h.example.com",
        "protocol": "vmess",
        "network": "ws",
        "port": 443,
    }
    assert (
        call(
            "root",
            "inbounds/hosts",
            "POST",
            {**host, "clash_override": {"name": "x"}},
        )[0]
        == 422
    )
    assert (
        call(
            "root",
            "inbounds/hosts",
            "POST",
            {**host, "xray_template_id": 999},
        )[0]
        == 422
    )
    status, created = call(
        "root",
        "inbounds/hosts",
        "POST",
        {**host, "sing_box_override": {"tcp_fast_open": True}},
    )
    assert status == 200
    assert created["sing_box_override"] == {"tcp_fast_open": True}
    assert call("root", f"inbounds/hosts/{created['id']}", "DELETE")[0] == 200


# ------------------------------------------------- preview vs live route

from app.db.models import Settings  # noqa: E402

KEY = "a" * 32
PARITY_RULES = [
    ("^HTMLClient", "template"),
    ("^Blocked", "block"),
    ("^LinksClient", "links"),
    ("^B64Client", "base64-links"),
    ("^XrayClient", "xray"),
    ("^SFA", "sing-box"),
    ("^ClashMeta", "clash-meta"),
    ("^Clash", "clash"),
]
SAME_HEADERS = (
    "content-disposition",
    "support-url",
    "profile-title",
    "profile-update-interval",
    "subscription-userinfo",
)


@pytest.fixture
def parity_settings(use_engine):
    with Session(use_engine) as db:
        row = db.query(Settings).first()
        saved = dict(row.subscription)
        row.subscription = {
            **saved,
            "template_on_acceptance": True,
            "shuffle_configs": False,
            "rules": [{"pattern": p, "result": r} for p, r in PARITY_RULES],
        }
        db.commit()
    yield
    with Session(use_engine) as db:
        db.query(Settings).first().subscription = saved
        db.commit()


@pytest.fixture
def live(use_engine, call):
    app = FastAPI()
    app.include_router(api_router)

    def session():
        with Session(use_engine, autoflush=False) as db:
            yield db

    app.dependency_overrides[get_db] = session

    def request(path, user_agent="", accept=None):
        headers = [(b"user-agent", user_agent.encode())]
        if accept:
            headers.append((b"accept", accept.encode()))
        messages = []

        async def receive():
            return {"type": "http.request", "body": b""}

        async def send(message):
            messages.append(message)

        asyncio.run(
            app(
                {
                    "type": "http",
                    "method": "GET",
                    "path": path,
                    "query_string": b"",
                    "headers": headers,
                    "scheme": "http",
                    "server": ("test", 80),
                },
                receive,
                send,
            )
        )
        start = messages[0]
        return (
            start["status"],
            {k.decode(): v.decode() for k, v in start["headers"]},
            b"".join(m.get("body", b"") for m in messages[1:]).decode(),
        )

    return request


def assert_same(live_result, preview):
    status, headers, body = live_result
    assert preview["status_code"] == status
    assert headers["content-type"].split(";")[0] == preview["media_type"]
    assert preview["body"] == body
    for name in SAME_HEADERS:
        assert preview["headers"].get(name) == headers.get(name), name


@pytest.mark.parametrize(
    ("user_agent", "accept"),
    [
        ("HTMLClient/1", None),
        ("Blocked/1", None),
        ("NoSuchClient/1", None),
        ("LinksClient/1", None),
        ("B64Client/1", None),
        ("XrayClient/1", None),
        ("SFA/1.9", None),
        ("ClashMeta/1", None),
        ("Clash/1", None),
        # Browsers get the HTML page before any rule is checked.
        ("LinksClient/1", "text/html,application/xhtml+xml"),
    ],
)
def test_preview_matches_live_route(
    call, live, parity_settings, user_agent, accept
):
    result = live(f"/sub/alice/{KEY}", user_agent, accept)
    status, preview = call(
        "root",
        "subscription-templates/preview",
        "POST",
        {
            "username": "alice",
            "user_agent": user_agent,
            "accept": accept or "",
        },
    )
    assert status == 200
    assert_same(result, preview)


@pytest.mark.parametrize(
    ("client", "path"),
    [
        ("links", "links"),
        ("base64-links", "v2ray"),
        ("xray", "xray"),
        ("sing-box", "sing-box"),
        ("clash", "clash"),
        ("clash-meta", "clash-meta"),
    ],
)
def test_preview_matches_live_client_route(
    call, live, parity_settings, client, path
):
    result = live(f"/sub/alice/{KEY}/{path}", "HTMLClient/1", "text/html")
    status, preview = call(
        "root",
        "subscription-templates/preview",
        "POST",
        {"username": "alice", "client": client, "accept": "text/html"},
    )
    assert status == 200
    assert_same(result, preview)


def test_preview_never_changes_subscription_metadata(
    call, live, parity_settings, use_engine
):
    def metadata():
        with Session(use_engine) as db:
            u = db.query(User).filter(User.username == "alice").one()
            return u.sub_updated_at, u.sub_last_user_agent

    before = metadata()
    for user_agent, _ in PARITY_RULES + [("NoSuchClient", None)]:
        call(
            "root",
            "subscription-templates/preview",
            "POST",
            {"username": "alice", "user_agent": user_agent[1:] + "/1"},
        )
    assert metadata() == before
    live(f"/sub/alice/{KEY}", "LinksClient/1")
    assert metadata()[1] == "LinksClient/1"


def test_preview_order_is_stable_when_live_shuffles(
    call, use_engine, parity_settings
):
    with Session(use_engine) as db:
        row = db.query(Settings).first()
        row.subscription = {**row.subscription, "shuffle_configs": True}
        db.commit()
    bodies = {
        call(
            "root",
            "subscription-templates/preview",
            "POST",
            {"username": "alice", "client": "links"},
        )[1]["body"]
        for _ in range(5)
    }
    assert len(bodies) == 1
    _, out = call(
        "root",
        "subscription-templates/preview",
        "POST",
        {"username": "alice", "client": "links"},
    )
    assert "shuffle" in out["note"]


def test_preview_html_by_empty_rule_has_no_accept_note(
    call, use_engine, parity_settings
):
    with Session(use_engine) as db:
        row = db.query(Settings).first()
        row.subscription = {
            **row.subscription,
            "rules": [{"pattern": "", "result": "template"}],
        }
        db.commit()
    _, out = call(
        "root",
        "subscription-templates/preview",
        "POST",
        {"username": "alice", "user_agent": "Any/1"},
    )
    assert out["client"] == "template" and out["matched_rule"] == ""
    assert out["note"] is None


# ------------------------------------------------- templates by app version

from app.models.settings import SubscriptionRule  # noqa: E402
from app.routes.subscription import rule_matches  # noqa: E402

STOCK_V2RAYNG = r"^v2rayNG/([2-9]|1\.(9|\d{2,})|1\.8\.(1[7-9]|[2-9]\d|\d{3,}))"


@pytest.mark.parametrize(
    "pattern,minimum,agent,expected",
    [
        ("^v2rayNG/", "2.4.8", "v2rayNG/2.4.8", True),
        ("^v2rayNG/", "2.4.8", "v2rayNG/2.4.10", True),
        ("^v2rayNG/", "2.4.8", "v2rayNG/2.10.0", True),
        ("^v2rayNG/", "2.4.8", "v2rayNG/3", True),
        ("^v2rayNG/", "2.4.8", "v2rayNG/2.4.7", False),
        ("^v2rayNG/", "2.4.8", "v2rayNG/2.4", False),
        ("^v2rayNG/", "2.4.8", "v2rayNG/1.10.32", False),
        ("^v2rayNG/", "2.4.0", "v2rayNG/2.4", True),
        # The pattern may match the name only, or part of the version.
        ("^v2rayNG", "2.4.8", "v2rayNG/2.4.8", True),
        (STOCK_V2RAYNG, "2.4.8", "v2rayNG/2.4.8", True),
        (".*", "2.4.8", "v2rayNG/2.4.9 (Android 15)", True),
        ("^clash-verge", "2", "clash-verge/v2.0.1", True),
        ("^SFA", "1.11", "SFA/1.11.4 (Build 2; sing-box 1.11.4)", True),
        (".*sing-box", "1.12", "SFA/9.9 (Build 2; sing-box 1.11)", False),
        # No version to compare: the rule does not match.
        ("^v2rayNG", "1", "v2rayNG", False),
        ("^v2rayNG", "1", "v2rayNG/dev", False),
        ("^v2rayNG", None, "v2rayNG", True),
        ("^x", "1", "x/" + "9" * 5000, True),
        ("^other", "1", "v2rayNG/2.4.8", False),
    ],
)
def test_min_version(pattern, minimum, agent, expected):
    rule = SubscriptionRule(
        pattern=pattern, result="xray", min_version=minimum
    )
    assert rule_matches(rule, agent) is expected


@pytest.fixture
def set_rules(use_engine, call, parity_settings):
    def save(*rules):
        saved = call("root", "system/settings/subscription")[1]
        return call(
            "root",
            "system/settings/subscription",
            "PUT",
            {**saved, "rules": list(rules)},
        )

    return save


def body_for(live, agent):
    status, _, body = live(f"/sub/alice/{KEY}", agent)
    assert status == 200
    return body


def add_template(call, name, fmt, content):
    status, template = call(
        "root",
        "subscription-templates",
        "POST",
        {"name": name, "format": fmt, "content": content},
    )
    assert status == 200, template
    return template["id"]


def xray_template(tag):
    return json.dumps(
        {"outbounds": [{"tag": tag, "protocol": "freedom"}], "marker": tag}
    )


def test_rule_template_by_version(call, live, set_rules, use_engine):
    new = add_template(call, "new", "xray", xray_template("new"))
    old = add_template(call, "old", "xray", xray_template("old"))
    host = add_template(call, "host", "xray", xray_template("host"))
    with Session(use_engine) as db:
        db.get(InboundHost, 1).xray_template_id = host
        db.commit()
    status, saved = set_rules(
        {
            "pattern": "^v2rayNG/",
            "result": "xray",
            "min_version": "2.4.8",
            "template_id": new,
            "xray_format": "flat",
        },
        {"pattern": "^v2rayNG/", "result": "xray", "template_id": old},
        {"pattern": ".*", "result": "xray"},
    )
    assert status == 200
    assert saved["rules"][1] == {
        "pattern": "^v2rayNG/",
        "result": "xray",
        "min_version": None,
        "template_id": old,
        "xray_format": "classic",
    }

    def markers(agent):
        request = {
            "username": "alice",
            "client": "auto",
            "user_agent": agent,
        }
        preview = call(
            "root", "subscription-templates/preview", "POST", request
        )[1]
        assert body_for(live, agent) == preview["body"]
        return [c["marker"] for c in json.loads(preview["body"])], preview

    # The rule's template replaces the host's own one.
    found, preview = markers("v2rayNG/2.4.8")
    assert found == ["new", "new"]
    assert preview["min_version"] == "2.4.8"
    assert preview["rule_template"] == "new"
    assert preview["xray_format"] == "flat"
    settings = json.loads(preview["body"])[0]["outbounds"][0]["settings"]
    assert settings["address"] == "one.example.com" and settings["id"]
    assert "vnext" not in preview["body"]

    found, preview = markers("v2rayNG/2.4.7")
    assert found == ["old", "old"]
    assert "vnext" in preview["body"]

    # Without a rule template the host keeps its own.
    body = body_for(live, "Other/1.0")
    first, second = json.loads(body)
    assert first["marker"] == "host" and "marker" not in second

    # Deleting a template sends its rules back to the usual lookup.
    path = f"subscription-templates/{new}"
    assert call("root", path, "DELETE")[0] == 200
    rules = call("root", "system/settings/subscription")[1]["rules"]
    assert [r["template_id"] for r in rules] == [None, old, None]
    assert rules[0]["min_version"] == "2.4.8"
    first, _ = json.loads(body_for(live, "v2rayNG/2.4.8"))
    assert first["marker"] == "host"


def test_rule_template_keeps_host_overrides(call, live, set_rules, use_engine):
    content = json.loads(builtin_template(TemplateFormat.sing_box)[1])
    content["marker"] = "sb"
    sing_box = add_template(call, "sb", "sing-box", json.dumps(content))
    clash_content = yaml.safe_load(builtin_template(TemplateFormat.clash)[1])
    clash_content["marker"] = "cl"
    clash = add_template(call, "cl", "clash", yaml.safe_dump(clash_content))
    with Session(use_engine) as db:
        row = db.get(InboundHost, 1)
        row.sing_box_override = {"extra": "kept"}
        row.clash_override = {"extra": "kept"}
        db.commit()
    assert (
        set_rules(
            {"pattern": "^SFA", "result": "sing-box", "template_id": sing_box},
            {"pattern": "^meta", "result": "clash-meta", "template_id": clash},
            {"pattern": "^clash", "result": "clash", "template_id": clash},
        )[0]
        == 200
    )
    body = json.loads(body_for(live, "SFA/1.12"))
    assert body["marker"] == "sb"
    assert any(o.get("extra") == "kept" for o in body["outbounds"])
    for agent in ("meta/1", "clash/1"):
        body = yaml.safe_load(body_for(live, agent))
        assert body["marker"] == "cl"
        assert any(p.get("extra") == "kept" for p in body["proxies"])


def test_rules_reject_bad_options(call, set_rules):
    clash = add_template(
        call, "c", "clash", builtin_template(TemplateFormat.clash)[1]
    )
    rule = {"pattern": "x", "result": "xray"}
    for extra in (
        {"template_id": clash},
        {"template_id": 999},
        {"template_id": clash, "result": "links"},
        {"min_version": "2.x"},
        {"min_version": ""},
        {"xray_format": "nested"},
    ):
        assert set_rules({**rule, **extra})[0] == 422, extra
    ok = {**rule, "result": "clash-meta", "template_id": clash}
    assert set_rules(ok)[0] == 200


def test_draft_preview_with_rule_template(call, set_rules):
    used = add_template(call, "used", "xray", xray_template("used"))
    other = add_template(call, "other", "xray", xray_template("other"))
    set_rules({"pattern": "^app", "result": "xray", "template_id": used})

    def preview(template_id):
        result = call(
            "root",
            "subscription-templates/preview",
            "POST",
            {
                "username": "alice",
                "client": "auto",
                "user_agent": "app",
                "draft": {
                    "template_id": template_id,
                    "format": "xray",
                    "content": xray_template("draft"),
                },
            },
        )[1]
        return json.loads(result["body"])[0]["marker"], result["note"]

    assert preview(used) == ("draft", None)
    for template_id in (other, None):
        marker, note = preview(template_id)
        assert marker == "used" and "does not show your draft" in note


def flat_outbound(protocol, **options):
    from v2share.data import V2Data

    from app.utils.subscription_templates import (
        PanelXrayConfig,
        flatten_outbound,
    )

    data = V2Data(
        protocol,
        "x",
        "example.com",
        443,
        transport_type="tcp",
        tls="tls",
        uuid="00000000-0000-0000-0000-000000000001",
        password="secret",
        shadowsocks_method="chacha20-ietf-poly1305",
        **options,
    )
    return flatten_outbound(PanelXrayConfig.create_outbounds(data)[0])


@pytest.mark.parametrize(
    "protocol,credential",
    [
        ("vless", "id"),
        ("vmess", "id"),
        ("trojan", "password"),
        ("shadowsocks", "password"),
    ],
)
def test_flat_outbounds(protocol, credential):
    settings = flat_outbound(protocol)["settings"]
    assert settings["address"] == "example.com" and settings["port"] == 443
    assert settings[credential]
    assert not {"vnext", "servers", "users", "multiplex"} & set(settings)


@pytest.mark.parametrize(
    "legacy,expected",
    [
        ((None, None, None), (8, 8, None)),
        ((4, 16, "allow"), (4, 16, "allow")),
        ((-1, 16, None), (0, 16, None)),
        ((4, -1, None), (4, 0, None)),
        ((-1, -1, None), None),
    ],
)
def test_flat_mux(legacy, expected):
    from v2share.data import MuxCoolSettings, MuxSettings

    mux = MuxSettings(
        protocol="mux_cool", mux_cool_settings=MuxCoolSettings(*legacy)
    )
    outbound = flat_outbound("vless", mux_settings=mux)
    assert outbound["mux"]["enabled"]
    multiplex = outbound["settings"].get("multiplex")
    if expected is None:
        assert multiplex is None
    else:
        assert (
            multiplex["maxInnerConns"],
            multiplex["xudpMaxInnerConns"],
            multiplex.get("xudpProxyUDP443"),
        ) == expected


def test_flat_rule_migration(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'rules.sqlite3'}")
    config = alembic_config(engine)

    def rules():
        with Session(engine) as db:
            value = db.query(Settings.subscription).one()[0]
        return value["rules"]

    def store(value):
        with Session(engine) as db:
            row = db.query(Settings).one()
            row.subscription = {**row.subscription, "rules": value}
            db.commit()

    command.upgrade(config, "3c9e1f7a2b64")
    before = rules()
    command.upgrade(config, "5d2a8c6e9f13")
    after = rules()
    index = [r["pattern"] for r in before].index(STOCK_V2RAYNG)
    assert after[index]["min_version"] == "2.4.8"
    assert after[index]["xray_format"] == "flat"
    assert after[:index] + after[index + 1 :] == before

    # A rule with a version floor must not widen on an older panel.
    store([*after, {"pattern": "a", "result": "xray", "template_id": 3}])
    command.downgrade(config, "3c9e1f7a2b64")
    assert rules() == [*before, {"pattern": "a", "result": "xray"}]

    edited = [{"pattern": "^v2rayNG/", "result": "xray"}]
    store(edited)
    command.upgrade(config, "5d2a8c6e9f13")
    assert rules() == edited
    engine.dispose()


# ------------------------------------------------- links of blocked users


def shows_hosts(body):
    """Whether a host address is in the text, also in encoded links."""
    texts = [body]
    if "://" not in body[:200] and re.fullmatch(r"[\w+/=\s]+", body):
        texts.append(base64.b64decode(body).decode())
    for part in re.findall(r"vmess://([\w+/=]+)", "\n".join(texts)):
        texts.append(base64.b64decode(part).decode())
    found = re.findall(r"(?:one|two)\.example\.com", "\n".join(texts))
    return bool(found)


@pytest.mark.parametrize(
    "client", ["links", "v2ray", "xray", "sing-box", "clash", "clash-meta", ""]
)
@pytest.mark.parametrize("placeholder", [True, False])
def test_link_of_an_inactive_user_shows_no_hosts(
    use_engine, parity_settings, live, call, client, placeholder
):
    path = f"/sub/alice/{KEY}"
    # Without a client the link returns the HTML page.
    request = (f"{path}/{client}",) if client else (path, "", "text/html")
    with Session(use_engine) as db:
        row = db.query(Settings).first()
        row.subscription = {
            **row.subscription,
            "placeholder_if_disabled": placeholder,
        }
        db.commit()
    assert shows_hosts(live(*request)[2])
    with Session(use_engine) as db:
        db.query(User).filter_by(username="alice").one().enabled = False
        db.commit()
    try:
        status, _, body = live(*request)
        assert status == 200 and not shows_hosts(body)
        with Session(use_engine) as db:
            alice = db.query(User).filter_by(username="alice").one()
            # The panel and the CLI can still show what the user would get.
            assert shows_hosts(share.generate_subscription(alice, "links"))
    finally:
        with Session(use_engine) as db:
            db.query(User).filter_by(username="alice").one().enabled = True
            db.commit()


def test_long_user_agent_is_cut_to_the_column(use_engine, live):
    status, *_ = live(f"/sub/alice/{KEY}", "x" * 5000)
    assert status == 200
    with Session(use_engine) as db:
        alice = db.query(User).filter_by(username="alice").one()
        assert alice.sub_last_user_agent == "x" * 512


def test_default_xray_config_listens_on_this_device_only(use_engine):
    db, alice = user(use_engine)
    config = json.loads(share.generate_subscription(alice, "xray"))
    db.close()
    configs = config if isinstance(config, list) else [config]
    for item in configs:
        assert item["inbounds"]
        assert {i["listen"] for i in item["inbounds"]} == {"127.0.0.1"}


@pytest.mark.parametrize(
    "stored,expected",
    [("t.me/support", ""), ("t.me/mine", "t.me/mine"), ("", "")],
)
def test_seeded_support_link_is_cleared(stored, expected):
    engine = create_engine("sqlite://")
    config = alembic_config(engine)
    command.upgrade(config, "8e4b7d1c3a52")
    with Session(engine) as db:
        row = db.query(Settings).one()
        assert row.subscription["support_link"] == "t.me/support"
        before = {**row.subscription, "support_link": stored}
        row.subscription = before
        db.commit()
    command.upgrade(config, "c71f0a9d5e28")
    with Session(engine) as db:
        after = db.query(Settings).one().subscription
    assert after == {**before, "support_link": expected}
    engine.dispose()
