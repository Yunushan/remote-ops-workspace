from __future__ import annotations

import codecs
import ntpath
import re
import time
from bisect import bisect_left, bisect_right
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import replace
from itertools import groupby
from math import ceil
from typing import Literal

from PyQt6 import sip
from PyQt6.QtCore import (
    QEvent,
    QEventLoop,
    QPoint,
    QPointF,
    QProcess,
    QProcessEnvironment,
    QRect,
    Qt,
    QTimer,
    QUrl,
    pyqtSignal,
    pyqtSlot,
)
from PyQt6.QtGui import (
    QClipboard,
    QColor,
    QContextMenuEvent,
    QDesktopServices,
    QFont,
    QIcon,
    QInputMethodEvent,
    QKeySequence,
    QPainter,
    QPalette,
    QPixmap,
    QPixmapCache,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
    QTextLayout,
)
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QSizePolicy,
    QStyle,
    QStyleOptionToolButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .enterprise_policy import assert_profile_launch_allowed
from .gui_desktop_icons import desktop_icon, standard_style_icon
from .gui_lifecycle import ProcessStopPolicy, ProcessStopResult, stop_process
from .gui_processes import _terminal_process_backend
from .gui_ssh_connection import SharedSshConnection, SharedSshConnectionState
from .gui_values import _required_gui_value, _safe_tooltip_html, _short_native_window, _widget_style
from .moba_connected import terminal_directory_path
from .moba_macros import (
    MOBA_MACRO_TERMINAL_CAPTURE_SCHEMA,
    MOBA_MACRO_TERMINAL_REPLAY_SCHEMA,
    MobaMacroRecording,
    MobaMacroTerminalCaptureState,
    MobaMacroTerminalReplayInjection,
    build_terminal_macro_replay_injection,
    cancel_terminal_macro_capture,
    capture_terminal_macro_input,
    finish_terminal_macro_capture,
    start_terminal_macro_capture,
)
from .models import Profile
from .terminal import (
    TerminalPanePlan,
    harden_terminal_pane_plan_for_native_windows,
    normalise_local_shell_input,
    openssh_command_with_overrides,
    openssh_command_without_windows_connection_sharing,
    ssh_command_with_control_path,
    ssh_connection_key,
    ssh_control_path_for_profile,
)
from .terminal_emulation import (
    DEFAULT_CURSOR_STYLE,
    SOFT_LINE_BREAK,
    TERMINAL_EMULATOR_BACKEND,
    AnsiTerminalTranscript,
    AnsiTextStyle,
    TerminalCursorStyle,
    TerminalScreenRow,
)
from .terminal_highlighting import (
    TerminalHighlightSpan,
    default_terminal_syntax_rules,
    highlight_terminal_text,
    terminal_syntax_rule_keys,
)
from .terminal_output import _ByteChunkQueue

_SGR_MOUSE_BUTTON_CODES = {
    Qt.MouseButton.LeftButton: 0,
    Qt.MouseButton.MiddleButton: 1,
    Qt.MouseButton.RightButton: 2,
}
_SGR_MOUSE_EVENTS = {
    QEvent.Type.MouseButtonPress,
    QEvent.Type.MouseButtonDblClick,
    QEvent.Type.MouseButtonRelease,
    QEvent.Type.MouseMove,
    QEvent.Type.Wheel,
}


def _application_clipboard() -> QClipboard:
    return _required_gui_value(QApplication.clipboard(), "application clipboard")


def _application_instance() -> QApplication:
    instance = QApplication.instance()
    if not isinstance(instance, QApplication):
        raise RuntimeError("required GUI value is unavailable: Qt application")
    return instance


def _terminal_inline_icons() -> list[QIcon]:
    # These drawings have fixed colors and a built-in pixel ratio. Share
    # the icon engines, but give each pane independent copy-on-write values.
    app = _application_instance()
    icons = app.property("_rowTerminalInlineIcons")
    if icons is None:
        icons = (
            desktop_icon("play", "#26ae70"),
            desktop_icon("refresh", "#439dea"),
            desktop_icon("stop", "#e36058"),
            desktop_icon("copy", "#389edb"),
            desktop_icon("clear", "#d8a344"),
            desktop_icon("record", "#f95353"),
            desktop_icon("finish", "#28af7b"),
            desktop_icon("cancel", "#ec756f"),
            desktop_icon("replay", "#459fe7"),
        )
        app.setProperty("_rowTerminalInlineIcons", icons)
    return [QIcon(icon) for icon in icons]


def _history_prefix_length(text: str, visible_rows: int, *, end: int | None = None) -> int:
    """Locate the deferred prefix without splitting or copying the transcript."""
    if end is None:
        end = len(text)
    for _ in range(visible_rows):
        end = text.rfind("\n", 0, end)
        if end < 0:
            return 0
    return end + 1


def _qt_text_units(text: str) -> int:
    return len(text) if text.isascii() else len(text.encode("utf-16-le", "surrogatepass")) // 2


def _logical_qt_position(display: str, position: int) -> int:
    prefix = display.encode("utf-16-le", "surrogatepass")[: 2 * position]
    return position - prefix.decode("utf-16-le", "surrogatepass").count(SOFT_LINE_BREAK)


def _display_qt_position(display: str, position: int) -> int:
    offset = 0
    for line in display.split(SOFT_LINE_BREAK)[:-1]:
        units = _qt_text_units(line)
        if position <= units:
            return offset + position
        position -= units
        offset += units + 1
    return offset + position


def _same_qt_selection(before: str, after: str, start: int, end: int) -> bool:
    if before.isascii() and after.isascii():
        return end <= len(before) and end <= len(after) and before[start:end] == after[start:end]
    old_units = before.encode("utf-16-le", "surrogatepass")
    new_units = after.encode("utf-16-le", "surrogatepass")
    lower, upper = 2 * start, 2 * end
    return upper <= len(old_units) and upper <= len(new_units) and old_units[lower:upper] == new_units[lower:upper]


class _TerminalActionButton(QToolButton):
    """Reuse the idle appearance of an action on the solid terminal header."""

    _face: tuple[tuple[object, ...], QPixmapCache.Key] | None = None
    _previous_face: tuple[tuple[object, ...], QPixmapCache.Key] | None = None

    def changeEvent(self, event) -> None:  # noqa: N802
        # A stylesheet change can affect borders without changing the palette.
        if event.type() != QEvent.Type.ActivationChange:
            self._face = self._previous_face = None
        super().changeEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        option = QStyleOptionToolButton()
        self.initStyleOption(option)
        state = QStyle.StateFlag
        if option.state & (state.State_MouseOver | state.State_Sunken | state.State_HasFocus):
            super().paintEvent(event)
            return

        header = _required_gui_value(self.parentWidget(), "terminal action header")
        background = header.palette().window().color()
        scale = self.devicePixelRatioF()
        with QPainter(self) as target:
            # Adjacent buttons may start at different fractions of a physical
            # pixel. Preserve that origin when rasterizing text and borders.
            transform = target.deviceTransform()
            dx, dy = transform.dx() % 1, transform.dy() % 1
            icon_size = option.iconSize
            # Value fields can keep the PyQt style option wrapper alive.
            # Cached faces need only the scalar values used for comparison.
            key = (
                option.state.value, *option.rect.getRect(), option.direction.value, option.palette.cacheKey(),
                option.text, option.icon.cacheKey(), icon_size.width(), icon_size.height(), option.toolButtonStyle.value,
                background.rgba(), scale, dx, dy,
            )
            # A restored window can paint before it regains activation. Keep
            # the last two keys so both appearances survive that round trip.
            if self._face is None or self._face[0] != key:
                previous = self._previous_face
                self._previous_face = self._face
                self._face = previous if previous is not None and previous[0] == key else None
            pixmap = None if self._face is None else QPixmapCache.find(self._face[1])
            if pixmap is None:
                pixmap = QPixmap(ceil(self.width() * scale + dx), ceil(self.height() * scale + dy))
                pixmap.setDevicePixelRatio(scale)
                pixmap.fill(background)
                with QPainter(pixmap) as painter:
                    painter.translate(dx / scale, dy / scale)
                    _widget_style(self).drawComplexControl(
                        QStyle.ComplexControl.CC_ToolButton, option, painter, self,
                    )
                # Keep only keys. Qt bounds the shared cache and can evict
                # old frames even when many terminal tabs stay open.
                self._face = (key, QPixmapCache.insert(pixmap))
            target.drawPixmap(QPointF(-dx / scale, -dy / scale), pixmap)


