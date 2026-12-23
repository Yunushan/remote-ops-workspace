from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from remote_ops_workspace import terminal
from remote_ops_workspace.terminal import TerminalPanePlan


def _closure_value(function, name: str):
    index = function.__code__.co_freevars.index(name)
    closure = function.__closure__
    assert closure is not None
    return closure[index].cell_contents


def _set_closure_value(monkeypatch, function, name: str, value) -> None:
    index = function.__code__.co_freevars.index(name)
    closure = function.__closure__
    assert closure is not None
    monkeypatch.setattr(closure[index], "cell_contents", value)


@pytest.fixture
def gui_window(monkeypatch, tmp_path):
    if "QT_QPA_PLATFORM" not in os.environ:
        monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("ROW_HOME", str(tmp_path / "row-home"))
    pytest.importorskip("PyQt6")
    from remote_ops_workspace.gui import create_main_window

    app, window = create_main_window(
        ["gui-terminal-io-edges"],
        show=False,
        preview_samples=False,
    )
    window.resize(1024, 720)
    window.show()
    app.processEvents()
    yield app, window
    window.close()
    app.processEvents()


def _new_pane(window):
    return window.new_terminal_pane(
        TerminalPanePlan(
            title="terminal-io-edge",
            command=["ssh", "edge.example.invalid"],
            source="test",
            notes=["controlled test note"],
        ),
        autostart=False,
    )


def test_guarded_tab_change_restores_paint_before_flushing_output(gui_window, monkeypatch):
    app, window = gui_window
    pane = _new_pane(window)
    window.add_workspace_tab(pane, "Recovery", select=False, role="terminal")
    app.processEvents()
    index = window.tabs.indexOf(pane)
    window.prepare_tab_transition(index)
    pane.append_text("recovery-marker\n")
    assert "recovery-marker" not in pane.output.toPlainText()

    monkeypatch.setattr(window, "moba_tab_guard", True)
    window.tabs.setCurrentIndex(index)
    assert window.tabs.currentWidget() is pane
    assert "recovery-marker" in pane.output.toPlainText()
    assert pane.output.updatesEnabled()
    assert pane.output.viewport().updatesEnabled()
    assert not pane.output.property("terminalTabPaintFrozen")


def test_overlapping_tab_guards_only_freeze_each_pane_once(gui_window, monkeypatch):
    app, window = gui_window
    pane = _new_pane(window)
    window.add_workspace_tab(pane, "Existing", role="terminal")
    app.processEvents()
    calls = []
    original = pane.output.setUpdatesEnabled

    def record(enabled):
        calls.append(enabled)
        original(enabled)

    monkeypatch.setattr(pane.output, "setUpdatesEnabled", record)
    window.set_terminal_tab_paint_frozen(True)
    added = _new_pane(window)
    window.add_workspace_tab(added, "Added", select=False, role="terminal")
    window.set_terminal_tab_paint_frozen(True)
    assert added.output.property("terminalTabPaintFrozen")
    assert calls == [False]
    window.set_terminal_tab_paint_frozen(False)
    assert added.output.updatesEnabled() and pane.output.updatesEnabled()


@pytest.mark.parametrize(("platform", "program", "source", "fallback"), [
    ("win32", "python.exe", "test", "terminalWindowsConsoleSuppressed"),
    ("win32", "ssh.exe", "ssh", "terminalOpenSshPipeFallback"),
    ("win32", "powershell.exe", "shell", "terminalLineInputFallback"),
    ("darwin", "ssh", "ssh", None),
    ("linux", "python", "test", None),
])
def test_pipe_pane_renders_restored_primary_cursor(gui_window, monkeypatch, platform, program, source, fallback) -> None:
    from PyQt6.QtCore import QProcess

    from remote_ops_workspace import gui_processes, windows_conpty

    _app, window = gui_window
    monkeypatch.setattr(gui_processes.sys, "platform", platform)
    monkeypatch.setattr(windows_conpty, "conpty_support", lambda: SimpleNamespace(supported=False, reason="test"))
    pane = window.new_terminal_pane(TerminalPanePlan("pipe", [program], source), autostart=False)
    if fallback:
        assert pane.process.property(fallback) is True
    else:
        assert isinstance(pane.process, QProcess)
    assert not pane.terminal_emulator.primary_reflow
    pane.terminal_emulator.set_screen_size(40, 10)
    pane.append_process_text("\x1b[3;4H\x1b7\x1b[8;12H.\x1b8\x1b[6n!")
    assert pane.output.property("terminalLastEmulatorResponse") == b"\x1b[3;4R"
    assert pane.output.toPlainText().split("\n") == ["", "", "   !", "", "", "", "", " " * 11 + "."]
    assert pane.output.property("terminalRemoteCursorRow") == 2
    assert pane.output.property("terminalRemoteCursorColumn") == 4


def test_unicode_terminal_append_selection_and_grid_cursor(gui_window) -> None:
    from PyQt6.QtGui import QTextCursor

    _app, window = gui_window
    pane = _new_pane(window)
    pane.append_process_text("😀\r\ne\u0301界")
    cursor = pane.output.textCursor()
    cursor.setPosition(5)
    cursor.setPosition(6, QTextCursor.MoveMode.KeepAnchor)
    pane.output.setTextCursor(cursor)
    assert cursor.selectedText() == "界"

    pane.append_process_text("X")
    assert pane.output.toPlainText() == "😀\ne\u0301界X"
    assert pane.output.textCursor().selectedText() == "界"
    assert pane.output.property("terminalSelectionPreservedOnOutput") is True
    assert pane.output.property("terminalRemoteCursorDocumentPosition") == 7

    pane.append_process_text("\x1b[3G")
    assert pane.output.property("terminalRemoteCursorColumn") == 2
    assert pane.output.property("terminalRemoteCursorDocumentPosition") == 5
    assert pane.output.property("terminalRemoteCursorTrailingCells") == 1

    pane.append_process_text("Z")
    assert pane.output.toPlainText() == "😀\ne\u0301 ZX"
    assert pane.output.textCursor().hasSelection() is False


def test_alternate_screen_changes_only_dirty_rows_and_keeps_the_shell(gui_window) -> None:
    from PyQt6.QtGui import QTextCursor

    _app, window = gui_window
    pane = _new_pane(window)
    pane.terminal_emulator.set_screen_size(40, 5)
    pane.append_process_text("shell\x1b[?1049h\x1b[1;1H😀keep\x1b[2;1H\x1b[31mrow\x1b[3;1H\x1b[0mtail")
    document = pane.output.document()
    first = document.findBlockByNumber(0)
    middle = document.findBlockByNumber(1)
    last = document.findBlockByNumber(2)
    first.setUserState(17)
    last.setUserState(23)
    cursor = QTextCursor(last)
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
    pane.output.setTextCursor(cursor)
    changes: list[tuple[int, int, int]] = []
    document.contentsChange.connect(lambda *geometry: changes.append(geometry))

    pane.append_process_text("\x1b[2;1H\x1b[32mrow")
    assert changes == [(middle.position(), 3, 3)]
    assert middle.begin().fragment().charFormat().foreground().color().name() == "#0dbc79"
    changes.clear()
    pane.append_process_text("\x1b[2;1H\x1b[6 q\x1b[?25l")
    assert changes == []
    assert pane.output.property("terminalRemoteCursorRow") == 1
    assert pane.output.property("terminalRemoteCursorVisible") is False

    pane.append_process_text("\x1b[2;1H\x1b[0m\x1b[2K界e\u0301x")
    assert changes == [(middle.position(), 3, 4)]
    assert pane.output.toPlainText() == "😀keep\n界e\u0301x\ntail\n\n"
    assert (first.userState(), last.userState()) == (17, 23)
    assert pane.output.textCursor().selectedText() == "tail"

    changes.clear()
    pane.append_process_text("\x1b[2;1H\x1b[2K")
    assert changes == [(middle.position(), 4, 0)]
    assert pane.output.toPlainText() == "😀keep\n\ntail\n\n"
    pane.terminal_emulator.set_screen_size(40, 6)
    pane.append_process_text("\x1b[6 q")
    assert document.blockCount() == 6
    assert pane.output.toPlainText() == "😀keep\n\ntail\n\n\n"
    pane.append_process_text("\x1b[?1049l")
    assert pane.output.toPlainText() == "shell"


def test_alternate_screen_redraw_recovers_after_document_edit_error(gui_window, monkeypatch) -> None:
    _app, window = gui_window
    pane = _new_pane(window)
    pane.set_terminal_transcript("\x1b[?1049h\x1b[2;1Hold")
    document = pane.output.document()
    assert document.blockCount() > 2

    def fail(_changes):
        document.clear()
        raise RuntimeError("test interrupted document edit")

    with monkeypatch.context() as patch:
        patch.setattr(pane, "_patch_alternate_screen", fail)
        with pytest.raises(RuntimeError, match="interrupted document edit"):
            pane.append_process_text("\x1b[2;1Hnew")
    assert pane.output.updatesEnabled()
    assert not pane.output.property("terminalAlternateScreenRedraw")
    pane.append_process_text("\x1b[2;1H")
    assert pane.output.toPlainText().split("\n")[1] == "new"
    document.clear()
    pane.append_process_text("\x1b[2;4H!")
    assert pane.output.toPlainText().split("\n")[1] == "new!"


