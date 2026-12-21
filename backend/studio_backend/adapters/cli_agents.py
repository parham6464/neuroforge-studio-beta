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


def build_invocation(provider: dict[str, Any], *, model: str = "", session_id: str = "", attachments: list[str] | None = None) -> list[str]:
    """Compose the invocation for a CLI without any manual command input."""
    kind = str(provider.get("kind") or "")
    executable = resolve_executable(provider)
    if not executable:
        return []
    chosen_model = (model or str((provider.get("config") or {}).get("default_model") or "")).strip()
    if kind == "opencode":
        args = [executable, "--standalone", "run", "--format", "json"]
        if session_id:
            args += ["--session", session_id]
        if chosen_model:
            args += ["--model", chosen_model]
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


def _parse_output(output: str) -> tuple[str, str, str]:
    """Parse either an OpenCode JSON event stream or plain/JSON output.

    Returns (text, session_id, error_message).
    """
    raw = ANSI_RE.sub("", output or "").strip()
    if not raw:
        return "", "", ""
    session_id = ""
    text_parts: list[str] = []
    errors: list[str] = []
    json_events = 0
    for line in raw.splitlines():
        candidate = line.strip()
        if not candidate.startswith("{"):
            continue
        try:
            event = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        json_events += 1
        if event.get("sessionID"):
            session_id = str(event["sessionID"])
        event_type = str(event.get("type") or "")
        part = event.get("part") if isinstance(event.get("part"), dict) else {}
        if event_type == "text" and part.get("text"):
            text_parts.append(str(part["text"]))
        elif event_type == "error":
            err = event.get("error") or event.get("message") or part.get("error") or "model error"
            errors.append(json.dumps(err, ensure_ascii=False) if isinstance(err, (dict, list)) else str(err))
        elif event_type == "step_finish" and isinstance(event.get("error"), (dict, str)):
            errors.append(str(event.get("error")))
    if json_events and event_lines_look_like_stream(raw):
        return "".join(text_parts).strip(), session_id, "; ".join(errors)[:600]
    # Single JSON object payloads from custom commands.
    if raw.startswith("{") and raw.endswith("}"):
        try:
            payload = json.loads(raw)
            if isinstance(payload, dict):
                text = str(payload.get("text") or payload.get("output") or "")
                if text:
                    return text, str(payload.get("session_id") or payload.get("sessionID") or ""), ""
        except json.JSONDecodeError:
            pass
    return raw, session_id, "; ".join(errors)[:600]


def event_lines_look_like_stream(raw: str) -> bool:
    first = raw.lstrip().splitlines()[0].strip() if raw.strip() else ""
    return first.startswith("{") and '"type"' in first and ('"part"' in raw or '"sessionID"' in raw)


def _is_transient_failure(exit_code: int | None, text: str) -> bool:
    if exit_code is None:
        return True
    return bool(TRANSIENT_CLI_RE.search(text or ""))


def respond(
    *,
    agent: dict[str, Any],
    provider: dict[str, Any],
    prompt: str,
    project_path: str | None,
    session_id: str = "",
    attachments: list[str] | None = None,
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
    timeout = int(provider_config.get("timeout_seconds") or 300)
    # CLI engines work best from the project folder; fall back to a safe temp cwd.
    result = run_configured_command(command, prompt, cwd=project_path, timeout=timeout)
    output = result.get("output") or ""
    text, new_session, parse_error = _parse_output(output)
    subagents: list[dict[str, Any]] = []
    if output.startswith("{") and output.endswith("}") and detection.get("subagent_visibility") in {"full", "partial"}:
        try:
            payload = json.loads(output)
            if isinstance(payload, dict):
                subagents = parse_subagent_report(payload.get("subagents"))
        except Exception:
            pass
    ok = bool(result.get("ok"))
    if ok and not text and parse_error:
        ok = False
        text = parse_error
    if not text:
        text = result.get("error") or parse_error or (ANSI_RE.sub("", output).strip()) or "External command produced no output."
    failure_text = " ".join(part for part in (result.get("error") or "", output, parse_error) if part)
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
        "vision_files_attached": len([path for path in (attachments or [])[:4] if path and Path(path).is_file()]) if not explicit else 0,
    }
    return AdapterReply(
        text=text[:20000],
        ok=ok,
        action="external-cli",
        evidence=evidence,
        subagents=subagents,
    )
