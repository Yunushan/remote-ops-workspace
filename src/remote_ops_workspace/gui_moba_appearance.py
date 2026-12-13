"""Window-local light and dark choices on the Moba-style start page."""

from __future__ import annotations

from collections.abc import Callable

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QToolButton, QVBoxLayout, QWidget

from .gui_designs import MOBA_LIGHT_STYLESHEET, get_gui_design_preset


def _swatch(light: bool) -> QIcon:
    """Show the proposed layout without capturing any user sessions."""
    colors = get_gui_design_preset("native" if light else "mobaxterm").colors
    image = QPixmap(360, 188)
    image.setDevicePixelRatio(2)
    image.fill(QColor(colors.pane))
    painter = QPainter(image)
    painter.fillRect(0, 0, 180, 15, QColor(colors.toolbar))
    painter.fillRect(0, 15, 43, 79, QColor(colors.sidebar))
    painter.setPen(QColor(colors.control_border))
    painter.drawRect(0, 0, 179, 93)
    painter.drawLine(43, 15, 43, 93)
    painter.drawLine(0, 15, 179, 15)
    painter.drawLine(43, 20, 180, 20)
    accents = ("#3391ed", "#45ca69", "#fb4943", "#ffce0a", "#896cd9")
    for index in range(14):
        painter.fillRect(5 + index * 11, 5, 5, 5, QColor(accents[index % len(accents)]))
    for index in range(5):
        painter.fillRect(6, 24 + 7 * index, 4, 4, QColor(accents[index]))
        painter.fillRect(13, 25 + 7 * index, 20 - index, 2, QColor(colors.sidebar_muted))
    painter.fillRect(86, 35, 12, 11, QColor(colors.primary))
    painter.fillRect(102, 39, 36, 4, QColor(colors.control_text))
    for x in (73, 116):
        painter.fillRect(x, 55, 35, 8, QColor(colors.control_border))
    painter.fillRect(84, 69, 56, 3, QColor(colors.sidebar_muted))
    painter.end()
    return QIcon(image)


class AppearancePicker(QFrame):
    """Change only the application chrome. Leave terminal colors and data intact."""

    def __init__(self, window: QWidget, on_chosen: Callable[[], None]) -> None:
        super().__init__()
        self.setObjectName("mobaAppearance")
        self.owner = window
        self.on_chosen = on_chosen
        self.setMaximumWidth(540)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(27, 8, 27, 8)
        title = QLabel("Select your favorite theme")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)
        choices = QHBoxLayout()
        choices.setSpacing(62)
        for label, light in (("Light", True), ("Dark", False)):
            button = QToolButton()
            button.setText(label)
            button.setObjectName("mobaTheme" + label)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            button.setIcon(_swatch(light))
            button.setIconSize(QSize(180, 94))
            button.setToolTip(f"Use the {label.lower()} theme in this window")
            button.clicked.connect(lambda _checked, light=light: self.choose(light))
            choices.addWidget(button)
        layout.addLayout(choices)

    def choose(self, light: bool) -> None:
        self.owner.setProperty("mobaLight", light)
        self.owner.setStyleSheet(MOBA_LIGHT_STYLESHEET if light else get_gui_design_preset("mobaxterm").stylesheet)
        self.hide()
        self.on_chosen()
