"""The effects-layer process: pointer observation, the Director, the layered window and the themed
system cursor with its recovery guard.

It runs apart from the host so rendering never holds the host's interpreter, event loop, audio or
safety monitor. It reads JSON lines on stdin and writes status lines on stdout. It never injects input,
moves the pointer, takes focus, captures the screen or opens a network connection.

Mouse buttons and the wheel come from Raw Input (RIDEV_INPUTSINK). Raw input is delivered to this
process's queue after the fact, so it adds no latency to the system and cannot block or change events.
Events tagged by the host's own injector (`--tag`) are skipped: the host reports those itself.
"""

import argparse
import ctypes
import json
import os
import queue
import secrets
import sys
import threading
import time
from ctypes import wintypes

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    __package__ = "cursorfx"

from cursorfx import win32 as w  # noqa: E402
from cursorfx.cursor import CursorError, SystemCursor, restore  # noqa: E402
from cursorfx.director import Director, Metrics, Settings  # noqa: E402

SIZES = {"small": 0.85, "normal": 1.0, "large": 1.25, "huge": 1.6}
FULLSCREEN = {2, 3, 4}  # busy fullscreen app, Direct3D exclusive, presentation mode


def monitor_at(monitors, x, y):
    for m in monitors:
        if m[0] <= x < m[2] and m[1] <= y < m[3]:
            return m
    if not monitors:
        return (0, 0, 1920, 1080, 1.0, True)
    return min(monitors, key=lambda m: max(m[0] - x, 0, x - m[2]) ** 2 + max(m[1] - y, 0, y - m[3]) ** 2)


def pointer_size(api, factor):
    """Pointer pixels: the user's accessibility size at the primary monitor's DPI, times `factor`."""
    primary = next((m for m in api.monitors() if m[5]), None)
    scale = primary[4] if primary else 1.0
    base = max(32, api.cursor_base_size())
    return int(round(base * scale * factor / 4) * 4)


class Out:
    def __init__(self, stream=None):
        self.stream = stream or sys.stdout
        self.lock = threading.Lock()

    def __call__(self, **message):
        try:
            with self.lock:
                self.stream.write(json.dumps(message) + "\n")
                self.stream.flush()
        except (OSError, ValueError):
            pass


