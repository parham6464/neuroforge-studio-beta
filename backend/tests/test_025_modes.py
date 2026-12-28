from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from studio_backend import goal_support, progress_plan, scheduling
from studio_backend import karen as karen_planner
from studio_backend.adapters import cli_agents
from studio_backend.adapters.base import AdapterReply


def _wait_for(predicate, timeout: float = 10.0, interval: float = 0.05):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    raise AssertionError("condition not met before timeout")


def _make_chat(body: dict[str, Any], text: str) -> dict[str, Any]:
    return {
        "model": body.get("model") or "test-main",
        "choices": [{"message": {"role": "assistant", "content": text}}],
        "usage": {"prompt_tokens": 25, "completion_tokens": 15},
    }


def _request_text(request: dict[str, Any]) -> str:
    messages = (request.get("body") or {}).get("messages") or []
    if not messages:
        return ""
    content = messages[-1].get("content")
    if isinstance(content, list):
        return " ".join(str(item.get("text") or "") for item in content if isinstance(item, dict))
    return str(content or "")


def _all_text(request: dict[str, Any]) -> str:
    return "\n".join(str(item.get("content") or "") for item in ((request.get("body") or {}).get("messages") or []))


class MockModelServer:
    def __init__(self, chat_handler=None, models: list[str] | None = None) -> None:
        self.models = list(models or ["test-main"])
        self.chat_handler = chat_handler
        self.requests: list[dict[str, Any]] = []
        self.lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args: Any) -> None:
                return

            def _send(self, status: int, payload: dict[str, Any]) -> None:
                data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:  # noqa: N802
                if self.path.rstrip("/").endswith("/models"):
                    self._send(200, {"data": [{"id": model} for model in outer.models]})
                else:
                    self._send(404, {"error": "not found"})

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
                if not self.path.rstrip("/").endswith("/chat/completions"):
                    self._send(404, {"error": "not found"})
                    return
                with outer.lock:
                    outer.requests.append({"body": body, "at": time.perf_counter()})
                if outer.chat_handler:
                    result = outer.chat_handler(body)
                    status, payload = result if isinstance(result, tuple) else (200, result)
                else:
                    status, payload = 200, _make_chat(body, "پاسخ مدل آزمایشی")
                self._send(status, payload)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def _connect_provider(client, server: MockModelServer, name: str, models: list[str], model: str | None = None) -> str:
    response = client.post(
        "/api/providers/connect",
        json={"name": name, "kind": "openai-compatible", "base_url": server.base_url, "api_key": "test-key", "models": models, "model": model or models[0]},
    )
    assert response.status_code == 200, response.text
    provider_id = response.json()["provider"]["id"]
    assert provider_id
    return provider_id


