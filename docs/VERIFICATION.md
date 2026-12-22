# Verification evidence — NeuroForge Studio 0.3.1

Date: 2026-12-22
Environment: Windows 10.0.19045 x64 (Iran Standard Time), Node 22.11.0, Python 3.13.3,
Electron 38.8.6, bundled NeuroForge 0.4.1 from `D:\neuroforge`, OpenCode CLI v2.6.6.
All commands ran from `D:\NeuroForge-Studio`; evidence is in `docs/evidence/`, screenshots in
`docs/screenshots/`, full logs in `build/` (gitignored). Runtime/test temp stayed under
`D:\NeuroForge-Studio\build\` and the installed runtime temp under F:; C: temp `_MEI*` count stayed 0.

## What was wrong and what 0.3.1 fixes

1. **Goal Mode attempts were killed after 300 seconds and showed meaningless summaries.** `_execute_goal_attempt` called OpenCode without a progress callback, so it used a fixed 300s timeout. Attempt 1 was cut off after emitting only the preamble `Using brainstorming...`; attempts 2 and 3 were cut off with no final answer and opened the circuit after three provider errors. Every attempt now creates a normal live run and todo in the Goal Mode room, passes a real streaming progress callback to OpenCode (inactivity timeout + 20-minute overall cap), and records every tool step as it happens.
2. **Goal Mode looked idle in Operations and gave no live view inside the modal.** Previously attempts created no `runs` row or chat activity until the end. Now each attempt is a normal `runs` row (`kind=goal`, `meta.origin=goal_mode`) with todos and `run_tasks`; `GoalModal` shows the shared live task panel, Goal chat shows the normal thinking panel, and Operations shows `goal · attempt N`, a live progress bar and visible task rows instead of idle and an empty terminal.
3. **A conversational phrase could become a verification command.** `دستور تست مستقل: اتمام کن` stored `اتمام کن` as `verify_command`. Only executable-like values (known commands, scripts, paths or backticked real commands) are accepted now; displayed, prompted and executed values are normalized without rewriting stored user rows. The live goal from the screenshot now reports no independent verify command.

## Current evidence

| Check | Result | Evidence |
|---|---|---|
| Full pipeline (`scripts/verify.ps1`) | **PASS**, failed `[]`, finished 2026-12-22T09:24:10Z. Steps: backend_tests 650.2 s, python_lint 0.2 s, frontend_build 30.2 s, runtime_verify 32.2 s, voice_live_verify 23.1 s, ui_browser_verify 75 s, ui_v3_browser_verify 56.4 s, mobile_live_verify 47.6 s, electron_browser_verify 12.6 s, installer_silent_install_and_smoke 23.5 s. | `docs/evidence/verify-summary.json` |
| Backend pytest (`pytest backend/tests -q`) | **PASS — 77/77 tests**, exit 0, 650.2 s, one Starlette deprecation warning. Includes 13 tests in `test_025_modes.py` (new live Goal streaming, verification parsing and previous Goal/Cron/references/enhancer tests), 29 regression tests, and the remaining existing suite. | `docs/evidence/backend-tests.txt`, `build/verify-backend-tests.log` |
| New Goal live/verification tests (`test_025_modes.py`) | **PASS — 13/13 tests**: existing 12 Goal/feature tests plus new `test_goal_mode_attempt_streams_live_run_progress_and_visible_tasks` covering real streaming callback, running run+todo+tasks during execution, visible tool steps, completed settled run, Persian prose not treated as shell command and real commands accepted. | `backend/tests/test_025_modes.py` |
| Real OpenCode Goal Mode probe (`build/goal_live_probe_031.py`) | **PASS** — source backend using updated code + copied live database + real `opencode-go/deepseek-v4.1-flash`; goal achieved in **45.2s** (attempt 1 `reached`, 44192 ms); live run captured while running = True, live tasks captured = True; finished run had **8 activity steps**; `hello_goal.txt` = `GOAL_LIVE_OK`; conversational verify phrase sanitized = True. | `docs/evidence/goal-live-opencode-probe.json` |
| Frozen-runtime OpenCode Goal Mode probe (`build/goal_live_probe_frozen_031.py`) | **PASS** — final frozen `neuroforge-studio-runtime.exe` 0.3.1 with copied live database + real OpenCode; goal achieved in **58.8s** (attempt 1 `reached`); live run visible while working = True, live tasks visible = True; finished run had **11 steps**; `hello_goal.txt` = `GOAL_LIVE_OK`; verify phrase sanitized = True. | `docs/evidence/goal-live-opencode-frozen-probe.json` |
| NeuroForge Quality Gate (`neuroforge verify`) | **PASS** — tests executed/passed = True, real browser audit passed = True, static/security scan passed = True; evidence file `studio-0.3.1-final-78386a9e281c.json`. | `docs/evidence/neuroforge-quality-gate-0.3.1.json` |
| Frozen runtime verification (`verify_runtime.py`) | **PASS — 11/11 checks** — frozen version `0.3.1`, Persian `cli plan` JSON, 14-tool MCP stdio + real `analyze`, serve health, bundled engine 0.4.1, MCP command args, static UI/PWA, Vosk + Edge loaded. Runtime exe: **58,404,020 bytes**, SHA-256 `b3e52f018a4cb78579c0d193313fe5ff565fcfcad73c83ea1bb96988452b93b5`. | `docs/evidence/runtime-verification.json` |
| Voice live verification (`verify_voice.py`) | **PASS — 9/9 checks** — Edge TTS → 16 kHz WAV → Vosk HTTP + live WebSocket streaming, Persian/English, concise gist and emotion prosody. | `docs/evidence/voice-verification.json` |
| Main browser E2E (`ui_verify.py`) | **PASS — 68/68 checks** — frozen-runtime browser E2E; 19 screenshots; backend `frozen-runtime`, errors `[]`. | `docs/evidence/ui-verification.json` |
| New browser E2E (`ui_verify_v3.py`) | **PASS — 19/19 checks** — frozen-runtime browser E2E; 7 screenshots including `v3-07-ops-goal-live.png`; checks include live Goal modal task panel bound to a real run, Operations Goal Mode pane showing `goal achieved` instead of idle, and live task rows in the pane; backend `frozen-runtime`, errors `[]`. | `docs/evidence/ui-verification-v3.json`, `docs/screenshots/v3-01…v3-07` |
| Live encrypted mobile relay E2E (`verify_mobile.py`) | **PASS — 13/13 checks** — relay connected, QR pairing, PWA live, only Karen visible, remote command + reply, stale answered question handled, persistent login, pairing gate, revocation. | `docs/evidence/mobile-verification.json` |
| Electron real-browser verification (`verify_electron_browser.py`) | **PASS — 10/10 checks** — clean toolbar, navigation, Back/Forward, fullscreen fill/paint, PNG capture, isolated profile; backend `win-unpacked`. | `docs/evidence/electron-browser-verification.json` |
| Installer artifact | `release/NeuroForge-Studio-Setup-0.3.1.exe` — **160,105,290 bytes**, SHA-256 `f93d2668b9d56900bee6369f5f4f50bf3f256729788d6ba5b5f9f1dc1f5f3645`. Unsigned (SmartScreen may warn). | `release/SHA256SUMS.txt`, `docs/evidence/installer.json` |
| Silent install + installed `--smoke` | **PASS** — `verify.ps1` installed silently (exit 0), smoke exit 0, `ok: true`, bundled runtime, `studio_version: 0.3.1`, 23.5 s, installed exe `build/installed-test/NeuroForge Studio.exe`. The same final installer was then run for a clean live install on F:. | `docs/evidence/installed-smoke.json` |
| Live installed app (`build/live_verify_031.py`) | **PASS** — installed at `F:\Users\10\AppData\Local\Programs\NeuroForge Studio`, registry `DisplayVersion 0.3.1`, health `ok` (`version: 0.3.1`, `neuroforge_version: 0.4.1`), installed runtime matches final build `True`, visible user agents: `Karen`; `trading-bot` preserved; latest Goal Mode record `blocked` with attempt count 3 and sanitized `verify_command` = `''`; doctor `ok: True`, mobile relay connected `True`; references ready: SEO Tools (F:\SEO_TOOLS): 500 files / 1272 chunks; Video Creation Tools (D:\ai-video): 324 files / 1800 chunks; C: temp `_MEI*` count **0**. | `docs/evidence/live-install-verification-0.3.1.json` |

## Live install details

- The final 0.3.1 installer is installed at **F:** `F:\Users\10\AppData\Local\Programs\NeuroForge Studio`; registry `DisplayVersion = 0.3.1`, DisplayIcon on F:. The live app was launched from F: and left running.
- Existing data in `C:\Users\10\AppData\Roaming\neuroforge-studio\data` was preserved and migrated in place: `trading-bot` project, chats, hidden internals, providers, agents, consultant, mobile pairing and references remained. Legacy raw message is still sanitized; `run_todos` and schema tables remain present.
- The previously stuck Goal Mode record from the screenshot (`goal_b36bdeb8e177`) is preserved with status `blocked`, 3 recorded attempts and **no executable verify command** (`verify_command == ""` after sanitization); it was not auto-resumed. Press «ادامه از تلاش ۳» in the Goal modal to continue with the fixed live-run behavior.
- Shared tool folders remain ready for automatic reference use: **SEO Tools (F:\SEO_TOOLS): 500 files / 1272 chunks; Video Creation Tools (D:\ai-video): 324 files / 1800 chunks**. Runtime temp lives under F:; build/QA temp stayed under `D:\NeuroForge-Studio\build\`; C: temp `_MEI*` count is **0**.
- Fresh 0.3.1 Goal Mode behavior was verified separately on the final frozen runtime with a copied database and a temporary project: live run, todo and tool steps were visible during the attempt, the goal achieved in **58.8s**, and the independent verify phrase stayed empty.
- The installer is unsigned (no certificate configured), so SmartScreen may warn.

## Root cause and implementation notes

- **Timeout root cause**: `_execute_goal_attempt` passed `progress=None`; `cli_agents.respond` only used OpenCode live-event streaming with idle timeout when progress was present, so Goal Mode took the non-streaming branch with the provider's 300s hard timeout. The first attempt's partial text was then persisted as both error and summary because `raw_error` was absent and `reply.text` was used as fallback.
- **Live run lifecycle**: `_begin_goal_attempt_run` creates the run with `kind="goal"` and `meta={origin:"goal_mode", goal_id, iteration,...}`, a per-attempt todo, and a main task. `_execute_goal_attempt` wires `on_progress` to `_handle_cli_progress`; `_settle_goal_attempt_run` closes the todo, main task, any remaining activity steps and the run as completed, failed or cancelled. The same run is returned by `/api/runs` and shown by TaskPanel, chat, GoalModal and Operations.
- **Frontend**: `GoalModal` loads runs for `goal.room_id`, listens to `run.updated`, polls while active and renders `عملیات زندهٔ Goal Mode` using the shared TaskPanel with a ticking elapsed clock. `Operations` loads project goals, maps goals to rooms, shows Goal Mode attempt/status pills (never idle while active), hides the empty-room placeholder when work exists, and renders a live progress bar plus recent task rows. CSS added in `v3.css`.
- **Verification command guard**: `goal_support.is_command_like` / `command_or_empty` gate stored and reported commands; `parse_goal_kwargs`, `start_goal`, `_goal_from_row`, `_goal_prompt`, `_goal_loop` and `_goal_report_text` use the normalized value.

## Still not verified here

- Physical microphone/room noise, phone camera/OS share sheet, closed-app Firebase push, public OAuth, real paid provider keys and non-Windows platforms remain outside this headless Windows verification.
- The installer is unsigned (no certificate configured), so Windows SmartScreen may show “Unknown publisher”.
- The real OpenCode probes each verified a short one-attempt goal (44.2s and 57.7s attempt duration, about a minute including launch/checks); multi-hour/multi-attempt Goal Mode behavior is covered by deterministic backend tests (pause/resume, verification failure, time guard, provider error block) rather than a multi-hour real run.
- Goal Mode live streaming requires a streaming-capable CLI (OpenCode). OpenAI-compatible/Ollama/Claude Code/Codex paths still show the live run and todo/steps, but token-level streaming and 20-minute CLI streaming behavior are specific to the OpenCode path.

---

# Previous verification history — 0.3.0

Date: 2026-12-22
Environment: Windows 10.0.19045 x64 (local timezone Iran Standard Time), Node 22.11.0, Python 3.13.3,
Electron 38.8.6, bundled NeuroForge 0.4.1 from `D:\neuroforge`, OpenCode CLI v2.6.6.
All commands ran from `D:\NeuroForge-Studio`; evidence is in `docs/evidence/`, screenshots in
`docs/screenshots/`, full logs in `build/` (gitignored). Runtime/test temp was kept on `D:\NeuroForge-Studio\build\`.

## What was requested for 0.3.0

1. A relentless **Goal Mode** like Infinity Learning that keeps working, testing and iterating for hours until a stated result is reached, instead of surrendering after a while or sending ideas on a fixed timer.
2. A **Cron Job** mode (every day / every few hours perform given tasks).
3. **Reference Sources / Reference Learning** for local tool folders/repos (for example the SEO tools folder and the video-creation tools folder), used automatically as part of learning without the user asking for references.
4. Concurrent handling of several messages: quick questions (for example “where is the project now?”) answered immediately; work added to a todo queue and run afterwards; side additions like “add this feature alongside it” added to the todo flow instead of being lost or waiting behind an earlier answer.
5. A **Tasks** view where each prompt shows its overall todo list, with the live work steps nested underneath it.
6. Use all provided source repos/references.
7. An optional per-agent **Prompt Enhancer** (like the hidden consultant): the user's prompt goes to a chosen AI model, it may ask clarifying questions that the main model answers, then it produces a complete super-prompt that the real work follows. It must list models and show every connected provider; the consultant model picker must also show every connected provider.
8. **Karen full access**: whatever the user can do inside the software, Karen can do too (including activating/controlling Infinity Learning, Goal Mode, schedules, references, settings and agents).

## Summary

| Check | Fresh result | Evidence |
|---|---|---|
| Backend pytest (`pytest backend/tests -q`) | **PASS — 76/76 tests**, exit 0, 803.1 s, one Starlette deprecation warning. Includes 12 new 0.3.0 tests and updated 0.2.x regressions (fresh NeuroForge advisory, MCP env, run todos, Goal Mode, schedules, folders, Prompt Enhancer, Karen parity). | `docs/evidence/backend-tests.txt`, `build/verify-backend-tests.log` |
| New 0.3.0 backend tests (`backend/tests/test_025_modes.py`) | **PASS — 12/12 tests**: run todo vs activity separation; quick status + queue + side-add concurrency with mock model; schedule text parsing/cron/API/due dispatch; folder indexing + automatic reference injection; Prompt Enhancer two-round flow, no-question path, fail-open, provider list & delete guard; Goal Mode achieved only after attempts, pause/resume, independent verification rejection, time guard & report/memory/timeline; Karen planner/actions/approval-gated delete; Karen model-proposed app action execution; fresh real NeuroForge plan+analyze on every model prompt + security scan when relevant with fuller advisory in prompt/task evidence; OpenCode normal runs attach bundled NeuroForge MCP env while preserving existing config/invalid-env safety; Goal Mode prompt includes real NeuroForge report. | `backend/tests/test_025_modes.py`, `build/verify-backend-tests.log` |
| Real OpenCode CLI × bundled NeuroForge MCP probe (`build/mcp_probe_030.py`) | **PASS** — the normal `cli_agents.respond` OpenCode run received the auto-attached `neuroforge` MCP server; the agent actually called `neuroforge_analyze` (completed tool event) and replied with real stats (`MCP_NEUROFORGE_OK`, 1,512 files, 7,781 symbols, 18 routes); 6 stream events. Proves Studio agents can call the real bundled engine directly, not only read the precomputed advisory. | `docs/evidence/neuroforge-mcp-opencode-probe.json` |
| Updated regression tests | **PASS — `test_022_regressions.py`, `test_023_opencode_consultant.py`, `test_024_continuity.py` (29/29)** after updating expectations to the 0.3.0 requirements: all connected providers accepted for consultant, `todowrite` writes `run_todos` while activity stays in `run_tasks`. | `build/pytest-tmp-fix/` |
| Python lint (`ruff check backend scripts packaging`) | **PASS — All checks passed!** | `docs/evidence/ruff.txt` |
| Frontend + mobile PWA build | **PASS** — `tsc --noEmit` + Vite production build; mobile PWA production build copied into `dist/mobile`. | `build/verify-frontend-build.log` |
| Frozen runtime verification (`verify_runtime.py`) | **PASS — 11/11 checks** — frozen version `0.3.0`, Persian `cli plan` JSON, 14-tool MCP stdio + real `analyze`, serve health, bundled engine 0.4.1, MCP command args, static UI/PWA, Vosk + Edge loaded. Runtime exe: **58,398,658 bytes**, SHA-256 `6fe278cc9a2c4435af4190daab9945eb7f0f3fa5f4dfbfa6682847138e554702`. | `docs/evidence/runtime-verification.json` |
| Live voice loop (`verify_voice.py`) | **PASS — 9/9 checks** — Edge TTS → 16 kHz WAV → Vosk HTTP + live WebSocket streaming, Persian/English, concise gist and emotion prosody (28.9 s). | `docs/evidence/voice-verification.json` |
| Regression browser E2E (`ui_verify.py`) | **PASS — 68/68 checks**, 0 console/page errors, 19 screenshots (legacy Workspace, Karen HUD, Operations, AI Hub, connectors, references, browser, mobile QR, voice, Infinity modal, Privacy doctor). | `docs/evidence/ui-verification.json` |
| New 0.3.0 browser E2E (`ui_verify_v3.py`, frozen production runtime) | **PASS — 16/16 checks**, 0 console/page errors, 6 screenshots: per-prompt todo card in chat + Tasks inspector with nested steps; Goal modal started, showed two attempts/evidence and reached “هدف محقق شد”; Cron page created a daily job (09:00) and Run-now reached `dispatched`; folder reference uploaded via UI, indexed to `ready` chunks with folder kind/root path; Prompt Enhancer control appeared alongside consultant, listed the connected provider and discovered model, created an agent with active badge; Task Board page lists prompt todos. | `docs/evidence/ui-verification-v3.json`, `docs/screenshots/v3-01…v3-06` |
| Frozen-runtime OpenCode × NeuroForge MCP probe (`build/frozen_mcp_probe_030.py`) | **PASS** — the final frozen `neuroforge-studio-runtime.exe` was attached as the `neuroforge` MCP server to a real OpenCode CLI run (`OPENCODE_CONFIG_CONTENT`); OpenCode called `neuroforge_analyze` (completed) and replied `FROZEN_MCP_OK file_count=1513 symbol_count=7781` in 17.0 s. Proves the installed/frozen agents can call the real bundled engine directly. | `docs/evidence/neuroforge-mcp-opencode-frozen-probe.json` |
| Live encrypted mobile relay E2E (`verify_mobile.py`) | **PASS — 13/13 checks** — relay connected, QR pairing, PWA live, only Karen visible, remote command + reply, stale answered question handled, persistent login, pairing gate, revocation (54.5 s). | `docs/evidence/mobile-verification.json` |
| Real Electron embedded browser (`verify_electron_browser.py`) | **PASS — 10/10 checks** — clean toolbar, navigation, Back/Forward, fullscreen fill/paint, PNG capture, isolated profile (17.6 s). | `docs/evidence/electron-browser-verification.json` |
| NeuroForge Quality Gate (`neuroforge verify`) | **PASS** — 41 tests across `test_025_modes.py`, `test_022_regressions.py`, `test_023_opencode_consultant.py`, `test_024_continuity.py` exited 0; ruff passed; browser audit passed across 5 viewports (no console/page errors, failed requests or horizontal overflow); static scan 69 medium/low findings, none critical/high/blocking. Evidence file `studio-0.3.0-final-041dac352f16.json`. | `docs/evidence/neuroforge-quality-gate.json` |
| Installer artifact | `release/NeuroForge-Studio-Setup-0.3.0.exe` — **160,099,059 bytes**, SHA-256 `9d047e7120d0411a3385dbf094c1600366b9033e47335cebe5770e65aed22d5b`. Unsigned (SmartScreen may warn). | `release/SHA256SUMS.txt`, `docs/evidence/installer.json` |
| Silent install + installed `--smoke` | **PASS** — `verify.ps1` installed silently to `D:\NeuroForge-Studio\build\installed-test` (exit 0), smoke exit 0, `ok: true`, bundled runtime, `studio_version: 0.3.0`, 97.9 s. The same final installer was then run for a clean live install on F:. | `docs/evidence/installed-smoke.json` |
| Live installed app (`build/live_verify_030.py`) | **PASS** — installed at `F:\Users\10\AppData\Local\Programs\NeuroForge Studio`, registry `DisplayVersion 0.3.0` on F:, installed runtime SHA-256 matches final build, health `ok` (`version: 0.3.0`, `neuroforge_version: 0.4.1`), only Karen visible (`agt_karen`), `trading-bot` project preserved, `Direct: Karen` 54 visible messages (59 visible messages across rooms; 66 raw rows incl. hidden internal), legacy raw message sanitized, existing mobile relay pairing connected (`error: ""`), Karen consultant preserved (`prov-opencode` / `opencode-go/glm-5.4`, 600 tokens, 60 s), doctor `ok: true`, schema migrated in place (new tables + reference columns, 27 runs intact, 289 legacy `run_todos` backfilled), two shared tool folders registered and ready: **SEO Tools (`F:\SEO_TOOLS`: 1,272 chunks / 500 files)** and **Video Creation Tools (`D:\ai-video`: 1,800 chunks / 324 files)**; runtime temp under F, C: temp `_MEI*` count **0**. | `docs/evidence/live-install-verification.json` |
| One-command pipeline (`scripts/verify.ps1`) | **RESULT: PASS**, failed `[]`, finished 2026-12-22T04:19:38Z. Steps: backend_tests 803.1 s, python_lint 0.3 s, frontend_build 32.9 s, runtime_verify 41.7 s, voice_live_verify 28.9 s, ui_browser_verify 100.5 s, ui_v3_browser_verify 66.9 s, mobile_live_verify 54.5 s, electron_browser_verify 17.6 s, installer_artifact, installer_silent_install_and_smoke 97.9 s. | `docs/evidence/verify-summary.json` |

## Root cause and implementation notes

- **Why Karen could not activate Infinity Learning from a live message**: the user's actual message in the live DB was «برات رفرنس ادد کردم و میزارمت رو حالت inifinity learning». The old planner matched the exact substring `infinity`, so the misspelled `inifinity` (extra `i`) fell through to free-form chat and started a long OpenCode CLI run instead of `infinity.start`. 0.3.0 uses a tolerant `INFINITY_RE` (`in[fi]{2,}n[iy]?t+y|…`), accepts start phrasings like «میزارمت رو حالت …», and is covered by a regression test using that exact sentence. Karen also gained deterministic intents plus a validated model-assisted action planner (`_propose_karen_actions`, `app_action_catalog`) with approval-gated destructive actions.
- **Reference automation**: old `reference_context` returned empty when the request had no overlapping keywords and did not mention references. 0.3.0 always injects a compact `[Reference library — automatic part of learning]` overview (title, kind, summary, folder root path) plus top matching chunks and explicit automatic-use instructions; folder references are indexed in place offline with ignore lists and bounded files/chunks.
- **Todo vs steps**: a new `run_todos` table stores each prompt's checklist; `run_tasks` now holds only live activity/plan work. OpenCode `todowrite` snapshots replace `run_todos` rather than destroying activity history. Existing runs are backfilled once (`source='legacy'`) on migration. UI: `TaskPanel`, `RunPlanCard`, Workspace Tasks inspector, and Task Board “Todo هر پرامپت” section.
- **Concurrency**: `_intake_dispatch` answers quick state questions immediately from live data without the heavy model; other requests create a queued run and per-room+agent key queue, with an immediate acknowledgement message and visible todo; side additions are linked via `side_added_to`/`parent_run_id`. Different rooms/agents are not blocked by each other; same room+agent work is serialized to avoid concurrent CLI-session corruption.
- **Why Studio felt weaker than direct NeuroForge use**: the old per-prompt advisory ran only `neuroforge plan` once and injected `compact_plan` truncated to ~700 characters (title-only steps), with a 10-minute stale cache; no `analyze`/`security` evidence reached the model, and OpenCode agents had no NeuroForge MCP tools attached even though Studio only displayed MCP client config snippets. 0.3.0 now runs fresh real `plan` + `analyze` for every model-backed prompt (plus a real `security` scan when security/login/key/token/audit keywords or plan intent apply), injects a richer bounded report (goal, step descriptions, acceptance criteria, risks, missing requirements, architecture/file/symbol/route/test counts, largest files, security findings) as primary evidence, gives Goal Mode attempts the same fresh report, and attaches the bundled NeuroForge MCP server to normal OpenCode runs via merged `OPENCODE_CONFIG_CONTENT` (preserving existing config; invalid env untouched) so the agent can directly call `neuroforge_plan`, `neuroforge_analyze`, `neuroforge_inspect`, `neuroforge_impact`, `neuroforge_verify`, etc. Verified by 3 new backend tests and a live OpenCode CLI probe that called `neuroforge_analyze` and returned real repository stats.
- **Goal Mode**: `goal_runs` persists goal, criteria, optional independent verify command, attempts, evidence, next steps, time guard, session id and status. `_goal_loop` re-prompts the model with previous attempts and reference knowledge; REACHED is accepted only with non-empty evidence and a passing verify command when configured; not-reached/verification failures continue; 3 consecutive provider errors block honestly; genuine BLOCKED reports pause for user action; reaching the time guard pauses honestly without claiming success. Final report goes to chat only on achieved/blocked/stopped/time-limit, and `GOAL_MODE_REPORT.md` is written in the project.
- **Cron Jobs**: `scheduling.py` parses natural language and validates 5-field cron, computes local-timezone next runs, and `StudioStore` handles the SQLite job table, scheduler tick, busy skip, run-now, metadata, `Scheduled Jobs` room and APIs; UI page «زمان‌بندی کارها (Cron Jobs)» and Karen commands.
- **Prompt Enhancer**: optional config per agent, JSON super-prompt flow, main-model clarification answers, fail-open; all connected non-NeuroForge providers allowed for both consultant and enhancer; provider deletion guard includes enhancers; frontend model discovery button and provider/model lists.

## Live installation, data preservation and drive hygiene

- The final installer is installed at **F:** `F:\Users\10\AppData\Local\Programs\NeuroForge Studio`; registry `DisplayVersion = 0.3.0`, DisplayIcon on F:. `verify.ps1`'s silent install step temporarily replaced the old F: copy during its smoke test, so the final 0.3.0 installer was run cleanly to F: after verification; all existing live data on C: remained in place.
- Pre-update live database backup: `D:\NeuroForge-Studio\build\live-backup-0.2.4\studio.db` (4,173,824 bytes: 1 project, 66 raw messages incl. hidden internal notices, 27 runs, 4 reference sources). No live project, chat, agent, provider or reference row was deleted.
- Live data in `C:\Users\10\AppData\Roaming\neuroforge-studio\data` was preserved and migrated in place: 27 runs intact, `run_todos` 289 rows backfilled (`source='legacy'`), new `goal_runs`/`scheduled_jobs` tables and reference `kind`/`root_path`/`meta_json` columns present; 4 existing reference PDFs kept.
- Shared Reference Sources added automatically for the user's tool folders and indexed ready on the live app: **SEO Tools (`F:\SEO_TOOLS`)** — 500 files, 1,272 chunks; **Video Creation Tools (`D:\ai-video`)** — 324 files, 1,800 chunks. With the new automatic library overview, both now enter every model-backed prompt (plus matching chunks) without the user asking.
- Karen remains the only visible, non-deletable user-facing agent; hidden internal Core/Reviewer/Scout are backend only. Her hidden consultant remains enabled (`prov-opencode` / `opencode-go/glm-5.4`), and the optional Prompt Enhancer is left disabled until the user enables it.
- Mobile relay is connected (`error: ""`), existing pairing `pair_2ec8af00b2a16ce31d2a` and PWA URL unchanged. Live app was launched from F: and left running 0.3.0.
- Runtime temp lives under `F:\Users\10\AppData\Local\Programs\NeuroForge Studio\runtime-tmp` (entries `opencode`, `.bun-...dll`, `_MEI...`); all build/QA temp ran under `D:\NeuroForge-Studio\build\...`. C: temp `_MEI*` count is **0**. The installer is unsigned, so SmartScreen may warn.

## Not executed / limitations

- **Goal Mode over literal hours with a paid/external model**: the loop, pause/resume, time guard, independent verify failure, report and memory behavior were verified with deterministic fake attempts and with a local mock HTTP model in the frozen-runtime browser test, not by leaving a real paid model running for hours. Real long-running behavior depends on the configured model/CLI and is constrained by the explicit time guard (6 h default; configurable up to 7 days).
- **Goal quality without a verify command**: when no independent verify command is supplied, acceptance relies on the agent's stated GOAL_SUMMARY/GOAL_EVIDENCE; use an acceptance criterion and verify command for strict acceptance.
- **Prompt Enhancer against paid/cloud providers**: the end-to-end two-round flow and fail-open path were verified with local mock HTTP providers; real OpenCode/Claude Code/Codex enhancer calls use the same auxiliary helper as the consultant but were not re-run against paid accounts. Model discovery still depends on each provider exposing `/models` or the CLI's model command.
- **Scheduled job natural wall-clock wait over days**: due-dispatch, interval/daily/weekly/cron next-run computation, run-now, busy skip and disabling were tested; the live installed app's background scheduler thread was not left waiting for a multi-hour wall-clock occurrence. Daily/weekly times use the computer's local timezone (Iran Standard Time here).
- **Direct MCP tool calling is attached for OpenCode CLI runs**: Claude Code, Codex and HTTP chat providers still receive the same fresh full NeuroForge plan+analyze(+security) report and tool instructions, but only OpenCode gets the automatic `neuroforge` MCP server entry (verified live); direct MCP attachment for other CLI kinds/HTTP function calling was not implemented in 0.3.0.
- **Physical device limits unchanged**: headless environment does not verify a physical microphone/room noise, physical phone camera/OS share sheet, closed-app Firebase push, public OAuth, real paid provider keys, or non-Windows platforms.
- **Voice model replacement**: STT remains local Vosk small models in 0.3.0; the earlier investigation of Whisper Persian v6 / Nemotron streaming remains a separate pending choice and was not installed or benchmarked here.

---

# Previous version — NeuroForge Studio 0.2.4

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
