from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from studio_backend import karen as karen_planner
from studio_backend import vault
from studio_backend.adapters import cli_agents, openai_compatible
from studio_backend.adapters.base import AdapterReply


def _stream(*events: dict[str, Any]) -> str:
    return "\n".join(json.dumps(event, ensure_ascii=False) for event in events)


def _text_stream(text: str) -> str:
    return _stream(
        {"type": "step_start", "sessionID": "ses_test", "part": {"id": "prt_1", "type": "step-start"}},
        {"type": "text", "sessionID": "ses_test", "part": {"id": "prt_2", "type": "text", "text": text}},
        {"type": "step_finish", "sessionID": "ses_test", "part": {"id": "prt_3", "type": "step-finish", "reason": "stop", "tokens": {"input": 10, "output": 5}}},
    )


def test_opencode_mcp_uses_v2_schema_and_fast_env_flags(monkeypatch, sample_project: Path) -> None:
    monkeypatch.setenv("OPENCODE_CONFIG_CONTENT", json.dumps({"theme": "dark", "mcp": {"servers": {"existing": {"type": "remote", "url": "https://example.test/mcp"}}}}))
    provider = {"kind": "opencode", "config": {"executable": "opencode"}}
    overrides = cli_agents.neuroforge_mcp_overrides(provider, str(sample_project))
    assert "OPENCODE_CONFIG_CONTENT" in overrides
    config = json.loads(overrides["OPENCODE_CONFIG_CONTENT"])
    assert config["theme"] == "dark"
    servers = config["mcp"]["servers"]
    assert "existing" in servers, "existing v2 MCP servers must be preserved"
    ng = servers["neuroforge"]
    assert ng["type"] == "local" and ng["disabled"] is False and ng["protocol"] == "legacy" and ng["codemode"] is False
    assert isinstance(ng["command"], list) and "mcp" in ng["command"] and "--project" in ng["command"]
    assert "enabled" not in ng and "args" not in ng
    # Legacy direct entries are upgraded under mcp.servers instead of being dropped.
    monkeypatch.setenv("OPENCODE_CONFIG_CONTENT", json.dumps({"mcp": {"legacy": {"type": "local", "command": ["x"]}}}))
    upgraded = json.loads(cli_agents.neuroforge_mcp_overrides(provider, str(sample_project))["OPENCODE_CONFIG_CONTENT"])
    assert "legacy" in upgraded["mcp"]["servers"] and "neuroforge" in upgraded["mcp"]["servers"]

    fast = cli_agents.opencode_fast_env()
    for key in ("OPENCODE_DISABLE_MODELS_FETCH", "OPENCODE_DISABLE_AUTOUPDATE", "OPENCODE_DISABLE_LSP_DOWNLOAD", "OPENCODE_DISABLE_CLAUDE_CODE"):
        assert fast.get(key) == "1", (key, fast)
    captured: dict[str, Any] = {}
    monkeypatch.setattr(cli_agents, "resolve_executable", lambda _provider: "opencode")
    monkeypatch.setattr(cli_agents, "detect", lambda _provider: {"available": True, "executable": "opencode", "version": "test", "detail": "", "subagent_visibility": "unavailable"})
    monkeypatch.setenv("OPENCODE_CONFIG_CONTENT", json.dumps({"theme": "dark"}))

    def fake_run(command, prompt, *, env_overrides=None, **kwargs):
        captured["command"] = list(command)
        captured["env_overrides"] = dict(env_overrides or {})
        return {"ok": True, "output": _text_stream("پاسخ تست"), "exit_code": 0, "duration_ms": 5, "error": ""}

    monkeypatch.setattr(cli_agents, "run_configured_command", fake_run)
    monkeypatch.setattr(cli_agents, "_warm_server_allowed", lambda: False)
    reply = cli_agents.respond(agent={"model": "opencode-go/deepseek-v4.1-flash", "config": {}}, provider=provider, prompt="سلام", project_path=str(sample_project))
    assert reply.ok is True and reply.text == "پاسخ تست"
    assert captured["command"][:5] == ["opencode", "--standalone", "run", "--format", "json"]
    env = captured["env_overrides"]
    assert env["OPENCODE_DISABLE_MODELS_FETCH"] == "1" and env["OPENCODE_DISABLE_AUTOUPDATE"] == "1"
    assert "OPENCODE_CONFIG_CONTENT" in env
    merged = json.loads(env["OPENCODE_CONFIG_CONTENT"])
    assert "neuroforge" in merged["mcp"]["servers"]


