from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from studio_backend.app import create_app  # noqa: E402
from studio_backend.config import Settings  # noqa: E402
from studio_backend.store import StudioStore  # noqa: E402

NEUROFORGE_SOURCE = Path(os.environ.get("NEUROFORGE_SOURCE", r"D:\neuroforge"))


@pytest.fixture()
def sample_project(tmp_path: Path) -> Path:
    root = tmp_path / "sample_project"
    root.mkdir()
    (root / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a - b\n", encoding="utf-8")
    (root / "test_calc.py").write_text("from calc import add\n\n\ndef test_add() -> None:\n    assert add(2, 3) == 5\n", encoding="utf-8")
    (root / "README.md").write_text("# Sample project\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True, timeout=20)
    subprocess.run(["git", "config", "user.email", "studio-test@example.invalid"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "Studio Test"], cwd=root, check=True)
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "initial"], cwd=root, check=True)
    return root


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path / "studio-data", token="test-token", neuroforge_source=NEUROFORGE_SOURCE)


@pytest.fixture()
def store(settings: Settings) -> StudioStore:
    return StudioStore(settings)


@pytest.fixture()
def client(settings: Settings):
    app = create_app(settings)
    with TestClient(app) as test_client:
        test_client.headers.update({"X-Studio-Token": settings.token})
        yield test_client
