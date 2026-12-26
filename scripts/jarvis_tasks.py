"""Wake routing and independent conversation and desktop queues."""

import asyncio
import re
import threading
from difflib import SequenceMatcher
from datetime import datetime
from queue import Queue
from time import monotonic

import httpx

import jarvis
from jarvis_desktop import app_request, google_search, launch
from jarvis_voice import PHRASES, background

WAKE = re.compile(
    r"^\s*(?:(?:hey|hi|hello|okay|ok|yo|good morning|good evening)[\s,!.:-]+)?"
    r"(?:jarv[ei]s|jarviss|jarvice|jar\s+vis|j[. ]a[. ]r[. ]v[. ]i[. ]s)\b[\s,.!?:\u2013\u2014-]*",
    re.I,
)


def route(text):
    if app_request(text):
        return "app", text
    if google_search(text):
        return "search", text
    for prefix, lane in (
        ("/screen", "preview"),
        ("/live", "live"),
        ("control my screen", "live"),
        ("screen task", "live"),
        ("look at my screen", "preview"),
        ("check my screen", "preview"),
    ):
        m = re.match(re.escape(prefix) + r"\b[\s:,.!-]*", text, re.I)
        if m:
            return lane, text[m.end() :].strip() or ("Describe my screen." if lane == "preview" else "")
    # Examples, general questions and quoted instructions must stay text-only.
    cleaned = re.sub(r"^(?:(?:can|could|would) you )?(?:please[ ,]+)?", "", text.strip(), flags=re.I)
    if re.search(r"\bon my screen\b", cleaned, re.I) and re.match(
        r"^(?:explain|what|why|how|tell me|read|describe)\b", cleaned, re.I
    ):
        return "preview", text
    if re.match(
        r"^(?:explain|define|how (?:do|would|can|to)|what does|write (?:an?|some)|tell me how|"
        r"open[- ]source|type of|focus on|press release|select .* from|copy of|go to sleep)\b",
        cleaned,
        re.I,
    ):
        return "chat", text
    if re.match(
        r"^(?:open|launch|start up|switch to|(?:double |right )?click|scroll|select|press|type|focus|go to|"
        r"navigate to|search google|search (?:on |in )?(?:chrome|the browser)|close|move the mouse|drag|resize|"
        r"minimi[sz]e|maximi[sz]e|fill in|paste|copy)\b",
        cleaned,
        re.I,
    ):
        return "live", text
    if re.search(
        r"\b(?:on (?:my|the|this) screen|(?:see|read|describe|summari[sz]e|review|inspect|analyse|analyze) "
        r"(?:my |the |this |current )*(?:screen|window|desktop)|what (?:do|can) you see(?=[?.! ]*$)|what am i looking at)\b",
        cleaned,
        re.I,
    ):
        return "preview", text
    return "chat", text


def local_answer(text):
    text = text.lower().strip(" !?.,")
    if text in {"hello", "hi", "hey", "are you there", "are you online", "can you hear me"}:
        return PHRASES["here"]
    if text in {"time", "what time is it", "what's the time", "tell me the time", "what is the time"}:
        return "It's " + datetime.now().strftime("%I:%M %p").lstrip("0") + "."
    if text in {"what's the date", "what day is it", "what is today's date", "what is the date"}:
        return datetime.now().strftime("Today is %A, %d %B.")
    return None


