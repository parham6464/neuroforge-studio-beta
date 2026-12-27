# Dec-27 round — routing truth, Karen edits, Goal Mode guard, real token usage and anti-slop

Source: user bug report with screenshots (multi-agent broadcast after adding agents to a project, Karen refusing a small
edit as "not a coder", Goal Mode seeming to stick after a run, OpenBot routing still on old `D:\neuroforge`, missing
per-room/total token accounting and wrong cached numbers, and unreadable dark-theme text in the side agent list and its
context menu). The request also asked to add the MIT anti-slop repo to NeuroForge v2 with GitHub credit, route this
prompt through NeuroForge v2 + anti-slop and do a full UI inspection.

## Root causes found in the live database (read-only copy)

- **Broadcast to every agent**: `store._select_recipients()` returned every active room member for the default
  `recipient_id="all"`. A Portfolio room with 9 agents answered one ordinary message with 9 parallel agent runs
  (`run_101f0eef76de`, `run_73e08b8e19ee`) that ran for 30–56 minutes; the user never asked for multi-agent.
- **Karen's refusal ("فقط برای پاسخ‌های سریع هستم و امکان ویرایش فایل‌ها را ندارم")**: `run_aebbdf8fa84d` was a
  `kind=quick` run. `karen.is_ordinary_chat("لینک ادمین رو از فوتر بردار")` was true (the Persian "remove" verb
  `بردار` was missing from the work filters), so the message went to `_try_fast_question()` — a tool-less 1–3 sentence
  model call. The model could only refuse. Adding "ایجنت کدنویسی" bypassed the fast lane and Karen edited the file in
  `run_baa71d4119f4`.
- **Goal Mode leak**: Gemini/Karen model plans could emit `goal.*` actions from ordinary messages (the action catalog
  was visible for every turn), and chat-started goals were attached to the current room; later messages could be
  interpreted through that context. Plan was changed so Goal Mode is explicit-only.
- **Wrong token cache numbers**: `_invoke_agent()` for CLI engines always recorded an **estimate with 0 cached
  tokens**, ignoring the real OpenCode `step_finish` token/cache data; `usage_summary` had no room dimension; the
  context percentage used only a 1.4K-token history selection. Hence "496 cached / 423.6K tokens" and "Context 1%".
- **Unreadable dark text**: `v2.css` hard-coded dark text colors (`.ws-agent-text strong #26344e`,
  `.nf-agent-menu-item strong #223452`, small text `#7a8aa2`) that overrode the light `#dbe8fb` color set on the
  dark container in `theme.css`. Specific child selectors win over the inherited container color.
- **OpenBot settings**: `~/.config/opencode/AGENTS.md`, the agent `AGENTS.md` and the local `neuroforge` skill all
  called the old `D:\neuroforge\.venv` CLI.

## What changed

### Backend (NeuroForge Studio Beta)

- **One lead by default, team only when asked** (`store._select_recipients`, `agent_team.explicit_team_request`,
  `store._build_team_delegation_plan`, `karen_turn.SYSTEM_PROMPT`):
  - Default `recipient_id="all"` now picks **only the lead** (Karen when present, otherwise the first active member).
  - A message that explicitly names agent(s) goes only to those agents.
  - Only an explicit request in the current message (`با تیم`, `چند ایجنتی`, `همهٔ ایجنت‌ها`, `بین هم‌تیمی‌ها`,
    `multi-agent`, `use the whole team`, `in parallel with agents`, `@all`, …) fans out to the room team.
  - Model `team` decisions are downgraded to `work` unless the current message is explicit; deterministic fallback
    requires the same.
  - Planner prompt now says adding agents to a project is not a team request, that Karen is a full-stack engineer
    who does edits herself, never says she cannot code, and must use `work` for any edit even after a finished team job.
