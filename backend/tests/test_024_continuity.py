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

    fresh_prompt = context["cli_prompt"]
    assert "Falcon" in fresh_prompt, "older key user request should survive compaction into the fresh prompt"
    assert "همیشه کوتاه و فارسی جواب بده" in fresh_prompt
    assert "[Conversation memory" in fresh_prompt or "Recent conversation" in fresh_prompt
    session_prompt = context["cli_session_prompt"]
    # A resumed OpenCode session already holds history/memory from its first turn, so the resumed
    # prompt is only the small cache-friendly delta (the new message), never duplicated history.
    assert "Falcon" not in session_prompt and "حالا قدم بعدی" in session_prompt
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

    def fake_run(command, prompt, *, cwd=None, timeout=120, max_output=4_000_000, idle_timeout=None, on_event=None, env_overrides=None, cancel_event=None, **kwargs):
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

    def fake_run(command, prompt, *, cwd=None, timeout=120, max_output=4_000_000, idle_timeout=None, on_event=None, env_overrides=None, cancel_event=None, **kwargs):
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


def test_strip_leading_continuation_preamble_is_general_and_safe() -> None:
    from studio_backend import reply_style

    fa_text = (
        "از بررسی وضعیت فعلی پروژه و تست‌ها ادامه می‌دهم تا ببینم کار قبلی دقیقاً کجا متوقف شده است."
        "پروژه کامل شد و همهٔ تست‌ها سبز شدند."
    )
    fa_clean, fa_preamble = reply_style.strip_leading_continuation_preamble(fa_text)
    assert fa_clean == "پروژه کامل شد و همهٔ تست‌ها سبز شدند."
    assert "ادامه می‌دهم" in fa_preamble

    en_text = "I'll continue by checking the current state and tests to see where the previous work stopped.\n\nThe site is fixed."
    en_clean, en_preamble = reply_style.strip_leading_continuation_preamble(en_text)
    assert en_clean == "The site is fixed."
    assert "continue" in en_preamble.lower()

    plain = "همه تست‌ها پاس شدند و پروژه کامل است."
    clean_plain, preamble_plain = reply_style.strip_leading_continuation_preamble(plain)
    assert clean_plain == plain and preamble_plain == ""


