"""Accessibility observation for typing, button and search effects. Privacy rules:

- Out-of-context WinEvent hooks only: nothing is injected into other processes, and events arrive
  after the fact, so no app waits on us.
- No text, field values, key codes or clipboard contents are read or stored. Typing is inferred from a
  value-change notification plus the caret's rectangle. A word boundary is the Space key being held at
  that moment (one GetAsyncKeyState call), and a submit is Enter held while a search field has focus,
  confirmed by focus or title change. Only rectangles leave this module.
- Passwords, PINs, payment and credential fields, and any field whose kind is uncertain, get nothing.
- Chromium and Firefox windows are not queried through MSAA (it can switch on their full accessibility
  tree and slow them down). Their fields only get effects when the Win32 caret is available.
"""

import ctypes
import re
import threading
import time
from ctypes import wintypes

from . import win32 as w

ole32 = ctypes.WinDLL("ole32")
oleacc = ctypes.WinDLL("oleacc")
oleaut32 = ctypes.WinDLL("oleaut32")

EVENT_OBJECT_FOCUS, EVENT_OBJECT_LOCATIONCHANGE = 0x8005, 0x800B
EVENT_OBJECT_VALUECHANGE, EVENT_OBJECT_NAMECHANGE, EVENT_OBJECT_INVOKED = 0x800E, 0x800C, 0x8013
EVENT_SYSTEM_FOREGROUND = 0x0003
OBJID_WINDOW, OBJID_CARET, OBJID_CLIENT, CHILDID_SELF = 0, -8, -4, 0
ROLE_PUSHBUTTON, ROLE_TEXT, ROLE_COMBOBOX, ROLE_SPLITBUTTON = 0x2B, 0x2A, 0x2E, 0x3E
STATE_PROTECTED, STATE_UNAVAILABLE, STATE_READONLY = 0x20000000, 0x1, 0x40
ES_PASSWORD = 0x20
VK_SPACE, VK_RETURN = 0x20, 0x0D
SENSITIVE = re.compile(
    r"pass(word|code|phrase)?|\bpin\b|otp|one.time|security code|cvv|cvc|card|iban|account number|"
    r"routing|sort code|credential|secret|token|sign.?in|log.?in|user ?name|e-?mail|ssn|social security",
    re.I,
)
SEARCH = re.compile(r"search|find|address and search|query|look ?up", re.I)
NO_MSAA = ("Chrome_", "Mozilla", "MozillaWindowClass")
EDIT_CLASSES = ("Edit", "RichEdit", "RICHEDIT", "RichEditD2DPT", "ThunderTextBox", "TextBox")

WINEVENTPROC = ctypes.WINFUNCTYPE(
    None, wintypes.HANDLE, wintypes.DWORD, wintypes.HWND, wintypes.LONG, wintypes.LONG, wintypes.DWORD, wintypes.DWORD
)
user32 = w.user32
user32.SetWinEventHook.restype = wintypes.HANDLE
user32.SetWinEventHook.argtypes = [
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.HMODULE,
    WINEVENTPROC,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.DWORD,
]
user32.UnhookWinEvent.argtypes = [wintypes.HANDLE]
user32.WindowFromPoint.restype = wintypes.HWND
user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.GetAncestor.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
w.kernel32.GetCurrentThreadId.restype = wintypes.DWORD
ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
oleaut32.VariantClear.argtypes = [ctypes.c_void_p]


class VARIANT(ctypes.Structure):
    _fields_ = [
        ("vt", wintypes.USHORT),
        ("r1", wintypes.WORD),
        ("r2", wintypes.WORD),
        ("r3", wintypes.WORD),
        ("val", ctypes.c_longlong),
        ("pad", ctypes.c_longlong),
    ]


def child(i=CHILDID_SELF):
    v = VARIANT()
    v.vt, v.val = 3, i  # VT_I4
    return v


