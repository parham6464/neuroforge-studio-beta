# Goal Mode timeout fix — 2026-12-22

## Incident

A Goal Mode run on the `trading-bot` project used the OpenCode CLI with a 21,600-second (6-hour) cycle budget. Studio stopped all three attempts:

- Attempt 1: 1,206.3 s
- Attempt 2: 1,202.3 s
- Attempt 3: 363.5 s

Each attempt was labeled `error` with "OpenCode could not complete the request. OpenCode returned no final text answer." and the goal was blocked after three consecutive attempts.

Read-only inspection of the local OpenCode session database showed the opposite of a dead provider: attempts 1 and 2 were actively running tool calls for the full 20 minutes, and attempt 3 was silently running a 6–9 minute Python backtest command when Studio killed it after 5 minutes. Studio's own Goal Mode prompt had told the agent it had 21,600 seconds for the run.

## Root causes

1. `cli_agents.respond` capped every streaming OpenCode attempt at `max(idle_timeout * 4, 1200)` seconds. Goal Mode never passed its `max_runtime_seconds`, so every attempt was killed at 20 minutes.
2. The streaming idle timeout reused `timeout_seconds` (300 s default). A shell tool or model step that produced no JSON line for 5 minutes was killed as if OpenCode had crashed.
3. When a killed stream had no final text event, `respond` discarded the real process error (`Command timed out after …`) and replaced it with the generic "no final text answer" message.
4. Goal Mode counted budget or idle timeouts as provider errors. A time-guard exhaustion during an attempt could therefore block the goal instead of pausing normally, and resuming a time-limit pause did not reset the active period counter.

## Fix

- Goal Mode passes the remaining cycle budget (`max_runtime_seconds - elapsed`) to each OpenCode attempt.
- `cli_agents.respond` accepts explicit `max_runtime_seconds` and `idle_timeout_seconds` budgets, clamps idle time to the overall budget, and still honors existing provider defaults for normal chat.
- Goal Mode uses a 30-minute idle window by default (override with `goal_idle_timeout_seconds` or `idle_timeout_seconds`) so long backtests and slow reasoning are not killed after 5 minutes.
- Timeout/error text now preserves the real cause (`Command timed out after Ns` / `Command timed out after Ns without output`), and evidence records `timed_out`, `error`, and `stream_events`.
- A timeout at the cycle boundary is recorded as attempt status `time_limit` and pauses with the normal time guard instead of being blocked as a provider error. Repeated genuine stalls still stop after three attempts with the real cause shown.
- Resuming with a new cycle budget resets the active period counter so the next attempt actually runs and continues from the saved OpenCode session.
- The Goal modal labels `time_limit` attempts distinctly.
- Stable Studio also received the batched Operations runs/goals loading fix so the Ops pane reliably shows the goal status instead of a stale idle state.

## Verification

Run on 2026-12-22 after the fix:

| Check | Beta | Stable |
|---|---|---|
| New Goal Mode / OpenCode regression tests (`test_024_continuity.py`, `test_025_modes.py`) | 26/26 PASS | 26/26 PASS |
| Full backend pytest suite | 80/80 PASS | 62/62 core files PASS (see `docs/evidence/goal-timeout-fix.json`) |
| Ruff lint | PASS | PASS |
| Frozen runtime verification | 11/11 PASS | 11/11 PASS |
| Goal Mode / Cron / References / Enhancer browser E2E | 19/19 PASS | 19/19 PASS |
| Main browser E2E | 68/68 PASS (earlier build) | 68/68 PASS (after fix) |
| Frontend + mobile PWA production build | PASS | PASS |
| Silent install + installed `--smoke` | PASS | PASS |
| Live installed app health / doctor | `ok`, 14 MCP tools | smoke PASS, runtime hash matches |

The first two app builds from this fix were rebuilt after the final stable Operations edit; the installed runtime executables match their repositories' `runtime-dist` builds. Stable's `studio.db` SHA-256 stayed `539f056cce0979c0a6157ae899be1289a657c5f1af473ca98151b86449b1c137` throughout. Beta's existing `studio.db` (including the blocked `trading-bot` goal) also stayed unchanged.

## Notes

- The blocked `trading-bot` goal was not modified or auto-resumed. Use Resume in the Goal modal (or resume via API) to continue from its saved OpenCode session with the fixed budget.
- A literal multi-hour live OpenCode run was not left running during verification; regression tests reproduce the 20-minute cap, idle timeout, time-guard pause, and resume behavior with controlled attempts, and the earlier incident was traced against the real session database.
- See `docs/evidence/goal-timeout-fix.json` for the machine-readable record.
