"""Prompt Enhancer support: turn a request into a complete super-prompt.

The enhancer model may ask a few clarifying questions; the main agent's model
answers them from conversation context, then the enhancer writes the final
prompt. Pure parsing/prompt helpers live here so the store can stay focused on
orchestration and usage accounting.
"""

from __future__ import annotations

import json
import re
from typing import Any

ENHANCER_SYSTEM_PROMPT = (
    "You are the Prompt Enhancer for NeuroForge Studio Beta. Your job is to turn the user's raw request into one complete, "
    "unambiguous, high-quality super-prompt that the main AI agent can execute directly. "
    "If critical information is genuinely missing or ambiguous, you may ask up to {max_questions} short clarifying questions first; "
    "otherwise ask none. Respond with ONE JSON object only and nothing else: "
    '{{"questions": ["..."], "enhanced_prompt": "..."}}. '
    "When questions is non-empty, enhanced_prompt may be empty. In the final round, after answers are supplied, "
    "questions must be empty and enhanced_prompt must contain the complete super-prompt. "
    "Preserve every explicit user requirement, exact wording, names, paths, numbers, symbols, language and constraints. "
    "Do not invent facts about the codebase; clearly mark any assumptions. Include concrete deliverables, step-by-step requirements, "
    "constraints, quality checks and how to verify success. Write in the user's language unless the request is clearly English."
)

MAIN_CLARIFY_SYSTEM_PROMPT = (
    "You are the main AI agent. The Prompt Enhancer has a few clarifying questions before work starts. "
    "Answer them briefly and concretely using the user's request and conversation context. "
    "Never invent secrets, file contents or unknown project facts; state a safe, sensible assumption explicitly when needed. "
    "Keep the same language as the user's request and number your answers to match the questions."
)


def build_enhancer_context(
    *,
    agent_name: str,
    agent_role: str,
    project_name: str,
    project_path: str,
    recent_messages: list[dict[str, Any]],
    memory_text: str = "",
    reference_block: str = "",
) -> str:
    lines = [
        f"[Agent] {agent_name} ({agent_role})",
        f"[Project] {project_name or 'none'} | {project_path or 'no folder'}",
    ]
    if recent_messages:
        lines.append("[Recent conversation]")
        for item in recent_messages[-8:]:
            role = "User" if item.get("sender_type") == "user" else "Agent"
            content = re.sub(r"\s+", " ", str(item.get("content") or ""))[:420]
            lines.append(f"- {role}: {content}")
    if memory_text:
        lines.append("[Long-term memory]")
        lines.append(memory_text[:900])
    if reference_block:
        lines.append(reference_block[:2200])
    return "\n".join(lines)


def build_first_user_message(request: str, context_block: str, *, max_questions: int, language: str = "fa") -> str:
    lang_note = "Persian (فارسی)" if language == "fa" else "the user's language"
    return (
        f"User's request:\n{request.strip()}\n\n"
        f"Context:\n{context_block}\n\n"
        f"Decide whether clarifying questions are truly necessary (0 to {max_questions}). "
        f"Write the enhanced_prompt in {lang_note}. Return only the JSON object with keys questions and enhanced_prompt."
    )


def build_final_user_message(request: str, context_block: str, questions: list[str], answers: str, *, language: str = "fa") -> str:
    lang_note = "Persian (فارسی)" if language == "fa" else "the user's language"
    q_lines = "\n".join(f"{index + 1}. {item}" for index, item in enumerate(questions))
    return (
        f"User's request:\n{request.strip()}\n\n"
        f"Context:\n{context_block}\n\n"
        f"Clarifying questions asked:\n{q_lines}\n\n"
        f"Answers from the main agent model:\n{answers.strip()}\n\n"
        "Now return ONLY the final JSON object: {\"questions\": [], \"enhanced_prompt\": \"...\"} with the complete super-prompt in "
        f"{lang_note}. Do not ask more questions and do not call tools."
    )


def _scan_json_object(text: str) -> dict[str, Any] | None:
    raw = str(text or "").strip()
    if not raw:
        return None
    # Direct parse first.
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    # Fenced block.
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, re.DOTALL | re.IGNORECASE)
    candidates = [fenced.group(1)] if fenced else []
    candidates.append(raw)
    decoder = json.JSONDecoder()
    for candidate in candidates:
        for index, char in enumerate(candidate):
            if char != "{":
                continue
            try:
                obj, _end = decoder.raw_decode(candidate, index)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                return obj
    return None


def parse_enhancer_response(text: str, *, max_questions: int = 3) -> dict[str, Any]:
    raw = str(text or "").strip()
    data = _scan_json_object(raw)
    questions: list[str] = []
    enhanced = ""
    if isinstance(data, dict):
        raw_questions = data.get("questions") if isinstance(data.get("questions"), list) else []
        for item in raw_questions:
            if isinstance(item, dict):
                item = item.get("question") or item.get("text") or ""
            clean = re.sub(r"\s+", " ", str(item or "")).strip()
            if clean:
                questions.append(clean[:400])
        enhanced = str(data.get("enhanced_prompt") or data.get("prompt") or data.get("super_prompt") or "").strip()
    elif raw and len(raw) >= 24 and not raw.startswith(("{", "[")):
        # Some CLI models may ignore JSON mode and return the prompt directly.
        enhanced = raw
    questions = questions[: max(1, int(max_questions))]
    if len(enhanced) > 12000:
        enhanced = enhanced[:12000]
    return {"questions": questions, "enhanced_prompt": enhanced, "parsed_json": bool(data)}
