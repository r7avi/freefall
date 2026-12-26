"""The 72-effect catalog, the Director's event handling, privacy rules and the renderer lifecycle.

Offline: fake Windows, fake clock, no network, no real input and no live desktop changes.
"""

import hashlib
import math
import re
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from cursorfx import scenes, themes  # noqa: E402
from cursorfx.core import CATALOG, ORDER, ROWS, Live, Paint, find  # noqa: E402
from cursorfx.director import Director, Metrics, Settings  # noqa: E402
from cursorfx.fakes import FakeApi  # noqa: E402
from cursorfx.guard import Guard  # noqa: E402
from cursorfx.host import sanitize  # noqa: E402

SPECS = sorted(CATALOG.values(), key=lambda s: (ORDER.index(s.theme), s.row))


def render(spec, t, live):
    p = Paint(0, 0, scenes.W, scenes.H, ss=1)
    p.ps = 32
    scenes.draw(spec, live, t, p)
    return p, p.compose()


def digest(img):
    return hashlib.sha256(img.tobytes()).hexdigest()


# Manifest


def test_manifest_has_all_72_unique_ids():
    m = themes.manifest()
    assert len(m) == 72 and themes.complete()
    assert len({e["id"] for e in m}) == 72
    for theme in ORDER:
        assert sorted(e["row"] for e in m if e["theme"] == theme) == list(range(1, 19))
    for e in m:
        assert re.fullmatch(rf"{e['theme']}\.{e['row']:02d}\.{ROWS[e['row']][0]}", e["id"])
        assert e["trigger"] and e["design"] and e["curve"] and e["cleanup"]


def test_manifest_file_is_current():
    from cursorfx import manifest

    assert manifest.PATH.read_text(encoding="utf-8") == manifest.text(), "run scripts/cursorfx/manifest.py"


def test_every_design_is_distinct():
    designs = [s.design for s in SPECS]
    assert len(set(designs)) == 72
    for row in ROWS:  # the same row differs across themes in drawing code, not just colour
        fns = {find(t, row).draw.__code__.co_code for t in ORDER}
        assert len(fns) == 4


def test_durations_follow_the_timing_guide():
    for s in SPECS:
        ms = s.duration * 1000
        if s.row in {2, 3, 12}:
            assert 80 <= ms <= 230, s.id  # trails
        elif s.row == 18:
            assert 300 <= ms <= 500, s.id  # rare completion flourish
        elif s.row == 1:
            assert 300 <= ms <= 600, s.id  # slow idle fade
        else:
            assert 120 <= ms <= 460, s.id


# Rendering


@pytest.mark.parametrize("spec", SPECS, ids=[s.id for s in SPECS])
def test_effect_renders_deterministic_changing_bounded_frames(spec):
    hold, end = scenes.timeline(spec)
    times = [
        hold * 0.5 if spec.continual else end * 0.15,
        (hold + end) / 2 if spec.continual else end * 0.5,
        end * 0.85 if not spec.continual else hold + (end - hold) * 0.6,
    ]
    if spec.row == 1:
        times = [0.5, 1.0, 1.5]  # idle draws during its breath; its fade may already be clear
    frames = []
    for t in times:
        a = render(spec, t, scenes.instance(spec, seed=5))[1]
        b = render(spec, t, scenes.instance(spec, seed=5))[1]
        assert digest(a) == digest(b), "same seed and time must give the same frame"
        assert a.split()[3].getbbox() is not None or max(a.split()[0].getextrema()) > 0, f"empty frame at {t}"
        frames.append(digest(a))
    assert len(set(frames)) >= 2, "geometry must change over time"
    live = scenes.instance(spec, seed=5)
    if spec.continual:
        live.end = hold
    assert live.progress(end + 0.01)[1], "the effect must finish"
    p, img = render(spec, end + 0.05, scenes.instance(spec, seed=5))
    assert p.marks == 0, "a finished effect draws nothing"


def test_theme_contact_sheets_render(tmp_path):
    for theme in ORDER:
        sheet = scenes.theme_sheet(theme, dark=theme != "rubber", count=3)
        assert sheet.size == (scenes.W * 3, scenes.H * 18)
        assert len(sheet.resize((60, 360)).getcolors(100000) or []) > 20
        sheet.save(tmp_path / f"{theme}.png")


# Director: event streams (fake clock)


