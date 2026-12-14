"""Exercise desktop RDP routing and lifetime without contacting any remote host."""

from __future__ import annotations

import os

import pytest

from remote_ops_workspace.layouts import Layout, LayoutPane
from remote_ops_workspace.models import Profile


class Client:
    def __init__(self, parent, width, height):
        assert parent and width > 0 and height > 0
        self.closed = False
        self.current = 2
        self.sizes = [(width, height)]

    def connect(self, target, width, height):
        self.target = target

    def resize(self, width, height):
        self.sizes.append((width, height))

    def state(self):
        if self.current < 0:
            raise OSError("Test transport error")
        return self.current

    def disconnect_reason(self):
        return 7

    def close(self):
        assert not self.closed
        self.closed = True


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    pytest.importorskip("PyQt6")
    from remote_ops_workspace import gui_profile_actions, gui_rdp, launcher
    from remote_ops_workspace.gui import create_main_window

    monkeypatch.setenv("QT_QPA_PLATFORM", os.getenv("QT_QPA_PLATFORM", "offscreen"))
    monkeypatch.setenv("ROW_HOME", str(tmp_path / "workspace"))
    monkeypatch.setattr(gui_rdp, "WindowsRdpClient", Client)
    monkeypatch.setattr(launcher, "_is_windows", lambda: True)
    external = []
    monkeypatch.setattr(gui_rdp, "start_launch_plan", external.append)
    monkeypatch.setattr(gui_profile_actions, "start_launch_plan", external.append)
    app, window = create_main_window(["test-rdp"], show=True)
    window.store.save([Profile("Office", "rdp", "desktop.example.invalid", port=3391, username=r"LAB\operator")])
    window.refresh_profiles()
    window.resize(1240, 820)
    app.processEvents()
    window.confirm_stop_processes = lambda *args: True
    yield app, window, external
    window.confirm_stop_processes = lambda *args: True
    window.close()
    app.processEvents()


@pytest.mark.parametrize("design", ["native", "mobaxterm", "mremoteng", "remmina", "securecrt", "termius"])
def test_default_rdp_uses_a_live_desktop_tab_in_every_design(desktop, design):
    from remote_ops_workspace.gui_rdp import RdpPane

    app, window, external = desktop
    window.set_design_preset(design)
    window.select_profile("Office")
    count = window.tabs.count()
    window.connect_selected(True)
    assert window.tabs.count() == count
    window.connect_selected(False)
    app.processEvents()
    pane = window.tabs.currentWidget()
    assert isinstance(pane, RdpPane)
    assert window.tab_role(window.tabs.currentIndex()) == "rdp"
    assert window.tabs.count() == count + 1
    assert not window.terminal_panes_in(pane)
    assert pane.surface.isVisible() and not pane.external.isVisible()
    client = pane.surface.client
    assert client.target.host == "desktop.example.invalid" and client.target.port == 3391
    assert (client.target.domain, client.target.username) == ("LAB", "operator")
    assert client.target.prompt and not client.target.clipboard
    assert "Connecting" in pane.status.text()
    pane.start()
    pane.refresh()
    assert pane.surface.client is client
    window.resize(1012, 670)
    app.processEvents()
    assert client.sizes[-1] == pane.surface.pixels()
    client.current = 1
    pane.refresh()
    pane.refresh()
    assert "Connected" in pane.status.text() and pane.property("rdpConnected")
    if design == "mremoteng":
        assert window.switch_to_mremoteng_open_connection("Office")
    window.confirm_stop_processes = lambda *args: False
    window.close_tab(window.tabs.currentIndex())
    assert pane.is_running() and not client.closed
    window.confirm_stop_processes = lambda *args: True
    window.close_tab(window.tabs.currentIndex())
    assert client.closed and not external and window.tabs.count() == count


def test_quick_connect_rdp_retries_respect_policy_and_external_is_explicit(desktop, monkeypatch):
    from remote_ops_workspace import gui_rdp

    _app, window, external = desktop
    window.set_design_preset("mobaxterm")
    window.quick_connect.setText("rdp://person@[2001:db8::5]:3399")
    window.run_quick_connect()
    pane = window.tabs.currentWidget()
    first = pane.surface.client
    assert first.target.host == "2001:db8::5" and first.target.port == 3399
    first.current = 0
    pane.refresh()
    assert first.closed and pane.surface.client is None
    assert "reason 7" in pane.detail.text()
    pane.refresh()
    pane.reconnect.click()
    second = pane.surface.client
    assert second is not first
    second.current = -1
    pane.refresh()
    assert second.closed and "transport error" in pane.detail.text()
    pane.reconnect.click()
    third = pane.surface.client
    pane.disconnect_button.click()
    assert third.closed and not pane.is_running()
    assert not external
    pane.external.click()
    assert [plan.command for plan in external] == [["mstsc", "/v:[2001:db8::5]:3399", "/prompt"]]

    def block(profile, *, surface):
        assert surface == "quick-connect"
        raise ValueError("Policy changed")

    monkeypatch.setattr(gui_rdp, "assert_profile_launch_allowed", block)
    pane.reconnect.click()
    assert "Policy changed" in pane.detail.text() and not pane.is_running()
    pane.external.click()
    assert len(external) == 1 and "Policy changed" in pane.detail.text()


