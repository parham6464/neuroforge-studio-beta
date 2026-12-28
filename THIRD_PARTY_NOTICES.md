# Third-Party Notices

NeuroForge Studio bundles and builds on open-source software. The notices below
are provided for attribution and license compliance. Third-party packages keep
their own licenses as distributed by their authors.

## NeuroForge (bundled engine)

- Project: NeuroForge v2 (https://github.com/parham6464/neuroforge-v2)
- Version bundled at build time: `2.0.0-beta.1` (see `runtime/runtime.lock.json`)
- License: MIT, Copyright (c) 2026 NeuroForge contributors
- Full license text: `licenses/NEUROFORGE_LICENSE.txt`
- Relationship: the NeuroForge package is bundled as the Python engine/runtime.
  Studio adds a desktop interface, local API/WebSocket service, room/agent
  collaboration services and packaging; it does not fork or rewrite
  NeuroForge's engineering logic. The engine source is taken from the configured
  `NEUROFORGE_SOURCE` checkout at build time, never duplicated in this repo.
- Included anti-slop rulebook: MIT, Copyright (c) Miqdad Badjuber, vendored in
  the NeuroForge v2 repository under `23_anti_slop/vendor/anti-slop/` and
  consumed unchanged through the bundled NeuroForge package.

## DeepSeek Harness (architectural reference)

- Project: DeepSeek Harness (`@deepseek-ai/dsh-root` 0.3.0-rc.4 developer preview)
- Repository: https://github.com/deepseek-ai/deepseek-harness
- Reviewed commit: `9e7a0955611d0ce6ad198b8b750cbb90ee1d120b`
- License: MIT, Copyright (c) 2026 DeepSeek
- Relationship: Studio studied its public architecture documentation and adopted
  several architectural ideas in its own Python/TypeScript implementation:
  plugin registry ("everything is a plugin" replaced by replaceable registered
  services/adapters), event-sourced session log with projections, explicit
  agent/model/tool registries, subagent lineage and approval seams. Version
  0.2.0 additionally adopts, as independent implementations, bounded connection
  retry with structured task events, per-task progress, stable-prefix prompt
  context with rolling summaries, and reuse of CLI sessions. **No DeepSeek
  Harness source files are copied or vendored**, and Studio does not depend on
  Cordis or on this developer-preview package. See
  `docs/DEEPSEEK_HARNESS_ADAPTATION.md`.

Full MIT license text for DeepSeek Harness:

```text
MIT License

Copyright (c) 2026 DeepSeek

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## OpenCode (external CLI reference and integration)

- Project: OpenCode (`https://github.com/opencode-ai/opencode`, formerly
  `sst/opencode`; published package `opencode-ai`)
- License: MIT, Copyright (c) 2025 opencode
- Relationship: OpenCode is **not bundled** with Studio. Studio detects or
  connects to a separately installed OpenCode CLI as a model backend using its
  public non-interactive CLI (`opencode run --format json`, `--session`,
  `--model`, `--file`). The invocation above was written from public CLI
  documentation and live testing of the installed CLI. MIT license text is at
  `https://github.com/anomalyco/opencode/blob/dev/LICENSE`.

## OpenBot (product ideas reference only)

- Project: OpenBot (`https://github.com/openbot-hub/openbot`)
- License: PolyForm Noncommercial 1.0.0
- Relationship: reviewed only as a product/UX reference for ideas (local
  workspace shell, agent-room collaboration, task progress, setup cards).
  **No OpenBot source code, assets, prompts or bundled files were copied,
  vendored or linked into NeuroForge Studio.** Because the license is
  noncommercial, no code was reused.

## Speech, mobile relay and connector libraries (0.2.0)

- **Vosk** (`vosk` Python bindings and the small Persian `vosk-model-small-fa-0.42`
  / English `vosk-model-small-en-us-0.15` models): Apache-2.0. Models are not
  embedded in the installer; the runtime downloads them on first use (or uses a
  local model directory) and runs speech-to-text fully offline on the machine.
- **edge-tts** (LGPL-3.0): open-source client that synthesizes speech through
  Microsoft Edge's online neural voice service (`fa-IR-DilaraNeural`,
  `en-US-AriaNeural`, …). No neural voice model is bundled. Users are
  responsible for complying with the service's terms; the browser's built-in
  speech synthesis is offered as a local fallback.
- **Pillow** (MIT-CMU / HPND) for local procedural image generation and
  deterministic visual-analysis fallback; **pypdf** (BSD-3-Clause) for PDF
  reference ingestion.
- **paho-mqtt** (EPL-2.0 OR EDL-1.0) and **certifi** (MPL-2.0) for the optional
  encrypted mobile relay; **cryptography** (Apache-2.0 OR BSD-3-Clause) for
  AES-256-GCM end-to-end encryption; **qrcode** (BSD-3-Clause) for pairing QR
  codes.
- **paramiko** (LGPL-2.1), **bcrypt** (Apache-2.0) and **PyNaCl** (Apache-2.0)
  for the optional SSH/SFTP connector.
- **aiohttp** (Apache-2.0) is a dependency of edge-tts.
- **mqtt.js**, **Vite**, **React** and **TypeScript** (MIT) build the small
  companion PWA; **vite-plugin-pwa / Workbox** (MIT / Apache-2.0) generate its
  service worker. The PWA is published as static files; source lives in
  `desktop/mobile`.
- **MQTT over WSS relay:** when enabled, mobile pairing uses the public
  `broker.emqx.io` MQTT broker as an untrusted transport. Pairing payloads are
  encrypted end-to-end with AES-256-GCM; the broker only sees ciphertext.
- **ffmpeg** (not bundled; LGPL/GPL depending on the build installed on the
  machine) is used when available on `PATH` for procedural MP4 generation and
  video-frame extraction. Without it Studio falls back to animated GIF.

## Runtime and build dependencies

- **Electron** (MIT) and **electron-builder** / NSIS tooling (MIT) for the
  Windows desktop shell and installer.
- **React**, **React DOM**, **Vite**, **Tailwind CSS**, **TypeScript**,
  **lucide-react** (MIT) for the renderer UI.
- **FastAPI**, **Starlette**, **Uvicorn**, **httpx**, **Pydantic**,
  **python-multipart**, **PyYAML**, **Typer**, **Rich**, **PyInstaller**
  (respective BSD/Apache/MIT/GPL-with-exception licenses) for the local
  backend and frozen sidecar runtime.
- **Playwright** (Apache-2.0) is used only as a development/test tool and is
  not bundled in the application runtime.
- **NAudio / Whisper / provider services** are not bundled; Voice Studio uses
  local Vosk speech recognition and Edge neural TTS as described above, with
  browser speech synthesis as fallback and optional server transcription via a
  configured OpenAI-compatible endpoint. The user is responsible for complying
  with the terms of any external model or API provider they connect.

PyInstaller bundles the unmodified NeuroForge package and its Python
dependencies into the runtime executable. Python itself is distributed under
the PSF License; Electron ships its own Chromium/Node license notices inside
the installed application.
