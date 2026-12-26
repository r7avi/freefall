"""Install Kokoro v1.0 assets in the local repository. No model calls are made here."""

import hashlib
import shutil
import subprocess
from pathlib import Path

import httpx

HOME = Path(__file__).resolve().parents[1]
PACK = HOME / ".tools" / "kokoro"
URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/"
ASSETS = {
    "kokoro-v1.0.onnx": (325505369, "beb0d1848dee9a49da392cc3df26958d46cfa35d321edf434f52949153f0df3a"),
    "voices-v1.0.bin": (28214398, "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"),
}


def valid(path, size, expected):
    if not path.exists() or path.stat().st_size != size:
        return False
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest() == expected


def setup_george(report, env, cancel):
    PACK.mkdir(parents=True, exist_ok=True)
    for name, (size, sha) in ASSETS.items():
        path = PACK / name
        if valid(path, size, sha):
            continue
        temp = path.with_suffix(".partial")
        title = "Kokoro" if name.endswith("onnx") else "Voices"
        report(f"{title}  /  Downloading")
        with httpx.stream("GET", URL + name, follow_redirects=True, timeout=45) as response:
            response.raise_for_status()
            with temp.open("wb") as file:
                pct = -1
                for block in response.iter_bytes(chunk_size=262144):
                    if cancel.is_set():
                        return
                    file.write(block)
                    if file.tell() > size:
                        raise ValueError("Unexpected asset size")
                    if (percent := file.tell() * 100 // size) != pct:
                        pct = percent
                        report(f"{title}  /  {pct}%")
        if not valid(temp, size, sha):
            raise ValueError("Kokoro checksum mismatch")
        temp.replace(path)
    if (PACK / "runtime/.ready-0.6.1").exists():
        return
    report("Kokoro  /  Installing runtime")
    uv = shutil.which("uv") or str(Path.home() / ".local/bin/uv.exe")
    # Install separately so resolving phonemizer cannot change the working Whisper runtime.
    env = {**env, "UV_LINK_MODE": "copy", "UV_NO_PROGRESS": "1"}
    subprocess.run(
        [
            uv,
            "pip",
            "install",
            "--python",
            str(HOME / ".venv/speech/Scripts/python.exe"),
            "--target",
            str(PACK / "runtime"),
            "--only-binary",
            ":all:",
            "kokoro-onnx==0.6.1",
        ],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=True,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=300,
    )
    (PACK / "runtime/.ready-0.6.1").touch()
