"""FastAPI application for NeuroForge Studio's local backend."""

from __future__ import annotations

import asyncio
import mimetypes
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .config import Settings
from .store import StudioStore

# Windows registries sometimes map .js to text/plain, which breaks ES modules.
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("application/javascript", ".mjs")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("application/json", ".json")
mimetypes.add_type("font/woff2", ".woff2")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    store = StudioStore(settings)
    settings.ensure_dirs()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        store.bus.bind_loop(asyncio.get_running_loop())
        yield

    app = FastAPI(title="NeuroForge Studio", version=__version__, docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json", lifespan=lifespan)
    app.state.store = store
    app.state.settings = settings

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def token_guard(request: Request, call_next):
        path = request.url.path
        if settings.token and path.startswith("/api/") and path != "/api/health":
            supplied = request.headers.get("x-studio-token") or request.query_params.get("token") or ""
            if supplied != settings.token:
                return JSONResponse({"error": "Unauthorized: a valid Studio session token is required.", "code": "unauthorized"}, status_code=401)
        return await call_next(request)

    @app.exception_handler(KeyError)
    async def key_error_handler(_request: Request, exc: KeyError) -> JSONResponse:
        return JSONResponse({"error": str(exc).strip("'\"") or "Not found", "code": "not_found"}, status_code=404)

    @app.exception_handler(PermissionError)
    async def permission_handler(_request: Request, exc: PermissionError) -> JSONResponse:
        return JSONResponse({"error": str(exc), "code": "permission_denied"}, status_code=403)

    @app.exception_handler(ValueError)
    async def value_error_handler(_request: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse({"error": str(exc), "code": "invalid_request"}, status_code=400)

    @app.exception_handler(RuntimeError)
    async def runtime_error_handler(_request: Request, exc: RuntimeError) -> JSONResponse:
        return JSONResponse({"error": str(exc), "code": "runtime_error"}, status_code=400)

    # ------------------------------------------------------------------ meta
    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "service": "neuroforge-studio", "version": __version__, "neuroforge_version": store.bridge.version(), "token_required": bool(settings.token), "time": _now_iso()}

    @app.get("/api/dashboard")
    def dashboard() -> dict[str, Any]:
        return store.dashboard()

    @app.get("/api/runtime/info")
    def runtime_info() -> dict[str, Any]:
        return store.runtime_info()

    @app.get("/api/plugins")
    def list_plugins() -> list[dict[str, Any]]:
        return store.plugins.list()

    @app.get("/api/tools")
    def list_tools() -> list[dict[str, Any]]:
        return store.tools.list()

    @app.post("/api/tools/{name}/call")
    def call_tool(name: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        if store.tools.get(name) is None:
            raise HTTPException(status_code=404, detail=f"Unknown tool: {name}")
        return {"tool": name, "result": store.tools.call(name, payload)}

    # --------------------------------------------------------------- projects
    @app.get("/api/projects")
    def list_projects() -> list[dict[str, Any]]:
        return store.list_projects()

    @app.post("/api/projects")
    def create_project(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.create_project(payload)

    @app.get("/api/projects/{project_id}")
    def get_project(project_id: str) -> dict[str, Any]:
        return store.get_project(project_id)

    @app.patch("/api/projects/{project_id}")
    def update_project(project_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.update_project(project_id, payload)

    @app.delete("/api/projects/{project_id}")
    def delete_project(project_id: str) -> dict[str, Any]:
        return store.delete_project(project_id)

    @app.get("/api/projects/{project_id}/rooms")
    def list_rooms(project_id: str) -> list[dict[str, Any]]:
        return store.list_rooms(project_id)

    @app.post("/api/projects/{project_id}/rooms")
    def create_room(project_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.create_room(project_id, payload)

    @app.get("/api/projects/{project_id}/timeline")
    def project_timeline(project_id: str, limit: int = 150, type: str | None = None) -> list[dict[str, Any]]:
        store.get_project(project_id)
        return store.list_timeline(project_id=project_id, limit=limit, type=type)

    @app.post("/api/projects/{project_id}/impact")
    def project_impact(project_id: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        return store.project_impact(project_id, payload.get("files") or [], payload.get("symbols") or [], int(payload.get("depth") or 3))

    @app.get("/api/projects/{project_id}/changes")
    def project_changes(project_id: str) -> dict[str, Any]:
        return store.scan_changes(project_id)

    @app.get("/api/projects/{project_id}/snapshots")
    def list_snapshots(project_id: str) -> list[dict[str, Any]]:
        return store.list_snapshots(project_id)

    @app.post("/api/projects/{project_id}/snapshots")
    def create_snapshot(project_id: str, payload: dict[str, Any] = Body(...)) -> list[dict[str, Any]]:
        return store.create_snapshot(project_id, [str(item) for item in (payload.get("paths") or [])], str(payload.get("note") or ""))

    @app.get("/api/projects/{project_id}/approvals")
    def list_approvals(project_id: str) -> list[dict[str, Any]]:
        store.get_project(project_id)
        return store.list_approvals(project_id)

    @app.get("/api/projects/{project_id}/benchmarks")
    def list_benchmarks(project_id: str) -> list[dict[str, Any]]:
        return store.list_benchmarks(project_id)

    @app.post("/api/projects/{project_id}/benchmarks/run")
    def run_benchmark(project_id: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        return store.run_benchmark(project_id, int(payload.get("runs") or 2), str(payload.get("label") or "Studio run"))

    @app.get("/api/projects/{project_id}/memory")
    def list_memory(project_id: str, q: str | None = None) -> list[dict[str, Any]]:
        return store.list_memory(project_id, q)

    @app.post("/api/projects/{project_id}/memory")
    def add_memory(project_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.add_memory(project_id, payload)

    @app.get("/api/projects/{project_id}/tasks")
    def list_tasks(project_id: str) -> list[dict[str, Any]]:
        return store.list_tasks(project_id)

    @app.post("/api/projects/{project_id}/tasks")
    def create_task(project_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.create_task(project_id, payload)

    @app.get("/api/projects/{project_id}/workflows")
    def list_workflows(project_id: str) -> list[dict[str, Any]]:
        return store.list_workflows(project_id)

    @app.post("/api/projects/{project_id}/workflows")
    def create_workflow(project_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.create_workflow(project_id, payload)

    @app.get("/api/projects/{project_id}/export")
    def export_project(project_id: str, full: bool = False) -> dict[str, Any]:
        return store.export_project(project_id, full=full)

    @app.post("/api/projects/import")
    def import_project(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.import_project(payload)

    # ------------------------------------------------------------------ rooms
    @app.get("/api/rooms/{room_id}")
    def get_room(room_id: str) -> dict[str, Any]:
        return store.get_room(room_id)

    @app.patch("/api/rooms/{room_id}")
    def update_room(room_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.update_room(room_id, payload)

    @app.delete("/api/rooms/{room_id}")
    def delete_room(room_id: str) -> dict[str, Any]:
        return store.delete_room(room_id)

    @app.post("/api/rooms/{room_id}/agents")
    def set_room_agents(room_id: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        return store.assign_room_agents(room_id, [str(item) for item in (payload.get("agent_ids") or [])])

    @app.post("/api/rooms/{room_id}/files")
    def link_room_files(room_id: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        return store.link_room_files(room_id, [str(item) for item in (payload.get("files") or [])])

    @app.get("/api/rooms/{room_id}/messages")
    def list_messages(room_id: str, limit: int = 300) -> list[dict[str, Any]]:
        return store.list_messages(room_id, limit)

    @app.post("/api/rooms/{room_id}/messages")
    def post_message(room_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.post_message(room_id, payload)

    @app.get("/api/rooms/{room_id}/projection")
    def room_projection(room_id: str) -> dict[str, Any]:
        return store.project_session(room_id)

    @app.post("/api/rooms/{room_id}/review")
    def review_message(room_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.request_review(room_id, str(payload.get("message_id") or ""), str(payload.get("reviewer_agent_id") or ""), str(payload.get("note") or ""))

    @app.get("/api/rooms/{room_id}/outbound-preview")
    def outbound_preview(room_id: str, limit: int = 10) -> dict[str, Any]:
        return store.outbound_preview(room_id, limit)

    # ----------------------------------------------------------------- agents
    @app.get("/api/agents")
    def list_agents() -> list[dict[str, Any]]:
        return store.list_agents()

    @app.get("/api/agents/tree")
    def agent_tree() -> dict[str, Any]:
        return store.agent_tree()

    @app.post("/api/agents")
    def create_agent(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.create_agent(payload)

    @app.get("/api/agents/{agent_id}")
    def get_agent(agent_id: str) -> dict[str, Any]:
        return store._get_agent(agent_id)

    @app.patch("/api/agents/{agent_id}")
    def update_agent(agent_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.update_agent(agent_id, payload)

    @app.delete("/api/agents/{agent_id}")
    def delete_agent(agent_id: str) -> dict[str, Any]:
        return store.delete_agent(agent_id)

    @app.post("/api/agents/{agent_id}/action")
    def agent_action(agent_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.agent_action(agent_id, str(payload.get("action") or ""))

    @app.post("/api/agents/{agent_id}/message")
    def agent_message(agent_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.agent_message(agent_id, str(payload.get("content") or ""), payload.get("project_id"), payload.get("room_id"))

    @app.get("/api/agents/{agent_id}/subagents")
    def agent_subagents(agent_id: str) -> dict[str, Any]:
        return store.list_subagents(agent_id)

    @app.post("/api/agents/{agent_id}/subagents")
    def register_subagent(agent_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.register_subagent(agent_id, payload)

    # -------------------------------------------------------------- providers
    @app.get("/api/providers")
    def list_providers() -> list[dict[str, Any]]:
        return store.list_providers()

    @app.post("/api/providers")
    def create_provider(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.create_provider(payload)

    @app.get("/api/providers/{provider_id}")
    def get_provider(provider_id: str) -> dict[str, Any]:
        return store.get_provider(provider_id)

    @app.patch("/api/providers/{provider_id}")
    def update_provider(provider_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.update_provider(provider_id, payload)

    @app.delete("/api/providers/{provider_id}")
    def delete_provider(provider_id: str) -> dict[str, Any]:
        return store.delete_provider(provider_id)

    @app.post("/api/providers/{provider_id}/test")
    def test_provider(provider_id: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        return store.test_provider(provider_id, payload.get("api_key"), bool(payload.get("save_key", False)))

    @app.post("/api/providers/{provider_id}/key")
    def set_provider_key(provider_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.set_provider_key(provider_id, str(payload.get("api_key") or ""))

    @app.delete("/api/providers/{provider_id}/key")
    def delete_provider_key(provider_id: str) -> dict[str, Any]:
        return store.delete_provider_key(provider_id)

    @app.get("/api/integrations")
    def integrations() -> dict[str, Any]:
        return store.integrations()

    # ------------------------------------------------------------------ tasks
    @app.patch("/api/tasks/{task_id}")
    def update_task(task_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.update_task(task_id, payload)

    @app.delete("/api/tasks/{task_id}")
    def delete_task(task_id: str) -> dict[str, Any]:
        return store.delete_task(task_id)

    @app.delete("/api/memory/{entry_id}")
    def delete_memory(entry_id: str) -> dict[str, Any]:
        return store.delete_memory(entry_id)

    # -------------------------------------------------------------- workflows
    @app.get("/api/workflows/{workflow_id}")
    def get_workflow(workflow_id: str) -> dict[str, Any]:
        row = store.db.query_one("SELECT * FROM workflows WHERE id = ?", (workflow_id,))
        if not row:
            raise KeyError(f"Workflow not found: {workflow_id}")
        return store._workflow_from_row(row)

    @app.patch("/api/workflows/{workflow_id}")
    def update_workflow(workflow_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.update_workflow(workflow_id, payload)

    @app.delete("/api/workflows/{workflow_id}")
    def delete_workflow(workflow_id: str) -> dict[str, Any]:
        return store.delete_workflow(workflow_id)

    @app.post("/api/workflows/{workflow_id}/run")
    def run_workflow(workflow_id: str) -> dict[str, Any]:
        return store.run_workflow(workflow_id)

    # ------------------------------------------------------- approvals/privacy
    @app.get("/api/timeline")
    def timeline(project_id: str | None = None, limit: int = 150, type: str | None = None) -> list[dict[str, Any]]:
        return store.list_timeline(project_id=project_id, limit=limit, type=type)

    @app.get("/api/approvals")
    def approvals(project_id: str | None = None) -> list[dict[str, Any]]:
        return store.list_approvals(project_id)

    @app.post("/api/approvals")
    def create_approval(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.create_approval(payload)

    @app.post("/api/approvals/{approval_id}/decide")
    def decide_approval(approval_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.decide_approval(approval_id, str(payload.get("decision") or ""), str(payload.get("note") or ""))

    @app.post("/api/snapshots/{snapshot_id}/restore-request")
    def restore_request(snapshot_id: str) -> dict[str, Any]:
        return store.restore_request(snapshot_id)

    @app.post("/api/snapshots/{snapshot_id}/restore")
    def restore_snapshot(snapshot_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.restore_snapshot(snapshot_id, str(payload.get("approval_id") or ""))

    @app.get("/api/audit")
    def audit(limit: int = 100) -> list[dict[str, Any]]:
        return store.audit_log(limit)

    @app.get("/api/privacy")
    def privacy() -> dict[str, Any]:
        return store.privacy_overview()

    @app.get("/api/voice/status")
    def voice_status() -> dict[str, Any]:
        return store.voice_status()

    @app.post("/api/voice/transcribe")
    async def voice_transcribe(file: UploadFile = File(...), provider_id: str = Form(""), language: str = Form("")) -> Any:
        audio = await file.read()
        if not audio:
            raise HTTPException(status_code=400, detail="Empty audio upload.")
        if not provider_id:
            usable = [item for item in store.voice_status()["server_transcription"]["providers"] if item["usable"]]
            if not usable:
                return JSONResponse({"ok": False, "status": "unavailable", "error": "No usable audio transcription provider is configured. Save a provider key and set audio_transcription=true or select a provider explicitly."}, status_code=503)
            provider_id = usable[0]["id"]
        result = store.transcribe(provider_id, audio, file.filename or "recording.webm", language)
        if not result.get("ok") and result.get("status") == "unavailable":
            return JSONResponse(result, status_code=503)
        return result

    # --------------------------------------------------------------- websocket
    @app.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket) -> None:
        if settings.token:
            supplied = websocket.query_params.get("token") or websocket.headers.get("x-studio-token") or ""
            if supplied != settings.token:
                await websocket.close(code=4401)
                return
        await store.bus.connect(websocket)
        try:
            await websocket.send_json({"type": "hello", "payload": {"version": __version__, "neuroforge_version": store.bridge.version()}, "at": _now_iso()})
            while True:
                text = await websocket.receive_text()
                if text == "ping":
                    await websocket.send_json({"type": "pong", "payload": {}, "at": _now_iso()})
        except WebSocketDisconnect:
            pass
        except Exception:
            pass
        finally:
            store.bus.disconnect(websocket)

    # ------------------------------------------------------------------ static
    static_dir = settings.static_dir
    if static_dir and static_dir.is_dir():
        assets_dir = static_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str) -> Any:
            if full_path.startswith("api/") or full_path == "api" or full_path == "ws":
                raise HTTPException(status_code=404, detail="Not found")
            candidate = (static_dir / full_path).resolve()
            if candidate.is_file() and (static_dir in candidate.parents or candidate == static_dir):
                return FileResponse(candidate)
            index = static_dir / "index.html"
            if not index.is_file():
                raise HTTPException(status_code=404, detail="Frontend build not found")
            return FileResponse(index)
    else:

        @app.get("/", include_in_schema=False)
        def root() -> dict[str, Any]:
            return {"service": "NeuroForge Studio backend", "version": __version__, "ui": "Run the Vite frontend or pass --static-dir to serve the built UI.", "health": "/api/health", "docs": "/api/docs"}

    return app


def _now_iso() -> str:
    from .db import now

    return now()
