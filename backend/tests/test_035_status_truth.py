from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from studio_backend import app_action_catalog
from studio_backend import karen as karen_planner
from studio_backend.store import StudioStore


def _iso_minutes_ago(minutes: int) -> str:
    return (datetime.now(UTC) - timedelta(minutes=minutes)).isoformat(timespec="seconds")


def _insert_run(store: StudioStore, *, status: str, agent_id: str = "agt_karen", minutes_old: int = 30, run_id: str | None = None) -> str:
    rid = run_id or f"run_{uuid.uuid4().hex[:10]}"
    ts = _iso_minutes_ago(minutes_old)
    meta = {"retries": 0, "context": {}, "target_agent_ids": [agent_id]}
    store.db.execute(
        "INSERT INTO runs (id,project_id,room_id,trigger_message_id,title,kind,status,progress,summary,meta_json,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (rid, None, None, None, "stale turn", "chat", status, 40, "", __import__("json").dumps(meta), ts, ts),
    )
    store.db.execute(
        "INSERT INTO run_tasks (id,run_id,order_index,title,detail,status,progress,owner_agent_id,result,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (f"rt_{uuid.uuid4().hex[:10]}", rid, 0, "step", "", "in_progress", 50, agent_id, "", ts, ts),
    )
    return rid


def _karen_status(store: StudioStore) -> str:
    return next(agent["status"] for agent in store.list_agents() if agent["id"] == "agt_karen")


def test_startup_recovery_closes_interrupted_runs_and_idles_agents(store: StudioStore, settings) -> None:
    run_id = _insert_run(store, status="running")
    store._set_agent_status("agt_karen", "working", "بررسی کدها و فایل‌های مرتبط")
    assert _karen_status(store) == "idle", "a stale run row must not keep an agent working"

    restarted = StudioStore(settings)
    row = restarted.db.query_one("SELECT status, summary, finished_at FROM runs WHERE id = ?", (run_id,)) or {}
    assert row.get("status") == "cancelled"
    assert "restarted" in str(row.get("summary") or "")
    assert row.get("finished_at")
    assert _karen_status(restarted) == "idle"
    task = restarted.db.query_one("SELECT status FROM run_tasks WHERE run_id = ?", (run_id,)) or {}
    assert task.get("status") == "cancelled"


def test_reconcile_ignores_stale_run_rows(store: StudioStore) -> None:
    _insert_run(store, status="running", minutes_old=45)
    store._set_agent_status("agt_karen", "working", "stale task")
    assert _karen_status(store) == "idle"


def test_waiting_input_run_does_not_keep_agents_working(store: StudioStore) -> None:
    _insert_run(store, status="waiting_input", minutes_old=1)
    store._set_agent_status("agt_karen", "working", "waiting for the user")
    assert _karen_status(store) == "idle"


def test_live_run_keeps_agent_working_until_it_finishes(store: StudioStore, sample_project: Path) -> None:
    project = store.create_project({"name": "Live", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "Room", "kind": "team", "category": "General", "agent_ids": ["agt_karen"]})
    run = store._create_run(kind="chat", title="live turn", project_id=project["id"], room_id=room["id"], meta={"target_agent_ids": ["agt_karen"]})
    assert _karen_status(store) == "working"
    store._finish_run(run["id"], status="completed", summary="done")
    assert _karen_status(store) == "idle"


def test_reaper_closes_run_whose_worker_is_gone(store: StudioStore) -> None:
    run_id = _insert_run(store, status="running", minutes_old=20)
    assert store._reap_stale_runs(grace_seconds=1) == 1
    row = store.db.query_one("SELECT status FROM runs WHERE id = ?", (run_id,)) or {}
    assert row.get("status") == "cancelled"
    assert store._reap_stale_runs(grace_seconds=1) == 0


def test_location_answer_is_never_used_as_project_name(store: StudioStore, sample_project: Path) -> None:
    project = store.create_project({"name": "Existing", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "Room", "kind": "team", "category": "General", "agent_ids": ["agt_karen"]})
    before = {item["name"] for item in store.list_projects()}
    result = store._execute_karen_action(
        {"action": "project.create", "args": {"name": "تو درایو D"}},
        room=room,
        project=project,
        run_id=None,
        task_id=None,
        advisory=None,
        original_message="یه پروژه بساز",
    )
    assert result.get("waiting") is True
    assert {item["name"] for item in store.list_projects()} == before
    interaction = result.get("interaction") or {}
    action = interaction.get("action") or {}
    assert action.get("type") == "clarify_resume"
    assert str(action.get("drive_root") or "").upper().startswith("D:")


def test_catalog_moves_drive_answer_out_of_project_name() -> None:
    for value in ("تو درایو D", "درایو d", "D:\\", "D:"):
        clean = app_action_catalog.sanitize_args("project.create", {"name": value})
        assert clean["name"] == ""
        assert str(clean.get("drive_root") or clean.get("path") or "").upper().startswith("D")
    kept = app_action_catalog.sanitize_args("project.create", {"name": "NeuroForge Studio Beta"})
    assert kept["name"] == "NeuroForge Studio Beta"


def test_resumed_clarify_keeps_location_and_uses_answer_as_name() -> None:
    resumed = "یه پروژه بساز — مسیر: D:\\ — پاسخ من: NeuroForge Studio Beta"
    plan = karen_planner.parse_intent(resumed, projects=[], agents=[], rooms=[], providers=[])
    assert plan["intent"] == "project.create"
    args: dict[str, Any] = plan["actions"][0]["args"]
    assert args.get("name") == "NeuroForge Studio Beta"
    assert str(args.get("drive_root") or "").upper().startswith("D:")
