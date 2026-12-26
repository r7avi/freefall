"""Find and arrange top-level windows by process and window identity.

Window changes use ShowWindow and SetWindowPos only. No mouse or keyboard input is injected,
and no window is ever closed here: closing stays with the safety-gated desktop task. Every
change is read back from Windows before it is reported as done.
"""

import os
import re
import sys
from dataclasses import dataclass
from time import sleep

# Spoken names to executable names. Store apps run inside ApplicationFrameHost, so they also match by title.
ALIASES = {
    "chrome": ("chrome.exe",),
    "google chrome": ("chrome.exe",),
    "edge": ("msedge.exe",),
    "microsoft edge": ("msedge.exe",),
    "notepad": ("notepad.exe",),
    "calculator": ("calculatorapp.exe", "calc.exe"),
    "file explorer": ("explorer.exe",),
    "explorer": ("explorer.exe",),
    "spotify": ("spotify.exe",),
    "word": ("winword.exe",),
    "excel": ("excel.exe",),
    "powerpoint": ("powerpnt.exe",),
    "outlook": ("outlook.exe", "olk.exe"),
    "teams": ("ms-teams.exe", "teams.exe"),
    "vs code": ("code.exe",),
    "visual studio code": ("code.exe",),
    "code": ("code.exe",),
    "whatsapp": ("whatsapp.exe", "whatsapp.root.exe"),
    "discord": ("discord.exe",),
    "slack": ("slack.exe",),
    "firefox": ("firefox.exe",),
    "terminal": ("windowsterminal.exe",),
    "settings": ("systemsettings.exe",),
    "paint": ("mspaint.exe",),
    "ms paint": ("mspaint.exe",),
    "microsoft paint": ("mspaint.exe",),
}
BROWSERS = {"chrome.exe": "Chrome", "msedge.exe": "Edge"}
# Shell surfaces that look like windows but are not apps. Store apps stay: they live in ApplicationFrameHost.
SHELL = {"shellexperiencehost.exe", "searchhost.exe", "startmenuexperiencehost.exe", "textinputhost.exe"}


@dataclass(frozen=True)
class Window:
    hwnd: int
    pid: int
    exe: str
    title: str
    rect: tuple = (0, 0, 0, 0)  # visible frame: left, top, right, bottom, in physical pixels
    minimized: bool = False
    maximized: bool = False

    @property
    def label(self):
        title = " ".join(self.title.split())
        return title if len(title) <= 48 else title[:45].rsplit(" ", 1)[0] + "..."


def fold(text):
    return " ".join(re.sub(r"[^\w+ ]", " ", (text or "").lower()).split())


def score(window, name):
    """How well a spoken name matches a window: 0 means not at all."""
    spoken = fold(name)
    if not spoken:
        return 0
    stem = window.exe.lower().removesuffix(".exe")
    if window.exe.lower() in ALIASES.get(spoken, ()):
        return 100
    if spoken.replace(" ", "") == stem:
        return 100
    if len(spoken) < 3:
        return 0
    if stem.startswith(spoken.replace(" ", "")):
        return 60
    title = fold(window.title)
    if re.search(r"(?:^| )" + re.escape(spoken) + r"(?: |$)", title):
        # Browser tabs carry page titles: a page called "Spotify" is not the Spotify app.
        return 15 if window.exe.lower() in BROWSERS else 40
    return 0


