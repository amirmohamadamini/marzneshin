import asyncio
import ssl
import struct
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from fastapi import HTTPException
from pydantic import ValidationError

from app.db import crud
from app.marznode.grpclib import ProxiedChannel
from app.models.node import (
    NodeConnectionBackend,
    NodeCreate,
    NodeModify,
    NodeResponse,
    NodeStatus,
)
from app.utils.crypto import create_secure_context, generate_certificate

PROXY = "socks5://alice:s3cret@localhost:1080"
MASKED = "socks5://alice:***@localhost:1080"


def test_create_validates_proxy():
    node = NodeCreate(name="n", address="node.test", proxy_url=f" {PROXY}/ ")
    assert node.proxy_url == PROXY
    assert NodeCreate(name="n", address="a", proxy_url="").proxy_url is None
    with pytest.raises(ValidationError):
        NodeCreate(name="n", address="a", proxy_url="https://p.test:443")
    with pytest.raises(ValidationError, match="grpclib"):
        NodeCreate(
            name="n",
            address="a",
            proxy_url=PROXY,
            connection_backend=NodeConnectionBackend.grpcio,
        )


def test_response_masks_password():
    response = NodeResponse(
        id=1,
        name="n",
        address="a",
        proxy_url=PROXY,
        status=NodeStatus.healthy,
        backends=[],
    )
    assert response.model_dump()["proxy_url"] == MASKED
    assert "s3cret" not in response.model_dump_json()


def test_inbound_responses_mask_node_password():
    from app.models.proxy import Inbound

    field = Inbound.model_fields["node"].annotation
    node = field(id=1, name="n", address="a", proxy_url=PROXY)
    assert node.model_dump(mode="json")["proxy_url"] == MASKED


def stored_node(proxy_url=PROXY):
    return SimpleNamespace(
        proxy_url=proxy_url,
        status=NodeStatus.healthy,
        connection_backend=NodeConnectionBackend.grpclib,
    )


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ({}, PROXY),
        ({"name": "renamed"}, PROXY),
        ({"proxy_url": MASKED}, PROXY),
        ({"proxy_url": None}, None),
        ({"proxy_url": ""}, None),
        (
            {"proxy_url": "http://bob:new@localhost:3128"},
            "http://bob:new@localhost:3128",
        ),
    ],
)
def test_update_keeps_or_replaces_proxy(body, expected):
    node = stored_node()
    crud.update_node(Mock(), node, NodeModify(**body))
    assert node.proxy_url == expected


@pytest.mark.parametrize(
    "submitted",
    [
        # The old password must never follow a changed endpoint or user.
        "socks5://alice:***@localhost:1081",
        "socks5://alice:***@proxy.test:1080",
        "socks5://mallory:***@localhost:1080",
        "http://alice:***@localhost:1080",
        # A form opened before someone else changed the proxy.
        "socks5://alice:***@old-proxy.test:1080",
    ],
)
def test_update_rejects_altered_or_stale_mask(submitted):
    node = stored_node()
    db = Mock()
    with pytest.raises(ValueError, match="password"):
        crud.update_node(db, node, NodeModify(proxy_url=submitted))
    assert node.proxy_url == PROXY
    db.commit.assert_not_called()


def test_update_accepts_fresh_password_for_new_endpoint():
    node = stored_node()
    fresh = "socks5://alice:n3w@localhost:1090"
    crud.update_node(Mock(), node, NodeModify(proxy_url=fresh))
    assert node.proxy_url == fresh


def test_create_rejects_masked_password():
    with pytest.raises(ValidationError, match="password"):
        NodeCreate(name="n", address="a", proxy_url=MASKED)


def test_modify_route_rejects_stale_mask_before_reconnect(monkeypatch):
    from app.routes import node as route

    node = stored_node()
    monkeypatch.setattr(route.crud, "get_node_by_id", lambda db, i: node)
    update = Mock()
    monkeypatch.setattr(route.crud, "update_node", update)
    operations = Mock()
    monkeypatch.setattr(route.marznode, "operations", operations)
    body = NodeModify(proxy_url="socks5://alice:***@proxy.test:1080")
    with pytest.raises(HTTPException) as error:
        asyncio.run(route.modify_node(1, body, Mock(), None))
    assert error.value.status_code == 422
    assert "password" in error.value.detail
    update.assert_not_called()
    operations.remove_node.assert_not_called()
    operations.add_node.assert_not_called()


def test_modify_route_rejects_proxy_on_grpcio(monkeypatch):
    from app.routes import node as route

    node = stored_node()
    monkeypatch.setattr(route.crud, "get_node_by_id", lambda db, i: node)
    update = Mock()
    monkeypatch.setattr(route.crud, "update_node", update)

    for body in (
        {"connection_backend": "grpcio"},
        {"connection_backend": "grpcio", "proxy_url": MASKED},
    ):
        with pytest.raises(HTTPException) as error:
            asyncio.run(route.modify_node(1, NodeModify(**body), Mock(), None))
        assert error.value.status_code == 422

    node.connection_backend = NodeConnectionBackend.grpcio
    node.proxy_url = None
    with pytest.raises(HTTPException):
        asyncio.run(
            route.modify_node(1, NodeModify(proxy_url=PROXY), Mock(), None)
        )
    update.assert_not_called()


