# 2026-12-24 upgrade — full Studio mobile app, agents/subagents, UI UX and NeuroForge v2 ERE

Engine: NeuroForge v2 `2.0.0-beta.1` from `D:\NeuroForge-v2`, commit `fb461a2b494e3c7b9932d884da1812f3920d6ee9` (ERE added and pushed to `parham6464/neuroforge-v2`). Beta runtime rebuilt and frozen. The same Studio UX/backend changes were synced to stable Studio (`D:\NeuroForge-Studio`, 0.3.1) against its preserved NeuroForge 0.4.1 runtime/branding and live data folder.

## What changed

### Evolution & Release Engineering (ERE) in NeuroForge v2
- New native domain `NF-18` / `17_evolution_release_engineering/`: `src/neuroforge/ere.py` (version/API/schema/client/deployment inventory; direction-aware JSON/OpenAPI contract diff + compatibility verdicts/adapters; Django/SQL Expand/Contract and legacy-reference analysis; evidence-based risk rubric; deployment feasibility; separate code/DB rollback; deprecation lifecycle; feature flags; artifacts under `.neuroforge/ere/`).
- Exposed through `neuroforge ere`, MCP tool `ere`, planner block `ere`, and impact key `evolution_impact`; analysis/planning only (never executes production migrations/deployments).
- Studio Beta `runtime/runtime.lock.json` now tracks `fb461a2…`; `packaging/runtime.spec` bundles workspace folders `13_deep_source_intelligence` … `17_evolution_release_engineering`; frozen MCP now reports **19 tools**.

### Workspace UI / UX
- Theme-aware Electron titlebar (`titleBarStyle: 'hidden'` + `titleBarOverlay`, IPC `studio:set-theme`), custom `.nf-titlebar` in Electron, matching light/dark surfaces.
- Sidebar split into **Agents** and **Projects** tabs with search, recent chats, agent cards with subagent counts/status, and Projects/rooms view with direct-room listing.
- Room deletion with confirmation modal (`DELETE /api/rooms/{id}`); backend cleans messages, sessions, events, room agents, attachments, room summaries, runs/tasks/todos, interactions, file folder and optional room references; active goal/run rooms are protected with a friendly message.
- Hierarchical project **Files tree** with expandable nested folders and file preview modal.
- Lazy chat history paging: initial page `limit=30`, scroll/top button loads older pages with `before` cursor and preserves scroll position; copy-message action.
- Image attachments open in an in-app preview with zoom toggle and direct blob download with the original filename; new `GET /api/attachments/{id}/download`, `Cache-Control: private, no-store`, `X-Content-Type-Options: nosniff`.
- Composer: paste images (`Ctrl+V`), `@Agent` mention autocomplete, undo/redo buttons + `Ctrl+Z`/`Ctrl+Y`, send with attachments.
- Command Palette (`Ctrl+K`) to jump to pages, agents, rooms and actions (including theme toggle).
- Agents page: subagent parent selector, create/edit model & provider, consultant max-tokens input now **10,000** (clamped 64–10,000; backend default/max 10,000, was 600).
- Tasks badge shows live progress only while a run is active (no perpetual 100%); Goal modal live stage/progress; Operations live bar.
- Project and Agent navigation separated; personal agent chat pages open as direct rooms.

