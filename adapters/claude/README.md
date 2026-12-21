# Claude Code integration

Add the generated `mcpServers.neuroforge` entry (copy from AI Hub) to your
Claude Code MCP configuration. The bundled runtime serves the same 14
NeuroForge tools over stdio:

```text
<install dir>\resources\runtime\neuroforge-studio-runtime.exe mcp --project <PROJECT_PATH>
```

Claude Code CLI itself can be registered as a Studio agent from AI Hub. Studio
only detects `claude` on PATH until you explicitly configure an execution
command; when missing or unconfigured it reports `unavailable` / nothing run.
