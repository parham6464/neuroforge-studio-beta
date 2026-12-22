from __future__ import annotations

import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from studio_backend import karen as karen_planner
from studio_backend.adapters import base as adapters_base
from studio_backend.adapters import cli_agents


def _stream(*events: dict[str, Any]) -> str:
    return "\n".join(json.dumps(event, ensure_ascii=False) for event in events)


class _ChatServer:
    def __init__(self, status: int = 200) -> None:
        self.status = status
        self.requests: list[dict[str, Any]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args: Any) -> None:
                return

            def _send(self, status: int, payload: dict[str, Any]) -> None:
                data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:  # noqa: N802
                outer.requests.append({"method": "GET", "path": self.path, "body": None})
                if self.path.endswith("/models"):
                    self._send(200, {"data": [{"id": "test-main"}]})
                else:
                    self._send(404, {"error": "not found"})

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
                outer.requests.append({"method": "POST", "path": self.path, "body": body})
                if not self.path.endswith("/chat/completions"):
                    self._send(404, {"error": "not found"})
                    return
                if outer.status != 200:
                    self._send(outer.status, {"error": {"message": "upstream unavailable"}})
                    return
                self._send(
                    200,
                    {
                        "model": body.get("model") or "test-main",
                        "choices": [{"message": {"role": "assistant", "content": "پاسخ مدل آزمایشی: کار را از همان مرحله ادامه دادم."}}],
                        "usage": {"prompt_tokens": 30, "completion_tokens": 12},
                    },
                )

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def _wait_for(predicate, timeout: float = 8.0, interval: float = 0.05):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    return None


def test_bare_continue_intent_is_work_resume_not_infinity() -> None:
    project = {"id": "prj_x", "name": "Sample", "path": "C:/sample"}
    plan = karen_planner.parse_intent("ادامه بده کارتو", projects=[project], agents=[], rooms=[], providers=[], integrations=[])
    assert plan["intent"] == "work.resume"
    assert plan["actions"][0]["action"] == "work.resume"
    infinity_plan = karen_planner.parse_intent("ادامه بده اینفینیتی لرنینگ", projects=[project], agents=[], rooms=[], providers=[], integrations=[])
    assert infinity_plan["intent"] == "infinity.resume"
    assert infinity_plan["actions"][0]["action"] == "infinity.resume"


def test_plan_for_request_is_tailored_and_language_aware() -> None:
    from studio_backend import progress_plan

    fa_build = progress_plan.plan_for_request("لطفاً این باگ را درست کن و تست بگیر", attachments=[{"name": "error.log"}])
    fa_titles = [item["title"] for item in fa_build]
    assert 3 <= len(fa_titles) <= 5
    assert any("تغییر" in title for title in fa_titles)
    assert any("آزمون" in title for title in fa_titles)
    assert all("NeuroForge advisory" not in title and "Reply:" not in title for title in fa_titles)

    fa_report = progress_plan.plan_for_request("گزارش کاملی از وضعیت پروژه و فایلها بده")
    report_titles = [item["title"] for item in fa_report]
    assert any("گزارش" in title for title in report_titles)
    assert len(report_titles) >= 3

    fa_resume = progress_plan.plan_for_request("ادامه بده کارتو")
    resume_titles = [item["title"] for item in fa_resume]
    assert any("نیمه" in title or "قبلی" in title for title in resume_titles)
    assert any("ادامه" in title for title in resume_titles)

    en_fix = progress_plan.plan_for_request("Fix the failing test and run pytest", agent_names=["Tester"])
    en_titles = [item["title"] for item in en_fix]
    assert any("change" in title.lower() or "fix" in title.lower() for title in en_titles)
    assert any("test" in title.lower() for title in en_titles)
    assert "summar" in en_titles[-1].lower() or "reply" in en_titles[-1].lower()


