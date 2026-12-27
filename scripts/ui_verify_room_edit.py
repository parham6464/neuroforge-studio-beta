r"""Regression check for Workspace room editing (Dec-27 report: rooms had no edit).

Verifies that after a room already has an agent, the user can edit it from the
Workspace sidebar/header: rename it, change category, add an agent and remove an
agent, and that every change is persisted through ``PATCH /api/rooms/{id}`` and
``POST /api/rooms/{id}/agents``.

Run with a Python that has Playwright installed:
    python -X utf8 scripts/ui_verify_room_edit.py
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "docs" / "evidence" / "ui-verification-room-edit.json"
SCREENSHOT = ROOT / "docs" / "screenshots" / "v10-room-edit-modal.png"
WORK = ROOT / "build" / "ui-room-edit-work"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
TOKEN = "ui-room-edit-token"


def free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def api(port: int, path: str, *, method: str = "GET", payload: dict | None = None):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {"X-Studio-Token": TOKEN, "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/pid", str(proc.pid), "/T", "/F"], capture_output=True, timeout=15)
    else:
        proc.terminate()


def wait_until(fn, timeout: float = 12.0, interval: float = 0.2):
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
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    SCREENSHOT.parent.mkdir(parents=True, exist_ok=True)
    if WORK.exists():
        shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True)
    data_dir = WORK / "data"
    project_dir = WORK / "room_edit_project"
    project_dir.mkdir(parents=True)
    (project_dir / "index.html").write_text("<!doctype html><title>Room edit</title><h1>Room edit</h1>", encoding="utf-8")

    port = free_port()
    static_dir = Path(os.environ.get("STUDIO_STATIC_DIR") or (ROOT / "desktop" / "frontend" / "dist"))
    env = {**os.environ, "PYTHONPATH": str(ROOT / "backend"), "STUDIO_VOICE_AUTO_DOWNLOAD": "0", "STUDIO_REMOTE_DISABLE": "1", "STUDIO_SCHEDULER_DISABLE": "1", "GITHUB_TOKEN": "", "GH_TOKEN": ""}
    runtime_tmp = ROOT / "build" / "runtime-tmp"
    runtime_tmp.mkdir(parents=True, exist_ok=True)
    env["TEMP"] = env["TMP"] = env["TMPDIR"] = str(runtime_tmp)

    checks: dict[str, bool] = {}
    notes: dict[str, Any] = {}
    errors: list[str] = []
    proc: subprocess.Popen | None = None
    try:
        log = open(WORK / "backend.log", "wb")
        proc = subprocess.Popen(
            [str(PYTHON), "-m", "studio_backend", "serve", "--port", str(port), "--token", TOKEN, "--data-dir", str(data_dir), "--static-dir", str(static_dir)],
            cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT,
        )
        deadline = time.time() + 90
        healthy = False
        while time.time() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"backend exited early with {proc.returncode}")
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2) as response:
                    if response.status == 200:
                        healthy = True
                        break
            except Exception:
                time.sleep(0.25)
        if not healthy:
            raise RuntimeError("backend did not become healthy")

        api(port, "/api/settings", method="PATCH", payload={"workspace_root": str(WORK / "workspace")})
        project = api(port, "/api/projects", method="POST", payload={"name": "Room Edit Project", "path": str(project_dir)})
        backend_dev = api(port, "/api/agents", method="POST", payload={"name": "Backend Dev", "role": "Backend Developer", "provider_id": "prov-openai", "engine": "openai-compatible", "model": "gpt-4.1-mini"})
        frontend_dev = api(port, "/api/agents", method="POST", payload={"name": "Frontend Dev", "role": "Frontend Developer", "provider_id": "prov-openai", "engine": "openai-compatible", "model": "gpt-4.1-mini"})
        room = api(port, f"/api/projects/{project['id']}/rooms", method="POST", payload={"name": "API Room", "kind": "team", "category": "General", "agent_ids": ["agt_karen", backend_dev["id"]]})
        room_id = room["id"]
        notes["room_id"] = room_id
        notes["initial_agents"] = [agent["id"] for agent in room["agents"]]

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            context = browser.new_context(viewport={"width": 1520, "height": 980})
            page = context.new_page()
            page.on("console", lambda msg: errors.append(f"console.{msg.type}: {msg.text[:300]}") if msg.type == "error" else None)
            page.on("pageerror", lambda exc: errors.append(f"pageerror: {str(exc)[:300]}"))
            page.goto(f"http://127.0.0.1:{port}/?token={TOKEN}", wait_until="domcontentloaded")
            page.locator(".ws-welcome h1").wait_for(timeout=30000)
            chooser = page.locator('[data-testid="lang-chooser"]')
            try:
                chooser.wait_for(timeout=4000)
                page.locator('[data-testid="lang-choice-en"]').first.click()
                chooser.wait_for(state="detached", timeout=6000)
            except Exception:
                pass
            page.wait_for_timeout(400)

            project_row = page.locator(".ws-project", has_text="Room Edit Project").first
            project_row.wait_for(timeout=15000)
            if not project_row.locator(".ws-project-rooms").is_visible():
                project_row.locator(".ws-project-toggle").first.click()
                page.wait_for_timeout(250)
            row = project_row.locator(".ws-room-line", has_text="API Room").first
            row.wait_for(state="visible", timeout=8000)
            row.locator(".ws-room-row").click()
            page.locator(".ws-chat-head strong", has_text="API Room").wait_for(timeout=15000)
            page.wait_for_timeout(300)

            edit_button = page.locator(f'[data-room-edit="{room_id}"]')
            head_edit_button = page.locator(f'[data-room-edit-head="{room_id}"]')
            checks["sidebar_room_edit_button_present"] = edit_button.count() == 1 and edit_button.is_visible()
            checks["header_room_edit_button_present"] = head_edit_button.count() == 1 and head_edit_button.is_visible()
            if not (checks["sidebar_room_edit_button_present"] and checks["header_room_edit_button_present"]):
                raise RuntimeError("Workspace room rows/header have no room edit control")

            edit_button.click()
            name_input = page.locator('[data-testid="room-edit-name"]')
            name_input.wait_for(state="visible", timeout=8000)
            checks["edit_modal_prefills_current_name"] = name_input.input_value() == "API Room"

            def checked_agent_ids() -> list[str]:
                return page.evaluate(
                    "() => Array.from(document.querySelectorAll('.ws-agent-choice')).filter((el) => el.querySelector('input')?.checked).map((el) => el.getAttribute('data-agent-id'))"
                )

            checks["edit_modal_prefills_current_agents"] = set(checked_agent_ids()) == {"agt_karen", backend_dev["id"]}

            # Empty names must be rejected without closing the modal.
            name_input.fill("   ")
            page.locator('[data-testid="room-edit-save"]').click()
            page.wait_for_timeout(300)
            notice = page.locator(".banner-danger")
            checks["empty_room_name_is_rejected"] = name_input.is_visible() and notice.count() > 0 and "نام اتاق" in notice.first.inner_text()
            name_input.fill("Renamed Room")
            page.locator('[data-testid="room-edit-category"]').fill("Backend")
            page.locator(f'.ws-agent-choice[data-agent-id="{backend_dev["id"]}"] input').uncheck()
            page.locator(f'.ws-agent-choice[data-agent-id="{frontend_dev["id"]}"] input').check()
            checks["edit_modal_allows_removing_and_adding_agents_before_save"] = set(checked_agent_ids()) == {"agt_karen", frontend_dev["id"]}
            SCREENSHOT.parent.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(SCREENSHOT))
            notes["screenshot"] = str(SCREENSHOT.relative_to(ROOT)).replace("\\", "/")
            page.locator('[data-testid="room-edit-save"]').click()
            wait_until(lambda: page.locator('[data-testid="room-edit-name"]').count() == 0, timeout=10)
            saved = wait_until(
                lambda: (lambda r: r if r["name"] == "Renamed Room" and {a["id"] for a in r["agents"]} == {"agt_karen", frontend_dev["id"]} else None)(api(port, f"/api/rooms/{room_id}")),
                timeout=10,
            )
            notes["after_first_save"] = {"name": (saved or {}).get("name"), "category": (saved or {}).get("category"), "agents": sorted(a["id"] for a in (saved or {}).get("agents", []))}
            checks["rename_and_agent_replace_persisted_in_api"] = bool(saved and saved.get("category") == "Backend")
            sidebar_renamed = wait_until(lambda: page.locator(".ws-room-row", has_text="Renamed Room").count() > 0, timeout=10)
            header_renamed = wait_until(lambda: page.locator(".ws-chat-head strong", has_text="Renamed Room").count() > 0, timeout=10)
            checks["sidebar_and_header_show_new_room_name"] = bool(sidebar_renamed and header_renamed)
            backend_group = page.locator(".ws-category", has_text="Backend").first
            checks["category_change_moves_room_to_new_group"] = "Renamed Room" in backend_group.inner_text()
            checks["active_room_header_shows_updated_agent_count"] = wait_until(lambda: "2 agents" in page.locator(".ws-chat-head small").first.inner_text(), timeout=8)

            # Reopen through the header pencil and verify the persisted state is prefilled.
            head_edit_button = page.locator(f'[data-room-edit-head="{room_id}"]')
            head_edit_button.click()
            name_input.wait_for(state="visible", timeout=8000)
            checks["header_edit_reopens_with_saved_values"] = name_input.input_value() == "Renamed Room" and set(checked_agent_ids()) == {"agt_karen", frontend_dev["id"]}

            # Increase agent count to 3.
            page.locator(f'.ws-agent-choice[data-agent-id="{backend_dev["id"]}"] input').check()
            page.locator('[data-testid="room-edit-save"]').click()
            wait_until(lambda: page.locator('[data-testid="room-edit-name"]').count() == 0, timeout=10)
            three = wait_until(
                lambda: (lambda r: r if {a["id"] for a in r["agents"]} == {"agt_karen", backend_dev["id"], frontend_dev["id"]} else None)(api(port, f"/api/rooms/{room_id}")),
                timeout=10,
            )
            checks["adding_agent_persists_and_header_shows_three"] = bool(three) and wait_until(lambda: "3 agents" in page.locator(".ws-chat-head small").first.inner_text(), timeout=8)

            # Decrease agent count to 1 (remove Karen and Frontend Dev).
            head_edit_button = page.locator(f'[data-room-edit-head="{room_id}"]')
            head_edit_button.click()
            name_input.wait_for(state="visible", timeout=8000)
            page.locator('.ws-agent-choice[data-agent-id="agt_karen"] input').uncheck()
            page.locator(f'.ws-agent-choice[data-agent-id="{frontend_dev["id"]}"] input').uncheck()
            page.locator('[data-testid="room-edit-save"]').click()
            wait_until(lambda: page.locator('[data-testid="room-edit-name"]').count() == 0, timeout=10)
            one = wait_until(
                lambda: (lambda r: r if {a["id"] for a in r["agents"]} == {backend_dev["id"]} else None)(api(port, f"/api/rooms/{room_id}")),
                timeout=10,
            )
            checks["removing_agents_persists_down_to_one"] = bool(one)
            head_edit_button = page.locator(f'[data-room-edit-head="{room_id}"]')
            head_edit_button.click()
            name_input.wait_for(state="visible", timeout=8000)
            checks["removed_agents_stay_unchecked_on_reopen"] = set(checked_agent_ids()) == {backend_dev["id"]}
            notes["final_agents"] = sorted(a["id"] for a in (one or {}).get("agents", []))
            browser.close()
    except Exception as exc:  # noqa: BLE001
        errors.append(f"{type(exc).__name__}: {exc}")
    finally:
        if proc is not None:
            kill_tree(proc)
        shutil.rmtree(WORK, ignore_errors=True)

    ok = bool(checks) and all(checks.values()) and not errors
    report = {
        "ok": ok,
        "source": "scripts/ui_verify_room_edit.py (Playwright Chromium)",
        "static_dir": str(static_dir),
        "project": "D:\\NeuroForge-Studio-Beta",
        "checks": checks,
        "notes": notes,
        "errors": errors,
        "time": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    EVIDENCE.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "checks": checks, "errors": errors}, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
