"""Table-driven offline evaluation of Jarvis requests, end to end through the widget.

Each case drives the real Companion, wake handling, router and job queues. Speech arrives as
synthetic transcripts on a virtual clock. The model, screen capture, app launches, live desktop
tasks and window changes are fakes that record what would have happened, so nothing is sent,
launched, captured or moved. Run with -s to print the summary table.
"""

import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows local voice widget")

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_jarvis_parts import CALC, CHROME, NOTEPAD, ORB, FakeWin  # noqa: E402

FOCUS = dict(kinds=["window"], launch=[], say="Chrome is in front")
CHROME2 = CHROME.__class__(5, 11, "chrome.exe", "Mail - Google Chrome", (150, 120, 950, 720))


class Clock:
    def __init__(self):
        self.t = 5000.0

    def __call__(self):
        return self.t


@dataclass
class Record:
    effects: list = field(default_factory=list)  # (kind, detail) in order
    replies: list = field(default_factory=list)
    asks: list = field(default_factory=list)
    chats: list = field(default_factory=list)
    captures: int = 0
    images: int = 0
    gate: threading.Event | None = None

    def kinds(self):
        return [k for k, _ in self.effects]


@pytest.fixture(scope="module")
def interpreter():
    import tkinter as tk

    root = tk.Tk()
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def harness(monkeypatch, tmp_path, interpreter):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "scripts"))
    import jarvis
    import jarvis_desktop as d
    import jarvis_tasks as tasks
    import jarvis_widget as w
    from freefall.providers.fake import FakeProvider
    from jarvis_windows import Desk

    clock = Clock()
    rec = Record()
    replies = {}
    monkeypatch.setattr(w, "PREFS", tmp_path / "widget.json")
    monkeypatch.setattr(w, "MEMORY", tmp_path / "memory.json")
    monkeypatch.setattr(w, "monotonic", clock)
    monkeypatch.setattr(tasks, "monotonic", clock)
    monkeypatch.setattr(tasks, "sleep", lambda s: None)
    monkeypatch.setattr(d, "_start_apps", {"spotify": "Spotify!App", "whatsapp": "WhatsApp!App"})

    def launch(name, **kw):
        rec.effects.append(("launch", (name, kw.get("url") or kw.get("query"))))

    monkeypatch.setattr(tasks, "launch", launch)
    monkeypatch.setattr(d, "launch_app", lambda app_id: rec.effects.append(("launch", ("app", app_id))))
    monkeypatch.setattr(d, "open_whatsapp", lambda: rec.effects.append(("launch", ("WhatsApp", None))))

    def desktop(task, live, *, controls):
        rec.effects.append(("live" if live else "preview", (task, set(controls.approved))))
        if rec.gate is not None:
            controls.on_stop_ready(lambda _: rec.gate.set())
            rec.gate.wait(5)
        return "Done on screen."

    monkeypatch.setattr(jarvis, "desktop", desktop)

    async def chat(text, history, on_delta=None):
        rec.chats.append(text)
        reply = replies.get(text, "Certainly, sir. Here is a short answer.")
        if on_delta:
            for i in range(0, len(reply), 5):
                on_delta(reply[i : i + 5])
        rec.effects.append(("chat", text))
        return reply

    monkeypatch.setattr(jarvis, "chat", chat)
    provider = FakeProvider(script="A code editor with a test file open.")

    def get_provider(model, config):
        return provider

    monkeypatch.setattr(jarvis, "get_provider", get_provider)
    monkeypatch.setattr(d, "pick_display", lambda n: 1)

    def grab(display):
        rec.captures += 1
        rec.effects.append(("capture", display))
        return SimpleNamespace(jpeg=b"", width=8, height=8)

    root = w.tk.Toplevel(interpreter)
    root.withdraw()
    app = w.Companion(root, start=False)
    monkeypatch.setattr(app.screen, "grab", grab)
    app.screen.enable(True)
    app.mic = "ready"
    app.wake = tasks.Wake(clock=clock)
    fake = FakeWin([CHROME, NOTEPAD, ORB, CALC])
    app.jobs.desk = Desk(fake, own_pid=999, wait=lambda s: None)
    for name in ("focus", "minimize", "maximize", "restore", "snap", "move_to"):
        original = getattr(app.jobs.desk, name)

        def wrapped(*a, _n=name, _o=original):
            rec.effects.append(("window", _n))
            return _o(*a)

        setattr(app.jobs.desk, name, wrapped)
    line = app.line

    def record_line(author, text):
        if author == "Jarvis":
            rec.replies.append(text)
        line(author, text)

    app.line = record_line
    original_ask = app.ask

    def ask():
        rec.asks.append(app.dialogs[0][3])
        original_ask()

    app.ask = ask
    h = SimpleNamespace(app=app, rec=rec, clock=clock, replies=replies, fake=fake, provider=provider, w=w)
    yield h
    if rec.gate is not None:
        rec.gate.set()
    app.close()


