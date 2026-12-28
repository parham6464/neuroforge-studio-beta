"""Regression tests: the word «پروژه» or a URL must not create a new project/folder by accident.

User report (Dec-28): in project rooms and personal chat, sending a link or saying «یه پروژه واسم بساز» /
«یه پروژه می‌خوام در این زمینه» created another folder/project. The user meant work inside the current
project. Only an unambiguous brand-new project request may create a project, and only from Karen's personal chat.
"""

from __future__ import annotations

import json
from pathlib import Path

from studio_backend import karen as karen_planner
from studio_backend.adapters.base import AdapterReply
from studio_backend.config import Settings
from studio_backend.store import KAREN_ID, StudioStore


def _settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path / "studio-data", token="test-token")


def _project_dir(settings: Settings) -> Path:
    root = Path(settings.data_dir).parent / "project"
    root.mkdir(parents=True, exist_ok=True)
    (root / "README.md").write_text("# project\n", encoding="utf-8")
    return root


def test_vague_project_mentions_and_urls_are_not_new_project_requests() -> None:
    base = {"projects": [{"id": "prj_1", "name": "MyLanding"}], "agents": [], "rooms": [], "providers": [], "integrations": []}
    team_room = {"id": "room_1", "name": "dev", "kind": "team", "category": "General"}
    for phrase in (
        "یه پروژه واسم بساز",
        "یه پروژه می‌خوام در این زمینه",
        "می‌خوام یه پروژه در این زمینه بساز",
        "تو همین پروژه یه صفحه درباره من بساز",
        "برای این پروژه یه صفحه بساز",
        "توی همین پروژه یه پروژه فروشگاهی بساز",
        "یه لینک فرستادم https://github.com/acme/project-create-studio",
        "اینو ببین https://example.com/new-project/create",
    ):
        assert not karen_planner.explicit_new_project_request(phrase), phrase
        plan = karen_planner.parse_intent(phrase, current_room=team_room, **base)
        assert plan.get("intent") != "project.create", (phrase, plan)
        assert all(item.get("action") != "project.create" for item in plan.get("actions") or []), (phrase, plan)

    # Explicit brand-new project requests are still recognised.
    for phrase, expected_name in (
        ("پروژه جدید به اسم Blog در درایو D بساز", "Blog"),
        ("یه پروژه تو D بساز به اسم MyShop", "MyShop"),
        ("یه پروژه بساز به اسم FallbackDemo", "FallbackDemo"),
        ("یه پروژه بساز تو درایو D اسمش scenario-landing", "scenario-landing"),
    ):
        assert karen_planner.explicit_new_project_request(phrase), phrase
        plan = karen_planner.parse_intent(phrase, current_room=team_room, **base)
        assert plan.get("intent") == "project.create", (phrase, plan)
        assert plan["actions"][0]["args"].get("name") == expected_name, (phrase, plan["actions"][0])

    # A URL never becomes a local path ("s://github.com/..." was extracted before the fix).
    assert karen_planner._extract_path("https://github.com/acme/project-create-studio") == ""
    assert karen_planner._extract_path("اینو ببین https://example.com/new-project/create") == ""


