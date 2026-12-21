# NeuroForge Studio

**AI-First, NeuroForge-Assisted multi-agent engineering workspace for Windows.**

NeuroForge Studio packages the **entire, unmodified NeuroForge engine (0.4.1)**
as the backend of a desktop application. Users install one Windows program,
open a project folder, talk to built-in NeuroForge agents or connect their own
models/agents (OpenAI-compatible APIs, Ollama/local endpoints, OpenCode, Claude
Code, Codex), and share categorized rooms, tasks, workflows, timeline, change
intelligence, benchmarks, memory and voice conversations. No Python, Git,
repository checkout or dependency setup is required on the target machine.

> **The AI leads. NeuroForge assists. The user retains authority. Evidence
> determines confidence.** Studio preserves NeuroForge's `COGNITIVE_SOVEREIGNTY`
> and AI-First contract; it never rewrites NeuroForge's engineering logic.

![Command center](docs/screenshots/01-dashboard.png)

## What is included

| Area | What it does |
|---|---|
| **Bundled NeuroForge 0.4.1 engine** | The real Python engine is installed from the live `D:\neuroforge` source at build time and frozen into `neuroforge-studio-runtime.exe` (25.5 MB). The repository stores only a lock file and build pipeline, never a separate engine copy. |
| **Universal AI Hub** | Add/test providers with real connection checks and model discovery. Supports the built-in NeuroForge engine, OpenAI-compatible APIs, Ollama/local endpoints and honest detection of OpenCode / Claude Code / Codex CLIs. Generates MCP configs for those clients using the bundled runtime. |
| **OS credential vault** | Provider API keys are stored in Windows Credential Manager (DPAPI) via `advapi32`; never in SQLite, logs, prompts or API responses. The API exposes only `has_key`. |
| **Shared chat rooms + bus** | Project rooms categorized by team/area with Personal/Team/Task kinds, file-scoped context with SHA-256 staleness detection, messages carrying sender/recipient/kind/artifact, cross-agent review, session event log + projection, live WebSocket updates. |
| **Built-in NeuroForge roles** | `NeuroForge Core` (plan/impact/verify/assist), `NeuroForge Reviewer` (security/deps/verify) and `NeuroForge Scout` (analyze/architecture/benchmark) run real NeuroForge commands and report real evidence. Deterministic tool-using roles, not fake LLM personas. |
| **Agent Control Center** | Add agents from providers, see real status/usage, pause/resume/stop, direct messages; token usage is left blank when an engine does not report it. |
| **Subagent Explorer** | Parent/child tree with the explicit contract `subagent_visibility = full｜partial｜unavailable`. Engines that expose nothing show unavailable and no fabricated children; workflow runs create real visible child agents. |
| **Engineering Timeline** | Live event-sourced audit feed with project/type filters and inspectable event payloads. |
| **Change Intelligence** | Git working-tree changes + diff preview, real NeuroForge `impact --json` blast radius, file snapshots with SHA-256 + commit, two-step approval-gated restore with a safety snapshot first and project-root path containment. |
| **Shared Task Board** | Five-column Kanban with owners, priority and evidence. |
| **Visual Workflow Builder** | Sequential multi-agent workflows with visual steps, real execution, an Automations room, run history and a visible runner/child agent tree. |
| **Engineering Benchmark Lab** | Runs the real bundled NeuroForge AI-First deterministic benchmark on an isolated fixture, stores history and flags regressions between runs. |
| **Project Intelligence Vault** | Independent engineering memory (decisions, architecture, failures, notes) + portable `.nfproject` manifest export/import (optional full chat/timeline bundle). |
| **Voice Studio** | Persian/English voice or text conversation with any agent. Uses host Web Speech STT/TTS when available, supports voice selection, automatic spoken replies, stop-speaking, interim transcripts and optional server transcription through a configured OpenAI-compatible `/audio/transcriptions` provider. Text always works; availability is shown honestly. |
| **Privacy & Control Center** | Vault status, key locations, approval queue/history, outbound metadata audit log, redacted "what would be sent?" room preview, protected-operation policy. |
| **Plugin & tool registries** | Replaceable services/adapters/vault/tools inspired by DeepSeek Harness architecture (no source copied; MIT notice included). See [docs/DEEPSEEK_HARNESS_ADAPTATION.md](docs/DEEPSEEK_HARNESS_ADAPTATION.md). |