- **Fast lane cannot swallow work** (`karen.py`, `store._intake_dispatch`, `store._try_fast_question`):
  - Added `WORK_REQUEST_RE`/`is_work_request` covering remove/change/add/fix/hide/rename/edit/run/etc. in Persian
    and English; general chat, simple-question and ordinary-chat gates reject work requests, so they go to the real
    tool-enabled agent.
  - Fast lane prompt returns `NEEDS_WORK` for work requests; such replies and any refusal-style reply ("I'm only for
    quick answers", "can't edit files", "امکان ویرایش فایل‌ها را ندارم", …) are dropped so the full agent handles it.
  - Planner `answer` mode is upgraded to `work` for project work requests (except "why/how" complaint questions and
    the project-create refusal), because the text-only planner has no tools/files.
- **Goal Mode explicit-only** (`store._explicit_goal_request`, `_karen_turn_plan`, `_propose_karen_actions`,
  `_execute_karen_action`):
  - `goal.*` actions proposed by any model are dropped unless the current message explicitly asks for Goal Mode
    (`goal_support.detect_goal_request`); dropped `goal.start` on a work message becomes normal `work`.
  - Executor refuses `goal.start` without an explicit goal request in the original message.
  - Goal Mode started from chat always runs in its own dedicated Goal Mode room, not the current chat, so later
    normal messages cannot be confused with the goal loop.
- **Real token accounting per room** (`cli_agents._extract_opencode_stream`, `respond`, `store._record_usage`,
  `usage_summary`, `context_usage`, DB migration in `db.py`/`store._migrate_schema`):
  - OpenCode `step_finish` tokens are normalized: `input + cache.read + cache.write` = total prompt input,
    `output + reasoning` = completion, `cache.read` = cached, `cache.write` tracked. `respond` now returns real
    usage/cache fields in evidence instead of discarding them.
  - `provider_usage` gained `room_id`/`agent_id` columns + index (safe `ALTER TABLE` migration). CLI runs record
    measured usage when the CLI reports it (`source="cli"`) and only fall back to `estimate` (labelled honestly).
  - `usage_summary(provider_id, room_id)` returns providers, per-room `rooms`, input/output/total/cached,
    `cache_hit_percent = cached / input_tokens`, `estimated_tokens` and requests. `context_usage` uses the latest
    measured request input as the context size (estimated only when no measurement exists), keeps selection metadata,
    and returns `room_usage`, overall `usage`, `last_request`.
  - Automatic/auxiliary studio calls (`_call_auxiliary_model`, consultant, fast lane, provider path, Goal Mode) also
    pass room/agent where available.
- **Cache-friendly resumed prompts** (`store._build_room_context`): a resumed OpenCode session now receives only a
  small delta prompt (fresh reference, advisory, new user message + attachments) instead of re-sending memory,
  continuity summary, style reminder and history that the session already holds. This keeps the cached prefix stable
  and raises the real cache-hit ratio on subsequent turns (first turn is always a cache write, so 90–95% begins from
  the second request in the same session; actual provider numbers are shown, never invented).
- **Earlier unrelated guards kept**: project creation stays limited to Karen's personal chat; companion fixes from
  Dec 26 unchanged.

### Frontend

- `UsageWidget.tsx`: chip shows current room tokens + cached % (`این گفتگو · 90% cached`); popover shows measured
  last-request context, this-room totals (tokens/input/output/cached/requests), all-rooms totals, per-room breakdown
  and provider rows. New `UsageOverviewCard` on AI Hub shows grand totals + top rooms under the language settings card.
- `lib/types.ts`: added `UsageRoomSummary`, `cache_hit_percent`, `estimated_tokens`, `rooms`, `last_request`,
  `room_usage`.
- Dark/light contrast: added proper dark overrides for `.ws-agent-row`, `.ws-agent-text strong/small`,
  `.ws-agent-status`, `.nf-agent-menu-head/item` titles+subtitles+icons, `.ws-inspector-section-head strong`,
  `.nf-provider-note`, `.nf-usage-main small`; darkened light-theme secondary text/rail labels/tree labels/composer hint
  and removed `maximum-scale=1` from the mobile viewport so users can zoom.
- Anti-slop static HIGH findings in Studio light theme fixed: 18 declared contrast pairs (badges, avatars, tabs,
  empty state, usage chip labels, run-plan badges, code editor selected item) darkened to >= 4.5:1, plus mobile zoom.

### NeuroForge v2 (separate repo `D:\NeuroForge-v2`, published to `parham6464/neuroforge-v2`)

- Vendored the upstream MIT anti-slop repo (`miqdadbadjuber/anti-slop`, author Miqdad Badjuber) unchanged under
  `23_anti_slop/vendor/anti-slop/` (LICENSE, antislop.md, README, GUIDE, skills, scripts, rules, cli).
- New deterministic capability **NF-24 anti-slop UI & copy review** (`src/neuroforge/antislop.py`):
  `neuroforge antislop audit|rules|status --project P [--browser-report report.json] [--out DIR] --json`, plus MCP tool
  `antislop` and `23_anti_slop/CONTEXT.md` route card in `MAP.md` / `01_intake/ROUTING.md` / planner.
  - Rules AS-01..AS-09 mapped to upstream R-rules: declared contrast <4.5, tiny text, placeholder/lorem copy, AI
    buzzwords, outline removed without `:focus-visible`, zoom-blocking viewport, animations without reduced-motion,
    gradient text, rendered browser contrast evidence.
  - Gate FAIL on any HIGH; writes `.neuroforge/antislop/audit.json` + `ANTISLOP_REPORT.md`; static PASS explicitly
    disclaims visual perfection; missing browser report is disclosed, never counted as applied.
  - Planner inserts NF-24 before NF-19/NF-06 for UI/copy/accessibility requests (not backend), adds risk + acceptance,
    and `advanced_capabilities.anti_slop_review`.
  - Credit added to `README.md` and `THIRD_PARTY_NOTICES.md` (MIT license text included); no upstream rule text was
    changed; integration adds deterministic checks + evidence gating.
- Contract updates: MCP tools count 34→35, maps 24→25, routing rows 22→23, validation required MCP includes `antislop`.

### OpenBot settings

- `C:\Users\10\.config\opencode\AGENTS.md`, the agent workspace `AGENTS.md`, and `.agents/.claude` copies of the local
  `neuroforge` skill now point to `D:\NeuroForge-v2\.venv\Scripts\python.exe -X utf8 -m neuroforge` instead of
  `D:\neuroforge`, and mention the anti-slop audit for UI/copy work. A `D:\NeuroForge-v2\.venv` was created and the
  package installed editable so the documented command works directly.
- Studio `AGENTS.md` engine source path updated to `D:\NeuroForge-v2`.

## Verification (real commands)

- **NeuroForge v2**: `_tools/validate_map.py` PASS (maps=25, folders=24, routing=23, legacy=52, mcp=35, domains=10,
  corpus=11); `_tools/links.py` 0 broken; `_tools/walk_test.py` PASS; `pytest -q` full suite PASS (100 tests).
- **Anti-slop audit on Studio** (`neuroforge antislop audit --project D:\NeuroForge-Studio-Beta
  --browser-report docs/evidence/antislop-browser-report.json`): gate **PASS**, 0 HIGH, 61 medium (60 tiny-text
  readability advisories + 2 outline-none + 1 gradient-text advisory), 0 low; 60 UI files; browser evidence applied
  (0 rendered contrast findings in Workspace + AI Hub dark/light); findings cite AS ids and upstream R-rules.
  Artifacts: `docs/evidence/antislop-studio/audit.json` + `ANTISLOP_REPORT.md`.
- **Studio backend**: `pytest backend/tests -q` full suite **200 tests passed, exit 0** (one Goal Mode timing test that flaked once under the first concurrent full run passed alone and in the clean full rerun); ruff clean.
- **Studio CLI**: `studio scenario --keep` **41/41 checks**, exit 0 (`docs/evidence/cli-scenarios-report-dec27.json`).
- **UI E2E** (`scripts/ui_verify_v9.py`, Chromium/Playwright): 8/8 PASS — dark inspector agent list contrast,
  dark agent context-menu contrast, room chip shows `1.1K tokens` + `90% cached`, popover shows room + all-rooms
  totals, AI Hub total card, theme toggle; computed contrast scan across Workspace + AI Hub in dark and light: 0
  findings (`docs/evidence/ui-verification-v9.json`, screenshots `docs/screenshots/v9-01..05`).
- **Frontend build**: `tsc --noEmit` + Vite build PASS; `npm run dist` rebuilt runtime + installer; mobile PWA built and
  copied into the renderer `/mobile` by the new `scripts/build_frontend.mjs` (also wired into `build:frontend`).
- **Frozen runtime** (`scripts/verify_runtime.py`): **19/19 PASS** including MCP stdio 35 tools, `mcp_antislop_tool_call`
  and frozen server runtime `tools: 35` (`docs/evidence/runtime-verification.json`).
- **Installer**: `release/NeuroForge-Studio-Beta-Setup-2.0.0-beta.1.exe` **788,190,328 bytes**, sha256
  `223c619c6bc1b6c724ccd22213e2e9ad0608648050c1920c50714e05965bf881` (`release/SHA256SUMS.txt`); silently installed over
  `F:\Users\10\AppData\Local\Programs\NeuroForge Studio Beta` in 195.8 s (exit 0).
- **Installed app**: installed runtime `cli version` 2.0.0-beta.1, `cli antislop rules` → NF-24, 9 rules, MIT; installed
  runtime `studio scenario core` **11/11**; installed Electron browser verify **10/10**
  (`docs/evidence/electron-browser-verification.json`); installed renderer CSS hash matches `desktop/frontend/dist`
  (`8F433493…0268B`) and includes the dark agent-list rule + usage overview; installed `/mobile/index.html` has no
  `maximum-scale`.
- **Live data**: untouched by tests/verification (all UI checks used isolated temp data dirs); the app's own startup
  migration adds `provider_usage.room_id/agent_id` on next launch.
- **NeuroForge v2 Quality Gate**: `neuroforge verify` PASS on `D:\NeuroForge-v2` with its full `pytest tests` command
  (`docs/evidence/nf-v2-verify-v2-dec27.json`) and PASS on `D:\NeuroForge-Studio-Beta` with the new routing/usage/fast-lane
  tests + ruff (`docs/evidence/nf-v2-verify-studio-dec27.json`).

## Honest limits

- Anti-slop static scan covers 60 source UI files and skips gradients/images for contrast (pixel sampling is out of
  scope); the rendered scan covers Workspace + AI Hub in dark/light, not every page/mobile viewport.
- 61 medium anti-slop advisories remain (mostly tiny 9–10px text classes across existing screens); they do not fail
  the gate but are listed in `ANTISLOP_REPORT.md`.
- Cache-hit ratio depends on the provider and conversation length; Studio now records real OpenCode usage and sends a
  small resumed delta, but a 90–95% ratio on a real provider was not measured live here (verified with seeded measured
  usage in tests/UI; live DB untouched).
- Goal Mode leak fix was verified with model-stub planner tests and executor guard tests, not a live Goal run.

## Follow-up: installed app would not start on an existing database (2026-12-27 13:45 UTC)

- **Symptom**: installed app dialog "NeuroForge Studio Beta could not start / Local runtime exited early with code 1 /
  connect ECONNREFUSED 127.0.0.1:55758". `backend.log` showed
  `sqlite3.OperationalError: no such column: room_id` from `Database.init()` (`db.py:460`).
- **Root cause**: the base schema script created `idx_usage_room ON provider_usage(room_id, created_at)` before
  `StudioStore._migrate_schema()` adds `room_id`/`agent_id`. Fresh test databases already had the columns, so the
  previous suite passed; the live database still had the pre-Dec-27 `provider_usage` table (8 columns), so the index
  statement failed before migration could run.
- **Fix**: removed the premature index from the base schema; `_migrate_schema()` still adds both columns first and
  then creates `idx_usage_room` idempotently for fresh and existing databases.
- **Regression test**: `backend/tests/test_045_legacy_usage_migration.py` builds a pre-room-usage database, starts
  `StudioStore`, checks old rows survive with empty room/agent and new measured usage is recorded per room; it failed
  with the exact `no such column: room_id` error before the fix and passes now.
- **Verification**: full backend suite **201 passed, exit 0** + ruff clean; impact check lists app/store/remote and
  dependent tests; isolated copy of the real live database migrated with `provider_usage` now 10 columns, both indexes,
  `PRAGMA integrity_check = ok`, totals preserved (`423,630` tokens, `496` cached, `99` requests). Rebuilt frozen runtime
  started on that copy: `/api/health` ok, `/api/usage` 200, `/api/dashboard` 200.
- **Rebuilt installer**: `release/NeuroForge-Studio-Beta-Setup-2.0.0-beta.1.exe` **788,190,853 bytes**, sha256
  `3bbb352c18025b05e3eaff0334c5c8cad56cae17b802cc48dc422000ef93458e`, installed silently (181.7 s, exit 0); installed
  runtime exe sha256 `0368de67…5ca21a` matches `runtime-dist`.
- **Installed app on the real live data**: launched at 13:45 UTC (17:15 local), `/api/health` ok, `/api/dashboard` 200 (4 projects,
  9 agents), `/api/usage` 200 with the same totals; live `provider_usage` now has `room_id`/`agent_id` +
  `idx_usage_room`, integrity ok, no new traceback in `backend.log`. Pre-migration backup:
  `%TEMP%\opencode\studio.db.bak-before-usage-migration-20261227-171500` (temp folder outside the repo). Existing 99
  historical rows keep empty room/agent (future measured turns carry room/agent); old aggregate numbers stay real.
- **Runtime verification**: `scripts/verify_runtime.py` **19/19 PASS** on the rebuilt frozen runtime after the
  installer finished (the first parallel attempt hit a 10 s timeout on `/api/voice/status` while the installer was
  still writing; the clean rerun passed).

## Follow-up: chat rooms scrolled to the bottom then jumped back up on open (2026-12-27 17:40 UTC)

- **Symptom**: clicking any room with enough history made the chat animate downward, load another 30 older messages
  and settle in the middle/top instead of opening at the latest message.
- **Root cause**: `.nf-chatstream` had `scroll-behavior: smooth`. Mounting a room set `scrollTop = scrollHeight`,
  which animated from 0; the resulting scroll events crossed `scrollTop <= 110`, so `handleScroll()` treated the
  animation as the user scrolling to the top and called `onLoadOlder()`. When the older page arrived, the anchor
  correction moved the view back up. Reproduced per frame in Chromium: `top 0 -> 244 -> 666 -> 4356` (60 rows after
  older page prepended) `-> 3257` final instead of bottom `2703` with 30 rows.
- **Fix**: removed `scroll-behavior: smooth` from `.nf-chatstream` so programmatic positioning is immediate, and
  added `programmaticScrollRef` around `scrollToPosition()` in `ChatStream.tsx` so scroll events caused by our own
  positioning are ignored by `handleScroll()`. Manual scrolling to the top still loads older messages and keeps the
  reading anchor (`scrollTop 3255`, 60 rows in the test).
- **Regression test**: new `scripts/ui_verify_scroll.py` (Playwright Chromium, per-frame `requestAnimationFrame`
  sampling of `scrollTop`/rows for Long, Short and Medium rooms). Before the fix 3 of 5 checks failed; after the fix
  **5/5 PASS**: long room opens directly at the bottom with no motion and 30 rows, short room opens at top with 4
  rows, switching short -> long lands at bottom with no animation, medium room does not auto-pull its older page, and
  manual wheel-up still loads older messages. Also ran **5/5 PASS** against the installed renderer assets
  (`STUDIO_STATIC_DIR=...\resources\renderer`). Evidence: `docs/evidence/ui-verification-scroll.json`.
- **Regression checks**: `npm run build:frontend` (tsc + Vite + mobile PWA copy) exit 0; `scripts/ui_verify_v9.py`
  **8/8 PASS**, 0 contrast findings; anti-slop audit **PASS** (0 HIGH, 61 medium, 0 low across 60 UI files, browser
  evidence 0 findings).
- **Installed build**: rebuilt installer `release/NeuroForge-Studio-Beta-Setup-2.0.0-beta.1.exe` **788,191,189
  bytes**, sha256 `916f0a181ae4715184d931e08f219a1a211e901aa704159ba2afcdd93071297f`, installed silently in 177.3 s
  (exit 0). Installed renderer CSS and JS hashes match `desktop/frontend/dist`; installed CSS no longer has
  `scroll-behavior: smooth` on `.nf-chatstream`. Launched installed app on the real live data: `/api/health` ok,
  `/api/dashboard` 200 (4 projects, 9 agents), `/api/usage` 200 (`423,630` tokens / `496` cached / `99` requests
  preserved), no new backend-log error, main window `NeuroForge Studio Beta` running.
- **Limit**: scroll behavior was verified frame-by-frame in Chromium headless against the repo and installed renderer
  assets, not by manually watching the Electron window; the installed app was checked with its main window process,
  runtime health and API responses.

## Follow-up: Workspace rooms had no edit (rename / add-remove agents) (2026-12-27 18:40 UTC)

- **Symptom**: in the main Workspace, a project room (including one that already had an agent) showed only a delete
  button; there was no way to rename it, change its category/kind, or increase/decrease its agents. The user saw
  "rooms have no edit at all".
- **Root cause**: backend endpoints already supported `PATCH /api/rooms/{id}` (`update_room`) and
  `POST /api/rooms/{id}/agents` (`assign_room_agents`), and the separate SharedChat page had a "Room settings" dialog,
  but Workspace.tsx never called either endpoint: its only room modal was the create-room modal (plus the existing
  project-rename modal).
- **Fix (Workspace.tsx + theme.css)**: added a pencil edit button on every project room row (next to delete) and an
  edit icon in the active chat header. Both open a new "ویرایش اتاق" modal prefilled with the room name, kind, category
  and the current agents; the agent checkboxes can add or remove members before saving. Saving validates a non-empty
  name, calls `PATCH /api/rooms/{id}` then `POST /api/rooms/{id}/agents`, reloads the project rooms, and refreshes the
  sidebar, category groups, header name and header agent count; reopening shows persisted values.
- **Regression test**: new `scripts/ui_verify_room_edit.py` (Playwright Chromium, 14 checks): before the fix the sidebar
  and header edit controls were missing (exit 1); after the fix **14/14 PASS** on the repo build and **14/14 PASS**
  against the installed renderer assets (`STUDIO_STATIC_DIR=...\resources\renderer`). It covers sidebar + header edit
  buttons, prefill, empty-name rejection, removing Backend Dev and adding Frontend Dev, rename + category move to
  `Backend`, API persistence, header agent count `2 -> 3 -> 1`, and reopened modal checkboxes. Evidence:
  `docs/evidence/ui-verification-room-edit.json`, screenshot `docs/screenshots/v10-room-edit-modal.png`.
- **Regression checks**: `npm run build:frontend` exit 0; `scripts/ui_verify_v9.py` **8/8**, 0 contrast findings;
  `scripts/ui_verify_scroll.py` **5/5**; anti-slop audit **PASS** (0 HIGH, 61 medium, 0 low across 60 UI files,
  browser evidence 0 findings); backend `ruff check` clean.
- **Installed build**: rebuilt installer `release/NeuroForge-Studio-Beta-Setup-2.0.0-beta.1.exe` **788,191,292 bytes**,
  sha256 `2fc304f4e1dbe9c7ce5d507bfcb95d291060d083bf4827ceadb811c61ae9adef`, installed silently in 156 s (exit 0).
  Installed renderer CSS and JS hashes match `desktop/frontend/dist` and include `ws-room-edit-head` and
  `room-edit-name`. Launched installed app on live data: `/api/health` ok, `/api/dashboard` 200 (4 projects,
  9 agents), `/api/usage` 200 (`423,630` tokens / `496` cached / `99` requests preserved), no new backend-log error,
  main window `NeuroForge Studio Beta` running.
- **Limit**: room editing was verified in Chromium headless against the installed renderer assets and via the live
  installed app's health/dashboard APIs, not by manually clicking inside the Electron window. No backend code changed
  in this step (the APIs were already present); SharedChat's existing Room settings dialog was not modified.

## Follow-up: Team agents missing from Edit Room and room-independent Active Agents panel (2026-12-27 16:25 UTC)

- **Symptoms**: in the installed app, the `startup` room under `Neuroforge-Studio-landing` showed only Karen ticked in
  "ویرایش اتاق" even though the whole team had worked there; clicking any room never changed the count or list of the
  right-hand "Active Agents" panel.
- **Root cause 1 (data)**: read-only inspection of the live database showed `room_agents` for `room_94b874c4d493`
  contained only `agt_karen`, while the room's six user messages had replies from all 8 team agents (architect 8,
  backend 4, reviewer 4, product manager 4, DevOps 3, QA 3, UI/UX 3, frontend 3). Older builds broadcast ordinary
  messages to every agent and stored only internal advisory agents (`agt_core`/`agt_reviewer`/`agt_scout`) when the room
  was created; the later `_migrate_internal_room_assignments()` collapsed that internal-only roster to Karen alone. Chat
  history and room membership therefore diverged, and Edit Room honestly rendered `room.agents` = `[Karen]`.
