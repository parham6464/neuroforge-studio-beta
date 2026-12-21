r"""End-to-end browser verification for NeuroForge Studio.

Runs the real backend (frozen runtime when present) serving the production UI,
drives every main page in headless Chromium, checks real agent replies,
approval-gated restore, workflow execution, benchmark, memory, voice text flow
and responsive layout, then writes screenshots and a JSON evidence report.

Run with a Python that has Playwright installed, for example:
  D:\neuroforge\.venv\Scripts\python.exe -X utf8 scripts\ui_verify.py
"""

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

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SCREENSHOTS = ROOT / "docs" / "screenshots"
EVIDENCE = ROOT / "docs" / "evidence" / "ui-verification.json"
LOG_PATH = ROOT / "build" / "ui-verify-backend.log"
FROZEN = ROOT / "runtime-dist" / "neuroforge-studio-runtime.exe"
VENV_PY = ROOT / ".venv" / "Scripts" / "python.exe"
TOKEN = "ui-verify-token"


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def wait_health(port: int, proc: subprocess.Popen, timeout: float = 60.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"backend exited early with {proc.returncode}")
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2) as response:
                if response.status == 200:
                    return
        except Exception:
            time.sleep(0.25)
    raise RuntimeError("backend did not become healthy")


def kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/pid", str(proc.pid), "/T", "/F"], capture_output=True, timeout=15)
    else:
        proc.terminate()


