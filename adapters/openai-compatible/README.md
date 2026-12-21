# OpenAI-compatible provider adapter

Add an **OpenAI-compatible API** provider in AI Hub with its base URL (for
example `https://api.openai.com/v1`, a gateway, or a local server).

Expected endpoints:

- `GET {base_url}/models` with optional `Authorization: Bearer <key>` for the
  **Test connection** action and model discovery.
- `POST {base_url}/chat/completions` with `{model, messages, stream:false}` for
  agent replies. Token counts are shown only when the server returns `usage`.
- Optional `POST {base_url}/audio/transcriptions` (multipart `file` + `model` +
  `language`) for Voice Studio when audio transcription is enabled on the
  provider.

API keys are submitted once to the local backend and stored in the OS
credential vault (Windows Credential Manager via DPAPI). The backend reads the
key from the vault when calling the provider; keys never appear in SQLite,
logs, prompts, audit metadata or API responses.
