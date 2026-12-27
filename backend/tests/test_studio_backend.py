from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from studio_backend import vault
from studio_backend.config import Settings


def _wait_for(predicate, timeout: float = 25.0, interval: float = 0.15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    return None


# ------------------------------------------------------------------ meta/auth
def test_health_auth_and_runtime_identity(client: TestClient) -> None:
    health = client.get("/api/health")
    # TestClient fixture sets the token header but health is public anyway.
    assert health.status_code == 200
    data = health.json()
    assert data["status"] == "ok"
    assert data["neuroforge_version"] == "2.0.0-beta.1"

    unauth = TestClient(client.app)
    assert unauth.get("/api/dashboard").status_code == 401
    assert unauth.get("/api/health").status_code == 200

    dashboard = client.get("/api/dashboard")
    assert dashboard.status_code == 200
    payload = dashboard.json()
    assert payload["neuroforge"]["identity"] == "AI-First, NeuroForge-Assisted"
    assert payload["neuroforge"]["decision_authority"] == "AI"
    assert payload["vault"]["available"] is True
    assert payload["counts"]["projects"] == 0
    assert payload["counts"]["agents"] == 1  # Karen is the only user-facing agent; NeuroForge internals stay in the backend
    karen = next(agent for agent in payload["agents"] if agent["id"] == "agt_karen")
    assert karen["super_agent"] is True and karen["name"] == "Karen"
    assert karen["neuroforge_assisted"] is True
    visible_ids = {agent["id"] for agent in payload["agents"]}
    assert visible_ids == {"agt_karen"}
    assert client.get("/api/agents").json()[0]["id"] == "agt_karen"
    assert len(client.get("/api/agents").json()) == 1
    assert len(client.get("/api/agents", params={"include_internal": True}).json()) == 4

    runtime = client.get("/api/runtime/info").json()
    assert runtime["neuroforge"]["version"] == "2.0.0-beta.1"
    kinds = {(item["kind"], item["name"]) for item in runtime["plugins"]}
    assert ("engine", "neuroforge") in kinds
    assert ("adapter", "neuroforge-core") in kinds
    assert ("adapter", "cli-agents") in kinds
    assert any(item["name"] == "studio.create_project" for item in runtime["tools"])
    assert len(runtime["integrations"]["tools"]) >= 14


def test_legacy_agent_contract_and_no_fake_availability(client: TestClient) -> None:
    providers = {item["kind"] + ":" + item["name"]: item for item in client.get("/api/providers").json()}
    assert len(providers) >= 6
    neuroforge = next(item for item in providers.values() if item["kind"] == "neuroforge")
    assert neuroforge["has_key"] is False

    opencode = next(item for item in providers.values() if item["kind"] == "opencode")
    tested = client.post("/api/providers/" + opencode["id"] + "/test", json={}).json()
    # On a machine without the CLI this must be reported honestly, never faked.
    assert tested["result"]["ok"] == (tested["provider"]["status"] == "available")
    assert tested["result"]["capabilities"]["subagent_visibility"] in {"full", "partial", "unavailable"}

    nf = client.post(f"/api/providers/{neuroforge['id']}/test", json={}).json()
    assert nf["result"]["ok"] is True
    assert nf["provider"]["status"] == "available"


# ---------------------------------------------------------------- bus/rooms
def test_project_room_sessions_files_and_websocket(client: TestClient, sample_project: Path) -> None:
    created = client.post("/api/projects", json={"name": "Sample", "path": str(sample_project), "description": "demo"})
    assert created.status_code == 200
    project = created.json()
    assert project["name"] == "Sample"
    assert project["is_git"] is True

    room_resp = client.post(
        f"/api/projects/{project['id']}/rooms",
        json={"name": "Backend room", "kind": "team", "category": "Backend", "linked_files": ["calc.py"], "agent_ids": ["agt_core"]},
    )
    assert room_resp.status_code == 200
    room = room_resp.json()
    assert room["linked_files"][0]["path"] == "calc.py"
    assert room["linked_files"][0]["stale"] is False
    assert [agent["id"] for agent in room["agents"]] == ["agt_core"]

    # File-scoped context becomes stale after the file changes.
    (sample_project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8")
    refreshed = client.get(f"/api/rooms/{room['id']}").json()
    assert refreshed["linked_files"][0]["stale"] is True

    # Path escape is rejected.
    escape = client.post(f"/api/rooms/{room['id']}/files", json={"files": ["../outside.txt"]})
    assert escape.status_code == 400

    posted = client.post(
        f"/api/rooms/{room['id']}/messages",
        json={"content": "Hello room", "recipient_id": "all", "dispatch": False},
    )
    assert posted.status_code == 200
    message = posted.json()
    messages = client.get(f"/api/rooms/{room['id']}/messages").json()
    assert [item["id"] for item in messages] == [message["id"]]

    projection = client.get(f"/api/rooms/{room['id']}/projection").json()
    assert projection["session_id"] == room["active_session_id"]
    assert projection["projection"]["messages"][0]["content"] == "Hello room"
    assert any(event["type"] == "message.created" for event in projection["events"])

    # WebSocket handshake, hello and ping/pong with token authentication.
    with client.websocket_connect("/ws?token=test-token") as ws:
        hello = ws.receive_json()
        assert hello["type"] == "hello"
        ws.send_text("ping")
        pong = ws.receive_json()
        assert pong["type"] == "pong"
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws?token=wrong"):
            pass


def test_shared_chat_dispatches_real_neuroforge_agents(store, sample_project: Path) -> None:
    project = store.create_project({"name": "Sample", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "Team", "kind": "team", "category": "Engineering", "agent_ids": ["agt_core", "agt_reviewer", "agt_scout"]})
    message = store.post_message(room["id"], {"content": "با تیم کامل: Plan a safe fix for the calculation bug in calc.py.", "recipient_id": "all", "dispatch": False})
    replies = store.dispatch_message(message["id"])
    peer_messages = [item for item in replies if item["kind"] in {"peer_message", "handoff"}]
    initial = [item for item in replies if item["kind"] not in {"peer_message", "handoff"}]
    assert len(initial) == 3
    by_name = {item["sender_name"]: item for item in initial}
    assert by_name["NeuroForge Core"]["artifact"]["action"] == "plan"
    assert by_name["NeuroForge Reviewer"]["artifact"]["action"] == "security"
    assert by_name["NeuroForge Scout"]["artifact"]["action"] == "analyze"
    assert all(item["artifact"]["ok"] is True for item in initial)
    assert all(item["artifact"]["evidence"]["neuroforge_assisted"] is True for item in initial)
    assert "Acceptance criteria" in by_name["NeuroForge Core"]["content"]
    assert "architecture analysis" in by_name["NeuroForge Scout"]["content"].lower()
    assert "security scan" in by_name["NeuroForge Reviewer"]["content"].lower()
    # Agents actually talk to each other automatically (Core -> Reviewer, Reviewer -> Core, Scout -> Core).
    assert len(peer_messages) == 3
    pairs = {(item["sender_id"], item["recipient_id"]) for item in peer_messages}
    assert ("agt_core", "agt_reviewer") in pairs
    assert ("agt_reviewer", "agt_core") in pairs
    assert ("agt_scout", "agt_core") in pairs
    assert any("Handoff to Reviewer" in item["content"] for item in peer_messages)

    for agent in store.list_agents():
        assert agent["status"] == "idle"
        assert agent["usage"]["messages"] >= 0
        assert agent["usage"]["tokens"] is None  # not fabricated for deterministic engine

    timeline = store.list_timeline(project_id=project["id"])
    types = {event["type"] for event in timeline}
    assert {"project.created", "room.created", "message.created", "agent.reply"}.issubset(types)
    assert len(store.list_messages(room["id"])) == 7
    run = store.list_runs(room_id=room["id"])[0]
    assert run["status"] == "completed" and run["progress"] == 100
    titles = [task["title"] for task in run["tasks"]]
    assert any("NeuroForge advisory" in title for title in titles)
    assert any("Peer message: NeuroForge Core" in title for title in titles)
    assert run["meta"]["context"]["prefix_cache_friendly"] is True


def test_cross_agent_review(store, sample_project: Path) -> None:
    project = store.create_project({"name": "Sample", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "Review room", "kind": "team", "category": "Engineering", "agent_ids": ["agt_core", "agt_reviewer"]})
    user_message = store.post_message(room["id"], {"content": "Review the handling of secrets in this project.", "recipient_id": "agt_core", "dispatch": False})
    core_reply = store.dispatch_message(user_message["id"])[0]
    review = store.request_review(room["id"], core_reply["id"], "agt_reviewer", note="Please check the security evidence.")
    assert review["kind"] == "review_request"
    reviewer_reply = _wait_for(
        lambda: next(
            (
                item
                for item in store.list_messages(room["id"])
                if item["sender_type"] == "agent"
                and item["sender_id"] == "agt_reviewer"
                and item["artifact"]
                and item["artifact"].get("action") == "security"
                and item["id"] != review["id"]
            ),
            None,
        )
    )
    assert reviewer_reply is not None
    assert reviewer_reply["artifact"]["ok"] is True
    assert "security scan" in reviewer_reply["content"].lower()


# --------------------------------------------------------------------- agents
def test_agent_control_subagent_visibility_and_honesty(store) -> None:
    core = store._get_agent("agt_core")
    assert core["subagent_visibility"] == "unavailable"
    tree = store.list_subagents("agt_core")
    assert tree["visibility"] == "unavailable"
    assert tree["subagents"] == []
    with pytest.raises(ValueError):
        store.register_subagent("agt_core", {"name": "Imaginary child", "task": "should fail"})

    custom = store.create_agent({"name": "External Worker", "provider_id": "prov-openai", "engine": "openai-compatible", "model": "gpt-4.1-mini", "role": "Developer", "subagent_visibility": "full"})
    child = store.register_subagent(custom["id"], {"name": "Database Analysis", "role": "Subagent", "task": "inspect indexes", "status": "done"})
    assert child["parent_agent_id"] == custom["id"]
    children = store.list_subagents(custom["id"])["subagents"]
    assert [item["name"] for item in children] == ["Database Analysis"]
    tree = store.agent_tree()
    custom_node = next(node for node in tree["roots"] if node["id"] == custom["id"])
    assert custom_node["children"][0]["name"] == "Database Analysis"

    paused = store.agent_action(custom["id"], "pause")
    assert paused["status"] == "paused"
    resumed = store.agent_action(custom["id"], "resume")
    assert resumed["status"] == "idle"
    stopped = store.agent_action(custom["id"], "stop")
    assert stopped["status"] == "idle"
    with pytest.raises(ValueError):
        store.agent_action(custom["id"], "explode")

    deleted = store.delete_agent(custom["id"])
    assert deleted["deleted"] == custom["id"]
    with pytest.raises(KeyError):
        store._get_agent(custom["id"])
    with pytest.raises(ValueError):
        store.delete_agent("agt_core")


def test_direct_agent_message_needs_no_project(store) -> None:
    # Personal chats are not under a project: the first message creates the hidden direct project and the room.
    sent = store.agent_message("agt_core", "hello")
    assert sent["room"]["name"] == "Direct: NeuroForge Core"
    assert store.list_projects() == []
    assert [item["id"] for item in store.list_direct_rooms()] == [sent["room"]["id"]]


# ----------------------------------------------------------------- providers
def test_provider_key_never_in_sqlite_and_vault_roundtrip(client: TestClient, settings: Settings) -> None:
    created = client.post("/api/providers", json={"name": "Test API", "kind": "openai-compatible", "base_url": "https://example.invalid/v1", "config": {"key_optional": False}})
    assert created.status_code == 200
    provider = created.json()
    secret = "unit-test-not-a-real-key-1234567890"
    try:
        stored = client.post(f"/api/providers/{provider['id']}/key", json={"api_key": secret})
        assert stored.status_code == 200
        assert stored.json()["stored"] is True
        assert secret not in stored.text
        listed = client.get("/api/providers").json()
        item = next(entry for entry in listed if entry["id"] == provider["id"])
        assert item["has_key"] is True
        assert secret not in json.dumps(listed)
        privacy = client.get("/api/privacy").json()
        assert secret not in json.dumps(privacy)
        # Raw SQLite bytes must not contain the secret.
        raw = settings.db_path.read_bytes()
        assert secret.encode("utf-8") not in raw
        # OS vault actually round-trips it.
        assert vault.get_secret(provider["id"]) == secret
    finally:
        removed = client.delete(f"/api/providers/{provider['id']}/key")
        assert removed.status_code == 200
        assert vault.get_secret(provider["id"]) is None
        client.delete(f"/api/providers/{provider['id']}")


def _start_mock_openai() -> tuple[ThreadingHTTPServer, str, dict]:
    captured: dict = {"requests": []}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):  # noqa: D401
            return

        def _json(self, payload: dict, status: int = 200) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            captured["requests"].append({"method": "GET", "path": self.path, "auth": self.headers.get("Authorization", "")})
            if self.path.endswith("/models"):
                self._json({"data": [{"id": "mock-coder"}, {"id": "mock-reviewer"}]})
            else:
                self._json({"error": "not found"}, 404)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length else b"{}"
            body = json.loads(raw.decode("utf-8"))
            captured["requests"].append({"method": "POST", "path": self.path, "auth": self.headers.get("Authorization", ""), "body": body})
            if self.path.endswith("/chat/completions"):
                last_user = ""
                for message in body.get("messages", []):
                    if message.get("role") == "user":
                        last_user = message.get("content", "")
                self._json({"model": body.get("model", "mock-coder"), "choices": [{"message": {"role": "assistant", "content": "Mock provider reply: received " + str(len(last_user)) + " chars."}}], "usage": {"prompt_tokens": 10, "completion_tokens": 8}})
            else:
                self._json({"error": "not found"}, 404)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}/v1"
    return server, base, captured