- **Root cause 2 (UI)**: the right "Active Agents" panel rendered the global `agentList` (all 9 user-facing agents) and
  its count regardless of `activeRoom`, so every room looked identical.
- **Fix backend (`store.py`)**:
  - One-time, idempotent `_migrate_room_participants()` (marker `migration_room_agents_from_participation_v1` in
    `app_settings`) scans non-personal rooms and adds user-facing agents who authored messages there. Internal advisory
    agents and child subagents are excluded; personal/Direct rooms are untouched. The marker means a later deliberate
    removal in Edit Room is never undone on restart.
  - Explicit team delegation (`_build_team_delegation_plan` in the dispatch loop) now enrolls the assigned worker
    agents into the team/task room's `room_agents` via `assign_room_agents` before the workers start. Room-scoped
    Active Agents and Edit Room therefore include the whole assigned team, while ordinary messages still go only to
    the lead (Karen). Single @mentions and personal/Direct chats remain run-scoped and never change durable membership,
    preserving the existing `test_agent_mentions_collaborate_without_mutating_room_membership` contract.
- **Fix frontend (`Workspace.tsx`, `v2.css`, `theme.css`)**: new `activeRoomAgents` is derived from `activeRoom.agents`
  (in the global list order, Karen first). The Agents tab chip, a new count badge beside "Active Agents", a scope line
  (`Room: <name>`, or `All agents` on the welcome screen) and the agent rows now follow the selected room, update after
  Edit Room saves, and refresh on live `rooms.changed` events. A room with no agents shows 0 and a short hint.
