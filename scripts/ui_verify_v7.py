r"""End-to-end verification for the status-truth / Operations / room-open round.

Covers:
1. A run left "running" by an earlier session is closed on start and no agent stays "working".
2. Operations shows an honest idle strip when nothing runs and a live strip while work is running.
3. A room (with its history) opens while another room's run is active.
4. After the run finishes, no agent is left "working".

Run with:
    D:\neuroforge\.venv\Scripts\python.exe -X utf8 scripts\ui_verify_v7.py
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import sqlite3
import subprocess
import threading
import time
import urllib.request
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SCREENSHOTS = ROOT / "docs" / "screenshots"
EVIDENCE = ROOT / "docs" / "evidence" / "ui-verification-v7.json"
LOG_PATH = ROOT / "build" / "ui-verify-v7-backend.log"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
TOKEN = "ui-v7-token"
MODEL_DELAY_SECONDS = 7.0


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


class SlowMockModelServer:
    """OpenAI-compatible mock that answers slowly so a run stays visibly active."""

    def __init__(self, delay: float) -> None:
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
                try:
                    body = json.loads(raw.decode("utf-8"))
                except Exception:
                    body = {}
                messages = body.get("messages") if isinstance(body, dict) else []
                text = "\n".join(str(item.get("content") or "") for item in (messages or []) if isinstance(item, dict))
                time.sleep(delay)
                if "advisory" in text.lower() and "json" in text.lower():
                    content = json.dumps({"ok": True, "compact": "- keep changes small"}, ensure_ascii=False)
                else:
                    content = (
                        "انجام شد.\nRESULT: بخش من کامل شد\nFILES: none\nCHECKS: none\nBLOCKER: none"
                    )
                outer.calls.append({"path": self.path, "chars": len(raw)})
                self._send(200, {"id": "chatcmpl-ui-v7", "object": "chat.completion", "created": int(time.time()), "model": "ui-model", "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30}})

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


def seed_stale_run(db_path: Path, project_id: str, room_id: str) -> str:
    """Simulate an earlier session that died mid-run: a running run row and a working agent."""
    stale = (datetime.now(UTC) - timedelta(hours=6)).isoformat(timespec="seconds")
    run_id = "run_v7stale0001"
    con = sqlite3.connect(db_path)
    con.execute(
        "INSERT INTO runs (id,project_id,room_id,trigger_message_id,title,kind,status,progress,summary,meta_json,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (run_id, project_id, room_id, None, "stale turn from yesterday", "chat", "running", 40, "", json.dumps({"target_agent_ids": ["agt_karen"]}), stale, stale),
    )
    con.execute(
        "INSERT INTO run_tasks (id,run_id,order_index,title,detail,status,progress,owner_agent_id,result,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        ("rt_v7stale0001", run_id, 0, "step", "", "in_progress", 50, "agt_karen", "", stale, stale),
    )
    con.execute("UPDATE agents SET status = 'working', current_task = 'stale task' WHERE id = 'agt_karen'")
    con.commit()
    con.close()
    return run_id


def main() -> int:
    SCREENSHOTS.mkdir(parents=True, exist_ok=True)
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    work_root = ROOT / "build" / "ui-v7-work"
    if work_root.exists():
        shutil.rmtree(work_root, ignore_errors=True)
    work_root.mkdir(parents=True, exist_ok=True)
    data_dir = work_root / "data"
    project_dir = work_root / "v7_project"
    project_dir.mkdir(parents=True, exist_ok=True)
    (project_dir / "app.py").write_text("def handler():\n    return 'ok'\n", encoding="utf-8")

    port = free_port()
    mock = SlowMockModelServer(MODEL_DELAY_SECONDS)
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

    def start_backend() -> subprocess.Popen:
        log = open(LOG_PATH, "ab")
        proc = subprocess.Popen(command, cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT)
        wait_health(port, proc)
        return proc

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
        # ---------------------------------------------------------------- seed (first session)
        proc = start_backend()
        project_id = api(port, "/api/projects", method="POST", payload={"name": "V7 Project", "path": str(project_dir)})["id"]
        connected = api(port, "/api/providers/connect", method="POST", payload={"name": "V7 Mock", "kind": "openai-compatible", "base_url": mock.base_url, "api_key": "k", "models": ["ui-model"], "model": "ui-model"})
        provider_id = connected["provider"]["id"]
        api(port, f"/api/providers/{provider_id}/set-karen", method="POST", payload={"model": "ui-model"})
        backend_dev = api(port, "/api/agents", method="POST", payload={"name": "Backend Dev", "role": "Backend Developer", "provider_id": provider_id, "engine": "openai-compatible", "model": "ui-model", "config": {"instruction": "Python APIs and tests"}})
        frontend_dev = api(port, "/api/agents", method="POST", payload={"name": "Frontend Dev", "role": "Frontend Developer", "provider_id": provider_id, "engine": "openai-compatible", "model": "ui-model", "config": {"instruction": "React UI"}})
        team_room = api(port, f"/api/projects/{project_id}/rooms", method="POST", payload={"name": "V7 Team Room", "kind": "team", "category": "General", "agent_ids": ["agt_karen", backend_dev["id"], frontend_dev["id"]]})
        history_room = api(port, f"/api/projects/{project_id}/rooms", method="POST", payload={"name": "V7 History Room", "kind": "team", "category": "General", "agent_ids": ["agt_karen"]})
        api(port, f"/api/rooms/{history_room['id']}/messages", method="POST", payload={"content": "یادداشت قدیمی این گفتگو", "dispatch": False, "requires_response": False})
        api(port, f"/api/rooms/{history_room['id']}/messages", method="POST", payload={"content": "پاسخ قبلی کارن در تاریخچه", "sender_type": "agent", "sender_id": "agt_karen", "sender_name": "Karen", "dispatch": False, "requires_response": False})

        # ---------------------------------------------------------------- crash simulation + restart
        kill_tree(proc)
        proc = None
        time.sleep(1.0)
        stale_run_id = seed_stale_run(data_dir / "studio.db", project_id, team_room["id"])
        proc = start_backend()
        agents_after_restart = api(port, "/api/agents")
        runs_after_restart = api(port, f"/api/runs?project_id={project_id}&limit=20")
        stale_run = next((item for item in runs_after_restart if item["id"] == stale_run_id), None)
        checks["restart_closes_interrupted_run_and_idles_agents"] = bool(
            stale_run and stale_run["status"] == "cancelled"
            and not [item for item in agents_after_restart if item["status"] == "working"]
        )
        notes["restart"] = {"stale_run_status": (stale_run or {}).get("status"), "working_agents": [item["name"] for item in agents_after_restart if item["status"] == "working"]}

        # ---------------------------------------------------------------- browser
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

            # Operations: idle strip + no working agents
            dismiss_chooser()
            page.locator('.nf-rail button[aria-label^="Operations"]').click()
            page.locator(".ops-page").wait_for(timeout=20000)
            page.wait_for_timeout(900)
            strip = page.locator("[data-live-strip]")
            strip.wait_for(timeout=15000)
            idle_count = strip.get_attribute("data-live-count")
            idle_text = strip.inner_text()
            checks["ops_shows_idle_strip_when_nothing_runs"] = idle_count == "0" and "No live work" in idle_text and page.locator(".ops-agent-state.working").count() == 0
            shot(page, "v7-01-ops-idle.png")

            # Start a real team run in the team room through the API while the UI is open.
            api(port, f"/api/rooms/{team_room['id']}/messages", method="POST", payload={"content": "یه بخش ورود و ثبت‌نام امن با تست کامل بساز و بازبینی کن", "recipient_id": "all"})
            active = wait_until(lambda: [run for run in api(port, f"/api/runs?room_id={team_room['id']}&limit=5") if run["status"] in {"running", "queued"}], timeout=25, interval=0.3)
            checks["team_run_starts"] = bool(active)
            working_now = [item["name"] for item in api(port, "/api/agents") if item["status"] == "working"]
            checks["agents_show_working_while_run_is_active"] = len(working_now) >= 1
            notes["working_during_run"] = working_now

            # Operations: live strip + working agents while the run is active
            dismiss_chooser()
            page.locator('.nf-rail button[aria-label^="Workspace"]').click()
            page.locator(".ws-tree").wait_for(timeout=20000)
            dismiss_chooser()
            page.locator('.nf-rail button[aria-label^="Operations"]').click()
            page.locator(".ops-page").wait_for(timeout=20000)
            live = wait_until(lambda: (strip.get_attribute("data-live-count") or "0") != "0", timeout=20, interval=0.3)
            checks["ops_live_strip_shows_active_run"] = bool(live)
            checks["ops_inspector_shows_working_agents"] = wait_until(lambda: page.locator(".ops-agent-state.working").count() >= 1, timeout=20, interval=0.3) is not False
            shot(page, "v7-02-ops-live.png")

            # Room with history must open while the other room's run is active
            dismiss_chooser()
            page.locator('.nf-rail button[aria-label^="Workspace"]').click()
            page.locator(".ws-tree").wait_for(timeout=20000)
            page.locator('.ws-side-tabs button[role="tab"]').nth(1).click()
            history_row = page.locator(".ws-room-row", has_text="V7 History Room").first
            history_row.wait_for(timeout=15000)
            history_row.click()
            opened = wait_until(lambda: "V7 History Room" in (page.locator(".ws-chat-head").inner_text() if page.locator(".ws-chat-head").count() else ""), timeout=15, interval=0.3)
            history_visible = wait_until(lambda: page.locator(".nf-msg-body", has_text="یادداشت قدیمی این گفتگو").count() > 0, timeout=15, interval=0.3)
            api_history = [str(item.get("content") or "") for item in api(port, f"/api/rooms/{history_room['id']}/messages?limit=20")]
            still_running = bool([run for run in api(port, f"/api/runs?room_id={team_room['id']}&limit=5") if run["status"] in {"running", "queued"}])
            checks["room_with_history_opens_while_run_is_active"] = bool(opened) and bool(history_visible) and still_running
            notes["room_open"] = {"opened": bool(opened), "history_visible": bool(history_visible), "run_still_active": still_running, "api_history": api_history[:4]}
            shot(page, "v7-03-room-opened-during-run.png")

            # Wait for the run to finish, then statuses must be honest again
            finished = wait_until(lambda: not [run for run in api(port, f"/api/runs?room_id={team_room['id']}&limit=5") if run["status"] in {"running", "queued"}], timeout=120, interval=0.5)
            checks["run_finishes"] = bool(finished)
            time.sleep(1.5)
            working_after = [item["name"] for item in api(port, "/api/agents") if item["status"] == "working"]
            checks["no_agent_is_working_after_the_run"] = not working_after
            dismiss_chooser()
            page.locator('.nf-rail button[aria-label^="Operations"]').click()
            page.locator(".ops-page").wait_for(timeout=20000)
            back_to_idle = wait_until(lambda: strip.get_attribute("data-live-count") == "0", timeout=20, interval=0.3)
            checks["ops_returns_to_idle_after_the_run"] = bool(back_to_idle)
            notes["working_after_run"] = working_after
            shot(page, "v7-04-ops-idle-again.png")
            browser.close()
    except Exception as exc:  # noqa: BLE001
        errors.append(f"{type(exc).__name__}: {exc}")
    finally:
        if proc is not None:
            kill_tree(proc)
        mock.close()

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
        print("errors:", json.dumps(errors, ensure_ascii=False)[:1200])
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
