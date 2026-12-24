from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from studio_backend.adapters import base as adapters_base
from studio_backend.adapters import cli_agents
from studio_backend.karen import parse_intent


def _stream(*events: dict) -> str:
    return "\n".join(json.dumps(event, ensure_ascii=False) for event in events)


def _event(event_type: str, part: dict, **extra) -> dict:
    return {"type": event_type, "timestamp": 1, "sessionID": "ses_test_stream", "part": part, **extra}


def test_opencode_invocation_enables_auto_approval(monkeypatch) -> None:
    monkeypatch.setattr(cli_agents, "resolve_executable", lambda _provider: "opencode")
    provider = {"id": "prov-opencode", "kind": "opencode", "config": {"default_model": "opencode-go/deepseek-v4.1-flash"}}
    command = cli_agents.build_invocation(provider)
    assert command[:5] == ["opencode", "--standalone", "run", "--format", "json"]
    assert "--auto" in command
    provider["config"]["auto_approve"] = False
    assert "--auto" not in cli_agents.build_invocation(provider)


def test_run_configured_command_does_not_truncate_json_stream_before_final_text() -> None:
    code = (
        "import json;"
        "print(json.dumps({'type':'step_start','sessionID':'ses_x','part':{'type':'step-start'}}));"
        "print(json.dumps({'type':'tool_use','sessionID':'ses_x','part':{'type':'tool','tool':'read','state':{'status':'completed','output':'A'*30000}}}));"
        "print(json.dumps({'type':'text','sessionID':'ses_x','part':{'type':'text','text':'پاسخ نهایی تمیز'}}));"
        "print(json.dumps({'type':'step_finish','sessionID':'ses_x','part':{'type':'step-finish'}}))"
    )
    result = adapters_base.run_configured_command([sys.executable, "-c", code], "test prompt", timeout=30)
    assert result["ok"] is True
    assert len(result["output"]) > 30000
    text, session_id, error = cli_agents._parse_output(result["output"])
    assert text == "پاسخ نهایی تمیز"
    assert session_id == "ses_x"
    assert error == ""


def test_opencode_stream_parser_returns_final_text_not_raw_json() -> None:
    raw = _stream(
        _event("step_start", {"type": "step-start"}),
        _event("tool_use", {"type": "tool", "tool": "shell", "state": {"status": "completed", "output": "B" * 50000}}),
        _event("text", {"type": "text", "text": "خط اول\nخط دوم"}),
        _event("step_finish", {"type": "step-finish"}),
    )
    text, session_id, error = cli_agents._parse_output(raw)
    assert text == "خط اول\nخط دوم"
    assert session_id == "ses_test_stream"
    assert error == ""
    assert cli_agents.sanitize_message_content(raw) == "خط اول\nخط دوم"


def test_opencode_stream_parser_joins_separate_text_parts_as_readable_paragraphs() -> None:
    raw = _stream(
        _event("step_start", {"type": "step-start"}),
        {"type": "text", "sessionID": "ses_multi", "part": {"id": "prt_1", "type": "text", "text": "پاراگراف اول"}},
        {"type": "text", "sessionID": "ses_multi", "part": {"id": "prt_1", "type": "text", "text": "پاراگراف اول کامل"}},
        {"type": "text", "sessionID": "ses_multi", "part": {"id": "prt_2", "type": "text", "text": "پاراگراف دوم"}},
        _event("step_finish", {"type": "step-finish"}),
    )
    info = cli_agents._extract_opencode_stream(raw)
    assert info["text"] == "پاراگراف اول کامل\n\nپاراگراف دوم"

    no_ids = _stream(
        {"type": "text", "sessionID": "ses_multi2", "part": {"type": "text", "text": "خط اول"}},
        {"type": "text", "sessionID": "ses_multi2", "part": {"type": "text", "text": "خط دوم"}},
    )
    assert cli_agents._extract_opencode_stream(no_ids)["text"] == "خط اول\n\nخط دوم"


