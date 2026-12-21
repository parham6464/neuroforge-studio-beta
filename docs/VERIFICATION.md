# Verification evidence — NeuroForge Studio 0.2.0

Date: 2026-12-21
Environment: Windows 10.0.19045 x64, Node 22.11.0, npm 11.2.0, Python 3.13.3,
Electron 38.8.6, bundled NeuroForge 0.4.1 from `D:\neuroforge` at
`ac33821f0486e27b00b3be1db93e8244b3ed2a57`, OpenCode CLI v2.6.6
(`opencode-go/deepseek-v4.1-flash`).

All commands were run from `D:\NeuroForge-Studio`. Evidence artifacts are stored
under `docs/evidence/` and screenshots under `docs/screenshots/`; full logs are
in `build/` (gitignored).

## Summary

| Check | Fresh result | Evidence |
|---|---|---|
| Backend pytest (`pytest -o addopts= -q backend/tests`) | ****32/32 passed, 0 failed** in 473.4 s (32 tests collected, quiet-mode dots in log, 1 warning)** | `docs/evidence/backend-tests.txt` |
| Python lint (`ruff check backend scripts packaging`) | ****All checks passed!** (0 errors; `node --check` on Electron main/preload and mobile PWA also PASS)** | `docs/evidence/ruff.txt` |
| JS syntax (`node --check` on Electron main/preload/mobile PWA) | **PASS** | `build/verify-*` / shell check |
| Frontend + mobile PWA production build | ****PASS** ? frontend: `tsc --noEmit` + Vite 6 (1,615 modules; 514.16 KB JS / 118.91 KB CSS); mobile PWA: Vite (377.09 KB JS / 11.54 KB CSS, 7 files) copied to `dist/mobile`** | `build/verify-frontend-build.log` |
| PyInstaller frozen runtime | **58,215,373 bytes** (`neuroforge-studio-runtime.exe`), frozen version 0.2.0, engine identity `AI-First, NeuroForge-Assisted / COGNITIVE_SOVEREIGNTY`, SHA-256 `f363676699665119e54f286a72dad596ee686b9dc01a9b2e9b6dbd949d51e1f9` | `build/runtime-build-v3.log`, `docs/evidence/runtime-verification.json` |
| Frozen runtime verification (`scripts/verify_runtime.py`) | ****11/11 checks passed**** — version, engine identity, Persian `plan` JSON (Unicode fix), 14-tool MCP stdio, real `analyze` tool call, serve health, `bundled-runtime` mode, MCP command args, static UI, static `/mobile/` PWA, voice engines loaded (Vosk + Edge TTS, 8 voices) | `docs/evidence/runtime-verification.json` |
| Live voice loop (`scripts/verify_voice.py`: Edge neural TTS → ffmpeg 16 kHz WAV → local Vosk STT in frozen runtime) | ****5/5 checks passed**** — Persian and English audio + transcripts verified | `docs/evidence/voice-verification.json` |
| Real browser UI E2E (`scripts/ui_verify.py`, frozen runtime + Chromium) | ****36/36 checks passed**** — 0 console/page errors, 15 screenshots | `docs/evidence/ui-verification.json`, `docs/screenshots/` |
| Live encrypted mobile relay E2E (`scripts/verify_mobile.py`, hosted PWA + real MQTT relay) | ****11/11 checks passed**** — QR pairing, remote command to Karen, persistent login after reload, second-phone gate, device revocation pushed to phone; only hosting CSP `worker-src 'none'` service-worker notes recorded separately | `docs/evidence/mobile-verification.json`, `docs/screenshots/mobile-pwa-*.png` |
| Real Electron embedded browser (`scripts/verify_electron_browser.py` on win-unpacked build, isolated profile) | ****5/5 checks passed**** — Studio Browser page ready, real `<webview>` loaded local fixture, DOM title/heading read from webview, `studio:browser-capture` IPC → `/api/browser/screenshots` saved a real PNG (`91,418` bytes), isolated user-data check | `docs/evidence/electron-browser-verification.json`, `docs/screenshots/v2-16-electron-browser.png` |
| Electron host smoke (source + unpacked + installed) | ****PASS** ? installed app `--smoke` returned `ok: true`, runtime mode `bundled-runtime`, heading `NeuroForge Studio`** | `docs/evidence/installed-smoke.json`, `build/installed-smoke.json` |
| Installer silent install (`/S /D=build\installed-test`) + installed `--smoke` | ****PASS** ? installer exit 0, installed `--smoke` ok (37.9 s)** | `docs/evidence/verify-summary.json`, `docs/evidence/installer.json` |
| Installer artifact | `release/NeuroForge-Studio-Setup-0.2.0.exe`; **159,893,400 bytes**; SHA-256 `05f9fc122665ce54faccd5d1bb1fa075dd9d5a9eb9a9c5819fadd507e0e1f96d` | `release/SHA256SUMS.txt`, `docs/evidence/installer.json` |
| NeuroForge Quality Gate (`neuroforge verify` with real tests + browser URL) | **PASS** — no failing evidence; tests executed and passed (`test_v2_features.py -k "not infinity"`: 13 passed, 2 deselected in 168 s; the two Infinity tests are included in the full 32-test verify.ps1 run because the gate's per-command timeout is 300 s); real Chromium browser audit of the 0.2.0 UI passed; static/security scan passed; 37 findings, none critical/high or blocking | `docs/evidence/neuroforge-quality-gate.json` |

One-command rerun:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\verify.ps1
```

`verify.ps1` runs backend pytest, ruff, frontend + mobile builds, frozen runtime
verification, live voice loop, Chromium UI E2E, live mobile relay E2E, Electron
embedded-browser verification, installer SHA-256, silent install and installed
smoke, in that order.

## What the UI browser checks cover (frozen runtime)

The 0.2.0 suite in `scripts/ui_verify.py` drives the production React build in
headless Chromium:

- **Light 3-pane Workspace**: welcome heading and tagline, opened project tree,
  all eight navigation destinations (Workspace, Karen, Operations, Universal AI
  Hub, Integrations, Reference Learning, Studio Browser, Mobile companion); no
  console or page errors; no horizontal overflow at 390px on Workspace and Karen.
- **Universal AI Hub**: NeuroForge built-in/always-on banner; provider modal
  focus regression (typing "My DeepSeek Gateway" keeps the value and focus);
  **no manual Execution command field**; OpenCode provider test reaches
  `available`; models discovered; **Use for Karen** binding dialog.
- **Team room and real agents**: create room, send a prompt; real NeuroForge
  Core/Reviewer/Scout replies (plan, security scan, architecture context),
  automatic agent-to-agent handoff and peer review messages, `NeuroForge ✓`
  badge; Tasks tab reaches 100% with mandatory advisory task + peer tasks;
  voice controls visible beside chat; real attachment upload and rendering.
- **Karen HUD**: dark Jarvis view, default female voice
  `fa-IR-DilaraNeural`, Persian deterministic command `فایل‌های پروژه UI Demo را
  نشان بده` returns the real project files in the frozen runtime, run record
  contains a completed `NeuroForge advisory` task, live transcript panel and
  microphone button present.
- **Operations**: dark terminal grid lists real rooms/runs with statuses and
  the Tasks inspector.
- **Integrations**: catalog contains Telegram Bot, Discord Bot, LinkedIn,
  Instagram Graph, cPanel (UAPI), SSH / SFTP and Unity / Unreal / Godot; create
  a Game Engine Project connection against a real Unity project fixture and
  **Test** returns `available`.
- **Reference Learning**: upload a Markdown handbook for Karen, background
  indexing reaches `ready` with chunks, automatic preview opens, search for
  "Nebula reviewers checklist" returns the passage with "two reviewers",
  closing and reopening from the card shows stored chunks.
- **Mobile Companion**: QR SVG rendered for the published HTTPS PWA URL, pair
  link, AES-256-GCM explanation, desktop-only relay status.
- **Studio Browser**: the browser page renders; in a browser preview it shows
  the honest "Desktop app only" badge and placeholder after typing a URL (the
  real Electron webview is verified separately by
  `scripts/verify_electron_browser.py`).
- **Voice Studio**: selectable voices include `fa-IR-DilaraNeural`, Speak
  sample enabled, local mic control present, "Vosk model ready" for Persian and
  English, Edge TTS status.
- **Infinity Learning**: modal shows the endless-loop description, "Also ask
  Karen's model" option, interval selector and Start button.

## Live voice verification details

`scripts/verify_voice.py` starts the frozen runtime with the real Vosk models,
calls Edge neural TTS for Persian (`fa-IR-DilaraNeural`) and English
(`en-US-AriaNeural`), converts the returned MP3 with ffmpeg to 16 kHz mono WAV,
then uploads each WAV to `/api/voice/transcribe`:

- Persian transcript: `سلام من کار هستم وضعیت پروژه را بررسی می‌کنم`
- English transcript: `hello i am karen i am checking the project status`
- Persian audio: 5,000+ byte MP3; English audio: 5,000+ byte MP3
- Engine: `vosk-local` with `fa` and `en` ready; TTS engine `edge-tts` with 8
  selectable voices.

## Live mobile verification details

`scripts/verify_mobile.py` starts the frozen runtime with the real relay and
opens the **published** PWA `https://neuroforge-mobile-encrypted-companion-for-studio-r6qcwzwwdu.openbot.site`
in a 390×844 touch Chromium context:

- Desktop relay connects to `wss://broker.emqx.io:8084/mqtt`; QR SVG and HTTPS
  pair URL are generated from the OS-vault pairing secret.
- Opening the pair URL signs the phone in via `#pair=`; Karen, NeuroForge Core,
  Reviewer and Scout appear.
- Sending `فایل‌های پروژه را نشان بده` over the encrypted relay executes on the
  desktop and returns the real project files (`README.md`, `hello.py`).
- Reloading the published PWA from a clean URL (no `#pair=`) stays signed in.
- A fresh browser context (another phone) gets the pairing gate.
- The device is registered on desktop; revoking it sends a targeted encrypted
  `revoked` notice and the phone shows "Pairing revoked", clears its stored
  pairing, and receives no further snapshot/command reply. Backend tests also
  prove hello/get_snapshot/command from a revoked device return only a targeted
  `revoked` message, never welcome/snapshot/ack.

Additional mobile security regression coverage in `backend/tests/test_v2_features.py`:
AES-256-GCM tamper/direction rejection, pairing secret absent from SQLite and
API JSON, and route-level pairing rotation invalidation.

## Electron embedded browser verification details

The `--verify-browser=<report>` automation mode in `desktop/electron/main.js`
drives the same production renderer and Electron preload as end users:

1. Opens **Studio Browser** and confirms the "Embedded Chromium ready" badge.
2. Types a local HTTP fixture URL and submits it; waits for the
   `<webview>`'s `page-title-updated` state to reach `.nf-browser-meta`.
3. Runs `executeJavaScript` **inside the webview** to read `document.title`
   (`NF Browser Fixture`) and `document.querySelector('h1').textContent`
   (`NeuroForge Browser Fixture`).
4. Clicks **Save screenshot**. The renderer calls `window.studio.captureBrowser` →
   preload IPC → `ipcMain.handle('studio:browser-capture')` →
   `webContents.capturePage()` → `POST /api/browser/screenshots`. The main
   process reads the stored file and verifies PNG magic + size
   (`91,418` bytes).
5. Confirms the runtime data directory was inside the isolated test profile,
   not the real user data folder.

## Installed application migration verification

The previously installed 0.1.0 app was closed, its live data was backed up, and
the 0.2.0 installer was applied over the existing per-user installation:

- Existing project `trading-bot` (`E:\neuroForge-[projects]\trading-bot`),
  the `startup` room and its 11 chat messages were preserved.
- Startup migration added the 0.2.0 schema tables and Karen (`agt_karen`,
  Super Agent, default brain `prov-opencode` / `opencode-go/deepseek-v4.1-flash`,
  `subagent_visibility: full`), set `mobile_public_url` to the published PWA,
  and migrated `prov-opencode` from an explicit command array to
  `auto_command: true` (no manual command field needed).
- A live post-install API check against the running installed app returned:
  health `ok` (NeuroForge 0.4.1), `prov-opencode` `available` with
  `auto_command: true` and config keys `{auto_command, default_model,
  executable, subagent_visibility, timeout_seconds}` (no `command` array),
  `mobile_public_url` = the published PWA with an HTTPS pair URL and QR SVG,
  and the original project/room messages still readable.
- The old separate `OpenCode Engineer` agent (`agt_81af854c0d32`) was removed
  with `DELETE /api/agents/agt_81af854c0d32`; the live agent list is now Karen
  (Super Agent) plus NeuroForge Core, Reviewer and Scout. OpenCode now serves
  only as a model backend under mandatory NeuroForge and Karen.
- Installed runtime SHA-256 equals the built runtime (`f363676699665119e54f286a72dad596ee686b9dc01a9b2e9b6dbd949d51e1f9`),
  and the uninstall registry entry reports DisplayVersion `0.2.0` at
  `F:\Users\10\AppData\Local\Programs\NeuroForge Studio`.

## Not executed / not verified

- **Live paid/external model and image-generation APIs**: no paid third-party
  LLM or image-model key was exercised. HTTP adapters were verified against a
  local mock OpenAI-compatible server; the real OpenCode CLI was verified live
  (model discovery, availability and provider connection). External image
  generation is implemented but only the local Pillow PNG fallback and
  ffmpeg MP4/GIF generation were exercised.
- **Real third-party social / hosting / server accounts**: Telegram, Discord,
  LinkedIn, Instagram Graph, cPanel UAPI and remote SSH/SFTP were tested with
  local mock servers/fixtures only. Unity project detection and file tools were
  exercised against a real fixture project; Unreal and Godot share the same
  file-oriented code path but no full engine editor was installed.
- **Physical microphone / phone hardware**: speech was verified with real
  synthesized audio through the live TTS→WAV→Vosk pipeline; no physical
  microphone capture, real phone camera QR scan or OS share sheet was used.
- **Closed-app push / background remote**: Firebase closed-app push is optional
  and not configured or tested. Remote commands require the desktop app to be
  running and online (verified).
- **Published PWA offline caching**: OpenBot static hosting sends
  `Content-Security-Policy: worker-src 'none'`, so the PWA's service worker
  registration is blocked by the host (recorded as `hosting_worker_csp_notes` in
  `mobile-verification.json`). Persistent login, encryption, QR pairing, remote
  commands and revocation all work online; offline asset caching would require
  republishing the same static PWA to a host that permits workers. The hosting
  slot expires 2027-01-20T09:02:13Z and must be re-published before then if the
  same URL is needed.
- **Social/OAuth login inside webview**: webview navigation, DOM access and
  screenshot capture were verified against a local HTTP fixture; a live Google
  or provider OAuth popup flow was not exercised.
- **Code signing**: no certificate configured; the installer is unsigned and
  Windows SmartScreen may warn.
- **Other operating systems**: Windows x64 only. Tauri host not built (no
  Rust/MSVC toolchain); Electron is the desktop host.
- **Custom C++**: none written; performance-critical parts use bundled native
  libraries (Vosk/Kaldi, cryptography, Pillow, PyNaCl).
- **Idle CPU**: an informal 10-second sample of the installed production app
  (six processes: Electron host and bundled runtime) after the QA server was
  stopped showed **0.000 CPU seconds** — below Windows' 15.6 ms process-time
  resolution — recorded in `docs/evidence/idle-cpu.json`. This is an idle
  sanity sample, not a long-duration power benchmark; animations run only
  during active work/transitions.
