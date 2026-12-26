# Tech stack

- **Brain:** Python 3.11+ (`.venv` here runs 3.13), packaged with setuptools from `src/`. The entry point is `freefall = freefall.cli:main`.
- **Mac app:** Swift in `app/`. It builds on macOS only.
- **Windows and Linux clients:** Rust workspace in `clients/`, toolchain 1.98.1. The wire protocol is `protocol/freefall-protocol.v1.json`. Change the protocol first, then the brain, then the clients.
- **Jarvis speech:** a separate Python 3.11 interpreter at `.venv\speech` (faster-whisper, edge-tts, av). Its dependencies stay out of the main environment so Freefall's pins stay intact.
- **Jarvis UI:** Tkinter, pywin32 (tray, mutex), Pillow (drawn orb), sounddevice (microphone), Kokoro ONNX and Piper voices under `.tools/`.

## Dependencies

- Every dependency is pinned to an exact version in `pyproject.toml`, because this tool injects input. Add one only when it is needed, pin it exactly, and add a comment saying why.
- No vendor SDKs. Provider adapters call the APIs with `httpx` and follow `providers/base.py` (`create(model, config)`, set `self.timing`, never put keys in errors).

## Commands (Windows, PowerShell, from the repo root)

`make` is not installed on this machine, so call the venv tools directly.

~~~powershell
.\.venv\Scripts\python.exe -m pytest                       # all tests
.\.venv\Scripts\python.exe -m pytest tests\test_jarvis.py tests\test_jarvis_widget.py
.\.venv\Scripts\ruff.exe check .                           # lint (E4, E7, E9, F, B, PLE)
.\.venv\Scripts\ruff.exe format --check .                  # format check (line length 120, LF endings)
.\Jarvis.cmd --check                                       # live DeepSeek connectivity check; uses network and the real key
~~~

The full merge gate is `make ci` (lint, schema, Python tests with coverage, Rust, Swift, security). It runs on CI for macOS and Linux.

## Testing rules

- Tests stay offline. They use no network and no real screen injection. Use `providers/fake.py`, `decide/fake.py`, `httpx.MockTransport` and synthetic frames.
- Bind local test servers to loopback only. Keep Win32 calls behind platform checks.
- A test that cannot pass on Windows yet is skipped by name in `tests/conftest.py`, with its reason and issue.
- Tests time out after 2 minutes (`tests/hang_guard.py`). Use `@pytest.mark.timeout_s(seconds)` for longer tests.
- On Windows, share one asyncio loop (`asyncio.Runner`) in tests that make many calls, instead of calling `asyncio.run` for each one.

## Style

Use type hints, small modules, and plain docstrings that say why. Follow ruff's selected rules and `ruff format`.
