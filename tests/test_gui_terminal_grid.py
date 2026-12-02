from __future__ import annotations

import pytest


def test_terminal_grid_splits_the_focused_pane_and_preserves_other_panes(monkeypatch, tmp_path):
    pytest.importorskip("PyQt6")
    from PyQt6.QtCore import QEvent, Qt
    from PyQt6.QtGui import QFocusEvent
    from PyQt6.QtWidgets import QSplitter, QToolButton

    from remote_ops_workspace.gui import create_main_window
    from remote_ops_workspace.gui_terminal_grid import TerminalGrid, TerminalGridHeader

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("ROW_HOME", str(tmp_path))
    app, window = create_main_window([], show=False)
    starts = []
    monkeypatch.setattr(window, "start_terminal_pane_when_active", lambda pane, index: starts.append((pane, index)))
    window.show()

    try:
        menu = window.build_tab_context_menu(window.tabs.currentIndex())
        next(action for action in menu.actions() if action.text() == "New terminal grid").trigger()
        menu.deleteLater()
        grid = window.tabs.currentWidget()
        assert isinstance(grid, TerminalGrid)
        first = grid.widget(0)
        first_header = first.findChild(TerminalGridHeader, "terminalGridHeader")
        assert first_header.property("terminalGridActive") is True
        assert first.header.isHidden()

        first._pending_terminal_size = (91, 26)
        first.flush_terminal_resize()
        assert first_header.dimensions.text() == "91 × 26"

        actions = first_header.findChild(QToolButton, "terminalGridPaneActions").menu().actions()
        next(action for action in actions if action.text() == "Split right").trigger()
        second = grid.widget(1)
        second_header = second.findChild(TerminalGridHeader, "terminalGridHeader")
        app.sendEvent(second.output, QFocusEvent(QEvent.Type.FocusIn))
        assert first_header.property("terminalGridActive") is False
        assert second_header.property("terminalGridActive") is True

        first.input.setEnabled(True)
        first.input.setFocus()
        app.processEvents()
        assert window.active_terminal_pane() is first
        assert first_header.property("terminalGridActive") is True
        assert second_header.property("terminalGridActive") is False
        second.output.setFocus()
        app.processEvents()
        assert window.active_terminal_pane() is second

        window.add_split("vertical")
        nested = grid.widget(1)
        assert grid.orientation() == Qt.Orientation.Horizontal
        assert grid.widget(0) is first
        assert isinstance(nested, QSplitter)
        assert nested.orientation() == Qt.Orientation.Vertical
        assert nested.widget(0) is second
        third = nested.widget(1)
        assert {pane for pane, _index in starts} == {first, second, third}

        second_actions = second_header.findChild(QToolButton, "terminalGridPaneActions").menu().actions()
        next(action for action in second_actions if action.text() == "Split below").trigger()
        assert nested.widget(0) is second
        assert nested.widget(2) is third
        assert len({pane.plan.title for pane, _index in starts}) == 4

        window.duplicate_current_tab()
        duplicate = window.tabs.currentWidget()
        assert isinstance(duplicate, TerminalGrid)
        assert duplicate.widget(1).count() == 3
        assert len(duplicate.findChildren(TerminalGridHeader)) == 4
        window.split_terminal_grid_pane(first, Qt.Orientation.Vertical)
        assert duplicate.count() == 2

        window.open_terminal_grid(quad=True)
        four_up = window.tabs.currentWidget()
        assert isinstance(four_up, TerminalGrid)
        assert four_up.orientation() == Qt.Orientation.Vertical
        for row_index in range(2):
            row = four_up.widget(row_index)
            assert row.orientation() == Qt.Orientation.Horizontal
            assert row.count() == 2
        assert len(four_up.findChildren(TerminalGridHeader)) == 4
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()
