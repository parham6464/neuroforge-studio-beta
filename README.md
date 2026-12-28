# NeuroForge Studio Beta

**A local-first, AI-first multi-agent engineering workspace for Windows, powered by the NeuroForge v2 Markdown-map engine.**

NeuroForge Studio Beta is a separate, installable Beta of the Studio desktop workspace. It combines an Electron host, a local FastAPI/SQLite backend and a React/TypeScript UI with the NeuroForge v2 engine packaged as a frozen runtime. All data stays on your machine unless you connect an external model provider or service.

![NeuroForge Studio Beta workspace with room-scoped mention menu](docs/screenshots/v12-room-mentions.png)

## Highlights

- **Karen, the Super Agent**: a built-in user-facing chief of staff that can plan a turn, run app actions, work on the project with tools, or delegate to a team when you explicitly ask.
- **Project rooms with real room rosters**: each room has its own agents. The right-hand **Active Agents** panel, the Agents tab count and the room's **@ mention** menu follow the selected room. "Work with all your agents" in a project room means the agents already in that room; it never pulls the global roster in or changes room membership.
- **Explicit team delegation**: ordinary messages go to the room lead (Karen by default) or the agent you mention. Karen only fans out when the current message explicitly asks for a team or several agents; single @mentions and personal chats stay run-scoped and never rewrite durable room membership.
- **Edit Room**: rename a room, change its kind/category and add or remove agents from a modal that updates the sidebar, chat header and inspector immediately.
- **Goal Mode, explicit only**: start a persistent goal from the Goal Mode button or a message that clearly asks for it. Finished goals never alter how later chat messages are routed.
- **Real usage accounting**: per-room and total token and cache numbers come from measured provider responses. Usage views never invent cache hits.
- **Run completion alerts**: when a real run finishes, Studio shows an in-app toast, plays a short chime and sends a Windows desktop notification (with the system notification sound); failed runs get a distinct alert. Clicking the notification focuses the app.
- **Built-in NeuroForge v2 engine**: every model-backed turn gets fresh planning, analysis and security advice from the bundled runtime. The runtime also exposes NeuroForge's CLI, MCP server and verification gates.
- **Engineering surface**: Workspace, Karen HUD, Operations, Causal Graph, Code Environment (editor, terminal, run/debug), GitFlow, Agents, Universal AI Hub, Integrations, Env Vault, Reference Learning, Scheduled Jobs, Studio Browser and a Mobile Companion PWA.
- **Local secrets**: API keys, connector secrets and mobile pairing secrets live in Windows Credential Manager; the backend listens only on `127.0.0.1` and protects `/api/*` with a per-session token.
- **Voice, attachments and references**: local speech recognition/neural text-to-speech, file and image attachments, and offline indexing of folders or documents for reference learning.

## Install

