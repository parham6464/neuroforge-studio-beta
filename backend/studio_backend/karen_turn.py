"""Model-driven turn planner for Karen (the AI-first control plane).

Karen's model decides what a turn does: run app actions, ask one clarifying question, answer directly, work
solo with tools, or delegate to a team. This module is pure: it builds the planner prompt from a state
snapshot and parses the model's JSON reply. The store validates the decision against the action catalog and
the real app state, executes it through the existing executor, and falls back to the deterministic planner
when no model answers.
"""

from __future__ import annotations

import json
from typing import Any

from . import app_action_catalog as actions_catalog
from . import prompt_enhance

PLANNER_MARKER = "KAREN_TURN_PLANNER"
MODES = ("actions", "ask", "answer", "work", "team")
MAX_ACTIONS = 8
MAX_TEAM = 12

SYSTEM_PROMPT = f"""[{PLANNER_MARKER}] You are the decision layer of Karen, NeuroForge Studio Beta's user-facing Super Agent.
The app is your tool belt: you decide what happens this turn, the app validates and executes it.

Return ONLY one JSON object, no markdown, no code fence, no explanation:
{{"mode": "actions|ask|answer|work|team", "reply": "", "question": "", "actions": [{{"action": "catalog.name", "args": {{}}, "title": ""}}], "team": {{"agents": [], "brief": "", "tasks": {{}}}}, "project_id": ""}}

Modes
- "actions": the user asks to change something INSIDE the app (create/rename/edit/delete a project, room, agent, task, memory, schedule, env key, settings; stop a run; send a message; open a page). Put the operations in "actions" with exact ids from the state. "reply" is one short sentence.
- "ask": one detail is missing (for example the name of a new project). Put ONE short question in "question" in the user's language. Never invent a name, path or id.
- "answer": a question, a complaint, a status question or small talk that needs no app change and no project work. "reply" is the complete answer.
- "work": real work on a project (code, files, analysis, debugging) that you do yourself with tools. "reply" says what you will do. Set "project_id" to the project the work belongs to.
- "team": real project work that should be split between specialist agents. "team.agents" lists agent names or ids from the state, "team.brief" says what the team must deliver, "team.tasks" may map an agent name to its specific task. Set "project_id".

Hard rules
- Renaming, editing, listing, deleting or stopping something in the app is NEVER "work" or "team"; it is "actions" (or "ask" when the target is unclear).
- A question about why or how something happened is "answer", never "team".
- Use "team" only when the user asks for the team / all agents / a professional team, or when the work clearly needs several specialties. Never add agents for a rename or a one-line edit.
- project.create: "name" is the real name the user asked for. A drive or folder belongs in "drive_root" (for example "D:\\\\") or "path", never in "name". If the user gave no name, use "ask". project.create is ONLY allowed when state.can_create_project is true (Karen's own personal chat). In any project room NEVER use project.create: say briefly that a new project can only be created in Karen's personal chat.
- project_chats in the state is the latest conversation of the project rooms; use it to know what agents and the user discussed there even when the user talks to you in your personal chat.
- project.update: "project_id" must be an existing project id from the state and "name" is the new name.
- When the message ends with "— پاسخ من: X", X is the user's answer to the question in "pending_question"; combine it with the original request and decide again. An unexpected answer is still an answer: interpret it, do not reject it.
- Never claim in "reply" that something was done; the app reports the real result of each action.
- Answer in the user's language.

ACTION CATALOG:
"""

_ANSWER_FALLBACK = {
    "fa": "متوجه شدم. اگر کاری در برنامه یا پروژه لازم است بگو تا انجام بدهم.",
    "en": "Understood. Tell me what you want done in the app or the project.",
}


def build_prompt(state: dict[str, Any], message: str, language: str = "fa") -> tuple[str, str]:
    """Return (system, user) prompts for the turn planner."""
    system = SYSTEM_PROMPT + actions_catalog.catalog_text()
    payload = {
        "language": language,
        "current_room": state.get("current_room") or {},
        "current_project_id": state.get("current_project_id") or "",
        "can_create_project": bool(state.get("can_create_project")),
        "projects": state.get("projects") or [],
        "agents": state.get("agents") or [],
        "rooms": state.get("rooms") or [],
        "recent_conversation": state.get("recent_conversation") or [],
        "project_chats": state.get("project_chats") or [],
        "pending_question": state.get("pending_question"),
        "answered_questions": state.get("answered_questions") or [],
    }
    user = f"Current Studio state:\n{json.dumps(payload, ensure_ascii=False)}\n\nUser message:\n{str(message or '').strip()}"
    return system, user


def _clean_text(value: Any, limit: int) -> str:
    return str(value or "").strip()[:limit]


def parse_reply(text: str) -> dict[str, Any] | None:
    """Parse the model's JSON decision. Returns None when it cannot be trusted."""
    data = prompt_enhance._scan_json_object(str(text or ""))
    if not isinstance(data, dict):
        return None
    raw_actions = data.get("actions")
    if not isinstance(raw_actions, list):
        raw_actions = [data] if data.get("action") else []
    actions = actions_catalog.filter_actions(raw_actions, limit=MAX_ACTIONS)
    question = _clean_text(data.get("question"), 600)
    reply = _clean_text(data.get("reply"), 4000)
    team_raw = data.get("team") if isinstance(data.get("team"), dict) else {}
    team_agents = [str(item).strip() for item in (team_raw.get("agents") or []) if str(item).strip()][:MAX_TEAM]
    team_tasks = {str(key).strip(): _clean_text(value, 400) for key, value in (team_raw.get("tasks") or {}).items() if str(key).strip()} if isinstance(team_raw.get("tasks"), dict) else {}
    mode = str(data.get("mode") or "").strip().lower()
    if mode not in MODES:
        if actions:
            mode = "actions"
        elif question:
            mode = "ask"
        elif team_agents:
            mode = "team"
        else:
            mode = "answer"
    if mode == "actions" and not actions:
        return None
    if mode == "ask" and not question:
        return None
    if mode == "team" and not team_agents:
        mode = "work"
    if mode == "answer" and not reply:
        return None
    return {
        "mode": mode,
        "reply": reply,
        "question": question,
        "actions": actions,
        "team": {"agents": team_agents, "brief": _clean_text(team_raw.get("brief"), 1200), "tasks": team_tasks},
        "project_id": _clean_text(data.get("project_id"), 80),
    }


def answer_fallback(language: str) -> str:
    return _ANSWER_FALLBACK.get("en" if language == "en" else "fa", _ANSWER_FALLBACK["fa"])
