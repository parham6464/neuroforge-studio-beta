"""Automatic team delegation planning for NeuroForge Studio.

Karen (the super agent) can distribute a substantial work request across the
project's specialist agents instead of doing every part alone. This module is
pure and deterministic: it scores each agent profile against the request,
selects a small diverse team, and writes a focused brief for each specialist.
"""

from __future__ import annotations

import re
from typing import Any

MAX_WORKERS_DEFAULT = 3

_PROFILES: dict[str, dict[str, Any]] = {
    "ui": {
        "label_fa": "طراحی رابط و تجربهٔ کاربری",
        "label_en": "UI/UX design",
        "slice": "Design the user experience, layout, visual hierarchy, colors/typography, responsive behavior and component structure. Provide concrete design decisions or implement styles when the project uses shared frontend files.",
        "keywords": ["ui", "ux", "طراحی رابط", "طراحی ui", "طراح", "وایرفریم", "wireframe", "figma", "رنگ", "پالت", "تایپوگرافی", "قالب", "دیزاین", "استایل", "ریسپانسیو", "موبایل", "دارک", "لایت", "تم", "انیمیشن", "avatar", "آواتار"],
    },
    "architecture": {
        "label_fa": "معماری و طراحی فنی",
        "label_en": "architecture & technical design",
        "slice": "Own the technical architecture: data model, module boundaries, API contracts, security boundaries, technology choices and trade-offs. Check how the existing project is structured and give decisions the other specialists can implement.",
        "keywords": ["معماری", "معمار", "ساختار", "دیتابیس", "مدل داده", "schema", "اسکیمای", "قرارداد api", "api contract", "microservice", "مقیاس", "scale", "architecture", "architect", "زیرساخت", "پشته", "stack", "الگو", "الگوی طراحی"],
    },
    "frontend": {
        "label_fa": "پیاده‌سازی فرانت‌اند",
        "label_en": "frontend implementation",
        "slice": "Implement the frontend parts: pages, components, client-side state, forms, responsiveness, accessibility and interaction polish. Reuse the project's existing UI patterns and verify the build.",
        "keywords": ["frontend", "فرانت", "فرانت‌اند", "react", "vue", "svelte", "html", "css", "javascript", "typescript", "tailwind", "vite", "کامپوننت", "صفحه", "فرم", "مرورگر", "browser", "رابط کاربری", "ui implementation", "next.js", "nextjs"],
    },
    "backend": {
        "label_fa": "پیاده‌سازی بک‌اند و API",
        "label_en": "backend & API implementation",
        "slice": "Implement the backend parts: server routes/APIs, data models and migrations, business logic, validation, authentication/authorization and integration with services. Run the relevant backend checks or tests.",
        "keywords": ["backend", "بک‌اند", "بک اند", "django", "fastapi", "flask", "python", "node", "express", "laravel", "php", "sql", "sqlite", "postgres", "mysql", "دیتابیس", "api", "endpoint", "روت", "route", "مدل", "migration", "مهاجرت", "auth", "login", "ورود", "ثبت‌نام", "session", "redis", "celery", "webhook", "سرور"],
    },
    "qa": {
        "label_fa": "تست و تضمین کیفیت",
        "label_en": "testing & QA",
        "slice": "Own verification: identify what must be tested, add or update automated tests for the risky behavior, run the relevant test commands, and report exact pass/fail results and any regressions or gaps.",
        "keywords": ["تست", "تست‌ها", "تستها", "آزمون", "pytest", "unittest", "vitest", "jest", "playwright", "cypress", "qa", "quality", "کیفیت", "تأیید", "verify", "verification", "باگ", "bug", "regression", "رگرسیون", "lint", "build check"],
    },
    "security": {
        "label_fa": "امنیت و بازبینی کد",
        "label_en": "security & code review",
        "slice": "Review and harden security and code quality: input validation, authentication/authorization, secret handling, injection/XSS/CSRF risks, unsafe defaults and permission boundaries. Apply focused fixes and report residual risks.",
        "keywords": ["امنیت", "security", "vulnerab", "آسیب", "xss", "csrf", "injection", "تزریق", "auth", "احراز", "رمز", "password", "secret", "کلید", "token", "توکن", "permission", "دسترسی", "privacy", "حریم", "review", "بازبینی", "بازبین", "code review", "audit", "ممیزی"],
    },
    "devops": {
        "label_fa": "استقرار و زیرساخت",
        "label_en": "DevOps & deployment",
        "slice": "Handle environment, build and deployment concerns: scripts, CI/CD, containers, hosting/server configuration, environment variables, backups, logging and monitoring. Verify the commands you add.",
        "keywords": ["deploy", "استقرار", "دیپلوی", "docker", "kubernetes", "k8s", "ci/cd", "ci", "github actions", "nginx", "server", "vps", "host", "هاست", "cpanel", "domain", "دامنه", "ssl", "https", "backup", "پشتیبان", "monitor", "پایش", "log", "لاگ", "devops", "release", "انتشار", "pipeline"],
    },
    "product": {
        "label_fa": "مدیریت محصول و نیازها",
        "label_en": "product management",
        "slice": "Clarify product requirements: target user, core user stories, acceptance criteria, priorities, edge cases and what should be out of scope for this iteration.",
        "keywords": ["prd", "نیاز", "نیازها", "کاربر", "محصول", "product", "user story", "پرسونا", "persona", "roadmap", "بازار", "رقبا", "feature", "ویژگی", "استراتژی", "اولویت", "acceptance criteria", "معیار پذیرش"],
    },
    "manager": {
        "label_fa": "هماهنگی و برنامه‌ریزی",
        "label_en": "coordination & planning",
        "slice": "Help plan and coordinate: break the work into milestones, spot dependencies and risks, and keep the plan realistic. Do not edit files assigned to other specialists.",
        "keywords": ["برنامه‌ریزی", "زمان‌بندی", "تقسیم کار", "هماهنگی", "مدیریت پروژه", "milestone", "project plan", "مایلستون", "تحویل", "گزارش پیشرفت", "manage", "coordinator", "manager"],
    },
}

