from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from studio_backend import karen as karen_planner
from studio_backend import references as references_mod
from studio_backend.adapters import cli_agents
from studio_backend.adapters.base import AdapterReply, run_configured_command

COMPLEX_PROFILE_REQUEST = (
    "یک پروفایل ثابت برای همهٔ ماه‌ها: الان با InpAutoMonthlyProfile=false و بارگذاری .set یا ویرایش ورودی‌ها ممکن است "
    "(یا می‌توانم انتخابگر نام پروفایل اضافه کنم). ولی پروفایل پایه فعلی فقط ۳/۱۳ است؛ باید بین کاندیدها بهترین گزینهٔ "
    "«همه‌ماهه» را پیدا کنیم (هر کاندید ۱۳ بک‌تست ≈ ۸ دقیقه).\n\n\nاینو انجام بده و بهینه ترین پروفایل رو بینشون پیدا کن و "
    "بعد همون رو هم اینقدر بهینه کن که بهترین نتیجه ممکن رو روی یه پروفایل ثابت بتونیم بگیریم و همینو پیش فرض کن"
)


def test_configured_command_strips_nul_from_prompt_argument() -> None:
    result = run_configured_command(
        [sys.executable, "-c", "import sys; print(sys.argv[1])", "{prompt}"],
        "abc\x00def\x00ghi",
        timeout=15,
    )
    assert result["ok"] is True, result
    assert result["output"].strip() == "abcdefghi"


def test_reference_extraction_and_retrieval_are_nul_free(store) -> None:
    text = references_mod.extract_text_from_bytes(b"Price is everything\x00 and\x00 risk matters", "book.txt")
    assert "\x00" not in text and "Price is everything" in text
    chunks = references_mod.chunk_text(text)
    assert chunks and all("\x00" not in chunk for chunk in chunks)

    ts = "2026-12-23T00:00:00+00:00"
    store.db.execute(
        "INSERT INTO reference_sources (id,project_id,agent_id,title,filename,path,mime,size,status,chunks_count,summary,keywords_json,error,kind,root_path,meta_json,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("ref_legacy_nul", None, None, "Price Book", "price.txt", "D:/none/price.txt", "text/plain", 10, "ready", 1, "Price summary", "[]", "", "file", "", "{}", ts, ts),
    )
    store.db.execute(
        "INSERT INTO reference_chunks (source_id,chunk_index,content,keywords_json) VALUES (?,?,?,?)",
        ("ref_legacy_nul", 0, "Price\x00 is\x00 everything about price risk and price action.", json.dumps(["price", "risk", "action"])),
    )
    context = store.reference_context("agt_karen", None, "price risk action", budget_chars=1600)
    assert "Price" in context["text"]
    assert "\x00" not in context["text"], "legacy reference chunks with NUL bytes must be cleaned before prompt injection"


def test_planner_does_not_treat_profile_fraction_as_file_read() -> None:
    plan = karen_planner.parse_intent(
        COMPLEX_PROFILE_REQUEST, projects=[], agents=[], rooms=[], providers=[], integrations=[], schedules=[], goals=[]
    )
    assert not any(action.get("action") == "file.read" for action in plan.get("actions") or []), plan
    assert plan["intent"] == "general" and plan["actions"] == []
    # Real path requests still work.
    real = karen_planner.parse_intent("فایل notes.md را بخوان", projects=[], agents=[], rooms=[], providers=[], integrations=[])
    assert real["intent"] == "file.read" and real["actions"][0]["args"]["path"] == "notes.md"


def test_failed_planner_file_action_falls_back_to_agent(store, sample_project: Path, monkeypatch) -> None:
    project = store.create_project({"name": "Fallback", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "Fallback Chat", "kind": "team", "category": "General", "agent_ids": ["agt_karen"]})
    message = store._insert_message(
        room["id"], sender_type="user", sender_id=None, sender_name="You", recipient_id="agt_karen", kind="message",
        content="فایل missing-report.txt را بخوان و بعد محتوایش را خلاصه کن", requires_response=False,
    )
    captured: dict[str, Any] = {}

    def fake_model_reply(agent, room_arg, project_arg, message_arg, *, run_id=None, run_task_id=None, advisory=None, prompt_override=None):
        captured["prompt_override"] = prompt_override or ""
        captured["message_content"] = message_arg.get("content")
        return AdapterReply(text="فایل گزارش را پیدا و بررسی کردم؛ خلاصه‌اش آماده است.", ok=True, action="super-agent", evidence={"karen": True})

    monkeypatch.setattr(store, "_karen_model_reply", fake_model_reply)
    reply = store._invoke_karen(store._get_agent("agt_karen"), room, project, message)
    assert reply.ok is True
    assert reply.text.startswith("فایل گزارش")
    assert "missing-report.txt" in captured["prompt_override"]
    assert "missing-report.txt" in captured.get("message_content", "")
    assert "planner_recovered" in reply.evidence


