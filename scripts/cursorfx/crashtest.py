"""Real-process recovery tests for the guard, in dry mode: the guard reads the live cursors but only
records its restore steps, so nothing on the desktop changes.

    python scripts/cursorfx/crashtest.py            # all scenarios
Scenarios: forced termination of the renderer's process tree, a stalled renderer, a clean disarm,
a renderer that leaves without disarming, and a second guard while one is active.
"""

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    __package__ = "cursorfx"

from cursorfx import guard  # noqa: E402

CHILD = """
import os, sys, time
sys.path.insert(0, {scripts!r})
from cursorfx import guard
name = "cursorfx-test-" + str(os.getpid())
guard.spawn(name, os.getpid(), stall={stall}, python={python!r}, dry={dry!r})
pipe = guard.connect(name)
print("guard", guard.pipe_peer(pipe.handle, client=False), flush=True)
pipe.send(op="arm")
print("reply", next(pipe.lines()), flush=True)
mode = {mode!r}
if mode == "disarm":
    pipe.send(op="disarm"); print("reply", next(pipe.lines()), flush=True); pipe.close(); sys.exit(0)
if mode == "bye":
    pipe.send(op="bye"); time.sleep(0.5); sys.exit(0)
while True:
    if mode == "beat":
        pipe.send(op="hb")
    time.sleep(0.3)
"""


def alive(pid):
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
    return str(pid) in out


def scenario(mode, kill=False, stall=1.5, wait=6.0):
    fd, name = tempfile.mkstemp(suffix=".log")
    os.close(fd)
    dry = Path(name)
    dry.write_text("")
    code = CHILD.format(
        scripts=str(Path(__file__).resolve().parents[1]), stall=stall, python=sys.executable, dry=str(dry), mode=mode
    )
    child = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    guard_pid = int(child.stdout.readline().split()[1])
    armed = child.stdout.readline().strip()
    if kill:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(child.pid)], capture_output=True)
    end = time.monotonic() + wait
    while time.monotonic() < end and alive(guard_pid):
        time.sleep(0.1)
    exited = not alive(guard_pid)
    if not kill:
        child.kill()
    child.wait()
    log = dry.read_text().split()
    dry.unlink()
    return dict(mode=mode, killed=kill, armed=armed, guard_exited=exited, restore_steps=log)


def main():
    results = [
        scenario("beat", kill=True),  # forced termination of the whole renderer tree
        scenario("silent", stall=1.5),  # the renderer stalls: no heartbeats
        scenario("disarm"),  # clean stop: the renderer restored itself
        scenario("bye"),  # the renderer leaves while armed
    ]
    ok = True
    for r in results:
        expect_restore = r["mode"] != "disarm"
        good = r["guard_exited"] and ("reload" in r["restore_steps"]) == expect_restore and "armed" in r["armed"]
        ok &= good
        print(("PASS " if good else "FAIL ") + str(r))
    # A single active owner: the named mutex refuses a second guard while one runs.
    first = guard.spawn("cursorfx-solo-a", os.getpid(), stall=30, python=sys.executable)
    pipe = guard.connect("cursorfx-solo-a")
    second = subprocess.run(
        [sys.executable, "-I", guard.__file__, "--pipe", "cursorfx-solo-b", "--owner", str(os.getpid())], timeout=15
    )
    pipe.send(op="bye")
    pipe.close()
    single = second.returncode == 3
    ok &= single
    print(("PASS " if single else "FAIL ") + f"second guard refused while one is active (exit {second.returncode})")
    del first
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