def _create_project_room(client, sample_project: Path, *, name: str = "Modes Project", room_name: str = "Modes Room", agent_ids: list[str] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    project_response = client.post("/api/projects", json={"name": name, "path": str(sample_project)})
    assert project_response.status_code == 200, project_response.text
    project = project_response.json()
    room_response = client.post(
        f"/api/projects/{project['id']}/rooms",
        json={"name": room_name, "kind": "team", "category": "General", "agent_ids": agent_ids or ["agt_karen"]},
    )
    assert room_response.status_code == 200, room_response.text
    return project, room_response.json()


def test_run_todos_are_overall_prompt_checklist_separate_from_activity_steps(store, sample_project: Path) -> None:
    project = store.create_project({"name": "Todo Project", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "TodoRoom", "kind": "team", "category": "General", "agent_ids": ["agt_karen"]})
    message = store.post_message(room["id"], {"content": "فایل‌های پروژه را نشان بده", "recipient_id": "agt_karen", "dispatch": False})
    replies = store.dispatch_message(message["id"])
    assert replies and replies[0]["artifact"]["ok"] is True
    assert "calc.py" in replies[0]["content"]
    run = next(item for item in store.list_runs(room_id=room["id"]) if item.get("trigger_message_id") == message["id"])
    expected_plan = progress_plan.plan_for_request("فایل‌های پروژه را نشان بده", language="fa")
    assert [todo["title"] for todo in run["todos"]] == [item["title"] for item in expected_plan]
    assert run["todos"] and all(todo["status"] == "done" and todo["progress"] == 100 for todo in run["todos"])
    assert run["todo_counts"]["done"] == len(run["todos"]) and run["todo_counts"]["total"] == len(run["todos"])
    # The activity row for Karen's reply stays in tasks rather than replacing the todo checklist.
    assert run["tasks"] and any(task.get("owner_agent_id") == "agt_karen" for task in run["tasks"])


def test_quick_status_answers_immediately_while_slow_work_is_running_and_side_add_queues(client, sample_project: Path) -> None:
    store = client.app.state.store
    started = threading.Event()
    release = threading.Event()
    lock = threading.Lock()
    state = {"active": 0, "max_active": 0}

    def chat_handler(body: dict[str, Any]):
        with lock:
            state["active"] += 1
            state["max_active"] = max(state["max_active"], state["active"])
        try:
            messages = body.get("messages") or []
            text = str(messages[-1].get("content") or "") if messages else ""
            all_text = "\n".join(str(m.get("content") or "") for m in messages)
            incoming = text.split("[You → Karen")[-1] if "[You → Karen" in text else text
            if "داستان کوتاه دربارهٔ یک مسافر" in incoming and "کنارش" not in incoming and "ACTION CATALOG" not in all_text:
                started.set()
                release.wait(timeout=12)
                return _make_chat(body, "پاسخ کار طولانی: داستان کوتاه نوشته شد.")
            time.sleep(0.03)
            return _make_chat(body, "پاسخ کار بعدی: گزارش آماده شد.")
        finally:
            with lock:
                state["active"] -= 1

    server = MockModelServer(chat_handler, ["slow-main"])
    try:
        provider_id = _connect_provider(client, server, "Slow Mock", ["slow-main"])
        store.set_karen_brain(provider_id, "slow-main")
        project, room = _create_project_room(client, sample_project, name="Concurrent Project", room_name="Concurrent Chat")
        first = client.post(
            f"/api/rooms/{room['id']}/messages",
            json={"content": "یک داستان کوتاه دربارهٔ یک مسافر بنویس", "recipient_id": "agt_karen"},
        )
        assert first.status_code == 200, first.text
        first_message_id = first.json()["id"]
        assert started.wait(timeout=25), "slow model request did not start"

        quick = client.post(
            f"/api/rooms/{room['id']}/messages",
            json={"content": "پروژه الان کجاست؟", "recipient_id": "agt_karen"},
        )
        assert quick.status_code == 200, quick.text
        quick_reply = _wait_for(
            lambda: next(
                (
                    item
                    for item in client.get(f"/api/rooms/{room['id']}/messages").json()
                    if item.get("sender_type") == "agent" and (item.get("artifact") or {}).get("action") == "quick-status"
                ),
                None,
            ),
            timeout=4.0,
        )
        assert project["path"] in quick_reply["content"] and "پروژه" in quick_reply["content"]
        quick_run = _wait_for(
            lambda: next(
                (
                    item
                    for item in store.list_runs(room_id=room["id"])
                    if item.get("trigger_message_id") == quick.json()["id"] and item.get("status") == "completed"
                ),
                None,
            ),
            timeout=4.0,
        )
        assert quick_run["kind"] == "quick" and quick_run["status"] == "completed"
        assert quick_run["todos"] and quick_run["todos"][0]["title"].startswith("پاسخ سریع")
        assert len(server.requests) == 1, "quick status must not call the heavy model"

        first_run = _wait_for(
            lambda: next((item for item in store.list_runs(room_id=room["id"]) if item.get("trigger_message_id") == first_message_id), None),
            timeout=4.0,
        )
        side = client.post(
            f"/api/rooms/{room['id']}/messages",
            json={"content": "کنارش این قابلیت را هم اضافه کن: گزارش روزانه بساز", "recipient_id": "agt_karen"},
        )
        assert side.status_code == 200, side.text
        side_message_id = side.json()["id"]
        side_run = _wait_for(
            lambda: next((item for item in store.list_runs(room_id=room["id"]) if item.get("trigger_message_id") == side_message_id), None),
            timeout=4.0,
        )
        assert side_run["status"] in {"running", "completed"}, "side addition must start immediately, not wait in a queue"
        assert side_run["meta"].get("side_added_to") == first_run["id"]
        deadlines = time.time() + 30
        while time.time() < deadlines and state["max_active"] < 2:
            time.sleep(0.05)
        assert state["max_active"] == 2, "concurrent user messages must reach the model at the same time"
        assert len(server.requests) >= 2, "the second message must not wait for the blocked first run"
        assert store.get_run(side_run["id"])["todos"], "side-added prompt should expose its todo list"
        messages_now = client.get(f"/api/rooms/{room['id']}/messages").json()
        assert not any(
            item.get("sender_type") == "agent" and (item.get("artifact") or {}).get("action") == "queued"
            for item in messages_now
        ), "concurrent dispatch must not post a queue acknowledgement"

        release.set()
        _wait_for(
            lambda: all(
                run["status"] == "completed"
                for run in store.list_runs(room_id=room["id"])
                if run.get("trigger_message_id") in {first_message_id, side_message_id}
            ),
            timeout=45.0,
        )
        assert state["max_active"] == 2, "both concurrent runs should have overlapped"
        story_requests = [
            req for req in server.requests
            if "داستان کوتاه" in _request_text(req) and "کنارش" not in _request_text(req) and "ACTION CATALOG" not in _all_text(req)
        ]
        assert len(story_requests) == 1
        contents = [item["content"] for item in client.get(f"/api/rooms/{room['id']}/messages").json() if item.get("sender_type") == "agent"]
        assert any("پاسخ کار طولانی" in text for text in contents)
        assert any("پاسخ کار بعدی" in text for text in contents)
    finally:
        release.set()
        server.close()


def test_schedule_parsing_cron_api_and_due_dispatch(client, sample_project: Path) -> None:
    parsed_daily = scheduling.parse_schedule_text("هر روز ساعت ۹ صبح گزارش وضعیت پروژه را برایم بفرست")
    assert parsed_daily and parsed_daily["schedule_kind"] == "daily" and parsed_daily["time_of_day"] == "09:00"
    assert parsed_daily["prompt"] == "گزارش وضعیت پروژه را برایم بفرست"
    parsed_interval = scheduling.parse_schedule_text("هر ۳ ساعت یک بار تست‌های پروژه را اجرا کن")
    assert parsed_interval and parsed_interval["schedule_kind"] == "interval" and parsed_interval["interval_seconds"] == 10800
    assert "تست" in parsed_interval["prompt"]
    parsed_english = scheduling.parse_schedule_text("every 2 hours run the test suite")
    assert parsed_english and parsed_english["interval_seconds"] == 7200 and parsed_english["prompt"] == "run the test suite"
    parsed_weekly = scheduling.parse_schedule_text("هر هفته شنبه‌ها ساعت ۸ صبح گزارش بده")
    assert parsed_weekly and parsed_weekly["schedule_kind"] == "weekly" and parsed_weekly["weekdays"] == [5] and parsed_weekly["time_of_day"] == "08:00"
    parsed_cron = scheduling.parse_schedule_text("cron: */5 * * * * check health")
    assert parsed_cron and parsed_cron["schedule_kind"] == "cron" and parsed_cron["cron_expr"] == "*/5 * * * *"
    next_cron = scheduling.compute_next_run({"schedule_kind": "cron", "cron_expr": "*/5 * * * *"})
    assert next_cron.minute % 5 == 0

    store = client.app.state.store
    project, room = _create_project_room(client, sample_project, name="Cron Project", room_name="Cron Room")
    created = client.post(
        "/api/schedules",
        json={
            "name": "Project files digest",
            "project_id": project["id"],
            "agent_id": "agt_karen",
            "prompt": "فایل‌های پروژه را نشان بده",
            "schedule_kind": "daily",
            "time_of_day": "09:30",
        },
    )
    assert created.status_code == 200, created.text
    job = created.json()
    assert job["schedule_label"] == "هر روز ساعت 09:30" and job["enabled"] is True and job["next_run_at"]
    job_id = job["id"]

    paused = client.patch(f"/api/schedules/{job_id}", json={"enabled": False})
    assert paused.status_code == 200, paused.text
    assert paused.json()["enabled"] is False and paused.json()["next_run_at"] == ""
    resumed = client.post(f"/api/schedules/{job_id}/pause")
    assert resumed.status_code == 200 and resumed.json()["enabled"] is False
    resumed = client.post(f"/api/schedules/{job_id}/resume")
    assert resumed.status_code == 200 and resumed.json()["enabled"] is True and resumed.json()["next_run_at"]

    interval_job = client.post(
        "/api/schedules",
        json={"project_id": project["id"], "prompt": "فایل‌های پروژه را نشان بده", "schedule_kind": "interval", "interval_seconds": 3600, "name": "Hourly check"},
    ).json()
    store.db.execute("UPDATE scheduled_jobs SET next_run_at = ? WHERE id = ?", ("2000-01-01T00:00:00+00:00", interval_job["id"]))
    due = store.run_due_schedules()
    assert [item["job_id"] for item in due] == [interval_job["id"]]
    assert due[0]["status"] == "dispatched"
    assert store.run_due_schedules() == []
    refreshed = store.get_schedule(interval_job["id"])
    assert refreshed["last_status"] == "dispatched" and refreshed["next_run_at"] > "2020-01-01"

    triggered_message_id = refreshed["last_message_id"]
    run = _wait_for(
        lambda: next((item for item in store.list_runs(project_id=project["id"]) if item.get("trigger_message_id") == triggered_message_id), None),
        timeout=25.0,
    )
    _wait_for(lambda: store.get_run(run["id"])["status"] in {"completed", "failed"}, timeout=45.0)
    finished = store.get_run(run["id"])
    assert finished["status"] == "completed"
    assert finished["meta"].get("origin") == "schedule" and finished["meta"].get("scheduled_job_id") == interval_job["id"]
    assert finished["todos"] and all(todo["status"] == "done" for todo in finished["todos"])
    message = store._get_message(triggered_message_id)
    assert (message.get("artifact") or {}).get("origin") == "schedule"
    deleted = client.delete(f"/api/schedules/{interval_job['id']}")
    assert deleted.status_code == 200 and deleted.json()["deleted"] == interval_job["id"]


def test_reference_folder_indexing_and_automatic_context_injection(client, sample_project: Path) -> None:
    store = client.app.state.store
    project, room = _create_project_room(client, sample_project, name="Reference Project", room_name="Reference Room")
    folder = Path(sample_project).parent / "nebula_handbook_repo"
    (folder / "docs").mkdir(parents=True, exist_ok=True)
    (folder / "tools").mkdir(parents=True, exist_ok=True)
    (folder / ".git").mkdir(parents=True, exist_ok=True)
    (folder / "node_modules").mkdir(parents=True, exist_ok=True)
    (folder / "README.md").write_text(
        "# Nebula Tools Handbook\n\nThe Nebula release checklist requires two reviewers and a changelog entry. "
        "Always run the sealed-vault backup check before publishing.\n",
        encoding="utf-8",
    )
    (folder / "tools" / "deploy.py").write_text("def deploy_staging(version):\n    return f'deploy {version} to staging'\n", encoding="utf-8")
    (folder / ".git" / "secret.txt").write_text("GIT_INTERNAL_SHOULD_NOT_BE_INDEXED", encoding="utf-8")
    (folder / "node_modules" / "noise.js").write_text("NOISY_DEPENDENCY_SHOULD_NOT_BE_INDEXED", encoding="utf-8")

    created = client.post("/api/references/folder", json={"path": str(folder), "title": "Nebula Tools", "project_id": project["id"], "agent_id": "agt_karen"})
    assert created.status_code == 200, created.text
    source_id = created.json()["id"]
    ready = _wait_for(
        lambda: (lambda record: record if record.get("status") == "ready" else None)(store.get_reference(source_id, include_chunks=True)),
        timeout=8.0,
    )
    assert ready["kind"] == "folder" and ready["root_path"] == str(folder.resolve())
    assert ready["chunks_count"] >= 2 and ready["meta"].get("files_indexed", 0) >= 2
    combined = "\n".join(chunk["content"] for chunk in ready.get("chunks") or [])
    assert "Nebula release checklist" in combined and "deploy_staging" in combined
    assert "GIT_INTERNAL_SHOULD_NOT_BE_INDEXED" not in combined
    assert "NOISY_DEPENDENCY_SHOULD_NOT_BE_INDEXED" not in combined

    auto_context = store.reference_context("agt_karen", project["id"], "یک داستان کوتاه دربارهٔ یک مسافر بنویس")
    assert "[Reference library" in auto_context["text"] and "Nebula Tools" in auto_context["text"]
    assert str(folder.resolve()) in auto_context["text"]
    assert "automatic part of learning" in auto_context["text"]
    matching = store.reference_context("agt_karen", project["id"], "release checklist reviewers")
    assert "two reviewers" in matching["text"] and matching["chunks_used"] >= 1

    server = MockModelServer(chat_handler=lambda body: _make_chat(body, "پاسخ با مرجع‌ها"), models=["ref-main"])
    try:
        provider_id = _connect_provider(client, server, "Reference Mock", ["ref-main"])
        store.set_karen_brain(provider_id, "ref-main")
        message = client.post(f"/api/rooms/{room['id']}/messages", json={"content": "یک داستان کوتاه دربارهٔ یک مسافر بنویس", "recipient_id": "agt_karen", "dispatch": False}).json()
        replies = store.dispatch_message(message["id"])
        assert replies and replies[0]["artifact"]["ok"] is True
        assert server.requests, "model was not called"
        prompt_text = _all_text(server.requests[-1])
        assert "[Reference library" in prompt_text and "Nebula Tools" in prompt_text
        run = next(item for item in store.list_runs(room_id=room["id"]) if item.get("trigger_message_id") == message["id"])
        assert (run["meta"].get("context") or {}).get("reference_overview_sources", 0) >= 1
    finally:
        server.close()


def test_prompt_enhancer_asks_main_agent_and_feeds_super_prompt_to_main(client, sample_project: Path) -> None:
    lock = threading.Lock()
    calls: list[dict[str, Any]] = []

    def chat_handler(body: dict[str, Any]):
        model = str(body.get("model") or "")
        messages = body.get("messages") or []
        system = str(messages[0].get("content") or "") if messages else ""
        text = str(messages[-1].get("content") or "") if messages else ""
        with lock:
            calls.append({"model": model, "system": system, "text": text})
        if model == "enh-booster":
            if "Answers from the main agent model" in text:
                return _make_chat(body, json.dumps({"questions": [], "enhanced_prompt": "سوپر پرامپت نهایی: یک خلاصهٔ فارسی سه‌بندی دربارهٔ مزایای تست خودکار بنویس و منابع را ذکر کن."}, ensure_ascii=False))
            return _make_chat(body, json.dumps({"questions": ["زبان خروجی و طول خلاصه چقدر باشد؟"], "enhanced_prompt": ""}, ensure_ascii=False))
        if model == "enh-main":
            if "Clarifying questions from the Prompt Enhancer" in text:
                return _make_chat(body, "۱. خروجی فارسی و در سه بند کوتاه باشد.")
            return _make_chat(body, "پاسخ نهایی مدل اصلی: خلاصهٔ درخواستی آماده شد.")
        return _make_chat(body, "پاسخ پیش‌فرض")

    server = MockModelServer(chat_handler, ["enh-main", "enh-booster", "broken-enh", "direct-enh"])
    try:
        main_pid = _connect_provider(client, server, "Enhancer Main", ["enh-main"], "enh-main")
        booster_pid = _connect_provider(client, server, "Enhancer Booster", ["enh-booster"], "enh-booster")
        store = client.app.state.store
        agent_response = client.post(
            "/api/agents",
            json={
                "name": "Enh Writer",
                "role": "Writer",
                "provider_id": main_pid,
                "engine": "openai-compatible",
                "model": "enh-main",
                "subagent_visibility": "unavailable",
                "config": {"prompt_enhancer": {"enabled": True, "provider_id": booster_pid, "model": "enh-booster", "allow_questions": True, "max_tokens": 600}},
            },
        )
        assert agent_response.status_code == 200, agent_response.text
        agent = agent_response.json()
        assert agent["config"]["prompt_enhancer"]["enabled"] is True
        assert agent["config"]["prompt_enhancer"]["provider_id"] == booster_pid
        project, room = _create_project_room(client, sample_project, name="Enhancer Project", room_name="Enhancer Room", agent_ids=["agt_karen", agent["id"]])

        # Deleting a provider that is used by an enhancer is blocked.
        blocked_delete = client.delete(f"/api/providers/{booster_pid}")
        assert blocked_delete.status_code == 400 and "Prompt Enhancer" in blocked_delete.text

        message = client.post(
            f"/api/rooms/{room['id']}/messages",
            json={"content": "یه خلاصه دربارهٔ مزایای تست خودکار بنویس", "recipient_id": agent["id"], "dispatch": False},
        ).json()
        replies = store.dispatch_message(message["id"])
        assert replies and replies[0]["artifact"]["ok"] is True
        assert "پاسخ نهایی مدل اصلی" in replies[0]["content"]
        evidence = replies[0]["artifact"]["evidence"]["prompt_enhancer"]
        assert evidence["used"] is True and evidence["questions_count"] == 1 and evidence["rounds"] == 2
        assert evidence["provider_id"] == booster_pid and evidence["enhanced_chars"] > 20
        booster_calls = [call for call in calls if call["model"] == "enh-booster"]
        main_calls = [call for call in calls if call["model"] == "enh-main"]
        assert len(booster_calls) == 2 and len(main_calls) == 2
        assert "مزایای تست خودکار" in booster_calls[0]["text"]
        assert "زبان خروجی و طول خلاصه" in main_calls[0]["text"]
        assert "خروجی فارسی" in booster_calls[1]["text"] and "پاسخ نهایی" not in booster_calls[1]["text"]
        assert "سوپر پرامپت نهایی" in main_calls[1]["text"] and "مزایای تست خودکار" in main_calls[1]["text"]
        # The reply produced by the main model must correspond to the final main call, not a clarify call.
        assert main_calls[1]["text"] == _request_text(server.requests[-1])

        # No-question path: one enhancer call, then one main call.
        direct = client.post(
            "/api/agents",
            json={
                "name": "Direct Enh",
                "role": "Writer",
                "provider_id": main_pid,
                "engine": "openai-compatible",
                "model": "enh-main",
                "subagent_visibility": "unavailable",
                "config": {"prompt_enhancer": {"enabled": True, "provider_id": booster_pid, "model": "direct-enh", "allow_questions": False}},
            },
        ).json()
        calls_before = len(calls)
        direct_room = client.post(f"/api/projects/{project['id']}/rooms", json={"name": "Direct Enh Room", "kind": "team", "category": "General", "agent_ids": ["agt_karen", direct["id"]]}).json()
        # Add a direct enhancer handler branch by wrapping the current handler result.
        original_handler = server.chat_handler

        def direct_handler(body: dict[str, Any]):
            if body.get("model") == "direct-enh":
                messages = body.get("messages") or [{}]
                with lock:
                    calls.append({"model": "direct-enh", "system": str(messages[0].get("content") or ""), "text": str(messages[-1].get("content") or "")})
                return _make_chat(body, json.dumps({"questions": ["سوالی که نباید پرسیده شود"], "enhanced_prompt": "سوپر پرامپت مستقیم برای تست خودکار"}, ensure_ascii=False))
            return original_handler(body)

        server.chat_handler = direct_handler
        direct_msg = client.post(f"/api/rooms/{direct_room['id']}/messages", json={"content": "دربارهٔ تست خودکار توضیح بده", "recipient_id": direct["id"], "dispatch": False}).json()
        direct_replies = store.dispatch_message(direct_msg["id"])
        assert direct_replies[0]["artifact"]["ok"] is True
        direct_evidence = direct_replies[0]["artifact"]["evidence"]["prompt_enhancer"]
        assert direct_evidence["used"] is True and direct_evidence["rounds"] == 1 and direct_evidence["questions_count"] == 0
        new_calls = calls[calls_before:]
        assert len([call for call in new_calls if call["model"] == "direct-enh"]) == 1
        assert len([call for call in new_calls if call["model"] == "enh-main"]) == 1
        assert "سوپر پرامپت مستقیم" in new_calls[-1]["text"]

        # Fail-open: broken enhancer must not block the main agent.
        broken = client.post(
            "/api/agents",
            json={
                "name": "Broken Enh Agent",
                "role": "Writer",
                "provider_id": main_pid,
                "engine": "openai-compatible",
                "model": "enh-main",
                "subagent_visibility": "unavailable",
                "config": {"prompt_enhancer": {"enabled": True, "provider_id": booster_pid, "model": "broken-enh"}},
            },
        ).json()
        original_handler2 = server.chat_handler
        server.chat_handler = lambda body: (500, {"error": {"message": "enhancer down"}}) if body.get("model") == "broken-enh" else original_handler2(body)
        broken_room = client.post(f"/api/projects/{project['id']}/rooms", json={"name": "Broken Enh Room", "kind": "team", "category": "General", "agent_ids": ["agt_karen", broken["id"]]}).json()
        broken_msg = client.post(f"/api/rooms/{broken_room['id']}/messages", json={"content": "یه متن کوتاه دربارهٔ تست بنویس", "recipient_id": broken["id"], "dispatch": False}).json()
        broken_replies = store.dispatch_message(broken_msg["id"])
        assert broken_replies[0]["artifact"]["ok"] is True and "پاسخ نهایی مدل اصلی" in broken_replies[0]["content"]
        broken_evidence = broken_replies[0]["artifact"]["evidence"]["prompt_enhancer"]
        assert broken_evidence["used"] is False and broken_evidence.get("error")
        final_main = [req for req in server.requests if (req["body"] or {}).get("model") == "enh-main"][-1]
        assert "یه متن کوتاه دربارهٔ تست بنویس" in _request_text(final_main)

        # Consultant / enhancer config accepts every non-NeuroForge provider kind.
        cli_provider = store.create_provider({"name": "Claude CLI", "kind": "claude-code", "models": ["sonnet"], "config": {"default_model": "sonnet"}})
        cons_cfg = store._normalize_consultant_config({"enabled": True, "provider_id": cli_provider["id"], "model": "sonnet"})
        enh_cfg = store._normalize_prompt_enhancer_config({"enabled": True, "provider_id": cli_provider["id"], "model": "sonnet"})
        assert cons_cfg and cons_cfg["enabled"] and enh_cfg and enh_cfg["enabled"]
        disabled = client.patch(f"/api/agents/{agent['id']}", json={"prompt_enhancer": {"enabled": False}})
        assert disabled.status_code == 200, disabled.text
        assert disabled.json()["config"]["prompt_enhancer"] == {"enabled": False}
    finally:
        server.close()


def test_goal_mode_iterates_until_reached_without_early_reply_and_writes_report(client, sample_project: Path, monkeypatch) -> None:
    store = client.app.state.store
    provider = store.create_provider({"name": "Goal Mock", "kind": "openai-compatible", "base_url": "http://127.0.0.1:9/v1", "models": ["goal-model"], "config": {"default_model": "goal-model"}})
    store.set_karen_brain(provider["id"], "goal-model")
    project, room = _create_project_room(client, sample_project, name="Goal Project", room_name="Goal Chat")
    calls: list[int] = []

    def fake_attempt(goal_row, project_row, agent, model_provider, model, prompt, iteration, cancel_event):
        calls.append(iteration)
        assert "GOAL_STATUS" in prompt and "تست‌ها سبز شوند" in prompt
        if iteration == 1:
            text = "تلاش اول: تست پرداخت خطا داشت.\nGOAL_STATUS: NOT_REACHED\nGOAL_SUMMARY: تست پرداخت هنوز خطا می‌دهد.\nGOAL_EVIDENCE: pytest failed in test_pay.py\nNEXT_STEP: رفع خطای پرداخت"
        else:
            text = "تست‌ها اصلاح و اجرا شد.\nGOAL_STATUS: REACHED\nGOAL_SUMMARY: تست‌ها سبز شدند.\nGOAL_EVIDENCE: pytest 3 passed\nNEXT_STEP:"
        return {"ok": True, "text": text, "error": "", "session_id": "ses_goal", "latency_ms": 12, "cancelled": False}

    monkeypatch.setattr(store, "_execute_goal_attempt", fake_attempt)
    monkeypatch.setattr(store, "_neuroforge_advisory_for", lambda *args, **kwargs: {"ok": True, "compact": "stub neuroforge report"})
    started = client.post(
        f"/api/projects/{project['id']}/goal/start",
        json={"goal": "تست‌ها سبز شوند", "acceptance_criteria": "pytest exit 0", "max_runtime_seconds": 60, "cooldown_seconds": 0, "room_id": room["id"]},
    )
    assert started.status_code == 200, started.text
    goal_id = started.json()["id"]
    done = _wait_for(
        lambda: (lambda state: state if state.get("status") == "achieved" else None)(client.get(f"/api/projects/{project['id']}/goal").json().get("goal") or {}),
        timeout=8.0,
    )
    assert done["iteration"] == 2 and [item["status"] for item in done["attempts"]] == ["not_reached", "reached"]
    assert calls == [1, 2]
    assert Path(done["output_path"]).is_file() and Path(done["output_path"]).name == "GOAL_MODE_REPORT.md"
    report = Path(done["output_path"]).read_text(encoding="utf-8")
    assert "تست‌ها سبز شوند" in report and "pytest 3 passed" in report and "Attempt 1" in report
    messages = client.get(f"/api/rooms/{room['id']}/messages").json()
    goal_messages = [item for item in messages if (item.get("artifact") or {}).get("action") == "goal-mode"]
    assert len(goal_messages) == 1, "Goal Mode must post the final answer only once, after the goal is reached"
    final = goal_messages[0]
    assert final["artifact"]["ok"] is True and "هدف حالت هدف محقق شد" in final["content"] and "pytest 3 passed" in final["content"]
    assert final["artifact"]["evidence"]["goal_id"] == goal_id and final["artifact"]["evidence"]["iterations"] == 2
    _wait_for(lambda: any("[Goal]" in item["title"] for item in store.list_memory(project["id"])), timeout=4.0)
    _wait_for(lambda: any(event["type"] == "goal.achieved" for event in store.list_timeline(project_id=project["id"])), timeout=4.0)


def test_goal_mode_attempt_streams_live_run_progress_and_visible_tasks(client, sample_project: Path, monkeypatch) -> None:
    store = client.app.state.store
    provider = store.create_provider({
        "name": "Goal Live CLI Mock",
        "kind": "opencode",
        "models": ["goal-cli-model"],
        "config": {"default_model": "goal-cli-model", "timeout_seconds": 300},
    })
    store.set_karen_brain(provider["id"], "goal-cli-model")
    project, room = _create_project_room(client, sample_project, name="Goal Live Project", room_name="Goal Live Chat")
    monkeypatch.setattr(store, "_neuroforge_advisory_for", lambda *args, **kwargs: {"ok": True, "compact": "stub neuroforge report"})
    seen: dict[str, Any] = {}

    def fake_respond(*, agent, provider, prompt, project_path, session_id="", attachments=None, progress=None, cancel_event=None, max_runtime_seconds=None, idle_timeout_seconds=None):
        seen["progress_callable"] = callable(progress)
        seen["budget"] = {"max_runtime_seconds": max_runtime_seconds, "idle_timeout_seconds": idle_timeout_seconds}
        live_before = store.list_runs(room_id=room["id"])
        seen["live_before"] = [(run["status"], run["meta"].get("origin"), len(run["tasks"])) for run in live_before]
        if progress:
            progress({"type": "tool_use", "part": {"callID": "call_live_1", "tool": "bash", "state": {"status": "in_progress", "input": {"command": "pytest -q"}}}})
        live_after = store.list_runs(room_id=room["id"])
        seen["tasks_after_event"] = [str(task["title"]) + " " + str(task["detail"]) for run in live_after for task in run["tasks"]]
        return AdapterReply(
            text="انجام شد.\nGOAL_STATUS: REACHED\nGOAL_SUMMARY: live goal done\nGOAL_EVIDENCE: live test passed\nNEXT_STEP:",
            ok=True,
            action="external-cli",
            evidence={"session_id": "ses_live_goal", "duration_ms": 25},
        )

    monkeypatch.setattr(cli_agents, "respond", fake_respond)
    started = client.post(
        f"/api/projects/{project['id']}/goal/start",
        json={
            "goal": "هدف زنده را کامل کن",
            "verify_command": "اتمام کن",
            "max_runtime_seconds": 21600,
            "cooldown_seconds": 0,
            "room_id": room["id"],
        },
    )
    assert started.status_code == 200, started.text
    assert started.json()["verify_command"] == "", "a conversational Persian phrase must not become a shell verify command"
    goal = _wait_for(
        lambda: (lambda state: state if state.get("status") == "achieved" else None)(client.get(f"/api/projects/{project['id']}/goal").json().get("goal") or {}),
        timeout=8.0,
    )
    assert goal["verify_command"] == ""
    assert seen["progress_callable"] is True, "Goal Mode must request live OpenCode streaming progress"
    assert seen["budget"]["max_runtime_seconds"] >= 21500, "Goal Mode must give each attempt the remaining cycle budget instead of a 20-minute cap"
    assert seen["budget"]["idle_timeout_seconds"] == 1800.0, "Goal Mode must allow long tool runs without treating 5 minutes of silence as a provider error"
    assert any(status == "running" and origin == "goal_mode" and tasks >= 1 for status, origin, tasks in seen["live_before"]), "the Goal attempt must already be a running live run while it executes"
    assert any("pytest" in title.lower() for title in seen["tasks_after_event"]), "tool events must become visible live activity steps"
    runs = client.get(f"/api/runs?room_id={room['id']}").json()
    assert runs, "Goal Mode attempts must appear in the normal runs API used by chat and Ops"
    run = runs[0]
    assert run["meta"].get("origin") == "goal_mode" and run["status"] == "completed" and run["meta"].get("goal_attempt_status") == "reached"
    assert run["todos"] and run["todos"][0]["status"] == "done", "the live Goal run keeps a real prompt todo item"
    assert any(task["status"] == "done" for task in run["tasks"])
    # Natural-language phrases after "دستور تست مستقل:" must never be executed as commands; real commands still parse.
    assert "verify_command" not in goal_support.parse_goal_kwargs("حالت هدف: تست. دستور تست مستقل: اتمام کن")
    assert goal_support.parse_goal_kwargs("verify: `pytest -q`")["verify_command"] == "pytest -q"
    assert goal_support.parse_goal_kwargs("verify command: npm test")["verify_command"] == "npm test"
    assert goal_support.parse_goal_kwargs(r"verify: .\scripts\verify.ps1 -Fast")["verify_command"] == r".\scripts\verify.ps1 -Fast"


def test_goal_mode_exhausted_budget_pauses_as_time_limit_and_resume_gets_fresh_cycle(client, sample_project: Path, monkeypatch) -> None:
    store = client.app.state.store
    provider = store.create_provider({
        "name": "Goal Budget Mock",
        "kind": "opencode",
        "models": ["goal-cli-model"],
        "config": {"default_model": "goal-cli-model", "timeout_seconds": 300},
    })
    store.set_karen_brain(provider["id"], "goal-cli-model")
    project, room = _create_project_room(client, sample_project, name="Goal Budget Project", room_name="Goal Budget Chat")
    monkeypatch.setattr(store, "_neuroforge_advisory_for", lambda *args, **kwargs: {"ok": True, "compact": "stub neuroforge report"})
    calls: list[int] = []

    def slow_timeout(goal_row, project_row, agent, model_provider, model, prompt, iteration, cancel_event):
        calls.append(iteration)
        assert goal_row.get("_remaining_seconds") == 1.0
        time.sleep(1.05)
        return {
            "ok": False,
            "text": "OpenCode could not complete the request. Command timed out after 1s",
            "error": "OpenCode could not complete the request. Command timed out after 1s",
            "session_id": "ses_budget",
            "latency_ms": 1050,
            "cancelled": False,
            "timed_out": True,
            "stream_events": 14,
        }

    monkeypatch.setattr(store, "_execute_goal_attempt", slow_timeout)
    store.start_goal(project["id"], {"goal": "کار طولانی را تمام کن", "max_runtime_seconds": 1, "cooldown_seconds": 0, "room_id": room["id"]})
    paused = _wait_for(
        lambda: (lambda state: state if state and state.get("status") == "paused" else None)(store.get_goal(project["id"])),
        timeout=6.0,
    )
    assert calls == [1]
    assert "Time guard" in paused["last_error"] and "provider errors" not in paused["last_error"].lower()
    last = paused["attempts"][-1]
    assert last["status"] == "time_limit" and "timed out after 1s" in last["summary"]
    assert "14 live agent event" in last["evidence"]

    def reach_after_resume(goal_row, project_row, agent, model_provider, model, prompt, iteration, cancel_event):
        calls.append(iteration)
        time.sleep(0.3)
        return {
            "ok": True,
            "text": "انجام شد.\nGOAL_STATUS: REACHED\nGOAL_SUMMARY: done after resume\nGOAL_EVIDENCE: resumed attempt ran\nNEXT_STEP:",
            "error": "",
            "session_id": "ses_budget",
            "latency_ms": 300,
            "cancelled": False,
            "timed_out": False,
            "stream_events": 1,
        }

    monkeypatch.setattr(store, "_execute_goal_attempt", reach_after_resume)
    resumed = store.resume_goal(project["id"], options={"max_runtime_seconds": 1, "cooldown_seconds": 0})
    assert resumed["status"] == "running" and float(resumed.get("elapsed_seconds") or 0) == 0
    achieved = _wait_for(
        lambda: (lambda state: state if state and state.get("status") == "achieved" else None)(store.get_goal(project["id"])),
        timeout=10.0,
    )
    assert calls == [1, 2], "resuming with a fresh budget must start a new attempt instead of pausing at zero remaining time"
    assert achieved["iteration"] == 2 and achieved["attempts"][0]["status"] == "time_limit"


def test_goal_mode_three_stalled_attempts_keep_real_timeout_cause(client, sample_project: Path, monkeypatch) -> None:
    store = client.app.state.store
    provider = store.create_provider({
        "name": "Goal Stall Mock",
        "kind": "opencode",
        "models": ["goal-cli-model"],
        "config": {"default_model": "goal-cli-model", "timeout_seconds": 300},
    })
    store.set_karen_brain(provider["id"], "goal-cli-model")
    project, room = _create_project_room(client, sample_project, name="Goal Stall Project", room_name="Goal Stall Chat")
    monkeypatch.setattr(store, "_neuroforge_advisory_for", lambda *args, **kwargs: {"ok": True, "compact": "stub neuroforge report"})
    calls: list[int] = []

    def stalled(goal_row, project_row, agent, model_provider, model, prompt, iteration, cancel_event):
        calls.append(iteration)
        return {
            "ok": False,
            "text": "OpenCode could not complete the request. Command timed out after 1800s without output",
            "error": "OpenCode could not complete the request. Command timed out after 1800s without output",
            "session_id": "ses_stalled",
            "latency_ms": 1800000,
            "cancelled": False,
            "timed_out": True,
            "stream_events": 3,
        }

    monkeypatch.setattr(store, "_execute_goal_attempt", stalled)
    store.start_goal(project["id"], {"goal": "کار طولانی را تمام کن", "max_runtime_seconds": 21600, "cooldown_seconds": 0, "room_id": room["id"]})
    blocked = _wait_for(
        lambda: (lambda state: state if state and state.get("status") == "blocked" else None)(store.get_goal(project["id"])),
        timeout=6.0,
    )
    assert calls == [1, 2, 3]
    assert len(blocked["attempts"]) == 3
    assert all("timed out after 1800s without output" in item["summary"] for item in blocked["attempts"])
    assert "timed out after 1800s" in blocked["last_error"] and "provider errors" not in blocked["last_error"].lower()
    goal_messages = [item for item in client.get(f"/api/rooms/{room['id']}/messages").json() if (item.get("artifact") or {}).get("action") == "goal-mode"]
    assert goal_messages and "سه تلاش ناموفق" in goal_messages[-1]["content"]


def test_goal_mode_pause_resume_verification_and_time_guard(client, sample_project: Path, monkeypatch) -> None:
    store = client.app.state.store
    provider = store.create_provider({"name": "Goal Mock 2", "kind": "openai-compatible", "base_url": "http://127.0.0.1:9/v1", "models": ["goal-model"], "config": {"default_model": "goal-model"}})
    store.set_karen_brain(provider["id"], "goal-model")
    project, room = _create_project_room(client, sample_project, name="Goal Resume Project", room_name="Goal Resume Chat")

    mode = {"reach": False}

    def fake_attempt(goal_row, project_row, agent, model_provider, model, prompt, iteration, cancel_event):
        status = "REACHED" if mode["reach"] else "NOT_REACHED"
        return {"ok": True, "text": f"attempt {iteration}\nGOAL_STATUS: {status}\nGOAL_SUMMARY: result {iteration}\nGOAL_EVIDENCE: evidence {iteration}\nNEXT_STEP: next", "error": "", "session_id": "ses_resume", "latency_ms": 5, "cancelled": False}

    monkeypatch.setattr(store, "_execute_goal_attempt", fake_attempt)
    monkeypatch.setattr(store, "_neuroforge_advisory_for", lambda *args, **kwargs: {"ok": True, "compact": "stub neuroforge report"})
    store.start_goal(project["id"], {"goal": "همه تست‌ها سبز شوند", "max_runtime_seconds": 120, "cooldown_seconds": 4, "room_id": room["id"]})
    _wait_for(lambda: (lambda current: current and int(current.get("iteration") or 0) >= 1 and current.get("status") == "running")(store._goal_from_row(store._goal_row(project_id=project["id"]))), timeout=6.0)
    paused = store.pause_goal(project["id"], wait_seconds=4.0)
    assert paused and paused["status"] == "paused" and len(paused["attempts"]) >= 1
    pause_count = len(paused["attempts"])
    mode["reach"] = True
    resumed = store.resume_goal(project["id"], options={"cooldown_seconds": 0})
    assert resumed["status"] == "running"
    achieved = _wait_for(lambda: (lambda state: state if state and state.get("status") == "achieved" else None)(store.get_goal(project["id"])), timeout=6.0)
    assert achieved["iteration"] >= paused["iteration"] + 1 and len(achieved["attempts"]) == pause_count + 1
    assert achieved["attempts"][-1]["status"] == "reached"

    # Reached but independent verification fails -> not accepted; stopping is honest.
    project2, room2 = _create_project_room(client, sample_project, name="Goal Verify Project", room_name="Goal Verify Chat")
    def fake_verify(goal_row, project_row, agent, model_provider, model, prompt, iteration, cancel_event):
        return {
            "ok": True,
            "text": "GOAL_STATUS: REACHED\nGOAL_SUMMARY: claim done\nGOAL_EVIDENCE: only my claim\nNEXT_STEP:",
            "error": "",
            "session_id": "ses_verify",
            "latency_ms": 5,
            "cancelled": False,
        }

    monkeypatch.setattr(store, "_execute_goal_attempt", fake_verify)
    store.start_goal(project2["id"], {"goal": "verify must reject claims", "verify_command": "python -c \"import sys; sys.exit(1)\"", "max_runtime_seconds": 120, "cooldown_seconds": 0, "room_id": room2["id"]})
    _wait_for(lambda: (lambda state: state and len(state.get("attempts") or []) >= 2 and all(item.get("status") == "verification_failed" for item in state["attempts"][-2:]) and state.get("status") == "running")(store._goal_from_row(store._goal_row(project_id=project2["id"]))), timeout=8.0)
    stopped = store.stop_goal(project2["id"], wait_seconds=4.0)
    assert stopped and stopped["status"] == "stopped"
    assert all(item["status"] == "verification_failed" for item in stopped["attempts"])
    goal_messages2 = [item for item in client.get(f"/api/rooms/{room2['id']}/messages").json() if (item.get("artifact") or {}).get("action") == "goal-mode"]
    assert goal_messages2 and goal_messages2[-1]["artifact"]["ok"] is False
    assert "هنوز محقق نشده" in goal_messages2[-1]["content"] or "not confirmed achieved" in goal_messages2[-1]["content"]

    # Time guard pauses instead of claiming success or looping forever.
    project3, room3 = _create_project_room(client, sample_project, name="Goal Guard Project", room_name="Goal Guard Chat")

    def slow_unreached(goal_row, project_row, agent, model_provider, model, prompt, iteration, cancel_event):
        time.sleep(0.05)
        return {"ok": True, "text": "GOAL_STATUS: NOT_REACHED\nGOAL_SUMMARY: still trying\nGOAL_EVIDENCE: none\nNEXT_STEP: try again", "error": "", "session_id": "", "latency_ms": 50, "cancelled": False}

    monkeypatch.setattr(store, "_execute_goal_attempt", slow_unreached)
    store.start_goal(project3["id"], {"goal": "never reachable in test", "max_runtime_seconds": 1, "cooldown_seconds": 0, "room_id": room3["id"]})
    guarded = _wait_for(lambda: (lambda state: state if state and state.get("status") == "paused" and "Time guard" in str(state.get("last_error") or "") else None)(store.get_goal(project3["id"])), timeout=6.0)
    assert guarded["stopped_at"] is None and guarded["attempts"]
    goal_messages3 = [item for item in client.get(f"/api/rooms/{room3['id']}/messages").json() if (item.get("artifact") or {}).get("action") == "goal-mode"]
    assert len(goal_messages3) == 1 and goal_messages3[0]["artifact"]["ok"] is False and ("سقف زمان" in goal_messages3[0]["content"] or "time guard" in goal_messages3[0]["content"].lower())


def test_goal_helpers_and_karen_planner_control(monkeypatch, store, sample_project: Path) -> None:
    assert goal_support.detect_goal_request("تا به این نتیجه نرسیدی جواب نده")["goal"] == ""
    explicit = goal_support.detect_goal_request("تا به نتیجه «تست‌ها سبز شوند» نرسیدی جواب نده")
    assert explicit and explicit["action"] == "start" and "تست‌ها سبز شوند" in explicit["goal"]
    assert goal_support.detect_goal_request("حالت هدف را موقتا متوقف کن")["action"] == "pause"
    assert goal_support.detect_goal_request("حالت هدف را متوقف کن")["action"] == "stop"
    assert goal_support.detect_goal_request("وضعیت حالت هدف چیه")["action"] == "status"
    parsed = goal_support.parse_goal_attempt("کار شد\nGOAL_STATUS: REACHED\nGOAL_SUMMARY: سبز شد\nGOAL_EVIDENCE: 3 passed\nNEXT_STEP:")
    assert parsed["status"] == "reached" and parsed["summary"] == "سبز شد" and parsed["evidence"] == "3 passed"
    assert goal_support.parse_goal_attempt("بدون برچسب")["status"] == "not_reached"

    project = store.create_project({"name": "Karen Access Project", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "Karen Access Room", "kind": "team", "category": "General", "agent_ids": ["agt_karen"]})
    providers = store.list_providers()
    agents = store.list_agents()
    live_plan = karen_planner.parse_intent("برات رفرنس ادد کردم و میزارمت رو حالت inifinity learning", projects=[project], agents=agents, rooms=[room], providers=providers, integrations=[])
    assert live_plan["intent"] == "infinity.start" and live_plan["actions"][0]["action"] == "infinity.start"
    called: list[str] = []
    monkeypatch.setattr(store, "start_infinity", lambda project_id, options=None: called.append(project_id) or {"id": "inf_test", "status": "running", "iteration": 0, "ideas": []})
    result = store._execute_karen_action(live_plan["actions"][0], room=room, project=project, run_id=None, task_id=None, advisory=None, original_message="")
    assert result["ok"] is True and called == [project["id"]]

    # Karen can create/list/pause/resume/delete cron jobs; delete is approval-gated.
    create_plan = karen_planner.parse_intent("هر ۳ ساعت یک بار فایل‌های پروژه را نشان بده", projects=[project], agents=agents, rooms=[room], providers=providers, integrations=[])
    assert create_plan["intent"] == "schedule.create" and create_plan["actions"][0]["args"]["interval_seconds"] == 10800
    create_arg = dict(create_plan["actions"][0]["args"])
    create_arg["project_id"] = project["id"]
    created = store._execute_karen_action({"action": "schedule.create", "args": create_arg}, room=room, project=project, run_id=None, task_id=None, advisory=None, original_message="")
    assert created["ok"] is True and created["job_id"]
    job_id = created["job_id"]
    list_plan = karen_planner.parse_intent("زمان‌بندی‌ها را نشان بده", projects=[project], agents=agents, rooms=[room], providers=providers, integrations=[])
    listed = store._execute_karen_action(list_plan["actions"][0], room=room, project=project, run_id=None, task_id=None, advisory=None, original_message="")
    assert listed["ok"] is True and "هر 3 ساعت" in listed["text"]
    pause_action = {"action": "schedule.pause", "args": {"job_id": job_id}}
    assert "متوقف" in store._execute_karen_action(pause_action, room=room, project=project, run_id=None, task_id=None, advisory=None, original_message="")["text"]
    assert store.get_schedule(job_id)["enabled"] is False
    resume_action = {"action": "schedule.resume", "args": {"job_id": job_id}}
    assert "فعال" in store._execute_karen_action(resume_action, room=room, project=project, run_id=None, task_id=None, advisory=None, original_message="")["text"]
    delete_action = {"action": "schedule.delete", "args": {"job_id": job_id}}
    pending = store._execute_karen_action(delete_action, room=room, project=project, run_id=None, task_id=None, advisory=None, original_message="")
    assert pending["waiting"] is True and pending["interaction"]["kind"] == "approval"
    assert store.get_schedule(job_id)["enabled"] is True
    approved = store.respond_interaction(pending["interaction"]["id"], decision="approve")
    assert approved["interaction"]["status"] == "approved" and approved["continuation_queued"] is False
    assert all(job["id"] != job_id for job in store.list_schedules())

    # Karen can add a reference folder and configure Prompt Enhancer / memory / tasks.
    folder = Path(sample_project).parent / "karen_tools_ref"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "README.md").write_text("# Karen Tools\nAlways verify with tests.\n", encoding="utf-8")
    folder_plan = karen_planner.parse_intent(f"پوشه {folder} را به عنوان مرجع اضافه کن", projects=[project], agents=agents, rooms=[room], providers=providers, integrations=[])
    args = dict(folder_plan["actions"][0]["args"])
    args["project_id"] = project["id"]
    added = store._execute_karen_action({"action": "references.add_folder", "args": args}, room=room, project=project, run_id=None, task_id=None, advisory=None, original_message="")
    assert added["ok"] is True and added["reference_id"]
    _wait_for(lambda: store.get_reference(added["reference_id"], include_chunks=False)["status"] == "ready", timeout=6.0)

    task_plan = karen_planner.parse_intent("به تسک‌ها اضافه کن تست پرداخت را بنویس", projects=[project], agents=agents, rooms=[room], providers=providers, integrations=[])
    task_arg = dict(task_plan["actions"][0]["args"])
    task_arg["project_id"] = project["id"]
    task_result = store._execute_karen_action({"action": "task.create", "args": task_arg}, room=room, project=project, run_id=None, task_id=None, advisory=None, original_message="")
    assert task_result["ok"] is True and any(task["title"] == "تست پرداخت را بنویس" for task in store.list_tasks(project["id"]))

    memory_plan = karen_planner.parse_intent("حافظه را غیرفعال کن", projects=[project], agents=agents, rooms=[room], providers=providers, integrations=[])
    assert memory_plan["actions"][0]["action"] == "settings.update"
    assert store._execute_karen_action(memory_plan["actions"][0], room=room, project=project, run_id=None, task_id=None, advisory=None, original_message="")["ok"] is True
    assert store.get_setting("memory_mode") is False


