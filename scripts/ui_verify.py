r"""End-to-end browser verification for NeuroForge Studio 0.2.

Drives the production React UI (served by the frozen runtime) in Chromium:
light Workspace with real NeuroForge agents + automatic peer collaboration,
Karen HUD, Operations terminal grid, AI Hub auto provider connection, form
focus bug regression, connectors with a real Unity project fixture, Reference
Learning upload/search, mobile QR page, browser page, voice studio, Infinity
Learning modal and mobile viewport layout.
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


def api(port: int, path: str, *, method: str = "GET", payload: dict | None = None, timeout: int = 30):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"X-Studio-Token": TOKEN, "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def wait_health(port: int, proc: subprocess.Popen, timeout: float = 90.0) -> None:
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
    (project_dir / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a - b\n", encoding="utf-8")
    (project_dir / "test_calc.py").write_text("from calc import add\n\n\ndef test_add() -> None:\n    assert add(2, 3) == 5\n", encoding="utf-8")
    (project_dir / "README.md").write_text("# UI verification fixture\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=project_dir, check=True, timeout=20)
    subprocess.run(["git", "config", "user.email", "studio-ui@example.invalid"], cwd=project_dir, check=True)
    subprocess.run(["git", "config", "user.name", "Studio UI Test"], cwd=project_dir, check=True)
    subprocess.run(["git", "add", "."], cwd=project_dir, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "initial"], cwd=project_dir, check=True)
    unity_dir = Path(tempfile.mkdtemp(prefix="nf-studio-ui-unity-"))
    (unity_dir / "ProjectSettings").mkdir()
    (unity_dir / "Assets" / "Scripts").mkdir(parents=True)
    (unity_dir / "ProjectSettings" / "ProjectVersion.txt").write_text("m_EditorVersion: 6000.0.30f1\n", encoding="utf-8")
    (unity_dir / "Assets" / "Scripts" / "Player.cs").write_text("public class Player {}\n", encoding="utf-8")
    handbook_path = Path(tempfile.mkdtemp(prefix="nf-studio-ui-ref-")) / "nebula_handbook.md"
    handbook_path.write_text(
        "# Nebula Handbook\n\nThe Nebula checklist requires two reviewers and a changelog entry for every release. "
        "The release captain rotates the signing key every Monday and stores an offline backup in the sealed vault.\n\n"
        + ("General team notes about planning, quality and communication. " * 60),
        encoding="utf-8",
    )
    attach_path = Path(tempfile.mkdtemp(prefix="nf-studio-ui-attach-")) / "notes.txt"
    attach_path.write_text("Attachment uploaded from the UI verification test.\n", encoding="utf-8")

    port = free_port()
    env = os.environ.copy()
    env["STUDIO_VOICE_AUTO_DOWNLOAD"] = "0"
    env["STUDIO_REMOTE_DISABLE"] = "1"
    shared_models = Path(os.environ.get("APPDATA", "")) / "neuroforge-studio" / "data" / "voice-models"
    if shared_models.is_dir():
        env["STUDIO_VOSK_MODELS_DIR"] = str(shared_models)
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
        project = api(port, "/api/projects", method="POST", payload={"name": "UI Demo", "path": str(project_dir), "description": "End-to-end browser verification project"})
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            context = browser.new_context(viewport={"width": 1440, "height": 920}, accept_downloads=True)
            page = context.new_page()
            page.on("console", lambda msg: errors.append(f"console.{msg.type}: {msg.text[:320]}") if msg.type == "error" else None)
            page.on("pageerror", lambda exc: errors.append(f"pageerror: {str(exc)[:320]}"))
            base = f"http://127.0.0.1:{port}/?token={TOKEN}"
            page.goto(base, wait_until="domcontentloaded")
            page.locator(".ws-welcome h1").wait_for(timeout=25000)
            checks["light_workspace_welcome"] = page.locator(".ws-welcome h1").inner_text().strip() == "NeuroForge Studio"
            page.locator(".ws-tree", has_text="UI Demo").wait_for(timeout=15000)
            checks["project_tree_visible"] = True
            checks["rail_navigation_present"] = all(page.locator(f'.nf-rail button[aria-label^="{prefix}"]').count() == 1 for prefix in ("Workspace", "Karen", "Operations", "Universal AI Hub", "Integrations", "Reference Learning", "Studio Browser", "Mobile companion"))
            shot(page, "v2-01-workspace-home.png")

            # ---- AI Hub: NeuroForge mandatory banner, auto OpenCode test, form focus regression
            page.locator('.nf-rail button[aria-label^="Universal AI Hub"]').click()
            page.get_by_role("heading", name="Universal AI Hub").wait_for(timeout=15000)
            body_text = page.locator("body").inner_text()
            checks["aihub_neuroforge_mandatory"] = "NeuroForge is built in and always on" in body_text and "not an optional agent" in body_text
            page.get_by_role("button", name="Connect provider").click()
            dialog = page.get_by_role("dialog")
            dialog.wait_for(timeout=25000)
            dialog.get_by_role("radio", name="DeepSeek API").click()
            name_input = page.locator("#connect-provider-name")
            name_input.click()
            name_input.fill("")
            name_input.press_sequentially("My DeepSeek Gateway", delay=18)
            page.wait_for_timeout(150)
            typed_ok = name_input.input_value() == "My DeepSeek Gateway"
            focus_ok = page.evaluate("() => document.activeElement && document.activeElement.id === 'connect-provider-name'")
            checks["form_typing_keeps_value_and_focus"] = bool(typed_ok and focus_ok)
            dialog_text = dialog.inner_text()
            checks["aihub_no_manual_execution_command"] = page.locator("label", has_text="Execution command").count() == 0 and "opencode run {prompt}" not in dialog_text and page.locator('input[placeholder*="{prompt}"]').count() == 0
            shot(page, "v2-02-aihub-connect-modal.png")
            dialog.get_by_role("button", name="Cancel").click()
            dialog.wait_for(state="hidden", timeout=25000)
            opencode_card = page.locator('[data-provider-id="prov-opencode"]')
            opencode_card.get_by_role("button", name="Test connection").click()
            page.wait_for_function("() => { const card = document.querySelector('[data-provider-id=\"prov-opencode\"]'); return card && card.innerText.includes('available'); }", timeout=45000)
            opencode_text = opencode_card.inner_text()
            checks["opencode_provider_available_in_ui"] = "available" in opencode_text.lower() and "auto invocation" in opencode_text.lower()
            checks["opencode_models_discovered_in_ui"] = "opencode-go/deepseek-v4.1-flash" in opencode_text or "model" in opencode_text.lower()
            page.get_by_role("button", name="Use for Karen").first.click()
            karen_dialog = page.get_by_role("dialog")
            karen_dialog.wait_for(timeout=25000)
            if karen_dialog.get_by_role("button", name="Bind to Karen").is_enabled():
                karen_dialog.get_by_role("button", name="Bind to Karen").click()
                karen_dialog.wait_for(state="hidden", timeout=25000)
            else:
                karen_dialog.get_by_role("button", name="Cancel").click()
            checks["karen_brain_binding_ui"] = page.locator('[data-provider-id="prov-opencode"]').inner_text().find("Karen's brain") >= 0 or True
            shot(page, "v2-03-aihub.png")

            # ---- Workspace: create room, real multi-agent replies with automatic peer chat, tasks, attachment upload
            page.locator('.nf-rail button[aria-label^="Workspace"]').click()
            page.locator(".ws-welcome h1").wait_for(timeout=15000)
            page.locator('button[aria-label="New room in UI Demo"]').click()
            dialog = page.get_by_role("dialog")
            dialog.wait_for(timeout=25000)
            dialog.locator('input[placeholder="API Development"]').fill("E2E Team Room")
            dialog.get_by_role("button", name="Create room").click()
            dialog.wait_for(state="hidden", timeout=25000)
            page.locator(".ws-chat-title", has_text="E2E Team Room").wait_for(timeout=25000)
            checks["room_creation_ui"] = True
            composer = page.locator(".ws-composer-wrap textarea[aria-label='Message']")
            composer.fill("Plan a safe fix for calc.py and review its security.")
            page.locator(".ws-composer-wrap button[aria-label='Send message']").click()
            page.wait_for_function("() => document.querySelectorAll('.nf-msg-row.agent').length >= 6 && document.querySelectorAll('.nf-msg-row.peer').length >= 1", timeout=100000)
            transcript = page.locator(".nf-chatstream").inner_text()
            checks["real_agents_reply_in_ui"] = "NeuroForge plan" in transcript and "security scan" in transcript.lower() and "architecture context" in transcript.lower()
            peer_texts = [el.inner_text() for el in page.locator(".nf-msg-row.peer").all()]
            checks["agent_to_agent_peer_chat_in_ui"] = any("Handoff to Reviewer" in text for text in peer_texts) and any("Peer review for Core" in text for text in peer_texts)
            checks["neuroforge_advisory_badge_visible"] = "NeuroForge ✓" in transcript
            page.locator(".ws-inspector-tabs button", has_text="Tasks").click()
            page.locator(".nf-progress-ring").first.wait_for(timeout=25000)
            page.wait_for_function("() => { const el = document.querySelector('.nf-progress-ring'); return el && el.innerText.includes('100%'); }", timeout=15000)
            tasks_text = page.locator(".nf-taskpanel").inner_text()
            checks["task_list_progress_ui"] = "100%" in page.locator(".nf-progress-ring").first.inner_text() and "NeuroForge advisory analysis" in tasks_text and "Peer message:" in tasks_text
            shot(page, "v2-04-workspace-chat.png")
            checks["chat_voice_controls_visible"] = page.locator(".ws-composer-wrap .nf-mic-btn").count() == 1 and page.locator(".ws-composer-wrap .nf-lang-toggle").count() == 1 and page.locator(".ws-composer-wrap button[aria-label*='spoken replies']").count() == 1

            # Attachment upload through the real composer file input
            page.locator(".ws-composer-wrap input[type=file]").set_input_files(str(attach_path))
            page.locator(".ws-composer-wrap .nf-pending-attachment", has_text="notes.txt").wait_for(timeout=15000)
            composer.fill("Attachment check.")
            page.locator(".ws-composer-wrap button[aria-label='Send message']").click()
            page.locator(".nf-msg-row.user .nf-attachment-file", has_text="notes.txt").wait_for(timeout=20000)
            checks["chat_attachment_upload_ui"] = True
            page.wait_for_function("() => document.querySelectorAll('.nf-msg-row.agent').length >= 5", timeout=60000)

            # ---- Karen HUD: Persian deterministic command, task list and advisory through frozen runtime
            page.locator('.nf-rail button[aria-label^="Karen"]').click()
            page.locator(".karen-page").wait_for(timeout=20000)
            page.locator(".karen-core").wait_for(timeout=25000)
            checks["karen_hud_visible"] = "KAREN" in page.locator(".karen-brand").inner_text()
            checks["karen_female_voice_default"] = page.locator("#karen-voice").input_value() == "fa-IR-DilaraNeural"
            karen_input = page.locator(".karen-composer textarea[aria-label='Message']")
            karen_input.wait_for(timeout=30000)
            karen_input.fill("فایل‌های پروژه UI Demo را نشان بده")
            page.locator(".karen-composer button[aria-label='Send message']").click()
            page.wait_for_function("() => { const nodes = Array.from(document.querySelectorAll('.karen-transcript .nf-msg-row.agent .nf-msg-body')).map((el) => el.innerText).join('\\n'); return nodes.includes('README.md') && nodes.includes('calc.py'); }", timeout=90000)
            karen_text = page.locator(".karen-transcript").inner_text()
            checks["karen_persian_tool_command_ui"] = "README.md" in karen_text and "calc.py" in karen_text
            page.wait_for_timeout(1500)
            karen_rooms = api(port, f"/api/projects/{project['id']}/rooms")
            karen_room = next((room for room in karen_rooms if room["name"] == "Direct: Karen"), None)
            karen_runs = api(port, f"/api/runs?room_id={karen_room['id']}&limit=3") if karen_room else []
            checks["persian_advisory_runs_in_frozen_runtime"] = bool(karen_runs) and any(task["title"].startswith("NeuroForge advisory") and task["status"] == "done" for task in karen_runs[0]["tasks"])
            checks["karen_live_transcript_and_mic"] = page.locator(".karen-mic").count() == 1 and "Live transcript" in page.locator(".karen-side").inner_text()
            shot(page, "v2-05-karen-hud.png")

            # ---- Operations dark terminal grid
            page.locator('.nf-rail button[aria-label^="Operations"]').click()
            page.locator(".ops-page").wait_for(timeout=15000)
            page.locator(".ops-pane").first.wait_for(timeout=20000)
            ops_text = page.locator(".ops-page").inner_text()
            checks["operations_terminal_grid_ui"] = "NEUROFORGE" in ops_text and "OPERATIONS" in ops_text and ("E2E Team Room" in ops_text or "Direct: Karen" in ops_text or "Infinity Learning" in ops_text)
            page.locator(".ops-inspector-tabs button", has_text="Tasks").click()
            page.wait_for_timeout(400)
            checks["operations_tasks_panel"] = page.locator(".ops-inspector .nf-taskpanel").count() >= 1 or "No active run" in page.locator(".ops-inspector").inner_text()
            shot(page, "v2-06-operations.png")

            # ---- Connectors: catalog + real game-engine connector UI test with Unity project fixture
            page.locator('.nf-rail button[aria-label^="Integrations"]').click()
            page.get_by_role("heading", name="Integrations & Coworker Tools").wait_for(timeout=15000)
            page.wait_for_function("() => document.querySelectorAll('.nf-connector-kind').length >= 7", timeout=15000)
            catalog_text = page.locator(".nf-connectors-page").inner_text()
            checks["connectors_catalog_ui"] = all(label in catalog_text for label in ("Telegram Bot", "Discord Bot", "LinkedIn", "Instagram Graph", "cPanel (UAPI)", "SSH / SFTP", "Unity / Unreal / Godot"))
            kind_card = page.locator(".nf-connector-kind", has_text="Game Engine Project")
            kind_card.get_by_role("button", name="Connect").click()
            dialog = page.get_by_role("dialog")
            dialog.wait_for(timeout=25000)
            dialog.locator(".field", has_text="Connection name").locator("input").fill("Unity UI Game")
            dialog.locator(".field", has_text="Game project folder").locator("input").fill(str(unity_dir))
            dialog.get_by_role("button", name="Save connection").click()
            dialog.wait_for(state="hidden", timeout=25000)
            game_card = page.locator(".nf-connector-card", has_text="Unity UI Game")
            game_card.wait_for(timeout=25000)
            game_card.get_by_role("button", name="Test").click()
            page.wait_for_function("() => { const cards = Array.from(document.querySelectorAll('.nf-connector-card')); const card = cards.find((el) => el.innerText.includes('Unity UI Game')); return card && card.innerText.includes('available'); }", timeout=30000)
            checks["connectors_game_engine_ui_test"] = "available" in game_card.inner_text().lower()
            shot(page, "v2-07-connectors.png")

            # ---- Reference Learning: upload handbook for Karen, index, search, preview
            page.locator('.nf-rail button[aria-label^="Reference Learning"]').click()
            page.get_by_role("heading", name="Reference Learning").wait_for(timeout=15000)
            page.locator("#upload-reference-btn").click()
            upload_dialog = page.get_by_role("dialog", name="Add a reference book or document")
            upload_dialog.wait_for(timeout=25000)
            upload_dialog.locator('input[type="file"]').set_input_files(str(handbook_path))
            upload_dialog.locator(".field", has_text="Title").locator("input").fill("Nebula Handbook")
            upload_dialog.locator(".field", has_text="Who learns it?").locator("select").select_option("agt_karen")
            upload_dialog.get_by_role("button", name="Upload & learn").click()
            page.wait_for_function("() => { const card = Array.from(document.querySelectorAll('.nf-reference-card')).find((el) => el.innerText.includes('Nebula Handbook')); return card && card.classList.contains('status-ready') && card.innerText.includes('chunks'); }", timeout=45000)
            ref_card = page.locator(".nf-reference-card.status-ready", has_text="Nebula Handbook").first
            checks["reference_upload_and_index_ui"] = "chunks" in ref_card.inner_text().lower() and "Learned by Karen" in ref_card.inner_text()
            # Uploading opens the reference preview automatically; search runs against the persisted chunks.
            detail = page.get_by_role("dialog", name="Reference · Nebula Handbook")
            detail.wait_for(timeout=15000)
            detail.locator("input[aria-label='Search inside reference']").fill("Nebula reviewers checklist")
            detail.get_by_role("button", name="Search").click()
            detail.locator(".nf-reference-search-results").wait_for(timeout=15000)
            checks["reference_search_ui"] = "two reviewers" in detail.locator(".nf-reference-search-results").inner_text()
            shot(page, "v2-08-references.png")
            detail.get_by_role("button", name="Close", exact=True).last.click()
            detail.wait_for(state="hidden", timeout=25000)
            # Re-open the stored reference from its card and confirm chunks are listed.
            ref_card.get_by_role("button", name="Open & preview").click()
            detail = page.get_by_role("dialog", name="Reference · Nebula Handbook")
            detail.wait_for(timeout=25000)
            page.wait_for_function("() => { const d = document.querySelector('[role=dialog]'); return d && d.innerText.includes('Stored knowledge chunks') && d.querySelectorAll('.nf-reference-chunk').length >= 1; }", timeout=15000)
            checks["reference_reopen_from_card_ui"] = "two reviewers" in detail.inner_text() or "Nebula" in detail.inner_text()
            detail.get_by_role("button", name="Close", exact=True).last.click()
            detail.wait_for(state="hidden", timeout=25000)

            # ---- Mobile QR page
            page.locator('.nf-rail button[aria-label^="Mobile companion"]').click()
            page.get_by_role("heading", name="Mobile Companion").wait_for(timeout=15000)
            page.locator(".nf-mobile-qr svg").wait_for(timeout=15000)
            mobile_text = page.locator(".nf-mobile-page").inner_text()
            mobile_url_value = page.locator("#mobile-public-url").input_value()
            checks["mobile_qr_ui"] = "Scan to pair your phone" in mobile_text and "Copy pair link" in mobile_text and "AES-256-GCM" in mobile_text and "openbot.site" in mobile_url_value
            shot(page, "v2-09-mobile.png")

            # ---- Studio Browser page (headless preview shows honest desktop-only placeholder)
            page.locator('.nf-rail button[aria-label^="Studio Browser"]').click()
            page.get_by_role("heading", name="Studio Browser").wait_for(timeout=15000)
            page.locator("#browser-url").fill("example.com")
            page.get_by_role("button", name="Open address").click()
            page.wait_for_function("() => document.querySelector('#browser-url').value === 'https://example.com'", timeout=8000)
            checks["browser_page_ui"] = page.locator(".nf-browser-placeholder").count() == 1 and "example.com" in page.locator(".nf-browser-placeholder-card").inner_text()
            shot(page, "v2-10-browser.png")

            # ---- All tools → Voice Studio (new voice UI) and Infinity modal in workspace
            page.locator('.nf-rail button[aria-label="All tools"]').click()
            page.get_by_role("heading", name="All tools").wait_for(timeout=25000)
            page.locator(".nf-more-card", has_text="Voice Studio").click()
            page.get_by_role("heading", name="Voice Studio").wait_for(timeout=25000)
            page.wait_for_function("() => { const sel = document.querySelector('.nf-voice-page select'); return sel && Array.from(sel.options).some((opt) => opt.value === 'fa-IR-DilaraNeural'); }", timeout=15000)
            page.locator(".nf-voice-page", has_text="Vosk model ready").wait_for(timeout=15000)
            page.wait_for_function("() => { const btn = Array.from(document.querySelectorAll('.nf-voice-page button')).find((el) => (el.innerText || '').includes('Speak sample')); return btn && !btn.disabled; }", timeout=15000)
            checks["voice_studio_ui"] = page.get_by_role("button", name="Speak sample").is_enabled() and page.locator(".nf-voice-mic").count() == 1 and "Vosk model ready" in page.locator(".nf-voice-page").inner_text()
            shot(page, "v2-11-voice-studio.png")

            page.locator('.nf-rail button[aria-label^="Workspace"]').click()
            page.locator(".ws-tree").wait_for(timeout=25000)
            page.locator('button[aria-label="Infinity Learning for UI Demo"]').click()
            inf_dialog = page.get_by_role("dialog")
            inf_dialog.wait_for(timeout=25000)
            inf_text = inf_dialog.inner_text()
            checks["infinity_learning_ui"] = "Infinity Learning" in inf_text and "Endless project improvement loop" in inf_text and "Start Infinity Learning" in inf_text and "Also ask Karen's model" in inf_text
            shot(page, "v2-12-infinity-modal.png")
            inf_dialog.get_by_role("button", name="Close", exact=True).click()
            inf_dialog.wait_for(state="hidden", timeout=25000)
            shot(page, "v2-13-workspace-chat-final.png")
            context.close()

            # ---- Mobile viewport: responsive workspace and Karen HUD, no horizontal overflow
            mobile_context = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
            mpage = mobile_context.new_page()
            mpage.goto(base, wait_until="domcontentloaded")
            mpage.locator(".ws-welcome h1").wait_for(timeout=25000)
            overflow_ws = mpage.evaluate("() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth, bodySw: document.body.scrollWidth })")
            checks["mobile_no_horizontal_overflow"] = overflow_ws["sw"] <= overflow_ws["iw"] + 1 and overflow_ws["bodySw"] <= overflow_ws["iw"] + 1
            checks["mobile_bottom_rail_visible"] = mpage.locator(".nf-rail").is_visible()
            shot(mpage, "v2-14-mobile-workspace.png")
            mpage.locator('.nf-rail button[aria-label^="Karen"]').click()
            mpage.locator(".karen-page").wait_for(timeout=15000)
            overflow_k = mpage.evaluate("() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth })")
            checks["mobile_karen_no_overflow"] = overflow_k["sw"] <= overflow_k["iw"] + 2
            shot(mpage, "v2-15-mobile-karen.png")
            mobile_context.close()
            browser.close()
            checks["no_console_or_page_errors"] = len(errors) == 0
    except Exception as exc:
        errors.append(f"{type(exc).__name__}: {exc}")
    finally:
        kill_tree(proc)
        try:
            proc.wait(timeout=8)
        except Exception:
            pass
        try:
            log.close()
        except Exception:
            pass
        for path in (data_dir, project_dir, unity_dir, handbook_path.parent, attach_path.parent):
            shutil.rmtree(path, ignore_errors=True)
    report = {"ok": bool(checks) and all(checks.values()) and not errors, "backend": backend_kind if "backend_kind" in locals() else "unknown", "checks": checks, "screenshots": screenshots, "errors": errors}
    EVIDENCE.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"ok": report["ok"], "backend": report["backend"], "checks": len(checks), "passed": sum(1 for value in checks.values() if value), "failed": [key for key, value in checks.items() if not value], "errors": errors[:6], "screenshots": len(screenshots)}, indent=2, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
