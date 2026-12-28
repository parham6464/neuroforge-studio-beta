# NeuroForge Studio — architecture

## System map

```text
+---------------------------------------------------------------+
|  Electron desktop host (desktop/electron)                     |
|  window, menu, folder picker, spawn sidecar, --smoke mode     |
+-----------------------------+---------------------------------+
                              | loopback HTTP + WebSocket (token)
+-----------------------------v---------------------------------+
|  Studio backend: neuroforge-studio-runtime.exe (PyInstaller)  |
|  FastAPI + Uvicorn + SQLite + EventBus + PluginRegistry        |
|                                                               |
|  projects -> rooms -> sessions -> messages -> communication    |
|  agents -> adapters -> real engines                           |
|  workflows, tasks, timeline, memory, snapshots, approvals      |
|  benchmark lab, privacy/audit, voice proxy                    |
|                                                               |
|  bundled NeuroForge v2 package + CLI + MCP                      |
+------------------+--------------------------+-----------------+
                   | subprocess               | stdio JSON-RPC
         real NeuroForge CLI          MCP clients (OpenCode,
         (plan/analyze/impact/        Claude Code, Codex)
          security/verify/deps/               ^
          benchmark-ai-first/assist)          |
                   |                external providers (opt-in)
        local project folder       OpenAI-compatible/Ollama HTTP,
        (read-only analysis;      configured CLI commands
         restore only after
         human approval)
```

The backend also serves the built React renderer when started with
`--static-dir` (packaged runtime passes `resources/renderer`), so Electron and
browser tests load the same `http://127.0.0.1:<port>/?token=<session>` origin
with no CORS or file:// complications.

## Repository layout

```text
desktop/
  electron/            main.js, preload.js (window + sidecar lifecycle + smoke mode)
  frontend/            React 19 + TypeScript + Vite + Tailwind UI
backend/
  studio_backend/      FastAPI app, store, bridge, adapters, vault, plugins, events
  tests/               pytest suite (16 tests, real NeuroForge + MCP + WS)
adapters/              integration templates/docs for OpenCode/Claude/Codex/API/local
runtime/               runtime.lock.json (engine source/version pointer, no engine copy)
packaging/             PyInstaller spec, electron resources (icon)
scripts/               build_runtime.ps1, build_installer.ps1, verify.ps1, ui verification
docs/                  design, architecture, harness adaptation, verification
examples/              small welcome project and tests if present
licenses/              third-party license texts bundled with the app
```

## Data model (SQLite: `studio.db` in the user data folder)

- `projects`: local folder, name, description, category, context JSON.
- `projects_rooms`: room kind (`personal|team|task`), category, description,
  linked files JSON (path, sha256, commit), auto-dispatch flag, active session.
- `room_agents`: many-to-many room assignments.
- `sessions`, `messages`, `session_events`: conversation state and append-only
  session event log; session projection replays events into messages, agent
  states and artifacts.
- `agents`: engine, provider, model, role, status, parent agent, honest
  `subagent_visibility`, config/capabilities JSON.
- `providers`: non-secret provider metadata only (no API keys).
- `timeline_events`: append-only engineering timeline (project, room, agent,
  type, title, detail, payload).
- `tasks`, `workflows`, `workflow_runs`, `benchmarks`, `memory_entries`.
- `file_snapshots`: external snapshot copies under `<data>/snapshots/<project>/`.
- `approvals`: protected operations and decisions.
- `audit_log`: outbound call/test metadata only (provider, host, model, ok,
  latency, usage counts); never message contents or secrets.

## Communication bus and event fan-out

1. User posts to `/api/rooms/{id}/messages` (`kind`, `recipient_id`, optional
   `artifact`).
2. Message is persisted, appended to `session_events`, added to timeline and
   broadcast on WebSocket as `message.created`.
3. Unless `dispatch=false` or auto-dispatch is off, a daemon worker resolves
   recipient agents (specific agent or all active room agents) and invokes each
   real engine adapter.
4. Each reply is stored as an agent message carrying an artifact
   (`action`, `ok`, `evidence`), appended to session events and timeline, and
   broadcast live.
5. Cross-agent review creates a `review_request` message referencing the
   original message/artifact and dispatches it to another agent in the room.

## NeuroForge bridge and runtime dispatch

- Source/dev mode: `sys.executable -m neuroforge <args>` using the NeuroForge
  package installed from the checkout configured by `NEUROFORGE_SOURCE` at
  setup/build time.
