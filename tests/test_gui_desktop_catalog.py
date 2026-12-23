"""Exercise the normal saved-profile desktop, separately from the sample render fixtures."""

from __future__ import annotations

import os

import pytest


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    if "QT_QPA_PLATFORM" not in os.environ:
        monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("ROW_HOME", str(tmp_path / "profiles"))
    pytest.importorskip("PyQt6")
    from PyQt6.QtCore import QCoreApplication, QEvent

    from remote_ops_workspace.gui import create_main_window

    app, window = create_main_window(["test-desktop"], show=False)
    window.resize(1220, 760)
    window.show()
    window.activateWindow()
    app.processEvents()
    yield app, window
    window.close()
    app.processEvents()
    # Dispose the window and its item delegates while the native Qt event
    # dispatcher is still running, including when another test reuses the app.
    window.deleteLater()
    QCoreApplication.sendPostedEvents(window, QEvent.Type.DeferredDelete)


def save_connections(window):
    from remote_ops_workspace.models import Profile

    window.store.save([
        Profile(name="Shell & tools", protocol="ssh", host="shell.test", group="Linux"),
        Profile(name="Transfer", protocol="sftp", host="files.test", group="Linux"),
        Profile(name="Windows", protocol="rdp", host="rdp.test", port=3391, group="Office"),
    ])
    window.refresh_profiles()


@pytest.mark.parametrize("downscaled", [False, True])
def test_desktop_startup_fits_the_work_area_on_a_scaled_display(tmp_path, monkeypatch, downscaled):
    pytest.importorskip("PyQt6")
    from PyQt6.QtCore import QCoreApplication, QEvent, QRect
    from PyQt6.QtGui import QScreen

    from remote_ops_workspace.gui import create_main_window

    monkeypatch.setenv("QT_QPA_PLATFORM", os.getenv("QT_QPA_PLATFORM", "offscreen"))
    monkeypatch.setenv("ROW_HOME", str(tmp_path / "scaled-desktop"))
    # A short work area with a taskbar on the side and reserved space above.
    work_area = QRect(7, 9, 744, 460)
    monkeypatch.setattr(QScreen, "availableGeometry", lambda _screen: QRect(work_area))
    if downscaled:
        monkeypatch.setattr(QScreen, "devicePixelRatio", lambda _screen: 0.8)
    app, window = create_main_window(["scaled-desktop"], show=True)
    try:
        app.processEvents()
        assert work_area.contains(window.frameGeometry())
        if downscaled:
            assert work_area.adjusted(1, 1, -1, -1).contains(window.frameGeometry())
        for preset in ("mobaxterm", "mremoteng", "mobaxterm", "securecrt", "remmina", "termius", "native"):
            window.set_design_preset(preset)
            app.processEvents()
            assert work_area.contains(window.frameGeometry()), preset
            assert window.design_select.isVisible()
            assert window.layout_toolbar.rect().contains(window.design_select.geometry()), preset
            assert window.statusBar().isVisible()
            assert window.rect().contains(window.statusBar().geometry())
    finally:
        window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(window, QEvent.Type.DeferredDelete)


def test_compact_desktop_toolbar_and_return_to_native(desktop, monkeypatch):
    from PyQt6.QtWidgets import QWidget

    app, window = desktop
    calls = []
    monkeypatch.setitem(window.product_toolbar_callbacks, "refresh", lambda: calls.append("refresh"))
    for design in ("remmina", "termius", "securecrt", "mremoteng", "mobaxterm"):
        window.set_design_preset(design)
        window.resize(1024, 720)
        app.processEvents()
        assert window.main_toolbar.y() == window.layout_toolbar.y()
        assert window.main_toolbar.height() == window.layout_toolbar.height()
        assert window.design_select.isVisible()
        assert window.layout_toolbar.rect().contains(window.design_select.geometry())
        assert not window.layout_toolbar_buttons[0].isVisible()
        if design != "mobaxterm":
            window.populate_workspace_menu()
            actions = window.workspace_menu_button.menu().actions()
            assert len(actions) == len(window.main_toolbar_buttons) + 2
            assert actions[-2].isSeparator() and actions[-1] is window.check_updates_action
            refresh = actions[window.main_toolbar_buttons.index(window.refresh_button)]
            refresh.trigger()
        assert not window.log.isVisible() or design == "mremoteng"
        assert window.findChild(QWidget, "productWorkspaceSurface") is None
    assert calls == ["refresh"] * 4
    window.set_design_preset("native")
    app.processEvents()
    assert window.toolBarBreak(window.layout_toolbar)
    assert window.left_panel.isVisible() and window.log.isVisible()
    assert window.root_splitter.handleWidth() == 9
    assert not window.workspace_menu_button.isVisible()