Screenshots (real Chromium captures from `scripts/ui_verify.py`):
[Shared chat](docs/screenshots/03-shared-chat.png) ·
[AI Hub](docs/screenshots/04-ai-hub.png) ·
[Workflow](docs/screenshots/06-workflow.png) ·
[Changes](docs/screenshots/08-changes.png) ·
[Privacy](docs/screenshots/09-privacy.png) ·
[Benchmarks](docs/screenshots/11-benchmarks.png) ·
[Voice](docs/screenshots/12-voice.png)

## Install and run

1. Run `release\NeuroForge-Studio-Setup-0.1.0.exe` (Windows 10/11 x64).
2. Choose an install folder (default per-user install, no admin required).
3. Launch **NeuroForge Studio** from the Start menu or desktop shortcut.
4. On **Projects**, click **Open project folder** and pick any local folder.
5. On **Shared chat**, create a room and choose agents. Send a message such as
   `Plan a safe fix for the calculation bug in calc.py.` — Core, Reviewer and
   Scout answer with real NeuroForge output.
6. To connect another model, open **Universal AI Hub**, add a provider, save
   its key in the OS vault, click **Test connection**, then **Add agent**.

The installer built in this environment is **not code-signed** (no certificate
was configured), so Windows SmartScreen may show an "Unknown publisher" prompt;
use "More info → Run anyway" for this local build. Release notes and exact
verification evidence: [docs/VERIFICATION.md](docs/VERIFICATION.md).

### Connect OpenCode / Claude Code / Codex

In **AI Hub**, the integration section generates the exact MCP config for the
installed runtime:

```text
<install dir>\resources\runtime\neuroforge-studio-runtime.exe mcp --project <PROJECT_PATH>
```

The unchanged 14 NeuroForge tools are served over stdio. The runtime also
intercepts `python -m neuroforge ...` spawned by NeuroForge's own MCP server, so
everything works from the single installed executable. Templates live in
[`adapters/`](adapters/README.md).

## Architecture at a glance

```text
Electron host (window, menu, folder picker, sidecar lifecycle)
        │ loopback HTTP + WebSocket with per-session token
        ▼
neuroforge-studio-runtime.exe (PyInstaller, 25.5 MB)
  ├─ FastAPI + Uvicorn + SQLite + EventBus + PluginRegistry + OS vault
  ├─ Studio services: projects/rooms/sessions/agents/tasks/workflows/
  │  timeline/change snapshots+approvals/benchmark/memory/privacy/voice
  ├─ Agent adapters: built-in NeuroForge roles, OpenAI-compatible/Ollama,
  │  configured OpenCode/Claude Code/Codex CLI commands (no shell)
  └─ Embedded unchanged NeuroForge 0.4.1 package + real CLI + 14-tool MCP
        │
        ├─ local project folders (read-only analysis; restore after approval)
        └─ opt-in external providers (network calls audited, keys in OS vault)
```

More: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) ·
[docs/DESIGN.md](docs/DESIGN.md) ·
[docs/DEEPSEEK_HARNESS_ADAPTATION.md](docs/DEEPSEEK_HARNESS_ADAPTATION.md) ·
[runtime/runtime.lock.json](runtime/runtime.lock.json).

### Stack decision

The pasted proposal suggested Tauri 2 + Rust. This machine has no Rust/MSVC
toolchain, so 0.1.0 uses **Electron 38 + React 19/TypeScript/Tailwind + Python
FastAPI/SQLite + PyInstaller sidecar + NSIS**, the same desktop-shell approach
the reviewed DeepSeek Harness desktop app uses. The backend/UI contract is
host-agnostic; a future Tauri host can replace only `desktop/electron` without
touching engine, backend or renderer.

