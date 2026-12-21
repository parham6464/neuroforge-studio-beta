# Codex integration

Use the generated `mcp_servers.neuroforge` entry as an MCP server in Codex
configuration:

```powershell
<install dir>\resources\runtime\neuroforge-studio-runtime.exe mcp --project <PROJECT_PATH>
```

This exposes the unchanged 14 NeuroForge tools over stdio and runs completely
from the installed Studio runtime. Codex CLI can also be added as a Studio
agent from AI Hub; Studio checks `codex --version` and only dispatches when an
execution command is explicitly configured.
