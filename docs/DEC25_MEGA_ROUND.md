# December 25 mega-round — NCE, GFI, memory visibility, attachments, bundled voice, and NeuroForge v2 GVEI/GPCI/QEP

## Engine (NeuroForge v2, pushed to `parham6464/neuroforge-v2`)
| Commit | Capability |
|---|---|
| `8df3496` | **CEI Design Diversity Engine**: six product-appropriate art directions with guaranteed layout+palette diversity, owner-confirmed selection, generic-AI tells, static design fingerprint and cross-project overlap audit; `visual_verification` remains `not_performed` without browser evidence. |
| `561b8ac` | **GVEI — Game Visual & Experience Intelligence (NF-22)**: classifies visual intent (quality/photorealism/naturalism/cinematic/stylization/detail/performance) with explicit non-goals (no automatic engine upgrade, no forced photorealism), reference roles + host-AI vision handoff (no fabricated analysis), per-project `GAME_VISUAL_BIBLE`, Godot/Unreal/Unity detection, cheap-first engine-aware plans, gap analysis from reported observations, evidence-gated validation log. |
| `ae36283` | **GPCI — Game Product Completeness Intelligence (NF-23)**: discovers genre/platform/multiplayer/dialogue/voice/languages/distribution from request + repository evidence (assumptions explicit), genre-aware feature discovery, 70+ feature requirement matrix with `NOT_APPLICABLE` reasons, unsupported engine capabilities `NOT_APPLICABLE`, menu-only = `PARTIALLY_IMPLEMENTED`, static = `IMPLEMENTED` (unverified), `VERIFIED` only via recorded functional evidence, dependency-before-settings `BLOCKED` + sequence, per-dimension assessment with **no single percentage**, `GAME_PRODUCT_REQUIREMENTS.md/json`. |
| `e4c60f1` | **QEP — Quality Equivalence Principle** (cross-cutting policy, not a domain): workload-invariant quality contract (`contract_fingerprint` identical for a task alone or inside a 1000-task plan), risk/complexity-based depth with lightweight low-risk contracts, dependency levels + cycle blocking + conflict-free batches + exclusive high-risk batches + capacity pause, evidence-based completion ledger (`IMPLEMENTED ≠ VERIFIED`; `VERIFIED` needs evidence + passing checks + verified dependencies; failed checks stay partial), deterministic drift indicators with baseline, handoff/resume with file fingerprints and downgrades (`claims are not proof`), multi-agent delegation + review (rejects no-evidence, failed checks, unmet deps, conflicts, duplicate claims), planner `blueprint.quality_contract` + `qep` block. |

Verification in v2: `pytest tests -q` **95 passed**, `ruff check src tests _tools` clean, `_tools/validate_map.py` PASS (`maps=24 folders=23 routing=22 legacy=52 mcp=34`), `_tools/links.py` 294 files / 383 links / 0 broken.

## Studio Beta
- **Memory visibility** — OpenCode/Karen memory tool calls (`neuroforge_record_decision`, `memory_search`, `memory.add`, etc.) are labelled and posted once per call as a persisted chat activity: `🧠 حافظه ذخیره شد / Memory saved: <title>` with a clickable **Memory saved** chip. `MemoryViewer` modal (chip or composer brain button) shows both NeuroForge `.neuroforge/memory` docs and Studio vault entries with live search; Memory page adds a NeuroForge memory section. Endpoints: `GET /api/memory/overview`, `GET /api/projects/{id}/memory/neuroforge`. Tests: `backend/tests/test_033_memory_visibility.py`.
- **NCE Code Environment** (`pages/CodeEnvironment.tsx`, `components/CodeEditor.tsx`, `components/TerminalPane.tsx`): CodeMirror 6 editor (languages, highlighting, autocomplete, folding, search, multi-cursor, line numbers, Ctrl+S), file tree CRUD + filter, tabs + dirty indicators, split editor, diagnostics/problems with jump, format, definition/references, real shell terminal (xterm.js + WebSocket auth token), run configs with streamed output/stop/custom command, Python `pdb` debug panel, toolchain detection/policy flags/manual overrides/assistant, AI diff proposal with explicit Apply + Save gating.
- **GFI GitFlow** (`pages/GitFlow.tsx`): Simple/Pro modes + learning glossary, overview/commit/stash, branches (create/switch/delete), compare + merge preview (`git merge-tree`), merge, history (Revert / Reset with backup), file diff/restore/blame, contributors, GitHub PR list/detail with graceful token message, plain-language assistant, inline confirmation preview bar for mutating actions carried out with real git.
- **Pending attachments**: thumbnail cards with kind/size, image zoom lightbox, video/audio preview, file open, per-card remove.
- **Voice**: record-then-transcribe full clip (no streaming WebSocket partials); frozen runtime bundles `faster-whisper-base` (fast default) and `faster-whisper-small` (accuracy option via `STUDIO_WHISPER_MODEL=small`) inside the executable; Vosk remains fallback.

## Evidence
- `docs/evidence/runtime-verification.json` — 18/18 PASS (frozen runtime, 34 MCP tools, `gvei`/`gpci`/`qep` calls, bundled whisper models `base`+`small`).
- `docs/evidence/ui-verification-v4.json` — 20/20 PASS (source + frozen).
- `docs/evidence/ui-verification-v5.json` — 42/42 PASS (source + frozen) with screenshots `docs/screenshots/v5-01..10`.
- Backend targeted tests: `test_031_graph_git_api.py`, `test_032_nce_gfi.py`, `test_033_memory_visibility.py` 12/12 PASS.

## Honest limitations
- LSP/DAP are not bundled: diagnostics use Python AST + lightweight bracket checks for other languages; debugging uses Python `pdb` only; terminal is a line-oriented real shell (no full-screen TUI).
- Voice transcription is verified on the bundled model through backend tests/API and runtime status; microphone capture/UX in the packaged Electron window is exercised only by code/build checks (no physical microphone in automated tests).
- GFI GitHub PR operations are read-only via official REST API and require a token (set in Env Vault); merge/commit operations are local and confirm-gated; no force-push or history rewriting.
- GVEI/GPCI static checks never claim visual/browser verification automatically; GPCI does not execute the game engine itself; QEP enforces behavior through its contracts/ledger/tools and does not intercept an external agent that ignores them.
- Stable mirror `D:\NeuroForge-Studio` (0.3.1 / NeuroForge 0.4.1) was intentionally not modified.
