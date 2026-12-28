# Changelog

All notable changes to NeuroForge Studio Beta are recorded here. Dates are in UTC.

## [Unreleased] - 2026-12-29

### Long prompts and CLI stdin delivery
- **OpenCode prompts now travel over stdin, not the command line.** Built-in OpenCode calls for agents, the turn planner, consultants and quick answers write the prompt to the child process's stdin (UTF-8) instead of appending it as an argument. This removes the Windows 32k command-line limit that made ~50k-character briefs fail with `WinError 206`; explicit custom commands ending in `{prompt}` keep the old behaviour. `STUDIO_AGENT_PROMPT` is no longer duplicated into the environment for stdin-delivered prompts.
- **Honest launch errors**: a Windows command-line-length failure is no longer shown as "CLI not installed". It is explained as a too-long message, while genuinely missing executables keep the install/path guidance.
- **Long briefs never become app actions by accident**: the deterministic intent parser skips free-form messages over 1600 characters, and "show/list memory" now requires a short, explicit memory query. Words like "Portfolio", "bounded memory" and "list all trades" inside a trading brief can no longer trigger `memory.list` for an unrelated project.
- **Team requests survive long briefs**: an explicit team request in the leading instruction (for example «با ایجنت‌هایی که داری» or "with the agents you have") is recognised even when a long specification follows. For long messages only the instruction head is inspected, so phrases like "multi-agent architecture" inside the pasted specification never start a team run by themselves. Karen's turn planner prompt documents both rules.
- Tests: new `backend/tests/test_048_long_prompt_cli.py` (stdin batch/stream delivery of a 50k+ prompt, OpenCode invocation shape, consultant/auxiliary stdin, real subprocess round trip, honest error copy, memory false positives, long-brief team guard and model-plan clamping) and `scripts/verify_long_prompt.py` (13-check end-to-end HTTP verification against source, frozen and installed runtimes).

## [Unreleased] - 2026-12-28

### Engine and build
- Updated the bundled NeuroForge v2 runtime to `6835bc5` (includes QEP review/handoff hardening, trust and verification-boundary fixes, workspace map/path confinement, MCP/CLI validation and cross-platform regression fixes). See `runtime/runtime.lock.json`.
- The build now resolves the NeuroForge source from `NEUROFORGE_SOURCE` or a sibling `..\NeuroForge-v2` checkout; no machine-specific paths are stored in the repository.
- Studio's Git checkpoint/restore endpoints now use Studio's own local Git layer (explicit UI action, confirmation preview and safety stash) because NeuroForge v2 moved its CLI checkpoint behind an interactive terminal-only Trust approval that a desktop backend must not self-approve. Git status, identity and log still come from the updated engine.

### Room-scoped agents
- **Team requests stay inside the room**: in a project room, an explicit team request such as «با همه ایجنت‌هات کار کن» now uses only the agents already in that room. It never pulls the global agent roster into the room or changes `room_agents`. Personal/Direct chats keep their existing run-scoped behavior.
- **Room-scoped @ mention menu**: typing `@` in the composer lists only the active room's agents (filtered by the query), never unrelated global agents.
- Model-proposed team plans are clamped to room members for project rooms, with a deterministic room-scoped fallback when a model names no eligible member.
- Updated the prompt guidance for the turn planner so "all agents" in a room means the room's current members.

### Project intent protection
- The word «پروژه» no longer creates a new project or folder by accident. The deterministic planner and model action guards only allow a *brand-new* project request with a clear signal («پروژه جدید», an explicit name such as «به اسم …» / «اسمش رو بذار …», a drive/explicit path, or an explicit target room) from Karen's personal chat.
- Phrases such as «یه پروژه واسم بساز», «یه پروژه می‌خوام در این زمینه», «تو همین پروژه یه صفحه بساز» and pasted URLs that happen to contain `project`/`create` are treated as work in the current project or normal chat, not project creation.
- URLs are stripped before path/intent extraction, so a link like `https://github.com/acme/project-create-studio` can no longer produce a bogus local path.
- A clear new-project request in a project room still explains that new projects are created from Karen's personal chat, and the executor refuses project creation outside Karen's personal chat.

