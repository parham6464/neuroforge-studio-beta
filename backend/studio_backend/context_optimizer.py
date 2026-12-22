"""Token-lean, cache-friendly context construction for Studio agents.

Techniques are independently implemented from ideas documented by DeepSeek
Harness (MIT): durable compact summaries, bounded history, stable prompt
prefixes for provider prefix caching, session reuse for CLI engines and
deterministic evidence extraction instead of spending model tokens.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

PEER_LINE_RE = re.compile(
    r"^\s*(?:\[\[\s*to\s*:\s*([^\]|]+?)\s*\]\]|(?:PEER|TO)\s*:\s*([^|:]+?)\s*(?:::|\|))\s*(.+?)\s*$",
    re.IGNORECASE,
)
MENTION_RE = re.compile(r"^\s*@([^\s:،,]+)\s*[:：]\s*(.+)$")


def estimate_tokens(text: str | None) -> int:
    """Cheap multilingual token estimate (no tokenizer dependency)."""
    if not text:
        return 0
    sample = str(text)
    ascii_chars = sum(1 for ch in sample if ord(ch) < 128)
    other_chars = len(sample) - ascii_chars
    return max(1, int(ascii_chars / 4.0 + other_chars / 1.6))


def fingerprint(*parts: Any) -> str:
    digest = hashlib.sha256()
    for part in parts:
        digest.update(str(part).encode("utf-8", "replace"))
        digest.update(b"\x1f")
    return digest.hexdigest()[:24]


def _one_line(text: str, limit: int = 360) -> str:
    cleaned = re.sub(r"\s+", " ", str(text or "")).strip()
    return cleaned if len(cleaned) <= limit else cleaned[: limit - 1] + "…"


def _item_text(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("title") or value.get("text") or value.get("description") or value.get("name") or "")
    return str(value or "")


def compact_plan(data: dict[str, Any] | None, *, max_chars: int = 1500) -> str:
    """Turn a real NeuroForge plan JSON into a compact advisory block."""
    if not isinstance(data, dict):
        return ""
    blueprint = data.get("blueprint") or data.get("sections") or {}
    intent = data.get("intent") or {}
    gate = data.get("gate") or {}
    steps = []
    for index, step in enumerate((blueprint.get("steps") or [])[:7], start=1):
        if not isinstance(step, dict):
            continue
        title = _one_line(step.get("title") or step.get("name") or "", 100)
        detail = _one_line(step.get("description") or step.get("done_when") or step.get("detail") or "", 170)
        steps.append(f"{index}. {title}" + (f" — {detail}" if detail else ""))
    criteria = [_one_line(_item_text(item), 130) for item in (blueprint.get("acceptance_criteria") or [])[:6] if _item_text(item)]
    risks = [_one_line(_item_text(item), 140) for item in (blueprint.get("risks") or data.get("risks") or [])[:5] if _item_text(item)]
    lines = [
        f"mode={data.get('mode', 'unknown')}; intent={intent.get('mode', 'unknown')}; gate={gate.get('status', 'INCOMPLETE')}",
        "goal=" + _one_line(blueprint.get("goal") or data.get("request") or "", 220),
    ]
    if steps:
        lines.append("steps: " + " | ".join(steps))
    if criteria:
        lines.append("acceptance: " + " | ".join(criteria))
    if risks:
        lines.append("risks: " + " | ".join(risks))
    requirements = []
    for item in (data.get("discovered_requirements") or [])[:8]:
        if isinstance(item, dict):
            label = _one_line(item.get("title") or item.get("requirement") or "", 100)
            coverage = str(item.get("coverage") or item.get("status") or "").strip()
            if label:
                requirements.append(label + (f" [{coverage}]" if coverage else ""))
    if requirements:
        lines.append("requirements: " + " | ".join(requirements))
    summary = (data.get("overview") or {}).get("summary") if isinstance(data.get("overview"), dict) else None
    if summary:
        lines.append("overview=" + _one_line(summary, 200))
    text = "\n".join(lines)
    return text[:max_chars]


def compact_advisory(plan_data: dict[str, Any] | None, analyze_data: dict[str, Any] | None = None, security_data: dict[str, Any] | None = None, *, max_chars: int = 3600) -> str:
    """Build the richer advisory report injected into every model prompt (real runs)."""
    parts: list[str] = []
    sources = []
    if isinstance(plan_data, dict):
        sources.append("plan")
        plan_text = compact_plan(plan_data, max_chars=1800)
        if plan_text:
            parts.append(plan_text)
    if isinstance(analyze_data, dict):
        sources.append("analyze")
        overview = analyze_data.get("overview") or {}
        architecture = analyze_data.get("architecture") or {}
        stack = ", ".join(str(item) for item in (architecture.get("stack") or [])[:10]) or "unknown"
        routes = analyze_data.get("routes") or []
        tests = analyze_data.get("test_files") or []
        parse_errors = overview.get("parse_errors") or []
        lines = [
            f"analyze: files={overview.get('file_count', 0)}; symbols={overview.get('symbol_count', 0)}; edges={overview.get('edge_count', 0)}; routes={len(routes)}; test_files={len(tests)}; stack={stack}",
        ]
        if parse_errors:
            lines.append(f"parse_errors={len(parse_errors)}")
        largest = overview.get("largest_files") or []
        if isinstance(largest, list) and largest:
            names = []
            for item in largest[:5]:
                if isinstance(item, dict):
                    names.append(f"{item.get('file') or item.get('path') or '?'}({item.get('size', 0)}B)")
            if names:
                lines.append("largest_files=" + ", ".join(names))
        if tests:
            sample = [_one_line(_item_text(item), 90) for item in tests[:6]]
            lines.append("tests: " + ", ".join(item for item in sample if item))
        parts.append("\n".join(lines))
    if isinstance(security_data, dict):
        sources.append("security")
        findings = security_data.get("findings") or []
        lines = [f"security: findings={len(findings)}; high_or_critical={security_data.get('high_or_critical', 0)}"]
        for finding in findings[:4]:
            if isinstance(finding, dict):
                location = f"{finding.get('file') or 'n/a'}:{finding.get('line') or '-'}"
                lines.append(f"- [{finding.get('severity', 'unknown')}] {_one_line(finding.get('title') or 'finding', 120)} ({location})")
        parts.append("\n".join(lines))
    if not parts:
        return ""
    header = f"NeuroForge real runs for this prompt: sources={'+'.join(sources)}; full evidence report below."
    text = header + "\n" + "\n\n".join(parts)
    return text[:max_chars]


def summarize_messages(messages: list[dict[str, Any]], *, max_chars: int = 1100, keep_recent: int = 12) -> str:
    """Deterministic extractive summary of older room messages (zero model tokens).

    Keeps user requests/decisions plus the most recent earlier turns, so a long
    conversation does not 'forget' the original task when older messages fall
    outside the recent window.
    """
    older = messages[:-keep_recent] if len(messages) > keep_recent else []
    if not older:
        return ""
    # Decisions, handoffs and peer exchanges carry the most reusable context.
    priority = {"decision", "handoff", "peer_message", "review_request", "evidence"}
    candidates: list[tuple[int, int, str]] = []
    for index, message in enumerate(older):
        sender = message.get("sender_name") or "Unknown"
        recipient = message.get("recipient_id") or "all"
        kind = message.get("kind") or "message"
        snippet = _one_line(message.get("content") or "", 170)
        if not snippet:
            continue
        line = f"- {sender} [{kind}→{recipient}]: {snippet}"
        score = 1
        if kind in priority:
            score = 3
        elif message.get("sender_type") == "user":
            score = 2
        candidates.append((score, index, line))
    chosen: list[tuple[int, str]] = []
    used = 0
    # Highest-value lines first (user requests / decisions / recency), then order chronologically.
    for _score, index, line in sorted(candidates, key=lambda item: (-item[0], -item[1])):
        if used + len(line) > max_chars:
            continue
        chosen.append((index, line))
        used += len(line) + 1
    if not chosen:
        return ""
    chosen.sort(key=lambda pair: pair[0])
    header = f"Summary of {len(older)} earlier message(s) in this room:"
    return header + "\n" + "\n".join(line for _, line in chosen)


def select_history(
    messages: list[dict[str, Any]],
    *,
    budget_tokens: int = 2600,
    keep_recent: int = 12,
    exclude_ids: set[str] | None = None,
    max_item_chars: int = 900,
) -> dict[str, Any]:
    """Select newest messages within a token budget; return summary + lines + metrics."""
    excluded = exclude_ids or set()
    eligible = [message for message in messages if message.get("id") not in excluded]
    summary = summarize_messages(
        eligible,
        max_chars=min(2200, max(700, int(budget_tokens * 0.8))),
        keep_recent=keep_recent,
    )
    recent = eligible[-keep_recent:]
    lines: list[str] = []
    used_tokens = estimate_tokens(summary) if summary else 0
    skipped = 0
    for message in reversed(recent):
        sender = message.get("sender_name") or "Unknown"
        recipient = message.get("recipient_id") or "all"
        kind = message.get("kind") or "message"
        content = _one_line(message.get("content") or "", max_item_chars)
        attachments = message.get("attachments") or []
        attach_note = ""
        if attachments:
            attach_note = " [files: " + ", ".join(f"{a.get('name')} ({a.get('mime')})" for a in attachments[:4]) + "]"
        line = f"{sender} [{kind}→{recipient}]: {content}{attach_note}"
        tokens = estimate_tokens(line)
        if lines and used_tokens + tokens > budget_tokens:
            skipped += 1
            continue
        lines.append(line)
        used_tokens += tokens
    lines.reverse()
    baseline = estimate_tokens("\n".join((m.get("content") or "") for m in eligible))
    return {
        "summary": summary,
        "lines": lines,
        "skipped": skipped,
        "included": len(lines),
        "tokens_estimate": used_tokens,
        "baseline_tokens_estimate": baseline,
        "compaction_ratio": round(1 - (used_tokens / baseline), 3) if baseline else 0.0,
    }


def parse_peer_directives(text: str, roster_names: list[str]) -> tuple[str, list[tuple[str, str]]]:
    """Extract explicit agent-to-agent directives from a model reply.

    Supported syntaxes (one per line)::

        [[to:Reviewer]] Please verify the migration plan.
        PEER: Reviewer :: Please verify the migration plan.
        @Reviewer: Please verify the migration plan.
    """
    directories: list[tuple[str, str]] = []
    public_lines: list[str] = []
    by_lower = {name.lower(): name for name in roster_names if name}
    for line in (text or "").splitlines():
        match = PEER_LINE_RE.match(line)
        target = ""
        body = ""
        if match:
            target = (match.group(1) or match.group(2) or "").strip().strip("@")
            body = (match.group(3) or "").strip()
        else:
            mention = MENTION_RE.match(line)
            if mention:
                target = mention.group(1).strip()
                body = mention.group(2).strip()
        if target and body:
            canonical = by_lower.get(target.lower())
            if canonical:
                directories.append((canonical, body[:1200]))
                continue
        public_lines.append(line)
    cleaned = "\n".join(public_lines).strip()
    return cleaned, directories


def cache_key_for_advisory(project_path: str, request: str) -> str:
    return fingerprint(project_path, request.strip().lower()[:300])


def build_neuroforge_prompt_block(label: str, advisory: str) -> str:
    """Stable prefix block so repeated calls keep a cacheable token prefix."""
    if not advisory:
        return ""
    return (
        f"[NeuroForge {label} advisory | mandatory NeuroForge-assisted context]\n"
        f"{advisory}\n"
        "[End NeuroForge advisory. This is real bundled NeuroForge engine output from fresh runs for this prompt: "
        "use it as primary engineering evidence (acceptance criteria, risks, steps, architecture and security findings). "
        "When your provider has NeuroForge MCP/CLI tools, call them for deeper or updated checks; never invent NeuroForge results.]"
    )
