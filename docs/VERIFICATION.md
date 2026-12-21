# Verification evidence — NeuroForge Studio 0.1.0

Date: 2026-12-21
Environment: Windows 10.0.19045 x64, Node 22.11.0, npm 11.2.0, Python 3.13.3,
Electron 38.8.6, bundled NeuroForge 0.4.1 from `D:\neuroforge` at
`ac33821f0486e27b00b3be1db93e8244b3ed2a57`.

All commands were run from `D:\NeuroForge-Studio`. Evidence artifacts are stored
under `docs/evidence/` and the full logs under `build/` (gitignored).

## Summary

| Check | Fresh result | Evidence |
|---|---|---|
| Backend pytest (`pytest -o addopts= -q backend/tests`) | **16 passed**, 1 warning in 55.08s; includes real NeuroForge CLI, real 14-tool MCP stdio, WebSocket, OS vault round-trip, mock OpenAI-compatible provider, workflow, snapshots/approval restore, import/export, benchmark | `docs/evidence/backend-tests.txt` |
| Python lint (`ruff check backend scripts packaging`) | **All checks passed!** | `docs/evidence/ruff.txt` |
| Frontend build (`tsc --noEmit && vite build`) | **PASS** (1,598 modules, bundle 372 KB JS / 26.7 KB CSS) | `build/verify-frontend-build.log` |
| PyInstaller frozen runtime | **25.5 MB** `neuroforge-studio-runtime.exe`; version 0.1.0; frozen engine identity `AI-First, NeuroForge-Assisted / COGNITIVE_SOVEREIGNTY` | `build/runtime-build.log` |
| Frozen runtime verification (`scripts/verify_runtime.py`) | **8/8 checks true**: version, engine identity, MCP stdio 14 tools, real `analyze` tool call (12,449 chars JSON), frozen serve health 0.4.1, runtime mode `bundled-runtime`, MCP command args, static UI served | `docs/evidence/runtime-verification.json` |
| Real browser E2E (`scripts/ui_verify.py`, frozen runtime + Chromium) | **23/23 checks true**, 0 console/page errors, 14 screenshots | `docs/evidence/ui-verification.json`, `docs/screenshots/` |
| NeuroForge Quality Gate (`neuroforge verify` with real tests + real browser audit) | **PASS** — no failing evidence, tests executed and passed (2 items incl. browser audit), real browser verification passed, static/security scan passed, 12 findings none critical/high (medium/low SQL-formatting heuristic notices on internal parameterized/whitelisted statements) | `docs/evidence/neuroforge-quality-gate.json` |
| Electron host smoke (dev + packaged unpacked + installed) | **PASS**; installed app loads hidden window via `bundled-runtime` and renders `Command center` heading | `docs/evidence/installed-smoke.json` |
| Installer silent install (`/S /D=...`) + installed smoke | **exit 0**; installed runtime hash equals frozen runtime hash | `docs/evidence/verify-summary.json`, `docs/evidence/installer.json` |
| Installer artifact | `release/NeuroForge-Studio-Setup-0.1.0.exe`; **128,477,031 bytes**; SHA-256 `8469337c22573d472b4da28fa4a84543923f6889da59ae783044b84a4f8fdca5` | `release/SHA256SUMS.txt`, `docs/evidence/installer.json` |
| Frozen runtime hash | `f894fa117bc0483472f657fb25ffc35bb3cc357b88984024c972068c6343c20e` (matches installed copy) | `docs/evidence/installer.json` |

One-command rerun:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\verify.ps1
```

## What the 23 browser checks cover (frozen runtime)

Dashboard loads; project opened from a folder; `.nfproject` export downloads
valid schema; team room created with linked file; shared message dispatches to
three built-in NeuroForge roles and receives real plan/security/architecture
replies; cross-agent review triggers a second agent reply; NeuroForge provider
connection test passes; MCP integration config contains `mcp` + runtime; adding
a custom provider, storing its key in the Windows vault and deleting it cleans
up; direct message to NeuroForge Core opens a personal room with a real reply;
task board creates and moves a task; workflow builder saves a two-step workflow,
runs real Scout/Reviewer steps and opens the run room; Subagent Explorer shows
the two real child agents and shows the honest unavailable note for engines
without lineage; Change Intelligence snapshots a file, lists real Git changes,
runs real NeuroForge impact; restore requires approval in Privacy Center and
restores original file content only after approval; Privacy Center shows vault
backend and zero keys in SQLite plus a redacted outbound preview; memory vault
adds an entry; Benchmark Lab runs the real deterministic benchmark and renders
the result table; Voice Studio shows honest browser STT/TTS/server-transcription
indicators and returns a real agent reply through the text path; Timeline shows
workflow completion and benchmark events; 390px viewport has no horizontal
overflow.

## Not executed / not verified

- **Live external providers:** no paid OpenAI-compatible/Anthropic/DeepSeek API
  key was used. The HTTP adapter was verified against a local mock HTTP server
  in backend tests; real remote calls remain unverified.
- **External CLIs:** OpenCode, Claude Code and Codex are not installed on this
  machine. Detection reports unavailable honestly; configured-command dispatch
  was verified with a real local Python command. Live encoding with those
  clients' own configs is not verified.
- **Real microphone / speech audio:** headless Chromium reports the Web Speech
  API booleans, but no real microphone recording or audio transcription was
  tested. Text path and TTS/Speech API availability indicators were verified.
- **Code signing:** the installer is unsigned (no certificate configured);
  SmartScreen may prompt on other machines.
- **Other operating systems:** installer is Windows x64 NSIS only.
- **Live LLM benchmark:** the NeuroForge benchmark is deterministic scripted
  fixture evidence; no live model comparison or human usability study was run.
- **Tauri host:** not built because this machine lacks Rust/MSVC; Electron is
  used for 0.1.0 as documented in `docs/DESIGN.md`.
