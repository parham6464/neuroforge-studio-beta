# DeepSeek Harness → NeuroForge Studio adaptation notes

Source reviewed: <https://github.com/deepseek-ai/deepseek-harness> at commit
`9e7a0955611d0ce6ad198b8b750cbb90ee1d120b` (shallow clone on 2026-12-21).
Package `@deepseek-ai/dsh-root` version `0.3.0-rc.4`; README marks it as a
developer preview with explicit compatibility-breaking-change warning.
License: MIT, Copyright (c) 2026 DeepSeek (full text in
`THIRD_PARTY_NOTICES.md`). The repo also publishes its own
`THIRD_PARTY_NOTICES.md` for dependencies.

## What its documentation describes (verified)

- **Everything is a plugin** built on Cordis: plugins contribute services,
  typed events and reversible effects to a shared context. Model adapters,
  tool registry, session log, approval policy and the agent loop itself are
  plugins replaceable from configuration (`docs/architecture.md`).
- **Profiles and bundles** compose plugin trees at boot; shipped profiles stack
  bundles over `dsh-base` (model adapters, tools, persistence, sandbox/approval,
  settings, credentials, telemetry, plugin manager).
- **Events, turn flow, session log and capability seams** are documented
  architecture sections; session history is event-oriented and projected into
  UI/state views.
- **Desktop application** is itself an Electron app shipping the production
  runtime in resources.
- Safety and third-party licenses are documented (`SAFETY.md`,
  `THIRD_PARTY_NOTICES.md`).

## What NeuroForge Studio adopted (own implementation, no copied code)

| Harness idea | Studio implementation |
|---|---|
| Everything replaceable as a plugin | `backend/studio_backend/plugins.py`: `PluginRegistry` records engines, store, bus, adapters, services and vault with explicit capability metadata; `/api/plugins` exposes them. `ToolRegistry` records callable Studio/NeuroForge tools. |
| Event-sourced sessions | `session_events` append-only table + `StudioStore.project_session()` projection, separate from the `messages` read model; every message/agent status becomes an event. |
| Agent registry | `agents` table with engine/provider/model/role/status/parent/visibility + `/api/agents`, Control Center UI. |
| Subagent system | Parent/child lineage with the explicit contract `subagent_visibility = full | partial | unavailable`. Workflow runner creates real children; engines that expose nothing show unavailable and no invented tree. |
| Model adapters | `adapters/neuroforge_core.py`, `openai_compatible.py`, `cli_agents.py`; provider hub tests real availability and capabilities. |
| Tool registry | `ToolRegistry` + the unchanged 14-tool NeuroForge MCP server accessible through the bundled exe. |
| Approval and interaction seams | `approvals` table, two-step restore, Privacy Center queue/history, explicit protected operation policy; clarification is never authorization. |
| Session projection | `/api/rooms/{id}/projection` replays session events into messages, agent states and artifacts. |
| Workflow / Agent Teams | Sequential workflow engine with persisted runs, a dedicated Automations room, task board, cross-agent review and shared rooms with a real communication bus. |
| Human-readable auditability | Engineering Timeline with inspectable event payloads, Change Intelligence snapshots/diffs, Benchmark history. |

## What was intentionally not adopted

- **No Cordis runtime or DeepSeek Harness dependency**: Harness is a developer
  preview that warns of compatibility-breaking changes; depending on it would
  risk the stability of Studio and add a Node runtime requirement to the
  backend. Studio keeps its lightweight Python registries instead.
- **No copied source files or UI**: the license permits reuse with notice, but
  Studio only adapted architectural patterns with its own code. No DeepSeek
  Harness source is present in the installer.
- **No proprietary DeepSeek provider assumptions**: model providers stay
  OpenAI-compatible/local/CLI-agnostic.

## License compliance

- `THIRD_PARTY_NOTICES.md` includes the DeepSeek Harness MIT copyright and full
  MIT text, the reviewed commit, and a clear statement that it is an
  architectural reference with no source copied.
- The bundled NeuroForge license is copied to `licenses/NEUROFORGE_LICENSE.txt`
  and packaged under `resources/licenses/`.
