"""Create the CursorFX shortcut with its icon, like the Jarvis shortcut.

python scripts/cursorfx/shortcut.py            # CursorFX.lnk in the Freefall folder
python scripts/cursorfx/shortcut.py desktop    # also on your Desktop
"""

import os
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    __package__ = "cursorfx"

ROOT = Path(__file__).resolve().parents[2]


def make(folder):
    from win32com.client import Dispatch

    from cursorfx.app import icon_path

    link = Path(folder) / "CursorFX.lnk"
    shortcut = Dispatch("WScript.Shell").CreateShortcut(str(link))
    shortcut.TargetPath = str(ROOT / ".venv" / "Scripts" / "pythonw.exe")
    shortcut.Arguments = "-X utf8 scripts\\cursorfx\\app.py"
    shortcut.WorkingDirectory = str(ROOT)
    shortcut.IconLocation = f"{icon_path('solar')},0"
    shortcut.Description = "CursorFX animated cursor (tray app)"
    shortcut.Save()
    return link


if __name__ == "__main__":
    made = [make(ROOT)]
    if "desktop" in sys.argv[1:]:
        from win32com.client import Dispatch

        made.append(make(Dispatch("WScript.Shell").SpecialFolders("Desktop")))
    for link in made:
        print("created", link)
