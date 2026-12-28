r"""End-to-end browser verification for NeuroForge Studio 0.3 features.

Covers the new user-visible surfaces against the production React build:
per-prompt todo lists + activity steps, Goal Mode modal reaching a goal via a
mock model, Scheduled Jobs (Cron) creation and immediate run, folder/repo
Reference Learning with automatic indexing, and Prompt Enhancer fields for an
agent using any connected provider.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SCREENSHOTS = ROOT / "docs" / "screenshots"
EVIDENCE = ROOT / "docs" / "evidence" / "ui-verification-v3.json"
LOG_PATH = ROOT / "build" / "ui-verify-v3-backend.log"
def _runtime_exe() -> Path:
    for candidate in (
        ROOT / "runtime-dist" / "neuroforge-studio-runtime" / "neuroforge-studio-runtime.exe",
        ROOT / "runtime-dist" / "neuroforge-studio-runtime.exe",
    ):
        if candidate.is_file():
            return candidate
    return ROOT / "runtime-dist" / "neuroforge-studio-runtime" / "neuroforge-studio-runtime.exe"

FROZEN = _runtime_exe()
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
TOKEN = "ui-v3-token"


def free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def api(port: int, path: str, *, method: str = "GET", payload: dict | None = None, timeout: int = 40):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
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


class MockModelServer:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.goal_calls = 0
        self.lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args: Any) -> None:
                return

            def _send(self, status: int, payload: dict[str, Any]) -> None:
                data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:  # noqa: N802
                if self.path.rstrip("/").endswith("/models"):
                    self._send(200, {"data": [{"id": "ui-model"}]})
                else:
                    self._send(404, {"error": "not found"})

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
                with outer.lock:
                    outer.requests.append(body)
                    goal_call = False
                    text = "پاسخ آزمایشی مدل برای تست رابط کاربری Studio."
                    all_text = "\n".join(str(item.get("content") or "") for item in (body.get("messages") or []))
                    if "[GOAL MODE" in all_text or "persistent Goal Mode" in all_text:
                        goal_call = True
                        outer.goal_calls += 1
                        if outer.goal_calls == 1:
                            text = "تلاش اول کامل نشد.\nGOAL_STATUS: NOT_REACHED\nGOAL_SUMMARY: نمونه تست هنوز خطا داشت.\nGOAL_EVIDENCE: sample failed\nNEXT_STEP: اصلاح تست نمونه"
                        else:
                            text = "تست نمونه اصلاح شد و پاس شد.\nGOAL_STATUS: REACHED\nGOAL_SUMMARY: تست نمونه سبز شد.\nGOAL_EVIDENCE: sample 3 passed\nNEXT_STEP:"
                    response = {
                        "model": body.get("model") or "ui-model",
                        "choices": [{"message": {"role": "assistant", "content": text}}],
                        "usage": {"prompt_tokens": 30, "completion_tokens": 18},
                    }
                if not self.path.rstrip("/").endswith("/chat/completions"):
                    self._send(404, {"error": "not found"})
                    return
                self._send(200, response)
                _ = goal_call

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def main() -> int:
    SCREENSHOTS.mkdir(parents=True, exist_ok=True)
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    work_root = ROOT / "build" / "ui-v3-work"
    if work_root.exists():
        shutil.rmtree(work_root, ignore_errors=True)
    work_root.mkdir(parents=True, exist_ok=True)
    data_dir = work_root / "data"
    project_dir = work_root / "project"
    ref_folder = work_root / "tools_reference"
    project_dir.mkdir(parents=True, exist_ok=True)
    ref_folder.mkdir(parents=True, exist_ok=True)
    (project_dir / "README.md").write_text("# UI v3 Demo Project\n\nThis project verifies the Studio 0.3 interface.\n", encoding="utf-8")
    (project_dir / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8")
    (ref_folder / "README.md").write_text(
        "# Studio UI Tools Reference\n\nThe Nebula UI proof checklist requires a screenshot for every release and two reviewers. "
        "Use the sealed checklist before publishing any build.\n",
        encoding="utf-8",
    )
    (ref_folder / "tool.py").write_text("def ui_ready():\n    return True\n", encoding="utf-8")

    port = free_port()
    mock = MockModelServer()
    env = os.environ.copy()
    env["STUDIO_VOICE_AUTO_DOWNLOAD"] = "0"
    env["STUDIO_REMOTE_DISABLE"] = "1"
    env["STUDIO_SCHEDULER_DISABLE"] = "1"
    runtime_tmp = ROOT / "build" / "runtime-tmp"
    runtime_tmp.mkdir(parents=True, exist_ok=True)
    env["TEMP"] = env["TMP"] = env["TMPDIR"] = str(runtime_tmp)
    use_source = os.environ.get("STUDIO_UI_USE_SOURCE") == "1" or not FROZEN.is_file()
    if use_source:
        env["PYTHONPATH"] = str(ROOT / "backend")
        env["PYTHONUTF8"] = "1"
        command = [str(PYTHON), "-m", "studio_backend", "serve", "--port", str(port), "--token", TOKEN, "--data-dir", str(data_dir), "--static-dir", str(ROOT / "desktop" / "frontend" / "dist"), "--neuroforge-source", os.environ.get("NEUROFORGE_SOURCE", str(ROOT.parent / "NeuroForge-v2"))]
        backend_kind = "source-python"
    else:
        command = [str(FROZEN), "serve", "--port", str(port), "--token", TOKEN, "--data-dir", str(data_dir), "--static-dir", str(ROOT / "desktop" / "frontend" / "dist")]
        backend_kind = "frozen-runtime"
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
        project = api(port, "/api/projects", method="POST", payload={"name": "UI v3 Demo", "path": str(project_dir), "description": "Browser verification for Studio 0.3"})
        api(port, f"/api/projects/{project['id']}/rooms", method="POST", payload={"name": "V3 Chat", "kind": "team", "category": "General", "agent_ids": ["agt_karen"]})
        connected = api(
            port,
            "/api/providers/connect",
            method="POST",
            payload={"name": "UI Mock Model", "kind": "openai-compatible", "base_url": mock.base_url, "api_key": "ui-key", "models": ["ui-model"], "model": "ui-model"},
        )
        provider_id = connected["provider"]["id"]
        api(port, f"/api/providers/{provider_id}/set-karen", method="POST", payload={"model": "ui-model"})
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            context = browser.new_context(viewport={"width": 1440, "height": 940}, accept_downloads=True)
            context.add_init_script("try{window.localStorage.setItem('nf.studio.lang','fa')}catch(e){}")
            page = context.new_page()
            page.on("console", lambda msg: errors.append(f"console.{msg.type}: {msg.text[:320]}") if msg.type == "error" else None)
            page.on("pageerror", lambda exc: errors.append(f"pageerror: {str(exc)[:320]}"))
            page.route("**/api/voice/tts", lambda route: route.fulfill(status=200, content_type="audio/mpeg", body=b"ID3" + b"\x00" * 1024))
            base = f"http://127.0.0.1:{port}/?token={TOKEN}"
            page.goto(base, wait_until="domcontentloaded")
            page.locator(".ws-welcome h1").wait_for(timeout=30000)
            page.locator(".ws-tree", has_text="UI v3 Demo").wait_for(timeout=15000)
            checks["new_rail_cron_button_present"] = page.locator('.nf-rail button[aria-label^="Scheduled Jobs"]').count() == 1
            page.locator(".ws-tree .ws-room-row", has_text="V3 Chat").click()
            page.locator(".ws-chat-title", has_text="V3 Chat").wait_for(timeout=20000)

            # ---- 1) Prompt todo list + activity steps inside chat and Tasks tab
            composer = page.locator(".ws-composer-wrap textarea[aria-label='Message']")
            composer.fill("یک داستان کوتاه دربارهٔ یک مسافر بنویس")
            page.locator(".ws-composer-wrap button[aria-label='Send message']").click()
            page.locator(".nf-msg-row.agent", has_text="پاسخ آزمایشی مدل").wait_for(timeout=60000)
            page.locator(".nf-chatstream .nf-run-plan").last.wait_for(timeout=20000)
            plan_text = page.locator(".nf-chatstream .nf-run-plan").last.inner_text()
            checks["chat_prompt_todo_card_visible"] = "todo و مراحل این کار" in plan_text and ("Todo کلی" in plan_text or "todo" in plan_text)
            page.locator(".ws-inspector-tabs button", has_text="Tasks").click()
            page.locator(".ws-inspector .ws-run-prompt").first.wait_for(timeout=20000)
            page.locator(".ws-inspector .nf-todolist").first.wait_for(timeout=20000)
            inspector_text = page.locator(".ws-inspector").inner_text()
            checks["tasks_tab_lists_prompt_todos"] = "Todo کلی این پرامپت" in inspector_text and "مراحل انجام کار" in inspector_text and "todo " in inspector_text
            checks["tasks_tab_activity_steps_grouped_under_todo"] = page.locator(".ws-inspector .nf-taskpanel").count() >= 1 and page.locator(".ws-inspector .nf-taskpanel .nf-steplist").count() >= 1
            shot(page, "v3-01-tasks-todo.png")

            # ---- 2) Goal Mode modal achieves a goal only after two attempts
            page.locator('button[aria-label="Goal Mode for UI v3 Demo"]').click()
            goal_dialog = page.get_by_role("dialog")
            goal_dialog.wait_for(timeout=20000)
            goal_dialog.locator('textarea[aria-label="هدف حالت هدف"]').fill("تست‌های نمونه سبز شوند")
            goal_dialog.get_by_role("button", name="شروع حالت هدف").click()
            page.wait_for_function("() => { const d = document.querySelector('[role=dialog]'); return d && d.innerText.includes('هدف محقق شد'); }", timeout=120000)
            goal_text = goal_dialog.inner_text()
            checks["goal_modal_started_and_achieved"] = "هدف محقق شد" in goal_text and "تست‌های نمونه سبز شوند" in goal_text and "تلاش‌ها (2)" in goal_text
            checks["goal_modal_shows_attempt_evidence"] = "تست نمونه سبز شد" in goal_text and "sample 3 passed" in goal_text and "نمونه تست هنوز خطا داشت" in goal_text
            goal_live_text = goal_dialog.locator(".nf-goal-live").inner_text()
            checks["goal_modal_shows_live_run_progress"] = goal_dialog.locator(".nf-goal-live .nf-taskpanel").count() == 1 and "100%" in goal_live_text and "در حال انجام" in goal_live_text
            shot(page, "v3-02-goal-achieved.png")
            goal_dialog.get_by_role("button", name="بستن").click()
            goal_dialog.wait_for(state="hidden", timeout=15000)

            # ---- 2b) Operations shows Goal Mode's live run/tasks instead of an idle empty room
            page.locator('.nf-rail button[aria-label^="Operations"]').click()
            goal_pane = page.locator(".ops-pane", has_text="Goal Mode")
            goal_pane.wait_for(timeout=20000)
            page.wait_for_function("() => { const p = Array.from(document.querySelectorAll('.ops-pane')).find((el) => el.innerText.includes('Goal Mode')); return p && p.querySelector('.ops-live-block') && p.querySelector('.ops-live-task'); }", timeout=20000)
            goal_pane_text = goal_pane.inner_text()
            goal_pane_status = goal_pane.locator(".ops-pane-status").inner_text()
            checks["ops_goal_pane_not_idle_and_shows_status"] = "goal achieved" in goal_pane_status and "idle" not in goal_pane_status.lower()
            checks["ops_goal_pane_shows_live_task_rows"] = "GOAL MODE" in goal_pane_text and goal_pane.locator(".ops-live-block").count() == 1 and goal_pane.locator(".ops-live-task").count() >= 1
            shot(page, "v3-07-ops-goal-live.png")

            # ---- 3) Cron Jobs page: create daily job, run now, see status
            page.locator('.nf-rail button[aria-label^="Scheduled Jobs"]').click()
            page.get_by_role("heading", name="زمان‌بندی کارها (Cron Jobs)").wait_for(timeout=20000)
            page.locator("#new-schedule-btn").click()
            schedule_dialog = page.get_by_role("dialog")
            schedule_dialog.wait_for(timeout=15000)
            schedule_dialog.locator('input[aria-label="نام زمان‌بندی"]').fill("UI Daily Check")
            schedule_dialog.locator('textarea[aria-label="متن کار زمان‌بندی"]').fill("پروژه الان کجاست؟")
            schedule_dialog.get_by_role("button", name="ساخت زمان‌بندی").click()
            schedule_dialog.wait_for(state="hidden", timeout=15000)
            card = page.locator(".nf-schedule-card", has_text="UI Daily Check")
            card.wait_for(timeout=20000)
            card_text = card.inner_text()
            checks["schedule_created_ui"] = "هر روز ساعت 09:00" in card_text and "پروژه الان کجاست؟" in card_text
            card.get_by_role("button", name="اجرای فوری").click()
            page.wait_for_function("() => { const c = Array.from(document.querySelectorAll('.nf-schedule-card')).find((el) => el.innerText.includes('UI Daily Check')); return c && c.innerText.includes('dispatched'); }", timeout=25000)
            checks["schedule_run_now_dispatched_ui"] = "dispatched" in card.inner_text()
            shot(page, "v3-03-schedules.png")

            # ---- 4) Folder/repo Reference Learning: add folder, wait ready, verify UI & API
            page.locator('.nf-rail button[aria-label^="Reference Learning"]').click()
            page.get_by_role("heading", name="Reference Learning").wait_for(timeout=20000)
            page.locator("#add-folder-btn").click()
            folder_dialog = page.get_by_role("dialog")
            folder_dialog.wait_for(timeout=15000)
            folder_dialog.locator('input[aria-label="مسیر پوشهٔ مرجع"]').fill(str(ref_folder))
            folder_dialog.locator('input[placeholder="مثلاً ابزارهای سئو یا ابزارهای ساخت ویدیو"]').fill("UI Tools Folder")
            folder_dialog.get_by_role("button", name="ثبت و یادگیری پوشه").click()
            page.locator(".nf-reference-card", has_text="UI Tools Folder").wait_for(timeout=25000)
            page.wait_for_function("() => { const c = Array.from(document.querySelectorAll('.nf-reference-card')).find((el) => el.innerText.includes('UI Tools Folder')); return c && c.innerText.includes('chunks'); }", timeout=30000)
            ref_card_text = page.locator(".nf-reference-card", has_text="UI Tools Folder").inner_text()
            checks["reference_folder_card_ready_ui"] = "پوشه / ریپو" in ref_card_text and "UI Tools Folder" in ref_card_text and "chunks" in ref_card_text and str(ref_folder.resolve()) in ref_card_text
            references = api(port, "/api/references")
            folder_record = next((item for item in references if item.get("title") == "UI Tools Folder"), None)
            checks["reference_folder_api_kind_and_root"] = bool(folder_record and folder_record.get("kind") == "folder" and folder_record.get("root_path") == str(ref_folder.resolve()) and folder_record.get("chunks_count", 0) >= 1)
            shot(page, "v3-04-references-folder.png")

            # ---- 5) Prompt Enhancer fields for an agent + connected provider/model list
            page.locator('.nf-rail button[aria-label^="Agents"]').click()
            page.get_by_role("heading", name="ایجنت‌ها").wait_for(timeout=20000)
            page.locator(".nf-agents-hero .btn-accent").click()
            agent_dialog = page.get_by_role("dialog")
            agent_dialog.wait_for(timeout=20000)
            checks["agent_has_consultant_and_prompt_enhancer_controls"] = agent_dialog.locator(".nf-consultant-box").count() == 1 and agent_dialog.locator(".nf-enhancer-box").count() == 1
            enhancer_box = agent_dialog.locator(".nf-enhancer-box")
            enhancer_box.locator('input[type="checkbox"]').first.check()
            provider_select = enhancer_box.locator('select[aria-label="پرووایدر Prompt Enhancer"]')
            provider_select.wait_for(timeout=10000)
            provider_options = provider_select.locator("option").evaluate_all("els => els.map((e) => ({ value: e.value, text: e.textContent || '' }))")
            checks["prompt_enhancer_lists_connected_provider"] = any(item["value"] == provider_id for item in provider_options)
            provider_select.select_option(provider_id)
            page.wait_for_function("() => { const box = document.querySelector('.nf-enhancer-box'); return box && Array.from(box.querySelectorAll('option')).some((o) => o.value === 'ui-model'); }", timeout=12000)
            model_select = enhancer_box.locator('select[aria-label="مدل Prompt Enhancer"]')
            model_options = model_select.locator("option").evaluate_all("els => els.map((e) => e.value)")
            checks["prompt_enhancer_lists_models_of_any_provider"] = "ui-model" in model_options
            if model_select.input_value() != "ui-model":
                model_select.select_option("ui-model")
            agent_dialog.locator("input").first.fill("UI Enhancer Agent")
            agent_dialog.get_by_role("button", name="ساخت ایجنت").click()
            agent_dialog.wait_for(state="hidden", timeout=25000)
            page.locator(".nf-agent-card", has_text="UI Enhancer Agent").wait_for(timeout=20000)
            checks["agent_created_with_prompt_enhancer_badge"] = "Prompt Enhancer فعال" in page.locator(".nf-agent-card", has_text="UI Enhancer Agent").inner_text()
            shot(page, "v3-05-prompt-enhancer.png")
            page.get_by_role("button", name="گفت‌وگو").last.wait_for(timeout=10000)
            context.close()

            # ---- 6) Task Board page also shows per-prompt todo lists
            context2 = browser.new_context(viewport={"width": 1440, "height": 940})
            context2.add_init_script("try{window.localStorage.setItem('nf.studio.lang','fa')}catch(e){}")
            page2 = context2.new_page()
            page2.on("console", lambda msg: errors.append(f"console.{msg.type}: {msg.text[:320]}") if msg.type == "error" else None)
            page2.on("pageerror", lambda exc: errors.append(f"pageerror: {str(exc)[:320]}"))
            page2.goto(base, wait_until="domcontentloaded")
            page2.locator(".ws-welcome h1").wait_for(timeout=30000)
            page2.locator('.nf-rail button[aria-label="All tools"]').click()
            page2.get_by_role("heading", name="All tools").wait_for(timeout=20000)
            page2.locator(".nf-more-card", has_text="Task Board").click()
            page2.locator(".nf-prompt-todos-section").wait_for(timeout=25000)
            page2.locator(".nf-prompt-todos-section .nf-taskpanel").first.wait_for(timeout=25000)
            task_board_text = page2.locator(".nf-prompt-todos-section").inner_text()
            checks["task_board_page_shows_prompt_todos"] = "Todo هر پرامپت" in task_board_text and page2.locator(".nf-prompt-todos-section .nf-taskpanel").count() >= 1
            shot(page2, "v3-06-task-board-todos.png")
            context2.close()
            checks["no_console_or_page_errors"] = len(errors) == 0
            browser.close()
            if not all(checks.values()):
                missing = [key for key, value in checks.items() if not value]
                errors.append("failed checks: " + ", ".join(missing))
    except Exception as exc:
        errors.append(f"{type(exc).__name__}: {exc}")
    finally:
        kill_tree(proc)
        mock.close()
        try:
            log.close()
        except Exception:
            pass
    report = {
        "backend": backend_kind,
        "ok": bool(checks) and all(checks.values()) and not errors,
        "checks": checks,
        "passed": sum(1 for value in checks.values() if value),
        "total": len(checks),
        "screenshots": screenshots,
        "errors": errors,
        "finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    EVIDENCE.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"ok": report["ok"], "passed": report["passed"], "total": report["total"], "errors": errors[:5]}, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