class Lifecycle:
    """Owns the themed cursor and the guard. Separate from the window so tests drive it with fakes."""

    def __init__(self, api, out, guard_factory=None, folder=None):
        self.api, self.out = api, out
        self.cursor = SystemCursor(api, folder)
        self.guard_factory = guard_factory
        self.guard = None
        self.mode = "off"  # off | themed | trail
        self.detail = ""
        self.theme, self.size = "solar", 32
        self.paused = set()

    def status(self):
        self.out(status=self.mode, detail=self.detail, theme=self.theme, paused=sorted(self.paused))

    def start(self, theme, size, hotkey=None):
        """Bring up the guard, then the themed cursor. Any failure leaves the native cursor and trail-only mode."""
        self.theme, self.size = theme, size
        if self.mode == "themed":
            return self.swap(theme, size)
        if self.api.high_contrast():
            return self.fallback("High contrast is on. Windows keeps its own pointer.")
        try:
            if self.guard is None:
                self.guard = self.guard_factory(hotkey)
            reply = self.guard.arm()
            if reply.get("ok") != "armed":
                raise CursorError(reply.get("error", "the recovery helper did not arm"))
            self.cursor.take_snapshot()
            self.cursor.apply(theme, size)
        except Exception as exc:
            self._drop_guard(restored=False)
            return self.fallback(f"Themed pointer unavailable: {str(exc)[:120]}")
        self.mode, self.detail = "themed", "Themed pointer on. Recovery helper armed."
        self.status()
        self.prebuild(size)
        return True

    def prebuild(self, size):
        """Write the other themes' cursor files in the background, so a later switch is instant."""
        from cursorfx.cursor import prepare
        from cursorfx.director import ORDER

        def work():
            for theme in ORDER:
                try:
                    prepare(theme, size, self.cursor.folder)
                except OSError:
                    return

        threading.Thread(target=work, name="cursorfx-prebuild", daemon=True).start()

    def swap(self, theme, size):
        self.theme, self.size = theme, size
        try:
            self.cursor.apply(theme, size)
        except Exception as exc:
            self.stop("restored")
            return self.fallback(f"Theme change failed, Windows pointer restored: {str(exc)[:100]}")
        self.detail = "Themed pointer on. Recovery helper armed."
        self.status()
        return True

    def fallback(self, why):
        self.mode, self.detail = "trail", why + " Effects run with the Windows pointer."
        self.status()
        return False

    def stop(self, mode="off"):
        """Restore the Windows pointer now. Idempotent and safe after a partial start."""
        if self.cursor.active:
            ok, _ = self.cursor.restore()
            if not ok:
                restore(self.api, self.cursor.snapshot)
        self._drop_guard(restored=True)
        self.mode = mode if mode != "restored" else "trail"
        return True

    def pause(self, reason):
        """Suspend the themed pointer (lock, protected desktop, fullscreen). Effects pause too."""
        if reason in self.paused:
            return
        first = not self.paused
        self.paused.add(reason)
        if first and self.cursor.active:
            self.cursor.restore()
        self.status()

    def resume(self, reason):
        if reason not in self.paused:
            return
        self.paused.discard(reason)
        if not self.paused and self.mode == "themed" and not self.cursor.active:
            try:
                self.cursor.take_snapshot()
                self.cursor.apply(self.theme, self.size)
            except Exception as exc:
                self.stop("restored")
                self.fallback(f"Could not reapply the pointer: {str(exc)[:100]}")
                return
        self.status()

    def yielded(self, why):
        """Our arrow was replaced from outside (a new scheme, or another program). Do not fight it:
        reload the user's current scheme once, which keeps a newly chosen scheme and also clears ours
        if the change was something else, then continue with effects only."""
        self.cursor.release()
        restore(self.api)
        if self.guard is not None:
            self.guard.release()
            self.guard = None
        self.fallback(why)

    def check(self):
        """Periodic read-back. Returns False if our pointer was replaced from outside."""
        if self.mode == "themed" and self.cursor.active and not self.cursor.still_ours():
            self.yielded("Windows cursor scheme changed, so the themed pointer stepped aside.")
            return False
        return True

    def heartbeat(self):
        if self.guard is not None:
            if not self.guard.beat():
                # The guard is gone: without a way back, the themed pointer must not stay.
                self.stop("restored")
                self.fallback("Recovery helper stopped, Windows pointer restored.")

    def guard_said(self, msg):
        if msg.get("ok") == "restored":
            self.cursor.release()
            self.guard = None
            why = msg.get("why", "")
            self.fallback(
                "Windows pointer restored by the emergency shortcut."
                if "shortcut" in why
                else f"Windows pointer restored ({why})."
            )

    def _drop_guard(self, restored):
        if self.guard is not None:
            try:
                self.guard.disarm() if restored else self.guard.close()
            finally:
                self.guard = None

    def close(self):
        self.stop("off")
        self.cursor.close()