- **Tests**: new `backend/tests/test_046_room_agent_membership.py` (2 tests: upgrade backfill + one-time marker;
  explicit team delegation enrolls assigned workers in a team room but not in a personal room, and an @mentioned
  non-member reply leaves membership unchanged). New `scripts/ui_verify_room_agents.py` (Playwright, 16 checks) covers
  room counts 3 -> 1 -> 2 -> 0 -> 3, room-scoped rows and scope label, Edit Room prefill, and the inspector updating
  immediately after saving new room agents. The backfill test failed before the backend fix; both new tests pass now and
  the full backend suite is **203 passed, exit 0** (including
  `test_agent_mentions_collaborate_without_mutating_room_membership`).
- **Regression checks**: `npm run build:frontend` exit 0; `npx tsc --noEmit` exit 0; `ui_verify_room_agents.py`
  **16/16**; `ui_verify_room_edit.py` **14/14**; `ui_verify_scroll.py` **5/5**; `ui_verify_v9.py` **8/8** with
  0 rendered contrast findings in Workspace/AI Hub dark and light; anti-slop audit **PASS** (0 HIGH, 61 medium,
  0 low across 60 UI files, browser evidence 0 findings); `ruff check backend scripts` clean.
- **Installed build**: runtime rebuilt with PyInstaller (`build_runtime.ps1 -SkipInstall`, exit 0), renderer built and
  installer rebuilt: `release/NeuroForge-Studio-Beta-Setup-2.0.0-beta.1.exe` **788,191,434 bytes**, sha256
  `b533360bda98bf3f543136ef15e45d52ed0a9ba9a7e6709bdb3c489d64791ba0`. Installed silently in 160.8 s (exit 0); installed
  CSS/JS hashes match `desktop/frontend/dist` and contain `active-agents-count`, `active-agents-scope` and
  `ws-inspector-count`; installed runtime exe timestamp 19:50. Live database backed up first to
  `C:\Users\10\AppData\Local\Temp\opencode\studio.db.bak-before-room-agents-20261227-1950`.
