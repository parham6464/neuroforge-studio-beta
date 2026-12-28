# Studio backend

Local-only FastAPI backend for NeuroForge Studio. See the repository root
README for the full product overview.

```powershell
# run from the repository root using the project venv
.\.venv\Scripts\python.exe -m studio_backend serve --port 8765 --token dev-token ^
  --data-dir .\local-data --static-dir .\desktop\frontend\dist ^
  --neuroforge-source ..\NeuroForge-v2
```

Set `PYTHONPATH=backend` (or run from `backend`) when invoking `-m studio_backend`
without installing the package. The frozen runtime executable exposes the same
subcommands (`serve`, `version`, `cli`, `mcp`) and also intercepts
`-m neuroforge ...` so NeuroForge's MCP server can spawn its CLI through the
bundled executable.
