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
import re
import shutil
import sys
import tempfile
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

PERSIAN_TRADING_CONTEXT_RE = re.compile(r"ترید|تریدینگ|trading|trade|فارکس|بورس|ارز|بیت\s*کوین|کریپتو|معامل|استراتژی|سیگنال|فیوچرز|اسپات|بایننس|binance", re.IGNORECASE)
PERSIAN_CONFIRM_RE = re.compile(r"^\s*(?:می‌?کنم|میکنم|کن|کنید|شد|شده|است|هست|نهایی|بدید|بده)")


def postprocess_transcript(text: str, language: str = "fa", hints: str = "") -> str:
    """Apply conservative, context-aware fixes to local Vosk output.

    Small Persian Vosk models often collapse domain words that sound close,
    for example ترید (trade) into تایید. We only rewrite ambiguous words when
    the surrounding words or the active project/room context clearly points to
    trading, and never touch explicit confirmation phrases.
    """
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if not clean:
        return ""
    if str(language or "fa").lower()[:2] == "fa":
        clean = clean.replace("ي", "ی").replace("ك", "ک")
        if PERSIAN_TRADING_CONTEXT_RE.search(clean + " " + str(hints or "")):
            def _trade(match: re.Match[str]) -> str:
                start, end = match.span()
                tail = clean[end : end + 28]
                if PERSIAN_CONFIRM_RE.match(tail):
                    return match.group(0)
                return "ترید"
            clean = re.sub(r"تأیید|تایید", _trade, clean)
        clean = clean.replace("می کنم", "می‌کنم").replace("می کنی", "می‌کنی").replace("می شود", "می‌شود")
    return clean


def _plain_for_speech(text: str) -> str:
    raw = str(text or "")
    raw = re.sub(r"```[\s\S]*?```", " ", raw)
    raw = re.sub(r"```[\s\S]*$", " ", raw)
    raw = re.sub(r"`([^`]+)`", r"\1", raw)
    raw = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", raw)
    raw = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", raw)
    raw = re.sub(r"https?://\S+", " ", raw)
    raw = re.sub(r"(?m)^\s*\|?[\s:|-]{4,}\|?\s*$", " ", raw)
    raw = re.sub(r"(?m)^\s*#{1,6}\s*", "", raw)
    raw = re.sub(r"(?m)^\s*[-*•]\s+", "", raw)
    raw = re.sub(r"(?m)^\s*\d+[.)]\s+", "", raw)
    raw = re.sub(r"(\*\*|__|\*|_|~~|>|#)", "", raw)
    raw = re.sub(r"\[\[[^\]]+\]\]", " ", raw)
    raw = re.sub(r"[ \t]+", " ", raw)
    raw = re.sub(r"\n{3,}", "\n\n", raw)
    return raw.strip()


def detect_emotion(text: str, language: str = "fa") -> str:
    sample = str(text or "").lower()
    if re.search(r"متاسف|متأسف|معذرت|sorry|apolog|شرمنده", sample):
        return "empathetic"
    if re.search(r"هشدار|خطر|خطا|مشکل|نگران|warning|danger|error|failed|critical", sample):
        return "serious"
    if re.search(r"تبریک|عالی|چه خوب|خوشحال|شگفت|awesome|great|congrat|wonderful|excited", sample):
        return "cheerful"
    if re.search(r"سلام|خوش اومد|خوش آمد|درود|hello|welcome|good morning|hi\b", sample):
        return "warm"
    if "?" in sample or "؟" in sample:
        return "curious"
    return "warm"


def emotion_prosody(emotion: str, language: str = "fa") -> dict[str, str]:
    """Map an emotion to subtle Edge neural TTS prosody (rate/pitch/volume)."""
    key = str(emotion or "auto").lower()
    table = {
        "cheerful": {"rate": "+7%", "pitch": "+12Hz", "volume": "+6%"},
        "warm": {"rate": "+2%", "pitch": "+5Hz", "volume": "+2%"},
        "empathetic": {"rate": "-9%", "pitch": "-3Hz", "volume": "-4%"},
        "serious": {"rate": "-4%", "pitch": "-6Hz", "volume": "+0%"},
        "curious": {"rate": "+1%", "pitch": "+8Hz", "volume": "+2%"},
        "calm": {"rate": "-2%", "pitch": "+0Hz", "volume": "+0%"},
        "neutral": {"rate": "+0%", "pitch": "+0Hz", "volume": "+0%"},
    }
    if key in table:
        return table[key]
    return table["warm"] if str(language or "fa").startswith("fa") else table["warm"]


