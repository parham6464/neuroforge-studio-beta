"""Catalog of Studio app actions available to the user-facing Karen agent.

The hidden consultant / other background helpers never execute these actions;
only Karen acting on the user's request can. Destructive actions still pause
for the user's explicit approval card, matching the desktop UI's safety.
"""

from __future__ import annotations

import re
from typing import Any

ACTION_CATALOG: list[dict[str, str]] = [
    {"name": "project.create", "args": "name, path?, drive_root?, description?", "description": "Create a project folder (inside the requested drive/folder or Karen's workspace when omitted)."},
    {"name": "env.set", "args": "key, value, project_id?, description?, shared?", "description": "Save an API key or environment variable in the encrypted Env Vault shared with agents (project_id empty = global)."},
    {"name": "env.list", "args": "project_id?", "description": "List saved Env Vault keys (values are never shown)."},
    {"name": "env.delete", "args": "entry_id", "description": "Delete an Env Vault entry (requires approval)."},
    {"name": "project.update", "args": "project_id, name?, description?, category?", "description": "Rename or edit project metadata."},
    {"name": "project.delete", "args": "project_id", "description": "Delete a project registration (requires user approval)."},
    {"name": "room.create", "args": "project_id, name, kind?, category?, description?, agent_ids?", "description": "Create a chat room in a project."},
    {"name": "room.update", "args": "room_id, name?, category?, description?, kind?, auto_dispatch?", "description": "Edit room settings."},
    {"name": "room.delete", "args": "room_id", "description": "Delete a room and its messages (requires approval)."},
    {"name": "room.assign", "args": "room_id, agent_ids[]", "description": "Set which agents are members of a room."},
    {"name": "room.message", "args": "room_id, content, recipient_id?", "description": "Post a user message in a room and dispatch it."},
    {"name": "agent.create", "args": "name, role?, provider_id?, model?, instruction?, consultant?, prompt_enhancer?", "description": "Create a new agent."},
    {"name": "agent.update", "args": "agent_id, name?, role?, provider_id?, model?, config?", "description": "Edit an agent, its model/provider and config (consultant, prompt_enhancer)."},
    {"name": "agent.configure", "args": "agent_id, feature (prompt_enhancer|consultant), enabled, provider_id?, model?, max_tokens?, timeout_seconds?, allow_questions?", "description": "Enable/disable or reconfigure an agent's Prompt Enhancer or silent consultant."},
    {"name": "agent.action", "args": "agent_id, action (start|resume|pause|stop)", "description": "Control an agent's work state."},
    {"name": "agent.delete", "args": "agent_id", "description": "Delete a custom agent (requires approval; Karen/internal agents cannot be deleted)."},
    {"name": "provider.connect", "args": "name, kind, base_url?, api_key?, models?, model?, use_for_self?", "description": "Connect a model provider (OpenAI-compatible, Z.AI, Ollama, OpenCode, Claude Code, Codex)."},
    {"name": "provider.test", "args": "provider_id", "description": "Test a provider and refresh its model list."},
    {"name": "provider.update", "args": "provider_id, name?, base_url?, enabled?, config?", "description": "Edit provider settings."},
    {"name": "provider.delete", "args": "provider_id", "description": "Remove a provider (requires approval)."},
    {"name": "task.create", "args": "project_id, title, description?, status?, priority?, owner_agent_id?, evidence?", "description": "Add a card to the project task board."},
    {"name": "task.update", "args": "task_id, title?, description?, status?, priority?, owner_agent_id?, evidence?", "description": "Update a task-board card."},
    {"name": "task.delete", "args": "task_id", "description": "Delete a task-board card (requires approval)."},
    {"name": "memory.add", "args": "project_id?, title, content, kind?", "description": "Save a project or shared long-term memory."},
    {"name": "memory.delete", "args": "entry_id", "description": "Delete a memory entry (requires approval)."},
    {"name": "settings.get", "args": "", "description": "Read Studio settings."},
    {"name": "settings.update", "args": "memory_mode?, faith_love_layer?, workspace_root?, infinity_interval?, infinity_use_model?", "description": "Update Studio settings."},
    {"name": "reference.add_folder", "args": "path, title?, project_id?, agent_id?", "description": "Index a local folder or source repository as automatic learning reference."},
    {"name": "reference.add_file", "args": "path, title?, project_id?, agent_id?", "description": "Index a local document/source file as learning reference."},
    {"name": "reference.list", "args": "project_id?, agent_id?", "description": "List learned references."},
    {"name": "reference.reindex", "args": "source_id", "description": "Re-index a reference."},
    {"name": "reference.delete", "args": "source_id", "description": "Delete a reference (requires approval)."},
    {"name": "infinity.start", "args": "project_id, use_model?", "description": "Start Infinity Learning idea loop for a project."},
    {"name": "infinity.pause", "args": "project_id", "description": "Pause Infinity Learning keeping ideas."},
    {"name": "infinity.resume", "args": "project_id", "description": "Resume Infinity Learning."},
    {"name": "infinity.stop", "args": "project_id", "description": "Stop Infinity Learning and write its report."},
    {"name": "infinity.status", "args": "project_id", "description": "Show Infinity Learning status and latest ideas."},
    {"name": "goal.start", "args": "project_id, goal, acceptance_criteria?, verify_command?, max_runtime_seconds?, cooldown_seconds?, agent_id?, room_id?", "description": "Start relentless Goal Mode: keep working/testing across attempts until the goal is achieved, blocked or stopped."},
    {"name": "goal.pause", "args": "project_id", "description": "Pause the Goal Mode run keeping attempts."},
    {"name": "goal.resume", "args": "project_id, max_runtime_seconds?", "description": "Resume a paused/stopped/blocked Goal Mode run."},
    {"name": "goal.stop", "args": "project_id", "description": "Stop Goal Mode and write an honest report."},
    {"name": "goal.status", "args": "project_id", "description": "Show Goal Mode status, attempts and evidence."},
    {"name": "schedule.create", "args": "prompt, project_id, name?, schedule_kind (interval|daily|weekly|cron), interval_seconds?, time_of_day?, weekdays?, cron_expr?, agent_id?, room_id?", "description": "Create a recurring Cron Job."},
    {"name": "schedule.list", "args": "project_id?", "description": "List scheduled jobs."},
    {"name": "schedule.update", "args": "job_id, ...fields", "description": "Edit a scheduled job."},
    {"name": "schedule.pause", "args": "job_id", "description": "Disable a scheduled job."},
    {"name": "schedule.resume", "args": "job_id", "description": "Re-enable a scheduled job."},
    {"name": "schedule.run", "args": "job_id", "description": "Run a scheduled job immediately."},
    {"name": "schedule.delete", "args": "job_id", "description": "Delete a scheduled job (requires approval)."},
    {"name": "run.cancel_active", "args": "room_id?, project_id?, run_id?", "description": "Stop the active run in a room/project or by id."},
    {"name": "run.list", "args": "room_id?, project_id?", "description": "List recent runs with todos and status."},
    {"name": "message.send", "args": "target_type (agent|room), target_id, content", "description": "Send a message to an agent or room."},
    {"name": "browser.open", "args": "url", "description": "Open a URL in Studio's built-in browser."},
    {"name": "system.run_command", "args": "command, project_id?", "description": "Request approval to run a terminal command."},
]

