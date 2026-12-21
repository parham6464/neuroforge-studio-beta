"""PyInstaller entry point for the frozen Studio + NeuroForge runtime."""

from studio_backend.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
