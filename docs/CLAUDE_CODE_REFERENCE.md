# Ideas studied from `tanbiralam/claude-code`

Reference inspected locally (shallow clone, commit `6f6f12b37f529488b10e53928dd5508bb93535c7`, then removed; not bundled or committed): https://github.com/tanbiralam/claude-code

That repository is a public mirror of a leaked source snapshot with some stubbed modules (`src/query/transitions.ts` is a stub, for example). It was used only as a design reference. No source code was copied into NeuroForge Studio; the implementation below is original Python/TypeScript written for this project.

| Reference pattern | What we adopted independently | Where it lives in Studio |
|---|---|---|
| `src/services/api/withRetry.ts` — bounded retries, backoff, explicit non-retryable failures and error-type handling | Existing bounded retry layer kept, extended with a higher-level **automatic continuation loop** for long OpenCode CLI work. It resumes the same saved session, shows progress in the running task, respects cancel and a total time budget, and never prints raw connection/exception names to the user. | `backend/studio_backend/store.py` (`_invoke_agent`), `backend/studio_backend/retry.py`, `adapters/cli_agents.py` |
| `src/utils/conversationRecovery.ts` — normalize and recover saved conversation state before resuming, discard unusable partial entries | CLI session id is now persisted even when an attempt times out or fails before a final answer; continuation reuses that session. Reference text is cleaned of NUL/control bytes before context injection, and failed direct shortcuts fall back to the full agent flow. | `store.py` (`_invoke_agent`, `_invoke_karen`, `reference_context`), `references.py`, `adapters/base.py` |
| `src/constants/outputStyles.ts` — explicit, layered output styles that tell the model how to explain work to the user | Added clearer reply-style contracts for normal and session prompts: one-line takeaway, short Markdown sections/bullets, plain-language explanations, no raw logs/JSON/exception names, try alternatives before stopping. | `backend/studio_backend/reply_style.py`, `store.py` (`_build_room_context`) |
| `src/utils/systemTheme.ts` + `src/components/design-system/ThemeProvider.tsx` — resolve and apply a theme consistently | Added semantic theme tokens with **dark as the default**, a persisted light/dark switch, dark Electron window background and `color-scheme`, plus a readable dark chat surface with larger/bolder message typography. | `desktop/frontend/src/theme.css`, `main.tsx`, `App.tsx`, `App`/`main.js`, `index.html` |
| Existing context compaction services (`src/services/compact/*`) | Studio already had `context_optimizer` history compaction/prefix-friendly context; its prompts now receive NUL-free context and continue automatically instead of asking the user to retype "continue". | `backend/studio_backend/context_optimizer.py`, `store.py` |

## Deliberate differences

- Studio keeps its own multi-agent room, Goal Mode, Operations, voice, mobile relay, connectors and reference library; it does not try to clone Claude Code's terminal UI, tool names or leaked private packages.
- We do not copy proprietary leaked source or ship the reference clone. The saved clone under `build/ref-claude-code` was deleted after study; only this design note remains.
- Provider-side model behaviour still depends on the selected OpenCode model; the harness now protects long-running work from Studio's own premature timeouts, retries and presentation bugs.
