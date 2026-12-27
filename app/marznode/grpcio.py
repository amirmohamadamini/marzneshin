import asyncio
import atexit

from grpc import ChannelConnectivity
from grpc.aio import insecure_channel

from .base import MarzNodeBase
from .database import MarzNodeDB
from .marznode_pb2 import (  # pylint: disable=no-name-in-module
    UserData,
    User,
    Inbound,
    BackendLogsRequest,
)
from .marznode_pb2_grpc import MarzServiceStub

INT_MAX = 2**31 - 1

channel_options = [
    ("grpc.keepalive_time_ms", 8000),
    ("grpc.keepalive_timeout_ms", 5000),
    ("grpc.http2.max_pings_without_data", 0),
    ("grpc.keepalive_permit_without_calls", 1),
    ("grpc.max_connection_idle_ms", INT_MAX),
    ("grpc.client_idle_timeout_ms", INT_MAX),
    ("grpc.max_connection_age_ms", INT_MAX),
]


class MarzNodeGRPCIO(MarzNodeBase, MarzNodeDB):
    def __init__(
        self, node_id: int, address: str, port: int, usage_coefficient: int = 1
    ):
        super().__init__(node_id, usage_coefficient, queue_limit=5)
        self._address = address
        self._port = port

        self._channel = insecure_channel(
            f"{self._address}:{self._port}", channel_options
        )
        self._stub = MarzServiceStub(self._channel)
        self._monitor_task = asyncio.create_task(self._monitor_channel())
        atexit.register(self._close_channel)

    async def stop(self, clear_users: bool = False) -> bool:
        atexit.unregister(self._close_channel)
        self._monitor_task.cancel()
        await asyncio.gather(self._monitor_task, return_exceptions=True)
        cleared = True
        if clear_users:
            cleared = await self._clear_users()
        else:
            await self._disconnect()
        await self._channel.close()
        return cleared

    def _close_channel(self):
        asyncio.run(self._channel.close())

    async def _monitor_channel(self):
        while True:
            state = self._channel.get_state(try_to_connect=True)
            if state == ChannelConnectivity.SHUTDOWN:
                return
            if state == ChannelConnectivity.READY:
                try:
                    await self._ensure_stream()
                except Exception as exc:
                    self._sync_failed("snapshot", exc)
            else:
                await self._disconnect()
                self._mark_unhealthy()

            if state != ChannelConnectivity.READY:
                await self._channel.wait_for_state_change(state)
            elif not self.synced:
                # A rejected snapshot can leave the transport READY.
                await asyncio.sleep(10)
            else:
                changed = asyncio.create_task(
                    self._channel.wait_for_state_change(state)
                )
                try:
                    await asyncio.wait(
                        (changed, self._streaming_task),
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    if changed.done():
                        await changed
                    else:
                        await asyncio.sleep(10)
                finally:
                    changed.cancel()
                    await asyncio.gather(changed, return_exceptions=True)

    async def _stream_user_updates(self):
        stream = self._stub.SyncUsers()
        try:
            while True:
                user_update = await self._next_update()
                user = user_update["user"]
                await stream.write(
                    UserData(
                        user=User(
                            id=user.id, username=user.username, key=user.key
                        ),
                        inbounds=[
                            Inbound(tag=t) for t in user_update["inbounds"]
                        ],
                    )
                )
        finally:
            stream.cancel()

    async def get_logs(self, name: str = "xray", include_buffer=True):
        async for response in self._stub.StreamBackendLogs(
            BackendLogsRequest(
                backend_name=name, include_buffer=include_buffer
            )
        ):
            yield response.line