def test_preset_icons_restore_after_custom_artwork_and_respect_display_context(desktop, monkeypatch):
    from PyQt6.QtGui import QIcon
    from PyQt6.QtWidgets import QStyle

    from remote_ops_workspace.gui_desktop_icons import standard_style_icon

    app, window = desktop
    window.set_design_preset("securecrt")
    app.processEvents()
    window.set_design_preset("native")
    app.processEvents()
    controls = [
        (button, window.standard_icon(button.property("standardIconName")))
        for button in window.product_toolbar_buttons
    ]
    controls.extend([
        (window.home_primary_action, QStyle.StandardPixmap.SP_DialogApplyButton),
        (window.home_secondary_action, QStyle.StandardPixmap.SP_BrowserReload),
    ])
    for control, symbol in controls:
        actual = control.icon()
        expected = window.style().standardIcon(symbol)
        assert actual.cacheKey() == standard_style_icon(window, symbol).cacheKey()
        for mode in (QIcon.Mode.Normal, QIcon.Mode.Disabled, QIcon.Mode.Active):
            assert actual.pixmap(24, mode).toImage() == expected.pixmap(24, mode).toImage()

    style = window.style()
    factory = style.standardIcon
    calls = []

    def record_request(symbol, *args):
        calls.append(symbol)
        return factory(symbol, *args)

    monkeypatch.setattr(style, "standardIcon", record_request)
    scale = window.devicePixelRatioF()
    symbol = QStyle.StandardPixmap.SP_BrowserReload
    for ratio in (scale, scale * 2, scale * 2, scale):
        monkeypatch.setattr(window, "devicePixelRatioF", lambda ratio=ratio: ratio)
        standard_style_icon(window, symbol)
    assert calls == [symbol, symbol]


def test_preset_focus_lookup_follows_live_and_replaced_controls(desktop):
    from PyQt6.QtWidgets import QLineEdit

    _app, window = desktop
    name = "secureCrtSessionFilter"
    existing = window.findChild(QLineEdit, name)
    assert window.focus_interaction_widgets()["session-filter"] is existing
    existing.setObjectName("outgoingFilter")
    assert window.focus_interaction_widgets()["session-filter"] is window.search_input
    replacement = QLineEdit(window)
    replacement.setObjectName(name)
    assert window.focus_interaction_widgets()["session-filter"] is replacement
    existing.setObjectName(name)
    assert window.focus_interaction_widgets()["session-filter"] is window.findChild(QLineEdit, name)


def test_terminal_toolbar_icons_share_engines_without_sharing_mutations(desktop, monkeypatch):
    from PyQt6.QtGui import QColor, QIcon, QPalette, QPixmap
    from PyQt6.QtWidgets import QStyle

    from remote_ops_workspace.gui_desktop_icons import standard_style_icon
    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = desktop
    plan = TerminalPanePlan(title="Icons", command=[], source="test")
    first, second = [window.new_terminal_pane(plan, autostart=False) for _ in range(2)]
    try:
        for name in ("native_action_icons", "inline_action_icons"):
            left, right = getattr(first, name), getattr(second, name)
            assert len(left) == len(right) == 9
            for a, b in zip(left, right, strict=True):
                assert a is not b and not a.isNull() and a.cacheKey() == b.cacheKey()
            original = right[0].cacheKey()
            extra = QPixmap(16, 16)
            extra.fill(QColor("magenta"))
            left[0].addPixmap(extra, QIcon.Mode.Disabled)
            assert left[0].cacheKey() != original == right[0].cacheKey()

        symbol = QStyle.StandardPixmap.SP_MediaPlay
        style = first.style()
        standard_icon = style.standardIcon
        requests = []

        def record_request(value, *args):
            requests.append(value)
            return standard_icon(value, *args)

        monkeypatch.setattr(style, "standardIcon", record_request)
        standard_style_icon(first, symbol)
        assert not requests
        palette = app.palette()
        changed = QPalette(palette)
        changed.setColor(QPalette.ColorRole.Button, QColor("#12ac34"))
        try:
            app.setPalette(changed)
            requests.clear()
            fresh = standard_style_icon(first, symbol)
            assert fresh.cacheKey() == standard_style_icon(second, symbol).cacheKey()
            assert requests == [symbol]
            expected = standard_icon(symbol)
            for mode in (QIcon.Mode.Normal, QIcon.Mode.Disabled, QIcon.Mode.Active):
                for size in (16, 24, 32):
                    assert fresh.pixmap(size, mode).toImage() == expected.pixmap(size, mode).toImage()
        finally:
            app.setPalette(palette)
    finally:
        first.deleteLater()
        second.deleteLater()


