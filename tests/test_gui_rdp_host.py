"""Exercise the RDP worker protocol without opening a socket or a native desktop."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from remote_ops_workspace.launcher import WindowsRdpSettings


class Link:
    def __init__(self):
        self.messages = []
        self.closed = False
        self.received = []
        self.fail = False

    def send_bytes(self, data):
        self.messages.append(json.loads(data))

    def poll(self, timeout=0.0):
        assert timeout == 0.0
        if self.fail:
            raise BrokenPipeError
        return bool(self.received)

    def recv_bytes(self, limit):
        body = json.dumps(self.received.pop(0)).encode()
        assert len(body) < limit
        return body

    def close(self):
        assert not self.closed
        self.closed = True


@pytest.fixture
def host():
    pytest.importorskip("PyQt6")
    from remote_ops_workspace import gui_rdp_host

    return gui_rdp_host


@pytest.fixture
def controller(host, monkeypatch):
    link, child = Link(), Link()
    pending = []
    calls = []
    process = SimpleNamespace(
        start=lambda: calls.append("start"), close=lambda: calls.append("release"),
        terminate=lambda: calls.append("terminate"), is_alive=lambda: False,
    )

    def create(*, target, args, daemon):
        assert daemon and target is host._serve
        assert args[0] is child and args[1:4] == (99, 800, 600)
        assert args[4] is None or args[4].host == "example.invalid"
        return process

    def context(mode):
        assert mode == "spawn"
        return SimpleNamespace(Pipe=lambda: (link, child), Process=create)

    monkeypatch.setattr(host.multiprocessing, "get_context", context)
    monkeypatch.setattr(host, "QTimer", SimpleNamespace(singleShot=lambda ms, fn: pending.append((ms, fn))))
    return SimpleNamespace(link=link, child=child, callbacks=pending, process=process, calls=calls)


def test_session_polls_without_waiting_and_releases_after_grace_period(host, controller, monkeypatch):
    c = controller
    session = host.RdpHost(99, 800, 600, WindowsRdpSettings("example.invalid", 3391))
    assert c.child.closed and c.calls == ["start"]
    assert session.state() == 2
    c.link.received.extend([[2, 0, ""], [1, 0, ""], [0, 7, ""]])
    assert session.state() == 2
    assert session.state() == 1
    assert session.state() == 0 and session.disconnect_reason() == 7
    monkeypatch.setattr(host, "monotonic", lambda: float("inf"))
    assert session.state() == 0
    session.close()
    session.close()
    assert c.link.closed and len(c.callbacks) == 1 and c.calls == ["start"]
    delay, reap = c.callbacks.pop()
    assert delay > 0
    reap()
    assert c.calls == ["start", "release"] and not c.callbacks


def test_hung_prompt_is_reaped_without_waiting_on_parent_thread(host, controller):
    c = controller
    c.process.is_alive = lambda: True
    session = host.RdpHost(99, 800, 600, None)
    session.close()
    c.callbacks.pop()[1]()
    assert c.calls == ["start", "terminate"]
    c.process.is_alive = lambda: False
    c.callbacks.pop()[1]()
    assert c.calls[-1] == "release"


def test_failed_spawn_closes_both_pipe_ends(host, controller):
    def fail():
        raise RuntimeError("spawn not available")

    controller.process.start = fail
    with pytest.raises(OSError, match="could not start"):
        host.RdpHost(99, 800, 600, None)
    assert controller.link.closed and controller.child.closed and controller.calls == ["release"]


def test_worker_start_timeout_failure_and_unexpected_exit(host, controller, monkeypatch):
    session = host.RdpHost(99, 800, 600, None)
    monkeypatch.setattr(host, "monotonic", lambda: float("inf"))
    with pytest.raises(TimeoutError, match="did not start"):
        session.state()
    controller.link.received.append([0, 0, "missing control"])
    with pytest.raises(host.ControlUnavailable, match="missing control"):
        session.state()
    controller.link.fail = True
    with pytest.raises(OSError, match="closed unexpectedly"):
        session.state()
    session.close()


@pytest.fixture
def child_environment(host, monkeypatch):
    link = Link()
    actions = []
    events = []
    ticks = []
    client = SimpleNamespace(
        connect=lambda *args: actions.append(args),
        close=lambda: actions.append("closed"),
        fit_parent=lambda: actions.append("resize"),
        disconnect_reason=lambda: 9,
        state=lambda: events.pop(0),
    )
    app = SimpleNamespace(quit=lambda: actions.append("quit"))

    def run():
        while events:
            ticks[0]()
        link.received.append("stop")
        ticks[0]()

    app.exec = run
    timer = SimpleNamespace(timeout=SimpleNamespace(connect=ticks.append), start=lambda ms: actions.append(ms))
    monkeypatch.setattr(host, "QApplication", lambda args: app)
    monkeypatch.setattr(host, "QTimer", lambda: timer)
    monkeypatch.setattr(host, "WindowsRdpClient", lambda *args: client)
    return SimpleNamespace(link=link, client=client, actions=actions, events=events, app=app, ticks=ticks)


def test_worker_only_sends_transitions_and_releases_the_control(host, child_environment):
    env = child_environment
    target = WindowsRdpSettings("example.invalid", 3399)
    env.events.extend([2, 2, 1, 1, 0])
    host._serve(env.link, 42, 900, 600, target)
    assert env.actions[0] == (target, 900, 600)
    assert env.link.messages == [[2, 0, ""], [1, 0, ""], [0, 9, ""]]
    assert env.link.closed and env.actions[-2:] == ["quit", "closed"]


def test_disconnected_probe_never_connects(host, child_environment):
    env = child_environment
    env.events.append(0)
    host._serve(env.link, 42, 900, 600, None)
    assert env.link.messages == [[0, 0, ""]]
    assert env.link.closed and not any(isinstance(a, tuple) for a in env.actions)


def test_worker_cancelled_before_creation(host, child_environment):
    env = child_environment
    env.link.received.append("stop")
    host._serve(env.link, 42, 900, 600, None)
    assert env.link.closed and not env.actions


@pytest.mark.parametrize("startup", [True, False])
def test_control_failure_is_reported_and_resources_closed(host, child_environment, monkeypatch, startup):
    env = child_environment

    def fail(*args):
        raise OSError("Windows unavailable")

    if startup:
        monkeypatch.setattr(host, "WindowsRdpClient", fail)
    else:
        env.client.fit_parent = fail
        env.app.exec = lambda: env.ticks[0]()
    host._serve(env.link, 42, 900, 600, None)
    assert env.link.closed and env.link.messages == [[0, 0, "Windows unavailable"]]
    if not startup:
        assert env.actions[-2:] == ["quit", "closed"]


def test_pipe_closed_during_a_tick_is_safe(host, child_environment):
    env = child_environment

    def broken(_data):
        raise BrokenPipeError

    def run():
        env.link.fail = True
        env.link.send_bytes = broken
        env.ticks[0]()

    env.app.exec = run
    host._serve(env.link, 42, 900, 600, None)
    assert env.actions[-2:] == ["quit", "closed"] and env.link.closed