def test_warm_server_command_and_respond_prefers_warm_server_with_fallback(monkeypatch, sample_project: Path) -> None:
    provider = {"kind": "opencode", "config": {"executable": "opencode", "default_model": "opencode-go/deepseek-v4.1-flash"}}
    monkeypatch.setattr(cli_agents, "resolve_executable", lambda _provider: "opencode")
    monkeypatch.setattr(cli_agents, "detect", lambda _provider: {"available": True, "executable": "opencode", "version": "test", "detail": "", "subagent_visibility": "unavailable"})
    server_cmd = cli_agents.build_invocation(provider, model="opencode-go/deepseek-v4.1-flash", server_url="http://127.0.0.1:5555")
    assert server_cmd[:5] == ["opencode", "--server", "http://127.0.0.1:5555", "run", "--format"] or server_cmd[:4] == ["opencode", "--server", "http://127.0.0.1:5555", "run"]
    assert "--standalone" not in server_cmd and "--auto" in server_cmd
    fake_server = {"url": "http://127.0.0.1:5555", "password": "pw-secret"}
    calls: list[dict[str, Any]] = []

    def fake_run(command, prompt, *, env_overrides=None, **kwargs):
        calls.append({"command": list(command), "env": dict(env_overrides or {}), "prompt": prompt})
        return {"ok": True, "output": _text_stream("پاسخ گرم"), "exit_code": 0, "duration_ms": 4, "error": ""}

    monkeypatch.setattr(cli_agents, "_warm_server_allowed", lambda: True)
    monkeypatch.setattr(cli_agents, "ensure_opencode_server", lambda *args, **kwargs: fake_server)
    monkeypatch.setattr(cli_agents, "run_configured_command", fake_run)
    reply = cli_agents.respond(agent={"model": "opencode-go/deepseek-v4.1-flash", "config": {}}, provider=provider, prompt="سلام", project_path=str(sample_project))
    assert reply.ok is True and reply.text == "پاسخ گرم"
    assert reply.evidence.get("warm_server") is True
    assert calls[0]["command"][:4] == ["opencode", "--server", "http://127.0.0.1:5555", "run"]
    assert "--standalone" not in calls[0]["command"]
    assert calls[0]["env"].get("OPENCODE_PASSWORD") == "pw-secret" and calls[0]["env"].get("OPENCODE_DISABLE_MODELS_FETCH") == "1"
    assert "OPENCODE_CONFIG_CONTENT" not in calls[0]["env"], "warm server owns config; client must not pass inline config"

    # Fallback to standalone when the warm server cannot start.
    calls.clear()
    monkeypatch.setattr(cli_agents, "ensure_opencode_server", lambda *args, **kwargs: None)
    fallback = cli_agents.respond(agent={"model": "opencode-go/deepseek-v4.1-flash", "config": {}}, provider=provider, prompt="سلام", project_path=str(sample_project))
    assert fallback.ok is True and fallback.evidence.get("warm_server") is False
    assert calls[0]["command"][:4] == ["opencode", "--standalone", "run", "--format"] or calls[0]["command"][:3] == ["opencode", "--standalone", "run"]
    assert "OPENCODE_CONFIG_CONTENT" in calls[0]["env"] and calls[0]["env"].get("OPENCODE_DISABLE_MODELS_FETCH") == "1"

    # Consultant and quick-chat helpers also reuse the warm server.
    calls.clear()
    monkeypatch.setattr(cli_agents, "ensure_opencode_server", lambda *args, **kwargs: fake_server)
    cons = cli_agents.consultant_review(provider=provider, model="opencode-go/claude-haiku-5-5", prompt="review", timeout=30)
    assert cons["ok"] is True and cons["text"] == "پاسخ گرم"
    assert calls[-1]["command"][:7] == ["opencode", "--server", "http://127.0.0.1:5555", "run", "--format", "json", "--agent"]
    assert "consultant-lite" in calls[-1]["command"] and "--archived" in calls[-1]["command"] and "--standalone" not in calls[-1]["command"]
    assert calls[-1]["env"].get("OPENCODE_PASSWORD") == "pw-secret" and "OPENCODE_CONFIG_CONTENT" not in calls[-1]["env"]
    quick = cli_agents.quick_chat(provider=provider, model="opencode-go/deepseek-v4.1-flash-fast", prompt="سؤال ساده", timeout=12)
    assert quick["ok"] is True and quick["text"] == "پاسخ گرم"
    assert "studio-quick" in calls[-1]["command"] and "--archived" in calls[-1]["command"] and "--auto" not in calls[-1]["command"]
    assert "--server" in calls[-1]["command"]


