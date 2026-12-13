"""Qt painters for workspace toolbar, tree and control icons."""

from __future__ import annotations

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QBrush, QColor, QPainter, QPen, QPolygon


def draw_securecrt_toolbar_icon(
    painter: QPainter,
    icon_key: str,
    primary: QColor,
    dark: QColor,
    white: QColor,
    muted: QColor,
    size: int,
) -> None:
    """Paint one compact SecureCRT/Remmina-style toolbar glyph."""
    color = primary
    mid = size // 2

    def pen(value: QColor, width: int = 1) -> None:
        painter.setPen(QPen(value, width))

    def brush(value: QColor) -> None:
        painter.setBrush(QBrush(value))

    pen(color)
    painter.setBrush(QBrush(Qt.BrushStyle.NoBrush))
    if icon_key == "session-manager":
        brush(color)
        painter.drawRect(2, 6, size - 4, size - 8)
        pen(white)
        painter.drawRect(4, 4, 7, 3)
        return
    if icon_key == "new-session":
        pen(color, 1)
        painter.drawRect(2, 2, size - 4, size - 6)
        pen(color, 2)
        painter.drawLine(mid, 5, mid, size - 7)
        painter.drawLine(5, mid - 1, size - 5, mid - 1)
        return
    if icon_key == "properties":
        pen(color, 2)
        painter.drawRect(4, 3, size - 8, size - 6)
        painter.drawLine(6, 6, size - 6, 6)
        painter.drawLine(6, 9, size - 6, 9)
        return
    if icon_key == "delete":
        pen(color, 2)
        painter.drawLine(4, 4, size - 4, size - 4)
        painter.drawLine(size - 4, 4, 4, size - 4)
        return
    if icon_key in {"connect", "open-connection"}:
        brush(color)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPolygon(QPolygon([QPoint(4, 3), QPoint(size - 3, mid), QPoint(4, size - 3)]))
        if icon_key == "open-connection":
            pen(color, 1)
            brush(dark)
            painter.drawRect(1, 5, 4, size - 10)
        return
    if icon_key in {"sftp", "import-session", "import-connections"}:
        brush(color)
        painter.setPen(QPen(white, 1))
        painter.drawRect(2, 6, size - 4, size - 8)
        painter.drawLine(5, 11, size - 5, 11)
        return
    if icon_key == "transfer":
        pen(color, 2)
        painter.drawLine(3, 6, size - 4, 6)
        painter.drawLine(size - 5, 4, size - 2, 6)
        painter.drawLine(size - 5, 8, size - 2, 6)
        painter.drawLine(size - 3, 12, 4, 12)
        painter.drawLine(5, 10, 2, 12)
        painter.drawLine(5, 14, 2, 12)
        return
    if icon_key in {"command", "script"}:
        brush(dark)
        pen(color, 1)
        painter.drawRect(2, 3, size - 4, size - 6)
        pen(color, 2)
        painter.drawLine(5, 7, 9, 10)
        painter.drawLine(9, 10, 5, 13)
        return
    if icon_key in {"tools", "external-tool"}:
        pen(color, 2)
        painter.drawLine(4, 4, size - 5, size - 5)
        painter.drawLine(size - 5, 4, 5, size - 4)
        return
    if icon_key in {"tile-h", "tile-v"}:
        pen(color, 2)
        painter.drawRect(2, 3, size - 4, size - 6)
        if icon_key == "tile-h":
            painter.drawLine(2, mid, size - 2, mid)
        else:
            painter.drawLine(mid, 3, mid, size - 3)
        return
    if icon_key == "refresh-tree":
        pen(color, 2)
        painter.drawArc(3, 3, size - 6, size - 6, 40 * 16, 280 * 16)
        brush(color)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPolygon(QPolygon([QPoint(size - 4, 4), QPoint(size - 1, 7), QPoint(size - 6, 9)]))
        return
    # Unknown import/diagnostics actions still get a clear, compact
    # outline rather than falling back to the large native icon.
    pen(muted if not icon_key else color)
    painter.drawRect(3, 3, size - 6, size - 6)


