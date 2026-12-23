"""Visible Qt terminal benchmark with isolated, synthetic local echo processes.

Invoke with python scripts/benchmark_desktop.py. No remote session data is used.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import struct
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import perf_counter, sleep

START = perf_counter()
HERE = Path(__file__).resolve()
if __name__ == "__main__":
    sys.path[:0] = [str(HERE.parents[1] / "src"), str(HERE.parents[1])]

from scripts.benchmark_terminal import BATCH, COLOR, GRID, LINE, p95  # noqa: E402

PERIOD = 0.25
READY = b"ready\r\n" * 40 + b"ROW-READY\r\n"
MARK = b"ROW-ECHO-"
SCHEDULE = struct.Struct("!dI")


def frame(number: int, varied: bool = False) -> bytes:
    """Keep the reply visible in the final complete line of every 16 KiB frame."""
    tail = b"\r\n" + MARK + b"%06d\r\n" % number
    if varied:
        # Change both text and width, while keeping the offered bytes fixed.
        body = bytearray()
        for i in range(BATCH):
            level = (b"INFO", b"\x1b[33mWARN\x1b[0m", b"\x1b[32mOK\x1b[0m")[i % 3]
            row = b"frame=%06d worker=%02d %s row=%04d " % (number, i % 17, level, i)
            row += b"x" * (13 + i % 19) + b"\r\n"
            if len(body) + len(row) + len(tail) > BATCH:
                break
            body.extend(row)
        return bytes(body).ljust(BATCH - len(tail)) + tail
    unit = (COLOR if number % 2 else LINE).encode()
    repeats, extra = divmod(BATCH - len(tail), len(unit))
    return unit * repeats + b" " * extra + tail


def produce(varied=False) -> None:
    sys.stdout.buffer.write(READY)
    sys.stdout.buffer.flush()
    while token := sys.stdin.buffer.read(6):
        if token == b"stream":
            start, count = SCHEDULE.unpack(sys.stdin.buffer.read(SCHEDULE.size))
            for n in range(count):
                sleep(max(0, start + PERIOD * n - perf_counter()))
                sys.stdout.buffer.write(frame(n, varied))
                sys.stdout.buffer.flush()
        elif len(token) == 6 and token.isdigit():
            sys.stdout.buffer.write(frame(int(token), varied))
            sys.stdout.buffer.flush()
        else:
            return


def wait(seconds: float) -> None:
    from PyQt6.QtCore import QEventLoop, Qt, QTimer

    loop = QEventLoop()
    QTimer.singleShot(max(0, math.ceil(seconds * 1000)), Qt.TimerType.PreciseTimer, loop.quit)
    loop.exec()


def until(test, description: str, limit: float = 12.0) -> None:
    deadline = perf_counter() + limit
    while not test():
        if perf_counter() >= deadline:
            raise TimeoutError(description)
        wait(0.002)


def visible_marker(editor, event) -> str:
    from PyQt6.QtGui import QTextCursor

    if not editor.isVisible() or editor.property("terminalTabPaintFrozen"):
        return ""
    block = editor.document().lastBlock()
    if not block.text():
        block = block.previous()
    marker = block.text()
    if not marker.startswith("ROW-"):
        return ""
    rect = editor.cursorRect(QTextCursor(block))
    if not editor.viewport().rect().intersects(rect) or not event.region().intersects(rect):
        return ""
    return marker


class Probe:
    """Observe completed paints and bytes delivered to the real terminal decoder."""

    def __init__(self, pane):
        self.pane = pane
        self.paint = 0
        self.ready = None
        self.pending = {}
        self.latency = {}
        self.trace = None
        self.frame_callbacks = {}
        self.paint_entries = {}
        self.roll = hashlib.sha256()
        self.bytes = 0
        self.max_queued = 0
        original = pane.append_decoded_process_output

        def receive(data):
            self.roll.update(data)
            self.bytes += len(data)
            self.max_queued = max(self.max_queued, len(pane._process_output_buffer))
            # Only time foreground callbacks completing a fixed-size reply.
            # One callback can finish several frames or just part of one.
            first = (self.bytes - len(data)) // BATCH
            stop = self.bytes // BATCH
            if self.trace:
                self.trace.record("decode_begin", self.session)
            if self.pending and first < stop:
                entered = perf_counter()
                original(data)
                returned = perf_counter()
                for number in range(first, stop):
                    self.frame_callbacks[number] = (entered, returned)
            else:
                original(data)
            if self.trace:
                self.trace.record("decode_end", self.session)

        pane.append_decoded_process_output = receive
        pane.output.benchmark_probe = self

    def painted(self, editor, event, entry=None) -> None:
        if editor.property("terminalTabPaintFrozen"):
            return
        now = perf_counter()
        self.paint += 1
        if not self.pending and self.ready is not None:
            return
        marker = visible_marker(editor, event)
        if marker == "ROW-READY" and self.ready is None:
            self.ready = now
        if marker in self.pending:
            seq, sent = self.pending.pop(marker)
            if entry is not None:
                self.paint_entries[seq] = entry
            self.latency[seq] = (now - sent) * 1000
            if self.trace:
                self.trace.record("echo_painted", seq)

    def request(self, number: int) -> float:
        command = b"%06d" % number
        sent = perf_counter()
        self.pending[(MARK + command).decode()] = number, sent
        if self.trace:
            self.trace.record("dispatch", number)
        self.pane.send_raw_input(command)
        if self.pane.output.property("terminalLastInputBytesAccepted") != len(command):
            raise RuntimeError("local echo input rejected")
        return sent


def observe_paints():
    from remote_ops_workspace import gui_terminal

    class TimedEdit(gui_terminal.TerminalTextEdit):
        def paintEvent(self, event):  # noqa: N802
            entry = perf_counter()
            super().paintEvent(event)
            if probe := getattr(self, "benchmark_probe", None):
                probe.painted(self, event, entry)

    gui_terminal.TerminalTextEdit = TimedEdit


def open_session(window, index, varied=False):
    from remote_ops_workspace.terminal import TerminalPanePlan

    plan = TerminalPanePlan(
        title=f"Local echo {index + 1}",
        command=[sys.executable, "-I", "-B", str(HERE), "--producer"] + (["--varied"] if varied else []),
        source="benchmark",
    )
    window.open_terminal_tab(plan)
    pane = window.tabs.currentWidget()
    probe = Probe(pane)
    probe.varied = varied

    def prompt_painted():
        if window.isMinimized():
            raise TimeoutError("benchmark minimized during startup, rerun with the window visible")
        return probe.ready is not None

    try:
        until(prompt_painted, "local echo prompt was not painted")
    except TimeoutError:
        pane.prepare_for_close()
        pane.stop()
        raise
    return probe


def size_window(window, probe):
    pane = probe.pane
    window.workspace.setSizes([1, 0])
    wait(0.25)
    cell_w, cell_h = pane.terminal_cell_size()
    margin = int(2 * pane.output.document().documentMargin())
    for _ in range(6):
        size = pane.output_viewport.size()
        dx = GRID[0] * cell_w + margin + cell_w // 2 - size.width()
        dy = GRID[1] * cell_h + margin + cell_h // 2 - size.height()
        window.resize(window.width() + dx, window.height() + dy)
        wait(0.24)
        if dimensions(probe) == GRID:
            return
    raise RuntimeError(f"could not establish a {GRID} grid, got {dimensions(probe)}")


def dimensions(probe):
    model = probe.pane.terminal_emulator
    return model._screen_columns, model._screen_rows


def grid_settled(probe):
    # The first paint can precede the debounced resize, including a second
    # resize when a temporary scrollbar disappears. Keep this tab visible
    # until the actual model agrees with the negotiated dimensions.
    return probe.pane._pending_terminal_size is None and dimensions(probe) == GRID


def close_sessions(window, probes):
    for probe in probes:
        if probe.pane.is_running():
            probe.pane.process.write(b"finish")
    until(lambda: all(not x.pane.is_running() for x in probes), "live child after close")
    until(lambda: not any(x.pane.process_output_pending() for x in probes), "undrained EOF")
    for probe in probes:
        # Release the instrumentation callbacks before Qt deletes the pane.
        del probe.pane.append_decoded_process_output
        del probe.pane.output.benchmark_probe
        window.close_tab(window.tabs.indexOf(probe.pane))
    wait(0.08)


def process_ids(probes):
    return (os.getpid(), *(probe.pane.process.processId() for probe in probes))


def resources(probes):
    """Sample the Windows process tree outside the timed foreground workload."""
    return process_resources(process_ids(probes)) if sys.platform == "win32" else None


def process_resources(pids):
    """Read Windows counters using process IDs only, without touching Qt objects."""
    import ctypes
    from ctypes import wintypes

    class Memory(ctypes.Structure):
        _fields_ = [
            ("size", wintypes.DWORD),
            ("faults", wintypes.DWORD),
            ("peak", ctypes.c_size_t),
            ("resident", ctypes.c_size_t),
            ("other", ctypes.c_size_t * 6),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    memory = ctypes.WinDLL("psapi", use_last_error=True)
    cpu = 0
    rss = 0
    for pid in pids:
        handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        handle = wintypes.HANDLE(handle)
        try:
            counters = Memory()
            counters.size = ctypes.sizeof(counters)
            if not memory.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.size):
                raise ctypes.WinError(ctypes.get_last_error())
            times = [ctypes.c_uint64() for _ in range(4)]
            if not kernel.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
                raise ctypes.WinError(ctypes.get_last_error())
            cpu += times[2].value + times[3].value
            rss += counters.resident
        finally:
            kernel.CloseHandle(handle)
    return {"cpu_s": cpu / 1e7, "rss_bytes": rss}


def wait_for_interaction_paint(window, probe, old, stage):
    """Reject interrupted measurements and explain genuine paint timeouts."""
    output = probe.pane.output

    def switched():
        if window.isMinimized():
            raise RuntimeError(f"benchmark minimized during {stage}, rerun with the window visible")
        return (
            probe.paint > old
            and window.tabs.currentIndex() == window.tabs.indexOf(probe.pane) >= 0
            and output.isVisible()
            and not output.property("terminalTabPaintFrozen")
            and not window.property("designTransitionActive")
            and not window.tabs.property("terminalTabTransitionActive")
        )

    try:
        until(switched, stage)
    except TimeoutError as exc:
        handle = window.windowHandle()
        raise TimeoutError(
            f"{stage} timed out, current={window.tabs.currentIndex()}, "
            f"target={window.tabs.indexOf(probe.pane)}, paints={probe.paint - old}, "
            f"exposed={bool(handle and handle.isExposed())}, "
            f"visible={output.isVisible()}, updates={output.viewport().updatesEnabled()}, "
            f"frozen={bool(output.property('terminalTabPaintFrozen'))}, "
            f"tab_transition={bool(window.tabs.property('terminalTabTransitionActive'))}, "
            f"design_transition={bool(window.property('designTransitionActive'))}"
        ) from exc


def interaction(window, probes, smoke):
    """Measure idle, tab and design changes after the echo processes have settled."""

    before = resources(probes)
    start = perf_counter()
    wait(1 if smoke else 60)
    duration = perf_counter() - start
    after = resources(probes)
    idle = None
    if before and after:
        idle = 100 * (after["cpu_s"] - before["cpu_s"]) / (duration * (os.cpu_count() or 1))

    tabs = []
    for i in range(4 if smoke else 30):
        dest = probes[(i + 1) % len(probes)]
        if window.tabs.currentWidget() is dest.pane:
            raise RuntimeError("benchmark destination tab already selected, rerun without changing tabs")
        old = dest.paint
        start = perf_counter()
        window.set_workspace_tab_index(window.tabs.indexOf(dest.pane))
        wait_for_interaction_paint(window, dest, old, "destination tab paint")
        tabs.append((perf_counter() - start) * 1000)
        wait(0.05)

    presets = []
    for _ in range(1 if smoke else 10):
        start = perf_counter()
        for preset in ("mobaxterm", "native"):
            old = dest.paint
            window.set_design_preset(preset)
            wait_for_interaction_paint(window, dest, old, "preset paint")
            if window.current_design_id() != preset:
                raise RuntimeError("preset change was ignored")
        presets.append((perf_counter() - start) * 1000)
        wait(0.1)

    cycles = []
    for i in range(2 if smoke else 10):
        one = open_session(window, len(probes) + i)
        close_sessions(window, [one])
        cycles.append(resources(probes))
    return {
        "idle_s": duration,
        "idle_cpu_pct": idle,
        "idle_start": before,
        "idle_end": after,
        "tab_ms": tabs,
        "preset_ms": presets,
        "p95_tab_ms": p95(tabs),
        "p95_preset_ms": p95(presets),
        "after_close": cycles,
    }


def longest_timer_gap(beats, start, sent_at, latency, warm):
    """Relate the worst timer gap to measured echoes without sampling in the GUI."""
    left, right = max(zip(beats, beats[1:], strict=False), key=lambda pair: pair[1] - pair[0])
    return {
        "start_ms": (left - start) * 1000,
        "duration_ms": (right - left) * 1000,
        "overlapping_samples": [
            i - warm
            for i, sent in enumerate(sent_at)
            if i >= warm and i in latency and sent < right and sent + latency[i] / 1000 > left
        ],
    }


def scheduled_paint_report(delay, samples, complete):
    """Keep time before dispatch visible and preserve missing paint samples."""
    scheduled = [None if paint is None else late + paint for late, paint in zip(delay, samples, strict=True)]
    measured = [(i, value) for i, value in enumerate(scheduled) if value is not None]
    worst = None
    if measured:
        index, elapsed = max(measured, key=lambda sample: sample[1])
        worst = {
            "sample": index,
            "scheduled_to_paint_ms": elapsed,
            "dispatch_late_ms": delay[index],
            "dispatch_to_paint_ms": samples[index],
        }
    return {
        "scheduled_paint_samples_ms": scheduled,
        "scheduled_paint_p95_ms": p95([value for _, value in measured]) if complete else None,
        "worst_scheduled_paint": worst,
    }


def slow_paints(probe, sent_at, warm, beats=()):
    """Locate slow echoes relative to the callback that finished their frame."""
    rows = []
    for i, sent in enumerate(sent_at):
        elapsed = probe.latency.get(i)
        if i < warm or elapsed is None or elapsed <= 50 or i not in probe.frame_callbacks:
            continue
        entered, returned = probe.frame_callbacks[i]
        if i in probe.paint_entries:
            entry = probe.paint_entries[i]
            details = {
                "wait_for_paint_ms": (entry - returned) * 1000,
                "paint_handler_ms": elapsed - (entry - sent) * 1000,
                "timer_beats_while_waiting": sum(returned < beat < entry for beat in beats),
            }
        else:
            details = {}
        rows.append({
            "sample": i - warm,
            "paint_ms": elapsed,
            "final_chunk_ms": (entered - sent) * 1000,
            "callback_ms": (returned - entered) * 1000,
            **details,
            "after_callback_ms": elapsed - (returned - sent) * 1000,
        })
    return rows


def pending_paint_state(probe, warm):
    """Sample only when a reply is still outstanding. Never record terminal text."""
    pane = probe.pane
    editor = pane.output
    viewport = editor.viewport()
    bar = editor.verticalScrollBar()
    window = pane.window()
    handle = window.windowHandle()
    number, sent = next(iter(probe.pending.values()))
    return {
        "sample": number - warm,
        "age_ms": (perf_counter() - sent) * 1000,
        "pending": len(probe.pending),
        "paints": probe.paint,
        "decoded_bytes": probe.bytes,
        "expected_bytes": (number + 1) * BATCH,
        "queued_bytes": len(pane._process_output_buffer),
        "window_state": handle.visibility().name,
        "exposed": handle.isExposed(),
        "viewport_visible": viewport.isVisible(),
        "updates_enabled": viewport.updatesEnabled(),
        "frozen": bool(editor.property("terminalTabPaintFrozen")),
        "follow_output": pane._terminal_follow_output,
        "selection": editor.textCursor().hasSelection(),
        "scroll_rows_from_end": bar.maximum() - bar.value(),
        "live_frame_pending": editor.live_frame_pending,
    }


def run_load(probes, warm, count):
    if sys.platform != "win32":
        return _run_load(probes, warm, count)

    pids = process_ids(probes)

    def sample(requested, epoch):
        started = perf_counter()
        result = process_resources(pids)
        result.update(
            requested_ms=(requested - epoch) * 1000,
            started_ms=(started - epoch) * 1000,
            finished_ms=(perf_counter() - epoch) * 1000,
        )
        return result

    # Reading 51 sets of OS counters can hold the caller for an entire
    # frame. The sampler uses captured PIDs and never calls a Qt method.
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="terminal-benchmark-sample") as pool:
        def schedule(epoch):
            return pool.submit(sample, perf_counter(), epoch)

        return _run_load(probes, warm, count, schedule)


def _run_load(probes, warm, count, schedule_sample=None):
    from PyQt6.QtCore import Qt, QTimer

    front = probes[0]
    beats = []
    timer = QTimer()
    timer.setTimerType(Qt.TimerType.PreciseTimer)

    def heartbeat():
        beats.append(perf_counter())
        if front.trace:
            front.trace.record("heartbeat")

    timer.timeout.connect(heartbeat)
    timer.start(10)
    samples_pending = []
    samples_skipped = 0
    # Give each background process a staggered absolute schedule. A blocked
    # GUI cannot quietly lower the offered load by postponing the next burst.
    start = perf_counter() + 0.3
    for i, probe in enumerate(probes[1:], 1):
        packet = b"stream" + SCHEDULE.pack(start + PERIOD * i / len(probes), warm + count)
        if probe.pane.process.write(packet) != len(packet):
            raise RuntimeError("failed to start background producer")
    delay = []
    sent_at = []
    first_pending = None
    for n in range(warm + count):
        due = start + n * PERIOD
        wait(due - perf_counter())
        if front.pending and first_pending is None:
            first_pending = pending_paint_state(front, warm)
        sent = front.request(n)
        sent_at.append(sent)
        if n >= warm:
            delay.append((sent - due) * 1000)
        if schedule_sample is not None and n % 4 == 3:
            if samples_pending and not samples_pending[-1].done():
                # A blocked counter must neither delay input nor accumulate
                # a queue of stale measurements.
                samples_skipped += 1
            else:
                samples_pending.append(schedule_sample(start))
                if front.trace:
                    front.trace.record("resources_scheduled", n)
    wait(start + (warm + count) * PERIOD - perf_counter())
    dispatch_s = perf_counter() - start
    queued = [len(p.pane._process_output_buffer) for p in probes]
    until(lambda: all(p.bytes >= (warm + count) * BATCH for p in probes), "missing output", 480)
    wait(0.12)
    timer.stop()
    elapsed = perf_counter() - start
    expected = hashlib.sha256()
    for i in range(warm + count):
        expected.update(frame(i, front.varied))
    samples = [front.latency.get(i) for i in range(warm, warm + count)]
    valid = [value for value in samples if value is not None]
    ordered = list(front.latency) == sorted(front.latency)
    identical = all(p.roll.digest() == expected.digest() for p in probes)
    gap = longest_timer_gap(beats, start, sent_at, front.latency, warm)
    complete = identical and ordered and not front.pending and len(valid) == count
    # The measurement window has closed. Joining the sampler here cannot
    # delay any of the paints included in the reported percentile.
    usage = [sample.result() for sample in samples_pending]
    return {
        "dispatch_s": dispatch_s,
        "resources": usage,
        "resource_samples_skipped": samples_skipped,
        "peak_rss_bytes": max((v["rss_bytes"] for v in usage if v), default=None),
        "samples_ms": samples,
        "slow_paints": slow_paints(front, sent_at, warm, beats),
        "p95_ms": p95(valid) if complete else None,
        **scheduled_paint_report(delay, samples, complete),
        "missing": list(front.pending),
        "first_pending_at_dispatch": first_pending,
        "pending_after_drain": pending_paint_state(front, warm) if front.pending else None,
        "timer_late_ms": delay,
        "late_p95_ms": p95(delay),
        "duration_s": elapsed,
        "max_event_gap_ms": gap["duration_ms"],
        "longest_timer_gap": gap,
        "observed_echoes": len(valid),
        "foreground_echo_ordered": ordered,
        "expected_bytes_each": (warm + count) * BATCH,
        "received": [p.bytes for p in probes],
        "max_queued": [p.max_queued for p in probes],
        "queued_at_end": queued,
        "queued_after_drain": [len(p.pane._process_output_buffer) for p in probes],
        "identical_streams": identical,
        "foreground_paints": front.paint,
    }


def observed_load(window, probes, warm, count):
    """Keep visibility evidence for invalid runs without polling each frame."""
    handle = window.windowHandle()
    events = []
    epoch = perf_counter()

    def record(visibility):
        events.append({
            "ms": (perf_counter() - epoch) * 1000,
            "state": visibility.name,
            "paints": probes[0].paint,
        })

    record(handle.visibility())
    handle.visibilityChanged.connect(record)
    try:
        result = run_load(probes, warm, count)
    finally:
        # The window can emit a final visibility change during teardown.
        handle.visibilityChanged.disconnect(record)
    result["visibility_events"] = events
    if any(event["state"] in {"Minimized", "Hidden"} for event in events):
        result["p95_ms"] = None
        result["scheduled_paint_p95_ms"] = None
    return result


def run(args):
    from PyQt6.QtCore import PYQT_VERSION_STR, Qt, qVersion

    from remote_ops_workspace import __version__, gui

    observe_paints()
    app, window = gui.create_main_window(["desktop-benchmark"], show=False, preview_samples=False)
    app.setQuitOnLastWindowClosed(False)
    window.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    if app.platformName() in {"offscreen", "minimal"}:
        raise RuntimeError("use a visible Qt platform for paint timing")
    window.setWindowTitle("Remote Ops Workspace · Synthetic desktop benchmark")
    window.resize(1440, 900)
    window.show()
    probes = []
    try:
        for i in range(args.sessions):
            probe = open_session(window, i, getattr(args, "varied", False))
            probes.append(probe)
            if not i:
                size_window(window, probe)
            until(lambda p=probe: grid_settled(p), "terminal grid did not settle")
        window.set_workspace_tab_index(window.tabs.indexOf(probes[0].pane))
        wait(0.3)
        grids = [dimensions(probe) for probe in probes]
        if any(grid != GRID for grid in grids):
            raise RuntimeError(f"unexpected terminal grids {grids}")
        first = probes[0]
        result = {
            "schema": 1,
            "app": __version__,
            "python": platform.python_version(),
            "platform": app.platformName(),
            "source_sha256": {
                name: hashlib.sha256(Path(gui.__file__).with_name(name).read_bytes()).hexdigest()
                for name in ("terminal_emulation.py", "gui_terminal.py")
            },
            "harness_sha256": hashlib.sha256(HERE.read_bytes()).hexdigest(),
            "qt": qVersion(),
            "pyqt": PYQT_VERSION_STR,
            "sessions": args.sessions,
            "startup_ms": (first.ready - START) * 1000,
            "scale": window.devicePixelRatioF(),
            "size": [window.width(), window.height()],
            "font": first.pane.output.font().toString(),
            "grids": grids,
            "smoke": args.smoke,
            "mode": args.mode,
            "varied": first.varied,
        }
        for p in probes:
            p.bytes = 0
            p.roll = hashlib.sha256()
        if args.mode == "load":
            warm, count = (2, 12) if args.smoke else (40, 240)
            if getattr(args, "trace", False):
                from scripts.benchmark_qt_trace import observe

                with observe(window, probes) as trace:
                    result.update(observed_load(window, probes, warm, count))
                result["trace"] = {**trace.report(), "warmup": warm}
            else:
                result.update(observed_load(window, probes, warm, count))
        else:
            result.update(interaction(window, probes, args.smoke))
        close_sessions(window, probes)
        probes.clear()
        result["cleanup"] = True
        return result
    finally:
        for probe in probes:
            if probe.pane.is_running():
                probe.pane.prepare_for_close()
                probe.pane.stop()
        window.close()
        app.processEvents()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sessions", type=int, choices=(1, 10, 15, 25, 50), default=1)
    parser.add_argument("--mode", choices=["load", "interaction"], default="load")
    parser.add_argument("--varied", action="store_true", help="vary row widths, text and ANSI styles")
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--trace", action="store_true", help="record GUI CPU and event activity for load diagnosis")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.trace and args.mode != "load":
        parser.error("--trace requires load mode")
    if args.mode == "interaction" and args.sessions < 2:
        parser.error("interaction needs at least two sessions")
    with tempfile.TemporaryDirectory(prefix="row-bench-") as home:
        os.environ["ROW_HOME"] = home
        result = run(args)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(
        {
            key: result[key]
            for key in (
                "sessions",
                "mode",
                "smoke",
                "startup_ms",
                "p95_ms",
                "scheduled_paint_p95_ms",
                "observed_echoes",
                "identical_streams",
                "dispatch_s",
                "p95_tab_ms",
                "p95_preset_ms",
                "cleanup",
            )
            if key in result
        }
    )
    if args.mode == "load" and result["p95_ms"] is None:
        raise SystemExit("invalid timing run, see recorded stream, paint and visibility diagnostics")


if __name__ == "__main__":
    if sys.argv[1:] in (["--producer"], ["--producer", "--varied"]):
        produce("--varied" in sys.argv)
    else:
        main()