- Frozen mode: `neuroforge-studio-runtime.exe cli <args>` (or `mcp ...`).
  The executable also intercepts `-m neuroforge <args>`, which is how
  NeuroForge's own MCP server spawns its CLI workers. That lets the NeuroForge
  MCP server run entirely inside the bundled runtime.
- JSON extraction strips ANSI and parses the real command output; failures are
  returned as honest error messages.

## Agent adapters

| Engine | Behavior | Honest capability contract |
|---|---|---|
| `neuroforge` | Built-in roles call real NeuroForge commands and format real JSON | local, tools, no token usage, `subagent_visibility=unavailable` |
| `openai-compatible` / `ollama-local` | HTTP `GET /models` for test; `POST /chat/completions` for replies using key from OS vault | reports availability/models from server; tokens only when provider returns usage |
| `opencode` / `claude-code` / `codex` | Detect executable + `--version`; execute only a user-configured command via argv (no shell); `{prompt}` or `STUDIO_AGENT_PROMPT` | unavailable if missing; no fake session when command is unconfigured |
| `studio-workflow` | Orchestrator created per workflow run | `subagent_visibility=full`, children = executed steps |
| `subagent` | Child record reported by an engine or created by Studio | carries parent id and visibility |

## Security model

- Loopback bind only; `/api/health` public, all other API routes and `/ws`
  require the per-session token in `X-Studio-Token` or `?token=`.
- Renderer has `contextIsolation: true`, `nodeIntegration: false`; external
  navigation is blocked/opened in the system browser.
- No secrets in SQLite/repo/logs/frontend; OS vault only. Vault API never
  returns stored keys. Stored-key presence is exposed only as boolean.
- Snapshot restore path containment (resolved path must stay under project
  root), explicit approval required, safety snapshot saved before write,
  atomic temp-file replace.
- File link/snapshot/impact paths are validated against project-root escape.
- No shell execution for external CLI agents; commands are argv arrays.
- Protected operation policy lists restore, external commands, deployment, git
  push, destructive operations; approvals are explicit human decisions.
- Outbound preview redacts secret-looking values; audit log records metadata.

## Packaging pipeline

1. `scripts/build_runtime.ps1`:
   - validates `NEUROFORGE_SOURCE` (default `..\neuroforge`) and version;
   - ensures `.venv`, installs `backend/requirements-dev.txt` and the local
     NeuroForge checkout (non-editable; source not touched);
   - runs PyInstaller with `packaging/runtime.spec` producing
     `runtime-dist/neuroforge-studio-runtime.exe`;
   - smoke-tests frozen `version`, `cli assist --json`, `mcp` tools list and
     `serve` health.
2. `npm run build:frontend`: `tsc --noEmit && vite build` → `desktop/frontend/dist`.
3. `npm run dist`: runs both builds then `electron-builder --win nsis --x64
   --publish never`, producing `release/NeuroForge-Studio-Setup-0.1.0.exe`.
   `extraResources` places the runtime exe, renderer build and licenses inside
   `resources/`.
4. `scripts/verify.ps1` runs backend tests, lint, frontend build, installer
   silent install to a temporary folder, installed exe `--smoke` check, and
   writes evidence.

## 0.2.0 additions: super agent, workspace, voice, references, infinity and mobile

- **Karen (`agt_karen`)**: built-in super-agent record seeded by the
  idempotent `_ensure_builtins()` migration. Her brain is an OpenCode provider
  (`prov-opencode`, model `opencode-go/deepseek-v4.1-flash` by default), but
  deterministic tools (file/project/agent/provider management, references,
  connectors, Infinity control, reports, screenshots) run without any LLM.
  Each turn receives a NF advisory; Karen can emit peer directives
  (`[[to:Agent]]`) and clarification cards (`[[ask:...]]`, `[[login:...]]`).
- **Runs and task lists**: `runs` and `run_tasks` persist a per-prompt task
  list with progress percentage; `retry.py` applies bounded retries (up to 30
  attempts, exponential backoff + jitter, ~10 min deadline). Interrupted runs
  resume from persisted state.
- **Context optimizer**: `context_optimizer.py` builds stable prompt prefixes,
  rolling `room_summaries`, bounded history and token estimates; `provider_usage`,
  `cli_sessions` and `app_settings` support usage/cache UX and session reuse.
