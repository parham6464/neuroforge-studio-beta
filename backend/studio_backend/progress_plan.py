"""Tailored, human-readable task plans and live activity labels for Studio runs."""

from __future__ import annotations

import re
from typing import Any

from .reply_style import detect_language

RESUME_RE = re.compile(
    r"ادامه\s*(?:بده|بدهی|از|اش|ش)|از\s*سر\s*بگیر|کار(?:ت|م|مون)?\s*رو\s*ادامه|continue|resume|carry\s+on|pick\s+up",
    re.IGNORECASE,
)
REVERSE_RE = re.compile(r"مهندسی\s*معکوس|reverse[\s-]*engineer|دیکامپایل|decompil|دیس‌اسمبل|disassembl", re.IGNORECASE)
ANALYSIS_RE = re.compile(
    r"گزارش|تحلیل|بررسی\s*کن|ریویو|review|analy[sz]|report|investigat|audit|بنچمارک|benchmark|مقایسه\s*کن",
    re.IGNORECASE,
)
BUILD_RE = re.compile(
    r"تغییر|درست\s*کن|تعمیر|رفع|باگ|بساز|اضافه\s*کن|حذف\s*کن|اصلاح|پیاده\s*سازی|بازسازی|rebuild|refactor|implement|fix|change|update|add|remove|rewrite|build|create|تست\s*بگیر|اجرا\s*کن",
    re.IGNORECASE,
)
FILE_RE = re.compile(r"فایل|پوشه|فهرست|نشان\s*بده|لیست|files?|folder|list|show", re.IGNORECASE)
QUESTION_RE = re.compile(r"چیست|چیه|چطور|چگونه|چرا|آیا|what|why|how|does|is\s+there|\?|؟", re.IGNORECASE)

FA_PLANS: dict[str, list[tuple[str, str]]] = {
    "resume": [
        ("پیدا کردن کار نیمه‌تمام قبلی", "بررسی اجراهای ناموفق یا متوقف‌شدهٔ همین گفتگو"),
        ("ادامه دادن از آخرین مرحله", "بدون شروع از صفر و با یادآوری درخواست قبلی"),
        ("جمع‌بندی و گزارش نتیجه", "گفتن اینکه چه چیزی انجام شد و قدم بعدی چیست"),
    ],
    "reverse": [
        ("فهم درخواست و مرور گفتگو", "خواندن دقیق خواسته و کارهای قبلی مرتبط"),
        ("بررسی مخزن، فایل‌ها و منابع", "دیدن ساختار پروژه و ابزارهای در دسترس"),
        ("انجام مهندسی معکوس و آزمایش", "تحلیل رفتار با شواهد واقعی و آزمایش‌های هدفمند"),
        ("راستی‌آزمایی نتیجه", "بررسی خروجی و جدا کردن یافته‌های قطعی از حدس‌ها"),
        ("گزارش یافته‌ها و نکات نامشخص", "ارائهٔ نتیجهٔ خوانا همراه با محدودیت‌ها"),
    ],
    "analysis": [
        ("فهم درخواست و مرور گفتگو", "شناخت دقیق خواسته و زمینهٔ قبلی"),
        ("بررسی منابع و فایل‌های مرتبط", "جمع‌آوری شواهد از پروژه و گفتگو"),
        ("تحلیل و جمع‌بندی یافته‌ها", "جدا کردن نتیجه‌های مهم از جزئیات فرعی"),
        ("نوشتن گزارش روشن", "پاسخ کوتاه، ساخت‌یافته و خوانا برای کاربر"),
    ],
    "build": [
        ("فهم درخواست و بررسی وضعیت فعلی", "دیدن دقیق خواسته و شرایط پروژه"),
        ("بررسی کدها و فایل‌های مرتبط", "پیدا کردن نقطهٔ شروع و چیزهایی که نباید خراب شوند"),
        ("اعمال تغییرات لازم", "انجام تغییرات با کمترین دستکاری غیرضروری"),
        ("آزمون و بررسی نتیجه", "اجرای تست‌ها و بررسی خروجی واقعی"),
        ("جمع‌بندی و گزارش", "گفتن اینکه چه شد، چه چیزی تست شد و چه چیزی باقی است"),
    ],
    "files": [
        ("مرور درخواست و وضعیت پروژه", "شناخت خواسته و پوشهٔ پروژه"),
        ("بررسی و فهرست کردن فایل‌ها", "جمع‌آوری فایل‌های مرتبط با خواسته"),
        ("جمع‌بندی و پاسخ روشن", "نمایش نتیجه به‌صورت خوانا و کوتاه"),
    ],
    "question": [
        ("مرور درخواست و گفتگو", "دیدن سؤال در کنار زمینهٔ قبلی"),
        ("آماده‌سازی پاسخ روشن", "جواب مستقیم و انسانی در زبان کاربر"),
    ],
    "generic": [
        ("فهم درخواست و مرور گفتگو", "شناخت خواسته و یادآوری زمینهٔ قبلی"),
        ("انجام کار درخواستی", "انجام مرحله‌های لازم با دقت"),
        ("جمع‌بندی و پاسخ روشن", "نتیجه را ساده و خوانا توضیح بده"),
    ],
}