def spoken_summary(text: str, language: str = "fa", limit: int = 320) -> str:
    """Create a short spoken gist of a reply without sending the whole chat."""
    clean = _plain_for_speech(text)
    lang = "en" if str(language or "fa").lower().startswith("en") else "fa"
    if not clean:
        return "The full details are in the chat." if lang == "en" else "جزئیات کامل در چت نوشته شده است."
    clean = re.sub(r"\n+", " ", clean)
    clean = re.sub(r"\s+", " ", clean).strip()
    clean = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF]", "", clean).strip()
    if len(clean) <= limit:
        return clean
    # Split into sentence-like units (Persian and English punctuation).
    units = [part.strip(" -–—:;") for part in re.split(r"(?<=[.!?؟।])\s+|\s*[؛;]\s*", clean) if part.strip(" -–—:;")]
    if len(units) <= 1:
        snippet = clean[:limit].rsplit(" ", 1)[0].strip()
        prefix = "In short: " if lang == "en" else "خلاصه: "
        return (prefix + snippet + "…")[: limit + 20]
    keywords = re.compile(
        r"نتیجه|خلاصه|پیشنهاد|توصیه|باید|انجام شد|آماده|تمام شد|مشکل|خطا|در مجموع|بنابراین|پس |summary|result|conclusion|recommend|ready|done|must|should|issue|error|therefore|in short",
        re.IGNORECASE,
    )
    ranked: list[int] = [0]
    for idx, unit in enumerate(units):
        if idx not in ranked and keywords.search(unit):
            ranked.append(idx)
    last = len(units) - 1
    if last not in ranked and ("?" in units[last] or "؟" in units[last]):
        ranked.append(last)
    ranked = sorted(set(ranked))[:4]
    prefix = "In short: " if lang == "en" else "خلاصه: "
    chosen: list[str] = []
    used = len(prefix)
    for idx in ranked:
        unit = units[idx].strip()
        if not unit:
            continue
        if idx == 0 and len(unit) > limit - 20:
            unit = unit[: limit - 24].rsplit(" ", 1)[0].strip() + "…"
        if any(unit[:80] == existing[:80] for existing in chosen):
            continue
        addition = len(unit) + (1 if chosen else 0)
        if used + addition > limit:
            if not chosen:
                chosen.append(unit[: limit - used - 1].rstrip() + "…")
            break
        chosen.append(unit)
        used += addition
    if not chosen:
        chosen = [clean[: max(20, limit - len(prefix) - 1)].rsplit(" ", 1)[0] + "…"]
    result = prefix + " ".join(chosen)
    return result[: limit + 20].strip()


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


class VoskStreamSession:
    """Incremental 16 kHz mono PCM recognizer used by the live voice socket."""

    def __init__(self, recognizer: Any, language: str, hints: str = "") -> None:
        self.recognizer = recognizer
        self.language = language
        self.hints = hints
        self.committed = ""

    def _clean(self, text: str, *, partial: bool = False) -> str:
        result = postprocess_transcript(text, self.language, self.hints)
        if partial and result and result[-1] not in ".!?؟…":
            return result
        return result

    def accept(self, pcm: bytes) -> dict[str, Any]:
        if not pcm:
            return {"type": "partial", "text": self._clean(self.committed, partial=True)}
        if self.recognizer.AcceptWaveform(pcm):
            try:
                segment = str(json.loads(self.recognizer.Result() or "{}").get("text") or "").strip()
            except Exception:
                segment = ""
            if segment:
                self.committed = (self.committed + " " + segment).strip()
            return {"type": "partial", "text": self._clean(self.committed, partial=True), "committed": bool(segment)}
        try:
            partial = str(json.loads(self.recognizer.PartialResult() or "{}").get("partial") or "").strip()
        except Exception:
            partial = ""
        merged = (self.committed + " " + partial).strip() if partial else self.committed
        return {"type": "partial", "text": self._clean(merged, partial=True)}

    def final(self) -> str:
        try:
            tail = str(json.loads(self.recognizer.FinalResult() or "{}").get("text") or "").strip()
        except Exception:
            tail = ""
        merged = (self.committed + " " + tail).strip() if tail else self.committed
        return postprocess_transcript(merged, self.language, self.hints)


