# Verification evidence — NeuroForge Studio 0.2.4

Date: 2026-12-22 (final pipeline finished 2026-12-21T23:38:43Z)
Environment: Windows 10.0.19045 x64, Node 22.11.0, Python 3.13.3, Electron 38.8.6,
bundled NeuroForge 0.4.1 from `D:\neuroforge`, OpenCode CLI v2.6.6. All commands
ran from `D:\NeuroForge-Studio`; evidence is in `docs/evidence/`, screenshots in
`docs/screenshots/`, full logs in `build/` (gitignored).

## Root causes fixed in 0.2.4

- **“ادامه بده کارتو” dead end**: the live database showed three runs failed
  with `Command timed out after 300s` after two attempts each (the message
  `https://github.com/morluto/rea با استفاده از این رپو مهندسی معکوسش کن` and
  two follow-ups). `karen.parse_intent` mapped every bare continuation phrase to
  `infinity.resume`, and that action returned “no paused work found” because
  no Infinity run existed. Bare continuation now maps to `work.resume`; Studio
  finds the latest failed/waiting/interrupted run in the room, rebuilds a
  continuation prompt from its original request and failure context, marks the
  old run with `resumed_by_run_id`, records `run.resumed`, and keeps Infinity
  Learning pause/resume working when an Infinity run is actually paused.
- **“Forgets earlier chats”**: the old context budget was only 1,400 tokens and
  `cli_session_prompt` (used whenever an OpenCode session was reused) dropped
  long-term memory and conversation history completely; session loss or a
  provider switch left the model with no memory. The budget is now 2,800 tokens
  by default, older user requests/decisions/recent turns survive compaction, and
  the reusable-session prompt now includes `[Long-term memory]`,
  `[Conversation memory — stay consistent with earlier turns]` and a style
  reminder.
- **Static generic task list**: every turn previously got the same English
  tasks (`Understand request & prepare compact context`, `NeuroForge advisory
  analysis (mandatory)`, `Reply: …`). `progress_plan` now builds 2–5 tailored
  steps in the user's language for resume, reverse-engineering, analysis/report,
  build/fix, files, question and generic requests; chat shows them in a compact
  plan card under each user message and the thinking pill shows the live step
  and detail. OpenCode tool events add humanized activity rows and `todowrite`
  snapshots replace the plan when the model supplies its own list.
- **Unreadable / robotic failures and replies**: raw English system errors
  (`Command timed out after 300s`, `Model connection failed after …`) appeared
  directly in chat. New `reply_style` turns timeouts, connection failures and
  missing CLIs into short natural messages (raw error kept only in
  `evidence.raw_error`), polishes whitespace, and adds a human reply-style
  instruction to prompts; the Markdown renderer now handles RTL readability,
  lead paragraphs, headings, task lists, tables, blockquotes and LTR code.

## What else was added (DeskDive-inspired safety & diagnostics)

- **Instant Stop**: `POST /api/runs/{run_id}/cancel` and
  `POST /api/control/stop`. Active streaming CLI processes have a cancel event
  and are killed as a process tree; retries stop; the run finishes as
  `cancelled`, the active task shows a clear stopped icon/text, and “continue”
  can resume it later. A red Stop button is available in the Workspace chat
  header and the Karen HUD while a run is active.
- **System Check (doctor)**: `GET /api/doctor` and a System Health card in
  Privacy Center check the bundled NeuroForge engine, writable data folder,
  writable runtime temp (off C: in the installed app), OpenCode CLI, local
  voice engines, ready providers and active runs. It returns no secrets or
  keys. Ideas and patterns were drawn from REA (evidence-first reports and
  stated limits), OpenCode, DeepSeek Harness (session todo list, progress
  updates, activity observation), OpenBot (plan continuation) and DeskDive
  (instant stop and `doctor` diagnostics); implementation is original Studio
  code.

## Summary

