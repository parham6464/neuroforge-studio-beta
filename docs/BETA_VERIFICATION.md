# NeuroForge Studio Beta 2.0.0-beta.1 — Verification

Date: 2026-12-22. Engine: NeuroForge v2 (`2.0.0-beta.1`, ICM workspace + thin deterministic runtime) from `D:\NeuroForge-v2` commit `8f1b01b`. Beta app installed separately at `F:\Users\10\AppData\Local\Programs\NeuroForge Studio Beta`.

> **Later build on 2026-12-22:** the Goal Mode timeout/error fix was applied and verified; see [GOAL_TIMEOUT_FIX.md](GOAL_TIMEOUT_FIX.md) and `docs/evidence/goal-timeout-fix.json`. The installer hash/size below are from this final fixed build.

## Evidence summary

| Check | Result | Evidence |
|---|---|---|
| NeuroForge v2 workspace links | **PASS** — 98 files, 134 links/inputs, 0 broken | `D:\NeuroForge-v2\_tools\links.py` |
| NeuroForge v2 map validation | **PASS** — 14 map routes, 13 folders, 12 routing rows, 52 legacy commands, 14 MCP tools, 10 domains, 11 corpus cards, 2 readable workbooks | `D:\NeuroForge-v2\_tools\validate_map.py` |
| NeuroForge v2 cold walk test | **PASS** — 27 checks, sample step under budget | `D:\NeuroForge-v2\_tools\walk_test.py` |
| NeuroForge v2 tests / lint | **PASS** — 13/13 pytest, ruff clean | `D:\NeuroForge-v2\tests` |
| Studio Beta backend suite | **PASS** — 80/80 pytest after the Goal Mode fix (77 prior + 3 new regression tests), exit 0 (one Starlette deprecation warning) | `build\goal-fix-full-tests.log` |
| Goal Mode / OpenCode timeout regression tests | **PASS** — 26/26 in `test_024_continuity.py` + `test_025_modes.py`; 6-hour budget, 30-minute idle window, real timeout text, `time_limit` pause and resume verified | `docs/evidence/goal-timeout-fix.json` |
| Frozen runtime verification | **PASS** — 11/11 checks: version `2.0.0-beta.1`, identity, Persian plan JSON, 14-tool MCP stdio with real `analyze`, frozen serve health, bundled runtime source, MCP command, static UI + mobile PWA, Vosk + Edge loaded | `docs/evidence/runtime-verification.json` |
| Live voice loop | **PASS** — 9/9 checks (Edge TTS → 16 kHz WAV → Vosk HTTP + streaming, Persian/English, concise gist, prosody) | `docs/evidence/voice-verification.json` |
| Main browser E2E | **PASS** — 68/68 checks, 0 console/page errors, 19 screenshots | `docs/evidence/ui-verification.json`, `docs/screenshots/v2-*` |
| Goal Mode/Cron/References/Enhancer browser E2E | **PASS** — 19/19 checks after the fix, 7 screenshots, 0 errors | `docs/evidence/ui-verification-v3.json`, `docs/screenshots/v3-*` |
| Live encrypted mobile relay E2E | **PASS** — 13/13 checks, pairing label `NeuroForge Studio Beta` | `docs/evidence/mobile-verification.json` |
| Electron embedded browser | **PASS** — 10/10 checks against `release/win-unpacked`, isolated profile | `docs/evidence/electron-browser-verification.json` |
| Beta lint | **PASS** — ruff clean on backend, scripts, packaging | command output |
| Silent install + installed `--smoke` | **PASS** — installer exit 0, smoke exit 0, bundled runtime, `studio_version 2.0.0-beta.1`, `neuroforge_version 2.0.0-beta.1`, isolated smoke data under Beta build temp | `build\installed-smoke-beta-fixed.json` |
| Live install beside stable Studio | **PASS** — Beta registry `2.0.0-beta.1` on F:, health `ok`, service `neuroforge-studio-beta`, 14 MCP tools, doctor ok, data at `%APPDATA%\NeuroForgeStudioBeta\data`, installed runtime hash `79f47bf5…` matches final build, existing Beta DB hash unchanged, C: `_MEI*` count 0 | `docs/evidence/beta-install-verification.json` |
| Stable Studio isolation | **PASS** — registry `NeuroForge Studio 0.3.1` remains on F:; stable `studio.db` SHA-256 unchanged (`539f056c...b1c137`); Beta uses separate install, executable, data folder, Vault prefix and AppUserModelId | `docs/evidence/beta-install-verification.json` |

## Installer

- File: `D:\NeuroForge-Studio-Beta\release\NeuroForge-Studio-Beta-Setup-2.0.0-beta.1.exe`
- Size: **158,315,479 bytes**
- SHA-256: `2110b401ff29892e35f8985bf298ca5118d952d3a341c51af615240239c284a5`
- Unsigned (no code-signing certificate configured), so Windows SmartScreen may warn.
- Beta live app was launched from `F:\Users\10\AppData\Local\Programs\NeuroForge Studio Beta\NeuroForge Studio Beta.exe` and left running at verification time.

## Notes and limits

- Each evidence JSON/log records the actual execution of that check. After the Goal Mode timeout fix: backend full suite (80/80), targeted tests, ruff, frozen runtime verification (11/11), and Goal Mode browser E2E (19/19) were rerun; main browser E2E (68/68), voice/mobile/Electron checks were last run against the earlier same-feature build and those features were not changed by this fix. Frozen runtime and final installer were rebuilt and reinstalled, and installed `--smoke` passed.
- The packaged engine's `benchmark-ai-first` remains a deterministic scripted workspace self-check, not a live LLM A/B study.
- The thin v2 runtime intentionally implements deterministic scanning/impact/security/verify/evidence/memory/MCP; model-judgement legacy commands route to their named Markdown playbooks instead of hidden Python automation (see `D:\NeuroForge-v2\12_capabilities\legacy-command-map.md`).
- Inherited Studio limits still apply: physical microphone/room noise, phone camera/OS share sheets, public OAuth, paid provider accounts, non-Windows platforms and literal multi-hour real-model Goal runs were not executed here.
