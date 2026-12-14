"""User-initiated release discovery. Installation belongs to the managed updater."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from PyQt6.QtCore import Qt, QTimer, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import __version__, enterprise_policy

_REPOSITORY = "Yunushan/remote-ops-workspace"
_RELEASES = f"https://github.com/{_REPOSITORY}/releases"
_API = f"https://api.github.com/repos/{_REPOSITORY}/releases"
_MAX_BYTES = 2 * 1024 * 1024
_TIMEOUT_MS = 12000
_TAG = re.compile(r"v(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}")


@dataclass(frozen=True)
class Release:
    tag: str
    preview: bool

    @property
    def version(self) -> tuple[int, ...]:
        return tuple(int(part) for part in self.tag[1:].split("."))


def latest_release(payload: bytes, *, previews: bool) -> Release:
    """Use only a canonical tag and publication status, never remote URLs or markup."""
    data = json.loads(payload.decode("utf-8"))
    rows = data if previews else [data]
    if not isinstance(rows, list):
        raise ValueError("Expected a release list")
    candidates = []
    for row in rows:
        if not isinstance(row, dict) or row.get("draft") is not False:
            continue
        tag = row.get("tag_name")
        preview = row.get("prerelease")
        if not isinstance(tag, str) or not _TAG.fullmatch(tag) or not isinstance(preview, bool):
            continue
        if previews or not preview:
            candidates.append(Release(tag, preview))
    if not candidates:
        raise ValueError("No published version found")
    return max(candidates, key=lambda item: item.version)


class UpdateDialog(QDialog):
    """Check on demand with a per-dialog network manager and a hard deadline."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("updateDialog")
        self.setWindowTitle("Check for Updates")
        self.resize(460, 270)
        self._network = QNetworkAccessManager(self)
        self._reply: QNetworkReply | None = None
        self._deadline = QTimer(self)
        self._deadline.setSingleShot(True)
        self._deadline.timeout.connect(self._timeout)
        self.finished.connect(self._cancel)
        self._url = _RELEASES

        body = QVBoxLayout(self)
        body.setContentsMargins(20, 18, 20, 16)
        body.setSpacing(10)
        self.heading = QLabel()
        font = self.heading.font()
        font.setBold(True)
        font.setPointSizeF(max(12.0, font.pointSizeF() + 2))
        self.heading.setFont(font)
        self.heading.setWordWrap(True)
        self.heading.setTextFormat(Qt.TextFormat.PlainText)
        body.addWidget(self.heading)
        body.addWidget(QLabel(f"Remote Ops Workspace  ·  Installed v{__version__}"))
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        body.addWidget(self.detail, 1)
        self.previews = QCheckBox("Include preview releases")
        self.previews.setChecked(True)
        self.previews.toggled.connect(self.check)
        body.addWidget(self.previews)
        actions = QHBoxLayout()
        self.retry = QPushButton("Check again")
        self.retry.clicked.connect(self.check)
        self.open_page = QPushButton("View releases")
        self.open_page.clicked.connect(self._open_page)
        close = QPushButton("Close")
        close.setDefault(True)
        close.clicked.connect(self.reject)
        actions.addWidget(self.retry)
        actions.addStretch()
        actions.addWidget(self.open_page)
        actions.addWidget(close)
        body.addLayout(actions)

    def _allowed(self) -> bool:
        try:
            policy = enterprise_policy.load_enterprise_policy()
            # Windows applies Common AppData policy even when the loader
            # cannot certify its ACL. Keep public checks off in that case.
            machine_policy = policy.active and policy.path == enterprise_policy.machine_enterprise_policy_path()
            if not (policy.machine_enforced or machine_policy):
                return True
            message = "Use the update channel provided by your organization."
        except (OSError, RecursionError, ValueError):
            message = "The workspace policy could not be read. Check it before contacting GitHub."
        self.heading.setText("Public update checks unavailable")
        self.detail.setText(message)
        self.previews.setEnabled(False)
        self.open_page.setVisible(False)
        return False

    def check(self) -> None:
        if self._reply is not None or not self._allowed():
            return
        self.heading.setText("Checking for updates…")
        self.detail.setText("Looking up published versions on GitHub. No profiles or credentials are sent.")
        self._url = _RELEASES
        self.open_page.setText("View releases")
        self.open_page.setVisible(False)
        self.retry.setEnabled(False)
        self.previews.setEnabled(False)
        # /latest omits prereleases. This project also ships explicitly labelled previews.
        endpoint = _API + ("?per_page=10" if self.previews.isChecked() else "/latest")
        request = QNetworkRequest(QUrl(endpoint))
        request.setRawHeader(b"Accept", b"application/vnd.github+json")
        request.setRawHeader(b"Accept-Encoding", b"identity")
        request.setRawHeader(b"User-Agent", b"Remote-Ops-Workspace")
        attr = QNetworkRequest.Attribute
        request.setAttribute(attr.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        for field in (attr.CookieLoadControlAttribute, attr.CookieSaveControlAttribute, attr.AuthenticationReuseAttribute):
            request.setAttribute(field, QNetworkRequest.LoadControl.Manual)
        reply = self._network.get(request)
        if reply is None:
            self._result("Couldn’t start the check", "The network service is unavailable. Try again later.")
            return
        self._reply = reply
        reply.setReadBufferSize(_MAX_BYTES + 1)
        reply.readyRead.connect(self._check_size)
        reply.finished.connect(self._complete)
        self._deadline.start(_TIMEOUT_MS)

    def _cancel(self) -> None:
        self._deadline.stop()
        reply, self._reply = self._reply, None
        if reply is not None:
            if not reply.isFinished():
                reply.abort()
            reply.deleteLater()
        self.retry.setEnabled(True)
        self.previews.setEnabled(True)

    def _result(self, heading: str, message: str) -> None:
        self._cancel()
        self.heading.setText(heading)
        self.detail.setText(message)
        self.open_page.setVisible(True)

    def _timeout(self) -> None:
        self._result("Update check timed out", "Check your connection and try again, or view releases in your browser.")

    def _check_size(self) -> None:
        if self._reply is not None and self._reply.bytesAvailable() > _MAX_BYTES:
            self._result("Update check stopped", "The release information exceeded the 2 MB size limit.")

    def _complete(self) -> None:
        reply = self._reply
        if reply is None or self.sender() is not reply:
            return
        code = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        if code in (403, 429):
            self._result("GitHub limited this request", "Try again later, or view releases in your browser.")
            return
        if code == 404 and not self.previews.isChecked():
            self._result("No stable release found", "Enable preview releases to check the unsigned preview channel.")
            return
        if code != 200 or reply.error() != QNetworkReply.NetworkError.NoError:
            self._result("Couldn’t check for updates", "Check your network and access to api.github.com, then try again.")
            return
        try:
            payload = bytes(reply.read(_MAX_BYTES + 1))
            if len(payload) > _MAX_BYTES:
                raise ValueError("Oversized release data")
            release = latest_release(payload, previews=self.previews.isChecked())
        except (ValueError, RecursionError):
            self._result("Couldn’t verify the release list", "GitHub returned unexpected information. Try again later.")
            return
        installed = tuple(int(part) for part in __version__.split("."))
        channel = "Preview" if release.preview else "Release"
        if release.version > installed:
            heading = f"{channel} {release.tag} is available"
        elif release.version == installed:
            heading = "You’re up to date"
        else:
            heading = "Your build is newer"
        message = f"Latest on GitHub  ·  {channel} {release.tag}\n"
        if release.preview:
            message += "Previews are unsigned. Use them for evaluation only. "
        message += "Review the release notes and verify the installer before updating."
        self._url = f"{_RELEASES}/tag/{release.tag}"
        self.open_page.setText("View release")
        self._result(heading, message)

    def _open_page(self) -> None:
        if self._allowed() and not QDesktopServices.openUrl(QUrl(self._url)):
            self.detail.setText(f"Couldn’t open your browser. Visit {self._url}")
            self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
