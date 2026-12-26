"""Offline tests for the Jarvis parts that need no microphone, speaker or Windows API:
the speech splitter, preference memory and window arrangement against a fake desktop."""

import json
import sys
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import jarvis_memory  # noqa: E402
import jarvis_stream  # noqa: E402
import jarvis_windows  # noqa: E402
from jarvis_windows import Desk, Window  # noqa: E402


def spoken(text, step=3):
    cut = jarvis_stream.Speakable()
    out = []
    for i in range(0, len(text), step):
        out += cut.feed(text[i : i + step])
    return out + cut.finish(), cut.control


@pytest.mark.parametrize("step", [1, 3, 7, 50])
@pytest.mark.parametrize(
    "reply, expected",
    [
        (
            "Paris is the capital. It has 2.1 million people. Dr. Smith agrees, e.g. here.",
            ["Paris is the capital.", "It has 2.1 million people.", "Dr. Smith agrees, e.g. here."],
        ),
        ("Here:\n```python\nprint('hi')\n```\nThat prints hi.", ["Here:", "The code is on screen.", "That prints hi."]),
        ("See https://example.com/a.b?c=d now. Also [docs](https://x.y/z).", ["See link on screen now.", "Also docs."]),
        ("**Bold** and `code` words.", ["Bold and code words."]),
        ("1. First\n2. Second", ["1. First", "2. Second"]),
        ("No full stop at the end", ["No full stop at the end"]),
    ],
)
def test_speakable_pieces_do_not_depend_on_delta_size(reply, expected, step):
    assert spoken(reply, step) == (expected, False)


@pytest.mark.parametrize(
    "reply, expected",
    [
        ("ACTION: open chrome", []),
        ("  action : open chrome", []),
        ("Sure.\nACTION: open chrome", ["Sure."]),
        ("I'll do that. ACTION: Open Chrome. Then search.", ["I'll do that."]),
        ("Reaction: positive.", ["Reaction: positive."]),
    ],
)
@pytest.mark.parametrize("step", [1, 2, 5])
def test_control_lines_are_never_spoken(reply, expected, step):
    pieces, control = spoken(reply, step)
    assert pieces == expected
    assert control is ("action" in reply.lower().replace("reaction", ""))


def test_first_piece_starts_early_and_secrets_stay_whole():
    cut = jarvis_stream.Speakable()
    first = cut.feed("Well, the thing about Kubernetes pods, as you may know, is that they group")
    assert first == ["Well, the thing about Kubernetes pods,"]
    key = "sk-" + "a1b2c3d4" * 4
    pieces = spoken(f"Your key is {key}. Keep it safe.", 2)[0]
    assert any(key in piece for piece in pieces)  # whole, so redaction can find it
    assert all(len(p) <= 240 for p in spoken("word " * 300, 9)[0])
    assert spoken("word " * 300, 9)[0][-1] == "The rest is on screen."


def test_memory_is_off_until_enabled_and_never_saves_sensitive_text(tmp_path):
    path = tmp_path / "memory.json"
    memory = jarvis_memory.Memory(path)
    assert "off" in memory.handle("Remember that I prefer Edge for searches")
    assert not path.exists() and memory.preference("search_browser") is None
    assert "on" in memory.handle("turn on memory")
    assert memory.handle("Remember that I prefer Edge for searches") == "Noted. I'll search in Edge."
    assert memory.preference("search_browser") == "Edge"
    for text in (
        "remember that my password is hunter2",
        "remember that my PIN is 4821",
        "remember that Alex messaged me about dinner",
        "remember what's on my screen",
        "remember my email is a@b.com",
        "remember to buy milk",
    ):
        assert memory.handle(text).startswith(("I won't", "I can save", "I only save")), text
    assert memory.handle("Hello there") is None
    assert memory.handle("What do you remember?").startswith("I remember 1:")
    assert memory.handle("remember that I like short answers") == "Noted: you like short answers."
    assert memory.handle("change my search browser to Chrome") == "Noted. I'll search in Chrome."
    assert [i["text"] for i in memory.items] == ["you like short answers", "you prefer Chrome for searches"]
    assert memory.handle("forget it") is None
    assert memory.handle("forget the second one") == "Forgotten: you prefer Chrome for searches."
    saved = json.loads(path.read_text())
    assert [i["text"] for i in saved["items"]] == ["you like short answers"]
    assert set(saved["items"][0]) == {"key", "value", "text", "saved"}
    assert jarvis_memory.Memory(path).items == memory.items
    assert memory.handle("clear my memory") == "Cleared 1 saved preference."
    memory.handle("turn off memory")
    assert memory.preference("search_browser") is None


