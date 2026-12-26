"""Regression tests for the live bug report: shared OpenCode service leakage, stopping runs for real,
and project creation restricted to Karen's personal chat."""

from __future__ import annotations

import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from studio_backend.adapters import cli_agents
from studio_backend.store import StudioStore


class _FakeOpenCodeServer:
    """Records the calls Studio makes to its own OpenCode server (active sessions / interrupt)."""

    def __init__(self, active: list[str] | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.active = list(active or [])
        self.password = "pw-test"

    def start(self) -> _FakeOpenCodeServer:
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args: Any) -> None:
                return

            def _send(self, payload: Any, status: int = 200) -> None:
                body = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:  # noqa: N802 - http.server API
                outer.calls.append({"method": "GET", "path": self.path, "auth": self.headers.get("Authorization", "")})
                if self.path == "/api/session/active":
                    self._send({"data": [{"id": sid} for sid in outer.active]})
                    return
                self._send({"error": "not found"}, status=404)

            def do_POST(self) -> None:  # noqa: N802 - http.server API
                length = int(self.headers.get("Content-Length") or 0)
                if length:
                    self.rfile.read(length)
                outer.calls.append({"method": "POST", "path": self.path, "auth": self.headers.get("Authorization", "")})
                if self.path.startswith("/api/session/") and self.path.endswith("/interrupt"):
                    self._send({"interrupted": True})
                    return
                self._send({"error": "not found"}, status=404)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        host, port = self._server.server_address[:2]
        self.url = f"http://{host}:{port}"
        return self

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()


def test_usage_summary_never_spawns_opencode_stats(store: StudioStore, monkeypatch: pytest.MonkeyPatch) -> None:
    store.create_provider({"name": "OpenCode CLI", "kind": "opencode", "models": ["opencode-go/deepseek-v4.1-flash"], "config": {"default_model": "opencode-go/deepseek-v4.1-flash"}})
    calls: list[Any] = []

    def fake_run(*args: Any, **kwargs: Any) -> Any:
        calls.append((args, kwargs))
        raise AssertionError("usage_summary must not spawn any process")

    monkeypatch.setattr("studio_backend.store.subprocess.run", fake_run)
    usage = store.usage_summary()
    assert usage["subscription"] is None
    assert calls == [], "the usage widget must never call the opencode CLI (it could wake the shared background service)"


def test_project_create_is_blocked_in_project_rooms_and_allowed_in_karen_personal_chat(store: StudioStore, sample_project: Path, tmp_path: Path) -> None:
    project = store.create_project({"name": "Website", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "startup", "kind": "team", "category": "General", "agent_ids": ["agt_karen", "agt_core"]})
    action = {"action": "project.create", "args": {"name": "Sneaky Project", "path": str(tmp_path / "sneaky")}}
    blocked = store._execute_karen_action(action, room=store.get_room(room["id"]), project=project, run_id=None, task_id=None, advisory=None, original_message="یه پروژه بساز به اسم Sneaky Project")
    assert blocked["ok"] is True and "چت شخصی" in blocked["text"]
    assert all(item["name"] != "Sneaky Project" for item in store.list_projects())
    assert not (tmp_path / "sneaky").exists(), "a project room must not create folders or projects"

    direct = store.ensure_direct_room("agt_karen", project["id"])
    made = store._execute_karen_action(
        {"action": "project.create", "args": {"name": "Real Project", "path": str(tmp_path / "real-project")}},
        room=direct,
        project=store.get_project(direct["project_id"]),
        run_id=None,
        task_id=None,
        advisory=None,
        original_message="یه پروژه بساز به اسم Real Project",
    )
    assert made["ok"] is True and made.get("project_id")
    assert any(item["name"] == "Real Project" for item in store.list_projects())