class GuardClient:
    """The renderer's end of the guard pipe."""

    def __init__(self, hotkey, inbox, dry=None):
        from cursorfx import guard

        self.name = f"cursorfx-{os.getpid()}-{secrets.token_hex(8)}"
        self.proc = guard.spawn(self.name, os.getpid(), hotkey, dry=dry)
        self.pipe = guard.connect(self.name)
        self.pid = guard.pipe_peer(self.pipe.handle, client=False)
        self.replies = queue.Queue()
        self.inbox = inbox
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for msg in self.pipe.lines():
            if msg.get("ok") == "restored":
                self.inbox.put(("guard", msg))
            else:
                self.replies.put(msg)
        self.inbox.put(("guard_gone", None))

    def _ask(self, op, timeout=5.0):
        self.pipe.send(op=op)
        try:
            return self.replies.get(timeout=timeout)
        except queue.Empty:
            return {"error": "the recovery helper did not answer"}

    def arm(self):
        return self._ask("arm")

    def beat(self):
        try:
            self.pipe.send(op="hb")
            return True
        except OSError:
            return False

    def disarm(self):
        try:
            self._ask("disarm", 2.0)
        except OSError:
            pass
        self.pipe.close()

    def release(self):
        try:
            self._ask("release", 2.0)
        except OSError:
            pass
        self.pipe.close()

    def close(self):
        try:
            self.pipe.send(op="bye")
        except OSError:
            pass
        self.pipe.close()


