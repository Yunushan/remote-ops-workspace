"""Give each embedded Windows RDP control its own disposable process.

Some Windows versions retain handles after a connection even when the COM
reference count has reached zero. The control still lives inside the tab's
native window, but its remaining resources die with the helper. Spawn passes
the validated settings privately, never via a command line or a profile file.
"""

from __future__ import annotations

import json
import multiprocessing
from contextlib import closing, suppress
from time import monotonic
from typing import TYPE_CHECKING, Protocol

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication

from .windows_rdp import WindowsRdpClient

if TYPE_CHECKING:
    from .launcher import WindowsRdpSettings


class _Link(Protocol):
    def poll(self, timeout: float = 0.0) -> bool: ...
    def send_bytes(self, buffer: bytes, /) -> None: ...
    def close(self) -> None: ...


class ControlUnavailable(OSError):
    """The worker launched but Windows could not provide a usable control."""


def _serve(
    link: _Link, parent: int, width: int, height: int, target: WindowsRdpSettings | None,
) -> None:
    """Run the control on the helper's GUI thread. A closed pipe ends the session."""
    with closing(link):
        try:
            if link.poll():
                return  # Cancelled during startup.
            app = QApplication(["Remote Ops Workspace"])
            with closing(WindowsRdpClient(parent, width, height)) as client:
                last_state = -1
                if target is not None:
                    # The startup deadline must not limit time spent in a
                    # Windows-owned sign-in or certificate prompt.
                    last_state = 2
                    link.send_bytes(json.dumps([last_state, 0, ""]).encode())
                    client.connect(target, width, height)

                def update() -> None:
                    nonlocal last_state
                    try:
                        if link.poll():
                            app.quit()
                            return
                        client.fit_parent()
                        state = client.state()
                        if state != last_state:
                            reason = client.disconnect_reason() if state == 0 and target is not None else 0
                            link.send_bytes(json.dumps([state, reason, ""]).encode())
                            last_state = state
                    except (OSError, ValueError) as exc:
                        with suppress(OSError):
                            link.send_bytes(json.dumps([0, 0, str(exc)]).encode())
                        app.quit()

                timer = QTimer()
                timer.timeout.connect(update)
                timer.start(60)
                app.exec()
        except (AttributeError, OSError, ValueError) as exc:
            with suppress(OSError):
                link.send_bytes(json.dumps([0, 0, str(exc)]).encode())


class RdpHost:
    """Non-blocking session state for the workspace. A null target only tests startup."""

    def __init__(self, parent: int, width: int, height: int, target: WindowsRdpSettings | None) -> None:
        self._state = 2  # Connecting, including while the child is starting.
        self._reason = 0
        self._started = False
        self._deadline = monotonic() + 15.0
        ctx = multiprocessing.get_context("spawn")
        self._link, child = ctx.Pipe()
        with closing(child):
            self._process = ctx.Process(
                target=_serve, args=(child, parent, width, height, target), daemon=True,
            )
            try:
                self._process.start()
            except (OSError, RuntimeError, ValueError) as exc:
                self._link.close()
                self._process.close()
                raise OSError("Windows could not start the Remote Desktop host.") from exc

    def state(self) -> int:
        try:
            if self._link.poll():
                self._state, self._reason, error = json.loads(self._link.recv_bytes(4096))
                self._started = True
                if error:
                    raise ControlUnavailable(error)
            elif not self._started and monotonic() > self._deadline:
                raise TimeoutError("The Remote Desktop host did not start in time.")
        except (BrokenPipeError, EOFError, ValueError) as exc:
            raise OSError("The Remote Desktop host closed unexpectedly.") from exc
        return self._state

    def disconnect_reason(self) -> int:
        return self._reason

    def close(self) -> None:
        if not self._link.closed:
            self._link.close()
            # Do not wait on the GUI thread. Destroying a child window can
            # synchronously send messages to the parent window.
            QTimer.singleShot(1500, lambda: self._reap())

    def _reap(self) -> None:
        if self._process.is_alive():
            # A blocked native credential prompt must not leave an orphan.
            self._process.terminate()
            QTimer.singleShot(100, lambda: self._reap())
        else:
            self._process.close()