def test_friendly_failure_and_reply_style_helpers() -> None:
    from studio_backend import reply_style

    timeout_fa = reply_style.friendly_failure_text("Command timed out after 300s", "fa", agent_name="کارن")
    assert "زمان" in timeout_fa and "ادامه" in timeout_fa
    assert "Command timed out" not in timeout_fa and "300s" not in timeout_fa
    failure_fa = reply_style.friendly_failure_text("Model connection failed after 2 attempt(s): HTTP 400 upstream unavailable", "fa", agent_name="کارن")
    assert "Command timed out" not in failure_fa and "failed after" not in failure_fa and "HTTP 400" not in failure_fa
    failure_en = reply_style.friendly_failure_text("Command timed out after 300s", "en", agent_name="Karen")
    assert "timed out" not in failure_en.lower() or "ran out of time" in failure_en.lower()
    assert "continue" in failure_en.lower()

    assert reply_style.detect_language("سلام، حالا ادامه بده") == "fa"
    assert reply_style.detect_language("Please continue the work") == "en"
    assert reply_style.polish_reply_text("  خط اول  \r\n\r\n\r\n\r\nخط دوم   ") == "خط اول\n\nخط دوم"
    assert "human" in reply_style.SYSTEM_STYLE_INSTRUCTION.lower() or "warm" in reply_style.SYSTEM_STYLE_INSTRUCTION.lower()
    assert "user" in reply_style.SESSION_STYLE_REMINDER.lower() or "زبان" in reply_style.SESSION_STYLE_REMINDER
    assert "raw" in reply_style.SYSTEM_STYLE_INSTRUCTION.lower() or "json" in reply_style.SYSTEM_STYLE_INSTRUCTION.lower()


def test_context_keeps_old_key_request_memory_and_session_continuity(store, sample_project: Path) -> None:
    project = store.create_project({"name": "Continuity", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "Memory room", "kind": "team", "category": "General", "agent_ids": ["agt_karen"]})
    store.add_memory(project["id"], {"kind": "rule", "title": "پاسخ فارسی", "content": "همیشه کوتاه و فارسی جواب بده"})
    store._insert_message(room["id"], sender_type="user", sender_id=None, sender_name="You", recipient_id="agt_karen", kind="message", content="پروژهٔ Falcon را با هستهٔ اصلی بساز و نامش را حفظ کن", requires_response=False)
    for index in range(16):
        store._insert_message(room["id"], sender_type="agent", sender_id="agt_karen", sender_name="Karen", recipient_id="all", kind="message", content=f"پیام تکمیلی شمارهٔ {index} دربارهٔ کارهای عادی پروژه", requires_response=False)
    new_message = store._insert_message(room["id"], sender_type="user", sender_id=None, sender_name="You", recipient_id="agt_karen", kind="message", content="حالا قدم بعدی چیست؟", requires_response=False)
    context = store._build_room_context(store._get_agent("agt_karen"), store.get_room(room["id"]), project, new_message)

    session_prompt = context["cli_session_prompt"]
    assert "Falcon" in session_prompt, "older key user request should survive compaction into the session prompt"
    assert "همیشه کوتاه و فارسی جواب بده" in session_prompt
    assert "[Conversation memory" in session_prompt or "Recent conversation" in session_prompt
    assert "NeuroForge advisory analysis is mandatory" in context["system_prompt"]
    assert "human" in context["system_prompt"].lower() or "warm" in context["system_prompt"].lower()
    assert "raw" in context["system_prompt"].lower() or "JSON" in context["system_prompt"]
    assert context["metrics"]["history_tokens_estimate"] > 0


def test_run_streaming_command_emits_events_and_times_out_on_idle() -> None:
    code = (
        "import json, sys, time;"
        "print(json.dumps({'type':'step_start','sessionID':'ses_stream'}), flush=True);"
        "time.sleep(0.1);"
        "print(json.dumps({'type':'text','text':'سلام از استریم'}), flush=True)"
    )
    events: list[dict[str, Any]] = []
    started = time.perf_counter()
    result = adapters_base.run_configured_command(
        [sys.executable, "-u", "-c", code],
        "test prompt",
        timeout=8,
        idle_timeout=5,
        on_event=events.append,
    )
    assert result["ok"] is True
    assert [event.get("type") for event in events] == ["step_start", "text"]
    assert time.perf_counter() - started < 6

    slow_code = "import json, time; print(json.dumps({'type':'text','text':'early'}), flush=True); time.sleep(20)"
    idle_events: list[dict[str, Any]] = []
    started = time.perf_counter()
    idle_result = adapters_base.run_configured_command(
        [sys.executable, "-u", "-c", slow_code],
        "test prompt",
        timeout=8,
        idle_timeout=0.7,
        on_event=idle_events.append,
    )
    elapsed = time.perf_counter() - started
    assert idle_result["ok"] is False
    assert "timed out" in str(idle_result.get("error") or "").lower()
    assert elapsed < 5
    assert len(idle_events) == 1 and idle_events[0].get("type") == "text"


