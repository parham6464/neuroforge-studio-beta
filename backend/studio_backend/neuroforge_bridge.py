"""Bridge to the real NeuroForge engine.

In source mode Studio runs the installed `neuroforge` package. In the frozen
Windows runtime the same executable intercepts `cli ...`, `mcp` and
`-m neuroforge ...`, so the engine keeps running unchanged inside the bundle.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text)


def extract_json(text: str) -> Any:
    cleaned = _strip_ansi(text or "").strip()
    if not cleaned:
        raise ValueError("Empty output")
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    starts = [index for index, char in enumerate(cleaned) if char in "{["]
    for start in starts:
        for end in range(len(cleaned), start, -1):
            if cleaned[end - 1] not in "}]":
                continue
            try:
                return json.loads(cleaned[start:end])
            except json.JSONDecodeError:
                continue
    raise ValueError("No valid JSON object found in output")


def _is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def cli_command(args: list[str]) -> list[str]:
    if _is_frozen():
        return [sys.executable, "cli", *args]
    return [sys.executable, "-m", "neuroforge", *args]


def mcp_command(project_path: str = "") -> list[str]:
    if _is_frozen():
        base = [sys.executable, "mcp"]
    else:
        base = [sys.executable, "-m", "neuroforge", "mcp"]
    if project_path:
        base += ["--project", project_path]
    return base


class NeuroForgeBridge:
    def __init__(self, neuroforge_source: Path | None = None) -> None:
        self.neuroforge_source = neuroforge_source
        self._version: str | None = None
        self._info: dict[str, Any] | None = None

    def _env(self) -> dict[str, str]:
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        if not _is_frozen() and self.neuroforge_source is not None:
            source_src = self.neuroforge_source / "src"
            if source_src.is_dir():
                existing = env.get("PYTHONPATH", "")
                env["PYTHONPATH"] = str(source_src) + (os.pathsep + existing if existing else "")
        return env

    def version(self) -> str:
        if self._version is not None:
            return self._version
        try:
            import neuroforge  # type: ignore

            self._version = str(getattr(neuroforge, "__version__", "unknown"))
        except Exception:
            self._version = "2.0.0-beta.1"
        return self._version

    def info(self) -> dict[str, Any]:
        if self._info is None:
            self._info = {
                "version": self.version(),
                "identity": "AI-First, NeuroForge-Assisted",
                "decision_authority": "AI",
                "cognitive_sovereignty": "COGNITIVE_SOVEREIGNTY",
                "source": "bundled-runtime" if _is_frozen() else "installed-python-package",
                "executable": sys.executable,
                "mcp_command": mcp_command(""),
            }
        return self._info

    def run(self, args: list[str], *, cwd: str | Path | None = None, timeout: int = 240) -> dict[str, Any]:
        started = time.perf_counter()
        command = cli_command(args)
        run_cwd = str(cwd) if cwd and Path(cwd).is_dir() else str(Path.cwd())
        try:
            completed = subprocess.run(
                command,
                cwd=run_cwd,
                env=self._env(),
                capture_output=True,
                timeout=timeout,
            )
            duration_ms = int((time.perf_counter() - started) * 1000)
            stdout = completed.stdout.decode("utf-8", errors="replace")
            stderr = completed.stderr.decode("utf-8", errors="replace")
            return {
                "ok": completed.returncode == 0,
                "exit_code": completed.returncode,
                "stdout": _strip_ansi(stdout).strip(),
                "stderr": _strip_ansi(stderr).strip(),
                "duration_ms": duration_ms,
                "args": args,
            }
        except subprocess.TimeoutExpired:
            return {
                "ok": False,
                "exit_code": -1,
                "stdout": "",
                "stderr": f"NeuroForge timed out after {timeout}s",
                "duration_ms": int((time.perf_counter() - started) * 1000),
                "args": args,
            }
        except OSError as exc:
            return {
                "ok": False,
                "exit_code": -1,
                "stdout": "",
                "stderr": f"Could not execute NeuroForge: {type(exc).__name__}: {exc}",
                "duration_ms": int((time.perf_counter() - started) * 1000),
                "args": args,
            }

    def run_json(self, args: list[str], *, cwd: str | Path | None = None, timeout: int = 240) -> dict[str, Any]:
        full_args = list(args)
        if "--json" not in full_args and full_args:
            full_args.insert(1, "--json")
        result = self.run(full_args, cwd=cwd, timeout=timeout)
        data = None
        error = ""
        if result["stdout"]:
            try:
                data = extract_json(result["stdout"])
            except ValueError as exc:
                error = str(exc)
        return {**result, "data": data, "parse_error": error}

    # Convenience wrappers with the exact NeuroForge CLI contract.
    def plan(self, project_path: str, request: str, mode: str | None = None, timeout: int = 180) -> dict[str, Any]:
        args = ["plan", "--project", project_path]
        if mode:
            args += ["--mode", mode]
        args += ["--", request]
        return self.run_json(args, cwd=project_path, timeout=timeout)

    def analyze(self, project_path: str, timeout: int = 180) -> dict[str, Any]:
        return self.run_json(["analyze", "--project", project_path], cwd=project_path, timeout=timeout)

    def impact(self, project_path: str, files: list[str], symbols: list[str] | None = None, depth: int = 3, timeout: int = 120) -> dict[str, Any]:
        args = ["impact", "--project", project_path]
        for symbol in symbols or []:
            args += ["--symbol", symbol]
        args += ["--depth", str(depth), *files]
        return self.run_json(args, cwd=project_path, timeout=timeout)

    def security(self, project_path: str, timeout: int = 120) -> dict[str, Any]:
        return self.run_json(["security", "--project", project_path], cwd=project_path, timeout=timeout)

    def verify(self, project_path: str, *, test_cmd: str | None = None, lint_cmd: str | None = None, url: str | None = None, label: str = "studio", timeout: int = 420) -> dict[str, Any]:
        args = ["verify", "--project", project_path, "--label", label]
        if test_cmd:
            args += ["--test-cmd", test_cmd]
        if lint_cmd:
            args += ["--lint-cmd", lint_cmd]
        if url:
            args += ["--url", url]
        return self.run_json(args, cwd=project_path, timeout=timeout)

    def deps(self, project_path: str, online: bool = False, timeout: int = 240) -> dict[str, Any]:
        args = ["deps", "--project", project_path]
        if online:
            args.append("--online")
        return self.run_json(args, cwd=project_path, timeout=timeout)

    def assist(self, project_path: str, timeout: int = 60) -> dict[str, Any]:
        return self.run_json(["assist", "--project", project_path], cwd=project_path, timeout=timeout)

    def graph(self, project_path: str, *, refresh: bool = True, diff: str = "", max_nodes: int = 300, timeout: int = 150) -> dict[str, Any]:
        args = ["graph", "--project", project_path, "--max-nodes", str(max_nodes)]
        if not refresh:
            args.append("--no-build")
        if diff:
            args += ["--diff", diff[:80000]]
        return self.run_json(args, cwd=project_path, timeout=timeout)

    def git_status(self, project_path: str, timeout: int = 60) -> dict[str, Any]:
        return self.run_json(["git", "status", "--project", project_path], cwd=project_path, timeout=timeout)

    def peig(self, project_path: str, request: str = "", action: str = "audit", timeout: int = 180) -> dict[str, Any]:
        args = ["peig", action, "--project", project_path]
        if request:
            args += ["--request", request]
        return self.run_json(args, cwd=project_path, timeout=timeout)

    def benchmark_ai_first(self, project_path: str, runs: int = 3, timeout: int = 240) -> dict[str, Any]:
        return self.run_json(["benchmark-ai-first", "--project", project_path, "--runs", str(runs)], cwd=project_path, timeout=timeout)
