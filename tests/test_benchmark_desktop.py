"""Portable checks for the synthetic producer. CI never times the desktop."""

from __future__ import annotations

import io
import sys
import threading
from types import SimpleNamespace

import pytest

from scripts import benchmark_desktop as bench


def test_load_samples_windows_counters_without_waiting_on_the_gui_thread(monkeypatch):
    caller = threading.get_ident()
    reading = threading.Event()
    finish = threading.Event()

    def pid():
        assert threading.get_ident() == caller
        return 42

    def counters(pids):
        assert pids[-1] == 42
        assert threading.get_ident() != caller
        reading.set()
        assert finish.wait(5)
        return {"cpu_s": 1.25, "rss_bytes": 256}

    def load(probes, warm, count, schedule):
        assert (warm, count) == (40, 240)
        future = schedule(bench.perf_counter())
        try:
            assert reading.wait(5)
            # The caller can continue dispatching and painting with an
            # unfinished sample. Results are reclaimed after the load.
            assert not future.done()
        finally:
            finish.set()
        return future.result(timeout=5)

    monkeypatch.setattr(bench.sys, "platform", "win32")
    monkeypatch.setattr(bench, "process_resources", counters)
    monkeypatch.setattr(bench, "_run_load", load)
    probe = SimpleNamespace(pane=SimpleNamespace(process=SimpleNamespace(processId=pid)))
    result = bench.run_load([probe], 40, 240)
    assert result["cpu_s"] == 1.25 and result["rss_bytes"] == 256
    assert 0 <= result["requested_ms"] <= result["started_ms"] <= result["finished_ms"]


def test_fixed_output_replies_and_staggered_background(monkeypatch):
    automatic = b"stream" + bench.SCHEDULE.pack(5.0, 2)
    stdin = io.BytesIO(automatic + b"000011finish000012")
    stdout = io.BytesIO()
    waits = []
    monkeypatch.setattr(bench, "perf_counter", lambda: 5.125)
    monkeypatch.setattr(bench, "sleep", waits.append)
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=stdin))
    monkeypatch.setattr(sys, "stdout", SimpleNamespace(buffer=stdout))
    bench.produce()
    assert waits == [0, 0.125]
    assert stdout.getvalue() == bench.READY + b"".join(bench.frame(i) for i in (0, 1, 11))
    assert b"\x1b[32m" not in bench.frame(0)
    assert b"\x1b[32m" in bench.frame(1)
    assert len(bench.frame(0)) == len(bench.frame(1)) == 16 * 1024
    assert bench.frame(11).endswith(b"\r\nROW-ECHO-000011\r\n")


def test_paint_must_match_once_and_frozen_paints_do_not_count(monkeypatch):
    pane = SimpleNamespace(
        output=SimpleNamespace(property=lambda key: 6),
        append_decoded_process_output=lambda data: None,
        send_raw_input=lambda data: None,
    )
    probe = bench.Probe(pane)
    editor = SimpleNamespace(property=lambda name: frozen)
    now = 10.0
    frozen = True
    marker = "ROW-ECHO-000120"
    monkeypatch.setattr(bench, "visible_marker", lambda *args: marker)
    monkeypatch.setattr(bench, "perf_counter", lambda: now)
    probe.request(120)
    probe.painted(editor, None)
    assert not probe.latency
    frozen = False
    marker = "ROW-READY"
    probe.painted(editor, None)
    assert probe.ready == now
    assert not probe.latency
    marker = "ROW-ECHO-000120"
    now += 0.125
    probe.painted(editor, None)
    now += 0.125
    probe.painted(editor, None)
    assert probe.latency == {120: 125.0}
    assert not probe.pending


def test_wait_for_the_final_grid_before_switching_away():
    model = SimpleNamespace(_screen_columns=120, _screen_rows=36)
    pane = SimpleNamespace(terminal_emulator=model, _pending_terminal_size=(120, 35))
    probe = SimpleNamespace(pane=pane)
    assert not bench.grid_settled(probe)
    pane._pending_terminal_size = None
    model._screen_rows = 35
    assert not bench.grid_settled(probe)
    model._screen_rows = 36
    assert bench.grid_settled(probe)


