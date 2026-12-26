"""ctypes wrappers for the Windows calls cursorfx makes. Nothing here injects input.

Every function used by the cursor lifecycle, the guard and the renderer is a method of `Api`, so tests
replace the whole object with a fake and never touch the live desktop.
"""

import ctypes
import hashlib
import sys
from ctypes import wintypes

if sys.platform != "win32":  # pragma: no cover - imported for type names on other platforms
    raise ImportError("cursorfx.win32 needs Windows")

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shcore = ctypes.WinDLL("shcore")
shell32 = ctypes.WinDLL("shell32")
wtsapi32 = ctypes.WinDLL("wtsapi32")

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
MONITORENUMPROC = ctypes.WINFUNCTYPE(
    wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM
)

SPI_SETCURSORS, SPI_GETHIGHCONTRAST, SPI_GETMOUSETRAILS = 0x0057, 0x0042, 0x005E
WS_POPUP = 0x80000000
WS_EX_LAYERED, WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW = 0x80000, 0x20, 0x80
WS_EX_NOACTIVATE, WS_EX_TOPMOST = 0x08000000, 0x8
WDA_EXCLUDEFROMCAPTURE = 0x11
ULW_ALPHA, AC_SRC_ALPHA = 0x2, 0x1
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
HWND_TOPMOST = -1
SWP_NOMOVE, SWP_NOSIZE, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x2, 0x1, 0x10, 0x40
WM_DESTROY, WM_CLOSE, WM_QUIT, WM_TIMER = 0x0002, 0x0010, 0x0012, 0x0113
WM_INPUT, WM_SETTINGCHANGE, WM_DISPLAYCHANGE, WM_DPICHANGED = 0x00FF, 0x001A, 0x007E, 0x02E0
WM_POWERBROADCAST, WM_WTSSESSION_CHANGE, WM_HOTKEY, WM_APP = 0x0218, 0x02B1, 0x0312, 0x8000
WM_MOUSEACTIVATE, MA_NOACTIVATE, WM_NCHITTEST, HTTRANSPARENT = 0x0021, 3, 0x0084, -1
PBT_APMSUSPEND, PBT_APMRESUMEAUTOMATIC, PBT_APMRESUMESUSPEND = 0x4, 0x12, 0x7
WTS_SESSION_LOCK, WTS_SESSION_UNLOCK = 0x7, 0x8
WTS_CONSOLE_DISCONNECT, WTS_REMOTE_DISCONNECT = 0x2, 0x4
RIDEV_INPUTSINK, RID_INPUT, RIM_TYPEMOUSE = 0x100, 0x10000003, 0
RI_LEFT_DOWN, RI_LEFT_UP, RI_RIGHT_DOWN, RI_RIGHT_UP = 0x1, 0x2, 0x4, 0x8
RI_MIDDLE_DOWN, RI_MIDDLE_UP, RI_WHEEL, RI_HWHEEL = 0x10, 0x20, 0x400, 0x800
CURSOR_SHOWING = 0x1
IMAGE_CURSOR, LR_LOADFROMFILE = 2, 0x10
QS_ALLINPUT, MWMO_INPUTAVAILABLE, PM_REMOVE = 0x04FF, 0x4, 0x1
WAIT_TIMEOUT = 0x102
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000


class ICONINFO(ctypes.Structure):
    _fields_ = [
        ("fIcon", wintypes.BOOL),
        ("xHotspot", wintypes.DWORD),
        ("yHotspot", wintypes.DWORD),
        ("hbmMask", wintypes.HBITMAP),
        ("hbmColor", wintypes.HBITMAP),
    ]


class BITMAP(ctypes.Structure):
    _fields_ = [
        ("bmType", wintypes.LONG),
        ("bmWidth", wintypes.LONG),
        ("bmHeight", wintypes.LONG),
        ("bmWidthBytes", wintypes.LONG),
        ("bmPlanes", wintypes.WORD),
        ("bmBitsPixel", wintypes.WORD),
        ("bmBits", ctypes.c_void_p),
    ]


class CURSORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hCursor", wintypes.HANDLE),
        ("ptScreenPos", wintypes.POINT),
    ]


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_ubyte),
        ("BlendFlags", ctypes.c_ubyte),
        ("SourceConstantAlpha", ctypes.c_ubyte),
        ("AlphaFormat", ctypes.c_ubyte),
    ]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


class RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [
        ("usUsagePage", wintypes.USHORT),
        ("usUsage", wintypes.USHORT),
        ("dwFlags", wintypes.DWORD),
        ("hwndTarget", wintypes.HWND),
    ]


class RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [
        ("dwType", wintypes.DWORD),
        ("dwSize", wintypes.DWORD),
        ("hDevice", wintypes.HANDLE),
        ("wParam", wintypes.WPARAM),
    ]


class RAWMOUSE(ctypes.Structure):
    # C layout: usFlags, 2 bytes of padding, then the ULONG union {usButtonFlags, usButtonData} at offset 4.
    _fields_ = [
        ("usFlags", wintypes.USHORT),
        ("_pad", wintypes.USHORT),
        ("usButtonFlags", wintypes.USHORT),
        ("usButtonData", wintypes.USHORT),
        ("ulRawButtons", wintypes.ULONG),
        ("lLastX", wintypes.LONG),
        ("lLastY", wintypes.LONG),
        ("ulExtraInformation", wintypes.ULONG),
    ]


class RAWINPUT(ctypes.Structure):
    _fields_ = [("header", RAWINPUTHEADER), ("mouse", RAWMOUSE)]


class HIGHCONTRASTW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwFlags", wintypes.DWORD), ("lpszDefaultScheme", wintypes.LPWSTR)]


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND),
        ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND),
        ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND),
        ("hwndCaret", wintypes.HWND),
        ("rcCaret", wintypes.RECT),
    ]


def _sig(fn, restype, *argtypes):
    fn.restype, fn.argtypes = restype, list(argtypes)


