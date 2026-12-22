# NeuroForge Studio Beta 2.0.0-beta.1

**A separately installable Beta of the NeuroForge Studio Windows workspace, powered by the new NeuroForge v2 Markdown-map engine (2.0.0-beta.1): Karen as super agent, multi-agent rooms, Goal Mode, Cron Jobs, references, real voice, connectors and the encrypted mobile companion.**

NeuroForge Studio Beta packages the **NeuroForge v2 ICM workspace and thin runtime** as its backend. The engine is now a small master map (`MAP.md`) pointing to readable Markdown playbooks, cited knowledge, product-domain cards, templates and `.xlsx` matrices, plus a deterministic stdlib runtime for project scans, impact, security, Quality Gate evidence, project memory and MCP. No Python, Git, repository checkout or dependency setup is required on the target machine.

> **Install beside stable Studio.** Beta uses product name `NeuroForge Studio Beta`, app ID `ai.neuroforge.studio.beta`, executable `NeuroForge Studio Beta.exe`, installer `NeuroForge-Studio-Beta-Setup-2.0.0-beta.1.exe`, its own Credential Vault namespace, and data folder `%APPDATA%\NeuroForgeStudioBeta\data`. It never shares or overwrites stable Studio's `%APPDATA%\neuroforge-studio` data or installed app folder.
>
> **NeuroForge v2 engine is built in and always on.** Every agent prompt still runs fresh `plan` + `analyze` (+ `security` when relevant) from the bundled v2 runtime, with the same `COGNITIVE_SOVEREIGNTY` contract and 14 MCP tools. Legacy Studio features use the documented `12_capabilities/studio-integration.md` JSON bridge.

## What is new in the Beta

- **NeuroForge v2 engine**: Markdown master map (`MAP.md` / `AGENTS.md`), 13 numbered contract folders, 14 ICM route IDs, 11 cited corpus cards, 10 converted product-domain packs (87 requirements) and two `.xlsx` workbooks. The thin runtime has zero third-party dependencies.
- **Full compatibility surface**: all 52 pre-v2 CLI command names have a documented v2 home; the 14 MCP tools keep their names; Studio's bridge calls (`plan`, `analyze`, `security`, `verify`, `impact`, `deps`, `assist`, `mcp`) work through the bundled frozen runtime. `neuroforge init` creates `.neurocode` plus `.neuroforge/` state/memory/missions/evidence per project.
- **Independent Beta application**: distinct installer, executable, shortcut, AppUserModelId, data folder, Vault namespace and preseeded beta voice-model cache. Stable Studio remains installed and untouched.
- **All Studio features inherit the v2 engine**: Goal Mode live runs, Cron Jobs, folder references, concurrent chat, per-prompt todos, Prompt Enhancer, Karen actions, mobile relay and browser views remain present and tested.

![NeuroForge Studio 0.2 light Workspace](docs/screenshots/v2-04-workspace-chat.png)

Screenshots (real captures from the verification runs):
[Workspace](docs/screenshots/v2-04-workspace-chat.png) ·
[Karen HUD](docs/screenshots/v2-05-karen-hud.png) ·
[Operations](docs/screenshots/v2-06-operations.png) ·
[AI Hub](docs/screenshots/v2-03-aihub.png) ·
[Integrations](docs/screenshots/v2-07-connectors.png) ·
[Reference Learning](docs/screenshots/v2-08-references.png) ·
[Voice Studio](docs/screenshots/v2-11-voice-studio.png) ·
[Infinity Learning](docs/screenshots/v2-12-infinity-modal.png) ·
[Embedded Electron Browser](docs/screenshots/v2-16-electron-browser.png) ·
[Mobile Companion](docs/screenshots/v2-09-mobile.png) ·
[Mobile PWA paired](docs/screenshots/mobile-pwa-connected.png)

## What is fixed and improved in 0.3.1

