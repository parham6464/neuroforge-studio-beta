"""Adapters for external coding-agent CLIs: OpenCode, Claude Code and Codex.

Studio never asks the user to hand-write an execution command. It resolves the
CLI, detects its models when the CLI supports model listing, and composes the
correct invocation itself. Explicit commands remain supported as a hidden
advanced override for tests and power users.
"""

from __future__ import annotations

import atexit
import base64
import json
import os
import re
import secrets
import shlex
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .base import (
    AdapterReply,
    _kill_process_tree,
    detect_executable,
    locate_executable,
    parse_subagent_report,
    run_configured_command,
)

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
CLI_DEFAULTS = {"opencode": "opencode", "claude-code": "claude", "codex": "codex"}
CONSULTANT_AGENT_ID = "consultant-lite"
QUICK_AGENT_ID = "studio-quick"
QUICK_AGENT_SYSTEM = (
    "You are Studio Quick, a concise helpful assistant inside NeuroForge Studio. "
    "Never call tools, never read files and never run commands. "
    "Answer the user's simple question in 1-3 short natural sentences in the user's language."
)
CONSULTANT_AGENT_SYSTEM = (
    "You are a senior silent consultant (second opinion) for another AI agent inside NeuroForge Studio. "
    "Never call tools, never read files, never run commands and never speak to the user. "
    "Reply with at most 5 compact bullets (maximum 150 words): key correctness/architecture risks or a better approach, "
    "missing requirements/edge cases/security concerns, and concrete tests/checks to verify. "
    "Be specific to the task. If the direction is clearly sound, reply exactly: OK: proceed"
)


def opencode_fast_env() -> dict[str, str]:
    """Environment flags that remove slow remote look-ups from cold OpenCode starts.

    OpenCode otherwise tries to refresh models.dev and its console config on
    startup; behind a VPN those requests often hang for 10-20s per process.
    Studio already resolves the model explicitly, so those fetches are pure
    latency (and repeated for each helper call).
    """
    return {
        "OPENCODE_DISABLE_MODELS_FETCH": "1",
        "OPENCODE_DISABLE_AUTOUPDATE": "1",
        "OPENCODE_DISABLE_LSP_DOWNLOAD": "1",
        "OPENCODE_DISABLE_CLAUDE_CODE": "1",
        "OPENCODE_DISABLE_EXTERNAL_SKILLS": "1",
    }


_WARM_LOCK = threading.RLock()
_WARM_SERVER: dict[str, Any] | None = None
_WARM_ATEXIT_REGISTERED = False
TRANSIENT_CLI_RE = re.compile(
    r"(?i)(timeout|timed out|connection (?:reset|refused|closed|aborted)|econnreset|etimedout|network|socket|temporar|rate.?limit|too many requests|overloaded|503|502|504|500|bad gateway|service unavailable|unexpected eof|stream (?:error|closed))"
)


def _candidate_executables(provider: dict[str, Any]) -> list[str]:
    kind = str(provider.get("kind") or "")
    config = provider.get("config") or {}
    candidates: list[str] = []
    explicit = str(config.get("executable") or "").strip()
    if explicit and explicit not in CLI_DEFAULTS.values():
        candidates.append(explicit)
    home = Path.home()
    if kind == "opencode":
        candidates += [
            str(home / ".opencode" / "bin" / "opencode.exe"),
            str(home / ".opencode" / "bin" / "opencode"),
            str(home / ".cache" / "opencode" / "bin" / "opencode.exe"),
            os.path.expandvars(r"%APPDATA%\npm\opencode.cmd"),
            "opencode",
        ]
    elif kind == "claude-code":
        candidates += [
            str(home / ".local" / "bin" / "claude.exe"),
            str(home / ".claude" / "local" / "claude.exe"),
            os.path.expandvars(r"%APPDATA%\npm\claude.cmd"),
            "claude",
        ]
    elif kind == "codex":
        candidates += [
            str(home / ".local" / "bin" / "codex.exe"),
            os.path.expandvars(r"%APPDATA%\npm\codex.cmd"),
            "codex",
        ]
    candidates.append(CLI_DEFAULTS.get(kind, kind))
    return [item for item in candidates if item]


def resolve_executable(provider: dict[str, Any]) -> str:
    for candidate in _candidate_executables(provider):
        found = locate_executable(candidate)
        if found:
            return found
    return ""


def detect(provider: dict[str, Any]) -> dict[str, Any]:
    config = provider.get("config") or {}
    resolved = resolve_executable(provider)
    name = resolved or str(config.get("executable") or CLI_DEFAULTS.get(str(provider.get("kind") or ""), ""))
    detection = detect_executable(name) if name else {"available": False, "executable": "", "version": "", "detail": "No executable is known for this CLI."}
    visibility = config.get("subagent_visibility")
    if visibility not in {"full", "partial", "unavailable"}:
        visibility = "unavailable"
    return {
        **detection,
        "subagent_visibility": visibility,
        "command_configured": bool(resolved or config.get("command")),
        "auto_command": True,
    }


def discover_models(provider: dict[str, Any], timeout: int = 25) -> list[str]:
    """Discover model ids from a CLI that exposes a models subcommand."""
    if str(provider.get("kind") or "") != "opencode":
        return []
    executable = resolve_executable(provider)
    if not executable:
        return []
    try:
        # --standalone keeps this helper from attaching to (or starting/recovering) the user's shared background service.
        completed = subprocess.run([executable, "--standalone", "models"], capture_output=True, timeout=timeout, env=os.environ.copy())
    except Exception:
        return []
    output = ANSI_RE.sub("", (completed.stdout or completed.stderr).decode("utf-8", errors="replace"))
    models: list[str] = []
    seen: set[str] = set()
    for line in output.splitlines():
        text = line.strip()
        if not text or " " in text or "/" not in text:
            continue
        if not re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.:/@+-]+$", text):
            continue
        if text not in seen:
            seen.add(text)
            models.append(text)
    preferred = [item for item in models if item.startswith(("opencode/", "opencode-go/"))]
    rest = [item for item in models if item not in preferred]
    return (preferred + rest)[:250]


