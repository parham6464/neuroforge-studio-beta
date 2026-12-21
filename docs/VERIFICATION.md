# Verification evidence — NeuroForge Studio 0.2.3

Date: 2026-12-22 (final pipeline finished 2026-12-21T21:35:06Z)
Environment: Windows 10.0.19045 x64, Node 22.11.0, Python 3.13.3, Electron 38.8.6,
bundled NeuroForge 0.4.1 from `D:\neuroforge` (`ac33821f0486e27b00b3be1db93e8244b3ed2a57`),
OpenCode CLI v2.6.6. All commands were run from `D:\NeuroForge-Studio`; evidence is in
`docs/evidence/`, screenshots in `docs/screenshots/`, full logs in `build/` (gitignored).

## What changed in 0.2.3

- **OpenCode CLI models can now be used as the hidden Agent Consultant** for any
  agent, including Karen. The consultant picker lists `OpenCode CLI` beside HTTP
  providers; selecting it exposes the discovered OpenCode models, including
  `opencode-go/muse-ember-1.1` (Muse Ember 1.1).
- **Isolated, tool-less consultant runs**: each OpenCode consultant call uses a
  dedicated archived session (`--agent consultant-lite --archived`, no `--auto`,
  no session reuse, no attachments) in an empty config directory and neutral cwd
  under the runtime temp root, with `OPENCODE_DISABLE_PROJECT_CONFIG=1`,
  `OPENCODE_DISABLE_CLAUDE_CODE=1` and inline `OPENCODE_CONFIG_CONTENT` that
  defines `consultant-lite` and hard-denies `tool.use`, `mcp.use`, `skill.use`
  and `plugin.use`. Global/project `AGENTS.md`, MCP servers, plugins and skills
  are therefore not loaded; OpenCode's auth data dir still supplies the model.
- **Real usage captured**: OpenCode `step_finish` events provide input tokens,
  output + reasoning tokens, cache reads and cost; these are written to
  `provider_usage` with `source="consultant"` and to the audit log with
  `transport="opencode-cli"`. Guidance is still injected only into the main
  prompt and never appears in chat or artifact evidence. Failures fail open.
- **Other external CLIs stay rejected** as silent consultants (only HTTP
  providers and OpenCode are accepted). HTTP consultant behavior and the
  64–600 reply cap remain unchanged.
- Version bumped to `0.2.3` (backend, frontend, mobile PWA, frozen runtime,
  installer). The bundled NeuroForge engine remains unchanged at `0.4.1`.
- Pre-update live DB backup: `D:\NeuroForge-Studio\build\live-backup-0.2.2\studio.db`.

## Summary

