"""Lokale Spracherkennung (STT) ueber Cohere Transcribe 2.0 Nano (GGUF).

Laeuft komplett auf dem PC: der Chat-Server startet im Hintergrund
audio.cpp (audiocpp_server.exe aus Unsloth) mit dem Cohere-Modell und
schickt die Audio-Datei per HTTP an den lokalen Server. Auch wenn der
Chat vom Handy/Tablet im WLAN benutzt wird, wird das Audio hier auf dem
PC transkribiert.

Konfiguration per Umgebungsvariablen (optional):
  HEXAPOD_AUDIOCPP_BIN  Pfad zu audiocpp_server.exe
  HEXAPOD_STT_MODEL     Pfad zum GGUF-Modell
  HEXAPOD_STT_PORT      lokaler Port, Standard 5058
  HEXAPOD_STT_LANG      Sprache, Standard "de"
  HEXAPOD_STT_THREADS   Threads, Standard min(8, CPU-Kerne)
"""

from __future__ import annotations

import atexit
import json
import os
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
STT_DIR = PROJECT_DIR / "stt"
DEFAULT_MODEL = STT_DIR / "models" / "cohere-transcribe-2.0-nano-q8_0.gguf"
DEFAULT_PORT = int(os.environ.get("HEXAPOD_STT_PORT") or 5058)

_lock = threading.RLock()
_proc: subprocess.Popen | None = None
_starting = False


def _log(msg: str) -> None:
    print("[stt] %s" % msg, file=os.sys.stderr, flush=True)


def server_bin() -> Path | None:
    override = os.environ.get("HEXAPOD_AUDIOCPP_BIN")
    candidates: list[Path] = []
    if override:
        candidates.append(Path(override))
    candidates.append(Path.home() / ".unsloth" / "audio.cpp" / "audiocpp_server.exe")
    found = shutil.which("audiocpp_server")
    if found:
        candidates.append(Path(found))
    for path in candidates:
        if path.is_file():
            return path
    return None


def model_file() -> Path | None:
    override = os.environ.get("HEXAPOD_STT_MODEL")
    if override:
        path = Path(override)
        return path if path.is_file() else None
    if DEFAULT_MODEL.is_file():
        return DEFAULT_MODEL
    models_dir = STT_DIR / "models"
    if models_dir.is_dir():
        for pattern in ("*cohere*.gguf", "*.gguf"):
            found = sorted(models_dir.glob(pattern))
            if found:
                return found[0]
    return None


def language() -> str:
    return os.environ.get("HEXAPOD_STT_LANG") or "de"


def threads() -> int:
    try:
        value = int(os.environ.get("HEXAPOD_STT_THREADS") or 0)
    except ValueError:
        value = 0
    if value > 0:
        return value
    return max(2, min(8, os.cpu_count() or 4))


def ready() -> tuple[bool, str]:
    """(ok, info) - prueft, ob Server-Binary und Modell vorhanden sind."""
    if server_bin() is None:
        return False, "audiocpp_server.exe fehlt (Unsloth audio.cpp)"
    model = model_file()
    if model is None:
        return False, "Cohere-Modell fehlt (stt/models/*.gguf)"
    return True, model.name


def _health(timeout: float = 1.5) -> bool:
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/health" % DEFAULT_PORT, timeout=timeout) as resp:
            return resp.status == 200
    except (OSError, urllib.error.URLError, ValueError):
        return False


