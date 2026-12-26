from __future__ import annotations

from pathlib import Path

import pytest
from studio_backend import karen as karen_planner
from studio_backend.store import StudioStore


def _plan(message: str, projects: list[dict], current_room: dict | None = None) -> dict:
    return karen_planner.parse_intent(message, projects=projects, agents=[], rooms=[], providers=[], current_room=current_room)


def _room(store: StudioStore, sample_project: Path) -> tuple[dict, dict]:
    project = store.create_project({"name": "Portfolio", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "Room", "kind": "team", "category": "General", "agent_ids": ["agt_karen"]})
    return project, room


def test_rename_phrasings_plan_a_project_update() -> None:
    projects = [{"id": "prj_1", "name": "Portfolio", "path": "C:/x"}]
    for message in (
        "اسم پروژه Portfolio رو بذار landing",
        "نام پروژه Portfolio را به landing تغییر بده",
        "اسم پروژه Portfolio رو عوض کن بذار landing",
        "پروژه Portfolio رو rename کن به landing",
        "اسم پروژه Portfolio بشه landing",
        "اسم پروژه Portfolio رو تغییر بده به landing",
    ):
        plan = _plan(message, projects)
        assert plan["intent"] == "project.update", (message, plan)
        assert plan["actions"][0]["action"] == "project.update", (message, plan)
        assert plan["actions"][0]["args"] == {"project_id": "prj_1", "name": "landing"}, (message, plan)


def test_rename_without_a_new_name_asks_for_it() -> None:
    plan = _plan("اسم پروژه Portfolio رو تغییر بده", [{"id": "prj_1", "name": "Portfolio"}])
    assert plan["actions"][0]["action"] == "clarify"


def test_rename_in_a_personal_room_without_a_project_asks_which_project() -> None:
    plan = _plan("اسم پروژه رو بذار landing", [{"id": "prj_1", "name": "Portfolio"}], current_room={"kind": "personal", "category": "Direct"})
    assert plan["actions"][0]["action"] == "clarify"
    assert "Portfolio" in plan["actions"][0]["args"]["question"]


def test_create_request_is_not_a_rename() -> None:
    plan = _plan("یه پروژه بساز به اسم landing", [{"id": "prj_1", "name": "Portfolio"}])
    assert plan["intent"] == "project.create"


def test_executor_renames_by_name_and_reports_old_and_new(store: StudioStore, sample_project: Path) -> None:
    project, room = _room(store, sample_project)
    result = store._execute_karen_action({"action": "project.update", "args": {"project_id": "Portfolio", "name": "landing"}}, room=room, project=project, run_id=None, task_id=None, advisory=None)
    assert result["ok"] is True
    assert "Portfolio" in result["text"] and "landing" in result["text"]
    assert store.get_project(project["id"])["name"] == "landing"


def test_executor_rejects_a_location_as_the_new_name(store: StudioStore, sample_project: Path) -> None:
    project, room = _room(store, sample_project)
    result = store._execute_karen_action({"action": "project.update", "args": {"project_id": project["id"], "name": "تو درایو D"}}, room=room, project=project, run_id=None, task_id=None, advisory=None)
    assert result["ok"] is False
    assert store.get_project(project["id"])["name"] == "Portfolio"


def test_executor_reports_an_unknown_project(store: StudioStore, sample_project: Path) -> None:
    project, room = _room(store, sample_project)
    with pytest.raises(ValueError):
        store._execute_karen_action({"action": "project.update", "args": {"project_id": "Nope", "name": "landing"}}, room=room, project=project, run_id=None, task_id=None, advisory=None)
    assert store.get_project(project["id"])["name"] == "Portfolio"


def test_rename_through_a_chat_turn_uses_the_room_project(store: StudioStore, sample_project: Path) -> None:
    project, room = _room(store, sample_project)
    message = store.post_message(room["id"], {"content": "اسم پروژه رو بذار landing", "dispatch": False})
    store.dispatch_message(message["id"])
    assert store.get_project(project["id"])["name"] == "landing"
    assert not any((item.get("artifact") or {}).get("action") == "team-dispatch" for item in store.list_messages(room["id"], limit=50))