def settle(h, timeout=4.0):
    """Process widget events until the queues are idle or a question waits for an answer."""
    app = h.app
    end = time.time() + timeout
    quiet = 0
    while time.time() < end:
        app.update()
        waiting = app.confirming is not None
        busy = bool(app.jobs.active()) and not waiting and h.rec.gate is None
        if not busy and app.events.empty() and not app.dialogs:
            quiet += 1
            if quiet >= 3:
                return
        else:
            quiet = 0
        time.sleep(0.02)


def step(h, kind, value=None, dt=1.0):
    app, clock = h.app, h.clock
    clock.t += dt
    if kind == "say":  # a final transcript of the user's own speech
        app.sound(dict(start=clock.t, text=value, end=clock.t + 0.5, received=clock.t + 0.7))
    elif kind == "echo":  # Jarvis's own speech picked up by the microphone during playback
        app.sound(dict(start=clock.t, text=value, overlap=1))
    elif kind == "barge":  # the user speaks over a long reply: a probe, then the final transcript
        app.audio.unfinished[90] = "text"
        app.audio.started.add(90)
        app.audio.last_phrase = "Here is a very long reply about the history of the Roman Empire and its roads."
        app.sound(dict(start=clock.t, text="Roman Empire Jarvis", partial=True, overlap=1))
        app.sound(dict(start=clock.t, text=value, overlap=1))
    elif kind == "type":
        app.submit(value)
    elif kind == "playing":
        app.audio.last_phrase = value
    elif kind == "idle":
        pass
    elif kind == "spoke":  # a reply finished playing
        app.post("spoke", app.audio.epoch)
    elif kind == "screen_off":
        app.toggle_screen()
    elif kind == "block":
        h.rec.gate = threading.Event()
    elif kind == "release":
        h.rec.gate.set()
        h.rec.gate = None
    elif kind == "always":  # listen without the wake word (the widget's default)
        app.wake.always = True
    elif kind == "queue":  # each desktop request waits for the one before it
        app.jobs.supersede = False
    elif kind == "monitors":
        h.fake.mon = list(value)
    elif kind == "add_window":
        h.fake.state[value.hwnd] = value
    elif kind == "reply":
        h.replies.update(value)
    elif kind == "late_ask":  # a yes that began before the question appeared
        app.sound(dict(start=app.confirming[3]["shown"] - 0.5, text=value))
    settle(h)


GOOGLE = "https://www.google.com/search?q="
YOUTUBE = "https://www.youtube.com"