- **Voice**: `voice.py` runs local Vosk STT (fa/en models under
  `%APPDATA%\neuroforge-studio\data\voice-models`, downloaded on demand) and
  Edge neural TTS (selectable female voices, default `fa-IR-DilaraNeural`),
  with browser speech synthesis as fallback. Audio endpoints:
  `/api/voice/status`, `/tts`, `/transcribe`, `/voices`.
- **References**: `references.py` extracts PDF/text/markdown/HTML/EPUB/DOCX
  locally, chunks and indexes keywords, stores sources/chunks per agent or
  shared, and injects only relevant passages on later turns.
- **Infinity Learning**: `infinity_runs` store status, iteration, ideas, log
  and output path; a background thread runs real NeuroForge plan/analyze/
  security cycles plus optional model ideas, writes
  `INFINITY_LEARNING_IDEAS.md` on pause/stop and checkpoints on pause. Startup
  recovery converts crashed `running` runs to `paused`.
- **Integrations**: `integrations.py` implements Telegram, Discord, LinkedIn,
  Instagram Graph, cPanel UAPI, SSH/SFTP and Unity/Unreal/Godot file tools with
  vaulted secrets and audit records.
- **Vision/media**: `vision.py` detects vision-capable models and sends
  multimodal content parts; text-only models receive deterministic local
  visual analysis. Local Pillow PNG and ffmpeg MP4/GIF generation work without
  external services; configured image models can be used instead.
- **Mobile companion**: `remote.py` connects to `wss://broker.emqx.io:8084/mqtt`
  as an untrusted transport and applies AES-256-GCM envelopes (`up`/`down`
  directions) with pairing metadata. Pairing keys live only in the OS vault
  and QR URL fragment. Device revocation is enforced for hello, snapshot and
  command paths and is pushed to the target device. The PWA is built from
  `desktop/mobile` and served from `/mobile/` when present.
- **Browser**: Electron webview (`webviewTag`) with isolated partition, popup
  containment and `studio:browser-capture` IPC; screenshots are posted to
  `/api/browser/screenshots` and stored in the project evidence folder.

## 0.2.1 changes

- **NeuroForge is backend-only in the UI**: built-in `agt_core`,
  `agt_reviewer` and `agt_scout` remain internal records for backend workflows
  but `GET /api/agents` hides them by default (`include_internal=true` is for
  diagnostics). Startup migrates rooms that contained them to Karen and
  `/api/rooms/{id}/messages` filters their historical reports unless explicitly
  requested internally. `PATCH /api/agents/{id}` now switches a model provider
  and model for ordinary agents and Karen's brain.
- **Live voice path**: `VoiceService.open_stream` exposes an incremental Vosk
  recognizer over authenticated WebSocket `/api/voice/stream`; the browser
  streams 16 kHz PCM frames while recording, shows partial text, and finalizes
  after 4 seconds of silence. Voice messages target only the addressed visible
  agent. The TTS endpoint accepts `concise` (backend extractive spoken gist)
  and `emotion` (`auto` maps text cues to Edge rate/pitch/volume prosody).
- **Browser and mobile robustness**: Browser addresses ignore non-http(s) /
  `data:` URLs. Mobile MQTT uses `connect_async` + paho background reconnect,
  republishes `desktop_status` after SUBACK, and the PWA re-announces hello on
  desktop online so a phone connected first receives the encrypted snapshot.
- **Runtime temp isolation**: Electron sets `TEMP`/`TMP` for the one-file
  runtime to an app-specific `runtime-tmp` next to the installed executable
  (fallback to userData), prunes stale `_MEI*` dirs older than 5 minutes, and
  `--smoke` uses an isolated profile. Verification scripts use
  `build/runtime-tmp` and clean it afterwards, so test runs never fill C:.

## 0.2.2 changes

- **OpenCode output pipeline**: `run_configured_command` keeps up to 4M
  characters, `cli_agents` parses complete NDJSON event objects (even after a
  truncated tail), extracts `text` parts, summarizes tool failures cleanly and
  never returns raw event JSON as an assistant reply. Legacy raw messages are
  sanitized in `_message_from_row`, covering desktop, mobile and API views.
  OpenCode invocation adds `--auto`, and attachment context exposes the real
  local path of uploaded binaries/text files to CLI tools.
- **Interaction consistency**: `_message_from_row` / mobile snapshot logic and
  the PWA render only live waiting interactions; `remote_command` returns
  `accepted: false` with the resolved interaction instead of raising when a
  stale card is answered.
