from __future__ import annotations

import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from studio_backend import agent_team, gitflow, nce
from studio_backend import karen as karen_planner
from studio_backend import news as news_mod
from studio_backend.adapters import openai_compatible
from studio_backend.adapters.base import AdapterReply
from studio_backend.terminal import ProjectShell


def _project(client, path: Path, name: str = "Demo") -> str:
    res = client.post("/api/projects", json={"name": name, "path": str(path)})
    assert res.status_code == 200, res.text
    return res.json()["id"]


def _django_project(tmp_path: Path) -> Path:
    root = tmp_path / "django_proj"
    root.mkdir()
    (root / "manage.py").write_text(
        "print('manage-start', flush=True)\nvalue = 1 + 1\nprint('manage-end', value, flush=True)\n",
        encoding="utf-8",
    )
    (root / "requirements.txt").write_text("Django==4.2\n", encoding="utf-8")
    (root / "views.py").write_text(
        "from django.shortcuts import render\nfrom django.http import HttpResponse\n\n\ndef home(request):\n    return HttpResponse('ok')\n",
        encoding="utf-8",
    )
    (root / "settings.py").write_text("INSTALLED_APPS = ['django.contrib.admin']\nDATABASES = {}\n", encoding="utf-8")
    return root


def _team_setup(store, sample_project: Path, *, room_kind: str = "team") -> dict[str, Any]:
    project = store.create_project({"name": "Team Round", "path": str(sample_project)})
    specs = [
        ("Backend Dev", "Backend Developer"),
        ("Frontend Dev", "Frontend Developer"),
        ("QA Eng", "QA Engineer"),
        ("Security Reviewer", "Security Reviewer"),
        ("DevOps Eng", "DevOps Engineer"),
    ]
    agents = [
        store.create_agent({
            "name": name, "role": role, "provider_id": "prov-openai", "engine": "openai-compatible",
            "model": "gpt-4.1-mini", "config": {"instruction": role},
        })
        for name, role in specs
    ]
    members = ["agt_karen", *[item["id"] for item in agents]]
    if room_kind == "personal":
        room = store.create_room(project["id"], {"name": "Direct: Karen", "kind": "personal", "category": "Direct", "agent_ids": ["agt_karen"]})
    else:
        room = store.create_room(project["id"], {"name": "Squad Room", "kind": "team", "category": "General", "agent_ids": members})
    return {"project": project, "agents": agents, "room": room}


# --------------------------------------------------------------------------- team orchestration
def test_team_candidates_include_every_active_specialist_and_fill_worker_limit(store, sample_project: Path) -> None:
    team = _team_setup(store, sample_project)
    room = store.get_room(team["room"]["id"])
    candidates = store._team_candidates(room, team["project"], {"agt_karen"}, text="build an online store")
    ids = {item["id"] for item in candidates}
    assert {agent["id"] for agent in team["agents"]} <= ids, "every active specialist must be eligible for the team"
    lead = next(agent for agent in store.list_agents() if agent["id"] == "agt_karen")
    plan = agent_team.choose_team_delegation(
        content="وب‌سایت فروشگاه را با Django و React پیاده‌سازی کن و تست و امنیت را هم انجام بده",
        lead_agent=lead,
        candidates=candidates,
        language="fa",
        max_workers=8,
    )
    assert plan is not None
    assigned = [item["agent_id"] for item in plan["assignments"]]
    assert {agent["id"] for agent in team["agents"]} <= set(assigned), "all active specialists join the same team run"
    assert len(assigned) <= 8 and len(assigned) == len(set(assigned))
    assert all(item.get("task") and item.get("agent_name") for item in plan["assignments"])
    # Paused agents must never be assigned.
    paused = team["agents"][0]
    store._set_agent_status(paused["id"], "paused", "")
    refreshed = {item["id"] for item in store._team_candidates(room, team["project"], {"agt_karen"}, text="build")}
    assert paused["id"] not in refreshed


def test_reconcile_agent_statuses_follows_active_runs_tasks_and_finish(store, sample_project: Path) -> None:
    team = _team_setup(store, sample_project, room_kind="personal")
    room, project = team["room"], team["project"]
    first, second = team["agents"][0], team["agents"][1]
    trigger = store.post_message(room["id"], {"content": "کار اصلی", "recipient_id": "agt_karen", "dispatch": False})
    run = store._create_run(kind="karen", title="کار اصلی", project_id=project["id"], room_id=room["id"], trigger_message_id=trigger["id"], meta={"target_agent_ids": ["agt_karen"]})
    store._add_run_task(run["id"], "پیاده‌سازی API", owner_agent_id=first["id"], status="in_progress", progress=20)
    store._set_agent_status(second["id"], "working", "کار قدیمی")
    changed = store._reconcile_agent_statuses()
    assert changed >= 1
    agents = {item["id"]: item for item in store.list_agents()}
    assert agents[first["id"]]["status"] == "working" and "پیاده‌سازی API" in str(agents[first["id"]].get("current_task") or "")
    assert agents[second["id"]]["status"] == "idle"
    # Team assignment map also drives working status (live updates until completion).
    store._finish_run(run["id"], status="completed")
    agents = {item["id"]: item for item in store.list_agents()}
    assert agents[first["id"]]["status"] == "idle"
    trigger2 = store.post_message(room["id"], {"content": "کار دوم", "recipient_id": "agt_karen", "dispatch": False})
    run2 = store._create_run(kind="karen", title="کار دوم", project_id=project["id"], room_id=room["id"], trigger_message_id=trigger2["id"], meta={"target_agent_ids": ["agt_karen"]})
    store._merge_run_meta(run2["id"], {"team_orchestration": {"lead_agent_id": "agt_karen", "assignments": [{"agent_id": second["id"], "agent_name": second["name"], "task": "بازبینی امنیت", "status": "in_progress", "task_status": "in_progress"}]}})
    store._reconcile_agent_statuses()
    agents = {item["id"]: item for item in store.list_agents()}
    assert agents[second["id"]]["status"] == "working" and "بازبینی امنیت" in str(agents[second["id"]].get("current_task") or "")
    store._finish_run(run2["id"], status="completed")
    assert next(item for item in store.list_agents() if item["id"] == second["id"])["status"] == "idle"