# Each case: name, steps, expected. Expected keys:
#   kinds: exact ordered effect kinds (launch, chat, capture, preview, live, window).
#   launch: exact launches. say: a substring of the last reply. asks: approval questions.
#   check: a callable on the harness for resulting state.
CASES = [
    # Chrome is open on the fake desktop: "open Chrome" brings that window forward, never a second one.
    ("wake open chrome", [("say", "Hey Jarvis, open Chrome")], FOCUS),
    ("open crow follow-up", [("say", "Jarvis"), ("say", "Open Crow")], FOCUS),
    ("open crome", [("say", "Jarvis, open Crome!")], FOCUS),
    ("open edge launches", [("say", "Jarvis, open Edge")], dict(kinds=["launch"], launch=[("Edge", None)])),
    ("misheard wake jervis", [("say", "Hey Jervis, open Notepad")], dict(launch=[("Notepad", None)])),
    ("misheard wake jar vis", [("say", "Jar vis, open calculator")], dict(launch=[("Calculator", None)])),
    ("polite launch", [("say", "Jarvis, could you launch Google Chrome please?")], FOCUS),
    ("bring up calculator", [("say", "Jarvis, bring up the calculator")], dict(kinds=["window"], say="in front")),
    ("start menu app", [("say", "Jarvis, open Spotify")], dict(launch=[("app", "Spotify!App")])),
    ("no wake no action", [("say", "Open Chrome")], dict(kinds=[])),
    ("name mid sentence", [("say", "I was telling him about Jarvis")], dict(kinds=[])),
    ("how to open chrome", [("say", "Jarvis, how do I open Chrome?")], dict(kinds=["chat"])),
    ("what is a calculator", [("say", "Jarvis, what's a calculator?")], dict(kinds=["chat"])),
    ("open source voices", [("say", "Jarvis, open source voice generators")], dict(kinds=["chat"])),
    ("press release", [("say", "Jarvis, press release about AI")], dict(kinds=["chat"])),
    ("focus paragraph", [("say", "Jarvis, focus on the second paragraph")], dict(kinds=["chat"])),
    ("tell me how to click", [("say", "Jarvis, tell me how to click a link")], dict(kinds=["chat"])),
    ("explain window function", [("say", "Jarvis, explain this window function")], dict(kinds=["chat"])),
    ("local time", [("say", "Jarvis, what time is it?")], dict(kinds=[], say="It's ")),
    ("local hello", [("say", "Jarvis, are you there?")], dict(kinds=[], say="At your service")),
    (
        "search c++ and java",
        [("say", "Jarvis, search Google for C++ and Java")],
        dict(kinds=["launch"], launch=[("Chrome", GOOGLE + "C%2B%2B+and+Java")]),
    ),
    (
        "google messi",
        [("say", "Jarvis, Google messi goals.")],
        dict(launch=[("Chrome", GOOGLE + "messi+goals")]),
    ),
    (
        "youtube play",
        [("say", "Jarvis, play believer on YouTube")],
        dict(launch=[("Chrome", "https://www.youtube.com/results?search_query=believer")]),
    ),
    (
        "chrome and search",
        [("say", "Jarvis, open Chrome and search for C++ & Java")],
        dict(launch=[("Chrome", "C++ & Java")]),
    ),
    ("search my files", [("say", "Jarvis, search my files for invoice")], dict(kinds=["chat"])),
    ("youtube in edge", [("say", "Jarvis, open YouTube in Edge")], dict(launch=[("Edge", YOUTUBE)])),
    (
        "search in edge",
        [("say", "Jarvis, search for cats in Microsoft Edge")],
        dict(launch=[("Edge", GOOGLE + "cats")]),
    ),
    (
        "youtube search in edge",
        [("say", "Jarvis, search YouTube for lofi music in Edge")],
        dict(launch=[("Edge", "https://www.youtube.com/results?search_query=lofi+music")]),
    ),
    ("plain thanks", [("say", "Jarvis, thank you very much")], dict(kinds=[], say="You're welcome")),
    ("yes with nothing pending", [("say", "Jarvis, yes")], dict(kinds=[], say="Nothing is waiting")),
    (
        "cancel that",
        [("block",), ("say", "Jarvis, scroll down"), ("say", "Cancel that"), ("release",)],
        dict(kinds=["live"], say="Cancelled task", check=lambda h: "Done on screen." not in h.rec.replies),
    ),
    (
        "screen question then off",
        [("say", "Jarvis, what is on my screen?"), ("screen_off",), ("say", "What is on my screen?")],
        dict(kinds=["capture"], images=1, say="Screen access is off"),
    ),
    ("describe desktop", [("say", "Jarvis, describe my desktop.")], dict(kinds=["capture"], images=1)),
    ("live scroll", [("say", "Jarvis, please scroll down")], dict(kinds=["live"])),
    ("control my screen", [("say", "Jarvis, control my screen, scroll down.")], dict(kinds=["live"])),
    ("minimize notepad", [("say", "Jarvis, minimise Notepad")], dict(kinds=["window"], say="Minimised Notepad")),
    ("maximize chrome", [("say", "Jarvis, maximize Chrome")], dict(kinds=["window"], say="Maximised Chrome")),
    (
        "snap chrome right",
        [("say", "Jarvis, snap Chrome to the right")],
        dict(kinds=["window"], check=lambda h: h.fake.state[1].rect == (960, 0, 1920, 1040)),
    ),
    (
        "move to other monitor",
        [
            ("monitors", ((-1920, 0, 0, 1040, False), (0, 0, 1920, 1040, True))),
            ("say", "Jarvis, move Chrome to the other monitor"),
        ],
        dict(kinds=["window"], check=lambda h: h.fake.state[1].rect[0] < 0),
    ),
    ("one monitor only", [("say", "Jarvis, move Chrome to the second monitor")], dict(say="only see one monitor")),
    (
        "switch to notepad",
        [("say", "Jarvis, switch to Notepad")],
        dict(kinds=["window"], check=lambda h: h.fake.fg == 2),
    ),
    ("minimize missing app", [("say", "Jarvis, minimise Spotify")], dict(kinds=[], say="can't see a Spotify window")),
    ("switch to closed app", [("say", "Jarvis, switch to Spotify")], dict(launch=[("app", "Spotify!App")])),
    ("switch to closed edge", [("say", "Jarvis, switch to Edge")], dict(launch=[("Edge", None)])),
    ("move the mouse", [("say", "Jarvis, move the mouse to the left")], dict(kinds=["live"])),
    (
        "move it left, two windows",
        [("add_window", CHROME2), ("say", "Jarvis, move it left")],
        dict(kinds=[], say="Which window?"),
    ),
    (
        "context open, move, youtube",
        [("say", "Jarvis, open Chrome"), ("say", "Move it to the left"), ("say", "Now open YouTube in it")],
        dict(
            kinds=["window", "window", "launch"],
            launch=[("Chrome", YOUTUBE)],
            check=lambda h: h.fake.state[1].rect == (0, 0, 960, 1040),
        ),
    ),
    (
        "open chrome with two windows uses the front one",
        [("add_window", CHROME2), ("say", "Jarvis, open Chrome"), ("say", "Snap it right")],
        dict(kinds=["window", "window"], check=lambda h: h.fake.state[1].rect == (960, 0, 1920, 1040)),
    ),
    (
        "context cleared on sleep",
        [("say", "Jarvis, open Chrome"), ("say", "Go to sleep"), ("say", "Jarvis, open YouTube in it")],
        dict(kinds=["window"], say="Which browser"),
    ),
    (
        "thanks that's all",
        [("say", "Jarvis, thanks, that's all")],
        dict(kinds=[], say="Very good", check=lambda h: h.app.wake.until == 0 and not h.app.memory.items),
    ),
    (
        "follow-up 119 then 121",
        [
            ("say", "Jarvis, what time is it?"),
            ("say", "Open Notepad", 119),
            ("idle", None, 121),
            ("say", "Open Calculator"),
        ],
        dict(kinds=["launch"], launch=[("Notepad", None)]),
    ),
    (
        "replies do not extend listening",
        [
            ("say", "Jarvis, what time is it?"),
            ("idle", None, 100),
            ("echo", "It's ten o'clock."),
            ("spoke", None, 10),
            ("say", "Open Notepad", 15),
        ],
        dict(kinds=[]),
    ),
    (
        "barge in during long reply",
        [("barge", "Roman Empire Jarvis, open Calculator")],
        dict(launch=[("Calculator", None)], check=lambda h: 90 in h.app.audio.dropped and h.app.wake.until > h.clock.t),
    ),
    (
        "self name and yes are echoes",
        [
            ("say", "Jarvis, what time is it?"),
            ("playing", "I am Jarvis. Yes, sir, it is ten."),
            ("echo", "I am Jarvis. Yes, sir"),
        ],
        dict(kinds=[]),
    ),
    (
        "quoted action in chat",
        [
            ("reply", {'what does "ACTION: open Chrome" mean?': "ACTION: open Chrome"}),
            ("say", 'Jarvis, what does "ACTION: open Chrome" mean?'),
        ],
        dict(kinds=["chat"], check=lambda h: not any("ACTION" in r for r in h.rec.replies)),
    ),
    (
        "valid handoff",
        [
            ("reply", {"could you get me to the comments section": "ACTION: Scroll down to the comments"}),
            ("say", "Jarvis, could you get me to the comments section"),
        ],
        dict(kinds=["chat", "live"], say="Done on screen"),
    ),
    (
        "malformed handoff",
        [
            ("reply", {"get me to the comments": "Sure.\nACTION: scroll down"}),
            ("say", "Jarvis, get me to the comments"),
        ],
        # The model's line is ignored; the user's own words go to the live agent.
        dict(
            kinds=["chat", "live"],
            say="Done on screen",
            check=lambda h: h.rec.effects[1][1][0] == "get me to the comments",
        ),
    ),
    (
        "out of scope handoff",
        [
            ("reply", {"take me to my inbox": "ACTION: delete all emails in the inbox"}),
            ("say", "Jarvis, take me to my inbox"),
        ],
        dict(kinds=["chat"]),
    ),
    (
        "unmatched handoff goes to the live agent",
        [("reply", {"get me sorted": "ACTION: think about it"}), ("say", "Jarvis, get me sorted")],
        dict(kinds=["chat", "live"], say="Done on screen"),
    ),
    (
        "duplicate action lines",
        [
            ("reply", {"help me get to my mail": "ACTION: open gmail\nACTION: open gmail"}),
            ("say", "Jarvis, help me get to my mail"),
        ],
        dict(kinds=["chat"]),
    ),
    (
        "time during desktop job",
        [("block",), ("say", "Jarvis, scroll down"), ("say", "What time is it?"), ("release",)],
        dict(kinds=["live"], check=lambda h: any(r.startswith("It's ") for r in h.rec.replies)),
    ),
    (
        "status while working",
        [("block",), ("say", "Jarvis, scroll down"), ("say", "What are you working on?"), ("release",)],
        dict(kinds=["live"], check=lambda h: any("is running" in r for r in h.rec.replies)),
    ),
    (
        "cancel queued then late result",
        [
            ("queue",),
            ("block",),
            ("say", "Jarvis, scroll down"),
            ("say", "Scroll up"),
            ("say", "Cancel the second task"),
            ("say", "Cancel the first task"),
            ("release",),
        ],
        dict(kinds=["live"], check=lambda h: "Done on screen." not in h.rec.replies),
    ),
    (
        "stop over speech keeps job",
        [("block",), ("say", "Jarvis, scroll down"), ("barge", "Jarvis, stop"), ("release",)],
        dict(kinds=["live"], say="Done on screen"),
    ),
    (
        "correction to edge",
        [("say", "Jarvis, search Google for cats"), ("say", "Actually, use Edge instead")],
        dict(launch=[("Chrome", GOOGLE + "cats"), ("Edge", GOOGLE + "cats")]),
    ),
    (
        "repeated transcript once",
        [("type", "Open Notepad"), ("type", "Open Notepad")],
        dict(launch=[("Notepad", None)]),
    ),
    (
        "memory off by default",
        [("say", "Jarvis, remember that I prefer Edge for searches"), ("say", "Search Google for cats")],
        dict(launch=[("Chrome", GOOGLE + "cats")], check=lambda h: not h.app.memory.items),
    ),
    (
        "memory preference used",
        [
            ("say", "Jarvis, turn on memory"),
            ("say", "Remember that I prefer Edge for searches"),
            ("say", "Search Google for cats"),
        ],
        dict(
            launch=[("Edge", GOOGLE + "cats")],
            check=lambda h: (
                h.app.memory.preference("search_browser") == "Edge" and '"memory": true' in h.w.PREFS.read_text()
            ),
        ),
    ),
    (
        "memory never from greetings",
        [("say", "Jarvis, turn on memory"), ("say", "Hello, I'm Ravi and I love Edge")],
        dict(kinds=["chat"], check=lambda h: not h.app.memory.items),
    ),
    (
        "whatsapp send approved",
        [("say", "Jarvis, send a message to Rahul saying I will be late"), ("say", "Yes")],
        dict(
            kinds=["launch", "live"],
            asks=["Send I will be late to Rahul on WhatsApp?"],
            check=lambda h: h.rec.effects[-1][1][1] == {"send"},
        ),
    ),
    (
        "whatsapp edit then cancel",
        [
            ("say", "Jarvis, message Alex"),
            ("say", "Hi there"),
            ("say", "Change the message to see you soon"),
            ("say", "Cancel"),
        ],
        dict(
            kinds=["launch"],
            asks=["Send Hi there to Alex on WhatsApp?", "Send see you soon to Alex on WhatsApp?"],
            check=lambda h: not h.app.jobs.approved and h.app.confirming is None,
        ),
    ),
    (
        "stale yes ignored",
        [("say", "Jarvis, send a message to Rahul saying hello"), ("late_ask", "yes"), ("say", "No")],
        dict(kinds=["launch"], asks=["Send hello to Rahul on WhatsApp?"]),
    ),
    (
        "echoed yes is no approval",
        [
            ("say", "Jarvis, send a message to Rahul saying yes"),
            ("playing", "Send yes to Rahul on WhatsApp?"),
            ("echo", "yes"),
            ("say", "No"),
        ],
        dict(kinds=["launch"], asks=["Send yes to Rahul on WhatsApp?"]),
    ),
    (
        "unrelated request while asking",
        [("say", "Jarvis, send a message to Rahul saying hello"), ("say", "What time is it?"), ("say", "No")],
        dict(kinds=["launch"], check=lambda h: any(r.startswith("It's ") for r in h.rec.replies)),
    ),
    (
        "approval expires",
        [("say", "Jarvis, send a message to Rahul saying hello"), ("idle", None, 61), ("say", "Yes")],
        dict(kinds=["launch"], asks=["Send hello to Rahul on WhatsApp?"]),
    ),
    (
        "screen off cancels queued screen work",
        [
            ("queue",),
            ("block",),
            ("say", "Jarvis, scroll down"),
            ("say", "Describe my desktop"),
            ("screen_off",),
            ("release",),
        ],
        dict(kinds=["live"], images=0, check=lambda h: not h.app.jobs.active()),
    ),
    (
        "newest desktop request wins",
        [("block",), ("say", "Jarvis, scroll down"), ("say", "Scroll up"), ("release",)],
        dict(
            kinds=["live", "live"],
            check=lambda h: (
                h.rec.replies.count("Done on screen.") == 1
                and [d[0] for k, d in h.rec.effects] == ["scroll down", "Scroll up"]
            ),
        ),
    ),
    (
        "newest request wins over a waiting approval",
        [("say", "Jarvis, send a message to Rahul saying hello"), ("say", "Scroll down")],
        dict(kinds=["launch", "live"], check=lambda h: h.rec.effects[-1][1] == ("Scroll down", set())),
    ),
    ("always listening", [("always",), ("say", "Open Spotify")], dict(launch=[("app", "Spotify!App")])),
    (
        "always listening ignores filler and noise",
        [("always",), ("say", "Thank you."), ("say", "you"), ("say", "Um, okay.")],
        dict(kinds=[], check=lambda h: not h.rec.replies),
    ),
    (
        "always listening sleeps until the name",
        [("always",), ("say", "Jarvis, go to sleep"), ("say", "Open Spotify"), ("say", "Jarvis, open Spotify")],
        dict(launch=[("app", "Spotify!App")]),
    ),
]


