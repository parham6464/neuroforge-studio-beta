# Verification evidence — NeuroForge Studio 0.2.2

Date: 2026-12-22 (final pipeline finished 2026-12-21T20:48:53Z)
Environment: Windows 10.0.19045 x64, Node 22.11.0, Python 3.13.3, Electron 38.8.6,
bundled NeuroForge 0.4.1 from `D:\neuroforge` (`ac33821f0486e27b00b3be1db93e8244b3ed2a57`),
OpenCode CLI v2.6.6. All commands were run from `D:\NeuroForge-Studio`; evidence is in
`docs/evidence/`, screenshots in `docs/screenshots/`, full logs in `build/` (gitignored).

## Summary

| Check | Fresh result | Evidence |
|---|---|---|
| Backend pytest (`verify.ps1`: `pytest backend/tests -q`) | **PASS — 49/49 tests**, exit 0, 416.7 s. A separate full `-o addopts=` run printed `49 passed, 1 warning in 650.56s (0:10:50)` (includes 14 new 0.2.2 regression tests). | `docs/evidence/backend-tests.txt`, `build/verify-backend-tests.log` |
| Python lint (`ruff check backend scripts packaging`) | **PASS — All checks passed!** | `docs/evidence/ruff.txt` |
| Frontend + mobile PWA build | **PASS** — `tsc --noEmit` + Vite: 1,617 modules; `index-de_8pjEw.js` 542.05 kB, `index-Cytqn8pn.css` 123.51 kB. Mobile PWA: 5 modules, `app.js` 377.46 kB, `app.css` 11.54 kB; 7 files, 402,115 bytes. | `build/verify-frontend-build.log` |
| Hosted mobile PWA | **UPDATED (user confirmed)** — 7 files, 402,115 bytes, updated 2026-12-21T20:32:37Z, expires 2027-01-20T20:32:37Z at the same URL `https://neuroforge-mobile-encrypted-companion-for-studio-r6qcwzwwdu.openbot.site`. | `openbot.replace_site` result; `docs/evidence/mobile-verification.json` |
| PyInstaller frozen runtime | **PASS** — 58,238,646 bytes, frozen version `0.2.2`, engine identity `AI-First, NeuroForge-Assisted / COGNITIVE_SOVEREIGNTY`, SHA-256 `ea79ad1a0f9484fd445b53c79a3602e715e050953fd6e1af35df8cf1c7bffce4`. | `build/runtime-build-v022.log`, `docs/evidence/runtime-verification.json` |
| Frozen runtime verification (`verify_runtime.py`) | **PASS — 11/11 checks** — version 0.2.2, Persian `cli plan` JSON with no `charmap` error, 14-tool MCP stdio and real `analyze` call, serve health, bundled mode, MCP command args, static UI/PWA, Vosk + Edge loaded. | `docs/evidence/runtime-verification.json` |
| Live voice loop (`verify_voice.py`: Edge TTS → 16 kHz WAV → Vosk HTTP + live WebSocket `/api/voice/stream`) | **PASS — 9/9 checks** — Persian/English TTS audio, batch STT, streaming STT (both languages), concise backend spoken-gist header, expressive emotion prosody header. | `docs/evidence/voice-verification.json` |
| Real Chromium UI E2E (`ui_verify.py`, frozen runtime + production build) | **PASS — 63/63 checks**, 0 console/page errors, 19 screenshots. | `docs/evidence/ui-verification.json`, `docs/screenshots/` |
| Live encrypted mobile relay E2E (`verify_mobile.py`, hosted PWA + real EMQX relay + frozen runtime) | **PASS — 13/13 checks** — relay connected, QR pairing, PWA live, only Karen visible, remote command to Karen and reply, **stale answered desktop question never reappears as a phone card / no “already answered” error**, persistent login after reload, second clean browser blocked by pairing gate, revocation pushed to phone. | `docs/evidence/mobile-verification.json`, `docs/screenshots/mobile-pwa-*.png` |
| Real Electron embedded browser (`verify_electron_browser.py`, win-unpacked) | **PASS — 10/10 checks**, runtime 0.2.2, real webview fixture load, clean toolbar (no metadata/quick-link clutter), link navigation, **Back/Forward work**, **fullscreen viewport fills and paints to bottom** (bottom pixel brightness 304 vs dark bug value 60), real PNG capture via IPC (saved PNG 366,140 bytes; fullscreen host screenshot 386,616 bytes), isolated test profile. | `docs/evidence/electron-browser-verification.json`, `docs/screenshots/v2-16-electron-browser.png` |
| Real OpenCode CLI probe (`cli_agents.respond`, OpenCode v2.6.6) | **PASS** — real `opencode --standalone run --format json --auto` executed a shell command and returned clean text `AUTO_OK\nDONE`; `starts_with_json: false`, session id captured, 12.1 s. | `docs/evidence/opencode-live-fix.json` |
| Installer artifact | `release/NeuroForge-Studio-Setup-0.2.2.exe` — **159,925,598 bytes**, SHA-256 `fc9eb45c63a728d64c5a5bb8b6f59e1a21076ba1103e48169824d121ddb02f1d`. Unsigned. | `release/SHA256SUMS.txt`, `docs/evidence/installer.json` |
| Silent install + installed `--smoke` | **PASS** — installer exit 0 to `build\installed-test`; smoke exit 0; `ok: true`; bundled runtime; version 0.2.2; isolated smoke profile under `D:\...\build\runtime-tmp`; 54.4 s. | `docs/evidence/installed-smoke.json`, `docs/evidence/verify-summary.json` |
| NeuroForge Quality Gate (`neuroforge verify` with regression tests + real browser URL) | **PASS** — 14/14 tests passed; ruff passed; static/security scan passed (38 medium/low findings, none critical/high/blocking); real browser audit passed across 5 viewports with no console/page errors, failed requests or horizontal overflow. | `docs/evidence/neuroforge-quality-gate.json` |
| Live installed app migration | **PASS** — installed 0.2.2 at `F:\Users\10\AppData\Local\Programs\NeuroForge Studio`, registry `DisplayVersion 0.2.2`, installed runtime SHA-256 matches final build, health `ok` (`version: 0.2.2`, `neuroforge_version: 0.4.1`), only Karen visible, legacy raw JSON message sanitized, relay connected (`error: ""`), existing pairing present, C: temp `_MEI*` count 0. | `docs/evidence/live-install-verification.json`, `docs/evidence/installer.json` |
| One-command pipeline (`scripts/verify.ps1`) | **RESULT: PASS**, failed `[]`, finished 2026-12-21T20:48:53Z. Steps: backend_tests 416.7 s, python_lint 0.2 s, frontend_build 25.7 s, runtime_verify 33 s, voice_live_verify 24.6 s, ui_browser_verify 61.2 s, mobile_live_verify 43.2 s, electron_browser_verify 14.4 s, installer_artifact, installer_silent_install_and_smoke 54.4 s. | `docs/evidence/verify-summary.json`, `build/verify-all-v022.log` |

