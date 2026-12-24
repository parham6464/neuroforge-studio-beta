# NeuroForge Studio Beta 2.0.0-beta.1 — Verification

Date: 2026-12-24 (latest build). Engine: NeuroForge v2 (`2.0.0-beta.1`, commit `fb461a2…` with ERE), runtime 19 MCP tools; Beta app installed at `F:\Users\10\AppData\Local\Programs\NeuroForge Studio Beta`.

> **Latest build - 2026-12-24 (full Studio mobile app, agents/subagents, UX + ERE):** see [DEC24_UX_AUTONOMY_ERE.md](DEC24_UX_AUTONOMY_ERE.md) and `docs/evidence/dec24-upgrade-verification.json`. Highlights: ERE in NeuroForge v2 (`fb461a2`) and Beta runtime updated (19 MCP tools, 14/14 runtime checks); full Studio mobile PWA hosted and verified 18/18; main UI 68/68, v3 19/19, upgrade UI 21/21; backend 92/92 + quality gate PASS; Electron 10/10; installed live app 19/19 on Beta and stable with live DB hashes/stats unchanged. New installers: Beta SHA-256 `a0fcc548…`, stable SHA-256 `bd081ab3…`.
>
> **Previous build - 2026-12-23 (autonomy, readable dark UI, attachments):** see [DEC23_AUTONOMY_UI_FIX.md](DEC23_AUTONOMY_UI_FIX.md), [CLAUDE_CODE_REFERENCE.md](CLAUDE_CODE_REFERENCE.md) and `docs/evidence/dec23-autonomy-ui-fix.json`. This follows the 2026-12-22 Goal Mode timeout fix ([GOAL_TIMEOUT_FIX.md](GOAL_TIMEOUT_FIX.md)); the same changes were applied to regular Studio (`D:\NeuroForge-Studio`, 0.3.1).

## Evidence summary (2026-12-23 build)

| Check | Result | Evidence |
|---|---|---|
| Backend full suite | **PASS — 86/86 pytest**, exit 0 (includes 6 new resilience tests in `test_026_resilience.py`) | `build\dec23-beta-tests3.log` |
| Stable backend full suite | **PASS — 86/86 pytest**, exit 0; plus targeted **32/32** and later **8/8** regression checks | `D:\NeuroForge-Studio\build\dec23-stable-full-tests.log`, `dec23-targeted-tests.log`, `dec23-stable-fix-tests.log` |
| Lint (Beta & stable) | **PASS** — ruff clean on backend, scripts, packaging | command output |
| Frozen runtime verification (Beta & stable) | **PASS — 11/11 checks each**: version/identity, Persian plan JSON, 14-tool MCP stdio + real `analyze`, frozen serve, bundled runtime, static UI/PWA, voice engines | `docs/evidence/runtime-verification.json` |
| Main browser E2E (Beta & stable) | **PASS — 68/68 checks each**, 0 errors, 19 refreshed screenshots (dark theme) | `docs/evidence/ui-verification.json`, `docs/screenshots/v2-*` |
| Goal Mode/Cron/References/Enhancer browser E2E (Beta & stable) | **PASS — 19/19 checks each**, 0 errors, 7 refreshed screenshots | `docs/evidence/ui-verification-v3.json`, `docs/screenshots/v3-*` |
| New autonomy/theme/attachment UI check (Beta & stable) | **PASS — 10/10 checks each**: default dark theme, chat Markdown 15.5px/500 weight, in-app attachment preview + blob download with Persian filename + close, Goal Resume keeps UI alive and reaches achieved, dark Goal modal, theme toggle roundtrip; 0 page/console errors | `build\repro-goal-resume\verify-ui.json` |
| Silent install + installed `--smoke` (Beta & stable) | **PASS** — installer exit 0, smoke exit 0, bundled runtime, isolated temp data; Beta reports `2.0.0-beta.1` / `2.0.0-beta.1`, stable reports `0.3.1` / `0.4.1` | `docs/evidence/installed-smoke.json` |
| Installed app live verification (Beta) | **PASS — 18/18 checks**: health ok, doctor ok + engine ok, installed runtime and renderer hashes match final build, registry `2.0.0-beta.1` on F:, dark rendered UI + theme toggle via CDP, live SQLite hash and counts unchanged (`e328c7b0…`) | `docs/evidence/dec23-live-install.json`, `docs/evidence/installed-live-beta.png` |
| Installed app live verification (stable) | **PASS — 18/18 checks**: health `0.3.1` / engine `0.4.1`, doctor ok, runtime/renderer hashes match, dark rendered UI, live SQLite hash unchanged (`539f056c…`) | `docs/evidence/dec23-live-install.json`, `docs/evidence/installed-live-stable.png` |
| Reference-pattern study | **PASS** — `https://github.com/tanbiralam/claude-code` commit `6f6f12b` studied only for retry/recovery/output-style/theme patterns; clone removed, no code copied or shipped | `docs/CLAUDE_CODE_REFERENCE.md` |

