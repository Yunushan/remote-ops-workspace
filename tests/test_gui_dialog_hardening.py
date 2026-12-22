from __future__ import annotations

import os
import sys
import time
from dataclasses import dataclass

import pytest

from remote_ops_workspace.gui import _required_gui_value, _safe_tooltip_html
from remote_ops_workspace.models import Profile
from remote_ops_workspace.profile_importers import ProfileImportResult

_GUI_PROCESS_WAIT_STEPS = 500


def test_safe_tooltip_html_escapes_markup_and_preserves_lines() -> None:
    assert _safe_tooltip_html("<b>literal</b>\nnext & final") == (
        "<qt>&lt;b&gt;literal&lt;/b&gt;<br>next &amp; final</qt>"
    )


def test_required_gui_value_fails_closed_with_actionable_context() -> None:
    assert _required_gui_value("ready", "terminal viewport") == "ready"

    with pytest.raises(
        RuntimeError,
        match="required GUI value is unavailable: terminal viewport",
    ):
        _required_gui_value(None, "terminal viewport")


def test_main_window_and_application_have_a_visible_product_icon(gui_window) -> None:
    app, window = gui_window

    assert not app.windowIcon().isNull()
    assert not window.windowIcon().isNull()


def test_main_window_retains_the_process_qapplication(gui_window) -> None:
    from remote_ops_workspace import gui

    app, _window = gui_window

    assert gui._QT_APPLICATION_REF is app


def test_product_reference_surfaces_keep_live_terminal_and_sftp_routes(gui_window) -> None:
    """Exercise the product-document wrappers used by the live render gate."""
    from PyQt6.QtWidgets import QToolButton, QTreeWidget, QWidget

    from remote_ops_workspace.gui_designs import gui_design_preset_reference_tab_route
    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = gui_window
    profile = Profile(
        name="product-reference-test",
        protocol="ssh",
        host="product-reference.example.invalid",
        username="operator",
    )
    for preset_id in ("securecrt", "termius", "remmina", "mremoteng"):
        window.set_design_preset(preset_id)
        app.processEvents()
        route = gui_design_preset_reference_tab_route(preset_id)
        window.open_terminal_tab(
            TerminalPanePlan(title=route.active_tab_label, command=[], source="test"),
            profile=profile,
            tab_title=route.active_tab_label,
        )
        app.processEvents()
        surface = window.tabs.currentWidget()
        assert surface is not None
        assert surface.property("productReferenceTabSurfaceRole") == "connected-product-document"
        pane = surface.findChild(QWidget, "terminalPane")
        assert pane is not None
        assert pane.property("productReferenceTerminalChrome") == "connected-document"
        if preset_id == "securecrt":
            assert "Session Manager focus" in window.securecrt_session_filter.toolTip()
        if preset_id == "termius":
            assert not pane.isHidden()
            assert surface.findChild(QTreeWidget, "termiusNativeSftpTable") is None
            assert surface.findChild(QToolButton, "termiusConnectedFiles") is not None
            preview = window.build_termius_native_sftp_surface()
            table = preview.findChild(QTreeWidget, "termiusNativeSftpTable")
            assert table is not None
            item = table.topLevelItem(1)
            assert item is not None
            window.open_sftp_context_item(item)
            assert window.property("termiusNativeSftpOpenedItem") == item.text(0)
        index = window.tabs.currentIndex()
        window.tabs.removeTab(index)
        app.processEvents()


def test_profile_protocol_is_a_closed_supported_catalog(gui_window) -> None:
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication, QComboBox

    _app, window = gui_window
    observed: dict[str, object] = {}

    def inspect_dialog() -> None:
        dialog = QApplication.activeModalWidget()
        assert dialog is not None
        protocol = dialog.findChild(QComboBox, "profileProtocol")
        assert protocol is not None
        initial = protocol.currentText()
        protocol.setEditText("not-a-supported-protocol")
        observed.update(
            editable=protocol.isEditable(),
            line_edit=protocol.lineEdit(),
            initial=initial,
            after=protocol.currentText(),
            options=[protocol.itemText(index) for index in range(protocol.count())],
        )
        dialog.reject()

    QTimer.singleShot(0, inspect_dialog)
    window.create_profile()

    assert observed["editable"] is False
    assert observed["line_edit"] is None
    assert observed["after"] == observed["initial"]
    assert observed["after"] in observed["options"]


def test_terminal_output_accepts_direct_keys_and_has_operational_context_menu(
    gui_window,
) -> None:
    from PyQt6.QtCore import QEvent, QProcess, Qt
    from PyQt6.QtGui import QContextMenuEvent, QInputMethodEvent, QKeyEvent
    from PyQt6.QtTest import QTest

    from remote_ops_workspace.gui_lifecycle import ProcessStopPolicy
    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = gui_window
    window.set_design_preset("mobaxterm")
    app.processEvents()
    pane = window.new_terminal_pane(
        TerminalPanePlan(title="interaction-test", command=[], source="test")
    )
    process = _FakeProcess(pane)
    process.process_state = QProcess.ProcessState.Running
    process.finished.connect(pane.on_finished)
    pane.process = process
    pane.output.show()
    pane.output.setFocus()

    class _DeterministicClipboard:
        def __init__(self) -> None:
            self.value = ""

        def setText(self, value: str) -> None:  # noqa: N802
            self.value = value

        def text(self, _mode=None) -> str:
            return self.value

        def supportsSelection(self) -> bool:  # noqa: N802
            return False

    clipboard = _DeterministicClipboard()
    pane._terminal_clipboard_provider = lambda: clipboard

    assert pane.focusProxy() is pane.output
    events = [
        QKeyEvent(
            QEvent.Type.KeyPress,
            Qt.Key.Key_A,
            Qt.KeyboardModifier.NoModifier,
            "a",
        ),
        QKeyEvent(
            QEvent.Type.KeyPress,
            Qt.Key.Key_Left,
            Qt.KeyboardModifier.NoModifier,
        ),
        QKeyEvent(
            QEvent.Type.KeyPress,
            Qt.Key.Key_C,
            Qt.KeyboardModifier.ControlModifier,
        ),
    ]
    for event in events:
        app.sendEvent(pane.output, event)
    assert process.written == b"a\x1b[D\x03"

    altgr_event = QKeyEvent(
        QEvent.Type.KeyPress,
        Qt.Key.Key_Q,
        Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier,
        "@",
    )
    app.sendEvent(pane.output, altgr_event)
    input_method_event = QInputMethodEvent("", [])
    input_method_event.setCommitString("ş")
    app.sendEvent(pane.output, input_method_event)
    assert process.written.endswith("@ş".encode())

    clipboard.setText("pasted")
    menu = pane.build_output_context_menu()
    assert [action.text() for action in menu.actions() if not action.isSeparator()] == [
        "Copy",
        "Paste to terminal",
        "Select all",
        "Mouse paste behavior (this terminal)",
        "Clear terminal",
        "Restart session",
        "Stop session",
    ]
    paste_action = next(
        action for action in menu.actions() if action.text() == "Paste to terminal"
    )
    paste_action.trigger()
    assert process.written.endswith(b"pasted")

    mouse_menu_action = next(
        action
        for action in menu.actions()
        if action.text() == "Mouse paste behavior (this terminal)"
    )
    pane.add_terminal_mouse_paste_menu(menu)
    assert sum(
        action.text() == "Mouse paste behavior (this terminal)"
        for action in menu.actions()
    ) == 1
    mouse_menu = mouse_menu_action.menu()
    assert mouse_menu is not None
    assert [action.text() for action in mouse_menu.actions()] == [
        "Right-click pastes automatically",
        "Middle-click pastes",
        "",
        "Shift+Right-click opens this menu",
    ]
    assert mouse_menu.actions()[0].isChecked()
    assert mouse_menu.actions()[1].isChecked()

    clipboard.setText("-middle-")
    QTest.mouseClick(pane.output_viewport, Qt.MouseButton.MiddleButton)
    assert process.written.endswith(b"-middle-")
    assert pane.output.property("terminalLastPasteGesture") == "middle-click"

    # Windows styles can expose only the mouse press to an embedded viewport.
    # The Moba fast path must work there too, while a later context event must
    # not replay the same clipboard payload.
    clipboard.setText("-right-press-")
    before_right_press = process.written
    QTest.mousePress(pane.output_viewport, Qt.MouseButton.RightButton)
    QTest.mouseRelease(pane.output_viewport, Qt.MouseButton.RightButton)
    assert process.written == before_right_press + b"-right-press-"
    assert pane.output.property("terminalLastPasteGesture") == "right-click"

    clipboard.setText("-right-second-press-")
    QTest.mousePress(pane.output_viewport, Qt.MouseButton.RightButton)
    QTest.mouseRelease(pane.output_viewport, Qt.MouseButton.RightButton)
    expected_right_presses = (
        before_right_press + b"-right-press-" + b"-right-second-press-"
    )
    assert process.written == expected_right_presses
    duplicate_context = QContextMenuEvent(
        QContextMenuEvent.Reason.Mouse,
        pane.output_viewport.rect().center(),
        pane.output_viewport.mapToGlobal(pane.output_viewport.rect().center()),
    )
    assert pane.eventFilter(pane.output_viewport, duplicate_context) is True
    assert process.written == expected_right_presses

    clipboard.setText("-right-")
    right_click = QContextMenuEvent(
        QContextMenuEvent.Reason.Mouse,
        pane.output_viewport.rect().center(),
        pane.output_viewport.mapToGlobal(pane.output_viewport.rect().center()),
    )
    assert pane.eventFilter(pane.output_viewport, right_click) is True
    assert process.written.endswith(b"-right-")
    assert pane.output.property("terminalLastPasteGesture") == "right-click"

    before_shift_context = process.written
    shift_context = QContextMenuEvent(
        QContextMenuEvent.Reason.Mouse,
        pane.output_viewport.rect().center(),
        pane.output_viewport.mapToGlobal(pane.output_viewport.rect().center()),
        Qt.KeyboardModifier.ShiftModifier,
    )
    assert pane.eventFilter(pane.output_viewport, shift_context) is False
    assert process.written == before_shift_context

    keyboard_context = QContextMenuEvent(
        QContextMenuEvent.Reason.Keyboard,
        pane.output_viewport.rect().center(),
        pane.output_viewport.mapToGlobal(pane.output_viewport.rect().center()),
    )
    assert pane.eventFilter(pane.output_viewport, keyboard_context) is False
    assert process.written == before_shift_context

    mouse_menu.actions()[0].setChecked(False)
    assert pane.output.property("terminalRightClickPasteEnabled") is False
    clipboard.setText("-disabled-")
    disabled_context = QContextMenuEvent(
        QContextMenuEvent.Reason.Mouse,
        pane.output_viewport.rect().center(),
        pane.output_viewport.mapToGlobal(pane.output_viewport.rect().center()),
    )
    assert pane.eventFilter(pane.output_viewport, disabled_context) is False
    assert process.written == before_shift_context

    pane.request_stop(policy=ProcessStopPolicy(terminate_timeout_ms=10, kill_timeout_ms=0))
    assert process.terminated
    assert not process.killed
    deadline = time.monotonic() + 0.5
    while not process.killed and time.monotonic() < deadline:
        QTest.qWait(10)
    assert process.killed
    menu.deleteLater()
    pane.deleteLater()


def test_terminal_output_shutdown_tail_drains_in_bounded_ordered_batches(
    gui_window,
) -> None:
    from PyQt6.QtCore import QTimer

    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = gui_window
    pane = window.new_terminal_pane(
        TerminalPanePlan(title="output-flood", command=[], source="test"),
        autostart=False,
    )
    line = "0123456789abcdef" * 4 + "\n"
    split_utf8_boundary = (
        b"x" * (pane.OUTPUT_RENDER_BATCH_BYTES - 1) + "ş\n".encode()
    )
    line_count = 8_192
    payload = split_utf8_boundary + (line * line_count).encode()
    trailer = "[ordered process exit trailer]\n"

    pane.queue_process_output(payload)
    pane.flush_process_output_now()

    assert len(pane._process_output_buffer) == (
        len(payload) - pane.OUTPUT_SYNC_DRAIN_BUDGET_BYTES
    )
    assert pane.output.property("terminalOutputBufferedBytes") == len(
        pane._process_output_buffer
    )
    assert pane.output.property("terminalOutputRenderBatchBytes") == 16 * 1024
    assert pane.output.property("terminalOutputRenderTurnBudgetBytes") == 16 * 1024
    assert pane.output.property("terminalOutputSyncDrainBudgetBytes") == 16 * 1024

    pane.queue_process_output_trailer(trailer)
    assert pane.output.property("terminalOutputDeferredTrailerCount") == 1
    event_turn_buffer_sizes: list[int] = []
    QTimer.singleShot(
        0,
        lambda: event_turn_buffer_sizes.append(len(pane._process_output_buffer)),
    )
    app.processEvents()
    assert event_turn_buffer_sizes and event_turn_buffer_sizes[0] > 0
    deadline = time.monotonic() + 5.0
    while pane._process_output_buffer and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    app.processEvents()

    transcript = pane.output.toPlainText()
    assert not pane._process_output_buffer
    assert pane.output.property("terminalOutputBufferedBytes") == 0
    assert pane.output.property("terminalOutputDeferredTrailerCount") == 0
    assert transcript.endswith(trailer)
    assert "ş" in transcript
    assert "\ufffd" not in transcript
    assert transcript.count("0123456789abcdef") == line_count * 4
    pane.deleteLater()


def test_terminal_process_end_finalizes_utf8_before_literal_lifecycle_notices(
    gui_window,
) -> None:
    from PyQt6.QtCore import QProcess

    from remote_ops_workspace.terminal import TerminalPanePlan

    _app, window = gui_window
    pane = window.new_terminal_pane(
        TerminalPanePlan(title="split-utf8-exit", command=[], source="test"),
        autostart=False,
    )
    pane.queue_process_output(b"prefix:\xc5")
    pane.flush_process_output()

    pane.on_error(QProcess.ProcessError.Crashed)
    pane.on_finished(23, QProcess.ExitStatus.CrashExit)

    transcript = pane.output.toPlainText()
    replacement_index = transcript.index("\ufffd")
    error_index = transcript.index("[error] Crashed")
    exit_index = transcript.index("[process exited: 23, CrashExit]")
    assert replacement_index < error_index < exit_index
    assert "\x1b" not in transcript
    pane.deleteLater()


