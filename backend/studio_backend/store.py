"""Domain services for NeuroForge Studio.

This module owns the Studio data model: projects, rooms, sessions, shared
communication bus, agents, tasks, workflow runs, change snapshots, approvals,
memory, benchmarks and privacy metadata. All engine calls go through
NeuroForgeBridge and execute the real NeuroForge package.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from . import __version__, vault
from .adapters import cli_agents, neuroforge_core, openai_compatible
from .adapters.base import AdapterReply
from .config import Settings
from .db import Database, now
from .events import EventBus
from .neuroforge_bridge import NeuroForgeBridge
from .plugins import PluginRegistry, ToolRegistry

SUPPORTED_PROVIDER_KINDS = {"neuroforge", "openai-compatible", "ollama-local", "opencode", "claude-code", "codex"}
CLI_KINDS = {"opencode", "claude-code", "codex"}
SECRET_PATTERNS = [
    re.compile(r"sk_(?:live|test)_[A-Za-z0-9]{10,}"),
    re.compile(r"sk-[A-Za-z0-9_-]{12,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"(?i)(api[_-]?key|token|password|secret)\s*[:=]\s*['\"]?[^'\"\s,;]{6,}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._-]{12,}"),
]
TASK_STATUSES = {"backlog", "in_progress", "review", "done", "blocked"}


def _id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _loads(text: Any, default: Any) -> Any:
    if text is None:
        return default
    if isinstance(text, (dict, list)):
        return text
    try:
        return json.loads(text)
    except Exception:
        return default


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _redact(text: str) -> tuple[str, int]:
    count = 0
    cleaned = text
    for pattern in SECRET_PATTERNS:
        cleaned, n = pattern.subn("[REDACTED]", cleaned)
        count += n
    return cleaned, count


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _git_head(path: str) -> str:
    try:
        completed = subprocess.run(
            ["git", "-C", path, "rev-parse", "HEAD"],
            capture_output=True,
            timeout=8,
        )
        if completed.returncode == 0:
            return completed.stdout.decode("utf-8", errors="replace").strip()
    except Exception:
        pass
    return ""


def _git_is_repo(path: str) -> bool:
    try:
        completed = subprocess.run(
            ["git", "-C", path, "rev-parse", "--is-inside-work-tree"],
            capture_output=True,
            timeout=8,
        )
        return completed.returncode == 0 and completed.stdout.decode("utf-8", errors="replace").strip() == "true"
    except Exception:
        return False


class StudioStore:
    def __init__(self, settings: Settings, *, bridge: NeuroForgeBridge | None = None, bus: EventBus | None = None) -> None:
        self.settings = settings
        self.settings.ensure_dirs()
        self.db = Database(settings.db_path)
        self.db.init()
        self.bridge = bridge or NeuroForgeBridge(settings.neuroforge_source)
        self.bus = bus or EventBus()
        self.plugins = PluginRegistry()
        self.tools = ToolRegistry()
        self._dispatch_lock = threading.Lock()
        self._seed()
        self._register_plugins_and_tools()

    # ------------------------------------------------------------------ seed
    def _seed(self) -> None:
        if not self.db.query_one("SELECT id FROM providers LIMIT 1"):
            ts = now()
            providers = [
                ("prov-neuroforge", "NeuroForge Engine", "neuroforge", "", [], {"chat": True, "tools": True, "evidence": True, "local": True, "voice": False, "subagent_visibility": "unavailable"}, {"bundled": True}, "available"),
                ("prov-openai", "OpenAI-compatible API", "openai-compatible", "https://api.openai.com/v1", [], {"chat": True, "audio_transcription": True, "local": False, "voice": False, "subagent_visibility": "unavailable"}, {"key_optional": False, "transcription_model": "whisper-1", "suggested_models": ["gpt-4.1-mini", "gpt-4o-mini"]}, "unknown"),
                ("prov-ollama", "Ollama / Local API", "ollama-local", "http://127.0.0.1:11434/v1", [], {"chat": True, "audio_transcription": False, "local": True, "voice": False, "subagent_visibility": "unavailable"}, {"key_optional": True, "audio_transcription": False, "transcription_model": "whisper-1"}, "unknown"),
                ("prov-opencode", "OpenCode CLI", "opencode", "", [], {"chat": False, "tools": False, "local": True, "subagent_visibility": "unavailable"}, {"executable": "opencode", "command": []}, "unknown"),
                ("prov-claude", "Claude Code CLI", "claude-code", "", [], {"chat": False, "tools": False, "local": True, "subagent_visibility": "unavailable"}, {"executable": "claude", "command": []}, "unknown"),
                ("prov-codex", "Codex CLI", "codex", "", [], {"chat": False, "tools": False, "local": True, "subagent_visibility": "unavailable"}, {"executable": "codex", "command": []}, "unknown"),
            ]
            for item in providers:
                self.db.execute(
                    "INSERT OR IGNORE INTO providers (id,name,kind,base_url,models_json,capabilities_json,config_json,status,created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                    (item[0], item[1], item[2], item[3], _dumps(item[4]), _dumps(item[5]), _dumps(item[6]), item[7], ts),
                )
        if not self.db.query_one("SELECT id FROM agents LIMIT 1"):
            ts = now()
            version = self.bridge.version()
            agents = [
                ("agt_core", "NeuroForge Core", "neuroforge", "prov-neuroforge", f"neuroforge-{version}", "Engineer", {"builtin": True}, {"chat": True, "tools": ["plan", "analyze", "impact", "security", "deps", "verify", "benchmark", "assist"], "local": True}),
                ("agt_reviewer", "NeuroForge Reviewer", "neuroforge", "prov-neuroforge", f"neuroforge-{version}", "Reviewer", {"builtin": True}, {"chat": True, "tools": ["security", "deps", "verify", "impact", "plan"], "local": True}),
                ("agt_scout", "NeuroForge Scout", "neuroforge", "prov-neuroforge", f"neuroforge-{version}", "Researcher", {"builtin": True}, {"chat": True, "tools": ["analyze", "plan", "assist", "benchmark", "impact"], "local": True}),
            ]
            for item in agents:
                self.db.execute(
                    "INSERT OR IGNORE INTO agents (id,name,engine,provider_id,model,role,status,current_task,subagent_visibility,config_json,capabilities_json,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (item[0], item[1], item[2], item[3], item[4], item[5], "idle", "", "unavailable", _dumps(item[6]), _dumps(item[7]), ts),
                )

    def _register_plugins_and_tools(self) -> None:
        self.plugins.register("engine", "neuroforge", self.bridge, "Real NeuroForge engine embedded through the runtime bridge.", {"version": self.bridge.version(), "identity": "AI-First, NeuroForge-Assisted", "optional": True})
        self.plugins.register("store", "sqlite-event-store", self.db, "Studio SQLite store with session event log and projections.", {"engine": "sqlite3", "tables": "projects, rooms, messages, session_events, timeline_events"})
        self.plugins.register("bus", "communication-bus", self.bus, "Shared room message bus with WebSocket fan-out.", {"transport": "websocket", "local_only": True})
        self.plugins.register("adapter", "neuroforge-core", neuroforge_core, "Built-in tool-using agents backed by real NeuroForge commands.", {"engines": ["neuroforge"], "subagent_visibility": "unavailable"})
        self.plugins.register("adapter", "openai-compatible", openai_compatible, "OpenAI-compatible HTTP model provider and audio transcription adapter.", {"engines": ["openai-compatible", "ollama-local"], "streaming": False})
        self.plugins.register("adapter", "cli-agents", cli_agents, "Honest detection and configured-command dispatch for OpenCode, Claude Code and Codex.", {"engines": ["opencode", "claude-code", "codex"], "requires_command": True})
        self.plugins.register("service", "workflow-engine", self, "Sequential multi-agent workflow runner with persisted runs and subagent lineage.", {"nodes": "sequential", "lineage": "full"})
        self.plugins.register("service", "change-intelligence", self, "Snapshots, git working-tree inspection, NeuroForge impact and approval-gated restore.", {"approval_required_for_restore": True})
        self.plugins.register("service", "benchmark-lab", self, "Runs the real NeuroForge AI-First deterministic benchmark and stores history.", {"engine": "neuroforge benchmark-ai-first"})
        self.plugins.register("vault", "os-credential-vault", vault, "OS-backed credential storage; keys never enter SQLite.", vault.status())
        self.tools.register("studio.create_project", lambda **kw: self.create_project(kw), "Register an existing local project folder.", category="projects")
        self.tools.register("studio.create_room", lambda **kw: self.create_room(kw.pop("project_id"), kw), "Create a categorized project chat room.", category="rooms")
        self.tools.register("studio.post_message", lambda **kw: self.post_message(kw.pop("room_id"), kw), "Post a message to the shared communication bus.", category="rooms")
        self.tools.register("studio.create_agent", lambda **kw: self.create_agent(kw), "Create an agent bound to a provider/engine.", category="agents")
        self.tools.register("studio.run_workflow", lambda **kw: self.run_workflow(kw["workflow_id"]), "Run a sequential multi-agent workflow.", category="workflows")
        self.tools.register("studio.create_task", lambda **kw: self.create_task(kw.pop("project_id"), kw), "Create a shared task board item.", category="tasks")
        self.tools.register("studio.run_benchmark", lambda **kw: self.run_benchmark(kw["project_id"], int(kw.get("runs", 2)), kw.get("label", "Studio run")), "Run the NeuroForge AI-First benchmark.", category="benchmarks")
        self.tools.register("neuroforge.plan", lambda **kw: self.bridge.plan(kw["project_path"], kw["request"], kw.get("mode")), "NeuroForge plan (real CLI).", category="neuroforge")
        self.tools.register("neuroforge.analyze", lambda **kw: self.bridge.analyze(kw["project_path"]), "NeuroForge analyze (real CLI).", category="neuroforge")
        self.tools.register("neuroforge.security", lambda **kw: self.bridge.security(kw["project_path"]), "NeuroForge security scan (real CLI).", category="neuroforge")

    # --------------------------------------------------------------- events
    def emit(self, event_type: str, payload: dict[str, Any]) -> None:
        self.bus.publish({"type": event_type, "payload": payload, "at": now()})

    def add_timeline(self, *, project_id: str | None = None, room_id: str | None = None, agent_id: str | None = None, type: str, title: str, detail: str = "", payload: dict[str, Any] | None = None) -> dict[str, Any]:
        created = now()
        event_id = self.db.execute(
            "INSERT INTO timeline_events (project_id,room_id,agent_id,type,title,detail,payload_json,created_at) VALUES (?,?,?,?,?,?,?,?)",
            (project_id, room_id, agent_id, type, title, detail[:2000], _dumps(payload or {}), created),
        )
        event = {"id": event_id, "project_id": project_id, "room_id": room_id, "agent_id": agent_id, "type": type, "title": title, "detail": detail, "payload": payload or {}, "created_at": created}
        self.emit("timeline", event)
        return event

    def list_timeline(self, project_id: str | None = None, limit: int = 150, type: str | None = None) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if project_id:
            clauses.append("project_id = ?")
            params.append(project_id)
        if type:
            clauses.append("type = ?")
            params.append(type)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(max(1, min(int(limit), 1000)))
        rows = self.db.query(f"SELECT * FROM timeline_events {where} ORDER BY id DESC LIMIT ?", params)
        for row in rows:
            row["payload"] = _loads(row.pop("payload_json", "{}"), {})
        return list(reversed(rows))

    def _session_event(self, session_id: str, room_id: str, type: str, payload: dict[str, Any]) -> None:
        created = now()
        self.db.execute("INSERT INTO session_events (session_id,room_id,type,payload_json,created_at) VALUES (?,?,?,?,?)", (session_id, room_id, type, _dumps(payload), created))
        self.emit("session.event", {"session_id": session_id, "room_id": room_id, "type": type, "payload": payload, "created_at": created})

    def _audit(self, *, provider_id: str | None, provider_name: str, direction: str = "outbound", host: str = "", model: str = "", metadata: dict[str, Any] | None = None) -> None:
        created = now()
        self.db.execute(
            "INSERT INTO audit_log (provider_id,provider_name,direction,host,model,metadata_json,created_at) VALUES (?,?,?,?,?,?,?)",
            (provider_id, provider_name, direction, host, model, _dumps(metadata or {}), created),
        )
        self.emit("audit.created", {"provider_id": provider_id, "provider_name": provider_name, "direction": direction, "host": host, "model": model, "created_at": created})

    # -------------------------------------------------------------- projects
    def _project_from_row(self, row: dict[str, Any]) -> dict[str, Any]:
        row = dict(row)
        row["context"] = _loads(row.pop("context_json", "{}"), {})
        row["is_git"] = _git_is_repo(row["path"]) if row.get("path") and Path(row["path"]).is_dir() else False
        return row

    def list_projects(self) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM projects ORDER BY updated_at DESC, created_at DESC")
        result = []
        for row in rows:
            item = self._project_from_row(row)
            item["room_count"] = int((self.db.query_one("SELECT COUNT(*) AS n FROM projects_rooms WHERE project_id = ?", (item["id"],)) or {}).get("n", 0))
            categories = self.db.query("SELECT DISTINCT category FROM projects_rooms WHERE project_id = ? ORDER BY category", (item["id"],))
            item["room_categories"] = [entry["category"] for entry in categories]
            item["task_count"] = int((self.db.query_one("SELECT COUNT(*) AS n FROM tasks WHERE project_id = ?", (item["id"],)) or {}).get("n", 0))
            result.append(item)
        return result

    def get_project(self, project_id: str) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM projects WHERE id = ?", (project_id,))
        if not row:
            raise KeyError(f"Project not found: {project_id}")
        return self._project_from_row(row)

    def create_project(self, data: dict[str, Any]) -> dict[str, Any]:
        name = str(data.get("name") or "").strip()
        raw_path = str(data.get("path") or "").strip()
        if not raw_path:
            raise ValueError("Project folder path is required.")
        path = Path(raw_path).expanduser().resolve()
        if not path.exists() or not path.is_dir():
            raise ValueError(f"Project folder does not exist: {path}")
        if not name:
            name = path.name
        project_id = _id("prj")
        ts = now()
        self.db.execute(
            "INSERT INTO projects (id,name,path,description,category,context_json,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)",
            (project_id, name[:160], str(path), str(data.get("description") or ""), str(data.get("category") or "General"), _dumps(data.get("context") or {}), ts, ts),
        )
        self.add_timeline(project_id=project_id, type="project.created", title=f"Project opened: {name}", detail=str(path), payload={"path": str(path)})
        self.emit("projects.changed", {"project_id": project_id})
        return self.get_project(project_id)

    def update_project(self, project_id: str, data: dict[str, Any]) -> dict[str, Any]:
        project = self.get_project(project_id)
        allowed = {"name", "description", "category", "path", "context"}
        updates: dict[str, Any] = {}
        for key in allowed:
            if key in data and data[key] is not None:
                if key == "path":
                    path = Path(str(data[key])).expanduser().resolve()
                    if not path.is_dir():
                        raise ValueError(f"Project folder does not exist: {path}")
                    updates["path"] = str(path)
                elif key == "context":
                    updates["context_json"] = _dumps(data[key] or {})
                else:
                    updates[key] = str(data[key])
        if updates:
            updates["updated_at"] = now()
            assignments = ", ".join(f"{key} = ?" for key in updates)
            self.db.execute(f"UPDATE projects SET {assignments} WHERE id = ?", [*updates.values(), project_id])
            self.add_timeline(project_id=project_id, type="project.updated", title=f"Project updated: {project['name']}")
            self.emit("projects.changed", {"project_id": project_id})
        return self.get_project(project_id)

    def delete_project(self, project_id: str) -> dict[str, Any]:
        project = self.get_project(project_id)
        rooms = self.db.query("SELECT id FROM projects_rooms WHERE project_id = ?", (project_id,))
        room_ids = [room["id"] for room in rooms]
        for room_id in room_ids:
            self.db.execute("DELETE FROM messages WHERE room_id = ?", (room_id,))
            self.db.execute("DELETE FROM session_events WHERE room_id = ?", (room_id,))
            self.db.execute("DELETE FROM sessions WHERE room_id = ?", (room_id,))
            self.db.execute("DELETE FROM room_agents WHERE room_id = ?", (room_id,))
        self.db.execute("DELETE FROM projects_rooms WHERE project_id = ?", (project_id,))
        for table in ("tasks", "workflows", "benchmarks", "memory_entries", "file_snapshots", "approvals"):
            self.db.execute(f"DELETE FROM {table} WHERE project_id = ?", (project_id,))
        self.db.execute("DELETE FROM projects WHERE id = ?", (project_id,))
        self.add_timeline(type="project.deleted", title=f"Project removed from Studio: {project['name']}", payload={"project_id": project_id})
        self.emit("projects.changed", {"project_id": project_id})
        return {"deleted": project_id}

    def _project_and_path(self, project_id: str, rel: str) -> tuple[dict[str, Any], Path, str]:
        project = self.get_project(project_id)
        root = Path(project["path"]).resolve()
        candidate_path = Path(rel)
        if candidate_path.is_absolute():
            raise ValueError("File path must be relative to the project root.")
        candidate = (root / candidate_path).resolve()
        if candidate == root or root not in candidate.parents:
            raise ValueError(f"Path escapes the project root: {rel}")
        return project, candidate, candidate.relative_to(root).as_posix()

    # ----------------------------------------------------------------- rooms
    def _room_from_row(self, row: dict[str, Any], *, include_agents: bool = True) -> dict[str, Any]:
        room = dict(row)
        project = self.get_project(room["project_id"])
        linked = _loads(room.pop("linked_files_json", "[]"), [])
        refreshed = []
        for item in linked:
            if not isinstance(item, dict):
                continue
            entry = dict(item)
            rel = str(entry.get("path") or "")
            try:
                _, full, safe_rel = self._project_and_path(room["project_id"], rel)
                exists = full.is_file()
                current_sha = _sha256_bytes(full.read_bytes()) if exists else ""
                entry.update({
                    "path": safe_rel,
                    "exists": exists,
                    "current_sha256": current_sha,
                    "stale": (not exists) or bool(entry.get("sha256")) and current_sha != entry.get("sha256"),
                })
            except ValueError:
                entry.update({"exists": False, "stale": True, "current_sha256": ""})
            refreshed.append(entry)
        room["linked_files"] = refreshed
        room["auto_dispatch"] = bool(room.get("auto_dispatch", 1))
        if include_agents:
            room["agents"] = self._room_agents(room["id"])
        count_row = self.db.query_one("SELECT COUNT(*) AS n, MAX(created_at) AS last FROM messages WHERE room_id = ?", (room["id"],))
        room["message_count"] = int((count_row or {}).get("n", 0))
        room["last_message_at"] = (count_row or {}).get("last")
        room["project_name"] = project["name"]
        room["project_path"] = project["path"]
        return room

    def _room_agents(self, room_id: str) -> list[dict[str, Any]]:
        rows = self.db.query(
            "SELECT a.* FROM room_agents ra JOIN agents a ON a.id = ra.agent_id WHERE ra.room_id = ? ORDER BY a.name",
            (room_id,),
        )
        return [self._agent_from_row(row) for row in rows]

    def get_room(self, room_id: str) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM projects_rooms WHERE id = ?", (room_id,))
        if not row:
            raise KeyError(f"Room not found: {room_id}")
        return self._room_from_row(row)

    def list_rooms(self, project_id: str) -> list[dict[str, Any]]:
        self.get_project(project_id)
        rows = self.db.query("SELECT * FROM projects_rooms WHERE project_id = ? ORDER BY category, name", (project_id,))
        return [self._room_from_row(row) for row in rows]

    def create_room(self, project_id: str, data: dict[str, Any]) -> dict[str, Any]:
        self.get_project(project_id)
        name = str(data.get("name") or "").strip()
        if not name:
            raise ValueError("Room name is required.")
        kind = str(data.get("kind") or "team").strip().lower()
        if kind not in {"personal", "team", "task"}:
            raise ValueError("Room kind must be personal, team or task.")
        ts = now()
        room_id = _id("room")
        session_id = _id("ses")
        self.db.execute("INSERT INTO sessions (id,room_id,title,created_at) VALUES (?,?,?,?)", (session_id, room_id, "Main", ts))
        self.db.execute(
            "INSERT INTO projects_rooms (id,project_id,name,kind,category,description,linked_files_json,auto_dispatch,active_session_id,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                room_id,
                project_id,
                name[:160],
                kind,
                str(data.get("category") or "Engineering")[:80],
                str(data.get("description") or ""),
                _dumps(data.get("linked_files") or []),
                1 if data.get("auto_dispatch", True) else 0,
                session_id,
                ts,
            ),
        )
        agent_ids = [str(item) for item in (data.get("agent_ids") or [])]
        if agent_ids:
            self.assign_room_agents(room_id, agent_ids)
        if data.get("linked_files"):
            self.link_room_files(room_id, [str(item) for item in (data.get("linked_files") or [])])
        self.add_timeline(project_id=project_id, room_id=room_id, type="room.created", title=f"Room created: {name}", detail=f"{kind} / {data.get('category') or 'Engineering'}", payload={"room_id": room_id, "kind": kind})
        self.emit("rooms.changed", {"project_id": project_id, "room_id": room_id})
        return self.get_room(room_id)

    def update_room(self, room_id: str, data: dict[str, Any]) -> dict[str, Any]:
        room = self.get_room(room_id)
        updates: dict[str, Any] = {}
        for key in ("name", "category", "description"):
            if key in data and data[key] is not None:
                updates[key] = str(data[key])
        if "auto_dispatch" in data:
            updates["auto_dispatch"] = 1 if data["auto_dispatch"] else 0
        if "kind" in data:
            if data["kind"] not in {"personal", "team", "task"}:
                raise ValueError("Room kind must be personal, team or task.")
            updates["kind"] = data["kind"]
        if updates:
            assignments = ", ".join(f"{key} = ?" for key in updates)
            self.db.execute(f"UPDATE projects_rooms SET {assignments} WHERE id = ?", [*updates.values(), room_id])
            self.add_timeline(project_id=room["project_id"], room_id=room_id, type="room.updated", title=f"Room updated: {updates.get('name', room['name'])}")
            self.emit("rooms.changed", {"project_id": room["project_id"], "room_id": room_id})
        return self.get_room(room_id)

    def delete_room(self, room_id: str) -> dict[str, Any]:
        room = self.get_room(room_id)
        # keep messages soft? Studio owns this data; explicit deletion removes the room.
        for table in ("messages", "session_events", "sessions", "room_agents"):
            self.db.execute(f"DELETE FROM {table} WHERE room_id = ?", (room_id,))
        self.db.execute("DELETE FROM projects_rooms WHERE id = ?", (room_id,))
        self.add_timeline(project_id=room["project_id"], type="room.deleted", title=f"Room deleted: {room['name']}", payload={"room_id": room_id})
        self.emit("rooms.changed", {"project_id": room["project_id"], "room_id": room_id})
        return {"deleted": room_id}

    def assign_room_agents(self, room_id: str, agent_ids: list[str]) -> dict[str, Any]:
        room = self.get_room(room_id)
        cleaned: list[str] = []
        for raw in agent_ids:
            agent_id = str(raw).strip()
            if not agent_id or agent_id in cleaned:
                continue
            if not self.db.query_one("SELECT id FROM agents WHERE id = ?", (agent_id,)):
                raise ValueError(f"Unknown agent: {agent_id}")
            cleaned.append(agent_id)
        self.db.execute("DELETE FROM room_agents WHERE room_id = ?", (room_id,))
        for agent_id in cleaned:
            self.db.execute("INSERT OR IGNORE INTO room_agents (room_id,agent_id) VALUES (?,?)", (room_id, agent_id))
        self.add_timeline(project_id=room["project_id"], room_id=room_id, type="room.agents_updated", title=f"Room agents updated: {room['name']}", payload={"agent_ids": cleaned})
        self.emit("rooms.changed", {"project_id": room["project_id"], "room_id": room_id})
        return self.get_room(room_id)

    def link_room_files(self, room_id: str, files: list[str]) -> dict[str, Any]:
        room = self.get_room(room_id)
        existing = {item["path"]: item for item in room["linked_files"] if isinstance(item, dict) and item.get("path")}
        ts = now()
        commit = _git_head(room["project_path"])
        for raw in files:
            _, full, rel = self._project_and_path(room["project_id"], str(raw))
            if not full.is_file():
                raise ValueError(f"File not found in project: {rel}")
            existing[rel] = {"path": rel, "sha256": _sha256_bytes(full.read_bytes()), "commit": commit, "linked_at": ts}
        self.db.execute("UPDATE projects_rooms SET linked_files_json = ? WHERE id = ?", (_dumps(list(existing.values())), room_id))
        self.add_timeline(project_id=room["project_id"], room_id=room_id, type="room.files_linked", title=f"Files linked to {room['name']}", detail=", ".join(sorted(existing))[:500], payload={"files": sorted(existing)})
        self.emit("rooms.changed", {"project_id": room["project_id"], "room_id": room_id})
        return self.get_room(room_id)

    # -------------------------------------------------------------- messages
    def _message_from_row(self, row: dict[str, Any]) -> dict[str, Any]:
        item = dict(row)
        item["artifact"] = _loads(item.pop("artifact_json", "null"), None)
        item["requires_response"] = bool(item.get("requires_response", 1))
        return item

    def list_messages(self, room_id: str, limit: int = 300) -> list[dict[str, Any]]:
        self.get_room(room_id)
        rows = self.db.query(
            "SELECT * FROM (SELECT rowid AS rid, * FROM messages WHERE room_id = ? ORDER BY rowid DESC LIMIT ?) ORDER BY rid ASC",
            (room_id, max(1, min(int(limit), 1000))),
        )
        for row in rows:
            row.pop("rid", None)
        return [self._message_from_row(row) for row in rows]

    def _get_message(self, message_id: str) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM messages WHERE id = ?", (message_id,))
        if not row:
            raise KeyError(f"Message not found: {message_id}")
        return self._message_from_row(row)

    def _insert_message(self, room_id: str, *, sender_type: str, sender_id: str | None, sender_name: str, recipient_id: str, kind: str, content: str, artifact: Any = None, requires_response: bool = False, timeline: bool = True) -> dict[str, Any]:
        room_row = self.db.query_one("SELECT * FROM projects_rooms WHERE id = ?", (room_id,))
        if not room_row:
            raise KeyError(f"Room not found: {room_id}")
        session_id = room_row.get("active_session_id")
        if not session_id:
            session_id = _id("ses")
            self.db.execute("INSERT INTO sessions (id,room_id,title,created_at) VALUES (?,?,?,?)", (session_id, room_id, "Main", now()))
            self.db.execute("UPDATE projects_rooms SET active_session_id = ? WHERE id = ?", (session_id, room_id))
        message_id = _id("msg")
        created = now()
        self.db.execute(
            "INSERT INTO messages (id,room_id,session_id,sender_type,sender_id,sender_name,recipient_id,kind,content,artifact_json,requires_response,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (message_id, room_id, session_id, sender_type, sender_id, sender_name[:120], recipient_id or "all", kind, content, _dumps(artifact), 1 if requires_response else 0, created),
        )
        message = self._get_message(message_id)
        self._session_event(session_id, room_id, "message.created", {"message": message})
        if timeline:
            self.add_timeline(
                project_id=room_row["project_id"],
                room_id=room_id,
                agent_id=sender_id if sender_type == "agent" else None,
                type="agent.reply" if sender_type == "agent" else "message.created",
                title=f"{sender_name} -> {recipient_id or 'all'} ({kind})",
                detail=content[:400],
                payload={"message_id": message_id, "sender_type": sender_type, "kind": kind, "recipient_id": recipient_id or "all"},
            )
        self.emit("message.created", message)
        return message

    def post_message(self, room_id: str, data: dict[str, Any]) -> dict[str, Any]:
        content = str(data.get("content") or "").strip()
        if not content:
            raise ValueError("Message content is required.")
        room = self.get_room(room_id)
        recipient_id = str(data.get("recipient_id") or "all")
        if recipient_id != "all":
            self._get_agent(recipient_id)
        kind = str(data.get("kind") or "message")
        if kind not in {"message", "question", "report", "evidence", "decision", "command", "review_request"}:
            raise ValueError("Unsupported message kind.")
        artifact = data.get("artifact")
        requires = bool(data.get("requires_response", True))
        message = self._insert_message(
            room_id,
            sender_type=str(data.get("sender_type") or "user"),
            sender_id=data.get("sender_id"),
            sender_name=str(data.get("sender_name") or "You"),
            recipient_id=recipient_id,
            kind=kind,
            content=content,
            artifact=artifact,
            requires_response=requires,
        )
        if data.get("dispatch", True) and message["sender_type"] == "user" and requires:
            if room["auto_dispatch"] or recipient_id != "all":
                self.submit_dispatch(message["id"])
        return message

    def submit_dispatch(self, message_id: str) -> None:
        thread = threading.Thread(target=self._dispatch_safe, args=(message_id,), daemon=True)
        thread.start()

    def _dispatch_safe(self, message_id: str) -> None:
        try:
            self.dispatch_message(message_id)
        except Exception as exc:
            self.emit("dispatch.error", {"message_id": message_id, "error": f"{type(exc).__name__}: {exc}"})

    def _select_recipients(self, message: dict[str, Any]) -> list[dict[str, Any]]:
        room = self.get_room(message["room_id"])
        if message["recipient_id"] and message["recipient_id"] != "all":
            agent = self._get_agent(message["recipient_id"])
            return [agent]
        agents = [agent for agent in room["agents"] if agent["status"] not in {"paused", "disabled", "offline"}]
        return agents

    def _get_agent(self, agent_id: str) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM agents WHERE id = ?", (agent_id,))
        if not row:
            raise KeyError(f"Agent not found: {agent_id}")
        return self._agent_from_row(row)

    def _set_agent_status(self, agent_id: str, status: str, current_task: str = "") -> None:
        self.db.execute("UPDATE agents SET status = ?, current_task = ?, last_active_at = ? WHERE id = ?", (status, current_task[:500], now(), agent_id))
        agent = self._get_agent(agent_id)
        session_rows = self.db.query(
            "SELECT r.active_session_id AS sid, r.id AS room_id FROM room_agents ra JOIN projects_rooms r ON r.id = ra.room_id WHERE ra.agent_id = ?",
            (agent_id,),
        )
        for row in session_rows:
            if row.get("sid"):
                self._session_event(row["sid"], row["room_id"], "agent.status", {"agent_id": agent_id, "status": status, "current_task": current_task[:500]})
        self.emit("agents.changed", agent)

    def _invoke_agent(self, agent: dict[str, Any], room: dict[str, Any], project: dict[str, Any] | None, message: dict[str, Any]) -> AdapterReply:
        self._set_agent_status(agent["id"], "working", message.get("content", ""))
        provider = None
        if agent.get("provider_id"):
            row = self.db.query_one("SELECT * FROM providers WHERE id = ?", (agent["provider_id"],))
            provider = self._provider_from_row(row) if row else None
        engine = agent["engine"]
        try:
            if engine == "neuroforge":
                reply = neuroforge_core.respond(agent=agent, project=project, message=message.get("content", ""), kind=message.get("kind", "message"), bridge=self.bridge)
            elif engine in {"openai-compatible", "ollama-local"}:
                if not provider:
                    reply = AdapterReply(text="This agent has no provider configured.", ok=False, action="chat", evidence={"status": "not_executed"})
                else:
                    history = self.list_messages(room["id"], limit=14)
                    lines = [f"Room: {room['name']} | Project: {project['name'] if project else 'none'}" ]
                    for item in history:
                        lines.append(f"{item['sender_name']} [{item['kind']}]: {item['content'][:1200]}")
                    system_prompt = (
                        f"You are {agent['name']}, a {agent['role']} agent in NeuroForge Studio. "
                        "Be concise, evidence-based and honest about uncertainty. NeuroForge is optional assistance, not an authority; "
                        "do not claim actions or files you did not inspect."
                    )
                    completion = openai_compatible.chat_completion(
                        provider,
                        model=agent.get("model") or provider.get("config", {}).get("default_model", ""),
                        messages=[{"role": "system", "content": system_prompt}, {"role": "user", "content": "\n".join(lines)}],
                    )
                    self._audit(
                        provider_id=provider["id"],
                        provider_name=provider["name"],
                        host=completion.get("host") or urlparse(provider.get("base_url") or "").netloc,
                        model=agent.get("model") or "",
                        metadata={"kind": "chat_completion", "room_id": room["id"], "ok": completion.get("ok"), "latency_ms": completion.get("latency_ms"), "usage": completion.get("usage") or {}, "messages_sent": 2},
                    )
                    if completion.get("ok"):
                        reply = AdapterReply(text=completion["text"], ok=True, action="chat", evidence={"provider": provider["name"], "model": completion.get("model"), "latency_ms": completion.get("latency_ms"), "usage": completion.get("usage") or {}})
                    else:
                        reply = AdapterReply(text=f"Provider call failed: {completion.get('error', 'unknown error')}", ok=False, action="chat", evidence={"provider": provider["name"], "status": "failed", "latency_ms": completion.get("latency_ms")})
            elif engine in CLI_KINDS:
                if not provider:
                    reply = AdapterReply(text="This agent has no CLI provider configured.", ok=False, action="external-cli", evidence={"status": "not_executed"})
                else:
                    prompt = f"Room: {room['name']}\nProject: {project['path'] if project else ''}\nSender: {message.get('sender_name')}\nKind: {message.get('kind')}\nMessage:\n{message.get('content', '')}"
                    reply = cli_agents.respond(agent=agent, provider=provider, prompt=prompt, project_path=project["path"] if project else None)
                    self._audit(provider_id=provider["id"], provider_name=provider["name"], host="", model=agent.get("model") or "", metadata={"kind": "cli_agent", "room_id": room["id"], "ok": reply.ok, "status": reply.evidence.get("status")})
            else:
                reply = AdapterReply(text=f"Unsupported agent engine: {engine}", ok=False, action="unknown", evidence={"status": "not_supported"})
        except Exception as exc:
            reply = AdapterReply(text=f"Agent dispatch failed: {type(exc).__name__}: {exc}", ok=False, action="error", evidence={"status": "failed"})
        finally:
            self._set_agent_status(agent["id"], "idle", "")
        if reply.subagents and agent.get("subagent_visibility") in {"full", "partial"}:
            for child in reply.subagents:
                try:
                    self.register_subagent(agent["id"], child, project_id=room.get("project_id"))
                except Exception:
                    pass
        return reply

    def _post_agent_reply(self, room: dict[str, Any], agent: dict[str, Any], reply: AdapterReply, *, recipient_id: str = "all", kind: str | None = None) -> dict[str, Any]:
        message_kind = kind or ("report" if reply.action and reply.action != "chat" else "message")
        if message_kind not in {"message", "question", "report", "evidence", "decision", "command", "review_request"}:
            message_kind = "message"
        artifact = {"action": reply.action, "ok": reply.ok, "evidence": reply.evidence}
        return self._insert_message(
            room["id"],
            sender_type="agent",
            sender_id=agent["id"],
            sender_name=agent["name"],
            recipient_id=recipient_id,
            kind=message_kind,
            content=reply.text,
            artifact=artifact,
            requires_response=False,
        )

    def dispatch_message(self, message_id: str) -> list[dict[str, Any]]:
        message = self._get_message(message_id)
        if message["sender_type"] != "user":
            return []
        room = self.get_room(message["room_id"])
        project = self.get_project(room["project_id"])
        replies: list[dict[str, Any]] = []
        for agent in self._select_recipients(message):
            if agent["status"] in {"paused", "disabled", "offline"}:
                continue
            reply = self._invoke_agent(agent, room, project, message)
            posted = self._post_agent_reply(room, agent, reply, recipient_id=message.get("sender_id") or "all")
            replies.append(posted)
        if not replies:
            self._session_event(room["active_session_id"], room["id"], "dispatch.empty", {"message_id": message_id})
        return replies

    def request_review(self, room_id: str, message_id: str, reviewer_agent_id: str, note: str = "") -> dict[str, Any]:
        room = self.get_room(room_id)
        original = self._get_message(message_id)
        reviewer = self._get_agent(reviewer_agent_id)
        if original["room_id"] != room_id:
            raise ValueError("Reviewed message does not belong to this room.")
        content = f"Cross-agent review requested for {original['sender_name']}'s {original['kind']}. {note}".strip()
        message = self._insert_message(
            room_id,
            sender_type="user",
            sender_id=None,
            sender_name="Studio Review",
            recipient_id=reviewer["id"],
            kind="review_request",
            content=content,
            artifact={"review_of": message_id, "original_artifact": original.get("artifact")},
            requires_response=True,
        )
        self.submit_dispatch(message["id"])
        self.add_timeline(project_id=room["project_id"], room_id=room_id, agent_id=reviewer["id"], type="review.requested", title=f"Review requested from {reviewer['name']}", detail=content[:300], payload={"message_id": message_id, "reviewer_id": reviewer["id"]})
        return message

    def project_session(self, room_id: str) -> dict[str, Any]:
        room = self.get_room(room_id)
        session_id = room.get("active_session_id")
        events = self.db.query("SELECT * FROM session_events WHERE session_id = ? ORDER BY id ASC LIMIT 1000", (session_id,))
        for event in events:
            event["payload"] = _loads(event.pop("payload_json", "{}"), {})
        projection: dict[str, Any] = {"messages": [], "agents": {}, "artifacts": []}
        for event in events:
            if event["type"] == "message.created":
                msg = event["payload"].get("message") or {}
                projection["messages"].append(msg)
                if msg.get("artifact") not in (None, {}, []):
                    projection["artifacts"].append({"message_id": msg.get("id"), "sender_name": msg.get("sender_name"), "artifact": msg.get("artifact")})
            elif event["type"] == "agent.status":
                projection["agents"][event["payload"].get("agent_id", "")] = {"status": event["payload"].get("status"), "current_task": event["payload"].get("current_task", "")}
        return {"room_id": room_id, "session_id": session_id, "events": events, "projection": projection}

    # ---------------------------------------------------------------- agents
    def _agent_from_row(self, row: dict[str, Any]) -> dict[str, Any]:
        item = dict(row)
        item["config"] = _loads(item.pop("config_json", "{}"), {})
        item["capabilities"] = _loads(item.pop("capabilities_json", "{}"), {})
        provider = self.db.query_one("SELECT name, kind FROM providers WHERE id = ?", (item.get("provider_id"),)) if item.get("provider_id") else None
        item["provider_name"] = provider["name"] if provider else ""
        item["provider_kind"] = provider["kind"] if provider else ""
        return item

    def list_agents(self) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM agents ORDER BY CASE WHEN parent_agent_id IS NULL THEN 0 ELSE 1 END, name")
        result = []
        for row in rows:
            agent = self._agent_from_row(row)
            count = self.db.query_one("SELECT COUNT(*) AS n FROM messages WHERE sender_type = 'agent' AND sender_id = ?", (agent["id"],))
            actions = self.db.query_one("SELECT COUNT(*) AS n FROM timeline_events WHERE agent_id = ? AND type = 'agent.reply'", (agent["id"],))
            rooms = self.db.query("SELECT room_id FROM room_agents WHERE agent_id = ?", (agent["id"],))
            agent["usage"] = {"messages": int((count or {}).get("n", 0)), "actions": int((actions or {}).get("n", 0)), "tokens": None}
            agent["room_ids"] = [room["room_id"] for room in rooms]
            result.append(agent)
        return result

    def create_agent(self, data: dict[str, Any]) -> dict[str, Any]:
        name = str(data.get("name") or "").strip()
        if not name:
            raise ValueError("Agent name is required.")
        provider_id = data.get("provider_id")
        provider = None
        if provider_id:
            row = self.db.query_one("SELECT * FROM providers WHERE id = ?", (provider_id,))
            if not row:
                raise ValueError(f"Unknown provider: {provider_id}")
            provider = self._provider_from_row(row)
        engine = str(data.get("engine") or (provider["kind"] if provider else "neuroforge")).strip()
        if engine not in {"neuroforge", "openai-compatible", "ollama-local", "opencode", "claude-code", "codex", "studio-workflow", "subagent"}:
            raise ValueError(f"Unsupported agent engine: {engine}")
        if provider and engine in {"openai-compatible", "ollama-local", "opencode", "claude-code", "codex", "neuroforge"} and provider["kind"] != engine:
            raise ValueError(f"Engine '{engine}' does not match provider kind '{provider['kind']}'.")
        model = str(data.get("model") or "").strip()
        if not model and engine == "neuroforge":
            model = f"neuroforge-{self.bridge.version()}"
        if not model and engine in {"openai-compatible", "ollama-local"}:
            raise ValueError("Model name is required for HTTP model providers.")
        visibility = str(data.get("subagent_visibility") or "unavailable")
        if visibility not in {"full", "partial", "unavailable"}:
            raise ValueError("subagent_visibility must be full, partial or unavailable.")
        config = data.get("config") or {}
        capabilities = data.get("capabilities") or (provider.get("capabilities") if provider else {}) or {}
        agent_id = _id("agt")
        ts = now()
        self.db.execute(
            "INSERT INTO agents (id,name,engine,provider_id,model,role,status,current_task,parent_agent_id,subagent_visibility,config_json,capabilities_json,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (agent_id, name[:120], engine, provider_id, model, str(data.get("role") or "Engineer")[:60], "idle", "", None, visibility, _dumps(config), _dumps(capabilities), ts),
        )
        self.add_timeline(type="agent.created", title=f"Agent added: {name}", detail=f"{engine} / {model or 'n/a'} / {data.get('role') or 'Engineer'}", payload={"agent_id": agent_id, "engine": engine})
        self.emit("agents.changed", {"agent_id": agent_id})
        return self._get_agent(agent_id)

    def update_agent(self, agent_id: str, data: dict[str, Any]) -> dict[str, Any]:
        agent = self._get_agent(agent_id)
        updates: dict[str, Any] = {}
        for key in ("name", "model", "role", "current_task"):
            if key in data and data[key] is not None:
                updates[key] = str(data[key])
        if "config" in data:
            updates["config_json"] = _dumps(data["config"] or {})
        if "status" in data:
            status = str(data["status"])
            if status not in {"idle", "working", "waiting", "paused", "offline", "disabled", "done", "failed"}:
                raise ValueError("Unsupported agent status.")
            updates["status"] = status
        if updates:
            assignments = ", ".join(f"{key} = ?" for key in updates)
            self.db.execute(f"UPDATE agents SET {assignments} WHERE id = ?", [*updates.values(), agent_id])
            self.add_timeline(agent_id=agent_id, type="agent.updated", title=f"Agent updated: {updates.get('name', agent['name'])}", payload={"agent_id": agent_id})
            self.emit("agents.changed", {"agent_id": agent_id})
        return self._get_agent(agent_id)

    def agent_action(self, agent_id: str, action: str) -> dict[str, Any]:
        agent = self._get_agent(agent_id)
        action = action.strip().lower()
        if action in {"start", "resume"}:
            if agent["status"] == "disabled":
                raise ValueError("Agent is disabled; enable it first.")
            self._set_agent_status(agent_id, "idle", "")
        elif action == "pause":
            self._set_agent_status(agent_id, "paused", agent.get("current_task", ""))
        elif action == "stop":
            self._set_agent_status(agent_id, "idle", "")
        else:
            raise ValueError("Action must be start, pause, resume or stop.")
        updated = self._get_agent(agent_id)
        self.add_timeline(project_id=None, agent_id=agent_id, type=f"agent.{action}", title=f"Agent {action}: {updated['name']}")
        return updated

    def delete_agent(self, agent_id: str) -> dict[str, Any]:
        agent = self._get_agent(agent_id)
        if agent.get("config", {}).get("builtin"):
            raise ValueError("Built-in NeuroForge agents cannot be deleted; pause them instead.")
        # remove children first
        children = self.db.query("SELECT id FROM agents WHERE parent_agent_id = ?", (agent_id,))
        for child in children:
            self.db.execute("DELETE FROM room_agents WHERE agent_id = ?", (child["id"],))
            self.db.execute("DELETE FROM agents WHERE id = ?", (child["id"],))
        self.db.execute("DELETE FROM room_agents WHERE agent_id = ?", (agent_id,))
        self.db.execute("DELETE FROM agents WHERE id = ?", (agent_id,))
        self.add_timeline(agent_id=None, type="agent.deleted", title=f"Agent removed: {agent['name']}")
        self.emit("agents.changed", {"agent_id": agent_id})
        return {"deleted": agent_id}

    def agent_message(self, agent_id: str, content: str, project_id: str | None = None, room_id: str | None = None) -> dict[str, Any]:
        agent = self._get_agent(agent_id)
        if room_id:
            room = self.get_room(room_id)
            if agent_id not in [item["id"] for item in room["agents"]]:
                self.assign_room_agents(room_id, [*[item["id"] for item in room["agents"]], agent_id])
        else:
            projects = self.list_projects()
            if not projects:
                raise ValueError("Open a project first, then message the agent.")
            project = self.get_project(project_id) if project_id else projects[0]
            existing = self.db.query_one("SELECT id FROM projects_rooms WHERE project_id = ? AND kind = 'personal' AND name = ?", (project["id"], f"Direct: {agent['name']}"))
            if existing:
                room = self.get_room(existing["id"])
                if agent_id not in [item["id"] for item in room["agents"]]:
                    room = self.assign_room_agents(room["id"], [agent_id])
            else:
                room = self.create_room(project["id"], {"name": f"Direct: {agent['name']}", "kind": "personal", "category": "Direct", "auto_dispatch": True, "agent_ids": [agent_id]})
        message = self.post_message(room["id"], {"content": content, "recipient_id": agent_id})
        return {"room": room, "message": message}

    def _agent_tree_nodes(self, rows: list[dict[str, Any]], parent_id: str | None) -> list[dict[str, Any]]:
        nodes = []
        for agent in rows:
            if agent.get("parent_agent_id") == parent_id:
                node = dict(agent)
                node["children"] = self._agent_tree_nodes(rows, agent["id"])
                nodes.append(node)
        return nodes

    def agent_tree(self) -> dict[str, Any]:
        rows = self.list_agents()
        roots = self._agent_tree_nodes(rows, None)
        return {"roots": roots, "total": len(rows), "note": "Children are shown only when an engine reports lineage or Studio itself creates a workflow child. No subagents are fabricated for engines with subagent_visibility=unavailable."}

    def list_subagents(self, agent_id: str) -> dict[str, Any]:
        agent = self._get_agent(agent_id)
        rows = self.db.query("SELECT * FROM agents WHERE parent_agent_id = ? ORDER BY created_at", (agent_id,))
        children = []
        for row in rows:
            child = self._agent_from_row(row)
            child["children"] = self.list_subagents(child["id"])["subagents"]
            children.append(child)
        return {
            "agent": agent,
            "visibility": agent.get("subagent_visibility", "unavailable"),
            "subagents": children,
            "note": "This engine does not expose subagent lineage to Studio." if agent.get("subagent_visibility") == "unavailable" else "Lineage reported by the engine or created by Studio workflows.",
        }

    def register_subagent(self, parent_agent_id: str, data: dict[str, Any], project_id: str | None = None) -> dict[str, Any]:
        parent = self._get_agent(parent_agent_id)
        if parent.get("subagent_visibility") == "unavailable":
            raise ValueError("Parent agent reports subagent_visibility=unavailable; Studio will not fabricate children.")
        name = str(data.get("name") or "").strip()
        if not name:
            raise ValueError("Subagent name is required.")
        visibility = str(data.get("visibility") or ("full" if parent.get("subagent_visibility") == "full" else "partial"))
        if visibility not in {"full", "partial", "unavailable"}:
            raise ValueError("visibility must be full, partial or unavailable.")
        child_id = _id("agt")
        ts = now()
        status = str(data.get("status") or "done")
        self.db.execute(
            "INSERT INTO agents (id,name,engine,provider_id,model,role,status,current_task,parent_agent_id,subagent_visibility,config_json,capabilities_json,created_at,last_active_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (child_id, name[:120], "subagent", None, parent.get("model") or "", str(data.get("role") or "Subagent")[:60], status, str(data.get("task") or "")[:500], parent_agent_id, visibility, _dumps({"reported": True}), "{}", ts, ts),
        )
        child = self._get_agent(child_id)
        self.add_timeline(project_id=project_id, agent_id=child_id, type="subagent.registered", title=f"Subagent registered: {child['name']}", detail=f"Parent: {parent['name']}", payload={"parent_agent_id": parent_agent_id, "visibility": visibility})
        self.emit("agents.changed", {"agent_id": child_id, "parent_agent_id": parent_agent_id})
        return child

    # ------------------------------------------------------------- providers
    def _provider_from_row(self, row: dict[str, Any]) -> dict[str, Any]:
        item = dict(row)
        item["models"] = _loads(item.pop("models_json", "[]"), [])
        item["capabilities"] = _loads(item.pop("capabilities_json", "{}"), {})
        item["config"] = _loads(item.pop("config_json", "{}"), {})
        item["has_key"] = vault.has_secret(item["id"])
        return item

    def list_providers(self) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM providers ORDER BY CASE kind WHEN 'neuroforge' THEN 0 ELSE 1 END, name")
        return [self._provider_from_row(row) for row in rows]

    def get_provider(self, provider_id: str) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM providers WHERE id = ?", (provider_id,))
        if not row:
            raise KeyError(f"Provider not found: {provider_id}")
        return self._provider_from_row(row)

    def create_provider(self, data: dict[str, Any]) -> dict[str, Any]:
        kind = str(data.get("kind") or "").strip()
        if kind not in SUPPORTED_PROVIDER_KINDS:
            raise ValueError(f"Unsupported provider kind: {kind}")
        name = str(data.get("name") or "").strip()
        if not name:
            raise ValueError("Provider name is required.")
        provider_id = _id("prv")
        ts = now()
        base_url = str(data.get("base_url") or "").strip()
        self.db.execute(
            "INSERT INTO providers (id,name,kind,base_url,models_json,capabilities_json,config_json,status,created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (provider_id, name[:120], kind, base_url, _dumps(data.get("models") or []), _dumps(data.get("capabilities") or {}), _dumps(data.get("config") or {}), "unknown", ts),
        )
        self.add_timeline(type="provider.created", title=f"Provider added: {name}", detail=f"{kind} {base_url}".strip(), payload={"provider_id": provider_id, "kind": kind})
        self.emit("providers.changed", {"provider_id": provider_id})
        return self.get_provider(provider_id)

    def update_provider(self, provider_id: str, data: dict[str, Any]) -> dict[str, Any]:
        provider = self.get_provider(provider_id)
        updates: dict[str, Any] = {}
        for key in ("name", "base_url", "status"):
            if key in data and data[key] is not None:
                updates[key] = str(data[key])
        if "models" in data:
            updates["models_json"] = _dumps(data["models"] or [])
        if "config" in data:
            merged = {**(provider.get("config") or {}), **(data["config"] or {})}
            updates["config_json"] = _dumps(merged)
        if "capabilities" in data:
            updates["capabilities_json"] = _dumps(data["capabilities"] or {})
        if updates:
            assignments = ", ".join(f"{key} = ?" for key in updates)
            self.db.execute(f"UPDATE providers SET {assignments} WHERE id = ?", [*updates.values(), provider_id])
            self.add_timeline(type="provider.updated", title=f"Provider updated: {updates.get('name', provider['name'])}", payload={"provider_id": provider_id})
            self.emit("providers.changed", {"provider_id": provider_id})
        return self.get_provider(provider_id)

    def delete_provider(self, provider_id: str) -> dict[str, Any]:
        provider = self.get_provider(provider_id)
        if provider["kind"] == "neuroforge":
            raise ValueError("The bundled NeuroForge provider cannot be deleted.")
        attached = self.db.query("SELECT id, name FROM agents WHERE provider_id = ?", (provider_id,))
        if attached:
            raise ValueError(f"Provider is used by agents: {', '.join(item['name'] for item in attached)}")
        vault.delete_secret(provider_id)
        self.db.execute("DELETE FROM providers WHERE id = ?", (provider_id,))
        self.add_timeline(type="provider.deleted", title=f"Provider removed: {provider['name']}")
        self.emit("providers.changed", {"provider_id": provider_id})
        return {"deleted": provider_id}

    def test_provider(self, provider_id: str, api_key: str | None = None, save_key: bool = False) -> dict[str, Any]:
        provider = self.get_provider(provider_id)
        if api_key and save_key:
            self.set_provider_key(provider_id, api_key)
        result = openai_compatible.test_provider(provider, api_key)
        status = "available" if result.get("ok") else "unavailable"
        updates: dict[str, Any] = {"status = ?": status, "last_checked_at = ?": now()}
        if isinstance(result.get("models"), list):
            updates["models_json = ?"] = _dumps(result["models"])
        if isinstance(result.get("capabilities"), dict):
            merged = {**(provider.get("capabilities") or {}), **result["capabilities"]}
            updates["capabilities_json = ?"] = _dumps(merged)
        assignments = ", ".join(updates.keys())
        self.db.execute(f"UPDATE providers SET {assignments} WHERE id = ?", [*updates.values(), provider_id])
        host = result.get("host") or urlparse(provider.get("base_url") or "").netloc
        provider_models = provider.get("models") or []
        self._audit(provider_id=provider_id, provider_name=provider["name"], host=host, model=provider_models[0] if provider_models else "", metadata={"kind": "provider_test", "ok": result.get("ok"), "latency_ms": result.get("latency_ms"), "http_status": result.get("http_status")})
        self.add_timeline(type="provider.tested", title=f"Provider tested: {provider['name']}", detail=f"{status} {('(' + str(result.get('latency_ms')) + 'ms)') if result.get('latency_ms') is not None else ''}".strip(), payload={"provider_id": provider_id, "ok": result.get("ok"), "status": status})
        self.emit("providers.changed", {"provider_id": provider_id, "result": result})
        updated = self.get_provider(provider_id)
        return {"provider": updated, "result": result}

    def set_provider_key(self, provider_id: str, api_key: str) -> dict[str, Any]:
        self.get_provider(provider_id)
        status = vault.status()
        if not status.get("available"):
            raise RuntimeError(f"Secure vault is unavailable: {status.get('detail')}")
        vault.set_secret(provider_id, api_key)
        self.add_timeline(type="provider.key_stored", title="Provider key stored in OS vault", detail=f"Provider: {self.get_provider(provider_id)['name']}", payload={"provider_id": provider_id})
        self.emit("providers.changed", {"provider_id": provider_id})
        return {"stored": True, "has_key": True, "vault": status}

    def delete_provider_key(self, provider_id: str) -> dict[str, Any]:
        self.get_provider(provider_id)
        removed = vault.delete_secret(provider_id)
        self.add_timeline(type="provider.key_removed", title="Provider key removed from OS vault", payload={"provider_id": provider_id})
        self.emit("providers.changed", {"provider_id": provider_id})
        return {"removed": removed, "has_key": vault.has_secret(provider_id)}

    def integrations(self) -> dict[str, Any]:
        try:
            from neuroforge.mcp import TOOL_SCHEMAS  # type: ignore

            tools = sorted(TOOL_SCHEMAS.keys())
        except Exception:
            tools = []
        frozen = bool(getattr(sys, "frozen", False))
        if frozen:
            command = sys.executable
            base_args = ["mcp", "--project", "<PROJECT_PATH>"]
            source_cmd = None
        else:
            command = sys.executable
            base_args = ["-m", "neuroforge", "mcp", "--project", "<PROJECT_PATH>"]
            source_cmd = f'"{sys.executable}" -m neuroforge mcp --project "<PROJECT_PATH>"'
        return {
            "mcp_command": {"command": command, "args": base_args},
            "source_command": source_cmd,
            "tool_count": len(tools),
            "tools": tools,
            "clients": {
                "opencode": {"mcp": {"neuroforge": {"type": "local", "command": command, "args": base_args, "enabled": True}}},
                "claude-code": {"mcpServers": {"neuroforge": {"command": command, "args": base_args}}},
                "codex": {"mcp_servers": {"neuroforge": {"command": command, "args": base_args}}},
            },
            "note": "Replace <PROJECT_PATH> with the target project folder. The MCP server runs NeuroForge over stdio using the bundled runtime; no separate Python or repository checkout is required.",
        }

    # ------------------------------------------------------------------ tasks
    def _task_from_row(self, row: dict[str, Any]) -> dict[str, Any]:
        return dict(row)

    def list_tasks(self, project_id: str) -> list[dict[str, Any]]:
        self.get_project(project_id)
        return [self._task_from_row(row) for row in self.db.query("SELECT * FROM tasks WHERE project_id = ? ORDER BY created_at DESC", (project_id,))]

    def create_task(self, project_id: str, data: dict[str, Any]) -> dict[str, Any]:
        self.get_project(project_id)
        title = str(data.get("title") or "").strip()
        if not title:
            raise ValueError("Task title is required.")
        status = str(data.get("status") or "backlog")
        if status not in TASK_STATUSES:
            raise ValueError("Task status must be backlog, in_progress, review, done or blocked.")
        room_id = data.get("room_id")
        if room_id:
            self.get_room(room_id)
        owner = data.get("owner_agent_id")
        if owner:
            self._get_agent(owner)
        task_id = _id("task")
        ts = now()
        self.db.execute(
            "INSERT INTO tasks (id,project_id,room_id,title,description,status,owner_agent_id,priority,evidence,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (task_id, project_id, room_id, title[:240], str(data.get("description") or ""), status, owner, str(data.get("priority") or "normal"), str(data.get("evidence") or ""), ts, ts),
        )
        task = self.db.query_one("SELECT * FROM tasks WHERE id = ?", (task_id,)) or {}
        self.add_timeline(project_id=project_id, room_id=room_id, agent_id=owner, type="task.created", title=f"Task created: {title}", detail=status, payload={"task_id": task_id})
        self.emit("tasks.changed", task)
        return task

    def update_task(self, task_id: str, data: dict[str, Any]) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM tasks WHERE id = ?", (task_id,))
        if not row:
            raise KeyError(f"Task not found: {task_id}")
        updates: dict[str, Any] = {}
        for key in ("title", "description", "status", "priority", "evidence", "owner_agent_id", "room_id"):
            if key in data:
                value = data[key]
                if key == "status" and value not in TASK_STATUSES:
                    raise ValueError("Invalid task status.")
                if key == "owner_agent_id" and value:
                    self._get_agent(str(value))
                updates[key] = value
        if updates:
            updates["updated_at"] = now()
            assignments = ", ".join(f"{key} = ?" for key in updates)
            self.db.execute(f"UPDATE tasks SET {assignments} WHERE id = ?", [*updates.values(), task_id])
            task = self.db.query_one("SELECT * FROM tasks WHERE id = ?", (task_id,)) or {}
            self.add_timeline(project_id=task["project_id"], room_id=task.get("room_id"), agent_id=task.get("owner_agent_id"), type="task.updated", title=f"Task updated: {task['title']}", detail=f"status={task['status']}", payload={"task_id": task_id})
            self.emit("tasks.changed", task)
            return task
        return row

    def delete_task(self, task_id: str) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM tasks WHERE id = ?", (task_id,))
        if not row:
            raise KeyError(f"Task not found: {task_id}")
        self.db.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        self.add_timeline(project_id=row["project_id"], type="task.deleted", title=f"Task deleted: {row['title']}", payload={"task_id": task_id})
        self.emit("tasks.changed", {"id": task_id, "deleted": True})
        return {"deleted": task_id}

    # -------------------------------------------------------------- workflows
    def _normalize_nodes(self, nodes: Any) -> list[dict[str, Any]]:
        if not isinstance(nodes, list):
            raise ValueError("Workflow nodes must be a list.")
        clean = []
        for index, raw in enumerate(nodes):
            if not isinstance(raw, dict):
                raise ValueError("Each workflow node must be an object.")
            title = str(raw.get("title") or f"Step {index + 1}").strip()
            agent_id = str(raw.get("agent_id") or "").strip()
            if not agent_id:
                raise ValueError("Each workflow step needs an agent_id.")
            self._get_agent(agent_id)
            instruction = str(raw.get("instruction") or title).strip()
            clean.append({"id": str(raw.get("id") or f"step-{index + 1}"), "title": title[:160], "agent_id": agent_id, "instruction": instruction[:4000], "stop_on_failure": bool(raw.get("stop_on_failure", False))})
        return clean

    def _workflow_from_row(self, row: dict[str, Any]) -> dict[str, Any]:
        item = dict(row)
        item["nodes"] = _loads(item.pop("nodes_json", "[]"), [])
        runs = self.db.query("SELECT * FROM workflow_runs WHERE workflow_id = ? ORDER BY created_at DESC LIMIT 5", (item["id"],))
        for run in runs:
            run["result"] = _loads(run.pop("result_json", "{}"), {})
        item["recent_runs"] = runs
        return item

    def list_workflows(self, project_id: str) -> list[dict[str, Any]]:
        self.get_project(project_id)
        rows = self.db.query("SELECT * FROM workflows WHERE project_id = ? ORDER BY updated_at DESC", (project_id,))
        return [self._workflow_from_row(row) for row in rows]

    def create_workflow(self, project_id: str, data: dict[str, Any]) -> dict[str, Any]:
        self.get_project(project_id)
        name = str(data.get("name") or "").strip()
        if not name:
            raise ValueError("Workflow name is required.")
        nodes = self._normalize_nodes(data.get("nodes") or [])
        workflow_id = _id("wf")
        ts = now()
        self.db.execute("INSERT INTO workflows (id,project_id,name,description,nodes_json,created_at,updated_at) VALUES (?,?,?,?,?,?,?)", (workflow_id, project_id, name[:160], str(data.get("description") or ""), _dumps(nodes), ts, ts))
        self.add_timeline(project_id=project_id, type="workflow.created", title=f"Workflow created: {name}", detail=f"{len(nodes)} step(s)", payload={"workflow_id": workflow_id})
        self.emit("workflows.changed", {"project_id": project_id})
        row = self.db.query_one("SELECT * FROM workflows WHERE id = ?", (workflow_id,)) or {}
        return self._workflow_from_row(row)

    def update_workflow(self, workflow_id: str, data: dict[str, Any]) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM workflows WHERE id = ?", (workflow_id,))
        if not row:
            raise KeyError(f"Workflow not found: {workflow_id}")
        updates: dict[str, Any] = {}
        if "name" in data and data["name"]:
            updates["name"] = str(data["name"])[:160]
        if "description" in data:
            updates["description"] = str(data["description"])
        if "nodes" in data:
            updates["nodes_json"] = _dumps(self._normalize_nodes(data["nodes"]))
        if updates:
            updates["updated_at"] = now()
            assignments = ", ".join(f"{key} = ?" for key in updates)
            self.db.execute(f"UPDATE workflows SET {assignments} WHERE id = ?", [*updates.values(), workflow_id])
            self.add_timeline(project_id=row["project_id"], type="workflow.updated", title=f"Workflow updated: {updates.get('name', row['name'])}", payload={"workflow_id": workflow_id})
            self.emit("workflows.changed", {"project_id": row["project_id"]})
        refreshed = self.db.query_one("SELECT * FROM workflows WHERE id = ?", (workflow_id,)) or {}
        return self._workflow_from_row(refreshed)

    def delete_workflow(self, workflow_id: str) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM workflows WHERE id = ?", (workflow_id,))
        if not row:
            raise KeyError(f"Workflow not found: {workflow_id}")
        self.db.execute("DELETE FROM workflow_runs WHERE workflow_id = ?", (workflow_id,))
        self.db.execute("DELETE FROM workflows WHERE id = ?", (workflow_id,))
        self.add_timeline(project_id=row["project_id"], type="workflow.deleted", title=f"Workflow deleted: {row['name']}", payload={"workflow_id": workflow_id})
        self.emit("workflows.changed", {"project_id": row["project_id"]})
        return {"deleted": workflow_id}

    def run_workflow(self, workflow_id: str) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM workflows WHERE id = ?", (workflow_id,))
        if not row:
            raise KeyError(f"Workflow not found: {workflow_id}")
        workflow = self._workflow_from_row(row)
        project = self.get_project(workflow["project_id"])
        nodes = workflow["nodes"]
        if not nodes:
            raise ValueError("Workflow has no steps to run.")
        runner = self.create_agent({"name": f"Workflow: {workflow['name']}", "engine": "studio-workflow", "role": "Orchestrator", "model": "studio-workflow", "subagent_visibility": "full", "config": {"workflow_id": workflow_id, "runner": True}})
        self._set_agent_status(runner["id"], "working", workflow["name"])
        agent_ids = sorted({node["agent_id"] for node in nodes})
        room = self.create_room(project["id"], {"name": f"Workflow: {workflow['name']}", "kind": "task", "category": "Automations", "description": f"Run of workflow {workflow['name']}", "agent_ids": agent_ids, "auto_dispatch": False})
        run_id = _id("run")
        ts = now()
        self.db.execute("INSERT INTO workflow_runs (id,workflow_id,status,result_json,created_at) VALUES (?,?,?,?,?)", (run_id, workflow_id, "running", "{}", ts))
        steps: list[dict[str, Any]] = []
        all_ok = True
        for index, node in enumerate(nodes):
            agent = self._get_agent(node["agent_id"])
            child = self.register_subagent(runner["id"], {"name": f"{node['title']} ({agent['name']})", "role": agent["role"], "task": node["instruction"], "status": "working", "visibility": "full"}, project_id=project["id"])
            self._set_agent_status(child["id"], "working", node["instruction"])
            prompt_message = {"content": node["instruction"], "kind": "command", "sender_name": "Workflow", "sender_type": "user", "id": run_id}
            reply = self._invoke_agent(agent, room, project, prompt_message)
            posted = self._post_agent_reply(room, agent, reply, recipient_id="all", kind="report")
            self.db.execute("UPDATE agents SET status = ?, current_task = ? WHERE id = ?", ("done" if reply.ok else "failed", node["instruction"][:500], child["id"]))
            self.emit("agents.changed", self._get_agent(child["id"]))
            if not reply.ok:
                all_ok = False
            steps.append({"index": index, "node": node, "agent_id": agent["id"], "agent_name": agent["name"], "subagent_id": child["id"], "ok": reply.ok, "action": reply.action, "evidence": reply.evidence, "message_id": posted["id"], "reply_preview": reply.text[:1000]})
            if not reply.ok and node.get("stop_on_failure"):
                break
        status = "completed" if all_ok else "completed_with_errors"
        finished = now()
        result = {"runner_agent_id": runner["id"], "room_id": room["id"], "steps": steps, "all_ok": all_ok}
        self.db.execute("UPDATE workflow_runs SET status = ?, result_json = ?, finished_at = ? WHERE id = ?", (status, _dumps(result), finished, run_id))
        self._set_agent_status(runner["id"], "idle", "")
        self.db.execute("UPDATE agents SET current_task = ? WHERE id = ?", (f"Completed run {run_id} ({status})", runner["id"]))
        self.add_timeline(project_id=project["id"], room_id=room["id"], agent_id=runner["id"], type="workflow.completed", title=f"Workflow run {status}: {workflow['name']}", detail=f"{len(steps)} step(s), all_ok={all_ok}", payload={"workflow_id": workflow_id, "run_id": run_id, "status": status})
        self.emit("workflows.changed", {"project_id": project["id"], "run_id": run_id})
        run = self.db.query_one("SELECT * FROM workflow_runs WHERE id = ?", (run_id,)) or {}
        run["result"] = _loads(run.pop("result_json", "{}"), {})
        return run

    # ------------------------------------------------------------- benchmarks
    def _benchmark_from_row(self, row: dict[str, Any]) -> dict[str, Any]:
        item = dict(row)
        item["result"] = _loads(item.pop("result_json", "{}"), {})
        item["measured_improvement"] = bool(item.get("measured_improvement")) if item.get("measured_improvement") is not None else None
        return item

    def list_benchmarks(self, project_id: str) -> list[dict[str, Any]]:
        self.get_project(project_id)
        return [self._benchmark_from_row(row) for row in self.db.query("SELECT * FROM benchmarks WHERE project_id = ? ORDER BY created_at DESC", (project_id,))]

    def run_benchmark(self, project_id: str, runs: int = 2, label: str = "Studio run") -> dict[str, Any]:
        project = self.get_project(project_id)
        runs = max(1, min(int(runs), 10))
        result = self.bridge.benchmark_ai_first(project["path"], runs=runs)
        data = result.get("data")
        if not isinstance(data, dict):
            raise RuntimeError(f"NeuroForge benchmark failed: {result.get('stderr') or result.get('parse_error') or 'no JSON output'}")
        measured = data.get("measured_improvement")
        previous = self.db.query_one("SELECT * FROM benchmarks WHERE project_id = ? ORDER BY created_at DESC LIMIT 1", (project_id,))
        regression = False
        if previous is not None:
            prev_measured = bool(previous.get("measured_improvement"))
            regression = prev_measured and measured is False
        benchmark_id = _id("bench")
        ts = now()
        self.db.execute("INSERT INTO benchmarks (id,project_id,label,runs,result_json,measured_improvement,created_at) VALUES (?,?,?,?,?,?,?)", (benchmark_id, project_id, str(label)[:160], runs, _dumps(data), 1 if measured else 0 if measured is not None else None, ts))
        self.add_timeline(project_id=project_id, type="benchmark.completed", title=f"AI-First benchmark finished: {label}", detail=f"runs={runs}, measured_improvement={measured}, regression={regression}", payload={"benchmark_id": benchmark_id, "runs": runs, "measured_improvement": measured, "regression": regression})
        self.emit("benchmarks.changed", {"project_id": project_id, "benchmark_id": benchmark_id})
        record = self.db.query_one("SELECT * FROM benchmarks WHERE id = ?", (benchmark_id,)) or {}
        parsed = self._benchmark_from_row(record)
        parsed["regression"] = regression
        parsed["method"] = data.get("method")
        return parsed

    # --------------------------------------------------------- change control
    def _snapshot_from_row(self, row: dict[str, Any]) -> dict[str, Any]:
        item = dict(row)
        item["exists_on_disk"] = Path(item["snapshot_path"]).is_file() if item.get("snapshot_path") else False
        return item

    def list_snapshots(self, project_id: str) -> list[dict[str, Any]]:
        self.get_project(project_id)
        rows = self.db.query("SELECT * FROM file_snapshots WHERE project_id = ? ORDER BY created_at DESC LIMIT 200", (project_id,))
        return [self._snapshot_from_row(row) for row in rows]

    def create_snapshot(self, project_id: str, paths: list[str], note: str = "") -> list[dict[str, Any]]:
        project = self.get_project(project_id)
        if not paths:
            raise ValueError("At least one project file path is required.")
        snap_dir = self.settings.snapshots_dir / project_id
        snap_dir.mkdir(parents=True, exist_ok=True)
        commit = _git_head(project["path"])
        created: list[dict[str, Any]] = []
        for raw in paths:
            _, full, rel = self._project_and_path(project_id, str(raw))
            if not full.is_file():
                raise ValueError(f"File not found in project: {rel}")
            data = full.read_bytes()
            snapshot_id = _id("snap")
            target = snap_dir / f"{snapshot_id}_{full.name}"
            target.write_bytes(data)
            ts = now()
            self.db.execute(
                "INSERT INTO file_snapshots (id,project_id,rel_path,snapshot_path,sha256,size,git_commit,note,created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (snapshot_id, project_id, rel, str(target), _sha256_bytes(data), len(data), commit, str(note or ""), ts),
            )
            row = self.db.query_one("SELECT * FROM file_snapshots WHERE id = ?", (snapshot_id,)) or {}
            created.append(self._snapshot_from_row(row))
        self.add_timeline(project_id=project_id, type="change.snapshot", title=f"Snapshot saved ({len(created)} file(s))", detail=", ".join(item["rel_path"] for item in created)[:400], payload={"snapshot_ids": [item["id"] for item in created], "note": note})
        self.emit("changes.changed", {"project_id": project_id})
        return created

    def scan_changes(self, project_id: str) -> dict[str, Any]:
        project = self.get_project(project_id)
        root = project["path"]
        snapshots = self.list_snapshots(project_id)
        if not _git_is_repo(root):
            return {"is_git": False, "changed_files": [], "snapshots": snapshots, "note": "This folder is not a Git repository. Use snapshots to capture before/after versions and compute impact with NeuroForge."}
        changed: list[dict[str, Any]] = []
        try:
            completed = subprocess.run(["git", "-C", root, "status", "--porcelain"], capture_output=True, timeout=15)
            lines = completed.stdout.decode("utf-8", errors="replace").splitlines()
            for line in lines[:80]:
                if len(line) < 4:
                    continue
                status = line[:2]
                raw_path = line[3:].strip()
                if " -> " in raw_path:
                    raw_path = raw_path.split(" -> ", 1)[1]
                if raw_path.startswith('"') and raw_path.endswith('"'):
                    raw_path = raw_path[1:-1]
                # NeuroForge state and untracked directories are not file edits to review.
                if raw_path == ".neuroforge" or raw_path.startswith(".neuroforge/"):
                    continue
                candidate = Path(root) / raw_path
                if "??" in status and candidate.is_dir():
                    continue
                preview = ""
                diff = subprocess.run(["git", "-C", root, "diff", "--", raw_path], capture_output=True, timeout=15)
                preview = diff.stdout.decode("utf-8", errors="replace")
                if not preview and "??" in status:
                    candidate = (Path(root) / raw_path)
                    if candidate.is_file():
                        try:
                            preview = candidate.read_text(encoding="utf-8", errors="replace")[:4000]
                        except OSError:
                            preview = ""
                truncated = len(preview) > 4000
                changed.append({"path": raw_path, "status": status.strip(), "diff_preview": preview[:4000], "truncated": truncated})
        except Exception as exc:
            return {"is_git": True, "changed_files": changed, "snapshots": snapshots, "error": f"git status failed: {type(exc).__name__}: {exc}"}
        head = _git_head(root)
        return {"is_git": True, "head": head, "changed_files": changed, "snapshots": snapshots, "note": "Working-tree changes from git status; previews are truncated to 4000 characters."}

    def project_impact(self, project_id: str, files: list[str], symbols: list[str] | None = None, depth: int = 3) -> dict[str, Any]:
        project = self.get_project(project_id)
        cleaned = []
        for raw in files or []:
            rel = str(raw).strip().replace("\\", "/")
            if not rel:
                continue
            self._project_and_path(project_id, rel)  # path containment validation
            cleaned.append(rel)
        if not cleaned:
            raise ValueError("At least one changed file is required for impact analysis.")
        result = self.bridge.impact(project["path"], cleaned, symbols or [], depth=depth)
        if not isinstance(result.get("data"), dict):
            raise RuntimeError(result.get("stderr") or result.get("parse_error") or "NeuroForge impact returned no JSON")
        self.add_timeline(project_id=project_id, type="change.impact", title="Change impact analysed", detail=f"{', '.join(cleaned)} -> risk {result['data'].get('risk')}", payload={"files": cleaned, "risk": result["data"].get("risk")})
        return result["data"]

    def create_approval(self, data: dict[str, Any]) -> dict[str, Any]:
        kind = str(data.get("kind") or "").strip()
        if kind not in {"restore_file", "external_command", "destructive_operation", "deployment", "git_push"}:
            raise ValueError("Unsupported approval kind.")
        title = str(data.get("title") or "").strip()
        if not title:
            raise ValueError("Approval title is required.")
        project_id = data.get("project_id")
        if project_id:
            self.get_project(project_id)
        approval_id = _id("apr")
        ts = now()
        self.db.execute(
            "INSERT INTO approvals (id,project_id,kind,title,detail,payload_json,status,created_at) VALUES (?,?,?,?,?,?,?,?)",
            (approval_id, project_id, kind, title[:240], str(data.get("detail") or ""), _dumps(data.get("payload") or {}), "pending", ts),
        )
        approval = self.db.query_one("SELECT * FROM approvals WHERE id = ?", (approval_id,)) or {}
        approval["payload"] = _loads(approval.pop("payload_json", "{}"), {})
        self.add_timeline(project_id=project_id, type="approval.created", title=f"Approval requested: {title}", detail=kind, payload={"approval_id": approval_id, "kind": kind})
        self.emit("approvals.changed", approval)
        return approval

    def _get_approval(self, approval_id: str) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM approvals WHERE id = ?", (approval_id,))
        if not row:
            raise KeyError(f"Approval not found: {approval_id}")
        row["payload"] = _loads(row.pop("payload_json", "{}"), {})
        return row

    def list_approvals(self, project_id: str | None = None) -> list[dict[str, Any]]:
        if project_id:
            rows = self.db.query("SELECT * FROM approvals WHERE project_id = ? ORDER BY created_at DESC LIMIT 200", (project_id,))
        else:
            rows = self.db.query("SELECT * FROM approvals ORDER BY created_at DESC LIMIT 200")
        for row in rows:
            row["payload"] = _loads(row.pop("payload_json", "{}"), {})
        return rows

    def decide_approval(self, approval_id: str, decision: str, note: str = "") -> dict[str, Any]:
        approval = self._get_approval(approval_id)
        decision = decision.strip().lower()
        if decision not in {"approved", "denied"}:
            raise ValueError("Decision must be approved or denied.")
        if approval["status"] != "pending":
            raise ValueError(f"Approval is already {approval['status']}.")
        detail = approval["detail"] + (f"\nDecision note: {note}" if note else "")
        self.db.execute("UPDATE approvals SET status = ?, detail = ?, decided_at = ? WHERE id = ?", (decision, detail, now(), approval_id))
        updated = self._get_approval(approval_id)
        self.add_timeline(project_id=approval.get("project_id"), type="approval.decided", title=f"Approval {decision}: {approval['title']}", detail=note[:300], payload={"approval_id": approval_id, "decision": decision})
        self.emit("approvals.changed", updated)
        return updated

    def restore_request(self, snapshot_id: str) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM file_snapshots WHERE id = ?", (snapshot_id,))
        if not row:
            raise KeyError(f"Snapshot not found: {snapshot_id}")
        snapshot = self._snapshot_from_row(row)
        project = self.get_project(snapshot["project_id"])
        self._project_and_path(snapshot["project_id"], snapshot["rel_path"])
        return self.create_approval({
            "project_id": project["id"],
            "kind": "restore_file",
            "title": f"Restore {snapshot['rel_path']}",
            "detail": f"Replace the current file with snapshot {snapshot['id']} from {snapshot['created_at']} (sha256 {snapshot['sha256'][:12]}...). A safety snapshot of the current file will be saved first. Note: {snapshot.get('note') or 'none'}",
            "payload": {"snapshot_id": snapshot_id},
        })

    def restore_snapshot(self, snapshot_id: str, approval_id: str) -> dict[str, Any]:
        snapshot_row = self.db.query_one("SELECT * FROM file_snapshots WHERE id = ?", (snapshot_id,))
        if not snapshot_row:
            raise KeyError(f"Snapshot not found: {snapshot_id}")
        snapshot = self._snapshot_from_row(snapshot_row)
        approval = self._get_approval(approval_id)
        if approval["kind"] != "restore_file" or (approval.get("payload") or {}).get("snapshot_id") != snapshot_id:
            raise PermissionError("Approval does not authorize this snapshot restore.")
        if approval["status"] != "approved":
            raise PermissionError(f"Restore requires an approved request; current status is {approval['status']}.")
        source = Path(snapshot["snapshot_path"])
        if not source.is_file():
            raise FileNotFoundError("Snapshot file is missing on disk.")
        project, target, rel = self._project_and_path(snapshot["project_id"], snapshot["rel_path"])
        safety: list[dict[str, Any]] = []
        if target.exists():
            safety = self.create_snapshot(snapshot["project_id"], [rel], note=f"Safety snapshot before restoring {snapshot_id}")
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(target.name + ".nf-restore.tmp")
        temp.write_bytes(source.read_bytes())
        os.replace(temp, target)
        self.db.execute("UPDATE approvals SET status = 'applied', decided_at = ? WHERE id = ?", (now(), approval_id))
        self.add_timeline(project_id=snapshot["project_id"], type="change.restored", title=f"File restored: {rel}", detail=f"From snapshot {snapshot_id}; approval {approval_id}", payload={"snapshot_id": snapshot_id, "approval_id": approval_id, "path": rel, "safety_snapshot_ids": [item["id"] for item in safety]})
        self.emit("changes.changed", {"project_id": snapshot["project_id"]})
        return {"restored": rel, "snapshot_id": snapshot_id, "approval_id": approval_id, "safety_snapshots": [item["id"] for item in safety]}

    # ---------------------------------------------------------------- memory
    def list_memory(self, project_id: str, query: str | None = None) -> list[dict[str, Any]]:
        self.get_project(project_id)
        rows = self.db.query("SELECT * FROM memory_entries WHERE project_id = ? ORDER BY created_at DESC", (project_id,))
        result = []
        needle = (query or "").lower().strip()
        for row in rows:
            item = dict(row)
            item["tags"] = _loads(item.pop("tags_json", "[]"), [])
            if needle and needle not in (item["title"] + " " + item["content"] + " " + " ".join(item["tags"])).lower():
                continue
            result.append(item)
        return result

    def add_memory(self, project_id: str, data: dict[str, Any]) -> dict[str, Any]:
        self.get_project(project_id)
        title = str(data.get("title") or "").strip()
        content = str(data.get("content") or "").strip()
        if not title or not content:
            raise ValueError("Memory title and content are required.")
        entry_id = _id("mem")
        ts = now()
        tags = [str(tag) for tag in (data.get("tags") or [])]
        self.db.execute("INSERT INTO memory_entries (id,project_id,kind,title,content,tags_json,created_at) VALUES (?,?,?,?,?,?,?)", (entry_id, project_id, str(data.get("kind") or "decision"), title[:200], content, _dumps(tags), ts))
        row = self.db.query_one("SELECT * FROM memory_entries WHERE id = ?", (entry_id,)) or {}
        item = dict(row)
        item["tags"] = _loads(item.pop("tags_json", "[]"), [])
        self.add_timeline(project_id=project_id, type="memory.created", title=f"Memory saved: {title}", detail=str(data.get("kind") or "decision"), payload={"memory_id": entry_id})
        self.emit("memory.changed", {"project_id": project_id})
        return item

    def delete_memory(self, entry_id: str) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM memory_entries WHERE id = ?", (entry_id,))
        if not row:
            raise KeyError(f"Memory entry not found: {entry_id}")
        self.db.execute("DELETE FROM memory_entries WHERE id = ?", (entry_id,))
        self.add_timeline(project_id=row["project_id"], type="memory.deleted", title=f"Memory removed: {row['title']}")
        self.emit("memory.changed", {"project_id": row["project_id"]})
        return {"deleted": entry_id}

    # ---------------------------------------------------------- export/import
    def export_project(self, project_id: str, full: bool = False) -> dict[str, Any]:
        project = self.get_project(project_id)
        rooms = self.list_rooms(project_id)
        manifest = {
            "schema": "nfproject/v1",
            "exported_at": now(),
            "studio_version": __version__,
            "project": {"name": project["name"], "path": project["path"], "description": project["description"], "category": project["category"], "context": project["context"]},
            "rooms": [
                {
                    "name": room["name"],
                    "kind": room["kind"],
                    "category": room["category"],
                    "description": room["description"],
                    "linked_files": [item.get("path") for item in room["linked_files"] if item.get("path")],
                    "auto_dispatch": room["auto_dispatch"],
                    "agent_names": [agent["name"] for agent in room["agents"]],
                }
                for room in rooms
            ],
            "workflows": [{"name": wf["name"], "description": wf["description"], "nodes": wf["nodes"]} for wf in self.list_workflows(project_id)],
            "tasks": [{key: task.get(key) for key in ("title", "description", "status", "priority", "evidence")} for task in self.list_tasks(project_id)],
            "memory": [{key: item.get(key) for key in ("kind", "title", "content", "tags")} for item in self.list_memory(project_id)],
            "benchmarks": [{key: item.get(key) for key in ("label", "runs", "measured_improvement", "created_at")} for item in self.list_benchmarks(project_id)],
        }
        if full:
            messages = []
            for room in rooms:
                for message in self.list_messages(room["id"], limit=500):
                    messages.append({key: message.get(key) for key in ("room_id", "session_id", "sender_type", "sender_name", "recipient_id", "kind", "content", "artifact", "created_at")})
                    messages[-1]["room_name"] = room["name"]
            manifest["bundle"] = {"messages": messages, "timeline": self.list_timeline(project_id, limit=500)}
        return manifest

    def import_project(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict) or payload.get("schema") != "nfproject/v1":
            raise ValueError("Unsupported project manifest. Expected schema nfproject/v1.")
        project_data = payload.get("project") or {}
        project = self.create_project({
            "name": project_data.get("name") or "Imported project",
            "path": project_data.get("path") or "",
            "description": project_data.get("description") or "",
            "category": project_data.get("category") or "General",
            "context": project_data.get("context") or {},
        })
        agents = {agent["name"]: agent for agent in self.list_agents()}
        created_rooms = 0
        for room in payload.get("rooms") or []:
            agent_ids = [agents[name]["id"] for name in room.get("agent_names") or [] if name in agents]
            created = self.create_room(project["id"], {
                "name": room.get("name") or "Imported room",
                "kind": room.get("kind") or "team",
                "category": room.get("category") or "Engineering",
                "description": room.get("description") or "",
                "linked_files": [item for item in (room.get("linked_files") or []) if isinstance(item, str) and (Path(project["path"]) / item).is_file()],
                "auto_dispatch": room.get("auto_dispatch", True),
                "agent_ids": agent_ids,
            })
            created_rooms += 1
            if payload.get("bundle"):
                for message in payload["bundle"].get("messages") or []:
                    if message.get("room_name") != created["name"]:
                        continue
                    self._insert_message(created["id"], sender_type=str(message.get("sender_type") or "user"), sender_id=message.get("sender_id"), sender_name=str(message.get("sender_name") or "Imported"), recipient_id=str(message.get("recipient_id") or "all"), kind=str(message.get("kind") or "message"), content=str(message.get("content") or ""), artifact=message.get("artifact"), requires_response=False, timeline=False)
        created_workflows = 0
        for wf in payload.get("workflows") or []:
            nodes = []
            for node in wf.get("nodes") or []:
                agent_id = str(node.get("agent_id") or "")
                if not self.db.query_one("SELECT id FROM agents WHERE id = ?", (agent_id,)):
                    continue
                nodes.append(node)
            if len(nodes) == len(wf.get("nodes") or []) and nodes:
                try:
                    self.create_workflow(project["id"], {"name": wf.get("name") or "Imported workflow", "description": wf.get("description") or "", "nodes": nodes})
                    created_workflows += 1
                except Exception:
                    pass
        for task in payload.get("tasks") or []:
            try:
                self.create_task(project["id"], task)
            except Exception:
                pass
        for memory in payload.get("memory") or []:
            try:
                self.add_memory(project["id"], memory)
            except Exception:
                pass
        return {"project": project, "rooms_created": created_rooms, "workflows_created": created_workflows, "messages_imported": len((payload.get("bundle") or {}).get("messages") or [])}

    # --------------------------------------------------------- runtime views
    def audit_log(self, limit: int = 100) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (max(1, min(int(limit), 500)),))
        for row in rows:
            row["metadata"] = _loads(row.pop("metadata_json", "{}"), {})
        return rows

    def privacy_overview(self) -> dict[str, Any]:
        providers = self.list_providers()
        return {
            "vault": vault.status(),
            "keys_in_sqlite": False,
            "providers": [{"id": p["id"], "name": p["name"], "kind": p["kind"], "has_key": p["has_key"], "base_url": p["base_url"]} for p in providers],
            "pending_approvals": [item for item in self.list_approvals() if item["status"] == "pending"],
            "approvals": self.list_approvals()[:50],
            "audit": self.audit_log(50),
            "protected_operations": ["file restore", "external command dispatch", "deployment", "git push", "destructive operations"],
            "note": "API keys are stored only in the OS credential vault. Studio never returns a stored key over the API; outbound logs contain metadata only.",
        }

    def outbound_preview(self, room_id: str, limit: int = 10) -> dict[str, Any]:
        messages = self.list_messages(room_id, limit=limit)
        redacted = []
        total_redactions = 0
        total_chars = 0
        for message in messages:
            content, count = _redact(message["content"])
            total_redactions += count
            total_chars += len(content)
            redacted.append({"sender_name": message["sender_name"], "kind": message["kind"], "content": content, "created_at": message["created_at"], "redactions": count})
        return {
            "room_id": room_id,
            "fields": ["model", "messages[].role", "messages[].content"],
            "messages": redacted,
            "total_chars": total_chars,
            "redactions": total_redactions,
            "note": "Preview of the conversation context that would be sent to an HTTP model provider. Secrets are redacted in this preview; stored API keys are never included in prompt messages.",
        }

    def voice_status(self) -> dict[str, Any]:
        providers = [p for p in self.list_providers() if p["kind"] in {"openai-compatible", "ollama-local"}]
        configured = []
        ready = False
        for provider in providers:
            config = provider.get("config") or {}
            audio_enabled = bool(config.get("audio_transcription", config.get("audio", provider["kind"] == "openai-compatible")))
            key_ok = bool(provider.get("has_key")) or provider["kind"] == "ollama-local" or bool(config.get("key_optional"))
            usable = bool(provider.get("base_url")) and key_ok and audio_enabled
            if usable:
                ready = True
            configured.append({"id": provider["id"], "name": provider["name"], "base_url": provider["base_url"], "has_key": provider["has_key"], "usable": usable, "transcription_model": config.get("transcription_model", "whisper-1")})
        return {
            "browser_tts": "Handled by the renderer using Web Speech synthesis when the host provides voices.",
            "browser_stt": "Optional Web Speech recognition in the renderer when the host exposes it.",
            "server_transcription": {"available": ready, "providers": configured},
            "languages": ["fa", "en"],
            "native_provider_audio": "Used only when the selected provider/agent reports native audio; otherwise Studio uses browser TTS or the configured transcription endpoint.",
        }

    def transcribe(self, provider_id: str, audio: bytes, filename: str = "recording.webm", language: str = "") -> dict[str, Any]:
        provider = self.get_provider(provider_id)
        result = openai_compatible.transcribe_audio(provider, audio, filename, language)
        self._audit(provider_id=provider_id, provider_name=provider["name"], host=urlparse(provider.get("base_url") or "").netloc, metadata={"kind": "audio_transcription", "ok": result.get("ok"), "bytes": len(audio), "language": language})
        return result

    def dashboard(self) -> dict[str, Any]:
        projects = self.list_projects()
        agents = self.list_agents()
        pending = [item for item in self.list_approvals() if item["status"] == "pending"]
        root_agents = [agent for agent in agents if not agent.get("parent_agent_id")]
        return {
            "studio_version": __version__,
            "neuroforge": self.bridge.info(),
            "vault": vault.status(),
            "counts": {
                "projects": len(projects),
                "rooms": int((self.db.query_one("SELECT COUNT(*) AS n FROM projects_rooms") or {}).get("n", 0)),
                "agents": len(root_agents),
                "all_agents": len(agents),
                "active_agents": len([a for a in root_agents if a["status"] in {"working", "idle"}]),
                "pending_approvals": len(pending),
                "tasks_open": int((self.db.query_one("SELECT COUNT(*) AS n FROM tasks WHERE status NOT IN ('done')") or {}).get("n", 0)),
                "benchmarks": int((self.db.query_one("SELECT COUNT(*) AS n FROM benchmarks") or {}).get("n", 0)),
            },
            "projects": projects[:6],
            "agents": root_agents,
            "pending_approvals": pending,
            "recent_timeline": self.list_timeline(limit=25),
            "providers": [{"id": p["id"], "name": p["name"], "kind": p["kind"], "status": p["status"], "has_key": p["has_key"], "models": p["models"][:8]} for p in self.list_providers()],
        }

    def runtime_info(self) -> dict[str, Any]:
        return {
            "studio_version": __version__,
            "neuroforge": self.bridge.info(),
            "runtime": {
                "frozen": bool(getattr(sys, "frozen", False)),
                "executable": sys.executable,
                "data_dir": str(self.settings.data_dir),
                "static_dir": str(self.settings.static_dir) if self.settings.static_dir else None,
                "neuroforge_source": str(self.settings.neuroforge_source) if self.settings.neuroforge_source else None,
                "python": sys.version.split()[0],
            },
            "vault": vault.status(),
            "plugins": self.plugins.list(),
            "tools": self.tools.list(),
            "integrations": self.integrations(),
            "voice": self.voice_status(),
        }
