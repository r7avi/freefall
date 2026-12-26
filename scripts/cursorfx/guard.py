"""The independent recovery helper. It restores the user's cursors if the renderer dies, stalls or loses
its pipe, and on the emergency shortcut. It is started before anything is replaced and exits once
restoration is complete.

Run as: pythonw guard.py --pipe NAME --owner PID [--hotkey MODS:VK] [--stall 5]
`--spawn` first re-launches the guard detached through a short-lived launcher, so ending the
renderer's process tree does not end the guard too.

Protocol (newline-delimited JSON over a local named pipe; the guard is the server):
  renderer -> guard: {"op": "arm"} {"op": "hb"} {"op": "disarm"} {"op": "release"} {"op": "bye"}
  guard -> renderer: {"ok": "armed"} {"ok": "disarmed"} {"ok": "restored", "why": ...} {"error": ...}
"""

import argparse
import ctypes
import json
import os
import queue
import subprocess
import sys
import threading
import time
from ctypes import wintypes

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    __package__ = "cursorfx"

from cursorfx.cursor import CursorError, Snapshot, restore  # noqa: E402

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True) if sys.platform == "win32" else None
PIPE_ACCESS_DUPLEX, PIPE_TYPE_BYTE, PIPE_WAIT, PIPE_REJECT_REMOTE = 0x3, 0x0, 0x0, 0x8
GENERIC_RW, OPEN_EXISTING = 0xC0000000, 3
INVALID = ctypes.c_void_p(-1).value
ERROR_PIPE_CONNECTED, ERROR_ALREADY_EXISTS = 535, 183
MUTEX = "Local\\cursorfx-cursor-guard"

