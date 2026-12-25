"""Avatar catalog and defaults for Studio agents.

Every agent gets a friendly 3D-style avatar id and URL. Users can pick any
avatar while creating or editing an agent; existing agents receive a sensible
default derived from their role/name without mutating stored data.
"""

from __future__ import annotations

from typing import Any

AVATARS: dict[str, dict[str, str]] = {
    "karen": {"label": "کارن", "label_en": "Karen", "file": "karen.svg"},
    "manager": {"label": "مدیر محصول", "label_en": "Product Manager", "file": "manager.svg"},
    "designer": {"label": "طراح UI/UX", "label_en": "UI/UX Designer", "file": "designer.svg"},
    "architect": {"label": "معمار نرم‌افزار", "label_en": "Software Architect", "file": "architect.svg"},
    "builder": {"label": "برنامه‌نویس", "label_en": "Developer", "file": "builder.svg"},
    "tester": {"label": "مهندس تست", "label_en": "QA Tester", "file": "tester.svg"},
    "guardian": {"label": "بازبین امنیت", "label_en": "Security Reviewer", "file": "guardian.svg"},
    "ops": {"label": "مهندس استقرار", "label_en": "DevOps Engineer", "file": "ops.svg"},
    "researcher": {"label": "پژوهشگر", "label_en": "Researcher", "file": "researcher.svg"},
    "bot": {"label": "دستیار عمومی", "label_en": "General Assistant", "file": "bot.svg"},
}
AVATAR_IDS = tuple(AVATARS)


def normalize_avatar(value: Any, *, allow_empty: bool = False) -> str:
    raw = str(value or "").strip().lower()
    if not raw:
        if allow_empty:
            return ""
        raise ValueError("Avatar is required.")
    aliases = {"qa": "tester", "tester": "tester", "developer": "builder", "coder": "builder", "dev": "builder", "security": "guardian", "reviewer": "guardian", "devops": "ops", "product": "manager", "designer": "designer", "ui": "designer", "architect": "architect", "researcher": "researcher", "karen": "karen", "bot": "bot", "default": "bot"}
    resolved = aliases.get(raw, raw)
    if resolved not in AVATARS:
        raise ValueError(f"Unknown avatar: {value}. Choose one of: {', '.join(AVATAR_IDS)}.")
    return resolved


def avatar_url(avatar_id: str) -> str:
    spec = AVATARS.get(avatar_id) or AVATARS["bot"]
    return f"/avatars/{spec['file']}"


def default_avatar_for(*, name: str = "", role: str = "", instruction: str = "", super_agent: bool = False, agent_id: str = "") -> str:
    if super_agent or agent_id == "agt_karen" or str(name or "").strip().lower() == "karen":
        return "karen"
    if agent_id == "agt_core":
        return "architect"
    if agent_id == "agt_reviewer":
        return "guardian"
    if agent_id == "agt_scout":
        return "researcher"
    haystack = " ".join(str(part or "") for part in (name, role, instruction)).lower()
    rules: list[tuple[str, tuple[str, ...]]] = [
        ("guardian", ("security", "امنیت", "reviewer", "بازبین", "code review")),
        ("tester", ("qa", "quality", "tester", "test engineer", "تست", "آزمون", "کیفیت")),
        ("ops", ("devops", "deployment", "infrastructure", "استقرار", "زیرساخت", "ops")),
        ("manager", ("product manager", "product", "مدیر محصول", "مدیریت محصول", "project manager", "مدیر پروژه")),
        ("manager", ("product", "محصول", "prd")),
        ("architect", ("architect", "معمار", "architecture", "معماری")),
        ("designer", ("designer", "design", "طراح", "ui/ux", " ui", "ux ", "رابط کاربری", "دیزاین")),
        ("builder", ("developer", "engineer", "programmer", "برنامه‌نویس", "توسعه‌دهنده", "مهندس نرم‌افزار", "backend", "frontend", "بک‌اند", "فرانت", "کدنویس")),
        ("researcher", ("researcher", "پژوهشگر", "تحلیلگر", "analyst", "research")),
    ]
    for avatar_id, keywords in rules:
        if any(keyword in haystack for keyword in keywords):
            return avatar_id
    return "bot"


def agent_avatar(agent: dict[str, Any]) -> str:
    config = agent.get("config") if isinstance(agent.get("config"), dict) else {}
    chosen = str(config.get("avatar") or agent.get("avatar") or "").strip().lower()
    if chosen:
        try:
            return normalize_avatar(chosen)
        except ValueError:
            pass
    return default_avatar_for(
        name=str(agent.get("name") or ""),
        role=str(agent.get("role") or ""),
        instruction=str(config.get("instruction") or config.get("display_role") or ""),
        super_agent=bool(config.get("super") or agent.get("super_agent")),
        agent_id=str(agent.get("id") or ""),
    )


def catalog() -> list[dict[str, str]]:
    return [
        {"id": avatar_id, "label": spec["label"], "label_en": spec["label_en"], "url": avatar_url(avatar_id)}
        for avatar_id, spec in AVATARS.items()
    ]