def test_terminal_transport_backpressure_preserves_all_retained_bytes(
    gui_window,
) -> None:
    from PyQt6.QtCore import QProcess

    from remote_ops_workspace.terminal import TerminalPanePlan

    _app, window = gui_window
    pane = window.new_terminal_pane(
        TerminalPanePlan(title="bounded-source", command=[], source="test"),
        autostart=False,
    )
    payload = b"bounded-line\n" * 100

    class _BufferedProcess:
        def __init__(self, data: bytes) -> None:
            self.data = bytearray(data)
            self.pause_transitions: list[bool] = []

        def readStandardOutput(self, max_bytes: int) -> bytes:  # noqa: N802
            amount = min(max_bytes, len(self.data))
            chunk = bytes(self.data[:amount])
            del self.data[:amount]
            return chunk

        def readStandardError(self, _max_bytes: int) -> bytes:  # noqa: N802
            return b""

        def setOutputPaused(self, paused: bool) -> None:  # noqa: N802
            self.pause_transitions.append(bool(paused))

        def state(self):
            return QProcess.ProcessState.NotRunning

    process = _BufferedProcess(payload)
    pane.process = process
    pane.OUTPUT_READ_CHUNK_BYTES = 32
    pane.OUTPUT_BUFFER_HIGH_WATER_BYTES = 256
    pane.OUTPUT_BUFFER_LOW_WATER_BYTES = 64
    pane.OUTPUT_RENDER_TURN_BUDGET_BYTES = 128
    pane.OUTPUT_SYNC_DRAIN_BUDGET_BYTES = 32

    pane.read_stdout()
    assert len(pane._process_output_buffer) == 256
    assert len(process.data) == len(payload) - 256
    assert process.pause_transitions[-1] is True
    pane.mark_process_output_end()
    pane.queue_process_output_trailer("[bounded trailer]\n")

    for _turn in range(100):
        if not pane.process_output_pending():
            break
        pane._process_output_timer.stop()
        pane.flush_process_output()

    assert not pane.process_output_pending()
    assert not process.data
    assert pane.output.toPlainText() == payload.decode() + "[bounded trailer]\n"
    assert False in process.pause_transitions
    pane.deleteLater()


def test_live_terminal_transport_refills_without_another_ready_read_signal(
    gui_window,
) -> None:
    from PyQt6.QtCore import QProcess

    from remote_ops_workspace.terminal import TerminalPanePlan

    _app, window = gui_window
    pane = window.new_terminal_pane(
        TerminalPanePlan(title="live-bounded-source", command=[], source="test"),
        autostart=False,
    )
    payload = b"live-retained-line\n" * 100

    class _LiveBufferedProcess:
        def __init__(self, data: bytes) -> None:
            self.data = bytearray(data)

        def readStandardOutput(self, max_bytes: int) -> bytes:  # noqa: N802
            amount = min(max_bytes, len(self.data))
            chunk = bytes(self.data[:amount])
            del self.data[:amount]
            return chunk

        def readStandardError(self, _max_bytes: int) -> bytes:  # noqa: N802
            return b""

        def state(self):
            return QProcess.ProcessState.Running

    process = _LiveBufferedProcess(payload)
    pane.process = process
    pane.OUTPUT_READ_CHUNK_BYTES = 32
    pane.OUTPUT_BUFFER_HIGH_WATER_BYTES = 256
    pane.OUTPUT_BUFFER_LOW_WATER_BYTES = 64
    pane.OUTPUT_RENDER_TURN_BUDGET_BYTES = 128

    pane.read_stdout()
    assert len(pane._process_output_buffer) == 256
    assert len(process.data) == len(payload) - 256
    assert pane.output.property("terminalOutputBackpressureAvailable") is False

    for _turn in range(100):
        if not process.data and not pane._process_output_buffer:
            break
        pane._process_output_timer.stop()
        pane.flush_process_output()

    assert not process.data
    assert not pane._process_output_buffer
    assert pane.output.toPlainText() == payload.decode()
    pane.deleteLater()


def test_terminal_tab_switch_freezes_before_current_page_changes(gui_window) -> None:
    from PyQt6.QtWidgets import QWidget

    app, window = gui_window
    first = QWidget()
    second = QWidget()
    first_index = window.add_workspace_tab(first, "guard-first", role="test")
    second_index = window.add_workspace_tab(
        second,
        "guard-second",
        select=False,
        role="test",
    )
    app.processEvents()
    window.tabs.setCurrentIndex(first_index)
    app.processEvents()

    window.tabs.setCurrentIndex(second_index)

    assert window.tabs.currentIndex() == second_index
    assert window.tabs.updatesEnabled() is False
    assert window.tabs.property("terminalTabPrepaintGuardActive") is True
    assert window.tabs.property("terminalTabTransitionActive") is True
    assert window.tabs.property("terminalTabPrepaintTargetIndex") == second_index

    app.processEvents()
    assert window.tabs.updatesEnabled() is True
    assert window.tabs.property("terminalTabPrepaintGuardActive") is False
    assert window.tabs.property("terminalTabTransitionActive") is False

    for widget in (first, second):
        index = window.tabs.indexOf(widget)
        if index >= 0:
            window.tabs.removeTab(index)
        widget.deleteLater()


def test_terminal_tab_set_current_widget_uses_prepaint_guard(gui_window) -> None:
    from PyQt6.QtWidgets import QWidget

    app, window = gui_window
    first = QWidget()
    second = QWidget()
    first_index = window.add_workspace_tab(first, "widget-first", role="test")
    window.add_workspace_tab(
        second,
        "widget-second",
        select=False,
        role="test",
    )
    app.processEvents()
    window.tabs.setCurrentIndex(first_index)
    app.processEvents()

    window.tabs.setCurrentWidget(second)

    assert window.tabs.currentWidget() is second
    assert window.tabs.updatesEnabled() is False
    assert window.tabs.property("terminalTabPrepaintGuardActive") is True
    assert window.tabs.property("terminalTabPrepaintTargetIndex") == window.tabs.indexOf(second)

    app.processEvents()
    assert window.tabs.updatesEnabled() is True
    assert window.tabs.property("terminalTabPrepaintGuardActive") is False
    assert window.tabs.property("terminalTabTransitionActive") is False

    for widget in (first, second):
        index = window.tabs.indexOf(widget)
        if index >= 0:
            window.tabs.removeTab(index)
        widget.deleteLater()


def test_programmatic_terminal_tab_selection_arms_prepaint_guard(gui_window) -> None:
    from PyQt6.QtWidgets import QWidget

    app, window = gui_window
    first = QWidget()
    second = QWidget()
    first_index = window.add_workspace_tab(first, "programmatic-first", role="test")
    second_index = window.add_workspace_tab(
        second,
        "programmatic-second",
        select=False,
        role="test",
    )
    app.processEvents()
    window.set_workspace_tab_index(first_index)
    app.processEvents()

    observed: list[tuple[int, bool]] = []
    window.tabs.currentChanged.connect(
        lambda index: observed.append(
            (index, bool(window.tabs.property("terminalTabPrepaintGuardActive")))
        )
    )
    window.set_workspace_tab_index(second_index)

    assert observed[-1] == (second_index, True)
    assert window.tabs.property("terminalTabPrepaintTargetIndex") == second_index
    app.processEvents()
    assert window.tabs.property("terminalTabPrepaintGuardActive") is False
    assert window.tabs.property("terminalTabTransitionActive") is False

    for widget in (first, second):
        index = window.tabs.indexOf(widget)
        if index >= 0:
            window.tabs.removeTab(index)
        widget.deleteLater()


@pytest.mark.parametrize("changes_design", [False, True])
def test_switch_between_running_terminals_settles_once_before_return(gui_window, monkeypatch, changes_design) -> None:
    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = gui_window
    window.show()
    first = window.new_terminal_pane(TerminalPanePlan(title="running-first", command=[], source="test"),
                                     autostart=False)
    second = window.new_terminal_pane(TerminalPanePlan(title="running-second", command=[], source="test"),
                                      autostart=False)
    background = window.new_terminal_pane(TerminalPanePlan(title="unrelated", command=[], source="test"),
                                          autostart=False)
    first_index = window.add_workspace_tab(first, "running-first", role="terminal")
    second_index = window.add_workspace_tab(second, "running-second", select=False, role="terminal")
    window.add_workspace_tab(background, "unrelated", select=False, role="terminal")
    window.set_workspace_tab_index(first_index)
    app.processEvents()
    assert window.tabs.isVisible()

    changes: list[bool] = []
    releases: list[bool] = []
    original_freeze = window.set_terminal_tab_paint_frozen

    def observe_freeze(frozen: bool) -> None:
        if not frozen:
            releases.append(frozen)
        original_freeze(frozen)

    def append_during_switch(index: int) -> None:
        if index == second_index:
            changes.append(bool(second.output.property("terminalTabPaintFrozen")))
            assert first.output.property("terminalTabPaintFrozen") is True
            assert background.output.property("terminalTabPaintFrozen") is False
            if changes_design:
                window.begin_design_transition()
                try:
                    assert window._direct_terminal_paint_pair is None
                    assert background.output.property("terminalTabPaintFrozen") is True
                finally:
                    window.finish_design_transition()
            second.append_text("running-switch-marker\n")
            assert "running-switch-marker" not in second.output.toPlainText()

    with monkeypatch.context() as patch:
        patch.setattr(first, "is_running", lambda: True)
        patch.setattr(second, "is_running", lambda: True)
        patch.setattr(window, "set_terminal_tab_paint_frozen", observe_freeze)
        window.tabs.currentChanged.connect(append_during_switch)
        try:
            window.set_workspace_tab_index(second_index)
            assert changes == [True]
            assert window.tabs.currentWidget() is second
            assert window.tabs.property("terminalTabGeometryStabilized") is True
            assert window.tabs.property("terminalTabTransitionActive") is False
            assert window.tabs.property("terminalTabPrepaintGuardActive") is False
            assert second.output.updatesEnabled()
            assert window._direct_terminal_paint_pair is None
            assert background.output.property("terminalTabPaintFrozen") is False
            assert "running-switch-marker" in second.output.toPlainText()
            assert releases == [False]
            app.processEvents()
            assert releases == [False]
        finally:
            window.tabs.currentChanged.disconnect(append_during_switch)


def test_rapid_terminal_switches_only_focus_the_final_pane(gui_window, monkeypatch) -> None:
    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = gui_window
    window.show()
    first = window.new_terminal_pane(TerminalPanePlan(title="first", command=[], source="test"), autostart=False)
    second = window.new_terminal_pane(TerminalPanePlan(title="second", command=[], source="test"), autostart=False)
    first_index = window.add_workspace_tab(first, "first", role="terminal")
    second_index = window.add_workspace_tab(second, "second", role="terminal", select=False)
    app.processEvents()
    assert window.tabs.currentWidget() is first

    focused = []
    with monkeypatch.context() as patch:
        for pane in (first, second):
            patch.setattr(pane, "is_running", lambda: True)
            patch.setattr(pane, "focus_terminal_input", lambda pane=pane: focused.append(pane))

        for index in [second_index, first_index] * 15 + [second_index]:
            window.set_workspace_tab_index(index)
            assert not window._tab_prepaint_timer.isActive()
            assert not window._tab_finish_timer.isActive()
            assert window._tab_focus_timer.isActive()

        assert focused == []
        app.processEvents()
        assert focused == [second]
    assert not window._tab_focus_timer.isActive()
    assert window._tab_focus_request is None


def test_queued_tab_focus_ignores_stale_hidden_and_deleted_panes(gui_window, monkeypatch) -> None:
    from PyQt6 import sip

    from remote_ops_workspace.terminal import TerminalPanePlan

    _app, window = gui_window
    pane = window.new_terminal_pane(TerminalPanePlan(title="background", command=[], source="test"), autostart=False)
    focused = []
    monkeypatch.setattr(pane, "focus_terminal_input", lambda: focused.append(pane))
    generation = window._tab_transition_generation

    for transition in (generation - 1, generation):
        window._tab_focus_request = (transition, pane)
        window.focus_current_terminal_after_tab_change()
        assert window._tab_focus_request is None

    sip.delete(pane)
    window._tab_focus_request = (generation, pane)
    window.focus_current_terminal_after_tab_change()
    window.focus_current_terminal_after_tab_change()
    assert window._tab_focus_request is None
    assert focused == []


def test_scoped_paint_guard_releases_after_source_pane_is_deleted(gui_window) -> None:
    from PyQt6 import sip

    from remote_ops_workspace.terminal import TerminalPanePlan

    _app, window = gui_window
    source = window.new_terminal_pane(TerminalPanePlan(title="source", command=[], source="test"), autostart=False)
    destination = window.new_terminal_pane(
        TerminalPanePlan(title="destination", command=[], source="test"), autostart=False
    )
    window._direct_terminal_paint_pair = (source, destination)
    window.set_terminal_tab_paint_frozen(True)
    assert destination.output.property("terminalTabPaintFrozen") is True

    sip.delete(source)
    window.set_terminal_tab_paint_frozen(False)

    assert destination.output.property("terminalTabPaintFrozen") is False
    assert window._direct_terminal_paint_pair is None


@pytest.mark.parametrize("destination_running", [True, False])
def test_mouse_tab_switch_freezes_only_the_running_panes(gui_window, monkeypatch, destination_running) -> None:
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest

    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = gui_window
    window.set_design_preset("native")
    window.show()
    panes = [
        window.new_terminal_pane(TerminalPanePlan(title=title, command=[], source="test"), autostart=False)
        for title in ("source", "destination", "unrelated")
    ]
    first, second, background = panes
    indices = [window.add_workspace_tab(pane, title, select=False, role="terminal")
               for pane, title in zip(panes, ("source", "destination", "unrelated"), strict=True)]
    window.tabs.setCurrentIndex(indices[0])
    app.processEvents()
    bar = window.tabs.tabBar()
    assert bar is not None
    clicked = bar.tabRect(indices[1]).center()
    assert bar.rect().contains(clicked)
    observations = []

    def observe(index: int) -> None:
        if index == indices[1]:
            observations.append(tuple(bool(pane.output.property("terminalTabPaintFrozen")) for pane in panes))
            second.append_text("clicked-terminal-output\n")

    with monkeypatch.context() as patch:
        patch.setattr(first, "is_running", lambda: True)
        patch.setattr(second, "is_running", lambda: destination_running)
        window.tabs.currentChanged.connect(observe)
        try:
            QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=clicked)
            assert window.tabs.currentWidget() is second
            assert observations == [(True, True, not destination_running)]
            app.processEvents()
        finally:
            window.tabs.currentChanged.disconnect(observe)

    assert "clicked-terminal-output" in second.output.toPlainText()
    assert all(not pane.output.property("terminalTabPaintFrozen") for pane in panes)
    assert window._direct_terminal_paint_pair is None
    assert not window.tabs.property("terminalTabTransitionActive")
    assert background.output.updatesEnabled()


