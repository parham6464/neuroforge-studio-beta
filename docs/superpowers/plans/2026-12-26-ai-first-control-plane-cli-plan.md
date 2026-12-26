# AI-first control plane, Studio CLI and Dec-26 bug round — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Karen's model decides each turn through a validated tool catalog, a CLI drives the real app for end-to-end tests, and the reported bugs (rename broadcast, personal chats under projects, garbled Persian, no rename) are fixed.

**Architecture:** One planner model call per Karen turn returns a small JSON decision (`karen_turn.py`); `store.py` validates it against the action catalog and executes it through the existing executor, falling back to the existing deterministic planner when no model answers. Personal chats move to a hidden system project through a transactional startup migration. The CLI (`cli.py`) runs the real FastAPI app in-process and talks to it over HTTP/WebSocket; `cli_scenarios.py` adds a scripted model stub and end-to-end scenarios.

**Tech Stack:** Python 3.13, FastAPI, uvicorn, sqlite3, httpx (already a dependency), `websockets` (already a dependency), React 18 + Vite + TypeScript, xterm.js, Playwright (existing UI verify scripts).

**Spec:** `docs/superpowers/specs/2026-12-26-ai-first-control-plane-cli-design.md`

## Global Constraints

- Do not touch `D:\NeuroForge-Studio`; no leaked Claude Code source; no git history rewriting; no secrets in code, logs or chat.
- The live database is only changed by the app's own startup migration, which must back up `studio.db` first.
- Persian UI copy stays Persian; text written into the xterm terminal is ASCII only.
- Every task: tests first (watch them fail), then the smallest change, then the full backend suite (`pytest backend/tests -q`) and `ruff check backend/studio_backend backend/tests scripts packaging`.
- Commit after each task with the OpenBot co-author trailer.

## Review Focus