def test_startup_distinguishes_minimized_window_and_stops_producer(monkeypatch):
    calls = []
    pane = SimpleNamespace(
        prepare_for_close=lambda: calls.append("close"),
        stop=lambda: calls.append("stop"),
    )
    window = SimpleNamespace(
        open_terminal_tab=lambda plan: None,
        tabs=SimpleNamespace(currentWidget=lambda: pane),
        isMinimized=lambda: minimized,
    )
    probe = SimpleNamespace(ready=None)
    monkeypatch.setattr(bench, "Probe", lambda pane: probe)
    minimized = True
    with pytest.raises(TimeoutError, match="minimized during startup"):
        bench.open_session(window, 0)
    assert calls == ["close", "stop"]
    minimized = False
    monkeypatch.setattr(bench, "wait", lambda seconds: setattr(probe, "ready", 1))
    assert bench.open_session(window, 1) is probe
    assert calls == ["close", "stop"]


def test_interaction_paint_wait_distinguishes_interruption_and_a_stuck_transition(monkeypatch):
    frozen = True
    output = SimpleNamespace(
        isVisible=lambda: True,
        property=lambda key: frozen,
        viewport=lambda: SimpleNamespace(updatesEnabled=lambda: False),
    )
    probe = SimpleNamespace(paint=4, pane=SimpleNamespace(output=output))
    minimized = True
    window = SimpleNamespace(
        isMinimized=lambda: minimized,
        windowHandle=lambda: SimpleNamespace(isExposed=lambda: True),
        property=lambda key: False,
        tabs=SimpleNamespace(
            currentIndex=lambda: 2, indexOf=lambda pane: 2, property=lambda key: False
        ),
    )
    with pytest.raises(RuntimeError, match="minimized during destination tab paint"):
        bench.wait_for_interaction_paint(window, probe, 3, "destination tab paint")

    minimized = False
    until = bench.until
    monkeypatch.setattr(bench, "until", lambda check, stage: until(check, stage, limit=0))
    with pytest.raises(TimeoutError, match=r"preset paint timed out.*target=2, paints=1.*frozen=True"):
        bench.wait_for_interaction_paint(window, probe, 3, "preset paint")
    frozen = False
    window.tabs.currentIndex = lambda: 1
    with pytest.raises(TimeoutError, match="current=1, target=2"):
        bench.wait_for_interaction_paint(window, probe, 3, "destination tab paint")
    window.tabs.currentIndex = lambda: 2
    with pytest.raises(TimeoutError, match="paints=0"):
        bench.wait_for_interaction_paint(window, probe, 4, "preset paint")
    bench.wait_for_interaction_paint(window, probe, 3, "preset paint")


def test_interaction_rejects_an_already_selected_destination(monkeypatch):
    probes = [SimpleNamespace(pane=object()), SimpleNamespace(pane=object())]
    window = SimpleNamespace(tabs=SimpleNamespace(currentWidget=lambda: probes[1].pane))
    monkeypatch.setattr(bench, "resources", lambda probes: None)
    monkeypatch.setattr(bench, "wait", lambda seconds: None)
    with pytest.raises(RuntimeError, match="destination tab already selected"):
        bench.interaction(window, probes, smoke=True)


def test_gap_excludes_warmup_missing_and_boundary_echoes():
    gap = bench.longest_timer_gap(
        [1, 2, 5, 6], 1, [1, 1.5, 1.75, 2, 4, 5], {0: 5000, 1: 500, 2: 1000, 3: 300, 5: 900}, 1
    )
    assert gap == {"start_ms": 1000, "duration_ms": 3000, "overlapping_samples": [1, 2]}