def test_new_terminal_tab_starts_after_transition_guard_releases(gui_window) -> None:
    import sys
    import time

    from PyQt6.QtCore import QProcess
    from PyQt6.QtTest import QTest

    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = gui_window
    window.set_design_preset("native")
    window.resize(1280, 760)
    app.processEvents()

    plan = TerminalPanePlan(
        title="deferred-transition-start",
        command=[
            sys.executable,
            "-u",
            "-c",
            "import time; print('DEFERRED_READY', flush=True); time.sleep(30)",
        ],
        source="test",
    )
    window.open_terminal_tab(plan)
    index = window.find_tab_by_label(plan.title)
    assert index >= 0
    pane = window.tabs.widget(index)
    assert pane is not None
    started_during_transition: list[bool] = []
    pane.process.started.connect(
        lambda: started_during_transition.append(
            bool(window.tabs.property("terminalTabTransitionActive"))
            or bool(window.tabs.property("terminalTabPrepaintGuardActive"))
        )
    )

    assert pane.property("terminalStartDeferredUntilTabReady") is True
    assert pane.is_running() is False
    assert window.tabs.property("terminalTabTransitionActive") is True

    try:
        deadline = time.monotonic() + 2.0
        while (
            pane.process.state() != QProcess.ProcessState.Running
            or not started_during_transition
        ) and time.monotonic() < deadline:
            app.processEvents()
            QTest.qWait(10)
        assert pane.process.state() == QProcess.ProcessState.Running
        assert started_during_transition == [False]
        assert pane.property("terminalStartDeferredUntilTabReady") is False
    finally:
        pane.prepare_for_close()
        if pane.is_running():
            pane.process.kill()
            deadline = time.monotonic() + 1.0
            while pane.is_running() and time.monotonic() < deadline:
                app.processEvents()
                QTest.qWait(10)
        current_index = window.tabs.indexOf(pane)
        if current_index >= 0:
            window.tabs.removeTab(current_index)
        pane.deleteLater()


@pytest.mark.parametrize(
    ("key", "modifiers", "step"),
    [
        ("Key_Tab", "ControlModifier", 1),
        ("Key_Backtab", "ControlModifier|ShiftModifier", -1),
    ],
)
def test_terminal_tab_shortcuts_prepare_prepaint_guard_before_switch(
    gui_window,
    key: str,
    modifiers: str,
    step: int,
) -> None:
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QWidget

    app, window = gui_window
    first = QWidget()
    second = QWidget()
    first_index = window.add_workspace_tab(first, "shortcut-first", role="test")
    second_index = window.add_workspace_tab(
        second,
        "shortcut-second",
        select=False,
        role="test",
    )
    start_index = first_index if step > 0 else second_index
    expected_index = second_index if step > 0 else first_index
    window.tabs.setCurrentIndex(start_index)
    app.processEvents()
    observed: list[tuple[int, bool]] = []
    window.tabs.currentChanged.connect(
        lambda index: observed.append(
            (index, bool(window.tabs.property("terminalTabPrepaintGuardActive")))
        )
    )

    modifier = Qt.KeyboardModifier.NoModifier
    for name in modifiers.split("|"):
        modifier |= getattr(Qt.KeyboardModifier, name)
    # Exercise the window shortcut from inside the active page, matching a
    # focused terminal rather than the comparatively rare focused tab bar.
    active_page = window.tabs.currentWidget()
    assert active_page is not None
    QTest.keyClick(active_page, getattr(Qt.Key, key), modifier)

    assert window.tabs.currentIndex() == expected_index
    assert observed[-1] == (expected_index, True)
    app.processEvents()
    assert window.tabs.property("terminalTabPrepaintGuardActive") is False

    for widget in (first, second):
        index = window.tabs.indexOf(widget)
        if index >= 0:
            window.tabs.removeTab(index)
        widget.deleteLater()


def test_moba_arrow_shortcuts_cycle_sessions_without_writing_to_terminal(gui_window) -> None:
    from PyQt6.QtCore import QProcess, Qt
    from PyQt6.QtTest import QTest

    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = gui_window
    window.set_design_preset("mobaxterm")
    panes = []
    for title in ("first-local-tab", "second-local-tab"):
        pane = window.new_terminal_pane(
            TerminalPanePlan(title=title, command=[], source="test"), autostart=False
        )
        window.add_workspace_tab(pane, title, role="terminal")
        pane.process = _FakeProcess(pane)
        pane.process.process_state = QProcess.ProcessState.Running
        panes.append(pane)

    def press_arrow(key):
        app.processEvents()
        current = window.tabs.currentWidget()
        current.output.setFocus()
        assert app.focusWidget() is current.output
        QTest.keyClick(
            current.output, key,
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier,
        )

    first, second = panes
    try:
        window.activateWindow()
        for key, expected in (
            (Qt.Key.Key_Left, first),
            (Qt.Key.Key_Left, second),
            (Qt.Key.Key_Right, first),
            (Qt.Key.Key_Right, second),
        ):
            press_arrow(key)
            assert window.tabs.currentWidget() is expected
        assert first.process.written == second.process.written == b""

        window.set_design_preset("native")
        press_arrow(Qt.Key.Key_Left)
        assert window.tabs.currentWidget() is second
        assert second.process.written == b"\x1b[1;7D"
    finally:
        for pane in panes:
            pane.process.finish()


def test_non_moba_terminal_uses_context_menu_instead_of_plain_right_click(
    gui_window,
) -> None:
    from PyQt6.QtGui import QContextMenuEvent

    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = gui_window
    window.set_design_preset("native")
    app.processEvents()
    pane = window.new_terminal_pane(
        TerminalPanePlan(title="safe-context-menu", command=[], source="test")
    )
    event = QContextMenuEvent(
        QContextMenuEvent.Reason.Mouse,
        pane.output_viewport.rect().center(),
        pane.output_viewport.mapToGlobal(pane.output_viewport.rect().center()),
    )

    assert pane.output.property("terminalRightClickPasteEnabled") is False
    assert pane.output.property("terminalMiddleClickPasteEnabled") is False
    assert pane.output.property("terminalContextMenuGesture") == "Right-click"
    assert pane.eventFilter(pane.output_viewport, event) is False

    menu = pane.build_output_context_menu()
    mouse_menu = next(
        action.menu()
        for action in menu.actions()
        if action.text() == "Mouse paste behavior (this terminal)"
    )
    assert mouse_menu is not None
    assert mouse_menu.actions()[0].isChecked() is False
    assert mouse_menu.actions()[-1].text() == "Right-click opens this menu"
    menu.deleteLater()
    pane.deleteLater()


def test_existing_native_terminal_enables_mouse_paste_after_switch_to_mobaxterm(
    gui_window,
) -> None:
    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = gui_window
    window.set_design_preset("native")
    app.processEvents()
    pane = window.new_terminal_pane(
        TerminalPanePlan(title="native-to-moba", command=[], source="test")
    )
    window.tabs.addTab(pane, "native-to-moba")

    assert pane.output.property("terminalRightClickPasteEnabled") is False
    assert pane.output.property("terminalMiddleClickPasteEnabled") is False

    window.set_design_preset("mobaxterm")
    app.processEvents()

    assert pane.output.property("terminalRightClickPasteEnabled") is True
    assert pane.output.property("terminalMiddleClickPasteEnabled") is True
    assert pane.property("terminalMousePastePolicyPresetId") == "mobaxterm"
    window.tabs.removeTab(window.tabs.indexOf(pane))
    pane.deleteLater()


def test_existing_mobaxterm_terminal_disables_mouse_paste_after_switch_to_native(
    gui_window,
) -> None:
    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = gui_window
    window.set_design_preset("mobaxterm")
    app.processEvents()
    pane = window.new_terminal_pane(
        TerminalPanePlan(title="moba-to-native", command=[], source="test")
    )
    window.tabs.addTab(pane, "moba-to-native")

    assert pane.output.property("terminalRightClickPasteEnabled") is True
    assert pane.output.property("terminalMiddleClickPasteEnabled") is True

    window.set_design_preset("native")
    app.processEvents()

    assert pane.output.property("terminalRightClickPasteEnabled") is False
    assert pane.output.property("terminalMiddleClickPasteEnabled") is False
    assert pane.property("terminalMousePastePolicyPresetId") == "native"
    window.tabs.removeTab(window.tabs.indexOf(pane))
    pane.deleteLater()


def test_reapplying_current_preset_preserves_terminal_mouse_paste_toggles(
    gui_window,
) -> None:
    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = gui_window
    window.set_design_preset("mobaxterm")
    app.processEvents()
    pane = window.new_terminal_pane(
        TerminalPanePlan(title="same-preset-toggle", command=[], source="test")
    )
    window.tabs.addTab(pane, "same-preset-toggle")
    pane.set_terminal_right_click_paste_enabled(False)
    pane.set_terminal_middle_click_paste_enabled(False)

    window.apply_selected_design()
    app.processEvents()

    assert pane.output.property("terminalRightClickPasteEnabled") is False
    assert pane.output.property("terminalMiddleClickPasteEnabled") is False
    window.tabs.removeTab(window.tabs.indexOf(pane))
    pane.deleteLater()


def test_terminal_tab_prepaint_guard_recovers_when_change_signal_is_blocked(
    gui_window,
) -> None:
    from PyQt6.QtWidgets import QWidget

    app, window = gui_window
    first = QWidget()
    second = QWidget()
    first_index = window.add_workspace_tab(first, "blocked-first", role="test")
    second_index = window.add_workspace_tab(
        second,
        "blocked-second",
        select=False,
        role="test",
    )
    app.processEvents()
    window.tabs.setCurrentIndex(first_index)
    app.processEvents()

    window.tabs.blockSignals(True)
    try:
        window.tabs.setCurrentIndex(second_index)
        assert window.tabs.currentIndex() == second_index
        assert window.tabs.updatesEnabled() is False
        assert window.tabs.property("terminalTabTransitionActive") is False
        assert window.tabs.property("terminalTabPrepaintGuardActive") is True
    finally:
        window.tabs.blockSignals(False)

    window.tabs.setProperty("terminalTabTransitionActive", True)
    window.release_tab_prepaint_guard_if_idle()
    assert window.tabs.updatesEnabled() is False
    assert window.tabs.property("terminalTabPrepaintGuardActive") is True
    window.tabs.setProperty("terminalTabTransitionActive", False)
    app.processEvents()
    assert window.tabs.updatesEnabled() is True
    assert window.tabs.property("terminalTabPrepaintGuardActive") is False
    assert (
        window.tabs.property("terminalTabPrepaintGuardRecoveredWithoutTransition")
        is True
    )
    window.release_tab_prepaint_guard_if_idle()
    assert window.tabs.updatesEnabled() is True

    for widget in (first, second):
        index = window.tabs.indexOf(widget)
        if index >= 0:
            window.tabs.removeTab(index)
        widget.deleteLater()


def test_terminal_output_submits_return_to_a_real_pipe_process(gui_window) -> None:
    import sys

    from PyQt6.QtCore import QPoint, Qt
    from PyQt6.QtTest import QTest

    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = gui_window
    child = (
        "import sys; "
        "print('READY', flush=True); "
        "payload = sys.stdin.buffer.readline(); "
        "print('DIRECT:' + payload.hex(), flush=True)"
    )
    pane = window.new_terminal_pane(
        TerminalPanePlan(
            title="direct-pipe-input",
            command=[sys.executable, "-u", "-c", child],
            source="test",
        )
    )
    window.add_workspace_tab(
        pane,
        "direct-pipe-input",
        role="terminal",
    )

    try:
        for _ in range(_GUI_PROCESS_WAIT_STEPS):
            app.processEvents()
            if "READY" in pane.output.toPlainText():
                break
            QTest.qWait(10)
        QTest.mouseClick(
            pane.output.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            QPoint(20, 20),
        )
        QTest.keyClicks(pane.output, "pipeinput")
        QTest.keyClick(pane.output, Qt.Key.Key_Return)
        for _ in range(_GUI_PROCESS_WAIT_STEPS):
            app.processEvents()
            if "DIRECT:70697065696e7075740a" in pane.output.toPlainText():
                break
            QTest.qWait(10)

        assert pane.output.property("terminalProcessBackend") == "qt-process-pipe"
        if sys.platform == "win32":
            assert pane.process.property("backgroundConsoleSuppressed") is True
            assert pane.process.property("terminalWindowsConsoleSuppressed") is True
        assert "DIRECT:70697065696e7075740a" in pane.output.toPlainText()
    finally:
        if pane.is_running():
            pane.process.kill()
            pane.process.waitForFinished(1_000)
        if window.tabs.indexOf(pane) >= 0:
            window.close_tab(window.tabs.indexOf(pane))


def test_clean_local_shell_exit_closes_its_standalone_tab(gui_window) -> None:
    from PyQt6.QtTest import QTest

    from remote_ops_workspace.terminal import default_shell_plan

    app, window = gui_window
    plan = default_shell_plan()
    plan.title = "auto-close-shell"
    pane = window.new_terminal_pane(plan)
    window.add_workspace_tab(pane, plan.title, role="terminal")

    for _ in range(_GUI_PROCESS_WAIT_STEPS):
        app.processEvents()
        if pane.is_running():
            break
        QTest.qWait(10)
    assert pane.is_running()
    pane.input.setText("exit")
    pane.send_input()
    for _ in range(200):
        app.processEvents()
        if window.find_tab_by_label(plan.title) < 0:
            break
        QTest.qWait(10)

    assert window.find_tab_by_label(plan.title) < 0


