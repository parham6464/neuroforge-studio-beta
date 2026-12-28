"""Verify that the frozen runtime transcribes a full speech clip with the bundled faster-whisper model.

Usage:
    .venv\\Scripts\\python.exe -X utf8 scripts\\verify_frozen_voice.py --audio path\\to\\speech-en.wav [--language en]

Starts the onefile runtime with an isolated data dir, confirms the bundled model lives under the
PyInstaller _MEIPASS directory, uploads the complete WAV to /api/voice/transcribe and checks the
returned text. Writes docs/evidence/frozen-voice-whisper.json.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import time
import urllib.request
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
OUT = ROOT / "docs" / "evidence" / "frozen-voice-whisper.json"


def free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--audio", default=os.environ.get("STUDIO_VOICE_SAMPLE", ""))
    parser.add_argument("--language", default="en")
    parser.add_argument("--expect", default="", help="Optional substring(s) separated by | that must appear in the transcript (case-insensitive).")
    args = parser.parse_args()
    sample = Path(args.audio) if args.audio else None
    report: dict = {"ok": False, "checks": {}, "sample": str(sample or ""), "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if not sample or not sample.is_file():
        report["error"] = "No speech sample provided (use --audio or STUDIO_VOICE_SAMPLE)."
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 2
    port = free_port()
    data_dir = ROOT / "build" / "frozen-voice-data"
    shutil.rmtree(data_dir, ignore_errors=True)
    tmp = ROOT / "build" / "runtime-tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["TEMP"] = env["TMP"] = env["TMPDIR"] = str(tmp)
    for key in ("STUDIO_WHISPER_MODEL_DIR", "STUDIO_WHISPER_BASE_DIR", "STUDIO_WHISPER_SMALL_DIR"):
        env.pop(key, None)
    env["STUDIO_VOICE_AUTO_DOWNLOAD"] = "0"
    env["STUDIO_WHISPER_TURBO_AUTO"] = "0"
    env["STUDIO_REMOTE_DISABLE"] = "1"
    env["STUDIO_SCHEDULER_DISABLE"] = "1"
    log_path = ROOT / "build" / "frozen-voice-serve.log"
    log = open(log_path, "wb")
    proc = subprocess.Popen(
        [str(EXE), "serve", "--port", str(port), "--token", "frozen-voice", "--data-dir", str(data_dir), "--static-dir", str(ROOT / "desktop" / "frontend" / "dist")],
        cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT,
    )
    try:
        deadline = time.time() + 180
        health = None
        while time.time() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"runtime exited early: {proc.returncode}")
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2) as response:
                    health = json.loads(response.read().decode("utf-8"))
                    break
            except Exception:
                time.sleep(0.25)
        if not health:
            raise RuntimeError("runtime did not become healthy")
        request = urllib.request.Request(f"http://127.0.0.1:{port}/api/voice/status", headers={"X-Studio-Token": "frozen-voice"})
        with urllib.request.urlopen(request, timeout=30) as response:
            status = json.loads(response.read().decode("utf-8"))
        stt = status.get("stt") or {}
        whisper = stt.get("whisper") or {}
        report["voice_status"] = {"engine": stt.get("engine"), "mode": stt.get("mode"), "whisper": whisper}
        report["checks"]["frozen_status_bundled_whisper"] = (
            str(stt.get("engine", "")).startswith("faster-whisper") and whisper.get("available") is True and whisper.get("bundled") is True
            # onefile extracts into a _MEI* temp folder, onedir keeps the payload in the runtime's _internal folder
            and ("_MEI" in str(whisper.get("path", "")) or "_internal" in str(whisper.get("path", "")))
            and {"base", "small"}.issubset(set(whisper.get("bundled_models") or []))
        )
        import requests  # type: ignore

        session = requests.Session()
        session.trust_env = False
        started = time.time()
        response = session.post(
            f"http://127.0.0.1:{port}/api/voice/transcribe",
            headers={"X-Studio-Token": "frozen-voice"},
            data={"language": args.language, "hints": ""},
            files={"file": (sample.name, sample.read_bytes(), "audio/wav")},
            timeout=300,
        )
        elapsed = round(time.time() - started, 2)
        try:
            payload = response.json()
        except Exception:
            payload = {"raw": response.text[:500]}
        text = str(payload.get("text") or "")
        report["transcription"] = {"status_code": response.status_code, "elapsed_s": elapsed, "engine": payload.get("engine"), "model": payload.get("model"), "mode": payload.get("mode"), "language": payload.get("language"), "text": text[:800]}
        lower = text.lower()
        expected = [part.strip().lower() for part in args.expect.split("|") if part.strip()]
        text_ok = all(part in lower for part in expected) if expected else bool(text.strip())
        report["checks"]["frozen_transcribes_full_clip_with_bundled_model"] = response.status_code == 200 and str(payload.get("engine", "")).startswith("faster-whisper") and text_ok
        serialized = json.dumps(payload, ensure_ascii=False).lower()
        report["checks"]["frozen_transcription_has_no_external_path_leak"] = "_mei" not in serialized and (not ROOT or str(ROOT).lower() not in serialized)
        report["ok"] = all(report["checks"].values())
    except Exception as exc:  # noqa: BLE001
        report["error"] = f"{type(exc).__name__}: {exc}"
        report["process_alive_after"] = proc.poll() is None
        report["server_log_tail"] = log_path.read_text(encoding="utf-8", errors="replace")[-1200:] if log_path.is_file() else ""
    finally:
        try:
            if proc.poll() is None:
                subprocess.run(["taskkill", "/pid", str(proc.pid), "/T", "/F"], capture_output=True, timeout=20)
        except Exception:
            pass
        log.close()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