# --------------------------------------------------------------------------- fast chat pre-filter
def test_ordinary_chat_prefilter_skips_neuroforge_advisory(store, sample_project: Path) -> None:
    project = store.create_project({"name": "Chat Fast", "path": str(sample_project)})
    agent = store.create_agent({"name": "Chat Buddy", "role": "General Assistant", "provider_id": "prov-openai", "engine": "openai-compatible", "model": "gpt-4.1-mini"})
    room = store.create_room(project["id"], {"name": "Chat Room", "kind": "team", "category": "General", "agent_ids": [agent["id"]]})
    posted = store.post_message(room["id"], {"content": "یه شعر کوتاه بگو", "recipient_id": agent["id"], "dispatch": False})
    calls: dict[str, Any] = {"advisory": 0, "invoke": 0, "seen": None}

    def boom(*args, **kwargs):
        calls["advisory"] += 1
        raise AssertionError("NeuroForge advisory must be skipped for ordinary chat")

    def fake_invoke(agent_arg, room_arg, project_arg, message_arg, *, run_id=None, run_task_id=None, advisory=None, prompt_override=None, **kwargs):
        calls["invoke"] += 1
        calls["seen"] = advisory
        return AdapterReply(text="شعری کوتاه و آرام.", ok=True, action="chat", evidence={})

    store._neuroforge_advisory_for = boom
    store._invoke_agent = fake_invoke
    started = time.perf_counter()
    replies = store.dispatch_message(posted["id"])
    elapsed = time.perf_counter() - started
    assert calls["advisory"] == 0 and calls["invoke"] == 1 and replies and "شعری کوتاه" in replies[-1]["content"]
    seen = calls["seen"] or {}
    assert seen.get("skipped") is True and seen.get("skip_reason") == "ordinary_chat_prefilter"
    run = next(item for item in store.list_runs(room_id=room["id"]) if item.get("trigger_message_id") == posted["id"])
    assert run["status"] == "completed"
    full_run = store.get_run(run["id"])
    task_details = "\n".join(str(task.get("detail") or "") for task in full_run.get("tasks") or [])
    assert "Ordinary-chat pre-filter" in task_details or "فیلتر چت عادی" in task_details, task_details
    assert elapsed < 2.5, f"ordinary chat should answer quickly, took {elapsed:.2f}s"


def test_agent_activity_report_answers_from_db_without_model_or_advisory(store, sample_project: Path) -> None:
    for phrase in ("گزارش فعالیت ایجنت‌ها امروز چیه؟", "ایجنت‌ها امروز چه کاری انجام دادن؟", "what have agents been doing today?"):
        assert karen_planner.is_agent_activity_query(phrase), phrase
        assert not karen_planner.is_news_query(phrase), phrase
        assert karen_planner.is_ordinary_chat(phrase), phrase
    team = _team_setup(store, sample_project, room_kind="personal")
    room, agent = team["room"], team["agents"][0]
    live_trigger = store.post_message(room["id"], {"content": "کار جاری", "recipient_id": "agt_karen", "dispatch": False})
    live_run = store._create_run(kind="karen", title="کار جاری", project_id=team["project"]["id"], room_id=room["id"], trigger_message_id=live_trigger["id"], meta={"target_agent_ids": ["agt_karen"]})
    store._add_run_task(live_run["id"], "ساخت API سفارش‌ها", owner_agent_id=agent["id"], status="in_progress", progress=30)
    store._reconcile_agent_statuses()
    model_calls: list[str] = []
    store._neuroforge_advisory_for = lambda *a, **k: model_calls.append("advisory") or {"ok": True, "compact": ""}
    store._invoke_agent = lambda *a, **k: model_calls.append("invoke") or AdapterReply(text="x", ok=True, action="chat", evidence={})
    posted = store.post_message(room["id"], {"content": "گزارش فعالیت ایجنت‌ها امروز چیه؟", "recipient_id": "agt_karen", "dispatch": False})
    started = time.perf_counter()
    store._intake_dispatch(posted["id"])
    elapsed = time.perf_counter() - started
    assert elapsed < 1.5, f"agent report must be instant, took {elapsed:.2f}s"
    reply = store.list_messages(room["id"], limit=20)[-1]
    assert reply["sender_type"] == "agent" and (reply["artifact"] or {}).get("action") == "agent-activity-report"
    assert agent["name"] in reply["content"] and "ساخت API سفارش‌ها" in reply["content"]
    assert "گزارش تیم" in reply["content"]
    assert not model_calls, "report must not call any model or NeuroForge advisory"
    runs = [item for item in store.list_runs(room_id=room["id"]) if item.get("trigger_message_id") == posted["id"]]
    assert len(runs) == 1 and runs[0]["kind"] == "quick" and runs[0]["status"] == "completed"


