"""The node log socket ends with the access of the admin who reads it."""

import asyncio
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from app import marznode
from app.routes import node as routes


class Socket:
    def __init__(self):
        self.query_params = {"token": "session"}
        self.headers = {}
        self.lines = []
        self.closed = None
        self.accepted = False
        self.gone = asyncio.Event()

    async def accept(self):
        self.accepted = True

    async def send_text(self, line):
        self.lines.append(line)

    async def receive(self):
        await self.gone.wait()
        return {"type": "websocket.disconnect"}

    async def close(self, code=1000, reason=None):
        assert self.closed is None
        self.closed = code


@pytest.fixture
def panel(monkeypatch):
    state = SimpleNamespace(
        admin=SimpleNamespace(is_sudo=True),
        sessions=0,
        open=0,
        lines=[],
        stopped=False,
        idle=True,
    )

    @contextmanager
    def session():
        state.sessions += 1
        state.open += 1
        yield state.sessions
        state.open -= 1

    async def get_logs(name, include_buffer):
        try:
            for line in state.lines:
                yield line
            if state.idle:
                await asyncio.Event().wait()
        finally:
            state.stopped = True

    def get_admin(db, token):
        return state.admin if token == "session" else None

    monkeypatch.setattr(routes, "GetDB", session)
    monkeypatch.setattr(routes, "get_admin", get_admin)
    monkeypatch.setattr(routes, "LOG_ACCESS_INTERVAL", 0.01)
    monkeypatch.setattr(
        marznode, "nodes", {7: SimpleNamespace(get_logs=get_logs)}
    )
    return state


def read(change=None, node_id=7):
    async def run():
        socket = Socket()
        task = asyncio.create_task(
            routes.node_logs(node_id, "xray", socket, True)
        )
        await asyncio.sleep(0.05)
        if change:
            assert not task.done()
            change(socket)
        await asyncio.wait_for(task, 2)
        return socket

    return asyncio.run(run())


@pytest.mark.parametrize("admin", [None, SimpleNamespace(is_sudo=False)])
def test_quiet_socket_closes_when_access_ends(panel, admin):
    def end_access(socket):
        assert socket.accepted and socket.closed is None
        # Nothing holds a database connection between two checks.
        assert panel.sessions > 1 and panel.open == 0
        panel.admin = admin

    panel.lines = ["first"]
    socket = read(end_access)
    assert socket.lines == ["first"] and socket.closed == 4403
    assert panel.stopped


def test_access_is_checked_before_accepting(panel):
    panel.admin = None
    socket = read()
    assert socket.closed == 4403 and not socket.accepted
    panel.admin = SimpleNamespace(is_sudo=True)
    socket = read(node_id=8)
    assert socket.closed == 4404 and not socket.accepted


def test_socket_ends_with_the_client_or_the_node(panel):
    socket = read(lambda socket: socket.gone.set())
    assert socket.closed is None and panel.stopped
    panel.idle, panel.lines = False, ["last"]
    socket = read()
    assert socket.closed == 1000 and socket.lines == ["last"]
