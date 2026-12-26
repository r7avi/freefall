"""Temporary, session-scoped replacement of the Windows system cursors, with verified restoration.

Mechanism (Microsoft documentation for SetSystemCursor and SystemParametersInfo):
- SetSystemCursor replaces the contents of one system cursor role for the current session and destroys
  the handle passed in. Every handle passed is a fresh one created here, never a shared LoadCursor
  handle, and a handle Windows refused is destroyed by us.
- SystemParametersInfo(SPI_SETCURSORS, 0, NULL, 0) reloads the user's cursor scheme. fWinIni is 0,
  so nothing is written to the profile or broadcast. This restores animated cursors, sizes and hotspots
  exactly, and picks up a scheme the user chose while Jarvis ran.
- Before the first change, each role's fingerprint and a private copy are taken. After the reload, any
  role whose fingerprint differs from the snapshot (a cursor another program had set) gets its copy back.

No registry value, scheme file, mouse speed or other persistent setting is changed.
"""

import os
import tempfile
import threading
from pathlib import Path

_prepare_lock = threading.Lock()

ROLES = {
    "arrow": 32512,
    "ibeam": 32513,
    "wait": 32514,
    "sizenwse": 32642,
    "sizenesw": 32643,
    "sizewe": 32644,
    "sizens": 32645,
    "sizeall": 32646,
    "no": 32648,
    "hand": 32649,
    "appstarting": 32650,
}
# Precision select, alternate select, help, pen and the other special modes keep the native cursor.


class CursorError(Exception):
    pass


class Snapshot:
    """Fingerprints and private copies of the current cursors, taken before anything changes."""

    def __init__(self, api, roles=ROLES):
        self.api = api
        self.prints = {}
        self.copies = {}
        for ocr in roles.values():
            self.prints[ocr] = api.role_fingerprint(ocr)
            copy = api.copy_cursor(api.system_cursor(ocr))
            if copy:
                self.copies[ocr] = copy
        if not any(self.prints.values()):
            raise CursorError("could not read the current cursors")

    def mismatches(self):
        return [ocr for ocr, fp in self.prints.items() if fp is not None and self.api.role_fingerprint(ocr) != fp]

    def close(self):
        for handle in self.copies.values():
            self.api.destroy_cursor(handle)
        self.copies.clear()


def restore(api, snapshot=None):
    """Put the user's cursors back. Idempotent. Returns (ok, roles repaired from the snapshot)."""
    reloaded = api.reload_cursors()
    repaired = []
    if snapshot is not None:
        for ocr in snapshot.mismatches():
            original = snapshot.copies.get(ocr)
            handle = api.copy_cursor(original) if original else None
            if handle and api.set_system_cursor(handle, ocr):
                repaired.append(ocr)
            elif handle:
                api.destroy_cursor(handle)
        ok = not snapshot.mismatches()
    else:
        ok = reloaded
    return ok and reloaded, repaired


def cache_dir():
    base = Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir())
    folder = base / "cursorfx" / "cursors"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def art_version():
    """Changes whenever the artwork code changes, so cached cursor files are never stale."""
    import hashlib

    from . import art

    return hashlib.sha256(Path(art.__file__).read_bytes()).hexdigest()[:10]


def prepare(theme, size, folder=None):
    """Write the cursor files for a theme and size (once). Returns {role name: path}."""

    with _prepare_lock:
        return _prepare(theme, size, folder)


def _prepare(theme, size, folder):
    from . import art

    folder = Path(folder) if folder else cache_dir()
    folder = folder / art_version()
    folder.mkdir(parents=True, exist_ok=True)
    paths = {}
    for name in ROLES:
        ext = "ani" if name in art.ANIMATED else "cur"
        path = folder / f"{theme}-{name}-{size}.{ext}"
        if not path.exists():
            if name in art.ANIMATED:
                data = art.ani_file(art.frames(theme, name, size), jiffies=5)
            else:
                data = art.cur_file(*art.pointer(theme, name, size))
            tmp = path.with_name(f"{path.stem}.{os.getpid()}.{threading.get_ident()}.tmp")
            tmp.write_bytes(data)
            try:
                tmp.replace(path)
            except OSError:  # another process wrote the same file first
                tmp.unlink(missing_ok=True)
                if not path.exists():
                    raise
        paths[name] = path
    return paths


