# Autonomy, readable dark UI and attachments — 2026-12-23

Applied to both **NeuroForge Studio Beta 2.0.0-beta.1** (`D:\NeuroForge-Studio-Beta`) and **NeuroForge Studio 0.3.1** (`D:\NeuroForge-Studio`).

## Reported problems (Beta)

1. Chat stopped fast with raw errors or asked the user to type «ادامه بده»; leaving a long task for two minutes was not reliable. A profile-optimization request returned «فایل ۳/۱۳ پیدا نشد» immediately, then «Agent dispatch failed: ValueError: embedded null character» after «ادامه بده».
2. In Goal Mode, clicking Resume on attempt 3 turned the whole app window white while work continued in the background.
3. The app was light-only and hard to read; chat text was too small/light and Karen's answers were not as readable as OpenCode.
4. Attached files could not be opened or downloaded from chat.
5. Requested using useful ideas from `https://github.com/tanbiralam/claude-code`.

## Root causes found

| Symptom | Root cause |
|---|---|
| `embedded null character` | 10 legacy `reference_chunks` rows from the «Price is Everything» PDF contain `\x00` bytes. Reference context injected them into the OpenCode prompt, and Windows process arguments cannot contain NUL. The exception escaped as a raw `Agent dispatch failed` message. |
| «فایل ۳/۱۳ پیدا نشد» quick stop | The deterministic Karen planner matched substrings: «پرو**فایل**» matched `فایل` and «بی**نشون**» matched `نشون`; `_extract_path` also accepted the ratio `۳/۱۳` as a path. A failed shortcut then ended the run instead of falling through to the agent. |
| Chat stops after 20 minutes / idle and asks for «ادامه بده» | The earlier timeout fix only passed the long budget for Goal Mode attempts. Normal chat OpenCode calls still used the 20-minute cap and 5-minute idle timeout, and a failed attempt was not automatically continued with the saved session. |
| White screen on Goal Resume | `POST /goal/resume` returns the goal object directly, whose own `goal` field is the goal text. `GoalModal.action()` used `result.goal ?? result` and set the React goal state to that string, so reading `goal.attempts.length` crashed the whole render tree (no error boundary). |
| Attachments not opening/downloading | Attachment links used `target="_blank"`; in Electron the window-open handler kicks HTTP URLs out to the external browser instead of opening a file in the workspace. There was no in-app preview or explicit download action. |
| Light-only unreadable UI | Tokens and hundreds of component rules were hardcoded for light backgrounds; chat `.md` text was 13px and regular weight. |

## What changed

### Reliability / autonomy
- **NUL/control cleaning at three layers:** `references.clean_text` for text extraction/chunking/retrieval, `_build_room_context` for prompt text, and `run_configured_command` for every process argument and env value (Windows-safe). Legacy chunks are cleaned on read; no user data was rewritten.
- **Friendly exception boundary:** unexpected dispatch errors become a plain-language message for the user while the raw cause stays in evidence/audit.
- **Smarter planner:** word-boundary matching for Persian/English file/read words, ratio rejection in path extraction, and **automatic fallback to the full agent** when a safe shortcut fails. Security violations (for example `../escape.txt`) remain blocked and do not fall back.
- **Automatic continuation for long chat tasks:** OpenCode chat turns now receive a 6-hour active budget (`STUDIO_CHAT_MAX_RUNTIME_SECONDS`, default 21600) and 30-minute idle window (`STUDIO_CHAT_IDLE_TIMEOUT_SECONDS`, default 1800). On timeout/interruption/empty final text the same saved OpenCode session is continued automatically (up to `STUDIO_CHAT_AUTO_CONTINUATIONS`, default 4, sharing the 6-hour budget), with visible live progress. CLI session ids are now saved even when an attempt fails so continuation resumes the real session. Raw errors are not shown.
- **Goal Mode resume bug:** `GoalModal` now distinguishes wrapper vs direct goal objects (`unwrapGoal`), normalizes missing `attempts`, and guards every access. Added a top-level `ErrorBoundary` with a recoverable Persian message/reload action so one panel cannot blank the whole window again.

### Readability / theme
- **Dark theme is the default** across the whole app, modals, chat, pages and Operations; a persisted light/dark toggle is in the sidebar. Electron window background and `color-scheme` are dark to avoid white flashes.
- **Chat typography:** Markdown answer text raised to 15.5px / line-height 1.9 / weight 500 with heavier bold/headings; user and agent bubbles have high-contrast dark surfaces.
- **Answer style prompt:** Karen/agents are told to write like a clear senior engineer in Persian: one-line takeaway, short sections/bullets with bold labels, plain explanations, try alternatives before stopping, never dump raw logs/JSON/exceptions, continue automatically instead of asking the user to say continue.