def _explicit_command(config: dict[str, Any]) -> list[str]:
    if config.get("auto_command"):
        return []
    command = config.get("command")
    if isinstance(command, str):
        return shlex.split(command, posix=False)
    if isinstance(command, list):
        return [str(item) for item in command]
    return []


def _neuroforge_mcp_entry(project_path: str | None = None) -> dict[str, Any]:
    """OpenCode v2 local MCP server entry for the bundled NeuroForge engine."""
    if bool(getattr(sys, "frozen", False)):
        command = [sys.executable, "mcp"]
    else:
        command = [sys.executable, "-m", "neuroforge", "mcp"]
    if project_path:
        command += ["--project", str(Path(project_path).resolve())]
    return {
        "type": "local",
        "command": command,
        "disabled": False,
        # NeuroForge's MCP server is a classic stdio server; skipping the v2
        # protocol probe avoids a short-lived extra process and startup wait.
        "protocol": "legacy",
        "codemode": False,
        "timeout": {"startup": 15000, "catalog": 15000},
    }


def _merge_mcp_servers(config: dict[str, Any], project_path: str | None = None) -> dict[str, Any]:
    mcp_config = config.get("mcp") if isinstance(config.get("mcp"), dict) else {}
    servers: dict[str, Any] = {}
    if isinstance(mcp_config.get("servers"), dict):
        servers.update(mcp_config["servers"])
    else:
        # Upgrade legacy direct entries (v1 shape) without dropping user config.
        for key, value in mcp_config.items():
            if isinstance(value, dict) and ("command" in value or "url" in value or value.get("type") in {"local", "remote"}):
                servers[key] = value
    servers["neuroforge"] = _neuroforge_mcp_entry(project_path)
    merged_mcp = dict(mcp_config)
    merged_mcp["servers"] = servers
    return {**config, "mcp": merged_mcp}


def neuroforge_mcp_overrides(provider: dict[str, Any], project_path: str | None) -> dict[str, str]:
    """Attach the bundled NeuroForge MCP server to standalone OpenCode agent runs.

    OpenCode v2 expects local servers under ``mcp.servers`` and a single
    ``command`` array; the older ``mcp.<name>`` shape was silently skipped by
    OpenCode. Existing valid config content is preserved and merged.
    """
    if str(provider.get("kind") or "") != "opencode":
        return {}
    if not project_path or not Path(project_path).is_dir():
        return {}
    existing = os.environ.get("OPENCODE_CONFIG_CONTENT", "").strip()
    config: dict[str, Any] = {}
    if existing:
        try:
            parsed = json.loads(existing)
        except Exception:
            return {}
        if not isinstance(parsed, dict):
            return {}
        config = parsed
    merged = _merge_mcp_servers(config, project_path)
    merged.setdefault("share", "disabled")
    return {"OPENCODE_CONFIG_CONTENT": json.dumps(merged, ensure_ascii=False)}


def build_invocation(
    provider: dict[str, Any],
    *,
    model: str = "",
    session_id: str = "",
    attachments: list[str] | None = None,
    consultant: bool = False,
    server_url: str = "",
    agent_name: str = "",
) -> list[str]:
    """Compose the invocation for a CLI without any manual command input.

    Silent consultant/quick calls use a sandboxed read-only agent, archive
    their private session, never resume the user's chat session, and omit
    ``--auto`` so shell/edit permissions cannot be auto-approved. When a warm
    Studio OpenCode server is available, ``server_url`` attaches to it instead
    of cold-starting a private ``--standalone`` server.
    """
    kind = str(provider.get("kind") or "")
    executable = resolve_executable(provider)
    if not executable:
        return []
    chosen_model = (model or str((provider.get("config") or {}).get("default_model") or "")).strip()
    if kind == "opencode":
        if server_url:
            args = [executable, "--server", server_url, "run", "--format", "json"]
        else:
            args = [executable, "--standalone", "run", "--format", "json"]
        if consultant:
            args += ["--agent", agent_name or CONSULTANT_AGENT_ID, "--archived"]
        else:
            # Studio runs CLIs non-interactively; without --auto OpenCode rejects
            # every shell/read/write permission prompt with "This non-interactive
            # run cannot ask the user for permission". Explicit deny rules in the
            # user's OpenCode config are still respected by OpenCode itself.
            if (provider.get("config") or {}).get("auto_approve", True):
                args.append("--auto")
            if session_id:
                args += ["--session", session_id]
        if chosen_model:
            args += ["--model", chosen_model]
        if not consultant:
            # OpenCode understands --file for images/PDFs/video frames and handles model-specific vision support itself.
            for path in (attachments or [])[:4]:
                if path and Path(path).is_file():
                    args += ["--file", str(path)]
        # The message is delivered over stdin (see run_configured_command(..., stdin_prompt=True)):
        # OpenCode reads the prompt from piped stdin when no positional message is passed, which
        # avoids the Windows 32k command-line limit for long briefs.
        return args
    if kind == "claude-code":
        return [executable, "-p", "{prompt}"]
    if kind == "codex":
        return [executable, "exec", "{prompt}"]
    return []


