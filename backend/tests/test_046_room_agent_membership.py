"""Regression tests for room membership of team agents (Dec-27 follow-up).

The user worked with the whole team in the ``startup`` room under
``Neuroforge-Studio-landing``, but Edit Room showed only Karen checked and the
right "Active Agents" panel never followed the selected room.

Root causes covered here:
* older builds broadcast messages to all agents and later replaced an
  internal-only ``room_agents`` list with Karen, so team agents had messages in
  the room while missing from its membership (one-time backfill);
* explicit team delegation wakes specialists who were not assigned to the room
  yet, so a team/task room's roster must gain the assigned workers - while
  run-scoped @mentions and personal/Direct chats must never change membership.
"""

from __future__ import annotations

import json
from pathlib import Path

from studio_backend.adapters.base import AdapterReply
from studio_backend.config import Settings
from studio_backend.store import StudioStore

MIGRATION_KEY = "migration_room_agents_from_participation_v1"


def _settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path / "studio-data", token="test-token")


def _make_project(settings: Settings) -> Path:
    root = Path(settings.data_dir).parent / "project"
    root.mkdir(parents=True, exist_ok=True)
    (root / "README.md").write_text("# room membership\n", encoding="utf-8")
    return root


def _create_agents(store: StudioStore, *names: str) -> list[dict]:
    created = []
    for name in names:
        created.append(
            store.create_agent(
                {
                    "name": name,
                    "role": f"{name} role",
                    "provider_id": "prov-openai",
                    "engine": "openai-compatible",
                    "model": "gpt-4.1-mini",
                }
            )
        )
    return created


def _set_room_members(store: StudioStore, room_id: str, agent_ids: list[str]) -> None:
    store.db.execute("DELETE FROM room_agents WHERE room_id = ?", (room_id,))
    for agent_id in agent_ids:
        store.db.execute("INSERT OR IGNORE INTO room_agents (room_id,agent_id) VALUES (?,?)", (room_id, agent_id))


def _legacy_message(store: StudioStore, room: dict, sender_type: str, sender_id: str | None, sender_name: str) -> None:
    """Insert a historical message the way an older build stored it (no membership side effects)."""
    store.db.execute(
        "INSERT INTO messages (id,room_id,session_id,sender_type,sender_id,sender_name,recipient_id,kind,content,artifact_json,requires_response,created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            f"msg_legacy_{room['id']}_{sender_id or sender_type}_{abs(hash((room['id'], sender_id, sender_name))) % 100000}",
            room["id"],
            room["active_session_id"],
            sender_type,
            sender_id,
            sender_name,
            "all",
            "message",
            "historical work in this room",
            "null",
            0,
            "2026-12-26T09:32:38+00:00",
        ),
    )


