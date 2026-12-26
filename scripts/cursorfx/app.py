"""CursorFX: the animated cursor as its own tray app. Double-click the CursorFX shortcut, or run:

    pythonw scripts/cursorfx/app.py

Click the tray icon for the menu: on/off, the four skins, size, trail, strength, typing effects,
reduced motion, fullscreen pause, Restore Windows Cursor, preview, more options and Exit. Settings are
saved in %LOCALAPPDATA%\\cursorfx\\settings.json. Exit restores the Windows pointer.
"""

import ctypes
import json
import os
import sys
import tkinter as tk
from pathlib import Path
from tkinter import messagebox

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    __package__ = "cursorfx"

from cursorfx import art  # noqa: E402
from cursorfx.controls import APP_MUTEX, Controls, load  # noqa: E402
from cursorfx.core import THEMES  # noqa: E402

HOME = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "cursorfx"
SETTINGS = HOME / "settings.json"
JARVIS_MUTEX = "Local\\FreefallJarvisWidget"


def icon_path(theme):
    """Write (once) and return the tray icon for a theme."""
    path = HOME / "icons" / f"{theme}-{art.art_hash()}.ico"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        large = art.app_icon(theme, 128)  # 256 px is scaled from this: rendering it directly takes ~10 s
        sizes = [art.app_icon(theme, s) for s in (16, 24, 32, 48, 64)] + [large, large.resize((256, 256), 1)]
        path.write_bytes(art.ico_file(sizes))
    return path


def read_settings():
    try:
        data = json.loads(SETTINGS.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


class App:
    def __init__(self, root):
        from cursorfx.tray import Tray

        self.root = root
        self.settings = read_settings()
        self.controls = Controls(load(self.settings), note=self.note, save=self.save, on_change=self.changed)
        self.tray = Tray(self.tip(), icon_path(self.controls.prefs["theme"]))
        self.menu = None
        self.closing = False
        self.controls.start()
        self.poll()

    def tip(self):
        p = self.controls.prefs
        return f"CursorFX  |  {THEMES[p['theme']]['name']}" + ("" if p["enabled"] else "  (off)")

    def note(self, text):
        self.last_note = text  # shown in the menu's status line and the options window

    def save(self):
        try:
            HOME.mkdir(parents=True, exist_ok=True)
            data = dict(self.settings, cursor=self.controls.prefs)
            tmp = SETTINGS.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
            tmp.replace(SETTINGS)
            self.settings = data
        except OSError:
            pass

    def changed(self):
        self.tray.set_icon(icon_path(self.controls.prefs["theme"]), self.tip())

    def popup(self, x, y):
        if self.menu is not None:
            self.menu.destroy()
        m = self.menu = self.controls.menu(self.root, self.root)
        m.insert_command(0, label="CursorFX", state="disabled")
        m.insert_separator(1)
        m.add_separator()
        m.add_command(label="Exit CursorFX", command=self.exit)
        try:
            m.tk_popup(x, y)
        finally:
            m.grab_release()

    def poll(self):
        if self.closing:
            return
        while not self.tray.events.empty():
            kind, data = self.tray.events.get()
            if kind == "menu":
                self.popup(*data)
            elif kind == "exit":
                self.exit()
                return
        self.root.after(60, self.poll)

    def exit(self):
        if self.closing:
            return
        self.closing = True
        try:
            self.controls.close()  # stops the renderer and restores the Windows pointer
        finally:
            self.tray.close()
            self.root.destroy()


def main():
    if sys.stdout is None:
        sys.stdout = sys.stderr = open(os.devnull, "w")
    from cursorfx.tray import reveal_running
    from cursorfx.win32 import set_dpi_aware

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.OpenMutexW.restype = ctypes.c_void_p
    mutex = kernel32.CreateMutexW(None, False, APP_MUTEX)
    if ctypes.get_last_error() == 183:  # already running: open its menu instead
        reveal_running()
        return 0
    set_dpi_aware()
    root = tk.Tk()
    root.withdraw()
    root.title("CursorFX")
    jarvis = kernel32.OpenMutexW(0x00100000, False, JARVIS_MUTEX)
    if jarvis:
        kernel32.CloseHandle(ctypes.c_void_p(jarvis))
        go = messagebox.askyesno(
            "CursorFX",
            "Jarvis is running and may already show the animated cursor.\n\n"
            "Turn it off in Jarvis (Cursor & Effects > Animated cursor) to avoid two copies.\n\nStart CursorFX anyway?",
        )
        if not go:
            kernel32.CloseHandle(ctypes.c_void_p(mutex))
            return 0
    try:
        App(root)
        root.mainloop()
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(mutex))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        messagebox.showerror("CursorFX", str(exc)[:400])