### Run completion alerts
- When a real run finishes, Studio now:
  - sends a Windows desktop notification with the system notification sound (clicking it focuses and restores the app);
  - plays a short three-note chime through Web Audio;
  - shows an in-app toast with the run title.
- Failed runs get a distinct alert (lower chime, error toast and notification). Cancelled runs, quick status answers, `waiting_input` pauses and old runs marked completed when a user answers a question never alert. Duplicate or historical events do not notify twice.

### Public repository hygiene
- Removed personal/machine-specific paths and placeholders from tracked files; build and verification scripts now use environment variables, sibling checkouts or the project virtual environment.
- Generated verification evidence, old debug screenshots, internal planning notes and local agent instructions are kept out of the public repository via `.gitignore`; one clean, isolated workspace screenshot remains for the README.
- Added `CONTRIBUTING.md`, `SECURITY.md` and a cleaner production-oriented README.
- Tests: new backend `test_047_project_intent_guard.py` (vague project mentions/URLs create nothing; model guard in personal and project rooms; dispatch creates no folder/project), new `scripts/ui_verify_room_mentions.py` (8 checks), new `scripts/ui_verify_run_alerts.py` (16 checks), expanded `test_046_room_agent_membership.py` (room-bounded team delegation and model clamping).

## 2026-12-27

### Rooms, roster and Active Agents
- One-time, marker-guarded startup migration (`migration_room_agents_from_participation_v1`) restores visible non-internal agents who authored messages in non-personal rooms; later deliberate Edit Room removals survive restarts. Personal/Direct rooms and internal advisory agents stay untouched.
- Added the **Edit Room** modal (pencil on each room row and in the chat header): rename, change kind/category, and add/remove agents with immediate sidebar, header and inspector refresh.
- **Active Agents** panel now follows the selected room: shows only that room's agents with a count badge, Agents tab count, `Room: <name>` scope line and an empty-room hint; the welcome screen still shows all agents.

### Routing, Goal Mode and usage
- Default broadcasts wake only one lead (Karen when present); named agents answer only when mentioned; explicit team requests fan out only to eligible room agents.
- Goal Mode is explicit-only: model-proposed `goal.*` actions are dropped unless the current message clearly asks for Goal Mode, and chat-started goals run in a dedicated Goal Mode room. Finished goals never affect later messages.
- Real per-room and total token/cache accounting: OpenCode usage maps input + cache read/write to prompt tokens and output + reasoning to completion tokens; resumed sessions send a small cache-friendly delta prompt. Usage UI shows real measured numbers and never fabricates cache hits.
- Existing databases upgrade cleanly: schema migration adds `room_id`/`agent_id` usage columns before creating room usage indexes; legacy data opens without crashing.

### UI quality and stability
- Fixed chat scroll jump when opening a room and when older history loads: programmatic scroll positioning is distinguished from user scroll and no longer triggers history auto-loading.
- Fixed dark/light contrast issues across Workspace and AI Hub; added NF-24 anti-slop audit integration (vendored MIT rulebook by Miqdad Badjuber) to the NeuroForge v2 engine and repository.

## [2.0.0-beta.1] - 2026-12-22

- First Beta release with the NeuroForge v2 Markdown-map engine bundled as a frozen runtime.
- Separate installable Beta with its own product name, app ID (`ai.neuroforge.studio.beta`), installer, shortcut, credential namespace and data folder (`%APPDATA%\NeuroForgeStudioBeta`), installable beside stable Studio.
- Workspace, Karen Super Agent, Operations grid, Causal Graph, Code Environment, GitFlow, Universal AI Hub, Integrations, Env Vault, Reference Learning, Scheduled Jobs, Studio Browser, Voice Studio and the Mobile Companion PWA.
- Local-only backend (`127.0.0.1`), per-session API tokens, Windows Credential Manager storage for secrets and approval-gated terminal/file actions.

## Earlier Studio releases

- **0.3.x**: Goal Mode live runs, scheduled jobs, folder references, prompt enhancer, model-first turn planner, global personal chats, Persian-first UI and mobile PWA expansion.
- **0.2.x**: multi-agent rooms, workflows, task board, timeline, change intelligence, benchmark lab, voice input/output, reference learning, connectors, mobile companion and AI Hub provider presets.