def test_scheduled_paint_reports_delay_before_dispatch_and_preserves_missing_echoes():
    report = bench.scheduled_paint_report([1, 393, 152], [17, 52, 59], True)
    assert report == {
        "scheduled_paint_samples_ms": [18, 445, 211],
        "scheduled_paint_p95_ms": 445,
        "worst_scheduled_paint": {
            "sample": 1, "scheduled_to_paint_ms": 445, "dispatch_late_ms": 393, "dispatch_to_paint_ms": 52,
        },
    }
    incomplete = bench.scheduled_paint_report([1, 393, 152], [17, None, 59], False)
    assert incomplete["scheduled_paint_samples_ms"] == [18, None, 211]
    assert incomplete["scheduled_paint_p95_ms"] is None
    assert incomplete["worst_scheduled_paint"]["sample"] == 2


@pytest.mark.parametrize("action", ["Windowed", "Minimized", "Hidden", "error"])
def test_load_visibility_is_recorded_and_disconnected(monkeypatch, action):
    slots = []
    signal = SimpleNamespace(connect=slots.append, disconnect=slots.remove)
    handle = SimpleNamespace(visibilityChanged=signal, visibility=lambda: SimpleNamespace(name="Windowed"))
    window = SimpleNamespace(windowHandle=lambda: handle)
    probe = SimpleNamespace(paint=3)

    def load(probes, warm, count):
        if action == "error":
            raise RuntimeError("producer stopped")
        probes[0].paint += 1
        slots[0](SimpleNamespace(name=action))
        return {"p95_ms": 20, "samples_ms": [20], "scheduled_paint_p95_ms": 25}

    monkeypatch.setattr(bench, "run_load", load)
    if action == "error":
        with pytest.raises(RuntimeError, match="producer stopped"):
            bench.observed_load(window, [probe], 0, 1)
    else:
        result = bench.observed_load(window, [probe], 0, 1)
        assert result["samples_ms"] == [20]
        assert result["p95_ms"] == (20 if action == "Windowed" else None)
        assert result["scheduled_paint_p95_ms"] == (25 if action == "Windowed" else None)
        assert [(r["state"], r["paints"]) for r in result["visibility_events"]] == [("Windowed", 3), (action, 4)]
    assert not slots


def test_pending_state_distinguishes_delivery_from_visibility(monkeypatch):
    monkeypatch.setattr(bench, "perf_counter", lambda: 1.25)
    handle = SimpleNamespace(visibility=lambda: SimpleNamespace(name="Windowed"), isExposed=lambda: False)
    viewport = SimpleNamespace(isVisible=lambda: True, updatesEnabled=lambda: False)
    editor = SimpleNamespace(
        viewport=lambda: viewport, verticalScrollBar=lambda: SimpleNamespace(value=lambda: 3, maximum=lambda: 11),
        property=lambda key: True, textCursor=lambda: SimpleNamespace(hasSelection=lambda: False),
        live_frame_pending=True,
    )
    pane = SimpleNamespace(
        output=editor, window=lambda: SimpleNamespace(windowHandle=lambda: handle),
        _terminal_follow_output=False, _process_output_buffer=b"abc",
    )
    probe = SimpleNamespace(pane=pane, paint=86, bytes=74 * bench.BATCH, pending={"private": (73, 1.0)})
    assert bench.pending_paint_state(probe, 40) == {
        "sample": 33, "age_ms": 250, "pending": 1, "paints": 86,
        "decoded_bytes": 74 * bench.BATCH, "expected_bytes": 74 * bench.BATCH, "queued_bytes": 3,
        "window_state": "Windowed", "exposed": False, "viewport_visible": True, "updates_enabled": False,
        "frozen": True, "follow_output": False, "selection": False, "scroll_rows_from_end": 8,
        "live_frame_pending": True,
    }