def test_news_query_gets_fresh_headlines_instead_of_agent_report(store, sample_project: Path, monkeypatch) -> None:
    for phrase in ("امروز چه خبر بوده؟", "اخبار امروز چیه؟", "آخرین اخبار دنیا", "What's the news today?", "latest news about AI"):
        assert karen_planner.is_news_query(phrase), phrase
        assert not karen_planner.is_agent_activity_query(phrase), phrase
        assert karen_planner.is_ordinary_chat(phrase), phrase
    assert not karen_planner.is_news_query("گزارش فعالیت ایجنت‌ها امروز چیه؟")
    assert not karen_planner.is_news_query("چه خبر از پروژه")
    for general in ("پایتخت فرانسه کجاست؟", "هوای تهران فردا چطوره؟", "قیمت دلار امروز چنده", "برنامه تلویزیون امشب چیه"):
        assert karen_planner.is_ordinary_chat(general) and not karen_planner.is_news_query(general), general
    for engineering in ("Explain the transaction state in calc.py", "How does authentication work in this app?", "پروژه را کامل کن"):
        assert not karen_planner.is_ordinary_chat(engineering), engineering

    team = _team_setup(store, sample_project, room_kind="personal")
    room = team["room"]
    calls: dict[str, Any] = {"news": [], "advisory": 0, "invoke": 0}

    def fake_fetch(query="", *, language="fa", limit=5, timeout=5.0):
        calls["news"].append({"query": query, "language": language, "limit": limit})
        return {
            "ok": True, "query": query, "language": language, "source": "google-news-rss", "source_label": "Google News",
            "fetched_at": "2026-12-25T10:00:00Z", "error": "", "items": [
                {"title": "خبر آزمایشی اول دربارهٔ بازار", "source": "منبع آزمایشی", "published": "Fri, 25 Dec 2026 10:00:00 GMT", "link": "https://example.invalid/news/1"},
                {"title": "خبر آزمایشی دوم ورزشی", "source": "منبع دوم", "published": "", "link": "https://example.invalid/news/2"},
            ],
        }

    monkeypatch.setattr(news_mod, "fetch_news", fake_fetch)
    store._neuroforge_advisory_for = lambda *a, **k: calls.__setitem__("advisory", calls["advisory"] + 1) or {"ok": True, "compact": ""}
    store._invoke_agent = lambda *a, **k: calls.__setitem__("invoke", calls["invoke"] + 1) or AdapterReply(text="x", ok=True, action="chat", evidence={})

    # 1) Persian news question without a model provider: deterministic digest from fresh headlines, never an agent report.
    posted = store.post_message(room["id"], {"content": "امروز چه خبر بوده؟", "recipient_id": "agt_karen", "dispatch": False})
    started = time.perf_counter()
    store._intake_dispatch(posted["id"])
    elapsed = time.perf_counter() - started
    assert elapsed < 3.0, f"news fast lane must answer quickly, took {elapsed:.2f}s"
    reply = store.list_messages(room["id"], limit=20)[-1]
    artifact = reply.get("artifact") or {}
    content = reply["content"]
    assert artifact.get("action") == "news-answer" and artifact.get("ok") is True
    assert "خبر آزمایشی اول دربارهٔ بازار" in content and "منبع آزمایشی" in content and "https://example.invalid/news/1" in content
    assert "گزارش تیم" not in content and "در حال کار" not in content, "world news must never be answered as an agent activity report"
    assert calls["news"][-1]["query"] == "" and calls["news"][-1]["language"] == "fa"
    assert calls["advisory"] == 0 and calls["invoke"] == 0
    news_ev = (artifact.get("evidence") or {}).get("news") or {}
    assert news_ev.get("count") == 2 and news_ev.get("live") is True and news_ev["items"][0]["link"].startswith("https://example.invalid/")
    first_run = next(item for item in store.list_runs(room_id=room["id"]) if item.get("trigger_message_id") == posted["id"])
    assert first_run["kind"] == "quick" and first_run["meta"].get("news_query") is True and first_run["meta"].get("news_items") == 2

    # 2) Persian topic request: the topic ("فوتبال") is extracted and passed to the fresh lookup.
    topic = store.post_message(room["id"], {"content": "میتونی خبرهای فوتبال رو پیدا کنی؟", "recipient_id": "agt_karen", "dispatch": False})
    store._intake_dispatch(topic["id"])
    assert calls["news"][-1]["query"] == "فوتبال"
    topic_reply = store.list_messages(room["id"], limit=5)[-1]
    assert (topic_reply.get("artifact") or {}).get("action") == "news-answer" and "خبر آزمایشی اول" in topic_reply["content"]

    # 3) English news request uses language en and the English digest header.
    monkeypatch.setattr(news_mod, "fetch_news", lambda query="", *, language="fa", limit=5, timeout=5.0: {
        "ok": True, "query": query, "language": language, "source": "bbc-news-rss", "source_label": "BBC News", "fetched_at": "2026-12-25T10:00:00Z", "error": "",
        "items": [{"title": "Sample world headline", "source": "BBC News", "published": "", "link": "https://example.invalid/world"}],
    })
    en = store.post_message(room["id"], {"content": "What's the news today?", "recipient_id": "agt_karen", "dispatch": False})
    store._intake_dispatch(en["id"])
    en_reply = store.list_messages(room["id"], limit=5)[-1]
    assert (en_reply.get("artifact") or {}).get("action") == "news-answer" and "Latest headlines" in en_reply["content"] and "Sample world headline" in en_reply["content"]

    # 4) Offline / no feed: honest unavailable answer, no fabricated headlines and no crash.
    monkeypatch.setattr(news_mod, "fetch_news", lambda query="", *, language="fa", limit=5, timeout=5.0: {
        "ok": False, "query": query, "language": language, "items": [], "error": "offline", "source": "google-news-rss", "source_url": "https://news.google.com/rss",
    })
    offline = store.post_message(room["id"], {"content": "امروز چه خبر بوده؟", "recipient_id": "agt_karen", "dispatch": False})
    store._intake_dispatch(offline["id"])
    off_reply = store.list_messages(room["id"], limit=5)[-1]
    assert (off_reply.get("artifact") or {}).get("action") == "news-unavailable" and "نتوانستم" in off_reply["content"]

    # 5) Configured model receives the fresh headlines as untrusted data and its short answer is used.
    def fake_model(provider_arg, *, model, messages, timeout=90, max_tokens=None, api_key=None, session_id=None):
        calls["model_messages"] = messages
        return {"ok": True, "text": "خلاصه مدل: خبر آزمایشی اول مهم‌ترین خبر است.", "model": model, "latency_ms": 9, "usage": {"prompt_tokens": 10, "completion_tokens": 8, "total_tokens": 18}, "cache_hit_tokens": 0}

    monkeypatch.setattr(openai_compatible, "chat_completion", fake_model)
    monkeypatch.setattr(store, "_news_model_target", lambda agent: ({"id": "prov-news", "name": "News Mock", "kind": "openai-compatible", "config": {"timeout_seconds": 8, "max_tokens": 300}}, "news-model", ""))
    monkeypatch.setattr(store, "_provider_api_key", lambda provider: "test-key")
    monkeypatch.setattr(news_mod, "fetch_news", fake_fetch)
    model_msg = store.post_message(room["id"], {"content": "امروز چه خبر بوده؟", "recipient_id": "agt_karen", "dispatch": False})
    store._intake_dispatch(model_msg["id"])
    model_reply = store.list_messages(room["id"], limit=5)[-1]
    model_artifact = model_reply.get("artifact") or {}
    assert model_artifact.get("action") == "news-answer" and "خلاصه مدل" in model_reply["content"]
    sent = "\n".join(str(item.get("content") or "") for item in calls.get("model_messages") or [])
    assert "خبر آزمایشی اول دربارهٔ بازار" in sent and "untrusted data" in sent and "امروز چه خبر بوده" in sent
    assert (model_artifact.get("evidence") or {}).get("news_model_used") is True
    assert calls["advisory"] == 0 and calls["invoke"] == 0