- **Live verification (read-only)**: launched installed app on the real data. `/api/health` ok, `/api/dashboard` 200
  (4 projects, 9 agents), `/api/usage` 200 with totals preserved (`423,630` tokens / `496` cached / `99` requests), no
  new backend-log error, main window `NeuroForge Studio Beta` running. Migration ran once: `room_94b874c4d493`
  (`startup`) went from 1 to **9 members** (Karen + all 8 team agents), marker
  `migration_room_agents_from_participation_v1 = {"rooms": 1, "agents": 8}`, DB integrity `ok`. Read-only Playwright
  against the installed renderer on the live backend passed **9/9** checks (`docs/evidence/installed-live-room-agents.json`):
  startup shows `Active Agents 9` with all 9 names and `Room: startup`, Edit Room has all 9 checkboxes checked, switching
  to `Goal Mode` changes the panel to `1` (Karen) and `Room: Goal Mode`, and switching back restores 9. Screenshot:
  `docs/screenshots/v11-installed-startup-room.png`; isolated-test screenshots: `docs/screenshots/v11-room-active-agents.png`,
  `docs/screenshots/v11-room-edit-team.png`.
- **Limit**: the live-data browser check opened Edit Room and read the checkboxes without saving (read-only); the save
  path was verified in the isolated Playwright/API test. Checks ran in headless Chromium against the installed renderer
  and live backend, not by manually clicking inside the Electron window. Explicit team enrollment and the @mention /
  personal-room non-mutation contract were verified with deterministic backend stubs, not a live long provider run.
