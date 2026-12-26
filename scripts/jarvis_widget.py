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
import jarvis_cursor
import jarvis_desktop
from freefall._win32 import ensure_dpi_aware
from jarvis_desktop import Screen
from jarvis_art import KEY, badge, frame
from jarvis_memory import Memory
from jarvis_tasks import Jobs, Wake, answer as yes_no, local_answer, WAKE, playback_echo, interrupt_text
from jarvis_tray import Tray, reveal_running
from jarvis_voice import Audio, PHRASES, background

PREFS = jarvis.ROOT / "runs/jarvis/widget.json"
MEMORY = jarvis.ROOT / "runs/jarvis/memory.json"
STOP_ALL = {"stop all", "cancel all", "cancel everything", "stop everything", "stop all tasks", "cancel all tasks"}
QUIET = {"stop talking", "quiet", "be quiet", "stop speaking", "shush", "silence", "enough"}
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
        self.memory = Memory(MEMORY)
        self.jobs = Jobs(self.post, self.screen, memory=self.memory)
        self.jobs.speaker = self.audio
        self.turns = deque(maxlen=30)
        self.last_final = None
        self.listening = False
        self.watch_on = True
        self.tray = None
        self.tray_retry = None
        self.voicestatus = "Loading voice"
        self.probed = None
        self.menu = None
        self.wake = Wake(always=True)
        self.mic = "starting"
        self.tick = 0
        self.pressed = None
        self.confirming = None
        self.dialogs = deque()
        self.stopping = False
        self.muted = False
        self.old_badge = None
        root.title("Jarvis Â· Freefall")
        root.overrideredirect(True)
        root.configure(bg=KEY)
        root.attributes("-transparentcolor", KEY, "-topmost", True)
        left, top, right, bottom = work_area(0, 0)
        x, y = right - 196, bottom - 230
        settings = {}
        try:
            settings = json.loads(PREFS.read_text())
            x, y = int(settings["x"]), int(settings["y"])
            self.muted = bool(settings.get("muted"))
            self.watch_on = bool(settings.get("watch", True))
            self.wake.always = settings.get("always", True) is not False
            if isinstance(settings.get("device"), int):
                self.audio.device = settings["device"]
            # Version 2 settings made Ryan the default voice. Earlier files only stored the old default.
            if settings.get("voice_version") == 2 and settings.get("voice") in {"piper", "george", "ryan"}:
                self.audio.voice_name = settings["voice"]
            elif settings.get("voice") == "piper":
                self.audio.voice_name = "piper"
            self.jobs.hands_free = not settings.get("ask_steps", False)
            self.memory.enabled = settings.get("memory") is True
        except (OSError, ValueError, KeyError, TypeError):
            pass
        if self.muted:
            self.audio.pause.set()
        self.cursor = jarvis_cursor.Cursor(
            jarvis_cursor.load(settings), note=lambda text: self.post("note", text), save=self.save
        )
        self.jobs.visual = self.cursor.visual
        self.jobs.on_capture = self.cursor.capture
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
            self.cursor.start()
            # Read the Start menu once in the background, so the first app request never waits for it.
            background(jarvis_desktop.start_apps)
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
        m.add_command(label="Jarvis   Â·   " + self.state()[1], state="disabled")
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
        tasks = tk.Menu(m, tearoff=False)
        active = self.jobs.active()
        m.add_cascade(label=f"Tasks  ({len(active)})" if active else "Tasks", menu=tasks)
        for job in active:
            state = "running" if job.status == "running" else "waiting"
            tasks.add_command(
                label=f"Cancel task {job.id}:  {job.title}  ({state})", command=lambda j=job: self.cancel_job(j)
            )
        if not active:
            tasks.add_command(label="Nothing running", state="disabled")
        m.add_command(label="Stop all tasks", command=self.stop)
        m.add_separator()
        m.add_cascade(label="Cursor & Effects", menu=self.cursor.menu(m, self.root))
        settings = tk.Menu(m, tearoff=False)
        m.add_cascade(label="Settings", menu=settings)
        self.screen_var = tk.BooleanVar(value=self.watch_on)
        settings.add_checkbutton(
            label="Allow on-demand screen access", variable=self.screen_var, command=self.toggle_screen
        )
        self.ask_var = tk.BooleanVar(value=not self.jobs.hands_free)
        settings.add_checkbutton(label="Ask before every desktop step", variable=self.ask_var, command=self.toggle_ask)
        self.always_var = tk.BooleanVar(value=self.wake.always)
        settings.add_checkbutton(
            label="Listen without the wake word", variable=self.always_var, command=self.toggle_always
        )
        self.memory_var = tk.BooleanVar(value=self.memory.enabled)
        settings.add_checkbutton(
            label="Remember preferences I ask for  (this PC only)", variable=self.memory_var, command=self.toggle_memory
        )
        saved = tk.Menu(settings, tearoff=False)
        settings.add_cascade(label=f"Saved preferences  ({len(self.memory.items)})", menu=saved)
        for n, item in enumerate(self.memory.items, 1):
            saved.add_command(label=f"Forget:  {item['text']}", command=lambda i=n: self.forget(i))
        saved.add_separator()
        saved.add_command(
            label="Forget all", command=self.forget_all, state="normal" if self.memory.items else "disabled"
        )
        settings.add_command(label="Show diagnostics", command=self.diagnostics)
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

    def ready(self, doze=True):
        """End follow-up listening. Dozing also needs "Jarvis" again when always listening is on."""
        if doze:
            self.wake.doze()
        else:
            self.wake.clear()
        self.probed = None
        self.audio.hearing = None
        self.audio.interrupt()
        self.jobs.sleep()

    def toggle_screen(self):
        self.watch_on = not self.watch_on
        self.screen.enable(self.watch_on)
        if not self.watch_on:
            # Off means off at once: queued and running screen work is cancelled. Chat continues.
            count = self.jobs.screen_off()
            self.line("Info", "Screen access is off." + (f" Cancelled {count} screen task(s)." if count else ""))
            self.audio.say("Screen access is off.")
        self.save()

    def toggle_ask(self):
        self.jobs.hands_free = not self.jobs.hands_free
        self.save()

    def toggle_always(self):
        self.wake.always = not self.wake.always
        self.wake.dozing = False
        self.line(
            "Info",
            "Listening without the wake word. Nearby speech can be taken as a request. Say Jarvis, go to sleep "
            "to pause it, or mute the microphone."
            if self.wake.always
            else "Say Jarvis first. Follow-ups work without it for two minutes.",
        )
        self.save()

    def toggle_memory(self):
        self.memory.enabled = not self.memory.enabled
        self.line(
            "Info",
            "Memory is on. Only what you ask me to remember is saved, on this PC."
            if self.memory.enabled
            else "Memory is off. Saved preferences stay until you forget them.",
        )
        self.save()

    def forget(self, number):
        self.line("Info", self.memory.forget(str(number)) or "Nothing to forget.")
        self.save()

    def forget_all(self):
        self.line("Info", self.memory.handle("forget everything"))

    def cancel_job(self, job):
        if self.jobs.cancel(job):
            self.line("Info", f"Cancelled task {job.id}.")

    def diagnostics(self):
        """Local timings for recent turns, in milliseconds. Nothing is sent anywhere."""

        def median(values):
            values = sorted(values)
            return round(values[len(values) // 2] * 1000) if values else None

        def span(a, b):
            return [t[b] - t[a] for t in self.turns if t.get(a) is not None and t.get(b) is not None]

        rows = {
            "speech end to transcript": span("speech_end", "transcript"),
            "transcript to first token": span("transcript", "first_token"),
            "first token to first audio": span("first_token", "first_pcm"),
            "transcript to first sound": span("transcript", "first_write"),
        }
        parts = [f"{name} {median(v)} ms (n={len(v)})" for name, v in rows.items() if v]
        if self.audio.stops:
            parts.append(f"interrupt to silence {median(list(self.audio.stops))} ms (n={len(self.audio.stops)})")
        self.line("Info", "Timings: " + ("; ".join(parts) if parts else "no voice turns measured yet."))
        self.line(
            "Info",
            f"Mic {self.mic}. Voice {self.voicestatus}. Screen access {'on' if self.watch_on else 'off'}. "
            f"Memory {'on' if self.memory.enabled else 'off'}. Active tasks {len(self.jobs.active())}.",
        )
        self.conversation()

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
        self.cursor.orb = (self.x + 80, self.y + 80)

    def save(self):
        try:
            PREFS.parent.mkdir(parents=True, exist_ok=True)
            try:
                kept = json.loads(PREFS.read_text())  # keep fields this version does not know about
                kept = kept if isinstance(kept, dict) else {}
            except (OSError, ValueError):
                kept = {}
            PREFS.write_text(
                json.dumps(
                    dict(
                        kept,
                        x=self.x,
                        y=self.y,
                        muted=self.muted,
                        watch=self.watch_on,
                        voice=self.audio.voice_name,
                        device=self.audio.device,
                        ask_steps=not self.jobs.hands_free,
                        always=self.wake.always,
                        memory=self.memory.enabled,
                        voice_version=2,
                        cursor=self.cursor.prefs,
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

    def reply(self, text, turn=None):
        self.line("Jarvis", text)
        self.audio.say(text, turn)

    def submit(self, text, start=None, turn=None, during_speech=None):
        """One accepted user turn. Speech stops; jobs that are already running keep going."""
        if during_speech is None:
            during_speech = self.audio.busy()
        self.audio.interrupt_current()
        self.line("You", text)
        cmd = text.lower().strip(" !?.,")
        if self.confirming is not None:
            said = yes_no(text)
            # An approval binds to the question on screen: speech that began before it was asked is stale.
            if said is not None and start is not None and start < self.confirming[3]["shown"]:
                self.line("Info", "Ignored an answer that began before the question.")
                return
            if said is not None:
                self.resolve(said)
                return
            if self.jobs.edit_draft(text):
                self.line("Info", "Changed the draft. The earlier approval no longer applies.")
                self.resolve(False, quiet=True)
                return
        if cmd in STOP_ALL:
            self.stop()
        elif cmd in {"stop", "cancel", "jarvis stop"}:
            # Over speech, "stop" means stop talking. Tasks keep running; "stop all" cancels them.
            if during_speech:
                self.audio.interrupt()
            else:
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
        elif cmd in QUIET:
            self.audio.interrupt()
        elif cmd in {"show panel", "show tasks"}:
            self.conversation()
        elif local := local_answer(text):
            self.reply(local, turn)
        elif (said := yes_no(text)) is not None and not self.jobs.awaiting and self.jobs.clarify is None:
            # A yes or no with no question waiting approves nothing and needs no model call.
            self.reply("Nothing is waiting for approval, sir." if said else "Very well.", turn)
        else:
            self.jobs.submit(text, turn=turn)
        if turn is not None:
            self.turns.append(turn)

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
                self.audio.interrupt_current()
                self.wake.arm(start)
            return
        if self.audio.hearing == start:
            self.audio.hearing = None
        if start == self.last_final:
            return  # one submission per utterance: never act on the same speech twice
        during = bool(overlap) or self.probed == start
        turn = {"start": start, "speech_end": data.get("end"), "transcript": data.get("received")}
        if overlap:
            tagged = interrupt_text(text, spoken)
            if tagged:
                text = tagged
            elif spoken == PHRASES["ready"]:
                text = re.sub(r"^yes[ ,]+(?:sir|boss)\b[,.!? ]*", "", text, flags=re.I)
                if playback_echo(text, spoken):
                    text = ""
            elif playback_echo(text, spoken) or (overlap == 1 and self.probed != start):
                self.probed = None
                return
        self.probed = None
        request = self.wake.heard(text, start)
        if request is None and self.confirming is not None and start >= self.confirming[3]["shown"]:
            # While a question waits, an untagged yes, no or draft change answers it. It does not
            # open or extend follow-up listening.
            if yes_no(text) is not None or self.jobs.edit_draft(text, apply=False):
                self.last_final = start
                self.submit(text, start, during_speech=during)
            return
        if request == "":
            self.audio.interrupt_current()
            self.audio.say(PHRASES["ready"])
        elif request:
            self.last_final = start
            self.submit(request, start, turn, during_speech=during)

    def stop(self):
        self.ready(doze=False)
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
            gen, n, text, *rest = data
            if gen == self.jobs.generation:
                self.jobs.pending.pop(n, None)
                if rest and rest[0]:
                    self.line("Jarvis", text)  # already spoken while it streamed
                else:
                    self.reply(text)
        elif kind == "reply":
            self.reply(data)
        elif kind == "sleep":
            self.ready()
        elif kind == "memory":
            self.save()
        elif kind == "spoke":
            # Only accepted user turns extend follow-up listening. Jarvis's own replies never do.
            pass

    def ask(self):
        """Show a non-blocking approval card and ask aloud. Yes or no can be spoken or clicked."""
        gen, title, prompt, spoken, meta, result, done = self.dialogs.popleft()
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
        # The answer must come after this moment, for this card only. Follow-up listening is not extended.
        meta = {**meta, "shown": monotonic()}
        self.confirming = (result, done, card, meta)
        self.line("Jarvis", spoken)
        self.audio.interrupt_current()
        self.audio.say(spoken)

    def resolve(self, yes, quiet=False):
        if self.confirming is None:
            return
        result, done, card, _ = self.confirming
        self.confirming = None
        if not done.is_set():
            result.append(bool(yes))
            done.set()
            if not quiet:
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
        following = monotonic() < self.wake.until
        if self.listening and not following:
            self.jobs.sleep()  # follow-up listening ended: "it" and "that" no longer refer to anything
        self.listening = following
        if following:
            return "active", "LISTENING" if not count else f"LISTENING  /  {count}"
        if count:
            return "work", f"WORKING   /   {count}"
        if self.wake.always and not self.wake.dozing:
            return "idle", "JARVIS  /  LISTENING"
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
        self.cursor.close()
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
        app.cursor.close()
        app.audio.close()
        win32api.CloseHandle(mutex)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        messagebox.showerror("Jarvis", jarvis.redact(str(exc)))
