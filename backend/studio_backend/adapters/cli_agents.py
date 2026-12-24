"""Adapters for external coding-agent CLIs: OpenCode, Claude Code and Codex.

Studio never asks the user to hand-write an execution command. It resolves the
CLI, detects its models when the CLI supports model listing, and composes the
correct invocation itself. Explicit commands remain supported as a hidden
advanced override for tests and power users.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .base import AdapterReply, detect_executable, locate_executable, parse_subagent_report, run_configured_command

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
CLI_DEFAULTS = {"opencode": "opencode", "claude-code": "claude", "codex": "codex"}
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
        completed = subprocess.run([executable, "models"], capture_output=True, timeout=timeout, env=os.environ.copy())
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


def neuroforge_mcp_overrides(provider: dict[str, Any], project_path: str | None) -> dict[str, str]:
    """Attach the bundled NeuroForge MCP server to normal OpenCode agent runs.

    The engine is the same unmodified NeuroForge package serving the 14 MCP
    tools (plan, analyze, inspect, impact, verify, improve, repair, ...). The
    runner keeps the user's global OpenCode config/auth and only adds the MCP
    entry via OPENCODE_CONFIG_CONTENT; missing/invalid custom env configs are
    left untouched rather than overwritten.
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
    resolved_project = str(Path(project_path).resolve())
    if bool(getattr(sys, "frozen", False)):
        command = sys.executable
        args = ["mcp", "--project", resolved_project]
    else:
        command = sys.executable
        args = ["-m", "neuroforge", "mcp", "--project", resolved_project]
    mcp_servers = config.get("mcp") if isinstance(config.get("mcp"), dict) else {}
    mcp_servers = dict(mcp_servers)
    mcp_servers["neuroforge"] = {"type": "local", "command": command, "args": args, "enabled": True}
    config = {**config, "mcp": mcp_servers}
    return {"OPENCODE_CONFIG_CONTENT": json.dumps(config, ensure_ascii=False)}


def build_invocation(
    provider: dict[str, Any],
    *,
    model: str = "",
    session_id: str = "",
    attachments: list[str] | None = None,
    consultant: bool = False,
) -> list[str]:
    """Compose the invocation for a CLI without any manual command input.

    Silent consultant calls use OpenCode's read-only ``plan`` agent, archive
    their private session, never resume the user's chat session, and omit
    ``--auto`` so shell/edit permissions cannot be auto-approved.
    """
    kind = str(provider.get("kind") or "")
    executable = resolve_executable(provider)
    if not executable:
        return []
    chosen_model = (model or str((provider.get("config") or {}).get("default_model") or "")).strip()
    if kind == "opencode":
        args = [executable, "--standalone", "run", "--format", "json"]
        if consultant:
            args += ["--agent", "consultant-lite", "--archived"]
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
        args.append("{prompt}")
        return args
    if kind == "claude-code":
        return [executable, "-p", "{prompt}"]
    if kind == "codex":
        return [executable, "exec", "{prompt}"]
    return []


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
                prompt_tokens = int(tokens.get("input") or 0)
                completion_tokens = int(tokens.get("output") or 0) + int(tokens.get("reasoning") or 0)
                usage = info["usage"] if isinstance(info.get("usage"), dict) else {}
                usage["prompt_tokens"] = int(usage.get("prompt_tokens") or 0) + prompt_tokens
                usage["completion_tokens"] = int(usage.get("completion_tokens") or 0) + completion_tokens
                info["usage"] = usage
                cache = tokens.get("cache") if isinstance(tokens.get("cache"), dict) else {}
                info["cache_hit_tokens"] = int(info.get("cache_hit_tokens") or 0) + int(cache.get("read") or 0)
                info["cache_write_tokens"] = int(info.get("cache_write_tokens") or 0) + int(cache.get("write") or 0)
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
) -> AdapterReply:
    agent_config = agent.get("config") or {}
    provider_config = provider.get("config") or {}
    detection = detect(provider)
    explicit = _explicit_command(agent_config) or _explicit_command(provider_config)
    command = explicit or build_invocation(provider, model=str(agent.get("model") or ""), session_id=session_id, attachments=attachments)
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
    timeout = _positive_seconds(provider_config.get("timeout_seconds"), 300)
    mcp_env = neuroforge_mcp_overrides(provider, project_path) if not explicit else {}
    # CLI engines work best from the project folder; fall back to a safe temp cwd.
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
            on_event=progress,
            cancel_event=cancel_event,
            env_overrides=mcp_env or None,
        )
    else:
        result = run_configured_command(command, prompt, cwd=project_path, timeout=timeout, cancel_event=cancel_event, env_overrides=mcp_env or None)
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
    }
    return AdapterReply(
        text=text[:20000],
        ok=ok,
        action="external-cli",
        evidence=evidence,
        subagents=subagents,
    )


CONSULTANT_AGENT_ID = "consultant-lite"
CONSULTANT_AGENT_SYSTEM = (
    "You are a silent consultant for another AI agent. Never call tools, never read files, never run commands. "
    "Reply with at most 4 short bullet points (maximum 90 words): the key correctness risks, any missing fact or ambiguity, "
    "and one checkpoint the agent should verify. Do not solve the task yourself. "
    "If the direction is already sound, reply exactly: OK: proceed"
)


def _consultant_sandbox() -> tuple[str, dict[str, str]]:
    """Empty config dir + neutral cwd + inline deny-all-tools agent for OpenCode.

    Keeps the user's global/project AGENTS.md, MCP servers, plugins and skills out
    of silent consultant runs so the model only does the short review, while
    OpenCode's auth data directory still provides the selected model.
    """
    root = Path(tempfile.gettempdir()) / "neuroforge-consultant"
    config_dir = root / "config"
    cwd_dir = root / "cwd"
    config_dir.mkdir(parents=True, exist_ok=True)
    cwd_dir.mkdir(parents=True, exist_ok=True)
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
                "description": "Isolated silent consultant for NeuroForge Studio Beta. Never uses tools.",
                "system": CONSULTANT_AGENT_SYSTEM,
                "permissions": [{"action": "*", "resource": "*", "effect": "deny"}],
            }
        },
    }
    overrides = {
        "OPENCODE_CONFIG_DIR": str(config_dir),
        "OPENCODE_CONFIG_CONTENT": json.dumps(inline, ensure_ascii=False),
        "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
        "OPENCODE_DISABLE_CLAUDE_CODE": "1",
        "OPENCODE_DISABLE_AUTOUPDATE": "1",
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
    command = build_invocation(provider, model=model, consultant=True)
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
    cwd_dir, env_overrides = _consultant_sandbox()
    result = run_configured_command(command, prompt, cwd=cwd_dir, timeout=timeout, env_overrides=env_overrides)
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
