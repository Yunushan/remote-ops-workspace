from __future__ import annotations

import os
import sys
import threading
import time

import pytest

qt_core = pytest.importorskip("PyQt6.QtCore")
qt_terminal_process = pytest.importorskip("remote_ops_workspace.qt_terminal_process")
process_launch = pytest.importorskip("remote_ops_workspace.process_launch")
QtHiddenProcess = qt_terminal_process.QtHiddenProcess
hidden_process_creation_flags = qt_terminal_process.hidden_process_creation_flags


@pytest.fixture(scope="module")
def qt_app():
    existing = qt_core.QCoreApplication.instance()
    if existing is not None:
        return existing
    return qt_core.QCoreApplication(["remote-ops-workspace-hidden-process-tests"])


@pytest.mark.parametrize("channel", ["Output", "Error"])
@pytest.mark.parametrize("mode", ["hidden", "visible", "shutdown"])
@pytest.mark.parametrize("at_capacity", [False, True])
def test_pipe_reader_wakes_only_when_capacity_returns(qt_app, monkeypatch, channel, mode, at_capacity):
    monkeypatch.setattr(qt_terminal_process, "_HIDDEN_OUTPUT_HIGH_WATER_BYTES", 16)
    process = QtHiddenProcess()
    process.set_read_ahead_limit(4 if mode != "visible" else 16)
    if mode == "shutdown":
        process._resume_output_reader_after_shutdown()
    buffer = process._stdout if channel == "Output" else process._stderr
    read = getattr(process, f"readStandard{channel}")
    limit = 4 if mode == "hidden" else 16
    data = bytes(range(limit if at_capacity else limit - 1))
    buffer.extend(data)
    wakes = []
    with monkeypatch.context() as m:
        m.setattr(process._output_pause_condition, "notify_all", lambda: wakes.append(len(buffer)))
        assert read(0) == b""
        assert wakes == []
        assert read(1) == data[:1]
        assert wakes == ([limit - 1] if at_capacity else [])
        assert read(99) == data[1:]
        assert read(1) == b""
        assert wakes == ([limit - 1] if at_capacity else [])
    process.close()


def test_hidden_pipe_resumes_after_consuming_bytes_at_the_limit(qt_app, monkeypatch):
    process = QtHiddenProcess()
    process._generation = 1
    process.set_read_ahead_limit(8)
    process._stdout.extend(b"prefix")
    sleeping = threading.Event()
    sleeping_again = threading.Event()
    wait = process._output_pause_condition.wait
    waits = 0

    def wait_for_signal(timeout=None):
        nonlocal waits
        assert timeout is None
        waits += 1
        if waits == 1:
            sleeping.set()
        else:
            sleeping_again.set()
        return wait()

    monkeypatch.setattr(process._output_pause_condition, "wait", wait_for_signal)
    stream = _FakeStream(reads=(b"ab", b"t", b""))
    reader = process._start_reader(stream, process._stdout, "stdout", 1)
    assert reader is not None
    try:
        assert sleeping.wait(2)
        assert process.readStandardOutput(1) == b"p"
        assert sleeping_again.wait(2)
        assert process.readStandardOutput(1) == b"r"
        reader.join(timeout=2)
        assert not reader.is_alive()
        assert process.readAllStandardOutput() == b"efixabt"
    finally:
        process.close()
        reader.join(timeout=2)