EN_PLANS: dict[str, list[tuple[str, str]]] = {
    "resume": [
        ("Find the unfinished work", "Look for the failed or paused run from this conversation"),
        ("Continue from the last step", "Pick up without starting over, using the earlier request"),
        ("Summarize the result", "Say what was done and what comes next"),
    ],
    "reverse": [
        ("Understand the request and review context", "Read the goal and earlier related work carefully"),
        ("Inspect the repository, files and sources", "Map the project structure and available tools"),
        ("Reverse engineer and test", "Analyze behavior with real evidence and focused experiments"),
        ("Verify the findings", "Separate confirmed facts from guesses"),
        ("Write a clear report", "Present the result with limits and open questions"),
    ],
    "analysis": [
        ("Understand the request and review context", "Clarify the goal and earlier conversation"),
        ("Inspect sources and related files", "Collect evidence from the project and chat"),
        ("Analyze and verify findings", "Separate key conclusions from minor details"),
        ("Write a clear report", "Give a short, well-structured answer"),
    ],
    "build": [
        ("Understand the request and current state", "Review the goal and project condition"),
        ("Inspect relevant code and files", "Find the starting point and constraints"),
        ("Make the needed changes", "Change only what the request needs"),
        ("Test and verify the result", "Run checks and inspect the real output"),
        ("Summarize the outcome", "Explain what changed, what passed and what remains"),
    ],
    "files": [
        ("Review the request and project state", "Understand the goal and project folder"),
        ("Inspect and list relevant files", "Collect the files related to the request"),
        ("Summarize clearly", "Present the result in a short readable way"),
    ],
    "question": [
        ("Review the request and context", "Read the question alongside earlier context"),
        ("Prepare a clear answer", "Reply directly and naturally in the user's language"),
    ],
    "generic": [
        ("Understand the request and review context", "Clarify the ask and recall earlier context"),
        ("Carry out the requested work", "Do the needed steps carefully"),
        ("Summarize clearly", "Explain the result in plain words"),
    ],
}

ACTION_TITLES_FA: dict[str, str] = {
    "work.resume": "ادامه دادن کار قبلی",
    "file.list": "نمایش فایل‌های پروژه",
    "file.read": "خواندن فایل",
    "file.write": "نوشتن فایل",
    "folder.create": "ساخت پوشه",
    "project.create": "ساخت پروژه",
    "room.create": "ساخت اتاق گفتگو",
    "agent.create": "ساخت ایجنت",
    "memory.add": "ذخیره در حافظه",
    "memory.list": "مرور حافظه",
    "status.overview": "گزارش وضعیت پروژه‌ها و ایجنت‌ها",
    "neuroforge.plan": "برنامه‌ریزی با NeuroForge",
    "neuroforge.analyze": "تحلیل معماری با NeuroForge",
    "neuroforge.security": "بررسی امنیت با NeuroForge",
    "infinity.start": "شروع یادگیری بی‌نهایت",
    "infinity.pause": "توقف موقت یادگیری بی‌نهایت",
    "infinity.resume": "ادامهٔ یادگیری بی‌نهایت",
    "infinity.stop": "توقف یادگیری بی‌نهایت",
    "infinity.status": "وضعیت یادگیری بی‌نهایت",
    "provider.connect": "اتصال پرووایدر",
    "provider.list": "نمایش پرووایدرها",
    "system.run_command": "اجرای دستور در سیستم",
    "browser.open": "باز کردن صفحه در مرورگر",
    "references.list": "نمایش منابع یادگرفته‌شده",
    "chats.summary": "خلاصهٔ گفتگوها",
    "brain.status": "وضعیت مدل کارن",
    "message.send": "ارسال پیام به ایجنت",
    "media.image": "ساخت تصویر",
    "media.video": "ساخت ویدیو",
    "integration.list": "نمایش اتصال‌ها",
    "integration.action": "انجام کار با سرویس متصل",
    "clarify": "پرسیدن یک سؤال کوتاه",
    "need_login": "نیاز به ورود به حساب",
}


def classify_request(content: str) -> str:
    text = str(content or "")
    if RESUME_RE.search(text):
        return "resume"
    if REVERSE_RE.search(text):
        return "reverse"
    if ANALYSIS_RE.search(text):
        return "analysis"
    if BUILD_RE.search(text):
        return "build"
    if FILE_RE.search(text):
        return "files"
    if QUESTION_RE.search(text) or len(text.strip()) < 80:
        return "question"
    return "generic"


