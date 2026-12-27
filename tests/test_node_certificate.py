"""The panel sends users only to a node that shows the certificate it knows."""

import asyncio
import hashlib
import ssl
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from grpclib.server import Server
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import marznode
from app.db import crud
from app.db.models import Node
from app.marznode import database, grpclib, operations
from app.marznode.marznode_grpc import MarzServiceBase
from app.marznode.marznode_pb2 import (  # pylint: disable=no-name-in-module
    BackendsResponse,
    Empty,
)
from app.models.node import NodeCertificate, NodeCreate, NodeModify, NodeStatus
from app.routes import node as routes
from app.utils.crypto import generate_certificate
from tests.test_node_proxy import socks5_server

ROOT = SimpleNamespace(id=1, username="root", is_sudo=True)
PANEL = generate_certificate()


@pytest.fixture
def engine(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'panel.sqlite3'}")
    config = Config(attributes={"connection": engine})
    config.set_main_option(
        "script_location",
        str(Path(__file__).resolve().parents[1] / "app/db/migrations"),
    )
    command.upgrade(config, "head")
    monkeypatch.setattr(database, "GetDB", lambda: Session(engine))
    monkeypatch.setattr(marznode, "nodes", {})
    certificate = SimpleNamespace(certificate=PANEL["cert"], key=PANEL["key"])
    monkeypatch.setattr(routes, "get_tls_certificate", lambda db: certificate)
    with Session(engine) as db:
        db.add(Node(id=7, name="node", connection_backend="grpclib"))
        db.commit()
    yield engine
    engine.dispose()


class Service(MarzServiceBase):
    """Record every request that reaches the node."""

    def __init__(self):
        self.calls = []

    async def FetchBackends(self, stream):
        await stream.recv_message()
        self.calls.append("backends")
        await stream.send_message(BackendsResponse())

    async def RepopulateUsers(self, stream):
        await stream.recv_message()
        self.calls.append("users")
        await stream.send_message(Empty())

    async def SyncUsers(self, stream):
        async for _ in stream:
            self.calls.append("update")

    async def _unused(self, stream):
        raise AssertionError

    FetchUsersStats = FetchBackendConfig = RestartBackend = _unused
    StreamBackendLogs = GetBackendStats = _unused


@contextmanager
def files(tmp_path, pair):
    cert, key = tmp_path / "node.pem", tmp_path / "node.key"
    cert.write_text(pair["cert"])
    key.write_text(pair["key"])
    yield str(cert), str(key)


async def serve(tmp_path, pair, port=0):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    with files(tmp_path, pair) as names:
        context.load_cert_chain(*names)
    context.set_alpn_protocols(["h2"])
    service = Service()
    server = Server([service])
    await server.start("127.0.0.1", port, ssl=context)
    return server, service


def fingerprint(pair):
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(pair["cert"])).hexdigest()


def stored(engine):
    with Session(engine) as db:
        row = db.get(Node, 7)
        return row.certificate_fingerprint, row.refused_fingerprint, row


async def until(condition):
    for _ in range(300):
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("timeout")


async def connect(engine):
    with Session(engine) as db:
        node = db.get(Node, 7)
        certificate = routes.get_tls_certificate(db)
        await operations.add_node(node, certificate)
    return marznode.nodes[7]


