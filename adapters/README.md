# Adapters and client integration templates

NeuroForge Studio exposes the same bundled NeuroForge engine through:

1. **MCP stdio** (14 tools, unchanged names): OpenCode, Claude Code and Codex
   configs in this folder. In AI Hub, the JSON is generated with the exact
   installed runtime path; the examples here use placeholders.
2. **Local HTTP/WebSocket API** (`http://127.0.0.1:<port>/api/...` + `/ws`) used
   by the Studio UI and available for custom integrations; every call requires
   the per-session token.
3. **Built-in agents** that call real NeuroForge commands automatically.

| Folder | Purpose |
|---|---|
| `opencode/` | MCP config example for OpenCode |
| `claude/` | MCP config example for Claude Code (`mcpServers`) |
| `codex/` | MCP config example for Codex (`mcp_servers`) |
| `openai-compatible/` | OpenAI-compatible `/models`, `/chat/completions`, `/audio/transcriptions` expectations |
| `local-models/` | Ollama / local OpenAI-compatible endpoint example |

The installed runtime path on a default per-user Windows install is:

```text
%LOCALAPPDATA%\Programs\NeuroForge Studio\resources\runtime\neuroforge-studio-runtime.exe
```

If the user chose another install folder, open **Universal AI Hub** inside
Studio and copy the generated configuration from the integration section.
