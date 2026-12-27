import asyncio
import atexit
import hashlib
import tempfile
from pathlib import Path

from grpclib.client import Channel
from grpclib.protocol import H2Protocol
from python_socks.async_.asyncio import Proxy

from .base import MarzNodeBase
from .database import MarzNodeDB
from .marznode_grpc import MarzServiceStub
from .marznode_pb2 import (  # pylint: disable=no-name-in-module
    UserData,
    User,
    Inbound,
    BackendLogsRequest,
)
from ..config.env import NODE_TLS_CA_FILE
from ..utils.crypto import create_secure_context

DIRECT_CONNECT_TIMEOUT = 2
PROXY_CONNECT_TIMEOUT = 10


class CertificateRefused(ConnectionError):
    """The node shows another certificate than before."""


class NodeChannel(Channel):
    """A grpclib channel that checks the node's certificate on each connection.

    `check_certificate` gets the SHA-256 fingerprint before any request is
    sent. Leave it out if the TLS context verifies the node already.
    """

    def __init__(self, *args, check_certificate=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._check_certificate = check_certificate

    async def _open(self) -> H2Protocol:
        return await super()._create_connection()

    async def _create_connection(self) -> H2Protocol:
        protocol = await self._open()
        if self._check_certificate is None:
            return protocol
        transport = protocol.connection._transport
        try:
            certificate = transport.get_extra_info("ssl_object").getpeercert(
                binary_form=True
            )
            fingerprint = hashlib.sha256(certificate).hexdigest()
            if not self._check_certificate(fingerprint):
                raise CertificateRefused
        except BaseException:
            transport.abort()
            raise
        return protocol


class ProxiedChannel(NodeChannel):
    """A channel that reaches the node through a proxy.

    The proxy only relays TCP: TLS and gRPC run end to end with the node.
    """

    def __init__(self, *args, proxy_url: str, **kwargs):
        super().__init__(*args, **kwargs)
        self._proxy_url = proxy_url

    async def _open(self) -> H2Protocol:
        proxy = Proxy.from_url(self._proxy_url)
        sock = await proxy.connect(
            dest_host=self._host,
            dest_port=self._port,
            timeout=PROXY_CONNECT_TIMEOUT,
        )
        try:
            _, protocol = await self._loop.create_connection(
                self._protocol_factory,
                sock=sock,
                ssl=self._ssl,
                server_hostname=(
                    (self._config.ssl_target_name_override or self._host)
                    if self._ssl is not None
                    else None
                ),
            )
        except BaseException:
            sock.close()
            raise
        return protocol


class MarzNodeGRPCLIB(MarzNodeBase, MarzNodeDB):
    _connect_timeout = DIRECT_CONNECT_TIMEOUT

    def __init__(
        self,
        node_id: int,
        address: str,
        port: int,
        ssl_key: str,
        ssl_cert: str,
        usage_coefficient: int = 1,
        proxy_url: str | None = None,
    ):
        super().__init__(node_id, usage_coefficient, queue_limit=1)
        self._address = address
        self._port = port

        with tempfile.TemporaryDirectory() as directory:
            cert = Path(directory) / "client.pem"
            key = Path(directory) / "client.key"
            cert.write_text(ssl_cert, encoding="ascii")
            key.write_text(ssl_key, encoding="ascii")
            ctx = create_secure_context(str(cert), str(key), NODE_TLS_CA_FILE)

        # A certificate from a trusted issuer can be renewed at any time.
        check = None if NODE_TLS_CA_FILE else self.check_certificate
        if proxy_url:
            self._channel = ProxiedChannel(
                self._address,
                self._port,
                ssl=ctx,
                proxy_url=proxy_url,
                check_certificate=check,
            )
            self._connect_timeout = PROXY_CONNECT_TIMEOUT + 2
        else:
            self._channel = NodeChannel(
                self._address, self._port, ssl=ctx, check_certificate=check
            )
        self._stub = MarzServiceStub(self._channel)
        self._monitor_task = asyncio.create_task(self._monitor_channel())
        atexit.register(self._channel.close)

    async def stop(self, clear_users: bool = False) -> bool:
        atexit.unregister(self._channel.close)
        self._monitor_task.cancel()
        await asyncio.gather(self._monitor_task, return_exceptions=True)
        cleared = True
        if clear_users:
            cleared = await self._clear_users()
        else:
            await self._disconnect()
        self._channel.close()
        return cleared

    async def _monitor_channel(self):
        synced_connection = None
        while True:
            try:
                connection = await asyncio.wait_for(
                    self._channel.__connect__(), timeout=self._connect_timeout
                )
            except Exception as exc:
                await self._disconnect()
                self._sync_failed("connection", exc)
            else:
                try:
                    if connection is not synced_connection:
                        # grpclib reconnects on its own, and updates written
                        # to a dying connection are lost without an error.
                        await self._disconnect()
                    await self._ensure_stream()
                    synced_connection = connection
                except Exception as exc:
                    self._sync_failed("snapshot", exc)
            await asyncio.sleep(10)

    async def _stream_user_updates(self):
        async with self._stub.SyncUsers.open() as stream:
            while True:
                user_update = await self._next_update()
                user = user_update["user"]
                await stream.send_message(
                    UserData(
                        user=User(
                            id=user.id,
                            username=user.username,
                            key=user.key,
                        ),
                        inbounds=[
                            Inbound(tag=t) for t in user_update["inbounds"]
                        ],
                    )
                )

    async def get_logs(self, name: str = "xray", include_buffer=True):
        async with self._stub.StreamBackendLogs.open() as stm:
            await stm.send_message(
                BackendLogsRequest(
                    backend_name=name, include_buffer=include_buffer
                )
            )
            while True:
                response = await stm.recv_message()
                yield response.line