@pytest.mark.skipif(sys.platform != "win32", reason="Windows ConPTY integration")
def test_windows_shell_tab_accepts_direct_input_and_exit_closes_tab(
    gui_window,
) -> None:
    from PyQt6.QtCore import QPoint, Qt
    from PyQt6.QtTest import QTest

    from remote_ops_workspace.terminal import default_shell_plan
    from remote_ops_workspace.windows_conpty import conpty_support

    support = conpty_support()
    if not support.supported:
        pytest.skip(support.reason)
    app, window = gui_window
    plan = default_shell_plan()
    plan.title = "windows-shell-direct-input"
    pane = window.new_terminal_pane(plan)
    window.add_workspace_tab(pane, plan.title, role="terminal")

    try:
        assert pane.output.property("terminalProcessBackend") == "windows-conpty"
        QTest.mouseClick(
            pane.output.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            QPoint(20, 20),
        )
        QTest.keyClicks(pane.output, "echo __ROW_SHELL_DIRECT_OK__")
        QTest.keyClick(pane.output, Qt.Key.Key_Return)
        for _ in range(200):
            app.processEvents()
            if pane.output.toPlainText().count("__ROW_SHELL_DIRECT_OK__") >= 2:
                break
            QTest.qWait(10)

        assert pane.output.toPlainText().count("__ROW_SHELL_DIRECT_OK__") >= 2
        QTest.keyClicks(pane.output, "exit")
        QTest.keyClick(pane.output, Qt.Key.Key_Return)
        for _ in range(200):
            app.processEvents()
            if window.find_tab_by_label(plan.title) < 0:
                break
            QTest.qWait(10)

        assert window.find_tab_by_label(plan.title) < 0
    finally:
        index = window.find_tab_by_label(plan.title)
        if index >= 0:
            if pane.is_running():
                pane.process.kill()
                pane.process.waitForFinished(1_000)
            window.close_tab(index)


def test_terminal_multiline_selection_keys_copy_and_typing_stay_local_or_remote(
    gui_window,
) -> None:
    from PyQt6.QtCore import QEvent, QProcess, Qt
    from PyQt6.QtGui import QKeyEvent, QTextCursor

    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = gui_window
    pane = window.new_terminal_pane(
        TerminalPanePlan(title="selection-test", command=[], source="test")
    )
    process = _FakeProcess(pane)
    process.process_state = QProcess.ProcessState.Running
    process.finished.connect(pane.on_finished)
    pane.process = process

    class _DeterministicClipboard:
        def __init__(self) -> None:
            self.value = ""

        def setText(self, value: str) -> None:  # noqa: N802
            self.value = value

        def text(self, _mode=None) -> str:
            return self.value

    clipboard = _DeterministicClipboard()
    pane._terminal_clipboard_provider = lambda: clipboard
    pane.output.setPlainText("alpha one\nbeta two\ngamma three")
    cursor = pane.output.textCursor()
    cursor.movePosition(QTextCursor.MoveOperation.End)
    pane.output.setTextCursor(cursor)
    pane.output.setFocus()

    shift_up = QKeyEvent(
        QEvent.Type.KeyPress,
        Qt.Key.Key_Up,
        Qt.KeyboardModifier.ShiftModifier,
    )
    app.sendEvent(pane.output, shift_up)
    selected = pane.output.textCursor().selectedText()
    assert "\u2029" in selected
    assert "gamma three" in selected
    assert process.written == b""

    copy_shortcut = QKeyEvent(
        QEvent.Type.KeyPress,
        Qt.Key.Key_C,
        Qt.KeyboardModifier.ControlModifier
        | Qt.KeyboardModifier.ShiftModifier,
    )
    app.sendEvent(pane.output, copy_shortcut)
    assert clipboard.text() == selected.replace("\u2029", "\n")
    assert pane.output.textCursor().selectedText() == selected
    assert process.written == b""

    menu = pane.build_output_context_menu()
    copy_action = next(action for action in menu.actions() if action.text() == "Copy")
    assert copy_action.isEnabled()
    copy_action.trigger()
    assert clipboard.text() == selected.replace("\u2029", "\n")
    assert pane.output.textCursor().selectedText() == selected

    typed = QKeyEvent(
        QEvent.Type.KeyPress,
        Qt.Key.Key_Z,
        Qt.KeyboardModifier.NoModifier,
        "z",
    )
    app.sendEvent(pane.output, typed)
    assert process.written == b"z"
    assert not pane.output.textCursor().hasSelection()
    assert pane.output.property("terminalSelectionClearedForRemoteInput") is True
    assert pane.output.property("terminalMouseMultilineSelection") is True
    assert pane.output.property("terminalTypingAfterSelection") == (
        "collapse-selection-and-forward-to-process"
    )

    process.finish()
    menu.deleteLater()
    pane.deleteLater()


def test_terminal_copy_retries_one_transient_clipboard_write(gui_window) -> None:
    from PyQt6.QtGui import QTextCursor

    from remote_ops_workspace.terminal import TerminalPanePlan

    _app, window = gui_window
    pane = window.new_terminal_pane(
        TerminalPanePlan(title="clipboard-retry-test", command=[], source="test")
    )

    class _TransientClipboard:
        def __init__(self) -> None:
            self.attempts = 0
            self.value = ""

        def setText(self, value: str) -> None:  # noqa: N802
            self.attempts += 1
            if self.attempts > 1:
                self.value = value

        def text(self, _mode=None) -> str:
            return self.value

    clipboard = _TransientClipboard()
    pane._terminal_clipboard_provider = lambda: clipboard
    pane.output.setPlainText("copy me")
    cursor = pane.output.textCursor()
    cursor.select(QTextCursor.SelectionType.Document)
    pane.output.setTextCursor(cursor)

    pane.copy_terminal_selection()

    assert clipboard.attempts == 2
    assert clipboard.value == "copy me"
    assert pane.output.property("terminalClipboardWriteRetried") is True

    pane.deleteLater()


def test_terminal_copy_command_survives_pending_selection_clear(gui_window) -> None:
    from PyQt6.QtGui import QTextCursor

    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = gui_window
    pane = window.new_terminal_pane(
        TerminalPanePlan(title="clipboard-selection-test", command=[], source="test")
    )
    pane.output.setPlainText("alpha\nneedle\nomega\n")
    cursor = pane.output.textCursor()
    cursor.setPosition(0)
    cursor.setPosition(len("alpha"), QTextCursor.MoveMode.KeepAnchor)
    pane.output.setTextCursor(cursor)

    class _Clipboard:
        def __init__(self) -> None:
            self.value = ""

        def setText(self, value: str) -> None:  # noqa: N802
            self.value = value

        def text(self, _mode=None) -> str:
            return self.value

    clipboard = _Clipboard()
    pane._terminal_clipboard_provider = lambda: clipboard
    clipboard.setText("clipboard-probe")

    pane.copy_command()
    app.processEvents()

    assert pane.output.property("terminalLastCopiedText") == "alpha"
    assert clipboard.text() == "alpha"
    pane.deleteLater()


def test_terminal_mouse_drag_selects_across_scrollback_lines(gui_window) -> None:
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QTextCursor
    from PyQt6.QtTest import QTest

    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = gui_window
    pane = window.new_terminal_pane(
        TerminalPanePlan(title="mouse-selection-test", command=[], source="test")
    )
    pane.resize(520, 320)
    pane.show()
    pane.output.setPlainText("alpha one\nbeta two\ngamma three")
    app.processEvents()

    start_cursor = QTextCursor(pane.output.document())
    start_cursor.setPosition(2)
    end_cursor = QTextCursor(pane.output.document())
    end_cursor.setPosition(
        pane.output.document().findBlockByNumber(2).position() + len("gamma")
    )
    start_point = pane.output.cursorRect(start_cursor).center()
    end_point = pane.output.cursorRect(end_cursor).center()

    QTest.mousePress(
        pane.output.viewport(),
        Qt.MouseButton.LeftButton,
        pos=start_point,
    )
    QTest.mouseMove(pane.output.viewport(), end_point, delay=10)
    QTest.mouseRelease(
        pane.output.viewport(),
        Qt.MouseButton.LeftButton,
        pos=end_point,
    )
    selected = pane.output.textCursor().selectedText()

    assert selected.startswith("pha one")
    assert selected.endswith("gamma")
    assert selected.count("\u2029") == 2
    assert pane.output.property("terminalLastInputSurface") == "viewport"

    pane.deleteLater()


def test_alternate_screen_uses_a_fixed_scrollbar_free_viewport(gui_window) -> None:
    from PyQt6.QtCore import Qt

    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = gui_window
    pane = window.new_terminal_pane(
        TerminalPanePlan(title="alternate-screen-scrollbar-test", command=[], source="test")
    )

    assert pane.output.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded
    assert pane.output.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded

    pane.append_text("\x1b[?1049h\x1b[2J\x1b[Hvim-like grid\n" + ("grid row\n" * 24))
    app.processEvents()

    assert pane.terminal_emulator.alternate_screen_active is True
    assert pane.output.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    assert pane.output.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    assert pane.output.property("terminalAlternateScreenScrollbarsHidden") is True

    pane.append_text("\x1b[?1049l\nrestored shell\n")
    app.processEvents()

    assert pane.terminal_emulator.alternate_screen_active is False
    assert pane.output.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded
    assert pane.output.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded
    assert pane.output.property("terminalAlternateScreenScrollbarsHidden") is False
    pane.deleteLater()


def test_terminal_tab_transition_freezes_embedded_terminal_viewports(gui_window) -> None:
    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = gui_window
    first = window.new_terminal_pane(
        TerminalPanePlan(title="paint-freeze-first", command=[], source="test"),
        autostart=False,
    )
    second = window.new_terminal_pane(
        TerminalPanePlan(title="paint-freeze-second", command=[], source="test"),
        autostart=False,
    )
    first_index = window.add_workspace_tab(first, "paint-freeze-first", role="terminal")
    second_index = window.add_workspace_tab(
        second,
        "paint-freeze-second",
        select=False,
        role="terminal",
    )
    app.processEvents()
    window.tabs.setCurrentIndex(first_index)
    app.processEvents()

    window.tabs.setCurrentIndex(second_index)

    assert window.tabs.property("terminalTabPaintFrozen") is True
    assert first.output.property("terminalTabPaintFrozen") is True
    assert second.output.property("terminalTabPaintFrozen") is True
    assert first.output.updatesEnabled() is False
    assert second.output.updatesEnabled() is False

    app.processEvents()

    assert window.tabs.property("terminalTabPaintFrozen") is False
    assert first.output.property("terminalTabPaintFrozen") is False
    assert second.output.property("terminalTabPaintFrozen") is False
    assert first.output.updatesEnabled() is True
    assert second.output.updatesEnabled() is True

    for pane in (first, second):
        index = window.tabs.indexOf(pane)
        if index >= 0:
            window.tabs.removeTab(index)
        pane.deleteLater()


def test_terminal_tab_paint_freeze_defers_transcript_rebuild_until_release(
    gui_window,
) -> None:
    from remote_ops_workspace.terminal import TerminalPanePlan

    _app, window = gui_window
    pane = window.new_terminal_pane(
        TerminalPanePlan(title="paint-freeze-transcript", command=[], source="test"),
        autostart=False,
    )
    pane.set_terminal_transcript("before\n")
    pane.set_terminal_paint_frozen(True)

    pane.append_text("during-freeze\n")

    assert "during-freeze" not in pane.output.toPlainText()
    assert pane._pending_terminal_transcript is not None

    pane.set_terminal_paint_frozen(False)

    assert "during-freeze" in pane.output.toPlainText()
    assert pane._pending_terminal_transcript is None
    pane.deleteLater()


def test_visible_moba_terminal_routes_keys_from_the_actual_mouse_focus(
    gui_window,
) -> None:
    from PyQt6.QtCore import QProcess, Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication

    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = gui_window
    moba_index = window.design_select.findData("mobaxterm")
    assert moba_index >= 0
    window.design_select.setCurrentIndex(moba_index)
    profile = Profile(
        name="focus-host",
        protocol="ssh",
        host="focus-host.example.invalid",
        username="operator",
    )
    panel = window.open_moba_connected_session_tab(
        profile,
        TerminalPanePlan(title="focus-host", command=[], source="test"),
    )
    pane = panel.terminal_pane
    process = _FakeProcess(pane)
    process.process_state = QProcess.ProcessState.Running
    process.finished.connect(pane.on_finished)
    pane.process = process

    window.raise_()
    window.activateWindow()
    app.processEvents()
    QTest.mouseClick(
        pane.output.viewport(),
        Qt.MouseButton.LeftButton,
        pos=pane.output.viewport().rect().center(),
    )
    app.processEvents()

    focus = QApplication.focusWidget()
    if focus is not None:
        QTest.keyClicks(focus, "focused")
        QTest.keyClick(focus, Qt.Key.Key_Return)
    written = process.written
    process.finish()

    assert focus is pane.output
    assert written == b"focused\n"

    # Pipe-backed panes retain a visible, reliable line-mode fallback.  The
    # connected-state evidence route must not masquerade as live process output.
    assert pane.input.isVisible()
    transcript = pane.output.toPlainText()
    assert "Last login: Sat Jun  6 05:27:50 2026" not in transcript
    assert "[operator@focus-host ~]$" not in transcript


def test_visible_moba_terminal_writes_through_a_real_qprocess(gui_window) -> None:
    import sys

    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication

    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = gui_window
    moba_index = window.design_select.findData("mobaxterm")
    assert moba_index >= 0
    window.design_select.setCurrentIndex(moba_index)
    profile = Profile(
        name="real-stdin",
        protocol="ssh",
        host="real-stdin.example.invalid",
        username="operator",
    )
    child = (
        "import sys; "
        "print('READY', flush=True); "
        "payload = sys.stdin.buffer.read(4); "
        "print('RECEIVED:' + payload.hex(), flush=True)"
    )
    panel = window.open_moba_connected_session_tab(
        profile,
        TerminalPanePlan(
            title="real-stdin",
            command=[sys.executable, "-u", "-c", child],
            source="test",
        ),
    )
    pane = panel.terminal_pane

    try:
        for _ in range(_GUI_PROCESS_WAIT_STEPS):
            app.processEvents()
            if "READY" in pane.output.toPlainText():
                break
            QTest.qWait(10)
        assert "READY" in pane.output.toPlainText()

        window.raise_()
        window.activateWindow()
        app.processEvents()
        QTest.mouseClick(
            pane.output.viewport(),
            Qt.MouseButton.LeftButton,
            pos=pane.output.viewport().rect().center(),
        )
        app.processEvents()
        focus = QApplication.focusWidget()
        assert focus is pane.output
        QTest.keyClicks(focus, "ping")

        for _ in range(_GUI_PROCESS_WAIT_STEPS):
            app.processEvents()
            if "RECEIVED:70696e67" in pane.output.toPlainText():
                break
            QTest.qWait(10)
        assert "RECEIVED:70696e67" in pane.output.toPlainText()
        assert "Last login: Sat Jun  6 05:27:50 2026" not in pane.output.toPlainText()
    finally:
        if pane.is_running():
            pane.process.kill()
            pane.process.waitForFinished(1_000)