## Repository layout

```text
desktop/electron/      Electron main + preload + smoke mode
desktop/frontend/      React 19 + TypeScript + Vite 6 + Tailwind 4 UI
backend/studio_backend FastAPI app, store, bridge, adapters, vault, plugins
backend/tests/         16 pytest tests (real NeuroForge + MCP + WS + vault)
adapters/              MCP/API templates for OpenCode/Claude/Codex/API/local
runtime/               runtime.lock.json only (no engine source copy)
packaging/             PyInstaller spec + app icons
scripts/               build_runtime, ui_verify, verify, make_icon
docs/                  architecture, design, harness adaptation, verification, screenshots
licenses/              bundled third-party license texts
```

## Development

Prerequisites for building only: Python 3.11+ (3.13 used), Node.js 22+, npm,
Git, and the NeuroForge checkout at `D:\neuroforge` (or `NEUROFORGE_SOURCE`).

```powershell
# 1. Backend dependencies + NeuroForge source install in a local venv (not copied)
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
.\.venv\Scripts\python.exe -m pip install D:\neuroforge

# 2. Frontend dependencies + production build
npm --prefix desktop\frontend install
npm --prefix desktop\frontend run build

# 3. Run backend serving the built UI (dev token shown in URL)
$env:PYTHONPATH='backend'
.\.venv\Scripts\python.exe -m studio_backend serve --port 8765 --token dev-token --data-dir .\local-data --static-dir .\desktop\frontend\dist --neuroforge-source D:\neuroforge
# open http://127.0.0.1:8765/?token=dev-token

# 4. Or run the Electron host (uses runtime-dist exe when present, else source backend)
npm install
npm run start:electron -- --smoke --smoke-output=build\electron-smoke.json

# 5. Build frozen runtime and NSIS installer
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build_runtime.ps1
$env:CSC_IDENTITY_AUTO_DISCOVERY='false'
npm run dist
```

## Verification

```powershell
# backend tests + ruff
.\.venv\Scripts\python.exe -m pytest backend/tests -q
.\.venv\Scripts\python.exe -m ruff check backend scripts packaging

# end-to-end UI in real Chromium against the frozen runtime
D:\neuroforge\.venv\Scripts\python.exe -X utf8 scripts\ui_verify.py

# installer silent install + installed --smoke check
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\verify.ps1
```

Latest evidence is recorded in [docs/VERIFICATION.md](docs/VERIFICATION.md) and
`docs/evidence/ui-verification.json`.

## Security and honest limits

- Backend binds only `127.0.0.1`; every `/api/*` route except `/api/health` and
  `/ws` require the per-session token. Electron runs with context isolation and
  no Node integration; CSP restricts scripts/styles/connections.
- API keys are stored only in the OS vault. Dummy test values are deleted after
  tests; tests verify raw SQLite bytes never contain them.
- Restore is approval-gated and creates a safety snapshot; paths cannot escape
  the project root. External CLI commands are argv arrays, never a shell.
- **Not verified / not bundled:** live paid LLM/API providers, paid model
  comparisons, real microphone/audio transcription, non-Windows OS builds, code
  signing certificate. The deterministic benchmark is a scripted fixture, not a
  live LLM study. Workflows are sequential in 0.1.0. Automatic repairs remain
  the limited provider set of the unchanged NeuroForge engine.
- Audio synthesis uses system voices via Web Speech; no speech model is
  bundled. Recording/transcription is optional and requires a configured
  provider.

## License and notices

Studio code is MIT (`LICENSE`). Bundled NeuroForge is MIT
(`licenses/NEUROFORGE_LICENSE.txt`). DeepSeek Harness is used as an
architectural reference under MIT (full notice in `THIRD_PARTY_NOTICES.md`);
no DeepSeek Harness source is copied or bundled. Other dependencies retain
their licenses.
