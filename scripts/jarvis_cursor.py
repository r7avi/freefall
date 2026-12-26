"""Jarvis integration for the cursorfx animated pointer: preferences, the Cursor & Effects menu, the
options window and the bridge from Jarvis's trusted execution path to sanitized visual events.

The engine itself lives in scripts/cursorfx and knows nothing about Jarvis.
"""

import ctypes
import subprocess
import sys
import tkinter as tk
from pathlib import Path

from cursorfx.core import ORDER, THEMES
from cursorfx.host import CursorHost, pythonw

OUR_TAG = 0x05C7D1FE  # freefall._win32.OUR_TAG: Freefall's own injected input, reported by the executor instead
DEFAULTS = dict(
    enabled=True,
    pointer=True,
    theme="solar",
    size="normal",
    trail=1.0,
    strength=1.0,
    typing=True,
    reduced=False,
    fps=60,
    fullscreen_pause=True,
    hotkey="Ctrl+Alt+Shift+C",
)
SIZES = (("small", "Small"), ("normal", "Normal"), ("large", "Large"), ("huge", "Extra large"))
TRAILS = ((0.5, "Short"), (1.0, "Normal"), (1.6, "Long"))
STRENGTHS = ((0.6, "Subtle"), (1.0, "Normal"), (1.35, "Vivid"))
# Emergency restore shortcuts. None uses Esc, so double Esc stays untouched, and RegisterHotKey never
# consumes ordinary typing. Values are (modifiers, virtual key).
HOTKEYS = {
    "Ctrl+Alt+Shift+C": (0x1 | 0x2 | 0x4, 0x43),
    "Ctrl+Alt+Shift+R": (0x1 | 0x2 | 0x4, 0x52),
    "Ctrl+Alt+Pause": (0x1 | 0x2, 0x13),
    "Win+Shift+F12": (0x8 | 0x4, 0x7B),
    "Off": None,
}
STATUS = {
    "themed": "Themed pointer on",
    "trail": "Effects only (Windows pointer)",
    "off": "Off",
}


def load(settings):
    prefs = dict(DEFAULTS)
    saved = settings.get("cursor") if isinstance(settings, dict) else None
    if isinstance(saved, dict):
        for key, default in DEFAULTS.items():
            value = saved.get(key, default)
            if isinstance(default, bool):
                value = bool(value)
            elif isinstance(default, (int, float)) and not isinstance(value, (int, float)):
                value = default
            prefs[key] = value
    if prefs["theme"] not in ORDER:
        prefs["theme"] = "solar"
    if prefs["hotkey"] not in HOTKEYS:
        prefs["hotkey"] = DEFAULTS["hotkey"]
    return prefs


def hotkey_arg(name):
    combo = HOTKEYS.get(name)
    return f"{combo[0]}:{combo[1]}" if combo else None


def hotkey_free(name):
    """True when Windows lets us register the shortcut (no other app holds it)."""
    combo = HOTKEYS.get(name)
    if combo is None or sys.platform != "win32":
        return True
    user32 = ctypes.WinDLL("user32")
    if not user32.RegisterHotKey(None, 0xC0E, combo[0] | 0x4000, combo[1]):
        return False
    user32.UnregisterHotKey(None, 0xC0E)
    return True


