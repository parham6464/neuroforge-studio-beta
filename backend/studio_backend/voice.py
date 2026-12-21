"""Local speech-to-text and neural text-to-speech for Studio.

STT uses Vosk with small Persian and English models. Models are auto-downloaded
once into the Studio data directory (or shared through STUDIO_VOSK_MODELS_DIR).
TTS uses Edge neural voices (including Persian female fa-IR-DilaraNeural) and
falls back to the renderer's system speech synthesis if the network is down.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import shutil
import sys
import threading
import time
import wave
import zipfile
from collections import OrderedDict
from pathlib import Path
from typing import Any

import httpx

VOSK_MODELS: dict[str, dict[str, str]] = {
    "fa": {
        "name": "vosk-model-small-fa-0.42",
        "url": "https://alphacephei.com/vosk/models/vosk-model-small-fa-0.42.zip",
    },
    "en": {
        "name": "vosk-model-small-en-us-0.15",
        "url": "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip",
    },
}

TTS_VOICES: list[dict[str, str]] = [
    {"id": "fa-IR-DilaraNeural", "label": "دیلارا (زن، فارسی)", "language": "fa", "gender": "female"},
    {"id": "fa-IR-FaridNeural", "label": "فرید (مرد، فارسی)", "language": "fa", "gender": "male"},
    {"id": "en-US-AriaNeural", "label": "Aria (female, English)", "language": "en", "gender": "female"},
    {"id": "en-US-AvaNeural", "label": "Ava (female, English)", "language": "en", "gender": "female"},
    {"id": "en-US-EmmaNeural", "label": "Emma (female, English)", "language": "en", "gender": "female"},
    {"id": "en-US-GuyNeural", "label": "Guy (male, English)", "language": "en", "gender": "male"},
    {"id": "en-GB-SoniaNeural", "label": "Sonia (female, British English)", "language": "en", "gender": "female"},
    {"id": "en-GB-RyanNeural", "label": "Ryan (male, British English)", "language": "en", "gender": "male"},
]
TTS_DEFAULT = {
    "fa": "fa-IR-DilaraNeural",
    "fa-female": "fa-IR-DilaraNeural",
    "en": "en-US-AriaNeural",
    "en-female": "en-US-AriaNeural",
    "en-male": "en-US-GuyNeural",
}
ALLOWED_VOICES = {voice["id"] for voice in TTS_VOICES}


class VoiceUnavailable(RuntimeError):
    """Raised when a speech engine/model is not ready or the service failed."""


def _safe_extract(zip_path: Path, dest: Path) -> None:
    base = dest.resolve()
    with zipfile.ZipFile(zip_path) as archive:
        for member in archive.namelist():
            target = (dest / member).resolve()
            if target != base and base not in target.parents:
                raise ValueError("Refusing to extract an unsafe archive member.")
        archive.extractall(dest)


def _pcm16_wav_frames(audio: bytes) -> tuple[bytes, int]:
    """Return 16-bit mono PCM frames at 16 kHz (or whatever rate the WAV has)."""
    with wave.open(io.BytesIO(audio), "rb") as reader:
        channels = reader.getnchannels()
        width = reader.getsampwidth()
        rate = reader.getframerate()
        frames = reader.readframes(reader.getnframes())
    if channels == 1 and width == 2:
        return frames, rate
    # Stereo 16-bit -> mono (simple average); keep rate as-is so Vosk can be told.
    if channels == 2 and width == 2:
        import array

        samples = array.array("h")
        samples.frombytes(frames)
        if sys.byteorder == "big":
            samples.byteswap()
        mono = array.array("h", ((samples[i] + samples[i + 1]) // 2 for i in range(0, len(samples) - 1, 2)))
        if sys.byteorder == "big":
            mono.byteswap()
        return mono.tobytes(), rate
    raise VoiceUnavailable("Audio must be 16-bit PCM WAV (mono or stereo).")


class VoiceService:
    def __init__(self, data_dir: Path, *, auto_download: bool = True, models_dir: Path | None = None) -> None:
        self.data_dir = Path(data_dir)
        self.explicit_dir = Path(models_dir) if models_dir else None
        self.env_dir = Path(os.environ["STUDIO_VOSK_MODELS_DIR"]) if os.environ.get("STUDIO_VOSK_MODELS_DIR") else None
        self.auto_download = auto_download
        self._downloads: dict[str, dict[str, Any]] = {}
        self._models: dict[str, Any] = {}
        self._models_lock = threading.Lock()
        self._tts_cache: OrderedDict[str, bytes] = OrderedDict()
        self._tts_cache_lock = threading.Lock()
        if self.auto_download:
            threading.Thread(target=self._prefetch_all, daemon=True).start()

    # ------------------------------------------------------------- model dirs
    def _candidate_dirs(self) -> list[Path]:
        candidates: list[Path] = []
        for item in (self.explicit_dir, self.env_dir, self.data_dir / "voice-models"):
            if item is not None:
                candidates.append(Path(item))
        # Reuse models already downloaded by another Studio data folder of this user.
        home = Path.home()
        if os.name == "nt":
            appdata = Path(os.environ.get("APPDATA") or (home / "AppData" / "Roaming"))
            shared = appdata / "neuroforge-studio" / "data" / "voice-models"
        else:
            shared = Path(os.environ.get("XDG_DATA_HOME") or (home / ".local" / "share")) / "neuroforge-studio" / "data" / "voice-models"
        if shared not in candidates:
            candidates.append(shared)
        return candidates

    def _install_root(self) -> Path:
        root = self.env_dir or self.data_dir / "voice-models"
        root.mkdir(parents=True, exist_ok=True)
        return root

    def model_path(self, language: str) -> Path | None:
        spec = VOSK_MODELS.get(language)
        if not spec:
            return None
        for root in self._candidate_dirs():
            path = root / spec["name"]
            if path.is_dir() and (path / "conf").is_dir():
                return path
        return None

    def _prefetch_all(self) -> None:
        for language in VOSK_MODELS:
            if self.model_path(language) is None:
                try:
                    self.download_model(language)
                except Exception:
                    # Status reports the failure; voice remains optional.
                    pass

    def download_model(self, language: str) -> Path:
        spec = VOSK_MODELS.get(language)
        if not spec:
            raise VoiceUnavailable(f"Unsupported speech language: {language}")
        existing = self.model_path(language)
        if existing:
            return existing
        state = self._downloads.setdefault(language, {"downloading": False, "bytes": 0, "total": 0, "error": ""})
        if state.get("downloading"):
            # Wait briefly for the in-flight download started by another request.
            for _ in range(240):
                time.sleep(0.5)
                ready = self.model_path(language)
                if ready:
                    return ready
                if not state.get("downloading"):
                    break
            raise VoiceUnavailable("Speech model is still downloading. Please try again shortly.")
        state.update({"downloading": True, "bytes": 0, "error": ""})
        root = self._install_root()
        target = root / spec["name"]
        archive = root / f"{spec['name']}.zip.part"
        extract_dir = root / f"{spec['name']}.part"
        try:
            with httpx.stream("GET", spec["url"], follow_redirects=True, timeout=120.0) as response:
                response.raise_for_status()
                state["total"] = int(response.headers.get("content-length") or 0)
                with open(archive, "wb") as handle:
                    for chunk in response.iter_bytes(1 << 20):
                        handle.write(chunk)
                        state["bytes"] = state.get("bytes", 0) + len(chunk)
            if extract_dir.exists():
                shutil.rmtree(extract_dir, ignore_errors=True)
            extract_dir.mkdir(parents=True, exist_ok=True)
            _safe_extract(archive, extract_dir)
            extracted = extract_dir / spec["name"]
            if not extracted.is_dir():
                # Some archives have an extra nesting level; find the folder with conf/.
                found = next((path for path in extract_dir.rglob("conf") if path.is_dir() and path.parent.name == spec["name"]), None)
                if found is None:
                    raise VoiceUnavailable("Downloaded speech model archive has an unexpected layout.")
                extracted = found.parent
            if target.exists():
                shutil.rmtree(target, ignore_errors=True)
            shutil.move(str(extracted), str(target))
            shutil.rmtree(extract_dir, ignore_errors=True)
            archive.unlink(missing_ok=True)
            return target
        except VoiceUnavailable:
            state["error"] = "Speech model download failed; check the network and retry."
            raise
        except Exception as exc:
            state["error"] = f"Speech model download failed: {type(exc).__name__}"
            raise VoiceUnavailable(state["error"]) from exc
        finally:
            state["downloading"] = False

    # ------------------------------------------------------------------ status
    def status(self) -> dict[str, Any]:
        models: dict[str, Any] = {}
        ready: list[str] = []
        for language, _spec in VOSK_MODELS.items():
            path = self.model_path(language)
            state = self._downloads.get(language, {})
            if path is not None:
                ready.append(language)
            progress = 0
            if state.get("total"):
                progress = int(100 * int(state.get("bytes") or 0) / int(state.get("total") or 1))
            models[language] = {
                "installed": path is not None,
                "path": str(path) if path else "",
                "downloading": bool(state.get("downloading")),
                "progress": progress,
                "error": str(state.get("error") or ""),
            }
        try:
            import vosk  # type: ignore  # noqa: F401

            engine_ok = True
        except Exception:
            engine_ok = False
        try:
            import edge_tts  # type: ignore  # noqa: F401

            tts_ok = True
        except Exception:
            tts_ok = False
        return {
            "languages": ["fa", "en"],
            "stt": {
                "engine": "vosk-local",
                "available": engine_ok and bool(ready),
                "engine_installed": engine_ok,
                "ready_languages": ready,
                "models": models,
                "note": "Local offline speech recognition. Models download once and stay on this computer.",
            },
            "tts": {
                "engine": "edge-tts" if tts_ok else "browser-speechSynthesis",
                "available": tts_ok,
                "default_voices": TTS_DEFAULT,
                "voices": TTS_VOICES,
                "fallback": "browser-speechSynthesis",
                "note": "Persian and English neural voices are synthesized on the backend and played next to the chat.",
            },
        }

    # --------------------------------------------------------------------- STT
    def _get_model(self, language: str, path: Path) -> Any:
        key = f"{language}:{path}"
        with self._models_lock:
            model = self._models.get(key)
            if model is None:
                from vosk import Model, SetLogLevel  # type: ignore

                SetLogLevel(-1)
                model = Model(str(path))
                self._models[key] = model
            return model

    def transcribe(self, audio: bytes, *, filename: str = "recording.wav", language: str = "") -> dict[str, Any]:
        started = time.perf_counter()
        lang = (language or "fa").lower()[:2]
        if lang not in VOSK_MODELS:
            raise VoiceUnavailable("Only Persian (fa) and English (en) speech recognition are supported.")
        try:
            import vosk  # type: ignore  # noqa: F401
        except Exception as exc:
            raise VoiceUnavailable("Local speech recognition engine is not installed in this build.") from exc
        path = self.model_path(lang)
        if path is None:
            state = self._downloads.get(lang) or {}
            if state.get("downloading"):
                raise VoiceUnavailable("Speech model is downloading. Try again shortly.")
            raise VoiceUnavailable("Speech model is not installed yet. It will download automatically in the background.")
        try:
            frames, rate = _pcm16_wav_frames(audio)
        except VoiceUnavailable:
            raise
        except Exception as exc:
            raise VoiceUnavailable("Recording must be a PCM WAV file. Use the Studio microphone button.") from exc
        if rate != 16000:
            # Simple linear resampling keeps the runtime free of ffmpeg.
            import array

            samples = array.array("h")
            samples.frombytes(frames)
            if sys.byteorder == "big":
                samples.byteswap()
            ratio = 16000.0 / float(rate)
            target_len = max(1, int(len(samples) * ratio))
            resampled = array.array("h", (samples[min(len(samples) - 1, int(i / ratio))] for i in range(target_len)))
            if sys.byteorder == "big":
                resampled.byteswap()
            frames = resampled.tobytes()
        from vosk import KaldiRecognizer  # type: ignore

        model = self._get_model(lang, path)
        recognizer = KaldiRecognizer(model, 16000)
        chunk_size = 8000
        for offset in range(0, len(frames), chunk_size):
            recognizer.AcceptWaveform(frames[offset : offset + chunk_size])
        final = json.loads(recognizer.FinalResult() or "{}")
        text = str(final.get("text") or "").strip()
        return {
            "ok": True,
            "text": text,
            "empty": not bool(text),
            "language": lang,
            "engine": "vosk-local",
            "filename": filename,
            "duration_ms": int((time.perf_counter() - started) * 1000),
        }

    # --------------------------------------------------------------------- TTS
    def voices(self) -> list[dict[str, str]]:
        return list(TTS_VOICES)

    def _resolve_voice(self, language: str, voice: str | None) -> str:
        lang = (language or "fa").lower()
        if voice and voice in ALLOWED_VOICES:
            return voice
        return TTS_DEFAULT.get(lang) or TTS_DEFAULT["fa"]

    def synthesize(self, text: str, *, language: str = "fa", voice: str | None = None, rate: str = "+0%") -> tuple[bytes, str]:
        clean = " ".join(str(text or "").split()).strip()
        if not clean:
            raise ValueError("Text is required for speech synthesis.")
        if len(clean) > 3000:
            clean = clean[:3000]
        selected = self._resolve_voice(language, voice)
        key = hashlib.sha256(f"{selected}|{rate}|{clean}".encode()).hexdigest()
        with self._tts_cache_lock:
            cached = self._tts_cache.get(key)
            if cached is not None:
                self._tts_cache.move_to_end(key)
                return cached, selected
        try:
            import edge_tts  # type: ignore
        except Exception as exc:
            raise VoiceUnavailable("Neural speech synthesis is not installed in this build.") from exc

        async def _collect() -> bytes:
            communicate = edge_tts.Communicate(clean, selected, rate=rate)
            buffer = bytearray()
            async for chunk in communicate.stream():
                if chunk.get("type") == "audio" and chunk.get("data"):
                    buffer.extend(chunk["data"])
            return bytes(buffer)

        try:
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                audio = asyncio.run(_collect())
            else:
                # Called from an active event loop thread: run in a private loop.
                result: dict[str, Any] = {}

                def runner() -> None:
                    try:
                        result["audio"] = asyncio.run(_collect())
                    except Exception as exc:  # pragma: no cover - defensive
                        result["error"] = exc

                thread = threading.Thread(target=runner, daemon=True)
                thread.start()
                thread.join(timeout=60)
                if "error" in result:
                    raise result["error"]
                audio = result.get("audio") or b""
        except Exception as exc:
            raise VoiceUnavailable(f"Neural speech synthesis failed: {type(exc).__name__}") from exc
        if not audio:
            raise VoiceUnavailable("Speech synthesis returned no audio.")
        with self._tts_cache_lock:
            self._tts_cache[key] = audio
            while len(self._tts_cache) > 32:
                self._tts_cache.popitem(last=False)
        return audio, selected