H, P, U, I, B = wintypes.HANDLE, ctypes.c_void_p, wintypes.UINT, ctypes.c_int, wintypes.BOOL
_sig(user32.LoadCursorW, H, wintypes.HINSTANCE, P)
_sig(user32.SetSystemCursor, B, H, wintypes.DWORD)
_sig(user32.SystemParametersInfoW, B, U, U, P, U)
_sig(user32.CreateIconFromResourceEx, H, P, wintypes.DWORD, B, wintypes.DWORD, I, I, U)
_sig(user32.LoadImageW, H, wintypes.HINSTANCE, wintypes.LPCWSTR, U, I, I, U)
_sig(user32.CopyImage, H, H, U, I, I, U)
_sig(user32.DestroyCursor, B, H)
_sig(user32.GetIconInfo, B, H, ctypes.POINTER(ICONINFO))
_sig(user32.GetCursorInfo, B, ctypes.POINTER(CURSORINFO))
_sig(user32.GetCursorPos, B, ctypes.POINTER(wintypes.POINT))
_sig(user32.GetClipCursor, B, ctypes.POINTER(wintypes.RECT))
_sig(user32.EnumDisplayMonitors, B, wintypes.HDC, P, MONITORENUMPROC, wintypes.LPARAM)
_sig(user32.GetMonitorInfoW, B, wintypes.HMONITOR, ctypes.POINTER(MONITORINFO))
_sig(user32.GetSystemMetrics, I, I)
_sig(user32.GetDoubleClickTime, U)
_sig(user32.RegisterClassExW, wintypes.ATOM, ctypes.POINTER(WNDCLASSEXW))
_sig(user32.UnregisterClassW, B, wintypes.LPCWSTR, wintypes.HINSTANCE)
_sig(
    user32.CreateWindowExW,
    wintypes.HWND,
    wintypes.DWORD,
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    wintypes.DWORD,
    I,
    I,
    I,
    I,
    wintypes.HWND,
    wintypes.HMENU,
    wintypes.HINSTANCE,
    P,
)
_sig(user32.DestroyWindow, B, wintypes.HWND)
_sig(user32.DefWindowProcW, LRESULT, wintypes.HWND, U, wintypes.WPARAM, wintypes.LPARAM)
_sig(user32.ShowWindow, B, wintypes.HWND, I)
_sig(user32.SetWindowPos, B, wintypes.HWND, wintypes.HWND, I, I, I, I, U)
_sig(user32.SetWindowDisplayAffinity, B, wintypes.HWND, wintypes.DWORD)
_sig(
    user32.UpdateLayeredWindow,
    B,
    wintypes.HWND,
    wintypes.HDC,
    ctypes.POINTER(wintypes.POINT),
    ctypes.POINTER(wintypes.SIZE),
    wintypes.HDC,
    ctypes.POINTER(wintypes.POINT),
    wintypes.COLORREF,
    ctypes.POINTER(BLENDFUNCTION),
    wintypes.DWORD,
)
_sig(user32.GetDC, wintypes.HDC, wintypes.HWND)
_sig(user32.ReleaseDC, I, wintypes.HWND, wintypes.HDC)
_sig(user32.PeekMessageW, B, ctypes.POINTER(wintypes.MSG), wintypes.HWND, U, U, U)
_sig(user32.TranslateMessage, B, ctypes.POINTER(wintypes.MSG))
_sig(user32.DispatchMessageW, LRESULT, ctypes.POINTER(wintypes.MSG))
_sig(
    user32.MsgWaitForMultipleObjectsEx,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.POINTER(H),
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.DWORD,
)
_sig(user32.PostMessageW, B, wintypes.HWND, U, wintypes.WPARAM, wintypes.LPARAM)
_sig(user32.RegisterRawInputDevices, B, ctypes.POINTER(RAWINPUTDEVICE), U, U)
_sig(user32.GetRawInputData, U, P, U, P, ctypes.POINTER(U), U)
_sig(user32.RegisterHotKey, B, wintypes.HWND, I, U, U)
_sig(user32.UnregisterHotKey, B, wintypes.HWND, I)
_sig(user32.OpenInputDesktop, H, wintypes.DWORD, B, wintypes.DWORD)
_sig(user32.CloseDesktop, B, H)
_sig(user32.GetUserObjectInformationW, B, H, I, P, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD))
_sig(user32.GetGUIThreadInfo, B, wintypes.DWORD, ctypes.POINTER(GUITHREADINFO))
_sig(user32.GetForegroundWindow, wintypes.HWND)
_sig(user32.GetWindowThreadProcessId, wintypes.DWORD, wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
_sig(user32.GetClassNameW, I, wintypes.HWND, wintypes.LPWSTR, I)
_sig(user32.GetWindowLongW, wintypes.LONG, wintypes.HWND, I)
_sig(user32.ClientToScreen, B, wintypes.HWND, ctypes.POINTER(wintypes.POINT))
_sig(user32.GetAsyncKeyState, wintypes.SHORT, I)
_sig(user32.GetWindowRect, B, wintypes.HWND, ctypes.POINTER(wintypes.RECT))
_sig(gdi32.GetObjectW, I, H, I, P)
_sig(gdi32.GetBitmapBits, wintypes.LONG, wintypes.HBITMAP, wintypes.LONG, P)
_sig(gdi32.DeleteObject, B, H)
_sig(gdi32.CreateCompatibleDC, wintypes.HDC, wintypes.HDC)
_sig(gdi32.DeleteDC, B, wintypes.HDC)
_sig(gdi32.SelectObject, H, wintypes.HDC, H)
_sig(gdi32.CreateDIBSection, wintypes.HBITMAP, wintypes.HDC, P, U, ctypes.POINTER(ctypes.c_void_p), H, wintypes.DWORD)
_sig(kernel32.GetModuleHandleW, wintypes.HMODULE, wintypes.LPCWSTR)
_sig(kernel32.OpenProcess, H, wintypes.DWORD, B, wintypes.DWORD)
_sig(kernel32.WaitForSingleObject, wintypes.DWORD, H, wintypes.DWORD)
_sig(kernel32.CloseHandle, B, H)
_sig(kernel32.CreateWaitableTimerExW, H, P, wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD)
_sig(kernel32.SetWaitableTimer, B, H, ctypes.POINTER(ctypes.c_longlong), wintypes.LONG, P, P, B)
_sig(shcore.GetDpiForMonitor, ctypes.HRESULT, wintypes.HMONITOR, I, ctypes.POINTER(U), ctypes.POINTER(U))
_sig(shell32.SHQueryUserNotificationState, ctypes.HRESULT, ctypes.POINTER(I))
_sig(wtsapi32.WTSRegisterSessionNotification, B, wintypes.HWND, wintypes.DWORD)
_sig(wtsapi32.WTSUnRegisterSessionNotification, B, wintypes.HWND)


def set_dpi_aware():
    """Per-monitor v2, so cursor positions, monitors and the layered window share physical pixels."""
    try:
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return True
    except AttributeError:
        pass
    return shcore.SetProcessDpiAwareness(2) == 0


class Api:
    """The live Windows implementation. Tests use cursorfx.fakes.FakeApi with the same methods."""

    live = True

    # System cursors

    def system_cursor(self, ocr):
        """The shared handle of a system cursor role (never destroyed by us)."""
        return user32.LoadCursorW(None, ctypes.c_void_p(ocr))

    def fingerprint(self, handle):
        """(hotspot x, hotspot y, width, height, digest of the bitmaps) or None."""
        info = ICONINFO()
        if not handle or not user32.GetIconInfo(handle, ctypes.byref(info)):
            return None
        digest = hashlib.sha256()
        dims = []
        try:
            for bm in (info.hbmMask, info.hbmColor):
                if not bm:
                    continue
                b = BITMAP()
                gdi32.GetObjectW(bm, ctypes.sizeof(b), ctypes.byref(b))
                size = b.bmWidthBytes * b.bmHeight
                buf = ctypes.create_string_buffer(size)
                gdi32.GetBitmapBits(bm, size, buf)
                digest.update(buf.raw)
                dims.append((b.bmWidth, b.bmHeight))
        finally:
            for bm in (info.hbmMask, info.hbmColor):
                if bm:
                    gdi32.DeleteObject(bm)
        w, h = dims[-1] if dims else (0, 0)
        return (int(info.xHotspot), int(info.yHotspot), w, h, digest.hexdigest()[:20])

    def role_fingerprint(self, ocr):
        return self.fingerprint(self.system_cursor(ocr))

    def copy_cursor(self, handle):
        """A private copy we own (CopyImage). The caller destroys it or hands it to SetSystemCursor."""
        return user32.CopyImage(handle, IMAGE_CURSOR, 0, 0, 0) or None

    def cursor_from_resource(self, data, width, height):
        buf = ctypes.create_string_buffer(data, len(data))
        return user32.CreateIconFromResourceEx(buf, len(data), False, 0x00030000, width, height, 0) or None

    def cursor_from_file(self, path):
        return user32.LoadImageW(None, str(path), IMAGE_CURSOR, 0, 0, LR_LOADFROMFILE) or None

    def destroy_cursor(self, handle):
        if handle:
            user32.DestroyCursor(handle)

    def set_system_cursor(self, handle, ocr):
        """Replace a role. Windows takes ownership of `handle` on success, so the caller must not reuse it."""
        return bool(user32.SetSystemCursor(handle, ocr))

    def reload_cursors(self):
        """SPI_SETCURSORS with no flags: reload the user's scheme for this session only. Never
        written to the profile and never broadcast."""
        return bool(user32.SystemParametersInfoW(SPI_SETCURSORS, 0, None, 0))

    # Desktop state

    def cursor_info(self):
        """(x, y, showing, handle)."""
        info = CURSORINFO()
        info.cbSize = ctypes.sizeof(info)
        if not user32.GetCursorInfo(ctypes.byref(info)):
            pt = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            return pt.x, pt.y, True, None
        return info.ptScreenPos.x, info.ptScreenPos.y, bool(info.flags & CURSOR_SHOWING), info.hCursor

    def clip_rect(self):
        r = wintypes.RECT()
        user32.GetClipCursor(ctypes.byref(r))
        return r.left, r.top, r.right, r.bottom

    def virtual_screen(self):
        m = user32.GetSystemMetrics
        x, y = m(76), m(77)
        return x, y, x + m(78), y + m(79)

    def monitors(self):
        """[(left, top, right, bottom, dpi scale, primary)], physical pixels."""
        found = []

        def visit(handle, _dc, _rect, _data):
            info = MONITORINFO()
            info.cbSize = ctypes.sizeof(info)
            if user32.GetMonitorInfoW(handle, ctypes.byref(info)):
                dx, dy = wintypes.UINT(), wintypes.UINT()
                try:
                    shcore.GetDpiForMonitor(handle, 0, ctypes.byref(dx), ctypes.byref(dy))
                    scale = (dx.value or 96) / 96
                except OSError:
                    scale = 1.0
                r = info.rcMonitor
                found.append((r.left, r.top, r.right, r.bottom, scale, bool(info.dwFlags & 1)))
            return True

        user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(visit), 0)
        return found

    def metrics(self):
        m = user32.GetSystemMetrics
        return dict(
            double_time=user32.GetDoubleClickTime() / 1000,
            double_cx=max(1, m(36) // 2),
            double_cy=max(1, m(37) // 2),
            drag_cx=max(1, m(68) // 2),
            drag_cy=max(1, m(69) // 2),
            cursor=m(13),
        )

    def high_contrast(self):
        hc = HIGHCONTRASTW()
        hc.cbSize = ctypes.sizeof(hc)
        if user32.SystemParametersInfoW(SPI_GETHIGHCONTRAST, hc.cbSize, ctypes.byref(hc), 0):
            return bool(hc.dwFlags & 1)
        return False

    def mouse_trails(self):
        value = wintypes.UINT()
        user32.SystemParametersInfoW(SPI_GETMOUSETRAILS, 0, ctypes.byref(value), 0)
        return value.value > 1

    def notification_state(self):
        """SHQueryUserNotificationState: 2 busy (fullscreen), 3 Direct3D fullscreen, 4 presentation."""
        state = ctypes.c_int(0)
        try:
            shell32.SHQueryUserNotificationState(ctypes.byref(state))
        except OSError:
            return 0
        return state.value

    def input_desktop(self):
        """The name of the desktop receiving input, or None when it is protected (UAC, lock screen)."""
        desk = user32.OpenInputDesktop(0, False, 0x0001)  # DESKTOP_READOBJECTS
        if not desk:
            return None
        try:
            buf = ctypes.create_unicode_buffer(64)
            need = wintypes.DWORD()
            if user32.GetUserObjectInformationW(desk, 2, buf, ctypes.sizeof(buf), ctypes.byref(need)):
                return buf.value
            return None
        finally:
            user32.CloseDesktop(desk)

    def cursor_base_size(self):
        """The accessibility pointer size (read only; never written)."""
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Cursors") as key:
                return int(winreg.QueryValueEx(key, "CursorBaseSize")[0])
        except (OSError, ValueError):
            return 32

    def process_alive(self, pid):
        handle = kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return False
        try:
            return kernel32.WaitForSingleObject(handle, 0) == WAIT_TIMEOUT
        finally:
            kernel32.CloseHandle(handle)

    def key_down(self, vk):
        """Whether one named key is held right now. Used only for Space and Enter while a supported,
        non-sensitive field has focus; nothing is recorded."""
        return bool(user32.GetAsyncKeyState(vk) & 0x8000)