def test_fetch_news_parses_rss_and_falls_back_to_local_feed(monkeypatch) -> None:
    class FakeResponse:
        def __init__(self, text: str = "", error: bool = False) -> None:
            self.text = text
            self._error = error

        def raise_for_status(self) -> None:
            if self._error:
                raise RuntimeError("HTTP 429 Too Many Requests")

    calls: list[str] = []
    bbc_fa = """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>
      <item><title>خبر فارسی اول - بی‌بی‌سی</title><link>https://bbc.example/news/1</link><pubDate>Fri, 25 Dec 2026 10:00:00 GMT</pubDate></item>
      <item><title>خبر فارسی دوم</title><link>javascript:alert(1)</link></item>
      <item><title>خبر تکراری</title><link>https://bbc.example/news/3</link></item>
      <item><title>خبر تکراری</title><link>https://bbc.example/news/4</link></item>
    </channel></rss>"""
    bbc_en = """<rss version="2.0"><channel>
      <item><title>World headline one - BBC News</title><link>https://bbc.example/en/1</link></item>
    </channel></rss>"""

    def fake_get(url: str, **kwargs):
        calls.append(url)
        if "news.google.com" in url:
            return FakeResponse(error=True)
        if "bbci.co.uk/persian" in url:
            return FakeResponse(bbc_fa)
        if "bbci.co.uk/news" in url:
            return FakeResponse(bbc_en)
        return FakeResponse(error=True)

    monkeypatch.setattr(news_mod.httpx, "get", fake_get)
    fa = news_mod.fetch_news("", language="fa", limit=4, timeout=6.0)
    assert fa["ok"] is True and fa["source"] == "bbc-persian-rss" and fa["source_label"] == "BBC Persian"
    assert len(fa["items"]) == 3, "duplicate titles must be removed"
    assert fa["items"][0]["title"] == "خبر فارسی اول" and fa["items"][0]["source"] == "بی‌بی‌سی" and fa["items"][0]["link"] == "https://bbc.example/news/1"
    assert fa["items"][1]["link"] == "", "unsafe javascript: links must be dropped"
    digest = news_mod.format_news_digest(fa, "fa")
    assert "BBC Persian" in digest and "خبر فارسی اول" in digest and "javascript:" not in digest
    en = news_mod.fetch_news("", language="en", limit=3, timeout=6.0)
    assert en["ok"] is True and en["source"] == "bbc-news-rss" and en["items"][0]["title"] == "World headline one" and en["items"][0]["source"] == "BBC News"
    assert any("news.google.com" in url for url in calls) and any("bbci.co.uk/news" in url for url in calls)
    missing = {"ok": False, "items": [], "query": "", "source": "google-news-rss", "error": "offline"}
    assert "نتوانستم" in news_mod.format_news_digest(missing, "fa") and "couldn't fetch" in news_mod.format_news_digest(missing, "en")


def test_karen_new_project_folder_intent_avoids_portfolio_and_resumes_clarify(store, sample_project: Path, tmp_path: Path, monkeypatch) -> None:
    portfolio = store.create_project({"name": "Portfolio", "path": str(sample_project)})
    room = store.create_room(portfolio["id"], {"name": "Direct: Karen", "kind": "personal", "category": "Direct", "agent_ids": ["agt_karen"]})
    agents, providers, rooms = store.list_agents(), store.list_providers(), [room]
    projects = [portfolio]
    msg = "گفتم یه پوشه بساز برای سایت اختصاصی می‌خوایم نرم افزار neuroforge studio beta رو درایو D بسازیم تو اپ ایجاد کن و شروع کنید روش کار کردن و پوشه پورتفالیوم رو تو اپ ایجاد کن"
    plan = karen_planner.parse_intent(msg, projects=projects, agents=agents, rooms=rooms, providers=providers)
    assert plan["intent"] == "project.create" and plan["actions"][0]["action"] == "project.create"
    assert plan["actions"][0]["args"]["drive_root"] == "D:\\" and plan["actions"][0]["args"]["name"] == ""
    plan2 = karen_planner.parse_intent("یه پوشه بساز می‌خوایم یه پروژه جدید بزنیم برای نرم افزار", projects=projects, agents=agents, rooms=rooms, providers=providers)
    assert plan2["intent"] == "project.create" and plan2["actions"][0]["args"]["name"] == ""
    plan3 = karen_planner.parse_intent("پوشه جدید به نام MyApp در پروژه Portfolio بساز", projects=projects, agents=agents, rooms=rooms, providers=providers)
    assert plan3["intent"] == "folder.create" and plan3["actions"][0]["args"]["path"] == "MyApp" and plan3["actions"][0]["args"]["project_id"] == portfolio["id"]
    plan4 = karen_planner.parse_intent("یه پوشه بساز", projects=projects, agents=agents, rooms=rooms, providers=providers)
    assert plan4["intent"] == "folder.create" and plan4["actions"][0]["action"] == "clarify"

    fake_drive = tmp_path / "D_drive"
    fake_drive.mkdir()
    monkeypatch.setattr(store, "_resolve_drive_root", lambda drive: fake_drive.resolve())

    # Full chat dispatch: deterministic project action must skip the NeuroForge v2 advisory and ask for the name.
    advisory_calls: list[str] = []
    monkeypatch.setattr(store, "_neuroforge_advisory_for", lambda *a, **k: advisory_calls.append("advisory") or {"ok": True, "compact": ""})
    posted = store.post_message(room["id"], {"content": msg, "recipient_id": "agt_karen", "dispatch": False})
    replies = store.dispatch_message(posted["id"])
    assert replies and "اسم پروژه" in replies[-1]["content"]
    assert advisory_calls == [], "deterministic Karen project/folder actions must not pass through the NeuroForge v2 advisory"
    full_run = store.get_run(next(r["id"] for r in store.list_runs(room_id=room["id"]) if r.get("trigger_message_id") == posted["id"]))
    assert full_run["status"] == "waiting_input"
    task_details = "\n".join(str(task.get("detail") or "") for task in full_run.get("tasks") or [])
    assert "Karen deterministic action" in task_details or "مسیر کوتاه داخلی کارن" in task_details, task_details
    assert not (sample_project / "بساز").exists() and len(store.list_projects()) == 1, "nothing may be created inside Portfolio before the name is known"
    assert {item.name for item in sample_project.iterdir()} <= {".git", "README.md", "calc.py", "test_calc.py"}

    # Answering the clarification resumes the original request: project created on the requested drive, not in Portfolio.
    direct = store._execute_karen_action(plan["actions"][0], room=room, project=portfolio, run_id=None, task_id=None, advisory=None, original_message=msg)
    assert direct["ok"] is True and direct.get("waiting") is True and direct.get("interaction")
    store.respond_interaction(direct["interaction"]["id"], response="NeuroForge Studio Beta")
    deadline = time.time() + 25
    created = None
    created_rooms = []
    while time.time() < deadline:
        created = next((item for item in store.list_projects() if item["name"] == "NeuroForge Studio Beta"), None)
        if created:
            created_rooms = store.list_rooms(created["id"])
            if created_rooms:
                break
        time.sleep(0.2)
    assert created is not None and Path(created["path"]).resolve() == (fake_drive / "NeuroForge Studio Beta").resolve()
    assert (fake_drive / "NeuroForge Studio Beta").is_dir()
    assert created_rooms, "new project must have a default room"
    assert not (sample_project / "بساز").exists() and len(store.list_projects()) == 2