class FakeWin:
    """A desktop in memory. Window changes apply instantly unless the hwnd refuses them."""

    def __init__(self, windows, monitors=((0, 0, 1920, 1040, True),), foreground=None):
        self.state = {w.hwnd: w for w in windows}
        self.mon = list(monitors)
        self.fg = foreground
        self.calls = []
        self.refuse = set()

    def windows(self):
        return list(self.state.values())

    def read(self, hwnd):
        return self.state.get(hwnd)

    def monitors(self):
        return self.mon

    def foreground(self):
        return self.fg

    def _work(self, w):
        return self.mon[jarvis_windows.monitor_of(w.rect, self.mon)][:4]

    def show(self, hwnd, command):
        self.calls.append(("show", hwnd, command))
        w = self.state[hwnd]
        if hwnd in self.refuse:
            return
        if command == jarvis_windows.SW_MINIMIZE:
            self.state[hwnd] = replace(w, minimized=True)
        elif command == jarvis_windows.SW_MAXIMIZE:
            self.state[hwnd] = replace(w, maximized=True, minimized=False, rect=self._work(w))
        else:
            self.state[hwnd] = replace(w, minimized=False, maximized=False)

    def place(self, hwnd, rect):
        self.calls.append(("place", hwnd, rect))
        if hwnd not in self.refuse:
            self.state[hwnd] = replace(self.state[hwnd], rect=tuple(rect), maximized=False)

    def focus(self, hwnd):
        self.calls.append(("focus", hwnd))
        if hwnd not in self.refuse:
            self.fg = hwnd
            self.state[hwnd] = replace(self.state[hwnd], minimized=False)


CHROME = Window(1, 10, "chrome.exe", "News - Google Chrome", (100, 100, 900, 700))
NOTEPAD = Window(2, 20, "notepad.exe", "notes.txt - Notepad", (200, 150, 800, 600))
ORB = Window(3, 999, "pythonw.exe", "Jarvis · Freefall", (1700, 800, 1860, 990))
CALC = Window(4, 30, "applicationframehost.exe", "Calculator", (300, 300, 600, 800))


def desk(*windows, **kw):
    return Desk(FakeWin(windows or (CHROME, NOTEPAD, ORB, CALC), **kw), own_pid=999, wait=lambda s: None)


def test_find_windows_by_process_and_title_never_jarvis():
    d = desk()
    assert d.find("chrome") == [CHROME] and d.find("Google Chrome") == [CHROME]
    assert d.find("calculator") == [CALC]  # a Store app, matched by title
    assert d.find("jarvis") == [] and ORB not in d.windows()
    assert d.find("news") == [CHROME]  # a page title matches weakly
    assert d.find("ch") == []  # too short for anything but an exact name


def test_window_changes_are_read_back():
    d = desk()
    assert d.snap(CHROME, "left").rect == (0, 0, 960, 1040)
    assert d.snap(NOTEPAD, "right").rect == (960, 0, 1920, 1040)
    assert d.minimize(CHROME).minimized
    assert d.focus(CHROME).hwnd == CHROME.hwnd and d.api.fg == CHROME.hwnd
    assert d.maximize(NOTEPAD).maximized
    assert not d.restore(NOTEPAD).maximized
    d.api.refuse.add(NOTEPAD.hwnd)  # an elevated window ignores us
    assert d.snap(NOTEPAD, "left") is None and d.focus(NOTEPAD) is None


def test_move_to_named_monitor_keeps_relative_place():
    two = ((-1920, 0, 0, 1040, False), (0, 0, 1920, 1040, True))
    d = desk(CHROME, NOTEPAD, monitors=two)
    assert d.monitor_index("left", CHROME) == 0 and d.monitor_index("main", CHROME) == 1
    assert d.monitor_index("other", CHROME) == 0 and d.monitor_index("2", CHROME) == 1
    assert d.monitor_index("third", CHROME) is None
    moved = d.move_to(CHROME, 0)
    assert jarvis_windows.monitor_of(moved.rect, two) == 0
    assert moved.rect[2] - moved.rect[0] == 800 and moved.rect[0] < 0
    assert desk(CHROME).monitor_index("other", CHROME) is None  # one monitor


def test_closed_or_reused_window_is_not_targeted():
    d = desk()
    del d.api.state[CHROME.hwnd]
    assert d.refresh(CHROME) is None
    d.api.state[CHROME.hwnd] = replace(CHROME, pid=55)  # handle reused by another process
    assert d.refresh(CHROME) is None
