"""A fake Windows for tests: system cursor roles, handle ownership, the user's scheme and displays.

It enforces the documented ownership rules, so a test fails if code passes a shared handle to
SetSystemCursor, reuses a handle Windows took, or leaks one it created.
"""

import itertools

from .cursor import ROLES


class FakeApi:
    live = False

    def __init__(self, monitors=None, scheme=None):
        self._ids = itertools.count(0x5000)
        self.scheme = scheme or {ocr: (1, 1, 32, 32, f"scheme-{ocr}") for ocr in ROLES.values()}
        self.roles = dict(self.scheme)  # what the session shows now
        self.shared = {ocr: next(self._ids) for ocr in ROLES.values()}  # LoadCursor handles
        self.owned = {}  # handle -> content, created by the process under test
        self.calls = []
        self.fail_set = set()  # roles SetSystemCursor refuses
        self.fail_create = False
        self.fail_reload = False
        self.monitor_list = monitors or [(0, 0, 1920, 1080, 1.0, True)]
        self.pos = (500, 400)
        self.showing = True
        self.clip = None
        self.desktop = "Default"
        self.contrast = False
        self.state = 5
        self.keys = set()
        self.hotkeys = {}
        self.alive = {}

    # System cursors

    def system_cursor(self, ocr):
        return self.shared[ocr]

    def _content(self, handle):
        for ocr, h in self.shared.items():
            if h == handle:
                return self.roles[ocr]
        return self.owned.get(handle)

    def fingerprint(self, handle):
        return self._content(handle)

    def role_fingerprint(self, ocr):
        return self.roles.get(ocr)

    def copy_cursor(self, handle):
        content = self._content(handle)
        if content is None:
            return None
        h = next(self._ids)
        self.owned[h] = content
        return h

    def _new(self, content):
        if self.fail_create:
            return None
        h = next(self._ids)
        self.owned[h] = content
        return h

    def cursor_from_resource(self, data, width, height):
        hx, hy = int.from_bytes(data[0:2], "little"), int.from_bytes(data[2:4], "little")
        return self._new((hx, hy, width, height, "res-" + str(hash(data) & 0xFFFFFF)))

    def cursor_from_file(self, path):
        data = open(path, "rb").read()
        if data[:4] == b"RIFF":
            return self._new((0, 0, 0, 0, "ani-" + str(hash(data) & 0xFFFFFF)))
        w, h = data[6] or 256, data[7] or 256
        hx, hy = int.from_bytes(data[10:12], "little"), int.from_bytes(data[12:14], "little")
        return self._new((hx, hy, w, h, "cur-" + str(hash(data) & 0xFFFFFF)))

    def destroy_cursor(self, handle):
        if handle in self.shared.values():
            raise AssertionError("destroyed a shared system cursor handle")
        if handle not in self.owned:
            raise AssertionError(f"destroyed a handle it does not own: {handle:#x}")
        del self.owned[handle]

    def set_system_cursor(self, handle, ocr):
        self.calls.append(("set", ocr))
        if handle in self.shared.values():
            raise AssertionError("passed a shared LoadCursor handle to SetSystemCursor")
        if handle not in self.owned:
            raise AssertionError("passed a handle it does not own (already taken or destroyed)")
        if ocr in self.fail_set:
            return False
        self.roles[ocr] = self.owned.pop(handle)  # Windows takes it
        return True

    def reload_cursors(self):
        self.calls.append(("reload",))
        if self.fail_reload:
            return False
        self.roles = dict(self.scheme)
        return True

    def user_changes_scheme(self, tag="new"):
        """Control Panel applies a different scheme: the session reloads it."""
        self.scheme = {ocr: (1, 1, 32, 32, f"{tag}-{ocr}") for ocr in ROLES.values()}
        self.roles = dict(self.scheme)

    def themed(self):
        return any(not str(v[4]).startswith(("scheme-", "new-", "other-")) for v in self.roles.values())

    # Desktop state

    def cursor_info(self):
        return self.pos[0], self.pos[1], self.showing, None

    def clip_rect(self):
        return self.clip or self.virtual_screen()

    def virtual_screen(self):
        ms = self.monitor_list
        return min(m[0] for m in ms), min(m[1] for m in ms), max(m[2] for m in ms), max(m[3] for m in ms)

    def monitors(self):
        return list(self.monitor_list)

    def metrics(self):
        return dict(double_time=0.5, double_cx=2, double_cy=2, drag_cx=2, drag_cy=2, cursor=32)

    def high_contrast(self):
        return self.contrast

    def mouse_trails(self):
        return False

    def notification_state(self):
        return self.state

    def input_desktop(self):
        return self.desktop

    def cursor_base_size(self):
        return 32

    def process_alive(self, pid):
        return self.alive.get(pid, True)

    def key_down(self, vk):
        return vk in self.keys
