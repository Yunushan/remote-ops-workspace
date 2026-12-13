"""Termius-inspired vault backed by the same saved profiles as the session tree."""

from __future__ import annotations

from collections import Counter
from math import ceil
from typing import TYPE_CHECKING

from PyQt6.QtCore import QModelIndex, QPoint, QRect, QSignalBlocker, QSize, Qt
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QKeySequence,
    QPainter,
    QPen,
    QResizeEvent,
    QShortcut,
)
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from .gui_desktop_icons import desktop_icon
from .gui_values import _required_gui_value

if TYPE_CHECKING:
    from .gui_home import WindowHome

HOST_DATA_ROLE = int(Qt.ItemDataRole.UserRole) + 43
_CARD_HEIGHT = 76
_PALETTE = {
    "folder": ("#373d60", "#adb7ff"),
    "desktop": ("#293e5e", "#82baff"),
    "terminal": ("#224444", "#7fd8c7"),
}


class _CardDelegate(QStyledItemDelegate):
    """Paint only visible cards. Saved labels are plain, elided text."""

    def __init__(self, parent: QListWidget) -> None:
        super().__init__(parent)
        self.icons = {key: desktop_icon(key, fg) for key, (_, fg) in _PALETTE.items()}
        self.cards = parent

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:  # noqa: N802
        return self.cards.gridSize()

    def paint(self, painter: QPainter | None, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        if painter is None:
            return
        subtitle, symbol = index.data(Qt.ItemDataRole.UserRole)
        rect = option.rect.adjusted(0, 0, -12, -12)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("#8b96fc" if selected else "#303347")))
        painter.setBrush(QColor("#313651" if selected or hover else "#212436"))
        painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 10, 10)
        tile = QRect(rect.left() + 14, rect.top() + 13, 38, 38)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(_PALETTE[symbol][0]))
        painter.drawRoundedRect(tile, 9, 9)
        self.icons[symbol].paint(painter, tile.adjusted(7, 7, -7, -7))
        for value, y, size, color in (
            (index.data(), 11, 14, "#eff0f9"), (subtitle, 32, 12, "#afb3c8"),
        ):
            font = QFont(option.font)
            font.setPixelSize(size)
            font.setBold(y == 11)
            painter.setFont(font)
            painter.setPen(QColor(color))
            text_rect = QRect(rect.left() + 65, rect.top() + y, max(0, rect.width() - 78), 20)
            text = QFontMetrics(font).elidedText(value, Qt.TextElideMode.ElideRight, text_rect.width())
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
        painter.restore()


