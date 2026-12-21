"""HTTP model provider and CLI engine detection adapters."""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any
from urllib.parse import urlparse

import httpx

from .. import vault
from . import cli_agents

CLI_DEFAULTS = {"opencode": "opencode", "claude-code": "claude", "codex": "codex"}
OPENAI_KINDS = {"openai-compatible", "ollama-local"}
TRANSIENT_STATUSES = {408, 409, 425, 429, 500, 502, 503, 504, 520, 521, 522, 523, 524}


def _base_url(provider: dict[str, Any]) -> str:
    url = str(provider.get("base_url") or "").strip().rstrip("/")
    if not url and provider.get("kind") == "ollama-local":
        return "http://127.0.0.1:11434/v1"
    return url


def _catalog_entry(item: dict[str, Any]) -> dict[str, Any]:
    price = ((item.get("cost") or {}).get("text") or {}) if isinstance(item.get("cost"), dict) else {}
    input_price = (price.get("input") or {}).get("price") if isinstance(price.get("input"), dict) else None
    output_price = (price.get("output") or {}).get("price") if isinstance(price.get("output"), dict) else None
    limit = item.get("limit") if isinstance(item.get("limit"), dict) else {}
    entry: dict[str, Any] = {"id": str(item.get("id") or item.get("name") or "")}
    if item.get("name"):
        entry["name"] = str(item["name"])
    if limit.get("context"):
        entry["context_limit"] = int(limit["context"])
    if input_price is not None or output_price is not None:
        entry["input_price"] = input_price
        entry["output_price"] = output_price
        entry["free"] = (input_price in (0, 0.0, None)) and (output_price in (0, 0.0, None))
    lowered = entry["id"].lower()
    if any(word in lowered for word in ("reason", "thinking", "r1", "o1", "o3", "o4")):
        entry["reasoning"] = True
    return entry


def extract_models(payload: Any) -> tuple[list[str], dict[str, dict[str, Any]]]:
    models: list[str] = []
    catalog: dict[str, dict[str, Any]] = {}
    if not isinstance(payload, dict):
        return models, catalog
    items = payload.get("data") or payload.get("models") or []
    for item in items:
        if isinstance(item, dict):
            model_id = item.get("id") or item.get("name") or item.get("model")
            if model_id:
                model_id = str(model_id)
                models.append(model_id)
                catalog[model_id] = _catalog_entry({**item, "id": model_id})
        elif isinstance(item, str):
            models.append(item)
    unique = sorted(set(models))
    return unique[:300], {key: catalog[key] for key in unique[:300] if key in catalog}


def _configured_models(provider: dict[str, Any]) -> list[str]:
    """Model ids supplied by the user/preset before (or instead of) discovery."""
    config = provider.get("config") or {}
    values: list[str] = []
    for source in (provider.get("models"), config.get("suggested_models"), [config.get("default_model")]):
        items = source if isinstance(source, (list, tuple)) else [source]
        for item in items:
            text = str(item or "").strip()
            if text and text not in values:
                values.append(text)
    return values[:300]


def _http_capabilities(provider: dict[str, Any], config: dict[str, Any], base: str) -> dict[str, Any]:
    return {
        "chat": True,
        "tools": bool(config.get("tools", False)),
        "voice": bool(config.get("audio", True)) and "audio" in config.get("modalities", ["text", "audio"]),
        "local": provider.get("kind") == "ollama-local" or urlparse(base).hostname in {"127.0.0.1", "localhost", "::1"},
        "subagent_visibility": config.get("subagent_visibility") or "unavailable",
        "auto_detect": True,
        "invocation": "openai-chat-completions",
    }