@pytest.fixture
def d():
    director = Director(
        Settings(theme="solar"), Metrics(double_time=0.5, double_cx=2, double_cy=2, drag_cx=2, drag_cy=2)
    )
    director.pointer(0.0, 100, 100)
    return director


def rows(director):
    return [e.spec.row for e in director.effects]


def sweep(director, t0, x0, y0, dx, dy, steps, dt=1 / 60):
    t = t0
    for i in range(steps):
        t = t0 + i * dt
        director.pointer(t, x0 + dx * i, y0 + dy * i)
        director.render(t)
    return t


def test_click_press_then_release(d):
    d.event(1.0, "down", 100, 100)
    assert rows(d) == [7]
    d.event(1.08, "up", 100, 100)
    assert 8 in rows(d)


def test_double_click_inside_threshold_replaces_the_pair(d):
    d.event(1.0, "down", 100, 100)
    d.event(1.06, "up", 100, 100)
    d.event(1.2, "down", 101, 100)
    assert rows(d) == [9]
    assert d.event(1.26, "up", 101, 100) is None
    assert rows(d) == [9]


def test_slow_or_distant_second_click_is_not_a_double(d):
    d.event(1.0, "down", 100, 100)
    d.event(1.05, "up", 100, 100)
    d.event(1.7, "down", 100, 100)  # after the double-click time
    assert 9 not in rows(d)
    d.event(3.0, "down", 100, 100)
    d.event(3.05, "up", 100, 100)
    d.event(3.1, "down", 140, 100)  # outside the double-click rectangle
    assert 9 not in rows(d)


def test_duplicate_reports_of_one_press_play_once(d):
    d.event(1.0, "down", 100, 100, source="user")
    assert d.event(1.02, "down", 101, 100, source="host") is None
    assert rows(d) == [7]


def test_rapid_clicks_stay_within_the_budget(d):
    for i in range(200):
        d.event(1 + i * 0.07, "down", 100 + i * 9, 100)
        d.event(1 + i * 0.07 + 0.03, "up", 100 + i * 9, 100)
    assert len(d.effects) <= 28
    assert sum(e.spec.cost for e in d.effects) <= d.settings.budget


def test_long_drag_then_drop(d):
    d.event(1.0, "down", 100, 100)
    t = sweep(d, 1.0, 100, 100, 3, 1, 400)
    drag = [e for e in d.effects if e.spec.row == 12]
    assert drag and drag[0].end is None and 7 not in rows(d)
    assert len(d.press.path) <= 48
    d.event(t + 0.01, "up", 100 + 3 * 399, 100 + 399)
    assert 13 in rows(d) and drag[0].end is not None
    for k in range(30):
        d.render(t + 0.02 + k / 60)
    assert 12 not in rows(d), "the drag effect stops once the button is up"


def test_fast_sweep_trail_dissolves_at_rest(d):
    t = sweep(d, 1.0, 0, 500, 40, 0, 30)  # 2400 px/s
    assert 3 in rows(d)
    for k in range(40):
        d.pointer(t + k / 60, 0 + 40 * 29, 500)
        d.render(t + k / 60)
    assert not {2, 3} & set(rows(d))


def test_slow_travel_uses_the_slow_trail(d):
    sweep(d, 1.0, 0, 500, 5, 0, 40)  # 300 px/s
    assert 2 in rows(d) and 3 not in rows(d)


def test_teleport_breaks_the_trail(d):
    sweep(d, 1.0, 0, 500, 10, 0, 20)
    d.pointer(2.0, 3000, 500, teleport_px=1000)
    assert not d.effects and len(d.samples) == 1


def test_sharp_turn_and_sudden_stop(d):
    t = sweep(d, 1.0, 100, 500, 30, 0, 12)
    t = sweep(d, t + 1 / 60, 100 + 30 * 11, 500, 0, 30, 8)
    assert 4 in rows(d)
    x, y = 100 + 30 * 11, 500 + 30 * 7
    for k in range(10):
        d.pointer(t + (k + 1) / 60, x, y)
    assert 5 in rows(d)


def test_idle_starts_at_rest_and_stops_on_movement(d):
    for k in range(100):
        d.pointer(1 + k / 60, 100, 100)
        d.render(1 + k / 60)
    idle = [e for e in d.effects if e.spec.row == 1]
    assert idle
    d.pointer(2.8, 160, 100)
    assert idle[0].end is not None