def test_openai_compatible_test_chat_audit_and_redaction(client: TestClient, sample_project: Path) -> None:
    server, base, captured = _start_mock_openai()
    provider_id = ""
    try:
        created = client.post("/api/providers", json={"name": "Local Mock API", "kind": "openai-compatible", "base_url": base, "config": {"key_optional": True, "audio": True}})
        assert created.status_code == 200
        provider = created.json()
        provider_id = provider["id"]
        tested = client.post(f"/api/providers/{provider_id}/test", json={"api_key": "mock-key-value", "save_key": True}).json()
        assert tested["result"]["ok"] is True
        assert tested["result"]["models"] == ["mock-coder", "mock-reviewer"]
        assert tested["provider"]["status"] == "available"
        assert tested["provider"]["has_key"] is True

        agent = client.post("/api/agents", json={"name": "Mock Coder", "provider_id": provider_id, "engine": "openai-compatible", "model": "mock-coder", "role": "Developer"}).json()
        project = client.post("/api/projects", json={"name": "Sample", "path": str(sample_project)}).json()
        room = client.post(f"/api/projects/{project['id']}/rooms", json={"name": "API room", "kind": "team", "category": "Engineering", "agent_ids": [agent["id"]]}).json()
        posted = client.post(f"/api/rooms/{room['id']}/messages", json={"content": "Explain the transaction state. api_key = 'dummy-redaction-test-value'", "recipient_id": agent["id"], "dispatch": False}).json()
        replies = client.app.state.store.dispatch_message(posted["id"])
        assert len(replies) == 1
        assert replies[0]["content"].startswith("Mock provider reply:")
        assert replies[0]["artifact"]["ok"] is True
        assert any(request["method"] == "POST" and request["path"].endswith("/chat/completions") and request["auth"] == "Bearer mock-key-value" for request in captured["requests"])
        audit = client.get("/api/audit").json()
        assert any(entry["metadata"].get("kind") == "chat_completion" for entry in audit)
        assert "mock-key-value" not in json.dumps(audit)
        preview = client.get(f"/api/rooms/{room['id']}/outbound-preview").json()
        assert preview["redactions"] >= 1
        assert "dummy-redaction-test-value" not in json.dumps(preview)
        assert "[REDACTED]" in json.dumps(preview)
        privacy = client.get("/api/privacy").json()
        assert privacy["keys_in_sqlite"] is False
        assert any(item["has_key"] for item in privacy["providers"] if item["id"] == provider_id)
    finally:
        if provider_id:
            client.delete(f"/api/providers/{provider_id}/key")
            client.delete(f"/api/providers/{provider_id}")
        server.shutdown()
        server.server_close()


