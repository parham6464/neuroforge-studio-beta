r"""Regression check for the Dec-27 chat scroll jump.

Opening a room used to run a CSS ``scroll-behavior: smooth`` animation toward the
bottom while the scroll handler noticed ``scrollTop <= 110`` during that animation,
auto-loaded 30 older messages and re-anchored the view in the middle of the list.
The chat visibly scrolled down and then jumped back up (and silently pulled older
history on every room open).

Run with a Python that has Playwright installed:
    python -X utf8 scripts/ui_verify_scroll.py
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import sqlite3
import subprocess
import time
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "docs" / "evidence" / "ui-verification-scroll.json"
WORK = ROOT / "build" / "ui-scroll-work"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
TOKEN = "ui-scroll-token"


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


INIT_JS = r"""
(() => {
  window.__frames = [];
  const tick = () => {
    const el = document.querySelector('.nf-chatstream');
    const title = document.querySelector('.ws-chat-head strong');
    window.__frames.push({
      t: performance.now(),
      title: title ? title.textContent.trim() : '',
      top: el ? el.scrollTop : null,
      sh: el ? el.scrollHeight : null,
      ch: el ? el.clientHeight : null,
      rows: document.querySelectorAll('.nf-msg-row').length,
    });
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
})();
"""


def visible_frames(page, start_index: int, expected_title: str, expected_rows: int, ms: int = 1500) -> list[dict[str, Any]]:
    raw = page.evaluate("(start) => window.__frames.slice(start)", start_index)
    if not raw:
        return []
    # Workspace first renders the new room title with the previous room's messages for one commit,
    # then shows the loading spinner (no .nf-chatstream, top is None), then mounts the new messages.
    # Only frames after the final loading gap belong to the opened room.
    null_indexes = [i for i, frame in enumerate(raw) if frame["top"] is None]
    candidates = raw[(null_indexes[-1] + 1):] if null_indexes else [f for f in raw if f["title"] == expected_title and f["rows"] == expected_rows]
    if not candidates:
        return []
    t0 = candidates[0]["t"]
    return [frame for frame in candidates if frame["top"] is not None and frame["title"] == expected_title and frame["t"] - t0 <= ms]


def check_open_lands_at_bottom_without_motion(frames: list[dict[str, Any]]) -> tuple[bool, dict[str, Any]]:
    if not frames:
        return False, {"reason": "no visible chat frames after opening room"}
    first = frames[0]
    last = frames[-1]
    max_scroll = max(0.0, float(first["sh"]) - float(first["ch"]))
    deltas = [round(frames[i]["top"] - frames[i - 1]["top"], 1) for i in range(1, len(frames))]
    moved_up = sum(1 for d in deltas if d < -1.0)
    moved_down = sum(1 for d in deltas if d > 1.0)
    at_bottom_first = abs(float(first["top"]) - max_scroll) <= 2.0
    at_bottom_last = abs(float(last["top"]) - (float(last["sh"]) - float(last["ch"]))) <= 2.0
    stayed_at_bottom = all(abs(float(f["top"]) - (float(f["sh"]) - float(f["ch"]))) <= 2.0 for f in frames)
    ok = at_bottom_first and at_bottom_last and stayed_at_bottom and moved_up == 0 and moved_down == 0 and last["rows"] == 30
    return ok, {
        "first": first,
        "last": last,
        "max_scroll_first": max_scroll,
        "moved_up_frames": moved_up,
        "moved_down_frames": moved_down,
        "at_bottom_first": at_bottom_first,
        "at_bottom_last": at_bottom_last,
        "stayed_at_bottom": stayed_at_bottom,
        "rows_after_open": last["rows"],
    }


def main() -> int:
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    if WORK.exists():
        shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True)
    data_dir = WORK / "data"
    project_dir = WORK / "scroll_project"
    project_dir.mkdir(parents=True)
    (project_dir / "index.html").write_text("<!doctype html><title>Scroll repro</title><h1>Scroll</h1>", encoding="utf-8")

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
        project = api(port, "/api/projects", method="POST", payload={"name": "Scroll Project", "path": str(project_dir)})
        long_room = api(port, f"/api/projects/{project['id']}/rooms", method="POST", payload={"name": "Long Room", "kind": "team", "category": "General", "agent_ids": ["agt_karen"]})
        short_room = api(port, f"/api/projects/{project['id']}/rooms", method="POST", payload={"name": "Short Room", "kind": "team", "category": "General", "agent_ids": ["agt_karen"]})
        medium_room = api(port, f"/api/projects/{project['id']}/rooms", method="POST", payload={"name": "Medium Room", "kind": "team", "category": "General", "agent_ids": ["agt_karen"]})

        conn = sqlite3.connect(data_dir / "studio.db")
        base = datetime.now(UTC) - timedelta(hours=3)
        for room, count, body in (
            (long_room, 72, ("Message {i} in Long Room: " + ("about chat settings and scroll position " * 4))),
            (short_room, 4, "Short message {i}"),
            (medium_room, 34, "Medium message {i} " + ("with a little more text so thirty messages just overflow the viewport " * 2)),
        ):
            for i in range(count):
                ts = (base + timedelta(seconds=i)).isoformat(timespec="seconds")
                is_user = i % 2 == 0
                conn.execute(
                    "INSERT INTO messages (id, room_id, session_id, sender_type, sender_id, sender_name, recipient_id, kind, content, artifact_json, requires_response, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        f"msg-{room['name'].split()[0].lower()}-{i}", room["id"], room.get("session_id") or "sess-scroll",
                        "user" if is_user else "agent", "user" if is_user else "agt_karen", "You" if is_user else "Karen",
                        "all", "message", body.format(i=i), "null", 0, ts,
                    ),
                )
        conn.commit()
        conn.close()

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            context = browser.new_context(viewport={"width": 1400, "height": 860})
            page = context.new_page()
            page.on("console", lambda msg: errors.append(f"console.{msg.type}: {msg.text[:300]}") if msg.type == "error" else None)
            page.on("pageerror", lambda exc: errors.append(f"pageerror: {str(exc)[:300]}"))
            page.add_init_script(INIT_JS)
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

            project_row = page.locator(".ws-project", has_text="Scroll Project").first
            project_row.wait_for(timeout=15000)
            if not project_row.locator(".ws-project-rooms").is_visible():
                project_row.locator(".ws-project-toggle").first.click()
                page.wait_for_timeout(250)
            long_row = project_row.locator(".ws-room-row", has_text="Long Room").first
            short_row = project_row.locator(".ws-room-row", has_text="Short Room").first
            medium_row = project_row.locator(".ws-room-row", has_text="Medium Room").first
            long_row.wait_for(state="visible", timeout=8000)

            def open_room(label: str, locator, expected_title: str, expected_rows: int) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
                start = page.evaluate("() => window.__frames.length")
                locator.click()
                page.wait_for_timeout(1500)
                frames = visible_frames(page, start, expected_title, expected_rows, ms=1500)
                ok, detail = check_open_lands_at_bottom_without_motion(frames)
                notes[label] = detail
                return {"ok": ok, "frames": frames, "detail": detail}, detail, frames

            opened, _, frames1 = open_room("welcome_to_long", long_row, "Long Room", 30)
            checks["opening_long_room_lands_at_bottom_without_scrolling_animation"] = opened["ok"]
            notes["welcome_to_long_timeline"] = [{"dt": round(f["t"] - frames1[0]["t"], 1), "top": round(f["top"], 1), "rows": f["rows"]} for f in frames1[::3]] if frames1 else []

            # First verify the short room opens at the top with all 4 rows.
            short_row.click()
            page.wait_for_timeout(700)
            short_state = page.evaluate("() => { const el = document.querySelector('.nf-chatstream'); return el ? { top: el.scrollTop, rows: document.querySelectorAll('.nf-msg-row').length, sh: el.scrollHeight, ch: el.clientHeight, title: (document.querySelector('.ws-chat-head strong') || {}).textContent || '' } : null; }")
            notes["short_room_state"] = short_state
            checks["short_room_opens_at_top_with_four_rows"] = bool(short_state and short_state["rows"] == 4 and abs(short_state["top"]) <= 1 and short_state["title"].strip() == "Short Room")

            opened2, _, frames2 = open_room("short_to_long", long_row, "Long Room", 30)
            checks["switching_to_long_room_lands_at_bottom_without_scrolling_animation"] = opened2["ok"]
            notes["short_to_long_timeline"] = [{"dt": round(f["t"] - frames2[0]["t"], 1), "top": round(f["top"], 1), "rows": f["rows"]} for f in frames2[::3]] if frames2 else []

            # Medium room: has one extra older page (34 messages); opening it must not auto-pull that older history.
            opened3, detail3, _ = open_room("medium", medium_row, "Medium Room", 30)
            notes["medium_scroll_overflow_px"] = round(float(detail3["max_scroll_first"]), 1)
            checks["medium_room_open_does_not_auto_load_older_history"] = bool(opened3["frames"] and detail3["rows_after_open"] == 30 and detail3["stayed_at_bottom"])

            # Go back to Long Room, then a real user wheel-up to the top must still load older messages and keep the anchor.
            long_row.click()
            page.wait_for_timeout(600)
            scroller = page.locator(".nf-chatstream")
            scroller.hover()
            page.mouse.wheel(0, -8000)
            rows_after_wheel = 0
            for _ in range(40):
                rows_after_wheel = page.evaluate("() => document.querySelectorAll('.nf-msg-row').length")
                if rows_after_wheel > 30:
                    break
                page.wait_for_timeout(150)
            page.wait_for_timeout(450)
            history_state = page.evaluate("() => { const el = document.querySelector('.nf-chatstream'); return el ? { top: el.scrollTop, rows: document.querySelectorAll('.nf-msg-row').length, sh: el.scrollHeight } : null; }")
            notes["manual_scroll_history_state"] = history_state
            checks["manual_scroll_to_top_loads_older_messages_and_keeps_anchor"] = bool(history_state and history_state["rows"] > 30 and history_state["top"] > 500)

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
        "source": "scripts/ui_verify_scroll.py (Playwright Chromium, per-frame scrollTop sampling)",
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