def build_quick_invocation(provider: dict[str, Any], *, model: str = "", server_url: str = "") -> list[str]:
    """Tool-less archived OpenCode invocation for the fast-lane quick answer."""
    if str(provider.get("kind") or "") != "opencode":
        return []
    executable = resolve_executable(provider)
    if not executable:
        return []
    if server_url:
        args = [executable, "--server", server_url, "run", "--format", "json"]
    else:
        args = [executable, "--standalone", "run", "--format", "json"]
    args += ["--agent", QUICK_AGENT_ID, "--archived"]
    chosen_model = (model or str((provider.get("config") or {}).get("default_model") or "")).strip()
    if chosen_model:
        args += ["--model", chosen_model]
    return args


STREAM_EVENT_TYPES = {"step_start", "step_finish", "tool_use", "text"}


def _error_text(value: Any) -> str:
    if isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False)
    else:
        text = str(value or "")
    return re.sub(r"\s+", " ", text).strip()[:400]


def _json_objects(raw: str) -> list[dict[str, Any]]:
    """Decode every complete JSON object in a stream, tolerating a cut-off tail."""
    decoder = json.JSONDecoder()
    objects: list[dict[str, Any]] = []
    index = 0
    length = len(raw)
    while index < length:
        start = raw.find("{", index)
        if start < 0:
            break
        try:
            obj, end = decoder.raw_decode(raw, start)
        except json.JSONDecodeError:
            index = start + 1
            continue
        if isinstance(obj, dict):
            objects.append(obj)
        index = max(end, start + 1)
    return objects


def _join_opencode_text_parts(parts: list[tuple[str, str]]) -> str:
    """Join OpenCode text parts as readable blocks instead of gluing sentences.

    OpenCode JSON streams can emit one ``text`` event per completed part. Events
    carrying the same part id may be cumulative snapshots or deltas, so those are
    merged; distinct parts are separated by a blank line to preserve paragraphs.
    """
    blocks: list[list[str]] = []
    for part_id, chunk in parts:
        if not isinstance(chunk, str) or not chunk:
            continue
        if blocks and part_id and part_id == blocks[-1][0]:
            previous = blocks[-1][1]
            if chunk.startswith(previous):
                blocks[-1][1] = chunk
            elif previous.endswith(chunk):
                continue
            else:
                blocks[-1][1] = previous + chunk
        else:
            blocks.append([part_id, chunk])
    cleaned = [str(text or "").strip() for _, text in blocks if str(text or "").strip()]
    return "\n\n".join(cleaned).strip()


def _extract_opencode_stream(raw: str) -> dict[str, Any]:
    """Extract assistant text, session id and tool failures from OpenCode events."""
    info: dict[str, Any] = {
        "is_stream": False,
        "has_text": False,
        "text": "",
        "session_id": "",
        "errors": [],
        "tools": [],
        "tool_errors": [],
        "event_count": 0,
        "usage": {},
        "cache_hit_tokens": 0,
        "cache_write_tokens": 0,
        "cost": 0.0,
    }
    stripped = raw.lstrip()
    if not stripped.startswith("{"):
        return info
    objects = _json_objects(stripped)
    events = [obj for obj in objects if str(obj.get("type") or "") in STREAM_EVENT_TYPES and ("part" in obj or "sessionID" in obj)]
    if not events:
        return info
    info["is_stream"] = True
    text_parts: list[tuple[str, str]] = []
    for event in events:
        info["event_count"] += 1
        event_type = str(event.get("type") or "")
        if event.get("sessionID"):
            info["session_id"] = str(event["sessionID"])
        part = event.get("part") if isinstance(event.get("part"), dict) else {}
        if event_type == "text":
            chunk = part.get("text") if part.get("text") is not None else event.get("text")
            if isinstance(chunk, str) and chunk:
                info["has_text"] = True
                part_id = str(part.get("id") or part.get("partID") or part.get("partId") or event.get("partID") or "")
                text_parts.append((part_id, chunk))
        elif event_type == "tool_use":
            tool = str(part.get("tool") or event.get("tool") or "tool")
            if tool not in info["tools"]:
                info["tools"].append(tool)
            state = part.get("state") if isinstance(part.get("state"), dict) else {}
            if str(state.get("status") or "") == "error":
                detail = state.get("error") or state.get("output") or state.get("message") or ""
                if detail:
                    info["tool_errors"].append(f"{tool}: {_error_text(detail)}")
        elif event_type == "step_finish":
            err = part.get("error") or event.get("error")
            if err:
                info["errors"].append(_error_text(err))
            tokens = part.get("tokens") if isinstance(part.get("tokens"), dict) else (event.get("tokens") if isinstance(event.get("tokens"), dict) else {})
            if tokens:
                # OpenCode reports non-cached input separately from cache read/write (Anthropic-style
                # token accounting). The total prompt size is input + cache.read + cache.write; cache
                # read is what the provider served from its prompt cache.
                cache = tokens.get("cache") if isinstance(tokens.get("cache"), dict) else {}
                cache_read = int(cache.get("read") or 0)
                cache_write = int(cache.get("write") or 0)
                prompt_tokens = int(tokens.get("input") or 0) + cache_read + cache_write
                completion_tokens = int(tokens.get("output") or 0) + int(tokens.get("reasoning") or 0)
                usage = info["usage"] if isinstance(info.get("usage"), dict) else {}
                usage["prompt_tokens"] = int(usage.get("prompt_tokens") or 0) + prompt_tokens
                usage["completion_tokens"] = int(usage.get("completion_tokens") or 0) + completion_tokens
                info["usage"] = usage
                info["cache_hit_tokens"] = int(info.get("cache_hit_tokens") or 0) + cache_read
                info["cache_write_tokens"] = int(info.get("cache_write_tokens") or 0) + cache_write
            cost_value = part.get("cost") if part.get("cost") is not None else event.get("cost")
            if cost_value is not None:
                try:
                    info["cost"] = round(float(info.get("cost") or 0.0) + float(cost_value), 8)
                except (TypeError, ValueError):
                    pass
        elif event_type == "error":
            err = event.get("error") or event.get("message") or part.get("error")
            if err:
                info["errors"].append(_error_text(err))
    info["text"] = _join_opencode_text_parts(text_parts)
    return info