def test_external_cli_honest_detection_and_configured_command(client: TestClient, sample_project: Path) -> None:
    provider = client.post("/api/providers", json={"name": "Missing CLI", "kind": "codex", "config": {"executable": "definitely-missing-studio-cli", "command": []}}).json()
    tested = client.post(f"/api/providers/{provider['id']}/test", json={}).json()
    assert tested["result"]["ok"] is False
    assert tested["provider"]["status"] == "unavailable"
    unconfigured = client.post("/api/agents", json={"name": "Codex Missing", "provider_id": provider["id"], "engine": "codex", "role": "Developer"}).json()
    project = client.post("/api/projects", json={"name": "Sample", "path": str(sample_project)}).json()
    room = client.post(f"/api/projects/{project['id']}/rooms", json={"name": "CLI room", "kind": "team", "category": "Engineering", "agent_ids": [unconfigured["id"]]}).json()
    msg = client.post(f"/api/rooms/{room['id']}/messages", json={"content": "hello", "recipient_id": unconfigured["id"], "dispatch": False}).json()
    replies = client.app.state.store.dispatch_message(msg["id"])
    assert replies[0]["artifact"]["ok"] is False
    assert replies[0]["artifact"]["evidence"]["reason"] == "not_installed"
    assert "not installed" in replies[0]["content"].lower()
    assert "Install the CLI" in replies[0]["content"]
    # The missing CLI still received mandatory NeuroForge advisory evidence in the run.
    run = client.app.state.store.list_runs(room_id=room["id"])[0]
    assert run["meta"]["context"]["tokens_estimate"] > 0

    # A configured command is executed without a shell and its real output is returned.
    script = (
        "import os; p = os.environ.get('STUDIO_AGENT_PROMPT', ''); "
        "print('COMMAND_OK:' + str('CLI room' in p) + ':' + str('NeuroForge advisory analysis' in p) + ':' + str('run the configured command' in p))"
    )
    configured = client.post("/api/providers", json={"name": "Configured CLI", "kind": "codex", "config": {"executable": "definitely-missing-studio-cli", "command": [sys.executable, "-c", script], "subagent_visibility": "partial"}}).json()
    agent = client.post("/api/agents", json={"name": "Configured CLI Agent", "provider_id": configured["id"], "engine": "codex", "role": "Developer"}).json()
    client.post(f"/api/rooms/{room['id']}/agents", json={"agent_ids": [agent["id"]]})
    msg2 = client.post(f"/api/rooms/{room['id']}/messages", json={"content": "run the configured command", "recipient_id": agent["id"], "dispatch": False}).json()
    replies2 = client.app.state.store.dispatch_message(msg2["id"])
    assert replies2[0]["artifact"]["ok"] is True
    assert replies2[0]["content"].strip() == "COMMAND_OK:True:True:True"
    assert replies2[0]["artifact"]["evidence"]["status"] == "executed"


