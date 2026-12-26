"""Notification area icon for the Tk thread. Explorer restarts recreate the icon."""

from pathlib import Path

import win32api
import win32con as con
import win32gui as gui

CLASS = "Freefall.Jarvis.Tray"
CALLBACK = con.WM_APP + 41
REOPEN = con.WM_APP + 42


def reveal_running():
    handle = gui.FindWindow(CLASS, None)
    if handle:
        gui.PostMessage(handle, REOPEN, 0, 0)


class Tray:
    def __init__(self, post):
        self.post = post
        self.hwnd = None
        self.icon = None
        self.present = False
        self.created = gui.RegisterWindowMessage("TaskbarCreated")
        self.instance = win32api.GetModuleHandle(None)
        wc = gui.WNDCLASS()
        wc.hInstance = self.instance
        wc.lpszClassName = CLASS
        wc.lpfnWndProc = self.handle
        gui.RegisterClass(wc)
        try:
            self.hwnd = gui.CreateWindow(CLASS, "Jarvis", 0, 0, 0, 0, 0, 0, 0, self.instance, None)
            icon = Path(__file__).resolve().parents[1] / ".tools/jarvis.ico"
            if icon.is_file():
                self.icon = gui.LoadImage(0, str(icon), con.IMAGE_ICON, 32, 32, con.LR_LOADFROMFILE)
        except Exception:
            self.close()
            raise

    def add(self):
        icon = self.icon or gui.LoadIcon(0, con.IDI_APPLICATION)
        flags = gui.NIF_ICON | gui.NIF_MESSAGE | gui.NIF_TIP
        gui.Shell_NotifyIcon(gui.NIM_ADD, (self.hwnd, 1, flags, CALLBACK, icon, "Jarvis  |  Settings and exit"))
        self.present = True

    def handle(self, hwnd, msg, wp, lp):
        if msg == self.created:
            self.present = False
            self.post("readd", None)
        elif msg == CALLBACK and lp in (con.WM_RBUTTONUP, con.WM_LBUTTONUP):
            try:
                gui.SetForegroundWindow(hwnd)
            except gui.error:
                pass
            self.post("menu", gui.GetCursorPos())
        elif msg == REOPEN:
            self.post("show", None)
        elif msg == con.WM_CLOSE or (msg == con.WM_ENDSESSION and wp):
            self.post("exit", None)
        else:
            return gui.DefWindowProc(hwnd, msg, wp, lp)
        return 0

    def close(self):
        if self.hwnd:
            if self.present:
                try:
                    gui.Shell_NotifyIcon(gui.NIM_DELETE, (self.hwnd, 1))
                except gui.error:
                    pass
            self.present = False
            gui.DestroyWindow(self.hwnd)
            self.hwnd = None
        if self.icon:
            gui.DestroyIcon(self.icon)
            self.icon = None
        gui.UnregisterClass(CLASS, self.instance)
