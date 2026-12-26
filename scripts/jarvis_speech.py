"""Isolated voice worker. Only PCM or reply text crosses the local pipe."""

import asyncio
import base64
import io
import json
import sys
import wave
from functools import lru_cache


@lru_cache(maxsize=1)
def recogniser():
    from faster_whisper import WhisperModel

    return WhisperModel("base", device="cpu", compute_type="int8", local_files_only=True)


def transcribe(pcm):
    import numpy as np

    samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
    if len(samples) < 4000 or np.max(np.abs(samples)) < 0.002:
        return ""
    segments, _ = recogniser().transcribe(
        samples,
        language="en",
        beam_size=3,
        vad_filter=True,
        condition_on_previous_text=False,
        vad_parameters={"min_silence_duration_ms": 450, "speech_pad_ms": 300},
    )
    return " ".join(s.text.strip() for s in segments).strip()


def decode_audio(data):
    import av

    output = io.BytesIO()
    with av.open(io.BytesIO(data), format="mp3") as inp, wave.open(output, "wb") as wav:
        wav.setparams((1, 2, 24000, 0, "NONE", ""))
        resampler = av.AudioResampler(format="s16", layout="mono", rate=24000)
        for frame in inp.decode(audio=0):
            for part in resampler.resample(frame):
                wav.writeframesraw(part.to_ndarray().tobytes())
        for part in resampler.resample(None):
            wav.writeframesraw(part.to_ndarray().tobytes())
        if not wav.getnframes():
            raise ValueError("Empty voice audio")
    return output.getvalue()


async def british_voice(text):
    import edge_tts

    voice = edge_tts.Communicate(
        text, "en-GB-RyanNeural", rate="-5%", pitch="-6Hz", connect_timeout=4, receive_timeout=8
    )
    async with asyncio.timeout(15):
        data = b"".join([e["data"] async for e in voice.stream() if e["type"] == "audio"])
    return decode_audio(data)


def serve():
    for line in sys.stdin:
        try:
            req = json.loads(line)
            if "pcm" in req:
                reply = {"text": transcribe(base64.b64decode(req["pcm"], validate=True))}
            else:
                audio = asyncio.run(british_voice(req["speak"]))
                reply = {"wav": base64.b64encode(audio).decode("ascii")}
        except Exception as exc:
            reply = {"error": type(exc).__name__}
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    serve()