def test_reduced_motion_skips_idle_and_turn_flourishes():
    d = Director(Settings(reduced=True))
    d.pointer(0, 100, 100)
    for k in range(120):
        d.pointer(1 + k / 60, 100, 100)
        d.render(1 + k / 60)
    assert 1 not in rows(d)


def test_typing_word_submit_and_disabled_typing(d):
    caret = (300, 200, 301, 216)
    d.event(1.0, "type", rect=caret)
    d.event(1.05, "type", rect=caret)
    assert rows(d) == [14] and d.effects[0].count == 2
    d.event(1.3, "word", rect=caret)
    assert 15 in rows(d)
    d.event(1.5, "submit", rect=(200, 195, 420, 222), x=420, y=208)
    assert 16 in rows(d)
    off = Director(Settings(typing=False))
    assert off.event(1.0, "type", 10, 10, rect=caret) is None and not off.effects


def test_button_activation_morphs_the_release(d):
    d.event(1.0, "down", 100, 100)
    d.event(1.05, "up", 100, 100)
    d.event(1.1, "invoke", 100, 100, rect=(60, 80, 160, 120))
    assert 8 not in rows(d) and 17 in rows(d)


def test_hover_needs_bounds_and_plays_once_per_target(d):
    assert d.event(1.0, "hover", 100, 100) is None
    assert d.event(1.0, "hover", 100, 100, rect=(60, 80, 160, 120))
    assert d.event(1.2, "hover", 100, 100, rect=(60, 80, 160, 120)) is None


def test_right_click_wheel_and_verified(d):
    d.event(1.0, "up", 100, 100, button="right")
    assert 10 in rows(d)
    d.event(2.0, "wheel", 100, 100, delta=120)
    d.event(2.03, "wheel", 100, 100, delta=120)
    wheel = [e for e in d.effects if e.spec.row == 11]
    assert len(wheel) == 1 and wheel[0].count == 2
    assert d.event(3.0, "verified", 100, 100)
    assert d.event(3.2, "verified", 100, 100) is None  # one flourish per success


def test_theme_switch_is_immediate(d):
    sweep(d, 1.0, 0, 500, 5, 0, 20)
    d.set_theme("storm")
    d.event(2.0, "down", 10, 10)
    assert d.effects[-1].spec.theme == "storm"


def test_retire_clears_everything_for_display_changes(d):
    sweep(d, 1.0, 0, 500, 40, 0, 20)
    d.event(1.4, "down", 10, 10)
    d.retire()
    assert not d.effects and not d.samples


def test_frames_are_clipped_to_the_monitor(d):
    d.clip = (0, 0, 1920, 1080)
    d.event(1.0, "up", 1915, 1075, button="left")
    d.press = None
    d.event(1.1, "verified", 1915, 1075)
    drawn = d.render(1.15, clip=(0, 0, 1920, 1080))
    assert drawn is not None
    area = drawn[1]
    assert area[2] <= 1920 and area[3] <= 1080


# Privacy and sanitizing


def test_sanitize_keeps_only_kinds_numbers_and_rectangles():
    assert sanitize("type", x=1.4, y=2.6) == {"op": "event", "kind": "type", "x": 1, "y": 3}
    assert sanitize("keylog") is None
    msg = sanitize("down", x=5, y=5, button="left; rm", rect=("1", 2, 30, 40))
    assert msg == {"op": "event", "kind": "down", "x": 5, "y": 5, "rect": [1, 2, 30, 40]}
    assert sanitize("wheel", delta=10**9)["delta"] == 1200


def test_jarvis_typing_never_carries_text():
    sys.path.insert(0, str(SCRIPTS))
    import jarvis_tasks
    from freefall.act.events import OSEvent

    events = jarvis_tasks.visual_events(OSEvent("unicode", text="secret password here"))
    assert events == [("type", {}), ("word", {})]
    assert "secret" not in repr(events)
    click = jarvis_tasks.visual_events(OSEvent("mouse_down", 10, 20, button="left"))
    assert click == [("down", {"x": 10, "y": 20, "button": "left"})]