def _verify_chat_endpoint(client: httpx.Client, base: str, headers: dict[str, str], model: str) -> tuple[bool, int, str]:
    """Tiny chat request fallback for endpoints that do not expose GET /models."""
    try:
        verify = client.post(
            f"{base}/chat/completions",
            headers={**headers, "Content-Type": "application/json"},
            json={"model": model, "messages": [{"role": "user", "content": "ping"}], "max_tokens": 8, "stream": False},
        )
    except Exception as exc:
        return False, 0, f"{type(exc).__name__}: {exc}"
    if verify.status_code >= 400:
        return False, verify.status_code, f"Chat endpoint returned HTTP {verify.status_code}"
    try:
        payload = verify.json()
    except Exception:
        return False, verify.status_code, "Chat endpoint returned a non-JSON response."
    if not isinstance(payload, dict) or not payload.get("choices"):
        return False, verify.status_code, "Chat endpoint did not return a chat completion."
    return True, verify.status_code, ""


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
        detection = cli_agents.detect(provider)
        availability = bool(detection.get("available"))
        models: list[str] = []
        discovery_error = ""
        if availability and config.get("discover_models", True):
            try:
                models = cli_agents.discover_models(provider)
            except Exception as exc:
                discovery_error = f"{type(exc).__name__}: {exc}"
        invocation = cli_agents.build_invocation(provider, model=str(config.get("default_model") or "")) if availability else []
        visibility = config.get("subagent_visibility")
        if visibility not in {"full", "partial", "unavailable"}:
            visibility = "unavailable"
        return {
            "ok": availability,
            "status": "available" if availability else "unavailable",
            "executable": detection["executable"],
            "version": detection["version"],
            "detail": detection["detail"] + (" Models discovered automatically." if models else ""),
            "models": models,
            "model_discovery": "ok" if models else ("unavailable" if availability and not discovery_error else "failed" if discovery_error else "not_supported"),
            "invocation_preview": invocation,
            "capabilities": {
                "chat": availability,
                "tools": availability,
                "voice": bool(config.get("native_audio")) if availability else False,
                "subagent_visibility": visibility,
                "local": True,
                "command_configured": availability and bool(invocation),
                "auto_command": True,
            },
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }
    if kind in OPENAI_KINDS:
        base = _base_url(provider)
        if not base:
            return {"ok": False, "status": "unavailable", "error": "base_url is empty", "latency_ms": 0, "retryable": False}
        key = api_key or vault.get_secret(str(provider.get("id") or ""))
        headers = {"Accept": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        configured = _configured_models(provider)
        host = urlparse(base).netloc
        capabilities = _http_capabilities(provider, config, base)
        try:
            with httpx.Client(timeout=15) as client:
                response = client.get(f"{base}/models", headers=headers)
                latency = int((time.perf_counter() - started) * 1000)
                if response.status_code in {404, 405} and configured:
                    # Custom/z.ai-compatible gateways may only expose chat completions.
                    verified, status_code, error = _verify_chat_endpoint(client, base, headers, configured[0])
                    total = int((time.perf_counter() - started) * 1000)
                    if not verified:
                        return {
                            "ok": False,
                            "status": "unavailable",
                            "http_status": status_code or response.status_code,
                            "retryable": status_code in TRANSIENT_STATUSES or status_code >= 500,
                            "error": error,
                            "latency_ms": total,
                            "host": host,
                        }
                    return {
                        "ok": True,
                        "status": "available",
                        "models": configured,
                        "model_catalog": {},
                        "model_discovery": "manual",
                        "detail": f"Verified {configured[0]} against POST /chat/completions. GET /models is not available on this endpoint.",
                        "host": host,
                        "latency_ms": total,
                        "capabilities": capabilities,
                    }
                if response.status_code >= 400:
                    return {
                        "ok": False,
                        "status": "unavailable",
                        "http_status": response.status_code,
                        "retryable": response.status_code in TRANSIENT_STATUSES or response.status_code >= 500,
                        "error": f"Endpoint returned HTTP {response.status_code}",
                        "latency_ms": latency,
                        "host": host,
                    }
                payload = response.json()
                models, catalog = extract_models(payload)
                if not models and configured:
                    verified, status_code, error = _verify_chat_endpoint(client, base, headers, configured[0])
                    total = int((time.perf_counter() - started) * 1000)
                    if not verified:
                        return {
                            "ok": False,
                            "status": "unavailable",
                            "http_status": status_code or response.status_code,
                            "retryable": status_code in TRANSIENT_STATUSES or status_code >= 500,
                            "error": error,
                            "latency_ms": total,
                            "host": host,
                        }
                    return {
                        "ok": True,
                        "status": "available",
                        "models": configured,
                        "model_catalog": catalog,
                        "model_discovery": "manual",
                        "detail": f"Verified {configured[0]} against POST /chat/completions. The /models response listed no models.",
                        "host": host,
                        "latency_ms": total,
                        "capabilities": capabilities,
                    }
                return {
                    "ok": True,
                    "status": "available",
                    "models": models,
                    "model_catalog": catalog,
                    "model_discovery": "ok",
                    "host": host,
                    "latency_ms": latency,
                    "capabilities": capabilities,
                }
        except Exception as exc:
            return {
                "ok": False,
                "status": "unavailable",
                "error": f"{type(exc).__name__}: {exc}",
                "retryable": True,
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "host": host,
            }
    return {"ok": False, "status": "unavailable", "error": f"Unsupported provider kind: {kind}", "latency_ms": 0, "retryable": False}


def _session_for(provider: dict[str, Any], session_id: str | None) -> str:
    if session_id:
        return session_id
    existing = str((provider.get("config") or {}).get("studio_session_id") or "")
    if existing:
        return existing
    digest = hashlib.sha256(str(provider.get("id") or "studio").encode("utf-8")).hexdigest()[:24]
    return f"ses_studio_{digest}"


def chat_completion(
    provider: dict[str, Any],
    *,
    model: str,
    messages: list[dict[str, str]],
    api_key: str | None = None,
    timeout: int = 90,
    max_tokens: int | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    base = _base_url(provider)
    if not base:
        return {"ok": False, "error": "Provider base_url is not configured.", "status": "not_executed", "retryable": False}
    config = provider.get("config") or {}
    key = api_key or vault.get_secret(str(provider.get("id") or ""))
    if not key and provider.get("kind") == "openai-compatible" and not config.get("key_optional"):
        return {"ok": False, "error": "No API key stored in the OS vault for this provider.", "status": "not_executed", "retryable": False}
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    parsed = urlparse(base)
    if parsed.hostname and parsed.hostname.endswith("opencode.ai") and "/inference" in (parsed.path or ""):
        # OpenCode Go / Console gateways route efficiently with a stable session header.
        headers["x-opencode-session"] = _session_for(provider, session_id)
    body: dict[str, Any] = {"model": model, "messages": messages, "stream": False}
    token_cap = max_tokens if max_tokens is not None else config.get("max_tokens")
    if token_cap:
        try:
            body["max_tokens"] = max(32, min(int(token_cap), 8192))
        except (TypeError, ValueError):
            pass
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
                "http_status": response.status_code,
                "retryable": response.status_code in TRANSIENT_STATUSES or response.status_code >= 500,
                "latency_ms": latency,
                "host": parsed.netloc,
            }
        payload = response.json()
        choices = payload.get("choices") or []
        content = ""
        if choices and isinstance(choices[0], dict):
            message = choices[0].get("message") or {}
            content = str(message.get("content") or "")
            if not content and message.get("reasoning_content"):
                content = ""
        usage = payload.get("usage") or {}
        cache_hit = int(usage.get("prompt_cache_hit_tokens") or ((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0) or 0)
        return {
            "ok": bool(content),
            "retryable": not bool(content),
            "text": content,
            "model": payload.get("model") or model,
            "usage": usage,
            "cache_hit_tokens": cache_hit,
            "latency_ms": latency,
            "host": parsed.netloc,
            "error": "" if content else "Provider returned an empty response.",
        }
    except Exception as exc:
        return {
            "ok": False,
            "error": f"{type(exc).__name__}: {exc}",
            "retryable": True,
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "host": parsed.netloc,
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
