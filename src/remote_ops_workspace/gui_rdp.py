"""Windows Remote Desktop session pages for the live workspace."""

from __future__ import annotations

from contextlib import ExitStack
from typing import TYPE_CHECKING

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .enterprise_policy import assert_profile_launch_allowed
from .launcher import LauncherError, LaunchPlan, build_launch_plan, start_launch_plan
from .models import Profile
from .windows_rdp import WindowsRdpClient

if TYPE_CHECKING:
    from PyQt6.QtCore import pyqtBoundSignal
    from PyQt6.QtGui import QResizeEvent


class _DesktopSurface(QWidget):
    """Keep the native child inside the Qt viewport, including on high-DPI screens."""

    client: WindowsRdpClient | None = None

    def pixels(self) -> tuple[int, int]:
        ratio = self.devicePixelRatioF()
        return max(1, round(self.width() * ratio)), max(1, round(self.height() * ratio))

    def resizeEvent(self, event: QResizeEvent | None) -> None:
        super().resizeEvent(event)
        if self.client is not None:
            self.client.resize(*self.pixels())


class RdpPane(QWidget):
    """Keep credentials, server authentication and the desktop inside Windows' control."""

    if TYPE_CHECKING:
        # PyQt 6.11 and 6.12 disagree on the constructor's arguments keyword.
        # Both expose the same bound signal on a pane.
        state_changed: pyqtBoundSignal
    else:
        state_changed = pyqtSignal()

    def __init__(self, profile: Profile) -> None:
        super().__init__()
        self.profile = profile
        self.setObjectName("rdpPane")
        self._resources = ExitStack()
        self.destroyed.connect(self._resources.close)
        self._poll = QTimer(self)
        self._poll.setInterval(350)
        self._poll.timeout.connect(self.refresh)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        bar = QHBoxLayout()
        bar.setSpacing(6)
        bar.setContentsMargins(8, 4, 6, 4)
        self.status = QLabel("Remote Desktop")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        bar.addWidget(self.status, 1)
        self.reconnect = QPushButton("Reconnect")
        self.reconnect.clicked.connect(self.start)
        self.disconnect_button = QPushButton("Disconnect")
        self.disconnect_button.clicked.connect(self.stop)
        self.external = QPushButton("Open externally")
        self.external.setToolTip("Open this session in the separate Windows Remote Desktop Connection app")
        self.external.clicked.connect(self.open_external)
        for button in (self.reconnect, self.disconnect_button, self.external):
            bar.addWidget(button)
        root.addLayout(bar)
        self.stack = QStackedWidget()
        self.detail = QLabel("Preparing Remote Desktop…")
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        self.detail.setWordWrap(True)
        self.detail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.detail.setMargin(18)
        self.stack.addWidget(self.detail)
        self.surface = _DesktopSurface()
        self.surface.setObjectName("rdpDesktop")
        self.surface.setAccessibleName("Remote Desktop")
        self.stack.addWidget(self.surface)
        root.addWidget(self.stack, 1)

    def is_running(self) -> bool:
        return self.surface.client is not None

    def _status(self, text: str) -> None:
        self.status.setText(f"RDP  ·  {text}  ·  {self.profile.host}")
        self.reconnect.setVisible(not self.is_running())
        self.external.setVisible(not self.is_running())
        self.disconnect_button.setVisible(self.is_running())
        self.state_changed.emit()

    def _plan(self) -> LaunchPlan:
        # Re-check policy on every attempt, including reconnect and the external option.
        if self.profile.group == "quick-connect":
            assert_profile_launch_allowed(self.profile, surface="quick-connect")
        assert_profile_launch_allowed(self.profile, surface="gui")
        return build_launch_plan(self.profile)

    def start(self) -> None:
        if self.is_running():
            return
        try:
            target = self._plan().windows_rdp
            if target is None:
                self.open_external()
                return
            if target.external_options:
                options = ", ".join(target.external_options)
                raise LauncherError(
                    f"These options require the separate Windows client ({options}). "
                    "Choose Open externally or edit the profile to use a tab."
                )
            self.stack.setCurrentWidget(self.surface)
            handle = self.surface.winId()
            if not handle:
                raise OSError("Windows could not create the Remote Desktop surface.")
            size = self.surface.pixels()
            client = WindowsRdpClient(int(handle), *size)
            self._resources.callback(client.close)
            self.surface.client = client
            client.connect(target, *size)
            self._status("Connecting")
            self._poll.start()
        except (AttributeError, OSError, ValueError, LauncherError) as exc:
            self._finish("Unable to connect", str(exc))

    def refresh(self) -> None:
        client = self.surface.client
        if client is None:
            return
        try:
            state = client.state()
            if state == 0:
                reason = client.disconnect_reason()
                self._finish(
                    "Disconnected",
                    f"Windows ended the RDP session (reason {reason}).\n"
                    "Check the host, port, sign-in and server certificate before reconnecting.",
                )
            elif state == 1 and not self.property("rdpConnected"):
                self.setProperty("rdpConnected", True)
                self._status("Connected")
        except OSError as exc:
            self._finish("Disconnected", str(exc))

    def stop(self) -> None:
        self._finish("Disconnected", "The Remote Desktop connection was closed.")

    def _finish(self, status: str, detail: str) -> None:
        self._poll.stop()
        self.surface.client = None
        self._resources.close()
        self.setProperty("rdpConnected", False)
        self.detail.setText(detail)
        self.stack.setCurrentWidget(self.detail)
        self._status(status)

    def open_external(self) -> None:
        try:
            start_launch_plan(self._plan())
        except (LauncherError, OSError, ValueError) as exc:
            self._finish("Unable to open", str(exc))
            return
        self._finish("Opened externally", "Continue in Windows Remote Desktop Connection.")


def desktop_panes(widget: QWidget) -> list[RdpPane]:
    return [widget] if isinstance(widget, RdpPane) else widget.findChildren(RdpPane)
