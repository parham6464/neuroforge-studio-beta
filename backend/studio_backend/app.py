"""FastAPI application for NeuroForge Studio Beta's local backend."""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import mimetypes
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import __version__, agent_avatars, vault
from . import gitflow as gfi
from . import integrations as integration_hub
from . import nce as nce_engine
from .config import Settings
from .store import StudioStore
from .terminal import ProjectShell
from .voice import VoiceUnavailable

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
        try:
            store.recover_orphaned_cli_processes()
        except Exception:
            pass
        try:
            yield
        finally:
            try:
                store.shutdown_background_work()
            except Exception:
                pass

    app = FastAPI(title="NeuroForge Studio Beta", version=__version__, docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json", lifespan=lifespan)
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
        return {"status": "ok", "service": "neuroforge-studio-beta", "version": __version__, "neuroforge_version": store.bridge.version(), "token_required": bool(settings.token), "time": _now_iso()}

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

    @app.get("/api/projects/{project_id}/files")
    def list_project_files(project_id: str, limit: int = 250) -> dict[str, Any]:
        project = store.get_project(project_id)
        files = store._list_project_files(project, limit=max(1, min(int(limit), 600)))
        return {"project_id": project_id, "count": len(files), "files": files}

    @app.get("/api/projects/{project_id}/file")
    def read_project_file(project_id: str, path: str) -> dict[str, Any]:
        project, full, rel = store._karen_safe_path(project_id, path)
        if not full.is_file():
            raise HTTPException(status_code=404, detail=f"File not found: {rel}")
        raw = full.read_bytes()
        truncated = len(raw) > 200_000
        text = raw[:200_000].decode("utf-8", "replace")
        return {"project_id": project_id, "path": rel, "size": len(raw), "truncated": truncated, "content": text}

    @app.get("/api/projects/{project_id}/infinity")
    def get_infinity(project_id: str) -> dict[str, Any]:
        return {"run": store.get_infinity(project_id)}

    @app.post("/api/projects/{project_id}/infinity/start")
    def start_infinity(project_id: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        return store.start_infinity(project_id, payload)

    @app.post("/api/projects/{project_id}/infinity/stop")
    def stop_infinity(project_id: str) -> dict[str, Any]:
        return {"run": store.stop_infinity(project_id=project_id)}

    @app.post("/api/projects/{project_id}/infinity/pause")
    def pause_infinity(project_id: str) -> dict[str, Any]:
        return {"run": store.pause_infinity(project_id)}

    @app.post("/api/projects/{project_id}/infinity/resume")
    def resume_infinity(project_id: str) -> dict[str, Any]:
        return store.resume_infinity(project_id)

    @app.get("/api/projects/{project_id}/goal")
    def get_goal(project_id: str) -> dict[str, Any]:
        return {"goal": store.get_goal(project_id)}

    @app.post("/api/projects/{project_id}/goal/start")
    def start_goal(project_id: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        return store.start_goal(project_id, payload)

    @app.post("/api/projects/{project_id}/goal/pause")
    def pause_goal(project_id: str) -> dict[str, Any]:
        return {"goal": store.pause_goal(project_id)}

    @app.post("/api/projects/{project_id}/goal/resume")
    def resume_goal(project_id: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        return store.resume_goal(project_id, options=payload)

    @app.post("/api/projects/{project_id}/goal/stop")
    def stop_goal(project_id: str) -> dict[str, Any]:
        return {"goal": store.stop_goal(project_id)}

    @app.get("/api/goals")
    def list_goals(project_id: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        return store.list_goals(project_id=project_id, limit=limit)

    # ------------------------------------------------------------ cron jobs
    @app.get("/api/schedules")
    def list_schedules(project_id: str | None = None) -> list[dict[str, Any]]:
        return store.list_schedules(project_id=project_id)

    @app.post("/api/schedules")
    def create_schedule(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.create_schedule(payload)

    @app.get("/api/schedules/{job_id}")
    def get_schedule(job_id: str) -> dict[str, Any]:
        return store.get_schedule(job_id)

    @app.patch("/api/schedules/{job_id}")
    def update_schedule(job_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.update_schedule(job_id, payload)

    @app.delete("/api/schedules/{job_id}")
    def delete_schedule(job_id: str) -> dict[str, Any]:
        return store.delete_schedule(job_id)

    @app.post("/api/schedules/{job_id}/run")
    def run_schedule(job_id: str) -> dict[str, Any]:
        return store.run_schedule_now(job_id)

    @app.post("/api/schedules/{job_id}/pause")
    def pause_schedule(job_id: str) -> dict[str, Any]:
        return store.update_schedule(job_id, {"enabled": False})

    @app.post("/api/schedules/{job_id}/resume")
    def resume_schedule(job_id: str) -> dict[str, Any]:
        return store.update_schedule(job_id, {"enabled": True})

    @app.get("/api/projects/{project_id}/rooms")
    def list_rooms(project_id: str) -> list[dict[str, Any]]:
        return store.list_rooms(project_id)

    @app.get("/api/direct-rooms")
    def list_direct_rooms() -> list[dict[str, Any]]:
        return store.list_direct_rooms()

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

    @app.get("/api/projects/{project_id}/graph")
    def project_graph(project_id: str, refresh: bool = False, diff: str = "", max_nodes: int = 300) -> dict[str, Any]:
        return store.project_graph(project_id, refresh=refresh, diff_text=diff, max_nodes=max_nodes)

    @app.get("/api/projects/{project_id}/git")
    def project_git(project_id: str) -> dict[str, Any]:
        return store.project_git(project_id)

    @app.post("/api/projects/{project_id}/git/checkpoint")
    def project_git_checkpoint(project_id: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        return store.project_git_checkpoint(project_id, str(payload.get("message") or ""))

    @app.post("/api/projects/{project_id}/git/restore")
    def project_git_restore(project_id: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        return store.project_git_restore(project_id, str(payload.get("ref") or ""), confirm=bool(payload.get("confirm")), keep_backup=bool(payload.get("keep_backup", True)))

    @app.get("/api/projects/{project_id}/peig")
    def project_peig(project_id: str, request: str = "") -> dict[str, Any]:
        return store.project_peig_audit(project_id, request=request)

    # ------------------------------------------------------------------ NCE (Code Environment: files, editor services, toolchain, run, debug, AI)
    def _nce_project(project_id: str) -> Path:
        return store._project_dir(project_id)

    def _gh_token() -> str:
        try:
            env = store.resolve_env(None)
            token = env.get("GITHUB_TOKEN") or env.get("GH_TOKEN") or ""
            if token:
                return token
            for item in store.list_integrations():
                if item.get("kind") == "github":
                    secret = vault.get_secret(integration_hub.secret_target(str(item.get("id") or ""), "token"))
                    if secret:
                        return secret
        except Exception:
            pass
        return ""

    @app.get("/api/projects/{project_id}/nce/entries")
    def nce_entries(project_id: str, include_hidden: bool = True) -> dict[str, Any]:
        return nce_engine.list_entries(_nce_project(project_id), include_hidden=include_hidden)

    @app.get("/api/projects/{project_id}/nce/file")
    def nce_read_file(project_id: str, path: str) -> dict[str, Any]:
        return nce_engine.read_file(_nce_project(project_id), path)

    @app.put("/api/projects/{project_id}/nce/file")
    def nce_save_file(project_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return nce_engine.save_file(_nce_project(project_id), str(payload.get("path") or ""), str(payload.get("content") if payload.get("content") is not None else ""), expected_mtime=payload.get("expected_mtime"), create=bool(payload.get("create")))

    @app.post("/api/projects/{project_id}/nce/entries")
    def nce_create_entry(project_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return nce_engine.create_entry(_nce_project(project_id), str(payload.get("path") or ""), kind=str(payload.get("kind") or "file"), content=str(payload.get("content") or ""))

    @app.post("/api/projects/{project_id}/nce/rename")
    def nce_rename_entry(project_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return nce_engine.rename_entry(_nce_project(project_id), str(payload.get("from_path") or ""), str(payload.get("to_path") or ""))

    @app.post("/api/projects/{project_id}/nce/delete")
    def nce_delete_entry(project_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return nce_engine.delete_entry(_nce_project(project_id), str(payload.get("path") or ""), confirm=bool(payload.get("confirm")))

    @app.get("/api/projects/{project_id}/nce/search")
    def nce_search(project_id: str, q: str = "", regex: bool = False, case_sensitive: bool = False, include: str = "", limit: int = 200) -> dict[str, Any]:
        return nce_engine.search(_nce_project(project_id), q, regex=regex, case_sensitive=case_sensitive, include=include, limit=max(1, min(int(limit or 200), 500)))

    @app.get("/api/projects/{project_id}/nce/definition")
    def nce_definition(project_id: str, symbol: str = "") -> dict[str, Any]:
        return nce_engine.definition(_nce_project(project_id), symbol)

    @app.get("/api/projects/{project_id}/nce/references")
    def nce_references(project_id: str, symbol: str = "") -> dict[str, Any]:
        return nce_engine.references(_nce_project(project_id), symbol)

    @app.get("/api/projects/{project_id}/nce/intelligence")
    def nce_intelligence(project_id: str, path: str = "") -> dict[str, Any]:
        return nce_engine.intelligence(_nce_project(project_id), path)

    @app.post("/api/projects/{project_id}/nce/diagnostics")
    def nce_diagnostics(project_id: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        content = payload.get("content")
        return nce_engine.diagnostics(_nce_project(project_id), str(payload.get("path") or ""), content=str(content) if content is not None else None)

    @app.post("/api/projects/{project_id}/nce/format")
    def nce_format(project_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return nce_engine.format_code(_nce_project(project_id), str(payload.get("path") or ""), str(payload.get("content") or ""))

    @app.get("/api/projects/{project_id}/nce/toolchain")
    def nce_toolchain(project_id: str, refresh: bool = False) -> dict[str, Any]:
        return nce_engine.discover_toolchain(_nce_project(project_id), refresh=refresh)

    @app.post("/api/projects/{project_id}/nce/toolchain/config")
    def nce_toolchain_config(project_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return nce_engine.save_toolchain_config(_nce_project(project_id), payload)

    @app.post("/api/projects/{project_id}/nce/toolchain/assistant")
    def nce_toolchain_assistant(project_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return nce_engine.toolchain_assistant(_nce_project(project_id), str(payload.get("text") or ""))

    @app.get("/api/projects/{project_id}/nce/run-configs")
    def nce_run_configs(project_id: str) -> dict[str, Any]:
        return nce_engine.run_configs(_nce_project(project_id))

    @app.post("/api/projects/{project_id}/nce/run")
    def nce_run(project_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return nce_engine.run_project(_nce_project(project_id), str(payload.get("run_id") or ""), custom_command=str(payload.get("custom_command") or ""))

    @app.get("/api/projects/{project_id}/nce/run/{run_id}")
    def nce_run_status(project_id: str, run_id: str, from_index: int = 0) -> dict[str, Any]:
        store.get_project(project_id)
        return nce_engine.PROCESSES.status(run_id, from_index=from_index)

    @app.post("/api/projects/{project_id}/nce/run/{run_id}/stop")
    def nce_run_stop(project_id: str, run_id: str) -> dict[str, Any]:
        store.get_project(project_id)
        return nce_engine.PROCESSES.stop(run_id)

    @app.post("/api/projects/{project_id}/nce/debug/start")
    def nce_debug_start(project_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        breakpoints = payload.get("breakpoints") if isinstance(payload.get("breakpoints"), list) else []
        args = payload.get("args") if isinstance(payload.get("args"), list) else []
        return nce_engine.PROCESSES.start_debug(
            _nce_project(project_id), str(payload.get("file") or ""), breakpoints=breakpoints, args=args,
            auto_continue=bool(payload.get("auto_continue", True)), run_id=str(payload.get("run_id") or ""),
            custom_command=str(payload.get("custom_command") or ""),
        )

    @app.post("/api/projects/{project_id}/nce/debug/command")
    def nce_debug_command(project_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        store.get_project(project_id)
        return nce_engine.PROCESSES.debug_command(str(payload.get("session_id") or ""), str(payload.get("command") or ""))

    @app.post("/api/projects/{project_id}/nce/debug/stop")
    def nce_debug_stop(project_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        store.get_project(project_id)
        return nce_engine.PROCESSES.stop_debug(str(payload.get("session_id") or ""))

    @app.post("/api/projects/{project_id}/nce/ai")
    def nce_ai(project_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        store.get_project(project_id)
        return store.nce_ai_edit(project_id, str(payload.get("path") or ""), str(payload.get("content") or ""), str(payload.get("instruction") or ""), mode=str(payload.get("mode") or "edit"), selection=str(payload.get("selection") or ""), language=str(payload.get("language") or "text"))

    @app.websocket("/api/projects/{project_id}/terminal")
    async def nce_terminal(websocket: WebSocket, project_id: str) -> None:
        if settings.token:
            supplied = websocket.query_params.get("token") or websocket.headers.get("x-studio-token") or ""
            if supplied != settings.token:
                await websocket.close(code=4401)
                return
        try:
            project_dir = _nce_project(project_id)
        except Exception:
            await websocket.close(code=4404)
            return
        await websocket.accept()
        try:
            tc = await asyncio.to_thread(nce_engine.discover_toolchain, project_dir)
            python_path = str((tc.get("selected_python") or {}).get("path") or "")
        except Exception:
            python_path = ""
        shell = ProjectShell(project_dir, python_path=python_path)
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

        def emit(payload: dict[str, Any]) -> None:
            try:
                loop.call_soon_threadsafe(queue.put_nowait, payload)
            except Exception:
                pass

        sender_task: asyncio.Task[Any] | None = None

        async def _sender() -> None:
            while True:
                item = await queue.get()
                try:
                    await websocket.send_json(item)
                except Exception:
                    break
                if item.get("type") == "exit":
                    break

        sender_task = asyncio.create_task(_sender())
        try:
            await websocket.send_json({"type": "ready", "cwd": str(project_dir), "shell": "project-shell", "note": "ترمینال واقعی متصل به پوشهٔ پروژه — Ctrl+C دستور در حال اجرا را متوقف می‌کند؛ ls / cd / cat / pwd / clear پشتیبانی می‌شوند."})
            await websocket.send_json({"type": "prompt", "prompt": shell.prompt()})
            while True:
                raw = await websocket.receive_text()
                try:
                    message = json.loads(raw)
                except Exception:
                    message = {"type": "input", "line": raw}
                kind = message.get("type")
                if kind == "input":
                    line = str(message.get("line") or "")
                    if len(line) > 4000:
                        emit({"type": "output", "data": "[command too long]"})
                        emit({"type": "prompt", "prompt": shell.prompt()})
                        continue
                    await asyncio.to_thread(shell.submit, line, emit)
                elif kind == "interrupt":
                    await asyncio.to_thread(shell.interrupt, emit)
                elif kind == "ping":
                    emit({"type": "pong"})
        except WebSocketDisconnect:
            pass
        except Exception:
            pass
        finally:
            shell.close()
            if sender_task is not None:
                sender_task.cancel()
            try:
                await websocket.close()
            except Exception:
                pass

    # ------------------------------------------------------------------ GitFlow Intelligence (GFI)
    @app.get("/api/projects/{project_id}/gitflow")
    def gfi_overview(project_id: str) -> dict[str, Any]:
        return gfi.rich_overview(_nce_project(project_id), github_token=_gh_token())

    @app.post("/api/projects/{project_id}/gitflow/init")
    def gfi_init(project_id: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        return gfi.init_repo(_nce_project(project_id), confirm=bool(payload.get("confirm")))

    @app.post("/api/projects/{project_id}/gitflow/remote")
    def gfi_remote(project_id: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        return gfi.set_remote(_nce_project(project_id), str(payload.get("url") or ""), name=str(payload.get("name") or "origin"), remove=bool(payload.get("remove")))

    @app.post("/api/projects/{project_id}/gitflow/github/create")
    def gfi_github_create(project_id: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        return gfi.github_create_repo(_nce_project(project_id), str(payload.get("name") or ""), token=_gh_token(), private=bool(payload.get("private")), description=str(payload.get("description") or ""))

    @app.get("/api/projects/{project_id}/gitflow/terms")
    def gfi_terms(project_id: str) -> dict[str, Any]:
        store.get_project(project_id)
        return gfi.terms()

    @app.get("/api/projects/{project_id}/gitflow/branches")
    def gfi_branches(project_id: str) -> dict[str, Any]:
        return gfi.branches(_nce_project(project_id))

    @app.post("/api/projects/{project_id}/gitflow/branches")
    def gfi_branch_action(project_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return gfi.branch_action(_nce_project(project_id), str(payload.get("action") or ""), str(payload.get("name") or ""), base=str(payload.get("base") or ""), confirm=bool(payload.get("confirm")), force=bool(payload.get("force")))

    @app.get("/api/projects/{project_id}/gitflow/compare")
    def gfi_compare(project_id: str, base: str = "", head: str = "") -> dict[str, Any]:
        return gfi.compare(_nce_project(project_id), base, head)

    @app.post("/api/projects/{project_id}/gitflow/merge")
    def gfi_merge(project_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return gfi.merge(_nce_project(project_id), str(payload.get("source") or ""), str(payload.get("target") or ""), confirm=bool(payload.get("confirm")), message=str(payload.get("message") or ""))

    @app.get("/api/projects/{project_id}/gitflow/history")
    def gfi_history(project_id: str, limit: int = 30, file: str = "") -> dict[str, Any]:
        return gfi.history(_nce_project(project_id), limit=limit, file=file)

    @app.get("/api/projects/{project_id}/gitflow/blame")
    def gfi_blame(project_id: str, file: str) -> dict[str, Any]:
        return gfi.blame(_nce_project(project_id), file)

    @app.get("/api/projects/{project_id}/gitflow/file-diff")
    def gfi_file_diff(project_id: str, path: str, base: str = "", head: str = "") -> dict[str, Any]:
        return gfi.diff_file(_nce_project(project_id), path, base=base, head=head)

    @app.get("/api/projects/{project_id}/gitflow/contributors")
    def gfi_contributors(project_id: str) -> dict[str, Any]:
        return gfi.contributors_summary(_nce_project(project_id), limit=25)

    @app.get("/api/projects/{project_id}/gitflow/contributor")
    def gfi_contributor(project_id: str, who: str, limit: int = 20) -> dict[str, Any]:
        return gfi.contributor_detail(_nce_project(project_id), who, limit=limit)

    @app.get("/api/projects/{project_id}/gitflow/sync")
    def gfi_sync_preview(project_id: str) -> dict[str, Any]:
        return gfi.sync_preview(_nce_project(project_id))

    @app.post("/api/projects/{project_id}/gitflow/sync")
    def gfi_sync_action(project_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return gfi.sync_action(_nce_project(project_id), str(payload.get("action") or ""), confirm=bool(payload.get("confirm")), remote=str(payload.get("remote") or "origin"))

    @app.get("/api/projects/{project_id}/gitflow/stash")
    def gfi_stash_list(project_id: str) -> dict[str, Any]:
        return gfi.stash_list(_nce_project(project_id))

    @app.post("/api/projects/{project_id}/gitflow/stash")
    def gfi_stash_action(project_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return gfi.stash_action(_nce_project(project_id), str(payload.get("action") or ""), message=str(payload.get("message") or ""), index=int(payload.get("index") or 0), confirm=bool(payload.get("confirm")))

    @app.post("/api/projects/{project_id}/gitflow/commit")
    def gfi_commit(project_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return gfi.commit_action(_nce_project(project_id), str(payload.get("message") or ""), confirm=bool(payload.get("confirm")))

    @app.post("/api/projects/{project_id}/gitflow/recovery")
    def gfi_recovery(project_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return gfi.recovery_action(_nce_project(project_id), str(payload.get("action") or ""), ref=str(payload.get("ref") or ""), path=str(payload.get("path") or ""), confirm=bool(payload.get("confirm")), message=str(payload.get("message") or ""), keep_backup=bool(payload.get("keep_backup", True)))

    @app.post("/api/projects/{project_id}/gitflow/assistant")
    def gfi_assistant(project_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        project_dir = _nce_project(project_id)
        text = str(payload.get("text") or "")
        token = _gh_token()
        result = gfi.assistant(project_dir, text, github_token=token)
        if isinstance(result, dict) and result.get("ok") and result.get("needs_llm"):
            try:
                agent = store._get_agent("agt_karen") or {}
                provider_id = str(agent.get("brain_provider_id") or agent.get("provider_id") or "")
                model = str(agent.get("brain_model") or agent.get("model") or "")
                if not provider_id:
                    for prov in store.list_providers():
                        if prov.get("kind") in {"openai-compatible", "ollama-local", "opencode", "claude-code", "codex"} and (prov.get("models") or (prov.get("config") or {}).get("default_model")):
                            provider_id = str(prov.get("id") or "")
                            model = str((prov.get("config") or {}).get("default_model") or (prov.get("models") or [""])[0])
                            break
                if provider_id and model:
                    overview_data = result.get("result") if isinstance(result.get("result"), dict) else {}
                    state = {k: overview_data.get(k) for k in ("branch", "base_branch", "dirty", "changes_count", "remote_url", "github", "explanation", "upstream") if k in overview_data}
                    system = ("You are the Git assistant inside NeuroForge Studio. Answer the user's Git/GitHub question in the SAME language as the user's message, simply and accurately, in 2-6 short sentences for a non-technical user. Use the repository state JSON below; never invent remotes, credentials or results. If an action is needed, name the GitFlow button/step in one short sentence. No headings.\nRepository state: " + json.dumps(state, ensure_ascii=False)[:1800])
                    llm = store._call_auxiliary_model(provider_id=provider_id, model=model, system=system, user=text[:1500], max_tokens=700, timeout=45, purpose="gitflow_assistant")
                    llm_text = str(llm.get("text") or "").strip() if llm.get("ok") else ""
                    if llm_text:
                        result["simple_answer"] = llm_text
                        result["llm_used"] = True
                        result["llm_model"] = model
            except Exception:
                pass
        return result

    @app.get("/api/projects/{project_id}/gitflow/github/pulls")
    def gfi_github_pulls(project_id: str, state: str = "open", limit: int = 20) -> dict[str, Any]:
        return gfi.github_pulls(_nce_project(project_id), token=_gh_token(), state=state, limit=limit)

    @app.get("/api/projects/{project_id}/gitflow/github/pulls/{number}")
    def gfi_github_pull_detail(project_id: str, number: int) -> dict[str, Any]:
        return gfi.github_pull_detail(_nce_project(project_id), number, token=_gh_token())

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
    def list_memory(project_id: str, q: str | None = None, include_shared: bool = False) -> list[dict[str, Any]]:
        return store.list_memory(project_id, q, include_shared=include_shared)

    @app.get("/api/projects/{project_id}/memory/neuroforge")
    def project_neuroforge_memory(project_id: str, q: str | None = None) -> dict[str, Any]:
        return store.neuroforge_memory(project_id, q or "")

    @app.get("/api/memory/overview")
    def memory_overview(project_id: str | None = None, q: str | None = None) -> dict[str, Any]:
        return store.memory_overview(project_id, q or "")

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
    def list_messages(room_id: str, limit: int = 30, before: str | None = None, include_internal: bool = False, include_subagent: bool = False) -> list[dict[str, Any]]:
        return store.list_messages(room_id, limit=limit, before=before, include_internal=include_internal, include_subagent=include_subagent)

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
    def list_agents(include_internal: bool = False) -> list[dict[str, Any]]:
        return store.list_agents(include_internal=include_internal)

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

    @app.post("/api/agents/{agent_id}/room")
    def ensure_agent_room(agent_id: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        return store.ensure_direct_room(agent_id, payload.get("project_id"))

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
    async def voice_transcribe(file: UploadFile = File(...), provider_id: str = Form(""), language: str = Form(""), hints: str = Form("")) -> Any:
        audio = await file.read()
        if not audio:
            raise HTTPException(status_code=400, detail="Empty audio upload.")
        if provider_id:
            result = store.transcribe(provider_id, audio, file.filename or "recording.webm", language)
            if not result.get("ok") and result.get("status") == "unavailable":
                return JSONResponse(result, status_code=503)
            return result
        # Default path: local offline Vosk STT (no browser speech network dependency).
        try:
            result = store.transcribe_local(audio, filename=file.filename or "recording.wav", language=language or "fa", hints=hints)
        except VoiceUnavailable as exc:
            return JSONResponse({"ok": False, "status": "unavailable", "error": str(exc), "engine": "vosk-local"}, status_code=503)
        return result

    @app.websocket("/api/voice/stream")
    async def voice_stream(websocket: WebSocket) -> None:
        if settings.token:
            supplied = websocket.query_params.get("token") or websocket.headers.get("x-studio-token") or ""
            if supplied != settings.token:
                await websocket.close(code=4401)
                return
        language = websocket.query_params.get("language") or "fa"
        hints = websocket.query_params.get("hints") or ""
        await websocket.accept()
        try:
            session = store.open_voice_stream(language=language, hints=hints)
        except Exception as exc:
            await websocket.send_json({"type": "error", "error": str(exc)})
            await websocket.close(code=1011)
            return
        last_partial = ""
        try:
            while True:
                message = await websocket.receive()
                if message.get("type") == "websocket.disconnect":
                    break
                raw = message.get("bytes")
                text = message.get("text")
                if raw:
                    update = session.accept(raw)
                    partial = str(update.get("text") or "")
                    if partial != last_partial:
                        last_partial = partial
                        await websocket.send_json(update)
                elif text == "end":
                    final = session.final()
                    await websocket.send_json({"type": "final", "text": final, "ok": True, "language": session.language})
                    await websocket.close()
                    return
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            try:
                await websocket.send_json({"type": "error", "error": str(exc)})
            except Exception:
                pass
        try:
            await websocket.close()
        except Exception:
            pass

    @app.post("/api/voice/tts")
    def voice_tts(payload: dict[str, Any] = Body(...)) -> Any:
        text = str(payload.get("text") or "").strip()
        if not text:
            raise HTTPException(status_code=400, detail="Text is required for speech synthesis.")
        language = str(payload.get("language") or "fa")
        voice = str(payload.get("voice") or "")
        concise = bool(payload.get("concise", False))
        emotion = str(payload.get("emotion") or "auto")
        try:
            audio, selected = store.synthesize_speech(text, language=language, voice=voice, concise=concise, emotion=emotion)
        except VoiceUnavailable as exc:
            return JSONResponse({"ok": False, "status": "unavailable", "error": str(exc), "fallback": "browser-speechSynthesis"}, status_code=503)
        return Response(content=audio, media_type="audio/mpeg", headers={"X-Voice-Id": selected, "X-Spoken-Concise": "1" if concise else "0", "X-Voice-Emotion": emotion, "Cache-Control": "no-store"})

    @app.post("/api/voice/prepare")
    def voice_prepare(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        language = str(payload.get("language") or "fa")
        try:
            return store.prepare_voice_model(language)
        except VoiceUnavailable as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=503)  # type: ignore[return-value]

    @app.get("/api/voice/voices")
    def voice_voices() -> dict[str, Any]:
        return {"voices": store.voice_status().get("tts", {}).get("voices", []), "defaults": store.voice_status().get("tts", {}).get("default_voices", {})}

    # ------------------------------------------------------ runs & execution
    @app.get("/api/runs")
    def list_runs(room_id: str | None = None, project_id: str | None = None, status: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
        return store.list_runs(room_id=room_id, project_id=project_id, status=status, limit=limit)

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, Any]:
        return store.get_run(run_id)

    @app.post("/api/runs/{run_id}/cancel")
    def cancel_run(run_id: str) -> dict[str, Any]:
        return store.cancel_run(run_id)

    @app.post("/api/control/stop")
    def control_stop() -> dict[str, Any]:
        return store.cancel_all_runs()

    @app.get("/api/doctor")
    def doctor() -> dict[str, Any]:
        return store.doctor_report()

    @app.get("/api/interactions")
    def list_interactions(room_id: str | None = None, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        return store.list_interactions(room_id=room_id, status=status, limit=limit)

    @app.get("/api/interactions/{interaction_id}")
    def get_interaction(interaction_id: str) -> dict[str, Any]:
        return store._get_interaction(interaction_id)

    @app.post("/api/interactions/{interaction_id}/respond")
    def respond_interaction(interaction_id: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        return store.respond_interaction(interaction_id, response=str(payload.get("response") or ""), decision=str(payload.get("decision") or ""))

    # ------------------------------------------------------------ attachments
    @app.post("/api/rooms/{room_id}/attachments")
    async def upload_attachment(room_id: str, file: UploadFile = File(...)) -> dict[str, Any]:
        data = await file.read()
        if not data:
            raise HTTPException(status_code=400, detail="Empty attachment upload.")
        return store.save_upload(room_id, file.filename or "file", file.content_type or "", data)

    def _attachment_file_response(attachment_id: str, *, force_download: bool) -> Any:
        record = store.get_attachment(attachment_id)
        path = Path(record["path"])
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Attachment file is missing on disk.")
        headers = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
        if force_download:
            headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(str(record['name']), safe='')}"
            return FileResponse(str(path), media_type=record["mime"], headers=headers)
        return FileResponse(str(path), media_type=record["mime"], headers=headers)

    @app.get("/api/attachments/{attachment_id}")
    def get_attachment(attachment_id: str, download: int = 0) -> Any:
        return _attachment_file_response(attachment_id, force_download=bool(download))

    @app.get("/api/attachments/{attachment_id}/download")
    def download_attachment(attachment_id: str) -> Any:
        return _attachment_file_response(attachment_id, force_download=True)

    # -------------------------------------------- providers, Karen & usage
    @app.post("/api/providers/connect")
    def connect_provider(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.connect_provider_auto(payload, use_for_self=bool(payload.get("use_for_self")))

    @app.post("/api/providers/{provider_id}/set-karen")
    def set_provider_as_karen_brain(provider_id: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
        return store.set_karen_brain(provider_id, str(payload.get("model") or ""))

    @app.get("/api/karen")
    def karen_status() -> dict[str, Any]:
        agent = store._get_agent("agt_karen")
        provider, model, reason = store._karen_brain(agent)
        return {"agent": agent, "brain": {"provider_id": (provider or {}).get("id") or "", "provider_name": (provider or {}).get("name") or "", "kind": (provider or {}).get("kind") or "", "model": model, "ready": bool(provider and not reason), "reason": reason}}
    @app.post("/api/karen/brain")
    def set_karen_brain(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.set_karen_brain(str(payload.get("provider_id") or ""), str(payload.get("model") or ""))

    @app.post("/api/karen/plan")
    def karen_turn_plan_preview(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.preview_turn_plan(str(payload.get("room_id") or ""), str(payload.get("content") or ""))

    @app.get("/api/usage")
    def usage(provider_id: str | None = None) -> dict[str, Any]:
        return store.usage_summary(provider_id)

    @app.get("/api/context/usage")
    def context_usage(room_id: str | None = None, provider_id: str | None = None, model: str | None = None) -> dict[str, Any]:
        return store.context_usage(room_id=room_id, provider_id=provider_id, model=model)

    # ------------------------------------------- integrations / connectors
    @app.get("/api/connectors")
    def connectors_catalog() -> dict[str, Any]:
        return store.integration_catalog()

    @app.get("/api/avatars")
    def list_avatars() -> dict[str, Any]:
        return {"avatars": agent_avatars.catalog()}

    @app.get("/api/env")
    def list_env(project_id: str | None = None) -> dict[str, Any]:
        return {"vars": store.list_env_vars(project_id), "vault": vault.status()}

    @app.post("/api/env")
    def save_env(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.set_env_var(
            str(payload.get("key") or ""),
            str(payload.get("value") or ""),
            project_id=str(payload.get("project_id") or ""),
            description=str(payload.get("description") or ""),
            shared=bool(payload.get("shared", True)),
            actor="user",
        )

    @app.post("/api/env/import")
    def import_env(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.import_env_text(
            str(payload.get("text") or ""),
            project_id=str(payload.get("project_id") or ""),
            shared=bool(payload.get("shared", True)),
            actor="user",
        )

    @app.delete("/api/env/{entry_id}")
    def remove_env(entry_id: str) -> dict[str, Any]:
        return store.delete_env_var(entry_id)

    @app.post("/api/connectors")
    def create_connector(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.create_integration(payload)

    @app.patch("/api/connectors/{integration_id}")
    def update_connector(integration_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.update_integration(integration_id, payload)

    @app.delete("/api/connectors/{integration_id}")
    def delete_connector(integration_id: str) -> dict[str, Any]:
        return store.delete_integration(integration_id)

    @app.post("/api/connectors/{integration_id}/test")
    def test_connector(integration_id: str) -> dict[str, Any]:
        return store.test_integration(integration_id)

    @app.post("/api/connectors/{integration_id}/action")
    def connector_action(integration_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.integration_action(integration_id, str(payload.get("action") or ""), payload.get("params") or {})

    # ---------------------------------------------------- reference learning
    @app.get("/api/references")
    def list_references(project_id: str | None = None, agent_id: str | None = None) -> list[dict[str, Any]]:
        return store.list_references(project_id=project_id, agent_id=agent_id)

    @app.post("/api/references")
    async def create_reference(file: UploadFile = File(...), title: str = Form(""), agent_id: str = Form(""), project_id: str = Form("")) -> dict[str, Any]:
        data = await file.read()
        if not data:
            raise HTTPException(status_code=400, detail="Reference file is empty.")
        return store.create_reference(project_id=project_id or None, agent_id=agent_id or None, title=title, filename=file.filename or "reference.txt", mime=file.content_type or "", data=data)

    @app.post("/api/references/folder")
    def create_reference_folder(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.create_reference_folder(
            path=str(payload.get("path") or ""),
            title=str(payload.get("title") or ""),
            project_id=str(payload.get("project_id") or "") or None,
            agent_id=str(payload.get("agent_id") or "") or None,
        )

    @app.get("/api/references/{source_id}")
    def get_reference(source_id: str, chunk_limit: int = 40) -> dict[str, Any]:
        return store.get_reference(source_id, chunk_limit=chunk_limit)

    @app.post("/api/references/{source_id}/reindex")
    def reindex_reference(source_id: str) -> dict[str, Any]:
        return store.reindex_reference(source_id)

    @app.delete("/api/references/{source_id}")
    def delete_reference(source_id: str) -> dict[str, Any]:
        return store.delete_reference(source_id)

    @app.post("/api/references/{source_id}/search")
    def search_reference(source_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return {"results": store.search_reference_chunks(source_id, str(payload.get("query") or ""), int(payload.get("limit") or 5))}

    # ------------------------------------------------------------ mobile PWA
    @app.get("/api/mobile")
    def mobile_info() -> dict[str, Any]:
        return store.mobile_pairing_info()

    @app.post("/api/mobile/pairing")
    def mobile_pairing() -> dict[str, Any]:
        return store.mobile_pairing_info()

    @app.post("/api/mobile/reset")
    def mobile_reset() -> dict[str, Any]:
        return store.rotate_mobile_pairing()

    @app.put("/api/mobile/public-url")
    def mobile_public_url(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return store.set_mobile_public_url(str(payload.get("url") or ""))

    @app.delete("/api/mobile/devices/{device_id}")
    def mobile_revoke(device_id: str) -> dict[str, Any]:
        return store.revoke_mobile_device(device_id)

    # ------------------------------------------------------- settings & browser
    @app.get("/api/settings")
    def get_settings() -> dict[str, Any]:
        settings_payload = store.list_settings()
        settings_payload.setdefault("memory_mode", True)
        settings_payload.setdefault("mobile_public_url", "")
        settings_payload.setdefault("workspace_root", "")
        settings_payload.setdefault("ui_language", "")
        return settings_payload

    @app.patch("/api/settings")
    def patch_settings(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        if "mobile_public_url" in payload:
            store.set_mobile_public_url(str(payload.get("mobile_public_url") or ""))
        if "memory_mode" in payload:
            store.set_setting("memory_mode", bool(payload["memory_mode"]))
            store.emit("settings.changed", {"memory_mode": bool(payload["memory_mode"])})
        if "workspace_root" in payload:
            store.set_setting("workspace_root", str(payload.get("workspace_root") or ""))
        if "faith_love_layer" in payload:
            store.set_setting("faith_love_layer", bool(payload["faith_love_layer"]))
        if "ui_language" in payload:
            lang = str(payload.get("ui_language") or "").strip().lower()
            if lang not in {"fa", "en", "ru", "tr", "hi", "ar"}:
                raise ValueError("ui_language must be one of fa, en, ru, tr, hi, ar")
            store.set_setting("ui_language", lang)
            store.emit("settings.changed", {"ui_language": lang})
        return get_settings()

    @app.post("/api/browser/screenshots")
    def save_browser_screenshot(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        data_url = str(payload.get("data_url") or "")
        if not data_url.startswith("data:image/png;base64,"):
            raise HTTPException(status_code=400, detail="A PNG data URL is required.")
        try:
            raw = base64.b64decode(data_url.split(",", 1)[1], validate=True)
        except (binascii.Error, ValueError) as exc:
            raise HTTPException(status_code=400, detail="Invalid screenshot data.") from exc
        target_dir = settings.data_dir / "browser-screenshots"
        target_dir.mkdir(parents=True, exist_ok=True)
        name = f"browser-{int(time.time())}.png"
        target = target_dir / name
        target.write_bytes(raw)
        store._audit(provider_id=None, provider_name="studio-browser", metadata={"kind": "browser_screenshot", "bytes": len(raw), "url": str(payload.get("url") or "")[:300], "path": str(target)})
        return {"ok": True, "path": str(target), "bytes": len(raw), "name": name}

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
            if full_path == "mobile" or full_path.startswith("mobile/"):
                mobile_dir = (static_dir / "mobile").resolve()
                rel = full_path[len("mobile"):].lstrip("/")
                if mobile_dir.is_dir():
                    target = (mobile_dir / rel).resolve() if rel else mobile_dir / "index.html"
                    if target.is_dir():
                        target = target / "index.html"
                    if target.is_file() and (mobile_dir in target.parents or target == mobile_dir):
                        return FileResponse(target)
                    raise HTTPException(status_code=404, detail="Mobile asset not found")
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
            return {"service": "NeuroForge Studio Beta backend", "version": __version__, "ui": "Run the Vite frontend or pass --static-dir to serve the built UI.", "health": "/api/health", "docs": "/api/docs"}

    return app


def _now_iso() -> str:
    from .db import now

    return now()
