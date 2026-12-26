r"""Browser verification for the Studio Beta UX/autonomy upgrade.

Covers: tabbed Agents/Projects sidebar with search and recent chats, personal
agent chat pages, lazy chat-history paging, hierarchical Files tree, room delete,
image attachment preview/zoom/download, composer paste + mentions + undo/redo,
Command Palette, subagent parent selector and the 10,000-token consultant cap.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import zlib
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SCREENSHOTS = ROOT / "docs" / "screenshots"
EVIDENCE = ROOT / "docs" / "evidence" / "ui-verification-upgrade.json"
LOG_PATH = ROOT / "build" / "ui-verify-upgrade-backend.log"
def _runtime_exe() -> Path:
    for candidate in (
        ROOT / "runtime-dist" / "neuroforge-studio-runtime" / "neuroforge-studio-runtime.exe",
        ROOT / "runtime-dist" / "neuroforge-studio-runtime.exe",
    ):
        if candidate.is_file():
            return candidate
    return ROOT / "runtime-dist" / "neuroforge-studio-runtime" / "neuroforge-studio-runtime.exe"

FROZEN = _runtime_exe()
TOKEN = "ui-upgrade-token"


def solid_png(width: int, height: int) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    rows = b"".join(b"\x00" + bytes([79, 141, 240]) * width for _ in range(height))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


PNG_BYTES = solid_png(220, 120)


def free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def api(port: int, path: str, *, method: str = "GET", payload: dict | None = None, timeout: int = 40):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {"X-Studio-Token": TOKEN, "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def api_status(port: int, path: str) -> int:
    try:
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers={"X-Studio-Token": TOKEN})
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code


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


def main() -> int:
    SCREENSHOTS.mkdir(parents=True, exist_ok=True)
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    data_dir = Path(tempfile.mkdtemp(prefix="nf-upgrade-ui-data-"))
    project_dir = Path(tempfile.mkdtemp(prefix="nf-upgrade-ui-project-"))
    (project_dir / "src" / "nested").mkdir(parents=True)
    (project_dir / "src" / "nested" / "app.py").write_text("def hello():\n    return 'upgrade-tree-ok'\n", encoding="utf-8")
    (project_dir / "README.md").write_text("# Upgrade UI fixture\n", encoding="utf-8")
    port = free_port()
    env = os.environ.copy()
    env["STUDIO_VOICE_AUTO_DOWNLOAD"] = "0"
    env["STUDIO_REMOTE_DISABLE"] = "1"
    env["STUDIO_SCHEDULER_DISABLE"] = "1"
    runtime_tmp = ROOT / "build" / "runtime-tmp"
    runtime_tmp.mkdir(parents=True, exist_ok=True)
    env["TEMP"] = env["TMP"] = env["TMPDIR"] = str(runtime_tmp)
    shared_models = Path(os.environ.get("APPDATA", "")) / "NeuroForgeStudioBeta" / "data" / "voice-models"
    if shared_models.is_dir():
        env["STUDIO_VOSK_MODELS_DIR"] = str(shared_models)
    checks: dict[str, bool] = {}
    errors: list[str] = []
    screenshots: list[str] = []
    message_requests: list[str] = []
    proc: subprocess.Popen | None = None
    log = None

    def shot(page, name: str) -> None:
        target = SCREENSHOTS / name
        page.screenshot(path=str(target), full_page=False)
        screenshots.append(str(target.relative_to(ROOT)).replace("\\", "/"))

    try:
        log = open(LOG_PATH, "wb")
        proc = subprocess.Popen(
            [str(FROZEN), "serve", "--port", str(port), "--token", TOKEN, "--data-dir", str(data_dir), "--static-dir", str(ROOT / "desktop" / "frontend" / "dist")],
            stdout=log, stderr=subprocess.STDOUT, env=env,
        )
        wait_health(port, proc)
        project = api(port, "/api/projects", method="POST", payload={"name": "Upgrade Demo", "path": str(project_dir)})
        history_room = api(port, f"/api/projects/{project['id']}/rooms", method="POST", payload={"name": "History Room", "kind": "team", "category": "General", "agent_ids": ["agt_karen"]})
        delete_room = api(port, f"/api/projects/{project['id']}/rooms", method="POST", payload={"name": "Delete Me", "kind": "team", "category": "General", "agent_ids": ["agt_karen"]})
        api(port, "/api/agents", method="POST", payload={"name": "Helper", "provider_id": "prov-opencode", "engine": "opencode", "model": "opencode-go/deepseek-v4.1-flash", "role": "Reviewer"})
        for index in range(45):
            api(port, f"/api/rooms/{history_room['id']}/messages", method="POST", payload={"content": f"old-message-{index:02d}", "recipient_id": "agt_karen", "dispatch": False})
        # Multipart upload through urllib for the image attachment.
        boundary = "----nfupgradeboundary"
        body = (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"preview.png\"\r\nContent-Type: image/png\r\n\r\n"
        ).encode() + PNG_BYTES + f"\r\n--{boundary}--\r\n".encode()
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/rooms/{history_room['id']}/attachments",
            data=body, method="POST",
            headers={"X-Studio-Token": TOKEN, "Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        with urllib.request.urlopen(req, timeout=30) as response:
            attachment = json.loads(response.read().decode("utf-8"))
        api(port, f"/api/rooms/{history_room['id']}/messages", method="POST", payload={"content": "image attachment message", "recipient_id": "agt_karen", "attachment_ids": [attachment["id"]], "dispatch": False})

        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=["--no-sandbox"])
            context = browser.new_context(viewport={"width": 1440, "height": 920}, accept_downloads=True)
            context.add_init_script("try{window.localStorage.setItem('nf.studio.lang','fa')}catch(e){}")
            page = context.new_page()
            page.on("console", lambda msg: errors.append(f"console.{msg.type}: {msg.text[:300]}") if msg.type == "error" else None)
            page.on("pageerror", lambda exc: errors.append(f"pageerror: {str(exc)[:300]}"))
            page.on("request", lambda req: message_requests.append(req.url) if req.method == "GET" and "/messages?" in req.url else None)
            base = f"http://127.0.0.1:{port}/?token={TOKEN}"
            page.goto(base, wait_until="domcontentloaded")
            page.locator(".ws-welcome h1").wait_for(timeout=30000)
            page.locator(".ws-tree", has_text="Upgrade Demo").wait_for(timeout=20000)
            page.locator(".ws-room-row", has_text="History Room").wait_for(timeout=20000)

            tabs = page.locator(".ws-side-tabs button")
            checks["sidebar_agents_projects_tabs"] = tabs.count() == 2 and tabs.nth(1).get_attribute("aria-selected") == "true" and tabs.nth(0).get_attribute("aria-selected") == "false"
            checks["project_tree_visible"] = page.locator(".ws-room-row", has_text="History Room").count() == 1 and page.locator(".ws-room-row", has_text="Delete Me").count() == 1
            shot(page, "upgrade-01-sidebar-projects.png")

            search = page.locator(".ws-side-search input")
            search.fill("History")
            page.wait_for_function("() => { const t = document.querySelector('.ws-tree')?.innerText || ''; return t.includes('History Room') && !t.includes('Delete Me'); }", timeout=10000)
            checks["sidebar_search_filters_projects_rooms"] = True
            search.fill("")
            page.wait_for_function("() => (document.querySelector('.ws-tree')?.innerText || '').includes('Delete Me')", timeout=10000)

            page.locator(".ws-room-row", has_text="History Room").click()
            page.locator(".ws-chat-title", has_text="History Room").wait_for(timeout=25000)
            page.locator(".nf-msg-row.user", has_text="old-message-44").wait_for(timeout=30000)
            # Initial page uses limit=30; older messages are fetched with a `before` cursor
            # either via the explicit button or the scroll-to-top trigger.
            page.wait_for_function("() => { const t = document.querySelector('.nf-chatstream')?.innerText || ''; const b = document.querySelector('.nf-history-load-btn'); return t.includes('old-message-00') || (b && !b.disabled); }", timeout=20000)
            if page.locator(".nf-msg-row.user", has_text="old-message-00").count() == 0:
                page.locator(".nf-history-load-btn").click()
            page.locator(".nf-msg-row.user", has_text="old-message-00").wait_for(timeout=20000)
            checks["lazy_history_first_page_uses_limit_30"] = any("limit=30" in url for url in message_requests) and not any("limit=300" in url for url in message_requests)
            checks["lazy_history_loads_older_messages_with_before_cursor"] = any("before=" in url for url in message_requests) and page.locator(".nf-history-load-btn").count() == 0

            page.locator(".nf-chatstream").evaluate("(el) => { el.scrollTop = el.scrollHeight; }")
            page.wait_for_timeout(400)
            image_button = page.locator(".nf-attachment-image .nf-attachment-media-btn").last
            image_button.wait_for(timeout=15000)
            image_button.click()
            preview = page.locator(".nf-att-preview-panel")
            preview.wait_for(timeout=20000)
            page.locator(".nf-att-preview-image").wait_for(timeout=20000)
            page.locator(".nf-att-preview-image-btn").click()
            page.wait_for_function("() => document.querySelector('.nf-att-preview-image-btn')?.classList.contains('zoomed')", timeout=5000)
            checks["image_preview_zooms"] = True
            with page.expect_download() as download_info:
                preview.locator(".nf-att-preview-head .btn-accent").click()
            download = download_info.value
            checks["attachment_downloads_with_real_filename"] = download.suggested_filename == "preview.png"
            preview.get_by_role("button", name="بستن پیش‌نمایش").click()
            preview.wait_for(state="detached", timeout=10000)
            shot(page, "upgrade-02-history-image.png")

            textarea = page.locator(".ws-composer-wrap textarea[aria-label='Message']")
            textarea.fill("hello")
            textarea.type("!")
            page.locator(".ws-composer-wrap button[aria-label='Undo typing (Ctrl+Z)']").click()
            undo_ok = textarea.input_value() == "hello"
            page.locator(".ws-composer-wrap button[aria-label='Redo typing (Ctrl+Y)']").click()
            redo_ok = textarea.input_value() == "hello!"
            checks["composer_undo_redo_buttons"] = undo_ok and redo_ok
            textarea.fill("")
            textarea.fill("@Hel")
            page.locator(".nf-mention-menu .nf-mention-item", has_text="Helper").wait_for(timeout=10000)
            page.keyboard.press("Enter")
            checks["mention_autocomplete_inserts_agent"] = textarea.input_value().startswith("@Helper ")
            textarea.fill("")
            page.evaluate("""() => {
              const b64 = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p9sAAAAASUVORK5CYII=';
              const bytes = Uint8Array.from(atob(b64), (ch) => ch.charCodeAt(0));
              const dt = new DataTransfer();
              dt.items.add(new File([bytes], 'image.png', { type: 'image/png' }));
              const ta = document.querySelector('.ws-composer-wrap textarea[aria-label="Message"]');
              ta.focus();
              const ev = new Event('paste', { bubbles: true, cancelable: true });
              Object.defineProperty(ev, 'clipboardData', { value: dt });
              ta.dispatchEvent(ev);
            }""")
            page.locator(".nf-pending-attachment", has_text="pasted-image-").wait_for(timeout=20000)
            checks["composer_paste_image_uploads_attachment"] = True
            page.locator(".nf-pending-attachment button[aria-label^='Remove pasted-image-']").first.click()
            page.wait_for_function("() => !document.querySelector('.nf-pending-attachment')", timeout=10000)
            shot(page, "upgrade-03-composer.png")

            # Command palette navigation + Agents page checks.
            page.keyboard.press("Control+k")
            page.locator(".nf-palette").wait_for(timeout=10000)
            palette_input = page.locator(".nf-palette input")
            palette_input.fill("Agents")
            page.wait_for_function("() => Array.from(document.querySelectorAll('.nf-palette-item')).some((el) => (el.innerText || '').includes('Agents'))", timeout=10000)
            checks["command_palette_opens_with_ctrl_k"] = True
            palette_input.press("Enter")
            page.locator(".nf-agents-page").wait_for(timeout=20000)
            page.locator(".nf-agent-card", has_text="Helper").wait_for(timeout=20000)
            checks["command_palette_navigates_to_agents"] = True

            page.locator(".nf-agents-hero .btn-accent").click()
            modal = page.locator(".modal-panel")
            modal.wait_for(timeout=15000)
            parent_options = modal.locator("select").filter(has_text="Karen (Super Agent)")
            checks["agent_modal_has_subagent_parent_selector"] = parent_options.count() >= 1
            consultant_box = modal.locator(".nf-consultant-box")
            consultant_box.locator("input[type=checkbox]").check()
            page.wait_for_function("() => Boolean(document.querySelector('.nf-consultant-box input[type=number]'))", timeout=10000)
            max_input = consultant_box.locator("input[type=number]")
            checks["consultant_max_tokens_ui_is_10000"] = max_input.get_attribute("max") == "10000" and max_input.input_value() == "220"
            shot(page, "upgrade-04-agent-modal.png")
            modal.locator(".modal-foot .btn").filter(has_text="انصراف").click()
            modal.wait_for(state="detached", timeout=10000)

            # Workspace Agents tab with personal agent chat pages + recent chats.
            page.locator('.nf-rail button[aria-label^="Workspace"]').click()
            page.locator(".ws-welcome h1").wait_for(timeout=20000)
            page.locator(".ws-side-tabs button").nth(0).click()
            page.locator(".ws-agent-cards").wait_for(timeout=10000)
            page.locator(".ws-recent-list").wait_for(timeout=15000)
            page.locator(".ws-agent-card", has_text="Helper").wait_for(timeout=10000)
            checks["agents_tab_lists_agents_and_recent_chats"] = page.locator(".ws-agent-card", has_text="Karen").count() == 1 and page.locator(".ws-agent-card", has_text="Helper").count() == 1 and page.locator(".ws-recent-list").count() == 1
            page.locator(".ws-agent-card", has_text="Helper").click()
            page.locator(".ws-chat-title", has_text="Direct: Helper").wait_for(timeout=25000)
            checks["personal_agent_chat_page_opens"] = page.locator(".ws-agent-card.active", has_text="Helper").count() == 1
            shot(page, "upgrade-05-agents-tab.png")

            # Hierarchical file tree + preview in inspector Files tab.
            page.locator(".ws-inspector-tabs button", has_text="Files").click()
            tree = page.locator(".ws-file-tree-panel .nf-file-tree")
            tree.wait_for(timeout=20000)
            page.locator(".nf-tree-row.folder", has_text="src").wait_for(timeout=10000)
            page.locator(".nf-tree-row.folder", has_text="nested").click()
            app_row = page.locator(".nf-tree-row.file", has_text="app.py")
            app_row.wait_for(timeout=10000)
            checks["files_tree_nested_folders_expand"] = page.locator(".nf-tree-row.folder", has_text="src").count() == 1 and page.locator(".nf-tree-row.folder", has_text="nested").count() == 1
            app_row.click()
            file_modal = page.locator(".modal-panel", has_text="app.py")
            file_modal.wait_for(timeout=15000)
            file_modal.locator(".nf-file-preview").wait_for(timeout=10000)
            checks["files_tree_opens_file_preview"] = "upgrade-tree-ok" in file_modal.locator(".nf-file-preview").inner_text()
            shot(page, "upgrade-06-files-tree.png")
            file_modal.get_by_role("button", name="Close dialog").click()
            file_modal.wait_for(state="detached", timeout=10000)

            # Delete a chat room from the Projects tab sidebar.
            page.locator(".ws-side-tabs button").nth(1).click()
            room_line = page.locator(".ws-room-line", has_text="Delete Me")
            room_line.wait_for(timeout=10000)
            room_line.locator(".ws-room-delete").click()
            delete_modal = page.locator(".modal-panel")
            delete_modal.wait_for(timeout=10000)
            checks["room_delete_opens_confirmation"] = "Delete Me" in delete_modal.inner_text()
            delete_modal.locator(".modal-foot .btn-danger").click()
            delete_modal.wait_for(state="detached", timeout=20000)
            page.wait_for_function("() => !(document.querySelector('.ws-tree')?.innerText || '').includes('Delete Me')", timeout=15000)
            checks["room_delete_removes_room_from_ui_and_api"] = api_status(port, f"/api/rooms/{delete_room['id']}") == 404
            shot(page, "upgrade-07-room-deleted.png")

            checks["no_console_or_page_errors"] = len(errors) == 0
            context.close()
            browser.close()
    except Exception as exc:
        errors.append(f"{type(exc).__name__}: {exc}")
    finally:
        kill_tree(proc) if proc is not None else None
        if proc is not None:
            try:
                proc.wait(timeout=8)
            except Exception:
                pass
        if log is not None:
            try:
                log.close()
            except Exception:
                pass
        for path in (data_dir, project_dir, ROOT / "build" / "runtime-tmp"):
            shutil.rmtree(path, ignore_errors=True)
    report = {
        "ok": bool(checks) and all(checks.values()) and not errors,
        "checks": checks,
        "passed": sum(1 for value in checks.values() if value),
        "total": len(checks),
        "errors": errors,
        "screenshots": screenshots,
    }
    EVIDENCE.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"ok": report["ok"], "passed": report["passed"], "total": report["total"], "failed": [k for k, v in checks.items() if not v], "errors": errors[:6], "screenshots": len(screenshots)}, indent=2, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