class Win32:
    """The few user32 and dwmapi calls Jarvis needs, through ctypes."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        self.ctypes, self.wintypes = ctypes, wintypes
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.dwm = ctypes.WinDLL("dwmapi")
        u = self.user32
        self.enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        self.monitor_proc = ctypes.WINFUNCTYPE(
            wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM
        )
        u.EnumWindows.argtypes = [self.enum_proc, wintypes.LPARAM]
        u.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.c_void_p, self.monitor_proc, wintypes.LPARAM]
        for name in ("IsWindowVisible", "IsIconic", "IsZoomed", "IsWindow", "GetWindowTextLengthW"):
            getattr(u, name).argtypes = [wintypes.HWND]
        u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        u.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
        u.GetWindow.restype = wintypes.HWND
        u.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        u.GetWindowThreadProcessId.restype = wintypes.DWORD
        u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        u.GetForegroundWindow.restype = wintypes.HWND
        u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        u.SetForegroundWindow.argtypes = [wintypes.HWND]
        u.BringWindowToTop.argtypes = [wintypes.HWND]
        u.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
        u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND] + [ctypes.c_int] * 4 + [wintypes.UINT]
        u.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        u.MonitorFromWindow.restype = wintypes.HMONITOR
        self.dwm.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        k = self.kernel32
        k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k.OpenProcess.restype = wintypes.HANDLE
        k.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD),
        ]
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        k.GetCurrentThreadId.restype = wintypes.DWORD

        class MonitorInfo(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD),
            ]

        self.MonitorInfo = MonitorInfo
        u.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MonitorInfo)]

    def _pid(self, hwnd):
        pid = self.wintypes.DWORD()
        self.user32.GetWindowThreadProcessId(hwnd, self.ctypes.byref(pid))
        return pid.value

    def _exe(self, pid):
        handle = self.kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ""
        try:
            size = self.wintypes.DWORD(1024)
            buf = self.ctypes.create_unicode_buffer(size.value)
            if not self.kernel32.QueryFullProcessImageNameW(handle, 0, buf, self.ctypes.byref(size)):
                return ""
            return buf.value.rsplit("\\", 1)[-1].lower()
        finally:
            self.kernel32.CloseHandle(handle)

    def _frame(self, hwnd):
        rect = self.wintypes.RECT()
        # DWMWA_EXTENDED_FRAME_BOUNDS: the visible frame, without the invisible resize borders.
        if self.dwm.DwmGetWindowAttribute(hwnd, 9, self.ctypes.byref(rect), self.ctypes.sizeof(rect)) != 0:
            self.user32.GetWindowRect(hwnd, self.ctypes.byref(rect))
        return rect.left, rect.top, rect.right, rect.bottom

    def _outer(self, hwnd):
        rect = self.wintypes.RECT()
        self.user32.GetWindowRect(hwnd, self.ctypes.byref(rect))
        return rect.left, rect.top, rect.right, rect.bottom

    def _cloaked(self, hwnd):
        value = self.ctypes.c_int(0)
        self.dwm.DwmGetWindowAttribute(hwnd, 14, self.ctypes.byref(value), 4)  # DWMWA_CLOAKED
        return bool(value.value)

    def read(self, hwnd):
        """The window's current state, or None when it is gone or not a taskbar window."""
        u = self.user32
        if not u.IsWindow(hwnd) or not u.IsWindowVisible(hwnd) or self._cloaked(hwnd):
            return None
        style = u.GetWindowLongW(hwnd, -20)  # GWL_EXSTYLE
        if (u.GetWindow(hwnd, 4) or style & 0x80) and not style & 0x40000:  # owned or tool, unless app window
            return None
        length = u.GetWindowTextLengthW(hwnd)
        if not length:
            return None
        buf = self.ctypes.create_unicode_buffer(length + 1)
        u.GetWindowTextW(hwnd, buf, length + 1)
        pid = self._pid(hwnd)
        return Window(
            hwnd=int(hwnd),
            pid=pid,
            exe=self._exe(pid),
            title=buf.value,
            rect=self._frame(hwnd),
            minimized=bool(u.IsIconic(hwnd)),
            maximized=bool(u.IsZoomed(hwnd)),
        )

    def windows(self):
        """Taskbar windows, topmost first."""
        handles = []
        self.user32.EnumWindows(self.enum_proc(lambda hwnd, _: handles.append(hwnd) or True), 0)
        return [w for w in map(self.read, handles) if w is not None]

    def monitors(self):
        """Work areas left to right, as (left, top, right, bottom, primary)."""
        found = []

        def visit(handle, _dc, _rect, _data):
            info = self.MonitorInfo()
            info.cbSize = self.ctypes.sizeof(info)
            if self.user32.GetMonitorInfoW(handle, self.ctypes.byref(info)):
                r = info.rcWork
                found.append((r.left, r.top, r.right, r.bottom, bool(info.dwFlags & 1)))
            return True

        self.user32.EnumDisplayMonitors(None, None, self.monitor_proc(visit), 0)
        return sorted(found, key=lambda m: (m[0], m[1]))

    def foreground(self):
        return int(self.user32.GetForegroundWindow() or 0)

    def show(self, hwnd, command):
        self.user32.ShowWindow(hwnd, command)

    def place(self, hwnd, rect):
        """Move the visible frame to rect, allowing for the invisible borders around it."""
        frame, outer = self._frame(hwnd), self._outer(hwnd)
        left, top = rect[0] - (frame[0] - outer[0]), rect[1] - (frame[1] - outer[1])
        width = rect[2] - rect[0] + (frame[0] - outer[0]) + (outer[2] - frame[2])
        height = rect[3] - rect[1] + (frame[1] - outer[1]) + (outer[3] - frame[3])
        self.user32.SetWindowPos(hwnd, None, left, top, width, height, 0x0004 | 0x0010)  # NOZORDER, NOACTIVATE

    def focus(self, hwnd):
        """Bring a window forward. Windows may refuse, so the caller reads the result back."""
        u, k = self.user32, self.kernel32
        if u.IsIconic(hwnd):
            u.ShowWindow(hwnd, 9)  # SW_RESTORE
        if u.SetForegroundWindow(hwnd):
            return
        me, front = k.GetCurrentThreadId(), u.GetForegroundWindow()
        theirs = u.GetWindowThreadProcessId(front, None) if front else 0
        attached = bool(theirs) and theirs != me and bool(u.AttachThreadInput(me, theirs, True))
        try:
            u.BringWindowToTop(hwnd)
            u.SetForegroundWindow(hwnd)
        finally:
            if attached:
                u.AttachThreadInput(me, theirs, False)