One-command rerun:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\verify.ps1
```

`verify.ps1` runs backend pytest, ruff, frontend + mobile builds, frozen-runtime
verification, live voice loop, Chromium UI E2E, live mobile relay E2E, Electron
embedded-browser verification, installer SHA-256, silent install and installed
smoke in that order. Verification runs must have `TEMP`/`TMP` pointing off C:
(`D:\NeuroForge-Studio\build\runtime-tmp` was used and cleaned afterwards).

## What the 0.2.2 checks cover

- **OpenCode raw JSON fix**: 20k-character output truncation removed (4M cap);
  NDJSON parser extracts final text even after large tool payloads or a cut-off
  tail; clean failure summary instead of raw JSON; legacy raw message in the
  live database is projected as a Persian retry notice with the permission
  cause while the original row remains in SQLite for forensics; real OpenCode
  v2.6.6 probe executed shell with `--auto` and returned clean `AUTO_OK\nDONE`.
- **Attachments**: chat attachment context includes the real local path, so
  CLI agents can inspect files such as `SOSBot.ex5` instead of blindly scanning
  the disk.
- **Mobile stale interaction regression**: desktop API creates a Karen
  question, answers it, phone reloads from encrypted snapshot and must show no
  stale question card and no `already answered` error banner; 13/13 live checks.
- **Studio Browser** (real Electron 38.8.6): clean toolbar asserts no
  `.nf-browser-meta` / `.nf-browser-quick` rows or quick-link text; link
  navigation to a second fixture page; Back → page 1, Forward → page 2, Back →
  page 1 again through Studio's history stack; fullscreen layout covers the
  viewport and bottom pixel is painted (304 vs 60 dark bug); screenshot saved
  via IPC + API. Electron probe also confirmed `webview.reload()` works.
- **Providers**: UI E2E asserts Z.AI (GLM API), Z.AI GLM Coding Plan and Custom
  provider presets plus prefill/model fields; backend tests cover Custom
  provider connecting with manual model IDs when `/models` returns 404 (tiny
  chat verification), discovered models path, editing model IDs, Karen binding
  and z.ai intent recognition. No real paid z.ai key was available.
- **Agent Consultant**: UI E2E asserts consultant controls in create and edit
  dialogs and that provider/model fields reveal when enabled; backend tests use
  two local mock providers to prove consultant runs first with `max_tokens`
  180, guidance is injected into the main prompt, the user sees only the main
  answer, guidance text is absent from artifact evidence, usage is recorded for
  both providers, disabling works, CLI providers are rejected for consultants,
  Karen accepts consultant config without losing her brain binding, deleting a
  provider still used as consultant is blocked, and a dead consultant leaves
  the main reply working with `used: false`.
- **Access, chats, memory, deletion**: tests prove Karen cannot be deleted while
  ordinary agents can; internal roles remain protected; non-Karen agents get
  HTTP 400 when addressed in a room they are not members of; Karen can be
  addressed in any room; direct rooms exist per agent and project rooms work;
  shared memory is visible across projects while private project memory stays
  isolated and is excluded from project export.
- **AI Hub / Agents / Browser UI** (63 checks): workspace, Karen HUD, voice
  controls, hidden internal agents, agent creation with fast OpenCode models,
  right-click model menus, new direct-agent sidebar list, Z.AI/custom presets,
  consultant controls, clean browser toolbar, fullscreen toggles, Operations,
  Integrations, Reference Learning, Mobile QR, Voice Studio, Infinity modal,
  mobile viewport overflow checks and zero console/page errors.

## Live installation and C: drive hygiene

- Live install is on **F:** at
  `F:\Users\10\AppData\Local\Programs\NeuroForge Studio` (not C:); registry
  `DisplayVersion = 0.2.2`, `DisplayIcon` points to F:, installed runtime
  SHA-256 equals the final runtime build.
- Existing data in `C:\Users\10\AppData\Roaming\neuroforge-studio\data` was
  preserved. Project `trading-bot` (`E:\neuroForge-[projects]\trading-bot`)
  remains; `Direct: Karen` has 18 visible messages (user history grew since
  0.2.1) and `startup` has 4 visible messages; no internal NeuroForge agents are
  exposed.
- The legacy raw OpenCode message `msg_43ec592a6833` is still stored raw in
  SQLite for forensics, but `/api/rooms/{room_id}/messages` (desktop and mobile
  snapshot) now returns the sanitized retry notice (cause: non-interactive
  shell permission was rejected in 0.2.1) instead of raw JSON.
- Mobile relay is `connected: true`, `error: ""`, existing pairing ID present,
  PWA URL unchanged; hosted PWA was replaced with 0.2.2 after explicit user
  confirmation.
- Runtime temp root is `F:\Users\10\AppData\Local\Programs\NeuroForge Studio\runtime-tmp`
  (contains the live `_MEI*` extraction and OpenCode cache folders while
  running); `C:\Users\10\AppData\Local\Temp\_MEI*` count is **0**; all test
  temp data ran under `D:\NeuroForge-Studio\build\...` and was cleaned. C:
  free space was ~7.45 GB at the end of this session after moving archived old installers off C:; no installer or runtime
  temp payload was placed on C:.
- A pre-update live DB backup was saved to
  `D:\NeuroForge-Studio\build\live-backup-0.2.1\studio.db`.
- The final live app was launched from F: and left running 0.2.2 for the user.

## Not executed / limitations

- **Real z.ai / paid model / custom provider keys**: no user API key was
  supplied for Z.AI, GLM Coding Plan or a third-party custom endpoint. Endpoint
  shape and model names were taken from official docs (`api.z.ai/api/paas/v4`,
  `api.z.ai/api/coding/paas/v4`, `glm-5.4`, `glm-5.3-flash`, …) and the public
  endpoints were confirmed reachable (HTTP 401 without a key); full connect/
  fallback/discovery/binding flows were verified against local mock servers.
- **Consultant with real external models**: guidance injection, hidden
  evidence, token cap, usage accounting, disabled state and failure fallback
  were verified with local mock main/consultant providers, not with real
  Haiku/Gemini/GLM calls. Consultant runs once before each model/CLI turn (not
  mid-way inside a long OpenCode tool loop); the 0.5% long-run budget is a
  design target, not a benchmarked ratio over a 10M-token session.
- **Physical microphone / real-time VAD**: live TTS → WAV → Vosk HTTP and
  WebSocket streaming were verified, but the browser 4-second energy-threshold
  VAD was not measured with a physical microphone or room noise; emotional
  prosody is heuristic Edge TTS rate/pitch/volume, not human-acted audio.
- **OpenCode live probe scope**: verified one real OpenCode v2.6.6 shell-echo
  task (final text clean, `--auto` worked). Did not run the full SOSBot.ex5
  reverse-engineering task through the UI/live chat; attachment path presence
  is covered by backend tests and prompt inspection.
- **Browser public-site coverage**: Back/Forward/clean-toolbar/fullscreen paint
  were verified on local fixture pages in the real packaged app; Google or
  other public sites, OAuth popups and real screenshots of third-party sites
  were not re-tested in this pass. Studio's history stack tracks http(s) URLs
  and updates a history entry when a Studio-initiated Back/Forward redirects.
- **Mobile physical hardware & offline PWA**: hosted PWA, AES-256-GCM relay,
  pairing, remote command, persistent login, stale-question regression and
  revocation were verified in Chromium + EMQX. No physical phone camera/share
  sheet or Firebase closed-app push was tested; OpenBot hosting CSP
  `worker-src 'none'` still blocks service workers, so offline caching is not
  available on the hosted slot (online reconnect/encryption work).
- **Other third-party services / earlier limits**: social connectors, cPanel,
  SSH/SFTP, paid image/LLM APIs, OAuth popups, non-Windows platforms and
  installer code signing remain as documented in 0.2.1 (connector flows verified
  with mocks/local Unity fixture; installer unsigned so SmartScreen may warn).
  Idle CPU was not re-benchmarked for 0.2.2.