- **Browser**: `<webview>` keeps `display:flex` (its shadow viewport requires
  it; `display:block` collapsed the guest viewport to 150px). Studio keeps an
  http(s) history stack and uses `webview.loadURL()` for Back/Forward.
- **Providers**: `test_provider` falls back to a tiny chat completion when an
  OpenAI-compatible endpoint has no `/models` listing (using configured/manual
  model IDs), and `connect_provider_auto` accepts manual models. Presets for
  z.ai standard/Coding Plan and Custom provider use the OS vault for keys.
- **Agent Consultant**: `_agent_consultant_check` validates HTTP providers,
  caps reply tokens (default 220, clamp 64–600), truncates context (default
  3500 chars), calls `chat_completion` before the main agent, injects only a
  private guidance block, records usage with `source="consultant"` and audit
  metadata without storing guidance text; failures return `used: false` and
  the main reply proceeds.
- **Access and shared memory**: `post_message`/`_select_recipients` enforce
  room membership for non-Karen agents (Karen is allowed everywhere);
  `delete_agent` explicitly protects Karen and internal roles only; memory
  entries can be stored under the shared scope (`__shared__`), are shown in
  the Vault UI and reused by `_memory_context` across projects while private
  entries stay project-scoped.

## 0.3.0 changes

- **Run todo vs activity split**: `db.SCHEMA` adds `run_todos`, `goal_runs`, `scheduled_jobs` and reference `kind/root_path/meta_json`. `StudioStore._migrate_schema` adds missing columns and backfills legacy `run_tasks` into `run_todos` once. `_add_run_todo`, `_update_run_todo`, `_replace_run_todos`, `_complete_remaining_run_todos` own the prompt checklist; `_sync_run_tasks_from_todos` now replaces `run_todos` from OpenCode `todowrite`. `_run_from_row` exposes `todos` and `todo_counts`.
- **Concurrent intake**: `submit_dispatch` starts `_intake_safe` → `_intake_dispatch`. Quick status messages use `karen.is_quick_status_query` and `_handle_quick_status` (no model). Other messages create a queued run with todos via `_create_run_with_todos`; a per-room+agent key worker (`_dispatch_key_worker`) serializes only that key while other keys run in parallel; busy keys receive `_post_queue_ack`; `karen.is_side_addition` links side requests with `side_added_to`/`parent_run_id`. `dispatch_message` remains the synchronous worker for tests and direct calls.
- **Goal Mode**: `goal_support.py` contains goal detection/extraction/verdict parsing/prompt builder; `StudioStore.start_goal/pause_goal/resume_goal/stop_goal/get_goal/list_goals/_goal_loop/_execute_goal_attempt/_finalize_goal` implement the loop with `_goal_context` cancel events, `_execute_goal_attempt` (CLI tool agent or HTTP chat), independent verify command, time guard, attempts history, report file, memory/timeline, and honest final messages. `app.py` exposes `/api/projects/{id}/goal*` and `/api/goals`.
- **Cron Jobs**: `scheduling.py` handles text parsing, schedule normalization, 5-field cron validation, local-timezone next-run computation and labels. `StudioStore._schedule_from_row/list_schedules/create_schedule/update_schedule/delete_schedule/_trigger_schedule_job/run_due_schedules/run_schedule_now/_start_scheduler` back the thread and APIs `/api/schedules*`. Jobs post as `origin=schedule` messages in a `Scheduled Jobs` room; stale-busy firings are skipped.
- **Reference Sources**: `create_reference_folder` + `_collect_folder_chunks` index local folders in place (ignore dirs, size/chunk/file bounds, offline). `reference_context` always builds a library overview block with automatic-use instructions plus ranked chunks; `_build_room_context` raises its budget via `STUDIO_REFERENCE_CONTEXT_CHARS` (2600 default). `POST /api/references/folder` and the References folder modal expose it.
- **Prompt Enhancer & auxiliary models**: `prompt_enhance.py` holds prompts/JSON parsing; `StudioStore._call_auxiliary_model`, `_main_model_for_agent`, `_enhance_prompt` orchestrate enhancer → main-agent clarification → enhancer final super-prompt, fail-open, usage/audit, and attach `evidence.prompt_enhancer`. `_normalize_prompt_enhancer_config` and `_normalize_consultant_config` accept all five non-NeuroForge provider kinds; `_agent_consultant_check` supports CLI kinds through `cli_agents.consultant_review`; provider deletion checks enhancer usage too. `_invoke_agent` applies the enhancer before building context and prepends the original message for exact requirements.
- **NeuroForge on every prompt**: `StudioStore._neuroforge_advisory_for` runs the real bundled engine fresh per prompt (`plan` + `analyze`, plus `security` when `_advisory_wants_security` or plan intent matches). `context_optimizer.compact_plan` was enriched with step descriptions, risks and discovered requirements; new `compact_advisory` merges plan + analyze + security into a bounded report and `build_neuroforge_prompt_block` marks it as real fresh primary evidence and tells tool-capable agents to call NeuroForge tools when available. `_run_advisory_for_turn` records per-check labels in run activity; `_goal_prompt` appends the same real advisory to Goal Mode attempts. `cli_agents.neuroforge_mcp_overrides` merges the bundled NeuroForge MCP server (`mcp --project <path>` on frozen runtime, `-m neuroforge mcp` in source) into `OPENCODE_CONFIG_CONTENT` for normal OpenCode agent runs, preserving existing config and skipping invalid env; `respond` passes it as `env_overrides` to `run_configured_command`. Quick status fast-path still skips LLM/NeuroForge by design.
- **Karen full access**: `app_action_catalog.py` defines the action contract; `_propose_karen_actions` uses a validated auxiliary-model JSON plan for unmatched imperative messages; `_execute_karen_action` implements the catalog with approval-gated destructive actions via `karen_app_action` interactions handled in `_execute_approved_action`/`respond_interaction`; `karen.py` adds quick/side helpers, robust Infinity typo regex, Goal/Cron/Reference folder/Task/Settings/agent feature/run cancel intents. Frontend adds `GoalModal.tsx`, `Schedules.tsx`, redesigned `TaskPanel.tsx`/`RunPlanCard.tsx`, per-prompt run cards in Workspace/Tasks, folder references UI, Prompt Enhancer fields and `v3.css`.