def test_terminal_action_reuses_idle_paint_and_recovers_from_eviction(desktop):
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QPixmapCache

    from remote_ops_workspace.terminal import TerminalPanePlan

    _, window = desktop
    pane = window.new_terminal_pane(TerminalPanePlan(title="Test", command=[], source="test"), autostart=False)
    try:
        button = pane.start_button
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        button.setFixedSize(154, 30)
        original = button.grab().toImage()
        first = button._face
        assert first is not None
        assert all(type(value) in {int, float, str} for value in first[0])
        assert button.grab().toImage() == original
        assert button._face is first

        QPixmapCache.remove(first[1])
        assert button.grab().toImage() == original
        assert button._face is not first
        refreshed = button._face
        button.setDown(True)
        button.grab()
        assert button._face is refreshed
        button.setDown(False)

        button.setText("Changed")
        assert button.grab().toImage() != original
        assert button._face is not refreshed
        button.setEnabled(False)
        assert button._face is None
        disabled = button.grab().toImage()
        assert disabled == button.grab().toImage()
        button.setEnabled(True)
        button.setStyleSheet("QToolButton { background: #bf2099; border: 2px solid red; }")
        assert button.grab().toImage() != disabled
        assert button._face is not None
        button.setStyleSheet("")
        assert button._face is None
    finally:
        pane.deleteLater()


def test_terminal_actions_reuse_active_and_inactive_paint_independently(desktop, monkeypatch):
    from PyQt6.QtCore import QEvent
    from PyQt6.QtGui import QPixmapCache
    from PyQt6.QtWidgets import QStyle

    from remote_ops_workspace.terminal import TerminalPanePlan

    _, window = desktop
    pane = window.new_terminal_pane(
        TerminalPanePlan(title="Test", command=[], source="test"), autostart=False
    )
    try:
        button = pane.start_button
        initialize = button.initStyleOption
        state = QStyle.StateFlag
        active = True

        def options(option):
            initialize(option)
            option.state &= ~(state.State_MouseOver | state.State_HasFocus | state.State_Active)
            if active:
                option.state |= state.State_Active

        monkeypatch.setattr(button, "initStyleOption", options)
        active_pixels = button.grab().toImage()
        first = button._face
        assert first is not None
        active = False
        button.changeEvent(QEvent(QEvent.Type.ActivationChange))
        inactive_pixels = button.grab().toImage()
        second = button._face
        assert second is not None and second is not first
        active = True
        assert button.grab().toImage() == active_pixels
        assert button._face is first
        active = False
        assert button.grab().toImage() == inactive_pixels
        assert button._face is second

        QPixmapCache.remove(first[1])
        active = True
        assert button.grab().toImage() == active_pixels
        assert button._face is not first
        button.setStyleSheet("QToolButton { border: 1px solid red; }")
        assert button._face is None and button._previous_face is None
    finally:
        pane.deleteLater()


def test_narrow_terminal_keeps_actions_and_preset_picker_accessible(desktop):
    from PyQt6.QtCore import QEventLoop, Qt

    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = desktop
    # Start on a short screen. Qt uses the previous layout's minimum
    # height for a single resize requested while the layout is changing.
    window.resize(744, 440)
    app.processEvents()
    pane = window.new_terminal_pane(TerminalPanePlan(title="Shell", command=[], source="test"), autostart=False)
    window.add_workspace_tab(pane, "Shell", role="terminal")
    window.set_workspace_tab_index(window.tabs.indexOf(pane))
    app.processEvents()
    assert window.height() == 440
    for preset in ("securecrt", "mobaxterm", "remmina", "native", "termius", "native"):
        window.set_design_preset(preset)
        app.processEvents()
        assert window.layout_toolbar.rect().contains(window.design_select.geometry()), preset
        if preset == "securecrt":
            assert window.securecrt_host_input.isVisible() and window.securecrt_keyword_input.isVisible()
            assert window.workspace_menu_button.isVisible()
            assert not window.import_profile_button.isVisible()
            window.populate_workspace_menu()
            assert window.workspace_menu_button.menu().actions()[-1] is window.check_updates_action
        if preset in {"securecrt", "mobaxterm"}:
            assert pane.width() < 500
            assert pane.start_button.icon().cacheKey() == pane.inline_action_icons[0].cacheKey()
        if preset == "native":
            assert pane.start_button.icon().cacheKey() == pane.native_action_icons[0].cacheKey()
            assert window.log.isVisible()
            assert window.height() == 440
            assert pane.output.viewport().height() >= 2 * pane.output.fontMetrics().lineSpacing()
    # Exercise both layouts when a larger window fits on the display.
    # Windows caps oversized requests on high-DPI monitors.
    expanded_height = min(720, max(440, window.screen().availableGeometry().height() - 40))
    for height in (expanded_height, min(500, expanded_height), 440, expanded_height):
        window.resize(1024, height)
        # Drain layout requests posted by the splitter and toolbars while
        # resizing, so the next resize uses the new minimum height.
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 100)
        assert window.height() == height
        if height < 540:
            assert pane.start_button.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
            assert window.main_toolbar_buttons[0].maximumHeight() == 32
        else:
            assert pane.start_button.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextBesideIcon
            assert window.main_toolbar_buttons[0].minimumHeight() >= 40
    window.set_design_preset("securecrt")
    window.resize(1024, 720)
    app.processEvents()
    assert window.import_profile_button.isVisible()