class Renderer:
    def __init__(self, api, out, tag=0, guard_factory=None, a11y=True, capturable=False, dry=None):
        from cursorfx.layer import Layer

        self.api, self.out, self.tag = api, out, tag
        self.inbox = queue.Queue()
        self.settings = Settings()
        self.director = Director(self.settings, Metrics(**{k: v for k, v in api.metrics().items() if k != "cursor"}))
        self.layer = Layer(self.wndproc, exclude=not capturable)
        if dry:
            from cursorfx.guard import DryApi

            life_api = DryApi(dry)
        else:
            life_api = api
        self.life = Lifecycle(life_api, out, guard_factory or (lambda hotkey: GuardClient(hotkey, self.inbox, dry)))
        self.enabled, self.size_name, self.hotkey, self.fullscreen_pause = True, "normal", None, True
        self.monitors = api.monitors()
        self.quiet = set()  # reasons the effects are paused
        self.running = True
        self.next_check = 0.0
        self.next_beat = 0.0
        self.stats = dict(frames=0, render_ms=0.0, upload_ms=0.0, max_ms=0.0, events=0, delay_ms=0.0)
        self.pending_delay = []
        self.moved = False
        self.last_wake = 0.0
        self.watch = None
        self.out(capture_excluded=self.layer.excluded)
        dev = w.RAWINPUTDEVICE(0x01, 0x02, w.RIDEV_INPUTSINK, self.layer.hwnd)
        self.raw = bool(w.user32.RegisterRawInputDevices(ctypes.byref(dev), 1, ctypes.sizeof(dev)))
        w.wtsapi32.WTSRegisterSessionNotification(self.layer.hwnd, 0)
        if a11y:
            try:
                from cursorfx.a11y import Watcher

                self.watch = Watcher(self.api, self.inbox)
                self.watch.start()
            except Exception as exc:  # accessibility is optional: effects still run without it
                self.out(note=f"typing and button effects unavailable: {str(exc)[:80]}")

    # Window messages

    def wndproc(self, hwnd, msg, wp, lp):
        try:
            if msg == w.WM_INPUT:
                self.raw_input(lp)
            elif msg == w.WM_NCHITTEST:
                return w.HTTRANSPARENT
            elif msg == w.WM_MOUSEACTIVATE:
                return w.MA_NOACTIVATE
            elif msg == w.WM_SETTINGCHANGE:
                self.inbox.put(("setting", int(wp)))
            elif msg in (w.WM_DISPLAYCHANGE, w.WM_DPICHANGED):
                self.inbox.put(("display", None))
            elif msg == w.WM_POWERBROADCAST:
                if wp == w.PBT_APMSUSPEND:
                    self.inbox.put(("pause", "sleep"))
                elif wp in (w.PBT_APMRESUMEAUTOMATIC, w.PBT_APMRESUMESUSPEND):
                    self.inbox.put(("resume", "sleep"))
            elif msg == w.WM_WTSSESSION_CHANGE:
                if wp in (w.WTS_SESSION_LOCK, w.WTS_CONSOLE_DISCONNECT, w.WTS_REMOTE_DISCONNECT):
                    self.inbox.put(("pause", "session"))
                elif wp == w.WTS_SESSION_UNLOCK:
                    self.inbox.put(("resume", "session"))
        except Exception:
            pass
        return w.user32.DefWindowProcW(hwnd, msg, wp, lp)

    def raw_input(self, lp):
        data = w.RAWINPUT()
        size = wintypes.UINT(ctypes.sizeof(data))
        if w.user32.GetRawInputData(
            ctypes.c_void_p(lp), w.RID_INPUT, ctypes.byref(data), ctypes.byref(size), ctypes.sizeof(w.RAWINPUTHEADER)
        ) in (0, 0xFFFFFFFF):
            return
        if data.header.dwType != w.RIM_TYPEMOUSE:
            return
        m = data.mouse
        flags = m.usButtonFlags
        if not flags:
            self.moved = True  # wake the loop so a trail starts on the next pass, not the next idle tick
            return
        if self.tag and m.ulExtraInformation == self.tag:
            return  # pure movement (sampled per frame) or the host's own injected input
        t = time.monotonic()
        for bit, kind, button in (
            (w.RI_LEFT_DOWN, "down", "left"),
            (w.RI_LEFT_UP, "up", "left"),
            (w.RI_RIGHT_DOWN, "down", "right"),
            (w.RI_RIGHT_UP, "up", "right"),
        ):
            if flags & bit:
                self.inbox.put(("input", dict(kind=kind, button=button, t=t)))
        if flags & (w.RI_WHEEL | w.RI_HWHEEL):
            delta = ctypes.c_short(m.usButtonData).value
            self.inbox.put(("input", dict(kind="wheel", delta=delta, horizontal=bool(flags & w.RI_HWHEEL), t=t)))

    # Commands

    def command(self, msg):
        op = msg.get("op")
        if op == "config":
            self.configure(msg)
        elif op == "event":
            data = {k: v for k, v in msg.items() if k in {"kind", "x", "y", "rect", "button", "delta", "horizontal"}}
            if data.get("rect") is not None:
                data["rect"] = tuple(data["rect"])
            data["source"] = "host"
            self.inbox.put(("input", dict(data, t=time.monotonic())))
        elif op == "restore":
            self.life.stop("restored")
            self.life.fallback("Windows pointer restored from the menu.")
        elif op == "stats":
            self.out(
                stats=dict(
                    self.stats,
                     quiet=sorted(self.quiet),
                    paused=sorted(self.life.paused),
                    mode=self.life.mode,
                    effects=len(self.director.effects),
                    samples=len(self.director.samples),
                    quality=round(self.director.quality, 2),
                    raw=self.raw,
                    excluded=self.layer.excluded,
                    pid=os.getpid(),
                    cpu_s=time.process_time(),
                )
            )
        elif op == "suspend":
            self.quiet.add("host:" + str(msg.get("reason", "")))
        elif op == "resume":
            self.quiet.discard("host:" + str(msg.get("reason", "")))
        elif op == "stop":
            self.running = False

    def configure(self, msg):
        s = self.settings
        for key in ("strength", "trail", "typing", "reduced", "fps"):
            if key in msg:
                setattr(s, key, msg[key])
        s.clean()
        self.director.set_theme(msg.get("theme", s.theme))
        self.fullscreen_pause = bool(msg.get("fullscreen_pause", self.fullscreen_pause))
        self.size_name = msg.get("size", self.size_name) if msg.get("size", self.size_name) in SIZES else "normal"
        hotkey = msg.get("hotkey", self.hotkey)
        pointer = msg.get("pointer", True)
        self.enabled = bool(msg.get("enabled", True))
        size = pointer_size(self.api, SIZES[self.size_name])
        self.director.pointer_px = size
        self.life.theme = self.director.settings.theme
        if not self.enabled or not pointer:
            self.life.stop("off" if not self.enabled else "restored")
            if self.enabled:
                self.life.fallback("Themed pointer off.")
            else:
                self.life.status()
            return
        if hotkey != self.hotkey and self.life.mode == "themed":
            self.life.stop("restored")  # the guard owns the shortcut: restart it with the new one
        self.hotkey = hotkey
        if self.life.paused:
            self.life.theme, self.life.size = self.director.settings.theme, size
            self.life.status()
            return
        self.life.start(self.director.settings.theme, size, hotkey)

    # Loop

    def handle(self, kind, data, now):
        if kind == "cmd":
            self.command(data)
        elif kind == "input":
            if self.quiet:
                return
            t = data.pop("t", now)
            k = data.pop("kind")
            if k in {"type", "word"} and data.get("rect") is None:
                # Jarvis typed: place it at the real caret of a supported, non-sensitive field, or skip.
                rect = self.watch.host_caret() if self.watch is not None else None
                if rect is None:
                    return
                data["rect"] = rect
                data.pop("x", None)
                data.pop("y", None)
            x, y, _, _ = self.api.cursor_info()
            data.setdefault("x", x)
            data.setdefault("y", y)
            self.director.event(now, k, **data)
            self.stats["events"] += 1
            self.pending_delay.append(t)
        elif kind == "setting":
            if data == 0x0057:  # SPI_SETCURSORS from someone else: the user's scheme reloaded
                self.life.check()
            elif data == 0x0043 and self.api.high_contrast():
                self.life.stop("restored")
                self.life.fallback("High contrast is on. Windows keeps its own pointer.")
        elif kind == "display":
            self.monitors = self.api.monitors()
            self.director.retire()
            size = pointer_size(self.api, SIZES[self.size_name])
            if size != self.director.pointer_px:
                self.director.pointer_px = size
                if self.life.mode == "themed" and not self.life.paused:
                    self.life.swap(self.director.settings.theme, size)
        elif kind == "pause":
            self.director.retire()
            self.life.pause(data)
        elif kind == "resume":
            self.life.resume(data)
        elif kind == "guard":
            self.life.guard_said(data)
        elif kind == "guard_gone":
            if self.life.mode == "themed":
                self.life.stop("restored")
                self.life.fallback("Recovery helper stopped, Windows pointer restored.")

    def periodic(self, now):
        if now >= self.next_beat:
            self.next_beat = now + 0.5
            self.life.heartbeat()
        if now < self.next_check:
            return
        self.next_check = now + 1.0
        desk = self.api.input_desktop()
        (self.life.pause if desk is None or desk.lower() != "default" else self.life.resume)("protected desktop")
        full = self.fullscreen_pause and self.api.notification_state() in FULLSCREEN
        (self.life.pause if full else self.life.resume)("fullscreen")
        for reason, on in (("protected", desk is None or desk.lower() != "default"), ("fullscreen", full)):
            (self.quiet.add if on else self.quiet.discard)(reason)
        clip, screen = self.api.clip_rect(), self.api.virtual_screen()
        (self.quiet.add if clip != screen else self.quiet.discard)("pointer locked")
        self.life.check()

    def run(self, stdin=None):
        stdin = stdin or sys.stdin
        threading.Thread(target=self._read, args=(stdin,), daemon=True).start()
        msg = wintypes.MSG()
        timer = w.kernel32.CreateWaitableTimerExW(None, None, 0x2, 0x1F0003)  # high resolution
        handles = (wintypes.HANDLE * 1)(timer)
        due = 0.0
        try:
            while self.running:
                now = time.monotonic()
                while w.user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, w.PM_REMOVE):
                    w.user32.TranslateMessage(ctypes.byref(msg))
                    w.user32.DispatchMessageW(ctypes.byref(msg))
                fresh = False
                while True:
                    try:
                        kind, data = self.inbox.get_nowait()
                    except queue.Empty:
                        break
                    self.handle(kind, data, now)
                    fresh = fresh or kind == "input"
                if not self.running:
                    break
                self.periodic(now)
                busy = self.director.active()
                # Slow idle motion needs few frames; anything else gets the full rate.
                rate = self.settings.fps if busy and not self.director.idle_only() else 20 if busy else 30
                woke = (fresh or self.moved) and not busy and now - self.last_wake >= 0.008
                self.moved = False
                if woke:
                    self.last_wake = now
                if now >= due or woke:
                    self.frame(now)
                    due = max(due + 1.0 / rate, now + 0.5 / rate)  # steady pacing without bursts
                wait = max(0.001, due - time.monotonic())
                when = ctypes.c_longlong(-int(wait * 1e7))
                w.kernel32.SetWaitableTimer(timer, ctypes.byref(when), 0, None, None, False)
                w.user32.MsgWaitForMultipleObjectsEx(
                    1, handles, int(wait * 1000) + 5, w.QS_ALLINPUT, w.MWMO_INPUTAVAILABLE
                )
        finally:
            self.close()

    def _read(self, stdin):
        for line in stdin:
            try:
                self.inbox.put(("cmd", json.loads(line)))
            except ValueError:
                continue
        self.inbox.put(("cmd", {"op": "stop"}))  # the host is gone

    def frame(self, now):
        if not self.enabled or self.quiet or self.life.paused:
            if self.layer.visible:
                self.director.retire()
                self.layer.hide()
            return
        x, y, showing, _ = self.api.cursor_info()
        if not showing:
            self.layer.hide()
            self.director.retire()
            return
        mon = monitor_at(self.monitors, x, y)
        self.director.scale = mon[4]
        self.director.clip = mon[:4]
        prev = self.director.samples[-1] if self.director.samples else None
        jump = prev is not None and monitor_at(self.monitors, prev[1], prev[2]) != mon
        self.director.pointer(now, x, y, teleport_px=0 if jump else (mon[2] - mon[0]) * 0.6)
        start = time.perf_counter()
        drawn = self.director.render(now, clip=mon[:4])
        mid = time.perf_counter()
        if drawn is None:
            self.layer.hide()
            return
        paint, area = drawn
        self.layer.show(area[0], area[1], paint.compose(bgra=True))
        end = time.perf_counter()
        self.director.cost((end - start) * 1000)
        s = self.stats
        s["frames"] += 1
        ms = (end - start) * 1000
        s["render_ms"] = s["render_ms"] * 0.95 + (mid - start) * 1000 * 0.05
        s["upload_ms"] = s["upload_ms"] * 0.95 + (end - mid) * 1000 * 0.05
        s["max_ms"] = max(s["max_ms"] * 0.999, ms)
        if self.pending_delay:
            s["delay_ms"] = round((time.monotonic() - min(self.pending_delay)) * 1000, 1)
            self.pending_delay.clear()

    def close(self):
        try:
            self.life.close()
        finally:
            if self.watch is not None:
                self.watch.stop()
            w.wtsapi32.WTSUnRegisterSessionNotification(self.layer.hwnd)
            self.layer.close()
            self.out(
                status="off", detail="Effects stopped. Windows pointer restored.", theme=self.settings.theme, paused=[]
            )


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", type=lambda v: int(v, 0), default=0, help="dwExtraInfo of the host's own injected input")
    ap.add_argument("--no-a11y", action="store_true")
    ap.add_argument(
        "--capturable", action="store_true", help="isolated visual checks only: allow screen capture of the layer"
    )
    ap.add_argument("--dry", help="crash tests only: record cursor changes in this file instead of making them")
    args = ap.parse_args(argv)
    w.set_dpi_aware()
    out = Out()
    api = w.Api()
    renderer = Renderer(api, out, tag=args.tag, a11y=not args.no_a11y, capturable=args.capturable, dry=args.dry)
    renderer.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