def test_continue_posts_immediate_ack_and_routes_prompt_through_neuroforge_before_model(store, sample_project: Path, monkeypatch) -> None:
    project = store.create_project({"name": "Continue Project", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "Continue room", "kind": "team", "category": "General", "agent_ids": ["agt_karen"]})
    trigger = store.post_message(room["id"], {"content": "پروژهٔ تستی را کامل کن و تست‌ها را اجرا کن", "recipient_id": "agt_karen", "dispatch": False})
    old_run = store._create_run(kind="karen", title="پروژهٔ تستی را کامل کن و تست‌ها را اجرا کن", project_id=project["id"], room_id=room["id"], trigger_message_id=trigger["id"])
    store._add_run_task(old_run["id"], "اجرای تست‌ها و بررسی نهایی", status="failed", detail="تست‌ها هنوز کامل نشده‌اند")
    store._finish_run(old_run["id"], status="failed", summary="All replies failed.")

    order: list[str] = []
    advisory_calls: list[str] = []
    advisory_saw_ack: list[bool] = []
    model_calls: list[dict[str, Any]] = []
    model_started = threading.Event()
    release_model = threading.Event()

    def fake_advisory(project_arg, request_text, **kwargs):
        order.append("neuroforge")
        advisory_calls.append(request_text)
        advisory_saw_ack.append(any((item.get("artifact") or {}).get("action") == "continuation-ack" for item in store.list_messages(room["id"], limit=30)))
        return {"ok": True, "compact": "NF-CONTINUATION-PLAN", "mode": "full_engineering", "gate": "INCOMPLETE", "checks": {"plan": True, "analyze": True}, "errors": []}

    def fake_model(agent, room_arg, project_arg, message_arg, *, run_id=None, run_task_id=None, advisory=None, prompt_override=None):
        order.append("model")
        model_calls.append({"prompt": prompt_override or "", "advisory": advisory or {}, "message": message_arg.get("content") or ""})
        model_started.set()
        assert release_model.wait(8)
        return adapters_base.AdapterReply(
            text="از بررسی وضعیت فعلی پروژه و تست‌ها ادامه می‌دهم تا ببینم کار قبلی دقیقاً کجا متوقف شده است.پروژه کامل شد و همهٔ تست‌ها سبز شدند.",
            ok=True,
            action="super-agent",
            evidence={},
        )

    monkeypatch.setattr(store, "_neuroforge_advisory_for", fake_advisory)
    monkeypatch.setattr(store, "_karen_model_reply", fake_model)
    resume = store.post_message(room["id"], {"content": "ادامه بده کارتو", "recipient_id": "agt_karen", "dispatch": False})
    results: list[list[dict[str, Any]]] = []
    errors: list[Exception] = []

    def worker() -> None:
        try:
            results.append(store.dispatch_message(resume["id"]))
        except Exception as exc:  # pragma: no cover - surfaced in assertion below
            errors.append(exc)

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    assert model_started.wait(8), "continuation did not reach the model"
    live_messages = store.list_messages(room["id"], limit=100)
    acks = [m for m in live_messages if (m.get("artifact") or {}).get("action") == "continuation-ack" and ((m.get("artifact") or {}).get("evidence") or {}).get("message_id") == resume["id"]]
    assert len(acks) == 1, "an immediate continuation acknowledgement must be posted before the model runs"
    ack = acks[0]
    assert ack["sender_name"] == "Karen" and ack["kind"] == "message"
    assert "وضعیت فعلی پروژه" in ack["content"] and "تست" in ack["content"] and "متوقف" in ack["content"]
    assert advisory_calls, "NeuroForge v2 advisory was not called for continuation"
    assert any("پروژهٔ تستی را کامل کن" in text and "تست‌ها" in text and "ادامه" in text for text in advisory_calls), advisory_calls
    assert advisory_saw_ack and all(advisory_saw_ack), "ack must be visible before NeuroForge advisory work starts"
    assert order[:2] == ["neuroforge", "model"], f"NeuroForge must run before the model, got {order}"
    assert "NF-CONTINUATION-PLAN" in str(model_calls[0]["advisory"].get("compact") or "")
    prompt = model_calls[0]["prompt"]
    assert "پروژهٔ تستی را کامل کن" in prompt and "ادامه" in prompt
    assert "تکرار نکن" in prompt or "شروع نکن" in prompt
    release_model.set()
    thread.join(8)
    assert not thread.is_alive() and not errors, errors
    final = results[0][0]
    assert final["content"] == "پروژه کامل شد و همهٔ تست‌ها سبز شدند."
    assert "از بررسی وضعیت فعلی" not in final["content"]
    final_evidence = final["artifact"]["evidence"]
    assert final_evidence.get("intent") == "work.resume"
    assert final_evidence.get("stripped_continuation_preamble")
    assert final_evidence.get("resume", {}).get("target_run_id") == old_run["id"]
    messages_after = store.list_messages(room["id"], limit=100)
    ids = [m["id"] for m in messages_after]
    assert ids.index(ack["id"]) < ids.index(final["id"])
    assert len([m for m in messages_after if (m.get("artifact") or {}).get("action") == "continuation-ack"]) == 1
    assert store.get_run(old_run["id"])["meta"].get("resumed_by_run_id")


def test_continue_works_for_regular_agents_with_ack_advisory_and_clean_final(store, sample_project: Path, monkeypatch) -> None:
    provider = store.create_provider({"name": "Deterministic Model", "kind": "openai-compatible", "base_url": "http://127.0.0.1:9/v1", "models": ["coder-model"], "config": {"default_model": "coder-model"}})
    agent = store.create_agent({"name": "Coder", "provider_id": provider["id"], "engine": "openai-compatible", "model": "coder-model", "role": "Developer"})
    project = store.create_project({"name": "Generic Continue", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "Coder Room", "kind": "personal", "category": "Direct", "agent_ids": [agent["id"]]})
    trigger = store.post_message(room["id"], {"content": "Fix the checkout page and run the tests", "recipient_id": agent["id"], "dispatch": False})
    old_run = store._create_run(kind="chat", title="Fix the checkout page", project_id=project["id"], room_id=room["id"], trigger_message_id=trigger["id"])
    store._finish_run(old_run["id"], status="failed", summary="stopped before tests")

    advisory_calls: list[str] = []
    invoke_calls: list[dict[str, Any]] = []
    monkeypatch.setattr(store, "_neuroforge_advisory_for", lambda proj, req, **kw: (advisory_calls.append(req), {"ok": True, "compact": "NF-GENERIC-CONT", "mode": "debug", "gate": "INCOMPLETE", "checks": {"plan": True, "analyze": True}, "errors": []})[1])

    def fake_invoke(agent_arg, room_arg, project_arg, message_arg, *, run_id=None, run_task_id=None, advisory=None, prompt_override=None, peer_context=None):
        invoke_calls.append({"agent": agent_arg["id"], "prompt_override": prompt_override or "", "advisory": advisory or {}})
        return adapters_base.AdapterReply(
            text="I'll continue by checking the current project state and tests to see where the previous work stopped.\n\nThe checkout fix is complete and tests pass.",
            ok=True,
            action="chat",
            evidence={},
        )

    monkeypatch.setattr(store, "_invoke_agent", fake_invoke)
    resume = store.post_message(room["id"], {"content": "continue", "recipient_id": agent["id"], "dispatch": False})
    replies = store.dispatch_message(resume["id"])
    messages = store.list_messages(room["id"], limit=50)
    acks = [m for m in messages if (m.get("artifact") or {}).get("action") == "continuation-ack" and ((m.get("artifact") or {}).get("evidence") or {}).get("message_id") == resume["id"]]
    assert len(acks) == 1 and acks[0]["sender_id"] == agent["id"]
    assert advisory_calls and any("Fix the checkout page" in text and "continue" in text.lower() for text in advisory_calls)
    assert invoke_calls and "Fix the checkout page" in invoke_calls[0]["prompt_override"] and "continue" in invoke_calls[0]["prompt_override"].lower()
    assert "NF-GENERIC-CONT" in str(invoke_calls[0]["advisory"].get("compact") or "")
    final = replies[0]
    assert final["content"] == "The checkout fix is complete and tests pass."
    assert final["artifact"]["evidence"].get("continuation") is True
    ids = [m["id"] for m in messages]
    assert ids.index(acks[0]["id"]) < ids.index(final["id"])


