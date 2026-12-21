# Verification evidence — NeuroForge Studio 0.2.1

Date: 2026-12-21 (final pipeline finished 19:18 UTC)
Environment: Windows 10.0.19045 x64, Node 22.11.0, Python 3.13.3, Electron 38.8.6,
bundled NeuroForge 0.4.1 from `D:\neuroforge` (`ac33821f0486e27b00b3be1db93e8244b3ed2a57`),
OpenCode CLI v2.6.6. All commands were run from `D:\NeuroForge-Studio`; evidence is in
`docs/evidence/`, screenshots in `docs/screenshots/`, full logs in `build/` (gitignored).

## Summary

| Check | Fresh result | Evidence |
|---|---|---|
| Backend pytest (`verify.ps1`: `pytest backend/tests -q`) | **PASS — 35/35 tests**, exit 0, 400.7 s. A separate `-o addopts=` run printed `35 passed, 1 warning in 519.88s`. | `docs/evidence/backend-tests.txt`, `build/verify-backend-tests.log` |
| Python lint (`ruff check backend scripts packaging`) | **PASS — All checks passed!** | `docs/evidence/ruff.txt` |
| Frontend + mobile PWA build | **PASS** — `tsc --noEmit` + Vite: 1,617 modules; `index-DHjg_7o1.js` 533.50 kB, `index-BYNiRWsv.css` 122.90 kB. Mobile PWA: 7 files, `app.js` 377.49 kB, `app.css` 11.54 kB. | `build/verify-frontend-build.log` |
| Hosted mobile PWA | **UPDATED** — 7 files, 402,147 bytes, updated 2026-12-21T19:04:37Z, expires 2027-01-20T19:04:37Z at `https://neuroforge-mobile-encrypted-companion-for-studio-r6qcwzwwdu.openbot.site`. | OpenBot `replace_site` result; `docs/evidence/mobile-verification.json` |
| PyInstaller frozen runtime | **PASS** — 58,227,640 bytes, frozen version `0.2.1`, engine identity `AI-First, NeuroForge-Assisted / COGNITIVE_SOVEREIGNTY`, SHA-256 `f5e018d415422ad1b1ae436244a402cf304619fc2e89534b895e56e48ba46771`. | `build/runtime-build-v021.log`, `docs/evidence/runtime-verification.json` |
| Frozen runtime verification (`verify_runtime.py`) | **PASS — 11/11 checks** — version 0.2.1, Persian `cli plan` JSON with no `charmap` error, 14-tool MCP stdio and real `analyze` call, serve health, bundled mode, MCP command args, static UI/PWA, Vosk + Edge loaded. | `docs/evidence/runtime-verification.json` |
| Live voice loop (`verify_voice.py`: Edge TTS → 16 kHz WAV → Vosk HTTP + live WebSocket `/api/voice/stream`) | **PASS — 9/9 checks** — Persian/English TTS audio, batch STT, streaming STT (both languages), concise backend spoken-gist header, expressive emotion prosody header. Transcripts: fa `سلام من کارم هستم وضعیت پروژه را بررسی می‌کنم`, en `hello i am karen i am checking the project status`. | `docs/evidence/voice-verification.json` |
| Real Chromium UI E2E (`ui_verify.py`, frozen runtime + production build) | **PASS — 54/54 checks**, 0 console/page errors, 18 screenshots. | `docs/evidence/ui-verification.json`, `docs/screenshots/` |
| Live encrypted mobile relay E2E (`verify_mobile.py`, hosted PWA + real EMQX relay + frozen runtime) | **PASS — 11/11 checks** — relay connected, QR pairing, PWA live, phone agent list shows only Karen (no internal NeuroForge agents), remote encrypted command to Karen and real reply, persistent login after reload, second clean browser blocked by pairing gate, revocation pushed to phone. | `docs/evidence/mobile-verification.json`, `docs/screenshots/mobile-pwa-*.png` |
| Real Electron embedded browser (`verify_electron_browser.py`, win-unpacked) | **PASS — 5/5 checks**, runtime 0.2.1, real webview fixture load, DOM title/heading read, real PNG capture via IPC (92,321 bytes), isolated test profile. | `docs/evidence/electron-browser-verification.json`, `docs/screenshots/v2-16-electron-browser.png` |
| Installer artifact | `release/NeuroForge-Studio-Setup-0.2.1.exe` — **159,911,955 bytes**, SHA-256 `75a90d3bfef60bf820480f879948f6a6cf48b200e4ad3e95e9e037315c680095`. Unsigned. | `release/SHA256SUMS.txt`, `docs/evidence/installer.json` |
| Silent install + installed `--smoke` | **PASS** — installer exit 0; smoke exit 0; `ok: true`; bundled runtime; isolated smoke profile under temp; 28.2 s. | `docs/evidence/installed-smoke.json` |
| NeuroForge Quality Gate (`neuroforge verify` with real tests + browser URL) | **PASS** — no failing evidence; `test_v2_features.py -k "not infinity"`: 16 passed; real Chromium audit passed; lint/static/security scan passed; 38 findings, none critical/high/blocking. The two Infinity tests ran in the full 35-test suite because the gate command timeout is 300 s. | `docs/evidence/neuroforge-quality-gate.json` |
| Live installed app migration | **PASS** — installed 0.2.1 at `F:\Users\10\AppData\Local\Programs\NeuroForge Studio`, registry `DisplayVersion 0.2.1`, runtime on disk matches build hash, health `ok` (`version: 0.2.1`, `neuroforge_version: 0.4.1`), relay connected, C: temp `_MEI*` count 0. | `docs/evidence/live-install-verification.json`, `docs/evidence/installer.json` |
| One-command pipeline (`scripts/verify.ps1`) | **RESULT: PASS**, failed `[]`, finished 2026-12-21T19:18:44Z. Steps: backend_tests 400.7 s, python_lint 0.2 s, frontend_build 26.3 s, runtime_verify 34.7 s, voice_live_verify 26.1 s, ui_browser_verify 65.4 s, mobile_live_verify 25.9 s, electron_browser_verify 12.9 s, installer_artifact, installer_silent_install_and_smoke 28.2 s. | `docs/evidence/verify-summary.json`, `build/verify-all-v021.log` |

