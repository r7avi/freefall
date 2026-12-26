"""Local audio worker for the floating Freefall assistant. No network in this process."""

import io
import json
import re
import sys
import wave
from collections import deque
from pathlib import Path
from queue import Full, Queue
from threading import Thread, Lock
from time import perf_counter  # on Windows, the same clock as the widget's monotonic()


ROOT = Path(__file__).resolve().parents[1]
VOICE = ROOT / ".tools/voice/en_GB-northern_english_male-medium.onnx"


_output = Lock()


def send(**message):
    with _output:
        print(json.dumps(message), flush=True)


def listen():
    import numpy as np
    from faster_whisper import WhisperModel
    from faster_whisper.vad import get_vad_model

    # base answers the quick wake probes during playback; small.en, when cached, hears names and
    # searches far more accurately for the final transcript.
    model = WhisperModel("base", device="cpu", compute_type="int8", cpu_threads=4, local_files_only=True)
    try:
        accurate = WhisperModel("small.en", device="cpu", compute_type="int8", cpu_threads=8, local_files_only=True)
    except Exception:
        accurate = model
    session = get_vad_model().session
    jobs = Queue(4)

    def decode():
        # Save a short lead-in around the first detected interruption. A long stretch
        # of earlier speaker audio can otherwise dominate the final transcription.
        probe_start = None
        wake_offset = 0
        while True:
            sample = jobs.get()
            if sample is None:
                return
            start, samples, partial, overlap, length, end = sample
            if start != probe_start:
                probe_start, wake_offset = start, 0
            if not partial and wake_offset:
                samples = samples[wake_offset:]
            try:
                segments, _ = (model if partial else accurate).transcribe(
                    samples,
                    language="en",
                    beam_size=1 if partial else 4,
                    temperature=0.0,
                    condition_on_previous_text=False,
                    # Vocabulary only. A sentence-shaped prompt can come back as a command on noise.
                    initial_prompt="Jarvis, Chrome, Google, YouTube, WhatsApp, Notepad, Calculator, File Explorer.",
                    no_speech_threshold=0.6,
                )
                text = " ".join(s.text.strip() for s in segments if s.avg_logprob > -1.25).strip()
                if (
                    partial
                    and not wake_offset
                    and re.search(r"\b(?:jarv[ei]s|jarviss|jarvice|jarvas|jarvus|javis|jervis|jar\s+vis)\b", text, re.I)
                ):
                    wake_offset = max(0, length - 22_400)
                send(text=text, start=start, partial=partial, overlap=overlap, end=end)
            except Exception as exc:
                send(error=type(exc).__name__)
                if not partial:
                    send(text="", start=start)

    decoder = Thread(target=decode, daemon=True)
    decoder.start()
    pre = deque(maxlen=10)
    audio = []
    silence = voiced = 0
    h = np.zeros((1, 1, 128), np.float32)
    c = h.copy()
    context = np.zeros(64, np.float32)
    next_probe = 0
    overlap = False
    send(ready=True, clock=perf_counter())
    while True:
        packet = sys.stdin.buffer.read(1025)
        if len(packet) != 1025:
            break
        playing = packet[0] == 1
        x = np.frombuffer(packet[1:], "<i2").astype(np.float32) / 32768
        # The bundled Silero v6 graph uses 32 ms frames and 64 samples of context.
        prob, h, c = session.run(None, {"input": np.concatenate([context, x])[None], "h": h, "c": c})
        context = x[-64:]
        p = float(prob.ravel()[0])
        if not audio:
            pre.append(x)
            if p < 0.5:
                continue
            audio = list(pre)
            pre.clear()
            started = perf_counter()
            silence = 0
            voiced = 1
            overlap = packet[0]
            next_probe = len(audio) + 24
            send(started=started)
            continue
        audio.append(x)
        if p >= 0.32:
            silence = 0
            voiced += 1
        else:
            silence += 1
        if playing and not overlap and voiced <= 3:
            overlap = 1
        # While speaking, a rolling local wake probe can cut playback before the final pause.
        if playing and len(audio) >= next_probe and voiced >= 6 and silence < 10:
            next_probe = len(audio) + 30
            if jobs.empty():
                jobs.put_nowait((started, np.concatenate(audio[-64:]), True, True, len(audio) * 512, None))
        if silence < (13 if playing else 20) and len(audio) < 940:
            continue
        if voiced >= 3:
            try:
                jobs.put_nowait((started, np.concatenate(audio), False, overlap, len(audio) * 512, perf_counter()))
            except Full:
                send(error="Recognizer busy")
                send(text="", start=started)
        else:
            send(text="", start=started, overlap=overlap)
        audio = []
    jobs.put(None)
    decoder.join()


def george():
    import base64

    pack = ROOT / ".tools/kokoro"
    sys.path.insert(0, str(pack / "runtime"))
    import numpy as np
    from kokoro_onnx import Kokoro

    model = Kokoro(str(pack / "kokoro-v1.0.onnx"), str(pack / "voices-v1.0.bin"))
    for line in sys.stdin:
        try:
            samples, rate = model.create(json.loads(line), voice="bm_george", lang="en-gb", speed=0.97)
            pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2")
            if not pcm.size:
                raise ValueError("No speech generated")
            output = io.BytesIO()
            with wave.open(output, "wb") as wav:
                wav.setparams((1, 2, int(rate), 0, "NONE", ""))
                wav.writeframes(pcm.tobytes())
            send(audio=base64.b64encode(output.getvalue()).decode("ascii"))
        except Exception as exc:
            send(error=type(exc).__name__)


def speak():
    import base64
    from piper_tts import PiperVoice, SynthesisConfig

    voice = PiperVoice.load(str(VOICE))
    config = SynthesisConfig(length_scale=1.05, noise_scale=0.48, noise_w_scale=0.32)
    for line in sys.stdin:
        try:
            output = io.BytesIO()
            with wave.open(output, "wb") as wav:
                voice.synthesize_wav(json.loads(line), wav, syn_config=config)
            send(audio=base64.b64encode(output.getvalue()).decode("ascii"))
        except Exception as exc:
            send(error=type(exc).__name__)


if __name__ == "__main__":
    try:
        {"listen": listen, "speak": speak, "george": george}[sys.argv[1]]()
    except Exception as exc:
        send(error=type(exc).__name__)
        raise SystemExit(1) from exc
