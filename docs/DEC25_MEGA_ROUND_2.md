# Dec 25 Mega Round 2 — real teams, NCE/Terminal/GitFlow/Graph fixes, i18n, stronger voice

This round addressed the 10-screenshot bug report plus the steer messages on the live Beta build. All changes were
verified against the source tree, the rebuilt frozen runtime, the rebuilt installer, and the installed Electron app.

## What changed

### 1. Real concurrent multi-agent work + live team visibility
- `agent_team._team_candidates` / `choose_team_delegation` now consider **every active non-super, non-internal agent**
  (mentioned agents first); `STUDIO_TEAM_MAX_WORKERS` defaults to 8 (clamped 2..12). Paused/disabled/offline agents are
  excluded even if a stale room snapshot still lists them.
- `store._run_team_delegation` runs all selected specialists concurrently through `ThreadPoolExecutor` +
  `as_completed`; each assignment updates live in `run.meta.team_orchestration` (`_update_team_assignment`, protected
  by `_TEAM_META_LOCK`), posts start/done/failed messages to the room, and failures are supervised by Karen with a
  visible `team-supervision` notice; Karen synthesizes after workers finish. A single explicit specialist mention stays a
  direct collaboration (no auto team broadcast).
- `store._reconcile_agent_statuses` derives working/idle from active runs, in-progress run tasks and team assignments,
  resets stale `working` → `idle`, and preserves terminal subagent/workflow states such as `done`. Called from
  `list_agents()` and `_finish_run`, keeping Workspace, Operations, Agents and chat status in sync.
- Frontend `ChatStream` renders a live **Team activity** card on the triggering user message (all assignments, roles,
  tasks, done/failed counters, live `running`/`finished` state) plus activity chips for worker done/failed and Karen
  supervision.

### 2. Fast-chat pre-filter
- `karen.is_ordinary_chat` / `is_agent_activity_query`; greetings, chit-chat, status/agent-activity questions and
  general questions bypass the NeuroForge v2 advisory (`skip_reason = ordinary_chat_prefilter`), while code/file
  questions (file extensions, paths, code fences, URLs) and work requests still get the real advisory.
- Agent activity reports ("امروز چه خبر بوده؟", "what have agents been doing today?") are answered instantly from the
  Studio DB by `_handle_activity_report` (`artifact.action = agent-activity-report`) with no model or advisory call.
- `/api/nce/intelligence` (framework-aware editor suggestions) is cached per invocation on the frontend so fast replies
  and page interactions are not slowed by repeated detection.

### 3. Workspace UX
- Clicking a project room in the tree opens the chat in place and no longer switches the left sidebar from Projects to
  Agents (agent jump only from explicit "open agent" actions).
- Right-clicking a left-sidebar agent card (and inspector agent row) opens the edit/open context menu; the dialog
  covers model/provider switch, consultant and prompt-enhancer settings.
- New `NumberInput` (`components/NumberInput.tsx`) lets users clear/type digits freely and clamps only on blur/Enter
  (no snap-to-64 while typing, no inability to delete the last digit). Used for consultant/prompt-enhancer max tokens,
  Goal Mode decimals/hours and schedule intervals.
- Completed-run todo lists in the Workspace Tasks inspector are state-controlled (`openRunIds` + `onToggle`) and stay
  open across live re-renders and tab switches.

### 4. NCE Code Environment
- File tree renders real nested hierarchy (children indented under parents; `data-depth`/padding grows per level) with
  distinct per-extension icon colors (Python, JS/TS, HTML, CSS, JSON, Markdown, config, shell, PHP, Go, Rust, Java, C,
  Ruby, XML, images, media).
- Code page fits the viewport and scrolls internally (`.nf-code-editor .cm-editor` constrained; `.cm-scroller`
  scrolls; outer page does not). Fullscreen button fixes the page across the whole viewport (`max-width:none`,
  full `100vw/100vh`), Esc exits.
- All CodeMirror tooltips (autocomplete list, completion info, lint diagnostics, search/replace panel) use the dark
  readable theme (dark background, light text).
- New `nce.detect_frameworks` + `nce.intelligence` + `FRAMEWORK_COMPLETIONS`: Django, Flask, FastAPI, React, Next.js,
  Vue, Express, Laravel, Tailwind, plus project symbols and generic language snippets. Editor passes these as an
  explicit autocomplete source; `/api/projects/{id}/nce/intelligence` exposes them; diagnostics report frameworks.
