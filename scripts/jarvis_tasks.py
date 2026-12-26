"""Wake routing and independent conversation and desktop queues."""

import asyncio
import re
import threading
from difflib import SequenceMatcher
from datetime import datetime
from queue import Queue
from time import monotonic, sleep

import httpx

import jarvis
import jarvis_desktop
from jarvis_desktop import SITES, app_request, browser_url, google_search, launch, whatsapp_request
from jarvis_voice import PHRASES, background

NAME = r"(?:jarv[ei]s|jarviss|jarvice|jarvas|jarvus|javis|jervis|jar\s+vis|j[. ]a[. ]r[. ]v[. ]i[. ]s)"
WAKE = re.compile(
    r"^\s*(?:(?:hey|hi|hello|okay|ok|yo|good morning|good evening)[\s,!.:-]+)?" + NAME + r"\b[\s,.!?:\u2013\u2014-]*",
    re.I,
)
# Hands-free mode answers the gate's ordinary questions (a click scored as risky, unknown focus).
# These categories still reach the user, as the safety rules require. A WhatsApp send that the
# user approved up front, with its recipient and text, covers the "send" category of that task only.
PROTECTED = {
    "send": r"send|sends|sending|sent|submit|post|publish|reply|forward|e-?mail",
    "delete": r"delete|deletes|deleting|deleted|remove|removes|erase|trash|recycle bin|wipe|uninstall|format",
    "payment": r"pay|pays|paying|payment|purchase|buy|checkout|check out|subscribe|transfer|place order",
    "credentials": r"password|passcode|credentials?|sign(?:ing)? (?:in|up)|log ?in|login|pin|otp|signature|sign",
    "close": r"quit|close|closes|closing|exit|shut ?down|restart|alt\+f4",
}
PROTECTED = {name: re.compile(r"\b(?:" + words + r")\b", re.I) for name, words in PROTECTED.items()}
YES = re.compile(
    r"(?:yes|yeah|yep|yup|sure|go ahead|do it|send it|send|confirm|confirmed|approve|approved|proceed|okay|ok)"
    r"(?: (?:sir|please|send it|go ahead|do it|jarvis))*"
)
NO = re.compile(
    r"(?:no|nope|don'?t|do not|cancel|stop|deny|denied|don'?t send it|never ?mind)(?: (?:sir|thanks|jarvis))*"
)


def categories(text):
    return {name for name, pattern in PROTECTED.items() if pattern.search(text or "")}


def protected(step, verdict, task, approved=frozenset()):
    """True when a gated step still needs the user in hands-free mode: the gate forces it
    (credentials, payments, a repeated send), or the step, the gate's reason or the task names
    a send, delete, payment, credential or close that the user has not approved for this task."""
    if getattr(verdict, "force", False):
        return True
    return bool((categories(step + " " + (verdict.reason or "")) | categories(task)) - set(approved))


def spoken_question(step, reason):
    words = " ".join(step.split())
    if "send" in categories(words + " " + (reason or "")):
        return f"Shall I go ahead and send it? {words}."
    return f"May I {words}?"


def answer(text):
    """True for a spoken yes, False for a no, None for anything else."""
    text = re.sub(r"[^\w' ]", " ", WAKE.sub("", text.strip(), count=1)).lower()
    text = " ".join(text.split())
    if YES.fullmatch(text):
        return True
    if NO.fullmatch(text):
        return False
    return None