def tls_pair(tmp_path):
    client = generate_certificate()
    cert, key = tmp_path / "client.pem", tmp_path / "client.key"
    cert.write_text(client["cert"])
    key.write_text(client["key"])

    server_key = generate_certificate()["key"]
    private = serialization.load_pem_private_key(server_key.encode(), None)
    now = datetime.now(timezone.utc)
    name = x509.Name(
        [x509.NameAttribute(x509.NameOID.COMMON_NAME, "node.test")]
    )
    server_cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(private.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName("node.test")]), False
        )
        .sign(private, hashes.SHA256())
    )
    trusted = tmp_path / "server.pem"
    trusted.write_bytes(server_cert.public_bytes(serialization.Encoding.PEM))
    server_keyfile = tmp_path / "server.key"
    server_keyfile.write_text(server_key)
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(trusted, server_keyfile)
    server.load_verify_locations(cafile=str(cert))
    server.verify_mode = ssl.CERT_REQUIRED
    return create_secure_context(str(cert), str(key), str(trusted)), server


def socks5_server(node_port, seen):
    """A minimal SOCKS5 proxy with username/password auth."""

    async def handle(reader, writer):
        _, count = await reader.readexactly(2)
        methods = await reader.readexactly(count)
        assert 2 in methods
        writer.write(b"\x05\x02")
        _, ulen = await reader.readexactly(2)
        user = await reader.readexactly(ulen)
        (plen,) = await reader.readexactly(1)
        password = await reader.readexactly(plen)
        seen["auth"] = (user.decode(), password.decode())
        writer.write(b"\x01\x00")
        _, _, _, atyp = await reader.readexactly(4)
        assert atyp == 3, "host names must be resolved by the proxy"
        (hlen,) = await reader.readexactly(1)
        seen["host"] = (await reader.readexactly(hlen)).decode()
        (seen["port"],) = struct.unpack("!H", await reader.readexactly(2))
        upstream_reader, upstream_writer = await asyncio.open_connection(
            "127.0.0.1", node_port
        )
        writer.write(b"\x05\x00\x00\x01" + bytes(4) + bytes(2))

        async def pipe(src, dst):
            try:
                while data := await src.read(65536):
                    dst.write(data)
                    await dst.drain()
            finally:
                dst.close()

        await asyncio.gather(
            pipe(reader, upstream_writer),
            pipe(upstream_reader, writer),
            return_exceptions=True,
        )

    return asyncio.start_server(handle, "127.0.0.1", 0)


def test_channel_reaches_node_through_socks5_with_tls(tmp_path):
    client_ctx, server_ctx = tls_pair(tmp_path)
    seen = {}
    preface = asyncio.Event()

    async def node(reader, writer):
        ssl_object = writer.get_extra_info("ssl_object")
        seen["client_cert"] = ssl_object.getpeercert() is not None
        seen["preface"] = await reader.readexactly(24)
        preface.set()
        writer.close()

    async def check():
        node_server = await asyncio.start_server(
            node, "127.0.0.1", 0, ssl=server_ctx
        )
        node_port = node_server.sockets[0].getsockname()[1]
        proxy = await socks5_server(node_port, seen)
        proxy_port = proxy.sockets[0].getsockname()[1]
        async with node_server, proxy:
            channel = ProxiedChannel(
                "node.test",
                53042,
                ssl=client_ctx,
                proxy_url=f"socks5://alice:s3cret@localhost:{proxy_port}",
            )
            try:
                await channel.__connect__()
                await asyncio.wait_for(preface.wait(), 5)
            finally:
                channel.close()

    asyncio.run(asyncio.wait_for(check(), timeout=15))
    assert seen["auth"] == ("alice", "s3cret")
    assert (seen["host"], seen["port"]) == ("node.test", 53042)
    assert seen["client_cert"]
    assert seen["preface"].startswith(b"PRI * HTTP/2.0")


def test_channel_checks_node_hostname_through_proxy(tmp_path):
    client_ctx, server_ctx = tls_pair(tmp_path)
    seen = {}

    async def check():
        node_server = await asyncio.start_server(
            lambda r, w: w.close(), "127.0.0.1", 0, ssl=server_ctx
        )
        node_port = node_server.sockets[0].getsockname()[1]
        proxy = await socks5_server(node_port, seen)
        proxy_port = proxy.sockets[0].getsockname()[1]
        async with node_server, proxy:
            channel = ProxiedChannel(
                "other.test",
                53042,
                ssl=client_ctx,
                proxy_url=f"socks5://a:b@localhost:{proxy_port}",
            )
            try:
                with pytest.raises(ssl.SSLCertVerificationError):
                    await channel.__connect__()
            finally:
                channel.close()

    asyncio.run(asyncio.wait_for(check(), timeout=15))