_ROLE_PROFILE_HINTS: list[tuple[str, tuple[str, ...]]] = [
    ("security", ("security", "امنیت", "reviewer", "بازبین", "code review")),
    ("qa", ("qa", "quality", "tester", "تست", "آزمون")),
    ("devops", ("devops", "deployment", "استقرار", "زیرساخت", "ops")),
    ("product", ("product", "محصول", "prd")),
    ("architecture", ("architect", "معمار", "architecture")),
    ("ui", ("ui/ux", "designer", "طراح", "ui ", " ux", "design")),
    ("backend", ("backend", "back-end", "بک‌اند", "بک اند", "server", "api developer")),
    ("frontend", ("frontend", "front-end", "فرانت", "ui developer", "react")),
    ("manager", ("manager", "مدیر", "coordinator")),
]

_WORK_VERB_RE = re.compile(
    r"(?:بساز|درست\s*کن|درستش\s*کن|پیاده(?:\u200c|\s)*سازی|پیاده\s*کن|طراحی(?:\s*کن)?|رفع|رفع\s*کن|اضافه(?:\s*کن)?|تغییر|ویرایش|بنویس|بازنویسی|تست(?:\u200c|ها|ها)?(?:\s*کن|\s*بگیر)?|بررسی|تحلیل|بهینه|دیپلوی|استقرار|مهاجرت|راه(?:\u200c|\s)*اندازی|پیکربندی|تنظیم|اصلاح|کامل\s*کن|ارتقا|بازبینی|پاکسازی|پاک\s*کن|حذف\s*کن|"
    r"\b(?:build|implement|create|fix|repair|add|update|change|edit|write|refactor|test|verify|review|analy[sz]e|design|redesign|improve|optimi[sz]e|migrate|deploy|configure|setup|set\s+up|debug|integrate|upgrade|clean|remove|delete|finish|complete|research|plan|architect)\b)",
    re.IGNORECASE,
)
_IMPERATIVE_RE = re.compile(
    r"(?:بساز|درست\s*کن|درستش\s*کن|پیاده\s*کن|طراحی\s*کن|رفع\s*کن|اضافه\s*کن|تغییر\s*بده|ویرایش\s*کن|بنویس|بررسی\s*کن|تست\s*(?:کن|بگیر)|اجرا\s*کن|کامل\s*کن|پاک\s*کن|حذف\s*کن|"
    r"\b(?:build|implement|create|fix|add|update|refactor|write|design|verify|review|run|make|debug|deploy|migrate)\b)",
    re.IGNORECASE,
)
_QUESTION_RE = re.compile(r"[?؟]\s*$")


