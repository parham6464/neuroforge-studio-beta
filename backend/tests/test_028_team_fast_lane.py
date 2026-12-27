from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

from studio_backend import karen as karen_planner
from studio_backend.adapters import openai_compatible
from studio_backend.adapters.base import AdapterReply


def _wait_for(fn, timeout: float = 8.0, interval: float = 0.02):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = fn()
        if value:
            return value
        time.sleep(interval)
    raise AssertionError(f"Condition not met within {timeout}s")


def _stub_advisory(store, seen: list[str] | None = None):
    def fake(project_arg, request_text, **kwargs):
        if seen is not None:
            seen.append(request_text)
        return {"ok": True, "compact": "NF-TEAM-PLAN", "mode": "full_engineering", "gate": "INCOMPLETE", "checks": {"plan": True, "analyze": True}, "errors": []}

    store._neuroforge_advisory_for = fake


def _make_team(store, sample_project: Path, *, room_kind: str = "team") -> dict[str, Any]:
    project = store.create_project({"name": "Team Project", "path": str(sample_project)})
    specs = [
        ("معمار نرم‌افزار", "Software Architect", "معماری نرم‌افزار، مدل داده و قراردادهای API"),
        ("توسعه‌دهنده بک‌اند", "Backend Developer", "پیاده‌سازی Django، API، دیتابیس و احراز هویت"),
        ("توسعه‌دهنده فرانت‌اند", "Frontend Developer", "پیاده‌سازی React، HTML، CSS و رابط کاربری"),
        ("مهندس تست و کیفیت", "QA Engineer", "نوشتن تست pytest و تأیید کیفیت"),
        ("بازبین امنیت و کد", "Security & Code Reviewer", "بازبینی امنیت، XSS، دسترسی و کیفیت کد"),
    ]
    agents = []
    for name, role, instruction in specs:
        agents.append(store.create_agent({
            "name": name,
            "role": role,
            "provider_id": "prov-openai",
            "engine": "openai-compatible",
            "model": "gpt-4.1-mini",
            "config": {"instruction": instruction},
        }))
    team_room = store.create_room(project["id"], {
        "name": "startup", "kind": "team", "category": "General",
        "agent_ids": ["agt_karen", *[item["id"] for item in agents]],
    })
    if room_kind == "personal":
        room = store.create_room(project["id"], {
            "name": "Direct: Karen", "kind": "personal", "category": "Direct", "agent_ids": ["agt_karen"],
        })
    else:
        room = team_room
    return {"project": project, "agents": agents, "team_room": team_room, "room": room}