def looks_like_opencode_stream(raw: str) -> bool:
    return bool(_extract_opencode_stream(ANSI_RE.sub("", raw or "").strip()).get("is_stream"))


def sanitize_message_content(content: str) -> str:
    """Never show raw OpenCode JSON events in chat.

    Older runs could persist a truncated event stream as the assistant message.
    Show the extracted final text when available, otherwise a short retry note.
    """
    raw = ANSI_RE.sub("", content or "").strip()
    info = _extract_opencode_stream(raw)
    if not info.get("is_stream"):
        return content
    if info.get("text"):
        return str(info["text"])
    detail = "; ".join([*(info.get("errors") or []), *(info.get("tool_errors") or [])])[:400]
    message = "پاسخ کامل از OpenCode دریافت نشد و خروجی خام ابزار نمایش داده نمی‌شود."
    if detail:
        message += f"\nعلت: {detail}"
    message += "\nلطفاً پیام را دوباره بفرستید."
    return message


def _parse_output(output: str) -> tuple[str, str, str]:
    """Parse either an OpenCode JSON event stream or plain/JSON output.

    Returns (text, session_id, error_message).
    """
    raw = ANSI_RE.sub("", output or "").strip()
    if not raw:
        return "", "", ""
    info = _extract_opencode_stream(raw)
    session_id = str(info.get("session_id") or "")
    if info.get("is_stream"):
        if info.get("text"):
            return str(info["text"]), session_id, "; ".join(info.get("errors") or [])[:600]
        errors = [*(info.get("errors") or []), *(info.get("tool_errors") or [])]
        if errors:
            return "", session_id, "; ".join(errors)[:600]
        return "", session_id, "OpenCode returned no final text answer."
    # Single JSON object payloads from custom commands.
    if raw.startswith("{") and raw.endswith("}"):
        try:
            payload = json.loads(raw)
            if isinstance(payload, dict):
                text = payload.get("text") or payload.get("output")
                if isinstance(text, str) and text.strip():
                    return text, str(payload.get("session_id") or payload.get("sessionID") or ""), ""
        except json.JSONDecodeError:
            pass
    return raw, session_id, ""


def event_lines_look_like_stream(raw: str) -> bool:
    return looks_like_opencode_stream(raw)


def _is_transient_failure(exit_code: int | None, text: str) -> bool:
    if exit_code is None:
        return True
    return bool(TRANSIENT_CLI_RE.search(text or ""))


def _positive_seconds(value: Any, default: float) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return float(default)
    return parsed if parsed > 0 else float(default)


def _warm_server_allowed() -> bool:
    if os.environ.get("STUDIO_OPENCODE_WARM", "1").strip().lower() in {"0", "false", "no", "off"}:
        return False
    if os.environ.get("STUDIO_OPENCODE_WARM_FORCE", "").strip() == "1":
        return True
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    return True


def _server_config_content() -> str:
    raw = os.environ.get("OPENCODE_CONFIG_CONTENT", "").strip()
    config: dict[str, Any] = {}
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                config = parsed
        except Exception:
            config = {}
    config = _merge_mcp_servers(config, None)
    config["update"] = "disable"
    config["share"] = "disabled"
    agents = dict(config.get("agents") or {}) if isinstance(config.get("agents"), dict) else {}
    deny_all = [{"action": "*", "resource": "*", "effect": "deny"}]
    agents[CONSULTANT_AGENT_ID] = {"mode": "primary", "description": "Isolated silent consultant for NeuroForge Studio. Never uses tools.", "system": CONSULTANT_AGENT_SYSTEM, "permissions": deny_all}
    agents[QUICK_AGENT_ID] = {"mode": "primary", "description": "Fast tool-less answer helper for NeuroForge Studio.", "system": QUICK_AGENT_SYSTEM, "permissions": deny_all}
    config["agents"] = agents
    return json.dumps(config, ensure_ascii=False)