# ------------------------------------------------ tasks/workflows/subagents
def test_tasks_workflows_and_subagent_tree(client: TestClient, sample_project: Path) -> None:
    project = client.post("/api/projects", json={"name": "Sample", "path": str(sample_project)}).json()
    task = client.post(f"/api/projects/{project['id']}/tasks", json={"title": "Fix add()", "description": "Return sum", "owner_agent_id": "agt_core"}).json()
    assert task["status"] == "backlog"
    moved = client.patch(f"/api/tasks/{task['id']}", json={"status": "in_progress", "evidence": "failing test observed"}).json()
    assert moved["status"] == "in_progress"
    tasks = client.get(f"/api/projects/{project['id']}/tasks").json()
    assert [item["id"] for item in tasks] == [task["id"]]

    workflow = client.post(
        f"/api/projects/{project['id']}/workflows",
        json={
            "name": "Analyze and review",
            "description": "Two real NeuroForge steps",
            "nodes": [
                {"title": "Architecture scan", "agent_id": "agt_scout", "instruction": "analyze architecture"},
                {"title": "Security review", "agent_id": "agt_reviewer", "instruction": "security secret scan"},
            ],
        },
    )
    assert workflow.status_code == 200
    wf = workflow.json()
    run_resp = client.post(f"/api/workflows/{wf['id']}/run")
    assert run_resp.status_code == 200
    run = run_resp.json()
    assert run["status"] == "completed"
    assert run["result"]["all_ok"] is True
    assert len(run["result"]["steps"]) == 2
    assert all(step["ok"] for step in run["result"]["steps"])
    runner_id = run["result"]["runner_agent_id"]
    room_id = run["result"]["room_id"]
    assert client.get(f"/api/rooms/{room_id}").json()["category"] == "Automations"
    messages = client.get(f"/api/rooms/{room_id}/messages").json()
    # User-facing history hides internal NeuroForge step reports; subagent peer messages stay visible.
    assert len(messages) == 2
    store = client.app.state.store
    assert len(store.list_messages(room_id)) == 4
    peer = [item for item in messages if item["kind"] in {"handoff", "peer_message"}]
    assert len(peer) == 2
    subagents = client.get(f"/api/agents/{runner_id}/subagents").json()
    assert subagents["visibility"] == "full"
    assert len(subagents["subagents"]) == 2
    child_ids = {child["id"] for child in subagents["subagents"]}
    assert {item["sender_id"] for item in peer} == child_ids
    assert {item["recipient_id"] for item in peer} == child_ids
    assert all(child["status"] == "done" for child in subagents["subagents"])
    room_agent_ids = {item["id"] for item in client.get(f"/api/rooms/{room_id}").json()["agents"]}
    assert child_ids.issubset(room_agent_ids)  # Studio added subagents to the huddle automatically
    tree = client.get("/api/agents/tree").json()
    runner_node = next(node for node in tree["roots"] if node["id"] == runner_id)
    assert len(runner_node["children"]) == 2
    timeline = client.get("/api/timeline", params={"project_id": project["id"]}).json()
    assert any(event["type"] == "workflow.completed" for event in timeline)
    assert any(event["type"] == "subagent.registered" for event in timeline)
    studio_run = client.get(f"/api/runs/{run['result']['studio_run_id']}").json()
    assert studio_run["status"] == "completed" and studio_run["progress"] == 100
    assert any("Step 1:" in task["title"] for task in studio_run["tasks"])
    assert run["result"]["subagent_peer_message_ids"]