## Installer

- File: `D:\NeuroForge-Studio-Beta\release\NeuroForge-Studio-Beta-Setup-2.0.0-beta.1.exe`
- Size: **158,332,465 bytes**
- SHA-256: `4c0c08da7583d02c5d90125b7d2bd54d1ef42e996017bca7f5d9707f8eab034d`
- Installed runtime SHA-256: `bb084a4460b7666428d9ac81560da1015b22d10e20875e3018ada97808db763c` (56,615,541 bytes)
- Unsigned (no code-signing certificate configured), so Windows SmartScreen may warn.

## Notes and limits

- Fresh 2026-12-23 evidence reran for: backend tests (Beta full, stable targeted), ruff, frozen runtime verification, main browser E2E, Goal Mode/Cron/References/Enhancer E2E, the focused 10-check UI suite, frozen runtime/installer rebuild, silent install, smoke, and live installed app checks on both editions. Voice live loop, live mobile relay, and Electron embedded-browser checks were last run on 2026-12-22 against features unchanged by this edit; they were not rerun after the theme/attachment edit.
- A literal multi-hour live OpenCode chat run was not executed; 6-hour budget, 30-minute idle window, up to 4 automatic continuations and session reuse are covered by deterministic regression tests, and end-to-end browser checks used the frozen runtime with a fake OpenCode stream + isolated temp data. Provider-side model behavior still depends on the selected model.
- No proprietary/leaked reference code was copied; the reference clone used for study was removed.
- The packaged engine's `benchmark-ai-first` remains a deterministic scripted workspace self-check, not a live LLM A/B study.
- Inherited limits remain: physical microphone/room noise, phone camera/OS share sheets, public OAuth, paid provider accounts, non-Windows platforms.

## Previous build — 2026-12-22 Goal Mode timeout fix

See [GOAL_TIMEOUT_FIX.md](GOAL_TIMEOUT_FIX.md) and `docs/evidence/goal-timeout-fix.json` for the earlier build (`80/80` tests, installer SHA-256 `2110b401ff29892e35f8985bf298ca5118d952d3a341c51af615240239c284a5`). Historical details below in the preserved baseline section remain as recorded for that earlier build.

## Preserved historical context

- NeuroForge v2 workspace links / map validation / cold walk / tests / lint passed on 2026-12-22 (`D:\NeuroForge-v2`).
- Main browser E2E, Goal Mode/Cron/References/Enhancer E2E, encrypted mobile relay, Electron embedded browser, and real OpenCode Goal Mode probes from earlier builds are recorded under `docs/evidence/` and `docs/screenshots/`.
- The Beta 2026-12-23 installer was installed in place on F: beside stable Studio; the existing Beta DB (`e328c7b0…`) and stable DB (`539f056c…`) were preserved byte-for-byte across the install and live smoke/UI verification.