class Jobs:
    def __init__(self, post, screen=None):
        self.screen = screen
        self.post = post
        self.history = []
        self.generation = 0
        self.stop_screen = None
        self.chat_task = None
        self.preview_task = None
        self.queues = {"chat": Queue(), "desktop": Queue()}
        self.pending = {}
        self.counter = 0
        for name in self.queues:
            background(self.run, name)

    def submit(self, text):
        mode, task = route(text)
        if not task:
            self.post("reply", "What should I do on your screen?")
            return
        self.counter += 1
        item = (self.generation, self.counter, mode, task)
        self.pending[self.counter] = mode
        self.queues["chat" if mode == "chat" else "desktop"].put(item)

    def confirm(self, title, prompt):
        done = threading.Event()
        result = []
        generation = self.generation
        self.post("ask", (generation, title, prompt, result, done))
        until = monotonic() + 60
        while not done.wait(0.1):
            if self.generation != generation or monotonic() > until:
                done.set()
                return False
        return self.generation == generation and result == [True]

    def ask_live(self, prompt):
        if self.generation != self.screen_generation:
            return ""
        return (
            "live"
            if self.confirm(
                "Allow desktop control?",
                "Freefall will send screen images to DeepSeek and "
                "can move the mouse and type. Press Esc twice to stop.\n\n" + self.screen_text,
            )
            else ""
        )

    async def confirm_action(self, cmd, verdict):
        from freefall.safety.gate import describe_command

        if self.generation != self.screen_generation:
            return False
        return await asyncio.to_thread(
            self.confirm, "Allow this action?", describe_command(cmd) + "\n\n" + verdict.reason
        )

    def on_stop_ready(self, stop):
        self.stop_screen = stop
        if self.generation != self.screen_generation:
            stop("Cancelled")

    async def answer(self, generation, text):
        self.chat_task = asyncio.current_task()
        if self.generation != generation:
            return ""
        return await jarvis.chat(text, self.history)

    @property
    def screen_authorized(self):
        return self.screen is not None and self.screen.enabled and self.generation == self.screen_generation

    async def preview(self, generation, text):
        self.preview_task = asyncio.current_task()
        try:
            if generation != self.generation or not self.screen_authorized:
                return "Screen access is off."
            return await self.screen.describe(text)
        finally:
            self.preview_task = None

    def desktop_request(self, mode, text, generation):
        self.screen_generation, self.screen_text = generation, text
        if mode in {"app", "search"}:
            name, rest = app_request(text) if mode == "app" else ("Chrome", text)
            query = None
            if name in {"Chrome", "Edge"}:
                query = google_search(rest)
                if rest.lower().startswith("search for "):
                    query = rest[11:].strip().rstrip(".")
                if query and re.search(r"\b(?:and then|then|and (?:click|select|open|scroll|read))\b", query, re.I):
                    query = None
            try:
                if query:
                    launch(name, query=query)
                    return f"Searching Google in {name}."
                launch(name)
            except OSError:
                return f"I couldn't start {name}. Check its Windows installation."
            if not rest:
                return f"Opening {name}."
            text = f"In {name}, {rest}"
            mode = "live"
            self.screen_text = text
        if self.screen is not None:
            if not self.screen_authorized:
                return "Screen access is off. Enable it in the tray menu."
            if mode == "preview":
                return asyncio.run(self.preview(generation, text))
        elif mode == "preview" and not self.confirm("Share your screen?", "Send a preview to DeepSeek?\n\n" + text):
            return PHRASES["cancelled"]
        if generation != self.generation:
            return PHRASES["cancelled"]
        return jarvis.desktop(text, mode == "live", controls=self)

    def run(self, lane):
        while True:
            generation, number, mode, text = self.queues[lane].get()
            if generation != self.generation:
                continue
            self.post("working", (generation, number, mode))
            try:
                if mode == "chat":
                    result = asyncio.run(self.answer(generation, text))
                else:
                    result = self.desktop_request(mode, text, generation)
            except asyncio.CancelledError:
                result = PHRASES["cancelled"]
            except httpx.HTTPError:
                result = "I couldn't reach DeepSeek. Please check your connection."
            except jarvis.ProviderError as exc:
                result = {
                    401: "DeepSeek rejected the API key.",
                    402: "DeepSeek reports insufficient balance.",
                    429: "DeepSeek is busy. Try again shortly.",
                }.get(exc.status, "DeepSeek could not answer.")
                self.post("note", jarvis.redact(str(exc))[:250])
            except (Exception, SystemExit) as exc:
                self.post("note", jarvis.redact(str(exc))[:250])
                result = "I couldn't finish that request."
            finally:
                if mode == "chat":
                    self.chat_task = None
                else:
                    self.stop_screen = None
            self.post("finished", (generation, number, result))

    def stop(self):
        self.generation += 1
        self.pending.clear()
        if self.stop_screen:
            self.stop_screen("Cancelled from the widget")
        for task in (self.chat_task, self.preview_task):
            if task and not task.done():
                try:
                    task.get_loop().call_soon_threadsafe(task.cancel)
                except RuntimeError:
                    pass


INTERRUPT = re.compile(r"\b(?:jarv[ei]s|jarviss|jarvice|jar\s+vis)\b", re.I)


def words(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def playback_echo(text, spoken):
    """Compare an ASR segment to the matching part of a reply, including short fragments."""
    a, b = words(text), words(spoken)
    if not a or not b:
        return False
    if " " + " ".join(a) + " " in " " + " ".join(b) + " ":
        return True
    if len(a) < 3:
        return False
    best = SequenceMatcher(None, b, a, autojunk=False).find_longest_match()
    offset = max(0, best.a - best.b)
    return SequenceMatcher(None, a, b[offset : offset + len(a)], autojunk=False).ratio() >= 0.73


def interrupt_text(text, spoken):
    """Locate a user's wake name even when Whisper merged it with loudspeaker audio."""
    matches = list(INTERRUPT.finditer(text))
    if not matches:
        return None
    if playback_echo(text, spoken) and INTERRUPT.search(spoken):
        return None
    return text[matches[-1].start() :]


class Wake:
    TIMEOUT = 120.0

    def __init__(self):
        self.until = self.since = 0

    def arm(self, start):
        self.since = start
        self.until = max(start, monotonic()) + self.TIMEOUT

    def clear(self):
        self.until = self.since = 0

    def heard(self, text, started, echo=False):
        """An explicit wake or any accepted follow-up restarts the inactivity timer."""
        if not text or not words(text):
            return None
        match = WAKE.match(text)
        if match:
            text = text[match.end() :].strip()
        elif echo or not self.since < started <= self.until:
            return None
        self.arm(started)
        return text
