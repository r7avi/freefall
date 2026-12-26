"""Local latency check for the Jarvis voice workers. No microphone, speaker or network.

Kokoro George renders test sentences, and the same audio is streamed in real time into the
Whisper listener as if a microphone heard it. Run with the speech interpreter:

    .\\.venv\\speech\\Scripts\\python.exe scripts\\jarvis_bench.py

The numbers are worker timings on generated audio. A physical microphone, room echo and a
loudspeaker add delay and errors that this does not measure.
"""

import base64
import io
import json
import os
import statistics
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SPEECH = ROOT / ".venv/speech/Scripts/python.exe"
COMMANDS = [
    "Jarvis, open Chrome.",
    "Hey Jarvis, search Google for cats and dogs.",
    "Jarvis, what time is it?",
    "Jarvis, minimise Notepad.",
    "Jarvis, move it to the left.",
    "Jarvis, cancel the second task.",
]
REPLY = "A pod is the smallest unit Kubernetes runs."


def start(mode):
    env = {k: v for k, v in os.environ.items() if not k.endswith(("_KEY", "_SECRET", "_TOKEN"))}
    env["HF_HUB_OFFLINE"] = "1"
    return subprocess.Popen(
        [str(SPEECH), "-I", str(ROOT / "scripts/jarvis_audio.py"), mode],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def synth(proc, text):
    proc.stdin.write((json.dumps(text) + "\n").encode())
    proc.stdin.flush()
    reply = json.loads(proc.stdout.readline())
    if "error" in reply:
        raise RuntimeError(reply["error"])
    return base64.b64decode(reply["audio"])


def pcm16k(data):
    with wave.open(io.BytesIO(data)) as wav:
        rate = wav.getframerate()
        samples = np.frombuffer(wav.readframes(wav.getnframes()), "<i2").astype(np.float32)
    positions = np.arange(0, len(samples), rate / 16000)
    return np.interp(positions, np.arange(len(samples)), samples).astype("<i2")


def ms(seconds):
    return round(seconds * 1000)


def kokoro():
    t0 = time.perf_counter()
    proc = start("george")
    first = synth(proc, "Yes, sir?")
    cold = time.perf_counter() - t0
    warm = []
    for _ in range(5):
        t = time.perf_counter()
        synth(proc, REPLY)
        warm.append(time.perf_counter() - t)
    sizes = {}
    for text in (
        "Certainly, sir.",
        "A pod is the smallest unit Kubernetes runs.",
        "A pod is the smallest unit Kubernetes runs. It groups containers that share storage and a network.",
        "A pod is the smallest unit Kubernetes runs. It groups containers that share storage and a network. "
        "Each pod gets its own address, and its containers talk over localhost.",
    ):
        t = time.perf_counter()
        synth(proc, text)
        sizes[len(text)] = time.perf_counter() - t
    clips = {text: synth(proc, text) for text in [*COMMANDS, "Jarvis,"]}
    proc.stdin.close()
    proc.wait(10)
    with wave.open(io.BytesIO(first)) as wav:
        rate = wav.getframerate()
    return cold, warm, sizes, clips, rate


def listen(clips, playing, name_samples):
    """Stream each clip into the listener in real time and time its events."""
    t0 = time.perf_counter()
    proc = start("listen")
    hello = json.loads(proc.stdout.readline())
    cold = time.perf_counter() - t0
    events = []
    lock = threading.Lock()

    def read():
        for line in proc.stdout:
            event = json.loads(line)
            with lock:
                events.append((time.perf_counter(), event))

    threading.Thread(target=read, daemon=True).start()
    silence = np.zeros(512, "<i2")
    results = []
    for text in COMMANDS:
        audio = pcm16k(clips[text])
        packets = [silence] * 8 + [audio[i : i + 512] for i in range(0, len(audio), 512)] + [silence] * 40
        with lock:
            events.clear()
        spoken_end = name_end = None
        for n, block in enumerate(packets):
            if len(block) < 512:
                block = np.concatenate([block, np.zeros(512 - len(block), "<i2")])
            proc.stdin.write(bytes([1 if playing else 0]) + block.tobytes())
            proc.stdin.flush()
            if n == 8 + (len(audio) + 511) // 512 - 1:
                spoken_end = time.perf_counter()
            if text.startswith("Jarvis") and n == 8 + (name_samples + 511) // 512 - 1:
                name_end = time.perf_counter()
            time.sleep(0.032)
        deadline = time.time() + 15
        final = None
        while time.time() < deadline and final is None:
            with lock:
                final = next((e for e in events if "text" in e[1] and not e[1].get("partial")), None)
            time.sleep(0.02)
        with lock:
            partial = next((e for e in events if e[1].get("partial") and "jarvis" in e[1]["text"].lower()), None)
        results.append((text, spoken_end, final, partial, name_end))
    proc.stdin.close()
    proc.wait(10)
    return cold, hello, results


def main():
    if not SPEECH.exists():
        print("The speech interpreter is missing.")
        return 1
    cold, warm, sizes, clips, rate = kokoro()
    print(f"Kokoro George ({rate} Hz): cold start to first phrase {ms(cold)} ms")
    print(
        f"  warm sentence of {len(REPLY)} characters: median {ms(statistics.median(warm))} ms,"
        f" min {ms(min(warm))}, max {ms(max(warm))}, n={len(warm)}"
    )
    print("  warm render time by length: " + ", ".join(f"{n} chars {ms(t)} ms" for n, t in sizes.items()))
    name_samples = len(pcm16k(clips["Jarvis,"]))
    for playing in (False, True):
        lcold, hello, results = listen(clips, playing, name_samples)
        label = "during playback (probe on)" if playing else "quiet room"
        print(f"Listener {label}: cold start {ms(lcold)} ms, clock in handshake: {'clock' in hello}")
        latencies, probes = [], []
        for text, spoken_end, final, partial, name_end in results:
            heard = final[1]["text"] if final else "(nothing)"
            after = ms(final[0] - spoken_end) if final else None
            if after is not None:
                latencies.append(after)
            probe = ""
            if partial and name_end:
                probes.append(ms(partial[0] - name_end))
                probe = f", wake probe {probes[-1]} ms after the name"
            print(f"  said {text!r} heard {heard!r}: end of speech to transcript {after} ms{probe}")
        if latencies:
            print(f"  median end of speech to transcript {statistics.median(latencies)} ms, n={len(latencies)}")
        if probes:
            print(f"  median name to wake probe {statistics.median(probes)} ms, n={len(probes)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
