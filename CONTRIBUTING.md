# Contributing to NeuroForge Studio Beta

Thanks for taking the time to improve NeuroForge Studio Beta. Bug reports, focused fixes, tests and documentation improvements are welcome.

## Development setup

1. Install Python 3.11+ (3.13 recommended), Node.js 22+, npm and Git on Windows 10/11 x64.
2. Clone both repositories next to each other:
   - `https://github.com/parham6464/neuroforge-studio-beta.git`
   - `https://github.com/parham6464/neuroforge-v2.git`
3. Follow [Build from source](README.md#build-from-source) and set `NEUROFORGE_SOURCE` to the NeuroForge v2 checkout.
4. Never commit engine source into this repository. The Studio repo packages NeuroForge at build time from `NEUROFORGE_SOURCE` (or a sibling `..\NeuroForge-v2` checkout).

## Before opening a pull request

- Keep changes focused and preserve existing behavior outside the scope of the fix.
- Add or update a regression test for backend behavior. For UI behavior, add or update a Playwright check in `scripts/` that uses an isolated temporary data folder.
- Run the backend tests, ruff and the relevant browser checks:

```powershell
.\.venv\Scripts\python.exe -m pytest backend\tests -q
.\.venv\Scripts\python.exe -m ruff check backend scripts packaging
python -X utf8 scripts\ui_verify_room_mentions.py
python -X utf8 scripts\ui_verify_room_agents.py
python -X utf8 scripts\ui_verify_run_alerts.py
```

- Do not commit personal absolute paths, machine names, API keys, tokens, local databases, screenshots containing real chats or generated evidence files. Use placeholders such as `<project-path>` and environment variables in scripts.
- Describe what you changed and how you verified it in the pull request. Note anything you could not test.

## Reporting bugs

Open a GitHub issue with steps to reproduce, expected and actual behavior, your Windows version and whether you used the built installer or a source checkout. Redact API keys, tokens, private chat content and local paths from logs and screenshots.

## Code style

- Python: follow the existing FastAPI/Studio module patterns and `ruff` rules in `pyproject.toml`.
- TypeScript/React: keep components typed, reuse `lib/api.ts` helpers and existing CSS classes; run `npm --prefix desktop/frontend run build` (which includes `tsc --noEmit`).
- Keep user-facing copy in the user's language and preserve existing wording unless the change is specifically about that copy.

## License

By contributing, you agree that your contributions are licensed under the repository's MIT License (`LICENSE`).