def test_karen_model_proposed_app_action_executes_with_full_access(client, sample_project: Path, monkeypatch) -> None:
    store = client.app.state.store
    server = MockModelServer(models=["karen-action-model"])
    try:
        provider_id = _connect_provider(client, server, "Karen Action Mock", ["karen-action-model"])
        store.set_karen_brain(provider_id, "karen-action-model")
        project, room = _create_project_room(client, sample_project, name="Rename Me", room_name="Karen Action Chat")

        def chat_handler(body: dict[str, Any]):
            request_text = _all_text({"body": body})
            if "ACTION CATALOG" in request_text:
                return _make_chat(body, json.dumps({"actions": [{"action": "project.update", "args": {"project_id": project["id"], "name": "Renamed By Karen"}, "title": "Rename project"}]}, ensure_ascii=False))
            return _make_chat(body, "پاسخ عادی")

        server.chat_handler = chat_handler
        # The deterministic planner now renames projects by itself (no model call at all, see test_039_rename.py).
        # This test keeps the legacy path covered: the planner recognises nothing, so Karen asks her model and
        # executes exactly what the model proposes.
        monkeypatch.setattr(karen_planner, "parse_intent", lambda *args, **kwargs: {"intent": "", "actions": []})
        response = client.post(f"/api/rooms/{room['id']}/messages", json={"content": "اسم پروژه را به Renamed By Karen تغییر بده", "recipient_id": "agt_karen", "dispatch": False})
        assert response.status_code == 200, response.text
        replies = store.dispatch_message(response.json()["id"])
        assert replies and replies[0]["artifact"]["ok"] is True
        assert store.get_project(project["id"])["name"] == "Renamed By Karen"
        assert len(server.requests) == 1, "the proposed application action should execute without a second model call"
        request_text = _all_text(server.requests[0])
        assert "ACTION CATALOG" in request_text and project["id"] in request_text and "project.update" in request_text
        assert "به‌روزرسانی شد" in replies[0]["content"] or ("Renamed By Karen" in replies[0]["content"] and "تغییر کرد" in replies[0]["content"])
    finally:
        server.close()