class VoiceService:
    def __init__(self, data_dir: Path, *, auto_download: bool = True, models_dir: Path | None = None) -> None:
        self.data_dir = Path(data_dir)
        self.explicit_dir = Path(models_dir) if models_dir else None
        self.env_dir = Path(os.environ["STUDIO_VOSK_MODELS_DIR"]) if os.environ.get("STUDIO_VOSK_MODELS_DIR") else None
        self.auto_download = auto_download
        self._downloads: dict[str, dict[str, Any]] = {}
        self._models: dict[str, Any] = {}
        self._models_lock = threading.Lock()
        self._whisper_model: Any = None
        self._whisper_lock = threading.Lock()
        self._whisper_dirs = self._find_whisper_dirs()
        self._strong_download: dict[str, Any] = {"name": "large-v3-turbo", "downloading": False, "bytes": 0, "total": 0, "error": "", "done": False}
        self._select_whisper_model()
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
            shared = appdata / "NeuroForgeStudioBeta" / "data" / "voice-models"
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
    # -------------------------------------------- bundled faster-whisper (record-then-transcribe)
    WHISPER_MODELS = ("base", "small", "large-v3-turbo")
    TURBO_REPO = "deepdml/faster-whisper-large-v3-turbo-ct2"

    def _explicit_whisper_choice(self) -> str:
        raw = os.environ.get("STUDIO_WHISPER_MODEL", "").strip().lower()
        if raw in {"turbo", "large-v3-turbo", "large_v3_turbo"}:
            return "large-v3-turbo"
        if raw in {"base", "small"}:
            return raw
        return ""

    def _select_whisper_model(self) -> None:
        """Explicit env choice wins; otherwise prefer the strongest available model (turbo > small > base)."""
        explicit = self._explicit_whisper_choice()
        if explicit and explicit in self._whisper_dirs:
            name = explicit
        elif "large-v3-turbo" in self._whisper_dirs:
            name = "large-v3-turbo"
        elif "small" in self._whisper_dirs:
            name = "small"
        elif "base" in self._whisper_dirs:
            name = "base"
        else:
            name = ""
        if name != getattr(self, "_whisper_name", None):
            self._whisper_name = name
            self._whisper_dir = self._whisper_dirs.get(name)
            self._whisper_model = None
        elif not hasattr(self, "_whisper_dir"):
            self._whisper_dir = self._whisper_dirs.get(name)

    def _turbo_auto_enabled(self) -> bool:
        if not self.auto_download:
            return False
        if os.environ.get("STUDIO_VOICE_AUTO_DOWNLOAD", "1").strip().lower() in {"0", "false", "no"}:
            return False
        return os.environ.get("STUDIO_WHISPER_TURBO_AUTO", "1").strip().lower() not in {"0", "false", "no"}

    def _maybe_start_turbo_download(self) -> None:
        """Optionally fetch the stronger large-v3-turbo model once in the background into the app data dir.

        Offline builds keep working with the bundled small/base models; when the download finishes, transcription
        switches to turbo automatically (unless the user pinned a model with STUDIO_WHISPER_MODEL)."""
        if not self._turbo_auto_enabled():
            return
        if "large-v3-turbo" in self._whisper_dirs:
            return
        state = self._strong_download
        if state.get("downloading"):
            return
        try:
            # Skip when a strong model is already visible through env/shared roots but not indexed yet.
            if (self._install_root() / "faster-whisper-large-v3-turbo" / "model.bin").is_file():
                self._whisper_dirs = self._find_whisper_dirs()
                self._select_whisper_model()
                return
        except Exception:
            pass
        state["downloading"] = True
        state["error"] = ""
        threading.Thread(target=self._download_turbo_worker, daemon=True, name="whisper-turbo-download").start()

    def _download_turbo_worker(self) -> None:
        state = self._strong_download
        base = f"https://huggingface.co/{self.TURBO_REPO}/resolve/main"
        files = ["config.json", "tokenizer.json", "vocabulary.txt", "preprocessor_config.json", "model.bin"]
        try:
            root = self._install_root()
            target = root / "faster-whisper-large-v3-turbo"
            part_dir = root / "faster-whisper-large-v3-turbo.part"
            part_dir.mkdir(parents=True, exist_ok=True)
            totals = {"model.bin": 1_620_000_000}
            for filename in files:
                url = f"{base}/{filename}"
                dest = part_dir / filename
                if dest.is_file() and dest.stat().st_size > 0 and filename != "model.bin":
                    state["bytes"] = int(state.get("bytes") or 0) + dest.stat().st_size
                    continue
                with httpx.stream("GET", url, follow_redirects=True, timeout=180.0) as response:
                    response.raise_for_status()
                    length = int(response.headers.get("content-length") or 0)
                    if length:
                        if filename == "model.bin":
                            state["total"] = int(state.get("bytes") or 0) + length
                        else:
                            state["total"] = max(int(state.get("total") or 0), int(totals.get("model.bin") or 0))
                        totals[filename] = length
                    with open(dest, "wb") as handle:
                        for chunk in response.iter_bytes(1 << 20):
                            handle.write(chunk)
                            state["bytes"] = int(state.get("bytes") or 0) + len(chunk)
            if target.exists():
                shutil.rmtree(target, ignore_errors=True)
            shutil.move(str(part_dir), str(target))
            state["done"] = True
            self._whisper_dirs = self._find_whisper_dirs()
            self._select_whisper_model()
        except Exception as exc:  # noqa: BLE001
            state["error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
        finally:
            state["downloading"] = False

    def _find_whisper_dirs(self) -> dict[str, Path]:
        """Locate bundled faster-whisper models (PyInstaller _MEIPASS or repo runtime/models). No external path reference at runtime."""
        found: dict[str, Path] = {}
        roots: list[Path] = []
        if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
            roots.append(Path(sys._MEIPASS) / "models")
        roots.append(Path(__file__).resolve().parents[2] / "runtime" / "models")
        roots.append(self.data_dir / "voice-models")
        for name in self.WHISPER_MODELS:
            env_key = "STUDIO_WHISPER_TURBO_DIR" if name == "large-v3-turbo" else f"STUDIO_WHISPER_{name.upper()}_DIR"
            explicit_choice = self._explicit_whisper_choice() or getattr(self, "_whisper_name", "")
            override = os.environ.get(env_key) or (os.environ.get("STUDIO_WHISPER_MODEL_DIR") if explicit_choice == name else "")
            candidates: list[Path] = ([Path(override)] if override else []) + [root / f"faster-whisper-{name}" for root in roots]
            for cand in candidates:
                try:
                    if (cand / "model.bin").is_file() and (cand / "tokenizer.json").is_file() and (cand / "config.json").is_file():
                        found[name] = cand
                        break
                except OSError:
                    continue
        return found

    def _whisper_available(self) -> bool:
        if self._whisper_dir is None:
            return False
        try:
            import ctranslate2  # type: ignore  # noqa: F401
            import faster_whisper  # type: ignore  # noqa: F401
            return True
        except Exception:
            return False

    def _get_whisper_model(self) -> Any:
        if self._whisper_model is not None:
            return self._whisper_model
        with self._whisper_lock:
            if self._whisper_model is not None:
                return self._whisper_model
            if self._whisper_dir is None:
                raise VoiceUnavailable("Bundled speech model is missing from this build.")
            from faster_whisper import WhisperModel  # type: ignore

            threads = max(2, min(8, os.cpu_count() or 4))
            self._whisper_model = WhisperModel(str(self._whisper_dir), device="cpu", compute_type="int8", cpu_threads=threads, local_files_only=True)
            return self._whisper_model

    def _transcribe_whisper(self, audio: bytes, *, filename: str, lang: str, hints: str, started: float) -> dict[str, Any]:
        model = self._get_whisper_model()
        suffix = Path(filename or "recording.wav").suffix.lower() or ".wav"
        if suffix not in {".wav", ".webm", ".ogg", ".mp3", ".m4a", ".mp4", ".flac"}:
            suffix = ".wav"
        tmp_path = ""
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as handle:
                handle.write(audio)
                tmp_path = handle.name
            language = None if lang not in {"fa", "en"} else lang
            segments, info = model.transcribe(
                tmp_path,
                language=language,
                beam_size=5,
                best_of=5,
                temperature=[0.0, 0.2, 0.4],
                vad_filter=True,
                vad_parameters={"min_silence_duration_ms": 300},
                condition_on_previous_text=False,
                no_speech_threshold=0.6,
                compression_ratio_threshold=2.4,
                initial_prompt=(hints[:300] or None),
            )
            parts = [str(getattr(seg, "text", "") or "").strip() for seg in segments]
            raw_text = " ".join(part for part in parts if part).strip()
            detected = str(getattr(info, "language", None) or lang or "fa")
            text = postprocess_transcript(raw_text, detected[:2] if detected[:2] in {"fa", "en"} else lang, hints)
            return {
                "ok": True,
                "text": text,
                "empty": not bool(text),
                "language": detected,
                "requested_language": lang,
                "language_probability": round(float(getattr(info, "language_probability", 0.0) or 0.0), 3),
                "engine": f"faster-whisper-{self._whisper_name}",
                "model": f"faster-whisper-{self._whisper_name} (int8, CPU, bundled)",
                "filename": filename,
                "duration_ms": int((time.perf_counter() - started) * 1000),
                "audio_seconds": round(float(getattr(info, "duration", 0.0) or 0.0), 2),
                "mode": "record_then_transcribe",
            }
        finally:
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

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
        try:
            self._maybe_start_turbo_download()
        except Exception:
            pass
        whisper_ok = self._whisper_available()
        home_env = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "NeuroForge Studio Beta" / "resources" / "runtime" / "_MEI"
        _ = home_env
        return {
            "languages": ["fa", "en"],
            "stt": {
                "engine": f"faster-whisper-{self._whisper_name}" if whisper_ok else "vosk-local",
                "available": bool(whisper_ok or (engine_ok and bool(ready))),
                "engine_installed": bool(whisper_ok or engine_ok),
                "ready_languages": ["fa", "en"] if whisper_ok else ready,
                "models": models,
                "mode": "record_then_transcribe" if whisper_ok else "vosk-full-recording-fallback",
                "whisper": {
                    "available": whisper_ok, "engine": "faster-whisper", "model": self._whisper_name, "bundled": True,
                    "bundled_models": sorted(self._whisper_dirs), "path": str(self._whisper_dir) if self._whisper_dir else "",
                    "mode": "record_then_transcribe", "quality": ("high" if self._whisper_name in {"large-v3-turbo", "small"} else "fast"),
                    "default_model": self._whisper_name,
                    "strong_model": {
                        "name": "large-v3-turbo", "available": "large-v3-turbo" in self._whisper_dirs,
                        "downloading": bool(self._strong_download.get("downloading")), "done": bool(self._strong_download.get("done")),
                        "bytes": int(self._strong_download.get("bytes") or 0), "total": int(self._strong_download.get("total") or 0),
                        "progress": int(min(100, 100 * int(self._strong_download.get("bytes") or 0) / max(1, int(self._strong_download.get("total") or 1_620_000_000)))),
                        "error": str(self._strong_download.get("error") or ""), "auto_download": self._turbo_auto_enabled(),
                        "path": str(self._whisper_dirs.get("large-v3-turbo")) if "large-v3-turbo" in self._whisper_dirs else "",
                        "note": "مدل قوی‌تر large-v3-turbo (دقت بالاتر برای فارسی/انگلیسی) در پس‌زمینه در پوشهٔ دادهٔ برنامه دانلود می‌شود و پس از آماده‌شدن خودکار استفاده می‌شود؛ مدل small به‌صورت bundled آفلاین همیشه در دسترس است.",
                    },
                    "note": "ضبط در پس‌زمینه انجام می‌شود و متن کامل پس از پایان ضبط با مدل faster-whisper (int8 روی CPU) استخراج می‌شود. پیش‌فرض اکنون مدل bundled small (دقیق‌تر از base) است؛ در صورت دسترسی شبکه، large-v3-turbo خودکار در پس‌زمینه دانلود و جایگزین می‌شود. با STUDIO_WHISPER_MODEL=base|small|large-v3-turbo می‌توان مدل را ثابت کرد.",
                },
                "note": "Local offline speech recognition. Recording happens in the background and the full clip is transcribed right after you stop, for higher accuracy.",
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

    def transcribe(self, audio: bytes, *, filename: str = "recording.wav", language: str = "", hints: str = "") -> dict[str, Any]:
        started = time.perf_counter()
        try:
            self._maybe_start_turbo_download()
        except Exception:
            pass
        lang = (language or "fa").lower()[:2]
        if lang not in VOSK_MODELS:
            raise VoiceUnavailable("Only Persian (fa) and English (en) speech recognition are supported.")
        if not audio:
            raise VoiceUnavailable("Empty recording.")
        if self._whisper_available():
            try:
                return self._transcribe_whisper(audio, filename=filename, lang=lang, hints=hints, started=started)
            except Exception as exc:  # noqa: BLE001
                # Fall through to Vosk only if it is installed and ready; otherwise report honestly.
                fallback_error = f"{type(exc).__name__}: {exc}"
                try:
                    import vosk  # type: ignore  # noqa: F401
                except Exception:
                    raise VoiceUnavailable(f"Speech recognition failed: {fallback_error[:200]}") from exc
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
        text = postprocess_transcript(str(final.get("text") or "").strip(), lang, hints)
        return {
            "ok": True,
            "text": text,
            "empty": not bool(text),
            "language": lang,
            "engine": "vosk-local",
            "filename": filename,
            "duration_ms": int((time.perf_counter() - started) * 1000),
        }

    def open_stream(self, language: str = "fa", hints: str = "") -> VoskStreamSession:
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
        from vosk import KaldiRecognizer  # type: ignore

        model = self._get_model(lang, path)
        recognizer = KaldiRecognizer(model, 16000)
        return VoskStreamSession(recognizer, lang, hints=hints[:600])

    # --------------------------------------------------------------------- TTS
    def voices(self) -> list[dict[str, str]]:
        return list(TTS_VOICES)

    def _resolve_voice(self, language: str, voice: str | None) -> str:
        lang = (language or "fa").lower()
        if voice and voice in ALLOWED_VOICES:
            return voice
        return TTS_DEFAULT.get(lang) or TTS_DEFAULT["fa"]

    def synthesize(self, text: str, *, language: str = "fa", voice: str | None = None, rate: str = "", concise: bool = False, emotion: str = "auto") -> tuple[bytes, str]:
        raw = " ".join(str(text or "").split()).strip()
        if not raw:
            raise ValueError("Text is required for speech synthesis.")
        if concise:
            clean = spoken_summary(raw, language)
        else:
            clean = raw[:3000]
        selected = self._resolve_voice(language, voice)
        chosen_emotion = detect_emotion(raw, language) if str(emotion or "auto").lower() == "auto" else str(emotion).lower()
        prosody = emotion_prosody(chosen_emotion, language)
        chosen_rate = rate or prosody["rate"]
        chosen_pitch = prosody["pitch"]
        chosen_volume = prosody["volume"]
        key = hashlib.sha256(f"{selected}|{chosen_rate}|{chosen_pitch}|{chosen_volume}|{clean}".encode()).hexdigest()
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
            communicate = edge_tts.Communicate(clean, selected, rate=chosen_rate, pitch=chosen_pitch, volume=chosen_volume)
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
