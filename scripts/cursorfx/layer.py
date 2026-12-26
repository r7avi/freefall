"""The transparent effects layer: one topmost, click-through, non-activating layered window.

It has no taskbar or Alt-Tab entry (WS_EX_TOOLWINDOW), never takes focus (WS_EX_NOACTIVATE,
MA_NOACTIVATE), passes every click through (WS_EX_TRANSPARENT, HTTRANSPARENT) and asks Windows to
leave it out of screen capture (WDA_EXCLUDEFROMCAPTURE). Each frame uploads only the region the
current effects touch, so the desktop is never redrawn in full.
"""

import ctypes
from ctypes import wintypes

from . import win32 as w

CLASS = "cursorfx.effects"


class Layer:
    def __init__(self, wndproc, title="cursorfx effects", exclude=True):
        self.instance = w.kernel32.GetModuleHandleW(None)
        self._proc = w.WNDPROC(wndproc)  # keep the callback alive
        wc = w.WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(wc)
        wc.lpfnWndProc = self._proc
        wc.hInstance = self.instance
        wc.lpszClassName = CLASS
        self.atom = w.user32.RegisterClassExW(ctypes.byref(wc))
        ex = w.WS_EX_LAYERED | w.WS_EX_TRANSPARENT | w.WS_EX_TOOLWINDOW | w.WS_EX_NOACTIVATE | w.WS_EX_TOPMOST
        self.hwnd = w.user32.CreateWindowExW(ex, CLASS, title, w.WS_POPUP, 0, 0, 1, 1, None, None, self.instance, None)
        if not self.hwnd:
            raise OSError(ctypes.get_last_error(), "could not create the effects layer")
        # Excluded from screenshots, so Freefall's vision never sees the effects. `exclude=False` is
        # only for the isolated visual check (renderer --capturable).
        self.excluded = bool(exclude and w.user32.SetWindowDisplayAffinity(self.hwnd, w.WDA_EXCLUDEFROMCAPTURE))
        self.screen_dc = w.user32.GetDC(None)
        self.mem_dc = w.gdi32.CreateCompatibleDC(self.screen_dc)
        self.bitmap = None
        self.old = None
        self.bits = ctypes.c_void_p()
        self.cap = (0, 0)
        self.visible = False
        self.rect = None

    def _ensure(self, width, height):
        """A DIB whose row width is the frame width rounded up to 32 pixels, so each frame is one copy."""
        cw, ch = (width + 31) // 32 * 32, max(height, self.cap[1] if self.cap[0] == (width + 31) // 32 * 32 else 0)
        ch = (ch + 31) // 32 * 32
        if self.bitmap and self.cap[0] == cw and self.cap[1] >= height:
            return
        header = w.BITMAPINFOHEADER()
        header.biSize = ctypes.sizeof(header)
        header.biWidth, header.biHeight = cw, -ch  # top-down
        header.biPlanes, header.biBitCount = 1, 32
        bits = ctypes.c_void_p()
        bitmap = w.gdi32.CreateDIBSection(self.mem_dc, ctypes.byref(header), 0, ctypes.byref(bits), None, 0)
        if not bitmap:
            raise OSError("could not allocate the effects bitmap")
        old = w.gdi32.SelectObject(self.mem_dc, bitmap)
        if self.bitmap:
            w.gdi32.DeleteObject(self.bitmap)
        else:
            self.old = old
        self.bitmap, self.bits, self.cap = bitmap, bits, (cw, ch)

    def show(self, left, top, image):
        """Upload a premultiplied frame in B, G, R, A channel order (Paint.compose(bgra=True)) whose
        top-left is (left, top) in physical pixels."""
        width, height = image.size
        self._ensure(width, height)
        if self.cap[0] != width:
            image = image.crop((0, 0, self.cap[0], height))  # pad each row with transparent pixels
        bgra = image.tobytes()
        ctypes.memmove(self.bits.value, bgra, len(bgra))
        pos, size, src = wintypes.POINT(left, top), wintypes.SIZE(width, height), wintypes.POINT(0, 0)
        blend = w.BLENDFUNCTION(0, 0, 255, w.AC_SRC_ALPHA)
        ok = w.user32.UpdateLayeredWindow(
            self.hwnd,
            self.screen_dc,
            ctypes.byref(pos),
            ctypes.byref(size),
            self.mem_dc,
            ctypes.byref(src),
            0,
            ctypes.byref(blend),
            w.ULW_ALPHA,
        )
        if not self.visible:
            w.user32.SetWindowPos(
                self.hwnd, w.HWND_TOPMOST, 0, 0, 0, 0, w.SWP_NOMOVE | w.SWP_NOSIZE | w.SWP_NOACTIVATE | w.SWP_SHOWWINDOW
            )
            self.visible = True
        self.rect = (left, top, left + width, top + height)
        return bool(ok)

    def hide(self):
        if self.visible:
            w.user32.ShowWindow(self.hwnd, w.SW_HIDE)
            self.visible = False
            self.rect = None

    def close(self):
        self.hide()
        if self.bitmap:
            w.gdi32.SelectObject(self.mem_dc, self.old)
            w.gdi32.DeleteObject(self.bitmap)
            self.bitmap = None
        if self.mem_dc:
            w.gdi32.DeleteDC(self.mem_dc)
            self.mem_dc = None
        if self.screen_dc:
            w.user32.ReleaseDC(None, self.screen_dc)
            self.screen_dc = None
        if self.hwnd:
            w.user32.DestroyWindow(self.hwnd)
            self.hwnd = None
        w.user32.UnregisterClassW(CLASS, self.instance)
