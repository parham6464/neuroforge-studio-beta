from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from studio_backend import agent_avatars
from studio_backend import karen as karen_planner
from studio_backend.adapters import openai_compatible


def test_project_create_parses_d_drive_and_never_uses_appdata_default(store, sample_project: Path, monkeypatch) -> None:
    base = {"projects": [], "agents": [], "rooms": [], "providers": [], "integrations": []}
    plan1 = karen_planner.parse_intent("یه پروژه تو D بساز به اسم MyShop", **base)
    assert plan1["intent"] == "project.create" and plan1["actions"][0]["action"] == "project.create"
    args1 = plan1["actions"][0]["args"]
    assert args1.get("name") == "MyShop", args1
    assert str(args1.get("drive_root") or "").upper().startswith("D:"), args1

    plan2 = karen_planner.parse_intent("یه پروژه تو D بساز برای فلان چیز", **base)
    args2 = plan2["actions"][0]["args"]
    assert str(args2.get("drive_root") or "").upper().startswith("D:"), args2
    assert str(args2.get("name") or "").strip() not in {"", "D", "تو", "برای"}, args2

    plan3 = karen_planner.parse_intent("پروژه جدید به اسم Blog در درایو D بساز", **base)
    args3 = plan3["actions"][0]["args"]
    assert args3.get("name") == "Blog" and str(args3.get("drive_root") or "").upper().startswith("D:"), args3

    # Execution routes into the requested drive root (injected temp folder in tests), never into AppData.
    drive_root = sample_project.parent / "DriveD"
    drive_root.mkdir(exist_ok=True)
    monkeypatch.setattr(store, "_resolve_drive_root", lambda letter: drive_root if str(letter).upper().startswith("D") else None)
    host_project = store.create_project({"name": "Host", "path": str(sample_project)})
    host_room = store.create_room(host_project["id"], {"name": "Host room", "kind": "personal", "agent_ids": ["agt_karen"]})
    result = store._execute_karen_action(plan1["actions"][0], room=host_room, project=host_project, run_id=None, task_id=None, advisory=None, original_message="یه پروژه تو D بساز به اسم MyShop")
    assert result.get("ok") is True and result.get("waiting") is not True, result
    created = next(item for item in store.list_projects() if item["name"] == "MyShop")
    created_path = Path(created["path"]).resolve()
    assert created_path == (drive_root / "MyShop").resolve(), created_path
    assert store.settings.data_dir.resolve() not in created_path.parents, "project must not be created inside the app data folder"
    assert any("MyShop" in item["name"] or item["name"] == "startup" for item in store.list_rooms(created["id"]))

    # The description-only phrase also lands under the requested drive, not AppData.
    result2 = store._execute_karen_action(plan2["actions"][0], room=host_room, project=host_project, run_id=None, task_id=None, advisory=None, original_message="یه پروژه تو D بساز برای فلان چیز")
    assert result2.get("ok") is True, result2
    new_paths = [Path(item["path"]).resolve() for item in store.list_projects() if item["name"] not in {"Host", "MyShop"}]
    assert new_paths and all(drive_root.resolve() in path.parents for path in new_paths), new_paths
    assert all(store.settings.data_dir.resolve() not in path.parents for path in new_paths)

    # A drive that does not exist asks the user instead of silently falling back to AppData.
    monkeypatch.setattr(store, "_resolve_drive_root", lambda letter: None)
    before = len(store.list_projects())
    missing = store._execute_karen_action(
        {"action": "project.create", "args": {"name": "Ghost", "path": "", "drive_root": "Z:\\"}},
        room=host_room, project=host_project, run_id=None, task_id=None, advisory=None, original_message="پروژه Ghost را روی Z بساز",
    )
    assert missing.get("waiting") is True, missing
    assert len(store.list_projects()) == before


def test_agent_avatar_defaults_validation_and_update(client, sample_project: Path) -> None:
    store = client.app.state.store
    assert "karen" in agent_avatars.AVATAR_IDS and len(agent_avatars.AVATAR_IDS) >= 6
    designer = client.post("/api/agents", json={"name": "Design Bot", "role": "UI/UX Designer", "provider_id": "prov-openai", "engine": "openai-compatible", "model": "gpt-4.1-mini"})
    assert designer.status_code == 200, designer.text
    designer_agent = designer.json()
    assert designer_agent["avatar"] == "designer", designer_agent.get("avatar")
    explicit = client.post("/api/agents", json={"name": "Ops Bot", "role": "Engineer", "avatar": "ops", "provider_id": "prov-openai", "engine": "openai-compatible", "model": "gpt-4.1-mini"})
    assert explicit.status_code == 200, explicit.text
    assert explicit.json()["avatar"] == "ops" and explicit.json()["config"]["avatar"] == "ops"
    invalid = client.post("/api/agents", json={"name": "Bad Avatar", "role": "Developer", "avatar": "not-a-real-avatar", "provider_id": "prov-openai", "engine": "openai-compatible", "model": "gpt-4.1-mini"})
    assert invalid.status_code == 400, invalid.text
    qa = store.create_agent({"name": "Quality Bot", "role": "QA Engineer", "provider_id": "prov-openai", "engine": "openai-compatible", "model": "gpt-4.1-mini"})
    assert qa["avatar"] == "tester"
    backend = store.create_agent({"name": "API Bot", "role": "Backend Developer", "provider_id": "prov-openai", "engine": "openai-compatible", "model": "gpt-4.1-mini"})
    assert backend["avatar"] == "builder"
    patched = client.patch(f"/api/agents/{designer_agent['id']}", json={"avatar": "architect"})
    assert patched.status_code == 200, patched.text
    assert patched.json()["avatar"] == "architect"
    listed = {item["id"]: item for item in client.get("/api/agents").json()}
    assert listed[designer_agent["id"]]["avatar"] == "architect"
    assert listed["agt_karen"]["avatar"] == "karen"
    assert listed["agt_karen"]["avatar_url"] == "/avatars/karen.svg"


