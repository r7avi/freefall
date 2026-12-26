"""Tests for the desktop widget with no microphone or online calls."""

import asyncio
import sys
import threading
from pathlib import Path
from queue import Queue
from time import monotonic

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows local voice widget")


@pytest.fixture
def tasks(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "scripts"))
    import jarvis_desktop
    import jarvis_tasks

    # The Start menu list comes from PowerShell on a real PC. Tests use a fixed one.
    monkeypatch.setattr(jarvis_desktop, "_start_apps", {"whatsapp": "WhatsApp!App", "spotify": "Spotify!App"})
    return jarvis_tasks


@pytest.mark.parametrize("wake", ["Jarvis", "Hey Jarvis", "Hello, Jarvis", "Hi Jarvis", "Okay Jarvis"])
def test_wake_and_followup(tasks, wake):
    ear = tasks.Wake()
    now = monotonic()
    assert ear.heard("Hello there", now) is None
    assert ear.heard("talk about Jarvis", now) is None
    assert ear.heard(wake + "!", now) == ""
    assert ear.heard("What time is it?", now + 1) == "What time is it?"
    assert ear.heard("Open Chrome", now + 110) == "Open Chrome"
    assert ear.heard("Open Calculator", now + 220) == "Open Calculator"
    assert ear.heard("Other speech", now + 341) is None
    assert ear.heard(wake + ", open calculator.", now + 342) == "open calculator."
    ear.clear()
    assert ear.heard("Hello again", now + 343) is None


def test_interrupt_when_speaking(tasks):
    ear = tasks.Wake()
    now = monotonic()
    ear.arm(now)
    assert ear.heard("Untagged speech", now + 1, True) is None
    assert ear.heard("Jarvis stop", now + 2, True) == "stop"


def test_voice_routing(tasks):
    assert tasks.route("Look at my screen, which file is open?") == ("preview", "which file is open?")
    assert tasks.route("Open Calculator") == ("app", "Open Calculator")
    assert tasks.route("What's a calculator?")[0] == "chat"
    assert tasks.local_answer("What time is it?").startswith("It's ")


def test_independent_lanes_and_queue(tasks, monkeypatch):
    events = Queue()
    release = threading.Event()
    opened = threading.Event()
    calls = []

    def desktop(task, live, *, controls):
        calls.append(task)
        opened.set()
        assert release.wait(5)
        return task

    async def chat(text, history):
        await asyncio.sleep(0.01)
        return "chat completed"

    monkeypatch.setattr(tasks.jarvis, "desktop", desktop)
    monkeypatch.setattr(tasks.jarvis, "chat", chat)
    jobs = tasks.Jobs(lambda *args: events.put(args))
    jobs.supersede = False  # queue mode: each request waits for the one before it
    jobs.submit("open first")
    assert opened.wait(2)
    jobs.submit("open second")
    jobs.submit("question")

    def next_result():
        while True:
            kind, data = events.get(timeout=2)
            if kind == "finished":
                return data[2]

    try:
        assert next_result() == "chat completed"
        assert calls == ["open first"]
    finally:
        release.set()
    assert next_result() == "open first"
    assert next_result().startswith("open second")  # with the first one as context


def test_stop_drops_queued_actions(tasks, monkeypatch):
    started = threading.Event()
    stopped = threading.Event()
    calls = []

    def desktop(task, live, *, controls):
        calls.append(task)
        controls.on_stop_ready(lambda _: stopped.set())
        started.set()
        stopped.wait(2)
        return task

    monkeypatch.setattr(tasks.jarvis, "desktop", desktop)
    jobs = tasks.Jobs(lambda *args: None)
    jobs.supersede = False
    jobs.submit("open first")
    jobs.submit("open second")
    assert started.wait(2)
    jobs.stop()
    assert stopped.wait(1)
    assert not jobs.pending
    assert calls == ["open first"]


def test_permission_rejection_prevents_screen_capture(tasks, monkeypatch):
    events = Queue()
    calls = []
    monkeypatch.setattr(tasks.jarvis, "desktop", lambda *a, **kw: calls.append(a))
    jobs = tasks.Jobs(lambda *args: events.put(args))
    jobs.submit("look at my screen")
    while True:
        kind, data = events.get(timeout=2)
        if kind == "ask":
            data[-2].append(False)
            data[-1].set()
        if kind == "finished":
            assert data[2] == "Cancelled."
            break
    assert calls == []


