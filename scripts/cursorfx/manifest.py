"""Write or check manifest.json: all 72 effects with ID, trigger, design, curve, duration and cleanup.

python scripts/cursorfx/manifest.py          # rewrite manifest.json
python scripts/cursorfx/manifest.py --check  # exit 1 if it is out of date
"""

import json
import os
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    __package__ = "cursorfx"

from cursorfx import themes  # noqa: E402

PATH = Path(__file__).with_name("manifest.json")


def text():
    return json.dumps({"version": 1, "count": len(themes.manifest()), "effects": themes.manifest()}, indent=1) + "\n"


if __name__ == "__main__":
    if "--check" in sys.argv:
        sys.exit(0 if PATH.exists() and PATH.read_text(encoding="utf-8") == text() else 1)
    PATH.write_text(text(), encoding="utf-8", newline="\n")
    print(f"wrote {PATH.name}: {themes.manifest().__len__()} effects")
