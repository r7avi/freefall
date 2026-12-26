# Project structure

| Path | Contents |
| --- | --- |
| `src/freefall/` | Python brain. `cli.py` runs tasks. `config.py` holds config and key env defaults. |
| `src/freefall/act/` | Input execution. `executor.py` is the only path for injected input. |
| `src/freefall/safety/` | Safety gate, confirmations, kill switch. Maintainers own this code. |
| `src/freefall/capture/` | Screen capture backends, display picking, frame gating. |
| `src/freefall/providers/` | Model adapters (httpx only). Register each vendor in `VENDORS` in `__init__.py`. |
| `src/freefall/decide/` | Deciders that implement the `Decider` protocol in `base.py`. |
| `src/freefall/audio/`, `live/`, `point/`, `tasks/`, `brain/`, `server/`, `mcp/` | Voice, live sessions, pointer lane, task lists, planner, local server, MCP. |
| `clients/` | Rust clients: `core` (shared), `windows`, `linux`, `protocol`, `brain`. |
| `app/` | Swift macOS app. |
| `protocol/` | Wire protocol JSON schema. |
| `scripts/` | Benchmarks, e2e suite, install and DMG scripts, CI helpers, and the Jarvis modules. |
| `tests/` | Pytest suite. `conftest.py` stubs network warm-up and holds the Windows skips. |
| `runs/`, `.scratch/`, `.tools/`, `.venv/` | Git-ignored output, caches, voice models and environments. Don't commit them. |

## Jarvis (this branch)

The Jarvis code lives in `scripts/jarvis*.py`, outside the package. `Jarvis.cmd` starts it through `.venv\Scripts\pythonw.exe`.

| Module | Role |
| --- | --- |
| `jarvis_widget.py` | Tkinter orb, menus, settings, conversation window. Main entry point. |
| `jarvis.py` | Console mode, key storage, DeepSeek chat through Freefall providers (`MODEL`), `--check` and `--key`. |
| `jarvis_tasks.py` | Wake-word detection (`Wake`), local answers, and separate conversation and desktop job queues (`Jobs`). |
| `jarvis_desktop.py` | Local app launches, browser and search URLs, on-demand screen questions (`Screen`). |
| `jarvis_voice.py` | Voice packs, interruptible playback, microphone streaming. |
| `jarvis_audio.py` | Local audio worker process. It makes no network calls. |
| `jarvis_speech.py` | Isolated speech worker that runs in `.venv\speech`. Only PCM or reply text crosses the pipe. |
| `jarvis_kokoro.py` | Downloads Kokoro assets and verifies them by size and SHA-256. |
| `jarvis_tray.py` | Notification area icon (pywin32). |
| `jarvis_art.py` | Draws the orb with Pillow. No image assets. |

Tests: `tests/test_jarvis.py` loads `scripts/jarvis.py` by file path. `tests/test_jarvis_widget.py` puts `scripts/` on `sys.path` and is skipped on non-Windows platforms.

Jarvis hooks into the brain through optional `args` attributes in `src/freefall/cli.py`: `on_failure`, `on_stop_ready`, `on_result`, `confirm_action`, `ask_live`. Read them with `getattr(args, name, default)` so the plain CLI keeps working without them.
