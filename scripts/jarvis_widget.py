"""Windows companion. Run with pythonw, or use the Jarvis shortcut."""

import json
import os
import queue
import re
import sys
import tkinter as tk
from collections import deque
from functools import lru_cache
from time import monotonic
from tkinter import messagebox, simpledialog

import win32api
import win32event
from PIL import ImageTk

import jarvis
from freefall._win32 import ensure_dpi_aware
from jarvis_desktop import Screen
from jarvis_art import KEY, badge, frame
from jarvis_tasks import Jobs, Wake, answer as yes_no, local_answer, WAKE, playback_echo, interrupt_text
from jarvis_tray import Tray, reveal_running
from jarvis_voice import Audio, PHRASES, background

PREFS = jarvis.ROOT / "runs/jarvis/widget.json"
BG, FIELD, INK, ACCENT = "#091521", "#122535", "#dfecf6", "#50dcff"


def coords(x, y):
    return f"+{int(x)}+{int(y)}"


def work_area(x, y):
    monitor = win32api.MonitorFromPoint((int(x), int(y)), 2)
    return win32api.GetMonitorInfo(monitor)["Work"]


def button(parent, text, action, **kwargs):
    return tk.Button(
        parent,
        text=text,
        command=action,
        cursor="hand2",
        bg=FIELD,
        fg=ACCENT,
        bd=0,
        font=("Segoe UI Semibold", 10),
        activebackground="#20465e",
        activeforeground="white",
        padx=10,
        pady=6,
        **kwargs,
    )


