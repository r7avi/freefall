"""Parent-side controller: starts the renderer process, sends settings and sanitized visual events,
and relays its status. Safe to call from any thread. It never blocks on the renderer.
"""

import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
KINDS = {"down", "up", "wheel", "type", "word", "submit", "verified", "invoke", "hover"}
BUTTONS = {"left", "right", "middle"}


def sanitize(kind, x=None, y=None, rect=None, button=None, delta=None, horizontal=None):
    """The only shape a visual event may take: a kind, integer coordinates, a rectangle, a button name
    and a wheel delta. Text, key codes and anything else are dropped here."""
    if kind not in KINDS:
        return None
    msg = {"op": "event", "kind": kind}
    try:
        if x is not None and y is not None:
            msg["x"], msg["y"] = int(round(float(x))), int(round(float(y)))
        if rect is not None:
            r = [int(round(float(v))) for v in rect]
            if len(r) == 4 and r[2] > r[0] and r[3] > r[1]:
                msg["rect"] = r
        if button in BUTTONS:
            msg["button"] = button
        if delta is not None:
            msg["delta"] = max(-1200, min(1200, int(delta)))
        if horizontal is not None:
            msg["horizontal"] = bool(horizontal)
    except (TypeError, ValueError):
        return None
    return msg


def pythonw():
    exe = Path(sys.executable)
    candidate = exe.with_name("pythonw.exe")
    return str(candidate if candidate.exists() else exe)


def restore_now():
    """Restore the Windows pointer from this process: one SPI_SETCURSORS reload. Used when the
    renderer is not answering. Idempotent."""
    if sys.platform != "win32":
        return False
    from .cursor import restore
    from .win32 import Api

    return restore(Api())[0]


class CursorHost:
    def __init__(self, on_status=None, tag=0, python=None, a11y=True, extra=()):
        self.on_status = on_status or (lambda status: None)
        self.tag, self.python, self.a11y, self.extra = tag, python or pythonw(), a11y, list(extra)
        self.proc = None
        self.lock = threading.Lock()
        self.status = {"status": "off", "detail": "Not started."}
        self.stats = queue.Queue()
        self.started = None

    @property
    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self, config):
        with self.lock:
            if self.alive:
                self._send(dict(config, op="config"))
                return True
            args = [self.python, "-I", str(HERE / "renderer.py"), "--tag", hex(self.tag)]
            if not self.a11y:
                args.append("--no-a11y")
            args += self.extra
            env = {k: v for k, v in os.environ.items() if not k.endswith(("_KEY", "_TOKEN", "_SECRET"))}
            try:
                self.proc = subprocess.Popen(
                    args,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    encoding="utf-8",
                    env=env,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except OSError as exc:
                self._status({"status": "trail", "detail": f"Effects could not start: {exc}"})
                return False
            self.started = time.monotonic()
            threading.Thread(target=self._read, args=(self.proc,), daemon=True).start()
            self._send(dict(config, op="config"))
            return True

    def _read(self, proc):
        for line in proc.stdout:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if "stats" in msg:
                self.stats.put(msg["stats"])
            elif "status" in msg or "note" in msg or "capture_excluded" in msg:
                self._status(msg)
        if proc is self.proc:
            code = proc.poll()
            # The guard restores the pointer if the renderer died while themed. Restore here too.
            if self.status.get("status") == "themed":
                restore_now()
            self._status({"status": "off", "detail": f"Effects stopped (exit {code}). Windows pointer restored."})

    def _status(self, msg):
        if "status" in msg:
            self.status = msg
        try:
            self.on_status(msg)
        except Exception:
            pass

    def _send(self, msg):
        proc = self.proc
        if proc is None or proc.poll() is not None:
            return False
        try:
            proc.stdin.write(json.dumps(msg) + "\n")
            proc.stdin.flush()
            return True
        except (OSError, ValueError):
            return False

    def send(self, msg):
        with self.lock:
            return self._send(msg)

    def configure(self, config):
        return self.start(config) if not self.alive else self.send(dict(config, op="config"))

    def event(self, kind, **data):
        msg = sanitize(kind, **data)
        return self.send(msg) if msg else False

    def query_stats(self, timeout=1.0):
        while not self.stats.empty():
            self.stats.get_nowait()
        if not self.send({"op": "stats"}):
            return None
        try:
            return self.stats.get(timeout=timeout)
        except queue.Empty:
            return None

    def restore(self):
        """Restore Windows Cursor: ask the renderer, and reload the scheme directly as well, so it
        works even when the renderer is suspended or stalled."""
        self.send({"op": "restore"})
        return restore_now()

    def stop(self, timeout=2.0):
        with self.lock:
            proc, self.proc = self.proc, None
        if proc is None:
            return
        try:
            proc.stdin.write(json.dumps({"op": "stop"}) + "\n")
            proc.stdin.flush()
            proc.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)
        if self.status.get("status") == "themed":
            restore_now()
        self._status({"status": "off", "detail": "Effects off. Windows pointer restored."})