def draw_mremoteng_toolbar_icon(
    painter: QPainter,
    icon_key: str,
    primary: QColor,
    dark: QColor,
    _white: QColor,
    _size: int,
) -> None:
    """Paint the compact legacy mRemoteNG connection-toolbar glyph."""
    draw_securecrt_toolbar_icon(
        painter,
        icon_key,
        primary,
        dark,
        primary,
        primary,
        _size,
    )


def draw_moba_ribbon_icon(painter: QPainter, icon_key: str, fill: QColor, size: int) -> None:
    """Draw independent toolbar silhouettes in a 32-unit coordinate system."""
    painter.save()
    painter.scale(size / 32, size / 32)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    white = QColor("#eff5f8")
    dark = QColor("#233142")
    steel = QColor("#b4c8d3")
    green = QColor("#45ca69")
    blue = QColor("#3391ed")
    red = QColor("#fb4943")
    yellow = QColor("#ffce0a")

    def stroke(color: QColor, width: int = 2) -> None:
        pen = QPen(color, width)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)

    def solid(color: QColor) -> None:
        painter.setBrush(color)
        painter.setPen(Qt.PenStyle.NoPen)

    def polygon(*points: tuple[int, int]) -> None:
        painter.drawPolygon(QPolygon([QPoint(x, y) for x, y in points]))

    def monitor(x: int, y: int, w: int, h: int, screen: QColor) -> None:
        solid(steel)
        painter.drawRect(x + w // 2 - 2, y + h, 4, 4)
        painter.drawRoundedRect(x + w // 2 - 6, y + h + 3, 12, 2, 1, 1)
        painter.drawRoundedRect(x, y, w, h, 1, 1)
        solid(screen)
        painter.drawRect(x + 2, y + 2, w - 4, h - 4)

    if icon_key == "session":
        monitor(3, 4, 26, 19, white)
        for x, y, color in ((9, 15, red), (16, 10, blue), (22, 15, green)):
            solid(color)
            painter.drawEllipse(x - 3, y - 4, 6, 6)
            painter.drawRoundedRect(x - 4, y + 1, 8, 5, 2, 2)
    elif icon_key == "servers":
        for y in (4, 13, 22):
            solid(QColor("#50babc"))
            painter.drawRoundedRect(4, y, 24, 7, 2, 2)
            solid(dark)
            painter.drawRect(7, y + 2, 11, 3)
            solid(white)
            painter.drawEllipse(22, y + 2, 3, 3)
    elif icon_key == "tools":
        stroke(steel, 5)
        painter.drawLine(6, 26, 21, 11)
        painter.drawArc(18, 3, 11, 11, 102 * 16, 238 * 16)
        stroke(QColor("#a9bcc5"), 3)
        painter.drawLine(4, 4, 23, 23)
        stroke(QColor("#e7542b"), 7)
        painter.drawLine(17, 17, 26, 26)
        stroke(QColor("#ffac6e"), 2)
        painter.drawLine(18, 17, 26, 25)
    elif icon_key == "games":
        solid(steel)
        painter.drawRoundedRect(3, 8, 26, 16, 7, 7)
        painter.drawEllipse(2, 15, 10, 12)
        painter.drawEllipse(20, 15, 10, 12)
        stroke(dark, 3)
        painter.drawLine(6, 16, 14, 16)
        painter.drawLine(10, 12, 10, 20)
        for x, y, color in ((19, 17, blue), (24, 14, red), (24, 20, green)):
            solid(color)
            painter.drawEllipse(x - 2, y - 2, 4, 4)
    elif icon_key == "sessions":
        solid(yellow)
        polygon((16, 1), (20, 11), (31, 12), (23, 19), (25, 30),
                (16, 24), (7, 30), (9, 19), (1, 12), (12, 11))
    elif icon_key == "view":
        monitor(3, 4, 26, 19, white)
        solid(dark)
        painter.drawEllipse(12, 6, 8, 9)
        painter.drawRoundedRect(9, 14, 14, 7, 3, 3)
        solid(green)
        polygon((18, 23), (28, 23), (23, 29))
    elif icon_key == "split":
        monitor(3, 4, 26, 19, blue)
        stroke(white, 2)
        painter.drawLine(16, 6, 16, 21)
        painter.drawLine(5, 13, 27, 13)
    elif icon_key == "multiexec":
        stroke(QColor("#5574d8"), 4)
        painter.drawLine(16, 28, 16, 17)
        painter.drawLine(16, 17, 7, 9)
        painter.drawLine(16, 17, 25, 9)
        solid(QColor("#5574d8"))
        polygon((2, 12), (4, 3), (13, 6))
        polygon((19, 6), (28, 3), (30, 12))
    elif icon_key == "tunneling":
        monitor(3, 4, 26, 19, white)
        solid(QColor("#169d3c"))
        polygon((5, 13), (11, 8), (11, 11), (21, 11), (21, 8), (27, 13),
                (21, 18), (21, 15), (11, 15), (11, 18))
        solid(QColor("#f48429"))
        painter.drawRect(11, 25, 10, 4)
    elif icon_key == "packages":
        solid(QColor("#f7c071"))
        polygon((3, 9), (16, 3), (29, 9), (16, 16))
        solid(QColor("#cf893a"))
        polygon((3, 10), (15, 17), (15, 30), (3, 23))
        solid(QColor("#e7a95a"))
        polygon((17, 17), (29, 10), (29, 23), (17, 30))
    elif icon_key == "settings":
        for x, y, radius, color in ((11, 21, 8, blue), (23, 9, 6, QColor("#555bcb"))):
            painter.save()
            painter.translate(x, y)
            solid(color)
            painter.drawEllipse(-radius, -radius, radius * 2, radius * 2)
            for _ in range(8):
                painter.rotate(45)
                painter.drawRect(-2, -radius - 2, 4, 4)
            solid(dark)
            painter.drawEllipse(-3, -3, 6, 6)
            painter.restore()
    elif icon_key == "help":
        solid(blue)
        painter.drawEllipse(2, 2, 28, 28)
        stroke(white, 3)
        painter.drawArc(11, 8, 10, 9, -90 * 16, 250 * 16)
        painter.drawLine(16, 17, 16, 19)
        painter.drawPoint(16, 24)
    elif icon_key == "xserver":
        solid(QColor("#77777d"))
        polygon((3, 3), (10, 3), (17, 13), (25, 3), (29, 3), (19, 16),
                (29, 29), (22, 29), (15, 19), (7, 29), (3, 29), (13, 16))
    elif icon_key == "exit":
        solid(red)
        painter.drawEllipse(2, 2, 28, 28)
        stroke(white, 3)
        painter.drawLine(16, 7, 16, 16)
        painter.drawArc(8, 8, 16, 16, 130 * 16, 280 * 16)
    elif icon_key == "home":
        solid(white)
        painter.drawRect(6, 13, 20, 16)
        solid(red)
        polygon((1, 15), (16, 2), (31, 15), (25, 15), (16, 8), (7, 15))
        painter.drawRect(21, 4, 4, 7)
        solid(blue)
        painter.drawRect(13, 18, 6, 11)
    elif icon_key == "terminal-key":
        solid(dark)
        painter.drawRect(2, 4, 28, 24)
        stroke(steel)
        painter.drawRect(2, 4, 28, 24)
        stroke(yellow, 3)
        painter.drawEllipse(6, 10, 9, 9)
        painter.drawLine(14, 18, 22, 25)
        painter.drawLine(20, 23, 23, 20)
    elif icon_key == "plus":
        stroke(steel, 5)
        painter.drawLine(16, 7, 16, 25)
        painter.drawLine(7, 16, 25, 16)
    elif icon_key == "macros":
        solid(QColor("#7598b9"))
        polygon((1, 15), (30, 2), (23, 29), (15, 20))
        solid(QColor("#4e7091"))
        polygon((9, 18), (30, 2), (15, 20), (9, 28))
    elif icon_key == "local":
        solid(green)
        painter.drawEllipse(2, 2, 28, 28)
        stroke(white, 3)
        painter.drawLine(16, 9, 16, 23)
        painter.drawLine(9, 16, 23, 16)
    else:
        solid(fill)
        painter.drawEllipse(5, 5, 22, 22)
    painter.restore()


def draw_profile_tree_generated_icon(painter: QPainter, icon_key: str, *, group: bool, size: int) -> None:
    fill = QColor("#f4c430" if group else "#35d7c7")
    outline = QColor("#d7dde5")
    dark = QColor("#151515")
    muted = QColor("#7d8792")
    painter.setPen(QPen(outline, 1))
    painter.setBrush(QBrush(fill if group else Qt.BrushStyle.NoBrush))
    if icon_key == "folder":
        painter.drawRect(1, 5, size - 2, size - 6)
        painter.drawRect(3, 3, max(5, size // 2), 4)
        return
    if icon_key == "database":
        painter.setBrush(QBrush(fill))
        painter.drawEllipse(1, 1, size - 2, max(5, size // 3))
        painter.drawRect(1, size // 4, size - 2, max(5, size - 7))
        painter.drawEllipse(1, size - 7, size - 2, 5)
        return
    if icon_key == "sftp":
        painter.setBrush(QBrush(fill))
        painter.drawRect(2, 5, size - 4, size - 6)
        painter.drawRect(3, 3, max(5, size // 2), 4)
        painter.setPen(QPen(dark, 1))
        painter.drawLine(4, size - 5, size - 4, size - 5)
        painter.drawLine(size - 6, size - 7, size - 3, size - 5)
        painter.drawLine(size - 6, size - 3, size - 3, size - 5)
        return
    if icon_key == "pin":
        painter.setPen(QPen(fill, 1))
        painter.setBrush(QBrush(fill))
        painter.drawPolygon(
            QPolygon(
                [
                    QPoint(size // 2, 1),
                    QPoint(size - 2, size // 2),
                    QPoint(size // 2 + 2, size // 2 + 2),
                    QPoint(size // 2, size - 1),
                    QPoint(size // 2 - 2, size // 2 + 2),
                    QPoint(2, size // 2),
                ]
            )
        )
        return
    if icon_key in {"shell", "command", "ssh", "ssh2", "host"}:
        painter.setPen(QPen(fill, 1))
        painter.setBrush(QBrush(dark))
        painter.drawRect(1, 2, size - 2, size - 3)
        painter.drawLine(4, 6, 7, size // 2)
        painter.drawLine(7, size // 2, 4, size - 5)
        painter.drawLine(9, size - 5, size - 3, size - 5)
        if icon_key == "ssh2":
            painter.setPen(QPen(outline, 1))
            painter.drawText(size - 6, 8, "2")
        elif icon_key == "command":
            painter.setPen(QPen(muted, 1))
            painter.drawRect(size - 6, 4, 3, 3)
        return
    if icon_key in {"rdp", "vnc"}:
        painter.setPen(QPen(fill, 1))
        painter.setBrush(QBrush(dark if icon_key == "vnc" else QColor("#d8e6f3")))
        painter.drawRect(1, 2, size - 2, size - 5)
        painter.drawRect(4, size - 3, size - 8, 2)
        if icon_key == "vnc":
            painter.drawLine(4, 5, size - 4, size - 5)
            painter.drawLine(size - 4, 5, 4, size - 5)
        return
    if icon_key == "snippet":
        painter.setPen(QPen(fill, 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(3, 1, size - 6, size - 2)
        painter.drawLine(5, 5, size - 5, 5)
        painter.drawLine(5, 8, size - 5, 8)
        painter.drawLine(5, 11, size - 7, 11)
        return
    painter.setPen(QPen(fill, 1))
    painter.drawRect(2, 2, size - 4, size - 4)


def draw_mremoteng_document_control_icon(painter: QPainter, icon_key: str, size: int) -> None:
    primary = QColor("#2f6fb1")
    dark = QColor("#35516a")
    fill = QColor("#e8edf3")
    painter.setPen(QPen(primary, 1))
    painter.setBrush(QBrush(fill))
    if icon_key == "database":
        painter.drawEllipse(2, 2, size - 4, 4)
        painter.drawRect(2, 4, size - 4, size - 7)
        painter.drawArc(2, size - 6, size - 4, 4, 0, -180 * 16)
        painter.drawLine(2, 7, size - 2, 7)
        return
    if icon_key == "ssh":
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(1, 4, 5, 5)
        painter.drawLine(6, 6, size - 2, 6)
        painter.drawLine(size - 5, 6, size - 5, 10)
        painter.drawLine(size - 2, 6, size - 2, 9)
        return
    if icon_key == "external":
        painter.drawRect(1, 4, size - 6, size - 6)
        painter.setPen(QPen(dark, 1))
        painter.drawLine(size - 7, 2, size - 2, 2)
        painter.drawLine(size - 2, 2, size - 2, 7)
        painter.drawLine(size - 8, 8, size - 2, 2)
        return
    if icon_key == "rdp":
        painter.drawRect(1, 3, size - 2, size - 6)
        painter.drawLine(size // 2, size - 3, size // 2, size - 1)
        painter.drawLine(4, size - 1, size - 4, size - 1)
        painter.setPen(QPen(dark, 1))
        painter.drawLine(3, 6, size - 4, 6)
        return
    painter.setPen(QPen(dark, 1))
    painter.drawText(2, size - 3, icon_key[:1].upper())


def draw_remmina_viewer_control_icon(painter: QPainter, icon_key: str, size: int) -> None:
    primary = QColor("#2f6fb1")
    dark = QColor("#35516a")
    fill = QColor("#e8edf3")
    painter.setPen(QPen(primary, 1))
    painter.setBrush(QBrush(fill))
    if icon_key == "fit":
        painter.drawRect(2, 2, size - 4, size - 4)
        painter.drawLine(4, 4, 7, 4)
        painter.drawLine(4, 4, 4, 7)
        painter.drawLine(size - 5, size - 5, size - 8, size - 5)
        painter.drawLine(size - 5, size - 5, size - 5, size - 8)
        return
    if icon_key == "scale":
        painter.drawRect(2, 4, size - 4, size - 6)
        painter.setPen(QPen(dark, 1))
        painter.drawText(4, size - 3, "1")
        return
    if icon_key == "clipboard":
        painter.drawRect(4, 3, size - 7, size - 5)
        painter.drawRect(6, 1, size - 11, 4)
        painter.setPen(QPen(dark, 1))
        painter.drawLine(6, 7, size - 5, 7)
        painter.drawLine(6, 10, size - 6, 10)
        return
    if icon_key == "fullscreen":
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(2, 2, size - 4, size - 4)
        painter.drawLine(4, 6, 4, 4)
        painter.drawLine(4, 4, 6, 4)
        painter.drawLine(size - 5, size - 7, size - 5, size - 5)
        painter.drawLine(size - 7, size - 5, size - 5, size - 5)
        return
    if icon_key == "screenshot":
        painter.drawRect(2, 5, size - 4, size - 7)
        painter.drawRect(5, 3, 5, 3)
        painter.setBrush(QBrush(primary))
        painter.drawEllipse(size // 2 - 2, size // 2 - 1, 4, 4)
        return
    painter.drawEllipse(3, 3, size - 6, size - 6)


def draw_securecrt_session_manager_action_icon(painter: QPainter, icon_key: str, size: int) -> None:
    primary = QColor("#d7a84a")
    dark = QColor("#201a0e")
    painter.setPen(QPen(primary, 1))
    painter.setBrush(QBrush(primary))
    if icon_key == "folder":
        painter.drawRect(1, 4, size - 2, size - 5)
        painter.drawRect(2, 2, max(4, size // 2), 3)
        return
    if icon_key == "properties":
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(2, 2, size - 4, size - 4)
        painter.setPen(QPen(dark, 1))
        painter.drawLine(4, 5, size - 4, 5)
        painter.drawLine(4, 8, size - 5, 8)
        painter.drawLine(4, 11, size - 6, 11)
        return
    painter.drawPolygon(QPoint(3, 2), QPoint(size - 3, size // 2), QPoint(3, size - 2))