def test_truncated_legacy_stream_is_sanitized_to_friendly_notice() -> None:
    raw = _stream(
        _event("step_start", {"type": "step-start"}),
        _event("tool_use", {"type": "tool", "tool": "shell", "state": {"status": "error", "error": "This non-interactive run cannot ask the user for permission"}}),
    ) + '\n{"type":"tool_use","timestamp":1,"sessionID":"ses_test_stream","part":{"type":"tool","state":{"output":"truncated'
    text, session_id, error = cli_agents._parse_output(raw)
    assert text == ""
    assert session_id == "ses_test_stream"
    assert "permission" in error
    cleaned = cli_agents.sanitize_message_content(raw)
    assert not cleaned.lstrip().startswith("{")
    assert "دوباره" in cleaned
    assert "permission" in cleaned
    # Markdown/code that merely starts with a brace is left untouched.
    plain = '{"hello": "world"} is a JSON example'
    assert cli_agents.sanitize_message_content(plain) == plain


def test_store_hides_legacy_raw_stream_from_chat_and_mobile_snapshot(store, sample_project: Path) -> None:
    project = store.create_project({"name": "Legacy Stream", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "Legacy chat", "kind": "personal", "agent_ids": ["agt_karen"]})
    raw = _stream(
        _event("step_start", {"type": "step-start"}),
        _event("tool_use", {"type": "tool", "tool": "shell", "state": {"status": "error", "error": "rejected in non-interactive run"}}),
        _event("step_finish", {"type": "step-finish"}),
    ) + '\n{"type":"tool_use","timestamp":2'
    message = store._insert_message(room["id"], sender_type="agent", sender_id="agt_karen", sender_name="Karen", recipient_id="all", kind="message", content=raw, artifact={"ok": True}, requires_response=False)
    listed = store.list_messages(room["id"])
    stored_message = next(item for item in listed if item["id"] == message["id"])
    assert not stored_message["content"].lstrip().startswith("{")
    assert "دوباره" in stored_message["content"] and "rejected in non-interactive run" in stored_message["content"]
    # Raw evidence remains in SQLite for future inspection; only the API projection is sanitized.
    row = store.db.query_one("SELECT content FROM messages WHERE id = ?", (message["id"],))
    assert row["content"] == raw
    snapshot = store.remote_snapshot("pair_test")
    room_snapshot = next(item for item in snapshot["rooms"] if item["id"] == room["id"])
    snapshot_message = next(item for item in room_snapshot["messages"] if item["id"] == message["id"])
    assert not snapshot_message["content"].lstrip().startswith("{")
    assert "دوباره" in snapshot_message["content"]


def test_attachment_context_gives_cli_agent_the_real_local_path(store, sample_project: Path) -> None:
    project = store.create_project({"name": "Bot Project", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "Direct: Karen", "kind": "personal", "agent_ids": ["agt_karen"]})
    attachment = store.save_upload(room["id"], "SOSBot.ex5", "application/octet-stream", b"MQL5-binary-placeholder")
    message = store._insert_message(room["id"], sender_type="user", sender_id=None, sender_name="You", recipient_id="agt_karen", kind="message", content="این ربات را بررسی کن", attachment_ids=[attachment["id"]], requires_response=False)
    loaded = next(item for item in store.list_messages(room["id"]) if item["id"] == message["id"])
    context = store._build_room_context(store._get_agent("agt_karen"), room, project, loaded)
    assert str(Path(attachment["path"])) in context["cli_prompt"]
    assert "SOSBot.ex5" in context["cli_prompt"]
    assert "local path" in context["cli_prompt"]