if kernel32 is not None:
    H = wintypes.HANDLE
    kernel32.CreateNamedPipeW.restype = H
    kernel32.CreateNamedPipeW.argtypes = [wintypes.LPCWSTR] + [wintypes.DWORD] * 6 + [ctypes.c_void_p]
    kernel32.ConnectNamedPipe.argtypes = [H, ctypes.c_void_p]
    kernel32.CreateFileW.restype = H
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        H,
    ]
    kernel32.ReadFile.argtypes = [H, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    kernel32.WriteFile.argtypes = [H, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    kernel32.CloseHandle.argtypes = [H]
    kernel32.GetNamedPipeClientProcessId.argtypes = [H, ctypes.POINTER(wintypes.ULONG)]
    kernel32.GetNamedPipeServerProcessId.argtypes = [H, ctypes.POINTER(wintypes.ULONG)]
    kernel32.CreateMutexW.restype = H
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.WaitForSingleObject.argtypes = [H, wintypes.DWORD]
    kernel32.ReleaseMutex.argtypes = [H]
    kernel32.CancelIoEx.argtypes = [H, ctypes.c_void_p]


class Pipe:
    """JSON lines over two one-way pipes. A synchronous pipe handle serializes I/O, so a blocking read
    on one thread would hold up a write on another: each direction gets its own handle."""

    def __init__(self, rd, wr):
        self.rd, self.wr = rd, wr
        self.handle = rd  # for peer process checks
        self.buf = b""
        self.lock = threading.Lock()

    def send(self, **message):
        data = (json.dumps(message) + "\n").encode()
        written = wintypes.DWORD()
        with self.lock:
            if not self.wr or not kernel32.WriteFile(self.wr, data, len(data), ctypes.byref(written), None):
                raise OSError("pipe closed")

    def lines(self):
        """Yield messages until the other end closes (EOF or a broken pipe)."""
        chunk = ctypes.create_string_buffer(4096)
        got = wintypes.DWORD()
        while self.rd:
            if not kernel32.ReadFile(self.rd, chunk, 4096, ctypes.byref(got), None) or got.value == 0:
                return
            self.buf += chunk.raw[: got.value]
            while b"\n" in self.buf:
                line, self.buf = self.buf.split(b"\n", 1)
                try:
                    yield json.loads(line)
                except ValueError:
                    continue

    def close(self):
        rd, wr, self.rd, self.wr = self.rd, self.wr, None, None
        for handle in (wr, rd):
            if handle:
                kernel32.CancelIoEx(handle, None)
                kernel32.CloseHandle(handle)


def _server(path, access):
    handle = kernel32.CreateNamedPipeW(
        path, access, PIPE_TYPE_BYTE | PIPE_WAIT | PIPE_REJECT_REMOTE, 1, 4096, 4096, 0, None
    )
    if not handle or handle == INVALID:
        raise OSError(ctypes.get_last_error(), "could not create the guard pipe")
    return handle


def serve(name):
    """Guard side: (inbound handle, outbound handle)."""
    base = "\\\\.\\pipe\\" + name
    return _server(base + ".up", 0x1), _server(base + ".down", 0x2)


def connect(name, timeout=8.0):
    """Renderer side: open both pipes, retrying while the guard starts."""
    base = "\\\\.\\pipe\\" + name
    end = time.monotonic() + timeout
    wr = rd = None
    while True:
        if wr is None:
            h = kernel32.CreateFileW(base + ".up", 0x40000000, 0, None, OPEN_EXISTING, 0, None)
            wr = h if h and h != INVALID else None
        if wr is not None and rd is None:
            h = kernel32.CreateFileW(base + ".down", 0x80000000, 0, None, OPEN_EXISTING, 0, None)
            rd = h if h and h != INVALID else None
        if wr is not None and rd is not None:
            return Pipe(rd, wr)
        if time.monotonic() > end:
            for h in (wr, rd):
                if h:
                    kernel32.CloseHandle(h)
            raise OSError("the cursor guard did not start")
        time.sleep(0.05)


def pipe_peer(handle, client=True):
    pid = wintypes.ULONG()
    fn = kernel32.GetNamedPipeClientProcessId if client else kernel32.GetNamedPipeServerProcessId
    return pid.value if fn(handle, ctypes.byref(pid)) else None


def spawn(pipe, owner, hotkey=None, stall=5.0, python=None, dry=None):
    """Start the guard through a launcher that exits at once, so the guard has no live parent."""
    python = python or sys.executable.replace("python.exe", "pythonw.exe")
    args = [
        python,
        "-I",
        os.path.abspath(__file__),
        "--spawn",
        "--pipe",
        pipe,
        "--owner",
        str(owner),
        "--stall",
        str(stall),
    ]
    if hotkey:
        args += ["--hotkey", hotkey]
    if dry:
        args += ["--dry", str(dry)]
    flags = 0x00000008 | 0x00000200 | 0x08000000  # DETACHED_PROCESS, NEW_PROCESS_GROUP, NO_WINDOW
    return subprocess.Popen(
        args,
        creationflags=flags,
        close_fds=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def relaunch(argv):
    args = [sys.executable, "-I", os.path.abspath(__file__)] + [a for a in argv if a != "--spawn"]
    flags = 0x00000008 | 0x00000200 | 0x08000000
    try:
        subprocess.Popen(args, creationflags=flags | 0x01000000, close_fds=True)  # BREAKAWAY_FROM_JOB
    except OSError:
        subprocess.Popen(args, creationflags=flags, close_fds=True)


class Guard:
    """The guard's decisions, separate from its pipe and clock so tests can drive it."""

    def __init__(self, api, owner, stall=5.0, clock=time.monotonic):
        self.api, self.owner, self.stall, self.clock = api, owner, stall, clock
        self.snapshot = None
        self.armed = False
        self.beat = clock()
        self.done = None  # why the guard finished

    def handle(self, msg):
        """One message from the renderer. Returns the reply dict, or None."""
        op = msg.get("op")
        if op == "arm":
            if self.armed:
                return {"ok": "armed"}
            try:
                if self.snapshot is not None:
                    self.snapshot.close()
                self.snapshot = Snapshot(self.api)
            except (CursorError, OSError) as exc:
                self.done = "snapshot failed"
                return {"error": f"snapshot failed: {exc}"}
            self.armed, self.beat = True, self.clock()
            return {"ok": "armed"}
        if op == "hb":
            self.beat = self.clock()
            return None
        if op == "disarm":
            # The renderer says it restored. Check, and repair anything it missed.
            if self.armed and self.snapshot is not None and self.snapshot.mismatches():
                restore(self.api, self.snapshot)
            self.armed = False
            self.done = "disarmed"
            return {"ok": "disarmed"}
        if op == "release":
            self.armed = False  # the user's own scheme replaced ours: leave it alone
            self.done = "released"
            return {"ok": "released"}
        if op == "bye":
            if self.armed:
                return self.recover("renderer left while armed")
            self.done = "bye"
            return None
        return None

    def check(self):
        """Periodic: restore on a stalled renderer or a dead owner."""
        if not self.armed:
            return None
        if self.clock() - self.beat > self.stall:
            return self.recover("renderer stalled")
        if not self.api.process_alive(self.owner):
            return self.recover("renderer ended")
        return None

    def recover(self, why):
        ok, repaired = restore(self.api, self.snapshot)
        self.armed = False
        self.done = why
        return {"ok": "restored", "why": why, "verified": ok, "repaired": repaired}

    def close(self):
        if self.armed:
            self.recover("guard closing")
        if self.snapshot is not None:
            self.snapshot.close()
            self.snapshot = None


class DryApi:
    """Reads the real cursors but records changes instead of making them, and remembers what it would
    have set so read-backs behave. For crash tests on a live desktop: nothing visible changes."""

    def __init__(self, path):
        from cursorfx.win32 import Api

        self.real, self.path, self.over = Api(), path, {}

    def __getattr__(self, name):
        return getattr(self.real, name)

    def _note(self, text):
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(text + "\n")

    def role_fingerprint(self, ocr):
        return self.over.get(ocr) or self.real.role_fingerprint(ocr)

    def reload_cursors(self):
        self.over.clear()
        self._note("reload")
        return True

    def set_system_cursor(self, handle, ocr):
        self.over[ocr] = self.real.fingerprint(handle)
        self.real.destroy_cursor(handle)
        self._note(f"set {ocr}")
        return True


def parse_hotkey(text):
    if not text:
        return None
    mods, vk = text.split(":")
    return int(mods), int(vk)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--spawn" in argv:
        relaunch(argv)
        return 0
    ap = argparse.ArgumentParser()
    ap.add_argument("--pipe", required=True)
    ap.add_argument("--owner", type=int, required=True)
    ap.add_argument("--hotkey")
    ap.add_argument("--stall", type=float, default=5.0)
    ap.add_argument("--dry", help="test mode: record restores in this file instead of changing cursors")
    args = ap.parse_args(argv)
    from cursorfx.win32 import Api, set_dpi_aware, user32

    set_dpi_aware()
    mutex = kernel32.CreateMutexW(None, False, MUTEX)
    if kernel32.WaitForSingleObject(mutex, 4000) not in (0, 0x80):  # owned, or abandoned by a dead guard
        return 3
    api = DryApi(args.dry) if args.dry else Api()
    guard = Guard(api, args.owner, args.stall)
    up, down = serve(args.pipe)
    connected = threading.Event()

    def accept():
        kernel32.ConnectNamedPipe(up, None)
        kernel32.ConnectNamedPipe(down, None)
        connected.set()

    threading.Thread(target=accept, daemon=True).start()
    if not connected.wait(10) or pipe_peer(up) != args.owner or pipe_peer(down) != args.owner:
        kernel32.CloseHandle(up)
        kernel32.CloseHandle(down)
        kernel32.ReleaseMutex(mutex)
        return 5  # no renderer, or not the renderer that started us
    pipe = Pipe(up, down)
    inbox = queue.Queue()

    def read():
        for msg in pipe.lines():
            inbox.put(msg)
        inbox.put({"op": "eof"})

    threading.Thread(target=read, daemon=True).start()
    hotkey = parse_hotkey(args.hotkey)
    registered = False
    msg = wintypes.MSG()

    def reply(answer):
        if answer:
            try:
                pipe.send(**answer)
            except OSError:
                pass

    try:
        while guard.done is None:
            while True:
                try:
                    m = inbox.get_nowait()
                except queue.Empty:
                    break
                if m.get("op") == "eof":
                    reply(guard.recover("pipe closed") if guard.armed else None)
                    guard.done = guard.done or "pipe closed"
                    break
                answer = guard.handle(m)
                if m.get("op") == "arm" and guard.armed and hotkey and not registered:
                    registered = bool(user32.RegisterHotKey(None, 0xC0F, hotkey[0] | 0x4000, hotkey[1]))
                    answer = dict(answer, hotkey=registered)
                reply(answer)
            if guard.done is not None:
                break
            reply(guard.check())
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                if msg.message == 0x0312 and guard.armed:  # WM_HOTKEY
                    reply(guard.recover("emergency shortcut"))
            time.sleep(0.05)
    finally:
        guard.close()
        if registered:
            user32.UnregisterHotKey(None, 0xC0F)
        pipe.close()
        kernel32.ReleaseMutex(mutex)
        kernel32.CloseHandle(mutex)
    return 0


if __name__ == "__main__":
    sys.exit(main())
