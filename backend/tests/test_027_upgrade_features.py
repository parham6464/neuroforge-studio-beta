from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from studio_backend import goal_support
from studio_backend import karen as karen_planner
from studio_backend.adapters.base import AdapterReply
from studio_backend.config import Settings


def _wait_for(fn, timeout: float = 8.0, interval: float = 0.05):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = fn()
        if value:
            return value
        time.sleep(interval)
    raise AssertionError(f"Condition not met within {timeout}s")


def _create_project_room(client: TestClient, sample_project: Path, *, name: str, room_name: str, agent_ids: list[str] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    project = client.post("/api/projects", json={"name": name, "path": str(sample_project)}).json()
    room = client.post(
        f"/api/projects/{project['id']}/rooms",
        json={"name": room_name, "kind": "team", "category": "General", "agent_ids": agent_ids or ["agt_karen"]},
    ).json()
    return project, room


def _stub_advisory(monkeypatch, store) -> None:
    monkeypatch.setattr(store, "_neuroforge_advisory_for", lambda *args, **kwargs: {"ok": False, "error": "stub advisory skipped for deterministic test"})


def _pairing_id(client: TestClient) -> str:
    return client.get("/api/mobile").json()["pairing"]["id"]


def test_consultant_max_tokens_is_10000(client: TestClient) -> None:
    store = client.app.state.store
    payload = {"consultant": {"enabled": True, "provider_id": "prov-opencode", "model": "opencode-go/demo", "max_tokens": 12000}}
    patched = client.patch("/api/agents/agt_karen", json=payload)
    assert patched.status_code == 200, patched.text
    assert patched.json()["config"]["consultant"]["max_tokens"] == 10000
    huge = client.patch("/api/agents/agt_karen", json={"consultant": {**payload["consultant"], "max_tokens": 999999}})
    assert huge.status_code == 200 and huge.json()["config"]["consultant"]["max_tokens"] == 10000
    low = client.patch("/api/agents/agt_karen", json={"consultant": {**payload["consultant"], "max_tokens": 12}})
    assert low.status_code == 200 and low.json()["config"]["consultant"]["max_tokens"] == 64
    assert store._normalize_consultant_config({"enabled": True, "provider_id": "prov-opencode", "model": "demo", "max_tokens": 50000})["max_tokens"] == 10000
    created = client.post(
        "/api/agents",
        json={
            "name": "Consultant Limit Probe",
            "provider_id": "prov-opencode",
            "engine": "opencode",
            "model": "opencode-go/demo",
            "role": "Developer",
            "config": {"consultant": {"enabled": True, "provider_id": "prov-opencode", "model": "opencode-go/demo", "max_tokens": 15000}},
        },
    )
    assert created.status_code == 200, created.text
    assert created.json()["config"]["consultant"]["max_tokens"] == 10000
    client.patch("/api/agents/agt_karen", json={"consultant": {"enabled": False}})
    client.delete(f"/api/agents/{created.json()['id']}")


def test_message_pagination_attachment_download_and_room_delete(client: TestClient, sample_project: Path, settings: Settings) -> None:
    store = client.app.state.store
    project, room = _create_project_room(client, sample_project, name="Paging Project", room_name="Paging Room")

    for index in range(35):
        posted = client.post(
            f"/api/rooms/{room['id']}/messages",
            json={"content": f"message-{index:02d}", "recipient_id": "agt_karen", "dispatch": False},
        )
        assert posted.status_code == 200, posted.text

    page1 = client.get(f"/api/rooms/{room['id']}/messages", params={"limit": 10}).json()
    assert [item["content"] for item in page1] == [f"message-{index:02d}" for index in range(25, 35)]
    page2 = client.get(f"/api/rooms/{room['id']}/messages", params={"limit": 10, "before": page1[0]["id"]}).json()
    assert [item["content"] for item in page2] == [f"message-{index:02d}" for index in range(15, 25)]
    page3 = client.get(f"/api/rooms/{room['id']}/messages", params={"limit": 10, "before": page2[0]["id"]}).json()
    assert [item["content"] for item in page3] == [f"message-{index:02d}" for index in range(5, 15)]
    page4 = client.get(f"/api/rooms/{room['id']}/messages", params={"limit": 10, "before": page3[0]["id"]}).json()
    assert [item["content"] for item in page4] == [f"message-{index:02d}" for index in range(0, 5)]
    assert client.get(f"/api/rooms/{room['id']}/messages", params={"limit": 10, "before": page4[0]["id"]}).json() == []
    default_page = client.get(f"/api/rooms/{room['id']}/messages").json()
    assert len(default_page) == 30 and default_page[0]["content"] == "message-05" and default_page[-1]["content"] == "message-34"

    upload = client.post(
        f"/api/rooms/{room['id']}/attachments",
        files={"file": ("report-نهایی.txt", b"hello mobile attachment", "text/plain")},
    )
    assert upload.status_code == 200, upload.text
    attachment = upload.json()
    message = client.post(
        f"/api/rooms/{room['id']}/messages",
        json={"content": "with attachment", "recipient_id": "agt_karen", "attachment_ids": [attachment["id"]], "dispatch": False},
    ).json()
    assert [item["id"] for item in message["attachments"]] == [attachment["id"]]
    download = client.get(f"/api/attachments/{attachment['id']}/download")
    assert download.status_code == 200 and download.content == b"hello mobile attachment"
    assert download.headers["content-disposition"].startswith("attachment;")
    assert "no-store" in download.headers["cache-control"]
    inline = client.get(f"/api/attachments/{attachment['id']}")
    assert inline.status_code == 200 and "content-disposition" not in inline.headers

    pairing_id = _pairing_id(client)
    store.remote_register_device(pairing_id, "dev-upgrade", "Upgrade Phone")
    snapshot = store.remote_snapshot(pairing_id)
    for key in ("projects", "agents", "rooms", "tasks", "runs", "goals", "schedules", "memory", "timeline", "providers", "references", "integrations", "approvals", "audit", "workflows", "benchmarks", "infinity", "settings", "interactions", "files_by_project"):
        assert key in snapshot, f"mobile snapshot missing {key}"
    remote_page = store.remote_command(pairing_id, "dev-upgrade", {"action": "get_messages", "room_id": room["id"], "limit": 8})
    assert remote_page["has_more"] is True and len(remote_page["messages"]) == 8
    assert remote_page["messages"][-1]["content"] == "with attachment" and remote_page["messages"][-2]["content"] == "message-34"
    remote_older = store.remote_command(pairing_id, "dev-upgrade", {"action": "get_messages", "room_id": room["id"], "limit": 8, "before": remote_page["messages"][0]["id"]})
    assert len(remote_older["messages"]) == 8 and remote_older["has_more"] is True
    remote_file = store.remote_command(pairing_id, "dev-upgrade", {"action": "get_attachment", "attachment_id": attachment["id"]})
    assert remote_file["attachment"]["name"] == "report-نهایی.txt" and remote_file["data_base64"]

    finished_run = store._create_run(kind="chat", title="Finished run", project_id=project["id"], room_id=room["id"])
    store._finish_run(finished_run["id"], status="completed", summary="finished")
    attachment_dir = settings.data_dir / "attachments" / room["id"]
    assert attachment_dir.is_dir()
    deleted = client.delete(f"/api/rooms/{room['id']}")
    assert deleted.status_code == 200, deleted.text
    assert client.get(f"/api/rooms/{room['id']}").status_code == 404
    assert client.get(f"/api/attachments/{attachment['id']}/download").status_code == 404
    assert not attachment_dir.exists()
    assert store.db.query_one("SELECT id FROM runs WHERE id = ?", (finished_run["id"],)) is None
    assert any(event["type"] == "room.deleted" for event in store.list_timeline(project_id=project["id"]))

    # Rooms with an active run must be protected until the run is stopped.
    active_room = client.post(f"/api/projects/{project['id']}/rooms", json={"name": "Active Room", "kind": "team", "category": "General", "agent_ids": ["agt_karen"]}).json()
    active_run = store._create_run(kind="chat", title="Active", project_id=project["id"], room_id=active_room["id"])
    blocked = client.delete(f"/api/rooms/{active_room['id']}")
    assert blocked.status_code == 400 and "اجرای فعال" in blocked.json()["error"]
    store._finish_run(active_run["id"], status="cancelled", summary="stopped in test")
    assert client.delete(f"/api/rooms/{active_room['id']}").status_code == 200


def test_agent_and_subagent_crud_with_karen_intents(client: TestClient, sample_project: Path) -> None:
    store = client.app.state.store
    provider = store.create_provider({
        "name": "Mock Lab",
        "kind": "openai-compatible",
        "base_url": "http://127.0.0.1:9/v1",
        "models": ["gpt-4.1-mini", "gpt-4o", "deepseek-chat"],
        "config": {"default_model": "gpt-4.1-mini"},
    })
    project, room = _create_project_room(client, sample_project, name="Agents Project", room_name="Agents Room")
    agents = store.list_agents()
    providers = store.list_providers()

    plan = karen_planner.parse_intent(
        "یک ساب‌ایجنت به اسم Tester با مدل deepseek-chat برای Karen بساز",
        projects=[project], agents=agents, rooms=[room], providers=providers, integrations=[],
    )
    assert plan["intent"] == "agent.create" and plan["actions"][0]["action"] == "agent.create"
    create_args = plan["actions"][0]["args"]
    assert create_args["name"] == "Tester" and create_args["subagent"] is True
    assert create_args["parent_agent_id"] == "agt_karen" and create_args["model"] == "deepseek-chat"
    assert create_args["provider_id"] == provider["id"]
    created_result = store._execute_karen_action(plan["actions"][0], room=room, project=project, run_id=None, task_id=None, advisory=None, original_message="")
    assert created_result["ok"] is True and created_result["agent_id"]
    agent_id = created_result["agent_id"]
    created = store._get_agent(agent_id)
    assert created["parent_agent_id"] == "agt_karen" and created["model"] == "deepseek-chat"
    assert created["provider_id"] == provider["id"] and (created.get("config") or {}).get("subagent") is True

    agents = store.list_agents()
    update_plan = karen_planner.parse_intent(
        "مدل ایجنت Tester را به gpt-4o تغییر بده",
        projects=[project], agents=agents, rooms=[room], providers=providers, integrations=[],
    )
    assert update_plan["intent"] == "agent.update"
    update_action = update_plan["actions"][0]
    assert update_action["args"]["agent_id"] == agent_id and update_action["args"]["model"] == "gpt-4o"
    assert update_action["args"]["provider_id"] == provider["id"]
    updated_result = store._execute_karen_action(update_action, room=room, project=project, run_id=None, task_id=None, advisory=None, original_message="")
    assert updated_result["ok"] is True and store._get_agent(agent_id)["model"] == "gpt-4o"

    rename_plan = karen_planner.parse_intent(
        "نام ایجنت Tester را به QA Pilot تغییر بده",
        projects=[project], agents=store.list_agents(), rooms=[room], providers=providers, integrations=[],
    )
    assert rename_plan["intent"] == "agent.update" and rename_plan["actions"][0]["args"].get("name") == "QA Pilot"
    store._execute_karen_action(rename_plan["actions"][0], room=room, project=project, run_id=None, task_id=None, advisory=None, original_message="")
    assert store._get_agent(agent_id)["name"] == "QA Pilot"

    english = karen_planner.parse_intent(
        "Create a subagent named Spike for Karen with model gpt-4.1-mini",
        projects=[project], agents=store.list_agents(), rooms=[room], providers=providers, integrations=[],
    )
    assert english["intent"] == "agent.create"
    assert english["actions"][0]["args"]["name"] == "Spike"
    assert english["actions"][0]["args"]["parent_agent_id"] == "agt_karen"
    assert english["actions"][0]["args"]["model"] == "gpt-4.1-mini"

    api_created = client.post(
        "/api/agents",
        json={"name": "API Sub", "provider_id": provider["id"], "engine": "openai-compatible", "model": "gpt-4o", "role": "Reviewer", "parent_agent_id": agent_id},
    )
    assert api_created.status_code == 200, api_created.text
    api_agent = api_created.json()
    assert api_agent["parent_agent_id"] == agent_id and api_agent["model"] == "gpt-4o"
    api_updated = client.patch(f"/api/agents/{api_agent['id']}", json={"model": "gpt-4.1-mini", "role": "Tester"})
    assert api_updated.status_code == 200 and api_updated.json()["model"] == "gpt-4.1-mini" and api_updated.json()["role"] == "Tester"
    assert client.delete(f"/api/agents/{api_agent['id']}").status_code == 200
    assert all(item["id"] != api_agent["id"] for item in store.list_agents())

    disposable = client.post(f"/api/projects/{project['id']}/rooms", json={"name": "Disposable Room", "kind": "team", "category": "General", "agent_ids": ["agt_karen"]}).json()
    delete_plan = karen_planner.parse_intent(
        "اتاق Disposable Room را حذف کن",
        projects=[project], agents=store.list_agents(), rooms=store.list_rooms(project["id"]), providers=providers, integrations=[],
    )
    assert delete_plan["intent"] == "room.delete" and delete_plan["actions"][0]["args"]["room_id"] == disposable["id"]
    pending = store._execute_karen_action(delete_plan["actions"][0], room=room, project=project, run_id=None, task_id=None, advisory=None, original_message="")
    assert pending["waiting"] is True and pending["interaction"]["kind"] == "approval"
    store.respond_interaction(pending["interaction"]["id"], decision="approve")
    assert client.get(f"/api/rooms/{disposable['id']}").status_code == 404


def test_goal_status_answers_question_and_exception_attempt_continues(client: TestClient, sample_project: Path, monkeypatch) -> None:
    store = client.app.state.store
    provider = store.create_provider({
        "name": "Goal Upgrade Mock",
        "kind": "opencode",
        "models": ["goal-upgrade-model"],
        "config": {"default_model": "goal-upgrade-model"},
    })
    store.set_karen_brain(provider["id"], "goal-upgrade-model")
    _stub_advisory(monkeypatch, store)
    project, room = _create_project_room(client, sample_project, name="Goal Upgrade Project", room_name="Goal Chat")

    assert goal_support.detect_goal_request("وضعیت حالت هدف چطوره؟ تو چه مرحله‌ای و چقدر جلو رفتی؟")["action"] == "status"
    assert goal_support.detect_goal_request("حالت هدف: وضعیت و پیشرفت را بگو")["action"] == "status"
    start_detect = goal_support.detect_goal_request("حالت هدف: تست‌ها را سبز کن و خطای پرداخت را رفع کن")
    assert start_detect["action"] == "start" and "تست‌ها را سبز کن" in start_detect["goal"]

    calls: list[int] = []
    first_attempt_started = threading.Event()
    release_first = threading.Event()

    def fake_attempt(goal_row, project_row, agent, model_provider, model, prompt, iteration, cancel_event):
        calls.append(iteration)
        if iteration == 1:
            first_attempt_started.set()
            release_first.wait(timeout=5)
            return {"ok": True, "text": "نتیجه تلاش اول.\nGOAL_STATUS: NOT_REACHED\nGOAL_SUMMARY: تست‌ها هنوز خطا دارند.\nGOAL_EVIDENCE: pytest failed\nNEXT_STEP: تست پرداخت را بررسی کن", "error": "", "session_id": "ses_goal", "latency_ms": 5, "cancelled": False}
        return {"ok": True, "text": "نتیجه تلاش بعدی.\nGOAL_STATUS: NOT_REACHED\nGOAL_SUMMARY: مرحله دوم.\nGOAL_EVIDENCE: more checks\nNEXT_STEP: مرحله بعد", "error": "", "session_id": "ses_goal", "latency_ms": 5, "cancelled": False}

    monkeypatch.setattr(store, "_execute_goal_attempt", fake_attempt)
    started = store.start_goal(project["id"], {"goal": "تست‌ها را سبز کن", "max_runtime_seconds": 60, "cooldown_seconds": 0.05, "room_id": room["id"]})
    assert first_attempt_started.wait(timeout=5)
    goal_mid = _wait_for(lambda: (lambda goal: goal if goal and goal.get("live_run") else None)(store.get_goal(project["id"])), timeout=5.0)
    assert goal_mid["progress_percent"] >= 0 and goal_mid["stage_label"]

    plan = karen_planner.parse_intent(
        "وضعیت حالت هدف چطوره؟ تو چه مرحله‌ای و چقدر جلو رفتی؟",
        projects=[project], agents=store.list_agents(), rooms=[room], providers=store.list_providers(), integrations=[],
    )
    assert plan["intent"] == "goal.status" and plan["actions"][0]["action"] == "goal.status"
    status_result = store._execute_karen_action(plan["actions"][0], room=room, project=project, run_id=None, task_id=None, advisory=None, original_message="")
    assert status_result["ok"] is True
    assert "حالت هدف" in status_result["text"] and "%" in status_result["text"] and "تلاش" in status_result["text"]
    goal_after_status = store.get_goal(project["id"])
    assert goal_after_status["id"] == started["id"], "a status question must never replace or restart the goal"
    assert len(store.list_goals(project["id"])) == 1

    release_first.set()
    paused = store.pause_goal(project["id"], wait_seconds=6)
    assert paused["status"] == "paused" and paused["attempts_count"] >= 1
    status_paused = store._execute_karen_action(plan["actions"][0], room=room, project=project, run_id=None, task_id=None, advisory=None, original_message="")
    assert "paused" in status_paused["text"] or "متوقف" in status_paused["text"]

    # A fresh goal where the first model call raises must still continue and reach the goal.
    error_calls: list[int] = []

    def flaky_attempt(goal_row, project_row, agent, model_provider, model, prompt, iteration, cancel_event):
        error_calls.append(iteration)
        if iteration == 1:
            raise RuntimeError("temporary model transport failure")
        if iteration == 2:
            return {"ok": True, "text": "GOAL_STATUS: NOT_REACHED\nGOAL_SUMMARY: مرحله دوم\nGOAL_EVIDENCE: tests still failing\nNEXT_STEP: ادامه بده", "error": "", "session_id": "ses_goal2", "latency_ms": 4, "cancelled": False}
        return {"ok": True, "text": "GOAL_STATUS: REACHED\nGOAL_SUMMARY: همه تست‌ها سبز شد\nGOAL_EVIDENCE: pytest passed\nNEXT_STEP:", "error": "", "session_id": "ses_goal2", "latency_ms": 4, "cancelled": False}

    monkeypatch.setattr(store, "_execute_goal_attempt", flaky_attempt)
    goal2 = store.start_goal(project["id"], {"goal": "تست‌ها را سبز کن", "max_runtime_seconds": 60, "cooldown_seconds": 0.02, "room_id": room["id"]})
    achieved = _wait_for(lambda: (lambda goal: goal if goal and goal.get("status") == "achieved" else None)(store.get_goal(project["id"])), timeout=10.0)
    assert achieved["id"] == goal2["id"] and error_calls == [1, 2, 3]
    assert achieved["iteration"] == 3 and achieved["progress_percent"] == 100
    assert [item["status"] for item in achieved["attempts"]] == ["error", "not_reached", "reached"]
    assert len([item for item in store.list_runs(project_id=project["id"]) if item["kind"] == "goal" and item["status"] == "failed"]) >= 1
    assert all(item["status"] not in {"running", "queued", "waiting_input"} for item in store.list_runs(project_id=project["id"], limit=50) if item["kind"] == "goal")
    assert achieved["output_path"] and Path(achieved["output_path"]).is_file()


def test_agent_mentions_collaborate_without_mutating_room_membership(client: TestClient, sample_project: Path, monkeypatch) -> None:
    store = client.app.state.store
    _stub_advisory(monkeypatch, store)
    project, room = _create_project_room(client, sample_project, name="Mention Project", room_name="Karen Only")
    helper = store.create_agent({
        "name": "Helper",
        "provider_id": "prov-openai",
        "engine": "openai-compatible",
        "model": "gpt-4.1-mini",
        "role": "Reviewer",
    })
    calls: list[str] = []

    def fake_invoke(agent, room_arg, project_arg, message, **kwargs):
        calls.append(agent["name"])
        text = "Karen coordinated the review." if agent["id"] == "agt_karen" else "Helper reviewed the code."
        return AdapterReply(text=text, ok=True, action="chat", evidence={})

    monkeypatch.setattr(store, "_invoke_agent", fake_invoke)
    posted = store.post_message(room["id"], {"content": "@Helper لطفاً این تغییر را بررسی کن", "recipient_id": "agt_karen", "dispatch": False})
    replies = store.dispatch_message(posted["id"])
    assert calls == ["Karen", "Helper"]
    assert any(item["sender_id"] == "agt_karen" for item in replies) and any(item["sender_id"] == helper["id"] for item in replies)
    after = store.get_room(room["id"])
    assert [item["id"] for item in after["agents"]] == ["agt_karen"], "run-scoped @mention must not change durable room membership"
    run = next(item for item in store.list_runs(room_id=room["id"]) if item.get("trigger_message_id") == posted["id"])
    assert helper["id"] in (run["meta"].get("collaborator_ids") or [])
    assert set(run["meta"].get("target_agent_ids") or []) == {"agt_karen", helper["id"]}
    snapshot = store.remote_snapshot(_pairing_id(client))
    compact = next(item for item in snapshot["runs"] if item["id"] == run["id"])
    assert helper["id"] in (compact["meta"].get("collaborator_ids") or [])


def test_subagent_background_huddle_and_lead_cleanup(client: TestClient, sample_project: Path, monkeypatch) -> None:
    store = client.app.state.store
    _stub_advisory(monkeypatch, store)
    project = store.create_project({"name": "Huddle Project", "path": str(sample_project)})
    parent = store.create_agent({
        "name": "Lead Agent",
        "provider_id": "prov-openai",
        "engine": "openai-compatible",
        "model": "gpt-4.1-mini",
        "role": "Developer",
    })
    children = [
        store.create_agent({"name": "Scout Two", "provider_id": "prov-openai", "engine": "openai-compatible", "model": "gpt-4.1-mini", "role": "Researcher", "parent_agent_id": parent["id"]}),
        store.create_agent({"name": "Fixer Two", "provider_id": "prov-openai", "engine": "openai-compatible", "model": "gpt-4.1-mini", "role": "Tester", "parent_agent_id": parent["id"]}),
    ]
    room = store.create_room(project["id"], {"name": "Huddle Room", "kind": "team", "category": "General", "agent_ids": [parent["id"]]})
    sync_calls: list[tuple[str, int, str]] = []
    cleanup_calls: list[tuple[str, str]] = []
    lock = threading.Lock()

    def fake_invoke(agent, room_arg, project_arg, message, **kwargs):
        prompt_override = kwargs.get("prompt_override") or ""
        if "[Background subagent sync" in prompt_override:
            round_no = 2 if "round 2" in prompt_override else 1
            with lock:
                sync_calls.append((agent["name"], round_no, prompt_override))
            return AdapterReply(text=f"sync note from {agent['name']} round {round_no}", ok=True, action="chat", evidence={})
        if "[Lead Agent final sync & cleanup]" in prompt_override:
            with lock:
                cleanup_calls.append((agent["name"], prompt_override))
            return AdapterReply(text="Lead cleaned temp artifacts and synced children.", ok=True, action="chat", evidence={})
        return AdapterReply(text="Parent main reply.", ok=True, action="chat", evidence={})

    monkeypatch.setattr(store, "_invoke_agent", fake_invoke)
    posted = store.post_message(room["id"], {"content": "Implement and verify the fix.", "recipient_id": parent["id"], "dispatch": False})
    replies = store.dispatch_message(posted["id"])
    assert any(item["sender_id"] == parent["id"] and item["kind"] == "message" for item in replies)

    assert len(sync_calls) == 4, "two subagents must complete two background sync rounds"
    assert {(name, round_no) for name, round_no, _ in sync_calls} == {("Scout Two", 1), ("Scout Two", 2), ("Fixer Two", 1), ("Fixer Two", 2)}
    round2_prompts = [prompt for _, round_no, prompt in sync_calls if round_no == 2]
    assert all("sync note from Scout Two round 1" in prompt and "sync note from Fixer Two round 1" in prompt for prompt in round2_prompts)
    assert len(cleanup_calls) == 1 and cleanup_calls[0][0] == "Lead Agent"
    cleanup_prompt = cleanup_calls[0][1]
    assert "sync note from Scout Two round 2" in cleanup_prompt and "sync note from Fixer Two round 2" in cleanup_prompt
    assert "safe cleanup" in cleanup_prompt

    normal = client.get(f"/api/rooms/{room['id']}/messages").json()
    assert not any(item["kind"] in {"subagent_message", "subagent_cleanup"} for item in normal)
    with_hidden = client.get(f"/api/rooms/{room['id']}/messages", params={"include_subagent": True, "limit": 100}).json()
    hidden = [item for item in with_hidden if item["kind"] in {"subagent_message", "subagent_cleanup"}]
    assert len([item for item in hidden if item["kind"] == "subagent_message"]) == 4
    cleanup_messages = [item for item in hidden if item["kind"] == "subagent_cleanup"]
    assert len(cleanup_messages) == 1 and cleanup_messages[0]["content"] == "Lead cleaned temp artifacts and synced children."
    run = next(item for item in store.list_runs(room_id=room["id"]) if item.get("trigger_message_id") == posted["id"])
    sync_meta = run["meta"].get("subagent_sync") or []
    assert len(sync_meta) == 1 and sync_meta[0]["status"] == "completed" and sync_meta[0]["cleanup_status"] == "completed"
    assert sync_meta[0]["notes_count"] == 4
    snapshot = store.remote_snapshot(_pairing_id(client))
    snap_room = next(item for item in snapshot["rooms"] if item["id"] == room["id"])
    assert all("sync note from" not in item["content"] for item in snap_room["messages"])
    assert {child["id"] for child in children}.issubset({item["id"] for item in store.list_subagents(parent["id"])["subagents"]})
