"""Offline checks for the on-demand desktop release checker."""

from __future__ import annotations

import json
import os
from types import SimpleNamespace

import pytest


def release(tag="v1.0.37", preview=True):
    return {
        "tag_name": tag,
        "draft": False,
        "prerelease": preview,
        "html_url": "https://example.invalid/download",
        "name": "<img src='file:///never'>",
    }


@pytest.fixture(scope="module")
def update_app():
    pytest.importorskip("PyQt6")
    from PyQt6.QtWidgets import QApplication

    with pytest.MonkeyPatch.context() as env:
        env.setenv("QT_QPA_PLATFORM", os.getenv("QT_QPA_PLATFORM", "offscreen"))
        yield QApplication.instance() or QApplication([])


@pytest.fixture
def update_io(update_app, tmp_path, monkeypatch):
    from PyQt6.QtCore import QObject, pyqtSignal
    from PyQt6.QtNetwork import QNetworkReply

    from remote_ops_workspace import gui_updates

    class Reply(QObject):
        finished = pyqtSignal()
        readyRead = pyqtSignal()

        def __init__(self, request):
            super().__init__()
            self.request = request
            self.data = b""
            self.done = False
            self.aborted = False
            self.code = 200
            self.failed = False

        def isFinished(self):
            return self.done

        def setReadBufferSize(self, size):
            self.limit = size

        def bytesAvailable(self):
            return len(self.data)

        def read(self, size):
            assert size == self.limit
            return self.data[:size]

        def attribute(self, attr):
            return self.code

        def error(self):
            if self.failed:
                return QNetworkReply.NetworkError.SslHandshakeFailedError
            return QNetworkReply.NetworkError.NoError

        def finish(self, body=b"", *, status=200, failed=False):
            self.data = body
            self.code = status
            self.failed = failed
            self.done = True
            self.finished.emit()

        def abort(self):
            self.aborted = True
            self.finish(status=0)

    requests = []
    visits = []

    def get(self, request):
        reply = Reply(request)
        reply.setParent(self)
        requests.append(reply)
        return reply

    monkeypatch.setenv("ROW_HOME", str(tmp_path / "workspace"))
    monkeypatch.setattr(gui_updates, "__version__", "1.0.36")
    monkeypatch.setattr(gui_updates.QNetworkAccessManager, "get", get)
    monkeypatch.setattr(gui_updates.QDesktopServices, "openUrl", lambda url: visits.append(url.toString()) or True)
    return SimpleNamespace(module=gui_updates, app=update_app, requests=requests, visits=visits)


@pytest.fixture
def updates(update_io):
    from PyQt6.QtWidgets import QWidget

    from remote_ops_workspace.gui_menus import WindowMenus

    # Exercise the real update action without starting unrelated workspace timers.
    class UpdateHost(QWidget, WindowMenus):
        update_dialog = None

    window = update_io.window = UpdateHost()
    try:
        yield update_io
    finally:
        if window.update_dialog is not None:
            window.update_dialog.reject()
        _dispose_window(window)


@pytest.fixture
def workspace_updates(update_io):
    from remote_ops_workspace.gui import create_main_window

    app, window = create_main_window(["check-for-updates"], show=True)
    update_io.window = window
    try:
        window.resize(1280, 800)
        app.processEvents()
        assert not update_io.requests
        yield update_io
    finally:
        _dispose_window(window)


def _dispose_window(window):
    from PyQt6.QtCore import QCoreApplication, QEvent

    # processEvents() can dispatch unrelated timer slots while mocks are
    # installed and does not reliably deliver DeferredDelete outside exec().
    window.close()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(window, QEvent.Type.DeferredDelete)


def test_update_teardown_destroys_owned_timers_without_dispatching_other_windows(updates):
    from PyQt6 import sip
    from PyQt6.QtCore import QTimer

    dialog = updates.module.UpdateDialog(updates.window)
    dialog.show()
    dialog.check()
    deadline = dialog._deadline
    assert deadline.isActive()
    other = QTimer()
    fired = []
    other.timeout.connect(lambda: fired.append(True))
    other.start(0)
    try:
        _dispose_window(dialog)
        assert not fired
        assert sip.isdeleted(deadline) and sip.isdeleted(dialog)
        assert updates.requests[-1].aborted
    finally:
        other.stop()


def test_release_selection_is_numeric_and_ignores_noncanonical_or_private_entries(updates):
    ui = updates.module
    candidates = [
        None, {}, dict(release("v2.0.0"), draft=True), release("v12.0.1/other"),
        release("v01.2.3"), release("v1.2.3\n"), release("v1.2.٤"), release(51),
        release("v7.8.9", "false"), release("v1.10.1"), release("v1.9.99"),
    ]
    assert ui.latest_release(json.dumps(candidates).encode(), previews=True).tag == "v1.10.1"
    with pytest.raises(ValueError, match="release list"):
        ui.latest_release(b"{}", previews=True)
    with pytest.raises(ValueError, match="published version"):
        ui.latest_release(json.dumps(release()).encode(), previews=False)