def test_opencode_respond_uses_streaming_idle_timeout_when_progress_given(monkeypatch) -> None:
    monkeypatch.setattr(cli_agents, "resolve_executable", lambda _provider: "opencode")
    captured: dict[str, Any] = {}

    def fake_run(command, prompt, *, cwd=None, timeout=120, max_output=4_000_000, idle_timeout=None, on_event=None, env_overrides=None, cancel_event=None):
        captured.update(command=list(command), timeout=timeout, idle_timeout=idle_timeout, on_event=on_event)
        if on_event:
            on_event({"type": "step_start", "sessionID": "ses_stream"})
            on_event({"type": "text", "sessionID": "ses_stream", "part": {"type": "text", "text": "پاسخ استریمی"}})
        return {
            "ok": True,
            "output": _stream(
                {"type": "step_start", "sessionID": "ses_stream", "part": {"type": "step-start"}},
                {"type": "text", "sessionID": "ses_stream", "part": {"type": "text", "text": "پاسخ استریمی"}},
                {"type": "step_finish", "sessionID": "ses_stream", "part": {"type": "step-finish"}},
            ),
            "exit_code": 0,
            "duration_ms": 50,
            "error": "",
        }

    monkeypatch.setattr(cli_agents, "run_configured_command", fake_run)
    provider = {"id": "prov-opencode", "kind": "opencode", "config": {"timeout_seconds": 30, "max_runtime_seconds": 200, "auto_approve": True}}
    agent = {"id": "agt_test", "name": "Tester", "role": "Developer", "model": "opencode-go/deepseek-v4.1-flash", "config": {}}
    seen: list[dict[str, Any]] = []
    reply = cli_agents.respond(agent=agent, provider=provider, prompt="سلام", project_path=None, progress=seen.append)
    assert reply.ok is True and reply.text == "پاسخ استریمی"
    assert callable(captured["on_event"])
    assert captured["idle_timeout"] == 30
    assert captured["timeout"] == 200


def test_opencode_timeout_preserves_real_reason_and_goal_budget(monkeypatch) -> None:
    monkeypatch.setattr(cli_agents, "resolve_executable", lambda _provider: "opencode")
    captured: dict[str, Any] = {}
    timed_out_output = _stream(
        {"type": "step_start", "sessionID": "ses_long", "part": {"type": "step-start"}},
        {"type": "tool_use", "sessionID": "ses_long", "part": {"type": "tool", "tool": "shell", "state": {"status": "running", "input": {"command": "run backtest"}}}},
    )

    def fake_run(command, prompt, *, cwd=None, timeout=120, max_output=4_000_000, idle_timeout=None, on_event=None, env_overrides=None, cancel_event=None):
        captured.update(command=list(command), timeout=timeout, idle_timeout=idle_timeout)
        return {
            "ok": False,
            "output": timed_out_output,
            "exit_code": None,
            "duration_ms": 21600000,
            "error": "Command timed out after 21600s",
            "cancelled": False,
        }

    monkeypatch.setattr(cli_agents, "run_configured_command", fake_run)
    provider = {"id": "prov-opencode", "kind": "opencode", "config": {"timeout_seconds": 300, "default_model": "opencode-go/deepseek-v4.1-flash"}}
    agent = {"id": "agt_test", "name": "Tester", "role": "Developer", "model": "opencode-go/deepseek-v4.1-flash", "config": {}}
    reply = cli_agents.respond(
        agent=agent,
        provider=provider,
        prompt="goal",
        project_path=None,
        progress=lambda _event: None,
        max_runtime_seconds=21600,
        idle_timeout_seconds=1800,
    )
    assert captured["timeout"] == 21600
    assert captured["idle_timeout"] == 1800
    assert reply.ok is False
    assert reply.text == "OpenCode could not complete the request. Command timed out after 21600s"
    assert "no final text answer" not in reply.text.lower()
    assert reply.evidence["timed_out"] is True
    assert reply.evidence["session_id"] == "ses_long"
    assert reply.evidence["stream_events"] == 2
    assert reply.evidence["retryable"] is True


