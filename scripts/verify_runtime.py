"""Verify the frozen Studio runtime: CLI, MCP 35 tools (incl. anti-slop), ERE/PEIG/graph, real tool call, serve/UI."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
def _runtime_exe() -> Path:
    for candidate in (
        ROOT / "runtime-dist" / "neuroforge-studio-runtime" / "neuroforge-studio-runtime.exe",
        ROOT / "runtime-dist" / "neuroforge-studio-runtime.exe",
    ):
        if candidate.is_file():
            return candidate
    return ROOT / "runtime-dist" / "neuroforge-studio-runtime" / "neuroforge-studio-runtime.exe"

EXE = _runtime_exe()
OUT = ROOT / "docs" / "evidence" / "runtime-verification.json"


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def runtime_env() -> dict[str, str]:
    tmp = ROOT / "build" / "runtime-tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["TEMP"] = env["TMP"] = env["TMPDIR"] = str(tmp)
    env["STUDIO_VOICE_AUTO_DOWNLOAD"] = "0"
    env["STUDIO_WHISPER_TURBO_AUTO"] = "0"
    return env


def run_cli(*args: str, timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run([str(EXE), *args], capture_output=True, timeout=timeout, env=runtime_env())


def kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is None and os.name == "nt":
        subprocess.run(["taskkill", "/pid", str(proc.pid), "/T", "/F"], capture_output=True, timeout=15)


def main() -> int:
    report: dict = {"ok": False, "checks": {}, "errors": []}
    if not EXE.is_file():
        report["errors"].append(f"runtime exe not found: {EXE}")
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=2))
        return 1
    project = Path(tempfile.mkdtemp(prefix="nf-runtime-verify-proj-"))
    (project / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a - b\n", encoding="utf-8")
    data_dir = Path(tempfile.mkdtemp(prefix="nf-runtime-verify-data-"))
    proc: subprocess.Popen | None = None
    try:
        version = run_cli("version", timeout=60)
        report["checks"]["version"] = version.returncode == 0 and version.stdout.decode("utf-8", "replace").strip() == "2.0.0-beta.1"
        assist_proc = run_cli("cli", "assist", "--json", timeout=120)
        assist = json.loads(assist_proc.stdout.decode("utf-8", "replace")) if assist_proc.returncode == 0 else {}
        report["checks"]["engine_identity"] = assist.get("identity") == "AI-First, NeuroForge-Assisted" and assist.get("cognitive_sovereignty") == "COGNITIVE_SOVEREIGNTY"
        report["engine"] = {"identity": assist.get("identity"), "version": assist.get("engine_version") or assist.get("version"), "decision_authority": assist.get("decision_authority")}

        persian_request = "سلام، این پروژه را بررسی کن و نقشه راه بده"
        persian_plan = run_cli("cli", "plan", "--json", "--project", str(project), "--", persian_request, timeout=180)
        persian_data = {}
        if persian_plan.returncode == 0:
            try:
                persian_data = json.loads(persian_plan.stdout.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                persian_data = {}
        persian_goal = str((persian_data.get("blueprint") or {}).get("goal") or persian_data.get("request") or "")
        report["checks"]["cli_plan_persian_json"] = (
            persian_plan.returncode == 0
            and "charmap" not in persian_plan.stderr.decode("utf-8", "replace")
            and persian_goal.startswith("سلام")
        )

        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "runtime-verify", "version": "1.0"}}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "analyze", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "ere", "arguments": {"action": "inventory"}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "gvei", "arguments": {"action": "engines"}}},
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "gpci", "arguments": {"action": "discover", "request": "بازی موبایل پازل بدون دیالوگ"}}},
            {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "qep", "arguments": {"action": "contract", "task": "Add rate limiting to the login API endpoint with tests"}}},
            {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "antislop", "arguments": {"action": "rules"}}},
        ]
        payload = ("\n".join(json.dumps(m) for m in messages) + "\n").encode("utf-8")
        mcp = subprocess.run([str(EXE), "mcp", "--project", str(project)], input=payload, capture_output=True, timeout=180, cwd=str(project), env=runtime_env())
        lines = [json.loads(line) for line in mcp.stdout.decode("utf-8", "replace").splitlines() if line.strip()]
        by_id = {item.get("id"): item for item in lines}
        tools = [tool["name"] for tool in by_id.get(2, {}).get("result", {}).get("tools", [])]
        call = by_id.get(3, {}).get("result", {})
        call_text = ((call.get("content") or [{}])[0]).get("text", "")
        ere_call = by_id.get(4, {}).get("result", {})
        ere_call_text = ((ere_call.get("content") or [{}])[0]).get("text", "")
        gvei_call = (by_id.get(5, {}).get("result", {}).get("content") or [{}])[0].get("text", "")
        gpci_call = (by_id.get(6, {}).get("result", {}).get("content") or [{}])[0].get("text", "")
        qep_call = (by_id.get(7, {}).get("result", {}).get("content") or [{}])[0].get("text", "")
        antislop_call = (by_id.get(8, {}).get("result", {}).get("content") or [{}])[0].get("text", "")
        report["checks"]["mcp_stdio_35_tools"] = mcp.returncode == 0 and len(tools) == 35 and {"plan", "analyze", "impact", "verify", "dsi", "pesm", "aeaf", "pxi", "ere", "peig", "csae", "cei", "gvei", "gpci", "qep", "antislop", "graph", "git", "observe", "trust", "twin", "knowledge", "repro", "arch", "econ"}.issubset(tools)
        report["checks"]["mcp_antislop_tool_call"] = by_id.get(8, {}).get("result", {}).get("isError") is False and '"domain": "NF-24"' in antislop_call and "miqdadbadjuber/anti-slop" in antislop_call and '"AS-01"' in antislop_call
        report["checks"]["mcp_gvei_tool_call"] = by_id.get(5, {}).get("result", {}).get("isError") is False and '"domain": "GVEI"' in gvei_call
        report["checks"]["mcp_gpci_tool_call"] = by_id.get(6, {}).get("result", {}).get("isError") is False and '"domain": "GPCI"' in gpci_call and '"genre": "puzzle"' in gpci_call and '"mobile"' in gpci_call
        report["checks"]["mcp_qep_tool_call"] = by_id.get(7, {}).get("result", {}).get("isError") is False and '"contract_fingerprint"' in qep_call and '"workload_invariant": true' in qep_call
        report["checks"]["mcp_real_tool_call"] = call.get("isError") is False and '"stats"' in call_text
        report["checks"]["mcp_ere_tool_call"] = ere_call.get("isError") is False and '"api_contracts"' in ere_call_text and '"deployment"' in ere_call_text
        report["mcp"] = {"tools": sorted(tools), "analyze_json_chars": len(call_text), "ere_json_chars": len(ere_call_text), "gvei_json_chars": len(gvei_call), "gpci_json_chars": len(gpci_call), "qep_json_chars": len(qep_call)}

        ere_cli = run_cli("cli", "ere", "inventory", "--json", "--project", str(project), timeout=120)
        try:
            ere_cli_data = json.loads(ere_cli.stdout.decode("utf-8", "replace")) if ere_cli.returncode == 0 else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            ere_cli_data = {}
        report["checks"]["frozen_ere_cli"] = ere_cli.returncode == 0 and bool(ere_cli_data.get("ok")) and "api_contracts" in ere_cli_data and "deployment" in ere_cli_data
        ere_plan = run_cli("cli", "plan", "--json", "--project", str(project), "--", "Plan an API response contract migration with rollback and deprecation", timeout=180)
        try:
            ere_plan_data = json.loads(ere_plan.stdout.decode("utf-8", "replace")) if ere_plan.returncode == 0 else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            ere_plan_data = {}
        ere_block = ere_plan_data.get("ere") if isinstance(ere_plan_data.get("ere"), dict) else {}
        report["checks"]["frozen_ere_planner_block"] = ere_plan.returncode == 0 and bool(ere_block.get("available")) and "ere" in str(ere_block.get("command")) and ere_block.get("route_card") == "17_evolution_release_engineering/CONTEXT.md"

        port = free_port()
        (ROOT / "build").mkdir(exist_ok=True)
        log = open(ROOT / "build" / "runtime-serve-verify.log", "wb")
        proc = subprocess.Popen([str(EXE), "serve", "--port", str(port), "--token", "runtime-verify", "--data-dir", str(data_dir), "--static-dir", str(ROOT / "desktop" / "frontend" / "dist")], stdout=log, stderr=subprocess.STDOUT, env=runtime_env())
        health = {}
        for _ in range(200):
            if proc.poll() is not None:
                break
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2) as response:
                    if response.status == 200:
                        health = json.loads(response.read().decode("utf-8"))
                        break
            except Exception:
                time.sleep(0.25)
        report["checks"]["frozen_serve_health"] = health.get("status") == "ok" and health.get("neuroforge_version") == "2.0.0-beta.1"
        if report["checks"]["frozen_serve_health"]:
            req = urllib.request.Request(f"http://127.0.0.1:{port}/api/runtime/info", headers={"X-Studio-Token": "runtime-verify"})
            with urllib.request.urlopen(req, timeout=10) as response:
                info = json.loads(response.read().decode("utf-8"))
            report["checks"]["frozen_runtime_mode"] = info["runtime"]["frozen"] is True and info["neuroforge"]["source"] == "bundled-runtime" and info["neuroforge"]["version"] == "2.0.0-beta.1"
            report["checks"]["frozen_mcp_command"] = info["integrations"]["mcp_command"]["args"][0] == "mcp" and info["integrations"]["tool_count"] == 35
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as response:
                html = response.read().decode("utf-8", "replace")
            report["checks"]["static_ui_served"] = response.status == 200 and "NeuroForge Studio" in html
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/mobile/", timeout=5) as response:
                mobile_html = response.read().decode("utf-8", "replace")
            report["checks"]["static_mobile_pwa_served"] = response.status == 200 and "NeuroForge Mobile" in mobile_html
            voice_req = urllib.request.Request(f"http://127.0.0.1:{port}/api/voice/status", headers={"X-Studio-Token": "runtime-verify"})
            with urllib.request.urlopen(voice_req, timeout=10) as response:
                voice = json.loads(response.read().decode("utf-8"))
            whisper = (voice.get("stt") or {}).get("whisper") or {}
            report["checks"]["voice_engines_loaded"] = voice["stt"]["engine_installed"] is True and voice["tts"]["engine"] == "edge-tts" and len(voice["tts"]["voices"]) >= 6 and (str(voice["stt"]["engine"]).startswith("faster-whisper") or voice["stt"]["engine"] == "vosk-local")
            report["checks"]["voice_whisper_bundled"] = bool(whisper.get("available")) and bool(whisper.get("bundled")) and str(voice["stt"]["engine"]).startswith("faster-whisper") and "base" in (whisper.get("bundled_models") or []) and "small" in (whisper.get("bundled_models") or []) and "faster-whisper-small" == str(voice["stt"]["engine"])
            report["voice"] = {"stt_engine": voice["stt"]["engine"], "stt_engine_installed": voice["stt"]["engine_installed"], "tts_engine": voice["tts"]["engine"], "voices": len(voice["tts"]["voices"]), "whisper": whisper}
            report["runtime_info"] = {"version": info["neuroforge"]["version"], "source": info["neuroforge"]["source"], "tools": info["integrations"]["tool_count"]}
        log.close()
        report["ok"] = all(report["checks"].values()) and not report["errors"]
    except Exception as exc:
        report["errors"].append(f"{type(exc).__name__}: {exc}")
    finally:
        if proc is not None:
            kill_tree(proc)
            try:
                proc.wait(timeout=8)
            except Exception:
                pass
        shutil.rmtree(project, ignore_errors=True)
        shutil.rmtree(data_dir, ignore_errors=True)
        shutil.rmtree(ROOT / "build" / "runtime-tmp", ignore_errors=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
