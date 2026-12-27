# Changelog

All notable changes to NeuroForge Studio Beta are documented here. The bundled
NeuroForge engine is the v2 ICM workspace engine (`2.0.0-beta.1`); see
`runtime/runtime.lock.json`.

## [Unreleased] - 2026-12-27 (Room agents: Edit Room checkboxes and room-scoped Active Agents)

- **Team agents restored to rooms**: the `startup` room under `Neuroforge-Studio-landing` had only Karen in `room_agents` even though all 8 team agents had worked there (older builds broadcast to everyone and a later migration replaced the internal-only roster with Karen alone). A one-time, idempotent startup migration (`migration_room_agents_from_participation_v1`) now adds user-facing agents who authored messages in non-personal rooms; internal advisory agents and personal/Direct rooms stay untouched, and the marker keeps later deliberate removals from being undone. Explicit team delegation in a team/task room now also enrolls the assigned workers in that room, while single @mentions and personal chats remain run-scoped and do not change membership.
- **Active Agents panel now follows the selected room**: the right inspector previously listed every agent in the app for every room. It now shows only the active room's agents, with a count badge beside "Active Agents", a room-scoped count on the Agents tab and a `Room: <name>` line (or `All agents` on the welcome screen); the list refreshes after Edit Room saves and on live `rooms.changed` events. Empty rooms show 0 and a hint.
- **Verification**: full backend suite **203 passed, exit 0**; new `test_046_room_agent_membership.py` (2 tests) covers the upgrade backfill, one-time marker, explicit team enrollment and the @mention/personal-room non-mutation contract; new `scripts/ui_verify_room_agents.py` passes **16/16** (room counts 3 -> 1 -> 2 -> 0 -> 3, rows, scope, Edit Room prefill and post-save inspector update). `ui_verify_room_edit.py` 14/14, `ui_verify_scroll.py` 5/5, `ui_verify_v9.py` 8/8 with 0 contrast findings, anti-slop PASS (0 HIGH, 61 medium), ruff clean, `tsc --noEmit` clean.
- **Installed build**: runtime and renderer rebuilt; installer `788,191,434` bytes, sha256 `b533360b...d64791ba0`, installed silently in 160.8 s. Installed app launched on live data: startup room migrated from 1 to 9 members (Karen + 8 team agents), usage totals preserved, no new backend error; read-only Playwright against the live installed app passed 9/9 checks (Active Agents panel 9 for startup, 1 for Goal Mode, Edit Room all 9 checked). Details in `docs/DEC27_BUGFIX_AND_ANTISLOP.md`.

## [Unreleased] - 2026-12-27 (Workspace room editing: rename, category, add/remove agents)

- **Rooms now have an Edit button in Workspace**: each project room row has a pencil button (next to delete) and the active chat header has an edit icon. The "ویرایش اتاق" modal pre-fills room name, type, category and current agents; you can rename the room, change its category/type and tick/untick agents to add or remove them before saving. Saving validates a non-empty name, calls `PATCH /api/rooms/{id}` + `POST /api/rooms/{id}/agents` (existing backend APIs) and refreshes the sidebar, category group, header name and agent count. Previously only the separate SharedChat page had room settings; Workspace had create/delete only.
- **Verification**: new `scripts/ui_verify_room_edit.py` **14/14 PASS** on the repo build and installed renderer assets (failed before the fix because edit controls were missing); `ui_verify_v9.py` 8/8 with 0 contrast findings, `ui_verify_scroll.py` 5/5, anti-slop audit PASS (0 HIGH, 61 medium), ruff clean.
- **Installed build**: installer rebuilt (`788,191,292` bytes, sha256 `2fc304f4...e9adef`), installed silently in 156 s; installed CSS/JS hashes match the repo build; installed app launched on live data (`/api/health` ok, `/api/dashboard` 200, usage totals preserved). Details in `docs/DEC27_BUGFIX_AND_ANTISLOP.md`.

## [Unreleased] - 2026-12-27 (Chat room scroll jump fixed)

- **No more scroll down then jump back up on room open**: `.nf-chatstream` no longer uses `scroll-behavior: smooth`, and programmatic scrolls in `ChatStream.tsx` are flagged so `handleScroll()` cannot mistake them for the user scrolling to the top and auto-load an older page. Opening a room now lands directly at the latest message with 30 rows and zero animation frames; manual scroll-up to the top still loads older messages and preserves the reading anchor.
- **Regression script**: `scripts/ui_verify_scroll.py` records `scrollTop`/row count per animation frame for Long, Short and Medium rooms, 5/5 PASS after the fix (3 failures before) and 5/5 against installed renderer assets. `ui_verify_v9.py` 8/8, anti-slop audit PASS (0 HIGH, 61 medium), frontend build clean.
- **Installed build**: installer rebuilt (`788,191,189` bytes, sha256 `916f0a18...071297f`), installed silently in 177.3 s, installed CSS/JS hashes match the repo build, installed app launched on live data (`/api/health` ok, `/api/dashboard` 200, usage totals preserved). Details in `docs/DEC27_BUGFIX_AND_ANTISLOP.md`.

## [Unreleased] - 2026-12-27 (Startup fix on existing databases)

- **Installed app opens again on the live database**: the Dec-27 schema script tried to create `idx_usage_room ON provider_usage(room_id, created_at)` before the migration added those columns, so an existing `provider_usage` table crashed runtime startup with `sqlite3.OperationalError: no such column: room_id` and Electron showed `ECONNREFUSED`. The index is now created only after the column migration in `_migrate_schema()`; fresh and legacy databases both start cleanly.
- **Regression coverage**: `backend/tests/test_045_legacy_usage_migration.py` (pre-room-usage DB migration + old rows preserved + new per-room usage + idempotent reopen). Full backend suite **201 passed, exit 0**, ruff clean.
- **Verified installed app**: rebuilt runtime + installer (`788,190,853` bytes, sha256 `3bbb352c...f93458e`) installed and launched on the real live data; `/api/health` ok, `/api/usage` 200 (`423,630` tokens / `496` cached / `99` requests preserved), `/api/dashboard` 200, `provider_usage` migrated to 10 columns with `idx_usage_room`, integrity ok. `verify_runtime.py` 19/19. Details in `docs/DEC27_BUGFIX_AND_ANTISLOP.md`.

## [Unreleased] - 2026-12-27 (No broadcast by default, Karen edits, Goal guard, real room tokens/cache, anti-slop)