def plan_for_request(
    content: str,
    *,
    attachments: list[dict[str, Any]] | None = None,
    agent_names: list[str] | None = None,
    language: str | None = None,
) -> list[dict[str, str]]:
    """Return a short user-facing plan tailored to the request."""
    lang = language or detect_language(content)
    kind = classify_request(content)
    source = FA_PLANS if lang == "fa" else EN_PLANS
    chosen = source[kind]
    items = [{"title": title, "detail": detail} for title, detail in chosen]
    if attachments:
        items[0]["detail"] = (items[0]["detail"] + "؛ بررسی فایل‌های پیوست" if lang == "fa" else items[0]["detail"] + "; include the attached files")
    names = [name for name in (agent_names or []) if name]
    if names and lang == "en":
        items[-1]["detail"] = (items[-1]["detail"] + f" ({', '.join(names[:3])})").strip()
    return items


def action_title_fa(action_name: str, fallback: str = "") -> str:
    return ACTION_TITLES_FA.get(str(action_name or ""), fallback or "انجام کار درخواستی")


def friendly_action_title(action_name: str, fallback: str, language: str) -> str:
    if language == "fa":
        return action_title_fa(action_name, fallback)
    return fallback or str(action_name or "Task")


def _short(value: Any, limit: int = 80) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _input_target(tool: str, data: dict[str, Any]) -> str:
    for key in ("path", "filePath", "file_path", "file", "pattern", "query", "url", "command", "description", "title"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return _short(value, 90)
    return ""


def memory_tool_kind(tool: str) -> str | None:
    """Classify memory-related tool names (MCP memory_search/record_decision, Studio memory.*, generic remember tools)."""
    name = str(tool or "").lower().replace("-", "_").replace(" ", "_")
    if "memory" not in name and "remember" not in name and "record_decision" not in name and "adr" not in name:
        return None
    read_tokens = ("search", "list", "read", "get", "recall", "find", "query", "show", "view", "lookup", "overview")
    if any(token in name for token in read_tokens):
        return "read"
    return "save"


def memory_target(data: dict[str, Any]) -> str:
    for key in ("title", "topic", "decision", "name", "query", "content", "text", "message"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return _short(value, 90)
    return ""


def describe_tool_event(tool: str, data: dict[str, Any], status: str, language: str = "fa") -> dict[str, str]:
    """Humanize an OpenCode tool event into a concise activity label."""
    name = str(tool or "tool").lower()
    target = _input_target(name, data)
    fa = language == "fa"
    if name in {"read", "read_file", "view"}:
        title = "خواندن فایل" if fa else "Read a file"
    elif name in {"glob", "grep", "list", "ls", "search", "find"}:
        title = "جست‌وجو در فایل‌ها" if fa else "Search files"
    elif name in {"shell", "bash", "terminal", "run_command"}:
        title = "اجرای دستور" if fa else "Run a command"
    elif name in {"edit", "write", "patch", "apply_patch", "create_file"}:
        title = "ویرایش فایل" if fa else "Edit a file"
    elif name in {"webfetch", "websearch", "browse", "fetch"}:
        title = "بررسی منبع آنلاین" if fa else "Check an online source"
    elif name in {"task", "subagent"}:
        title = "اجرای یک زیرتسک" if fa else "Run a subtask"
    elif memory_tool_kind(name) == "save":
        title = "ذخیره در حافظه" if fa else "Memory saved"
        mem_target = memory_target(data)
        if mem_target:
            target = mem_target
    elif memory_tool_kind(name) == "read":
        title = "جستجوی حافظه" if fa else "Memory search"
        mem_target = memory_target(data)
        if mem_target:
            target = mem_target
    else:
        title = f"استفاده از ابزار {name}" if fa else f"Use {name}"
    if target:
        title = f"{title}: {target}" if fa else f"{title}: {target}"
    normalized = str(status or "").lower()
    if normalized in {"error", "failed", "failure"}:
        state = "failed"
    elif normalized in {"pending", "running", "in_progress", "started"}:
        state = "in_progress"
    else:
        state = "done"
    return {"title": title[:220], "detail": target, "status": state}


def normalize_todo_list(raw: Any) -> list[dict[str, Any]]:
    """Normalize a model-authored todo list (whole-list snapshot) into run tasks."""
    result: list[dict[str, Any]] = []
    if not isinstance(raw, list):
        return result
    status_map = {
        "completed": ("done", 100),
        "complete": ("done", 100),
        "done": ("done", 100),
        "in_progress": ("in_progress", 50),
        "inprogress": ("in_progress", 50),
        "active": ("in_progress", 50),
        "pending": ("todo", 0),
        "todo": ("todo", 0),
    }
    for item in raw[:14]:
        if not isinstance(item, dict):
            continue
        title = str(item.get("content") or item.get("title") or item.get("step") or item.get("activeForm") or "").strip()
        if not title:
            continue
        status, progress = status_map.get(str(item.get("status") or "pending").lower(), ("todo", 0))
        detail = str(item.get("detail") or item.get("activeForm") or "")
        result.append({"title": title[:220], "detail": detail[:500], "status": status, "progress": progress})
    return result