def test_remote_respond_interaction_stale_answer_is_graceful(store, sample_project: Path) -> None:
    from studio_backend.db import now

    project = store.create_project({"name": "Phone Sync", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "Direct: Karen", "kind": "personal", "agent_ids": ["agt_karen"]})
    interaction = store._create_interaction(run_id=None, room_id=room["id"], agent_id="agt_karen", kind="question", title="Project name?", prompt="اسم پروژه را چه بگذارم؟", action={"type": "clarify_resume", "original": "پروژه بساز"})
    store.db.execute("UPDATE interactions SET status = 'answered', response = 'QuantumBot', resolved_at = ? WHERE id = ?", (now(), interaction["id"]))
    result = store.remote_command("pair_test", "dev_test", {"action": "respond_interaction", "interaction_id": interaction["id"], "response": "دوباره"})
    assert result["accepted"] is False
    assert result["action"] == "respond_interaction"
    assert result["interaction"]["id"] == interaction["id"]
    assert result["interaction"]["status"] == "answered"
    assert result["reason"].startswith("already_")
    # The snapshot only carries genuinely waiting interactions, never resolved ones.
    assert all(item["status"] == "waiting" for item in store.remote_snapshot("pair_test")["interactions"])


class _ProviderServer:
    def __init__(self, *, models_status: int = 200) -> None:
        self.requests: list[dict[str, Any]] = []
        self.models_status = models_status
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                return

            def _send(self, status: int, payload: dict[str, Any]) -> None:
                encoded = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)

            def do_GET(self):  # noqa: N802
                outer.requests.append({"method": "GET", "path": self.path, "headers": {key.lower(): value for key, value in self.headers.items()}})
                if self.path.rstrip("/").endswith("/models"):
                    if outer.models_status == 200:
                        self._send(200, {"data": [{"id": "glm-5.4"}, {"id": "glm-5.3-flash"}, {"id": "custom-discovered"}]})
                    else:
                        self._send(outer.models_status, {"error": "not found"})
                else:
                    self._send(404, {"error": "not found"})

            def do_POST(self):  # noqa: N802
                length = int(self.headers.get("Content-Length", "0") or 0)
                raw = self.rfile.read(length) if length else b""
                body = json.loads(raw.decode("utf-8")) if raw else {}
                outer.requests.append({"method": "POST", "path": self.path, "headers": {key.lower(): value for key, value in self.headers.items()}, "body": body})
                if self.path.rstrip("/").endswith("/chat/completions"):
                    model = body.get("model", "custom-discovered")
                    serialized = json.dumps(body.get("messages") or [], ensure_ascii=False)
                    if "silent consultant" in serialized:
                        content = "GUIDANCE: verify calc.py and the failing test first."
                    elif body.get("max_tokens", 100) <= 8:
                        content = "pong"
                    else:
                        content = f"Main reply via {model}."
                    self._send(200, {"model": model, "choices": [{"message": {"role": "assistant", "content": content}}], "usage": {"prompt_tokens": 11, "completion_tokens": 5}})
                else:
                    self._send(404, {"error": "not found"})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def test_custom_provider_connect_accepts_manual_models_without_models_endpoint(client) -> None:
    server = _ProviderServer(models_status=404)
    provider_id = ""
    try:
        response = client.post(
            "/api/providers/connect",
            json={"name": "My Custom Provider", "kind": "openai-compatible", "base_url": server.base_url, "api_key": "custom-test-key", "models": ["custom-1", "custom-2"], "model": "custom-1"},
        )
        assert response.status_code == 200, response.text
        payload = response.json()
        provider = payload["provider"]
        provider_id = provider["id"]
        assert payload["result"]["ok"] is True, payload["result"]
        assert provider["models"] == ["custom-1", "custom-2"]
        assert provider["status"] == "available"
        assert provider["config"]["default_model"] == "custom-1"
        assert provider["config"]["model_discovery"] == "manual"
        assert any(req["method"] == "POST" and req["body"].get("model") == "custom-1" and req["headers"].get("authorization") == "Bearer custom-test-key" for req in server.requests)
        # Manual model list can be edited later (useful when an endpoint exposes no /models).
        updated = client.patch(f"/api/providers/{provider_id}", json={"models": ["custom-1", "custom-3"], "config": {"default_model": "custom-3"}})
        assert updated.status_code == 200
        assert updated.json()["models"] == ["custom-1", "custom-3"]
        assert updated.json()["config"]["default_model"] == "custom-3"
    finally:
        if provider_id:
            client.delete(f"/api/providers/{provider_id}/key")
            client.delete(f"/api/providers/{provider_id}")
        server.close()