@pytest.mark.parametrize(
    "request_text",
    [
        "Open Chrome",
        "Open Crow.",
        "Open Crome!",
        "Open Krome",
        "Launch Google Chrome!",
        "Can you open Chrome please?",
        "Open the Chrome browser.",
    ],
)
def test_chrome_no_remote_calls_or_permission_dialog(tasks, monkeypatch, request_text):
    events = Queue()
    calls = []

    def unexpected(*args, **kwargs):
        pytest.fail("A local launch should not call the provider or desktop planner")

    monkeypatch.setattr(tasks, "launch", calls.append)
    monkeypatch.setattr(tasks.jarvis, "desktop", unexpected)
    monkeypatch.setattr(tasks.jarvis, "chat", unexpected)
    jobs = tasks.Jobs(lambda *args: events.put(args), desk=no_windows())
    jobs.submit(request_text)
    assert events.get(timeout=2)[0] == "working"
    kind, item = events.get(timeout=2)
    assert kind == "finished" and item[2] == "Opening Chrome."
    assert calls == ["Chrome"]


def no_windows():
    """A desktop with no windows open, so tests never read or move the real ones."""
    from jarvis_windows import Desk
    from test_jarvis_parts import FakeWin

    return Desk(FakeWin([]), own_pid=999, wait=lambda s: None)


def test_open_chrome_brings_the_open_window_forward_instead_of_a_new_one(tasks, monkeypatch):
    from jarvis_windows import Desk
    from test_jarvis_parts import CHROME, NOTEPAD, FakeWin

    events = Queue()
    calls = []
    monkeypatch.setattr(tasks, "launch", lambda *a, **kw: calls.append((a, kw)))
    fake = FakeWin([NOTEPAD, CHROME])
    jobs = tasks.Jobs(lambda *args: events.put(args), desk=Desk(fake, own_pid=999, wait=lambda s: None))
    jobs.submit("Open Chrome")
    while (event := events.get(timeout=2))[0] != "finished":
        pass
    assert event[1][2] == "Chrome is in front." and calls == [] and fake.fg == CHROME.hwnd
    assert jobs.context.window.hwnd == CHROME.hwnd  # "move it left" now means this window
    # A search still opens one tab in that browser, never a new window.
    jobs.submit("search google for cats")
    while (event := events.get(timeout=2))[0] != "finished":
        pass
    assert calls == [(("Chrome",), {"url": "https://www.google.com/search?q=cats"})]


def test_local_app_does_not_inherit_credentials(tasks, monkeypatch, tmp_path):
    import jarvis_desktop as desktop

    seen = []
    exe = tmp_path / "chrome.exe"
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-value")
    monkeypatch.setattr(desktop, "executable", lambda name: exe)
    monkeypatch.setattr(desktop.subprocess, "Popen", lambda args, **kw: seen.append((args, kw)))
    desktop.launch("Chrome")
    args, kw = seen[0]
    assert args == [str(exe)] and kw["shell"] is False and "DEEPSEEK_API_KEY" not in kw["env"]
    assert desktop.app_request("open chrome --profile-directory test") is None
    assert desktop.app_request("open chrome and then scroll down") == ("Chrome", "scroll down")


def test_live_widget_skips_only_start_prompt(tasks, monkeypatch):
    from types import SimpleNamespace

    jobs = tasks.Jobs(lambda *args: None, SimpleNamespace(enabled=True))

    def run(args):
        assert args.live and args.yes_live
        assert not args.no_confirm and not args.no_tap
        assert args.confirm_action == jobs.confirm_action
        args.on_result(SimpleNamespace(status="done", summary="Scrolled."))

    monkeypatch.setattr(tasks.jarvis.cli, "cmd_run", run)
    assert jobs.desktop_request("live", "scroll down", 0) == "Scrolled."
    jobs.screen.enabled = False
    assert "off" in jobs.desktop_request("live", "scroll down", 0)


def test_screen_only_captures_when_asked(tasks, monkeypatch):
    import jarvis_desktop as d
    from unittest.mock import Mock

    screen = d.Screen(lambda *a: None)
    monkeypatch.setattr(d, "pick_display", lambda _: 1)
    grab = Mock(side_effect=[object(), object()])
    monkeypatch.setattr(screen, "grab", grab)
    screen.enable(True)
    grab.assert_not_called()
    assert screen.current() is not screen.current()
    screen.enable(False)
    with pytest.raises(PermissionError):
        screen.current()
    assert grab.call_count == 2
    screen.enable(True)

    def disable(display):
        screen.enable(False)
        return object()

    monkeypatch.setattr(screen, "grab", disable)
    with pytest.raises(PermissionError):
        screen.current()