def test_run_streaming_command_prompt_cancel_kills_child_quickly() -> None:
    import threading

    cancel_event = threading.Event()
    events: list[dict[str, Any]] = []

    def on_event(event: dict[str, Any]) -> None:
        events.append(event)
        cancel_event.set()

    code = "import json, time; print(json.dumps({'type':'step_start','sessionID':'ses_cancel'}), flush=True); time.sleep(20)"
    started = time.perf_counter()
    result = adapters_base.run_configured_command(
        [sys.executable, "-u", "-c", code],
        "test prompt",
        timeout=15,
        idle_timeout=10,
        on_event=on_event,
        cancel_event=cancel_event,
    )
    elapsed = time.perf_counter() - started
    assert result["ok"] is False
    assert result.get("cancelled") is True
    assert "cancelled" in str(result.get("error") or "").lower()
    assert elapsed < 5
    assert len(events) == 1 and events[0].get("type") == "step_start"


def test_cancel_run_endpoint_and_doctor_report(client) -> None:
    import threading

    store = client.app.state.store
    run = store._create_run(kind="karen", title="Long task", project_id=None, room_id=None)
    event = threading.Event()
    store._run_cancel_events[run["id"]] = event
    cancelled = client.post(f"/api/runs/{run['id']}/cancel")
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["ok"] is True and cancelled.json()["cancel_requested"] is True
    assert event.is_set()
    doctor = client.get("/api/doctor")
    assert doctor.status_code == 200, doctor.text
    payload = doctor.json()
    assert "checks" in payload and "neuroforge_engine" in payload["checks"] and "data_dir" in payload["checks"]
    assert payload["checks"]["data_dir"]["ok"] is True
    assert payload["checks"]["neuroforge_engine"]["ok"] is True


def test_cli_progress_updates_tailored_tasks_and_syncs_todowrite(store, sample_project: Path) -> None:
    project = store.create_project({"name": "Progress", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "Progress room", "kind": "team", "category": "General", "agent_ids": ["agt_karen"]})
    run = store._create_run(kind="karen", title="بررسی فایل", project_id=project["id"], room_id=room["id"])
    task = store._add_run_task(run["id"], "فهم درخواست و مرور گفتگو", status="in_progress", progress=10)
    state: dict[str, Any] = {}

    read_event = {
        "type": "tool_use",
        "sessionID": "ses_x",
        "part": {
            "type": "tool",
            "tool": "read",
            "callID": "call_1",
            "state": {"status": "completed", "input": {"path": "calc.py"}, "output": "def add..."},
        },
    }
    store._handle_cli_progress(run["id"], task["id"], read_event, state)
    updated = store.get_run(run["id"])
    combined = " ".join((item.get("title") or "") + " " + (item.get("detail") or "") for item in updated["tasks"])
    assert "calc.py" in combined
    assert any(item["status"] == "done" and "خواندن" in item["title"] for item in updated["tasks"])
    assert any(item["status"] == "in_progress" for item in updated["tasks"])

    todo_event = {
        "type": "tool_use",
        "sessionID": "ses_x",
        "part": {
            "type": "tool",
            "tool": "todowrite",
            "callID": "call_2",
            "state": {
                "status": "completed",
                "input": {
                    "todos": [
                        {"content": "بررسی کدهای اصلی", "status": "in_progress"},
                        {"content": "اجرای تستها", "status": "pending"},
                        {"content": "جمعبندی نتیجه", "status": "completed"},
                    ]
                },
            },
        },
    }
    store._handle_cli_progress(run["id"], task["id"], todo_event, state)
    synced = store.get_run(run["id"])
    titles = [item["title"] for item in synced["todos"]]
    assert titles == ["بررسی کدهای اصلی", "اجرای تستها", "جمعبندی نتیجه"]
    statuses = {item["title"]: item["status"] for item in synced["todos"]}
    assert statuses["بررسی کدهای اصلی"] == "in_progress"
    assert statuses["اجرای تستها"] == "todo"
    assert statuses["جمعبندی نتیجه"] == "done"
    # todowrite replaces only the overall todo list; live activity steps remain.
    activity_titles = [item["title"] for item in synced["tasks"]]
    assert any("calc.py" in title and "خواندن" in title for title in activity_titles)
    assert not any(title == "اجرای تستها" for title in activity_titles)