def test_visible_moba_line_fallback_completes_a_real_pipe_readline(
    gui_window,
) -> None:
    import sys

    from PyQt6.QtTest import QTest

    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = gui_window
    moba_index = window.design_select.findData("mobaxterm")
    window.design_select.setCurrentIndex(moba_index)
    profile = Profile(
        name="real-line-stdin",
        protocol="ssh",
        host="real-line-stdin.example.invalid",
        username="operator",
    )
    child = (
        "import sys; "
        "print('READY', flush=True); "
        "payload = sys.stdin.buffer.readline(); "
        "print('LINE:' + payload.hex(), flush=True)"
    )
    panel = window.open_moba_connected_session_tab(
        profile,
        TerminalPanePlan(
            title="real-line-stdin",
            command=[sys.executable, "-u", "-c", child],
            source="test",
        ),
    )
    pane = panel.terminal_pane

    try:
        for _ in range(_GUI_PROCESS_WAIT_STEPS):
            app.processEvents()
            if "READY" in pane.output.toPlainText():
                break
            QTest.qWait(10)
        pane.input.setText("line-mode")
        pane.send_input()
        for _ in range(_GUI_PROCESS_WAIT_STEPS):
            app.processEvents()
            if "LINE:6c696e652d6d6f64650a" in pane.output.toPlainText():
                break
            QTest.qWait(10)
        assert "LINE:6c696e652d6d6f64650a" in pane.output.toPlainText()
    finally:
        if pane.is_running():
            pane.process.kill()
            pane.process.waitForFinished(1_000)


def test_moba_ssh_terminal_starts_the_configured_process(
    gui_window,
    monkeypatch,
) -> None:
    import remote_ops_workspace.terminal as terminal_module
    from remote_ops_workspace.terminal import TerminalPanePlan

    monkeypatch.setattr(terminal_module, "_is_native_windows", lambda: True)
    _app, window = gui_window
    profile = Profile(
        name="ssh-start",
        protocol="ssh",
        host="ssh-start.example.invalid",
        username="operator",
    )
    pane = window.new_terminal_pane(
        TerminalPanePlan(title=profile.name, command=[], source="test"),
        profile=profile,
    )
    process = _install_fake_terminal_process(pane)
    pane.plan.command = [
        "ssh",
        "-tt",
        "-p",
        "22",
        "operator@ssh-start.example.invalid",
    ]

    pane.start()

    assert process.start_calls == 1
    assert process.program == "ssh"
    assert process.arguments == [
        "-S",
        "none",
        "-o",
        "ControlMaster=no",
        "-o",
        "ControlPersist=no",
        "-o",
        "ControlPath=none",
        "-tt",
        "-p",
        "22",
        "operator@ssh-start.example.invalid",
    ]
    assert pane.is_running()
    assert pane.status.text() == "running"
    assert pane.input.isEnabled()
    process.finish()
    pane.deleteLater()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows ConPTY integration")
@pytest.mark.parametrize(
    "command",
    [
        ["ssh.exe", "-V"],
        ["sftp.exe", "-h"],
    ],
)
def test_direct_openssh_panes_select_windows_conpty(gui_window, command) -> None:
    import shutil

    from PyQt6.QtTest import QTest

    from remote_ops_workspace.terminal import TerminalPanePlan
    from remote_ops_workspace.windows_conpty import conpty_support

    if not conpty_support().supported:
        pytest.skip(conpty_support().reason)
    if shutil.which(command[0]) is None:
        pytest.skip(f"{command[0]} is unavailable")
    app, window = gui_window

    pane = window.new_terminal_pane(
        TerminalPanePlan(
            title=f"{command[0]}-backend",
            command=command,
            source="test",
        )
    )
    try:
        assert pane.output.property("terminalProcessBackend") == "windows-conpty"
        assert pane.output.property("terminalEmulatorPty") is True
        for _ in range(200):
            app.processEvents()
            if not pane.is_running():
                break
            QTest.qWait(5)
    finally:
        if pane.is_running():
            pane.process.kill()
            pane.process.waitForFinished(1_000)
        pane.deleteLater()


def test_moba_ssh_line_input_is_written_while_process_is_running(gui_window) -> None:
    from remote_ops_workspace.terminal import TerminalPanePlan

    _app, window = gui_window
    profile = Profile(
        name="ssh-input",
        protocol="ssh",
        host="ssh-input.example.invalid",
        username="operator",
    )
    pane = window.new_terminal_pane(
        TerminalPanePlan(title=profile.name, command=[], source="test"),
        profile=profile,
    )
    process = _install_fake_terminal_process(pane)
    pane.plan.command = ["ssh", "-tt", "operator@ssh-input.example.invalid"]
    pane.start()
    pane.input.setText("printf terminal-regression")

    pane.send_input()

    assert process.written == b"printf terminal-regression\n"
    assert pane.input.text() == ""
    assert pane.output.property("terminalLastInputBytesRequested") == 27
    assert pane.output.property("terminalLastInputBytesAccepted") == 27
    assert pane.status.text() == "running"
    process.finish()
    pane.deleteLater()


def test_moba_ssh_line_input_uses_terminal_enter_for_pty_backend(gui_window) -> None:
    from PyQt6.QtCore import QProcess

    from remote_ops_workspace.terminal import TerminalPanePlan

    _app, window = gui_window
    profile = Profile(
        name="ssh-pty-input",
        protocol="ssh",
        host="ssh-pty-input.example.invalid",
        username="operator",
    )
    pane = window.new_terminal_pane(
        TerminalPanePlan(title=profile.name, command=[], source="test"),
        profile=profile,
    )
    pane.process.deleteLater()
    process = _FakePtyProcess(pane)
    process.process_state = QProcess.ProcessState.Running
    process.finished.connect(pane.on_finished)
    pane.process = process
    pane.update_process_actions()
    pane.input.setText("printf terminal-regression")

    pane.send_input()

    assert process.written == b"printf terminal-regression\r"
    assert pane.output.property("terminalLastInputBytesRequested") == 27
    assert pane.output.property("terminalLastInputBytesAccepted") == 27
    process.finish()
    pane.deleteLater()


@pytest.mark.parametrize("prompt", ["operator@example.invalid's password: ", "Enter PIN for 'ROW token': "])
def test_moba_ssh_secret_prompt_masks_line_input_and_skips_macro_capture(gui_window, prompt) -> None:
    from PyQt6.QtCore import QProcess
    from PyQt6.QtWidgets import QApplication, QLineEdit

    from remote_ops_workspace.terminal import TerminalPanePlan

    _app, window = gui_window
    pane = window.new_terminal_pane(
        TerminalPanePlan(title="ssh-secret", command=[], source="test")
    )
    pane.process.deleteLater()
    process = _FakePtyProcess(pane)
    process.process_state = QProcess.ProcessState.Running
    process.finished.connect(pane.on_finished)
    pane.process = process
    pane.update_process_actions()
    pane.show()
    pane.input.setFocus()
    pane.start_macro_capture()

    pane.append_text(prompt)
    app = QApplication.instance()
    assert app is not None
    app.processEvents()

    assert pane.input.echoMode() == QLineEdit.EchoMode.Password
    assert pane.input.property("terminalSecretInputActive") is True
    assert app.focusWidget() is pane.output
    assert "not recorded" in pane.input.placeholderText()
    assert not pane.macro_record_button.isEnabled()
    assert not pane.macro_replay_button.isEnabled()
    pane.input.setText("controlled-secret")
    pane.send_input()

    assert process.written == b"controlled-secret\r"
    assert pane.input.text() == ""
    assert pane.input.property("terminalLastSubmissionWasSecret") is True
    assert pane.input.property("terminalLastSubmittedText") == ""
    assert pane.input.property("terminalLastCommandSent") == ""
    assert "controlled-secret" not in pane.output.toPlainText()
    assert pane.macro_capture_state is not None
    assert pane.macro_capture_state.events == []

    pane.append_text("\r\nWelcome\r\n$ ")
    assert pane.input.echoMode() == QLineEdit.EchoMode.Normal
    assert pane.input.property("terminalSecretInputActive") is False
    pane.cancel_macro_capture()
    process.finish()
    pane.deleteLater()


def test_moba_ssh_secret_prompt_accepts_direct_native_pty_input_after_refocus(
    gui_window,
) -> None:
    from PyQt6.QtCore import QProcess, Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication

    from remote_ops_workspace.terminal import TerminalPanePlan

    _app, window = gui_window
    pane = window.new_terminal_pane(
        TerminalPanePlan(title="ssh-native-secret", command=[], source="test")
    )
    pane.process.deleteLater()
    process = _FakePtyProcess(pane)
    process.process_state = QProcess.ProcessState.Running
    process.finished.connect(pane.on_finished)
    pane.process = process
    pane.update_process_actions()
    pane.show()
    pane.input.setFocus()

    pane.append_text("operator@example.invalid's password: ")
    app = QApplication.instance()
    assert app is not None
    app.processEvents()

    assert app.focusWidget() is pane.output
    QTest.keyClicks(pane.output, "controlled-secret")
    QTest.keyClick(pane.output, Qt.Key.Key_Return)

    assert process.written == b"controlled-secret\r"
    assert "controlled-secret" not in pane.output.toPlainText()
    process.finish()
    pane.deleteLater()


def test_moba_ssh_start_failure_is_visible_in_the_terminal(gui_window) -> None:
    from remote_ops_workspace.terminal import TerminalPanePlan

    _app, window = gui_window
    profile = Profile(
        name="ssh-start-error",
        protocol="ssh",
        host="ssh-start-error.example.invalid",
        username="operator",
    )
    pane = window.new_terminal_pane(
        TerminalPanePlan(title=profile.name, command=[], source="test"),
        profile=profile,
    )
    process = _install_fake_terminal_process(
        pane,
        options=_FakeProcessOptions(fail_to_start=True),
    )
    pane.plan.command = ["ssh", "-tt", "operator@ssh-start-error.example.invalid"]

    pane.start()

    transcript = pane.output.toPlainText()
    assert process.start_calls == 1
    assert not pane.is_running()
    assert pane.status.text() == "error"
    assert pane.status.property("state") == "error"
    assert "FailedToStart" in transcript
    assert "controlled start failure" in transcript
    assert pane.start_button.isEnabled()
    assert not pane.input.isEnabled()
    pane.deleteLater()


def test_terminal_surfaces_short_process_writes_instead_of_silently_losing_input(
    gui_window,
) -> None:
    from PyQt6.QtCore import QProcess

    from remote_ops_workspace.terminal import TerminalPanePlan

    _app, window = gui_window
    pane = window.new_terminal_pane(
        TerminalPanePlan(title="short-write", command=[], source="test")
    )
    process = _ShortWriteProcess(pane)
    process.process_state = QProcess.ProcessState.Running
    process.finished.connect(pane.on_finished)
    pane.process = process

    pane.send_raw_input(b"abc")

    assert process.written == b"a"
    assert pane.output.property("terminalLastInputBytesRequested") == 3
    assert pane.output.property("terminalLastInputBytesAccepted") == 1
    assert pane.status.text() == "input error"
    assert pane.status.property("state") == "error"
    assert "did not accept the complete input" in pane.output.toPlainText()
    process.finish()


def test_moba_rail_labels_are_clickable_and_favorites_filter_is_reversible(
    gui_window,
) -> None:
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QLabel, QToolButton

    _app, window = gui_window
    moba_index = window.design_select.findData("mobaxterm")
    assert moba_index >= 0
    window.design_select.setCurrentIndex(moba_index)
    window.store.save(
        [
            Profile(
                name="favorite-host",
                protocol="ssh",
                host="favorite.example.invalid",
                tags=["favorite"],
            ),
            Profile(
                name="regular-host",
                protocol="ssh",
                host="regular.example.invalid",
            ),
        ]
    )
    window.refresh_profiles()

    sessions_label = next(
        label
        for label in window.findChildren(QLabel, "mobaRailLabel")
        if label.property("mobaRailRole") == "sessions"
    )
    sessions_button = next(
        button
        for button in window.findChildren(QToolButton)
        if button.property("mobaRailRole") == "sessions"
    )
    sessions_button.setChecked(False)
    QTest.mouseClick(sessions_label, Qt.MouseButton.LeftButton)
    assert sessions_button.isChecked()

    window.show_moba_favorites_rail()
    visible_names = {
        item.data(0, Qt.ItemDataRole.UserRole)
        for item in window.iter_profile_tree_items()
        if isinstance(item.data(0, Qt.ItemDataRole.UserRole), str)
        and not item.isHidden()
    }
    assert visible_names == {"favorite-host"}
    window.show_moba_sessions_rail()
    visible_names = {
        item.data(0, Qt.ItemDataRole.UserRole)
        for item in window.iter_profile_tree_items()
        if isinstance(item.data(0, Qt.ItemDataRole.UserRole), str)
        and not item.isHidden()
    }
    assert visible_names == {"favorite-host", "regular-host"}


def test_moba_sessions_rail_preserves_connected_sftp_dock(gui_window) -> None:
    from PyQt6.QtWidgets import QFrame

    _app, window = gui_window
    moba_index = window.design_select.findData("mobaxterm")
    assert moba_index >= 0
    window.design_select.setCurrentIndex(moba_index)
    dock = QFrame()
    dock.setObjectName("testConnectedSftpDock")
    window.moba_left_stack.addWidget(dock)
    window.moba_connected_dock = dock
    window.moba_left_stack.setCurrentWidget(dock)

    window.show_moba_sessions_rail()
    assert window.moba_connected_dock is dock
    assert window.moba_left_stack.currentWidget() is window.profile_list
    window.show_moba_sftp_rail()
    assert window.moba_left_stack.currentWidget() is dock


