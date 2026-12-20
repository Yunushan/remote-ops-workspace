"""High-DPI line icons and shared platform icons for desktop controls."""

from __future__ import annotations

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygon
from PyQt6.QtWidgets import QApplication, QStyle, QWidget

from .gui_values import _widget_style


def standard_style_icon(widget: QWidget, icon: QStyle.StandardPixmap) -> QIcon:
    # Let the style own one generation per symbol. A replacement style gets
    # its own cache, and a palette or theme change replaces the old entry.
    style = _widget_style(widget)
    key = f"_rowStandardIcon{icon.value}"
    context = (
        QApplication.palette().cacheKey(),
        QApplication.layoutDirection(),
        QIcon.themeName(),
        widget.devicePixelRatioF(),
    )
    cached = style.property(key)
    if cached is None or cached[0] != context:
        cached = (context, style.standardIcon(icon))
        style.setProperty(key, cached)
    return QIcon(cached[1])


def desktop_icon(symbol: str, color: str = "#b8bbd1") -> QIcon:
    pixmap = QPixmap(48, 48)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color))
    pen.setWidthF(1.8)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)

    def line(*points: tuple[int, int]) -> None:
        painter.drawPolyline(QPolygon([QPoint(x, y) for x, y in points]))

    if symbol == "search":
        painter.drawEllipse(4, 3, 13, 13)
        line((16, 15), (21, 20))
    elif symbol == "add":
        line((12, 4), (12, 20))
        line((4, 12), (20, 12))
    elif symbol == "key":
        painter.drawEllipse(12, 3, 9, 9)
        line((13, 11), (4, 20), (3, 17), (6, 14))
        line((7, 17), (9, 19))
    elif symbol == "forward":
        line((3, 8), (20, 8), (16, 4))
        line((21, 16), (4, 16), (8, 20))
    elif symbol == "folder":
        line((3, 19), (3, 5), (10, 5), (12, 8), (21, 8), (21, 19), (3, 19))
        line((3, 10), (21, 10))
    elif symbol == "terminal":
        line((4, 6), (10, 12), (4, 18))
        line((12, 18), (20, 18))
    elif symbol == "hosts":
        for y in (4, 14):
            painter.drawRoundedRect(3, y, 18, 6, 1, 1)
            painter.drawPoint(7, y + 3)
    elif symbol == "desktop":
        painter.drawRoundedRect(3, 4, 18, 13, 2, 2)
        line((12, 17), (12, 20))
        line((8, 20), (16, 20))
    elif symbol == "edit":
        line((4, 20), (5, 15), (17, 3), (21, 7), (9, 19), (4, 20))
        line((14, 6), (18, 10))
    elif symbol == "refresh":
        painter.drawArc(4, 4, 16, 16, 45 * 16, 285 * 16)
        line((20, 3), (19, 9), (13, 8))
    elif symbol == "play":
        painter.setBrush(QColor(color))
        painter.drawPolygon(QPolygon([QPoint(6, 4), QPoint(19, 12), QPoint(6, 20)]))
    elif symbol == "stop":
        painter.fillRect(5, 5, 14, 14, QColor(color))
    elif symbol == "copy":
        painter.drawRoundedRect(8, 8, 12, 13, 2, 2)
        line((5, 16), (3, 16), (3, 3), (15, 3), (15, 5))
    elif symbol == "clear":
        line((3, 14), (14, 3), (21, 10), (11, 20), (9, 20), (3, 14))
        line((7, 10), (14, 17))
        line((11, 20), (21, 20))
    elif symbol == "record":
        painter.setBrush(QColor(color))
        painter.drawEllipse(5, 5, 14, 14)
    elif symbol == "finish":
        line((3, 12), (9, 18), (21, 5))
    elif symbol == "cancel":
        line((5, 5), (19, 19))
        line((19, 5), (5, 19))
    elif symbol == "replay":
        for x in (3, 12):
            line((x, 5), (x + 9, 12), (x, 19), (x, 5))
    else:  # vault
        painter.drawRoundedRect(3, 3, 18, 18, 3, 3)
        painter.drawEllipse(7, 9, 6, 6)
        line((17, 9), (17, 15))
    painter.end()
    return QIcon(pixmap)