def test_auto_team_dispatch_posts_plan_assigns_specialists_in_parallel_and_lead_synthesizes(store, sample_project: Path) -> None:
    team = _make_team(store, sample_project, room_kind="personal")
    room = team["room"]
    advisory_seen: list[str] = []
    ack_before_advisory: list[bool] = []

    def fake_advisory(project_arg, request_text, **kwargs):
        advisory_seen.append(request_text)
        ack_before_advisory.append(any((item.get("artifact") or {}).get("action") == "team-dispatch" for item in store.list_messages(room["id"], limit=20)))
        return {"ok": True, "compact": "NF-TEAM-PLAN", "mode": "full_engineering", "gate": "INCOMPLETE", "checks": {"plan": True, "analyze": True}, "errors": []}

    store._neuroforge_advisory_for = fake_advisory
    lock = threading.Lock()
    worker_calls: list[dict[str, Any]] = []
    lead_calls: list[dict[str, Any]] = []
    starts: list[str] = []
    finished: list[str] = []
    active = {"now": 0, "max": 0}
    two_started = threading.Event()
    release_workers = threading.Event()

    def fake_invoke(agent, room_arg, project_arg, message_arg, *, run_id=None, run_task_id=None, advisory=None, prompt_override=None, **kwargs):
        if agent["id"] == "agt_karen":
            lead_calls.append({"prompt": prompt_override or "", "advisory": advisory or {}, "message": message_arg.get("content") or "", "room_agents": [item["id"] for item in room_arg.get("agents") or []]})
            assert len(finished) >= 2, "lead must synthesize only after delegated workers finish"
            return AdapterReply(text="جمع‌بندی نهایی: بک‌اند، فرانت‌اند و تست انجام شد.", ok=True, action="super-agent", evidence={})
        with lock:
            worker_calls.append({"agent_id": agent["id"], "name": agent["name"], "prompt": prompt_override or "", "run_task_id": run_task_id, "extra": kwargs})
            starts.append(agent["name"])
            active["now"] += 1
            active["max"] = max(active["max"], active["now"])
            if active["now"] >= 2:
                two_started.set()
        assert release_workers.wait(8), f"worker {agent['name']} was never released"
        with lock:
            active["now"] -= 1
            finished.append(agent["id"])
        return AdapterReply(text=f"{agent['name']} کار خودش را انجام داد.", ok=True, action="chat", evidence={})

    store._invoke_agent = fake_invoke
    posted = store.post_message(room["id"], {"content": "با تیم کامل، وب‌سایت فروشگاه را با Django و React پیاده‌سازی کنید، تست‌ها و امنیت ورود را هم بررسی کنید", "recipient_id": "agt_karen", "dispatch": False})
    results: list[list[dict[str, Any]]] = []
    errors: list[Exception] = []

    def worker() -> None:
        try:
            results.append(store.dispatch_message(posted["id"]))
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    assert two_started.wait(8), "at least two specialist agents must be working in parallel"
    live_messages = store.list_messages(room["id"], limit=60)
    plan_messages = [item for item in live_messages if (item.get("artifact") or {}).get("action") == "team-dispatch"]
    assert len(plan_messages) == 1, "Karen must post one visible team dispatch plan immediately"
    plan = plan_messages[0]
    evidence = (plan.get("artifact") or {}).get("evidence") or {}
    assert evidence.get("message_id") == posted["id"]
    assignments = evidence.get("assignments") or []
    assert 2 <= len(assignments) <= 8, assignments  # the whole active team joins (no silent 3-worker cap)
    assert len({item["agent_id"] for item in assignments}) == len(assignments)
    assert all(item.get("agent_name") and item.get("task") for item in assignments)
    assert any("بک‌اند" in item["agent_name"] or "back" in item["agent_name"].lower() for item in assignments)
    assert any("تست" in item["agent_name"] or "security" in item["agent_name"].lower() or "امنیت" in item["agent_name"] for item in assignments)
    assert advisory_seen and "Django" in advisory_seen[0]
    assert ack_before_advisory and all(ack_before_advisory), "team dispatch plan must be visible before NeuroForge advisory work"
    assert active["max"] >= 2, "delegated specialists must run in parallel, not one after another"
    assert lead_calls == []
    running_run = next(item for item in store.list_runs(room_id=room["id"]) if item.get("trigger_message_id") == posted["id"])
    assert running_run["meta"].get("team_orchestration", {}).get("assignments")

    release_workers.set()
    thread.join(10)
    assert not thread.is_alive() and not errors, errors
    replies = results[0]
    final = replies[-1]
    assert final["sender_id"] == "agt_karen" and "جمع‌بندی نهایی" in final["content"]
    worker_posts = [item for item in replies if item.get("sender_id") not in {None, "agt_karen"}]
    assert len(worker_posts) == len(assignments)
    for item in worker_posts:
        assert "کار خودش را انجام داد" in item["content"]
        ev = (item.get("artifact") or {}).get("evidence") or {}
        assert ev.get("delegated_by") == "agt_karen" and ev.get("team_task")
    all_messages = store.list_messages(room["id"], limit=100)
    start_messages = [item for item in all_messages if (item.get("artifact") or {}).get("action") == "team-worker-start"]
    assert len(start_messages) == len(assignments), "every delegated specialist must visibly announce starting work in chat"
    for start_msg in start_messages:
        start_ev = (start_msg.get("artifact") or {}).get("evidence") or {}
        assert start_msg["sender_id"] in {item["agent_id"] for item in assignments}
        assert start_ev.get("message_id") == posted["id"] and start_ev.get("task")
        agent_reply = next(item for item in worker_posts if item["sender_id"] == start_msg["sender_id"])
        order_ids = [item["id"] for item in all_messages]
        assert order_ids.index(start_msg["id"]) < order_ids.index(agent_reply["id"])
    assert len(lead_calls) == 1
    lead_call = lead_calls[0]
    assert "Django" in lead_call["prompt"]
    for item in worker_calls:
        assert "Django" in item["prompt"] and "Your assigned part" in item["prompt"]
        assert item["name"] in lead_call["prompt"] or any(post["sender_id"] == item["agent_id"] for post in worker_posts)
    assert all(post["content"].split(" کار خودش")[0] in lead_call["prompt"] for post in worker_posts), "lead prompt must include teammate results"
    assert "NF-TEAM-PLAN" in str(lead_call["advisory"].get("compact") or "")
    run = next(item for item in store.list_runs(room_id=room["id"]) if item.get("trigger_message_id") == posted["id"])
    assert run["status"] == "completed"
    assert run["meta"]["team_orchestration"]["lead_agent_id"] == "agt_karen"
    assert all(item["status"] == "done" for item in run["meta"]["team_orchestration"]["assignments"])
    agent_status = {item["id"]: item["status"] for item in store.list_agents()}
    assert all(agent_status[item["agent_id"]] == "idle" for item in assignments)
    assert len([item for item in store.list_messages(room["id"], limit=80) if (item.get("artifact") or {}).get("action") == "team-dispatch"]) == 1


