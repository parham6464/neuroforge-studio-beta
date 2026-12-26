"""Studio CLI: drive the real app (same code, same HTTP/WebSocket API) from a terminal.

The CLI never re-implements app logic. It starts the real FastAPI application in-process on a free
loopback port with an isolated data directory (or attaches to a running app with ``--url``/``--token``)
and talks to it exactly like the desktop UI does, so every command exercises the same routes, planner,
executor, runs and events that a user gets in the app.

Examples::

    python -m studio_backend studio status
    python -m studio_backend studio --data-dir C:\\temp\\studio-cli project create --name Demo --path C:\\temp\\demo
    python -m studio_backend studio chat <room_id> "یه پروژه بساز تو درایو D" --wait 180
    python -m studio_backend studio scenario
"""

from __future__ import annotations

import argparse
import json
import os
import re
import socket
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

TOKEN_HEADER = "x-studio-token"
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
TERMINAL_RUN_STATES = {"completed", "failed", "cancelled", "waiting_input"}


class ApiError(RuntimeError):
    def __init__(self, status: int, payload: Any) -> None:
        self.status = status
        self.payload = payload
        text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
        super().__init__(f"HTTP {status}: {text[:600]}")

    @property
    def message(self) -> str:
        if isinstance(self.payload, dict):
            return str(self.payload.get("error") or self.payload.get("detail") or self.payload)
        return str(self.payload)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", str(text or ""))


class ServerHandle:
    """Run the real Studio backend in-process on a loopback port."""

    def __init__(self, data_dir: str | Path, token: str = "studio-cli-token", *, host: str = "127.0.0.1", port: int = 0, neuroforge_source: str | Path | None = None) -> None:
        self.data_dir = Path(data_dir).expanduser()
        self.token = token
        self.host = host
        self.port = port or _free_port()
        self.neuroforge_source = Path(neuroforge_source) if neuroforge_source else None
        self._server: Any = None
        self._thread: threading.Thread | None = None
        self._store: Any = None

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def start(self, timeout: float = 90.0) -> ServerHandle:
        os.environ.setdefault("STUDIO_VOICE_AUTO_DOWNLOAD", "0")
        os.environ.setdefault("STUDIO_REMOTE_DISABLE", "1")
        import uvicorn

        from .app import create_app
        from .config import Settings

        self.data_dir.mkdir(parents=True, exist_ok=True)
        settings = Settings(data_dir=self.data_dir, token=self.token, host=self.host, port=self.port, neuroforge_source=self.neuroforge_source)
        app = create_app(settings)
        self._store = app.state.store
        config = uvicorn.Config(app, host=self.host, port=self.port, log_level="warning", access_log=False)
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._server.run, name="studio-cli-server", daemon=True)
        self._thread.start()
        client = StudioClient(self.base_url, self.token)
        deadline = time.time() + timeout
        last_error: Exception | None = None
        while time.time() < deadline:
            if not self._thread.is_alive():
                raise RuntimeError("Studio backend stopped while starting.")
            try:
                client.request("GET", "/api/health", timeout=3)
                return self
            except Exception as exc:  # noqa: BLE001 - the server is still booting
                last_error = exc
                time.sleep(0.2)
        raise RuntimeError(f"Studio backend did not become healthy in {timeout:.0f}s: {last_error}")

    def stop(self) -> None:
        try:
            if self._store is not None:
                self._store._scheduler_stop.set()
        except Exception:
            pass
        try:
            if self._server is not None:
                self._server.should_exit = True
        except Exception:
            pass
        if self._thread is not None:
            self._thread.join(timeout=20)
        self._thread = None
        self._server = None

    def __enter__(self) -> ServerHandle:
        return self.start()

    def __exit__(self, *_exc: Any) -> None:
        self.stop()


