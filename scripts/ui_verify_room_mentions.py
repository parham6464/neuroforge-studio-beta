"""Regression check: the @ mention menu only lists agents who are members of the active room.

User report (Dec-28): typing @ in a room showed every agent in the app instead of only the
agents in that room. Seed a three-agent room (Karen + Backend + Frontend) plus a global QA agent
who is NOT in the room, open the room and verify the mention list is room-scoped and filterable.

Run with a Python that has Playwright installed:
    python -X utf8 scripts/ui_verify_room_mentions.py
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
EVIDENCE = ROOT / "docs" / "evidence" / "ui-verification-room-mentions.json"
SCREENSHOT = ROOT / "docs" / "screenshots" / "v12-room-mentions.png"
WORK = ROOT / "build" / "ui-room-mentions-work"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
TOKEN = "ui-room-mentions-token"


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
    project_dir = WORK / "room_mentions_project"
    project_dir.mkdir(parents=True)
    (project_dir / "index.html").write_text("<!doctype html><title>Room mentions</title><h1>Room mentions</h1>", encoding="utf-8")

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
        project = api(port, "/api/projects", method="POST", payload={"name": "Mentions Project", "path": str(project_dir)})
        backend_dev = api(port, "/api/agents", method="POST", payload={"name": "Backend Dev", "role": "Backend Developer", "provider_id": "prov-openai", "engine": "openai-compatible", "model": "gpt-4.1-mini"})
        frontend_dev = api(port, "/api/agents", method="POST", payload={"name": "Frontend Dev", "role": "Frontend Developer", "provider_id": "prov-openai", "engine": "openai-compatible", "model": "gpt-4.1-mini"})
        qa_dev = api(port, "/api/agents", method="POST", payload={"name": "QA Engineer", "role": "QA Engineer", "provider_id": "prov-openai", "engine": "openai-compatible", "model": "gpt-4.1-mini"})
        room_three = api(
            port,
            f"/api/projects/{project['id']}/rooms",
            method="POST",
            payload={"name": "three-agents", "kind": "team", "category": "General", "agent_ids": ["agt_karen", backend_dev["id"], frontend_dev["id"]]},
        )
        room_solo = api(
            port,
            f"/api/projects/{project['id']}/rooms",
            method="POST",
            payload={"name": "solo-room", "kind": "team", "category": "General", "agent_ids": ["agt_karen"]},
        )
        notes["room_ids"] = {"three-agents": room_three["id"], "solo-room": room_solo["id"]}
        notes["agent_ids"] = {"karen": "agt_karen", "backend": backend_dev["id"], "frontend": frontend_dev["id"], "qa": qa_dev["id"]}

        def open_room(page, name: str) -> None:
            project_row = page.locator(".ws-project", has_text="Mentions Project").first
            project_row.wait_for(timeout=15000)
            if not project_row.locator(".ws-project-rooms").is_visible():
                project_row.locator(".ws-project-toggle").first.click()
                page.wait_for_timeout(250)
            row = project_row.locator(".ws-room-line", has_text=name).first
            row.locator(".ws-room-row").click()
            page.locator(".ws-chat-head strong", has_text=name).wait_for(timeout=15000)
            page.locator(".nf-composer-input").wait_for(state="visible", timeout=10000)
            page.wait_for_timeout(200)

        def mention_names(page) -> list[str]:
            return page.evaluate(
                "() => Array.from(document.querySelectorAll('.nf-mention-item strong')).map((el) => (el.textContent || '').trim())"
            )

        def open_mention_menu(page, query: str = '') -> None:
            box = page.locator(".nf-composer-input")
            box.click()
            box.fill("")
            box.type("@" + query, delay=35)
            page.wait_for_timeout(180)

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

            # 1. Three-agent room: the @ menu lists exactly Karen, Backend Dev and Frontend Dev.
            open_room(page, "three-agents")
            open_mention_menu(page)
            names_three = mention_names(page)
            notes["three_agents_mentions"] = names_three
            checks["mention_menu_lists_only_the_three_room_agents"] = set(names_three) == {"Karen", "Backend Dev", "Frontend Dev"}
            checks["mention_menu_excludes_global_qa_agent"] = "QA Engineer" not in names_three
            checks["mention_menu_has_exactly_three_items"] = len(names_three) == 3
            page.screenshot(path=str(SCREENSHOT))

            # 2. Typing a query filters inside the room scope only.
            page.locator(".nf-composer-input").fill("@Back")
            page.wait_for_timeout(180)
            filtered = mention_names(page)
            notes["filtered_back"] = filtered
            checks["mention_query_filters_to_room_agent"] = filtered == ["Backend Dev"]
            page.locator(".nf-composer-input").fill("@QA")
            page.wait_for_timeout(200)
            checks["mention_query_cannot_find_non_member"] = mention_names(page) == [] and page.locator(".nf-mention-menu").count() == 0

            # 3. Choosing an agent inserts the mention and closes the menu.
            open_mention_menu(page, "Back")
            page.locator(".nf-mention-item").first.click()
            page.wait_for_timeout(150)
            value = page.locator(".nf-composer-input").input_value()
            notes["inserted_value"] = value
            checks["clicking_room_agent_inserts_mention"] = value.startswith("@Backend Dev ") and page.locator(".nf-mention-menu").count() == 0

            # 4. A solo room lists only Karen, never the rest of the global roster.
            open_room(page, "solo-room")
            open_mention_menu(page)
            names_solo = mention_names(page)
            notes["solo_mentions"] = names_solo
            checks["solo_room_mentions_only_karen"] = names_solo == ["Karen"]
            checks["solo_room_excludes_globals"] = all(name not in names_solo for name in ("Backend Dev", "Frontend Dev", "QA Engineer"))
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
        "source": "scripts/ui_verify_room_mentions.py (Playwright Chromium)",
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