## 0.2.4 changes

- **Continuity**: `progress_plan.plan_for_request` creates tailored, localized
  task plans instead of generic reply tasks. `_find_resumable_run` /
  `_continue_previous_work` / `_resume_run_work` recover failed, waiting or
  interrupted runs (and paused Infinity Learning) on “continue”, pass the
  original request and failure context as a continuation prompt, mark the old
  run with `resumed_by_run_id`, and record `run.resumed`. `karen.parse_intent`
  maps bare continuation words to `work.resume`.
- **Live CLI streaming**: `base.run_configured_command` accepts `on_event` and
  `idle_timeout`, streams NDJSON lines from OpenCode through a reader thread,
  emits parsed events to callbacks, and kills the process tree only after the
  overall cap or inactivity. `cli_agents.respond` passes `progress` as
  `on_event` with an inactivity timeout equal to the provider timeout and an
  overall cap (`max_runtime_seconds` or max(4×timeout, 1200)). Store
  `_handle_cli_progress` translates tool events into human activity rows and
  `_sync_run_tasks_from_todos` mirrors `todowrite` snapshots.
- **Memory**: `context_optimizer.summarize_messages` selects user requests,
  decisions and recent older turns within the character budget;
  `_build_room_context` uses 2800 tokens by default and includes long-term
  memory, a conversation-memory block and a style reminder in
  `cli_session_prompt` even when an existing CLI session is reused.
- **Safety stop & doctor**: `store._run_cancel_events` maps active runs to a
  `threading.Event` passed through `cli_agents.respond` into
  `base.run_configured_command`; the streaming loop kills the process tree on
  cancellation and returns `cancelled: true`. `store.cancel_run` /
  `cancel_all_runs` expose `POST /api/runs/{run_id}/cancel` and
  `POST /api/control/stop`; cancelled runs finish with status `cancelled` and
  tasks mark `cancelled`. `GET /api/doctor` returns a secret-free health report
  rendered by the Privacy Center System Health card.
- **Human output**: new `reply_style` module supplies the system style
  instruction, language detection, whitespace polishing and localized
  timeout/connection failure text. Raw errors are kept in
  `evidence.raw_error`; `_post_agent_reply` stores polished content. The
  frontend ChatStream renders a `RunPlanCard` under user messages, shows live
  step/detail lines under the thinking pill, localizes status badges and uses
  the upgraded RTL-friendly MarkdownView/TaskPanel styles.

## 0.2.3 changes