def test_env_vault_encrypts_merges_scopes_and_injects_into_agents(store, sample_project: Path, monkeypatch) -> None:
    secret = "ghp_supersecret123456"
    record = store.set_env_var("GITHUB_TOKEN", secret, description="GitHub PAT")
    assert record["key"] == "GITHUB_TOKEN" and record["scope"] == "global" and record["shared"] is True and record["has_value"] is True
    assert record["preview"] and secret not in json.dumps(record)
    assert vault.get_secret("env-global-GITHUB_TOKEN") == secret
    rows = json.dumps(store.db.query("SELECT * FROM env_vars"), ensure_ascii=False)
    assert secret not in rows, "env secret must never be stored in SQLite"
    assert store.db.path.read_bytes().find(secret.encode("utf-8")) == -1

    project = store.create_project({"name": "Env Project", "path": str(sample_project)})
    store.set_env_var("API_BASE", "https://global.example", shared=True)
    store.set_env_var("API_BASE", "https://project.example", project_id=project["id"], shared=True)
    store.set_env_var("PROJECT_KEY", "project-secret", project_id=project["id"], shared=True)
    store.set_env_var("PRIVATE_KEY", "private-secret", project_id=project["id"], shared=False)
    listed = store.list_env_vars(project["id"])
    all_meta = json.dumps(listed, ensure_ascii=False)
    for value in (secret, "project-secret", "private-secret", "https://project.example"):
        assert value not in all_meta
    assert any(item["key"] == "API_BASE" and item["scope"] == "project" for item in listed)
    assert any(item["key"] == "PRIVATE_KEY" and item["shared"] is False for item in listed)
    resolved = store.resolve_env(project["id"])
    assert resolved["GITHUB_TOKEN"] == secret
    assert resolved["API_BASE"] == "https://project.example"
    assert resolved["PROJECT_KEY"] == "project-secret"
    assert "PRIVATE_KEY" not in resolved
    assert store.resolve_env(None) == {"GITHUB_TOKEN": secret, "API_BASE": "https://global.example"}
    assert any(item["kind"] == "github" for item in store.list_integrations()), "saving GITHUB_TOKEN should auto-connect a GitHub connector"
    for bad_key in ("bad-key", "PATH", "OPENCODE_CONFIG_CONTENT", "1ABC"):
        try:
            store.set_env_var(bad_key, "x")
        except ValueError:
            pass
        else:
            raise AssertionError(f"reserved/invalid key must be rejected: {bad_key}")
    try:
        store.set_env_var("TOO_LONG", "x" * 1500)
    except ValueError:
        pass
    else:
        raise AssertionError("over-long env values must be rejected")
    deleted = store.delete_env_var(next(item["id"] for item in listed if item["key"] == "PROJECT_KEY" and item["scope"] == "project"))
    assert deleted["deleted"]
    assert "PROJECT_KEY" not in store.resolve_env(project["id"])

    agent = store.create_agent({"name": "Env Agent", "role": "Backend Developer", "provider_id": "prov-opencode", "engine": "opencode", "model": "opencode-go/deepseek-v4.1-flash"})
    room = store.create_room(project["id"], {"name": "Env Room", "kind": "team", "agent_ids": [agent["id"]]})
    message = store.post_message(room["id"], {"content": "از کلیدهای env استفاده کن", "recipient_id": agent["id"], "dispatch": False})
    context = store._build_room_context(agent, room, project, message)
    assert "GITHUB_TOKEN" in context["system_prompt"] and "PROJECT_KEY" not in context["system_prompt"]
    assert "API_BASE" in context["system_prompt"] and secret not in context["system_prompt"] and "private-secret" not in context["system_prompt"]
    captured: dict[str, Any] = {}

    def fake_respond(**kwargs):
        captured.update(kwargs)
        return AdapterReply(text="ok", ok=True, action="external-cli", evidence={})

    monkeypatch.setattr(cli_agents, "respond", fake_respond)
    reply = store._invoke_agent(store._get_agent(agent["id"]), room, project, message)
    assert reply.ok is True
    assert captured["env_extra"]["GITHUB_TOKEN"] == secret
    assert captured["env_extra"]["API_BASE"] == "https://project.example"
    assert "PRIVATE_KEY" not in captured["env_extra"]


