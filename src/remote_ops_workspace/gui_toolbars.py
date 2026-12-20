from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, cast

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import (
    QComboBox,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QSizePolicy,
    QToolBar,
    QToolButton,
    QWidget,
)

from . import gui_preset_properties
from .gui_designs import (
    GUI_DESIGN_PRESETS,
    PRODUCT_REFERENCE_TAB_PRESET_IDS,
    GuiDesignPreset,
    gui_design_moba_ribbon_action_geometry,
    gui_design_moba_ribbon_action_geometry_for,
    gui_design_moba_ribbon_actions,
    gui_design_moba_ribbon_edge_action_route,
    gui_design_moba_ribbon_edge_actions,
    gui_design_moba_ribbon_tooltips,
    gui_design_moba_top_stack_geometry,
    gui_design_mremoteng_top_chrome,
    gui_design_preset_catalog_route,
    gui_design_remmina_sftp_transfer_route,
    gui_design_securecrt_top_chrome,
    gui_design_toolbar_actions,
)
from .gui_desktop_icons import desktop_icon, standard_style_icon
from .gui_values import _required_gui_value, _short_native_window, _widget_style

if TYPE_CHECKING:
    from PyQt6.QtGui import QIcon, QShortcut
    from PyQt6.QtWidgets import QStyle, QTabWidget, QTextEdit

    from .gui_macro_controls import TerminalMacroControls
    from .gui_terminal import TerminalPane


