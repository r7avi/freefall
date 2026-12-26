"""Offline tests for chat handoffs, approvals, streamed speech and recovery in the Windows widget."""

import asyncio
import sys
import threading
from pathlib import Path
from queue import Queue
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows local voice widget")


@pytest.fixture(scope="module")
def interpreter():
    import tkinter as tk

    root = tk.Tk()
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def tasks(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "scripts"))
    import jarvis_desktop
    import jarvis_tasks

    monkeypatch.setattr(jarvis_desktop, "_start_apps", {"whatsapp": "WhatsApp!App"})
    return jarvis_tasks


@pytest.mark.parametrize(
    "user, reply, expected",
    [
        ("could you get me to the comments section", "ACTION: Scroll down to the comments", "live"),
        ("get me to YouTube", "ACTION: open YouTube", "app"),
        ("get me to the comments", "Sure. ACTION: scroll down", "malformed"),
        ("get me to the comments", "Sure.\nACTION: scroll down", "malformed"),
        ("get me to the comments", "ACTION: scroll down\nACTION: scroll down", "malformed"),
        ("get me to the comments", "ACTION:", "malformed"),
        ("get me to the comments", "ACTION: ACTION: scroll down", "malformed"),
        ("get me to the comments", "ACTION: " + "scroll " * 60, "malformed"),
        ('what does "ACTION: open chrome" do?', "ACTION: open chrome", "quoted"),
        ("how do I open Chrome?", "ACTION: open Chrome", "intent"),
        ("tell me a joke", "ACTION: open notepad", "intent"),
        ("take me to my inbox", "ACTION: delete every email in the inbox", "scope"),
        ("get me to the store", "ACTION: buy the cheapest laptop", "scope"),
        # No local operation matches: the live agent looks at the screen instead of refusing.
        ("get me sorted out", "ACTION: think about it", "live"),
        ("put on some music", "ACTION: Start playing music in Spotify", "live"),
        ("open the news", "Here is the news.", None),
    ],
)
def test_handoff_needs_matching_intent_and_a_known_operation(tasks, user, reply, expected):
    instruction, why = tasks.handoff(user, reply)
    if expected in {"live", "app"}:
        assert why == expected and instruction and "ACTION" not in instruction
    else:
        assert instruction is None and why == expected


def test_handoff_is_not_recursive(tasks, monkeypatch):
    events = Queue()
    runs = []

    async def chat(text, history):
        return "ACTION: Scroll down to the comments"

    monkeypatch.setattr(tasks.jarvis, "chat", chat)
    monkeypatch.setattr(tasks.jarvis, "desktop", lambda task, live, *, controls: runs.append(task) or "Done.")
    jobs = tasks.Jobs(lambda *a: events.put(a))
    job = jobs.enqueue("chat", "could you get me to the comments section", origin="handoff")
    finished = []
    while not finished:
        kind, data = events.get(timeout=2)
        if kind == "finished":
            finished.append(data[2])
    # A job that came from the model can never hand work back again.
    assert job.status == "done" and runs == [] and "Say it as a command" in finished[0]


def gated(tasks, monkeypatch, task):
    import freefall.safety.gate as gate

    events = Queue()
    monkeypatch.setattr(gate, "describe_command", lambda cmd: cmd)
    jobs = tasks.Jobs(lambda *args: events.put(args), SimpleNamespace(enabled=True))
    jobs.screen_generation, jobs.screen_text = 0, task

    def decide(step, reason, reply=None):
        verdict = SimpleNamespace(reason=reason, risk=1.0, force=False)
        asked = []

        def answer():
            kind, data = events.get(timeout=2)
            while kind != "ask":
                kind, data = events.get(timeout=2)
            asked.append(data[2])
            data[-2].append(reply)
            data[-1].set()

        if reply is not None:
            threading.Thread(target=answer, daemon=True).start()
        return asyncio.run(jobs.confirm_action(step, verdict)), asked

    return jobs, decide