- `nce.toolchain_assistant` returns structured readable `blocks` (project/framework detection, ready tools, missing
  tools with hints, runnable/test commands, Python note) plus a plain-text `answer`; NCE Tools tab renders these as
  readable paragraphs and command chips (no raw dict/JSON dump). Framework commands included (e.g. Django
  `runserver`, `makemigrations`, `migrate`, `test`, `createsuperuser`).
- Whole-project Python debug mode: `POST /nce/debug/start` accepts `run_id` (e.g. Django `manage.py runserver`) or
  `custom_command`; `start_debug` resolves the run config under the project's selected interpreter with pdb;
  `POST /nce/debug/stop` and `debug_command` restored/available. Debug tab offers "دیباگ کل پروژه" / "یک فایل Python",
  run-config select, stop button and readable output.

### 5. Terminal (real project shell)
- New `backend/studio_backend/terminal.py` `ProjectShell`: line-oriented shell bound to the project folder with
  built-ins that work on Windows (`ls`/`dir`, `cd`, `pwd`, `cat`/`type`, `clear`/`cls`, `help`, `exit`) and real child
  processes for everything else. `python`/`python3` commands use the project's selected interpreter (path safely
  substituted via lambda — no backslash-escape bug). `Ctrl+C`/interrupt kills the running process tree (`taskkill /T /F`
  on Windows) and returns the prompt. The terminal WebSocket emits `ready` (project cwd + shell), `prompt`, `output`,
  `clear`, `exit`; frontend renders a readable prompt per command, busy indicator ("running…") and Ctrl+C / Reconnect
  buttons.
- Verified end-to-end: `ls` lists project files; `python server.py` prints startup output; `Ctrl+C` stops it in ~0.4 s
  and the shell prompt returns for further commands.

### 6. GitFlow (GFI)
- `normalize_github_url`, `set_remote`, `github_create_repo` (official GitHub REST API, token required, honest
  `needs_token`/HTTP error messages, never auto-pushes). Routes: `POST /api/projects/{id}/gitflow/remote`,
  `POST /api/projects/{id}/gitflow/github/create`. Overview GitHub card lets users connect/change origin by URL,
  create a new repository (private checkbox), and see token requirements.
- Commit flow explicitly commits **all** dirty files (`git add -A`), preview requires confirmation and reports
  `all_files`; UI button reads "Commit همه (N فایل)".
- Assistant new intents: `connect_github_plan`, `create_github_repo_plan`, `connect_github_help`, `remote_status`,
  `commit_all_plan`, `commit_all_no_changes`; steps carry endpoint/payload/confirm metadata and the UI executes plan
  steps after confirmation (fixed endpoint normalization so `/gitflow/commit` is not doubled).
- Any other Git/team question falls back to `freeform_question` (`needs_llm: true`) with a state-based answer and a
  live repository snapshot; the assistant route adds an auxiliary-model elaboration in the user's language when a
  provider is configured.

### 7. i18n UI
- New `lib/i18n.tsx` (`LanguageProvider`, `useI18n`, `LanguageSwitcher`, `LanguageChooser`): six languages — فارسی
  (default/RTL), English, العربية (RTL), Türkçe, Русский, हिन्दी. First-run chooser appears when no language is stored
  locally or in settings; choice is persisted locally and via `PATCH /api/settings {ui_language}`; `html lang/dir`
  updates. Language can be changed from the Workspace topbar, the light topbar, or the AI Hub settings card.
