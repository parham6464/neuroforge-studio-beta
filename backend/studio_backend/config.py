"""Runtime settings for the Studio backend."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path


def default_data_dir() -> Path:
    override = os.environ.get("NEUROFORGE_STUDIO_DATA", "").strip()
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    return base / "NeuroForgeStudioBeta"


@dataclass
class Settings:
    data_dir: Path = field(default_factory=default_data_dir)
    token: str = ""
    static_dir: Path | None = None
    neuroforge_source: Path | None = None
    host: str = "127.0.0.1"
    port: int = 8765

    def __post_init__(self) -> None:
        self.data_dir = Path(self.data_dir).expanduser().resolve()
        if self.static_dir is not None:
            self.static_dir = Path(self.static_dir).expanduser().resolve()
        env_source = os.environ.get("NEUROFORGE_SOURCE", "").strip()
        if self.neuroforge_source is None and env_source:
            self.neuroforge_source = Path(env_source)
        if self.neuroforge_source is not None:
            self.neuroforge_source = Path(self.neuroforge_source).expanduser().resolve()

    @property
    def db_path(self) -> Path:
        return self.data_dir / "studio.db"

    @property
    def snapshots_dir(self) -> Path:
        return self.data_dir / "snapshots"

    @property
    def exports_dir(self) -> Path:
        return self.data_dir / "exports"

    def ensure_dirs(self) -> None:
        for path in (self.data_dir, self.snapshots_dir, self.exports_dir):
            path.mkdir(parents=True, exist_ok=True)
