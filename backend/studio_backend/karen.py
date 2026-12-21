"""Deterministic intent planner for Karen, Studio's built-in super agent.

Karen can act without waiting for an LLM: tool commands are parsed locally
(zero model tokens) and executed through real Studio/NeuroForge APIs. General
conversation is routed to Karen's bound model with NeuroForge advisory context.
When required information is missing, Karen asks the user and pauses the run.
"""

from __future__ import annotations

import re
from typing import Any

FILE_LIKE_RE = re.compile(r'["“«\']?([\w\-./\\]+\.(?:py|ts|tsx|js|jsx|json|md|txt|html|css|yml|yaml|toml|env|php|go|rs|java|kt|dart|sql|csv|xml|sh|ps1|bat|ini|cfg))["”»\']?', re.IGNORECASE)
URL_RE = re.compile(r"https?://[^\s<>\"']+")
QUOTED_RE = re.compile(r'["“«\']([^"”»\']{2,120})["”»\']')
NAME_AFTER_RE = re.compile(
    r"(?:به\s*اسم|به\s*نام|با\s*نام|named|called|اسمش(?:\s*رو)?|اسم)\s+[\"“«']?([^\"”»'\n،,]+?)[\"”»']?(?=\s+(?:باشه|بساز|ایجاد|در|توی|با|و|برای|که)\s|\s*$|[،,.;])",
    re.IGNORECASE,
)


def _contains(message: str, *words: str) -> bool:
    return any(word in message for word in words)


def _normalize(message: str) -> str:
    return re.sub(r"\s+", " ", (message or "").replace("ي", "ی").replace("ك", "ک")).strip()


def _answer_tail(message: str) -> str:
    match = re.search(r"پاسخ من\s*[:：]\s*(.+)$", message)
    return match.group(1).strip(" .،,;") if match else ""


def _extract_path(message: str) -> str:
    tail = _answer_tail(message)
    if tail:
        found = re.search(r"([A-Za-z]:\\[^\s\"'<>|]+|[\w\-./\\]+\.[A-Za-z0-9]{1,8}|(?:\.{0,2}/)[\w\-./]+)", tail)
        if found:
            return found.group(1).strip(".,;:،؛")
        return tail.split()[0].strip(".,;:،؛")
    match = re.search(r"([A-Za-z]:\\[^\s\"'<>|]+|(?:\.{0,2}/)[\w\-./]+)", message)
    if match:
        return match.group(1).strip(".,;:،؛")
    files = FILE_LIKE_RE.findall(message)
    return files[-1] if files else ""


def _extract_name(message: str, default: str = "") -> str:
    tail = _answer_tail(message)
    if tail:
        return re.split(r"\s+(?:و|با|در|توی|برای|که)\s+", tail, maxsplit=1)[0].strip(" .،,;")[:120]
    quoted = QUOTED_RE.findall(message)
    if quoted:
        return quoted[0].strip()
    match = NAME_AFTER_RE.search(message)
    if match:
        value = match.group(1).strip(" .،,;")
        if value:
            return value[:120]
    # "پروژه X بساز" or "پروژه‌ای به اسم X بساز"
    patterns = [
        r"(?:پروژه|project|ایجنت|عامل|agent|اتاق|روم|room|پوشه|فولدر|folder)\s+(?:جدید\s+)?(?:ای|ی)?\s*(?:به\s*اسم\s+|به\s*نام\s+)?([A-Za-z0-9_\-\u0600-\u06FF][\w\-\u0600-\u06FF]{1,60})\s*(?:را|رو)?\s*(?:بساز|ایجاد|create|new)",
        r"(?:بساز|ایجاد کن|create)\s+(?:یه\s+|یک\s+)?(?:پروژه|project|ایجنت|عامل|agent|اتاق|روم|room|پوشه|فولدر|folder)\s*(?:به\s*اسم|به\s*نام|named|called)?\s*([A-Za-z0-9_\-\u0600-\u06FF]{2,60})",
    ]
    stop = {"جدید", "یه", "یک", "برام", "برایم", "در", "تو", "توی", "با", "بدون", "که", "را", "رو", "هم"}
    for pattern in patterns:
        found = re.search(pattern, message, re.IGNORECASE)
        if found:
            value = found.group(1).strip(" .،,;")
            if value and value not in stop:
                return value[:120]
    return default