def test_switching_presets_releases_permanent_tab_close_buttons(desktop):
    from PyQt6.QtCore import QCoreApplication, QEvent, Qt
    from PyQt6.QtWidgets import QAbstractButton, QTabBar, QWidget

    app, window = desktop
    tab_bar = window.tabs.tabBar()
    page = QWidget()
    window.add_workspace_tab(page, "Keep open", role="document")

    def button_count():
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        return len(tab_bar.findChildren(QAbstractButton, options=Qt.FindChildOption.FindDirectChildrenOnly))

    window.set_design_preset("native")
    baseline = button_count()
    for preset in ("mobaxterm", "termius", "mobaxterm", "native"):
        window.set_design_preset(preset)
        assert button_count() == baseline
        index = window.tabs.indexOf(page)
        assert index >= 0
        assert any(tab_bar.tabButton(index, side) is not None for side in QTabBar.ButtonPosition)
        for role in ("home", "new-session"):
            special = window.find_tab_by_role(role)
            if special >= 0:
                assert all(tab_bar.tabButton(special, side) is None for side in QTabBar.ButtonPosition)


def test_session_tab_close_mark_stays_visible_and_clickable(desktop):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QTabBar, QToolButton

    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = desktop
    pane = window.new_terminal_pane(TerminalPanePlan(title="Shell", command=[], source="test"), autostart=False)
    window.add_workspace_tab(pane, "Shell", role="terminal")
    bar = window.tabs.tabBar()

    def verify_mark():
        app.processEvents()
        index = window.tabs.indexOf(pane)
        button = next(b for side in QTabBar.ButtonPosition if (b := bar.tabButton(index, side)) is not None)
        assert button.isVisible()
        # Use the composed tab background and exclude the tab border. A native
        # white close mark on a white tab can pass a simple visibility check.
        button.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, False)
        image = bar.grab(button.geometry().adjusted(2, 2, -2, -2)).toImage()
        levels = [image.pixelColor(x, y).lightness() for x in range(image.width()) for y in range(image.height())]
        contrast = max(levels) - min(levels)
        assert contrast > 65, window.current_design_id()
        assert button.accessibleName() == "Close tab"
        return button

    for preset in ("mremoteng", "remmina", "securecrt", "termius", "mobaxterm"):
        window.set_design_preset(preset)
        verify_mark()
        if preset == "securecrt":
            assert pane.title.palette().windowText().color().lightness() > 180
    window.findChild(QToolButton, "mobaThemeLight").click()
    button = verify_mark()
    assert pane.command_preview.palette().windowText().color().lightness() < 100
    button.setDown(True)
    assert not button.grab().isNull()
    button.setDown(False)
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    assert window.tabs.indexOf(pane) == -1
    assert window.find_tab_by_role("home") >= 0
    assert window.find_tab_by_role("new-session") >= 0


