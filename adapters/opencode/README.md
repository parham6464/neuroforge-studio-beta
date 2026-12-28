# OpenCode integration

OpenCode can use NeuroForge in two ways:

1. **MCP server**: copy the generated JSON from **Universal AI Hub → Use the
   same NeuroForge from OpenCode, Claude Code and Codex** into your OpenCode
   configuration (or merge the `mcp.neuroforge` entry). The command runs the
   bundled `neuroforge-studio-runtime.exe mcp --project <PROJECT_PATH>` and
   exposes the NeuroForge MCP tools over stdio. No Python or repository checkout
   is required on the machine where Studio is installed.
2. **OpenCode CLI as a Studio agent**: Studio detects `opencode` on PATH and
   reports it honestly. To let Studio dispatch room messages to OpenCode,
   configure an explicit command in AI Hub (for example `opencode run {prompt}`);
   without a configured command Studio refuses to fake a session.
