r"""Dec-27 UI verification: dark-theme agent list/menu contrast, per-room + total token usage, and an
anti-slop rendered contrast audit of the Workspace and AI Hub in dark and light themes.

Run with:
    .venv\Scripts\python.exe -X utf8 scripts\ui_verify_v9.py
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
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SCREENSHOTS = ROOT / "docs" / "screenshots"
EVIDENCE = ROOT / "docs" / "evidence" / "ui-verification-v9.json"
BROWSER_REPORT = ROOT / "docs" / "evidence" / "antislop-browser-report.json"
LOG_PATH = ROOT / "build" / "ui-verify-v9-backend.log"
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
TOKEN = "ui-v9-token"

CONTRAST_JS = r"""
() => {
  const parse = (s) => {
    const m = String(s || '').match(/rgba?\(([^)]+)\)/);
    if (!m) return null;
    const p = m[1].split(',').map((x) => parseFloat(x));
    return { r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1 };
  };
  const lum = ({ r, g, b }) => {
    const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
  };
  const ratio = (a, b) => { const l1 = lum(a), l2 = lum(b); const hi = Math.max(l1, l2), lo = Math.min(l1, l2); return (hi + 0.05) / (lo + 0.05); };
  const describe = (el) => {
    if (!el) return '';
    const cls = (el.className && typeof el.className === 'string') ? '.' + el.className.trim().split(/\s+/).slice(0, 2).join('.') : '';
    return el.tagName.toLowerCase() + cls;
  };
  const out = [];
  for (const el of document.querySelectorAll('body *')) {
    let text = '';
    for (const n of el.childNodes) if (n.nodeType === 3) text += n.nodeValue;
    text = text.replace(/\s+/g, ' ').trim();
    if (text.length < 2) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none') continue;
    const rect = el.getBoundingClientRect();
    if (rect.width < 1 || rect.height < 1) continue;
    if (parseFloat(cs.opacity) < 0.9) continue;
    if (el.closest('button:disabled,[disabled],[aria-disabled="true"]')) continue;
    if (el.offsetParent === null && cs.position !== 'fixed') continue;
    const fg = parse(cs.color);
    if (!fg || fg.a < 0.9) continue;
    let bg = null, node = el, image = false;
    while (node && node !== document.documentElement) {
      const ncs = getComputedStyle(node);
      if (ncs.backgroundImage && ncs.backgroundImage !== 'none') { image = true; break; }
      const c = parse(ncs.backgroundColor);
      if (c && c.a > 0.6) { bg = c; break; }
      node = node.parentElement;
    }
    if (!bg || image) continue; // gradient/image backgrounds need pixel sampling; not claimed as computed contrast
    const fs = parseFloat(cs.fontSize);
    const bold = parseInt(cs.fontWeight, 10) >= 700;
    const large = fs >= 24 || (fs >= 18.66 && bold);
    const min = large ? 3.0 : 4.5;
    const cr = ratio(fg, bg);
    if (cr + 0.05 < min) {
      const path = [];
      let cur = el;
      for (let i = 0; cur && i < 4; i++) { path.unshift(describe(cur)); cur = cur.parentElement; }
      out.push({
        rule: 'contrast', severity: 'high', file: 'desktop/frontend/src (rendered)', line: 0,
        selector: path.join(' > '), text: text.slice(0, 90), ratio: Math.round(cr * 100) / 100,
        min, fontSize: fs, color: cs.color, background: `rgb(${Math.round(bg.r)}, ${Math.round(bg.g)}, ${Math.round(bg.b)})`,
        message: `Rendered text contrast ${Math.round(cr * 100) / 100}:1 is below ${min}:1 (font ${fs}px, on gradient/background${image ? ' image' : ''}).`,
      });
      if (out.length >= 30) break;
    }
  }
  return out;
}
"""

SELECTOR_CONTRAST_JS = r"""
(selectors) => {
  const parse = (s) => {
    const m = String(s || '').match(/rgba?\(([^)]+)\)/);
    if (!m) return null;
    const p = m[1].split(',').map((x) => parseFloat(x));
    return { r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1 };
  };
  const lum = ({ r, g, b }) => {
    const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
  };
  const ratio = (a, b) => { const l1 = lum(a), l2 = lum(b); const hi = Math.max(l1, l2), lo = Math.min(l1, l2); return (hi + 0.05) / (lo + 0.05); };
  return selectors.map((sel) => {
    const el = document.querySelector(sel);
    if (!el) return { selector: sel, found: false };
    const cs = getComputedStyle(el);
    const fg = parse(cs.color);
    let node = el, bg = null;
    while (node && node !== document.documentElement) {
      const c = parse(getComputedStyle(node).backgroundColor);
      if (c && c.a > 0.6) { bg = c; break; }
      node = node.parentElement;
    }
    if (!fg || !bg) return { selector: sel, found: true, ratio: null, color: cs.color, background: bg };
    return { selector: sel, found: true, ratio: Math.round(ratio(fg, bg) * 100) / 100, color: cs.color, background: `rgb(${Math.round(bg.r)}, ${Math.round(bg.g)}, ${Math.round(bg.b)})`, fontSize: cs.fontSize, fontWeight: cs.fontWeight };
  });
}
"""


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
    work_root = ROOT / "build" / "ui-v9-work"
    if work_root.exists():
        shutil.rmtree(work_root, ignore_errors=True)
    work_root.mkdir(parents=True, exist_ok=True)
    data_dir = work_root / "data"
    project_dir = work_root / "v9_project"
    project_dir.mkdir(parents=True, exist_ok=True)
    (project_dir / "index.html").write_text("<!doctype html><title>V9</title><h1>V9 project</h1>", encoding="utf-8")

    port = free_port()
    env = {**os.environ, "PYTHONPATH": str(ROOT / "backend"), "STUDIO_VOICE_AUTO_DOWNLOAD": "0", "STUDIO_REMOTE_DISABLE": "1", "STUDIO_SCHEDULER_DISABLE": "1",
           "GITHUB_TOKEN": "", "GH_TOKEN": ""}
    runtime_tmp = ROOT / "build" / "runtime-tmp"
    runtime_tmp.mkdir(parents=True, exist_ok=True)
    env["TEMP"] = env["TMP"] = env["TMPDIR"] = str(runtime_tmp)
    command = [str(PYTHON), "-m", "studio_backend", "serve", "--port", str(port), "--token", TOKEN, "--data-dir", str(data_dir), "--static-dir", str(ROOT / "desktop" / "frontend" / "dist")]

    checks: dict[str, bool] = {}
    errors: list[str] = []
    screenshots: list[str] = []
    notes: dict[str, Any] = {}
    browser_findings: list[dict[str, Any]] = []

    def shot(page, name: str) -> None:
        path = SCREENSHOTS / name
        page.screenshot(path=str(path), full_page=False)
        screenshots.append(str(path.relative_to(ROOT)).replace("\\", "/"))

    def check_selector_contrast(page, selectors: list[str], minimum: float = 4.5) -> dict[str, Any]:
        rows = page.evaluate(SELECTOR_CONTRAST_JS, selectors)
        return {"rows": rows, "ok": all(row.get("found") and isinstance(row.get("ratio"), (int, float)) and row["ratio"] >= minimum for row in rows)}

    def rendered_scan(page, label: str, theme: str) -> None:
        rows = page.evaluate(CONTRAST_JS)
        notes.setdefault("contrast_scans", {})[f"{label}_{theme}"] = rows
        for row in rows:
            browser_findings.append({**row, "page": label, "theme": theme})

    proc: subprocess.Popen | None = None
    try:
        log = open(LOG_PATH, "wb")
        proc = subprocess.Popen(command, cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT)
        wait_health(port, proc)

        project = api(port, "/api/projects", method="POST", payload={"name": "V9 Project", "path": str(project_dir)})
        api(port, "/api/settings", method="PATCH", payload={"workspace_root": str(work_root / "workspace")})
        backend_dev = api(port, "/api/agents", method="POST", payload={"name": "V9 Backend", "role": "Backend Developer", "provider_id": "prov-opencode", "engine": "opencode", "model": "opencode-go/deepseek-v4.1-flash"})
        designer = api(port, "/api/agents", method="POST", payload={"name": "V9 Designer", "role": "UI/UX Designer", "provider_id": "prov-opencode", "engine": "opencode", "model": "opencode-go/deepseek-v4.1-flash"})
        room = api(port, f"/api/projects/{project['id']}/rooms", method="POST", payload={"name": "V9 Team", "kind": "team", "category": "General", "agent_ids": ["agt_karen", backend_dev["id"], designer["id"]]})
        other_room = api(port, f"/api/projects/{project['id']}/rooms", method="POST", payload={"name": "V9 Design", "kind": "team", "category": "General", "agent_ids": ["agt_karen", designer["id"]]})

        conn = sqlite3.connect(data_dir / "studio.db")
        ts = datetime.now(UTC).isoformat(timespec="seconds")
        conn.execute(
            "INSERT INTO provider_usage (provider_id,model,input_tokens,output_tokens,cached_tokens,source,created_at,room_id,agent_id) VALUES (?,?,?,?,?,?,?,?,?)",
            ("prov-opencode", "opencode-go/deepseek-v4.1-flash", 1000, 50, 900, "cli", ts, room["id"], "agt_karen"),
        )
        conn.execute(
            "INSERT INTO provider_usage (provider_id,model,input_tokens,output_tokens,cached_tokens,source,created_at,room_id,agent_id) VALUES (?,?,?,?,?,?,?,?,?)",
            ("prov-opencode", "opencode-go/deepseek-v4.1-flash", 200, 10, 0, "cli", ts, other_room["id"], "agt_karen"),
        )
        conn.commit()
        conn.close()
        room_usage = api(port, f"/api/context/usage?room_id={room['id']}&model=opencode-go/deepseek-v4.1-flash")
        checks["api_room_usage_and_total_are_measured"] = (
            room_usage["used_tokens"] == 1000 and room_usage["estimated"] is False
            and room_usage["room_usage"]["total_tokens"] == 1050 and room_usage["room_usage"]["cache_hit_percent"] == 90.0
            and room_usage["usage"]["total_tokens"] == 1260
        )
        notes["api_usage_before_ui"] = {"used": room_usage["used_tokens"], "room": room_usage["room_usage"]["total_tokens"], "room_cache": room_usage["room_usage"]["cache_hit_percent"], "total": room_usage["usage"]["total_tokens"]}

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
                chooser.wait_for(timeout=6000)
                if chooser.count():
                    page.locator('[data-testid="lang-choice-fa"]').first.click()
                    chooser.wait_for(state="detached", timeout=8000)
            except Exception:
                pass
            page.wait_for_timeout(400)

            # Expand V9 Project and open the V9 Team room so the right inspector lists its agents.
            proj_row = page.locator(".ws-project", has_text="V9 Project").first
            proj_row.wait_for(timeout=20000)
            if not proj_row.locator(".ws-project-rooms").is_visible():
                proj_row.locator(".ws-project-toggle").first.click()
                page.wait_for_timeout(250)
            room_row = proj_row.locator(".ws-room-row", has_text="V9 Team").first
            room_row.wait_for(state="visible", timeout=10000)
            room_row.click()
            page.locator(".ws-chat-head").wait_for(timeout=15000)
            page.wait_for_timeout(500)
            inspector = page.locator(".ws-inspector")
            if not inspector.is_visible():
                page.locator(".ws-inspector-toggle").first.click()
                inspector.wait_for(timeout=5000)
            page.locator(".ws-agent-row").first.wait_for(timeout=10000)
            dark_theme_is_default = page.evaluate("() => document.documentElement.dataset.theme") == "dark"
            checks["dark_theme_is_default_for_screenshots"] = dark_theme_is_default
            if not dark_theme_is_default:
                page.locator('.nf-rail button[aria-label="Switch to dark theme"]').first.click()
                page.wait_for_timeout(300)

            rows_check = check_selector_contrast(page, [".ws-agent-row .ws-agent-text strong", ".ws-agent-row .ws-agent-text small", ".ws-agent-row .ws-agent-status"], 4.5)
            checks["dark_agent_list_text_is_readable"] = rows_check["ok"]
            notes["agent_list_contrast"] = rows_check["rows"]
            shot(page, "v9-01-dark-agent-list.png")

            page.locator(".ws-agent-row").first.click(button="right")
            menu = page.locator(".nf-agent-menu")
            menu.wait_for(timeout=8000)
            menu_check = check_selector_contrast(page, [".nf-agent-menu-head strong", ".nf-agent-menu-head small", ".nf-agent-menu-item strong", ".nf-agent-menu-item small"], 4.5)
            checks["dark_agent_menu_text_is_readable"] = menu_check["ok"]
            notes["agent_menu_contrast"] = menu_check["rows"]
            shot(page, "v9-02-dark-agent-menu.png")
            page.locator(".nf-agent-menu-backdrop").click(position={"x": 30, "y": 30})
            page.wait_for_timeout(250)

            # Usage widget: per-room tokens on the chip, per-room + all-rooms totals in the popover.
            chip = page.locator(".nf-usage-chip")
            chip.wait_for(timeout=10000)
            chip_text = chip.inner_text()
            checks["room_chip_shows_room_tokens_and_cache_rate"] = "1.1K tokens" in chip_text and "90% cached" in chip_text and "این گفتگو" in chip_text
            notes["usage_chip"] = chip_text[:200]
            chip.click()
            pop = page.locator(".nf-usage-pop")
            pop.wait_for(timeout=8000)
            pop_text = pop.inner_text()
            pop_lower = pop_text.lower()
            checks["usage_popover_shows_room_and_all_rooms_totals"] = all(token in pop_lower for token in ("this room", "all rooms", "1.1k", "1.3k", "90%", "75%", "v9 team", "v9 design"))
            notes["usage_popover"] = pop_text[:600]
            shot(page, "v9-03-usage-room-total.png")
            chip.click()
            rendered_scan(page, "workspace", "dark")

            # AI Hub shows the total usage card (settings-like overview) and passes a dark+light scan.
            page.locator('.nf-rail button[aria-label^="Universal AI Hub"]').first.click()
            overview = page.locator('[data-testid="usage-overview"]')
            overview.wait_for(timeout=15000)
            wait_until(lambda: "1.3K" in overview.inner_text(), timeout=10)
            overview_text = overview.inner_text()
            checks["ai_hub_usage_card_shows_total_and_rooms"] = all(token in overview_text for token in ("1.3K", "1.1K", "75%", "V9 Team", "V9 Project"))
            notes["usage_card"] = overview_text[:500]
            shot(page, "v9-04-aihub-usage.png")
            rendered_scan(page, "ai_hub", "dark")

            page.locator('.nf-rail button[aria-label="Switch to light theme"]').first.click()
            page.wait_for_timeout(400)
            checks["theme_toggle_to_light"] = page.evaluate("() => document.documentElement.dataset.theme") == "light"
            rendered_scan(page, "ai_hub", "light")
            page.locator('.nf-rail button[aria-label^="Workspace"]').first.click()
            page.locator(".ws-chat-head").wait_for(timeout=15000)
            page.wait_for_timeout(500)
            rendered_scan(page, "workspace", "light")
            shot(page, "v9-05-workspace-light.png")
            browser.close()
    except Exception as exc:  # noqa: BLE001
        errors.append(f"{type(exc).__name__}: {exc}")
    finally:
        if proc is not None:
            kill_tree(proc)

    BROWSER_REPORT.write_text(json.dumps({
        "source": "scripts/ui_verify_v9.py (Playwright Chromium computed styles)",
        "project": "D:\\NeuroForge-Studio-Beta",
        "scanned": sorted({f"{item.get('page')}|{item.get('theme')}" for item in browser_findings}),
        "findings": browser_findings,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report = {
        "ok": all(checks.values()) and not errors,
        "checks": checks,
        "errors": errors,
        "notes": notes,
        "screenshots": screenshots,
        "rendered_contrast_findings": len(browser_findings),
        "summary": {"total": len(checks), "passed": sum(1 for value in checks.values() if value), "failed": [key for key, value in checks.items() if not value]},
    }
    EVIDENCE.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    print("rendered_contrast_findings:", len(browser_findings))
    if errors:
        print("errors:", json.dumps(errors, ensure_ascii=False)[:1500])
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
