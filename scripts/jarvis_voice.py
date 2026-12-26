"""Local voice pack, interruptible playback and microphone streaming for Freefall."""

import base64
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import threading
import wave
from contextlib import suppress
from pathlib import Path
from queue import Empty, Full, Queue
from time import monotonic

import httpx
import sounddevice as sd

import jarvis
import jarvis_kokoro
from jarvis import ROOT, SPEECH, spoken_text
from jarvis_kokoro import setup_george

PACK = ROOT / ".tools/voice"
MODEL = PACK / "en_GB-northern_english_male-medium.onnx"
URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/northern_english_male/medium/"
HASH = "41199d55776c142c151e018cf77bea80ca5f01b7b834f81cd781df5b751bf2fb"
PHRASES = {
    "ready": "Yes, sir?",
    "here": "At your service, sir.",
    "queued": "Added to the queue.",
    "stopped": "Stopped.",
    "cancelled": "Cancelled.",
}


def background(fn, *args):
    thread = threading.Thread(target=fn, args=args, daemon=True)
    thread.start()
    return thread


def clean_env():
    return {
        **{k: v for k, v in os.environ.items() if not k.endswith(("_KEY", "_SECRET", "_TOKEN"))},
        "HF_HUB_OFFLINE": "1",
    }


def worker(mode):
    # Ryan is the only online voice, so it runs in the speech worker rather than the offline audio worker.
    script = "scripts/jarvis_speech.py" if mode == "ryan" else "scripts/jarvis_audio.py"
    return subprocess.Popen(
        [str(SPEECH), "-I", str(ROOT / script), mode],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
        env=clean_env(),
    )


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def setup_pack(report):
    PACK.mkdir(parents=True, exist_ok=True)
    config = MODEL.with_suffix(".onnx.json")
    need_voice = not MODEL.is_file() or digest(MODEL) != HASH
    if need_voice or not config.exists():
        report("Downloading UK voice")
        with httpx.Client(follow_redirects=True, timeout=35) as client:
            for path in (config, MODEL):
                if path == MODEL and not need_voice:
                    continue
                tmp = path.with_suffix(path.suffix + ".partial")
                with client.stream("GET", URL + path.name) as response, tmp.open("wb") as stream:
                    response.raise_for_status()
                    for block in response.iter_bytes():
                        stream.write(block)
                        if stream.tell() > (80_000_000 if path == MODEL else 200_000):
                            raise ValueError("Unexpected voice file size")
                if path == MODEL and digest(tmp) != HASH:
                    raise ValueError("Voice checksum changed")
                if path == config and json.loads(tmp.read_bytes())["audio"]["sample_rate"] != 22050:
                    raise ValueError("Unexpected sample rate")
                tmp.replace(path)
    site = SPEECH.parents[1] / "Lib/site-packages"
    if not (site / "piper_tts-1.9.2.dist-info").exists() or not (site / "pathvalidate-3.3.1.dist-info").exists():
        report("Installing Piper")
        uv = shutil.which("uv") or str(Path.home() / ".local/bin/uv.exe")
        subprocess.run(
            [
                uv,
                "pip",
                "install",
                "--python",
                str(SPEECH),
                "--no-deps",
                "--only-binary",
                ":all:",
                "--require-hashes",
                "-r",
                str(ROOT / "scripts/jarvis-voice-windows.txt"),
            ],
            check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
            env=clean_env(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=180,
        )


class Audio:
    def __init__(self, post):
        self.post = post
        self.shutdown = threading.Event()
        self.pause = threading.Event()
        self.device = None
        self.restart = threading.Event()
        self.outbox = Queue()
        self.listener = self.synth = self.backup = None
        self.epoch = 0
        self.voice_name = "ryan"
        self.playq = Queue(maxsize=3)
        self.cache = None
        self.available = threading.Event()
        self.playing = False
        self.hearing = None
        self.last_play = -100.0
        self.last_phrase = ""
        self.installing = threading.Lock()
        self.talking = threading.Lock()

    def start(self):
        background(self.record)
        background(self.prepare)
        background(self.output)
        background(self.install)

    def install(self):
        if not self.installing.acquire(False):
            return
        proc = None
        name = self.voice_name
        self.available.clear()

        def report(status):
            self.post("voice", status)

        try:
            if name == "george":
                setup_george(report, clean_env(), self.shutdown)
            elif name == "piper":
                setup_pack(report)
            if self.shutdown.is_set():
                return
            report({"george": "Loading George", "piper": "Loading Piper", "ryan": "Loading Ryan"}[name])
            proc = worker({"george": "george", "piper": "speak", "ryan": "ryan"}[name])
            cache = (
                PACK
                / {"george": "kokoro-bm-george-v1-097", "piper": "phrases-" + HASH[:8], "ryan": "ryan-en-gb-v1"}[name]
            )
            cache.mkdir(parents=True, exist_ok=True)
            for label, phrase in PHRASES.items():
                if self.shutdown.is_set():
                    return
                dest = cache / (label + ".wav")
                if not dest.exists() or (label == "ready" and name != "ryan"):
                    try:
                        data = self.synthesize(proc, phrase)
                    except ValueError:
                        if name != "ryan":
                            raise
                        continue  # Offline: Ryan phrases are rendered later, with Kokoro as the fallback.
                    tmp = dest.with_suffix(".tmp")
                    tmp.write_bytes(data)
                    tmp.replace(dest)
            with self.talking:
                if self.synth:
                    self.synth.terminate()
                self.cache = cache
                self.synth, proc = proc, None
            report(
                {"george": "Kokoro  /  George", "piper": "Piper  /  English UK", "ryan": "Ryan  /  Microsoft neural"}[
                    name
                ]
            )
        except Exception as exc:
            report("Voice unavailable  /  retry")
            self.post(
                "note",
                f"{name.title()} setup failed ({exc if isinstance(exc, ValueError) else type(exc).__name__}). Choose Retry voice or change voice in the Jarvis tray menu.",
            )
        finally:
            if proc:
                proc.terminate()
            self.available.set()
            self.installing.release()

    @staticmethod
    def synthesize(proc, text):
        proc.stdin.write((json.dumps(text) + "\n").encode())
        proc.stdin.flush()
        result = json.loads(proc.stdout.readline())
        if "error" in result:
            raise ValueError("Speech worker: " + str(result["error"]))
        return base64.b64decode(result["audio"])

    def choose(self, name):
        if self.installing.locked() or name not in {"george", "piper", "ryan"}:
            return False
        self.interrupt()
        self.voice_name = name
        self.available.clear()
        with self.talking:
            if self.synth:
                self.synth.terminate()
                self.synth = None
        background(self.install)
        return True

    def fallback(self, text):
        """Kokoro George for a Ryan reply that the online service could not render."""
        if not (jarvis_kokoro.PACK / "runtime/.ready-0.6.1").exists():
            return None
        try:
            if self.backup is None or self.backup.poll() is not None:
                self.backup = worker("george")
            return self.synthesize(self.backup, text)
        except Exception:
            if self.backup:
                self.backup.terminate()
            self.backup = None
            return None

    def render(self, text):
        with self.talking:
            if not self.synth:
                return None
            try:
                for name, phrase in PHRASES.items():
                    cached = self.cache / (name + ".wav")
                    if phrase == text and (cached.exists() or self.voice_name != "ryan"):
                        return cached.read_bytes()
                return self.synthesize(self.synth, text)
            except ValueError:
                # Ryan reports network errors per reply and keeps running. Speak this one with Kokoro.
                if self.voice_name == "ryan" and self.synth.poll() is None:
                    return self.fallback(text)
                return self.failed("ValueError")
            except Exception as exc:
                return self.failed(type(exc).__name__)

    def failed(self, reason):
        self.synth.terminate()
        self.synth = None
        self.post("voice", "Voice unavailable  /  retry")
        self.post("note", f"Speech stopped ({reason}). Retry the selected voice.")
        return None

    def say(self, text):
        text = spoken_text(jarvis.redact(jarvis.scrub(text)))
        if text:
            self.outbox.put((self.epoch, text))

    def interrupt(self):
        self.epoch += 1

    @staticmethod
    def chunks(text):
        """Sentences, merged up to about 160 characters, so the first one plays while the rest render."""
        parts, current = [], ""
        for sentence in re.split(r"(?<=[.!?;])\s+", text):
            if current and len(current) + len(sentence) > 160:
                parts.append(current)
                current = sentence
            else:
                current = (current + " " + sentence).strip()
        return [*parts, current] if current else parts

    def prepare(self):
        """Render queued replies sentence by sentence ahead of playback."""
        while not self.shutdown.is_set():
            try:
                epoch, text = self.outbox.get(timeout=0.25)
            except Empty:
                continue
            if epoch != self.epoch or not self.available.wait(timeout=6):
                continue
            parts = self.chunks(text)
            for i, part in enumerate(parts):
                if epoch != self.epoch or self.shutdown.is_set():
                    break
                data = self.render(part)
                if data is None:
                    break
                while epoch == self.epoch and not self.shutdown.is_set():
                    try:
                        self.playq.put((epoch, text, data, i == len(parts) - 1), timeout=0.2)
                        break
                    except Full:
                        continue

    def output(self):
        import pythoncom

        pythoncom.CoInitialize()
        try:
            while not self.shutdown.is_set():
                try:
                    epoch, text, data, last = self.playq.get(timeout=0.25)
                except Empty:
                    continue
                if epoch != self.epoch:
                    continue
                try:
                    # Let a new utterance finish before playing a background task result.
                    while (start := self.hearing) is not None and monotonic() - start < 34 and epoch == self.epoch:
                        if self.shutdown.wait(0.03):
                            return
                    if epoch != self.epoch:
                        continue
                    with (
                        wave.open(io.BytesIO(data), "rb") as wav,
                        sd.RawOutputStream(
                            samplerate=wav.getframerate(), channels=wav.getnchannels(), dtype="int16", latency="low"
                        ) as stream,
                    ):
                        self.last_phrase = text
                        self.playing = True
                        while epoch == self.epoch and (block := wav.readframes(1024)):
                            stream.write(block)
                        if epoch != self.epoch:
                            stream.abort()
                    if last and epoch == self.epoch:
                        self.post("spoke", epoch)
                except Exception as exc:
                    self.post("note", f"Speaker unavailable ({type(exc).__name__}). Check your audio output.")
                finally:
                    if self.playing:
                        self.last_play = monotonic()
                        self.playing = False
        finally:
            pythoncom.CoUninitialize()

    def read_events(self, proc):
        for line in proc.stdout:
            if self.listener is not proc or self.pause.is_set():
                return
            event = json.loads(line)
            if "ready" in event:
                self.post("mic", "ready")
            elif "error" in event:
                self.post("note", "Local recognition error: " + event["error"])
            else:
                self.post("sound", event)

    @staticmethod
    def devices():
        # One row per physical input using the MME host, which supports rate conversion.
        return [
            (i, dev["name"])
            for i, dev in enumerate(sd.query_devices())
            if dev["hostapi"] == 0 and dev["max_input_channels"] > 0 and i != 0
        ]

    def record(self):
        while not self.shutdown.is_set():
            if self.pause.is_set():
                self.shutdown.wait(0.1)
                continue
            self.restart.clear()
            self.post("mic", "starting")
            proc = None
            try:
                proc = worker("listen")
                self.listener = proc
                if not json.loads(proc.stdout.readline()).get("ready"):
                    raise RuntimeError("Whisper couldn't start")
                with sd.RawInputStream(
                    device=self.device, samplerate=16000, channels=1, dtype="int16", blocksize=512
                ) as mic:
                    self.post("mic", "ready")
                    background(self.read_events, proc)
                    while not self.shutdown.is_set() and not self.pause.is_set() and not self.restart.is_set():
                        block, _ = mic.read(512)
                        if self.shutdown.is_set() or self.pause.is_set() or self.restart.is_set():
                            break
                        # 0 is quiet, 1 is playback and 2 is the short speaker echo tail.
                        playing = 1 if self.playing else (2 if monotonic() - self.last_play < 0.23 else 0)
                        proc.stdin.write(bytes([playing]) + bytes(block))
                        proc.stdin.flush()
            except Exception as exc:
                if self.device is not None and not self.shutdown.is_set():
                    self.device = None
                    self.post("note", "Selected microphone unavailable. Retrying with the Windows default.")
                elif not self.shutdown.is_set():
                    self.post("mic", "offline")
                    self.post("note", f"Microphone or Whisper unavailable ({type(exc).__name__}). Retrying.")
                    self.shutdown.wait(6)
            finally:
                self.listener = None
                if proc:
                    proc.terminate()
                    proc.wait()
                    # Closing a buffered Windows pipe can flush bytes to a worker that already exited.
                    for stream in (proc.stdin, proc.stdout):
                        with suppress(OSError):
                            stream.close()

    def close(self):
        self.shutdown.set()
        self.interrupt()
        for proc in (self.listener, self.synth, self.backup):
            if proc:
                proc.terminate()