| Check | Fresh result | Evidence |
|---|---|---|
| Backend pytest (`verify.ps1`: `pytest backend/tests -q`) | **PASS — 64/64 tests**, exit 0, 428.9 s, 1 Starlette deprecation warning. Includes 10 new tests in `test_024_continuity.py` (resume intent, tailored plans, friendly helpers, context continuity, streaming events + idle timeout + prompt cancel, OpenCode streaming kwargs, live `todowrite`/task progress, cancel/doctor API, frozen-style resume flow). | `docs/evidence/backend-tests.txt`, `build/verify-backend-tests.log` |
| Python lint (`ruff check backend scripts packaging`) | **PASS — All checks passed!** | `docs/evidence/ruff.txt` |
| Frontend + mobile PWA build | **PASS** — `tsc --noEmit` + Vite: 1,618 modules; `index-tJlk4kCe.js` 549.99 kB, `index-DaaXYcXE.css` 130.57 kB. Mobile PWA: 5 modules; `app.js` 377.46 kB, `app.css` 11.54 kB; copied into `dist/mobile` before packaging. | `build/verify-frontend-build.log` |
| Frozen runtime verification (`verify_runtime.py`) | **PASS — 11/11 checks** — frozen version `0.2.4`, Persian `cli plan` JSON, 14-tool MCP stdio + real `analyze`, serve health, bundled engine 0.4.1, MCP command args, static UI/PWA, Vosk + Edge loaded. Runtime exe: **58,276,299 bytes**, SHA-256 `95ef8bec0a2d5124c86918927261910383c39bcd14f45206219c044fa700e5cd`. | `docs/evidence/runtime-verification.json` |
| Live voice loop (`verify_voice.py`) | **PASS — 9/9 checks** — Edge TTS → 16 kHz WAV → Vosk HTTP + live WebSocket streaming, Persian/English, concise gist and emotion prosody. | `docs/evidence/voice-verification.json` |
| Real Chromium UI E2E (`ui_verify.py`) | **PASS — 68/68 checks**, 0 console/page errors, 19 screenshots. New checks passed: `chat_task_plan_card_visible` (compact plan card under user message, 100%), `tailored_persian_plan_titles` (Persian resume/files steps, no generic English boilerplate), `system_doctor_panel_ui` (Privacy Center System Health card shows NeuroForge/OpenCode checks), plus the 0.2.3 OpenCode/Muse consultant checks. | `docs/evidence/ui-verification.json`, `docs/screenshots/` |
| Live encrypted mobile relay E2E (`verify_mobile.py`) | **PASS — 13/13 checks** — relay connected, QR pairing, PWA live, only Karen visible, remote command + reply, stale answered question never shown on phone, persistent login, pairing gate, revocation. | `docs/evidence/mobile-verification.json` |
| Real Electron embedded browser (`verify_electron_browser.py`) | **PASS — 10/10 checks** — clean toolbar, navigation, Back/Forward, fullscreen fill/paint, PNG capture, isolated profile. | `docs/evidence/electron-browser-verification.json` |
| **Frozen-runtime continuity E2E** (`build/continuity_e2e_024.py`, isolated copy of the real pre-0.2.4 database) | **PASS — 13/13 checks** — installed F runtime 0.2.4 loaded `build/live-backup-0.2.3/studio.db`, found the real failed run `run_a5a0bb8f9bb0` (`… github.com/morluto/rea …`, timed out after 300s), bound Karen to a local mock provider, and posted `ادامه بده کارتو`. The mock received the original rea request plus continuation guidance and timeout context; reply was natural and had no raw timeout text; the new run completed with tailored Persian tasks `[پیدا کردن کار نیمه‌تمام قبلی، ادامه دادن از آخرین مرحله، جمع‌بندی و گزارش نتیجه]` all done; old run meta got `resumed_by_run_id`; timeline got `run.resumed`; doctor reported no active run afterwards and no secrets. | `docs/evidence/continuity-e2e.json` |
| **Real OpenCode streaming probe** (`build/opencode_stream_probe_024.py`, live OpenCode CLI v2.6.6) | **PASS** — `cli_agents.respond` with a progress callback ran a real read-tool task in 10.9 s, returned exact text `STREAM_PROGRESS_OK`, and delivered 6 live events including `step_start`, `tool_use` (`read`, `completed`), `text`, `step_finish`. | `docs/evidence/opencode-stream-progress.json` |
| NeuroForge Quality Gate (`neuroforge verify`, real browser URL) | **PASS** — 29/29 tests passed (`test_022_regressions.py` + `test_023_opencode_consultant.py` + `test_024_continuity.py`), ruff passed, browser audit passed across 5 viewports with no console/page errors, failed requests or horizontal overflow; 56 findings, none critical/high/blocking. | `docs/evidence/neuroforge-quality-gate.json` |
| Installer artifact | `release/NeuroForge-Studio-Setup-0.2.4.exe` — **159,966,249 bytes**, SHA-256 `994ec4a9e7c7d58e447b778c8a633a876756b62a6694c48ea94abf8ee447e735`. Unsigned. | `release/SHA256SUMS.txt`, `docs/evidence/installer.json` |
| Silent install + installed `--smoke` | **PASS** — verify.ps1 installed silently to `D:\NeuroForge-Studio\build\installed-test` (exit 0), smoke exit 0, `ok: true`, bundled runtime, `studio_version: 0.2.4`, 37.3 s. The same installer was then run to install live on F:. | `docs/evidence/installed-smoke.json`, `docs/evidence/verify-summary.json` |
| Live installed app (`live_verify_024.py`) | **PASS** — installed at `F:\Users\10\AppData\Local\Programs\NeuroForge Studio`, registry `DisplayVersion 0.2.4` on F:, installed runtime SHA-256 matches final build, health `ok` (`version: 0.2.4`, `neuroforge_version: 0.4.1`), only Karen visible, `trading-bot` project preserved, `Direct: Karen` 38 visible messages, legacy raw message sanitized, mobile relay connected (`error: ""`) with existing pairing, Karen consultant still enabled (`prov-opencode` / `opencode-go/muse-ember-1.1`), doctor `ok: true` (engine, data folder, runtime temp, OpenCode v2.6.6, voice, providers, active runs all ok), runtime temp under F, C: temp `_MEI*` count **0**. | `docs/evidence/live-install-verification.json`, `docs/evidence/installer.json` |
| One-command pipeline (`scripts/verify.ps1`) | **RESULT: PASS**, failed `[]`, finished 2026-12-21T23:38:43Z. Steps: backend_tests 428.9 s, python_lint 0.2 s, frontend_build 27.3 s, runtime_verify 34.2 s, voice_live_verify 24 s, ui_browser_verify 66.6 s, mobile_live_verify 40 s, electron_browser_verify 14.7 s, installer_artifact, installer_silent_install_and_smoke 37.3 s. | `docs/evidence/verify-summary.json`, `build/verify-all-v024.log` |

