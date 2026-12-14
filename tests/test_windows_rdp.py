"""Exercise the Windows RDP adapter without requiring Windows or an RDP server."""

from __future__ import annotations

import ctypes as ct
from types import SimpleNamespace

import pytest

from remote_ops_workspace import launcher
from remote_ops_workspace import windows_rdp as native
from remote_ops_workspace.launcher import LauncherError, WindowsRdpSettings
from remote_ops_workspace.models import Profile


@pytest.fixture
def windows(monkeypatch):
    monkeypatch.setattr(launcher, "_is_windows", lambda: True)


def plan(**changes):
    return launcher.build_launch_plan(Profile("Desktop", "rdp", **{"host": "pc.invalid", **changes}))


def test_windows_tab_uses_the_validated_endpoint_and_account(windows):
    built = plan(host="[2001:db8::1]", port=3390, username=r"LAB\operator", options={
        "geometry": "1550x850", "admin": "true", "clipboard": "on", "cert": "deny",
    })
    assert built.windows_rdp == WindowsRdpSettings(
        "2001:db8::1", 3390, username="operator", domain="LAB", width=1550, height=850,
        admin=True, prompt=True, clipboard=True, strict_certificate=True,
    )
    assert built.command == ["mstsc", "/v:[2001:db8::1]:3390", "/w:1550", "/h:850", "/admin", "/prompt"]
    assert "operator" not in built.printable()
    assert plan().windows_rdp == WindowsRdpSettings("pc.invalid", 3389)
    explicit = plan(username="operator", options={"domain": "LAB", "prompt": "false", "rdp_client": "tab"})
    assert explicit.windows_rdp == WindowsRdpSettings("pc.invalid", 3389, username="operator", domain="LAB")
    assert plan(options={"rdp_client": "external"}).windows_rdp is None
    assert launcher.protocol_clients(include_plugins=False)["rdp"] == ["mstsc"]
    with pytest.raises(LauncherError, match="rdp_client"):
        plan(options={"rdp_client": "custom.exe"})
    with pytest.raises(LauncherError, match="hostname"):
        plan(host="user@pc.invalid")


def test_restricted_windows_options_never_downgrade_silently(windows):
    built = plan(username="operator", options={"remote_guard": "true", "multimon": "true", "fullscreen": "true"})
    assert built.windows_rdp.external_options == ("/f", "/multimon", "/remoteGuard")
    assert "/prompt" not in built.command
    assert plan(options={"security": "rdp", "legacy_target": "windows-xp-32",
                         "allow_legacy_rdp_security": "true"}).windows_rdp.external_options == ("legacy RDP security",)


