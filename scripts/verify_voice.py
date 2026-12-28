"""Live voice verification against the frozen Studio runtime.

Generates Persian and English speech with the real Edge neural TTS endpoint,
converts the MP3 to 16 kHz mono WAV with ffmpeg, then sends that WAV to
Studio's local Vosk speech-to-text endpoint and checks the recognized words.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.request
import uuid
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
def _runtime_exe() -> Path:
    for candidate in (
        ROOT / "runtime-dist" / "neuroforge-studio-runtime" / "neuroforge-studio-runtime.exe",
        ROOT / "runtime-dist" / "neuroforge-studio-runtime.exe",
    ):
        if candidate.is_file():
            return candidate
    return ROOT / "runtime-dist" / "neuroforge-studio-runtime" / "neuroforge-studio-runtime.exe"

EXE = _runtime_exe()
OUT = ROOT / "docs" / "evidence" / "voice-verification.json"
SHARED_MODELS = Path(os.environ.get("APPDATA", "")) / "NeuroForgeStudioBeta" / "data" / "voice-models"


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def http_json(url: str, *, token: str = "", method: str = "GET", payload: dict | None = None, timeout: int = 60) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json", "X-Studio-Token": token}
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read().decode("utf-8"))
        except Exception:
            return exc.code, {"error": str(exc)}


def http_bytes(url: str, *, token: str = "", payload: dict | None = None, timeout: int = 90) -> tuple[int, bytes, str, dict[str, str]]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Accept": "audio/mpeg, application/json", "X-Studio-Token": token}
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read(), response.headers.get("Content-Type", ""), {k.lower(): v for k, v in response.headers.items()}
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), exc.headers.get("Content-Type", ""), {k.lower(): v for k, v in exc.headers.items()}


def http_multipart(url: str, *, token: str, fields: dict[str, str], file_path: Path, timeout: int = 120) -> tuple[int, dict]:
    boundary = "----nfstudio" + uuid.uuid4().hex
    chunks: list[bytes] = []
    for name, value in fields.items():
        chunks.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode())
    chunks.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{file_path.name}\"\r\nContent-Type: audio/wav\r\n\r\n".encode())
    chunks.append(file_path.read_bytes())
    chunks.append(f"\r\n--{boundary}--\r\n".encode())
    body = b"".join(chunks)
    request = urllib.request.Request(url, data=body, headers={"Content-Type": f"multipart/form-data; boundary={boundary}", "X-Studio-Token": token, "Accept": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8") or "{}")


def kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is None and os.name == "nt":
        subprocess.run(["taskkill", "/pid", str(proc.pid), "/T", "/F"], capture_output=True, timeout=15)


def main() -> int:
    report: dict = {"ok": False, "checks": {}, "errors": [], "transcripts": {}}
    if not EXE.is_file():
        report["errors"].append(f"runtime exe not found: {EXE}")
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=2))
        return 1
    ffmpeg = shutil.which("ffmpeg") or shutil.which("ffmpeg.exe") or ""
    data_dir = Path(tempfile.mkdtemp(prefix="nf-voice-verify-data-"))
    work = Path(tempfile.mkdtemp(prefix="nf-voice-verify-work-"))
    log = None
    proc: subprocess.Popen | None = None
    token = "voice-verify"
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    runtime_tmp = ROOT / "build" / "runtime-tmp"
    runtime_tmp.mkdir(parents=True, exist_ok=True)
    env["TEMP"] = env["TMP"] = env["TMPDIR"] = str(runtime_tmp)
    env["STUDIO_REMOTE_DISABLE"] = "1"
    env["STUDIO_VOICE_AUTO_DOWNLOAD"] = "0"
    if SHARED_MODELS.is_dir():
        env["STUDIO_VOSK_MODELS_DIR"] = str(SHARED_MODELS)
    try:
        (ROOT / "build").mkdir(exist_ok=True)
        log = open(ROOT / "build" / "runtime-voice-verify.log", "wb")
        proc = subprocess.Popen([str(EXE), "serve", "--port", str(port), "--token", token, "--data-dir", str(data_dir), "--static-dir", str(ROOT / "desktop" / "frontend" / "dist")], stdout=log, stderr=subprocess.STDOUT, env=env)
        health = {}
        for _ in range(240):
            if proc.poll() is not None:
                break
            try:
                status, health = http_json(f"{base}/api/health", timeout=2)
                if status == 200 and health.get("status") == "ok":
                    break
            except Exception:
                time.sleep(0.25)
        if not health or health.get("status") != "ok":
            raise RuntimeError("Frozen runtime did not become healthy for voice verification.")
        status_code, voice_status = http_json(f"{base}/api/voice/status", token=token)
        report["status"] = {"stt_engine": voice_status.get("stt", {}).get("engine"), "tts_engine": voice_status.get("tts", {}).get("engine"), "ready_languages": voice_status.get("stt", {}).get("ready_languages"), "voices": len(voice_status.get("tts", {}).get("voices", []))}
        report["checks"]["voice_status_ok"] = status_code == 200 and voice_status.get("stt", {}).get("engine") == "vosk-local" and voice_status.get("tts", {}).get("engine") == "edge-tts" and len(voice_status.get("tts", {}).get("voices", [])) >= 6

        samples = [
            ("fa", "fa-IR-DilaraNeural", "سلام، من کارن هستم. وضعیت پروژه را بررسی می‌کنم.", ["پروژه", "بررسی", "وضعیت", "سلام"]),
            ("en", "en-US-AriaNeural", "Hello, I am Karen. I am checking the project status.", ["karen", "project", "status", "checking"]),
        ]
        for lang, _expected_voice, text, expected_words in samples:
            tts_code, audio, content_type, tts_headers = http_bytes(f"{base}/api/voice/tts", token=token, payload={"text": text, "language": lang})
            report["checks"][f"tts_{lang}_audio"] = tts_code == 200 and content_type.startswith("audio/mpeg") and len(audio) > 2000 and (audio[:3] == b"ID3" or audio[:2] in {b"\xff\xfb", b"\xff\xf3", b"\xff\xf2", b"\xff\xfa"})
            if lang == "fa":
                report["checks"]["tts_expressive_emotion_prosody_header"] = tts_headers.get("x-voice-emotion") == "auto"
            if tts_code != 200:
                report["errors"].append(f"TTS {lang} failed: HTTP {tts_code}")
                continue
            mp3_path = work / f"tts-{lang}.mp3"
            mp3_path.write_bytes(audio)
            if not ffmpeg:
                report["errors"].append("ffmpeg is not available for MP3→WAV conversion; STT live check skipped.")
                report["checks"][f"stt_{lang}_live"] = False
                continue
            wav_path = work / f"tts-{lang}.wav"
            convert = subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(mp3_path), "-ar", "16000", "-ac", "1", "-sample_fmt", "s16", str(wav_path)], capture_output=True, timeout=60)
            if convert.returncode != 0 or not wav_path.is_file():
                report["errors"].append(f"ffmpeg failed for {lang}: {convert.stderr.decode('utf-8', 'replace')[:200]}")
                report["checks"][f"stt_{lang}_live"] = False
                continue
            stt_code, result = http_multipart(f"{base}/api/voice/transcribe", token=token, fields={"language": lang}, file_path=wav_path)
            transcript = str(result.get("text") or "")
            report["transcripts"][lang] = {"text": transcript, "engine": result.get("engine"), "duration_ms": result.get("duration_ms"), "http_status": stt_code}
            lowered = transcript.lower()
            matched = [word for word in expected_words if (word.lower() in lowered) or (word == "پروژه" and "پروژه" in lowered)]
            report["checks"][f"stt_{lang}_live"] = stt_code == 200 and bool(result.get("ok")) and len(matched) >= 2

            # Live streaming socket: send the same 16 kHz PCM frames in chunks and read partials + final.
            try:
                import websockets  # type: ignore

                with wave.open(str(wav_path), "rb") as reader:
                    pcm_frames = reader.readframes(reader.getnframes())

                async def _stream(lang: str = lang, pcm_frames: bytes = pcm_frames) -> tuple[list[str], dict]:
                    uri = f"ws://127.0.0.1:{port}/api/voice/stream?token={token}&language={lang}&hints=online-trading"
                    partials: list[str] = []
                    async with websockets.connect(uri, open_timeout=15) as socket_ws:
                        for offset in range(0, len(pcm_frames), 8000):
                            await socket_ws.send(pcm_frames[offset:offset + 8000])
                        await socket_ws.send("end")
                        while True:
                            message = json.loads(await asyncio.wait_for(socket_ws.recv(), timeout=30))
                            if message.get("type") == "partial":
                                partials.append(str(message.get("text") or ""))
                            elif message.get("type") == "final":
                                return partials, message
                            elif message.get("type") == "error":
                                raise RuntimeError(str(message.get("error") or "voice stream error"))

                partials, final = asyncio.run(_stream())
                live_final = str(final.get("text") or "")
                report["transcripts"][f"{lang}_stream"] = {"text": live_final, "partials": len([p for p in partials if p]), "ok": bool(final.get("ok"))}
                final_lower = live_final.lower()
                stream_matched = [word for word in expected_words if (word.lower() in final_lower) or (word == "پروژه" and "پروژه" in final_lower)]
                report["checks"][f"stt_stream_{lang}_live"] = bool(final.get("ok")) and len(stream_matched) >= 2 and any(p.strip() for p in partials)
            except Exception as exc:
                report["errors"].append(f"stream {lang} failed: {type(exc).__name__}: {exc}")
                report["checks"][f"stt_stream_{lang}_live"] = False

        # Concise backend gist for voice replies with expressive emotion header.
        c_code, c_audio, _c_type, c_headers = http_bytes(f"{base}/api/voice/tts", token=token, payload={"text": ("سلام! من وضعیت پروژه را کامل بررسی کردم و همه چیز آماده است. " * 10).strip(), "language": "fa", "concise": True})
        report["checks"]["tts_concise_gist_live"] = c_code == 200 and len(c_audio) > 1500 and c_headers.get("x-spoken-concise") == "1" and bool(c_headers.get("x-voice-emotion"))
        report["ok"] = all(report["checks"].values()) and not report["errors"]
    except Exception as exc:
        report["errors"].append(f"{type(exc).__name__}: {exc}")
    finally:
        if proc is not None:
            kill_tree(proc)
            try:
                proc.wait(timeout=8)
            except Exception:
                pass
        if log is not None:
            try:
                log.close()
            except Exception:
                pass
        shutil.rmtree(data_dir, ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(ROOT / "build" / "runtime-tmp", ignore_errors=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