def test_engine_has_no_network_injection_or_capture():
    banned = re.compile(
        r"\b(SendInput|keybd_event|mouse_event|SetCursorPos|httpx|urllib|socket|requests|mss|BitBlt|ImageGrab)\b"
    )
    for path in (SCRIPTS / "cursorfx").rglob("*.py"):
        if path.name in {"crashtest.py"}:
            continue
        text = path.read_text(encoding="utf-8")
        code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
        code = re.sub(r'"""[\s\S]*?"""', "", code)
        assert not banned.search(code), f"{path.name}: {banned.search(code).group()}"


@pytest.mark.skipif(sys.platform != "win32", reason="accessibility rules use Windows constants")
def test_sensitive_and_unknown_fields_get_no_typing_effects():
    from cursorfx.a11y import ES_PASSWORD, ROLE_PUSHBUTTON, ROLE_TEXT, STATE_PROTECTED, classify

    assert classify("Edit", ES_PASSWORD, None, 0, "") is None
    assert classify("Chrome_WidgetWin_1", None, ROLE_TEXT, STATE_PROTECTED, "Password") is None
    for name in ("Password", "PIN", "Card number", "CVV", "One-time code", "Email address", "Sign in"):
        assert classify("Edit", 0, ROLE_TEXT, 0, name) is None, name
    assert classify("Button", None, ROLE_PUSHBUTTON, 0, "OK") is None
    assert classify("DirectUIHWND", None, None, 0, "") is None  # unknown control
    assert classify("Edit", 0, ROLE_TEXT, 0, "Search") == "search"
    assert classify("Edit", 0, None, 0, "") == "text"


def test_executor_reports_only_posted_live_events():
    import asyncio

    from freefall.act.events import OSEvent
    from freefall.act.executor import ExecResult, Executor
    from freefall.clock import SessionClock

    class Backend:
        def __init__(self):
            self.posted = []

        def post(self, ev):
            if ev.kind == "mouse_up":
                raise OSError("blocked")
            self.posted.append(ev)

    seen = []
    ex = Executor(Backend(), SessionClock(), live=True)
    ex.on_posted = lambda ev: seen.append(ev.kind) or (_ for _ in ()).throw(RuntimeError("observer bug"))
    from types import SimpleNamespace

    res = ExecResult(command=SimpleNamespace(verb="click"))
    res.events = [
        OSEvent("mouse_move", 1, 1),
        OSEvent("mouse_down", 1, 1, button="left"),
        OSEvent("mouse_up", 1, 1, button="left"),
    ]

    async def go():
        await ex._post_events(res)

    with pytest.raises(OSError):
        asyncio.run(go())
    assert seen == ["mouse_move", "mouse_down"]  # the failed post was never reported
    dry = Executor(Backend(), SessionClock(), live=False)
    dry.on_posted = lambda ev: seen.append("dry")
    res.events = [OSEvent("mouse_move", 1, 1)]
    asyncio.run(dry._post_events(res))
    assert "dry" not in seen


# Guard decisions (fake clock)


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_guard_restores_on_a_stalled_renderer():
    api, clock = FakeApi(), Clock()
    g = Guard(api, owner=42, stall=5, clock=clock)
    assert g.handle({"op": "arm"}) == {"ok": "armed"}
    api.roles[32512] = (0, 0, 32, 32, "res-themed")
    clock.t = 3
    g.handle({"op": "hb"})
    clock.t = 7
    assert g.check() is None
    clock.t = 8.5
    reply = g.check()
    assert reply["ok"] == "restored" and reply["why"] == "renderer stalled"
    assert api.roles == api.scheme and g.done
    g.close()
    assert api.owned == {}


def test_guard_restores_when_the_renderer_dies_or_leaves():
    api, clock = FakeApi(), Clock()
    g = Guard(api, owner=42, clock=clock)
    g.handle({"op": "arm"})
    api.roles[32512] = (0, 0, 32, 32, "res-themed")
    api.alive[42] = False
    assert g.check()["why"] == "renderer ended"
    g2 = Guard(api, owner=43, clock=clock)
    g2.handle({"op": "arm"})
    api.roles[32513] = (0, 0, 32, 32, "res-themed")
    assert g2.handle({"op": "bye"})["ok"] == "restored"
    assert api.roles == api.scheme