def _clean_server_extra_env(env_extra: dict[str, str] | None) -> dict[str, str]:
    cleaned: dict[str, str] = {}
    for key, value in (env_extra or {}).items():
        name = str(key)
        upper = name.upper()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            continue
        if upper in {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP", "TMPDIR", "PYTHONPATH", "PYTHONHOME"} or upper.startswith(("OPENCODE_", "STUDIO_", "NEUROFORGE_")):
            continue
        cleaned[name] = str(value)
    return cleaned


_WARM_STATE_FILE = Path(tempfile.gettempdir()) / "neuroforge-studio-opencode-server.json"


def _opencode_auth_headers(server: dict[str, Any] | None) -> dict[str, str]:
    password = str((server or {}).get("password") or "")
    if not password:
        return {}
    token = base64.b64encode(f"opencode:{password}".encode()).decode("ascii")
    return {"Authorization": f"Basic {token}", "Accept": "application/json"}


def _server_base_url(server: dict[str, Any] | None) -> str:
    if isinstance(server, str):
        return server.rstrip("/")
    return str((server or {}).get("url") or "").rstrip("/")


def interrupt_opencode_session(server: dict[str, Any] | None, session_id: str) -> bool:
    """Stop one session's agent loop inside the Studio-owned OpenCode server.

    Killing the ``opencode run`` client is not enough: the session loop lives in the server process and keeps
    calling the model and running tools (shell, edits, long-running apps, ...) after the client is gone. Cancel and timeout
    must interrupt the session itself so a stopped run is really stopped.
    """
    base = _server_base_url(server)
    sid = str(session_id or "").strip()
    if not base or not sid:
        return False
    try:
        request = urllib.request.Request(
            f"{base}/api/session/{urllib.parse.quote(sid, safe='')}/interrupt",
            data=b"{}",
            headers={"Content-Type": "application/json", **_opencode_auth_headers(server)},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=6) as response:
            return 200 <= int(getattr(response, "status", 0) or 0) < 300
    except Exception:
        return False


def active_opencode_sessions(server: dict[str, Any] | None) -> list[str]:
    """Session ids whose agent loop is running right now in the Studio-owned OpenCode server."""
    base = _server_base_url(server)
    if not base:
        return []
    try:
        request = urllib.request.Request(f"{base}/api/session/active", headers=_opencode_auth_headers(server), method="GET")
        with urllib.request.urlopen(request, timeout=4) as response:
            payload = json.loads(response.read().decode("utf-8", errors="replace") or "[]")
    except Exception:
        return []
    if isinstance(payload, dict):
        items = payload.get("data") or payload.get("sessions") or payload.get("items") or []
    else:
        items = payload
    if not isinstance(items, list):
        return []
    result: list[str] = []
    for item in items:
        if isinstance(item, str) and item:
            result.append(item)
        elif isinstance(item, dict):
            sid = item.get("id") or item.get("sessionID") or item.get("session_id")
            if isinstance(sid, str) and sid:
                result.append(sid)
    return result


def _interrupt_all_sessions(server: dict[str, Any] | None) -> None:
    for sid in active_opencode_sessions(server):
        interrupt_opencode_session(server, sid)


def _write_warm_state_file(pid: int, port: int) -> None:
    try:
        _WARM_STATE_FILE.write_text(json.dumps({"pid": int(pid), "port": int(port), "started_at": time.time()}), encoding="utf-8")
    except Exception:
        pass


def _clear_warm_state_file() -> None:
    try:
        _WARM_STATE_FILE.unlink()
    except Exception:
        pass


def _process_image_name(pid: int) -> str:
    if os.name != "nt":
        return ""
    try:
        completed = subprocess.run(["tasklist", "/FI", f"PID eq {int(pid)}", "/FO", "CSV", "/NH"], capture_output=True, timeout=6)
        output = (completed.stdout or b"").decode("utf-8", errors="replace").strip()
    except Exception:
        return ""
    first = output.splitlines()[0] if output else ""
    if '"' in first:
        return first.split('"')[1].lower()
    return ""


def reap_stale_opencode_server() -> bool:
    """Kill a Studio-owned OpenCode server left behind by a previous backend that died without cleanup."""
    try:
        data = json.loads(_WARM_STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return False
    try:
        pid = int(data.get("pid") or 0)
    except Exception:
        pid = 0
    if pid <= 0:
        _clear_warm_state_file()
        return False
    image = _process_image_name(pid)
    killed = False
    if image.startswith("opencode") and pid != os.getpid():
        if os.name == "nt":
            try:
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=10)
                killed = True
            except Exception:
                pass
        else:
            try:
                os.kill(pid, 15)
                killed = True
            except Exception:
                pass
    _clear_warm_state_file()
    return killed


def _stop_warm_server_locked() -> None:
    global _WARM_SERVER
    state = _WARM_SERVER
    _WARM_SERVER = None
    if state:
        # Stop the agent loops first: killing only the server process can leave its PTY children running.
        _interrupt_all_sessions(state)
        proc = state.get("proc")
        if proc is not None and proc.poll() is None:
            _kill_process_tree(proc)
        log_handle = state.get("log")
        if log_handle is not None:
            try:
                log_handle.close()
            except Exception:
                pass
    _clear_warm_state_file()


def reset_opencode_server() -> None:
    with _WARM_LOCK:
        _stop_warm_server_locked()


shutdown_opencode_server = reset_opencode_server


def opencode_server_auth_env(server: dict[str, Any] | None) -> dict[str, str]:
    password = str((server or {}).get("password") or "")
    if not password:
        return {}
    return {"OPENCODE_PASSWORD": password, "OPENCODE_SERVER_PASSWORD": password}


def ensure_opencode_server(provider: dict[str, Any], *, cwd: str | None = None, env_extra: dict[str, str] | None = None) -> dict[str, Any] | None:
    """Start (or reuse) one warm Studio-owned OpenCode server.

    Cold-starting ``opencode --standalone`` for every agent, consultant and
    enhancer call repeats network/config boot each time (very slow behind a
    VPN). One warm server keeps `serve` resident; clients attach with
    ``--server`` in ~0.3s and share loaded providers/MCP/plugins.
    """
    global _WARM_SERVER, _WARM_ATEXIT_REGISTERED
    if str(provider.get("kind") or "") != "opencode":
        return None
    executable = resolve_executable(provider)
    if not executable or not Path(executable).exists():
        return None
    extra_env = _clean_server_extra_env(env_extra)
    fingerprint = json.dumps({"exe": executable, "env": {key: extra_env[key] for key in sorted(extra_env)}}, sort_keys=True)
    with _WARM_LOCK:
        state = _WARM_SERVER
        if state and state.get("proc") is not None and state["proc"].poll() is None and state.get("fingerprint") == fingerprint:
            return state
        if state:
            _stop_warm_server_locked()
        else:
            reap_stale_opencode_server()
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = int(sock.getsockname()[1])
        sock.close()
        password = secrets.token_urlsafe(18)
        env = os.environ.copy()
        env.pop("OPENCODE_CONFIG", None)
        env.pop("OPENCODE_CONFIG_DIR", None)
        env.update(opencode_fast_env())
        env["OPENCODE_CONFIG_CONTENT"] = _server_config_content()
        env["OPENCODE_PASSWORD"] = password
        env["OPENCODE_SERVER_PASSWORD"] = password
        env.update(extra_env)
        run_cwd = Path(cwd) if cwd and Path(cwd).is_dir() else Path(tempfile.gettempdir())
        log_path = Path(tempfile.gettempdir()) / "neuroforge-studio-opencode-server.log"
        try:
            log_handle = log_path.open("wb")
        except Exception:
            log_handle = None
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        try:
            proc = subprocess.Popen(
                [executable, "serve", "--hostname", "127.0.0.1", "--port", str(port)],
                cwd=str(run_cwd),
                env=env,
                stdout=log_handle or subprocess.DEVNULL,
                stderr=subprocess.STDOUT,
                creationflags=creationflags,
            )
        except Exception:
            if log_handle is not None:
                log_handle.close()
            return None
        url = f"http://127.0.0.1:{port}"
        ready = False
        deadline = time.time() + 18.0
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            try:
                urllib.request.urlopen(f"{url}/", timeout=0.5)
                ready = True
                break
            except urllib.error.HTTPError:
                ready = True
                break
            except Exception:
                time.sleep(0.15)
        if not ready:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            if log_handle is not None:
                try:
                    log_handle.close()
                except Exception:
                    pass
            return None
        _WARM_SERVER = {"proc": proc, "url": url, "port": port, "password": password, "executable": executable, "fingerprint": fingerprint, "log": log_handle, "started_at": time.time()}
        _write_warm_state_file(proc.pid, port)
        if not _WARM_ATEXIT_REGISTERED:
            _WARM_ATEXIT_REGISTERED = True
            try:
                atexit.register(reset_opencode_server)
            except Exception:
                pass
        return _WARM_SERVER


def quick_chat(*, provider: dict[str, Any], model: str, prompt: str, timeout: int = 12) -> dict[str, Any]:
    """Answer one simple question with a tool-less archived OpenCode run."""
    if str(provider.get("kind") or "") != "opencode":
        return {"ok": False, "text": "", "error": "quick_chat is only available for OpenCode CLI providers.", "latency_ms": 0, "usage": {}}
    server = ensure_opencode_server(provider) if _warm_server_allowed() else None
    if server:
        command = build_quick_invocation(provider, model=model, server_url=str(server["url"]))
        env_overrides = {**opencode_fast_env(), **opencode_server_auth_env(server)}
        cwd = tempfile.gettempdir()
    else:
        cwd, sandbox_env = _consultant_sandbox()
        env_overrides = {**opencode_fast_env(), **sandbox_env}
        command = build_quick_invocation(provider, model=model)
    if not command:
        return {"ok": False, "text": "", "error": "OpenCode CLI is not installed or no executable was found.", "latency_ms": 0, "usage": {}}
    result = run_configured_command(command, prompt, cwd=cwd, timeout=timeout, env_overrides=env_overrides, stdin_prompt=True)
    output = str(result.get("output") or "")
    text, session_id, parse_error = _parse_output(output)
    raw = ANSI_RE.sub("", output).strip()
    info = _extract_opencode_stream(raw)
    stream_failed = bool(info.get("is_stream")) and not text
    ok = bool(result.get("ok")) and bool(text) and not stream_failed
    error = ""
    if not ok:
        error = str(result.get("error") or parse_error or ("no final text" if stream_failed else "no output"))[:300]
    return {"ok": ok, "text": text[:4000].strip(), "error": error, "latency_ms": result.get("duration_ms"), "usage": info.get("usage") if isinstance(info.get("usage"), dict) else {}, "session_id": session_id, "model": model}



def respond(
    *,
    agent: dict[str, Any],
    provider: dict[str, Any],
    prompt: str,
    project_path: str | None,
    session_id: str = "",
    attachments: list[str] | None = None,
    progress: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: Any = None,
    max_runtime_seconds: float | None = None,
    idle_timeout_seconds: float | None = None,
    env_extra: dict[str, str] | None = None,
) -> AdapterReply:
    agent_config = agent.get("config") or {}
    provider_config = provider.get("config") or {}
    detection = detect(provider)
    explicit = _explicit_command(agent_config) or _explicit_command(provider_config)
    is_opencode = str(provider.get("kind") or "") == "opencode"
    timeout = _positive_seconds(provider_config.get("timeout_seconds"), 300)
    mcp_env: dict[str, str] = {} if explicit else (neuroforge_mcp_overrides(provider, project_path) if is_opencode else {})
    env_overrides: dict[str, str] = {}
    warm_server: dict[str, Any] | None = None
    server_url = ""
    if is_opencode and not explicit:
        env_overrides.update(opencode_fast_env())
        if _warm_server_allowed():
            warm_server = ensure_opencode_server(provider, cwd=project_path, env_extra=env_extra)
            if warm_server:
                server_url = str(warm_server.get("url") or "")
                env_overrides.update(opencode_server_auth_env(warm_server))
        if not server_url:
            env_overrides.update(mcp_env)
    if env_extra:
        for key, value in env_extra.items():
            name = str(key)
            if name not in env_overrides:
                env_overrides[name] = str(value)
    command = explicit or build_invocation(provider, model=str(agent.get("model") or ""), session_id=session_id, attachments=attachments, server_url=server_url)
    if not command:
        executable = detection.get("executable") or provider_config.get("executable") or provider.get("kind")
        status = "installed" if detection.get("available") else "not_installed"
        return AdapterReply(
            text=(
                f"External CLI `{provider.get('kind')}` is {status.replace('_', ' ')}"
                + (f" ({detection.get('version')})" if detection.get("version") else "")
                + ". Studio could not resolve an executable on PATH or in the standard install locations. "
                "Install the CLI (or set its path in the provider settings) and test the connection again."
            ),
            ok=False,
            action="external-cli",
            evidence={"status": "not_executed", "reason": "not_installed" if not detection.get("available") else "command_not_configured", "detection": detection, "executable": executable, "retryable": False},
        )
    # CLI engines work best from the project folder; fall back to a safe temp cwd.
    captured_session = {"id": str(session_id or "")}

    def _observe(event: dict[str, Any]) -> None:
        if not captured_session["id"]:
            sid = event.get("sessionID") or event.get("sessionId") or event.get("session_id")
            if isinstance(sid, str) and sid:
                captured_session["id"] = sid
        if progress is not None:
            progress(event)

    if progress is not None and str(provider.get("kind") or "") == "opencode" and not explicit:
        idle_raw = idle_timeout_seconds if idle_timeout_seconds is not None else provider_config.get("idle_timeout_seconds")
        idle_timeout = _positive_seconds(idle_raw, timeout)
        overall_raw = max_runtime_seconds if max_runtime_seconds is not None else provider_config.get("max_runtime_seconds")
        overall_timeout = _positive_seconds(overall_raw, max(idle_timeout * 4, 1200.0)) if overall_raw not in (None, "") else max(idle_timeout * 4, 1200.0)
        idle_timeout = max(1.0, min(idle_timeout, overall_timeout))
        result = run_configured_command(
            command,
            prompt,
            cwd=project_path,
            timeout=overall_timeout,
            idle_timeout=idle_timeout,
            on_event=_observe,
            cancel_event=cancel_event,
            env_overrides=env_overrides or None,
            stdin_prompt=is_opencode and not explicit,
        )
    else:
        result = run_configured_command(
            command,
            prompt,
            cwd=project_path,
            timeout=timeout,
            on_event=_observe,
            cancel_event=cancel_event,
            env_overrides=env_overrides or None,
            stdin_prompt=is_opencode and not explicit,
        )
    # A cancelled or timed-out client is not enough for OpenCode: the agent loop lives in the warm server and keeps
    # calling the model and running tools after the client is gone. Interrupt the session itself so "stopped in
    # Studio" also means stopped in OpenCode (and for every other CLI engine the process-tree kill above is final).
    if warm_server is not None and not result.get("ok") and captured_session["id"]:
        interrupt_opencode_session(warm_server, str(captured_session["id"]))
    output = result.get("output") or ""
    text, new_session, parse_error = _parse_output(output)
    raw_output = ANSI_RE.sub("", output).strip()
    stream_info = _extract_opencode_stream(raw_output) if raw_output.startswith("{") else {}
    subagents: list[dict[str, Any]] = []
    if output.startswith("{") and output.endswith("}") and detection.get("subagent_visibility") in {"full", "partial"}:
        try:
            payload = json.loads(output)
            if isinstance(payload, dict):
                subagents = parse_subagent_report(payload.get("subagents"))
        except Exception:
            pass
    ok = bool(result.get("ok"))
    cancelled = bool(result.get("cancelled"))
    command_error = str(result.get("error") or "").strip()
    stream_failed = bool(stream_info.get("is_stream")) and not text
    if cancelled:
        ok = False
    if stream_failed:
        ok = False
        parse_generic = not parse_error or "no final text answer" in parse_error.lower()
        if cancelled:
            detail = "Cancelled by user"
        elif parse_error and not parse_generic:
            detail = parse_error
        else:
            detail = command_error or "No final text answer was returned."
        text = "OpenCode could not complete the request. " + detail
    elif ok and not text and parse_error:
        ok = False
        text = parse_error
    if not text:
        if bool(stream_info.get("is_stream")):
            text = "OpenCode could not complete the request. " + (command_error or parse_error or "No final text answer was returned.")
        else:
            text = command_error or parse_error or raw_output or "External command produced no output."
    failure_text = " ".join(part for part in (command_error, output, parse_error) if part)
    retryable = (not ok) and bool(result.get("exit_code") is not None or "timed out" in failure_text.lower()) and _is_transient_failure(result.get("exit_code"), failure_text)
    if result.get("exit_code") is None and "Could not start command" in (result.get("error") or ""):
        retryable = False
    evidence = {
        "status": "executed" if ok else "failed",
        "exit_code": result.get("exit_code"),
        "duration_ms": result.get("duration_ms"),
        "executable": detection.get("executable") or (command[0] if command else ""),
        "model": str(agent.get("model") or provider_config.get("default_model") or ""),
        "session_id": new_session or session_id,
        "retryable": retryable,
        "auto_command": not bool(explicit),
        "cancelled": cancelled,
        "error": command_error[:400],
        "timed_out": "timed out" in failure_text.lower(),
        "stream_events": int(stream_info.get("event_count") or 0),
        "vision_files_attached": len([path for path in (attachments or [])[:4] if path and Path(path).is_file()]) if not explicit else 0,
        "warm_server": bool(server_url),
        # Real token accounting from OpenCode step_finish events (None/{} when the CLI did not report it;
        # the store then labels its fallback as an estimate instead of presenting it as measured usage).
        "usage": stream_info.get("usage") if isinstance(stream_info.get("usage"), dict) else {},
        "cache_hit_tokens": int(stream_info.get("cache_hit_tokens") or 0),
        "cache_write_tokens": int(stream_info.get("cache_write_tokens") or 0),
        "cost": float(stream_info.get("cost") or 0.0),
    }
    return AdapterReply(
        text=text[:20000],
        ok=ok,
        action="external-cli",
        evidence=evidence,
        subagents=subagents,
    )


def _consultant_sandbox() -> tuple[str, dict[str, str]]:
    """Empty config dir + neutral cwd + inline deny-all-tools agents for OpenCode.

    Keeps the user's global/project AGENTS.md, MCP servers, plugins and skills out
    of silent consultant/quick runs so the model only does the short review/answer,
    while OpenCode's auth data directory still provides the selected model.
    """
    root = Path(tempfile.gettempdir()) / "neuroforge-consultant"
    config_dir = root / "config"
    cwd_dir = root / "cwd"
    config_dir.mkdir(parents=True, exist_ok=True)
    cwd_dir.mkdir(parents=True, exist_ok=True)
    deny_all = [{"action": "*", "resource": "*", "effect": "deny"}]
    inline = {
        "policies": [
            {"action": "plugin.use", "resource": "*", "effect": "deny"},
            {"action": "mcp.use", "resource": "*", "effect": "deny"},
            {"action": "skill.use", "resource": "*", "effect": "deny"},
            {"action": "tool.use", "resource": "*", "effect": "deny"},
        ],
        "agents": {
            CONSULTANT_AGENT_ID: {
                "mode": "primary",
                "description": "Isolated silent consultant for NeuroForge Studio. Never uses tools.",
                "system": CONSULTANT_AGENT_SYSTEM,
                "permissions": deny_all,
            },
            QUICK_AGENT_ID: {
                "mode": "primary",
                "description": "Fast tool-less answer helper for NeuroForge Studio. Never uses tools.",
                "system": QUICK_AGENT_SYSTEM,
                "permissions": deny_all,
            },
        },
        "update": "disable",
        "share": "disabled",
    }
    overrides = {
        "OPENCODE_CONFIG_DIR": str(config_dir),
        "OPENCODE_CONFIG_CONTENT": json.dumps(inline, ensure_ascii=False),
        "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
        "OPENCODE_PURE": "1",
        **opencode_fast_env(),
    }
    return str(cwd_dir), overrides


def consultant_review(
    *,
    provider: dict[str, Any],
    model: str,
    prompt: str,
    timeout: int = 60,
) -> dict[str, Any]:
    """Run one private, tool-less OpenCode review for the hidden consultant.

    The session is archived, never resumed and never written to Studio chat.
    Usage/cost are taken from OpenCode's own step_finish events when present.
    """
    server: dict[str, Any] | None = None
    server_url = ""
    if _warm_server_allowed():
        server = ensure_opencode_server(provider)
        if server:
            server_url = str(server.get("url") or "")
    command = build_invocation(provider, model=model, consultant=True, server_url=server_url)
    if not command:
        return {
            "ok": False,
            "text": "",
            "error": "OpenCode CLI is not installed or no executable was found.",
            "latency_ms": 0,
            "usage": {},
            "cache_hit_tokens": 0,
            "cost": 0.0,
            "session_id": "",
        }
    if server_url and server:
        cwd_dir = tempfile.gettempdir()
        env_overrides = {**opencode_fast_env(), **opencode_server_auth_env(server)}
    else:
        cwd_dir, sandbox_env = _consultant_sandbox()
        env_overrides = {**opencode_fast_env(), **sandbox_env}
    result = run_configured_command(
        command,
        prompt,
        cwd=cwd_dir,
        timeout=timeout,
        env_overrides=env_overrides,
        stdin_prompt=str(provider.get("kind") or "") == "opencode",
    )
    output = str(result.get("output") or "")
    raw = ANSI_RE.sub("", output).strip()
    info = _extract_opencode_stream(raw)
    text, session_id, parse_error = _parse_output(output)
    stream_failed = bool(info.get("is_stream")) and not text
    ok = bool(result.get("ok")) and bool(text) and not stream_failed
    error = ""
    if not ok:
        raw_error = str(result.get("error") or "").strip()
        specific_parse = parse_error if parse_error and "no final text answer" not in parse_error.lower() else ""
        if raw_error and ("timed out" in raw_error.lower() or not specific_parse):
            chosen = raw_error
        elif specific_parse:
            chosen = specific_parse
        else:
            chosen = "OpenCode returned no final text answer." if stream_failed else "OpenCode consultant returned no usable response."
        error = str(chosen)[:400]
    usage = info.get("usage") if isinstance(info.get("usage"), dict) else {}
    return {
        "ok": ok,
        "text": text[:8000],
        "error": error,
        "latency_ms": result.get("duration_ms"),
        "usage": usage,
        "cache_hit_tokens": int(info.get("cache_hit_tokens") or 0),
        "cost": float(info.get("cost") or 0.0),
        "session_id": session_id,
        "exit_code": result.get("exit_code"),
    }
