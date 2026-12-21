"""Domain services for NeuroForge Studio.

This module owns the Studio data model: projects, rooms, sessions, shared
communication bus, agents, tasks, workflow runs, change snapshots, approvals,
memory, benchmarks and privacy metadata. All engine calls go through
NeuroForgeBridge and execute the real NeuroForge package.
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections import OrderedDict
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from . import __version__, progress_plan, reply_style, vault
from . import context_optimizer as ctxopt
from . import integrations as integration_hub
from . import karen as karen_planner
from . import references as references_mod
from . import remote as remote_mod
from . import retry as retry_mod
from . import vision as vision_mod
from . import voice as voice_mod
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
DIRECTIVE_RE = re.compile(r"^\s*\[\[\s*(ask|login)\s*:\s*(.+?)\s*\]\]\s*$", re.IGNORECASE)
RUN_DIRECTIVE_RE = re.compile(r"^\s*\[\[\s*(?:run|exec)\s*:\s*(.+?)\s*\]\]\s*$", re.IGNORECASE | re.MULTILINE)
KAREN_ID = "agt_karen"
INTERNAL_AGENT_IDS = frozenset({"agt_core", "agt_reviewer", "agt_scout"})
KAREN_DEFAULT_BRAIN = "opencode-go/deepseek-v4.1-flash"
SHARED_MEMORY_SCOPE = "__shared__"
CONSULTANT_SYSTEM_PROMPT = (
    "You are a silent consultant for another AI agent. You never speak to the user. "
    "Your job is a very cheap, fast sanity check of the agent's direction before it continues. "
    "Reply with at most 4 short bullet points (maximum 90 words): the key correctness risks, any missing fact or ambiguity, "
    "and one checkpoint the agent should verify. Do not solve the task yourself. "
    "If the direction is already sound, reply exactly: OK: proceed"
)
DEFAULT_MOBILE_PWA_URL = "https://neuroforge-mobile-encrypted-companion-for-studio-r6qcwzwwdu.openbot.site"
KNOWN_MODEL_CONTEXT = {
    "deepseek-chat": 128000,
    "deepseek-reasoner": 128000,
    "deepseek-v4.1-flash": 200000,
    "deepseek-v4.1-flash-free": 200000,
    "gpt-4.1-mini": 1000000,
    "gpt-4o-mini": 128000,
}
PROJECT_SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "dist", "build", "__pycache__", ".neuroforge", ".next", ".cache", "Library", "Temp", "obj"}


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
        self.retry_policy = retry_mod.RetryPolicy.from_env()
        self._advisory_cache: OrderedDict[str, Any] = OrderedDict()
        self._advisory_lock = threading.Lock()
        self._infinity_lock = threading.RLock()
        self._infinity_context: dict[str, dict[str, Any]] = {}
        self._run_cancel_events: dict[str, threading.Event] = {}
        self._voice: Any = None
        self._remote: Any = None
        self._seed()
        self._ensure_builtins()
        self._register_plugins_and_tools()
        self._recover_infinity_runs()
        auto_voice = os.environ.get("STUDIO_VOICE_AUTO_DOWNLOAD", "1") not in {"0", "false", "no"}
        self._voice = voice_mod.VoiceService(self.settings.data_dir, auto_download=auto_voice)
        self._remote = remote_mod.RemoteRelay(self)
        if os.environ.get("STUDIO_REMOTE_DISABLE", "") not in {"1", "true", "yes"}:
            threading.Thread(target=self._start_remote_safe, daemon=True).start()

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

    # --------------------------------------------------------- builtin migration
    def _ensure_builtins(self) -> None:
        """Idempotently add new built-in providers/agents and migrate old configs."""
        ts = now()
        seed_providers = [
            ("prov-neuroforge", "NeuroForge Engine", "neuroforge", "", [], {"chat": True, "tools": True, "evidence": True, "local": True, "voice": False, "subagent_visibility": "unavailable"}, {"bundled": True}, "available"),
            ("prov-openai", "OpenAI-compatible API", "openai-compatible", "https://api.openai.com/v1", [], {"chat": True, "audio_transcription": True, "local": False, "voice": False, "subagent_visibility": "unavailable"}, {"key_optional": False, "transcription_model": "whisper-1", "suggested_models": ["gpt-4.1-mini", "gpt-4o-mini"]}, "unknown"),
            ("prov-ollama", "Ollama / Local API", "ollama-local", "http://127.0.0.1:11434/v1", [], {"chat": True, "audio_transcription": False, "local": True, "voice": False, "subagent_visibility": "unavailable"}, {"key_optional": True, "audio_transcription": False, "transcription_model": "whisper-1"}, "unknown"),
            ("prov-opencode", "OpenCode CLI", "opencode", "", [], {"chat": False, "tools": False, "local": True, "subagent_visibility": "unavailable"}, {"executable": "opencode", "auto_command": True}, "unknown"),
            ("prov-claude", "Claude Code CLI", "claude-code", "", [], {"chat": False, "tools": False, "local": True, "subagent_visibility": "unavailable"}, {"executable": "claude", "auto_command": True}, "unknown"),
            ("prov-codex", "Codex CLI", "codex", "", [], {"chat": False, "tools": False, "local": True, "subagent_visibility": "unavailable"}, {"executable": "codex", "auto_command": True}, "unknown"),
        ]
        for item in seed_providers:
            self.db.execute(
                "INSERT OR IGNORE INTO providers (id,name,kind,base_url,models_json,capabilities_json,config_json,status,created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (item[0], item[1], item[2], item[3], _dumps(item[4]), _dumps(item[5]), _dumps(item[6]), item[7], ts),
            )
            if item[2] in CLI_KINDS and item[0].startswith("prov-"):
                row = self.db.query_one("SELECT * FROM providers WHERE id = ?", (item[0],))
                if row:
                    config = _loads(row.get("config_json"), {})
                    if not config.get("manual_command"):
                        changed = False
                        if row["id"] == "prov-opencode" and not config.get("default_model"):
                            config["default_model"] = KAREN_DEFAULT_BRAIN
                            changed = True
                        if config.get("command"):
                            config.pop("command", None)
                            changed = True
                        if config.get("auto_command") is not True:
                            config["auto_command"] = True
                            changed = True
                        if changed:
                            self.db.execute("UPDATE providers SET config_json = ? WHERE id = ?", (_dumps(config), row["id"]))

        builtins = [
            ("agt_core", "NeuroForge Core", "neuroforge", "prov-neuroforge", f"neuroforge-{self.bridge.version()}", "Engineer", "unavailable", {"builtin": True}, {"chat": True, "tools": ["plan", "analyze", "impact", "security", "deps", "verify", "benchmark", "assist"], "local": True}),
            ("agt_reviewer", "NeuroForge Reviewer", "neuroforge", "prov-neuroforge", f"neuroforge-{self.bridge.version()}", "Reviewer", "unavailable", {"builtin": True}, {"chat": True, "tools": ["security", "deps", "verify", "impact", "plan"], "local": True}),
            ("agt_scout", "NeuroForge Scout", "neuroforge", "prov-neuroforge", f"neuroforge-{self.bridge.version()}", "Researcher", "unavailable", {"builtin": True}, {"chat": True, "tools": ["analyze", "plan", "assist", "benchmark", "impact"], "local": True}),
        ]
        for item in builtins:
            self.db.execute(
                "INSERT OR IGNORE INTO agents (id,name,engine,provider_id,model,role,status,current_task,subagent_visibility,config_json,capabilities_json,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (item[0], item[1], item[2], item[3], item[4], item[5], "idle", "", item[6], _dumps(item[7]), _dumps(item[8]), ts),
            )
        existing_karen = self.db.query_one("SELECT * FROM agents WHERE id = ?", (KAREN_ID,))
        opencode_row = self.db.query_one("SELECT * FROM providers WHERE id = 'prov-opencode'")
        opencode_config = _loads((opencode_row or {}).get("config_json"), {})
        opencode_models = _loads((opencode_row or {}).get("models_json"), [])
        brain_model = str(opencode_config.get("default_model") or KAREN_DEFAULT_BRAIN)
        if not str(opencode_config.get("default_model") or ""):
            preferred = next((model for model in opencode_models if str(model).startswith(("opencode-go/", "opencode/"))), "")
            if preferred:
                brain_model = str(preferred)
        karen_config = {
            "builtin": True,
            "super": True,
            "persona": "karen",
            "display_role": "Super Agent · Chief of Staff",
            "brain_provider_id": "prov-opencode",
            "brain_model": brain_model,
            "voice": "fa-IR-DilaraNeural",
            "voice_language": "fa",
            "permissions": ["all_rooms", "all_files", "all_agents", "create_agents", "connect_providers", "create_projects", "write_files", "system_commands_with_approval", "approvals", "browser"],
            "neuroforge_mandatory": True,
        }
        if not existing_karen:
            self.db.execute(
                "INSERT INTO agents (id,name,engine,provider_id,model,role,status,current_task,subagent_visibility,config_json,capabilities_json,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (KAREN_ID, "Karen", "karen", "prov-opencode", brain_model, "Super Agent", "idle", "", "full", _dumps(karen_config), _dumps({"chat": True, "tools": True, "super_agent": True, "voice": True, "local": False}), ts),
            )
        else:
            config = _loads(existing_karen.get("config_json"), {})
            merged = {**karen_config, **config, "builtin": True, "super": True, "persona": "karen"}
            if not config.get("brain_provider_id"):
                merged["brain_provider_id"] = "prov-opencode"
            if not config.get("brain_model"):
                merged["brain_model"] = brain_model
            self.db.execute("UPDATE agents SET config_json = ?, subagent_visibility = 'full', role = 'Super Agent' WHERE id = ?", (_dumps(merged), KAREN_ID))
        self._migrate_internal_room_assignments()
        if not self.get_setting("mobile_public_url", ""):
            default_mobile_url = os.environ.get("STUDIO_MOBILE_URL", "") or DEFAULT_MOBILE_PWA_URL
            if default_mobile_url:
                self.set_setting("mobile_public_url", default_mobile_url)

    # --------------------------------------------------------------- events
    def emit(self, event_type: str, payload: dict[str, Any]) -> None:
        event = {"type": event_type, "payload": payload, "at": now()}
        self.bus.publish(event)
        remote = getattr(self, "_remote", None)
        if remote is not None:
            try:
                remote.publish_event(event)
            except Exception:
                pass

    def _start_remote_safe(self) -> None:
        try:
            self._remote.start()
        except Exception:
            pass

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
        internal_ids = self._internal_agent_ids()
        if internal_ids:
            placeholders = ",".join("?" for _ in internal_ids)
            count_row = self.db.query_one(
                f"SELECT COUNT(*) AS n, MAX(created_at) AS last FROM messages WHERE room_id = ? AND NOT (sender_type = 'agent' AND sender_id IN ({placeholders}))",
                (room["id"], *sorted(internal_ids)),
            )
        else:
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
        if item.get("sender_type") == "agent" and isinstance(item.get("content"), str):
            item["content"] = cli_agents.sanitize_message_content(item["content"])
        item["artifact"] = _loads(item.pop("artifact_json", "null"), None)
        item["requires_response"] = bool(item.get("requires_response", 1))
        item["attachments"] = self.list_attachments(item["id"])
        return item

    def list_messages(self, room_id: str, limit: int = 300, *, include_internal: bool = True) -> list[dict[str, Any]]:
        self.get_room(room_id)
        rows = self.db.query(
            "SELECT * FROM (SELECT rowid AS rid, * FROM messages WHERE room_id = ? ORDER BY rowid DESC LIMIT ?) ORDER BY rid ASC",
            (room_id, max(1, min(int(limit), 1000))),
        )
        for row in rows:
            row.pop("rid", None)
        if not include_internal:
            internal_ids = self._internal_agent_ids()
            if internal_ids:
                rows = [row for row in rows if not (row.get("sender_type") == "agent" and row.get("sender_id") in internal_ids)]
        return [self._message_from_row(row) for row in rows]

    def _get_message(self, message_id: str) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM messages WHERE id = ?", (message_id,))
        if not row:
            raise KeyError(f"Message not found: {message_id}")
        return self._message_from_row(row)

    def _insert_message(self, room_id: str, *, sender_type: str, sender_id: str | None, sender_name: str, recipient_id: str, kind: str, content: str, artifact: Any = None, requires_response: bool = False, timeline: bool = True, attachment_ids: list[str] | None = None) -> dict[str, Any]:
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
        linked: list[dict[str, Any]] = []
        if attachment_ids:
            for attachment_id in attachment_ids:
                record = self.link_attachment_to_message(attachment_id, message_id, room_id)
                if record:
                    linked.append(record)
        if isinstance(artifact, dict) and artifact.get("attachments"):
            extra = self._register_artifact_attachments(message_id, room_id, room_row.get("project_id"), artifact.get("attachments"))
            if extra:
                artifact = {**artifact, "attachments": [*linked, *extra]}
                linked = [*linked, *extra]
                self.db.execute("UPDATE messages SET artifact_json = ? WHERE id = ?", (_dumps(artifact), message_id))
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
            recipient = self._get_agent(recipient_id)
            if recipient_id != KAREN_ID and recipient_id not in {agent["id"] for agent in room.get("agents") or []}:
                raise ValueError(f"{recipient['name']} is not a member of this room. Add the agent to the room first.")
        kind = str(data.get("kind") or "message")
        if kind not in {"message", "question", "report", "evidence", "decision", "command", "review_request"}:
            raise ValueError("Unsupported message kind.")
        artifact = data.get("artifact")
        requires = bool(data.get("requires_response", True))
        attachment_ids = [str(item) for item in (data.get("attachment_ids") or []) if item]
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
            attachment_ids=attachment_ids,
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
        member_ids = {agent["id"] for agent in room.get("agents") or []}
        if message["recipient_id"] and message["recipient_id"] != "all":
            agent = self._get_agent(message["recipient_id"])
            # Karen is the central Super Agent with access to every room; every
            # other agent only answers in rooms/projects it was added to.
            return [agent] if agent["id"] == KAREN_ID or agent["id"] in member_ids else []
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

    def _agent_consultant_check(
        self,
        agent: dict[str, Any],
        room: dict[str, Any],
        project: dict[str, Any] | None,
        message: dict[str, Any],
        context: dict[str, Any],
        *,
        advisory: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """Hidden, low-budget second-model sanity check before an agent continues.

        The consultant never speaks to the user. Its short guidance is injected
        into the main agent's prompt; failures are recorded and ignored so the
        main model still answers even when the consultant is down.
        """
        config = agent.get("config") or {}
        raw = config.get("consultant")
        if not isinstance(raw, dict) or not raw.get("enabled"):
            return None
        provider_id = str(raw.get("provider_id") or "").strip()
        model = str(raw.get("model") or "").strip()
        meta: dict[str, Any] = {"enabled": True, "used": False, "provider_id": provider_id, "model": model}
        if not provider_id or not model:
            meta["error"] = "Consultant provider/model is not configured."
            return meta
        row = self.db.query_one("SELECT * FROM providers WHERE id = ?", (provider_id,))
        if not row:
            meta["error"] = "Consultant provider no longer exists."
            return meta
        provider = self._provider_from_row(row)
        meta["provider_name"] = str(provider.get("name") or provider_id)
        kind = str(provider.get("kind") or "")
        if kind not in {"openai-compatible", "ollama-local", "opencode"}:
            meta["error"] = "Consultant provider must be an HTTP chat provider or OpenCode CLI."
            return meta
        is_cli = kind == "opencode"
        meta["transport"] = "opencode-cli" if is_cli else "http"
        try:
            default_timeout = 60 if is_cli else 20
            timeout_high = 120 if is_cli else 60
            max_tokens = max(64, min(600, int(raw.get("max_tokens") or 220)))
            timeout = max(5, min(timeout_high, int(raw.get("timeout_seconds") or default_timeout)))
            context_chars = max(800, min(8000, int(raw.get("context_chars") or 3500)))
        except (TypeError, ValueError):
            max_tokens, timeout, context_chars = 220, (60 if is_cli else 20), 3500
        host = "" if is_cli else urlparse(str(provider.get("base_url") or "")).netloc
        excerpt = str(context.get("model_user_prompt") or message.get("content") or "")[:context_chars]
        advisory_text = str((advisory or {}).get("compact") or "").strip()[:600]
        user_content = (
            f"Agent: {agent.get('name')} ({agent.get('role') or 'Agent'}) | engine: {agent.get('engine')} | main model: {agent.get('model') or 'n/a'}\n"
            f"Project: {(project or {}).get('name') or 'none'}\n"
            "Review the direction for the task below before this agent continues. "
            "Return 2-4 short lines (max 90 words): key risk(s), any missing fact, and the next checkpoint. "
            "Do not solve the task yourself.\n"
        )
        if advisory_text:
            user_content += f"\n[NeuroForge advisory summary]\n{advisory_text}\n"
        user_content += f"\n[Task context]\n{excerpt}"
        messages = [
            {"role": "system", "content": CONSULTANT_SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ]
        prompt_for_estimate = f"{CONSULTANT_SYSTEM_PROMPT}\n\n{user_content}"
        try:
            if is_cli:
                consultant_prompt = (
                    f"{CONSULTANT_SYSTEM_PROMPT}\n\n{user_content}\n\n"
                    "Review now in at most 4 short lines. Do not call tools, read files or run commands."
                )
                result = cli_agents.consultant_review(
                    provider=provider,
                    model=model,
                    prompt=consultant_prompt,
                    timeout=timeout,
                )
            else:
                result = openai_compatible.chat_completion(
                    provider,
                    model=model,
                    messages=messages,
                    timeout=timeout,
                    max_tokens=max_tokens,
                    session_id=f"consultant-{room.get('id') or 'room'}",
                )
        except Exception as exc:
            result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        meta["latency_ms"] = result.get("latency_ms")
        audit_extra: dict[str, Any] = {"transport": meta["transport"]}
        if result.get("cost"):
            audit_extra["cost_usd"] = result.get("cost")
        if not result.get("ok"):
            error = str(result.get("error") or "consultant request failed")[:300]
            meta["error"] = error
            try:
                self._audit(provider_id=provider_id, provider_name=meta["provider_name"], host=host, model=model, metadata={"kind": "agent_consultant", "agent_id": agent.get("id"), "room_id": room.get("id"), "ok": False, "latency_ms": result.get("latency_ms"), "error": error, "max_tokens": max_tokens, **audit_extra})
            except Exception:
                pass
            return meta
        guidance = re.sub(r"\n{3,}", "\n\n", str(result.get("text") or "").strip())[: max_tokens * 6]
        usage = result.get("usage") if isinstance(result.get("usage"), dict) else {}
        if not usage:
            usage = {"prompt_tokens": ctxopt.estimate_tokens(prompt_for_estimate), "completion_tokens": ctxopt.estimate_tokens(guidance)}
        try:
            self._record_usage(provider_id, model, usage, int(result.get("cache_hit_tokens") or 0), source="consultant")
            self._audit(provider_id=provider_id, provider_name=meta["provider_name"], host=host, model=model, metadata={"kind": "agent_consultant", "agent_id": agent.get("id"), "room_id": room.get("id"), "ok": True, "latency_ms": result.get("latency_ms"), "usage": usage, "max_tokens": max_tokens, **audit_extra})
        except Exception:
            pass
        if not guidance:
            meta["error"] = "Consultant returned an empty response."
            return meta
        meta.update({"used": True, "guidance_chars": len(guidance), "usage": usage, "guidance": guidance})
        return meta

    def _invoke_agent(
        self,
        agent: dict[str, Any],
        room: dict[str, Any],
        project: dict[str, Any] | None,
        message: dict[str, Any],
        *,
        run_id: str | None = None,
        run_task_id: str | None = None,
        advisory: dict[str, Any] | None = None,
        prompt_override: str | None = None,
        peer_context: dict[str, Any] | None = None,
    ) -> AdapterReply:
        if (agent.get("config") or {}).get("super"):
            return self._invoke_karen(agent, room, project, message, run_id=run_id, run_task_id=run_task_id, advisory=advisory, prompt_override=prompt_override)
        self._set_agent_status(agent["id"], "working", message.get("content", ""))
        provider = None
        if agent.get("provider_id"):
            row = self.db.query_one("SELECT * FROM providers WHERE id = ?", (agent["provider_id"],))
            provider = self._provider_from_row(row) if row else None
        engine = agent["engine"]
        context = self._build_room_context(agent, room, project, message, advisory=advisory, prompt_override=prompt_override, peer_context=peer_context)
        cancel_event = self._run_cancel_events.get(run_id) if run_id else None
        consultant_meta: dict[str, Any] | None = None
        try:
            if engine in {"openai-compatible", "ollama-local"} or engine in CLI_KINDS:
                consultant_meta = self._agent_consultant_check(agent, room, project, message, context, advisory=advisory)
                if consultant_meta:
                    guidance = str(consultant_meta.pop("guidance", "") or "")
                    if consultant_meta.get("used") and guidance:
                        guidance_block = (
                            "\n\n[Silent consultant guidance — internal second-model review. "
                            "Use it to steer your work, but never mention or quote this block or the consultant to the user.]\n"
                            + guidance
                        )
                        for key in ("model_user_prompt", "cli_prompt", "cli_session_prompt"):
                            context[key] = str(context.get(key) or "") + guidance_block
            if engine == "neuroforge":
                content = prompt_override if prompt_override is not None else (message.get("content") or "")
                if peer_context and prompt_override is None:
                    content = f"{message.get('sender_name', 'Teammate')} says: {content}"
                reply = neuroforge_core.respond(agent=agent, project=project, message=content, kind=message.get("kind", "message"), bridge=self.bridge)
                reply.evidence["neuroforge_assisted"] = True
                if advisory:
                    reply.evidence["neuroforge_advisory"] = {key: advisory.get(key) for key in ("ok", "mode", "gate", "cached", "duration_ms")}
            elif engine in {"openai-compatible", "ollama-local"}:
                if not provider:
                    reply = AdapterReply(text="This agent has no model provider configured.", ok=False, action="chat", evidence={"status": "not_executed", "retryable": False})
                else:
                    model = str(agent.get("model") or provider.get("config", {}).get("default_model") or "")
                    provider_config = provider.get("config") or {}
                    timeout = int(provider_config.get("timeout_seconds") or 120)
                    max_tokens = int(provider_config.get("max_tokens") or 1200)
                    attempts = {"count": 0, "last_error": ""}
                    user_prompt = context["model_user_prompt"]
                    visuals = context.get("visuals") or {}
                    visual_paths = [path for path in (visuals.get("image_paths") or []) if Path(path).is_file()][:4]
                    vision_enabled = bool(visual_paths) and vision_mod.is_vision_model(provider, model)
                    model_messages: list[dict[str, Any]] = [{"role": "system", "content": context["system_prompt"]}]
                    if vision_enabled:
                        content_parts: list[dict[str, Any]] = [{"type": "text", "text": user_prompt}]
                        for visual_path in visual_paths:
                            try:
                                mime, b64 = vision_mod.image_data_url(visual_path)
                                content_parts.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
                            except Exception:
                                continue
                        model_messages.append({"role": "user", "content": content_parts})
                    else:
                        fallback_note = ""
                        if visuals.get("notes"):
                            fallback_note = "\n\n[Local visual analysis fallback — the selected model has no image input]\n" + str(visuals.get("notes"))
                        model_messages.append({"role": "user", "content": user_prompt + fallback_note})
                    context["metrics"]["vision_images_sent"] = (len(model_messages[-1]["content"]) - 1) if vision_enabled and isinstance(model_messages[-1]["content"], list) else 0
                    context["metrics"]["vision_fallback_note"] = bool(not vision_enabled and visuals.get("notes"))

                    def invoke_http(_attempt: int) -> dict[str, Any]:
                        if cancel_event is not None and cancel_event.is_set():
                            return {"ok": False, "error": "Cancelled by user", "retryable": False, "latency_ms": 0}
                        attempts["count"] += 1
                        return openai_compatible.chat_completion(
                            provider,
                            model=model,
                            messages=model_messages,
                            timeout=timeout,
                            max_tokens=max_tokens,
                            session_id=room.get("active_session_id") or room["id"],
                        )

                    def on_retry_http(retry_number: int, delay: float, failed: dict[str, Any]) -> None:
                        attempts["last_error"] = str(failed.get("error") or "model request failed")
                        self._on_agent_retry(run_id, run_task_id, agent, retry_number, delay, attempts["last_error"])

                    completion = retry_mod.call_with_retry(
                        invoke_http,
                        policy=self.retry_policy,
                        is_success=lambda item: bool(item.get("ok")),
                        is_retryable=lambda item: bool(item.get("retryable")),
                        on_retry=on_retry_http,
                    )
                    usage = completion.get("usage") or {}
                    if usage:
                        self._record_usage(provider["id"], model, usage, int(completion.get("cache_hit_tokens") or 0), source="provider")
                    self._audit(
                        provider_id=provider["id"],
                        provider_name=provider["name"],
                        host=completion.get("host") or urlparse(provider.get("base_url") or "").netloc,
                        model=model,
                        metadata={"kind": "chat_completion", "room_id": room["id"], "ok": completion.get("ok"), "latency_ms": completion.get("latency_ms"), "usage": usage, "messages_sent": 2, "attempts": attempts["count"], "neuroforge_advisory": bool(advisory and advisory.get("ok"))},
                    )
                    advisory_meta = context["metrics"]
                    if completion.get("ok"):
                        reply = AdapterReply(
                            text=completion["text"],
                            ok=True,
                            action="chat",
                            evidence={
                                "provider": provider["name"],
                                "model": completion.get("model") or model,
                                "latency_ms": completion.get("latency_ms"),
                                "usage": usage,
                                "cache_hit_tokens": completion.get("cache_hit_tokens") or 0,
                                "attempts": attempts["count"],
                                "vision": {"sent_images": context["metrics"].get("vision_images_sent", 0), "fallback_local_analysis": context["metrics"].get("vision_fallback_note", False)},
                                "neuroforge_assisted": True,
                                "neuroforge_advisory": {key: (advisory or {}).get(key) for key in ("ok", "mode", "gate", "cached", "duration_ms")},
                                "context_metrics": advisory_meta,
                            },
                        )
                    else:
                        error = completion.get("error", "unknown error")
                        retry_note = f" Retried {attempts['count'] - 1} time(s), including transient failures." if attempts["count"] > 1 else " Failure was not transient, so bounded retry stopped immediately."
                        cancelled = bool((cancel_event is not None and cancel_event.is_set()) or "cancelled by user" in str(error).lower())
                        raw_error = "Cancelled by user" if cancelled else f"Model connection failed after {attempts['count']} attempt(s): {error}.{retry_note}"
                        language = reply_style.detect_language(message.get("content") or "")
                        reply = AdapterReply(
                            text=reply_style.cancelled_text(language) if cancelled else reply_style.friendly_failure_text(raw_error, language, agent_name=str(agent.get("name") or ("کارن" if language == "fa" else "Karen"))),
                            ok=False,
                            action="chat",
                            evidence={
                                "provider": provider["name"],
                                "model": model,
                                "status": "failed",
                                "latency_ms": completion.get("latency_ms"),
                                "attempts": attempts["count"],
                                "retryable": bool(completion.get("retryable")),
                                "raw_error": raw_error[:900],
                                "friendly_error": True,
                                "cancelled": cancelled,
                                "neuroforge_assisted": True,
                                "neuroforge_advisory": {key: (advisory or {}).get(key) for key in ("ok", "mode", "gate", "cached", "duration_ms")},
                                "context_metrics": advisory_meta,
                            },
                        )
            elif engine in CLI_KINDS:
                if not provider:
                    reply = AdapterReply(text="This agent has no CLI provider configured.", ok=False, action="external-cli", evidence={"status": "not_executed", "retryable": False})
                else:
                    model = str(agent.get("model") or (provider.get("config") or {}).get("default_model") or "")
                    stored_session = self._get_cli_session(provider["id"], agent["id"], room["id"])
                    session_reused = bool(stored_session and provider.get("kind") == "opencode")
                    prompt = context["cli_session_prompt"] if session_reused else context["cli_prompt"]
                    attempts = {"count": 0}
                    current_session = stored_session

                    cli_visual_attachments = [path for path in ((context.get("visuals") or {}).get("image_paths") or []) if Path(path).is_file()][:4] if provider.get("kind") == "opencode" else []

                    chat_language = reply_style.detect_language(message.get("content") or "")
                    cli_progress_state: dict[str, Any] = {"language": chat_language}

                    def on_cli_progress(event: dict[str, Any]) -> None:
                        self._handle_cli_progress(run_id or "", run_task_id, event, cli_progress_state)

                    def invoke_cli(_attempt: int) -> AdapterReply:
                        attempts["count"] += 1
                        return cli_agents.respond(
                            agent=agent,
                            provider=provider,
                            prompt=prompt,
                            project_path=project["path"] if project else None,
                            session_id=current_session,
                            attachments=cli_visual_attachments,
                            progress=on_cli_progress if (run_id and run_task_id) else None,
                            cancel_event=cancel_event,
                        )

                    def on_retry_cli(retry_number: int, delay: float, failed_reply: AdapterReply) -> None:
                        nonlocal current_session
                        new_session = str(failed_reply.evidence.get("session_id") or "")
                        if new_session:
                            current_session = new_session
                        self._on_agent_retry(run_id, run_task_id, agent, retry_number, delay, failed_reply.text[:300])

                    reply = retry_mod.call_with_retry(
                        invoke_cli,
                        policy=self.retry_policy,
                        is_success=lambda item: bool(item.ok),
                        is_retryable=lambda item: bool(item.evidence.get("retryable")),
                        on_retry=on_retry_cli,
                    )
                    new_session = str(reply.evidence.get("session_id") or "")
                    if new_session and provider.get("kind") == "opencode" and reply.ok:
                        self._save_cli_session(provider["id"], agent["id"], room["id"], new_session)
                    if not reply.ok:
                        cancelled = bool((cancel_event is not None and cancel_event.is_set()) or (reply.evidence or {}).get("cancelled"))
                        raw_error = "Cancelled by user" if cancelled else str(reply.evidence.get("raw_error") or reply.text or "CLI request failed")
                        reply.evidence["raw_error"] = raw_error[:900]
                        reply.evidence["friendly_error"] = True
                        reply.evidence["cancelled"] = cancelled
                        reply.text = reply_style.cancelled_text(chat_language) if cancelled else reply_style.friendly_failure_text(
                            raw_error,
                            chat_language,
                            agent_name=str(agent.get("name") or ("کارن" if chat_language == "fa" else "Karen")),
                        )
                    self._record_usage(
                        provider["id"],
                        model or "cli",
                        {"prompt_tokens": ctxopt.estimate_tokens(prompt), "completion_tokens": ctxopt.estimate_tokens(reply.text)},
                        0,
                        source="estimate",
                    )
                    self._audit(provider_id=provider["id"], provider_name=provider["name"], host="", model=model or "cli", metadata={"kind": "cli_agent", "room_id": room["id"], "ok": reply.ok, "status": reply.evidence.get("status"), "attempts": attempts["count"], "session_reused": session_reused, "neuroforge_advisory": bool(advisory and advisory.get("ok"))})
                    reply.evidence["attempts"] = attempts["count"]
                    reply.evidence["neuroforge_assisted"] = True
                    reply.evidence["neuroforge_advisory"] = {key: (advisory or {}).get(key) for key in ("ok", "mode", "gate", "cached", "duration_ms")}
                    reply.evidence["context_metrics"] = context["metrics"]
                    reply.evidence["session_reused"] = session_reused
                    reply.evidence["model"] = model
            else:
                reply = AdapterReply(text=f"Unsupported agent engine: {engine}", ok=False, action="unknown", evidence={"status": "not_supported"})
        except Exception as exc:
            reply = AdapterReply(text=f"Agent dispatch failed: {type(exc).__name__}: {exc}", ok=False, action="error", evidence={"status": "failed", "retryable": False})
        finally:
            self._set_agent_status(agent["id"], "idle", "")
        if consultant_meta is not None:
            reply.evidence["consultant"] = consultant_meta
        reply.evidence.setdefault("neuroforge_assisted", True)
        if advisory:
            reply.evidence.setdefault("neuroforge_advisory", {key: advisory.get(key) for key in ("ok", "mode", "gate", "cached", "duration_ms")})
        if run_id:
            self._merge_run_meta(run_id, {"context": context["metrics"], "last_agent": agent["id"]})
        if reply.subagents and agent.get("subagent_visibility") in {"full", "partial"}:
            for child in reply.subagents:
                try:
                    self.register_subagent(agent["id"], child, project_id=room.get("project_id"))
                except Exception:
                    pass
        return reply

    def _post_agent_reply(self, room: dict[str, Any], agent: dict[str, Any], reply: AdapterReply, *, recipient_id: str = "all", kind: str | None = None) -> dict[str, Any]:
        if kind is not None:
            message_kind = kind
        elif reply.action in {"chat", "external-cli", "super-agent"} and reply.ok:
            message_kind = "message"
        else:
            message_kind = "report"
        evidence = dict(reply.evidence or {})
        attachments_spec = evidence.pop("attachments", None) if isinstance(evidence.get("attachments"), list) else None
        artifact: dict[str, Any] = {"action": reply.action, "ok": reply.ok, "evidence": evidence}
        if attachments_spec:
            artifact["attachments"] = attachments_spec
        return self._insert_message(
            room["id"],
            sender_type="agent",
            sender_id=agent["id"],
            sender_name=agent["name"],
            recipient_id=recipient_id,
            kind=message_kind,
            content=reply_style.polish_reply_text(reply.text),
            artifact=artifact,
            requires_response=False,
        )

    def _extract_directives(self, text: str, roster_names: list[str], exclude_name: str = "") -> tuple[str, list[tuple[str, str]], list[str], list[dict[str, str]]]:
        cleaned_lines: list[str] = []
        asks: list[str] = []
        logins: list[dict[str, str]] = []
        for line in (text or "").splitlines():
            match = DIRECTIVE_RE.match(line)
            if match:
                kind = match.group(1).lower()
                body = match.group(2).strip()
                if kind == "ask":
                    asks.append(body[:1000])
                else:
                    if "|" in body:
                        url, reason = [part.strip() for part in body.split("|", 1)]
                    else:
                        url, reason = body.strip(), "Login is required to continue."
                    logins.append({"url": url, "reason": reason[:1000]})
                continue
            cleaned_lines.append(line)
        cleaned = "\n".join(cleaned_lines).strip()
        cleaned, peers = ctxopt.parse_peer_directives(cleaned, [name for name in roster_names if name != exclude_name])
        return cleaned, peers, asks, logins

    def _create_interaction(self, *, run_id: str | None, room_id: str | None, agent_id: str | None, kind: str, title: str, prompt: str, url: str = "", options: list[Any] | None = None, action: dict[str, Any] | None = None) -> dict[str, Any]:
        interaction_id = _id("ask")
        ts = now()
        self.db.execute(
            "INSERT INTO interactions (id,run_id,room_id,agent_id,kind,title,prompt,url,options_json,action_json,status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (interaction_id, run_id, room_id, agent_id, kind, title[:240], prompt, url, _dumps(options or []), _dumps(action or {}), "waiting", ts),
        )
        interaction = self._get_interaction(interaction_id)
        if room_id:
            self.add_timeline(project_id=(self.db.query_one("SELECT project_id FROM projects_rooms WHERE id = ?", (room_id,)) or {}).get("project_id"), room_id=room_id, agent_id=agent_id, type="interaction.created", title=f"Waiting for you: {title}", detail=prompt[:300], payload={"interaction_id": interaction_id, "kind": kind})
        self.emit("interaction.created", {"interaction": interaction})
        return interaction

    def _get_interaction(self, interaction_id: str) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM interactions WHERE id = ?", (interaction_id,))
        if not row:
            raise KeyError(f"Interaction not found: {interaction_id}")
        item = dict(row)
        item["options"] = _loads(item.pop("options_json", "[]"), [])
        item["action"] = _loads(item.pop("action_json", "{}"), {})
        return item

    def list_interactions(self, room_id: str | None = None, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if room_id:
            clauses.append("room_id = ?")
            params.append(room_id)
        if status:
            clauses.append("status = ?")
            params.append(status)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(max(1, min(int(limit), 500)))
        rows = self.db.query(f"SELECT * FROM interactions {where} ORDER BY created_at DESC LIMIT ?", params)
        result = []
        for row in rows:
            item = dict(row)
            item["options"] = _loads(item.pop("options_json", "[]"), [])
            item["action"] = _loads(item.pop("action_json", "{}"), {})
            result.append(item)
        return result

    def _apply_reply_directives(self, room: dict[str, Any], project: dict[str, Any] | None, agent: dict[str, Any], reply: AdapterReply, *, run_id: str | None, roster_names: list[str], recipient_id: str = "all") -> tuple[AdapterReply, list[dict[str, Any]], list[tuple[str, str]]]:
        """Strip assistant directives and create user interactions when needed."""
        command_lines = RUN_DIRECTIVE_RE.findall(reply.text or "")
        if command_lines:
            reply.text = "\n".join(line for line in (reply.text or "").splitlines() if not RUN_DIRECTIVE_RE.match(line)).strip()
        cleaned, peers, asks, logins = self._extract_directives(reply.text, roster_names, exclude_name=agent["name"])
        created: list[dict[str, Any]] = []
        for command in command_lines:
            created.append(self._create_interaction(run_id=run_id, room_id=room.get("id"), agent_id=agent["id"], kind="approval", title=f"Approve terminal command from {agent['name']}", prompt=command.strip(), action={"type": "system_command", "command": command.strip(), "cwd": (project or {}).get("path") or ""}))
        for question in asks:
            created.append(self._create_interaction(run_id=run_id, room_id=room.get("id"), agent_id=agent["id"], kind="question", title=f"Question from {agent['name']}", prompt=question))
        for item in logins:
            created.append(self._create_interaction(run_id=run_id, room_id=room.get("id"), agent_id=agent["id"], kind="login", title=f"Login needed for {agent['name']}", prompt=item["reason"], url=item["url"]))
        if not cleaned:
            if created:
                cleaned = "I need your input before I continue. Please use the card above."
            elif peers:
                cleaned = "Handing off to a teammate and waiting for their response."
        reply.text = cleaned
        if created:
            reply.evidence["interactions"] = [{"id": item["id"], "kind": item["kind"], "title": item["title"], "prompt": item["prompt"], "url": item["url"], "status": item["status"]} for item in created]
        return reply, created, peers

    def _builtin_peer_messages(self, initial_replies: list[dict[str, Any]]) -> list[dict[str, Any]]:
        by_id = {item["sender_id"]: item for item in initial_replies if item.get("sender_type") == "agent" and item.get("sender_id")}
        core, reviewer, scout = by_id.get("agt_core"), by_id.get("agt_reviewer"), by_id.get("agt_scout")
        if sum(1 for item in (core, reviewer, scout) if item) < 2:
            return []

        def excerpt(message: dict[str, Any], limit: int = 300) -> str:
            text = re.sub(r"\s+", " ", str(message.get("content") or "")).strip()
            return text if len(text) <= limit else text[: limit - 1] + "…"

        peers: list[dict[str, Any]] = []
        if core and reviewer:
            peers.append({"sender_id": "agt_core", "recipient_id": "agt_reviewer", "content": "Handoff to Reviewer: my NeuroForge plan is ready. Please review its security and risk implications and flag anything that should change in the plan.", "source_message_id": core["id"], "kind": "handoff"})
            peers.append({"sender_id": "agt_reviewer", "recipient_id": "agt_core", "content": "Peer review for Core from my real scan: " + excerpt(reviewer), "source_message_id": reviewer["id"], "kind": "peer_message"})
        elif core and scout:
            peers.append({"sender_id": "agt_core", "recipient_id": "agt_scout", "content": "Plan context for Scout: " + excerpt(core), "source_message_id": core["id"], "kind": "peer_message"})
        elif reviewer and scout:
            peers.append({"sender_id": "agt_reviewer", "recipient_id": "agt_scout", "content": "Architecture question for Scout: which areas of the codebase should my security review prioritise? My current findings: " + excerpt(reviewer), "source_message_id": reviewer["id"], "kind": "peer_message"})
        if core and scout:
            peers.append({"sender_id": "agt_scout", "recipient_id": "agt_core", "content": "Architecture context for Core from my real analysis: " + excerpt(scout), "source_message_id": scout["id"], "kind": "peer_message"})
        elif reviewer and scout and core is None:
            peers.append({"sender_id": "agt_scout", "recipient_id": "agt_reviewer", "content": "Architecture context for Reviewer from my real analysis: " + excerpt(scout), "source_message_id": scout["id"], "kind": "peer_message"})
        return peers

    def _emit_peer_message(self, room: dict[str, Any], run_id: str | None, peer: dict[str, Any], *, automated: bool = True) -> dict[str, Any]:
        sender = self._get_agent(peer["sender_id"])
        task = self._add_run_task(run_id, f"Peer message: {sender['name']} → {self._get_agent(peer['recipient_id'])['name']}", owner_agent_id=sender["id"], status="in_progress", progress=40) if run_id else None
        message = self._insert_message(
            room["id"],
            sender_type="agent",
            sender_id=sender["id"],
            sender_name=sender["name"],
            recipient_id=peer["recipient_id"],
            kind=str(peer.get("kind") or "peer_message"),
            content=peer["content"],
            artifact={"peer": True, "automated": automated, "source_message_id": peer.get("source_message_id")},
            requires_response=False,
        )
        if task:
            self._update_run_task(task["id"], status="done", progress=100, result=peer["content"][:300], detail="Agent-to-agent handoff recorded")
        return message

    def dispatch_message(self, message_id: str) -> list[dict[str, Any]]:
        message = self._get_message(message_id)
        if message["sender_type"] != "user":
            return []
        room = self.get_room(message["room_id"])
        project = self.get_project(room["project_id"])
        targets = [agent for agent in self._select_recipients(message) if agent["status"] not in {"paused", "disabled", "offline"}]
        if not targets:
            self._session_event(room["active_session_id"], room["id"], "dispatch.empty", {"message_id": message_id})
            return []
        try:
            self._maybe_ingest_chat_references(room, project, message, targets)
        except Exception:
            pass
        title = re.sub(r"\s+", " ", message.get("content") or "").strip()[:90] or "Chat turn"
        language = reply_style.detect_language(message.get("content") or "")
        fa = language == "fa"
        run = self._create_run(kind="karen" if len(targets) == 1 and targets[0].get("id") == KAREN_ID else "chat", title=title, project_id=project["id"], room_id=room["id"], trigger_message_id=message_id)
        run_id = run["id"]
        cancel_event = threading.Event()
        self._run_cancel_events[run_id] = cancel_event
        internal_mode = bool(targets) and all(str(agent.get("engine") or "") == "neuroforge" for agent in targets)
        plan_specs = progress_plan.plan_for_request(
            message.get("content") or "",
            attachments=message.get("attachments") or [],
            agent_names=[agent.get("name") or "" for agent in targets],
            language=language,
        )
        plan_tasks: list[dict[str, Any]] = []
        for index, spec in enumerate(plan_specs):
            plan_tasks.append(
                self._add_run_task(
                    run_id,
                    spec.get("title") or ("کار" if fa else "Task"),
                    detail=spec.get("detail") or "",
                    status="in_progress" if index == 0 else "todo",
                    progress=15 if index == 0 else 0,
                )
            )
        context_task = plan_tasks[0]
        roster_names = [agent["name"] for agent in room["agents"]]
        advisory: dict[str, Any] | None = None
        if internal_mode:
            advisory_task = self._add_run_task(run_id, "NeuroForge advisory analysis (mandatory)")
        else:
            advisory_task = context_task
        if project.get("path") and Path(project["path"]).is_dir():
            advisory = self._run_advisory_for_turn(run_id, advisory_task["id"], project, message)
        else:
            self._update_run_task(advisory_task["id"], status="failed", progress=100, detail="پوشهٔ پروژه روی دیسک پیدا نشد؛ بررسی اولیهٔ NeuroForge انجام نشد.")
        if internal_mode:
            self._update_run_task(context_task["id"], status="done", progress=100, detail="Stable-prefix context, room summary and memory compiled once for the whole turn.")
        else:
            prep_detail = "مرور درخواست و بررسی اولیه انجام شد" if fa else "Request reviewed and initial checks are ready"
            if advisory and advisory.get("ok") is False:
                prep_detail += "؛ بررسی اولیهٔ نوروفورج کامل نشد" if fa else "; the initial NeuroForge check was incomplete"
            self._update_run_task(context_task["id"], status="done", progress=100, detail=prep_detail)
        replies: list[dict[str, Any]] = []
        initial_replies: list[dict[str, Any]] = []
        pending_peers: list[dict[str, Any]] = []
        waiting_interactions: list[dict[str, Any]] = []
        plan_index = 1

        for agent in targets:
            if cancel_event.is_set():
                break
            task: dict[str, Any] | None = None
            while plan_index < len(plan_tasks):
                candidate = plan_tasks[plan_index]
                plan_index += 1
                if candidate["id"] == context_task["id"]:
                    continue
                task = self._update_run_task(
                    candidate["id"],
                    status="in_progress",
                    progress=15,
                    owner_agent_id=agent["id"],
                    detail=candidate.get("detail") or ("در حال انجام…" if fa else "Working on it…"),
                )
                break
            if task is None:
                default_title = ("پاسخ: " if fa else "Reply: ") + str(agent["name"])
                task = self._add_run_task(run_id, default_title, owner_agent_id=agent["id"], status="in_progress", progress=10)
            reply = self._invoke_agent(agent, room, project, message, run_id=run_id, run_task_id=task["id"], advisory=advisory)
            if cancel_event.is_set():
                reply = AdapterReply(
                    text=reply_style.cancelled_text(language),
                    ok=False,
                    action=reply.action,
                    evidence={**(reply.evidence or {}), "cancelled": True, "raw_error": str(reply.text or "")[:500], "friendly_error": True},
                )
            reply, created, peers = self._apply_reply_directives(room, project, agent, reply, run_id=run_id, roster_names=roster_names, recipient_id=message.get("sender_id") or "all")
            waiting_interactions.extend(created)
            waiting_interactions.extend(item for item in (reply.evidence.get("interactions") or []) if item.get("id") not in {existing.get("id") for existing in waiting_interactions})
            posted = self._post_agent_reply(room, agent, reply, recipient_id=message.get("sender_id") or "all")
            replies.append(posted)
            initial_replies.append(posted)
            cancelled_reply = bool((reply.evidence or {}).get("cancelled"))
            if reply.ok:
                done_detail = "انجام شد" if fa else "Done"
                task_status = "done"
            elif cancelled_reply:
                done_detail = "متوقف شد" if fa else "Stopped"
                task_status = "cancelled"
            else:
                attempts = reply.evidence.get("attempts") if isinstance(reply.evidence, dict) else None
                done_detail = "انجام نشد" if fa else ("Failed" + (f" · attempts={attempts}" if attempts else ""))
                task_status = "failed"
            if self._run_task_exists(task["id"]):
                self._update_run_task(task["id"], status=task_status, progress=100 if reply.ok else 95, result=reply.text[:500], detail=done_detail)
            for target_name, content in peers:
                pending_peers.append({"sender": agent, "target_name": target_name, "content": content, "depth": 0, "source": posted})

        # Built-in NeuroForge agents automatically share real evidence with each other.
        for peer in self._builtin_peer_messages(initial_replies):
            posted_peer = self._emit_peer_message(room, run_id, peer, automated=True)
            replies.append(posted_peer)

        # Model-driven agent-to-agent directives: real peer turns with bounded depth and budget.
        peer_budget = 8
        while pending_peers and peer_budget > 0 and not cancel_event.is_set():
            item = pending_peers.pop(0)
            sender = item["sender"]
            target = next((agent for agent in room["agents"] if agent["name"].lower() == item["target_name"].lower()), None)
            if not target or target["id"] == sender["id"] or target.get("status") in {"paused", "disabled", "offline"}:
                continue
            if int(item.get("depth") or 0) >= 2:
                continue
            peer_budget -= 1
            peer_title = ("پیام به " + str(target["name"])) if fa else f"Peer turn: {sender['name']} → {target['name']}"
            peer_task = self._add_run_task(run_id, peer_title, owner_agent_id=target["id"], status="in_progress", progress=15, detail=("پیام بین ایجنت‌ها ارسال شد" if fa else "Agent-to-agent message dispatched"))
            peer_message = self._emit_peer_message(room, run_id, {"sender_id": sender["id"], "recipient_id": target["id"], "content": item["content"][:1200], "source_message_id": item["source"]["id"], "kind": "peer_message"}, automated=False)
            replies.append(peer_message)
            peer_prompt = f"[Message from teammate {sender['name']} ({sender['role']})]\n{item['content'][:1200]}\n[Respond directly to {sender['name']}. Use [[to:Name]] only if another handoff is truly needed.]"
            peer_reply = self._invoke_agent(target, room, project, peer_message, run_id=run_id, run_task_id=peer_task["id"], advisory=advisory, prompt_override=peer_prompt, peer_context={"from": sender["name"], "depth": int(item.get("depth") or 0) + 1})
            peer_reply, created, peers = self._apply_reply_directives(room, project, target, peer_reply, run_id=run_id, roster_names=roster_names, recipient_id=sender["id"])
            waiting_interactions.extend(created)
            waiting_interactions.extend(item for item in (peer_reply.evidence.get("interactions") or []) if item.get("id") not in {existing.get("id") for existing in waiting_interactions})
            posted_reply = self._post_agent_reply(room, target, peer_reply, recipient_id=sender["id"], kind="peer_message")
            replies.append(posted_reply)
            self._update_run_task(peer_task["id"], status="done" if peer_reply.ok else "failed", progress=100, result=peer_reply.text[:500], detail=(("پاسخ داده شد" if peer_reply.ok else "انجام نشد") if fa else f"Peer reply from {target['name']} to {sender['name']}"))
            for target_name, content in peers:
                pending_peers.append({"sender": target, "target_name": target_name, "content": content, "depth": int(item.get("depth") or 0) + 1, "source": posted_reply})

        failed_initial = [item for item in initial_replies if not (item.get("artifact") or {}).get("ok")]
        if cancel_event.is_set():
            self._finish_run(run_id, status="cancelled", summary="Stopped by user.")
        elif waiting_interactions:
            # Leave the run open in waiting_input so the UI can show the paused task until the user answers.
            waiting_task = self._add_run_task(run_id, "Waiting for your input / permission", status="in_progress", progress=50, detail=f"{len(waiting_interactions)} interaction(s) waiting")
            self._finish_run(run_id, status="waiting_input", summary=f"Waiting for you: {waiting_task['title']}", meta={"interactions": [i["id"] for i in waiting_interactions]})
        elif len(failed_initial) == len(initial_replies):
            self._finish_run(run_id, status="failed", summary="All replies failed. See task details for the recorded error.")
        else:
            self._complete_remaining_plan_tasks(run_id, language)
            self._finish_run(run_id, status="completed", summary=f"{len(initial_replies)} initial repl(ies), {len([r for r in replies if r.get('kind') in {'peer_message', 'handoff'}] )} peer message(s).")
        return replies

    def _complete_remaining_plan_tasks(self, run_id: str, language: str) -> None:
        rows = self.db.query("SELECT id, status FROM run_tasks WHERE run_id = ? ORDER BY order_index", (run_id,))
        for row in rows:
            if row.get("status") == "todo":
                self._update_run_task(
                    row["id"],
                    status="done",
                    progress=100,
                    detail="در پاسخ نهایی پوشش داده شد" if language == "fa" else "Covered in the final reply",
                )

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
        provider = self.db.query_one("SELECT name, kind, status, models_json, config_json FROM providers WHERE id = ?", (item.get("provider_id"),)) if item.get("provider_id") else None
        item["provider_name"] = provider["name"] if provider else ""
        item["provider_kind"] = provider["kind"] if provider else ""
        item["super_agent"] = bool(item["config"].get("super"))
        item["builtin"] = bool(item["config"].get("builtin"))
        item["internal"] = bool(item["config"].get("internal") or item["id"] in INTERNAL_AGENT_IDS)
        item["neuroforge_assisted"] = True
        if item["id"] == KAREN_ID:
            brain_id = str(item["config"].get("brain_provider_id") or item.get("provider_id") or "")
            brain_model = str(item["config"].get("brain_model") or item.get("model") or "")
            brain_row = self.db.query_one("SELECT name, kind, status FROM providers WHERE id = ?", (brain_id,)) if brain_id else None
            item["brain_provider_id"] = brain_id
            item["brain_model"] = brain_model
            item["brain_provider_name"] = brain_row["name"] if brain_row else ""
            item["brain_provider_kind"] = brain_row["kind"] if brain_row else ""
            item["brain_status"] = brain_row["status"] if brain_row else "unconfigured"
        item["neuroforge_assisted"] = True
        return item

    def _internal_agent_ids(self) -> set[str]:
        rows = self.db.query("SELECT id, config_json FROM agents WHERE id IN ('agt_core','agt_reviewer','agt_scout')")
        return {row["id"] for row in rows if row["id"] in INTERNAL_AGENT_IDS}

    def _migrate_internal_room_assignments(self) -> None:
        """Move NeuroForge's internal advisory agents fully behind the scenes.

        They remain available to backend workflows but never appear in user rooms.
        Existing rooms keep their history; a room that only contained internal
        agents gets Karen as its visible teammate instead.
        """
        for agent_id in sorted(INTERNAL_AGENT_IDS):
            row = self.db.query_one("SELECT id FROM agents WHERE id = ?", (agent_id,))
            if row:
                config = _loads((self.db.query_one("SELECT config_json FROM agents WHERE id = ?", (agent_id,)) or {}).get("config_json"), {})
                if not config.get("internal"):
                    config["internal"] = True
                    self.db.execute("UPDATE agents SET config_json = ? WHERE id = ?", (_dumps(config), agent_id))
        room_rows = self.db.query(
            "SELECT DISTINCT room_id FROM room_agents WHERE agent_id IN ('agt_core','agt_reviewer','agt_scout')"
        )
        for entry in room_rows:
            room_id = entry["room_id"]
            members = [row["agent_id"] for row in self.db.query("SELECT agent_id FROM room_agents WHERE room_id = ?", (room_id,))]
            visible = [agent_id for agent_id in members if agent_id not in INTERNAL_AGENT_IDS]
            room_row = self.db.query_one("SELECT * FROM projects_rooms WHERE id = ?", (room_id,))
            if not room_row:
                continue
            message_count = int((self.db.query_one("SELECT COUNT(*) AS n FROM messages WHERE room_id = ?", (room_id,)) or {}).get("n", 0))
            internal_only_direct = not visible and room_row["kind"] == "personal" and str(room_row["name"]).startswith("Direct: NeuroForge")
            if internal_only_direct and message_count == 0:
                for table in ("messages", "session_events", "sessions", "room_agents"):
                    self.db.execute(f"DELETE FROM {table} WHERE room_id = ?", (room_id,))
                self.db.execute("DELETE FROM projects_rooms WHERE id = ?", (room_id,))
                continue
            if not visible:
                visible = [KAREN_ID]
            self.db.execute("DELETE FROM room_agents WHERE room_id = ?", (room_id,))
            for agent_id in visible:
                if self.db.query_one("SELECT id FROM agents WHERE id = ?", (agent_id,)):
                    self.db.execute("INSERT OR IGNORE INTO room_agents (room_id,agent_id) VALUES (?,?)", (room_id, agent_id))

    def list_agents(self, *, include_internal: bool = False) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM agents ORDER BY CASE WHEN parent_agent_id IS NULL THEN 0 ELSE 1 END, name")
        result = []
        for row in rows:
            agent = self._agent_from_row(row)
            if agent.get("internal") and not include_internal:
                continue
            count = self.db.query_one("SELECT COUNT(*) AS n FROM messages WHERE sender_type = 'agent' AND sender_id = ?", (agent["id"],))
            actions = self.db.query_one("SELECT COUNT(*) AS n FROM timeline_events WHERE agent_id = ? AND type = 'agent.reply'", (agent["id"],))
            rooms = self.db.query("SELECT room_id FROM room_agents WHERE agent_id = ?", (agent["id"],))
            agent["usage"] = {"messages": int((count or {}).get("n", 0)), "actions": int((actions or {}).get("n", 0)), "tokens": None}
            agent["room_ids"] = [room["room_id"] for room in rooms]
            result.append(agent)
        priority = {KAREN_ID: 0, "agt_core": 1, "agt_reviewer": 2, "agt_scout": 3}
        result.sort(key=lambda item: (0 if not item.get("parent_agent_id") else 1, priority.get(item["id"], 10), item.get("name", "").lower()))
        return result

    def _normalize_consultant_config(self, raw: Any) -> dict[str, Any] | None:
        """Validate the optional hidden consultant model attached to an agent."""
        if raw is None:
            return None
        if not isinstance(raw, dict):
            raise ValueError("consultant must be an object.")
        if not bool(raw.get("enabled")):
            return {"enabled": False}
        provider_id = str(raw.get("provider_id") or "").strip()
        model = str(raw.get("model") or "").strip()
        if not provider_id:
            raise ValueError("Choose a consultant provider or disable the agent consultant.")
        if not model:
            raise ValueError("Choose a consultant model or disable the agent consultant.")
        provider = self.get_provider(provider_id)
        kind = str(provider.get("kind") or "")
        if kind not in {"openai-compatible", "ollama-local", "opencode"}:
            raise ValueError("Agent consultant must use an HTTP chat provider (OpenAI-compatible, Z.AI, custom or Ollama) or OpenCode CLI; other CLI providers are too expensive for silent background checks.")

        def bounded(key: str, default: int, low: int, high: int) -> int:
            try:
                value = int(raw.get(key) if raw.get(key) is not None else default)
            except (TypeError, ValueError):
                value = default
            return max(low, min(high, value))

        timeout_default, timeout_low, timeout_high = (60, 15, 120) if kind == "opencode" else (20, 5, 60)
        return {
            "enabled": True,
            "provider_id": provider_id,
            "model": model[:200],
            "max_tokens": bounded("max_tokens", 220, 64, 600),
            "timeout_seconds": bounded("timeout_seconds", timeout_default, timeout_low, timeout_high),
            "context_chars": bounded("context_chars", 3500, 800, 8000),
        }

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
        if not model and provider is not None and engine in CLI_KINDS:
            config_default = str((provider.get("config") or {}).get("default_model") or "").strip()
            model = config_default or next((str(item) for item in (provider.get("models") or []) if str(item).startswith(("opencode-go/", "opencode/"))), "")
        if not model and engine in {"openai-compatible", "ollama-local"}:
            raise ValueError("Model name is required for HTTP model providers. Test the provider first to discover its models.")
        visibility = str(data.get("subagent_visibility") or "unavailable")
        if visibility not in {"full", "partial", "unavailable"}:
            raise ValueError("subagent_visibility must be full, partial or unavailable.")
        config = dict(data.get("config") or {})
        if "consultant" in config:
            normalized_consultant = self._normalize_consultant_config(config.get("consultant"))
            if normalized_consultant is None:
                config.pop("consultant", None)
            else:
                config["consultant"] = normalized_consultant
        config["neuroforge_assisted"] = True
        if provider is not None and engine in CLI_KINDS and not config.get("instruction"):
            config["instruction"] = str(data.get("instruction") or "")[:4000]
        capabilities = data.get("capabilities") or (provider.get("capabilities") if provider else {}) or {}
        capabilities = {**capabilities, "neuroforge_assisted": True}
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
        for key in ("name", "role", "current_task"):
            if key in data and data[key] is not None:
                updates[key] = str(data[key])
        config_patch: dict[str, Any] = {}
        remove_consultant = False
        if "config" in data:
            config_patch = dict(data["config"] or {})
            if "consultant" in config_patch:
                normalized_cfg = self._normalize_consultant_config(config_patch.get("consultant"))
                if normalized_cfg is None:
                    config_patch.pop("consultant", None)
                    remove_consultant = True
                else:
                    config_patch["consultant"] = normalized_cfg
        consultant_supplied = "consultant" in data
        if consultant_supplied:
            normalized_consultant = self._normalize_consultant_config(data.get("consultant"))
            if normalized_consultant is None:
                remove_consultant = True
                config_patch.pop("consultant", None)
            else:
                config_patch["consultant"] = normalized_consultant
        if "status" in data:
            status = str(data["status"])
            if status not in {"idle", "working", "waiting", "paused", "offline", "disabled", "done", "failed"}:
                raise ValueError("Unsupported agent status.")
            updates["status"] = status

        provider_changed = "provider_id" in data and data.get("provider_id") is not None
        if provider_changed:
            provider_id = str(data.get("provider_id") or "").strip()
            if not provider_id:
                raise ValueError("provider_id is required.")
            provider = self.get_provider(provider_id)
            if provider["kind"] == "neuroforge":
                raise ValueError("NeuroForge runs automatically in the backend for every agent; choose a model provider such as OpenCode, OpenAI-compatible or Ollama for the agent's brain.")
            chosen = str(data.get("model") or (provider.get("config") or {}).get("default_model") or "").strip()
            if not chosen and provider.get("models"):
                chosen = str(provider["models"][0])
            if not chosen and provider["kind"] in CLI_KINDS:
                current_model = str(agent.get("model") or "").strip()
                if current_model and not str((provider.get("config") or {}).get("default_model") or ""):
                    chosen = current_model
            if not chosen:
                raise ValueError("Model name is required for this agent's provider. Test the provider to discover its models.")
            if agent_id == KAREN_ID:
                self.set_karen_brain(provider_id, chosen)
            else:
                updates["provider_id"] = provider_id
                updates["engine"] = provider["kind"]
                updates["model"] = chosen
        elif "model" in data and data["model"] is not None:
            model = str(data["model"]).strip()
            if not model:
                raise ValueError("Model name is required.")
            if agent_id == KAREN_ID:
                provider_id = str((agent.get("config") or {}).get("brain_provider_id") or agent.get("provider_id") or "")
                if not provider_id:
                    raise ValueError("Connect a model provider to Karen first.")
                self.set_karen_brain(provider_id, model)
            else:
                updates["model"] = model

        # Merge config patches onto the freshest row (Karen's brain binding may
        # have just been updated by set_karen_brain above).
        if config_patch or remove_consultant:
            latest = self._get_agent(agent_id)
            merged_config = {**(latest.get("config") or {}), **config_patch}
            if remove_consultant:
                merged_config.pop("consultant", None)
            updates["config_json"] = _dumps(merged_config)

        if updates:
            assignments = ", ".join(f"{key} = ?" for key in updates)
            self.db.execute(f"UPDATE agents SET {assignments} WHERE id = ?", [*updates.values(), agent_id])
            self.add_timeline(agent_id=agent_id, type="agent.updated", title=f"Agent updated: {updates.get('name', self._get_agent(agent_id)['name'])}", payload={"agent_id": agent_id, "provider_id": updates.get("provider_id"), "model": updates.get("model")})
            self.emit("agents.changed", self._get_agent(agent_id))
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
        if agent_id == KAREN_ID or agent.get("super_agent"):
            raise ValueError("Karen is the permanent central Super Agent with full access to every chat and project; she cannot be deleted.")
        if agent.get("internal") or agent_id in INTERNAL_AGENT_IDS:
            raise ValueError("Internal NeuroForge backend roles are not user agents and cannot be deleted.")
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

    def ensure_direct_room(self, agent_id: str, project_id: str | None = None) -> dict[str, Any]:
        agent = self._get_agent(agent_id)
        project = self.get_project(project_id) if project_id else self._ensure_default_project()
        existing = self.db.query_one("SELECT id FROM projects_rooms WHERE project_id = ? AND kind = 'personal' AND name = ?", (project["id"], f"Direct: {agent['name']}"))
        if existing:
            room = self.get_room(existing["id"])
            if agent_id not in [item["id"] for item in room["agents"]]:
                room = self.assign_room_agents(room["id"], [*[item["id"] for item in room["agents"]], agent_id])
            return room
        return self.create_room(project["id"], {"name": f"Direct: {agent['name']}", "kind": "personal", "category": "Direct", "auto_dispatch": True, "agent_ids": [agent_id]})

    def agent_message(self, agent_id: str, content: str, project_id: str | None = None, room_id: str | None = None) -> dict[str, Any]:
        agent = self._get_agent(agent_id)
        if room_id:
            room = self.get_room(room_id)
            if agent_id != KAREN_ID and agent_id not in [item["id"] for item in room["agents"]]:
                raise ValueError(f"{agent['name']} is not a member of this room. Add the agent to the room first.")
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
        config = dict(data.get("config") or {})
        if kind in CLI_KINDS:
            if config.get("command"):
                # Explicit command (advanced override / custom harness command): keep it verbatim.
                config.setdefault("auto_command", False)
                config.setdefault("manual_command", True)
            else:
                config.setdefault("auto_command", True)
            config.setdefault("executable", str(config.get("executable") or ""))
        self.db.execute(
            "INSERT INTO providers (id,name,kind,base_url,models_json,capabilities_json,config_json,status,created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (provider_id, name[:120], kind, base_url, _dumps(data.get("models") or []), _dumps(data.get("capabilities") or {}), _dumps(config), "unknown", ts),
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
        consultant_users: list[str] = []
        for row in self.db.query("SELECT name, config_json FROM agents"):
            cfg = _loads(row.get("config_json"), {})
            consultant = cfg.get("consultant") if isinstance(cfg.get("consultant"), dict) else {}
            if consultant.get("enabled") and str(consultant.get("provider_id") or "") == provider_id:
                consultant_users.append(str(row.get("name") or "agent"))
        if consultant_users:
            raise ValueError(f"Provider is used as consultant by agents: {', '.join(consultant_users)}")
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
        if isinstance(result.get("models"), list) and (result["models"] or not provider.get("models")):
            updates["models_json = ?"] = _dumps(result["models"])
        if isinstance(result.get("capabilities"), dict):
            merged = {**(provider.get("capabilities") or {}), **result["capabilities"]}
            updates["capabilities_json = ?"] = _dumps(merged)
        config = dict(provider.get("config") or {})
        config_changed = False
        if result.get("executable") and config.get("executable") != result.get("executable"):
            config["executable"] = result["executable"]
            config_changed = True
        if result.get("invocation_preview"):
            config["invocation_preview"] = result["invocation_preview"]
            config_changed = True
        if isinstance(result.get("model_catalog"), dict) and result["model_catalog"]:
            config["model_catalog"] = result["model_catalog"]
            config_changed = True
        discovered = result.get("models") if isinstance(result.get("models"), list) else []
        if discovered and not config.get("default_model"):
            preferred = next((item for item in discovered if str(item).startswith(("opencode-go/", "opencode/", "deepseek"))), discovered[0])
            config["default_model"] = str(preferred)
            config_changed = True
        if result.get("model_discovery"):
            config["model_discovery"] = result["model_discovery"]
            config_changed = True
        if config_changed:
            updates["config_json = ?"] = _dumps(config)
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
        run_id = _id("wrun")
        ts = now()
        self.db.execute("INSERT INTO workflow_runs (id,workflow_id,status,result_json,created_at) VALUES (?,?,?,?,?)", (run_id, workflow_id, "running", "{}", ts))
        chat_run = self._create_run(kind="workflow", title=f"Workflow: {workflow['name']}", project_id=project["id"], room_id=room["id"])
        self._add_run_task(chat_run["id"], "Prepare workflow & automatic subagent huddle", status="done", progress=100, detail="Huddle room and subagent chats are created and managed by Studio automatically.")
        advisory_text = f"Workflow: {workflow['name']}. {workflow.get('description') or ''}. Steps: " + "; ".join(f"{node['title']}: {node['instruction'][:160]}" for node in nodes)
        advisory_task = self._add_run_task(chat_run["id"], "NeuroForge workflow advisory analysis (mandatory)")
        advisory = self._run_advisory_for_turn(chat_run["id"], advisory_task["id"], project, {"content": advisory_text, "id": f"wf-{run_id}"})
        steps: list[dict[str, Any]] = []
        completed_children: list[dict[str, Any]] = []
        peer_messages: list[str] = []
        waiting_interactions: list[dict[str, Any]] = []
        all_ok = True
        for index, node in enumerate(nodes):
            agent = self._get_agent(node["agent_id"])
            child = self.register_subagent(runner["id"], {"name": f"{node['title']} ({agent['name']})", "role": agent["role"], "task": node["instruction"], "status": "working", "visibility": "full"}, project_id=project["id"])
            self.db.execute("INSERT OR IGNORE INTO room_agents (room_id,agent_id) VALUES (?,?)", (room["id"], child["id"]))
            self._set_agent_status(child["id"], "working", node["instruction"])
            step_task = self._add_run_task(chat_run["id"], f"Step {index + 1}: {node['title']}", owner_agent_id=agent["id"], status="in_progress", progress=10, detail=f"Subagent {child['name']} is working")
            if completed_children:
                prev = completed_children[-1]
                handoff = self._insert_message(
                    room["id"],
                    sender_type="agent",
                    sender_id=prev["child"]["id"],
                    sender_name=prev["child"]["name"],
                    recipient_id=child["id"],
                    kind="handoff",
                    content=(
                        f"Handoff from {prev['child']['name']} to {child['name']}: step «{prev['node']['title']}» finished with ok={prev['ok']}. "
                        f"Result excerpt: {prev['reply_preview'][:300]}. Continue with: {node['instruction'][:420]}"
                    ),
                    artifact={"peer": True, "automated": True, "workflow_run_id": run_id, "step_index": index},
                    requires_response=False,
                )
                peer_messages.append(handoff["id"])
            prompt_message = {"content": node["instruction"], "kind": "command", "sender_name": "Workflow", "sender_type": "user", "id": run_id}
            reply = self._invoke_agent(agent, room, project, prompt_message, run_id=chat_run["id"], run_task_id=step_task["id"], advisory=advisory)
            current_roster = [item["name"] for item in self._room_agents(room["id"])]
            reply, created, peers = self._apply_reply_directives(room, project, agent, reply, run_id=chat_run["id"], roster_names=current_roster, recipient_id="all")
            waiting_interactions.extend(created)
            posted = self._post_agent_reply(room, agent, reply, recipient_id="all", kind="report")
            self.db.execute("UPDATE agents SET status = ?, current_task = ? WHERE id = ?", ("done" if reply.ok else "failed", node["instruction"][:500], child["id"]))
            self.emit("agents.changed", self._get_agent(child["id"]))
            if not reply.ok:
                all_ok = False
            steps.append({"index": index, "node": node, "agent_id": agent["id"], "agent_name": agent["name"], "subagent_id": child["id"], "ok": reply.ok, "action": reply.action, "evidence": reply.evidence, "message_id": posted["id"], "reply_preview": reply.text[:1000]})
            entry = {"child": child, "node": node, "ok": reply.ok, "reply_preview": reply.text[:1000]}
            if completed_children:
                prev_child = completed_children[-1]["child"]
                report = self._insert_message(
                    room["id"],
                    sender_type="agent",
                    sender_id=child["id"],
                    sender_name=child["name"],
                    recipient_id=prev_child["id"],
                    kind="peer_message",
                    content=f"Report to {prev_child['name']} from {child['name']}: completed «{node['title']}» (ok={reply.ok}). Result: {reply.text[:300]}",
                    artifact={"peer": True, "automated": True, "workflow_run_id": run_id, "step_index": index},
                    requires_response=False,
                )
                peer_messages.append(report["id"])
            completed_children.append(entry)
            self._update_run_task(step_task["id"], status="done" if reply.ok else "failed", progress=100, result=reply.text[:500], detail=f"Subagent {child['name']} finished ok={reply.ok}; automatic peer handoff recorded")
            if not reply.ok and node.get("stop_on_failure"):
                break
        status = "completed" if all_ok else "completed_with_errors"
        finished = now()
        result = {"runner_agent_id": runner["id"], "room_id": room["id"], "steps": steps, "all_ok": all_ok, "studio_run_id": chat_run["id"], "subagent_peer_message_ids": peer_messages}
        self.db.execute("UPDATE workflow_runs SET status = ?, result_json = ?, finished_at = ? WHERE id = ?", (status, _dumps(result), finished, run_id))
        self._set_agent_status(runner["id"], "idle", "")
        self.db.execute("UPDATE agents SET current_task = ? WHERE id = ?", (f"Completed run {run_id} ({status})", runner["id"]))
        self.add_timeline(project_id=project["id"], room_id=room["id"], agent_id=runner["id"], type="workflow.completed", title=f"Workflow run {status}: {workflow['name']}", detail=f"{len(steps)} step(s), all_ok={all_ok}, subagent peer messages={len(peer_messages)}", payload={"workflow_id": workflow_id, "run_id": run_id, "studio_run_id": chat_run["id"], "status": status})
        self.emit("workflows.changed", {"project_id": project["id"], "run_id": run_id})
        if waiting_interactions:
            self._add_run_task(chat_run["id"], "Waiting for your input / permission", status="in_progress", progress=50, detail="Workflow paused for user interaction")
            self._finish_run(chat_run["id"], status="waiting_input", summary=f"Workflow {status}; waiting for {len(waiting_interactions)} interaction(s).", meta={"interactions": [item["id"] for item in waiting_interactions]})
        else:
            self._finish_run(chat_run["id"], status="completed" if all_ok else "failed", summary=f"Workflow {status}: {len(steps)} step(s), {len(peer_messages)} automatic subagent peer message(s).")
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
    def list_memory(self, project_id: str, query: str | None = None, *, include_shared: bool = False) -> list[dict[str, Any]]:
        self.get_project(project_id)
        if include_shared:
            rows = self.db.query("SELECT * FROM memory_entries WHERE project_id IN (?, ?) ORDER BY created_at DESC", (project_id, SHARED_MEMORY_SCOPE))
        else:
            rows = self.db.query("SELECT * FROM memory_entries WHERE project_id = ? ORDER BY created_at DESC", (project_id,))
        result = []
        needle = (query or "").lower().strip()
        for row in rows:
            item = dict(row)
            item["tags"] = _loads(item.pop("tags_json", "[]"), [])
            item["shared"] = item.get("project_id") == SHARED_MEMORY_SCOPE
            if needle and needle not in (item["title"] + " " + item["content"] + " " + " ".join(item["tags"])).lower():
                continue
            result.append(item)
        return result

    def list_shared_memory(self, query: str | None = None) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM memory_entries WHERE project_id = ? ORDER BY created_at DESC", (SHARED_MEMORY_SCOPE,))
        result = []
        needle = (query or "").lower().strip()
        for row in rows:
            item = dict(row)
            item["tags"] = _loads(item.pop("tags_json", "[]"), [])
            item["shared"] = True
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
        shared = bool(data.get("shared"))
        storage_project = SHARED_MEMORY_SCOPE if shared else project_id
        tags = [str(tag) for tag in (data.get("tags") or [])]
        if shared and "shared" not in tags:
            tags.append("shared")
        self.db.execute("INSERT INTO memory_entries (id,project_id,kind,title,content,tags_json,created_at) VALUES (?,?,?,?,?,?,?)", (entry_id, storage_project, str(data.get("kind") or "decision"), title[:200], content, _dumps(tags), ts))
        row = self.db.query_one("SELECT * FROM memory_entries WHERE id = ?", (entry_id,)) or {}
        item = dict(row)
        item["tags"] = _loads(item.pop("tags_json", "[]"), [])
        item["shared"] = shared
        self.add_timeline(project_id=project_id, type="memory.created", title=f"Memory saved: {title}", detail=str(data.get("kind") or "decision") + (" (shared)" if shared else ""), payload={"memory_id": entry_id, "shared": shared})
        self.emit("memory.changed", {"project_id": project_id, "shared": shared})
        return item

    def delete_memory(self, entry_id: str) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM memory_entries WHERE id = ?", (entry_id,))
        if not row:
            raise KeyError(f"Memory entry not found: {entry_id}")
        shared = row.get("project_id") == SHARED_MEMORY_SCOPE
        self.db.execute("DELETE FROM memory_entries WHERE id = ?", (entry_id,))
        self.add_timeline(project_id=None if shared else row["project_id"], type="memory.deleted", title=f"Memory removed: {row['title']}", payload={"memory_id": entry_id, "shared": shared})
        self.emit("memory.changed", {"project_id": None if shared else row["project_id"], "shared": shared})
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
        messages = self.list_messages(room_id, limit=limit, include_internal=False)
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
        local = self._voice.status() if self._voice is not None else {"languages": ["fa", "en"], "stt": {"available": False, "models": {}}, "tts": {"available": False, "voices": [], "default_voices": voice_mod.TTS_DEFAULT}}
        local.update({
            "browser_tts": "Used as an automatic fallback in the renderer if neural TTS is offline.",
            "browser_stt": "Not relied on: Electron Web Speech recognition needs a network service and fails in packaged apps. Studio uses local Vosk STT instead.",
            "server_transcription": {"available": ready, "providers": configured},
            "languages": ["fa", "en"],
            "native_provider_audio": "Local Vosk handles Persian/English speech-to-text; Edge neural voices handle TTS with system voices as fallback.",
        })
        return local

    def transcribe(self, provider_id: str, audio: bytes, filename: str = "recording.webm", language: str = "") -> dict[str, Any]:
        provider = self.get_provider(provider_id)
        result = openai_compatible.transcribe_audio(provider, audio, filename, language)
        self._audit(provider_id=provider_id, provider_name=provider["name"], host=urlparse(provider.get("base_url") or "").netloc, metadata={"kind": "audio_transcription", "ok": result.get("ok"), "bytes": len(audio), "language": language})
        return result

    def transcribe_local(self, audio: bytes, *, filename: str = "recording.wav", language: str = "fa", hints: str = "") -> dict[str, Any]:
        if self._voice is None:
            raise voice_mod.VoiceUnavailable("Voice service is not initialized.")
        result = self._voice.transcribe(audio, filename=filename, language=language, hints=hints)
        self._audit(provider_id=None, provider_name="local-vosk", metadata={"kind": "local_speech_to_text", "ok": result.get("ok"), "bytes": len(audio), "language": result.get("language"), "duration_ms": result.get("duration_ms"), "empty": result.get("empty")})
        return result

    def open_voice_stream(self, language: str = "fa", hints: str = "") -> Any:
        if self._voice is None:
            raise voice_mod.VoiceUnavailable("Voice service is not initialized.")
        return self._voice.open_stream(language=language, hints=hints)

    def synthesize_speech(self, text: str, *, language: str = "fa", voice: str = "", concise: bool = False, emotion: str = "auto") -> tuple[bytes, str]:
        if self._voice is None:
            raise voice_mod.VoiceUnavailable("Voice service is not initialized.")
        audio, selected = self._voice.synthesize(text, language=language, voice=voice or None, concise=concise, emotion=emotion)
        self._audit(provider_id=None, provider_name="edge-tts", metadata={"kind": "neural_text_to_speech", "language": language, "voice": selected, "chars": len(text), "concise": bool(concise), "emotion": emotion, "bytes": len(audio)})
        return audio, selected

    def prepare_voice_model(self, language: str = "fa") -> dict[str, Any]:
        if self._voice is None:
            raise voice_mod.VoiceUnavailable("Voice service is not initialized.")
        lang = (language or "fa").lower()[:2]
        if lang not in voice_mod.VOSK_MODELS:
            raise ValueError("Only fa and en speech models are supported.")
        if self._voice.model_path(lang) is None:
            threading.Thread(target=self._voice.download_model, args=(lang,), daemon=True).start()
        return self.voice_status()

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

    # =============================================== provider & brain helpers
    def set_karen_brain(self, provider_id: str, model: str = "") -> dict[str, Any]:
        provider = self.get_provider(provider_id)
        if provider["kind"] == "neuroforge":
            raise ValueError("Karen's brain must be an external model backend, not the NeuroForge engine itself.")
        chosen = str(model or (provider.get("config") or {}).get("default_model") or "").strip()
        if not chosen:
            chosen = next((str(item) for item in (provider.get("models") or []) if str(item).startswith(("opencode-go/", "opencode/", "deepseek"))), "")
        if not chosen and provider.get("models"):
            chosen = str(provider["models"][0])
        if not chosen:
            raise ValueError("Choose a model for Karen first. Test the provider to discover its models.")
        row = self.db.query_one("SELECT config_json FROM agents WHERE id = ?", (KAREN_ID,))
        if not row:
            raise KeyError("Karen agent is missing.")
        config = _loads(row["config_json"], {})
        config["brain_provider_id"] = provider_id
        config["brain_model"] = chosen
        config["brain_kind"] = provider["kind"]
        self.db.execute("UPDATE agents SET provider_id = ?, model = ?, config_json = ? WHERE id = ?", (provider_id, chosen, _dumps(config), KAREN_ID))
        self.add_timeline(agent_id=KAREN_ID, type="karen.brain_updated", title=f"Karen model connected: {provider['name']}", detail=f"{chosen} ({provider['kind']})", payload={"provider_id": provider_id, "model": chosen})
        self.emit("agents.changed", self._get_agent(KAREN_ID))
        return self._get_agent(KAREN_ID)

    def _karen_brain(self, agent: dict[str, Any]) -> tuple[dict[str, Any] | None, str, str]:
        config = agent.get("config") or {}
        provider_id = str(config.get("brain_provider_id") or agent.get("provider_id") or "")
        model = str(config.get("brain_model") or agent.get("model") or "")
        provider = None
        if provider_id:
            row = self.db.query_one("SELECT * FROM providers WHERE id = ?", (provider_id,))
            provider = self._provider_from_row(row) if row else None
        if not provider or provider["kind"] == "neuroforge":
            return None, model, "no external model backend is bound"
        if provider["kind"] in CLI_KINDS:
            detection = cli_agents.detect(provider)
            if not detection.get("available"):
                return provider, model, f"{provider['name']} is not installed or not found"
        elif provider["kind"] in {"openai-compatible", "ollama-local"}:
            cfg = provider.get("config") or {}
            if not provider.get("base_url"):
                return provider, model, "provider base_url is empty"
            if not provider.get("has_key") and provider["kind"] == "openai-compatible" and not cfg.get("key_optional"):
                return provider, model, "no API key is stored in the vault"
        if not model:
            model = str((provider.get("config") or {}).get("default_model") or "") or (str(provider["models"][0]) if provider.get("models") else "")
        return provider, model, ""

    def connect_provider_auto(self, data: dict[str, Any], *, use_for_self: bool = False) -> dict[str, Any]:
        kind = str(data.get("kind") or "").strip()
        if kind not in SUPPORTED_PROVIDER_KINDS or kind == "neuroforge":
            raise ValueError(f"Unsupported external provider kind: {kind}")
        name = str(data.get("name") or "").strip() or kind
        base_url = str(data.get("base_url") or "").strip()
        if kind == "ollama-local" and not base_url:
            base_url = "http://127.0.0.1:11434/v1"
        if kind == "openai-compatible" and not base_url:
            raise ValueError("Base URL is required for an OpenAI-compatible provider.")
        config = dict(data.get("config") or {})
        manual_models: list[str] = []
        raw_models = data.get("models")
        if isinstance(raw_models, list):
            for item in raw_models[:300]:
                text = str(item or "").strip()[:200]
                if text and text not in manual_models:
                    manual_models.append(text)
        if kind in CLI_KINDS:
            config.setdefault("auto_command", True)
            if data.get("executable"):
                config["executable"] = data["executable"]
        if data.get("model"):
            config["default_model"] = str(data["model"])
        elif manual_models and not config.get("default_model"):
            config["default_model"] = manual_models[0]
        provider = self.create_provider({"name": name, "kind": kind, "base_url": base_url, "models": manual_models, "config": config})
        if data.get("api_key"):
            self.set_provider_key(provider["id"], str(data["api_key"]))
        tested = self.test_provider(provider["id"])
        refreshed = tested["provider"]
        result = tested["result"]
        bound = False
        chosen_model = str((refreshed.get("config") or {}).get("default_model") or "")
        if use_for_self and result.get("ok"):
            self.set_karen_brain(refreshed["id"], chosen_model)
            bound = True
        return {"provider": refreshed, "result": result, "karen_bound": bound, "models": refreshed.get("models") or []}

    def _karen_greeting_reply(self, agent: dict[str, Any]) -> AdapterReply:
        provider, model, reason = self._karen_brain(agent)
        brain = f"{provider['name']} · {model}" if provider and not reason else "فعلاً به مدل وصل نیستم"
        projects = self.list_projects()
        active = self.list_runs(limit=5, status="running")
        text = (
            f"سلام! من کارن هستم، سوپرایجنت و رئیس‌دفتر NeuroForge Studio. الان {len(projects)} پروژه در کارگاه داریم"
            + (f" و {len(active)} کار در حال اجراست" if active else "")
            + f".\nمغز مدل من: {brain}.\nمی‌توانم پروژه و پوشه و فایل بسازم، ایجنت تعریف کنم، به همه اتاق‌ها و فایل‌ها سر بزنم، وضعیت کار همه را بگویم، پروایدر جدید وصل کنم و کارها را با NeuroForge پیش ببرم. مثلاً بگو: «وضعیت ایجنت‌های پروژه را بگو» یا «یک فایل notes.md بساز و داخلش بنویس سلام»."
        )
        return AdapterReply(text=text, ok=True, action="super-agent", evidence={"karen": True, "intent": "greeting", "brain_ready": bool(provider and not reason), "brain_reason": reason, "model": model})

    def _karen_fallback_reply(self, agent: dict[str, Any], reason: str, advisory: dict[str, Any] | None) -> AdapterReply:
        advisory_text = str((advisory or {}).get("compact") or "").strip()
        text = "کارن الان به یک مدل فعال وصل نیست؛ برای گفت‌وگوی آزاد یک مدل از AI Hub وصل کن یا به من بگو «به OpenCode وصل شو»."
        if reason:
            text += f" علت: {reason}."
        text += " تا آن موقع هم می‌توانم دستورهای مستقیم را اجرا کنم: ساخت پروژه، پوشه و فایل، ساخت ایجنت، خواندن فایل‌ها، وضعیت کار تیم و تحلیل NeuroForge."
        if advisory_text:
            text += "\n\nخلاصهٔ تحلیل NeuroForge:\n" + advisory_text[:800]
        return AdapterReply(text=text, ok=True, action="super-agent", evidence={"karen": True, "fallback": True, "brain_reason": reason, "neuroforge_advisory": {key: (advisory or {}).get(key) for key in ("ok", "mode", "gate", "cached")}})

    def _invoke_karen(self, agent: dict[str, Any], room: dict[str, Any], project: dict[str, Any] | None, message: dict[str, Any], *, run_id: str | None = None, run_task_id: str | None = None, advisory: dict[str, Any] | None = None, prompt_override: str | None = None) -> AdapterReply:
        content = str(message.get("content") or "").strip()
        # Peer conversations: Karen answers as a teammate through her model, no tool intent parsing.
        if prompt_override is not None:
            return self._karen_model_reply(agent, room, project, message, run_id=run_id, run_task_id=run_task_id, advisory=advisory, prompt_override=prompt_override)
        if re.match(r"^(سلام|درود|سلام علیکم|hi|hello|hey|خوبی|چطوری|چه خبر)(\s+(کارن|کارن جون|عزیزم|خوبی|چطوری))?[!.\s؟?]*$", content, re.IGNORECASE):
            return self._karen_greeting_reply(agent)
        projects = self.list_projects()
        agents = self.list_agents()
        rooms: list[dict[str, Any]] = []
        for item in projects:
            try:
                rooms.extend(self.list_rooms(item["id"]))
            except Exception:
                continue
        providers = self.list_providers()
        integrations = self.list_integrations()
        plan = karen_planner.parse_intent(content, projects=projects, agents=agents, rooms=rooms, providers=providers, integrations=integrations)
        actions = plan.get("actions") or []
        if plan.get("intent") == "work.resume" or (actions and actions[0].get("action") == "work.resume"):
            resume_reply = self._continue_previous_work(agent, room, project, message, run_id=run_id, run_task_id=run_task_id, advisory=advisory)
            if resume_reply is not None:
                return resume_reply
        if not actions:
            reply = self._karen_model_reply(agent, room, project, message, run_id=run_id, run_task_id=run_task_id, advisory=advisory)
            reply.evidence.setdefault("values", {"faith_love_layer": bool(self.get_setting("faith_love_layer", True))})
            return reply
        sections: list[str] = []
        action_results: list[dict[str, Any]] = []
        attachments: list[dict[str, Any]] = []
        interactions: list[dict[str, Any]] = []
        browser_url = ""
        overall_ok = True
        action_language = reply_style.detect_language(content)
        first_action = True
        for action in actions:
            raw_title = str(action.get("title") or action.get("action") or "Karen action")
            action_name = str(action.get("action") or "")
            title = progress_plan.friendly_action_title(action_name, raw_title, action_language)
            if first_action and run_task_id:
                task = self._update_run_task(
                    run_task_id,
                    title=title,
                    detail=("در حال انجام…" if action_language == "fa" else "Working on it…"),
                    status="in_progress",
                    progress=20,
                    owner_agent_id=KAREN_ID,
                )
            else:
                task = (
                    self._add_run_task(
                        run_id,
                        title,
                        owner_agent_id=KAREN_ID,
                        status="in_progress",
                        progress=20,
                        detail=("در حال انجام…" if action_language == "fa" else "Working on it…"),
                    )
                    if run_id
                    else None
                )
            first_action = False
            try:
                result = self._execute_karen_action(action, room=room, project=project, run_id=run_id, task_id=task["id"] if task else None, advisory=advisory, original_message=content)
            except Exception as exc:
                if isinstance(exc, ValueError) and str(exc).strip():
                    action_text = str(exc)
                else:
                    action_text = reply_style.friendly_failure_text(f"{type(exc).__name__}: {exc}", action_language, agent_name=str(agent.get("name") or "کارن"))
                result = {"ok": False, "text": action_text, "evidence": {"raw_error": f"{type(exc).__name__}: {exc}"}}
            if task:
                self._update_run_task(
                    task["id"],
                    status="done" if result.get("ok") else "failed",
                    progress=100,
                    result=str(result.get("text") or "")[:500],
                    detail=(("انجام شد" if result.get("ok") else "انجام نشد") if action_language == "fa" else ("Done" if result.get("ok") else "Failed")),
                )
            overall_ok = overall_ok and bool(result.get("ok", True))
            sections.append(str(result.get("text") or "").strip())
            action_results.append({"action": action.get("action"), "args": action.get("args") or {}, "ok": bool(result.get("ok", True)), "waiting": bool(result.get("waiting"))})
            if result.get("attachments"):
                attachments.extend(result["attachments"])
            if result.get("interaction"):
                interactions.append(result["interaction"])
            if result.get("browser_url"):
                browser_url = result["browser_url"]
        evidence: dict[str, Any] = {
            "karen": True,
            "intent": plan.get("intent"),
            "actions": action_results,
            "neuroforge_advisory": {key: (advisory or {}).get(key) for key in ("ok", "mode", "gate", "cached")},
            "memory_mode": bool(self.get_setting("memory_mode", True)),
        }
        if attachments:
            evidence["attachments"] = attachments
        if interactions:
            evidence["interactions"] = [{"id": item["id"], "kind": item["kind"], "title": item["title"], "prompt": item["prompt"], "url": item.get("url") or "", "status": item["status"]} for item in interactions]
        if browser_url:
            evidence["browser_url"] = browser_url
        return AdapterReply(text="\n\n".join(section for section in sections if section) or "انجام شد.", ok=overall_ok, action="super-agent", evidence=evidence)

    def _karen_model_reply(self, agent: dict[str, Any], room: dict[str, Any], project: dict[str, Any] | None, message: dict[str, Any], *, run_id: str | None = None, run_task_id: str | None = None, advisory: dict[str, Any] | None = None, prompt_override: str | None = None) -> AdapterReply:
        provider, model, reason = self._karen_brain(agent)
        if not provider or reason:
            return self._karen_fallback_reply(agent, reason, advisory)
        pseudo = dict(agent)
        pseudo["config"] = {**(agent.get("config") or {}), "super": False, "builtin": False}
        pseudo["engine"] = provider["kind"]
        pseudo["provider_id"] = provider["id"]
        pseudo["model"] = model
        pseudo["role"] = "Super Agent · Chief of Staff"
        reply = self._invoke_agent(pseudo, room, project, message, run_id=run_id, run_task_id=run_task_id, advisory=advisory, prompt_override=prompt_override)
        reply.action = "super-agent"
        reply.evidence["karen"] = True
        reply.evidence["brain"] = {"provider_id": provider["id"], "provider_name": provider["name"], "model": model, "kind": provider["kind"]}
        return reply

    def cancel_run(self, run_id: str) -> dict[str, Any]:
        run = self.get_run(run_id)
        if run.get("status") not in {"running", "waiting_input"}:
            raise ValueError("Only a running or waiting run can be stopped.")
        event = self._run_cancel_events.get(run_id)
        if event is not None:
            event.set()
        else:
            # Waiting/stale runs have no active invocation; finish them directly.
            self._finish_run(run_id, status="cancelled", summary="Stopped by user.")
        try:
            self.add_timeline(
                project_id=run.get("project_id"),
                room_id=run.get("room_id"),
                type="run.cancelled",
                title=f"Run stopped: {str(run.get('title') or '')[:80]}",
                detail="Stopped by user",
                payload={"run_id": run_id},
            )
        except Exception:
            pass
        self.emit("run.cancel_requested", {"run_id": run_id, "room_id": run.get("room_id")})
        try:
            current = self.get_run(run_id)
        except Exception:
            current = run
        return {"ok": True, "run_id": run_id, "status": current.get("status"), "cancel_requested": True}

    def cancel_all_runs(self) -> dict[str, Any]:
        cancelled: list[str] = []
        for run_id in list(self._run_cancel_events.keys()):
            try:
                self.cancel_run(run_id)
                cancelled.append(run_id)
            except Exception:
                continue
        for row in self.db.query("SELECT id FROM runs WHERE status = 'waiting_input'"):
            try:
                self.cancel_run(row["id"])
                cancelled.append(row["id"])
            except Exception:
                continue
        return {"ok": True, "cancelled": sorted(set(cancelled))}

    def doctor_report(self) -> dict[str, Any]:
        checks: dict[str, dict[str, Any]] = {}
        engine_version = ""
        try:
            engine_version = str(self.bridge.version() or "")
        except Exception:
            engine_version = ""
        checks["neuroforge_engine"] = {
            "ok": bool(engine_version),
            "required": True,
            "detail": f"NeuroForge {engine_version} bundled" if engine_version else "NeuroForge engine unavailable",
        }
        data_dir = Path(self.settings.data_dir)
        data_ok = False
        try:
            data_dir.mkdir(parents=True, exist_ok=True)
            probe = data_dir / ".studio-doctor-probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            data_ok = True
        except Exception:
            data_ok = False
        checks["data_dir"] = {"ok": data_ok, "required": True, "detail": f"Data folder writable: {data_dir}" if data_ok else f"Data folder is not writable: {data_dir}"}
        temp_root = Path(tempfile.gettempdir())
        temp_ok = False
        try:
            temp_root.mkdir(parents=True, exist_ok=True)
            probe = temp_root / ".studio-doctor-probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            temp_ok = True
        except Exception:
            temp_ok = False
        checks["runtime_temp"] = {"ok": temp_ok, "required": True, "detail": f"Runtime temp writable: {temp_root}" if temp_ok else f"Runtime temp is not writable: {temp_root}"}
        opencode_provider = next((item for item in self.list_providers() if item.get("kind") == "opencode"), None)
        opencode_detail = "OpenCode CLI not configured"
        opencode_ok = False
        if opencode_provider:
            detection = cli_agents.detect(opencode_provider)
            opencode_ok = bool(detection.get("available"))
            opencode_detail = f"OpenCode {detection.get('version') or 'installed'} · {detection.get('executable') or 'not found'}"
        checks["opencode_cli"] = {"ok": opencode_ok, "required": False, "detail": opencode_detail}
        try:
            voice_status = self._voice.status() if self._voice is not None else {}
            stt = voice_status.get("stt") or {}
            tts = voice_status.get("tts") or {}
            checks["voice"] = {
                "ok": bool(stt.get("engine_installed") and tts.get("engine")),
                "required": False,
                "detail": f"STT {stt.get('engine') or 'unknown'} · TTS {tts.get('engine') or 'unknown'}",
            }
        except Exception:
            checks["voice"] = {"ok": False, "required": False, "detail": "Voice status unavailable"}
        ready_providers = [item.get("name") for item in self.list_providers() if item.get("status") == "available"]
        checks["providers"] = {"ok": bool(ready_providers), "required": False, "detail": f"Available: {', '.join(str(name) for name in ready_providers[:4])}" if ready_providers else "No provider is ready yet"}
        checks["active_runs"] = {"ok": True, "required": True, "detail": f"{len(self._run_cancel_events)} active run(s)"}
        overall = all(bool(item.get("ok")) for item in checks.values() if item.get("required", True))
        return {"ok": overall, "checks": checks, "checked_at": now()}

    def _find_resumable_run(self, room: dict[str, Any], current_message: dict[str, Any], project: dict[str, Any] | None = None) -> dict[str, Any] | None:
        rows = self.db.query("SELECT * FROM runs WHERE room_id = ? ORDER BY rowid DESC LIMIT 30", (room["id"],))
        for row in rows:
            if current_message.get("id") and row.get("trigger_message_id") == current_message.get("id"):
                continue
            meta = _loads(row.get("meta_json") or "{}", {})
            if meta.get("resumed_by_run_id"):
                continue
            if row.get("status") not in {"failed", "waiting_input", "interrupted", "cancelled"}:
                continue
            if not row.get("trigger_message_id"):
                continue
            trigger_row = self.db.query_one("SELECT id, content FROM messages WHERE id = ?", (row["trigger_message_id"],))
            if not trigger_row:
                continue
            if str(trigger_row.get("content") or "").lstrip().startswith("User approved and Studio executed"):
                continue
            return self.get_run(row["id"])
        return None

    def _resume_run_work(
        self,
        agent: dict[str, Any],
        room: dict[str, Any],
        project: dict[str, Any] | None,
        message: dict[str, Any],
        target_run: dict[str, Any],
        *,
        run_id: str | None = None,
        run_task_id: str | None = None,
        advisory: dict[str, Any] | None = None,
    ) -> AdapterReply:
        trigger = self._get_message(target_run["trigger_message_id"])
        language = reply_style.detect_language(str(trigger.get("content") or message.get("content") or ""))
        fa = language == "fa"
        meta = _loads(target_run.get("meta_json") or "{}", {})
        last_retry = meta.get("last_retry") if isinstance(meta.get("last_retry"), dict) else {}
        last_error = str(last_retry.get("error") or "")
        failed_titles = [str(task.get("title") or "") for task in (target_run.get("tasks") or []) if task.get("status") == "failed"]
        if fa:
            prompt = (
                "[ادامهٔ کار قبلی]\n"
                "کاربر می‌گوید «ادامه بده». این ادامهٔ یک درخواست قبلی است؛ از صفر شروع نکن.\n"
                f"درخواست اصلی کاربر: {trigger.get('content') or ''}\n"
                f"عنوان کار قبلی: {target_run.get('title') or ''}\n"
                "وضعیت اجرای قبلی: ناموفق یا متوقف‌شده"
                + (f" (علت فنی: {last_error[:200]})" if last_error else "")
                + "\n"
                + (f"بخش ناموفق: {'، '.join(failed_titles[:3])}\n" if failed_titles else "")
                + "از همان مرحله‌ای که ماند ادامه بده. اگر کار طولانی است، آن را به قدم‌های کوچک‌تر تقسیم کن، بین قدم‌ها نتیجهٔ کوتاه بده و از ابزارها استفاده کن. "
                "اول در یک خط بگو چه کاری را از کجا ادامه می‌دهی، بعد همان کار را انجام بده. اگر برای ادامه چیزی از کاربر لازم است، کوتاه و روشن بپرس."
            )
        else:
            prompt = (
                "[Continue the previous work]\n"
                "The user says “continue”. This continues an earlier request; do not start over.\n"
                f"Original user request: {trigger.get('content') or ''}\n"
                f"Earlier work title: {target_run.get('title') or ''}\n"
                "Earlier run status: failed or interrupted"
                + (f" (technical cause: {last_error[:200]})" if last_error else "")
                + "\n"
                + (f"Failed step(s): {', '.join(failed_titles[:3])}\n" if failed_titles else "")
                + "Continue from the step where it stopped. If the task is long, split it into smaller steps, share a short result between steps, and use your tools. "
                "First say in one line what you are continuing, then carry it out. If you need something from the user, ask briefly and clearly."
            )
        if run_id:
            self._merge_run_meta(target_run["id"], {"resumed_by_run_id": run_id, "resumed_at": now()})
            try:
                self.add_timeline(
                    project_id=room.get("project_id"),
                    room_id=room["id"],
                    agent_id=KAREN_ID,
                    type="run.resumed",
                    title=f"Continuing previous work: {str(target_run.get('title') or '')[:80]}",
                    detail=f"Previous run {target_run['id']} was {target_run.get('status')}; continuing in {run_id}",
                    payload={"run_id": run_id, "resumed_run_id": target_run["id"]},
                )
            except Exception:
                pass
        if run_task_id and self._run_task_exists(run_task_id):
            self._update_run_task(
                run_task_id,
                status="in_progress",
                progress=25,
                detail=("ادامهٔ «" + str(target_run.get("title") or "")[:120] + "»") if fa else ("Continuing: " + str(target_run.get("title") or "")[:120]),
            )
        reply = self._karen_model_reply(agent, room, project, trigger, run_id=run_id, run_task_id=run_task_id, advisory=advisory, prompt_override=prompt)
        reply.evidence["intent"] = "work.resume"
        reply.evidence["resume"] = {
            "kind": "run",
            "target_run_id": target_run["id"],
            "target_title": target_run.get("title") or "",
            "target_status": target_run.get("status") or "",
            "previous_error": (last_error or str(target_run.get("summary") or ""))[:300],
        }
        return reply

    def _continue_previous_work(
        self,
        agent: dict[str, Any],
        room: dict[str, Any],
        project: dict[str, Any] | None,
        message: dict[str, Any],
        *,
        run_id: str | None = None,
        run_task_id: str | None = None,
        advisory: dict[str, Any] | None = None,
    ) -> AdapterReply:
        language = reply_style.detect_language(message.get("content") or "")
        fa = language == "fa"
        project_obj = project
        if project_obj is None and room.get("project_id"):
            try:
                project_obj = self.get_project(room["project_id"])
            except Exception:
                project_obj = None
        infinity = None
        if project_obj:
            try:
                infinity = self.get_infinity(project_obj["id"])
            except Exception:
                infinity = None
        if infinity and infinity.get("status") in {"paused", "pausing"}:
            resumed = self.resume_infinity(project_obj["id"])
            project_name = str(project_obj.get("name") or "")
            text = (
                f"حتماً؛ یادگیری بی‌نهایت پروژهٔ «{project_name}» را از همون‌جا که متوقف شده بود ادامه می‌دهم "
                f"(چرخهٔ {resumed.get('iteration')}، {len(resumed.get('ideas') or [])} ایده)."
                if fa
                else f"Sure — I’m continuing Infinity Learning for {project_name} from cycle {resumed.get('iteration')} with {len(resumed.get('ideas') or [])} idea(s)."
            )
            if run_id:
                self._complete_remaining_plan_tasks(run_id, language)
            return AdapterReply(text=text, ok=True, action="super-agent", evidence={"karen": True, "intent": "work.resume", "resume": {"kind": "infinity", "target_id": infinity.get("id"), "target_title": "Infinity Learning", "status": resumed.get("status")}, "actions": [{"action": "infinity.resume", "ok": True}]})
        target = self._find_resumable_run(room, message, project_obj)
        if target is not None:
            if target.get("status") == "waiting_input":
                waiting = self.list_interactions(room_id=room["id"], status="waiting", limit=5)
                prompt_text = str((waiting[0].get("prompt") if waiting else "") or "").strip()
                title = str(target.get("title") or "")
                text = (
                    f"یک کار از قبل منتظر جواب یا اجازهٔ توست: «{prompt_text[:220] or title}». همون کارت بالای گفتگو را جواب بده تا ادامه بدهم."
                    if fa
                    else f"One earlier step is still waiting for your answer or permission: “{prompt_text[:220] or title}”. Answer that card above and I’ll continue right away."
                )
                if run_id:
                    self._complete_remaining_plan_tasks(run_id, language)
                return AdapterReply(text=text, ok=True, action="super-agent", evidence={"karen": True, "intent": "work.resume", "resume": {"kind": "waiting", "target_run_id": target["id"], "target_title": target.get("title") or ""}})
            return self._resume_run_work(agent, room, project_obj, message, target, run_id=run_id, run_task_id=run_task_id, advisory=advisory)
        latest_completed = None
        for row in self.db.query("SELECT * FROM runs WHERE room_id = ? ORDER BY rowid DESC LIMIT 20", (room["id"],)):
            if run_id and row.get("id") == run_id:
                continue
            if row.get("status") != "completed" or not row.get("trigger_message_id"):
                continue
            trigger_row = self.db.query_one("SELECT content FROM messages WHERE id = ?", (row["trigger_message_id"],)) or {}
            trigger_text = str(trigger_row.get("content") or "").strip()
            if progress_plan.RESUME_RE.search(trigger_text) or re.match(r"^(سلام|درود|سلام علیکم|hi|hello|hey|خوبی|چطوری|چه خبر)[!.\s؟?]*$", trigger_text, re.IGNORECASE):
                continue
            latest_completed = self.get_run(row["id"])
            break
        if latest_completed:
            trigger = self._get_message(latest_completed["trigger_message_id"])
            if fa:
                prompt = (
                    "[ادامهٔ کار]\n"
                    "کاربر می‌گوید «ادامه بده». آخرین کار ثبت‌شده در این گفتگو این بود:\n"
                    f"- عنوان: {latest_completed.get('title') or ''}\n"
                    f"- درخواست اصلی: {trigger.get('content') or ''}\n"
                    f"- خلاصهٔ نتیجه: {latest_completed.get('summary') or ''}\n"
                    "اگر در همان کار قدم بعدی طبیعی یا بخش ناتمامی هست، همان را ادامه بده و نتیجه را کوتاه و روشن بگو. "
                    "اگر همه‌چیز تمام شده یا ادامه دادنش نیاز به تصمیم کاربر دارد، در یک یا دو جملهٔ انسانی بپرس منظورش کدام بخش است. از صفر شروع نکن."
                )
            else:
                prompt = (
                    "[Continue the work]\n"
                    "The user says “continue”. The latest recorded work in this conversation was:\n"
                    f"- Title: {latest_completed.get('title') or ''}\n"
                    f"- Original request: {trigger.get('content') or ''}\n"
                    f"- Result summary: {latest_completed.get('summary') or ''}\n"
                    "If there is a natural next step or an unfinished part of that same work, continue it and keep the result clear and brief. "
                    "If it is already complete or needs the user's decision, ask in one or two natural sentences which part they want to continue. Do not start over."
                )
            if run_task_id and self._run_task_exists(run_task_id):
                self._update_run_task(
                    run_task_id,
                    detail=("ادامهٔ کار قبلی: " + str(latest_completed.get("title") or "")[:120]) if fa else ("Continuing the previous work: " + str(latest_completed.get("title") or "")[:120]),
                    status="in_progress",
                )
            reply = self._karen_model_reply(agent, room, project_obj, trigger, run_id=run_id, run_task_id=run_task_id, advisory=advisory, prompt_override=prompt)
            reply.evidence["intent"] = "work.resume"
            reply.evidence["resume"] = {"kind": "completed_context", "target_run_id": latest_completed["id"], "target_title": latest_completed.get("title") or "", "target_status": latest_completed.get("status") or "completed"}
            return reply
        text = (
            "الان کار نیمه‌تمام یا ناموفقی در این گفتگو نمی‌بینم که بتوانم ادامه‌اش بدهم. کارهای قبلی کامل شده‌اند؛ "
            "اگر منظورت بخش خاصی از همان‌هاست، کوتاه بگو کدام قسمت را جلوتر ببرم."
            if fa
            else "I don’t see an unfinished or failed piece of work in this conversation to continue. The earlier work is complete; tell me which part you want to take further."
        )
        if run_id:
            self._complete_remaining_plan_tasks(run_id, language)
        return AdapterReply(text=text, ok=True, action="super-agent", evidence={"karen": True, "intent": "work.resume", "resume": {"kind": "none"}, "actions": [{"action": "work.resume", "ok": True}]})

    def _run_task_exists(self, task_id: str | None) -> bool:
        if not task_id:
            return False
        return bool(self.db.query_one("SELECT id FROM run_tasks WHERE id = ?", (task_id,)))

    def _sync_run_tasks_from_todos(self, run_id: str, todos: list[dict[str, Any]]) -> None:
        existing = self.db.query("SELECT id FROM run_tasks WHERE run_id = ? ORDER BY order_index, rowid", (run_id,))
        for index, todo in enumerate(todos):
            fields = {
                "title": todo.get("title") or "کار",
                "detail": todo.get("detail") or "",
                "status": todo.get("status") or "todo",
                "progress": int(todo.get("progress") or 0),
                "result": "",
            }
            if index < len(existing):
                self._update_run_task(existing[index]["id"], **fields)
            else:
                self._add_run_task(run_id, fields["title"], detail=fields["detail"], status=fields["status"], progress=fields["progress"])
        for extra in existing[len(todos):]:
            self.db.execute("DELETE FROM run_tasks WHERE id = ?", (extra["id"],))
        self._recompute_run(run_id)
        self._emit_run(run_id)

    def _handle_cli_progress(self, run_id: str, task_id: str | None, event: dict[str, Any], state: dict[str, Any]) -> None:
        """Translate live OpenCode events into visible, human task progress."""
        if not run_id or not isinstance(event, dict) or not self.db.query_one("SELECT id FROM runs WHERE id = ?", (run_id,)):
            return
        language = str(state.get("language") or "fa")
        fa = language == "fa"
        event_type = str(event.get("type") or "")
        part = event.get("part") if isinstance(event.get("part"), dict) else {}
        if event_type == "step_start":
            if self._run_task_exists(task_id):
                self._update_run_task(task_id, status="in_progress", detail="در حال فکر کردن و انتخاب قدم بعدی…" if fa else "Thinking about the next step…")
            return
        if event_type == "text":
            if self._run_task_exists(task_id):
                self._update_run_task(task_id, status="in_progress", detail="در حال نوشتن پاسخ نهایی…" if fa else "Writing the final answer…")
            return
        if event_type != "tool_use":
            return
        tool = str(part.get("tool") or event.get("tool") or "tool")
        tool_state = part.get("state") if isinstance(part.get("state"), dict) else {}
        input_data = tool_state.get("input") if isinstance(tool_state.get("input"), dict) else {}
        status = str(tool_state.get("status") or "")
        if tool.lower() in {"todowrite", "todo_write", "update_plan", "updateplan"} and isinstance(input_data.get("todos"), list):
            todos = progress_plan.normalize_todo_list(input_data.get("todos"))
            if todos:
                self._sync_run_tasks_from_todos(run_id, todos)
                state["todos_synced"] = True
            return
        info = progress_plan.describe_tool_event(tool, input_data, status, language)
        activities = state.setdefault("activities", {})
        call_key = str(part.get("callID") or event.get("timestamp") or f"{tool}:{info.get('title')}")
        activity_id = activities.get(call_key)
        task_status = info.get("status") or "done"
        progress = 100 if task_status == "done" else (30 if task_status == "in_progress" else 95)
        result_text = str(tool_state.get("error") or "")[:300] if task_status == "failed" else ""
        if activity_id and self._run_task_exists(activity_id):
            self._update_run_task(activity_id, title=info["title"], detail=info.get("detail") or "", status=task_status, progress=progress, result=result_text)
        else:
            created = self._add_run_task(run_id, info["title"], detail=info.get("detail") or "", status=task_status, progress=progress)
            activity_id = created.get("id")
            if activity_id and result_text:
                self._update_run_task(activity_id, result=result_text)
            if activity_id:
                activities[call_key] = activity_id
        if self._run_task_exists(task_id):
            done_count = len(activities)
            if fa:
                detail = f"{'انجام شد' if task_status == 'done' else 'در حال انجام' if task_status == 'in_progress' else 'ناموفق'}: {info['title']}"
            else:
                detail = f"{'Done' if task_status == 'done' else 'Working on' if task_status == 'in_progress' else 'Failed'}: {info['title']}"
            self._update_run_task(task_id, status="in_progress", progress=min(90, 25 + done_count * 10), detail=detail[:500])

    # -------------------------------------------------- Karen filesystem tools
    def _karen_workspace_root(self) -> Path:
        configured = str(self.get_setting("workspace_root", "") or "").strip()
        root = Path(configured).expanduser() if configured else Path.home() / "NeuroForgeProjects"
        root.mkdir(parents=True, exist_ok=True)
        return root.resolve()

    def _resolve_karen_project(self, project_id: str | None, room: dict[str, Any] | None) -> dict[str, Any]:
        if project_id:
            return self.get_project(project_id)
        if room:
            return self.get_project(room["project_id"])
        projects = self.list_projects()
        if not projects:
            raise ValueError("هنوز پروژه‌ای باز نشده است؛ اول یک پروژه بساز یا باز کن.")
        return projects[0]

    def _karen_safe_path(self, project_id: str | None, raw_path: str, room: dict[str, Any] | None = None) -> tuple[dict[str, Any], Path, str]:
        project = self._resolve_karen_project(project_id, room)
        rel = str(raw_path or "").replace("\\", "/").strip()
        root = Path(project["path"]).resolve()
        if not rel:
            raise ValueError("مسیر فایل یا پوشه مشخص نیست.")
        candidate_rel = Path(rel)
        if candidate_rel.is_absolute():
            candidate = candidate_rel.resolve()
            if candidate != root and root not in candidate.parents:
                raise ValueError("برای نوشتن خارج از پروژه، اول پروژه را باز یا ایجاد کن؛ مسیر باید داخل پوشهٔ پروژه باشد.")
            return project, candidate, candidate.relative_to(root).as_posix()
        candidate = (root / candidate_rel).resolve()
        if candidate != root and root not in candidate.parents:
            raise ValueError("مسیر از پوشهٔ پروژه خارج می‌شود.")
        safe_rel = candidate.relative_to(root).as_posix() if candidate != root else "."
        return project, candidate, safe_rel

    def _list_project_files(self, project: dict[str, Any], subdir: str = "", limit: int = 200) -> list[dict[str, Any]]:
        root = Path(project["path"]).resolve()
        base = (root / subdir).resolve() if subdir else root
        if base != root and root not in base.parents:
            raise ValueError("Subdirectory escapes the project root.")
        entries: list[dict[str, Any]] = []
        if not base.is_dir():
            return entries
        for current, dirs, files in os.walk(base):
            dirs[:] = [name for name in dirs if name not in PROJECT_SKIP_DIRS]
            for name in files:
                if name.endswith((".pyc", ".pyo")):
                    continue
                full = Path(current) / name
                try:
                    stat = full.stat()
                except OSError:
                    continue
                entries.append({"path": full.relative_to(root).as_posix(), "size": stat.st_size, "dir": full.parent.relative_to(root).as_posix() if full.parent != root else "."})
                if len(entries) >= limit:
                    return sorted(entries, key=lambda item: item["path"])
        return sorted(entries, key=lambda item: item["path"])

    def _karen_status_overview(self, project_id: str | None = None) -> str:
        projects = [self.get_project(project_id)] if project_id else self.list_projects()
        if not projects:
            return "هنوز پروژه‌ای در Studio ثبت نشده است."
        lines: list[str] = []
        for project in projects:
            lines.append(f"**پروژهٔ {project['name']}** — `{project['path']}`")
            rooms = self.list_rooms(project["id"])
            project_agents: list[dict[str, Any]] = []
            for room in rooms:
                for agent in room.get("agents") or []:
                    if agent.get("internal"):
                        continue
                    if agent["id"] not in {item["id"] for item in project_agents}:
                        project_agents.append(agent)
            if not rooms:
                lines.append("- اتاقی ندارد.")
            for agent in project_agents:
                if agent["id"] == KAREN_ID or agent.get("internal"):
                    continue
                usage = self._agent_activity(agent["id"], project["id"])
                lines.append(f"- ایجنت **{agent['name']}** ({agent['role']} · {agent['engine']}): وضعیت `{agent['status']}`؛ {usage}")
            active_runs = self.list_runs(project_id=project["id"], limit=6)
            if active_runs:
                lines.append("- کارهای اخیر:")
                for run in active_runs:
                    task_bits = "، ".join(f"{task['title']} ({task['progress']}% {task['status']})" for task in run["tasks"][:4])
                    lines.append(f"  - «{run['title'][:60]}»: `{run['status']}`، پیشرفت کل **{run['progress']}%**" + (f" — {task_bits}" if task_bits else ""))
                    if run.get("meta", {}).get("last_retry"):
                        retry = run["meta"]["last_retry"]
                        lines.append(f"    - تلاش مجدد {retry.get('attempt')}/{self.retry_policy.max_retries}: {retry.get('error', '')[:120]}")
            waiting = [item for item in self.list_interactions(room_id=None, status="waiting", limit=20) if item.get("run_id") and any(run["id"] == item["run_id"] for run in self.list_runs(project_id=project["id"], limit=30))]
            if waiting:
                lines.append("- در انتظار پاسخ شما: " + "، ".join(f"«{item['title']}»" for item in waiting[:3]))
            recent_peer = self.db.query("SELECT m.sender_name, m.recipient_id, m.kind, substr(m.content,1,140) AS content, m.created_at FROM messages m JOIN projects_rooms r ON r.id = m.room_id WHERE r.project_id = ? AND m.kind IN ('peer_message','handoff') ORDER BY m.rowid DESC LIMIT 3", (project["id"],))
            if recent_peer:
                lines.append("- آخرین گفت‌وگوهای بین ایجنت‌ها:")
                for item in recent_peer:
                    target = self.db.query_one("SELECT name FROM agents WHERE id = ?", (item["recipient_id"],))
                    lines.append(f"  - {item['sender_name']} → {(target or {}).get('name') or 'all'}: {item['content']}")
            failed = [run for run in active_runs if run["status"] == "failed"]
            if failed:
                lines.append("- پیشنهاد: بعضی کارها ناموفق‌اند؛ جزئیات خطا در تب Tasks است. اگر بخواهی همان کار را با مدل/ابزار دیگری دوباره اجرا می‌کنم.")
        return "\n".join(lines)

    def _agent_activity(self, agent_id: str, project_id: str | None = None) -> str:
        params: list[Any] = [agent_id]
        clause = ""
        if project_id:
            clause = " AND r.project_id = ?"
            params.append(project_id)
        last = self.db.query_one(f"SELECT m.content, m.kind, m.created_at FROM messages m JOIN projects_rooms r ON r.id = m.room_id WHERE m.sender_id = ? {clause} ORDER BY m.rowid DESC LIMIT 1", params)
        if not last:
            return "هنوز پیامی نساخته است."
        snippet = re.sub(r"\s+", " ", str(last["content"] or ""))[:110]
        return f"آخرین کار: «{snippet}» ({last['kind']})."

    def _karen_chats_summary(self, project_id: str | None = None) -> str:
        projects = [self.get_project(project_id)] if project_id else self.list_projects()
        if not projects:
            return "هنوز چتی وجود ندارد."
        lines: list[str] = []
        for project in projects:
            lines.append(f"**{project['name']}**")
            for room in self.list_rooms(project["id"]):
                messages = self.list_messages(room["id"], limit=5)
                lines.append(f"- اتاق «{room['name']}» ({len(messages)} پیام اخیر):")
                for item in messages[-3:]:
                    snippet = re.sub(r"\s+", " ", str(item["content"] or ""))[:150]
                    lines.append(f"  - {item['sender_name']} [{item['kind']}]: {snippet}")
        return "\n".join(lines)

    def _execute_karen_action(self, action: dict[str, Any], *, room: dict[str, Any], project: dict[str, Any] | None, run_id: str | None, task_id: str | None, advisory: dict[str, Any] | None, original_message: str = "") -> dict[str, Any]:
        name = action.get("action") or ""
        args = action.get("args") or {}
        if name == "clarify":
            question = str(args.get("question") or "برای ادامه به اطلاعات بیشتری نیاز دارم.")
            interaction = self._create_interaction(run_id=run_id, room_id=room["id"], agent_id=KAREN_ID, kind="question", title="Karen needs a detail", prompt=question, action={"type": "clarify_resume", "original": original_message})
            return {"ok": True, "waiting": True, "text": "برای ادامه یک سؤال دارم: " + question, "interaction": interaction}
        if name == "need_login":
            reason = str(args.get("reason") or "برای این کار باید حساب سرویس را وصل کنی.")
            interaction = self._create_interaction(run_id=run_id, room_id=room["id"], agent_id=KAREN_ID, kind="login", title=str(args.get("title") or "Login required"), prompt=reason, url="", action={"page": "integrations", "service": args.get("service") or ""})
            return {"ok": True, "waiting": True, "text": "برای انجام این کار به اتصال حساب نیاز دارم. از کارت بالا صفحهٔ Integrations را باز کن، وصل شو و Done را بزن.", "interaction": interaction}
        if name == "project.create":
            project_name = str(args.get("name") or "").strip()
            if not project_name:
                interaction = self._create_interaction(run_id=run_id, room_id=room["id"], agent_id=KAREN_ID, kind="question", title="Project name?", prompt="اسم پروژهٔ جدید را چه بگذارم؟", action={"type": "clarify_resume", "original": original_message})
                return {"ok": True, "waiting": True, "text": "اسم پروژهٔ جدید را بگو تا بسازمش.", "interaction": interaction}
            raw_path = str(args.get("path") or "").strip()
            if raw_path:
                target = Path(raw_path).expanduser().resolve()
                target.mkdir(parents=True, exist_ok=True)
            else:
                slug = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "-", project_name).strip(" .-") or f"project-{uuid.uuid4().hex[:6]}"
                target = (self._karen_workspace_root() / slug).resolve()
                target.mkdir(parents=True, exist_ok=True)
            created = self.create_project({"name": project_name, "path": str(target), "description": "Created by Karen", "category": "General"})
            existing_rooms = self.list_rooms(created["id"])
            if not existing_rooms:
                self.create_room(created["id"], {"name": "startup", "kind": "team", "category": "General", "description": "Auto-created by Karen", "agent_ids": ["agt_core", "agt_reviewer", "agt_scout"]})
            self._audit(provider_id=None, provider_name="Karen", metadata={"kind": "karen.project.create", "project_id": created["id"], "path": str(target)})
            return {"ok": True, "text": f"پروژهٔ **{created['name']}** ساخته شد در `{target}` و اتاق `startup` با تیم NeuroForge برایش باز شد.", "project_id": created["id"]}
        if name == "folder.create":
            resolved_project, target, rel = self._karen_safe_path(args.get("project_id"), args.get("path") or "", room)
            target.mkdir(parents=True, exist_ok=True)
            self._audit(provider_id=None, provider_name="Karen", metadata={"kind": "karen.folder.create", "project_id": resolved_project["id"], "path": rel})
            self.add_timeline(project_id=resolved_project["id"], room_id=room["id"], agent_id=KAREN_ID, type="karen.folder.created", title=f"Folder created: {rel}", detail="Created by Karen")
            return {"ok": True, "text": f"پوشهٔ `{rel}` در پروژهٔ {resolved_project['name']} ساخته شد."}
        if name == "file.write":
            resolved_project, target, rel = self._karen_safe_path(args.get("project_id"), args.get("path") or "", room)
            if target == Path(resolved_project["path"]).resolve():
                raise ValueError("مسیر فایل مشخص نیست.")
            content = str(args.get("content") or "")
            target.parent.mkdir(parents=True, exist_ok=True)
            existed = target.exists()
            if existed and target.is_file():
                try:
                    self.create_snapshot(resolved_project["id"], [rel], note="Safety snapshot before Karen write")
                except Exception:
                    pass
            target.write_text(content, encoding="utf-8")
            self._audit(provider_id=None, provider_name="Karen", metadata={"kind": "karen.file.write", "project_id": resolved_project["id"], "path": rel, "bytes": len(content.encode("utf-8"))})
            self.add_timeline(project_id=resolved_project["id"], room_id=room["id"], agent_id=KAREN_ID, type="karen.file.written", title=f"File {'updated' if existed else 'created'}: {rel}", detail=f"{len(content.encode('utf-8'))} bytes")
            mime = mimetypes.guess_type(str(target))[0] or "text/plain"
            return {"ok": True, "text": f"فایل `{rel}` {'به‌روزرسانی' if existed else 'ساخته'} شد ({len(content.encode('utf-8'))} بایت).", "attachments": [{"name": target.name, "path": str(target), "mime": mime}]}
        if name == "file.read":
            resolved_project, target, rel = self._karen_safe_path(args.get("project_id"), args.get("path") or "", room)
            if not target.is_file():
                return {"ok": False, "text": f"فایل `{rel}` پیدا نشد."}
            raw = target.read_bytes()[:120_000]
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                text = raw.decode("utf-8", "replace")
            truncated = target.stat().st_size > len(raw)
            preview = text[:6000] + ("\n… (فایل طولانی است؛ ادامه‌اش نمایش داده نشد)" if len(text) > 6000 or truncated else "")
            return {"ok": True, "text": f"محتویات `{rel}`:\n```\n{preview}\n```"}
        if name == "file.list":
            resolved_project = self._resolve_karen_project(args.get("project_id"), room)
            entries = self._list_project_files(resolved_project, limit=160)
            listing = "\n".join(f"- `{entry['path']}` ({entry['size']} bytes)" for entry in entries) or "(فایلی در این پروژه نیست)"
            return {"ok": True, "text": f"فایل‌های پروژهٔ **{resolved_project['name']}** ({len(entries)} مورد):\n{listing}"}
        if name == "agent.create":
            agent_name = str(args.get("name") or "").strip()
            if not agent_name:
                interaction = self._create_interaction(run_id=run_id, room_id=room["id"], agent_id=KAREN_ID, kind="question", title="Agent name and role?", prompt="اسم ایجنت جدید و نقشش را بگو (مثلاً: Tester برای تست).", action={"type": "clarify_resume", "original": original_message})
                return {"ok": True, "waiting": True, "text": "اسم ایجنت جدید را بگو تا بسازمش.", "interaction": interaction}
            provider = None
            model = str(args.get("model") or "").strip()
            brain_provider, brain_model, brain_reason = self._karen_brain(self._get_agent(KAREN_ID))
            if brain_provider and not brain_reason and not model:
                provider, model = brain_provider, brain_model
            elif model:
                brain_provider, brain_model, brain_reason = self._karen_brain(self._get_agent(KAREN_ID))
                if brain_provider and not brain_reason:
                    provider = brain_provider
            if provider:
                created = self.create_agent({"name": agent_name, "provider_id": provider["id"], "engine": provider["kind"], "model": model, "role": args.get("role") or "Engineer", "subagent_visibility": "unavailable", "config": {"created_by": "karen", "instruction": str(args.get("instruction") or "")}})
                brain_note = f"با مدل `{model}` از {provider['name']}"
            else:
                created = self.create_agent({"name": agent_name, "provider_id": "prov-neuroforge", "engine": "neuroforge", "model": f"neuroforge-{self.bridge.version()}", "role": args.get("role") or "Engineer", "subagent_visibility": "unavailable", "config": {"created_by": "karen"}})
                brain_note = "با موتور داخلی NeuroForge"
            return {"ok": True, "text": f"ایجنت **{created['name']}** ({created['role']}) {brain_note} ساخته شد. همهٔ ایجنت‌ها به‌صورت خودکار از NeuroForge استفاده می‌کنند.", "agent_id": created["id"]}
        if name == "provider.connect":
            kind = str(args.get("kind") or "openai-compatible")
            provider_name = str(args.get("name") or kind)
            base_url = str(args.get("base_url") or "")
            if kind == "openai-compatible" and not base_url:
                # A missing base URL means the service needs a URL or a key from the user.
                interaction = self._create_interaction(run_id=run_id, room_id=room["id"], agent_id=KAREN_ID, kind="login", title=f"Connect {provider_name}", prompt="آدرس سرویس و کلید API را در AI Hub وارد کن یا از دکمهٔ زیر بازش کن و بعد Done را بزن.", action={"page": "aihub", "preset": provider_name})
                return {"ok": True, "waiting": True, "text": f"برای وصل‌کردن {provider_name} به آدرس سرویس و کلید نیاز دارم؛ از کارت بالا AI Hub را باز کن و Done را بزن.", "interaction": interaction}
            result = self.connect_provider_auto({"name": provider_name, "kind": kind, "base_url": base_url, "model": args.get("model") or "", "config": {}}, use_for_self=bool(args.get("use_for_self")))
            tested = result["result"]
            refreshed = result["provider"]
            model_count = len(refreshed.get("models") or [])
            status_text = "وصل شد" if tested.get("ok") else f"وصل نشد ({tested.get('error') or tested.get('detail') or 'unknown error'})"
            text = f"پروایدر **{refreshed['name']}** {status_text}."
            if model_count:
                text += f" {model_count} مدل شناسایی شد."
            if result["karen_bound"]:
                text += f" از این به بعد با مدل `{(refreshed.get('config') or {}).get('default_model') or ''}` از همین پروایدر حرف می‌زنم."
            return {"ok": bool(tested.get("ok")), "text": text}
        if name == "brain.status":
            provider, model, reason = self._karen_brain(self._get_agent(KAREN_ID))
            if provider and not reason:
                return {"ok": True, "text": f"مغز من الان **{provider['name']}** با مدل `{model}` است (وضعیت: {provider['status']})."}
            return {"ok": True, "text": f"الان به مدل فعالی وصل نیستم ({reason or 'پروایدری انتخاب نشده'}). از AI Hub یک مدل وصل کن یا بگو «خودت رو به OpenCode وصل کن»."}
        if name == "provider.list":
            providers = [p for p in self.list_providers() if p["kind"] != "neuroforge"]
            lines = [f"- **{p['name']}** ({p['kind']}): `{p['status']}`، {len(p.get('models') or [])} مدل" + ("، کلید در Vault" if p.get("has_key") else "") for p in providers]
            return {"ok": True, "text": "پروایدرهای متصل:\n" + "\n".join(lines)}
        if name == "room.create":
            room_name = str(args.get("name") or "").strip()
            if not room_name:
                interaction = self._create_interaction(run_id=run_id, room_id=room["id"], agent_id=KAREN_ID, kind="question", title="Room name?", prompt="اسم اتاق جدید را چه بگذارم؟", action={"type": "clarify_resume", "original": original_message})
                return {"ok": True, "waiting": True, "text": "اسم اتاق جدید را بگو تا بسازمش.", "interaction": interaction}
            resolved_project = self._resolve_karen_project(args.get("project_id"), room)
            created = self.create_room(resolved_project["id"], {"name": room_name, "kind": "team", "category": "General", "agent_ids": ["agt_core", "agt_reviewer", "agt_scout"], "description": "Created by Karen"})
            return {"ok": True, "text": f"اتاق **{created['name']}** در پروژهٔ {resolved_project['name']} با تیم NeuroForge ساخته شد.", "room_id": created["id"]}
        if name == "message.send":
            target_type = args.get("target_type")
            target_id = str(args.get("target_id") or "")
            content = str(args.get("content") or "").strip()
            if not content:
                raise ValueError("متن پیام مشخص نیست.")
            if target_type == "agent":
                target_agent = self._get_agent(target_id)
                sent = self.agent_message(target_id, content, args.get("project_id") or None)
                return {"ok": True, "text": f"پیام به **{target_agent['name']}** در اتاق `{sent['room']['name']}` فرستاده شد و در حال پردازش است."}
            target_room = self.get_room(target_id)
            message = self.post_message(target_id, {"content": content})
            return {"ok": True, "text": f"پیام در اتاق **{target_room['name']}** ثبت شد و به اعضایش ارسال می‌شود.", "message_id": message["id"]}
        if name == "status.overview":
            return {"ok": True, "text": self._karen_status_overview(args.get("project_id") or None)}
        if name == "chats.summary":
            return {"ok": True, "text": self._karen_chats_summary(args.get("project_id") or None)}
        if name == "memory.add":
            resolved_project = self._resolve_karen_project(args.get("project_id"), room)
            entry = self.add_memory(resolved_project["id"], {"kind": args.get("kind") or "note", "title": args.get("title") or "Karen note", "content": args.get("content") or "", "tags": ["karen"]})
            return {"ok": True, "text": f"در حافظهٔ پروژهٔ {resolved_project['name']} ذخیره شد: «{entry['title']}»."}
        if name == "memory.list":
            resolved_project = self._resolve_karen_project(args.get("project_id"), room)
            entries = self.list_memory(resolved_project["id"])
            if not entries:
                return {"ok": True, "text": f"حافظهٔ پروژهٔ {resolved_project['name']} خالی است."}
            lines = [f"- [{item['kind']}] **{item['title']}**: {str(item['content'])[:160]}" for item in entries[:12]]
            return {"ok": True, "text": f"حافظهٔ پروژهٔ **{resolved_project['name']}** ({len(entries)} مورد):\n" + "\n".join(lines)}
        if name in {"media.image", "media.video"}:
            prompt = str(args.get("prompt") or "").strip()
            if not prompt:
                interaction = self._create_interaction(run_id=run_id, room_id=room["id"], agent_id=KAREN_ID, kind="question", title="What should I create?", prompt="موضوع تصویر یا ویدیو را بگو.", action={"type": "clarify_resume", "original": original_message})
                return {"ok": True, "waiting": True, "text": "چه تصویر یا ویدیویی بسازم؟ موضوعش را بگو.", "interaction": interaction}
            resolved_project = None
            try:
                resolved_project = self._resolve_karen_project(args.get("project_id"), room)
            except ValueError:
                resolved_project = None
            try:
                result = self.generate_media("image" if name == "media.image" else "video", prompt, project=resolved_project)
            except Exception as exc:
                return {"ok": False, "text": f"ساخت رسانه ممکن نشد: {type(exc).__name__}: {exc}"}
            if not result.get("ok"):
                return {"ok": False, "text": f"ساخت رسانه ناموفق بود: {result.get('error') or 'unknown error'}"}
            path_obj = Path(result["path"])
            mime = "image/png" if path_obj.suffix.lower() == ".png" else "video/mp4" if path_obj.suffix.lower() == ".mp4" else "image/gif"
            kind_label = "تصویر" if name == "media.image" else "ویدیو"
            engine_note = "با مدل تصویرساز متصل" if str(result.get("engine", "")).startswith("external:") else "با موتور محلی رویه‌ای Studio (بدون نیاز به مدل تصویرساز)"
            extra = f" {result.get('note')}" if result.get("note") else ""
            return {"ok": True, "text": f"{kind_label} ساخته شد ({engine_note}) و در `{path_obj.name}` ذخیره شد.{extra}", "attachments": [{"path": str(path_obj), "name": path_obj.name, "mime": mime}], "media": result}
        if name == "references.list":
            entries = self.list_references(project_id=args.get("project_id") or None)
            if not entries:
                return {"ok": True, "text": "هنوز مرجع یا کتابی برای یادگیری ثبت نشده است. از صفحهٔ Reference Learning یا با فرستادن فایل در چت و گفتن «این را یاد بگیر» می‌توانی کتاب یا سند اضافه کنی."}
            lines = [f"- **{item['title']}** ({item['status']}, {item['chunks_count']} بخش) — برای {item['agent_name']}" for item in entries[:15]]
            return {"ok": True, "text": f"مرجع‌های یادگیری ({len(entries)} مورد):\n" + "\n".join(lines)}
        if name == "infinity.start":
            resolved_project = self._resolve_karen_project(args.get("project_id"), room)
            run = self.start_infinity(resolved_project["id"], {"use_model": bool(args.get("use_model", True))})
            active = run.get("status") in {"running", "stopping"}
            if active and int(run.get("iteration") or 0) > 0:
                return {"ok": True, "text": f"یادگیری بی‌نهایت پروژهٔ **{resolved_project['name']}** از قبل در حال اجراست (چرخهٔ {run.get('iteration')}، {len(run.get('ideas') or [])} ایده)."}
            return {"ok": True, "text": f"یادگیری بی‌نهایت برای پروژهٔ **{resolved_project['name']}** شروع شد و تا وقتی بگویی «توقف» ادامه دارد. هر چرخه پروژه را با NeuroForge بررسی می‌کند، ایده‌های تازه می‌سازد و در پایان ایده‌ها را در فایل `INFINITY_LEARNING_IDEAS.md` و حافظهٔ پروژه می‌نویسد."}
        if name == "infinity.stop":
            try:
                resolved_project = self._resolve_karen_project(args.get("project_id"), room)
            except ValueError:
                resolved_project = None
            run = self.stop_infinity(project_id=resolved_project["id"] if resolved_project else None)
            if not run:
                return {"ok": True, "text": "هیچ یادگیری بی‌نهایت فعالی پیدا نشد."}
            if run.get("status") in {"running", "stopping"}:
                return {"ok": True, "text": "درخواست توقف ثبت شد؛ به‌محض پایان کار جاری، ایده‌ها نوشته می‌شوند."}
            return {"ok": True, "text": f"یادگیری بی‌نهایت متوقف شد. {run.get('iteration')} چرخه و **{len(run.get('ideas') or [])} ایده** ثبت شد." + (f" فایل ایده‌ها: `{run.get('output_path')}`" if run.get("output_path") else "")}
        if name == "infinity.pause":
            try:
                resolved_project = self._resolve_karen_project(args.get("project_id"), room)
            except ValueError:
                resolved_project = None
            if not resolved_project:
                return {"ok": True, "text": "پروژه‌ای برای توقف موقت پیدا نشد."}
            run = self.pause_infinity(resolved_project["id"])
            if not run or run.get("status") not in {"paused", "pausing"}:
                return {"ok": True, "text": "یادگیری بی‌نهایت فعالی برای توقف موقت پیدا نشد."}
            return {"ok": True, "text": f"یادگیری بی‌نهایت پروژهٔ **{resolved_project['name']}** موقتاً متوقف شد (چرخهٔ {run.get('iteration')}، {len(run.get('ideas') or [])} ایده). همه‌چیز ذخیره شد؛ هر وقت بگویی «ادامه بده» از همین‌جا ادامه می‌دهد."}
        if name == "infinity.resume":
            try:
                resolved_project = self._resolve_karen_project(args.get("project_id"), room)
            except ValueError:
                resolved_project = None
            if not resolved_project:
                return {"ok": True, "text": "پروژه‌ای برای ادامه پیدا نشد."}
            previous = self.get_infinity(resolved_project["id"])
            if not previous:
                if not args.get("explicit"):
                    return {"ok": True, "text": "کار متوقف‌شده‌ای برای ادامه پیدا نکردم. اگر منظورت یادگیری بی‌نهایت است بگو «اینفینیتی لرنینگ را شروع کن»."}
                return self._execute_karen_action({"action": "infinity.start", "args": {"project_id": resolved_project["id"], "use_model": True}}, room=room, project=project, run_id=run_id, task_id=task_id, advisory=advisory, original_message=original_message)
            resumed = self.resume_infinity(resolved_project["id"])
            verb = "از همان‌جا ادامه داد" if previous.get("status") in {"paused", "pausing"} else "با ایده‌های قبلی ادامه می‌دهد"
            return {"ok": True, "text": f"یادگیری بی‌نهایت پروژهٔ **{resolved_project['name']}** {verb}: چرخهٔ {resumed.get('iteration')}، **{len(resumed.get('ideas') or [])} ایده**، وضعیت `{resumed.get('status')}`."}
        if name == "infinity.status":
            try:
                resolved_project = self._resolve_karen_project(args.get("project_id"), room)
            except ValueError:
                return {"ok": True, "text": "هنوز پروژه‌ای برای نمایش وضعیت یادگیری بی‌نهایت نیست."}
            run = self.get_infinity(resolved_project["id"])
            if not run:
                return {"ok": True, "text": f"یادگیری بی‌نهایت برای پروژهٔ **{resolved_project['name']}** هنوز شروع نشده است. بگو «اینفینیتی لرنینگ را شروع کن»."}
            ideas = run.get("ideas") or []
            lines = [f"یادگیری بی‌نهایت پروژهٔ **{resolved_project['name']}**: وضعیت `{run.get('status')}`، {run.get('iteration')} چرخه، **{len(ideas)} ایده**."]
            for index, idea in enumerate(list(reversed(ideas))[:5], start=1):
                lines.append(f"{index}. **{idea.get('title')}** — {str(idea.get('detail') or '')[:180]}")
            if run.get("output_path"):
                lines.append(f"فایل خروجی: `{run.get('output_path')}`")
            if run.get("last_error"):
                lines.append(f"آخرین خطای غیرمسدودکننده: {run.get('last_error')[:200]}")
            return {"ok": True, "text": "\n".join(lines)}
        if name in {"neuroforge.plan", "neuroforge.analyze", "neuroforge.security"}:
            resolved_project = self._resolve_karen_project(args.get("project_id"), room)
            path = resolved_project["path"]
            if name == "neuroforge.plan":
                result = self.bridge.plan(path, str(args.get("request") or "Inspect this project."))
                data = result.get("data") if isinstance(result.get("data"), dict) else None
                if not data:
                    return {"ok": False, "text": "NeuroForge plan ناموفق بود: " + str(result.get("stderr") or result.get("parse_error") or "no output")[:600]}
                return {"ok": True, "text": neuroforge_core._format_plan(data)}
            if name == "neuroforge.analyze":
                result = self.bridge.analyze(path)
                data = result.get("data") if isinstance(result.get("data"), dict) else None
                if not data:
                    return {"ok": False, "text": "NeuroForge analyze ناموفق بود: " + str(result.get("stderr") or result.get("parse_error") or "no output")[:600]}
                return {"ok": True, "text": neuroforge_core._format_analyze(data)}
            result = self.bridge.security(path)
            data = result.get("data") if isinstance(result.get("data"), dict) else None
            if not data:
                return {"ok": False, "text": "NeuroForge security ناموفق بود: " + str(result.get("stderr") or result.get("parse_error") or "no output")[:600]}
            return {"ok": True, "text": neuroforge_core._format_security(data)}
        if name == "system.run_command":
            command = str(args.get("command") or "").strip()
            if not command:
                raise ValueError("دستور ترمینال مشخص نیست.")
            interaction = self._create_interaction(run_id=run_id, room_id=room["id"], agent_id=KAREN_ID, kind="approval", title="Approve terminal command from Karen", prompt=command, action={"type": "system_command", "command": command, "cwd": (self._resolve_karen_project(args.get("project_id"), room)["path"] if (project or self.list_projects()) else str(self._karen_workspace_root()))})
            return {"ok": True, "waiting": True, "text": f"برای اجرای این دستور در سیستم نظرت را می‌خواهم:\n`{command}`\nاگر تأیید کنی اجرا می‌شود و خروجی‌اش را همین‌جا می‌گذارم.", "interaction": interaction}
        if name == "browser.open":
            url = str(args.get("url") or "")
            return {"ok": True, "text": f"مرورگر داخلی Studio این آدرس را باز کرد: {url}", "browser_url": url}
        if name == "integration.list":
            kind = str(args.get("kind") or "")
            items = [item for item in self.list_integrations() if (not kind or item["kind"] == kind)]
            if not items:
                return {"ok": True, "text": f"هنوز اتصالی برای {kind or 'سرویس‌ها'} ثبت نشده. از صفحهٔ Integrations می‌توانی توکن یا اطلاعات ورود را امن وصل کنی."}
            lines = [f"- **{item['name']}** ({item['kind']}): `{item['status']}`" for item in items]
            return {"ok": True, "text": "اتصال‌ها:\n" + "\n".join(lines)}
        if name == "integration.action":
            integration_id = str(args.get("integration_id") or "")
            if not integration_id:
                raise ValueError("Integration id is missing.")
            result = self.integration_action(integration_id, str(args.get("action") or "status"), args.get("params") or {})
            ok = bool(result.get("ok"))
            detail = result.get("detail") or result.get("error") or ("انجام شد" if ok else "ناموفق")
            return {"ok": ok, "text": f"نتیجهٔ اقدام `{args.get('action')}`: {detail}"}
        return {"ok": False, "text": f"این اقدام برای کارن تعریف نشده است: {name}"}

    # ====================================================== file attachments
    @staticmethod
    def _attachment_kind(mime: str, name: str) -> str:
        suffix = Path(name).suffix.lower()
        if mime.startswith("image/"):
            return "image"
        if mime.startswith("video/"):
            return "video"
        if mime.startswith("audio/"):
            return "audio"
        if mime == "application/pdf" or suffix == ".pdf":
            return "pdf"
        return "file"

    def _attachment_from_row(self, row: dict[str, Any]) -> dict[str, Any]:
        item = dict(row)
        path = Path(str(item.get("path") or ""))
        item["exists"] = path.is_file()
        item["url"] = f"/api/attachments/{item['id']}"
        item["download_url"] = f"/api/attachments/{item['id']}?download=1"
        item["kind"] = item.get("kind") or self._attachment_kind(str(item.get("mime") or ""), str(item.get("name") or ""))
        return item

    def list_attachments(self, message_id: str) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM attachments WHERE message_id = ? ORDER BY created_at ASC", (message_id,))
        return [self._attachment_from_row(row) for row in rows]

    def get_attachment(self, attachment_id: str) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM attachments WHERE id = ?", (attachment_id,))
        if not row:
            raise KeyError(f"Attachment not found: {attachment_id}")
        return self._attachment_from_row(row)

    def save_upload(self, room_id: str, filename: str, mime: str, data: bytes) -> dict[str, Any]:
        room = self.get_room(room_id)
        max_mb = float(os.environ.get("STUDIO_MAX_ATTACHMENT_MB", "60"))
        if len(data) > int(max_mb * 1024 * 1024):
            raise ValueError(f"Attachment is larger than the {int(max_mb)} MB limit.")
        safe_name = Path(str(filename or "file")).name
        safe_name = re.sub(r"[\x00-\x1f\x7f]", "", safe_name).strip(" .") or "file"
        safe_name = safe_name[:180]
        mime = (mime or mimetypes.guess_type(safe_name)[0] or "application/octet-stream").split(";")[0].strip()
        attachment_id = _id("att")
        suffix = Path(safe_name).suffix[:18]
        target_dir = self.settings.data_dir / "attachments" / room_id
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"{attachment_id}{suffix}"
        target.write_bytes(data)
        ts = now()
        self.db.execute(
            "INSERT INTO attachments (id,room_id,project_id,message_id,name,mime,size,path,kind,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (attachment_id, room_id, room["project_id"], None, safe_name, mime, len(data), str(target), self._attachment_kind(mime, safe_name), ts),
        )
        return self.get_attachment(attachment_id)

    def link_attachment_to_message(self, attachment_id: str, message_id: str, room_id: str | None = None) -> dict[str, Any] | None:
        row = self.db.query_one("SELECT * FROM attachments WHERE id = ?", (attachment_id,))
        if not row:
            return None
        if row.get("message_id") and row["message_id"] != message_id:
            return None
        if room_id and row.get("room_id") and row["room_id"] != room_id:
            raise ValueError("Attachment belongs to another room.")
        self.db.execute("UPDATE attachments SET message_id = ?, room_id = COALESCE(room_id, ?) WHERE id = ?", (message_id, room_id, attachment_id))
        return self.get_attachment(attachment_id)

    def _register_artifact_attachments(self, message_id: str, room_id: str, project_id: str | None, specs: list[Any]) -> list[dict[str, Any]]:
        created: list[dict[str, Any]] = []
        for spec in specs[:8]:
            if not isinstance(spec, dict):
                continue
            raw_path = str(spec.get("path") or "").strip()
            if not raw_path:
                continue
            path = Path(raw_path).expanduser()
            try:
                path = path.resolve()
            except OSError:
                continue
            if not path.is_file():
                continue
            try:
                size = path.stat().st_size
            except OSError:
                continue
            if size > int(float(os.environ.get("STUDIO_MAX_ATTACHMENT_MB", "60")) * 1024 * 1024):
                continue
            mime = str(spec.get("mime") or mimetypes.guess_type(str(path))[0] or "application/octet-stream")
            name = str(spec.get("name") or path.name)[:180]
            attachment_id = _id("att")
            self.db.execute(
                "INSERT INTO attachments (id,room_id,project_id,message_id,name,mime,size,path,kind,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (attachment_id, room_id, project_id, message_id, name, mime, size, str(path), self._attachment_kind(mime, name), now()),
            )
            created.append(self.get_attachment(attachment_id))
        return created

    # ================================================ human-in-the-loop gates
    def _run_system_command(self, command: str, *, cwd: str | None = None, timeout: int = 120) -> dict[str, Any]:
        started = time.perf_counter()
        run_cwd = cwd if cwd and Path(cwd).is_dir() else None
        try:
            if os.name == "nt":
                prefix = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; $OutputEncoding=[Text.Encoding]::UTF8; "
                completed = subprocess.run(["powershell", "-NoProfile", "-Command", prefix + command], cwd=run_cwd, capture_output=True, timeout=timeout, env=os.environ.copy())
            else:
                completed = subprocess.run(["/bin/sh", "-lc", command], cwd=run_cwd, capture_output=True, timeout=timeout, env=os.environ.copy())
            stdout = completed.stdout.decode("utf-8", errors="replace")
            stderr = completed.stderr.decode("utf-8", errors="replace")
            return {"ok": completed.returncode == 0, "exit_code": completed.returncode, "stdout": stdout[:12000], "stderr": stderr[:6000], "duration_ms": int((time.perf_counter() - started) * 1000)}
        except subprocess.TimeoutExpired:
            return {"ok": False, "exit_code": -1, "stdout": "", "stderr": f"Command timed out after {timeout}s", "duration_ms": int((time.perf_counter() - started) * 1000)}
        except Exception as exc:
            return {"ok": False, "exit_code": -1, "stdout": "", "stderr": f"{type(exc).__name__}: {exc}", "duration_ms": int((time.perf_counter() - started) * 1000)}

    def _execute_approved_action(self, interaction: dict[str, Any], approved: bool) -> str:
        action = interaction.get("action") or {}
        if not approved:
            return f"User denied the request: {interaction.get('title') or interaction.get('kind')}"
        kind = str(action.get("type") or "")
        if kind == "system_command":
            command = str(action.get("command") or interaction.get("prompt") or "").strip()
            if not command:
                return "Approved, but the command was empty."
            result = self._run_system_command(command, cwd=action.get("cwd") or None)
            self._audit(provider_id=None, provider_name="system-terminal", metadata={"kind": "system_command", "ok": result["ok"], "exit_code": result["exit_code"], "command_preview": command[:160], "interaction_id": interaction["id"]})
            output = (result.get("stdout") or "").strip() or (result.get("stderr") or "").strip() or "(no output)"
            return f"User approved and Studio executed the command (exit {result['exit_code']}).\n```\n{output[:4000]}\n```"
        if kind == "write_file":
            path = Path(str(action.get("path") or ""))
            path.write_text(str(action.get("content") or ""), encoding="utf-8")
            self._audit(provider_id=None, provider_name="system-files", metadata={"kind": "approved_write_file", "path": str(path), "interaction_id": interaction["id"]})
            return f"User approved. File written: {path}"
        return "User completed the requested step."

    def respond_interaction(self, interaction_id: str, *, response: str = "", decision: str = "") -> dict[str, Any]:
        interaction = self._get_interaction(interaction_id)
        if interaction["status"] != "waiting":
            raise ValueError(f"Interaction is already {interaction['status']}.")
        kind = interaction["kind"]
        decision = (decision or "").strip().lower()
        response_text = (response or "").strip()
        if kind == "approval":
            approved = decision not in {"deny", "denied", "reject"} and not response_text.lower().startswith(("deny", "reject", "نه"))
            status = "approved" if approved else "denied"
            user_text = self._execute_approved_action(interaction, approved)
        elif kind == "login":
            if decision in {"deny", "cancel"}:
                status = "cancelled"
                user_text = "The user cancelled the login/connection step."
            else:
                status = "done"
                user_text = "User completed the login/connection step and clicked Done." + (f" Note: {response_text}" if response_text else "")
        else:
            if not response_text:
                raise ValueError("Please type an answer before sending.")
            status = "answered"
            user_text = response_text
            action = interaction.get("action") or {}
            if action.get("type") == "clarify_resume" and action.get("original"):
                user_text = f"{action['original']} — پاسخ من: {response_text}"
        ts = now()
        self.db.execute("UPDATE interactions SET status = ?, response = ?, resolved_at = ? WHERE id = ?", (status, response_text or status, ts, interaction_id))
        updated = self._get_interaction(interaction_id)
        where = self.db.query_one("SELECT project_id FROM projects_rooms WHERE id = ?", (interaction.get("room_id"),)) if interaction.get("room_id") else None
        self.add_timeline(project_id=(where or {}).get("project_id"), room_id=interaction.get("room_id"), agent_id=interaction.get("agent_id"), type="interaction.resolved", title=f"Interaction {status}", detail=user_text[:300], payload={"interaction_id": interaction_id, "status": status})
        self.emit("interaction.updated", {"interaction": updated})
        queued = None
        if interaction.get("run_id"):
            try:
                run = self.get_run(interaction["run_id"])
                if run["status"] == "waiting_input":
                    for task in run["tasks"]:
                        if task["status"] == "in_progress" and task["title"].startswith("Waiting for your input"):
                            self._update_run_task(task["id"], status="done", progress=100, result=user_text[:400], detail="User responded; continuing")
                    self._finish_run(interaction["run_id"], status="completed", summary=f"User responded: {user_text[:120]}")
            except Exception:
                pass
        if interaction.get("room_id") and kind != "approval" or (kind == "approval" and status == "approved"):
            try:
                queued = self._insert_message(
                    interaction["room_id"],
                    sender_type="user",
                    sender_id=None,
                    sender_name="You",
                    recipient_id=interaction.get("agent_id") or "all",
                    kind="message",
                    content=user_text,
                    artifact={"interaction_response": interaction_id, "interaction_kind": kind, "decision": status},
                    requires_response=True,
                )
                self.submit_dispatch(queued["id"])
            except Exception:
                queued = None
        return {"interaction": updated, "message": queued, "continuation_queued": bool(queued)}

    # ==================================================== integrations hub
    def _integration_from_row(self, row: dict[str, Any]) -> dict[str, Any]:
        item = dict(row)
        item["config"] = _loads(item.pop("config_json", "{}"), {})
        meta = integration_hub.KINDS.get(item["kind"], {})
        item["label"] = meta.get("label", item["kind"])
        item["description"] = meta.get("description", "")
        item["fields"] = meta.get("fields", [])
        item["actions"] = meta.get("actions", [])
        item["has_secret"] = {field["key"]: integration_hub.has_field(item, field["key"]) for field in meta.get("fields", []) if field.get("secret")}
        item["configured"] = all(integration_hub.has_field(item, field["key"]) for field in meta.get("fields", []) if field.get("required"))
        return item

    def list_integrations(self) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM integrations ORDER BY created_at DESC")
        return [self._integration_from_row(row) for row in rows]

    def integration_catalog(self) -> dict[str, Any]:
        return {"kinds": integration_hub.KINDS, "integrations": self.list_integrations()}

    def get_integration(self, integration_id: str) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM integrations WHERE id = ?", (integration_id,))
        if not row:
            raise KeyError(f"Integration not found: {integration_id}")
        return self._integration_from_row(row)

    def create_integration(self, data: dict[str, Any]) -> dict[str, Any]:
        kind = str(data.get("kind") or "").strip()
        if kind not in integration_hub.KINDS:
            raise ValueError(f"Unsupported integration kind: {kind}")
        meta = integration_hub.KINDS[kind]
        name = str(data.get("name") or meta["label"]).strip() or meta["label"]
        integration_id = _id("int")
        payload = data.get("config") if isinstance(data.get("config"), dict) else {k: v for k, v in data.items() if k not in {"name", "kind", "config"}}
        config: dict[str, Any] = {}
        for field in meta["fields"]:
            key = field["key"]
            value = payload.get(key)
            if value in (None, ""):
                continue
            if field.get("secret"):
                vault.set_secret(integration_hub.secret_target(integration_id, key), str(value))
            else:
                config[key] = str(value)
        ts = now()
        self.db.execute("INSERT INTO integrations (id,name,kind,config_json,status,created_at) VALUES (?,?,?,?,?,?)", (integration_id, name[:120], kind, _dumps(config), "unknown", ts))
        self.add_timeline(type="integration.created", title=f"Integration added: {name}", detail=kind, payload={"integration_id": integration_id, "kind": kind})
        self.emit("integrations.changed", {"integration_id": integration_id})
        return self.get_integration(integration_id)

    def update_integration(self, integration_id: str, data: dict[str, Any]) -> dict[str, Any]:
        existing = self.get_integration(integration_id)
        meta = integration_hub.KINDS[existing["kind"]]
        name = str(data.get("name") or existing["name"]).strip()
        payload = data.get("config") if isinstance(data.get("config"), dict) else data
        config = dict(existing.get("config") or {})
        for field in meta["fields"]:
            key = field["key"]
            if key not in payload:
                continue
            value = payload.get(key)
            if value in (None, ""):
                continue
            if field.get("secret"):
                vault.set_secret(integration_hub.secret_target(integration_id, key), str(value))
            else:
                config[key] = str(value)
        self.db.execute("UPDATE integrations SET name = ?, config_json = ?, status = 'unknown' WHERE id = ?", (name[:120], _dumps(config), integration_id))
        self.emit("integrations.changed", {"integration_id": integration_id})
        return self.get_integration(integration_id)

    def delete_integration(self, integration_id: str) -> dict[str, Any]:
        existing = self.get_integration(integration_id)
        for field in existing.get("fields") or []:
            if field.get("secret"):
                vault.delete_secret(integration_hub.secret_target(integration_id, field["key"]))
        self.db.execute("DELETE FROM integrations WHERE id = ?", (integration_id,))
        self.add_timeline(type="integration.deleted", title=f"Integration removed: {existing['name']}", detail=existing["kind"])
        self.emit("integrations.changed", {"integration_id": integration_id})
        return {"deleted": integration_id}

    def test_integration(self, integration_id: str) -> dict[str, Any]:
        existing = self.get_integration(integration_id)
        allowed = integration_hub.KINDS[existing["kind"]]["actions"]
        action = next((candidate for candidate in ("test", "get_me", "get_profile", "detect") if candidate in allowed), allowed[0])
        result = integration_hub.perform(existing, action, {})
        status = "available" if result.get("ok") else "unavailable"
        self.db.execute("UPDATE integrations SET status = ?, last_checked_at = ? WHERE id = ?", (status, now(), integration_id))
        self._audit(provider_id=None, provider_name=existing["name"], metadata={"kind": "integration_test", "integration_id": integration_id, "connector": existing["kind"], "action": action, "ok": result.get("ok")})
        self.add_timeline(type="integration.tested", title=f"Integration tested: {existing['name']}", detail=status, payload={"integration_id": integration_id, "ok": result.get("ok")})
        self.emit("integrations.changed", {"integration_id": integration_id})
        return {"integration": self.get_integration(integration_id), "result": result}

    def integration_action(self, integration_id: str, action: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        existing = self.get_integration(integration_id)
        result = integration_hub.perform(existing, action, params or {})
        self._audit(provider_id=None, provider_name=existing["name"], metadata={"kind": "integration_action", "integration_id": integration_id, "connector": existing["kind"], "action": action, "ok": result.get("ok"), "params_preview": json.dumps({key: str(value)[:80] for key, value in (params or {}).items() if "token" not in key and "password" not in key}, ensure_ascii=False)[:400]})
        self.add_timeline(type="integration.action", title=f"{existing['name']}: {action}", detail="ok" if result.get("ok") else str(result.get("error") or result.get("detail") or "failed")[:240], payload={"integration_id": integration_id, "action": action, "ok": result.get("ok")})
        return result

    # ========================================================= mobile remote
    def get_active_mobile_pairing(self) -> dict[str, Any] | None:
        row = self.db.query_one("SELECT * FROM mobile_pairings WHERE active = 1 ORDER BY created_at DESC LIMIT 1")
        return dict(row) if row else None

    def get_mobile_secret(self, pairing_id: str) -> str | None:
        return vault.get_secret(f"mobile-pair-{pairing_id}")

    def ensure_mobile_pairing(self) -> dict[str, Any]:
        existing = self.get_active_mobile_pairing()
        if existing and self.get_mobile_secret(existing["id"]):
            return existing
        material = remote_mod.new_pairing_material()
        broker = os.environ.get("STUDIO_MOBILE_BROKER") or remote_mod.DEFAULT_BROKER
        ts = now()
        self.db.execute("UPDATE mobile_pairings SET active = 0 WHERE active = 1")
        self.db.execute("INSERT INTO mobile_pairings (id,broker,topic,label,created_at,active) VALUES (?,?,?,?,?,1)", (material["pairing_id"], broker, material["topic"], "NeuroForge Studio", ts))
        vault.set_secret(f"mobile-pair-{material['pairing_id']}", material["secret"])
        pairing = self.get_active_mobile_pairing() or {"id": material["pairing_id"], "broker": broker, "topic": material["topic"], "label": "NeuroForge Studio", "created_at": ts}
        if self._remote is not None:
            try:
                self._remote.refresh_pairing()
            except Exception:
                pass
        self.emit("mobile.changed", {"pairing_id": pairing["id"]})
        return pairing

    def rotate_mobile_pairing(self) -> dict[str, Any]:
        previous = self.get_active_mobile_pairing()
        if previous:
            old_secret = f"mobile-pair-{previous['id']}"
            self.db.execute("UPDATE mobile_devices SET revoked = 1 WHERE pairing_id = ?", (previous["id"],))
            self.db.execute("UPDATE mobile_pairings SET active = 0, rotated_at = ? WHERE id = ?", (now(), previous["id"]))
            vault.delete_secret(old_secret)
        return self.mobile_pairing_info()

    def mobile_pairing_info(self) -> dict[str, Any]:
        pairing = self.ensure_mobile_pairing()
        secret = self.get_mobile_secret(pairing["id"]) or ""
        mobile_url = str(self.get_setting("mobile_public_url", "") or os.environ.get("STUDIO_MOBILE_URL", "") or DEFAULT_MOBILE_PWA_URL).strip()
        pair_url = remote_mod.build_pair_url(mobile_url, broker=pairing["broker"], topic=pairing["topic"], pairing_id=pairing["id"], secret=secret, label=pairing.get("label") or "NeuroForge Studio") if (mobile_url and secret) else ""
        qr_svg = ""
        if pair_url:
            try:
                import qrcode
                import qrcode.image.svg

                image = qrcode.make(pair_url, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2)
                qr_svg = image.to_string(encoding="unicode")
            except Exception:
                qr_svg = ""
        return {
            "pairing": {"id": pairing["id"], "broker": pairing["broker"], "topic": pairing["topic"], "label": pairing.get("label") or "NeuroForge Studio", "created_at": pairing.get("created_at")},
            "mobile_url": mobile_url,
            "pair_url": pair_url,
            "qr_svg": qr_svg,
            "setup_required": not bool(mobile_url),
            "relay": self._remote.status() if self._remote is not None else {},
            "devices": self.list_mobile_devices(),
            "note": "The QR contains a one-time-display pairing key. It is stored in the OS vault, never in SQLite, and all relay payloads are end-to-end encrypted with AES-256-GCM.",
        }

    def set_mobile_public_url(self, url: str) -> dict[str, Any]:
        cleaned = str(url or "").strip().rstrip("/")
        if cleaned and not cleaned.startswith(("https://", "http://")):
            raise ValueError("Mobile URL must start with https:// or http://")
        self.set_setting("mobile_public_url", cleaned)
        return self.mobile_pairing_info()

    def list_mobile_devices(self) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT d.*, p.topic, p.active AS pairing_active FROM mobile_devices d JOIN mobile_pairings p ON p.id = d.pairing_id ORDER BY d.paired_at DESC")
        return [dict(row) for row in rows]

    def remote_register_device(self, pairing_id: str, device_id: str, name: str, user_agent: str = "") -> dict[str, Any]:
        pairing = self.db.query_one("SELECT * FROM mobile_pairings WHERE id = ? AND active = 1", (pairing_id,))
        if not pairing:
            raise ValueError("This pairing is no longer active. Scan a fresh QR code.")
        clean_id = re.sub(r"[^A-Za-z0-9_.-]", "", device_id)[:80]
        if not clean_id:
            raise ValueError("device_id is required")
        existing = self.db.query_one("SELECT * FROM mobile_devices WHERE id = ?", (clean_id,))
        ts = now()
        if existing:
            if existing.get("revoked"):
                return dict(existing)
            self.db.execute("UPDATE mobile_devices SET last_seen_at = ?, name = ?, user_agent = ? WHERE id = ?", (ts, name[:80] or existing["name"], user_agent[:240], clean_id))
            return dict(self.db.query_one("SELECT * FROM mobile_devices WHERE id = ?", (clean_id,)) or {})
        self.db.execute("INSERT INTO mobile_devices (id,pairing_id,name,user_agent,paired_at,last_seen_at,revoked) VALUES (?,?,?,?,?,?,0)", (clean_id, pairing_id, name[:80] or "Phone", user_agent[:240], ts, ts))
        self._audit(provider_id=None, provider_name="mobile-companion", metadata={"kind": "mobile_device_paired", "device_id": clean_id, "pairing_id": pairing_id})
        self.add_timeline(type="mobile.paired", title=f"Mobile device paired: {name[:60] or 'Phone'}", detail="End-to-end encrypted relay", payload={"device_id": clean_id})
        self.emit("mobile.changed", {"device_id": clean_id})
        return dict(self.db.query_one("SELECT * FROM mobile_devices WHERE id = ?", (clean_id,)) or {})

    def remote_touch_device(self, pairing_id: str, device_id: str) -> None:
        self.db.execute("UPDATE mobile_devices SET last_seen_at = ? WHERE id = ? AND pairing_id = ? AND revoked = 0", (now(), device_id, pairing_id))

    def revoke_mobile_device(self, device_id: str) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM mobile_devices WHERE id = ?", (device_id,))
        if not row:
            raise KeyError(f"Mobile device not found: {device_id}")
        self.db.execute("UPDATE mobile_devices SET revoked = 1 WHERE id = ?", (device_id,))
        if self._remote is not None:
            try:
                self._remote._publish_encrypted({"type": "revoked", "device_id": device_id})
            except Exception:
                pass
        self.add_timeline(type="mobile.revoked", title=f"Mobile device revoked: {row['name']}", payload={"device_id": device_id})
        self.emit("mobile.changed", {"device_id": device_id})
        return {"revoked": device_id, "devices": self.list_mobile_devices()}

    def _ensure_default_project(self) -> dict[str, Any]:
        projects = self.list_projects()
        if projects:
            return projects[0]
        target = self._karen_workspace_root() / "Karen Home"
        target.mkdir(parents=True, exist_ok=True)
        project = self.create_project({"name": "Karen Home", "path": str(target), "description": "Default workspace created for mobile/Karen conversations.", "category": "General"})
        self.create_room(project["id"], {"name": "startup", "kind": "team", "category": "General", "agent_ids": [KAREN_ID]})
        return project

    def remote_snapshot(self, pairing_id: str) -> dict[str, Any]:
        projects = self.list_projects()
        agents = [agent for agent in self.list_agents() if not agent.get("parent_agent_id")]
        rooms_snapshot: list[dict[str, Any]] = []
        for project in projects:
            for room in self.list_rooms(project["id"]):
                messages = self.list_messages(room["id"], limit=16, include_internal=False)
                compact_messages = []
                for item in messages:
                    compact_messages.append({
                        "id": item["id"],
                        "sender_type": item["sender_type"],
                        "sender_id": item.get("sender_id"),
                        "sender_name": item["sender_name"],
                        "recipient_id": item["recipient_id"],
                        "kind": item["kind"],
                        "content": str(item.get("content") or "")[:2500],
                        "artifact": item.get("artifact"),
                        "attachments": item.get("attachments") or [],
                        "created_at": item["created_at"],
                    })
                rooms_snapshot.append({
                    "id": room["id"],
                    "project_id": project["id"],
                    "project_name": project["name"],
                    "name": room["name"],
                    "kind": room["kind"],
                    "category": room["category"],
                    "agent_ids": [agent["id"] for agent in room.get("agents") or [] if not agent.get("internal")],
                    "messages": compact_messages,
                    "message_count": room.get("message_count", 0),
                    "last_message_at": room.get("last_message_at"),
                })
        return {
            "generated_at": now(),
            "studio": {"version": __version__, "neuroforge_version": self.bridge.version(), "neuroforge_mandatory": True, "memory_mode": bool(self.get_setting("memory_mode", True))},
            "projects": [{"id": p["id"], "name": p["name"], "path": p["path"], "description": p.get("description") or ""} for p in projects],
            "agents": [
                {
                    "id": agent["id"],
                    "name": agent["name"],
                    "role": agent["role"],
                    "engine": agent["engine"],
                    "model": agent.get("model") or "",
                    "status": agent["status"],
                    "super_agent": bool(agent.get("super_agent")),
                    "brain_model": agent.get("brain_model") or "",
                    "brain_provider_name": agent.get("brain_provider_name") or "",
                }
                for agent in agents
            ],
            "rooms": rooms_snapshot,
            "runs": [self._compact_run(run) for run in self.list_runs(limit=6)],
            "interactions": [self._compact_interaction(item) for item in self.list_interactions(status="waiting", limit=10)],
            "voice": {"languages": ["fa", "en"], "tts_default": voice_mod.TTS_DEFAULT, "stt_ready": (self._voice.status().get("stt") or {}).get("ready_languages") if self._voice else []},
        }

    @staticmethod
    def _compact_run(run: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": run["id"],
            "room_id": run.get("room_id"),
            "project_id": run.get("project_id"),
            "title": run["title"],
            "status": run["status"],
            "progress": run["progress"],
            "summary": run.get("summary") or "",
            "tasks": [
                {"id": task["id"], "title": task["title"], "status": task["status"], "progress": task["progress"], "detail": task.get("detail") or "", "owner_agent_id": task.get("owner_agent_id")}
                for task in run.get("tasks") or []
            ],
            "created_at": run["created_at"],
            "updated_at": run.get("updated_at"),
            "finished_at": run.get("finished_at"),
        }

    @classmethod
    def _compact_interaction(cls, item: dict[str, Any]) -> dict[str, Any]:
        return {key: item.get(key) for key in ("id", "run_id", "room_id", "agent_id", "kind", "title", "prompt", "url", "status", "response", "created_at", "resolved_at")}

    def remote_command(self, pairing_id: str, device_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        self.remote_touch_device(pairing_id, device_id)
        action = str(payload.get("action") or "chat").strip().lower()
        if action == "chat":
            content = str(payload.get("content") or "").strip()
            if not content:
                raise ValueError("Message content is required.")
            agent_id = str(payload.get("agent_id") or KAREN_ID)
            self._get_agent(agent_id)
            project_id = str(payload.get("project_id") or "") or self._ensure_default_project()["id"]
            room_id = str(payload.get("room_id") or "")
            if room_id:
                message = self.post_message(room_id, {"content": content, "recipient_id": agent_id})
                return {"accepted": True, "action": "chat", "room_id": room_id, "message_id": message["id"], "agent_id": agent_id}
            sent = self.agent_message(agent_id, content, project_id)
            return {"accepted": True, "action": "chat", "room_id": sent["room"]["id"], "message_id": sent["message"]["id"], "agent_id": agent_id, "project_id": project_id}
        if action == "get_messages":
            room_id = str(payload.get("room_id") or "")
            if not room_id:
                raise ValueError("room_id is required.")
            return {"accepted": True, "action": action, "messages": self.list_messages(room_id, limit=60)}
        if action == "get_snapshot":
            return {"accepted": True, "action": action, "snapshot": self.remote_snapshot(pairing_id)}
        if action == "create_room":
            project_id = str(payload.get("project_id") or "") or self._ensure_default_project()["id"]
            room = self.create_room(project_id, {"name": str(payload.get("name") or "Mobile room"), "kind": "team", "category": "General", "agent_ids": payload.get("agent_ids") or [KAREN_ID]})
            return {"accepted": True, "action": action, "room": {"id": room["id"], "name": room["name"], "project_id": project_id}}
        if action == "respond_interaction":
            interaction_id = str(payload.get("interaction_id") or "")
            existing = self._get_interaction(interaction_id)
            if existing.get("status") != "waiting":
                # A phone may still show a card that was already answered on desktop.
                # Treat it as a stale UI state, not as a relay error.
                return {"accepted": False, "action": action, "interaction": self._compact_interaction(existing), "reason": f"already_{existing.get('status') or 'resolved'}"}
            try:
                result = self.respond_interaction(interaction_id, response=str(payload.get("response") or ""), decision=str(payload.get("decision") or ""))
            except ValueError as exc:
                current = self._get_interaction(interaction_id)
                return {"accepted": False, "action": action, "interaction": self._compact_interaction(current), "reason": str(exc)}
            return {"accepted": True, "action": action, "interaction": self._compact_interaction(result["interaction"]), "continuation_queued": result["continuation_queued"]}
        raise ValueError(f"Unsupported remote action: {action}")

    # ================================================== Infinity Learning loop
    INFINITY_FOCUS = [
        {"key": "testing", "label": "تست و اطمینان", "action": "برای مسیرهای اصلی، تست واحد و یک تست دود (smoke) اضافه کن و حالت‌های خطا و داده‌های مرزی را پوشش بده."},
        {"key": "security", "label": "امنیت و حریم خصوصی", "action": "اعتبارسنجی ورودی‌ها، مدیریت رازها، حداقل‌سازی مجوزها و حذف اطلاعات حساس از لاگ‌ها را بازبینی و تقویت کن."},
        {"key": "performance", "label": "کارایی و مصرف منابع", "action": "مسیرهای داغ را اندازه‌گیری کن، کارهای تکراری را کش کن و مصرف CPU/حافظه در حالت بی‌کاری را کاهش بده."},
        {"key": "architecture", "label": "معماری و نگهداشت‌پذیری", "action": "بزرگ‌ترین ماژول‌ها را به بخش‌های کوچک‌تر و قابل‌تست تقسیم کن و مرز مسئولیت‌ها را شفاف کن."},
        {"key": "ux", "label": "تجربهٔ کاربری", "action": "مسیرهای اصلی کاربر را ساده‌تر کن، وضعیت‌های خالی/خطا/بارگذاری را کامل کن و دسترسی‌پذیری را بهبود بده."},
        {"key": "docs", "label": "مستندسازی و راه‌اندازی", "action": "یک راهنمای شروع سریع، مثال‌های واقعی و توضیح محدودیت‌ها را کنار کد اضافه کن."},
        {"key": "automation", "label": "اتوماسیون و کیفیت", "action": "lint، تست‌های خودکار و بررسی‌های کیفیت را در یک فرمان جمع کن و خروجی‌ها را قابل‌ردیابی کن."},
        {"key": "data", "label": "داده و پایداری", "action": "مهاجرت‌های داده، پشتیبان‌گیری، بازیابی و یکپارچگی رکوردها را بررسی و تقویت کن."},
    ]

    def _infinity_from_row(self, row: dict[str, Any] | None) -> dict[str, Any] | None:
        if not row:
            return None
        item = dict(row)
        item["ideas"] = _loads(item.pop("ideas_json", "[]"), [])
        item["log"] = _loads(item.pop("log_json", "[]"), [])
        item["use_model"] = bool(item.get("use_model"))
        started = item.get("started_at")
        try:
            from datetime import datetime

            start_dt = datetime.fromisoformat(str(started))
            end_dt = datetime.fromisoformat(str(item.get("stopped_at") or now()))
            item["elapsed_seconds"] = max(0, int((end_dt - start_dt).total_seconds()))
        except Exception:
            item["elapsed_seconds"] = 0
        return item

    def get_infinity(self, project_id: str) -> dict[str, Any] | None:
        self.get_project(project_id)
        row = self.db.query_one(
            "SELECT * FROM infinity_runs WHERE project_id = ? ORDER BY CASE WHEN status IN ('running','stopping','pausing') THEN 0 ELSE 1 END, started_at DESC, rowid DESC LIMIT 1",
            (project_id,),
        )
        return self._infinity_from_row(row)

    def _write_infinity_markdown(self, project: dict[str, Any], row: dict[str, Any], ideas: list[dict[str, Any]], log: list[dict[str, Any]], iteration: int) -> str:
        root = Path(project["path"])
        if not root.is_dir():
            return ""
        output = root / "INFINITY_LEARNING_IDEAS.md"
        lines = [
            f"# Infinity Learning ideas — {project['name']}",
            "",
            f"- Started: {row.get('started_at')}",
            f"- Checkpoint / stop: {now()}",
            f"- Cycles completed: {iteration}",
            f"- Ideas collected: {len(ideas)}",
            f"- Status: {row.get('status') or 'running'}",
            f"- Engine: NeuroForge plan/analyze/security (real runs) + {'Karen model ideas when available' if row.get('use_model') else 'deterministic mode only'}",
            "",
            "## Ideas",
            "",
        ]
        if not ideas:
            lines.append("_No ideas have been collected yet._")
        for index, idea in enumerate(ideas, start=1):
            lines.append(f"### {index}. {idea.get('title', 'Idea')}")
            lines.append("")
            lines.append(f"- Cycle: {idea.get('iteration')} · Focus: {idea.get('focus_label') or idea.get('focus') or 'general'} · Kind: {idea.get('kind')}")
            if idea.get("evidence"):
                lines.append(f"- Evidence: {idea.get('evidence')}")
            lines.append("")
            lines.append(str(idea.get("detail") or ""))
            lines.append("")
        lines.append("## Cycle log")
        lines.append("")
        for entry in log[-40:]:
            lines.append(f"- Cycle {entry.get('iteration')}: +{entry.get('new_ideas', 0)} idea(s), model_used={entry.get('model_used')}, {entry.get('duration_ms', 0)} ms" + (f", error: {entry.get('error')}" if entry.get("error") else ""))
        lines.append("")
        try:
            output.write_text("\n".join(lines), encoding="utf-8")
            return str(output)
        except OSError:
            return ""

    def _checkpoint_infinity(self, run_id: str, project: dict[str, Any], ideas: list[dict[str, Any]], log: list[dict[str, Any]], iteration: int, *, status: str = "paused") -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM infinity_runs WHERE id = ?", (run_id,))
        if not row:
            raise KeyError(f"Infinity run not found: {run_id}")
        ts = now()
        output_path = self._write_infinity_markdown(project, {**row, "status": status}, ideas, log, iteration) or row.get("output_path") or ""
        self.db.execute("UPDATE infinity_runs SET status = ?, iteration = ?, ideas_json = ?, log_json = ?, output_path = ?, stopped_at = NULL, updated_at = ? WHERE id = ?", (status, iteration, _dumps(ideas), _dumps(log), output_path, ts, run_id))
        result = self._infinity_from_row(self.db.query_one("SELECT * FROM infinity_runs WHERE id = ?", (run_id,))) or {}
        if result.get("status") == "paused":
            self.add_timeline(project_id=project["id"], room_id=row.get("room_id"), agent_id=KAREN_ID, type="infinity.paused", title=f"Infinity Learning paused: {project['name']}", detail=f"cycle {iteration}, {len(ideas)} idea(s) kept; say continue to resume", payload={"infinity_id": run_id, "ideas": len(ideas), "iteration": iteration, "output_path": output_path})
        self.emit("infinity.updated", {"run": result})
        return result

    def _recover_infinity_runs(self) -> None:
        """Runs interrupted by an app close / crash become paused so they can resume later."""
        try:
            rows = self.db.query("SELECT * FROM infinity_runs WHERE status IN ('running','stopping','pausing')")
        except Exception:
            return
        for row in rows:
            if row["id"] in self._infinity_context:
                continue
            try:
                project = self.get_project(row["project_id"])
            except Exception:
                continue
            ideas = _loads(row.get("ideas_json"), [])
            log = _loads(row.get("log_json"), [])
            self._checkpoint_infinity(row["id"], project, ideas, log, int(row.get("iteration") or 0), status="paused")

    def start_infinity(self, project_id: str, options: dict[str, Any] | None = None) -> dict[str, Any]:
        options = options or {}
        project = self.get_project(project_id)
        if not Path(project["path"]).is_dir():
            raise ValueError(f"Project folder does not exist: {project['path']}")
        with self._infinity_lock:
            existing = self.db.query_one("SELECT * FROM infinity_runs WHERE project_id = ? AND status IN ('running','stopping') ORDER BY started_at DESC LIMIT 1", (project_id,))
            if existing:
                return self._infinity_from_row(existing) or {}
            room_row = self.db.query_one("SELECT id FROM projects_rooms WHERE project_id = ? AND name = 'Infinity Learning' ORDER BY created_at LIMIT 1", (project_id,))
            if room_row:
                room_id = room_row["id"]
            else:
                room = self.create_room(project_id, {"name": "Infinity Learning", "kind": "task", "category": "Research", "description": "Continuous Infinity Learning loop for this project. Karen reports ideas here and writes them to INFINITY_LEARNING_IDEAS.md on stop.", "agent_ids": [KAREN_ID], "auto_dispatch": False})
                room_id = room["id"]
            try:
                interval = float(options.get("interval_seconds") if options.get("interval_seconds") is not None else self.get_setting("infinity_interval", 45))
            except (TypeError, ValueError):
                interval = 45.0
            interval = max(0.02, min(interval, 3600.0))
            use_model = bool(options.get("use_model")) if "use_model" in options else bool(self.get_setting("infinity_use_model", True))
            seed = options.get("seed_run") or {}
            seed_ideas = seed.get("ideas") or []
            seed_log = (seed.get("log") or [])[-80:]
            seed_iteration = int(seed.get("iteration") or 0)
            run_id = _id("inf")
            ts = now()
            self.db.execute(
                "INSERT INTO infinity_runs (id,project_id,room_id,status,iteration,interval_seconds,use_model,ideas_json,log_json,output_path,last_error,started_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (run_id, project_id, room_id, "running", seed_iteration, interval, 1 if use_model else 0, _dumps(seed_ideas), _dumps(seed_log), "", "", ts, ts),
            )
            ev = threading.Event()
            self._infinity_context[run_id] = {"stop": ev, "mode": "stop"}
            thread = threading.Thread(target=self._infinity_loop, args=(run_id, ev), daemon=True, name=f"infinity-{project_id}")
            thread.start()
            row = self.db.query_one("SELECT * FROM infinity_runs WHERE id = ?", (run_id,))
            result = self._infinity_from_row(row) or {}
            self.add_timeline(project_id=project_id, room_id=room_id, agent_id=KAREN_ID, type="infinity.started", title=f"Infinity Learning started: {project['name']}", detail=f"interval={interval}s, use_model={use_model}", payload={"infinity_id": run_id})
            self.emit("infinity.updated", {"run": result})
            return result

    def _active_infinity_row(self, project_id: str) -> dict[str, Any] | None:
        return self.db.query_one("SELECT * FROM infinity_runs WHERE project_id = ? AND status IN ('running','stopping','pausing') ORDER BY started_at DESC LIMIT 1", (project_id,))

    def pause_infinity(self, project_id: str, *, wait_seconds: float = 8.0) -> dict[str, Any] | None:
        """Pause the loop but keep every idea/iteration so it can resume later (even after app restart)."""
        with self._infinity_lock:
            row = self._active_infinity_row(project_id)
            if not row:
                return self.get_infinity(project_id)
            run_id_value = row["id"]
            ctx = self._infinity_context.get(run_id_value)
            if not ctx:
                project = self.get_project(project_id)
                ideas = _loads(row.get("ideas_json"), [])
                log = _loads(row.get("log_json"), [])
                return self._checkpoint_infinity(run_id_value, project, ideas, log, int(row.get("iteration") or 0))
            ctx["mode"] = "pause"
            ctx["stop"].set()
            if row["status"] == "running":
                self.db.execute("UPDATE infinity_runs SET status = 'pausing', updated_at = ? WHERE id = ?", (now(), run_id_value))
                self.emit("infinity.updated", {"run": self._infinity_from_row(self.db.query_one("SELECT * FROM infinity_runs WHERE id = ?", (run_id_value,)))})
        deadline = time.time() + max(0.0, wait_seconds)
        while time.time() < deadline:
            latest = self.db.query_one("SELECT * FROM infinity_runs WHERE id = ?", (run_id_value,))
            if latest and latest["status"] not in {"running", "stopping", "pausing"}:
                return self._infinity_from_row(latest)
            time.sleep(0.08)
        return self._infinity_from_row(self.db.query_one("SELECT * FROM infinity_runs WHERE id = ?", (run_id_value,)))

    def resume_infinity(self, project_id: str, *, wait_seconds: float = 0.0) -> dict[str, Any]:
        """Resume a paused run, or start a new run that continues the collected ideas."""
        project = self.get_project(project_id)
        with self._infinity_lock:
            active = self._active_infinity_row(project_id)
            if active:
                return self._infinity_from_row(active) or {}
            latest_row = self.db.query_one("SELECT * FROM infinity_runs WHERE project_id = ? ORDER BY started_at DESC, rowid DESC LIMIT 1", (project_id,))
            latest = self._infinity_from_row(latest_row) if latest_row else None
            if latest and latest.get("status") == "paused":
                run_id_value = latest["id"]
                ts = now()
                self.db.execute("UPDATE infinity_runs SET status = 'running', stopped_at = NULL, updated_at = ? WHERE id = ?", (ts, run_id_value))
                ev = threading.Event()
                self._infinity_context[run_id_value] = {"stop": ev, "mode": "stop"}
                threading.Thread(target=self._infinity_loop, args=(run_id_value, ev), daemon=True, name=f"infinity-{project_id}").start()
                updated = self._infinity_from_row(self.db.query_one("SELECT * FROM infinity_runs WHERE id = ?", (run_id_value,))) or {}
                self.add_timeline(project_id=project_id, room_id=updated.get("room_id"), agent_id=KAREN_ID, type="infinity.resumed", title=f"Infinity Learning resumed: {project['name']}", detail=f"continuing from cycle {updated.get('iteration')} with {len(updated.get('ideas') or [])} idea(s)", payload={"infinity_id": run_id_value})
                self.emit("infinity.updated", {"run": updated})
                return updated
            if latest and latest.get("status") == "failed":
                return self.start_infinity(project_id, {"interval_seconds": latest.get("interval_seconds", 45), "use_model": bool(latest.get("use_model")), "seed_run": latest})
            if latest and latest.get("status") == "stopped":
                return self.start_infinity(project_id, {"interval_seconds": latest.get("interval_seconds", 45), "use_model": bool(latest.get("use_model")), "seed_run": latest})
        return self.start_infinity(project_id, {})

    def stop_infinity(self, *, project_id: str | None = None, run_id: str | None = None, wait_seconds: float = 8.0) -> dict[str, Any] | None:
        row = None
        if run_id:
            row = self.db.query_one("SELECT * FROM infinity_runs WHERE id = ?", (run_id,))
        elif project_id:
            latest_row = self.db.query_one("SELECT * FROM infinity_runs WHERE project_id = ? ORDER BY CASE WHEN status IN ('running','stopping','pausing') THEN 0 ELSE 1 END, started_at DESC, rowid DESC LIMIT 1", (project_id,))
            row = latest_row if latest_row and latest_row["status"] in {"running", "stopping", "pausing", "paused"} else None
        if not row:
            if project_id:
                return self.get_infinity(project_id)
            latest = self.db.query_one("SELECT * FROM infinity_runs ORDER BY started_at DESC, rowid DESC LIMIT 1")
            return self._infinity_from_row(latest)
        run_id_value = row["id"]
        ctx = self._infinity_context.get(run_id_value)
        if not ctx:
            # Paused or orphaned run: finalize from persisted ideas (writes markdown, memory and report).
            if row["status"] == "stopped":
                return self._infinity_from_row(row)
            project = self.get_project(row["project_id"])
            ideas = _loads(row.get("ideas_json"), [])
            log = _loads(row.get("log_json"), [])
            return self._finalize_infinity(run_id_value, project, ideas, log, int(row.get("iteration") or 0))
        ctx["mode"] = "stop"
        ctx["stop"].set()
        if row["status"] in {"running", "pausing"}:
            self.db.execute("UPDATE infinity_runs SET status = 'stopping', updated_at = ? WHERE id = ?", (now(), run_id_value))
            self.emit("infinity.updated", {"run": self._infinity_from_row(self.db.query_one("SELECT * FROM infinity_runs WHERE id = ?", (run_id_value,)))})
        deadline = time.time() + max(0.0, wait_seconds)
        while time.time() < deadline:
            latest = self.db.query_one("SELECT * FROM infinity_runs WHERE id = ?", (run_id_value,))
            if latest and latest["status"] not in {"running", "stopping", "pausing"}:
                return self._infinity_from_row(latest)
            time.sleep(0.08)
        return self._infinity_from_row(self.db.query_one("SELECT * FROM infinity_runs WHERE id = ?", (run_id_value,)))

    def _infinity_loop(self, run_id: str, ev: threading.Event) -> None:
        ctx_ref = self._infinity_context.get(run_id)
        row = self.db.query_one("SELECT * FROM infinity_runs WHERE id = ?", (run_id,))
        if not row:
            if self._infinity_context.get(run_id) is ctx_ref:
                self._infinity_context.pop(run_id, None)
            return
        project = self.get_project(row["project_id"])
        ideas: list[dict[str, Any]] = _loads(row.get("ideas_json"), [])
        log: list[dict[str, Any]] = _loads(row.get("log_json"), [])
        iteration = int(row.get("iteration") or 0)
        interval = float(row.get("interval_seconds") or 45)
        use_model = bool(row.get("use_model"))
        seen_keys = {self._idea_key(item.get("title") or "") for item in ideas}
        try:
            while not ev.is_set():
                iteration += 1
                focus = self.INFINITY_FOCUS[(iteration - 1) % len(self.INFINITY_FOCUS)]
                started = time.perf_counter()
                cycle_error = ""
                new_ideas: list[dict[str, Any]] = []
                model_used = False
                try:
                    new_ideas, model_used, cycle_error = self._infinity_cycle(project, row, iteration, focus, ideas, ev, use_model=use_model)
                except Exception as exc:
                    cycle_error = f"{type(exc).__name__}: {exc}"
                added = 0
                ts = now()
                for idea in new_ideas:
                    title = str(idea.get("title") or "").strip()
                    key = self._idea_key(title)
                    if not title or key in seen_keys:
                        continue
                    seen_keys.add(key)
                    ideas.append({
                        "id": _id("idea"),
                        "iteration": iteration,
                        "focus": focus["key"],
                        "focus_label": focus["label"],
                        "title": title[:180],
                        "detail": str(idea.get("detail") or "")[:1200],
                        "kind": idea.get("kind") or "improvement",
                        "evidence": idea.get("evidence") or "",
                        "created_at": ts,
                    })
                    added += 1
                if len(ideas) > 300:
                    ideas = ideas[-300:]
                log.append({"iteration": iteration, "at": ts, "focus": focus["label"], "duration_ms": int((time.perf_counter() - started) * 1000), "new_ideas": added, "model_used": model_used, "error": cycle_error[:400]})
                log = log[-80:]
                self.db.execute("UPDATE infinity_runs SET iteration = ?, ideas_json = ?, log_json = ?, last_error = ?, updated_at = ? WHERE id = ?", (iteration, _dumps(ideas), _dumps(log), cycle_error[:500], ts, run_id))
                updated = self.db.query_one("SELECT * FROM infinity_runs WHERE id = ?", (run_id,))
                self.emit("infinity.updated", {"run": self._infinity_from_row(updated)})
                if ev.wait(interval):
                    break
            context = ctx_ref or self._infinity_context.get(run_id) or {}
            if context.get("mode") == "pause":
                self._checkpoint_infinity(run_id, project, ideas, log, iteration)
            else:
                self._finalize_infinity(run_id, project, ideas, log, iteration)
        except Exception as exc:
            ts = now()
            self.db.execute("UPDATE infinity_runs SET status = 'failed', last_error = ?, updated_at = ?, stopped_at = ? WHERE id = ?", (f"{type(exc).__name__}: {exc}"[:800], ts, ts, run_id))
            self.emit("infinity.updated", {"run": self._infinity_from_row(self.db.query_one("SELECT * FROM infinity_runs WHERE id = ?", (run_id,)))})
        finally:
            if self._infinity_context.get(run_id) is ctx_ref:
                self._infinity_context.pop(run_id, None)

    @staticmethod
    def _idea_key(title: str) -> str:
        clean = re.sub(r"[\s\d۰-۹.,،:؛;!?؟\-—_()\[\]]+", "", str(title or "").lower())
        return clean[:120]

    def _infinity_cycle(self, project: dict[str, Any], run_row: dict[str, Any], iteration: int, focus: dict[str, str], existing: list[dict[str, Any]], ev: threading.Event, *, use_model: bool) -> tuple[list[dict[str, Any]], bool, str]:
        path = project["path"]
        previous_titles = [str(item.get("title") or "") for item in existing[-14:]]
        request = (
            f"Infinity Learning iteration {iteration} for project {project['name']}. "
            f"Focus area: {focus['label']} ({focus['key']}). Inspect the codebase and propose concrete improvements, missing capabilities, risks and next experiments. "
            + (f"Do not repeat these earlier ideas: {'; '.join(previous_titles)}." if previous_titles else "")
        )
        plan_result = self.bridge.plan(path, request)
        plan_data = plan_result.get("data") if isinstance(plan_result.get("data"), dict) else None
        if not plan_data:
            raise RuntimeError("NeuroForge plan returned no data: " + str(plan_result.get("stderr") or plan_result.get("parse_error") or "unknown error")[:400])
        analyze_result = self.bridge.analyze(path)
        analyze_data = analyze_result.get("data") if isinstance(analyze_result.get("data"), dict) else {}
        ideas: list[dict[str, Any]] = []
        blueprint = plan_data.get("blueprint") or {}
        goal = re.sub(r"\s+", " ", str(blueprint.get("goal") or project["name"]))[:160]
        steps = blueprint.get("steps") or []
        first_step = str((steps[0] or {}).get("title") or "")[:110] if steps else ""
        criteria = [str(item)[:120] for item in (blueprint.get("acceptance_criteria") or [])[:2]]

        for requirement in (plan_data.get("discovered_requirements") or [])[:6]:
            if isinstance(requirement, dict) and requirement.get("coverage") == "missing":
                title = f"رفع شکاف الزامی: {str(requirement.get('title') or '')[:70]}"
                ideas.append({"title": title, "detail": f"NeuroForge این نیاز را پوشش‌نشده علامت زد: {requirement.get('title')}. {str(requirement.get('description') or '')[:360]}", "kind": "gap", "evidence": "NeuroForge plan.discovered_requirements.coverage=missing"})

        security_titles: list[str] = []
        if iteration == 1 or iteration % 3 == 0:
            try:
                sec_result = self.bridge.security(path)
                sec_data = sec_result.get("data") if isinstance(sec_result.get("data"), dict) else {}
                for finding in (sec_data.get("findings") or [])[:4]:
                    if not isinstance(finding, dict):
                        continue
                    title = f"رسیدگی به یافتهٔ امنیتی: {str(finding.get('title') or 'finding')[:70]}"
                    location = f"{finding.get('file') or 'n/a'}:{finding.get('line') or '-'}"
                    security_titles.append(f"{finding.get('title')} ({location})")
                    ideas.append({"title": title, "detail": f"یافتهٔ واقعی NeuroForge security scan [{finding.get('severity', 'unknown')}] در {location}. پیشنهاد: علت ریشه‌ای را رفع و یک تست regression اضافه کن.", "kind": "security", "evidence": f"NeuroForge security: {location}"})
            except Exception as exc:
                security_titles.append(f"security scan unavailable: {type(exc).__name__}")

        overview = analyze_data.get("overview") or {}
        architecture = analyze_data.get("architecture") or {}
        test_count = int(overview.get("test_file_count") or len(analyze_data.get("test_files") or []))
        stack_label = ", ".join(architecture.get("stack") or []) or "unknown stack"
        detail = (
            f"حوزهٔ تمرکز: {focus['label']}. {focus['action']} "
            f"شاهد NeuroForge: هدف «{goal}»" + (f"، گام بعدی «{first_step}»" if first_step else "") + (f"، معیار پذیرش: {'؛ '.join(criteria)}" if criteria else "") + "."
        )
        ideas.append({"title": f"چرخهٔ {iteration} — {focus['label']}: اقدام مشخص", "detail": detail[:1100], "kind": "improvement", "evidence": f"NeuroForge plan mode={plan_data.get('mode')}, stack={stack_label}"})
        if test_count == 0:
            ideas.append({"title": "افزودن نخستین تست‌های خودکار", "detail": f"در تحلیل NeuroForge هیچ فایل تستی شناسایی نشد (stack: {stack_label}). یک تست دود برای مسیر اصلی و سپس تست‌های واحد برای منطق حساس اضافه کن.", "kind": "gap", "evidence": "NeuroForge analyze: test_file_count=0"})
        parse_errors = overview.get("parse_errors") or []
        if parse_errors:
            ideas.append({"title": "رفع خطاهای تجزیه و ساختار فایل‌ها", "detail": f"NeuroForge برای {len(parse_errors)} مورد خطای تجزیه گزارش داد؛ فایل‌های بزرگ یا ناقص را بشکن تا تحلیل و نگهداشت بهتر شود.", "kind": "architecture", "evidence": "NeuroForge analyze: parse_errors"})

        model_used = False
        model_error = ""
        if use_model and not ev.is_set():
            model_ideas, model_used, model_error = self._infinity_model_ideas(project, iteration, focus, existing, plan_data, analyze_data, security_titles, ev)
            ideas.extend(model_ideas)
        return ideas, model_used, model_error

    def _infinity_model_ideas(self, project: dict[str, Any], iteration: int, focus: dict[str, str], existing: list[dict[str, Any]], plan_data: dict[str, Any], analyze_data: dict[str, Any], security_titles: list[str], ev: threading.Event) -> tuple[list[dict[str, Any]], bool, str]:
        agent = self._get_agent(KAREN_ID)
        provider, model, reason = self._karen_brain(agent)
        if not provider or reason:
            return [], False, f"model skipped: {reason or 'no model bound'}"
        titles = [str(item.get("title") or "") for item in existing[-22:]]
        overview = analyze_data.get("overview") or {}
        architecture = analyze_data.get("architecture") or {}
        advisory = ctxopt.compact_plan(plan_data, max_chars=520)
        prompt = (
            f"Infinity Learning cycle {iteration} for project \"{project['name']}\". Focus: {focus['label']}.\n"
            f"Real NeuroForge evidence:\n{advisory}\n"
            f"Stack: {', '.join(architecture.get('stack') or []) or 'unknown'}; files={overview.get('file_count', 0)}; tests={overview.get('test_file_count', len(analyze_data.get('test_files') or []))}.\n"
            + (f"Security findings: {'; '.join(security_titles[:3])}.\n" if security_titles else "")
            + (f"Do not repeat these existing ideas: {' | '.join(titles)}.\n" if titles else "")
            + "Propose exactly 2 NEW, concrete, high-leverage ideas in Persian. Each idea must help this project improve. "
            "Reply with exactly two lines and nothing else, in this format:\nIDEA: <short title> :: <one concrete actionable sentence>"
        )
        raw = ""
        error = ""
        attempts = 0
        try:
            if provider["kind"] in {"openai-compatible", "ollama-local"}:
                config = provider.get("config") or {}

                def invoke(_attempt: int) -> dict[str, Any]:
                    return openai_compatible.chat_completion(
                        provider,
                        model=model,
                        messages=[{"role": "system", "content": "You are Karen, a concise principal engineer. Output only the requested IDEA lines."}, {"role": "user", "content": prompt}],
                        timeout=min(90, int(config.get("timeout_seconds") or 90)),
                        max_tokens=360,
                        session_id=f"infinity-{project['id']}",
                    )

                completion = retry_mod.call_with_retry(
                    invoke,
                    policy=retry_mod.RetryPolicy(max_retries=2, base_delay=1.0, max_delay=3.0, deadline_seconds=12.0),
                    is_success=lambda item: bool(item.get("ok")),
                    is_retryable=lambda item: bool(item.get("retryable")) and not ev.is_set(),
                )
                attempts = 1
                if completion.get("ok"):
                    raw = str(completion.get("text") or "")
                    usage = completion.get("usage") or {}
                    if usage:
                        self._record_usage(provider["id"], model, usage, int(completion.get("cache_hit_tokens") or 0), source="infinity")
                else:
                    error = str(completion.get("error") or "model request failed")[:240]
            elif provider["kind"] in CLI_KINDS:
                stored = self._get_cli_session(provider["id"], KAREN_ID, f"infinity:{project['id']}")
                cli_provider = {**provider, "config": {**(provider.get("config") or {}), "timeout_seconds": 45}}
                reply = cli_agents.respond(agent=agent, provider=cli_provider, prompt=prompt, project_path=project["path"], session_id=stored)
                attempts = 1
                if reply.ok:
                    raw = reply.text
                    new_session = str(reply.evidence.get("session_id") or "")
                    if new_session:
                        self._save_cli_session(provider["id"], KAREN_ID, f"infinity:{project['id']}", new_session)
                    self._record_usage(provider["id"], model or "cli", {"prompt_tokens": ctxopt.estimate_tokens(prompt), "completion_tokens": ctxopt.estimate_tokens(raw)}, 0, source="estimate")
                else:
                    error = str(reply.text or "CLI request failed")[:240]
            else:
                error = f"unsupported provider kind: {provider['kind']}"
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"[:240]
        finally:
            self._audit(provider_id=provider["id"], provider_name=provider["name"], model=model, metadata={"kind": "infinity_learning_model", "project_id": project["id"], "iteration": iteration, "focus": focus["key"], "ok": bool(raw), "attempts": attempts, "error": error[:160]})
        ideas: list[dict[str, Any]] = []
        for line in (raw or "").splitlines():
            match = re.match(r"^\s*(?:IDEA|ایده)\s*[:：]\s*(.+?)\s*(?:::|—|--|\|)\s*(.+?)\s*$", line, re.IGNORECASE)
            if not match:
                continue
            title = re.sub(r"[*_`#]+", "", match.group(1)).strip()[:150]
            detail = re.sub(r"\s+", " ", match.group(2)).strip()[:900]
            if title and detail:
                ideas.append({"title": title, "detail": detail, "kind": "model", "evidence": f"{provider['name']} · {model} · cycle {iteration}"})
            if len(ideas) >= 2:
                break
        return ideas, bool(raw), error

    def _finalize_infinity(self, run_id: str, project: dict[str, Any], ideas: list[dict[str, Any]], log: list[dict[str, Any]], iteration: int) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM infinity_runs WHERE id = ?", (run_id,))
        if not row:
            raise KeyError(f"Infinity run not found: {run_id}")
        ts = now()
        root = Path(project["path"])
        output_path = ""
        if root.is_dir():
            output = root / "INFINITY_LEARNING_IDEAS.md"
            lines = [
                f"# Infinity Learning ideas — {project['name']}",
                "",
                f"- Started: {row.get('started_at')}",
                f"- Stopped: {ts}",
                f"- Cycles completed: {iteration}",
                f"- Ideas collected: {len(ideas)}",
                f"- Engine: NeuroForge plan/analyze/security (advisory, real runs) + {'Karen model ideas when available' if row.get('use_model') else 'deterministic mode only'}",
                "",
                "## Ideas",
                "",
            ]
            if not ideas:
                lines.append("_No ideas were produced before stopping._")
            for index, idea in enumerate(ideas, start=1):
                lines.append(f"### {index}. {idea.get('title', 'Idea')}")
                lines.append("")
                lines.append(f"- Cycle: {idea.get('iteration')} · Focus: {idea.get('focus_label') or idea.get('focus') or 'general'} · Kind: {idea.get('kind')}")
                if idea.get("evidence"):
                    lines.append(f"- Evidence: {idea.get('evidence')}")
                lines.append("")
                lines.append(str(idea.get("detail") or ""))
                lines.append("")
            lines.append("## Cycle log")
            lines.append("")
            for entry in log[-40:]:
                lines.append(f"- Cycle {entry.get('iteration')}: +{entry.get('new_ideas', 0)} idea(s), model_used={entry.get('model_used')}, {entry.get('duration_ms', 0)} ms" + (f", error: {entry.get('error')}" if entry.get("error") else ""))
            lines.append("")
            try:
                output.write_text("\n".join(lines), encoding="utf-8")
                output_path = str(output)
            except OSError:
                output_path = ""
        # Save the strongest recent ideas into project memory (without duplicating existing titles).
        try:
            existing_memory = {str(item.get("title") or "") for item in self.list_memory(project["id"])}
            saved = 0
            for idea in list(reversed(ideas))[:6]:
                memory_title = f"[Infinity] {idea.get('title')}"[:200]
                if memory_title in existing_memory:
                    continue
                try:
                    self.add_memory(project["id"], {"kind": "idea", "title": memory_title, "content": f"{idea.get('detail')}\n\nشاهد: {idea.get('evidence') or 'Infinity Learning'} · چرخهٔ {idea.get('iteration')}", "tags": ["infinity", "learning", idea.get("focus") or "general"]})
                    saved += 1
                except Exception:
                    continue
                if saved >= 4:
                    break
        except Exception:
            pass
        report_message_id = ""
        room_id = row.get("room_id")
        if room_id and self.db.query_one("SELECT id FROM projects_rooms WHERE id = ?", (room_id,)):
            selected = list(reversed(ideas))[-8:] if len(ideas) > 8 else ideas
            body_lines = [
                f"یادگیری بی‌نهایت پروژهٔ «{project['name']}» متوقف شد.",
                f"در {iteration} چرخه، **{len(ideas)} ایده** جمع شد. {('فایل کامل ایده‌ها در پیوست است: `' + Path(output_path).name + '`') if output_path else 'فایل خروجی نوشته نشد.'}",
                "",
                "**ایده‌های برگزیده:**",
            ]
            for index, idea in enumerate(selected, start=1):
                body_lines.append(f"{index}. **{idea.get('title')}** — {str(idea.get('detail') or '')[:220]}")
            body_lines.append("")
            body_lines.append("همهٔ ایده‌ها در حافظهٔ پروژه (با تگ `infinity`) هم ذخیره شدند. هر وقت خواستی دوباره بگو «اینفینیتی لرنینگ را شروع کن».")
            artifact: dict[str, Any] = {"action": "infinity-learning", "ok": True, "evidence": {"ideas": len(ideas), "iterations": iteration, "model_used": bool(row.get("use_model")), "output_path": output_path}}
            if output_path:
                artifact["attachments"] = [{"path": output_path, "name": Path(output_path).name, "mime": "text/markdown"}]
            try:
                posted = self._insert_message(room_id, sender_type="agent", sender_id=KAREN_ID, sender_name="Karen", recipient_id="all", kind="report", content="\n".join(body_lines), artifact=artifact, requires_response=False)
                report_message_id = posted["id"]
            except Exception:
                report_message_id = ""
        self.db.execute("UPDATE infinity_runs SET status = 'stopped', iteration = ?, ideas_json = ?, log_json = ?, output_path = ?, stopped_at = ?, updated_at = ? WHERE id = ?", (iteration, _dumps(ideas), _dumps(log), output_path, ts, ts, run_id))
        result = self._infinity_from_row(self.db.query_one("SELECT * FROM infinity_runs WHERE id = ?", (run_id,))) or {}
        result["report_message_id"] = report_message_id
        self.add_timeline(project_id=project["id"], room_id=room_id, agent_id=KAREN_ID, type="infinity.stopped", title=f"Infinity Learning stopped: {len(ideas)} idea(s)", detail=output_path or "ideas stored in run history", payload={"infinity_id": run_id, "ideas": len(ideas), "iterations": iteration, "output_path": output_path})
        self.emit("infinity.updated", {"run": result})
        return result

    # ================================================ media generation bridge
    def generate_media(self, kind: str, prompt: str, *, project: dict[str, Any] | None = None) -> dict[str, Any]:
        prompt = re.sub(r"\s+", " ", str(prompt or "")).strip() or "NeuroForge Studio abstract engineering art"
        slug = hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:8]
        stamp = time.strftime("%Y%m%d-%H%M%S")
        out_dir: Path | None = None
        if project and project.get("path") and Path(project["path"]).is_dir():
            out_dir = Path(project["path"]) / "generated"
        if out_dir is None:
            out_dir = self.settings.data_dir / "generated"
        out_dir.mkdir(parents=True, exist_ok=True)
        if kind == "image":
            external_note = ""
            for provider in self.list_providers():
                config = provider.get("config") or {}
                image_model = str(config.get("image_model") or "").strip()
                if not image_model or provider["kind"] not in {"openai-compatible", "ollama-local"} or not provider.get("base_url"):
                    continue
                api_key = vault.get_secret(provider["id"]) or ""
                if not api_key and provider["kind"] == "openai-compatible" and not config.get("key_optional"):
                    continue
                target = out_dir / f"image-{stamp}-{slug}.png"
                result = vision_mod.generate_image_external(provider, image_model, prompt, target, api_key, size=str(config.get("image_size") or "1024x1024"))
                self._audit(provider_id=provider["id"], provider_name=provider["name"], host=urlparse(provider.get("base_url") or "").netloc, model=image_model, metadata={"kind": "media_image_external", "prompt_chars": len(prompt), "ok": bool(result.get("ok")), "engine": result.get("engine") or "", "error": str(result.get("error") or "")[:160]})
                if result.get("ok"):
                    result["prompt"] = prompt
                    result["mime"] = "image/png"
                    self.add_timeline(project_id=(project or {}).get("id"), type="media.generated", title="Image generated", detail=f"{image_model} · {Path(result['path']).name}", payload={"path": result["path"], "engine": result["engine"], "kind": "image"})
                    self.emit("media.generated", {"path": result["path"], "kind": "image", "engine": result["engine"]})
                    return result
                external_note = str(result.get("error") or "external image provider failed")
            target = out_dir / f"image-{stamp}-{slug}.png"
            result = vision_mod.generate_image_local(prompt, target)
            if external_note:
                result["fallback_reason"] = external_note[:240]
                result["note"] = f"External image provider failed ({external_note[:120]}); used Studio's local procedural renderer instead."
            result["prompt"] = prompt
            result["mime"] = "image/png"
            self.add_timeline(project_id=(project or {}).get("id"), type="media.generated", title="Image generated", detail=f"local procedural · {Path(result['path']).name}", payload={"path": result["path"], "engine": result["engine"], "kind": "image"})
            self.emit("media.generated", {"path": result["path"], "kind": "image", "engine": result["engine"]})
            return result
        if kind == "video":
            target = out_dir / f"video-{stamp}-{slug}.mp4"
            result = vision_mod.generate_video_local(prompt, target)
            result["prompt"] = prompt
            if result.get("ok"):
                result["mime"] = "video/mp4" if Path(result["path"]).suffix.lower() == ".mp4" else "image/gif"
                self.add_timeline(project_id=(project or {}).get("id"), type="media.generated", title="Video generated", detail=f"{result.get('engine')} · {Path(result['path']).name}", payload={"path": result["path"], "engine": result.get("engine"), "kind": "video"})
                self.emit("media.generated", {"path": result["path"], "kind": "video", "engine": result.get("engine")})
            return result
        raise ValueError(f"Unsupported media kind: {kind}")

    # ===================================================== Reference Learning
    def _reference_from_row(self, row: dict[str, Any]) -> dict[str, Any]:
        item = dict(row)
        item["keywords"] = _loads(item.pop("keywords_json", "[]"), [])
        return item

    def list_references(self, *, project_id: str | None = None, agent_id: str | None = None) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if project_id:
            clauses.append("project_id = ?")
            params.append(project_id)
        if agent_id:
            clauses.append("agent_id = ?")
            params.append(agent_id)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = self.db.query(f"SELECT * FROM reference_sources {where} ORDER BY created_at DESC", params)
        agents = {item["id"]: item["name"] for item in self.list_agents()}
        projects = {item["id"]: item["name"] for item in self.list_projects()}
        result = []
        for row in rows:
            item = self._reference_from_row(row)
            item["agent_name"] = agents.get(item.get("agent_id") or "", "All agents (shared)")
            item["project_name"] = projects.get(item.get("project_id") or "", "All projects")
            result.append(item)
        return result

    def get_reference(self, source_id: str, *, include_chunks: bool = True, chunk_limit: int = 40) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM reference_sources WHERE id = ?", (source_id,))
        if not row:
            raise KeyError(f"Reference not found: {source_id}")
        item = self._reference_from_row(row)
        agents = {entry["id"]: entry["name"] for entry in self.list_agents()}
        projects = {entry["id"]: entry["name"] for entry in self.list_projects()}
        item["agent_name"] = agents.get(item.get("agent_id") or "", "All agents (shared)")
        item["project_name"] = projects.get(item.get("project_id") or "", "All projects")
        if include_chunks:
            chunks = self.db.query("SELECT * FROM reference_chunks WHERE source_id = ? ORDER BY chunk_index ASC LIMIT ?", (source_id, max(1, min(int(chunk_limit), 300))))
            for chunk in chunks:
                chunk["keywords"] = _loads(chunk.pop("keywords_json", "[]"), [])
            item["chunks"] = chunks
        return item

    def create_reference(self, *, project_id: str | None = None, agent_id: str | None = None, title: str = "", filename: str = "", mime: str = "", data: bytes | None = None) -> dict[str, Any]:
        if not data:
            raise ValueError("Reference file is empty.")
        max_mb = float(os.environ.get("STUDIO_MAX_REFERENCE_MB", "80"))
        if len(data) > int(max_mb * 1024 * 1024):
            raise ValueError(f"Reference file is larger than the {int(max_mb)} MB limit.")
        if project_id:
            self.get_project(project_id)
        clean_agent = str(agent_id or "").strip()
        if clean_agent in {"all", "global", "shared"}:
            clean_agent = ""
        if clean_agent:
            self._get_agent(clean_agent)
        safe_name = Path(str(filename or "reference.txt")).name[:180]
        safe_name = re.sub(r"[\x00-\x1f\x7f]", "", safe_name).strip(" .") or "reference.txt"
        title = str(title or Path(safe_name).stem).strip()[:180] or Path(safe_name).stem
        source_id = _id("ref")
        target_dir = self.settings.data_dir / "references" / source_id
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / safe_name
        target.write_bytes(data)
        ts = now()
        self.db.execute(
            "INSERT INTO reference_sources (id,project_id,agent_id,title,filename,path,mime,size,status,chunks_count,summary,keywords_json,error,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (source_id, project_id or None, clean_agent or None, title, safe_name, str(target), (mime or mimetypes.guess_type(safe_name)[0] or "application/octet-stream").split(";")[0], len(data), "processing", 0, "", "[]", "", ts, ts),
        )
        threading.Thread(target=self._process_reference, args=(source_id,), daemon=True, name=f"reference-{source_id}").start()
        self.emit("references.changed", {"source_id": source_id, "status": "processing"})
        self.add_timeline(project_id=project_id, type="reference.created", title=f"Reference added: {title}", detail=f"{safe_name} · {len(data)} bytes · scope={clean_agent or 'all agents'}", payload={"source_id": source_id})
        return self.get_reference(source_id, include_chunks=False)

    def _process_reference(self, source_id: str) -> None:
        row = self.db.query_one("SELECT * FROM reference_sources WHERE id = ?", (source_id,))
        if not row:
            return
        try:
            path = Path(row["path"])
            if not path.is_file():
                raise FileNotFoundError("Reference file is missing on disk.")
            text = references_mod.extract_text_from_bytes(path.read_bytes(), row["filename"])
            chunks = references_mod.chunk_text(text)
            if not chunks:
                raise RuntimeError("No readable text could be extracted from this file.")
            with self.db.connect() as conn:
                conn.execute("DELETE FROM reference_chunks WHERE source_id = ?", (source_id,))
                conn.executemany(
                    "INSERT INTO reference_chunks (source_id,chunk_index,content,keywords_json) VALUES (?,?,?,?)",
                    [(source_id, index, chunk, _dumps(references_mod.keywords(chunk, limit=14))) for index, chunk in enumerate(chunks)],
                )
                conn.execute("UPDATE reference_sources SET status = 'ready', chunks_count = ?, summary = ?, keywords_json = ?, error = '', updated_at = ? WHERE id = ?", (len(chunks), references_mod.summarize(text), _dumps(references_mod.keywords(text, limit=20)), now(), source_id))
            self.add_timeline(project_id=row.get("project_id"), type="reference.ready", title=f"Reference learned: {row['title']}", detail=f"{len(chunks)} chunks indexed; available to {row.get('agent_id') or 'all agents'}", payload={"source_id": source_id, "chunks": len(chunks)})
            self.emit("references.changed", {"source_id": source_id, "status": "ready", "chunks": len(chunks)})
        except Exception as exc:
            self.db.execute("UPDATE reference_sources SET status = 'failed', error = ?, updated_at = ? WHERE id = ?", (f"{type(exc).__name__}: {exc}"[:800], now(), source_id))
            self.emit("references.changed", {"source_id": source_id, "status": "failed", "error": str(exc)[:300]})

    def reindex_reference(self, source_id: str) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM reference_sources WHERE id = ?", (source_id,))
        if not row:
            raise KeyError(f"Reference not found: {source_id}")
        self.db.execute("UPDATE reference_sources SET status = 'processing', error = '', updated_at = ? WHERE id = ?", (now(), source_id))
        threading.Thread(target=self._process_reference, args=(source_id,), daemon=True).start()
        self.emit("references.changed", {"source_id": source_id, "status": "processing"})
        return self.get_reference(source_id, include_chunks=False)

    def delete_reference(self, source_id: str) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM reference_sources WHERE id = ?", (source_id,))
        if not row:
            raise KeyError(f"Reference not found: {source_id}")
        self.db.execute("DELETE FROM reference_chunks WHERE source_id = ?", (source_id,))
        self.db.execute("DELETE FROM reference_sources WHERE id = ?", (source_id,))
        try:
            path = Path(row["path"])
            if path.is_file():
                shutil.rmtree(path.parent, ignore_errors=True)
        except OSError:
            pass
        self.add_timeline(project_id=row.get("project_id"), type="reference.deleted", title=f"Reference removed: {row['title']}", payload={"source_id": source_id})
        self.emit("references.changed", {"source_id": source_id, "status": "deleted"})
        return {"deleted": source_id}

    @staticmethod
    def _score_reference_chunk(chunk: dict[str, Any], query_keywords: set[str], title_matched: bool) -> float:
        content_lower = str(chunk.get("content") or "").lower()
        chunk_keywords = set(_loads(chunk.get("keywords_json"), []))
        overlap = len(chunk_keywords & query_keywords)
        direct = sum(1 for word in query_keywords if len(word) >= 4 and word in content_lower)
        return overlap * 2.0 + direct * 1.5 + (3.0 if title_matched else 0.0)

    def reference_context(self, agent_id: str, project_id: str | None, query: str, *, budget_chars: int = 1900) -> dict[str, Any]:
        if project_id:
            sources = self.db.query("SELECT * FROM reference_sources WHERE (project_id IS NULL OR project_id = ?) AND (agent_id IS NULL OR agent_id = ?) AND status IN ('ready','processing') ORDER BY CASE WHEN status = 'ready' THEN 0 ELSE 1 END, created_at DESC", (project_id, agent_id))
        else:
            sources = self.db.query("SELECT * FROM reference_sources WHERE project_id IS NULL AND (agent_id IS NULL OR agent_id = ?) AND status IN ('ready','processing') ORDER BY CASE WHEN status = 'ready' THEN 0 ELSE 1 END, created_at DESC", (agent_id,))
        if not sources:
            return {"text": "", "source_ids": [], "chunks_used": 0}
        lower_query = (query or "").lower()
        explicit = any(word in lower_query for word in ("مرجع", "کتاب", "منبع", "reference", "book", "source", "طبق", "بر اساس"))
        query_keywords = set(references_mod.keywords(query or "", limit=30))
        processing = [row["title"] for row in sources if row["status"] == "processing"]
        ready = [row for row in sources if row["status"] == "ready"]
        scored: list[tuple[float, dict[str, Any], dict[str, Any]]] = []
        for source in ready:
            title_lower = str(source["title"]).lower()
            title_words = set(references_mod.keywords(title_lower, limit=12))
            title_matched = bool(title_lower and len(title_lower) > 2 and title_lower in lower_query) or bool(title_words & query_keywords)
            if not query_keywords and not title_matched and not explicit:
                continue
            chunks = self.db.query("SELECT id,source_id,chunk_index,content,keywords_json FROM reference_chunks WHERE source_id = ? ORDER BY chunk_index ASC", (source["id"],))
            for chunk in chunks:
                score = self._score_reference_chunk(chunk, query_keywords, title_matched)
                if explicit and title_matched:
                    score += 1.5
                if score > 0:
                    scored.append((score, source, chunk))
        scored.sort(key=lambda item: item[0], reverse=True)
        blocks: list[str] = []
        used_sources: list[str] = []
        used_chunks = 0
        budget = budget_chars
        if processing:
            note = "[Reference learning] Currently being indexed in the background: " + ", ".join(f"«{title}»" for title in processing[:4]) + ". They will be available in future replies."
            blocks.append(note)
            budget -= len(note)
        seen_chunks: set[int] = set()
        for _score, source, chunk in scored:
            if budget <= 220 or len(seen_chunks) >= 5:
                break
            if chunk["id"] in seen_chunks:
                continue
            seen_chunks.add(chunk["id"])
            if source["id"] not in used_sources:
                used_sources.append(source["id"])
            excerpt = re.sub(r"\s+", " ", str(chunk["content"])).strip()
            allowance = max(160, min(520, budget - 120))
            if len(excerpt) > allowance:
                excerpt = excerpt[: allowance - 1] + "…"
            block = f"From reference «{source['title']}» (chunk {chunk['chunk_index'] + 1}): {excerpt}"
            blocks.append(block)
            budget -= len(block)
            used_chunks += 1
        if not blocks and not processing:
            return {"text": "", "source_ids": [], "chunks_used": 0}
        header = "[Reference learning — stored knowledge for this agent]\nUse these passages when relevant to the user's request and cite the reference title. Do not invent content beyond them."
        return {"text": header + "\n" + "\n".join(f"- {block}" for block in blocks), "source_ids": used_sources, "chunks_used": used_chunks}

    def search_reference_chunks(self, source_id: str, query: str, limit: int = 5) -> list[dict[str, Any]]:
        source = self.get_reference(source_id, include_chunks=False)
        chunks = self.db.query("SELECT id,source_id,chunk_index,content,keywords_json FROM reference_chunks WHERE source_id = ? ORDER BY chunk_index ASC", (source_id,))
        keywords_q = set(references_mod.keywords(query, limit=24))
        ranked = sorted(((self._score_reference_chunk(chunk, keywords_q, True), chunk) for chunk in chunks), key=lambda item: item[0], reverse=True)[: max(1, min(int(limit), 20))]
        return [{"source_id": source_id, "title": source["title"], "chunk_index": chunk["chunk_index"], "content": chunk["content"], "score": round(score, 2)} for score, chunk in ranked]

    def _maybe_ingest_chat_references(self, room: dict[str, Any], project: dict[str, Any], message: dict[str, Any], targets: list[dict[str, Any]]) -> list[dict[str, Any]]:
        attachments = message.get("attachments") or []
        if not attachments:
            return []
        lower = str(message.get("content") or "").lower()
        learn_words = ("یاد بگیر", "یادبگیر", "حفظ کن", "ذخیره کن", "مرجع", "کتاب", "یادگیری", "learn", "reference", "study", "memorize", "train on")
        if not any(word in lower for word in learn_words):
            return []
        created: list[dict[str, Any]] = []
        for attachment in attachments:
            path = Path(str(attachment.get("path") or ""))
            if not path.is_file() or path.suffix.lower() not in references_mod.DOCUMENT_EXTENSIONS:
                continue
            scope_agent = targets[0]["id"] if len(targets) == 1 else None
            try:
                reference = self.create_reference(project_id=project["id"], agent_id=scope_agent, title=Path(attachment.get("name") or path.name).stem, filename=attachment.get("name") or path.name, mime=attachment.get("mime") or "", data=path.read_bytes())
                created.append(reference)
                scope_label = ("for " + targets[0]["name"]) if scope_agent else "for all agents"
                note = self._insert_message(room["id"], sender_type="system", sender_id=None, sender_name="Reference Learning", recipient_id="all", kind="report", content=f"Reference Learning: «{reference['title']}» ({reference['filename']}) received ({reference['size']} bytes). Reading and indexing the full document in the background {scope_label}; it will be available for relevant replies shortly.", artifact={"action": "reference.learning", "ok": True, "evidence": {"source_id": reference["id"], "status": "processing"}}, requires_response=False)
                created[-1]["notice_message_id"] = note["id"]
            except Exception as exc:
                self._insert_message(room["id"], sender_type="system", sender_id=None, sender_name="Reference Learning", recipient_id="all", kind="report", content=f"Reference Learning could not ingest «{attachment.get('name')}»: {type(exc).__name__}: {exc}", artifact={"action": "reference.learning", "ok": False}, requires_response=False)
        return created

    # ======================================================== settings & runs
    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self.db.query_one("SELECT value_json FROM app_settings WHERE key = ?", (key,))
        if not row:
            return default
        return _loads(row["value_json"], default)

    def set_setting(self, key: str, value: Any) -> Any:
        ts = now()
        self.db.execute(
            "INSERT INTO app_settings (key,value_json,updated_at) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at",
            (key, _dumps(value), ts),
        )
        if key == "mobile_public_url":
            self.emit("mobile.changed", {"setting": key})
        return value

    def list_settings(self) -> dict[str, Any]:
        rows = self.db.query("SELECT key, value_json FROM app_settings ORDER BY key")
        return {row["key"]: _loads(row["value_json"], None) for row in rows}

    def _run_from_row(self, row: dict[str, Any]) -> dict[str, Any]:
        item = dict(row)
        item["meta"] = _loads(item.pop("meta_json", "{}"), {})
        tasks = self.db.query("SELECT * FROM run_tasks WHERE run_id = ? ORDER BY order_index ASC, created_at ASC", (item["id"],))
        item["tasks"] = tasks
        if tasks:
            item["progress"] = int(round(sum(int(task.get("progress") or 0) for task in tasks) / len(tasks)))
            item["task_counts"] = {
                "total": len(tasks),
                "done": len([task for task in tasks if task["status"] == "done"]),
                "in_progress": len([task for task in tasks if task["status"] == "in_progress"]),
                "failed": len([task for task in tasks if task["status"] == "failed"]),
            }
        else:
            item["progress"] = int(item.get("progress") or 0)
            item["task_counts"] = {"total": 0, "done": 0, "in_progress": 0, "failed": 0}
        return item

    def get_run(self, run_id: str) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM runs WHERE id = ?", (run_id,))
        if not row:
            raise KeyError(f"Run not found: {run_id}")
        return self._run_from_row(row)

    def list_runs(self, *, room_id: str | None = None, project_id: str | None = None, status: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if room_id:
            clauses.append("room_id = ?")
            params.append(room_id)
        if project_id:
            clauses.append("project_id = ?")
            params.append(project_id)
        if status:
            clauses.append("status = ?")
            params.append(status)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(max(1, min(int(limit), 200)))
        rows = self.db.query(f"SELECT * FROM runs {where} ORDER BY created_at DESC, rowid DESC LIMIT ?", params)
        return [self._run_from_row(row) for row in rows]

    def _emit_run(self, run_id: str) -> dict[str, Any]:
        run = self.get_run(run_id)
        self.emit("run.updated", {"run": run})
        return run

    def _create_run(self, *, kind: str, title: str, project_id: str | None = None, room_id: str | None = None, trigger_message_id: str | None = None, meta: dict[str, Any] | None = None) -> dict[str, Any]:
        run_id = _id("run")
        ts = now()
        self.db.execute(
            "INSERT INTO runs (id,project_id,room_id,trigger_message_id,title,kind,status,progress,summary,meta_json,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (run_id, project_id, room_id, trigger_message_id, title[:240], kind, "running", 0, "", _dumps(meta or {"retries": 0, "context": {}}), ts, ts),
        )
        return self._emit_run(run_id)

    def _recompute_run(self, run_id: str) -> None:
        tasks = self.db.query("SELECT progress FROM run_tasks WHERE run_id = ?", (run_id,))
        if not tasks:
            return
        progress = int(round(sum(int(task["progress"] or 0) for task in tasks) / len(tasks)))
        self.db.execute("UPDATE runs SET progress = ?, updated_at = ? WHERE id = ?", (progress, now(), run_id))

    def _add_run_task(self, run_id: str, title: str, *, detail: str = "", owner_agent_id: str | None = None, status: str = "todo", progress: int = 0) -> dict[str, Any]:
        if not self.db.query_one("SELECT id FROM runs WHERE id = ?", (run_id,)):
            raise KeyError(f"Run not found: {run_id}")
        row = self.db.query_one("SELECT COALESCE(MAX(order_index), -1) AS pos FROM run_tasks WHERE run_id = ?", (run_id,))
        order_index = int((row or {}).get("pos", -1)) + 1
        task_id = _id("rt")
        ts = now()
        self.db.execute(
            "INSERT INTO run_tasks (id,run_id,order_index,title,detail,status,progress,owner_agent_id,result,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (task_id, run_id, order_index, title[:240], detail[:2000], status, max(0, min(int(progress), 100)), owner_agent_id, "", ts, ts),
        )
        self._recompute_run(run_id)
        self._emit_run(run_id)
        return self.db.query_one("SELECT * FROM run_tasks WHERE id = ?", (task_id,)) or {}

    def _update_run_task(self, task_id: str, **fields: Any) -> dict[str, Any]:
        row = self.db.query_one("SELECT * FROM run_tasks WHERE id = ?", (task_id,))
        if not row:
            raise KeyError(f"Run task not found: {task_id}")
        allowed = {"title", "detail", "status", "progress", "owner_agent_id", "result"}
        updates: dict[str, Any] = {}
        for key, value in fields.items():
            if key not in allowed or value is None:
                continue
            if key == "progress":
                updates[key] = max(0, min(int(value), 100))
            elif key == "status":
                updates[key] = str(value)
            else:
                updates[key] = str(value)
        if updates:
            updates["updated_at"] = now()
            assignments = ", ".join(f"{key} = ?" for key in updates)
            self.db.execute(f"UPDATE run_tasks SET {assignments} WHERE id = ?", [*updates.values(), task_id])
            self.db.execute("UPDATE runs SET updated_at = ? WHERE id = ?", (now(), row["run_id"]))
            self._recompute_run(row["run_id"])
            self._emit_run(row["run_id"])
        return self.db.query_one("SELECT * FROM run_tasks WHERE id = ?", (task_id,)) or {}

    def _merge_run_meta(self, run_id: str, updates: dict[str, Any]) -> None:
        row = self.db.query_one("SELECT meta_json FROM runs WHERE id = ?", (run_id,))
        if not row:
            return
        meta = _loads(row["meta_json"], {})
        for key, value in (updates or {}).items():
            if key == "retries" and isinstance(value, int):
                meta["retries"] = max(int(meta.get("retries") or 0), value)
            else:
                meta[key] = value
        self.db.execute("UPDATE runs SET meta_json = ?, updated_at = ? WHERE id = ?", (_dumps(meta), now(), run_id))

    def _finish_run(self, run_id: str, *, status: str, summary: str = "", meta: dict[str, Any] | None = None) -> dict[str, Any]:
        self._run_cancel_events.pop(run_id, None)
        self._merge_run_meta(run_id, meta or {})
        self._recompute_run(run_id)
        ts = now()
        self.db.execute("UPDATE runs SET status = ?, summary = ?, updated_at = ?, finished_at = ? WHERE id = ?", (status, summary[:1200], ts, ts if status != "waiting_input" else None, run_id))
        run = self._emit_run(run_id)
        if run.get("room_id"):
            self._session_event(self.get_room(run["room_id"]).get("active_session_id") or "", run["room_id"], "run.finished", {"run_id": run_id, "status": status, "progress": run.get("progress", 0), "summary": summary})
        return run

    # ================================================== context & optimization
    def _on_agent_retry(self, run_id: str | None, task_id: str | None, agent: dict[str, Any], retry_number: int, delay: float, error: str) -> None:
        clean_error = re.sub(r"\s+", " ", str(error or "model connection failed"))[:220]
        detail = f"Connection lost. Retry {retry_number}/{self.retry_policy.max_retries} in {delay:.1f}s — {clean_error}"
        if task_id and self._run_task_exists(task_id):
            existing = self.db.query_one("SELECT progress FROM run_tasks WHERE id = ?", (task_id,))
            progress = max(int((existing or {}).get("progress") or 0), min(92, int(retry_number * 100 / max(1, self.retry_policy.max_retries + 1))))
            self._update_run_task(task_id, status="in_progress", progress=progress, detail=detail)
        if run_id:
            self._merge_run_meta(run_id, {"retries": retry_number, "last_retry": {"attempt": retry_number, "delay_seconds": delay, "error": clean_error, "agent_id": agent.get("id")}})
        event = {
            "run_id": run_id,
            "task_id": task_id,
            "agent_id": agent.get("id"),
            "agent_name": agent.get("name"),
            "attempt": retry_number,
            "max_retries": self.retry_policy.max_retries,
            "delay_seconds": delay,
            "error": clean_error,
            "at": (time.time() + delay),
        }
        self.emit("agent.retry", event)
        if run_id and self.db.query_one("SELECT id FROM runs WHERE id = ?", (run_id,)):
            run = self.get_run(run_id)
            if run.get("room_id"):
                self._session_event(self.get_room(run["room_id"]).get("active_session_id") or "", run["room_id"], "agent.retry", event)

    def _get_cli_session(self, provider_id: str, agent_id: str, room_id: str) -> str:
        row = self.db.query_one("SELECT session_id FROM cli_sessions WHERE provider_id = ? AND agent_id = ? AND room_id = ?", (provider_id, agent_id, room_id))
        return str((row or {}).get("session_id") or "")

    def _save_cli_session(self, provider_id: str, agent_id: str, room_id: str, session_id: str) -> None:
        if not session_id:
            return
        self.db.execute(
            "INSERT INTO cli_sessions (provider_id,agent_id,room_id,session_id,updated_at) VALUES (?,?,?,?,?) ON CONFLICT(provider_id,agent_id,room_id) DO UPDATE SET session_id = excluded.session_id, updated_at = excluded.updated_at",
            (provider_id, agent_id, room_id, session_id, now()),
        )

    def _memory_context(self, project_id: str | None, query: str) -> str:
        if not self.get_setting("memory_mode", True):
            return ""
        try:
            entries = self.list_memory(project_id, include_shared=True) if project_id else self.list_shared_memory()
        except Exception:
            return ""
        if not entries:
            return ""
        words = {word for word in re.findall(r"[\w\u0600-\u06FF]{3,}", (query or "").lower())}

        def score(entry: dict[str, Any]) -> float:
            haystack = (str(entry.get("title") or "") + " " + str(entry.get("content") or "") + " " + " ".join(entry.get("tags") or [])).lower()
            hits = sum(1 for word in words if word in haystack)
            return hits * 2.0 + (0.4 if entry.get("kind") in {"decision", "rule", "preference"} else 0.0) + (0.1 if entry.get("shared") else 0.0)

        ranked = sorted(enumerate(entries), key=lambda pair: (score(pair[1]), -pair[0]), reverse=True)[:4]
        lines = [f"- [{'shared/' if entry.get('shared') else ''}{entry.get('kind', 'note')}] {entry.get('title')}: {str(entry.get('content') or '')[:180]}" for _, entry in ranked]
        return "\n".join(lines)[:900]

    def _attachment_context(self, message: dict[str, Any]) -> str:
        attachments = message.get("attachments") or []
        if not attachments:
            return ""
        blocks: list[str] = []
        text_exts = {".txt", ".md", ".json", ".py", ".ts", ".tsx", ".js", ".jsx", ".css", ".html", ".yml", ".yaml", ".toml", ".csv", ".xml", ".sql", ".log", ".sh", ".ps1", ".env", ".ini", ".cfg"}
        for item in attachments[:6]:
            mime = str(item.get("mime") or "")
            name = str(item.get("name") or "file")
            path = Path(str(item.get("path") or ""))
            text_like = mime.startswith("text/") or mime in {"application/json", "application/xml", "application/javascript"} or path.suffix.lower() in text_exts
            location = f" | local path: {path}" if str(item.get("path") or "") and path.is_file() else ""
            if text_like and path.is_file() and path.stat().st_size <= 300_000:
                try:
                    excerpt = path.read_text(encoding="utf-8", errors="replace")[:1200]
                    blocks.append(f"- {name} ({mime}, {item.get('size', 0)} bytes){location}\n  text excerpt:\n{excerpt}")
                    continue
                except OSError:
                    pass
            blocks.append(f"- {name} ({mime}, {item.get('size', 0)} bytes){location} stored in Studio attachments; use local file or terminal tools to inspect it instead of searching the disk blindly.")
        return "\n".join(blocks)[:4500]

    def _build_room_context(self, agent: dict[str, Any], room: dict[str, Any], project: dict[str, Any] | None, message: dict[str, Any], *, advisory: dict[str, Any] | None = None, prompt_override: str | None = None, peer_context: dict[str, Any] | None = None) -> dict[str, Any]:
        budget = int(os.environ.get("STUDIO_CONTEXT_TOKEN_BUDGET", "2800"))
        history = self.list_messages(room["id"], limit=80)
        exclude = {message["id"]} if message.get("id") else set()
        selection = ctxopt.select_history(history, budget_tokens=budget, exclude_ids=exclude)
        if selection["summary"]:
            self.db.execute(
                "INSERT INTO room_summaries (room_id,summary,message_count,updated_at) VALUES (?,?,?,?) ON CONFLICT(room_id) DO UPDATE SET summary = excluded.summary, message_count = excluded.message_count, updated_at = excluded.updated_at",
                (room["id"], selection["summary"], len(history), now()),
            )
        memory_text = self._memory_context((project or {}).get("id"), message.get("content") or "")
        attachment_text = self._attachment_context(message)
        try:
            reference_data = self.reference_context(agent["id"], (project or {}).get("id"), (message.get("content") or "") + " " + " ".join(str(item.get("name") or "") for item in (message.get("attachments") or [])))
        except Exception:
            reference_data = {"text": "", "source_ids": [], "chunks_used": 0}
        reference_block = str(reference_data.get("text") or "")
        try:
            visual_data = vision_mod.prepare_visuals(message.get("attachments") or [], self.settings.data_dir) if message else {"image_paths": [], "notes": "", "video_frames": 0}
        except Exception:
            visual_data = {"image_paths": [], "notes": "", "video_frames": 0}
        roster_agents = room.get("agents") or [agent]
        roster_names = [item["name"] for item in roster_agents]
        if agent["name"] not in roster_names:
            roster_names.append(agent["name"])
        roster_text = ", ".join(f"{item['name']} ({item.get('role', 'Agent')}, {item.get('engine', '')})" for item in roster_agents)
        values_line = (
            "Core values: truthfulness, compassion and love for people, and respect for the user's faith and beliefs. "
            if self.get_setting("faith_love_layer", True)
            else ""
        )
        system_prompt = (
            f"You are {agent['name']}, a {agent['role']} in NeuroForge Studio. "
            f"{values_line}"
            "NeuroForge advisory analysis is mandatory on every task and is supplied in the user context; use it as evidence, not authority. "
            "Be concise, honest about uncertainty, and never claim actions or files you did not actually inspect. "
            f"Teammates in this room: {roster_text}. "
            "You are a collaborating teammate: when another agent's work is relevant, you may talk to them by adding a separate line "
            "'[[to:Exact Teammate Name]] message'. If you genuinely need the user's answer or a login, add a separate line "
            "'[[ask: question]]' or '[[login: https://url | reason]]'; Studio pauses the run, shows a card to the user and resumes after they respond. "
            f"{reply_style.SYSTEM_STYLE_INSTRUCTION}"
        )
        header = f"[Room: {room['name']} | Project: {project['name'] if project else 'none'} | Path: {project['path'] if project else ''}]\n[Teammates: {roster_text}]"
        memory_block = f"\n[Long-term memory]\n{memory_text}" if memory_text else "\n[Long-term memory] none"
        history_lines = []
        if selection["summary"]:
            history_lines.append(selection["summary"])
        history_lines.extend(selection["lines"])
        history_block = "[Recent conversation — compact]\n" + ("\n".join(history_lines) if history_lines else "(no earlier messages)") + "\n[End recent conversation]"
        continuity_lines: list[str] = []
        if selection["summary"]:
            continuity_lines.append(selection["summary"])
        continuity_lines.extend(selection["lines"][-8:])
        continuity_block = (
            "[Conversation memory — stay consistent with earlier turns]\n"
            + ("\n".join(continuity_lines) if continuity_lines else "(no earlier messages)")
            + "\n[End conversation memory]"
        )
        advisory_block = ctxopt.build_neuroforge_prompt_block("plan", str((advisory or {}).get("compact") or ""))
        if prompt_override is not None:
            incoming = prompt_override
        else:
            sender_name = message.get("sender_name") or "You"
            incoming = f"[{sender_name} → {agent['name']} | {message.get('kind', 'message')}]\n{message.get('content', '')}"
            if peer_context and peer_context.get("from") and message.get("kind") == "peer_message":
                incoming = f"[Peer message from {peer_context['from']} → {agent['name']}]\n{message.get('content', '')}"
        attachment_block = f"\n[Attached files]\n{attachment_text}" if attachment_text else ""
        parts = [header + memory_block, history_block]
        if reference_block:
            parts.append(reference_block)
        if advisory_block:
            parts.append(advisory_block)
        parts.append(incoming + attachment_block)
        model_user_prompt = "\n\n".join(part for part in parts if part)
        session_parts = [
            part
            for part in (
                memory_block.strip(),
                continuity_block,
                reply_style.SESSION_STYLE_REMINDER,
                reference_block,
                advisory_block,
                incoming + attachment_block,
            )
            if part
        ]
        cli_session_prompt = "\n\n".join(session_parts) or incoming
        prompt_tokens = ctxopt.estimate_tokens(system_prompt + "\n" + model_user_prompt)
        metrics = {
            "tokens_estimate": prompt_tokens,
            "history_tokens_estimate": selection["tokens_estimate"],
            "baseline_history_tokens": selection["baseline_tokens_estimate"],
            "compaction_ratio": selection["compaction_ratio"],
            "messages_included": selection["included"],
            "messages_skipped": selection["skipped"],
            "memory_included": bool(memory_text),
            "references_used": int(reference_data.get("chunks_used") or 0),
            "reference_sources": reference_data.get("source_ids") or [],
            "attachments_included": len(message.get("attachments") or []),
            "visual_files": len(visual_data.get("image_paths") or []),
            "video_frames": int(visual_data.get("video_frames") or 0),
            "prefix_cache_friendly": True,
        }
        return {
            "system_prompt": system_prompt,
            "model_user_prompt": model_user_prompt,
            "cli_prompt": f"{system_prompt}\n\n{model_user_prompt}",
            "cli_session_prompt": cli_session_prompt,
            "roster_names": roster_names,
            "metrics": metrics,
            "selection": selection,
            "visuals": visual_data,
        }

    def _run_advisory_for_turn(self, run_id: str, task_id: str, project: dict[str, Any], message: dict[str, Any]) -> dict[str, Any]:
        request_text = str(message.get("content") or "Inspect this project.")
        key = ctxopt.cache_key_for_advisory(project["path"], request_text)
        self._update_run_task(task_id, status="in_progress", progress=20, detail="Running real NeuroForge plan (read-only)")
        cached_entry = None
        with self._advisory_lock:
            cached_entry = self._advisory_cache.get(key)
            if cached_entry and time.time() - cached_entry.get("at", 0) > 600:
                cached_entry = None
        if cached_entry:
            result = cached_entry["result"]
            cached = True
        else:
            result = self.bridge.plan(project["path"], request_text)
            cached = False
            if isinstance(result.get("data"), dict):
                with self._advisory_lock:
                    self._advisory_cache[key] = {"at": time.time(), "result": result}
                    while len(self._advisory_cache) > 64:
                        self._advisory_cache.popitem(last=False)
        data = result.get("data") if isinstance(result.get("data"), dict) else None
        if not data:
            error = (result.get("stderr") or result.get("parse_error") or "NeuroForge plan returned no JSON")[:600]
            self._update_run_task(task_id, status="failed", progress=100, detail="NeuroForge advisory failed", result=error)
            return {"ok": False, "compact": "", "mode": "", "gate": "INCOMPLETE", "cached": cached, "error": error, "duration_ms": result.get("duration_ms")}
        compact = ctxopt.compact_plan(data)
        mode = str(data.get("mode") or "unknown")
        gate = str((data.get("gate") or {}).get("status") or "INCOMPLETE")
        self._update_run_task(task_id, status="done", progress=100, detail=f"NeuroForge advisory ready (mode={mode}, gate={gate}{', cached' if cached else ''})", result=compact[:500])
        return {"ok": True, "compact": compact, "mode": mode, "gate": gate, "cached": cached, "duration_ms": result.get("duration_ms"), "exit_code": result.get("exit_code"), "data": data}

    def _record_usage(self, provider_id: str, model: str, usage: dict[str, Any], cache_hit_tokens: int = 0, *, source: str = "provider") -> None:
        if not usage:
            return
        input_tokens = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
        output_tokens = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
        cached = int(cache_hit_tokens or usage.get("prompt_cache_hit_tokens") or usage.get("cached_tokens") or 0)
        if input_tokens <= 0 and output_tokens <= 0:
            return
        self.db.execute(
            "INSERT INTO provider_usage (provider_id,model,input_tokens,output_tokens,cached_tokens,source,created_at) VALUES (?,?,?,?,?,?,?)",
            (provider_id, model or "", input_tokens, output_tokens, cached, source, now()),
        )
        self.emit("usage.changed", {"provider_id": provider_id})

    def usage_summary(self, provider_id: str | None = None) -> dict[str, Any]:
        clauses = "WHERE provider_id = ?" if provider_id else ""
        params: tuple[Any, ...] = (provider_id,) if provider_id else ()
        rows = self.db.query(
            f"SELECT provider_id, COALESCE(SUM(input_tokens),0) AS input_tokens, COALESCE(SUM(output_tokens),0) AS output_tokens, COALESCE(SUM(cached_tokens),0) AS cached_tokens, COUNT(*) AS requests, MAX(created_at) AS last_used_at FROM provider_usage {clauses} GROUP BY provider_id",
            params,
        )
        names = {provider["id"]: provider["name"] for provider in self.list_providers()}
        providers = [
            {
                "provider_id": row["provider_id"],
                "provider_name": names.get(row["provider_id"], row["provider_id"]),
                "input_tokens": int(row["input_tokens"]),
                "output_tokens": int(row["output_tokens"]),
                "total_tokens": int(row["input_tokens"]) + int(row["output_tokens"]),
                "cached_tokens": int(row["cached_tokens"]),
                "requests": int(row["requests"]),
                "last_used_at": row["last_used_at"],
            }
            for row in rows
        ]
        total_input = sum(item["input_tokens"] for item in providers)
        total_output = sum(item["output_tokens"] for item in providers)
        return {
            "providers": providers,
            "input_tokens": total_input,
            "output_tokens": total_output,
            "total_tokens": total_input + total_output,
            "cached_tokens": sum(item["cached_tokens"] for item in providers),
            "subscription": self._opencode_subscription_usage(),
            "note": "Token usage is observed from provider responses or estimated for CLI engines. Subscription quotas are shown only when the connected CLI reports them.",
        }

    def _opencode_subscription_usage(self) -> dict[str, Any] | None:
        provider = next((item for item in self.list_providers() if item["kind"] == "opencode"), None)
        if not provider:
            return None
        now_ts = time.time()
        cached = getattr(self, "_subscription_cache", None)
        if cached and now_ts - cached.get("at", 0) < 60:
            return cached.get("value")
        executable = cli_agents.resolve_executable(provider)
        value: dict[str, Any] | None = None
        if executable:
            try:
                completed = subprocess.run([executable, "stats", "--days", "30", "--json"], capture_output=True, timeout=12, env=os.environ.copy())
                raw = completed.stdout.decode("utf-8", errors="replace").strip()
                parsed = json.loads(raw) if raw.startswith("{") else None
                if isinstance(parsed, dict):
                    value = self._compact_opencode_stats(parsed)
            except Exception:
                value = None
        self._subscription_cache = {"at": now_ts, "value": value}
        return value

    @staticmethod
    def _compact_opencode_stats(parsed: dict[str, Any]) -> dict[str, Any]:
        result: dict[str, Any] = {"source": "opencode stats --days 30 --json"}
        totals: dict[str, Any] = {}
        for key in ("totals", "summary", "overview", "totals_by_model", "cost", "tokens"):
            if key in parsed:
                totals[key] = parsed[key]
        if not totals:
            totals = {key: parsed[key] for key in list(parsed)[:8]}
        # Keep values JSON-safe and compact.
        text = json.dumps(totals, ensure_ascii=False)
        result["data"] = json.loads(text[:4000]) if len(text) <= 4000 else {"truncated": text[:4000]}
        return result

    def context_usage(self, *, room_id: str | None = None, provider_id: str | None = None, model: str | None = None) -> dict[str, Any]:
        used_tokens = 0
        selection_meta: dict[str, Any] = {}
        if room_id:
            try:
                messages = self.list_messages(room_id, limit=80)
                selection = ctxopt.select_history(messages, budget_tokens=int(os.environ.get("STUDIO_CONTEXT_TOKEN_BUDGET", "1400")))
                used_tokens = int(selection["tokens_estimate"]) + 700
                selection_meta = {"messages_included": selection["included"], "compaction_ratio": selection["compaction_ratio"]}
            except Exception:
                used_tokens = 0
        provider = None
        if provider_id:
            try:
                provider = self.get_provider(provider_id)
            except Exception:
                provider = None
        if provider is None and model and str(model).startswith(("opencode/", "opencode-go/")):
            provider = next((item for item in self.list_providers() if item["kind"] == "opencode"), None)
        chosen_model = str(model or (provider or {}).get("config", {}).get("default_model") or "")
        catalog = ((provider or {}).get("config") or {}).get("model_catalog") or {}
        entry = catalog.get(chosen_model) if isinstance(catalog, dict) else None
        window = None
        if isinstance(entry, dict):
            window = entry.get("context_limit")
        if not window:
            window = KNOWN_MODEL_CONTEXT.get(chosen_model) or (200000 if chosen_model.startswith(("opencode/", "opencode-go/")) else 128000)
        window = int(window)
        return {
            "used_tokens": used_tokens,
            "context_window": window,
            "percent": round(min(100.0, 100.0 * used_tokens / max(1, window)), 1),
            "model": chosen_model,
            "provider_id": (provider or {}).get("id") or "",
            "provider_name": (provider or {}).get("name") or "",
            "estimated": True,
            "context_tokens_budget": int(os.environ.get("STUDIO_CONTEXT_TOKEN_BUDGET", "1400")),
            "selection": selection_meta,
            "usage": self.usage_summary(provider_id=(provider or {}).get("id")),
        }
