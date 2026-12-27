import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call, patch

import pytest
from grpc import ChannelConnectivity, RpcError
from grpclib.server import Server
from sqlalchemy.exc import SQLAlchemyError

from app import marznode
from app.marznode import operations
from app.marznode.base import MarzNodeBase
from app.marznode.grpcio import MarzNodeGRPCIO
from app.marznode.grpclib import MarzNodeGRPCLIB, NodeChannel
from app.marznode.marznode_grpc import MarzServiceStub
from app.models.node import NodeStatus
from tests.test_node_certificate import Service, until


def client(transport):
    node = object.__new__(transport)
    MarzNodeBase.__init__(node, 17, 1, queue_limit=1)
    node.set_status = Mock()
    node._fetch_backends = AsyncMock(return_value=[])
    node.store_backends = Mock()
    node.list_users = Mock(return_value=[])
    node._repopulate_users = AsyncMock()
    return node


@pytest.mark.parametrize("transport", [MarzNodeGRPCIO, MarzNodeGRPCLIB])
def test_retry_snapshot_without_reconnecting(transport, caplog):
    async def run():
        node = client(transport)
        node._repopulate_users.side_effect = [RpcError("private data"), None]
        node._stream_user_updates = AsyncMock(side_effect=asyncio.Event().wait)
        ready = asyncio.Event()
        sleep = asyncio.sleep

        async def tick(*args):
            await sleep(0)
            if node._repopulate_users.await_count == 2:
                ready.set()

        async def watch(state):
            ready.set()
            await asyncio.Event().wait()

        node._channel = SimpleNamespace(
            get_state=Mock(return_value=ChannelConnectivity.READY),
            wait_for_state_change=watch,
            __connect__=AsyncMock(),
            close=AsyncMock() if transport is MarzNodeGRPCIO else Mock(),
        )
        with patch("asyncio.sleep", tick):
            node._monitor_task = asyncio.create_task(node._monitor_channel())
            try:
                await asyncio.wait_for(ready.wait(), timeout=1)
                await sleep(0)
                assert node.synced
                node._stream_user_updates.assert_awaited_once()
                assert node.set_status.call_args_list == [
                    call(NodeStatus.unhealthy),
                    call(NodeStatus.healthy),
                ]
            finally:
                await node.stop()
            assert node._streaming_task is None
            assert node._monitor_task.cancelled()

    asyncio.run(run())
    assert "Node 17 snapshot failed" in caplog.text
    assert "private data" not in caplog.text


@pytest.mark.parametrize("transport", [MarzNodeGRPCIO, MarzNodeGRPCLIB])
def test_stream_failure_resyncs_once(transport, caplog):
    async def run():
        node = client(transport)
        node._stream_user_updates = AsyncMock(
            side_effect=OSError("private data")
        )
        await node._ensure_stream()
        await node._streaming_task
        assert not node.synced
        node.set_status.assert_called_with(NodeStatus.unhealthy)
        node._stream_user_updates.side_effect = asyncio.Event().wait
        await node._ensure_stream()
        replacement = node._streaming_task
        await asyncio.sleep(0)
        await node._ensure_stream()
        assert node.synced
        assert node._streaming_task is replacement
        assert node._repopulate_users.await_count == 2
        await node._stop_stream()
        assert replacement.cancelled()

    asyncio.run(run())
    assert "Node 17 update stream failed" in caplog.text
    assert "private data" not in caplog.text


@pytest.mark.parametrize("transport", [MarzNodeGRPCIO, MarzNodeGRPCLIB])
@pytest.mark.parametrize("failure", [None, "error", "timeout"])
def test_clear_users_when_a_node_is_given_up(transport, failure, monkeypatch):
    monkeypatch.setattr("app.marznode.base.CLEAR_TIMEOUT", 0.05)

    async def run():
        node = client(transport)
        close = AsyncMock() if transport is MarzNodeGRPCIO else Mock()
        node._channel = SimpleNamespace(close=close)
        sent = []

        async def repopulate(users):
            # The channel must be open, and nothing may refill the node.
            close.assert_not_called()
            assert node._monitor_task.done() and node._streaming_task is None
            if failure == "error":
                raise OSError
            if failure == "timeout":
                await asyncio.Event().wait()
            sent.append(users)

        node._repopulate_users = repopulate
        node._monitor_task = asyncio.create_task(asyncio.Event().wait())
        node._streaming_task = asyncio.create_task(asyncio.Event().wait())
        cleared = await asyncio.wait_for(node.stop(clear_users=True), 2)
        assert cleared is (failure is None)
        assert sent == ([] if failure else [[]])
        close.assert_called_once()

        node._repopulate_users = AsyncMock()
        assert await node.stop()
        node._repopulate_users.assert_not_awaited()

    asyncio.run(run())


