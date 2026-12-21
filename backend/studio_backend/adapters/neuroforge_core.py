"""Built-in Studio agents backed by the real NeuroForge engine.

These are deterministic tool-using roles, not simulated LLM personas. Every
reply is derived from an executed NeuroForge command and its real JSON output.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .base import AdapterReply

FILE_RE = re.compile(r"[\w./\\-]+\.(?:py|ts|tsx|js|jsx|json|md|yaml|yml|toml|dart|php|go|rs|java|kt|css|html|sql)\b")
TEST_CMD_RE = re.compile(r"test[_-]?cmd\s*[:=]\s*['\"]?([^'\"\n]+)", re.IGNORECASE)
LINT_CMD_RE = re.compile(r"lint[_-]?cmd\s*[:=]\s*['\"]?([^'\"\n]+)", re.IGNORECASE)


def _pick_action(role: str, message: str, kind: str) -> tuple[str, str]:
    lower = (message or "").lower()
    role_lower = (role or "").lower()
    if kind == "review_request":
        return ("security", "Cross-agent security review")
    if any(word in lower for word in ("benchmark", "بنچمارک")):
        return ("benchmark", "Deterministic AI-first benchmark")
    if any(word in lower for word in ("impact", "تاثیر", "تأثیر", "blast radius")):
        return ("impact", "Change impact analysis")
    if any(word in lower for word in ("security", "secret", "امنیت", "آسیب")):
        return ("security", "Security and secret scan")
    if any(word in lower for word in ("deps", "dependency", "dependencies", "وابستگی")):
        return ("deps", "Dependency inventory")
    if any(word in lower for word in ("analyze", "architecture", "inspect", "معماری", "ساختار", "بررسی پروژه")):
        return ("analyze", "Project architecture analysis")
    if any(word in lower for word in ("verify", "تایید", "تأیید")) or TEST_CMD_RE.search(message or ""):
        return ("verify", "Quality Gate verification")
    if any(word in lower for word in ("assist", "contract", " sovereignty", "حاکمیت")):
        return ("assist", "AI-first contract and capability overview")
    if "reviewer" in role_lower:
        return ("security", "Security and secret scan")
    if "scout" in role_lower or "research" in role_lower:
        return ("analyze", "Project architecture analysis")
    return ("plan", "Engineering plan (read-only)")


def _format_plan(data: dict[str, Any]) -> str:
    blueprint = data.get("blueprint") or {}
    intent = data.get("intent") or {}
    gate = data.get("gate") or {}
    lines = [
        f"**NeuroForge plan** - mode `{data.get('mode', 'unknown')}`, intent `{intent.get('mode', 'unknown')}`",
        "",
        f"**Goal:** {blueprint.get('goal', data.get('request', ''))[:500]}",
    ]
    steps = blueprint.get("steps") or []
    if steps:
        lines.append("")
        lines.append("**Advisory steps:**")
        for index, step in enumerate(steps[:6], start=1):
            title = step.get("title") or step.get("name") or f"Step {index}"
            done = step.get("done_when") or step.get("description") or ""
            lines.append(f"{index}. {title}" + (f" - _{done[:140]}_" if done else ""))
    criteria = blueprint.get("acceptance_criteria") or []
    if criteria:
        lines.append("")
        lines.append("**Acceptance criteria:**")
        lines.extend(f"- {item}" for item in criteria[:6])
    lines.append("")
    lines.append(f"**Quality gate:** `{gate.get('status', 'INCOMPLETE')}` - {gate.get('summary', 'no gate evidence yet')}")
    lines.append("")
    lines.append("_NeuroForge pre-analysis is optional advisory evidence. The AI/human retains decision authority._")
    return "\n".join(lines)


def _format_analyze(data: dict[str, Any]) -> str:
    overview = data.get("overview") or {}
    architecture = data.get("architecture") or {}
    routes = data.get("routes") or []
    models = data.get("models") or []
    tests = data.get("test_files") or []
    lines = [
        "**NeuroForge architecture analysis**",
        "",
        f"- Files indexed: **{overview.get('file_count', 0)}**; symbols: **{overview.get('symbol_count', 0)}**; edges: **{overview.get('edge_count', 0)}**",
        f"- Primary language: **{architecture.get('primary_language', 'unknown')}**; stack: {', '.join(architecture.get('stack') or []) or 'not detected'}",
        f"- Routes: **{len(routes)}**; models: **{len(models)}**; test files: **{len(tests)}**",
    ]
    if overview.get("parse_errors"):
        lines.append(f"- Parse errors: **{len(overview['parse_errors'])}**")
    largest = overview.get("largest_files") or []
    if largest:
        lines.append("")
        lines.append("**Largest indexed files:**")
        lines.extend(f"- `{item.get('file')}` ({item.get('size', 0)} bytes)" for item in largest[:5])
    return "\n".join(lines)


def _format_security(data: dict[str, Any]) -> str:
    findings = data.get("findings") or []
    lines = [f"**NeuroForge security scan** - {len(findings)} finding(s), **{data.get('high_or_critical', 0)}** high/critical."]
    if not findings:
        lines.append("")
        lines.append("No secret or static-security findings were reported in scanned source files. Empty scanner output is evidence to evaluate, not proof of absence.")
    for finding in findings[:8]:
        location = f"{finding.get('file') or 'n/a'}:{finding.get('line') or '-'}"
        lines.append(f"- [{finding.get('severity', 'unknown')}] {finding.get('title', 'Finding')} (`{location}`)")
    return "\n".join(lines)


def _format_impact(data: dict[str, Any], files: list[str]) -> str:
    if not files:
        return "Please include a file path for impact analysis, for example: `impact src/app.py`."
    lines = [
        f"**NeuroForge impact analysis** for {', '.join(f'`{item}`' for item in files)}",
        "",
        f"- Risk: **{data.get('risk', 'unknown')}**",
        f"- Direct dependents: {len(data.get('direct_dependents') or [])}; transitive dependents: {len(data.get('transitive_dependents') or [])}",
        f"- Affected tests: {len(data.get('affected_tests') or [])}; affected routes: {len(data.get('affected_routes') or [])}",
        f"- Migration required: `{data.get('migration_required', False)}`",
    ]
    for test in (data.get("affected_tests") or [])[:8]:
        lines.append(f"- Test: `{test}`")
    reasons = data.get("risk_reasons") or []
    if reasons:
        lines.extend(f"- Reason: {reason}" for reason in reasons[:4])
    return "\n".join(lines)


def _format_verify(data: dict[str, Any]) -> str:
    gate = data.get("gate") or {}
    findings = data.get("findings") or []
    failing = [item for item in findings if item.get("severity") in {"critical", "high"}]
    lines = [
        f"**NeuroForge Quality Gate:** `{data.get('status', 'UNKNOWN')}`",
        "",
        f"- Summary: {gate.get('summary', 'n/a')}",
        f"- Findings: {len(findings)} total, {len(failing)} high/critical",
        f"- Evidence file: `{data.get('evidence_file', 'n/a')}`",
    ]
    return "\n".join(lines)


def _format_deps(data: dict[str, Any]) -> str:
    manifests = data.get("manifests") or []
    lines = [
        "**NeuroForge dependency inventory**",
        "",
        f"- Total dependencies: **{data.get('total_dependencies', len(data.get('dependencies') or []))}**",
        f"- Pinned: **{data.get('pinned_dependencies', 'unknown')}**; manifests: {len(manifests)}",
    ]
    if data.get("unresolved_references"):
        lines.append(f"- Unresolved references: {len(data.get('unresolved_references') or [])}")
    for manifest in manifests[:8]:
        lines.append(f"- Manifest: `{manifest}`")
    return "\n".join(lines)


def _format_benchmark(data: dict[str, Any]) -> str:
    lines = ["**NeuroForge AI-First benchmark** (deterministic scripted scope, not a live LLM study)"]
    measured = data.get("measured_improvement")
    if measured is not None:
        lines.append(f"- Measured improvement: `{measured}`")
    metrics = data.get("metrics") or data.get("summary") or {}
    if isinstance(metrics, dict) and metrics:
        for key, value in list(metrics.items())[:8]:
            lines.append(f"- {key}: `{value}`")
    limitations = data.get("limitations") or []
    if limitations:
        lines.append("")
        lines.append("**Limitations:**")
        lines.extend(f"- {item}" for item in limitations[:4])
    return "\n".join(lines)


def _format_assist(data: dict[str, Any]) -> str:
    return "\n".join(
        [
            f"**NeuroForge identity:** {data.get('identity', 'AI-First, NeuroForge-Assisted')}",
            f"- Decision authority: `{data.get('decision_authority', 'AI')}`",
            f"- Role: {data.get('assistance_role', 'optional_advisory_and_oversight')}",
            f"- Principles: {len(data.get('principles') or [])}; optional capabilities: {len(data.get('capabilities') or data.get('catalog') or [])}",
        ]
    )


def respond(*, agent: dict[str, Any], project: dict[str, Any] | None, message: str, kind: str, bridge: Any) -> AdapterReply:
    role = str(agent.get("role") or "Engineer")
    action, label = _pick_action(role, message, kind)
    if not project or not project.get("path") or not Path(project["path"]).is_dir():
        return AdapterReply(
            text=(
                "I am a built-in NeuroForge agent, but this room has no valid project folder on disk. "
                "Open a project folder first so NeuroForge can analyze the real codebase. "
                f"Requested action: `{action}` ({label})."
            ),
            ok=False,
            action=action,
            evidence={"status": "not_executed", "reason": "project folder is missing or invalid"},
        )
    path = str(project["path"])
    files = [match.group(0) for match in FILE_RE.finditer(message or "")]
    evidence: dict[str, Any] = {"action": action, "project": path}
    try:
        if action == "plan":
            result = bridge.plan(path, message or "Inspect this project.")
            data = result.get("data") or {}
            text = _format_plan(data) if data else f"NeuroForge plan failed: {result.get('stderr') or result.get('parse_error') or 'no output'}"
            evidence.update({"duration_ms": result.get("duration_ms"), "exit_code": result.get("exit_code")})
            return AdapterReply(text=text, ok=bool(data), action=action, evidence=evidence)
        if action == "analyze":
            result = bridge.analyze(path)
            data = result.get("data") or {}
            text = _format_analyze(data) if data else f"NeuroForge analyze failed: {result.get('stderr') or result.get('parse_error') or 'no output'}"
            evidence.update({"duration_ms": result.get("duration_ms"), "exit_code": result.get("exit_code")})
            return AdapterReply(text=text, ok=bool(data), action=action, evidence=evidence)
        if action == "security":
            result = bridge.security(path)
            data = result.get("data") or {}
            text = _format_security(data) if data else f"NeuroForge security scan failed: {result.get('stderr') or result.get('parse_error') or 'no output'}"
            evidence.update({"duration_ms": result.get("duration_ms"), "exit_code": result.get("exit_code")})
            return AdapterReply(text=text, ok=bool(data), action=action, evidence=evidence)
        if action == "impact":
            result = bridge.impact(path, files)
            data = result.get("data") or {}
            text = _format_impact(data, files) if data else f"NeuroForge impact analysis failed: {result.get('stderr') or result.get('parse_error') or 'no output'}"
            evidence.update({"duration_ms": result.get("duration_ms"), "exit_code": result.get("exit_code"), "files": files})
            return AdapterReply(text=text, ok=bool(data), action=action, evidence=evidence)
        if action == "verify":
            match_cmd = TEST_CMD_RE.search(message or "")
            match_lint = LINT_CMD_RE.search(message or "")
            if not match_cmd:
                return AdapterReply(
                    text="To run the Quality Gate from chat, include a test command, for example: `verify test_cmd: python -m pytest -q`.",
                    ok=False,
                    action=action,
                    evidence={"status": "not_executed", "reason": "test_cmd not supplied"},
                )
            result = bridge.verify(
                path,
                test_cmd=match_cmd.group(1).strip(),
                lint_cmd=match_lint.group(1).strip() if match_lint else None,
                label="studio-chat",
            )
            data = result.get("data") or {}
            text = _format_verify(data) if data else f"NeuroForge verify failed: {result.get('stderr') or result.get('parse_error') or 'no output'}"
            evidence.update({"duration_ms": result.get("duration_ms"), "exit_code": result.get("exit_code")})
            return AdapterReply(text=text, ok=bool(data), action=action, evidence=evidence)
        if action == "deps":
            result = bridge.deps(path)
            data = result.get("data") or {}
            text = _format_deps(data) if data else f"NeuroForge deps failed: {result.get('stderr') or result.get('parse_error') or 'no output'}"
            evidence.update({"duration_ms": result.get("duration_ms"), "exit_code": result.get("exit_code")})
            return AdapterReply(text=text, ok=bool(data), action=action, evidence=evidence)
        if action == "assist":
            result = bridge.assist(path)
            data = result.get("data") or {}
            text = _format_assist(data) if data else f"NeuroForge assist failed: {result.get('stderr') or result.get('parse_error') or 'no output'}"
            return AdapterReply(text=text, ok=bool(data), action=action, evidence=evidence)
        if action == "benchmark":
            result = bridge.benchmark_ai_first(path, runs=2)
            data = result.get("data") or {}
            text = _format_benchmark(data) if data else f"NeuroForge benchmark failed: {result.get('stderr') or result.get('parse_error') or 'no output'}"
            evidence.update({"duration_ms": result.get("duration_ms"), "exit_code": result.get("exit_code")})
            return AdapterReply(text=text, ok=bool(data), action=action, evidence=evidence)
    except Exception as exc:  # adapter failures must not kill the room
        return AdapterReply(text=f"NeuroForge action `{action}` failed: {type(exc).__name__}: {exc}", ok=False, action=action, evidence=evidence)
    return AdapterReply(text=f"Unsupported action: {action}", ok=False, action=action, evidence=evidence)