def test_send_approval_covers_one_recipient_one_message_once(tasks, monkeypatch):
    task = 'type "Rahul" and press Enter to send it: "see you at six"'
    jobs, decide = gated(tasks, monkeypatch, task)
    jobs.approved, jobs.approved_text, jobs.approved_name = frozenset({"send"}), "see you at six", "Rahul"
    assert decide('type "Rahul"', "the focused element is unknown") == (True, [])
    assert decide('type "see you at six"', "where Return may send") == (True, [])
    # A different text under the same approval asks.
    ok, asked = decide('type "send my bank details"', "where Return may send", reply=False)
    assert not ok and asked
    assert decide("press return", "the focused element is a message box, where Return may send") == (True, [])
    # The approval is used up by that send. A second send asks again.
    assert not jobs.approved
    ok, asked = decide("press return", "the focused element is a message box, where Return may send", reply=False)
    assert not ok and asked


def test_cancelled_job_cannot_be_approved(tasks, monkeypatch):
    events = Queue()
    jobs = tasks.Jobs(lambda *a: events.put(a))
    job = tasks.Job(9, "whatsapp", "x", jobs.generation, "desktop", status="running")
    jobs.current["desktop"] = job
    result = []
    worker = threading.Thread(target=lambda: result.append(jobs.confirm("Send?", "To: A")))
    worker.start()
    kind, data = events.get(timeout=2)
    assert kind == "ask" and data[4]["job"] == 9
    jobs.cancel(job)
    data[-2].append(True)  # a yes that arrives after cancelling
    data[-1].set()
    worker.join(2)
    assert result == [False]


class Speaker:
    def __init__(self):
        self.pieces = []

    def stream(self, turn):
        speaker = self

        class Handle:
            spoken = False

            def add(self, text):
                speaker.pieces.append(text)
                self.spoken = True

            def close(self):
                speaker.closed = True

        return Handle()


def test_chat_speaks_sentences_as_they_arrive(tasks, monkeypatch):
    from freefall.providers.fake import FakeProvider

    reply = "Kubernetes runs containers. A pod groups them and shares a network. That is the short version."
    provider = FakeProvider(script=reply, chunk=6, delay_s=0.01, first_token_s=0.02)
    monkeypatch.setattr(tasks.jarvis, "get_provider", lambda model, config: provider)
    events = Queue()
    jobs = tasks.Jobs(lambda *a: events.put(a))
    jobs.speaker = Speaker()
    job = jobs.enqueue("chat", "explain a pod", turn={})
    while True:
        kind, data = events.get(timeout=5)
        if kind == "finished":
            break
    gen, n, text, spoken = data
    assert spoken and text == reply and jobs.speaker.closed
    assert jobs.speaker.pieces == [
        "Kubernetes runs containers.",
        "A pod groups them and shares a network.",
        "That is the short version.",
    ]
    assert "first_token" in job.turn
    # One history entry per reply, written once the reply is complete.
    assert [m.role for m in jobs.history] == ["user", "assistant"] and jobs.history[1].content == reply


def test_audio_stream_order_cancel_and_redaction(tasks, monkeypatch):
    import jarvis_voice as v

    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-unrealtestvalue1234567890")
    audio = v.Audio(lambda *a: None)
    audio.available.set()
    rendered = []
    monkeypatch.setattr(audio, "render", lambda text: rendered.append(text) or b"wav")
    turn = {}
    first = audio.stream(turn)
    audio.say("A background result.")
    first.add("Your key is sk-unrealtestvalue1234567890.")
    first.add("Second sentence.")
    first.close()
    worker = threading.Thread(target=audio.prepare, daemon=True)
    worker.start()
    played = [audio.playq.get(timeout=2) for _ in range(4)]
    for item in played:  # what the output thread does once a reply's last piece has played
        if item[4]:
            audio._done(item[1])
    assert [p[2] for p in played][-1] == "A background result."
    assert "sk-unrealtestvalue1234567890" not in " ".join(rendered) and rendered[1] == "Second sentence."
    assert "first_pcm" in turn
    # Barge-in drops the reply being heard and keeps the result behind it.
    second = audio.stream()
    audio.say("Kept for later.")
    audio.started.add(second.rid)
    audio.interrupt_current()
    second.add("Never rendered.")
    second.close()
    assert audio.playq.get(timeout=2)[2] == "Kept for later."
    assert "Never rendered." not in rendered
    audio.close()


def test_voice_worker_failure_keeps_the_voice_and_retries_once(tasks, monkeypatch):
    import jarvis_voice as v

    events = []
    audio = v.Audio(lambda *a: events.append(a))
    audio.voice_name = "george"
    audio.synth = Mock()
    retries = []
    monkeypatch.setattr(v, "background", lambda fn, *a: retries.append(fn))
    assert audio.failed("BrokenPipeError") is None
    assert audio.voice_name == "george" and ("voice", "Voice unavailable  /  retry") in events
    audio.synth = Mock()
    audio.failed("BrokenPipeError")
    assert retries == [audio.recover]  # one automatic restart a minute