# ------------------------------------------- changes, approvals, snapshots
def test_changes_snapshots_impact_and_approval_gated_restore(client: TestClient, sample_project: Path) -> None:
    project = client.post("/api/projects", json={"name": "Sample", "path": str(sample_project)}).json()
    snapshots = client.post(f"/api/projects/{project['id']}/snapshots", json={"paths": ["calc.py"], "note": "before edit"}).json()
    assert len(snapshots) == 1
    snapshot = snapshots[0]
    original = (sample_project / "calc.py").read_text(encoding="utf-8")
    (sample_project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a * b\n", encoding="utf-8")

    changes = client.get(f"/api/projects/{project['id']}/changes").json()
    assert changes["is_git"] is True
    assert any(item["path"] == "calc.py" for item in changes["changed_files"])
    assert changes["snapshots"][0]["id"] == snapshot["id"]

    impact = client.post(f"/api/projects/{project['id']}/impact", json={"files": ["calc.py"]})
    assert impact.status_code == 200
    assert impact.json()["risk"] in {"low", "medium", "high"}
    assert client.post(f"/api/projects/{project['id']}/impact", json={"files": ["../escape.py"]}).status_code == 400
    after_impact = client.get(f"/api/projects/{project['id']}/changes").json()
    assert all(not item["path"].startswith(".neuroforge") for item in after_impact["changed_files"])
    assert all(not item["path"].endswith("/") for item in after_impact["changed_files"])

    request = client.post(f"/api/snapshots/{snapshot['id']}/restore-request").json()
    assert request["status"] == "pending"
    # Not approved yet: restore must be refused.
    refused = client.post(f"/api/snapshots/{snapshot['id']}/restore", json={"approval_id": request["id"]})
    assert refused.status_code == 403
    denied = client.post(f"/api/approvals/{request['id']}/decide", json={"decision": "denied", "note": "not now"}).json()
    assert denied["status"] == "denied"
    assert client.post(f"/api/snapshots/{snapshot['id']}/restore", json={"approval_id": request["id"]}).status_code == 403

    request2 = client.post(f"/api/snapshots/{snapshot['id']}/restore-request").json()
    approved = client.post(f"/api/approvals/{request2['id']}/decide", json={"decision": "approved"}).json()
    assert approved["status"] == "approved"
    restored = client.post(f"/api/snapshots/{snapshot['id']}/restore", json={"approval_id": request2["id"]})
    assert restored.status_code == 200
    assert restored.json()["restored"] == "calc.py"
    assert len(restored.json()["safety_snapshots"]) == 1
    assert (sample_project / "calc.py").read_text(encoding="utf-8") == original
    approvals = client.get(f"/api/projects/{project['id']}/approvals").json()
    assert next(item for item in approvals if item["id"] == request2["id"])["status"] == "applied"


# ------------------------------------------------- memory/export/import/vault
def test_memory_export_import_roundtrip(client: TestClient, sample_project: Path, tmp_path: Path) -> None:
    project = client.post("/api/projects", json={"name": "Fadak", "path": str(sample_project), "description": "bookkeeping"}).json()
    room = client.post(f"/api/projects/{project['id']}/rooms", json={"name": "Payments", "kind": "team", "category": "Backend", "linked_files": ["calc.py"], "agent_ids": ["agt_core"]}).json()
    client.post(f"/api/rooms/{room['id']}/messages", json={"content": "Decision: keep the callback idempotent.", "dispatch": False})
    client.post(f"/api/projects/{project['id']}/memory", json={"kind": "decision", "title": "Idempotent callback", "content": "Callback must tolerate duplicate delivery.", "tags": ["payments", "reliability"]})
    client.post(f"/api/projects/{project['id']}/tasks", json={"title": "Add idempotency key"})
    exported = client.get(f"/api/projects/{project['id']}/export", params={"full": True}).json()
    assert exported["schema"] == "nfproject/v1"
    assert exported["project"]["name"] == "Fadak"
    assert len(exported["rooms"]) == 1
    assert exported["rooms"][0]["category"] == "Backend"
    assert len(exported["bundle"]["messages"]) == 1
    assert exported["memory"][0]["title"] == "Idempotent callback"

    other = tmp_path / "imported_project"
    other.mkdir()
    (other / "calc.py").write_text("# different folder\n", encoding="utf-8")
    exported["project"]["name"] = "Fadak Imported"
    exported["project"]["path"] = str(other)
    imported = client.post("/api/projects/import", json=exported)
    assert imported.status_code == 200
    result = imported.json()
    assert result["project"]["name"] == "Fadak Imported"
    assert result["rooms_created"] == 1
    assert result["messages_imported"] == 1
    imported_rooms = client.get(f"/api/projects/{result['project']['id']}/rooms").json()
    assert imported_rooms[0]["name"] == "Payments"
    imported_messages = client.get(f"/api/rooms/{imported_rooms[0]['id']}/messages").json()
    assert imported_messages[0]["content"].startswith("Decision: keep the callback idempotent.")
    imported_memory = client.get(f"/api/projects/{result['project']['id']}/memory").json()
    assert any(item["title"] == "Idempotent callback" for item in imported_memory)
    imported_tasks = client.get(f"/api/projects/{result['project']['id']}/tasks").json()
    assert imported_tasks and imported_tasks[0]["title"] == "Add idempotency key"


def test_benchmark_lab_voice_status_and_privacy(client: TestClient, sample_project: Path) -> None:
    project = client.post("/api/projects", json={"name": "Sample", "path": str(sample_project)}).json()
    run = client.post(f"/api/projects/{project['id']}/benchmarks/run", json={"runs": 1, "label": "pytest benchmark"})
    assert run.status_code == 200
    data = run.json()
    assert data["runs"] == 1
    assert data["result"]["benchmark"] == "ai_first_native_vs_assisted"
    assert data["result"]["measured_improvement"] is True
    assert data["regression"] is False
    history = client.get(f"/api/projects/{project['id']}/benchmarks").json()
    assert len(history) == 1
    assert "markdown" in data["result"]
    assert any(item["type"] == "benchmark.completed" for item in client.get(f"/api/timeline?project_id={project['id']}").json())

    voice = client.get("/api/voice/status").json()
    assert voice["languages"] == ["fa", "en"]
    assert "browser_tts" in voice and "browser_stt" in voice
    assert voice["server_transcription"]["available"] is False  # no key/configured provider yet
    unavailable = client.post("/api/voice/transcribe", data={"language": "en"}, files={"file": ("sample.webm", b"not-real-audio", "audio/webm")})
    assert unavailable.status_code == 503
    assert unavailable.json()["status"] == "unavailable"


def test_plugins_and_tool_call_api(client: TestClient, tmp_path: Path) -> None:
    target = tmp_path / "tool_project"
    target.mkdir()
    result = client.post("/api/tools/studio.create_project/call", json={"name": "Tool Project", "path": str(target)})
    assert result.status_code == 200
    project = result.json()["result"]
    assert project["name"] == "Tool Project"
    tools = client.get("/api/tools").json()
    names = {item["name"] for item in tools}
    assert {"studio.create_project", "studio.create_room", "neuroforge.plan", "studio.run_benchmark"}.issubset(names)
    plugins = client.get("/api/plugins").json()
    assert any(item["kind"] == "store" for item in plugins)
    assert any(item["kind"] == "vault" for item in plugins)


# ------------------------------------------------------- Unicode/CLI bridge
def test_cli_dispatch_handles_persian_json_without_utf8_env(sample_project: Path) -> None:
    """Frozen PyInstaller builds ignore PYTHONUTF8/PYTHONIOENCODING for stdio.

    The runtime entry must force UTF-8 itself so NeuroForge CLI JSON with
    Persian text never crashes with UnicodeEncodeError on a Windows pipe.
    """
    env = os.environ.copy()
    for name in ("PYTHONUTF8", "PYTHONIOENCODING"):
        env.pop(name, None)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])
    request = "سلام، این پروژه را بررسی کن و نقشه راه بده"
    completed = subprocess.run(
        [sys.executable, "-m", "studio_backend", "cli", "plan", "--json", "--project", str(sample_project), "--", request],
        capture_output=True,
        env=env,
        timeout=120,
        cwd=str(sample_project),
    )
    stderr = completed.stderr.decode("utf-8", errors="replace")
    assert completed.returncode == 0, stderr[-1200:]
    data = json.loads(completed.stdout.decode("utf-8"))
    goal = str((data.get("blueprint") or {}).get("goal") or data.get("request") or "")
    assert goal.startswith("سلام")


