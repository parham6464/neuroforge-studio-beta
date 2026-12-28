from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from studio_backend.adapters import cli_agents


def _stream(*events: dict[str, Any]) -> str:
    return "\n".join(json.dumps(event, ensure_ascii=False) for event in events)


def _consultant_events(text: str, *, session: str = "ses_consultant", tokens: dict[str, Any] | None = None) -> str:
    return _stream(
        {"type": "step_start", "sessionID": session, "part": {"type": "step-start"}},
        {"type": "text", "sessionID": session, "part": {"type": "text", "text": text}},
        {
            "type": "step_finish",
            "sessionID": session,
            "part": {
                "type": "step-finish",
                "tokens": tokens or {"input": 1200, "output": 20, "reasoning": 80, "cache": {"read": 300, "write": 0}},
                "cost": 0.002,
            },
        },
    )


def test_opencode_consultant_invocation_is_read_only_archived_and_has_no_auto(monkeypatch) -> None:
    monkeypatch.setattr(cli_agents, "resolve_executable", lambda _provider: "opencode")
    provider = {
        "id": "prov-opencode",
        "kind": "opencode",
        "config": {"default_model": "opencode-go/deepseek-v4.1-flash", "auto_approve": True},
    }
    command = cli_agents.build_invocation(provider, model="opencode-go/muse-ember-1.1", consultant=True)
    assert command == [
        "opencode",
        "--standalone",
        "run",
        "--format",
        "json",
        "--agent",
        "consultant-lite",
        "--archived",
        "--model",
        "opencode-go/muse-ember-1.1",
    ]
    assert "{prompt}" not in command, "OpenCode prompts travel over stdin, never as argv"
    assert "--auto" not in command
    assert "--session" not in command
    # Normal agent calls keep auto approval.
    normal = cli_agents.build_invocation(provider, model="opencode-go/deepseek-v4.1-flash")
    assert "--auto" in normal and "--archived" not in normal and "--agent" not in normal


def test_opencode_stream_usage_and_cost_are_extracted() -> None:
    raw = _consultant_events(
        "- RISK: verify the failing test first",
        tokens={"input": 1200, "output": 20, "reasoning": 80, "cache": {"read": 300, "write": 5}},
    )
    info = cli_agents._extract_opencode_stream(raw)
    assert info["text"] == "- RISK: verify the failing test first"
    # OpenCode's step_finish.input excludes cached tokens; total prompt = input + cache.read + cache.write.
    assert info["usage"] == {"prompt_tokens": 1505, "completion_tokens": 100}
    assert info["cache_hit_tokens"] == 300
    assert info["cache_write_tokens"] == 5
    assert info["cost"] == 0.002


