import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from app import marznode
from app.marznode import operations
from app.marznode.base import MarzNodeBase
from app.models.node import NodeStatus


def client():
    node = MarzNodeBase(17, 1, queue_limit=1)
    node.set_status = Mock()
    node._fetch_backends = AsyncMock(return_value=[])
    node.store_backends = Mock()
    node.list_users = Mock(return_value=[])
    node._repopulate_users = AsyncMock()
    node._stream_user_updates = AsyncMock(side_effect=asyncio.Event().wait)
    return node


def test_one_snapshot_per_live_node_and_pending_offline_nodes(monkeypatch):
    async def run():
        live, offline = client(), client()
        monkeypatch.setattr(marznode, "nodes", {17: live, 18: offline})
        await live._ensure_stream()
        old_stream = live._streaming_task
        live._repopulate_users.reset_mock()
        live.list_users.return_value = [{"id": 99}]
        assert await operations.resync_nodes({17, 18, 19}) == 2
        live._repopulate_users.assert_awaited_once_with([{"id": 99}])
        assert old_stream.cancelled()
        assert live.synced
        offline._repopulate_users.assert_not_awaited()
        await offline._ensure_stream()
        offline._repopulate_users.assert_awaited_once_with([])
        await live._stop_stream()
        await offline._stop_stream()

    asyncio.run(run())


@pytest.mark.parametrize("timeout", [True, False])
def test_failed_cleanup_retries_on_monitor_tick(monkeypatch, timeout, caplog):
    async def run():
        node = client()
        monkeypatch.setattr(marznode, "nodes", {17: node})
        await node._ensure_stream()
        if timeout:
            monkeypatch.setattr(operations, "CLEANUP_SYNC_TIMEOUT", 0.02)

            async def hang(users):
                await asyncio.Event().wait()

            node._repopulate_users.side_effect = hang
        else:
            node._repopulate_users.side_effect = OSError("private payload")
        assert await operations.resync_nodes({17}) == 1
        assert not node.synced
        node._repopulate_users.side_effect = None
        await node._ensure_stream()
        assert node.synced
        assert node._repopulate_users.await_count == 3
        await node._stop_stream()

    asyncio.run(run())
    assert "private payload" not in caplog.text


def test_stale_updates_cannot_undo_cleanup(monkeypatch):
    async def run():
        node = client()
        monkeypatch.setattr(marznode, "nodes", {17: node})
        await node._ensure_stream()
        await node.update_user("old")
        delayed = node.update_user("old")
        assert await operations.resync_nodes({17}) == 0
        consumer = asyncio.create_task(node._next_update())
        await delayed
        await node.update_user("new")
        assert (await asyncio.wait_for(consumer, 1))["user"] == "new"
        await node._stop_stream()

    asyncio.run(run())


def test_cleanup_during_reconnect_invalidates_snapshot(monkeypatch):
    async def run():
        node = client()
        monkeypatch.setattr(marznode, "nodes", {17: node})

        async def cleanup(users):
            assert await operations.resync_nodes({17}) == 1

        node._repopulate_users.side_effect = cleanup
        with pytest.raises(RuntimeError, match="superseded"):
            await node._ensure_stream()
        assert not node.synced
        node._repopulate_users.side_effect = None
        await node._ensure_stream()
        assert node.synced
        await node._stop_stream()

    asyncio.run(run())


@pytest.mark.parametrize("calls", [2, 5])
@pytest.mark.parametrize("arrival", ["together", "while sending"])
def test_newest_of_overlapping_resyncs_wins(monkeypatch, calls, arrival):
    async def run():
        node = client()
        monkeypatch.setattr(marznode, "nodes", {17: node})
        await node._ensure_stream()
        node.set_status.reset_mock()
        node._repopulate_users.reset_mock()
        sending, finish = asyncio.Event(), asyncio.Event()

        async def send(users):
            sending.set()
            await finish.wait()

        node._repopulate_users.side_effect = send
        tasks = []
        for number in range(1, calls + 1):
            node.list_users.return_value = [{"id": number}]
            tasks.append(asyncio.create_task(operations.resync_nodes({17})))
            if arrival == "while sending":
                await sending.wait()
                await asyncio.sleep(0)
        finish.set()
        assert await asyncio.wait_for(asyncio.gather(*tasks), 1) == [0] * calls

        assert node.synced and not node._streaming_task.done()
        # The last list sent is the newest, and no list is sent twice.
        sent = [c.args[0] for c in node._repopulate_users.await_args_list]
        newest = [{"id": calls}]
        assert sent == (
            [newest] if arrival == "together" else [[{"id": 1}], newest]
        )
        node.set_status.assert_not_called()
        await node._stop_stream()

    asyncio.run(run())


@pytest.mark.parametrize("failures", ["older only", "all"])
@pytest.mark.parametrize("error", ["rpc", "timeout"])
def test_failure_during_overlapping_resyncs(monkeypatch, failures, error):
    async def run():
        node = client()
        monkeypatch.setattr(marznode, "nodes", {17: node})
        await node._ensure_stream()
        node.set_status.reset_mock()
        node._repopulate_users.reset_mock()
        if error == "timeout":
            monkeypatch.setattr(operations, "CLEANUP_SYNC_TIMEOUT", 0.1)
        sending, fail = asyncio.Event(), asyncio.Event()

        attempts = 0

        async def send(users):
            nonlocal attempts
            attempts += 1
            if attempts == 1 or failures == "all":
                sending.set()
                await (asyncio.Event() if error == "timeout" else fail).wait()
                raise OSError("node is gone")

        node._repopulate_users.side_effect = send
        older = asyncio.create_task(operations.resync_nodes({17}))
        await sending.wait()
        await asyncio.sleep(0.05 if error == "timeout" else 0)
        newer = asyncio.create_task(operations.resync_nodes({17}))
        await asyncio.sleep(0)
        fail.set()
        results = await asyncio.wait_for(asyncio.gather(older, newer), 1)
        assert attempts == 2
        if failures == "all":
            assert results == [1, 1]
            assert not node.synced
            node.set_status.assert_called_once_with(NodeStatus.unhealthy)
        else:
            # A timed-out request still reports the node as pending.
            assert results == [1 if error == "timeout" else 0, 0]
            assert node.synced and not node._streaming_task.done()
            node.set_status.assert_not_called()
        await node._stop_stream()

    asyncio.run(run())