@pytest.mark.parametrize(
    "question",
    [
        "How do I open Chrome?",
        "Open source voice generators",
        "Explain this window function",
        "Tell me how to click a link",
        "What do you see in the future?",
        "Press release about AI",
        "Focus on the second paragraph",
        "What is a desktop?",
        "Select name from products",
    ],
)
def test_no_screen_for_chat(tasks, question):
    assert tasks.route(question)[0] == "chat"


def test_explicit_screen_question_and_live_action(tasks):
    assert tasks.route("What does the error on my screen mean?")[0] == "preview"
    assert tasks.route("Describe my desktop.")[0] == "preview"
    assert tasks.route("Please scroll down")[0] == "live"


@pytest.mark.parametrize("text", ["Search Google for C++ & Java", "Open Chrome and search for C++ & Java"])
def test_simple_browser_search_no_screen(tasks, monkeypatch, text):
    import jarvis_desktop as d
    from unittest.mock import Mock

    jobs = tasks.Jobs(lambda *a: None, d.Screen(lambda *a: None))
    monkeypatch.setattr(d, "executable", lambda _: Path("chrome.exe"))
    process = Mock()
    monkeypatch.setattr(d.subprocess, "Popen", process)
    assert jobs.desktop_request(*tasks.route(text), 0) == "Searching Google in Chrome."
    assert process.call_args.args[0] == ["chrome.exe", "https://www.google.com/search?q=C%2B%2B+%26+Java"]


@pytest.fixture(scope="module")
def interpreter():
    import tkinter as tk

    root = tk.Tk()
    root.withdraw()
    yield root
    root.destroy()


def test_speech_interrupt_and_followups(tasks, monkeypatch, tmp_path, interpreter):
    import jarvis_widget as w
    from unittest.mock import Mock

    monkeypatch.setattr(w, "PREFS", tmp_path / "preferences.json")
    root = w.tk.Toplevel(interpreter)
    root.withdraw()
    app = w.Companion(root, start=False)
    try:
        assert app.panel.state() == "withdrawn"
        assert app.wake.always  # the default; this test covers wake-word mode
        app.wake.always = False
        app.mic = "ready"
        app.jobs.submit = Mock()
        app.audio.last_phrase = "I found an answer to your question."
        # A reply is playing, and a background result waits behind it.
        app.audio.unfinished.update({7: "text", 8: "text"})
        app.audio.started.add(7)
        now = monotonic()
        app.sound(dict(start=now, text="an answer to your question.", overlap=1))
        assert app.wake.until == 0
        app.sound(dict(start=now, text="an answer. Jarvis", partial=True, overlap=1))
        assert 7 in app.audio.dropped and 8 not in app.audio.dropped
        assert app.state()[1] == "LISTENING"
        app.jobs.submit.assert_not_called()
        app.sound(dict(start=now, text="an answer. Jarvis, open Chrome", overlap=1))
        assert [c.args[0] for c in app.jobs.submit.call_args_list] == ["open Chrome"]
        app.sound(dict(start=now + 2, text="Open Calculator", overlap=2))
        assert app.jobs.submit.call_args.args[0] == "Open Calculator"
        app.audio.last_phrase = w.PHRASES["ready"]
        app.sound(dict(start=now + 4, text="Yes, boss.", overlap=1))
        assert app.jobs.submit.call_count == 2
        app.sound(dict(start=now + 5, text="Yes boss, Open Notepad.", overlap=1))
        assert app.jobs.submit.call_args.args[0] == "Open Notepad."
        assert app.jobs.submit.call_count == 3
        assert app.panel.state() == "withdrawn"
        monkeypatch.setattr(w, "monotonic", lambda: now + 126)
        assert app.state()[1].endswith("READY")
        app.sound(dict(start=now + 126, text="Open File Explorer"))
        assert app.jobs.submit.call_count == 3
        app.sound(dict(start=now + 128, text="Jarvis, go to sleep."))
        assert app.wake.until == 0
    finally:
        app.close()


