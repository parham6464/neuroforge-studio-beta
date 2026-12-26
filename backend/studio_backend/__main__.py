"""Entry point for `python -m studio_backend` and the frozen runtime exe.

Subcommand contract:
  serve [--host --port --data-dir --token --static-dir]
  version
  studio <command...>       (Studio CLI: drives the real app over its own API)
  cli <neuroforge args...>
  mcp [--project PATH]
  -m neuroforge <args...>   (intercepted so NeuroForge's MCP server can spawn us)
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import __version__


def _configure_utf8_stdio(*, include_stdin: bool = False) -> None:
    """Force UTF-8 on stdio for embedded engine commands.

    PyInstaller's isolated bootloader ignores PYTHONUTF8 / PYTHONIOENCODING for
    the frozen interpreter's stdio. On Windows, piped stdout then falls back to
    the ANSI code page (for example cp1252) and NeuroForge CLI JSON containing
    Persian text crashes with UnicodeEncodeError. Reconfiguring the streams here
    keeps the unmodified engine deterministic for CLI and MCP calls.
    """
    streams = [sys.stdout, sys.stderr]
    if include_stdin:
        streams.insert(0, sys.stdin)
    for stream in streams:
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def _run_neuroforge_cli(args: list[str]) -> int:
    _configure_utf8_stdio()
    import neuroforge.cli as cli

    sys.argv = ["neuroforge", *args]
    try:
        cli.main()
        return 0
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return 0
        return code if isinstance(code, int) else 1


def _run_mcp(args: list[str]) -> int:
    _configure_utf8_stdio(include_stdin=True)
    from neuroforge.mcp import main as mcp_main

    try:
        mcp_main(args)
        return 0
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return 0
        return code if isinstance(code, int) else 1


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) >= 3 and args[0] == "-m" and args[1] == "neuroforge":
        return _run_neuroforge_cli(args[2:])
    if args and args[0] == "cli":
        return _run_neuroforge_cli(args[1:])
    if args and args[0] == "mcp":
        return _run_mcp(args[1:])
    if args and args[0] == "studio":
        from .cli import main as studio_cli_main

        return studio_cli_main(args[1:])
    if args and args[0] in {"version", "--version"}:
        print(__version__)
        return 0

    parser = argparse.ArgumentParser(prog="neuroforge-studio-runtime", description="NeuroForge Studio Beta local backend and bundled NeuroForge runtime")
    parser.add_argument("command", nargs="?", default="serve", choices=["serve"])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=int(os.environ.get("STUDIO_PORT", "8765")))
    parser.add_argument("--data-dir", default=os.environ.get("NEUROFORGE_STUDIO_DATA", ""))
    parser.add_argument("--token", default=os.environ.get("STUDIO_TOKEN", ""))
    parser.add_argument("--static-dir", default=os.environ.get("STUDIO_STATIC_DIR", ""))
    parser.add_argument("--neuroforge-source", default=os.environ.get("NEUROFORGE_SOURCE", ""))
    parsed = parser.parse_args(args)

    if parsed.host not in {"127.0.0.1", "localhost", "::1"}:
        print("Studio backend refuses to bind to a non-loopback host without explicit network hardening.", file=sys.stderr)
        return 2
    from .app import create_app
    from .config import Settings, default_data_dir

    data_dir = Path(parsed.data_dir).expanduser() if parsed.data_dir else default_data_dir()
    static_dir = Path(parsed.static_dir).expanduser() if parsed.static_dir else None
    source = Path(parsed.neuroforge_source).expanduser() if parsed.neuroforge_source else None
    settings = Settings(data_dir=data_dir, token=parsed.token, static_dir=static_dir, neuroforge_source=source, host=parsed.host, port=parsed.port)
    app = create_app(settings)

    import uvicorn

    uvicorn.run(app, host=settings.host, port=settings.port, log_level="warning", access_log=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
