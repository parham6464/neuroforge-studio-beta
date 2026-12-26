r"""End-to-end verification for the AI-first / rename / personal-chat / Persian-rendering round.

Covers:
1. Renaming a project from the Projects page dialog.
2. Renaming a project through chat: a direct model-planned action, no team card.
3. Personal chats: one per agent, top-level, not under any project; the chat header shows no project name.
4. Terminal: the Persian hint is HTML (dir=rtl) and the xterm buffer itself has no Persian text.
5. Chat: a Windows path inside a Persian sentence is an isolated left-to-right code run.

Run with:
    D:\neuroforge\.venv\Scripts\python.exe -X utf8 scripts\ui_verify_v8.py
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from studio_backend.cli_scenarios import StubModelServer  # noqa: E402

SCREENSHOTS = ROOT / "docs" / "screenshots"
EVIDENCE = ROOT / "docs" / "evidence" / "ui-verification-v8.json"
LOG_PATH = ROOT / "build" / "ui-verify-v8-backend.log"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
TOKEN = "ui-v8-token"
PERSIAN_RE = re.compile(r"[\u0600-\u06FF]")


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


def main() -> int:
    SCREENSHOTS.mkdir(parents=True, exist_ok=True)
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    work_root = ROOT / "build" / "ui-v8-work"
    if work_root.exists():
        shutil.rmtree(work_root, ignore_errors=True)
    work_root.mkdir(parents=True, exist_ok=True)
    data_dir = work_root / "data"
    project_dir = work_root / "v8_project"
    other_dir = work_root / "v8_other"
    drive_root = work_root / "drive-d"
    workspace = work_root / "workspace"
    for folder in (project_dir, other_dir, drive_root, workspace):
        folder.mkdir(parents=True, exist_ok=True)
    (project_dir / "app.py").write_text("def handler():\n    return 'ok'\n", encoding="utf-8")
    (other_dir / "main.py").write_text("print('other')\n", encoding="utf-8")

    port = free_port()
    stub = StubModelServer().start()
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "backend")
    env["PYTHONUTF8"] = "1"
    env["STUDIO_VOICE_AUTO_DOWNLOAD"] = "0"
    env["STUDIO_WHISPER_TURBO_AUTO"] = "0"
    env["STUDIO_REMOTE_DISABLE"] = "1"
    env["STUDIO_SCHEDULER_DISABLE"] = "1"
    env["STUDIO_KAREN_AI_FIRST"] = "1"
    env["STUDIO_DRIVE_ROOTS"] = f"D={drive_root}"
    env["GITHUB_TOKEN"] = ""
    env["GH_TOKEN"] = ""
    runtime_tmp = ROOT / "build" / "runtime-tmp"
    runtime_tmp.mkdir(parents=True, exist_ok=True)
    env["TEMP"] = env["TMP"] = env["TMPDIR"] = str(runtime_tmp)
    command = [str(PYTHON), "-m", "studio_backend", "serve", "--port", str(port), "--token", TOKEN, "--data-dir", str(data_dir), "--static-dir", str(ROOT / "desktop" / "frontend" / "dist")]

    checks: dict[str, bool] = {}
    errors: list[str] = []
    screenshots: list[str] = []
    notes: dict[str, Any] = {}

    def shot(page, name: str) -> None:
        path = SCREENSHOTS / name
        page.screenshot(path=str(path), full_page=False)
        screenshots.append(str(path.relative_to(ROOT)).replace("\\", "/"))

    proc: subprocess.Popen | None = None
    try:
        log = open(LOG_PATH, "wb")
        proc = subprocess.Popen(command, cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT)
        wait_health(port, proc)

        project = api(port, "/api/projects", method="POST", payload={"name": "V8 Project", "path": str(project_dir)})
        other = api(port, "/api/projects", method="POST", payload={"name": "V8 Other", "path": str(other_dir)})
        connected = api(port, "/api/providers/connect", method="POST", payload={"name": "V8 Stub", "kind": "openai-compatible", "base_url": stub.base_url, "api_key": "k", "models": [stub.model], "model": stub.model})
        provider = connected["provider"]
        api(port, f"/api/providers/{provider['id']}/set-karen", method="POST", payload={"model": stub.model})
        api(port, "/api/settings", method="PATCH", payload={"workspace_root": str(workspace)})
        backend_dev = api(port, "/api/agents", method="POST", payload={"name": "V8 Backend", "role": "Backend Developer", "provider_id": provider["id"], "engine": "openai-compatible", "model": stub.model, "config": {"instruction": "Python APIs"}})
        designer = api(port, "/api/agents", method="POST", payload={"name": "V8 Designer", "role": "UI/UX Designer", "provider_id": provider["id"], "engine": "openai-compatible", "model": stub.model, "config": {"instruction": "UI design"}})
        api(port, f"/api/projects/{project['id']}/rooms", method="POST", payload={"name": "V8 Team", "kind": "team", "category": "General", "agent_ids": ["agt_karen", backend_dev["id"], designer["id"]]})
        karen_room = api(port, "/api/agents/agt_karen/room", method="POST", payload={"project_id": project["id"]})
        helper_room = api(port, f"/api/agents/{backend_dev['id']}/room", method="POST", payload={})

        checks["personal_chat_is_global_and_not_under_a_project"] = karen_room["project_id"] not in {project["id"], other["id"]} and helper_room["project_id"] == karen_room["project_id"]
        project_ids = {item["id"] for item in api(port, "/api/projects")}
        checks["system_project_is_hidden_from_projects"] = karen_room["project_id"] not in project_ids
        checks["no_personal_room_under_any_project"] = all(room["category"] != "Direct" for pid in project_ids for room in api(port, f"/api/projects/{pid}/rooms"))

        stub.add_rule(r"بذار", {"mode": "actions", "reply": "نام پروژه عوض شد.", "actions": [{"action": "project.update", "args": {"project_id": other["id"], "name": "v8-landing"}, "title": "rename"}]})

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            context = browser.new_context(viewport={"width": 1520, "height": 980})
            page = context.new_page()
            page.on("console", lambda msg: errors.append(f"console.{msg.type}: {msg.text[:300]}") if msg.type == "error" else None)
            page.on("pageerror", lambda exc: errors.append(f"pageerror: {str(exc)[:300]}"))
            page.goto(f"http://127.0.0.1:{port}/?token={TOKEN}", wait_until="domcontentloaded")
            page.locator(".ws-welcome h1").wait_for(timeout=30000)

            def dismiss_chooser(wait_ms: int = 0) -> None:
                chooser = page.locator('[data-testid="lang-chooser"]')
                if wait_ms:
                    try:
                        chooser.wait_for(timeout=wait_ms)
                    except Exception:
                        return
                if chooser.count() == 0:
                    return
                page.locator('[data-testid="lang-choice-fa"]').first.click()
                try:
                    chooser.wait_for(state="detached", timeout=8000)
                except Exception:
                    pass

            dismiss_chooser(8000)
            page.wait_for_timeout(400)

            # ---------------------------------------------------------------- 1) rename from the Projects page
            dismiss_chooser()
            page.locator('button[aria-label="Open or create a project"]').first.click()
            edit_button = page.locator('[data-testid="project-edit"][aria-label*="V8 Project"]').first
            edit_button.wait_for(timeout=20000)
            edit_button.click()
            name_input = page.locator('[data-testid="project-edit-name"]')
            name_input.wait_for(timeout=10000)
            name_input.fill("V8 Renamed")
            page.locator('[data-testid="project-edit-save"]').click()
            renamed_in_ui = wait_until(lambda: page.locator(".card-title", has_text="V8 Renamed").count() > 0, timeout=15)
            renamed_in_api = next((item["name"] for item in api(port, "/api/projects") if item["id"] == project["id"]), "")
            checks["projects_page_rename_dialog"] = bool(renamed_in_ui) and renamed_in_api == "V8 Renamed"
            notes["projects_page_rename"] = {"ui": bool(renamed_in_ui), "api": renamed_in_api}
            shot(page, "v8-01-projects-rename.png")

            # ---------------------------------------------------------------- 2) personal chats are top-level
            dismiss_chooser()
            page.locator('.nf-rail button[aria-label^="Workspace"]').click()
            page.locator(".ws-tree").wait_for(timeout=20000)
            page.locator('.ws-side-tabs button[role="tab"]').nth(1).click()
            direct_section = page.locator('[data-testid="ws-direct-chats"]')
            direct_section.wait_for(timeout=15000)
            rows = direct_section.locator(".ws-room-row")
            checks["personal_chats_are_listed_top_level"] = rows.count() == 2 and direct_section.evaluate("el => !el.closest('.ws-project')")
            checks["no_direct_category_under_projects"] = page.locator(".ws-project .ws-category-title", has_text="Direct").count() == 0
            direct_section.locator(".ws-room-row", has_text="Direct: Karen").first.click()
            head = page.locator(".ws-chat-head")
            opened = wait_until(lambda: "چت اختصاصی Karen" in (head.inner_text() if head.count() else ""), timeout=15)
            head_text = head.inner_text() if head.count() else ""
            checks["personal_chat_header_has_no_project_name"] = bool(opened) and "چت شخصی" in head_text and "V8 Renamed" not in head_text and "V8 Other" not in head_text
            notes["personal_chat_header"] = head_text[:200]
            shot(page, "v8-02-personal-chat.png")

            page.locator('.ws-side-tabs button[role="tab"]').nth(0).click()
            page.locator('[data-agent-personal-chat="agt_karen"]').first.click()
            same_room = wait_until(lambda: "چت اختصاصی Karen" in (head.inner_text() if head.count() else ""), timeout=15)
            checks["agent_card_opens_the_same_personal_chat"] = bool(same_room)

            # ---------------------------------------------------------------- 3) rename through chat (model-planned, no team)
            api(port, f"/api/rooms/{karen_room['id']}/messages", method="POST", payload={"content": "اسم پروژه V8 Other رو بذار v8-landing"})

            def rename_finished() -> bool:
                runs = api(port, f"/api/runs?room_id={karen_room['id']}&limit=5")
                if not runs or [run for run in runs if run["status"] in {"running", "queued"}]:
                    return False
                name = next((item["name"] for item in api(port, "/api/projects") if item["id"] == other["id"]), "")
                return name == "v8-landing"

            # Dispatch is asynchronous: wait for the run to exist, finish and rename the project.
            renamed = wait_until(rename_finished, timeout=90, interval=0.5)
            renamed_other = next((item["name"] for item in api(port, "/api/projects") if item["id"] == other["id"]), "")
            latest_run = next((run for run in api(port, f"/api/runs?room_id={karen_room['id']}&limit=5")), {})
            messages = api(port, f"/api/rooms/{karen_room['id']}/messages?limit=30")
            checks["chat_rename_changes_the_project"] = bool(renamed) and renamed_other == "v8-landing"
            checks["chat_rename_has_no_team_card"] = not any((item.get("artifact") or {}).get("action") == "team-dispatch" for item in messages) and page.locator(".nf-team-card").count() == 0
            checks["chat_rename_is_a_model_decision"] = ((latest_run.get("meta") or {}).get("karen_turn_plan") or {}).get("mode") == "actions"
            notes["chat_rename"] = {"api": renamed_other, "turn_plan": (latest_run.get("meta") or {}).get("karen_turn_plan"), "run_status": latest_run.get("status"), "runs": len(api(port, f"/api/runs?room_id={karen_room['id']}&limit=5"))}
            page.wait_for_timeout(1200)
            shot(page, "v8-03-chat-rename.png")

            # ---------------------------------------------------------------- 4) terminal: HTML hint, ASCII buffer
            dismiss_chooser()
            page.locator('.nf-rail button[aria-label^="Code Environment"]').click()
            hint = page.locator('[data-testid="terminal-hint"]')
            hint.wait_for(timeout=25000)
            hint_text = hint.inner_text()
            # Every text node of the terminal pane except the HTML hint (xterm itself must stay ASCII).
            outside_hint = page.evaluate(
                """() => {
                  const pane = document.querySelector('[data-testid="terminal-pane"]');
                  if (!pane) return '';
                  const parts = [];
                  const walk = (node) => {
                    if (node.nodeType === 3) { parts.push(node.nodeValue || ''); return; }
                    if (node.nodeType !== 1) return;
                    if (node.getAttribute('data-testid') === 'terminal-hint') return;
                    node.childNodes.forEach(walk);
                  };
                  walk(pane);
                  return parts.join(' ');
                }"""
            )
            checks["terminal_hint_is_rtl_html"] = hint.get_attribute("dir") == "rtl" and bool(PERSIAN_RE.search(hint_text))
            checks["terminal_buffer_has_no_persian_text"] = not PERSIAN_RE.search(outside_hint)
            checks["terminal_hint_isolates_latin_commands"] = hint.locator('code[dir="ltr"]').count() >= 2
            notes["terminal"] = {"hint": hint_text[:200], "outside_hint": outside_hint[:300], "code_runs": hint.locator('code[dir="ltr"]').all_inner_texts()}
            shot(page, "v8-04-terminal.png")

            # ---------------------------------------------------------------- 5) chat: a path inside a Persian sentence stays LTR
            path_message = "پروژهٔ **V8** ساخته شد در `D:\\پروژه هم V8` و اتاق `startup` با تیم NeuroForge برایش باز شد."
            api(port, f"/api/rooms/{karen_room['id']}/messages", method="POST", payload={"content": path_message, "sender_type": "agent", "sender_id": "agt_karen", "sender_name": "Karen", "dispatch": False, "requires_response": False})
            dismiss_chooser()
            page.locator('.nf-rail button[aria-label^="Workspace"]').click()
            page.locator(".ws-tree").wait_for(timeout=20000)
            page.locator('.ws-side-tabs button[role="tab"]').nth(1).click()
            page.locator('[data-testid="ws-direct-chats"] .ws-room-row', has_text="Direct: Karen").first.click()
            code_locator = page.locator(".nf-msg-body .md code", has_text="D:").first
            code_locator.wait_for(timeout=20000)
            styles = code_locator.evaluate("el => ({direction: getComputedStyle(el).direction, unicodeBidi: getComputedStyle(el).unicodeBidi, text: el.textContent})")
            checks["chat_path_is_isolated_ltr"] = styles["direction"] == "ltr" and styles["unicodeBidi"] == "isolate"
            notes["chat_path"] = styles
            shot(page, "v8-05-chat-path.png")
            browser.close()
    except Exception as exc:  # noqa: BLE001
        errors.append(f"{type(exc).__name__}: {exc}")
    finally:
        if proc is not None:
            kill_tree(proc)
        stub.stop()

    report = {
        "ok": all(checks.values()) and not errors,
        "checks": checks,
        "errors": errors,
        "notes": notes,
        "screenshots": screenshots,
        "summary": {"total": len(checks), "passed": sum(1 for value in checks.values() if value), "failed": [key for key, value in checks.items() if not value]},
    }
    EVIDENCE.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    if errors:
        print("errors:", json.dumps(errors, ensure_ascii=False)[:1500])
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
