from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
from studio_backend import cli_scenarios
from studio_backend.store import StudioStore

TERMINAL = {"completed", "failed", "cancelled", "waiting_input"}


def _wait_for(fn, timeout: float = 40.0, interval: float = 0.05):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = fn()
        if value:
            return value
        time.sleep(interval)
    return fn()


def _run_for(store: StudioStore, room_id: str, message_id: str) -> dict[str, Any] | None:
    return next((run for run in store.list_runs(room_id=room_id, limit=40) if run.get("trigger_message_id") == message_id), None)


def _turn(store: StudioStore, room: dict[str, Any], text: str, *, timeout: float = 40.0) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    message = store.post_message(room["id"], {"content": text})
    run = _wait_for(lambda: (lambda item: item if item and str(item.get("status")) in TERMINAL else None)(_run_for(store, room["id"], message["id"])), timeout)
    messages = store.list_messages(room["id"], limit=300)
    ids = [item["id"] for item in messages]
    return run, (messages[ids.index(message["id"]) + 1:] if message["id"] in ids else [])


def _team_dispatches(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [item for item in messages if (item.get("artifact") or {}).get("action") == "team-dispatch"]


@pytest.fixture()
def ai_store(store: StudioStore, sample_project: Path, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("STUDIO_KAREN_AI_FIRST", "1")
    drive_root = tmp_path / "drive-d"
    drive_root.mkdir()
    monkeypatch.setenv("STUDIO_DRIVE_ROOTS", f"D={drive_root}")
    stub = cli_scenarios.StubModelServer().start()
    provider = store.create_provider({"name": "Stub model", "kind": "openai-compatible", "base_url": stub.base_url, "models": [stub.model], "config": {"key_optional": True, "default_model": stub.model}})
    store.set_karen_brain(provider["id"], stub.model)
    store._neuroforge_advisory_for = lambda *args, **kwargs: {"ok": True, "compact": "NF", "mode": "full_engineering", "gate": "INCOMPLETE", "checks": {"plan": True}}
    project = store.create_project({"name": "Portfolio", "path": str(sample_project)})
    workers = [
        store.create_agent({"name": name, "role": role, "provider_id": provider["id"], "engine": "openai-compatible", "model": stub.model, "config": {"instruction": role}})
        for name, role in (("طراح UI/UX", "UI/UX Designer"), ("توسعه‌دهنده بک‌اند", "Backend Developer"), ("مهندس تست", "QA Engineer"))
    ]
    room = store.create_room(project["id"], {"name": "Team", "kind": "team", "category": "General", "agent_ids": ["agt_karen", *[item["id"] for item in workers]]})
    direct = store.ensure_direct_room("agt_karen", project["id"])
    try:
        yield {"store": store, "stub": stub, "project": project, "room": room, "direct": direct, "workers": workers, "provider": provider, "drive_root": drive_root}
    finally:
        stub.stop()


def test_rename_is_a_direct_action_not_a_team_run(ai_store) -> None:
    store, stub, project, room = ai_store["store"], ai_store["stub"], ai_store["project"], ai_store["room"]
    stub.add_rule(r"تغییرش بده", {"mode": "actions", "reply": "نام پروژه عوض شد.", "actions": [{"action": "project.update", "args": {"project_id": project["id"], "name": "neuroforge-studio-landing"}, "title": "rename"}]})

    run, messages = _turn(store, room, "خب الان تغییرش بده تو قسمت پروژه ها")

    assert store.get_project(project["id"])["name"] == "neuroforge-studio-landing"
    assert _team_dispatches(messages) == [], "a rename must never start a team run"
    assert not (run or {}).get("meta", {}).get("team_orchestration")
    assert (run or {}).get("meta", {}).get("karen_turn_plan", {}).get("mode") == "actions"
    assert stub.calls_of("planner"), "the model must decide the turn"
    assert not stub.calls_of("worker")


def test_create_project_uses_model_name_and_drive(ai_store) -> None:
    store, stub, room, drive_root = ai_store["store"], ai_store["stub"], ai_store["direct"], ai_store["drive_root"]
    stub.add_rule(r"پروژه بساز", {"mode": "actions", "actions": [{"action": "project.create", "args": {"name": "neuroforge-studio-landing", "drive_root": "D:\\"}, "title": "create"}]})

    run, _messages = _turn(store, room, "یه پروژه بساز تو درایو D اسمش neuroforge-studio-landing")

    created = [item for item in store.list_projects() if item["name"] == "neuroforge-studio-landing"]
    assert len(created) == 1, [item["name"] for item in store.list_projects()]
    assert Path(created[0]["path"]).parent == drive_root.resolve()
    assert (run or {}).get("status") == "completed"


def test_location_answer_never_becomes_a_name(ai_store) -> None:
    store, stub, room = ai_store["store"], ai_store["stub"], ai_store["direct"]
    stub.add_rule(r"درایو D", {"mode": "actions", "actions": [{"action": "project.create", "args": {"name": "تو درایو D"}, "title": "create"}]})

    run, _messages = _turn(store, room, "یه پروژه بساز تو درایو D")

    assert not any(item["name"] == "تو درایو D" for item in store.list_projects())
    assert (run or {}).get("status") == "waiting_input"
    waiting = store.list_interactions(room_id=room["id"], status="waiting")
    assert waiting and "اسم" in str(waiting[0].get("prompt") or "")


def test_model_can_ask_for_a_name_and_use_an_unexpected_answer(ai_store) -> None:
    store, stub, room = ai_store["store"], ai_store["stub"], ai_store["direct"]
    stub.add_rule(r"یه پروژه بساز", {"mode": "ask", "question": "اسم پروژهٔ جدید را چه بگذارم؟"})

    run, _messages = _turn(store, room, "یه پروژه بساز")
    assert (run or {}).get("status") == "waiting_input"
    waiting = store.list_interactions(room_id=room["id"], status="waiting")
    assert len(waiting) == 1

    stub.add_rule(r"پاسخ من", {"mode": "actions", "actions": [{"action": "project.create", "args": {"name": "landing", "drive_root": "D:\\"}, "title": "create"}]})
    store.respond_interaction(waiting[0]["id"], response="اسمش رو بذار landing")
    follow_up = _wait_for(lambda: next((item for item in store.list_runs(room_id=room["id"], limit=40) if item["id"] != (run or {}).get("id") and str(item.get("status")) in TERMINAL), None))

    assert follow_up is not None
    assert any(item["name"] == "landing" for item in store.list_projects()), [item["name"] for item in store.list_projects()]


def test_model_decides_team_only_when_asked(ai_store) -> None:
    store, stub, project, room = ai_store["store"], ai_store["stub"], ai_store["project"], ai_store["room"]
    stub.add_rule(r"با تیم", {"mode": "team", "team": {"agents": ["طراح UI/UX", "توسعه‌دهنده بک‌اند"], "brief": "یک صفحهٔ فرود بسازید"}, "project_id": project["id"]})

    run, messages = _turn(store, room, "یه صفحهٔ فرود بساز با تیم")

    dispatches = _team_dispatches(messages)
    assert len(dispatches) == 1
    names = {item["agent_name"] for item in dispatches[0]["artifact"]["evidence"]["assignments"]}
    assert names == {"طراح UI/UX", "توسعه‌دهنده بک‌اند"}, names
    assert len(stub.calls_of("worker")) == 2
    assert stub.calls_of("lead")
    assert (run or {}).get("meta", {}).get("team_orchestration", {}).get("assignments")


def test_management_question_is_answered_not_dispatched(ai_store) -> None:
    store, stub, room = ai_store["store"], ai_store["stub"], ai_store["room"]
    stub.add_rule(r"چرا بین بقیه پخش", {"mode": "answer", "reply": "حق با شماست؛ تغییر نام یک کار مستقیم است و نباید بین ایجنت‌ها پخش شود."})

    run, messages = _turn(store, room, "اسم پروژه رو گفتم تغییر بده چرا بین بقیه پخش میکنی کار 2 ثانیست")

    assert _team_dispatches(messages) == []
    assert any("حق با شماست" in str(item.get("content") or "") for item in messages)
    assert (run or {}).get("meta", {}).get("karen_turn_plan", {}).get("mode") == "answer"
    assert not stub.calls_of("worker")


def test_invalid_model_reply_falls_back_to_the_deterministic_planner(ai_store) -> None:
    store, stub, room = ai_store["store"], ai_store["stub"], ai_store["direct"]
    stub.add_rule(r"پروژه بساز", "I am not JSON at all")

    run, _messages = _turn(store, room, "یه پروژه بساز به اسم Demo")

    assert stub.calls_of("planner"), "the planner must have been tried"
    assert any(item["name"] == "Demo" for item in store.list_projects())
    assert not (run or {}).get("meta", {}).get("karen_turn_plan")


def test_no_model_uses_the_deterministic_path(store: StudioStore, sample_project: Path, monkeypatch) -> None:
    monkeypatch.setenv("STUDIO_KAREN_AI_FIRST", "1")
    store.db.execute("UPDATE agents SET provider_id = 'prov-neuroforge', model = 'neuroforge' WHERE id = 'agt_karen'")
    store.db.execute("UPDATE agents SET config_json = ? WHERE id = 'agt_karen'", ('{"builtin": true, "super": true, "persona": "karen", "brain_provider_id": "prov-neuroforge"}',))
    project = store.create_project({"name": "Portfolio", "path": str(sample_project)})
    room = store.ensure_direct_room("agt_karen", project["id"])

    run, _messages = _turn(store, room, "یه پروژه بساز به اسم Demo")

    assert any(item["name"] == "Demo" for item in store.list_projects())
    assert not (run or {}).get("meta", {}).get("karen_turn_plan")