def test_custom_provider_rejects_bad_endpoint_and_supports_discovered_models(client) -> None:
    server = _ProviderServer(models_status=200)
    provider_id = ""
    try:
        # Without /models and without manual model ids a custom endpoint is honestly reported as unavailable.
        missing_models = _ProviderServer(models_status=404)
        try:
            failed = client.post("/api/providers/connect", json={"name": "No Models Custom", "kind": "openai-compatible", "base_url": missing_models.base_url, "api_key": "custom-test-key"})
            assert failed.status_code == 200
            assert failed.json()["result"]["ok"] is False
            assert failed.json()["provider"]["status"] == "unavailable"
            failed_id = failed.json()["provider"]["id"]
            client.delete(f"/api/providers/{failed_id}/key")
            client.delete(f"/api/providers/{failed_id}")
        finally:
            missing_models.close()
        connected = client.post(
            "/api/providers/connect",
            json={"name": "Z.AI Test Endpoint", "kind": "openai-compatible", "base_url": server.base_url, "api_key": "zai-test-key", "models": ["glm-5.4", "glm-5.3-flash"], "model": "glm-5.4", "config": {"default_model": "glm-5.4"}},
        )
        assert connected.status_code == 200
        payload = connected.json()
        provider = payload["provider"]
        provider_id = provider["id"]
        assert payload["result"]["ok"] is True
        assert provider["models"] == ["custom-discovered", "glm-5.3-flash", "glm-5.4"]
        assert provider["status"] == "available"
        assert provider["config"]["model_discovery"] == "ok"
        # Picking it for Karen persists so z.ai can back Karen or any agent.
        bound = client.post(f"/api/providers/{provider_id}/set-karen", json={"model": "glm-5.4"})
        assert bound.status_code == 200, bound.text
        assert client.get("/api/karen").json()["brain"]["provider_id"] == provider_id
        assert client.get("/api/karen").json()["brain"]["model"] == "glm-5.4"
    finally:
        if provider_id:
            client.delete(f"/api/providers/{provider_id}/key")
            client.delete(f"/api/providers/{provider_id}")
        server.close()


def test_karen_recognizes_zai_provider_intent() -> None:
    plan = parse_intent("خودت رو به z.ai وصل کن", projects=[], agents=[], rooms=[], providers=[], integrations=[])
    assert plan["intent"] == "provider.connect"
    action = plan["actions"][0]["args"]
    assert action["kind"] == "openai-compatible"
    assert action["name"] == "Z.AI"
    assert action["base_url"] == "https://api.z.ai/api/paas/v4"