def test_external_launch_uses_only_the_windows_client(windows, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(launcher.subprocess, "Popen", calls.append)
    monkeypatch.setenv("SystemRoot", "relative")
    built = plan(options={"rdp_client": "external"})
    with pytest.raises(LauncherError, match="Remote Desktop Connection"):
        launcher.start_launch_plan(built)
    monkeypatch.setenv("SystemRoot", str(tmp_path))
    with pytest.raises(LauncherError, match="mstsc"):
        launcher.start_launch_plan(built)
    for directory in ("System32", "Sysnative"):
        path = tmp_path / directory / "mstsc.exe"
        path.parent.mkdir()
        path.touch()
        launcher.start_launch_plan(built)
        assert calls[-1] == [str(path), "/v:pc.invalid:3389"]
        assert built.command[0] == "mstsc"


@pytest.mark.parametrize("client", ["xfreerdp3", "wlfreerdp3"])
def test_versioned_freerdp_is_available_for_launch_and_diagnosis(monkeypatch, client):
    monkeypatch.setattr(launcher, "_is_windows", lambda: False)
    monkeypatch.setattr(launcher.shutil, "which", lambda name: name if name == client else None)
    assert plan().command[:2] == [client, "/v:pc.invalid:3389"]
    assert client in launcher.protocol_clients(include_plugins=False)["rdp"]


def test_native_function_binding_and_vtable_call(monkeypatch):
    function = SimpleNamespace()
    library = SimpleNamespace(Member=function)
    monkeypatch.setattr(ct, "WinDLL", lambda name, winmode: library if winmode == 0x800 else None, raising=False)
    assert native._bind("system.dll", "Member", ct.c_int, ct.c_int) is function
    assert function.argtypes == (ct.c_int,)
    assert function.restype is ct.c_int
    # Use a genuine C callback with a synthetic single-entry table on every platform.
    monkeypatch.setattr(ct, "WINFUNCTYPE", ct.CFUNCTYPE, raising=False)
    callback = ct.CFUNCTYPE(ct.c_int32, ct.c_void_p, ct.c_int32)(lambda _this, value: value + 1)
    table = (ct.c_void_p * 1)(ct.cast(callback, ct.c_void_p))
    obj = ct.cast(ct.pointer(ct.pointer(table)), ct.c_void_p)
    assert native._call(obj, 0, (ct.c_int32,), 4) == 5


def test_automation_handles_typed_values_and_releases_temporary_arguments(monkeypatch):
    cleared = []
    allocated = []
    output = (native._VT_I2, 2)
    calls = []

    def bind(_library, name, *_args):
        def allocate(value):
            allocated.append(value)
            return 501 if value else None

        return allocate if name == "SysAllocString" else lambda value: cleared.append(value._obj.kind)

    def invoke(obj, slot, types, *args):
        if slot == 0:
            args[-1]._obj.value = 61
        elif slot == 6:
            params = args[4]._obj
            if params.count:
                v = params.args[0]
                calls.append((v.kind, v.value.short, params.names[0]))
            out = args[5]._obj
            out.kind, out.value.number = output
        return 0

    monkeypatch.setattr(native, "_bind", bind)
    monkeypatch.setattr(native, "_call", invoke)
    automation = native._Automation()
    obj = ct.c_void_p(123)
    assert automation.invoke(obj, "Connected") == 2
    output = (native._VT_I4, 42)
    assert automation.invoke(obj, "ExtendedDisconnectReason") == 42
    output = (native._VT_DISPATCH, 62)
    assert automation.invoke(obj, "AdvancedSettings9").value == 61
    output = (0, 0)
    with pytest.raises(OSError, match="Unexpected Remote Desktop"):
        automation.invoke(obj, "Connected")
    for value in (True, False, 3390, "Test"):
        automation.invoke(obj, "Setting", native._PUT, value)
    assert calls == [(11, -1, -3), (11, 0, -3), (3, 3390, -3), (8, 501, -3)]
    assert allocated == ["Test"]
    assert len(cleared) == 16
    with pytest.raises(OSError, match="allocate"):
        automation.invoke(obj, "Server", native._PUT, "")


@pytest.fixture
def api(monkeypatch):
    calls = []
    returns = {"AtlAxWinInit": 1, "CreateWindowExW": 202}
    settings = {}

    def bind(_lib, name, *_args):
        def call(*args):
            calls.append((name, args))
            if name == "AtlAxGetControl":
                args[-1]._obj.value = 47
            if name == "GetClientRect":
                args[1][2], args[1][3] = 1000, 640
            return returns.get(name, 0)

        return call

    def method(obj, slot, _types, *args):
        calls.append((slot, obj.value))
        if slot == 0:
            args[-1]._obj.value = 66
        return returns.get(slot, 0)

    def automation(_self, obj, name, flag=native._GET, value=None):
        calls.append((name, flag))
        if flag == native._PUT:
            settings[name] = value
        if name == "AdvancedSettings9":
            return ct.c_void_p(81)
        if name == "Disconnect" and returns.get("Disconnect"):
            raise OSError("already disconnected")
        return returns.get(name, 0)

    monkeypatch.setattr(native, "_bind", bind)
    monkeypatch.setattr(native, "_call", method)
    monkeypatch.setattr(native._Automation, "invoke", automation)
    return calls, returns, settings


@pytest.mark.parametrize("strict", [True, False])
def test_native_connection_security_and_cleanup(api, strict):
    calls, returns, settings = api
    client = native.WindowsRdpClient(201, 800, 600)
    target = WindowsRdpSettings(
        "rdp.invalid", 3390, username="operator" if strict else "", domain="OFFICE" if strict else "",
        width=1280 if strict else None, height=900 if strict else None,
        clipboard=strict, strict_certificate=strict, prompt=strict,
    )
    client.connect(target, 0, 12000)
    assert settings["AuthenticationLevel"] == (1 if strict else 2)
    assert settings["EnableCredSspSupport"] is True
    assert settings["SmartSizing"] is True
    assert settings["RedirectClipboard"] is strict
    assert not any(settings[k] for k in ("RedirectPrinters", "RedirectDrives", "RedirectDevices", "RedirectPorts"))
    assert settings["DesktopWidth"] == (1280 if strict else 640)
    assert settings["DesktopHeight"] == (900 if strict else 8192)
    assert settings["RDPPort"] == 3390
    assert ("UserName" in settings) is strict and ("Domain" in settings) is strict
    assert ((19, 66) in calls) is strict
    assert ("Connect", 1) in calls
    returns.update(Connected=2, ExtendedDisconnectReason=7, Disconnect=strict)
    assert client.state() == 2 and client.disconnect_reason() == 7
    with pytest.raises(OSError, match="no longer available"):
        client.fit_parent()
    returns["GetClientRect"] = 1
    with pytest.raises(OSError, match="could not resize"):
        client.fit_parent()
    returns["MoveWindow"] = 1
    client.fit_parent()
    assert calls[-1] == ("MoveWindow", (202, 0, 0, 1000, 640, True))
    client.fit_parent()
    assert calls[-1][0] == "GetClientRect"
    client.close()
    client.close()
    assert [x[0] for x in calls[-4:]] == ["Disconnect", 2, "DestroyWindow", "OleUninitialize"]


@pytest.mark.parametrize("failure", ["OleInitialize", "AtlAxWinInit", "CreateWindowExW", "AtlAxGetControl", 0])
def test_native_setup_unwinds_partial_resources(api, failure):
    calls, returns, _settings = api
    returns[failure] = 0 if failure in {"AtlAxWinInit", "CreateWindowExW"} else -1
    with pytest.raises(OSError):
        native.WindowsRdpClient(27, 640, 480)
    names = [item[0] for item in calls]
    assert ("OleUninitialize" in names) is (failure != "OleInitialize")
    assert ("DestroyWindow" in names) is (failure in {"AtlAxGetControl", 0})
    assert (2 in names) is (failure == 0)


def test_failed_credential_prompt_does_not_connect(api):
    calls, returns, _settings = api
    returns[19] = -1
    client = native.WindowsRdpClient(209, 800, 600)
    with pytest.raises(OSError, match="credential prompt"):
        client.connect(WindowsRdpSettings("desk.invalid", 3389, prompt=True), 800, 600)
    assert ("Connect", 1) not in calls
    assert calls[-1] == (2, 66)
    client.close()