def ensure_server(start_timeout: float = 40.0) -> bool:
    """Startet den lokalen audio.cpp-Server, falls er noch nicht laeuft."""
    global _proc, _starting
    with _lock:
        if _health():
            return True
        if _starting:
            # Ein anderer Thread startet gerade - warten.
            deadline = time.time() + start_timeout
            while _starting and time.time() < deadline:
                time.sleep(0.2)
            return _health()
        ok, info = ready()
        if not ok:
            _log("nicht bereit: " + info)
            return False
        binary = server_bin()
        model = model_file()
        if binary is None or model is None:
            return False
        _starting = True
        try:
            cmd = [
                str(binary),
                "--host", "127.0.0.1",
                "--port", str(DEFAULT_PORT),
                "--no-ui",
                "--backend", "cpu",
                "--threads", str(threads()),
                "--model", str(model),
                "--family", "cohere_asr2",
                "--model-id", "cohere",
                "--task", "asr",
            ]
            creation = 0
            if os.name == "nt":
                creation = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            try:
                _proc = subprocess.Popen(
                    cmd,
                    cwd=str(binary.parent),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=creation,
                )
            except OSError as exc:
                _log("audio.cpp konnte nicht starten: %s" % exc)
                return False
            deadline = time.time() + start_timeout
            while time.time() < deadline:
                if _health():
                    _log("audio.cpp bereit (Port %d, %s)" % (DEFAULT_PORT, model.name))
                    return True
                if _proc.poll() is not None:
                    _log("audio.cpp beendet (rc %s)" % _proc.returncode)
                    _proc = None
                    return False
                time.sleep(0.3)
            _log("audio.cpp antwortet nicht innerhalb %.0f s" % start_timeout)
            return False
        finally:
            _starting = False


def warmup() -> None:
    """Startet den Server im Hintergrund, damit das erste Diktat schnell ist."""
    threading.Thread(target=ensure_server, daemon=True, name="stt-warmup").start()


def stop() -> None:
    global _proc
    with _lock:
        if _proc is not None and _proc.poll() is None:
            try:
                _proc.terminate()
                _proc.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    _proc.kill()
                except OSError:
                    pass
        _proc = None


def _multipart(fields: dict[str, str], file_field: str, filename: str, file_bytes: bytes, ctype: str):
    boundary = "----hexapod" + uuid.uuid4().hex
    chunks: list[bytes] = []
    for key, value in fields.items():
        chunks.append(("--%s\r\n" % boundary).encode())
        chunks.append(('Content-Disposition: form-data; name="%s"\r\n\r\n' % key).encode())
        chunks.append(value.encode("utf-8"))
        chunks.append(b"\r\n")
    chunks.append(("--%s\r\n" % boundary).encode())
    chunks.append(('Content-Disposition: form-data; name="%s"; filename="%s"\r\n' % (file_field, filename)).encode())
    chunks.append(("Content-Type: %s\r\n\r\n" % ctype).encode())
    chunks.append(file_bytes)
    chunks.append(b"\r\n")
    chunks.append(("--%s--\r\n" % boundary).encode())
    body = b"".join(chunks)
    return body, "multipart/form-data; boundary=" + boundary


def transcribe(wav_path: str, timeout: float = 180.0) -> str:
    """Transkribiert eine 16-kHz-Mono-WAV-Datei mit Cohere Transcribe."""
    if not ensure_server():
        ok, info = ready()
        raise RuntimeError("STT-Server nicht verfuegbar: " + info if not ok else "STT-Server startet nicht")
    try:
        audio = Path(wav_path).read_bytes()
    except OSError as exc:
        raise RuntimeError("Audio nicht lesbar: %s" % exc) from exc
    body, ctype = _multipart(
        {"model": "cohere", "language": language()},
        "file", Path(wav_path).name, audio, "audio/wav",
    )
    req = urllib.request.Request(
        "http://127.0.0.1:%d/v1/audio/transcriptions" % DEFAULT_PORT,
        data=body,
        headers={"Content-Type": ctype},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise RuntimeError("STT-Fehler (HTTP %d): %s" % (exc.code, detail)) from exc
    except (OSError, urllib.error.URLError) as exc:
        raise RuntimeError("STT-Server nicht erreichbar: %s" % exc) from exc
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise RuntimeError("STT-Antwort unlesbar: %s" % raw[:200]) from exc
    text = data.get("text") if isinstance(data, dict) else None
    return str(text or "").strip()


atexit.register(stop)
