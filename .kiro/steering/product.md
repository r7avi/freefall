# Product

Freefall is an open-source, model-agnostic voice-and-screen computer-use agent. The main target is macOS. Windows has an experimental CLI and Rust client. Freefall sees the screen and injects mouse and keyboard input, so safety is a priority in every change.

This checkout is on the `jarvis` branch. The branch adds **Jarvis**, a Windows desktop companion: a floating orb with wake-word voice control, local speech recognition and text-to-speech, DeepSeek chat, on-demand screen questions, and live Freefall desktop tasks. User-facing docs are in `JARVIS.md`.

## Non-negotiable rules

- **Safety gate.** It asks before sending messages or email, deleting, purchases and payments, and entering credentials. If no answer arrives within 60 s, the answer is no. Quitting an app or closing a window or tab asks even with confirmations off. Never weaken these rules. See `SECURITY.md`.
- **Dry-run is the default.** Anything that injects input goes through `act/executor.py`, the safety gate and the kill switch (Esc pressed twice).
- **No remote telemetry or analytics.** Logs are local JSONL only (`runs/`).
- **No secrets in code, tests, fixtures, logs or git history.** Provider errors never include keys. The Jarvis API key is DPAPI-encrypted in the Git-ignored `.env.jarvis.key`. Never read, print or commit it.
- **Privacy.** Jarvis has no background capture loop. Each screen question sends a single screenshot. Keep it that way, and keep the user informed when screen data leaves the machine.