def test_direct_room_is_global_and_repairs_membership(store, sample_project: Path) -> None:
    project = store.create_project({"name": "Direct Project", "path": str(sample_project)})
    agent = store.create_agent({"name": "Second Agent", "role": "Reviewer", "provider_id": "prov-openai", "engine": "openai-compatible", "model": "gpt-4.1-mini"})
    started = time.perf_counter()
    repaired = store.ensure_direct_room(agent["id"], project["id"])
    first_call = time.perf_counter() - started
    assert first_call < 3.0, f"the first ensure_direct_room (creates the hidden direct project) took {first_call:.2f}s"
    # One personal chat per agent, in the hidden direct project, never under a work project.
    assert repaired["project_id"] != project["id"]
    assert [item["id"] for item in repaired["agents"]] == [agent["id"]]
    assert repaired["agents"][0]["avatar"] == "guardian"
    started = time.perf_counter()
    again = store.ensure_direct_room(agent["id"], project["id"])
    elapsed = time.perf_counter() - started
    assert elapsed < 0.6, f"ensure_direct_room took {elapsed:.2f}s"
    assert again["id"] == repaired["id"] and [item["id"] for item in again["agents"]] == [agent["id"]]
    # Stale extra members (e.g. Karen left in a personal room) are cleaned up for a true per-agent chat.
    store.assign_room_agents(repaired["id"], ["agt_karen", agent["id"]])
    cleaned = store.ensure_direct_room(agent["id"], project["id"])
    assert [item["id"] for item in cleaned["agents"]] == [agent["id"]]


def test_consultant_auto_skips_simple_and_prefers_claude_for_complex_work(client, sample_project: Path, monkeypatch) -> None:
    store = client.app.state.store
    main_provider = store.create_provider({"name": "Main Mock", "kind": "openai-compatible", "base_url": "http://127.0.0.1:9/v1", "models": ["main-model"], "config": {"default_model": "main-model", "key_optional": True}})
    claude_provider = store.create_provider({"name": "Claude Proxy", "kind": "openai-compatible", "base_url": "http://127.0.0.1:9/v2", "models": ["fast-small", "claude-sonnet-5-5", "claude-haiku-5-5"], "config": {"default_model": "claude-sonnet-5-5", "key_optional": True}})
    normalized = store._normalize_consultant_config({"enabled": True, "auto": True})
    assert normalized and normalized["enabled"] is True and normalized.get("auto") is True
    assert normalized.get("prefer_claude") is True
    created = store.create_agent({
        "name": "Auto Consultant Agent",
        "role": "Backend Developer",
        "provider_id": main_provider["id"],
        "engine": "openai-compatible",
        "model": "main-model",
        "config": {"consultant": {"enabled": True, "auto": True}},
    })
    agent = store._get_agent(created["id"])
    assert agent["config"]["consultant"]["auto"] is True
    project = store.create_project({"name": "Consultant Project", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "Consultant Room", "kind": "team", "agent_ids": [agent["id"]]})
    calls: list[dict[str, Any]] = []

    def fake_chat(provider, *, model, messages, timeout=90, max_tokens=None, api_key=None, session_id=None):
        calls.append({"provider": provider.get("id"), "model": model, "messages": messages, "max_tokens": max_tokens})
        if model == "main-model":
            return {"ok": True, "text": "Main work completed.", "model": model, "latency_ms": 5, "usage": {"prompt_tokens": 40, "completion_tokens": 10}}
        return {"ok": True, "text": "- RISK: verify input validation\n- TEST: add an auth regression test\n- CHECKPOINT: run pytest", "model": model, "latency_ms": 7, "usage": {"prompt_tokens": 30, "completion_tokens": 18}}

    monkeypatch.setattr(openai_compatible, "chat_completion", fake_chat)
    simple_message = {"id": "m-simple", "content": "سلام، خوبی؟", "sender_type": "user", "kind": "message"}
    simple_meta = store._agent_consultant_check(agent, room, project, simple_message, {"model_user_prompt": "سلام، خوبی؟"}, advisory={"compact": "NF", "mode": "report"})
    assert not calls, "auto consultant must not spend a model call on a simple greeting"
    assert simple_meta is None or simple_meta.get("used") is False

    complex_message = store.post_message(room["id"], {"content": "این API احراز هویت را پیاده‌سازی کن و تست امنیتش را بنویس", "recipient_id": agent["id"], "dispatch": False})
    reply = store._invoke_agent(agent, room, project, complex_message, run_id=None, advisory={"ok": True, "compact": "NF-AUTH", "mode": "full_engineering", "gate": "INCOMPLETE", "checks": {"plan": True, "analyze": True}})
    assert reply.ok is True and reply.text == "Main work completed."
    assert len(calls) == 2, calls
    consultant_call, main_call = calls
    assert consultant_call["model"] == "claude-sonnet-5-5" and consultant_call["provider"] == claude_provider["id"]
    assert main_call["model"] == "main-model"
    consultant_meta = reply.evidence.get("consultant") or {}
    assert consultant_meta.get("used") is True and consultant_meta.get("auto") is True
    assert consultant_meta.get("model") == "claude-sonnet-5-5"
    main_prompt = "\n".join(str(item.get("content") or "") for item in main_call["messages"])
    assert "[Silent consultant guidance" in main_prompt and "RISK: verify input validation" in main_prompt and "TEST: add an auth regression test" in main_prompt