### Attachments
- `Attachments.tsx` now opens an **in-app preview** for text/code/markdown, images, PDF, audio and video, and provides a real blob **download** button. Filenames with Persian characters are preserved. CSP allows `blob:` for frames/images, and Electron maps downloads to the Downloads folder with collision-safe names.
- Checked in Chromium and installed Electron: opening the attached Persian Markdown report in-app, downloading it with the expected suggested filename and exact content, and closing the preview.

### Inspired by `tanbiralam/claude-code`
- See `docs/CLAUDE_CODE_REFERENCE.md`: bounded retry/backoff & non-retryable classification → automatic continuation/session-resume loop; conversation recovery/normalization → session persistence and NUL-safe context; output styles → readable reply-style contract; system theme resolution → semantic dark/light theme tokens. No reference code was copied or shipped; the study clone (commit `6f6f12b`) was removed.

## Files changed (both repos, with edition-specific branding)

- `backend/studio_backend/references.py`, `adapters/base.py`, `adapters/cli_agents.py`, `store.py`, `karen.py`, `reply_style.py`
- `backend/tests/test_026_resilience.py`, `test_025_modes.py`
- `desktop/frontend/src/theme.css` (new), `main.tsx`, `App.tsx`, `components/ErrorBoundary.tsx` (new), `components/Attachments.tsx`, `components/GoalModal.tsx`, `lib/api.ts`, `index.html`
- `desktop/electron/main.js`
- `scripts/ui_verify_v3.py` (increase Goal Mode wait to 120s because each attempt runs the real NeuroForge plan+analyze advisory fresh; the old 45s test timeout was below normal latency on the loaded CI machine)
- docs/evidence and refreshed UI screenshots (dark theme)

## Verification

| Check | Beta | Stable |
|---|---|---|
| Backend full pytest | **86/86 PASS** (exit 0; includes 6 new resilience tests) | **86/86 PASS** (exit 0; same suite) |
| Backend targeted regression tests | **32/32 PASS** + later **8/8 PASS** targeted checks | **32/32 PASS** + later **8/8 PASS** targeted checks |
| Ruff (backend, scripts, packaging) | **PASS** | **PASS** |
| Frozen runtime (`scripts/verify_runtime.py`) | **11/11 PASS** | **11/11 PASS** |
| Main browser E2E (`scripts/ui_verify.py`) | **68/68 PASS**, 0 errors | **68/68 PASS**, 0 errors |
| Goal Mode / v3 browser E2E (`scripts/ui_verify_v3.py`) | **19/19 PASS**, 0 errors | **19/19 PASS**, 0 errors |
| Focused new UI suite (`build/verify_new_ui.py`) | **10/10 PASS**, 0 console/page errors | **10/10 PASS**, 0 console/page errors |
| Installed `--smoke` | **PASS** (bundled runtime, 2.0.0-beta.1 / 2.0.0-beta.1) | **PASS** (bundled runtime, 0.3.1 / 0.4.1) |
| Installed live app (health, doctor, dark rendered UI, hashes, DB preservation) | **18/18 PASS** | **18/18 PASS** |
| Live DB hash before/after install + launch | unchanged `e328c7b0ff60a7142039954fdb5d8ae7c5bb2ef97a3c5d14ca1eb37d10f3fa68` | unchanged `539f056cce0979c0a6157ae899be1289a657c5f1af473ca98151b86449b1c137` |

### Current installers

- Beta: `release/NeuroForge-Studio-Beta-Setup-2.0.0-beta.1.exe` — **158,332,465 bytes**, SHA-256 `4c0c08da7583d02c5d90125b7d2bd54d1ef42e996017bca7f5d9707f8eab034d`
- Stable: `release/NeuroForge-Studio-Setup-0.3.1.exe` — **160,121,840 bytes**, SHA-256 `6f90e8ca6d0f6a9db5aa94c6d4de365eb644c238a349e9dd90079e60c7f0922c`
- Both installers are unsigned (no code-signing certificate configured), so SmartScreen may warn.
- Installed runtime hashes match the final builds: Beta `bb084a44…` (56,615,541 bytes), stable `58dd4b17…` (58,414,072 bytes).

## Limits / not verified here

- A literal multi-hour live OpenCode session was not run; the 6-hour budget, 30-minute idle window, 4 automatic continuations and session reuse are covered by deterministic backend tests. End-to-end UI Goal Mode runs used the frozen runtime with a mock/fake OpenCode stream in isolated temp data.
- Voice live loop, live mobile relay and Electron embedded-browser checks were last run on 2026-12-22 against unchanged features; they were not rerun after this theme/attachment change.
- Provider-side model behavior still depends on the selected model; no proprietary code from the studied leaked mirror was copied.
- Public OAuth, paid provider accounts, physical microphone/room noise, phone OS share sheets and non-Windows platforms remain outside this verification.
