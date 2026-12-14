"""Host the system Remote Desktop control in a Windows child window.

All calls, including disposal, run on the owning Qt GUI thread. Only the
Microsoft control's fixed class ID and fixed Automation members are used.
No credential or COM registration is written by the workspace.
"""

from __future__ import annotations

import ctypes as ct
from contextlib import ExitStack, suppress
from typing import Any, cast
from uuid import UUID

from .launcher import WindowsRdpSettings

# MsRdpClient9NotSafeForScripting is the desktop-only control. Never accept a
# ProgID, URL, class ID or Automation method name from a profile.
_CONTROL = "{8B918B82-7985-4C24-89DF-C33AD2BBFBCD}"
_IDISPATCH = UUID("00020400-0000-0000-c000-000000000046").bytes_le
_NON_SCRIPTABLE3 = UUID("B3378D90-0728-45C7-8ED7-B6159FB92219").bytes_le
_IID_NULL = bytes(16)
_PTR = ct.c_void_p
_LONG = ct.c_int32
_UINT = ct.c_uint32
_WORD = ct.c_uint16
_WSTR = ct.c_wchar_p
_VT_I2, _VT_I4, _VT_BSTR, _VT_DISPATCH, _VT_BOOL = 2, 3, 8, 9, 11
_METHOD, _GET, _PUT = 1, 2, 4


class _Value(ct.Union):
    _fields_ = [
        ("number", _LONG), ("short", ct.c_int16), ("pointer", _PTR),
        ("record", _PTR * 2),  # VARIANT includes a two-pointer record on 64-bit.
    ]


class _Variant(ct.Structure):
    _fields_ = [("kind", _WORD), ("reserved", _WORD * 3), ("value", _Value)]


class _Params(ct.Structure):
    _fields_ = [
        ("args", ct.POINTER(_Variant)), ("names", ct.POINTER(_LONG)),
        ("count", _UINT), ("named", _UINT),
    ]


def _check(result: int, operation: str) -> None:
    if result < 0:
        raise OSError(f"Remote Desktop {operation} failed (0x{result & 0xFFFFFFFF:08X})")


def _bind(library: str, name: str, result: Any, *args: Any) -> Any:
    # LOAD_LIBRARY_SEARCH_SYSTEM32 excludes the application and working directories.
    dll = cast(Any, ct).WinDLL(library, winmode=0x800)
    function = getattr(dll, name)
    function.restype = result
    function.argtypes = args
    return function


def _call(interface: _PTR, slot: int, types: tuple[Any, ...], *args: Any) -> int:
    """Call a fixed IUnknown or IDispatch vtable slot using the Windows ABI."""
    address = ct.cast(interface, ct.POINTER(ct.POINTER(_PTR)))[0][slot]
    function = cast(Any, ct).WINFUNCTYPE(_LONG, _PTR, *types)(address)
    return int(function(interface, *args))


def _release(interface: _PTR) -> None:
    _call(interface, 2, ())


def _query_interface(interface: _PTR, iid: bytes = _IDISPATCH) -> _PTR:
    result = _PTR()
    _check(_call(interface, 0, (_PTR, _PTR), iid, ct.byref(result)), "QueryInterface")
    return result


class _Automation:
    """The small subset of IDispatch used by the desktop control."""

    def __init__(self) -> None:
        self.allocate = _bind("oleaut32.dll", "SysAllocString", _PTR, _WSTR)
        self.clear = _bind("oleaut32.dll", "VariantClear", _LONG, _PTR)

    def _argument(self, value: str | bool | int) -> _Variant:
        arg = _Variant()
        if isinstance(value, str):
            arg.kind = _VT_BSTR
            arg.value.pointer = self.allocate(value)
            if not arg.value.pointer:
                raise OSError("Could not allocate the Remote Desktop setting")
        elif isinstance(value, bool):
            arg.kind = _VT_BOOL
            arg.value.short = -int(value)  # VARIANT_TRUE is -1.
        else:
            arg.kind = _VT_I4
            arg.value.number = value
        return arg

    def invoke(
        self, obj: _PTR, name: str, flag: int = _GET, value: str | bool | int | None = None,
    ) -> Any:
        member = _LONG()
        _check(_call(
            obj, 5, (_PTR, _PTR, _UINT, _UINT, _PTR),
            _IID_NULL, ct.byref(_WSTR(name)), 1, 0x400, ct.byref(member),
        ), name)
        result = _Variant()
        argument = _Variant()
        params = _Params()
        if value is not None:
            argument = self._argument(value)
            # DISPID_PROPERTYPUT is the single named argument of a property write.
            params = _Params(ct.pointer(argument), ct.pointer(_LONG(-3)), 1, 1)
        try:
            _check(_call(
                obj, 6, (_LONG, _PTR, _UINT, _WORD, _PTR, _PTR, _PTR, _PTR),
                member, _IID_NULL, 0x400, flag, ct.byref(params), ct.byref(result), None, None,
            ), name)
            if flag != _GET:
                return None
            if result.kind == _VT_DISPATCH and result.value.pointer:
                # Own a reference independently of VariantClear below.
                return _query_interface(_PTR(result.value.pointer))
            if result.kind == _VT_I2:
                return result.value.short
            if result.kind == _VT_I4:
                return result.value.number
            raise OSError(f"Unexpected Remote Desktop result for {name}")
        finally:
            self.clear(ct.byref(argument))
            self.clear(ct.byref(result))