ACTION_NAMES = frozenset(item["name"] for item in ACTION_CATALOG)

_DRIVE_ANSWER_RE = re.compile(
    r"(?:^|\s)(?:تو|توی|در|روی|رو|به)?\s*(?:درایو|دیسک)\s*([A-Za-z])(?:\s|$)|(?:^|\s)([A-Za-z]):(?:[\\/]|\s|$)",
    re.IGNORECASE,
)
_NAME_STOP_RE = re.compile(
    r"(?:^|\s)(?:بساز|بسازیم|بزن|بزنیم|ایجاد|درست\s*کن|درایو|دیسک|پروژه|جدید)(?:\s|$)",
    re.IGNORECASE,
)
_NAME_VERB_RE = re.compile(
    r"(?:^|\s)(?:بساز|بسازیم|بزن|بزنیم|ایجاد|درست\s*کن|راه\s*اندازی|راه‌اندازی|شروع|کن|کنم|کنیم)(?:\s|$)",
    re.IGNORECASE,
)
_GENERIC_NAMES = {
    "site", "website", "web site", "web app", "app", "application", "software", "project", "new project", "my project", "workspace",
    "پروژه", "پروژه جدید", "پروژهٔ جدید", "سایت", "سایت اختصاصی", "اپ", "اپلیکیشن", "برنامه", "نرم افزار", "نرم‌افزار", "ورک اسپیس",
}


def _looks_like_location(value: str) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    if re.fullmatch(r"[A-Za-z]:[\\/]?[\w\-./\\ ]*", text):
        return True
    return bool(_DRIVE_ANSWER_RE.search(text))


def _is_real_name(value: str) -> bool:
    """A project name is a real name, not a location, a verb phrase or a generic word."""
    text = str(value or "").strip()
    if len(text) < 2:
        return False
    if _looks_like_location(text) or _NAME_STOP_RE.search(text) or _NAME_VERB_RE.search(text):
        return False
    return text.lower() not in _GENERIC_NAMES


def sanitize_args(name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Model-planned project.create must never turn a location answer or a phrase into the project name."""
    if name != "project.create" or not isinstance(args, dict):
        return args
    clean = dict(args)
    raw_name = str(clean.get("name") or "").strip()
    if raw_name and not _is_real_name(raw_name):
        if _looks_like_location(raw_name) and not str(clean.get("drive_root") or "").strip() and not str(clean.get("path") or "").strip():
            match = _DRIVE_ANSWER_RE.search(raw_name)
            letter = next((group for group in match.groups() if group), "") if match else ""
            if letter:
                clean["drive_root"] = f"{letter.upper()}:\\"
            elif re.fullmatch(r"[A-Za-z]:[\\/]?[\w\-./\\ ]*", raw_name):
                clean["path"] = raw_name
        clean["name"] = ""
    return clean


def catalog_text() -> str:
    lines = []
    for item in ACTION_CATALOG:
        args = f" args: {item['args']}" if item["args"] else ""
        lines.append(f"- {item['name']}{args} — {item['description']}")
    return "\n".join(lines)


def action_spec(name: str) -> dict[str, str] | None:
    return next((item for item in ACTION_CATALOG if item["name"] == name), None)


def filter_actions(raw: Any, *, limit: int = 6) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    result: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = str(item.get("action") or item.get("name") or "").strip()
        if name not in ACTION_NAMES:
            continue
        args = item.get("args") if isinstance(item.get("args"), dict) else {}
        title = str(item.get("title") or "").strip()[:160]
        result.append({"action": name, "args": sanitize_args(name, args), "title": title})
        if len(result) >= limit:
            break
    return result
