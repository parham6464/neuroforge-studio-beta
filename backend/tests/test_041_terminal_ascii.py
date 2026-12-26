from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from studio_backend.terminal import ProjectShell

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _run(shell: ProjectShell, command: str) -> list[dict[str, Any]]:
    emitted: list[dict[str, Any]] = []
    shell.submit(command, emitted.append)
    return emitted


def test_project_shell_emits_ascii_only(tmp_path: Path) -> None:
    (tmp_path / "notes.txt").write_text("hello\n", encoding="utf-8")
    shell = ProjectShell(tmp_path)
    for command in ("help", "pwd", "ls", "ls missing", "ls notes.txt", "cat", "cat notes.txt", "cat missing.txt", "cd missing", "cd ..", "cd /", "clear", "exit"):
        for item in _run(shell, command):
            text = ANSI_RE.sub("", str(item.get("data") or item.get("prompt") or ""))
            assert text.isascii(), f"{command!r} emitted non-ASCII terminal text: {text!r}"


def test_project_shell_rejects_paths_outside_the_project_in_ascii(tmp_path: Path) -> None:
    shell = ProjectShell(tmp_path)
    emitted = _run(shell, "cd ..")
    text = " ".join(ANSI_RE.sub("", str(item.get("data") or "")) for item in emitted)
    assert "Only paths inside the project folder are allowed" in text
