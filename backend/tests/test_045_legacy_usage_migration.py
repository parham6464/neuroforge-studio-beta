"""Regression tests for upgrading databases created before per-room token usage.

The Dec-27 build added ``room_id``/``agent_id`` to ``provider_usage`` and shipped an
index on ``room_id`` inside the base schema script. On a fresh database that works,
but a live pre-existing database keeps its old ``provider_usage`` table, so creating
the index before the column migration crashed runtime startup with
``sqlite3.OperationalError: no such column: room_id``.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from studio_backend.config import Settings
from studio_backend.store import StudioStore

LEGACY_PROVIDER_USAGE = """
CREATE TABLE provider_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_id TEXT NOT NULL,
    model TEXT NOT NULL DEFAULT '',
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cached_tokens INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'studio',
    created_at TEXT NOT NULL
)
"""


def _legacy_database(settings: Settings) -> Path:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(settings.db_path)
    try:
        conn.execute(LEGACY_PROVIDER_USAGE)
        conn.execute(
            "INSERT INTO provider_usage (provider_id, model, input_tokens, output_tokens, cached_tokens, source, created_at) "
            "VALUES ('prov-openai', 'gpt-4.1-mini', 1200, 300, 800, 'studio', '2026-12-26T10:00:00+00:00')"
        )
        conn.commit()
    finally:
        conn.close()
    return settings.db_path


def _columns(path: Path, table: str) -> set[str]:
    conn = sqlite3.connect(path)
    try:
        return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    finally:
        conn.close()


def test_store_starts_on_pre_room_usage_database_and_migrates_columns(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path / "studio-data", token="test-token")
    db_path = _legacy_database(settings)

    store = StudioStore(settings)

    assert {"room_id", "agent_id"} <= _columns(db_path, "provider_usage")
    conn = sqlite3.connect(db_path)
    try:
        indexes = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = 'provider_usage'")}
        legacy = conn.execute("SELECT room_id, agent_id, input_tokens, output_tokens FROM provider_usage WHERE model = 'gpt-4.1-mini'").fetchone()
    finally:
        conn.close()
    assert "idx_usage_room" in indexes
    assert legacy == ("", "", 1200, 300), "the pre-existing usage row must survive with empty room/agent scope"

    store._record_usage(
        "prov-openai",
        "gpt-4.1-mini",
        {"prompt_tokens": 1000, "completion_tokens": 200, "cached_tokens": 900},
        room_id="room-new",
        agent_id="agt_karen",
    )
    summary = store.usage_summary()
    assert summary["total_tokens"] == 2700
    assert summary["cached_tokens"] == 1700
    assert any(room["room_id"] == "room-new" and room["total_tokens"] == 1200 for room in summary["rooms"])

    # A second start must be a clean no-op (idempotent migration).
    reopened = StudioStore(settings)
    assert reopened.usage_summary()["total_tokens"] == 2700