SW_MINIMIZE, SW_MAXIMIZE, SW_RESTORE = 6, 3, 9


def centre(rect):
    return (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2


def monitor_of(rect, monitors):
    """Index of the work area holding the window's centre, or the nearest one."""
    x, y = centre(rect)
    best, distance = 0, None
    for i, (left, top, right, bottom, _) in enumerate(monitors):
        dx = max(left - x, 0, x - right)
        dy = max(top - y, 0, y - bottom)
        if distance is None or dx * dx + dy * dy < distance:
            best, distance = i, dx * dx + dy * dy
    return best


def close_to(a, b, slack=12):
    return all(abs(p - q) <= slack for p, q in zip(a, b))


class Desk:
    """Window operations with read-back. `api` is Win32 on a PC and a fake in tests."""

    def __init__(self, api=None, own_pid=None, wait=sleep):
        self._api = api
        self.own = own_pid if own_pid is not None else os.getpid()
        self.wait = wait

    @property
    def api(self):
        if self._api is None:
            if sys.platform != "win32":
                raise OSError("Window control needs Windows")
            self._api = Win32()
        return self._api

    def windows(self):
        """Other apps' windows. Jarvis's own orb, panels and cards are never targets."""
        return [
            w
            for w in self.api.windows()
            if w.pid != self.own
            and w.exe not in SHELL
            and not (w.exe == "explorer.exe" and w.title == "Program Manager")
        ]

    def find(self, name):
        """Best-matching windows for a spoken name, topmost first. Several means ask which."""
        scored = [(score(w, name), w) for w in self.windows()]
        best = max((s for s, _ in scored), default=0)
        return [w for s, w in scored if s and s == best]

    def of_exe(self, exe):
        return [w for w in self.windows() if w.exe == exe]

    def refresh(self, window):
        """The same window, re-read. None when it has closed or now belongs to another process."""
        current = self.api.read(window.hwnd)
        if current is None or current.pid != window.pid or current.pid == self.own:
            return None
        return current

    def _settle(self, window, check, tries=8):
        for _ in range(tries):
            self.wait(0.06)
            current = self.refresh(window)
            if current is not None and check(current):
                return current
        return None

    def focus(self, window):
        self.api.focus(window.hwnd)
        return self._settle(window, lambda w: self.api.foreground() == w.hwnd and not w.minimized)

    def minimize(self, window):
        self.api.show(window.hwnd, SW_MINIMIZE)
        return self._settle(window, lambda w: w.minimized)

    def maximize(self, window):
        self.api.show(window.hwnd, SW_MAXIMIZE)
        return self._settle(window, lambda w: w.maximized)

    def restore(self, window):
        self.api.show(window.hwnd, SW_RESTORE)
        return self._settle(window, lambda w: not w.minimized and not w.maximized)

    def _unmaximize(self, window):
        if window.minimized or window.maximized:
            self.api.show(window.hwnd, SW_RESTORE)
            self.wait(0.3)  # the restore animation would undo an earlier move
            window = self.refresh(window) or window
        return window

    def snap(self, window, side):
        monitors = self.api.monitors()
        window = self._unmaximize(window)
        left, top, right, bottom, _ = monitors[monitor_of(window.rect, monitors)]
        middle = left + (right - left) // 2
        target = (left, top, middle, bottom) if side == "left" else (middle, top, right, bottom)
        for _ in range(2):
            self.api.place(window.hwnd, target)
            done = self._settle(window, lambda w: close_to(w.rect, target), tries=4)
            if done:
                return done
        return None

    def move_to(self, window, index):
        monitors = self.api.monitors()
        if not 0 <= index < len(monitors):
            return None
        was_max = window.maximized
        window = self._unmaximize(window)
        source = monitors[monitor_of(window.rect, monitors)]
        left, top, right, bottom, _ = monitors[index]
        width = min(window.rect[2] - window.rect[0], right - left)
        height = min(window.rect[3] - window.rect[1], bottom - top)
        span_x = max(1, (source[2] - source[0]) - width)
        span_y = max(1, (source[3] - source[1]) - height)
        fx = min(max((window.rect[0] - source[0]) / span_x, 0), 1)
        fy = min(max((window.rect[1] - source[1]) / span_y, 0), 1)
        x = left + round(fx * ((right - left) - width))
        y = top + round(fy * ((bottom - top) - height))
        self.api.place(window.hwnd, (x, y, x + width, y + height))
        moved = self._settle(window, lambda w: monitor_of(w.rect, monitors) == index)
        if moved and was_max:
            self.api.show(window.hwnd, SW_MAXIMIZE)
            moved = self._settle(moved, lambda w: w.maximized and monitor_of(w.rect, monitors) == index) or moved
        return moved

    def monitor_index(self, where, window):
        """Resolve "left", "right", "other", "main", "2" to a work-area index, or None when unclear."""
        monitors = self.api.monitors()
        count = len(monitors)
        current = monitor_of(window.rect, monitors)
        if count < 2:
            return None
        words = {"first": 0, "one": 0, "second": 1, "two": 1, "third": 2, "three": 2}
        if where in {"left", "leftmost"}:
            return 0
        if where in {"right", "rightmost"}:
            return count - 1
        if where in {"main", "primary"}:
            return next(i for i, m in enumerate(monitors) if m[4]) if any(m[4] for m in monitors) else None
        if where in {"other", "next"}:
            return 1 - current if count == 2 else (current + 1) % count if where == "next" else None
        if where.isdigit():
            return int(where) - 1 if 0 < int(where) <= count else None
        index = words.get(where)
        return index if index is not None and index < count else None