def test_resume_failed_run_continues_original_request_with_friendly_error(client, sample_project: Path) -> None:
    server = _ChatServer(status=400)
    provider_id = ""
    try:
        connected = client.post(
            "/api/providers/connect",
            json={"name": "Resume Mock", "kind": "openai-compatible", "base_url": server.base_url, "api_key": "resume-test-key", "models": ["test-main"], "model": "test-main"},
        )
        assert connected.status_code == 200, connected.text
        provider_id = connected.json()["provider"]["id"]
        store = client.app.state.store
        store.set_karen_brain(provider_id, "test-main")
        project = client.post("/api/projects", json={"name": "Resume Project", "path": str(sample_project)}).json()
        room = client.post(
            f"/api/projects/{project['id']}/rooms",
            json={"name": "Resume room", "kind": "team", "category": "General", "agent_ids": ["agt_karen"]},
        ).json()

        first = client.post(
            f"/api/rooms/{room['id']}/messages",
            json={"content": "لطفاً یک نظر کوتاه دربارهٔ معماری بده", "recipient_id": "agt_karen", "dispatch": False},
        ).json()
        failed_replies = store.dispatch_message(first["id"])
        assert failed_replies, "Karen produced no reply for the failing turn"
        failed_reply = failed_replies[0]
        assert failed_reply["artifact"]["ok"] is False, (failed_reply["content"], failed_reply["artifact"], [(req["method"], req["path"]) for req in server.requests])
        assert "Command timed out" not in failed_reply["content"]
        assert "failed after" not in failed_reply["content"]
        assert any("\u0600" <= char <= "\u06ff" for char in failed_reply["content"])
        assert failed_reply["artifact"]["evidence"].get("raw_error")
        failed_run = next(run for run in store.list_runs(room_id=room["id"]) if run["status"] == "failed")
        first_titles = [item["title"] for item in failed_run["tasks"]]
        assert "Understand request & prepare compact context" not in first_titles
        assert "NeuroForge advisory analysis (mandatory)" not in first_titles
        assert any("مرور" in title or "درخواست" in title or "پاسخ" in title for title in first_titles)

        server.status = 200
        server.requests.clear()
        resume_message = client.post(
            f"/api/rooms/{room['id']}/messages",
            json={"content": "ادامه بده کارتو", "recipient_id": "agt_karen", "dispatch": False},
        ).json()
        resumed_replies = store.dispatch_message(resume_message["id"])
        assert resumed_replies and resumed_replies[0]["artifact"]["ok"] is True, resumed_replies[0]["content"] if resumed_replies else "no reply"
        resumed_reply = resumed_replies[0]
        assert "پاسخ مدل آزمایشی" in resumed_reply["content"]
        assert "کار متوقف‌شده‌ای برای ادامه پیدا نکردم" not in resumed_reply["content"]
        evidence = resumed_reply["artifact"]["evidence"]
        assert (evidence.get("resume") or {}).get("target_run_id") == failed_run["id"]
        assert (evidence.get("resume") or {}).get("target_title")

        chat_requests = [item for item in server.requests if item["method"] == "POST" and item["path"].endswith("/chat/completions")]
        assert chat_requests, "resumed work did not call Karen's model"
        prompt_text = json.dumps(chat_requests[-1]["body"].get("messages") or [], ensure_ascii=False)
        assert "یک نظر کوتاه دربارهٔ معماری بده" in prompt_text
        assert "ادامه" in prompt_text

        latest_run = next(run for run in store.list_runs(room_id=room["id"]) if run["id"] != failed_run["id"] and run["status"] == "completed")
        resume_titles = [item["title"] for item in latest_run["tasks"]]
        assert any("ادامه" in title or "نیمه" in title or "قبلی" in title for title in resume_titles)
        assert all(item["status"] == "done" for item in latest_run["tasks"])
        old_run = store.get_run(failed_run["id"])
        assert old_run["meta"].get("resumed_by_run_id") == latest_run["id"]
        timeline = store.list_timeline(project_id=project["id"])
        assert any(event["type"] == "run.resumed" for event in timeline)
    finally:
        if provider_id:
            try:
                client.delete(f"/api/providers/{provider_id}")
            except Exception:
                pass
        server.close()