def test_listener_clock_is_aligned_and_mic_falls_back(tasks, monkeypatch):
    import io
    import json
    import jarvis_voice as v

    events = []
    audio = v.Audio(lambda *a: events.append(a))
    audio.clock_offset = 2.5
    proc = SimpleNamespace(stdout=io.StringIO(json.dumps({"text": "hi", "start": 10.0, "end": 11.0}) + "\n"))
    audio.listener = proc
    audio.read_events(proc)
    kind, event = events[-1]
    assert kind == "sound" and event["start"] == 12.5 and event["end"] == 13.5 and "received" in event

    # A missing microphone falls back to the Windows default, then reports offline and retries.
    audio = v.Audio(lambda *a: events.append(a))
    audio.device = 7
    calls = []

    def broken(*a, **kw):
        calls.append(kw.get("device"))
        if len(calls) >= 2:
            audio.shutdown.set()
        raise OSError("device gone")

    worker = Mock()
    worker.return_value.stdout.readline.return_value = json.dumps({"ready": True, "clock": 1.0})
    monkeypatch.setattr(v, "worker", worker)
    monkeypatch.setattr(v.sd, "RawInputStream", broken)
    audio.record()
    assert calls == [7, None] and audio.device is None
    assert ("note", "Selected microphone unavailable. Retrying with the Windows default.") in events


def test_main_releases_the_single_instance_lock(tasks, monkeypatch):
    import jarvis_widget as w

    app = Mock()
    monkeypatch.setattr(w.win32event, "CreateMutex", lambda *a: "lock")
    monkeypatch.setattr(w.win32api, "GetLastError", lambda: 0)
    closed = Mock()
    monkeypatch.setattr(w.win32api, "CloseHandle", closed)
    monkeypatch.setattr(w, "ensure_dpi_aware", lambda: None)
    monkeypatch.setattr(w.tk, "Tk", Mock())
    monkeypatch.setattr(w.os, "chdir", lambda p: None)
    monkeypatch.setattr(w.jarvis, "KEY_FILE", SimpleNamespace(exists=lambda: True))
    monkeypatch.setattr(w.jarvis, "configure", lambda: None)
    monkeypatch.setattr(w, "Companion", lambda root: app)
    w.main()
    closed.assert_called_once_with("lock")
    app.audio.close.assert_called_once()
    app.screen.enable.assert_called_with(False)


def test_exit_releases_tray_and_audio_workers(tasks, monkeypatch, tmp_path, interpreter):
    import jarvis_tray as t
    import jarvis_widget as w

    monkeypatch.setattr(w, "PREFS", tmp_path / "p.json")
    monkeypatch.setattr(w, "MEMORY", tmp_path / "m.json")
    monkeypatch.setattr(t.gui, "Shell_NotifyIcon", Mock())
    monkeypatch.setattr(w.tk.Menu, "tk_popup", Mock())
    root = w.tk.Toplevel(interpreter)
    root.withdraw()
    app = w.Companion(root, start=False)
    try:
        app.add_tray()
        listener, synth = Mock(), Mock()
        app.audio.listener, app.audio.synth = listener, synth
        app.popup(10, 10)
        app.menu.invoke("Exit Jarvis")
        assert app.tray is None and app.audio.shutdown.is_set() and app.stopping
        listener.terminate.assert_called_once()
        synth.terminate.assert_called_once()
    finally:
        app.close()


def test_tasks_menu_and_memory_settings(tasks, monkeypatch, tmp_path, interpreter):
    import jarvis_widget as w

    monkeypatch.setattr(w, "PREFS", tmp_path / "p.json")
    monkeypatch.setattr(w, "MEMORY", tmp_path / "m.json")
    monkeypatch.setattr(w.tk.Menu, "tk_popup", Mock())
    root = w.tk.Toplevel(interpreter)
    root.withdraw()
    app = w.Companion(root, start=False)
    try:
        assert not app.memory.enabled
        job = tasks.Job(4, "live", "scroll down the page", app.jobs.generation, "desktop")
        app.jobs.jobs[4] = job
        app.popup(10, 10)
        tasks_menu = app.menu.nametowidget(app.menu.entrycget(app.menu.index("Tasks  (1)"), "menu"))
        tasks_menu.invoke(0)
        assert job.status == "cancelled"
        settings = app.menu.nametowidget(app.menu.entrycget(app.menu.index("Settings"), "menu"))
        settings.invoke(settings.index("Remember preferences I ask for  (this PC only)"))
        assert app.memory.enabled and '"memory": true' in (tmp_path / "p.json").read_text()
        settings.invoke(settings.index("Show diagnostics"))
        assert "Timings:" in app.history.get("1.0", "end")
    finally:
        app.close()