def test_model_project_create_guard_in_personal_and_project_rooms(tmp_path: Path, monkeypatch) -> None:
    settings = _settings(tmp_path)
    store = StudioStore(settings)
    project = store.create_project({"name": "Landing", "path": str(_project_dir(settings))})
    team_room = store.create_room(project["id"], {"name": "dev", "kind": "team", "category": "General", "agent_ids": [KAREN_ID]})
    personal_room = store.create_room(project["id"], {"name": "Direct: Karen", "kind": "personal", "category": "Direct", "agent_ids": [KAREN_ID]})
    monkeypatch.setenv("STUDIO_KAREN_AI_FIRST", "1")
    monkeypatch.setattr(store, "_karen_brain", lambda agent: ({"id": "prov_stub", "name": "Stub", "kind": "openai-compatible"}, "stub-model", ""))
    monkeypatch.setattr(store, "_call_auxiliary_model", lambda **kwargs: {"ok": True, "text": json.dumps({"mode": "actions", "actions": [{"action": "project.create", "args": {"name": "واسم"}, "title": "create"}], "reply": ""}), "latency_ms": 5})
    personal_plan = store._karen_turn_plan(store.get_room(personal_room["id"]), project, {"content": "یه پروژه واسم بساز", "id": "m1"})
    assert personal_plan is not None and personal_plan["mode"] == "work", personal_plan
    assert all(item.get("action") != "project.create" for item in personal_plan["actions"]), personal_plan

    # Same model decision in a project room talking about the current project: work, never a blocked answer.
    team_plan = store._karen_turn_plan(store.get_room(team_room["id"]), project, {"content": "توی همین پروژه یه صفحه درباره من بساز", "id": "m2"})
    assert team_plan is not None and team_plan["mode"] == "work", team_plan
    assert all(item.get("action") != "project.create" for item in team_plan["actions"]), team_plan

    # A clear new-project request from a project room still gets the personal-chat guidance.
    explicit_blocked = store._karen_turn_plan(store.get_room(team_room["id"]), project, {"content": "پروژه جدید به اسم Blocked در درایو D بساز", "id": "m3"})
    assert explicit_blocked is not None and explicit_blocked["mode"] == "answer", explicit_blocked
    assert "چت شخصی" in explicit_blocked["reply"], explicit_blocked
    assert all(item.get("action") != "project.create" for item in explicit_blocked["actions"])

    # An explicit new-project request from Karen's personal chat (including a clarification answer) stays allowed.
    for content in ("پروژه جدید به اسم NewOne در درایو D بساز", "یه پروژه بساز — پاسخ من: اسمش رو بذار landing"):
        allowed = store._karen_turn_plan(store.get_room(personal_room["id"]), project, {"content": content, "id": "m4"})
        assert allowed is not None and allowed["mode"] == "actions", (content, allowed)
        assert [item["action"] for item in allowed["actions"]] == ["project.create"], (content, allowed)

    # The model-assisted app-action fallback applies the same guard.
    proposed = store._propose_karen_actions(store._get_agent(KAREN_ID), store.get_room(personal_room["id"]), project, {"content": "یه پروژه واسم بساز"})
    assert proposed == [], proposed


def test_dispatch_with_vague_project_mention_or_url_creates_nothing(tmp_path: Path, monkeypatch) -> None:
    settings = _settings(tmp_path)
    store = StudioStore(settings)
    project_dir = _project_dir(settings)
    project = store.create_project({"name": "Landing", "path": str(project_dir)})
    team_room = store.create_room(project["id"], {"name": "dev", "kind": "team", "category": "General", "agent_ids": [KAREN_ID]})
    personal_room = store.create_room(project["id"], {"name": "Direct: Karen", "kind": "personal", "category": "Direct", "agent_ids": [KAREN_ID]})
    monkeypatch.setenv("STUDIO_KAREN_AI_FIRST", "0")  # deterministic path first, no hidden model action
    monkeypatch.setattr(store, "_neuroforge_advisory_for", lambda *args, **kwargs: {"ok": True, "compact": "", "mode": "ordinary-chat", "checks": {}})
    calls: list[str] = []

    def fake_model_reply(agent, room, project_arg, message, **kwargs):
        calls.append(str(message.get("content") or ""))
        return AdapterReply(text="در همین پروژه انجام می‌شود.", ok=True, action="super-agent", evidence={})

    monkeypatch.setattr(store, "_karen_model_reply", fake_model_reply)

    cases = [
        (team_room["id"], "تو همین پروژه یه صفحه درباره من بساز"),
        (personal_room["id"], "یه پروژه واسم بساز"),
        (personal_room["id"], "می‌خوام یه پروژه در این زمینه بساز"),
        (personal_room["id"], "یه لینک فرستادم https://github.com/acme/project-create-studio"),
    ]
    before_dirs = sorted(p.name for p in project_dir.iterdir())
    for room_id, text in cases:
        posted = store.post_message(room_id, {"content": text, "recipient_id": KAREN_ID, "dispatch": False})
        replies = store.dispatch_message(posted["id"])
        assert replies, (text, replies)
        assert any(item.get("sender_id") == KAREN_ID for item in replies), (text, replies)
    assert len(store.list_projects()) == 1, [item["name"] for item in store.list_projects()]
    assert sorted(p.name for p in project_dir.iterdir()) == before_dirs
    assert calls == [text for _, text in cases], calls
