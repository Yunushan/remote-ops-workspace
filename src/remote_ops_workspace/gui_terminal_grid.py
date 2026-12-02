from __future__ import annotations

from collections.abc import Callable
from typing import cast

from PyQt6.QtCore import QEvent, QObject, Qt
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QSizePolicy,
    QSplitter,
    QToolButton,
    QVBoxLayout,
)

from .gui_terminal import TerminalPane
from .gui_values import _required_gui_value, _safe_tooltip_html


class TerminalGridHeader(QFrame):
    """Keep pane identity, terminal dimensions, and actions visible in a grid."""

    def __init__(
        self,
        pane: TerminalPane,
        activate: Callable[[TerminalGridHeader], None],
        split: Callable[[TerminalPane, Qt.Orientation], None],
    ) -> None:
        super().__init__(pane)
        self.activate = activate
        self.setObjectName("terminalGridHeader")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 1, 3, 1)
        layout.setSpacing(8)

        title = QLabel(pane.plan.title)
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setToolTip(_safe_tooltip_html(pane.plan.title))
        title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(title, 1)
        self.dimensions = QLabel()
        self.dimensions.setObjectName("terminalGridDimensions")
        self.dimensions.setToolTip("Terminal columns × rows")
        layout.addWidget(self.dimensions)
        self.set_terminal_dimensions(80, 24)
        pane.terminalGridResized.connect(self.set_terminal_dimensions)

        actions = QToolButton()
        actions.setObjectName("terminalGridPaneActions")
        actions.setText("⋯")
        actions.setAccessibleName("Terminal pane actions")
        actions.setToolTip("Split, restart, or stop this pane")
        actions.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(actions)
        menu.addAction("Split right", lambda: split(pane, Qt.Orientation.Horizontal))
        menu.addAction("Split below", lambda: split(pane, Qt.Orientation.Vertical))
        menu.addSeparator()
        menu.addAction("Restart terminal", pane.restart)
        menu.addAction("Stop terminal", pane.request_stop)
        actions.setMenu(menu)
        layout.addWidget(actions)
        self.set_active(False)
        pane.output.installEventFilter(self)
        pane.input.installEventFilter(self)

    def set_terminal_dimensions(self, columns: int, rows: int) -> None:
        self.dimensions.setText(f"{columns} × {rows}")

    def set_active(self, active: bool) -> None:
        self.setProperty("terminalGridActive", active)
        background, border = ("#1e3940", "#53c4b6") if active else ("#242a30", "#414a52")
        self.setStyleSheet(
            f"QFrame#terminalGridHeader {{ background: {background}; border-left: 3px solid {border}; }}"
            "QFrame#terminalGridHeader QLabel { color: #e3eaed; background: transparent; }"
            "QToolButton#terminalGridPaneActions { color: #e3eaed; background: transparent; padding: 1px 5px; }"
            "QToolButton#terminalGridPaneActions:hover { background: #415663; }"
            "QToolButton#terminalGridPaneActions::menu-indicator { image: none; }"
        )

    def eventFilter(self, watched: QObject | None, event: QEvent | None) -> bool:  # noqa: N802
        if event is not None and event.type() == QEvent.Type.FocusIn:
            self.activate(self)
        return super().eventFilter(watched, event)


class TerminalGrid(QSplitter):
    """Split a selected terminal without rearranging unrelated panes."""

    def __init__(
        self,
        orientation: Qt.Orientation,
        split_requested: Callable[[TerminalPane, Qt.Orientation], None],
    ) -> None:
        super().__init__(orientation)
        self.setObjectName("terminalGrid")
        self.setChildrenCollapsible(False)
        self.split_requested = split_requested
        self._active_header: TerminalGridHeader | None = None

    def decorate_pane(self, pane: TerminalPane) -> None:
        header = TerminalGridHeader(pane, self.activate_header, self.split_requested)
        layout = cast(QVBoxLayout, pane.layout())
        layout.insertWidget(0, header)
        pane.header.hide()
        pane.command_row.hide()
        if self._active_header is None:
            self.activate_header(header)

    def activate_header(self, header: TerminalGridHeader) -> None:
        if self._active_header is header:
            return
        if self._active_header is not None:
            self._active_header.set_active(False)
        self._active_header = header
        header.set_active(True)

    def split_pane(
        self, source: TerminalPane, new_pane: TerminalPane, orientation: Qt.Orientation,
    ) -> None:
        parent = _required_gui_value(cast(QSplitter | None, source.parentWidget()), "grid pane parent")
        index = parent.indexOf(source)
        previous_sizes = parent.sizes()
        if parent.count() == 1 or parent.orientation() == orientation:
            parent.setOrientation(orientation)
            parent.insertWidget(index + 1, new_pane)
            half = max(1, previous_sizes[index] // 2)
            previous_sizes[index:index + 1] = [half, half]
            parent.setCollapsible(index + 1, False)
            parent.setStretchFactor(index + 1, 1)
            parent.setSizes(previous_sizes)
            return

        nested = QSplitter(orientation)
        nested.setChildrenCollapsible(False)
        parent.replaceWidget(index, nested)
        nested.addWidget(source)
        nested.addWidget(new_pane)
        nested.setStretchFactor(0, 1)
        nested.setStretchFactor(1, 1)
        nested.setSizes([1000, 1000])
        parent.setCollapsible(index, False)
        parent.setStretchFactor(index, 1)
        parent.setSizes(previous_sizes)