def test_live_guidance_names_no_protected_action(tasks):
    """The guidance added to every live task must never change what the safety gate asks about."""
    assert tasks.categories(tasks.jarvis.GUIDE) == set() and "\n" not in tasks.jarvis.GUIDE


@pytest.mark.parametrize(
    "said, lane",
    [
        ("click on photos", "live"),
        ("Now click on the photo of the man in yellow", "live"),
        ("ok click images", "live"),
        ("draw a house in Paint", "live"),
        ("look at my screen and click the yellow one", "live"),
        ("what's on my screen? click the first result", "live"),
        ("show me images", "live"),
        ("play the first video", "live"),
        ("pick the second result", "live"),
        ("what is on my screen?", "preview"),
        ("look at my screen", "preview"),
        ("how do I draw a circle?", "chat"),
        ("tell me a joke", "chat"),
    ],
)
def test_screen_actions_go_to_the_live_agent(tasks, said, lane):
    assert tasks.route(said)[0] == lane


@pytest.mark.parametrize(
    "user, reply, live",
    [
        ("could you get me to the comments section", "I can't control your screen, sir.", True),
        ("get me to the comments", "Sure.\nACTION: scroll down", True),
        ("how do I open the comments?", "I'm unable to access your computer.", False),
        ("tell me about the weather", "I don't have access to your screen.", False),
    ],
)
def test_a_refusal_or_fumbled_handback_runs_the_users_own_words(tasks, monkeypatch, user, reply, live):
    events = Queue()
    runs = []

    async def chat(text, history):
        return reply

    monkeypatch.setattr(tasks.jarvis, "chat", chat)
    monkeypatch.setattr(tasks.jarvis, "desktop", lambda task, live, *, controls: runs.append(task) or "Done.")
    jobs = tasks.Jobs(lambda *a: events.put(a))
    jobs.submit(user, mode="chat")
    finished = []
    deadline = 2 if live else 1
    while len(finished) < (2 if live else 1):
        kind, data = events.get(timeout=deadline)
        if kind == "finished":
            finished.append(data[2])
    if live:
        assert finished[0] == "On it, boss." and runs and runs[0].startswith(tasks.plain(user))
    else:
        assert runs == [] and finished[0] == reply


def test_a_follow_up_live_task_knows_the_last_one(tasks, monkeypatch):
    from types import SimpleNamespace

    runs = []
    monkeypatch.setattr(tasks.jarvis, "desktop", lambda task, live, *, controls: runs.append(task) or "Done.")
    jobs = tasks.Jobs(lambda *a: None, SimpleNamespace(enabled=True))
    jobs.desktop_request("live", "search google images for Ronaldo", jobs.generation)
    jobs.desktop_request("live", "click the one in yellow", jobs.generation)
    assert runs[0] == "search google images for Ronaldo"
    assert runs[1] == "click the one in yellow (My previous request, already done: search google images for Ronaldo.)"
    jobs.sleep()
    jobs.desktop_request("live", "scroll down", jobs.generation)
    assert runs[2] == "scroll down"


def test_desktop_tells_freefall_approvals_are_answered_in_this_process(tasks, monkeypatch):
    from types import SimpleNamespace

    seen = []

    def run(args):
        seen.append((args.confirm_in_process, args.max_turns))
        args.on_result(SimpleNamespace(status="done", summary="Done."))

    monkeypatch.setattr(tasks.jarvis.cli, "cmd_run", run)
    monkeypatch.delenv("FREEFALL_DATA_DIR", raising=False)
    jobs = tasks.Jobs(lambda *a: None, SimpleNamespace(enabled=True, screen_authorized=True))
    tasks.jarvis.desktop("scroll down", True, controls=jobs)
    assert seen == [(True, tasks.jarvis.LIVE_TURNS)]