def test_env_api_and_karen_env_actions(client, sample_project: Path) -> None:
    store = client.app.state.store
    posted = client.post("/api/env", json={"key": "ZAI_API_KEY", "value": "zai-secret-1234", "description": "Z.AI key"})
    assert posted.status_code == 200, posted.text
    data = posted.json()
    assert data["key"] == "ZAI_API_KEY" and data["scope"] == "global" and "zai-secret-1234" not in posted.text
    listed = client.get("/api/env").json()
    assert listed["vars"] and any(item["key"] == "ZAI_API_KEY" for item in listed["vars"])
    assert "zai-secret-1234" not in json.dumps(listed)
    providers = client.get("/api/providers").json()
    zai = next((item for item in providers if item["name"] == "Z.AI"), None)
    assert zai is not None and "api.z.ai" in zai["base_url"]
    imported = client.post("/api/env/import", json={"text": "export FOO=bar\n# comment\nNOT A LINE\nBAZ='qux value'\n"})
    assert imported.status_code == 200, imported.text
    result = imported.json()
    assert "FOO" in result["imported"] and "BAZ" in result["imported"] and result["errors"]
    assert store.resolve_env(None)["FOO"] == "bar" and store.resolve_env(None)["BAZ"] == "qux value"
    deleted = client.delete(f"/api/env/{data['id']}")
    assert deleted.status_code == 200 and deleted.json()["deleted"] == data["id"]
    assert "ZAI_API_KEY" not in store.resolve_env(None)

    base = {"projects": [], "agents": [], "rooms": [], "providers": [], "integrations": []}
    parsed = karen_planner.parse_intent("متغیر محیطی MY_TOKEN را با مقدار secret-abc در env ذخیره کن", **base)
    assert parsed["intent"] == "env.set", parsed
    action = parsed["actions"][0]
    assert action["args"]["key"] == "MY_TOKEN" and action["args"]["value"] == "secret-abc"
    project = store.create_project({"name": "Karen Env", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "Karen Env Room", "kind": "personal", "agent_ids": ["agt_karen"]})
    executed = store._execute_karen_action(action, room=room, project=project, run_id=None, task_id=None, advisory=None, original_message="")
    assert executed.get("ok") is True, executed
    assert "secret-abc" not in json.dumps(executed, ensure_ascii=False)
    assert store.resolve_env(None)["MY_TOKEN"] == "secret-abc"
    list_plan = karen_planner.parse_intent("کلیدهای env را لیست کن", **base)
    assert list_plan["intent"] == "env.list", list_plan
    listed_action = store._execute_karen_action(list_plan["actions"][0], room=room, project=project, run_id=None, task_id=None, advisory=None, original_message="")
    assert listed_action.get("ok") is True and "MY_TOKEN" in listed_action["text"] and "secret-abc" not in listed_action["text"]
    entry = next(item for item in store.list_env_vars(None) if item["key"] == "MY_TOKEN")
    delete_result = store._execute_karen_action({"action": "env.delete", "args": {"entry_id": entry["id"], "_approved": True}}, room=room, project=project, run_id=None, task_id=None, advisory=None, original_message="")
    assert delete_result.get("ok") is True and "MY_TOKEN" not in store.resolve_env(None)