def test_agent_dispatch_exception_is_friendly_and_preserves_raw_evidence(store, sample_project: Path, monkeypatch) -> None:
    provider = store.create_provider({
        "name": "Fake OpenCode", "kind": "opencode", "models": ["fake/model"],
        "config": {"executable": "D:/fake/opencode.cmd", "auto_command": True, "default_model": "fake/model"},
    })
    agent = store.create_agent({"name": "Tester", "role": "Developer", "engine": "opencode", "provider_id": provider["id"], "model": "fake/model"})
    project = store.create_project({"name": "Friendly", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "Chat", "kind": "team", "category": "General", "agent_ids": [agent["id"]]})
    message = store._insert_message(room["id"], sender_type="user", sender_id=None, sender_name="You", recipient_id=agent["id"], kind="message", content="یک کار را انجام بده", requires_response=False)

    def explode(**kwargs):
        raise ValueError("embedded null character")

    monkeypatch.setattr(cli_agents, "respond", explode)
    reply = store._invoke_agent(agent, room, project, message)
    assert reply.ok is False
    assert "embedded null" not in reply.text.lower()
    assert "Agent dispatch failed" not in reply.text
    assert "embedded null" in str(reply.evidence.get("raw_error") or "").lower()


def test_opencode_chat_auto_continues_from_saved_session_without_user_prompt(store, sample_project: Path, monkeypatch) -> None:
    provider = store.create_provider({
        "name": "Fake OpenCode", "kind": "opencode", "models": ["fake/model"],
        "config": {"executable": "D:/fake/opencode.cmd", "auto_command": True, "default_model": "fake/model"},
    })
    agent = store.create_agent({"name": "Coder", "role": "Developer", "engine": "opencode", "provider_id": provider["id"], "model": "fake/model"})
    project = store.create_project({"name": "Long Task", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "Long Chat", "kind": "team", "category": "General", "agent_ids": [agent["id"]]})
    message = store._insert_message(room["id"], sender_type="user", sender_id=None, sender_name="You", recipient_id=agent["id"], kind="message", content="این کار طولانی را کامل کن", requires_response=False)
    calls: list[dict[str, Any]] = []

    def fake_respond(*, agent, provider, prompt, project_path, session_id="", attachments=None, progress=None, cancel_event=None, max_runtime_seconds=None, idle_timeout_seconds=None):
        calls.append({"prompt": prompt, "session_id": session_id, "max_runtime_seconds": max_runtime_seconds, "idle_timeout_seconds": idle_timeout_seconds})
        if len(calls) == 1:
            return AdapterReply(
                text="OpenCode could not complete the request. Command timed out after 21600s",
                ok=False, action="external-cli",
                evidence={"status": "failed", "session_id": "ses_auto_1", "retryable": False, "timed_out": True, "error": "Command timed out after 21600s", "stream_events": 9, "cancelled": False},
            )
        return AdapterReply(
            text="کار کامل شد و نتیجه با تست تأیید شد.", ok=True, action="external-cli",
            evidence={"status": "executed", "session_id": "ses_auto_1", "duration_ms": 12, "stream_events": 4},
        )

    monkeypatch.setattr(cli_agents, "respond", fake_respond)
    reply = store._invoke_agent(agent, room, project, message)
    assert reply.ok is True
    assert reply.text == "کار کامل شد و نتیجه با تست تأیید شد."
    assert len(calls) == 2
    assert calls[0]["max_runtime_seconds"] is not None and calls[0]["max_runtime_seconds"] >= 21500
    assert calls[0]["idle_timeout_seconds"] == 1800.0
    assert calls[1]["session_id"] == "ses_auto_1", "auto-continuation must resume the same OpenCode session"
    assert "ادامهٔ خودکار" in calls[1]["prompt"] and "این کار طولانی را کامل کن" in calls[1]["prompt"]
    assert reply.evidence.get("auto_continuations") == 1
    assert "command timed out" not in reply.text.lower()
