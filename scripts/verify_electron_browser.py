r"""Live Electron verification of the embedded Studio Browser.

Launches the real Electron host with ``--verify-browser=<report>`` (an
automation hook in ``desktop/electron/main.js``), an isolated APPDATA and a
local fixture HTTP server. The Electron main process drives the production UI:

1. opens the Studio Browser page and confirms ``Embedded Chromium ready``;
2. types the fixture URL into the address bar and submits it;
3. waits for the real ``<webview>`` to load the page and asks the webview DOM
   for its title/heading (cross-checked against page-title-updated UI state);
4. clicks **Save screenshot**, which uses the preload IPC
   ``studio:browser-capture`` -> main process ``capturePage()`` -> Studio API
   ``/api/browser/screenshots`` to store a PNG on disk;
5. verifies the stored PNG from the main process and writes JSON evidence.
"""

from __future__ import annotations

import http.server
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "evidence" / "electron-browser-verification.json"
SCREENSHOTS = ROOT / "docs" / "screenshots"
REPORT_TMP = ROOT / "build" / "electron-browser-report.json"
LOG_PATH = ROOT / "build" / "electron-browser.log"
HOST_SHOT = ROOT / "build" / "electron-browser-host.png"
FIXTURE_HTML = """<!doctype html><html><head><meta charset="utf-8"><title>NF Browser Fixture</title>
<style>body{margin:0;height:100vh;display:grid;place-items:center;background:linear-gradient(135deg,#0e7490,#1d4ed8);color:#fff;font-family:Segoe UI,sans-serif}
main{text-align:center}h1{font-size:34px;margin:0 0 8px}p{opacity:.85}a{color:#fff;font-weight:700}</style></head>
<body><main><h1>NeuroForge Browser Fixture</h1><p>Loaded inside the real Electron webview.</p><p><a id="next" href="/browser-fixture-2.html">Open second fixture page</a></p></main></body></html>"""
FIXTURE_HTML_2 = """<!doctype html><html><head><meta charset="utf-8"><title>NF Browser Fixture 2</title>
<style>body{margin:0;height:100vh;display:grid;place-items:center;background:linear-gradient(135deg,#7c3aed,#0e7490);color:#fff;font-family:Segoe UI,sans-serif}
main{text-align:center}h1{font-size:34px;margin:0 0 8px}p{opacity:.85}</style></head>
<body><main><h1>NeuroForge Browser Fixture 2</h1><p>Second page for Back/Forward history verification.</p></main></body></html>"""


class FixtureHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        page = FIXTURE_HTML_2 if self.path.startswith("/browser-fixture-2.html") else FIXTURE_HTML
        body = page.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args) -> None:
        return


def kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is None and os.name == "nt":
        subprocess.run(["taskkill", "/pid", str(proc.pid), "/T", "/F"], capture_output=True, timeout=15)