One-command rerun:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\verify.ps1
```

`verify.ps1` runs backend pytest, ruff, frontend + mobile builds, frozen-runtime
verification, live voice loop, Chromium UI E2E, live mobile relay E2E, Electron
embedded-browser verification, installer SHA-256, silent install and installed
smoke in that order. Verification scripts run PyInstaller extraction under
`build/runtime-tmp` (on D:) and clean it afterwards.

## What the 0.2.1 UI browser checks cover

`scripts/ui_verify.py` drives the production React build in headless Chromium
and asserts 54 checks, including:

- **Navigation & shell**: Workspace welcome, project tree, all nine primary
  rail destinations including Agents, no console/page errors, mobile 390 px
  layouts without horizontal overflow.
- **AI Hub**: NeuroForge mandatory banner, provider modal focus regression
  (typing keeps value/focus), no manual execution-command field, OpenCode test
  reaches `available`, model discovery, `Use for Karen`.
- **Workspace**: creating a room defaults to Karen and shows **no NeuroForge
  Core/Reviewer/Scout** picker options; deterministic Persian command returns
  the project files; `NeuroForge ✓` advisory badge; task list reaches 100%
  with mandatory advisory task; attachment upload/rendering; voice controls.
- **Karen HUD**: Persian tool command returns real files, advisory task
  completed, female voice default `fa-IR-DilaraNeural`, microphone/transcript
  controls, right-click model menu, fullscreen toggle and Escape exit.
- **No history replay**: auto-speech is requested once for the new Karen reply;
  navigating to Operations and back to Karen does not trigger another TTS
  request for old history.
- **Agents page (previously blank)**: renders `ایجنت‌ها`, only Karen is listed;
  internal NeuroForge agents are absent; simple create modal fills a name and
  discovers 250 OpenCode models, fast/light models grouped first with ⚡;
  creating `UI Tester` adds the card; right-click card opens the 3-item model
  menu; changing the model persists in the card; opening the new agent's chat
  and right-clicking its chat header opens the same model menu.
- **Operations**: dark terminal grid lists real rooms/runs and Tasks inspector.
- **Integrations**: catalog includes Telegram/Discord/LinkedIn/Instagram/cPanel/
  SSH-SFTP/Unity-Unreal-Godot; real Unity fixture connector test reaches
  `available`.
- **Reference Learning**: upload handbook for Karen, background indexing,
  search inside reference (`two reviewers`), stored chunks reopening.
- **Mobile companion page**: QR SVG, pair link, AES-256-GCM copy.
- **Studio Browser**: address normalization (`example.com` → `https://example.com`),
  no `data:` URL exposed in the address bar or placeholder, fullscreen toggle.
- **Voice Studio**: voice list contains `fa-IR-DilaraNeural`, Vosk model ready,
  voice controls enabled, truthful engine status.
- **Infinity Learning modal**: opens for the project with expected controls.
- **Agents page/update screenshots**: `v2-16-agent-create.png`,
  `v2-17-agents-page.png`, `v2-18-chat-right-click.png` plus the 15 existing
  workspace/Karen/operations/etc. screenshots.