class TerminalTextEdit(QPlainTextEdit):
    """Lay out visible blocks on demand, retaining ANSI formats and the remote cursor."""

    historyRequested = pyqtSignal()  # type: ignore[call-arg]

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._remote_cursor_position: int | None = None
        self.live_frame_pending = False
        self._remote_cursor_trailing_cells = 0
        self._remote_cursor_visible = False
        self._remote_cursor_style = DEFAULT_CURSOR_STYLE
        self._remote_cursor_phase_visible = True
        self._preedit_layout: QTextLayout | None = None
        self._preedit_cursor: int | None = None
        self._remote_cursor_blink = QTimer(self)
        self._remote_cursor_blink.timeout.connect(self._toggle_remote_cursor_blink)
        style_hints = _required_gui_value(QApplication.styleHints(), "application style hints")
        style_hints.cursorFlashTimeChanged.connect(self._sync_remote_cursor_blink)

    def toPlainText(self) -> str:  # noqa: N802
        """Return logical terminal lines, as used by copy and search."""
        self.historyRequested.emit()
        document = _required_gui_value(self.document(), "terminal output document")
        return document.toRawText().replace(SOFT_LINE_BREAK, "").replace("\u2029", "\n").replace("\u00a0", " ")

    def selectAll(self) -> None:  # noqa: N802
        self.historyRequested.emit()
        super().selectAll()

    def find_terminal_text(self, needle: str) -> bool:
        self.historyRequested.emit()
        document = _required_gui_value(self.document(), "terminal output document")
        display = document.toRawText()
        if SOFT_LINE_BREAK not in display:
            return self.find(needle)

        # Search the same logical text that Copy returns, including a
        # match whose characters straddle a soft wrap.
        logical = QTextDocument()
        logical.setPlainText(display.replace(SOFT_LINE_BREAK, "").replace("\u2029", "\n"))
        start = _logical_qt_position(display, self.textCursor().selectionEnd())
        found = logical.find(needle, start)
        if found.isNull():
            return False
        cursor = QTextCursor(document)
        cursor.setPosition(_display_qt_position(display, found.selectionStart()))
        cursor.setPosition(
            _display_qt_position(display, found.selectionEnd()),
            QTextCursor.MoveMode.KeepAnchor,
        )
        self.setTextCursor(cursor)
        return True

    def set_remote_cursor_state(
        self,
        position: int,
        *,
        trailing_cells: int = 0,
        visible: bool,
        style: TerminalCursorStyle = DEFAULT_CURSOR_STYLE,
    ) -> None:
        document = _required_gui_value(
            self.document(),
            "terminal text document",
        )
        maximum = max(0, document.characterCount() - 1)
        self._remote_cursor_position = max(0, min(maximum, int(position)))
        self._remote_cursor_trailing_cells = max(0, int(trailing_cells))
        self._remote_cursor_visible = bool(visible)
        if self._remote_cursor_style != style:
            self._remote_cursor_blink.stop()
            self._remote_cursor_style = style
        self.setProperty("terminalRemoteCursorShape", style[0])
        self.setProperty("terminalRemoteCursorBlinking", style[1])
        self.setProperty("terminalRemoteCursorVisible", self._remote_cursor_visible)
        self.setProperty(
            "terminalRemoteCursorDocumentPosition",
            self._remote_cursor_position,
        )
        self.setProperty(
            "terminalRemoteCursorTrailingCells",
            self._remote_cursor_trailing_cells,
        )
        self._sync_remote_cursor_blink()

    # QStyleHints outlives every tab. A Qt slot lets Qt disconnect the
    # editor on destruction even if the flash interval never changes.
    @pyqtSlot()
    def _sync_remote_cursor_blink(self) -> None:
        flash_time = QApplication.cursorFlashTime() if self._remote_cursor_style[1] else 0
        # Windows can still report the editor as visible while minimized.
        # Pause blinking there and start the restored cursor in its visible phase.
        if (
            self._remote_cursor_visible and flash_time > 0 and self.isVisible()
            and not (self.window() or self).isMinimized()
        ):
            interval = max(1, flash_time // 2)
            if not self._remote_cursor_blink.isActive() or self._remote_cursor_blink.interval() != interval:
                self._remote_cursor_phase_visible = True
                self._remote_cursor_blink.start(interval)
        else:
            self._remote_cursor_blink.stop()
            self._remote_cursor_phase_visible = True
        _required_gui_value(self.viewport(), "terminal text viewport").update()

    def _toggle_remote_cursor_blink(self) -> None:
        self._remote_cursor_phase_visible = not self._remote_cursor_phase_visible
        viewport = _required_gui_value(self.viewport(), "terminal text viewport")
        if self.live_frame_pending:
            viewport.update()
        else:
            # Cover even a high-DPI bar wider than a very narrow cell.
            rect = self.terminal_cursor_rect()
            rect.setWidth(max(rect.width(), 2, round(self.devicePixelRatioF())))
            viewport.update(rect)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._sync_remote_cursor_blink()

    def hideEvent(self, event) -> None:  # noqa: N802
        self.clear_input_composition()
        super().hideEvent(event)
        self._sync_remote_cursor_blink()

    def focusOutEvent(self, event) -> None:  # noqa: N802
        self.clear_input_composition()
        super().focusOutEvent(event)

    def inputMethodQuery(self, query):  # noqa: N802
        if query == Qt.InputMethodQuery.ImCursorRectangle:
            viewport = _required_gui_value(self.viewport(), "terminal text viewport")
            rectangle = self.terminal_cursor_rect()
            rectangle.moveTopLeft(viewport.mapTo(self, rectangle.topLeft()))
            return rectangle
        if query in {
            Qt.InputMethodQuery.ImSurroundingText,
            Qt.InputMethodQuery.ImTextBeforeCursor,
            Qt.InputMethodQuery.ImTextAfterCursor,
            Qt.InputMethodQuery.ImCurrentSelection,
        }:
            return ""
        if query in {
            Qt.InputMethodQuery.ImCursorPosition,
            Qt.InputMethodQuery.ImAnchorPosition,
            Qt.InputMethodQuery.ImAbsolutePosition,
        }:
            return 0
        if query == Qt.InputMethodQuery.ImEnabled:
            return self.isEnabled()
        if query == Qt.InputMethodQuery.ImReadOnly:
            return False
        return super().inputMethodQuery(query)

    def clear_input_composition(self) -> bool:
        if self._preedit_layout is None:
            return False
        self._preedit_layout = None
        self._preedit_cursor = None
        _required_gui_value(self.viewport(), "terminal text viewport").update()
        return True

    def update_input_composition(self, event: QInputMethodEvent, *, display: bool) -> bool:
        text = event.preeditString()
        if not text or not display:
            cleared = self.clear_input_composition()
            return bool(text) or cleared

        font = QFont(self.font())
        font.setUnderline(True)
        layout = QTextLayout(text, font)
        formats = []
        length = len(text.encode("utf-16-le", "surrogatepass")) // 2
        self._preedit_cursor = length
        for attribute in event.attributes():
            if attribute.type == QInputMethodEvent.AttributeType.Cursor:
                self._preedit_cursor = min(length, max(0, attribute.start)) if attribute.length else None
            elif (
                attribute.type == QInputMethodEvent.AttributeType.TextFormat
                and isinstance(attribute.value, QTextFormat)
            ):
                span = QTextLayout.FormatRange()
                span.start = attribute.start
                span.length = attribute.length
                span.format = attribute.value.toCharFormat()
                formats.append(span)
        layout.setFormats(formats)
        layout.beginLayout()
        layout.createLine().setNumColumns(length)
        layout.endLayout()
        self._preedit_layout = layout
        _required_gui_value(self.viewport(), "terminal text viewport").update()
        return True

    def paint_input_composition(self, layout: QTextLayout) -> None:
        viewport = _required_gui_value(self.viewport(), "terminal text viewport")
        anchor = self.terminal_cursor_rect()
        bounds = layout.boundingRect()
        width = ceil(bounds.width()) + 1
        left = max(0, min(anchor.x(), viewport.width() - width))
        backing = QRect(left, anchor.y(), width, max(anchor.height(), ceil(bounds.height())))
        if not backing.intersects(viewport.rect()):
            return
        painter = QPainter(viewport)
        try:
            painter.fillRect(backing, self.palette().color(QPalette.ColorRole.Base))
            painter.setPen(self.palette().color(QPalette.ColorRole.Text))
            origin = QPointF(backing.topLeft())
            layout.draw(painter, origin)
            if self._preedit_cursor is not None:
                layout.drawCursor(painter, origin, self._preedit_cursor)
        finally:
            painter.end()

    def terminal_cursor_rect(self) -> QRect:
        document = _required_gui_value(self.document(), "terminal text document")
        end = document.characterCount() - 1
        position = end if self._remote_cursor_position is None else self._remote_cursor_position
        cursor = QTextCursor(document)
        cursor.setPosition(max(0, min(end, position)))
        rectangle = self.cursorRect(cursor)
        cell_width = max(1, self.fontMetrics().horizontalAdvance("M"))
        rectangle.translate(self._remote_cursor_trailing_cells * cell_width, 0)
        rectangle.setWidth(cell_width)
        return rectangle

    def paintEvent(self, event) -> None:  # noqa: N802
        if bool(self.property("terminalTabPaintFrozen")):
            return
        super().paintEvent(event)
        self.live_frame_pending = False
        if self._preedit_layout is not None:
            self.paint_input_composition(self._preedit_layout)
            return
        if (
            not self._remote_cursor_visible
            or self._remote_cursor_position is None
            or not self._remote_cursor_phase_visible
        ):
            return
        viewport = _required_gui_value(
            self.viewport(),
            "terminal paint viewport",
        )
        rectangle = self.terminal_cursor_rect()
        cell_width = rectangle.width()
        thickness = max(2, round(self.devicePixelRatioF()))
        x = rectangle.x()
        y = rectangle.y() + 1
        height = max(1, rectangle.height() - 2)
        shape = self._remote_cursor_style[0]
        if shape == "block":
            rectangle = QRect(x, y, cell_width, height)
        elif shape == "underline":
            line_height = min(thickness, height)
            rectangle = QRect(x, y + height - line_height, cell_width, line_height)
        else:
            rectangle = QRect(x, y, thickness, height)
        if not rectangle.intersects(viewport.rect()):
            return
        color = self.palette().color(QPalette.ColorRole.Text)
        color.setAlpha(120 if shape == "block" else 230)
        painter = QPainter(viewport)
        try:
            painter.fillRect(rectangle, color)
        finally:
            painter.end()


class _BackgroundOutputTimer(QTimer):
    """Share one GUI-thread time slice across hidden terminals with bulk output."""

    SLICE_SECONDS = 0.001

    def __init__(self, app: QApplication) -> None:
        super().__init__(app)
        self.setSingleShot(True)
        self.setTimerType(Qt.TimerType.PreciseTimer)
        self.timeout.connect(self._drain)
        self._pending: OrderedDict[TerminalPane, None] = OrderedDict()
        self._draining = False

    def enqueue(self, pane: TerminalPane) -> None:
        self._pending[pane] = None
        if not self._draining and not self.isActive():
            self.start(0)

    def discard(self, pane: TerminalPane) -> None:
        del self._pending[pane]
        if not self._pending:
            self.stop()

    def _drain(self) -> None:
        # Many independent zero timers can all fire before Qt paints the
        # active tab. Check the shared budget after each whole output
        # batch and resume at the front of the queue on the next turn.
        self._draining = True
        deadline = time.perf_counter() + self.SLICE_SECONDS
        try:
            while self._pending:
                pane, _ = self._pending.popitem(last=False)
                if not sip.isdeleted(pane):
                    pane._background_flush = None
                    pane.flush_process_output()
                if time.perf_counter() >= deadline:
                    break
        finally:
            self._draining = False
            if self._pending:
                self.start(0)


class TerminalPane(QWidget):
    macroRecordingChanged = pyqtSignal()  # type: ignore[call-arg]
    remoteDirectoryChanged = pyqtSignal()  # type: ignore[call-arg]
    terminalGridResized = pyqtSignal(int, int)  # type: ignore[call-arg]
    STOP_POLICY = ProcessStopPolicy()
    OUTPUT_RENDER_BATCH_BYTES = 16 * 1024
    BACKGROUND_BATCH_BYTES = 4 * 1024
    BACKGROUND_READ_AHEAD_BYTES = 64 * 1024
    HISTORY_BATCH_ROWS = 4096
    OUTPUT_RENDER_TURN_BUDGET_BYTES = OUTPUT_RENDER_BATCH_BYTES
    OUTPUT_SYNC_DRAIN_BUDGET_BYTES = OUTPUT_RENDER_BATCH_BYTES
    OUTPUT_READ_CHUNK_BYTES = 64 * 1024
    OUTPUT_BUFFER_HIGH_WATER_BYTES = 4 * 1024 * 1024
    OUTPUT_BUFFER_LOW_WATER_BYTES = 1 * 1024 * 1024

    def __init__(
        self,
        plan: TerminalPanePlan,
        *,
        profile: Profile | None = None,
        autostart: bool = True,
        authentication_change_handler: Callable[[TerminalPane, bool], None] | None = None,
    ) -> None:
        super().__init__()
        self.setObjectName("terminalPane")
        # A terminal page is a fill surface, never a size-hint-driven
        # floating child.  Explicitly keeping a zero minimum and an
        # expanding policy prevents QStackedWidget/QSplitter from
        # exposing a transient miniature page while another tab is being
        # activated or its ConPTY is negotiating a resize.
        self.setMinimumSize(0, 0)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding,
        )
        # Saved layouts and restored tabs can carry plans created before
        # the native-Windows OpenSSH socket guard existed. Apply the same
        # normalization at the live terminal boundary as at plan build.
        plan = harden_terminal_pane_plan_for_native_windows(plan)
        self.profile = profile
        self.directory_report_host: str | None = None
        self.remote_directory: str | None = None
        self.ssh_control_path = ""
        self.ssh_connection_key = ""
        if profile is not None:
            control_path = ssh_control_path_for_profile(profile)
            shared_command = ssh_command_with_control_path(
                plan.command,
                control_path,
                master=True,
            )
            if shared_command != plan.command:
                plan = replace(plan, command=shared_command)
                self.ssh_control_path = control_path
                self.ssh_connection_key = ssh_connection_key(profile)
        self.plan = plan
        self.setProperty("sshControlPath", self.ssh_control_path)
        self.process, self._terminal_backend_warning = _terminal_process_backend(
            self,
            plan,
            profile,
        )
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self._background_pipe = False
        self._set_pipe_background(True)
        self._restart_after_stop = False
        self._terminal_snapshot: str | None = ""
        self._document_text = ""
        self._background_frame_pending = False
        self._deferred_style_end = 0
        self._formatting_history = False
        self._rendered_terminal_revision = -1
        self._rendered_terminal_start_row: int | None = None
        self._rendered_alternate_rows: tuple[TerminalScreenRow, ...] | None = None
        self._rendered_alternate_palette: tuple[str, str] | None = None
        self._pending_terminal_transcript: str | None = None
        self._pty_initial_clear_pending = False
        self._pty_startup_probe = ""
        self._terminal_scroll_generation = 0
        self._terminal_scroll_settle_generation = 0
        self._terminal_scroll_closed = False
        self._follow_terminal_on_show = False
        self._terminal_follow_output = True
        self._terminal_scroll_programmatic = 0
        self._terminal_force_follow_output = False
        self._process_output_buffer = _ByteChunkQueue()
        self._process_output_flush_scheduled = False
        self._process_output_flush_count = 0
        self._process_output_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._process_output_decode_final_pending = False
        self._process_output_end_pending = False
        self._process_output_source_end_pending = False
        self._process_output_source_drained = True
        self._process_output_trailers: list[str] = []
        self._process_output_read_paused = False
        self._restart_when_output_drained = False
        self._pending_terminal_size: tuple[int, int] | None = None
        self.setProperty("terminalAutostart", bool(autostart))
        self.setProperty(
            "terminalOutputCoalescing",
            "normal-next-turn-alt-16ms-coalesce-16KiB-turn-shared-background-queue",
        )
        self.startup_preamble = ""
        self.show_launch_command = True
        self.output_context_menu_builder: Callable[[TerminalPane], QMenu] | None = None
        self._stop_timer = QTimer(self)
        self._stop_timer.setSingleShot(True)
        self._stop_timer.timeout.connect(self.kill_after_stop_timeout)
        self._background_flush: _BackgroundOutputTimer | None = None
        self._process_output_timer = QTimer(self)
        self._process_output_timer.setSingleShot(True)
        self._process_output_timer.setInterval(16)
        self._process_output_timer.timeout.connect(self._output_timer_ready)
        self._terminal_resize_timer = QTimer(self)
        self._terminal_resize_timer.setSingleShot(True)
        self._terminal_resize_timer.setInterval(40)
        self._terminal_resize_timer.timeout.connect(self.flush_terminal_resize)
        self._terminal_scroll_timer = QTimer(self)
        self._terminal_scroll_timer.setSingleShot(True)
        self._terminal_scroll_timer.timeout.connect(self.settle_terminal_scroll)
        self._idle_tail_timer = QTimer(self)
        self._idle_tail_timer.setSingleShot(True)
        self._idle_tail_timer.timeout.connect(self._prepare_idle_tail)
        self._history_timer = QTimer(self)
        self._history_timer.setSingleShot(True)
        self._history_timer.timeout.connect(self._restore_history_batch)
        self._pending_history_rows = 0
        self._pending_history_end = 0

        self.title = QLabel(plan.title)
        self.title.setObjectName("terminalTitle")
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setToolTip(_safe_tooltip_html(plan.title))
        self.source = QLabel(plan.source)
        self.source.setObjectName("terminalSource")
        self.source.setTextFormat(Qt.TextFormat.PlainText)
        self.source.setToolTip(_safe_tooltip_html(plan.source))
        self.source.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status = QLabel("ready")
        self.status.setObjectName("paneStatus")
        self.command_preview = QLabel(plan.printable())
        self.command_preview.setObjectName("terminalCommand")
        self.command_preview.setTextFormat(Qt.TextFormat.PlainText)
        self.command_preview.setToolTip(_safe_tooltip_html(plan.printable()))
        self.command_preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.command_preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.output = TerminalTextEdit()
        self.output.historyRequested.connect(self._restore_terminal_history)
        self.output.setObjectName("terminalOutput")
        self.output.setReadOnly(True)
        self.output.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        self.output.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        # The QPlainTextEdit caret is not the remote PTY cursor.  Leaving it
        # visible makes a tiny blinking mark appear at the document end
        # during tab transitions and Vim redraws, which users perceive as
        # a second miniature terminal.  Remote cursor state is retained by
        # the ANSI screen buffer instead.
        self.output.setCursorWidth(0)
        self.output.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.output.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, True)
        document = _required_gui_value(
            self.output.document(),
            "terminal output document",
        )
        document.setUndoRedoEnabled(False)
        # Keep a runaway command or redraw-heavy session from making
        # QPlainTextEdit's document grow without bound.  The ANSI model
        # remains authoritative for the terminal screen and scrollback.
        document.setMaximumBlockCount(10_256)
        self.setFocusProxy(self.output)
        self.output.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.output.installEventFilter(self)
        self.output_viewport = _required_gui_value(
            self.output.viewport(),
            "terminal output viewport",
        )
        self.output_viewport.installEventFilter(self)
        terminal_scroll_bar = _required_gui_value(
            self.output.verticalScrollBar(),
            "terminal vertical scroll bar",
        )
        terminal_scroll_bar.valueChanged.connect(self._on_terminal_scroll_value_changed)
        transport_backend = getattr(self.process, "transport_backend", None)
        self.terminal_emulator = AnsiTerminalTranscript(
            # Linux delivers the PTY byte stream. ConPTY also emits console
            # repaint frames during resize, which need separate handling.
            primary_reflow=transport_backend == "linux-pty",
            reflow_on_cursor_address=not getattr(self.process, "is_pty", False),
            conpty_cursor_addressing=transport_backend == "windows-conpty",
        )
        self._terminal_mouse_mode = 0
        self._terminal_mouse_buttons: list[Qt.MouseButton] = []
        self._terminal_mouse_cell: tuple[int, int] | None = None
        self._terminal_mouse_wheel_remainder = [0, 0]
        self._viewport_mouse_tracking_default = self.output_viewport.hasMouseTracking()
        self.output.setProperty("terminalEmulatorBackend", TERMINAL_EMULATOR_BACKEND)
        self.output.setProperty(
            "terminalEmulatorPty",
            bool(getattr(self.process, "is_pty", False)),
        )
        self.output.setProperty(
            "terminalProcessBackend",
            getattr(
                self.process,
                "transport_backend",
                "windows-conpty" if bool(getattr(self.process, "is_pty", False)) else "qt-process-pipe",
            ),
        )
        process_property = getattr(self.process, "property", lambda _name: None)
        self.output.setProperty(
            "terminalConsoleSuppressed",
            bool(process_property("terminalConsoleSuppressed")),
        )
        self.output.setProperty(
            "terminalChildWindowPolicy",
            str(process_property("terminalChildWindowPolicy") or "unspecified"),
        )
        self.output.setProperty(
            "terminalRemotePtyRequested",
            any(argument in {"-t", "-tt"} for argument in plan.command),
        )
        self.output.setProperty("terminalDirectKeyInput", True)
        self.output.setProperty("terminalQtCaretHidden", True)
        self.output.setProperty("terminalTabPaintFrozen", False)
        self.output.setProperty("terminalFollowOutput", True)
        self.output.setProperty("terminalAlternateScreenActive", False)
        self.output.setProperty("terminalAlternateScreenRedraw", False)
        self.output.setProperty("terminalBracketedPasteActive", False)
        self.output.setProperty("terminalOriginModeActive", False)
        self.output.setProperty("terminalInsertModeActive", False)
        self.output.setProperty("terminalAutoWrapActive", True)
        self.output.setProperty("terminalLastPasteWasBracketed", False)
        # Automatic mouse paste is a MobaXterm convention, not a safe
        # cross-preset terminal default. MainWindow enables both gestures
        # only while the MobaXterm preset is active.
        self._terminal_right_click_paste_enabled = False
        self._terminal_middle_click_paste_enabled = False
        # Some Windows Qt styles deliver a context-menu event after the
        # right-button press; others deliver only the press to an embedded
        # terminal viewport.  Paste on the press for the Moba fast path
        # and remember the dispatch briefly so a later context event does
        # not paste the same clipboard text twice.
        self._terminal_right_click_paste_pending = False
        self._terminal_right_click_paste_generation = 0
        # Keep the production OS clipboard while allowing native/headless
        # GUI gates to inject a deterministic clipboard provider. Windows
        # service sessions can expose QClipboard without owning a desktop
        # clipboard, which must not make terminal input tests flaky.
        self._terminal_clipboard_provider = _application_clipboard
        self.output.setProperty("terminalRightClickPasteEnabled", False)
        self.output.setProperty("terminalMiddleClickPasteEnabled", False)
        self.output.setProperty(
            "terminalContextMenuGesture",
            "Right-click",
        )
        self.output.setProperty("terminalLastPasteGesture", "")
        self.output.setProperty("terminalEmulatorResponseCount", 0)
        self.output.setProperty("terminalLastEmulatorResponse", b"")
        self.output.setProperty("terminalOutputBufferedBytes", 0)
        self.output.setProperty("terminalOutputFlushCount", 0)
        self.output.setProperty(
            "terminalOutputRenderBatchBytes",
            self.OUTPUT_RENDER_BATCH_BYTES,
        )
        self.output.setProperty(
            "terminalOutputRenderTurnBudgetBytes",
            self.OUTPUT_RENDER_TURN_BUDGET_BYTES,
        )
        self.output.setProperty(
            "terminalOutputSyncDrainBudgetBytes",
            self.OUTPUT_SYNC_DRAIN_BUDGET_BYTES,
        )
        self.output.setProperty(
            "terminalOutputBufferHighWaterBytes",
            self.OUTPUT_BUFFER_HIGH_WATER_BYTES,
        )
        self.output.setProperty(
            "terminalOutputBufferLowWaterBytes",
            self.OUTPUT_BUFFER_LOW_WATER_BYTES,
        )
        if self._background_pipe:
            self.output.setProperty(
                "terminalBackgroundReadAheadBytes", self.BACKGROUND_READ_AHEAD_BYTES,
            )
        self.output.setProperty("terminalOutputReadPaused", False)
        self.output.setProperty("terminalOutputDeferredTrailerCount", 0)
        self.output.setProperty("terminalMouseMultilineSelection", True)
        self.output.setProperty(
            "terminalKeyboardSelectionShortcuts",
            [
                "Shift+Left/Right",
                "Shift+Up/Down",
                "Shift+Home/End",
                "Shift+PageUp/PageDown",
            ],
        )
        self.output.setProperty(
            "terminalCopyShortcuts",
            ["Ctrl+C with selection", "Ctrl+Shift+C"],
        )
        self.output.setProperty(
            "terminalTypingAfterSelection",
            "collapse-selection-and-forward-to-process",
        )
        self.output.setProperty(
            "terminalEmulatorScrollbackLimit", self.terminal_emulator.max_scrollback_lines
        )
        self.output.setProperty("terminalAnsiSgrColorEnabled", True)
        self.output.setProperty(
            "terminalAnsiSgrCapabilities",
            [
                "16-color",
                "bright-color",
                "256-color",
                "rgb",
                "foreground-reset",
                "background-reset",
                "bold",
                "underline",
                "inverse",
            ],
        )
        self.output.setProperty("terminalAnsiEscapeCodesExcludedFromPlainText", True)
        self.syntax_rules = default_terminal_syntax_rules()
        self.output.setProperty("terminalSyntaxHighlightingEnabled", True)
        self.output.setProperty(
            "terminalSyntaxHighlightRuleKeys", list(terminal_syntax_rule_keys(self.syntax_rules))
        )
        self.output.setProperty("terminalLinkActivation", "ctrl-click-http-https")
        self.output.setProperty("terminalLinkAllowedSchemes", ["http", "https"])
        self.output.setProperty("terminalLinkAutoOpen", False)
        self.output.setProperty("terminalUrlHighlightColor", "#54ccef")
        self.input = QLineEdit()
        self.input.setObjectName("terminalInput")
        self.input.setPlaceholderText("stdin, shell command or interactive input")
        self._secret_prompt_active = False
        self._authentication_change_handler = authentication_change_handler
        self.input.setProperty("terminalSecretInputActive", False)
        self.macro_capture_state: MobaMacroTerminalCaptureState | None = None
        self.macro_last_recording: MobaMacroRecording | None = None
        self.macro_last_injection: MobaMacroTerminalReplayInjection | None = None
        self.macro_last_event_at: float | None = None
        self.macro_replay_active = False
        self.macro_replay_cancelled = False
        self.macro_replay_sequence = 0
        self.start_button = self.terminal_button("Start", "SP_MediaPlay", "Start process")
        self.restart_button = self.terminal_button("Restart", "SP_BrowserReload", "Restart process")
        self.stop_button = self.terminal_button("Stop", "SP_MediaStop", "Stop process")
        self.copy_button = self.terminal_button(
            "Copy",
            "SP_DialogSaveButton",
            "Copy selected terminal output, or the launch command when nothing is selected",
        )
        self.clear_button = self.terminal_button(
            "Clear", "SP_DialogResetButton", "Clear terminal output"
        )
        self.macro_record_button = self.terminal_button(
            "Macro Rec", "SP_DialogYesButton", "Record terminal macro"
        )
        self.macro_stop_button = self.terminal_button(
            "Macro Stop", "SP_DialogApplyButton", "Stop terminal macro"
        )
        self.macro_cancel_button = self.terminal_button(
            "Macro Cancel", "SP_DialogCancelButton", "Cancel macro"
        )
        self.macro_replay_button = self.terminal_button(
            "Macro Replay", "SP_MediaSeekForward", "Replay terminal macro"
        )

        self.header = QFrame()
        self.header.setObjectName("terminalHeader")
        header_layout = self.header_layout = QVBoxLayout(self.header)
        header_layout.setContentsMargins(8, 6, 8, 6)
        header_layout.setSpacing(5)
        identity_layout = QHBoxLayout()
        identity_layout.setContentsMargins(0, 0, 0, 0)
        identity_layout.setSpacing(8)
        identity_layout.addWidget(self.title)
        identity_layout.addWidget(self.source, 1)
        identity_layout.addWidget(self.status)
        header_layout.addLayout(identity_layout)
        self.terminal_action_buttons = [
            self.start_button,
            self.restart_button,
            self.stop_button,
            self.copy_button,
            self.clear_button,
            self.macro_record_button,
            self.macro_stop_button,
            self.macro_cancel_button,
            self.macro_replay_button,
        ]
        self.action_grid = QGridLayout()
        self.native_action_icons = [button.icon() for button in self.terminal_action_buttons]
        self.inline_action_icons = _terminal_inline_icons()
        self.action_grid.setContentsMargins(0, 0, 0, 0)
        self.action_grid.setHorizontalSpacing(5)
        self.action_grid.setVerticalSpacing(4)
        header_layout.addLayout(self.action_grid)
        self._terminal_action_layout: tuple[int, bool, bool, bool] | None = None
        # Start with a compact layout.  At construction time the pane has no
        # negotiated width yet; assuming a wide pane here makes the action
        # grid's size hint widen the entire application before resizeEvent
        # gets a chance to select the compact layout.
        self.layout_terminal_actions(0)

        self.command_row = QFrame()
        self.command_row.setObjectName("terminalCommandRow")
        command_layout = QHBoxLayout(self.command_row)
        command_layout.setContentsMargins(8, 3, 8, 5)
        command_layout.addWidget(self.command_preview, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.header)
        layout.addWidget(self.command_row)
        layout.addWidget(self.output, 1)
        layout.addWidget(self.input)

        self.start_button.clicked.connect(self.start)
        self.restart_button.clicked.connect(self.restart)
        self.stop_button.clicked.connect(self.request_stop)
        self.copy_button.clicked.connect(self.copy_command)
        self.clear_button.clicked.connect(self.clear_output)
        self.macro_record_button.clicked.connect(self.start_macro_capture)
        self.macro_stop_button.clicked.connect(self.stop_macro_capture)
        self.macro_cancel_button.clicked.connect(self.cancel_macro_capture)
        self.macro_replay_button.clicked.connect(self.replay_macro_capture)
        self.input.returnPressed.connect(self.send_input)
        self.output.customContextMenuRequested.connect(self.show_output_context_menu)
        self.process.readyReadStandardOutput.connect(self.read_stdout)
        self.process.readyReadStandardError.connect(self.read_stderr)
        self.process.started.connect(self.on_started)
        self.process.errorOccurred.connect(self.on_error)
        self.process.finished.connect(self.on_finished)
        self.ssh_connection: SharedSshConnection | None = None
        if self.ssh_control_path:
            program = self.plan.command[0]
            ssh = program if ntpath.basename(program).lower() in {"ssh", "ssh.exe"} else "ssh"
            self.ssh_connection = SharedSshConnection(self.ssh_control_path, ssh, self)
            self.ssh_connection.changed.connect(self.publish_ssh_connection)
            self.publish_ssh_connection(self.ssh_connection.state)
        self.set_status("ready", "ready")
        self.apply_moba_macro_runtime_properties()
        self.update_process_actions()
        if autostart:
            self.start()

    def set_terminal_paint_frozen(self, frozen: bool) -> None:
        """Hold the terminal viewport steady while its workspace tab settles."""

        frozen = bool(frozen)
        self.setProperty("terminalTabPaintFrozen", frozen)
        self.output.setProperty("terminalTabPaintFrozen", frozen)
        # Frame rendering owns its own short-lived repaint guard. Do not
        # let a stale alternate-screen diagnostic flag keep the terminal
        # permanently invisible after a tab switch or failed redraw.
        self.output.setUpdatesEnabled(not frozen)
        if not frozen:
            pending_transcript = self._pending_terminal_transcript
            self._pending_terminal_transcript = None
            if pending_transcript is not None and self._pending_history_rows:
                self.render_terminal_transcript(pending_transcript, resume_history=True)
            elif pending_transcript is not None:
                self.render_terminal_transcript(pending_transcript)
            # Output may have arrived while painting was suppressed. One
            # queued repaint exposes the already-rendered transcript after
            # the final tab geometry is in place without blocking the UI.
            self.output_viewport.update()
            self.output.update()

    def terminal_button(self, label: str, icon_name: str, tooltip: str) -> QToolButton:
        button = _TerminalActionButton()
        button.setObjectName("terminalAction")
        button.setText(label)
        button.setToolTip(tooltip)
        action_key = label.lower().replace(" ", "-")
        button.setProperty("terminalActionKey", action_key)
        button.setProperty("terminalActionLabel", label)
        button.setProperty("terminalActionTooltip", tooltip)
        icon = getattr(QStyle.StandardPixmap, icon_name, QStyle.StandardPixmap.SP_FileIcon)
        button.setIcon(standard_style_icon(self, icon))
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        # The grid owns the available width.  Ignoring the button text size
        # hint lets resizeEvent cross its breakpoints instead of trapping the
        # parent window above a stale minimum width.
        button.setMinimumWidth(0)
        button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        button.setAccessibleName(label)
        return button

    def set_terminal_authentication_change_handler(
        self,
        handler: Callable[[TerminalPane, bool], None] | None,
    ) -> None:
        """Attach a host callback for interactive auth-prompt transitions."""

        self._authentication_change_handler = handler

    def _set_pipe_background(self, background: bool) -> None:
        set_limit = getattr(self.process, "set_read_ahead_limit", None)
        if callable(set_limit):
            self._background_pipe = background
            # Leave room for the next read while Qt consumes a whole batch.
            limit = (
                2 * self.BACKGROUND_READ_AHEAD_BYTES
                if background
                else self.OUTPUT_BUFFER_HIGH_WATER_BYTES
            )
            set_limit(limit)

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        self._history_timer.stop()
        self._set_pipe_background(True)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._set_pipe_background(False)
        if self._background_flush is not None:
            # The tab is active again. Do not wait behind other terminals.
            self._cancel_background_flush()
            self._process_output_timer.start(0)
        if self._background_frame_pending and self._pending_terminal_transcript is None:
            self.render_terminal_transcript(self._rendered_terminal_text)
        self._idle_tail_timer.stop()
        self._finish_deferred_scroll()

    def _prepare_idle_tail(self) -> None:
        # A tab hidden since the last batch must keep its deferred scroll.
        if self.isVisible():
            self._finish_deferred_scroll()

    def _finish_deferred_scroll(self) -> None:
        if self._follow_terminal_on_show:
            self._follow_terminal_on_show = False
            if self._terminal_follow_output and not self.output.textCursor().hasSelection():
                self.scroll_terminal_to_end()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.layout_terminal_actions(event.size().width())
        self.resize_terminal_backend()

    def terminal_cell_size(self) -> tuple[int, int]:
        metrics = self.output.fontMetrics()
        return max(1, metrics.horizontalAdvance("M")), max(1, metrics.lineSpacing())

    def resize_terminal_backend(self) -> None:
        if self._terminal_scroll_closed:
            return
        cell_width, cell_height = self.terminal_cell_size()
        viewport = self.output_viewport.size()
        if self.terminal_emulator.conpty_cursor_addressing:
            # Scrollbar policies change during alternate-screen switches.
            # Keep ConPTY's grid stable so that change does not emit another
            # console repaint before the primary viewport is restored.
            viewport = self.output.maximumViewportSize()
            vertical = _required_gui_value(self.output.verticalScrollBar(), "terminal vertical scroll bar")
            horizontal = _required_gui_value(self.output.horizontalScrollBar(), "terminal horizontal scroll bar")
            viewport.setWidth(viewport.width() - vertical.sizeHint().width())
            viewport.setHeight(viewport.height() - horizontal.sizeHint().height())
        if viewport.isEmpty():
            return
        document = _required_gui_value(self.output.document(), "terminal text document")
        margin = 2 * document.documentMargin()
        columns = max(20, int((viewport.width() - margin) // cell_width))
        rows = max(5, int((viewport.height() - margin) // cell_height))
        self._pending_terminal_size = (columns, rows)
        if not self._terminal_resize_timer.isActive():
            self._terminal_resize_timer.start()

    def flush_terminal_resize(self) -> None:
        pending = self._pending_terminal_size
        self._pending_terminal_size = None
        if pending is None or self._terminal_scroll_closed:
            return
        # Apply the new grid and forward its dimensions in the same turn.
        # Viewport resize events can arrive inside a document update.
        self.terminal_emulator.set_screen_size(*pending)
        if self.terminal_emulator.primary_reflow or self.terminal_emulator.alternate_screen_active:
            self.render_terminal_transcript(self.terminal_emulator.screen_text())
        resize = getattr(self.process, "setTerminalSize", None)
        if resize is not None:
            resize(*pending)
        self.terminalGridResized.emit(*pending)
        self._style_visible_history()

    def layout_terminal_actions(self, width: int) -> None:
        # Keep session controls next to the title in a product-style window.
        # A narrow split, a standalone pane and Native retain the stacked grid.
        window = _required_gui_value(self.window(), "terminal window")
        product = window.property("desktopLayout") not in (None, "", "native")
        inline = width >= 500 and product
        compact = inline or width < 620 or _short_native_window(window)
        columns = 9 if width >= 1500 or (compact and width >= 360) else 5
        layout_key = (columns, compact, inline, product)
        if self._terminal_action_layout == layout_key:
            return
        self._terminal_action_layout = layout_key
        self.header_layout.setDirection(
            QVBoxLayout.Direction.LeftToRight if inline else QVBoxLayout.Direction.TopToBottom
        )
        self.header_layout.setContentsMargins(*((6, 1, 4, 1) if inline else (8, 6, 8, 6)))
        self.header_layout.setStretch(0, 1 if inline else 0)
        self.action_grid.setHorizontalSpacing(1 if inline else 5)
        self.title.setMaximumWidth(150 if inline else 16777215)
        style = (
            Qt.ToolButtonStyle.ToolButtonIconOnly
            if compact
            else Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        )
        for index, button in enumerate(self.terminal_action_buttons):
            self.action_grid.removeWidget(button)
            button.setToolButtonStyle(style)
            button.setIcon((self.inline_action_icons if product else self.native_action_icons)[index])
            button.setSizePolicy(
                QSizePolicy.Policy.Fixed if inline else QSizePolicy.Policy.Ignored,
                QSizePolicy.Policy.Preferred,
            )
            self.action_grid.addWidget(button, index // columns, index % columns)
        self.action_grid.invalidate()
        self.header_layout.invalidate()
        self.header.updateGeometry()
        self.updateGeometry()

    def is_running(self) -> bool:
        return self.process.state() != QProcess.ProcessState.NotRunning

    def _on_terminal_scroll_value_changed(self, value: int) -> None:
        """Remember whether the user has intentionally left the live tail."""

        if (
            self._terminal_scroll_programmatic
            or self.output.property("terminalAlternateScreenRedraw")
            or self.output.property("terminalAlternateScreenScrollbarsHidden")
            or self.terminal_emulator.alternate_screen_active
        ):
            return
        scroll_bar = _required_gui_value(
            self.output.verticalScrollBar(),
            "terminal vertical scroll bar",
        )
        # QPlainTextEdit scrolls in lines. Moving even one line up leaves live follow.
        following = int(value) >= scroll_bar.maximum()
        self._terminal_follow_output = following
        if not following:
            self._terminal_force_follow_output = False
            self._restore_terminal_history()
        self.output.setProperty("terminalFollowOutput", following)
        self._style_visible_history()

    def _set_terminal_scroll_value(self, value: int) -> None:
        """Move the scroll bar without treating the move as user input."""

        scroll_bar = _required_gui_value(
            self.output.verticalScrollBar(),
            "terminal vertical scroll bar",
        )
        self._terminal_scroll_programmatic += 1
        try:
            scroll_bar.setValue(int(value))
        finally:
            self._terminal_scroll_programmatic = max(
                0,
                self._terminal_scroll_programmatic - 1,
            )

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        terminal_targets = (self.output, self.output_viewport)
        if watched is self.output_viewport and event.type() == QEvent.Type.Resize:
            self.resize_terminal_backend()
        if (
            watched is self.output_viewport and event.type() == QEvent.Type.Paint
            and self._pending_history_rows and not self._history_timer.isActive()
        ):
            # The workspace transition can spend a whole frame in layout.
            # Allow the live tail to reach the screen before attaching history.
            self._history_timer.start(16)
        if watched in terminal_targets and event.type() == QEvent.Type.FocusIn:
            # QApplication.focusChanged can lag behind native focus
            # delivery. Track the terminal surface at the source so a
            # subsequent workspace search always uses the pane that just
            # received focus.
            workspace = self.window()
            remember = getattr(workspace, "remember_terminal_focus", None)
            if callable(remember):
                remember(None, watched)
        if (
            watched is self.output_viewport
            and event.type() in _SGR_MOUSE_EVENTS
            and self.report_terminal_mouse_event(event)
        ):
            event.accept()
            return True
        if watched in terminal_targets and event.type() == QEvent.Type.MouseButtonPress:
            self.output.setFocus(Qt.FocusReason.MouseFocusReason)
            self.output.setProperty("terminalLastInputSurface", "viewport")
            if (
                event.button() == Qt.MouseButton.MiddleButton
                and self._terminal_middle_click_paste_enabled
            ):
                self.paste_middle_click_selection()
                event.accept()
                return True
            if (
                event.button() == Qt.MouseButton.RightButton
                and self._terminal_right_click_paste_enabled
                and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            ):
                # A second genuine click must never be swallowed just
                # because the first click is waiting for Qt's synthetic
                # context-menu event.
                self._cancel_right_click_paste_suppression()
                self._arm_right_click_paste_suppression()
                self.paste_to_terminal(gesture="right-click")
                event.accept()
                return True
        if watched in terminal_targets and event.type() == QEvent.Type.ContextMenu:
            # MobaXterm's fast path pastes on a plain right-click.  Keep
            # the complete context menu available through Shift+Right-click
            # (and let users switch the fast path off from that menu).
            modifiers = event.modifiers()
            if (
                self._terminal_mouse_mode
                and self.is_running()
                and not self._secret_prompt_active
                and event.reason() == QContextMenuEvent.Reason.Mouse
                and not modifiers & Qt.KeyboardModifier.ShiftModifier
            ):
                event.accept()
                return True
            if (
                self._terminal_right_click_paste_enabled
                and event.reason() == QContextMenuEvent.Reason.Mouse
                and not modifiers & Qt.KeyboardModifier.ShiftModifier
            ):
                if self._terminal_right_click_paste_pending:
                    self._cancel_right_click_paste_suppression()
                    event.accept()
                    return True
                self.paste_to_terminal(gesture="right-click")
                event.accept()
                return True
        if (
            watched is self.output_viewport
            and event.type() == QEvent.Type.MouseButtonRelease
            and event.button() == Qt.MouseButton.LeftButton
            and event.modifiers() & Qt.KeyboardModifier.ControlModifier
            and not self.output.textCursor().hasSelection()
        ):
            href = self.output.anchorAt(event.position().toPoint())
            if href and self.open_terminal_link(href):
                event.accept()
                return True
        if watched in terminal_targets and event.type() == QEvent.Type.InputMethod:
            composing = self.output.update_input_composition(
                event, display=self.is_running() and not self._secret_prompt_active,
            )
            committed = event.commitString()
            if committed:
                self.send_raw_input(committed.encode("utf-8"), record_macro=True)
            if composing or committed:
                event.accept()
                return True
        if watched in terminal_targets and event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Space and event.modifiers() == Qt.KeyboardModifier.ControlModifier:
                chooser = getattr(self.window(), "open_moba_quick_macros", None)
                if chooser is not None and chooser(self):
                    event.accept()
                    return True
            # The terminal event filter normally owns key delivery so
            # that readline, Vim, and ncurses receive exact TTY bytes.
            # Ctrl+Tab is the workspace traversal gesture, however; if
            # it reaches terminal_key_payload it becomes a remote Tab
            # byte before the window-level QShortcut can activate.
            if (
                event.key() == Qt.Key.Key_Tab
                and event.modifiers() & Qt.KeyboardModifier.ControlModifier
                and not event.modifiers()
                & (Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier)
            ):
                workspace = self.window()
                activate = getattr(
                    workspace,
                    "activate_previous_tab"
                    if event.modifiers() & Qt.KeyboardModifier.ShiftModifier
                    else "activate_next_tab",
                    None,
                )
                if callable(activate):
                    activate()
                    event.accept()
                    return True
            selection = self.output.textCursor().selectedText()
            if self.is_terminal_selection_navigation(event):
                # A terminal still needs a usable local scrollback selection.
                # Let QPlainTextEdit extend the cursor selection instead of sending
                # Shift+Arrow/Home/End/Page keys to the remote PTY.
                return super().eventFilter(watched, event)
            if (
                event.matches(QKeySequence.StandardKey.Copy) and selection
            ) or self.is_terminal_copy_shortcut(event):
                self.copy_terminal_selection()
                return True
            if event.matches(QKeySequence.StandardKey.Paste) or self.is_terminal_paste_shortcut(
                event
            ):
                self.paste_to_terminal()
                return True
            payload = self.terminal_key_payload(event)
            if payload is not None:
                # Ordinary terminal input after a local selection must be
                # delivered to the process, not replace the read-only
                # transcript.  Collapse the stale selection first so the
                # next output update starts from an unambiguous cursor.
                self.clear_terminal_selection_for_remote_input()
                self.send_raw_input(payload, record_macro=True)
                return True
        return super().eventFilter(watched, event)

    def report_terminal_mouse_event(self, event) -> bool:
        """Deliver negotiated xterm mouse events through the active terminal input."""

        mode = self._terminal_mouse_mode
        if not mode or not self.is_running() or self._secret_prompt_active:
            return False
        kind = event.type()
        modifiers = event.modifiers()
        release = kind == QEvent.Type.MouseButtonRelease
        if release:
            button = event.button()
            if button not in self._terminal_mouse_buttons:
                return False
            self._terminal_mouse_buttons.remove(button)
            codes = [_SGR_MOUSE_BUTTON_CODES[button]]
        elif modifiers & Qt.KeyboardModifier.ShiftModifier:
            return False
        elif kind == QEvent.Type.Wheel:
            codes = self.terminal_wheel_mouse_codes(event.angleDelta())
        elif kind == QEvent.Type.MouseMove:
            buttons = event.buttons()
            # Qt may deliver the release to another widget while reporting is suspended.
            self._terminal_mouse_buttons[:] = [
                button for button in self._terminal_mouse_buttons if buttons & button
            ]
            if mode == 1000 or (mode == 1002 and not self._terminal_mouse_buttons):
                return False
            motion_button_code = (
                _SGR_MOUSE_BUTTON_CODES[self._terminal_mouse_buttons[-1]]
                if self._terminal_mouse_buttons
                else 3
            )
            codes = [32 + motion_button_code]
        else:
            button = event.button()
            code = _SGR_MOUSE_BUTTON_CODES.get(button)
            if code is None:
                return False
            if button not in self._terminal_mouse_buttons:
                self._terminal_mouse_buttons.append(button)
            self.output.setFocus(Qt.FocusReason.MouseFocusReason)
            self.output.setProperty("terminalLastInputSurface", "viewport")
            codes = [code]

        point = event.position()
        cell_width, cell_height = self.terminal_cell_size()
        document = _required_gui_value(self.output.document(), "terminal output document")
        margin = document.documentMargin()
        cell = self.terminal_emulator.mouse_report_cell(
            int((point.x() - margin) // cell_width) + 1,
            int((point.y() - margin) // cell_height) + 1,
        )
        if kind == QEvent.Type.MouseMove and cell == self._terminal_mouse_cell:
            return True
        column, row = cell
        modifier_code = 8 * bool(modifiers & (Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier))
        modifier_code += 16 * bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        suffix = "m" if release else "M"
        if codes:
            self._terminal_mouse_cell = cell
            self.send_raw_input(b"".join(
                f"\x1b[<{code | modifier_code};{column};{row}{suffix}".encode("ascii")
                for code in codes
            ))
        return True

    def terminal_wheel_mouse_codes(self, delta: QPoint) -> list[int]:
        codes: list[int] = []
        for index, angle in enumerate((delta.y(), delta.x())):
            amount = self._terminal_mouse_wheel_remainder[index] + angle
            count, remainder = divmod(abs(amount), 120)
            backwards = amount < 0
            self._terminal_mouse_wheel_remainder[index] = -remainder if backwards else remainder
            # Bound a single event while preserving ordinary multi-notch input.
            codes.extend([64 + 2 * index + int(backwards)] * min(count, 32))
        return codes

    def _arm_right_click_paste_suppression(self) -> None:
        """Avoid duplicate Moba paste when Qt also emits a context event."""

        self._terminal_right_click_paste_generation += 1
        generation = self._terminal_right_click_paste_generation
        self._terminal_right_click_paste_pending = True
        QTimer.singleShot(
            500,
            lambda generation=generation: self._clear_right_click_paste_suppression(generation),
        )

    def _cancel_right_click_paste_suppression(self) -> None:
        self._terminal_right_click_paste_generation += 1
        self._terminal_right_click_paste_pending = False

    def _clear_right_click_paste_suppression(self, generation: int) -> None:
        if generation == self._terminal_right_click_paste_generation:
            self._terminal_right_click_paste_pending = False

    @staticmethod
    def is_terminal_selection_navigation(event) -> bool:
        """Return whether *event* extends the local scrollback selection."""

        if not (event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            return False
        return event.key() in {
            Qt.Key.Key_Left,
            Qt.Key.Key_Right,
            Qt.Key.Key_Up,
            Qt.Key.Key_Down,
            Qt.Key.Key_Home,
            Qt.Key.Key_End,
            Qt.Key.Key_PageUp,
            Qt.Key.Key_PageDown,
        }

    @staticmethod
    def is_terminal_copy_shortcut(event) -> bool:
        """Recognize the terminal-safe Ctrl+Shift+C copy shortcut."""

        modifiers = event.modifiers()
        return bool(
            event.key() == Qt.Key.Key_C
            and modifiers & Qt.KeyboardModifier.ControlModifier
            and modifiers & Qt.KeyboardModifier.ShiftModifier
            and not modifiers & Qt.KeyboardModifier.AltModifier
            and not modifiers & Qt.KeyboardModifier.MetaModifier
        )

    @staticmethod
    def is_terminal_paste_shortcut(event) -> bool:
        """Recognize the terminal-safe Ctrl+Shift+V paste shortcut."""

        modifiers = event.modifiers()
        return bool(
            event.key() == Qt.Key.Key_V
            and modifiers & Qt.KeyboardModifier.ControlModifier
            and modifiers & Qt.KeyboardModifier.ShiftModifier
            and not modifiers & Qt.KeyboardModifier.AltModifier
            and not modifiers & Qt.KeyboardModifier.MetaModifier
        )

    def clear_terminal_selection_for_remote_input(self) -> None:
        cursor = self.output.textCursor()
        if not cursor.hasSelection():
            return
        cursor.clearSelection()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.output.setTextCursor(cursor)
        self.output.setProperty(
            "terminalSelectionClearedForRemoteInput",
            True,
        )

    @staticmethod
    def validated_terminal_link(href: str) -> QUrl | None:
        """Return a safe browser target for an explicit terminal link action."""

        url = QUrl(str(href).strip())
        if (
            not url.isValid()
            or url.isRelative()
            or url.scheme().lower() not in {"http", "https"}
            or not url.host()
        ):
            return None
        return url

    def open_terminal_link(self, href: str) -> bool:
        """Open an HTTP(S) terminal link only after the user's Ctrl+click."""

        url = self.validated_terminal_link(href)
        if url is None:
            self.output.setProperty("terminalLastRejectedLink", str(href))
            return False
        self.output.setProperty("terminalLastOpenedLink", url.toString())
        opened = bool(QDesktopServices.openUrl(url))
        self.output.setProperty("terminalLastLinkOpenSucceeded", opened)
        return opened

    def terminal_key_payload(self, event) -> bytes | None:
        """Translate a focused terminal key event to conventional TTY bytes."""

        key = event.key()
        modifiers = event.modifiers()
        shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        control = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        alt = bool(modifiers & Qt.KeyboardModifier.AltModifier)
        meta = bool(modifiers & Qt.KeyboardModifier.MetaModifier)
        group_switch = bool(modifiers & Qt.KeyboardModifier.GroupSwitchModifier)
        if meta:
            return None
        text = event.text()
        if (
            text
            and (group_switch or (control and alt))
            and all(character.isprintable() for character in text)
        ):
            # Windows reports AltGr as Ctrl+Alt.  Preserve the composed
            # printable character instead of translating its physical key
            # to a terminal control byte (for example AltGr+Q -> "@").
            return text.encode("utf-8")
        if control and not alt and key == Qt.Key.Key_Space:
            return b"\x00"
        if control and int(Qt.Key.Key_A) <= int(key) <= int(Qt.Key.Key_Z):
            return bytes((int(key) - int(Qt.Key.Key_A) + 1,))
        if control and not alt:
            # Qt reports Ctrl-[ and the other control punctuation keys as
            # printable text.  They still need their conventional TTY
            # bytes (Ctrl-[ is Vim's canonical Escape sequence).
            control_punctuation = {
                "@": b"\x00",
                "[": b"\x1b",
                "\\": b"\x1c",
                "]": b"\x1d",
                "^": b"\x1e",
                "_": b"\x1f",
            }
            punctuation_payload = control_punctuation.get(text)
            if punctuation_payload is None:
                control_punctuation_keys = {
                    getattr(Qt.Key, "Key_At", object()): b"\x00",
                    getattr(Qt.Key, "Key_BracketLeft", object()): b"\x1b",
                    getattr(Qt.Key, "Key_Backslash", object()): b"\x1c",
                    getattr(Qt.Key, "Key_BracketRight", object()): b"\x1d",
                    getattr(Qt.Key, "Key_AsciiCircum", object()): b"\x1e",
                    getattr(Qt.Key, "Key_Underscore", object()): b"\x1f",
                }
                punctuation_payload = control_punctuation_keys.get(key)
                if punctuation_payload is None:
                    # Some Windows keyboard layouts expose punctuation as
                    # the printable ASCII key code but leave event.text()
                    # empty while Ctrl is held.  Keep Vim's Ctrl-[ and
                    # the remaining C0 punctuation controls reliable in
                    # that representation too.
                    punctuation_payload = {
                        0x40: b"\x00",
                        0x5B: b"\x1b",
                        0x5C: b"\x1c",
                        0x5D: b"\x1d",
                        0x5E: b"\x1e",
                        0x5F: b"\x1f",
                    }.get(int(key))
            if punctuation_payload is not None:
                return punctuation_payload
        if shift and key == Qt.Key.Key_Tab:
            return b"\x1b[Z"
        function_keys = {
            Qt.Key.Key_F1: b"\x1bOP",
            Qt.Key.Key_F2: b"\x1bOQ",
            Qt.Key.Key_F3: b"\x1bOR",
            Qt.Key.Key_F4: b"\x1bOS",
            Qt.Key.Key_F5: b"\x1b[15~",
            Qt.Key.Key_F6: b"\x1b[17~",
            Qt.Key.Key_F7: b"\x1b[18~",
            Qt.Key.Key_F8: b"\x1b[19~",
            Qt.Key.Key_F9: b"\x1b[20~",
            Qt.Key.Key_F10: b"\x1b[21~",
            Qt.Key.Key_F11: b"\x1b[23~",
            Qt.Key.Key_F12: b"\x1b[24~",
        }
        function_payload = function_keys.get(key)
        if function_payload is not None and not (shift or control):
            return b"\x1b" + function_payload if alt else function_payload
        cursor_navigation = {
            Qt.Key.Key_Up: "A",
            Qt.Key.Key_Down: "B",
            Qt.Key.Key_Right: "C",
            Qt.Key.Key_Left: "D",
            Qt.Key.Key_Home: "H",
            Qt.Key.Key_End: "F",
        }
        tilde_navigation = {
            Qt.Key.Key_Insert: 2,
            Qt.Key.Key_Delete: 3,
            Qt.Key.Key_PageUp: 5,
            Qt.Key.Key_PageDown: 6,
        }
        if key in cursor_navigation and (shift or alt or control):
            modifier = 1 + int(shift) + 2 * int(alt) + 4 * int(control)
            return f"\x1b[1;{modifier}{cursor_navigation[key]}".encode("ascii")
        if key in tilde_navigation and (shift or alt or control):
            modifier = 1 + int(shift) + 2 * int(alt) + 4 * int(control)
            return f"\x1b[{tilde_navigation[key]};{modifier}~".encode("ascii")
        application_cursor = self.terminal_emulator.application_cursor_keys_active
        cursor_prefix = b"\x1bO" if application_cursor else b"\x1b["
        special = {
            Qt.Key.Key_Return: (b"\r" if bool(getattr(self.process, "is_pty", False)) else b"\n"),
            Qt.Key.Key_Enter: (b"\r" if bool(getattr(self.process, "is_pty", False)) else b"\n"),
            Qt.Key.Key_Backspace: b"\x7f",
            Qt.Key.Key_Tab: b"\t",
            Qt.Key.Key_Escape: b"\x1b",
            Qt.Key.Key_Up: cursor_prefix + b"A",
            Qt.Key.Key_Down: cursor_prefix + b"B",
            Qt.Key.Key_Right: cursor_prefix + b"C",
            Qt.Key.Key_Left: cursor_prefix + b"D",
            Qt.Key.Key_Home: cursor_prefix + b"H",
            Qt.Key.Key_End: cursor_prefix + b"F",
            Qt.Key.Key_Insert: b"\x1b[2~",
            Qt.Key.Key_Delete: b"\x1b[3~",
            Qt.Key.Key_PageUp: b"\x1b[5~",
            Qt.Key.Key_PageDown: b"\x1b[6~",
        }
        payload = special.get(key)
        if payload is None:
            if not text or control:
                return None
            payload = text.encode("utf-8")
        return b"\x1b" + payload if alt and payload != b"\x1b" else payload

    def send_raw_input(self, payload: bytes, *, record_macro: bool = False) -> None:
        if not payload:
            return
        if not self.is_running():
            self.append_text("[stdin ignored: process is not running]\n")
            return
        accepted = self.process.write(payload)
        if accepted is None:
            accepted = len(payload)
        if record_macro:
            if accepted == len(payload):
                self.capture_macro_terminal_payload(payload)
            else:
                self.invalidate_macro_session()
        self.output.setProperty("terminalLastInputBytesRequested", len(payload))
        self.output.setProperty("terminalLastInputBytesAccepted", int(accepted))
        # Rendering the process response decides whether the user was
        # following the live tail.  Scrolling here unconditionally makes
        # cursor-addressed programs (notably htop) jump to the bottom on
        # every keypress and steals a deliberate scrollback position.
        interrupted = payload == b"\x03"
        submitted_line = b"\r" in payload or b"\n" in payload
        alternate = self.terminal_emulator.alternate_screen_active
        follow_live_tail = accepted > 0 and (
            interrupted or (submitted_line and not alternate)
        )
        self.output.setProperty("terminalInputPreservedScrollPosition", alternate or not follow_live_tail)
        if follow_live_tail:
            # A shell submission or interrupt brings the next prompt into
            # view. Defer this while a full-screen program owns the grid.
            self._terminal_force_follow_output = True
            self.output.setProperty("terminalInputRequestedLiveTail", True)
            if not alternate:
                self.scroll_terminal_to_end()
        else:
            self.output.setProperty("terminalInputRequestedLiveTail", False)
        if int(accepted) < len(payload):
            self.set_status("input error", "error")
            self.append_text(
                "\n[stdin error: terminal process did not accept the complete input]\n"
            )

    def paste_to_terminal(self, *, gesture: str = "action") -> None:
        self.paste_text_to_terminal(
            self._terminal_clipboard_provider().text(),
            gesture=gesture,
        )

    def paste_middle_click_selection(self) -> None:
        """Paste the X11 selection when available, otherwise the clipboard."""

        clipboard = self._terminal_clipboard_provider()
        text = ""
        if clipboard.supportsSelection():
            text = clipboard.text(QClipboard.Mode.Selection)
        if not text:
            text = clipboard.text()
        self.paste_text_to_terminal(text, gesture="middle-click")

    def paste_text_to_terminal(self, text: str, *, gesture: str) -> None:
        if not text:
            return
        self.output.setProperty("terminalLastPasteGesture", gesture)
        if self.is_running():
            payload = text.encode("utf-8")
            if self.terminal_emulator.bracketed_paste_active:
                # Vim, readline, and modern shells ask for bracketed paste
                # so pasted newlines are not mistaken for an immediate
                # sequence of commands.  Preserve that contract instead
                # of feeding the clipboard as an unbounded key stream.
                payload = b"\x1b[200~" + payload + b"\x1b[201~"
                self.output.setProperty("terminalLastPasteWasBracketed", True)
            else:
                self.output.setProperty("terminalLastPasteWasBracketed", False)
            self.send_raw_input(payload, record_macro=True)
            return
        self.input.insert(text)
        self.input.setFocus(Qt.FocusReason.OtherFocusReason)

    def set_terminal_right_click_paste_enabled(self, enabled: bool) -> None:
        self._cancel_right_click_paste_suppression()
        self._terminal_right_click_paste_enabled = bool(enabled)
        self.output.setProperty(
            "terminalRightClickPasteEnabled",
            self._terminal_right_click_paste_enabled,
        )
        self.output.setProperty(
            "terminalContextMenuGesture",
            "Shift+Right-click" if self._terminal_right_click_paste_enabled else "Right-click",
        )

    def set_terminal_middle_click_paste_enabled(self, enabled: bool) -> None:
        self._terminal_middle_click_paste_enabled = bool(enabled)
        self.output.setProperty(
            "terminalMiddleClickPasteEnabled",
            self._terminal_middle_click_paste_enabled,
        )

    def copy_terminal_selection(self) -> None:
        selection = (
            self.output.textCursor().selectedText().replace(SOFT_LINE_BREAK, "").replace("\u2029", "\n")
        )
        if selection:
            self.output.setProperty("terminalLastCopiedText", selection)
            clipboard = self._terminal_clipboard_provider()
            clipboard.setText(selection)
            # Another Windows process can briefly hold the native
            # clipboard. Qt retries reads in that case, but a failed first
            # OleSetClipboard call otherwise drops this copy operation.
            # Use the readback as one bounded retry point without sleeping
            # or blocking the GUI event loop.
            retried = clipboard.text() != selection
            if retried:
                clipboard.setText(selection)
            self.output.setProperty("terminalClipboardWriteRetried", retried)

    def build_output_context_menu(self) -> QMenu:
        if callable(self.output_context_menu_builder):
            menu = self.output_context_menu_builder(self)
            self.add_terminal_mouse_paste_menu(menu)
            return menu
        menu = QMenu(self.output)
        selection = bool(self.output.textCursor().selectedText())
        clipboard_text = bool(self._terminal_clipboard_provider().text())
        copy_action = _required_gui_value(menu.addAction("Copy"), "copy action")
        copy_action.setEnabled(selection)
        copy_action.triggered.connect(self.copy_terminal_selection)
        paste_action = _required_gui_value(
            menu.addAction("Paste to terminal"),
            "paste action",
        )
        paste_action.setEnabled(clipboard_text)
        paste_action.triggered.connect(self.paste_to_terminal)
        select_action = _required_gui_value(
            menu.addAction("Select all"),
            "select-all action",
        )
        select_action.triggered.connect(self.output.selectAll)
        self.add_terminal_mouse_paste_menu(menu)
        menu.addSeparator()
        clear_action = _required_gui_value(
            menu.addAction("Clear terminal"),
            "clear-terminal action",
        )
        clear_action.triggered.connect(self.clear_output)
        restart_action = _required_gui_value(
            menu.addAction("Restart session"),
            "restart-session action",
        )
        restart_action.setEnabled(bool(self.plan.command))
        restart_action.triggered.connect(self.restart)
        stop_action = _required_gui_value(
            menu.addAction("Stop session"),
            "stop-session action",
        )
        stop_action.setEnabled(self.is_running())
        stop_action.triggered.connect(self.request_stop)
        return menu

    def add_terminal_mouse_paste_menu(self, menu: QMenu) -> None:
        if bool(menu.property("terminalMousePasteMenuAdded")):
            return
        menu.setProperty("terminalMousePasteMenuAdded", True)
        mouse_menu = QMenu("Mouse paste behavior (this terminal)", menu)
        menu.addMenu(mouse_menu)
        mouse_menu.setObjectName("terminalMousePasteMenu")
        right_click_action = _required_gui_value(
            mouse_menu.addAction("Right-click pastes automatically"),
            "terminal right-click paste action",
        )
        right_click_action.setCheckable(True)
        right_click_action.setChecked(self._terminal_right_click_paste_enabled)
        right_click_action.toggled.connect(self.set_terminal_right_click_paste_enabled)
        middle_click_action = _required_gui_value(
            mouse_menu.addAction("Middle-click pastes"),
            "terminal middle-click paste action",
        )
        middle_click_action.setCheckable(True)
        middle_click_action.setChecked(self._terminal_middle_click_paste_enabled)
        middle_click_action.toggled.connect(self.set_terminal_middle_click_paste_enabled)
        mouse_menu.addSeparator()
        context_hint = _required_gui_value(
            mouse_menu.addAction(
                "Shift+Right-click opens this menu"
                if self._terminal_right_click_paste_enabled
                else "Right-click opens this menu"
            ),
            "terminal context-menu gesture hint",
        )
        context_hint.setEnabled(False)
        right_click_action.toggled.connect(
            lambda enabled, hint=context_hint: hint.setText(
                "Shift+Right-click opens this menu" if enabled else "Right-click opens this menu"
            )
        )

    def show_output_context_menu(self, position: QPoint) -> None:
        menu = self.build_output_context_menu()
        menu.exec(self.output_viewport.mapToGlobal(position))
        menu.deleteLater()

    def start(self) -> None:
        if self.is_running():
            return
        if not self.plan.command:
            self.append_text("[error] empty terminal command\n")
            return
        if self.process_output_pending():
            # A finished process can still have a bounded output tail.  Do
            # not let a manual Start/Restart clear bytes that have not yet
            # reached the transcript.
            self._restart_when_output_drained = True
            self.set_status("draining output", "stopping")
            self.schedule_process_output_flush(backlog=True)
            self.update_process_actions()
            return
        if self.profile is not None:
            try:
                assert_profile_launch_allowed(self.profile, surface="gui")
            except (OSError, ValueError) as exc:
                self.set_status("policy blocked", "blocked")
                self.append_text(f"[policy blocked] {exc}\n")
                self.update_process_actions()
                return
        self.invalidate_macro_session()
        self._clear_terminal_document()
        self.terminal_emulator.reset()
        self.sync_terminal_emulator_mode_properties()
        self._terminal_follow_output = True
        self._terminal_force_follow_output = False
        self.output.setProperty("terminalFollowOutput", True)
        self.reset_process_output_pipeline()
        self._restart_when_output_drained = False
        self.disarm_initial_pty_clear_recovery()
        self.set_status("starting", "starting")
        self.start_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.input.setEnabled(False)
        self.append_text(self.terminal_startup_context_text())
        self.arm_initial_pty_clear_recovery()
        runtime_override = self.property("terminalRuntimeCommand")
        if isinstance(runtime_override, (list, tuple)) and runtime_override:
            runtime_command = [str(argument) for argument in runtime_override]
        else:
            runtime_command = list(self.plan.command)
        runtime_command = openssh_command_without_windows_connection_sharing(runtime_command)
        process_property = getattr(self.process, "property", lambda _name: None)
        if bool(process_property("terminalOpenSshPipeFallback")):
            runtime_command = openssh_command_with_overrides(
                runtime_command,
                {
                    "BatchMode": "yes",
                    "ConnectTimeout": "10",
                    "StrictHostKeyChecking": "yes",
                },
            )
        self.process.setProgram(runtime_command[0])
        self.process.setArguments(runtime_command[1:])
        if self.plan.environment:
            environment = QProcessEnvironment.systemEnvironment()
            for key, value in self.plan.environment.items():
                environment.insert(key, value)
            self.process.setProcessEnvironment(environment)
        self.resize_terminal_backend()
        self.flush_terminal_resize()
        if self.ssh_connection is not None:
            self.ssh_connection.start_attempt()
        self.process.start()
        self.update_process_actions()

    def restart(self, *_args) -> None:
        if self.is_running():
            self.request_stop(restart=True)
            return
        self.start()

    def request_stop(
        self,
        *_args,
        policy: ProcessStopPolicy | None = None,
        restart: bool = False,
    ) -> bool:
        """Request process shutdown without blocking the GUI event loop."""

        if bool(self.property("terminalClosing")):
            self._restart_after_stop = False
        else:
            self._restart_after_stop = self._restart_after_stop or restart
        if not self.is_running():
            if self._restart_after_stop:
                self._restart_after_stop = False
                QTimer.singleShot(0, self.start)
            self.update_process_actions()
            return False
        active_policy = policy or self.STOP_POLICY
        self.invalidate_macro_session()
        self.set_status("stopping", "stopping")
        self.stop_button.setEnabled(False)
        self.append_text("\n[process stopping]\n")
        if self.ssh_connection is not None:
            self.ssh_connection.begin_close("restart-requested" if restart else "operator-stop")
        self.process.terminate()
        self._stop_timer.start(active_policy.terminate_timeout_ms)
        return True

    def kill_after_stop_timeout(self) -> None:
        if not self.is_running():
            return
        self.append_text("[process killed after graceful stop timeout]\n")
        self.process.kill()

    def prepare_for_close(self) -> None:
        """Prevent deferred restart work while a tab or window is closing."""

        self._terminal_scroll_closed = True
        self._follow_terminal_on_show = False
        self._terminal_scroll_generation += 1
        self._terminal_scroll_timer.stop()
        self._history_timer.stop()
        self._pending_history_rows = 0
        self.setProperty("terminalClosing", True)
        if self.ssh_connection is not None:
            self.ssh_connection.begin_close("tab-closed")
        self.invalidate_macro_session()
        self._stop_timer.stop()
        self.reset_process_output_pipeline()
        self._restart_when_output_drained = False
        self._restart_after_stop = False

    def stop(self, policy: ProcessStopPolicy | None = None) -> ProcessStopResult:
        self._stop_timer.stop()
        self._restart_after_stop = False
        if not self.is_running():
            self.update_process_actions()
            return ProcessStopResult(
                was_running=False,
                terminate_requested=False,
                kill_requested=False,
                finished=True,
            )
        self.invalidate_macro_session()
        self.set_status("stopping", "stopping")
        self.stop_button.setEnabled(False)
        self.append_text("\n[process stopping]\n")
        if self.ssh_connection is not None:
            self.ssh_connection.begin_close("operator-stop")
        result = stop_process(
            self.process,
            not_running_state=QProcess.ProcessState.NotRunning,
            policy=policy or self.STOP_POLICY,
        )
        if result.kill_requested:
            self.append_text("[process killed after graceful stop timeout]\n")
        if not result.finished:
            self.append_text("[warning] process did not exit after kill request]\n")
        self.update_process_actions()
        return result

    def copy_command(self) -> None:
        selection = (
            self.output.textCursor().selectedText().replace(SOFT_LINE_BREAK, "").replace("\u2029", "\n")
        )
        clipboard_text = selection or self.plan.printable()
        self.append_text("\n[selected output copied]\n" if selection else "\n[command copied]\n")
        # Updating the transcript can invalidate delayed clipboard ownership
        # on the Windows Qt platform.  Flush the resulting posted selection
        # update without accepting new user input, then publish the detached
        # string so the stale selection event cannot clear the fresh copy.
        self.output.setProperty("terminalLastCopiedText", clipboard_text)
        _application_instance().processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        clipboard = self._terminal_clipboard_provider()
        clipboard.setText(clipboard_text)
        _application_instance().processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        # A different Windows process can hold the native clipboard for a
        # short interval.  Keep this path consistent with the interactive
        # terminal copy action: verify the write and make one bounded retry
        # without sleeping or blocking the GUI event loop.
        retried = clipboard.text() != clipboard_text
        if retried:
            clipboard.setText(clipboard_text)
            _application_instance().processEvents(
                QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents
            )
        self.output.setProperty("terminalClipboardWriteRetried", retried)

    def clear_output(self) -> None:
        self._terminal_follow_output = True
        self._terminal_force_follow_output = False
        self.output.setProperty("terminalFollowOutput", True)
        self._clear_terminal_document()
        self.terminal_emulator.reset()
        self.sync_terminal_emulator_mode_properties()
        self.reset_process_output_pipeline()
        self._restart_when_output_drained = False
        if self.startup_preamble:
            self.append_text(self.startup_preamble)
        if self.show_launch_command:
            self.append_text(f"$ {self.plan.printable()}\n")

    def set_launch_command_echo_visible(
        self,
        visible: bool,
        *,
        rewrite_current: bool = True,
    ) -> None:
        self.show_launch_command = bool(visible)
        self.output.setProperty(
            "terminalLaunchCommandEchoVisible",
            self.show_launch_command,
        )
        if self.show_launch_command or not rewrite_current:
            return
        command_line = f"$ {self.plan.printable()}\n"
        current = self._rendered_terminal_text.replace(SOFT_LINE_BREAK, "")
        if command_line not in current:
            return
        self.set_terminal_transcript(current.replace(command_line, "", 1))

    def set_startup_preamble(self, text: str, *, inject_current: bool = True) -> None:
        """Keep a truthful session preamble inside the scrollable transcript."""

        normalized = text.rstrip()
        self.startup_preamble = f"{normalized}\n\n" if normalized else ""
        self.output.setProperty("terminalStartupPreamble", normalized)
        self.output.setProperty(
            "terminalStartupPreambleScrollable",
            bool(self.startup_preamble),
        )
        if not inject_current or not self.startup_preamble:
            return
        current = self._rendered_terminal_text.replace(SOFT_LINE_BREAK, "")
        if current.startswith(self.startup_preamble):
            return
        self.set_terminal_transcript(f"{self.startup_preamble}{current}")

    def terminal_startup_context_text(self) -> str:
        """Return the app-owned context that precedes process output."""

        parts = [self.startup_preamble]
        if self.show_launch_command:
            parts.append(f"$ {self.plan.printable()}\n")
        parts.extend(f"[note] {note}\n" for note in self.plan.notes)
        if self._terminal_backend_warning:
            parts.append(f"[warning] {self._terminal_backend_warning}\n")
        return "".join(parts)

    def send_input(self) -> None:
        raw_line = self.input.text()
        self.input.clear()
        if not self.is_running():
            self.append_text("[stdin ignored: process is not running]\n")
            return
        secret_input = self._secret_prompt_active
        self.input.setProperty("terminalLastSubmissionWasSecret", secret_input)
        line = raw_line
        if not secret_input:
            self.capture_macro_input(raw_line)
            line = normalise_local_shell_input(raw_line, self.plan)
        self.input.setProperty("terminalLastSubmittedText", "" if secret_input else raw_line)
        self.input.setProperty("terminalLastCommandSent", "" if secret_input else line)
        self.input.setProperty("terminalLastCommandTranslated", line != raw_line)
        # A terminal Enter key is carriage return.  Preserve LF for the
        # ordinary pipe backend so conventional line readers still receive
        # a complete line when no local PTY is available.
        terminator = "\r" if bool(getattr(self.process, "is_pty", False)) else "\n"
        self.send_raw_input((line + terminator).encode("utf-8"))

    def macro_capture_name(self) -> str:
        slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", self.plan.title).strip("-").lower()
        return f"{slug or 'terminal'}-live"

    def macro_pane_id(self) -> str:
        raw = str(
            self.property("mobaConnectedRouteActiveTabLabel") or self.plan.title or "terminal-pane"
        )
        slug = re.sub(r"[^A-Za-z0-9_.:-]+", "-", raw).strip("-") or "terminal-pane"
        return f"{slug}-{id(self):x}"

    def start_macro_capture(self) -> None:
        if self._secret_prompt_active:
            self.append_text("\n[macro recording unavailable during secret input]\n")
            return
        if self.macro_replay_active or (self.macro_capture_state is not None and self.macro_capture_state.active):
            return
        self.macro_replay_sequence += 1
        self.macro_capture_state = start_terminal_macro_capture(
            self.macro_capture_name(),
            pane_id=self.macro_pane_id(),
        )
        self.macro_last_event_at = time.monotonic()
        self.macroRecordingChanged.emit()
        self.append_text("\n[macro recording started]\n")
        self.apply_moba_macro_runtime_properties()
        self.update_process_actions()

    def macro_event_delay_ms(self) -> int:
        now = time.monotonic()
        previous = self.macro_last_event_at or now
        self.macro_last_event_at = now
        return max(0, int((now - previous) * 1000))

    def capture_macro_input(self, line: str, *, enter: bool = True) -> None:
        state = self.macro_capture_state
        if state is None or not state.active:
            return
        capture_terminal_macro_input(state, line, enter=enter, delay_ms=self.macro_event_delay_ms())
        self.apply_moba_macro_runtime_properties()

    def capture_macro_terminal_payload(self, payload: bytes) -> None:
        state = self.macro_capture_state
        if self._secret_prompt_active or state is None or not state.active:
            return
        enter = payload in (b"\r", b"\n")
        try:
            self.capture_macro_input("" if enter else payload.decode("utf-8"), enter=enter)
        except ValueError:
            self.cancel_macro_capture(announce=False)
            self.append_text("\n[macro recording stopped on an unsupported terminal key or paste]\n")

    def stop_macro_capture(
        self, *, save: Callable[[MobaMacroRecording], MobaMacroRecording | None] | None = None,
    ) -> None:
        state = self.macro_capture_state
        if state is None or not state.active:
            return
        self.macro_capture_state = None
        self.macro_last_event_at = None
        self.macroRecordingChanged.emit()
        try:
            recording = finish_terminal_macro_capture(
                state,
                description="Captured from the PyQt terminal pane.",
                tags=["gui", "live"],
            )
        except ValueError as exc:
            self.append_text(f"\n[macro recording ignored: {exc}]\n")
        else:
            result = save(recording) if save is not None else recording
            if self._terminal_scroll_closed:
                return
            if result is not None:
                self.macro_last_recording = result
                self.append_text(f"\n[macro recording saved: {result.name}]\n")
        self.apply_moba_macro_runtime_properties()
        self.update_process_actions()

    def cancel_macro_capture(self, *, announce: bool = True) -> None:
        self.macro_replay_sequence += 1
        state = self.macro_capture_state
        if state is not None and state.active:
            cancel_terminal_macro_capture(state)
            if announce:
                self.append_text("\n[macro recording cancelled]\n")
            self.macro_capture_state = None
            self.macro_last_event_at = None
            self.macroRecordingChanged.emit()
        elif self.macro_replay_active:
            self.macro_replay_cancelled = True
            self.macro_replay_active = False
            if announce:
                self.append_text("\n[macro replay cancelled]\n")
        self.apply_moba_macro_runtime_properties()
        self.update_process_actions()

    def invalidate_macro_session(self, *, announce: bool = True) -> None:
        if self.macro_capture_state is not None or self.macro_replay_active:
            self.cancel_macro_capture(announce=announce)
        else:
            self.macro_replay_sequence += 1

    def confirm_macro_replay(self, recording: MobaMacroRecording) -> Literal["timed", "immediate"] | None:
        dialog = QMessageBox(self)
        dialog.setWindowTitle("Replay terminal macro")
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(f"Replay {recording.name} in {self.plan.title}?")
        dialog.setInformativeText(f"This sends {len(recording.events)} recorded events to the running session.")
        dialog.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
        dialog.setDefaultButton(QMessageBox.StandardButton.Cancel)
        skip_pauses = QCheckBox("Skip recorded pauses")
        skip_pauses.setToolTip("Send the recorded input in order without waiting between events.")
        dialog.setCheckBox(skip_pauses)
        try:
            if dialog.exec() != QMessageBox.StandardButton.Yes:
                return None
            return "immediate" if skip_pauses.isChecked() else "timed"
        finally:
            dialog.deleteLater()

    def replay_macro_capture(
        self, *, saved: MobaMacroRecording | None = None, still_current: Callable[[], bool] | None = None,
    ) -> None:
        if self._secret_prompt_active:
            self.append_text("\n[macro replay unavailable during secret input]\n")
            return
        recording = saved if saved is not None else self.macro_last_recording
        if recording is None:
            self.append_text("\n[macro replay unavailable: no recorded macro]\n")
            return
        if self.process.state() != QProcess.ProcessState.Running:
            self.append_text("\n[macro replay unavailable: process is not running]\n")
            return
        if self.macro_replay_active:
            return
        process, reviewed_sequence = self.process, self.macro_replay_sequence
        timing = self.confirm_macro_replay(recording)
        if timing is None:
            return
        if self._terminal_scroll_closed:
            return
        # The modal question runs a nested event loop. Output, disconnects,
        # and restart can occur before the operator answers it.
        if (
            reviewed_sequence != self.macro_replay_sequence
            or process is not self.process
            or process.state() != QProcess.ProcessState.Running
            or (saved is None and recording is not self.macro_last_recording)
            or (still_current is not None and not still_current())
        ):
            self.append_text("\n[macro replay cancelled because the session changed during review]\n")
            return
        injection = build_terminal_macro_replay_injection(
            recording, pane_id=self.macro_pane_id(), skip_pauses=timing == "immediate",
        )
        self.macro_last_injection = injection
        self.macro_replay_sequence += 1
        self.macro_replay_cancelled = False
        self.macro_replay_active = True
        sequence = self.macro_replay_sequence
        self._schedule_macro_replay_step(injection, sequence, 0)
        self.append_text(f"\n[macro replay queued: {injection.event_count} event(s)]\n")
        self.apply_moba_macro_runtime_properties()
        self.update_process_actions()

    def _schedule_macro_replay_step(
        self, injection: MobaMacroTerminalReplayInjection, sequence: int, index: int,
    ) -> None:
        def send_next() -> None:
            if sequence != self.macro_replay_sequence or not self.macro_replay_active:
                return
            self.write_macro_replay_payload(injection.injected_payloads[index], sequence)
            if not self.macro_replay_active:
                return
            if index + 1 == injection.event_count:
                self.finish_macro_replay_queue(sequence)
            else:
                self._schedule_macro_replay_step(injection, sequence, index + 1)

        QTimer.singleShot(injection.steps[index].delay_ms, Qt.TimerType.PreciseTimer, send_next)

    def write_macro_replay_payload(self, payload: str, sequence: int) -> None:
        if sequence != self.macro_replay_sequence or self.macro_replay_cancelled:
            return
        if not self.is_running():
            self.append_text("\n[macro replay stopped: process is not running]\n")
            self.finish_macro_replay_queue(sequence)
            return
        if self._secret_prompt_active:
            self.invalidate_macro_session(announce=False)
            return
        if bool(getattr(self.process, "is_pty", False)) and payload.endswith("\n"):
            payload = payload[:-1] + "\r"
        data = payload.encode("utf-8")
        accepted = self.process.write(data)
        if accepted is not None and accepted != len(data):
            self.append_text("\n[macro replay stopped: terminal did not accept the complete event]\n")
            self.invalidate_macro_session()
            return
        self.setProperty("mobaMacroReplayInjectedPayload", payload)
        self.input.setProperty("mobaMacroReplayInjectedPayload", payload)
        self.output.setProperty("mobaMacroReplayInjectedPayload", payload)

    def finish_macro_replay_queue(self, sequence: int) -> None:
        if sequence != self.macro_replay_sequence:
            return
        self.macro_replay_active = False
        self.apply_moba_macro_runtime_properties()
        self.update_process_actions()

    def apply_moba_macro_runtime_properties(self) -> None:
        state = self.macro_capture_state
        recording = self.macro_last_recording
        injection = self.macro_last_injection
        active = bool(state is not None and state.active)
        event_count = len(state.events) if state is not None else 0
        widgets = [
            self,
            self.input,
            self.output,
            self.macro_record_button,
            self.macro_stop_button,
            self.macro_cancel_button,
            self.macro_replay_button,
        ]
        for widget in widgets:
            widget.setProperty("mobaMacroTerminalCaptureSchema", MOBA_MACRO_TERMINAL_CAPTURE_SCHEMA)
            widget.setProperty("mobaMacroTerminalReplaySchema", MOBA_MACRO_TERMINAL_REPLAY_SCHEMA)
            widget.setProperty(
                "mobaMacroPaneId", state.pane_id if state is not None else self.macro_pane_id()
            )
            widget.setProperty("mobaMacroCaptureActive", active)
            widget.setProperty(
                "mobaMacroCaptureCancelled", bool(state is not None and state.cancelled)
            )
            widget.setProperty("mobaMacroCaptureEventCount", event_count)
            widget.setProperty("mobaMacroCaptureControls", ["record", "stop", "cancel"])
            widget.setProperty("mobaMacroCaptureSource", "pyqt-terminal-pane")
            widget.setProperty(
                "mobaMacroLastRecordingName", recording.name if recording is not None else ""
            )
            widget.setProperty(
                "mobaMacroLastRecordingInputSha256",
                recording.to_dict()["input_sha256"] if recording is not None else "",
            )
            widget.setProperty(
                "mobaMacroReplayInjectionSchema", injection.schema if injection is not None else ""
            )
            widget.setProperty(
                "mobaMacroReplayInjectedEventCount",
                injection.event_count if injection is not None else 0,
            )
            widget.setProperty(
                "mobaMacroReplayPerKeystrokeTiming", bool(injection is not None and injection.steps)
            )
            widget.setProperty("mobaMacroReplayCancelSupported", True)
            widget.setProperty("mobaMacroReplayActive", self.macro_replay_active)
            widget.setProperty("mobaMacroReplayCancelled", self.macro_replay_cancelled)

    def read_stdout(self) -> None:
        self.pull_process_output_channel("stdout")

    def read_stderr(self) -> None:
        self.pull_process_output_channel("stderr")

    def process_output_pending(self) -> bool:
        return bool(
            self._process_output_buffer
            or self._process_output_flush_scheduled
            or self._process_output_trailers
            or self._process_output_decode_final_pending
            or self._process_output_end_pending
            or (self._process_output_source_end_pending and not self._process_output_source_drained)
        )

    def reset_process_output_pipeline(self) -> None:
        """Reset one completed stream without leaving transport readers paused."""

        self.remote_directory = None
        self.output.clear_input_composition()
        self._process_output_timer.stop()
        self._cancel_background_flush()
        self.output.live_frame_pending = False
        self._process_output_flush_scheduled = False
        self._process_output_buffer.clear()
        self._process_output_decoder.reset()
        self._process_output_decode_final_pending = False
        self._process_output_end_pending = False
        self._process_output_source_end_pending = False
        self._process_output_source_drained = True
        self._process_output_trailers.clear()
        self._process_output_flush_count = 0
        self.output.setProperty("terminalOutputBufferedBytes", 0)
        self.output.setProperty("terminalOutputFlushCount", 0)
        self.output.setProperty("terminalOutputDeferredTrailerCount", 0)
        # Resume last: native transports may synchronously emit retained
        # output from their pause setter. The clean decoder/queue must be
        # ready before that byte-preserving callback can run.
        self.set_process_output_read_paused(False)

    def set_process_output_read_paused(self, paused: bool) -> None:
        """Apply byte-preserving transport backpressure when supported."""

        enabled = bool(paused)
        if enabled == self._process_output_read_paused:
            return
        self._process_output_read_paused = enabled
        self.output.setProperty("terminalOutputReadPaused", enabled)
        setter = getattr(self.process, "setOutputPaused", None)
        self.output.setProperty(
            "terminalOutputBackpressureAvailable",
            callable(setter),
        )
        if callable(setter):
            setter(enabled)

    def read_process_output_chunk(self, channel: str, max_bytes: int) -> bytes:
        """Read a bounded transport prefix without discarding the remainder."""

        method_name = "readStandardError" if channel == "stderr" else "readStandardOutput"
        bounded_reader = getattr(self.process, method_name, None)
        if callable(bounded_reader):
            return bytes(bounded_reader(max_bytes))
        read = getattr(self.process, "read", None)
        set_channel = getattr(self.process, "setReadChannel", None)
        if callable(read) and callable(set_channel):
            process_channel = (
                QProcess.ProcessChannel.StandardError
                if channel == "stderr"
                else QProcess.ProcessChannel.StandardOutput
            )
            set_channel(process_channel)
            payload = read(max_bytes)
            return bytes(payload) if payload is not None else b""
        # Every production terminal backend supports a bounded reader.  The
        # fallback keeps compatibility with small test doubles only.
        fallback = getattr(
            self.process,
            "readAllStandardError" if channel == "stderr" else "readAllStandardOutput",
        )
        return bytes(fallback())

    def _output_read_limits(self) -> tuple[int, int]:
        high = self.OUTPUT_BUFFER_HIGH_WATER_BYTES
        low = self.OUTPUT_BUFFER_LOW_WATER_BYTES
        if self._background_pipe and not self._process_output_source_end_pending:
            # Pause the reader before every hidden tab fills its entire buffer.
            high = min(high, self.BACKGROUND_READ_AHEAD_BYTES)
            low = min(low, self.BACKGROUND_READ_AHEAD_BYTES // 4)
        return high, low

    def pull_process_output_channel(self, channel: str) -> tuple[int, bool]:
        """Fill the GUI queue up to its high-water mark.

        The boolean result records that an empty read was observed.  Once
        the process has ended, observing both channels empty is the safe
        boundary for final UTF-8 decoding and lifecycle trailers.
        """

        total = 0
        observed_empty = False
        high_water, _ = self._output_read_limits()
        while len(self._process_output_buffer) < high_water:
            allowance = high_water - len(self._process_output_buffer)
            payload = self.read_process_output_chunk(
                channel,
                min(self.OUTPUT_READ_CHUNK_BYTES, allowance),
            )
            if not payload:
                observed_empty = True
                break
            total += len(payload)
            self.queue_process_output(payload)
        if len(self._process_output_buffer) >= high_water:
            self.set_process_output_read_paused(True)
        return total, observed_empty

    def pull_ended_process_output(self) -> None:
        """Incrementally consume bytes retained by an ended transport."""

        if not self._process_output_source_end_pending:
            return
        if len(self._process_output_buffer) > self.OUTPUT_BUFFER_LOW_WATER_BYTES:
            return
        self.set_process_output_read_paused(False)
        _stdout_bytes, stdout_empty = self.pull_process_output_channel("stdout")
        if len(self._process_output_buffer) >= self.OUTPUT_BUFFER_HIGH_WATER_BYTES:
            return
        _stderr_bytes, stderr_empty = self.pull_process_output_channel("stderr")
        if stdout_empty and stderr_empty:
            self._process_output_source_drained = True

    def refill_process_output(self) -> None:
        """Pull retained transport bytes whenever the GUI queue has capacity."""

        high_water, low_water = self._output_read_limits()
        if len(self._process_output_buffer) > low_water:
            return
        self.set_process_output_read_paused(False)
        if self._process_output_source_end_pending:
            self.pull_ended_process_output()
            return
        self.pull_process_output_channel("stdout")
        if len(self._process_output_buffer) < high_water:
            self.pull_process_output_channel("stderr")

    def schedule_process_output_flush(self, *, backlog: bool = False) -> None:
        # A normal shell command should be visible as soon as Qt returns
        # to its event loop. Full-screen apps still get one short frame
        # window to coalesce redraw fragments without delaying input.
        alternate_screen_active = bool(self.terminal_emulator.alternate_screen_active)
        delay_ms = 16 if alternate_screen_active and not backlog else 0
        self.output.setProperty("terminalOutputFlushDelayMs", delay_ms)
        self.output.setProperty(
            "terminalOutputFlushMode",
            "alternate-screen-coalesced"
            if alternate_screen_active and not backlog
            else "next-event-turn",
        )
        if self._process_output_flush_scheduled:
            if delay_ms == 0 and self._process_output_timer.remainingTime() > 0:
                self._process_output_timer.start(0)
            return
        self._process_output_flush_scheduled = True
        self._process_output_timer.start(delay_ms)

    def queue_process_output(self, payload: bytes) -> None:
        """Coalesce one event-loop burst before rebuilding the transcript.

        Full-screen programs redraw by emitting many small chunks. Feeding
        every chunk directly into QPlainTextEdit can starve key events and make
        the terminal look frozen. A frame-bounded 16 ms timer preserves
        ordering, collapses the burst into one render pass, and leaves time
        for keyboard, resize and tab events when a command floods the PTY.
        """

        if not payload:
            return
        if bool(self.property("terminalClosing")):
            return
        self._process_output_buffer.append(payload)
        self.output.setProperty(
            "terminalOutputBufferedBytes",
            len(self._process_output_buffer),
        )
        if len(self._process_output_buffer) >= self.OUTPUT_BUFFER_HIGH_WATER_BYTES:
            self.set_process_output_read_paused(True)
        self.schedule_process_output_flush()

    def _output_timer_ready(self) -> None:
        # Keep small prompts and active terminals on the direct path.
        if (
            len(self._process_output_buffer) >= self.BACKGROUND_BATCH_BYTES
            and not self.isVisible()
            and self.parentWidget() is not None
        ):
            app = _application_instance()
            timer = app.findChild(
                _BackgroundOutputTimer, options=Qt.FindChildOption.FindDirectChildrenOnly,
            )
            if timer is None:
                timer = _BackgroundOutputTimer(app)
            self._background_flush = timer
            timer.enqueue(self)
        else:
            self.flush_process_output()

    def _cancel_background_flush(self) -> None:
        if self._background_flush is not None:
            self._background_flush.discard(self)
            self._background_flush = None

    def flush_process_output(self) -> None:
        self._cancel_background_flush()
        self._process_output_flush_scheduled = False
        if not self._process_output_buffer:
            self.refill_process_output()
        if not self._process_output_buffer:
            self.finish_deferred_process_output()
            return
        # Keep each redraw small and yield to input, resize and tab events
        # between chunks. Backlogged output does not wait for a frame timer.
        payload = self._process_output_buffer.take(self.OUTPUT_RENDER_TURN_BUDGET_BYTES)
        self._process_output_flush_count += 1
        self.output.setProperty(
            "terminalOutputBufferedBytes",
            len(self._process_output_buffer),
        )
        self.output.setProperty(
            "terminalOutputFlushCount",
            self._process_output_flush_count,
        )
        # Consecutive zero timers can run before Qt delivers a queued
        # update. Present the previous live tail before overwriting it.
        # Do not enter a nested event loop or force hidden/alternate paints.
        # Qt can keep a minimized window's children visible even though
        # its backing store cannot present them. Restore paints the latest tail.
        if (
            self.output.live_frame_pending
            and self._live_tail_visible()
            and not (self.output.window() or self.output).isMinimized()
        ):
            self.output_viewport.repaint()
        self.append_decoded_process_output(payload)
        self.output.live_frame_pending = self._live_tail_visible()
        if len(self._process_output_buffer) <= self.OUTPUT_BUFFER_LOW_WATER_BYTES:
            self.refill_process_output()
        if self._process_output_buffer:
            self.schedule_process_output_flush(backlog=True)
        else:
            self.finish_deferred_process_output()

    def _live_tail_visible(self) -> bool:
        return (
            self.output.isVisible() and self.output.updatesEnabled()
            and self._terminal_follow_output and not self._terminal_scroll_closed
            and not self.terminal_emulator.alternate_screen_active
            and not self.output.textCursor().hasSelection()
        )

    def flush_process_output_now(self) -> None:
        """Drain a bounded prefix at shutdown and defer the remainder.

        A process can exit immediately after emitting megabytes of output.
        Rendering that entire tail inside ``finished`` or ``errorOccurred``
        blocks the Qt event loop and makes the window appear hung. Render
        one normal batch synchronously and drain the remainder on later event
        turns without changing byte order.
        """

        self._process_output_flush_scheduled = False
        self._process_output_timer.stop()
        self._cancel_background_flush()
        remaining_budget = self.OUTPUT_SYNC_DRAIN_BUDGET_BYTES
        while self._process_output_buffer and remaining_budget > 0:
            payload = self._process_output_buffer.take(
                min(self.OUTPUT_RENDER_BATCH_BYTES, remaining_budget)
            )
            remaining_budget -= len(payload)
            self._process_output_flush_count += 1
            self.output.setProperty(
                "terminalOutputBufferedBytes",
                len(self._process_output_buffer),
            )
            self.output.setProperty(
                "terminalOutputFlushCount",
                self._process_output_flush_count,
            )
            self.append_decoded_process_output(payload)
        if len(self._process_output_buffer) <= self.OUTPUT_BUFFER_LOW_WATER_BYTES:
            self.refill_process_output()
        if self._process_output_buffer:
            self.schedule_process_output_flush(backlog=True)
        else:
            self.finish_deferred_process_output()

    def append_decoded_process_output(self, payload: bytes) -> None:
        """Decode one byte batch without corrupting split UTF-8 sequences."""

        text = self._process_output_decoder.decode(payload, final=False)
        if not text:
            return
        self.append_process_text(text)

    def queue_process_output_trailer(self, text: str) -> None:
        """Render app-owned exit/error text after every queued process byte."""

        if not text:
            return
        if (
            self._process_output_buffer
            or self._process_output_flush_scheduled
            or (self._process_output_source_end_pending and not self._process_output_source_drained)
            or self._process_output_decode_final_pending
            or self._process_output_end_pending
        ):
            self._process_output_trailers.append(text)
            self.output.setProperty(
                "terminalOutputDeferredTrailerCount",
                len(self._process_output_trailers),
            )
            self.schedule_process_output_flush(backlog=True)
            return
        self.append_terminal_notice(text)

    def mark_process_output_end(self) -> None:
        """Record that no new process bytes may follow the retained tail."""

        self._process_output_source_end_pending = True
        self._process_output_source_drained = False
        self._process_output_decode_final_pending = True
        self._process_output_end_pending = True
        self.pull_ended_process_output()

    def finish_deferred_process_output(self) -> None:
        """Publish ordered trailers and a requested restart after tail drain."""

        if self._process_output_buffer:
            return
        if self._process_output_source_end_pending and not self._process_output_source_drained:
            self.pull_ended_process_output()
            if self._process_output_buffer:
                self.schedule_process_output_flush(backlog=True)
            elif not self._process_output_source_drained:
                self.schedule_process_output_flush(backlog=True)
            return
        if self._process_output_decode_final_pending:
            final_text = self._process_output_decoder.decode(b"", final=True)
            self._process_output_decoder.reset()
            self._process_output_decode_final_pending = False
            if final_text:
                self.append_process_text(final_text)
        if self._process_output_end_pending:
            transcript = self.terminal_emulator.end_of_stream()
            self._process_output_end_pending = False
            self._process_output_source_end_pending = False
            self._process_output_source_drained = True
            self.sync_terminal_emulator_mode_properties()
            self.render_terminal_transcript(transcript)
        trailers = self._process_output_trailers
        self._process_output_trailers = []
        self.output.setProperty("terminalOutputDeferredTrailerCount", 0)
        for trailer in trailers:
            self.append_terminal_notice(trailer)
        if self._restart_when_output_drained and not bool(self.property("terminalClosing")):
            self._restart_when_output_drained = False
            QTimer.singleShot(0, self.start)

    @staticmethod
    def is_initial_conpty_screen_clear(text: str) -> bool:
        """Recognize the bounded console-initialization clear emitted by ConPTY."""

        return "\x1b[?9001h" in text and "\x1b[2J" in text

    def arm_initial_pty_clear_recovery(self) -> None:
        armed = bool(
            getattr(self.process, "is_pty", False)
            and getattr(self.process, "transport_backend", "windows-conpty") == "windows-conpty"
            and self.terminal_startup_context_text()
        )
        self._pty_initial_clear_pending = armed
        self._pty_startup_probe = ""
        self.output.setProperty("terminalInitialPtyClearRecoveryArmed", armed)
        self.output.setProperty("terminalInitialPtyClearNormalized", False)

    def disarm_initial_pty_clear_recovery(self) -> None:
        self._pty_initial_clear_pending = False
        self._pty_startup_probe = ""
        self.output.setProperty("terminalInitialPtyClearRecoveryArmed", False)

    def remember_remote_directory(self, uri: str) -> None:
        assert self.directory_report_host is not None
        path = terminal_directory_path(uri, self.directory_report_host)
        if path is not None:
            self.remote_directory = path

    @property
    def _rendered_terminal_text(self) -> str:
        # Saving a hidden transcript and showing its tab both need the full
        # text. Until then the emulator owns the only copy of new bulk rows.
        if self._terminal_snapshot is None:
            return self.terminal_emulator.text(cache_styles=False)
        return self._terminal_snapshot

    @_rendered_terminal_text.setter
    def _rendered_terminal_text(self, value: str) -> None:
        self._terminal_snapshot = value

    def append_process_text(self, text: str) -> None:
        """Render process output and normalize only ConPTY's first screen clear."""

        if not text:
            return
        last_row = None
        visible = self.isVisible()
        if (
            len(text) >= 4096 and not visible and self.parentWidget() is not None
            and self._terminal_follow_output and not self.output.textCursor().hasSelection()
            and not self._pty_initial_clear_pending and not self._pending_history_rows
            and not self.output.property("terminalTabPaintFrozen")
        ):
            last_row = self.terminal_emulator.append_complete_log(text)
        if last_row is not None:
            # Complete ASCII/SGR rows cannot change modes, request replies
            # or report directories. Blank and colon-terminated tails still
            # need the full startup and authentication checks below.
            tail = last_row.rstrip()
            if tail and not tail.endswith(":"):
                self._terminal_snapshot = None
                self._background_frame_pending = True
                self.refresh_terminal_input_security(last_row)
                return
            transcript = self.terminal_emulator.text(cache_styles=visible)
        elif self.directory_report_host is None:
            transcript = self.terminal_emulator.feed(text, cache_styles=visible)
        else:
            previous = self.remote_directory
            transcript = self.terminal_emulator.feed(
                text, directory_report=self.remember_remote_directory, cache_styles=visible,
            )
            if self.remote_directory != previous:
                self.remoteDirectoryChanged.emit()
        alternate_screen_active = self.terminal_emulator.alternate_screen_active
        if alternate_screen_active:
            # Keep the entire negotiated screen height in the document;
            # compacting blank rows makes Vim's status/cursor appear in
            # the middle of a giant empty pane and makes scroll state jump.
            transcript = self.terminal_emulator.screen_text()
        self.sync_terminal_emulator_mode_properties()
        self.forward_terminal_emulator_responses()
        if alternate_screen_active:
            # Only the initial ConPTY shell clear may be normalized. Once
            # Vim/ncurses owns the alternate screen, rewriting the
            # transcript would reset its cursor and make it appear stuck.
            self.disarm_initial_pty_clear_recovery()
        logical = transcript.replace(SOFT_LINE_BREAK, "")
        if self._pty_initial_clear_pending and not alternate_screen_active:
            self._pty_startup_probe = (self._pty_startup_probe + text)[-16_384:]
            if self.is_initial_conpty_screen_clear(self._pty_startup_probe):
                body = self.normalized_initial_pty_body(logical)
                self.disarm_initial_pty_clear_recovery()
                self.set_terminal_transcript(f"{self.terminal_startup_context_text()}{body}")
                self.output.setProperty(
                    "terminalInitialPtyClearNormalized",
                    True,
                )
                return
            startup_context = self.terminal_startup_context_text()
            visible_tail = (
                logical[len(startup_context) :]
                if logical.startswith(startup_context)
                else logical
            )
            if visible_tail.strip() or len(self._pty_startup_probe) >= 16_384:
                self.disarm_initial_pty_clear_recovery()
                normalized = self.normalized_initial_pty_transcript(logical)
                if normalized != logical:
                    self.set_terminal_transcript(normalized)
                    self.output.setProperty(
                        "terminalInitialPtyClearNormalized",
                        True,
                    )
                    return
        normalized = self.normalized_initial_prompt_transcript(logical)
        if normalized != logical:
            self.set_terminal_transcript(normalized)
            self.output.setProperty("terminalInitialPromptPaddingNormalized", True)
            return
        if len(text) >= 4096 and not self.isVisible() and self.parentWidget() is not None:
            self._background_frame_pending = True
        self.render_terminal_transcript(transcript)

    def sync_terminal_emulator_mode_properties(self) -> None:
        """Expose negotiated VT modes for diagnostics and interaction evidence."""

        self.output.setProperty(
            "terminalBracketedPasteActive",
            self.terminal_emulator.bracketed_paste_active,
        )
        self.output.setProperty(
            "terminalOriginModeActive",
            self.terminal_emulator.origin_mode_active,
        )
        self.output.setProperty(
            "terminalInsertModeActive",
            self.terminal_emulator.insert_mode_active,
        )
        self.output.setProperty(
            "terminalAutoWrapActive",
            self.terminal_emulator.auto_wrap_active,
        )
        mode = self.terminal_emulator.sgr_mouse_tracking_mode
        if mode != self._terminal_mouse_mode:
            self._terminal_mouse_mode = mode
            self._terminal_mouse_buttons.clear()
            self._terminal_mouse_cell = None
            self._terminal_mouse_wheel_remainder[:] = [0, 0]
            self.output_viewport.setMouseTracking(self._viewport_mouse_tracking_default or mode == 1003)
        self.output.setProperty("terminalSgrMouseTrackingMode", mode)

    def forward_terminal_emulator_responses(self) -> None:
        """Answer terminal capability/cursor queries without rendering them.

        Full-screen applications such as Vim issue DA/DSR requests during
        startup and redraw.  A transcript-only renderer must answer those
        requests through the same PTY, otherwise the child waits for a
        response and appears frozen or ignores the first keystrokes.
        """

        responses = self.terminal_emulator.take_pending_responses()
        if not responses:
            return
        payload = b"".join(responses)
        count = int(self.output.property("terminalEmulatorResponseCount") or 0)
        self.output.setProperty("terminalEmulatorResponseCount", count + len(responses))
        self.output.setProperty("terminalLastEmulatorResponse", payload)
        if not self.is_running():
            return
        accepted = self.process.write(payload)
        if accepted is None:
            accepted = len(payload)
        self.output.setProperty("terminalLastEmulatorResponseBytesAccepted", int(accepted))
        if int(accepted) < len(payload):
            self.set_status("input error", "error")

    def normalized_initial_pty_body(self, transcript: str) -> str:
        startup_context = self.terminal_startup_context_text()
        if transcript.startswith(startup_context):
            return transcript[len(startup_context) :].lstrip("\r\n")
        return transcript.lstrip("\r\n")

    def normalized_initial_pty_transcript(self, transcript: str) -> str:
        startup_context = self.terminal_startup_context_text()
        if transcript.startswith(startup_context):
            return f"{startup_context}{self.normalized_initial_pty_body(transcript)}"
        return transcript.lstrip("\r\n")

    def normalized_initial_prompt_transcript(self, transcript: str) -> str:
        """Remove pipe-backend screen padding immediately before auth prompts."""

        startup_context = self.terminal_startup_context_text()
        if not startup_context or not transcript.startswith(startup_context):
            return transcript
        body = transcript[len(startup_context) :]
        if not re.fullmatch(
            r"(?:[ \t]*\n)+[^\r\n]*(?:password|passphrase)[^:\r\n]*:\s*",
            body,
            flags=re.IGNORECASE,
        ):
            return transcript
        normalized_body = re.sub(
            r"\A(?:[ \t]*\n)+",
            "",
            body,
            count=1,
        )
        return f"{startup_context}{normalized_body}"

    def append_text(self, text: str) -> None:
        if not text:
            return
        transcript = self.terminal_emulator.feed(text)
        if self.terminal_emulator.alternate_screen_active:
            transcript = self.terminal_emulator.screen_text()
        self.sync_terminal_emulator_mode_properties()
        self.render_terminal_transcript(transcript)

    def append_terminal_notice(self, text: str) -> None:
        """Render app-owned text without trusting child ANSI parser state."""

        if not text:
            return
        transcript = self.terminal_emulator.feed_literal(text)
        if self.terminal_emulator.alternate_screen_active:
            transcript = self.terminal_emulator.screen_text()
        self.render_terminal_transcript(transcript)

    def set_terminal_transcript(self, text: str) -> None:
        """Seed a rendered transcript and keep ANSI stream state in sync."""

        self._terminal_follow_output = True
        self._terminal_force_follow_output = False
        self.output.setProperty("terminalFollowOutput", True)
        self.terminal_emulator.reset()
        self._clear_terminal_document()
        transcript = self.terminal_emulator.feed(text)
        if self.terminal_emulator.alternate_screen_active:
            transcript = self.terminal_emulator.screen_text()
        self.sync_terminal_emulator_mode_properties()
        self.render_terminal_transcript(transcript)

    def _clear_terminal_document(self) -> None:
        self._history_timer.stop()
        self._pending_history_rows = 0
        self._deferred_style_end = 0
        self.output.clear()
        self._follow_terminal_on_show = False
        self._rendered_terminal_text = ""
        self._document_text = ""
        self._background_frame_pending = False
        self._rendered_terminal_revision = -1
        self._rendered_terminal_start_row = None
        self._rendered_alternate_rows = None
        self._rendered_alternate_palette = None

    def _alternate_screen_changes(
        self, rows: tuple[TerminalScreenRow, ...] | None,
        palette: tuple[str, str] | None,
    ) -> list[tuple[int, TerminalScreenRow]] | None:
        previous = self._rendered_alternate_rows
        if (
            rows is None
            or previous is None
            or len(rows) != len(previous)
            or palette != self._rendered_alternate_palette
        ):
            return None
        document = _required_gui_value(self.output.document(), "terminal text document")
        if len(rows) != document.blockCount():
            return None
        return [
            (index, row)
            for index, (old_row, row) in enumerate(zip(previous, rows, strict=True))
            if old_row != row
        ]

    def _patch_alternate_screen(self, changes: list[tuple[int, TerminalScreenRow]]) -> None:
        document = _required_gui_value(self.output.document(), "terminal text document")
        edit = QTextCursor(document)
        edit.beginEditBlock()
        try:
            for index, (text, styles) in changes:
                cursor = QTextCursor(document.findBlockByNumber(index))
                cursor.movePosition(
                    QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor,
                )
                cursor.removeSelectedText()
                start = 0
                for style, run in groupby(styles):
                    end = start + sum(1 for _ in run)
                    cursor.insertText(text[start:end], self.terminal_text_format(style, ""))
                    start = end
        finally:
            edit.endEditBlock()

    def render_terminal_transcript(self, transcript: str, *, resume_history: bool = False) -> None:
        if bool(self.output.property("terminalTabPaintFrozen")):
            # A live SSH session may deliver a burst while Qt is settling
            # a tab close/switch. Keep emulator state current but avoid
            # rebuilding the QTextDocument on every chunk; the latest
            # transcript is rendered once the viewport is unfrozen.
            self._pending_terminal_transcript = transcript
            if self._background_frame_pending:
                self._rendered_terminal_text = transcript
                self.refresh_terminal_input_security(transcript)
            return
        # Keep decoding, VT replies and authentication live. Coalesce bulk
        # output and any following trailers until this tab is displayed.
        if (
            self._background_frame_pending and not self.isVisible()
            and self.parentWidget() is not None and self._terminal_follow_output
            and not self.output.textCursor().hasSelection()
        ):
            self._rendered_terminal_text = transcript
            self.refresh_terminal_input_security(transcript)
            return
        # Only an actual document edit needs the pending prefix. A frozen or
        # hidden viewport can leave that history buffered until it is shown.
        rebuild_pending_history = bool(
            resume_history and transcript != self._document_text and self.isVisible()
            and self._can_defer_history(transcript, self.terminal_emulator.alternate_screen_active)
        )
        if not rebuild_pending_history:
            self._restore_terminal_history()
        previous = self._document_text
        opening_background = self._background_frame_pending or rebuild_pending_history
        self._background_frame_pending = False
        self._rendered_terminal_text = transcript
        selected_cursor = self.output.textCursor()
        selection_anchor = selected_cursor.anchor()
        selection_position = selected_cursor.position()
        selection_start = selected_cursor.selectionStart()
        selection_end = selected_cursor.selectionEnd()
        selection_text_unchanged = bool(
            selected_cursor.hasSelection()
            and _same_qt_selection(previous, transcript, selection_start, selection_end)
        )
        if (
            selected_cursor.hasSelection()
            and previous != transcript
            and (SOFT_LINE_BREAK in previous or SOFT_LINE_BREAK in transcript)
        ):
            anchor = _logical_qt_position(previous, selection_anchor)
            position = _logical_qt_position(previous, selection_position)
            if _same_qt_selection(
                previous.replace(SOFT_LINE_BREAK, ""),
                transcript.replace(SOFT_LINE_BREAK, ""),
                min(anchor, position),
                max(anchor, position),
            ):
                selection_anchor = _display_qt_position(transcript, anchor)
                selection_position = _display_qt_position(transcript, position)
                selection_text_unchanged = True
        scroll_bar = _required_gui_value(
            self.output.verticalScrollBar(),
            "terminal vertical scroll bar",
        )
        scroll_value = scroll_bar.value()
        alternate_screen_active = self.terminal_emulator.alternate_screen_active
        full_redraw_hint = self.terminal_emulator.consume_full_redraw_hint()
        # An alternate-screen application owns a fixed terminal grid, not
        # the transcript's scrollback.  Keeping QPlainTextEdit's scrollbar
        # visible while replacing that grid lets Qt change the viewport
        # width and vertical offset between redraws, which produces the
        # one-frame gaps seen during tab switches and Vim repaints.
        alternate_scrollbars_hidden = bool(
            self.output.property("terminalAlternateScreenScrollbarsHidden")
        )
        if alternate_screen_active != alternate_scrollbars_hidden:
            scrollbar_policy = (
                Qt.ScrollBarPolicy.ScrollBarAlwaysOff
                if alternate_screen_active
                else Qt.ScrollBarPolicy.ScrollBarAsNeeded
            )
            self.output.setVerticalScrollBarPolicy(scrollbar_policy)
            self.output.setHorizontalScrollBarPolicy(scrollbar_policy)
            self.output.setProperty(
                "terminalAlternateScreenScrollbarsHidden",
                alternate_screen_active,
            )
        was_scrolled_to_end = (
            not alternate_screen_active and scroll_value >= scroll_bar.maximum()
        )
        follow_output = self._terminal_follow_output or was_scrolled_to_end
        self.output.setProperty(
            "terminalAlternateScreenActive",
            alternate_screen_active,
        )
        terminal_revision = int(getattr(self.terminal_emulator, "_render_revision", 0))
        alternate_rows = self.terminal_emulator.styled_alternate_rows() if alternate_screen_active else None
        alternate_palette = self._terminal_document_palette() if alternate_screen_active else None
        alternate_changes = self._alternate_screen_changes(alternate_rows, alternate_palette)
        start_row = self.terminal_emulator.transcript_start_row()
        if alternate_changes == [] or (
            not alternate_screen_active
            and transcript == previous
            and terminal_revision == self._rendered_terminal_revision
        ):
            # Cursor/selection state can change without changing a frame's
            # text. Avoid rebuilding the document in that case; this is a
            # common path for htop's cursor and status queries.
            self._rendered_terminal_revision = terminal_revision
            self.update_remote_cursor_overlay(transcript)
            self.refresh_terminal_input_security(transcript)
            return
        updates_were_enabled = self.output.updatesEnabled()
        # Editing the terminal document can trigger painting. A
        # single guard for every frame prevents blank intermediate pages,
        # including normal shell output arriving beside an alternate screen.
        self.output.setProperty("terminalAlternateScreenRedraw", True)
        self.output.setUpdatesEnabled(False)
        try:
            if alternate_changes is None:
                if rebuild_pending_history:
                    # Rebuild the visible tail from the new frame directly.
                    # Restoring the old prefix first would lay it out twice.
                    self._history_timer.stop()
                    self._pending_history_rows = 0
                    self._pending_history_end = 0
                self._replace_terminal_document(
                    transcript, previous, full_redraw_hint or rebuild_pending_history,
                    alternate_screen_active, start_row, opening_background,
                )
            else:
                self._patch_alternate_screen(alternate_changes)
        except Exception:
            self._rendered_terminal_text = ""
            self._history_timer.stop()
            self._pending_history_rows = 0
            self._deferred_style_end = 0
            self._document_text = ""
            self._rendered_terminal_revision = -1
            self._rendered_terminal_start_row = None
            self._rendered_alternate_rows = None
            self._rendered_alternate_palette = None
            self.output.setProperty("terminalAlternateScreenRedraw", False)
            self.output.setUpdatesEnabled(updates_were_enabled)
            raise
        self._rendered_alternate_rows = alternate_rows
        self._rendered_alternate_palette = alternate_palette
        self._rendered_terminal_text = transcript
        self._document_text = transcript
        self._rendered_terminal_revision = terminal_revision
        self._rendered_terminal_start_row = start_row
        self._follow_terminal_on_show = False
        if alternate_screen_active:
            # The retained screen is a viewport, not scrollback.  Always
            # anchor it at row zero even if the previous shell page had a
            # large scrollbar value.
            self._set_terminal_scroll_value(0)
            self._terminal_follow_output = False
            self.output.setProperty("terminalFollowOutput", False)
        elif self._terminal_force_follow_output:
            self._terminal_force_follow_output = False
            self.scroll_terminal_to_end()
        elif selection_text_unchanged:
            restored = QTextCursor(self.output.document())
            restored.setPosition(selection_anchor)
            restored.setPosition(
                selection_position,
                QTextCursor.MoveMode.KeepAnchor,
            )
            self.output.setTextCursor(restored)
            self._set_terminal_scroll_value(scroll_value)
            self._terminal_follow_output = follow_output
            self.output.setProperty("terminalFollowOutput", follow_output)
            self.output.setProperty("terminalSelectionPreservedOnOutput", True)
        elif (
            follow_output
            and self.parentWidget() is not None
            and (not self.isVisible() or (self.window() or self).isMinimized())
        ):
            # A minimized window can still report its children as visible.
            # Restore delivers showEvent, just like returning to a hidden tab.
            # Keep the hidden document, styles and prompt state current. Moving
            # the viewport would force layout of every newly appended block.
            self._terminal_follow_output = True
            self._follow_terminal_on_show = True
            # Debounce a minimized burst. If restored sooner, showEvent
            # consumes the same request before the first visible paint.
            if self.isVisible():
                self._idle_tail_timer.start(75)
            self.output.setProperty("terminalFollowOutput", True)
        elif follow_output:
            self.scroll_terminal_to_end()
        else:
            self._set_terminal_scroll_value(scroll_value)
            self._terminal_follow_output = False
            self.output.setProperty("terminalFollowOutput", False)
        if not alternate_screen_active:
            self.output.setProperty(
                "terminalAlternateScreenScrollbarsHidden",
                False,
            )
        self.output.setProperty("terminalAlternateScreenRedraw", False)
        self.output.setUpdatesEnabled(updates_were_enabled)
        self._style_visible_history()
        self.output_viewport.update()
        self.output.update()
        self.update_remote_cursor_overlay(transcript)
        self.refresh_terminal_input_security(transcript)

    def _can_defer_history(self, transcript: str, alternate_screen_active: bool) -> bool:
        return (
            not alternate_screen_active and not self.terminal_emulator.primary_reflow
            and self._terminal_follow_output and not self.output.textCursor().hasSelection()
            and transcript.isascii() and self.syntax_rules == default_terminal_syntax_rules()
        )

    def _replace_terminal_document(
        self,
        transcript: str,
        previous: str,
        full_redraw_hint: bool,
        alternate_screen_active: bool,
        start_row: int | None,
        opening_background: bool,
    ) -> None:
        retained = previous
        discarded_chars = 0
        previous_start_row = self._rendered_terminal_start_row
        if (
            start_row is not None and previous_start_row is not None and start_row > previous_start_row
            and not full_redraw_hint
        ):
            discarded_rows = start_row - previous_start_row
            rows = previous.split("\n", discarded_rows)
            retained = rows[-1] if len(rows) == discarded_rows + 1 else ""
            discarded_chars = len(previous) - len(retained)
        append_only = bool(
            retained
            and transcript.startswith(retained)
            and not full_redraw_hint
            and not alternate_screen_active
        )
        if not append_only:
            self._deferred_style_end = 0
            self.output.clear()
        # Publish eviction, the unstyled prefix and the formatted tail
        # together. Otherwise Qt lays out intermediate documents that the
        # user never sees, including an incomplete last viewport.
        cursor = self.output.textCursor()
        cursor.beginEditBlock()
        try:
            replace_from = 0
            if append_only:
                replace_from = retained.rfind("\n") + 1
                if discarded_chars:
                    self._deferred_style_end = max(0, self._deferred_style_end - discarded_chars)
                    cursor.setPosition(0)
                    cursor.setPosition(_qt_text_units(previous[:discarded_chars]), QTextCursor.MoveMode.KeepAnchor)
                    cursor.removeSelectedText()
                cursor.movePosition(QTextCursor.MoveOperation.End)
                if replace_from < len(retained):
                    # Only the live line needs restyling. Measure its UTF-16
                    # length from the end without encoding the entire history.
                    tail_units = _qt_text_units(retained[replace_from:])
                    cursor.setPosition(cursor.position() - tail_units, QTextCursor.MoveMode.KeepAnchor)
                    cursor.removeSelectedText()
            fragment_source = transcript[replace_from:]
            # Build the live viewport first. A large replacement can defer its
            # prefix until the next event turn. Append diffs need it in place.
            # Large live appends also skip formatting rows above the viewport.
            # Always insert their text now so selection and search stay complete.
            # ASCII, unwrapped rows have identical Python and Qt offsets and the
            # built-in syntax rules never cross a hard line break.
            if (
                (opening_background or (append_only and len(fragment_source) >= 4096))
                and self._can_defer_history(transcript, alternate_screen_active)
            ):
                # Live appends already have a laid-out viewport. A tab being
                # opened may still resize, so keep its larger initial margin.
                minimum_rows = 96 if opening_background else 48
                tail_rows = max(minimum_rows, self.output_viewport.height() // self.terminal_cell_size()[1] + 8)
                prefix = _history_prefix_length(fragment_source, tail_rows)
                if prefix:
                    if not append_only and (row_count := fragment_source.count("\n", 0, prefix)) > self.HISTORY_BATCH_ROWS:
                        self._pending_history_rows = row_count
                        self._pending_history_end = prefix
                    else:
                        cursor.insertText(fragment_source[:prefix], QTextCharFormat())
                    replace_from += prefix
                    self._deferred_style_end = replace_from
                    fragment_source = transcript[replace_from:]
            self._write_terminal_spans(cursor, fragment_source, replace_from, alternate_screen_active)
        finally:
            cursor.endEditBlock()

    def _restore_history_batch(self) -> None:
        # A hide or transition can occur after the first paint scheduled
        # this batch. The next visible paint will schedule it again.
        if self.isVisible() and self.output.updatesEnabled():
            self._restore_terminal_history(batch=True)

    def _restore_terminal_history(self, *, batch: bool = False) -> None:
        """Prepend the unwrapped prefix without disturbing the live viewport."""
        rows = self._pending_history_rows
        if not rows:
            return
        self._history_timer.stop()
        end = self._pending_history_end
        start = 0
        # During idle turns keep each edit bounded. Search, selection and
        # incoming data need the complete document before proceeding.
        if batch and rows > self.HISTORY_BATCH_ROWS:
            rows = self.HISTORY_BATCH_ROWS
            # This prefix already ends at a newline. Skip that separator
            # before counting the rows that will be prepended this turn.
            start = _history_prefix_length(self._document_text, rows + 1, end=end)
            self._history_timer.start(0)
        self._pending_history_end = start
        self._pending_history_rows -= rows
        bar = _required_gui_value(self.output.verticalScrollBar(), "terminal vertical scroll bar")
        position = bar.value()
        document = _required_gui_value(self.output.document(), "terminal text document")
        self._terminal_scroll_programmatic += 1
        try:
            QTextCursor(document).insertText(self._document_text[start:end], QTextCharFormat())
            bar.setValue(bar.maximum() if self._terminal_follow_output else position + rows)
        finally:
            self._terminal_scroll_programmatic -= 1
        self.update_remote_cursor_overlay(self._document_text)

    def _style_visible_history(self) -> None:
        """Apply ANSI and links in place, leaving selection and scroll position intact."""
        if (
            not self._deferred_style_end or self._formatting_history or self._background_frame_pending
            or self._pending_history_rows
        ):
            return
        bar = _required_gui_value(self.output.verticalScrollBar(), "terminal vertical scroll bar")
        document = _required_gui_value(self.output.document(), "terminal text document")
        first = bar.value()  # NoWrap uses one scroll unit per document block.
        start = document.findBlockByNumber(first).position()
        if start >= self._deferred_style_end:
            return
        rows = self.output_viewport.height() // self.terminal_cell_size()[1] + 8
        last = min(document.blockCount() - 1, first + rows)
        end = min(self._deferred_style_end, document.findBlockByNumber(last).position())
        self._formatting_history = True
        try:
            self._write_terminal_spans(
                QTextCursor(document), self._document_text[start:end], start, False, restyle=True
            )
        finally:
            self._formatting_history = False

    def _write_terminal_spans(
        self, cursor: QTextCursor, fragment_source: str, source_offset: int,
        alternate_screen_active: bool, *, restyle: bool = False,
    ) -> None:
        ansi_fragments = self.terminal_emulator.styled_fragments(
            start=source_offset, end=source_offset + len(fragment_source),
            screen=alternate_screen_active,
        )
        syntax_spans: tuple[TerminalHighlightSpan, ...] = ()
        if not alternate_screen_active:
            logical = fragment_source.replace(SOFT_LINE_BREAK, "")
            syntax_spans = highlight_terminal_text(logical, self.syntax_rules)
            if logical != fragment_source:
                breaks = []
                position = 0
                for line in fragment_source.split(SOFT_LINE_BREAK)[:-1]:
                    position += len(line)
                    breaks.append(position)
                syntax_spans = tuple(
                    replace(span,
                            start=span.start + bisect_right(breaks, span.start),
                            end=span.end + bisect_left(breaks, span.end))
                    for span in syntax_spans
                )
        boundaries = {0, len(fragment_source)}
        ansi_ranges = []
        for fragment in ansi_fragments:
            start = fragment.start - source_offset
            end = fragment.end - source_offset
            if end <= 0 or start >= len(fragment_source):
                continue
            start = max(0, start)
            end = min(len(fragment_source), end)
            ansi_ranges.append((start, end, fragment.style))
            boundaries.update({start, end})
        for span in syntax_spans:
            boundaries.update({span.start, span.end})
        ordered_boundaries = sorted(boundaries)
        ansi_index = 0
        syntax_index = 0
        formats: dict[tuple[AnsiTextStyle, str, str, str], QTextCharFormat] = {}
        cursor.beginEditBlock()
        try:
            for start, end in zip(ordered_boundaries, ordered_boundaries[1:], strict=False):
                while ansi_index < len(ansi_ranges) and ansi_ranges[ansi_index][1] <= start:
                    ansi_index += 1
                while syntax_index < len(syntax_spans) and syntax_spans[syntax_index].end <= start:
                    syntax_index += 1
                ansi_style = (
                    ansi_ranges[ansi_index][2]
                    if ansi_index < len(ansi_ranges)
                    and ansi_ranges[ansi_index][0] <= start < ansi_ranges[ansi_index][1]
                    else AnsiTextStyle()
                )
                syntax_span = (
                    syntax_spans[syntax_index]
                    if syntax_index < len(syntax_spans)
                    and syntax_spans[syntax_index].start <= start < syntax_spans[syntax_index].end
                    else None
                )
                color = syntax_span.color if syntax_span else ""
                rule = syntax_span.rule_key if syntax_span else ""
                target = syntax_span.text if syntax_span and rule == "url" else ""
                key = (ansi_style, color, rule, target)
                char_format = formats.get(key)
                if char_format is None:
                    char_format = self.terminal_text_format(ansi_style, color, syntax_rule_key=rule, link_target=target)
                    formats[key] = char_format
                if restyle:
                    cursor.setPosition(source_offset + start)
                    cursor.setPosition(source_offset + end, QTextCursor.MoveMode.KeepAnchor)
                    cursor.setCharFormat(char_format)
                else:
                    cursor.insertText(fragment_source[start:end], char_format)
        finally:
            cursor.endEditBlock()

    def update_remote_cursor_overlay(self, transcript: str) -> None:
        """Place the painted cursor at the emulator's active grid cell."""

        grid_row, grid_column = self.terminal_emulator.cursor_display_position()
        column = max(0, grid_column)
        offset, trailing_cells = self.terminal_emulator.cursor_text_column()
        if SOFT_LINE_BREAK in transcript or "\u2029" in transcript:
            lines = transcript.replace(SOFT_LINE_BREAK, "\n").split("\n")
            row = max(0, min(len(lines) - 1, grid_row))
            document_position = sum(_qt_text_units(value) + 1 for value in lines[:row])
            document_position += _qt_text_units(lines[row][:offset])
        else:
            # Qt already indexes normal rows in UTF-16 units. A soft wrap
            # splits one block across grid rows and needs the path above.
            document = _required_gui_value(self.output.document(), "terminal text document")
            row = max(0, min(document.blockCount() - 1, grid_row - self._pending_history_rows))
            block = document.findBlockByNumber(row)
            document_position = block.position() + _qt_text_units(block.text()[:offset])
        self.output.setProperty("terminalRemoteCursorRow", row)
        self.output.setProperty("terminalRemoteCursorColumn", column)
        self.output.setProperty(
            "terminalApplicationCursorKeysActive",
            self.terminal_emulator.application_cursor_keys_active,
        )
        self.output.set_remote_cursor_state(
            document_position,
            trailing_cells=trailing_cells,
            visible=self.terminal_emulator.cursor_visible and self.is_running(),
            style=self.terminal_emulator.cursor_style,
        )

    def scroll_terminal_to_end(self) -> None:
        """Keep live output at the true document end after layout updates."""

        if self._terminal_scroll_closed:
            return
        if self.terminal_emulator.alternate_screen_active:
            # Alternate-screen applications own the viewport. Moving the
            # QPlainTextEdit cursor to document end fights Vim's cursor
            # addressing and produces a visible flash on every redraw.
            self._terminal_scroll_generation += 1
            self._set_terminal_scroll_value(0)
            self._terminal_follow_output = False
            self.output.setProperty("terminalFollowOutput", False)
            return

        self._terminal_scroll_generation += 1
        generation = self._terminal_scroll_generation
        scroll_bar = _required_gui_value(
            self.output.verticalScrollBar(),
            "terminal vertical scroll bar",
        )
        self.output.moveCursor(QTextCursor.MoveOperation.End)
        self.output.ensureCursorVisible()
        self._set_terminal_scroll_value(scroll_bar.maximum())
        self._terminal_follow_output = True
        self.output.setProperty("terminalFollowOutput", True)

        self._terminal_scroll_settle_generation = generation
        self._terminal_scroll_timer.start(0)

    def settle_terminal_scroll(self) -> None:
        """Settle live output only while this pane owns the scheduled timer."""

        if self._terminal_scroll_closed:
            return
        if self._terminal_scroll_settle_generation != self._terminal_scroll_generation:
            return
        if self.terminal_emulator.alternate_screen_active:
            return
        if not self._terminal_follow_output:
            return
        bar = _required_gui_value(
            self.output.verticalScrollBar(),
            "terminal vertical scroll bar",
        )
        self._set_terminal_scroll_value(bar.maximum())
        self._terminal_scroll_programmatic += 1
        try:
            self.output.ensureCursorVisible()
        finally:
            self._terminal_scroll_programmatic = max(
                0,
                self._terminal_scroll_programmatic - 1,
            )
        self._set_terminal_scroll_value(bar.maximum())

    def terminal_text_format(
        self,
        ansi_style: AnsiTextStyle,
        syntax_color: str = "",
        *,
        syntax_rule_key: str = "",
        link_target: str = "",
    ) -> QTextCharFormat:
        """Translate retained SGR state into a Qt document character format."""

        text_format = QTextCharFormat()
        foreground, background = ansi_style.resolved_colors(*self._terminal_document_palette())
        if foreground:
            text_format.setForeground(QColor(foreground))
        elif syntax_color:
            text_format.setForeground(QColor(syntax_color))
        if background:
            text_format.setBackground(QColor(background))
        if ansi_style.bold:
            text_format.setFontWeight(int(QFont.Weight.Bold))
        if ansi_style.underline:
            text_format.setFontUnderline(True)
        if (
            syntax_rule_key == "url"
            and link_target
            and self.validated_terminal_link(link_target) is not None
        ):
            text_format.setAnchor(True)
            text_format.setAnchorHref(link_target)
            text_format.setFontUnderline(True)
        return text_format

    def _terminal_document_palette(self) -> tuple[str, str]:
        palette = self.output.palette()
        return palette.color(QPalette.ColorRole.Text).name(), palette.color(QPalette.ColorRole.Base).name()

    @staticmethod
    def terminal_secret_prompt_visible(transcript: str) -> bool:
        tail = transcript[-512:]
        return bool(
            re.search(
                r"(?i)(?:(?:password|passphrase)[^:\r\n]{0,240}|\benter pin for [^\r\n]{1,240}):\s*$",
                tail,
            )
        )

    def refresh_terminal_input_security(self, transcript: str) -> None:
        transcript = transcript.replace(SOFT_LINE_BREAK, "")
        active = self.terminal_secret_prompt_visible(transcript)
        if active == self._secret_prompt_active:
            return
        self._secret_prompt_active = active
        self.output.setInputMethodHints(
            Qt.InputMethodHint.ImhHiddenText
            | Qt.InputMethodHint.ImhSensitiveData
            | Qt.InputMethodHint.ImhNoPredictiveText
            if active
            else Qt.InputMethodHint.ImhNone
        )
        if active:
            self.output.clear_input_composition()
            self.input.clear()
            if self.macro_replay_active:
                self.cancel_macro_capture(announce=False)
            else:
                self.macro_replay_sequence += 1
        echo_mode = QLineEdit.EchoMode.Password if active else QLineEdit.EchoMode.Normal
        self.input.setEchoMode(echo_mode)
        self.input.setPlaceholderText(
            "Secret input (masked, not recorded); press Enter"
            if active
            else "stdin, shell command or interactive input"
        )
        self.input.setProperty("terminalSecretInputActive", active)
        self.output.setProperty("terminalSecretInputActive", active)
        self.update_process_actions()
        handler = self._authentication_change_handler
        if callable(handler):
            try:
                handler(self, active)
            except RuntimeError:
                # A tab can be replaced while a deferred output frame is
                # notifying the owning window about authentication.
                pass
        if active:
            # SSH can emit its password prompt after another control has
            # taken focus. Native PTY input is delivered through the
            # transcript widget, so restore focus before the user types.
            QTimer.singleShot(0, self.focus_terminal_input)

    def publish_ssh_connection(self, state: SharedSshConnectionState) -> None:
        properties = state.properties()
        for widget in (self, self.output, self.status):
            widget.setProperty("sshConnectionState", properties)
        self.status.setToolTip(_safe_tooltip_html(state.description()))
        self.status.setAccessibleDescription(state.description())

    def on_started(self) -> None:
        if self.ssh_connection is not None:
            self.ssh_connection.process_started()
        self.set_status("running", "running")
        self.update_process_actions()
        QTimer.singleShot(0, self.resize_terminal_backend)
        QTimer.singleShot(0, self.focus_terminal_input)

    def focus_terminal_input(self) -> None:
        """Focus the live terminal after its containing tab becomes visible."""

        if not self.isVisible() or not self.isEnabled() or not self.is_running():
            return
        self.output.setProperty("mobaTerminalFocusRequested", True)
        self.output.setFocus(Qt.FocusReason.OtherFocusReason)

    def on_error(self, error) -> None:
        if self.process.state() == QProcess.ProcessState.NotRunning:
            self.mark_process_output_end()
            if self.ssh_connection is not None and error == QProcess.ProcessError.FailedToStart:
                self.ssh_connection.finish(None, error.name)
        self.set_status("error", "error")
        detail = str(self.process.errorString()).strip()
        suffix = f": {detail}" if detail and detail != error.name else ""
        self.queue_process_output_trailer(f"\n[error] {error.name}{suffix}\n")
        self.flush_process_output_now()
        self.update_process_actions()

    def on_finished(self, exit_code: int, exit_status: QProcess.ExitStatus) -> None:
        self._stop_timer.stop()
        if self.ssh_connection is not None:
            self.ssh_connection.finish(exit_code, exit_status.name)
        self.invalidate_macro_session()
        self.mark_process_output_end()
        self.refresh_terminal_input_security("")
        state = "ready" if exit_code == 0 else "error"
        self.set_status(f"exited {exit_code}", state)
        self.queue_process_output_trailer(f"\n[process exited: {exit_code}, {exit_status.name}]\n")
        self.flush_process_output_now()
        self.update_process_actions()
        if self._restart_after_stop and not bool(self.property("terminalClosing")):
            self._restart_after_stop = False
            if self._process_output_buffer or self._process_output_flush_scheduled:
                self._restart_when_output_drained = True
            else:
                QTimer.singleShot(0, self.start)

    def set_status(self, text: str, state: str) -> None:
        self.status.setText(text)
        self.status.setProperty("state", state)
        status_style = _widget_style(self.status)
        status_style.unpolish(self.status)
        status_style.polish(self.status)
        self.status.update()

    def update_process_actions(self) -> None:
        running = self.is_running()
        output_pending = self.process_output_pending()
        capture_active = bool(
            self.macro_capture_state is not None and self.macro_capture_state.active
        )
        self.start_button.setEnabled(not running and not output_pending)
        self.restart_button.setEnabled(bool(self.plan.command) and (running or not output_pending))
        self.stop_button.setEnabled(running)
        self.input.setEnabled(running)
        self.macro_record_button.setEnabled(
            running
            and not capture_active
            and not self.macro_replay_active
            and not self._secret_prompt_active
        )
        self.macro_stop_button.setEnabled(capture_active)
        self.macro_cancel_button.setEnabled(capture_active or self.macro_replay_active)
        self.macro_replay_button.setEnabled(
            running
            and self.macro_last_recording is not None
            and not capture_active
            and not self.macro_replay_active
            and not self._secret_prompt_active
        )
        self.apply_moba_macro_runtime_properties()
