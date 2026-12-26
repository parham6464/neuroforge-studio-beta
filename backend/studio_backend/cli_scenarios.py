"""Scripted end-to-end scenarios for the Studio CLI.

Every scenario drives the real backend (same routes, planner, executor, runs and events as the desktop app)
inside an isolated data directory and a small test project. Model answers come from a local OpenAI-compatible
stub, so the model-driven paths are deterministic and need no external account.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .cli import ServerHandle, StudioClient

PLANNER_MARKER = "KAREN_TURN_PLANNER"
DEFAULT_PLAN = {"mode": "answer", "reply": "پاسخ آزمایشی مدل."}


class StubModelServer:
    """A local OpenAI-compatible endpoint that answers from rules and records every call."""

    def __init__(self, rules: list[tuple[str, dict[str, Any] | str]] | None = None, *, default_plan: dict[str, Any] | None = None, model: str = "stub-model") -> None:
        self.rules: list[tuple[str, dict[str, Any] | str]] = list(rules or [])
        self.default_plan = default_plan or dict(DEFAULT_PLAN)
        self.model = model
        self.calls: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        assert self._server is not None
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}/v1"

    def add_rule(self, pattern: str, plan: dict[str, Any] | str) -> None:
        """The most recently added rule wins, so a test can refine what the model answers next."""
        self.rules.insert(0, (pattern, plan))

    def clear_rules(self) -> None:
        self.rules.clear()

    def calls_of(self, kind: str) -> list[dict[str, Any]]:
        with self._lock:
            return [call for call in self.calls if call["kind"] == kind]

    # ------------------------------------------------------------------ server
    def start(self) -> StubModelServer:
        stub = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args: Any) -> None:  # keep the CLI output clean
                return

            def _send(self, payload: dict[str, Any], status: int = 200) -> None:
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:  # noqa: N802 - http.server API
                if self.path.rstrip("/").endswith("/models"):
                    self._send({"object": "list", "data": [{"id": stub.model, "object": "model", "owned_by": "stub"}]})
                    return
                self._send({"error": "not found"}, status=404)

            def do_POST(self) -> None:  # noqa: N802 - http.server API
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    body = json.loads(raw.decode("utf-8", "replace"))
                except json.JSONDecodeError:
                    body = {}
                messages = body.get("messages") if isinstance(body.get("messages"), list) else []
                system = next((str(item.get("content") or "") for item in messages if item.get("role") == "system"), "")
                user = next((str(item.get("content") or "") for item in reversed(messages) if item.get("role") == "user"), "")
                kind = stub.classify(system, user)
                with stub._lock:
                    stub.calls.append({"kind": kind, "system": system, "user": user, "model": str(body.get("model") or "")})
                text = stub.reply_for(kind, system, user)
                self._send({
                    "id": "stub-completion",
                    "object": "chat.completion",
                    "model": str(body.get("model") or stub.model),
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 32, "completion_tokens": 16, "total_tokens": 48},
                })

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, name="studio-stub-model", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)
        self._server = None
        self._thread = None

    # ------------------------------------------------------------------ replies
    @staticmethod
    def classify(system: str, user: str = "") -> str:
        text = f"{system}\n{user}"
        if PLANNER_MARKER in system:
            return "planner"
        if "[Team delegation" in text or "[واگذاری کار تیمی" in text:
            return "worker"
        if "[Team synthesis" in text or "[جمع‌بندی تیم" in text:
            return "lead"
        if "You are the Prompt Enhancer" in system:
            return "enhancer"
        return "main"

    def reply_for(self, kind: str, system: str, user: str) -> str:
        if kind == "planner":
            message = user.split("User message:")[-1].strip()
            for pattern, plan in self.rules:
                if re.search(pattern, message, re.IGNORECASE | re.DOTALL):
                    return plan if isinstance(plan, str) else json.dumps(plan, ensure_ascii=False)
            return json.dumps(self.default_plan, ensure_ascii=False)
        if kind == "worker":
            return "RESULT: بخش من انجام شد\nFILES: none\nCHECKS: none\nBLOCKER: none"
        if kind == "lead":
            return "جمع‌بندی تیم: همهٔ بخش‌های واگذارشده تحویل شد و بررسی شد."
        if kind in {"enhancer", "consultant"}:
            return "{}"
        return "پاسخ آزمایشی مدل."


class ScenarioContext:
    def __init__(self, client: StudioClient, stub: StubModelServer, project: dict[str, Any], project_dir: Path, emit: Callable[[str], None] | None = None, *, provider_id: str = "", drive_root: Path | None = None, base: Path | None = None) -> None:
        self.client = client
        self.stub = stub
        self.project = project
        self.project_dir = project_dir
        self.provider_id = provider_id
        self.drive_root = drive_root or project_dir.parent
        self.base = base or project_dir.parent
        self.checks: list[dict[str, Any]] = []
        self._emit = emit or (lambda _line: None)

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.checks.append({"name": name, "ok": bool(ok), "detail": str(detail)[:400]})
        self._emit(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" · {str(detail)[:200]}" if detail and not ok else ""))
        return bool(ok)

    def wait_run(self, room_id: str, message_id: str, wait: float = 60.0) -> dict[str, Any] | None:
        deadline = time.time() + wait
        run: dict[str, Any] | None = None
        while time.time() < deadline:
            runs = self.client.request("GET", "/api/runs", params={"room_id": room_id, "limit": 40})
            run = next((item for item in runs if item.get("trigger_message_id") == message_id), None)
            if run and str(run.get("status")) in {"completed", "failed", "cancelled", "waiting_input"}:
                return run
            time.sleep(0.3)
        return run

    def chat(self, room_id: str, text: str, *, wait: float = 60.0, recipient: str = "") -> dict[str, Any]:
        payload: dict[str, Any] = {"content": text}
        if recipient:
            payload["recipient_id"] = recipient
        sent = self.client.request("POST", f"/api/rooms/{room_id}/messages", payload)
        run = self.wait_run(room_id, sent["id"], wait)
        messages = self.client.request("GET", f"/api/rooms/{room_id}/messages", params={"limit": 200})
        ids = [item["id"] for item in messages]
        new_messages = messages[ids.index(sent["id"]) + 1:] if sent["id"] in ids else []
        interactions = self.client.request("GET", "/api/interactions", params={"room_id": room_id, "status": "waiting", "limit": 20})
        return {
            "sent": sent,
            "run": run,
            "turn_plan": ((run or {}).get("meta") or {}).get("karen_turn_plan"),
            "messages": new_messages,
            "interactions": interactions,
        }

    def actions_in(self, report: dict[str, Any]) -> list[str]:
        names: list[str] = []
        for item in report.get("messages") or []:
            evidence = ((item.get("artifact") or {}).get("evidence") or {})
            for action in evidence.get("actions") or []:
                names.append(str(action.get("action") or ""))
        return names

    def team_dispatches(self, report: dict[str, Any]) -> list[dict[str, Any]]:
        return [item for item in report.get("messages") or [] if (item.get("artifact") or {}).get("action") == "team-dispatch"]


# ---------------------------------------------------------------------- scenarios
def scenario_core(ctx: ScenarioContext) -> None:
    health = ctx.client.request("GET", "/api/health")
    ctx.check("health_ok", health.get("status") == "ok", json.dumps(health, ensure_ascii=False)[:200])

    projects = ctx.client.request("GET", "/api/projects")
    ctx.check("project_created", any(item["id"] == ctx.project["id"] for item in projects), json.dumps(projects, ensure_ascii=False)[:200])

    room = ctx.client.request("POST", f"/api/projects/{ctx.project['id']}/rooms", {"name": "Team", "kind": "team", "category": "General", "agent_ids": ["agt_karen"]})
    rooms = ctx.client.request("GET", f"/api/projects/{ctx.project['id']}/rooms")
    ctx.check("room_created", any(item["id"] == room["id"] for item in rooms), room["id"])

    report = ctx.chat(room["id"], "سلام")
    agent_messages = [item for item in report["messages"] if item.get("sender_type") == "agent"]
    ctx.check("message_roundtrip", bool(agent_messages) and (report.get("run") or {}).get("status") == "completed", json.dumps({"run": (report.get("run") or {}).get("status"), "messages": len(report["messages"])}, ensure_ascii=False))

    terminal = ctx.client.ws_terminal(ctx.project["id"], ["echo hello", "pwd", "ls"], timeout=30)
    output = "\n".join(terminal["output"])
    ctx.check("terminal_echo", "hello" in output and str(ctx.project_dir) in output and "index.html" in output, output[:300])

    files = ctx.client.request("GET", f"/api/projects/{ctx.project['id']}/files")
    names = {Path(item["path"]).name for item in files.get("files") or []}
    ctx.check("files_listed", {"index.html", "app.py", "README.md"} <= names, sorted(names))

    memory = ctx.client.request("POST", f"/api/projects/{ctx.project['id']}/memory", {"title": "CLI note", "content": "remember this", "kind": "note"})
    memories = ctx.client.request("GET", f"/api/projects/{ctx.project['id']}/memory")
    ctx.check("memory_saved", any(item["id"] == memory["id"] for item in memories), memory["id"])

    task = ctx.client.request("POST", f"/api/projects/{ctx.project['id']}/tasks", {"title": "Ship the CLI", "status": "backlog", "priority": "normal"})
    updated = ctx.client.request("PATCH", f"/api/tasks/{task['id']}", {"status": "in_progress"})
    ctx.check("task_board_roundtrip", updated.get("status") == "in_progress", json.dumps(updated, ensure_ascii=False)[:200])

    collected: list[dict[str, Any]] = []
    worker = threading.Thread(target=lambda: collected.extend(ctx.client.ws_events(6)), daemon=True)
    worker.start()
    time.sleep(0.5)
    ctx.client.request("POST", f"/api/rooms/{room['id']}/messages", {"content": "یک پیام دیگر"})
    worker.join(timeout=10)
    ctx.check("events_stream", any(event.get("type") == "message.created" for event in collected), [event.get("type") for event in collected][:10])

    agents = ctx.client.request("GET", "/api/agents")
    karen = next((item for item in agents if item["id"] == "agt_karen"), {})
    runs = ctx.client.request("GET", "/api/runs", params={"room_id": room["id"], "limit": 20})
    ctx.check("status_truth", karen.get("status") == "idle" and all(str(item.get("status")) not in {"running", "queued"} for item in runs), json.dumps({"karen": karen.get("status"), "runs": [item.get("status") for item in runs]}, ensure_ascii=False))

    ctx.client.request("PATCH", "/api/settings", {"memory_mode": False})
    settings = ctx.client.request("GET", "/api/settings")
    ctx.client.request("PATCH", "/api/settings", {"memory_mode": True})
    ctx.check("settings_roundtrip", settings.get("memory_mode") is False, json.dumps(settings, ensure_ascii=False)[:200])


def _room(ctx: ScenarioContext, name: str) -> dict[str, Any]:
    return ctx.client.request("POST", f"/api/projects/{ctx.project['id']}/rooms", {"name": name, "kind": "team", "category": "General", "agent_ids": ["agt_karen"]})


def scenario_management(ctx: ScenarioContext) -> None:
    """The model decides; a rename is a direct action and a location is never a project name."""
    ctx.stub.clear_rules()
    room = _room(ctx, "Management")
    ctx.stub.add_rule(r"تغییرش بده", {"mode": "actions", "reply": "نام پروژه عوض شد.", "actions": [{"action": "project.update", "args": {"project_id": ctx.project["id"], "name": "renamed-by-model"}, "title": "rename"}]})
    report = ctx.chat(room["id"], "خب الان تغییرش بده تو قسمت پروژه ها")
    renamed = ctx.client.request("GET", f"/api/projects/{ctx.project['id']}")
    ctx.check("model_rename_changes_the_project", renamed["name"] == "renamed-by-model", renamed["name"])
    ctx.check("model_rename_has_no_team_dispatch", ctx.team_dispatches(report) == [], "a rename must not start a team run")
    ctx.check("model_rename_is_recorded_in_run_meta", (report.get("turn_plan") or {}).get("mode") == "actions", json.dumps(report.get("turn_plan"), ensure_ascii=False)[:200])
    ctx.check("model_rename_used_the_planner", bool(ctx.stub.calls_of("planner")))

    ctx.stub.add_rule(r"پروژه بساز", {"mode": "actions", "actions": [{"action": "project.create", "args": {"name": "scenario-landing", "drive_root": "D:\\"}, "title": "create"}]})
    direct = ctx.client.request("POST", "/api/agents/agt_karen/room", {"project_id": ctx.project["id"]})
    ctx.chat(direct["id"], "یه پروژه بساز تو درایو D اسمش scenario-landing")
    created = [item for item in ctx.client.request("GET", "/api/projects") if item["name"] == "scenario-landing"]
    ctx.check("model_create_uses_name_and_drive", len(created) == 1 and Path(created[0]["path"]).parent == ctx.drive_root.resolve(), json.dumps(created, ensure_ascii=False)[:300])

    ctx.stub.add_rule(r"تو درایو D", {"mode": "actions", "actions": [{"action": "project.create", "args": {"name": "تو درایو D"}, "title": "create"}]})
    report = ctx.chat(direct["id"], "یه پروژه بساز تو درایو D")
    names = [item["name"] for item in ctx.client.request("GET", "/api/projects")]
    ctx.check("location_is_never_a_project_name", "تو درایو D" not in names, names)
    ctx.check("location_asks_for_the_real_name", any("اسم" in str(item.get("prompt") or "") for item in report["interactions"]), json.dumps(report["interactions"], ensure_ascii=False)[:300])

    ctx.stub.add_rule(r"پروژهٔ ممنوع", {"mode": "actions", "actions": [{"action": "project.create", "args": {"name": "blocked-room-project"}, "title": "create"}]})
    report = ctx.chat(room["id"], "یه پروژهٔ ممنوع برای این اتاق بساز")
    names = [item["name"] for item in ctx.client.request("GET", "/api/projects")]
    ctx.check("project_create_blocked_in_project_room", "blocked-room-project" not in names and any("چت شخصی" in str(item.get("content") or "") for item in report["messages"]), names)

    ctx.stub.add_rule(r"چرا بین بقیه پخش", {"mode": "answer", "reply": "حق با شماست؛ تغییر نام یک کار مستقیم است و نباید بین ایجنت‌ها پخش شود."})
    report = ctx.chat(room["id"], "اسم پروژه رو گفتم تغییر بده چرا بین بقیه پخش میکنی کار 2 ثانیست")
    ctx.check("complaint_is_answered_not_dispatched", ctx.team_dispatches(report) == [] and any("حق با شماست" in str(item.get("content") or "") for item in report["messages"]), "no direct answer")


def scenario_team(ctx: ScenarioContext) -> None:
    """A team runs only when the model asks for one, with exactly the agents it chose."""
    ctx.stub.clear_rules()
    agents = [
        ctx.client.request("POST", "/api/agents", {"name": name, "role": role, "provider_id": ctx.provider_id, "engine": "openai-compatible", "model": ctx.stub.model, "config": {"instruction": role}})
        for name, role in (("طراح رابط", "UI/UX Designer"), ("توسعه‌دهنده بک‌اند", "Backend Developer"), ("مهندس تست", "QA Engineer"))
    ]
    room = ctx.client.request("POST", f"/api/projects/{ctx.project['id']}/rooms", {"name": "Team work", "kind": "team", "category": "General", "agent_ids": ["agt_karen", *[item["id"] for item in agents]]})
    ctx.stub.add_rule(r"با تیم", {"mode": "team", "team": {"agents": ["طراح رابط", "توسعه‌دهنده بک‌اند"], "brief": "یک صفحهٔ فرود بسازید"}, "project_id": ctx.project["id"]})

    report = ctx.chat(room["id"], "یه صفحهٔ فرود بساز با تیم", wait=90)

    dispatches = ctx.team_dispatches(report)
    names = {item["agent_name"] for item in dispatches[0]["artifact"]["evidence"]["assignments"]} if dispatches else set()
    ctx.check("team_uses_only_the_chosen_agents", names == {"طراح رابط", "توسعه‌دهنده بک‌اند"}, sorted(names))
    ctx.check("team_workers_ran", len(ctx.stub.calls_of("worker")) == 2, len(ctx.stub.calls_of("worker")))
    ctx.check("lead_synthesized", bool(ctx.stub.calls_of("lead")))
    ctx.check("team_run_is_recorded", bool(((report.get("run") or {}).get("meta") or {}).get("team_orchestration", {}).get("assignments")))


def scenario_direct(ctx: ScenarioContext) -> None:
    """Personal chats are global: one per agent, outside every project."""
    second_dir = ctx.base / "second-project"
    second_dir.mkdir(parents=True, exist_ok=True)
    (second_dir / "main.py").write_text("print('x')\n", encoding="utf-8")
    second = ctx.client.request("POST", "/api/projects", {"name": "Second", "path": str(second_dir)})

    first_room = ctx.client.request("POST", "/api/agents/agt_karen/room", {"project_id": ctx.project["id"]})
    second_room = ctx.client.request("POST", "/api/agents/agt_karen/room", {"project_id": second["id"]})
    ctx.check("personal_chat_is_one_global_room", first_room["id"] == second_room["id"], f"{first_room['id']} vs {second_room['id']}")
    ctx.check("personal_chat_is_not_under_a_project", first_room["project_id"] not in {ctx.project["id"], second["id"]}, first_room["project_id"])
    ctx.check("direct_rooms_endpoint_lists_it", any(item["id"] == first_room["id"] for item in ctx.client.request("GET", "/api/direct-rooms")))

    project_ids = {item["id"] for item in ctx.client.request("GET", "/api/projects")}
    ctx.check("system_project_is_hidden", first_room["project_id"] not in project_ids, sorted(project_ids))
    ctx.check("no_direct_room_under_projects", all(room["category"] != "Direct" for project_id in project_ids for room in ctx.client.request("GET", f"/api/projects/{project_id}/rooms")))

    helper = ctx.client.request("POST", "/api/agents", {"name": "Helper", "role": "Reviewer", "provider_id": ctx.provider_id, "engine": "openai-compatible", "model": ctx.stub.model})
    helper_room = ctx.client.request("POST", f"/api/agents/{helper['id']}/room", {})
    sent = ctx.client.request("POST", f"/api/agents/{helper['id']}/message", {"content": "سلام", "project_id": ctx.project["id"]})
    ctx.check("agent_message_uses_the_personal_chat", sent["room"]["id"] == helper_room["id"], sent["room"]["id"])
    ctx.check("one_personal_chat_per_agent", len({item["id"] for item in ctx.client.request("GET", "/api/direct-rooms")}) == 2)


def scenario_planner_fallback(ctx: ScenarioContext) -> None:
    """When the model does not answer with a usable decision, the deterministic planner takes over."""
    ctx.stub.clear_rules()
    ctx.stub.add_rule(r".*", "I am not JSON at all")
    room = ctx.client.request("POST", "/api/agents/agt_karen/room", {"project_id": ctx.project["id"]})

    report = ctx.chat(room["id"], "یه پروژه بساز به اسم FallbackDemo")
    names = [item["name"] for item in ctx.client.request("GET", "/api/projects")]
    ctx.check("invalid_model_reply_falls_back", "FallbackDemo" in names, names)
    ctx.check("fallback_has_no_turn_plan", report.get("turn_plan") is None, json.dumps(report.get("turn_plan"), ensure_ascii=False)[:200])

    report = ctx.chat(room["id"], "اسم پروژه FallbackDemo رو بذار fallback-renamed")
    names = [item["name"] for item in ctx.client.request("GET", "/api/projects")]
    ctx.check("deterministic_rename_works", "fallback-renamed" in names and "FallbackDemo" not in names, names)
    ctx.check("deterministic_rename_has_no_team", ctx.team_dispatches(report) == [])


def scenario_safety(ctx: ScenarioContext) -> None:
    """App-side guards do not depend on the model: unknown actions, path escapes and destructive actions."""
    ctx.stub.clear_rules()
    room = _room(ctx, "Safety")
    # 1) An action outside the app catalog is never executed, whatever the model proposes.
    ctx.stub.add_rule(r"بیرون از پروژه", {"mode": "actions", "actions": [{"action": "file.write", "args": {"project_id": ctx.project["id"], "path": "../outside.txt", "content": "nope"}, "title": "write"}]})
    report = ctx.chat(room["id"], "یه فایل بیرون از پروژه بساز")
    texts = [str(item.get("content") or "") for item in report["messages"]]
    ctx.check("unknown_action_is_not_executed", not (ctx.project_dir.parent / "outside.txt").exists(), "outside.txt was written")
    ctx.check("unknown_action_is_not_reported_as_done", not any("نوشته شد" in text or "ساخته شد" in text for text in texts), [text[:80] for text in texts])

    # 2) A real path escape through the deterministic tool path is refused with an honest message.
    ctx.stub.clear_rules()
    ctx.stub.add_rule(r".*", "I am not JSON at all")
    report = ctx.chat(room["id"], "یه فایل بساز تو مسیر ../outside.txt")
    ctx.check("path_escape_is_blocked", not (ctx.project_dir.parent / "outside.txt").exists(), "outside.txt was written")
    ctx.check("path_escape_is_reported", any("خارج" in str(item.get("content") or "") for item in report["messages"]), [str(item.get("content"))[:80] for item in report["messages"]])

    # 3) A destructive action pauses for the user's approval card.
    ctx.stub.clear_rules()
    ctx.stub.add_rule(r"حذف کن", {"mode": "actions", "actions": [{"action": "project.delete", "args": {"project_id": ctx.project["id"]}, "title": "delete"}]})
    report = ctx.chat(room["id"], "پروژه رو حذف کن")
    approvals = [item for item in report["interactions"] if item.get("kind") == "approval"]
    ctx.check("destructive_action_asks_for_approval", bool(approvals) and (report.get("run") or {}).get("status") == "waiting_input", json.dumps(report["interactions"], ensure_ascii=False)[:300])
    if approvals:
        ctx.client.request("POST", f"/api/interactions/{approvals[0]['id']}/respond", {"decision": "deny"})
        ctx.check("denied_delete_keeps_the_project", any(item["id"] == ctx.project["id"] for item in ctx.client.request("GET", "/api/projects")))


SCENARIOS: dict[str, Callable[[ScenarioContext], None]] = {
    "core": scenario_core,
    "management": scenario_management,
    "team": scenario_team,
    "direct": scenario_direct,
    "planner_fallback": scenario_planner_fallback,
    "safety": scenario_safety,
}


def _write_test_project(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "index.html").write_text("<!doctype html>\n<html><body><h1>CLI test project</h1></body></html>\n", encoding="utf-8")
    (root / "app.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8")
    (root / "README.md").write_text("# CLI test project\n\nA tiny project used by `studio scenario`.\n", encoding="utf-8")


def run_scenarios(names: list[str] | None = None, *, work_dir: str | Path | None = None, keep: bool = False, emit: Callable[[str], None] | None = None) -> dict[str, Any]:
    selected = [name for name in (names or list(SCENARIOS)) if name in SCENARIOS]
    unknown = [name for name in (names or []) if name not in SCENARIOS]
    base = Path(work_dir) if work_dir else Path(tempfile.gettempdir()) / "opencode" / f"studio-scenarios-{time.strftime('%Y%m%d-%H%M%S')}"
    base.mkdir(parents=True, exist_ok=True)
    data_dir = base / "data"
    project_dir = base / "test-project"
    drive_root = base / "drive-d"
    workspace = base / "workspace"
    # A scenario run always starts from a clean state: a reused work dir would inherit the previous run's
    # projects, rooms, agents and personal chats and make the checks meaningless.
    for folder in (data_dir, project_dir, drive_root, workspace):
        shutil.rmtree(folder, ignore_errors=True)
    for folder in (drive_root, workspace):
        folder.mkdir(parents=True, exist_ok=True)
    _write_test_project(project_dir)

    previous_drive_roots = os.environ.get("STUDIO_DRIVE_ROOTS")
    os.environ["STUDIO_DRIVE_ROOTS"] = f"D={drive_root}"
    stub = StubModelServer().start()
    server = ServerHandle(data_dir)
    checks: list[dict[str, Any]] = []
    try:
        server.start()
        client = StudioClient(server.base_url, server.token)
        provider = client.request("POST", "/api/providers", {"name": "Stub model", "kind": "openai-compatible", "base_url": stub.base_url, "models": [stub.model], "config": {"key_optional": True, "default_model": stub.model}})
        client.request("POST", f"/api/providers/{provider['id']}/set-karen", {"model": stub.model})
        client.request("PATCH", "/api/settings", {"workspace_root": str(workspace)})
        project = client.request("POST", "/api/projects", {"name": "CLI Test", "path": str(project_dir), "description": "Small project for studio scenario"})
        ctx = ScenarioContext(client, stub, project, project_dir, emit, provider_id=str(provider.get("id") or ""), drive_root=drive_root, base=base)
        for name in unknown:
            ctx.check(f"scenario_{name}_exists", False, f"unknown scenario: {name}")
        for name in selected:
            try:
                SCENARIOS[name](ctx)
            except Exception as exc:  # noqa: BLE001 - a crashing scenario is a failed check, not a crashed run
                ctx.check(f"scenario_{name}_completed", False, f"{type(exc).__name__}: {exc}")
        checks = ctx.checks
    finally:
        server.stop()
        stub.stop()
        if previous_drive_roots is None:
            os.environ.pop("STUDIO_DRIVE_ROOTS", None)
        else:
            os.environ["STUDIO_DRIVE_ROOTS"] = previous_drive_roots

    report = {
        "ok": bool(checks) and all(item["ok"] for item in checks),
        "scenarios": selected,
        "checks": checks,
        "passed": sum(1 for item in checks if item["ok"]),
        "failed": [item["name"] for item in checks if not item["ok"]],
        "work_dir": str(base),
        "stub_calls": len(stub.calls),
    }
    (base / "scenario-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if emit is not None:
        emit(f"scenarios: {report['passed']}/{len(checks)} checks passed · report {base / 'scenario-report.json'}")
    if not keep and not work_dir:
        shutil.rmtree(base, ignore_errors=True)
    return report