def test_guard_disarm_repairs_what_the_renderer_missed():
    api = FakeApi()
    g = Guard(api, owner=1, clock=Clock())
    g.handle({"op": "arm"})
    api.roles[32649] = (0, 0, 32, 32, "res-themed-hand")
    assert g.handle({"op": "disarm"}) == {"ok": "disarmed"}
    assert api.roles == api.scheme


def test_guard_release_leaves_a_new_user_scheme_alone():
    api = FakeApi()
    g = Guard(api, owner=1, clock=Clock())
    g.handle({"op": "arm"})
    api.user_changes_scheme()
    g.handle({"op": "release"})
    g.close()
    assert all(v[4].startswith("new-") for v in api.roles.values())


# Renderer lifecycle with fakes


class FakeGuard:
    def __init__(self, ok=True):
        self.ok, self.armed, self.beats, self.closed = ok, False, 0, False

    def arm(self):
        self.armed = self.ok
        return {"ok": "armed"} if self.ok else {"error": "helper failed"}

    def beat(self):
        self.beats += 1
        return not self.closed

    def disarm(self):
        self.armed = False

    def release(self):
        self.armed = False

    def close(self):
        self.closed = True


def lifecycle(api, guard=None, tmp=None):
    from cursorfx.renderer import Lifecycle

    out = []
    life = Lifecycle(api, lambda **m: out.append(m), guard_factory=lambda hotkey: guard or FakeGuard(), folder=tmp)
    return life, out


@pytest.mark.skipif(sys.platform != "win32", reason="renderer module needs Windows")
def test_lifecycle_start_stop_and_repeated_toggles(tmp_path):
    api = FakeApi()
    life, out = lifecycle(api, tmp=tmp_path)
    for i in range(10):
        assert life.start(ORDER[i % 4], 32)
        assert life.mode == "themed" and api.themed()
        life.stop()
        assert not api.themed()
    life.close()
    assert api.owned == {}
    assert out[-1]["status"] == "themed"


@pytest.mark.skipif(sys.platform != "win32", reason="renderer module needs Windows")
def test_lifecycle_without_a_guard_never_replaces_the_cursor(tmp_path):
    api = FakeApi()
    life, out = lifecycle(api, FakeGuard(ok=False), tmp_path)
    assert life.start("solar", 32) is False
    assert life.mode == "trail" and not api.themed()
    assert ("set", 32512) not in api.calls
    assert "unavailable" in out[-1]["detail"]


@pytest.mark.skipif(sys.platform != "win32", reason="renderer module needs Windows")
def test_lifecycle_failed_theme_swap_restores_windows_pointer(tmp_path):
    api = FakeApi()
    life, _ = lifecycle(api, tmp=tmp_path)
    life.start("solar", 32)
    api.fail_set = {32649}
    assert life.start("storm", 32) is False
    assert life.mode == "trail" and not api.themed()
    life.close()
    assert api.owned == {}


@pytest.mark.skipif(sys.platform != "win32", reason="renderer module needs Windows")
def test_lifecycle_pauses_for_lock_and_protected_desktops(tmp_path):
    api = FakeApi()
    life, _ = lifecycle(api, tmp=tmp_path)
    life.start("gale", 32)
    life.pause("session")
    life.pause("protected desktop")
    assert not api.themed()
    life.resume("session")
    assert not api.themed()  # still on a protected desktop
    life.resume("protected desktop")
    assert api.themed() and life.mode == "themed"
    life.close()


@pytest.mark.skipif(sys.platform != "win32", reason="renderer module needs Windows")
def test_lifecycle_yields_to_a_new_scheme_and_to_a_lost_guard(tmp_path):
    api = FakeApi()
    guard = FakeGuard()
    life, _ = lifecycle(api, guard, tmp_path)
    life.start("solar", 32)
    api.user_changes_scheme()
    assert life.check() is False and life.mode == "trail"
    assert all(v[4].startswith("new-") for v in api.roles.values())
    life2, _ = lifecycle(api, FakeGuard(), tmp_path)
    life2.start("rubber", 32)
    life2.guard.closed = True
    life2.heartbeat()
    assert life2.mode == "trail" and not api.themed()


@pytest.mark.skipif(sys.platform != "win32", reason="renderer module needs Windows")
def test_high_contrast_keeps_the_windows_pointer(tmp_path):
    api = FakeApi()
    api.contrast = True
    life, out = lifecycle(api, tmp=tmp_path)
    assert life.start("solar", 32) is False and not api.themed()
    assert "High contrast" in out[-1]["detail"]