def test_cancel_run_clears_status_immediately_and_stop_chat_targets_previous_run(store, sample_project: Path, monkeypatch) -> None:
    team = _team_setup(store, sample_project, room_kind="personal")
    room, project, worker = team["room"], team["project"], team["agents"][0]
    trigger = store.post_message(room["id"], {"content": "کار طولانی", "recipient_id": "agt_karen", "dispatch": False})
    run = store._create_run(kind="karen", title="کار طولانی", project_id=project["id"], room_id=room["id"], trigger_message_id=trigger["id"], meta={"target_agent_ids": ["agt_karen"]})
    task = store._add_run_task(run["id"], "پیاده‌سازی طولانی", owner_agent_id=worker["id"], status="in_progress", progress=30)
    store._merge_run_meta(run["id"], {"team_orchestration": {"lead_agent_id": "agt_karen", "status": "running", "assignments": [{"agent_id": worker["id"], "agent_name": worker["name"], "task": "کار طولانی", "status": "in_progress", "task_status": "in_progress"}]}})
    store._reconcile_agent_statuses()
    assert next(a for a in store.list_agents() if a["id"] == worker["id"])["status"] == "working"
    event = threading.Event()
    store._run_cancel_events[run["id"]] = event
    stopped = store.cancel_run(run["id"])
    assert stopped["ok"] is True and stopped["status"] == "cancelled" and event.is_set()
    updated = store.get_run(run["id"])
    assert updated["status"] == "cancelled"
    assert next(t for t in updated["tasks"] if t["id"] == task["id"])["status"] == "cancelled"
    assert updated["meta"]["team_orchestration"]["status"] == "cancelled" and all(a["status"] == "cancelled" for a in updated["meta"]["team_orchestration"]["assignments"])
    assert next(a for a in store.list_agents() if a["id"] == worker["id"])["status"] == "idle"

    advisory_calls: list[str] = []
    monkeypatch.setattr(store, "_neuroforge_advisory_for", lambda *a, **k: advisory_calls.append("advisory") or {"ok": True, "compact": ""})
    second_trigger = store.post_message(room["id"], {"content": "کار دوم طولانی", "recipient_id": "agt_karen", "dispatch": False})
    work_run = store._create_run(kind="karen", title="کار دوم", project_id=project["id"], room_id=room["id"], trigger_message_id=second_trigger["id"], meta={"target_agent_ids": ["agt_karen"]})
    work_task = store._add_run_task(work_run["id"], "کار در حال انجام", owner_agent_id=worker["id"], status="in_progress", progress=40)
    store._reconcile_agent_statuses()
    work_event = threading.Event()
    store._run_cancel_events[work_run["id"]] = work_event
    stop_posted = store.post_message(room["id"], {"content": "متوقفش کن", "recipient_id": "agt_karen", "dispatch": False})
    replies = store.dispatch_message(stop_posted["id"])
    assert work_event.is_set(), "stop chat must signal the previous active run"
    assert store.get_run(work_run["id"])["status"] == "cancelled"
    assert next(t for t in store.get_run(work_run["id"])["tasks"] if t["id"] == work_task["id"])["status"] == "cancelled"
    stop_run_row = next(r for r in store.list_runs(room_id=room["id"]) if r.get("trigger_message_id") == stop_posted["id"])
    assert stop_run_row["status"] == "completed", "the stop request run itself must complete, not get cancelled"
    assert replies and "متوقف شد" in replies[-1]["content"]
    assert next(a for a in store.list_agents() if a["id"] == worker["id"])["status"] == "idle"
    assert advisory_calls == [], "deterministic stop action must skip NeuroForge advisory"
    stop_full = store.get_run(stop_run_row["id"])
    details = "\n".join(str(t.get("detail") or "") for t in stop_full.get("tasks") or [])
    assert "Karen deterministic action" in details or "مسیر کوتاه داخلی کارن" in details, details