def _open_moba_interaction_test_dock(window, *, name: str):
    from remote_ops_workspace.moba_connected import RemoteFileEntry
    from remote_ops_workspace.terminal import TerminalPanePlan

    moba_index = window.design_select.findData("mobaxterm")
    assert moba_index >= 0
    window.design_select.setCurrentIndex(moba_index)
    profile = Profile(
        name=name,
        protocol="ssh",
        host="example.invalid",
        username="operator",
    )
    window.store.save([profile])
    window.refresh_profiles()
    panel = window.open_moba_connected_session_tab(
        profile,
        TerminalPanePlan(title=profile.name, command=[], source="test"),
        remote_path="/var/log",
    )
    dock = window.moba_connected_dock
    assert dock is not None
    dock.apply_live_sftp_entries(
        (
            RemoteFileEntry("app.log", "file", 64, "Jun 06 12:00"),
            RemoteFileEntry("archive", "dir", 0, "Jun 05 12:00"),
        ),
        request_path="/var/log",
        plan=dock.state.sftp_list_plan,
    )
    return panel, dock


def test_moba_sftp_file_table_context_menu_routes_safe_actions(gui_window) -> None:
    from PyQt6.QtCore import Qt

    app, window = gui_window
    _panel, dock = _open_moba_interaction_test_dock(
        window,
        name="sftp-context-actions",
    )
    selected_file = next(
        dock.file_table.topLevelItem(index)
        for index in range(dock.file_table.topLevelItemCount())
        if dock.file_table.topLevelItem(index).text(0) == "app.log"
    )
    dock.file_table.setCurrentItem(selected_file)
    app.processEvents()
    calls: list[str] = []
    dock.show_moba_sftp_toolbar_action = lambda action_key: calls.append(action_key)

    assert (
        dock.file_table.contextMenuPolicy()
        == Qt.ContextMenuPolicy.CustomContextMenu
    )
    menu = dock.build_sftp_context_menu(selected_file)
    actions = {
        action.text(): action
        for action in menu.actions()
        if not action.isSeparator()
    }
    assert {
        "Open",
        "Download",
        "Upload here",
        "Copy remote path",
        "Parent folder",
        "Refresh listing",
        "Reconnect",
        "Focus terminal",
    }.issubset(actions)

    actions["Download"].trigger()
    actions["Parent folder"].trigger()
    actions["Reconnect"].trigger()
    assert calls == ["download", "parent-folder", "connect"]
    menu.deleteLater()


def test_moba_monitoring_controls_change_runtime_and_request_follow_refresh(
    gui_window,
    monkeypatch,
) -> None:
    monkeypatch.delenv("SSH_AUTH_SOCK", raising=False)
    app, window = gui_window
    _panel, dock = _open_moba_interaction_test_dock(
        window,
        name="monitoring-runtime-actions",
    )
    remote_monitoring = dock.monitoring_control_widgets["remote-monitoring"]
    follow_folder = dock.monitoring_control_widgets["follow-terminal-folder"]
    monitoring_panel = dock.remote_monitoring_panel
    compact_height = monitoring_panel.height()
    monitoring_refreshes: list[str] = []
    dock.request_remote_monitoring_refresh = lambda: monitoring_refreshes.append(
        "refresh"
    )
    app.processEvents()

    assert remote_monitoring.isChecked() is False
    assert dock.monitoring_refresh_timer.isActive() is False
    assert dock.property("mobaRemoteMonitoringRuntimeActive") is False
    assert follow_folder.isVisible() is True

    remote_monitoring.click()
    app.processEvents()
    assert remote_monitoring.isChecked() is True
    assert dock.monitoring_refresh_timer.isActive() is True
    assert dock.property("mobaRemoteMonitoringRuntimeActive") is True
    assert monitoring_refreshes

    remote_monitoring.click()
    app.processEvents()
    assert remote_monitoring.isChecked() is False
    assert dock.monitoring_refresh_timer.isActive() is False
    assert dock.property("mobaRemoteMonitoringRuntimeActive") is False
    assert monitoring_panel.height() == compact_height
    assert follow_folder.isVisible() is True

    remote_monitoring.click()
    app.processEvents()
    assert remote_monitoring.isChecked() is True
    assert dock.monitoring_refresh_timer.isActive() is True
    assert dock.property("mobaRemoteMonitoringRuntimeActive") is True
    assert monitoring_panel.height() == compact_height
    assert follow_folder.isVisible() is True
    assert len(monitoring_refreshes) >= 2

    refresh_reasons: list[str] = []
    dock.request_sftp_refresh = lambda *, reason: refresh_reasons.append(reason)
    follow_folder.click()
    app.processEvents()
    assert follow_folder.isChecked() is False
    assert dock.property("mobaMonitoringFollowEnabled") is False
    follow_folder.click()
    app.processEvents()
    assert follow_folder.isChecked() is True
    assert dock.property("mobaMonitoringFollowEnabled") is True
    assert refresh_reasons
    assert all(reason for reason in refresh_reasons)


def test_moba_monitoring_forces_trusted_noninteractive_ssh_without_mutating_plan(
    gui_window,
    monkeypatch,
) -> None:
    from PyQt6.QtCore import QProcess

    import remote_ops_workspace.terminal as terminal_module

    monkeypatch.setattr(terminal_module, "_is_native_windows", lambda: True)
    _app, window = gui_window
    _panel, dock = _open_moba_interaction_test_dock(
        window,
        name="monitoring-ssh-hardening",
    )
    stored_command = dock.state.monitoring_plan.command
    stored_command[:] = [
        "C:\\Windows\\System32\\OpenSSH\\ssh.exe",
        "-o",
        "StrictHostKeyChecking=ask",
        "-oBatchMode=no",
        "-o",
        "ConnectTimeout=30",
        "operator@example.invalid",
    ]
    original = list(stored_command)

    runtime = dock.monitoring_runtime_command()

    assert stored_command == original
    assert runtime.count("BatchMode=yes") == 1
    assert runtime.count("ConnectTimeout=5") == 1
    assert runtime.count("StrictHostKeyChecking=yes") == 1
    assert "StrictHostKeyChecking=ask" not in runtime
    assert "BatchMode=no" not in runtime
    assert "ControlMaster=no" in runtime
    socket_index = runtime.index("-S")
    assert runtime[socket_index : socket_index + 2] == ["-S", "none"]
    assert "ControlPersist=no" in runtime

    control = dock.monitoring_control_widgets["remote-monitoring"]
    monkeypatch.setattr(
        dock,
        "ensure_background_authentication_for_request",
        lambda: True,
    )
    control.setChecked(True)
    dock.monitoring_generation = 7
    dock.monitoring_active_generation = 7
    dock.monitoring_output_buffer[:] = b"Host key verification failed.\r\n"
    dock.handle_remote_monitoring_finished(255, QProcess.ExitStatus.NormalExit)
    assert "host key not trusted" in dock.property(
        "mobaRemoteMonitoringRuntimeMessage"
    )
    assert "verify it in the terminal" in dock.property(
        "mobaRemoteMonitoringRuntimeMessage"
    )

    dock.monitoring_generation = 8
    dock.monitoring_active_generation = 8
    dock.monitoring_output_buffer[:] = (
        b"Permission denied (publickey,keyboard-interactive,password).\r\n"
    )
    dock.handle_remote_monitoring_finished(255, QProcess.ExitStatus.NormalExit)
    assert "Check the background password" in dock.property(
        "mobaRemoteMonitoringRuntimeMessage"
    )


def test_moba_runtime_shutdown_invalidates_late_monitoring_results(
    gui_window,
) -> None:
    from PyQt6.QtCore import QProcess

    app, window = gui_window
    _panel_a, dock_a = _open_moba_interaction_test_dock(
        window,
        name="monitoring-session-a",
    )
    control = dock_a.monitoring_control_widgets["remote-monitoring"]
    control.setChecked(False)
    app.processEvents()
    paused_state = dock_a.property("mobaRemoteMonitoringRuntimeState")

    dock_a.handle_remote_monitoring_error(QProcess.ProcessError.Crashed)
    assert dock_a.property("mobaRemoteMonitoringRuntimeState") == paused_state

    _panel_b, dock_b = _open_moba_interaction_test_dock(
        window,
        name="monitoring-session-b",
    )
    assert window.moba_connected_dock is dock_b
    assert dock_a.runtime_shutting_down is True
    assert dock_a.monitoring_refresh_timer.isActive() is False
    assert dock_a.sftp_refresh_timeout.isActive() is False
    assert dock_a.apply_live_remote_monitoring_snapshot(
        dock_a.state.monitoring
    ) is False
    assert dock_b.state.profile_name == "monitoring-session-b"


def test_moba_sftp_supersedes_stale_path_results_and_opens_current_row(
    gui_window,
    monkeypatch,
) -> None:
    from PyQt6.QtCore import QProcess
    from PyQt6.QtWidgets import QInputDialog

    monkeypatch.setattr(
        QInputDialog,
        "getText",
        staticmethod(
            lambda *_args, **_kwargs: (_ for _ in ()).throw(
                AssertionError("automatic path refresh must not open an auth dialog")
            )
        ),
    )

    _app, window = gui_window
    _panel, dock = _open_moba_interaction_test_dock(
        window,
        name="sftp-path-generation",
    )
    selected_file = next(
        dock.file_table.topLevelItem(index)
        for index in range(dock.file_table.topLevelItemCount())
        if dock.file_table.topLevelItem(index).text(0) == "app.log"
    )
    assert dock.text_editor_remote_path_for_item(selected_file).endswith("/app.log")
    menu = dock.build_sftp_context_menu(selected_file)
    opened = []
    monkeypatch.setattr(dock, "open_sftp_context_item", opened.append)
    assert dock.navigate_moba_sftp_path("/new/path")
    assert dock.file_table.topLevelItemCount() == 0
    next(action for action in menu.actions() if action.text() == "Open").trigger()
    assert not opened
    menu.deleteLater()

    original_entries = dock.state.file_entries
    dock.sftp_refresh_output_buffer = bytearray(
        b"-rw-r--r-- 1 root root 5 Jan 1 00:00 stale.log\n"
    )
    dock.sftp_refresh_request_path = "/old/path"
    dock.sftp_refresh_active_generation = 1
    dock.sftp_refresh_generation = 2
    dock.handle_sftp_refresh_finished(
        0,
        QProcess.ExitStatus.NormalExit,
    )

    assert dock.state.file_entries == original_entries
    assert dock.state.remote_path != "/old/path"
    assert "superseded" in window.statusBar().currentMessage().lower()


def test_moba_profile_and_rail_context_menus_expose_workflows(gui_window) -> None:
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QLabel

    _app, window = gui_window
    moba_index = window.design_select.findData("mobaxterm")
    assert moba_index >= 0
    window.design_select.setCurrentIndex(moba_index)
    profile = Profile(
        name="context-profile",
        protocol="ssh",
        host="context.example.invalid",
    )
    window.store.save([profile])
    window.refresh_profiles()
    window.select_profile(profile.name)
    selected = window.profile_list.currentItem()
    assert selected is not None

    assert (
        window.profile_list.contextMenuPolicy()
        == Qt.ContextMenuPolicy.CustomContextMenu
    )
    profile_menu = window.build_profile_context_menu(selected)
    profile_actions = [
        action.text()
        for action in profile_menu.actions()
        if not action.isSeparator()
    ]
    profile_copy = " ".join(profile_actions).lower()
    for expected in ("connect", "preview", "edit", "remove", "refresh"):
        assert expected in profile_copy
    assert "sftp" in profile_copy or "files" in profile_copy

    rail_targets = [
        *window.moba_rail_buttons,
        *window.findChildren(QLabel, "mobaRailLabel"),
    ]
    assert rail_targets
    assert all(
        target.contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu
        for target in rail_targets
    )
    rail_menu = window.build_moba_rail_context_menu()
    rail_actions = {
        action.text()
        for action in rail_menu.actions()
        if not action.isSeparator()
    }
    assert {"Sessions", "Favorites", "Tools", "Macros"}.issubset(rail_actions)
    assert any("SFTP" in action for action in rail_actions)
    profile_menu.deleteLater()
    rail_menu.deleteLater()


def test_running_tab_close_is_immediate_and_cancels_pending_restart(gui_window) -> None:
    from PyQt6.QtCore import QProcess
    from PyQt6.QtTest import QTest

    from remote_ops_workspace.gui_lifecycle import ProcessStopPolicy
    from remote_ops_workspace.terminal import TerminalPanePlan

    _app, window = gui_window
    pane = window.new_terminal_pane(
        TerminalPanePlan(title="close-test", command=[], source="test")
    )
    process = _FakeProcess(pane)
    process.process_state = QProcess.ProcessState.Running
    process.finished.connect(pane.on_finished)
    pane.process = process
    pane._restart_after_stop = True
    index = window.add_workspace_tab(pane, "close-test", role="terminal")
    window.CLOSE_STOP_POLICY = ProcessStopPolicy(
        terminate_timeout_ms=10,
        kill_timeout_ms=0,
    )
    window.confirm_stop_processes = lambda *_args: True

    window.close_tab(index)

    assert window.tabs.indexOf(pane) == -1
    assert pane in window._closing_tab_widgets
    assert pane.property("terminalClosing") is True
    assert pane._restart_after_stop is False
    assert process.terminated is True
    deadline = time.monotonic() + 0.5
    while not process.killed and time.monotonic() < deadline:
        QTest.qWait(10)
    assert process.killed is True
    assert pane not in window._closing_tab_widgets
    assert process.process_state == QProcess.ProcessState.NotRunning


def test_force_finish_closing_tab_closes_stubborn_transport(gui_window, monkeypatch) -> None:
    from types import SimpleNamespace

    from PyQt6.QtCore import QProcess
    from PyQt6.QtWidgets import QWidget

    _app, window = gui_window

    class _StubbornProcess:
        def __init__(self, *, closeable: bool) -> None:
            self.process_state = QProcess.ProcessState.Running
            self.killed = False
            self.closed = False
            if not closeable:
                self.close = "not-callable"

        def state(self):
            return self.process_state

        def kill(self) -> None:
            self.killed = True

        def close_transport(self) -> None:
            self.closed = True
            self.process_state = QProcess.ProcessState.NotRunning

    stubborn_process = _StubbornProcess(closeable=True)
    stubborn_process.close = stubborn_process.close_transport
    no_close_process = _StubbornProcess(closeable=False)
    no_close_process.kill = lambda: setattr(
        no_close_process,
        "process_state",
        QProcess.ProcessState.NotRunning,
    )
    stubborn_pane = SimpleNamespace(
        is_running=lambda: stubborn_process.state() == QProcess.ProcessState.Running,
        process=stubborn_process,
    )
    no_close_pane = SimpleNamespace(
        is_running=lambda: no_close_process.state() == QProcess.ProcessState.Running,
        process=no_close_process,
    )
    stopped_pane = SimpleNamespace(is_running=lambda: False)
    widget = QWidget()
    window._closing_tab_widgets = [widget]
    monkeypatch.setattr(
        window,
        "terminal_panes_in",
        lambda candidate: (
            [stubborn_pane, no_close_pane, stopped_pane]
            if candidate is widget
            else []
        ),
    )

    window.force_finish_closing_tab(QWidget())
    window.force_finish_closing_tab(widget)

    assert stubborn_process.killed is True
    assert stubborn_process.closed is True
    assert no_close_process.process_state == QProcess.ProcessState.NotRunning
    assert widget not in window._closing_tab_widgets