def _process_events_until(app, predicate, *, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return
        time.sleep(0.01)
    app.processEvents()
    assert predicate(), "condition was not reached while processing Qt events"


class _FakeStream:
    def __init__(
        self,
        *,
        reads: tuple[bytes | BaseException, ...] = (),
        write_error: BaseException | None = None,
        flush_error: BaseException | None = None,
        close_error: BaseException | None = None,
    ) -> None:
        self.reads = list(reads)
        self.write_error = write_error
        self.flush_error = flush_error
        self.close_error = close_error
        self.writes: list[bytes] = []
        self.closed = threading.Event()

    def read(self, _size: int) -> bytes:
        item = self.reads.pop(0) if self.reads else b""
        if isinstance(item, BaseException):
            raise item
        return item

    def write(self, payload: bytes) -> int:
        if self.write_error is not None:
            raise self.write_error
        self.writes.append(bytes(payload))
        return len(payload)

    def flush(self) -> None:
        if self.flush_error is not None:
            raise self.flush_error

    def close(self) -> None:
        self.closed.set()
        if self.close_error is not None:
            raise self.close_error


class _FakeProcess:
    def __init__(
        self,
        *,
        stdin: _FakeStream | None = None,
        stdout: _FakeStream | None = None,
        stderr: _FakeStream | None = None,
        poll_result: int | None = None,
        poll_error: BaseException | None = None,
        wait_result: int = 0,
        wait_error: BaseException | None = None,
        terminate_error: BaseException | None = None,
        kill_error: BaseException | None = None,
    ) -> None:
        self.stdin = stdin
        self.stdout = stdout
        self.stderr = stderr
        self.pid = 31337
        self.poll_result = poll_result
        self.poll_error = poll_error
        self.wait_result = wait_result
        self.wait_error = wait_error
        self.terminate_error = terminate_error
        self.kill_error = kill_error
        self.terminate_calls = 0
        self.kill_calls = 0
        self.wait_called = threading.Event()
        self.wait_timeout = None

    def poll(self) -> int | None:
        if self.poll_error is not None:
            raise self.poll_error
        return self.poll_result

    def wait(self, timeout: float | None = None) -> int:
        self.wait_timeout = timeout
        self.wait_called.set()
        if self.wait_error is not None:
            raise self.wait_error
        return self.wait_result

    def terminate(self) -> None:
        self.terminate_calls += 1
        if self.terminate_error is not None:
            raise self.terminate_error

    def kill(self) -> None:
        self.kill_calls += 1
        if self.kill_error is not None:
            raise self.kill_error


class _ReaderDouble:
    def __init__(
        self,
        alive_results: tuple[bool, ...],
        *,
        stream: _FakeStream | None = None,
        expose_stream: bool = True,
    ) -> None:
        self._alive_results = list(alive_results)
        self.join_calls = 0
        if expose_stream:
            self._remote_ops_stream = stream

    def join(self, *, timeout: float) -> None:
        assert timeout == qt_terminal_process._HIDDEN_READER_JOIN_TIMEOUT_SECONDS
        self.join_calls += 1

    def is_alive(self) -> bool:
        if len(self._alive_results) > 1:
            return self._alive_results.pop(0)
        return self._alive_results[0]


def test_hidden_process_creation_flags_are_windows_only() -> None:
    assert hidden_process_creation_flags("win32") & 0x08000000
    assert hidden_process_creation_flags("windows") & 0x08000000
    assert hidden_process_creation_flags("posix") == 0
    assert hidden_process_creation_flags("win32") == process_launch.hidden_process_options(
        "win32"
    )["creationflags"]


def test_hidden_process_round_trips_input_without_blocking_qt(qt_app) -> None:
    process = QtHiddenProcess()
    output = bytearray()
    finished: list[tuple[int, object]] = []
    errors: list[object] = []
    owner_thread = threading.get_ident()
    callback_threads: list[int] = []

    def collect_output() -> None:
        callback_threads.append(threading.get_ident())
        output.extend(process.readAllStandardOutput())

    def collect_finished(exit_code: int, status: object) -> None:
        callback_threads.append(threading.get_ident())
        finished.append((exit_code, status))

    process.readyReadStandardOutput.connect(collect_output)
    process.finished.connect(collect_finished)
    process.errorOccurred.connect(errors.append)
    process.setProcessChannelMode(qt_core.QProcess.ProcessChannelMode.MergedChannels)
    process.setProgram(sys.executable)
    process.setArguments(
        [
            "-u",
            "-c",
            (
                "import sys; print('READY', flush=True); "
                "line=sys.stdin.buffer.readline(); "
                "print('GOT:'+line.decode().strip(), flush=True)"
            ),
        ]
    )

    try:
        process.start()
        _process_events_until(qt_app, lambda: b"READY" in output)
        assert process.write(b"background-input\n") == len(b"background-input\n")
        process.closeWriteChannel()
        _process_events_until(qt_app, lambda: bool(finished))

        assert b"GOT:background-input" in output
        assert errors == []
        assert finished == [(0, qt_core.QProcess.ExitStatus.NormalExit)]
        assert callback_threads
        assert set(callback_threads) == {owner_thread}
        assert process.state() == qt_core.QProcess.ProcessState.NotRunning
        assert process.property("backgroundConsoleSuppressed") is (os.name == "nt")
        assert process.property("terminalConsoleSuppressed") is (os.name == "nt")
        assert process.property("terminalChildWindowPolicy") == (
            "create-no-window" if os.name == "nt" else "pipe"
        )
    finally:
        process.close()


def test_hidden_process_start_is_async_and_queues_input(qt_app, monkeypatch) -> None:
    """A slow helper launch must not block the Qt event loop or lose input."""

    original_popen = qt_terminal_process.subprocess.Popen
    entered = threading.Event()
    release = threading.Event()

    def delayed_popen(*args, **kwargs):
        entered.set()
        assert release.wait(2.0)
        return original_popen(*args, **kwargs)

    monkeypatch.setattr(qt_terminal_process.subprocess, "Popen", delayed_popen)
    process = QtHiddenProcess()
    output = bytearray()
    finished: list[tuple[int, object]] = []
    process.readyReadStandardOutput.connect(
        lambda: output.extend(process.readAllStandardOutput())
    )
    process.finished.connect(
        lambda exit_code, exit_status: finished.append((exit_code, exit_status))
    )
    process.setProcessChannelMode(qt_core.QProcess.ProcessChannelMode.MergedChannels)
    process.setProgram(sys.executable)
    process.setArguments(
        [
            "-u",
            "-c",
            (
                "import sys; print('READY', flush=True); "
                "line=sys.stdin.buffer.readline(); "
                "print('GOT:'+line.decode().strip(), flush=True)"
            ),
        ]
    )

    try:
        started_at = time.monotonic()
        process.start()
        assert time.monotonic() - started_at < 0.25
        assert process.state() == qt_core.QProcess.ProcessState.Starting
        assert process.property("terminalTransportStartupAsync") is True
        assert entered.wait(1.0)
        payload = b"queued-before-start\n"
        assert process.write(payload) == len(payload)
        process.closeWriteChannel()
        release.set()
        _process_events_until(qt_app, lambda: bool(finished), timeout=5.0)

        assert b"GOT:queued-before-start" in output
        assert finished == [(0, qt_core.QProcess.ExitStatus.NormalExit)]
    finally:
        release.set()
        process.close()


def test_hidden_process_write_returns_while_child_stops_reading(qt_app) -> None:
    """A blocked child pipe must not block the GUI thread's input handler."""

    process = QtHiddenProcess()
    process.setProgram(sys.executable)
    process.setArguments(["-u", "-c", "import time; time.sleep(2)"])

    try:
        process.start()
        payload = b"x" * (256 * 1024)
        started = time.monotonic()
        accepted = process.write(payload)
        elapsed = time.monotonic() - started

        assert accepted == len(payload)
        assert elapsed < 0.25
        assert process.property("terminalTransportInputQueuedBytes") == len(payload)
    finally:
        process.close()


@pytest.mark.parametrize("close_before_spawn_returns", [False, True])
def test_hidden_start_cancel_reaps_child_and_closes_all_pipes(
    qt_app, monkeypatch, close_before_spawn_returns,
) -> None:
    """A child discarded before Qt takes ownership has no readers or waiter."""
    real_popen = qt_terminal_process.subprocess.Popen
    spawned = threading.Event()
    release = threading.Event()
    children = []

    def delayed_spawn(*args, **kwargs):
        child = real_popen(*args, **kwargs)
        children.append(child)
        spawned.set()
        release.wait(10)
        return child

    monkeypatch.setattr(qt_terminal_process.subprocess, "Popen", delayed_spawn)
    process = QtHiddenProcess()
    process.setProgram(sys.executable)
    process.setArguments(["-c", "import time; time.sleep(30)"])
    try:
        process.start()
        worker = process._start_thread
        assert spawned.wait(5)
        child, = children
        pipes = (child.stdin, child.stdout, child.stderr)
        assert all(pipe is not None and not pipe.closed for pipe in pipes)
        if close_before_spawn_returns:
            process.close()
        release.set()
        worker.join(5)
        assert not worker.is_alive()
        if not close_before_spawn_returns:
            assert process._pending_start[1] is child
            process.kill()
        # Polling the child here would reap it and mask the bug.
        _process_events_until(
            qt_app,
            lambda: child.returncode is not None and all(pipe.closed for pipe in pipes),
        )
        assert process.state() == qt_core.QProcess.ProcessState.NotRunning
    finally:
        release.set()
        process.close()
        for child in children:
            with child:
                if child.poll() is None:
                    child.kill()


def test_hidden_process_kill_releases_paused_reader_and_finishes(qt_app) -> None:
    """Stopping a flood must not wait forever behind the output high-water mark."""

    process = QtHiddenProcess()
    finished: list[tuple[int, object]] = []
    process.finished.connect(
        lambda exit_code, exit_status: finished.append((exit_code, exit_status))
    )
    process.setProcessChannelMode(qt_core.QProcess.ProcessChannelMode.MergedChannels)
    process.setProgram(sys.executable)
    process.setArguments(
        [
            "-u",
            "-c",
            (
                "import sys, time; "
                "sys.stdout.buffer.write(b'x' * (5 * 1024 * 1024)); "
                "sys.stdout.flush(); time.sleep(5)"
            ),
        ]
    )

    try:
        process.start()
        _process_events_until(
            qt_app,
            lambda: process.state() == qt_core.QProcess.ProcessState.Running,
        )
        process.setOutputPaused(True)
        # The pause is checked between bounded reads, so one read-sized chunk
        # is enough to reproduce a reader waiting behind backpressure.
        high_water = qt_terminal_process._OUTPUT_READ_CHUNK_BYTES
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            with process._buffer_lock:
                buffered = len(process._stdout)
            if buffered >= high_water:
                break
            qt_app.processEvents()
            time.sleep(0.01)
        assert buffered >= high_water

        process.kill()
        _process_events_until(qt_app, lambda: bool(finished), timeout=3.0)

        assert len(finished) == 1
        assert finished[0][0] != 0
        assert finished[0][1] == qt_core.QProcess.ExitStatus.CrashExit
        assert process.state() == qt_core.QProcess.ProcessState.NotRunning
    finally:
        process.close()


def test_hidden_process_finish_does_not_wait_for_inherited_pipe_handle(
    qt_app,
    tmp_path,
) -> None:
    """A helper child must not freeze tab teardown while a grandchild owns a pipe."""

    pipe_open = tmp_path / "inherited-pipe-open"
    release = tmp_path / "release-inherited-pipe"
    pipe_closed = tmp_path / "inherited-pipe-closed"
    grandchild = (
        "import pathlib, time\n"
        f"release = pathlib.Path({str(release)!r})\n"
        "deadline = time.monotonic() + 30\n"
        f"pathlib.Path({str(pipe_open)!r}).touch()\n"
        "while not release.exists() and time.monotonic() < deadline:\n"
        "    time.sleep(0.02)\n"
        f"pathlib.Path({str(pipe_closed)!r}).touch()\n"
    )
    process = QtHiddenProcess()
    finished: list[tuple[int, object]] = []
    process.finished.connect(
        lambda exit_code, exit_status: finished.append((exit_code, exit_status))
    )
    process.setProcessChannelMode(qt_core.QProcess.ProcessChannelMode.MergedChannels)
    process.setProgram(sys.executable)
    process.setArguments(
        [
            "-u",
            "-c",
            (
                "import os, subprocess, sys; "
                f"subprocess.Popen([sys.executable, '-c', {grandchild!r}], "
                "stdin=sys.stdin, stdout=sys.stdout, stderr=sys.stderr); "
                "os._exit(0)"
            ),
        ]
    )

    try:
        process.start()
        _process_events_until(qt_app, pipe_open.is_file, timeout=10.0)
        # Completion must arrive while the grandchild still owns the pipe.
        _process_events_until(qt_app, lambda: bool(finished))
        assert not pipe_closed.exists()
        assert finished == [(0, qt_core.QProcess.ExitStatus.NormalExit)]
    finally:
        release.touch()
        process.close()
    _process_events_until(qt_app, pipe_closed.is_file)


def test_hidden_process_old_generation_cannot_finish_a_restarted_run(
    qt_app,
    monkeypatch,
) -> None:
    """A stale waiter must not wake ``waitForFinished`` for a replacement run."""

    class _ExitedProcess:
        stdin = None

        def wait(self) -> int:
            return 0

    process = QtHiddenProcess()
    old_generation = 7
    old_event = threading.Event()
    replacement_event = threading.Event()
    process._generation = old_generation
    process._state = qt_core.QProcess.ProcessState.Running
    process._finished_event = old_event

    def queue_notification(kind: str, generation: int, *arguments) -> None:
        if kind != "finished":
            return
        # Model a finished callback that immediately starts a replacement
        # process and installs its own completion event.
        process._generation = generation + 1
        process._finished_event = replacement_event

    monkeypatch.setattr(process, "_queue_notification", queue_notification)

    process._wait_for_process(_ExitedProcess(), old_generation, [], old_event)

    assert old_event.is_set()
    assert replacement_event.is_set() is False
    process.close()


def test_hidden_process_missing_program_reports_failed_start(qt_app) -> None:
    process = QtHiddenProcess()
    errors: list[object] = []
    process.errorOccurred.connect(errors.append)
    process.setProgram("remote-ops-workspace-missing-background-command")

    try:
        process.start()
        _process_events_until(qt_app, lambda: bool(errors))

        assert errors == [qt_core.QProcess.ProcessError.FailedToStart]
        assert process.state() == qt_core.QProcess.ProcessState.NotRunning
        assert process.errorString()
    finally:
        process.close()


@pytest.mark.parametrize("observation_delay", (0.0, 0.15))
def test_hidden_process_threads_tolerate_deleted_qt_owner(qt_app, observation_delay) -> None:
    from PyQt6 import sip

    process = QtHiddenProcess()
    process.setProgram(sys.executable)
    process.setArguments(
        ["-u", "-c", "import sys; sys.stdin.buffer.read(); print('late output', flush=True)"]
    )
    thread_errors: list[threading.ExceptHookArgs] = []
    original_hook = threading.excepthook
    threading.excepthook = thread_errors.append
    child = None

    try:
        process.start()
        # The child stays alive until input closes. A delayed Qt event pump
        # must not miss a transient 50ms Running state before owner deletion.
        time.sleep(observation_delay)
        _process_events_until(
            qt_app,
            lambda: process.state() == qt_core.QProcess.ProcessState.Running,
        )
        child = process._process
        assert child is not None
        finished = process._finished_event
        sip.delete(process)
        process.closeWriteChannel()
        assert finished.wait(5.0), "child and pipe readers did not finish after owner deletion"
        assert child.poll() == 0
        assert b"late output" in process._stdout
        qt_app.processEvents()
        assert thread_errors == []
    finally:
        try:
            process.closeWriteChannel()
            if not sip.isdeleted(process):
                process.close()
            elif child is not None and child.poll() is None:
                child.kill()
                child.wait(timeout=5)
                process._finished_event.wait(5)
        finally:
            threading.excepthook = original_hook


def test_hidden_process_accessors_empty_reads_and_start_guards() -> None:
    process = QtHiddenProcess()
    errors: list[object] = []
    process.errorOccurred.connect(errors.append)

    assert process.program() == ""
    assert process.arguments() == []
    assert process.processId() == 0
    process._stdout.extend(b"stdout")
    process._stderr.extend(b"stderr")
    assert process.readStandardOutput(0) == b""
    assert process.readStandardError(-1) == b""

    process.start()
    assert errors == [qt_core.QProcess.ProcessError.FailedToStart]
    assert process.state() == qt_core.QProcess.ProcessState.NotRunning

    process.setProgram("helper")
    arguments = ["one", "two"]
    process.setArguments(arguments)
    arguments.append("caller-only")
    assert process.program() == "helper"
    assert process.arguments() == ["one", "two"]
    process._state = qt_core.QProcess.ProcessState.Starting
    process.start()
    assert process.state() == qt_core.QProcess.ProcessState.Starting

    fake = _FakeProcess()
    process._process = fake
    assert process.processId() == 31337
    process.close()


def test_hidden_process_worker_and_poll_startup_failure_edges(monkeypatch) -> None:
    process = QtHiddenProcess()
    process._generation = 1
    process._disposed = False

    def reject_popen(*_args, **_kwargs):
        raise ValueError("invalid helper arguments")

    monkeypatch.setattr(qt_terminal_process.subprocess, "Popen", reject_popen)
    process._start_process_worker(1, ("helper",), {})
    assert process._pending_start is not None
    assert isinstance(process._pending_start[2], ValueError)

    process._state = qt_core.QProcess.ProcessState.Starting
    process._poll_startup()
    assert process.state() == qt_core.QProcess.ProcessState.NotRunning
    assert "invalid helper arguments" in process.errorString()

    closed: list[_FakeProcess] = []
    monkeypatch.setattr(process, "_close_process_async", closed.append)
    stale = _FakeProcess()
    process._generation = 3
    process._disposed = False
    process._state = qt_core.QProcess.ProcessState.Starting
    process._pending_start = (2, stale, None)
    process._poll_startup()
    assert closed == [stale]

    process._generation = 4
    process._state = qt_core.QProcess.ProcessState.Starting
    process._pending_start = (3, None, None)
    process._poll_startup()
    assert closed == [stale]

    process._generation = 4
    process._state = qt_core.QProcess.ProcessState.Starting
    process._pending_start = (4, None, None)
    process._poll_startup()
    assert process.state() == qt_core.QProcess.ProcessState.NotRunning
    assert process.errorString() == "process failed to start"
    process.close()


def test_hidden_process_stale_worker_closes_spawned_child(monkeypatch) -> None:
    process = QtHiddenProcess()
    fake = _FakeProcess(stdin=_FakeStream())
    closed: list[_FakeProcess] = []
    monkeypatch.setattr(qt_terminal_process.subprocess, "Popen", lambda *_a, **_k: fake)
    monkeypatch.setattr(process, "_close_process_async", closed.append)

    process._generation = 2
    process._disposed = False
    process._start_process_worker(1, ("helper",), {})
    assert closed == [fake]

    process._disposed = True
    process._start_process_worker(2, ("helper",), {})
    assert closed == [fake, fake]
    process.close()


def test_hidden_process_async_close_tolerates_stream_and_kill_errors() -> None:
    broken_stream = _FakeStream(close_error=OSError("close failed"))
    broken = _FakeProcess(
        stdin=broken_stream,
        poll_result=None,
        kill_error=OSError("kill failed"),
        wait_error=OSError("wait failed"),
        stdout=_FakeStream(),
        stderr=_FakeStream(),
    )
    process = QtHiddenProcess()
    process._close_process_async(broken)
    assert broken.wait_called.wait(1.0)
    assert broken.wait_timeout == 2.0
    assert broken_stream.closed.is_set()
    assert broken.stdout.closed.is_set() and broken.stderr.closed.is_set()
    assert broken.kill_calls == 1

    exited = _FakeProcess(stdin=None, poll_result=0)
    process._close_process_async(exited)
    assert exited.wait_called.wait(1.0)
    assert exited.kill_calls == 0

    active = _FakeProcess(stdin=_FakeStream(), stdout=_FakeStream(), stderr=_FakeStream())
    process._close_process_async(active, has_waiter=True)
    assert active.stdin.closed.wait(1.0)
    assert active.kill_calls == 1
    assert not active.stdout.closed.is_set() and not active.stderr.closed.is_set()
    assert not active.wait_called.is_set()
    process.close()


def test_hidden_writer_handles_absent_stale_and_control_items() -> None:
    process = QtHiddenProcess()
    process._generation = 4
    process._disposed = False

    empty_queue = qt_terminal_process.queue.Queue()
    process._write_main(_FakeProcess(stdin=None), 4, empty_queue)

    process._write_generation = 3
    stale_stream = _FakeStream()
    stale_queue = qt_terminal_process.queue.Queue()
    stale_queue.put_nowait(b"discarded")
    process._pending_write_bytes = len(b"discarded")
    process._write_main(_FakeProcess(stdin=stale_stream), 3, stale_queue)
    assert stale_stream.closed.is_set()
    assert process._pending_write_bytes == 0

    process._write_generation = 4
    for item in (qt_terminal_process._WRITE_CLOSE, object()):
        stream = _FakeStream()
        write_queue = qt_terminal_process.queue.Queue()
        write_queue.put_nowait(item)
        process._write_main(_FakeProcess(stdin=stream), 4, write_queue)
        assert stream.closed.is_set()

    process._write_close_requested = True
    closing_stream = _FakeStream()
    process._write_main(
        _FakeProcess(stdin=closing_stream, poll_result=None),
        4,
        qt_terminal_process.queue.Queue(),
    )
    assert closing_stream.closed.is_set()

    process.close()


@pytest.mark.parametrize("shutdown", ["close-channel", "child-exit", "dispose"])
def test_hidden_writer_wakes_for_input_and_shutdown(qt_app, monkeypatch, shutdown: str) -> None:
    process = QtHiddenProcess()
    process._generation = process._write_generation = 4
    process._state = qt_terminal_process.QProcess.ProcessState.Running
    stream = _FakeStream()
    child = _FakeProcess(stdin=stream)
    process._process = child
    idle = threading.Event()
    flushed = threading.Event()
    await_notification = process._write_condition.wait
    timeouts: list[float | None] = []

    def observe_wait(timeout: float | None = None) -> bool:
        timeouts.append(timeout)
        idle.set()
        return await_notification(timeout)

    monkeypatch.setattr(process._write_condition, "wait", observe_wait)
    monkeypatch.setattr(stream, "flush", flushed.set)
    writer = threading.Thread(
        target=process._write_main,
        args=(child, 4, process._write_queue),
        daemon=True,
    )
    writer.start()
    try:
        assert idle.wait(2.0)
        assert process.write(b"payload") == 7
        assert flushed.wait(2.0)
        if shutdown == "close-channel":
            process.closeWriteChannel()
        elif shutdown == "child-exit":
            process._wait_for_process(child, 4, [], process._finished_event)
        else:
            process.close()
        writer.join(2.0)
        assert not writer.is_alive()
        assert stream.closed.is_set() and stream.writes == [b"payload"]
        assert timeouts and all(timeout is None for timeout in timeouts)
    finally:
        process.close()
        writer.join(2.0)


def test_hidden_writer_reports_active_errors_and_drains_queue() -> None:
    process = QtHiddenProcess()
    process._generation = process._write_generation = 1
    process._disposed = False
    stream = _FakeStream(write_error=BrokenPipeError("write failed"))
    fake = _FakeProcess(stdin=stream, poll_result=None)
    write_queue = qt_terminal_process.queue.Queue()
    write_queue.put_nowait(b"first")
    write_queue.put_nowait(b"remaining")
    write_queue.put_nowait(qt_terminal_process._WRITE_CLOSE)
    process._pending_write_bytes = len(b"firstremaining")

    process._write_main(fake, 1, write_queue)

    assert process.errorString() == "write failed"
    assert process._pending_errors == [qt_core.QProcess.ProcessError.WriteError]
    assert process._pending_write_bytes == 0
    assert stream.closed.is_set()
    process.close()


def test_hidden_writer_suppresses_exit_errors_and_tolerates_close_failure() -> None:
    process = QtHiddenProcess()
    process._generation = process._write_generation = 1
    process._disposed = False
    stream = _FakeStream(
        flush_error=ValueError("flush after exit"),
        close_error=ValueError("already closed"),
    )
    write_queue = qt_terminal_process.queue.Queue()
    write_queue.put_nowait(b"payload")
    process._pending_write_bytes = len(b"payload")

    process._write_main(_FakeProcess(stdin=stream, poll_result=0), 1, write_queue)

    assert process._pending_errors == []
    assert process._pending_write_bytes == 0
    assert stream.closed.is_set()
    process.close()


def test_hidden_reader_handles_missing_stale_and_normal_streams() -> None:
    process = QtHiddenProcess()
    process._generation = 5
    process._disposed = False
    assert process._start_reader(None, bytearray(), "stdout", 5) is None

    stale_stream = _FakeStream(close_error=OSError("stale close"))
    stale_reader = process._start_reader(stale_stream, bytearray(), "stdout", 4)
    assert stale_reader is not None
    stale_reader.join(timeout=1.0)
    assert stale_stream.closed.is_set()

    target = bytearray()
    stream = _FakeStream(reads=(b"chunk", b""))
    reader = process._start_reader(stream, target, "stdout", 5)
    assert reader is not None
    reader.join(timeout=1.0)
    assert bytes(target) == b"chunk"
    assert process._pending_stdout_ready is True
    assert stream.closed.is_set()

    process._disposed = True
    disposed_stream = _FakeStream()
    disposed_reader = process._start_reader(disposed_stream, bytearray(), "stdout", 5)
    assert disposed_reader is not None
    disposed_reader.join(timeout=1.0)
    assert disposed_stream.closed.is_set()
    process.close()


@pytest.mark.parametrize("action", ["activate", "shutdown", "deleted-signal-target"])
def test_hidden_reader_lifts_early_limit_for_activation_and_eof(action, monkeypatch):
    process = QtHiddenProcess()
    process._generation = 1
    process.set_read_ahead_limit(8)
    waiting = threading.Event()
    wait = process._output_pause_condition.wait

    def observed_wait(timeout=None):
        assert timeout is None
        waiting.set()
        return wait(timeout)

    monkeypatch.setattr(process._output_pause_condition, "wait", observed_wait)
    requests = []

    class Stream(_FakeStream):
        def read(self, size):
            requests.append(size)
            return super().read(size)

    stream = Stream(reads=(b"ab", b"tail", b""))
    target = bytearray(b"prefix")
    reader = process._start_reader(stream, target, "stdout", 1)
    assert reader is not None
    try:
        assert waiting.wait(2)
        assert target == b"prefixab" and requests == [2]
        if action == "activate":
            process.set_read_ahead_limit(32)
        elif action == "deleted-signal-target":
            process._emit_named_signal("_missing_signal")
        else:
            process.setOutputPaused(True)
            process._resume_output_reader_after_shutdown()
            process.setOutputPaused(True)
            assert not process._output_paused
        reader.join(timeout=2)
        assert stream.closed.is_set()
        if action == "deleted-signal-target":
            assert target == b"prefixab" and requests == [2]
        else:
            assert target == b"prefixabtail"
            assert requests[1] == (
                24 if action == "activate" else qt_terminal_process._OUTPUT_READ_CHUNK_BYTES
            )
    finally:
        process.close()


def test_hidden_reader_waits_for_pause_and_buffer_capacity() -> None:
    process = QtHiddenProcess()
    process._generation = 1
    process._disposed = False
    process._output_paused = True
    target = bytearray(b"x" * qt_terminal_process._HIDDEN_OUTPUT_HIGH_WATER_BYTES)
    stream = _FakeStream(reads=(b"released", b""))
    reader = process._start_reader(stream, target, "stdout", 1)
    assert reader is not None
    time.sleep(0.03)
    assert stream.reads

    with process._buffer_lock:
        target.clear()
    process.setOutputPaused(False)
    reader.join(timeout=1.0)

    assert bytes(target) == b"released"
    assert stream.closed.is_set()
    process.close()


def test_hidden_reader_reports_and_suppresses_expected_read_errors() -> None:
    process = QtHiddenProcess()
    process._generation = 1
    process._disposed = False
    failing = _FakeStream(
        reads=(OSError("read failed"),),
        close_error=ValueError("close failed"),
    )
    reader = process._start_reader(failing, bytearray(), "stdout", 1)
    assert reader is not None
    reader.join(timeout=1.0)
    assert process.errorString() == "read failed"
    assert process._pending_errors == [qt_core.QProcess.ProcessError.ReadError]
    assert failing.closed.is_set()

    for forced, shutdown_generation in ((True, None), (False, 1)):
        process._pending_errors.clear()
        process._forced_termination = forced
        process._reader_shutdown_generation = shutdown_generation
        expected = _FakeStream(reads=(OSError("expected shutdown"),))
        reader = process._start_reader(expected, bytearray(), "stdout", 1)
        assert reader is not None
        reader.join(timeout=1.0)
        assert process._pending_errors == []

    class DisposingStream(_FakeStream):
        def read(self, _size: int) -> bytes:
            process._disposed = True
            raise OSError("disposed owner")

    process._disposed = False
    process._forced_termination = False
    process._reader_shutdown_generation = None
    reader = process._start_reader(DisposingStream(), bytearray(), "stdout", 1)
    assert reader is not None
    reader.join(timeout=1.0)
    assert process._pending_errors == []
    process.close()


def test_hidden_waiter_handles_wait_and_stream_close_errors() -> None:
    process = QtHiddenProcess()
    process._generation = 2
    process._disposed = False
    process._state = qt_core.QProcess.ProcessState.Running
    stdin = _FakeStream(close_error=OSError("stdin already closed"))
    fake = _FakeProcess(stdin=stdin, wait_error=OSError("wait failed"))
    finished_event = threading.Event()

    process._wait_for_process(fake, 2, [], finished_event)

    assert process._pending_errors == [qt_core.QProcess.ProcessError.Crashed]
    assert process._pending_finished == (
        -1,
        qt_core.QProcess.ExitStatus.NormalExit,
    )
    assert finished_event.is_set()
    assert stdin.closed.is_set()

    process._pending_errors.clear()
    stale_event = threading.Event()
    process._generation = 4
    process._wait_for_process(
        _FakeProcess(wait_error=OSError("stale wait")),
        3,
        [],
        stale_event,
    )
    assert process._pending_errors == []
    assert stale_event.is_set() is False
    process.close()


def test_hidden_waiter_bounds_inherited_reader_cleanup() -> None:
    process = QtHiddenProcess()
    process._generation = 1
    process._disposed = False
    process._state = qt_core.QProcess.ProcessState.Running
    no_stream = _ReaderDouble((True,), expose_stream=False)
    broken_stream = _FakeStream(close_error=OSError("reader close failed"))
    with_stream = _ReaderDouble((True,), stream=broken_stream)
    finished_event = threading.Event()

    process._wait_for_process(
        _FakeProcess(wait_result=7),
        1,
        [no_stream, with_stream],
        finished_event,
    )

    assert no_stream.join_calls == 2
    assert with_stream.join_calls == 2
    assert broken_stream.closed.wait(1.0)
    assert process._reader_shutdown_generation == 1
    assert process._pending_finished == (
        7,
        qt_core.QProcess.ExitStatus.NormalExit,
    )
    assert finished_event.is_set()

    stale_event = threading.Event()
    process._generation = 3
    process._wait_for_process(_FakeProcess(), 2, [], stale_event)
    assert stale_event.is_set() is False
    process.close()


@pytest.mark.parametrize("payload", [b"previous run", OSError("previous error")])
def test_blocked_pipe_read_cannot_modify_the_replacement_run(qt_app, monkeypatch, payload) -> None:
    process = QtHiddenProcess()
    process.setProgram("synthetic")
    monkeypatch.setattr(process, "_start_process_worker", lambda *_: None)
    reading = threading.Event()
    release = threading.Event()

    class DelayedStream(_FakeStream):
        def read(self, size):
            reading.set()
            if not release.wait(5):
                raise AssertionError("reader was not released")
            return super().read(size)

    stream = DelayedStream(reads=(payload,))
    reader = process._start_reader(stream, process._stdout, "stdout", process._generation)
    assert reader is not None
    try:
        assert reading.wait(5)
        process.close()
        process.start()
        process._stdout.extend(b"current run")
        release.set()
        reader.join(timeout=5)
        assert not reader.is_alive()
        assert stream.closed.is_set()
        assert process.readAllStandardOutput() == b"current run"
        assert process.errorString() == ""
        assert not process._pending_stdout_ready
        assert not process._pending_errors
    finally:
        release.set()
        process.close()


def test_retired_waiter_reaps_its_child_without_closing_replacement_input() -> None:
    process = QtHiddenProcess()
    process._generation = process._write_generation = 2
    process._process = current = _FakeProcess(stdin=_FakeStream())
    process._state = qt_core.QProcess.ProcessState.Running
    process.setOutputPaused(True)
    retired_input = _FakeStream()
    retired_output = _FakeStream()
    old_event = threading.Event()
    process._wait_for_process(
        _FakeProcess(stdin=retired_input),
        1,
        [_ReaderDouble((True,), stream=retired_output)],
        old_event,
    )
    assert retired_input.closed.is_set()
    assert retired_output.closed.wait(1)
    assert not old_event.is_set()
    assert process._process is current
    assert process._output_paused
    assert process._reader_shutdown_generation is None
    assert not process._write_close_requested
    assert process.write(b"new input") == len(b"new input")
    process.close()


def test_delayed_write_does_not_release_replacement_backpressure() -> None:
    process = QtHiddenProcess()
    process._generation = process._write_generation = 1
    process._pending_write_bytes = len(b"old")
    old_queue = process._write_queue
    old_queue.put_nowait(b"old")
    old_queue.put_nowait(b"discard")
    queued = qt_terminal_process._HIDDEN_INPUT_HIGH_WATER_BYTES

    class ReplacedDuringWrite(_FakeStream):
        def write(self, payload):
            process._generation = process._write_generation = 2
            process._write_queue = qt_terminal_process.queue.Queue()
            process._pending_write_bytes = queued
            return super().write(payload)

        def close(self):
            assert process._pending_write_bytes == queued
            super().close()

    stream = ReplacedDuringWrite()
    process._write_main(_FakeProcess(stdin=stream), 1, old_queue)
    assert stream.closed.is_set()
    assert old_queue.empty()
    assert process._pending_write_bytes == queued
    process.close()


@pytest.mark.parametrize("reason", ["finish", "failed_start"])
def test_wait_for_finished_does_not_wait_on_restart_in_slot(qt_app, monkeypatch, reason) -> None:
    process = QtHiddenProcess()
    process.setProgram("synthetic")
    monkeypatch.setattr(process, "_start_process_worker", lambda *_: None)
    old_event = process._finished_event
    if reason == "finish":
        process.finished.connect(lambda *_: process.start())
        process._queue_notification(
            "finished", process._generation, 0, qt_core.QProcess.ExitStatus.NormalExit,
        )
    else:
        process.errorOccurred.connect(lambda *_: process.start())
        process._state = qt_core.QProcess.ProcessState.Starting
        old_event.clear()
        process._pending_start = (process._generation, None, ValueError("first start failed"))

    try:
        assert process.waitForFinished(0)
        assert old_event.is_set()
        assert process.state() == qt_core.QProcess.ProcessState.Starting
        assert not process._finished_event.is_set()
    finally:
        process.close()


def test_finish_callback_can_restart_real_child_with_fresh_output(qt_app) -> None:
    process = QtHiddenProcess()
    process.setProgram(sys.executable)
    process.setArguments([
        "-I", "-B", "-c",
        "import os, sys; sys.stdout.buffer.write(os.environ['ROW_SYNTHETIC_RUN'].encode())",
    ])
    runs = ["first", "second", "third"]
    results = []
    errors = []

    def start_child(name):
        env = qt_core.QProcessEnvironment.systemEnvironment()
        env.insert("ROW_SYNTHETIC_RUN", name)
        process.setProcessEnvironment(env)
        process.start()

    def finished(code, status):
        results.append((code, status, process.readAllStandardOutput()))
        if len(results) < len(runs):
            start_child(runs[len(results)])

    process.errorOccurred.connect(errors.append)
    process.finished.connect(finished)
    try:
        start_child(runs[0])
        _process_events_until(qt_app, lambda: len(results) == len(runs) or errors, timeout=10)
        qt_app.processEvents()
        assert not errors
        assert results == [(0, qt_core.QProcess.ExitStatus.NormalExit, name.encode()) for name in runs]
        assert process.state() == qt_core.QProcess.ProcessState.NotRunning
    finally:
        process.close()


def test_reentrant_restart_suppresses_the_rest_of_the_old_signal_batch(qt_app, monkeypatch) -> None:
    process = QtHiddenProcess()
    process.setProgram("synthetic")
    monkeypatch.setattr(process, "_start_process_worker", lambda *_: None)
    events = []

    def restart():
        events.append("restart")
        process.close()
        process.start()

    process.readyReadStandardOutput.connect(restart)
    process.readyReadStandardError.connect(lambda: events.append("stderr"))
    process.errorOccurred.connect(lambda *_: events.append("error"))
    process.finished.connect(lambda *_: events.append("finish"))
    old = process._generation
    process._queue_notification("stdout", old)
    process._queue_notification("stderr", old)
    process._queue_notification("error", old, qt_core.QProcess.ProcessError.ReadError)
    process._queue_notification("finished", old, 0, qt_core.QProcess.ExitStatus.NormalExit)
    _process_events_until(qt_app, lambda: bool(events))
    assert events == ["restart"]
    process._queue_notification("stderr", process._generation)
    _process_events_until(qt_app, lambda: len(events) == 2)
    assert events == ["restart", "stderr"]
    process.close()


def test_pipe_wakeup_coalesces_worker_signals_on_the_owner_thread(qt_app) -> None:
    process = QtHiddenProcess()
    owner = threading.get_ident()
    delivered = []
    wakeups = []
    process.readyReadStandardOutput.connect(lambda: delivered.append(("out", threading.get_ident())))
    process.readyReadStandardError.connect(lambda: delivered.append(("err", threading.get_ident())))
    process._wakeup.pending.connect(wakeups.append, qt_core.Qt.ConnectionType.DirectConnection)

    def produce():
        for _ in range(25):
            process._queue_notification("stdout", process._generation)
            process._queue_notification("stderr", process._generation)

    worker = threading.Thread(target=produce)
    worker.start()
    worker.join(timeout=5)
    assert not worker.is_alive()
    assert wakeups == [process._generation]
    assert not delivered
    _process_events_until(qt_app, lambda: len(delivered) == 2)
    assert delivered == [("out", owner), ("err", owner)]
    process._queue_notification("stdout", process._generation)
    assert len(wakeups) == 2
    _process_events_until(qt_app, lambda: len(delivered) == 3)
    assert delivered[-1] == ("out", owner)
    process.close()


def test_cancelled_pipe_wakeup_cannot_drain_the_next_generation(qt_app) -> None:
    process = QtHiddenProcess()
    delivered = []
    process.readyReadStandardOutput.connect(lambda: delivered.append("output"))
    previous = process._generation
    process._queue_notification("stdout", previous)
    process.close()
    qt_app.processEvents()
    assert not delivered

    process._disposed = False
    process._queue_notification("stdout", process._generation)
    process._deliver_pending(previous)
    assert not delivered
    assert process._pending_stdout_ready
    _process_events_until(qt_app, lambda: delivered == ["output"])
    process.close()


def test_hidden_notification_dispatch_and_deleted_owner_guards() -> None:
    process = QtHiddenProcess()
    process._generation = 8
    process._disposed = False
    stdout_ready: list[bool] = []
    stderr_ready: list[bool] = []
    errors: list[object] = []
    finished: list[tuple[int, object]] = []
    process.readyReadStandardOutput.connect(lambda: stdout_ready.append(True))
    process.readyReadStandardError.connect(lambda: stderr_ready.append(True))
    process.errorOccurred.connect(errors.append)
    process.finished.connect(lambda code, status: finished.append((code, status)))

    process._queue_notification("stdout", 8)
    process._queue_notification("stderr", 8)
    process._queue_notification("error", 8, qt_core.QProcess.ProcessError.ReadError)
    process._queue_notification(
        "finished",
        8,
        9,
        qt_core.QProcess.ExitStatus.CrashExit,
    )
    process._queue_notification("unknown", 8)
    process._queue_notification("error", 8)
    process._queue_notification("finished", 8, 1)
    process._dispatch_notifications()

    assert stdout_ready == [True]
    assert stderr_ready == [True]
    assert errors == [qt_core.QProcess.ProcessError.ReadError]
    assert finished == [(9, qt_core.QProcess.ExitStatus.CrashExit)]

    process._queue_notification("stdout", 7)
    process._disposed = True
    process._queue_notification("stderr", 8)
    assert process._pending_stdout_ready is False
    assert process._pending_stderr_ready is False

    process._disposed = False
    process._emit_named_signal("missingSignal")
    assert process._disposed is True

    class BrokenSignal:
        def emit(self, *_arguments) -> None:
            raise RuntimeError("Qt owner deleted")

    process._disposed = False
    process._emit_signal(BrokenSignal())
    assert process._disposed is True
    process._emit_signal(BrokenSignal())
    process.close()


def test_hidden_buffer_reads_and_pause_transitions() -> None:
    process = QtHiddenProcess()
    process._stdout.extend(b"xxx")
    assert process.readStandardOutput(1) == b"x"
    assert process.readAllStandardOutput().startswith(b"x")

    process._stderr.extend(b"yyy")
    assert process.readStandardError(1) == b"y"
    assert process.readAllStandardError().startswith(b"y")

    process.setOutputPaused(True)
    assert process.property("terminalTransportOutputPaused") is True
    process.setOutputPaused(False)
    assert process.property("terminalTransportOutputPaused") is False
    process._resume_output_reader_after_shutdown(publish_property=True)
    assert process.property("terminalTransportOutputPaused") is False
    process.close()


def test_hidden_write_backpressure_and_closed_input_edges() -> None:
    process = QtHiddenProcess()
    assert process.write(b"") == 0

    process._state = qt_core.QProcess.ProcessState.Starting
    process._disposed = True
    assert process.write(b"x") == -1
    assert process.errorString() == "process is not running"

    process._disposed = False
    process._pending_start_input.extend(
        b"x" * qt_terminal_process._HIDDEN_INPUT_HIGH_WATER_BYTES
    )
    assert process.write(b"x") == -1
    assert process.property("terminalTransportInputBackpressure") is True
    process._pending_start_input.clear()
    assert process.write(b"queued") == len(b"queued")
    process.closeWriteChannel()
    assert process._pending_start_close_write is True

    process._state = qt_core.QProcess.ProcessState.Running
    process._process = None
    assert process.write(b"x") == -1
    process.closeWriteChannel()

    process._process = _FakeProcess(stdin=None)
    assert process.write(b"x") == -1

    process._process = _FakeProcess(stdin=_FakeStream())
    process._generation = 3
    process._write_generation = 2
    process._write_close_requested = False
    assert process.write(b"x") == -1
    assert process.errorString() == "process input is closed"

    process._write_generation = 3
    process._write_close_requested = True
    assert process.write(b"x") == -1

    process._write_close_requested = False
    process._pending_write_bytes = qt_terminal_process._HIDDEN_INPUT_HIGH_WATER_BYTES
    assert process.write(b"x") == -1

    process._pending_write_bytes = 0
    process._write_queue = qt_terminal_process.queue.Queue(maxsize=1)
    process._write_queue.put_nowait(b"occupied")
    assert process.write(b"x") == -1

    process._write_queue = qt_terminal_process.queue.Queue(maxsize=2)
    assert process.write(b"accepted") == len(b"accepted")
    assert process.property("terminalTransportInputQueuedBytes") == len(b"accepted")
    process.closeWriteChannel()
    assert process._write_close_requested is True
    process.close()


def test_hidden_terminate_and_kill_control_edges(monkeypatch) -> None:
    process = QtHiddenProcess()
    finished: list[tuple[int, object]] = []
    errors: list[object] = []
    process.finished.connect(lambda code, status: finished.append((code, status)))
    process.errorOccurred.connect(errors.append)
    closed: list[_FakeProcess] = []
    monkeypatch.setattr(process, "_close_process_async", lambda child, **_kwargs: closed.append(child))

    pending = _FakeProcess()
    process._generation = 1
    process._state = qt_core.QProcess.ProcessState.Starting
    process._pending_start = (1, pending, None)
    process.terminate()
    assert finished == [(-1, qt_core.QProcess.ExitStatus.CrashExit)]
    assert closed == [pending]

    process._state = qt_core.QProcess.ProcessState.Starting
    process._generation = 2
    process.kill()
    assert finished[-1] == (-1, qt_core.QProcess.ExitStatus.CrashExit)

    process._state = qt_core.QProcess.ProcessState.Running
    process._process = None
    process.terminate()
    process.kill()

    exited = _FakeProcess(poll_result=0)
    process._process = exited
    process.terminate()
    process.kill()
    assert exited.terminate_calls == 0
    assert exited.kill_calls == 0

    terminating = _FakeProcess(
        poll_result=None,
        terminate_error=OSError("terminate failed"),
    )
    process._process = terminating
    process._output_paused = True
    process.terminate()
    assert terminating.terminate_calls == 1
    assert errors[-1] == qt_core.QProcess.ProcessError.Crashed
    assert process.property("terminalTransportOutputPaused") is False

    killing = _FakeProcess(poll_result=None, kill_error=OSError("kill failed"))
    process._process = killing
    process._output_paused = True
    process.kill()
    assert killing.kill_calls == 1
    assert errors[-1] == qt_core.QProcess.ProcessError.Crashed

    healthy = _FakeProcess(poll_result=None)
    process._process = healthy
    process.terminate()
    process.kill()
    assert healthy.terminate_calls == 1
    assert healthy.kill_calls == 1
    process.close()


def test_hidden_wait_for_finished_startup_timeout_and_completion() -> None:
    process = QtHiddenProcess()
    process._state = qt_core.QProcess.ProcessState.Starting
    process._generation = 1
    process._finished_event.clear()
    assert process.waitForFinished(0) is False

    process._pending_start = (1, None, ValueError("startup rejected"))
    assert process.waitForFinished(100) is True
    assert process.state() == qt_core.QProcess.ProcessState.NotRunning

    process._state = qt_core.QProcess.ProcessState.NotRunning
    process._finished_event.clear()
    assert process.waitForFinished(0) is False
    process._finished_event.set()
    assert process.waitForFinished(-1) is True
    process.close()

    process = QtHiddenProcess()
    process._state = qt_core.QProcess.ProcessState.Starting
    process._generation = 1
    process._finished_event.clear()

    def complete_after_waits() -> None:
        time.sleep(0.02)
        process._state = qt_core.QProcess.ProcessState.NotRunning
        time.sleep(0.02)
        process._finished_event.set()

    worker = threading.Thread(target=complete_after_waits, daemon=True)
    worker.start()
    # Hosted macOS runners can briefly starve worker threads under the full
    # suite; this assertion verifies bounded completion, not a 200 ms SLO.
    assert process.waitForFinished(1000) is True
    worker.join(timeout=1.0)
    process.close()

    process = QtHiddenProcess()
    process._finished_event.clear()

    def complete_unbounded_wait() -> None:
        time.sleep(0.02)
        process._finished_event.set()

    worker = threading.Thread(target=complete_unbounded_wait, daemon=True)
    worker.start()
    assert process.waitForFinished(-1) is True
    worker.join(timeout=1.0)
    process.close()


def test_hidden_close_and_cancel_pending_start_cleanup(monkeypatch) -> None:
    process = QtHiddenProcess()
    closed: list[tuple[_FakeProcess, bool]] = []

    def record_close(child, *, has_waiter=False):
        closed.append((child, has_waiter))

    monkeypatch.setattr(process, "_close_process_async", record_close)
    assert process._cancel_pending_start() is False

    pending = _FakeProcess()
    process._generation = 1
    process._state = qt_core.QProcess.ProcessState.Starting
    process._pending_start = (1, pending, None)
    process._pending_start_input.extend(b"queued")
    process._pending_start_close_write = True
    assert process._cancel_pending_start() is True
    assert closed == [(pending, False)]
    assert process.state() == qt_core.QProcess.ProcessState.NotRunning
    assert process._finished_event.is_set()

    pending_on_close = _FakeProcess()
    running_on_close = _FakeProcess()
    process._disposed = False
    process._state = qt_core.QProcess.ProcessState.Starting
    process._pending_start = (process._generation, pending_on_close, None)
    process._process = running_on_close
    process.close()
    assert closed[-2:] == [(pending_on_close, False), (running_on_close, True)]


def test_hidden_delete_later_and_conpty_availability(monkeypatch, qt_app) -> None:
    process = QtHiddenProcess()
    process._state = qt_core.QProcess.ProcessState.Starting
    process.deleteLater()
    qt_app.processEvents()
    assert process._disposed is True

    class Support:
        supported = True

    monkeypatch.setattr(qt_terminal_process, "conpty_support", Support)
    assert qt_terminal_process.qt_conpty_available() is True
