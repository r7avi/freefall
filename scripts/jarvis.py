"""Windows console for Freefall. Chat never starts a desktop session."""

import argparse
import asyncio
import base64
import io
import json
import os
import re
import subprocess
import sys
import wave
from getpass import getpass
from pathlib import Path

import httpx

from freefall import cli
from freefall.config import Config
from freefall.providers import Message, ProviderError, get_provider
from freefall.providers._http import aclose_all
from freefall.redact import redact
from freefall.typed_text import scrub

ROOT = Path(__file__).resolve().parents[1]
KEY_FILE = ROOT / ".env.jarvis.key"
SPEECH = ROOT / ".venv/speech/Scripts/python.exe"
MODEL = "deepseek:deepseek-flash"
GREETING = "At your service, Ravi. What shall we tackle first?"
SYSTEM = (
    "You are Jarvis, Ravi's voice assistant. Speak in clear, composed British English, "
    "with quiet confidence and occasional understated dry wit. Address Ravi as sir sparingly. "
    "Lead with the answer. Prefer one or two short, natural sentences unless asked for detail. "
    "Avoid markdown when speaking. You run on Ravi's Windows PC and a separate desktop agent can open apps, "
    "browse, search, type, click and send messages for you. It looks at the screen while it works, so it can "
    "act on whatever is open: this page, that button, the video, the email in front. Ravi speaks without "
    "typing, so requests can be loose or misheard; work out what he most likely wants. When Ravi asks you to "
    "do something on the computer (open, search, play, pause, scroll, click, type, reply, send, message, close, "
    "download, change a setting and the like), reply with exactly one line: "
    "ACTION: <a clear, complete instruction for the desktop agent, in English>. Write nothing else in that case. "
    "The instruction must stand alone, name the app or site, keep using the windows and tabs already open, "
    "and add nothing Ravi did not ask for. Describe what to click by how it looks when Ravi does (the photo of "
    "the person in yellow, the second video). You do control this PC through the agent: never say you cannot "
    "see or control the screen, and never ask Ravi to grant access or permission; write the ACTION line. "
    "Otherwise answer normally, never claim to have performed actions and never ask Ravi to type commands."
)
LIVE_TURNS, LIVE_SECONDS = 25, 300
# Added to every live desktop task. One line: a line break would make Freefall read a task list.
# No protected words (send, delete, close, ...) so it never changes what the safety gate asks about.
GUIDE = (
    " (Work in the windows and tabs that are already open; open a new tab or window only if this request "
    "asks for one. Do each step once and write done as soon as the request is complete.)"
)


def replace_key():
    save_key(getpass("DeepSeek API key (hidden) > ").strip())


def save_key(key):
    import win32crypt

    if not key.startswith("sk-") or len(key) < 20 or any(c.isspace() for c in key):
        raise ValueError("Expected a DeepSeek key beginning with sk-")
    data = win32crypt.CryptProtectData(key.encode(), "Freefall DeepSeek", None, None, None, 1)
    tmp = KEY_FILE.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(KEY_FILE)
    print("Saved the encrypted key for this Windows account.")


def configure():
    import win32crypt

    if not KEY_FILE.exists():
        replace_key()
    key = win32crypt.CryptUnprotectData(KEY_FILE.read_bytes(), None, None, None, 1)[1].decode()
    os.environ.update(
        DEEPSEEK_API_KEY=key,
        FREEFALL_DEEPSEEK_BASE_URL="https://api.deepseek.com",
        FREEFALL_PROVIDER=MODEL,
        FREEFALL_DECIDER="local",
        FREEFALL_DATA_DIR=str(ROOT / "runs/jarvis"),
        # Spoken tasks chain several steps (open, search, pick a result): room for them. Esc twice stops.
        FREEFALL_MAX_SECONDS=str(LIVE_SECONDS),
        # Room for a turn of drawing strokes (about 90 short lines) without the reply being cut off.
        FREEFALL_MAX_TOKENS="1400",
        FREEFALL_RUNS_DIR=str(ROOT / "runs/jarvis"),
    )


def spoken_text(text):
    text = re.sub(r"\x60\x60\x60.*?(?:\x60\x60\x60|$)", " The code is on screen. ", text, flags=re.S)
    text = re.sub(r"https?://\S+", "link on screen", text)
    text = " ".join(re.sub(r"[*#\x60_]", " ", text).split())
    if len(text) > 600:
        text = text[:560].rsplit(" ", 1)[0] + ". The rest is on screen."
    return text


def windows_wav(text):
    """Render into memory even on PCs where SAPI has no default output token."""
    from win32com.client import Dispatch

    voice = Dispatch("SAPI.SpVoice")
    for token in voice.GetVoices():
        if token.GetAttribute("Language").lower() == "809" and token.GetAttribute("Gender") == "Male":
            voice.Voice = token
            break
    audio = Dispatch("SAPI.SpMemoryStream")
    fmt = Dispatch("SAPI.SpAudioFormat")
    fmt.Type = 22  # SAFT22kHz16BitMono
    audio.Format = fmt
    voice.AudioOutputStream = audio
    voice.Rate = -1
    voice.Speak(text, 16)  # SVSFIsNotXML, including for model-generated text
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setparams((1, 2, 22050, 0, "NONE", ""))
        wav.writeframes(bytes(audio.GetData()))
    return buf.getvalue()


