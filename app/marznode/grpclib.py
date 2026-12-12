import asyncio
import atexit
import tempfile
from pathlib import Path

from grpclib.client import Channel

from .base import MarzNodeBase
from .database import MarzNodeDB
from .marznode_grpc import MarzServiceStub
from .marznode_pb2 import (
    UserData,
    User,
    Inbound,
    BackendLogsRequest,
)
from ..config.env import NODE_TLS_CA_FILE
from ..utils.crypto import create_secure_context


class MarzNodeGRPCLIB(MarzNodeBase, MarzNodeDB):
    def __init__(
        self,
        node_id: int,
        address: str,
        port: int,
        ssl_key: str,
        ssl_cert: str,
        usage_coefficient: int = 1,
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

        self._channel = Channel(self._address, self._port, ssl=ctx)
        self._stub = MarzServiceStub(self._channel)
        self._monitor_task = asyncio.create_task(self._monitor_channel())
        atexit.register(self._channel.close)

    async def stop(self):
        atexit.unregister(self._channel.close)
        self._monitor_task.cancel()
        await asyncio.gather(self._monitor_task, return_exceptions=True)
        await self._stop_stream()
        self._channel.close()

    async def _monitor_channel(self):
        while True:
            try:
                await asyncio.wait_for(self._channel.__connect__(), timeout=2)
            except Exception as exc:
                await self._stop_stream()
                self._sync_failed("connection", exc)
            else:
                try:
                    await self._ensure_stream()
                except Exception as exc:
                    self._sync_failed("snapshot", exc)
            await asyncio.sleep(10)

    async def _stream_user_updates(self):
        async with self._stub.SyncUsers.open() as stream:
            while True:
                user_update = await self._updates_queue.get()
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