def _find_named(message: str, items: list[dict[str, Any]], key: str = "name") -> dict[str, Any] | None:
    lowered = message.lower()
    matches = []
    for item in items:
        name = str(item.get(key) or "").strip()
        if len(name) >= 2 and name.lower() in lowered:
            matches.append((len(name), item))
    if not matches:
        return None
    matches.sort(key=lambda pair: pair[0], reverse=True)
    return matches[0][1]


def _provider_kind_from_text(message: str) -> tuple[str, str]:
    lowered = message.lower()
    if "opencode" in lowered or "اوپن کد" in lowered:
        return "opencode", "OpenCode"
    if "deepseek" in lowered or "دیپ سیک" in lowered:
        return "openai-compatible", "DeepSeek"
    if "openrouter" in lowered:
        return "openai-compatible", "OpenRouter"
    if "ollama" in lowered or "اولاما" in lowered:
        return "ollama-local", "Ollama"
    if any(token in lowered for token in ("z.ai", "z ai", "zai", "زی ای", "زد ای", "glm", "جی ال ام")):
        return "openai-compatible", "Z.AI"
    if "claude" in lowered or "کلود" in lowered:
        return "claude-code", "Claude Code"
    if "codex" in lowered or "کدکس" in lowered:
        return "codex", "Codex"
    if "openai" in lowered or "اوپن ای آی" in lowered or "gpt" in lowered:
        return "openai-compatible", "OpenAI"
    return "openai-compatible", "Custom API"


def _provider_base_url(kind: str, name: str, message: str) -> str:
    url = URL_RE.search(message)
    if url:
        return url.group(0).rstrip(".,;:،؛")
    lowered = name.lower()
    if kind == "ollama-local":
        return "http://127.0.0.1:11434/v1"
    if "deepseek" in lowered:
        return "https://api.deepseek.com/v1"
    if "z.ai" in lowered or "zai" in lowered or "z ai" in lowered or "glm" in lowered or "زی ای" in lowered:
        return "https://api.z.ai/api/paas/v4"
    if "openrouter" in lowered:
        return "https://openrouter.ai/api/v1"
    if "openai" in lowered:
        return "https://api.openai.com/v1"
    return ""


def _extract_request_content(message: str) -> str:
    for separator in ("بگو:", "بگو :", "پیام بده:", "پیام بده :", "بفرست:", "بفرست :", "tell", "say"):
        idx = message.lower().find(separator.lower())
        if idx >= 0:
            return message[idx + len(separator) :].strip(" :：")
    quoted = QUOTED_RE.findall(message)
    if quoted:
        return quoted[-1]
    match = re.search(r"(?:بگو|بفرست|پیام بده|send|tell|ask)\s+(.+)$", message, re.IGNORECASE)
    return match.group(1).strip() if match else message


