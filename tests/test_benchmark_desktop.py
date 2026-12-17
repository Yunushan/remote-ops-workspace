"""Portable checks for the synthetic producer. CI never times the desktop."""

from __future__ import annotations

import io
import sys
from types import SimpleNamespace

import pytest

from scripts import benchmark_desktop as bench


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
