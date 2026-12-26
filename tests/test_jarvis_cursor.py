"""Jarvis's Cursor & Effects integration: preferences, the visual bridge and search effects. Offline."""

import json
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows widget")


@pytest.fixture
def mods(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "scripts"))
    import jarvis_cursor
    import jarvis_desktop
    import jarvis_tasks

    monkeypatch.setattr(jarvis_desktop, "_start_apps", {})
    return jarvis_cursor, jarvis_tasks


class Host:
    def __init__(self):
        self.events, self.configs, self.restored, self.stopped = [], [], 0, 0
        self.alive = True

    def start(self, config):
        self.configs.append(config)

    configure = start

    def event(self, kind, **data):
        self.events.append((kind, data))

    def restore(self):
        self.restored += 1
        return True

    def stop(self):
        self.stopped += 1

    def query_stats(self, timeout):
        return None

    def send(self, msg):
        self.events.append(("send", msg))


def test_first_use_defaults_to_solar_comet_and_choices_persist(mods):
    jc, _ = mods
    assert jc.load({})["theme"] == "solar" and jc.load({})["enabled"] is True
    saved = jc.load({"cursor": {"enabled": False, "theme": "storm", "trail": "long", "hotkey": "nope"}})
    assert saved["enabled"] is False and saved["theme"] == "storm"
    assert saved["trail"] == 1.0 and saved["hotkey"] == jc.DEFAULTS["hotkey"]
    assert jc.load({"cursor": {"theme": "franchise"}})["theme"] == "solar"


def test_off_and_restore_and_theme_change(mods):
    jc, _ = mods
    saves, notes, host = [], [], Host()
    c = jc.Cursor(jc.load({}), note=notes.append, save=lambda: saves.append(1), host=host)
    c.start()
    assert host.configs[-1]["theme"] == "solar" and host.configs[-1]["hotkey"]
    c.set("theme", "gale")
    assert host.configs[-1]["theme"] == "gale" and saves
    c.restore()
    assert host.restored == 1 and c.prefs["pointer"] is False
    c.set("enabled", False)
    assert host.stopped == 1
    c.visual("down", x=1, y=2)
    assert host.events == []  # off means no effects


def test_emergency_shortcuts_avoid_escape(mods):
    jc, _ = mods
    for name, combo in jc.HOTKEYS.items():
        if combo:
            assert combo[1] != 0x1B, name
            assert combo[0] & (0x1 | 0x2 | 0x8), f"{name} needs a modifier so typing is never consumed"


def test_direct_search_plays_submit_at_the_orb(mods, monkeypatch):
    jc, tasks = mods
    host = Host()
    c = jc.Cursor(jc.load({}), note=lambda t: None, save=lambda: None, host=host)
    c.orb = (900, 700)
    monkeypatch.setattr(tasks, "launch", lambda *a, **k: None)
    jobs = tasks.Jobs(lambda *a: None)
    jobs.visual = c.visual
    reply = jobs.desktop_request("search", "search google for kubernetes pods", jobs.generation)
    assert "Searching" in reply
    assert host.events == [("submit", {"x": 900, "y": 700})]


def test_executor_events_reach_the_cursor_without_text(mods):
    from freefall.act.events import OSEvent

    jc, tasks = mods
    host = Host()
    c = jc.Cursor(jc.load({}), note=lambda t: None, save=lambda: None, host=host)
    jobs = tasks.Jobs(lambda *a: None)
    jobs.visual = c.visual
    jobs.on_posted(OSEvent("mouse_down", 40, 50, button="left"))
    jobs.on_posted(OSEvent("unicode", text="hunter2 is my password"))
    jobs.on_posted(OSEvent("scroll", 40, 50, dy=-2))
    jobs.verified()
    kinds = [k for k, _ in host.events]
    assert kinds == ["down", "type", "word", "wheel", "verified"]
    assert "hunter2" not in json.dumps(host.events)


def test_widget_save_keeps_unrelated_fields(mods, tmp_path, monkeypatch):
    import jarvis_widget

    prefs = tmp_path / "widget.json"
    prefs.write_text(json.dumps({"x": 5, "y": 6, "future_setting": {"keep": True}}))
    monkeypatch.setattr(jarvis_widget, "PREFS", prefs)

    class Fake:
        x, y, muted, watch_on = 10, 20, False, True
        audio = type("A", (), {"voice_name": "ryan", "device": None})()
        jobs = type("J", (), {"hands_free": True})()
        wake = type("W", (), {"always": True})()
        memory = type("M", (), {"enabled": False})()
        cursor = type("C", (), {"prefs": {"theme": "rubber", "enabled": True}})()

        def line(self, *a):
            raise AssertionError(a)

    jarvis_widget.Companion.save(Fake())
    saved = json.loads(prefs.read_text())
    assert saved["future_setting"] == {"keep": True}
    assert saved["x"] == 10 and saved["cursor"]["theme"] == "rubber"


def test_capture_pauses_effects_only_without_exclusion(mods, monkeypatch):
    jc, tasks = mods
    host = Host()
    c = jc.Cursor(jc.load({}), note=lambda t: None, save=lambda: None, host=host)
    c.capture(True)
    assert host.events == []  # Windows excludes the layer: nothing to do
    c._status({"capture_excluded": False})
    jobs = tasks.Jobs(lambda *a: None)
    jobs.on_capture = c.capture
    monkeypatch.setattr(tasks.jarvis, "desktop", lambda text, live, controls: "done")
    jobs.screen = None
    assert jobs.desktop_request("live", "scroll down", jobs.generation) == "done"
    assert [m["op"] for _, m in host.events] == ["suspend", "resume"]