class StudioClient:
    """Minimal HTTP/WebSocket client for the Studio API (stdlib + the app's own websockets dependency)."""

    def __init__(self, base_url: str, token: str = "") -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token

    def request(self, method: str, path: str, data: Any = None, params: dict[str, Any] | None = None, timeout: float = 180.0) -> Any:
        url = f"{self.base_url}{path if path.startswith('/') else '/' + path}"
        if params:
            clean = {key: value for key, value in params.items() if value is not None}
            if clean:
                url += "?" + urllib.parse.urlencode(clean)
        body = None if data is None else json.dumps(data, ensure_ascii=False).encode("utf-8")
        headers = {"Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if self.token:
            headers[TOKEN_HEADER] = self.token
        request = urllib.request.Request(url, data=body, method=method.upper(), headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - loopback only
                raw = response.read()
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                payload = json.loads(raw.decode("utf-8", "replace")) if raw else {}
            except json.JSONDecodeError:
                payload = raw.decode("utf-8", "replace")
            raise ApiError(exc.code, payload) from exc
        if not raw:
            return None
        try:
            return json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            return raw.decode("utf-8", "replace")

    # ------------------------------------------------------------- websockets
    def _ws_url(self, path: str) -> str:
        base = self.base_url.replace("https://", "wss://").replace("http://", "ws://")
        joiner = "&" if "?" in path else "?"
        return f"{base}{path}{joiner}token={urllib.parse.quote(self.token)}" if self.token else f"{base}{path}"

    def ws_events(self, seconds: float = 10.0, on_event: Callable[[dict[str, Any]], None] | None = None) -> list[dict[str, Any]]:
        from websockets.sync.client import connect

        collected: list[dict[str, Any]] = []
        deadline = time.time() + max(0.5, float(seconds))
        with connect(self._ws_url("/ws"), open_timeout=15) as ws:
            while True:
                remaining = deadline - time.time()
                if remaining <= 0:
                    break
                try:
                    raw = ws.recv(timeout=remaining)
                except TimeoutError:
                    break
                try:
                    event = json.loads(raw)
                except (TypeError, json.JSONDecodeError):
                    continue
                collected.append(event)
                if on_event is not None:
                    on_event(event)
        return collected

    def ws_terminal(self, project_id: str, commands: Iterable[str], timeout: float = 30.0) -> dict[str, Any]:
        from websockets.sync.client import connect

        output: list[str] = []
        ready: dict[str, Any] = {}
        exit_code: int | None = None
        exited = False
        with connect(self._ws_url(f"/api/projects/{project_id}/terminal"), open_timeout=15) as ws:
            def read_until_prompt(limit: float) -> None:
                nonlocal exit_code, exited
                end = time.time() + limit
                while True:
                    remaining = end - time.time()
                    if remaining <= 0:
                        raise TimeoutError("terminal did not return a prompt in time")
                    try:
                        raw = ws.recv(timeout=remaining)
                    except TimeoutError:
                        raise TimeoutError("terminal did not return a prompt in time") from None
                    try:
                        item = json.loads(raw)
                    except (TypeError, json.JSONDecodeError):
                        continue
                    kind = item.get("type")
                    if kind == "ready":
                        ready.update(item)
                    elif kind == "output":
                        output.append(_strip_ansi(str(item.get("data") or "")))
                    elif kind == "prompt":
                        if item.get("exit_code") is not None:
                            exit_code = int(item["exit_code"])
                        return
                    elif kind == "exit":
                        exited = True
                        return

            read_until_prompt(timeout)
            for command in commands:
                ws.send(json.dumps({"type": "input", "line": str(command)}))
                read_until_prompt(timeout)
                if exited:
                    break
        return {"ready": ready, "output": output, "exit_code": exit_code, "exited": exited}


# ---------------------------------------------------------------------- output helpers
def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


def _table(rows: list[dict[str, Any]], columns: list[tuple[str, str]]) -> list[str]:
    if not rows:
        return ["(none)"]
    widths = [max(len(title), *(len(str(row.get(key, "") or "")) for row in rows)) for title, key in columns]
    lines = ["  ".join(title.ljust(widths[index]) for index, (title, _key) in enumerate(columns))]
    lines.append("  ".join("-" * width for width in widths))
    for row in rows:
        lines.append("  ".join(str(row.get(key, "") if row.get(key) is not None else "").ljust(widths[index]) for index, (_title, key) in enumerate(columns)))
    return lines


class Context:
    def __init__(self, client: StudioClient, emit: Callable[[str], None], json_mode: bool) -> None:
        self.client = client
        self.emit = emit
        self.json_mode = json_mode

    def show(self, value: Any, lines: Callable[[Any], list[str]]) -> int:
        if self.json_mode:
            self.emit(_dump(value))
        else:
            for line in lines(value):
                self.emit(line)
        return 0

    def resolve_project(self, ref: str) -> dict[str, Any]:
        projects = self.client.request("GET", "/api/projects")
        for project in projects:
            if project["id"] == ref:
                return project
        lowered = ref.strip().lower()
        matches = [project for project in projects if str(project.get("name") or "").strip().lower() == lowered]
        if not matches:
            matches = [project for project in projects if lowered in str(project.get("name") or "").lower()]
        if len(matches) != 1:
            raise ApiError(404, {"error": f"Project not found or ambiguous: {ref}"})
        return matches[0]

    def resolve_agent(self, ref: str) -> dict[str, Any]:
        agents = self.client.request("GET", "/api/agents", params={"include_internal": True})
        for agent in agents:
            if agent["id"] == ref:
                return agent
        lowered = ref.strip().lower()
        matches = [agent for agent in agents if str(agent.get("name") or "").strip().lower() == lowered]
        if len(matches) != 1:
            raise ApiError(404, {"error": f"Agent not found or ambiguous: {ref}"})
        return matches[0]


# ---------------------------------------------------------------------- command handlers
def cmd_status(args: argparse.Namespace, ctx: Context) -> int:
    health = ctx.client.request("GET", "/api/health")
    info = ctx.client.request("GET", "/api/runtime/info")
    payload = {"health": health, "runtime": info}
    return ctx.show(payload, lambda _v: [
        f"status: {health.get('status')} · studio {health.get('version')} · engine {health.get('neuroforge_version')}",
        f"runtime: {(info.get('runtime') or {}).get('mode', 'source')} · python {(info.get('python') or {}).get('version', '') if isinstance(info.get('python'), dict) else ''}".rstrip(" ·"),
    ])


def cmd_doctor(args: argparse.Namespace, ctx: Context) -> int:
    report = ctx.client.request("GET", "/api/doctor")
    return ctx.show(report, lambda v: [f"{key}: {json.dumps(value, ensure_ascii=False)[:300]}" for key, value in (v or {}).items()])


def cmd_projects(args: argparse.Namespace, ctx: Context) -> int:
    projects = ctx.client.request("GET", "/api/projects")
    return ctx.show(projects, lambda rows: _table(rows, [("id", "id"), ("name", "name"), ("rooms", "room_count"), ("path", "path")]))


def cmd_project_create(args: argparse.Namespace, ctx: Context) -> int:
    payload = {"name": args.name, "path": args.path}
    if args.description:
        payload["description"] = args.description
    if args.category:
        payload["category"] = args.category
    project = ctx.client.request("POST", "/api/projects", payload)
    return ctx.show(project, lambda p: [f"created {p['id']} · {p['name']} · {p['path']}"])


def cmd_project_rename(args: argparse.Namespace, ctx: Context) -> int:
    project = ctx.resolve_project(args.ref)
    updated = ctx.client.request("PATCH", f"/api/projects/{project['id']}", {"name": args.new_name})
    return ctx.show(updated, lambda p: [f"renamed {p['id']} · {project['name']} -> {p['name']}"])


def cmd_project_update(args: argparse.Namespace, ctx: Context) -> int:
    project = ctx.resolve_project(args.ref)
    payload = {key: value for key, value in (("name", args.name), ("description", args.description), ("category", args.category)) if value}
    updated = ctx.client.request("PATCH", f"/api/projects/{project['id']}", payload)
    return ctx.show(updated, lambda p: [f"updated {p['id']} · {p['name']}"])


def cmd_project_delete(args: argparse.Namespace, ctx: Context) -> int:
    project = ctx.resolve_project(args.ref)
    result = ctx.client.request("DELETE", f"/api/projects/{project['id']}")
    return ctx.show(result, lambda _r: [f"deleted {project['id']} · {project['name']} (files on disk untouched)"])


def cmd_rooms(args: argparse.Namespace, ctx: Context) -> int:
    if args.project:
        projects = [ctx.resolve_project(args.project)]
    else:
        projects = ctx.client.request("GET", "/api/projects")
    rows: list[dict[str, Any]] = []
    for project in projects:
        for room in ctx.client.request("GET", f"/api/projects/{project['id']}/rooms"):
            rows.append({**room, "project_name": project["name"], "agents": ", ".join(agent["name"] for agent in room.get("agents") or [])})
    return ctx.show(rows, lambda items: _table(items, [("id", "id"), ("project", "project_name"), ("name", "name"), ("kind", "kind"), ("category", "category"), ("agents", "agents")]))


def cmd_room_create(args: argparse.Namespace, ctx: Context) -> int:
    project = ctx.resolve_project(args.project)
    payload: dict[str, Any] = {"name": args.name, "kind": args.kind, "category": args.category}
    if args.agents:
        payload["agent_ids"] = [item.strip() for item in args.agents.split(",") if item.strip()]
    if args.description:
        payload["description"] = args.description
    room = ctx.client.request("POST", f"/api/projects/{project['id']}/rooms", payload)
    return ctx.show(room, lambda r: [f"created {r['id']} · {r['name']} in {project['name']}"])


def cmd_room_show(args: argparse.Namespace, ctx: Context) -> int:
    messages = ctx.client.request("GET", f"/api/rooms/{args.room_id}/messages", params={"limit": args.limit})
    return ctx.show(messages, lambda items: [f"[{item.get('created_at', '')}] {item.get('sender_name')} ({item.get('kind')}): {str(item.get('content') or '')[:500]}" for item in items] or ["(no messages)"])


def cmd_room_update(args: argparse.Namespace, ctx: Context) -> int:
    payload = {key: value for key, value in (("name", args.name), ("category", args.category), ("description", args.description), ("kind", args.kind)) if value}
    room = ctx.client.request("PATCH", f"/api/rooms/{args.room_id}", payload)
    return ctx.show(room, lambda r: [f"updated {r['id']} · {r['name']}"])


def cmd_room_delete(args: argparse.Namespace, ctx: Context) -> int:
    result = ctx.client.request("DELETE", f"/api/rooms/{args.room_id}")
    return ctx.show(result, lambda _r: [f"deleted {args.room_id}"])


def cmd_agents(args: argparse.Namespace, ctx: Context) -> int:
    agents = ctx.client.request("GET", "/api/agents", params={"include_internal": args.internal})
    return ctx.show(agents, lambda rows: _table(rows, [("id", "id"), ("name", "name"), ("role", "role"), ("engine", "engine"), ("model", "model"), ("status", "status")]))


def cmd_agent_create(args: argparse.Namespace, ctx: Context) -> int:
    payload: dict[str, Any] = {"name": args.name, "role": args.role}
    if args.provider:
        payload["provider_id"] = args.provider
    if args.model:
        payload["model"] = args.model
    if args.instruction:
        payload["config"] = {"instruction": args.instruction, "created_by": "cli"}
    agent = ctx.client.request("POST", "/api/agents", payload)
    return ctx.show(agent, lambda a: [f"created {a['id']} · {a['name']} ({a.get('role')}) · {a.get('engine')}/{a.get('model')}"])


def cmd_agent_message(args: argparse.Namespace, ctx: Context) -> int:
    agent = ctx.resolve_agent(args.ref)
    result = ctx.client.request("POST", f"/api/agents/{agent['id']}/message", {"content": args.text})
    return ctx.show(result, lambda r: [f"sent to {agent['name']} in room {r['room']['id']} ({r['room']['name']}) · message {r['message']['id']}"])


def cmd_agent_room(args: argparse.Namespace, ctx: Context) -> int:
    agent = ctx.resolve_agent(args.ref)
    room = ctx.client.request("POST", f"/api/agents/{agent['id']}/room", {})
    return ctx.show(room, lambda r: [f"{agent['name']} personal chat: {r['id']} · {r['name']}"])


def cmd_direct_rooms(args: argparse.Namespace, ctx: Context) -> int:
    rooms = ctx.client.request("GET", "/api/direct-rooms")
    return ctx.show(rooms, lambda rows: _table(rows, [("id", "id"), ("name", "name"), ("agents", "agents"), ("messages", "message_count")]))


def _wait_for_run(ctx: Context, room_id: str, message_id: str, wait: float) -> dict[str, Any] | None:
    deadline = time.time() + max(1.0, wait)
    run: dict[str, Any] | None = None
    while time.time() < deadline:
        runs = ctx.client.request("GET", "/api/runs", params={"room_id": room_id, "limit": 40})
        run = next((item for item in runs if item.get("trigger_message_id") == message_id), None)
        if run and str(run.get("status")) in TERMINAL_RUN_STATES:
            return run
        time.sleep(0.4)
    return run


def cmd_chat(args: argparse.Namespace, ctx: Context) -> int:
    payload: dict[str, Any] = {"content": args.text}
    if args.recipient:
        payload["recipient_id"] = args.recipient
    sent = ctx.client.request("POST", f"/api/rooms/{args.room_id}/messages", payload)
    run = _wait_for_run(ctx, args.room_id, sent["id"], args.wait)
    messages = ctx.client.request("GET", f"/api/rooms/{args.room_id}/messages", params={"limit": 200})
    ids = [item["id"] for item in messages]
    new_messages = messages[ids.index(sent["id"]) + 1:] if sent["id"] in ids else messages[-10:]
    interactions = ctx.client.request("GET", "/api/interactions", params={"room_id": args.room_id, "status": "waiting", "limit": 20})
    report = {
        "room_id": args.room_id,
        "message_id": sent["id"],
        "run": run,
        "turn_plan": ((run or {}).get("meta") or {}).get("karen_turn_plan"),
        "messages": new_messages,
        "interactions": interactions,
    }

    def lines(value: dict[str, Any]) -> list[str]:
        out = [f"you: {args.text}"]
        run_value = value.get("run") or {}
        if run_value:
            out.append(f"run {run_value.get('id')} · {run_value.get('status')} · {run_value.get('progress')}% · {str(run_value.get('summary') or '')[:160]}")
            plan = value.get("turn_plan")
            if plan:
                out.append(f"turn plan: mode={plan.get('mode')} actions={[item.get('action') for item in plan.get('actions') or []]} model={plan.get('model')}")
            for task in run_value.get("tasks") or []:
                out.append(f"  task {task.get('status'):<12} {str(task.get('title') or '')[:60]} · {str(task.get('detail') or '')[:80]}")
        for item in value.get("messages") or []:
            artifact = item.get("artifact") or {}
            out.append(f"{item.get('sender_name')} ({item.get('kind')}{', ' + str(artifact.get('action')) if artifact.get('action') else ''}): {str(item.get('content') or '')[:700]}")
        for item in value.get("interactions") or []:
            out.append(f"waiting {item.get('kind')} {item.get('id')}: {str(item.get('prompt') or '')[:300]}")
        return out

    ctx.show(report, lines)
    if run is None:
        return 2
    return 0 if str(run.get("status")) in TERMINAL_RUN_STATES else 2


def cmd_runs(args: argparse.Namespace, ctx: Context) -> int:
    params: dict[str, Any] = {"limit": args.limit}
    if args.room:
        params["room_id"] = args.room
    if args.project:
        params["project_id"] = ctx.resolve_project(args.project)["id"]
    if args.status:
        params["status"] = args.status
    runs = ctx.client.request("GET", "/api/runs", params=params)
    return ctx.show(runs, lambda rows: _table(rows, [("id", "id"), ("status", "status"), ("progress", "progress"), ("room", "room_id"), ("title", "title")]))


def cmd_run_show(args: argparse.Namespace, ctx: Context) -> int:
    run = ctx.client.request("GET", f"/api/runs/{args.run_id}")
    return ctx.show(run, lambda r: [f"{r['id']} · {r['status']} · {r['progress']}% · {r.get('summary')}"] + [f"  {t.get('status'):<12} {t.get('title')} · {str(t.get('detail') or '')[:100]}" for t in r.get("tasks") or []])


def cmd_run_cancel(args: argparse.Namespace, ctx: Context) -> int:
    result = ctx.client.request("POST", f"/api/runs/{args.run_id}/cancel", {})
    return ctx.show(result, lambda r: [f"cancelled {args.run_id}: {json.dumps(r, ensure_ascii=False)[:300]}"])


def cmd_stop(args: argparse.Namespace, ctx: Context) -> int:
    result = ctx.client.request("POST", "/api/control/stop", {})
    return ctx.show(result, lambda r: [f"stopped: {json.dumps(r, ensure_ascii=False)[:300]}"])


def cmd_interactions(args: argparse.Namespace, ctx: Context) -> int:
    params: dict[str, Any] = {"limit": args.limit}
    if args.room:
        params["room_id"] = args.room
    if args.status:
        params["status"] = args.status
    items = ctx.client.request("GET", "/api/interactions", params=params)
    return ctx.show(items, lambda rows: _table(rows, [("id", "id"), ("kind", "kind"), ("status", "status"), ("room", "room_id"), ("title", "title")]))


def cmd_interact(args: argparse.Namespace, ctx: Context) -> int:
    payload: dict[str, Any] = {}
    if args.approve:
        payload["decision"] = "approve"
    elif args.deny:
        payload["decision"] = "deny"
    if args.answer is not None:
        payload["response"] = args.answer
    result = ctx.client.request("POST", f"/api/interactions/{args.interaction_id}/respond", payload)
    return ctx.show(result, lambda r: [f"interaction {args.interaction_id}: {json.dumps(r, ensure_ascii=False)[:400]}"])


def cmd_events(args: argparse.Namespace, ctx: Context) -> int:
    wanted = {item.strip() for item in (args.types or "").split(",") if item.strip()}

    def on_event(event: dict[str, Any]) -> None:
        if wanted and event.get("type") not in wanted:
            return
        ctx.emit(json.dumps(event, ensure_ascii=False))

    collected = ctx.client.ws_events(args.seconds, on_event)
    if ctx.json_mode:
        ctx.emit(_dump(collected))
    return 0


def cmd_terminal(args: argparse.Namespace, ctx: Context) -> int:
    project = ctx.resolve_project(args.ref)
    result = ctx.client.ws_terminal(project["id"], args.cmd or [], timeout=args.cmd_timeout)
    return ctx.show(result, lambda r: [f"cwd: {(r.get('ready') or {}).get('cwd', '')}"] + list(r.get("output") or []))


def cmd_files(args: argparse.Namespace, ctx: Context) -> int:
    project = ctx.resolve_project(args.ref)
    result = ctx.client.request("GET", f"/api/projects/{project['id']}/files", params={"limit": args.limit})
    return ctx.show(result, lambda r: _table(r.get("files") or [], [("path", "path"), ("size", "size"), ("dir", "dir")]))


def cmd_file_read(args: argparse.Namespace, ctx: Context) -> int:
    project = ctx.resolve_project(args.ref)
    result = ctx.client.request("GET", f"/api/projects/{project['id']}/file", params={"path": args.path})
    return ctx.show(result, lambda r: [str(r.get("content") if isinstance(r, dict) else r)])


def cmd_memory(args: argparse.Namespace, ctx: Context) -> int:
    project = ctx.resolve_project(args.ref)
    if args.add:
        entry = ctx.client.request("POST", f"/api/projects/{project['id']}/memory", {"title": args.title or "CLI note", "content": args.add, "kind": "note"})
        return ctx.show(entry, lambda e: [f"saved memory {e.get('id')} · {e.get('title')}"])
    entries = ctx.client.request("GET", f"/api/projects/{project['id']}/memory")
    return ctx.show(entries, lambda rows: _table(rows, [("id", "id"), ("kind", "kind"), ("title", "title")]))


def cmd_tasks(args: argparse.Namespace, ctx: Context) -> int:
    project = ctx.resolve_project(args.ref)
    if args.create:
        task = ctx.client.request("POST", f"/api/projects/{project['id']}/tasks", {"title": args.create, "description": args.description or "", "status": args.status or "backlog", "priority": args.priority or "normal"})
        return ctx.show(task, lambda t: [f"created task {t.get('id')} · {t.get('title')}"])
    tasks = ctx.client.request("GET", f"/api/projects/{project['id']}/tasks")
    return ctx.show(tasks, lambda rows: _table(rows, [("id", "id"), ("status", "status"), ("priority", "priority"), ("title", "title")]))


def cmd_task_update(args: argparse.Namespace, ctx: Context) -> int:
    payload = {key: value for key, value in (("title", args.title), ("status", args.status), ("priority", args.priority), ("description", args.description)) if value}
    task = ctx.client.request("PATCH", f"/api/tasks/{args.task_id}", payload)
    return ctx.show(task, lambda t: [f"updated task {t.get('id')} · {t.get('status')} · {t.get('title')}"])


def cmd_schedules(args: argparse.Namespace, ctx: Context) -> int:
    jobs = ctx.client.request("GET", "/api/schedules")
    return ctx.show(jobs, lambda rows: _table(rows, [("id", "id"), ("name", "name"), ("enabled", "enabled"), ("schedule", "schedule_label"), ("next", "next_run_at")]))


def cmd_schedule_create(args: argparse.Namespace, ctx: Context) -> int:
    project = ctx.resolve_project(args.project)
    payload: dict[str, Any] = {"prompt": args.prompt, "project_id": project["id"], "schedule_kind": args.kind, "agent_id": "agt_karen"}
    if args.name:
        payload["name"] = args.name
    if args.kind == "interval":
        payload["interval_seconds"] = args.interval_seconds
    if args.kind == "daily":
        payload["time_of_day"] = args.time_of_day
    job = ctx.client.request("POST", "/api/schedules", payload)
    return ctx.show(job, lambda j: [f"created schedule {j.get('id')} · {j.get('name')} · {j.get('schedule_label')}"])


def cmd_schedule_action(args: argparse.Namespace, ctx: Context) -> int:
    path = {"run": f"/api/schedules/{args.job_id}/run", "pause": f"/api/schedules/{args.job_id}/pause", "resume": f"/api/schedules/{args.job_id}/resume"}[args.action]
    result = ctx.client.request("POST", path, {})
    return ctx.show(result, lambda r: [f"{args.action} {args.job_id}: {json.dumps(r, ensure_ascii=False)[:300]}"])


def cmd_goals(args: argparse.Namespace, ctx: Context) -> int:
    if args.project:
        project = ctx.resolve_project(args.project)
        goal = ctx.client.request("GET", f"/api/projects/{project['id']}/goal")
        return ctx.show(goal, lambda g: [f"goal {g.get('status')} · iteration {g.get('iteration')} · {str(g.get('goal') or '')[:200]}"])
    goals = ctx.client.request("GET", "/api/goals")
    return ctx.show(goals, lambda rows: _table(rows, [("id", "id"), ("status", "status"), ("iteration", "iteration"), ("title", "title")]))


def cmd_goal_action(args: argparse.Namespace, ctx: Context) -> int:
    project = ctx.resolve_project(args.project)
    if args.action == "start":
        payload = {"goal": args.goal or "", "agent_id": "agt_karen", "max_runtime_seconds": args.max_runtime_seconds, "use_model": bool(args.use_model)}
        result = ctx.client.request("POST", f"/api/projects/{project['id']}/goal/start", payload)
    else:
        result = ctx.client.request("POST", f"/api/projects/{project['id']}/goal/{args.action}", {})
    return ctx.show(result, lambda r: [f"goal {args.action}: {json.dumps(r, ensure_ascii=False)[:400]}"])


def cmd_infinity(args: argparse.Namespace, ctx: Context) -> int:
    project = ctx.resolve_project(args.project)
    if args.action == "status":
        result = ctx.client.request("GET", f"/api/projects/{project['id']}/infinity")
    elif args.action == "start":
        result = ctx.client.request("POST", f"/api/projects/{project['id']}/infinity/start", {"use_model": bool(args.use_model)})
    else:
        result = ctx.client.request("POST", f"/api/projects/{project['id']}/infinity/{args.action}", {})
    return ctx.show(result, lambda r: [f"infinity {args.action}: {json.dumps(r, ensure_ascii=False)[:400]}"])


def cmd_env(args: argparse.Namespace, ctx: Context) -> int:
    project_id = ctx.resolve_project(args.project)["id"] if args.project else None
    if args.set_key:
        value = args.value if args.value is not None else os.environ.get("STUDIO_CLI_ENV_VALUE", "")
        record = ctx.client.request("POST", "/api/env", {"key": args.set_key, "value": value, "project_id": project_id or "", "description": args.description or ""})
        return ctx.show(record, lambda r: [f"saved {r.get('key')} ({r.get('scope')})"])
    result = ctx.client.request("GET", "/api/env", params={"project_id": project_id})
    return ctx.show(result, lambda r: _table(r.get("vars") or [], [("id", "id"), ("key", "key"), ("scope", "scope"), ("shared", "shared")]))


def cmd_env_delete(args: argparse.Namespace, ctx: Context) -> int:
    result = ctx.client.request("DELETE", f"/api/env/{args.entry_id}")
    return ctx.show(result, lambda r: [f"deleted {args.entry_id}"])


def cmd_references(args: argparse.Namespace, ctx: Context) -> int:
    if args.add_folder:
        payload = {"path": args.add_folder, "title": args.title or "", "project_id": ctx.resolve_project(args.project)["id"] if args.project else ""}
        result = ctx.client.request("POST", "/api/references/folder", payload)
        return ctx.show(result, lambda r: [f"indexed {json.dumps(r, ensure_ascii=False)[:300]}"])
    params = {"project_id": ctx.resolve_project(args.project)["id"]} if args.project else None
    items = ctx.client.request("GET", "/api/references", params=params)
    return ctx.show(items, lambda rows: _table(rows, [("id", "id"), ("title", "title"), ("kind", "kind"), ("status", "status")]))


def cmd_providers(args: argparse.Namespace, ctx: Context) -> int:
    providers = ctx.client.request("GET", "/api/providers")
    return ctx.show(providers, lambda rows: _table(rows, [("id", "id"), ("name", "name"), ("kind", "kind"), ("status", "status"), ("models", "models")]))


def cmd_provider_test(args: argparse.Namespace, ctx: Context) -> int:
    result = ctx.client.request("POST", f"/api/providers/{args.provider_id}/test", {})
    return ctx.show(result, lambda r: [f"{args.provider_id}: {json.dumps(r, ensure_ascii=False)[:500]}"])


def cmd_provider_set_karen(args: argparse.Namespace, ctx: Context) -> int:
    result = ctx.client.request("POST", f"/api/providers/{args.provider_id}/set-karen", {"model": args.model or ""})
    return ctx.show(result, lambda r: [f"karen brain: {json.dumps(r, ensure_ascii=False)[:400]}"])


def cmd_karen(args: argparse.Namespace, ctx: Context) -> int:
    result = ctx.client.request("GET", "/api/karen")
    brain = result.get("brain") or {}
    return ctx.show(result, lambda _r: [f"karen brain: {brain.get('provider_name')} · {brain.get('model')} · ready={brain.get('ready')} {brain.get('reason') or ''}"])


def cmd_plan(args: argparse.Namespace, ctx: Context) -> int:
    """Dry run of Karen's model decision for a message (nothing is executed)."""
    room_id = args.room
    if not room_id:
        room_id = ctx.client.request("POST", "/api/agents/agt_karen/room", {})["id"]
    result = ctx.client.request("POST", "/api/karen/plan", {"room_id": room_id, "content": args.text})

    def lines(value: dict[str, Any]) -> list[str]:
        plan = value.get("plan")
        if not plan:
            return ["fallback: no model decision (the deterministic planner would handle this message)"]
        out = [f"mode: {plan.get('mode')} · model: {plan.get('model')} · {plan.get('latency_ms')} ms"]
        for action in plan.get("actions") or []:
            out.append(f"  action {action.get('action')} {json.dumps(action.get('args') or {}, ensure_ascii=False)}")
        if plan.get("team", {}).get("agents"):
            out.append(f"  team: {plan['team']['agents']} · {plan['team'].get('brief', '')}")
        if plan.get("question"):
            out.append(f"  question: {plan['question']}")
        if plan.get("reply"):
            out.append(f"  reply: {plan['reply']}")
        return out

    return ctx.show(result, lines)


def cmd_settings(args: argparse.Namespace, ctx: Context) -> int:
    if args.set:
        payload: dict[str, Any] = {}
        for item in args.set:
            key, _, raw = item.partition("=")
            if raw.lower() in {"true", "false"}:
                payload[key] = raw.lower() == "true"
            else:
                try:
                    payload[key] = int(raw)
                except ValueError:
                    payload[key] = raw
        result = ctx.client.request("PATCH", "/api/settings", payload)
        return ctx.show(result, lambda r: [f"settings: {json.dumps(r, ensure_ascii=False)[:400]}"])
    result = ctx.client.request("GET", "/api/settings")
    return ctx.show(result, lambda r: [f"{key}: {json.dumps(value, ensure_ascii=False)[:200]}" for key, value in (r or {}).items()])


def cmd_simple_get(path: str, params: dict[str, Any] | None = None) -> Callable[[argparse.Namespace, Context], int]:
    def handler(args: argparse.Namespace, ctx: Context) -> int:
        result = ctx.client.request("GET", path, params=params)
        return ctx.show(result, lambda r: [json.dumps(r, ensure_ascii=False)[:1500]])

    return handler


def cmd_api(args: argparse.Namespace, ctx: Context) -> int:
    data = json.loads(args.data) if args.data else None
    if args.data_file:
        data = json.loads(Path(args.data_file).read_text(encoding="utf-8"))
    params = {key: value for key, value in (item.split("=", 1) for item in args.param or [])}
    result = ctx.client.request(args.method, args.path, data, params or None, timeout=args.timeout)
    ctx.emit(_dump(result))
    return 0


def cmd_scenario(args: argparse.Namespace, ctx: Context) -> int:
    from . import cli_scenarios

    report = cli_scenarios.run_scenarios(args.names or None, work_dir=Path(args.work_dir) if args.work_dir else None, keep=bool(args.keep), emit=ctx.emit)
    return 0 if report.get("ok") else 1


# ---------------------------------------------------------------------- parser
def _global_options() -> argparse.ArgumentParser:
    # SUPPRESS defaults: the same options exist on the main parser and on every subparser, and a subparser
    # must not overwrite a value that was given before the subcommand.
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--data-dir", default=argparse.SUPPRESS, help="Isolated data directory for an in-process backend (default: a fresh temp dir).")
    parser.add_argument("--live", action="store_true", default=argparse.SUPPRESS, help="Use the installed app's real data directory (default data dir).")
    parser.add_argument("--url", default=argparse.SUPPRESS, help="Attach to a running backend instead of starting one.")
    parser.add_argument("--token", default=argparse.SUPPRESS, help="Studio session token for --url (or STUDIO_TOKEN).")
    parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="Print raw JSON.")
    parser.add_argument("--timeout", type=float, default=argparse.SUPPRESS, help="HTTP timeout in seconds.")
    return parser


def build_parser() -> argparse.ArgumentParser:
    glob = _global_options()
    parser = argparse.ArgumentParser(prog="studio", description="NeuroForge Studio Beta command line (drives the real app).", parents=[glob])
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name: str, handler: Callable[[argparse.Namespace, Context], int], help_text: str = "") -> argparse.ArgumentParser:
        child = sub.add_parser(name, parents=[glob], help=help_text)
        child.set_defaults(func=handler)
        return child

    def group(name: str, help_text: str) -> Any:
        child = add(name, lambda _args, _ctx: 0, help_text)
        return child.add_subparsers(dest=f"{name}_command", required=True)

    add("status", cmd_status, "Health and runtime info.")
    add("doctor", cmd_doctor, "Backend doctor report.")
    add("projects", cmd_projects, "List projects.")

    project = group("project", "Project commands.")
    create = project.add_parser("create", parents=[glob])
    create.add_argument("--name", required=True)
    create.add_argument("--path", required=True)
    create.add_argument("--description", default="")
    create.add_argument("--category", default="")
    create.set_defaults(func=cmd_project_create)
    rename = project.add_parser("rename", parents=[glob])
    rename.add_argument("ref")
    rename.add_argument("new_name")
    rename.set_defaults(func=cmd_project_rename)
    update = project.add_parser("update", parents=[glob])
    update.add_argument("ref")
    update.add_argument("--name", default="")
    update.add_argument("--description", default="")
    update.add_argument("--category", default="")
    update.set_defaults(func=cmd_project_update)
    delete = project.add_parser("delete", parents=[glob])
    delete.add_argument("ref")
    delete.set_defaults(func=cmd_project_delete)

    rooms = add("rooms", cmd_rooms, "List rooms.")
    rooms.add_argument("--project", default="")

    room = group("room", "Room commands.")
    room_create = room.add_parser("create", parents=[glob])
    room_create.add_argument("--project", required=True)
    room_create.add_argument("--name", required=True)
    room_create.add_argument("--kind", default="team")
    room_create.add_argument("--category", default="General")
    room_create.add_argument("--agents", default="")
    room_create.add_argument("--description", default="")
    room_create.set_defaults(func=cmd_room_create)
    room_show = room.add_parser("show", parents=[glob])
    room_show.add_argument("room_id")
    room_show.add_argument("--limit", type=int, default=30)
    room_show.set_defaults(func=cmd_room_show)
    room_update = room.add_parser("update", parents=[glob])
    room_update.add_argument("room_id")
    room_update.add_argument("--name", default="")
    room_update.add_argument("--category", default="")
    room_update.add_argument("--description", default="")
    room_update.add_argument("--kind", default="")
    room_update.set_defaults(func=cmd_room_update)
    room_delete = room.add_parser("delete", parents=[glob])
    room_delete.add_argument("room_id")
    room_delete.set_defaults(func=cmd_room_delete)

    agents = add("agents", cmd_agents, "List agents.")
    agents.add_argument("--internal", action="store_true")

    agent = group("agent", "Agent commands.")
    agent_create = agent.add_parser("create", parents=[glob])
    agent_create.add_argument("--name", required=True)
    agent_create.add_argument("--role", default="Engineer")
    agent_create.add_argument("--provider", default="")
    agent_create.add_argument("--model", default="")
    agent_create.add_argument("--instruction", default="")
    agent_create.set_defaults(func=cmd_agent_create)
    agent_message = agent.add_parser("message", parents=[glob])
    agent_message.add_argument("ref")
    agent_message.add_argument("text")
    agent_message.set_defaults(func=cmd_agent_message)
    agent_room = agent.add_parser("room", parents=[glob])
    agent_room.add_argument("ref")
    agent_room.set_defaults(func=cmd_agent_room)

    add("direct-rooms", cmd_direct_rooms, "List personal (direct) chats.")

    chat = add("chat", cmd_chat, "Send a message to a room, wait for the run and print what happened.")
    chat.add_argument("room_id")
    chat.add_argument("text")
    chat.add_argument("--recipient", default="")
    chat.add_argument("--wait", type=float, default=180.0)

    runs = add("runs", cmd_runs, "List runs.")
    runs.add_argument("--room", default="")
    runs.add_argument("--project", default="")
    runs.add_argument("--status", default="")
    runs.add_argument("--limit", type=int, default=30)
    run_show = add("run", cmd_run_show, "Show one run.")
    run_show.add_argument("run_id")
    run_cancel = add("run-cancel", cmd_run_cancel, "Cancel one run.")
    run_cancel.add_argument("run_id")
    add("stop", cmd_stop, "Stop every active run.")

    interactions = add("interactions", cmd_interactions, "List interactions (questions, approvals, logins).")
    interactions.add_argument("--room", default="")
    interactions.add_argument("--status", default="")
    interactions.add_argument("--limit", type=int, default=50)
    interact = add("interact", cmd_interact, "Answer a question or decide an approval.")
    interact.add_argument("interaction_id")
    interact.add_argument("--answer")
    interact.add_argument("--approve", action="store_true")
    interact.add_argument("--deny", action="store_true")

    events = add("events", cmd_events, "Stream WebSocket events.")
    events.add_argument("--seconds", type=float, default=10.0)
    events.add_argument("--types", default="")
    terminal = add("terminal", cmd_terminal, "Run commands in the project terminal.")
    terminal.add_argument("ref")
    terminal.add_argument("--cmd", action="append")
    terminal.add_argument("--cmd-timeout", dest="cmd_timeout", type=float, default=30.0)

    files = add("files", cmd_files, "List project files.")
    files.add_argument("ref")
    files.add_argument("--limit", type=int, default=250)
    file_read = add("file-read", cmd_file_read, "Read one project file.")
    file_read.add_argument("ref")
    file_read.add_argument("path")
    memory = add("memory", cmd_memory, "List or add project memory.")
    memory.add_argument("ref")
    memory.add_argument("--add", default="")
    memory.add_argument("--title", default="")
    tasks = add("tasks", cmd_tasks, "List or create task-board cards.")
    tasks.add_argument("ref")
    tasks.add_argument("--create", default="")
    tasks.add_argument("--description", default="")
    tasks.add_argument("--status", default="")
    tasks.add_argument("--priority", default="")
    task_update = add("task-update", cmd_task_update, "Update a task-board card.")
    task_update.add_argument("task_id")
    task_update.add_argument("--title", default="")
    task_update.add_argument("--status", default="")
    task_update.add_argument("--priority", default="")
    task_update.add_argument("--description", default="")

    add("schedules", cmd_schedules, "List scheduled jobs.")
    schedule_create = add("schedule-create", cmd_schedule_create, "Create a scheduled job.")
    schedule_create.add_argument("--project", required=True)
    schedule_create.add_argument("--prompt", required=True)
    schedule_create.add_argument("--name", default="")
    schedule_create.add_argument("--kind", default="interval", choices=["interval", "daily", "weekly", "cron"])
    schedule_create.add_argument("--interval-seconds", type=int, default=3600)
    schedule_create.add_argument("--time-of-day", default="09:00")
    schedule_action = add("schedule-action", cmd_schedule_action, "Run, pause or resume a scheduled job.")
    schedule_action.add_argument("action", choices=["run", "pause", "resume"])
    schedule_action.add_argument("job_id")

    goals = add("goals", cmd_goals, "List goals or show one project's goal.")
    goals.add_argument("--project", default="")
    goal_action = add("goal", cmd_goal_action, "Start, pause, resume or stop Goal Mode.")
    goal_action.add_argument("action", choices=["start", "pause", "resume", "stop"])
    goal_action.add_argument("--project", required=True)
    goal_action.add_argument("--goal", default="")
    goal_action.add_argument("--max-runtime-seconds", type=int, default=600)
    goal_action.add_argument("--use-model", action="store_true")
    infinity = add("infinity", cmd_infinity, "Infinity Learning status, start, pause, stop.")
    infinity.add_argument("action", choices=["status", "start", "pause", "resume", "stop"])
    infinity.add_argument("--project", required=True)
    infinity.add_argument("--use-model", action="store_true")

    env = add("env", cmd_env, "List Env Vault keys or save one.")
    env.add_argument("--project", default="")
    env.add_argument("--set-key", default="")
    env.add_argument("--value", default=None)
    env.add_argument("--description", default="")
    env_delete = add("env-delete", cmd_env_delete, "Delete an Env Vault entry.")
    env_delete.add_argument("entry_id")
    references = add("references", cmd_references, "List learned references or index a folder.")
    references.add_argument("--project", default="")
    references.add_argument("--add-folder", default="")
    references.add_argument("--title", default="")

    add("providers", cmd_providers, "List model providers.")
    provider_test = add("provider-test", cmd_provider_test, "Test a provider.")
    provider_test.add_argument("provider_id")
    provider_karen = add("provider-set-karen", cmd_provider_set_karen, "Bind Karen's brain to a provider.")
    provider_karen.add_argument("provider_id")
    provider_karen.add_argument("--model", default="")
    add("karen", cmd_karen, "Show Karen's brain binding.")
    plan = add("plan", cmd_plan, "Dry run: what would Karen's model decide for this message?")
    plan.add_argument("text")
    plan.add_argument("--room", default="")
    settings = add("settings", cmd_settings, "Show or update settings.")
    settings.add_argument("--set", action="append")

    add("dashboard", cmd_simple_get("/api/dashboard"), "Dashboard snapshot.")
    add("usage", cmd_simple_get("/api/usage"), "Token usage summary.")
    add("audit", cmd_simple_get("/api/audit"), "Audit log.")
    add("timeline", cmd_simple_get("/api/timeline", {"limit": 50}), "Timeline events.")
    add("approvals", cmd_simple_get("/api/approvals"), "Approvals.")
    add("voice-status", cmd_simple_get("/api/voice/status"), "Voice status.")
    add("mobile", cmd_simple_get("/api/mobile"), "Mobile pairing info.")
    add("plugins", cmd_simple_get("/api/plugins"), "Registered plugins.")
    add("tools", cmd_simple_get("/api/tools"), "Registered tools.")

    api = add("api", cmd_api, "Raw API call: api METHOD PATH [--data JSON] [--param k=v].")
    api.add_argument("method")
    api.add_argument("path")
    api.add_argument("--data", default="")
    api.add_argument("--data-file", default="")
    api.add_argument("--param", action="append")

    scenario = add("scenario", cmd_scenario, "Run scripted end-to-end scenarios on a small test project.")
    scenario.add_argument("names", nargs="*")
    scenario.add_argument("--work-dir", default="")
    scenario.add_argument("--keep", action="store_true")
    return parser