def test_agent_consultant_guides_main_agent_with_tiny_budget_and_stays_hidden(client, sample_project: Path) -> None:
    server = _ProviderServer(models_status=200)
    main_id = consultant_id = agent_id = ""
    try:
        main_provider = client.post("/api/providers/connect", json={"name": "Main Model", "kind": "openai-compatible", "base_url": server.base_url, "api_key": "main-test-key", "models": ["main-large"], "model": "main-large"}).json()["provider"]
        main_id = main_provider["id"]
        consultant_provider = client.post("/api/providers/connect", json={"name": "Cheap Consultant", "kind": "openai-compatible", "base_url": server.base_url, "api_key": "consultant-test-key", "models": ["consultant-small"], "model": "consultant-small"}).json()["provider"]
        consultant_id = consultant_provider["id"]
        created = client.post(
            "/api/agents",
            json={
                "name": "Consulted Coder",
                "provider_id": main_id,
                "engine": "openai-compatible",
                "model": "main-large",
                "role": "Developer",
                "config": {"consultant": {"enabled": True, "provider_id": consultant_id, "model": "consultant-small", "max_tokens": 180}},
            },
        )
        assert created.status_code == 200, created.text
        agent = created.json()
        agent_id = agent["id"]
        assert agent["config"]["consultant"]["enabled"] is True
        assert agent["config"]["consultant"]["max_tokens"] == 180
        project = client.post("/api/projects", json={"name": "Consultant Project", "path": str(sample_project)}).json()
        room = client.post(f"/api/projects/{project['id']}/rooms", json={"name": "Consult room", "kind": "team", "category": "Engineering", "agent_ids": [agent_id]}).json()
        posted = client.post(f"/api/rooms/{room['id']}/messages", json={"content": "fix the failing test", "recipient_id": agent_id, "dispatch": False}).json()
        replies = client.app.state.store.dispatch_message(posted["id"])
        assert replies and replies[0]["content"].startswith("Main reply via main-large."), replies[0]["content"] if replies else "no reply"
        chat_requests = [req for req in server.requests if req["method"] == "POST" and req["path"].endswith("/chat/completions")]
        assert len(chat_requests) == 2, [req["body"].get("model") for req in chat_requests]
        consultant_request, main_request = chat_requests
        assert consultant_request["body"]["model"] == "consultant-small"
        assert consultant_request["body"]["max_tokens"] == 180
        assert "silent consultant" in json.dumps(consultant_request["body"]["messages"], ensure_ascii=False)
        assert main_request["body"]["model"] == "main-large"
        main_text = json.dumps(main_request["body"]["messages"], ensure_ascii=False)
        assert "GUIDANCE: verify calc.py and the failing test first." in main_text
        assert "Silent consultant guidance" in main_text
        artifact = replies[0]["artifact"]
        assert artifact["evidence"]["consultant"]["used"] is True
        assert artifact["evidence"]["consultant"]["model"] == "consultant-small"
        assert artifact["evidence"]["consultant"]["guidance_chars"] > 10
        # The consultant's words are only guidance for the main model; the user sees the main answer, never the consultant.
        assert "GUIDANCE:" not in replies[0]["content"]
        assert "GUIDANCE:" not in json.dumps(artifact, ensure_ascii=False)
        usage = client.get("/api/usage").json()
        by_provider = {item["provider_id"]: item for item in usage["providers"]}
        assert by_provider[consultant_id]["total_tokens"] > 0
        assert by_provider[main_id]["total_tokens"] > 0
        # Disabling keeps the agent working with no consultant call, and deleting a provider still in use as consultant is blocked.
        blocked_delete = client.delete(f"/api/providers/{consultant_id}")
        assert blocked_delete.status_code == 400 and "consultant" in blocked_delete.json()["error"]
        patched = client.patch(f"/api/agents/{agent_id}", json={"consultant": {"enabled": False}})
        assert patched.status_code == 200, patched.text
        assert patched.json()["config"]["consultant"]["enabled"] is False
        # 0.3.0: the consultant lists every connected model provider (HTTP, OpenCode, Claude Code, Codex).
        cli_provider = next(item for item in client.get("/api/providers").json() if item["kind"] == "opencode")
        other_cli = next(item for item in client.get("/api/providers").json() if item["kind"] == "claude-code")
        other_consultant = client.patch("/api/agents/agt_karen", json={"consultant": {"enabled": True, "provider_id": other_cli["id"], "model": "claude-haiku"}})
        assert other_consultant.status_code == 200, other_consultant.text
        assert other_consultant.json()["config"]["consultant"]["provider_id"] == other_cli["id"]
        assert other_consultant.json()["config"]["consultant"]["model"] == "claude-haiku"
        opencode_consultant = client.patch("/api/agents/agt_karen", json={"consultant": {"enabled": True, "provider_id": cli_provider["id"], "model": "opencode-go/muse-ember-1.1"}})
        assert opencode_consultant.status_code == 200, opencode_consultant.text
        assert opencode_consultant.json()["config"]["consultant"]["model"] == "opencode-go/muse-ember-1.1"
        karen = client.patch("/api/agents/agt_karen", json={"consultant": {"enabled": True, "provider_id": consultant_id, "model": "consultant-small", "max_tokens": 160}})
        assert karen.status_code == 200, karen.text
        assert karen.json()["config"]["consultant"]["enabled"] is True
        assert karen.json()["super_agent"] is True and karen.json()["brain_provider_id"] == "prov-opencode"
    finally:
        client.patch("/api/agents/agt_karen", json={"consultant": {"enabled": False}})
        if agent_id:
            client.delete(f"/api/agents/{agent_id}")
        for pid in (main_id, consultant_id):
            if pid:
                client.delete(f"/api/providers/{pid}/key")
                try:
                    client.delete(f"/api/providers/{pid}")
                except Exception:
                    pass
        server.close()