def main() -> int:
    SCREENSHOTS.mkdir(parents=True, exist_ok=True)
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    data_dir = Path(tempfile.mkdtemp(prefix="nf-studio-ui-data-"))
    project_dir = Path(tempfile.mkdtemp(prefix="nf-studio-ui-project-"))
    original_calc = "def add(a: int, b: int) -> int:\n    return a - b\n"
    (project_dir / "calc.py").write_text(original_calc, encoding="utf-8")
    (project_dir / "test_calc.py").write_text("from calc import add\n\n\ndef test_add() -> None:\n    assert add(2, 3) == 5\n", encoding="utf-8")
    (project_dir / "README.md").write_text("# UI verification fixture\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=project_dir, check=True, timeout=20)
    subprocess.run(["git", "config", "user.email", "studio-ui@example.invalid"], cwd=project_dir, check=True)
    subprocess.run(["git", "config", "user.name", "Studio UI Test"], cwd=project_dir, check=True)
    subprocess.run(["git", "add", "."], cwd=project_dir, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "initial"], cwd=project_dir, check=True)

    port = free_port()
    env = os.environ.copy()
    if FROZEN.is_file():
        command = [str(FROZEN), "serve", "--port", str(port), "--token", TOKEN, "--data-dir", str(data_dir), "--static-dir", str(ROOT / "desktop" / "frontend" / "dist")]
        backend_kind = "frozen-runtime"
    else:
        env["PYTHONPATH"] = str(ROOT / "backend")
        env["PYTHONUTF8"] = "1"
        command = [str(VENV_PY), "-m", "studio_backend", "serve", "--port", str(port), "--token", TOKEN, "--data-dir", str(data_dir), "--static-dir", str(ROOT / "desktop" / "frontend" / "dist"), "--neuroforge-source", r"D:\neuroforge"]
        backend_kind = "source-python"
    log = open(LOG_PATH, "wb")
    proc = subprocess.Popen(command, cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT)
    checks: dict[str, bool] = {}
    errors: list[str] = []
    screenshots: list[str] = []

    def shot(page, name: str) -> None:
        path = SCREENSHOTS / name
        page.screenshot(path=str(path), full_page=False)
        screenshots.append(str(path.relative_to(ROOT)).replace("\\", "/"))

    try:
        wait_health(port, proc)
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 920}, accept_downloads=True)
            page = context.new_page()
            page.on("console", lambda msg: errors.append(f"console.{msg.type}: {msg.text}") if msg.type == "error" else None)
            page.on("pageerror", lambda exc: errors.append(f"pageerror: {exc}"))
            base = f"http://127.0.0.1:{port}/?token={TOKEN}"
            page.goto(base, wait_until="networkidle")
            page.get_by_role("heading", name="Command center").wait_for(timeout=20000)
            checks["dashboard"] = True
            shot(page, "01-dashboard.png")

            # Projects: open folder, verify card, export .nfproject
            page.get_by_role("button", name="Projects", exact=True).first.click()
            page.get_by_role("button", name="Open project folder").first.click()
            dialog = page.get_by_role("dialog")
            dialog.locator("input[aria-label='Project folder path']").fill(str(project_dir))
            dialog.locator("input[placeholder='My project']").fill("UI Demo")
            dialog.locator("textarea").fill("End-to-end browser verification project")
            dialog.get_by_role("button", name="Open project").click()
            dialog.wait_for(state="hidden", timeout=15000)
            page.locator("h2.card-title", has_text="UI Demo").first.wait_for(timeout=15000)
            with page.expect_download(timeout=15000) as download_info:
                page.locator(".card", has_text="UI Demo").first.get_by_role("button", name="Export .nfproject").click()
            download = download_info.value
            export_path = Path(tempfile.mkdtemp(prefix="nf-studio-export-")) / download.suggested_filename
            download.save_as(str(export_path))
            exported = json.loads(export_path.read_text(encoding="utf-8"))
            checks["project_export_nfproject"] = exported.get("schema") == "nfproject/v1" and exported.get("project", {}).get("name") == "UI Demo"
            shot(page, "02-projects.png")

            # Shared chat: create room, real multi-agent replies, cross-agent review
            page.get_by_role("button", name="Shared chat", exact=True).first.click()
            page.get_by_role("heading", name="Create the first room").wait_for(timeout=10000)
            page.get_by_role("button", name="New team room").click()
            dialog = page.get_by_role("dialog")
            dialog.locator("input[placeholder='Payments & transactions']").fill("Engineering Room")
            dialog.locator("input[placeholder='src/payments/views.py, README.md']").fill("calc.py")
            dialog.get_by_role("button", name="Create room").click()
            dialog.wait_for(state="hidden", timeout=10000)
            page.locator(".chat-head-title", has_text="Engineering Room").wait_for(timeout=10000)
            page.locator("textarea[aria-label='Message']").fill("Plan a safe fix for the calculation bug in calc.py.")
            page.get_by_role("button", name="Send", exact=True).click()
            page.locator(".msg").nth(3).wait_for(timeout=60000)
            senders = [page.locator(".msg .msg-sender").nth(i).inner_text() for i in range(page.locator(".msg").count())]
            checks["shared_chat_real_agents"] = senders[:4] == ["You", "NeuroForge Core", "NeuroForge Reviewer", "NeuroForge Scout"]
            page.locator(".msg.agent").first.get_by_role("button", name="Request cross-agent review").click()
            dialog = page.get_by_role("dialog")
            dialog.get_by_role("button", name="Request review").click()
            dialog.wait_for(state="hidden", timeout=10000)
            page.locator(".msg").nth(4).wait_for(timeout=60000)
            checks["cross_agent_review"] = page.locator(".msg").count() >= 5
            shot(page, "03-shared-chat.png")

            # AI Hub: real connection test, integration config, OS vault key flow with cleanup
            page.get_by_role("button", name="Universal AI Hub", exact=True).first.click()
            page.get_by_role("heading", name="Universal AI Hub").wait_for(timeout=10000)
            page.locator(".provider-card", has_text="NeuroForge Engine").get_by_role("button", name="Test connection").click()
            page.locator(".toast", has_text="connection OK").wait_for(timeout=15000)
            checks["provider_connection_test"] = True
            snippet = page.locator("pre.code-block").last.inner_text()
            checks["mcp_integration_config"] = "neuroforge" in snippet and "mcp" in snippet
            shot(page, "04-ai-hub.png")
            page.get_by_role("button", name="Add provider").click()
            dialog = page.get_by_role("dialog")
            dialog.locator("input[placeholder='My OpenAI-compatible gateway']").fill("UI Mock API")
            dialog.locator("input[placeholder='https://api.example.com/v1']").fill("http://127.0.0.1:9/v1")
            dialog.get_by_role("button", name="Add provider").click()
            dialog.wait_for(state="hidden", timeout=10000)
            mock_card = page.locator(".provider-card", has_text="UI Mock API")
            mock_card.wait_for(timeout=10000)
            mock_card.get_by_role("button", name="Set API key").click()
            dialog = page.get_by_role("dialog")
            dialog.locator("input[type='password']").fill("ui-dummy-not-a-real-key-value")
            dialog.get_by_role("button", name="Store in OS vault").click()
            dialog.wait_for(state="hidden", timeout=10000)
            mock_card.get_by_text("key in vault").wait_for(timeout=10000)
            checks["os_vault_key_ui"] = True
            mock_card.locator("button[aria-label='Delete UI Mock API']").click()
            mock_card.wait_for(state="detached", timeout=10000)
            checks["provider_cleanup"] = True

            # Agent Control Center: direct message to real Core agent
            page.get_by_role("button", name="Agent Control", exact=True).first.click()
            page.get_by_role("heading", name="Agent Control Center").wait_for(timeout=10000)
            core_card = page.locator(".agent-card", has_text="NeuroForge Core").first
            core_card.get_by_role("button", name="Direct message").first.click()
            dialog = page.get_by_role("dialog")
            dialog.locator("textarea").fill("Analyze this project architecture.")
            dialog.get_by_role("button", name="Send & open room").click()
            page.locator(".chat-head-title", has_text="Direct: NeuroForge Core").wait_for(timeout=15000)
            page.locator(".msg").nth(1).wait_for(timeout=60000)
            checks["agent_direct_message"] = True

            # Task board
            page.get_by_role("button", name="Task Board", exact=True).first.click()
            page.get_by_role("heading", name="Shared Task Board").wait_for(timeout=10000)
            page.get_by_role("button", name="New task").click()
            dialog = page.get_by_role("dialog")
            dialog.locator("input[placeholder='Fix the calculation bug']").fill("Fix add()")
            dialog.locator("textarea").fill("Return the sum of both arguments and add regression coverage.")
            dialog.locator("select").nth(2).select_option("agt_reviewer")
            dialog.get_by_role("button", name="Create task").click()
            dialog.wait_for(state="hidden", timeout=10000)
            task_card = page.locator(".kanban-card", has_text="Fix add()")
            task_card.wait_for(timeout=10000)
            task_card.locator("select").select_option("in_progress")
            page.wait_for_timeout(600)
            checks["task_board"] = task_card.locator("select").input_value() == "in_progress"
            shot(page, "05-task-board.png")

            # Workflow builder: create, run real steps, open run room, inspect subagents
            page.get_by_role("button", name="Workflows", exact=True).first.click()
            page.get_by_role("heading", name="Visual Workflow Builder").wait_for(timeout=10000)
            page.get_by_role("button", name="New workflow").click()
            dialog = page.get_by_role("dialog")
            dialog.locator("input[placeholder='Research → Develop → Review']").fill("Analyze and review")
            dialog.locator("input[placeholder='What is this workflow for?']").fill("Two real NeuroForge steps")
            step1 = dialog.locator(".step-editor").nth(0)
            step1.locator("input[placeholder='Architecture scan']").fill("Architecture scan")
            step1.locator("select").select_option("agt_scout")
            step1.locator("textarea").fill("analyze architecture")
            dialog.get_by_role("button", name="Add step").click()
            step2 = dialog.locator(".step-editor").nth(1)
            step2.locator("input[placeholder='Architecture scan']").fill("Security review")
            step2.locator("select").select_option("agt_reviewer")
            step2.locator("textarea").fill("security secret scan")
            dialog.get_by_role("button", name="Save workflow").click()
            dialog.wait_for(state="hidden", timeout=10000)
            page.get_by_role("button", name="Run workflow").wait_for(timeout=10000)
            page.get_by_role("button", name="Run workflow").click()
            page.get_by_text("Run result").wait_for(timeout=90000)
            page.get_by_text("Workflow completed", exact=False).first.wait_for(timeout=10000)
            step_cards = page.locator(".card .card", has_text="Subagent:").count()
            checks["workflow_real_run"] = step_cards == 2
            shot(page, "06-workflow.png")
            page.get_by_role("button", name="Open run room").click()
            page.locator(".chat-head-title", has_text="Workflow: Analyze and review").wait_for(timeout=10000)
            page.locator(".msg").nth(1).wait_for(timeout=15000)
            page.get_by_role("button", name="Subagent Explorer", exact=True).first.click()
            page.get_by_role("heading", name="Subagent Explorer").wait_for(timeout=10000)
            page.get_by_text("Architecture scan (NeuroForge Scout)").first.wait_for(timeout=15000)
            page.get_by_text("Security review (NeuroForge Reviewer)").first.wait_for(timeout=15000)
            page.get_by_text("Engine reports", exact=False).first.wait_for(timeout=10000)
            checks["subagent_explorer"] = True
            shot(page, "07-subagents.png")

            # Change Intelligence: snapshot, modify, impact, approval-gated restore
            page.get_by_role("button", name="Change Intelligence", exact=True).first.click()
            page.get_by_role("heading", name="Change Intelligence").wait_for(timeout=10000)
            page.locator("input[list='snapshot-file-paths']").fill("calc.py")
            page.locator("input[placeholder='Before fixing the bug']").fill("before edit")
            page.get_by_role("button", name="Capture snapshot").click()
            page.get_by_role("button", name="Request restore (needs approval)").first.wait_for(timeout=15000)
            (project_dir / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a * b\n", encoding="utf-8")
            page.get_by_role("button", name="Refresh changes").click()
            page.locator("details summary", has_text="calc.py").wait_for(timeout=15000)
            page.locator("input[placeholder='src/app.py']").first.fill("calc.py")
            page.get_by_role("button", name="Analyze blast radius").click()
            page.locator(".eyebrow", has_text="Risk").wait_for(timeout=30000)
            checks["change_impact"] = True
            shot(page, "08-changes.png")
            page.get_by_role("button", name="Request restore (needs approval)").first.click()
            page.locator(".toast", has_text="Approval requested").wait_for(timeout=15000)
            page.get_by_role("button", name="Privacy Center", exact=True).first.click()
            page.get_by_role("heading", name="Privacy & Control Center").wait_for(timeout=10000)
            approval_card = page.locator(".card", has_text="Restore calc.py").first
            approval_card.wait_for(timeout=15000)
            approval_card.get_by_role("button", name="Approve").click()
            page.locator(".toast", has_text="Restore approved").wait_for(timeout=15000)
            checks["privacy_vault"] = "Windows Credential Manager" in page.locator("body").inner_text()
            page.get_by_role("button", name="Change Intelligence", exact=True).first.click()
            page.get_by_role("heading", name="Change Intelligence").wait_for(timeout=10000)
            page.get_by_role("button", name="Apply approved restore").wait_for(timeout=15000)
            page.get_by_role("button", name="Apply approved restore").click()
            page.locator(".toast", has_text="Restored calc.py").wait_for(timeout=15000)
            checks["approval_gated_restore"] = (project_dir / "calc.py").read_text(encoding="utf-8") == original_calc
            page.get_by_role("button", name="Privacy Center", exact=True).first.click()
            page.get_by_role("heading", name="Privacy & Control Center").wait_for(timeout=10000)
            page.get_by_text("Windows Credential Manager").first.wait_for(timeout=10000)
            page.locator("#privacy-room:not([disabled])").wait_for(timeout=10000)
            page.locator(".badge", has_text="message(s)").first.wait_for(timeout=10000)
            body = page.locator("body").inner_text()
            checks["no_keys_in_sqlite_ui"] = "Keys never stored in the local DB" in body and "Windows Credential Manager" in body
            checks["outbound_preview_ui"] = page.locator("#privacy-room option").count() >= 1
            shot(page, "09-privacy.png")

            # Memory vault
            page.get_by_role("button", name="Memory Vault", exact=True).first.click()
            page.get_by_role("heading", name="Project Intelligence Vault").wait_for(timeout=10000)
            page.get_by_role("button", name="Add memory").click()
            dialog = page.get_by_role("dialog")
            dialog.locator("input[placeholder='payments, django, reliability']").fill("payments, reliability")
            dialog.locator("input[placeholder='Idempotent callback handling']").fill("Idempotent callback")
            dialog.locator("textarea").fill("Callback must tolerate duplicate delivery and store the transaction state atomically.")
            dialog.get_by_role("button", name="Save memory").click()
            dialog.wait_for(state="hidden", timeout=10000)
            page.locator(".card", has_text="Idempotent callback").first.wait_for(timeout=10000)
            checks["memory_vault"] = True
            shot(page, "10-memory.png")

            # Benchmark Lab (real deterministic benchmark)
            page.get_by_role("button", name="Benchmark Lab", exact=True).first.click()
            page.get_by_role("heading", name="Engineering Benchmark Lab").wait_for(timeout=10000)
            page.locator(".page select").first.select_option("1")
            page.get_by_role("button", name="Run benchmark").click()
            page.locator(".badge", has_text="measured improvement: yes").wait_for(timeout=90000)
            page.locator(".md table").first.wait_for(timeout=10000)
            checks["benchmark_lab"] = True
            shot(page, "11-benchmarks.png")

            # Voice Studio via text fallback (real agent reply; speech APIs reported honestly)
            page.get_by_role("button", name="Voice Studio", exact=True).first.click()
            page.get_by_role("heading", name="Voice Studio").wait_for(timeout=10000)
            voice_text = page.locator("body").inner_text()
            checks["voice_honest_indicators"] = "browser STT:" in voice_text and "browser TTS:" in voice_text and "server transcription:" in voice_text
            page.locator("textarea[aria-label='Text message for voice studio']").fill("Analyze this project architecture.")
            page.get_by_role("button", name="Send", exact=True).click()
            page.locator(".voice-turn.agent").first.wait_for(timeout=60000)
            checks["voice_text_reply"] = True
            shot(page, "12-voice.png")

            # Timeline contains real events
            page.get_by_role("button", name="Engineering Timeline", exact=True).first.click()
            page.get_by_role("heading", name="Engineering Timeline").wait_for(timeout=10000)
            page.locator(".feed .feed-title", has_text="Workflow run completed").first.wait_for(timeout=10000)
            page.locator(".feed .badge", has_text="benchmark.completed").first.wait_for(timeout=10000)
            checks["timeline_live_events"] = True
            shot(page, "13-timeline.png")

            # Responsive 390px check
            page.set_viewport_size({"width": 390, "height": 844})
            page.get_by_role("button", name="Command center", exact=True).first.click()
            page.get_by_role("heading", name="Command center").wait_for(timeout=10000)
            page.wait_for_timeout(400)
            overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            checks["mobile_no_horizontal_overflow"] = overflow <= 2
            shot(page, "14-mobile-dashboard.png")
            browser.close()
    except Exception as exc:
        errors.append(f"verification_exception: {type(exc).__name__}: {exc}")
        checks["completed"] = False
    finally:
        kill_tree(proc)
        try:
            proc.wait(timeout=10)
        except Exception:
            pass
        log.close()
        shutil.rmtree(data_dir, ignore_errors=True)
        shutil.rmtree(project_dir, ignore_errors=True)

    passed = bool(checks) and all(checks.values()) and not errors and checks.get("completed") is not False
    report = {
        "ok": passed,
        "backend": backend_kind,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "checks": checks,
        "errors": errors,
        "screenshots": screenshots,
        "backend_log": str(LOG_PATH.relative_to(ROOT)).replace("\\", "/"),
    }
    EVIDENCE.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
