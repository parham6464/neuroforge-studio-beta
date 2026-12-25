r"""End-to-end browser verification for Studio Beta mega-round v6.

Covers: first-run language chooser + switchable languages (fa/en/tr/ru...), workspace room click keeping sidebar,
right-click agent menu + numeric inputs, concurrent team activity card, completed-run todo details staying open,
NCE nested tree + per-type colors + internal scroll + fullscreen + dark completion tooltips + readable toolchain
assistant + framework-aware Django suggestions, real terminal ls + Ctrl+C stopping a running server,
GitFlow connect GitHub by URL + create-repo token honesty + commit-all plan + free-form assistant with model,
and cached graph reuse + zero-edge graph layout.

Run with:
    D:\neuroforge\.venv\Scripts\python.exe -X utf8 scripts\ui_verify_v6.py
(It always starts the source backend from backend/ so it tests the current working tree.)
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SCREENSHOTS = ROOT / "docs" / "screenshots"
EVIDENCE = ROOT / "docs" / "evidence" / "ui-verification-v6.json"
LOG_PATH = ROOT / "build" / "ui-verify-v6-backend.log"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
TOKEN = "ui-v6-token"


def free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def api(port: int, path: str, *, method: str = "GET", payload: dict | None = None, timeout: int = 60):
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


def wait_until(fn, timeout: float = 10.0, interval: float = 0.2):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            last = fn()
            if last:
                return last
        except Exception:
            last = None
        time.sleep(interval)
    return last


def wait_api_language(port: int, code: str, timeout: float = 6.0) -> bool:
    return bool(wait_until(lambda: api(port, "/api/settings").get("ui_language") == code, timeout=timeout, interval=0.15))


def git(project_dir: Path, *args: str) -> str:
    res = subprocess.run(["git", "-C", str(project_dir), *args], capture_output=True, text=True, timeout=30)
    if res.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {res.stderr or res.stdout}")
    return res.stdout.strip()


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
                raw = self.rfile.read(length) if length else b""
                body: dict[str, Any] = {}
                try:
                    body = json.loads(raw.decode("utf-8"))
                except Exception:
                    body = {}
                messages = body.get("messages") if isinstance(body, dict) else []
                text = "\n".join(str(item.get("content") or "") for item in (messages or []) if isinstance(item, dict))
                if "Git assistant" in text:
                    content = "پاسخ آزمایشی مدل برای پرسش آزاد گیت: قوانین روشن برای شاخه‌ها و بازبینی تغییرات داشته باشید."
                elif "advisory" in text.lower() and "json" in text.lower():
                    content = json.dumps({"ok": True, "compact": "- plan: keep changes small\n- security: validate input"}, ensure_ascii=False)
                else:
                    content = "انجام شد: تیم بخش‌های مربوطه را پیاده‌سازی کرد و نتیجه بررسی شد."
                outer.calls.append({"path": self.path, "chars": len(raw)})
                self._send(200, {"id": "chatcmpl-ui-v6", "object": "chat.completion", "created": int(time.time()), "model": "ui-model", "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 20, "completion_tokens": 30, "total_tokens": 50}})

        self.calls: list[dict[str, Any]] = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def make_project(project_dir: Path, solo_dir: Path) -> None:
    for sub in ("pkg/sub", "templates", "docs", ".neuroforge/memory/decisions"):
        (project_dir / sub).mkdir(parents=True, exist_ok=True)
    (project_dir / "manage.py").write_text("print('manage-start', flush=True)\n", encoding="utf-8")
    (project_dir / "requirements.txt").write_text("Django==4.2\n", encoding="utf-8")
    (project_dir / "settings.py").write_text("INSTALLED_APPS = ['django.contrib.admin']\nDATABASES = {}\n", encoding="utf-8")
    lines = ["from django.shortcuts import render", "from django.http import HttpResponse", "", ""]
    for i in range(1, 61):
        lines += [f"def view_{i}(request):", f"    value = {i}", "    return HttpResponse(str(value))", "", ""]
    lines += ["def home(request):", "    return HttpResponse('ok')", ""]
    (project_dir / "views.py").write_text("\n".join(lines), encoding="utf-8")
    (project_dir / "templates" / "home.html").write_text("<!doctype html>\n<html><body><h1>Home</h1></body></html>\n", encoding="utf-8")
    (project_dir / "docs" / "guide.md").write_text("# Guide\n\nInitial guide for UI v6.\n", encoding="utf-8")
    (project_dir / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (project_dir / "pkg" / "sub" / "__init__.py").write_text("", encoding="utf-8")
    (project_dir / "pkg" / "sub" / "module.py").write_text("VALUE = 41\n\n\ndef answer():\n    return VALUE + 1\n", encoding="utf-8")
    (project_dir / "server.py").write_text("import time\nprint('v6-server-ready', flush=True)\ntime.sleep(30)\n", encoding="utf-8")
    (project_dir / ".neuroforge" / "memory" / "decisions" / "0001-use-sqlite.md").write_text(
        '---\nid: ADR-0001\ntype: decision\ntitle: "Use SQLite for local history"\ndate: 2026-01-02T10:00:00Z\n---\n# Use SQLite for local history\n\nTransactional local history.\n',
        encoding="utf-8",
    )
    for cmd in (("init", "-q"), ("config", "user.name", "UI v6 Tester"), ("config", "user.email", "ui-v6@example.com"), ("add", "-A"), ("commit", "-q", "-m", "chore: initial fixture"), ("branch", "-M", "main")):
        git(project_dir, *cmd)
    solo_dir.mkdir(parents=True, exist_ok=True)
    (solo_dir / "solo.py").write_text("VALUE = 1\n", encoding="utf-8")


def main() -> int:
    SCREENSHOTS.mkdir(parents=True, exist_ok=True)
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    work_root = ROOT / "build" / "ui-v6-work"
    if work_root.exists():
        shutil.rmtree(work_root, ignore_errors=True)
    work_root.mkdir(parents=True, exist_ok=True)
    data_dir = work_root / "data"
    project_dir = work_root / "v6_django"
    solo_dir = work_root / "v6_solo"
    make_project(project_dir, solo_dir)

    port = free_port()
    mock = MockModelServer()
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "backend")
    env["PYTHONUTF8"] = "1"
    env["STUDIO_VOICE_AUTO_DOWNLOAD"] = "0"
    env["STUDIO_WHISPER_TURBO_AUTO"] = "0"
    env["STUDIO_REMOTE_DISABLE"] = "1"
    env["STUDIO_SCHEDULER_DISABLE"] = "1"
    env["GITHUB_TOKEN"] = ""
    env["GH_TOKEN"] = ""
    runtime_tmp = ROOT / "build" / "runtime-tmp"
    runtime_tmp.mkdir(parents=True, exist_ok=True)
    env["TEMP"] = env["TMP"] = env["TMPDIR"] = str(runtime_tmp)
    command = [str(PYTHON), "-m", "studio_backend", "serve", "--port", str(port), "--token", TOKEN, "--data-dir", str(data_dir), "--static-dir", str(ROOT / "desktop" / "frontend" / "dist")]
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
        django_pid = api(port, "/api/projects", method="POST", payload={"name": "V6 Django Shop", "path": str(project_dir), "description": "UI v6 mega-round verification"})["id"]
        solo_pid = api(port, "/api/projects", method="POST", payload={"name": "V6 Solo Graph", "path": str(solo_dir), "description": "zero edge graph"})["id"]
        connected = api(port, "/api/providers/connect", method="POST", payload={"name": "UI Mock Model", "kind": "openai-compatible", "base_url": mock.base_url, "api_key": "ui-key", "models": ["ui-model"], "model": "ui-model"})
        provider_id = connected["provider"]["id"]
        api(port, f"/api/providers/{provider_id}/set-karen", method="POST", payload={"model": "ui-model"})
        backend_dev = api(port, "/api/agents", method="POST", payload={"name": "Backend Dev", "role": "Backend Developer", "provider_id": provider_id, "engine": "openai-compatible", "model": "ui-model", "config": {"instruction": "Django APIs, models and tests"}})
        frontend_dev = api(port, "/api/agents", method="POST", payload={"name": "Frontend Dev", "role": "Frontend Developer", "provider_id": provider_id, "engine": "openai-compatible", "model": "ui-model", "config": {"instruction": "React, HTML, CSS and UI"}})
        api(port, f"/api/projects/{django_pid}/rooms", method="POST", payload={"name": "V6 Team Room", "kind": "team", "category": "General", "agent_ids": ["agt_karen", backend_dev["id"], frontend_dev["id"]]})
        api(port, f"/api/projects/{django_pid}/rooms", method="POST", payload={"name": "Direct: Karen", "kind": "personal", "category": "Direct", "agent_ids": ["agt_karen"]})

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            context = browser.new_context(viewport={"width": 1520, "height": 980})
            page = context.new_page()
            page.on("console", lambda msg: errors.append(f"console.{msg.type}: {msg.text[:320]}") if msg.type == "error" else None)
            page.on("pageerror", lambda exc: errors.append(f"pageerror: {str(exc)[:320]}"))
            graph_responses: list[dict[str, Any]] = []

            def on_response(response) -> None:
                try:
                    if "/api/projects/" in response.url and response.url.split("?")[0].endswith("/graph") and response.request.method == "GET":
                        graph_responses.append({"url": response.url, "body": response.json(), "at": time.time()})
                except Exception:
                    pass

            page.on("response", on_response)
            base_url = f"http://127.0.0.1:{port}/?token={TOKEN}"
            page.goto(base_url, wait_until="domcontentloaded")
            page.locator(".ws-welcome h1").wait_for(timeout=30000)

            # ================================================================ 1) first-run language chooser + switching
            chooser = page.locator('[data-testid="lang-chooser"]')
            chooser.wait_for(timeout=15000)
            chooser_text = chooser.inner_text()
            choices = page.locator('[data-testid^="lang-choice-"]')
            checks["language_chooser_first_run_shows_six_languages"] = choices.count() == 6 and all(word in chooser_text for word in ("فارسی", "English", "العربية", "Türkçe", "Русский", "हिन्दी"))
            shot(page, "v6-01-language-chooser.png")
            page.locator('[data-testid="lang-choice-en"]').click()
            expect(chooser).to_have_count(0, timeout=8000)
            page.wait_for_timeout(350)
            checks["language_switch_en_translates_shell_and_persists"] = page.evaluate("document.documentElement.lang") == "en" and wait_api_language(port, "en") and "Chat" in page.locator('.nf-rail button[aria-label^="Workspace"]').inner_text()
            ws_switcher = page.locator('.ws-topbar-right [data-testid="lang-switcher-btn"]')
            ws_switcher.click()
            page.locator('[data-testid="lang-switcher-menu"]').wait_for(timeout=5000)
            page.locator('[data-testid="lang-option-fa"]').click()
            expect(page.locator('[data-testid="lang-switcher-menu"]')).to_have_count(0, timeout=5000)
            page.wait_for_timeout(350)
            checks["language_switch_back_to_persian_from_workspace"] = page.evaluate("document.documentElement.lang") == "fa" and page.evaluate("document.documentElement.dataset.dir") == "rtl" and wait_api_language(port, "fa") and "چت" in page.locator('.nf-rail button[aria-label^="Workspace"]').inner_text()
            page.reload(wait_until="domcontentloaded")
            page.locator(".ws-welcome h1").wait_for(timeout=30000)
            page.wait_for_timeout(900)
            checks["language_choice_skips_chooser_on_reload"] = page.locator('[data-testid="lang-chooser"]').count() == 0 and page.evaluate("document.documentElement.lang") == "fa"

            # settings language section in AI Hub
            page.locator('.nf-rail button[aria-label^="Universal AI Hub"]').click()
            page.locator('[data-testid="settings-language"]').wait_for(timeout=20000)
            lang_card = page.locator('[data-testid="settings-language"]')
            lang_card.locator('[data-testid="lang-switcher-btn"]').click()
            page.locator('[data-testid="lang-switcher-menu"]').wait_for(timeout=5000)
            checks["settings_language_menu_lists_all_six"] = page.locator('[data-testid="lang-switcher-menu"] [role="menuitemradio"]').count() == 6
            lang_card.locator('[data-testid="lang-option-tr"]').click()
            expect(page.locator('[data-testid="lang-switcher-menu"]')).to_have_count(0, timeout=5000)
            page.wait_for_timeout(350)
            tr_ok = page.evaluate("document.documentElement.lang") == "tr" and wait_api_language(port, "tr")
            lang_card.locator('[data-testid="lang-switcher-btn"]').click()
            page.locator('[data-testid="lang-switcher-menu"]').wait_for(timeout=5000)
            lang_card.locator('[data-testid="lang-option-ru"]').click()
            page.wait_for_timeout(350)
            ru_ok = page.evaluate("document.documentElement.lang") == "ru" and wait_api_language(port, "ru")
            lang_card.locator('[data-testid="lang-switcher-btn"]').click()
            page.locator('[data-testid="lang-switcher-menu"]').wait_for(timeout=5000)
            lang_card.locator('[data-testid="lang-option-fa"]').click()
            page.wait_for_timeout(350)
            checks["language_change_from_aihub_settings_works_for_tr_ru_fa"] = bool(tr_ok and ru_ok and wait_api_language(port, "fa") and page.evaluate("document.documentElement.lang") == "fa")

            # ================================================================ 2) workspace team run: room click, menu, NumberInput, team card, todos
            page.locator('.nf-rail button[aria-label^="Workspace"]').click()
            page.locator(".ws-tree").wait_for(timeout=20000)
            page.locator('.ws-side-tabs button[role="tab"]').nth(1).click()
            room_row = page.locator(".ws-room-row", has_text="V6 Team Room").first
            room_row.wait_for(timeout=15000)
            direct_section = page.locator('[data-testid="ws-direct-chats"]')
            direct_section.wait_for(timeout=15000)
            checks["personal_chats_are_top_level_not_nested_under_projects"] = direct_section.locator(".ws-room-row", has_text="Direct: Karen").count() == 1 and direct_section.evaluate("el => !el.closest('.ws-project')") and page.locator(".ws-project .ws-category-title", has_text="DIRECT").count() == 0 and page.locator(".ws-project .ws-category-title", has_text="Direct").count() == 0
            room_row.click()
            page.locator(".nf-composer").wait_for(timeout=20000)
            page.locator(".ws-chat-head").wait_for(timeout=20000)
            page.wait_for_timeout(400)
            checks["room_click_opens_chat_without_switching_sidebar"] = page.locator('.ws-side-tabs button[role="tab"]').nth(1).get_attribute("aria-selected") == "true" and page.locator(".ws-room-row.active", has_text="V6 Team Room").count() == 1 and page.locator(".ws-tree .ws-agent-cards").count() == 0 and "V6 Team Room" in page.locator(".ws-chat-head").inner_text()

            # right-click on left sidebar agent card
            page.locator('.ws-side-tabs button[role="tab"]').nth(0).click()
            agent_card = page.locator(f'[data-agent-card="{backend_dev["id"]}"]')
            agent_card.wait_for(timeout=15000)
            agent_card.click(button="right")
            menu = page.locator(".nf-agent-menu")
            menu.wait_for(timeout=8000)
            checks["agent_card_right_click_opens_edit_menu"] = menu.locator('[role="menuitem"]').count() == 3 and "Backend Dev" in menu.inner_text()
            menu.locator('[role="menuitem"]').first.click()
            dialog = page.get_by_role("dialog")
            dialog.wait_for(timeout=10000)
            consultant_box = dialog.locator(".nf-consultant-box")
            consultant_toggle = consultant_box.locator(".nf-consultant-toggle input")
            if not consultant_toggle.is_checked():
                consultant_toggle.check()
            num = dialog.locator('input[aria-label="سقف توکن مشاور"]').first
            num.wait_for(timeout=8000)
            num.click()
            page.keyboard.press("Control+a")
            page.keyboard.press("Backspace")
            num.type("512", delay=70)
            typed_value = num.input_value()
            page.keyboard.press("Enter")
            page.wait_for_timeout(300)
            committed_value = num.input_value()
            num.click()
            page.keyboard.press("Control+a")
            page.keyboard.press("Backspace")
            num.type("9", delay=60)
            num.type("87", delay=60)
            short_value = num.input_value()
            num.press("End")
            num.press("Backspace")
            after_backspace = num.input_value()
            checks["numeric_input_allows_clearing_and_typing_arbitrary_value"] = typed_value == "512" and committed_value == "512" and short_value == "987" and after_backspace == "98"
            shot(page, "v6-02-number-input.png")
            page.keyboard.press("Escape")
            dialog.wait_for(state="detached", timeout=8000)

            # send team request; all active specialists work concurrently and show live in chat
            page.locator(".nf-composer textarea").fill("وب‌سایت فروشگاهی کامل با Django و React پیاده‌سازی کن و تست و امنیت را هم بررسی کن")
            page.locator(".nf-composer .nf-send-btn").click()
            team_card = page.locator('[data-testid="team-activity-card"]').first
            team_card.wait_for(timeout=40000)
            team_rows = team_card.locator(".nf-team-card-row")
            row_count = team_rows.count()
            checks["team_activity_card_visible_in_chat_for_all_active_specialists"] = row_count >= 2 and "Backend Dev" in team_card.inner_text() and "Frontend Dev" in team_card.inner_text()
            shot(page, "v6-03-team-running.png")
            expect(team_card).to_have_attribute("data-team-status", "finished", timeout=120000)
            done_rows = team_card.locator(".nf-team-card-row.status-done").count()
            chat_text = page.locator(".ws-main").inner_text()
            activity_chips = page.locator(".ws-main .nf-msg-activity").count()
            checks["team_work_completes_with_done_rows_and_worker_messages"] = done_rows == row_count and row_count >= 2 and "Backend Dev" in chat_text and "Frontend Dev" in chat_text and chat_text.count("انجام شد") >= 2 and activity_chips >= 1
            checks["team_lead_synthesis_visible_after_workers"] = "Karen" in chat_text or "کارن" in chat_text
            shot(page, "v6-04-team-finished.png")

            # completed run todo details stay open (inspector Tasks)
            inspector = page.locator(".ws-inspector")
            if not inspector.is_visible():
                page.locator(".ws-inspector-toggle").click()
                inspector.wait_for(state="visible", timeout=8000)
            inspector.locator('.ws-inspector-tabs button[role="tab"]', has_text="Tasks").click()
            run_details = inspector.locator("details.ws-run-prompt").first
            run_details.wait_for(timeout=15000)
            page.wait_for_timeout(400)
            was_open = bool(run_details.evaluate("el => el.open"))
            run_details.locator("summary").click()
            page.wait_for_timeout(350)
            closed_ok = run_details.evaluate("el => el.open") is False
            run_details.locator("summary").click()
            page.wait_for_timeout(1400)  # allow live polling / re-render; must remain open
            reopened_ok = run_details.evaluate("el => el.open") is True
            inspector.locator('.ws-inspector-tabs button[role="tab"]', has_text="Agents").click()
            page.wait_for_timeout(300)
            inspector.locator('.ws-inspector-tabs button[role="tab"]', has_text="Tasks").click()
            page.wait_for_timeout(700)
            persist_open = bool(inspector.locator("details.ws-run-prompt").first.evaluate("el => el.open"))
            todo_text = inspector.locator("details.ws-run-prompt").first.inner_text()
            checks["completed_run_todo_details_stay_open"] = was_open and closed_ok and reopened_ok and persist_open and len(todo_text) > 20
            shot(page, "v6-05-team-todos-open.png")

            # ================================================================ 3) NCE: tree nesting, colors, scroll, fullscreen, completions, toolchain, terminal
            page.locator('.nf-rail button[aria-label^="Code Environment"]').click()
            page.locator('[data-testid="code-page"]').wait_for(timeout=20000)
            page.locator('.nce-tree-row[data-path="pkg/sub/module.py"]').wait_for(timeout=20000)
            rows = page.locator(".nce-tree-row")
            depth_pkg = page.locator('.nce-tree-row[data-path="pkg"]').get_attribute("data-depth")
            depth_sub = page.locator('.nce-tree-row[data-path="pkg/sub"]').get_attribute("data-depth")
            depth_mod = page.locator('.nce-tree-row[data-path="pkg/sub/module.py"]').get_attribute("data-depth")
            pad_vals = [page.locator(f'.nce-tree-row[data-path="{p}"]').evaluate("el => parseFloat(getComputedStyle(el).paddingLeft)") for p in ("pkg", "pkg/sub", "pkg/sub/module.py")]
            checks["nce_tree_nested_children_render_under_parent_with_indent"] = depth_pkg == "0" and depth_sub == "1" and depth_mod == "2" and pad_vals[0] < pad_vals[1] < pad_vals[2] and rows.count() >= 8

            def icon_color(path: str) -> str:
                return page.locator(f'.nce-tree-row[data-path="{path}"] .nce-tree-main svg').last.evaluate("el => getComputedStyle(el).color")

            colors = {path: icon_color(path) for path in ("views.py", "templates/home.html", "docs/guide.md", "settings.py")}
            checks["nce_file_tree_uses_distinct_per_type_icon_colors"] = len(set(colors.values())) >= 3 and colors["views.py"] != colors["templates/home.html"] and colors["views.py"] != colors["docs/guide.md"]
            shot(page, "v6-06-nce-tree-colors.png")

            code_box = page.locator('[data-testid="code-page"]').bounding_box()
            shell_metrics = page.locator(".nf-legacy-scroll").evaluate("el => ({sh: el.scrollHeight, ch: el.clientHeight})")
            checks["code_page_fits_viewport_without_outer_scroll"] = bool(code_box) and code_box["height"] > 500 and shell_metrics["sh"] <= shell_metrics["ch"] + 2

            page.locator('.nce-tree-row[data-path="views.py"] .nce-tree-main').click()
            page.locator('[data-testid="nce-main-editor-pane"] .cm-content').wait_for(timeout=20000)
            expect(page.locator('[data-testid="nce-main-editor-pane"] .cm-content')).to_contain_text("from django.shortcuts", timeout=15000)
            page.locator('[data-testid="nce-frameworks"] .nce-fw-chip', has_text="Django").first.wait_for(timeout=20000)
            checks["nce_framework_chip_shows_django"] = "Django" in page.locator('[data-testid="nce-frameworks"]').inner_text()
            scroller = page.locator('[data-testid="nce-main-editor-pane"] .cm-scroller').first
            scroll_metrics = scroller.evaluate("el => ({sh: el.scrollHeight, ch: el.clientHeight})")
            scroller.evaluate("el => { el.scrollTop = 240; }")
            page.wait_for_timeout(250)
            scrolled_top = scroller.evaluate("el => el.scrollTop")
            outer_scroll = page.locator(".nf-legacy-scroll").evaluate("el => el.scrollTop")
            checks["nce_editor_scrolls_internally_not_whole_page"] = scroll_metrics["sh"] > scroll_metrics["ch"] + 80 and scrolled_top > 100 and outer_scroll == 0
            shot(page, "v6-07-nce-django-editor.png")

            # Simulate the Electron shell (36px custom titlebar) to make sure fullscreen starts below it and
            # the three header buttons (full screen / refresh tree / hide terminal) stay visible.
            page.evaluate("document.documentElement.classList.add('electron-shell')")
            page.wait_for_timeout(200)
            page.locator('[data-testid="nce-fullscreen"]').click()
            page.locator(".nf-code-page.nce-fullscreen").wait_for(timeout=8000)
            page.wait_for_timeout(300)
            fs_box = page.locator('[data-testid="code-page"]').bounding_box()
            header_buttons = page.locator(".nf-code-page > .page-head button").evaluate_all("els => els.map(el => { const r = el.getBoundingClientRect(); return {text: (el.innerText || '').trim().slice(0, 32), top: r.top, bottom: r.bottom, left: r.left, right: r.right}; })")
            buttons_visible = len(header_buttons) >= 3 and all(35 <= b["top"] and b["bottom"] <= 980 and b["left"] >= 0 and b["right"] <= 1520 for b in header_buttons)
            title_visible = page.locator(".nf-code-page > .page-head h1, .nf-code-page > .page-head .page-title").first.is_visible()
            checks["nce_fullscreen_in_electron_shell_starts_below_titlebar_with_buttons_visible"] = bool(fs_box) and 34 <= fs_box["y"] <= 38 and 940 <= fs_box["height"] <= 948 and fs_box["x"] <= 2 and fs_box["width"] >= 1512 and buttons_visible and title_visible and page.locator('[data-testid="nce-main-editor-pane"] .cm-content').count() == 1
            notes["fullscreen_electron"] = {"box": fs_box, "buttons": header_buttons, "title_visible": title_visible}
            shot(page, "v6-08-nce-fullscreen.png")
            page.keyboard.press("Escape")
            page.wait_for_timeout(400)
            page.evaluate("document.documentElement.classList.remove('electron-shell')")
            page.wait_for_timeout(200)
            checks["nce_fullscreen_exits_with_escape"] = page.locator(".nf-code-page.nce-fullscreen").count() == 0

            # autocomplete: type an unfinished Django import to trigger suggestions, verify dark readable tooltip
            scroller.evaluate("el => { el.scrollTop = 0; }")
            page.locator('[data-testid="nce-main-editor-pane"] .cm-content').click()
            page.keyboard.press("Control+End")
            page.keyboard.press("Enter")
            page.keyboard.type("from django.http import Http", delay=35)
            popup = page.locator(".cm-tooltip-autocomplete")
            popup.wait_for(timeout=10000)
            popup_text = popup.inner_text()
            ul_bg = popup.locator("ul").first.evaluate("el => getComputedStyle(el).backgroundColor")
            li_color = popup.locator("li").first.evaluate("el => getComputedStyle(el).color")

            def rgb_sum(value: str) -> int:
                nums = [int(part) for part in "".join(ch if (ch.isdigit() or ch == ",") else " " for ch in value).replace(",", " ").split()][:3]
                return sum(nums) if len(nums) == 3 else 999

            checks["nce_completion_popup_suggests_django_symbols"] = "HttpResponse" in popup_text
            checks["nce_completion_tooltip_is_dark_with_readable_text"] = rgb_sum(ul_bg) < 200 and rgb_sum(li_color) > 450
            shot(page, "v6-09-nce-dark-tooltip.png")
            notes["completion_tooltip"] = {"text": popup_text[:220], "background": ul_bg, "text_color": li_color}
            page.keyboard.press("Escape")

            # toolchain assistant readable structured answer
            page.locator(".nce-right-tabs button", has_text="Tools").click()
            tool_panel = page.locator('[data-testid="nce-toolchain-panel"]')
            tool_panel.locator(".nce-tool-row").first.wait_for(timeout=40000)
            checks["nce_toolchain_shows_framework_list"] = "Django" in tool_panel.inner_text()
            tool_panel.locator('input[aria-label="Toolchain question"]').fill("چطور پروژه را اجرا کنم و چه ابزاری کم است؟")
            tool_panel.get_by_role("button", name="Ask", exact=True).click()
            answer = tool_panel.locator('[data-testid="nce-tool-answer"]')
            answer.locator(".nce-answer-block").first.wait_for(timeout=40000)
            answer_text = answer.inner_text()
            answer_line_color = answer.locator(".nce-answer-line").first.evaluate("el => getComputedStyle(el).color")
            answer_bg = answer.evaluate("el => getComputedStyle(el).backgroundColor")
            checks["nce_toolchain_assistant_returns_readable_blocks_and_commands"] = answer.locator(".nce-answer-block").count() >= 3 and "Django" in answer_text and "python manage.py runserver" in answer_text and '{"' not in answer_text and rgb_sum(answer_line_color) > 450 and rgb_sum(answer_bg) < 220
            shot(page, "v6-10-nce-toolchain-answer.png")

            # terminal: ls works; Ctrl+C stops a running python server quickly and returns prompt
            terminal = page.locator('[data-testid="terminal-pane"]')
            terminal.locator(".xterm").wait_for(timeout=20000)
            terminal.locator(".nf-term-dot.ready").wait_for(timeout=20000)
            terminal.locator(".nf-term-host").click()
            page.wait_for_timeout(350)
            page.keyboard.type("ls", delay=30)
            page.keyboard.press("Enter")
            ls_ok = wait_until(lambda: "manage.py" in terminal.locator(".xterm-rows").inner_text() and "views.py" in terminal.locator(".xterm-rows").inner_text(), timeout=10)
            checks["terminal_ls_lists_project_files"] = bool(ls_ok)
            rows_text_before = terminal.locator(".xterm-rows").inner_text()
            prompt_token = project_dir.name + ">"
            prompt_count_before = rows_text_before.count(prompt_token)
            terminal.locator(".nf-term-host").click()
            page.keyboard.type("python server.py", delay=25)
            page.keyboard.press("Enter")
            server_started = wait_until(lambda: "v6-server-ready" in terminal.locator(".xterm-rows").inner_text(), timeout=20)
            checks["terminal_runs_python_server"] = bool(server_started) and terminal.locator('[data-testid="terminal-running"]').count() == 1
            t0 = time.perf_counter()
            page.keyboard.press("Control+c")
            prompt_back = wait_until(lambda: terminal.locator(".xterm-rows").inner_text().count(prompt_token) > prompt_count_before, timeout=14)
            interrupt_seconds = time.perf_counter() - t0
            checks["terminal_ctrl_c_stops_running_server_and_returns_prompt"] = bool(server_started) and bool(prompt_back) and interrupt_seconds < 10
            notes["terminal_interrupt_seconds"] = round(interrupt_seconds, 2)
            shot(page, "v6-11-terminal-ctrlc.png")

            # ================================================================ 4) GitFlow: dirty files, GitHub panel, commit-all plan, free-form assistant
            cur_guide = api(port, f"/api/projects/{django_pid}/nce/file?path=docs/guide.md")
            api(port, f"/api/projects/{django_pid}/nce/file", method="PUT", payload={"path": "docs/guide.md", "content": cur_guide["content"] + "\nEdited in v6 UI test.\n", "expected_mtime": cur_guide.get("mtime")})
            api(port, f"/api/projects/{django_pid}/nce/entries", method="POST", payload={"path": "docs/new-note.md", "kind": "file", "content": "# New note\n\nAdded for commit-all verification.\n"})
            page.locator('.nf-rail button[aria-label^="GitFlow"]').click()
            page.locator('[data-testid="gitflow-page"]').wait_for(timeout=20000)
            page.locator('[data-testid="gfi-summary"]').wait_for(timeout=40000)
            page.locator('[data-testid="gfi-github-panel"]').wait_for(timeout=15000)
            page.locator('[data-testid="gfi-remote-url"]').fill("https://github.com/acme/v6-shop")
            page.locator('[data-testid="gfi-remote-save"]').click()
            page.locator('[data-testid="gfi-notice"].ok').wait_for(timeout=20000)
            page.wait_for_timeout(600)
            remote_url = git(project_dir, "remote", "get-url", "origin")
            panel_updated = wait_until(lambda: "github.com/acme/v6-shop" in page.locator('[data-testid="gfi-github-panel"]').inner_text(), timeout=10)
            checks["gitflow_connect_github_remote_by_url_works"] = remote_url == "https://github.com/acme/v6-shop.git" and bool(panel_updated)
            page.locator('[data-testid="gfi-new-repo-name"]').fill("v6-new-repo")
            page.locator('[data-testid="gfi-create-repo"]').click()
            page.locator('[data-testid="gfi-notice"].failed').wait_for(timeout=20000)
            failed_notice = page.locator('[data-testid="gfi-notice"]').inner_text()
            checks["gitflow_create_repo_without_token_is_honest_and_changes_nothing"] = ("GITHUB_TOKEN" in failed_notice or "توکن" in failed_notice) and git(project_dir, "remote", "get-url", "origin") == "https://github.com/acme/v6-shop.git"
            shot(page, "v6-12-gitflow-github.png")

            page.locator('[data-testid="gfi-tab-assistant"]').click()
            page.locator('[data-testid="gfi-assistant-input"]').wait_for(timeout=10000)
            page.locator('[data-testid="gfi-assistant-input"]').fill("همه رو کامیت کن")
            page.locator('[data-testid="gfi-assistant-ask"]').click()
            page.locator('[data-testid="gfi-assistant-result"]').wait_for(timeout=30000)
            page.locator('[data-testid="gfi-plan"]').wait_for(timeout=15000)
            plan_text = page.locator('[data-testid="gfi-assistant-result"]').inner_text()
            page.locator('[data-testid="gfi-plan-run-0"]').click()
            page.locator('[data-testid="gfi-confirm"]').wait_for(timeout=15000)
            page.locator('[data-testid="gfi-confirm-yes"]').click()
            committed = wait_until(lambda: git(project_dir, "status", "--porcelain").strip() == "", timeout=25)
            head_names = git(project_dir, "show", "--pretty=format:", "--name-only", "HEAD") if committed else ""
            checks["gitflow_commit_all_assistant_plan_commits_every_dirty_file"] = bool(committed) and "docs/new-note.md" in head_names and "docs/guide.md" in head_names and page.locator('[data-testid="gfi-assistant-result"]').count() == 1
            notes["assistant_commit_plan_text"] = plan_text[:400]
            shot(page, "v6-13-gitflow-commit-plan.png")

            page.locator('[data-testid="gfi-assistant-input"]').fill("برای کار تیمی چه قانونی پیشنهاد می‌کنی؟")
            with page.expect_response(lambda r: "/gitflow/assistant" in r.url and r.request.method == "POST", timeout=40000) as resp_info:
                page.locator('[data-testid="gfi-assistant-ask"]').click()
            free_data = resp_info.value.json()
            page.wait_for_timeout(500)
            free_text = page.locator('[data-testid="gfi-assistant-result"]').inner_text()
            checks["gitflow_freeform_assistant_answers_arbitrary_question_with_model"] = free_data.get("intent") == "freeform_question" and free_data.get("llm_used") is True and "پاسخ آزمایشی مدل" in free_text and "پاسخ آزمایشی مدل" in str(free_data.get("simple_answer") or "")
            shot(page, "v6-14-gitflow-freeform.png")

            # ================================================================ 5) graph cache + zero-edge layout
            page.locator('.nf-rail button[aria-label^="Causal graph"]').click()
            page.locator('[data-page="causal-graph"]').wait_for(timeout=20000)
            graph_select = page.locator('select[aria-label="انتخاب پروژه برای گراف"]')
            graph_select.wait_for(timeout=15000)
            def wait_graph_response(predicate, timeout: float = 60.0, start: int = 0):
                deadline = time.time() + timeout
                while time.time() < deadline:
                    found = next((item for item in graph_responses[start:] if predicate(item)), None)
                    if found:
                        return found
                    page.wait_for_timeout(250)  # pump Playwright events so response handlers run
                return None

            if not any(django_pid in item["url"] for item in graph_responses):
                graph_select.select_option(value=django_pid)
            first_graph = wait_graph_response(lambda item: django_pid in item["url"] and isinstance(item["body"].get("nodes"), list), timeout=60)
            page.locator("[data-graph-files]").wait_for(timeout=60000)
            expect(page.locator("[data-graph-files]")).not_to_have_text("0", timeout=15000)
            first_nodes = page.locator(".cg-node").count()
            notes["graph_diag"] = {
                "first_none": first_graph is None,
                "solo_pid": solo_pid,
                "django_pid": django_pid,
                "count": len(graph_responses),
                "entries": [{"url": r["url"], "rebuilt": r["body"].get("rebuilt", "ABSENT"), "cached": r["body"].get("cached", "ABSENT"), "has_nodes": isinstance(r["body"].get("nodes"), list)} for r in graph_responses],
                "first_nodes": first_nodes,
                "files_text": page.locator("[data-graph-files]").inner_text(),
                "select_value": graph_select.input_value(),
            }
            checks["graph_first_open_builds_with_edges"] = bool(first_graph) and first_graph["body"].get("rebuilt") is True and first_graph["body"].get("cached") is False and first_nodes >= 2
            page.wait_for_timeout(500)
            shot(page, "v6-15-graph-built.png")

            page.locator('.nf-rail button[aria-label^="Code Environment"]').click()
            page.locator('[data-testid="code-page"]').wait_for(timeout=15000)
            mark = len(graph_responses)
            page.evaluate("""() => {
              window.__nfGraphSawBuilding = false;
              const scan = () => {
                const live = document.querySelector('.cg-live');
                if (live && /در حال ساخت|در حال بارگذاری|building/i.test(live.textContent || '')) window.__nfGraphSawBuilding = true;
                if (document.querySelector('[data-graph-loading]')) window.__nfGraphSawBuilding = true;
              };
              window.__nfGraphScan = scan;
              window.__nfGraphObserver = new MutationObserver(scan);
              window.__nfGraphObserver.observe(document.body, { subtree: true, childList: true, characterData: true });
              window.__nfGraphTimer = window.setInterval(scan, 60);
              scan();
            }""")
            page.locator('.nf-rail button[aria-label^="Causal graph"]').click()
            page.locator('[data-page="causal-graph"]').wait_for(timeout=15000)
            graph_select2 = page.locator('select[aria-label="انتخاب پروژه برای گراف"]')
            graph_select2.wait_for(timeout=15000)
            page.wait_for_timeout(500)
            if graph_select2.input_value() != django_pid:
                graph_select2.select_option(value=django_pid)
            reopen_graph = wait_graph_response(lambda item: django_pid in item["url"] and isinstance(item["body"].get("nodes"), list), timeout=45, start=mark)
            page.wait_for_timeout(1200)
            graph_reopen_dom = page.evaluate("() => { if (window.__nfGraphObserver) window.__nfGraphObserver.disconnect(); if (window.__nfGraphTimer) window.clearInterval(window.__nfGraphTimer); const live = document.querySelector('.cg-live'); return {saw_building: Boolean(window.__nfGraphSawBuilding), live_text: live ? live.textContent : '', loading_nodes: document.querySelectorAll('[data-graph-loading]').length}; }")
            checks["graph_reopen_uses_cache_without_rebuild"] = bool(reopen_graph) and reopen_graph["body"].get("cached") is True and reopen_graph["body"].get("rebuilt") is False and page.locator(".cg-node").count() >= 2
            checks["graph_reopen_shows_cached_graph_without_building_flicker"] = not graph_reopen_dom["saw_building"] and graph_reopen_dom["loading_nodes"] == 0 and page.locator(".cg-node").count() >= 2
            notes["graph_reopen_dom"] = graph_reopen_dom
            notes["graph_cache"] = {"first": {"rebuilt": first_graph["body"].get("rebuilt") if first_graph else None, "cached": first_graph["body"].get("cached") if first_graph else None}, "reopen": {"rebuilt": reopen_graph["body"].get("rebuilt") if reopen_graph else None, "cached": reopen_graph["body"].get("cached") if reopen_graph else None}}

            mark_solo = len(graph_responses)
            graph_select2.select_option(value=solo_pid)
            solo_graph = wait_graph_response(lambda item: solo_pid in item["url"] and isinstance(item["body"].get("nodes"), list), timeout=45, start=mark_solo)
            if solo_graph:
                page.wait_for_timeout(700)
                expect(page.locator("[data-graph-edges]")).to_have_text(str(solo_graph["body"]["stats"]["edges_shown"]), timeout=10000)
                positions = page.locator(".cg-node").evaluate_all("els => els.map(el => el.getAttribute('transform') || '')")
                viewbox = page.locator("[data-causal-svg]").get_attribute("viewBox") or "0 0 900 640"
                vb = [float(x) for x in viewbox.replace(",", " ").split()]
                ok_positions = True
                for transform in positions:
                    try:
                        inner = transform[transform.index("(") + 1: transform.index(")")]
                        tx, ty = [float(x) for x in inner.replace(",", " ").split()[:2]]
                        rx = (tx - vb[0]) / vb[2]
                        ry = (ty - vb[1]) / vb[3]
                        if not (0.05 <= rx <= 0.95 and 0.05 <= ry <= 0.95):
                            ok_positions = False
                    except Exception:
                        ok_positions = False
                checks["graph_zero_edges_renders_nodes_inside_canvas_not_on_borders"] = solo_graph["body"]["stats"]["edges_shown"] == 0 and len(positions) >= 1 and ok_positions
                notes["graph_solo"] = {"edges": solo_graph["body"]["stats"]["edges_shown"], "nodes": len(positions), "viewBox": viewbox, "positions": positions[:5]}
                shot(page, "v6-16-graph-zero-edges.png")
            else:
                checks["graph_zero_edges_renders_nodes_inside_canvas_not_on_borders"] = False
                errors.append("no graph response for solo project")
            notes["graph_raw"] = [{"url": item["url"], "rebuilt": item["body"].get("rebuilt"), "cached": item["body"].get("cached"), "keys": sorted(item["body"].keys())[:8]} for item in graph_responses[-10:]]
            browser.close()
    except Exception as exc:  # noqa: BLE001
        errors.append(f"fatal: {type(exc).__name__}: {exc}")
        try:
            page.screenshot(path=str(SCREENSHOTS / "v6-failure.png"), full_page=False)
            notes["failure_url"] = page.url
            notes["failure_body"] = page.locator("body").inner_text(timeout=1500)[:1600]
        except Exception:
            pass
    finally:
        kill_tree(proc)
        mock.close()
        log.close()

    passed = bool(checks) and all(checks.values()) and not any(e.startswith(("fatal:", "pageerror:", "console.error:")) for e in errors)
    payload = {
        "ok": passed,
        "backend_kind": "source-python",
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