### Agents, subagents, concurrency and Goal Mode
- Per-message concurrent dispatch: `_intake_dispatch` starts each user message immediately in its own run/thread; no queue acknowledgement; quick status replies still answer instantly without the heavy model. `test_025` now proves two concurrent model requests overlap (`max_active == 2`).
- Run-scoped collaboration: `@Agent` mentions (or exact agent names) pull collaborators into a run even without shared room membership; room membership is not mutated; `meta.collaborator_ids` records collaborators; compact mobile snapshot exposes it.
- Background subagent huddle: when an active agent has ≥2 subagents, subagents talk in two concurrent background sync rounds (progress, ownership, conflicts), hidden from normal chat/mobile snapshots (`subagent_message`), then the lead agent performs an internal final sync/cleanup turn (`subagent_cleanup`) and records evidence/timeline/run metadata. Hidden messages are available via `include_subagent=true`.
- Agents/subagents have independent provider/model; REST create/update/delete supports `parent_agent_id`; Karen's deterministic planner recognizes create agent/subagent with model/provider, edit agent name/role/model/instructions, and delete room (approval-gated destructive action).
- Goal Mode: status questions (`وضعیت حالت هدف…`, `حالت هدف: وضعیت…`) answer with live status/progress/stage/attempts without creating a new goal; transient exceptions in an attempt are recorded (`error`), visible run/task settle, and the loop continues with a different approach (blocked only after 3 consecutive errors); newest goal selection prefers running/active goals then latest started so an achieved new goal is not hidden behind an older paused one.
- Friendly Persian/English error text preserved; internal raw errors stay in evidence.

### Full Studio mobile PWA
- Rewritten `desktop/mobile/src/main.js` + `styles.css`: full app shell with bottom tabs **Chat / Agents / Projects / Tasks / More** and tool screens for Files (hierarchical tree + preview), Goals (status/progress/attempts/start/pause/resume/stop), Activity, Schedules (CRUD/run-now), Memory, References, AI Hub (providers/keys/Karen brain), Connectors, Workflows/Benchmarks, Privacy/Audit approvals, Infinity Learning and Studio Browser.
- Agents screen supports create/edit model/provider, parent selector/subagents, personal chat, pause/resume/delete; Projects screen supports create project/room, edit members, delete room confirm; Tasks screen supports runs/todos and Task Board CRUD.
- Chat: encrypted relay preserved (pairing gate/QR/revocation/persistent login); attachment upload (file picker + paste image), attachment preview/zoom/download, `@Agent` mention autocomplete, voice input, lazy older-message loading, optimistic pending messages, interaction cards.
- Hosted PWA replaced with the new full build: `https://neuroforge-mobile-encrypted-companion-for-studio-r6qcwzwwdu.openbot.site` (7 files, ~0.5 MB; compatible with both Beta and stable pairing labels).
- Existing verification selectors (`.m-app`, `.m-agent-chip`, `.m-online`, `#mInput`, `#mSend`, `.m-msg.agent .m-bubble`, `#mMessages`, `.m-interaction`, `.m-gate`, `.m-gate-orb.revoked`) remain valid.

### Test harness / hygiene
- Backend tests now use an in-memory hermetic OS-vault double (conftest autouse fixture) so test runs never leak credentials into Windows Credential Manager. Stale orphaned test credentials left by earlier runs were removed from the local Windows vault while preserving live Beta/stable provider/mobile-pairing entries (this was required because Windows Credential Manager quota blocked new pairing/keys); no live DB data was changed.
- Added `backend/tests/test_027_upgrade_features.py` (consultant cap, paging/download/room delete, agent/subagent CRUD + Karen intents, goal status/exception continuation, mention collaboration, subagent huddle/cleanup).
- Added `scripts/ui_verify_upgrade.py` browser suite (21 checks) and extended `scripts/verify_mobile.py` with full mobile screen checks (18 checks total).

## Verification evidence (2026-12-24)

