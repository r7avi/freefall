"""Wake routing, typed desktop operations and independent conversation and desktop queues."""

import asyncio
import re
import threading
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from datetime import datetime
from queue import Queue
from time import monotonic, sleep

import httpx

import jarvis
import jarvis_desktop
import jarvis_draw
from jarvis_desktop import SITES, app_request, browser_url, google_search, launch, whatsapp_request
from jarvis_stream import INLINE, Speakable
from jarvis_voice import PHRASES, background
from jarvis_windows import ALIASES, BROWSERS, Desk, score

NAME = r"(?:jarv[ei]s|jarviss|jarvice|jarvas|jarvus|javis|jervis|jar\s+vis|j[. ]a[. ]r[. ]v[. ]i[. ]s)"
WAKE = re.compile(
    r"^\s*(?:(?:um|uh|so|well|oh|right)[\s,]+)?(?:(?:hey|hi|hello|okay|ok|yo|good morning|good evening)[\s,!.:-]+)?"
    + NAME
    + r"\b[\s,.!?:\u2013\u2014-]*",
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
# A step that commits a send: Return, a typed line break or a Send button. An approval covers one.
SEND_COMMIT = re.compile(r"\bpress (?:return|enter|ctrl\+return|ctrl\+enter)\b|\\n\"?\s*$|\bsend\b", re.I)
SCREEN_MODES = {"preview", "live", "whatsapp", "draw"}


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


# Verbs that act on the screen. A screen question that also asks for one of these is a live task.
# Only as a command that starts a clause: "and click the first one", not "which file is open?".
ACTS = re.compile(
    r"(?:^|[,.?!;:]\s*|\b(?:and|then|please|now|also)\s+)"
    r"(?:(?:double[- ]|right[- ])?click|tap|press|scroll|type|draw|paint|sketch|drag|select|choose|pick|"
    r"open|close|play|pause|zoom|fill in|hover)\b",
    re.I,
)


def route(text):
    if jarvis_draw.draw_request(plain(text)):
        return "draw", text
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
            rest = text[m.end() :].strip()
            if lane == "preview" and ACTS.search(rest):
                return "live", text  # "look at my screen and click the yellow one" is a task, not a question
            return lane, rest or ("Describe my screen." if lane == "preview" else "")
    # Examples, general questions and quoted instructions must stay text-only.
    cleaned = plain(text) or text.strip()
    if re.search(r"\bon my screen\b", cleaned, re.I) and re.match(
        r"^(?:explain|what|why|how|tell me|read|describe)\b", cleaned, re.I
    ):
        return ("live" if ACTS.search(cleaned) else "preview"), text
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
        r"create (?:a |an )?(?:new )?(?:file|folder|tab|window|document)|sign out|log out|"
        r"draw|paint|sketch|tap|hit|pick|choose|hover|enter|zoom|play the|watch the|like the|"
        r"write (?:in|into|on)|show (?:me )?(?:the )?(?:images|photos|pictures|videos|news|results|maps)|"
        r"(?:go|navigate) (?:back|forward|home|up|down)|find (?:the|a|an) .+ (?:on|in) (?:this|the) (?:page|screen|site))\b",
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
        return ("live" if ACTS.search(cleaned) else "preview"), text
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


LEAD = re.compile(r"^(?:(?:now|and|then|okay|ok|so|also|right|alright|just)[,\s]+)+", re.I)
POLITE = re.compile(r"^(?:(?:can|could|would|will) you (?:please )?|please[, ]+)", re.I)


def plain(text):
    """The request without a leading wake name, filler or politeness, and without end punctuation."""
    text = " ".join(WAKE.sub("", (text or "").strip(), count=1).split())
    for _ in range(2):
        text = POLITE.sub("", LEAD.sub("", text))
    text = re.sub(r"(?:[,\s]+(?:please|for me|thanks|thank you))+[.!?]*$", "", text, flags=re.I)
    return text.strip(" ,.!?")


DESKTOP_INTENT = re.compile(
    r"\b(?:open|launch|start|search|google|look up|play|pause|resume|stop the|skip|send|message|text|type|"
    r"write|reply|answer the|click|tap|press|select|choose|scroll|close|download|upload|install|go to|go back|"
    r"navigate|show me|take me|get me|bring up|pull up|put on|switch|minimi[sz]e|maximi[sz]e|move|snap|find|"
    r"watch|listen to|mute|unmute|volume|turn (?:on|off|up|down)|increase|decrease|enable|disable|set|change|"
    r"fill|copy|paste|save|rename|create|delete|check my|read (?:this|the|my)|zoom|refresh|reload|new tab|"
    r"draw|paint|sketch|pick|hover|drag)\b",
    re.I,
)
KNOWLEDGE = re.compile(
    r"^(?:how|what|why|who|when|where|which|whose|explain|define|describe|tell me|is|are|was|were|does|do|did|"
    r"should|can i|could i|is it)\b",
    re.I,
)


def handoff(user, reply):
    """(instruction, lane) when a chat reply validly hands a desktop task back, else (None, reason).

    The model may only return work the user asked for: exactly one bounded ACTION line that maps
    to a known operation, for a request phrased as a computer task, adding no protected category
    the user did not name. Quoted commands in the request never count. Reason is None when the
    reply is ordinary chat."""
    if not reply or not INLINE.search(reply):
        return None, None
    lines = [line.strip() for line in reply.strip().splitlines() if line.strip()]
    match = re.fullmatch(r"ACTION\s*:\s*(.+)", lines[0], re.I) if len(lines) == 1 else None
    if not match:
        return None, "malformed"
    instruction = " ".join(match[1].split()).strip(" \"'")
    if (
        not re.search(r"[a-z]", instruction, re.I)
        or len(instruction) > 300
        or INLINE.search(instruction)
        or re.search(r"[\x00-\x1f]", instruction)
    ):
        return None, "malformed"
    asked = plain(user)
    if INLINE.search(asked) or re.search(r"[\"\u201c\u2018'].*\b(?:action|command)\b", asked, re.I):
        return None, "quoted"
    if KNOWLEDGE.match(asked) or not DESKTOP_INTENT.search(asked):
        return None, "intent"
    if categories(instruction) - categories(asked):
        return None, "scope"
    lane = route(instruction)[0]
    if lane == "chat":
        # No local operation matches: the live desktop agent looks at the screen and works it out.
        lane = "live"
    return instruction, lane


# A chat reply claiming the assistant cannot act on the computer.
REFUSAL = re.compile(
    r"\b(?:can(?:no|')?t|cannot|unable to|not able to|don'?t have (?:access|the ability|control)|no (?:access|way to))"
    r"\b[^.?!]{0,60}\b(?:screen|computer|control|click|access|device|pc|desktop|interact|browser|mouse)",
    re.I,
)


def wants_desktop(user):
    """The user's words ask for something done on the computer, by the same tests a hand-back passes."""
    asked = plain(user)
    if not asked or INLINE.search(asked) or re.search(r"[\"\u201c\u2018'].*\b(?:action|command)\b", asked, re.I):
        return False
    return not KNOWLEDGE.match(asked) and bool(DESKTOP_INTENT.search(asked))


def without_control(text):
    """A reply with any control lines removed, for display and speech."""
    text = re.sub(r"(?im)^\s*action\s*:.*$", "", text or "")
    text = "\n".join(line[: m.start()] if (m := INLINE.search(line)) else line for line in text.splitlines())
    return text.strip()


@dataclass
class Job:
    """One request in a lane. The id is stable and is what "task 3" refers to."""

    id: int
    mode: str
    text: str
    generation: int
    lane: str
    op: dict | None = None
    origin: str = "user"
    status: str = "queued"  # queued, running, done, cancelled
    created: float = field(default_factory=lambda: monotonic())
    browser: str | None = None  # a correction: "use Edge instead"
    turn: dict | None = None

    @property
    def title(self):
        text = " ".join(self.text.split())
        return text if len(text) <= 44 else text[:41].rsplit(" ", 1)[0] + "..."


@dataclass(frozen=True)
class Front:
    """An open window brought forward instead of a new launch, and what to say about it."""

    window: object
    reply: str


class Context:
    """What the conversation currently refers to. Cleared on sleep and when follow-up listening ends.
    Approval data is kept apart, in Jobs."""

    def __init__(self):
        self.clear()

    def clear(self):
        self.app = self.exe = self.window = self.search = None

    def opened(self, label):
        self.app, self.window = label, None
        self.exe = ALIASES.get(label.lower(), (None,))[0]

    def browser(self):
        if self.window is not None and self.window.exe in BROWSERS:
            return BROWSERS[self.window.exe]
        return self.app if self.app in {"Chrome", "Edge"} else None


PRONOUN = re.compile(
    r"(?:it|that|this|this one|that one|the window|this window|that window|the current window|the app|that app)", re.I
)
SIDE = r"(?:to (?:the )?|over to (?:the )?)?(?P<side>left|right)(?: (?:side|half))?(?: of (?:the |my )?screen)?"
MONITOR = (
    r"(?:(?P<where>left|right|other|next|main|primary|first|second|third) (?:monitor|screen|display)"
    r"|(?:monitor|screen|display) (?P<num>\d|one|two|three))"
)
WINDOW_OPS = [
    ("move", re.compile(r"(?:move|put|send|throw|drag) (?P<target>.+?) (?:to|onto|on) (?:the |my )?" + MONITOR, re.I)),
    ("snap", re.compile(r"(?:move|snap|put|drag|push) (?P<target>.+?) " + SIDE, re.I)),
    ("minimize", re.compile(r"minimi[sz]e (?P<target>.+)", re.I)),
    ("maximize", re.compile(r"maximi[sz]e (?P<target>.+)", re.I)),
    ("restore", re.compile(r"(?:restore|unminimi[sz]e|un-minimi[sz]e) (?P<target>.+)", re.I)),
    ("focus", re.compile(r"(?:focus(?: on)?|switch to|bring up|show me|go back to) (?P<target>.+)", re.I)),
    ("focus", re.compile(r"bring (?P<target>.+?) (?:to the )?(?:front|forward)", re.I)),
]
DONE = {
    "move": "Moved {} to that monitor.",
    "snap": "Moved {} to the {}.",
    "minimize": "Minimised {}.",
    "maximize": "Maximised {}.",
    "restore": "Restored {}.",
    "focus": "{} is in front.",
}
IN_IT = (
    r"(?:in|on|with|using) (?:(?P<named>google chrome|chrome|microsoft edge|edge)(?: browser)?"
    r"|it|that|there|this|the same browser|that browser|this browser)"
)
SITE_IN_IT = re.compile(r"(?:open|go to|load|show|pull up|bring up|put) (?P<site>.+?) " + IN_IT, re.I)
SEARCH_IN_IT = re.compile(r"(?:search(?: google)?(?: for)?|look up|google) (?P<q>.+?) " + IN_IT, re.I)
CANCEL_THAT = re.compile(r"cancel (?:that|this|it)(?: task| request| one)?", re.I)
THANKS_ONLY = re.compile(r"(?:thanks|thank you|cheers)(?: (?:jarvis|sir|very much|so much|a lot))*", re.I)
CORRECTION = re.compile(
    r"(?:(?:actually|no|sorry|wait|oh)[, ]+)*(?:use|try|do it in|do that in|open it in|make it|in|with|switch to)? ?"
    r"(?P<browser>google chrome|chrome|microsoft edge|edge)(?: browser)? (?:instead|rather)",
    re.I,
)
CORRECTION_LEAD = re.compile(
    r"(?:actually|no|sorry)[, ]+(?:use|in|with|make it|open it in|do it in) (?P<browser>google chrome|chrome|microsoft edge|edge)",
    re.I,
)
STATUS = re.compile(
    r"(?:what are you (?:working on|doing|busy with)|what(?:'s| is) (?:running|queued|in the queue|happening)|"
    r"(?:list|show) (?:the |my )?(?:tasks|jobs)|any tasks(?: running)?|what tasks are (?:running|queued)|task status)",
    re.I,
)
ORDINALS = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4}
NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9}
CANCEL_JOB = re.compile(
    r"(?:cancel|stop|abort|drop|kill) (?:the )?(?:(?P<which>first|second|third|fourth|1st|2nd|3rd|4th|last|latest|"
    r"current|previous|that|this|running|queued) )?(?P<noun>task|job|one|search|request)"
    r"(?: (?:number )?(?P<num>\d+|one|two|three|four|five|six|seven|eight|nine))?",
    re.I,
)
THANKS = re.compile(
    r"(?:thanks|thank you|cheers)?[, ]*(?:that'?s all|that will be all|that'?ll be all|that is all|nothing else)"
    r"(?: for now)?(?:[, ]+(?:thanks|thank you|jarvis|sir))*",
    re.I,
)
EDIT = [
    (
        "message",
        re.compile(
            r"(?:(?:actually|no|wait)[, ]+)*(?:change|edit) (?:the |my )?(?:message|text|it) to (?P<value>.+)", re.I
        ),
    ),
    ("message", re.compile(r"(?:(?:actually|no|wait)[, ]+)*(?:say|make it|write) (?P<value>.+?) instead", re.I)),
    ("message", re.compile(r"(?:actually|no|wait)[, ]+(?:say|make it|write) (?P<value>.+)", re.I)),
    (
        "name",
        re.compile(
            r"(?:(?:actually|no|wait)[, ]+)*(?:change the (?:recipient|contact|name) to|send it to|send that to) "
            r"(?P<value>[\w.' -]{1,40}?)(?: instead)?",
            re.I,
        ),
    ),
]