def test_always_listening_needs_no_wake_word(tasks, monkeypatch, tmp_path, interpreter):
    import jarvis_widget as w
    from unittest.mock import Mock

    monkeypatch.setattr(w, "PREFS", tmp_path / "preferences.json")
    root = w.tk.Toplevel(interpreter)
    root.withdraw()
    app = w.Companion(root, start=False)
    try:
        app.mic = "ready"
        app.jobs.submit = Mock()
        app.audio.say = Mock()
        now = monotonic()
        assert app.state()[1] == "JARVIS  /  LISTENING"
        app.sound(dict(start=now, text="Open Calculator"))
        assert app.jobs.submit.call_args.args[0] == "Open Calculator"
        # Filler and Whisper's guesses on silence are not requests.
        for n, noise in enumerate(["Thank you.", "you", "Um, okay.", "Yeah", "Thanks for watching!"], 1):
            app.sound(dict(start=now + n, text=noise))
        assert app.jobs.submit.call_count == 1
        app.sound(dict(start=now + 10, text="Jarvis"))
        app.audio.say.assert_called_with("Yes, boss?")
        # Go to sleep: the wake word is needed again, once.
        app.sound(dict(start=now + 11, text="Jarvis, go to sleep."))
        assert app.state()[1] == "JARVIS  /  READY"
        app.sound(dict(start=now + 12, text="Open Notepad"))
        assert app.jobs.submit.call_count == 1
        app.sound(dict(start=now + 13, text="Jarvis, open Notepad"))
        app.sound(dict(start=now + 400, text="Scroll down"))
        assert [c.args[0] for c in app.jobs.submit.call_args_list][1:] == ["open Notepad", "Scroll down"]
        # The menu setting turns it off, and it is saved.
        app.toggle_always()
        assert '"always": false' in (tmp_path / "preferences.json").read_text()
        app.sound(dict(start=now + 800, text="Open Calculator"))
        assert app.jobs.submit.call_count == 3
    finally:
        app.close()


def test_tray_menu_exit_and_restore(tasks, monkeypatch, tmp_path, interpreter):
    import jarvis_tray as t
    import jarvis_widget as w
    from unittest.mock import Mock

    notify = Mock()
    popup = Mock()
    monkeypatch.setattr(t.gui, "Shell_NotifyIcon", notify)
    monkeypatch.setattr(w.tk.Menu, "tk_popup", popup)
    monkeypatch.setattr(w, "PREFS", tmp_path / "preferences.json")
    root = w.tk.Toplevel(interpreter)
    root.withdraw()
    app = w.Companion(root, start=False)
    try:
        app.add_tray()
        tray = app.tray
        t.gui.SendMessage(tray.hwnd, tray.created, 0, 0)
        app.update()
        assert tray.present
        t.gui.SendMessage(tray.hwnd, t.CALLBACK, 1, t.con.WM_RBUTTONUP)
        app.update()
        popup.assert_called_once()
        menu = app.menu
        assert menu.index("Settings") is not None
        assert menu.index("Exit Jarvis") is not None
        menu.invoke("Mute microphone")
        assert app.audio.pause.is_set()
        assert app.panel.state() == "withdrawn"
        t.gui.SendMessage(tray.hwnd, t.REOPEN, 0, 0)
        app.update()
        assert root.state() == "normal"
        menu.invoke("Exit Jarvis")
        assert app.stopping and app.audio.shutdown.is_set()
        assert [entry.args[0] for entry in notify.call_args_list] == [t.gui.NIM_ADD, t.gui.NIM_ADD, t.gui.NIM_DELETE]
    finally:
        app.close()


def test_george_voice_does_not_fall_back(tasks, monkeypatch, tmp_path):
    from unittest.mock import Mock
    import jarvis_voice as v

    events = []
    proc = Mock()
    monkeypatch.setattr(v, "setup_george", lambda *args: None)
    monkeypatch.setattr(v, "PACK", tmp_path)
    worker = Mock(return_value=proc)
    monkeypatch.setattr(v, "worker", worker)
    audio = v.Audio(lambda *a: events.append(a))
    audio.voice_name = "george"
    monkeypatch.setattr(audio, "synthesize", lambda _, txt: ("george " + txt).encode())
    audio.install()
    worker.assert_called_once_with("george")
    assert events[-1] == ("voice", "Kokoro  /  George")
    assert audio.render("Yes, sir?") == b"george Yes, sir?"
    assert audio.render("Other") == b"george Other"
    monkeypatch.setattr(audio, "synthesize", Mock(side_effect=RuntimeError))
    assert audio.render("Failure") is None
    assert audio.render("Yes, sir?") is None
    worker.assert_called_once()
    audio.close()


