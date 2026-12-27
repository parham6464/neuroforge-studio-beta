# NeuroForge Studio — engineering rules

## NeuroForge-first workflow

- On every new request, call `neuroforge_plan` first with the complete request and constraints. If the target is outside the current directory, run the installed CLI against the real absolute project path with `-X utf8`.
- Before editing, run `neuroforge impact` on the files or symbols expected to change.
- Before claiming completion, run `neuroforge verify` with the real test command and a real browser URL for UI changes. Only `PASS` passes. Never present `FAIL` or `INCOMPLETE` as done.
- Studio itself uses NeuroForge automatically: built-in agents call the real CLI (`plan`, `analyze`, `impact`, `security`, `verify`, `deps`, `benchmark-ai-first`, `assist`), the Benchmark Lab runs `benchmark-ai-first`, Change Intelligence runs `impact`, and the MCP bridge exposes the same 14 NeuroForge tools.

## Architecture constraints

- **Never change NeuroForge logic in this repository.** The engine source lives in `D:\NeuroForge-v2` (or `NEUROFORGE_SOURCE`); Python packages it at build time into `runtime-dist/neuroforge-studio-runtime.exe`. Do not copy the engine source here. NeuroForge v2 now includes the MIT anti-slop UI/copy review (`neuroforge antislop audit`); for UI/copy changes run it and fix every HIGH finding.
- **AI-First, NeuroForge-Assisted.** The AI owns engineering decisions; NeuroForge is optional advisory assistance. Studio must not fabricate availability, subagent lineage, token usage, model replies or provider status.
- **Secrets:** provider keys live only in the Windows Credential Manager via the backend vault (`backend/studio_backend/vault.py`). Never write keys to SQLite, logs, fixtures, docs or the frontend bundle. Tests use dummy values only.
- **Protected operations:** file restore, external command dispatch, deployment, git push and destructive operations require explicit human approval / confirmation. Snapshot restore is two-step (request → approve → apply) and creates a safety snapshot first.
- **Local only by default:** the backend binds loopback (`127.0.0.1`) and requires a per-session token for `/api/*` (except health) and `/ws`.
- Keep the 14 NeuroForge MCP tool names unchanged in integrations.

## Build and test commands

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests -q          # backend tests (uses real NeuroForge CLI)
.\.venv\Scripts\python.exe -m ruff check backend scripts       # Python lint
npm --prefix desktop/frontend run build                        # tsc + Vite production build
npm run build:runtime                                          # PyInstaller frozen sidecar
npm run dist                                                   # frontend + runtime + NSIS installer
```

## Git and release

- Commit only verified changes with descriptive messages and the OpenBot co-author trailer when applicable.
- The installer is produced at `release/NeuroForge-Studio-Setup-0.1.0.exe` with SHA-256 in `release/SHA256SUMS.txt`.
- Do not commit `.venv/`, `node_modules/`, `runtime-dist/`, `release/`, `.npm-cache/`, SQLite data, snapshots or secrets.