def test_every_model_prompt_runs_fresh_neuroforge_plan_analyze_and_security_when_relevant(client, sample_project: Path, monkeypatch) -> None:
    store = client.app.state.store
    calls: dict[str, list[str]] = {"plan": [], "analyze": [], "security": []}

    def fake_plan(path: str, request_text: str, mode: str | None = None, timeout: int = 180):
        calls["plan"].append(request_text)
        return {
            "ok": True,
            "data": {
                "mode": "full_engineering",
                "intent": {"mode": "full_engineering"},
                "blueprint": {
                    "goal": "Fix authentication flow",
                    "steps": [{"title": "Inspect auth", "description": "Read auth module and map risks"}],
                    "acceptance_criteria": ["Auth tests pass"],
                    "risks": ["Token leak"],
                },
                "discovered_requirements": [{"title": "Rate limiting", "coverage": "missing"}],
                "gate": {"status": "PASS"},
            },
        }

    def fake_analyze(path: str, timeout: int = 180):
        calls["analyze"].append(path)
        return {
            "ok": True,
            "data": {
                "overview": {"file_count": 12, "symbol_count": 34, "edge_count": 8, "parse_errors": [], "largest_files": [{"file": "calc.py", "size": 1200}]},
                "architecture": {"stack": ["FastAPI", "React"]},
                "routes": [{"path": "/x"}],
                "test_files": ["test_calc.py"],
            },
        }

    def fake_security(path: str, timeout: int = 120):
        calls["security"].append(path)
        return {"ok": True, "data": {"findings": [{"severity": "high", "title": "Hardcoded secret marker", "file": "calc.py", "line": 3}], "high_or_critical": 1}}

    monkeypatch.setattr(store.bridge, "plan", fake_plan)
    monkeypatch.setattr(store.bridge, "analyze", fake_analyze)
    monkeypatch.setattr(store.bridge, "security", fake_security)
    server = MockModelServer(models=["advisory-main"])
    try:
        provider_id = _connect_provider(client, server, "Advisory Mock", ["advisory-main"])
        store.set_karen_brain(provider_id, "advisory-main")
        project, room = _create_project_room(client, sample_project, name="Advisory Project", room_name="Advisory Room")

        first = client.post(f"/api/rooms/{room['id']}/messages", json={"content": "یک متن کوتاه دربارهٔ معماری برنامه بنویس", "recipient_id": "agt_karen", "dispatch": False}).json()
        replies = store.dispatch_message(first["id"])
        assert replies and replies[0]["artifact"]["ok"] is True
        assert len(calls["plan"]) == 1 and len(calls["analyze"]) == 1 and len(calls["security"]) == 0
        first_request = server.requests[-1]
        prompt_text = _all_text(first_request)
        assert "[NeuroForge plan advisory" in prompt_text
        assert "NeuroForge real runs for this prompt: sources=plan+analyze" in prompt_text
        assert "Inspect auth — Read auth module and map risks" in prompt_text
        assert "Auth tests pass" in prompt_text and "Rate limiting [missing]" in prompt_text
        assert "files=12; symbols=34" in prompt_text and "test_files=1" in prompt_text and "calc.py" in prompt_text
        assert "fresh plan + analyze" in prompt_text and "never invent NeuroForge output" in prompt_text
        advisory = replies[0]["artifact"]["evidence"]["neuroforge_advisory"]
        assert advisory["ok"] is True and advisory["checks"] == {"plan": True, "analyze": True, "security": None}
        run = next(item for item in store.list_runs(room_id=room["id"]) if item.get("trigger_message_id") == first["id"])
        assert any("NeuroForge real plan+analyze" in (task.get("detail") or "") for task in run["tasks"])
        assert any("Auth tests pass" in (task.get("result") or "") for task in run["tasks"])

        second = client.post(f"/api/rooms/{room['id']}/messages", json={"content": "یک متن کوتاه دربارهٔ امنیت ورود کاربران بنویس", "recipient_id": "agt_karen", "dispatch": False}).json()
        replies2 = store.dispatch_message(second["id"])
        assert replies2 and replies2[0]["artifact"]["ok"] is True
        assert len(calls["plan"]) == 2 and len(calls["analyze"]) == 2 and len(calls["security"]) == 1
        second_prompt = _all_text(server.requests[-1])
        assert "sources=plan+analyze+security" in second_prompt
        assert "[high] Hardcoded secret marker (calc.py:3)" in second_prompt
        advisory2 = replies2[0]["artifact"]["evidence"]["neuroforge_advisory"]
        assert advisory2["checks"] == {"plan": True, "analyze": True, "security": True}

        opencode_context = store._build_room_context(
            {"id": "agt_test_opencode", "name": "Coder", "role": "Engineer", "engine": "opencode", "config": {}},
            room,
            project,
            first,
        )
        assert "fresh plan + analyze" in opencode_context["system_prompt"]
        assert "bundled NeuroForge MCP server attached" in opencode_context["system_prompt"] and "neuroforge_plan" in opencode_context["system_prompt"]
    finally:
        server.close()


