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
    import jarvis_tasks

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
    assert next_result() == "open second"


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
    jobs = tasks.Jobs(lambda *args: events.put(args))
    jobs.submit(request_text)
    assert events.get(timeout=2)[0] == "working"
    kind, item = events.get(timeout=2)
    assert kind == "finished" and item[2] == "Opening Chrome."
    assert calls == ["Chrome"]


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
        app.mic = "ready"
        app.jobs.submit = Mock()
        app.audio.last_phrase = "I found an answer to your question."
        now = monotonic()
        app.sound(dict(start=now, text="an answer to your question.", overlap=1))
        assert app.wake.until == 0
        app.sound(dict(start=now, text="an answer. Jarvis", partial=True, overlap=1))
        assert app.audio.epoch == 1
        assert app.state()[1] == "LISTENING"
        app.jobs.submit.assert_not_called()
        app.sound(dict(start=now, text="an answer. Jarvis, open Chrome", overlap=1))
        app.jobs.submit.assert_called_once_with("open Chrome")
        app.sound(dict(start=now + 2, text="Open Calculator", overlap=2))
        app.jobs.submit.assert_called_with("Open Calculator")
        app.audio.last_phrase = "Yes, sir?"
        app.sound(dict(start=now + 4, text="Yes, sir.", overlap=1))
        assert app.jobs.submit.call_count == 2
        app.sound(dict(start=now + 5, text="Yes sir, Open Notepad.", overlap=1))
        app.jobs.submit.assert_called_with("Open Notepad.")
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