def test_chained_continue_recovers_original_task_and_tests_for_ack_and_neuroforge(store, sample_project: Path, monkeypatch) -> None:
    project = store.create_project({"name": "Chained Continue", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "Chained room", "kind": "team", "category": "General", "agent_ids": ["agt_karen"]})
    trigger1 = store.post_message(room["id"], {"content": "Fix the checkout page and run the Django tests", "recipient_id": "agt_karen", "dispatch": False})
    failed1 = store._create_run(kind="karen", title="Fix the checkout page", project_id=project["id"], room_id=room["id"], trigger_message_id=trigger1["id"])
    store._add_run_task(failed1["id"], "Finish checkout tests", status="failed", detail="tests not passing yet")
    store._finish_run(failed1["id"], status="failed", summary="failed before tests passed")
    trigger2 = store.post_message(room["id"], {"content": "ادامه بده", "recipient_id": "agt_karen", "dispatch": False})
    failed2 = store._create_run(kind="karen", title="ادامه بده", project_id=project["id"], room_id=room["id"], trigger_message_id=trigger2["id"])
    store._finish_run(failed2["id"], status="failed", summary="interrupted")

    advisory_calls: list[str] = []
    monkeypatch.setattr(store, "_neuroforge_advisory_for", lambda proj, req, **kw: (advisory_calls.append(req), {"ok": True, "compact": "NF-CHAINED", "mode": "debug", "gate": "INCOMPLETE", "checks": {"plan": True, "analyze": True}, "errors": []})[1])
    model_prompts: list[str] = []

    def fake_model(agent, room_arg, project_arg, message_arg, *, run_id=None, run_task_id=None, advisory=None, prompt_override=None):
        model_prompts.append(prompt_override or "")
        return adapters_base.AdapterReply(
            text="از بررسی وضعیت فعلی پروژه و تست‌ها ادامه می‌دهم تا ببینم کار قبلی دقیقاً کجا متوقف شده است.\n\nCheckout is fixed and all Django tests pass.",
            ok=True,
            action="super-agent",
            evidence={},
        )

    monkeypatch.setattr(store, "_karen_model_reply", fake_model)
    resume = store.post_message(room["id"], {"content": "ادامه بده", "recipient_id": "agt_karen", "dispatch": False})
    replies = store.dispatch_message(resume["id"])
    messages = store.list_messages(room["id"], limit=80)
    acks = [m for m in messages if (m.get("artifact") or {}).get("action") == "continuation-ack" and ((m.get("artifact") or {}).get("evidence") or {}).get("message_id") == resume["id"]]
    assert len(acks) == 1
    ack = acks[0]
    assert "وضعیت فعلی پروژه و تست‌ها" in ack["content"] and "متوقف" in ack["content"]
    assert "Fix the checkout page" in ack["content"]
    assert advisory_calls and any("Fix the checkout page" in text and "Finish checkout tests" in text for text in advisory_calls), advisory_calls
    assert model_prompts and "Fix the checkout page" in model_prompts[0] and "Finish checkout tests" in model_prompts[0]
    final = replies[0]
    assert final["content"] == "Checkout is fixed and all Django tests pass."
    ids = [m["id"] for m in messages]
    assert ids.index(ack["id"]) < ids.index(final["id"])


