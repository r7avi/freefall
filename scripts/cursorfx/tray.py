"""A notification area (system tray) icon through ctypes. Create it on the Tk thread: Tk's event loop
dispatches this window's messages. Clicks are queued for the caller to handle outside the window
procedure, and an Explorer restart re-adds the icon.
"""

import ctypes
import queue
from ctypes import wintypes

from . import win32 as w

shell32 = ctypes.WinDLL("shell32", use_last_error=True)
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP = 0x1, 0x2, 0x4
CALLBACK = w.WM_APP + 77
WM_LBUTTONUP, WM_RBUTTONUP, WM_CLOSE_APP = 0x0202, 0x0205, w.WM_APP + 78
IMAGE_ICON = 1
CLASS = "cursorfx.tray"


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", ctypes.c_byte * 16),
        ("hBalloonIcon", wintypes.HICON),
    ]


shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
shell32.Shell_NotifyIconW.restype = wintypes.BOOL
w.user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
w.user32.RegisterWindowMessageW.restype = wintypes.UINT
w.user32.SetForegroundWindow.argtypes = [wintypes.HWND]
w.user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
w.user32.FindWindowW.restype = wintypes.HWND
w.user32.DestroyIcon.argtypes = [wintypes.HICON]


def reveal_running():
    """Ask an already running tray app to open its menu. True when one was found."""
    hwnd = w.user32.FindWindowW(CLASS, None)
    if hwnd:
        w.user32.PostMessageW(hwnd, CALLBACK, 0, WM_LBUTTONUP)
        return True
    return False


class Tray:
    def __init__(self, tip, icon_path):
        self.events = queue.Queue()  # "menu" (x, y) or "exit"
        self.created = w.user32.RegisterWindowMessageW("TaskbarCreated")
        self.instance = w.kernel32.GetModuleHandleW(None)
        self._proc = w.WNDPROC(self._wndproc)
        wc = w.WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(wc)
        wc.lpfnWndProc = self._proc
        wc.hInstance = self.instance
        wc.lpszClassName = CLASS
        w.user32.RegisterClassExW(ctypes.byref(wc))
        self.hwnd = w.user32.CreateWindowExW(0, CLASS, tip, 0, 0, 0, 0, 0, None, None, self.instance, None)
        if not self.hwnd:
            raise OSError(ctypes.get_last_error(), "could not create the tray window")
        self.tip = tip
        self.icon = None
        self.set_icon(icon_path)
        self.add()

    def _data(self, flags=NIF_MESSAGE | NIF_ICON | NIF_TIP):
        d = NOTIFYICONDATAW()
        d.cbSize = ctypes.sizeof(d)
        d.hWnd, d.uID, d.uFlags = self.hwnd, 1, flags
        d.uCallbackMessage = CALLBACK
        d.hIcon = self.icon
        d.szTip = self.tip[:127]
        return d

    def add(self):
        self.present = bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self._data())))
        return self.present

    def set_icon(self, path, tip=None):
        old = self.icon
        self.icon = w.user32.LoadImageW(None, str(path), IMAGE_ICON, 0, 0, w.LR_LOADFROMFILE) or old
        if tip:
            self.tip = tip
        if getattr(self, "present", False):
            shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(self._data()))
        if old and old != self.icon:
            w.user32.DestroyIcon(old)

    def _wndproc(self, hwnd, msg, wp, lp):
        try:
            if msg == self.created:
                self.add()  # Explorer restarted
            elif msg == CALLBACK and (lp & 0xFFFF) in (WM_LBUTTONUP, WM_RBUTTONUP):
                w.user32.SetForegroundWindow(hwnd)  # so the menu closes when you click elsewhere
                pt = wintypes.POINT()
                w.user32.GetCursorPos(ctypes.byref(pt))
                self.events.put(("menu", (pt.x, pt.y)))
            elif msg == WM_CLOSE_APP or msg == 0x0010:  # WM_CLOSE
                self.events.put(("exit", None))
                return 0
            elif msg == 0x0016 and wp:  # WM_ENDSESSION: Windows is signing out
                self.events.put(("exit", None))
        except Exception:
            pass
        return w.user32.DefWindowProcW(hwnd, msg, wp, lp)

    def close(self):
        if self.hwnd:
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._data(0)))
            w.user32.DestroyWindow(self.hwnd)
            self.hwnd = None
        if self.icon:
            w.user32.DestroyIcon(self.icon)
            self.icon = None
        w.user32.UnregisterClassW(CLASS, self.instance)
