"""Regression tests for the Dec-27 live bug report.

- Adding agents to a room must not broadcast every message to all of them; only Karen (or the single
  room lead) answers unless the user mentions someone or explicitly asks for a team / several agents.
- A tool-less fast-lane answer must never swallow a real code/edit request (or reply with a refusal).
- Goal Mode is explicit-only and lives in its own room; a finished/later chat message is a normal turn.
- Token usage is measured per room (input + output + cached) and the resumed CLI prompt stays a small
  delta so the cached prefix is not duplicated.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from studio_backend import agent_team
from studio_backend import karen as karen_planner
from studio_backend.adapters import cli_agents, openai_compatible
from studio_backend.store import KAREN_ID, StudioStore


def _team_room(store: StudioStore, project_id: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    back = store.create_agent({"name": "Backend Dev", "role": "Backend Developer", "provider_id": "prov-openai", "engine": "openai-compatible", "model": "gpt-4.1-mini"})
    front = store.create_agent({"name": "Frontend Dev", "role": "Frontend Developer", "provider_id": "prov-openai", "engine": "openai-compatible", "model": "gpt-4.1-mini"})
    room = store.create_room(project_id, {"name": "startup", "kind": "team", "category": "General", "agent_ids": [KAREN_ID, back["id"], front["id"]]})
    return room, back, front, store._get_agent(KAREN_ID)


def _message(room_id: str, content: str, recipient_id: str = "all") -> dict[str, Any]:
    return {"room_id": room_id, "content": content, "recipient_id": recipient_id, "sender_type": "user", "sender_name": "You"}


def test_default_recipient_is_only_the_lead_even_with_many_agents_in_room(store: StudioStore, sample_project: Path) -> None:
    project = store.create_project({"name": "Roster Project", "path": str(sample_project)})
    room, back, front, karen = _team_room(store, project["id"])

    ordinary = _message(room["id"], "لینک ادمین رو از فوتر بردار")
    assert [agent["id"] for agent in store._select_recipients(ordinary)] == [KAREN_ID], "a normal message must not wake every agent in the room"

    mentioned = _message(room["id"], "@Backend Dev این خطا را بررسی کن")
    assert [agent["id"] for agent in store._select_recipients(mentioned)] == [back["id"]]

    both_names = _message(room["id"], "Backend Dev و Frontend Dev این را با هم هماهنگ کنید")
    assert {agent["id"] for agent in store._select_recipients(both_names)} == {back["id"], front["id"]}

    explicit = _message(room["id"], "با تیم کامل این پروژه را بررسی و تکمیل کنید")
    assert {agent["id"] for agent in store._select_recipients(explicit)} == {KAREN_ID, back["id"], front["id"]}

    multi = _message(room["id"], "این کار را چند ایجنتی انجام بدید")
    assert {agent["id"] for agent in store._select_recipients(multi)} == {KAREN_ID, back["id"], front["id"]}

    # The HTTP default (recipient omitted -> "all") follows the same rule.
    posted = store.post_message(room["id"], {"content": "یه تغییر ریز تو متن دکمه بده", "dispatch": False})
    assert posted["recipient_id"] == "all"
    assert [agent["id"] for agent in store._select_recipients(posted)] == [KAREN_ID]

    paused = store.update_agent(back["id"], {"status": "paused"})
    assert paused["status"] == "paused"
    assert {agent["id"] for agent in store._select_recipients(explicit)} == {KAREN_ID, front["id"]}


def test_room_without_karen_still_answers_with_one_agent_not_broadcast(store: StudioStore, sample_project: Path) -> None:
    project = store.create_project({"name": "No Karen Room", "path": str(sample_project)})
    a = store.create_agent({"name": "Specialist A", "role": "Backend Developer", "provider_id": "prov-openai", "engine": "openai-compatible", "model": "gpt-4.1-mini"})
    b = store.create_agent({"name": "Specialist B", "role": "Frontend Developer", "provider_id": "prov-openai", "engine": "openai-compatible", "model": "gpt-4.1-mini"})
    room = store.create_room(project["id"], {"name": "pair", "kind": "team", "category": "General", "agent_ids": [a["id"], b["id"]]})
    selected = store._select_recipients(_message(room["id"], "وضعیت این فایل را بگو"))
    assert len(selected) == 1 and selected[0]["id"] == a["id"]


def test_team_work_requires_an_explicit_team_request() -> None:
    for phrase in (
        "پروژه را بررسی کنید و اگه چیزی مونده تکمیل کنید",
        "وب‌سایت فروشگاه را با Django و React پیاده‌سازی کن، تست‌ها و امنیت ورود را هم بررسی کن",
        "لینک ادمین رو از فوتر بردار",
        "وضعیت تیم چیه؟",
        "Review the project and finish anything that is left",
    ):
        assert not agent_team.explicit_team_request(phrase), phrase
    for phrase in (
        "با تیم کامل پروژه را بسازید",
        "این کار را چند ایجنتی انجام بدید",
        "با همهٔ ایجنت‌ها این پروژه را بررسی کنید",
        "کار را بین هم‌تیمی‌ها تقسیم کن",
        "use the whole team to build this landing page",
        "do this as a multi-agent task",
        "این کار را موازی با ایجنت‌ها انجام بده",
    ):
        assert agent_team.explicit_team_request(phrase), phrase


def test_model_team_decision_is_downgraded_without_explicit_request(store: StudioStore, sample_project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = store.create_project({"name": "Planner Project", "path": str(sample_project)})
    room, back, _front, _karen = _team_room(store, project["id"])
    monkeypatch.setenv("STUDIO_KAREN_AI_FIRST", "1")
    monkeypatch.setattr(store, "_karen_brain", lambda agent: ({"id": "prov_stub", "name": "Stub", "kind": "openai-compatible"}, "stub-model", ""))

    team_answer = json.dumps({"mode": "team", "team": {"agents": ["Backend Dev"], "brief": "do it"}, "project_id": project["id"], "reply": ""})
    monkeypatch.setattr(store, "_call_auxiliary_model", lambda **kwargs: {"ok": True, "text": team_answer, "latency_ms": 5})

    implicit = store._karen_turn_plan(store.get_room(room["id"]), project, {"content": "پروژه را بررسی کنید و اگه چیزی مونده تکمیل کنید", "id": "m1"})
    assert implicit is not None and implicit["mode"] == "work", "a normal project request must stay with Karen alone"
    assert implicit["team"]["agent_ids"] == [] if "agent_ids" in implicit["team"] else implicit["team"]["agents"] == []

    explicit = store._karen_turn_plan(store.get_room(room["id"]), project, {"content": "با تیم کامل پروژه را بررسی و تکمیل کنید", "id": "m2"})
    assert explicit is not None and explicit["mode"] == "team"
    assert explicit["team"]["agent_ids"] == [back["id"]]


def test_model_cannot_start_goal_mode_from_a_normal_chat_message(store: StudioStore, sample_project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = store.create_project({"name": "Goal Guard", "path": str(sample_project)})
    room, _back, _front, _karen = _team_room(store, project["id"])
    monkeypatch.setenv("STUDIO_KAREN_AI_FIRST", "1")
    monkeypatch.setattr(store, "_karen_brain", lambda agent: ({"id": "prov_stub", "name": "Stub", "kind": "openai-compatible"}, "stub-model", ""))
    goal_plan = json.dumps({"mode": "actions", "actions": [{"action": "goal.start", "args": {"project_id": project["id"], "goal": "old goal"}}], "reply": ""})
    monkeypatch.setattr(store, "_call_auxiliary_model", lambda **kwargs: {"ok": True, "text": goal_plan, "latency_ms": 5})

    normal = store._karen_turn_plan(store.get_room(room["id"]), project, {"content": "لینک ادمین رو از فوتر بردار", "id": "m1"})
    assert normal is not None
    assert normal["actions"] == [] and normal["mode"] == "work", "goal.start must never leak from a normal message; Karen does the edit"

    explicit_answer = json.dumps({"mode": "actions", "actions": [{"action": "goal.start", "args": {"project_id": project["id"], "goal": "تست‌ها سبز شوند"}}], "reply": ""})
    monkeypatch.setattr(store, "_call_auxiliary_model", lambda **kwargs: {"ok": True, "text": explicit_answer, "latency_ms": 5})
    explicit = store._karen_turn_plan(store.get_room(room["id"]), project, {"content": "حالت هدف: تست‌ها سبز شوند تا جواب دادی ادامه بده", "id": "m2"})
    assert explicit is not None and explicit["mode"] == "actions"
    assert [item["action"] for item in explicit["actions"]] == ["goal.start"]


def test_goal_action_executor_refuses_implicit_goal_start(store: StudioStore, sample_project: Path) -> None:
    project = store.create_project({"name": "Goal Executor", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "Direct: Karen", "kind": "personal", "category": "Direct", "agent_ids": [KAREN_ID]})
    result = store._execute_karen_action(
        {"action": "goal.start", "args": {"project_id": project["id"], "goal": "do something"}},
        room=room, project=project, run_id=None, task_id=None, advisory=None, original_message="یه تغییر ریز بده",
    )
    assert result["ok"] is False
    assert store.list_goals(project_id=project["id"]) == []


def test_fast_lane_never_answers_work_requests_and_drops_refusals(store: StudioStore, sample_project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for text in ("لینک ادمین رو از فوتر بردار", "remove the admin link from the footer", "رنگ دکمه رو عوض کن", "فایل رو درست کن"):
        assert karen_planner.is_work_request(text), text
        assert not karen_planner.is_ordinary_chat(text), text
        assert not karen_planner.is_simple_question(text), text

    assert karen_planner.is_ordinary_chat("پایتخت فرانسه کجاست؟")
    assert karen_planner.is_simple_question("پایتخت فرانسه کجاست؟")

    provider = store.create_provider({"name": "Fast Mock", "kind": "openai-compatible", "base_url": "http://127.0.0.1:9/v1", "models": ["fast-main"], "config": {"default_model": "fast-main", "key_optional": True}})
    store.set_karen_brain(provider["id"], "fast-main")
    project = store.create_project({"name": "Fast Lane Refusal", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "Direct: Karen", "kind": "personal", "category": "Direct", "agent_ids": [KAREN_ID]})
    agent = store._get_agent(KAREN_ID)
    calls: list[Any] = []
    monkeypatch.setattr(openai_compatible, "chat_completion", lambda *args, **kwargs: calls.append(kwargs) or {"ok": True, "text": "من فقط برای پاسخ‌های سریع هستم و امکان ویرایش فایل‌ها را ندارم."})

    edit = store.post_message(room["id"], {"content": "لینک ادمین رو از فوتر بردار", "recipient_id": KAREN_ID, "dispatch": False})
    assert store._try_fast_question(edit, room, project, agent) is None
    assert calls == [], "work requests must never reach the tool-less fast model"

    simple = store.post_message(room["id"], {"content": "پایتخت فرانسه کجاست؟", "recipient_id": KAREN_ID, "dispatch": False})
    assert store._try_fast_question(simple, room, project, agent) is None, "a refusal-style quick answer is discarded so the full agent can answer"
    assert calls, "the simple question did reach the fast lane"


def test_opencode_stream_reports_measured_tokens_and_cache() -> None:
    events = [
        {"type": "step_finish", "sessionID": "ses_1", "part": {"tokens": {"input": 100, "output": 20, "reasoning": 5, "cache": {"read": 800, "write": 70}}}},
        {"type": "step_finish", "sessionID": "ses_1", "part": {"tokens": {"input": 50, "output": 10, "reasoning": 0, "cache": {"read": 900, "write": 0}}}},
    ]
    raw = "\n".join(json.dumps(item) for item in events)
    info = cli_agents._extract_opencode_stream(raw)
    assert info["session_id"] == "ses_1"
    assert info["usage"] == {"prompt_tokens": 1920, "completion_tokens": 35}
    assert info["cache_hit_tokens"] == 1700 and info["cache_write_tokens"] == 70


def test_usage_is_recorded_and_reported_per_room(store: StudioStore, sample_project: Path) -> None:
    project = store.create_project({"name": "Usage Project", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "Direct: Karen", "kind": "personal", "category": "Direct", "agent_ids": [KAREN_ID]})
    other = store.create_room(project["id"], {"name": "Direct: Other", "kind": "personal", "category": "Direct", "agent_ids": [KAREN_ID]})
    store._record_usage("prov-opencode", "model-a", {"prompt_tokens": 1000, "completion_tokens": 50}, 900, source="cli", room_id=room["id"], agent_id=KAREN_ID)
    store._record_usage("prov-opencode", "model-a", {"prompt_tokens": 200, "completion_tokens": 10}, 0, source="cli", room_id=other["id"], agent_id=KAREN_ID)

    room_summary = store.usage_summary(room_id=room["id"])
    assert room_summary["input_tokens"] == 1000 and room_summary["total_tokens"] == 1050
    assert room_summary["cached_tokens"] == 900 and room_summary["cache_hit_percent"] == 90.0
    assert room_summary["estimated_tokens"] == 0

    overall = store.usage_summary()
    assert overall["total_tokens"] == 1260 and overall["cached_tokens"] == 900
    assert {item["room_id"] for item in overall["rooms"]} == {room["id"], other["id"]}
    by_room = {item["room_id"]: item for item in overall["rooms"]}
    assert by_room[room["id"]]["total_tokens"] == 1050 and by_room[room["id"]]["cache_hit_percent"] == 90.0
    assert by_room[other["id"]]["cache_hit_percent"] == 0.0

    context = store.context_usage(room_id=room["id"])
    assert context["used_tokens"] == 1000 and context["estimated"] is False
    assert context["last_request"]["cached_tokens"] == 900 and context["last_request"]["cache_hit_percent"] == 90.0
    assert context["room_usage"]["total_tokens"] == 1050
    assert context["usage"]["total_tokens"] == 1260

    # A room with no measured request yet keeps an explicit estimate label instead of fake cached numbers.
    empty_room = store.create_room(project["id"], {"name": "Direct: Empty", "kind": "personal", "category": "Direct", "agent_ids": [KAREN_ID]})
    empty_context = store.context_usage(room_id=empty_room["id"])
    assert empty_context["estimated"] is True and empty_context["last_request"] is None


def test_resumed_cli_prompt_is_a_small_cache_friendly_delta(store: StudioStore, sample_project: Path) -> None:
    project = store.create_project({"name": "Resume Cache", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "Direct: Karen", "kind": "personal", "category": "Direct", "agent_ids": [KAREN_ID]})
    store.post_message(room["id"], {"content": "پیام قبلی کاربر برای تاریخچه", "sender_type": "user", "sender_name": "You", "dispatch": False})
    agent = store._get_agent(KAREN_ID)
    message = {"id": "m-new", "content": "حالا این تغییر کوچک را انجام بده", "sender_type": "user", "sender_name": "You"}
    context = store._build_room_context(agent, room, project, message)
    assert "این تغییر کوچک" in context["cli_session_prompt"]
    assert "پیام قبلی کاربر برای تاریخچه" not in context["cli_session_prompt"], "resumed sessions already hold history; don't re-send it"
    assert len(context["cli_session_prompt"]) < len(context["cli_prompt"])
    assert context["metrics"]["prefix_cache_friendly"] is True