def test_rdp_errors_never_silently_open_an_external_client(desktop, monkeypatch):
    from remote_ops_workspace import gui_rdp

    _app, window, external = desktop
    profile = Profile("Office", "rdp", "office.invalid", options={"remote_guard": "true"})
    window.launch_profile(profile, dry_run=False, prefix="TEST")
    pane = window.tabs.currentWidget()
    assert not pane.is_running() and "/remoteGuard" in pane.detail.text()
    pane.external.click()
    assert external[0].command[-1] == "/remoteGuard"
    assert "Opened externally" in pane.status.text()

    def failure(*_args):
        raise OSError("Windows control unavailable")

    monkeypatch.setattr(gui_rdp, "WindowsRdpClient", failure)
    window.launch_profile(window.store.get("Office"), dry_run=False, prefix="TEST")
    pane = window.tabs.currentWidget()
    assert "control unavailable" in pane.detail.text()
    monkeypatch.setattr(pane.surface, "winId", lambda: None)
    pane.start()
    assert "could not create" in pane.detail.text()
    assert len(external) == 1


def test_final_disconnect_signal_after_the_last_tab_is_removed(desktop):
    _app, window, external = desktop
    window.launch_profile(window.store.get("Office"), dry_run=False, prefix="TEST")
    pane = window.tabs.currentWidget()
    client = pane.surface.client
    window._status_message_override = None
    window.update_session_status()
    assert window.statusBar().currentMessage() == "Running process panes: 1"
    window.tabs.clear()
    assert window.tabs.count() == 0
    pane.stop()
    assert window.statusBar().currentMessage() == "No running process panes"
    assert client.closed and not external


def test_disconnect_on_close_duplicate_and_quit(desktop):
    app, window, external = desktop
    window.launch_profile(window.store.get("Office"), dry_run=False, prefix="TEST")
    first = window.tabs.currentWidget()
    first_client = first.surface.client
    window.duplicate_current_tab()
    second = window.tabs.currentWidget()
    second_client = second.surface.client
    assert second is not first and second_client is not first_client
    assert first_client.target == second_client.target
    window.confirm_stop_processes = lambda title, count: count != 2
    assert not window.close()
    assert not first_client.closed and not second_client.closed
    window.confirm_stop_processes = lambda *_args: True
    assert window.close()
    app.processEvents()
    assert first_client.closed and second_client.closed and not external


@pytest.mark.parametrize("orientation", ["grid", "vertical", "horizontal"])
def test_saved_layout_and_its_copy_keep_each_rdp_control_owned(desktop, orientation):
    from remote_ops_workspace.gui_rdp import desktop_panes

    _app, window, external = desktop
    layout = Layout("Desktops", orientation=orientation, panes=[LayoutPane(profile="Office"), LayoutPane(profile="Office")])
    window.layout_store.add(layout)
    window.refresh_layouts()
    window.layout_select.setCurrentText(layout.name)
    window.open_selected_layout()
    pages = desktop_panes(window.tabs.currentWidget())
    assert len(pages) == 2 and all(page.is_running() for page in pages)
    assert not any(plan.command[0] == "mstsc" for plan, _ in window.recent_terminal_plans)
    window.duplicate_current_tab()
    copies = desktop_panes(window.tabs.currentWidget())
    assert len(copies) == 2 and all(page.is_running() and page not in pages for page in copies)
    window.close_tab(window.tabs.currentIndex())
    assert all(page.is_running() for page in pages) and not external


def test_explicit_external_client_in_a_layout(desktop):
    from remote_ops_workspace.gui_rdp import RdpPane

    _app, window, external = desktop
    pane = RdpPane(Profile("Desk", "rdp", "desk.invalid", options={"rdp_client": "external"}))
    window.add_workspace_tab(pane, "Desk", role="layout")
    pane.start()
    assert [plan.command[0] for plan in external] == ["mstsc"] and not pane.is_running()


def test_freerdp_client_errors_and_interactive_launch(desktop, monkeypatch):
    from remote_ops_workspace import gui_profile_actions, launcher
    from remote_ops_workspace.launcher import LauncherError

    _app, window, external = desktop
    monkeypatch.setattr(launcher, "_is_windows", lambda: False)
    monkeypatch.setattr(gui_profile_actions.shutil, "which", lambda name: None)
    profile = window.store.get("Office")
    with pytest.raises(LauncherError, match="FreeRDP"):
        window.launch_profile(profile, dry_run=False, prefix="TEST")
    monkeypatch.setattr(gui_profile_actions.shutil, "which", lambda name: name if name == "xfreerdp3" else None)
    plans = []
    monkeypatch.setattr(window, "open_terminal_tab", lambda plan, **kwargs: plans.append(plan))
    window.launch_profile(profile, dry_run=False, prefix="TEST")
    assert plans[0].command[0] == "xfreerdp3" and not external
    assert plans[0].command[-1] == "/from-stdin"
