# 2026-12-24 — Continuation flow fix (Beta 2.0.0-beta.1)

## Reported problem

After the user typed «ادامه بده» at 16:08, Studio posted nothing until the model
finished ~14 minutes later. The first line of the final 5,020-character answer was
`از بررسی وضعیت فعلی پروژه و تست‌ها ادامه می‌دهم تا ببینم کار قبلی دقیقاً کجا متوقف شده است.`
glued directly to the next paragraph. A live DB/read-only trace found three general
defects rather than one message-specific phrase problem:

1. **No immediate visible start signal.** `_resume_run_work` asked the model to say
   "what it is continuing" in its first line, so the acknowledgement only appeared as
   the first sentence of the final `AdapterReply` after the slow advisory + model +
   tool work completed.
2. **NeuroForge v2 received the bare command.** `dispatch_message` passed the raw
   user message (`ادامه بده`) to `_run_advisory_for_turn`, so the fresh NeuroForge v2
   plan was built for the literal word "continue" instead of the actual task, its
   previous run state, failed steps and continuation instruction. Chained continues
   (a failed run whose trigger was itself «ادامه بده») lost the original request entirely.
3. **Separate assistant text parts were glued.** `_extract_opencode_stream` joined
   OpenCode `text` events with `"".join(...)`, removing paragraph boundaries between
   distinct parts (`...است.پروژه یک اپ...`). Only Karen's resume path had any handling;
   regular agents/providers had no continuation-aware prompt or cleanup.

## General fix

- **Shared continuation preflight** (`StudioStore._looks_like_continuation_message`,
  `_build_continuation_context`, `_resume_run_context`, `_completed_continuation_context`,
  `_prior_continuation_runs`, `_project_has_tests`):
  - Recognizes Persian/English continuation commands through `progress_plan.RESUME_RE`
    while leaving explicit action commands (new project/room/agent, goal, schedule,
    stop, etc.) on their existing flows.
  - Recovers the real original request, run title/status/error, failed/unfinished tasks
    and test relevance across chained continuation runs; resolves the continuation
    agent from the previous run's `target_agent_ids`.
  - Language is chosen from the original task (so an English project request gets an
    English start note and final answer, Persian stays Persian).
- **Immediate, idempotent acknowledgement** (`_post_continuation_ack`): as soon as a
  resumable/completed continuation is recognized in `dispatch_message`, Studio inserts
  a real visible `message` from the continuing agent with
  `artifact.action = "continuation-ack"` and `artifact.evidence.message_id = <user message id>`,
  before the NeuroForge advisory task or any model call. It emits the normal message
  event, so the UI shows it immediately; dedupe by `message_id` prevents duplicates
  when `_resume_run_work` / `_continue_previous_work` runs or a direct invocation happens.
  Existing return values/counts (`replies`, `initial_replies`) are unchanged.
- **NeuroForge v2 gets the real task, first, for every agent**:
  - `dispatch_message` builds an enriched continuation request (original request,
    previous work title/status/last stop or error, failed/unfinished steps, explicit
    "continue this same work, do not start over" instruction) and sends that to
    `_run_advisory_for_turn` → real NeuroForge v2 `plan` + `analyze` for any target
    agent (Karen, OpenCode, regular providers), then marks the advisory with
    `continuation_for_message`.
  - Direct `_invoke_karen` / `_continue_previous_work` calls and `_resume_run_work`
    recompute a fresh, marked NeuroForge advisory through
    `_ensure_continuation_advisory` when called without the dispatch preflight.
  - The continuation prompt tells the model the short start message has already been
    posted, not to repeat it or open the final answer with "I'll continue by checking…",
    and to follow the fresh `[NeuroForge plan advisory]` block.
- **Regular agents/providers share the flow**: dispatch passes the same continuation
  prompt as `prompt_override` to non-super agents, records
  `evidence.continuation = true`, `intent = "work.resume"`, target run/kind in `resume`,
  and marks the resumed target run once (`meta.resumed_by_run_id`) without hiding it
  from the preflight `_find_resumable_run`.
- **Clean readable final replies**:
  - `reply_style.strip_leading_continuation_preamble(text)` removes only a leading
    sentence that clearly announces continuation/checking progress (Persian or English)
    when real content follows; the stripped sentence is stored in
    `evidence.stripped_continuation_preamble`. Plain answers are untouched.
  - `adapters/cli_agents._join_opencode_text_parts` merges cumulative/delta events for
    the same `part.id` and separates distinct text parts with a blank line. Legacy
    id-less streams keep separate events as separate paragraphs.