def test_turn_planner_blocks_project_create_in_project_rooms_and_knows_project_chats(store: StudioStore, sample_project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = store.create_project({"name": "Website", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "team-room", "kind": "team", "category": "General", "agent_ids": ["agt_karen", "agt_core"]})
    store.post_message(room["id"], {"content": "پروژهٔ سایت آماده شد و صفحهٔ اصلی ساخته شد", "sender_type": "agent", "sender_id": "agt_core", "sender_name": "هسته", "dispatch": False, "requires_response": False})
    direct = store.ensure_direct_room("agt_karen", project["id"])

    monkeypatch.setenv("STUDIO_KAREN_AI_FIRST", "1")
    monkeypatch.setattr(store, "_karen_brain", lambda agent: ({"id": "prov_stub", "name": "Stub", "kind": "openai-compatible"}, "stub-model", ""))
    answer = json.dumps({"mode": "actions", "actions": [{"action": "project.create", "args": {"name": "Sneaky", "drive_root": "D:\\"}}], "reply": ""})
    monkeypatch.setattr(store, "_call_auxiliary_model", lambda **kwargs: {"ok": True, "text": answer, "latency_ms": 5})

    plan_in_room = store._karen_turn_plan(store.get_room(room["id"]), project, {"content": "یه پروژه بساز به اسم Sneaky", "id": "m1"})
    assert plan_in_room is not None
    assert plan_in_room["mode"] == "answer" and plan_in_room["actions"] == [] and "چت شخصی" in plan_in_room["reply"]

    plan_in_personal = store._karen_turn_plan(store.get_room(direct["id"]), store.get_project(direct["project_id"]), {"content": "یه پروژه بساز به اسم Sneaky", "id": "m2"})
    assert plan_in_personal is not None and plan_in_personal["mode"] == "actions"
    assert [item["action"] for item in plan_in_personal["actions"]] == ["project.create"]

    state_room = store._karen_turn_state(store.get_room(room["id"]), project, {"id": "m1"})
    assert state_room["can_create_project"] is False
    state_direct = store._karen_turn_state(store.get_room(direct["id"]), store.get_project(direct["project_id"]), {"id": "m2"})
    assert state_direct["can_create_project"] is True
    assert any("پروژهٔ سایت آماده شد" in message["content"] for chat in state_direct["project_chats"] for message in chat["messages"]), "Karen's personal chat must know what was said in project rooms"


def test_interrupt_and_active_sessions_use_the_studio_opencode_server() -> None:
    server = _FakeOpenCodeServer(active=["ses_live"]).start()
    try:
        endpoint = {"url": server.url, "password": server.password}
        assert cli_agents.active_opencode_sessions(endpoint) == ["ses_live"]
        assert cli_agents.interrupt_opencode_session(endpoint, "ses_live") is True
        expected_auth = "Basic " + base64.b64encode(f"opencode:{server.password}".encode()).decode()
        assert any(call["method"] == "POST" and call["path"] == "/api/session/ses_live/interrupt" and call["auth"] == expected_auth for call in server.calls)
    finally:
        server.stop()


def test_respond_interrupts_the_opencode_session_when_cancelled(monkeypatch: pytest.MonkeyPatch) -> None:
    server = _FakeOpenCodeServer().start()
    try:
        warm = {"url": server.url, "password": server.password}
        monkeypatch.setattr(cli_agents, "_warm_server_allowed", lambda: True)
        monkeypatch.setattr(cli_agents, "ensure_opencode_server", lambda *args, **kwargs: warm)
        monkeypatch.setattr(cli_agents, "build_invocation", lambda *args, **kwargs: ["opencode", "run"])
        monkeypatch.setattr(cli_agents, "detect", lambda provider: {"available": True, "executable": "opencode"})

        def fake_run(command: list[str], prompt: str, **kwargs: Any) -> dict[str, Any]:
            on_event = kwargs.get("on_event")
            if on_event is not None:
                on_event({"type": "step_start", "sessionID": "ses_cancelled"})
            return {"ok": False, "cancelled": True, "output": "", "error": "Cancelled by user", "duration_ms": 5}

        monkeypatch.setattr(cli_agents, "run_configured_command", fake_run)
        reply = cli_agents.respond(agent={"model": "stub-model", "config": {}}, provider={"kind": "opencode", "config": {}}, prompt="hello", project_path=None, progress=lambda event: None, cancel_event=threading.Event())
        assert reply.ok is False
        assert any(call["method"] == "POST" and call["path"] == "/api/session/ses_cancelled/interrupt" for call in server.calls), "cancelling must stop the session loop inside the server, not only the CLI client"
    finally:
        server.stop()


def test_shutdown_interrupts_every_active_session_of_the_warm_server(monkeypatch: pytest.MonkeyPatch) -> None:
    server = _FakeOpenCodeServer(active=["ses_a", "ses_b"]).start()
    try:
        monkeypatch.setattr(cli_agents, "_WARM_SERVER", {"url": server.url, "password": server.password, "proc": None, "log": None})
        cli_agents.reset_opencode_server()
        interrupted = {call["path"] for call in server.calls if call["method"] == "POST"}
        assert interrupted == {"/api/session/ses_a/interrupt", "/api/session/ses_b/interrupt"}
        assert cli_agents._WARM_SERVER is None
    finally:
        server.stop()


def test_store_shutdown_cancels_runs_and_stops_the_warm_server(store: StudioStore, monkeypatch: pytest.MonkeyPatch) -> None:
    cancelled: list[str] = []
    stopped: list[str] = []
    monkeypatch.setattr(store, "cancel_all_runs", lambda: cancelled.append("cancel") or {"ok": True, "cancelled": []})
    monkeypatch.setattr(cli_agents, "shutdown_opencode_server", lambda: stopped.append("shutdown"))
    store.shutdown_background_work()
    assert cancelled == ["cancel"] and stopped == ["shutdown"]