Build the Windows installer from source (see [Build from source](#build-from-source)); the output is:

```text
release\NeuroForge-Studio-Beta-Setup-2.0.0-beta.1.exe
```

Run the installer on Windows 10/11 x64. It is a per-user install, so no administrator rights are required. The installer is currently **not code-signed**; Windows SmartScreen may show an "Unknown publisher" prompt. Choose **More info → Run anyway** after verifying the file hash.

The Beta uses its own data folder (`%APPDATA%\NeuroForgeStudioBeta\data`), app ID and credential namespace, so it can be installed beside stable Studio without touching its data.

## Build from source

Prerequisites: Windows 10/11 x64, Python 3.11+ (3.13 recommended), Node.js 22+, npm, Git and PowerShell. Building from source needs the NeuroForge v2 source checkout; it is not vendored in this repository.

```powershell
# 1. Clone both repositories next to each other (or set NEUROFORGE_SOURCE)
git clone https://github.com/parham6464/neuroforge-studio-beta.git
git clone https://github.com/parham6464/neuroforge-v2.git

cd neuroforge-studio-beta
$env:NEUROFORGE_SOURCE = (Resolve-Path ..\neuroforge-v2).Path

# 2. Python environment and dependencies
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
.\.venv\Scripts\python.exe -m pip install $env:NEUROFORGE_SOURCE

# 3. Frontend and mobile PWA builds
npm --prefix desktop\frontend install
npm --prefix desktop\mobile install
npm run build:frontend

# 4. Frozen runtime and installer
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build_runtime.ps1
npx electron-builder --win nsis --x64 --publish never
```

`scripts\build_runtime.ps1` accepts `-NeuroForgeSource <path>` or the `NEUROFORGE_SOURCE` environment variable and falls back to a sibling `..\NeuroForge-v2` checkout. If the Whisper model files are not already staged in `runtime\models`, the script reuses a local Hugging Face cache when present or downloads the public models from Hugging Face.

### Run in development

```powershell
# Backend serving the built UI
$env:PYTHONPATH = 'backend'
.\.venv\Scripts\python.exe -m studio_backend serve --port 8765 --token dev-token `
  --data-dir .\local-data --static-dir .\desktop\frontend\dist `
  --neuroforge-source $env:NEUROFORGE_SOURCE
# open http://127.0.0.1:8765/?token=dev-token

# Electron host (uses runtime-dist when built, otherwise the source backend)
npm run start:electron
```

## Verification

```powershell
# Backend tests, lint and frontend/mobile production builds
.\.venv\Scripts\python.exe -m pytest backend\tests -q
.\.venv\Scripts\python.exe -m ruff check backend scripts packaging

# Browser verification (Playwright Chromium in the Python you run these with)
python -X utf8 scripts\ui_verify_room_mentions.py   # room-scoped @ mention menu
python -X utf8 scripts\ui_verify_room_agents.py     # room-scoped Active Agents inspector
python -X utf8 scripts\ui_verify_room_edit.py       # Edit Room modal and persistence
python -X utf8 scripts\ui_verify_run_alerts.py      # completion notification, toast and chime
python -X utf8 scripts\ui_verify_scroll.py          # chat scroll position when loading older messages
```

The UI scripts start an isolated temporary backend and data folder; they never touch your real Studio data. They write their local reports under `docs/evidence/` and screenshots under `docs/screenshots/`, which are kept out of the public repository.

## Architecture

```text
Electron host (window, webview browser, folder picker, sidecar lifecycle, Windows notifications)
        │ loopback HTTP + WebSocket with per-session token (+ encrypted mobile relay)
        ▼
neuroforge-studio-runtime.exe (PyInstaller onedir)
  ├─ FastAPI + Uvicorn + SQLite + EventBus + PluginRegistry + Windows Credential Vault
  ├─ Studio services: projects, rooms, runs, tasks, agents, workflows, timeline, changes,
  │  approvals, benchmarks, memory, voice, references, infinity, connectors, mobile relay
  ├─ Karen super-agent tools + OpenAI-compatible/Ollama + OpenCode/Claude/Codex adapters
  └─ Bundled NeuroForge v2 package (CLI + MCP server + deterministic gates)
        │
        ├─ local project folders (writes through tools and approval policy)
        └─ optional external providers (audited; keys stay in the OS vault)
```

### Repository layout

```text
desktop/electron/      Electron main + preload + webview browser/capture + smoke mode
desktop/frontend/      React 19 + TypeScript + Vite UI
desktop/mobile/        Companion PWA source (Vite + mqtt.js)
backend/studio_backend FastAPI app, store, bridge, adapters, vault, voice, remote, references
backend/tests/         pytest suite (backend, routing, room membership, usage, safety)
adapters/              MCP/API templates for OpenCode, Claude Code, Codex and API clients
runtime/               runtime.lock.json only (engine source is not copied here)
packaging/             PyInstaller spec and app icons
scripts/               build_runtime.ps1, verify.ps1, browser verification scripts
docs/                  architecture, design and adaptation notes
licenses/              bundled third-party license texts
```

More background: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · [docs/DESIGN.md](docs/DESIGN.md) · [docs/DEEPSEEK_HARNESS_ADAPTATION.md](docs/DEEPSEEK_HARNESS_ADAPTATION.md) · [runtime/runtime.lock.json](runtime/runtime.lock.json) · [CHANGELOG.md](CHANGELOG.md).

## Security and honest limits

- The backend binds `127.0.0.1` only. Electron uses context isolation, disables Node integration in the renderer and restricts the embedded browser webview.
- Secrets are stored in Windows Credential Manager, not in SQLite, logs or API responses.
- Paths for agent file writes and terminal commands are contained or require explicit approval; terminal commands need an approval card.
- The installer is unsigned and external provider behavior can change; paid APIs, real connector accounts and physical audio hardware are not exercised by the offline test suite.
- Model and service vendors may change their APIs; Studio reports availability and failures honestly instead of fabricating replies.

## Contributing and security reports

See [CONTRIBUTING.md](CONTRIBUTING.md) for development and pull-request guidelines and [SECURITY.md](SECURITY.md) for how to report a vulnerability privately.

## License and notices

Studio code is MIT (`LICENSE`). Bundled NeuroForge is MIT (`licenses/NEUROFORGE_LICENSE.txt`). Third-party notices, including the MIT anti-slop rulebook, are in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