def test_upgrade_backfills_team_room_agents_who_worked_there_once(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    store = StudioStore(settings)
    project = store.create_project({"name": "Neuroforge-Studio-landing", "path": str(_make_project(settings))})
    backend, frontend, qa = _create_agents(store, "Backend Dev", "Frontend Dev", "QA Engineer")
    team_room = store.create_room(
        project["id"],
        {
            "name": "startup",
            "kind": "team",
            "category": "General",
            "agent_ids": ["agt_karen", backend["id"], frontend["id"], qa["id"]],
        },
    )
    personal_room = store.create_room(
        project["id"],
        {"name": "Direct: Karen", "kind": "personal", "category": "Direct", "agent_ids": ["agt_karen"]},
    )
    # The old build left the team room with only Karen and recorded agent replies from the team.
    _set_room_members(store, team_room["id"], ["agt_karen"])
    _set_room_members(store, personal_room["id"], ["agt_karen"])
    _legacy_message(store, team_room, "agent", backend["id"], backend["name"])
    _legacy_message(store, team_room, "agent", frontend["id"], frontend["name"])
    _legacy_message(store, team_room, "agent", "agt_core", "NeuroForge Core")
    _legacy_message(store, personal_room, "agent", frontend["id"], frontend["name"])
    store.db.execute("DELETE FROM app_settings WHERE key = ?", (MIGRATION_KEY,))

    # Next start (the upgraded app) restores the visible teammates who actually worked in the team room.
    upgraded = StudioStore(settings)
    members = {agent["id"] for agent in upgraded.get_room(team_room["id"])["agents"]}
    assert members == {"agt_karen", backend["id"], frontend["id"]}
    assert "agt_core" not in members, "internal advisory agents must never appear in room membership"
    assert qa["id"] not in members, "agents with no participation must not be added"
    direct_members = {agent["id"] for agent in upgraded.get_room(personal_room["id"])["agents"]}
    assert direct_members == {"agt_karen"}, "personal/direct rooms keep their single assigned agent"
    assert upgraded.get_setting(MIGRATION_KEY), "the one-time migration marker must be stored"

    # A later deliberate removal must survive restarts (the backfill does not keep re-adding removed agents).
    upgraded.assign_room_agents(team_room["id"], ["agt_karen", backend["id"]])
    reopened = StudioStore(settings)
    assert {agent["id"] for agent in reopened.get_room(team_room["id"])["agents"]} == {"agt_karen", backend["id"]}


TEAM_REQUEST = "با همه ایجنت‌هات این پروژه را بررسی و کامل کنید"
FULL_TEAM_REQUEST = "با تیم کامل، وب‌سایت فروشگاه را با Django و React پیاده‌سازی کنید، تست‌ها و امنیت ورود را هم بررسی کنید"


def test_explicit_team_delegation_uses_only_agents_already_in_the_room(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    store = StudioStore(settings)
    project = store.create_project({"name": "Landing", "path": str(_make_project(settings))})
    specs = [
        ("معمار نرم‌افزار", "Software Architect", "معماری نرم‌افزار و قراردادهای API"),
        ("توسعه‌دهنده بک‌اند", "Backend Developer", "پیاده‌سازی Django و API"),
        ("توسعه‌دهنده فرانت‌اند", "Frontend Developer", "پیاده‌سازی React و رابط کاربری"),
        ("مهندس تست و کیفیت", "QA Engineer", "نوشتن تست pytest و تأیید کیفیت"),
    ]
    agents = [
        store.create_agent(
            {
                "name": name,
                "role": role,
                "provider_id": "prov-openai",
                "engine": "openai-compatible",
                "model": "gpt-4.1-mini",
                "config": {"instruction": instruction},
            }
        )
        for name, role, instruction in specs
    ]
    architect, backend, frontend, qa = agents
    # The room has three agents (Karen + two specialists); architect and QA exist globally but are NOT in the room.
    room_members = ["agt_karen", backend["id"], frontend["id"]]
    team_room = store.create_room(
        project["id"],
        {"name": "startup", "kind": "team", "category": "General", "agent_ids": room_members},
    )
    personal_room = store.create_room(
        project["id"],
        {"name": "Direct: Karen", "kind": "personal", "category": "Direct", "agent_ids": ["agt_karen"]},
    )

    def fake_advisory(project_arg, request_text, **kwargs):
        return {"ok": True, "compact": "NF-TEAM-PLAN", "mode": "full_engineering", "gate": "INCOMPLETE", "checks": {"plan": True}, "errors": []}

    def fake_invoke(agent, room_arg, project_arg, message_arg, **kwargs):
        return AdapterReply(text=f"{agent['name']} finished", ok=True, action="chat", evidence={})

    store._neuroforge_advisory_for = fake_advisory
    store._invoke_agent = fake_invoke

    # A run-scoped @mention reply by a non-member must not change durable room membership.
    store._insert_message(
        team_room["id"],
        sender_type="agent",
        sender_id=qa["id"],
        sender_name=qa["name"],
        recipient_id="all",
        kind="message",
        content="mentioned helper reply",
        requires_response=False,
        timeline=False,
    )
    assert [agent["id"] for agent in store.get_room(team_room["id"])["agents"]] == room_members

    # "Work with all your agents" in a room means the agents already in that room: no global agent is pulled in.
    posted = store.post_message(team_room["id"], {"content": TEAM_REQUEST, "recipient_id": "agt_karen", "dispatch": False})
    store.dispatch_message(posted["id"])
    run = next(item for item in store.list_runs(room_id=team_room["id"]) if item.get("trigger_message_id") == posted["id"])
    assignments = ((run.get("meta") or {}).get("team_orchestration") or {}).get("assignments") or []
    worker_ids = {str(item["agent_id"]) for item in assignments}
    assert worker_ids == {backend["id"], frontend["id"]}, assignments
    assert architect["id"] not in worker_ids and qa["id"] not in worker_ids
    team_members = {agent["id"] for agent in store.get_room(team_room["id"])["agents"]}
    assert team_members == set(room_members), "team delegation must not add other agents to the room"
    # Internal advisory agents never become room members.
    assert not (team_members & {"agt_core", "agt_reviewer", "agt_scout"})

    # A personal/Direct chat has no project roster, so the same explicit team request may use global specialists,
    # but it still stays run-scoped: no durable membership changes.
    direct_posted = store.post_message(personal_room["id"], {"content": FULL_TEAM_REQUEST, "recipient_id": "agt_karen", "dispatch": False})
    store.dispatch_message(direct_posted["id"])
    direct_run = next(item for item in store.list_runs(room_id=personal_room["id"]) if item.get("trigger_message_id") == direct_posted["id"])
    direct_assignments = ((direct_run.get("meta") or {}).get("team_orchestration") or {}).get("assignments") or []
    assert len(direct_assignments) >= 2, direct_assignments
    assert {agent["id"] for agent in store.get_room(personal_room["id"])["agents"]} == {"agt_karen"}
    # The room list endpoint (used by the Workspace edit modal and inspector) returns the same team roster.
    listed = {room["id"]: room for room in store.list_rooms(project["id"])}
    assert {agent["id"] for agent in listed[team_room["id"]]["agents"]} == team_members


def test_model_team_plan_is_clamped_to_room_members(tmp_path: Path, monkeypatch) -> None:
    settings = _settings(tmp_path)
    store = StudioStore(settings)
    project = store.create_project({"name": "Small Room", "path": str(_make_project(settings))})
    backend, frontend, qa = _create_agents(store, "Backend Dev", "Frontend Dev", "QA Engineer")
    room = store.create_room(
        project["id"],
        {"name": "three-agents", "kind": "team", "category": "General", "agent_ids": ["agt_karen", backend["id"], frontend["id"]]},
    )
    monkeypatch.setenv("STUDIO_KAREN_AI_FIRST", "1")
    monkeypatch.setattr(store, "_karen_brain", lambda agent: ({"id": "prov_stub", "name": "Stub", "kind": "openai-compatible"}, "stub-model", ""))

    # The model lists a global agent outside the room plus one room member: only the room member survives.
    answer = json.dumps({"mode": "team", "team": {"agents": ["Backend Dev", "QA Engineer"], "brief": "do it"}, "project_id": project["id"], "reply": ""})
    monkeypatch.setattr(store, "_call_auxiliary_model", lambda **kwargs: {"ok": True, "text": answer, "latency_ms": 5})
    plan = store._karen_turn_plan(store.get_room(room["id"]), project, {"content": TEAM_REQUEST, "id": "m1"})
    assert plan is not None and plan["mode"] == "team"
    assert plan["team"]["agent_ids"] == [backend["id"]]

    # The model names only non-room agents: the room-scoped deterministic fallback fills the team from the room.
    answer = json.dumps({"mode": "team", "team": {"agents": ["QA Engineer"], "brief": "do it"}, "project_id": project["id"], "reply": ""})
    monkeypatch.setattr(store, "_call_auxiliary_model", lambda **kwargs: {"ok": True, "text": answer, "latency_ms": 5})
    current_room = store.get_room(room["id"])
    message = {"id": "m2", "content": TEAM_REQUEST, "room_id": room["id"], "recipient_id": "all"}
    plan = store._karen_turn_plan(current_room, project, message)
    assert plan is not None and plan["mode"] == "team" and plan["team"]["agent_ids"] == []
    built = store._build_team_delegation_plan(current_room, project, message, current_room["agents"], turn_plan=plan)
    assert built is not None
    worker_ids = {item["agent_id"] for item in built["assignments"]}
    assert worker_ids == {backend["id"], frontend["id"]}, built["assignments"]
    assert {agent["id"] for agent in store.get_room(room["id"])["agents"]} == {"agt_karen", backend["id"], frontend["id"]}
