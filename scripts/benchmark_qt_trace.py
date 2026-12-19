"""Opt-in GUI-thread trace for the synthetic desktop benchmark only."""

from __future__ import annotations

import gc
import threading
from contextlib import ExitStack, contextmanager
from time import perf_counter, process_time_ns, thread_time_ns


class EventTrace:
    """Keep only timing, counters and synthetic session indexes in memory."""

    def __init__(self):
        self.epoch = perf_counter()
        self.gui_origin = thread_time_ns()
        self.app_origin = process_time_ns()
        self.thread = threading.get_native_id()
        names = {f"remote-ops-hidden-process-{role}" for role in ("reader", "writer", "waiter")}
        self.workers = {
            t.native_id: t.name.removeprefix("remote-ops-hidden-process-")
            for t in threading.enumerate()
            if t.native_id and t.name in names
        }
        self.rows = []
        self.awake = 0
        self.block = 0
        self.dropped = 0

    def record(self, stage, index=None):
        if len(self.rows) >= 100_000:
            self.dropped += 1
            return
        self.rows.append((
            round((perf_counter() - self.epoch) * 1e6),
            (thread_time_ns() - self.gui_origin) // 1000,
            (process_time_ns() - self.app_origin) // 1000,
            self.awake, self.block, stage, index,
        ))

    def on_awake(self):
        self.awake += 1

    def on_block(self):
        self.block += 1

    def collection(self, phase, info):
        if threading.get_native_id() == self.thread:
            self.record("gc_" + phase, info["generation"])

    def report(self):
        return {
            "epoch_s": self.epoch, "gui_thread": self.thread, "pipe_threads": self.workers,
            "columns": ["wall_us", "gui_cpu_us", "process_cpu_us", "awake", "about_to_block", "stage", "index"],
            "events": self.rows, "dropped": self.dropped,
        }


@contextmanager
def observe(window, probes):
    """Watch the foreground timer, paint and update delivery without forcing events."""
    from PyQt6.QtCore import QAbstractEventDispatcher, QEvent, QObject

    trace = EventTrace()
    stages = {
        QEvent.Type.UpdateRequest: "update_request",
        QEvent.Type.Timer: "timer",
        QEvent.Type.MetaCall: "queued_call",
        QEvent.Type.Paint: "paint_event",
        QEvent.Type.LayoutRequest: "layout_request",
    }

    class Observer(QObject):
        def eventFilter(self, watched, event):  # noqa: N802
            if stage := stages.get(event.type()):
                trace.record(stage)
            return False

    listener = Observer()
    dispatcher = QAbstractEventDispatcher.instance()
    front = probes[0].pane

    def ready():
        trace.record("stdout_ready")

    with ExitStack() as cleanup:
        for target in (window, front.output.viewport(), front._process_output_timer, front.process):
            target.installEventFilter(listener)
            cleanup.callback(target.removeEventFilter, listener)
        for signal, slot in (
            (front.process.readyReadStandardOutput, ready),
            (dispatcher.awake, trace.on_awake),
            (dispatcher.aboutToBlock, trace.on_block),
        ):
            signal.connect(slot)
            cleanup.callback(signal.disconnect, slot)
        gc.callbacks.append(trace.collection)
        cleanup.callback(gc.callbacks.remove, trace.collection)
        for index, probe in enumerate(probes):
            probe.trace = trace
            probe.session = index
            cleanup.callback(setattr, probe, "trace", None)
        trace.record("start")
        yield trace
        trace.record("stop")