def test_github_connector_actions_and_env_token_fallback(client, sample_project: Path) -> None:
    store = client.app.state.store
    state: dict[str, Any] = {"requests": []}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args: Any) -> None:
            return

        def _send(self, status: int, payload: Any) -> None:
            data = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _record(self) -> None:
            state["requests"].append({"method": self.command, "path": self.path, "auth": self.headers.get("Authorization") or ""})

        def do_GET(self) -> None:
            self._record()
            if self.path.startswith("/user") and not self.path.startswith("/users/") and "/repos" not in self.path:
                self._send(200, {"login": "octo", "id": 1})
            elif self.path.startswith("/user/repos"):
                self._send(200, [{"name": "demo", "full_name": "octo/demo"}])
            elif self.path.startswith("/repos/octo/demo/pulls"):
                self._send(200, [{"number": 7, "title": "PR"}])
            elif self.path.startswith("/repos/octo/demo/issues"):
                self._send(200, [{"number": 1, "title": "Issue"}])
            else:
                self._send(404, {"message": "Not Found"})

        def do_POST(self) -> None:
            self._record()
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
            state.setdefault("bodies", []).append(body)
            if self.path.endswith("/issues"):
                self._send(201, {"number": 5, "html_url": "https://github.com/octo/demo/issues/5", "title": body.get("title")})
            elif self.path.endswith("/comments"):
                self._send(201, {"id": 99, "html_url": "https://github.com/octo/demo/issues/1#issuecomment-99", "body": body.get("body")})
            else:
                self._send(404, {"message": "Not Found"})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        token = "ghp_testtoken1234567890abcdef"
        created = store.create_integration({"kind": "github", "name": "My GitHub", "config": {"token": token, "base_url": base_url}})
        assert created["kind"] == "github" and created["name"] == "My GitHub"
        tested = store.test_integration(created["id"])
        assert tested["result"]["ok"] is True and tested["result"]["data"]["login"] == "octo", tested
        repos = store.integration_action(created["id"], "list_repos", {"per_page": 5})
        assert repos["ok"] is True and repos["data"][0]["name"] == "demo"
        issue = store.integration_action(created["id"], "create_issue", {"owner": "octo", "name": "demo", "title": "Fix bug", "body": "Details"})
        assert issue["ok"] is True and issue["data"]["title"] == "Fix bug"
        comment = store.integration_action(created["id"], "create_comment", {"repo": "octo/demo", "number": 1, "body": "Fixed in next commit"})
        assert comment["ok"] is True and comment["data"]["id"] == 99
        pulls = store.integration_action(created["id"], "list_pull_requests", {"owner": "octo", "name": "demo"})
        assert pulls["ok"] is True and pulls["data"][0]["number"] == 7
        assert state["requests"] and all(item["auth"] == f"Bearer {token}" for item in state["requests"] if item["path"].startswith("/user") or item["path"].startswith("/repos/octo"))
        assert any(body.get("title") == "Fix bug" for body in state.get("bodies", []))

        # Env fallback: connector without its own token uses the shared GITHUB_TOKEN env var.
        store.delete_integration(created["id"])
        store.set_env_var("GITHUB_TOKEN", "ghp_envtoken9876543210abcdef")
        github_like = next((item for item in store.list_integrations() if item["kind"] == "github"), None)
        assert github_like is not None, "saving GITHUB_TOKEN should auto-create a GitHub connector"
        store.update_integration(github_like["id"], {"config": {"base_url": base_url}})
        state["requests"].clear()
        env_result = store.integration_action(github_like["id"], "get_user", {})
        assert env_result["ok"] is True and env_result["data"]["login"] == "octo", env_result
        assert state["requests"] and state["requests"][-1]["auth"] == "Bearer ghp_envtoken9876543210abcdef"
    finally:
        server.shutdown()
        server.server_close()


def test_zai_provider_connect_and_env_key_fallback(store, sample_project: Path, monkeypatch) -> None:
    base = {"projects": [], "agents": [], "rooms": [], "providers": [], "integrations": []}
    plan = karen_planner.parse_intent("به z.ai وصل شو با مدل glm-5.4", **base)
    assert plan["intent"] == "provider.connect" and plan["actions"][0]["action"] == "provider.connect", plan
    args = plan["actions"][0]["args"]
    assert args["kind"] == "openai-compatible" and args["base_url"].startswith("https://api.z.ai/") and args["model"] == "glm-5.4", args
    store.set_env_var("ZAI_API_KEY", "zai-env-secret-key")
    provider = next((item for item in store.list_providers() if item["name"] == "Z.AI"), None)
    assert provider is not None and "api.z.ai" in provider["base_url"] and provider["kind"] == "openai-compatible"
    tested: dict[str, Any] = {}

    def fake_test(provider_arg, api_key=None):
        tested["api_key"] = api_key
        return {"ok": True, "models": ["glm-5.4"], "capabilities": {"chat": True}, "detail": "ok"}

    monkeypatch.setattr(openai_compatible, "test_provider", fake_test)
    result = store.test_provider(provider["id"])
    assert result["result"]["ok"] is True and tested["api_key"] == "zai-env-secret-key"
    agent = store.create_agent({"name": "GLM Agent", "role": "Developer", "provider_id": provider["id"], "engine": "openai-compatible", "model": "glm-5.4"})
    project = store.create_project({"name": "ZAI Project", "path": str(sample_project)})
    room = store.create_room(project["id"], {"name": "ZAI Room", "kind": "team", "agent_ids": [agent["id"]]})
    message = store.post_message(room["id"], {"content": "سلام", "recipient_id": agent["id"], "dispatch": False})
    chat_calls: list[dict[str, Any]] = []

    def fake_chat(provider_arg, *, model, messages, timeout=90, max_tokens=None, api_key=None, session_id=None):
        chat_calls.append({"api_key": api_key, "model": model})
        return {"ok": True, "text": "ZAI OK", "model": model, "latency_ms": 5, "usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15}, "cache_hit_tokens": 0}

    monkeypatch.setattr(openai_compatible, "chat_completion", fake_chat)
    reply = store._invoke_agent(store._get_agent(agent["id"]), room, project, message)
    assert reply.ok is True and reply.text == "ZAI OK"
    assert chat_calls and chat_calls[0]["api_key"] == "zai-env-secret-key" and chat_calls[0]["model"] == "glm-5.4"