def test_opencode_normal_run_attaches_neuroforge_mcp_without_breaking_existing_env(monkeypatch, sample_project: Path) -> None:
    captured: dict[str, Any] = {}

    def fake_run(command, prompt, *, cwd=None, timeout=120, max_output=4_000_000, idle_timeout=None, on_event=None, env_overrides=None, cancel_event=None, **kwargs):
        captured.update({"command": list(command), "env_overrides": env_overrides, "cwd": cwd})
        output = json.dumps({"type": "text", "sessionID": "ses_mcp", "part": {"type": "text", "text": "با ابزار NeuroForge بررسی شد"}}, ensure_ascii=False)
        return {"ok": True, "output": output, "exit_code": 0, "duration_ms": 12, "error": ""}

    monkeypatch.setattr(cli_agents, "resolve_executable", lambda _provider: "opencode")
    monkeypatch.setattr(cli_agents, "run_configured_command", fake_run)
    provider = {"id": "prov-opencode", "kind": "opencode", "config": {"default_model": "opencode-go/deepseek-v4.1-flash", "auto_approve": True}}
    agent = {"id": "agt_mcp", "name": "Coder", "role": "Engineer", "model": "opencode-go/deepseek-v4.1-flash", "config": {}}

    monkeypatch.setenv("OPENCODE_CONFIG_CONTENT", json.dumps({"theme": "dark"}))
    reply = cli_agents.respond(agent=agent, provider=provider, prompt="بررسی کن", project_path=str(sample_project))
    assert reply.ok is True and reply.text == "با ابزار NeuroForge بررسی شد"
    overrides = captured["env_overrides"] or {}
    assert "OPENCODE_CONFIG_CONTENT" in overrides
    config = json.loads(overrides["OPENCODE_CONFIG_CONTENT"])
    assert config["theme"] == "dark"
    server = config["mcp"]["servers"]["neuroforge"]
    assert server["type"] == "local" and server["disabled"] is False and server["protocol"] == "legacy"
    assert server["command"][-2:] == ["--project", str(Path(sample_project).resolve())]
    assert "<PROJECT_PATH>" not in json.dumps(config)
    assert server["command"]
    assert any("--model" in item for item in captured["command"])

    monkeypatch.setenv("OPENCODE_CONFIG_CONTENT", "{not-json")
    cli_agents.respond(agent=agent, provider=provider, prompt="بررسی کن", project_path=str(sample_project))
    overrides = captured["env_overrides"] or {}
    assert "OPENCODE_CONFIG_CONTENT" not in overrides, "malformed user config must not be overwritten"
    assert overrides.get("OPENCODE_DISABLE_MODELS_FETCH") == "1"
    assert cli_agents.neuroforge_mcp_overrides({"kind": "claude-code"}, str(sample_project)) == {}
    assert cli_agents.neuroforge_mcp_overrides(provider, "") == {}