def test_main_window_close_closes_custom_terminal_transport(gui_window) -> None:
    from PyQt6.QtCore import QProcess
    from PyQt6.QtGui import QCloseEvent

    from remote_ops_workspace.terminal import TerminalPanePlan

    _app, window = gui_window
    pane = window.new_terminal_pane(
        TerminalPanePlan(title="window-close-test", command=[], source="test")
    )
    process = _install_fake_terminal_process(pane)
    process.process_state = QProcess.ProcessState.Running
    window.add_workspace_tab(pane, "window-close-test", role="terminal")
    window.confirm_stop_processes = lambda *_args: True

    event = QCloseEvent()
    window.closeEvent(event)

    assert event.isAccepted()
    assert process.killed is True
    assert process.closed is True


def test_terminal_status_ignores_deleted_tabs_from_late_process_signal(gui_window) -> None:
    _app, window = gui_window

    class DeletedTabs:
        def count(self) -> int:
            raise RuntimeError("wrapped C/C++ object of type ResponsiveWorkspaceTabs has been deleted")

    original_tabs = window.tabs
    window.tabs = DeletedTabs()
    try:
        assert window.all_terminal_panes() == []
        window.update_session_status()
    finally:
        window.tabs = original_tabs


def test_terminal_start_error_refreshes_window_status(gui_window, monkeypatch, tmp_path) -> None:
    from PyQt6.QtTest import QTest

    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = gui_window
    callbacks: list[None] = []

    def record_status_refresh() -> None:
        callbacks.append(None)

    monkeypatch.setattr(window, "update_session_status", record_status_refresh)
    pane = window.new_terminal_pane(
        TerminalPanePlan(
            title="missing-command",
            command=[str(tmp_path / "command-that-does-not-exist")],
            source="test",
        )
    )

    try:
        deadline = time.monotonic() + 1.0
        while not callbacks and time.monotonic() < deadline:
            app.processEvents()
            QTest.qWait(10)
        assert callbacks
    finally:
        if pane.is_running():
            pane.process.kill()
            pane.process.waitForFinished(1_000)


def test_moba_sftp_dock_routes_supported_actions_and_disables_stubs(gui_window) -> None:
    from remote_ops_workspace.moba_connected import RemoteFileEntry
    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = gui_window
    moba_index = window.design_select.findData("mobaxterm")
    assert moba_index >= 0
    window.design_select.setCurrentIndex(moba_index)
    profile = Profile(
        name="sftp-actions",
        protocol="ssh",
        host="example.invalid",
        username="operator",
    )
    window.store.save([profile])
    window.refresh_profiles()
    panel = window.open_moba_connected_session_tab(
        profile,
        TerminalPanePlan(title=profile.name, command=[], source="test"),
        remote_path="/var/log",
    )
    dock = window.moba_connected_dock
    assert dock is not None

    assert dock.sftp_action_buttons["new-folder"].isEnabled()
    for action_key in {"new-file", "delete", "ascii-mode", "split-view"}:
        button = dock.sftp_action_buttons[action_key]
        assert button.isEnabled() is False
        assert button.property("mobaSftpActionOperational") is False

    dock.path.setText("/var/log")
    dock.path.returnPressed.emit()
    assert dock.active_remote_path == "/var/log"
    dock.sftp_action_buttons["parent-folder"].click()
    assert dock.active_remote_path == "/var"
    assert dock.path.text() == "/var"
    dock.apply_live_sftp_entries(
        (RemoteFileEntry("app.log", "file", 64, "Jun 06 12:00"),),
        request_path="/var",
        plan=dock.state.sftp_list_plan,
    )

    selected_file = next(
        dock.file_table.topLevelItem(index)
        for index in range(dock.file_table.topLevelItemCount())
        if dock.file_table.topLevelItem(index).text(0) == "app.log"
    )
    dock.file_table.setCurrentItem(selected_file)
    app.processEvents()
    assert dock.sftp_action_buttons["download"].isEnabled() is True

    calls: list[str] = []
    dock.open_moba_sftp_transfer_workflow = lambda action_key: calls.append(action_key) or True
    dock.sftp_action_buttons["download"].click()
    panel.terminal_pane.restart = lambda *_args: calls.append("connect")
    dock.sftp_action_buttons["connect"].click()
    dock.sftp_action_buttons["terminal"].click()
    app.processEvents()

    assert calls == ["download", "connect"]
    assert panel.terminal_pane.output.property("mobaTerminalFocusRequested") is True


@pytest.fixture
def gui_window(monkeypatch, tmp_path):
    if "QT_QPA_PLATFORM" not in os.environ:
        monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("ROW_HOME", str(tmp_path / "row-home"))
    pytest.importorskip("PyQt6")
    from PyQt6.QtCore import QCoreApplication

    from remote_ops_workspace.gui import create_main_window

    app, window = create_main_window(
        ["gui-dialog-hardening"],
        show=False,
        preview_samples=True,
    )
    window.resize(800, 600)
    window.move(0, 0)
    window.show()
    app.processEvents()
    yield app, window
    # A second event-loop pump after close can deliver a queued PyQt slot to a
    # teardown object on macOS/Python 3.15 and abort the interpreter.
    window.close()
    QCoreApplication.removePostedEvents(None)
    window.deleteLater()


def test_dynamic_dialog_labels_are_plain_text_and_frames_stay_on_parent_screen(gui_window) -> None:
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QDialogButtonBox, QFrame, QLabel

    app, window = gui_window
    profile = Profile(
        name="literal <b>profile</b>",
        protocol="sftp",
        host="example.invalid",
        username="operator",
    )
    result = ProfileImportResult(source_format="row", profiles=[profile])
    dialogs = [
        window.create_profile_import_preview_dialog("C:/<b>literal</b>/profiles.json", result),
        window.create_transfer_queue_dialog(profile),
        window.create_workflow_dialog(
            "<b>literal title</b>",
            "<i>literal subtitle</i>",
            [("workflow", "ready", "literal")],
            "detail",
        ),
    ]

    for dialog in dialogs:
        dialog.show()
        app.processEvents()
        app.processEvents()
        available = dialog.screen().availableGeometry()
        assert available.contains(dialog.frameGeometry())

    import_source = dialogs[0].findChild(QLabel, "profileImportSource")
    transfer_subtitle = dialogs[1].findChild(QLabel, "workflowSubtitle")
    workflow_title = dialogs[2].findChild(QLabel, "workflowTitle")
    workflow_subtitle = dialogs[2].findChild(QLabel, "workflowSubtitle")
    assert import_source.textFormat() == Qt.TextFormat.PlainText
    assert "<b>literal</b>" in import_source.text()
    assert transfer_subtitle.textFormat() == Qt.TextFormat.PlainText
    assert "<b>profile</b>" in transfer_subtitle.text()
    assert workflow_title.textFormat() == Qt.TextFormat.PlainText
    assert workflow_title.text() == "<b>literal title</b>"
    assert workflow_subtitle.textFormat() == Qt.TextFormat.PlainText
    assert workflow_subtitle.text() == "<i>literal subtitle</i>"

    assert dialogs[0].findChild(QDialogButtonBox, "profileImportDialogButtons").isVisible()
    assert dialogs[1].findChild(QDialogButtonBox, "transferQueueDialogButtons").isVisible()
    assert dialogs[2].findChild(QFrame, "workflowFooter").isVisible()
    for dialog in dialogs:
        dialog.close()


def test_native_toolbar_never_elides_labels_when_the_toolbar_is_compact(gui_window) -> None:
    from PyQt6.QtCore import Qt

    app, window = gui_window
    window.set_design_preset("native")
    window.resize(760, 600)
    app.processEvents()

    assert window.current_design_id() == "native"
    assert window.main_toolbar.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
    assert all(
        button.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
        and button.width() >= 44
        and button.accessibleName() == button.text()
        and button.toolTip()
        for button in window.main_toolbar_buttons
    )

    window.resize(1920, 600)
    app.processEvents()

    assert window.main_toolbar.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextUnderIcon
    assert all(
        button.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextUnderIcon
        and button.width() >= button.sizeHint().width()
        for button in window.main_toolbar_buttons
    )


def test_compact_native_layout_controls_remain_readable_and_accessible(
    gui_window,
) -> None:
    from PyQt6.QtCore import Qt

    app, window = gui_window
    window.set_design_preset("native")
    window.resize(1024, 768)
    app.processEvents()

    assert window.search_input.width() >= 132
    assert window.search_input.minimumWidth() >= 132
    assert window.find_button.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
    assert window.find_button.accessibleName() == window.find_button.text()
    assert window.find_button.toolTip()
    assert all(
        button.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
        and button.accessibleName() == button.text()
        and button.toolTip()
        for button in window.layout_toolbar_buttons
    )


@pytest.mark.parametrize("width", (760, 1213))
def test_native_toolbar_geometry_is_restored_after_preset_changes(gui_window, width: int) -> None:
    app, window = gui_window
    window.set_design_preset("native")
    window.resize(width, 600)
    app.processEvents()
    controls = (
        window.layout_select, window.design_select, window.search_input,
        window.find_button, *window.layout_toolbar_buttons,
    )
    initial_toolbar_height = window.layout_toolbar.height()
    initial_heights = [control.height() for control in controls]
    assert window.search_input.height() == window.search_input.sizeHint().height()
    for preset in ("mobaxterm", "mremoteng", "termius", "securecrt", "remmina"):
        window.set_design_preset(preset)
        app.processEvents()
        window.set_design_preset("native")
        app.processEvents()
        assert window.layout_toolbar.height() == initial_toolbar_height
        assert [control.height() for control in controls] == initial_heights
        assert window.layout_label.isVisibleTo(window) == (width == 1213)
        assert window.view_label.isVisibleTo(window) == (width == 1213)
        assert window.layout_select.accessibleName() == "Layout"
        assert window.design_select.accessibleName() == "View"
        for control in controls:
            assert control.isVisibleTo(window)
            assert window.layout_toolbar.rect().contains(control.geometry())


def test_sidebar_mouse_resize_survives_chrome_and_preset_refresh(gui_window) -> None:
    app, window = gui_window
    window.set_design_preset("native")
    window.resize(1180, 720)
    app.processEvents()

    window.root_splitter.moveSplitter(360, 1)
    app.processEvents()
    dragged_width = window.root_splitter.sizes()[0]

    assert dragged_width >= 350
    assert window.root_splitter.handleWidth() >= 8
    assert window.root_splitter.property("userResizableSidebar") is True
    assert window.root_splitter.property("rememberedSidebarWidth") == dragged_width

    window.configure_product_connected_chrome()
    app.processEvents()
    assert abs(window.root_splitter.sizes()[0] - dragged_width) <= 2

    window.set_design_preset("mobaxterm")
    window.set_design_preset("native")
    app.processEvents()
    assert abs(window.root_splitter.sizes()[0] - dragged_width) <= 2
    assert window.profile_list.indentation() <= 15


def test_moba_session_tab_width_is_mouse_resizable_and_preserved(gui_window) -> None:
    from PyQt6.QtCore import QPoint, Qt
    from PyQt6.QtTest import QTest

    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = gui_window
    window.set_design_preset("mobaxterm")
    window.resize(1280, 760)
    app.processEvents()

    pane = window.new_terminal_pane(
        TerminalPanePlan(title="resizable-tab", command=[], source="test"),
        autostart=False,
    )
    index = window.add_workspace_tab(pane, "resizable-tab", role="terminal")
    window.apply_moba_tab_chrome(
        index,
        key="inactive-session",
        icon_key="ssh",
        tooltip="Resizable tab",
        closeable=True,
    )
    app.processEvents()

    tab_bar = window.moba_tab_bar
    before = tab_bar.tabRect(index)
    assert before.width() > 0
    assert tab_bar.property("mobaTabWidthsUserResizable") is True

    handle = QPoint(before.right(), before.center().y())
    QTest.mousePress(tab_bar, Qt.MouseButton.LeftButton, pos=handle)
    QTest.mouseMove(tab_bar, QPoint(handle.x() + 48, handle.y()))
    QTest.mouseRelease(
        tab_bar,
        Qt.MouseButton.LeftButton,
        pos=QPoint(handle.x() + 48, handle.y()),
    )
    app.processEvents()

    resized = tab_bar.tabData(index)
    assert isinstance(resized, dict)
    assert resized["moba_user_width"] is True
    assert resized["moba_width"] > before.width()
    width = int(resized["moba_width"])
    assert tab_bar.tabRect(index).width() == width

    left_handle = tab_bar.tabRect(index).left()
    left_handle_y = tab_bar.tabRect(index).center().y()
    QTest.mousePress(
        tab_bar,
        Qt.MouseButton.LeftButton,
        pos=QPoint(left_handle, left_handle_y),
    )
    QTest.mouseMove(
        tab_bar,
        QPoint(left_handle - 24, left_handle_y),
    )
    QTest.mouseRelease(
        tab_bar,
        Qt.MouseButton.LeftButton,
        pos=QPoint(left_handle - 24, left_handle_y),
    )
    app.processEvents()

    resized_from_left = tab_bar.tabData(index)
    assert isinstance(resized_from_left, dict)
    assert resized_from_left["moba_width"] > width
    width = int(resized_from_left["moba_width"])
    assert tab_bar.tabRect(index).width() == width

    window.apply_moba_tab_chrome(
        index,
        key="active-session",
        icon_key="ssh",
        tooltip="Resizable tab",
        closeable=True,
    )
    app.processEvents()
    refreshed = tab_bar.tabData(index)
    assert isinstance(refreshed, dict)
    assert refreshed["moba_width"] == width
    assert refreshed["moba_user_width"] is True

    new_session_index = window.find_tab_by_role("new-session")
    assert new_session_index >= 0
    assert tab_bar.tabData(new_session_index)["moba_width"] == 32

    window.tabs.removeTab(index)
    pane.deleteLater()