- **Karen path alignment**: `_invoke_karen` recognizes the same continuation messages
  before planner fallback, so phrases in `RESUME_RE` that were not in the older
  `resume_words` list (`carry on`, `pick up`, Persian variants, etc.) still use the
  continuation flow and ack; Infinity pause/waiting-input/no-target handling is preserved.

## Files changed

- `backend/studio_backend/store.py`
- `backend/studio_backend/reply_style.py`
- `backend/studio_backend/adapters/cli_agents.py`
- `backend/tests/test_024_continuity.py` (5 new regression tests, incl. chained continue and phrase variants)
- `backend/tests/test_022_regressions.py` (OpenCode text part joining regression)
- `backend/tests/conftest.py` (sets `NEUROFORGE_HOME` for the local v2 test workspace when present)

## Verification (all executed on 2026-12-24)

| Check | Result | Evidence |
| --- | --- | --- |
| Backend full suite (`pytest backend/tests -q`) | **99/99 PASS** (exit 0) | `build/continuation-full-beta.log` |
| Ruff (`backend scripts packaging`) | clean | gate evidence |
| Runtime verify (frozen v2 ERE) | **14/14 PASS** | `docs/evidence/runtime-verification.json` |
| Voice verify | **9/9 PASS** | `docs/evidence/voice-verification.json` |
| Frozen runtime continuation E2E (isolated DB + stub LLM) | **19/19 PASS** | `docs/evidence/dec24-continuation-frozen-beta.json` |
| UI main / v3 / upgrade browser E2E | **68/68, 19/19, 21/21 PASS** | `docs/evidence/ui-verification*.json` |
| Hosted mobile live E2E | **18/18 PASS** | `docs/evidence/mobile-verification.json` |
| Electron browser E2E | **10/10 PASS** | `docs/evidence/electron-browser-verification.json` |
| Installed live app (real profile, read-only) | **18/18 PASS**, live DB hash & stats unchanged | `docs/evidence/dec24-continuation-live-beta.json` |
| NeuroForge impact | ok | `docs/evidence/dec24-continuation-impact-beta.json` |
| NeuroForge Quality Gate (`continuation-fix-beta`) | **PASS** | `docs/evidence/dec24-continuation-gate-beta.json` |

### Frozen E2E what it proves

`build/continuation_e2e_frozen.py` runs the packaged
`runtime-dist/neuroforge-studio-runtime.exe` with a temp data dir, a temp sample
project and a local OpenAI-compatible stub (no live DB, no real provider):

1. First request fails (stub HTTP 400) → run `failed`.
2. User posts «ادامه بده»; the stub blocks the continuation model call. **While the
   model call is still blocked**, the room API already returns exactly one
   `continuation-ack` message from Karen (`sender_name=Karen`, `kind=message`,
   content mentions project state/tests/where it stopped and the previous work title),
   and the final reply is not posted yet.
3. Releasing the model yields the clean final message
   `پروژه اصلاح شد و همهٔ تست‌ها سبز هستند.` with evidence
   `intent=work.resume`, `continuation=true`, `stripped_continuation_preamble`,
   `resume.target_run_id=<failed run>`; ordering is ack → final.
4. The model prompt contains the original request, the continuation prompt block and
   the real `[NeuroForge plan advisory]` block. The continuation run's real NeuroForge
   advisory task result records the engine ran (`plan+analyze`) on the reconstructed
   request (`Original user request: The checkout total in calc.py is wrong...`).

### Live DB note

The live Beta DB was used by the real user between rounds (new agent/chat activity at
18:13–18:21 UTC on 2026-12-24), so the round-1 hash no longer applied at round-2 start.
A fresh baseline was captured at 18:47 UTC (`build/continuation-db-before.json`):
`cf297a30e8e02f150ef28e20f8287cdb777b9f58947ff5d61f76cc0b60f2acab`. After all builds,
installs, live-app verification and test suites it was still exactly
`cf297a30e8e02f150ef28e20f8287cdb777b9f58947ff5d61f76cc0b60f2acab` (3 projects, 78
messages, 13 agents); no live data was modified by this work.

## Artifacts

- Installer: `release/NeuroForge-Studio-Beta-Setup-2.0.0-beta.1.exe`
  (158,858,854 bytes, SHA-256 `c4ed7a82d4bc556691086d38bef7aa6a42ffd7c0a10bc75bdbd18a3269281f12`)
- Frozen runtime: 57,124,221 bytes, SHA-256 `036769fd1437f469a7b9b41cf3a744d7b3d46beff81a20584724ae03e202523e`
- Installed at `F:\Users\10\AppData\Local\Programs\NeuroForge Studio Beta`
  (installed runtime SHA-256 matches the built runtime exactly).
- Frontend/mobile assets unchanged in this round (backend-only fix); hosted mobile PWA
  needs no re-upload.