def test_consultant_review_reports_opencode_text_usage_and_cost(monkeypatch) -> None:
    monkeypatch.setattr(cli_agents, "resolve_executable", lambda _provider: "opencode")
    captured: dict[str, Any] = {}

    def fake_run(command, prompt, *, cwd=None, timeout=120, max_output=4_000_000, env_overrides=None, **kwargs):
        captured.update(command=list(command), prompt=prompt, cwd=cwd, timeout=timeout, env_overrides=dict(env_overrides or {}), stdin_prompt=kwargs.get("stdin_prompt"))
        return {
            "ok": True,
            "output": _consultant_events("- CHECK: keep the diff small"),
            "exit_code": 0,
            "duration_ms": 42,
            "error": "",
        }

    monkeypatch.setattr(cli_agents, "run_configured_command", fake_run)
    provider = {"id": "prov-opencode", "kind": "opencode", "config": {"default_model": "opencode-go/deepseek-v4.1-flash"}}
    result = cli_agents.consultant_review(
        provider=provider,
        model="opencode-go/muse-ember-1.1",
        prompt="silent consultant prompt",
        timeout=45,
    )
    assert result["ok"] is True
    assert result["text"] == "- CHECK: keep the diff small"
    assert result["usage"] == {"prompt_tokens": 1500, "completion_tokens": 100}
    assert result["cache_hit_tokens"] == 300
    assert result["cost"] == 0.002
    assert result["session_id"] == "ses_consultant"
    assert result["error"] == ""
    assert captured["command"][:7] == ["opencode", "--standalone", "run", "--format", "json", "--agent", "consultant-lite"]
    assert "{prompt}" not in captured["command"]
    assert captured["stdin_prompt"] is True
    assert "--auto" not in captured["command"]
    assert captured["timeout"] == 45
    assert Path(captured["cwd"]).name == "cwd"
    overrides = captured["env_overrides"]
    assert overrides["OPENCODE_DISABLE_PROJECT_CONFIG"] == "1"
    assert overrides["OPENCODE_DISABLE_CLAUDE_CODE"] == "1"
    assert Path(overrides["OPENCODE_CONFIG_DIR"]).name == "config"
    inline = json.loads(overrides["OPENCODE_CONFIG_CONTENT"])
    assert "consultant-lite" in inline["agents"]
    assert any(policy["action"] == "tool.use" and policy["effect"] == "deny" for policy in inline["policies"])
    assert any(policy["action"] == "mcp.use" and policy["effect"] == "deny" for policy in inline["policies"])


def test_consultant_review_fails_cleanly_when_opencode_returns_no_text(monkeypatch) -> None:
    monkeypatch.setattr(cli_agents, "resolve_executable", lambda _provider: "opencode")
    monkeypatch.setattr(
        cli_agents,
        "run_configured_command",
        lambda *args, **kwargs: {"ok": False, "output": "", "exit_code": 1, "duration_ms": 10, "error": "Command exited with code 1"},
    )
    provider = {"id": "prov-opencode", "kind": "opencode", "config": {}}
    result = cli_agents.consultant_review(provider=provider, model="opencode-go/muse-ember-1.1", prompt="review", timeout=45)
    assert result["ok"] is False
    assert result["text"] == ""
    assert "code 1" in result["error"]