- **Goal Mode works live instead of timing out at 300 seconds**: each attempt now creates a normal live run in the Goal Mode room with its own todo item and real activity steps (preparing references and the fresh NeuroForge report, then every tool call the agent makes). OpenCode runs receive the same streaming progress callback as normal chat, so the 300s fixed wall-clock limit becomes an inactivity timeout with a 20-minute overall cap; the agent is no longer cut off mid-work and the first partial line (`Using brainstorming...`) can no longer be stored as the attempt result.
- **Live visibility inside Goal Mode and Operations**: the Goal modal shows a live `عملیات زندهٔ Goal Mode` panel with the current run's todo, progress and steps, ticking elapsed time and updates every second; the Goal Mode chat shows the same task panel through the normal chat thinking indicator, and Operations shows `goal · attempt N` (or a clear goal status) with a live progress bar and task rows instead of `idle` and an empty terminal. Goal Mode attempts also appear in the normal `/api/runs` API, so Tasks, chat and Operations all share one source of truth.
- **No more fake verification commands from Persian prose**: values like `دستور تست مستقل: اتمام کن` («finish») are no longer captured as a shell command. Only real command-like values (executables, scripts or paths) become `verify_command`; existing stored invalid values are ignored without editing user data.
- **Version 0.3.1**: backend, frontend, mobile PWA, Electron preload, frozen runtime and installer updated. Verified by a new backend streaming/live-run test and a real OpenCode Goal Mode probe (44.2s attempt achieved, live run/tasks recorded, `hello_goal.txt` written).

## What is fixed and improved in 0.3.0