class WindowToolbars:
    """Build the desktop action and layout toolbars and apply preset geometry."""

    if TYPE_CHECKING:
        check_updates_action: QAction
        securecrt_host_shortcut: QShortcut
        securecrt_keyword_shortcut: QShortcut
        remmina_profile_filter: QLineEdit
        tabs: QTabWidget
        log: QTextEdit

        def active_terminal_pane(self) -> TerminalPane | None: ...
        def moba_macro_controls(self) -> TerminalMacroControls: ...

        def add_split(self, direction: str) -> None: ...
        @staticmethod
        def apply_remmina_sftp_transfer_action_route_properties(
            widget: QWidget, route, *, triggered: bool = False, action_key: str | None = None,
            status: str | None = None,
        ) -> None: ...
        def connect_selected(self, dry_run: bool) -> None: ...
        def find_tab_by_role(self, role: str) -> int: ...
        def set_workspace_tab_index(self, index: int) -> None: ...
        def add_welcome_tab(self, *, select: bool | None = None) -> None: ...
        def create_layout(self) -> None: ...
        def create_profile(self) -> None: ...
        def current_design_id(self) -> str: ...
        def current_design_is_moba(self) -> bool: ...
        def cycle_design_preset(self, *_args) -> None: ...
        def edit_selected_layout(self) -> None: ...
        def edit_selected_profile(self) -> None: ...
        def import_profiles_with_preview(self) -> None: ...
        def moba_ribbon_icon(self, icon_key: str, fill: str, *, size: int = 32) -> QIcon: ...
        def open_files_selected(self) -> None: ...
        def open_local_terminal_tab(self) -> None: ...
        def open_selected_layout(self) -> None: ...
        def open_terminal_grid(self, *, quad: bool = False) -> None: ...
        def open_transfer_queue_selected(self) -> None: ...
        def product_toolbar_icon(self, preset_id: str, icon_key: str, *, size: int = 16) -> QIcon: ...
        def refresh_profiles(self) -> None: ...
        def remove_selected_layout(self) -> None: ...
        def remove_selected_profile(self) -> None: ...
        def run_operator_action(self, callback: Callable[[], object]) -> None: ...
        def show_doctor(self) -> None: ...
        def show_moba_games_status(self, *_args) -> None: ...
        def show_moba_help_dialog(self, *_args) -> None: ...
        def show_moba_multiexec_status(self, *_args) -> None: ...
        def show_moba_packages_dialog(self, *_args) -> None: ...
        def show_moba_servers_status(self, *_args) -> None: ...
        def show_moba_sessions_rail(self, *_args, active_rail: str = "sessions") -> None: ...
        def show_moba_settings_status(self, *_args) -> None: ...
        def show_moba_sftp_rail(self, *_args) -> None: ...
        def show_moba_tools_status(self, *_args) -> None: ...
        def show_moba_tunneling_status(self, *_args) -> None: ...
        def show_moba_x_server_status(self, *_args) -> None: ...
        def standard_icon(self, icon_name: str) -> QStyle.StandardPixmap: ...
        def toggle_moba_session_panel(self, *_args) -> None: ...

    def build_toolbars(self) -> None:
        window = cast(QMainWindow, self)
        self.main_toolbar = QToolBar("Main")
        self.main_toolbar.setObjectName("mainToolbar")
        self.main_toolbar.setMovable(False)
        window.addToolBar(self.main_toolbar)
        self.layout_toolbar = QToolBar("Layouts")
        self.layout_toolbar.setObjectName("layoutToolbar")
        self.layout_toolbar.setMovable(False)
        window.addToolBarBreak()
        window.addToolBar(self.layout_toolbar)
        self.toolbar_widget_actions: dict[int, QAction] = {}
        self.refresh_button = self.toolbar_button(
            "Refresh", "SP_BrowserReload", "Reload profiles"
        )
        self.new_profile_button = self.toolbar_button("New", "SP_FileIcon", "Create profile")
        self.import_profile_button = self.toolbar_button(
            "Import", "SP_DialogOpenButton", "Preview and import profiles"
        )
        self.edit_profile_button = self.toolbar_button(
            "Edit", "SP_FileDialogDetailedView", "Edit selected profile"
        )
        self.remove_profile_button = self.toolbar_button(
            "Remove", "SP_TrashIcon", "Remove selected profile"
        )
        self.remove_profile_button.setObjectName("dangerAction")
        self.connect_button = self.toolbar_button(
            "Connect", "SP_MediaPlay", "Open selected profile"
        )
        self.connect_button.setObjectName("primaryAction")
        self.files_button = self.toolbar_button("Files", "SP_DirIcon", "Open SFTP browser")
        self.queue_button = self.toolbar_button(
            "Queue", "SP_FileDialogListView", "Preview transfer queue"
        )
        self.dry_run_button = self.toolbar_button(
            "Dry Run", "SP_CommandLink", "Show launch command"
        )
        self.doctor_button = self.toolbar_button(
            "Doctor", "SP_MessageBoxInformation", "Run doctor checks"
        )
        self.split_h_button = self.toolbar_button(
            "Split H", "SP_TitleBarShadeButton", "Open horizontal split"
        )
        self.split_v_button = self.toolbar_button(
            "Split V", "SP_TitleBarUnshadeButton", "Open vertical split"
        )
        self.layout_select = QComboBox()
        self.layout_select.setObjectName("layoutSelect")
        self.layout_select.setAccessibleName("Layout")
        self.layout_select.setMinimumWidth(150)
        self.layout_select.setMaximumWidth(190)
        self.design_select = QComboBox()
        self.design_select.setObjectName("designSelect")
        self.design_select.setAccessibleName("View")
        self.design_select.setMinimumWidth(150)
        self.design_select.setMaximumWidth(180)
        for persistent_widget in (self.layout_toolbar, self.design_select):
            persistent_widget.setProperty("styleSelectorPersistent", True)
            persistent_widget.setProperty("styleSelectorLocation", "layout-toolbar")
        for preset in GUI_DESIGN_PRESETS:
            self.design_select.addItem(preset.label, preset.id)
        gui_preset_properties.apply_preset_catalog_route_properties(
            self.design_select, gui_design_preset_catalog_route()
        )
        self.new_layout_button = self.toolbar_button("New", "SP_FileIcon", "Create layout")
        self.edit_layout_button = self.toolbar_button(
            "Edit", "SP_FileDialogDetailedView", "Edit selected layout"
        )
        self.remove_layout_button = self.toolbar_button(
            "Delete", "SP_TrashIcon", "Remove selected layout"
        )
        self.remove_layout_button.setObjectName("dangerAction")
        self.open_layout_button = self.toolbar_button(
            "Open", "SP_DialogOpenButton", "Open selected layout"
        )
        self.search_input = QLineEdit()
        self.search_input.setObjectName("toolbarSearch")
        self.search_input.setMinimumWidth(120)
        self.search_input.setMaximumWidth(180)
        self.search_input.setPlaceholderText("Search active terminal or log")
        self.find_button = self.toolbar_button(
            "Find",
            "SP_FileDialogContentsView",
            "Find in the active terminal, then the activity log",
        )
        self.moba_ribbon_buttons = self.build_moba_ribbon_buttons()
        for button in self.moba_ribbon_buttons:
            self.add_toolbar_widget(self.main_toolbar, button)
        self.moba_recording_label = QLabel("Recording terminal macro")
        self.add_toolbar_widget(self.main_toolbar, self.moba_recording_label)
        self.moba_toolbar_spacer = QWidget()
        self.moba_toolbar_spacer.setObjectName("mobaToolbarSpacer")
        self.moba_toolbar_spacer.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        self.add_toolbar_widget(self.main_toolbar, self.moba_toolbar_spacer)
        moba_edge_route = gui_design_moba_ribbon_edge_action_route()
        edge_action_keys = [moba_edge_route.xserver_action_key, moba_edge_route.exit_action_key]
        for edge_widget in (self.main_toolbar, self.moba_toolbar_spacer):
            edge_widget.setProperty("mobaRibbonEdgeRouteKey", moba_edge_route.key)
            edge_widget.setProperty("mobaRibbonEdgeRouteRole", moba_edge_route.route_role)
            edge_widget.setProperty(
                "mobaRibbonEdgeRouteToolbarObject", moba_edge_route.toolbar_object
            )
            edge_widget.setProperty("mobaRibbonEdgeRouteSpacerObject", moba_edge_route.spacer_object)
            edge_widget.setProperty(moba_edge_route.action_keys_property, edge_action_keys)
            edge_widget.setProperty("mobaRibbonEdgeRouteRenderSource", moba_edge_route.render_source)
        moba_edge_actions = {
            action.key: action for action in gui_design_moba_ribbon_edge_actions()
        }
        x_server_action = moba_edge_actions["xserver"]
        self.moba_x_server_button = self.toolbar_button(
            x_server_action.label,
            "SP_ComputerIcon",
            x_server_action.tooltip,
        )
        self.moba_x_server_button.setObjectName("mobaXServerAction")
        self.moba_x_server_button.setProperty("mobaIconKey", x_server_action.icon_key)
        self.moba_x_server_button.setIcon(self.moba_ribbon_icon(x_server_action.icon_key, x_server_action.color))
        self.apply_moba_ribbon_action_geometry(self.moba_x_server_button, x_server_action.key)
        self.apply_moba_ribbon_edge_action_route(
            self.moba_x_server_button,
            moba_edge_route.xserver_action_key,
            moba_edge_route.xserver_action_label,
            moba_edge_route.xserver_action_object,
            moba_edge_route.xserver_icon_key,
            moba_edge_route.xserver_handler,
        )
        exit_action = moba_edge_actions["exit"]
        self.moba_exit_button = self.toolbar_button(exit_action.label, "SP_DialogCloseButton", exit_action.tooltip)
        self.moba_exit_button.setObjectName("mobaExitAction")
        self.moba_exit_button.setProperty("mobaIconKey", exit_action.icon_key)
        self.moba_exit_button.setIcon(self.moba_ribbon_icon(exit_action.icon_key, exit_action.color))
        self.apply_moba_ribbon_action_geometry(self.moba_exit_button, exit_action.key)
        self.apply_moba_ribbon_edge_action_route(
            self.moba_exit_button,
            moba_edge_route.exit_action_key,
            moba_edge_route.exit_action_label,
            moba_edge_route.exit_action_object,
            moba_edge_route.exit_icon_key,
            moba_edge_route.exit_handler,
        )
        self.add_toolbar_widget(self.main_toolbar, self.moba_x_server_button)
        self.add_toolbar_widget(self.main_toolbar, self.moba_exit_button)
        self.moba_recording_stop = self.toolbar_button("Stop recording", "SP_MediaStop", "Stop and name this macro")
        self.moba_recording_stop.setObjectName("mobaStopRecording")
        self.moba_recording_stop.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.moba_recording_stop.clicked.connect(lambda: self.moba_macro_controls().stop())
        self.add_toolbar_widget(self.main_toolbar, self.moba_recording_stop)
        self.main_toolbar_buttons = [
            self.refresh_button,
            self.new_profile_button,
            self.import_profile_button,
            self.edit_profile_button,
            self.remove_profile_button,
            self.connect_button,
            self.files_button,
            self.queue_button,
            self.dry_run_button,
            self.doctor_button,
            self.split_h_button,
            self.split_v_button,
        ]
        self.product_toolbar_buttons = self.main_toolbar_buttons
        product_toolbar_keys = (
            "refresh",
            "new",
            "import",
            "edit",
            "remove",
            "connect",
            "files",
            "queue",
            "dry-run",
            "doctor",
            "split-h",
            "split-v",
        )
        self.product_toolbar_button_by_key = dict(
            zip(product_toolbar_keys, self.product_toolbar_buttons, strict=True)
        )
        for key, button in self.product_toolbar_button_by_key.items():
            button.setObjectName("productToolbarButton")
            button.setProperty("productToolbarKey", key)
            self.add_toolbar_widget(self.main_toolbar, button)
        # SecureCRT and mRemoteNG put a compact connection field directly
        # in the native toolbar.  Keep these widgets registered even when
        # another preset is active so switching designs does not rebuild
        # the toolbar or lose keyboard focus routes.
        self.securecrt_host_input = QLineEdit()
        self.securecrt_host_input.setObjectName("secureCrtHostInput")
        self.securecrt_host_input.setPlaceholderText("Enter host <Alt+P>")
        self.securecrt_host_input.setToolTip("SecureCRT host field; press Enter to connect")
        self.securecrt_keyword_input = QLineEdit()
        self.securecrt_keyword_input.setObjectName("secureCrtKeywordInput")
        self.securecrt_keyword_input.setPlaceholderText("Keyword <Alt+/>")
        self.securecrt_keyword_input.setToolTip("SecureCRT keyword filter")
        self.mremoteng_connect_input = QLineEdit()
        self.mremoteng_connect_input.setObjectName("mRemoteNgConnectInput")
        self.mremoteng_connect_input.setPlaceholderText("Connect:")
        self.mremoteng_connect_input.setToolTip("mRemoteNG connect field; press Enter to open")
        self.mremoteng_protocol_label = QLabel("RDP")
        self.mremoteng_protocol_label.setObjectName("mRemoteNgProtocolLabel")
        self.mremoteng_protocol_label.setToolTip("mRemoteNG active protocol")
        self.connect_caption = QLabel("Connect:")
        self.connect_caption.setObjectName("connectCaption")
        self.connect_caption.setBuddy(self.mremoteng_connect_input)
        self.connect_go = self.toolbar_button("Open", "SP_ArrowForward", "Open matching saved connection")
        self.connect_go.setText("➜")
        self.connect_go.setAccessibleName("Open matching saved connection")
        self.connect_go.setObjectName("connectionGo")
        self.connect_go.clicked.connect(self.mremoteng_connect_input.returnPressed.emit)
        for connection_widget in (
            self.securecrt_host_input,
            self.securecrt_keyword_input,
            self.connect_caption,
            self.mremoteng_connect_input,
            self.connect_go,
            self.mremoteng_protocol_label,
        ):
            self.add_toolbar_widget(self.main_toolbar, connection_widget)
        self.vault_button = self.toolbar_button("Vaults", "SP_DirIcon", "Return to the host catalog")
        self.vault_button.setObjectName("vaultsButton")
        self.vault_button.setIcon(desktop_icon("vault"))
        self.vault_button.clicked.connect(self.open_host_catalog)
        self.sftp_button = self.toolbar_button("SFTP", "SP_DirOpenIcon", "Open files for the selected host")
        self.sftp_button.setObjectName("vaultSftpButton")
        self.sftp_button.setIcon(desktop_icon("folder"))
        self.sftp_button.clicked.connect(self.open_files_selected)
        self.local_button = self.toolbar_button("+", "SP_FileIcon", "Open a local terminal")
        self.local_button.setObjectName("newTerminalButton")
        self.local_button.clicked.connect(self.open_local_terminal_tab)
        self.remmina_new = QToolButton()
        self.remmina_new.setObjectName("remminaNewProfile")
        self.remmina_new.setIcon(desktop_icon("add", "#252525"))
        self.remmina_new.setToolTip("Create a connection profile")
        self.remmina_new.setAccessibleName("New connection profile")
        self.remmina_new.clicked.connect(self.create_profile)
        self.remmina_search = QToolButton()
        self.remmina_search.setObjectName("remminaSearchProfiles")
        self.remmina_search.setIcon(desktop_icon("search", "#252525"))
        self.remmina_search.setToolTip("Focus the saved profile search")
        self.remmina_search.setAccessibleName("Search profiles")
        self.remmina_search.clicked.connect(self.focus_remmina_search)
        self.client_title = QLabel("Remote Desktop Client")
        self.client_title.setObjectName("clientTitle")
        self.client_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.client_title.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        for desktop_widget in (
            self.vault_button, self.sftp_button, self.local_button, self.remmina_new, self.remmina_search,
        ):
            self.add_toolbar_widget(self.main_toolbar, desktop_widget)
        self.view_label = QLabel("View")
        self.view_label.setObjectName("toolbarLabel")
        self.layout_label = QLabel("Layout")
        self.layout_label.setObjectName("toolbarLabel")
        self.add_toolbar_widget(self.layout_toolbar, self.layout_label)
        self.add_toolbar_widget(self.layout_toolbar, self.layout_select)
        self.layout_toolbar_buttons = [
            self.new_layout_button,
            self.edit_layout_button,
            self.remove_layout_button,
        ]
        for button in self.layout_toolbar_buttons:
            self.add_toolbar_widget(self.layout_toolbar, button)
        self.add_toolbar_widget(self.layout_toolbar, self.open_layout_button)
        self.layout_toolbar_buttons.append(self.open_layout_button)
        self.strip_spacer = QWidget()
        self.strip_spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.add_toolbar_widget(self.layout_toolbar, self.strip_spacer)
        self.add_toolbar_widget(self.layout_toolbar, self.client_title)
        self.title_spacer = QWidget()
        self.title_spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.add_toolbar_widget(self.layout_toolbar, self.title_spacer)
        self.layout_toolbar.addSeparator()
        self.add_toolbar_widget(self.layout_toolbar, self.view_label)
        self.add_toolbar_widget(self.layout_toolbar, self.design_select)
        self.layout_toolbar.addSeparator()
        self.add_toolbar_widget(self.layout_toolbar, self.search_input)
        self.add_toolbar_widget(self.layout_toolbar, self.find_button)
        self.workspace_menu_button = QToolButton()
        self.workspace_menu_button.setObjectName("workspaceMenuButton")
        self.workspace_menu_button.setText("☰")
        self.workspace_menu_button.setToolTip("Workspace actions")
        self.workspace_menu_button.setAccessibleName("Workspace actions")
        self.workspace_menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.workspace_menu_button)
        menu.aboutToShow.connect(self.populate_workspace_menu)
        self.workspace_menu_button.setMenu(menu)
        self.add_toolbar_widget(self.layout_toolbar, self.workspace_menu_button)

    def open_host_catalog(self) -> None:
        index = self.find_tab_by_role("home")
        if index < 0:
            self.add_welcome_tab(select=True)
        else:
            self.set_workspace_tab_index(index)

    def focus_remmina_search(self) -> None:
        self.open_host_catalog()
        self.remmina_profile_filter.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.remmina_profile_filter.selectAll()

    def update_document_search(self) -> None:
        if self.current_design_id() not in {"termius", "remmina"} or cast(QWidget, self).property("guiPreviewSamples"):
            return
        visible = self.tabs.currentIndex() != self.find_tab_by_role("home") or not self.log.isHidden()
        if visible != self.toolbar_widget_action(self.search_input).isVisible():
            self.set_toolbar_widget_visible(self.search_input, visible)
            self.set_toolbar_widget_visible(self.find_button, visible)

    def focus_workspace_search(self) -> None:
        if self.current_design_id() in {"termius", "remmina"} and self.search_input.isHidden():
            if self.current_design_id() == "remmina":
                self.focus_remmina_search()
            else:
                home = _required_gui_value(self.tabs.currentWidget(), "host vault")
                search = _required_gui_value(home.findChild(QLineEdit, "homeSearch"), "host finder")
                search.setFocus(Qt.FocusReason.ShortcutFocusReason)
                search.selectAll()
            return
        self.search_input.setFocus()

    def populate_workspace_menu(self) -> None:
        """Keep every shared command reachable when a preset uses a shorter toolbar."""
        menu = _required_gui_value(self.workspace_menu_button.menu(), "workspace menu")
        menu.clear()
        for button in self.main_toolbar_buttons:
            action = QAction(button.icon(), button.text(), menu)
            action.setEnabled(button.isEnabled())
            action.setToolTip(button.toolTip())
            action.triggered.connect(button.click)
            menu.addAction(action)
        menu.addSeparator()
        menu.addAction(self.check_updates_action)

    def bind_toolbar_actions(self) -> None:
        self.product_toolbar_callbacks = {
            "refresh": self.refresh_profiles,
            "new": self.create_profile,
            "import": self.import_profiles_with_preview,
            "edit": self.edit_selected_profile,
            "remove": self.remove_selected_profile,
            "connect": lambda: self.connect_selected(False),
            "files": self.open_files_selected,
            "queue": self.open_transfer_queue_selected,
            "dry-run": lambda: self.connect_selected(True),
            "doctor": self.show_doctor,
            "split-h": lambda: self.add_split("horizontal"),
            "split-v": lambda: self.add_split("vertical"),
        }
        for key, button in self.product_toolbar_button_by_key.items():
            button.setProperty("productToolbarHandlerKey", key)
            button.clicked.connect(
                lambda _checked=False, action_key=key: self.run_product_toolbar_action(
                    action_key
                )
            )
        self.layout_toolbar_callbacks = {
            "new-layout": self.create_layout,
            "edit-layout": self.edit_selected_layout,
            "remove-layout": self.remove_selected_layout,
            "open-layout": self.open_selected_layout,
        }
        for key, button in zip(
            self.layout_toolbar_callbacks,
            self.layout_toolbar_buttons,
            strict=True,
        ):
            button.setProperty("layoutToolbarHandlerKey", key)
            button.clicked.connect(
                lambda _checked=False, action_key=key: self.run_layout_toolbar_action(
                    action_key
                )
            )
        self.moba_x_server_button.clicked.connect(self.show_moba_x_server_status)
        self.moba_exit_button.clicked.connect(cast(QWidget, self).close)

    def toolbar_button(self, label: str, icon_name: str, tooltip: str) -> QToolButton:
        button = QToolButton()
        button.setText(label)
        button.setToolTip(tooltip)
        button.setProperty("standardIconName", icon_name)
        button.setIcon(
            standard_style_icon(cast(QWidget, self), self.standard_icon(icon_name))
        )
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        button.setAutoRaise(False)
        return button

    def add_toolbar_widget(self, toolbar: QToolBar, widget: QWidget) -> QAction:
        action = _required_gui_value(
            toolbar.addWidget(widget),
            f"toolbar action for {widget.objectName() or type(widget).__name__}",
        )
        self.toolbar_widget_actions[id(widget)] = action
        return action

    def set_toolbar_widget_visible(self, widget: QWidget, visible: bool) -> None:
        action = self.toolbar_widget_actions.get(id(widget))
        if action is None:
            raise RuntimeError(
                f"toolbar widget is not registered: {widget.objectName() or type(widget).__name__}"
            )
        action.setVisible(visible)
        widget.setVisible(visible)

    def toolbar_widget_action(self, widget: QWidget) -> QAction:
        action = self.toolbar_widget_actions.get(id(widget))
        if action is None:
            raise RuntimeError(
                f"toolbar widget is not registered: {widget.objectName() or type(widget).__name__}"
            )
        return action

    def set_toolbar_widget_enabled(self, widget: QWidget, enabled: bool) -> None:
        action = self.toolbar_widget_action(widget)
        action.setEnabled(enabled)
        widget.setEnabled(enabled)

    def run_product_toolbar_action(self, action_key: str) -> None:
        callback = self.product_toolbar_callbacks.get(action_key)
        if callback is None:
            raise RuntimeError(f"missing product toolbar callback: {action_key}")
        self.run_operator_action(callback)

    def run_layout_toolbar_action(self, action_key: str) -> None:
        callback = self.layout_toolbar_callbacks.get(action_key)
        if callback is None:
            raise RuntimeError(f"missing layout toolbar callback: {action_key}")
        self.run_operator_action(callback)

    def update_layout_action_states(self, *_args) -> None:
        has_layout = self.layout_select.currentIndex() >= 0
        for button in (
            self.edit_layout_button,
            self.remove_layout_button,
            self.open_layout_button,
        ):
            self.set_toolbar_widget_enabled(button, has_layout)

    def apply_moba_ribbon_action_geometry(self, button: QToolButton, key: str) -> None:
        geometry = gui_design_moba_ribbon_action_geometry_for(key)
        button.setProperty(
            "mobaRibbonActionGeometryKeys",
            [item.key for item in gui_design_moba_ribbon_action_geometry()],
        )
        button.setProperty("mobaRibbonStaticX", geometry.static_x)
        button.setProperty("mobaRibbonStaticWidth", geometry.width)
        button.setProperty("mobaRibbonIconX", geometry.icon_x)
        button.setProperty("mobaRibbonIconY", geometry.icon_y)
        button.setProperty("mobaRibbonIconSize", geometry.icon_size)
        button.setProperty("mobaRibbonLabelX", geometry.label_x)
        button.setProperty("mobaRibbonLabelY", geometry.label_y)
        button.setProperty("mobaRibbonLabelFontSize", geometry.label_font_size)
        button.setProperty("mobaRibbonSeparatorBefore", geometry.separator_before)
        button.setProperty("mobaRibbonSeparatorX", geometry.separator_x)
        button.setProperty("mobaRibbonSeparatorTop", geometry.separator_top)
        button.setProperty("mobaRibbonSeparatorBottom", geometry.separator_bottom)
        button.setProperty("mobaRibbonActiveOutlineX", geometry.active_outline_x)
        button.setProperty("mobaRibbonActiveOutlineY", geometry.active_outline_y)
        button.setProperty("mobaRibbonActiveOutlineWidth", geometry.active_outline_width)
        button.setProperty("mobaRibbonActiveOutlineHeight", geometry.active_outline_height)
        button.setMinimumWidth(geometry.width)
        button.setIconSize(QSize(geometry.icon_size, geometry.icon_size))

    def apply_moba_ribbon_edge_action_route(
        self,
        button: QToolButton,
        action_key: str,
        action_label: str,
        action_object: str,
        icon_key: str,
        handler: str,
    ) -> None:
        route = gui_design_moba_ribbon_edge_action_route()
        button.setProperty("mobaRibbonEdgeRouteKey", route.key)
        button.setProperty("mobaRibbonEdgeRouteRole", route.route_role)
        button.setProperty("mobaRibbonEdgeRouteToolbarObject", route.toolbar_object)
        button.setProperty("mobaRibbonEdgeRouteSpacerObject", route.spacer_object)
        button.setProperty(route.action_key_property, action_key)
        button.setProperty(route.action_label_property, action_label)
        button.setProperty(route.action_object_property, action_object)
        button.setProperty(route.icon_key_property, icon_key)
        button.setProperty("mobaRibbonEdgeRouteHandler", handler)
        button.setProperty(route.action_keys_property, [route.xserver_action_key, route.exit_action_key])
        button.setProperty("mobaRibbonEdgeRouteRenderSource", route.render_source)
        if action_key == route.xserver_action_key:
            button.setProperty("mobaRibbonEdgeRouteDialogTitle", route.xserver_dialog_title)
            button.setProperty("mobaRibbonEdgeRouteDialogDetail", route.xserver_dialog_detail)

    def build_moba_ribbon_buttons(self) -> list[QToolButton]:
        slots: dict[str, Callable[..., object]] = {
            "session": self.create_profile,
            "servers": self.show_moba_servers_status,
            "tools": self.show_moba_tools_status,
            "games": self.show_moba_games_status,
            "sessions": lambda _checked=False: self.connect_selected(False),
            "view": self.cycle_design_preset,
            "split": lambda _checked=False: self.add_split("horizontal"),
            "multiexec": self.show_moba_multiexec_status,
            "tunneling": self.show_moba_tunneling_status,
            "packages": self.show_moba_packages_dialog,
            "settings": self.show_moba_settings_status,
            "help": self.show_moba_help_dialog,
        }
        self.moba_ribbon_callbacks = slots
        tooltips = gui_design_moba_ribbon_tooltips()
        menus: dict[str, tuple[str, list[tuple[str, str, Callable[[], None]]]]] = {
            "split": (
                "mobaSplitMenu",
                [
                    ("Open one terminal", "Open a single local terminal in a new tab", self.open_local_terminal_tab),
                    ("Split side by side", "Add a pane and arrange terminals side by side", lambda: self.add_split("horizontal")),
                    ("Split top and bottom", "Add a pane and stack the terminals", lambda: self.add_split("vertical")),
                    ("Open a 2 × 2 terminal grid", "Open four independent local shells in a new tab", lambda: self.open_terminal_grid(quad=True)),
                ],
            ),
            "view": (
                "mobaViewMenu",
                [
                    ("Toggle sidebar", "Collapse or restore the left sidebar", self.toggle_moba_session_panel),
                    ("Saved sessions", "Switch the sidebar to your saved sessions", self.show_moba_sessions_rail),
                    ("Connected files", "Show the SFTP browser for the active SSH session", self.show_moba_sftp_rail),
                ],
            ),
        }
        buttons: list[QToolButton] = []
        for action in gui_design_moba_ribbon_actions():
            button = self.toolbar_button(action.label, "SP_FileIcon", tooltips[action.icon_key])
            button.setObjectName("mobaRibbonButton")
            button.setProperty("mobaIconKey", action.icon_key)
            button.setProperty("mobaRibbonHandlerKey", action.icon_key)
            button.setIcon(self.moba_ribbon_icon(action.icon_key, action.color))
            self.apply_moba_ribbon_action_geometry(button, action.icon_key)
            button.clicked.connect(
                lambda _checked=False, action_key=action.icon_key: self.run_moba_ribbon_action(
                    action_key
                )
            )
            if action.icon_key in menus:
                name, entries = menus[action.icon_key]
                menu = QMenu(button)
                menu.setObjectName(name)
                menu.setToolTipsVisible(True)
                for label, tooltip, handler in entries:
                    item = _required_gui_value(menu.addAction(label), "Moba ribbon menu action")
                    item.setToolTip(tooltip)
                    item.triggered.connect(
                        lambda _checked=False, handler=handler: self.run_operator_action(handler)
                    )
                button.setMenu(menu)
                button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
            buttons.append(button)
        return buttons

    def run_moba_ribbon_action(self, action_key: str) -> None:
        callback = self.moba_ribbon_callbacks.get(action_key)
        if callback is None:
            raise RuntimeError(f"missing Moba ribbon callback: {action_key}")
        self.run_operator_action(callback)

    def configure_toolbar_copy_for_design(self, preset: GuiDesignPreset) -> None:
        actions = gui_design_toolbar_actions(preset.id)
        action_keys = [key for key, _label, _tooltip in actions]
        expected_keys = set(self.product_toolbar_button_by_key)
        if len(action_keys) != len(set(action_keys)):
            raise RuntimeError(f"duplicate toolbar action keys for {preset.id}: {action_keys}")
        if set(action_keys) != expected_keys:
            missing = sorted(expected_keys - set(action_keys))
            extra = sorted(set(action_keys) - expected_keys)
            raise RuntimeError(
                f"toolbar action contract mismatch for {preset.id}: missing={missing}, extra={extra}"
            )
        securecrt_toolbar_actions = {
            action.key: action for action in gui_design_securecrt_top_chrome().toolbar_actions
        }
        mremoteng_toolbar_actions = {
            action.key: action for action in gui_design_mremoteng_top_chrome().toolbar_actions
        }
        remmina_transfer_route = (
            gui_design_remmina_sftp_transfer_route() if preset.id == "remmina" else None
        )
        for key, label, tooltip in actions:
            button = self.product_toolbar_button_by_key[key]
            button.setText(label)
            button.setToolTip(tooltip)
            button.setProperty("productToolbarKey", key)
            button.setProperty("productToolbarLabel", label)
            button.setProperty("productToolbarTooltip", tooltip)
            button.setProperty("productChromePreset", preset.id)
            securecrt_action = (
                securecrt_toolbar_actions.get(key) if preset.id == "securecrt" else None
            )
            mremoteng_action = (
                mremoteng_toolbar_actions.get(key) if preset.id == "mremoteng" else None
            )
            product_icon_key = (
                securecrt_action.icon_key
                if securecrt_action is not None
                else mremoteng_action.icon_key
                if mremoteng_action is not None
                else ""
            )
            if not product_icon_key:
                product_icon_key = {
                    "refresh": "refresh-tree",
                    "new": "new-session",
                    "import": "import-session",
                    "edit": "properties",
                    "remove": "delete",
                    "connect": "connect",
                    "files": "sftp",
                    "queue": "transfer",
                    "dry-run": "command",
                    "doctor": "tools",
                    "split-h": "tile-h",
                    "split-v": "tile-v",
                }.get(key, key)
            if preset.id in PRODUCT_REFERENCE_TAB_PRESET_IDS:
                self.product_toolbar_button_by_key[key].setIcon(
                    self.product_toolbar_icon(
                        preset.id,
                        product_icon_key or key,
                        size=max(14, min(18, preset.toolbar_icon_size)),
                    )
                )
            else:
                standard_icon_name = str(button.property("standardIconName") or "SP_FileIcon")
                button.setIcon(
                    standard_style_icon(cast(QWidget, self), self.standard_icon(standard_icon_name))
                )
            button.setProperty(
                "secureCrtTopToolbarKey", securecrt_action.key if securecrt_action else ""
            )
            button.setProperty(
                "secureCrtTopToolbarLabel", securecrt_action.label if securecrt_action else ""
            )
            button.setProperty(
                "secureCrtTopToolbarIconKey",
                securecrt_action.icon_key if securecrt_action else "",
            )
            button.setProperty(
                "secureCrtTopToolbarStaticX",
                securecrt_action.static_x if securecrt_action else 0,
            )
            button.setProperty(
                "secureCrtTopToolbarStaticWidth",
                securecrt_action.static_width if securecrt_action else 0,
            )
            button.setProperty(
                "mRemoteNgTopToolbarKey", mremoteng_action.key if mremoteng_action else ""
            )
            button.setProperty(
                "mRemoteNgTopToolbarLabel", mremoteng_action.label if mremoteng_action else ""
            )
            button.setProperty(
                "mRemoteNgTopToolbarIconKey",
                mremoteng_action.icon_key if mremoteng_action else "",
            )
            button.setProperty(
                "mRemoteNgTopToolbarStaticX",
                mremoteng_action.static_x if mremoteng_action else 0,
            )
            button.setProperty(
                "mRemoteNgTopToolbarStaticWidth",
                mremoteng_action.static_width if mremoteng_action else 0,
            )
            active_remmina_route = (
                remmina_transfer_route
                if remmina_transfer_route is not None
                and key == remmina_transfer_route.toolbar_action_key
                else None
            )
            is_remmina_transfer = active_remmina_route is not None
            button.setProperty(
                "remminaSftpTransferRouteKey",
                active_remmina_route.key if active_remmina_route is not None else "",
            )
            button.setProperty(
                "remminaSftpTransferRouteRole",
                active_remmina_route.route_role
                if active_remmina_route is not None
                else "",
            )
            button.setProperty(
                "remminaSftpTransferRouteToolbarActionKey",
                active_remmina_route.toolbar_action_key
                if active_remmina_route is not None
                else "",
            )
            button.setProperty(
                "remminaSftpTransferRouteToolbarActionLabel",
                active_remmina_route.toolbar_action_label
                if active_remmina_route is not None
                else "",
            )
            button.setProperty(
                "remminaSftpTransferRouteToolbarActionObject",
                active_remmina_route.toolbar_action_object
                if active_remmina_route is not None
                else "",
            )
            button.setProperty(
                "remminaSftpTransferRouteSelectedProfileKey",
                active_remmina_route.selected_profile_key
                if active_remmina_route is not None
                else "",
            )
            button.setProperty(
                "remminaSftpTransferRouteSelectedProfile",
                active_remmina_route.selected_profile_name
                if active_remmina_route is not None
                else "",
            )
            button.setProperty(
                "remminaSftpTransferRouteProtocol",
                active_remmina_route.selected_profile_protocol
                if active_remmina_route is not None
                else "",
            )
            button.setProperty(
                "remminaSftpTransferRouteStatus",
                active_remmina_route.selected_profile_status
                if active_remmina_route is not None
                else "",
            )
            button.setProperty(
                "remminaSftpTransferRouteActiveTab",
                active_remmina_route.active_tab_label
                if active_remmina_route is not None
                else "",
            )
            button.setProperty(
                "remminaSftpTransferRoutePath",
                active_remmina_route.remote_path
                if active_remmina_route is not None
                else "",
            )
            button.setProperty(
                "remminaSftpTransferRouteQueueState",
                active_remmina_route.transfer_status
                if active_remmina_route is not None
                else "",
            )
            button.setProperty(
                "remminaSftpTransferRouteQueueLabel",
                active_remmina_route.transfer_queue_label
                if active_remmina_route is not None
                else "",
            )
            button.setProperty(
                "remminaSftpTransferRouteRenderSource",
                active_remmina_route.render_source
                if active_remmina_route is not None
                else "",
            )
            if remmina_transfer_route is not None:
                button.setProperty(
                    remmina_transfer_route.toolbar_active_property,
                    "true" if is_remmina_transfer else "false",
                )
                if is_remmina_transfer:
                    self.apply_remmina_sftp_transfer_action_route_properties(button, remmina_transfer_route)
            if preset.id in PRODUCT_REFERENCE_TAB_PRESET_IDS:
                # The static preview geometry reserves room for labels,
                # while the live product chrome is intentionally
                # icon-only.  Do not let those preview widths recreate the
                # oversized generic ribbon in the real window.
                button.setMinimumWidth(
                    28 if preset.id in {"securecrt", "mremoteng"} else 30
                )
            else:
                button.setMinimumWidth(
                    securecrt_action.static_width
                    if securecrt_action
                    else mremoteng_action.static_width
                    if mremoteng_action
                    else 0
                )
            button.setEnabled(True)
            if preset.id in PRODUCT_REFERENCE_TAB_PRESET_IDS:
                button_style = _widget_style(button)
                button_style.unpolish(button)
                button_style.polish(button)
                button.update()

    def refresh_moba_recording_ribbon(self) -> None:
        is_moba = self.main_toolbar.property("productChromePreset") == "mobaxterm"
        pane = self.active_terminal_pane() if is_moba else None
        recording = bool(pane and pane.macro_capture_state and pane.macro_capture_state.active)
        for widget in (*self.moba_ribbon_buttons, self.moba_x_server_button, self.moba_exit_button):
            self.set_toolbar_widget_visible(widget, is_moba and not recording)
        self.set_toolbar_widget_visible(self.moba_toolbar_spacer, is_moba)
        self.set_toolbar_widget_visible(self.moba_recording_label, recording)
        self.set_toolbar_widget_visible(self.moba_recording_stop, recording)

    def configure_toolbar_for_design(self, preset: GuiDesignPreset, is_moba: bool, icon_size: int) -> None:
        icon = QSize(icon_size, icon_size)
        is_securecrt = preset.id == "securecrt"
        is_mremoteng = preset.id == "mremoteng"
        is_product_reference = preset.id in PRODUCT_REFERENCE_TAB_PRESET_IDS
        window = cast(QMainWindow, self)
        compact = preset.id != "native" and not window.property("guiPreviewSamples")
        for action in self.layout_toolbar.actions():
            if action.isSeparator():
                action.setVisible(not compact)
        if compact:
            window.removeToolBarBreak(self.layout_toolbar)
        elif not window.toolBarBreak(self.layout_toolbar):
            window.insertToolBarBreak(self.layout_toolbar)
        self.set_toolbar_widget_visible(self.strip_spacer, compact and not is_moba)
        self.set_toolbar_widget_visible(self.workspace_menu_button, compact and not is_moba)
        for component in (self.client_title, self.title_spacer, self.remmina_new, self.remmina_search):
            self.set_toolbar_widget_visible(component, compact and preset.id == "remmina")
        for extra in (self.connect_caption, self.connect_go):
            self.set_toolbar_widget_visible(extra, compact and is_mremoteng)
        for button in (self.vault_button, self.sftp_button, self.local_button):
            self.set_toolbar_widget_visible(button, compact and preset.id == "termius")
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.local_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.main_toolbar.setProperty("productChromePreset", preset.id)
        self.layout_toolbar.setProperty("productChromePreset", preset.id)
        self.layout_toolbar.setMinimumHeight(0)
        self.layout_toolbar.setMaximumHeight(16777215)
        self.view_label.setMaximumWidth(42 if compact and is_moba else 16777215)
        self.design_select.setMinimumWidth(150)
        self.design_select.setMaximumWidth(180)
        for widget in (self.layout_label, self.layout_select, self.design_select, self.search_input):
            self.set_toolbar_widget_visible(widget, not compact or widget is self.design_select)
            widget.setMinimumHeight(0)
            widget.setMaximumHeight(16777215)
        self.main_toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        for button in self.main_toolbar_buttons + self.layout_toolbar_buttons:
            button.setProperty("productChromePreset", preset.id)
            button.setIconSize(icon)
            button.setToolButtonStyle(
                Qt.ToolButtonStyle.ToolButtonTextUnderIcon
                if button in self.main_toolbar_buttons
                else Qt.ToolButtonStyle.ToolButtonTextBesideIcon
            )
            button.setMinimumSize(QSize(0, 0))
            button.setMaximumSize(QSize(16777215, 16777215))
            self.set_toolbar_widget_visible(
                button,
                not is_moba and (not compact or button in self.main_toolbar_buttons),
            )
        for button in self.layout_toolbar_buttons:
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            minimum_width = 116 if button is self.remove_layout_button else 72
            button.setMinimumSize(QSize(minimum_width, 44))
            maximum_width = 120 if button is self.remove_layout_button else 96
            button.setMaximumSize(QSize(maximum_width, 52))
        self.find_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.find_button.setMinimumSize(QSize(58, 0))
        self.find_button.setMaximumSize(QSize(78, 44))
        for view_widget in (self.view_label, self.design_select):
            self.set_toolbar_widget_visible(view_widget, True)
        for search_widget in (self.search_input, self.find_button):
            self.set_toolbar_widget_visible(search_widget, not is_moba)

        self.refresh_moba_recording_ribbon()
        for securecrt_widget in (
            self.securecrt_host_input,
            self.securecrt_keyword_input,
        ):
            self.set_toolbar_widget_visible(securecrt_widget, preset.id == "securecrt")
        for mremoteng_widget in (
            self.mremoteng_connect_input,
            self.mremoteng_protocol_label,
        ):
            self.set_toolbar_widget_visible(mremoteng_widget, preset.id == "mremoteng")
        self.securecrt_host_shortcut.setEnabled(is_securecrt)
        self.securecrt_keyword_shortcut.setEnabled(is_securecrt)
        if is_moba:
            top_stack = gui_design_moba_top_stack_geometry()
            self.main_toolbar.setMinimumHeight(top_stack.ribbon_height)
            self.main_toolbar.setMaximumHeight(top_stack.ribbon_height)
            self.main_toolbar.setProperty("mobaTopStackRibbonY", top_stack.ribbon_y)
            self.main_toolbar.setProperty("mobaTopStackRibbonHeight", top_stack.ribbon_height)
            for button in self.moba_ribbon_buttons:
                button.setIconSize(icon)
                button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
                width = int(button.property("mobaRibbonStaticWidth") or 58)
                button.setMinimumSize(QSize(width, top_stack.ribbon_height))
                button.setMaximumSize(
                    QSize(width + 8, top_stack.ribbon_height)
                )
            for button in [self.moba_x_server_button, self.moba_exit_button]:
                button.setIconSize(icon)
                button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
                width = int(button.property("mobaRibbonStaticWidth") or 58)
                button.setMinimumSize(QSize(width, top_stack.ribbon_height))
                button.setMaximumSize(
                    QSize(width + 8, top_stack.ribbon_height)
                )
        elif is_securecrt:
            self.main_toolbar.setMinimumHeight(gui_design_securecrt_top_chrome().toolbar_height)
            self.main_toolbar.setMaximumHeight(gui_design_securecrt_top_chrome().toolbar_height)
            for button in self.main_toolbar_buttons:
                button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
                button.setMinimumSize(QSize(28, 28))
                button.setMaximumSize(QSize(34, 32))
            self.securecrt_host_input.setMinimumSize(QSize(142, 24))
            self.securecrt_host_input.setMaximumSize(QSize(166, 26))
            self.securecrt_keyword_input.setMinimumSize(QSize(130, 24))
            self.securecrt_keyword_input.setMaximumSize(QSize(154, 26))
        elif is_mremoteng:
            self.main_toolbar.setMinimumHeight(gui_design_mremoteng_top_chrome().toolbar_height)
            self.main_toolbar.setMaximumHeight(gui_design_mremoteng_top_chrome().toolbar_height)
            for button in self.main_toolbar_buttons:
                button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
                button.setMinimumSize(QSize(28, 26))
                button.setMaximumSize(QSize(34, 30))
            self.mremoteng_connect_input.setMinimumSize(QSize(110, 24))
            self.mremoteng_connect_input.setMaximumSize(QSize(132, 26))
            self.mremoteng_protocol_label.setMinimumSize(QSize(28, 22))
            self.mremoteng_protocol_label.setMaximumSize(QSize(42, 24))
        else:
            self.main_toolbar.setMinimumHeight(0)
            self.main_toolbar.setMaximumHeight(16777215)
            for button in self.main_toolbar_buttons:
                # Give the native editor enough room for the label and
                # icon.  The responsive pass below may switch to
                # icon-only mode when the window genuinely cannot fit;
                # it must never leave a text-under-icon button with an
                # arbitrary 72px cap that paints ``Re...``/``Co...``.
                button.setMinimumSize(QSize(76, 46))
                button.setMaximumSize(QSize(124, 58))
        self.configure_responsive_layout_toolbar()
        if is_moba:
            # MobaXterm's large ribbon owns the product actions; retain a
            # small, stable utility row for the shared style selector.
            self.layout_toolbar.setMinimumHeight(30)
            self.layout_toolbar.setMaximumHeight(32)
            self.layout_toolbar.setIconSize(QSize(14, 14))
            for moba_layout_widget in (self.layout_label, self.layout_select):
                self.set_toolbar_widget_visible(moba_layout_widget, False)
            for button in self.layout_toolbar_buttons:
                self.set_toolbar_widget_visible(button, False)
            self.set_toolbar_widget_visible(self.view_label, True)
            self.set_toolbar_widget_visible(self.design_select, True)
            self.set_toolbar_widget_visible(self.search_input, False)
            self.set_toolbar_widget_visible(self.find_button, False)
            self.design_select.setMinimumSize(QSize(112, 24))
            self.design_select.setMaximumSize(QSize(150, 26))
        if is_product_reference:
            # SecureCRT, Termius, Remmina and mRemoteNG use a single
            # compact utility strip beneath their product toolbar.  Keep
            # the layout/search widgets registered and reachable for the
            # workspace routes, but do not expose the generic multi-row
            # layout editor chrome that none of the reference products
            # place above their connected document surface.
            self.layout_toolbar.setMinimumHeight(30)
            self.layout_toolbar.setMaximumHeight(32)
            self.layout_toolbar.setIconSize(QSize(min(icon_size, 14), min(icon_size, 14)))
            for reference_layout_widget in (self.layout_label, self.layout_select, self.view_label):
                self.set_toolbar_widget_visible(reference_layout_widget, False)
            for button in self.layout_toolbar_buttons:
                self.set_toolbar_widget_visible(button, False)
            self.set_toolbar_widget_visible(self.design_select, True)
            self.set_toolbar_widget_visible(self.search_input, True)
            self.set_toolbar_widget_visible(self.find_button, True)
            self.design_select.setMinimumSize(QSize(108, 24))
            self.design_select.setMaximumSize(QSize(132, 26))
            self.search_input.setMinimumSize(QSize(138, 24))
            self.search_input.setMaximumSize(QSize(210, 26))
            self.find_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            self.find_button.setMinimumSize(QSize(26, 24))
            self.find_button.setMaximumSize(QSize(30, 26))
            if preset.id in {"remmina", "termius"}:
                self.main_toolbar.setMinimumHeight(32)
                self.main_toolbar.setMaximumHeight(34)
                self.main_toolbar.setIconSize(QSize(16, 16))
            self.search_input.setPlaceholderText(
                {
                    "securecrt": "Find session",
                    "termius": "Search hosts",
                    "remmina": "Quick connect",
                    "mremoteng": "Filter connections",
                }.get(preset.id, "Search") if cast(QWidget, self).property("guiPreviewSamples")
                else "Search active terminal or log"
            )
        if preset.id == "termius":
            # Termius presents its connected navigation (hamburger,
            # Vaults and SFTP) inside the document surface rather than a
            # second desktop-style action ribbon.  Keep the registered
            # product actions visible as a compact icon-only strip so
            # keyboard/mouse routes and the 1024px interaction contract
            # remain reachable, while the native SFTP header owns the
            # dominant connected chrome.
            for button in self.main_toolbar_buttons:
                self.set_toolbar_widget_visible(button, True)
                button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
                button.setMinimumSize(QSize(26, 24))
                button.setMaximumSize(QSize(30, 26))
            self.main_toolbar.setMinimumHeight(30)
            self.main_toolbar.setMaximumHeight(32)
            self.main_toolbar.setIconSize(QSize(14, 14))
            main_toolbar_style = _widget_style(self.main_toolbar)
            main_toolbar_style.unpolish(self.main_toolbar)
            main_toolbar_style.polish(self.main_toolbar)
        if compact:
            self.configure_desktop_strip(preset.id)

    def configure_desktop_strip(self, preset_id: str) -> None:
        """Share the top row with the persistent preset picker and terminal finder."""
        moba = preset_id == "mobaxterm"
        height = {"mobaxterm": 54, "termius": 44, "remmina": 40}.get(preset_id, 32)
        self.main_toolbar.setFixedHeight(height)
        self.layout_toolbar.setFixedHeight(height)
        self.set_toolbar_widget_visible(self.view_label, moba)
        self.design_select.setFixedSize(132, 24)
        self.search_input.setMaximumWidth(144)
        self.search_input.setMinimumWidth(82)
        self.update_document_search()
        if moba:
            self.set_toolbar_widget_visible(self.search_input, False)
            self.set_toolbar_widget_visible(self.find_button, False)
            window_width = cast(QMainWindow, self).width()
            buttons = (*self.moba_ribbon_buttons, self.moba_x_server_button, self.moba_exit_button)
            base_width = min(66, max(48, (window_width - 254) // len(buttons)))
            widths = [
                max(base_width, min(68, button.fontMetrics().horizontalAdvance(button.text()) + 10))
                for button in buttons
            ]
            # Some platform fonts have substantially wider fallback metrics.
            # Keep the picker reachable even if the ribbon has to use icons.
            scale = min(1.0, (window_width - 230) / sum(widths))
            for button, width in zip(buttons, widths, strict=True):
                button.setToolButtonStyle(
                    Qt.ToolButtonStyle.ToolButtonIconOnly if window_width < 960
                    else Qt.ToolButtonStyle.ToolButtonTextUnderIcon
                )
                button.setFixedSize(max(34, int(width * scale)), 50)
                button.setIconSize(QSize(26, 26))
            # Reserve the preset selector and toolbar margins, then align
            # X server and Exit against the far end of the remaining space.
            available = window_width - 242 - sum(button.width() for button in buttons)
            self.moba_toolbar_spacer.setMinimumWidth(max(0, available))
            return
        # Keep both SecureCRT input fields and the preset picker out of
        # Qt's overflow menu. The workspace menu still lists every command.
        narrow = cast(QMainWindow, self).width() < 940
        for key, button in self.product_toolbar_button_by_key.items():
            visible = (
                preset_id == "securecrt" and (not narrow or key in {"new", "edit", "connect", "files"})
            ) or (preset_id == "remmina" and key in {"import", "refresh"})
            self.set_toolbar_widget_visible(button, visible)
            button.setFixedSize(24, 26)
            button.setIconSize(QSize(16, 16))
        self.mremoteng_connect_input.setFixedSize(230, 23)
        self.mremoteng_connect_input.setPlaceholderText("Connection name or server")
        self.connect_go.setFixedSize(24, 24)
        self.connect_go.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)

    def configure_responsive_layout_toolbar(self) -> None:
        """Keep every layout/search control directly reachable at the 1024px boundary."""

        window = cast(QWidget, self)
        compact = window.width() <= 1100
        is_moba = self.current_design_is_moba()
        is_product_reference = self.current_design_id() in PRODUCT_REFERENCE_TAB_PRESET_IDS

        if is_product_reference:
            # The reference products use a compact, icon-led toolbar.  Do
            # not switch back to Qt's text-under-icon mode merely because
            # the window is wide enough: that produces a generic ribbon
            # instead of SecureCRT/mRemoteNG/Remmina chrome.  Text remains
            # available through the tooltip and accessibility name.
            product_id = self.current_design_id()
            button_width = 28 if product_id in {"securecrt", "mremoteng"} else 30
            button_height = 28 if product_id == "securecrt" else 26
            self.main_toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            for button in self.main_toolbar_buttons:
                button.setAccessibleName(button.text())
                button.setAccessibleDescription(button.toolTip())
                button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
                button.setMinimumSize(QSize(button_width, button_height))
                button.setMaximumSize(QSize(button_width + 6, button_height + 4))
            if product_id == "securecrt":
                self.main_toolbar.setMinimumHeight(gui_design_securecrt_top_chrome().toolbar_height)
                self.main_toolbar.setMaximumHeight(gui_design_securecrt_top_chrome().toolbar_height)
            elif product_id == "mremoteng":
                self.main_toolbar.setMinimumHeight(gui_design_mremoteng_top_chrome().toolbar_height)
                self.main_toolbar.setMaximumHeight(gui_design_mremoteng_top_chrome().toolbar_height)
            else:
                self.main_toolbar.setMinimumHeight(32)
                self.main_toolbar.setMaximumHeight(34)
            self.layout_select.setMinimumWidth(112 if compact else 150)
            self.layout_select.setMaximumWidth(132 if compact else 190)
            self.design_select.setMinimumWidth(108 if compact else 118)
            self.design_select.setMaximumWidth(132 if compact else 150)
            self.search_input.setMinimumWidth(138 if compact else 164)
            self.search_input.setMaximumWidth(210 if compact else 250)
            self.search_input.setSizePolicy(
                QSizePolicy.Policy.Expanding,
                QSizePolicy.Policy.Preferred,
            )
            self.find_button.setAccessibleName(self.find_button.text())
            self.find_button.setAccessibleDescription(self.find_button.toolTip())
            self.find_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            self.find_button.setMinimumSize(QSize(30, 24))
            self.find_button.setMaximumSize(QSize(34, 30))
            # Reapply the compact product utility strip on every resize.
            # Qt can otherwise restore the generic layout controls after
            # a preset transition and squeeze the product search surface.
            for widget in (self.layout_label, self.layout_select, self.view_label):
                self.set_toolbar_widget_visible(widget, False)
            for button in self.layout_toolbar_buttons:
                self.set_toolbar_widget_visible(button, False)
            self.set_toolbar_widget_visible(self.design_select, True)
            self.set_toolbar_widget_visible(self.search_input, True)
            self.set_toolbar_widget_visible(self.find_button, True)
            self.layout_toolbar.setMinimumHeight(30)
            self.layout_toolbar.setMaximumHeight(32)
            self.layout_toolbar.setIconSize(QSize(14, 14))
            self.design_select.setMinimumSize(QSize(108, 24))
            self.design_select.setMaximumSize(QSize(132, 26))
            self.search_input.setMinimumSize(QSize(138, 24))
            self.search_input.setMaximumSize(QSize(210, 26))
            if not window.property("guiPreviewSamples"):
                self.configure_desktop_strip(product_id)
            return

        # A text-under-icon QToolButton needs substantially more width than
        # its icon.  Keeping that paint mode while squeezing twelve product
        # actions into a 1024px toolbar made the rectangles fit while the
        # actual labels were clipped.  Measure the real preferred widths and
        # only paint labels when all of them fit; compact mode retains the
        # full text as the accessible name and tooltip.
        # Qt can briefly stack controls for both the old and new pane
        # widths. Switch both Native rows to icons before that reflow.
        short_native = _short_native_window(window)
        if not is_moba:
            preferred_widths: list[int] = []
            for button in self.main_toolbar_buttons:
                button.setAccessibleName(button.text())
                button.setAccessibleDescription(button.toolTip())
                button.setToolButtonStyle(
                    Qt.ToolButtonStyle.ToolButtonTextUnderIcon
                )
                button.setMinimumWidth(0)
                button.setMaximumWidth(16777215)
                text_width = button.fontMetrics().horizontalAdvance(button.text())
                icon_width = button.iconSize().width()
                preferred_widths.append(
                    max(
                        button.sizeHint().width(),
                        text_width + 18,
                        icon_width + 22,
                        76,
                    )
                )
            toolbar_layout = _required_gui_value(
                self.main_toolbar.layout(),
                "main toolbar layout",
            )
            margins = toolbar_layout.contentsMargins()
            toolbar_margins = (margins.left(), margins.right())
            toolbar_spacing = max(0, toolbar_layout.spacing())
            # The toolbar's geometry may still belong to the preceding
            # layout while the window is being shown or resized.
            toolbar_width = window.contentsRect().width()
            available_toolbar_width = max(
                0,
                toolbar_width - toolbar_margins[0] - toolbar_margins[1],
            )
            preferred_toolbar_width = (
                sum(preferred_widths)
                + toolbar_spacing * max(0, len(preferred_widths) - 1)
                + 24
            )
            labels_fit = not short_native and available_toolbar_width >= preferred_toolbar_width
            self.main_toolbar.setToolButtonStyle(
                Qt.ToolButtonStyle.ToolButtonTextUnderIcon
                if labels_fit
                else Qt.ToolButtonStyle.ToolButtonIconOnly
            )
            for button, preferred_width in zip(
                self.main_toolbar_buttons,
                preferred_widths,
                strict=True,
            ):
                minimum_height, maximum_height = (28, 32) if short_native else (46, 58)
                if labels_fit:
                    button.setToolButtonStyle(
                        Qt.ToolButtonStyle.ToolButtonTextUnderIcon
                    )
                    button.setMinimumSize(
                        QSize(preferred_width, minimum_height)
                    )
                    button.setMaximumSize(
                        QSize(preferred_width, maximum_height)
                    )
                    button.setProperty("productToolbarLabelsVisible", True)
                else:
                    button.setToolButtonStyle(
                        Qt.ToolButtonStyle.ToolButtonIconOnly
                    )
                    button.setMinimumSize(QSize(44, minimum_height))
                    button.setMaximumSize(QSize(72, maximum_height))
                    button.setProperty("productToolbarLabelsVisible", False)
                button.setToolTip(button.toolTip() or button.text())

        self.layout_select.setMinimumWidth(112 if compact else 150)
        self.layout_select.setMaximumWidth(132 if compact else 190)
        self.design_select.setMinimumWidth(112 if compact else 150)
        self.design_select.setMaximumWidth(132 if compact else 180)
        self.search_input.setMinimumWidth(132 if compact else 160)
        self.search_input.setMaximumWidth(220 if compact else 280)
        if not is_moba:
            # Give the controls priority over their labels in narrow windows.
            show_labels = window.width() >= 820
            for label in (self.layout_label, self.view_label):
                self.set_toolbar_widget_visible(label, show_labels)
            if not show_labels:
                self.search_input.setMaximumWidth(160)
        self.search_input.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            # Keep Qt from stretching the search field when the preset
            # changes the space available in the toolbar.
            QSizePolicy.Policy.Fixed,
        )
        compact_auxiliary_labels = short_native or window.width() < 1280
        auxiliary_minimum_height, auxiliary_maximum_height = (28, 32) if short_native else (44, 52)
        for button in self.layout_toolbar_buttons:
            button.setAccessibleName(button.text())
            button.setAccessibleDescription(button.toolTip())
            if compact_auxiliary_labels:
                button.setToolButtonStyle(
                    Qt.ToolButtonStyle.ToolButtonIconOnly
                )
                minimum_width = 44
                maximum_width = 52
            else:
                button.setToolButtonStyle(
                    Qt.ToolButtonStyle.ToolButtonTextUnderIcon
                )
                button.setMinimumWidth(0)
                button.setMaximumWidth(16777215)
                minimum_width = button.sizeHint().width()
                maximum_width = minimum_width
            button.setMinimumSize(QSize(minimum_width, auxiliary_minimum_height))
            button.setMaximumSize(QSize(maximum_width, auxiliary_maximum_height))
        self.find_button.setAccessibleName(self.find_button.text())
        self.find_button.setAccessibleDescription(self.find_button.toolTip())
        if compact_auxiliary_labels:
            self.find_button.setToolButtonStyle(
                Qt.ToolButtonStyle.ToolButtonIconOnly
            )
            self.find_button.setMinimumSize(QSize(44, 0))
            self.find_button.setMaximumSize(QSize(52, 32 if short_native else 44))
        else:
            self.find_button.setToolButtonStyle(
                Qt.ToolButtonStyle.ToolButtonTextBesideIcon
            )
            self.find_button.setMinimumWidth(0)
            self.find_button.setMaximumWidth(16777215)
            preferred_find_width = self.find_button.sizeHint().width()
            self.find_button.setMinimumSize(QSize(preferred_find_width, 0))
            self.find_button.setMaximumSize(QSize(preferred_find_width, 44))
        if is_moba and not window.property("guiPreviewSamples"):
            self.configure_desktop_strip("mobaxterm")