def test_orb_access_when_tray_fails(tasks, monkeypatch, tmp_path, interpreter):
    import jarvis_widget as w
    import jarvis_tray as t
    from unittest.mock import Mock

    monkeypatch.setattr(w, "PREFS", tmp_path / "pref.json")
    notify = Mock(side_effect=PermissionError)
    monkeypatch.setattr(t.gui, "Shell_NotifyIcon", notify)
    monkeypatch.setattr(w.tk.Menu, "tk_popup", Mock())
    root = w.tk.Toplevel(interpreter)
    root.withdraw()
    app = w.Companion(root, start=False)
    try:
        app.add_tray()
        assert not app.tray.present and app.tray_retry is not None
        assert root.state() == "normal"
        app.popup(50, 50)
        assert app.menu.index("Exit Jarvis") is not None
        with pytest.raises(w.tk.TclError):
            app.menu.index("Hide orb")
        assert app.panel.state() == "withdrawn"
        notify.side_effect = None
        app.add_tray()
        assert app.tray.present and app.tray_retry is None
    finally:
        app.close()


@pytest.mark.parametrize(
    "text, url",
    [
        ("search for cristiano ronaldo", "https://www.google.com/search?q=cristiano+ronaldo"),
        ("Google messi goals.", "https://www.google.com/search?q=messi+goals"),
        ("play believer on YouTube", "https://www.youtube.com/results?search_query=believer"),
        ("search youtube for lofi music", "https://www.youtube.com/results?search_query=lofi+music"),
    ],
)
def test_spoken_searches_open_the_browser_directly(tasks, monkeypatch, text, url):
    calls = []
    monkeypatch.setattr(tasks, "launch", lambda name, **kw: calls.append((name, kw)))
    monkeypatch.setattr(tasks.jarvis, "desktop", lambda *a, **kw: pytest.fail("no screen task for a search"))
    jobs = tasks.Jobs(lambda *a: None)
    assert tasks.route(text)[0] == "search"
    assert jobs.desktop_request(*tasks.route(text), 0).endswith(("Chrome.", "YouTube."))
    assert calls == [("Chrome", {"url": url})]


def test_local_searches_and_questions_stay_off_the_browser(tasks):
    assert tasks.route("search my files for invoice")[0] == "chat"
    assert tasks.route("What's the capital of France?")[0] == "chat"
    assert tasks.route("Open Spotify") == ("app", "Open Spotify")


@pytest.mark.parametrize(
    "text, parsed",
    [
        ("send a message to Rahul saying I will be late", ("send", "Rahul", "I will be late")),
        ("Send hi to Mom on WhatsApp.", ("send", "Mom", "hi")),
        ("message Rahul that the meeting moved", ("send", "Rahul", "the meeting moved")),
        ("open whatsapp and send text to someone", ("send", None, None)),
        ("open WhatsApp", ("other", None, None)),
        ("open whatsapp web", None),
        ("send the report", None),
    ],
)
def test_whatsapp_requests(tasks, text, parsed):
    import jarvis_desktop as d

    assert d.whatsapp_request(text) == parsed


def test_spoken_yes_and_no(tasks):
    assert tasks.answer("Yes, sir.") is True
    assert tasks.answer("Jarvis, no") is False
    # Fragments of the spoken question must never count as an answer.
    assert tasks.answer("yes or no") is None
    assert tasks.answer("say yes") is None


def gated(tasks, monkeypatch, task):
    from types import SimpleNamespace
    import freefall.safety.gate as gate

    events = Queue()
    monkeypatch.setattr(gate, "describe_command", lambda cmd: cmd)
    jobs = tasks.Jobs(lambda *args: events.put(args), SimpleNamespace(enabled=True))
    jobs.screen_generation, jobs.screen_text = 0, task

    def decide(step, reason, risk=1.0, force=False, reply=None):
        verdict = SimpleNamespace(reason=reason, risk=risk, force=force)
        result = []

        def answer():
            while True:
                kind, data = events.get(timeout=2)
                if kind == "ask":
                    result.append(data[2])
                    data[-2].append(reply)
                    data[-1].set()
                    return

        if reply is not None:
            threading.Thread(target=answer, daemon=True).start()
        ok = asyncio.run(jobs.confirm_action(step, verdict))
        return ok, result

    return jobs, decide