class WindowsRdpClient:
    """Own the native child, control reference and apartment in reverse release order."""

    def __init__(self, parent: int, width: int, height: int) -> None:
        self._automation = _Automation()
        self._parent = parent
        self._size = (width, height)
        self._rect = _bind("user32.dll", "GetClientRect", _LONG, _PTR, _PTR)
        self._move = _bind("user32.dll", "MoveWindow", _LONG, _PTR, _LONG, _LONG, _LONG, _LONG, _LONG)
        initialize = _bind("ole32.dll", "OleInitialize", _LONG, _PTR)
        uninitialize = _bind("ole32.dll", "OleUninitialize", None)
        init_host = _bind("atl.dll", "AtlAxWinInit", _LONG)
        get_control = _bind("atl.dll", "AtlAxGetControl", _LONG, _PTR, _PTR)
        create = _bind(
            "user32.dll", "CreateWindowExW", _PTR, _UINT, _WSTR, _WSTR, _UINT,
            _LONG, _LONG, _LONG, _LONG, _PTR, _PTR, _PTR, _PTR,
        )
        destroy = _bind("user32.dll", "DestroyWindow", _LONG, _PTR)
        with ExitStack() as resources:
            _check(initialize(None), "initialization")
            resources.callback(uninitialize)
            if not init_host():
                raise OSError("Windows could not initialize the Remote Desktop host")
            # WS_CHILD | WS_VISIBLE | WS_CLIPSIBLINGS | WS_CLIPCHILDREN | WS_TABSTOP
            self._window = create(0, "AtlAxWin", _CONTROL, 0x56010000, 0, 0, width, height, parent, None, None, None)
            if not self._window:
                raise OSError("The Windows Remote Desktop control is unavailable")
            resources.callback(destroy, self._window)
            unknown = _PTR()
            _check(get_control(self._window, ct.byref(unknown)), "control creation")
            try:
                self._control = _query_interface(unknown)
            finally:
                _release(unknown)
            resources.callback(_release, self._control)
            self._resources = resources.pop_all()

    def connect(self, target: WindowsRdpSettings, width: int, height: int) -> None:
        invoke = self._automation.invoke
        invoke(self._control, "Server", _PUT, target.host)
        if target.username:
            invoke(self._control, "UserName", _PUT, target.username)
        if target.domain:
            invoke(self._control, "Domain", _PUT, target.domain)
        invoke(self._control, "DesktopWidth", _PUT, target.width or max(640, min(width, 8192)))
        invoke(self._control, "DesktopHeight", _PUT, target.height or max(480, min(height, 8192)))
        invoke(self._control, "ColorDepth", _PUT, 32)
        settings = invoke(self._control, "AdvancedSettings9")
        try:
            # Require a trusted server when requested. Otherwise let Windows
            # display its certificate prompt. Never suppress authentication.
            for key, value in (
                ("RDPPort", target.port), ("AuthenticationLevel", 1 if target.strict_certificate else 2),
                ("EnableCredSspSupport", True), ("SmartSizing", True),
                ("ConnectToAdministerServer", target.admin), ("RedirectClipboard", target.clipboard),
                ("RedirectDrives", False), ("RedirectPrinters", False), ("RedirectPorts", False),
                ("RedirectDevices", False), ("RedirectSmartCards", False), ("EnableAutoReconnect", False),
            ):
                invoke(settings, key, _PUT, value)
        finally:
            _release(settings)
        if target.prompt:
            # IMsRdpClientNonScriptable3::put_PromptForCredentials(VARIANT_BOOL).
            # Windows owns the dialog. No password is collected by this process.
            security = _query_interface(self._control, _NON_SCRIPTABLE3)
            try:
                _check(_call(security, 19, (ct.c_int16,), -1), "credential prompt")
            finally:
                _release(security)
        invoke(self._control, "Connect", _METHOD)
        self._resources.callback(self._disconnect)

    def _disconnect(self) -> None:
        # Windows may already have disconnected while the close prompt was open.
        with suppress(OSError):
            self._automation.invoke(self._control, "Disconnect", _METHOD)

    def fit_parent(self) -> None:
        """Read physical pixels in the child, so resizing never blocks the main UI."""
        rect = (_LONG * 4)()
        if not self._rect(self._parent, rect):
            raise OSError("The Remote Desktop tab is no longer available.")
        size = max(1, rect[2]), max(1, rect[3])
        if self._size != size:
            if not self._move(self._window, 0, 0, *size, True):
                raise OSError("Windows could not resize the Remote Desktop control.")
            self._size = size

    def state(self) -> int:
        return int(self._automation.invoke(self._control, "Connected"))

    def disconnect_reason(self) -> int:
        return int(self._automation.invoke(self._control, "ExtendedDisconnectReason"))

    def close(self) -> None:
        self._resources.close()