def test_alternate_screen_palette_change_updates_inverse_colors(gui_window) -> None:
    from PyQt6.QtGui import QColor, QPalette

    _app, window = gui_window
    pane = _new_pane(window)
    pane.append_process_text("\x1b[?1049h\x1b[7mselected")
    document = pane.output.document()
    palette = pane.output.palette()
    initial = document.firstBlock().begin().fragment().charFormat()
    assert initial.foreground().color() == palette.color(QPalette.ColorRole.Base)
    assert initial.background().color() == palette.color(QPalette.ColorRole.Text)
    palette.setColor(QPalette.ColorRole.Base, QColor("#102030"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#a1b2c3"))
    pane.output.setPalette(palette)

    pane.render_terminal_transcript(pane.terminal_emulator.screen_text())
    updated = document.firstBlock().begin().fragment().charFormat()
    assert updated.foreground().color().name() == "#102030"
    assert updated.background().color().name() == "#a1b2c3"
    assert pane.output.toPlainText().split("\n")[0] == "selected"


def test_viewport_resize_refreshes_alternate_grid_without_waiting_for_output(gui_window, monkeypatch) -> None:
    from PyQt6.QtCore import QSize
    from PyQt6.QtGui import QResizeEvent

    app, window = gui_window
    pane = _new_pane(window)
    pane.terminal_emulator.conpty_cursor_addressing = False
    pane.terminal_emulator.set_screen_size(40, 9)
    pane.append_process_text("shell\x1b[?1049hfirst")
    document = pane.output.document()
    assert document.blockCount() == 9
    document.setDocumentMargin(4)
    size = QSize(320, 85)
    monkeypatch.setattr(pane.output_viewport, "size", lambda: size)
    monkeypatch.setattr(pane, "terminal_cell_size", lambda: (10, 10))
    sent = []
    monkeypatch.setattr(
        pane.process, "setTerminalSize", lambda columns, rows: sent.append((columns, rows)), raising=False,
    )

    pane.eventFilter(pane.output_viewport, QResizeEvent(size, QSize(400, 100)))
    app.processEvents()
    pane.flush_terminal_resize()
    assert sent and sent[-1] == (31, 7)
    assert document.blockCount() == 7
    assert pane.output.toPlainText() == "first" + "\n" * 6
    size = QSize()
    sent.clear()
    pane.resize_terminal_backend()
    pane.flush_terminal_resize()
    assert sent == []
    assert document.blockCount() == 7
    pane.append_process_text("\x1b[?1049l")
    assert pane.output.toPlainText() == "shell"

    size = QSize(500, 160)
    pane.resize_terminal_backend()
    pane.prepare_for_close()
    pane.flush_terminal_resize()
    pane.resize_terminal_backend()
    assert sent == []


def test_conpty_grid_size_does_not_change_when_scrollbars_hide(gui_window, monkeypatch) -> None:
    from PyQt6.QtCore import QSize

    _app, window = gui_window
    pane = _new_pane(window)
    pane.terminal_emulator.conpty_cursor_addressing = True
    pane.output.document().setDocumentMargin(4)
    monkeypatch.setattr(pane.output, "maximumViewportSize", lambda: QSize(326, 95))
    monkeypatch.setattr(pane.output.verticalScrollBar(), "sizeHint", lambda: QSize(16, 16))
    monkeypatch.setattr(pane.output.horizontalScrollBar(), "sizeHint", lambda: QSize(16, 16))
    monkeypatch.setattr(pane, "terminal_cell_size", lambda: (10, 10))
    sent = []
    monkeypatch.setattr(
        pane.process, "setTerminalSize", lambda columns, rows: sent.append((columns, rows)), raising=False,
    )

    for viewport in (QSize(310, 79), QSize(326, 95)):
        monkeypatch.setattr(pane.output_viewport, "size", lambda viewport=viewport: viewport)
        pane.resize_terminal_backend()
        pane.flush_terminal_resize()

    assert sent == [(30, 7), (30, 7)]


def test_primary_viewport_reflow_preserves_selection_links_and_search(gui_window, monkeypatch) -> None:
    from PyQt6.QtCore import QSize
    from PyQt6.QtGui import QTextCursor

    from remote_ops_workspace.terminal_emulation import SOFT_LINE_BREAK

    _app, window = gui_window
    pane = _new_pane(window)
    pane.terminal_emulator.conpty_cursor_addressing = False
    pane.terminal_emulator.primary_reflow = True
    pane.terminal_emulator.set_screen_size(20, 6)
    url = "https://example.test/reflow/path"
    content = "a" * 18 + " " + url + " 😀界"
    pane.append_process_text(content)
    assert "\n" in pane.output.document().toPlainText()
    assert pane.output.toPlainText() == content

    cursor = pane.output.textCursor()
    cursor.movePosition(QTextCursor.MoveOperation.Start)
    pane.output.setTextCursor(cursor)
    assert window.find_in_text_widget(pane.output, url)
    assert pane.output.textCursor().selectedText().replace(SOFT_LINE_BREAK, "") == url
    cursor.setPosition(20)
    assert cursor.charFormat().anchorHref() == url

    monkeypatch.setattr(pane, "terminal_cell_size", lambda: (10, 10))
    monkeypatch.setattr(pane.output_viewport, "size", lambda: QSize(448, 88))
    pane.resize_terminal_backend()
    pane.flush_terminal_resize()
    assert pane.output.toPlainText() == content
    assert pane.output.document().toPlainText().count("\n") == 1
    assert pane.output.textCursor().selectedText().replace(SOFT_LINE_BREAK, "") == url
    assert pane.output.property("terminalSelectionPreservedOnOutput") is True
    assert pane.output.property("terminalRemoteCursorRow") == 1
    copied = []
    monkeypatch.setattr(
        pane, "_terminal_clipboard_provider",
        lambda: SimpleNamespace(setText=copied.append, text=lambda: copied[-1]),
    )
    pane.copy_terminal_selection()
    assert copied == [url]

    pane.append_process_text("\x1b[1;20HX")
    assert not pane.output.textCursor().hasSelection()
    assert not window.find_in_text_widget(pane.output, url)

    monkeypatch.setattr(pane.output_viewport, "size", lambda: QSize(900, 88))
    pane.resize_terminal_backend()
    pane.flush_terminal_resize()
    assert SOFT_LINE_BREAK not in pane.output.document().toRawText()
    assert window.find_in_text_widget(pane.output, "Xttps://example.test/reflow/path")


def test_remote_cursor_paints_each_shape_and_obeys_desktop_blink_setting(gui_window, monkeypatch) -> None:
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QTextCursor
    from PyQt6.QtWidgets import QApplication

    app, window = gui_window
    pane = _new_pane(window)
    pane.setParent(window, Qt.WindowType.Window)
    pane.resize(640, 360)
    pane.show()
    app.processEvents()
    output = pane.output
    viewport = output.viewport()
    flash_time = 4000

    with monkeypatch.context() as patch:
        patch.setattr(pane, "is_running", lambda: True)
        patch.setattr(QApplication, "cursorFlashTime", staticmethod(lambda: flash_time))
        pane.terminal_emulator.set_screen_size(40, 5)
        pane.append_process_text("\x1b[2J\x1b[?25l")
        app.processEvents()
        assert output.isVisible()
        rect = output.cursorRect(QTextCursor(output.document()))
        assert viewport.rect().contains(rect.center())
        middle_x = rect.x() + output.fontMetrics().horizontalAdvance("M") // 2
        middle_y = rect.y() + rect.height() // 2
        bottom_y = rect.bottom() - 1
        positions = [(rect.x(), middle_y), (middle_x, middle_y), (middle_x, bottom_y)]

        def samples():
            frame = viewport.grab()
            image = frame.toImage()
            ratio = frame.devicePixelRatio()
            return tuple(image.pixelColor(round(x * ratio), round(y * ratio)) for x, y in positions)

        hidden = samples()

        def changed_pixels():
            return tuple(actual != clean for actual, clean in zip(samples(), hidden, strict=True))

        pane.append_process_text("\x1b[?25h\x1b[6 q")
        assert output.property("terminalRemoteCursorVisible") is True
        assert output.property("terminalRemoteCursorDocumentPosition") == 0
        assert not output.property("terminalTabPaintFrozen")
        app.processEvents()
        assert changed_pixels() == (True, False, False)
        assert output.property("terminalRemoteCursorShape") == "bar"
        pane.append_process_text("\x1b[4 q")
        assert changed_pixels() == (False, False, True)
        assert output.property("terminalRemoteCursorShape") == "underline"
        pane.append_process_text("\x1b[2 q")
        assert changed_pixels() == (True, True, True)
        assert output.property("terminalRemoteCursorShape") == "block"

        pane.append_process_text("\x1b[1 q")
        timer = output._remote_cursor_blink
        assert output.property("terminalRemoteCursorBlinking") is True
        assert timer.isActive() and timer.interval() == 2000
        with monkeypatch.context() as updates:
            dirty = []
            updates.setattr(viewport, "update", lambda *args: dirty.append(args))
            output.live_frame_pending = False
            timer.timeout.emit()
            assert dirty == [(output.terminal_cursor_rect(),)]
            output.live_frame_pending = True
            timer.timeout.emit()
            assert dirty[-1] == ()
            output.live_frame_pending = False
        assert changed_pixels() == (True, True, True)
        timer.timeout.emit()
        assert changed_pixels() == (False, False, False)
        pane.append_process_text("\x1b[1 q")
        assert changed_pixels() == (False, False, False)
        timer.timeout.emit()
        assert changed_pixels() == (True, True, True)

        output.hide()
        assert not timer.isActive()
        output.show()
        assert timer.isActive()
        hints = QApplication.styleHints()
        assert hints is not None
        flash_time = 5000
        hints.cursorFlashTimeChanged.emit(flash_time)
        assert timer.interval() == 2500
        with monkeypatch.context() as minimized:
            minimized.setattr(output.window(), "isMinimized", lambda: True)
            timer.timeout.emit()
            assert not output._remote_cursor_phase_visible
            pane.append_process_text("\x1b[1 q")
            assert not timer.isActive() and output._remote_cursor_phase_visible
            hints.cursorFlashTimeChanged.emit(flash_time)
            assert not timer.isActive()
        output.hide()
        output.show()
        assert timer.isActive() and output._remote_cursor_phase_visible
        flash_time = -1
        hints.cursorFlashTimeChanged.emit(flash_time)
        assert not timer.isActive()
        assert changed_pixels() == (True, True, True)


def test_terminal_cursor_flash_subscription_ends_with_the_editor(gui_window, monkeypatch) -> None:
    from PyQt6.QtCore import QCoreApplication, QEvent, QObject, pyqtSignal
    from PyQt6.QtWidgets import QApplication

    from remote_ops_workspace.gui_terminal import TerminalTextEdit

    # Some PyQt builds restrict receivers() to Python-created senders.
    # Keep a real Qt signal alive across multiple editor destructions.
    class StyleHints(QObject):
        cursorFlashTimeChanged = pyqtSignal(int)

    hints = StyleHints()
    monkeypatch.setattr(QApplication, "styleHints", staticmethod(lambda: hints))
    for _ in range(3):
        output = TerminalTextEdit()
        assert hints.receivers(hints.cursorFlashTimeChanged) == 1
        output.deleteLater()
        QCoreApplication.sendPostedEvents(output, QEvent.Type.DeferredDelete)
        # Releasing a terminal must not require a later system settings change.
        assert hints.receivers(hints.cursorFlashTimeChanged) == 0


def test_terminal_auth_prompt_transitions_are_notified_once(gui_window) -> None:
    _app, window = gui_window
    pane_without_handler = _new_pane(window)
    pane_without_handler.set_terminal_authentication_change_handler(None)
    pane_without_handler.refresh_terminal_input_security("password: ")

    pane = _new_pane(window)
    transitions: list[bool] = []
    pane.set_terminal_authentication_change_handler(
        lambda _pane, prompt_active: transitions.append(prompt_active)
    )

    pane.refresh_terminal_input_security("password: ")
    pane.refresh_terminal_input_security("password: ")
    pane.refresh_terminal_input_security("root@host:~$ ")
    pane.refresh_terminal_input_security("root@host:~$ ")

    assert transitions == [True, False]

    pane.set_terminal_authentication_change_handler(
        lambda *_args: (_ for _ in ()).throw(RuntimeError("deleted"))
    )
    pane.refresh_terminal_input_security("password: ")


class _Process:
    def __init__(self, state, *, accepted: int | None = 0) -> None:
        self.process_state = state
        self.accepted = accepted
        self.writes: list[bytes] = []

    def state(self):
        return self.process_state

    def write(self, payload: bytes):
        self.writes.append(payload)
        return self.accepted


def test_terminal_sgr_mouse_reporting_and_local_override(gui_window, monkeypatch) -> None:
    from PyQt6.QtCore import QEvent, QPoint, QPointF, QProcess, Qt
    from PyQt6.QtGui import QContextMenuEvent, QMouseEvent, QWheelEvent

    _app, window = gui_window
    pane = _new_pane(window)
    process = _Process(QProcess.ProcessState.Running, accepted=None)
    with monkeypatch.context() as patch:
        patch.setattr(pane, "process", process)
        viewport = pane.output_viewport
        margin = pane.output.document().documentMargin()
        first = QPointF(margin + 1, margin + 1)
        second = first + QPointF(pane.terminal_cell_size()[0], 0)
        no_button = Qt.MouseButton.NoButton
        left = Qt.MouseButton.LeftButton
        right = Qt.MouseButton.RightButton
        shift = Qt.KeyboardModifier.ShiftModifier
        no_modifier = Qt.KeyboardModifier.NoModifier

        def mouse(kind, button=no_button, point=first, modifiers=no_modifier, buttons=None):
            event = QMouseEvent(kind, point, point, button, button if buttons is None else buttons, modifiers)
            return pane.eventFilter(viewport, event)

        def wheel(dx, dy, modifiers=no_modifier):
            event = QWheelEvent(first, first, QPoint(), QPoint(dx, dy), no_button,
                                modifiers, Qt.ScrollPhase.NoScrollPhase, False)
            return pane.eventFilter(viewport, event)

        press = QEvent.Type.MouseButtonPress
        release = QEvent.Type.MouseButtonRelease
        move = QEvent.Type.MouseMove
        mouse(press, left)
        assert process.writes == []

        pane.append_text("\x1b[?1000;1006h")
        assert pane.output.property("terminalSgrMouseTrackingMode") == 1000
        process.process_state = QProcess.ProcessState.NotRunning
        mouse(press, left)
        process.process_state = QProcess.ProcessState.Running
        pane._secret_prompt_active = True
        mouse(press, left)
        pane._secret_prompt_active = False
        mouse(press, left, modifiers=shift)
        mouse(release, left)
        mouse(press, Qt.MouseButton.BackButton)
        mouse(release, Qt.MouseButton.BackButton)
        wheel(0, 120, shift)
        assert process.writes == []

        assert mouse(press, right)
        menu = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, first.toPoint())
        assert pane.eventFilter(viewport, menu)
        assert mouse(release, right, modifiers=shift)
        assert mouse(QEvent.Type.MouseButtonDblClick, left)
        mouse(move, point=second, buttons=left)
        assert mouse(release, left)
        assert process.writes == [b"\x1b[<2;1;1M", b"\x1b[<2;1;1m", b"\x1b[<0;1;1M", b"\x1b[<0;1;1m"]

        assert wheel(0, 60)
        assert len(process.writes) == 4
        assert wheel(-120, 60, Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.ControlModifier)
        assert process.writes[-1] == b"\x1b[<88;1;1M\x1b[<91;1;1M"
        assert wheel(0, -120)
        assert process.writes[-1] == b"\x1b[<65;1;1M"

        pane.append_text("\x1b[?1002h")
        mouse(move, point=second)
        assert process.writes[-1] == b"\x1b[<65;1;1M"
        assert mouse(press, left)
        assert mouse(press, left)
        assert mouse(move, point=second, buttons=left)
        assert process.writes[-1] == b"\x1b[<32;2;1M"
        count = len(process.writes)
        assert mouse(move, point=second, buttons=left)
        assert len(process.writes) == count
        mouse(move)
        assert len(process.writes) == count

        pane.append_text("\x1b[?1003h")
        assert viewport.hasMouseTracking()
        assert mouse(move, point=second)
        assert process.writes[-1] == b"\x1b[<35;2;1M"
        pane.append_text("\x1b[?1006l")
        assert pane.output.property("terminalSgrMouseTrackingMode") == 0
        assert viewport.hasMouseTracking() == pane._viewport_mouse_tracking_default
        mouse(press, left)
        assert process.writes[-1] == b"\x1b[<35;2;1M"


def test_terminal_response_forwarding_clear_link_and_deferred_output_edges(
    gui_window,
    monkeypatch,
) -> None:
    from PyQt6.QtCore import QProcess

    from remote_ops_workspace import gui_terminal

    app, window = gui_window
    pane = _new_pane(window)
    process = _Process(QProcess.ProcessState.NotRunning)
    pane.process = process

    class _Desktop:
        opened: list[str] = []

        @classmethod
        def openUrl(cls, url):  # noqa: N802
            cls.opened.append(url.toString())
            return True

    monkeypatch.setattr(gui_terminal, "QDesktopServices", _Desktop)
    assert pane.open_terminal_link("javascript:alert(1)") is False
    assert pane.output.property("terminalLastRejectedLink") == "javascript:alert(1)"
    assert pane.open_terminal_link("https://example.invalid/path") is True
    assert _Desktop.opened == ["https://example.invalid/path"]

    responses = iter(
        [
            [],
            [b"\x1b[0n"],
            [b"\x1b[1;1R", b"\x1b[?1;2c"],
            [b"\x1b[6n"],
        ]
    )
    monkeypatch.setattr(
        type(pane.terminal_emulator),
        "take_pending_responses",
        lambda _self: next(responses),
    )
    pane.forward_terminal_emulator_responses()
    pane.forward_terminal_emulator_responses()
    assert process.writes == []

    process.process_state = QProcess.ProcessState.Running
    process.accepted = None
    pane.forward_terminal_emulator_responses()
    assert process.writes[-1] == b"\x1b[1;1R\x1b[?1;2c"
    process.accepted = 1
    pane.forward_terminal_emulator_responses()
    assert pane.status.property("state") == "error"
    assert pane.output.property("terminalEmulatorResponseCount") == 4

    pane.set_startup_preamble("Session context", inject_current=False)
    pane.show_launch_command = True
    pane._restart_when_output_drained = True
    pane.clear_output()
    transcript = pane.output.toPlainText()
    assert "Session context" in transcript
    assert pane.plan.printable() in transcript
    assert pane._restart_when_output_drained is False
    pane.startup_preamble = ""
    pane.show_launch_command = False
    pane.clear_output()
    assert pane.output.toPlainText() == ""

    pane.queue_process_output_trailer("immediate trailer")
    assert "immediate trailer" in pane.output.toPlainText()
    pane._process_output_buffer.append(b"queued")
    pane.finish_deferred_process_output()
    assert pane._process_output_buffer
    pane._process_output_buffer.clear()

    scheduled: list[bool] = []
    monkeypatch.setattr(
        pane,
        "schedule_process_output_flush",
        lambda **kwargs: scheduled.append(bool(kwargs.get("backlog"))),
    )
    pane._process_output_source_end_pending = True
    pane._process_output_source_drained = False
    monkeypatch.setattr(
        pane,
        "pull_ended_process_output",
        lambda: pane._process_output_buffer.append(b"tail"),
    )
    pane.finish_deferred_process_output()
    assert scheduled == [True]
    pane._process_output_buffer.clear()
    monkeypatch.setattr(pane, "pull_ended_process_output", lambda: None)
    pane.finish_deferred_process_output()
    assert scheduled == [True, True]

    starts: list[str] = []
    pane._process_output_source_end_pending = False
    pane._process_output_source_drained = True
    pane._process_output_decode_final_pending = False
    pane._process_output_end_pending = False
    pane._restart_when_output_drained = True
    pane.setProperty("terminalClosing", False)
    monkeypatch.setattr(pane, "start", lambda: starts.append("start"))
    pane.finish_deferred_process_output()
    app.processEvents()
    assert starts == ["start"]

    monkeypatch.setattr(
        type(pane.terminal_emulator),
        "take_pending_responses",
        lambda _self: [],
    )
    monkeypatch.setattr(
        type(pane.terminal_emulator),
        "feed",
        lambda _self, _text, *, cache_styles=True: "\n\nvisible",
    )
    monkeypatch.setattr(pane, "terminal_startup_context_text", lambda: "")
    monkeypatch.setattr(
        pane,
        "normalized_initial_prompt_transcript",
        lambda text: text,
    )
    normalized: list[str] = []
    monkeypatch.setattr(pane, "set_terminal_transcript", normalized.append)
    pane._pty_initial_clear_pending = True
    pane.append_process_text("visible")
    assert normalized == ["visible"]
    pane.append_process_text("")


def test_terminal_backend_fallback_and_literal_message_box_edges(
    gui_window,
    monkeypatch,
) -> None:
    from PyQt6.QtCore import QProcess
    from PyQt6.QtWidgets import QMessageBox

    from remote_ops_workspace import gui, gui_processes, windows_conpty
    from remote_ops_workspace.qt_terminal_process import QtLinuxPtyProcess

    _app, window = gui_window
    _pane = _new_pane(window)
    backend = gui_processes._terminal_process_backend
    original_platform = gui.sys.platform

    monkeypatch.setattr(gui.sys, "platform", "linux")
    linux_process, warning = backend(
        window,
        TerminalPanePlan(
            title="linux",
            command=["ssh", "linux.example.invalid"],
            source="test",
        ),
        None,
    )
    assert isinstance(linux_process, QtLinuxPtyProcess)
    assert warning == ""
    monitor = gui_processes._background_process(window, interactive_auth=True)
    assert isinstance(monitor, QtLinuxPtyProcess)
    assert monitor.parent() is window
    monitor.deleteLater()
    linux_pipe, warning = backend(
        window, TerminalPanePlan("linux helper", ["python", "-V"], "test"), None,
    )
    assert isinstance(linux_pipe, QProcess)
    assert warning == ""

    monkeypatch.setattr(gui.sys, "platform", "win32")
    monkeypatch.setattr(
        windows_conpty,
        "conpty_support",
        lambda: SimpleNamespace(supported=False, reason="controlled unsupported"),
    )
    plain_process, warning = backend(
        window,
        TerminalPanePlan(
            title="plain",
            command=["python", "-V"],
            source="test",
        ),
        None,
    )
    assert plain_process.property("terminalWindowsConsoleSuppressed") is True
    assert warning == ""

    ssh_process, ssh_warning = backend(
        window,
        TerminalPanePlan(
            title="ssh fallback",
            command=["ssh", "fallback.example.invalid"],
            source="test",
        ),
        None,
    )
    assert ssh_process.property("terminalOpenSshPipeFallback") is True
    assert "trusted-host key/agent" in ssh_warning

    shell_process, shell_warning = backend(
        window,
        TerminalPanePlan(
            title="shell fallback",
            command=["powershell.exe"],
            source="shell",
        ),
        None,
    )
    assert shell_process.property("terminalLineInputFallback") is True
    assert "line-oriented input" in shell_warning

    monkeypatch.setattr(
        windows_conpty,
        "conpty_support",
        lambda: (_ for _ in ()).throw(OSError("probe failed")),
    )
    _failed_process, failed_warning = backend(
        window,
        TerminalPanePlan(
            title="probe failure",
            command=["ssh.exe", "fallback.example.invalid"],
            source="test",
        ),
        None,
    )
    assert "probe failed" in failed_warning
    monkeypatch.setattr(gui.sys, "platform", original_platform)

    literal_message_box = _closure_value(
        type(window).show_message,
        "_literal_message_box",
    )

    class _MessageBox:
        StandardButton = QMessageBox.StandardButton

        def __init__(self, parent) -> None:
            self.parent = parent
            self.values: dict[str, object] = {}

        def setIcon(self, value) -> None:  # noqa: N802
            self.values["icon"] = value

        def setWindowTitle(self, value: str) -> None:  # noqa: N802
            self.values["title"] = value

        def setTextFormat(self, value) -> None:  # noqa: N802
            self.values["format"] = value

        def setText(self, value: str) -> None:  # noqa: N802
            self.values["text"] = value

        def setStandardButtons(self, value) -> None:  # noqa: N802
            self.values["buttons"] = value

        def setDefaultButton(self, value) -> None:  # noqa: N802
            self.values["default"] = value

        @staticmethod
        def exec() -> int:
            return int(QMessageBox.StandardButton.Yes.value)

    _set_closure_value(
        monkeypatch,
        literal_message_box,
        "QMessageBox",
        _MessageBox,
    )
    result = window.show_message(
        QMessageBox.Icon.Question,
        "Literal title",
        "<b>literal body</b>",
        buttons=QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        default_button=QMessageBox.StandardButton.No,
    )
    assert result == QMessageBox.StandardButton.Yes


def test_tab_shutdown_status_and_deferred_start_edges(
    gui_window,
    monkeypatch,
) -> None:
    from PyQt6.QtWidgets import QWidget

    app, window = gui_window
    assert window.close_tab(-1) is None

    home_index = window.find_tab_by_role("home")
    assert home_index >= 0
    window.close_tab(home_index)
    assert window.statusBar().currentMessage() == "Home tab stays open"

    opened: list[str] = []
    original_open_local = window.open_local_terminal_tab
    monkeypatch.setattr(window, "open_local_terminal_tab", lambda: opened.append("local"))
    new_session_index = window.add_workspace_tab(
        QWidget(),
        "+",
        role="new-session",
    )
    opened.clear()
    window.close_tab(new_session_index)
    assert opened == ["local"]
    monkeypatch.setattr(window, "open_local_terminal_tab", original_open_local)

    class _Signal:
        def __init__(self) -> None:
            self.callbacks = []

        def connect(self, callback) -> None:
            self.callbacks.append(callback)

    class _Pane:
        def __init__(self) -> None:
            self.running = True
            self.prepared = False
            self.process = SimpleNamespace(finished=_Signal())

        def is_running(self) -> bool:
            return self.running

        def prepare_for_close(self) -> None:
            self.prepared = True

    fake_pane = _Pane()
    denied_widget = QWidget()
    denied_index = window.add_workspace_tab(denied_widget, "denied", role="session")
    original_terminal_panes_in = window.terminal_panes_in
    original_confirm = window.confirm_stop_processes
    monkeypatch.setattr(
        window,
        "terminal_panes_in",
        lambda widget: [fake_pane] if widget is denied_widget else [],
    )
    monkeypatch.setattr(window, "confirm_stop_processes", lambda *_args: False)
    window.close_tab(denied_index)
    assert window.tabs.indexOf(denied_widget) == denied_index

    stopped: list[object] = []
    monkeypatch.setattr(window, "confirm_stop_processes", lambda *_args: True)

    def stop_running(panes) -> None:
        stopped.extend(panes)
        fake_pane.running = False

    monkeypatch.setattr(window, "stop_terminal_panes", stop_running)
    window.close_tab(denied_index)
    assert fake_pane.prepared is True
    assert stopped == [fake_pane]
    assert denied_widget not in window._closing_tab_widgets
    monkeypatch.setattr(window, "terminal_panes_in", original_terminal_panes_in)
    monkeypatch.setattr(window, "confirm_stop_processes", original_confirm)

    window.expire_transient_status_message()
    window.show_transient_status_message("Completed edge", timeout_ms=60_000)
    window.update_session_status()
    assert window.statusBar().currentMessage() == "Completed edge"
    window.expire_transient_status_message()
    assert window._status_message_override == "Completed edge"
    window._status_message_override_deadline = 0.0
    window.expire_transient_status_message()
    assert window._status_message_override is None

    original_running = window.running_terminal_panes
    monkeypatch.setattr(window, "running_terminal_panes", lambda: [object()])
    window.update_session_status()
    assert window.statusBar().currentMessage() == "Running process panes: 1"
    monkeypatch.setattr(window, "running_terminal_panes", lambda: [])
    window.update_session_status()
    assert window.statusBar().currentMessage() == "No running process panes"
    monkeypatch.setattr(
        window,
        "running_terminal_panes",
        lambda: (_ for _ in ()).throw(RuntimeError("disposed")),
    )
    window.update_session_status()
    monkeypatch.setattr(window, "running_terminal_panes", original_running)

    pane = _new_pane(window)
    pane_index = window.add_workspace_tab(pane, "deferred", role="terminal")
    starts: list[str] = []
    monkeypatch.setattr(pane, "start", lambda: starts.append("start"))
    monkeypatch.setattr(pane, "is_running", lambda: False)
    window.start_deferred_terminal_pane_if_current(
        pane,
        pane_index,
        window._tab_transition_generation + 1,
    )
    pane.setProperty("terminalClosing", True)
    window.start_deferred_terminal_pane_if_current(pane, pane_index)
    pane.setProperty("terminalClosing", False)
    monkeypatch.setattr(pane, "is_running", lambda: True)
    window.start_deferred_terminal_pane_if_current(pane, pane_index)
    monkeypatch.setattr(pane, "is_running", lambda: False)
    window.start_deferred_terminal_pane_if_current(pane, -1)
    window.set_workspace_tab_index(home_index)
    window.start_deferred_terminal_pane_if_current(pane, pane_index)
    window.set_workspace_tab_index(pane_index)
    window.tabs.setProperty("terminalTabTransitionActive", True)
    window.start_deferred_terminal_pane_if_current(pane, pane_index)
    assert starts == []
    window.tabs.setProperty("terminalTabTransitionActive", False)
    window.tabs.setProperty("terminalTabPrepaintGuardActive", False)
    app.processEvents()
    assert starts == ["start"]
    assert pane.property("terminalStartDeferredUntilTabReady") is False


def test_background_refresh_callback_and_main_edges(gui_window, monkeypatch, capsys) -> None:
    from remote_ops_workspace import gui

    _app, window = gui_window
    pane = SimpleNamespace(profile=None)
    original_dock = window.moba_connected_dock
    window.moba_connected_dock = None
    window.refresh_moba_background_after_terminal_start(pane)

    pane.profile = SimpleNamespace(name="profile-a")
    window.moba_connected_dock = SimpleNamespace(
        state=SimpleNamespace(profile_name="profile-b")
    )
    window.refresh_moba_background_after_terminal_start(pane)

    window.moba_connected_dock = SimpleNamespace(
        state=SimpleNamespace(profile_name="profile-a"),
        schedule_background_state_activation=None,
    )
    window.refresh_moba_background_after_terminal_start(pane)
    scheduled: list[int] = []
    window.moba_connected_dock = SimpleNamespace(
        state=SimpleNamespace(profile_name="profile-a"),
        schedule_background_state_activation=scheduled.append,
    )
    window.refresh_moba_background_after_terminal_start(pane)
    assert scheduled == [1_500]
    window.refresh_moba_background_after_terminal_auth(pane, True)
    window.refresh_moba_background_after_terminal_auth(pane, False)
    assert scheduled == [1_500, 250]
    window.moba_connected_dock = SimpleNamespace(
        state=SimpleNamespace(profile_name="profile-b"),
        schedule_background_state_activation=scheduled.append,
    )
    window.refresh_moba_background_after_terminal_auth(pane, False)
    window.moba_connected_dock = SimpleNamespace(
        state=SimpleNamespace(profile_name="profile-a"),
        schedule_background_state_activation=None,
    )
    window.refresh_moba_background_after_terminal_auth(pane, False)
    window.moba_connected_dock = SimpleNamespace(
        state=SimpleNamespace(profile_name="profile-a"),
        schedule_background_state_activation=lambda _delay: (_ for _ in ()).throw(
            RuntimeError("deleted")
        ),
    )
    window.refresh_moba_background_after_terminal_start(pane)
    window.refresh_moba_background_after_terminal_auth(pane, False)

    class _DisposedDock:
        @property
        def state(self):
            raise RuntimeError("deleted")

    window.moba_connected_dock = _DisposedDock()
    window.refresh_moba_background_after_terminal_start(pane)
    window.refresh_moba_background_after_terminal_auth(pane, False)
    window.moba_connected_dock = original_dock

    class _App:
        @staticmethod
        def exec() -> int:
            return 17

    monkeypatch.setattr(gui, "create_main_window", lambda *_args, **_kwargs: (_App(), object()))
    assert gui.main() == 17

    def fail_create(*_args, **_kwargs):
        try:
            raise OSError("missing platform plugin")
        except OSError as cause:
            raise gui.GuiDependencyError("GUI unavailable") from cause

    monkeypatch.setattr(gui, "create_main_window", fail_create)
    assert gui.main() == 2
    output = capsys.readouterr().out
    assert "GUI unavailable" in output
    assert "missing platform plugin" in output


@pytest.mark.parametrize("reflow", [False, True])
@pytest.mark.parametrize("action", ["live", "scrolled", "selected"])
def test_hidden_terminal_keeps_the_document_current_and_scrolls_once_on_show(
    gui_window, monkeypatch, action, reflow,
) -> None:
    from PyQt6.QtGui import QTextCursor

    app, window = gui_window
    pane = _new_pane(window)
    pane.terminal_emulator.primary_reflow = reflow
    index = window.tabs.addTab(pane, "Hidden output")
    window.tabs.setCurrentIndex(index)
    pane.append_process_text("first\r\n" * 400)
    app.processEvents()
    other = _new_pane(window)
    window.tabs.setCurrentIndex(window.tabs.addTab(other, "Foreground"))
    app.processEvents()
    assert not pane.isVisible()
    scroll = pane.scroll_terminal_to_end
    calls = []

    def count_scroll():
        calls.append(True)
        scroll()

    monkeypatch.setattr(pane, "scroll_terminal_to_end", count_scroll)
    for chunk in ("new output\r\n", "\x1b[32mready\x1b[0m\r\n", "Password: "):
        pane.append_process_text(chunk)
    assert not calls
    assert pane._follow_terminal_on_show
    assert pane.output.toPlainText().endswith("new output\nready\nPassword: ")
    assert pane._secret_prompt_active
    bar = pane.output.verticalScrollBar()
    if action == "scrolled":
        bar.setValue(0)
        assert not pane._terminal_follow_output
    if action == "selected":
        cursor = QTextCursor(pane.output.document())
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
        pane.output.setTextCursor(cursor)

    window.tabs.setCurrentIndex(index)
    # showEvent runs synchronously. Count its scroll before processing the
    # independent resize timer, which can reflow the visible Linux terminal.
    assert pane.isVisible()
    assert not pane._follow_terminal_on_show
    assert calls == ([True] if action == "live" else [])
    pane.resize_terminal_backend()
    pane.flush_terminal_resize()
    app.processEvents()
    if action == "live":
        assert bar.value() == bar.maximum()
    elif action == "scrolled":
        assert not calls
        assert bar.value() == 0
    else:
        assert not calls
        assert pane.output.textCursor().selectedText() == "first"


def test_hidden_bulk_output_keeps_latest_frame_and_prompt_until_show(gui_window) -> None:
    app, window = gui_window
    pane = _new_pane(window)
    index = window.tabs.addTab(pane, "Background log")
    window.tabs.setCurrentIndex(index)
    pane.set_terminal_transcript("before\n")
    window.tabs.setCurrentIndex(window.tabs.addTab(_new_pane(window), "Live"))
    app.processEvents()
    assert not pane.isVisible()
    pane.append_process_text("batch\r\n" * 850)
    pane.append_process_text("\x1b[32mready\x1b[0m\r\nPassword: ")
    assert pane._background_frame_pending
    assert pane.output.toPlainText() == "before\n"
    assert pane._rendered_terminal_text.endswith("ready\nPassword: ")
    assert pane._secret_prompt_active
    pane.append_terminal_notice("\nclosed\n")
    assert not pane._secret_prompt_active
    assert pane._background_frame_pending
    pane.set_terminal_paint_frozen(True)
    pane.append_process_text("newest")
    window.tabs.setCurrentIndex(index)
    pane.set_terminal_paint_frozen(False)
    app.processEvents()
    assert pane.isVisible()
    assert not pane._background_frame_pending
    assert pane.output.toPlainText() == pane.terminal_emulator.text()
    assert pane.output.toPlainText().endswith("ready\nPassword: \nclosed\nnewest")
    assert pane.output.verticalScrollBar().value() == pane.output.verticalScrollBar().maximum()


def test_hidden_bulk_output_materializes_on_unfrozen_show(gui_window) -> None:
    app, window = gui_window
    pane = _new_pane(window)
    index = window.tabs.addTab(pane, "Logs")
    window.tabs.setCurrentIndex(window.tabs.addTab(_new_pane(window), "Active"))
    app.processEvents()
    pane.set_terminal_paint_frozen(False)
    pane.append_process_text("message\r\n" * 600)
    assert pane._background_frame_pending
    window.tabs.setCurrentIndex(index)
    app.processEvents()
    assert not pane._background_frame_pending
    assert pane.output.toPlainText().endswith("message\n" * 600)


def test_live_bulk_eviction_publishes_only_the_finished_document(gui_window) -> None:
    from PyQt6.QtGui import QTextCursor

    app, window = gui_window
    pane = _new_pane(window)
    pane.terminal_emulator.primary_reflow = False
    pane.terminal_emulator.max_scrollback_lines = 300
    window.add_workspace_tab(pane, "Bulk eviction", role="terminal")
    app.processEvents()
    pane.set_terminal_paint_frozen(False)
    pane.append_process_text("seed\r\n" + "previous output\r\n" * 200)
    doc = pane.output.document()
    updates = []

    def snapshot(*_args):
        updates.append(doc.toPlainText())

    doc.contentsChange.connect(snapshot)
    try:
        pane.append_process_text("\x1b[31mred\x1b[0m https://example.test/status\r\n" * 200)
    finally:
        doc.contentsChange.disconnect(snapshot)
    expected = "previous output\n" * 100 + "red https://example.test/status\n" * 200
    assert updates == [expected]
    assert pane.terminal_emulator.text() == expected
    assert pane._deferred_style_end and not pane._pending_history_rows
    last = doc.findBlockByNumber(299)
    cursor = QTextCursor(last)
    cursor.setPosition(last.position() + 1)
    assert cursor.charFormat().foreground().color().name() == "#cd3131"
    cursor.setPosition(last.position() + 5)
    assert cursor.charFormat().anchorHref() == "https://example.test/status"


def test_live_bulk_append_styles_scrollback_without_deferring_text(gui_window) -> None:
    from PyQt6.QtGui import QTextCursor

    app, window = gui_window
    pane = _new_pane(window)
    pane.terminal_emulator.primary_reflow = False
    window.add_workspace_tab(pane, "Live history", role="terminal")
    app.processEvents()
    pane.set_terminal_paint_frozen(False)
    pane.append_process_text("seed\r\n")
    line = "\x1b[31mred\x1b[0m https://example.test/status\r\n"
    pane.append_process_text(line * 300)
    assert pane._deferred_style_end and not pane._pending_history_rows
    assert pane.output.toPlainText() == pane.terminal_emulator.text()
    bar = pane.output.verticalScrollBar()
    assert bar.value() == bar.maximum()
    rows = max(48, pane.output_viewport.height() // pane.terminal_cell_size()[1] + 8)
    assert pane.output.document().findBlock(pane._deferred_style_end).blockNumber() == 302 - rows
    for row in (300, 1, 150):
        if row != 300:
            bar.setValue(row)
        block = pane.output.document().findBlockByNumber(row)
        cursor = QTextCursor(block)
        cursor.setPosition(block.position() + 1)
        assert cursor.charFormat().foreground().color().name() == "#cd3131"
        cursor.setPosition(block.position() + 5)
        assert cursor.charFormat().anchorHref() == "https://example.test/status"
    before = pane._deferred_style_end
    pane.append_process_text(line * 300)
    assert pane._deferred_style_end == before
    assert bar.value() == 150
    assert pane.output.toPlainText() == pane.terminal_emulator.text()


@pytest.mark.parametrize("bulk", [True, False])
def test_hidden_history_formats_visible_rows_after_scroll_and_eviction(gui_window, bulk) -> None:
    from PyQt6.QtGui import QTextCursor

    app, window = gui_window
    pane = _new_pane(window)
    pane.terminal_emulator.primary_reflow = False
    pane.terminal_emulator.max_scrollback_lines = 500
    index = window.tabs.addTab(pane, "Styled history")
    window.tabs.setCurrentIndex(window.tabs.addTab(_new_pane(window), "Other"))
    app.processEvents()
    pane.set_terminal_paint_frozen(False)
    line = "\x1b[31mred\x1b[0m https://example.test/status " + "x" * 100 + "\r\n"
    pane.append_process_text(line * (500 if bulk else 40))
    window.tabs.setCurrentIndex(index)
    pane.set_terminal_paint_frozen(False)
    app.processEvents()
    assert bool(pane._deferred_style_end) == bulk
    assert pane.output.toPlainText() == pane.terminal_emulator.text()
    bar = pane.output.verticalScrollBar()
    assert bar.value() == bar.maximum()

    def assert_styled(row):
        block = pane.output.document().findBlockByNumber(row)
        cursor = QTextCursor(block)
        cursor.setPosition(block.position() + 1)
        assert cursor.charFormat().foreground().color().name() == "#cd3131"
        cursor.setPosition(block.position() + 5)
        assert cursor.charFormat().anchorHref() == "https://example.test/status"

    assert_styled(499 if bulk else 39)
    bar.setValue(0)
    assert_styled(0)
    if bulk:
        bar.setValue(180)
        assert_styled(180)
        previous = pane._deferred_style_end
        pane.append_process_text(line * 8)
        assert pane._deferred_style_end < previous
        assert bar.value() == 180
        assert_styled(180)
        pane.set_terminal_transcript("new session")
        assert pane._deferred_style_end == 0
        assert pane.output.toPlainText() == "new session"


def test_terminal_scrollback_one_line_up_keeps_position_and_ansi_link(gui_window) -> None:
    from PyQt6.QtGui import QTextCursor

    app, window = gui_window
    pane = _new_pane(window)
    window.add_workspace_tab(pane, "one-line-up", role="terminal")
    pane.append_process_text("log line\r\n" * 400 + "\x1b[31mred\x1b[0m https://example.test/status\r\n")
    app.processEvents()
    bar = pane.output.verticalScrollBar()
    assert bar.maximum() > 2
    previous = bar.maximum() - 1
    bar.setValue(previous)
    assert pane.output.property("terminalFollowOutput") is False
    pane.append_process_text("more log lines\r\n" * 10)
    app.processEvents()
    assert bar.value() == previous
    assert pane.output.property("terminalFollowOutput") is False

    block = pane.output.document().findBlockByNumber(400)
    assert block.text() == "red https://example.test/status"
    cursor = QTextCursor(block)
    cursor.setPosition(block.position() + 1)
    assert cursor.charFormat().foreground().color().name() == "#cd3131"
    cursor.setPosition(block.position() + 5)
    assert cursor.charFormat().anchorHref() == "https://example.test/status"
    pane.scroll_terminal_to_end()
    app.processEvents()
    assert bar.value() == bar.maximum()


def test_terminal_scroll_follows_normal_output_but_not_vim_edges(gui_window) -> None:
    app, window = gui_window
    pane = _new_pane(window)
    pane.output.setPlainText("line\n" * 200)
    scroll_bar = pane.output.verticalScrollBar()

    pane.terminal_emulator._alternate_screen = True
    scroll_bar.setValue(scroll_bar.maximum())
    pane.scroll_terminal_to_end()
    assert scroll_bar.value() == 0
    assert pane.output.property("terminalFollowOutput") is False

    pane.terminal_emulator._alternate_screen = False
    pane.scroll_terminal_to_end()
    first_generation = pane._terminal_scroll_generation
    pane.scroll_terminal_to_end()
    assert pane._terminal_scroll_generation == first_generation + 1
    app.processEvents()
    assert pane.output.property("terminalFollowOutput") is True
    assert scroll_bar.value() == scroll_bar.maximum()


def test_terminal_submitted_line_restores_live_tail_but_alt_screen_keeps_its_view(
    gui_window,
) -> None:
    from PyQt6.QtCore import QProcess

    _app, window = gui_window
    pane = _new_pane(window)
    pane.set_terminal_transcript("line\n" * 300)
    scroll_bar = pane.output.verticalScrollBar()
    scroll_bar.setValue(0)
    assert pane.output.property("terminalFollowOutput") is False

    process = _Process(QProcess.ProcessState.Running, accepted=1)
    pane.process = process
    pane.send_raw_input(b"ls\n")
    assert process.writes == [b"ls\n"]
    assert pane.output.property("terminalFollowOutput") is True
    assert pane.output.property("terminalInputRequestedLiveTail") is True
    assert scroll_bar.value() == scroll_bar.maximum()

    pane.terminal_emulator._alternate_screen = True
    pane._terminal_follow_output = False
    pane.output.setProperty("terminalFollowOutput", False)
    scroll_bar.setValue(0)
    pane.send_raw_input(b"\x1b[A")
    assert pane.output.property("terminalFollowOutput") is False
    assert pane.output.property("terminalInputRequestedLiveTail") is False


@pytest.mark.parametrize("alternate", [False, True])
def test_control_c_returns_to_live_prompt(gui_window, monkeypatch, alternate) -> None:
    from PyQt6.QtCore import QProcess, Qt
    from PyQt6.QtTest import QTest

    app, window = gui_window
    pane = _new_pane(window)
    window.tabs.addTab(pane, "Interrupt")
    window.tabs.setCurrentWidget(pane)
    app.processEvents()
    pane.append_process_text("output\r\n" * 300)
    bar = pane.output.verticalScrollBar()
    assert bar.maximum() > 0
    bar.setValue(0)
    if alternate:
        pane.append_process_text("\x1b[?1049hfull-screen process")
    process = _Process(QProcess.ProcessState.Running, accepted=None)
    with monkeypatch.context() as patch:
        patch.setattr(pane, "process", process)
        QTest.keyClick(pane.output, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
        assert process.writes == [b"\x03"]
        if alternate:
            pane.append_process_text("\rstill running")
            assert bar.value() == 0
            pane.append_process_text("\x1b[?1049l")
        pane.append_process_text("^C\r\n$ ")
        app.processEvents()
        assert pane.output.toPlainText().endswith("$ ")
        assert bar.value() == bar.maximum()
        assert pane.output.property("terminalFollowOutput") is True


def test_live_output_presents_unpainted_batch_before_next_flush(gui_window, monkeypatch) -> None:
    app, window = gui_window
    pane = _new_pane(window)
    window.add_workspace_tab(pane, "Live output", role="terminal")
    app.processEvents()
    pane.set_terminal_paint_frozen(False)
    frames = []
    repaint = pane.output_viewport.repaint

    def present():
        frames.append(pane.output.toPlainText())
        repaint()

    monkeypatch.setattr(pane.output_viewport, "repaint", present)
    for data in (b"first\r\n", b"second\r\n"):
        pane.queue_process_output(data)
        pane.flush_process_output()
    assert len(frames) == 1
    assert frames[0].endswith("first\n")
    assert pane.output.toPlainText().endswith("first\nsecond\n")
    with monkeypatch.context() as patch:
        patch.setattr(pane.output.window(), "isMinimized", lambda: True)
        patch.setattr(pane, "scroll_terminal_to_end", lambda: pytest.fail("minimized layout"))
        pane.queue_process_output(b"minimized\r\n")
        pane.flush_process_output()
        assert len(frames) == 1
        assert pane.output.toPlainText().endswith("second\nminimized\n")
        assert pane._follow_terminal_on_show
    assert pane._idle_tail_timer.isActive()
    pane.hide()
    pane._idle_tail_timer.timeout.emit()
    assert pane._follow_terminal_on_show
    pane.show()
    assert not pane._idle_tail_timer.isActive()
    assert not pane._follow_terminal_on_show
    pane.set_terminal_paint_frozen(True)
    pane.queue_process_output(b"frozen\r\n")
    pane.flush_process_output()
    assert len(frames) == 1
    pane.set_terminal_paint_frozen(False)
    app.processEvents()
    assert not pane.output.live_frame_pending


@pytest.mark.parametrize(
    "action", ["timer", "search", "copy", "select", "append", "clear", "close", "scroll", "hide", "freeze", "thaw"],
)
def test_progressive_terminal_history_is_lossless(gui_window, action) -> None:
    app, window = gui_window
    pane = _new_pane(window)
    pane.terminal_emulator.primary_reflow = False
    index = window.tabs.addTab(pane, "History")
    window.tabs.setCurrentIndex(window.tabs.addTab(_new_pane(window), "Other"))
    app.processEvents()
    pane.set_terminal_paint_frozen(False)
    pane.set_terminal_transcript("")
    pane.append_process_text("oldest\r\n" + "one\r\ntwo\r\n" * 4600 + "latest\r\n")
    expected = pane.terminal_emulator.text()
    window.tabs.setCurrentIndex(index)
    pane.set_terminal_paint_frozen(False)
    app.processEvents()
    assert pane.output.updatesEnabled()
    assert pane._pending_history_rows > pane.HISTORY_BATCH_ROWS
    assert pane.output.document().lastBlock().previous().text() == "latest"
    from PyQt6.QtGui import QPaintEvent

    pane.eventFilter(pane.output_viewport, QPaintEvent(pane.output_viewport.rect()))
    assert pane._history_timer.isActive()
    remaining = pane._pending_history_rows
    pane._restore_history_batch()
    assert pane._pending_history_rows == remaining - pane.HISTORY_BATCH_ROWS
    if action == "timer":
        while pane._pending_history_rows:
            pane._restore_history_batch()
        assert pane.output.verticalScrollBar().value() == pane.output.verticalScrollBar().maximum()
    elif action in {"hide", "freeze"}:
        remaining = pane._pending_history_rows
        assert remaining > 0
        if action == "hide":
            window.tabs.setCurrentIndex(window.tabs.count() - 1)
            assert not pane.isVisible()
            assert not pane._history_timer.isActive()
        else:
            pane.set_terminal_paint_frozen(True)
            pane.render_terminal_transcript(expected)
        pane._restore_history_batch()
        assert pane._pending_history_rows == remaining
        if action == "hide":
            window.tabs.setCurrentIndex(index)
            pane.set_terminal_paint_frozen(False)
            app.processEvents()
            pane.eventFilter(pane.output_viewport, QPaintEvent(pane.output_viewport.rect()))
            assert pane._history_timer.isActive()
            while pane._pending_history_rows:
                pane._restore_history_batch()
        else:
            pane.set_terminal_paint_frozen(False)
    elif action == "search":
        assert window.find_in_text_widget(pane.output, "oldest")
        assert pane.output.textCursor().selectedText() == "oldest"
    elif action == "thaw":
        pane.set_terminal_paint_frozen(True)
        pane.append_process_text("new-tail\r\n")
        expected += "new-tail\n"
        assert pane._pending_history_rows
        pane.set_terminal_paint_frozen(False)
        assert pane._pending_history_rows > pane.HISTORY_BATCH_ROWS
        assert pane.output.document().lastBlock().previous().text() == "new-tail"
        assert window.find_in_text_widget(pane.output, "oldest")
    elif action == "scroll":
        bar = pane.output.verticalScrollBar()
        target = bar.maximum() - 5
        previous = pane._pending_history_rows
        bar.setValue(target)
        assert bar.value() == previous + target
        assert not pane._terminal_follow_output
    elif action == "select":
        pane.output.selectAll()
        assert pane.output.textCursor().selectionEnd() == len(expected)
    elif action == "append":
        pane.append_process_text("after")
        expected += "after"
    elif action == "clear":
        pane.set_terminal_transcript("reset")
        expected = "reset"
    elif action == "close":
        pane.prepare_for_close()
        assert not pane._history_timer.isActive()
        return
    assert pane.output.toPlainText() == expected
    assert not pane._history_timer.isActive()


def _expire_output_timer(pane, payload):
    pane.queue_process_output(payload)
    assert pane._process_output_timer.isActive()
    pane._process_output_timer.stop()
    pane._process_output_timer.timeout.emit()


def test_hidden_pipe_limits_read_ahead_and_restores_it_on_show(gui_window, monkeypatch):
    from remote_ops_workspace import gui_terminal
    from remote_ops_workspace.qt_terminal_process import QtHiddenProcess

    _app, window = gui_window
    monkeypatch.setattr(
        gui_terminal, "_terminal_process_backend", lambda parent, *_: (QtHiddenProcess(parent), ""),
    )
    pane = _new_pane(window)
    pane.setParent(window)
    limit = pane.BACKGROUND_READ_AHEAD_BYTES
    block = pane.OUTPUT_RENDER_TURN_BUDGET_BYTES
    assert pane.process._read_ahead_limit == 2 * limit
    data = b"0123456789abcdef" * (limit // 4)
    pane.process._stdout.extend(data)
    received = []
    monkeypatch.setattr(pane, "append_decoded_process_output", received.append)

    pane.read_stdout()
    assert len(pane._process_output_buffer) == limit
    assert pane.process._output_paused
    pane.read_stdout()
    assert len(pane.process._stdout) == len(data) - limit
    for _ in range((limit - limit // 4) // block - 1):
        pane._process_output_timer.stop()
        pane.flush_process_output()
        assert pane.process._output_paused
        assert len(pane.process._stdout) == len(data) - limit
    pane._process_output_timer.stop()
    pane.flush_process_output()
    assert pane.process._output_paused
    assert len(pane._process_output_buffer) == limit
    assert len(pane.process._stdout) < len(data) - limit

    pane.show()
    assert pane.process._read_ahead_limit == pane.OUTPUT_BUFFER_HIGH_WATER_BYTES
    pane._process_output_timer.stop()
    pane.flush_process_output()
    assert not pane.process._output_paused and not pane.process._stdout
    for _ in range(len(data) // block):
        if not pane.process_output_pending():
            break
        pane._process_output_timer.stop()
        pane.flush_process_output()
    assert not pane.process_output_pending()
    assert b"".join(received) == data

    pane.hide()
    assert pane.process._read_ahead_limit == 2 * limit
    pane.process._stdout.extend(data)
    pane.read_stdout()
    assert pane.process._output_paused
    pane.mark_process_output_end()
    assert not pane.process._output_paused and pane._process_output_source_drained
    assert len(pane._process_output_buffer) == len(data)
    pane.reset_process_output_pipeline()


def test_hidden_standard_qprocess_keeps_normal_buffer_limits(gui_window, monkeypatch):
    from PyQt6.QtCore import QProcess

    from remote_ops_workspace import gui_terminal

    _app, window = gui_window
    monkeypatch.setattr(
        gui_terminal, "_terminal_process_backend", lambda parent, *_: (QProcess(parent), ""),
    )
    pane = _new_pane(window)
    pane.setParent(window)
    assert pane._output_read_limits() == (
        pane.OUTPUT_BUFFER_HIGH_WATER_BYTES, pane.OUTPUT_BUFFER_LOW_WATER_BYTES,
    )


def test_hidden_bulk_flushes_yield_in_arrival_order(gui_window, monkeypatch):
    _app, window = gui_window
    first, second, third = (_new_pane(window) for _ in range(3))
    for pane in (first, second, third):
        pane.setParent(window)
    received = []
    block = b"a" * first.BACKGROUND_BATCH_BYTES

    def record_first(payload):
        received.append(payload)
        _expire_output_timer(third, block + b"3")
        assert third._background_flush is timer
        assert not timer.isActive()  # A nested event loop cannot start a second drain.

    monkeypatch.setattr(first, "append_decoded_process_output", record_first)
    monkeypatch.setattr(second, "append_decoded_process_output", received.append)
    monkeypatch.setattr(third, "append_decoded_process_output", received.append)
    _expire_output_timer(first, block + b"1")
    _expire_output_timer(second, block + b"2")
    timer = first._background_flush
    assert timer is second._background_flush and timer.isActive()
    assert first.process_output_pending() and second.process_output_pending()
    first.queue_process_output(b"+")
    assert not first._process_output_timer.isActive()

    # Force a yield after exactly one pane, independent of machine speed.
    monkeypatch.setattr(timer, "SLICE_SECONDS", 0)
    timer.stop()
    timer.timeout.emit()
    assert received == [block + b"1+"]
    assert not first.process_output_pending() and timer.isActive()

    monkeypatch.setattr(timer, "SLICE_SECONDS", 60)
    timer.stop()
    timer.timeout.emit()
    assert received == [block + b"1+", block + b"2", block + b"3"]
    assert not timer.isActive()
    assert not any(pane.process_output_pending() for pane in (first, second, third))


def test_background_output_promotes_on_show_and_skips_interactive_reads(gui_window, monkeypatch):
    app, window = gui_window
    pane = _new_pane(window)
    received = []
    monkeypatch.setattr(pane, "append_decoded_process_output", received.append)
    block = b"*" * pane.BACKGROUND_BATCH_BYTES
    _expire_output_timer(pane, block)
    pane.setParent(window)
    _expire_output_timer(pane, b"prompt")
    assert received == [block, b"prompt"]
    _expire_output_timer(pane, block + b"Before show")
    timer = pane._background_flush
    pane.show()
    assert pane._background_flush is None and not timer.isActive()
    assert pane._process_output_timer.isActive()
    app.processEvents()
    _expire_output_timer(pane, block + b"Visible")
    assert received == [block, b"prompt", block + b"Before show", block + b"Visible"]
    assert not pane.process_output_pending()


def test_background_shutdown_preserves_decoder_and_trailer_order(gui_window, monkeypatch):
    app, window = gui_window
    pane = _new_pane(window)
    pane.setParent(window)
    received = []
    monkeypatch.setattr(pane, "append_process_text", received.append)
    monkeypatch.setattr(pane, "append_terminal_notice", received.append)
    first = "x" * (pane.OUTPUT_RENDER_TURN_BUDGET_BYTES - 1)
    final = "€" + "z" * pane.BACKGROUND_BATCH_BYTES
    _expire_output_timer(pane, (first + final).encode())
    timer = pane._background_flush
    pane.mark_process_output_end()
    pane.queue_process_output_trailer("[done]")
    pane.flush_process_output_now()
    assert received == [first] and not timer.isActive()
    assert pane._process_output_timer.isActive() and pane.process_output_pending()
    for _ in range(10):
        app.processEvents()
        if not pane.process_output_pending():
            break
    assert received == [first, final, "[done]"]
    assert not pane.process_output_pending()


def test_background_flush_discards_closed_reset_and_deleted_panes(gui_window, monkeypatch):
    app, window = gui_window
    from PyQt6 import sip
    from PyQt6.QtCore import QEvent

    panes = [_new_pane(window) for _ in range(5)]
    closed, reset, deleted, direct, last = panes
    received = []
    for index, pane in enumerate(panes):
        pane.setParent(window)
        monkeypatch.setattr(pane, "append_decoded_process_output", received.append)
        _expire_output_timer(pane, bytes([index]) * pane.BACKGROUND_BATCH_BYTES)
    timer = closed._background_flush
    closed.prepare_for_close()
    reset.reset_process_output_pipeline()
    deleted.deleteLater()
    app.sendPostedEvents(deleted, QEvent.Type.DeferredDelete)
    assert sip.isdeleted(deleted)
    direct.flush_process_output()
    assert len(received) == 1 and timer.isActive()
    assert all(pane._background_flush is None for pane in (closed, reset, direct))
    app.processEvents()
    assert received == [bytes([i]) * last.BACKGROUND_BATCH_BYTES for i in (3, 4)]
    assert not timer.isActive()
    assert not any(p.process_output_pending() for p in (closed, reset, direct, last))


def test_terminal_output_flush_latency_and_atomic_frame_edges(gui_window) -> None:
    _app, window = gui_window
    pane = _new_pane(window)

    pane.schedule_process_output_flush()
    assert pane.output.property("terminalOutputFlushDelayMs") == 0
    assert pane.output.property("terminalOutputFlushMode") == "next-event-turn"
    pane._process_output_timer.start(1000)
    pane.schedule_process_output_flush()
    assert pane._process_output_flush_scheduled is True
    pane._process_output_timer.stop()
    pane._process_output_flush_scheduled = False

    pane.terminal_emulator._alternate_screen = True
    pane.schedule_process_output_flush()
    assert pane.output.property("terminalOutputFlushDelayMs") == 16
    assert pane.output.property("terminalOutputFlushMode") == "alternate-screen-coalesced"
    pane._process_output_timer.stop()
    pane._process_output_flush_scheduled = False
    pane.schedule_process_output_flush(backlog=True)
    assert pane.output.property("terminalOutputFlushDelayMs") == 0
    pane._process_output_timer.stop()
    pane._process_output_flush_scheduled = False

    pane.render_terminal_transcript("one frame")
    assert pane.output.toPlainText() == "one frame"
    assert pane.output.updatesEnabled() is True
    assert pane.output.property("terminalAlternateScreenRedraw") is False
    pane.render_terminal_transcript("one frame")
    assert pane.output.toPlainText() == "one frame"


def test_terminal_render_preserves_manual_scrollback_and_ignores_stale_ansi_ranges(
    gui_window,
    monkeypatch,
) -> None:
    from remote_ops_workspace.terminal_emulation import (
        AnsiTerminalFragment,
        AnsiTextStyle,
    )

    app, window = gui_window
    pane = _new_pane(window)
    window.add_workspace_tab(pane, "render-edge", role="terminal")
    pane.set_terminal_transcript("line\n" * 300)
    app.processEvents()
    scroll_bar = pane.output.verticalScrollBar()
    assert scroll_bar.maximum() > 2
    scroll_bar.setValue(0)

    transcript = pane.terminal_emulator.feed("tail\n")
    pane.render_terminal_transcript(transcript)
    assert scroll_bar.value() == 0
    scroll_bar.setValue(scroll_bar.maximum())
    assert pane.output.property("terminalFollowOutput") is True

    stale_fragment = AnsiTerminalFragment(
        start=len(transcript) + 10,
        end=len(transcript) + 20,
        text="stale",
        style=AnsiTextStyle(bold=True),
    )
    monkeypatch.setattr(
        type(pane.terminal_emulator),
        "styled_fragments",
        lambda _emulator, **_kwargs: [stale_fragment],
    )
    pane._rendered_terminal_text = ""
    pane.render_terminal_transcript("current")
    assert pane._rendered_terminal_text == "current"


def test_terminal_event_filter_handles_empty_ime_paste_and_missing_tab_route(
    gui_window,
    monkeypatch,
) -> None:
    from PyQt6.QtCore import QEvent, QPointF, QProcess, Qt
    from PyQt6.QtGui import QFocusEvent, QInputMethodEvent, QKeyEvent, QMouseEvent

    _app, window = gui_window
    pane = _new_pane(window)
    process = _Process(QProcess.ProcessState.Running, accepted=None)
    pane.process = process

    clipboard = SimpleNamespace(text=lambda *_args: "paste-edge")
    pane._terminal_clipboard_provider = lambda: clipboard
    remembered_focus = []
    monkeypatch.setattr(
        pane,
        "window",
        lambda: SimpleNamespace(
            remember_terminal_focus=lambda previous, current: remembered_focus.append(
                (previous, current)
            )
        ),
    )
    focus_in = QFocusEvent(
        QEvent.Type.FocusIn,
        Qt.FocusReason.OtherFocusReason,
    )
    assert pane.eventFilter(pane.output, focus_in) is False
    assert remembered_focus == [(None, pane.output)]

    paste = QKeyEvent(
        QEvent.Type.KeyPress,
        Qt.Key.Key_V,
        Qt.KeyboardModifier.ControlModifier,
        "v",
    )
    assert pane.eventFilter(pane.output, paste) is True
    assert process.writes[-1] == b"paste-edge"

    empty_ime = QInputMethodEvent("", [])
    assert pane.eventFilter(pane.output, empty_ime) is False

    monkeypatch.setattr(pane, "window", lambda: SimpleNamespace())
    control_tab = QKeyEvent(
        QEvent.Type.KeyPress,
        Qt.Key.Key_Tab,
        Qt.KeyboardModifier.ControlModifier,
        "\t",
    )
    assert pane.eventFilter(pane.output, control_tab) is True
    assert process.writes[-1] == b"\t"

    position = QPointF(2, 2)
    release = QMouseEvent(
        QEvent.Type.MouseButtonRelease,
        position,
        position,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.ControlModifier,
    )
    assert pane.eventFilter(pane.output_viewport, release) is False


def test_main_window_close_confirms_detached_running_panes(gui_window, monkeypatch) -> None:
    _app, window = gui_window

    class _ProcessHandle:
        def __init__(self) -> None:
            self.killed = False
            self.closed = False

        def kill(self) -> None:
            self.killed = True

        def close(self) -> None:
            self.closed = True

    process = _ProcessHandle()
    pane = SimpleNamespace(
        is_running=lambda: not process.killed,
        prepare_for_close=lambda: None,
        process=process,
    )
    detached = object()
    window._closing_tab_widgets = [detached]
    attached = []
    monkeypatch.setattr(window, "all_terminal_panes", lambda: list(attached))
    monkeypatch.setattr(window, "terminal_panes_in", lambda widget: [pane] if widget is detached else [])

    denied = SimpleNamespace(
        accepted=False,
        ignored=False,
        accept=lambda: setattr(denied, "accepted", True),
        ignore=lambda: setattr(denied, "ignored", True),
    )
    monkeypatch.setattr(window, "confirm_stop_processes", lambda *_args: False)
    window.closeEvent(denied)
    assert denied.ignored is True
    assert process.killed is False

    accepted = SimpleNamespace(
        accepted=False,
        ignored=False,
        accept=lambda: setattr(accepted, "accepted", True),
        ignore=lambda: setattr(accepted, "ignored", True),
    )
    original_dock = window.moba_connected_dock
    window.moba_connected_dock = None
    late_process = _ProcessHandle()

    def accept_while_a_new_pane_starts(_title, count):
        assert count == 1
        attached.append(SimpleNamespace(
            is_running=lambda: not late_process.killed,
            prepare_for_close=lambda: None,
            process=late_process,
        ))
        return True

    monkeypatch.setattr(window, "confirm_stop_processes", accept_while_a_new_pane_starts)
    window.closeEvent(accepted)
    window.moba_connected_dock = original_dock
    assert accepted.accepted is True
    assert process.killed is True
    assert process.closed is True
    assert late_process.killed and late_process.closed


def test_close_window_cancels_terminal_queued_to_start(gui_window, monkeypatch):
    app, window = gui_window
    window.open_terminal_tab(TerminalPanePlan("deferred", ["unused"], "test"))
    pane = window.active_terminal_pane()
    assert pane.property("terminalStartDeferredUntilTabReady") and not pane.is_running()
    starts = []
    monkeypatch.setattr(pane, "start", lambda: starts.append(True))

    assert window.close()
    app.processEvents()
    assert pane.property("terminalClosing") and not starts


def test_terminal_fallback_io_clipboard_and_empty_pipeline_edges(
    gui_window,
    monkeypatch,
) -> None:
    from PyQt6.QtCore import QProcess

    _app, window = gui_window
    pane = _new_pane(window)

    pane.process = _Process(QProcess.ProcessState.NotRunning)
    pane.paste_text_to_terminal("", gesture="action")
    pane.paste_text_to_terminal("offline paste", gesture="action")
    assert pane.input.text() == "offline paste"
    pane.input.setText("offline command")
    pane.send_input()
    assert "process is not running" in pane.output.toPlainText()

    cmd_pane = window.new_terminal_pane(
        TerminalPanePlan(
            title="windows-shell-input",
            command=[r"C:\Windows\System32\cmd.exe"],
            source="shell",
        ),
        autostart=False,
    )
    # The pane is a Windows cmd contract even when this test runs on Linux/macOS.
    monkeypatch.setattr(terminal, "_is_native_windows", lambda: True)
    cmd_process = _Process(QProcess.ProcessState.Running, accepted=4)
    cmd_pane.process = cmd_process
    cmd_pane.input.setText("clear")
    cmd_pane.send_input()
    assert cmd_process.writes[-1] == b"cls\n"
    assert cmd_pane.input.property("terminalLastSubmittedText") == "clear"
    assert cmd_pane.input.property("terminalLastCommandSent") == "cls"
    assert cmd_pane.input.property("terminalLastCommandTranslated") is True

    notices: list[str] = []
    monkeypatch.setattr(pane, "append_text", notices.append)
    pane._secret_prompt_active = True
    pane.replay_macro_capture()
    assert "secret input" in notices[-1]
    pane._secret_prompt_active = False

    class _GenericReader:
        def __init__(self) -> None:
            self.channels = []
            self.payload: bytes | None = None

        def setReadChannel(self, channel) -> None:  # noqa: N802
            self.channels.append(channel)

        def read(self, _max_bytes: int):
            return self.payload

    generic = _GenericReader()
    pane.process = generic
    assert pane.read_process_output_chunk("stderr", 32) == b""
    generic.payload = b"generic"
    assert pane.read_process_output_chunk("stdout", 32) == b"generic"
    assert generic.channels == [
        QProcess.ProcessChannel.StandardError,
        QProcess.ProcessChannel.StandardOutput,
    ]

    class _FallbackReader:
        @staticmethod
        def readAllStandardOutput() -> bytes:  # noqa: N802
            return b"fallback"

    pane.process = _FallbackReader()
    assert pane.read_process_output_chunk("stdout", 32) == b"fallback"

    pane.reset_process_output_pipeline()
    pane._process_output_source_end_pending = False
    pane.pull_ended_process_output()
    pane._process_output_source_end_pending = True
    pane._process_output_buffer.append(
        b"x" * (pane.OUTPUT_BUFFER_LOW_WATER_BYTES + 1)
    )
    pane.pull_ended_process_output()

    pane.reset_process_output_pipeline()
    refill_calls: list[str] = []
    finish_calls: list[str] = []
    monkeypatch.setattr(pane, "refill_process_output", lambda: refill_calls.append("refill"))
    monkeypatch.setattr(
        pane,
        "finish_deferred_process_output",
        lambda: finish_calls.append("finish"),
    )
    pane.flush_process_output()
    assert refill_calls == ["refill"]
    assert finish_calls == ["finish"]

    rendered: list[str] = []
    monkeypatch.setattr(pane, "render_terminal_transcript", rendered.append)
    pane.append_terminal_notice("")
    pane.terminal_emulator._alternate_screen = True
    pane.append_terminal_notice("literal notice")
    assert rendered[-1] == pane.terminal_emulator.screen_text()

    class _RetryClipboard:
        def __init__(self) -> None:
            self.writes: list[str] = []

        def setText(self, text: str) -> None:  # noqa: N802
            self.writes.append(text)

        @staticmethod
        def text() -> str:
            return "held by another process"

    clipboard = _RetryClipboard()
    pane._terminal_clipboard_provider = lambda: clipboard
    pane.copy_command()
    assert len(clipboard.writes) == 2
    assert pane.output.property("terminalClipboardWriteRetried") is True


def test_gui_low_level_platform_dialog_and_cursor_edges(
    gui_window,
    monkeypatch,
) -> None:
    import ctypes

    from PyQt6.QtGui import QPaintEvent
    from PyQt6.QtWidgets import QApplication, QMessageBox

    from remote_ops_workspace import gui, gui_terminal, windows_conpty
    from remote_ops_workspace.models import Profile

    app, window = gui_window
    queue = gui._ByteChunkQueue()
    queue.append(b"")
    assert queue.take(1) == b""

    monkeypatch.setattr(gui.sys, "platform", "linux")
    gui.set_windows_taskbar_app_id()
    monkeypatch.setattr(gui.sys, "platform", "win32")

    def reject_taskbar_id(_app_id: str) -> None:
        raise OSError("shell policy")

    monkeypatch.setattr(
        ctypes,
        "windll",
        SimpleNamespace(
            shell32=SimpleNamespace(
                SetCurrentProcessExplicitAppUserModelID=reject_taskbar_id,
            )
        ),
        raising=False,
    )
    gui.set_windows_taskbar_app_id()

    pane = _new_pane(window)
    application_instance = gui_terminal._application_instance
    with monkeypatch.context() as context:
        context.setattr(QApplication, "instance", staticmethod(lambda: None))
        with pytest.raises(RuntimeError, match="Qt application"):
            application_instance()

    profile = Profile(
        name="background-process-edge",
        protocol="sftp",
        host="background.example.invalid",
    )
    dialog = window.create_transfer_queue_dialog(profile)
    background_process = dialog._process_factory
    monkeypatch.setattr(gui.sys, "platform", "non-windows")
    generic_process = background_process(window)
    assert generic_process.parent() is window
    generic_process.deleteLater()

    monkeypatch.setattr(gui.sys, "platform", "win32")
    monkeypatch.setattr(
        windows_conpty,
        "conpty_support",
        lambda: (_ for _ in ()).throw(OSError("controlled ConPTY probe failure")),
    )
    hidden_process = background_process(window, interactive_auth=True)
    assert type(hidden_process).__name__ == "QtHiddenProcess"
    hidden_process.deleteLater()

    literal_message_box = _closure_value(
        type(window).confirm_stop_processes,
        "_literal_message_box",
    )
    with monkeypatch.context() as context:
        context.setattr(
            QMessageBox,
            "exec",
            lambda _box: int(QMessageBox.StandardButton.Ok),
        )
        assert literal_message_box(
            window,
            QMessageBox.Icon.Information,
            "Literal",
            "<b>not markup</b>",
        ) == QMessageBox.StandardButton.Ok

    clamp_dialog = dialog.services.clamp_to_screen
    dialog_screen = _closure_value(clamp_dialog, "_dialog_screen")
    assert dialog_screen(None) is QApplication.primaryScreen()
    assert dialog_screen(SimpleNamespace(screen=lambda: None)) is QApplication.primaryScreen()
    with monkeypatch.context() as context:
        _set_closure_value(context, clamp_dialog, "_dialog_screen", lambda _parent: None)
        clamp_dialog(dialog)

    dialog.resize(100_000, 100_000)
    clamp_dialog(dialog)
    available = QApplication.primaryScreen().availableGeometry()
    assert dialog.width() <= available.width()
    assert dialog.height() <= available.height()

    event = QPaintEvent(pane.output.rect())
    pane.output.setProperty("terminalTabPaintFrozen", True)
    pane.output.paintEvent(event)
    pane.output.setProperty("terminalTabPaintFrozen", False)
    pane.output.set_remote_cursor_state(0, visible=False)
    pane.output.paintEvent(event)
    pane.output.resize(240, 80)
    pane.output.setPlainText("line\n" * 500)
    pane.output.verticalScrollBar().setValue(0)
    pane.output.set_remote_cursor_state(
        pane.output.document().characterCount() - 1,
        visible=True,
    )
    pane.output.paintEvent(event)
    app.processEvents()
    dialog.deleteLater()


def test_terminal_remaining_operator_io_and_lifecycle_edges(
    gui_window,
    monkeypatch,
) -> None:
    from PyQt6.QtCore import QProcess
    from PyQt6.QtWidgets import QMenu

    from remote_ops_workspace import gui_terminal
    from remote_ops_workspace.models import Profile

    _app, window = gui_window
    profile = Profile(
        name="shared-command-edge",
        protocol="ssh",
        host="shared.example.invalid",
        username="operator",
    )
    monkeypatch.setattr(
        gui_terminal,
        "ssh_control_path_for_profile",
        lambda _profile: "controlled-socket",
    )
    monkeypatch.setattr(
        gui_terminal,
        "ssh_command_with_control_path",
        lambda command, _path, **_kwargs: [*command, "-o", "ControlMaster=auto"],
    )
    pane = window.new_terminal_pane(
        TerminalPanePlan(
            title="remaining-terminal-edge",
            command=["ssh", "shared.example.invalid"],
            source="test",
            notes=["startup note"],
        ),
        profile=profile,
        autostart=False,
    )
    assert pane.ssh_control_path == "controlled-socket"
    assert pane.ssh_connection_key == gui_terminal.ssh_connection_key(profile)
    assert pane.plan.command[-1] == "ControlMaster=auto"

    pane._terminal_right_click_paste_generation = 9
    pane._terminal_right_click_paste_pending = True
    pane._clear_right_click_paste_suppression(9)
    assert pane._terminal_right_click_paste_pending is False

    process = _Process(QProcess.ProcessState.Running, accepted=None)
    pane.process = process

    class _SelectionClipboard:
        @staticmethod
        def supportsSelection() -> bool:  # noqa: N802
            return True

        @staticmethod
        def text(mode=None) -> str:
            return "selection-edge" if mode is not None else "clipboard-edge"

    pane._terminal_clipboard_provider = _SelectionClipboard
    pane.paste_middle_click_selection()
    assert process.writes[-1] == b"selection-edge"

    custom_menu = QMenu(pane.output)
    pane.output_context_menu_builder = lambda _pane: custom_menu
    assert pane.build_output_context_menu() is custom_menu
    assert custom_menu.property("terminalMousePasteMenuAdded") is True

    menu_calls: list[str] = []
    fake_menu = SimpleNamespace(
        exec=lambda _position: menu_calls.append("exec"),
        deleteLater=lambda: menu_calls.append("delete"),
    )
    monkeypatch.setattr(pane, "build_output_context_menu", lambda: fake_menu)
    pane.show_output_context_menu(pane.output_viewport.rect().center())
    assert menu_calls == ["exec", "delete"]

    pane.set_launch_command_echo_visible(True)
    pane.set_launch_command_echo_visible(False, rewrite_current=False)
    pane._rendered_terminal_text = "no command line here"
    pane.set_launch_command_echo_visible(False)

    pane.set_startup_preamble("", inject_current=True)
    pane.set_startup_preamble("Stable preamble", inject_current=False)
    pane._rendered_terminal_text = pane.startup_preamble + "body"
    pane.set_startup_preamble("Stable preamble", inject_current=True)
    pane._terminal_backend_warning = "controlled backend warning"
    assert "controlled backend warning" in pane.terminal_startup_context_text()

    class _StderrReader:
        @staticmethod
        def readStandardError(_max_bytes: int) -> bytes:  # noqa: N802
            return b"stderr-edge"

    pane.process = _StderrReader()
    pulled: list[tuple[str, int]] = []
    monkeypatch.setattr(
        pane,
        "pull_process_output_channel",
        lambda channel: pulled.append((channel, 1)) or (1, False),
    )
    pane.read_stderr()
    assert pulled == [("stderr", 1)]

    ended: list[str] = []
    pane._process_output_source_end_pending = True
    pane._process_output_buffer.clear()
    monkeypatch.setattr(
        pane,
        "pull_ended_process_output",
        lambda: ended.append("ended"),
    )
    pane.refill_process_output()
    assert ended == ["ended"]

    pane.setProperty("terminalClosing", True)
    pane.queue_process_output(b"ignored while closing")
    assert not pane._process_output_buffer
    pane.setProperty("terminalClosing", False)
    pane.queue_process_output_trailer("")

    monkeypatch.setattr(pane, "terminal_startup_context_text", lambda: "")
    assert pane.normalized_initial_pty_transcript("\n\nvisible") == "visible"
    assert pane.normalized_initial_prompt_transcript("ordinary transcript") == (
        "ordinary transcript"
    )
    pane.append_text("")

    class _RunningErrorProcess:
        @staticmethod
        def state():
            return QProcess.ProcessState.Running

        @staticmethod
        def errorString() -> str:  # noqa: N802
            return "controlled detail"

    pane.process = _RunningErrorProcess()
    marked: list[str] = []
    trailers: list[str] = []
    monkeypatch.setattr(pane, "mark_process_output_end", lambda: marked.append("end"))
    monkeypatch.setattr(pane, "queue_process_output_trailer", trailers.append)
    monkeypatch.setattr(pane, "flush_process_output_now", lambda: None)
    pane.on_error(QProcess.ProcessError.ReadError)
    assert marked == []
    assert "controlled detail" in trailers[-1]
    custom_menu.deleteLater()


def test_terminal_raw_input_cursor_paint_and_syntax_highlighter_edges(
    gui_window,
    monkeypatch,
) -> None:
    from PyQt6.QtCore import QProcess

    from remote_ops_workspace.models import Profile

    app, window = gui_window
    pane = _new_pane(window)
    window.add_workspace_tab(pane, "paint-edge", role="terminal")
    process = _Process(QProcess.ProcessState.NotRunning)
    pane.process = process
    appended: list[str] = []
    monkeypatch.setattr(pane, "append_text", appended.append)

    pane.send_raw_input(b"")
    pane.send_raw_input(b"ignored")
    assert "not running" in appended[-1]

    process.process_state = QProcess.ProcessState.Running
    process.accepted = None
    pane.send_raw_input(b"complete")
    assert pane.output.property("terminalLastInputBytesAccepted") == len(b"complete")
    process.accepted = 2
    pane.send_raw_input(b"partial")
    assert pane.status.property("state") == "error"
    assert "did not accept" in appended[-1]
    process.process_state = QProcess.ProcessState.NotRunning

    pane.output.setPlainText("cursor paint edge")
    pane.output.setProperty("terminalTabPaintFrozen", True)
    pane.output.viewport().update()
    app.processEvents()
    pane.output.setProperty("terminalTabPaintFrozen", False)
    pane.output.set_remote_cursor_state(1, trailing_cells=2, visible=True)
    pane.output.viewport().update()
    app.processEvents()
    pane.output.set_remote_cursor_state(0, visible=False)
    pane.output.viewport().update()
    app.processEvents()

    highlighter = type(
        window.moba_connected_dock.text_editor_highlighter
    ) if window.moba_connected_dock is not None else None
    if highlighter is None:
        window.set_design_preset("mobaxterm")
        profile = Profile(
            name="syntax-edge",
            protocol="ssh",
            host="syntax.example.invalid",
            username="operator",
        )
        panel = window.open_moba_connected_session_tab(
            profile,
            TerminalPanePlan(title="syntax-edge", command=[], source="test"),
        )
        dock = window.moba_connected_dock
        assert dock is not None
        highlighter_instance = dock.text_editor_highlighter
    else:
        panel = None
        dock = window.moba_connected_dock
        assert dock is not None
        highlighter_instance = dock.text_editor_highlighter
    highlighter_type = type(highlighter_instance)
    for syntax in (
        "json",
        "javascript",
        "typescript",
        "shell",
        "powershell",
        "ssh-config",
        "ini",
        "systemd",
        "nginx",
        "log",
        "plain",
    ):
        assert highlighter_type.patterns_for_syntax(syntax)
    highlighter_instance.patterns = highlighter_type.patterns_for_syntax("log")
    highlighter_instance.highlightBlock("error 42")
    if panel is not None:
        dock.shutdown_runtime()


def test_close_other_tabs_preserves_special_and_selected_tabs(gui_window, monkeypatch) -> None:
    from PyQt6.QtWidgets import QWidget

    _app, window = gui_window
    monkeypatch.setattr(window, "open_local_terminal_tab", lambda: None)
    keep = window.add_workspace_tab(QWidget(), "keep", role="session")
    close_a = window.add_workspace_tab(QWidget(), "close-a", role="session")
    window.add_workspace_tab(QWidget(), "+", role="new-session")
    close_b = window.add_workspace_tab(QWidget(), "close-b", role="terminal")
    closed: list[int] = []
    monkeypatch.setattr(window, "close_tab", closed.append)
    window.close_other_tabs(keep)
    assert closed == [close_b, close_a]


def test_tab_transition_cycle_and_finished_shell_lifecycle_edges(
    gui_window,
) -> None:
    from PyQt6.QtWidgets import QSplitter

    app, window = gui_window

    class _Selector:
        def __init__(self, count: int, current: int = 0) -> None:
            self._count = count
            self._current = current
            self.selected: list[int] = []

        def count(self) -> int:
            return self._count

        def currentIndex(self) -> int:  # noqa: N802
            return self._current

        def setCurrentIndex(self, index: int) -> None:  # noqa: N802
            self.selected.append(index)

    cycle_design_preset = type(window).cycle_design_preset
    empty_selector = _Selector(0)
    cycle_design_preset(SimpleNamespace(design_select=empty_selector))
    assert empty_selector.selected == []
    populated_selector = _Selector(3, 1)
    cycle_design_preset(SimpleNamespace(design_select=populated_selector))
    assert populated_selector.selected == [2]

    closed: list[int] = []
    close_current_tab = type(window).close_current_tab
    close_current_tab(
        SimpleNamespace(
            tabs=SimpleNamespace(currentIndex=lambda: -1),
            close_tab=closed.append,
        )
    )
    close_current_tab(
        SimpleNamespace(
            tabs=SimpleNamespace(currentIndex=lambda: 4),
            close_tab=closed.append,
        )
    )
    assert closed == [4]

    class _BrokenPane:
        @staticmethod
        def is_running() -> bool:
            raise RuntimeError("deleted pane")

    close_finished_shell_tab = type(window).close_finished_shell_tab
    close_owner = SimpleNamespace(
        tabs=SimpleNamespace(indexOf=lambda _pane: 2),
        tab_role=lambda _index: "tool",
        close_tab=closed.append,
    )
    close_finished_shell_tab(close_owner, _BrokenPane())

    class _Pane:
        def __init__(self, *, running: bool, closing: bool = False) -> None:
            self.running = running
            self.closing = closing

        def is_running(self) -> bool:
            return self.running

        def property(self, _key: str) -> bool:
            return self.closing

    close_finished_shell_tab(close_owner, _Pane(running=True))
    close_finished_shell_tab(close_owner, _Pane(running=False, closing=True))
    close_finished_shell_tab(close_owner, _Pane(running=False))
    assert closed == [4]
    close_owner.tab_role = lambda _index: "terminal"
    close_finished_shell_tab(close_owner, _Pane(running=False))
    assert closed == [4, 2]

    class _Layout:
        def __init__(self) -> None:
            self.activations = 0

        def activate(self) -> None:
            self.activations += 1

    class _Tabs:
        def __init__(self, current) -> None:
            self.current = current
            self.layout_object = _Layout()
            self.properties: dict[str, object] = {}
            self.updates: list[bool] = []

        def currentWidget(self):  # noqa: N802
            return self.current

        def layout(self):
            return self.layout_object

        @staticmethod
        def updateGeometry() -> None:  # noqa: N802
            return None

        def setProperty(self, key: str, value: object) -> None:  # noqa: N802
            self.properties[key] = value

        def property(self, key: str) -> object:
            return self.properties.get(key)

        def setUpdatesEnabled(self, enabled: bool) -> None:  # noqa: N802
            self.updates.append(enabled)

    transition = 7
    fake_tabs = _Tabs(None)
    fake_tabs.setProperty("terminalTabTransitionActive", True)
    frozen: list[bool] = []
    transition_owner = SimpleNamespace(
        _tab_transition_generation=transition,
        _tab_finish_timer=SimpleNamespace(stop=lambda: None),
        tabs=fake_tabs,
        configure_product_connected_chrome=lambda: None,
        refresh_moba_left_dock_for_current_tab=lambda: None,
        terminal_panes_in=lambda _widget: [],
        set_terminal_tab_paint_frozen=frozen.append,
    )
    finish_tab_transition = type(window).finish_tab_transition
    finish_tab_transition(transition_owner, transition - 1)
    assert fake_tabs.layout_object.activations == 0
    finish_tab_transition(transition_owner, transition)
    assert fake_tabs.layout_object.activations == 1
    assert fake_tabs.properties["terminalTabGeometryStabilized"] is False

    splitter = QSplitter()
    splitter.resize(320, 180)
    splitter.show()
    app.processEvents()
    fake_tabs.current = splitter
    fake_tabs.setProperty("terminalTabTransitionActive", True)
    transition_owner.terminal_panes_in = lambda _widget: [splitter]
    finish_tab_transition(transition_owner, transition)
    assert fake_tabs.properties["terminalTabGeometryStabilized"] is True
    assert frozen == [False, False]
    assert fake_tabs.updates == [True, True]
    splitter.deleteLater()


def test_open_sftp_context_item_handles_empty_and_detached_rows(gui_window) -> None:
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QFrame, QTreeWidgetItem

    _app, window = gui_window
    window.open_sftp_context_item(None)
    blank = QTreeWidgetItem(["   "])
    window.open_sftp_context_item(blank)
    assert window.property("termiusNativeSftpOpenedItem") is None

    detached = QTreeWidgetItem(["detached.log"])
    detached.setData(0, Qt.ItemDataRole.UserRole, "file")
    window.open_sftp_context_item(detached)
    assert window.property("termiusNativeSftpOpenedItem") == "detached.log"
    assert window.property("termiusNativeSftpOpenedKind") == "file"

    surface = QFrame(window)
    surface.setObjectName("termiusNativeSftpSurface")
    attached = QTreeWidgetItem(["attached"])
    attached.setData(0, Qt.ItemDataRole.UserRole, "directory")
    window.open_sftp_context_item(attached)
    assert surface.property("termiusNativeSftpOpenedItem") == "attached"
    assert surface.property("termiusNativeSftpOpenedKind") == "directory"


def test_process_finish_confirmation_and_expired_status_edges(
    gui_window,
    monkeypatch,
) -> None:
    import time

    from PyQt6.QtWidgets import QMessageBox

    _app, window = gui_window
    status_updates: list[str] = []

    class _Pane:
        def __init__(self, *, auto_close: bool, closing: bool) -> None:
            self.auto_close = auto_close
            self.closing = closing

        def property(self, key: str):
            if key == "terminalAutoCloseOnCleanExit":
                return self.auto_close
            if key == "terminalClosing":
                return self.closing
            return None

    owner = SimpleNamespace(update_session_status=lambda: status_updates.append("status"))
    process_finished = type(window).handle_terminal_process_finished
    process_finished(owner, _Pane(auto_close=True, closing=False), 1)
    process_finished(owner, _Pane(auto_close=False, closing=False), 0)
    process_finished(owner, _Pane(auto_close=True, closing=True), 0)
    assert status_updates == ["status", "status", "status"]

    answers = iter(
        [
            QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        ]
    )
    prompts: list[tuple[str, str]] = []

    def message_box(_parent, _icon, title, text, **_kwargs):
        prompts.append((title, text))
        return next(answers)

    _set_closure_value(
        monkeypatch,
        type(window).confirm_stop_processes,
        "_literal_message_box",
        message_box,
    )
    assert window.confirm_stop_processes("Controlled close", 2) is False
    assert window.confirm_stop_processes("Controlled close", 2) is True
    assert prompts == [
        ("Controlled close", "Stop 2 running process pane(s)?"),
        ("Controlled close", "Stop 2 running process pane(s)?"),
    ]

    window._status_message_override = "expired"
    window._status_message_override_deadline = time.monotonic() - 1
    monkeypatch.setattr(window, "running_terminal_panes", lambda: [object()])
    window.update_session_status()
    assert window._status_message_override is None
    assert window.statusBar().currentMessage() == "Running process panes: 1"
    monkeypatch.setattr(window, "running_terminal_panes", lambda: [])
    window.update_session_status()
    assert window.statusBar().currentMessage() == "No running process panes"


def test_terminal_output_backpressure_empty_payload_and_initial_transcript_edges(
    gui_window,
    monkeypatch,
) -> None:
    _app, window = gui_window
    pane = _new_pane(window)
    pause_calls: list[bool] = []
    monkeypatch.setattr(
        pane,
        "set_process_output_read_paused",
        pause_calls.append,
    )
    pane._process_output_buffer.append(
        b"x" * (pane.OUTPUT_BUFFER_LOW_WATER_BYTES + 1)
    )

    pane.refill_process_output()

    assert pause_calls == []
    pane._process_output_buffer.clear()
    pane.queue_process_output(b"")
    assert not pane._process_output_buffer

    monkeypatch.setattr(
        pane,
        "terminal_startup_context_text",
        lambda: "controlled startup context",
    )
    assert pane.normalized_initial_pty_transcript("\n\nvisible output") == (
        "visible output"
    )


def test_empty_decoded_process_output_is_ignored(gui_window, monkeypatch) -> None:
    _app, window = gui_window
    pane = _new_pane(window)
    appended: list[str] = []
    monkeypatch.setattr(pane, "append_process_text", appended.append)

    type(pane).append_decoded_process_output(pane, b"")

    assert appended == []


def test_remaining_terminal_window_lifecycle_and_deferred_transition_edges(
    gui_window,
    monkeypatch,
) -> None:
    from PyQt6.QtWidgets import QWidget

    from remote_ops_workspace import gui_terminal_lifecycle, gui_workspace_tabs

    _app, window = gui_window

    class _Signal:
        def __init__(self) -> None:
            self.callbacks: list[object] = []

        def connect(self, callback) -> None:
            self.callbacks.append(callback)

    class _ErrorProcess:
        def __init__(self) -> None:
            self.started = _Signal()
            self.errorOccurred = _Signal()
            self.finished = _Signal()

        @staticmethod
        def errorString() -> str:  # noqa: N802
            return "controlled synchronous startup failure"

    class _FakePane:
        def __init__(self, _plan, *, profile=None, autostart=True) -> None:
            self.profile = profile
            self.autostart = autostart
            self.process = _ErrorProcess()
            self.macroRecordingChanged = _Signal()
            self.properties: dict[str, object] = {}

        def setProperty(self, key: str, value) -> None:  # noqa: N802
            self.properties[key] = value

        @staticmethod
        def is_running() -> bool:
            return False

    status_updates: list[str] = []
    monkeypatch.setattr(
        window,
        "apply_terminal_mouse_paste_policy_for_design",
        lambda *_args: None,
    )
    monkeypatch.setattr(
        window,
        "update_session_status",
        lambda: status_updates.append("updated"),
    )
    with monkeypatch.context() as scoped:
        scoped.setattr(gui_terminal_lifecycle, "TerminalPane", _FakePane)
        fake_pane = window.new_terminal_pane(
            TerminalPanePlan(title="startup-error", command=[], source="test"),
            autostart=False,
        )
    assert fake_pane.process.errorString()
    assert fake_pane.macroRecordingChanged.callbacks == [window.refresh_moba_recording_ribbon]
    assert status_updates == ["updated"]

    class _DisposedPane:
        @staticmethod
        def property(_key: str):
            raise RuntimeError("deleted")

    type(window).handle_terminal_process_finished(
        SimpleNamespace(update_session_status=lambda: None),
        _DisposedPane(),
        0,
    )

    missing_widget_owner = SimpleNamespace(
        tabs=SimpleNamespace(count=lambda: 1, widget=lambda _index: None),
        terminal_panes_in=lambda _widget: [],
    )
    assert type(window).all_terminal_panes(missing_widget_owner) == []
    window.finish_closing_tab(QWidget())

    scheduled: list[object] = []

    class _TransitionTabs:
        def __init__(self) -> None:
            self.properties: dict[str, object] = {}

        def setProperty(self, key: str, value) -> None:  # noqa: N802
            self.properties[key] = value

        @staticmethod
        def setUpdatesEnabled(_enabled: bool) -> None:  # noqa: N802
            return None

        @staticmethod
        def currentIndex() -> int:  # noqa: N802
            return 2

        @staticmethod
        def currentWidget():  # noqa: N802
            return QWidget()

    deferred_pane = QWidget()
    deferred_pane.setProperty("terminalStartDeferredUntilTabReady", True)
    timer_events: list[str] = []
    transition_owner = SimpleNamespace(
        _tab_transition_generation=0,
        _tab_prepaint_timer=SimpleNamespace(stop=lambda: timer_events.append("stop prepaint")),
        _tab_finish_timer=SimpleNamespace(
            stop=lambda: timer_events.append("stop finish"),
            start=lambda _delay: timer_events.append("start finish"),
        ),
        _tab_focus_timer=SimpleNamespace(
            stop=lambda: timer_events.append("stop focus"),
            start=lambda _delay: timer_events.append("start focus"),
        ),
        tabs=_TransitionTabs(),
        moba_tab_guard=False,
        set_terminal_tab_paint_frozen=lambda _frozen: None,
        configure_product_connected_chrome=lambda: None,
        refresh_moba_left_dock_for_current_tab=lambda: None,
        active_terminal_pane=lambda: deferred_pane,
        tab_role=lambda _index: "terminal",
        current_design_id=lambda: "native",
        apply_interaction_state_tab_status=lambda *_args: None,
        finish_tab_transition=lambda _transition: None,
        start_deferred_terminal_pane_if_current=lambda *_args: None,
    )
    fake_timer = SimpleNamespace(
        singleShot=lambda _delay, callback: scheduled.append(callback),
    )
    with monkeypatch.context() as scoped:
        scoped.setattr(gui_workspace_tabs, "QTimer", fake_timer)
        type(window).handle_tab_changed(transition_owner, 2)
        assert timer_events == ["stop prepaint", "stop finish", "stop focus", "start finish", "start focus"]
        assert len(scheduled) == 1
        assert transition_owner._tab_focus_request == (1, deferred_pane)

        # A selection can change reentrantly while the outgoing pane is frozen.
        timer_events.clear()
        transition_owner.set_terminal_tab_paint_frozen = (
            lambda _frozen: setattr(transition_owner, "_tab_transition_generation", 3)
        )
        type(window).handle_tab_changed(transition_owner, 2)
        assert timer_events == ["stop prepaint", "stop finish", "stop focus"]
        assert transition_owner._tab_focus_request is None

    unrelated = QWidget()
    start_owner = SimpleNamespace(
        _tab_transition_generation=transition_owner._tab_transition_generation,
        tabs=SimpleNamespace(
            currentIndex=lambda: 2,
            currentWidget=lambda: unrelated,
        ),
    )
    deferred_pane.setProperty("terminalClosing", False)
    deferred_pane.is_running = lambda: False
    type(window).start_deferred_terminal_pane_if_current(
        start_owner,
        deferred_pane,
        2,
    )


def test_terminal_tab_status_non_moba_connected_refresh_and_home_recovery(
    gui_window,
    monkeypatch,
) -> None:
    from remote_ops_workspace.models import Profile

    _app, window = gui_window
    monkeypatch.setattr(
        window,
        "start_terminal_pane_when_active",
        lambda *_args: None,
    )
    window.open_terminal_tab(
        TerminalPanePlan(title="status-edge", command=[], source="test"),
        tab_title="Status edge",
        tab_status="connected",
    )
    status_index = window.find_tab_by_label("Status edge")
    assert status_index >= 0
    assert "connected" in window.literal_tab_tooltip(status_index)

    refreshed: list[str] = []
    monkeypatch.setattr(
        window,
        "refresh_moba_left_dock_for_current_tab",
        lambda: refreshed.append("refresh"),
    )
    profile = Profile(
        name="non-moba-connected",
        protocol="ssh",
        host="non-moba-connected.example.invalid",
    )
    panel = window.open_moba_connected_session_tab(
        profile,
        TerminalPanePlan(title="non-moba-connected", command=[], source="test"),
    )
    assert panel.moba_connected_state.profile_name == profile.name
    assert refreshed

    home_index = window.find_tab_by_role("home")
    assert home_index >= 0
    home = window.tabs.widget(home_index)
    window.tabs.removeTab(home_index)
    added_home: list[bool | None] = []
    monkeypatch.setattr(
        window,
        "add_welcome_tab",
        lambda *, select=None: added_home.append(select),
    )
    monkeypatch.setattr(window, "current_design_is_moba", lambda: True)
    window.close_tab(status_index if status_index < window.tabs.count() else 0)
    assert added_home == [None]
    if home is not None:
        home.deleteLater()


def test_remaining_terminal_pipeline_branch_outcomes(
    gui_window,
    monkeypatch,
) -> None:
    from remote_ops_workspace import gui, windows_conpty
    from remote_ops_workspace.models import Profile

    _app, window = gui_window
    profile = Profile(
        name="background-fallback-edge",
        protocol="sftp",
        host="background-fallback.example.invalid",
    )
    dialog = window.create_transfer_queue_dialog(profile)
    background_process = dialog._process_factory
    with monkeypatch.context() as scoped:
        scoped.setattr(gui.sys, "platform", "win32")
        scoped.setattr(
            windows_conpty,
            "conpty_support",
            lambda: SimpleNamespace(supported=False),
        )
        process = background_process(window, interactive_auth=True)
    assert type(process).__name__ == "QtHiddenProcess"
    process.deleteLater()
    dialog.deleteLater()

    pane = _new_pane(window)
    pane.output.setTextCursor(pane.output.textCursor())
    pane.copy_terminal_selection()
    assert pane.output.property("terminalLastCopiedText") is None

    pane.reset_process_output_pipeline()
    pane._process_output_source_end_pending = True
    pane._process_output_source_drained = False
    channel_results = iter([(0, True), (1, False)])
    monkeypatch.setattr(
        pane,
        "pull_process_output_channel",
        lambda _channel: next(channel_results),
    )
    pane.pull_ended_process_output()
    assert pane._process_output_source_drained is False

    pane.reset_process_output_pipeline()
    pane._process_output_buffer.append(
        b"x"
        * (
            pane.OUTPUT_BUFFER_LOW_WATER_BYTES
            + pane.OUTPUT_SYNC_DRAIN_BUDGET_BYTES
            + 1
        )
    )
    refills: list[str] = []
    scheduled: list[bool] = []
    monkeypatch.setattr(pane, "append_decoded_process_output", lambda _payload: None)
    monkeypatch.setattr(pane, "refill_process_output", lambda: refills.append("refill"))
    monkeypatch.setattr(
        pane,
        "schedule_process_output_flush",
        lambda *, backlog=False: scheduled.append(backlog),
    )
    pane.flush_process_output_now()
    assert refills == []
    assert scheduled == [True]

    pane.reset_process_output_pipeline()
    decoded: list[str] = []
    with monkeypatch.context() as scoped:
        scoped.setattr(pane, "append_process_text", decoded.append)
        pane.append_decoded_process_output(b"\xc5")
    assert decoded == []
    pane.reset_process_output_pipeline()

    pane._process_output_source_end_pending = True
    pane._process_output_source_drained = False

    def mark_drained() -> None:
        pane._process_output_source_drained = True

    monkeypatch.setattr(pane, "pull_ended_process_output", mark_drained)
    pane.finish_deferred_process_output()
    assert pane._process_output_source_drained is True

    rendered: list[str] = []
    pane._pty_initial_clear_pending = True
    pane.terminal_emulator._alternate_screen = False
    monkeypatch.setattr(
        type(pane.terminal_emulator),
        "feed",
        lambda _self, _text, *, cache_styles=True: "visible",
    )
    monkeypatch.setattr(pane, "is_initial_conpty_screen_clear", lambda _text: False)
    monkeypatch.setattr(pane, "terminal_startup_context_text", lambda: "")
    monkeypatch.setattr(pane, "normalized_initial_pty_transcript", lambda text: text)
    monkeypatch.setattr(pane, "normalized_initial_prompt_transcript", lambda text: text)
    monkeypatch.setattr(pane, "render_terminal_transcript", rendered.append)
    pane.append_process_text("visible")
    assert rendered == ["visible"]
    rendered.clear()
    type(pane).append_decoded_process_output(pane, b"")
    assert rendered == []


def test_stop_and_window_close_process_optional_close_edges(
    gui_window,
    monkeypatch,
) -> None:
    from types import SimpleNamespace

    from PyQt6.QtWidgets import QWidget

    _app, window = gui_window

    class _StoppedPane:
        @staticmethod
        def request_stop(*, policy) -> bool:
            assert policy == window.CLOSE_STOP_POLICY
            return False

    before = window.log.toPlainText()
    window.stop_terminal_panes([_StoppedPane()])
    assert window.log.toPlainText() == before

    background_tab = QWidget()
    background_index = window.add_workspace_tab(
        background_tab,
        "Background close edge",
        select=False,
        role="session",
    )
    assert background_index != window.tabs.currentIndex()
    window.close_tab(background_index)
    assert window.tabs.indexOf(background_tab) == -1

    killed: list[str] = []
    prepared: list[str] = []
    pane = SimpleNamespace(
        process=SimpleNamespace(
            kill=lambda: killed.append("kill"),
            close="not-callable",
        ),
        is_running=lambda: True,
        prepare_for_close=lambda: prepared.append("prepare"),
    )
    original_panes = window.all_terminal_panes
    original_confirm = window.confirm_stop_processes
    monkeypatch.setattr(window, "all_terminal_panes", lambda: [pane])
    monkeypatch.setattr(window, "confirm_stop_processes", lambda *_args: True)

    class _Event:
        accepted = False

        def accept(self) -> None:
            self.accepted = True

        @staticmethod
        def ignore() -> None:
            raise AssertionError("close should not be ignored")

    event = _Event()
    window.closeEvent(event)
    assert event.accepted is True
    assert prepared == ["prepare"]
    assert killed == ["kill"]
    monkeypatch.setattr(window, "all_terminal_panes", original_panes)
    monkeypatch.setattr(window, "confirm_stop_processes", original_confirm)


def test_shared_terminal_component_keeps_two_window_ownership_independent(
    monkeypatch,
    tmp_path,
    request,
) -> None:
    """Real Qt ownership with controlled processes; no external process launch."""

    import sys

    def checkpoint(phase):
        callback = getattr(request.node, "_row_ownership_checkpoint", None)
        if callable(callback):
            callback(phase)

    if "QT_QPA_PLATFORM" not in os.environ:
        monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("ROW_HOME", str(tmp_path / "row-home"))
    pytest.importorskip("PyQt6")
    from PyQt6 import sip
    from PyQt6.QtCore import QCoreApplication, QEvent, QProcess

    from remote_ops_workspace import gui, gui_connected, gui_terminal, gui_workspace
    from remote_ops_workspace.models import Profile

    callback_errors = []
    previous_exception_hook = sys.excepthook

    def record_callback_exception(error_type, error, traceback):
        callback_errors.append(True)
        previous_exception_hook(error_type, error, traceback)

    monkeypatch.setattr(sys, "excepthook", record_callback_exception)
    checkpoint("test-before-first-window")
    app, first = gui.create_main_window(
        ["gui-terminal-first-window"],
        show=False,
        preview_samples=False,
    )
    checkpoint("test-first-window-created")
    second = None
    callbacks: list[str] = []

    class _ControlledProcess(QProcess):
        def __init__(self, parent, *, running=True) -> None:
            super().__init__(parent)
            self.observed_state = (
                QProcess.ProcessState.Running if running else QProcess.ProcessState.NotRunning
            )
            self.start_requests = 0
            self.kill_requests = 0
            self.close_requests = 0

        def state(self):
            return self.observed_state

        def start(self, *_args, **_kwargs) -> None:
            self.start_requests += 1
            self.observed_state = QProcess.ProcessState.Running

        def kill(self) -> None:
            self.kill_requests += 1
            self.observed_state = QProcess.ProcessState.NotRunning

        def close(self) -> None:
            self.close_requests += 1
            self.observed_state = QProcess.ProcessState.NotRunning

    def controlled_backend(parent, _plan, _profile):
        return _ControlledProcess(parent), ""

    def controlled_background_backend(parent, *, interactive_auth=False):
        return _ControlledProcess(parent, running=False)

    monkeypatch.setattr(gui_terminal, "_terminal_process_backend", controlled_backend)
    monkeypatch.setattr(gui_connected, "_background_process", controlled_background_backend)
    monkeypatch.setattr(first, "update_session_status", lambda: callbacks.append("first"))
    monkeypatch.setattr(first, "confirm_stop_processes", lambda *_args: True)
    try:
        checkpoint("test-before-second-window")
        second_app, second = gui.create_main_window(
            ["gui-terminal-second-window"],
            show=False,
            preview_samples=False,
        )
        checkpoint("test-second-window-created")
        monkeypatch.setattr(second, "update_session_status", lambda: callbacks.append("second"))
        monkeypatch.setattr(second, "confirm_stop_processes", lambda *_args: True)
        assert second_app is app
        first.set_design_preset("mobaxterm")
        second.set_design_preset("mobaxterm")
        # Shared workspace classes must retain distinct Qt parents and callbacks.
        first_tabs, second_tabs = first.tabs, second.tabs
        first_bar, second_bar = first.moba_tab_bar, second.moba_tab_bar
        assert type(first_tabs) is type(second_tabs) is gui_workspace.ResponsiveWorkspaceTabs
        assert type(first_bar) is type(second_bar) is gui_workspace.MobaWorkspaceTabBar
        assert first.isAncestorOf(first_tabs) and not second.isAncestorOf(first_tabs)
        assert second.isAncestorOf(second_tabs) and not first.isAncestorOf(second_tabs)
        assert first_bar.parent() is first_tabs and second_bar.parent() is second_tabs
        assert first_tabs.tab_switch_prepare_handler.__self__ is first
        assert second_tabs.tab_switch_prepare_handler.__self__ is second
        assert first_bar.tab_switch_prepare_handler.__self__ is first
        assert second_bar.tab_switch_prepare_handler.__self__ is second
        assert first_bar.special_tab_handler.__self__ is first
        assert second_bar.special_tab_handler.__self__ is second
        first_labels = first.findChildren(gui_workspace.MobaRailLabel)
        second_labels = second.findChildren(gui_workspace.MobaRailLabel)
        assert first_labels and len(first_labels) == len(second_labels)
        for owner, other, labels in ((first, second, first_labels), (second, first, second_labels)):
            for label in labels:
                assert owner.isAncestorOf(label) and not other.isAncestorOf(label)
                assert owner.isAncestorOf(label.button) and not other.isAncestorOf(label.button)
        assert first_labels[0].rail_text_pixmap() is not second_labels[0].rail_text_pixmap()
        first.resize(1024, 720)
        first.show()
        second.resize(1024, 720)
        second.show()
        panels = [
            window.open_moba_connected_session_tab(
                Profile(name=title, protocol="ssh", host="ownership.invalid", username="test"),
                TerminalPanePlan(title=title, command=[], source="test"),
            )
            for window, title in ((first, "first-owned"), (second, "second-owned"))
        ]
        panes = [panel.terminal_pane for panel in panels]
        first_panel, second_panel = panels
        first_dock, second_dock = first.moba_connected_dock, second.moba_connected_dock
        assert first_dock is not None and second_dock is not None
        assert type(first_panel) is not type(second_panel)
        assert type(first_dock) is not type(second_dock)
        assert first.isAncestorOf(first_panel) and not second.isAncestorOf(first_panel)
        assert second.isAncestorOf(second_panel) and not first.isAncestorOf(second_panel)
        assert first.isAncestorOf(first_dock) and not second.isAncestorOf(first_dock)
        assert second.isAncestorOf(second_dock) and not first.isAncestorOf(second_dock)
        assert first_dock.main_window() is first
        assert second_dock.main_window() is second
        # A dock created by the first factory rejects the other factory's window.
        first_dock.setParent(second_dock.parentWidget())
        try:
            assert first_dock.main_window() is None
        finally:
            first.moba_left_stack.addWidget(first_dock)
            first.moba_left_stack.setCurrentWidget(first_dock)
        assert first_dock.main_window() is first
        for process_name in ("monitoring_process", "sftp_refresh_process", "text_editor_process"):
            first_process = getattr(first_dock, process_name)
            second_process = getattr(second_dock, process_name)
            assert isinstance(first_process, _ControlledProcess)
            assert isinstance(second_process, _ControlledProcess)
            assert first_process is not second_process
            assert first_process.parent() is first_dock
            assert second_process.parent() is second_dock
        for timer_name in ("monitoring_refresh_timer", "background_state_activation_timer", "text_editor_timeout"):
            first_timer = getattr(first_dock, timer_name)
            second_timer = getattr(second_dock, timer_name)
            assert first_timer is not second_timer
            assert first_timer.parent() is first_dock
            assert second_timer.parent() is second_dock
        assert first_dock.monitoring_output_buffer is not second_dock.monitoring_output_buffer
        assert first_dock.sftp_refresh_output_buffer is not second_dock.sftp_refresh_output_buffer
        assert first_panel.moba_terminal_context_pane(panes[0].output) is panes[0]
        assert second_panel.moba_terminal_context_pane(panes[1].output) is panes[1]
        app.processEvents()
        checkpoint("test-panes-created")
        first_pane, second_pane = panes
        assert type(first_pane) is type(second_pane) is gui_terminal.TerminalPane
        assert type(first_pane.output) is type(second_pane.output) is gui_terminal.TerminalTextEdit
        assert first.isAncestorOf(first_pane) and not second.isAncestorOf(first_pane)
        assert second.isAncestorOf(second_pane) and not first.isAncestorOf(second_pane)
        assert first.all_terminal_panes() == [first_pane]
        assert second.all_terminal_panes() == [second_pane]
        assert first_pane.process is not second_pane.process
        assert first_pane.process.parent() is first_pane
        assert second_pane.process.parent() is second_pane
        assert first_pane._authentication_change_handler.__self__ is first
        assert second_pane._authentication_change_handler.__self__ is second
        for timer_name in ("_stop_timer", "_process_output_timer", "_terminal_resize_timer"):
            first_timer = getattr(first_pane, timer_name)
            second_timer = getattr(second_pane, timer_name)
            assert first_timer is not second_timer
            assert first_timer.parent() is first_pane
            assert second_timer.parent() is second_pane
        assert first_pane.terminal_emulator is not second_pane.terminal_emulator
        assert first_pane._process_output_buffer is not second_pane._process_output_buffer
        first_pane.append_text("first transcript only\n")
        second_pane.append_text("second transcript only\n")
        assert "first transcript only" not in second_pane.output.toPlainText()
        assert "second transcript only" not in first_pane.output.toPlainText()
        first_pane.start_macro_capture()
        assert first_pane.macro_capture_state is not None
        assert second_pane.macro_capture_state is None
        second_pane.start_macro_capture()
        assert second_pane.macro_capture_state is not first_pane.macro_capture_state
        second_capture = second_pane.macro_capture_state
        callbacks.clear()
        first_pane.process.started.emit()
        assert callbacks == ["first"]
        callbacks.clear()
        second_pane.process.started.emit()
        assert callbacks == ["second"]
        first_pane._stop_timer.start(60_000)
        second_pane._stop_timer.start(60_000)
        second_output = second_pane.output.toPlainText()
        # Exercise real Qt cleanup with active controlled helpers, without SSH.
        process_names = ("monitoring_process", "sftp_refresh_process", "text_editor_process")
        timer_names = (
            "monitoring_refresh_timer",
            "background_auth_retry_timer",
            "background_state_activation_timer",
            "sftp_refresh_timeout",
            "sftp_auth_probe_timer",
            "text_editor_timeout",
            "text_editor_auth_probe_timer",
        )
        first_helpers = [getattr(first_dock, name) for name in process_names]
        second_helpers = [getattr(second_dock, name) for name in process_names]
        first_helper_timers = [getattr(first_dock, name) for name in timer_names]
        second_helper_timers = [getattr(second_dock, name) for name in timer_names]
        for process in (*first_helpers, *second_helpers):
            assert process.start_requests == 0
            process.observed_state = QProcess.ProcessState.Running
            assert process.kill_requests == 0 and process.close_requests == 0
        for timer in (*first_helper_timers, *second_helper_timers):
            timer.start(60_000)
            assert timer.isActive()
        first_dock.monitoring_output_buffer.extend(b"first helper buffer")
        second_dock.monitoring_output_buffer.extend(b"second helper buffer")
        second_helper_buffer = bytes(second_dock.monitoring_output_buffer)
        checkpoint("test-before-first-close")
        assert first.close()
        checkpoint("test-first-window-closed")
        assert first_dock.runtime_shutting_down is True
        assert second_dock.runtime_shutting_down is False
        assert not first_dock.monitoring_refresh_timer.isActive()
        assert not first_dock.background_state_activation_timer.isActive()
        for process in first_helpers:
            assert process.kill_requests == 1 and process.close_requests == 1
            assert process.state() == QProcess.ProcessState.NotRunning
        for process in second_helpers:
            assert process.kill_requests == 0 and process.close_requests == 0
            assert process.state() == QProcess.ProcessState.Running
        assert all(not timer.isActive() for timer in first_helper_timers)
        assert all(timer.isActive() for timer in second_helper_timers)
        assert bytes(second_dock.monitoring_output_buffer) == second_helper_buffer
        assert first_pane.process.kill_requests == 1
        assert first_pane.process.close_requests == 1
        assert not first_pane._stop_timer.isActive()
        assert not first_pane._process_output_timer.isActive()
        assert second_pane.process.kill_requests == 0
        assert second_pane.process.close_requests == 0
        assert second_pane.process.state() == QProcess.ProcessState.Running
        assert second_pane._stop_timer.isActive()
        assert second_pane.property("terminalClosing") is not True
        assert second_pane.output.toPlainText() == second_output
        assert second_pane.macro_capture_state is second_capture
        checkpoint("test-before-first-delete")
        first.deleteLater()
        checkpoint("test-before-first-deferred-delete")
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        checkpoint("test-after-first-deferred-delete")
        checkpoint("test-before-first-process-events")
        app.processEvents()
        checkpoint("test-first-delete-events-completed")
        assert sip.isdeleted(first)
        assert sip.isdeleted(first_panel) and sip.isdeleted(first_dock)
        assert not sip.isdeleted(second_panel) and not sip.isdeleted(second_dock)
        assert all(sip.isdeleted(process) for process in first_helpers)
        assert all(not sip.isdeleted(process) for process in second_helpers)
        assert all(sip.isdeleted(timer) for timer in first_helper_timers)
        assert all(not sip.isdeleted(timer) for timer in second_helper_timers)
        assert all(timer.isActive() for timer in second_helper_timers)
        assert bytes(second_dock.monitoring_output_buffer) == second_helper_buffer
        assert second_dock.main_window() is second
        assert second_panel.moba_terminal_context_pane(second_pane.output) is second_pane
        second_dock.show_sftp_status("second connected dock still usable")
        assert "second connected dock still usable" in second.log.toPlainText()
        assert sip.isdeleted(first_tabs) and sip.isdeleted(first_bar)
        assert not sip.isdeleted(second_tabs) and not sip.isdeleted(second_bar)
        assert all(sip.isdeleted(label) for label in first_labels)
        assert all(not sip.isdeleted(label) for label in second_labels)
        assert second_tabs.tab_switch_prepare_handler.__self__ is second
        assert second_bar.special_tab_handler.__self__ is second
        assert not sip.isdeleted(second_pane)
        callbacks.clear()
        second_pane.process.started.emit()
        assert callbacks == ["second"]
        second_pane.append_text("second still usable\n")
        assert "second still usable" in second_pane.output.toPlainText()
    finally:
        for window in (first, second):
            if window is not None and not sip.isdeleted(window):
                checkpoint("test-final-window-close")
                window.close()
                window.deleteLater()
        checkpoint("test-before-final-deferred-delete")
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        checkpoint("test-after-final-deferred-delete")
        app.processEvents()
        if second is not None:
            assert sip.isdeleted(second)
        assert callback_errors == []


@pytest.fixture
def scroll_lifetime_windows(monkeypatch, tmp_path):
    """Real timers and Qt deletion; callback exceptions always fail teardown."""

    import sys

    if "QT_QPA_PLATFORM" not in os.environ:
        monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("ROW_HOME", str(tmp_path / "scroll-lifetime-home"))
    pytest.importorskip("PyQt6")
    from PyQt6 import sip
    from PyQt6.QtCore import QCoreApplication, QEvent, QProcess

    from remote_ops_workspace import gui, gui_terminal

    callback_exceptions = []
    monkeypatch.setattr(sys, "excepthook", lambda *_args: callback_exceptions.append(True))

    class _ControlledProcess(QProcess):
        def __init__(self, parent):
            super().__init__(parent)
            self.observed_state = QProcess.ProcessState.NotRunning

        def state(self):
            return self.observed_state

        def kill(self):
            self.observed_state = QProcess.ProcessState.NotRunning

        def close(self):
            self.observed_state = QProcess.ProcessState.NotRunning

    monkeypatch.setattr(
        gui_terminal, "_terminal_process_backend",
        lambda parent, _plan, _profile: (_ControlledProcess(parent), ""),
    )
    windows = []
    panes = []
    app = None
    try:
        for title in ("scroll-closing-owner", "scroll-surviving-owner"):
            created_app, window = gui.create_main_window(
                [title], show=False, preview_samples=False,
            )
            if app is None:
                app = created_app
            else:
                assert created_app is app
            windows.append(window)
            monkeypatch.setattr(window, "confirm_stop_processes", lambda *_args: True)
            window.resize(1024, 720)
            window.show()
            pane = window.new_terminal_pane(
                TerminalPanePlan(title=title, command=[], source="test"), autostart=False,
            )
            panes.append(pane)
            index = window.tabs.addTab(pane, title)
            window.tabs.setCurrentIndex(index)
            pane.output.setPlainText("scroll lifetime line\n" * 400)
        app.processEvents()
        for pane in panes:
            assert pane.output.verticalScrollBar().maximum() > 0
        yield app, windows, panes, callback_exceptions
    finally:
        for pane in panes:
            if not sip.isdeleted(pane):
                pane.process.observed_state = QProcess.ProcessState.NotRunning
        for window in windows:
            if not sip.isdeleted(window):
                window.close()
                window.deleteLater()
        if app is not None:
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            app.processEvents()
        assert callback_exceptions == []


def _queue_scroll_with_viewport_away_from_tail(pane):
    pane.scroll_terminal_to_end()
    bar = pane.output.verticalScrollBar()
    assert bar.maximum() > 0
    previously_blocked = bar.blockSignals(True)
    try:
        bar.setValue(0)
    finally:
        bar.blockSignals(previously_blocked)
    assert pane._terminal_follow_output is True
    assert pane._terminal_scroll_timer.isActive()


@pytest.mark.parametrize("delete_path", ["tab", "window", "pane"])
def test_nonrunning_scroll_timer_dies_with_native_owner(
    scroll_lifetime_windows, monkeypatch, delete_path,
):
    from PyQt6 import sip
    from PyQt6.QtCore import QCoreApplication, QEvent

    app, windows, panes, callback_exceptions = scroll_lifetime_windows
    first, _second = windows
    first_pane, second_pane = panes
    first_timer, second_timer = first_pane._terminal_scroll_timer, second_pane._terminal_scroll_timer
    first_timeouts, second_timeouts = [], []
    first_timer.timeout.connect(lambda: first_timeouts.append(True))
    second_timer.timeout.connect(lambda: second_timeouts.append(True))
    assert first_timer.parent() is first_pane
    assert second_timer.parent() is second_pane
    assert first_timer.isSingleShot() and second_timer.isSingleShot()
    assert first_timer is not second_timer
    _queue_scroll_with_viewport_away_from_tail(first_pane)
    _queue_scroll_with_viewport_away_from_tail(second_pane)
    monkeypatch.setattr(
        first, "confirm_stop_processes",
        lambda *_args: pytest.fail("nonrunning deletion must not request confirmation"),
    )
    if delete_path == "tab":
        first.close_tab(first.tabs.indexOf(first_pane))
    elif delete_path == "window":
        assert first.close()
        first.deleteLater()
    else:
        first_pane.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert sip.isdeleted(first_pane)
    assert sip.isdeleted(first_timer)
    app.processEvents()
    assert first_timeouts == []
    assert second_timeouts
    assert callback_exceptions == []
    assert not sip.isdeleted(second_pane)
    second_bar = second_pane.output.verticalScrollBar()
    assert second_bar.value() == second_bar.maximum()
    assert second_pane.output.property("terminalFollowOutput") is True
    _queue_scroll_with_viewport_away_from_tail(second_pane)
    app.processEvents()
    assert second_bar.value() == second_bar.maximum()


@pytest.mark.parametrize("close_path", ["tab", "window"])
def test_cancelled_running_close_keeps_owned_scroll_live(
    scroll_lifetime_windows, monkeypatch, close_path,
):
    from PyQt6 import sip
    from PyQt6.QtCore import QProcess

    app, windows, panes, callback_exceptions = scroll_lifetime_windows
    first, _second = windows
    first_pane, _second_pane = panes
    first_pane.process.observed_state = QProcess.ProcessState.Running
    monkeypatch.setattr(first, "confirm_stop_processes", lambda *_args: False)
    original_index = first.tabs.indexOf(first_pane)
    _queue_scroll_with_viewport_away_from_tail(first_pane)
    if close_path == "tab":
        first.close_tab(original_index)
    else:
        assert first.close() is False
    assert first.tabs.indexOf(first_pane) == original_index
    assert first_pane.property("terminalClosing") is not True
    assert first_pane._terminal_scroll_closed is False
    assert first_pane._terminal_scroll_timer.isActive()
    app.processEvents()
    assert not sip.isdeleted(first_pane)
    assert callback_exceptions == []
    bar = first_pane.output.verticalScrollBar()
    assert bar.value() == bar.maximum()


def test_prepared_scroll_timer_stops_before_delete_and_cannot_restart(scroll_lifetime_windows):
    from PyQt6 import sip
    from PyQt6.QtCore import QCoreApplication, QEvent

    app, _windows, panes, callback_exceptions = scroll_lifetime_windows
    first_pane, second_pane = panes
    _queue_scroll_with_viewport_away_from_tail(first_pane)
    timer = first_pane._terminal_scroll_timer
    generation = first_pane._terminal_scroll_generation
    first_pane.prepare_for_close()
    assert first_pane._terminal_scroll_closed is True
    assert first_pane._terminal_scroll_generation == generation + 1
    assert not timer.isActive()
    first_pane.scroll_terminal_to_end()
    assert not timer.isActive()
    _queue_scroll_with_viewport_away_from_tail(second_pane)
    first_pane.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()
    assert sip.isdeleted(first_pane) and sip.isdeleted(timer)
    assert callback_exceptions == []
    bar = second_pane.output.verticalScrollBar()
    assert bar.value() == bar.maximum()


def test_minimized_idle_tail_scrolls_once_and_respects_close(gui_window, monkeypatch):
    app, window = gui_window
    pane = _new_pane(window)
    window.add_workspace_tab(pane, "Idle", role="terminal")
    app.processEvents()
    pane.set_terminal_paint_frozen(False)
    monkeypatch.setattr(window, "isMinimized", lambda: True)
    calls = []
    monkeypatch.setattr(pane, "scroll_terminal_to_end", lambda: calls.append(True))
    for _ in range(3):
        pane.append_process_text("burst\r\n" * 40)
    assert not calls and pane._idle_tail_timer.isActive()
    pane._idle_tail_timer.timeout.emit()
    pane._idle_tail_timer.timeout.emit()
    assert calls == [True]
    pane.append_process_text("closing\r\n")
    assert pane._follow_terminal_on_show
    pane.prepare_for_close()
    pane._idle_tail_timer.timeout.emit()
    assert calls == [True]


@pytest.mark.parametrize(
    "text", ["", "a", "\n", "a\n\nb", "a\nb\n", pytest.param("row\n" * 10000 + "tail", id="deep")]
)
def test_history_prefix_matches_right_split(text):
    pytest.importorskip("PyQt6")
    from remote_ops_workspace.gui_terminal import _history_prefix_length

    for rows in (1, 2, 3, 96, 120):
        parts = text.rsplit("\n", rows)
        expected = parts[0] + "\n" if len(parts) > rows else ""
        assert _history_prefix_length(text, rows) == len(expected)
        for end in (0, len(text) // 2, text.rfind("\n") + 1):
            parts = text[:end].rsplit("\n", rows)
            expected = parts[0] + "\n" if len(parts) > rows else ""
            assert _history_prefix_length(text, rows, end=end) == len(expected)


def test_benchmark_trace_restores_observers_on_error(gui_window):
    import gc

    from PyQt6.QtCore import QCoreApplication, QEvent

    from scripts.benchmark_qt_trace import observe

    app, window = gui_window
    pane = _new_pane(window)
    probe = SimpleNamespace(pane=pane, trace=None)
    before = list(gc.callbacks)
    with pytest.raises(RuntimeError, match="stop trace"):
        with observe(window, [probe]) as trace:
            assert probe.trace is trace
            QCoreApplication.sendEvent(window, QEvent(QEvent.Type.LayoutRequest))
            pane.process.readyReadStandardOutput.emit()
            raise RuntimeError("stop trace")
    assert probe.trace is None
    assert gc.callbacks == before
    recorded = list(trace.rows)
    assert {"layout_request", "stdout_ready"} <= {row[5] for row in recorded}
    QCoreApplication.sendEvent(window, QEvent(QEvent.Type.LayoutRequest))
    pane.process.readyReadStandardOutput.emit()
    app.processEvents()
    assert trace.rows == recorded


def test_hidden_complete_log_preserves_snapshot_prompt_and_directory_reports(gui_window):
    app, window = gui_window
    pane = _new_pane(window)
    pane.terminal_emulator.primary_reflow = False
    window.add_workspace_tab(pane, "Logs", role="terminal")
    pane.set_terminal_paint_frozen(False)
    pane.set_terminal_transcript("Password: ")
    assert pane._secret_prompt_active
    window.add_workspace_tab(_new_pane(window), "Active", role="terminal")
    app.processEvents()
    pane.set_terminal_paint_frozen(False)
    assert not pane.isVisible()
    packet = "\x1b[32mhealthy\x1b[0m\r\n" * 400
    pane.append_process_text(packet)
    assert not pane._secret_prompt_active
    assert pane._terminal_snapshot is None and pane.terminal_emulator._text_cache is None
    assert pane._rendered_terminal_text.endswith("healthy\n" * 400)
    pane.append_process_text("\x1b[34mpartial")
    assert pane._rendered_terminal_text.endswith("healthy\npartial")
    assert pane.terminal_emulator._render_rows_cache is None
    pane.append_process_text("\x1b[0m\r\n")
    for ending in ("Password: \r\n", "Password: \r\n   \r\n"):
        pane.append_process_text(packet + ending)
        assert pane._secret_prompt_active
        assert pane._rendered_terminal_text == pane.terminal_emulator.text()
        pane.append_process_text(packet)
        assert not pane._secret_prompt_active
    pane.directory_report_host = "edge.example.invalid"
    pane.append_process_text(packet + "\x1b]7;file://edge.example.invalid/tmp\x07\r\n")
    assert pane.remote_directory == "/tmp"
    pane.append_process_text(packet)
    assert pane._terminal_snapshot is None
    window.tabs.setCurrentWidget(pane)
    pane.set_terminal_paint_frozen(False)
    app.processEvents()
    assert pane.output.toPlainText() == pane.terminal_emulator.text()
    assert not pane._background_frame_pending