def test_karen_is_only_non_deletable_agent_and_membership_limits_others(client, sample_project: Path) -> None:
    store = client.app.state.store
    project = client.post("/api/projects", json={"name": "Access Project", "path": str(sample_project)}).json()
    agent_a = client.post("/api/agents", json={"name": "Member Agent", "provider_id": "prov-ollama", "engine": "ollama-local", "model": "llama3.2:1b", "role": "Developer"}).json()
    agent_b = client.post("/api/agents", json={"name": "Outsider Agent", "provider_id": "prov-ollama", "engine": "ollama-local", "model": "llama3.2:1b", "role": "Developer"}).json()
    room = client.post(f"/api/projects/{project['id']}/rooms", json={"name": "Project room", "kind": "team", "category": "Engineering", "agent_ids": [agent_a["id"]]}).json()
    # A non-Karen agent cannot be addressed inside a room/project it was not added to.
    blocked = client.post(f"/api/rooms/{room['id']}/messages", json={"content": "hello outsider", "recipient_id": agent_b["id"], "dispatch": False})
    assert blocked.status_code == 400 and "not a member" in blocked.json()["error"]
    try:
        store.agent_message(agent_b["id"], "hello outsider", room_id=room["id"])
        raise AssertionError("agent_message should reject non-members")
    except ValueError as exc:
        assert "not a member" in str(exc)
    # The member agent can be addressed in the project room.
    allowed = client.post(f"/api/rooms/{room['id']}/messages", json={"content": "hello member", "recipient_id": agent_a["id"], "dispatch": False})
    assert allowed.status_code == 200
    assert [item["id"] for item in store._select_recipients(allowed.json())] == [agent_a["id"]]
    # Karen has access to every room even when she is not on its roster.
    karen_msg = client.post(f"/api/rooms/{room['id']}/messages", json={"content": "hello Karen", "recipient_id": "agt_karen", "dispatch": False})
    assert karen_msg.status_code == 200
    assert [item["id"] for item in store._select_recipients(karen_msg.json())] == ["agt_karen"]
    # Two ways to chat with an agent: its dedicated direct chat, and project rooms it was added to.
    direct_b = store.ensure_direct_room(agent_b["id"], project["id"])
    assert direct_b["name"] == "Direct: Outsider Agent" and [item["id"] for item in direct_b["agents"]] == [agent_b["id"]]
    direct_msg = client.post(f"/api/rooms/{direct_b['id']}/messages", json={"content": "direct hello", "recipient_id": agent_b["id"], "dispatch": False})
    assert direct_msg.status_code == 200
    assert [item["id"] for item in store._select_recipients(direct_msg.json())] == [agent_b["id"]]
    # Karen is the only non-deletable user-facing agent; ordinary agents can be deleted.
    karen_delete = client.delete("/api/agents/agt_karen")
    assert karen_delete.status_code == 400 and "permanent central Super Agent" in karen_delete.json()["error"]
    core_delete = client.delete("/api/agents/agt_core")
    assert core_delete.status_code == 400
    assert client.delete(f"/api/agents/{agent_b['id']}").status_code == 200
    assert client.delete(f"/api/agents/{agent_a['id']}").status_code == 200