def test_goal_mode_prompt_also_gets_real_neuroforge_plan_and_analyze(monkeypatch, store, sample_project: Path) -> None:
    calls: list[str] = []

    def fake_plan(path: str, request_text: str, mode: str | None = None, timeout: int = 180):
        calls.append("plan")
        return {"ok": True, "data": {"mode": "full_engineering", "blueprint": {"goal": f"Goal plan for {request_text[:30]}", "steps": [{"title": "Verify goal", "description": "Run the real checks"}]}, "gate": {"status": "PASS"}}}

    def fake_analyze(path: str, timeout: int = 180):
        calls.append("analyze")
        return {"ok": True, "data": {"overview": {"file_count": 7, "symbol_count": 11, "edge_count": 2, "parse_errors": []}, "architecture": {"stack": ["Python"]}, "test_files": ["test_goal.py"], "routes": []}}

    monkeypatch.setattr(store.bridge, "plan", fake_plan)
    monkeypatch.setattr(store.bridge, "analyze", fake_analyze)
    project = store.create_project({"name": "Goal Advisory", "path": str(sample_project)})
    agent = store._get_agent("agt_karen")
    row = {"goal": "همه تست‌ها سبز شوند", "acceptance_criteria": "pytest", "verify_command": "pytest -q", "project_id": project["id"], "agent_id": "agt_karen"}
    prompt = store._goal_prompt(row, project, agent, [], 1, 3600)
    assert calls == ["plan", "analyze"]
    assert "[NeuroForge plan advisory" in prompt and "Goal plan for" in prompt and "Verify goal — Run the real checks" in prompt
    assert "sources=plan+analyze" in prompt and "files=7; symbols=11" in prompt and "fresh runs for this prompt" in prompt
    assert "GOAL_STATUS" in prompt and "pytest -q" in prompt