class Cursor:
    """One per widget. Every call is cheap and non-blocking; the renderer runs in its own process."""

    def __init__(self, prefs, note, save, host=None):
        self.prefs = prefs
        self.note, self.save = note, save
        self.status = {"status": "off", "detail": "Starting."}
        self.host = host or CursorHost(on_status=self._status, tag=OUR_TAG)
        self.preview_proc = None
        self.options = None
        self.orb = None  # (x, y) centre of the orb on screen, for searches with no visible field
        self.excluded = True  # Windows keeps the effects layer out of screenshots

    def config(self):
        p = self.prefs
        return dict(
            enabled=p["enabled"],
            pointer=p["pointer"],
            theme=p["theme"],
            size=p["size"],
            trail=p["trail"],
            strength=p["strength"],
            typing=p["typing"],
            reduced=p["reduced"],
            fps=p["fps"],
            fullscreen_pause=p["fullscreen_pause"],
            hotkey=hotkey_arg(p["hotkey"]),
        )

    def start(self):
        if self.prefs["enabled"]:
            self.host.start(self.config())
        else:
            self.status = {"status": "off", "detail": "Animated cursor is off."}

    def _status(self, msg):
        if "status" in msg:
            self.status = msg
            if msg.get("status") == "trail" and "restored" in msg.get("detail", "").lower():
                self.note(msg["detail"])
        elif "note" in msg:
            self.note(msg["note"])
        if "capture_excluded" in msg:
            self.excluded = bool(msg["capture_excluded"])

    def capture(self, active):
        """Jarvis is about to take (True) or has finished (False) screenshots. Only needed when Windows
        cannot exclude the effects layer from capture: then rendering pauses meanwhile."""
        if not self.excluded:
            self.host.send({"op": "suspend" if active else "resume", "reason": "capture"})

    def label(self):
        return STATUS.get(self.status.get("status"), "Off")

    def apply(self):
        """Push changed preferences now. Theme changes take effect without touching tasks or speech."""
        self.save()
        if not self.prefs["enabled"]:
            self.host.stop()
            self.status = {"status": "off", "detail": "Animated cursor is off. Windows pointer restored."}
            return
        self.host.configure(self.config())

    def set(self, key, value):
        self.prefs[key] = value
        self.apply()

    def restore(self):
        """Restore Windows Cursor. Works even when the renderer is suspended or not answering."""
        self.prefs["pointer"] = False
        self.save()
        ok = self.host.restore()
        self.note(
            "Windows cursor restored. Effects keep running with it."
            if ok
            else "Asked Windows to reload the cursor scheme."
        )

    def visual(self, kind, at=None, **data):
        """A sanitized visual event from Jarvis. `at="orb"` places it at the orb."""
        if not self.prefs["enabled"]:
            return
        if at == "orb" and self.orb:
            data.setdefault("x", self.orb[0])
            data.setdefault("y", self.orb[1])
        self.host.event(kind, **data)

    def close(self):
        if self.preview_proc is not None and self.preview_proc.poll() is None:
            self.preview_proc.terminate()
        self.host.stop()

    # Menu and windows

    def menu(self, parent, root):
        m = tk.Menu(parent, tearoff=False)
        m.add_command(label="Status:  " + self.label(), state="disabled")
        self.on_var = tk.BooleanVar(master=root, value=self.prefs["enabled"])
        m.add_checkbutton(
            label="Animated cursor", variable=self.on_var, command=lambda: self.set("enabled", self.on_var.get())
        )
        self.pointer_var = tk.BooleanVar(master=root, value=self.prefs["pointer"])
        m.add_checkbutton(
            label="Themed pointer (replaces the arrow)",
            variable=self.pointer_var,
            command=lambda: self.set("pointer", self.pointer_var.get()),
        )
        m.add_separator()
        self.theme_var = tk.StringVar(master=root, value=self.prefs["theme"])
        for name in ORDER:
            m.add_radiobutton(
                label=THEMES[name]["name"],
                value=name,
                variable=self.theme_var,
                command=lambda n=name: self.set("theme", n),
            )
        m.add_separator()
        for title, key, choices in (
            ("Cursor size", "size", SIZES),
            ("Trail length", "trail", TRAILS),
            ("Effect strength", "strength", STRENGTHS),
        ):
            sub = tk.Menu(m, tearoff=False)
            var = tk.Variable(master=root, value=self.prefs[key])
            setattr(self, key + "_var", var)
            for value, text in choices:
                sub.add_radiobutton(
                    label=text, value=value, variable=var, command=lambda k=key, v=value: self.set(k, v)
                )
            m.add_cascade(label=title, menu=sub)
        for text, key in (
            ("Typing effects", "typing"),
            ("Reduced motion", "reduced"),
            ("Pause in fullscreen apps", "fullscreen_pause"),
        ):
            var = tk.BooleanVar(master=root, value=self.prefs[key])
            setattr(self, key + "_var", var)
            m.add_checkbutton(label=text, variable=var, command=lambda k=key, v=var: self.set(k, v.get()))
        m.add_separator()
        m.add_command(label="Restore Windows Cursor", command=self.restore)
        m.add_command(label="Preview effects", command=self.preview)
        m.add_command(label="More options", command=lambda: self.open_options(root))
        return m

    def preview(self):
        if self.preview_proc is not None and self.preview_proc.poll() is None:
            return
        script = Path(__file__).resolve().parent / "cursorfx" / "preview.py"
        self.preview_proc = subprocess.Popen(
            [pythonw(), "-I", str(script), "--theme", self.prefs["theme"]],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def open_options(self, root, colors=("#091521", "#122535", "#dfecf6", "#50dcff")):
        """One compact optional window for the settings that do not fit the menu."""
        bg, field, ink, accent = colors
        if self.options is not None and self.options.winfo_exists():
            self.options.deiconify()
            self.options.lift()
            return
        w = self.options = tk.Toplevel(root)
        w.title("Cursor & Effects")
        w.configure(bg=bg, padx=16, pady=12)
        w.resizable(False, False)
        w.attributes("-topmost", True)
        w.bind("<Escape>", lambda _: w.destroy())

        def row(text):
            f = tk.Frame(w, bg=bg)
            f.pack(fill="x", pady=3)
            tk.Label(f, text=text, bg=bg, fg=ink, width=22, anchor="w", font=("Segoe UI", 10)).pack(side="left")
            return f

        status = tk.Label(w, text="", bg=bg, fg="#a0b7c9", justify="left", wraplength=360, font=("Segoe UI", 9))
        status.pack(fill="x", pady=(0, 8))
        fps = tk.IntVar(master=w, value=self.prefs["fps"])
        f = row("Frame rate during effects")
        for value in (60, 30):
            tk.Radiobutton(
                f,
                text=f"{value} FPS",
                value=value,
                variable=fps,
                command=lambda: self.set("fps", fps.get()),
                bg=bg,
                fg=ink,
                selectcolor=field,
                activebackground=bg,
            ).pack(side="left")
        key = tk.StringVar(master=w, value=self.prefs["hotkey"])
        f = row("Emergency restore shortcut")
        msg = tk.Label(w, text="", bg=bg, fg="#ffb36b", font=("Segoe UI", 9))

        def choose(_=None):
            name = key.get()
            if name != "Off" and name != self.prefs["hotkey"] and not hotkey_free(name):
                msg.configure(text=f"{name} is already used by another app. Pick another.")
                key.set(self.prefs["hotkey"])
                return
            msg.configure(text="")
            self.set("hotkey", name)

        tk.OptionMenu(f, key, *HOTKEYS, command=choose).pack(side="left")
        msg.pack(fill="x")
        bar = tk.Frame(w, bg=bg)
        bar.pack(fill="x", pady=(10, 0))
        for text, action in (("Restore Windows Cursor", self.restore), ("Preview", self.preview), ("Close", w.destroy)):
            tk.Button(
                bar, text=text, command=action, bg=field, fg=accent, bd=0, padx=10, pady=5, activebackground="#20465e"
            ).pack(side="left", padx=(0, 6))

        def refresh():
            if not w.winfo_exists():
                return
            s = self.status
            stats = self.host.query_stats(0.05) if self.host.alive else None
            perf = ""
            if stats:
                perf = f"\nFrame render {stats['render_ms']:.1f} ms, upload {stats['upload_ms']:.1f} ms, input to effect {stats['delay_ms']} ms."
                if not stats.get("excluded"):
                    perf += "\nCapture exclusion unavailable: effects may appear in screenshots."
            status.configure(
                text=f"{self.label()}. {s.get('detail', '')}"
                + (f" Paused: {', '.join(s['paused'])}." if s.get("paused") else "")
                + perf
            )
            w.after(1000, refresh)

        refresh()
