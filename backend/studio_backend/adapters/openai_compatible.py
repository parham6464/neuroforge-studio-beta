"""HTTP model provider and CLI engine detection adapters."""

from __future__ import annotations

import json
import time
from typing import Any
from urllib.parse import urlparse

import httpx

from .. import vault
from .base import detect_executable

CLI_DEFAULTS = {"opencode": "opencode", "claude-code": "claude", "codex": "codex"}
OPENAI_KINDS = {"openai-compatible", "ollama-local"}


def _base_url(provider: dict[str, Any]) -> str:
    url = str(provider.get("base_url") or "").strip().rstrip("/")
    if not url and provider.get("kind") == "ollama-local":
        return "http://127.0.0.1:11434/v1"
    return url


def test_provider(provider: dict[str, Any], api_key: str | None = None) -> dict[str, Any]:
    kind = str(provider.get("kind") or "")
    started = time.perf_counter()
    config = provider.get("config") or {}
    if kind == "neuroforge":
        try:
            from ..neuroforge_bridge import NeuroForgeBridge

            info = NeuroForgeBridge().info()
        except Exception as exc:
            return {"ok": False, "status": "unavailable", "error": f"{type(exc).__name__}: {exc}", "latency_ms": 0}
        return {
            "ok": True,
            "status": "available",
            "capabilities": {"chat": True, "tools": True, "evidence": True, "voice": False, "local": True, "subagent_visibility": "unavailable"},
            "detail": f"Bundled NeuroForge {info['version']} ({info['identity']})",
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }
    if kind in CLI_DEFAULTS:
        executable = str(config.get("executable") or CLI_DEFAULTS[kind])
        detection = detect_executable(executable)
        visibility = config.get("subagent_visibility")
        if visibility not in {"full", "partial", "unavailable"}:
            visibility = "unavailable"
        return {
            "ok": bool(detection["available"]),
            "status": "available" if detection["available"] else "unavailable",
            "executable": detection["executable"],
            "version": detection["version"],
            "detail": detection["detail"],
            "capabilities": {
                "chat": bool(detection["available"]),
                "tools": bool(detection["available"]),
                "voice": bool(config.get("native_audio")) if detection["available"] else False,
                "subagent_visibility": visibility,
                "local": True,
                "command_configured": bool(config.get("command")),
            },
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }
    if kind in OPENAI_KINDS:
        base = _base_url(provider)
        if not base:
            return {"ok": False, "status": "unavailable", "error": "base_url is empty", "latency_ms": 0}
        key = api_key or vault.get_secret(str(provider.get("id") or ""))
        headers = {"Accept": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        try:
            with httpx.Client(timeout=15) as client:
                response = client.get(f"{base}/models", headers=headers)
            latency = int((time.perf_counter() - started) * 1000)
            if response.status_code >= 400:
                return {
                    "ok": False,
                    "status": "unavailable",
                    "http_status": response.status_code,
                    "error": f"Endpoint returned HTTP {response.status_code}",
                    "latency_ms": latency,
                    "host": urlparse(base).netloc,
                }
            payload = response.json()
            models = []
            if isinstance(payload, dict):
                for item in payload.get("data") or []:
                    if isinstance(item, dict) and item.get("id"):
                        models.append(str(item["id"]))
                for item in payload.get("models") or []:
                    if isinstance(item, dict) and (item.get("name") or item.get("id") or item.get("model")):
                        models.append(str(item.get("name") or item.get("id") or item.get("model")))
                    elif isinstance(item, str):
                        models.append(item)
            return {
                "ok": True,
                "status": "available",
                "models": sorted(set(models))[:200],
                "host": urlparse(base).netloc,
                "latency_ms": latency,
                "capabilities": {
                    "chat": True,
                    "tools": bool(config.get("tools", False)),
                    "voice": bool(config.get("audio", True)) and "audio" in config.get("modalities", ["text", "audio"]),
                    "local": provider.get("kind") == "ollama-local" or urlparse(base).hostname in {"127.0.0.1", "localhost", "::1"},
                    "subagent_visibility": config.get("subagent_visibility") or "unavailable",
                },
            }
        except Exception as exc:
            return {
                "ok": False,
                "status": "unavailable",
                "error": f"{type(exc).__name__}: {exc}",
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "host": urlparse(base).netloc,
            }
    return {"ok": False, "status": "unavailable", "error": f"Unsupported provider kind: {kind}", "latency_ms": 0}


def chat_completion(
    provider: dict[str, Any],
    *,
    model: str,
    messages: list[dict[str, str]],
    api_key: str | None = None,
    timeout: int = 90,
) -> dict[str, Any]:
    base = _base_url(provider)
    if not base:
        return {"ok": False, "error": "Provider base_url is not configured.", "status": "not_executed"}
    key = api_key or vault.get_secret(str(provider.get("id") or ""))
    if not key and provider.get("kind") == "openai-compatible" and not provider.get("config", {}).get("key_optional"):
        return {"ok": False, "error": "No API key stored in the OS vault for this provider.", "status": "not_executed"}
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    body = {"model": model, "messages": messages, "stream": False}
    started = time.perf_counter()
    try:
        with httpx.Client(timeout=timeout) as client:
            response = client.post(f"{base}/chat/completions", headers=headers, json=body)
        latency = int((time.perf_counter() - started) * 1000)
        if response.status_code >= 400:
            return {
                "ok": False,
                "error": f"Provider returned HTTP {response.status_code}",
                "status_code": response.status_code,
                "latency_ms": latency,
                "host": urlparse(base).netloc,
            }
        payload = response.json()
        choices = payload.get("choices") or []
        content = ""
        if choices and isinstance(choices[0], dict):
            message = choices[0].get("message") or {}
            content = str(message.get("content") or "")
        return {
            "ok": bool(content),
            "text": content,
            "model": payload.get("model") or model,
            "usage": payload.get("usage") or {},
            "latency_ms": latency,
            "host": urlparse(base).netloc,
            "error": "" if content else "Provider returned an empty response.",
        }
    except Exception as exc:
        return {
            "ok": False,
            "error": f"{type(exc).__name__}: {exc}",
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "host": urlparse(base).netloc,
        }


def transcribe_audio(provider: dict[str, Any], audio: bytes, filename: str, language: str = "") -> dict[str, Any]:
    base = _base_url(provider)
    if not base:
        return {"ok": False, "status": "unavailable", "error": "No transcription provider configured."}
    key = vault.get_secret(str(provider.get("id") or ""))
    config = provider.get("config") or {}
    model = str(config.get("transcription_model") or "whisper-1")
    headers: dict[str, str] = {"Accept": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    data = {"model": model}
    if language:
        data["language"] = language
    files = {"file": (filename, audio, "application/octet-stream")}
    try:
        with httpx.Client(timeout=120) as client:
            response = client.post(f"{base}/audio/transcriptions", headers=headers, data=data, files=files)
        if response.status_code >= 400:
            return {"ok": False, "status": "unavailable", "error": f"Transcription endpoint returned HTTP {response.status_code}"}
        payload = response.json()
        text = str(payload.get("text") or "").strip()
        return {"ok": bool(text), "text": text, "model": model, "error": "" if text else "Empty transcription"}
    except Exception as exc:
        return {"ok": False, "status": "unavailable", "error": f"{type(exc).__name__}: {exc}"}


def normalize_models_for_display(models_json: Any) -> str:
    try:
        return json.dumps(models_json, ensure_ascii=False)
    except Exception:
        return "[]"