def test_hands_free_skips_ordinary_steps_only(tasks, monkeypatch):
    jobs, decide = gated(tasks, monkeypatch, "scroll down")
    assert decide("click 819 662 left", "risk 1.00 >= 0.6") == (True, [])
    assert decide('type "lofi music"', "the focused element is unknown") == (True, [])
    # Sends, deletes and closes still reach the user, and a gate-forced ask always does.
    ok, asked = decide("press return", "the focused element is a message box, where Return may send", reply=False)
    assert not ok and asked
    assert decide("click Delete", "risk 0.90 >= 0.6", reply=True)[0]
    assert decide("type 1234", "always asks: credentials", force=True, reply=False) == (
        False,
        ["type 1234\n\nalways asks: credentials"],
    )
    jobs.hands_free = False
    assert decide("click 819 662 left", "risk 1.00 >= 0.6", reply=True)[1]


def test_send_task_asks_for_every_click_unless_approved(tasks, monkeypatch):
    jobs, decide = gated(tasks, monkeypatch, "In Gmail, send an email to Bob")
    assert decide("click 10 20 left", "risk 1.00 >= 0.6", reply=False) == (
        False,
        ["click 10 20 left\n\nrisk 1.00 >= 0.6"],
    )
    jobs.approved, jobs.approved_text = frozenset({"send"}), "please close the door"
    jobs.screen_text = 'type this message exactly and press Enter to send it: "please close the door"'
    assert decide('type "please close the door"', "the focused element is a field, where Return may send") == (True, [])
    assert decide("press alt+f4", "quit shortcut", reply=False)[0] is False


def test_whatsapp_send_asks_once_then_runs_live(tasks, monkeypatch):
    from types import SimpleNamespace
    import jarvis_desktop as d

    events = Queue()
    runs = []
    monkeypatch.setattr(d, "open_whatsapp", lambda: None)
    monkeypatch.setattr(tasks, "sleep", lambda _: None)

    def desktop(task, live, *, controls):
        runs.append((task, live, controls.approved))
        return "Sent."

    monkeypatch.setattr(tasks.jarvis, "desktop", desktop)
    jobs = tasks.Jobs(lambda *args: events.put(args), SimpleNamespace(enabled=True))
    jobs.submit("open whatsapp and send text to someone")
    replies = []

    def next_reply():
        while True:
            kind, data = events.get(timeout=2)
            if kind == "ask":
                replies.append(data[3])
                data[-2].append(True)
                data[-1].set()
            elif kind == "finished":
                return data[2]

    assert next_reply() == "Who should I send it to?"
    jobs.submit("Rahul")
    assert next_reply() == "What should I say to Rahul?"
    jobs.submit("See you at six.")
    assert next_reply() == "Sent."
    assert replies == ["Send See you at six to Rahul on WhatsApp?"]
    task, live, approved = runs[0]
    assert live and approved == {"send"} and "Rahul" in task and '"See you at six"' in task


def test_declined_whatsapp_send_never_starts(tasks, monkeypatch):
    from types import SimpleNamespace
    import jarvis_desktop as d

    events = Queue()
    monkeypatch.setattr(d, "open_whatsapp", lambda: None)
    monkeypatch.setattr(tasks.jarvis, "desktop", lambda *a, **kw: pytest.fail("declined send must not run"))
    jobs = tasks.Jobs(lambda *args: events.put(args), SimpleNamespace(enabled=True))
    jobs.submit("send a message to Rahul saying hello")
    while True:
        kind, data = events.get(timeout=2)
        if kind == "ask":
            data[-2].append(False)
            data[-1].set()
        elif kind == "finished":
            assert data[2] == "Cancelled."
            break


def test_chat_hands_computer_tasks_to_the_desktop(tasks, monkeypatch):
    events = Queue()
    runs = []

    async def chat(text, history):
        return "ACTION: Scroll down to the comments"

    monkeypatch.setattr(tasks.jarvis, "chat", chat)
    monkeypatch.setattr(tasks.jarvis, "desktop", lambda task, live, *, controls: runs.append((task, live)) or "Done.")
    jobs = tasks.Jobs(lambda *args: events.put(args))
    jobs.submit("could you get me to the comments section")
    finished = []
    while len(finished) < 2:
        kind, data = events.get(timeout=2)
        if kind == "finished":
            finished.append(data[2])
    assert finished == ["Right away, sir.", "Done."]
    assert runs == [("Scroll down to the comments", True)]


def test_reply_is_split_for_faster_speech(tasks):
    import jarvis_voice as v

    text = "First sentence here. " * 12
    parts = v.Audio.chunks(text.strip())
    assert len(parts) > 1 and all(len(p) <= 170 for p in parts)
    assert " ".join(parts) == text.strip()
