# cursorfx

An animated, themed Windows pointer with a click-through effects layer. Four original themes, 72 effects. Python 3.11+, Pillow and ctypes only. The package has no Jarvis or Freefall imports, so it can move to its own repository as is.

## Parts

| Module | Role |
| --- | --- |
| `art.py` | Pointer artwork for 11 cursor roles in 4 themes, drawn from vector outlines. `.cur` and `.ani` encoders. |
| `core.py` | Drawing surface (alpha body plus emissive light layer), primitives, effect registry. |
| `themes/` | The catalog: `solar.py`, `rubber.py`, `gale.py`, `storm.py`, 18 effects each. `manifest.json` lists them. |
| `director.py` | Turns pointer samples and events into effects: trails, turns, stops, clicks, drags, typing, submits. |
| `cursor.py` | Temporary system cursor replacement: snapshot, apply with rollback, restore and verify. |
| `guard.py` | Recovery helper process. Restores the cursors if the renderer dies, stalls or loses its pipe, or on the emergency shortcut. |
| `renderer.py` | The effects process: raw input, accessibility watcher, layered window, frame loop, lifecycle. |
| `a11y.py` | Out-of-context WinEvents and MSAA for carets, buttons and search fields. No text or key codes. |
| `layer.py` | The topmost, click-through, non-activating layered window, excluded from screen capture. |
| `host.py` | Parent-side controller (`CursorHost`) and the event sanitizer. |
| `preview.py` | Local preview: sandbox, all 72 effects by name, replay a theme, compare four. |
| `fakes.py` | Fake Windows for tests. |
| `bench.py`, `crashtest.py`, `manifest.py`, `restore.py` | Benchmark, real-process recovery tests in dry mode, manifest writer, emergency restore. |

## Use

```python
from cursorfx.host import CursorHost

host = CursorHost(on_status=print, tag=MY_INJECTED_INPUT_TAG)
host.start(dict(theme="solar", enabled=True, pointer=True, fps=60))
host.event("down", x=800, y=500, button="left")   # your own injected input, if any
host.event("submit", rect=(100, 40, 600, 72))       # a search you ran
host.restore()                                      # Windows pointer back now
host.stop()
```

Run it as a tray app with `pythonw scripts/cursorfx/app.py` (`controls.py` holds the shared menu and settings, `tray.py` the notification icon, `shortcut.py` makes a `.lnk` with the themed icon). Run `python scripts/cursorfx/preview.py` for the preview. Effect IDs are `theme.row.name`, for example `storm.03.fast_sweep`.