def normalize_text(text: str | None) -> str:
    return re.sub(r"\s+", " ", str(text or "").replace("ي", "ی").replace("ك", "ک")).strip()


def _matches(text: str, keyword: str) -> bool:
    kw = keyword.lower().strip()
    if not kw:
        return False
    if re.fullmatch(r"[a-z0-9 _./+-]+", kw) and len(kw) <= 12:
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", text))
    return kw in text


def role_profile(agent: dict[str, Any]) -> str:
    config = agent.get("config") if isinstance(agent.get("config"), dict) else {}
    haystack = " ".join(str(item or "") for item in (agent.get("name"), agent.get("role"), config.get("display_role"), config.get("instruction"))).lower()
    for profile, hints in _ROLE_PROFILE_HINTS:
        if any(hint in haystack for hint in hints):
            return profile
    return "generic"


def _profile_for_agent(agent: dict[str, Any]) -> str:
    config = agent.get("config") if isinstance(agent.get("config"), dict) else {}
    haystack = " ".join(str(item or "") for item in (agent.get("name"), agent.get("role"), config.get("display_role"), config.get("instruction"))).lower()
    scores: dict[str, int] = {}
    for profile, spec in _PROFILES.items():
        score = 0
        for kw in spec["keywords"]:
            if _matches(haystack, kw):
                score += 2 if len(kw) >= 4 else 1
        if score:
            scores[profile] = score
    hinted = role_profile(agent)
    if hinted in _PROFILES:
        scores[hinted] = scores.get(hinted, 0) + 4
    if not scores:
        return "generic"
    return max(scores.items(), key=lambda pair: pair[1])[0]


def is_substantive_work_request(text: str | None) -> bool:
    raw = normalize_text(text)
    if len(raw) < 18:
        return False
    if not _WORK_VERB_RE.search(raw):
        return False
    if _QUESTION_RE.search(raw) and not _IMPERATIVE_RE.search(raw):
        # A pure status/informational question (even one mentioning tests or UI) is not a work order.
        return False
    if raw.lower().strip() in {"سلام", "درود", "hi", "hello", "hey"}:
        return False
    return True