One-command rerun:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\verify.ps1
```

Set `TEMP`/`TMP` off C: (`D:\NeuroForge-Studio\build\runtime-tmp`) before running
verification, and build `release\NeuroForge-Studio-Setup-0.2.4.exe` before
`verify.ps1` because it validates and smoke-installs that artifact.

## Live installation, data preservation and drive hygiene

- Live install is on **F:** at
  `F:\Users\10\AppData\Local\Programs\NeuroForge Studio`; registry
  `DisplayVersion = 0.2.4`, DisplayIcon on F:. Installed runtime hash matches
  `runtime-dist/neuroforge-studio-runtime.exe`.
- Pre-update live database backup:
  `D:\NeuroForge-Studio\build\live-backup-0.2.3\studio.db`. Live data in
  `C:\Users\10\AppData\Roaming\neuroforge-studio\data` was preserved:
  project `trading-bot` (`E:\neuroForge-[projects]\trading-bot`), `Direct: Karen`
  38 visible messages, `startup` 4 visible messages; internal NeuroForge agents
  stay hidden. The legacy raw OpenCode message `msg_43ec592a6833` remains raw in
  SQLite for forensics while API projection is the clean retry notice.
- Karen's hidden consultant remains enabled on OpenCode CLI Muse Ember 1.1
  (`opencode-go/muse-ember-1.1`, 220 tokens, 60 s timeout, 3500 context chars).
- Mobile relay is connected (`error: ""`), existing pairing
  `pair_2ec8af00b2a16ce31d2a` and PWA URL unchanged; 0.2.4 changed no mobile PWA
  source.
- Runtime temp root is
  `F:\Users\10\AppData\Local\Programs\NeuroForge Studio\runtime-tmp` (live
  entries: `opencode`, `_MEI000042542`, `.bun-...dll`); all test/QA temp ran
  under `D:\NeuroForge-Studio\build\...` and was cleaned afterwards. C: temp
  `_MEI*` count is **0**; C: free space ~6.31 GB at the end of this session.
  No installer or runtime payload was placed on C:.
- The installed app was launched from F: and is left running 0.2.4.

## Not executed / limitations

- **Live continuation of the original rea reverse-engineering job**: the
  resume flow was verified end-to-end on a frozen-runtime copy of the real
  pre-update database with a mock model provider (so it could not literally
  execute the long REA/OpenCode job or incur large API cost). The real failed
  run, original request, timeout context and database state came from the live
  backup; real OpenCode streaming was separately verified with a real read-tool
  probe. Sending “ادامه بده کارتو” in the live F: app would start that long job
  for real and was not triggered automatically.
- **Streaming granularity**: OpenCode emits JSON step/tool events; progress
  updates appear when steps/tools complete and between them, not token-by-token
  inside one long shell command. Activity rows and `todowrite` replacement were
  tested with backend unit/flow tests; the real OpenCode probe emitted
  `tool_use` and updated progress callbacks, but not every provider/agent emits
  `todowrite`.
- **Stop button**: cancellation is verified in backend tests (streaming child
  kill, cancel API, cancel event) and compiles/renders in the UI; a real long
  live task was not interrupted through the Electron button in this pass.
- **System Check**: `doctor` checks engine, data folder, runtime temp, OpenCode
  CLI, voice engines, providers and active runs; it does not diagnose Windows
  GPU/CUDA or mobile relay connectivity in depth. UI E2E asserted the card and
  checks on the QA runtime; live API returned all checks healthy.
- **Other providers**: Z.AI/GLM Coding Plan, custom provider and other HTTP
  consultants remain verified with local mock servers only (no paid API key
  supplied). The previously verified real Muse Ember consultant config is
  preserved; a fresh real paid consultant call was not repeated in this pass.
- **Previous limitations remain**: physical microphone/room-noise VAD, physical
  phone camera/share sheet, Firebase closed-app push, public-site browser
  navigation/OAuth, offline PWA cache (host CSP), real social/cPanel/SSH
  accounts, non-Windows platforms, idle CPU and installer code signing
  (installer is unsigned, so SmartScreen may warn).