def test_moba_home_theme_buttons_rail_and_editor(desktop, monkeypatch):
    from PyQt6.QtWidgets import QPushButton, QToolButton, QWidget

    from remote_ops_workspace.gui_designs import MOBA_LIGHT_STYLESHEET, get_gui_design_preset

    app, window = desktop
    window.set_design_preset("mobaxterm")
    app.processEvents()
    chooser = window.findChild(QWidget, "mobaAppearance")
    assert chooser.isVisible()
    assert window.home_secondary_action.text() == "New session"
    assert window.home_secondary_action.property("homeActionOperation") == "create-profile"
    calls = []
    monkeypatch.setitem(window.home_action_callbacks, "secondary", lambda: calls.append("new"))
    window.home_secondary_action.click()
    window.findChild(QToolButton, "mobaThemeLight").click()
    assert window.styleSheet() == MOBA_LIGHT_STYLESHEET
    assert not chooser.isVisible()
    save_connections(window)
    window.select_profile("Shell & tools")
    window.grab()
    window.set_design_preset("native")
    window.set_design_preset("mobaxterm")
    app.processEvents()
    assert window.styleSheet() == MOBA_LIGHT_STYLESHEET
    assert not window.findChild(QWidget, "mobaAppearance").isVisible()
    change, recovery = window.findChildren(QPushButton, "mobaHomeLink")
    change.click()
    assert window.findChild(QWidget, "mobaAppearance").isVisible()
    window.findChild(QToolButton, "mobaThemeDark").click()
    assert window.styleSheet() == get_gui_design_preset("mobaxterm").stylesheet
    monkeypatch.setattr(window, "recover_previous_sessions", lambda: calls.append("restore"))
    recovery.click()
    assert calls == ["new", "restore"]
    rail_menu = window.build_moba_rail_context_menu()
    captions = next(action for action in rail_menu.actions() if action.text() == "Show sidebar labels")
    captions.trigger()
    assert all(label.isVisible() for label in window.findChildren(QWidget, "mobaRailLabel"))
    captions.trigger()
    assert all(not label.isVisible() for label in window.findChildren(QWidget, "mobaRailLabel"))
    assert window.moba_rail.width() == 35
    assert window.moba_rail_buttons[0].property("mobaRailRole") == "favorites"
    dialog = window.create_profile_dialog()
    dialog.show()
    app.processEvents()
    protocols = dialog.findChild(QWidget, "mobaSessionProtocolChoices")
    assert protocols.columns in (6, 12)
    # The editor can move to a smaller display after it has opened. Every
    # action must remain reachable without horizontal scrolling.
    for width, count in ((540, 6), (880, 12)):
        dialog.resize(width, 600)
        app.processEvents()
        assert protocols.columns == count
        assert all(protocols.rect().contains(button.geometry()) for button in protocols.buttons)
        assert len({button.y() for button in protocols.buttons}) == 12 // count
        rows = [
            dialog.fields[key].mapTo(dialog, dialog.fields[key].rect().topLeft()).y()
            for key in ("host", "username", "port")
        ]
        assert max(rows) - min(rows) <= 1
    protocols.arrange(335)
    assert protocols.columns == 4
    assert all(not dialog.profile_tabs.tabIcon(i).isNull() for i in range(4))
    assert dialog.buttons.centerButtons()
    dialog.reject()
    assert not window.moba_ribbon_icon("unrecognized", "#ff9900", size=16).isNull()


def test_session_options_keyboard_compact_layout_and_validation(desktop):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest

    from remote_ops_workspace.gui_session_options import SessionOptions

    app, window = desktop
    window.set_design_preset("securecrt")
    dialog = window.create_profile_dialog()
    dialog.show()
    app.processEvents()
    editor = dialog.findChild(SessionOptions)
    assert editor.tree.isVisible() and not editor.compact.isVisible()
    assert editor.title.text() == "Connection"
    assert set(dialog.fields) == set(editor.field_indices) - {"protocol_defaults"}
    assert editor.pages.currentWidget().isAncestorOf(dialog.fields["host"])
    QTest.keyClick(editor.tree, Qt.Key.Key_Down)
    assert editor.pages.currentWidget().isAncestorOf(dialog.fields["credential_ref"])
    editor.tree.setCurrentItem(None)
    editor.tree.collapseAll()
    dialog.fields["name"].setText("Gateway")
    dialog.fields["host"].setText("gateway.example.invalid")
    dialog.fields["tunnels"].setPlainText("invalid")
    dialog.submit()
    app.processEvents()
    assert dialog.validation_error.isVisible()
    assert editor.tree.currentItem().text(0) == "Port Forwarding"
    assert editor.tree.currentItem().parent().isExpanded()
    assert dialog.fields["tunnels"].isVisible()
    dialog.fields["tunnels"].clear()
    dialog.resize(460, 500)
    app.processEvents()
    assert editor.compact.isVisible() and not editor.tree.isVisible()
    assert not editor.title.isVisible()
    assert editor.compact.currentText() == "Port Forwarding"
    editor.compact.setCurrentText("Session")
    assert dialog.fields["group"].isVisible()
    dialog.fields["group"].setText("Servers")
    dialog.resize(760, 520)
    app.processEvents()
    assert editor.tree.isVisible() and editor.tree.currentItem().text(0) == "Session"
    assert editor.title.isVisible() and editor.title.text() == "Session"
    dialog.submit()
    assert dialog.profile().group == "Servers"
    assert dialog.profile().host == "gateway.example.invalid"
    dialog.deleteLater()


def test_vault_editor_groups_saved_host_fields_without_changing_the_store(desktop):
    from PyQt6.QtWidgets import QGroupBox

    app, window = desktop
    save_connections(window)
    window.set_design_preset("termius")
    dialog = window.create_profile_dialog()
    assert dialog.windowTitle() == "New Host"
    assert dialog.fields["host"].accessibleName() == "Address"
    assert dialog.fields["name"].accessibleName() == "Label"
    assert list(dialog.fields)[:4] == ["name", "host", "group", "tags"]
    assert [box.title() for box in dialog.findChildren(QGroupBox, "hostSection")] == [
        "General", "Connection", "Credentials", "Advanced",
    ]
    dialog.fields["name"].setText("New server")
    dialog.fields["host"].setText("server.example.invalid")
    dialog.submit()
    assert dialog.profile().host == "server.example.invalid"
    dialog.deleteLater()
    saved = window.store.get("Shell & tools")
    edit = window.create_profile_dialog(saved)
    edit.show()
    app.processEvents()
    assert edit.windowTitle() == "Edit Host" and edit.profile() == saved
    edit.fields["host"].setText("temporary.example.invalid")
    edit.reject()
    assert window.store.get("Shell & tools") == saved
    edit.deleteLater()


