# Changelog

All notable changes to NeuroForge Studio are documented here. The bundled
NeuroForge engine keeps its own version (`0.4.1`) and changelog; see
`runtime/runtime.lock.json`.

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