## Live migration and installation evidence

- Installed `0.2.1` over the existing per-user installation at
  `F:\Users\10\AppData\Local\Programs\NeuroForge Studio`; registry
  `DisplayVersion = 0.2.1`; installed runtime equals
  `f5e018d415422ad1b1ae436244a402cf304619fc2e89534b895e56e48ba46771`.
- Existing project `trading-bot` (`E:\neuroForge-[projects]\trading-bot`) was
  preserved. `Direct: Karen` preserved its 12 visible messages; the legacy
  `startup` room preserved user messages and now belongs to Karen as its only
  visible agent.
- Live API `/api/agents` returns only `{agt_karen}`. Core/Reviewer/Scout still
  exist internally (`include_internal=true` shows them) for backend workflows
  but are hidden from the UI, room rosters, phone snapshot and default room
  forms. Historical internal reports in `startup` are filtered from
  `/api/rooms/{id}/messages` (API visible agent sends = none internal).
- Live `/api/mobile` reports the existing pairing ID present, PWA URL set,
  relay `connected: true`, `error: ""` to `wss://broker.emqx.io:8084/mqtt`.
- **Runtime temp / C: drive fix**: PyInstaller one-file extraction previously
  used Windows `%TEMP%` on C: and forced kills left `_MEI*` folders (76 folders,
  ~7.6 GB) on the user's nearly full C: drive. Those stale folders were
  removed, freeing ~7.6 GB. Electron now redirects the runtime temp directory
  to `<install-dir>\runtime-tmp` (fallback app-data), prunes stale `_MEI*`
  directories older than 5 minutes, and `--smoke` uses an isolated temp
  profile. Verification scripts set `TEMP/TMP/TMPDIR` to `build/runtime-tmp`
  and remove it after each run. After the final live launch, C: temp `_MEI*`
  count is **0** and the runtime extraction folder is under the F: install;
  C: free space was ~7.6 GB at the end.

## Not executed / limitations

- **Physical microphone / real-time VAD**: the live voice pipeline was tested
  with real Edge-synthesized Persian/English audio through both HTTP batch STT
  and the live WebSocket streaming recognizer (partials + final), and the UI
  exposes live interim text/4-second silence auto-send. No physical microphone
  or acoustic room test was run for the browser-side energy-threshold VAD; the
  exact 4-second auto-stop timing was not measured on physical hardware.
- **Emotional voice quality**: backend mood detection and prosody headers/audio
  generation were verified, but "feeling" remains heuristic Edge neural TTS
  prosody (rate/pitch/volume), not a human-acted voice recording; no human
  listening panel was conducted.
- **Persian speech accuracy**: context-aware correction maps trading-context
  `تایید`→`ترید` while preserving confirm phrases, and unit tests cover it.
  The small Vosk Persian model still has general accent/vocabulary limits; no
  broad WER benchmark on the user's voice was run. `vosk-model-small-fa-0.42`
  remains the installed model.
- **Paid/external model & image APIs**: no paid third-party LLM/image key was
  exercised. HTTP adapters were verified against a local mock server; real
  OpenCode CLI model discovery was exercised live (250 models discovered in
  UI); image generation was verified through the local Pillow PNG fallback.
- **Social/connector accounts**: Telegram, Discord, LinkedIn, Instagram Graph,
  cPanel UAPI and SSH/SFTP used mock/local servers; game-engine connector was
  verified against a real Unity fixture. No third-party account was connected.
- **OAuth popups**: webview navigation/DOM/screenshot IPC were verified against
  a local fixture; a live Google/provider OAuth popup was not exercised.
- **Mobile hardware & closed-app push**: hosted PWA, AES-256-GCM relay, pairing,
  remote command, persistent login and revocation were verified live in
  Chromium + EMQX. No physical phone camera/share sheet or Firebase closed-app
  push was tested; remote commands require the desktop app running and online.
- **Published PWA offline caching**: OpenBot hosting sends CSP
  `worker-src 'none'` and blocks the service-worker registration (recorded as
  `hosting_worker_csp_notes` in `mobile-verification.json`); persistent login,
  encryption, remote commands and revocation work online. The hosting slot
  expires 2027-01-20.
- **Installer signing**: no certificate configured; unsigned installer may
  trigger SmartScreen. **Platforms**: Windows x64 only; Electron host used.
- **Idle CPU**: event-driven design and animation pausing remain; previous
  informal idle sample (0.000 CPU seconds/10 s) was on the 0.2.0 build and was
  not re-benchmarked with a power meter for 0.2.1.
