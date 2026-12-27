"""Regression check: the right "Active Agents" panel follows the selected room.

Dec-27 follow-up: in Workspace the inspector always listed every agent of the
install, so clicking any room never changed its count/list, and a room that only
had Karen in ``room_agents`` showed only Karen checked in Edit Room even though
the panel implied the whole team was active there.

This browser test seeds three project rooms with different rosters and checks:
* switching rooms updates the inspector count, agent rows and scope label;
* the tab count and the Active Agents badge show the room-scoped count;
* Edit Room checkboxes match the same room roster;
* saving membership changes in Edit Room updates the inspector immediately;
* a room with no agents shows count 0 and an empty hint.

Run with a Python that has Playwright installed:
    python -X utf8 scripts/ui_verify_room_agents.py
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
EVIDENCE = ROOT / "docs" / "evidence" / "ui-verification-room-agents.json"
SCREENSHOT = ROOT / "docs" / "screenshots" / "v11-room-active-agents.png"
SCREENSHOT_MODAL = ROOT / "docs" / "screenshots" / "v11-room-edit-team.png"
WORK = ROOT / "build" / "ui-room-agents-work"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
TOKEN = "ui-room-agents-token"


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


def wait_until(fn, timeout: float = 12.0, interval: float = 0.15):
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
    project_dir = WORK / "room_agents_project"
    project_dir.mkdir(parents=True)
    (project_dir / "index.html").write_text("<!doctype html><title>Room agents</title><h1>Room agents</h1>", encoding="utf-8")

    port = free_port()
    static_dir = Path(os.environ.get("STUDIO_STATIC_DIR") or (ROOT / "desktop" / "frontend" / "dist"))
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT / "backend"),
        "STUDIO_VOICE_AUTO_DOWNLOAD": "0",
        "STUDIO_REMOTE_DISABLE": "1",
        "STUDIO_SCHEDULER_DISABLE": "1",
        "GITHUB_TOKEN": "",
        "GH_TOKEN": "",
    }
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
            [str(PYTHON), "-m", "studio_backend", "serve", "--port", str(port), "--token", TOKEN, "--data-dir", str(WORK / "data"), "--static-dir", str(static_dir)],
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
        project = api(port, "/api/projects", method="POST", payload={"name": "Room Agents Project", "path": str(project_dir)})
        backend_dev = api(port, "/api/agents", method="POST", payload={"name": "Backend Dev", "role": "Backend Developer", "provider_id": "prov-openai", "engine": "openai-compatible", "model": "gpt-4.1-mini"})
        frontend_dev = api(port, "/api/agents", method="POST", payload={"name": "Frontend Dev", "role": "Frontend Developer", "provider_id": "prov-openai", "engine": "openai-compatible", "model": "gpt-4.1-mini"})
        qa_dev = api(port, "/api/agents", method="POST", payload={"name": "QA Engineer", "role": "QA Engineer", "provider_id": "prov-openai", "engine": "openai-compatible", "model": "gpt-4.1-mini"})

        def create_room(name: str, agent_ids: list[str]) -> dict:
            return api(port, f"/api/projects/{project['id']}/rooms", method="POST", payload={"name": name, "kind": "team", "category": "General", "agent_ids": agent_ids})

        room_startup = create_room("startup", ["agt_karen"])
        room_squad = create_room("backend-squad", ["agt_karen", backend_dev["id"], frontend_dev["id"]])
        room_qa = create_room("qa-room", ["agt_karen", qa_dev["id"]])
        room_empty = create_room("empty-room", [])
        notes["rooms"] = {
            "startup": room_startup["id"],
            "backend-squad": room_squad["id"],
            "qa-room": room_qa["id"],
            "empty-room": room_empty["id"],
        }
        notes["agent_ids"] = {"karen": "agt_karen", "backend": backend_dev["id"], "frontend": frontend_dev["id"], "qa": qa_dev["id"]}

        def open_room(page, name: str) -> None:
            project_row = page.locator(".ws-project", has_text="Room Agents Project").first
            project_row.wait_for(timeout=15000)
            if not project_row.locator(".ws-project-rooms").is_visible():
                project_row.locator(".ws-project-toggle").first.click()
                page.wait_for_timeout(250)
            row = project_row.locator(".ws-room-line", has_text=name).first
            row.locator(".ws-room-row").click()
            page.locator(".ws-chat-head strong", has_text=name).wait_for(timeout=15000)
            page.wait_for_function(
                "(name) => { const el = document.querySelector('[data-testid=\"active-agents-scope\"]'); return !!el && el.textContent.includes(name); }",
                arg=name,
                timeout=10000,
            )
            page.wait_for_timeout(150)

        def inspector_state(page) -> dict:
            return page.evaluate(
                """() => ({
                    tabCount: document.querySelector('[data-testid="inspector-agents-count"]')?.textContent?.trim() || '',
                    badge: document.querySelector('[data-testid="active-agents-count"]')?.textContent?.trim() || '',
                    scope: document.querySelector('[data-testid="active-agents-scope"]')?.textContent?.trim() || '',
                    rows: Array.from(document.querySelectorAll('.ws-agent-row[data-agent-row]')).map((el) => el.getAttribute('data-agent-row')),
                    names: Array.from(document.querySelectorAll('.ws-agent-row[data-agent-row] .ws-agent-text strong')).map((el) => el.textContent?.trim() || ''),
                    empty: !!document.querySelector('[data-testid="active-agents-empty"]'),
                })"""
            )

        def checked_agent_ids(page) -> list[str]:
            return page.evaluate(
                "() => Array.from(document.querySelectorAll('.ws-agent-choice')).filter((el) => el.querySelector('input')?.checked).map((el) => el.getAttribute('data-agent-id'))"
            )

        def wait_inspector(page, expected_count: int, expected_ids: set[str]):
            def probe():
                state = inspector_state(page)
                if state["tabCount"] == str(expected_count) and state["badge"] == str(expected_count) and set(state["rows"]) == expected_ids:
                    return state
                return None

            return wait_until(lambda: probe(), timeout=10)

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            context = browser.new_context(viewport={"width": 1600, "height": 1000})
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

            # 1. Room with three members: inspector shows exactly those three (never the unrelated QA agent).
            open_room(page, "backend-squad")
            state = wait_inspector(page, 3, {"agt_karen", backend_dev["id"], frontend_dev["id"]})
            checks["squad_room_shows_three_room_agents"] = bool(state) and state["badge"] == "3" and state["tabCount"] == "3"
            checks["squad_room_scope_names_the_room"] = bool(state and state["scope"] == "Room: backend-squad")
            checks["squad_room_excludes_unassigned_qa_agent"] = bool(state and qa_dev["id"] not in state["rows"] and "QA Engineer" not in state["names"])
            checks["squad_room_lists_karen_first"] = bool(state and state["rows"] and state["rows"][0] == "agt_karen")
            notes["squad_initial"] = state

            page.locator(f'[data-room-edit-head="{room_squad["id"]}"]').click()
            page.locator('[data-testid="room-edit-name"]').wait_for(state="visible", timeout=8000)
            checks["edit_modal_for_squad_checks_exactly_its_agents"] = set(checked_agent_ids(page)) == {"agt_karen", backend_dev["id"], frontend_dev["id"]}
            page.get_by_role("button", name="انصراف").click()
            wait_until(lambda: page.locator('[data-testid="room-edit-name"]').count() == 0, timeout=8)

            # 2. Switch to the room that only has Karen (the old "startup" data shape): count becomes 1.
            open_room(page, "startup")
            state = wait_inspector(page, 1, {"agt_karen"})
            checks["switching_room_updates_count_three_to_one"] = bool(state) and state["badge"] == "1" and state["tabCount"] == "1"
            checks["startup_scope_names_the_room"] = bool(state and state["scope"] == "Room: startup")
            notes["startup_initial"] = state
            page.locator(f'[data-room-edit-head="{room_startup["id"]}"]').click()
            page.locator('[data-testid="room-edit-name"]').wait_for(state="visible", timeout=8000)
            checks["edit_modal_for_startup_checks_only_karen_before_adding"] = set(checked_agent_ids(page)) == {"agt_karen"}

            # 3. Add the two team agents in Edit Room; the inspector must follow immediately after saving.
            page.locator(f'.ws-agent-choice[data-agent-id="{backend_dev["id"]}"] input').check()
            page.locator(f'.ws-agent-choice[data-agent-id="{frontend_dev["id"]}"] input').check()
            SCREENSHOT_MODAL.parent.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(SCREENSHOT_MODAL))
            page.locator('[data-testid="room-edit-save"]').click()
            wait_until(lambda: page.locator('[data-testid="room-edit-name"]').count() == 0, timeout=10)
            saved = wait_until(
                lambda: (lambda r: r if {a["id"] for a in r["agents"]} == {"agt_karen", backend_dev["id"], frontend_dev["id"]} else None)(api(port, f"/api/rooms/{room_startup['id']}")),
                timeout=10,
            )
            checks["adding_team_agents_persists_in_api"] = bool(saved)
            state = wait_inspector(page, 3, {"agt_karen", backend_dev["id"], frontend_dev["id"]})
            checks["inspector_updates_to_three_after_edit_save"] = bool(state)
            notes["startup_after_add"] = state
            page.screenshot(path=str(SCREENSHOT))
            notes["screenshot"] = str(SCREENSHOT.relative_to(ROOT)).replace("\\", "/")
            notes["screenshot_modal"] = str(SCREENSHOT_MODAL.relative_to(ROOT)).replace("\\", "/")

            page.locator(f'[data-room-edit-head="{room_startup["id"]}"]').click()
            page.locator('[data-testid="room-edit-name"]').wait_for(state="visible", timeout=8000)
            checks["edit_modal_reopens_with_added_agents_checked"] = set(checked_agent_ids(page)) == {"agt_karen", backend_dev["id"], frontend_dev["id"]}
            page.get_by_role("button", name="انصراف").click()
            wait_until(lambda: page.locator('[data-testid="room-edit-name"]').count() == 0, timeout=8)

            # 4. Switch to qa-room: count is 2 and only Karen + QA are listed.
            open_room(page, "qa-room")
            state = wait_inspector(page, 2, {"agt_karen", qa_dev["id"]})
            checks["switching_room_updates_count_to_two_for_qa_room"] = bool(state) and state["badge"] == "2" and state["tabCount"] == "2"
            checks["qa_room_lists_karen_and_qa_only"] = bool(state and state["names"] == ["Karen", "QA Engineer"])
            notes["qa"] = state

            # 5. Room with no assigned agents: count 0, no rows, empty hint visible.
            open_room(page, "empty-room")
            state = wait_inspector(page, 0, set())
            checks["empty_room_shows_zero_agents"] = bool(state) and state["badge"] == "0" and state["tabCount"] == "0" and state["rows"] == []
            checks["empty_room_shows_empty_hint"] = bool(state and state["empty"])
            notes["empty"] = state

            # 6. Switching back to the original three-agent room shows three again.
            open_room(page, "backend-squad")
            state = wait_inspector(page, 3, {"agt_karen", backend_dev["id"], frontend_dev["id"]})
            checks["switching_back_restores_three_agents"] = bool(state)
            notes["squad_again"] = state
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
        "source": "scripts/ui_verify_room_agents.py (Playwright Chromium)",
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
