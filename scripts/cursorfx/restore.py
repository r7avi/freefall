"""Emergency restore: reload the Windows cursor scheme for this session (SPI_SETCURSORS, nothing written).

    python scripts/cursorfx/restore.py      or      Jarvis.cmd --restore-cursor
Safe to run any time, even when nothing was replaced. Signing out also restores the cursors.
"""

import os
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    __package__ = "cursorfx"

from cursorfx.host import restore_now  # noqa: E402

if __name__ == "__main__":
    ok = restore_now()
    print("Windows cursor scheme reloaded." if ok else "Windows did not confirm the reload.")
    sys.exit(0 if ok else 1)