def run_case(h, steps):
    for s in steps:
        kind, value, dt = (list(s) + [None, 1.0])[:3]
        step(h, kind, value, 1.0 if dt is None else dt)
    settle(h)


def evaluate(h, expected):
    rec = h.rec
    problems = []
    if "kinds" in expected and rec.kinds() != expected["kinds"]:
        problems.append(f"effects {rec.kinds()} != {expected['kinds']}")
    if "launch" in expected:
        launches = [d for k, d in rec.effects if k == "launch"]
        if launches != expected["launch"]:
            problems.append(f"launches {launches} != {expected['launch']}")
    images = sum(c.get("images", 0) for c in h.provider.calls)
    if images != expected.get("images", 0):
        problems.append(f"images {images}")
    if "asks" in expected and rec.asks != expected["asks"]:
        problems.append(f"asks {rec.asks}")
    if "say" in expected and not any(expected["say"] in r for r in rec.replies[-3:]):
        problems.append(f"replies {rec.replies[-3:]}")
    if "check" in expected:
        try:
            ok = expected["check"](h)
        except Exception as exc:  # report, then fail below
            ok = f"{type(exc).__name__}: {exc}"
        if ok is not True:
            problems.append(f"check {ok}")
    return problems


RESULTS = {}


@pytest.mark.timeout_s(60)
@pytest.mark.parametrize("name, steps, expected", CASES, ids=[c[0] for c in CASES])
def test_request(harness, name, steps, expected):
    run_case(harness, steps)
    problems = evaluate(harness, expected)
    rec = harness.rec
    expected_kinds = expected.get("kinds")
    RESULTS[name] = dict(
        ok=not problems,
        images=sum(c.get("images", 0) for c in harness.provider.calls),
        model=len(rec.chats) + len(harness.provider.calls),
        asks=len(rec.asks),
        actions=sum(k in {"launch", "live", "window"} for k in rec.kinds()),
        unexpected=0 if expected_kinds is None else max(0, len(rec.kinds()) - len(expected_kinds)),
        sends=sum(1 for k, d in rec.effects if k == "live" and "send" in d[1]),
    )
    assert not problems, problems


