"""Project terminal engine for NCE.

A lightweight, safe line-oriented shell bound to the project folder:
- real child processes for arbitrary commands (python, npm, manage.py runserver, ...)
- Ctrl+C / interrupt terminates the running process tree
- common built-ins that work on Windows too: ls/dir, cd, pwd, cat/type, clear/cls, help, exit
- Python commands use the project's selected interpreter (project venv first)
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

Emit = Callable[[dict[str, Any]], None]

IS_WINDOWS = os.name == "nt"
CREATE_FLAGS = 0x08000000 | 0x00000200 if IS_WINDOWS else 0  # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP


class ProjectShell:
    def __init__(self, project: str | Path, *, python_path: str = "") -> None:
        self.root = Path(project).expanduser().resolve()
        self.cwd = self.root
        self.python_path = str(python_path or "").strip()
        self.proc: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()
        self._closed = False

    # ------------------------------------------------------------------ prompt & helpers
    def rel_cwd(self) -> str:
        try:
            rel = self.cwd.resolve().relative_to(self.root)
        except ValueError:
            return "."
        text = rel.as_posix()
        return "." if text in {"", "."} else text

    def prompt(self) -> str:
        rel = self.rel_cwd()
        label = self.root.name if rel == "." else f"{self.root.name}/{rel}"
        return f"\x1b[1;32m{label}>\x1b[0m "

    def _emit(self, emit: Emit, payload: dict[str, Any]) -> None:
        try:
            emit(payload)
        except Exception:
            pass

    def _out(self, emit: Emit, text: str) -> None:
        for line in str(text).split("\n"):
            self._emit(emit, {"type": "output", "data": line})

    def _safe(self, raw: str) -> Path:
        token = str(raw or "").strip().strip('"').strip("'")
        candidate = Path(token)
        if not candidate.is_absolute():
            candidate = (self.cwd / candidate).resolve()
        else:
            candidate = candidate.resolve()
        if candidate != self.root and self.root not in candidate.parents:
            raise ValueError("Only paths inside the project folder are allowed")
        return candidate

    # ------------------------------------------------------------------ state
    def is_running(self) -> bool:
        with self._lock:
            return bool(self.proc is not None and self.proc.poll() is None)

    def close(self) -> None:
        self._closed = True
        self._kill_running()

    def _kill_running(self) -> None:
        with self._lock:
            proc = self.proc
        if proc is None or proc.poll() is not None:
            return
        try:
            if IS_WINDOWS:
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=15, creationflags=0x08000000)
            else:
                proc.terminate()
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    # ------------------------------------------------------------------ public commands
    def interrupt(self, emit: Emit) -> None:
        with self._lock:
            proc = self.proc
        if proc is not None and proc.poll() is None:
            self._kill_running()
        else:
            self._emit(emit, {"type": "prompt", "prompt": self.prompt()})

    def submit(self, line: str, emit: Emit) -> None:
        if self._closed:
            return
        text = str(line or "")
        if self.is_running():
            self._out(emit, "[a command is already running; press Ctrl+C to stop it]")
            return
        stripped = text.strip()
        if not stripped:
            self._emit(emit, {"type": "prompt", "prompt": self.prompt()})
            return
        handled = self._builtin(stripped, emit)
        if handled:
            return
        threading.Thread(target=self._run_command, args=(stripped, emit), daemon=True, name="nce-shell-run").start()

    # ------------------------------------------------------------------ built-ins
    def _builtin(self, line: str, emit: Emit) -> bool:
        try:
            parts = shlex.split(line, posix=False)
        except Exception:
            parts = line.split()
        if not parts:
            return False
        cmd = parts[0].strip('"').strip("'").lower()
        args = [p.strip('"').strip("'") for p in parts[1:]]
        if cmd in {"clear", "cls"}:
            self._emit(emit, {"type": "clear"})
            self._emit(emit, {"type": "prompt", "prompt": self.prompt()})
            return True
        if cmd == "pwd":
            self._out(emit, str(self.cwd))
            self._emit(emit, {"type": "prompt", "prompt": self.prompt()})
            return True
        if cmd in {"cd", "chdir"}:
            target = " ".join(args).strip()
            if not target or target == "~":
                dest = self.root
            else:
                try:
                    dest = self._safe(target)
                except ValueError as exc:
                    self._out(emit, f"cd: {exc}")
                    self._emit(emit, {"type": "prompt", "prompt": self.prompt()})
                    return True
            if not dest.is_dir():
                self._out(emit, f"cd: folder not found: {target}")
            else:
                self.cwd = dest
            self._emit(emit, {"type": "prompt", "prompt": self.prompt()})
            return True
        if cmd in {"ls", "dir"}:
            target = [a for a in args if not a.startswith("-") and not a.startswith("/")]
            path = self.cwd
            if target:
                try:
                    path = self._safe(target[0])
                except ValueError as exc:
                    self._out(emit, f"ls: {exc}")
                    self._emit(emit, {"type": "prompt", "prompt": self.prompt()})
                    return True
            if path.is_file():
                self._out(emit, path.name)
            elif not path.is_dir():
                self._out(emit, f"ls: path not found: {target[0] if target else '.'}")
            else:
                try:
                    entries = sorted(path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
                except OSError as exc:
                    entries = []
                    self._out(emit, f"ls: {exc}")
                for entry in entries[:400]:
                    if entry.is_dir():
                        self._out(emit, f"\x1b[1;36m{entry.name}/\x1b[0m")
                    elif entry.suffix.lower() in {".exe", ".bat", ".cmd", ".ps1", ".sh"}:
                        self._out(emit, f"\x1b[32m{entry.name}\x1b[0m")
                    else:
                        self._out(emit, entry.name)
                if not entries:
                    self._out(emit, "(empty)")
            self._emit(emit, {"type": "prompt", "prompt": self.prompt()})
            return True
        if cmd in {"cat", "type"}:
            if not args:
                self._out(emit, "cat: give a file name, for example: cat manage.py")
            else:
                try:
                    path = self._safe(args[0])
                    if not path.is_file():
                        self._out(emit, f"cat: file not found: {args[0]}")
                    else:
                        data = path.read_bytes()
                        text = data[:200_000].decode("utf-8", errors="replace")
                        self._out(emit, text.rstrip("\n"))
                        if len(data) > 200_000:
                            self._out(emit, "[... the file is long; only the first 200 KB is shown]")
                except Exception as exc:
                    self._out(emit, f"cat: {exc}")
            self._emit(emit, {"type": "prompt", "prompt": self.prompt()})
            return True
        if cmd == "help":
            for line in (
                "Project terminal - built-in commands:",
                "  ls [path] / dir [path]   list files and folders",
                "  cd PATH                  change folder (inside the project only)",
                "  pwd                      current folder",
                "  cat FILE                 show a file",
                "  clear / cls              clear the screen",
                "  Ctrl+C                   stop the running command (for example runserver)",
                "  any other command (python, npm, php, git, ...) really runs in the project folder.",
            ):
                self._out(emit, line)
            self._emit(emit, {"type": "prompt", "prompt": self.prompt()})
            return True
        if cmd in {"exit", "quit"}:
            self._out(emit, "leaving the terminal session...")
            self._emit(emit, {"type": "exit"})
            return True
        return False

    # ------------------------------------------------------------------ external process
    def _prepare(self, line: str) -> str:
        if self.python_path and re.match(r"^\s*python3?(?=\s|$)", line, re.I):
            return re.sub(r"^\s*python3?", lambda _match: f'"{self.python_path}"', line, count=1, flags=re.I)
        if not self.python_path:
            return line
        return line

    def _run_command(self, line: str, emit: Emit) -> None:
        command = self._prepare(line)
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        env["TERM"] = "xterm-256color"
        try:
            proc = subprocess.Popen(
                command,
                cwd=str(self.cwd),
                shell=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=env,
                creationflags=CREATE_FLAGS if IS_WINDOWS else 0,
            )
        except Exception as exc:  # noqa: BLE001
            self._out(emit, f"could not run the command: {type(exc).__name__}: {exc}")
            self._emit(emit, {"type": "prompt", "prompt": self.prompt()})
            return
        with self._lock:
            self.proc = proc
        try:
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                self._emit(emit, {"type": "output", "data": raw_line.rstrip("\r\n")})
        except Exception:
            pass
        try:
            code = proc.wait(timeout=5)
        except Exception:
            code = proc.poll()
        with self._lock:
            if self.proc is proc:
                self.proc = None
        if self._closed:
            return
        payload: dict[str, Any] = {"type": "prompt", "prompt": self.prompt()}
        if isinstance(code, int):
            payload["exit_code"] = code
        self._emit(emit, payload)


__all__ = ["ProjectShell"]