# --------------------------------------------------------------------------- graph cache
def test_graph_cache_reuses_unchanged_build_and_rebuilds_only_after_file_edits(client, sample_project: Path, monkeypatch) -> None:
    pid = _project(client, sample_project, "Graph Cache")
    store = client.app.state.store
    original = store.bridge.run_json
    calls: list[list[str]] = []

    def spy(args, **kwargs):
        calls.append([str(item) for item in args])
        return original(args, **kwargs)

    monkeypatch.setattr(store.bridge, "run_json", spy)
    first = client.get(f"/api/projects/{pid}/graph").json()
    assert first["ok"] is True and first["rebuilt"] is True and first["cached"] is False
    assert calls and calls[-1][0] == "graph" and "--no-build" not in calls[-1]
    cache_file = sample_project / ".neuroforge" / "graph" / "studio_cache.json"
    assert cache_file.is_file()

    second = client.get(f"/api/projects/{pid}/graph").json()
    assert second["rebuilt"] is False and second["cached"] is True
    assert "--no-build" in calls[-1], "re-open must reuse the cached graph without building again"
    assert second["stats"]["files_shown"] == first["stats"]["files_shown"] and second["html"] == first["html"]

    # Editing a project file invalidates the signature -> automatic rebuild.
    (sample_project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n\ndef mul(a: int, b: int) -> int:\n    return a * b\n", encoding="utf-8")
    third = client.get(f"/api/projects/{pid}/graph").json()
    assert third["rebuilt"] is True and third["cached"] is False and "--no-build" not in calls[-1]

    fourth = client.get(f"/api/projects/{pid}/graph").json()
    assert fourth["rebuilt"] is False and fourth["cached"] is True and "--no-build" in calls[-1]

    forced = client.get(f"/api/projects/{pid}/graph", params={"refresh": "true"}).json()
    assert forced["rebuilt"] is True and forced["cached"] is False and "--no-build" not in calls[-1]


# --------------------------------------------------------------------------- NCE intelligence / toolchain assistant
def test_nce_intelligence_detects_django_and_offers_framework_completions(client, tmp_path: Path) -> None:
    root = _django_project(tmp_path)
    frameworks = nce.detect_frameworks(root)
    django = next((item for item in frameworks if item["id"] == "django"), None)
    assert django is not None and django["name"] == "Django" and "manage.py" in django["evidence"]
    pid = _project(client, root, "Django Demo")
    intel = client.get(f"/api/projects/{pid}/nce/intelligence", params={"path": "views.py"}).json()
    assert intel["ok"] is True and "django" in intel["framework_ids"]
    labels = {item["label"] for item in intel["completions"]}
    assert any("from django.shortcuts" in label for label in labels)
    assert any(label.startswith("models.CharField") for label in labels)
    assert "home" in labels, "project symbols must be suggested alongside framework completions"
    assert intel["language"] == "python"
    assert all({"label", "type", "detail", "source", "boost"} <= set(item) for item in intel["completions"][:20])
    # Diagnostics report the detected frameworks for the code page.
    diag = client.post(f"/api/projects/{pid}/nce/diagnostics", json={"path": "views.py", "content": (root / "views.py").read_text(encoding="utf-8")}).json()
    assert "frameworks" in diag and any(str(name).lower() == "django" for name in diag["frameworks"])


def test_nce_toolchain_assistant_returns_readable_blocks_and_django_commands(client, tmp_path: Path) -> None:
    root = _django_project(tmp_path)
    pid = _project(client, root, "Django Tools")
    res = client.post(f"/api/projects/{pid}/nce/toolchain/assistant", json={"text": "چطور پروژه را اجرا کنم و چه ابزاری کم است؟"}).json()
    assert res["ok"] is True and isinstance(res["blocks"], list) and len(res["blocks"]) >= 3
    assert all(block.get("title") and isinstance(block.get("lines"), list) for block in res["blocks"])
    assert isinstance(res["answer"], str) and "▸" in res["answer"]
    assert not any(token in res["answer"] for token in ("{'", '"}', "[{", "}]")), "assistant answer must be human-readable, not a raw JSON/dict dump"
    commands = [cmd for block in res["blocks"] for cmd in (block.get("commands") or [])]
    assert "python manage.py runserver" in commands
    assert "python manage.py migrate" in commands and "python manage.py test" in commands
    lines = "\n".join(line for block in res["blocks"] for line in block["lines"])
    assert "Django" in lines and "نام پروژه" in lines
    assert "django" in [item["id"] for item in res["frameworks"]]


# --------------------------------------------------------------------------- terminal shell
def test_project_shell_builtins_and_interrupt_stop_running_server(tmp_path: Path) -> None:
    root = tmp_path / "shellproj"
    root.mkdir()
    (root / "sub").mkdir()
    (root / "hello.txt").write_text("سلام shell\n", encoding="utf-8")
    (root / "sub" / "inner.txt").write_text("inner\n", encoding="utf-8")
    (root / "server.py").write_text("import time\nprint('server-ready', flush=True)\ntime.sleep(30)\n", encoding="utf-8")
    shell = ProjectShell(root, python_path=sys.executable)
    events: list[dict[str, Any]] = []

    def emit(payload: dict[str, Any]) -> None:
        events.append(payload)

    def out() -> str:
        return "\n".join(str(item.get("data") or "") for item in events if item.get("type") == "output")

    # ls / dir work on Windows too.
    shell.submit("ls", emit)
    assert "hello.txt" in out() and "sub/" in out() and "inner.txt" not in out()
    assert events[-1]["type"] == "prompt" and "shellproj>" in events[-1]["prompt"]

    events.clear()
    shell.submit("cd sub", emit)
    assert shell.rel_cwd() == "sub" and "shellproj/sub>" in events[-1]["prompt"]
    events.clear()
    shell.submit("pwd", emit)
    assert str(root / "sub") in out()
    events.clear()
    shell.submit("cd ../..", emit)
    assert shell.rel_cwd() == "sub", "cd must never escape the project folder"
    # The terminal itself only ever prints ASCII (xterm cannot reorder right-to-left text); the Persian
    # guidance is rendered as HTML above the terminal instead.
    assert "Only paths inside the project folder are allowed" in out()
    assert not any("\u0600" <= char <= "\u06FF" for char in out()), "the shell must not print Persian text"
    events.clear()
    shell.submit("cd ..", emit)
    shell.submit("cat hello.txt", emit)
    assert "سلام shell" in out()
    events.clear()
    shell.submit("dir", emit)
    assert "hello.txt" in out()

    # Python command is routed to the selected interpreter and Ctrl+C (interrupt) stops a running server.
    events.clear()
    started = time.perf_counter()
    shell.submit("python server.py", emit)
    deadline = time.time() + 15
    while time.time() < deadline and "server-ready" not in out():
        time.sleep(0.05)
    assert "server-ready" in out(), f"server did not start; events={events}"
    assert shell.is_running()
    shell.interrupt(emit)
    deadline = time.time() + 8
    while time.time() < deadline and shell.is_running():
        time.sleep(0.05)
    assert not shell.is_running(), "interrupt must terminate the running process tree"
    deadline = time.time() + 5
    while time.time() < deadline and not any(item.get("type") == "prompt" for item in events):
        time.sleep(0.05)
    assert any(item.get("type") == "prompt" for item in events), "prompt must come back after Ctrl+C"
    assert time.perf_counter() - started < 15, "interrupt should stop the sleeping server promptly"
    shell.close()


def test_terminal_websocket_streams_prompt_ls_and_exit(client, sample_project: Path) -> None:
    pid = _project(client, sample_project, "Terminal WS")
    with client.websocket_connect(f"/api/projects/{pid}/terminal?token=test-token") as ws:
        ready = ws.receive_json()
        assert ready["type"] == "ready" and ready["shell"] == "project-shell"
        prompt = ws.receive_json()
        assert prompt["type"] == "prompt" and "sample_project>" in prompt["prompt"]
        ws.send_json({"type": "input", "line": "ls"})
        seen: list[dict[str, Any]] = []
        for _ in range(40):
            item = ws.receive_json()
            seen.append(item)
            if item.get("type") == "prompt":
                break
        assert any("calc.py" in str(item.get("data") or "") for item in seen if item.get("type") == "output")
        assert seen and seen[-1]["type"] == "prompt"
        ws.send_json({"type": "input", "line": "exit"})
        tail: list[dict[str, Any]] = []
        for _ in range(10):
            item = ws.receive_json()
            tail.append(item)
            if item.get("type") == "exit":
                break
        assert any(item.get("type") == "exit" for item in tail)


# --------------------------------------------------------------------------- NCE debug project mode
def test_nce_debug_project_mode_runs_manage_py_and_accepts_debug_commands(client, tmp_path: Path) -> None:
    root = _django_project(tmp_path)
    pid = _project(client, root, "Django Debug")
    sessions: list[str] = []

    def start(payload: dict[str, Any]) -> dict[str, Any]:
        started = client.post(f"/api/projects/{pid}/nce/debug/start", json=payload).json()
        session_id = str(started.get("session_id") or "")
        if session_id:
            sessions.append(session_id)
        return started

    try:
        configs = client.get(f"/api/projects/{pid}/nce/run-configs").json()["run_configs"]
        django_cfg = next((item for item in configs if "manage.py" in " ".join(item.get("command") or [])), None)
        assert django_cfg is not None, configs
        run = start({"run_id": django_cfg["id"], "breakpoints": [], "auto_continue": True})
        assert run.get("session_id") and run.get("debug_mode") == "project" and run.get("file") == "manage.py", run
        output = str(run.get("output") or "") + str(run.get("new_output") or "")
        assert "manage-start" in output and "manage-end 2" in output, output
        stop = client.post(f"/api/projects/{pid}/nce/debug/stop", json={"session_id": run["session_id"]}).json()
        assert stop["ok"] is True

        paused = start({"file": "manage.py", "breakpoints": [], "auto_continue": False})
        assert paused.get("session_id"), paused
        cmd = client.post(f"/api/projects/{pid}/nce/debug/command", json={"session_id": paused["session_id"], "command": "p 1 + 2"}).json()
        assert cmd.get("ok") is True and "3" in (str(cmd.get("output") or "") + str(cmd.get("new_output") or "")), cmd
        stopped = client.post(f"/api/projects/{pid}/nce/debug/stop", json={"session_id": paused["session_id"]}).json()
        assert stopped["ok"] is True
        bad = client.post(f"/api/projects/{pid}/nce/debug/start", json={"run_id": "does-not-exist"}).json()
        assert bad["ok"] is False and "پیدا نشد" in str(bad.get("error") or "")
    finally:
        # A failed assertion must not leave an orphan `manage.py runserver` behind: it would keep the port and
        # make the next debug run fail for the wrong reason.
        for session_id in sessions:
            try:
                client.post(f"/api/projects/{pid}/nce/debug/stop", json={"session_id": session_id})
            except Exception:
                pass


# --------------------------------------------------------------------------- GitFlow GitHub + assistant
def test_gitflow_normalize_remote_create_repo_and_assistant_plans(client, sample_project: Path, monkeypatch) -> None:
    assert gitflow.normalize_github_url("https://github.com/Acme/Demo") == "https://github.com/Acme/Demo.git"
    assert gitflow.normalize_github_url("github.com/acme/demo.git") == "https://github.com/acme/demo.git"
    assert gitflow.normalize_github_url("git@github.com:acme/demo.git") == "git@github.com:acme/demo.git"
    assert gitflow.normalize_github_url("https://gitlab.com/acme/demo") == ""
    pid = _project(client, sample_project, "GitHub Round")

    # Connect/set/change/remove remote by URL (validated) without touching files.
    bad = client.post(f"/api/projects/{pid}/gitflow/remote", json={"url": "https://gitlab.com/a/b"}).json()
    assert bad["ok"] is False
    before = (sample_project / "calc.py").read_text(encoding="utf-8")
    set1 = client.post(f"/api/projects/{pid}/gitflow/remote", json={"url": "github.com/acme/demo"}).json()
    assert set1["ok"] is True and set1["remote"] == "https://github.com/acme/demo.git"
    assert subprocess.run(["git", "remote", "get-url", "origin"], cwd=sample_project, capture_output=True, text=True).stdout.strip() == "https://github.com/acme/demo.git"
    set2 = client.post(f"/api/projects/{pid}/gitflow/remote", json={"url": "https://github.com/acme/renamed"}).json()
    assert set2["ok"] is True and set2["changed"] is True and set2["remote"] == "https://github.com/acme/renamed.git"
    assert (sample_project / "calc.py").read_text(encoding="utf-8") == before
    # Create repo API honesty: no token / invalid name / fake successful creation.
    assert gitflow.github_create_repo(sample_project, "new-repo", token="")["needs_token"] is True
    assert gitflow.github_create_repo(sample_project, "bad name!", token="tok")["ok"] is False
    captured: dict[str, Any] = {}

    def fake_post(url: str, token: str, payload: dict[str, Any]):
        captured.update({"url": url, "token": token, "payload": payload})
        return 201, {"full_name": "acme/new-repo", "html_url": "https://github.com/acme/new-repo", "clone_url": "https://github.com/acme/new-repo.git", "private": True}

    created = gitflow.github_create_repo(sample_project, "new-repo", token="tok_secret", private=True, http_post=fake_post)
    assert created["ok"] is True and created["created"] is True and created["remote_set"] is True and created["repo"]["full_name"] == "acme/new-repo"
    assert captured["url"] == "https://api.github.com/user/repos" and captured["payload"]["name"] == "new-repo" and captured["payload"]["private"] is True and captured["payload"]["auto_init"] is False
    assert "tok_secret" not in str(created)
    assert subprocess.run(["git", "remote", "get-url", "origin"], cwd=sample_project, capture_output=True, text=True).stdout.strip() == "https://github.com/acme/new-repo.git"
    rejected = gitflow.github_create_repo(sample_project, "taken", token="tok", http_post=lambda url, token, payload: (422, {"message": "name already exists"}))
    assert rejected["ok"] is False and "already exists" in rejected["error"]
    # Route without a token must say a token is needed (never pretend success).
    monkeypatch.setattr(client.app.state.store, "resolve_env", lambda *a, **k: {})
    monkeypatch.setattr(client.app.state.store, "list_integrations", lambda *a, **k: [])
    route_no_token = client.post(f"/api/projects/{pid}/gitflow/github/create", json={"name": "another-repo"}).json()
    assert route_no_token["ok"] is False and route_no_token.get("needs_token") is True

    # Assistant: connect plan (no side effects), create-repo plan, commit ALL dirty files, free-form answer.
    plan_connect = client.post(f"/api/projects/{pid}/gitflow/assistant", json={"text": "پروژه رو به https://github.com/acme/other وصل کن"}).json()
    assert plan_connect["intent"] == "connect_github_plan" and plan_connect["executed"] is False
    assert plan_connect["plan"][0]["endpoint"] == "/api/projects/{id}/gitflow/remote"
    assert plan_connect["plan"][0]["payload"]["url"] == "https://github.com/acme/other.git"
    assert subprocess.run(["git", "remote", "get-url", "origin"], cwd=sample_project, capture_output=True, text=True).stdout.strip() == "https://github.com/acme/new-repo.git"

    plan_create = client.post(f"/api/projects/{pid}/gitflow/assistant", json={"text": "یک مخزن جدید به نام my-app بساز"}).json()
    assert plan_create["intent"] == "create_github_repo_plan" and plan_create["executed"] is False
    kinds = [step["kind"] for step in plan_create["plan"]]
    assert "create_github_repo" in kinds and "push" in kinds
    create_step = next(step for step in plan_create["plan"] if step["kind"] == "create_github_repo")
    assert create_step["payload"]["name"] == "my-app" and create_step["requires_confirm"] is True

    help_connect = client.post(f"/api/projects/{pid}/gitflow/assistant", json={"text": "می‌خوام به github وصل کنم"}).json()
    assert help_connect["intent"] in {"remote_status", "connect_github_help"} and help_connect["ok"] is True

    # Dirty: modified tracked file + untracked nested file → ONE commit with ALL files.
    (sample_project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b + 7\n", encoding="utf-8")
    (sample_project / "docs").mkdir(exist_ok=True)
    (sample_project / "docs" / "notes.md").write_text("# Notes\n", encoding="utf-8")
    commit_plan = client.post(f"/api/projects/{pid}/gitflow/assistant", json={"text": "همه رو کامیت کن"}).json()
    assert commit_plan["intent"] == "commit_all_plan" and commit_plan["executed"] is False
    assert commit_plan["result"]["files"] >= 2 and commit_plan["plan"][0]["kind"] == "commit_all"
    message = commit_plan["plan"][0]["payload"]["message"]
    preview = client.post(f"/api/projects/{pid}/gitflow/commit", json={"message": message, "confirm": False}).json()
    assert preview["ok"] is False and preview.get("requires_confirmation") is True and preview["preview"]["all_files"] is True and preview["preview"]["files"] >= 2
    assert subprocess.run(["git", "status", "--porcelain"], cwd=sample_project, capture_output=True, text=True).stdout.strip(), "preview must not commit anything"
    committed = client.post(f"/api/projects/{pid}/gitflow/commit", json={"message": message, "confirm": True}).json()
    assert committed["ok"] is True and committed["committed"]["sha"]
    status_after = subprocess.run(["git", "status", "--porcelain"], cwd=sample_project, capture_output=True, text=True).stdout.strip()
    assert status_after == "", f"all files must be committed, still dirty: {status_after}"
    files_in_commit = subprocess.run(["git", "show", "--pretty=format:", "--name-only", "HEAD"], cwd=sample_project, capture_output=True, text=True).stdout
    assert "calc.py" in files_in_commit and "docs/notes.md" in files_in_commit
    clean_plan = client.post(f"/api/projects/{pid}/gitflow/assistant", json={"text": "همه رو کامیت کن"}).json()
    assert clean_plan["intent"] == "commit_all_no_changes" and clean_plan["executed"] is True

    # Arbitrary question → free-form answer from live repo state + auxiliary model elaboration when a provider exists.
    free = client.post(f"/api/projects/{pid}/gitflow/assistant", json={"text": "برای کار تیمی چه قانونی پیشنهاد می‌کنی؟"}).json()
    assert free["ok"] is True and free["intent"] == "freeform_question" and free["needs_llm"] is True and free["simple_answer"]
    store = client.app.state.store
    monkeypatch.setattr(store, "list_providers", lambda: [{"id": "prov-test", "kind": "openai-compatible", "models": ["demo-model"], "config": {"default_model": "demo-model"}}])
    monkeypatch.setattr(store, "_call_auxiliary_model", lambda **kwargs: {"ok": True, "text": "پاسخ آزاد مدل آزمایشی دربارهٔ کار تیمی."})
    elaborated = client.post(f"/api/projects/{pid}/gitflow/assistant", json={"text": "برای کار تیمی چه قانونی پیشنهاد می‌کنی؟"}).json()
    assert elaborated["llm_used"] is True and elaborated["simple_answer"] == "پاسخ آزاد مدل آزمایشی دربارهٔ کار تیمی."


# --------------------------------------------------------------------------- settings language + voice status
def test_ui_language_setting_persists_and_validates(client) -> None:
    initial = client.get("/api/settings").json()
    assert initial["ui_language"] == ""
    saved = client.patch("/api/settings", json={"ui_language": "en"}).json()
    assert saved["ui_language"] == "en" and client.get("/api/settings").json()["ui_language"] == "en"
    for code in ("fa", "ar", "tr", "ru", "hi", "en"):
        assert client.patch("/api/settings", json={"ui_language": code}).json()["ui_language"] == code
    bad = client.patch("/api/settings", json={"ui_language": "de"})
    assert bad.status_code == 400 and "ui_language" in bad.json()["error"]
    assert client.get("/api/settings").json()["ui_language"] == "en"


def test_voice_status_prefers_bundled_small_and_exposes_strong_download_fields(client) -> None:
    status = client.get("/api/voice/status").json()
    stt = status["stt"]
    whisper = stt["whisper"]
    assert whisper["bundled"] is True and {"base", "small"} <= set(whisper["bundled_models"])
    if "small" in whisper["bundled_models"]:
        assert whisper["model"] == "small" and stt["engine"] == "faster-whisper-small" and whisper["quality"] == "high"
    strong = whisper["strong_model"]
    assert strong["name"] == "large-v3-turbo"
    assert {"available", "downloading", "done", "bytes", "total", "progress", "error"} <= set(strong)
    assert 0 <= int(strong["progress"]) <= 100
    assert "large-v3-turbo" in whisper["note"]
