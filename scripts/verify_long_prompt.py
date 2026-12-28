"""End-to-end verification for long prompts (the Dec-29 Windows command-line limit bug).

Starts a clean Studio runtime (source or a frozen exe) on a temporary data dir with a
stub OpenCode CLI that reads the prompt from stdin. It then drives the real HTTP API:

1. Karen's turn planner must receive the 50k+ character brief over stdin, choose team mode,
   the four room specialists must each receive the full brief over stdin, and Karen must
   synthesize their replies without any "CLI not installed" or "Portfolio memory" reply.
2. Directly mentioning four specialists with a 50k+ character brief must make all four
   answer (each CLI process launched without exceeding the Windows command-line limit).

No live data is touched: everything happens in build/long-prompt-verify.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
WORK_ROOT = ROOT / "build" / "long-prompt-verify"
TOKEN = "long-prompt-verify"
TEAM_NAMES = ["Backend Dev", "Frontend Dev", "UI/UX Designer", "QA Engineer"]

STUB_TEMPLATE = r'''import json, sys, uuid
from pathlib import Path

LOG_DIR = Path(__LOG_DIR__)
TEAM_NAMES = __TEAM_NAMES__

def emit(obj):
    print(json.dumps(obj, ensure_ascii=False), flush=True)

if "--version" in sys.argv:
    print("opencode 2.6.6-stub")
    sys.exit(0)

prompt = sys.stdin.buffer.read().decode("utf-8", errors="replace")
if "KAREN_TURN_PLANNER" in prompt:
    kind = "planner"
    text = json.dumps({
        "mode": "team",
        "team": {"agents": TEAM_NAMES, "brief": "Build the complete quantitative research and trading platform in milestones.", "tasks": {}},
        "project_id": "",
        "reply": "",
    }, ensure_ascii=False)
elif "Team synthesis" in prompt or "جمع‌بندی تیم" in prompt:
    kind = "synthesis"
    text = "جمع‌بندی کارن: هر چهار متخصص پیام را کامل دریافت کردند و گزارش دادند."
elif "Team delegation from Karen" in prompt or "واگذاری کار تیمی" in prompt:
    kind = "delegation"
    text = "دریافت شد: پیام طولانی کامل از stdin رسید.\nRESULT: received\nFILES: none\nCHECKS: none\nBLOCKER: none"
else:
    kind = "direct"
    text = "دریافت شد: پیام طولانی کامل از stdin رسید.\nRESULT: received\nFILES: none\nCHECKS: none\nBLOCKER: none"
(LOG_DIR / (uuid.uuid4().hex + ".json")).write_text(
    json.dumps({"kind": kind, "chars": len(prompt), "head": prompt[:120]}, ensure_ascii=False), encoding="utf-8"
)
sid = "ses_stub_" + uuid.uuid4().hex[:8]
emit({"type": "step_start", "sessionID": sid, "part": {"type": "step-start"}})
emit({"type": "text", "sessionID": sid, "part": {"type": "text", "text": text}})
emit({"type": "step_finish", "sessionID": sid, "part": {"type": "step-finish", "tokens": {"input": 120, "output": 30, "cache": {"read": 0, "write": 0}}}})
'''


def free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = int(sock.getsockname()[1])
    sock.close()
    return port


def kill_tree(proc: subprocess.Popen | None) -> None:
    if proc is None:
        return
    if proc.poll() is None and os.name == "nt":
        subprocess.run(["taskkill", "/pid", str(proc.pid), "/T", "/F"], capture_output=True, timeout=15)
    if proc.poll() is None:
        try:
            proc.kill()
        except Exception:
            pass


def api(port: int, path: str, method: str = "GET", payload: dict[str, Any] | None = None, timeout: int = 60) -> Any:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=data,
        method=method,
        headers={"X-Studio-Token": TOKEN, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def start_server(command: list[str], port: int, env: dict[str, str], log_path: Path) -> subprocess.Popen:
    log = open(log_path, "wb")
    proc = subprocess.Popen(command, cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT)
    deadline = time.time() + 90
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"server exited early (rc={proc.returncode}); see {log_path}")
        try:
            health = api(port, "/api/health", timeout=2)
            if health.get("status") == "ok":
                return proc
        except Exception:
            time.sleep(0.25)
    kill_tree(proc)
    raise RuntimeError(f"server did not become healthy; see {log_path}")


def read_stub_logs(log_dir: Path) -> dict[str, dict[str, Any]]:
    return {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in log_dir.glob("*.json")}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runtime", default="", help="Frozen neuroforge-studio-runtime.exe; omit to run from source.")
    parser.add_argument("--evidence-out", default="", help="Optional path to write the JSON evidence.")
    args = parser.parse_args()

    python = ROOT / ".venv" / "Scripts" / "python.exe"
    if not python.is_file():
        python = Path(sys.executable)
    wrapper = WORK_ROOT / "stub-opencode.cmd"
    stub = WORK_ROOT / "stub_opencode.py"
    log_dir = WORK_ROOT / "stub-calls"
    data_dir = WORK_ROOT / "data"
    project_dir = WORK_ROOT / "quant_long_prompt_verify"
    if WORK_ROOT.exists():
        shutil.rmtree(WORK_ROOT, ignore_errors=True)
    for folder in (log_dir, data_dir, project_dir, WORK_ROOT / "tmp"):
        folder.mkdir(parents=True, exist_ok=True)
    (project_dir / "README.md").write_text("# quant long prompt verification\n", encoding="utf-8")

    stub.write_text(
        STUB_TEMPLATE.replace("__LOG_DIR__", repr(str(log_dir))).replace("__TEAM_NAMES__", json.dumps(TEAM_NAMES)),
        encoding="utf-8",
    )
    wrapper.write_text(f'@echo off\r\n"{python}" -X utf8 -B "{stub}" %*\r\n', encoding="utf-8")

    static_dir = ROOT / "desktop" / "frontend" / "dist"
    runtime = Path(args.runtime).resolve() if args.runtime else None

    def command(port: int) -> list[str]:
        base = [str(runtime), "serve"] if runtime else [str(python), "-m", "studio_backend", "serve"]
        return base + ["--port", str(port), "--token", TOKEN, "--data-dir", str(data_dir), "--static-dir", str(static_dir)]

    env = os.environ.copy()
    env.update(
        {
            "STUDIO_OPENCODE_WARM": "0",
            "STUDIO_KAREN_AI_FIRST": "1",
            "STUDIO_REMOTE_DISABLE": "1",
            "STUDIO_SCHEDULER_DISABLE": "1",
            "STUDIO_VOICE_AUTO_DOWNLOAD": "0",
            "STUDIO_WHISPER_TURBO_AUTO": "0",
            "TEMP": str(WORK_ROOT / "tmp"),
            "TMP": str(WORK_ROOT / "tmp"),
            "TMPDIR": str(WORK_ROOT / "tmp"),
        }
    )
    if not runtime:
        env["PYTHONPATH"] = str(ROOT / "backend")
        sibling = ROOT.parent / "NeuroForge-v2"
        if sibling.is_dir():
            env.setdefault("NEUROFORGE_SOURCE", str(sibling))

    report: dict[str, Any] = {"ok": False, "checks": {}, "errors": [], "notes": {}}
    proc: subprocess.Popen | None = None
    try:
        # First boot creates the database and seeded providers; then point OpenCode at the stub CLI.
        port = free_port()
        proc = start_server(command(port), port, env, WORK_ROOT / "server-bootstrap.log")
        kill_tree(proc)
        proc = None
        time.sleep(0.5)
        db_path = data_dir / "studio.db"
        con = sqlite3.connect(db_path)
        patched = 0
        for provider_id, config_json in con.execute("SELECT id, config_json FROM providers WHERE kind = 'opencode'").fetchall():
            config = json.loads(config_json or "{}")
            config.update({"executable": str(wrapper), "command": [], "auto_command": True, "auto_approve": True, "timeout_seconds": 120})
            config.setdefault("default_model", "opencode-go/deepseek-v4.1-flash")
            con.execute("UPDATE providers SET config_json = ?, status = 'available' WHERE id = ?", (json.dumps(config, ensure_ascii=False), provider_id))
            patched += 1
        karen_row = con.execute("SELECT config_json FROM agents WHERE id = 'agt_karen'").fetchone()
        if karen_row:
            karen_cfg = json.loads(karen_row[0] or "{}")
            karen_cfg["consultant"] = {**(karen_cfg.get("consultant") or {}), "enabled": False}
            karen_cfg["prompt_enhancer"] = {**(karen_cfg.get("prompt_enhancer") or {}), "enabled": False}
            con.execute("UPDATE agents SET config_json = ? WHERE id = 'agt_karen'", (json.dumps(karen_cfg, ensure_ascii=False),))
        con.commit()
        con.close()
        report["checks"]["stub_provider_configured"] = patched >= 1

        port = free_port()
        proc = start_server(command(port), port, env, WORK_ROOT / "server.log")
        api(port, "/api/settings", "PATCH", {"workspace_root": str(WORK_ROOT / "workspace")})
        project = api(port, "/api/projects", "POST", {"name": "quant_long_prompt_verify", "path": str(project_dir)})
        agents: dict[str, dict[str, Any]] = {}
        for name, role in (("Backend Dev", "Backend Developer"), ("Frontend Dev", "Frontend Developer"), ("UI/UX Designer", "UI/UX Designer"), ("QA Engineer", "QA Engineer")):
            agents[name] = api(
                port,
                "/api/agents",
                "POST",
                {"name": name, "role": role, "provider_id": "prov-opencode", "engine": "opencode", "model": "opencode-go/deepseek-v4.1-flash"},
            )
        room = api(
            port,
            f"/api/projects/{project['id']}/rooms",
            "POST",
            {"name": "creation room", "kind": "team", "category": "General", "agent_ids": ["agt_karen", *[item["id"] for item in agents.values()]]},
        )
        report["checks"]["room_ready"] = len(room.get("agents") or []) == 5

        brief = (
            "مسیرش خالیه چون این پرامپتی که دادم خودش یه برنامست که باید بسازید دیگه با ایجنت هایی که داری\n"
            "# MASTER SUPER PROMPT\n"
            "# Institutional-Grade Quantitative Trading, Research & Agentic Intelligence Platform\n"
            "## 10. Portfolio & Risk Manager\nUse batching, caching, and bounded memory and list all trades.\n"
            "# 14. AGENTIC AI RESEARCH SYSTEM\nBuild a multi-agent architecture where agents have distinct responsibilities.\n"
            + "Requirement: build, test, and verify the execution platform with risk controls.\n" * 700
        )
        direct_brief = (
            "@Backend Dev @Frontend Dev @UI/UX Designer @QA Engineer\n"
            "# MASTER SUPER PROMPT\n"
            "## Portfolio & Risk Manager: bounded memory and list all trades.\n"
            + "Requirement: build, test, and verify the execution platform with risk controls.\n" * 12
            + "Build a multi-agent architecture where agents have distinct responsibilities.\n"
            + "Requirement: build, test, and verify the execution platform with risk controls.\n" * 700
        )

        def send_and_wait(content: str, label: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, dict[str, Any]]]:
            before_messages = {item["id"] for item in api(port, f"/api/rooms/{room['id']}/messages?limit=200")}
            before_runs = {item["id"] for item in api(port, f"/api/runs?room_id={room['id']}&limit=50")}
            before_calls = read_stub_logs(log_dir)
            api(port, f"/api/rooms/{room['id']}/messages", "POST", {"content": content, "recipient_id": "all"})
            deadline = time.time() + 180
            new_runs: list[dict[str, Any]] = []
            while time.time() < deadline:
                runs = api(port, f"/api/runs?room_id={room['id']}&limit=30")
                new_runs = [item for item in runs if item["id"] not in before_runs]
                if new_runs and all(str(item.get("status")) in {"completed", "failed", "cancelled"} for item in new_runs):
                    break
                time.sleep(0.5)
            else:
                raise TimeoutError(f"{label}: runs did not finish: {new_runs}")
            time.sleep(0.8)
            messages = api(port, f"/api/rooms/{room['id']}/messages?limit=200")
            new_messages = [item for item in messages if item["id"] not in before_messages]
            all_calls = read_stub_logs(log_dir)
            new_calls = {key: value for key, value in all_calls.items() if key not in before_calls}
            return new_runs, new_messages, new_calls

        # 1) Karen leads a team run for the pasted spec (planner + 4 specialists + synthesis all over stdin).
        runs, messages, calls = send_and_wait(brief, "team")
        texts = [str(item.get("content") or "") for item in messages if item.get("sender_type") == "agent"]
        report["checks"]["team_run_completed"] = bool(runs) and all(item.get("status") == "completed" for item in runs)
        report["checks"]["team_planner_over_stdin"] = sum(1 for item in calls.values() if item["kind"] == "planner") == 1 and all(item["chars"] > 32767 for item in calls.values() if item["kind"] == "planner")
        report["checks"]["team_four_specialists_received_long_prompt"] = sum(1 for item in calls.values() if item["kind"] == "delegation" and item["chars"] > 32767) == 4
        report["checks"]["team_synthesis_over_stdin"] = sum(1 for item in calls.values() if item["kind"] == "synthesis" and item["chars"] > 32767) == 1
        report["checks"]["team_specialists_replied"] = sum(1 for text in texts if "دریافت شد: پیام طولانی" in text) == 4
        report["checks"]["team_karen_synthesized"] = any("جمع‌بندی کارن" in text for text in texts)
        report["checks"]["team_no_missing_cli_or_portfolio_nonsense"] = not any(("ابزار CLI لازم" in text) or ("Portfolio" in text) for text in texts)
        report["notes"]["team"] = {"runs": [{"id": item["id"], "status": item.get("status"), "summary": item.get("summary")} for item in runs], "messages": [{"sender": item.get("sender_name"), "chars": len(str(item.get("content") or "")), "head": str(item.get("content") or "")[:130]} for item in messages], "calls": calls}

        # 2) Four explicitly mentioned specialists each receive the long brief directly.
        runs2, messages2, calls2 = send_and_wait(direct_brief, "direct")
        texts2 = [str(item.get("content") or "") for item in messages2 if item.get("sender_type") == "agent"]
        report["checks"]["direct_run_completed"] = bool(runs2) and all(item.get("status") == "completed" for item in runs2)
        report["checks"]["direct_all_four_get_long_prompt_over_stdin"] = sum(1 for item in calls2.values() if item["kind"] in {"direct", "delegation"} and item["chars"] > 32767) == 4
        report["checks"]["direct_all_four_replied"] = sum(1 for text in texts2 if "دریافت شد: پیام طولانی" in text) == 4
        report["checks"]["direct_no_missing_cli"] = not any("ابزار CLI لازم" in text for text in texts2)
        report["notes"]["direct"] = {"runs": [{"id": item["id"], "status": item.get("status"), "summary": item.get("summary")} for item in runs2], "messages": [{"sender": item.get("sender_name"), "chars": len(str(item.get("content") or "")), "head": str(item.get("content") or "")[:130]} for item in messages2], "calls": calls2}

        report["ok"] = all(report["checks"].values()) and not report["errors"]
    except Exception as exc:
        report["errors"].append(f"{type(exc).__name__}: {exc}")
    finally:
        kill_tree(proc)
        try:
            if proc is not None:
                proc.wait(timeout=8)
        except Exception:
            pass
    if args.evidence_out:
        out = Path(args.evidence_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