def parse_intent(
    raw_message: str,
    *,
    projects: list[dict[str, Any]],
    agents: list[dict[str, Any]],
    rooms: list[dict[str, Any]],
    providers: list[dict[str, Any]],
    integrations: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    message = _normalize(raw_message)
    lowered = message.lower()
    actions: list[dict[str, Any]] = []
    project = _find_named(message, projects)
    agent = _find_named(message, [a for a in agents if not (a.get("config") or {}).get("super")])
    room = _find_named(message, rooms)

    def add(action: str, args: dict[str, Any], title: str) -> None:
        actions.append({"action": action, "args": args, "title": title})

    create_words = ("بساز", "ایجاد", "create", "new project", "add ")
    write_words = ("بساز", "ایجاد", "بنویس", "ذخیره", "create", "write", "save", "make")
    socials = {"telegram": ("تلگرام", "telegram"), "instagram": ("اینستاگرام", "instagram"), "linkedin": ("لینکدین", "linkedin"), "discord": ("دیسکورد", "discord"), "cpanel": ("cpanel", "سی پنل", "هاست"), "ssh": ("ssh", "اس اس اچ")}

    # ---------------------------------------------------- image/video creation
    def _creative_prompt(text: str) -> str:
        body = re.sub(r"^\s*(?:لطفا\s+)?(?:یک|یه|یک عدد|a|an|please)?\s*", "", text, flags=re.IGNORECASE).strip()
        prompt = ""
        for pattern in (r"(?:با موضوع|با موضوعِ|با الهام از|از|about|of)\s+(.+)$", r"[:：]\s*(.+)$"):
            found = re.search(pattern, body, re.IGNORECASE)
            if found:
                prompt = found.group(1)
                break
        if not prompt:
            prompt = body
        prompt = re.sub(r"^\s*(?:عکس|تصویر|نقاشی|ویدیو|فیلم|انیمیشن|image|picture|photo|video|animation|drawing|draw|generate|create|make|یک|یه|a|an)\s*", "", prompt, flags=re.IGNORECASE)
        prompt = re.sub(r"\s*(?:بساز|بکش|رسم کن|تولید کن|ایجاد کن|generate|create|make|draw)\s*$", "", prompt, flags=re.IGNORECASE).strip(" .,،:؛")
        return prompt[:600] or text[:600]

    image_creation = _contains(lowered, "عکس بساز", "تصویر بساز", "نقاشی بکش", "تصویرسازی کن", "generate an image", "generate image", "create an image", "create image", "make an image", "draw me", "draw a ") or (_contains(lowered, "عکس", "تصویر", "drawing") and _contains(lowered, "بساز", "بکش", "تولید کن", "generate", "create"))
    video_creation = _contains(lowered, "ویدیو بساز", "فیلم بساز", "انیمیشن بساز", "generate a video", "generate video", "create a video", "create video", "make a video", "make video") or (_contains(lowered, "ویدیو", "فیلم", "انیمیشن", "video", "animation") and _contains(lowered, "بساز", "تولید کن", "generate", "create"))
    if video_creation:
        add("media.video", {"prompt": _creative_prompt(raw_message), "project_id": (project or {}).get("id") or ""}, "Generate a video")
        return {"intent": "media.video", "actions": actions}
    if image_creation:
        add("media.image", {"prompt": _creative_prompt(raw_message), "project_id": (project or {}).get("id") or ""}, "Generate an image")
        return {"intent": "media.image", "actions": actions}

    # ---------------------------------------------------------------- memory
    if _contains(message, "یادت باشه", "به خاطر بسپار", "یادم باشه", "remember that", "remember this", "ذخیره کن تو حافظه"):
        content = re.sub(r"^(?:لطفا\s+)?(?:یادت باشه|به خاطر بسپار|یادم باشه|remember that|remember this|ذخیره کن تو حافظه)\s*[:،,]?\s*", "", message, flags=re.IGNORECASE).strip()
        if content:
            add("memory.add", {"title": content[:80], "content": content, "kind": "note"}, "Save memory")
    if _contains(message, "حافظه", "memory") and _contains(message, "نشان", "لیست", "چی یادت", "بگو", "list", "show", "what do you remember") and not actions:
        add("memory.list", {"project_id": (project or {}).get("id") or ""}, "Review memory")
        return {"intent": "memory.list", "actions": actions}

    # ------------------------------------------------------- reference learning
    if any(word in lowered for word in ("مرجع‌ها", "مرجع ها", "کتاب‌ها", "کتاب ها", "کتابهایی", "references", "reference ها", "رفرنس‌ها", "رفرنس ها")) and _contains(lowered, "نشان", "لیست", "بگو", "list", "show", "چند"):
        add("references.list", {"project_id": (project or {}).get("id") or ""}, "List learned references")
        return {"intent": "references.list", "actions": actions}

    # --------------------------------------------------- infinity learning loop
    infinity_words = ("اینفینیتی", "infinity", "یادگیری بی‌نهایت", "یادگیری بی نهایت", "یادگیری بینهایت", "آموزش بی‌نهایت", "آموزش بی نهایت")
    resume_words = ("ادامه بده", "ادامه بدهی", "از ادامه", "ادامه‌اش", "ادامه اش", "ادامش", "continue", "resume", "از سر بگیر")
    if any(word in lowered for word in infinity_words):
        project_id = (project or {}).get("id") or ""
        if any(word in lowered for word in ("توقف موقت", "پاز", "pause", "مکث")):
            add("infinity.pause", {"project_id": project_id}, "Pause Infinity Learning")
            return {"intent": "infinity.pause", "actions": actions}
        if any(word in lowered for word in resume_words):
            add("infinity.resume", {"project_id": project_id, "explicit": True}, "Resume Infinity Learning")
            return {"intent": "infinity.resume", "actions": actions}
        if any(word in lowered for word in ("توقف", "متوقف", "بس کن", "قطع", "stop", "بسش")):
            add("infinity.stop", {"project_id": project_id}, "Stop Infinity Learning")
            return {"intent": "infinity.stop", "actions": actions}
        if any(word in lowered for word in ("شروع", "روشن", "بزن", "فعال", "start", "run", "begin", "راه بنداز")):
            use_model = not any(word in lowered for word in ("بدون مدل", "without model", "no model"))
            add("infinity.start", {"project_id": project_id, "use_model": use_model}, "Start Infinity Learning")
            return {"intent": "infinity.start", "actions": actions}
        add("infinity.status", {"project_id": project_id}, "Infinity Learning status and ideas")
        return {"intent": "infinity.status", "actions": actions}
    if any(word in lowered for word in resume_words) and not actions:
        add("infinity.resume", {"project_id": (project or {}).get("id") or "", "explicit": False}, "Resume paused work")
        return {"intent": "infinity.resume", "actions": actions}

    # ----------------------------------------------------- terminal with approval
    if not actions and (_contains(lowered, "اجرا کن", "run command", "run this command", "ترمینال", "powershell", "cmd") and _contains(lowered, "اجرا", "run", "بزن", "terminal", "ترمینال", "powershell")):
        cmd = ""
        fenced = re.search(r"```(?:\w+)?\n(.+?)```", raw_message, re.S)
        inline = re.search(r"`([^`]+)`", raw_message)
        if fenced:
            cmd = fenced.group(1).strip()
        elif inline:
            cmd = inline.group(1).strip()
        else:
            trailing = re.search(r"(?:اجرا کن|run(?: this)?(?: command)?|بزن)\s*[:：]?\s*(.+)$", raw_message, re.IGNORECASE)
            if trailing:
                cmd = trailing.group(1).strip().strip('"«»')
        if cmd:
            add("system.run_command", {"command": cmd}, f"Request permission to run: {cmd[:50]}")
            return {"intent": "system.run_command", "actions": actions}

    # ----------------------------------------------------------- social/integration login gate
    if not actions:
        for kind, words in socials.items():
            if any(word in lowered for word in words) and _contains(lowered, "پیام بده", "بفرست", "پست کن", "send", "post", "منشن", "dm"):
                connected = next((item for item in (integrations or []) if item.get("kind") == kind and item.get("status") == "available"), None)
                if not connected:
                    add("need_login", {"service": kind, "title": f"Connect {kind.title()}", "reason": f"For this action Studio needs an authenticated {kind.title()} connection. Open Integrations, connect it, then press Done."}, f"Login required: {kind}")
                    return {"intent": "integration.login_required", "actions": actions}
                configured = next((item for item in (integrations or []) if item.get("kind") == kind), None)
                if kind == "telegram":
                    chat_match = re.search(r"(?:چت|chat|گروه|group|کانال|channel)\s*([@\w-]+)", message)
                    add("integration.action", {"integration_id": (configured or {}).get("id", ""), "action": "send_message", "params": {"chat_id": chat_match.group(1) if chat_match else "", "text": _extract_request_content(message)}}, "Send Telegram message")
                elif kind == "discord":
                    channel_match = re.search(r"(?:چنل|channel|کانال)\s*([\w-]+)", message)
                    add("integration.action", {"integration_id": (configured or {}).get("id", ""), "action": "send_message", "params": {"channel_id": channel_match.group(1) if channel_match else "", "content": _extract_request_content(message)}}, "Send Discord message")
                else:
                    add("integration.action", {"integration_id": (configured or {}).get("id", ""), "action": "status", "params": {}}, f"Use {kind}")
                return {"intent": "integration.action", "actions": actions}

    # ---------------------------------------------------------------- brain/model
    provider_words = ("پروایدر", "provider", "مدل", "z.ai", "zai", "زی ای", "openrouter", "deepseek", "دیپ سیک", "ollama", "اولاما", "opencode", "اوپن کد", "claude", "codex", "openai")
    if _contains(lowered, *provider_words) and _contains(lowered, "وصل", "اضافه", "connect", "add", "ست کن", "تنظیم") and not _contains(lowered, "پیام"):
        kind, label = _provider_kind_from_text(message)
        name = _extract_name(message, default=label)
        url = _provider_base_url(kind, label + " " + name, message)
        if kind in {"opencode", "claude-code", "codex"} and not url:
            url = ""
        model_match = re.search(r"(?:مدل|model)\s+([A-Za-z0-9_./:-]+)", message)
        use_for_self = _contains(message, "خودت", "برای خودت", "به خودت", "yourself", "منو به", "خودم رو")
        add("provider.connect", {"name": name, "kind": kind, "base_url": url, "model": model_match.group(1) if model_match else "", "use_for_self": use_for_self}, f"Connect provider: {name}")
        return {"intent": "provider.connect", "actions": actions}
    if _contains(lowered, "به چه مدلی", "مدل تو", "مغز تو", "which model", "your model", "brain"):
        add("brain.status", {}, "Check Karen model binding")
        return {"intent": "brain.status", "actions": actions}
    if _contains(lowered, "پروایدرها", "لیست پروایدر", "مدل‌های وصل", "providers", "connected models") and _contains(lowered, "نشان", "لیست", "چند", "بگو", "list", "show", "what"):
        add("provider.list", {}, "List connected providers")
        return {"intent": "provider.list", "actions": actions}

    # ---------------------------------------------------------------- projects
    if _contains(lowered, "پروژه", "project") and any(word in lowered for word in create_words) and not _contains(lowered, "فایل", "file"):
        name = _extract_name(message, default="")
        path = _extract_path(message)
        add("project.create", {"name": name, "path": path}, f"Create project: {name or 'new project'}")
        return {"intent": "project.create", "actions": actions}

    # ------------------------------------------------------------------- files
    if _contains(lowered, "فایل‌ها", "فایل ها", "فایلهای", "فایل‌های", "فایلهای", "list files", "show files", "همه فایل", "همهٔ فایل"):
        add("file.list", {"project_id": (project or {}).get("id") or ""}, "List project files")
        return {"intent": "file.list", "actions": actions}
    if _contains(lowered, "فایل", "file") and _contains(lowered, "بخوان", "بخون", "نشان", "نشون", "محتوا", "read", "show", "cat"):
        rel = _extract_path(message)
        if not rel:
            add("clarify", {"question": "کدام فایل را بخوانم؟ مسیر فایل را داخل پروژه بنویس، مثلاً `src/app.py`."}, "Ask for file path")
        else:
            add("file.read", {"project_id": (project or {}).get("id") or "", "path": rel}, f"Read file: {rel}")
        return {"intent": "file.read", "actions": actions}
    if _contains(lowered, "فایل", "file") and any(word in lowered for word in write_words):
        rel = _extract_path(message)
        content = ""
        for separator in (":", "با متن", "با محتوای", "محتوا:", "content:", "با این متن"):
            idx = message.find(separator)
            if idx >= 0 and separator not in (":",) or (separator == ":" and idx >= 0 and URL_RE.search(message) is None):
                tail = message[idx + len(separator) :].strip()
                if tail and tail != rel and not tail.startswith("//"):
                    content = tail.strip(" \"'“”")
                    break
        if content.startswith('"') or content.startswith("«"):
            content = content.strip("\"'“”«»")
        if not rel:
            add("clarify", {"question": "فایل را با چه مسیری بسازم؟ مثلاً `notes/todo.md` یا `src/hello.py`."}, "Ask for file path")
        else:
            add("file.write", {"project_id": (project or {}).get("id") or "", "path": rel, "content": content}, f"Write file: {rel}")
        return {"intent": "file.write", "actions": actions}
    if _contains(lowered, "پوشه", "فولدر", "folder", "directory", "mkdir") and any(word in lowered for word in create_words):
        path = _extract_path(message) if _answer_tail(message) else ""
        if not path:
            quoted = QUOTED_RE.findall(message)
            if quoted:
                path = quoted[0]
            else:
                found = re.search(r"(?:پوشه|فولدر|folder|directory)\s+(?:جدید\s+)?(?:به\s*اسم|به\s*نام|named|called)?\s*([\w\-./\\]+)", message, re.IGNORECASE)
                path = found.group(1) if found else ""
        if not path:
            add("clarify", {"question": "پوشه را با چه نامی بسازم؟"})
        else:
            add("folder.create", {"project_id": (project or {}).get("id") or "", "path": path}, f"Create folder: {path}")
        return {"intent": "folder.create", "actions": actions}

    # ------------------------------------------------------------------ agents
    if _contains(lowered, "ایجنت", "عامل", "agent") and any(word in lowered for word in create_words) and not _contains(lowered, "وضعیت", "status"):
        name = _extract_name(message, default="")
        if not name:
            add("clarify", {"question": "اسم ایجنت جدید را چه بگذارم و چه کاری انجام دهد؟"})
            return {"intent": "agent.create", "actions": actions}
        role = "Engineer"
        for words, label in [(("بازبین", "ریویو", "review"), "Reviewer"), (("محقق", "پژوهش", "research"), "Researcher"), (("امنیت", "security"), "Security"), (("تست", "test"), "Tester"), (("معمار", "architect"), "Architect")]:
            if any(word in lowered for word in words):
                role = label
                break
        model_match = re.search(r"(?:با\s+مدل|model)\s+([A-Za-z0-9_./:-]+)", message)
        add("agent.create", {"name": name, "role": role, "model": model_match.group(1) if model_match else "", "instruction": ""}, f"Create agent: {name}")
        return {"intent": "agent.create", "actions": actions}

    # ------------------------------------------------------------------- rooms
    if _contains(lowered, "اتاق", "روم", "room") and any(word in lowered for word in create_words):
        name = _extract_name(message, default="")
        if not name:
            add("clarify", {"question": "اسم اتاق جدید را چه بگذارم و برای کدام پروژه باشد؟"})
        else:
            add("room.create", {"project_id": (project or {}).get("id") or "", "name": name}, f"Create room: {name}")
        return {"intent": "room.create", "actions": actions}

    # ---------------------------------------------------------- send to agent/room
    if _contains(lowered, "بگو", "پیام بده", "بفرست", "forward", "send message", "tell") and not actions:
        target_agent = agent
        target_room = room
        content = _extract_request_content(message)
        if target_agent:
            add("message.send", {"target_type": "agent", "target_id": target_agent["id"], "content": content, "project_id": (project or {}).get("id") or ""}, f"Message agent: {target_agent['name']}")
            return {"intent": "message.send", "actions": actions}
        if target_room:
            add("message.send", {"target_type": "room", "target_id": target_room["id"], "content": content, "project_id": target_room.get("project_id") or ""}, f"Message room: {target_room['name']}")
            return {"intent": "message.send", "actions": actions}

    # ------------------------------------------------------- status / overview / chats
    if _contains(lowered, "وضعیت", "در چه مرحله", "چه خبر", "status", "progress", "کجا رسیدن", "چیکار کردن", "چه کار کردن"):
        add("status.overview", {"project_id": (project or {}).get("id") or "", "project_name": (project or {}).get("name") or ""}, "Inspect work status across agents and chats")
        return {"intent": "status.overview", "actions": actions}
    if _contains(lowered, "چت‌ها", "چت ها", "اتاق‌ها", "اتاق ها", "گفتگوها", "all chats", "rooms summary") and _contains(lowered, "خلاصه", "بخوان", "نشان", "بگو", "summary", "list", "show"):
        add("chats.summary", {"project_id": (project or {}).get("id") or ""}, "Summarize chats")
        return {"intent": "chats.summary", "actions": actions}

    # --------------------------------------------------------------- browser
    url_match = URL_RE.search(message)
    if url_match and _contains(lowered, "باز کن", "open", "مرورگر", "browser", "برو"):
        add("browser.open", {"url": url_match.group(0)}, "Open in Studio browser")
        return {"intent": "browser.open", "actions": actions}

    # ------------------------------------------------------------ integrations
    for kind, words in socials.items():
        if any(word in lowered for word in words) and _contains(lowered, "اتصال", "وصل", "لیست", "وضعیت", "connect", "status"):
            add("integration.list", {"kind": kind}, f"Inspect {kind.title()} connection")
            return {"intent": "integration.list", "actions": actions}

    # ------------------------------------------------------------- NeuroForge
    if _contains(lowered, "امنیت", "security", "آسیب پذیری", "secret") and _contains(lowered, "بررسی", "اسکن", "scan", "check", "نشان"):
        add("neuroforge.security", {"project_id": (project or {}).get("id") or ""}, "NeuroForge security scan")
        return {"intent": "neuroforge.security", "actions": actions}
    if _contains(lowered, "معماری", "ساختار پروژه", "architecture", "analyze", "آنالیز", "تحلیل کن") and _contains(lowered, "پروژه", "project", "کن", "check", "show"):
        add("neuroforge.analyze", {"project_id": (project or {}).get("id") or ""}, "NeuroForge architecture analysis")
        return {"intent": "neuroforge.analyze", "actions": actions}
    if _contains(lowered, "نقشه راه", "نقشه", "پلن", "plan", "برنامه بده") and _contains(lowered, "بده", "بزن", "بنویس", "تهیه", "create", "make", "plan"):
        add("neuroforge.plan", {"project_id": (project or {}).get("id") or "", "request": message}, "NeuroForge engineering plan")
        return {"intent": "neuroforge.plan", "actions": actions}

    return {"intent": "general", "actions": []}