def _default_data_dir() -> Path:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    return Path(tempfile.gettempdir()) / "opencode" / f"studio-cli-{stamp}"


def run_cli(argv: list[str] | None = None, out: list[str] | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    try:
        args = parser.parse_args(args_list)
    except SystemExit as exc:
        return int(exc.code or 0)
    for key, default in (("data_dir", ""), ("live", False), ("url", ""), ("token", ""), ("json", False), ("timeout", 180.0)):
        if not hasattr(args, key):
            setattr(args, key, default)
    emit: Callable[[str], None] = out.append if out is not None else (lambda line: print(line, flush=True))

    server: ServerHandle | None = None
    try:
        if args.url:
            client = StudioClient(args.url, args.token or os.environ.get("STUDIO_TOKEN", ""))
        else:
            if args.data_dir:
                data_dir = Path(args.data_dir)
            elif args.live:
                from .config import default_data_dir

                data_dir = default_data_dir()
            else:
                data_dir = _default_data_dir()
            server = ServerHandle(data_dir)
            server.start()
            client = StudioClient(server.base_url, server.token)
            print(f"# studio cli · in-process backend {server.base_url} · data-dir {data_dir}", file=sys.stderr, flush=True)
        ctx = Context(client, emit, bool(args.json))
        return int(args.func(args, ctx) or 0)
    except ApiError as exc:
        emit(f"error {exc.status}: {exc.message}")
        return 1
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        emit(f"error: {exc}")
        return 1
    finally:
        if server is not None:
            server.stop()


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except Exception:
        pass
    return run_cli(argv)


if __name__ == "__main__":
    raise SystemExit(main())