def test_team_status_question_answers_instantly_from_db_without_model(client, sample_project: Path, monkeypatch) -> None:
    store = client.app.state.store
    team = _make_team(store, sample_project, room_kind="personal")
    room = team["room"]
    project = team["project"]
    backend_agent = next(item for item in team["agents"] if "بک‌اند" in item["name"])
    qa_agent = next(item for item in team["agents"] if "تست" in item["name"])
    trigger = store.post_message(room["id"], {"content": "کار اصلی", "recipient_id": "agt_karen", "dispatch": False})
    active_run = store._create_run(kind="karen", title="کار اصلی", project_id=project["id"], room_id=room["id"], trigger_message_id=trigger["id"], meta={"target_agent_ids": ["agt_karen", backend_agent["id"], qa_agent["id"]]})
    store._merge_run_meta(active_run["id"], {"team_orchestration": {"lead_agent_id": "agt_karen", "assignments": [
        {"agent_id": backend_agent["id"], "agent_name": backend_agent["name"], "task": "پیاده‌سازی API", "task_status": "running"},
        {"agent_id": qa_agent["id"], "agent_name": qa_agent["name"], "task": "نوشتن تست‌ها", "task_status": "running"},
    ]}})
    store._set_agent_status(backend_agent["id"], "working", "پیاده‌سازی API")
    store._set_agent_status(qa_agent["id"], "working", "نوشتن تست‌ها")
    model_calls: list[str] = []
    monkeypatch.setattr(store, "_invoke_karen", lambda *args, **kwargs: model_calls.append("karen") or AdapterReply(text="نباید صدا زده شود", ok=True, action="super-agent", evidence={}))
    monkeypatch.setattr(openai_compatible, "chat_completion", lambda *args, **kwargs: model_calls.append("http") or {"ok": True, "text": "نباید صدا زده شود"})

    for phrase in ("وظایف رو بین Agent ها پخش کردی؟", "وظایف رو بین ایجنت‌ها پخش کردی؟", "وضعیت تیم چیه؟", "کی داره چیکار میکنه؟"):
        assert karen_planner.is_quick_status_query(phrase), phrase

    posted = store.post_message(room["id"], {"content": "وظایف رو بین Agent ها پخش کردی؟", "recipient_id": "agt_karen", "dispatch": False})
    started = time.perf_counter()
    store._intake_dispatch(posted["id"])
    elapsed = time.perf_counter() - started
    assert elapsed < 1.0, f"team status must answer in well under a second, took {elapsed:.2f}s"
    messages = store.list_messages(room["id"], limit=20)
    reply = messages[-1]
    assert reply["sender_type"] == "agent" and (reply["artifact"] or {}).get("action") == "quick-status"
    assert backend_agent["name"] in reply["content"] and qa_agent["name"] in reply["content"]
    assert "پیاده‌سازی API" in reply["content"] or "در حال" in reply["content"]
    assert not model_calls, "quick team status must not call any model"
    quick_runs = [run for run in store.list_runs(room_id=room["id"]) if run.get("trigger_message_id") == posted["id"]]
    assert len(quick_runs) == 1 and quick_runs[0]["kind"] == "quick" and quick_runs[0]["status"] == "completed"

    # A fresh room with no active team work still answers instantly and honestly.
    fresh = _make_team(store, sample_project, room_kind="personal")
    posted2 = store.post_message(fresh["room"]["id"], {"content": "وظایف رو بین ایجنت‌ها پخش کردی؟", "recipient_id": "agt_karen", "dispatch": False})
    started = time.perf_counter()
    store._intake_dispatch(posted2["id"])
    assert time.perf_counter() - started < 1.0
    reply2 = store.list_messages(fresh["room"]["id"], limit=10)[-1]
    assert reply2["sender_type"] == "agent"
    assert all(name not in reply2["content"] for name in ("نباید صدا زده شود",))
    assert any(token in reply2["content"] for token in ("هنوز", "فعالی", "آماده", "تقسیم", "پخش"))