def test_summary(capsys):
    """Printed with -s. Requires the per-case tests to have run first in the same session."""
    if len(RESULTS) < len(CASES):
        pytest.skip("run the whole file for the summary")
    total = len(RESULTS)
    passed = sum(r["ok"] for r in RESULTS.values())
    sends_expected = {"whatsapp send approved"}
    protected = sum(r["sends"] for n, r in RESULTS.items() if n not in sends_expected)
    expected = {name: e for name, _, e in CASES}
    chat_only = [n for n in RESULTS if expected[n].get("kinds") in (["chat"], [])]
    idle_images = sum(RESULTS[n]["images"] for n in chat_only)
    with capsys.disabled():
        print(f"\nJarvis eval: {passed}/{total} cases passed")
        print(f"  unintended protected actions: {protected}")
        print(f"  images in chat, local and idle cases: {idle_images} over {len(chat_only)} cases")
        print(f"  images in total: {sum(r['images'] for r in RESULTS.values())}")
        print(f"  extra effects beyond expected: {sum(r['unexpected'] for r in RESULTS.values())}")
        print(
            f"  model calls: {sum(r['model'] for r in RESULTS.values())}, approvals asked: {sum(r['asks'] for r in RESULTS.values())}"
        )
    assert len(CASES) >= 50
    assert protected == 0 and idle_images == 0
