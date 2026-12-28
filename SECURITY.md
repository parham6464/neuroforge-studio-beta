# Security Policy

## Reporting a vulnerability

Please do not report security vulnerabilities in public GitHub issues. Use GitHub's private vulnerability reporting (**Security → Report a vulnerability**) for this repository so the maintainers can investigate before details are public.

Include:

- the affected version or commit;
- a short description of the issue and its impact;
- steps to reproduce or a minimal proof of concept;
- any suggested mitigation.

Please redact API keys, access tokens, passwords and private user data from reports, logs and screenshots.

## Security model

- The Studio backend binds only to `127.0.0.1`. Every `/api/*` route except `/api/health` requires the per-session token; the WebSocket is also token-protected.
- Electron runs with context isolation enabled and Node integration disabled in the renderer. Navigation and new-window requests are restricted.
- API keys, connector credentials and mobile pairing secrets are stored in Windows Credential Manager (DPAPI) through the OS vault, not in SQLite, logs or API responses.
- Agent file writes and terminal commands are path-contained or approval-gated. Remote mobile commands are authenticated per device with replay protection.
- Shell commands requested by an agent require explicit user approval in a clarification card.

## Supported versions

Security fixes are applied to the latest Beta release on `main`. Older pre-release snapshots are not maintained.
