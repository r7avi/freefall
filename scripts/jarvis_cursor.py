"""Jarvis integration for the cursorfx animated pointer: the bridge from Jarvis's trusted execution
path to sanitized visual events, effects anchored at the orb, and the capture pause.

Settings, the Cursor & Effects menu and the options window come from cursorfx.controls. The engine in
scripts/cursorfx knows nothing about Jarvis.
"""

import ctypes
import sys

from cursorfx.controls import APP_MUTEX, DEFAULTS, HOTKEYS, SIZES, STATUS, STRENGTHS, TRAILS, Controls
from cursorfx.controls import hotkey_arg, hotkey_free, load

__all__ = [
    "Cursor",
    "DEFAULTS",
    "HOTKEYS",
    "SIZES",
    "STATUS",
    "STRENGTHS",
    "TRAILS",
    "hotkey_arg",
    "hotkey_free",
    "load",
]
OUR_TAG = 0x05C7D1FE  # freefall._win32.OUR_TAG: Freefall's own injected input, reported by the executor instead


def standalone_running():
    """True while the standalone CursorFX tray app owns the cursor, so Jarvis does not start a second one."""
    if sys.platform != "win32":
        return False
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.OpenMutexW.restype = ctypes.c_void_p
    handle = kernel32.OpenMutexW(0x00100000, False, APP_MUTEX)  # SYNCHRONIZE
    if handle:
        kernel32.CloseHandle(ctypes.c_void_p(handle))
        return True
    return False


class Cursor(Controls):
    def __init__(self, prefs, note, save, host=None):
        super().__init__(prefs, note, save, host=host, tag=OUR_TAG)
        self.orb = None  # (x, y) centre of the orb on screen, for searches with no visible field
        self.excluded = True  # Windows keeps the effects layer out of screenshots

    def start(self):
        if self.prefs["enabled"] and standalone_running():
            self.status = {"status": "off", "detail": "The CursorFX tray app is running and controls the cursor."}
            return
        super().start()

    def _status(self, msg):
        super()._status(msg)
        if "capture_excluded" in msg:
            self.excluded = bool(msg["capture_excluded"])

    def capture(self, active):
        """Jarvis is about to take (True) or has finished (False) screenshots. Only needed when Windows
        cannot exclude the effects layer from capture: then rendering pauses meanwhile."""
        if not self.excluded:
            self.host.send({"op": "suspend" if active else "resume", "reason": "capture"})

    def visual(self, kind, at=None, **data):
        """A sanitized visual event from Jarvis. `at="orb"` places it at the orb."""
        if not self.prefs["enabled"]:
            return
        if at == "orb" and self.orb:
            data.setdefault("x", self.orb[0])
            data.setdefault("y", self.orb[1])
        self.host.event(kind, **data)