class Companion:
    def __init__(self, root, start=True):
        self.root = root
        self.get_frame = lru_cache(maxsize=240)(self.get_frame)
        self.events = queue.Queue()
        self.audio = Audio(self.post)
        self.screen = Screen(self.post)
        self.jobs = Jobs(self.post, self.screen)
        self.watch_on = True
        self.tray = None
        self.tray_retry = None
        self.voicestatus = "Loading voice"
        self.probed = None
        self.menu = None
        self.wake = Wake()
        self.mic = "starting"
        self.tick = 0
        self.pressed = None
        self.confirming = None
        self.dialogs = deque()
        self.stopping = False
        self.muted = False
        self.old_badge = None
        root.title("Jarvis · Freefall")
        root.overrideredirect(True)
        root.configure(bg=KEY)
        root.attributes("-transparentcolor", KEY, "-topmost", True)
        left, top, right, bottom = work_area(0, 0)
        x, y = right - 196, bottom - 230
        try:
            settings = json.loads(PREFS.read_text())
            x, y = int(settings["x"]), int(settings["y"])
            self.muted = bool(settings.get("muted"))
            self.watch_on = bool(settings.get("watch", True))
            if isinstance(settings.get("device"), int):
                self.audio.device = settings["device"]
            # Version 2 settings made Ryan the default voice. Earlier files only stored the old default.
            if settings.get("voice_version") == 2 and settings.get("voice") in {"piper", "george", "ryan"}:
                self.audio.voice_name = settings["voice"]
            elif settings.get("voice") == "piper":
                self.audio.voice_name = "piper"
            self.jobs.hands_free = not settings.get("ask_steps", False)
        except (OSError, ValueError, KeyError, TypeError):
            pass
        if self.muted:
            self.audio.pause.set()
        self.canvas = tk.Canvas(root, width=160, height=190, bg=KEY, bd=0, highlightthickness=0, cursor="hand2")
        self.canvas.pack()
        self.orb = self.canvas.create_image(0, 0, anchor="nw")
        self.label = self.canvas.create_image(0, 160, anchor="nw")
        self.canvas.bind("<ButtonPress-1>", self.down)
        self.canvas.bind("<B1-Motion>", self.drag)
        self.canvas.bind("<ButtonRelease-1>", self.release)
        self.canvas.bind("<Button-3>", lambda e: self.popup(e.x_root, e.y_root))
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.bind("<Alt-F4>", lambda _: self.close())
        self.build_conversation()
        self.move(x, y)
        if start:
            self.add_tray()
            self.screen.enable(self.watch_on)
            self.audio.start()
        self.update()

    def add_tray(self):
        if self.stopping:
            return
        try:
            if self.tray is None:
                self.tray = Tray(self.post)
            if not self.tray.present:
                self.tray.add()
        except Exception:
            if self.tray_retry is None:
                self.line("Info", "Windows tray unavailable. Right-click the orb for settings and Exit.")
                self.root.deiconify()
            else:
                self.root.after_cancel(self.tray_retry)
            self.tray_retry = self.root.after(30000, self.add_tray)
        else:
            if self.tray_retry is not None:
                self.root.after_cancel(self.tray_retry)
                self.tray_retry = None

    def build_conversation(self):
        # A separate optional window preserves typing and reading without a permanent side panel.
        p = self.panel = tk.Toplevel(self.root)
        p.withdraw()
        p.title("Jarvis conversation")
        p.configure(bg=BG, padx=16, pady=14)
        p.geometry("510x410")
        p.minsize(350, 240)
        p.protocol("WM_DELETE_WINDOW", p.withdraw)
        p.bind("<Escape>", lambda _: p.withdraw())
        bar = tk.Frame(p, bg=FIELD)
        bar.pack(side="bottom", fill="x", pady=(10, 0))
        button(bar, "Send", self.typed).pack(side="right")
        self.entry = tk.Entry(bar, bg=FIELD, fg=INK, insertbackground=INK, bd=0, font=("Segoe UI", 11))
        self.entry.pack(fill="x", expand=True, padx=10, ipady=6)
        self.entry.bind("<Return>", self.typed)
        self.history = tk.Text(
            p,
            wrap="word",
            height=1,
            width=1,
            bg=BG,
            fg=INK,
            bd=0,
            highlightthickness=0,
            font=("Segoe UI", 10),
            state="disabled",
            spacing3=5,
        )
        scroll = tk.Scrollbar(p, command=self.history.yview)
        self.history.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.history.pack(fill="both", expand=True)
        for who, color in (("You", ACCENT), ("Jarvis", "#71efd0"), ("Info", "#a0b7c9")):
            self.history.tag_configure(who, foreground=color)
        self.line("Info", "Say Jarvis to begin. Listening stays active for two minutes after each request.")
        self.line("Info", "Chat sends text to DeepSeek. Screen questions and desktop tasks can also send images.")

    def conversation(self):
        self.panel.deiconify()
        self.panel.lift()
        self.entry.focus_set()

    def popup(self, x, y):
        if self.menu is not None:
            self.menu.destroy()
        m = self.menu = tk.Menu(self.root, tearoff=False)
        m.add_command(label="Jarvis   ·   " + self.state()[1], state="disabled")
        m.add_separator()
        m.add_command(label="Open conversation", command=self.conversation)
        if self.tray and self.tray.present:
            hidden = self.root.state() == "withdrawn"
            m.add_command(
                label="Show orb" if hidden else "Hide orb",
                command=self.root.deiconify if hidden else self.root.withdraw,
            )
        m.add_command(label="Unmute microphone" if self.muted else "Mute microphone", command=self.mute)
        m.add_command(label="Return to ready", command=self.ready)
        m.add_command(label="Stop all tasks", command=self.stop)
        m.add_separator()
        settings = tk.Menu(m, tearoff=False)
        m.add_cascade(label="Settings", menu=settings)
        self.screen_var = tk.BooleanVar(value=self.watch_on)
        settings.add_checkbutton(
            label="Allow on-demand screen access", variable=self.screen_var, command=self.toggle_screen
        )
        self.ask_var = tk.BooleanVar(value=not self.jobs.hands_free)
        settings.add_checkbutton(label="Ask before every desktop step", variable=self.ask_var, command=self.toggle_ask)
        mic = tk.Menu(settings, tearoff=False)
        settings.add_cascade(label="Microphone", menu=mic)
        self.device_var = tk.IntVar(value=-1 if self.audio.device is None else self.audio.device)
        try:
            devices = self.audio.devices()
        except Exception:
            devices = []
        for index, label in [(-1, "Windows default"), *devices]:
            mic.add_radiobutton(label=label, value=index, variable=self.device_var, command=self.select_input)
        self.voice_var = tk.StringVar(value=self.audio.voice_name)
        settings.add_separator()
        settings.add_command(label=self.voicestatus, state="disabled")
        for name, label in (
            ("ryan", "Ryan  (Microsoft neural, online)"),
            ("george", "Kokoro George  (offline)"),
            ("piper", "Piper English UK  (offline)"),
        ):
            settings.add_radiobutton(
                label=label, variable=self.voice_var, value=name, command=lambda n=name: self.choose_voice(n)
            )
        settings.add_command(
            label="Retry voice" if "retry" in self.voicestatus else "Test voice", command=self.voice_test
        )
        m.add_separator()
        m.add_command(label="Exit Jarvis", command=self.close)
        try:
            m.tk_popup(x, y)
        finally:
            if not self.stopping:
                m.grab_release()

    def select_input(self):
        n = self.device_var.get()
        self.audio.device = None if n == -1 else n
        self.wake.clear()
        self.mic = "starting"
        self.audio.restart.set()
        self.save()

    def ready(self):
        self.wake.clear()
        self.probed = None
        self.audio.hearing = None
        self.audio.interrupt()

    def toggle_screen(self):
        self.watch_on = not self.watch_on
        self.screen.enable(self.watch_on)
        if not self.watch_on:
            self.stop()
        self.save()

    def toggle_ask(self):
        self.jobs.hands_free = not self.jobs.hands_free
        self.save()

    def choose_voice(self, name):
        if self.audio.choose(name):
            self.save()
        else:
            self.line("Info", "Voice setup is already running.")

    def voice_test(self):
        if "retry" in self.voicestatus:
            background(self.audio.install)
        else:
            self.audio.say(PHRASES["here"])

    def move(self, x, y):
        l, t, r, b = work_area(x + 80, y + 95)
        self.x, self.y = max(l, min(x, r - 160)), max(t, min(y, b - 190))
        self.root.geometry("160x190" + coords(self.x, self.y))

    def save(self):
        try:
            PREFS.parent.mkdir(parents=True, exist_ok=True)
            PREFS.write_text(
                json.dumps(
                    dict(
                        x=self.x,
                        y=self.y,
                        muted=self.muted,
                        watch=self.watch_on,
                        voice=self.audio.voice_name,
                        device=self.audio.device,
                        ask_steps=not self.jobs.hands_free,
                        voice_version=2,
                    )
                )
            )
        except OSError:
            self.line("Info", "Couldn't save the widget position.")

    def down(self, e):
        self.pressed = (e.x_root, e.y_root, self.x, self.y)
        self.moved = False

    def drag(self, e):
        if self.pressed:
            a, b, x, y = self.pressed
            if self.moved or abs(e.x_root - a) + abs(e.y_root - b) > 4:
                self.moved = True
                self.move(x + e.x_root - a, y + e.y_root - b)

    def release(self, e):
        self.pressed = None
        if self.moved:
            self.save()
        elif e.y >= 157 or self.muted or self.mic != "ready":
            self.popup(e.x_root, e.y_root)
        else:
            self.audio.interrupt()
            self.wake.arm(monotonic())

    def post(self, kind, data):
        self.events.put((kind, data))

    def line(self, author, text):
        h = self.history
        h.configure(state="normal")
        h.insert("end", author.upper() + "   ", author)
        h.insert("end", jarvis.redact(jarvis.scrub(text)) + "\n")
        if int(h.index("end-1c").split(".")[0]) > 120:
            h.delete("1.0", "12.0")
        h.configure(state="disabled")
        h.see("end")

    def mute(self):
        self.muted = not self.muted
        self.audio.hearing = None
        self.probed = None
        self.wake.clear()
        if self.muted:
            self.audio.pause.set()
        else:
            self.mic = "starting"
            self.audio.pause.clear()
        self.audio.restart.set()
        self.save()

    def typed(self, event=None):
        text = self.entry.get().strip()
        self.entry.delete(0, "end")
        if text:
            self.submit(WAKE.sub("", text, count=1) or "are you there")

    def reply(self, text):
        self.line("Jarvis", text)
        self.audio.say(text)

    def submit(self, text):
        self.audio.interrupt()
        self.line("You", text)
        cmd = text.lower().strip(" !?.,")
        if self.confirming is not None and (said := yes_no(text)) is not None:
            self.resolve(said)
        elif cmd in {"stop", "cancel", "stop all", "cancel everything", "stop everything"}:
            self.stop()
        elif cmd in {"go to sleep", "stand by", "standby", "stop listening", "return to ready"}:
            self.ready()
        elif cmd in {"mute mic", "mute microphone"}:
            if not self.muted:
                self.mute()
        elif cmd in {"stop watching", "stop watching my screen", "screen off", "pause screen"}:
            if self.watch_on:
                self.toggle_screen()
        elif cmd in {"test voice", "/voice"}:
            self.reply(PHRASES["here"])
        elif cmd in {"stop talking", "quiet", "be quiet"}:
            return
        elif cmd in {"show panel", "show tasks"}:
            self.conversation()
        elif answer := local_answer(text):
            self.reply(answer)
        else:
            busy = bool(self.jobs.pending)
            self.jobs.submit(text)
            if busy:
                self.audio.say(PHRASES["queued"])

    def sound(self, data):
        if self.muted:
            return
        if "started" in data:
            self.audio.hearing = data["started"]
            return
        text, start = data["text"], data["start"]
        overlap = data.get("overlap", False)
        spoken = self.audio.last_phrase
        if data.get("partial"):
            # A probe may stop audio, but only the final transcript may submit a request.
            if self.probed != start and interrupt_text(text, spoken):
                self.probed = start
                self.audio.interrupt()
                self.wake.arm(start)
            return
        if self.audio.hearing == start:
            self.audio.hearing = None
        if overlap:
            tagged = interrupt_text(text, spoken)
            if tagged:
                text = tagged
            elif spoken == PHRASES["ready"]:
                text = re.sub(r"^yes[ ,]+sir\b[,.!? ]*", "", text, flags=re.I)
                if playback_echo(text, spoken):
                    text = ""
            elif playback_echo(text, spoken) or (overlap == 1 and self.probed != start):
                self.probed = None
                return
        self.probed = None
        request = self.wake.heard(text, start)
        if request == "":
            self.audio.interrupt()
            self.audio.say(PHRASES["ready"])
        elif request:
            self.submit(request)

    def stop(self):
        self.ready()
        self.jobs.stop()
        self.line("Info", "Stop requested. Cleared the waiting tasks.")
        self.audio.say(PHRASES["stopped"])

    def event(self, kind, data):
        if kind == "menu":
            self.popup(*data)
        elif kind == "readd":
            self.add_tray()
        elif kind == "show":
            self.root.deiconify()
            self.root.lift()
        elif kind == "exit":
            self.close()
        elif kind == "mic":
            self.mic = data
            self.audio.hearing = None
            self.probed = None
        elif kind == "sound":
            self.sound(data)
        elif kind == "note":
            self.line("Info", data)
        elif kind == "voice":
            self.voicestatus = data
        elif kind == "ask":
            self.dialogs.append(data)
        elif kind == "working":
            gen, n, mode = data
            if gen == self.jobs.generation:
                self.line("Info", f"Task {n}  /  {mode}")
        elif kind == "finished":
            gen, n, text = data
            if gen == self.jobs.generation:
                self.jobs.pending.pop(n, None)
                self.reply(text)
        elif kind == "reply":
            self.reply(data)
        elif kind == "spoke":
            # Keep listening for a follow-up after every reply, counted from the end of the speech.
            if not self.muted:
                self.wake.arm(monotonic())

    def ask(self):
        """Show a non-blocking approval card and ask aloud. Yes or no can be spoken or clicked."""
        gen, title, prompt, spoken, result, done = self.dialogs.popleft()
        if done.is_set() or gen != self.jobs.generation:
            done.set()
            return
        card = tk.Toplevel(self.root)
        card.title(title)
        card.configure(bg=BG, padx=18, pady=14)
        card.attributes("-topmost", True)
        card.resizable(False, False)
        tk.Label(card, text=title, bg=BG, fg=ACCENT, font=("Segoe UI Semibold", 11)).pack(anchor="w")
        tk.Label(
            card, text=jarvis.redact(prompt), bg=BG, fg=INK, font=("Segoe UI", 10), justify="left", wraplength=380
        ).pack(anchor="w", pady=(6, 4))
        tk.Label(card, text="Say yes or no, or click.", bg=BG, fg="#a0b7c9", font=("Segoe UI", 9)).pack(anchor="w")
        row = tk.Frame(card, bg=BG)
        row.pack(fill="x", pady=(12, 0))
        button(row, "No", lambda: self.resolve(False)).pack(side="right")
        button(row, "Yes", lambda: self.resolve(True)).pack(side="right", padx=(0, 8))
        card.protocol("WM_DELETE_WINDOW", lambda: self.resolve(False))
        card.bind("<Escape>", lambda _: self.resolve(False))
        card.update_idletasks()
        l, t, r, b = work_area(self.x, self.y)
        card.geometry(
            coords(max(l, min(self.x - card.winfo_width() - 12, r - card.winfo_width())), max(t, self.y - 40))
        )
        self.confirming = (result, done, card)
        self.line("Jarvis", spoken)
        self.audio.interrupt()
        self.audio.say(spoken)
        self.wake.arm(monotonic())

    def resolve(self, yes):
        if self.confirming is None:
            return
        result, done, card = self.confirming
        self.confirming = None
        if not done.is_set():
            result.append(bool(yes))
            done.set()
            self.line("Info", "Approved." if yes else "Declined.")
        try:
            card.destroy()
        except tk.TclError:
            pass

    def state(self):
        count = len(self.jobs.pending)
        if self.confirming is not None:
            return "alert", "SAY YES / NO"
        if self.muted:
            return "paused", "MIC OFF"
        if self.mic != "ready":
            return ("idle", "STARTING") if self.mic == "starting" else ("alert", "MIC OFFLINE")
        if self.audio.playing:
            return "active", "SPEAKING"
        if monotonic() < self.wake.until:
            return "active", "LISTENING" if not count else f"LISTENING  /  {count}"
        if count:
            return "work", f"WORKING   /   {count}"
        return "idle", "JARVIS  /  READY"

    def get_frame(self, state, index):
        return ImageTk.PhotoImage(frame(state, index), master=self.root)

    def update(self):
        if self.stopping:
            return
        self.timer = self.root.after(45, self.update)
        while not self.events.empty():
            self.event(*self.events.get())
            if self.stopping:
                return
        state, label = self.state()
        if state == "paused":
            self.tick = 0
        else:
            self.tick = (self.tick + (1 if state == "idle" else 2)) % 96
        self.image = self.get_frame(state, self.tick)
        self.canvas.itemconfig(self.orb, image=self.image)
        if label != self.old_badge:
            self.old_badge = label
            self.pill = ImageTk.PhotoImage(badge(label, state), master=self.root)
            self.canvas.itemconfig(self.label, image=self.pill)
        if self.confirming is not None and self.confirming[1].is_set():
            # The task timed out or was stopped: no answer means no.
            self.resolve(False)
        if self.dialogs and self.confirming is None:
            self.ask()

    def close(self):
        if self.stopping:
            return
        self.stopping = True
        self.root.after_cancel(self.timer)
        if self.tray_retry is not None:
            self.root.after_cancel(self.tray_retry)
        if self.tray:
            try:
                self.tray.close()
            except Exception:
                pass
            self.tray = None
        self.screen.enable(False)
        self.jobs.stop()
        self.audio.close()
        self.save()
        self.root.destroy()


def main():
    if sys.stdout is None:
        sys.stdout = sys.stderr = open(os.devnull, "w")
    os.chdir(jarvis.ROOT)
    mutex = win32event.CreateMutex(None, False, "Local\\FreefallJarvisWidget")
    if win32api.GetLastError() == 183:
        reveal_running()
        return
    ensure_dpi_aware()
    root = tk.Tk()
    root.withdraw()
    try:
        if not jarvis.KEY_FILE.exists():
            raise FileNotFoundError
        jarvis.configure()
    except Exception:
        key = simpledialog.askstring("Jarvis", "Enter your DeepSeek key to enable chat", show="*", parent=root)
        if not key:
            return
        jarvis.save_key(key)
        jarvis.configure()
    app = Companion(root)
    root.deiconify()
    try:
        root.mainloop()
    finally:
        app.screen.enable(False)
        app.audio.close()
        win32api.CloseHandle(mutex)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        messagebox.showerror("Jarvis", jarvis.redact(str(exc)))