class _Signal:
    def __init__(self) -> None:
        self.callbacks = []

    def connect(self, callback) -> None:
        self.callbacks.append(callback)

    def emit(self, *args) -> None:
        for callback in tuple(self.callbacks):
            callback(*args)


@dataclass
class _FakeProcessOptions:
    fail_to_start: bool = False


class _FakeProcess:
    def __init__(self, parent, *, options: _FakeProcessOptions | None = None) -> None:
        from PyQt6.QtCore import QProcess

        self.parent = parent
        self.options = options or _FakeProcessOptions()
        self.readyReadStandardOutput = _Signal()
        self.readyReadStandardError = _Signal()
        self.started = _Signal()
        self.finished = _Signal()
        self.errorOccurred = _Signal()
        self.process_state = QProcess.ProcessState.NotRunning
        self.program = ""
        self.arguments = []
        self.start_calls = 0
        self.written = b""
        self.stdout = b""
        self.stderr = b""
        self.terminated = False
        self.killed = False
        self.closed = False
        self.deleted = False
        self.properties = {}

    def setProgram(self, program: str) -> None:
        self.program = program

    def setArguments(self, arguments: list[str]) -> None:
        self.arguments = arguments

    def start(self) -> None:
        from PyQt6.QtCore import QProcess

        self.start_calls += 1
        if self.options.fail_to_start:
            self.process_state = QProcess.ProcessState.NotRunning
            self.errorOccurred.emit(QProcess.ProcessError.FailedToStart)
            return
        self.process_state = QProcess.ProcessState.Running
        self.started.emit()

    def state(self):
        return self.process_state

    def write(self, data: bytes) -> int:
        self.written += data
        return len(data)

    def closeWriteChannel(self) -> None:
        return None

    def readAllStandardOutput(self) -> bytes:
        output = self.stdout
        self.stdout = b""
        return output

    def readAllStandardError(self) -> bytes:
        output = self.stderr
        self.stderr = b""
        return output

    def errorString(self) -> str:
        return "controlled start failure"

    def setProperty(self, name: str, value) -> None:
        self.properties[name] = value

    def property(self, name: str):
        return self.properties.get(name)

    def terminate(self) -> None:
        self.terminated = True

    def kill(self) -> None:
        from PyQt6.QtCore import QProcess

        self.killed = True
        self.process_state = QProcess.ProcessState.NotRunning
        self.finished.emit(-1, QProcess.ExitStatus.CrashExit)

    def close(self) -> None:
        from PyQt6.QtCore import QProcess

        self.closed = True
        self.process_state = QProcess.ProcessState.NotRunning

    def finish(self, exit_code: int = 0) -> None:
        from PyQt6.QtCore import QProcess

        self.process_state = QProcess.ProcessState.NotRunning
        status = QProcess.ExitStatus.NormalExit if exit_code == 0 else QProcess.ExitStatus.CrashExit
        self.finished.emit(exit_code, status)

    def deleteLater(self) -> None:
        self.deleted = True


class _ShortWriteProcess(_FakeProcess):
    def write(self, data: bytes) -> int:
        accepted = data[:1]
        self.written += accepted
        return len(accepted)


class _FakePtyProcess(_FakeProcess):
    is_pty = True


def _install_fake_terminal_process(
    pane,
    *,
    options: _FakeProcessOptions | None = None,
) -> _FakeProcess:
    pane.process.deleteLater()
    process = _FakeProcess(pane, options=options)
    process.readyReadStandardOutput.connect(pane.read_stdout)
    process.readyReadStandardError.connect(pane.read_stderr)
    process.started.connect(pane.on_started)
    process.finished.connect(pane.on_finished)
    process.errorOccurred.connect(pane.on_error)
    pane.process = process
    pane.update_process_actions()
    return process


@pytest.mark.parametrize(
    ("name", "accepted", "result", "shared"),
    [
        ("nightly build's output", True, "success", False),
        ("nightly build's output", True, "success", True),
        ("nightly build's output", True, "server-error", False),
        ("nightly build's output", True, "close-preview", False),
        ("nightly build's output", True, "changed-profile", False),
        ("nightly build's output", True, "changed-folder", False),
        ("scratch", False, "no-preview", False),
        (" ", True, "no-preview", False),
        ("..", True, "no-preview", False),
        ("elsewhere/subfolder", True, "no-preview", False),
        (r"elsewhere\subfolder", True, "no-preview", False),
        ("two\u2028lines", True, "no-preview", False),
    ],
)
def test_moba_new_folder_uses_reviewed_queue_and_refreshes_only_after_success(
    gui_window, monkeypatch, name, accepted, result, shared,
) -> None:
    from PyQt6.QtWidgets import QInputDialog

    from remote_ops_workspace import gui_connected
    from remote_ops_workspace.terminal import TerminalPanePlan

    _app, window = gui_window
    window.design_select.setCurrentIndex(window.design_select.findData("mobaxterm"))
    profile = Profile(name="create-folder", protocol="ssh", host="example.invalid", username="operator")
    window.store.save([profile])
    window.refresh_profiles()
    window.open_moba_connected_session_tab(
        profile, TerminalPanePlan(title=profile.name, command=[], source="test"),
        remote_path="/team releases",
    )
    dock = window.moba_connected_dock
    assert dock is not None
    refreshed = []
    shared_connections = []
    processes = []
    factory = window.create_transfer_queue_dialog
    target = f"/team releases/{name}"

    def process_factory(parent):
        process = _FakeProcess(parent)
        processes.append(process)
        return process

    def share_command(command, socket, *, master):
        shared_connections.append((socket, master))
        return command

    def create_dialog(profile, **options):
        assert result != "no-preview"
        dialog = factory(profile, process_factory=process_factory, **options)

        def run_dialog():
            assert not processes
            assert dialog.queue_plan().items[0].remote_path == target
            batch = dialog.queue_plan().batch_input()
            assert batch.startswith("mkdir ")
            assert batch in dialog.preview.toPlainText()
            if result == "close-preview":
                return 0
            if result == "changed-profile":
                monkeypatch.setattr(dock, "profile_for_sftp_action", lambda: None)
            dialog.run_queue()
            assert refreshed == []
            if result == "changed-profile":
                assert processes == []
                assert "connected SSH profile changed" in dialog.preview.toPlainText()
                return 0
            process = processes[0]
            assert process.written == batch.encode("utf-8")
            assert "BatchMode=yes" in process.arguments
            assert "StrictHostKeyChecking=yes" in process.arguments
            if result == "changed-folder":
                dock.active_remote_path = "/elsewhere"
            process.finish(1 if result == "server-error" else 0)
            assert not dialog.queue_is_active()
            return 0

        monkeypatch.setattr(dialog, "exec", run_dialog)
        return dialog

    monkeypatch.setattr(QInputDialog, "getText", lambda *_args: (name, accepted))
    monkeypatch.setattr(dock, "request_sftp_refresh", lambda *, reason: refreshed.append(reason))
    monkeypatch.setattr(dock, "shared_ssh_control_path", lambda: "/run/private/ssh.sock" if shared else "")
    monkeypatch.setattr(gui_connected, "ssh_command_with_control_path", share_command)
    monkeypatch.setattr(window, "create_transfer_queue_dialog", create_dialog)
    assert dock.sftp_action_buttons["new-folder"].isEnabled()
    dock.show_moba_sftp_toolbar_action("new-folder")

    assert refreshed == (["new-folder"] if result == "success" else [])
    assert shared_connections == ([("/run/private/ssh.sock", False)] if shared else [])
    if result == "no-preview" and accepted:
        assert "Enter a single remote folder name" in window.log.toPlainText()

    monkeypatch.setattr(dock, "profile_for_sftp_action", lambda: None)
    dock.update_sftp_action_states()
    assert not dock.sftp_action_buttons["new-folder"].isEnabled()
    assert not dock.open_moba_sftp_new_folder_workflow()


def test_transfer_queue_owns_process_lifecycle_until_completion_and_cancel(gui_window) -> None:
    from PyQt6.QtGui import QCloseEvent
    from PyQt6.QtWidgets import QDialogButtonBox

    _app, window = gui_window
    profile = Profile(name="queue", protocol="sftp", host="example.invalid", username="operator")
    processes: list[_FakeProcess] = []

    def process_factory(parent):
        process = _FakeProcess(parent)
        processes.append(process)
        return process

    dialog = window.create_transfer_queue_dialog(profile, process_factory=process_factory)
    dialog.operations.setPlainText("get /remote/file ./local-file")
    dialog.run_queue()
    process = processes[-1]
    process.stdout = b"<b>literal stdout</b>"
    process.stderr = b"<i>literal stderr</i>"
    process.readyReadStandardOutput.emit()
    process.readyReadStandardError.emit()
    assert "<b>literal stdout</b>" in dialog.preview.toPlainText()
    assert "<i>literal stderr</i>" in dialog.preview.toPlainText()
    assert dialog.queue_is_active()
    assert not dialog.operations.isEnabled()
    assert not dialog.buttons.button(QDialogButtonBox.StandardButton.Ok).isEnabled()
    assert not dialog.buttons.button(QDialogButtonBox.StandardButton.Cancel).isEnabled()
    assert dialog.cancel_queue_button.isEnabled()

    dialog.accept()
    dialog.reject()
    assert dialog.result() == 0
    active_close = QCloseEvent()
    dialog.closeEvent(active_close)
    assert not active_close.isAccepted()
    process.finish(0)
    assert not dialog.queue_is_active()
    assert dialog.operations.isEnabled()
    assert dialog.run_button.isEnabled()
    assert "queue completed" in dialog.preview.toPlainText()
    assert process.deleted
    inactive_close = QCloseEvent()
    dialog.closeEvent(inactive_close)
    assert inactive_close.isAccepted()

    dialog.operations.setPlainText("get /remote/file ./local-file")
    dialog.run_queue()
    process = processes[-1]
    dialog.cancel_queue()
    assert process.terminated
    assert dialog.queue_is_active()
    assert not dialog.cancel_queue_button.isEnabled()
    dialog.kill_cancelled_queue_process()
    assert process.killed
    assert not dialog.queue_is_active()
    assert "queue cancelled" in dialog.preview.toPlainText()


def test_transfer_queue_failed_to_start_resets_all_controls(gui_window) -> None:
    _app, window = gui_window
    profile = Profile(name="queue", protocol="sftp", host="example.invalid", username="operator")

    def process_factory(parent):
        return _FakeProcess(parent, options=_FakeProcessOptions(fail_to_start=True))

    dialog = window.create_transfer_queue_dialog(profile, process_factory=process_factory)
    dialog.operations.setPlainText("get /remote/file ./local-file")
    dialog.run_queue()

    assert not dialog.queue_is_active()
    assert dialog.operations.isEnabled()
    assert dialog.run_button.isEnabled()
    assert not dialog.cancel_queue_button.isEnabled()
    assert "controlled start failure" in dialog.preview.toPlainText()
    assert "queue stopped after failure" in dialog.preview.toPlainText()


def test_activity_log_append_preserves_markup_like_text_literally(gui_window) -> None:
    _app, window = gui_window
    window.log.append("profile <b>literal</b> & remote")
    assert "profile <b>literal</b> & remote" in window.log.toPlainText()


def test_activity_log_keeps_the_most_recent_blocks(gui_window) -> None:
    _app, window = gui_window
    limit = window.ACTIVITY_LOG_BLOCK_LIMIT
    window.log.setPlainText("\n".join(f"activity {index}" for index in range(limit)))
    window.log.append("first new line\nrecent <b>literal</b>")

    lines = window.log.toPlainText().splitlines()
    assert len(lines) == limit
    assert lines[0] == "activity 2"
    assert lines[-2:] == ["first new line", "recent <b>literal</b>"]


def test_tab_tooltip_preserves_raw_text_but_escapes_qt_rich_text(gui_window) -> None:
    from PyQt6.QtWidgets import QWidget

    _app, window = gui_window
    widget = QWidget()
    index = window.add_workspace_tab(widget, "profile <b>literal</b> & remote")

    assert widget.property("tabTooltipBaseText") == "profile <b>literal</b> & remote"
    assert widget.property("tabTooltipPlainText") == (
        "profile <b>literal</b> & remote: running"
    )
    assert window.tabs.tabToolTip(index) == (
        "<qt>profile &lt;b&gt;literal&lt;/b&gt; &amp; remote: running</qt>"
    )


def test_terminal_remote_cursor_overlay_tracks_grid_position_and_visibility(
    gui_window,
) -> None:
    from PyQt6.QtCore import QProcess

    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = gui_window
    pane = window.new_terminal_pane(
        TerminalPanePlan(title="cursor-proof", command=[], source="test")
    )
    process = _install_fake_terminal_process(pane)
    process.process_state = QProcess.ProcessState.Running

    pane.append_process_text("\x1b[?1049h\x1b[2Jvim\x1b[4;7H")
    app.processEvents()

    assert pane.output.property("terminalRemoteCursorRow") == 3
    assert pane.output.property("terminalRemoteCursorColumn") == 6
    assert pane.output.property("terminalRemoteCursorTrailingCells") == 6
    assert pane.output.property("terminalRemoteCursorVisible") is True

    pane.append_process_text("\x1b[?25l")
    assert pane.output.property("terminalRemoteCursorVisible") is False
    pane.append_process_text("\x1b[?25h")
    assert pane.output.property("terminalRemoteCursorVisible") is True


def test_closing_active_tab_uses_prepaint_guard_before_successor_is_exposed(
    gui_window,
) -> None:
    from PyQt6.QtWidgets import QWidget

    app, window = gui_window
    first = window.add_workspace_tab(QWidget(), "first", role="session")
    second = window.add_workspace_tab(QWidget(), "second", role="session")
    app.processEvents()
    window.tabs.setCurrentIndex(second)
    app.processEvents()

    window.close_tab(second)

    assert window.tabs.property("terminalActiveTabClosePrepaintGuarded") is True
    assert window.tabs.updatesEnabled() is False
    assert window.tabs.currentIndex() == first
    app.processEvents()
    assert window.tabs.updatesEnabled() is True