def test_update_dialog_text_contrasts_with_each_workspace_background(workspace_updates):
    from PyQt6.QtGui import QPalette

    updates = workspace_updates

    def luminance(color):
        def linear(value):
            return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

        return sum(weight * linear(component) for weight, component in zip(
            (0.2126, 0.7152, 0.0722), color.getRgbF()[:3], strict=True,
        ))

    for design in ("native", "mobaxterm", "mremoteng", "securecrt", "remmina", "termius"):
        updates.window.set_design_preset(design)
        dialog = updates.module.UpdateDialog(updates.window)
        dialog.show()
        updates.app.processEvents()
        background = luminance(dialog.palette().color(QPalette.ColorRole.Window))
        for label in (dialog.heading, dialog.detail, dialog.previews):
            foreground = luminance(label.palette().color(label.foregroundRole()))
            dark, light = sorted((foreground, background))
            assert (light + 0.05) / (dark + 0.05) >= 4.5, design
        dialog.reject()
        dialog.deleteLater()


def test_help_workspaces_and_native_status_share_a_single_on_demand_check(workspace_updates):
    updates = workspace_updates
    window = updates.window
    ui = updates.module
    assert window.update_dialog is None
    window.set_design_preset("native")
    updates.app.processEvents()
    assert window.updates_button.isVisible()
    window.updates_button.click()
    dialog = window.update_dialog
    assert dialog.isVisible() and len(updates.requests) == 1
    assert dialog._deadline.isActive() and not dialog.retry.isEnabled()
    for design, menus in (
        ("mobaxterm", window.moba_top_menus),
        ("mremoteng", window.mremoteng_top_menus),
        ("securecrt", window.securecrt_top_menus),
    ):
        window.set_design_preset(design)
        menu = next(menu for menu in menus if menu.title().replace("&", "") == "Help")
        assert window.check_updates_action in menu.actions()
        window.check_updates_action.trigger()
    for design in ("remmina", "termius"):
        window.set_design_preset(design)
        updates.app.processEvents()
        window.populate_workspace_menu()
        assert window.workspace_menu_button.isVisible(), design
        window.workspace_menu_button.menu().actions()[-1].trigger()
    assert len(updates.requests) == 1 and window.update_dialog is dialog
    reply = updates.requests[0]
    request = reply.request
    attr = ui.QNetworkRequest.Attribute
    assert request.url().toString() == "https://api.github.com/repos/Yunushan/remote-ops-workspace/releases?per_page=10"
    assert request.attribute(attr.RedirectPolicyAttribute) == ui.QNetworkRequest.RedirectPolicy.ManualRedirectPolicy
    for key in (attr.CookieLoadControlAttribute, attr.CookieSaveControlAttribute, attr.AuthenticationReuseAttribute):
        assert request.attribute(key) == ui.QNetworkRequest.LoadControl.Manual
    assert not request.hasRawHeader(b"Authorization")
    assert bytes(request.rawHeader(b"Accept-Encoding")) == b"identity"
    assert not updates.visits
    reply.readyRead.emit()
    reply.finish(json.dumps([release(), release("v1.0.9")]).encode())
    assert "Preview v1.0.37 is available" in dialog.heading.text()
    assert "unsigned" in dialog.detail.text() and "<img" not in dialog.detail.text()
    assert dialog.retry.isEnabled() and not dialog._deadline.isActive()
    assert not updates.visits
    dialog.open_page.click()
    assert updates.visits == ["https://github.com/Yunushan/remote-ops-workspace/releases/tag/v1.0.37"]
    dialog.previews.setChecked(False)
    assert updates.requests[-1].request.url().path().endswith("/releases/latest")
    updates.requests[-1].finish(json.dumps(release("v1.0.36", False)).encode())
    assert "up to date" in dialog.heading.text() and "unsigned" not in dialog.detail.text()
    dialog.retry.click()
    updates.requests[-1].finish(json.dumps(release("v1.0.5", False)).encode())
    assert "newer" in dialog.heading.text()
    dialog.retry.click()
    updates.requests[-1].finish(status=404)
    assert "No stable release" in dialog.heading.text()