def test_light_profile_sections_keep_readable_labels_on_a_dark_desktop(desktop):
    from PyQt6.QtGui import QColor, QPalette
    from PyQt6.QtWidgets import QGroupBox

    app, window = desktop
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#252525"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#fafafa"))
    for preset in ("mremoteng", "remmina"):
        window.set_design_preset(preset)
        dialog = window.create_profile_dialog()
        dialog.setPalette(palette)
        dialog.show()
        app.processEvents()
        if preset == "mremoteng":
            sections = dialog.findChildren(QGroupBox, "connectionPropertySection")
            assert len(sections) == 4
            for group in sections:
                assert group.palette().windowText().color().lightness() < 85
                assert group.palette().window().color().lightness() > 200
        else:
            for index in range(dialog.profile_tabs.count()):
                dialog.profile_tabs.setCurrentIndex(index)
                app.processEvents()
                page = dialog.profile_tabs.currentWidget()
                label = page.layout().itemAt(0).widget()
                assert label.palette().windowText().color().lightness() < 85
                assert page.grab().toImage().pixelColor(3, 3).lightness() > 200
        dialog.reject()
        dialog.deleteLater()


def test_mremoteng_dock_and_securecrt_search_and_notifications(desktop):
    from PyQt6.QtCore import QModelIndex, QRect, Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QLineEdit, QToolButton, QTreeWidget

    app, window = desktop
    save_connections(window)
    window.set_design_preset("mremoteng")
    # Some window managers constrain a pre-show resize to the work area.
    window.resize(1220, 760)
    app.processEvents()
    assert window.mremoteng_tree_tools.isVisible()
    dock = window.mremoteng_left_property_grid_panel
    assert dock.isVisible() and dock.height() > 200
    assert window.log.height() < 40
    tree = window.profile_list
    tree.drawBranches(None, QRect(), QModelIndex())
    tools = window.mremoteng_tree_tools.findChildren(QToolButton, "mRemoteNgTreeAction")
    tools[2].click()
    assert not tree.topLevelItem(0).isExpanded()
    window.grab()
    tools[1].click()
    assert tree.topLevelItem(0).isExpanded()
    window.resize(920, 460)
    app.processEvents()
    available = tree.viewport().height()
    window.select_profile("Windows")
    app.processEvents()
    assert window.mremoteng_protocol_label.text() == "RDP"
    assert tree.viewport().height() >= available - 1
    assert tree.viewport().rect().intersects(tree.visualItemRect(tree.currentItem()))
    grid = dock.findChild(QTreeWidget, "mRemoteNgConnectionProperties")
    grid.setFocus()
    QTest.keyClick(grid, Qt.Key.Key_End)
    app.processEvents()
    assert grid.currentItem().text(0) == "Port"
    assert grid.currentItem().text(1) == "3391"
    assert grid.viewport().rect().contains(grid.visualItemRect(grid.currentItem()))
    window.grab()
    window.set_design_preset("securecrt")
    app.processEvents()
    assert not window.mremoteng_tree_tools.isVisible()
    assert not window.log.isVisible()
    tree.collapseAll()
    window.grab()
    tree.expandAll()
    window.grab()
    home = window.tabs.currentWidget()
    query = home.findChild(QLineEdit, "homeSearch")
    assert not query.isVisible()
    QTest.keyClick(window, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
    app.processEvents()
    assert query.isVisible()
    QTest.keyClicks(query, "shell.test")
    QTest.keyClick(query, Qt.Key.Key_Return)
    assert not query.isVisible()
    assert window.selected_profile_name() == "Shell & tools"
    assert not window.all_terminal_panes()
    window.log.append("Result")
    app.processEvents()
    assert window.log.isVisible()
    window.log.clear()
    assert not window.log.isVisible()


def test_remmina_protocol_filter_and_inventory_survive_switches(desktop):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QWidget

    app, window = desktop
    save_connections(window)
    tree = window.profile_list
    for design in ("native", "termius", "mremoteng", "mobaxterm"):
        window.set_design_preset("remmina")
        app.processEvents()
        assert not window.left_panel.isVisible()
        assert tree.width() > window.width() * 0.9
        assert tree.columnCount() == 5
        assert [tree.headerItem().text(i) for i in range(5)] == ["Name", "Group", "Server", "Plugin", "Port"]
        combo = window.remmina_protocol_filter
        combo.setCurrentIndex(combo.findData("rdp"))
        window.refresh_profiles()
        assert combo.currentData() == "rdp"
        visible = [row for row in window.iter_profile_tree_items() if not row.isHidden()]
        assert len(visible) == 1
        assert [visible[0].text(i) for i in range(5)] == ["Windows", "Office", "rdp.test", "RDP", "3391"]
        window.remmina_profile_filter.setText("test")
        QTest.keyClick(window.remmina_profile_filter, Qt.Key.Key_Return)
        assert window.selected_profile_name() == "Windows"
        combo.setCurrentIndex(combo.findData("ssh"))
        assert window.selected_profile_name() is None
        assert [row.text(0) for row in window.iter_profile_tree_items() if not row.isHidden()] == ["Shell & tools"]
        combo.setCurrentIndex(0)
        window.remmina_profile_filter.clear()
        assert tree.rootIsDecorated()
        window.set_design_preset(design)
        app.processEvents()
        assert tree.columnCount() == 1 and tree.isHeaderHidden()
        assert tree.objectName() == "profileTree"
        assert window.left_panel.isAncestorOf(tree)
    assert len(window.findChildren(QWidget, "profileBrowser")) == 1
    assert not window.all_terminal_panes()


def test_vault_group_navigation_filter_context_menu_and_open(desktop, monkeypatch):
    from unittest.mock import Mock

    from PyQt6.QtCore import QModelIndex, QPoint, Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QStyleOptionViewItem, QWidget

    from remote_ops_workspace.gui_host_catalog import HostCatalog

    app, window = desktop
    window.set_design_preset("termius")
    app.processEvents()
    catalog = window.findChild(HostCatalog, "hostCatalog")
    assert catalog.empty.text() == "Create a host to get started."
    assert not window.left_panel.isVisible()
    save_connections(window)
    app.processEvents()
    assert catalog.groups.count() == 2
    assert catalog.hosts.count() == 3
    assert catalog.groups.item(0).text() == "Linux"
    assert catalog.groups.item(1).data(Qt.ItemDataRole.UserRole)[0] == "1 host"
    assert not catalog.edit.isEnabled()
    assert not catalog.empty.isVisible()
    catalog.hosts.itemDelegate().paint(None, QStyleOptionViewItem(), QModelIndex())
    initial_width = catalog.hosts.gridSize().width()
    window.resize(1024, 680)
    app.processEvents()
    assert catalog.hosts.gridSize().width() != initial_width
    assert window.grab().width() >= 1024
    QTest.mouseClick(
        catalog.groups.viewport(), Qt.MouseButton.LeftButton,
        pos=catalog.groups.visualItemRect(catalog.groups.item(0)).center(),
    )
    app.processEvents()
    assert catalog.back.isVisible()
    assert catalog.host_title.text() == "Linux"
    assert catalog.hosts.count() == 2
    assert window.selected_profile_name() is None
    catalog.search.setText("office")
    assert catalog.hosts.count() == 0
    assert catalog.empty.text() == "No matching hosts"
    catalog.back.click()
    assert not catalog.search.text() and catalog.hosts.count() == 3
    catalog.search.setText("files.test")
    QTest.keyClick(catalog.search, Qt.Key.Key_Return)
    assert window.selected_profile_name() == "Transfer"
    assert not window.all_terminal_panes()
    assert catalog.edit.isEnabled()
    assert catalog.hosts.currentItem().text() == "Transfer"
    window.grab()
    catalog.search.clear()
    catalog.select("")
    assert catalog.hosts.currentItem().text() == "Transfer"
    opened = []
    monkeypatch.setattr(window, "connect_selected", lambda dry: opened.append((window.selected_profile_name(), dry)))
    card = catalog.by_name["Shell & tools"]
    catalog.hosts.itemActivated.emit(card)
    assert opened == [("Shell & tools", False)]
    with monkeypatch.context() as scope:
        scope.setattr(window, "select_profile", lambda _name: None)
        catalog.open_host(catalog.by_name["Windows"])
        assert len(opened) == 1
    menu = Mock()
    monkeypatch.setattr(window, "build_profile_context_menu", lambda: menu)
    catalog.context_menu(QPoint(-1, -1))
    menu.exec.assert_not_called()
    catalog.context_menu(catalog.hosts.visualItemRect(catalog.by_name["Windows"]).center())
    assert window.selected_profile_name() == "Windows"
    menu.exec.assert_called_once()
    menu.deleteLater.assert_called_once()
    window.add_workspace_tab(QWidget(), "Second tab", role="terminal")
    app.processEvents()
    assert window.tabs.tabBar().isVisible()
    window.vault_button.click()
    assert window.tab_role(window.tabs.currentIndex()) == "home"
    assert window.findChild(HostCatalog, "hostCatalog") is catalog
    home = window.tabs.currentWidget()
    window.tabs.removeTab(window.find_tab_by_role("home"))
    home.deleteLater()
    window.open_host_catalog()
    assert window.tab_role(window.tabs.currentIndex()) == "home"


def test_profile_tree_exposes_collapsed_and_expanded_groups(desktop):
    app, window = desktop
    save_connections(window)
    for preset in ("mobaxterm", "mremoteng", "securecrt", "remmina"):
        window.set_design_preset(preset)
        tree = window.profile_list
        app.processEvents()
        tree.collapseAll()
        tree.grab()
        tree.expandAll()
        tree.grab()
        assert tree.topLevelItem(0).isExpanded()


def test_vault_keyboard_navigation_and_document_search(desktop):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QWidget

    from remote_ops_workspace.gui_host_catalog import HostCatalog
    from remote_ops_workspace.models import Profile

    app, window = desktop
    window.store.save([
        Profile(name=f"Host {index:03}", protocol="ssh", host=f"host{index}.test", group="")
        for index in range(80)
    ])
    window.set_design_preset("termius")
    app.processEvents()
    catalog = window.findChild(HostCatalog, "hostCatalog")
    assert catalog.groups.count() == 0
    assert catalog.hosts.count() == 80
    catalog.focus_match()
    assert window.selected_profile_name() is None
    catalog.hosts.setFocus()
    QTest.keyClick(window, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    assert catalog.search.hasFocus()
    catalog.hosts.setCurrentRow(79)
    app.processEvents()
    assert window.selected_profile_name() == "Host 079"
    assert catalog.scroll_area.verticalScrollBar().value() > 0
    catalog.hosts.setCurrentRow(-1)
    catalog.reveal_row(-1)
    window.add_workspace_tab(QWidget(), "Console", role="terminal")
    app.processEvents()
    assert window.search_input.isVisible()
    window.focus_workspace_search()
    assert window.search_input.hasFocus()
    window.vault_button.click()
    app.processEvents()
    assert not window.search_input.isVisible()
    window.set_design_preset("remmina")
    app.processEvents()
    window.focus_workspace_search()
    assert window.remmina_profile_filter.hasFocus()
    window.set_design_preset("native")
    app.processEvents()
    window.focus_workspace_search()
    assert window.search_input.hasFocus()


def test_connected_controls_follow_the_preset_and_keep_real_tabs_reachable(desktop):
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QVBoxLayout

    from remote_ops_workspace.gui_designs import gui_design_preset_reference_tab_route
    from remote_ops_workspace.terminal import TerminalPanePlan

    app, window = desktop
    window.set_design_preset("termius")
    # A real session may share a title with a sample. It still needs the tab bar.
    route = gui_design_preset_reference_tab_route("termius")
    plan = TerminalPanePlan(title=route.active_tab_label, command=[], source="test")
    pane = window.new_terminal_pane(plan, autostart=False)
    window.add_workspace_tab(pane, plan.title, role=route.reference_tab_role)
    for preset in ("termius", "mremoteng", "securecrt", "remmina", "mobaxterm"):
        window.set_design_preset(preset)
        window.set_workspace_tab_index(window.tabs.indexOf(pane))
        app.processEvents()
        assert window.main_toolbar.isVisible()
        assert window.tabs.tabBar().isVisible()
        assert not window.property("termiusConnectedChromeActive")
        assert pane.header_layout.direction() == QVBoxLayout.Direction.LeftToRight
        assert pane.header.height() < 48
        for button in pane.terminal_action_buttons:
            assert button.isVisible() and button.accessibleName() and button.toolTip()
            assert button.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
            assert pane.header.rect().contains(button.geometry())
    pane.layout_terminal_actions(330)
    assert pane.header_layout.direction() == QVBoxLayout.Direction.TopToBottom
    pane.layout_terminal_actions(pane.width())
    window.set_design_preset("native")
    app.processEvents()
    assert pane.header_layout.direction() == QVBoxLayout.Direction.TopToBottom
    # Let the log take up the height change so the pane gets no resize
    # event. The window must still update the actions at the threshold.
    pane.setFixedHeight(235)
    for height, style in (
        (540, Qt.ToolButtonStyle.ToolButtonTextBesideIcon),
        (530, Qt.ToolButtonStyle.ToolButtonIconOnly),
        (540, Qt.ToolButtonStyle.ToolButtonTextBesideIcon),
    ):
        window.resize(1220, height)
        app.processEvents()
        assert window.height() == height
        for button in pane.terminal_action_buttons:
            assert button.toolButtonStyle() == style
            assert button.isVisible() and pane.header.rect().contains(button.geometry())
    window.set_design_preset("remmina")
    window.close_tab(window.tabs.indexOf(pane))
    app.processEvents()
    assert window.profile_list.isVisible()
    assert not window.tabs.tabBar().isVisible()
