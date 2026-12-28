"""Adapter contracts and process helpers for external CLI agents."""

from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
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


def _clean_process_text(value: str) -> str:
    """Arguments/env values on Windows must not contain NUL bytes."""
    text = str(value or "")
    return text.replace("\x00", "") if "\x00" in text else text


def _command_start_error(exc: OSError) -> str:
    """Explain start failures honestly; WinError 206 is a length limit, not a missing CLI."""
    text = str(exc)
    winerror = getattr(exc, "winerror", None)
    if winerror == 206 or ("206" in text and "too long" in text.lower()):
        return "Could not start command: the command line is too long for Windows (WinError 206); send the prompt through stdin or shorten the command."
    return f"Could not start command: {type(exc).__name__}: {exc}"


def _kill_process_tree(proc: subprocess.Popen) -> None:
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=5)
        except Exception:
            pass
    if proc.poll() is None:
        try:
            proc.kill()
        except Exception:
            pass


def run_configured_command(
    command: list[str],
    prompt: str,
    *,
    cwd: str | None = None,
    timeout: int = 120,
    max_output: int = 4_000_000,
    env_overrides: dict[str, str] | None = None,
    idle_timeout: float | None = None,
    on_event: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: threading.Event | None = None,
    stdin_prompt: bool = False,
) -> dict[str, Any]:
    """Run an explicitly user-configured agent command.

    The message is passed via STUDIO_AGENT_PROMPT env and appended as the last
    argument only when the command ends with {prompt}. This avoids shell
    interpolation and keeps behaviour predictable. With ``stdin_prompt=True``
    the prompt is written to the child's stdin as UTF-8 (plus a trailing
    newline) and is never placed in argv or the environment, so long briefs do
    not hit the Windows command-line length limit.

    Output is capped generously (default 4M characters) instead of a small
    chat-sized limit because JSON event streams carry tool metadata before the
    final assistant text; truncating early used to cut off the answer.
    """
    if not command:
        return {"ok": False, "output": "", "error": "No executable command is configured for this agent."}
    started = time.perf_counter()
    prompt = _clean_process_text(prompt)
    env = os.environ.copy()
    if not stdin_prompt:
        env["STUDIO_AGENT_PROMPT"] = prompt
    if env_overrides:
        env.update({str(key): _clean_process_text(str(value)) for key, value in env_overrides.items()})
    args = [_clean_process_text(str(part)) for part in command]
    if "{prompt}" in args:
        if stdin_prompt:
            args = [part for part in args if part != "{prompt}"]
        else:
            args = [prompt if part == "{prompt}" else part for part in args]
    stdin_payload = (prompt + "\n").encode("utf-8") if stdin_prompt else None
    if on_event is not None or cancel_event is not None:
        # Streaming mode for long CLI runs: emit parsed JSON events live and
        # allow an overall cap plus an inactivity timeout so active work is not
        # killed at a fixed wall-clock limit. Also supports prompt cancellation.
        try:
            proc = subprocess.Popen(
                args,
                cwd=cwd,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.PIPE if stdin_prompt else subprocess.DEVNULL,
            )
        except OSError as exc:
            return {"ok": False, "output": "", "error": _command_start_error(exc)}
        lines: queue.Queue[bytes | None] = queue.Queue()

        def _reader() -> None:
            try:
                if proc.stdout is not None:
                    for raw_line in iter(proc.stdout.readline, b""):
                        lines.put(raw_line)
            except Exception:
                pass
            finally:
                lines.put(None)

        threading.Thread(target=_reader, daemon=True).start()

        if stdin_payload is not None and proc.stdin is not None:
            def _writer() -> None:
                try:
                    proc.stdin.write(stdin_payload)
                    proc.stdin.flush()
                except (BrokenPipeError, OSError, ValueError):
                    pass
                finally:
                    try:
                        proc.stdin.close()
                    except (BrokenPipeError, OSError, ValueError):
                        pass

            threading.Thread(target=_writer, daemon=True).start()
        chunks: list[str] = []
        size = 0
        last_activity = time.perf_counter()
        timed_out = ""
        cancelled = False
        while True:
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                break
            now = time.perf_counter()
            if now - started > timeout:
                timed_out = f"Command timed out after {timeout}s"
                break
            if idle_timeout is not None and now - last_activity > idle_timeout:
                display = int(idle_timeout) if float(idle_timeout).is_integer() else round(float(idle_timeout), 1)
                timed_out = f"Command timed out after {display}s without output"
                break
            try:
                raw_line = lines.get(timeout=0.08)
            except queue.Empty:
                if proc.poll() is not None and lines.empty():
                    break
                continue
            if raw_line is None:
                break
            last_activity = time.perf_counter()
            text_line = raw_line.decode("utf-8", errors="replace")
            if size < max_output:
                chunk = text_line[: max_output - size]
                chunks.append(chunk)
                size += len(chunk)
            stripped = text_line.strip()
            if on_event is not None and stripped.startswith("{"):
                try:
                    event = json.loads(stripped)
                except json.JSONDecodeError:
                    event = None
                if isinstance(event, dict):
                    try:
                        on_event(event)
                    except Exception:
                        pass
        if timed_out or cancelled:
            _kill_process_tree(proc)
            try:
                proc.wait(timeout=2)
            except Exception:
                pass
            try:
                if proc.stdout is not None:
                    proc.stdout.close()
            except Exception:
                pass
            return {
                "ok": False,
                "output": "".join(chunks)[:max_output],
                "error": "Cancelled by user" if cancelled else timed_out,
                "cancelled": cancelled,
                "duration_ms": int((time.perf_counter() - started) * 1000),
            }
        try:
            exit_code = proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            _kill_process_tree(proc)
            return {
                "ok": False,
                "output": "".join(chunks)[:max_output],
                "error": f"Command timed out after {timeout}s",
                "duration_ms": int((time.perf_counter() - started) * 1000),
            }
        output = "".join(chunks).strip()
        return {
            "ok": exit_code == 0,
            "output": output[:max_output],
            "exit_code": exit_code,
            "duration_ms": int((time.perf_counter() - started) * 1000),
            "error": "" if exit_code == 0 else f"Command exited with code {exit_code}",
        }
    try:
        if stdin_payload is not None:
            completed = subprocess.run(args, cwd=cwd, env=env, input=stdin_payload, capture_output=True, timeout=timeout)
        else:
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
        return {"ok": False, "output": "", "error": _command_start_error(exc)}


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