def ordinal(word):
    word = (word or "").lower()
    if word.isdigit():
        return int(word)
    return ORDINALS.get(word) or NUMBERS.get(word)


class Jobs:
    def __init__(self, post, screen=None, desk=None, memory=None):
        self.screen = screen
        self.post = post
        self.desk = desk if desk is not None else Desk()
        self.memory = memory
        self.history = []
        self.generation = 0
        self.stop_screen = None
        self.chat_task = None
        self.preview_task = None
        self.queues = {"chat": Queue(), "desktop": Queue()}
        self.pending = {}
        self.jobs = {}
        self.lock = threading.Lock()
        self.current = {"chat": None, "desktop": None}
        self.counter = 0
        self.context = Context()
        self.clarify = None
        # Speech for streamed chat replies, set by the widget. None speaks each reply when it is complete.
        self.speaker = None
        # Hands-free: ordinary desktop steps run without approval. Protected steps still ask.
        self.hands_free = True
        # The newest request wins: a new desktop request cancels the desktop work still waiting or
        # running, and a new chat request cancels the reply still being written. False queues them.
        self.supersede = True
        # Categories and text the user approved for the running desktop task (a WhatsApp send).
        self.approved, self.approved_text, self.approved_name = frozenset(), "", ""
        # The WhatsApp draft awaiting approval. An edit declines it and asks again.
        self.draft = None
        self.screen_generation, self.screen_text, self.screen_job = 0, "", None
        # The last live task that finished, as (text, finished at): "now click the second one" follows it.
        self.last_live = None
        # A WhatsApp message waiting for its recipient or text: [name, message, deadline].
        self.awaiting = None
        # Animated cursor effects, set by the widget: visual(kind, at=None, **coordinates). Never text.
        self.visual = None
        # Called with True before screenshots are taken and False after (pauses effects if needed).
        self.on_capture = None
        for name in self.queues:
            background(self.run, name)

    # Submission and commands

    def submit(self, text, mode=None, turn=None):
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
                return None
        if mode is None:
            if self.command(text, turn):
                return True
            mode, task = route(text)
        else:
            task = text
        if not task:
            self.post("reply", "What should I do on your screen?")
            return None
        return self.enqueue(mode, task, turn=turn)

    def enqueue(self, mode, text, *, op=None, origin="user", browser=None, turn=None):
        lane = "chat" if mode == "chat" else "desktop"
        key = (mode, " ".join(text.lower().split()), str(op and op.get("key")), browser)
        # The widget thread and the chat lane (handoffs) both add jobs.
        with self.lock:
            for job in list(self.jobs.values()):
                # An identical request while the first is still pending, or a launch repeated within two
                # seconds, is a repeated transcript or a retry. Acting twice would open things twice.
                same = (job.mode, " ".join(job.text.lower().split()), str(job.op and job.op.get("key")), job.browser)
                recent = job.status == "done" and mode in {"app", "search", "op"} and monotonic() - job.created < 2
                if (
                    lane == "desktop"
                    and same == key
                    and job.generation == self.generation
                    and (job.status in {"queued", "running"} or recent)
                ):
                    self.post("note", "Ignored a repeated request.")
                    return None
            replaced = []
            if self.supersede:
                # A running window change or page open takes well under a second: it finishes and reports.
                replaced = [
                    j
                    for j in self.jobs.values()
                    if j.lane == lane
                    and j.generation == self.generation
                    and (j.status == "queued" or (j.status == "running" and j.mode != "op"))
                ]
            self.counter += 1
            job = Job(self.counter, mode, text, self.generation, lane, op=op, origin=origin, browser=browser, turn=turn)
            self.jobs[job.id] = job
            for old in [j for j in list(self.jobs.values()) if j.status in {"done", "cancelled"}][:-20]:
                self.jobs.pop(old.id, None)
            self.pending[job.id] = mode
        for old in replaced:
            # Cancelled before the new job is queued, so the lane never starts the old one.
            if self.cancel(old) and lane == "desktop":
                self.post("note", f"Stopped task {old.id} ({old.title}) for the new request.")
        self.queues[lane].put(job)
        return job

    def reply(self, text):
        self.post("reply", text)
        return True

    def active(self):
        jobs = list(self.jobs.values())
        return [j for j in jobs if j.status in {"queued", "running"} and j.generation == self.generation]

    def command(self, text, turn=None):
        """Handle requests about the jobs, memory, context and windows. True when handled."""
        said = plain(text)
        if not said:
            return False
        if self.clarify is not None:
            if self.answer_clarification(said):
                return True
        if THANKS.fullmatch(said):
            self.post("sleep", None)
            return self.reply("Very good, sir.")
        if THANKS_ONLY.fullmatch(said):
            return self.reply("You're welcome, sir.")
        if STATUS.fullmatch(said):
            return self.reply(self.status())
        if m := CANCEL_JOB.fullmatch(said):
            return self.cancel_request(m)
        if CANCEL_THAT.fullmatch(said):
            jobs = self.active()
            if not jobs:
                return self.reply("Nothing is running.")
            self.cancel(jobs[-1])
            return self.reply(f"Cancelled task {jobs[-1].id}.")
        if m := CORRECTION.fullmatch(said) or CORRECTION_LEAD.fullmatch(said):
            return self.correct(m["browser"])
        if self.memory is not None and (reply := self.memory.handle(said)):
            self.post("memory", None)
            return self.reply(reply)
        if self.in_browser(said, turn):
            return True
        return self.window_request(said, turn)

    def status(self):
        jobs = self.active()
        if not jobs:
            return "Nothing at the moment, sir."
        return " ".join(
            f"Task {j.id}, {j.title}, is {'running' if j.status == 'running' else 'waiting'}." for j in jobs
        )

    def cancel(self, job):
        """Cancel one job. Its late result is discarded and other jobs keep running."""
        if job.status not in {"queued", "running"}:
            return False
        running = job.status == "running"
        job.status = "cancelled"
        self.pending.pop(job.id, None)
        if running and job.lane == "desktop":
            if self.stop_screen:
                self.stop_screen("Cancelled from Jarvis")
            if self.preview_task and not self.preview_task.done():
                self._cancel_task(self.preview_task)
        elif running and self.chat_task:
            self._cancel_task(self.chat_task)
        return True

    @staticmethod
    def _cancel_task(task):
        try:
            task.get_loop().call_soon_threadsafe(task.cancel)
        except RuntimeError:
            pass

    def cancel_request(self, match):
        jobs = self.active()
        if match["noun"].lower() == "search":
            jobs = [j for j in jobs if j.mode == "search" or "search" in j.text.lower()]
        number, which = ordinal(match["num"]), (match["which"] or "").lower()
        if number is not None:
            chosen = [j for j in jobs if j.id == number]
            if not chosen:
                return self.reply(f"There is no active task {number}.")
        elif which in ORDINALS:
            index = ORDINALS[which] - 1
            if index >= len(jobs):
                return self.reply(f"There are only {len(jobs)} active tasks." if jobs else "Nothing is running.")
            chosen = [jobs[index]]
        elif which in {"last", "latest", "previous"}:
            chosen = jobs[-1:]
        elif which in {"current", "running"}:
            chosen = [j for j in jobs if j.status == "running"]
        elif which == "queued":
            chosen = [j for j in jobs if j.status == "queued"]
        else:
            chosen = jobs
        if not chosen:
            return self.reply("Nothing is running.")
        if len(chosen) > 1:
            self.clarify = {"kind": "job", "options": chosen, "until": monotonic() + 30}
            listed = "; ".join(f"task {j.id}, {j.title}" for j in chosen[:4])
            return self.reply(f"Which one? {listed}.")
        self.cancel(chosen[0])
        return self.reply(f"Cancelled task {chosen[0].id}.")

    def correct(self, browser):
        browser = "Edge" if "edge" in browser.lower() else "Chrome"
        candidates = [
            j
            for j in sorted(list(self.jobs.values()), key=lambda j: j.id, reverse=True)
            if j.lane == "desktop" and j.origin == "user" and self.uses_browser(j)
        ]
        if not candidates:
            return self.reply("There's nothing to change.")
        job = candidates[0]
        if job.status == "queued":
            queued = [j for j in candidates if j.status == "queued"]
            if len(queued) > 1:
                self.clarify = {"kind": "correct", "options": queued, "browser": browser, "until": monotonic() + 30}
                return self.reply("Which one? " + "; ".join(f"task {j.id}, {j.title}" for j in queued[:4]) + ".")
            self.retarget(job, browser)
            return self.reply(f"Task {job.id} will use {browser}.")
        if job.status == "running":
            return self.reply(f"Task {job.id} is already running. Say cancel task {job.id}, then ask again.")
        if job.status == "done" and monotonic() - job.created < 120 and job.mode in {"search", "app", "op"}:
            again = self.enqueue(job.mode, job.text, op=job.op, browser=browser)
            if again is None:
                return True
            return self.reply(f"Opening it in {browser} instead.")
        return self.reply("That has finished, so there's nothing to change.")

    @staticmethod
    def uses_browser(job):
        if job.op is not None:
            return job.op.get("kind") == "web"
        if job.mode == "search":
            return True
        found = app_request(job.text) if job.mode == "app" else None
        return bool(found) and (found[0] in {"Chrome", "Edge"} or found[0].startswith("site:"))

    @staticmethod
    def retarget(job, browser):
        job.browser = browser
        if job.op is not None:
            job.op = {**job.op, "browser": browser}

    def answer_clarification(self, said):
        ask, self.clarify = self.clarify, None
        if monotonic() > ask["until"]:
            return False
        if re.fullmatch(r"(?:never ?mind|cancel|forget it|nothing|neither|no)", said, re.I):
            return self.reply(PHRASES["cancelled"])
        words = said.lower().split()
        options = ask.get("options", [])
        index = next((ordinal(w) for w in words if ordinal(w)), None)
        if ask["kind"] == "browser":
            if m := re.search(r"\b(chrome|edge)\b", said, re.I):
                return self.open_in(m[1].title(), ask["url"], ask["label"])
            return False
        if index is not None and 0 < index <= len(options):
            chosen = options[index - 1]
        elif ask["kind"] == "window":
            scored = [(score(w, said), w) for w in options]
            best = max((s for s, _ in scored), default=0)
            chosen = [w for s, w in scored if s and s == best]
            chosen = chosen[0] if len(chosen) == 1 else None
        elif ask["kind"] in {"job", "correct"} and (m := re.search(r"\d+", said)):
            chosen = next((j for j in options if j.id == int(m[0])), None)
        else:
            chosen = None
        if chosen is None:
            return False  # not an answer: treat it as a new request
        if ask["kind"] == "job":
            self.cancel(chosen)
            return self.reply(f"Cancelled task {chosen.id}.")
        if ask["kind"] == "correct":
            self.retarget(chosen, ask["browser"])
            return self.reply(f"Task {chosen.id} will use {ask['browser']}.")
        return self.window_job(ask["action"], chosen, ask.get("where"), ask["text"])

    # Context: "open YouTube in it", "move it to the left"

    def in_browser(self, said, turn=None):
        site = SITE_IN_IT.fullmatch(said)
        search = SEARCH_IN_IT.fullmatch(said)
        if not site and not search:
            return False
        match = search or site
        named = match["named"]
        if search:
            tube = re.match(r"(?:on |in )?(?:youtube|you tube)(?: for)? (?P<q>.+)", search["q"], re.I)
            label = "YouTube" if tube else "Google"
            url = browser_url(("search youtube for " + tube["q"]) if tube else ("search google for " + search["q"]))
        else:
            name = re.sub(r"^(?:the |my )", "", site["site"].lower()).strip()
            url = SITES.get(name) or (
                browser_url("search youtube for " + name[8:]) if name.startswith("youtube ") else None
            )
            label = name.title() if url else None
        if not url:
            if named:
                return False  # "open my report in Edge": not a website, so the router decides
            return self.reply("I can open websites such as YouTube or Gmail there.")
        if named:
            return self.open_in("Edge" if "edge" in named.lower() else "Chrome", url, label)
        browser = self.context.browser()
        if browser is None:
            self.clarify = {"kind": "browser", "url": url, "label": label, "until": monotonic() + 30}
            return self.reply("Which browser, Chrome or Edge?")
        return self.open_in(browser, url, label)

    def open_in(self, browser, url, label):
        self.enqueue("op", f"open {label} in {browser}", op={"kind": "web", "browser": browser, "url": url, "key": url})
        return True

    def window_request(self, said, turn=None):
        for action, pattern in WINDOW_OPS:
            m = pattern.fullmatch(said)
            if not m:
                continue
            target = re.sub(r"^(?:the|my) ", "", m["target"].strip(), flags=re.I)
            target = re.sub(r" (?:window|app|application)$", "", target, flags=re.I).strip()
            where = m.groupdict().get("side") or m.groupdict().get("where") or m.groupdict().get("num")
            return self.window_target(action, target, where and where.lower(), said)
        return False

    def window_target(self, action, target, where, said):
        try:
            if PRONOUN.fullmatch(target):
                known = self.desk.refresh(self.context.window) if self.context.window else None
                if known is not None:
                    return self.window_job(action, known, where, said)
                options = self.desk.of_exe(self.context.exe) if self.context.exe else []
                if not options:
                    # Only an app named or opened in this conversation counts as "it". Never guess.
                    others = self.desk.windows()[:3]
                    if len(others) == 1 and target.lower().startswith("this"):
                        return self.window_job(action, others[0], where, said)
                    if not others:
                        return self.reply("I can't see any windows to move.")
                    return self.ask_window(action, others, where, said)
            else:
                options = self.desk.find(target)
                if options and all(score(w, target) < 40 for w in options):
                    return False  # only a page title matched: "show me images" acts on the page
                if not options:
                    known = target.lower() in ALIASES or target.lower() in (jarvis_desktop._start_apps or {})
                    if not known:
                        return False  # "focus on the second paragraph", "move the mouse": not a window
                    if action == "focus":
                        # Not open yet: start it locally rather than looking for it on screen.
                        launch_text = "open " + target
                        if not app_request(launch_text):
                            return False
                        self.enqueue("app", launch_text)
                        return True
                    return self.reply(f"I can't see a {target} window.")
        except OSError:
            return False
        if len(options) == 1:
            return self.window_job(action, options[0], where, said)
        if self.context.window is not None and any(w.hwnd == self.context.window.hwnd for w in options):
            return self.window_job(action, next(w for w in options if w.hwnd == self.context.window.hwnd), where, said)
        return self.ask_window(action, options, where, said)

    def ask_window(self, action, options, where, said):
        options = options[:4]
        self.clarify = {
            "kind": "window",
            "action": action,
            "options": options,
            "where": where,
            "text": said,
            "until": monotonic() + 30,
        }
        listed = "; ".join(f"{n}, {w.label}" for n, w in enumerate(options, 1))
        return self.reply(f"Which window? {listed}.")

    def window_job(self, action, window, where, said):
        op = {"kind": "window", "action": action, "window": window, "where": where, "key": (action, window.hwnd, where)}
        self.enqueue("op", said, op=op)
        return True

    def sleep(self):
        """Forget temporary references when the conversation ends. Jobs keep running."""
        self.context.clear()
        self.last_live = None
        self.clarify = None
        self.awaiting = None

    def screen_off(self):
        """Screen access was turned off: cancel every queued or running job that would use the screen."""
        cancelled = 0
        for job in self.active():
            rest = app_request(job.text)[1] if job.mode == "app" and app_request(job.text) else ""
            uses = job.mode in SCREEN_MODES or bool(rest)
            if job.status == "running" and job.lane == "desktop" and (self.stop_screen or self.preview_task):
                uses = True
            if uses and self.cancel(job):
                cancelled += 1
        return cancelled

    # Approvals

    def confirm(self, title, prompt, spoken=None):
        """Wait up to 60 s for Yes, spoken or clicked. No answer means no."""
        done = threading.Event()
        result = []
        generation = self.generation
        job = self.current["desktop"]
        meta = {"job": job.id if job else None, "action": hash((title, prompt)), "asked": monotonic()}
        self.post("ask", (generation, title, prompt, spoken or "Shall I go ahead?", meta, result, done))
        until = monotonic() + 60
        while not done.wait(0.1):
            if self.generation != generation or monotonic() > until or (job is not None and job.status == "cancelled"):
                done.set()
                return False
        return self.generation == generation and result == [True] and (job is None or job.status != "cancelled")

    def edit_draft(self, text, apply=True):
        """Change the WhatsApp draft awaiting approval. The pending approval is then declined,
        and the changed draft needs a new one."""
        draft = self.draft
        if draft is None:
            return False
        said = plain(text)
        for part, pattern in EDIT:
            if m := pattern.fullmatch(said):
                value = m["value"].strip().strip("\"'")
                if value:
                    if apply:
                        draft["edit"] = (value, draft["message"]) if part == "name" else (draft["name"], value)
                    return True
        return False

    def _screen_stale(self):
        job = self.screen_job
        return self.generation != self.screen_generation or (job is not None and job.status == "cancelled")

    def ask_live(self, prompt):
        if self._screen_stale():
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

        if self._screen_stale():
            return False
        step = describe_command(cmd)
        # The approved message text cannot make a step ask or skip asking by its words.
        scope, plain_step = self.screen_text or "", step
        if self.approved_text:
            scope = scope.replace(self.approved_text, " ")
            plain_step = plain_step.replace(self.approved_text, " ")
        if self.hands_free and not protected(plain_step, verdict, scope, self.approved):
            if self.approved and protected(plain_step, verdict, scope):
                # This step relies on the user's approval: it may type only the reviewed recipient or
                # message, and one committing step (Return or Send) uses the approval up.
                typed = re.fullmatch(r'\s*type\s+"(.*)"\s*(?:\(.*\))?\s*', step, re.S)
                if typed and typed[1].replace("\\n", "").strip() not in {self.approved_text, self.approved_name}:
                    return await self._ask_step(step, verdict)
                if SEND_COMMIT.search(plain_step):
                    self.approved = frozenset()
            self.post("note", "Auto-approved: " + step)
            return True
        return await self._ask_step(step, verdict)

    async def _ask_step(self, step, verdict):
        return await asyncio.to_thread(
            self.confirm, "Allow this action?", step + "\n\n" + verdict.reason, spoken_question(step, verdict.reason)
        )

    def on_posted(self, ev):
        """Freefall posted one live input event. Mirror it as a visual effect: kinds and coordinates only."""
        if self.visual is None:
            return
        for kind, data in visual_events(ev):
            self.visual(kind, **data)

    def verified(self):
        """Freefall verified the task's result."""
        if self.visual is not None:
            self.visual("verified")

    def _visual(self, kind, **data):
        if self.visual is not None:
            try:
                self.visual(kind, **data)
            except Exception:
                pass

    def on_stop_ready(self, stop):
        self.stop_screen = stop
        if self._screen_stale():
            stop("Cancelled")

    # Work

    async def answer(self, generation, text, job=None):
        self.chat_task = asyncio.current_task()
        if self.generation != generation:
            return "", False
        if self.speaker is None:
            return await jarvis.chat(text, self.history), False
        turn = job.turn if job else None
        sink = self.speaker.stream(turn)
        cut = Speakable()

        def delta(piece):
            if turn is not None:
                turn.setdefault("first_token", monotonic())
            if generation == self.generation and not (job and job.status == "cancelled"):
                for sentence in cut.feed(piece):
                    sink.add(sentence)

        try:
            reply = await jarvis.chat(text, self.history, on_delta=delta)
            if generation == self.generation:
                for sentence in cut.finish():
                    sink.add(sentence)
        finally:
            sink.close()
        return reply, sink.spoken

    @property
    def screen_authorized(self):
        return self.screen is not None and self.screen.enabled and not self._screen_stale()

    async def preview(self, generation, text):
        self.preview_task = asyncio.current_task()
        try:
            if generation != self.generation or not self.screen_authorized:
                return "Screen access is off."
            self.post("note", "Sending one screenshot and your question to DeepSeek.")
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
            job = self.current["desktop"]
            for _ in range(4):
                # One approval covers this recipient and this exact text. An edit asks again.
                self.draft = {"job": job.id if job else None, "name": name, "message": message, "edit": None}
                try:
                    ok = self.confirm(
                        "Send this WhatsApp message?",
                        f"To: {name}\n\n{message}",
                        f"Send {message} to {name} on WhatsApp?",
                    )
                    edit = self.draft["edit"]
                finally:
                    self.draft = None
                if ok and edit is None:
                    break
                if edit is None or generation != self.generation:
                    return PHRASES["cancelled"]
                name, message = edit
            else:
                return PHRASES["cancelled"]
            self.approved, self.approved_text, self.approved_name = frozenset({"send"}), message, name
        # Give the app a moment to come to the front before the first screenshot.
        for _ in range(25):
            if generation != self.generation or self._screen_stale():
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

    def bring_forward(self, name):
        """A browser window that is already open, brought to the front, or None when none is open.
        Starting the browser again would open a second window. Window lookup errors mean None."""
        if name not in {"Chrome", "Edge"}:
            return None
        exes = ALIASES[name.lower()]
        try:
            windows = [w for w in self.desk.windows() if w.exe in exes]
            if not windows:
                return None
            shown = self.desk.focus(windows[0])
        except OSError:
            return None
        if shown is None:
            return Front(windows[0], f"{name} is already open, but Windows kept it behind other windows.")
        self._visual("verified")  # read back from Windows
        return Front(shown, f"{name} is in front.")

    def search_browser(self, job=None):
        if job is not None and job.browser:
            return job.browser
        return (self.memory.preference("search_browser") if self.memory is not None else None) or "Chrome"

    def operation(self, op, job=None):
        """Typed operations: a web page in a named browser, or a window change. Results are read back."""
        if op["kind"] == "web":
            browser = (job.browser if job and job.browser else None) or op["browser"]
            try:
                launch(browser, url=op["url"])
            except OSError:
                return f"I couldn't start {browser}. Check its Windows installation."
            self.context.opened(browser)
            return f"Opening it in {browser}."
        window = self.desk.refresh(op["window"])
        if window is None:
            return "That window has closed."
        action, where = op["action"], op["where"]
        # Store apps share one host process, so their title names them.
        hosted = window.exe == "applicationframehost.exe"
        app = window.label if hosted else BROWSERS.get(window.exe) or window.exe.removesuffix(".exe").title()
        if action == "move":
            index = self.desk.monitor_index(where or "other", window)
            if index is None:
                count = len(self.desk.api.monitors())
                return "I can only see one monitor." if count < 2 else "Which monitor: left or right?"
            done = self.desk.move_to(window, index)
        elif action == "snap":
            done = self.desk.snap(window, where)
        else:
            done = getattr(self.desk, action)(window)
        if done is None:
            return f"I couldn't confirm that {app} changed. Windows may have blocked it."
        self._visual("verified")  # the change was read back from Windows
        self.context.window, self.context.app, self.context.exe = done, app, None if hosted else done.exe
        return DONE[action].format(app, where) if action == "snap" else DONE[action].format(app)

    def desktop_request(self, mode, text, generation, job=None):
        self.screen_generation, self.screen_text, self.screen_job = generation, text, job
        self.approved, self.approved_text, self.approved_name = frozenset(), "", ""
        if mode == "op":
            return self.operation(job.op, job)
        if mode == "draw":
            return self.draw(text, generation, job)
        if mode == "whatsapp":
            result = self.whatsapp(text, generation)
            if isinstance(result, str):
                return result
            mode, text = result
            self.screen_text = text
        if mode == "search" and not app_request(text):
            url = browser_url(text)
            site = "YouTube" if "youtube.com" in url else "Google"
            browser = self.search_browser(job)
            try:
                launch(browser, url=url)
            except OSError:
                return f"I couldn't start {browser}. Check its Windows installation."
            self.context.opened(browser)
            self.context.search = url
            self._visual("submit", at="orb")  # a direct URL search has no visible field
            return f"Searching {site} in {browser}." if site == "Google" else "Here it is on YouTube."
        if mode in {"app", "search"}:
            name, rest = app_request(text) if mode == "app" else ("Chrome", text)
            if job is not None and job.browser and name in {"Chrome", "Edge"}:
                name = job.browser
            query = url = None
            if name.startswith("site:"):
                url, name = SITES[name[5:]], (job.browser if job and job.browser else "Chrome")
                if rest and (found := browser_url(rest)):
                    url, rest = found, ""
            if name in {"Chrome", "Edge"} and not url:
                query = google_search(rest)
                if query and re.search(r"\b(?:and then|then|and (?:click|select|open|scroll|read))\b", query, re.I):
                    query = None
                elif rest and (found := browser_url(rest)) and "youtube.com" in found:
                    url, rest = found, ""
            label = name[4:].title() if name.startswith("app:") else name
            front = None
            try:
                if name.startswith("app:"):
                    jarvis_desktop.launch_app(jarvis_desktop.start_apps()[name[4:]])
                elif query:
                    launch(name, query=query)
                    self.context.opened(name)
                    self._visual("submit", at="orb")
                    return f"Searching Google in {name}."
                elif url:
                    launch(name, url=url)
                elif (front := self.bring_forward(name)) is None:
                    launch(name)
            except (OSError, KeyError):
                return f"I couldn't start {label}. Check its Windows installation."
            self.context.opened(label)
            if front:
                self.context.window = front.window
            if not rest:
                if front:
                    return front.reply
                return f"Opening {label}."
            sleep(0.4 if front else 1.5)
            text = f"In {label}, {rest}"
            mode = "live"
            self.screen_text = text
        if self.screen is not None:
            if not self.screen_authorized:
                return "Screen access is off. Enable it in the tray menu."
            if mode == "preview":
                return self._capturing(lambda: asyncio.run(self.preview(generation, text)))
        elif mode == "preview" and not self.confirm("Share your screen?", "Send a preview to DeepSeek?\n\n" + text):
            return PHRASES["cancelled"]
        if generation != self.generation or self._screen_stale():
            return PHRASES["cancelled"]
        if mode == "live":
            self.post("note", "Live task: screenshots go to DeepSeek while it runs. Press Esc twice to stop.")
            # An approved WhatsApp send keeps its reviewed wording only.
            asked, text = text, (text if self.approved else self.follow_on(text))
            self.screen_text = text
            result = self._capturing(lambda: jarvis.desktop(text, True, controls=self))
            if generation == self.generation and not (job is not None and job.status == "cancelled"):
                self.last_live = (asked, monotonic())  # a stopped task was not done, so nothing follows it
            return result
        return self._capturing(lambda: jarvis.desktop(text, False, controls=self))

    def _gone(self, generation, job):
        return generation != self.generation or self._screen_stale() or (job is not None and job.status == "cancelled")

    def paint_window(self, generation, job):
        """Paint in front and maximised, started if needed. None when it never appeared."""

        def find():
            return next((w for w in self.desk.windows() if w.exe in ALIASES["paint"]), None)

        window = find()
        if window is None:
            app = jarvis_desktop.find_app("paint")
            if app is None:
                raise OSError("Paint is not installed")
            jarvis_desktop.launch_app(jarvis_desktop.start_apps()[app])
            for _ in range(40):
                if self._gone(generation, job):
                    return None
                sleep(0.25)
                if (window := find()) is not None:
                    break
            else:
                return None
            sleep(1.0)  # the canvas is drawn a moment after the window appears
        shown = self.desk.focus(window) or window
        self.desk.maximize(shown)
        sleep(0.8)
        return shown

    def draw(self, text, generation, job=None):
        """Draw a picture in Paint: DeepSeek designs strokes from the subject alone, one local
        screenshot finds the canvas, and Freefall draws a few strokes per live task."""
        subject = jarvis_draw.draw_request(plain(text)) or plain(text)
        if self.screen is not None and not self.screen_authorized:
            return "Screen access is off. Enable it in the tray menu."
        self.post("note", f"Designing a drawing of {subject}. Only these words go to DeepSeek.")
        try:
            strokes = asyncio.run(jarvis_draw.design(subject))
        except (ValueError, KeyError, TypeError):
            return self._draw_freely(subject, generation, job)
        if self._gone(generation, job):
            return PHRASES["cancelled"]
        try:
            window = self.paint_window(generation, job)
        except (OSError, KeyError):
            return "I couldn't open Paint. Check that it is installed."
        if window is None:
            return PHRASES["cancelled"] if self._gone(generation, job) else "Paint didn't open in time."
        self.context.window, self.context.app, self.context.exe = window, "Paint", window.exe
        # The live agent picks the Pencil by looking at the toolbar. Drawn with the selection or a
        # shape tool, every stroke became a box.
        self.screen_text = jarvis_draw.PICK_PENCIL
        ready = self._capturing(lambda: jarvis.desktop(jarvis_draw.PICK_PENCIL, True, controls=self))
        if self._gone(generation, job):
            return PHRASES["cancelled"]
        if ready.startswith(("Freefall stopped", "The screen task was cancelled", "Screen access is off")):
            return "I couldn't pick the pencil in Paint. " + ready
        try:
            image = self._capturing(self.screen.image)  # local only: never sent anywhere
        except (PermissionError, OSError, AttributeError):
            image = None
        canvas = jarvis_draw.find_canvas(image) if image is not None else None
        if canvas is None:
            self.post("note", "Couldn't find Paint's canvas, so the desktop agent draws it freehand.")
            return self._draw_freely(subject, generation, job)
        placed = jarvis_draw.place(strokes, canvas, image.width / image.height)
        parts = jarvis_draw.tasks(subject, placed)
        self.post("note", f"Drawing {subject}: {len(strokes)} strokes in {len(parts)} parts. Press Esc twice to stop.")
        for n, part in enumerate(parts, 1):
            if self._gone(generation, job):
                return PHRASES["cancelled"]
            self.screen_text = part
            result = self._capturing(lambda part=part: jarvis.desktop(part, True, controls=self))
            if result.startswith(("Freefall stopped", "The screen task was cancelled", "Screen access is off")):
                return f"I stopped after part {n - 1} of {len(parts)}. {result}"
        self.last_live = (text, monotonic())
        self._visual("verified")
        return f"I've drawn {subject} in Paint."

    def _draw_freely(self, subject, generation, job):
        """No design or no canvas: the live agent draws, with the way to draw curves spelled out."""
        if self._gone(generation, job):
            return PHRASES["cancelled"]
        task = (
            f"Open Paint and draw {subject} with the Pencil tool. Draw each curve as one stroke: move to its "
            "start, hold mouse, then about 10 to 20 move lines along the curve, then release mouse. Draw at most "
            "5 strokes per turn and keep what is already drawn: never undo or clear it. Outline first, then features."
        )
        self.screen_text = task
        return self._capturing(lambda: jarvis.desktop(task, True, controls=self))

    def follow_on(self, text):
        """The task with the last live request for context, when it finished in the last two minutes,
        so "now click the one in yellow" knows which page it means."""
        last = self.last_live
        if last is None or monotonic() - last[1] > 120 or last[0] == text:
            return text
        earlier = " ".join(last[0].split())[:160]
        return f"{text} (My previous request, already done: {earlier}.)"

    def _capturing(self, work):
        hook = self.on_capture
        if hook is not None:
            hook(True)
        try:
            return work()
        finally:
            if hook is not None:
                hook(False)

    def chat_job(self, job):
        result, spoken = asyncio.run(self.answer(job.generation, job.text, job))
        instruction, why = handoff(job.text, result)  # why is the lane when instruction is set
        if instruction and job.generation == self.generation and job.origin == "user":
            # The model hands computer tasks back. Only a validated, matching request becomes a desktop job.
            self.post("note", "Doing: " + instruction)
            self.enqueue(why, instruction, origin="handoff")
            return "Right away, sir.", False
        refused = why is None and REFUSAL.search(result or "")
        if (why in {"malformed"} or refused) and job.origin == "user" and job.generation == self.generation:
            if wants_desktop(job.text):
                # The model fumbled the hand-back or claimed it has no control. The user's own words go
                # to the live agent, which looks at the screen. Nothing the model wrote becomes the task.
                self.post("note", "Doing it on screen: " + plain(job.text))
                self.enqueue("live", plain(job.text), origin="handoff")
                return "On it, boss.", spoken
        if why:
            self.post("note", f"Ignored a control line from the chat model ({why}).")
            text = without_control(result)
            return text or "I couldn't work out that task. Say it as a command, like click the first photo.", spoken
        return result, spoken

    def run(self, lane):
        while True:
            job = self.queues[lane].get()
            if job.generation != self.generation or job.status == "cancelled":
                self.pending.pop(job.id, None)
                continue
            job.status = "running"
            self.current[lane] = job
            self.post("working", (job.generation, job.id, job.mode))
            spoken = False
            try:
                if job.mode == "chat":
                    result, spoken = self.chat_job(job)
                else:
                    result = self.desktop_request(job.mode, job.text, job.generation, job)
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
                if lane == "chat":
                    self.chat_task = None
                else:
                    self.stop_screen = None
                self.current[lane] = None
            late = job.status == "cancelled" or job.generation != self.generation
            self.pending.pop(job.id, None)
            if late:
                # A cancelled job's late result is never spoken or acted on.
                job.status = "cancelled"
                continue
            job.status = "done"
            self.post("finished", (job.generation, job.id, result, spoken))

    def stop(self):
        self.generation += 1
        self.awaiting = None
        self.clarify = None
        for job in list(self.jobs.values()):
            if job.status in {"queued", "running"}:
                job.status = "cancelled"
        self.pending.clear()
        if self.stop_screen:
            self.stop_screen("Cancelled from the widget")
        for task in (self.chat_task, self.preview_task):
            if task and not task.done():
                self._cancel_task(task)


