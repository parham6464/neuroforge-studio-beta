# Third-Party Notices

NeuroForge Studio bundles and builds on open-source software. The notices below
are provided for attribution and license compliance. Third-party packages keep
their own licenses as distributed by their authors.

## NeuroForge (bundled engine)

- Project: NeuroForge (`D:\neuroforge`, https://github.com/parham6464/neuroforge)
- Version bundled at build time: `0.4.1` (see `runtime/runtime.lock.json`)
- License: MIT, Copyright (c) 2026 NeuroForge contributors
- Full license text: `licenses/NEUROFORGE_LICENSE.txt`
- Relationship: the entire NeuroForge package is embedded unchanged as the
  Python engine/runtime. Studio adds a desktop interface, local API/WebSocket
  service, room/agent collaboration services and packaging; it does not fork or
  rewrite NeuroForge's engineering logic. The engine source is taken from the
  configured NeuroForge checkout at build time, never duplicated in this repo.

## DeepSeek Harness (architectural reference)

- Project: DeepSeek Harness (`@deepseek-ai/dsh-root` 0.3.0-rc.4 developer preview)
- Repository: https://github.com/deepseek-ai/deepseek-harness
- Reviewed commit: `9e7a0955611d0ce6ad198b8b750cbb90ee1d120b`
- License: MIT, Copyright (c) 2026 DeepSeek
- Relationship: Studio studied its public architecture documentation and adopted
  several architectural ideas in its own Python/TypeScript implementation:
  plugin registry ("everything is a plugin" replaced by replaceable registered
  services/adapters), event-sourced session log with projections, explicit
  agent/model/tool registries, subagent lineage and approval seams. **No
  DeepSeek Harness source files are copied or vendored**, and Studio does not
  depend on Cordis or on this developer-preview package. See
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
  the host browser's Web Speech APIs when available and optionally calls an
  OpenAI-compatible audio transcription endpoint that the user configures.
  The user is responsible for complying with the terms of any external model
  or API provider they connect.

PyInstaller bundles the unmodified NeuroForge package and its Python
dependencies into the runtime executable. Python itself is distributed under
the PSF License; Electron ships its own Chromium/Node license notices inside
the installed application.
