"""Regression tests for the Dec-29 long-prompt bug report.

A user sent a ~53k-character MASTER SUPER PROMPT to a project team room:
- OpenCode agents failed with WinError 206 (Windows command line too long) because the whole
  prompt was appended as an argv argument; the UI misreported it as "CLI not installed".
- Karen's turn planner used the same argv path, so it silently fell back to the deterministic
  intent parser, which matched "memory" + "list" and the word "Portfolio" inside the brief and
  replied "حافظهٔ پروژهٔ Portfolio خالی است." instead of delegating the build.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest
from studio_backend import agent_team, reply_style
from studio_backend import karen as karen_planner
from studio_backend.adapters import cli_agents
from studio_backend.adapters.base import run_configured_command
from studio_backend.store import KAREN_ID, StudioStore

LONG_PROMPT = "# MASTER SUPER PROMPT\n" + (
    "Build a research-driven quantitative platform with execution, risk controls and tests.\n" * 650
)


def test_stdin_prompt_bypasses_windows_command_line_limit_in_batch_and_stream_modes() -> None:
    prompt = "پروژه " + LONG_PROMPT + "\nEND_MARKER"
    assert len(prompt) > 50_000, "the regression prompt must exceed the Windows argv limit"
    expected_len = len(prompt) + 1  # the helper sends the prompt plus a trailing newline
    code = (
        "import json, sys\n"
        "data = sys.stdin.buffer.read().decode('utf-8')\n"
        "print(json.dumps({'type': 'step_start', 'received': len(data)}), flush=True)\n"
        "print(json.dumps({'type': 'text', 'received': len(data), 'tail': data[-11:]}), flush=True)\n"
    )
    batch = run_configured_command([sys.executable, "-B", "-c", code.replace(", flush=True", "")], prompt, timeout=30, stdin_prompt=True)
    assert batch["ok"] is True, batch
    first = json.loads(batch["output"].splitlines()[0])
    assert first["received"] == expected_len and first["type"] == "step_start"

    events: list[dict[str, Any]] = []
    streamed = run_configured_command([sys.executable, "-B", "-c", code], prompt, timeout=30, on_event=events.append, stdin_prompt=True)
    assert streamed["ok"] is True, streamed
    assert events and events[0]["received"] == expected_len
    assert events[1]["received"] == expected_len
    assert events[1]["tail"].strip() == "END_MARKER"


def test_opencode_builtin_invocation_has_no_prompt_argument_and_respond_uses_stdin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli_agents, "resolve_executable", lambda _provider: "opencode")
    provider = {
        "id": "prov-opencode",
        "kind": "opencode",
        "config": {"default_model": "opencode-go/deepseek-v4.1-flash", "auto_approve": True},
    }
    command = cli_agents.build_invocation(provider, model="opencode-go/deepseek-v4.1-flash")
    assert "{prompt}" not in command, "the prompt must never travel as a command-line argument"
    assert command[:3] == ["opencode", "--standalone", "run"] and "--auto" in command and "--model" in command

    captured: dict[str, Any] = {}
    stream = "\n".join(
        [
            json.dumps({"type": "step_start", "sessionID": "ses_long"}),
            json.dumps({"type": "text", "sessionID": "ses_long", "part": {"type": "text", "text": "long prompt accepted"}}),
            json.dumps(
                {
                    "type": "step_finish",
                    "sessionID": "ses_long",
                    "part": {"type": "step-finish", "tokens": {"input": 10, "output": 3, "cache": {"read": 0, "write": 0}}},
                }
            ),
        ]
    )

    def fake_run(command, prompt, **kwargs):
        captured.update(command=list(command), prompt=prompt, kwargs=kwargs)
        return {"ok": True, "output": stream, "exit_code": 0, "duration_ms": 5, "error": ""}

    monkeypatch.setattr(cli_agents, "run_configured_command", fake_run)
    monkeypatch.setattr(cli_agents, "_warm_server_allowed", lambda: False)
    reply = cli_agents.respond(
        agent={"model": "opencode-go/deepseek-v4.1-flash", "config": {}},
        provider=provider,
        prompt=LONG_PROMPT,
        project_path=None,
    )
    assert reply.ok is True and reply.text == "long prompt accepted", reply
    assert "{prompt}" not in captured["command"]
    assert captured["kwargs"].get("stdin_prompt") is True
    assert captured["prompt"] == LONG_PROMPT


def test_consultant_review_uses_stdin_for_opencode_auxiliary_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli_agents, "resolve_executable", lambda _provider: "opencode")
    captured: dict[str, Any] = {}
    stream = "\n".join(
        [
            json.dumps({"type": "step_start", "sessionID": "ses_cons"}),
            json.dumps({"type": "text", "sessionID": "ses_cons", "part": {"type": "text", "text": "- CHECK: long brief reviewed"}}),
            json.dumps({"type": "step_finish", "sessionID": "ses_cons", "part": {"type": "step-finish", "tokens": {"input": 20, "output": 4}}}),
        ]
    )

    def fake_run(command, prompt, **kwargs):
        captured.update(command=list(command), prompt=prompt, kwargs=kwargs)
        return {"ok": True, "output": stream, "exit_code": 0, "duration_ms": 5, "error": ""}

    monkeypatch.setattr(cli_agents, "run_configured_command", fake_run)
    monkeypatch.setattr(cli_agents, "_warm_server_allowed", lambda: False)
    provider = {"id": "prov-opencode", "kind": "opencode", "config": {"default_model": "opencode-go/deepseek-v4.1-flash"}}
    result = cli_agents.consultant_review(provider=provider, model="opencode-go/deepseek-v4.1-flash", prompt=LONG_PROMPT, timeout=30)
    assert result["ok"] is True and result["text"] == "- CHECK: long brief reviewed", result
    assert "{prompt}" not in captured["command"]
    assert captured["kwargs"].get("stdin_prompt") is True


@pytest.mark.skipif(os.name != "nt", reason="the .cmd wrapper stub is Windows-specific")
def test_opencode_respond_roundtrip_through_a_real_subprocess_with_a_long_prompt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stub = tmp_path / "stub_opencode.py"
    stub.write_text(
        "import json, sys\n"
        "data = sys.stdin.read()\n"
        "sid = 'ses_stub_long'\n"
        "print(json.dumps({'type': 'step_start', 'sessionID': sid}))\n"
        "print(json.dumps({'type': 'text', 'sessionID': sid, 'part': {'type': 'text', 'text': 'LEN=' + str(len(data))}}))\n"
        "print(json.dumps({'type': 'step_finish', 'sessionID': sid, 'part': {'type': 'step-finish', 'tokens': {'input': 10, 'output': 2, 'cache': {'read': 0, 'write': 0}}}}))\n",
        encoding="utf-8",
    )
    wrapper = tmp_path / "opencode.cmd"
    wrapper.write_text(f'@echo off\r\n"{sys.executable}" -B "{stub}" %*\r\n', encoding="utf-8")
    monkeypatch.setattr(cli_agents, "_warm_server_allowed", lambda: False)
    monkeypatch.setattr(cli_agents, "resolve_executable", lambda _provider: str(wrapper))
    monkeypatch.setattr(
        cli_agents,
        "detect",
        lambda _provider: {"available": True, "executable": str(wrapper), "version": "stub", "detail": "", "subagent_visibility": "unavailable"},
    )
    provider = {"id": "prov-opencode", "kind": "opencode", "config": {"executable": str(wrapper), "auto_approve": True}}
    prompt = "P" * 60_000
    reply = cli_agents.respond(agent={"model": "stub-model", "config": {}}, provider=provider, prompt=prompt, project_path=str(tmp_path))
    assert reply.ok is True, reply.text
    assert reply.text.startswith("LEN=") and int(reply.text[4:]) >= 60_000, reply.text
    assert reply.evidence.get("stream_events") == 3


def test_windows_command_line_limit_error_is_not_reported_as_missing_cli() -> None:
    raw = "Could not start command: FileNotFoundError: [WinError 206] The filename or extension is too long"
    fa = reply_style.friendly_failure_text(raw, "fa")
    en = reply_style.friendly_failure_text(raw, "en")
    assert "نصب نیست" not in fa and "پیدا نشد" not in fa and "طولانی" in fa, fa
    assert "not installed" not in en.lower() and "too long" in en.lower(), en
    missing = reply_style.friendly_failure_text(
        "Could not start command: FileNotFoundError: [WinError 2] The system cannot find the file specified", "fa"
    )
    assert "نصب نیست" in missing or "پیدا نشد" in missing, missing


def test_long_and_short_trading_briefs_never_trigger_project_memory_or_portfolio() -> None:
    projects = [
        {"id": "prj_portfolio", "name": "Portfolio", "path": r"C:\Projects\Portfolio"},
        {"id": "prj_quant", "name": "quant_platform", "path": r"C:\Projects\quant_platform"},
    ]
    base = {"projects": projects, "agents": [], "rooms": [], "providers": []}
    brief = (
        "مسیرش خالیه چون این پرامپتی که دادم خودش یه برنامست که باید بسازید دیگه با ایجنت هایی که داری\n"
        "# MASTER SUPER PROMPT\n"
        "## 10. Portfolio & Risk Manager\n"
        "Use batching, caching, and bounded memory and list all trades.\n"
        "# 14. AGENTIC AI RESEARCH SYSTEM\n"
        "Build a multi-agent architecture where agents have distinct responsibilities.\n"
        + "Requirement line with execution, risk and testing details.\n" * 800
    )
    assert len(brief) > 40_000
    plan = karen_planner.parse_intent(brief, **base)
    assert plan["intent"] not in {"memory.list", "project.create"}, plan
    assert plan["actions"] == [], plan

    short = karen_planner.parse_intent("Build a backtest engine with bounded memory and list all trades", **base)
    assert short["intent"] != "memory.list" and short["actions"] == [], short

    legit = karen_planner.parse_intent("حافظهٔ پروژه Portfolio را نشان بده", **base)
    assert legit["intent"] == "memory.list" and legit["actions"][0]["args"]["project_id"] == "prj_portfolio", legit
    legit_en = karen_planner.parse_intent("show project memory", **base)
    assert legit_en["intent"] == "memory.list", legit_en


def test_team_request_survives_long_brief_but_long_spec_alone_is_not_a_team_request() -> None:
    instruction = "مسیرش خالیه چون این پرامپتی که دادم خودش یه برنامست که باید بسازید دیگه با ایجنت هایی که داری\n"
    spec = (
        "# MASTER SUPER PROMPT\n"
        + ("Build an execution engine with risk controls and tests.\n" * 500)
        + "\n# 14. AGENTIC AI RESEARCH SYSTEM\nBuild a multi-agent architecture where agents have distinct responsibilities.\n"
    )
    assert agent_team.explicit_team_request(instruction + spec), "the instruction at the start must still count"
    assert not agent_team.explicit_team_request(spec), "multi-agent wording inside a spec body must not start a team run"
    assert agent_team.explicit_team_request("با ایجنت‌هایی که داری این پروژه را کامل کن")
    assert agent_team.explicit_team_request("build this project with the agents you have")


def test_karen_turn_plan_keeps_team_mode_for_long_message_with_explicit_team_instruction(
    store: StudioStore, sample_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = store.create_project({"name": "Quant", "path": str(sample_project)})
    back = store.create_agent(
        {"name": "Backend Dev", "role": "Backend Developer", "provider_id": "prov-openai", "engine": "openai-compatible", "model": "gpt-4.1-mini"}
    )
    room = store.create_room(
        project["id"], {"name": "creation room", "kind": "team", "category": "General", "agent_ids": [KAREN_ID, back["id"]]}
    )
    monkeypatch.setenv("STUDIO_KAREN_AI_FIRST", "1")
    monkeypatch.setattr(
        store, "_karen_brain", lambda agent: ({"id": "prov_stub", "name": "Stub", "kind": "openai-compatible"}, "stub-model", "")
    )
    team_answer = json.dumps(
        {"mode": "team", "team": {"agents": ["Backend Dev"], "brief": "build it"}, "project_id": project["id"], "reply": ""}
    )
    monkeypatch.setattr(store, "_call_auxiliary_model", lambda **kwargs: {"ok": True, "text": team_answer, "latency_ms": 5})
    content = "مسیرش خالیه چون این پرامپتی که دادم خودش یه برنامست که باید بسازید دیگه با ایجنت هایی که داری\n" + LONG_PROMPT
    plan = store._karen_turn_plan(store.get_room(room["id"]), project, {"content": content, "id": "m1"})
    assert plan is not None and plan["mode"] == "team", plan
    assert plan["team"]["agent_ids"] == [back["id"]], plan