- **Todo list for every prompt, separate from activity steps**: every user prompt now owns a persisted checklist in `run_todos`, while live work (thinking, tool calls, peer turns, reply) stays in `run_tasks`. OpenCode `todowrite` snapshots update the prompt's todo list without overwriting activity. The Workspace **Tasks** tab and the **Task Board** page show each recent prompt as its own card with the overall todo checklist and an expandable «مراحل انجام کار» section underneath; legacy runs are backfilled once. The chat plan card and the «کارن دارد فکر می‌کند» panel show the same todo list plus current steps.
- **Simultaneous chat intake instead of answering one message behind another**: incoming messages are classified at intake. Quick status questions such as «پروژه الان کجاست؟» are answered immediately from live state without calling the heavy model, even while another run is busy. Work messages for the same room+agent are queued with an immediate honest acknowledgement («ثبت شد در صف»), their todo list is visible right away as queued, and they run automatically in order when the active work finishes; different rooms/agents remain independent. Side additions like «کنارش این قابلیت را هم اضافه کن» are recognised, linked to the active run and queued as follow-up todo work instead of being lost or interleaved mid-session.
- **Goal Mode (حالت هدف) — work and test until the result is really reached**: a new optional project mode for instructions like «تا به نتیجه X نرسیدی جواب نده». The chosen agent/model (default Karen and her connected brain, including tool-capable OpenCode CLI) works in repeated attempts, records summary/evidence/next step, receives its previous attempts, and does not post a final answer while the goal is unreached. Optional acceptance criteria and an independent verification command are supported (when set, REACHED is accepted only if the command exits 0). It runs for hours within an explicit time guard (6h default, configurable up to 7 days), wakes event-driven with a short cooldown instead of a fixed idea spam interval, auto-uses reference sources, and pauses honestly at the time guard; 3 consecutive provider errors or a genuine external blocker pause/block with a clear report. `GOAL_MODE_REPORT.md` is written in the project, saved in memory and timeline; final chat messages are honest about achieved vs not achieved. New APIs `/api/projects/{id}/goal/*`, `GoalModal` in Workspace, and Karen actions `goal.start/pause/resume/stop/status`.
- **Cron Jobs / Scheduled Jobs**: a local SQLite-backed scheduler supports interval, daily, weekly weekdays and 5-field cron expressions in the computer's local timezone. Jobs can target any project, room/agent and prompt; the scheduler thread dispatches at the due time, advances `next_run_at`, skips a firing while the previous run of the same job is still active, and exposes enable/disable, run-now, edit and delete. Runs land in an auto-created `Scheduled Jobs` room with schedule origin metadata. New page «زمان‌بندی کارها (Cron Jobs)» in the rail, `/api/schedules` CRUD/actions, and natural-language Karen commands («هر روز ساعت ۹…»، «هر ۳ ساعت…»).
- **Reference Sources for folders/repos with automatic use**: Reference Learning can now register a local folder or repo (for example `F:\SEO_TOOLS` or `D:\ai-video`) via UI or `POST /api/references/folder` or Karen. Text/code/docs are indexed offline in place with safe ignore rules (`.git`, `node_modules`, caches, renders, builds, huge files skipped, bounded file/chunk counts), and folder root paths are given to tool-capable agents for deeper lookup. Retrieval is now automatic: a compact library overview (titles, summaries, paths) is injected even when the user never mentions references and even when query keywords do not overlap, with relevant chunks ranked on top and explicit automatic-use instructions. Uploaded books/documents keep their existing flow and are included in the same automatic block.
- **Prompt Enhancer — optional per agent like the consultant**: any agent (including Karen) can optionally use a Prompt Enhancer model. Before the main agent runs, the enhancer receives the user prompt plus compact context; if it asks clarifying questions, the main agent's model answers them from context and the enhancer then returns one complete super-prompt that steers the real work. It is fail-open (an enhancer outage/timeout never blocks the task), records separate usage/audit metadata, and runs in the user's language. Each agent's enhancer and hidden consultant list **all connected non-NeuroForge providers** (OpenAI-compatible, Z.AI, custom, Ollama, OpenCode CLI, Claude Code, Codex) with a «دریافت / به‌روزرسانی مدل‌ها» button so models can be discovered on demand; provider deletion is blocked while used by an enhancer. UI lives in Agents create/edit dialogs and right-click model dialog.
- **Karen can do everything the user can inside Studio**: expanded deterministic Persian/English intents plus a model-assisted action planner for phrasings the local parser misses. New Karen actions cover projects/rooms/agents (update, configure, action, delete), providers (test/update/delete), task board, memory, settings, reference folders/files/reindex/delete, Goal Mode, Cron Jobs, active run cancel/list and message sending; destructive operations (deleting projects/agents/providers/rooms/tasks/memories/references/schedules) pause for the user's explicit approval card. Fixed the real live trigger bug where typos like «inifinity learning» in messages such as «میزارمت رو حالت inifinity learning» were ignored by Karen; she now starts/controls Infinity Learning, Goal Mode, schedules and references directly. The hidden consultant remains isolated and never executes actions.
- **Every model prompt gets fresh, fuller NeuroForge — and OpenCode gets real NeuroForge MCP tools**: the old advisory only ran one `plan` call and injected a ~700-char summary, so Studio felt weaker than Karen working with NeuroForge tools directly. Now every model-backed prompt runs the real bundled engine fresh for `plan` + `analyze` (plus a `security` scan when the request touches security, login, keys, tokens, audit or scanning) and injects a fuller report: goal, step descriptions, acceptance criteria, risks, missing requirements, architecture/file/symbol/route/test counts, largest files and security findings. OpenCode CLI runs now also receive the bundled NeuroForge MCP server automatically via a merged `OPENCODE_CONFIG_CONTENT` (the user's global OpenCode config/auth remains intact; invalid custom env is never overwritten), so the agent can call `neuroforge_plan`, `neuroforge_analyze`, `neuroforge_inspect`, `neuroforge_impact`, `neuroforge_verify`, `neuroforge_improve`, `neuroforge_repair` directly instead of guessing. Goal Mode attempts include the same fresh NeuroForge report. Verified by unit tests and a real OpenCode CLI probe that called `neuroforge_analyze` and returned real stats (1,512 files, 7,781 symbols). Quick state questions still use the deliberate local fast path without the model or advisory.
- **Version & data migration**: version bumped to `0.3.0` (backend, frontend, mobile PWA, frozen runtime, installer). Existing SQLite data is migrated in place: new tables (`run_todos`, `goal_runs`, `scheduled_jobs`) and new reference columns (`kind`, `root_path`, `meta_json`) are added without touching projects, chats, agents, providers or references.

## What is fixed and improved in 0.2.4

- **«ادامه بده کارتو» واقعاً کار قبلی را پیدا می‌کند**: bare continue/resume commands no longer look only at Infinity Learning. Studio now finds the latest failed/interrupted/paused run in the room (including runs stopped by a timeout), remembers the original request, tells the model to continue from that step instead of starting over, marks the old run as resumed, and adds a `run.resumed` timeline event. Paused Infinity Learning still resumes as before; waiting user cards and completed work get natural, contextual replies instead of a dead-end message.
- **OpenCode long tasks survive and show progress**: OpenCode runs stream JSON events live. The old fixed 300s wall-clock kill is now an inactivity timeout (300s without any event) with a larger overall cap (20 minutes or the provider's `max_runtime_seconds`), so actively working tasks are not cut off mid-flight. Tool events update human task titles/details and live activity rows; `todowrite` snapshots replace the plan tasks when the model supplies its own list.
- **Tailored task lists in every chat turn**: generic English boilerplate tasks are replaced with request-specific plans (resume, analysis/report, reverse engineering, build/fix, files, question) in the user's language. A compact plan card under each user message shows checkmarks, active progress and failures, and the thinking indicator shows the current step and detail live instead of only saying “thinking”.
- **Conversation memory and continuity**: the context budget was raised and older user requests/decisions now survive compaction into the summary; long-term memory plus a compact conversation-memory block and style reminder are included even when an existing CLI session is reused, so Karen no longer appears to forget earlier chats after a new session, provider switch or timeout.
- **Human, readable answers**: replies get a Studio style guide (warm human teammate, result first, short clear sections, no raw logs/JSON/system errors), whitespace polishing, localized friendly failure messages (timeouts/connection issues) with raw errors kept only in evidence, and an upgraded RTL-aware Markdown renderer with styled lead paragraphs, headings, task lists, tables and code blocks.
- **Instant Stop and System Check (inspired by DeskDive)**: an active run can now be stopped immediately from the Workspace chat header or Karen HUD (`POST /api/runs/{run_id}/cancel`); streaming CLI processes are killed, retries stop, the run/task shows a clear stopped state, and “continue” can pick it up again later. `GET /api/doctor` and a live System Health card in Privacy Center check the NeuroForge engine, data folder, runtime temp, OpenCode CLI, voice engines, ready providers and active runs without exposing secrets.
- Inspired by patterns from OpenCode, DeepSeek Harness (session todo lists, progress updates, activity observation), OpenBot (conversation plan continuation), REA (evidence-first, limits-aware reporting) and DeskDive (instant stop and doctor diagnostics); implementation is original to Studio.

## What is fixed and improved in 0.2.3

- **OpenCode models as hidden consultant**: any agent, including Karen, can now use an OpenCode CLI model as its hidden Agent Consultant. Pick `OpenCode CLI` in the consultant box (for example model `opencode-go/muse-ember-1.1` / Muse Ember 1.1). OpenCode consultant runs use an isolated empty config/cwd, an archived session, a dedicated tool-less `consultant-lite` agent with deny-all tool/MCP/plugin/skill policies, no `--auto`, and a short prompt, so user AGENTS.md rules, MCP servers and tools cannot hijack the review or add token cost. Real token usage (including reasoning) and cost are read from OpenCode `step_finish` events and recorded with `source="consultant"`; failures still fail open. HTTP providers remain supported and other external CLIs stay rejected for silent checks.
- **Version bumped** to `0.2.3` (backend, frontend, mobile PWA, frozen runtime, installer).

## What is fixed and improved in 0.2.2

- **Clean OpenCode answers instead of raw JSON**: the CLI adapter no longer truncates an OpenCode JSON event stream before parsing (the old 20k cap cut off the final text event and leaked raw `step_start`/`tool_use`/`step_finish` JSON into chat). Old stored raw streams are sanitized at display time in desktop, mobile and API projections.
- **OpenCode can actually work in projects**: Studio now passes `--auto` to non-interactive OpenCode runs, so shell/read/write tool calls are no longer rejected with “This non-interactive run cannot ask the user for permission”. Chat attachments now include their real local file path in the agent context so an agent can inspect attached files such as `SOSBot.ex5`.
- **Phone no longer shows stale questions**: the PWA renders only live waiting interactions and never resurrects old question cards from message history after they were answered on desktop; already-answered/stale interaction replies return a harmless state update instead of `ValueError: Interaction is already answered.`.
- **Studio Browser fixed**: removing `display:block` from the Electron `<webview>` fixes the half-rendered page (the guest viewport was stuck at 150px). The extra title/URL metadata row and quick-link chips under the address bar are gone. Back/Forward now work through a Studio-managed history stack (Electron 38's webview history APIs are no-ops), Reload/Home/Open-external stay in the toolbar.
- **Z.AI and Custom providers**: Universal AI Hub now has presets for **Z.AI (GLM API)**, **Z.AI GLM Coding Plan** and a full **Custom provider (OpenAI-compatible)** with base URL, optional key, and manual model IDs. Endpoints without `GET /models` are verified with a tiny `POST /chat/completions` check instead of failing. Karen also recognizes «به z.ai وصل شو».
- **Optional hidden Agent Consultant**: any agent, including Karen, can have a low-budget second model (for example a fast GLM/Haiku/Gemini-class model alongside a strong main model). Before an agent continues, the consultant silently reviews direction/risks/missing facts and injects a short private guidance note into the main prompt. It stays invisible in chat, defaults to a very small 220-token reply cap, records separate usage and audit metadata, and never blocks the main reply if it fails.
- **Access & chats**: Karen is the only permanent, non-deletable user-facing agent and has full access to every chat/project. Other agents can only answer in rooms/projects they were added to, can reuse **Shared** memory across all projects while private project memory stays isolated, and have both a dedicated direct chat (listed in the Workspace sidebar and Agents page) and project rooms.

## What is fixed and improved in 0.2.1

- **NeuroForge stays invisible in the backend**: Core, Reviewer and Scout are no longer shown as user-facing agents, rooms, cards or status lines. Legacy rooms that only contained them are migrated to Karen and their old internal reports are hidden from user-facing chat history. NeuroForge advisory analysis remains mandatory behind every turn.
- **Voice input that behaves naturally**: words appear live while speaking (streaming local Vosk), recording auto-finishes and sends after 4 seconds of silence, and voice input is routed only to the addressed agent (for example Karen in her chat), not to every active agent.
- **Persian speech correction**: conservative context-aware fixes handle common Vosk confusions such as «ترید» being heard as «تایید» in trading projects, while explicit confirmation phrases stay untouched.
- **No repeated reading when opening chats**: switching rooms or opening Karen never replays old history; only a fresh successful reply from the addressed agent is spoken.
- **Concise, expressive voice replies**: the backend silently condenses long replies into a short spoken gist (not the whole text) and varies Edge neural prosody (warm, cheerful, empathetic, serious, curious) so replies are less flat and dry.
- **Agents page fixed and simplified**: the previously blank Agents page renders again. Creating an agent is a short form (name, role, provider, model), OpenCode models are discovered automatically and fast/light models are grouped first with ⚡.
- **Right-click model switching**: right-click any agent on the Agents page, in the workspace inspector, on an agent reply/header, or on Karen's HUD to change its provider and model (for example move an agent to OpenCode and pick a faster model). Karen's brain uses the same safe flow.
- **Fullscreen pages**: Studio Browser and Karen HUD each have a fullscreen toggle (and Esc to exit).
- **Browser address cleanup**: the embedded browser's start page no longer leaks its internal `data:` URL into the address bar or page metadata.
- **Mobile relay reliability**: desktop relay connects asynchronously with background retries instead of blocking and showing `TimeoutError`; it confirms subscription and republishes online status, and the PWA re-announces itself when the desktop comes online.
- **Disk hygiene**: the bundled one-file runtime now extracts its temporary files beside the installed app (or an app-specific temp folder) instead of leaving `_MEI*` folders on the system drive, and stale temp folders are cleaned automatically; verification scripts use and clean `build/runtime-tmp`.

## What was new in 0.2.0

| Area | What it does |
|---|---|
| **Karen — Super Agent** | Built-in Persian/English chief of staff with a Jarvis-style HUD and a real female neural voice. She can inspect every project, room and agent; read and write files; create projects, folders, files, agents and reports; connect providers to her own brain; run Infinity Learning; use connected tools; ask you when uncertain; and intervene in other agents' work with peer directives. Default brain: OpenCode CLI (`opencode-go/deepseek-v4.1-flash`), with deterministic tools working even without a model. |
| **Light 3-pane Workspace** | Projects/rooms tree, chat with live auto-collapsing thinking shimmer, task list, attachments, and an inspector for agents, tasks and files. Your prompt and the agent's answer are always visible; Karen's room and any team room live side by side. |
| **Dark Operations grid** | Multi-terminal style grid of every live room/run with real streamed events, follow-up input, and a linked inspector (agents, tasks, timeline) for monitoring the whole workspace at a glance. |
| **Task list on every prompt** | Each prompt creates a persisted run with concrete tasks and a real progress percentage (running/done/failed/skipped). Failed tasks show retry counts; the progress ring in the chat and inspector updates live. |
| **Bounded auto-retry & resume** | Dropped model/CLI connections are retried with exponential backoff up to 30 times (~10 minutes), with structured events. If the connection or app dies, the run and task state persist; after reconnect or relaunch you can resume unfinished work without losing progress. |
| **Automatic CLI/model discovery** | No manual execution-command fields. Studio finds installed CLIs (e.g. the official OpenCode CLI), discovers models with their real capabilities, and invokes each engine correctly (`opencode run --format json --session … --model … --file …`, etc.). |
| **Voice that works beside chat** | Local offline speech recognition via Vosk for Persian and English (models auto-downloaded on demand), and natural neural text-to-speech via Edge voices (`fa-IR-DilaraNeural`, `en-US-AriaNeural`, and more) with browser speech synthesis as fallback. Spoken replies + written text, voice picker, stop-speaking, live transcript, female Karen voice by default. |
| **Attachments & media** | Attach any file type in chat. Replies can include images, videos, voice and PDFs. Vision-capable models receive real multimodal image parts; text-only models get deterministic local visual analysis (dimensions, dominant colours, luminance layout, extracted video frames). Local procedural image (PNG) and video (MP4 via ffmpeg, GIF fallback) generation works without any external account; external OpenAI-compatible image generation is used when configured. |
| **Reference Learning** | Give any agent books, manuals, docs, PDFs, HTML, source files… Studio extracts and chunks offline (zero model tokens), stores knowledge scoped to that agent or shared for all, and automatically injects only relevant passages into later prompts. You can also attach a document in chat and say “این را یاد بگیر”. |
| **Infinity Learning** | One button per project (or ask Karen). Studio continuously inspects the project with real NeuroForge plan/analyze/security runs (and optionally Karen's model), accumulates non-duplicate ideas, and writes `INFINITY_LEARNING_IDEAS.md`, project memory and a chat report. Pause, resume from where it left off, and crash recovery are persisted. |
| **Integrations** | Telegram Bot, Discord Bot, LinkedIn, Instagram Graph, cPanel UAPI, SSH/SFTP, and Unity/Unreal/Godot project connectors. Secrets live only in Windows Credential Manager; every action is audited; Karen can use connected tools from chat. |
| **Studio Browser & Mobile Companion** | Built-in browser view for visual tests/logins/screenshots (Electron webview + capture). The phone PWA pairs once by QR with AES-256-GCM end-to-end encryption over a public MQTT-over-WSS relay; pairing survives desktop restarts and authorizes remote commands, agent replies, and notifications until revoked. |
| **Context, memory & usage** | Memory modes, rolling room summaries, stable-prefix prompt caching, token/context-window meters and a subscription usage widget in chat. Token/cache optimisation is built into every prompt path. |
| **Everything from 0.1.0** | Shared rooms, NeuroForge Core/Reviewer/Scout, workflow runner, task board, timeline, Change Intelligence with approval-gated restore, Benchmark Lab, Project Intelligence Vault, Privacy Center, plugin registries — all still present. |

## Install and run

1. Run `release\NeuroForge-Studio-Setup-0.3.1.exe` (Windows 10/11 x64).
2. Choose an install folder (default per-user install, no admin required).
3. Launch **NeuroForge Studio** from the Start menu or desktop shortcut. Existing Studio data and projects from 0.1.0 are migrated in place (Karen is added, old explicit command configs are upgraded).
4. Open a project folder, or click **Karen** in the left rail and type (Persian or English), for example:
   - `فایل‌های پروژه را نشان بده`
   - `یک پوشه docs بساز و در آن REPORT.md بنویس`
   - `Project status?`
5. In **Universal AI Hub**, providers are auto-detected. Click **Test connection** then **Use for Karen** to bind her brain. No execution-command entry is needed.

The installer built in this environment is **not code-signed** (no certificate configured); Windows SmartScreen may show an "Unknown publisher" prompt — use "More info → Run anyway". Fresh verification evidence: [docs/VERIFICATION.md](docs/VERIFICATION.md).

## Voice

- **Speech-to-text (local):** Vosk small models for Persian and English (`vosk-model-small-fa-0.42`, `vosk-model-small-en-us-0.15`), downloaded once into `%APPDATA%\neuroforge-studio\data\voice-models` when missing and then fully offline. WAV recordings are sent to the local runtime endpoint, so recognition works beside chat in any UI (no browser Web Speech dependency).
- **Text-to-speech:** Edge neural voices (female Karen default `fa-IR-DilaraNeural`, `en-US-AriaNeural`, and others) with browser speech synthesis as fallback. Written replies always remain in the transcript.
- **Controls:** mic button in Workspace/Karen/Voice Studio, language toggle, spoken-replies toggle, voice picker, stop-speaking, live transcript.
- **Not verified:** a physical microphone in this headless build environment. The real TTS → WAV → Vosk STT pipeline was verified end-to-end against the frozen runtime (see `docs/evidence/voice-verification.json`).

## Mobile Companion (PWA)

- Published static PWA: <https://neuroforge-mobile-encrypted-companion-for-studio-r6qcwzwwdu.openbot.site> (hosting expires 2027-01-20; the QR pairing page can also be re-published to any HTTPS host).
- In **Mobile Companion** (left rail), Studio shows a QR code and pair link. Scanning it once adds the phone to your devices; reloading later needs no QR code.
- **Security:** pairing secrets are generated locally, stored in the OS vault, and shared only inside the QR URL fragment. Commands and replies are encrypted end-to-end with AES-256-GCM. The public MQTT relay (`broker.emqx.io` over WSS) only sees ciphertext. Revoking a device in Studio immediately locks the phone out.
- **Requirement:** the desktop app must be running and online for remote commands (the relay is a transport, not a cloud copy of Studio).
- **Not verified:** closed-app Firebase push notifications (optional, no project credentials supplied), physical phone camera/OS share sheet, and behavior after the 30-day hosting expiry.

## Connect OpenCode / Claude Code / Codex

Studio auto-detects installed CLIs and invokes them without any manual command field; model lists and capabilities are discovered live. The 14 NeuroForge tools remain available to MCP clients through the bundled runtime:

```text
<install dir>\resources\runtime\neuroforge-studio-runtime.exe mcp --project <PROJECT_PATH>
```

The unchanged 14 NeuroForge tools are served over stdio. Templates live in [`adapters/`](adapters/README.md).

## Architecture at a glance

```text
Electron host (window, webview browser, folder picker, sidecar lifecycle)
        │ loopback HTTP + WebSocket with per-session token (+ encrypted mobile relay)
        ▼
neuroforge-studio-runtime.exe (PyInstaller one-file)
  ├─ FastAPI + Uvicorn + SQLite + EventBus + PluginRegistry + OS vault
  ├─ Studio services: projects/rooms/runs/tasks/agents/workflows/timeline/
  │  changes/approvals/benchmark/memory/voice/references/infinity/connectors/
  │  mobile pairing + AES-256-GCM relay + media/vision fallback
  ├─ Karen super-agent tools + OpenAI-compatible/Ollama + auto OpenCode/Claude/Codex
  └─ Embedded unchanged NeuroForge 0.4.1 package + real CLI + 14-tool MCP
        │
        ├─ local project folders (files written only through tools/approval policy)
        └─ opt-in external providers (calls audited, keys in OS vault)
```

More: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · [docs/DESIGN.md](docs/DESIGN.md) · [docs/DEEPSEEK_HARNESS_ADAPTATION.md](docs/DEEPSEEK_HARNESS_ADAPTATION.md) · [runtime/runtime.lock.json](runtime/runtime.lock.json).

### Stack decision

The original proposal suggested Tauri 2 + Rust. This machine has no Rust/MSVC toolchain, so Studio uses **Electron 38 + React 19/TypeScript/Tailwind + Python FastAPI/SQLite + PyInstaller sidecar + NSIS** — the same desktop-shell approach the reviewed DeepSeek Harness desktop app uses. C++ was not required; performance-critical local pieces (Vosk Kaldi engine, Pillow, cryptography) are native libraries, and idle UI work is kept to near-zero (event-driven WebSocket, no polling timers or idle CSS animations in the shell). A future Tauri host could replace only `desktop/electron` without touching engine, backend or renderer.

## Repository layout

```text
desktop/electron/      Electron main + preload + webview browser/capture + smoke mode
desktop/frontend/      React 19 + TypeScript + Vite 6 UI (Workspace, Karen, Operations, …)
desktop/mobile/        Companion PWA source (Vite + mqtt.js); built dist copied into hosting
backend/studio_backend FastAPI app, store, bridge, adapters, vault, voice, remote, references, infinity
backend/tests/         pytest suite (real NeuroForge + MCP + WS + vault + v2 features)
adapters/              MCP/API templates for OpenCode/Claude/Codex/API/local
runtime/               runtime.lock.json only (no engine source copy)
packaging/             PyInstaller spec + app icons
scripts/               build_runtime, ui_verify, verify_voice, verify_mobile, verify
docs/                  architecture, design, verification, evidence, screenshots
licenses/              bundled third-party license texts
```

## Development

Prerequisites for building only: Python 3.11+ (3.13 used), Node.js 22+, npm, Git, and the NeuroForge checkout at `D:\neuroforge` (or `NEUROFORGE_SOURCE`). `ffmpeg` on `PATH` is optional (enables MP4 generation and video frame extraction; animated GIF fallback otherwise).

```powershell
# 1. Backend dependencies + NeuroForge source install in a local venv (not copied)
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
.\.venv\Scripts\python.exe -m pip install D:\neuroforge

# 2. Frontend + mobile PWA production builds
npm --prefix desktop\frontend install
npm --prefix desktop\mobile install
npm --prefix desktop\frontend run build
npm --prefix desktop\mobile run build
Copy-Item -Recurse -Force desktop\mobile\dist desktop\frontend\dist\mobile

# 3. Run backend serving the built UI (dev token shown in URL)
$env:PYTHONPATH='backend'
.\.venv\Scripts\python.exe -m studio_backend serve --port 8765 --token dev-token --data-dir .\local-data --static-dir .\desktop\frontend\dist --neuroforge-source D:\neuroforge
# open http://127.0.0.1:8765/?token=dev-token

# 4. Or run the Electron host (uses runtime-dist exe when present, else source backend)
npm run start:electron -- --smoke --smoke-output=build\electron-smoke.json

# 5. Build frozen runtime and NSIS installer
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build_runtime.ps1
$env:CSC_IDENTITY_AUTO_DISCOVERY='false'
npx electron-builder --win nsis --x64 --publish never
```

## Verification

```powershell
# all gates: backend tests + ruff + frontend/mobile builds + runtime verify +
# real voice loop + Chromium UI E2E + live mobile relay E2E + installer smoke
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\verify.ps1

# individual checks
.\.venv\Scripts\python.exe -m pytest backend/tests -q
.\.venv\Scripts\python.exe -m ruff check backend scripts packaging
.\.venv\Scripts\python.exe -X utf8 scripts\verify_runtime.py
.\.venv\Scripts\python.exe -X utf8 scripts\verify_voice.py
D:\neuroforge\.venv\Scripts\python.exe -X utf8 scripts\ui_verify.py
D:\neuroforge\.venv\Scripts\python.exe -X utf8 scripts\verify_mobile.py
```

Latest evidence is recorded in [docs/VERIFICATION.md](docs/VERIFICATION.md), `docs/evidence/`, and screenshots in `docs/screenshots/`.

## Security and honest limits

- Backend binds only `127.0.0.1`; every `/api/*` route except `/api/health` requires the per-session token. Electron runs with context isolation; the built-in browser webview has no Node integration and only local/permission-checked access.
- API keys, connector tokens, SSH passwords and the mobile pairing secret live only in Windows Credential Manager (DPAPI), never in SQLite, logs or API responses. Raw SQLite bytes are tested for secret leakage.
- File writes and terminal commands from Karen/agents are path-contained or permission-gated; terminal commands require explicit Approve in a clarification card. Remote mobile commands are authenticated with the per-device key and replay-checked.
- **Not verified with live third-party accounts or hardware:** paid LLM/image APIs, Telegram/Discord/LinkedIn/Instagram/cPanel/SSH real accounts, a physical microphone, phone camera/OS share sheet, Firebase closed-app push, and operation after the 30-day PWA hosting expiry. Connector code paths and the mobile relay/encryption were exercised with local mock servers and real fixtures. See `docs/VERIFICATION.md` for the exact tested/untested split.
- **Not bundled:** Node/Python at runtime (the sidecar is frozen), Vosk models (downloaded on first use), Edge neural voices (online service), ffmpeg, OpenCode/Claude Code/Codex CLIs (detected if installed), or any paid provider keys.
- External CLIs and providers changed by their vendors can behave differently; Studio reports honest availability and never fabricates model replies. The deterministic NeuroForge benchmark remains a scripted fixture, not a live LLM study.

## License and notices

Studio code is MIT (`LICENSE`). Bundled NeuroForge is MIT (`licenses/NEUROFORGE_LICENSE.txt`). DeepSeek Harness (MIT) and OpenCode (MIT) are references/integrations; OpenBot (PolyForm Noncommercial 1.0.0) was reviewed for ideas only — no OpenBot code is copied or bundled. Full third-party notices, including Vosk/Edge TTS/MQTT/Pillow/Paramiko/cryptography licenses, are in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