| Check | Fresh result | Evidence |
|---|---|---|
| Backend pytest (`verify.ps1`: `pytest backend/tests -q`) | **PASS — 54/54 tests**, exit 0, 499.2 s, 1 Starlette deprecation warning (54 collected confirmed separately). Includes 5 new tests in `test_023_opencode_consultant.py` and the updated consultant checks in `test_022_regressions.py`. | `docs/evidence/backend-tests.txt`, `build/verify-backend-tests.log` |
| Python lint (`ruff check backend scripts packaging`) | **PASS — All checks passed!** | `docs/evidence/ruff.txt` |
| Frontend + mobile PWA build | **PASS** — `tsc --noEmit` + Vite: 1,617 modules; `index-CS_jwdFk.js` 542.18 kB, `index-Cytqn8pn.css` 123.51 kB. Mobile PWA: 5 modules; `app.js` 377.46 kB, `app.css` 11.54 kB; copied into `dist/mobile` before installer packaging. | `build/verify-frontend-build.log` |
| Frozen runtime verification (`verify_runtime.py`) | **PASS — 11/11 checks** — frozen version `0.2.3`, Persian `cli plan` JSON, 14-tool MCP stdio + real `analyze`, serve health, bundled engine 0.4.1, MCP command args, static UI/PWA, Vosk + Edge loaded. Runtime exe: 58,244,253 bytes, SHA-256 `fa8f834a576ce5de022e41d60954c5e18cbf21570187a04c629b8fb4411e268e`. | `docs/evidence/runtime-verification.json` |
| Live voice loop (`verify_voice.py`) | **PASS — 9/9 checks** — Edge TTS → 16 kHz WAV → Vosk HTTP + live WebSocket streaming, Persian/English, concise spoken gist and emotion prosody headers. | `docs/evidence/voice-verification.json` |
| Real Chromium UI E2E (`ui_verify.py`) | **PASS — 65/65 checks**, 0 console/page errors, 19 screenshots. New checks: `agent_consultant_offers_opencode_cli` = true and `agent_consultant_lists_muse_ember_1_1` = true; the consultant screenshot shows OpenCode CLI + `opencode-go/muse-ember-1.1` selected. | `docs/evidence/ui-verification.json`, `docs/screenshots/v2-19-agent-consultant.png` |
| Live encrypted mobile relay E2E (`verify_mobile.py`) | **PASS — 13/13 checks** — relay connected, QR pairing, PWA live, only Karen visible, remote command + reply, stale answered question never shown on phone / no already-answered error, persistent login, pairing gate, revocation. | `docs/evidence/mobile-verification.json` |
| Real Electron embedded browser (`verify_electron_browser.py`) | **PASS — 10/10 checks** — clean toolbar, link navigation, Back/Forward, fullscreen viewport paint to bottom (304 vs dark bug 60), PNG capture, isolated profile. | `docs/evidence/electron-browser-verification.json` |
| **Real frozen-runtime OpenCode consultant E2E** (`build/consultant_e2e_frozen.py`, isolated DB copy) | **PASS — 10/10 checks** — installed F runtime 0.2.3 served a temp copy of the live DB; Karen's consultant was set to `prov-opencode` / `opencode-go/muse-ember-1.1`; after a user message she produced a real main reply via OpenCode `opencode-go/deepseek-v4.1-flash`. Evidence: consultant `used: true`, `transport: "opencode-cli"`, latency 7,866 ms, usage `839` prompt / `738` completion tokens; `provider_usage` row with `source="consultant"` and audit `transport="opencode-cli"` present; hidden guidance absent from reply and artifact. Full turn 30.9 s. | `docs/evidence/opencode-consultant-e2e.json` |
| Installer artifact | `release/NeuroForge-Studio-Setup-0.2.3.exe` — **159,931,324 bytes**, SHA-256 `a505f568f0db240bf0692eb20aca81e35b2c6dbfc47c6d9483764eb1457f0946`. Unsigned. | `release/SHA256SUMS.txt`, `docs/evidence/installer.json` |
| Silent install + installed `--smoke` | **PASS** — verify.ps1 installed silently to `D:\NeuroForge-Studio\build\installed-test` (exit 0), smoke exit 0, `ok: true`, bundled runtime, `studio_version: 0.2.3`, 67.8 s. The final live install was then applied to F: with the same installer. | `docs/evidence/installed-smoke.json`, `docs/evidence/verify-summary.json` |
| NeuroForge Quality Gate (`neuroforge verify`, real browser URL) | **PASS** — 19/19 regression tests passed (files `test_022_regressions.py` + `test_023_opencode_consultant.py`), ruff passed, real browser audit passed across 5 viewports with no console/page errors, failed requests or horizontal overflow; 47 findings, 0 high/critical/blocking. | `docs/evidence/neuroforge-quality-gate.json` |
| Live installed app (`live_verify_023.py`) | **PASS** — installed at `F:\Users\10\AppData\Local\Programs\NeuroForge Studio`, registry `DisplayVersion 0.2.3`, DisplayIcon on F:, installed runtime SHA-256 matches final build, health `ok` (`version: 0.2.3`, `neuroforge_version: 0.4.1`), only Karen visible, `trading-bot` project preserved, `Direct: Karen` 36 visible messages, legacy raw message sanitized, mobile relay connected (`error: ""`) with existing pairing, Karen consultant enabled with `prov-opencode` / `opencode-go/muse-ember-1.1`, runtime temp under F, C: temp `_MEI*` count 0. | `docs/evidence/live-install-verification.json`, `docs/evidence/installer.json` |
| One-command pipeline (`scripts/verify.ps1`) | **RESULT: PASS**, failed `[]`, finished 2026-12-21T21:35:06Z. Steps: backend_tests 499.2 s, python_lint 0.2 s, frontend_build 26 s, runtime_verify 32.5 s, voice_live_verify 22.6 s, ui_browser_verify 58 s, mobile_live_verify 46.6 s, electron_browser_verify 19.2 s, installer_artifact, installer_silent_install_and_smoke 67.8 s. | `docs/evidence/verify-summary.json`, `build/verify-all-v023.log` |