def visual_events(ev):
    """Visual events for one posted OSEvent: clicks, wheel steps and typing, as (kind, data) pairs.
    Typed text is reduced here to "a word boundary happened" and dropped; it never leaves this function."""
    kind = getattr(ev, "kind", None)
    x, y = getattr(ev, "x", None), getattr(ev, "y", None)
    at = {"x": x, "y": y} if x is not None and y is not None else {}
    if kind == "mouse_down":
        return [("down", dict(at, button=ev.button or "left"))]
    if kind == "mouse_up":
        return [("up", dict(at, button=ev.button or "left"))]
    if kind == "scroll":
        out = []
        if getattr(ev, "dy", 0):
            out.append(("wheel", dict(at, delta=int(ev.dy) * 120)))
        if getattr(ev, "dx", 0):
            out.append(("wheel", dict(at, delta=-int(ev.dx) * 120, horizontal=True)))
        return out
    if kind == "unicode":
        boundary = any(c.isspace() for c in (getattr(ev, "text", "") or ""))
        return [("type", {})] + ([("word", {})] if boundary else [])
    return []


INTERRUPT = re.compile(r"\b" + NAME + r"\b", re.I)
# The name used to address Jarvis mid-utterance: "so, Jarvis, open Chrome". "Jarvis movies" is not.
ADDRESSED = re.compile(r"\b" + NAME + r"\b\s*[,.!?:\u2013\u2014-]", re.I)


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