@pytest.mark.parametrize("proxied", [False, True])
def test_changed_certificate_waits_for_a_sudo_admin(engine, tmp_path, proxied):
    first, second = generate_certificate(), generate_certificate()

    async def check():
        server, service = await serve(tmp_path, first)
        port = server._server.sockets[0].getsockname()[1]
        proxy = await socks5_server(port, {})
        proxy_port = proxy.sockets[0].getsockname()[1]
        with Session(engine) as db:
            node = db.get(Node, 7)
            node.address, node.port = "127.0.0.1", port
            if proxied:
                # The proxy only takes host names.
                node.address = "node.test"
                node.proxy_url = "socks5://{}@127.0.0.1:{}".format(
                    "a:b", proxy_port
                )
            db.commit()
        node = await connect(engine)
        await until(lambda: node.synced)
        assert service.calls == ["backends", "users"]
        assert stored(engine)[:2] == (fingerprint(first), None)

        # The same certificate again, then another one on the same address.
        node = await connect(engine)
        await until(lambda: node.synced)
        await operations.remove_node(7)
        server.close()
        await server.wait_closed()
        server, service = await serve(tmp_path, second, port)
        node = await connect(engine)
        await until(lambda: stored(engine)[1])
        await until(lambda: node._unhealthy_reported)
        with pytest.raises(grpclib.CertificateRefused):
            await node.fetch_users_stats()
        assert service.calls == [] and not node.accepts_updates
        known, refused, row = stored(engine)
        assert (known, refused) == (fingerprint(first), fingerprint(second))
        assert row.status == NodeStatus.unhealthy
        assert row.message == crud.CERTIFICATE_CHANGED

        async def accept(value):
            with Session(engine) as db:
                return await routes.accept_certificate(
                    7, NodeCertificate(fingerprint=value), db, ROOT
                )

        with pytest.raises(HTTPException) as error:
            await accept("0" * 64)
        assert error.value.status_code == 409 and service.calls == []
        await accept(refused)
        await until(lambda: marznode.nodes[7].synced)
        assert service.calls == ["backends", "users"]
        known, refused, row = stored(engine)
        assert (known, refused) == (fingerprint(second), None)
        assert row.status == NodeStatus.healthy and row.message is None
        await operations.remove_node(7)
        server.close()
        proxy.close()

    asyncio.run(asyncio.wait_for(check(), 20))


def test_known_certificate_clears_the_warning(engine):
    with Session(engine) as db:
        assert crud.check_node_certificate(db, 7, "a" * 64)
        assert not crud.check_node_certificate(db, 7, "b" * 64)
        assert crud.check_node_certificate(db, 7, "a" * 64)
        row = db.get(Node, 7)
        assert row.refused_fingerprint is None and row.message is None
        assert not crud.check_node_certificate(db, 8, "a" * 64)


def test_verified_issuer_needs_no_known_certificate(monkeypatch, tmp_path):
    with files(tmp_path, PANEL) as (cert, _):
        monkeypatch.setattr(grpclib, "NODE_TLS_CA_FILE", cert)

        async def run():
            args = (7, "node.test", 1, PANEL["key"], PANEL["cert"])
            node = grpclib.MarzNodeGRPCLIB(*args)
            node._monitor_task.cancel()
            assert node._channel._check_certificate is None
            node._channel.close()

        asyncio.run(run())


def test_unencrypted_connection_is_only_for_this_host(engine, monkeypatch):
    async def add_node(node, certificate):
        pass

    monkeypatch.setattr(operations, "add_node", add_node)

    def create(address):
        node = NodeCreate(
            name=address,
            address=address,
            port=1000,
            connection_backend="grpcio",
        )
        with Session(engine) as db:
            return asyncio.run(routes.add_node(node, db, ROOT)).id

    def change(node_id, **values):
        with Session(engine) as db:
            node = NodeModify(**values)
            return asyncio.run(routes.modify_node(node_id, node, db, ROOT))

    with pytest.raises(HTTPException) as error:
        create("node.test")
    assert error.value.status_code == 422
    for address in ("127.0.0.1", "::1", "localhost"):
        create(address)
    with Session(engine) as db:
        # Saved by an older panel.
        db.add(
            Node(
                id=50,
                name="old",
                address="a.test",
                connection_backend="grpcio",
            )
        )
        db.commit()
    change(50, name="renamed", address="a.test", connection_backend="grpcio")
    with pytest.raises(HTTPException):
        change(50, address="b.test")
    change(50, address="localhost")
    with pytest.raises(HTTPException):
        change(7, address="c.test", connection_backend="grpcio")
