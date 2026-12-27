import asyncio
import logging
from abc import ABC

from sqlalchemy.exc import SQLAlchemyError

from ..models.node import NodeStatus
from .marznode_pb2 import (  # pylint: disable=no-name-in-module
    UserData,
    UsersData,
    Empty,
    User,
    Inbound,
    RestartBackendRequest,
    BackendConfig,
    Backend,
)

logger = logging.getLogger(__name__)

CLEAR_TIMEOUT = 5


class MarzNodeBase(ABC):
    def __init__(self, node_id: int, usage_coefficient: int, queue_limit: int):
        self.id = node_id
        self.usage_coefficient = usage_coefficient
        self._updates_queue = asyncio.Queue(queue_limit)
        self._cleanup_revision = 0
        self._sent_revision = 0
        self._sync_lock = asyncio.Lock()
        self._streaming_task = None
        self.synced = False
        self._collecting = False
        # Set when the panel gives the node up. It must stay empty then.
        self._stopped = False
        self._unhealthy_reported = False

    @property
    def accepts_updates(self) -> bool:
        """Whether single updates can reach the node. Otherwise the next full
        user list, which is read after this, contains the change."""
        return self.synced or self._collecting

    async def _stop_stream(self):
        if self._streaming_task is not None:
            self._streaming_task.cancel()
            await asyncio.gather(self._streaming_task, return_exceptions=True)
            self._streaming_task = None

    async def _disconnect(self):
        async with self._sync_lock:
            self.synced = False
            await self._stop_stream()

    async def _clear_users(self) -> bool:
        """Leave no users on a node that the panel will no longer manage.

        A node keeps its list when the connection closes, so ask it to drop
        all users. Call this with the monitor stopped, or it would send the
        full list again. Afterwards the stream is stopped."""
        self._stopped = True
        # A list that is being sent right now no longer counts as current.
        self._cleanup_revision += 1

        async def send_empty_list():
            async with self._sync_lock:
                self.synced = False
                await self._stop_stream()
                await self._repopulate_users([])

        try:
            # Waiting for a restart that holds the lock counts too.
            await asyncio.wait_for(send_empty_list(), timeout=CLEAR_TIMEOUT)
        except Exception as exc:
            self.synced = False
            await self._stop_stream()
            logger.warning(
                "Node %i kept its users (%s)", self.id, type(exc).__name__
            )
            return False
        return True

    async def _ensure_stream(self):
        async with self._sync_lock:
            if (
                self.synced
                and self._streaming_task
                and not self._streaming_task.done()
            ):
                return
            self.synced = False
            await self._stop_stream()
            await self._sync()
            self._streaming_task = asyncio.create_task(self._run_stream())
            self._mark_healthy()
            logger.info("Connected to node %i", self.id)

    async def _run_stream(self):
        try:
            await self._stream_user_updates()
        except Exception as exc:
            self._sync_failed("update stream", exc)

    def _sync_failed(self, operation, exc):
        self.synced = False
        # RPC details can contain credentials or user data.
        logger.warning(
            "Node %i %s failed (%s)", self.id, operation, type(exc).__name__
        )
        self._mark_unhealthy()

    def _mark_healthy(self):
        if self._stopped:
            return
        self.set_status(NodeStatus.healthy)
        self._unhealthy_reported = False

    def _mark_unhealthy(self):
        if self._unhealthy_reported or self._stopped:
            return
        try:
            self.set_status(NodeStatus.unhealthy)
            self._unhealthy_reported = True
        except SQLAlchemyError as exc:
            # Failed status writes must not terminate the recovery loop.
            logger.warning(
                "Node %i status update failed (%s)",
                self.id,
                type(exc).__name__,
            )

    async def stop(self, clear_users: bool = False) -> bool:
        """Stop all operations. Return False if the users stay on the node
        although `clear_users` is set."""
        return True

    def update_user(self, user, inbounds: list[str] | set[str] | None = None):
        # Capture the revision before scheduling, even if the queue is full.
        return self._updates_queue.put(
            (
                self._cleanup_revision,
                {"user": user, "inbounds": inbounds or ()},
            )
        )

    async def _next_update(self):
        while True:
            revision, update = await self._updates_queue.get()
            if revision == self._cleanup_revision:
                return update

    def _refuse_if_stopped(self):
        if self._stopped:
            raise RuntimeError("The panel no longer manages this node")

    async def _snapshot(self, *, cleanup=False):
        self._refuse_if_stopped()
        if not cleanup:
            # The list read below contains every change queued so far. Sent
            # after it, an old update would undo a newer one.
            self._cleanup_revision += 1
        revision = self._cleanup_revision
        # Each list_users call owns its session. Keep large cleanup batches
        # from serializing all affected nodes on the event loop.
        self._collecting = True
        try:
            users = (
                await asyncio.to_thread(self.list_users)
                if cleanup
                else self.list_users()
            )
            await self._repopulate_users(users)
            if revision != self._cleanup_revision:
                # A cleanup committed while reconnecting. Let the monitor retry.
                raise RuntimeError("Snapshot superseded by cleanup")
            self._sent_revision = revision
            self.synced = True
        finally:
            self._collecting = False

    async def sync_after_cleanup(self) -> bool:
        # A queued SyncUsers message has no per-user acknowledgement. Replace
        # membership once for the batch, then replay only newer updates.
        self._cleanup_revision += 1
        revision = self._cleanup_revision
        if not self.synced:
            return False
        while True:
            async with self._sync_lock:
                if not self.synced:
                    return False
                if self._sent_revision >= revision:
                    return True
                newest = self._cleanup_revision
                try:
                    # The node stays synced here, so newer calls can queue up.
                    await self._stop_stream()
                    await self._snapshot(cleanup=True)
                    self._streaming_task = asyncio.create_task(
                        self._run_stream()
                    )
                    return True
                except (Exception, asyncio.CancelledError) as exc:
                    if newest == self._cleanup_revision:
                        self._sync_failed("cleanup snapshot", exc)
                        raise
                    if isinstance(exc, asyncio.CancelledError):
                        raise
            # A newer call is waiting. It goes first and decides whether the
            # node is healthy. Then check here whether it sent this data too.

    async def _repopulate_users(self, users_data: list[dict]) -> None:
        updates = [
            UserData(
                user=User(id=u["id"], username=u["username"], key=u["key"]),
                inbounds=[Inbound(tag=t) for t in u["inbounds"]],
            )
            for u in users_data
        ]
        await self._stub.RepopulateUsers(UsersData(users_data=updates))

    async def fetch_users_stats(self):
        response = await self._stub.FetchUsersStats(Empty())
        return response.users_stats

    async def _fetch_backends(self) -> list:
        response = await self._stub.FetchBackends(Empty())
        return response.backends

    async def _sync(self):
        backends = await self._fetch_backends()
        self.store_backends(backends)
        await self._snapshot()

    async def get_logs(self, name: str, include_buffer: bool):
        pass

    async def restart_backend(
        self, name: str, config: str, config_format: int
    ):
        async with self._sync_lock:
            self._refuse_if_stopped()
            try:
                await self._stub.RestartBackend(
                    RestartBackendRequest(
                        backend_name=name,
                        config=BackendConfig(
                            configuration=config, config_format=config_format
                        ),
                    )
                )
                # An update still under way must not arrive after the new list.
                await self._stop_stream()
                await self._sync()
                self._streaming_task = asyncio.create_task(self._run_stream())
            except (Exception, asyncio.CancelledError) as exc:
                # Wake the READY monitor even when only the restart RPC failed.
                # The monitor drains the cancelled stream before resyncing.
                if self._streaming_task is not None:
                    self._streaming_task.cancel()
                self._sync_failed("backend restart", exc)
                raise
            else:
                self._mark_healthy()

    async def get_backend_config(self, name: str = "xray"):
        response = await self._stub.FetchBackendConfig(Backend(name=name))
        return response.configuration, response.config_format

    async def get_backend_stats(self, name: str):
        return await self._stub.GetBackendStats(Backend(name=name))
