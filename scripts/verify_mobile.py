"""Live end-to-end verification of the hosted mobile PWA + encrypted relay.

Starts the frozen Studio runtime with the real MQTT relay enabled, opens the
published mobile PWA in a phone-sized Chromium context using the pairing URL
from Studio's QR code, sends a command to Karen, verifies the real reply, then
reloads to prove persistent login. A second clean browser context must show the
pairing gate, proving login is device-bound.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
def _runtime_exe() -> Path:
    for candidate in (
        ROOT / "runtime-dist" / "neuroforge-studio-runtime" / "neuroforge-studio-runtime.exe",
        ROOT / "runtime-dist" / "neuroforge-studio-runtime.exe",
    ):
        if candidate.is_file():
            return candidate
    return ROOT / "runtime-dist" / "neuroforge-studio-runtime" / "neuroforge-studio-runtime.exe"

EXE = _runtime_exe()
OUT = ROOT / "docs" / "evidence" / "mobile-verification.json"
SCREENSHOTS = ROOT / "docs" / "screenshots"


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def api(base: str, token: str, path: str, *, method: str = "GET", payload: dict | None = None, timeout: int = 30) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json", "X-Studio-Token": token}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is None and os.name == "nt":
        subprocess.run(["taskkill", "/pid", str(proc.pid), "/T", "/F"], capture_output=True, timeout=15)


def main() -> int:
    report: dict = {"ok": False, "checks": {}, "errors": [], "steps": []}
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        report["errors"].append(f"Playwright is not importable: {exc}")
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=2))
        return 1
    if not EXE.is_file():
        report["errors"].append(f"runtime exe not found: {EXE}")
        print(json.dumps(report, indent=2))
        return 1
    data_dir = Path(tempfile.mkdtemp(prefix="nf-mobile-verify-data-"))
    project_dir = Path(tempfile.mkdtemp(prefix="nf-mobile-verify-proj-"))
    (project_dir / "README.md").write_text("# Mobile verification project\n", encoding="utf-8")
    (project_dir / "hello.py").write_text("def hello():\n    return 'world'\n", encoding="utf-8")
    token = "mobile-verify"
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env["STUDIO_VOICE_AUTO_DOWNLOAD"] = "0"
    runtime_tmp = ROOT / "build" / "runtime-tmp"
    runtime_tmp.mkdir(parents=True, exist_ok=True)
    env["TEMP"] = env["TMP"] = env["TMPDIR"] = str(runtime_tmp)
    env.pop("STUDIO_REMOTE_DISABLE", None)
    env.pop("STUDIO_MOBILE_BROKER", None)
    log = None
    proc: subprocess.Popen | None = None
    try:
        (ROOT / "build").mkdir(exist_ok=True)
        SCREENSHOTS.mkdir(parents=True, exist_ok=True)
        log = open(ROOT / "build" / "runtime-mobile-verify.log", "wb")
        proc = subprocess.Popen([str(EXE), "serve", "--port", str(port), "--token", token, "--data-dir", str(data_dir), "--static-dir", str(ROOT / "desktop" / "frontend" / "dist")], stdout=log, stderr=subprocess.STDOUT, env=env)
        health = {}
        for _ in range(240):
            if proc.poll() is not None:
                break
            try:
                health = api(base, token, "/api/health", timeout=3)
                if health.get("status") == "ok":
                    break
            except Exception:
                time.sleep(0.25)
        if not health or health.get("status") != "ok":
            raise RuntimeError("Frozen runtime did not become healthy for mobile verification.")
        api(base, token, "/api/projects", method="POST", payload={"name": "Mobile Verify", "path": str(project_dir)})
        # Wait for the encrypted relay to connect to the public MQTT broker.
        mobile = {}
        deadline = time.time() + 30
        while time.time() < deadline:
            mobile = api(base, token, "/api/mobile")
            if mobile.get("relay", {}).get("connected"):
                break
            time.sleep(0.5)
        report["relay"] = {"connected": bool(mobile.get("relay", {}).get("connected")), "broker": mobile.get("relay", {}).get("broker"), "error": mobile.get("relay", {}).get("error"), "mobile_url": mobile.get("mobile_url")}
        report["checks"]["desktop_relay_connected"] = bool(mobile.get("relay", {}).get("connected"))
        report["checks"]["qr_code_generated"] = "<svg" in (mobile.get("qr_svg") or "") and (mobile.get("pair_url") or "").startswith("https://")
        report["checks"]["mobile_pwa_hosted"] = "openbot.site" in (mobile.get("mobile_url") or "")
        if not report["checks"]["desktop_relay_connected"]:
            raise RuntimeError(f"Desktop MQTT relay did not connect: {mobile.get('relay')}")
        pair_url = mobile["pair_url"]
        mobile_url = mobile["mobile_url"]
        bundle = json.loads(base64.urlsafe_b64decode(pair_url.split("#pair=", 1)[1] + "=" * (-len(pair_url.split("#pair=", 1)[1]) % 4)).decode("utf-8"))
        report["pairing"] = {"pair": bundle.get("pair"), "broker": bundle.get("broker"), "label": bundle.get("label")}

        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=["--no-sandbox"])
            context = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, locale="fa-IR")
            context.add_init_script("try{window.localStorage.setItem('nf.studio.lang','fa')}catch(e){}")
            page = context.new_page()
            console_errors: list[str] = []
            page.on("console", lambda msg: console_errors.append(msg.text[:300]) if msg.type == "error" else None)
            page.on("pageerror", lambda exc: console_errors.append(f"pageerror: {str(exc)[:300]}"))
            page.goto(pair_url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_selector(".m-app", timeout=25000)
            page.wait_for_function("() => { const el = document.querySelector('.m-online'); return el && el.textContent.includes('Connected'); }", timeout=60000)
            report["checks"]["hosted_pwa_connected_via_qr_pairing"] = True
            page.wait_for_function("() => document.querySelectorAll('.m-agent-chip').length >= 1", timeout=20000)
            chips = [el.inner_text().split("\n")[0] for el in page.locator(".m-agent-chip").all()]
            report["mobile_agents"] = chips
            report["checks"]["agents_visible_on_phone"] = any("Karen" in chip for chip in chips) and all("NeuroForge Core" not in chip and "NeuroForge Reviewer" not in chip and "NeuroForge Scout" not in chip for chip in chips)
            page.screenshot(path=str(SCREENSHOTS / "mobile-pwa-connected.png"))

            # Send a real command to Karen and wait for the encrypted reply event to render.
            page.fill("#mInput", "فایل‌های پروژه را نشان بده")
            page.click("#mSend")
            page.wait_for_function("() => { const bubbles = Array.from(document.querySelectorAll('.m-msg.agent .m-bubble')).map((el) => el.innerText).join('\\n'); return bubbles.includes('README.md') || bubbles.includes('hello.py'); }", timeout=90000)
            reply_text = " ".join(el.inner_text() for el in page.locator(".m-msg.agent .m-bubble").all())
            report["reply_preview"] = reply_text[:260]
            report["checks"]["remote_command_executed_and_reply_received"] = ("README.md" in reply_text or "hello.py" in reply_text) and ("فایل" in reply_text or "Mobile Verify" in reply_text)
            page.screenshot(path=str(SCREENSHOTS / "mobile-pwa-chat.png"))

            # Regression: a question answered on the desktop must never reappear as a stale
            # card on the phone (older PWA renders message artifact stubs even after resolution).
            projects = api(base, token, "/api/projects")
            mv_project = next((item for item in projects if item["name"] == "Mobile Verify"), projects[0] if projects else None)
            direct_room = None
            if mv_project:
                rooms = api(base, token, f"/api/projects/{mv_project['id']}/rooms")
                direct_room = next((room for room in rooms if room["name"] == "Direct: Karen"), None)
            stale_question: dict = {}
            if direct_room:
                api(base, token, f"/api/rooms/{direct_room['id']}/messages", method="POST", payload={"content": "یک فایل بساز", "recipient_id": "agt_karen"})
                deadline = time.time() + 30
                while time.time() < deadline:
                    waiting = api(base, token, "/api/interactions?status=waiting")
                    stale_question = next((item for item in waiting if item.get("room_id") == direct_room["id"] and item.get("kind") == "question"), {})
                    if stale_question:
                        break
                    time.sleep(0.3)
                report["stale_interaction"] = {"id": stale_question.get("id"), "title": stale_question.get("title")}
                report["checks"]["stale_interaction_setup_question"] = bool(stale_question)
                if stale_question:
                    api(base, token, f"/api/interactions/{stale_question['id']}/respond", method="POST", payload={"response": "notes/mobile-check.md"})
                    wait_deadline = time.time() + 25
                    while time.time() < wait_deadline:
                        current = api(base, token, f"/api/interactions/{stale_question['id']}")
                        if current.get("status") != "waiting" and (project_dir / "notes" / "mobile-check.md").is_file():
                            break
                        time.sleep(0.3)
            else:
                report["checks"]["stale_interaction_setup_question"] = False

            # Reload the same origin without the #pair fragment: the phone must stay signed in.
            page.goto(mobile_url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_selector(".m-app", timeout=25000)
            page.wait_for_function("() => { const el = document.querySelector('.m-online'); return el && el.textContent.includes('Connected'); }", timeout=60000)
            page.wait_for_function("() => { const bubbles = Array.from(document.querySelectorAll('.m-msg.agent .m-bubble')).map((el) => el.innerText).join('\\n'); return bubbles.includes('README.md') || bubbles.includes('hello.py'); }", timeout=30000)
            reloaded_text = page.locator("#mMessages").inner_text()
            report["checks"]["persistent_login_after_reload"] = page.locator(".m-gate").count() == 0 and ("README.md" in reloaded_text or "hello.py" in reloaded_text)
            stale_cards = page.locator(".m-interaction", has_text="Karen needs a detail").count() + page.locator("[data-interaction-form]").count()
            alert_text = " ".join(el.inner_text() for el in page.locator(".m-alert").all())
            report["checks"]["stale_answered_question_not_shown_on_phone"] = bool(report.get("stale_interaction", {}).get("id")) and stale_cards == 0 and "already answered" not in alert_text.lower()
            page.screenshot(path=str(SCREENSHOTS / "mobile-pwa-persistent.png"))

            # Full Studio mobile experience: tabbed shell, agents, projects, tasks and tool screens.
            page.locator('.m-tab[data-nav="agents"]').click()
            page.locator(".m-agent-card", has_text="Karen").first.wait_for(timeout=15000)
            agents_text = page.locator("#mScreen").inner_text()
            report["checks"]["mobile_full_agents_screen"] = "ایجنت‌ها" in agents_text and page.locator(".m-agent-card").count() >= 1 and page.locator('[data-act="new-agent"]').count() >= 1
            page.screenshot(path=str(SCREENSHOTS / "mobile-pwa-agents.png"))

            page.locator('.m-tab[data-nav="projects"]').click()
            page.locator(".m-project-card", has_text="Mobile Verify").wait_for(timeout=15000)
            report["checks"]["mobile_full_projects_and_rooms"] = page.locator(".m-room-row").count() >= 1 and page.locator('[data-act="delete-room"]').count() >= 1 and page.locator('[data-act="new-room"]').count() >= 1
            page.screenshot(path=str(SCREENSHOTS / "mobile-pwa-projects.png"))

            page.locator('.m-tab[data-nav="tasks"]').click()
            page.locator(".m-segment-row").wait_for(timeout=15000)
            page.locator('[data-act="task-tab"][data-tab="board"]').click()
            report["checks"]["mobile_full_tasks_and_board"] = "Task Board" in page.locator("#mScreen").inner_text() and page.locator('[data-act="new-task"]').count() == 1

            page.locator('.m-tab[data-nav="more"]').click()
            page.locator(".m-tile-grid").wait_for(timeout=15000)
            tile_count = page.locator(".m-tile").count()
            page.locator('.m-tile[data-nav="files"]').click()
            page.wait_for_function("() => (document.querySelector('.m-tree')?.innerText || '').includes('README.md')", timeout=20000)
            files_ok = "README.md" in page.locator("#mScreen").inner_text() and "hello.py" in page.locator("#mScreen").inner_text()
            page.locator('.m-tab[data-nav="more"]').click()
            page.locator(".m-tile-grid").wait_for(timeout=10000)
            page.locator('.m-tile[data-nav="goals"]').click()
            page.locator(".m-page-head h2", has_text="حالت هدف").wait_for(timeout=10000)
            goals_ok = page.locator('[data-act="new-goal"]').count() == 1
            page.locator('.m-tab[data-nav="more"]').click()
            page.locator(".m-tile-grid").wait_for(timeout=10000)
            page.locator('[data-act="settings"]').first.click()
            page.locator(".m-sheet").wait_for(timeout=10000)
            sheet_ok = page.locator(".m-sheet input[name='memory_mode']").count() == 1 and "AES-256-GCM" in page.locator(".m-sheet").inner_text()
            page.locator(".m-sheet-close").click()
            page.locator(".m-sheet").wait_for(state="detached", timeout=10000)
            report["checks"]["mobile_full_tools_files_goals_settings"] = tile_count >= 12 and files_ok and goals_ok and sheet_ok
            page.screenshot(path=str(SCREENSHOTS / "mobile-pwa-more-tools.png"))
            page.locator('.m-tab[data-nav="chat"]').click()
            page.locator("#mMessages").wait_for(timeout=10000)
            report["checks"]["mobile_full_navigation_returns_to_chat"] = page.locator("#mInput").count() == 1 and page.locator("#mSend").count() == 1

            # A brand-new browser context (another phone) must NOT be signed in without scanning the QR.
            fresh = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
            fresh.add_init_script("try{window.localStorage.setItem('nf.studio.lang','fa')}catch(e){}")
            fresh_page = fresh.new_page()
            fresh_page.goto(mobile_url, wait_until="domcontentloaded", timeout=60000)
            fresh_page.wait_for_selector(".m-gate", timeout=15000)
            report["checks"]["fresh_phone_requires_qr_pairing"] = "NeuroForge Mobile" in fresh_page.locator(".m-gate").inner_text()
            fresh.close()

            # Revoke the phone from the desktop API: the connected PWA receives the revocation event.
            devices = api(base, token, "/api/mobile").get("devices") or []
            active = [d for d in devices if not d.get("revoked")]
            report["checks"]["device_registered_on_desktop"] = bool(active)
            if active:
                api(base, token, f"/api/mobile/devices/{active[0]['id']}", method="DELETE")
                page.wait_for_selector(".m-gate-orb.revoked", timeout=20000)
                report["checks"]["revocation_reaches_phone"] = "Pairing revoked" in page.locator(".m-gate").inner_text()
            else:
                report["checks"]["revocation_reaches_phone"] = False
            # OpenBot's static hosting sends `worker-src 'none'`. The PWA ships a
            # service worker for hosts that allow one, but this host blocks it.
            # Persistent login is localStorage + device pairing (verified above),
            # so only report these policy messages separately from app errors.
            worker_csp_notes = [item for item in console_errors if "worker-src 'none'" in item]
            app_console_errors = [item for item in console_errors if item not in worker_csp_notes]
            report["console_errors"] = app_console_errors
            report["hosting_worker_csp_notes"] = worker_csp_notes
            report["checks"]["no_app_console_errors"] = len(app_console_errors) == 0
            browser.close()
        report["ok"] = all(report["checks"].values()) and not report["errors"]
    except Exception as exc:
        report["errors"].append(f"{type(exc).__name__}: {exc}")
    finally:
        if proc is not None:
            kill_tree(proc)
            try:
                proc.wait(timeout=8)
            except Exception:
                pass
        if log is not None:
            try:
                log.close()
            except Exception:
                pass
        shutil.rmtree(data_dir, ignore_errors=True)
        shutil.rmtree(project_dir, ignore_errors=True)
        shutil.rmtree(ROOT / "build" / "runtime-tmp", ignore_errors=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