def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    SCREENSHOTS.mkdir(parents=True, exist_ok=True)
    REPORT_TMP.parent.mkdir(parents=True, exist_ok=True)
    if REPORT_TMP.exists():
        REPORT_TMP.unlink()
    installed = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "NeuroForge Studio Beta" / "NeuroForge Studio Beta.exe"
    unpacked = ROOT / "release" / "win-unpacked" / "NeuroForge Studio Beta.exe"
    dev_electron = ROOT / "node_modules" / "electron" / "dist" / "electron.exe"
    if os.environ.get("STUDIO_ELECTRON_EXE"):
        exe = Path(os.environ["STUDIO_ELECTRON_EXE"])
        prefix: list[str] = []
        kind = "custom"
    elif os.environ.get("STUDIO_USE_INSTALLED") and installed.is_file():
        exe = installed
        prefix = []
        kind = "installed"
    elif unpacked.is_file():
        exe = unpacked
        prefix = []
        kind = "win-unpacked"
    else:
        exe = dev_electron
        prefix = [str(ROOT)]
        kind = "dev-electron"
    report: dict = {"ok": False, "backend": kind, "errors": [], "checks": {}}
    if not exe.is_file():
        report["errors"].append(f"Electron executable not found: {exe}")
        OUT.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 1
    appdata = Path(tempfile.mkdtemp(prefix="nf-electron-browser-appdata-"))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    fixture_url = f"http://127.0.0.1:{server.server_address[1]}/browser-fixture.html"
    user_data = appdata / "user-data"
    user_data.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["APPDATA"] = str(appdata)
    runtime_tmp = ROOT / "build" / "runtime-tmp"
    runtime_tmp.mkdir(parents=True, exist_ok=True)
    env["STUDIO_RUNTIME_TEMP"] = str(runtime_tmp)
    env["STUDIO_USER_DATA_DIR"] = str(user_data)
    env["STUDIO_REMOTE_DISABLE"] = "1"
    env["STUDIO_VOICE_AUTO_DOWNLOAD"] = "0"
    env["STUDIO_VERIFY_BROWSER_URL"] = fixture_url
    env["STUDIO_VERIFY_BROWSER_SHOT"] = str(HOST_SHOT)
    # APPDATA is redirected for the child, so resolve shared speech models from USERPROFILE.
    shared_models = Path(os.environ.get("USERPROFILE", "")) / "AppData" / "Roaming" / "NeuroForgeStudioBeta" / "data" / "voice-models"
    if shared_models.is_dir():
        env["STUDIO_VOSK_MODELS_DIR"] = str(shared_models)
    env.pop("STUDIO_DEV_URL", None)
    log = open(LOG_PATH, "wb")
    proc: subprocess.Popen | None = None
    try:
        command = [str(exe), *prefix, f"--verify-browser={REPORT_TMP}"]
        proc = subprocess.Popen(command, cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT)
        deadline = time.time() + 120
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            if REPORT_TMP.is_file():
                time.sleep(0.4)
                break
            time.sleep(0.3)
        if proc.poll() is None:
            kill_tree(proc)
        try:
            proc.wait(timeout=10)
        except Exception:
            pass
        if REPORT_TMP.is_file():
            electron_report = json.loads(REPORT_TMP.read_text(encoding="utf-8"))
            report.update({key: value for key, value in electron_report.items() if key != "backend"})
            report["backend"] = kind
            report["exit_code"] = proc.returncode
            report["fixture_url"] = fixture_url
            data_dir_text = str((report.get("runtime") or {}).get("data_dir") or "")
            try:
                isolated = bool(data_dir_text) and Path(data_dir_text).resolve().is_relative_to(user_data.resolve())
            except Exception:
                isolated = False
            report["checks"]["verification_used_isolated_user_data"] = isolated
            report["appdata_isolated"] = isolated
            if not isolated:
                report["errors"].append(f"Electron verification did not use the isolated profile: data_dir={data_dir_text!r}")
            if HOST_SHOT.is_file() and HOST_SHOT.stat().st_size > 5000:
                shutil.copyfile(HOST_SHOT, SCREENSHOTS / "v2-16-electron-browser.png")
                report["host_screenshot"] = "docs/screenshots/v2-16-electron-browser.png"
            # The verification run must not keep a backend/runtime process alive.
            report["ok"] = bool(report.get("ok")) and bool(report.get("checks")) and all(report["checks"].values()) and not report.get("errors")
        else:
            report["errors"].append("Electron did not write a browser verification report.")
            try:
                report["log_tail"] = LOG_PATH.read_text(encoding="utf-8", errors="replace")[-1500:]
            except Exception:
                pass
    except Exception as exc:
        report["errors"].append(f"{type(exc).__name__}: {exc}")
    finally:
        if proc is not None:
            kill_tree(proc)
        server.shutdown()
        server.server_close()
        try:
            log.close()
        except Exception:
            pass
        shutil.rmtree(appdata, ignore_errors=True)
        shutil.rmtree(ROOT / "build" / "runtime-tmp", ignore_errors=True)
    OUT.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