class Voice:
    def __init__(self, local=False):
        self.local = local
        self.worker = None

    def request(self, **request):
        if self.worker is None or self.worker.poll() is not None:
            env = {k: v for k, v in os.environ.items() if not k.endswith(("_KEY", "_TOKEN", "_SECRET"))}
            env["HF_HUB_OFFLINE"] = "1"
            self.worker = subprocess.Popen(
                [str(SPEECH), "-I", str(ROOT / "scripts/jarvis_speech.py")],
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
                encoding="ascii",
            )
        self.worker.stdin.write(json.dumps(request) + "\n")
        self.worker.stdin.flush()
        line = self.worker.stdout.readline()
        if not line:
            raise RuntimeError("Speech worker stopped.")
        result = json.loads(line)
        if "error" in result:
            raise RuntimeError(result["error"])
        return result

    def close(self):
        if self.worker is not None:
            self.worker.stdin.close()
            try:
                self.worker.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.worker.kill()
                self.worker.wait()
            self.worker.stdout.close()
            self.worker = None

    def listen(self):
        import sounddevice as sd

        pcm = bytearray()
        limit = 16000 * 2 * 45

        def capture(data, frames, timing, status):
            pcm.extend(bytes(data)[: limit - len(pcm)])
            if len(pcm) >= limit:
                raise sd.CallbackStop

        with sd.RawInputStream(samplerate=16000, channels=1, dtype="int16", callback=capture):
            input("Listening for up to 45 seconds. Press Enter to finish > ")
        print("Transcribing locally...", flush=True)
        return self.request(pcm=base64.b64encode(pcm).decode("ascii"))["text"]

    def say(self, text):
        import winsound

        text = redact(scrub(text))
        print(f"\nJarvis > {text}\n", flush=True)
        speech = spoken_text(text)
        if not speech:
            return
        if not self.local:
            try:
                data = self.request(speak=speech)["wav"]
                winsound.PlaySound(base64.b64decode(data), winsound.SND_MEMORY | winsound.SND_NODEFAULT)
                return
            except Exception as exc:
                print(f"British voice unavailable ({exc}). Using Windows speech. Type /edge to retry.")
                self.local = True
        try:
            winsound.PlaySound(windows_wav(speech), winsound.SND_MEMORY | winsound.SND_NODEFAULT)
        except Exception as exc:
            print(f"Could not play Windows speech ({type(exc).__name__}). Check the default speakers.")


async def chat(text, history, on_delta=None):
    """One chat turn. on_delta sees each streamed piece so speech can start before the reply ends.
    History gains one user and one assistant entry, and only once the reply is complete."""
    question = Message("user", text)
    messages = [Message("system", SYSTEM), *history, question]
    try:
        provider = get_provider(MODEL, Config())
        parts = []
        async for part in provider.stream(messages, images=(), max_tokens=900):
            parts.append(part)
            if on_delta is not None:
                on_delta(part)
        answer = "".join(parts).strip()
        if not answer:
            raise RuntimeError("DeepSeek returned an empty reply.")
        answer = redact(answer)
        history.extend([question, Message("assistant", answer)])
        del history[:-12]
        return answer
    finally:
        await aclose_all()


def close_stale_tasks(path=None):
    """Mark every unfinished Freefall task in Jarvis's task store done.

    Each Jarvis request stands alone, but Freefall keeps cancelled, failed and stopped requests
    as queued tasks and lists them in every later prompt ("#4 [queued] open WhatsApp ..."). The
    planner then mixed old requests into new ones. Returns how many were closed."""
    from freefall.tasks import TaskStore

    if path is None:
        # Set by configure(). Without it this is not Jarvis's own store, so it is left alone.
        if not os.environ.get("FREEFALL_DATA_DIR"):
            return 0
        path = Path(os.environ["FREEFALL_DATA_DIR"]) / "tasks.sqlite"
    path = Path(path)
    if not path.exists():
        return 0
    store = TaskStore(path)
    try:
        stale = [task for task in store.list() if task.status != "done"]
        for task in stale:
            store.done(task.id, reason="closed by Jarvis: each request stands alone")
        return len(stale)
    finally:
        store.close()


