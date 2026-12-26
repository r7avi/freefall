"""Measure cursorfx: offline frame cost per effect and scene, then a real renderer process (themed
pointer off, so the desktop cursor is never touched) for idle and active CPU, memory, input-to-effect
delay and timer jitter in a neighbouring process.

    python scripts/cursorfx/bench.py
Nothing moves the real pointer. Active load comes from synthetic clicks and wheel steps sent to the
renderer, drawn at the current pointer position.
"""

import ctypes
import os
import statistics
import subprocess
import sys
import time
from ctypes import wintypes

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    __package__ = "cursorfx"

from cursorfx import scenes  # noqa: E402
from cursorfx.core import CATALOG, ORDER, Paint  # noqa: E402
from cursorfx.director import Director, Settings  # noqa: E402


def effect_costs():
    worst = []
    for spec in sorted(CATALOG.values(), key=lambda s: s.id):
        hold, end = scenes.timeline(spec)
        samples = []
        for i in range(8):
            t = (hold if spec.continual else 0) * 0.5 + end * i / 8 * 0.95
            live = scenes.instance(spec, seed=3)
            start = time.perf_counter()
            p = Paint(0, 0, scenes.W, scenes.H, ss=2)
            p.ps = 32
            scenes.draw(spec, live, t, p)
            p.compose(bgra=True).tobytes()
            samples.append((time.perf_counter() - start) * 1000)
        worst.append((max(samples), statistics.median(samples), spec.id))
    worst.sort(reverse=True)
    return worst


def scene_cost(theme, seconds=2.0, fps=60):
    """A busy interaction on a fake clock: a fast sweep, clicks, a drag and wheel steps."""
    d = Director(Settings(theme=theme))
    times = []
    t = 0.0
    for i in range(int(seconds * fps)):
        t = i / fps
        x = 400 + 300 * __import__("math").cos(t * 3)
        y = 400 + 200 * __import__("math").sin(t * 5)
        d.pointer(t, x, y)
        if i % 15 == 0:
            d.event(t, "down", x, y)
        if i % 15 == 4:
            d.event(t, "up", x, y)
        if i % 20 == 10:
            d.event(t, "wheel", x, y, delta=120)
        start = time.perf_counter()
        drawn = d.render(t)
        if drawn:
            drawn[0].compose(bgra=True).tobytes()
        times.append((time.perf_counter() - start) * 1000)
    times.sort()
    return statistics.median(times), times[int(len(times) * 0.95)], times[-1]


class Proc:
    """CPU time and working set of another process (GetProcessTimes, GetProcessMemoryInfo)."""

    def __init__(self, pid):
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        self.k = k
        k.OpenProcess.restype = wintypes.HANDLE
        self.h = k.OpenProcess(0x1000 | 0x0010, False, pid)

    def cpu(self):
        c, e, kt, ut = (wintypes.FILETIME() for _ in range(4))
        self.k.GetProcessTimes(self.h, *(ctypes.byref(v) for v in (c, e, kt, ut)))
        return sum((v.dwHighDateTime << 32 | v.dwLowDateTime) for v in (kt, ut)) / 1e7

    def memory(self):
        class PMC(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
                (n, ctypes.c_size_t) for n in ("peak", "ws", "a", "b", "c", "d", "pf", "ppf")
            ]

        m = PMC()
        m.cb = ctypes.sizeof(m)
        ctypes.WinDLL("psapi").GetProcessMemoryInfo(self.h, ctypes.byref(m), m.cb)
        return m.ws / 1e6


JITTER = """
import time
lat = []
end = time.perf_counter() + {secs}
while time.perf_counter() < end:
    t = time.perf_counter(); time.sleep(0.01); lat.append((time.perf_counter() - t - 0.01) * 1000)
lat.sort(); print(round(lat[len(lat) // 2], 2), round(lat[int(len(lat) * 0.99)], 2))
"""


def jitter(secs=3.0):
    out = subprocess.run(
        [sys.executable, "-c", JITTER.format(secs=secs)], capture_output=True, text=True
    ).stdout.split()
    return float(out[0]), float(out[1])


def live_process():
    from cursorfx.host import CursorHost

    host = CursorHost(tag=0x05C7D1FE)
    base_jitter = jitter()
    host.start(dict(theme="solar", enabled=True, pointer=False, fps=60, reduced=True))  # no idle flourish
    time.sleep(1.5)
    first = host.query_stats()
    proc = Proc(first["pid"])  # the renderer interpreter itself, not the venv launcher
    c0, t0 = proc.cpu(), time.monotonic()
    time.sleep(3)
    idle_cpu = (proc.cpu() - c0) / (time.monotonic() - t0) * 100
    idle_mem = proc.memory()
    stop = time.monotonic() + 4

    def drive():
        import threading

        def run():
            i = 0
            while time.monotonic() < stop:
                x, y = 600 + (i % 20) * 25, 500
                host.event("down", x=x, y=y, button="left")
                time.sleep(0.04)
                host.event("up", x=x, y=y, button="left")
                host.event("wheel", x=x, y=y, delta=120)
                time.sleep(0.08)
                i += 1

        th = threading.Thread(target=run)
        th.start()
        return th

    host.configure(dict(theme="solar", enabled=True, pointer=False, fps=60, reduced=False))
    c0, t0 = proc.cpu(), time.monotonic()
    th = drive()
    busy_jitter = jitter(3.5)
    th.join()
    active_cpu = (proc.cpu() - c0) / (time.monotonic() - t0) * 100
    stats = host.query_stats()
    active_mem = proc.memory()
    host.stop()
    return dict(
        idle_cpu=round(idle_cpu, 2),
        idle_mb=round(idle_mem, 1),
        active_cpu=round(active_cpu, 1),
        active_mb=round(active_mem, 1),
        stats=stats,
        jitter_without=base_jitter,
        jitter_with=busy_jitter,
    )


def main():
    worst = effect_costs()
    print("Offline frame cost per effect (260x180 scene, 2x supersampling, ms): slowest five")
    for mx, med, name in worst[:5]:
        print(f"  {name:32s} max {mx:5.2f}  median {med:5.2f}")
    print(f"  all 72: median of medians {statistics.median(m for _, m, _ in worst):.2f} ms")
    print("Busy scene on a fake clock (sweep + clicks + wheel), per theme: median / p95 / max ms")
    for theme in ORDER:
        med, p95, mx = scene_cost(theme)
        print(f"  {theme:7s} {med:5.2f} / {p95:5.2f} / {mx:5.2f}")
    if sys.platform == "win32":
        r = live_process()
        print("Renderer process (themed pointer off), measured on this PC:")
        print(f"  at rest, no effects: CPU {r['idle_cpu']}% of one core, working set {r['idle_mb']} MB")
        print(f"  active CPU {r['active_cpu']}% of one core, working set {r['active_mb']} MB")
        s = r["stats"] or {}
        print(
            f"  frames {s.get('frames')}, render {s.get('render_ms', 0):.2f} ms, upload {s.get('upload_ms', 0):.2f} ms, worst {s.get('max_ms', 0):.2f} ms"
        )
        print(f"  input to effect on screen: {s.get('delay_ms')} ms (last event)")
        print(
            f"  10 ms timer in another process, median / p99 lateness ms: without {r['jitter_without']}, with {r['jitter_with']}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