oleacc.AccessibleObjectFromEvent.argtypes = [
    wintypes.HWND,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.POINTER(ctypes.c_void_p),
    ctypes.POINTER(VARIANT),
]
oleacc.AccessibleObjectFromPoint.argtypes = [wintypes.POINT, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(VARIANT)]
HRESULT = ctypes.c_long
_Release = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)
_GetName = ctypes.WINFUNCTYPE(HRESULT, ctypes.c_void_p, VARIANT, ctypes.POINTER(ctypes.c_void_p))
_GetVar = ctypes.WINFUNCTYPE(HRESULT, ctypes.c_void_p, VARIANT, ctypes.POINTER(VARIANT))
_Location = ctypes.WINFUNCTYPE(HRESULT, ctypes.c_void_p, *[ctypes.POINTER(wintypes.LONG)] * 4, VARIANT)
oleaut32.SysFreeString.argtypes = [ctypes.c_void_p]


class Acc:
    """The few IAccessible properties needed: role, state, name (a label, never the value) and bounds."""

    def __init__(self, ptr, kid):
        self.ptr, self.kid = ptr, kid

    def _fn(self, index, proto):
        vtbl = ctypes.cast(self.ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        return proto(vtbl[index])

    def _var(self, index):
        out = VARIANT()
        if self._fn(index, _GetVar)(self.ptr, self.kid, ctypes.byref(out)) != 0:
            return None
        value = out.val & 0xFFFFFFFF if out.vt == 3 else None
        oleaut32.VariantClear(ctypes.byref(out))
        return value

    def role(self):
        return self._var(13)

    def state(self):
        return self._var(14) or 0

    def name(self):
        bstr = ctypes.c_void_p()
        if self._fn(10, _GetName)(self.ptr, self.kid, ctypes.byref(bstr)) != 0 or not bstr.value:
            return ""
        try:
            return ctypes.wstring_at(bstr.value)[:80]
        finally:
            oleaut32.SysFreeString(bstr)

    def rect(self):
        l, t, wd, ht = (wintypes.LONG() for _ in range(4))
        if (
            self._fn(22, _Location)(
                self.ptr, ctypes.byref(l), ctypes.byref(t), ctypes.byref(wd), ctypes.byref(ht), self.kid
            )
            != 0
        ):
            return None
        if wd.value <= 0 or ht.value <= 0:
            return None
        return (l.value, t.value, l.value + wd.value, t.value + ht.value)

    def release(self):
        if self.ptr:
            self._fn(2, _Release)(self.ptr)
            self.ptr = None


def from_event(hwnd, obj, kid):
    ptr, var = ctypes.c_void_p(), VARIANT()
    if (
        oleacc.AccessibleObjectFromEvent(hwnd, obj & 0xFFFFFFFF, kid & 0xFFFFFFFF, ctypes.byref(ptr), ctypes.byref(var))
        != 0
        or not ptr
    ):
        return None
    return Acc(ptr, var)


def from_point(x, y):
    ptr, var = ctypes.c_void_p(), VARIANT()
    if (
        oleacc.AccessibleObjectFromPoint(wintypes.POINT(int(x), int(y)), ctypes.byref(ptr), ctypes.byref(var)) != 0
        or not ptr
    ):
        return None
    return Acc(ptr, var)


def class_name(hwnd):
    buf = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(hwnd, buf, 64)
    return buf.value


def classify(cls, style, role, state, name):
    """'search', 'text' or None (unsupported, sensitive or uncertain). Pure, for tests."""
    if style is not None and style & ES_PASSWORD:
        return None
    if state & (STATE_PROTECTED | STATE_UNAVAILABLE | STATE_READONLY):
        return None
    if name and SENSITIVE.search(name):
        return None
    editable = role in (ROLE_TEXT, ROLE_COMBOBOX) or (role is None and cls.startswith(EDIT_CLASSES))
    if not editable:
        return None
    if name and SEARCH.search(name):
        return "search"
    return "text" if role is not None or cls.startswith(EDIT_CLASSES) else None


class Watcher:
    """A thread with its own message loop. Posts ("input", {...}) tuples with rectangles only."""

    def __init__(self, api, inbox):
        self.api, self.inbox = api, inbox
        self.thread = None
        self.tid = None
        self.stopping = False
        self.focus = None  # (hwnd, kind, field rect or None)
        self.changed = 0.0  # last value change on the focused field
        self.enter = False
        self.submit = None  # (deadline, rect) awaiting confirmation
        self.rest = None  # (t, x, y) of the resting pointer
        self.hover_checked = None

    def start(self):
        self.thread = threading.Thread(target=self.run, name="cursorfx-a11y", daemon=True)
        self.thread.start()

    def stop(self):
        self.stopping = True
        if self.tid:
            user32.PostThreadMessageW(self.tid, w.WM_QUIT, 0, 0)
        if self.thread is not None:
            self.thread.join(timeout=1.0)

    def post(self, kind, **data):
        self.inbox.put(("input", dict(kind=kind, t=time.monotonic(), **data)))

    def run(self):
        ole32.CoInitializeEx(None, 0x2)
        self.tid = w.kernel32.GetCurrentThreadId()
        proc = WINEVENTPROC(self.on_event)
        hooks = [
            user32.SetWinEventHook(EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND, None, proc, 0, 0, 0x2),
            user32.SetWinEventHook(EVENT_OBJECT_FOCUS, EVENT_OBJECT_FOCUS, None, proc, 0, 0, 0x2),
            user32.SetWinEventHook(EVENT_OBJECT_LOCATIONCHANGE, EVENT_OBJECT_NAMECHANGE, None, proc, 0, 0, 0x2),
            user32.SetWinEventHook(EVENT_OBJECT_VALUECHANGE, EVENT_OBJECT_VALUECHANGE, None, proc, 0, 0, 0x2),
            user32.SetWinEventHook(EVENT_OBJECT_INVOKED, EVENT_OBJECT_INVOKED, None, proc, 0, 0, 0x2),
        ]
        msg = wintypes.MSG()
        try:
            while not self.stopping:
                while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, w.PM_REMOVE):
                    if msg.message == w.WM_QUIT:
                        return
                    user32.DispatchMessageW(ctypes.byref(msg))
                self.poll(time.monotonic())
                user32.MsgWaitForMultipleObjectsEx(0, None, 25, w.QS_ALLINPUT, w.MWMO_INPUTAVAILABLE)
        finally:
            for hook in hooks:
                if hook:
                    user32.UnhookWinEvent(hook)

    # Events (out of context, on this thread)

    def on_event(self, _hook, event, hwnd, obj, kid, _thread, _time):
        try:
            if event in (EVENT_OBJECT_FOCUS, EVENT_SYSTEM_FOREGROUND):
                if self.submit and self.focus and hwnd != self.focus[0]:
                    self.confirm_submit()
                if event == EVENT_OBJECT_FOCUS:
                    self.focus = self.inspect(hwnd, obj, kid)
                    self.changed = 0.0
            elif event == EVENT_OBJECT_NAMECHANGE and obj == OBJID_WINDOW and self.submit:
                if hwnd == user32.GetForegroundWindow():
                    self.confirm_submit()  # the browser or app retitled its window: the search ran
            elif event == EVENT_OBJECT_VALUECHANGE:
                if self.focus and self.focus[1] and hwnd == self.focus[0]:
                    self.changed = time.monotonic()
            elif event == EVENT_OBJECT_LOCATIONCHANGE and obj == OBJID_CARET:
                self.caret_moved(hwnd)
            elif event == EVENT_OBJECT_INVOKED:
                self.invoked(hwnd, obj, kid)
        except Exception:
            pass

    def inspect(self, hwnd, obj, kid):
        """(hwnd, 'search' | 'text' | None, field rect)."""
        cls = class_name(hwnd)
        style = user32.GetWindowLongW(hwnd, -16) if cls.startswith(EDIT_CLASSES) else None
        if cls.startswith(NO_MSAA):
            return (hwnd, None, None)  # see the module notes
        acc = from_event(hwnd, obj, kid)
        if acc is None:
            return (hwnd, classify(cls, style, None, 0, ""), None)
        try:
            role, state, name, rect = acc.role(), acc.state(), acc.name(), acc.rect()
        finally:
            acc.release()
        return (hwnd, classify(cls, style, role, state, name), rect)

    def caret(self, hwnd):
        tid = user32.GetWindowThreadProcessId(hwnd, None)
        info = w.GUITHREADINFO()
        info.cbSize = ctypes.sizeof(info)
        if not user32.GetGUIThreadInfo(tid, ctypes.byref(info)) or not info.hwndCaret:
            return None
        r = info.rcCaret
        if r.right - r.left > 40 or r.bottom - r.top <= 2:
            return None
        pt = wintypes.POINT(r.left, r.top)
        user32.ClientToScreen(info.hwndCaret, ctypes.byref(pt))
        return (pt.x, pt.y, pt.x + max(1, r.right - r.left), pt.y + (r.bottom - r.top))

    def host_caret(self):
        """The caret of the focused field when that field is supported and not sensitive, else None."""
        f = self.focus
        fg = user32.GetForegroundWindow()
        if not f or not f[1] or not fg:
            return None
        return self.caret(fg)

    def caret_moved(self, hwnd):
        f = self.focus
        if not f or not f[1] or time.monotonic() - self.changed > 0.25:
            return  # unsupported or sensitive field, or the caret moved without an edit
        rect = self.caret(hwnd)
        if rect is None:
            return
        self.changed = 0.0
        self.post("word" if self.api.key_down(VK_SPACE) else "type", rect=rect)

    def invoked(self, hwnd, obj, kid):
        if class_name(hwnd).startswith(NO_MSAA):
            return
        acc = from_event(hwnd, obj, kid)
        if acc is None:
            return
        try:
            role, rect = acc.role(), acc.rect()
        finally:
            acc.release()
        if role in (ROLE_PUSHBUTTON, ROLE_SPLITBUTTON) and rect and plausible(rect):
            self.post("invoke", rect=rect)

    def confirm_submit(self):
        deadline, rect = self.submit
        self.submit = None
        if time.monotonic() <= deadline:
            self.post("submit", rect=rect, x=rect[2] if rect else None, y=(rect[1] + rect[3]) / 2 if rect else None)

    # Polling (25 ms)

    def poll(self, now):
        f = self.focus
        held = bool(f and f[1] == "search") and self.api.key_down(VK_RETURN)
        if held and not self.enter:
            self.submit = (now + 1.5, f[2])
        self.enter = held
        if self.submit and now > self.submit[0]:
            self.submit = None  # never confirmed: no submit effect
        x, y, showing, _ = self.api.cursor_info()
        if self.rest is None or abs(x - self.rest[1]) + abs(y - self.rest[2]) > 3:
            if self.rest is not None and self.hover_checked:
                self.post("leave")
            self.rest, self.hover_checked = (now, x, y), None
        elif showing and self.hover_checked is None and now - self.rest[0] > 0.16:
            self.hover_checked = self.hover(x, y) or False

    def hover(self, x, y):
        top = user32.GetAncestor(user32.WindowFromPoint(wintypes.POINT(int(x), int(y))), 2)
        if not top or class_name(top).startswith(NO_MSAA) or class_name(top).startswith("cursorfx"):
            return None
        acc = from_point(x, y)
        if acc is None:
            return None
        try:
            role, state, rect = acc.role(), acc.state(), acc.rect()
        finally:
            acc.release()
        if role in (ROLE_PUSHBUTTON, ROLE_SPLITBUTTON) and not state & STATE_UNAVAILABLE and rect and plausible(rect):
            if rect[0] <= x <= rect[2] and rect[1] <= y <= rect[3]:
                self.post("hover", rect=rect)
                return rect
        return None


def plausible(rect, max_w=900, max_h=260):
    """A button rectangle we trust: non-empty and not the size of a window."""
    wd, ht = rect[2] - rect[0], rect[3] - rect[1]
    return 6 <= wd <= max_w and 6 <= ht <= max_h
