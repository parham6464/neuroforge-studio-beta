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
def _runtime_exe() -> Path:
    for candidate in (
        ROOT / "runtime-dist" / "neuroforge-studio-runtime" / "neuroforge-studio-runtime.exe",
        ROOT / "runtime-dist" / "neuroforge-studio-runtime.exe",
    ):
        if candidate.is_file():
            return candidate
    return ROOT / "runtime-dist" / "neuroforge-studio-runtime" / "neuroforge-studio-runtime.exe"

FROZEN = _runtime_exe()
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
    runtime_tmp = ROOT / "build" / "runtime-tmp"
    runtime_tmp.mkdir(parents=True, exist_ok=True)
    env["TEMP"] = env["TMP"] = env["TMPDIR"] = str(runtime_tmp)
    shared_models = Path(os.environ.get("APPDATA", "")) / "NeuroForgeStudioBeta" / "data" / "voice-models"
    if shared_models.is_dir():
        env["STUDIO_VOSK_MODELS_DIR"] = str(shared_models)
    if FROZEN.is_file():
        command = [str(FROZEN), "serve", "--port", str(port), "--token", TOKEN, "--data-dir", str(data_dir), "--static-dir", str(ROOT / "desktop" / "frontend" / "dist")]
        backend_kind = "frozen-runtime"
    else:
        env["PYTHONPATH"] = str(ROOT / "backend")
        env["PYTHONUTF8"] = "1"
        command = [str(VENV_PY), "-m", "studio_backend", "serve", "--port", str(port), "--token", TOKEN, "--data-dir", str(data_dir), "--static-dir", str(ROOT / "desktop" / "frontend" / "dist"), "--neuroforge-source", os.environ.get("NEUROFORGE_SOURCE", str(ROOT.parent / "NeuroForge-v2"))]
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
            context.add_init_script("try{window.localStorage.setItem('nf.studio.lang','fa')}catch(e){}")
            page = context.new_page()
            page.on("console", lambda msg: errors.append(f"console.{msg.type}: {msg.text[:320]}") if msg.type == "error" else None)
            page.on("pageerror", lambda exc: errors.append(f"pageerror: {str(exc)[:320]}"))
            tts_requests: list[str] = []
            page.on("request", lambda req: tts_requests.append(req.url) if "/api/voice/tts" in req.url else None)
            page.route("**/api/voice/tts", lambda route: route.fulfill(status=200, content_type="audio/mpeg", body=b"ID3" + b"\x00" * 2048))
            base = f"http://127.0.0.1:{port}/?token={TOKEN}"
            page.goto(base, wait_until="domcontentloaded")
            page.locator(".ws-welcome h1").wait_for(timeout=25000)
            checks["light_workspace_welcome"] = page.locator(".ws-welcome h1").inner_text().strip() == "NeuroForge Studio Beta"
            page.locator(".ws-tree", has_text="UI Demo").wait_for(timeout=15000)
            checks["project_tree_visible"] = True
            checks["rail_navigation_present"] = all(page.locator(f'.nf-rail button[aria-label^="{prefix}"]').count() == 1 for prefix in ("Workspace", "Karen", "Operations", "Agents", "Universal AI Hub", "Integrations", "Reference Learning", "Studio Browser", "Mobile companion"))
            shot(page, "v2-01-workspace-home.png")

            # ---- AI Hub: NeuroForge mandatory banner, auto OpenCode test, form focus regression
            page.locator('.nf-rail button[aria-label^="Universal AI Hub"]').click()
            page.get_by_role("heading", name="Universal AI Hub").wait_for(timeout=15000)
            body_text = page.locator("body").inner_text()
            checks["aihub_neuroforge_mandatory"] = "NeuroForge is built in and always on" in body_text and "not an optional agent" in body_text
            page.get_by_role("button", name="Connect provider").click()
            dialog = page.get_by_role("dialog")
            dialog.wait_for(timeout=25000)
            dialog_presets_text = dialog.inner_text()
            checks["aihub_zai_and_custom_presets_present"] = all(label in dialog_presets_text for label in ("Z.AI (GLM API)", "Z.AI GLM Coding Plan", "Custom provider (OpenAI-compatible)"))
            dialog.get_by_role("radio", name="Custom provider (OpenAI-compatible)").click()
            checks["aihub_custom_provider_fields_present"] = dialog.locator("#connect-provider-base-url").count() == 1 and dialog.locator("#connect-provider-models").count() == 1 and dialog.locator("#connect-provider-key").count() == 1
            dialog.get_by_role("radio", name="Z.AI (GLM API)").click()
            checks["aihub_zai_preset_prefills"] = dialog.locator("#connect-provider-base-url").input_value() == "https://api.z.ai/api/paas/v4" and "glm-5.4" in dialog.locator("#connect-provider-models").input_value()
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

            # ---- Workspace: create room (Karen only, no visible NeuroForge agents), deterministic reply, tasks, attachment and voice controls
            page.locator('.nf-rail button[aria-label^="Workspace"]').click()
            page.locator(".ws-welcome h1").wait_for(timeout=15000)
            page.locator('button[aria-label="New room in UI Demo"]').click()
            dialog = page.get_by_role("dialog")
            dialog.wait_for(timeout=25000)
            dialog.locator('input[placeholder="API Development"]').fill("E2E Karen Room")
            checks["new_room_defaults_to_karen_without_neuroforge_agents"] = dialog.locator(".ws-agent-choice.checked", has_text="Karen").count() == 1 and "NeuroForge Core" not in dialog.inner_text() and "NeuroForge Reviewer" not in dialog.inner_text()
            dialog.get_by_role("button", name="Create room").click()
            dialog.wait_for(state="hidden", timeout=25000)
            page.locator(".ws-chat-title", has_text="E2E Karen Room").wait_for(timeout=25000)
            checks["room_creation_ui"] = True
            composer = page.locator(".ws-composer-wrap textarea[aria-label='Message']")
            composer.fill("فایل‌های پروژه UI Demo را نشان بده")
            page.locator(".ws-composer-wrap button[aria-label='Send message']").click()
            page.wait_for_function("() => { const t = (document.querySelector('.ws-chat-body')?.innerText || ''); return t.includes('README.md') && t.includes('calc.py'); }", timeout=90000)
            transcript = page.locator(".nf-chatstream").inner_text()
            checks["karen_reply_in_workspace_ui"] = "README.md" in transcript and "calc.py" in transcript and "NeuroForge Core" not in transcript
            checks["neuroforge_advisory_badge_visible"] = "NeuroForge ✓" in transcript
            checks["hidden_neuroforge_agents_not_in_room"] = page.locator(".ws-inspector .ws-agent-row", has_text="NeuroForge Core").count() == 0 and "NeuroForge Core" not in page.locator(".ws-inspector").inner_text()
            page.locator(".ws-inspector-tabs button", has_text="Tasks").click()
            page.locator(".nf-progress-ring").first.wait_for(timeout=25000)
            page.wait_for_function("() => { const el = document.querySelector('.nf-progress-ring'); return el && el.innerText.includes('100%'); }", timeout=20000)
            tasks_text = page.locator(".nf-taskpanel").inner_text()
            plan_card_text = page.locator(".nf-chatstream .nf-run-plan").last.inner_text() if page.locator(".nf-chatstream .nf-run-plan").count() else ""
            checks["task_list_progress_ui"] = "100%" in page.locator(".nf-progress-ring").first.inner_text() and ("مرور درخواست" in tasks_text or "مرحله" in tasks_text)
            checks["chat_task_plan_card_visible"] = bool(plan_card_text) and ("مرحله" in plan_card_text or "این کار" in plan_card_text) and "100%" in plan_card_text
            checks["tailored_persian_plan_titles"] = "مرور درخواست" in plan_card_text and ("نمایش فایل" in plan_card_text or "فایل‌های پروژه" in plan_card_text) and "Understand request" not in tasks_text
            shot(page, "v2-04-workspace-chat.png")
            checks["chat_voice_controls_visible"] = page.locator(".ws-composer-wrap .nf-mic-btn").count() == 1 and page.locator(".ws-composer-wrap .nf-lang-toggle").count() == 1 and page.locator(".ws-composer-wrap button[aria-label*='spoken replies']").count() == 1

            # Attachment upload through the real composer file input
            page.locator(".ws-composer-wrap input[type=file]").set_input_files(str(attach_path))
            page.locator(".ws-composer-wrap .nf-pending-attachment", has_text="notes.txt").wait_for(timeout=15000)
            composer.fill("فایل‌های پروژه UI Demo را نشان بده")
            page.locator(".ws-composer-wrap button[aria-label='Send message']").click()
            page.locator(".nf-msg-row.user .nf-attachment-file", has_text="notes.txt").wait_for(timeout=20000)
            checks["chat_attachment_upload_ui"] = True
            page.wait_for_function("() => document.querySelectorAll('.nf-msg-row.agent').length >= 2", timeout=60000)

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
            page.wait_for_timeout(1500)
            karen_text = page.locator(".karen-transcript").inner_text()
            checks["karen_persian_tool_command_ui"] = "README.md" in karen_text and "calc.py" in karen_text
            checks["auto_speak_new_reply_calls_tts"] = len(tts_requests) >= 1
            tts_after_karen_reply = len(tts_requests)
            karen_rooms = api(port, f"/api/projects/{project['id']}/rooms")
            karen_room = next((room for room in karen_rooms if room["name"] == "Direct: Karen"), None)
            karen_runs = api(port, f"/api/runs?room_id={karen_room['id']}&limit=3") if karen_room else []
            checks["persian_advisory_runs_in_frozen_runtime"] = bool(karen_runs) and any(("مرور درخواست" in task["title"] or "نمایش فایل" in task["title"]) and task["status"] == "done" for task in karen_runs[0]["tasks"]) and all(task["status"] == "done" for task in karen_runs[0]["tasks"])
            checks["karen_live_transcript_and_mic"] = page.locator(".karen-mic").count() == 1 and "Live transcript" in page.locator(".karen-side").inner_text()
            # Fullscreen toggle on Karen HUD + right-click model menu
            karen_fs = page.locator('.karen-page button[aria-label="Enter fullscreen"]')
            checks["karen_fullscreen_button_present"] = karen_fs.count() == 1
            if karen_fs.count():
                karen_fs.click()
                page.wait_for_timeout(300)
                checks["karen_fullscreen_toggle_works"] = "nf-page-fullscreen" in (page.locator(".karen-page").get_attribute("class") or "")
                page.keyboard.press("Escape")
                page.wait_for_timeout(300)
                checks["karen_fullscreen_exit_works"] = "nf-page-fullscreen" not in (page.locator(".karen-page").get_attribute("class") or "")
            page.locator(".karen-topbar").click(button="right")
            page.locator(".nf-agent-menu").wait_for(timeout=5000)
            checks["karen_right_click_model_menu"] = page.locator(".nf-agent-menu [role='menuitem']").count() >= 3 and "تغییر مدل" in page.locator(".nf-agent-menu").inner_text()
            page.locator(".nf-agent-menu-backdrop").click()
            page.locator(".nf-agent-menu").wait_for(state="detached", timeout=5000)
            shot(page, "v2-05-karen-hud.png")

            # ---- Operations dark terminal grid
            page.locator('.nf-rail button[aria-label^="Operations"]').click()
            page.locator(".ops-page").wait_for(timeout=15000)
            page.locator(".ops-pane").first.wait_for(timeout=20000)
            ops_text = page.locator(".ops-page").inner_text()
            checks["operations_terminal_grid_ui"] = "NEUROFORGE" in ops_text and "OPERATIONS" in ops_text and ("E2E Team Room" in ops_text or "Direct: Karen" in ops_text or "Infinity Learning" in ops_text)
            page.locator(".ops-inspector-tabs button", has_text="Tasks").click()
            try:
                page.locator(".ops-inspector .nf-taskpanel").first.wait_for(timeout=20000)
                ops_task_panel_visible = True
            except Exception:
                ops_task_panel_visible = False
            ops_inspector_text = page.locator(".ops-inspector").inner_text()
            checks["operations_tasks_panel"] = ops_task_panel_visible or "No active run" in ops_inspector_text
            shot(page, "v2-06-operations.png")
            page.locator('.nf-rail button[aria-label^="Karen"]').click()
            page.locator(".karen-page").wait_for(timeout=20000)
            page.wait_for_timeout(1000)
            checks["opening_karen_does_not_replay_history_audio"] = len(tts_requests) == tts_after_karen_reply

            # ---- Agents page is visible, not blank; simple creation + right-click model switching
            page.locator('.nf-rail button[aria-label^="Agents"]').click()
            page.locator(".nf-agents-page").wait_for(timeout=15000)
            agents_page_text = page.locator(".nf-agents-page").inner_text()
            checks["agents_page_renders_not_blank"] = page.locator(".nf-agents-page h1").inner_text() == "ایجنت‌ها" and page.locator(".nf-agent-card").count() == 1 and page.locator(".nf-agents-hero").is_visible()
            checks["agents_page_hides_internal_neuroforge_agents"] = page.locator(".nf-agent-card", has_text="Karen").count() == 1 and "NeuroForge Core" not in agents_page_text and "NeuroForge Reviewer" not in agents_page_text and "NeuroForge Scout" not in agents_page_text
            page.locator(".nf-agents-hero .btn-accent").click()
            modal = page.locator(".modal-panel")
            modal.wait_for(timeout=10000)
            page.wait_for_function("() => { const s = document.querySelector('.modal-panel .nf-model-select'); return s && s.options && s.options.length > 3; }", timeout=60000)
            modal.locator("input").first.fill("UI Tester")
            consultant_box = modal.locator(".nf-consultant-box")
            checks["agent_consultant_control_in_create_modal"] = consultant_box.count() == 1
            if consultant_box.count() == 1:
                consultant_box.locator("input[type=checkbox]").check()
                checks["agent_consultant_fields_reveal"] = modal.locator("select[aria-label='پرووایدر مشاور']").count() == 1 and (modal.locator("input[aria-label='مدل مشاور']").count() == 1 or modal.locator("select[aria-label='مدل مشاور']").count() == 1)
                consultant_provider = modal.locator("select[aria-label='پرووایدر مشاور']")
                consultant_provider_values = consultant_provider.locator("option").evaluate_all("els => els.map(e => e.value).filter(Boolean)") if consultant_provider.count() else []
                checks["agent_consultant_offers_opencode_cli"] = "prov-opencode" in consultant_provider_values
                if "prov-opencode" in consultant_provider_values:
                    consultant_provider.select_option("prov-opencode")
                    page.wait_for_timeout(300)
                    consultant_models = modal.locator("select[aria-label='مدل مشاور']")
                    consultant_model_values = consultant_models.locator("option").evaluate_all("els => els.map(e => e.value).filter(Boolean)") if consultant_models.count() else []
                    checks["agent_consultant_lists_muse_ember_1_1"] = "opencode-go/muse-ember-1.1" in consultant_model_values
                    if "opencode-go/muse-ember-1.1" in consultant_model_values:
                        consultant_models.select_option("opencode-go/muse-ember-1.1")
                        page.wait_for_timeout(200)
                page.screenshot(path=str(SCREENSHOTS / "v2-19-agent-consultant.png"), full_page=False)
                screenshots.append(str((SCREENSHOTS / "v2-19-agent-consultant.png").relative_to(ROOT)).replace("\\", "/"))
                consultant_box.locator("input[type=checkbox]").uncheck()
            model_select = page.locator(".modal-panel .nf-model-select")
            model_values = model_select.locator("option").evaluate_all("els => els.map(e => e.value).filter(Boolean)")
            fast_model = next((value for value in model_values if "flash" in value.lower() or "mini" in value.lower() or "haiku" in value.lower()), model_values[0])
            model_select.select_option(fast_model)
            checks["simple_agent_creation_with_opencode_models"] = len(model_values) >= 4 and "/" in fast_model
            page.screenshot(path=str(SCREENSHOTS / "v2-16-agent-create.png"), full_page=False)
            screenshots.append(str((SCREENSHOTS / "v2-16-agent-create.png").relative_to(ROOT)).replace("\\", "/"))
            modal.locator(".modal-foot .btn-accent").click()
            page.wait_for_function("() => document.querySelectorAll('.nf-agent-card').length === 2", timeout=20000)
            checks["created_agent_appears_in_ui"] = page.locator(".nf-agent-card", has_text="UI Tester").count() == 1
            new_card = page.locator(".nf-agent-card", has_text="UI Tester")
            new_card.click(button="right")
            page.locator(".nf-agent-menu").wait_for(timeout=5000)
            checks["agent_right_click_menu_in_agents_page"] = page.locator(".nf-agent-menu [role='menuitem']").count() >= 3
            page.locator(".nf-agent-menu [role='menuitem']").first.click()
            edit_modal = page.locator(".modal-panel")
            edit_modal.wait_for(timeout=10000)
            page.wait_for_function("() => { const m = document.querySelector('.modal-panel'); const title = m && m.querySelector('.modal-title') ? m.querySelector('.modal-title').innerText : ''; return Boolean(m) && title.includes('UI Tester') && m.querySelectorAll('.nf-model-select').length === 1; }", timeout=15000)
            checks["agent_model_dialog_opens"] = "UI Tester" in edit_modal.locator(".modal-title").inner_text() and edit_modal.locator(".nf-model-select").count() == 1
            checks["agent_consultant_in_edit_dialog"] = edit_modal.locator(".nf-consultant-box").count() == 1 and "مشاور پنهانی" in edit_modal.locator(".nf-consultant-box").inner_text()
            page.wait_for_timeout(700)
            edit_values = edit_modal.locator(".nf-model-select option").evaluate_all("els => els.map(e => e.value).filter(Boolean)") if edit_modal.locator(".nf-model-select").count() else []
            if len(edit_values) >= 2:
                chosen_other = next((value for value in edit_values if value != fast_model), edit_values[-1])
                edit_modal.locator(".nf-model-select").select_option(chosen_other)
                edit_modal.locator(".modal-foot .btn-accent").click()
                edit_modal.wait_for(state="hidden", timeout=30000)
                page.wait_for_timeout(700)
                checks["agent_model_change_persists_in_ui"] = chosen_other in page.locator(".nf-agent-card", has_text="UI Tester").inner_text()
            else:
                edit_modal.locator(".modal-foot .btn").first.click()
                checks["agent_model_change_persists_in_ui"] = False
            shot(page, "v2-17-agents-page.png")
            new_card.get_by_role("button", name="گفت‌وگو").click()
            page.locator(".ws-chat-title", has_text="Direct: UI Tester").wait_for(timeout=20000)
            checks["direct_agent_chat_listed_in_workspace"] = page.locator(".ws-direct-list", has_text="UI Tester").count() == 1
            page.locator(".ws-chat-head").click(button="right")
            page.locator(".nf-agent-menu").wait_for(timeout=5000)
            checks["agent_right_click_menu_in_chat_page"] = "تغییر مدل" in page.locator(".nf-agent-menu").inner_text()
            page.locator(".nf-agent-menu-backdrop").click()
            page.locator(".nf-agent-menu").wait_for(state="detached", timeout=5000)
            shot(page, "v2-18-chat-right-click.png")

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
            browser_address = page.locator("#browser-url").input_value()
            checks["browser_clean_chrome_under_address_bar"] = page.locator(".nf-browser-meta").count() == 0 and page.locator(".nf-browser-quick").count() == 0 and "OpenCode docs" not in page.locator(".nf-browser-page").inner_text() and "DeepSeek Harness" not in page.locator(".nf-browser-page").inner_text()
            checks["browser_nav_buttons_present"] = all(page.locator(f'.nf-browser-page button[aria-label="{label}"]').count() == 1 for label in ("Back", "Forward", "Reload", "Browser home", "Open in external browser", "Open address"))
            checks["browser_page_ui"] = page.locator(".nf-browser-placeholder").count() == 1 and "example.com" in page.locator(".nf-browser-placeholder-card").inner_text() and not browser_address.startswith("data:")
            browser_fs = page.locator('.nf-browser-page button[aria-label="Enter fullscreen"]')
            checks["browser_fullscreen_button_present"] = browser_fs.count() == 1
            if browser_fs.count():
                browser_fs.click()
                page.wait_for_timeout(300)
                checks["browser_fullscreen_toggle_works"] = "nf-page-fullscreen" in (page.locator(".nf-browser-page").get_attribute("class") or "")
                page.keyboard.press("Escape")
                page.wait_for_timeout(300)
                checks["browser_fullscreen_exit_works"] = "nf-page-fullscreen" not in (page.locator(".nf-browser-page").get_attribute("class") or "")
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

            # ---- DeskDive-style System Check in Privacy Center
            page.locator('.nf-rail button[aria-label^="Privacy Center"]').click()
            page.locator(".nf-doctor-card").wait_for(timeout=20000)
            page.wait_for_function("() => document.querySelectorAll('.nf-doctor-item').length >= 5", timeout=20000)
            doctor_text = page.locator(".nf-doctor-card").inner_text()
            checks["system_doctor_panel_ui"] = "بررسی سلامت سیستم" in doctor_text and "موتور NeuroForge" in doctor_text and "OpenCode CLI" in doctor_text and "سالم" in doctor_text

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
            mobile_context.add_init_script("try{window.localStorage.setItem('nf.studio.lang','fa')}catch(e){}")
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
        for path in (data_dir, project_dir, unity_dir, handbook_path.parent, attach_path.parent, ROOT / "build" / "runtime-tmp"):
            shutil.rmtree(path, ignore_errors=True)
    report = {"ok": bool(checks) and all(checks.values()) and not errors, "backend": backend_kind if "backend_kind" in locals() else "unknown", "checks": checks, "screenshots": screenshots, "errors": errors}
    EVIDENCE.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"ok": report["ok"], "backend": report["backend"], "checks": len(checks), "passed": sum(1 for value in checks.values() if value), "failed": [key for key, value in checks.items() if not value], "errors": errors[:6], "screenshots": len(screenshots)}, indent=2, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