def test_direct_resume_invocation_runs_neuroforge_and_posts_ack_without_dispatch_preflight(store, sample_project: Path, monkeypatch) -> None:
    project = store.create_project({"name": "Direct Continue", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "Direct Continue Room", "kind": "team", "category": "General", "agent_ids": ["agt_karen"]})
    trigger = store.post_message(room["id"], {"content": "Run the migration and verify tests", "recipient_id": "agt_karen", "dispatch": False})
    old_run = store._create_run(kind="karen", title="Run the migration", project_id=project["id"], room_id=room["id"], trigger_message_id=trigger["id"])
    store._finish_run(old_run["id"], status="failed", summary="interrupted")
    calls: list[str] = []
    monkeypatch.setattr(store, "_neuroforge_advisory_for", lambda proj, req, **kw: (calls.append("neuroforge:" + req), {"ok": True, "compact": "NF-DIRECT-CONT", "mode": "debug", "gate": "INCOMPLETE", "checks": {"plan": True, "analyze": True}, "errors": []})[1])
    seen: dict[str, Any] = {}

    def fake_model(agent, room_arg, project_arg, message_arg, *, run_id=None, run_task_id=None, advisory=None, prompt_override=None):
        calls.append("model")
        seen["advisory"] = advisory or {}
        seen["prompt"] = prompt_override or ""
        return adapters_base.AdapterReply(text="از بررسی وضعیت فعلی پروژه ادامه می‌دهم تا ببینم کار قبلی کجا متوقف شده است.\n\nMigration is done and tests pass.", ok=True, action="super-agent", evidence={})

    monkeypatch.setattr(store, "_karen_model_reply", fake_model)
    resume = store.post_message(room["id"], {"content": "continue", "recipient_id": "agt_karen", "dispatch": False})
    reply = store._invoke_karen(store._get_agent("agt_karen"), room, project, resume, run_id=None, run_task_id=None, advisory=None)
    assert calls and calls[0].startswith("neuroforge:") and any("Run the migration" in item for item in calls if item.startswith("neuroforge:"))
    assert "model" in calls and calls.index("model") > next(i for i, item in enumerate(calls) if item.startswith("neuroforge:"))
    assert "NF-DIRECT-CONT" in str(seen["advisory"].get("compact") or "")
    assert reply.text == "Migration is done and tests pass."
    acks = [m for m in store.list_messages(room["id"], limit=50) if (m.get("artifact") or {}).get("action") == "continuation-ack"]
    assert len(acks) == 1 and ((acks[0].get("artifact") or {}).get("evidence") or {}).get("message_id") == resume["id"]


def test_karen_continuation_phrase_variants_use_same_ack_advisory_and_clean_final(store, sample_project: Path, monkeypatch) -> None:
    advisory_calls: list[str] = []
    model_prompts: list[str] = []
    monkeypatch.setattr(
        store,
        "_neuroforge_advisory_for",
        lambda proj, req, **kw: (
            advisory_calls.append(req),
            {"ok": True, "compact": "NF-PHRASE", "mode": "debug", "gate": "INCOMPLETE", "checks": {"plan": True, "analyze": True}, "errors": []},
        )[1],
    )

    def fake_model(agent, room_arg, project_arg, message_arg, *, run_id=None, run_task_id=None, advisory=None, prompt_override=None):
        model_prompts.append(prompt_override or "")
        return adapters_base.AdapterReply(
            text="I'll continue by checking the current project state to see where the previous work stopped.\n\nEnglish reply is clean.",
            ok=True,
            action="super-agent",
            evidence={},
        )

    monkeypatch.setattr(store, "_karen_model_reply", fake_model)
    for index, phrase in enumerate(("carry on", "pick up where we left off")):
        project = store.create_project({"name": f"Phrase Continue {index}", "path": str(sample_project)})
        room = store.create_room(project["id"], {"name": f"Phrase room {index}", "kind": "team", "category": "General", "agent_ids": ["agt_karen"]})
        trigger = store.post_message(room["id"], {"content": "Finish the parser refactor and verify tests", "recipient_id": "agt_karen", "dispatch": False})
        old_run = store._create_run(kind="karen", title="Parser refactor", project_id=project["id"], room_id=room["id"], trigger_message_id=trigger["id"])
        store._finish_run(old_run["id"], status="failed", summary="interrupted")
        advisory_calls.clear()
        model_prompts.clear()
        resume = store.post_message(room["id"], {"content": phrase, "recipient_id": "agt_karen", "dispatch": False})
        replies = store.dispatch_message(resume["id"])
        messages = store.list_messages(room["id"], limit=80)
        acks = [m for m in messages if (m.get("artifact") or {}).get("action") == "continuation-ack"]
        assert len(acks) == 1 and ((acks[0].get("artifact") or {}).get("evidence") or {}).get("message_id") == resume["id"]
        assert advisory_calls and any("Finish the parser refactor" in text for text in advisory_calls)
        assert model_prompts and "Finish the parser refactor" in model_prompts[0]
        assert replies[0]["content"] == "English reply is clean."
        ids = [m["id"] for m in messages]
        assert ids.index(acks[0]["id"]) < ids.index(replies[0]["id"])