_EXPLICIT_TEAM_RE = re.compile(
    r"(?:"
    r"چند\s*[-–]?\s*ایجنت(?:ی)?|چند(?:تا|\s*تا)?\s*ایجنتی?|چند(?:تا|\s*تا)?\s*عامل|چند(?:تا|\s*تا)?\s*متخصص|"
    r"(?:همه(?:ٔ|ی|\s)*|تمام|کل)\s*(?:ایجنت(?:‌ها|ها|های)?|عامل(?:‌ها|ها|های)?|متخصص(?:‌ها|ها|های)?|تیم)|"
    r"(?:با|توسط|از)\s*(?:همه(?:ٔ|ی)?\s+|تمام\s+|کل\s+)?ایجنت(?:[\u200c\s]?(?:ها|هایی|های))(?:ی)?(?:\s+که\s+(?:داری|داریم|دارید|هستند))?|"
    r"تیم\s*(?:کامل|متخصص|چند\s*نفره|چندنفره|همه)|"
    r"(?:با|توسط|از)\s*(?:کل\s*)?تیم(?:\s|$|[،,.؟?!])|"
    r"(?:با|توسط)\s*تیم\s*(?:متخصص|کامل|فنی)|"
    r"تیمی\s*(?:انجام|کار|بررسی|بساز|درست|پیاده|اجرا|تقسیم)|به\s*صورت\s*تیمی|"
    r"بین\s*(?:هم(?:‌|\s|-)?تیمی(?:‌ها|ها)?|ایجنت(?:‌ها|ها|های)?|عامل(?:‌ها|ها|های)?|متخصص(?:‌ها|ها|های)?|اعضای\s*تیم|تیم)\s*(?:تقسیم|پخش|توزیع)|"
    r"(?:تقسیم|پخش|توزیع)\s*(?:کار|وظایف|کارها|تسک)\s*(?:بین|روی)|"
    r"(?:موازی|هم\s*زمان|همزمان)[^.؟?!\n]{0,40}(?:ایجنت|عامل|متخصص|تیم|agent|team)|"
    r"(?:ایجنت|عامل|متخصص|تیم|agent|team)[^.؟?!\n]{0,40}(?:موازی|هم\s*زمان|همزمان)|"
    r"\b(?:multi[\s-]?agents?|multiple\s+agents?|several\s+agents?|all\s+(?:the\s+)?agents?|whole\s+team|full\s+team|entire\s+team|the\s+team|team\s+of\s+(?:agents?|specialists?)|use\s+(?:the\s+)?team|with\s+(?:the\s+)?team|delegate\s+to\s+(?:the\s+)?team|team\s+work|team\s+mode|parallel\s+agents?|agents?\s+in\s+parallel|in\s+parallel\s+with\s+(?:the\s+)?agents?|@all)\b|"
    r"\b(?:with|using|by|use|ask|involve)\s+(?:all\s+)?(?:the\s+|your\s+)?agents?\s+(?:you\s+have|available|in\s+(?:this\s+)?room)\b|"
    r"\b(?:with|use|ask|involve)\s+(?:all\s+)?(?:your|the)\s+agents\b"
    r")",
    re.IGNORECASE,
)


def explicit_team_request(text: str | None) -> bool:
    """True only when the user explicitly asks for several agents / a team in THIS message.

    Adding agents to a project or room, mentioning a specialist, or writing a normal work
    request is NOT a team request. Karen does such work alone; a team run happens only
    when the user asks for it (for example «با تیم», «چند ایجنتی», «همهٔ ایجنت‌ها»,
    «با ایجنت‌هایی که داری»).

    Long briefs/specifications often contain phrases like "multi-agent architecture" in their
    body; for messages over 1600 characters only the leading instruction is judged, so a
    pasted spec never starts a team run by itself.
    """
    raw = normalize_text(text)
    if not raw:
        return False
    if len(raw) > 1600:
        raw = raw[:600]
    return bool(_EXPLICIT_TEAM_RE.search(raw))


def _score_profiles(text: str) -> dict[str, float]:
    lowered = text.lower()
    scores: dict[str, float] = {}
    for profile, spec in _PROFILES.items():
        total = 0.0
        for kw in spec["keywords"]:
            if _matches(lowered, kw):
                total += 2.0 + min(3.0, len(kw) / 8.0)
        if total:
            scores[profile] = total
    return scores


def _fallback_profiles(text: str) -> list[str]:
    lowered = text.lower()
    if any(_matches(lowered, kw) for kw in ("امنیت", "security", "auth", "login", "ورود", "token", "secret")):
        return ["security", "backend", "qa"]
    if any(_matches(lowered, kw) for kw in ("تست", "test", "باگ", "bug", "fix", "رفع", "درست")):
        return ["qa", "backend", "frontend"]
    if any(_matches(lowered, kw) for kw in ("طراحی", "design", "ui", "ux", "رابط", "قالب", "تم", "css", "استایل")):
        return ["ui", "frontend", "architecture"]
    if any(_matches(lowered, kw) for kw in ("deploy", "استقرار", "دیپلوی", "server", "سرور", "host", "هاست")):
        return ["devops", "backend", "architecture"]
    return ["architecture", "backend", "frontend"]


def _language_name(language: str) -> str:
    return "Persian (فارسی)" if language == "fa" else "English"