def build(api, theme, size, folder=None):
    """Create one fresh handle per role from the cached cursor files."""
    paths = prepare(theme, size, folder)
    handles = {}
    try:
        for name, ocr in ROLES.items():
            handle = api.cursor_from_file(paths[name])
            if not handle:
                raise CursorError(f"Windows could not create the {name} pointer")
            handles[ocr] = handle
    except Exception:
        for handle in handles.values():
            api.destroy_cursor(handle)
        raise
    return handles


def hotspot_ok(fingerprint, expected, size):
    """The read-back hotspot matches ours, allowing for Windows showing the cursor at another size."""
    if not fingerprint or not fingerprint[2]:
        return False
    hx, hy, w, h = fingerprint[:4]
    return abs(hx - expected[0] * w / size) <= 1 and abs(hy - expected[1] * (h or w) / size) <= 1


def expected_hotspots(theme, size, folder=None):
    """Hotspots as written in the cached .cur files (ICONDIRENTRY bytes 10..13)."""
    out = {}
    for name, path in prepare(theme, size, folder).items():
        data = path.read_bytes()
        if data[:4] != b"RIFF":
            out[ROLES[name]] = (int.from_bytes(data[10:12], "little"), int.from_bytes(data[12:14], "little"))
    return out


class SystemCursor:
    """One owner of the replaced cursors. Every state change is read back from Windows."""

    def __init__(self, api, folder=None):
        self.api = api
        self.folder = folder
        self.snapshot = None
        self.active = None  # (theme, size) while our cursors are showing
        self.ours = None  # our arrow's fingerprint, to notice another program replacing it

    def take_snapshot(self):
        if self.active:
            raise CursorError("snapshot taken while themed cursors are showing")
        if self.snapshot is not None:
            self.snapshot.close()
        self.snapshot = Snapshot(self.api)
        return self.snapshot

    def apply(self, theme, size):
        """Replace the roles with `theme` at `size` pixels. Any failure rolls back to the snapshot."""
        if self.snapshot is None:
            raise CursorError("no snapshot: refusing to replace cursors without a way back")
        handles = build(self.api, theme, size, self.folder)
        done = []
        try:
            for ocr, handle in list(handles.items()):
                if not self.api.set_system_cursor(handle, ocr):
                    raise CursorError(f"Windows refused cursor role {ocr}")
                handles.pop(ocr)  # Windows owns it now
                done.append(ocr)
            hotspots = expected_hotspots(theme, size, self.folder)
            arrow = self.api.role_fingerprint(ROLES["arrow"])
            if not hotspot_ok(arrow, hotspots[ROLES["arrow"]], size):
                raise CursorError("the themed arrow did not read back with its hotspot")
        except Exception:
            for handle in handles.values():
                self.api.destroy_cursor(handle)
            if done:
                restore(self.api, self.snapshot)
            self.active = None
            raise
        self.active = (theme, size)
        self.ours = arrow
        return arrow

    def still_ours(self):
        """False when Windows or another program has replaced our arrow (for example a new scheme)."""
        return self.active is not None and self.api.role_fingerprint(ROLES["arrow"]) == self.ours

    def restore(self):
        ok, repaired = restore(self.api, self.snapshot)
        self.active = None
        self.ours = None
        return ok, repaired

    def release(self):
        """Forget the snapshot after the user's own scheme replaced ours. Nothing is changed."""
        self.active = None
        self.ours = None

    def close(self):
        if self.active:
            self.restore()
        if self.snapshot is not None:
            self.snapshot.close()
            self.snapshot = None
