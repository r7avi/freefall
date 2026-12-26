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
from collections import deque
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
    "ready": "Yes, boss?",
    "here": "At your service, sir.",
    "stopped": "Stopped.",
    "cancelled": "Cancelled.",
}


def phrase_file(cache, label):
    """The cached recording of one phrase. The name carries a hash of the words, so a changed
    phrase is rendered again instead of playing the old recording."""
    digest = hashlib.sha256(PHRASES[label].encode()).hexdigest()[:8]
    return cache / f"{label}-{digest}.wav"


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
        # Reply ids let a barge-in cut the reply being spoken while other queued results wait their turn.
        self.rid = 0
        self.dropped = set()
        self.unfinished = {}  # reply id: "text" or "stream", oldest first
        self.started = set()  # reply ids that have begun playing
        self.cut_at = None
        self.stops = deque(maxlen=20)  # seconds from interrupt to the speaker going quiet
        self.recovered = -100.0
        # Offset from the listener's clock to this process's monotonic clock, set at the ready handshake.
        self.clock_offset = 0.0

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
                dest = phrase_file(cache, label)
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
                    cached = phrase_file(self.cache, name)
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
        if monotonic() - self.recovered > 60 and not self.shutdown.is_set():
            # One automatic restart a minute, with the same voice. The voice is never switched.
            self.recovered = monotonic()
            background(self.recover)
        return None

    def recover(self):
        if not self.shutdown.wait(3):
            self.install()

    def say(self, text, turn=None):
        text = spoken_text(jarvis.redact(jarvis.scrub(text)))
        if text:
            self.rid += 1
            self.unfinished[self.rid] = "text"
            self.outbox.put((self.epoch, self.rid, text, turn))

    def stream(self, turn=None):
        """A reply spoken sentence by sentence while the model is still writing it."""
        self.rid += 1
        handle = SpeechStream(self, self.rid, self.epoch, turn)
        self.unfinished[self.rid] = "stream"
        self.outbox.put((self.epoch, self.rid, handle, turn))
        return handle

    def stale(self, epoch, rid):
        return epoch != self.epoch or rid in self.dropped or self.shutdown.is_set()

    def _done(self, rid):
        self.unfinished.pop(rid, None)
        self.started.discard(rid)

    def interrupt(self):
        """Stop speaking and drop every queued reply."""
        self.cut_at = monotonic() if self.playing else None
        self.epoch += 1
        self.dropped.clear()
        self.unfinished.clear()
        self.started.clear()

    def interrupt_current(self):
        """Stop the reply being heard, or the conversation reply being written. Other results
        that have not started yet wait until the user has finished speaking, then play."""
        for rid, kind in list(self.unfinished.items()):
            if rid in self.started or kind == "stream":
                self.cut_at = monotonic() if self.playing else None
                self.dropped.add(rid)
                self._done(rid)
                break
        if len(self.dropped) > 50:
            self.dropped = set(sorted(self.dropped)[-25:])

    def busy(self):
        return self.playing or not self.outbox.empty() or not self.playq.empty()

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

    def _queue(self, item):
        epoch, rid = item[0], item[1]
        while not self.stale(epoch, rid):
            try:
                self.playq.put(item, timeout=0.2)
                return True
            except Full:
                continue
        return False

    def _pieces(self, source):
        """Sentences to render: a whole reply split up front, or a stream read as it arrives."""
        if isinstance(source, str):
            parts = self.chunks(source)
            for i, part in enumerate(parts):
                yield part, source, i == len(parts) - 1
            return
        while not self.stale(source.epoch, source.rid):
            try:
                part = source.queue.get(timeout=0.25)
            except Empty:
                continue
            if part is None:
                yield None, source.text, True
                return
            yield part, source.text, False

    def prepare(self):
        """Render queued replies sentence by sentence ahead of playback, in order."""
        while not self.shutdown.is_set():
            try:
                epoch, rid, source, turn = self.outbox.get(timeout=0.25)
            except Empty:
                continue
            if self.stale(epoch, rid) or not self.available.wait(timeout=6):
                self._done(rid)
                continue
            queued_last = False
            for part, text, last in self._pieces(source):
                if self.stale(epoch, rid):
                    break
                data = None if part is None else self.render(part)
                if data is None and part is not None:
                    break
                if turn is not None and data is not None:
                    turn.setdefault("first_pcm", monotonic())
                if not self._queue((epoch, rid, text, data, last, turn)):
                    break
                queued_last = last
            if not queued_last:
                self._done(rid)

    def output(self):
        import pythoncom

        pythoncom.CoInitialize()
        stream, shape = None, None

        def finish(abort=False):
            nonlocal stream, shape
            if stream is not None:
                with suppress(Exception):
                    # Stopping waits for buffered audio; aborting drops it at once.
                    stream.abort() if abort else stream.stop()
                    stream.close()
            stream, shape = None, None
            if self.playing:
                self.last_play = monotonic()
                self.playing = False

        try:
            while not self.shutdown.is_set():
                try:
                    epoch, rid, text, data, last, turn = self.playq.get(timeout=0.12)
                except Empty:
                    finish()  # keep the device open only while sentences follow one another
                    continue
                if self.stale(epoch, rid):
                    continue
                try:
                    # Let a new utterance finish before playing a background task result.
                    while (start := self.hearing) is not None and monotonic() - start < 34:
                        if self.shutdown.wait(0.03) or self.stale(epoch, rid):
                            break
                    if self.stale(epoch, rid):
                        continue
                    if data is not None:
                        self.started.add(rid)
                        with wave.open(io.BytesIO(data), "rb") as wav:
                            if shape != (wav.getframerate(), wav.getnchannels()):
                                finish()
                                shape = (wav.getframerate(), wav.getnchannels())
                                stream = sd.RawOutputStream(
                                    samplerate=shape[0], channels=shape[1], dtype="int16", latency="low"
                                )
                                stream.start()
                            self.last_phrase = text
                            self.playing = True
                            while not self.stale(epoch, rid) and (block := wav.readframes(512)):
                                stream.write(block)
                                if turn is not None:
                                    turn.setdefault("first_write", monotonic())
                        if self.stale(epoch, rid):
                            finish(abort=True)
                            if self.cut_at is not None:
                                self.stops.append(monotonic() - self.cut_at)
                                self.cut_at = None
                            continue
                    if last:
                        self._done(rid)
                        self.post("spoke", epoch)
                except Exception as exc:
                    finish(abort=True)
                    self.post("note", f"Speaker unavailable ({type(exc).__name__}). Check your audio output.")
        finally:
            finish(abort=True)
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
                # Put the listener's timestamps on this process's clock, so follow-up windows line up.
                for key in ("start", "started", "end"):
                    if isinstance(event.get(key), (int, float)):
                        event[key] += self.clock_offset
                event["received"] = monotonic()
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
                hello = json.loads(proc.stdout.readline())
                if not hello.get("ready"):
                    raise RuntimeError("Whisper couldn't start")
                if isinstance(hello.get("clock"), (int, float)):
                    self.clock_offset = monotonic() - hello["clock"]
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


class SpeechStream:
    """One reply that is spoken while it is still being written. Pieces are redacted here, so a
    key that arrives in the stream is never spoken. Bounded: later pieces stay on screen only."""

    LIMIT = 24

    def __init__(self, audio, rid, epoch, turn=None):
        self.audio, self.rid, self.epoch, self.turn = audio, rid, epoch, turn
        self.queue = Queue()
        self.text = ""
        self.count = 0
        self.closed = False

    @property
    def spoken(self):
        return self.count > 0

    def add(self, text):
        if self.closed or self.count >= self.LIMIT or self.audio.stale(self.epoch, self.rid):
            return
        text = spoken_text(jarvis.redact(jarvis.scrub(text)))
        if text:
            self.text = (self.text + " " + text).strip()
            self.count += 1
            self.queue.put(text)

    def close(self):
        if not self.closed:
            self.closed = True
            self.queue.put(None)
