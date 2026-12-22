# NeuroForge Studio Beta 2.0.0-beta.1 — Verification

Date: 2026-12-22. Engine: NeuroForge v2 (`2.0.0-beta.1`, ICM workspace + thin deterministic runtime) from `D:\NeuroForge-v2` commit `8f1b01b`. Beta app installed separately at `F:\Users\10\AppData\Local\Programs\NeuroForge Studio Beta`.

## Evidence summary

| Check | Result | Evidence |
|---|---|---|
| NeuroForge v2 workspace links | **PASS** — 98 files, 134 links/inputs, 0 broken | `D:\NeuroForge-v2\_tools\links.py` |
| NeuroForge v2 map validation | **PASS** — 14 map routes, 13 folders, 12 routing rows, 52 legacy commands, 14 MCP tools, 10 domains, 11 corpus cards, 2 readable workbooks | `D:\NeuroForge-v2\_tools\validate_map.py` |
| NeuroForge v2 cold walk test | **PASS** — 27 checks, sample step under budget | `D:\NeuroForge-v2\_tools\walk_test.py` |
| NeuroForge v2 tests / lint | **PASS** — 13/13 pytest, ruff clean | `D:\NeuroForge-v2\tests` |
| Studio Beta inherited backend suite | **PASS** — 77/77 pytest, exit 0 (one Starlette deprecation warning) | `build\beta-backend-pytest.log` |
| Frozen runtime verification | **PASS** — 11/11 checks: version `2.0.0-beta.1`, identity, Persian plan JSON, 14-tool MCP stdio with real `analyze`, frozen serve health, bundled runtime source, MCP command, static UI + mobile PWA, Vosk + Edge loaded | `docs/evidence/runtime-verification.json` |
| Live voice loop | **PASS** — 9/9 checks (Edge TTS → 16 kHz WAV → Vosk HTTP + streaming, Persian/English, concise gist, prosody) | `docs/evidence/voice-verification.json` |
| Main browser E2E | **PASS** — 68/68 checks, 0 console/page errors, 19 screenshots | `docs/evidence/ui-verification.json`, `docs/screenshots/v2-*` |
| Goal Mode/Cron/References/Enhancer browser E2E | **PASS** — 19/19 checks, 7 screenshots, 0 errors | `docs/evidence/ui-verification-v3.json`, `docs/screenshots/v3-*` |
| Live encrypted mobile relay E2E | **PASS** — 13/13 checks, pairing label `NeuroForge Studio Beta` | `docs/evidence/mobile-verification.json` |
| Electron embedded browser | **PASS** — 10/10 checks against `release/win-unpacked`, isolated profile | `docs/evidence/electron-browser-verification.json` |
| Beta lint | **PASS** — ruff clean on backend, scripts, packaging | command output |
| Silent install + installed `--smoke` | **PASS** — installer exit 0, smoke exit 0, bundled runtime, `studio_version 2.0.0-beta.1`, `neuroforge_version 2.0.0-beta.1`, smoke data under Beta build temp | `build/installed-smoke-beta.json` |
| Live install beside stable Studio | **PASS** — Beta registry `2.0.0-beta.1` on F:, health `ok`, service `neuroforge-studio-beta`, 14 MCP tools, doctor ok, data at `%APPDATA%\NeuroForgeStudioBeta\data`, runtime hash matches final build, C: `_MEI*` count 0 | `docs/evidence/beta-install-verification.json` |
| Stable Studio isolation | **PASS** — registry `NeuroForge Studio 0.3.1` remains on F:; stable `studio.db` SHA-256 unchanged (`539f056c...b1c137`); Beta uses separate install, executable, data folder, Vault prefix and AppUserModelId | `docs/evidence/beta-install-verification.json` |

## Installer

- File: `D:\NeuroForge-Studio-Beta\release\NeuroForge-Studio-Beta-Setup-2.0.0-beta.1.exe`
- Size: **158,314,472 bytes**
- SHA-256: `5374ff03a5c0310ddf91b6654695a409b86162a72d952f7effd45ab54fa8b9b9`
- Unsigned (no code-signing certificate configured), so Windows SmartScreen may warn.
- Beta live app was launched from `F:\Users\10\AppData\Local\Programs\NeuroForge Studio Beta\NeuroForge Studio Beta.exe` and left running at verification time.

## Notes and limits

- Each evidence JSON/log records the actual execution of that check. The 77-test backend suite ran before the final UI-only Operations loading-order edit; voice/mobile checks target backend/runtime behavior unchanged by that UI edit; runtime, main UI and v3 UI checks were rerun after the final code edits; Electron verification ran against the final packaged build.
- The packaged engine's `benchmark-ai-first` remains a deterministic scripted workspace self-check, not a live LLM A/B study.
- The thin v2 runtime intentionally implements deterministic scanning/impact/security/verify/evidence/memory/MCP; model-judgement legacy commands route to their named Markdown playbooks instead of hidden Python automation (see `D:\NeuroForge-v2\12_capabilities\legacy-command-map.md`).
- Inherited Studio limits still apply: physical microphone/room noise, phone camera/OS share sheets, public OAuth, paid provider accounts, non-Windows platforms and literal multi-hour real-model Goal runs were not executed here.
