# AI-first control plane, Studio CLI and the Dec-26 bug round — design

Date: 2026-12-26. Status: approved by the user as "evaluate, refine and build it" (the user asked for
autonomous completion; no further questions).

## Intent and why

The user reported, with screenshots of the running app:

1. Asking Karen to rename a project broadcast the request to all 8 specialist agents (a team run), every part
   failed or was stopped, and Karen repeated the same "I split the tasks" message. The project name itself had
   been stored wrong ("پروژه هم Neurofordge-Studio").
2. Every agent's personal chat is still a room inside a project (one "Direct: Karen" per project), not a separate
   personal chat.
3. Persian text is garbled in the terminal panel and in mixed Persian/Latin chat messages.
4. There is no CLI, so the app cannot be tested end to end; the user wants a CLI that uses exactly the app's logic
   to test every mode on a small project and to find bugs.
5. A project name cannot be changed after creation (no UI, no chat action).
6. Idea from the user: the app should take its intelligence from the model itself. The app should not decide things
   with hand-written rules (project creation etc.); it should be a UI with tools that the AI (Karen) drives. The AI
   should decide when it needs a name, understand an unexpected answer, decide whether agents are needed, and add
   agents when asked.

Root cause of 1, the wrong names and most "stupid" behaviour: `karen.parse_intent` is a large regex planner that
runs before the model and wins whenever it matches. It has no rename intent, extracts "پروژه هم X" as a name,
treats "تو فایل D" (a typo for "تو درایو D") as a file write, and `agent_team.is_substantive_work_request`
treats any sentence containing "تغییر" as real work, so a rename is broadcast to the whole team.

## Goals

- Karen's model decides each turn (app actions, clarifying question, direct answer, solo work, or team) from the
  real app state and the action catalog; the app validates and executes.
- A rename is a two-second direct action in chat and in the UI; a management request never starts a team run.
- One personal chat per agent, outside the project tree, with history preserved.
- Persian text renders correctly everywhere it is shown (terminal hint, chat with Latin paths/commands).
- A CLI (`python -m studio_backend studio ...`, also in the frozen runtime) that drives the real app over its own
  HTTP/WebSocket API plus scripted end-to-end scenarios on a small test project.
- All existing behaviour that is not in scope stays as it is; the full backend suite, the UI E2E scripts, the
  frozen runtime checks and the installed app stay green.

## Non-goals

- No parity claim with OpenBot's harness.
- No change to the NeuroForge engine, voice, mobile app or installer signing.
- The deterministic planner is not deleted: it stays as the fallback when no model is connected or the model call
  fails, and as a safety net.

## Approaches considered

1. Keep the regex planner and patch each phrase. Rejected: every patch is another special case, and the user
   explicitly asked for the model to run the app.
2. Pure model, no guards. Rejected: a wrong destructive action or a hallucinated id would hit the user's data.
3. **Chosen: model-first with app-side guards and a deterministic fallback.** One planner call per Karen turn
   returns a small JSON decision; the app validates it against the catalog and state, executes through the existing
   executor, and keeps every safety rule (approval cards for destructive actions, path safety, name/location
   validation, team size cap).

## The turn decision

`karen_turn.py` (pure): builds the planner prompt and parses the reply.

```json
{
  "mode": "actions | ask | answer | work | team",
  "reply": "short text for the user (answer mode, or a lead-in for actions)",
  "question": "one clarifying question (ask mode)",
  "actions": [{"action": "catalog.name", "args": {}, "title": ""}],
  "team": {"agents": ["agent name or id"], "brief": "what the team must deliver"},
  "project_id": "project the work/team must run in (optional)"
}
```

- `actions`: execute now through `_execute_karen_action` (existing executor, existing approval flow).
- `ask`: create a question interaction; the answer comes back as a normal message that ends with
  `— پاسخ من: <answer>`; the planner prompt explains that convention, so an unexpected answer is interpreted by the
  model, not by a regex.
- `answer`: post `reply` directly (no heavy run).
- `work`: existing heavy Karen run (tools, NeuroForge advisory) in `project_id` or the room's project.
- `team`: existing team delegation, with the agents and brief chosen by the model; the app caps the team and
  refuses paused/internal/super agents.

Guards that never depend on the model: catalog whitelist (`filter_actions`), `sanitize_args` (a location is never a
project name), executor validation (real project name, drive exists, path inside the project), destructive actions
require the approval card, team only for `mode == "team"`.

Fallback: no brain provider, model error, timeout or invalid JSON → the existing deterministic path
(`parse_intent`, then `_propose_karen_actions`, then the model reply), extended with a rename intent.

Setting `karen_ai_first` (default on) switches the model-first path; off restores the previous behaviour.

## Personal chats

- A system project (`context.system == "direct"`, name "چت‌های شخصی", folder `<workspace>/Personal Chats") owns one
  personal room per agent. `list_projects()` hides it; `GET /api/direct-rooms` lists its rooms.
- `ensure_direct_room(agent_id)` and `agent_message(agent_id, ...)` always use that project.
- Startup migration: every room with category `Direct` (or kind `personal` named `Direct: …`) moves into the system
  project; rooms of the same agent merge into the newest one (messages, attachments, runs, interactions, timeline,
  session events, tasks, usage re-pointed) inside one transaction, after a timestamped backup of the database file.
- UI: the project tree never shows personal rooms; the top-level "چت شخصی" section and each agent's "چت شخصی" link
  open the global room; a personal chat header shows no project name.

## Rename

- Chat: `project.update` is already in the catalog and the executor; the executor now resolves the project by id or
  name, validates the new name and reports old → new. The deterministic fallback gains a rename intent.
- UI: an edit dialog on the Projects page (name, description, category) and a rename action on the Workspace
  project row.

## Persian rendering

- xterm.js cannot reorder RTL text, so no Persian is written into the terminal any more: the shell's own messages
  become ASCII English and the Persian hint is an HTML line (`dir="rtl"`, Latin tokens in `<code dir="ltr">`) under
  the terminal header.
- Chat: inline code and paths are isolated LTR runs; paragraphs keep `dir="auto"`.

## CLI

`python -m studio_backend studio <command>` (and `neuroforge-studio-runtime.exe studio <command>`):

- Starts the real FastAPI app in-process on a free loopback port with `--data-dir` (isolated by default for
  scenarios), or talks to a running app with `--url/--token`.
- Commands: `status`, `doctor`, `projects`, `project create|rename|delete`, `rooms`, `room create|show`,
  `agents`, `agent create|message`, `direct-rooms`, `chat` (send + wait + show run, messages, interactions),
  `runs`, `run cancel`, `stop`, `interactions`, `interact`, `events` (WebSocket), `terminal`, `files`, `memory`,
  `tasks`, `schedules`, `goals`, `infinity`, `env`, `references`, `providers`, `settings`, `usage`, `dashboard`,
  `audit`, `timeline`, `plan` (dry-run of the turn decision), `api` (raw call), `scenario`.
- `studio scenario [names]` runs scripted end-to-end checks on a temp data dir and a small temp project with a
  scripted model (a local OpenAI-compatible stub), prints PASS/FAIL per check and writes JSON evidence.

## Constraints

- Do not touch `D:\NeuroForge-Studio`; no leaked Claude Code source; no git history rewriting; no secrets in code,
  logs or chat; the live database is only touched by the app's own startup migration (with a backup).
- Persian UI copy stays Persian; terminal-internal text is ASCII.
- Existing tests must keep passing (151 backend tests at the start of this round).