@pytest.mark.parametrize(("status", "data", "failed", "text"), [
    (403, b"", False, "limited"),
    (429, b"", False, "limited"),
    (302, b"", False, "check for updates"),
    (0, b"", True, "check for updates"),
    (200, b"", True, "check for updates"),
    (200, b"not json", False, "verify"),
    (200, b"\xff", False, "verify"),
    (200, b"[" * 5000, False, "verify"),
    (200, b"[]", False, "verify"),
    (200, b"x" * 32, False, "verify"),
])
def test_check_failures_offer_retry_without_installing_or_launching(updates, monkeypatch, status, data, failed, text):
    if len(data) == 32:
        monkeypatch.setattr(updates.module, "_MAX_BYTES", 31)
    updates.window.check_for_updates()
    dialog = updates.window.update_dialog
    updates.requests[-1].finish(data, status=status, failed=failed)
    assert text in dialog.heading.text() and dialog.retry.isEnabled()
    assert not updates.visits and dialog._reply is None
    dialog.open_page.click()
    assert updates.visits == ["https://github.com/Yunushan/remote-ops-workspace/releases"]


def test_deadline_abort_size_cap_and_user_cancel_ignore_stale_results(workspace_updates):
    updates = workspace_updates
    window = updates.window
    window.check_for_updates()
    dialog = window.update_dialog
    first = updates.requests[-1]
    dialog._deadline.timeout.emit()
    assert first.aborted and "timed out" in dialog.heading.text()
    dialog.retry.click()
    second = updates.requests[-1]
    assert second is not first
    first.finished.emit()
    assert dialog._reply is second
    second.data = b"x" * second.limit
    second.readyRead.emit()
    assert second.aborted and "size limit" in dialog.detail.text()
    second.readyRead.emit()
    dialog.retry.click()
    third = updates.requests[-1]
    dialog.reject()
    assert third.aborted and dialog._reply is None
    window.check_for_updates()
    window.close()
    assert updates.requests[-1].aborted and not dialog.isVisible()


@pytest.mark.parametrize("error", [OSError, ValueError, RecursionError])
def test_unreadable_policy_stops_network_and_browser(updates, monkeypatch, error):
    ui = updates.module
    window = updates.window
    window.check_for_updates()
    dialog = window.update_dialog
    updates.requests[-1].finish(json.dumps([release()]).encode())

    def broken():
        raise error("sensitive policy contents")

    monkeypatch.setattr(ui, "enterprise_policy", SimpleNamespace(load_enterprise_policy=broken))
    dialog.open_page.click()
    assert not updates.visits and not dialog.open_page.isVisible()
    window.check_for_updates()
    assert "could not be read" in dialog.detail.text() and "sensitive" not in dialog.detail.text()
    assert len(updates.requests) == 1


@pytest.mark.parametrize("permissions_verified", [False, True])
def test_installed_policy_stops_public_checks_even_without_acl_proof(
    updates, tmp_path, monkeypatch, permissions_verified,
):
    from remote_ops_workspace import enterprise_policy

    machine = tmp_path / "machine" / "policy.json"
    machine.parent.mkdir()
    monkeypatch.setattr(enterprise_policy, "machine_enterprise_policy_path", lambda: machine)
    monkeypatch.setattr(enterprise_policy, "_require_machine_policy_permissions", lambda path: permissions_verified)
    portable = enterprise_policy.enterprise_policy_path()
    portable.parent.mkdir(parents=True, exist_ok=True)
    portable.write_text("{}", encoding="utf-8")

    # A portable workspace alone can still check on request.
    updates.window.check_for_updates()
    dialog = updates.window.update_dialog
    updates.requests[-1].finish(json.dumps([release()]).encode())
    assert dialog.open_page.isVisible()

    # Common AppData policies on Windows are active even when the portable
    # loader cannot prove the file's owner and DACL.
    machine.write_text('{"allow_user_profiles":false}', encoding="utf-8")
    policy = enterprise_policy.load_enterprise_policy()
    assert policy.active and policy.path == machine
    assert policy.machine_enforced is permissions_verified
    dialog.open_page.click()
    assert not updates.visits and "organization" in dialog.detail.text()
    dialog.retry.click()
    assert len(updates.requests) == 1 and not dialog.open_page.isVisible()
    assert not dialog.previews.isEnabled()

    machine.unlink()
    dialog.retry.click()
    assert len(updates.requests) == 2
    updates.requests[-1].finish(json.dumps([release()]).encode())
    assert dialog.previews.isEnabled() and dialog.open_page.isVisible()


def test_network_manager_can_decline_a_request(updates, monkeypatch):
    monkeypatch.setattr(updates.module.QNetworkAccessManager, "get", lambda *args: None)
    updates.window.check_for_updates()
    dialog = updates.window.update_dialog
    assert "start the check" in dialog.heading.text()
    assert dialog.retry.isEnabled() and not dialog._deadline.isActive()


def test_browser_failure_keeps_an_official_copyable_url(updates, monkeypatch):
    monkeypatch.setattr(updates.module.QDesktopServices, "openUrl", lambda url: False)
    updates.window.check_for_updates()
    dialog = updates.window.update_dialog
    updates.requests[-1].finish(json.dumps([release()]).encode())
    dialog.open_page.click()
    assert "https://github.com/Yunushan/remote-ops-workspace/releases/tag/v1.0.37" in dialog.detail.text()