One-command rerun:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\verify.ps1
```

Set `TEMP`/`TMP` off C: (`D:\NeuroForge-Studio\build\runtime-tmp`) before running
verification, and build the installer before running `verify.ps1` because it
checks `release\NeuroForge-Studio-Setup-0.2.3.exe`. The 0.2.3 installer was
built from the final frontend/mobile/PWA and runtime outputs; the verify
pipeline rebuilt frontend assets identically afterwards.

## OpenCode consultant: design checks covered by tests

- `test_opencode_consultant_invocation_is_read_only_archived_and_has_no_auto`
  asserts the exact command: `--agent consultant-lite --archived --model
  opencode-go/muse-ember-1.1 {prompt}`, with no `--auto`, no `--session`; normal
  agent runs keep `--auto`.
- `test_opencode_stream_usage_and_cost_are_extracted` covers `step_finish`
  input/output/reasoning tokens, cache read/write and cost extraction.
- `test_consultant_review_reports_opencode_text_usage_and_cost` and
  `test_consultant_review_fails_cleanly_when_opencode_returns_no_text` cover the
  adapter wrapper, env overrides (`OPENCODE_CONFIG_DIR`,
  `OPENCODE_CONFIG_CONTENT`, `OPENCODE_DISABLE_PROJECT_CONFIG=1`,
  `OPENCODE_DISABLE_CLAUDE_CODE=1`), neutral `cwd`, failure fallback.
- `test_karen_accepts_opencode_consultant_muse_ember_and_keeps_guidance_hidden`
  drives the real store dispatch path for Karen with mocked CLI output:
  validation accepts OpenCode and still rejects `claude-code`; consultant runs
  once with `consultant-lite`, guidance is injected into the main prompt, reply
  contains only the main answer, artifact/evidence has no guidance text, usage
  is written with `source="consultant"` (1200 input / 100 completion incl. 80
  reasoning / 300 cached) and Karen keeps `super_agent` and her brain binding.
- `test_022_regressions.py` still covers HTTP consultant behavior, disabled
  state, provider deletion protection, mock-server guidance injection and
  failure fail-open. Existing UI E2E asserts the create/edit consultant box,
  OpenCode selection and Muse Ember model option.

## Live E2E detail (frozen installed runtime)

`build/consultant_e2e_frozen.py` started the **installed** F: runtime on port
8937 against an isolated copy of the pre-update database
(`build/live-backup-0.2.2/studio.db`) with `STUDIO_REMOTE_DISABLE=1`, created a
small temp project + room containing Karen, PATCHed her consultant to
`{"enabled": true, "provider_id": "prov-opencode", "model":
"opencode-go/muse-ember-1.1"}` and posted a neutral Persian architecture
question. Results (saved in `docs/evidence/opencode-consultant-e2e.json`):

- health `ok`, version `0.2.3`, NeuroForge `0.4.1`;
- 250 OpenCode models discovered, including `opencode-go/muse-ember-1.1`;
- Karen config saved with `max_tokens: 220`, `timeout_seconds: 60`,
  `context_chars: 3500`; `super_agent: true`, brain remains
  `prov-opencode` / `opencode-go/deepseek-v4.1-flash`;
- main reply received in 30.9 s from the OpenCode brain; the hidden consultant
  evidence shows `used: true`, `transport: "opencode-cli"`, `latency_ms: 7866`,
  `guidance_chars: 310`, usage `{prompt_tokens: 839, completion_tokens: 738}`;
- no `Silent consultant guidance` marker in reply text or artifact; the
  database has a `provider_usage` row (`source="consultant"`, model
  `opencode-go/muse-ember-1.1`, 839 input / 738 output tokens) and an
  `agent_consultant` audit row with `transport="opencode-cli"`.

Two direct real-model probes were also run during development before the E2E:
a three-line review returned cleanly in 10.4 s with `{prompt_tokens: 451,
completion_tokens: 490}` and no tool calls; an earlier probe without isolation
was used to discover and fix the AGENTS.md/tool hijack root cause (it called
`neuroforge_plan`; the isolated `consultant-lite` config now prevents that).

## Live installation and drive hygiene

- Live install is on **F:** at
  `F:\Users\10\AppData\Local\Programs\NeuroForge Studio`; registry
  `DisplayVersion = 0.2.3`, `DisplayIcon` points to F:. The installer was run
  with `/S /D=F:\Users\10\AppData\Local\Programs\NeuroForge Studio` after the
  verify pipeline's separate `build\installed-test` smoke install.
- Existing data in `C:\Users\10\AppData\Roaming\neuroforge-studio\data` was
  preserved. Project `trading-bot` (`E:\neuroForge-[projects]\trading-bot`)
  remains; `Direct: Karen` has 36 visible messages and `startup` has 4 visible
  messages; internal NeuroForge agents stay hidden.
- The legacy raw OpenCode message `msg_43ec592a6833` is still raw in SQLite for
  forensics, but the API returns the sanitized retry notice; the live check
  confirms `starts_with_raw_json: false` and `contains_retry_notice: true`.
- Mobile relay is `connected: true`, `error: ""`, existing pairing
  `pair_2ec8af00b2a16ce31d2a` and PWA URL unchanged. Hosted PWA was already
  updated in 0.2.2; 0.2.3 changed no mobile PWA source.
- Runtime temp root is
  `F:\Users\10\AppData\Local\Programs\NeuroForge Studio\runtime-tmp` (live
  entries: `opencode`, `_MEI000019a42`, `.bun-...dll`); all test/QA temp data
  ran under `D:\NeuroForge-Studio\build\...` and was cleaned afterwards. C:
  temp `_MEI*` count is **0**; C: free space was ~6.29 GB at the end of this
  session. No installer or runtime payload was installed on C:.
- The installed app was relaunched from F: after the live install and is left
  running 0.2.3. Karen's live consultant config is enabled
  (`prov-opencode` / `opencode-go/muse-ember-1.1`, 220 tokens, 60 s timeout,
  3500 context chars).

## Not executed / limitations

- **Other paid providers / hosts**: Z.AI, GLM Coding Plan, Custom provider and
  other HTTP consultants were verified with local mock servers and public
  endpoint reachability only (no paid API key was supplied). Their behavior is
  unchanged in 0.2.3.
- **OpenCode consultant token cap**: `max_tokens` (64–600, default 220) is a
  hard request cap for HTTP providers. For OpenCode CLI the prompt asks for
  2–4 short lines and the returned guidance is truncated to `max_tokens * 6`
  characters, but OpenCode's CLI has no `max_tokens` flag; the model can spend
  reasoning tokens (738 completion incl. reasoning in the E2E run, 490 in the
  probe). Real usage is recorded rather than estimated. OpenCode CLI `cost` was
  `0` in both runs (plan/subscription accounting was not independently checked).
- **Other external CLIs as consultant**: Claude Code and Codex remain
  intentionally rejected for silent checks. OpenCode consultant isolation
  requires the selected model to be available via OpenCode's own auth/models
  catalog; models defined only in the user's `opencode.jsonc` are not loaded in
  the isolated consultant config and fail open.
- **Older 0.2.2 limits still apply**: physical microphone/room-noise VAD,
  physical phone camera/share sheet, Firebase closed-app push, public-site
  browser navigation/OAuth, offline PWA caching (hosting CSP `worker-src
  'none'`), social/cPanel/SSH real accounts, non-Windows platforms, idle CPU
  and installer code signing were not re-tested in 0.2.3. Installer is unsigned.