- A model reply that is not valid JSON, or names an unknown action, must fall back or be dropped, never crash a turn. Pinned in Task 3.
- A location answer ("تو درایو D", `D:\`) must never become a project name in either path. Pinned in Tasks 3 and 7.
- A management request (rename, delete, list, status, question about the app) must never start a team run. Pinned in Task 3.
- The direct-room migration must be idempotent and must not lose messages. Pinned in Task 5.
- The terminal must not receive Persian text from the backend. Pinned in Task 6.

---

### Task 1: Studio CLI core

**Files:**
- Create: `backend/studio_backend/cli.py`
- Modify: `backend/studio_backend/__main__.py`
- Test: `backend/tests/test_036_cli.py`

**Interfaces:**
- Produces: `cli.main(argv: list[str] | None) -> int`; `cli.ServerHandle(data_dir, token="")` with `.start()`, `.stop()`, `.base_url`; `cli.StudioClient(base_url, token="")` with `.request(method, path, data=None, params=None) -> Any`, `.ws_events(seconds)`, `.ws_terminal(project_id, commands, timeout)`; `cli.run_cli(argv, *, stdout=None) -> int` for tests.

- [ ] **Step 1: Write the failing test** — `test_036_cli.py::test_cli_health_and_projects_on_isolated_data_dir`: `run_cli(["--data-dir", str(tmp_path/"data"), "status"])` returns 0 and prints `ok`; `run_cli([... "projects"])` prints `[]`; `run_cli([... "api", "POST", "/api/projects", "--data", json.dumps({"name": "Demo", "path": str(project_dir)})])` returns 0 and the next `projects` call prints `Demo`.
- [ ] **Step 2: Run it and watch it fail** (`pytest backend/tests/test_036_cli.py -q` → import error / unknown command).
- [ ] **Step 3: Implement `cli.py`** — argparse tree, in-process uvicorn server on a free port (`Settings(data_dir=..., token=..., host="127.0.0.1", port=free)`), urllib-based client with `x-studio-token`, JSON output by default and `--json`, the command list from the spec, `api` raw call, `chat` (post message, poll `/api/runs?room_id=`, print new messages and waiting interactions), `events` and `terminal` over `websockets.sync.client`.
- [ ] **Step 4: Wire `studio` into `__main__.py`** (`if args and args[0] == "studio": return cli.main(args[1:])`).
- [ ] **Step 5: Run the test and the suite** — green; ruff clean.
- [ ] **Step 6: Commit.**

### Task 2: Scripted model stub and scenario runner

**Files:**
- Create: `backend/studio_backend/cli_scenarios.py`
- Modify: `backend/studio_backend/cli.py`
- Test: `backend/tests/test_037_cli_scenarios.py`

**Interfaces:**
- Produces: `cli_scenarios.StubModelServer(rules)` with `.base_url`, `.calls` (list of `{"kind": str, "system": str, "user": str}`), `.start()`, `.stop()`; `cli_scenarios.run_scenarios(names, *, work_dir, keep=False) -> dict` returning `{"ok": bool, "checks": [{"name": str, "ok": bool, "detail": str}], "path": str}`; CLI command `studio scenario [names...] [--keep]`.

- [ ] **Step 1: Write the failing test** — `test_037_cli_scenarios.py::test_core_scenario_passes`: `run_scenarios(["core"], work_dir=tmp_path)` returns `ok=True` and includes checks `health_ok`, `project_created`, `room_created`, `message_roundtrip`, `terminal_echo`.
- [ ] **Step 2: Run it and watch it fail.**
- [ ] **Step 3: Implement the stub** — `GET /v1/models`, `POST /v1/chat/completions`; classify a call by its system prompt (`KAREN_TURN_PLANNER` marker → planner; `Team delegation` → worker; `Team synthesis` → lead; otherwise main reply); planner answers come from `rules` (regex on the last user message) and default to `{"mode": "answer", "reply": "..."}`.
- [ ] **Step 4: Implement the scenario runner** — temp data dir, small project (`index.html`, `app.py`, `README.md`), stub provider registered and bound as Karen's brain, scenarios `core`, `management`, `team`, `direct`, `planner_fallback`, `safety`; every check recorded with a detail string; JSON evidence written to `<work_dir>/scenario-report.json`.
- [ ] **Step 5: Run the test and the suite** — green.
- [ ] **Step 6: Commit.**

### Task 3: Model-first turn planner

**Files:**
- Create: `backend/studio_backend/karen_turn.py`
- Modify: `backend/studio_backend/store.py`, `backend/studio_backend/app_action_catalog.py`
- Test: `backend/tests/test_038_ai_first.py`

**Interfaces:**
- Produces: `karen_turn.build_prompt(state, message, language) -> tuple[str, str]`; `karen_turn.parse_reply(text) -> dict | None` with keys `mode`, `reply`, `question`, `actions`, `team`, `project_id`; `store.StudioStore._karen_turn_plan(room, project, message, run_id) -> dict | None`; run meta key `karen_turn_plan`.

- [ ] **Step 1: Write the failing tests** (stub model through a real provider row, `STUDIO_TEAM_ORCHESTRATION=1`):
  - `test_rename_is_a_direct_action_not_a_team_run`: planner rule returns `project.update`; after the turn the project name changed, no `team-dispatch` message exists, run meta has no `team_orchestration`.
  - `test_create_project_uses_model_name_and_drive`: rule returns `project.create {"name": "neuroforge-studio-landing", "drive_root": "D:\\"}` → project exists with that exact name.
  - `test_location_answer_never_becomes_a_name`: rule returns `project.create {"name": "تو درایو D"}` → no project named that; a question interaction asks for the name and keeps `D:\`.
  - `test_model_can_ask_for_a_name_and_use_an_unexpected_answer`: first turn `ask`, answer "اسمش رو بذار landing" → second turn `actions` with `project.create`; project created.
  - `test_model_decides_team_only_when_asked`: `team` mode with two agents → exactly those two get run tasks; `actions` mode → none.
  - `test_invalid_model_reply_falls_back_to_deterministic`: stub returns garbage → the deterministic planner's result is used (status query answered) and the turn does not crash.
  - `test_no_model_uses_deterministic_path`: no brain provider → deterministic path.
- [ ] **Step 2: Run them and watch them fail.**
- [ ] **Step 3: Implement `karen_turn.py`** — prompt with state (projects, agents with roles, rooms, current room/project, recent conversation, pending/answered interactions, the `— پاسخ من:` convention) and the catalog; tolerant JSON extraction; mode whitelist; action filtering through `actions_catalog.filter_actions` (limit 8); team agent names/ids kept as given.
- [ ] **Step 4: Integrate in `store.py`** — call the planner once per Karen turn in `dispatch_message` (skip for internal rooms, continuations, attachments, side runs), store it in run meta, use it for the team decision (`_build_team_delegation_plan(..., turn_plan=...)`), for the advisory skip, for the work project, and in `_invoke_karen(..., turn_plan=...)` for `actions`/`ask`/`answer`/`work`; keep the deterministic path when the plan is `None`; setting `karen_ai_first`.
- [ ] **Step 5: Extend `sanitize_args`** for `project.create` name validation (reject location-like names, verb phrases, generic words) and for `project.update` (a location-like new name is dropped).
- [ ] **Step 6: Run the tests and the suite** — green.
- [ ] **Step 7: Commit.**

### Task 4: Rename in the executor, the fallback planner and the UI

**Files:**
- Modify: `backend/studio_backend/store.py`, `backend/studio_backend/karen.py`, `desktop/frontend/src/pages/Projects.tsx`, `desktop/frontend/src/pages/Workspace.tsx`
- Test: `backend/tests/test_039_rename.py`, `scripts/ui_verify_v8.py`

**Interfaces:**
- Consumes: `project.update` action from Task 3.
- Produces: executor resolves `project_id` by id or name; `karen.parse_intent` returns `{"intent": "project.update", "actions": [{"action": "project.update", "args": {"project_id", "name"}}]}` for rename phrasings; Projects page edit dialog (`data-testid="project-edit"`), Workspace rename button (`data-project-rename`).

- [ ] **Step 1: Write the failing tests** — `test_039_rename.py`: `parse_intent("اسم پروژه Portfolio رو بذار landing")` → `project.update` with `name == "landing"`; executor with `project_id` given as a name renames and the reply contains old and new names; a location as the new name is rejected; "یه پروژه بساز به اسم X" still returns `project.create`.
- [ ] **Step 2: Run them and watch them fail.**
- [ ] **Step 3: Implement** — executor `project.update` (resolve by id/name, validate with `karen_planner._valid_project_name`, reject locations, reply `نام پروژه از «old» به «new» تغییر کرد.`), planner rename intent before the project-create branch, UI edit dialog + Workspace rename.
- [ ] **Step 4: Add `scripts/ui_verify_v8.py`** — rename through the Projects dialog and through chat; assert the new name is shown.
- [ ] **Step 5: Run tests, suite, ruff, UI verify** — green.
- [ ] **Step 6: Commit.**

### Task 5: Global personal chats

**Files:**
- Modify: `backend/studio_backend/store.py`, `backend/studio_backend/app.py`, `desktop/frontend/src/state/StudioContext.tsx`, `desktop/frontend/src/pages/Workspace.tsx`, `desktop/frontend/src/lib/types.ts`
- Test: `backend/tests/test_040_direct_rooms.py`, `scripts/ui_verify_v8.py`

**Interfaces:**
- Produces: `store.StudioStore._ensure_direct_project() -> dict`; `store.StudioStore.list_direct_rooms() -> list[dict]`; `GET /api/direct-rooms`; `StudioContext.directRooms: Room[]`; `ensure_direct_room(agent_id)` ignores any project and returns the global room.

- [ ] **Step 1: Write the failing tests** — two projects each with a "Direct: Karen" room and messages; after `StudioStore(settings)` the two rooms are one room in the system project with all messages, `list_projects()` does not contain the system project, `list_direct_rooms()` returns one room for Karen, `ensure_direct_room("agt_karen")` is idempotent, a second start does not change anything, and the database backup file exists.
- [ ] **Step 2: Run them and watch them fail.**
- [ ] **Step 3: Implement the backend** — system project, `list_projects` filter, `list_direct_rooms`, global `ensure_direct_room`/`agent_message`, transactional migration with backup, `GET /api/direct-rooms`.
- [ ] **Step 4: Implement the frontend** — `directRooms` in the context (refreshed on `rooms.changed`, `message.created`, `agent.reply`), Workspace direct section and agent "چت شخصی" use it, personal chat header without project name, recent list without project name for personal rooms.
- [ ] **Step 5: Extend `ui_verify_v8.py`** — personal chats are top-level, one per agent, not under any project, and the header shows no project.
- [ ] **Step 6: Run tests, suite, ruff, UI verify** — green.
- [ ] **Step 7: Commit.**

### Task 6: Persian rendering

**Files:**
- Modify: `backend/studio_backend/terminal.py`, `backend/studio_backend/app.py`, `desktop/frontend/src/components/TerminalPane.tsx`, `desktop/frontend/src/v2.css`, `desktop/frontend/src/components/MarkdownView.tsx`
- Test: `backend/tests/test_041_terminal_ascii.py`, `scripts/ui_verify_v8.py`

**Interfaces:**
- Produces: terminal `ready` message keeps `note` (Persian) for the UI and adds `hint`; `terminal.py` emits ASCII only; `TerminalPane` renders `.nf-term-hint` (`dir="rtl"`) and writes no Persian into xterm.

- [ ] **Step 1: Write the failing test** — every string `ProjectShell` can emit for built-ins and errors matches `^[\x00-\x7F]*$` after stripping ANSI codes.
- [ ] **Step 2: Run it and watch it fail.**
- [ ] **Step 3: Implement** — ASCII shell messages, HTML hint in the pane, CSS `unicode-bidi: isolate` + `direction: ltr` for inline code and paths in messages.
- [ ] **Step 4: Extend `ui_verify_v8.py`** — the terminal hint element exists with `dir="rtl"`, the xterm buffer has no Persian characters, and a chat message containing a Windows path renders the path in an LTR-isolated code element.
- [ ] **Step 5: Run tests, suite, ruff, UI verify** — green.
- [ ] **Step 6: Commit.**

### Task 7: Fallback planner robustness

**Files:**
- Modify: `backend/studio_backend/karen.py`
- Test: `backend/tests/test_042_planner_robustness.py`

- [ ] **Step 1: Write the failing tests** — "… اسم پروژه هم NeuroForge-Studio" → name `NeuroForge-Studio`; "یه پروژه بساز تو فایل D" → `project.create` with `drive_root == "D:\\"` (not `file.write`); clarify answer "توی فایل D یه پوشه با یه اسمی که می خوای" is not used as a project name (location kept, name asked again).
- [ ] **Step 2: Run them and watch them fail.**
- [ ] **Step 3: Implement** — name extraction strips "پروژه هم/نام پروژه/اسم پروژه" prefixes, "فایل D"/"فایل درایو D" counts as a drive hint, a project-create request wins over a bare "فایل" word, clarify answers that contain a location keep the location and re-ask for the name.
- [ ] **Step 4: Run tests, suite, ruff** — green.
- [ ] **Step 5: Commit.**

### Task 8: Verification, build, install, docs

**Files:**
- Modify: `docs/DEC25_MEGA_ROUND_2.md`, `CHANGELOG.md`, `scripts/ui_verify_v8.py` (final), `scripts/nf_verify.ps1` (unchanged unless needed)

- [ ] **Step 1:** `pytest backend/tests -q` and `ruff check …` — green; record counts.
- [ ] **Step 2:** `python -m studio_backend studio scenario` — all scenarios pass; save the report under `docs/evidence/`.
- [ ] **Step 3:** UI E2E on the dev server: `ui_verify_v8.py`, `ui_verify_v7.py`, `ui_verify_v6.py`, `ui_verify_v5.py`, `ui_verify_v4.py`.
- [ ] **Step 4:** Rebuild the frontend, the frozen runtime and the installer; install silently; verify the installed app (`--smoke`, `verify_electron_browser.py`, installed runtime `studio scenario core`).
- [ ] **Step 5:** Docs + changelog, commit, push.