# With no wake name, these on their own are filler, background talk or Whisper's usual guesses on noise.
STRAY = re.compile(
    r"(?:(?:um+|uh+|hm+|mm+|ah+|oh+|okay|ok|yeah|yep|yes|no|nope|right|so|well|bye|you|huh|what|wow|cool|nice|"
    r"hello|hi|hey|i see|thank you|thanks|thanks for watching|thank you for watching|please subscribe|"
    r"see you|see you next time|thank you so much)[\s,.!?]*)+",
    re.I,
)


def stray(text):
    return not words(text) or bool(STRAY.fullmatch(text.strip()))


class Wake:
    TIMEOUT = 120.0

    def __init__(self, clock=None, always=False):
        self.until = self.since = 0
        self.clock = clock or (lambda: monotonic())
        # Always listening: speech without the wake name is a request too. "Go to sleep" dozes
        # until the next "Jarvis".
        self.always = always
        self.dozing = False

    def arm(self, start):
        self.since = start
        self.until = max(start, self.clock()) + self.TIMEOUT

    def clear(self):
        self.until = self.since = 0

    def doze(self):
        """Wake-word only until the next "Jarvis", in either mode."""
        self.clear()
        self.dozing = True

    def following(self):
        """Inside the two minutes after an accepted request."""
        return self.clock() < self.until

    def listening(self):
        return (self.always and not self.dozing) or self.following()

    def heard(self, text, started, echo=False):
        """An explicit wake or an accepted follow-up restarts the inactivity timer. Nothing else does.
        Always listening also accepts untagged speech, except filler and noise."""
        if not text or not words(text):
            return None
        match = WAKE.match(text)
        if match:
            text = text[match.end() :].strip()
            self.dozing = False
        elif echo:
            return None
        elif not (self.since < started <= self.until or (self.always and not self.dozing)):
            return None
        elif self.always and stray(text):
            return None
        else:
            # Speech before a wake name inside a follow-up never reaches the chat model.
            tagged = list(ADDRESSED.finditer(text))
            if tagged and (rest := text[tagged[-1].end() :].strip(" ,.!?:")):
                text = rest
        self.arm(started)
        return text