def build_delegation_prompt(*, lead: dict[str, Any], assignment: dict[str, Any], content: str, project: dict[str, Any] | None, teammates: list[dict[str, Any]], language: str, extra_instruction: str = "") -> str:
    fa = language == "fa"
    lines = [
        "[Team delegation from Karen]" if not fa else "[واگذاری کار تیمی از طرف کارن]",
        "",
        "Original user request (preserve every requirement and detail):" if not fa else "درخواست اصلی کاربر (همهٔ جزئیات را حفظ کن):",
        content,
        "",
        f"Project: {(project or {}).get('name') or 'none'} | Path: {(project or {}).get('path') or 'none'}",
        f"You are {assignment.get('agent_name')} ({assignment.get('role')}) — {assignment.get('profile_label_en')}.",
        "Karen is the team lead and will combine everyone's work into the final answer.",
        "",
        f"Your assigned part: {assignment.get('task')}",
        f"What to do: {assignment.get('slice')}",
    ]
    if teammates:
        names = ", ".join(f"{item['name']} ({item.get('role') or 'Agent'})" for item in teammates[:6])
        lines.append(f"Teammates working in parallel on other parts: {names}. Stay in your lane and do not duplicate their work unless you find a blocking conflict.")
    lines += [
        "Work directly in the project when the task needs code or files: inspect the relevant files first, make the changes with your tools, and run the relevant checks/tests.",
        "You are part of a live parallel team: post concise progress/result updates in the room. If you need a teammate's detail, address them with `[[to:TeammateName]] your message` (peer chat) and continue; do not do their assigned part unless it blocks you.",
        f"Reply in {_language_name(language)}. Keep the reply concise and structured: what you did, files changed, commands/tests and exact results, and any blocker or open question. If no file change is needed, give your focused expert contribution.",
        "End with this exact short block so the lead can verify your part without guessing:",
        "RESULT: <one line outcome>",
        "FILES: <changed paths or none>",
        "CHECKS: <commands you really ran + their outcomes, or none>",
        "BLOCKER: <none, or exactly what blocks you>",
    ]
    if extra_instruction:
        lines.append(extra_instruction)
    return "\n".join(lines)


def build_lead_synthesis_prompt(*, lead: dict[str, Any], content: str, assignments: list[dict[str, Any]], results: list[dict[str, Any]], language: str, failed: list[str] | None = None) -> str:
    fa = language == "fa"
    lines = [
        "[Team synthesis — lead agent]" if not fa else "[جمع‌بندی تیم — ایجنت مسئول]",
        "",
        "You are Karen, the lead. You already distributed parts of the user's request to specialist agents. Their replies are posted in the room conversation and summarized below.",
        "Original user request:",
        content,
        "",
        "Delegated specialists:",
    ]
    for item in assignments:
        lines.append(f"- {item.get('agent_name')} ({item.get('role')}) → {item.get('task')}")
    if results:
        lines.append("")
        lines.append("Specialist results (use these facts; do not invent work they did not report):")
        for result in results:
            excerpt = re.sub(r"\s+", " ", str(result.get("text") or "")).strip()
            lines.append(f"- {result.get('agent_name')}: {excerpt[:700]}")
    if failed:
        lines.append("Failed / unfinished delegated parts: " + ", ".join(failed[:5]))
    lines += [
        "",
        "Now produce the final answer for the user in a clear, concise, well-structured format:",
        "- Lead with the outcome.",
        "- Attribute the concrete work/results to the specialist(s) who did it.",
        "- Mention verification actually reported, remaining risks/blockers, and the next step only if needed.",
        "- Do not redo their work or repeat the whole assignment list verbatim. If an important gap remains, say so honestly.",
        "- Verify before answering: for every specialist result check that it really covers its assigned part and that the reported checks were actually run (look at their RESULT/FILES/CHECKS/BLOCKER block). If something is missing, unverified or contradictory, say so plainly and give the single next concrete step instead of papering over it.",
        f"- Reply in {_language_name(language)}.",
    ]
    return "\n".join(lines)


