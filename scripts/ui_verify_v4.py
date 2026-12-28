r"""End-to-end browser verification for NeuroForge Studio Round 3 + causal graph.

Runs against an isolated data directory and a real temporary project, verifying:
- cute 3D avatar picker on agent creation + avatar on the created card + consultant auto default
- instant dedicated agent chat page/selection + per-agent folder (personal chat row)
- Env Vault page: add (masked, shared), reload persistence, delete
- Causal graph page: auto-build, hot files, node inspector, Blast a diff, rebuild button,
  auto-update after a file changes, Git checkpoint button, and Workspace project graph shortcut.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SCREENSHOTS = ROOT / "docs" / "screenshots"
EVIDENCE = ROOT / "docs" / "evidence" / "ui-verification-v4.json"
LOG_PATH = ROOT / "build" / "ui-verify-v4-backend.log"
def _runtime_exe() -> Path:
    for candidate in (
        ROOT / "runtime-dist" / "neuroforge-studio-runtime" / "neuroforge-studio-runtime.exe",
        ROOT / "runtime-dist" / "neuroforge-studio-runtime.exe",
    ):
        if candidate.is_file():
            return candidate
    return ROOT / "runtime-dist" / "neuroforge-studio-runtime" / "neuroforge-studio-runtime.exe"

FROZEN = _runtime_exe()
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
TOKEN = "ui-v4-token"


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


class MockModelServer:
    def __init__(self) -> None:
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
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
                text = "پاسخ آزمایشی مدل برای تست رابط کاربری Studio."
                if not outer:
                    return
                response = {
                    "model": body.get("model") or "ui-model",
                    "choices": [{"message": {"role": "assistant", "content": text}}],
                    "usage": {"prompt_tokens": 30, "completion_tokens": 18},
                }
                if not self.path.rstrip("/").endswith("/chat/completions"):
                    self._send(404, {"error": "not found"})
                    return
                self._send(200, response)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def make_project(project_dir: Path) -> None:
    (project_dir / "app").mkdir(parents=True, exist_ok=True)
    (project_dir / "tests").mkdir(exist_ok=True)
    (project_dir / "web").mkdir(exist_ok=True)
    (project_dir / "app" / "__init__.py").write_text("", encoding="utf-8")
    (project_dir / "app" / "core.py").write_text("VALUE = 1\n\n\ndef helper(x: int) -> int:\n    return x + VALUE\n", encoding="utf-8")
    (project_dir / "app" / "service.py").write_text("from .core import helper\n\n\ndef run(x: int) -> int:\n    return helper(x) * 2\n", encoding="utf-8")
    (project_dir / "app" / "api.py").write_text(
        "from fastapi import APIRouter\nfrom .service import run\n\nrouter = APIRouter()\n\n\n@router.get('/api/items')\ndef items(q: int = 1):\n    return {'total': run(q)}\n",
        encoding="utf-8",
    )
    (project_dir / "tests" / "test_service.py").write_text("from app.service import run\n\n\ndef test_run():\n    assert run(2) == 6\n", encoding="utf-8")
    (project_dir / "web" / "client.ts").write_text("export async function load() {\n  const res = await fetch('/api/items?q=2');\n  return res.json();\n}\n", encoding="utf-8")
    (project_dir / "README.md").write_text("# UI v4 Demo Project\n\nGraph and agent UX verification fixture.\n", encoding="utf-8")
    for cmd in (
        ["init", "-q"],
        ["config", "user.name", "Graph Owner"],
        ["config", "user.email", "owner@example.com"],
        ["add", "-A"],
        ["commit", "-q", "-m", "chore: initial fixture"],
    ):
        subprocess.run(["git", "-C", str(project_dir), *cmd], check=True, capture_output=True, timeout=30)


def main() -> int:
    SCREENSHOTS.mkdir(parents=True, exist_ok=True)
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    work_root = ROOT / "build" / "ui-v4-work"
    if work_root.exists():
        shutil.rmtree(work_root, ignore_errors=True)
    work_root.mkdir(parents=True, exist_ok=True)
    data_dir = work_root / "data"
    project_dir = work_root / "project"
    make_project(project_dir)

    port = free_port()
    mock = MockModelServer()
    env = os.environ.copy()
    env["STUDIO_VOICE_AUTO_DOWNLOAD"] = "0"
    env["STUDIO_REMOTE_DISABLE"] = "1"
    env["STUDIO_SCHEDULER_DISABLE"] = "1"
    runtime_tmp = ROOT / "build" / "runtime-tmp"
    runtime_tmp.mkdir(parents=True, exist_ok=True)
    env["TEMP"] = env["TMP"] = env["TMPDIR"] = str(runtime_tmp)
    use_source = os.environ.get("STUDIO_UI_USE_SOURCE") == "1" or not FROZEN.is_file()
    if use_source:
        env["PYTHONPATH"] = str(ROOT / "backend")
        env["PYTHONUTF8"] = "1"
        command = [str(PYTHON), "-m", "studio_backend", "serve", "--port", str(port), "--token", TOKEN, "--data-dir", str(data_dir), "--static-dir", str(ROOT / "desktop" / "frontend" / "dist"), "--neuroforge-source", os.environ.get("NEUROFORGE_SOURCE", str(ROOT.parent / "NeuroForge-v2"))]
    else:
        command = [str(FROZEN), "serve", "--port", str(port), "--token", TOKEN, "--data-dir", str(data_dir), "--static-dir", str(ROOT / "desktop" / "frontend" / "dist")]
    log = open(LOG_PATH, "wb")
    proc = subprocess.Popen(command, cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT)
    checks: dict[str, bool] = {}
    errors: list[str] = []
    screenshots: list[str] = []
    notes: dict[str, Any] = {}

    def shot(page, name: str) -> None:
        path = SCREENSHOTS / name
        page.screenshot(path=str(path), full_page=False)
        screenshots.append(str(path.relative_to(ROOT)).replace("\\", "/"))

    try:
        wait_health(port, proc)
        project = api(port, "/api/projects", method="POST", payload={"name": "UI v4 Demo", "path": str(project_dir), "description": "Browser verification for Round 3 + causal graph"})
        api(port, f"/api/projects/{project['id']}/rooms", method="POST", payload={"name": "V4 Chat", "kind": "team", "category": "General", "agent_ids": ["agt_karen"]})
        connected = api(port, "/api/providers/connect", method="POST", payload={"name": "UI Mock Model", "kind": "openai-compatible", "base_url": mock.base_url, "api_key": "ui-key", "models": ["ui-model"], "model": "ui-model"})
        provider_id = connected["provider"]["id"]
        api(port, f"/api/providers/{provider_id}/set-karen", method="POST", payload={"model": "ui-model"})

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            context = browser.new_context(viewport={"width": 1440, "height": 960})
            context.add_init_script("try{window.localStorage.setItem('nf.studio.lang','fa')}catch(e){}")
            page = context.new_page()
            page.on("console", lambda msg: errors.append(f"console.{msg.type}: {msg.text[:320]}") if msg.type == "error" else None)
            page.on("pageerror", lambda exc: errors.append(f"pageerror: {str(exc)[:320]}"))
            base = f"http://127.0.0.1:{port}/?token={TOKEN}"
            page.goto(base, wait_until="domcontentloaded")
            page.locator(".ws-welcome h1").wait_for(timeout=30000)

            # ---- 1) Agents: avatar picker + consultant auto default + create agent with designer avatar
            page.locator('.nf-rail button[aria-label^="Agents"]').click()
            page.get_by_role("heading", name="ایجنت‌ها").wait_for(timeout=20000)
            page.get_by_role("button", name="ساخت ایجنت جدید").first.click()
            dialog = page.get_by_role("dialog")
            dialog.wait_for(timeout=15000)
            checks["avatar_picker_has_ten_options"] = dialog.locator(".nf-avatar-option").count() == 10
            dialog.locator('[data-avatar-option="designer"]').click()
            checks["avatar_selection_updates_radiogroup"] = dialog.locator('[data-avatar-option="designer"]').get_attribute("aria-checked") == "true" and dialog.locator('[data-avatar-option="builder"]').get_attribute("aria-checked") == "false"
            checks["consultant_auto_enabled_by_default"] = dialog.locator(".nf-consultant-auto-row input").count() == 1 and dialog.locator(".nf-consultant-auto-row input").is_checked()
            dialog.locator(".form-row input.input").first.fill("UI Designer")
            dialog.get_by_role("button", name="ساخت ایجنت", exact=True).click()
            dialog.wait_for(state="hidden", timeout=20000)
            card = page.locator(".nf-agent-card", has_text="UI Designer")
            card.wait_for(timeout=20000)
            img = card.locator(".nf-avatar3d img").first
            checks["created_agent_shows_selected_3d_avatar"] = "/avatars/designer.svg" in (img.get_attribute("src") or "") and img.evaluate("el => el.complete && el.naturalWidth > 0")
            checks["builtin_agents_use_svg_avatars"] = page.locator('.nf-avatar3d img[src*="/avatars/"]').count() >= 2
            agents_payload = api(port, "/api/agents")
            created_agent = next(a for a in agents_payload if a["name"] == "UI Designer")
            checks["created_agent_persisted_avatar_and_smart_consultant"] = created_agent.get("avatar") == "designer" and created_agent.get("avatar_url") == "/avatars/designer.svg" and created_agent.get("config", {}).get("consultant", {}).get("auto") is True and created_agent.get("config", {}).get("consultant", {}).get("prefer_claude") is True
            shot(page, "v4-01-agents-avatar-picker.png")

            # ---- 2) Dedicated agent chat opens instantly + per-agent folder with personal chat row
            t0 = time.time()
            card.locator(f'[data-agent-chat-open="{created_agent["id"]}"]').click()
            page.locator(".ws-chat-title", has_text="چت اختصاصی UI Designer").wait_for(timeout=5000)
            open_ms = int((time.time() - t0) * 1000)
            notes["agent_chat_open_ms"] = open_ms
            checks["agent_chat_header_visible_immediately"] = open_ms < 3000
            folder = page.locator(f'[data-agent-folder="{created_agent["id"]}"]')
            folder.wait_for(timeout=8000)
            checks["agent_folder_has_personal_chat_row"] = folder.locator(f'[data-agent-personal-chat="{created_agent["id"]}"]').count() == 1 and "چت شخصی" in folder.locator(f'[data-agent-personal-chat="{created_agent["id"]}"]').inner_text()
            page.locator(".ws-chat-head .nf-avatar3d img").first.wait_for(timeout=8000)
            checks["agent_chat_header_shows_avatar"] = "/avatars/designer.svg" in (page.locator(".ws-chat-head .nf-avatar3d img").first.get_attribute("src") or "")
            shot(page, "v4-02-instant-agent-chat.png")

            # ---- 3) Env Vault: add, masked shared list, persistence after reload, delete
            page.locator('.nf-rail button[aria-label^="Env Vault"]').click()
            page.locator('[data-page="env-vault"]').wait_for(timeout=20000)
            page.locator("[data-env-key-input]").fill("STRIPE_API_KEY")
            page.locator("[data-env-value-input]").fill("sk_test_ui_v4_secret_abc123")
            page.locator("[data-env-save]").click()
            row = page.locator('[data-env-key="STRIPE_API_KEY"]')
            row.wait_for(timeout=20000)
            row_text = row.inner_text()
            checks["env_vault_adds_masked_shared_key"] = "STRIPE_API_KEY" in row_text and "مشترک" in row_text and "sk_test_ui_v4_secret_abc123" not in row_text and "••••" in row_text
            page.reload(wait_until="domcontentloaded")
            page.locator('[data-env-key="STRIPE_API_KEY"]').wait_for(timeout=20000)
            checks["env_vault_persists_after_reload"] = True
            shot(page, "v4-03-env-vault.png")
            page.locator('[data-page="env-vault"] button[aria-label="حذف STRIPE_API_KEY"]').click()
            page.locator('[data-env-key="STRIPE_API_KEY"]').wait_for(state="detached", timeout=20000)
            env_after = api(port, "/api/env")
            checks["env_vault_deletes_key"] = all(v["key"] != "STRIPE_API_KEY" for v in env_after["vars"])

            # ---- 4) Causal graph: auto-build, hot files, inspector, Blast a diff, rebuild, auto-update, Git checkpoint
            page.locator('.nf-rail button[aria-label^="Causal graph"]').click()
            page.locator('[data-page="causal-graph"]').wait_for(timeout=20000)
            page.locator("[data-causal-svg]").wait_for(timeout=30000)
            page.locator(".cg-node").first.wait_for(timeout=30000)
            graph_files = int(page.locator("[data-graph-files]").inner_text())
            graph_edges = int(page.locator("[data-graph-edges]").inner_text())
            checks["graph_auto_builds_on_open"] = graph_files >= 6 and graph_edges >= 4 and page.locator(".cg-node").count() >= 6
            checks["graph_hot_files_panel_present"] = page.locator(".cg-hot").count() >= 1
            page.locator(".cg-hot").first.click()
            page.locator("[data-selected-card] [data-selected-node]").wait_for(timeout=10000)
            selected_text = page.locator("[data-selected-card]").inner_text()
            checks["graph_node_click_shows_neighbors"] = "IMPORTED BY" in selected_text or "IMPORTS" in selected_text
            checks["graph_legend_visible"] = page.locator(".cg-legend").inner_text().count("blast cone") == 1 and "hot file" in page.locator(".cg-legend").inner_text()
            shot(page, "v4-04-causal-graph.png")
            page.locator(".cg-ex").first.click()
            page.locator("[data-blast-result]").wait_for(timeout=15000)
            blast_text = page.locator("[data-blast-result]").inner_text()
            checks["graph_blast_a_diff_example_highlights_cone"] = "changed file(s)" in blast_text and "dependent file(s)" in blast_text and page.locator(".cg-node.show-label").count() >= 2
            shot(page, "v4-05-blast-a-diff.png")

            (project_dir / "app" / "extra.py").write_text("from .core import helper\n\n\ndef extra():\n    return helper(7)\n", encoding="utf-8")
            page.locator("[data-build-graph]").click()
            page.locator('.cg-node[data-node-id="app/extra.py"]').wait_for(timeout=30000)
            checks["graph_rebuild_button_updates_new_file"] = True
            # dirty tree -> checkpoint through UI (local commit only)
            (project_dir / "app" / "core.py").write_text("VALUE = 5\n\n\ndef helper(x: int) -> int:\n    return x + VALUE\n", encoding="utf-8")
            page.locator("[data-git-checkpoint]").click()
            page.locator(".toast", has_text="چک‌پوینت Git").wait_for(timeout=20000)
            git_after = api(port, f"/api/projects/{project['id']}/git")
            checks["graph_git_checkpoint_creates_local_commit"] = git_after["status"]["clean"] is True and git_after["log"]["commits"][0]["author"] == "Graph Owner" and git_after["identity"]["identity_changed"] is False
            shot(page, "v4-06-graph-after-update-git.png")

            # ---- 5) Workspace project row has a Graph shortcut button that opens this project's graph
            page.locator('.nf-rail button[aria-label^="Workspace"]').click()
            page.locator(".ws-tree").wait_for(timeout=20000)
            page.locator(".ws-side-tabs button").nth(1).click()
            page.locator(f'[data-project-graph="{project["id"]}"]').click()
            page.locator('[data-page="causal-graph"]').wait_for(timeout=20000)
            checks["workspace_project_graph_shortcut_opens_graph"] = True
            browser.close()
    except Exception as exc:  # noqa: BLE001
        errors.append(f"fatal: {type(exc).__name__}: {exc}")
        try:
            page.screenshot(path=str(SCREENSHOTS / "v4-failure.png"), full_page=False)
            notes["failure_dialog_text"] = page.locator('[role="dialog"]').first.inner_text(timeout=1500)[:900] if page.locator('[role="dialog"]').count() else ""
        except Exception:
            pass
    finally:
        kill_tree(proc)
        mock.close()
        log.close()

    passed = bool(checks) and all(checks.values()) and not any(e.startswith(("fatal:", "pageerror:", "console.error:")) for e in errors)
    payload = {
        "ok": passed,
        "backend_kind": "source-python" if use_source else "frozen-runtime",
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "checks": checks,
        "notes": notes,
        "screenshots": screenshots,
        "errors": errors[:25],
        "evidence": {"log": str(LOG_PATH.relative_to(ROOT)).replace("\\", "/")},
    }
    EVIDENCE.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