- **One lead by default; team only on explicit request**: default `recipient_id="all"` now wakes only the room lead (Karen if present, else first active member); named agents answer only when mentioned; explicit team phrasing (`با تیم`, `چند ایجنتی`, `همهٔ ایجنت‌ها`, `multi-agent`, `use the whole team`, …) fans out to the team. Model `team` plans are downgraded to `work` without that explicit request, so adding agents to a project never broadcasts every message to all of them.
- **Karen can edit code herself**: the tool-less fast lane no longer handles edit/work commands (`بردار`, `عوض کن`, `درست کن`, `remove`, `fix`, …) and drops refusal-style replies (`NEEDS_WORK`, "only for quick answers", "can't edit files"); planner `answer` mode is upgraded to `work` for project edits. The 13:58 live refusal came from the fast lane, not from the model planner.
- **Goal Mode is explicit-only**: `goal.*` actions from any model are dropped unless the current message explicitly asks for Goal Mode (or the Goal Mode button is used); executor refuses implicit `goal.start`; chat-started goals always run in the dedicated Goal Mode room, never the current chat, so later messages are ordinary turns.
- **Real per-room token accounting + cache hit rate**: OpenCode `step_finish` input/output/reasoning/cache read/write are normalized (`prompt = input + cache.read + cache.write`) and recorded with `room_id`/`agent_id` (DB migration adds columns + index). Estimates are only used and labelled when the CLI reports nothing. `usage_summary` exposes per-room and overall totals + `cache_hit_percent`; `context_usage` uses the last measured request input as context size. Resumed OpenCode sessions receive a small delta prompt (new references/advisory/message only), keeping the cached prefix stable instead of duplicating history/memory.
- **Usage UI**: header chip shows this room's tokens + cached %; popover shows this room, all rooms, per-room list and providers; AI Hub has a total usage card. Verified with seeded measured usage: room `1.1K tokens · 90% cached`, overall `1.3K`, `75% cached`.
- **Readable dark/light UI + anti-slop**: dark overrides for agent rows, agent context menu, inspector headings, provider notes and usage chip labels; light-theme secondary text/rail/tree/composer contrast fixed; 18 static contrast HIGH findings + mobile zoom-blocking viewport fixed. Anti-slop rendered contrast scan on Workspace + AI Hub (dark + light) reports 0 findings; static audit PASS (0 HIGH, 61 medium advisories).
- **NeuroForge v2 NF-24 anti-slop integration**: MIT anti-slop rulebook (`miqdadbadjuber/anti-slop`, Miqdad Badjuber) vendored unchanged under `D:\NeuroForge-v2\23_anti_slop\vendor\anti-slop\` with README + THIRD_PARTY_NOTICES credit; new `neuroforge antislop audit|rules|status` CLI + `antislop` MCP tool (35 tools), planner route `NF-24`, deterministic AS-01..AS-09 rules mapped to upstream R-rules, browser-evidence ingestion and PASS/FAIL gate writing `.neuroforge/antislop/`.
- **OpenBot routing on NeuroForge v2**: global + workspace `AGENTS.md` and the local `neuroforge` skill now call `D:\NeuroForge-v2\.venv\Scripts\python.exe -X utf8 -m neuroforge`; a working `D:\NeuroForge-v2\.venv` was created; Studio `AGENTS.md` points at `D:\NeuroForge-v2`.
- **Verification**: NeuroForge v2 full pytest **100 passed** (plus validate_map/links/walk PASS); anti-slop audit on Studio **PASS** with browser evidence (0 HIGH, 61 medium, 60 UI files, 0 rendered contrast findings); UI E2E `ui_verify_v9.py` **8/8**; full backend suite **200 tests passed** (exit 0); Studio CLI scenarios **41/41**; frozen runtime `verify_runtime.py` **19/19** (MCP 35 tools incl. anti-slop); installer rebuilt (**788,190,328 bytes**, sha256 `223c619c...bf881`), installed silently (195.8 s), installed runtime `studio scenario core` **11/11**, installed Electron browser verify **10/10**, installed renderer/mobile match the new build. Details: `docs/DEC27_BUGFIX_AND_ANTISLOP.md`.

## [Unreleased] - 2026-12-26 (Run isolation, real stop, project-creation guard, UI responsiveness)

- **Studio never wakes the user's shared OpenCode service**: the Usage widget's `opencode stats --days 30 --json` call is gone (it could make the OpenCode CLI recover/restart the default background service and resume old busy sessions from other projects, e.g. the runaway trading-bot MetaTrader loops). `opencode models` runs with `--standalone`.
- **Stop means stop**: cancelling or timing out an OpenCode run interrupts its session inside Studio's own OpenCode server (`POST /api/session/{id}/interrupt`) in addition to killing the CLI process tree; Claude Code and Codex runs die with the same tree kill. Backend shutdown cancels all runs, interrupts active sessions and kills the warm server tree; a stale server from a crashed backend is reaped on the next start.
- **Projects only from Karen's personal chat**: `project.create` is refused inside project rooms (model-planned, deterministic and executor paths). The turn planner state now includes a digest of project-room chats (`project_chats`) so Karen knows what happened in projects while talking in her personal chat.
- **UI stays responsive while agents work**: WebSocket-driven refreshes are coalesced per kind (at most one request per window plus one trailing refresh) instead of firing several requests per event.

## [Unreleased] - 2026-12-26 (AI-first control plane, rename, personal chats, Persian rendering, Studio CLI)

- **Karen's model decides, the app only executes**: every Karen turn first asks the connected model what the message needs (`actions`, `ask`, `answer`, `work`, `team`); the app validates that decision and runs it, and never invents one. A run task shows the decision ("تصمیم‌گیری کارن با مدل"). With no model connected, or an unusable answer, the deterministic planner handles the message exactly as before (`STUDIO_KAREN_AI_FIRST=0` forces the old path).
- **The guards stay deterministic**: only whitelisted catalog actions run, `sanitize_args` refuses a location/phrase/generic word as a project name, destructive actions still need an approval card, and team size stays capped.
- **Rename works after creation**: in chat (a direct `project.update` action, no team card), from the Projects page (edit dialog) and from the Workspace sidebar (pencil button). The executor resolves the project by id or name and rejects locations and sentence fragments as names.
- **Personal chats are global**: one personal chat per agent lives in a hidden system project ("چت‌های شخصی") and no longer appears under any project. Duplicate personal chats are merged in one transaction after a timestamped database backup; `GET /api/direct-rooms` lists them and the mobile snapshot still shows them.
- **Persian text renders correctly**: the terminal engine prints ASCII only (xterm cannot reorder right-to-left text) and the Persian hint is HTML (`dir="rtl"`, Latin commands isolated in `<code dir="ltr">`); paths and commands inside chat messages are isolated left-to-right.
- **Studio CLI**: `python -m studio_backend studio ...` drives the real app (in-process server, HTTP/WebSocket client) on an isolated data directory; `studio scenario` runs six end-to-end scenarios against a scripted model stub and `studio plan` shows what the model would decide without executing anything.
- **Verification**: backend **183 tests PASS** (exit 0), ruff clean; Studio CLI scenarios **40/40**; browser E2E `ui_verify_v8.py` **15/15**, `ui_verify_v7.py` **10/10**, `ui_verify_v6.py` **36/36**, `ui_verify_v5.py` **42/42**, `ui_verify_v4.py` **19/20** (one borderline timing check); frozen runtime rebuilt from `D:\NeuroForge-v2`, installer rebuilt (787,884,524 bytes, sha256 `46906898...cab26b`), silently installed over the existing per-user install, `--smoke` ok, installed Electron browser verify **9/10** (the first-run language chooser covers the page in the isolated verification profile), installed runtime `studio scenario core` **11/11**; the live database was not written by this round. Details: `docs/DEC25_MEGA_ROUND_2.md`.

## [Unreleased] - 2026-12-26 (Status truth, Operations, chat-open, path/name, startup, co-work)

- **Agents no longer lie about working**: a run left `running` by an earlier session kept Karen "working" forever. Runs are now tracked by their owning worker thread; start-up recovery closes interrupted runs/tasks/team assignments and idles stale agents, an in-session watchdog closes runs whose worker is gone, and status views only trust live `running`/`queued` runs (waiting for user input no longer shows agents as working).
- **Operations shows live work**: always-visible live strip with active runs and progress, agent states refreshed on events, `queued` runs counted as live, and each working agent shows its current task.
- **Chat opens during work**: opening a room no longer cancels itself when live events change state, falls back to fetching the room from the backend, and reports an error instead of doing nothing.
- **A location answer is never a project name**: "تو درایو D" / "D:\" is kept as the target location (executor guard, catalog sanitation for model plans, planner rules, clarify resume) and the parser no longer turns a plain answer word into a path.
- **Start-up cut from about a minute to ~11 s**: the frozen runtime is a PyInstaller onedir build (no per-launch extraction; `--version` 21.2 s -> 1.14 s). Electron, packaging and all verification scripts resolve both layouts.
- **Co-work**: workers end with a `RESULT/FILES/CHECKS/BLOCKER` block, a failed part is retried once with the failure as feedback, and the lead verifies each result before answering.
- **Packaging**: `win.signAndEditExecutable: false` + `scripts/after_pack_resources.js` (retried resource edit) because electron-builder's own step intermittently failed on the freshly written executable.
- **Verification**: backend **151 tests PASS** (exit 0), ruff clean; UI v7 **10/10**, v6 **36/36**, v5 **42/42** (frozen onedir runtime), v4 **20/20**; `verify_runtime` 18/18, frozen voice 3/3; installer rebuilt (787,802,078 bytes, sha256 `acb60035...cd738913`), silently installed, `--smoke` ok in 11.2 s, installed Electron **10/10**; NeuroForge Quality Gate **PASS**. Details: `docs/DEC25_MEGA_ROUND_2.md`.

## [Unreleased] - 2026-12-25 (Follow-up fixes)

- **Chat routing fixed**: agent-activity reports are limited to explicit agent/team questions; «امروز چه خبر بوده؟» and any non-programming/general question go through a fast general-chat lane instead of the agent report or NeuroForge advisory. New `news.py` fetches fresh headlines from Google News RSS with localized fallback feeds (BBC Persian/Euronews فارسی/BBC/NPR), extracts topic queries, returns a readable source-linked digest without a model or a short untrusted-headline-based summary with an HTTP model, and reports network failure honestly (`news-answer` / `news-unavailable`).
- **Project/folder requests fixed**: «یه پوشه بساز … پروژه جدید … درایو D» becomes a new project on the requested drive instead of a folder inside the current project; generic/verb phrases are not used as names, missing names are asked and resumed; explicit subfolder requests still work; deterministic project/folder/stop actions skip the NeuroForge v2 advisory.
- **Stopped means stopped**: `cancel_run` immediately marks run/tasks/team assignments cancelled and agents idle (no more «در حال کار…» after stop); chat «متوقفش کن / ادامه نده» targets the previous active run rather than the stop request itself; Team activity card shows cancelled state.
- **Personal chats outside projects**: Projects sidebar no longer nests Direct/personal rooms under projects; a top-level «چت‌های شخصی / Direct chats» section lists them once.
- **Fullscreen + graph polish**: Electron-shell fullscreen code page starts below the 36 px titlebar with header buttons visible; Graph page keeps an in-memory cache and shows cached nodes instantly on reopen while checking the backend quietly in the background (loading text «در حال بارگذاری…» instead of «در حال ساخت…» on cached opens).
- **Verification**: backend **143 tests PASS** (exit 0, `test_034_mega_round.py` now 17 tests), ruff clean; UI v6 **36/36**, v5 **42/42** source+frozen, v4 **20/20**, installed Electron **10/10**; runtime `verify_runtime` 18/18 and frozen voice 3/3 (`faster-whisper-small`, 10.1 s); runtime rebuilt (740,484,791 bytes, sha256 `756dcdd4…0982ff3`), installer rebuilt (842,089,008 bytes, sha256 `50d5fa5b…fe88f995`), silently installed and `--smoke` ok; live DB unchanged during verification. Details: `docs/DEC25_MEGA_ROUND_2.md`.

## [Unreleased] - 2026-12-25 (Mega Round 2)

- **Real concurrent multi-agent work**: every active specialist joins a substantive team request (up to `STUDIO_TEAM_MAX_WORKERS`, default 8), runs in parallel via `ThreadPoolExecutor`/`as_completed`, updates live team assignment state, posts start/done messages, and Karen supervises failures and synthesizes results; agent statuses reconcile from active runs/tasks/assignments while preserving terminal states (`done`) across Workspace, Operations, Agents and chat. Chat shows a live Team activity card; a single explicit `@specialist` stays a direct collaboration.
- **Fast-chat pre-filter**: greetings, ordinary chat, status and agent-activity questions bypass the NeuroForge v2 advisory; "امروز چه خبر بوده؟"-style reports are answered instantly from the Studio DB with no model call, while code/file questions still get the advisory.
- **Workspace UX**: room click no longer switches the sidebar away from Projects; right-click on sidebar agent cards opens edit/open menu; new `NumberInput` allows clearing/typing digits freely and clamps only on blur/Enter (consultant/prompt-enhancer max tokens, goal/schedule numbers); completed-run todo `<details>` stay open in the Tasks inspector.
- **NCE**: nested file tree indentation and per-extension colored icons; viewport-fit internal editor scroll; true fullscreen; dark readable CodeMirror autocomplete/lint/search tooltips; framework-aware intelligence for Django/Flask/FastAPI/React/Next/Vue/Express/Laravel/Tailwind (`/nce/intelligence`); structured readable toolchain assistant blocks/commands; whole-project Python pdb debug mode (`run_id`/`custom_command`, stop/debug commands).
- **Terminal**: new `ProjectShell` real project shell with Windows-friendly built-ins (`ls/dir`, `cd`, `pwd`, `cat/type`, `clear/cls`, `help`, `exit`), selected project interpreter for `python`, and `Ctrl+C` terminating the running process tree (verified stopping `python server.py` in ~0.4 s and returning the prompt).
- **GitFlow**: connect/change GitHub remote by URL, create GitHub repo via official API (token-gated, honest errors, never auto-pushes), commit ALL dirty files explicitly (`git add -A`) with confirmation preview, assistant plans (`connect_github_plan`, `create_github_repo_plan`, `commit_all_plan`, etc.) executable from the UI after confirmation, and free-form arbitrary questions answered from live repo state plus auxiliary model when configured.
- **i18n**: Persian default plus English, Arabic, Turkish, Russian, Hindi; first-run language chooser; switcher in Workspace/topbar/AI Hub settings; persisted locally and in backend settings `ui_language`; AI reply language stays unconstrained.
- **Graph**: cached graph build per file signature (`.neuroforge/graph/studio_cache.json`); first open builds, reopen uses `--no-build` cache, rebuilds only after project file changes or manual rebuild; queued project-switch loads; zero-edge graphs render isolated nodes on a padded grid inside the canvas.
- **Voice**: default bundled `faster-whisper-small` (better accuracy) with tuned decoding; optional background `large-v3-turbo` download into app data with progress/status fields and explicit override; offline bundled base+small remain available.
- **Verification**: full backend suite **139 tests PASS** (includes new `test_034_mega_round.py`), ruff clean; new browser E2E `ui_verify_v6.py` **34/34 PASS**; `ui_verify_v5.py` **42/42 PASS** source and frozen; `ui_verify_v4.py` **20/20 PASS**; installed Electron browser verify **10/10 PASS**; frozen runtime `verify_runtime.py` ok and `frozen-voice-whisper.json` **3/3 PASS** (`faster-whisper-small`, 13.31 s); runtime rebuilt (706.2 MB, sha256 `d6fea198…1ac49dd`), installer rebuilt (842,069,476 bytes, sha256 `3aeb56f2…8ed2f31b`), silently installed and `--smoke` ok; live DB untouched. Full report: `docs/DEC25_MEGA_ROUND_2.md`.

## [Unreleased] - 2026-12-25

- **NeuroForge v2 engine updated to `e4c60f1`** (pushed to `parham6464/neuroforge-v2`): **CEI Design Diversity Engine + anti-generic fingerprint** (`8df3496`: six distinct art directions with layout+palette diversity, owner-confirmed recommendation, generic-AI tells, cross-project overlap audit, visual verification stays `not_performed`), **GVEI `NF-22`** (`561b8ac`: visual intent, references by role, per-project `GAME_VISUAL_BIBLE`, Godot/Unreal/Unity detection, cheap-first plans, evidence-gated validation), **GPCI `NF-23`** (`ae36283`: genre/platform-aware product completeness matrix without a universal checklist, menu-only ≠ implemented, static ≠ verified, dependencies before settings, `GAME_PRODUCT_REQUIREMENTS`), and **QEP Quality Equivalence Principle** (`e4c60f1`: cross-cutting policy — workload-invariant per-task quality contract with identical fingerprint for the same task alone or in a 1000-task plan, dependency/conflict-aware batching, capacity-safe pause, evidence-based completion states, drift detection, handoff/resume, multi-agent review). Frozen runtime exposes **34 MCP tools**, 24 routes and 23 domain folders; engine tests 95/95, ruff clean, map validation PASS.
- **Chat memory is now visible**: memory tool calls (`record_decision`, `memory_search`, Studio `memory.*`) map to clear activity labels; when an OpenCode/Karen agent saves to memory a persisted chat activity message appears — `🧠 حافظه ذخیره شد / Memory saved: <title>` — with a clickable **Memory saved** chip. A new **memory viewer modal** (opened from the chip or the brain button in the composer) shows both NeuroForge project memory (`.neuroforge/memory` ADRs/lessons/sessions/notes) and the Studio vault, with search across both; the Memory page also lists NeuroForge project memory docs. Backend: `GET /api/memory/overview`, `GET /api/projects/{id}/memory/neuroforge`.
- **NCE Code Environment** (`Code` rail page): CodeMirror 6 editor with syntax highlighting for Python/JS/TS/HTML/CSS/JSON/Markdown/YAML/SQL/XML/C++/Java/PHP/Rust/Go/Shell/PowerShell/Ruby/Lua/TOML/Docker, autocomplete, bracket matching, folding, multi-cursor, find/replace (Ctrl+F), line numbers + active-line, Ctrl+S; file tree with create file/folder, rename/move, delete (confirm), filter; tabs with dirty indicators; split editor; Python AST diagnostics (problems list, click to jump), formatter, definition/references lookup; real shell terminal (xterm.js + WebSocket to project folder); run configurations with streamed output + stop + custom command; Python `pdb` debug panel (breakpoints, arguments, Continue/Step over/into/out, Where, Locals, custom command, quit); toolchain tab (project-first detection, policy flags `auto-install off`/`PATH changes off`, missing-tool guidance, manual override saved per project, toolchain assistant); AI panel proposes unified diff and only changes the editor buffer after **Apply**, writing to disk only on **Save**.
- **GFI GitFlow Intelligence** (`Git` rail page): Simple/Pro modes + searchable learning glossary; overview with branch/ahead/behind/dirty/stash summary; commit and stash with inline confirmation preview bar for every mutating operation; branches (create/switch/delete), compare with file stats, merge preview via `git merge-tree` (conflict list), merge; history with Revert and Reset-with-backup; file diff, restore file, blame; contributors; GitHub Pull Requests (token via Env Vault, graceful message when unavailable); plain-language Git assistant. Real git CLI only — no force-push or history rewriting.
- **Pending attachment previews**: the composer now shows thumbnail cards for selected files before sending (image thumbnails, video poster with play badge, audio/file cards with type + size), a large remove button per card, click-to-open lightbox for images (toggle zoom)/videos/audio, and opens/downloads other files; sent attachments keep the existing full preview list.
- **Voice record-then-transcribe**: `useVoice` no longer streams partials over a WebSocket; it records the full clip in the background and after stopping uploads the complete merged 16 kHz WAV to `/api/voice/transcribe`. The frozen runtime now **bundles faster-whisper models** (`base` fast default + `small` higher accuracy selectable with `STUDIO_WHISPER_MODEL=small`) inside the executable (`_MEIPASS/models`, loaded int8 on CPU, no GPU/paid service; self-contained, no `D:\ai-video` runtime path). Runtime exe is ~706.1 MB with both models. **Frozen speech fix**: bundled the modern MSVC++ runtime (System32 14.4x) inside the executable because an old `MSVCP140.dll` (14.16 from a JDK 11 `bin` folder on PATH) made `ctranslate2` crash when loading the model inside the frozen runtime; after bundling, real transcription works directly from the frozen runtime (`faster-whisper-base`, 4.46 s for the 10 s sample, model loaded from `_MEIPASS`, no external path). Vosk remains a fallback.
- **Verification**: frozen runtime `verify_runtime.py` **18/18 PASS** (34 MCP tools incl. live `gvei`/`gpci`/`qep` calls, `voice_whisper_bundled` with `faster-whisper-base` from `_MEIPASS`), `scripts/verify_frozen_voice.py` **3/3 PASS** (`docs/evidence/frozen-voice-whisper.json`: real 10 s speech sample transcribed by the frozen runtime with the bundled model in 4.46 s, engine `faster-whisper-base`, no external path), browser E2E v4 **20/20** and new v5 **42/42** PASS in source and frozen modes (`docs/evidence/ui-verification-v4.json`, `ui-verification-v5.json`, screenshots `v5-01..10`), targeted backend tests for graph/git, NCE/GFI and memory **12/12 PASS**, full backend suite **PASS (exit 0)** with updated MCP-tool-count and whisper-status tests.

## [Unreleased] - 2026-12-24

- **Continuation flow fix**: «ادامه بده»/continue now posts a persisted immediate start message (idempotent `continuation-ack`) before the NeuroForge advisory/model call; NeuroForge v2 plans the reconstructed original task + previous state/failed steps (including chained continues) instead of the bare command; Karen, OpenCode and regular providers share the continuation prompt/cleanup; leading "I'll continue by checking…" preambles are stripped from final replies (`stripped_continuation_preamble`); OpenCode text parts keep paragraph breaks. Verified **99/99 backend tests**, frozen-runtime continuation E2E **19/19**, installed live app **18/18** with live DB hash unchanged, runtime 14/14, UI 68/68 + 19/19 + 21/21, mobile 18/18, Electron 10/10, NeuroForge Quality Gate **PASS**. See `docs/DEC24_CONTINUATION_FIX.md`.
- **NeuroForge v2 ERE runtime**: bundled engine updated to `fb461a2b494e3c7b9932d884da1812f3920d6ee9` with Evolution & Release Engineering (`ere` CLI, MCP tool, planner block, impact key, workspace `17_evolution_release_engineering/`); frozen MCP now exposes 19 tools.
- **Full Studio mobile PWA**: rewritten shell with Chat, Agents (personal chats/subagents/model edit), Projects/rooms (create/edit/delete), Files tree/preview, Tasks/runs + board, Goals, Activity, Schedules, Memory, References, AI Hub, Connectors, Workflows/Benchmarks, Privacy/Audit, Infinity Learning and Studio Browser; image paste/upload, attachment preview/zoom/download, mention autocomplete, encrypted pairing/revocation preserved. Hosted site replaced with the full build.
- **Workspace UX**: theme-aware Electron titlebar overlay, Agents/Projects sidebar tabs with search/recent chats, clickable agent chat pages, room delete with confirmation, hierarchical Files tree, lazy history paging (`limit=30` + `before` cursor with scroll preservation), image zoom + real download route, composer paste/undo/redo/mentions, `Ctrl+K` command palette, live Tasks badge/Goal progress, subagent parent selector and consultant cap 10,000.
- **Agents/subagents/autonomy**: per-message concurrent dispatch (no queue/ack), run-scoped `@Agent` collaboration without room mutation, background two-round subagent huddle plus lead sync/cleanup hidden messages, independent provider/model for agents/subagents, Karen create/edit agent/subagent and delete-room planner intents, Goal Mode status explanations and exception recovery with latest-goal selection.
- **Tests/hygiene**: hermetic test vault double, 6 new upgrade regression tests, updated concurrency/MCP-count tests, new 21-check `ui_verify_upgrade.py`, 18-check full mobile E2E, repaired hierarchical tree toggle. Full backend **92/92 PASS**, runtime **14/14**, main UI **68/68**, v3 **19/19**, upgrade **21/21**, mobile **18/18**, Electron **10/10**, installed live **19/19** with live DB hash/stats unchanged; installers rebuilt/installed. See `docs/DEC24_UX_AUTONOMY_ERE.md`.

## [Unreleased] - 2026-12-23

- **Autonomy and resilience**: strip NUL/control bytes from reference extraction, prompt context and Windows process args; use word-boundary Persian/English planner intent matching and reject ratio paths; fall back to the real agent when a safe shortcut fails (security blocks remain nonrecoverable); turn unexpected dispatch exceptions into friendly user text while keeping raw causes in evidence/audit.
- **Long chat continuation**: normal OpenCode chat gets a 6-hour turn budget, 30-minute idle window and up to 4 automatic session-reusing continuations instead of stopping after 20 minutes or asking the user to type «ادامه بده».
- **Goal Resume crash fix**: normalize wrapped/direct goal API responses and guard `attempts`; add a top-level recoverable `ErrorBoundary` so a render error cannot blank the app.
- **Readable dark UI**: dark theme by default with a persisted sidebar toggle; readable 15.5px/weight-500 chat Markdown and stronger hierarchy; OpenCode-style answer prompt in `reply_style.py`; dark Electron window/background and `color-scheme`.
- **Attachments**: in-app preview modal for text/Markdown/images/PDF/audio/video plus blob download with the original filename; CSP permits blob frames/images and Electron maps downloads to the Downloads folder.
- **Verification**: full backend suite **86/86 PASS** in both Beta and stable (exit 0), ruff clean, runtime 11/11, main browser E2E 68/68, Goal Mode/v3 E2E 19/19, focused new-feature UI 10/10, installed live app 18/18 on both Beta and stable; fresh installers and smoke PASS. See `docs/DEC23_AUTONOMY_UI_FIX.md`.

## [2.0.0-beta.1] - 2026-12-22

- **NeuroForge v2 engine integration**: the bundled runtime now ships the NeuroForge v2 ICM workspace (`MAP.md`, `AGENTS.md`, 13 numbered contract folders, 11 cited corpus cards, 10 product-domain packs, templates, `.xlsx` matrices) and its dependency-free deterministic runtime. `plan`, `analyze`, `security`, `verify`, `impact`, `deps`, `assist`, `memory`, missions and the 14 MCP tools keep the Studio bridge contract; `plan` now returns route cards, blueprint steps, domain requirements and an honest INCOMPLETE gate; `analyze` returns fresh deterministic index stats plus `stats` compatibility.
- **Separate Beta product**: product name `NeuroForge Studio Beta`, app ID `ai.neuroforge.studio.beta`, executable `NeuroForge Studio Beta.exe`, installer `NeuroForge-Studio-Beta-Setup-2.0.0-beta.1.exe`, installer/shortcut/uninstall display name, AppUserModelId, user data folder `%APPDATA%\NeuroForgeStudioBeta`, Vault prefix `NeuroForgeStudioBeta/provider/`, beta voice-model folder and beta runtime temp. Stable Studio data and install remain side by side.
- **UI and docs branding**: title, workspace welcome, rail labels, mobile strings, about dialog, API title/health service, version fallbacks and packaging metadata updated to Beta 2.0.0-beta.1.
- **Engine-facing fix**: Operations now loads rooms, runs and goals together so a completed Goal Mode run displays its goal status (`goal achieved`) immediately instead of briefly flashing plain `completed`; the browser verification waits for the task panel to load.
- **Compatibility verified**: all 77 inherited Studio backend tests pass against D:\NeuroForge-v2; frozen runtime produces desktop + mobile PWA builds; runtime verification, live voice, 68-check browser E2E, 19-check v3 browser E2E and 13-check live mobile relay E2E pass.

## [0.3.1] - 2026-12-22

- Goal Mode live runs and streaming progress: every attempt creates a real `runs` row (`meta.origin=goal_mode`) with a per-attempt todo and tool activity steps in the Goal Mode room; `_execute_goal_attempt` passes a live progress callback to OpenCode so it streams like normal chat, uses an inactivity timeout (300s) with an overall cap (20 min default) instead of a fixed 300s wall-clock kill, and never stores a partial preamble line as the attempt summary. Run/tasks settle honestly as completed/failed/cancelled.
- Goal Mode visibility: `GoalModal` renders `عملیات زندهٔ Goal Mode` (shared `TaskPanel`, live elapsed tick) and updates from `run.updated`/polling; `Operations` now loads project goals, shows Goal Mode attempt/status instead of idle, hides the empty-room placeholder during work, and renders a live progress bar and task rows; Goal Mode rooms work in normal chat via the existing thinking panel.
- Verification command safety: `goal_support.parse_goal_kwargs` / `store` only accept executable-like commands (`pytest`, `npm test`, scripts/paths, backticked real commands), so Persian conversational phrases such as `اتمام کن` after `دستور تست مستقل:` no longer become a shell command; displayed/reported/executed values are normalized without editing stored user rows.
- Version 0.3.1 across backend, frontend, mobile, frozen runtime and installer. Added a backend test for streaming live runs and verification parsing, plus a real OpenCode Goal Mode probe (`docs/evidence/goal-live-opencode-probe.json`): attempt 1 reached in 44.2s with 8 visible tasks, `hello_goal.txt = GOAL_LIVE_OK`, live run visible while working.

## [0.3.0] - 2026-12-22

- Prompt todo lists: added `run_todos` and separate per-prompt todo vs live activity steps. Workspace Tasks inspector, Task Board page, chat plan cards and the thinking panel now show each prompt's overall todo checklist with nested expandable activity steps; `todowrite` snapshots update `run_todos` and no longer overwrite activity rows; legacy `run_tasks` are backfilled once.
- Concurrent chat intake: `_intake_dispatch` classifies incoming messages; quick status questions (e.g. «پروژه الان کجاست؟») are answered immediately from live state via a fast run without the heavy model; work for a busy room+agent is queued with an immediate acknowledgement and visible todo, then executed automatically; side additions are linked to the active run; independent rooms/agents remain concurrent. Quick replies and queued acknowledgements are stored with evidence and rendered in chat.
- Goal Mode: new persistent goal loop (`goal_runs`) with attempts/evidence/next-step history, optional acceptance criteria and independent verify command, event-driven retries with cooldown, configurable time guard (default 6h), honest pause/time-limit/blocked/stopped handling, `GOAL_MODE_REPORT.md` output, project memory/timeline entries, final answer only when achieved/blocked/stopped/time-limit, APIs `/api/projects/{id}/goal/*`, and a Workspace Goal modal (`GoalModal`) with live attempts. Goal mode does not post intermediate answers to chat.
- Cron Jobs: new `scheduled_jobs` table, `scheduling.py` parser/next-run engine (interval, daily, weekly, cron in local time), scheduler thread with due dispatch, busy skip, enable/disable/run-now, auto `Scheduled Jobs` room, `/api/schedules` CRUD/actions, new «زمان‌بندی کارها (Cron Jobs)» page and rail item, and Karen actions.
- Reference Sources: folder/repo references (`POST /api/references/folder`, `create_reference_folder`) indexed offline with safe exclusions and bounds; `reference_context` now always injects a compact automatic library overview (titles/summaries/folder paths) plus top matching chunks with automatic-use instructions, even without explicit mention; References UI adds a folder modal, folder badges/path metadata.
- Prompt Enhancer: optional per-agent `prompt_enhancer` config and UI fields alongside consultant; enhancer asks clarifying questions which the main model answers from context, then produces a super-prompt used by the real run; fail-open with usage/audit; all non-NeuroForge providers accepted for both consultant and enhancer with on-demand model discovery and provider-deletion guard.
- Karen full software access: extended `karen.parse_intent` with Goal Mode, schedules, reference folders/files, tasks, settings, agent feature configuration, run cancel and robust Infinity typo detection (e.g. `inifinity`); `_execute_karen_action` covers project/room/agent/provider/task/memory/settings/reference/goal/schedule/run actions, with approval-gated destructive operations and a validated model-assisted action fallback (`_propose_karen_actions`) using `app_action_catalog`. Hidden consultant isolation is unchanged.
- NeuroForge reinforcement on every model prompt (found after user noticed weaker results than direct NeuroForge use): `_run_advisory_for_turn` now runs fresh real `plan` + `analyze` for every model-backed prompt (no 10-minute stale cache) plus a real `security` scan when security/login/key/token/audit keywords or plan intent apply; `context_optimizer.compact_advisory` injects a fuller report (goal, step descriptions, acceptance criteria, risks, missing requirements, architecture counts, tests, largest files, security findings) under the stable `[NeuroForge plan advisory]` block, with explicit primary-evidence and tool-use instructions in the system prompt. Goal Mode `_goal_prompt` also includes the same fresh NeuroForge report. Normal OpenCode CLI agent runs now attach the bundled NeuroForge MCP server via merged `OPENCODE_CONFIG_CONTENT` (`cli_agents.neuroforge_mcp_overrides`, preserving existing env config and skipping invalid env), giving agents direct `neuroforge_plan` / `neuroforge_analyze` / `neuroforge_impact` / `neuroforge_verify` etc. tools; verified by 3 new tests and a real OpenCode CLI MCP probe (`neuroforge_analyze` returned 1,512 files / 7,781 symbols).
- Version bumped to `0.3.0` (backend, frontend, mobile PWA, frozen runtime, installer). Added focused backend regression tests (`backend/tests/test_025_modes.py`, 12 tests) and a dedicated browser verification script (`scripts/ui_verify_v3.py`).

## [0.2.4] - 2026-12-22

- Resume/continuity fix: natural “continue” commands now map to `work.resume` instead of only Infinity Learning; Studio finds the latest failed/waiting/interrupted run in the room, continues its original request with a continuation prompt (including previous failure context) without starting over, marks the old run as resumed, and emits `run.resumed`. Paused Infinity Learning resumes first; waiting questions and completed work get helpful human replies.
- Long-running OpenCode tasks: `run_configured_command` now supports live JSON-event streaming with inactivity timeout and overall cap; `cli_agents.respond` streams OpenCode progress when a run task exists. Active tasks are no longer killed at a fixed 300s wall-clock limit; only 300s without events times out, with a 1200s default overall cap (`max_runtime_seconds` overrides).
- Dynamic task list: new `progress_plan` builds tailored request-specific plans in Persian/English; tool events add live activity rows; OpenCode `todowrite` snapshots synchronize run tasks; chat shows a plan card under each user message and the thinking indicator shows current step/detail live.
- Memory and output: context budget raised (2800 tokens default), summary prioritizes user requests/decisions/recent turns, CLI session prompts include long-term memory + conversation memory + style reminder. Added `reply_style` friendly timeout/connection error messages (raw errors kept only in evidence) and polished human reply style. Frontend Markdown renderer improved for RTL readability, lead paragraphs, headings, task lists and tables.
- DeskDive-inspired safety and diagnostics: added immediate run cancellation (`POST /api/runs/{run_id}/cancel`, `POST /api/control/stop`) with streaming CLI process-tree kill, retry suppression, a clear `cancelled` run/task state, a red Stop button in Workspace and Karen HUD, and friendly “continue” recovery. Added `GET /api/doctor` plus a System Health card in Privacy Center checking NeuroForge engine, data folder, runtime temp, OpenCode CLI, voice engines, providers and active runs.
- Version bumped to `0.2.4` (backend, frontend, mobile PWA, frozen runtime, installer).

## [0.2.3] - 2026-12-22

- Agent Consultant: added OpenCode CLI as a supported silent consultant provider (in addition to HTTP chat/Ollama), so any agent including Karen can use OpenCode models such as `opencode-go/muse-ember-1.1` (Muse Ember 1.1). Consultant calls run in an isolated empty config directory and neutral cwd with `OPENCODE_DISABLE_PROJECT_CONFIG=1`, `OPENCODE_DISABLE_CLAUDE_CODE=1`, an inline `consultant-lite` primary agent with deny-all permissions, and hard-deny policies for tools, MCP, skills and plugins; the private session is archived, `--auto` is omitted, and the context stays short. OpenCode `step_finish` input/output/reasoning tokens, cache reads and cost are captured, recorded with `source="consultant"` and kept out of chat/artifact text; failures remain fail-open. The consultant UI now lists OpenCode CLI and its models, while other external CLIs remain rejected.
- Version bumped to `0.2.3` (backend, frontend, mobile PWA, frozen runtime, installer).

## [0.2.2] - 2026-12-22

- OpenCode CLI adapter: stopped truncating JSON event streams before parsing; added clean extraction of final assistant text and friendly failure summaries, and sanitized legacy raw JSON streams at API/display time for desktop and mobile. OpenCode runs now use `--auto` so tool calls work non-interactively, and attachments include their real local path in the agent context.
- Mobile PWA: removed stale question cards resurrected from answered message artifacts, made `respond_interaction` graceful for already-resolved/stale interactions, and updated the hosted PWA (same URL).
- Studio Browser: fixed the half-painted webview by keeping the Electron `<webview>` flex display (guest viewport was 150px), removed the metadata row and quick-link chips under the address bar, and implemented reliable Back/Forward history via a Studio-managed stack with `webview.loadURL()`.
- Providers: added Z.AI (GLM API) and Z.AI GLM Coding Plan presets, a fuller Custom OpenAI-compatible provider form with optional key and manual model IDs, tiny chat-completion verification when `/models` is unavailable, editable model lists in provider settings, and z.ai provider intent for Karen.
- Agent Consultant: optional hidden low-token second model per agent (including Karen) that reviews direction before work, injects private guidance into the main prompt, defaults to a 220-token cap, tracks usage/audit separately, and fails open.
- Access and memory: Karen is explicitly the only non-deletable user-facing agent and can access every room/project; other agents are restricted to rooms/projects they belong to, shared memory (`Shared`) is reusable across projects while private project memory stays isolated, and all agents have a direct chat plus project rooms.
- Version bumped to `0.2.2` (backend, frontend, mobile PWA, frozen runtime, installer).

## [0.2.1] - 2026-12-21

- Hid internal NeuroForge Core/Reviewer/Scout agents from all user-facing APIs and UI; migrated legacy rooms to Karen, filtered old internal reports, and removed NeuroForge-agent defaults from room/workflow forms while keeping mandatory advisory analysis in the backend.
- Voice input: added live streaming Vosk transcription (`/api/voice/stream`), interim typing in the composer, 4-second silence auto-stop, per-utterance routing to only the addressed agent, and context-aware Persian term correction (e.g. ترید vs تایید with project hints).
- Voice output: backend concise spoken gist (no full-chat reading), expressive mood-based Edge TTS prosody, and no replay of room history when opening/switching chats; only fresh successful `message` replies from the addressed agent auto-speak.
- Agents page: fixed the blank render, redesigned around simple creation with automatic provider model discovery and fast-model grouping, and added right-click/context model switching for any agent including Karen (`PATCH /api/agents/{id}` now updates provider/model safely).
- Added fullscreen toggle for Studio Browser and Karen HUD; sanitized browser start-page `data:` URLs out of the address bar and metadata.
- Mobile relay: switched to asynchronous MQTT connect with background reconnect, suppressed transient timeout errors, republished online status after subscription, and made the PWA re-announce/request a fresh encrypted snapshot when the desktop comes online.
- Disk hygiene: Electron now redirects the one-file runtime's extraction temp directory away from the system drive to the install/app data folder and prunes stale `_MEI*` folders older than 5 minutes; verification scripts use `build/runtime-tmp` and remove it after each run.
- Version bumped to `0.2.1` (backend, frontend, mobile PWA, frozen runtime, installer).

## [0.2.0] - 2026-12-21

Major upgrade: from an AI hub around NeuroForge to a complete AI coworker workspace.
The bundled NeuroForge engine stays at 0.4.1 and is not modified.

### Added

- **Karen super agent (`agt_karen`)**: built-in Jarvis-style HUD, female voice,
  Persian/English. Tools to inspect all projects/rooms/agents, read/write/create
  files and folders, create projects and agents, connect providers to her brain,
  run Infinity Learning, list/use references, use connectors, run browser
  screenshots, send peer directives to other agents, and ask the user structured
  clarification questions. Deterministic tool commands work without any model;
  her default brain is the OpenCode CLI (`opencode-go/deepseek-v4.1-flash`).
  The separate "OpenCode Engineer" agent from the previous session was a mistake:
  it is removed, and every model/CLI now works under NeuroForge + Karen.
- **Light 3-pane Workspace & dark Operations grid**: image-inspired clean
  Workspace (project/room tree, chat, agents/tasks/files inspector) and a
  multi-terminal Operations page showing every live room/run with real events.
- **Persistent task lists & progress on every prompt**: `runs`/`run_tasks`
  tables, live progress percentage, clickable auto-collapsing thinking shimmer,
  retry counts, and cleanup of stale tasks.
- **Bounded retry + offline/app-restart resume**: `retry.py` with retryable-error
  classification, exponential backoff + jitter, up to 30 attempts / ~10 minutes,
  structured task events, and persisted pause/resume state.
- **Automatic CLI invocation and model discovery**: removed manual execution
  command fields from the provider UI. Adapters discover CLI models/versions,
  invoke OpenCode with `run --format json --session --model --file`, and reuse CLI
  sessions for context/cache savings. Claude Code and Codex are auto-detected.
- **Karen tools & human-in-the-loop**: interaction cards with Done/Approve/Deny,
  login/connection cards that open the right page, permission-gated terminal
  commands, peer messaging/directives between agents and workflow huddles.
- **Voice that works beside chat**: offline Persian/English Vosk STT (models
  downloaded on demand), Edge neural TTS with selectable voices and browser
  fallback, live transcript, spoken replies + written text, stop-speaking.
- **Attachments and rich replies**: any file type in chat with download/preview;
  images, video, audio, PDF artifacts; multimodal image parts for vision models
  and deterministic local visual-analysis fallback for text-only models; video
  frame extraction when ffmpeg is available; local procedural PNG/MP4/GIF media
  generation via Karen ("یک عکس بساز" / "یک ویدیو بساز") and optional
  OpenAI-compatible external image generation when an image model is configured.
- **Reference Learning**: upload books/docs/PDFs for a specific agent or shared;
  offline extraction/chunking/keyword indexing; scoped retrieval injected only
  when relevant; chat attachments can be learned with "این را یاد بگیر".
- **Infinity Learning**: per-project loop using real NeuroForge
  plan/analyze/security runs plus optional Karen model ideas; deduplicated ideas,
  `INFINITY_LEARNING_IDEAS.md`, project memory and chat report; pause, resume
  from where it left off, and crash recovery on startup.
- **Integrations & Coworker Tools**: Telegram, Discord, LinkedIn, Instagram
  Graph, cPanel UAPI, SSH/SFTP and Unity/Unreal/Godot project connectors with OS
  vault secrets, audit records and UI action runner; Karen can call them.
- **Studio Browser**: Electron webview with address bar, login-popup handling,
  and screenshot capture stored in the workspace.
- **Mobile Companion PWA**: QR pairing with persistent per-device login,
  AES-256-GCM end-to-end encrypted commands/replies over public MQTT-over-WSS
  relay, device revocation, live events, agent selection; published PWA with
  installable manifest and service worker.
- **Context, memory and usage**: memory modes, rolling room summaries, stable
  prefix caching, context-window and subscription usage widget in chat.
- **Values layer**: optional `faith_love_layer` setting (default on) adding
  truthfulness, compassion, love and respect for the user's faith to agent
  prompts; engine logic unchanged. Subtle "Faith · Love · Rigor" touches in UI.
- **UI focus fix & polish**: modal forms no longer steal focus while typing;
  purposeful, low-CPU animations; fully responsive phone/desktop layouts.
- **Updated dependencies/packaging**: vosk, edge-tts, paho-mqtt, qrcode,
  cryptography, paramiko, pillow, pypdf, certifi bundled in the frozen runtime.

### Changed

- Default UI entry is the new light Workspace; navigation rail links Workspace,
  Karen, Operations, AI Hub, Integrations, References, Browser, Mobile, Voice.
- Version bumped to `0.2.0` (desktop, backend, frozen runtime, installer).
- `scripts/verify.ps1` now also builds the mobile PWA, runs live voice
  verification and the live mobile relay verification, and checks the 0.2.0
  installer.

### Fixed

- **Persian crash in frozen runtime**: `UnicodeEncodeError` on Windows consoles
  no longer breaks NeuroForge JSON output (`_configure_utf8_stdio` reconfigures
  stdio explicitly, since PyInstaller ignores `PYTHONUTF8`/`PYTHONIOENCODING`).
- Modal input focus jumping to the close button on each keystroke.
- Explicit command-array configs migrated automatically to auto invocation.
- Infinity resume deadlock (`RLock` for re-entrant lock from `resume_infinity`
  into `start_infinity`).

### Verified vs not verified

See [docs/VERIFICATION.md](docs/VERIFICATION.md). Tested live in this build
environment: full backend pytest suite, ruff, frozen runtime checks, Persian
advisory path in the frozen runtime, real TTS→WAV→Vosk STT loop (fa/en),
Chromium UI E2E, MQTT mobile pairing/chat/persistence/revocation, installer
silent install + smoke. Not tested with real third-party accounts, physical
microphone, closed-app Firebase push, or after PWA hosting expiry.

## [0.1.0] - 2026-12-21

First installable Windows desktop release. AI-First, NeuroForge-Assisted.

### Added

- **Desktop application**: Electron shell + React 19/TypeScript/Tailwind UI +
  bundled Python sidecar runtime. A single Windows NSIS installer ships the
  complete, unmodified NeuroForge 0.4.1 engine; no Python, Git or repository
  checkout is required on the user's machine.
- **Universal AI Hub**: provider CRUD, real connection tests, model discovery,
  built-in NeuroForge engine + OpenAI-compatible/Ollama HTTP providers +
  OpenCode/Claude Code/Codex CLI detection. Honest unavailable status and
  capability reporting. Generates MCP configs for OpenCode, Claude Code and
  Codex using the bundled runtime's stdio MCP bridge (14 NeuroForge tools).
- **OS credential vault**: provider API keys are stored in Windows Credential
  Manager (DPAPI) through `advapi32`, never in SQLite, never returned by the
  API; outbound audit log stores metadata only.
- **Shared chat rooms + Communication Bus**: project rooms with categories and
  kinds (personal/team/task), file-scoped context with SHA-256 staleness
  detection, messages carrying sender/recipient/kind/artifact, cross-agent
  review, session event log + projection and WebSocket live updates.
- **Built-in NeuroForge roles**: NeuroForge Core (plan/impact/verify/etc.),
  NeuroForge Reviewer (security/deps/verify) and NeuroForge Scout
  (analyze/architecture/benchmark) execute the real bundled engine. Deterministic
  tool-using roles, not simulated LLM personas.
- **Agent Control Center**: add agents from providers, pause/resume/stop, direct
  messages, usage counts (tokens blank when the engine does not report them).
- **Subagent Explorer**: parent/child tree with the explicit honest contract
  `subagent_visibility = full | partial | unavailable`; no fabricated children.
  Workflow runs create real visible child agents per step.
- **Engineering Timeline**: live event-sourced timeline with scope/type filters
  and inspectable payloads.
- **Change Intelligence**: git working-tree inspection with diff previews,
  real NeuroForge `impact --json` blast-radius analysis, file snapshots with
  SHA-256/git commit, two-step approval-gated restore with safety snapshot and
  path containment.
- **Shared Task Board**: five-column Kanban with owners, priority, evidence.
- **Visual Workflow Builder**: sequential multi-agent workflow editor with
  visual steps, real execution, run history and a dedicated Automations room.
- **Engineering Benchmark Lab**: runs the real NeuroForge AI-First
  deterministic benchmark, stores history and flags regressions between runs.
- **Project Intelligence Vault**: independent engineering memory + portable
  `.nfproject` manifest export/import (optionally with full chat/timeline bundle).
- **Voice Studio**: Persian/English voice or text conversation with any agent,
  Web Speech STT/TTS when the host provides it, click-to-talk with interim
  transcript, voice selection, stop-speaking, and optional server transcription
  via configured OpenAI-compatible `/audio/transcriptions` providers. Honest
  availability indicators; text fallback always works.
- **Privacy & Control Center**: vault status, key locations, approval queue,
  approval history, outbound provider audit log, redacted "what would be sent"
  room preview and protected-operation policy.
- **Plugin/Tool registries**: small replaceable registries for engines, stores,
  adapters, services, vault and tools, inspired by DeepSeek Harness architecture
  (no source copied; MIT notice included in `THIRD_PARTY_NOTICES.md`).
- **Tests and evidence**: 16 backend pytest tests covering real NeuroForge CLI
  and MCP, WebSocket, shared bus, providers, vault, workflows, approvals,
  snapshots, export/import, benchmark, privacy; real Chromium UI verification;
  Electron smoke mode; fresh verification recorded in `docs/VERIFICATION.md`.

### Known limitations

- Automatic external CLI execution requires a user-configured command; Studio
  only detects OpenCode/Claude Code/Codex executables and refuses to fabricate
  sessions when they are missing.
- Live external LLM/API/voice providers, paid models, real microphones, and
  non-Windows operating systems are not verified in this release.
- Audio synthesis uses available system voices; no speech model is bundled.
- Workflows are sequential in 0.1.0 (no branching/parallel visual graph yet).
- Change Intelligence restore restores snapshot content; it does not run
  `git reset` or modify Git history.