def test_shared_memory_is_reused_across_projects_while_private_memory_stays_isolated(client, tmp_path: Path) -> None:
    project_a_dir = tmp_path / "proj-a"
    project_b_dir = tmp_path / "proj-b"
    project_a_dir.mkdir()
    project_b_dir.mkdir()
    project_a = client.post("/api/projects", json={"name": "Project A", "path": str(project_a_dir)}).json()
    project_b = client.post("/api/projects", json={"name": "Project B", "path": str(project_b_dir)}).json()
    private_entry = client.post(f"/api/projects/{project_a['id']}/memory", json={"kind": "decision", "title": "Alpha private secret", "content": "alpha-only-key stays in project A"}).json()
    shared_entry = client.post(f"/api/projects/{project_a['id']}/memory", json={"kind": "rule", "title": "Shared release rule", "content": "Always run shared regression suite before release", "shared": True}).json()
    assert shared_entry["shared"] is True and shared_entry["project_id"] == "__shared__"
    listed_b = client.get(f"/api/projects/{project_b['id']}/memory", params={"include_shared": "1"}).json()
    titles_b = {item["title"] for item in listed_b}
    assert "Shared release rule" in titles_b and "Alpha private secret" not in titles_b
    private_only_b = client.get(f"/api/projects/{project_b['id']}/memory").json()
    assert private_only_b == []
    store = client.app.state.store
    context_b = store._memory_context(project_b["id"], "shared release rule regression")
    assert "Always run shared regression suite before release" in context_b
    assert "alpha-only-key" not in context_b
    context_a = store._memory_context(project_a["id"], "alpha private secret")
    assert "alpha-only-key" in context_a
    exported_a = client.get(f"/api/projects/{project_a['id']}/export").json()
    assert [item["title"] for item in exported_a["memory"]] == ["Alpha private secret"]
    assert client.delete(f"/api/memory/{shared_entry['id']}").status_code == 200
    assert client.get(f"/api/projects/{project_b['id']}/memory", params={"include_shared": "1"}).json() == []
    assert client.delete(f"/api/memory/{private_entry['id']}").status_code == 200


def test_agent_consultant_failure_never_blocks_main_reply(client, sample_project: Path) -> None:
    server = _ProviderServer(models_status=200)
    main_id = consultant_id = agent_id = ""
    try:
        main_provider = client.post("/api/providers/connect", json={"name": "Working Main", "kind": "openai-compatible", "base_url": server.base_url, "api_key": "main-test-key", "models": ["main-large"], "model": "main-large"}).json()["provider"]
        main_id = main_provider["id"]
        dead = client.post("/api/providers", json={"name": "Dead Consultant", "kind": "openai-compatible", "base_url": "http://127.0.0.1:9/v1", "config": {"key_optional": True}}).json()
        consultant_id = dead["id"]
        agent = client.post(
            "/api/agents",
            json={"name": "Resilient Coder", "provider_id": main_id, "engine": "openai-compatible", "model": "main-large", "role": "Developer", "config": {"consultant": {"enabled": True, "provider_id": consultant_id, "model": "consultant-small"}}},
        ).json()
        agent_id = agent["id"]
        project = client.post("/api/projects", json={"name": "Resilient Project", "path": str(sample_project)}).json()
        room = client.post(f"/api/projects/{project['id']}/rooms", json={"name": "Resilient room", "kind": "team", "category": "Engineering", "agent_ids": [agent_id]}).json()
        posted = client.post(f"/api/rooms/{room['id']}/messages", json={"content": "say hello", "recipient_id": agent_id, "dispatch": False}).json()
        replies = client.app.state.store.dispatch_message(posted["id"])
        assert replies and replies[0]["content"].startswith("Main reply via main-large.")
        evidence = replies[0]["artifact"]["evidence"]["consultant"]
        assert evidence["enabled"] is True and evidence["used"] is False
        assert evidence.get("error")
    finally:
        if agent_id:
            client.delete(f"/api/agents/{agent_id}")
        for pid in (main_id, consultant_id):
            if pid:
                client.delete(f"/api/providers/{pid}/key")
                try:
                    client.delete(f"/api/providers/{pid}")
                except Exception:
                    pass
        server.close()