- Shell navigation, page titles, Workspace sidebar/composer, Memory viewer, AI Hub language card and key labels are
  translated; AI replies are never constrained to a UI language (they follow the user's chat language as before).
- Backend settings include `ui_language` (default `""`; validation accepts `fa, en, ru, tr, hi, ar` and rejects others
  with 400; emits `settings.changed`).
- Older browser verification scripts now preseed `nf.studio.lang = fa` in localStorage to represent a returning user.

### 8. Graph page caching + zero-edge layout
- `GET /api/projects/{id}/graph` now defaults `refresh=false`; `store.project_graph` computes a fast file signature
  (relative path|size|mtime_ns, excluding heavy dirs) and stores it in `.neuroforge/graph/studio_cache.json`. First
  open builds (`rebuilt: true`), later opens call the engine with `--no-build` (`cached: true`), and the graph rebuilds
  automatically only when project files change (or when the user clicks rebuild / `refresh=true`).
- Frontend auto-loads with `refresh=false`; concurrent project switches queue the newest load instead of dropping it,
  stale responses from an old project are ignored, and zero-edge graphs lay out isolated nodes on a padded grid inside
  the canvas instead of forcing them onto borders/dots.

### 9. Stronger speech-to-text
- `VoiceService` now defaults to the bundled **faster-whisper-small** model (more accurate than base) with improved
  decode parameters (`beam_size=5`, `best_of=5`, temperature fallback, VAD silence 300 ms, no-speech/compression
  thresholds). When network access is available and `STUDIO_VOICE_AUTO_DOWNLOAD`/`STUDIO_WHISPER_TURBO_AUTO` are not
  disabled, `large-v3-turbo` (deepdml/faster-whisper-large-v3-turbo-ct2) is downloaded once in the background into app
  data with progress state exposed in `/api/voice/status` (`strong_model`), then selected automatically; explicit
  `STUDIO_WHISPER_MODEL=base|small|large-v3-turbo` pins the choice. Offline builds keep working with bundled base+small.

## Verification (2026-12-25)

- **Backend**: `.venv\Scripts\python.exe -X utf8 -m pytest backend/tests -q --tb=short` → **139 tests collected, exit 0
  (all pass)** after the final backend changes. New `backend/tests/test_034_mega_round.py` covers team candidates &
  concurrent limits, status reconciliation (including done preservation), ordinary-chat prefilter, DB activity report,
  graph cache/reopen/rebuild-on-edit, Django framework intelligence & readable toolchain blocks, `ProjectShell`
  built-ins/Ctrl+C interrupt, terminal WebSocket, whole-project pdb debug + debug commands, GitFlow remote/create-repo
  honesty & assistant plans/commit-all/free-form LLM fallback, `ui_language` settings and voice status fields.
  `ruff check backend/studio_backend backend/tests scripts packaging` → all checks passed.
- **Browser E2E**:
  - `scripts/ui_verify_v6.py` (new) — **34/34 PASS** in source mode (`docs/evidence/ui-verification-v6.json`,
    screenshots `docs/screenshots/v6-01..16`): first-run chooser/six languages, switching & persistence from
    Workspace/AI Hub, room click keeping sidebar, agent right-click menu, NumberInput 512/987→98 behavior, live team
    activity card ending with all workers done & lead synthesis, completed todo details staying open, nested tree &
    distinct icon colors, viewport fit & internal editor scroll, fullscreen, Django completion popup with dark tooltip,
    readable toolchain blocks & commands, terminal `ls` + `python server.py` Ctrl+C stop (0.43 s), GitHub remote by URL,
    token-less create-repo honesty, assistant commit-all plan executing with confirmation and committing both nested
    files, free-form assistant with mock model, graph first-build vs reopen cache and zero-edge positions inside canvas.
  - `scripts/ui_verify_v5.py` — **42/42 PASS** both in source mode and frozen-runtime mode (latest evidence
    `docs/evidence/ui-verification-v5.json`, frozen runtime; v5 script made race-safe when rooms load slowly).
  - `scripts/ui_verify_v4.py` — **20/20 PASS** in source mode (`docs/evidence/ui-verification-v4.json`).
  - `scripts/verify_electron_browser.py` against the **installed** app — **10/10 PASS**
    (`docs/evidence/electron-browser-verification.json`), isolated appdata; Electron browser verification now dismisses
    the first-run language chooser like a returning user, and the fullscreen page paints to the bottom
    (brightness 304 vs threshold 140).
- **Frozen runtime** (`runtime-dist/neuroforge-studio-runtime.exe`, 706.2 MB, sha256
  `d6fea1980099fe0d15580a1a371ea17e801d3ac1caf111dac9cd40fdf1ac49dd`):
  - `scripts/verify_runtime.py` → `docs/evidence/runtime-verification.json` **ok: true** (34 MCP tools incl. gvei/gpci/qep,
    frozen `ere`, identity, voice `stt_engine: faster-whisper-small`, bundled base+small, engine/tts).
  - `scripts/verify_frozen_voice.py --audio D:\ai-video\samples\test-speech-en.wav` →
    `docs/evidence/frozen-voice-whisper.json` **ok: true**: 10 s speech sample transcribed by the frozen runtime with
    bundled `faster-whisper-small` in **13.31 s**, text (English): "Hello, this is a short English test for Instagram
    video. Arya's Obspidina.".
- **Installer/installed app**: rebuilt `release/NeuroForge-Studio-Beta-Setup-2.0.0-beta.1.exe` (842,069,476 bytes, sha256
  `3aeb56f24a990301d1cce3c13bbe6bbdfbfeaadcb29afe58b6c1f2ac8ed2f31b`), silently installed to
  `F:\Users\10\AppData\Local\Programs\NeuroForge Studio Beta` (runtime exe timestamp/size updated: 740,464,175 bytes),
  `--smoke` → `ok: true`, `runtime.mode: bundled-runtime`, dev data dir isolated, runtime 2.0.0-beta.1. Live database
  `C:\Users\10\AppData\Roaming\NeuroForgeStudioBeta\data\studio.db` was not touched by this verification round
  (sha256 `8bdd5d3c5fe86abfaf6aa4a569cb181e89fcd15c45c059c5c417aea0a229e9e8`, mtime 12:06:19 unchanged before/after).

## Follow-up fixes (steer round, same day)

- **Ordinary chat vs agent report vs news**: `is_agent_activity_query` is now limited to explicit agent/team/task activity or report requests; bare «امروز چه خبر بوده؟» is a general news query (`is_news_query`), and any non-programming question without code/project/engineering hints goes through the fast chat lane (`is_general_chat`). `karen.NEWS_QUERY_RE`, `ENGINEERING_HINT_RE` and code-reference blocking keep real engineering questions on the NeuroForge advisory.
- **Fresh news lookup** (`backend/studio_backend/news.py`): Google News RSS search/top stories plus localized fallback feeds (BBC Persian, Euronews فارسی, BBC News, NPR; other languages via BBC feeds). Persian top stories prefer Persian-language feeds; topic requests extract a short query («فوتبال», «AI») and pass it to the news lookup. Answers use a deterministic readable digest (source names + links, up to 5 items) when no HTTP model is available; when an HTTP model is configured it receives the headlines as untrusted data and writes a short summary; network failure returns an honest «نتوانستم خبر تازه‌ای بگیرم» message with no fabricated headlines. Dispatch actions: `news-answer` / `news-unavailable`, with `evidence.news` (query, count, source, items, fetched_at, live, error) and run meta `news_query`/`news_items`.
- **Project/folder request fixes**: «یه پوشه بساز … پروژه جدید … درایو D …» now parses as `project.create` on the requested drive instead of `folder.create` inside the currently open project; generic descriptions (نرم‌افزار/سایت/اپ/…) or verb phrases («بسازیم تو درایو D») are never used as project names; the name is asked via a clarify question and the answer resumes the original request (folder created on the requested drive, e.g. `D:\NeuroForge Studio Beta`, with default room). Explicit subfolders inside an existing project still use `folder.create`, and a bare folder request asks for a name instead of creating a folder named «بساز».
- **Deterministic Karen actions skip NeuroForge v2 advisory**: project/folder/room/agent creation and run-stop intents run through Karen's deterministic action path (`skip_reason = karen_deterministic_action`) instead of the NeuroForge v2 engineering advisory.
- **Stop status fix**: `cancel_run` immediately marks the run, in-progress tasks/todos and team assignments `cancelled`, reconciles all agents from working → idle, and removes the active run from status sources even while the provider call is still unwinding; `run.cancel_active` excludes the stop-request run itself and now recognizes «متوقفش کن / ادامه نده / همین کار رو متوقف کن». `TeamActivityCard` shows cancelled/stopped assignments as stopped, not «در حال کار…».
- **Personal chats outside projects**: the Workspace Projects sidebar filters personal/Direct rooms out of every project tree and lists them once in a top-level «چت‌های شخصی / Direct chats» section (deduped per agent, preferring the active project); the Agents tab stays the agent-centric view.
- **Fullscreen below Electron titlebar**: `html.electron-shell .nf-code-page.nce-fullscreen` starts at `top: 36px` with height `calc(100vh - 36px)`, so the title/header and the three buttons (Exit full screen, Refresh tree, Hide terminal) stay visible instead of sliding under the custom titlebar.
- **Graph reopen without building flicker**: graph data/last-built/git info are cached per project in a module-level map while the app is open; reopening the tab renders cached nodes immediately and checks `refresh=false` quietly in the background (`loading` stays false), with wording «در حال بارگذاری…» instead of «در حال ساخت…»; the actual build message only appears on a first build with no cached data.

## Follow-up verification

- Backend: `pytest backend/tests -q --tb=short` → **143 tests collected, exit 0 (all pass)**; ruff clean. `test_034_mega_round.py` now has 17 tests (news query/lane with mocked headlines, offline honesty, model headline injection, news RSS/fallback parsing, project/folder intent + clarification resume on a temp drive, no-folder-in-Portfolio assertion, advisory skipped for deterministic management intents, immediate cancel statuses + stop-chat targets previous run).
- Live routing smoke (real store, default Karen/OpenCode CLI, no mocks): «امروز چه خبر بوده؟» → `news-answer` from BBC Persian in 1.62 s; «ایجنت‌ها دارن چیکار می‌کنن؟» → `agent-activity-report` in 0.53 s; «پایتخت فرانسه کجاست؟» → `fast-answer`.
- Browser E2E: `ui_verify_v6.py` **36/36 PASS** (adds top-level direct chats, Electron-shell fullscreen layout with all three header buttons visible, graph reopen flicker check; latest evidence `docs/evidence/ui-verification-v6.json`); `ui_verify_v5.py` **42/42** source and **42/42** frozen runtime; `ui_verify_v4.py` **20/20** source.
- Runtime rebuilt: `runtime-dist/neuroforge-studio-runtime.exe` 740,484,791 bytes, sha256 `756dcdd463d992d1b742ab0e0193ac02f707361e6f796a505282034ec0982ff3`; `verify_runtime.py` **18/18 ok**; `verify_frozen_voice.py` **3/3 ok** (frozen `faster-whisper-small`, 10.1 s on the real sample).
- Installer rebuilt: `release/NeuroForge-Studio-Beta-Setup-2.0.0-beta.1.exe` 842,089,008 bytes, sha256 `50d5fa5bd3d74549c750f3fd5a5e9f5cdc865aa235b23acf7144f3e6fe88f995`; silently installed to `F:\Users\10\AppData\Local\Programs\NeuroForge Studio Beta`; `--smoke` ok (`bundled-runtime`, 2.0.0-beta.1); installed Electron browser verify **10/10 PASS** with isolated appdata. Live DB (`studio.db`, sha256 `075229f80ff9e8b3564539b5a68a64afc651b8548ea6f022a845c3e2414ede93`, mtime 15:15:05) was unchanged before/after this verification round.
- Note: no leaked Claude Code source was used; the fixes follow open patterns already in the project (OpenCode/DeepSeek-style deterministic tool actions, explicit guardrails, cached reads). Fullscreen was verified in the browser under the `electron-shell` class and the installed Electron app passed its shell/browser checks; a dedicated screenshot from inside the installed fullscreen code page was not captured.

## Not verified / limits
- Real microphone capture inside the packaged Electron window was not exercised; speech-to-text was verified through the
  frozen runtime HTTP endpoint with a real 10 s WAV sample.
- The optional `large-v3-turbo` background download was not completed in tests (only its background/status fields and
  explicit-disable flags were verified; offline bundled `small` transcription was verified).
- Real GitHub repository creation/push was not executed against a live token; URL normalization, remote set/change,
  commit-all and repo creation were verified with mocked HTTP responses and token-missing honesty checks.

## Status-truth, Operations, chat-open, path/name and startup round (Dec 26)

Reported by the user: agents showing "Working" with no work (Karen always working), Operations not showing live work,
chat/history not opening while a run was active, a location answer ("تو درایو D") becoming the project name, and about
one minute of start-up before the runtime is ready. Plus: co-work and intelligence must reach OpenBot level.

### Root causes (evidence)
1. **Stuck run row.** The live database had exactly one run still `running` from the previous day
   (`run_5d090852b8d0`, target `agt_karen`, one `in_progress` run task). `_reconcile_agent_statuses` trusted any run row
   with an active status, nothing closed interrupted runs on start, and no watchdog existed, so Karen stayed "working".
2. **Operations.** The page refreshed runs/messages on events but never re-fetched agents, treated only `running` as
   live, and had no global live indicator.
3. **Room opening during work.** The pending-room effect cancelled its own in-flight attempt whenever the rooms/projects
   state changed (constant while a run is active) and then cleared the pending id, so the click did nothing;
   `openRoomById` also silently did nothing when the room was not in the cached list.
4. **Location answer as project name.** Model-planned `project.create` actions were not validated, so a drive/path
   answer could land in `name`; the deterministic parser also returned the first word of a clarify answer as a path.
5. **Start-up.** The frozen runtime was a 740 MB PyInstaller one-file executable that re-extracted itself on every
   launch (`--version` alone took 21.2 s; the app needed about a minute).

### Fixes
- **Truthful status** (`store.py`): live-run registry (run -> owning worker thread), start-up recovery that closes
  interrupted runs/tasks/team assignments and idles stale agents (runs updated in the last 120 s are left alone so a
  sibling process is not cancelled), an in-session watchdog in the scheduler tick, and reconcile that only trusts live
  `running`/`queued` runs (`waiting_input` no longer keeps agents working).
- **Operations** (`Operations.tsx`, `v2.css`): always-visible live strip (`data-live-strip`), agent refresh on events,
  `queued` counts as live, agent rows show the current task.
- **Room opening** (`Workspace.tsx`): no self-cancelling effect, backend fetch fallback when the room is not cached,
  visible error when it really cannot be opened.
- **Project name guard**: the executor validates the name and treats a drive/path answer as the location
  (`app_action_catalog.sanitize_args` for model plans, planner prompt rules, clarify resume keeps the location, parser
  no longer turns a plain answer word into a path).
- **Start-up**: the runtime is now a PyInstaller **onedir** build (`--version` 21.2 s -> 1.14 s; installed app
  `--smoke` 11.2 s). Electron, packaging and every verification script resolve both layouts.
- **Co-work**: workers end with a `RESULT/FILES/CHECKS/BLOCKER` block, a failed part is retried once with the failure as
  feedback, and the lead synthesis prompt verifies each result before answering.
- **Packaging**: `win.signAndEditExecutable: false` plus `scripts/after_pack_resources.js` (same app-builder-lib
  resource edit with retries) because electron-builder's own step intermittently failed to reopen the freshly written
  210 MB executable on this machine.

### Verification
- Backend: `pytest backend/tests -q --tb=short` -> **151 tests, exit 0**; ruff clean. New `test_035_status_truth.py`
  (8 tests) covers start-up recovery, stale/waiting/live runs, the watchdog, the project-name guard and clarify resume.
- Browser E2E: `scripts/ui_verify_v7.py` **10/10 PASS** (restart closes the interrupted run and idles agents, Ops idle
  strip, live strip + working agents during a run, a room with history opens while another run is active, no agent
  working after the run); `ui_verify_v6.py` **36/36**, `ui_verify_v5.py` **42/42** on the new frozen onedir runtime,
  `ui_verify_v4.py` **20/20**.
- Frozen runtime: `verify_runtime.py` **18/18**, `verify_frozen_voice.py` **3/3** (bundled `faster-whisper-small` under
  `_internal/models`, 17.1 s on the real sample).
- Installer rebuilt: `release/NeuroForge-Studio-Beta-Setup-2.0.0-beta.1.exe` 787,802,078 bytes, sha256
  `acb600351877c99a6aa9e4cdaecd5e517ab0ec2e41bf07e9ef280e20cd738913`; silently installed; installed runtime `version`
  3.3 s cold / 1.1 s warm; app `--smoke` **11.2 s** (was about a minute); installed Electron browser verify **10/10
  PASS**. The live database was not touched by this round (sha256 `e0e1c925...16600f6`, mtime 04:27:01 before/after).
- NeuroForge Quality Gate: **PASS** (`.neuroforge/evidence/dec26-status-truth-2444a1655dd1.json`, 56 findings, none
  critical/high). `scripts/nf_verify.ps1` runs the gate with the unpacked build outputs moved out of the scan scope.

### Not verified / limits
- The onedir payload is about 1.07 GB unpacked; the installer compresses it to 788 MB, so a full install takes ~4.5 min.
- Real microphone capture, the optional `large-v3-turbo` download and a live GitHub push were not exercised (unchanged).
- "OpenBot-level" co-work was approached with concrete mechanisms (structured reports, bounded retry, lead verification,
  truthful live status); it is not a claim of parity with OpenBot's full harness.

## Dec 26 - AI-first control plane, rename, personal chats, Persian rendering, Studio CLI

This round answered the second Beta bug report (rename broadcast to 8 agents, wrong project name, personal chats under
projects, garbled Persian, no rename after creation) and the steer "the app should take all its intelligence from the
model". Design and plan: `docs/superpowers/specs/2026-12-26-ai-first-control-plane-cli-design.md` and
`docs/superpowers/plans/2026-12-26-ai-first-control-plane-cli-plan.md`.

### 1. The model decides, the app executes
- `karen_turn.py` asks Karen's model, once per turn, what the message needs: `mode` in `actions | ask | answer | work |
  team`, plus `reply`, `question`, `actions`, `team{agents,brief,tasks}` and `project_id`. The prompt carries the live
  Studio state (projects, rooms, agents, catalog) and the user's message.
- `store._karen_turn_plan` runs it before the deterministic planner and stores the decision in `run.meta.karen_turn_plan`;
  a visible run task ("تصمیم‌گیری کارن با مدل") shows what the model chose. `_karen_turn_reply` executes `actions`,
  asks `question`, answers `reply`, and `_team_plan_from_turn_plan` starts a team run **only** when the model chose
  `team`. `_build_team_delegation_plan` therefore no longer broadcasts a rename or a small edit to every specialist.
- Nothing depends on the model for safety: only whitelisted catalog actions run, `app_action_catalog.sanitize_args`
  refuses a location/phrase/generic word as a project name, the executor validates every action, destructive actions
  still need an approval card, and the team size cap stays.
- Fallback: no model connected, a timeout or unusable JSON returns `None` and the deterministic planner handles the
  message exactly as before. `STUDIO_KAREN_AI_FIRST=0` forces the old path (the test suite uses it).
- `POST /api/karen/plan` and `studio plan` show the decision without executing anything.

### 2. Rename after creation
- `karen.parse_intent` learned `project.update` (by id or name, with `current_room`), the executor resolves the project
  and refuses locations and sentence fragments, and the deterministic path asks a short question when the name is
  invalid instead of using it.
- UI: Projects page edit dialog (`data-testid="project-edit"`), Workspace sidebar pencil (`data-project-rename"`), and
  chat ("اسم پروژه X رو بذار Y" -> one action, no team card).

### 3. Personal chats outside every project
- One hidden system project (`context.system == "direct"`, "چت‌های شخصی") holds one personal chat per agent;
  `list_projects()` hides it and `GET /api/direct-rooms` lists its rooms. Runs and timeline rows of those rooms move with
  them.
- Start-up migration merges duplicate personal chats (per agent, then by name for orphans whose agent is gone) inside one
  transaction, after a timestamped `studio.db.bak-direct-rooms-*` backup. Dry run on a copy of the live database:
  8 rooms -> 4, 66/66 messages preserved. The live database was never written by this round.
- Frontend: `StudioContext.directRooms` + `refreshDirectRooms`, a top-level "چت‌های شخصی" section in the Workspace tree,
  and a personal-chat header that shows no project name.
- Opening an agent's personal chat stays instant: the room returned by `POST /api/agents/{id}/room` is put into the list
  right away (`upsertDirectRoom`) and the list refresh runs in the background, and `_room_from_row` now reads only the
  project's name and path instead of mapping the whole project. Measured on the same path: `ensure_direct_room`
  194 ms -> 53 ms, `list_direct_rooms` 192 ms -> 39 ms, `get_room` 114 ms -> 32 ms.
- A personal chat created through `POST /api/projects/{id}/rooms` with kind `personal` is listed top-level and adopted by
  `ensure_direct_room` instead of being duplicated.

### 4. Persian rendering
- `terminal.py` prints ASCII only; the Persian hint is HTML (`dir="rtl"`, Latin runs in `<code dir="ltr">`) rendered by
  `TerminalPane` as `.nf-term-hint`. File content and process output are untouched.
- Chat: `.nf-msg-body .md code` is `direction: ltr; unicode-bidi: isolate`, so a Windows path inside a Persian sentence
  keeps its own order.

### 5. Studio CLI + scenarios
- `studio_backend/cli.py`: `studio` subcommand with an in-process server, an HTTP/WebSocket client and commands for
  projects, rooms, messages, runs, agents, providers, settings, memory, tasks, direct chats, `plan` and `scenario`.
  It defaults to an isolated temp data dir (`--data-dir`, `--live`, `--url/--token`).
- `studio_backend/cli_scenarios.py`: a scripted OpenAI-compatible stub model plus six scenarios (`core`, `management`,
  `team`, `direct`, `planner_fallback`, `safety`) that drive the real app end to end and write `scenario-report.json`.
  `studio plan` shows what the model would decide without executing anything.

### Verification
- Backend: `pytest backend/tests -q --tb=short -rf` -> **183 tests, exit 0**; ruff clean. New files:
  `test_036_cli.py`, `test_037_cli_scenarios.py`, `test_038_ai_first.py`, `test_039_rename.py`,
  `test_040_direct_rooms.py`, `test_041_terminal_ascii.py`, `test_042_planner_robustness.py`.
- Studio CLI: `studio scenario` on an isolated data directory -> **40/40 checks** (`core`, `management`, `team`,
  `direct`, `planner_fallback`, `safety`), report in `docs/evidence/cli-scenarios-report.json`. The installed runtime
  runs the same scenario: `studio scenario core` -> **11/11**.
- Browser E2E: `ui_verify_v8.py` **15/15** (rename dialog, personal chats, chat rename through the model, terminal hint,
  LTR path in chat); regressions `ui_verify_v7.py` **10/10**, `ui_verify_v6.py` **36/36**, `ui_verify_v5.py` **42/42**,
  `ui_verify_v4.py` **19/20**.
- Frozen runtime rebuilt from the lock source `D:\NeuroForge-v2` (commit `e4c60f1`, engine `2.0.0-beta.1`); installer
  rebuilt: `release/NeuroForge-Studio-Beta-Setup-2.0.0-beta.1.exe` 787,884,524 bytes, sha256
  `46906898aa5f616f452ff6d44b8a33d71393ebf2d5d98035f4456e0d54cab26b`; silently installed over the existing per-user
  install; `--smoke` ok (bundled runtime, engine `2.0.0-beta.1`, renderer from the install); installed Electron browser
  verify **9/10**; installed runtime `studio scenario core` **11/11**.
- The live database was not written by this round (sha256 `a2563a0f...7039f2`, unchanged).

### Not verified / limits
- The turn planner was exercised with a scripted OpenAI-compatible stub model (CLI scenarios, `test_038_ai_first.py`,
  browser E2E). A real provider's answer quality, latency and malformed replies are untested here.
- `/api/karen/plan` and `studio plan` were verified manually (a plan is returned, nothing is executed, an unusable
  answer reports `fallback: true`); they have no automated test.
- Real microphone capture, the optional `large-v3-turbo` download and a live GitHub push were not exercised (unchanged).
- The `< 1.0 s` timing asserts in `test_028_team_fast_lane.py` can flake on a loaded machine; they passed in the final
  full-suite run and in isolation.
- `ui_verify_v4.py` reports 19/20: `agent_chat_header_visible_immediately` measured 3140 ms against a 3000 ms budget on
  this loaded machine (the chat does open; this round cut the path from more than 5 s to about 3 s).
- The installed Electron browser verify reports 9/10: `browser_fullscreen_painted_to_bottom` fails because the first-run
  language chooser covers the page in the isolated verification profile (the captured host screenshot shows the dialog).
  The embedded browser itself loads the page, navigates, goes back/forward and saves a screenshot through IPC and the API.
- The personal-chat migration runs at the next start of the installed app: it backs up `studio.db` first
  (`studio.db.bak-direct-rooms-<timestamp>`) and merges duplicate personal chats. The dry run on a copy of the live
  database turned 8 rooms into 4 and kept all 66 messages; the live database was not written by this round.

