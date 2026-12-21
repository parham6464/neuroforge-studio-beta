"""Adapter contracts and process helpers for external CLI agents."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class AdapterReply:
    text: str
    ok: bool = True
    action: str = ""
    evidence: dict[str, Any] = field(default_factory=dict)
    subagents: list[dict[str, Any]] = field(default_factory=list)


def detect_executable(name: str) -> dict[str, Any]:
    path = shutil.which(name)
    if not path:
        return {"available": False, "executable": "", "version": "", "detail": f"'{name}' was not found on PATH."}
    version = ""
    try:
        completed = subprocess.run([path, "--version"], capture_output=True, timeout=8, env=os.environ.copy())
        version = (completed.stdout or completed.stderr).decode("utf-8", errors="replace").strip().splitlines()[0]
    except Exception as exc:
        version = f"version check failed: {type(exc).__name__}"
    return {"available": True, "executable": path, "version": version, "detail": "Executable found on PATH."}


def run_configured_command(command: list[str], prompt: str, *, cwd: str | None = None, timeout: int = 120) -> dict[str, Any]:
    """Run an explicitly user-configured agent command.

    The message is passed via STUDIO_AGENT_PROMPT env and appended as the last
    argument only when the command ends with {prompt}. This avoids shell
    interpolation and keeps behaviour predictable.
    """
    if not command:
        return {"ok": False, "output": "", "error": "No executable command is configured for this agent."}
    started = time.perf_counter()
    env = os.environ.copy()
    env["STUDIO_AGENT_PROMPT"] = prompt
    args = [str(part) for part in command]
    if "{prompt}" in args:
        args = [prompt if part == "{prompt}" else part for part in args]
    try:
        completed = subprocess.run(args, cwd=cwd, env=env, capture_output=True, timeout=timeout)
        output = (completed.stdout or completed.stderr).decode("utf-8", errors="replace").strip()
        return {
            "ok": completed.returncode == 0,
            "output": output[:20000],
            "exit_code": completed.returncode,
            "duration_ms": int((time.perf_counter() - started) * 1000),
            "error": "" if completed.returncode == 0 else f"Command exited with code {completed.returncode}",
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "output": "", "error": f"Command timed out after {timeout}s", "duration_ms": timeout * 1000}
    except OSError as exc:
        return {"ok": False, "output": "", "error": f"Could not start command: {type(exc).__name__}: {exc}"}


def parse_subagent_report(payload: Any) -> list[dict[str, Any]]:
    """Validate optional subagent lineage reported by an adapter."""
    if payload is None:
        return []
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            return []
    if not isinstance(payload, list):
        return []
    cleaned = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        cleaned.append(
            {
                "name": name[:120],
                "role": str(item.get("role") or "Subagent")[:60],
                "task": str(item.get("task") or "")[:500],
                "status": str(item.get("status") or "unknown")[:40],
                "visibility": item.get("visibility") if item.get("visibility") in {"full", "partial", "unavailable"} else "partial",
            }
        )
    return cleaned
