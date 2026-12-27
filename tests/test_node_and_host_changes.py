"""Deleting or changing services, nodes and hosts: what stays in the database
and which nodes get a new user list."""

import asyncio
import json
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import urlsplit

import pytest
from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.exc import NoResultFound
from sqlalchemy.orm import Session

from app import marznode
from app.db import crud
from app.db.quotas import QuotaError
from app.db.models import (
    Admin,
    AdminQuota,
    HostChain,
    Inbound,
    InboundHost,
    Node,
    NodeUsage,
    NodeUserUsage,
    Service,
    User,
    hosts_services,
)
from app.models.node import NodeCreate, NodeModify
from app.models.proxy import InboundHost as HostInput
from app.models.proxy import InboundHostResponse
from app.models.service import ServiceModify
from app.models.admin import QuotaSettings
from app.models.user import InvalidExpiry, UserCreate, UserModify
from app.routes import admin as admin_routes
from app.routes import inbounds as host_routes
from app.routes import node as node_routes
from app.routes import service as service_routes
from app.routes import user as user_routes
from app.routes.subscription_templates import host_generated
from app.utils import share

ROOT = SimpleNamespace(id=1, username="root", is_sudo=True)
CONFIG = json.dumps({"protocol": "vless", "network": "tcp", "port": 443})
HOUR = datetime(2026, 1, 7, 12)