class _CardList(QListWidget):
    """A responsive grid inside the vault's single scrolling document."""

    def __init__(self, title: str) -> None:
        super().__init__()
        self.setObjectName("vault" + title)
        self.setAccessibleName(title)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setMovement(QListView.Movement.Static)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setMouseTracking(True)
        self.setItemDelegate(_CardDelegate(self))
        self.setUniformItemSizes(True)

    def resizeEvent(self, event: QResizeEvent | None) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.reflow()

    def reflow(self) -> None:
        width = max(1, self.width() - 1)
        columns = max(1, width // 238)
        cell = QSize(width // columns, _CARD_HEIGHT)
        if cell != self.gridSize():
            self.setGridSize(cell)
        self.setFixedHeight(ceil(self.count() / columns) * _CARD_HEIGHT)

    def add_card(self, title: str, subtitle: str, symbol: str) -> QListWidgetItem:
        card = QListWidgetItem(title)
        card.setData(Qt.ItemDataRole.UserRole, (subtitle, symbol))
        card.setData(Qt.ItemDataRole.AccessibleDescriptionRole, subtitle)
        self.addItem(card)
        return card


class HostCatalog(QFrame):
    def __init__(self, owner: WindowHome) -> None:
        super().__init__()
        self.owner = owner
        self.setObjectName("hostCatalog")
        self.setProperty("fullWidthInventory", True)
        self.group = ""
        self.hosts = _CardList("Hosts")
        self.groups = _CardList("Groups")
        self.search = QLineEdit()
        self.search.setObjectName("homeSearch")
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("Find a host, group or address")
        self.search.addAction(desktop_icon("search"), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setText(owner.termius_host_search.text())
        self.search.textChanged.connect(owner.termius_host_search.setText)
        owner.termius_host_search.textChanged.connect(self.search.setText)
        self.search.returnPressed.connect(self.focus_match)
        shortcut = QShortcut(QKeySequence("Ctrl+K"), self)
        shortcut.activated.connect(self.search.setFocus)
        shortcut.activated.connect(self.search.selectAll)

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        nav = QFrame()
        nav.setObjectName("vaultNavigation")
        nav.setFixedWidth(192)
        rail = QVBoxLayout(nav)
        rail.setContentsMargins(12, 22, 12, 16)
        rail.setSpacing(5)
        title = QLabel("Vault")
        title.setObjectName("vaultTitle")
        rail.addWidget(title)
        for label, icon, callback in (
            ("Hosts", "hosts", self.show_all),
            ("Keychain", "key", owner.show_key_manager_status),
            ("Port Forwarding", "forward", owner.show_moba_tunneling_status),
            ("Macros", "terminal", owner.show_moba_macros_status),
        ):
            button = QPushButton(desktop_icon(icon), label)
            button.setIconSize(QSize(19, 19))
            button.setProperty("currentSection", label == "Hosts")
            button.clicked.connect(callback)
            rail.addWidget(button)
        rail.addStretch()
        refresh = QPushButton(desktop_icon("refresh"), "Refresh hosts")
        refresh.clicked.connect(owner.refresh_profiles)
        rail.addWidget(refresh)
        root.addWidget(nav)

        body = QWidget()
        column = QVBoxLayout(body)
        column.setContentsMargins(28, 24, 22, 0)
        column.setSpacing(16)
        column.addWidget(self.search)
        tools = QHBoxLayout()
        tools.setSpacing(10)
        for label, icon, action in (
            ("NEW HOST", "add", owner.create_profile),
            ("TERMINAL", "terminal", owner.open_local_terminal_tab),
            ("EDIT HOST", "edit", owner.edit_selected_profile),
        ):
            button = QPushButton(desktop_icon(icon, "#e9ebff"), label)
            button.setObjectName("vaultAction")
            button.clicked.connect(action)
            if label == "EDIT HOST":
                self.edit = button
            tools.addWidget(button)
        tools.addStretch()
        column.addLayout(tools)
        scroll = self.scroll_area = QScrollArea()
        scroll.setObjectName("vaultScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        document = QWidget()
        document.setObjectName("vaultDocument")
        cards = QVBoxLayout(document)
        cards.setContentsMargins(0, 0, 0, 8)
        cards.setSpacing(10)
        self.back = QPushButton("‹  All hosts")
        self.back.setObjectName("vaultBack")
        self.back.clicked.connect(self.show_all)
        cards.addWidget(self.back, 0, Qt.AlignmentFlag.AlignLeft)
        self.group_title = QLabel("Groups")
        cards.addWidget(self.group_title)
        cards.addWidget(self.groups)
        self.host_title = QLabel("Hosts")
        self.host_title.setTextFormat(Qt.TextFormat.PlainText)
        cards.addWidget(self.host_title)
        cards.addWidget(self.hosts)
        self.empty = QLabel()
        self.empty.setObjectName("vaultEmpty")
        cards.addWidget(self.empty)
        cards.addStretch()
        scroll.setWidget(document)
        column.addWidget(scroll, 1)
        root.addWidget(body, 1)
        self.groups.itemClicked.connect(self.open_group)
        self.groups.itemActivated.connect(self.open_group)
        self.hosts.currentTextChanged.connect(self.select)
        self.hosts.currentRowChanged.connect(self.reveal_row)
        self.hosts.itemActivated.connect(self.open_host)
        self.hosts.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.hosts.customContextMenuRequested.connect(self.context_menu)
        owner.profile_list.currentItemChanged.connect(self.sync_selection)
        self.reload()

    def reload(self) -> None:
        groups: Counter[str] = Counter()
        self.by_name: dict[str, QListWidgetItem] = {}
        with QSignalBlocker(self.hosts):
            self.hosts.clear()
            self.groups.clear()
            for item in self.owner.iter_profile_tree_items():
                name = item.data(0, Qt.ItemDataRole.UserRole)
                if not name or item.isHidden():
                    continue
                group, protocol, target = item.data(0, HOST_DATA_ROLE)
                if group and group != "default":
                    groups[group] += 1
                if self.group and group != self.group:
                    continue
                symbol = "desktop" if protocol in {"rdp", "vnc"} else (
                    "folder" if protocol in {"sftp", "scp", "ftp"} else "terminal"
                )
                detail = "  ·  ".join(filter(None, (protocol.upper(), target)))
                self.by_name[name] = self.hosts.add_card(name, detail, symbol)
            for group, count in groups.items():
                self.groups.add_card(group, "1 host" if count == 1 else f"{count} hosts", "folder")
        self.group_title.setVisible(bool(groups) and not self.group)
        self.groups.setVisible(bool(groups) and not self.group)
        self.back.setVisible(bool(self.group))
        self.host_title.setText(self.group or "Hosts")
        self.groups.reflow()
        self.hosts.reflow()
        filtered = self.owner.termius_host_search.text() or self.group
        self.empty.setText("No matching hosts" if filtered else "Create a host to get started.")
        self.empty.setVisible(not self.by_name)
        self.sync_selection()

    def sync_selection(self) -> None:
        item = self.by_name.get(self.owner.selected_profile_name() or "")
        self.edit.setEnabled(item is not None)
        with QSignalBlocker(self.hosts):
            self.hosts.setCurrentItem(item)

    def select(self, name: str) -> None:
        if name:
            self.owner.select_profile(name)

    def reveal_row(self, row: int) -> None:
        if row >= 0:
            rect = self.hosts.visualItemRect(self.hosts.item(row))
            self.scroll_area.ensureVisible(0, self.hosts.y() + rect.center().y(), 0, _CARD_HEIGHT // 2)

    def open_group(self, card: QListWidgetItem) -> None:
        self.group = card.text()
        self.search.setFocus()
        self.owner.profile_list.setCurrentItem(None)
        self.reload()

    def show_all(self) -> None:
        self.group = ""
        self.search.clear()
        self.reload()

    def focus_match(self) -> None:
        if self.hosts.count() and self.search.text().strip():
            self.hosts.setCurrentRow(0)
            self.hosts.setFocus()

    def open_host(self, card: QListWidgetItem) -> None:
        self.select(card.text())
        if self.owner.selected_profile_name() == card.text():
            self.owner.connect_selected(False)

    def context_menu(self, point: QPoint) -> None:
        card = self.hosts.itemAt(point)
        if card is None:
            return
        self.select(card.text())
        menu = self.owner.build_profile_context_menu()
        viewport = _required_gui_value(self.hosts.viewport(), "host cards")
        menu.exec(viewport.mapToGlobal(point))
        menu.deleteLater()