def route(text):
    if whatsapp_request(text):
        return "whatsapp", text
    if app_request(text):
        return "app", text
    if browser_url(text):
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
        r"minimi[sz]e|maximi[sz]e|fill in|paste|copy|send|reply|pause|resume|mute|unmute|skip|"
        r"turn (?:on|off|up|down)|volume|new tab|go back|refresh|reload|delete|rename|save|download|"
        r"create (?:a |an )?(?:new )?(?:file|folder|tab|window|document)|sign out|log out)\b",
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
        # Hands-free: ordinary desktop steps run without approval. Protected steps still ask.
        self.hands_free = True
        # Categories and text the user approved for the running desktop task (a WhatsApp send).
        self.approved, self.approved_text = frozenset(), ""
        # A WhatsApp message waiting for its recipient or text: [name, message, deadline].
        self.awaiting = None
        for name in self.queues:
            background(self.run, name)

    def submit(self, text, mode=None):
        if mode is None and self.awaiting and monotonic() < self.awaiting[2]:
            name, message, _ = self.awaiting
            self.awaiting = None
            if not re.fullmatch(r"(?:never ?mind|cancel|forget it|nothing|no)[.!]*", text.strip(), re.I):
                if name is None:
                    text = (
                        f"send a message to {text.strip(' .')} saying {message}"
                        if message
                        else f"message {text.strip(' .')}"
                    )
                else:
                    text = f"send a message to {name} saying {text.strip()}"
                mode = "whatsapp"
            else:
                self.post("reply", PHRASES["cancelled"])
                return
        if mode is None:
            mode, task = route(text)
        else:
            task = text
        if not task:
            self.post("reply", "What should I do on your screen?")
            return
        self.counter += 1
        item = (self.generation, self.counter, mode, task)
        self.pending[self.counter] = mode
        self.queues["chat" if mode == "chat" else "desktop"].put(item)

    def confirm(self, title, prompt, spoken=None):
        """Wait up to 60 s for Yes, spoken or clicked. No answer means no."""
        done = threading.Event()
        result = []
        generation = self.generation
        self.post("ask", (generation, title, prompt, spoken or "Shall I go ahead?", result, done))
        until = monotonic() + 60
        while not done.wait(0.1):
            if self.generation != generation or monotonic() > until:
                done.set()
                return False
        return self.generation == generation and result == [True]

    def ask_live(self, prompt):
        if self.generation != self.screen_generation:
            return ""
        if self.hands_free:
            return "live"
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
        step = describe_command(cmd)
        # The approved message text cannot make a step ask or skip asking by its words.
        scope, plain = self.screen_text or "", step
        if self.approved_text:
            scope, plain = scope.replace(self.approved_text, " "), plain.replace(self.approved_text, " ")
        if self.hands_free and not protected(plain, verdict, scope, self.approved):
            self.post("note", "Auto-approved: " + step)
            return True
        return await asyncio.to_thread(
            self.confirm, "Allow this action?", step + "\n\n" + verdict.reason, spoken_question(step, verdict.reason)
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

    def whatsapp(self, text, generation):
        kind, name, message = whatsapp_request(text) or ("other", None, None)
        if kind == "send" and (name is None or message is None):
            self.awaiting = [name, message, monotonic() + 90]
            return "Who should I send it to?" if name is None else f"What should I say to {name}?"
        try:
            jarvis_desktop.open_whatsapp()
        except OSError:
            return "I couldn't open WhatsApp. Check that it is installed."
        if kind == "other" and re.fullmatch(
            r"(?:please )?(?:open|launch|start|go to) (?:the )?whats ?app(?: app)?[.!?]*", text.strip(), re.I
        ):
            return "Opening WhatsApp."
        if kind == "send":
            if not self.confirm(
                "Send this WhatsApp message?",
                f"To: {name}\n\n{message}",
                f"Send {message} to {name} on WhatsApp?",
            ):
                return PHRASES["cancelled"]
            self.approved, self.approved_text = frozenset({"send"}), message
        # Give the app a moment to come to the front before the first screenshot.
        for _ in range(25):
            if generation != self.generation:
                return PHRASES["cancelled"]
            sleep(0.1)
        if kind == "send":
            return (
                "live",
                f'WhatsApp Desktop is open. Click the "Search or start a new chat" box at the top of the chat list, '
                f'type "{name}", then click the chat whose name best matches "{name}". Click the message box at the '
                f'bottom ("Type a message"), type this message exactly and press Enter to send it: "{message}". '
                f"Check it appears in the chat, then stop. If no chat matches {name}, stop and say so.",
            )
        return "live", "WhatsApp Desktop is open. " + text

    def desktop_request(self, mode, text, generation):
        self.screen_generation, self.screen_text = generation, text
        self.approved, self.approved_text = frozenset(), ""
        if mode == "whatsapp":
            result = self.whatsapp(text, generation)
            if isinstance(result, str):
                return result
            mode, text = result
            self.screen_text = text
        if mode == "search" and not app_request(text):
            url = browser_url(text)
            site = "YouTube" if "youtube.com" in url else "Google"
            try:
                launch("Chrome", url=url)
            except OSError:
                return "I couldn't start Chrome. Check its Windows installation."
            return f"Searching {site} in Chrome." if site == "Google" else "Here it is on YouTube."
        if mode in {"app", "search"}:
            name, rest = app_request(text) if mode == "app" else ("Chrome", text)
            query = url = None
            if name.startswith("site:"):
                url, name = SITES[name[5:]], "Chrome"
                if rest and (found := browser_url(rest)):
                    url, rest = found, ""
            if name in {"Chrome", "Edge"} and not url:
                query = google_search(rest)
                if query and re.search(r"\b(?:and then|then|and (?:click|select|open|scroll|read))\b", query, re.I):
                    query = None
                elif rest and (found := browser_url(rest)) and "youtube.com" in found:
                    url, rest = found, ""
            label = name[4:].title() if name.startswith("app:") else name
            try:
                if name.startswith("app:"):
                    jarvis_desktop.launch_app(jarvis_desktop.start_apps()[name[4:]])
                elif query:
                    launch(name, query=query)
                    return f"Searching Google in {name}."
                elif url:
                    launch(name, url=url)
                else:
                    launch(name)
            except (OSError, KeyError):
                return f"I couldn't start {label}. Check its Windows installation."
            if not rest:
                return f"Opening {label}."
            sleep(1.5)
            text = f"In {label}, {rest}"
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
                    # The model hands computer tasks back instead of telling the user to type commands.
                    action = re.match(r"\s*ACTION:\s*(.+)", result or "", re.S)
                    if action and generation == self.generation:
                        instruction = " ".join(action[1].split())[:400]
                        self.post("note", "Doing: " + instruction)
                        handoff = route(instruction)[0]
                        self.submit(instruction, None if handoff != "chat" else "live")
                        result = "Right away, sir."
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
        self.awaiting = None
        self.pending.clear()
        if self.stop_screen:
            self.stop_screen("Cancelled from the widget")
        for task in (self.chat_task, self.preview_task):
            if task and not task.done():
                try:
                    task.get_loop().call_soon_threadsafe(task.cancel)
                except RuntimeError:
                    pass


INTERRUPT = re.compile(r"\b" + NAME + r"\b", re.I)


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
