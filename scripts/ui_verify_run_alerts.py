"""Regression check: a finished run triggers a Windows notification payload, chime and in-app toast.

Simulates the exact WebSocket fan-out the backend sends ("studio:event" CustomEvents) with a stubbed
Electron bridge (window.studio.notifyRunComplete) and a fake AudioContext that counts oscillators.

Run with a Python that has Playwright installed:
    python -X utf8 scripts/ui_verify_run_alerts.py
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
EVIDENCE = ROOT / "docs" / "evidence" / "ui-verification-run-alerts.json"
WORK = ROOT / "build" / "ui-run-alerts-work"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
TOKEN = "ui-run-alerts-token"
INIT_SCRIPT = r"""
window.__runAlerts = [];
window.__audioContexts = 0;
window.__oscillators = 0;
window.studio = {
  isElectron: true,
  platform: 'win32',
  selectFolder: async () => null,
  selectFile: async () => null,
  openExternal: async () => {},
  setTheme: async (theme) => ({ ok: true, theme }),
  runtime: { version: '2.0.0-beta.1' },
  notifyRunComplete: async (payload) => { window.__runAlerts.push(payload); return { ok: true, supported: true }; },
  onProjectFolderPicked: () => () => {},
  onNotificationClicked: () => () => {},
};
class FakeAudioParam {
  constructor() { this.value = 0; }
  setValueAtTime() {}
  exponentialRampToValueAtTime() {}
}
class FakeAudioContext {
  constructor() {
    window.__audioContexts += 1;
    this.state = 'running';
    this.currentTime = 0;
    this.destination = {};
  }
  createGain() { return { gain: new FakeAudioParam(), connect() {} }; }
  createOscillator() {
    window.__oscillators += 1;
    return { type: 'sine', frequency: new FakeAudioParam(), connect() {}, start() {}, stop() {} };
  }
  resume() { return Promise.resolve(); }
  close() { return Promise.resolve(); }
}
window.AudioContext = FakeAudioContext;
window.webkitAudioContext = FakeAudioContext;
"""


def free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/pid", str(proc.pid), "/T", "/F"], capture_output=True, timeout=15)
    else:
        proc.terminate()


def main() -> int:
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    if WORK.exists():
        shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True)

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

        def emit(page, run_id: str, status: str, *, title: str = "ساخت صفحه فرود", kind: str = "karen", room_id: str = "room_alerts", project_id: str = "prj_alerts") -> None:
            page.evaluate(
                """(detail) => window.dispatchEvent(new CustomEvent('studio:event', { detail }))""",
                {"type": "run.updated", "payload": {"run": {"id": run_id, "kind": kind, "status": status, "title": title, "room_id": room_id, "project_id": project_id}}},
            )
            page.wait_for_timeout(120)

        def alerts(page) -> list[dict[str, Any]]:
            return page.evaluate("() => window.__runAlerts || []")

        def audio(page) -> dict[str, int]:
            return page.evaluate("() => ({ contexts: window.__audioContexts || 0, oscillators: window.__oscillators || 0 })")

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            context = browser.new_context(viewport={"width": 1500, "height": 940})
            context.add_init_script(INIT_SCRIPT)
            page = context.new_page()
            page.on("console", lambda msg: errors.append(f"console.{msg.type}: {msg.text[:300]}") if msg.type == "error" else None)
            page.on("pageerror", lambda exc: errors.append(f"pageerror: {str(exc)[:300]}"))
            page.goto(f"http://127.0.0.1:{port}/?token={TOKEN}", wait_until="domcontentloaded")
            page.locator(".ws-welcome h1").wait_for(timeout=30000)
            page.wait_for_timeout(500)

            # 1. running -> completed: one alert, OS notification payload, 3-note chime and an in-app toast.
            emit(page, "run_done_1", "running", title="ساخت صفحه فرود")
            checks["running_start_event_does_not_alert"] = alerts(page) == [] and audio(page)["contexts"] == 0
            emit(page, "run_done_1", "completed", title="ساخت صفحه فرود")
            page.locator(".toast-stack .toast.ok").first.wait_for(timeout=5000)
            got = alerts(page)
            notes["completed_alerts"] = got
            checks["completed_run_sends_one_desktop_notification"] = len(got) == 1
            checks["desktop_alert_kind_is_completed"] = bool(got) and got[0].get("kind") == "completed"
            checks["desktop_alert_carries_run_title_and_body"] = bool(got) and "ساخت صفحه فرود" in str(got[0].get("title", "")) + str(got[0].get("body", ""))
            checks["desktop_alert_carries_room_and_project"] = bool(got) and got[0].get("roomId") == "room_alerts" and got[0].get("projectId") == "prj_alerts"
            checks["completed_run_plays_three_note_chime"] = audio(page) == {"contexts": 1, "oscillators": 3}
            toast_text = page.locator(".toast-stack .toast.ok").first.inner_text()
            notes["completed_toast"] = toast_text
            checks["completed_run_shows_in_app_toast_with_title"] = "ساخت صفحه فرود" in toast_text

            # 2. Duplicate completed events (and later progress updates) never alert twice.
            emit(page, "run_done_1", "completed", title="ساخت صفحه فرود")
            emit(page, "run_done_1", "completed", title="ساخت صفحه فرود")
            checks["duplicate_completed_event_is_ignored"] = len(alerts(page)) == 1 and audio(page)["contexts"] == 1

            # 3. Quick status runs do not chime.
            emit(page, "run_quick", "running", kind="quick", title="وضعیت تیم")
            emit(page, "run_quick", "completed", kind="quick", title="وضعیت تیم")
            checks["quick_status_run_does_not_alert"] = len(alerts(page)) == 1 and audio(page)["contexts"] == 1

            # 4. waiting_input pause and the old run's "User responded" completion never alert.
            emit(page, "run_wait", "running", title="کار نیازمند تایید")
            emit(page, "run_wait", "waiting_input", title="کار نیازمند تایید")
            checks["waiting_for_input_does_not_alert"] = len(alerts(page)) == 1
            emit(page, "run_wait", "completed", title="کار نیازمند تایید")
            checks["old_run_completed_on_user_answer_does_not_alert"] = len(alerts(page)) == 1 and audio(page)["contexts"] == 1

            # 5. Cancellation is user-initiated: no alert/chime.
            emit(page, "run_cancel", "running", title="کار لغوشده")
            emit(page, "run_cancel", "cancelled", title="کار لغوشده")
            checks["cancelled_run_does_not_alert"] = len(alerts(page)) == 1 and audio(page)["contexts"] == 1

            # 6. A failed run alerts with the failed kind and a lower three-note chime.
            emit(page, "run_fail", "running", title="دیپلوی ناموفق")
            emit(page, "run_fail", "failed", title="دیپلوی ناموفق")
            page.locator(".toast-stack .toast.error").first.wait_for(timeout=5000)
            got = alerts(page)
            notes["all_alerts"] = got
            checks["failed_run_sends_failed_notification"] = len(got) == 2 and got[-1].get("kind") == "failed" and "دیپلوی ناموفق" in str(got[-1].get("title", "")) + str(got[-1].get("body", ""))
            checks["failed_run_plays_lower_chime"] = audio(page) == {"contexts": 2, "oscillators": 6}
            checks["failed_run_shows_error_toast"] = "دیپلوی ناموفق" in page.locator(".toast-stack .toast.error").first.inner_text()

            # 7. A completed event without an observed live start (e.g. page reload/old history) is ignored.
            emit(page, "run_old", "completed", title="کار قدیمی")
            checks["completed_event_without_live_start_is_ignored"] = len(alerts(page)) == 2 and audio(page)["contexts"] == 2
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
        "source": "scripts/ui_verify_run_alerts.py (Playwright Chromium)",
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