def choose_team_delegation(*, content: str, lead_agent: dict[str, Any], candidates: list[dict[str, Any]], language: str = "fa", max_workers: int = MAX_WORKERS_DEFAULT) -> dict[str, Any] | None:
    if not is_substantive_work_request(content) or not candidates:
        return None
    text = normalize_text(content)
    message_scores = _score_profiles(text)
    fallback = _fallback_profiles(text)
    lead_id = str(lead_agent.get("id") or "")
    text_l = text.lower()
    rows: list[dict[str, Any]] = []
    for candidate in candidates:
        agent_id = str(candidate.get("id") or "")
        if not agent_id or agent_id == lead_id:
            continue
        if candidate.get("status") in {"paused", "disabled", "offline"} or candidate.get("internal") or (candidate.get("config") or {}).get("super") or candidate.get("super_agent"):
            continue
        profile = _profile_for_agent(candidate)
        norm_name = normalize_text(candidate.get("name")).lower()
        norm_role = normalize_text(candidate.get("role")).lower()
        mentioned = bool((norm_name and (norm_name in text_l or f"@{norm_name}" in text_l)) or (len(norm_role) >= 4 and norm_role in text_l))
        if profile == "generic":
            # Every active helper joins the team with a focused contribution slice; generic helpers get a small base score.
            score = 2.0 + (0.5 if message_scores else 0.0)
        else:
            score = message_scores.get(profile, 0.0) * 3.0
            if score <= 0 and profile in fallback:
                score = 1.6 - fallback.index(profile) * 0.2
            if score <= 0:
                score = 0.9
        if mentioned:
            score += 8.0
        rows.append({"agent": candidate, "profile": profile, "score": score, "mentioned": mentioned})
    if not rows:
        return None
    rows.sort(key=lambda item: (-item["score"], str(item["agent"].get("name") or "")))
    # The whole active team works in parallel (capped by max_workers); no specialist is silently dropped.
    limit = max(1, min(int(max_workers or MAX_WORKERS_DEFAULT), max(len(rows), 1)))
    selected: list[dict[str, Any]] = []
    used_profiles: set[str] = set()
    for row in rows:
        if len(selected) >= limit:
            break
        if row["profile"] in used_profiles and row["profile"] != "generic":
            continue
        selected.append(row)
        used_profiles.add(row["profile"])
    if len(selected) < limit:
        for row in rows:
            if len(selected) >= limit:
                break
            if row not in selected:
                selected.append(row)
    if not selected:
        return None
    dossier = [
        {"id": str(row["agent"].get("id") or ""), "name": str(row["agent"].get("name") or "Agent"), "role": str(row["agent"].get("role") or "Agent"), "profile": row["profile"]}
        for row in rows[:8]
    ]
    assignments: list[dict[str, Any]] = []
    for row in selected[:limit]:
        agent = row["agent"]
        profile = row["profile"]
        spec = _PROFILES.get(profile) or {}
        task = spec.get("label_fa" if language == "fa" else "label_en") or ("مشارکت تخصصی در این درخواست" if language == "fa" else "Specialist contribution to this request")
        assignments.append({
            "agent": agent,
            "agent_id": str(agent.get("id") or ""),
            "agent_name": str(agent.get("name") or "Agent"),
            "role": str(agent.get("role") or "Agent"),
            "profile": profile,
            "profile_label": task,
            "profile_label_en": spec.get("label_en") or task,
            "task": task,
            "slice": spec.get("slice") or "Contribute the part of the request that matches your role and expertise.",
            "score": row["score"],
        })
    if language == "fa":
        summary_lines = ["وظایف این درخواست را بین متخصص‌ها تقسیم کردم و هم‌زمان شروع می‌کنند:"]
        for item in assignments:
            summary_lines.append(f"- **{item['agent_name']}** ← {item['task']}")
    else:
        summary_lines = ["I split this request across the team; they are starting in parallel:"]
        for item in assignments:
            summary_lines.append(f"- **{item['agent_name']}** → {item['task']}")
    return {
        "lead_agent_id": lead_id,
        "lead_name": str(lead_agent.get("name") or "Karen"),
        "assignments": assignments,
        "team_directory": dossier,
        "summary": "\n".join(summary_lines),
    }