@pytest.mark.parametrize("transport", [MarzNodeGRPCIO, MarzNodeGRPCLIB])
@pytest.mark.parametrize("restart", ["before", "during", "stuck"])
def test_restart_does_not_refill_a_node_that_is_given_up(
    transport, restart, monkeypatch
):
    monkeypatch.setattr("app.marznode.base.CLEAR_TIMEOUT", 0.2)

    async def run():
        node = client(transport)
        close = AsyncMock() if transport is MarzNodeGRPCIO else Mock()
        node._channel = SimpleNamespace(close=close)
        node._monitor_task = asyncio.create_task(asyncio.Event().wait())
        node.list_users.return_value = ["everyone"]
        sent = []
        sending, go_on = asyncio.Event(), asyncio.Event()

        async def pause(*args):
            sending.set()
            await go_on.wait()

        async def repopulate(users):
            if restart == "during" and not users:
                await pause()
            sent.append(users)

        node._repopulate_users = repopulate
        node._stub = SimpleNamespace(
            RestartBackend=AsyncMock(
                side_effect=None if restart == "during" else pause
            )
        )
        node._stream_user_updates = AsyncMock(side_effect=asyncio.Event().wait)
        actions = [
            lambda: node.stop(clear_users=True),
            lambda: node.restart_backend("xray", "{}", 1),
        ]
        if restart != "during":
            actions.reverse()
        first = asyncio.create_task(actions[0]())
        await sending.wait()
        second = asyncio.create_task(actions[1]())
        await asyncio.sleep(0.01)
        if restart != "stuck":
            go_on.set()
        stop = first if restart == "during" else second
        restarted = second if restart == "during" else first
        cleared = await asyncio.wait_for(stop, 1)
        assert cleared is (restart != "stuck")
        go_on.set()
        with pytest.raises(RuntimeError):
            await restarted
        assert sent == ([] if restart == "stuck" else [[]])
        assert node._streaming_task is None and not node.synced
        # The row says disabled by now, or belongs to the new address.
        node.set_status.assert_not_called()

    asyncio.run(run())


def test_database_outage_does_not_stop_recovery(caplog):
    node = client(MarzNodeGRPCIO)
    node.set_status.side_effect = SQLAlchemyError("private query")
    node._sync_failed("snapshot", SQLAlchemyError("private query"))
    assert "status update failed" in caplog.text
    assert "private query" not in caplog.text

    node.set_status.side_effect = None
    node._mark_unhealthy()
    node._mark_unhealthy()
    node._mark_healthy()
    node._mark_unhealthy()
    assert node.set_status.call_args_list == [
        call(NodeStatus.unhealthy),  # failed write
        call(NodeStatus.unhealthy),  # retry succeeds
        call(NodeStatus.healthy),
        call(NodeStatus.unhealthy),
    ]


@pytest.mark.parametrize("transport", [MarzNodeGRPCIO, MarzNodeGRPCLIB])
@pytest.mark.parametrize("failure", ["rpc", "snapshot", "cancel"])
def test_failed_restart_recovers_on_ready_transport(transport, failure):
    async def run():
        node = client(transport)
        watching, retry, recovered = (
            asyncio.Event(),
            asyncio.Event(),
            asyncio.Event(),
        )

        async def watch(state):
            watching.set()
            await asyncio.Event().wait()

        async def tick(delay):
            watching.set()
            await retry.wait()
            retry.clear()

        async def stream():
            if node._stream_user_updates.await_count == 2:
                recovered.set()
            await asyncio.Event().wait()

        node._channel = SimpleNamespace(
            get_state=Mock(return_value=ChannelConnectivity.READY),
            wait_for_state_change=watch,
            __connect__=AsyncMock(),
            close=AsyncMock() if transport is MarzNodeGRPCIO else Mock(),
        )
        node._stream_user_updates = AsyncMock(side_effect=stream)
        node._stub = SimpleNamespace(RestartBackend=AsyncMock())
        with patch("asyncio.sleep", tick):
            node._monitor_task = asyncio.create_task(node._monitor_channel())
            try:
                await asyncio.wait_for(watching.wait(), timeout=1)
                original = node._streaming_task
                error = (
                    RpcError if failure != "cancel" else asyncio.CancelledError
                )
                if failure == "snapshot":
                    node._repopulate_users.side_effect = [error(), None]
                else:
                    node._stub.RestartBackend.side_effect = error()
                with pytest.raises(error):
                    await node.restart_backend("xray", "{}", 1)
                assert not node.synced
                node.set_status.assert_called_with(NodeStatus.unhealthy)
                retry.set()
                await asyncio.wait_for(recovered.wait(), timeout=1)
                assert original.cancelled()
                assert node.synced
                node.set_status.assert_called_with(NodeStatus.healthy)
                node._stub.RestartBackend.assert_awaited_once()
                assert node._repopulate_users.await_count == (
                    3 if failure == "snapshot" else 2
                )
            finally:
                await node.stop()

    asyncio.run(run())


