"""Category navigation for the Session Manager's connection editor."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QResizeEvent
from PyQt6.QtWidgets import (
    QBoxLayout,
    QComboBox,
    QFormLayout,
    QLabel,
    QStackedWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)


class SessionOptions(QWidget):
    """Display the same editable profile fields in a tree of option pages."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("sessionOptions")
        self.columns = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self.columns.setContentsMargins(0, 0, 0, 0)
        self.tree = QTreeWidget()
        self.tree.setObjectName("sessionCategories")
        self.tree.setAccessibleName("Category")
        self.tree.setHeaderLabel("Category")
        self.tree.setIndentation(14)
        self.tree.setMaximumWidth(190)
        self.columns.addWidget(self.tree)
        self.compact = QComboBox()
        self.compact.setAccessibleName("Category")
        self.compact.setObjectName("sessionCategoryPicker")
        self.compact.hide()
        self.columns.addWidget(self.compact)
        content = QVBoxLayout()
        self.title = QLabel()
        self.title.setObjectName("sessionCategoryTitle")
        content.addWidget(self.title)
        self.pages = QStackedWidget()
        content.addWidget(self.pages, 1)
        self.columns.addLayout(content, 1)
        self.field_forms: dict[str, QFormLayout] = {}
        self.field_indices: dict[str, int] = {}
        self.categories: list[QTreeWidgetItem] = []

        connection = self._category("Connection", ("name", "protocol", "host", "port", "username", "protocol_defaults"))
        self._category("Authentication", ("identity_file", "credential_ref"), connection)
        self._category("Port Forwarding", ("tunnels",), connection)
        self._category("Advanced", ("options",), connection)
        self._category("Terminal", ("path", "url", "command"))
        self._category("Session", ("group", "tags", "description"))
        self.tree.expandAll()
        self._reveal_category(0)
        self.tree.currentItemChanged.connect(self._choose_category)
        self.compact.currentIndexChanged.connect(self.pages.setCurrentIndex)
        self.pages.currentChanged.connect(self.compact.setCurrentIndex)
        self.pages.currentChanged.connect(self._reveal_category)

    def _category(
        self, title: str, fields: tuple[str, ...], parent: QTreeWidgetItem | None = None,
    ) -> QTreeWidgetItem:
        item = QTreeWidgetItem([title])
        if parent is None:
            self.tree.addTopLevelItem(item)
        else:
            parent.addChild(item)
        page = QWidget()
        page.setAccessibleName(title)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        layout.addLayout(form)
        layout.addStretch()
        index = self.pages.addWidget(page)
        item.setData(0, Qt.ItemDataRole.UserRole, index)
        self.categories.append(item)
        self.compact.addItem(title)
        self.field_forms.update(dict.fromkeys(fields, form))
        self.field_indices.update(dict.fromkeys(fields, index))
        return item

    def _choose_category(self, item: QTreeWidgetItem | None) -> None:
        if item is not None:
            self.pages.setCurrentIndex(item.data(0, Qt.ItemDataRole.UserRole))

    def _reveal_category(self, index: int) -> None:
        # Validation can jump to a field inside a collapsed branch.
        item = self.categories[index]
        self.title.setText(item.text(0))
        self.tree.setCurrentItem(item)
        self.tree.scrollToItem(item)

    def resizeEvent(self, event: QResizeEvent | None) -> None:  # noqa: N802
        super().resizeEvent(event)
        narrow = self.width() < 510
        self.columns.setDirection(QBoxLayout.Direction.TopToBottom if narrow else QBoxLayout.Direction.LeftToRight)
        self.tree.setVisible(not narrow)
        self.compact.setVisible(narrow)
        self.title.setVisible(not narrow)