| Check | Result | Evidence |
|---|---|---|
| NeuroForge v2 ERE suite | **PASS** (43/43 pytest, ruff, links 267/0, validate_map, walk_test; pushed `fb461a2`) | `D:\NeuroForge-v2` logs / prior round evidence |
| Beta backend full suite | **PASS — 92/92** earlier full run + targeted gate rerun **PASS** | `docs/evidence/backend-tests.txt`, `docs/evidence/neuroforge-quality-gate.json` |
| Beta lint | **PASS** — ruff clean backend/tests/scripts/packaging | gate evidence |
| Beta frozen runtime | **PASS — 14/14 checks** incl. 19-tool MCP, `ere` tool, frozen ERE CLI + planner block, static UI + mobile PWA, voice engines | `docs/evidence/runtime-verification.json` |
| Beta main browser E2E | **PASS — 68/68**, 0 errors, 19 screenshots | `docs/evidence/ui-verification.json` |
| Beta Goal/Cron/References/Enhancer E2E | **PASS — 19/19**, 0 errors | `docs/evidence/ui-verification-v3.json` |
| Beta upgrade browser E2E | **PASS — 21/21**, 0 errors, 7 screenshots (sidebar tabs/search, personal chat, lazy history, files tree, image zoom/download, paste/mentions/undo, palette, subagent parent, 10,000 cap, room delete) | `docs/evidence/ui-verification-upgrade.json` |
| Hosted mobile relay E2E (Beta) | **PASS — 18/18**, 0 app console errors (full tabs/screens/settings + chat/pairing/revocation) | `docs/evidence/mobile-verification.json` |
| Electron embedded browser | **PASS — 10/10** checks, isolated profile, real webview + IPC capture | `docs/evidence/electron-browser-verification.json` |
| Installed Beta live app | **PASS — 19/19**: installed runtime/renderer hashes match, health `2.0.0-beta.1` / `2.0.0-beta.1`, doctor engine ok, titlebar overlay + Electron bridge + theme toggle + Ctrl+K, live DB SHA-256 and stats unchanged (`a0fcc8b1…`) | `docs/evidence/dec24-live-install-beta.json`, `docs/evidence/installed-live-beta.png` |
| Silent install + `--smoke` (Beta) | **PASS** exit 0, bundled runtime, isolated profile | `docs/evidence/installed-smoke.json` |
| NeuroForge Quality Gate (Beta) | **PASS** — tests/lint/URL smoke/static security scan (0 high/critical) | `docs/evidence/neuroforge-quality-gate.json` |

### Artifacts
- Installer: `release/NeuroForge-Studio-Beta-Setup-2.0.0-beta.1.exe` — 158,846,884 bytes, SHA-256 `a0fcc548140d0c9b79545f7c7dfe2676059761a1c5c2f3fad6a1cfdf2119a161` (unsigned).
- Runtime exe: 57,110,563 bytes, SHA-256 `3231407c7251ed0f9712864b12cd8327b33c50fda87556be2b1e85b7c271e9e1`.
- Installed at `F:\Users\10\AppData\Local\Programs\NeuroForge Studio Beta`; live data at `%APPDATA%\NeuroForgeStudioBeta\data` preserved byte-for-byte (3 projects, 7 rooms, 73 messages, 2 goal runs).
- Stable installer: `D:\NeuroForge-Studio\release\NeuroForge-Studio-Setup-0.3.1.exe` — 160,190,253 bytes, SHA-256 `bd081ab3a86a3a9a656dc0aedf7ab60181ae631824f9f10cb41867bf479c44d6` (unsigned); stable live DB `539f056c…` preserved.

## Notes and limits
- Stable Studio keeps NeuroForge `0.4.1` (`D:\neuroforge`) and version `0.3.1`/branding/data folder; its runtime/spec/lock were deliberately not switched to v2 ICM. The synced Studio code passed stable runtime verification (11/11), main E2E 68/68, v3 19/19, upgrade E2E 21/21, mobile 18/18, Electron 10/10, installed live 19/19 and its own quality gate.
- Hosted PWA service worker is blocked by OpenBot hosting CSP (`worker-src 'none'`); persistence is via localStorage + device pairing, verified after reload.
- Installers are unsigned (no code-signing certificate), so Windows SmartScreen may warn.
- A literal multi-hour live Goal Mode model run and real external provider billing/accounts remain outside automated verification; deterministic tests cover loop continuation, status answers, exception recovery, concurrency and subagent huddles.
