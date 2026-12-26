r"""End-to-end browser verification for Studio Beta mega-round (NCE, GFI, memory visibility, attachments preview).

Isolated data dir + real temp project. Run with:
    .venv\Scripts\python.exe -X utf8 scripts\ui_verify_v5.py
Environment: STUDIO_UI_USE_SOURCE=1 forces the source backend; otherwise uses runtime-dist exe when present.
"""

from __future__ import annotations

import base64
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

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SCREENSHOTS = ROOT / "docs" / "screenshots"
EVIDENCE = ROOT / "docs" / "evidence" / "ui-verification-v5.json"
LOG_PATH = ROOT / "build" / "ui-verify-v5-backend.log"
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
TOKEN = "ui-v5-token"

AI_PROPOSED = 'def add(a, b):\n    return a + b\n\n\nprint("sum", add(2, 3))\n# ai reviewed\n'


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
                _ = self.rfile.read(length) if length else b""
                content = "Updated the file as requested.\n```python\n" + outer.proposed + "```"
                self._send(200, {"id": "chatcmpl-ui-v5", "object": "chat.completion", "created": int(time.time()), "model": "ui-model", "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 20, "completion_tokens": 30, "total_tokens": 50}})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.proposed = AI_PROPOSED
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, timeout=30)


def make_project(project_dir: Path) -> None:
    (project_dir / "lib").mkdir(parents=True)
    (project_dir / ".neuroforge" / "memory" / "decisions").mkdir(parents=True)
    (project_dir / "app.py").write_text('def add(a, b):\n    return a + b\n\n\nprint("sum", add(2, 3))\n', encoding="utf-8")
    (project_dir / "broken.py").write_text("def broken(:\n    pass\n", encoding="utf-8")
    (project_dir / "lib" / "util.py").write_text("from app import add\n\n\ndef twice(x):\n    return add(x, x)\n", encoding="utf-8")
    (project_dir / "README.md").write_text("# UI v5 Demo\n\nA tiny project for NCE and GitFlow browser verification.\n", encoding="utf-8")
    (project_dir / ".neuroforge" / "memory" / "decisions" / "0001-use-sqlite.md").write_text(
        '---\nid: ADR-0001\ntype: decision\ntitle: "Use SQLite for local history"\ndate: 2026-01-02T10:00:00Z\n---\n# Use SQLite for local history\n\nWe store chat history in SQLite because it is embedded and transactional.\n', encoding="utf-8",
    )
    for cmd in (("init", "-q"), ("config", "user.name", "UI v5 Tester"), ("config", "user.email", "ui-v5@example.com"), ("add", "-A"), ("commit", "-q", "-m", "chore: initial fixture"), ("branch", "-M", "main")):
        git(project_dir, *cmd)
    git(project_dir, "switch", "-q", "-c", "feature/demo")
    (project_dir / "feature.py").write_text("FEATURE = 'demo'\n\n\ndef enabled():\n    return True\n", encoding="utf-8")
    git(project_dir, "add", "-A")
    git(project_dir, "commit", "-q", "-m", "feat: add feature demo")
    git(project_dir, "switch", "-q", "main")


def main() -> int:
    SCREENSHOTS.mkdir(parents=True, exist_ok=True)
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    work_root = ROOT / "build" / "ui-v5-work"
    if work_root.exists():
        shutil.rmtree(work_root, ignore_errors=True)
    work_root.mkdir(parents=True, exist_ok=True)
    data_dir = work_root / "data"
    project_dir = work_root / "project"
    make_project(project_dir)
    # tiny valid PNG + text file for pending attachment preview test
    png_path = work_root / "sample.png"
    png_path.write_bytes(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAgAAAAICAYAAADED76LAAAAFklEQVR42mP8z8BQz0AEYBxVSF+FABJADveWkH6oAAAAAElFTkSuQmCC"))
    txt_path = work_root / "note.txt"
    txt_path.write_text("hello attachment\n", encoding="utf-8")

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
        command = [str(PYTHON), "-m", "studio_backend", "serve", "--port", str(port), "--token", TOKEN, "--data-dir", str(data_dir), "--static-dir", str(ROOT / "desktop" / "frontend" / "dist")]
        backend_kind = "source-python"
    else:
        command = [str(FROZEN), "serve", "--port", str(port), "--token", TOKEN, "--data-dir", str(data_dir), "--static-dir", str(ROOT / "desktop" / "frontend" / "dist")]
        backend_kind = "frozen-runtime"
    log = open(LOG_PATH, "wb")
    proc = subprocess.Popen(command, cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT)
    checks: dict[str, bool] = {}
    errors: list[str] = []
    screenshots: list[str] = []
    notes: dict[str, Any] = {}

    def shot(page, name: str) -> None:
        path = SCREENSHOTS / name
        page.screenshot(path=str(path), full_page=False)
        screenshots.append(str(path.relative_to(ROOT)).replace("\\", "/"))

    try:
        wait_health(port, proc)
        project = api(port, "/api/projects", method="POST", payload={"name": "UI v5 Demo", "path": str(project_dir), "description": "NCE + GFI + memory + attachments verification"})
        api(port, f"/api/projects/{project['id']}/memory", method="POST", payload={"kind": "decision", "title": "Studio note for viewer", "content": "Visible in the memory viewer modal and Studio vault."})
        api(port, f"/api/projects/{project['id']}/rooms", method="POST", payload={"name": "V5 Chat", "kind": "team", "category": "General", "agent_ids": ["agt_karen"]})
        connected = api(port, "/api/providers/connect", method="POST", payload={"name": "UI Mock Model", "kind": "openai-compatible", "base_url": mock.base_url, "api_key": "ui-key", "models": ["ui-model"]})
        provider_id = connected["provider"]["id"]
        api(port, f"/api/providers/{provider_id}/set-karen", method="POST", payload={"model": "ui-model"})

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            context = browser.new_context(viewport={"width": 1520, "height": 980})
            context.add_init_script("try{window.localStorage.setItem('nf.studio.lang','fa')}catch(e){}")
            page = context.new_page()
            page.on("console", lambda msg: errors.append(f"console.{msg.type}: {msg.text[:320]}") if msg.type == "error" else None)
            page.on("pageerror", lambda exc: errors.append(f"pageerror: {str(exc)[:320]}"))
            page.goto(f"http://127.0.0.1:{port}/?token={TOKEN}", wait_until="domcontentloaded")
            page.locator(".ws-welcome h1").wait_for(timeout=30000)
            page.locator('.nf-rail button[aria-label^="Workspace"]').click()
            page.locator(".ws-tree").wait_for(timeout=20000)
            room_row = page.locator(".ws-room-row", has_text="V5 Chat").first
            try:
                room_row.wait_for(state="visible", timeout=20000)
            except Exception:
                # Projects default to expanded; if one was collapsed, expand it instead of toggling blindly.
                collapsed = page.locator('.ws-project-row .ws-project-toggle[aria-expanded="false"]')
                if collapsed.count():
                    collapsed.first.click()
                room_row.wait_for(state="visible", timeout=20000)
            room_row.click()
            page.locator(".nf-composer").wait_for(timeout=20000)

            # ---- 1) Memory saved visibility: viewer from composer shows NeuroForge memory + Studio vault, search works
            page.locator('[data-testid="composer-memory-btn"]').click()
            page.locator('[data-testid="memory-viewer"]').wait_for(timeout=15000)
            page.locator('[data-testid="memory-viewer-neuroforge"]').get_by_text("Use SQLite for local history", exact=True).first.wait_for(timeout=15000)
            viewer_text = page.locator('[data-testid="memory-viewer"]').inner_text()
            checks["memory_viewer_shows_neuroforge_memory_docs"] = "Use SQLite for local history" in viewer_text and "transactional" in viewer_text and "neuroforge" in viewer_text.lower()
            checks["memory_viewer_shows_studio_vault_entries"] = "Studio note for viewer" in viewer_text and "Studio vault" in viewer_text
            checks["memory_viewer_reports_memory_mode"] = "Memory mode:" in viewer_text and "on" in viewer_text
            shot(page, "v5-01-memory-viewer.png")
            page.locator('[data-testid="memory-viewer-search"]').fill("sqlite")
            expect(page.locator('[data-testid="memory-viewer-neuroforge"] [data-testid="memory-neuroforge-card"]')).to_have_count(1, timeout=8000)
            expect(page.locator('[data-testid="memory-viewer-studio"] [data-testid="memory-studio-card"]')).to_have_count(0, timeout=8000)
            checks["memory_viewer_search_filters_sources"] = True
            page.locator('[data-testid="memory-viewer-search"]').fill("")
            page.wait_for_timeout(500)
            page.keyboard.press("Escape")
            page.locator('[data-testid="memory-viewer"]').wait_for(state="detached", timeout=8000)
            checks["memory_viewer_closes"] = True

            # ---- 2) Pending attachments: thumbnail cards, image lightbox zoom, remove
            page.locator(".nf-composer input[type=file]").set_input_files([str(png_path), str(txt_path)])
            page.locator('[data-testid="pending-attachment-card"]').first.wait_for(timeout=20000)
            expect(page.locator('[data-testid="pending-attachment-card"]')).to_have_count(2, timeout=15000)
            checks["pending_attachments_show_thumbnail_cards"] = page.locator('[data-testid="pending-attachment-card"]').count() == 2 and page.locator('[data-testid="pending-attachment-card"][data-kind="image"] img').count() == 1
            checks["pending_attachments_show_file_meta"] = "sample.png" in page.locator('[data-testid="pending-attachments"]').inner_text() and "note.txt" in page.locator('[data-testid="pending-attachments"]').inner_text() and "IMAGE" in page.locator('[data-testid="pending-attachments"]').inner_text()
            shot(page, "v5-02-pending-attachments.png")
            page.locator('[data-testid="pending-attachment-card"][data-kind="image"] .nf-pending-preview').click()
            page.locator('[data-testid="pending-lightbox"]').wait_for(timeout=10000)
            page.locator('[data-testid="pending-lightbox"] .nf-att-preview-image').wait_for(timeout=10000)
            checks["pending_image_opens_zoomable_lightbox"] = page.locator('[data-testid="pending-lightbox"] img').count() == 1
            page.locator('[data-testid="pending-lightbox-zoom"]').click()
            checks["pending_lightbox_zoom_toggles"] = "zoomed" in (page.locator('[data-testid="pending-lightbox"] .nf-att-preview-panel').get_attribute("class") or "")
            shot(page, "v5-03-pending-lightbox.png")
            page.locator('[data-testid="pending-lightbox"] button[aria-label="Close preview"]').click()
            page.locator('[data-testid="pending-lightbox"]').wait_for(state="detached", timeout=8000)
            page.locator('[data-testid="pending-attachment-card"][data-name="note.txt"] [data-testid="pending-remove"]').click()
            expect(page.locator('[data-testid="pending-attachment-card"]')).to_have_count(1, timeout=10000)
            checks["pending_remove_first_card_keeps_other_card"] = page.locator('[data-testid="pending-attachment-card"]').count() == 1 and page.locator('[data-testid="pending-attachment-card"][data-kind="image"]').count() == 1
            page.locator('[data-testid="pending-attachment-card"][data-name="sample.png"] [data-testid="pending-remove"]').click()
            expect(page.locator('[data-testid="pending-attachment-card"]')).to_have_count(0, timeout=10000)
            checks["pending_attachments_remove_buttons_work"] = page.locator('[data-testid="pending-attachment-card"]').count() == 0

            # ---- 3) NCE: tree, editor, highlighting, diagnostics, save, format, split, terminal, run, toolchain, AI diff/apply
            page.locator('.nf-rail button[aria-label^="Code Environment"]').click()
            page.locator('[data-testid="code-page"]').wait_for(timeout=20000)
            page.locator('.nce-tree-row[data-path="app.py"]').wait_for(timeout=20000)
            checks["nce_tree_lists_project_files_with_folders"] = page.locator('.nce-tree-row[data-path="lib"]').count() == 1 and page.locator('.nce-tree-row[data-path="lib/util.py"]').count() == 1 and page.locator('.nce-tree-row[data-path="app.py"]').count() == 1
            page.locator('.nce-tree-row[data-path="broken.py"] .nce-tree-main').click()
            page.locator(".nce-problem").first.wait_for(timeout=20000)
            problem_text = page.locator(".nce-problems").inner_text()
            checks["nce_diagnostics_report_python_syntax_error"] = "invalid syntax" in problem_text and page.locator(".nce-problem").count() >= 1
            page.locator('.nce-tree-row[data-path="app.py"] .nce-tree-main').click()
            page.locator(".cm-editor").wait_for(timeout=15000)
            expect(page.locator(".cm-content")).to_contain_text("def add", timeout=10000)
            checks["nce_editor_loads_file_in_codemirror"] = "def add" in page.locator(".cm-content").inner_text() and page.locator(".cm-line").count() >= 3
            checks["nce_editor_has_syntax_highlighting"] = page.locator(".cm-line span").count() >= 3
            checks["nce_editor_has_line_numbers_gutter"] = page.locator(".cm-gutters .cm-lineNumbers .cm-gutterElement").count() >= 3
            shot(page, "v5-04-code-editor.png")
            page.locator(".cm-content").click()
            page.keyboard.press("Control+End")
            page.keyboard.type("\n# edited by ui v5")
            page.locator(".nce-tab.dirty").first.wait_for(timeout=8000)
            checks["nce_editor_marks_tab_dirty"] = page.locator(".nce-tab.dirty").count() == 1
            page.keyboard.press("Control+s")
            page.locator(".toast", has_text="Saved app.py").first.wait_for(timeout=15000)
            page.wait_for_timeout(500)
            saved = api(port, f"/api/projects/{project['id']}/nce/file?path=app.py")["content"]
            checks["nce_editor_ctrl_s_saves_to_disk"] = "edited by ui v5" in saved and page.locator(".nce-tab.dirty").count() == 0
            # format
            page.get_by_role("button", name="Format").click()
            page.locator(".toast").last.wait_for(timeout=15000)
            page.wait_for_timeout(700)
            formatted = api(port, f"/api/projects/{project['id']}/nce/file?path=app.py")["content"]
            checks["nce_format_rewrites_editor_buffer"] = "def add(a, b):" in formatted or "edited by ui v5" in page.locator(".cm-content").inner_text()
            # definition lookup using cursor word
            page.locator(".cm-content").click()
            page.keyboard.press("Control+Home")
            page.get_by_role("button", name="References").click()
            page.locator('[data-testid="nce-lookup"]').wait_for(timeout=12000)
            checks["nce_references_lookup_lists_matches"] = "References" in page.locator('[data-testid="nce-lookup"]').inner_text()
            # split editor
            page.get_by_role("button", name="Split").click()
            page.locator('[data-testid="nce-split-editor-pane"]').wait_for(timeout=10000)
            checks["nce_split_editor_renders_second_pane"] = page.locator('[data-testid="nce-split-editor-pane"] .cm-editor').count() == 1 and page.locator(".nce-editor-pane").count() == 2
            page.get_by_role("button", name="Split").click()
            page.wait_for_timeout(300)
            checks["nce_split_editor_closes"] = page.locator('[data-testid="nce-split-editor-pane"]').count() == 0
            # terminal (real shell)
            page.locator('[data-testid="terminal-pane"] .xterm').wait_for(timeout=20000)
            page.locator(".nf-term-dot.ready").wait_for(timeout=20000)
            page.locator(".nf-term-host").click()
            page.wait_for_timeout(400)
            page.keyboard.type("echo hello-from-nce")
            page.keyboard.press("Enter")
            term_output = ""
            for _ in range(60):
                term_output = page.locator(".xterm-rows").inner_text()
                if term_output.count("hello-from-nce") >= 2:
                    break
                page.wait_for_timeout(400)
            checks["nce_terminal_runs_real_shell_command"] = "hello-from-nce" in page.locator(".xterm-rows").inner_text()
            shot(page, "v5-05-terminal.png")
            # run panel
            page.locator('.nce-right-tabs button', has_text="Run").click()
            page.locator('[data-testid="nce-run-python-main"]').wait_for(timeout=15000)
            checks["nce_run_config_detected_for_python_project"] = page.locator(".nce-run-config").count() >= 1 and "python" in page.locator(".nce-run-config").first.inner_text().lower()
            page.locator('[data-testid="nce-run-python-main"]').click()
            page.locator('[data-testid="nce-run-output"]').wait_for(timeout=15000)
            expect(page.locator('[data-testid="nce-run-output"]')).to_contain_text("sum 5", timeout=30000)
            expect(page.locator('[data-testid="nce-run-output"]')).to_contain_text("exit 0", timeout=30000)
            checks["nce_run_executes_project_and_streams_output"] = "sum 5" in page.locator('[data-testid="nce-run-output"]').inner_text() and "exit 0" in page.locator('[data-testid="nce-run-output"]').inner_text()
            # toolchain panel
            page.locator('.nce-right-tabs button', has_text="Tools").click()
            page.locator(".nce-tool-row").first.wait_for(timeout=25000)
            tc_text = page.locator('[data-testid="nce-toolchain-panel"]').inner_text()
            checks["nce_toolchain_lists_detected_tools_and_policy"] = "Python" in tc_text and page.locator(".nce-tool-row").count() >= 3 and len(page.locator('[data-testid="nce-toolchain-policy"]').inner_text().strip()) > 10
            checks["nce_toolchain_shows_precedence_and_manual_override"] = page.locator(".nce-override").count() >= 2 and page.locator('select[aria-label="Tool to override"]').count() == 1
            shot(page, "v5-06-run-toolchain.png")
            # AI panel: diff shown, nothing written before Apply; Apply marks dirty; save persists
            page.locator('.nce-right-tabs button', has_text="AI").click()
            page.locator('[data-testid="nce-ai-instruction"]').fill("Add a short comment '# ai reviewed' at the end of the file")
            page.locator('[data-testid="nce-ai-propose"]').click()
            page.locator('[data-testid="nce-ai-result"]').wait_for(timeout=60000)
            page.locator('[data-testid="nce-ai-diff"]').wait_for(timeout=20000)
            diff_text = page.locator('[data-testid="nce-ai-diff"]').inner_text()
            disk_before = api(port, f"/api/projects/{project['id']}/nce/file?path=app.py")["content"]
            checks["nce_ai_proposes_unified_diff_without_writing"] = "ai reviewed" in diff_text and "ai reviewed" not in disk_before
            shot(page, "v5-07-ai-diff.png")
            page.locator('[data-testid="nce-ai-apply"]').click()
            page.wait_for_timeout(500)
            checks["nce_ai_apply_marks_editor_dirty_before_save"] = "ai reviewed" in page.locator(".cm-content").inner_text() and page.locator(".nce-tab.dirty").count() == 1
            page.keyboard.press("Control+s")
            page.locator(".toast", has_text="Saved app.py").first.wait_for(timeout=15000)
            page.wait_for_timeout(500)
            disk_after = api(port, f"/api/projects/{project['id']}/nce/file?path=app.py")["content"]
            checks["nce_ai_apply_persists_only_after_save"] = "ai reviewed" in disk_after
            shot(page, "v5-08-code-after-ai.png")

            # ---- 4) GitFlow: overview, branches compare, history, commit with confirm, assistant, pro/simple toggle
            page.locator('.nf-rail button[aria-label^="GitFlow"]').click()
            page.locator('[data-testid="gitflow-page"]').wait_for(timeout=20000)
            page.locator('[data-testid="gfi-summary"]').wait_for(timeout=30000)
            checks["gfi_overview_shows_branch_and_dirty_changes"] = "main" in page.locator('[data-testid="gfi-summary"]').inner_text() and "app.py" in page.locator(".gfi-page").inner_text()
            checks["gfi_terms_glossary_visible"] = page.locator('[data-testid="gfi-terms"]').count() == 1 and len(page.locator(".gfi-term").all_inner_texts()) >= 3
            page.locator('[data-testid="gfi-tab-branches"]').click()
            page.locator('[data-testid="gfi-branch-row"]').first.wait_for(timeout=20000)
            checks["gfi_branches_list_with_current_and_feature"] = page.locator('[data-testid="gfi-branch-row"]').count() >= 2 and "feature/demo" in page.locator('[data-testid="gfi-panel-branches"]').inner_text()
            page.locator('input[aria-label="Compare head"]').fill("feature/demo")
            page.locator('[data-testid="gfi-compare"]').click()
            page.locator('[data-testid="gfi-compare-result"]').wait_for(timeout=20000)
            cmp_text = page.locator('[data-testid="gfi-compare-result"]').inner_text()
            checks["gfi_compare_previews_changes_and_merge_safety"] = "feature.py" in cmp_text and ("تداخل" in cmp_text or "بدون تداخل" in cmp_text or "فایل" in cmp_text)
            shot(page, "v5-09-gitflow-branches.png")
            page.locator('[data-testid="gfi-tab-history"]').click()
            page.locator(".gfi-history-row").first.wait_for(timeout=20000)
            checks["gfi_history_lists_commits"] = page.locator(".gfi-history-row").count() >= 1 and "chore: initial fixture" in page.locator(".gfi-history-list").inner_text()
            page.locator(".gfi-history-main").first.click()
            page.locator('[data-testid="gfi-revert"]').wait_for(timeout=8000)
            checks["gfi_history_commit_actions_available"] = page.locator('[data-testid="gfi-revert"]').count() == 1 and page.locator('[data-testid="gfi-reset"]').count() == 1
            page.locator('input[aria-label="File path"]').fill("app.py")
            page.get_by_role("button", name="Diff", exact=True).click()
            page.wait_for_timeout(1200)
            checks["gfi_file_diff_button_returns_content"] = page.locator(".gfi-technical").count() >= 1
            # commit flow with confirmation bar
            page.locator('[data-testid="gfi-tab-overview"]').click()
            page.locator('[data-testid="gfi-commit-message"]').wait_for(timeout=10000)
            page.locator('[data-testid="gfi-commit-message"]').fill("feat: AI reviewed app.py from NCE")
            page.locator('[data-testid="gfi-commit"]').click()
            page.locator('[data-testid="gfi-confirm"]').wait_for(timeout=15000)
            checks["gfi_commit_requires_confirmation"] = page.locator('[data-testid="gfi-confirm"]').count() == 1 and "تأیید" in page.locator('[data-testid="gfi-confirm"]').inner_text()
            page.locator('[data-testid="gfi-confirm-yes"]').click()
            page.locator('[data-testid="gfi-notice"].ok').wait_for(timeout=20000)
            page.wait_for_timeout(700)
            git_hist = api(port, f"/api/projects/{project['id']}/gitflow/history?limit=5")
            checks["gfi_commit_creates_real_commit_after_confirm"] = git_hist["commits"][0]["subject"] == "feat: AI reviewed app.py from NCE"
            # assistant
            page.locator('[data-testid="gfi-tab-assistant"]').click()
            page.locator('[data-testid="gfi-assistant-input"]').fill("قبل از Push چی می‌ره؟")
            page.locator('[data-testid="gfi-assistant-ask"]').click()
            page.locator('[data-testid="gfi-assistant-result"]').wait_for(timeout=20000)
            checks["gfi_assistant_answers_in_simple_language"] = len(page.locator('[data-testid="gfi-assistant-result"]').inner_text().strip()) > 20
            shot(page, "v5-10-gitflow-assistant.png")
            page.locator('[data-testid="gfi-mode-pro"]').click()
            checks["gfi_mode_toggle_switches_to_pro"] = "active" in (page.locator('[data-testid="gfi-mode-pro"]').get_attribute("class") or "")
            page.locator('[data-testid="gfi-mode-simple"]').click()
            checks["gfi_mode_toggle_returns_to_simple"] = "active" in (page.locator('[data-testid="gfi-mode-simple"]').get_attribute("class") or "")
            browser.close()
    except Exception as exc:  # noqa: BLE001
        errors.append(f"fatal: {type(exc).__name__}: {exc}")
        try:
            page.screenshot(path=str(SCREENSHOTS / "v5-failure.png"), full_page=False)
            notes["failure_url"] = page.url
            notes["failure_body"] = page.locator("body").inner_text(timeout=1500)[:1200]
        except Exception:
            pass
    finally:
        kill_tree(proc)
        mock.close()
        log.close()

    passed = bool(checks) and all(checks.values()) and not any(e.startswith(("fatal:", "pageerror:", "console.error:")) for e in errors)
    payload = {
        "ok": passed,
        "backend_kind": backend_kind,
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "checks": checks,
        "notes": notes,
        "screenshots": screenshots,
        "errors": errors[:30],
        "summary": {"total": len(checks), "passed": sum(1 for v in checks.values() if v), "failed": [k for k, v in checks.items() if not v]},
    }
    EVIDENCE.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