def desktop(task, live, *, controls=None):
    results = []
    try:
        close_stale_tasks()
    except Exception:
        pass  # a locked or damaged store must not block the request; Freefall reports its own errors
    if live:
        task = " ".join(task.split()) + GUIDE
    mode = ["--live", "--max-turns", str(LIVE_TURNS)] if live else ["--dry-run"]
    args = cli.build_parser().parse_args(["run", "--provider", MODEL, "--decider", "local", *mode, "--text=" + task])
    args.on_result = results.append
    errors = []
    args.on_failure = errors.append
    if controls is not None:
        if controls.screen is not None:
            if not controls.screen_authorized:
                return "Screen access is off."
            args.yes_live = live
        args.ask_live = controls.ask_live
        args.confirm_action = controls.confirm_action
        # Approvals are answered in this process (the card, or hands-free with no card). Without this,
        # Freefall took the app in front as a terminal after each auto-approval and refused every key.
        args.confirm_in_process = True
        args.on_stop_ready = controls.on_stop_ready
        if hasattr(controls, "on_posted"):
            args.on_posted = controls.on_posted
    cli.cmd_run(args)
    if not results:
        return redact(errors[-1]) if errors else "The screen task was cancelled or could not start."
    result = results[0]
    if live and result.status == "done" and hasattr(controls, "verified"):
        controls.verified()  # Freefall checked the result: the completion flourish may play
    prefix = "" if live else "Preview only. No actions were taken. "
    if result.status in {"done", "asked"}:
        return prefix + (result.summary or "Freefall finished.")
    if result.status == "unverified":
        return prefix + "I could not verify this. " + result.summary
    detail = redact(str(getattr(result, "error", "") or ""))[:240]
    if detail and controls is not None:
        controls.post("note", detail)
    return prefix + f"Freefall stopped with status {result.status}." + (" Check the conversation." if detail else "")


def interact(voice):
    history = []
    print("\nFREEFALL   /   JARVIS\n")
    print("Press Enter to start speaking, then Enter to finish. Or type a message.")
    print("Whisper runs locally. DeepSeek receives conversation text.")
    print(
        "Voice output uses Windows."
        if voice.local
        else "Microsoft Edge speech receives reply text. /local switches to Windows."
    )
    print("/screen previews a task. /live controls the desktop after confirmation.")
    print("Both screen modes share screen images with DeepSeek. Press Esc twice to stop a task.")
    print("/voice tests speech. /clear clears chat. /quit exits.\n")
    voice.say(GREETING)
    while True:
        line = input("You > ").strip()
        command, _, task = line.partition(" ")
        command = command.lower()
        if command == "/quit":
            return
        if command == "/clear":
            history.clear()
            print("Conversation cleared.")
            continue
        if command in {"/local", "/edge", "/voice"}:
            if command != "/voice":
                voice.local = command == "/local"
            voice.say(GREETING)
            continue
        screen = command in {"/screen", "/live"}
        if command.startswith("/") and not screen:
            print("Commands are /voice /local /edge /clear /screen /live /quit")
            continue
        text = task.strip() if screen else line
        if not text:
            try:
                text = voice.listen()
            except Exception as exc:
                print(f"Voice input failed ({exc}). Check your microphone and local Whisper setup, or type instead.")
                continue
            if not text:
                print("No clear speech detected. Try again.")
                continue
            print("Heard >", redact(text))
        try:
            if screen:
                print("This sends screen images and the task to DeepSeek.")
                if input("Type share to proceed > ").strip() != "share":
                    continue
                answer = desktop(text, command == "/live")
            elif re.fullmatch(r"(?:hey[,!.]?\s+)?jarvis[.!?, ]*", text, re.I):
                answer = "Yes, sir. How may I help?"
            else:
                answer = asyncio.run(chat(text, history))
        except httpx.HTTPError:
            answer = "I couldn't reach DeepSeek. Please check the internet connection."
        except ProviderError as exc:
            print(redact(str(exc)))
            answer = {
                401: "DeepSeek rejected the key. Run Jarvis.cmd --key to replace it.",
                402: "DeepSeek reports insufficient balance.",
                429: "DeepSeek is rate limiting requests. Please try again shortly.",
            }.get(exc.status, "DeepSeek could not answer. Please check the terminal.")
        except Exception as exc:
            print(redact(str(exc)))
            answer = "I couldn't complete that request."
        voice.say(answer)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--key", action="store_true", help="replace the encrypted DeepSeek key")
    parser.add_argument("--local", action="store_true", help="use Windows speech instead of Microsoft Edge speech")
    parser.add_argument("--check", action="store_true", help="send a short text request to DeepSeek")
    args = parser.parse_args()
    if args.key:
        try:
            replace_key()
        except ValueError as exc:
            print(exc)
            return 1
        return 0
    try:
        configure()
    except Exception:
        print("Could not read the encrypted key. Run Jarvis.cmd --key under your Windows account.")
        return 1
    if args.check:
        try:
            print(asyncio.run(chat("Answer with just the word ready.", [])))
            return 0
        except Exception as exc:
            print("DeepSeek check failed.", type(exc).__name__, redact(str(exc)))
            return 1
    voice = Voice(args.local)
    try:
        interact(voice)
    except (KeyboardInterrupt, EOFError):
        print("\nJarvis closed.")
    finally:
        voice.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