def test_node_config_route_propagates_cancellation(monkeypatch):
    from app.routes import node as route

    node = SimpleNamespace(
        restart_backend=AsyncMock(side_effect=asyncio.CancelledError())
    )
    monkeypatch.setattr(route.marznode, "nodes", {17: node})
    config = SimpleNamespace(config="{}", format=SimpleNamespace(value=1))
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(route.alter_node_xray_config(17, "xray", None, config))


def test_shutdown_closes_registered_nodes(monkeypatch):
    from app import marzneshin as panel

    nodes = [SimpleNamespace(stop=AsyncMock()) for _ in range(2)]
    monkeypatch.setattr(panel.marznode, "nodes", dict(enumerate(nodes)))
    monkeypatch.setattr(panel, "nodes_startup", AsyncMock())
    monkeypatch.setattr(panel, "scheduler", Mock(running=True))

    async def run():
        async with panel.lifespan(panel.app):
            assert len(panel.marznode.nodes) == 2

    asyncio.run(run())
    panel.scheduler.shutdown.assert_called_once()
    assert not panel.marznode.nodes
    for node in nodes:
        node.stop.assert_awaited_once()


def queued(node):
    items = []
    while not node._updates_queue.empty():
        revision, update = node._updates_queue.get_nowait()
        if revision == node._cleanup_revision:
            items.append(update["user"])
    return items


def test_updates_are_kept_only_while_a_node_can_use_them(monkeypatch):
    """A change made at any time is in the list or sent after it."""
    model = SimpleNamespace(model_validate=lambda user: user.name)
    monkeypatch.setattr(operations, "User", model)
    inbound = SimpleNamespace(node_id=17, tag="in")

    async def update(name):
        operations.update_user(
            SimpleNamespace(name=name, inbounds=[inbound], is_active=True)
        )
        await asyncio.sleep(0)

    async def run():
        node = client(MarzNodeGRPCIO)
        node._updates_queue = asyncio.Queue()
        monkeypatch.setattr(marznode, "nodes", {17: node})
        await update("before the connection")
        assert node._updates_queue.empty()
        # Left over from an earlier connection.
        await node.update_user("left over")

        async def during(users):
            # The list is read already.
            await update("during the snapshot")

        node._repopulate_users.side_effect = during
        await node._snapshot()
        await update("after the snapshot")
        assert queued(node) == ["during the snapshot", "after the snapshot"]

        node._repopulate_users.side_effect = OSError
        node.synced = False
        with pytest.raises(OSError):
            await node._snapshot()
        await update("after a failure")
        assert queued(node) == []

    asyncio.run(run())


def test_restart_stops_the_stream_before_the_new_list():
    async def run():
        node = client(MarzNodeGRPCIO)
        node._stub = SimpleNamespace(RestartBackend=AsyncMock())
        node._stream_user_updates = AsyncMock(side_effect=asyncio.Event().wait)
        await node._ensure_stream()
        first = node._streaming_task

        async def repopulate(users):
            assert first.done() and node._streaming_task is None

        node._repopulate_users.side_effect = repopulate
        await node.restart_backend("xray", "{}", 1)
        assert node.synced and not node._streaming_task.done()
        assert node._streaming_task is not first
        await node._stop_stream()

    asyncio.run(run())


def test_a_replaced_connection_gets_the_full_list_again():
    sleep = asyncio.sleep

    async def run():
        service = Service()
        server = Server([service])
        await server.start("127.0.0.1", 0)
        port = server._server.sockets[0].getsockname()[1]
        node = client(MarzNodeGRPCLIB)
        del node._repopulate_users
        node._channel = NodeChannel("127.0.0.1", port)
        node._stub = MarzServiceStub(node._channel)
        with patch("asyncio.sleep", lambda delay: sleep(min(delay, 0.01))):
            node._monitor_task = asyncio.create_task(node._monitor_channel())
            try:
                await until(lambda: node.synced)
                stream = node._streaming_task
                # No call is open, so nothing fails when the connection ends.
                node._channel._protocol.connection._transport.abort()
                await until(lambda: len(service.calls) == 2)
                assert service.calls == ["users", "users"]
                await until(lambda: node.synced)
                assert stream.cancelled()
                # One list per connection, however often the monitor looks.
                for _ in range(10):
                    await asyncio.sleep(0.01)
                assert len(service.calls) == 2
            finally:
                await node.stop()
                server.close()
        node.set_status.assert_called_with(NodeStatus.healthy)

    asyncio.run(asyncio.wait_for(run(), 20))