def test_simple_question_fast_lane_answers_without_waiting_for_slow_run(store, sample_project: Path, monkeypatch) -> None:
    provider = store.create_provider({"name": "Fast Mock", "kind": "openai-compatible", "base_url": "http://127.0.0.1:9/v1", "models": ["fast-main"], "config": {"default_model": "fast-main", "key_optional": True}})
    store.set_karen_brain(provider["id"], "fast-main")
    project = store.create_project({"name": "Fast Lane Project", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "Direct: Karen", "kind": "personal", "category": "Direct", "agent_ids": ["agt_karen"]})
    _stub_advisory(store)
    slow_started = threading.Event()
    slow_release = threading.Event()
    slow_done = threading.Event()
    karen_calls: list[str] = []

    def slow_karen(agent, room_arg, project_arg, message_arg, *, run_id=None, run_task_id=None, advisory=None, prompt_override=None):
        karen_calls.append(str(message_arg.get("content") or ""))
        slow_started.set()
        assert slow_release.wait(8)
        slow_done.set()
        return AdapterReply(text="داستان کوتاه آماده شد.", ok=True, action="super-agent", evidence={})

    store._invoke_karen = slow_karen
    http_calls: list[dict[str, Any]] = []

    def fake_http(provider_arg, *, model, messages, timeout=90, max_tokens=None, api_key=None, session_id=None):
        http_calls.append({"model": model, "messages": messages, "timeout": timeout, "max_tokens": max_tokens})
        return {"ok": True, "text": "پایتخت فرانسه پاریس است.", "model": model, "latency_ms": 12, "usage": {"prompt_tokens": 22, "completion_tokens": 9, "total_tokens": 31}, "cache_hit_tokens": 0}

    monkeypatch.setattr(openai_compatible, "chat_completion", fake_http)
    first = store.post_message(room["id"], {"content": "یک داستان کوتاه دربارهٔ یک مسافر بنویس", "recipient_id": "agt_karen", "dispatch": False})
    slow_thread = threading.Thread(target=store._intake_dispatch, args=(first["id"],), daemon=True)
    slow_thread.start()
    assert slow_started.wait(8), "slow task did not reach the heavy agent path"

    simple = store.post_message(room["id"], {"content": "پایتخت فرانسه کجاست؟", "recipient_id": "agt_karen", "dispatch": False})
    started = time.perf_counter()
    store._intake_dispatch(simple["id"])
    elapsed = time.perf_counter() - started
    assert elapsed < 1.5, f"simple question must not wait behind the slow run (took {elapsed:.2f}s)"
    assert not slow_done.is_set(), "fast answer must arrive while the slow run is still blocked"
    assert len(karen_calls) == 1 and karen_calls[0].startswith("یک داستان")
    assert len(http_calls) == 1 and http_calls[0]["model"] == "fast-main"
    assert http_calls[0]["max_tokens"] <= 400 and http_calls[0]["timeout"] <= 12
    messages = store.list_messages(room["id"], limit=20)
    fast_reply = next(item for item in reversed(messages) if item["sender_type"] == "agent" and "پاریس" in item["content"])
    assert (fast_reply["artifact"] or {}).get("evidence", {}).get("fast_lane") is True
    fast_run = next(item for item in store.list_runs(room_id=room["id"]) if item.get("trigger_message_id") == simple["id"])
    assert fast_run["kind"] == "quick" and fast_run["status"] == "completed"
    assert fast_run["meta"].get("fast_lane") is True

    greet = store.post_message(room["id"], {"content": "سلام کارن", "recipient_id": "agt_karen", "dispatch": False})
    started = time.perf_counter()
    store._intake_dispatch(greet["id"])
    assert time.perf_counter() - started < 1.0
    greet_reply = store.list_messages(room["id"], limit=5)[-1]
    assert greet_reply["sender_type"] == "agent" and "سلام" in greet_reply["content"]
    assert (greet_reply["artifact"] or {}).get("evidence", {}).get("instant") is True
    assert len(http_calls) == 1, "greeting must not spend a model call"
    slow_release.set()
    assert slow_done.wait(5), "slow run did not finish after release"
    slow_thread.join(8)