def test_karen_accepts_opencode_consultant_muse_ember_and_keeps_guidance_hidden(client, sample_project, monkeypatch) -> None:
    store = client.app.state.store
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(cli_agents, "resolve_executable", lambda _provider: "opencode")
    monkeypatch.setattr(
        cli_agents,
        "detect",
        lambda _provider: {"available": True, "executable": "opencode", "version": "test", "detail": "", "subagent_visibility": "unavailable"},
    )

    def fake_run(command, prompt, *, cwd=None, timeout=120, max_output=4_000_000, env_overrides=None, idle_timeout=None, on_event=None, cancel_event=None, **kwargs):
        calls.append({"command": list(command), "prompt": prompt, "cwd": cwd, "timeout": timeout, "env_overrides": dict(env_overrides or {}), "idle_timeout": idle_timeout})
        if "opencode-go/muse-ember-1.1" in command:
            return {
                "ok": True,
                "output": _consultant_events("- RISK: confirm the live model response\n- CHECK: keep guidance hidden"),
                "exit_code": 0,
                "duration_ms": 120,
                "error": "",
            }
        return {
            "ok": True,
            "output": _consultant_events("پاسخ اصلی کارن", session="ses_main", tokens={"input": 500, "output": 12, "reasoning": 0, "cache": {"read": 0, "write": 0}}),
            "exit_code": 0,
            "duration_ms": 130,
            "error": "",
        }

    monkeypatch.setattr(cli_agents, "run_configured_command", fake_run)

    response = client.patch(
        "/api/agents/agt_karen",
        json={"consultant": {"enabled": True, "provider_id": "prov-opencode", "model": "opencode-go/muse-ember-1.1"}},
    )
    assert response.status_code == 200, response.text
    karen = response.json()
    consultant = karen["config"]["consultant"]
    assert consultant["enabled"] is True
    assert consultant["provider_id"] == "prov-opencode"
    assert consultant["model"] == "opencode-go/muse-ember-1.1"
    assert consultant["max_tokens"] == 220
    assert consultant["timeout_seconds"] == 60
    assert karen["super_agent"] is True
    assert karen["brain_provider_id"] == "prov-opencode"

    # 0.3.0: every connected model provider (including Claude Code / Codex) can be chosen for consultant.
    other = client.patch(
        "/api/agents/agt_karen",
        json={"consultant": {"enabled": True, "provider_id": "prov-claude", "model": "claude-haiku"}},
    )
    assert other.status_code == 200, other.text
    assert other.json()["config"]["consultant"]["provider_id"] == "prov-claude"
    assert other.json()["config"]["consultant"]["model"] == "claude-haiku"
    restored = client.patch(
        "/api/agents/agt_karen",
        json={"consultant": {"enabled": True, "provider_id": "prov-opencode", "model": "opencode-go/muse-ember-1.1"}},
    )
    assert restored.status_code == 200, restored.text

    project = client.post("/api/projects", json={"name": "Muse Consultant", "path": str(sample_project)}).json()
    room = client.post(
        f"/api/projects/{project['id']}/rooms",
        json={"name": "Muse room", "kind": "team", "category": "Engineering", "agent_ids": ["agt_karen"]},
    ).json()
    posted = client.post(
        f"/api/rooms/{room['id']}/messages",
        json={"content": "لطفاً یک نظر کوتاه دربارهٔ معماری بده", "recipient_id": "agt_karen", "dispatch": False},
    ).json()
    replies = store.dispatch_message(posted["id"])
    assert replies, "Karen produced no reply"
    reply = replies[0]
    assert "پاسخ اصلی کارن" in reply["content"]
    assert "RISK:" not in reply["content"]

    consultant_calls = [call for call in calls if "opencode-go/muse-ember-1.1" in call["command"]]
    assert len(consultant_calls) == 1
    command = consultant_calls[0]["command"]
    assert command[:8] == ["opencode", "--standalone", "run", "--format", "json", "--agent", "consultant-lite", "--archived"]
    assert "--auto" not in command
    assert "--session" not in command
    assert command[command.index("--model") + 1] == "opencode-go/muse-ember-1.1"
    assert consultant_calls[0]["timeout"] == 60
    assert "silent consultant" in consultant_calls[0]["prompt"]
    assert Path(consultant_calls[0]["cwd"]).name == "cwd"
    assert consultant_calls[0]["cwd"] != str(sample_project)
    assert "consultant-lite" in consultant_calls[0]["env_overrides"]["OPENCODE_CONFIG_CONTENT"]

    main_calls = [call for call in calls if call is not consultant_calls[0]]
    assert main_calls, "Main Karen call was not made"
    assert "Silent consultant guidance" in main_calls[-1]["prompt"]
    assert "- RISK: confirm the live model response" in main_calls[-1]["prompt"]

    artifact = reply["artifact"]
    evidence = artifact["evidence"]["consultant"]
    assert evidence["used"] is True
    assert evidence["provider_id"] == "prov-opencode"
    assert evidence["model"] == "opencode-go/muse-ember-1.1"
    assert evidence["usage"] == {"prompt_tokens": 1500, "completion_tokens": 100}
    assert "RISK:" not in json.dumps(artifact, ensure_ascii=False)
    assert "Silent consultant guidance" not in json.dumps(artifact, ensure_ascii=False)

    rows = store.db.query("SELECT provider_id, model, input_tokens, output_tokens, cached_tokens, source FROM provider_usage WHERE source = 'consultant'")
    assert len(rows) == 1
    assert rows[0]["provider_id"] == "prov-opencode"
    assert rows[0]["model"] == "opencode-go/muse-ember-1.1"
    assert rows[0]["input_tokens"] == 1500
    assert rows[0]["output_tokens"] == 100
    assert rows[0]["cached_tokens"] == 300
