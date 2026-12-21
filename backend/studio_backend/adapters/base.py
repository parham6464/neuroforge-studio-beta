"""Adapter contracts and process helpers for external CLI agents."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class AdapterReply:
    text: str
    ok: bool = True
    action: str = ""
    evidence: dict[str, Any] = field(default_factory=dict)
    subagents: list[dict[str, Any]] = field(default_factory=list)


def locate_executable(name: str) -> str:
    """Resolve an executable from an absolute/relative path or PATH."""
    if not name:
        return ""
    expanded = os.path.expandvars(os.path.expanduser(str(name).strip().strip('"')))
    if os.path.isabs(expanded) or os.sep in expanded or (os.altsep and os.altsep in expanded):
        candidate = Path(expanded)
        return str(candidate) if candidate.is_file() else ""
    return shutil.which(expanded) or ""


def detect_executable(name: str) -> dict[str, Any]:
    path = locate_executable(name)
    if not path:
        return {"available": False, "executable": "", "version": "", "detail": f"'{name}' was not found on PATH or at the configured path."}
    version = ""
    detail = "Executable found."
    try:
        completed = subprocess.run([path, "--version"], capture_output=True, timeout=8, env=os.environ.copy())
        raw = (completed.stdout or completed.stderr).decode("utf-8", errors="replace").strip()
        version = raw.splitlines()[0].strip() if raw else ""
        if completed.returncode != 0:
            detail = "Executable found, but --version returned a non-zero exit code."
    except Exception as exc:
        version = f"version check failed: {type(exc).__name__}"
        detail = version
    return {"available": True, "executable": path, "version": version, "detail": detail}


def run_configured_command(
    command: list[str],
    prompt: str,
    *,
    cwd: str | None = None,
    timeout: int = 120,
    max_output: int = 4_000_000,
    env_overrides: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Run an explicitly user-configured agent command.

    The message is passed via STUDIO_AGENT_PROMPT env and appended as the last
    argument only when the command ends with {prompt}. This avoids shell
    interpolation and keeps behaviour predictable.

    Output is capped generously (default 4M characters) instead of a small
    chat-sized limit because JSON event streams carry tool metadata before the
    final assistant text; truncating early used to cut off the answer.
    """
    if not command:
        return {"ok": False, "output": "", "error": "No executable command is configured for this agent."}
    started = time.perf_counter()
    env = os.environ.copy()
    env["STUDIO_AGENT_PROMPT"] = prompt
    if env_overrides:
        env.update({str(key): str(value) for key, value in env_overrides.items()})
    args = [str(part) for part in command]
    if "{prompt}" in args:
        args = [prompt if part == "{prompt}" else part for part in args]
    try:
        completed = subprocess.run(args, cwd=cwd, env=env, capture_output=True, timeout=timeout)
        output = (completed.stdout or completed.stderr).decode("utf-8", errors="replace").strip()
        return {
            "ok": completed.returncode == 0,
            "output": output[:max_output],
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