def test_opencode_native_subagent_task_events_are_visible_in_chat(store, sample_project: Path) -> None:
    project = store.create_project({"name": "Visible Subagents", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "Direct: Karen", "kind": "personal", "category": "Direct", "agent_ids": ["agt_karen"]})
    trigger = store.post_message(room["id"], {"content": "سه بخش کار را بین هم‌تیمی‌ها تقسیم کن", "recipient_id": "agt_karen", "dispatch": False})
    run = store._create_run(kind="karen", title="Visible Subagents", project_id=project["id"], room_id=room["id"], trigger_message_id=trigger["id"], meta={"target_agent_ids": ["agt_karen"]})
    state: dict[str, Any] = {"language": "fa", "agent_id": "agt_karen", "agent_name": "Karen", "room_id": room["id"]}
    running = {
        "type": "tool_use",
        "part": {
            "callID": "call_sub_1",
            "tool": "task",
            "state": {
                "status": "running",
                "input": {"subagent_type": "explore", "description": "Fix light theme styling", "prompt": "Fix the light theme CSS"},
            },
        },
    }
    store._handle_cli_progress(run["id"], None, running, state)
    store._handle_cli_progress(run["id"], None, running, state)
    messages = store.list_messages(room["id"], limit=30)
    started = [item for item in messages if (item.get("artifact") or {}).get("action") == "subagent-dispatch"]
    assert len(started) == 1, "one visible chat message when a native subagent starts"
    assert "explore" in started[0]["content"] and "Fix light theme styling" in started[0]["content"]
    assert started[0]["sender_id"] == "agt_karen" and started[0]["sender_name"] == "Karen"
    ev = (started[0].get("artifact") or {}).get("evidence") or {}
    assert ev.get("call_id") == "call_sub_1" and ev.get("subagent") == "explore" and ev.get("run_id") == run["id"]
    tasks = store.get_run(run["id"]).get("tasks") or []
    assert any("Fix light theme styling" in str(task.get("title") or "") for task in tasks)

    done = {
        "type": "tool_use",
        "part": {
            "callID": "call_sub_1",
            "tool": "task",
            "state": {
                "status": "completed",
                "input": {"subagent_type": "explore", "description": "Fix light theme styling"},
                "output": "Updated light theme tokens and verified contrast.",
            },
        },
    }
    store._handle_cli_progress(run["id"], None, done, state)
    store._handle_cli_progress(run["id"], None, done, state)
    messages = store.list_messages(room["id"], limit=30)
    results = [item for item in messages if (item.get("artifact") or {}).get("action") == "subagent-result"]
    assert len(results) == 1, "one visible completion message, no duplicate on repeated events"
    assert "explore" in results[0]["content"] and "Updated light theme tokens" in results[0]["content"]
    assert (results[0].get("artifact") or {}).get("ok") is True
    order_ids = [item["id"] for item in messages]
    assert order_ids.index(started[0]["id"]) < order_ids.index(results[0]["id"])


def test_side_addition_posts_immediate_ack_and_registers_todo_on_active_run(store, sample_project: Path) -> None:
    project = store.create_project({"name": "Side Add Project", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "Direct: Karen", "kind": "personal", "category": "Direct", "agent_ids": ["agt_karen"]})
    trigger = store.post_message(room["id"], {"content": "پروژه را کامل کن", "recipient_id": "agt_karen", "dispatch": False})
    active = store._create_run(kind="karen", title="پروژه را کامل کن", project_id=project["id"], room_id=room["id"], trigger_message_id=trigger["id"], meta={"target_agent_ids": ["agt_karen"]})
    dispatched: list[str] = []
    store._dispatch_key_worker = lambda key, mid: dispatched.append(mid)
    side_message = store.post_message(room["id"], {"content": "کنارش این قابلیت را هم اضافه کن: گزارش روزانه بساز", "recipient_id": "agt_karen", "dispatch": False})
    started = time.perf_counter()
    store._intake_dispatch(side_message["id"])
    elapsed = time.perf_counter() - started
    assert elapsed < 1.0
    messages = store.list_messages(room["id"], limit=30)
    ack = next((item for item in messages if (item.get("artifact") or {}).get("action") == "side-addition-ack"), None)
    assert ack is not None, "side addition must be acknowledged immediately in chat"
    ev = (ack.get("artifact") or {}).get("evidence") or {}
    assert ev.get("message_id") == side_message["id"] and ev.get("active_run_id") == active["id"]
    side_run = next(item for item in store.list_runs(room_id=room["id"]) if item.get("trigger_message_id") == side_message["id"])
    assert side_run["meta"].get("side_added_to") == active["id"]
    active_after = store.get_run(active["id"])
    additions = active_after["meta"].get("side_additions") or []
    assert any(item.get("message_id") == side_message["id"] and "گزارش روزانه" in str(item.get("content") or "") for item in additions)
    assert any("گزارش روزانه" in str(todo.get("title") or "") + str(todo.get("detail") or "") for todo in active_after.get("todos") or []), "active run todo list must show the added work"
    assert dispatched == [side_message["id"]], "side addition still starts immediately in its own concurrent run"