# Displays


@pytest.mark.skipif(sys.platform != "win32", reason="renderer module needs Windows")
@pytest.mark.parametrize("scale,size", [(1.0, 32), (1.25, 40), (1.5, 48), (2.0, 64)])
def test_pointer_size_follows_dpi(scale, size):
    from cursorfx.renderer import pointer_size

    api = FakeApi(monitors=[(0, 0, 2560, 1440, scale, True)])
    assert pointer_size(api, 1.0) == size
    assert pointer_size(api, 1.25) >= size


@pytest.mark.skipif(sys.platform != "win32", reason="renderer module needs Windows")
def test_monitors_with_negative_origins_and_portrait():
    from cursorfx.renderer import monitor_at

    mons = [(-1080, -400, 0, 1520, 1.5, False), (0, 0, 2560, 1440, 1.25, True), (2560, 0, 4480, 1080, 1.0, False)]
    assert monitor_at(mons, -500, 1000)[4] == 1.5
    assert monitor_at(mons, 100, 100)[5] is True
    assert monitor_at(mons, 3000, 500)[4] == 1.0
    assert monitor_at(mons, 9000, 9000)[0] == 2560  # off every screen: the nearest one


def test_scales_draw_proportionally():
    spec = find("solar", 8)
    sizes = []
    for z in (1.0, 1.25, 1.5, 2.0):
        live = scenes.instance(spec, seed=3, scale=z)
        p = Paint(0, 0, round(scenes.W * z), round(scenes.H * z), scale=z, ss=1)
        p.ps = round(32 * z)
        scenes.draw(spec, live, 0.12, p)
        box = p.compose().split()[3].getbbox()
        sizes.append(box[2] - box[0])
    assert sizes == sorted(sizes) and sizes[-1] >= sizes[0] * 1.6


def test_live_instances_are_replayable():
    spec = find("storm", 3)
    a, b = scenes.instance(spec, seed=9), scenes.instance(spec, seed=9)
    assert [a.rand(i) for i in range(5)] == [b.rand(i) for i in range(5)]
    assert isinstance(a, Live) and not math.isnan(a.rand(1))


@pytest.mark.skipif(sys.platform != "win32", reason="Windows structures")
def test_raw_mouse_layout_matches_windows():
    """RAWMOUSE has 2 bytes of padding before its button union. Without it, clicks read as movement."""
    import ctypes

    from cursorfx import win32

    assert win32.RAWMOUSE.usButtonFlags.offset == 4
    assert win32.RAWMOUSE.usButtonData.offset == 6
    assert win32.RAWMOUSE.ulExtraInformation.offset == 20
    assert ctypes.sizeof(win32.RAWMOUSE) == 24 and ctypes.sizeof(win32.RAWINPUT) == 48


def test_app_icon_file_is_a_valid_multi_size_ico():
    import struct

    from cursorfx import art

    data = art.ico_file([art.app_icon("gale", n) for n in (16, 32, 48)])
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    assert (reserved, kind, count) == (0, 1, 3)
    sizes = [data[6 + 16 * i] for i in range(3)]
    assert sizes == [16, 32, 48]


@pytest.mark.skipif(sys.platform != "win32", reason="tray app is Windows only")
def test_tray_app_saves_settings_without_dropping_other_fields(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace

    from cursorfx import app

    monkeypatch.setattr(app, "HOME", tmp_path)
    monkeypatch.setattr(app, "SETTINGS", tmp_path / "settings.json")
    (tmp_path / "settings.json").write_text(json.dumps({"other": 1, "cursor": {"theme": "storm", "enabled": False}}))
    saved = app.read_settings()
    from cursorfx.controls import load

    prefs = load(saved)
    assert prefs["theme"] == "storm" and prefs["enabled"] is False
    fake = SimpleNamespace(settings=saved, controls=SimpleNamespace(prefs=dict(prefs, theme="rubber")))
    app.App.save(fake)
    data = json.loads((tmp_path / "settings.json").read_text())
    assert data["other"] == 1 and data["cursor"]["theme"] == "rubber"


def test_engine_package_does_not_import_jarvis_or_freefall():
    for path in (SCRIPTS / "cursorfx").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"^\s*(from|import)\s+(jarvis|freefall)", text, re.M), path.name