def test_slow_paints_split_and_coalesced_frames(monkeypatch):
    pane = SimpleNamespace(
        output=SimpleNamespace(), _process_output_buffer=b"",
        append_decoded_process_output=lambda data: None,
    )
    probe = bench.Probe(pane)
    probe.pending["reply"] = (0, 0)
    ticks = iter((1.125, 1.25))
    monkeypatch.setattr(bench, "perf_counter", lambda: next(ticks))
    pane.append_decoded_process_output(b"x")
    assert not probe.frame_callbacks
    pane.append_decoded_process_output(b"x" * (3 * bench.BATCH - 1))
    assert probe.frame_callbacks == dict.fromkeys(range(3), (1.125, 1.25))
    probe.latency = {0: 500, 1: 50, 2: 375}
    assert bench.slow_paints(probe, [0, 0.5, 1, 2], 1) == [{
        "sample": 1, "paint_ms": 375, "final_chunk_ms": 125,
        "callback_ms": 125, "after_callback_ms": 125,
    }]


def test_varied_workload_keeps_exact_bytes_and_unique_visible_echo():
    frame = bench.frame(9, varied=True)
    assert len(frame) == bench.BATCH
    assert frame.endswith(b"\r\nROW-ECHO-000009\r\n")
    rows = frame.split(b"\r\n")[:-3]
    assert len(set(rows)) == len(rows) > 100
    assert len({len(row) for row in rows}) > 10
    assert b"\x1b[32m" in frame and b"\x1b[33m" in frame
    assert frame != bench.frame(8, varied=True)


def test_slow_paint_separates_dispatch_wait_and_handler_time():
    probe = SimpleNamespace(
        latency={0: 500}, frame_callbacks={0: (1.125, 1.25)}, paint_entries={0: 1.375},
    )
    report, = bench.slow_paints(probe, [1], 0, [1.0, 1.25, 1.3, 1.375, 1.5])
    assert report["wait_for_paint_ms"] == 125
    assert report["paint_handler_ms"] == 125
    assert report["timer_beats_while_waiting"] == 1
    assert report["after_callback_ms"] == 250


def test_event_trace_tracks_gui_time_and_drops_excess_rows(monkeypatch):
    from scripts import benchmark_qt_trace as tracing

    clock = SimpleNamespace(wall=1, cpu=10_000, app=70_000)
    monkeypatch.setattr(tracing, "perf_counter", lambda: clock.wall)
    monkeypatch.setattr(tracing, "thread_time_ns", lambda: clock.cpu)
    monkeypatch.setattr(tracing, "process_time_ns", lambda: clock.app)
    t = tracing.EventTrace()
    t.on_awake()
    t.on_block()
    clock.wall += 0.5
    clock.cpu += 30_000_000
    clock.app += 50_000_000
    t.record("dispatch", 40)
    assert t.report()["events"] == [(500_000, 30_000, 50_000, 1, 1, "dispatch", 40)]
    t.collection("start", {"generation": 2})
    assert t.rows[-1][-2:] == ("gc_start", 2)
    monkeypatch.setattr(tracing.threading, "get_native_id", lambda: t.thread + 1)
    t.collection("stop", {"generation": 2})
    assert len(t.rows) == 2
    t.rows = [None] * 100_000
    t.record("timer")
    assert len(t.rows) == 100_000
    assert t.report()["dropped"] == 1


def test_trace_records_callbacks_without_terminal_contents(monkeypatch):
    from scripts.benchmark_qt_trace import EventTrace

    pane = SimpleNamespace(
        output=SimpleNamespace(property=lambda key: 6), _process_output_buffer=b"",
        append_decoded_process_output=lambda data: None, send_raw_input=lambda data: None,
    )
    probe = bench.Probe(pane)
    probe.trace = EventTrace()
    probe.session = 0
    monkeypatch.setattr(bench, "visible_marker", lambda *args: "ROW-ECHO-000040")
    probe.request(40)
    pane.append_decoded_process_output(b"Private synthetic text")
    probe.painted(SimpleNamespace(property=lambda name: False), None)
    assert [(r[5], r[6]) for r in probe.trace.rows] == [
        ("dispatch", 40), ("decode_begin", 0), ("decode_end", 0), ("echo_painted", 40),
    ]
    assert "Private" not in str(probe.trace.report())
