# NeuroForge Studio — design decisions

## Intent

Give everyday users one installable Windows program that carries the entire
existing NeuroForge engine as its backend and exposes a polished multi-agent
desktop workspace for connecting models/agents, sharing rooms, voice, change
intelligence, workflows, benchmarks and privacy controls. The engine's logic
stays untouched and is not copied into Studio's source tree.

## Goals

1. No Python, Git, repository download or dependency install required by the
   end user. Install one Windows executable, open it, choose a project folder,
   connect a provider (or use the three built-in NeuroForge roles).
2. Same NeuroForge engine and tools: real CLI actions, the real NeuroForge MCP
   server, AI-First contract preserved.
3. Honest capabilities: real connection tests, explicit `unavailable`, no
   invented subagents, no fake token counts or statuses, no fake provider reply.
4. Useful extra capabilities that make NeuroForge stronger without replacing
   its logic: timeline, change snapshots/impact/approval restore, benchmark lab,
   vault, shared multi-agent rooms, workflows, tasks, voice and privacy center.
5. Secure secrets and approval gates for sensitive operations.

## Non-goals for 0.1.0

- Rewriting or forking NeuroForge logic in another language.
- Running untrusted arbitrary agent commands without the user configuring them.
- Bundling paid model keys, speech models or developer-preview harness code.
- Claiming live LLM/provider/microphone verification that was not executed.

## Approaches considered