- **OpenCode consultant isolation and usage**: `cli_agents.consultant_review`
  builds a consultant invocation (`--agent consultant-lite --archived`, no
  `--auto`, no session reuse, no attachments) and runs it with
  `OPENCODE_CONFIG_DIR` pointing at an empty folder under the runtime temp
  root, a neutral cwd, `OPENCODE_DISABLE_PROJECT_CONFIG=1`,
  `OPENCODE_DISABLE_CLAUDE_CODE=1` and inline `OPENCODE_CONFIG_CONTENT` that
  defines the `consultant-lite` agent plus deny-all policies for
  `tool.use`, `mcp.use`, `skill.use` and `plugin.use`. This keeps global/project
  AGENTS.md rules, MCP servers and tools out of the review while OpenCode's
  auth data dir still supplies the model. `_extract_opencode_stream` now
  accumulates `step_finish` tokens (input; output + reasoning), cache read/write
  and cost so `_agent_consultant_check` records real consultant usage/audit.
- **Consultant validation/UI**: `_normalize_consultant_config` and
  `_agent_consultant_check` accept `openai-compatible`, `ollama-local` and
  `opencode` only; OpenCode consultants get a 60s default timeout (clamp
  15?120s). `ConsultantFields` lists OpenCode CLI alongside HTTP providers and
  keeps its model list; other CLI kinds remain rejected.
- **Runtime temp reuse**: the empty OpenCode consultant config/cwd lives under
  `tempfile.gettempdir()/neuroforge-consultant`, which is inside Electron's
  `runtime-tmp` off C: in the installed app.

## 0.3.1 changes

- **Goal Mode live runs**: `_goal_loop` creates a normal `runs` row per attempt
  (`_begin_goal_attempt_run`, `kind="goal"`, `meta.origin="goal_mode"`) and a
  `run_todos` item plus a main `run_tasks` step in the Goal Mode room. It passes
  `_live_run_id` / `_live_task_id` to `_execute_goal_attempt`, which forwards a
  `_handle_cli_progress` callback as `progress` to `cli_agents.respond`; OpenCode
  therefore streams JSON tool events and uses the idle-timeout + overall-cap
  path rather than the fixed 300s non-streaming timeout. `_settle_goal_attempt_run`
  closes the run/todo/tasks with completed/failed/cancelled status.
- **Verification and UI visibility**: `GoalModal` polls/listens to `run.updated`
  for `goal.room_id` and renders the shared `TaskPanel` above attempts; Operations
  loads `/api/goals`, shows goal status/attempt pills, live progress and task rows
  instead of idle when no message exists yet. `goal_support.is_command_like` and
  `command_or_empty` filter natural-language verification phrases without
  rewriting stored rows.

## 2026-12-24 changes

- **ERE in NeuroForge v2**: `src/neuroforge/ere.py` adds Evolution & Release Engineering (`NF-18`, workspace `17_evolution_release_engineering/`) with inventory, direction-aware JSON/OpenAPI compatibility, migration Expand/Contract analysis, risk rubric, deployment plan, rollback, deprecation lifecycle and feature flags. Exposed via CLI `ere`, MCP tool `ere`, planner block and `evolution_impact`. Beta runtime lock moved to commit `fb461a2…`; `runtime.spec` bundles workspace folders 13–17; frozen MCP has 19 tools.
- **Concurrent dispatch and run-scoped collaboration**: each new user message starts its own run/thread immediately (no queue/ack); `@Agent` mentions add run-scoped collaborators and `meta.collaborator_ids` without changing durable room membership. Two-round background subagent huddle writes hidden `subagent_message` rows, then lead agent performs hidden `subagent_cleanup`; normal API/mobile snapshots hide both kinds, `include_subagent=true` exposes them.
- **Goal Mode robustness**: status questions return live stage/progress/attempts via `_goal_status_text` without altering the goal; failed attempts record `error` and continue (blocked after 3 consecutive errors); `get_goal` selects running goals first, then the newest started goal.
- **Mobile and desktop UX**: sidebar tabs Agents/Projects with search/recent chats; personal agent chats; room deletion cleanup; lazy history paging (`limit=30`, `before` cursor); hierarchical Files tree; image preview/zoom/download (`/api/attachments/{id}/download`); composer paste/undo/redo/mentions; `Ctrl+K` palette; theme-aware Electron titlebar overlay; full mobile Studio PWA at the hosted URL.
- **Testing/hygiene**: hermetic in-memory vault fixture in conftest prevents OS credential leakage; `test_027_upgrade_features.py`, `scripts/ui_verify_upgrade.py`, and extended `verify_mobile.py` cover the new behaviors.
