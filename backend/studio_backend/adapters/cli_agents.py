"""Adapters for external coding-agent CLIs: OpenCode, Claude Code and Codex.

Studio never invents a running session. If the CLI is not installed or no
command is configured, the adapter reports that honestly and returns a clear
setup message. When a command is configured, the prompt is passed without a
shell and its real stdout/stderr becomes the agent report.
"""

from __future__ import annotations

import shlex
from typing import Any

from .base import AdapterReply, detect_executable, parse_subagent_report, run_configured_command


def detect(provider: dict[str, Any]) -> dict[str, Any]:
    config = provider.get("config") or {}
    name = str(config.get("executable") or provider.get("kind") or "")
    detection = detect_executable(name)
    visibility = config.get("subagent_visibility")
    if visibility not in {"full", "partial", "unavailable"}:
        visibility = "unavailable"
    return {
        **detection,
        "subagent_visibility": visibility,
        "command_configured": bool(config.get("command")),
    }


def _command_from(config: dict[str, Any]) -> list[str]:
    command = config.get("command")
    if isinstance(command, str):
        return shlex.split(command, posix=False)
    if isinstance(command, list):
        return [str(item) for item in command]
    return []


def respond(*, agent: dict[str, Any], provider: dict[str, Any], prompt: str, project_path: str | None) -> AdapterReply:
    agent_config = agent.get("config") or {}
    provider_config = provider.get("config") or {}
    command = _command_from(agent_config) or _command_from(provider_config)
    detection = detect(provider)
    if not command:
        executable = detection.get("executable") or provider_config.get("executable") or provider.get("kind")
        status = "installed" if detection.get("available") else "not_installed"
        return AdapterReply(
            text=(
                f"External engine `{provider.get('kind')}` is {status.replace('_', ' ')}"
                + (f" ({detection.get('version')})" if detection.get("version") else "")
                + ". No execution command is configured for this agent, so nothing was run. "
                "Configure a command in the agent settings to dispatch work to it; Studio will not fake an external session."
            ),
            ok=False,
            action="external-cli",
            evidence={"status": "not_executed", "reason": "command_not_configured", "detection": detection, "executable": executable},
        )
    result = run_configured_command(command, prompt, cwd=project_path, timeout=int(provider_config.get("timeout_seconds") or 120))
    output = result.get("output") or ""
    subagents: list[dict[str, Any]] = []
    text = output
    if output.startswith("{") and output.endswith("}"):
        try:
            import json

            payload = json.loads(output)
            if isinstance(payload, dict):
                text = str(payload.get("text") or payload.get("output") or output)
                subagents = parse_subagent_report(payload.get("subagents")) if detection.get("subagent_visibility") in {"full", "partial"} else []
        except Exception:
            pass
    if not text:
        text = result.get("error") or "External command produced no output."
    return AdapterReply(
        text=text,
        ok=bool(result.get("ok")),
        action="external-cli",
        evidence={
            "status": "executed" if result.get("ok") else "failed",
            "exit_code": result.get("exit_code"),
            "duration_ms": result.get("duration_ms"),
            "executable": detection.get("executable"),
        },
        subagents=subagents,
    )