| Approach | Trade-offs | Decision |
|---|---|---|
| Tauri 2 + Rust host + React UI + Python sidecar (user's pasted proposal) | Smaller installer; requires Rust/MSVC toolchain not installed on this machine; adds long toolchain install and compile risk for the same outcome | Not used for 0.1.0; architecture stays host-agnostic so a Tauri host can be added later without touching backend/UI |
| Electron + React/TS/Tailwind + Python FastAPI/SQLite + PyInstaller sidecar + NSIS | Larger installer (~Chromium), but no native compiler needed, matches DeepSeek Harness desktop choice, fast reliable Windows packaging, full Node/Electron ecosystem | **Chosen** |
| Pure web app (FastAPI serves browser UI) | Simplest packaging but not an installable desktop app; weaker file dialog/OS integration | Rejected; backend still serves the UI over loopback so browser testing and dev are easy |

### Why Electron this round

The machine has Node 22, Python 3.13, PyInstaller and network access, but no
`rustc`/`cargo`, no MSVC/GCC linker and no installer compiler. Installing Rust
plus Visual Studio Build Tools would add gigabytes and long compile cycles
without changing user-visible features. Electron ships a self-contained
Chromium+Node runtime and electron-builder downloads NSIS automatically. The
backend/engine/UI split keeps a future Tauri migration straightforward (replace
only `desktop/electron`).

## Architecture calls

- **Engine packaging:** the build script installs the NeuroForge source
  (`NEUROFORGE_SOURCE` or `-NeuroForgeSource`) into the project venv and freezes it with PyInstaller
  into a single `neuroforge-studio-runtime.exe`. The runtime executable doubles
  as the NeuroForge CLI/MCP dispatcher, so the MCP server's internal
  `python -m neuroforge ...` subprocess calls are intercepted and served by the
  same exe. Studio's repo stores only `runtime/runtime.lock.json` and the build
  script, never a copy of the engine.
- **Backend:** FastAPI + Uvicorn + websockets + SQLite (stdlib sqlite3) + httpx.
  Bound to loopback with a random per-session token. Serves API, WebSocket and
  (when passed `--static-dir`) the built renderer.
- **Frontend:** React 19 + TypeScript + Vite 6 + Tailwind CSS 4 plus a compact
  custom design system (warm paper background, deep slate sidebar, amber/teal
  accents, compact information-dense cards, accessible labels, responsive
  collapsed sidebar on mobile widths). No purple-gradient AI aesthetic.
- **Desktop host:** Electron 38 main/preload; spawns sidecar, finds free port,
  generates token, waits for health, loads the local UI, handles native folder
  picker; `--smoke --smoke-output=<file>` verifies a packaged install
  non-interactively.
- **Secrets:** Python `ctypes` calls Windows Credential Manager (`CredWriteW`,
  `CredReadW`, `CredDeleteW`) as generic credentials under
  `NeuroForgeStudio/provider/<id>`. Non-Windows uses optional `keyring`, else
  reports `unavailable` (never plaintext fallback).
- **Agent execution:** built-in NeuroForge roles invoke the real engine. HTTP
  providers use OpenAI-compatible `/models` and `/chat/completions`; keys are
  read from the OS vault at dispatch time. CLI engines detect with
  `shutil.which` + `--version`; execution only happens when the user explicitly
  configured a command (no shell, `{prompt}`/env injection). Missing
  configuration returns a truthful "nothing was run" reply.
- **Subagents:** contract is explicit. Built-in/external engines default to
  `unavailable`; workflow-created runner agents are `full` and their children
  are real records of executed steps.
- **Approvals:** file restore is two-step: request creates pending approval;
  approver decides in Privacy Center; apply checks approved payload, saves a
  safety snapshot and restores atomically. Git history is never rewritten.
- **Voice:** browser Web Speech speechSynthesis + SpeechRecognition when present;
  optional server transcription proxies to a configured OpenAI-compatible
  `/audio/transcriptions` endpoint using a vaulted key. Every unavailable state
  is surfaced with a text fallback.
- **DeepSeek Harness:** used as architectural reference under MIT (license
  included); no code copied, no Cordis dependency, no developer-preview runtime
  dependency. See `docs/DEEPSEEK_HARNESS_ADAPTATION.md`.

## 0.2.0 design evolution

- **Workspace first**: the default screen is a light 3-pane workspace (project
  and room tree, chat, inspector) modeled on the user's reference screenshot;
  Karen has a dark Jarvis-style HUD; Operations is a dark multi-terminal grid.
  Animations are limited to purposeful transitions (thinking shimmer,
  progress ring, modal/hover motion) and idle work stays event-driven.
- **No manual execution commands**: provider forms collect names, base URLs
  and keys only. The adapters auto-detect executables and models, then compose
  engine-specific invocations themselves.
- **Forms keep focus**: modal focus is initialized only when the dialog opens;
  typing never re-runs the focus effect (regression-tested in Chromium).
- **Warm values layer**: optional `faith_love_layer` setting (default true)
  adds truthfulness, compassion and respect for the user's faith to agent
  prompts without changing NeuroForge's `COGNITIVE_SOVEREIGNTY` or engine code.
- **Karen as super agent**: one built-in chief-of-staff instead of a separate
  vendor-specific agent. The earlier OpenCode Engineer agent was removed in
  this release; OpenCode remains available as a model backend and auto-invoked
  CLI.
- **Industrialized verification**: `scripts/verify.ps1` chains pytest, ruff,
  frontend/mobile builds, frozen-runtime checks, live TTS->STT voice loop,
  Chromium UI E2E, live encrypted mobile relay E2E, installer hash and silent
  install smoke.

## 0.2.1 design refinements

- **Calm, quiet cockpit**: NeuroForge internal agents disappear from every
  user screen; they are the invisible advisory layer, not team members. The
  Agents page becomes a simple create-and-chat surface, and right-clicking an
  agent or its chat header opens model switching with fast OpenCode models
  grouped first.
- **Natural voice turn-taking**: live interim transcript in the composer,
  countdown to automatic send after 4 seconds of silence, one speaker at a
  time, concise spoken gist instead of reading full chats, and subtle mood
  prosody in neural TTS.
- **No noisy surfaces**: mobile relay transient failures stay in background
  reconnect loops, blank browser pages show a clean start label rather than a
  data URL, and Browser/Karen offer fullscreen focus with Escape to exit.

## 0.2.2 design refinements

- **Browser as a clean canvas**: the browser chrome is a single toolbar
  (Back, Forward, Reload, Home, address, Open external, Go) above a full-bleed
  webview. All extra metadata rows, quick-link chips and start-page clutter
  under the address bar are removed, and the viewport always fills its shell.
- **Silent consultant, loud main model**: an optional low-budget model sits
  behind the scenes as a sanity-check peer; users configure it in the same
  compact box on the agent create/change dialog, never see its messages in chat,
  and keep full control of token caps. Karen follows the same rule as any agent.
- **Clear boundaries**: Karen is the permanent central teammate; other agents
  are ordinary, deletable members with scoped rooms/projects, plus a shared
  memory layer that is explicitly marked “Shared” in the vault.
- **Shortcuts that just work**: Z.AI presets, a generic Custom provider form
  with manual model IDs, and the browser toolbar replace hidden requirements
  and dead controls.

- **A visible hand on the brake**: inspired by DeskDive, the chat header and
  Karen HUD expose a clear Stop button for the active run, and Privacy Center
  includes a plain-language system health check so the user can see at a glance
  what is ready and what needs attention.

## 0.3.0 design note

- **Todo first, steps second**: a prompt owns an overall todo checklist
  (`run_todos`) while live activity stays in `run_tasks`; Tasks surfaces group
  runs by prompt card, show the checklist first and nest the working steps below.
- **Calm concurrent intake**: quick state questions get an immediate local
  answer; longer work for the same room+agent is queued with an honest ack and
  a visible todo rather than interleaving two model calls in one session.
- **Goal Mode is evidence-gated, not time-gated**: attempts run event-driven
  with a cooldown, keep attempt history/evidence, optionally require an
  independent verify command, and only surface a final answer when achieved,
  blocked, stopped, or the explicit time guard is reached.
- **Automatic references**: a compact reference library overview (titles,
  summaries, tool-folder paths) is always part of the context, with matching
  chunks ranked on top; folder/repo sources are first-class alongside books.
- **Optional Prompt Enhancer**: sits beside the hidden consultant per agent,
  uses any connected provider, asks the main model clarifying questions when
  needed, fails open, and feeds one complete super-prompt to the real work.
- **NeuroForge strength on every prompt**: every model-backed prompt runs fresh real
  `plan` + `analyze` (+ `security` when relevant) and injects the full bounded report
  (step details, acceptance, risks, missing requirements, architecture and security
  findings) instead of a 700-char plan summary; OpenCode runs also get the bundled
  NeuroForge MCP server automatically, and Goal Mode attempts get the fresh report too.
- **Karen parity**: the user-facing Karen can perform the app operations the
  user can, via deterministic intents plus a validated model-assisted action
  plan; destructive actions keep an explicit approval card.

## 0.3.1 design note

- **Goal Mode is a visible coworker**: each attempt appears as a normal live run
  in the Goal Mode room, with a per-attempt todo and tool activity steps, so the
  Goal modal, Goal chat and Operations terminal all show the same work while it
  happens rather than an idle empty room or a frozen spinner. The modal surfaces
  its own live panel; Operations switches from empty/idle to a running goal pill
  and progress/task rows. Natural-language "finish" phrases are never treated as
  shell verification commands.

## 0.2.4 design note

- **Visible, honest progress**: each user turn gets a short plan written in
  the user's language and suited to that request, shown as a compact checklist
  under the message. While work runs, the thinking pill shows the current step
  and detail instead of an endless generic “thinking”; failures are stated
  plainly and “continue” picks up the failed/waiting work from where it stopped.
- **Warm, readable answers**: the reply surface reads like a helpful teammate
  wrote it: lead summary, short sections, clean spacing, RTL-aware markdown
  and task lists, and no raw tool logs or English system errors in the bubble.

## 0.2.3 design note

- **OpenCode as a safe silent consultant**: the consultant picker now includes
  OpenCode CLI and its model list (e.g. `opencode-go/muse-ember-1.1`). Choosing it
  gives the same hidden, fail-open review experience as an HTTP consultant, but
  each run is tool-less by hard policy, archived, isolated from user
  instructions/plugins/MCP, and reports real token/cost usage.