# ---------------------------------------------------------------- MCP bridge
def test_mcp_stdio_lists_neuroforge_tools(sample_project: Path) -> None:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    messages = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "studio-test", "version": "1.0"}}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    ]
    payload = "\n".join(json.dumps(item) for item in messages) + "\n"
    completed = subprocess.run(
        [sys.executable, "-m", "studio_backend", "mcp", "--project", str(sample_project)],
        input=payload.encode("utf-8"),
        capture_output=True,
        env=env,
        timeout=40,
        cwd=str(sample_project),
    )
    assert completed.returncode == 0, completed.stderr.decode("utf-8", errors="replace")
    responses = [json.loads(line) for line in completed.stdout.decode("utf-8", errors="replace").splitlines() if line.strip()]
    by_id = {item.get("id"): item for item in responses}
    assert by_id[1]["result"]["serverInfo"]["name"] == "neuroforge"
    tool_names = {tool["name"] for tool in by_id[2]["result"]["tools"]}
    assert {"plan", "analyze", "impact", "verify", "dsi", "pesm", "aeaf", "pxi", "ere", "peig", "csae", "cei", "gvei", "gpci", "qep", "antislop", "graph", "git", "observe", "trust", "twin", "knowledge", "repro", "arch", "econ"}.issubset(tool_names)
    assert len(tool_names) == 35