@pytest.fixture(params=["foreign keys off", "foreign keys on"])
def db(request, tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'panel.sqlite3'}")
    config = Config(attributes={"connection": engine})
    config.set_main_option(
        "script_location",
        str(Path(__file__).resolve().parents[1] / "app/db/migrations"),
    )
    command.upgrade(config, "head")
    engine.dispose()
    if request.param == "foreign keys on":

        @event.listens_for(engine, "connect")
        def enforce(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")

    def inbound(id, node_id):
        return Inbound(
            id=id,
            tag=f"in-{id}",
            protocol="vless",
            config=CONFIG,
            node_id=node_id,
        )

    with Session(engine, autoflush=False) as db:
        inbounds = [inbound(1, 11), inbound(2, 12), inbound(3, 13)]
        plan = Service(id=1, name="plan", inbounds=inbounds[:2])
        other = Service(id=2, name="other", inbounds=inbounds[2:])
        db.add_all(
            [
                Node(id=i, name=f"node-{i}", address=f"n{i}", port=53042)
                for i in range(11, 14)
            ]
        )
        db.flush()
        db.add_all([Admin(id=1, username="root", is_sudo=True), plan, other])
        db.add(Admin(id=2, username="owner"))
        db.flush()
        db.add_all(
            [
                User(id=1, username="one", key="a1", admin_id=2),
                User(id=2, username="two", key="a2", admin_id=2),
                User(id=3, username="off", key="a3", admin_id=2),
            ]
        )
        db.flush()
        for user_id in (1, 2):
            db.get(User, user_id).services = [plan]
        off = db.get(User, 3)
        off.services, off.enabled, off.activated = [other], False, False
        db.commit()
        yield db
    engine.dispose()


@pytest.fixture
def resync(monkeypatch):
    """Record the node ids of each resync; fail on any per-user update."""
    calls = AsyncMock(return_value=0)

    def refuse(*args, **kwargs):
        raise AssertionError("one update per user")

    monkeypatch.setattr(marznode.operations, "resync_nodes", calls)
    monkeypatch.setattr(marznode.operations, "update_user", refuse)
    return calls


def host(db, id, chain=(), **values):
    values = {
        "remark": f"host-{id}",
        "address": f"h{id}.example.com",
        "host_protocol": "vless",
        "host_network": "tcp",
        "port": 443,
        "universal": True,
        **values,
    }
    row = InboundHost(id=id, **values)
    row.chain = [HostChain(chained_host_id=i) for i in chain]
    db.add(row)
    db.commit()
    return row


def configs(db, chaining_support=True, key="a" * 32):
    found = share.generate_user_configs(
        key,
        1,
        share.setup_format_variables({"used_traffic": 0}),
        chaining_support,
        db,
    )
    return sorted(c.remark for c in found)


# ------------------------------------------------------------- services


def test_deleting_a_service_resyncs_its_nodes_after_the_commit(db, resync):
    def committed(node_ids):
        with Session(db.get_bind()) as other:
            assert other.get(Service, 1) is None

    resync.side_effect = committed
    asyncio.run(service_routes.remove_service(db.get(Service, 1), db, ROOT))
    resync.assert_awaited_once_with({11, 12})


def test_deleting_a_service_does_not_block_the_event_loop(
    db, resync, monkeypatch
):
    threads = []
    delete = crud.remove_service

    def record(*args):
        threads.append(threading.get_ident())
        return delete(*args)

    monkeypatch.setattr(crud, "remove_service", record)
    resync.side_effect = lambda _: threads.append(threading.get_ident())
    asyncio.run(service_routes.remove_service(db.get(Service, 1), db, ROOT))
    deleted, resynced = threads
    # asyncio.run uses this thread for the event loop.
    assert deleted != threading.get_ident()
    assert resynced == threading.get_ident()


def test_deleting_a_service_clears_its_host_links(db, resync):
    plan, other = db.get(Service, 1), db.get(Service, 2)
    host(db, 5, universal=False, services=[plan, other])
    asyncio.run(service_routes.remove_service(plan, db, ROOT))
    assert db.execute(select(hosts_services)).all() == [(5, 2)]


def test_changing_a_service_resyncs_changed_nodes_once(db, resync):
    asyncio.run(
        service_routes.modify_service(
            db.get(Service, 1), ServiceModify(inbound_ids=[1, 3]), db, ROOT
        )
    )
    # Node 12 lost the service, node 13 gained it, node 11 kept it.
    resync.assert_awaited_once_with({12, 13})


@pytest.mark.parametrize("change", [{"name": "new"}, {"inbound_ids": [2, 1]}])
def test_renaming_a_service_leaves_nodes_alone(db, resync, change):
    asyncio.run(
        service_routes.modify_service(
            db.get(Service, 1), ServiceModify(**change), db, ROOT
        )
    )
    assert not any(call.args[0] for call in resync.await_args_list)


def test_bulk_disable_and_enable_resync_once(db, resync):
    asyncio.run(admin_routes.disable_users("owner", db, ROOT))
    resync.assert_awaited_once_with({11, 12})
    assert not any(u.enabled or u.activated for u in db.query(User))
    resync.reset_mock()
    # Nothing is served now, so a second run has nothing to send.
    asyncio.run(admin_routes.disable_users("owner", db, ROOT))
    resync.assert_awaited_once_with(set())
    resync.reset_mock()
    asyncio.run(admin_routes.enable_users("owner", db, ROOT))
    resync.assert_awaited_once_with({11, 12, 13})
    assert all(u.enabled and u.activated for u in db.query(User))


# --------------------------------------------------------------- users


@pytest.fixture
def sent(monkeypatch):
    """The inbounds each per-user update was sent for, and as what."""
    calls = []

    def update(user, old_inbounds=None, remove=False):
        nodes = {i.node_id for i in user.inbounds}
        nodes |= {i[0] for i in old_inbounds or ()}
        calls.append((user.id, nodes, remove))

    monkeypatch.setattr(marznode.operations, "update_user", update)
    monkeypatch.setattr(user_routes, "notify", AsyncMock())
    return calls


def edit(db, user_id, admin=ROOT, **changes):
    user = db.get(User, user_id)
    change = UserModify(username=user.username, **changes)
    return asyncio.run(user_routes.modify_user(user, change, db, admin, None))


def test_edit_during_a_suspension_reaches_old_and_new_nodes(db, sent):
    db.add(AdminQuota(admin_id=2, traffic_limit=10, used_traffic=10))
    db.commit()
    # The review that disconnects the owner's users has not run yet.
    assert db.get(User, 1).activated and not db.get(User, 1).is_active
    edit(db, 1, service_ids=[2])
    assert sent == [(1, {11, 12, 13}, True)]
    assert not db.get(User, 1).activated


def test_edit_without_changes_for_nodes_sends_nothing(db, sent):
    edit(db, 1, note="text")
    edit(db, 3, note="text")
    assert not sent


@pytest.mark.parametrize(
    "action",
    [
        "enable_user",
        "disable_user",
        "reset_user_data_usage",
        "revoke_user_subscription",
        "remove_user",
        "modify_user",
        "set_owner",
    ],
)
def test_user_removed_in_the_meantime_stays_removed(
    db, sent, monkeypatch, action
):
    user = db.get(User, 3 if action == "enable_user" else 1)
    monkeypatch.setattr(crud, "get_user", lambda db, username: user)
    assert not user.removed
    with Session(db.get_bind()) as other:
        crud.remove_user(other, other.get(User, user.id))
    args = {
        "modify_user": (user, UserModify(username="one"), db, ROOT, None),
        "set_owner": ("one", "root", db, ROOT),
    }.get(action, (user, db, ROOT, None))
    with pytest.raises(HTTPException) as error:
        asyncio.run(getattr(user_routes, action)(*args))
    assert error.value.status_code == 404
    assert not sent
    db.expire_all()
    assert user.removed and not user.activated


def test_edit_drops_services_withdrawn_from_the_admin(db, sent):
    db.get(User, 1).services = db.query(Service).all()
    db.commit()
    limited = SimpleNamespace(
        id=2,
        username="owner",
        is_sudo=False,
        all_services_access=False,
        service_ids=[1],
    )
    edit(db, 1, note="by sudo")
    assert {s.id for s in db.get(User, 1).services} == {1, 2}
    edit(db, 1, limited, note="by owner")
    assert {s.id for s in db.get(User, 1).services} == {1}
    assert sent == [(1, {11, 12, 13}, False)]


OWNER = SimpleNamespace(
    id=2,
    username="owner",
    is_sudo=False,
    all_services_access=True,
    service_ids=[],
)
REFUSED = {
    "already enabled": (HTTPException, "enable_user", 1, ROOT, None),
    "already disabled": (HTTPException, "disable_user", 3, ROOT, None),
    "cleanup protection": (
        HTTPException,
        "modify_user",
        1,
        OWNER,
        {"protected_from_cleanup": True},
    ),
    "expiry": (InvalidExpiry, "modify_user", 1, ROOT, {"note": "text"}),
}


@contextmanager
def refused(db, error):
    """The error must not leave a transaction, which would hold locks."""
    with pytest.raises(error):
        yield
    assert not db.in_transaction()


@pytest.mark.parametrize("case", REFUSED)
def test_refused_change_of_a_user_ends_the_transaction(db, sent, case):
    error, action, user_id, admin, change = REFUSED[case]
    user = db.get(User, user_id)
    if case == "expiry":
        user.expire_strategy = "start_on_first_use"
        db.commit()
    args = (user, db, admin, None)
    if action == "modify_user":
        change = UserModify(username=user.username, **change)
        args = (user, change, db, admin, None)
    with refused(db, error):
        asyncio.run(getattr(user_routes, action)(*args))
    assert not sent


def test_refused_quota_changes_end_the_transaction(db, sent):
    settings = QuotaSettings(
        mode="actual",
        user_limit=3,
        traffic_limit=None,
        expires_at=None,
        monthly=False,
        warning_percent=80,
    )
    with refused(db, QuotaError):
        asyncio.run(admin_routes.set_quota("root", settings, db, ROOT))
    with refused(db, QuotaError):
        asyncio.run(admin_routes.reset_quota("owner", db, ROOT))
    db.add(AdminQuota(admin_id=2, user_limit=3))
    db.commit()
    new = UserCreate(username="four", expire_strategy="never", service_ids=[])
    with refused(db, QuotaError):
        asyncio.run(user_routes.add_user(new, db, OWNER, None))
    db.get(User, 1).admin_id = None
    db.commit()
    db.add(User(username="more", key="a4", admin_id=2))
    db.commit()
    with refused(db, QuotaError):
        asyncio.run(user_routes.set_owner("one", "owner", db, ROOT))


def test_admin_removed_twice_ends_the_transaction(db):
    gone = db.get(Admin, 2)
    with Session(db.get_bind()) as other:
        other.query(User).filter(User.admin_id == 2).update({"admin_id": None})
        other.delete(other.get(Admin, 2))
        other.commit()
    with refused(db, NoResultFound):
        crud.remove_admin(db, gone)


# ---------------------------------------------------------------- nodes


@pytest.fixture
def connected(monkeypatch):
    node = SimpleNamespace(stop=AsyncMock(return_value=True))
    monkeypatch.setattr(marznode, "nodes", {11: node})
    monkeypatch.setattr(marznode.operations, "add_node", AsyncMock())
    monkeypatch.setattr(node_routes, "get_tls_certificate", lambda db: None)
    return node


def change_node(db, **changes):
    return asyncio.run(
        node_routes.modify_node(11, NodeModify(**changes), db, ROOT)
    )


@pytest.mark.parametrize("cleared", [True, False])
def test_disabled_node_is_told_to_drop_its_users(db, connected, cleared):
    connected.stop.return_value = cleared
    node = change_node(db, status="disabled")
    connected.stop.assert_awaited_once_with(clear_users=True)
    assert 11 not in marznode.nodes
    assert (node.message is None) is cleared
    assert cleared or "n11 port 53042" in node.message
    assert change_node(db, status="healthy").message is None


@pytest.mark.parametrize("cleared", [True, False])
def test_deleted_node_is_told_to_drop_its_users(db, connected, cleared):
    connected.stop.return_value = cleared
    result = asyncio.run(node_routes.remove_node(11, db, ROOT))
    connected.stop.assert_awaited_once_with(clear_users=True)
    assert (result["message"] is None) is cleared
    assert cleared or "n11 port 53042" in result["message"]


@pytest.mark.parametrize("cleared", [True, False])
@pytest.mark.parametrize("change", [{"address": "new"}, {"port": 6000}])
def test_old_server_of_a_moved_node_drops_its_users(
    db, connected, change, cleared
):
    connected.stop.return_value = cleared
    node = change_node(db, **change)
    connected.stop.assert_awaited_once_with(clear_users=True)
    marznode.operations.add_node.assert_awaited_once()
    assert (node.message is None) is cleared
    assert cleared or "n11 port 53042" in node.message


@pytest.mark.parametrize(
    "change",
    [
        {"name": "renamed"},
        {"usage_coefficient": 2},
        {"connection_backend": "grpclib", "proxy_url": "socks5://localhost:1"},
        {"name": "renamed", "address": "n11", "port": 53042},
    ],
)
def test_reconnecting_a_node_keeps_its_users(db, connected, change):
    change_node(db, **change)
    connected.stop.assert_awaited_once_with(clear_users=False)


def test_deleting_a_node_keeps_usage_without_loading_it(db):
    db.add_all(
        [
            NodeUserUsage(
                user_id=1, node_id=n, created_at=HOUR, used_traffic=traffic
            )
            for n, traffic in ((11, 5), (12, 7), (13, 100))
        ]
    )
    db.add(NodeUsage(node_id=11, created_at=HOUR, uplink=1, downlink=2))
    db.commit()
    loaded = []
    event.listen(
        NodeUserUsage, "load", lambda target, _: loaded.append(target)
    )
    db.expire_all()
    db.expunge_all()
    for node_id in (11, 12):
        asyncio.run(node_routes.remove_node(node_id, db, ROOT))
    assert not loaded
    assert db.scalar(select(func.sum(NodeUserUsage.used_traffic))) == 112
    assert db.scalars(select(NodeUsage.node_id)).all() == [None]

    usage = crud.get_user_usages(db, db.get(User, 1), HOUR, HOUR)
    series = {n.node_name: (n.node_id, n.usages) for n in usage.node_usages}
    timestamp = 1767787200
    assert series == {
        "Deleted node": (None, [(timestamp, 12)]),
        "node-13": (13, [(timestamp, 100)]),
    }
    assert usage.total == 112


@pytest.mark.parametrize("coefficient", [0, 2.5])
def test_node_coefficient_is_saved(db, coefficient):
    node = crud.create_node(
        db,
        NodeCreate(name="new", address="new", usage_coefficient=coefficient),
    )
    assert node.usage_coefficient == coefficient
    crud.update_node(db, node, NodeModify(usage_coefficient=1))
    crud.update_node(db, node, NodeModify(usage_coefficient=coefficient))
    assert node.usage_coefficient == coefficient
    crud.update_node(db, node, NodeModify(name="renamed"))
    assert node.usage_coefficient == coefficient


# ---------------------------------------------------------------- hosts


def remove_directly(db):
    host_routes.delete_host(6, db)


def remove_with_inbound(db):
    keep = [SimpleNamespace(tag="in-1", config=CONFIG)]
    crud.ensure_node_inbounds(db, keep, 11)


def remove_with_node(db):
    asyncio.run(node_routes.remove_node(11, db, ROOT))


@pytest.mark.parametrize(
    "remove", [remove_directly, remove_with_inbound, remove_with_node]
)
def test_host_with_a_deleted_hop_is_never_sent(db, monkeypatch, remove):
    extra = Inbound(
        id=4, tag="in-4", protocol="vless", config=CONFIG, node_id=11
    )
    db.add(extra)
    db.commit()
    host(db, 6, inbound=extra, universal=False)
    host(db, 7)
    chained = host(db, 8, chain=[7, 6])
    assert configs(db) == ["host-7", "host-8"]

    remove(db)
    db.expire_all()
    assert db.get(InboundHost, 6) is None
    steps = select(HostChain.chained_host_id).order_by(HostChain.seq)
    assert db.scalars(steps).all() == [7, None]
    assert chained.chain_ids == [7]
    assert InboundHostResponse.model_validate(chained).chain_ids == [7]
    assert configs(db) == ["host-7"]
    assert configs(db, chaining_support=False) == ["host-7"]
    generated = host_generated(8, db, None)
    assert not any(generated.model_dump().values())

    @contextmanager
    def same_database():
        yield db

    monkeypatch.setattr(share, "GetDB", same_database)
    links = share.generate_subscription(db.get(User, 1), "links")
    addresses = [urlsplit(link).hostname for link in links.splitlines()]
    assert addresses == ["h7.example.com"]


@pytest.mark.parametrize("chain", [[6], [7, 6]])
@pytest.mark.parametrize("opened", ["before the deletion", "after it"])
def test_renaming_a_host_keeps_its_deleted_hop(db, chain, opened):
    def form():
        row = InboundHostResponse.model_validate(host_routes.get_host(8, db))
        return row.model_dump(mode="json", exclude={"id"})

    def save(**changes):
        host_routes.update_host(8, HostInput(**{**values, **changes}), db)
        db.expire_all()
        return configs(db)

    for id in (6, 7):
        host(db, id)
    host(db, 8, chain=chain)
    values = form()
    host_routes.delete_host(6, db)
    db.expire_all()
    if opened == "after it":
        values = form()

    # The dashboard sends back every field it does not edit.
    assert save(remark="renamed") == ["host-7"]
    assert save(remark="again") == ["host-7"]
    assert None in db.scalars(select(HostChain.chained_host_id)).all()

    # Null clears the chain, a different list replaces it.
    assert save(chain_ids=None) == ["host-7", "host-8"]
    assert db.get(InboundHost, 8).chain == []
    assert save(chain_ids=[7]) == ["host-7", "host-8"]
    assert db.get(InboundHost, 8).chain_ids == [7]


def test_replacing_a_broken_chain_in_one_request(db):
    for id in (5, 6, 7):
        host(db, id)
    broken = host(db, 8, chain=[7, 6])
    host_routes.delete_host(6, db)
    db.expire_all()
    crud.update_host(
        db,
        broken,
        HostInput(remark="fixed", address="a", chain_ids=[7, 5]),
    )
    assert [c.chained_host_id for c in broken.chain] == [7, 5]


@pytest.mark.parametrize("key", ["a", "abc", "ab" * 32])
def test_configs_are_generated_for_keys_of_any_length(db, key):
    host(db, 5)
    assert configs(db, key=key) == ["host-5"]


def test_host_create_and_update_save_the_same_fields(db):
    for i in (5, 6, 7):
        host(db, i)
    values = dict(
        remark="full",
        address="full.example.com",
        uuid="8a5a4b0e-6d3c-4d63-9d0f-0f1a2b3c4d5e",
        password="secret",
        protocol="vless",
        network="ws",
        port=8443,
        sni="sni.example.com",
        host="host.example.com",
        path="/path",
        security="tls",
        alpn="h2",
        fingerprint="chrome",
        allowinsecure=True,
        is_disabled=True,
        fragment={"packets": "tlshello", "length": "1-2", "interval": "3"},
        noise=[{"type": "rand", "packet": "1", "delay": "1-2"}],
        http_headers={"X-Test": "1"},
        mtu=1400,
        dns_servers="1.1.1.1",
        allowed_ips="0.0.0.0/0",
        header_type="none",
        reality_public_key="pbk",
        reality_short_ids=["ab"],
        flow="xtls-rprx-vision",
        shadowtls_version=3,
        shadowsocks_method="aes-128-gcm",
        splithttp_settings={"mode": "auto"},
        early_data=10,
        mux_settings={"protocol": "mux_cool"},
        universal=True,
        service_ids=[1, 2],
        weight=9,
        chain_ids=[7, 5, 6],
        sing_box_override={"connect_timeout": "5s"},
        clash_override={"udp": True},
    )
    # A new API field must be added here and to the shared mapping.
    assert set(HostInput.model_fields) - set(values) == {
        "inbound_id",
        "xray_template_id",
    }

    created = crud.add_host(db, None, HostInput(**values))
    updated = crud.update_host(db, db.get(InboundHost, 5), HostInput(**values))
    for row in (created, updated):
        db.refresh(row)
        saved = InboundHostResponse.model_validate(row).model_dump()
        assert saved.pop("id") == row.id
        assert saved == HostInput(**values).model_dump()

    crud.update_host(
        db, created, HostInput(remark="a", address="a", chain_ids=[6, 7, 99])
    )
    assert created.chain_ids == [6, 7]
    assert created.is_disabled is False
