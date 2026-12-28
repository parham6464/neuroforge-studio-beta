"""Deterministic intent planner for Karen, Studio's built-in super agent.

Karen can act without waiting for an LLM: tool commands are parsed locally
(zero model tokens) and executed through real Studio/NeuroForge APIs. General
conversation is routed to Karen's bound model with NeuroForge advisory context.
When required information is missing, Karen asks the user and pauses the run.
"""

from __future__ import annotations

import re
from typing import Any

from . import goal_support, reply_style, scheduling

QUICK_STATUS_RE = re.compile(
    r"پروژه(?:‌|\s)?(?:الان|فعلا|فعلاً|فعلی|ها)?\s*(?:کجاست|کجائه|کجاست\؟|کجا\s*قرار|چی\s*شد|چطوره|در\s*چه\s*وضعیت|توی\s*چه\s*وضعیت)|"
    r"(?:الان|فعلا|فعلاً)\s+پروژه\s+کجاست|"
    r"وضعیت\s*(?:پروژه|پروژه‌ها|کار|کارها|تیم|همه|ایجنت|ایجنت‌ها|حالت)|"
    r"(?:کار(?:ها|ها)?|پروژه)\s*(?:الان\s*)?(?:تا\s*کجا|به\s*کجا|چطوره|چطور\s*پیش)|"
    r"تا\s*کجا\s*(?:رفتیم|رسید|پیش\s*رفت)|کجای\s*کاری|چیکار\s*(?:کردی|کردین)|"
    r"(?:الان\s+)?چی\s*شد|تموم\s*شد|انجام\s*شد|where\s+is\s+(?:the\s+)?project|what'?s\s+the\s+status|is\s+it\s+done",
    re.IGNORECASE,
)
QUICK_BLOCK_RE = re.compile(
    r"تغییر|عوض|بساز|اضافه\s*کن|اضافه\s*ش|درست\s*کن|رفع|پاک|حذف|متوقف|ادامه\s*بده|شروع|اجرا\s*کن|تست\s*بگیر|بررسی\s*کن|تحلیل|analy[sz]|fix|change|create|add|delete|remove|start|stop|run|build|refactor|implement",
    re.IGNORECASE,
)
SIDE_ADD_RE = re.compile(
    r"کنار(?:ش|شون|شون| همین| کار)|همین\s*رو\s*هم|همینو\s*هم|این\s*قابلیت(?:م|و|رو| را| هم)?|این\s*ویژگی(?:م|و)?|این\s*رو\s*هم|اینم\s*(?:اضافه|انجام|درست|باشه)|هم\s*اضافه|هم\s*بساز|هم\s*لطفا|در\s*ادامه\s*هم|همچنین\s+.*(?:اضافه|بساز)|also\s+add|in\s+addition|alongside|(?:به|تو|در)\s*(?:todo|تودو|لیست\s*کار|لیست\s*todo)[^.!؟?\n]{0,40}اضافه",
    re.IGNORECASE,
)
SIDE_VERB_RE = re.compile(r"اضافه|بساز|درست|انجام|بزن|بیار|کن|add|make|build|fix", re.IGNORECASE)
ACTION_HINT_RE = re.compile(
    r"(?:^|\s)(?:اضافه|حذف|پاک|تغییر|عوض|فعال|غیرفعال|روشن|خاموش|تنظیم|بساز|بذار|بزار|بزن|شروع|متوقف|توقف|لغو|کنسل|ادامه|نام|بردار|وصل|قطع|راه\s*انداز|ذخیره|یاد\s*بگیر|add|remove|delete|create|make|update|change|set|enable|disable|start|stop|cancel|pause|resume|schedule|configure|rename|connect|disconnect)",
    re.IGNORECASE,
)
INFINITY_RE = re.compile(r"in[fi]{2,}n[iy]?t+y|infin(?:ite)?\s*learning|اینفینیت(?:ی)?|بی[\s\u200c]*نهایت(?:ی)?", re.IGNORECASE)
TEAM_STATUS_RE = re.compile(
    r"(?:وظایف|وظیفه(?:‌ها|ها|های)?|کارها|کار\s*های|تسک(?:‌ها|ها|های)?|task(?:s)?)\s*(?:رو|را|رو\s*بین|را\s*بین|بین|به)?.*?(?:پخش|تقسیم|واگذار|سپرد|چی\s*شد|کجا|انجام\s*شد|پیش\s*رفت)|"
    r"(?:پخش|تقسیم)\s*(?:وظایف|وظیفه|کارها|کار|تسک)|"
    r"(?:وضعیت|گزارش|حال)\s*(?:تیم|ایجنت(?:‌ها|ها|های)?|عامل(?:‌ها|ها)?|agent(?:ها|ها)?|تسک(?:‌ها|ها)?)|"
    r"(?:تیم|ایجنت(?:‌ها|ها|های)?|عامل(?:‌ها|ها)?|agent(?:ها|ها)?|تسک(?:‌ها|ها)?)\s*(?:الان\s*)?(?:چیکار|چی\s*کار|مشغول|در\s*چه\s*(?:حال|وضعیت)|چه\s*وضعیتی|چطوره|چطور\s*پیش)|"
    r"کی\s*(?:داره|دارند|مشغول)?\s*(?:چیکار|چی\s*کار)|"
    r"چند(?:تا|\s*تا)?\s*(?:ایجنت|عامل|agent|تسک|کار)|"
    r"\b(?:team|agents?)\s+(?:status|doing|tasks?)\b",
    re.IGNORECASE,
)
GREETING_RE = re.compile(
    r"^(?:سلام|درود|سلام\s*علیکم|hi|hello|hey|خوبی|چطوری|چه\s*خبر|صبح\s*بخیر|عصر\s*بخیر|شب\s*بخیر)(?:[\s,،]*(?:کارن|کارن\s*جون|عزیزم|خوبی|چطوری))?[!.\s؟?]*$",
    re.IGNORECASE,
)
THANKS_RE = re.compile(r"^(?:مرسی|ممنون|ممنونم|دستت\s*درد\s*نکنه|thanks|thank\s*you|thx)[!.\s]*$", re.IGNORECASE)
SIMPLE_WORK_BLOCK_RE = re.compile(
    r"(?:بساز|درست\s*کن|درستش\s*کن|رفع|اضافه|تغییر|ویرایش|بنویس|بازنویسی|تست|بررسی|تحلیل|بهینه|دیپلوی|استقرار|مهاجرت|راه[\s\u200c]*اندازی|پیکربندی|تنظیم|اصلاح|کامل\s*کن|ارتقا|بازبینی|پاک|حذف|اجرا\s*کن|نصب|بفرست|پست\s*کن|وصل\s*کن|ادامه\s*بده|از\s*سر\s*بگیر|"
    r"\b(?:build|fix|repair|add|update|edit|write|refactor|test|review|analyz|analys|design|deploy|migrate|configure|setup|set\s+up|delete|remove|install|run|send|post|connect|schedule|commit|push|create|implement|debug|optimi[sz]e|open|launch|start|stop|continue|resume)\b)",
    re.IGNORECASE,
)
SIMPLE_TOPIC_BLOCK_RE = re.compile(
    r"(?:پروژه|فایل|کد|تسک|ایجنت|عامل|باگ|سرور|دیتابیس|پایگاه\s*داده|پوشه|مخزن|گیت|github|قالب|صفحه|سایت|برنامه|داکر|دیتا|حالت\s*هدف|گول|infinity|"
    r"\b(?:agent|project|file|code|task|run|bug|database|repo|frontend|backend|deploy|docker|api)\b)",
    re.IGNORECASE,
)
QUESTION_START_RE = re.compile(
    r"^(?:چی|چیه|چرا|چطور|چگونه|کجا|کجاست|کی|کیه|چند|چنده|آیا|میشه|می‌شه|میتونی|می‌تونی|چه|کدام|"
    r"what|why|how|when|where|who|which|is|are|do|does|can|could|would|will)\b",
    re.IGNORECASE,
)


AGENT_ACTIVITY_RE = re.compile(
    r"(?:ایجنت(?:‌ها|ها|های|ها)?|عامل(?:‌ها|ها)?|subagents?|agents?)[^.؟?!\n]{0,45}(?:چیکار|چی\s*کار|چی\s*کردن|چی\s*کردند|مشغول|انجام\s*(?:می(?:‌دهند|دهد|دن)|دادن|دادند)|دارن\s*چه|داره\s*چه|چه\s*کار|doing|working\s+on|status|وضعیت|خبر|گزارش|up\s*to)|"
    r"(?:تیم|team)[^.؟?!\n]{0,30}(?:چیکار|چی\s*کار|چی\s*کردن|چی\s*کردند|مشغول|انجام\s*(?:می(?:‌دهند|دهد|دن)|دادن|دادند)|دارن\s*چه|داره\s*چه|چه\s*کار|doing|working\s+on|status|وضعیت|گزارش|report)|"
    r"(?:گزارش|گزارشکار|خلاصه|وضعیت|خبر)\s*(?:امروز|روزانه|۲۴\s*ساعته|۲۴ساعته)?\s*(?:تیم|ایجنت(?:‌ها|ها|های)?|عامل(?:‌ها|ها)?|فعالیت(?:\s*(?:تیم|ایجنت(?:‌ها|ها|های)?|عامل(?:‌ها|ها)?))?|agents?|team)|"
    r"روزنامه\s*تیم|daily\s*(?:team\s*)?(?:report|summary)(?:\s+(?:of|for)\s+(?:agents?|team))?",
    re.IGNORECASE,
)
NEWS_QUERY_RE = re.compile(
    r"(?:امروز|امروزه|امشب|این\s*روزها|اخیر|تازه|جدید|جدیدترین|آخرین|فوری|مهم(?:‌ترین|ترین)?)\s*(?:چه\s*خبر(?:ی|ی\s*هست|ها)?|چه\s*خبرها|خبر(?:ها|های)?|اخبار|رویداد(?:ها)?)|"
    r"چه\s*خبر(?:ی|ی\s*هست|ها)?(?:\s*(?:از|در|توی|تو|دربارهٔ?|راجع\s*به)\s*[^.؟?!\n]{0,40})?|"
    r"(?:اخبار|خبرها|خبرهای|آخرین\s*اخبار|اخبار\s*روز|اخبار\s*فوری|خبر\s*فوری|تیتر(?:های)?\s*خبر|تیتر\s*یک)|"
    r"(?:خبر|اخبار)\s*(?:جدید|امروز|دنیا|جهان|ایران|فوری|مهم|ورزشی|سیاسی|اقتصادی)|"
    r"[^.؟?!\n]{0,30}(?:خبر|اخبار)[^.؟?!\n]{0,25}(?:پیدا|بیار|بگو|بده|بگیر|جمع|برام|واسم|گزارش|بخوان)|"
    r"\b(?:what'?s\s*(?:the\s*)?news|what\s+is\s+(?:the\s+)?news|latest\s+news|today'?s\s+news|top\s+(?:news|headlines)|breaking\s+news|news\s+headlines|current\s+events|what\s+happened\s+(?:today|in\s+the\s+world)|find\s+(?:me\s+)?(?:some\s+|the\s+)?news|news\s+(?:about|on|for)|headlines\s+(?:today|now)|what\s+happened\s+today)\b",
    re.IGNORECASE,
)
ENGINEERING_HINT_RE = re.compile(
    r"(?:پروژه|فایل|کد|کدنویسی|برنامه\s*نویسی|برنامه‌نویسی|توسعه|دولوپر|تسک|ایجنت|عامل|باگ|ارور|خطا|کرش|سرور|دیتابیس|پایگاه\s*داده|کوئری|پوشه|مخزن|ریپو|گیت|کامیت|شاخه|مرج|سایت|وب\s*سایت|اپلیکیشن|داکر|دیپلوی|استقرار|احراز\s*هویت|لاگین|رمز\s*عبور|فرانت|بک\s*اند|بک‌اند|اندپوینت|ای\s*پی\s*آی|تست|پایتون|جاوا\s*اسکریپت|جاوااسکریپت|تایپ\s*اسکریپت|ری\s*اکت|ریکت|جنگو|فلاسک|نود|کامپوننت|ماژول|پلاگین|اسکریپت|معماری|ریفکتور|کامپایل|دیباگ|حالت\s*هدف|گول|اینفینیتی|"
    r"\b(?:agent|project|file|code|coding|programming|developer|task|bug|error|exception|server|database|query|repo|repository|git|commit|branch|merge|deploy|docker|api|endpoint|auth|authentication|login|password|frontend|backend|test|pytest|python|javascript|typescript|react|django|flask|fastapi|node|component|module|plugin|script|architecture|refactor|compile|debug|sql|sqlite|function|class|regex)\b)",
    re.IGNORECASE,
)
CODE_REFERENCE_RE = re.compile(
    r"(?:\b[\w./\\-]+\.(?:py|pyi|pyw|js|mjs|cjs|jsx|ts|tsx|json|md|markdown|html?|css|scss|sql|ya?ml|toml|ini|go|rs|java|kt|php|rb|cs|cc|cpp|cxx|h|hpp|sh|ps1|bat|cmd|vue|svelte|dart|xml|lock)\b|```|https?://|[A-Za-z]:\\|[/\\][\w.-]+[/\\])",
    re.IGNORECASE,
)


ORDINARY_CHAT_RE = re.compile(
    r"(?:حال\s*و\s*احوال|چطوری|خوبی\s*\?|شعر|جوک|لطیفه|داستان\s*کوتاه|ترجمه|معنی\s*این|یعنی\s*چی|توضیح\s*بده|"
    r"\b(?:explain|translate|joke|poem|how\s+are\s+you|tell\s+me\s+about|who\s+is|what\s+is|when\s+was|where\s+is)\b|"
    r"چیست|کیست|کجاست|دربارهٔ?|معرفی\s*کن|نظرت\s*چیه|پیشنهاد\s*بده)",
    re.IGNORECASE,
)


def is_agent_activity_query(message: str) -> bool:
    """Queries explicitly about what the agents/team are doing or a team activity report.

    Bare "امروز چه خبر بوده؟" / "what's new" is NOT an agent report anymore: that is general news
    (see ``is_news_query``) unless it mentions agents/team/tasks/activity.
    """
    text = _normalize(message)
    if not text or len(text) > 320:
        return False
    if SIMPLE_WORK_BLOCK_RE.search(text):
        return False
    return bool(AGENT_ACTIVITY_RE.search(text))


def is_news_query(message: str) -> bool:
    """General news / current-events requests ("امروز چه خبر بوده؟", "latest AI news", "find me news about ...")."""
    text = _normalize(message)
    if not text or len(text) > 320:
        return False
    if is_agent_activity_query(text):
        return False
    if re.search(r"(?:پروژه|فایل|کد|تسک|ایجنت|عامل|سرور|دیتابیس|شاخه|گیت|github)", text, re.IGNORECASE) and not re.search(r"(?:اخبار|خبر\s*جدید|آخرین\s*خبر|آخرین\s*اخبار|latest\s+news|news\s+about|اخبار\s+تیم)", text, re.IGNORECASE):
        return False
    return bool(NEWS_QUERY_RE.search(text))


# Explicit work/edit commands. Ordinary chat, simple questions and the tool-less fast lane must never
# answer these; they belong to the full tool-enabled agent (Karen can edit files herself).
WORK_REQUEST_RE = re.compile(
    r"(?:بردار|بردارش|بردارم|برداشتن|بذار|بزار|بگذار|بنداز|بینداز|بکشش|بکشید|بکش|برگردون|برگردان|جابه\s*جا|جایگزین|"
    r"عوض(?:ش)?\s*(?:کن|کنم|کنی|کنید|کنه|بده|بدم|بدهم|بدید)|عوضش|تغییر(?:ش)?\s*(?:بده|بدم|بدهم|بدی|بدید|بدهید|کن|کنم|کنی|کنید|کنه)|تغییرش|ویرایش(?:ش)?\s*(?:کن|کنم|کنی|کنید)|ادیت|"
    r"درست(?:ش)?\s*(?:کن|کنم|کنی|کنید)|اصلاح(?:ش)?\s*(?:کن|کنم|کنی|کنید)|رفع(?:ش)?\s*(?:کن|کنم|کنی|کنید)|اضافه(?:ش)?\s*(?:کن|کنم|کنی|کنید)|اضافه‌اش|حذف(?:ش)?\s*(?:کن|کنم|کنی|کنید)|پاک(?:ش)?\s*(?:کن|کنم|کنی|کنید)|"
    r"بنویس|بازنویسی|بساز|باز\s*کن|ببند|بفرست|وصل(?:ش)?\s*(?:کن|کنم|کنی|کنید)|قطع(?:ش)?\s*(?:کن|کنم|کنی|کنید)|نصب\s*کن|اجرا\s*کن|چک\s*(?:کن|کنم|کنی|کنید)|وارد\s*(?:کن|کنم|کنی|کنید)|"
    r"بررسی(?:ش)?\s*(?:کن|کنم|کنی|کنید|کنه)|تست\s*(?:کن|کنم|کنی|کنید|بگیر)|تکمیل(?:ش)?\s*(?:کن|کنم|کنی|کنید)|"
    r"بهینه(?:ش)?\s*(?:کن|کنم|کنی|کنید)|ارتقا\s*(?:بده|بدم|بدهم)|کامل(?:ش)?\s*(?:کن|کنم|کنی|کنید)|کم\s*(?:کن|کنم)|زیاد\s*(?:کن|کنم)|رنگ(?:ش)?\s*(?:را\s*)?(?:عوض|تغییر)|"
    r"نام(?:ش)?\s*را|اسم(?:ش)?\s*را|جابجا\s*کن|کپی\s*کن|پیست\s*کن|بچسبون|بچسبان|فعال\s*(?:کن|کنم)|غیرفعال\s*(?:کن|کنم)|روشن\s*(?:کن|کنم)|خاموش\s*(?:کن|کنم)|"
    r"\b(?:remove|delete|hide|show|add|change|replace|move|rename|edit|update|fix|build|create|write|rewrite|refactor|implement|run|execute|install|deploy|send|connect|disconnect|enable|disable|adjust|redesign|restyle|unlink|drop|strip|upload|download|close)\b)",
    re.IGNORECASE,
)


def is_work_request(message: str) -> bool:
    """True for imperative project/edit work that needs a tool-enabled agent (never the fast lane)."""
    return bool(WORK_REQUEST_RE.search(_normalize(message)))


def is_general_chat(message: str) -> bool:
    """Anything that is not programming/engineering work: everyday questions, news, weather, sports, chit-chat."""
    text = _normalize(message)
    if not text or len(text) > 420:
        return False
    if SIMPLE_WORK_BLOCK_RE.search(text) or CODE_REFERENCE_RE.search(text) or WORK_REQUEST_RE.search(text):
        return False
    if re.search(r"```|https?://|[A-Za-z]:\\", text):
        return False
    if ENGINEERING_HINT_RE.search(text):
        return False
    return True


def is_ordinary_chat(message: str) -> bool:
    """Simple chat / non-engineering questions that bypass the NeuroForge v2 engineering filter for speed.

    Agent-activity questions give a DB report, news/current-events questions get a fresh news lookup, and any
    general non-programming question goes to a direct fast answer. Code/file/project engineering questions and
    edit/work commands still get the full tool-enabled agent path.
    """
    text = _normalize(message)
    if not text or len(text) > 420:
        return False
    if WORK_REQUEST_RE.search(text):
        return False
    if is_news_query(text) and not CODE_REFERENCE_RE.search(text):
        return True
    if SIMPLE_WORK_BLOCK_RE.search(text) or CODE_REFERENCE_RE.search(text):
        return False
    if is_greeting_message(text) or is_agent_activity_query(text) or is_quick_status_query(text) or is_simple_question(text):
        return True
    if ORDINARY_CHAT_RE.search(text) and not SIMPLE_TOPIC_BLOCK_RE.search(text):
        return True
    if is_general_chat(text):
        return True
    return False


def is_quick_status_query(message: str) -> bool:
    text = _normalize(message)
    if not text or len(text) > 280:
        return False
    if QUICK_BLOCK_RE.search(text):
        return False
    return bool(QUICK_STATUS_RE.search(text) or TEAM_STATUS_RE.search(text))


def is_greeting_message(message: str) -> bool:
    text = _normalize(message)
    if not text or len(text) > 80:
        return False
    return bool(GREETING_RE.match(text) or THANKS_RE.match(text))


def is_simple_question(message: str) -> bool:
    """Short conversational questions that deserve a fast direct answer, not a full engineering run."""
    text = _normalize(message)
    if not text or len(text) > 240:
        return False
    if is_greeting_message(text) or is_quick_status_query(text) or is_side_addition(text) or is_work_request(text):
        return False
    if SIMPLE_WORK_BLOCK_RE.search(text) or SIMPLE_TOPIC_BLOCK_RE.search(text) or CODE_REFERENCE_RE.search(text) or ENGINEERING_HINT_RE.search(text):
        return False
    if re.search(r"```|https?://|[A-Za-z]:\\", text):
        return False
    has_question = "?" in text or "؟" in text or bool(QUESTION_START_RE.search(text))
    return has_question and len(text.split()) <= 28


def should_enhance_prompt(message: str) -> bool:
    """Only spend a helper model call on short, substantive requests that can actually be improved."""
    text = _normalize(message)
    if not text or len(text) > 280:
        return False
    if is_greeting_message(text) or is_quick_status_query(text) or is_side_addition(text):
        return False
    if "```" in text or "http://" in text or "https://" in text or re.search(r"[A-Za-z]:\\", text):
        return False
    return bool(SIMPLE_WORK_BLOCK_RE.search(text)) or bool(QUESTION_START_RE.search(text)) and len(text.split()) > 12


def is_side_addition(message: str) -> bool:
    text = _normalize(message)
    if not text or len(text) > 500:
        return False
    if re.search(r"پروژه\s+جدید|پروژهٔ\s+جدید|از\s+اول|کامل(?:ا|اً)?\s+دوباره|new\s+project", text, re.IGNORECASE):
        return False
    return bool(SIDE_ADD_RE.search(text) and SIDE_VERB_RE.search(text))


def looks_like_app_command(message: str) -> bool:
    text = _normalize(message)
    return bool(text) and len(text) <= 1400 and bool(ACTION_HINT_RE.search(text))


FILE_LIKE_RE = re.compile(r'["“«\']?([\w\-./\\]+\.(?:py|ts|tsx|js|jsx|json|md|txt|html|css|yml|yaml|toml|env|php|go|rs|java|kt|dart|sql|csv|xml|sh|ps1|bat|ini|cfg))["”»\']?', re.IGNORECASE)
URL_RE = re.compile(r"https?://[^\s<>\"']+")
QUOTED_RE = re.compile(r'["“«\']([^"”»\']{2,120})["”»\']')
FILE_WORD_RE = re.compile(
    r"(?<![\w\u0600-\u06FF])فایل(?:\u200c?(?:ها|های|هایی|ی))?(?![\w\u0600-\u06FF])|"
    r"(?<![A-Za-z0-9_])files?(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
FILE_LIST_RE = re.compile(
    r"(?<![\w\u0600-\u06FF])فایل(?:\u200c|\s)?(?:ها|های|هایی)|همه(?:ٔ|\s)*فایل|"
    r"(?<![A-Za-z0-9_])(?:list|show)\s+files(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
READ_WORD_RE = re.compile(
    r"(?<![\w\u0600-\u06FF])(?:بخوان|بخون|نشان|نشون|محتوا)(?:م|ش|شون|شو|مون|شونم)?(?![\w\u0600-\u06FF])|"
    r"(?<![A-Za-z0-9_])(?:read|show|cat)(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
FRACTION_PATH_RE = re.compile(r"^[\d۰-۹٠-٩]+(?:[/\\][\d۰-۹٠-٩]+)+$")
NAME_AFTER_RE = re.compile(
    r"(?:به\s*اسم|به\s*نام|با\s*نام|named|called|اسمش(?:\s*رو)?|اسم)\s+[\"“«']?([^\"”»'\n،,]+?)[\"”»']?(?=\s+(?:باشه|بساز|ایجاد|در|توی|با|و|برای|که|with|for|using|and|to|model)\s|\s*$|[،,.;])",
    re.IGNORECASE,
)


def _contains(message: str, *words: str) -> bool:
    return any(word in message for word in words)


_NAME_FILLER_RE = re.compile(r"^(?:پروژه(?:ٔ|‌ی|‌)?|project|نام|اسم|هم|باشه|بشه|رو|را|یه|یک|جدید|new|the)\s+", re.IGNORECASE)


def _strip_name_fillers(value: str) -> str:
    """«اسم پروژه هم X» / «نام پروژه X» / «پروژهٔ X» name X, not the whole phrase."""
    text = str(value or "").strip(" .،,;«»\"'")
    for _ in range(6):
        cleaned = _NAME_FILLER_RE.sub("", text).strip(" .،,;«»\"'")
        if cleaned == text:
            break
        text = cleaned
    return text


def _normalize(message: str) -> str:
    return re.sub(r"\s+", " ", (message or "").replace("ي", "ی").replace("ك", "ک")).strip()


def _answer_tail(message: str) -> str:
    match = re.search(r"پاسخ من\s*[:：]\s*(.+)$", message)
    return match.group(1).strip(" .،,;") if match else ""


def _looks_like_path(value: str) -> bool:
    """A real path has a drive root, a separator or a file extension; a bare word is a name, not a path."""
    candidate = str(value or "").strip()
    if not candidate:
        return False
    if re.match(r"^[A-Za-z]:[\\/]", candidate):
        return True
    if "/" in candidate or "\\" in candidate:
        return True
    return bool(re.search(r"\.[A-Za-z0-9]{1,8}$", candidate))


def _valid_path_candidate(value: str) -> str:
    candidate = str(value or "").strip(" ,;:،؛\"'“”«»").rstrip(".,;:،؛")
    if not candidate or FRACTION_PATH_RE.fullmatch(candidate):
        return ""
    # A bare number/ratio (e.g. ۳/۱۳ from a profile count or price) is not a path.
    if not any(ch.isalpha() for ch in candidate) and "." not in candidate:
        return ""
    return candidate


def _extract_path(message: str) -> str:
    # URLs like https://github.com/acme/project contain "s://..." which must never become a local path.
    message = URL_RE.sub(" ", str(message or ""))
    tail = _answer_tail(message)
    if tail:
        found = re.search(r"([A-Za-z]:\\[^\s\"'<>|]+|[\w\-./\\]+\.[A-Za-z0-9]{1,8}|(?:\.{0,2}/)[\w\-./]+)", tail)
        if found:
            return _valid_path_candidate(found.group(1))
        candidate = _valid_path_candidate(tail.split()[0])
        return candidate if _looks_like_path(candidate) else ""
    match = re.search(r"([A-Za-z]:[\\/][^\s\"'<>|،؛;]+|(?:\.{0,2}/)[\w\-./]+|[\w\u0600-\u06FF-]+(?:/[\w\u0600-\u06FF.-]+)+)", message)
    if match:
        return _valid_path_candidate(match.group(1))
    files = FILE_LIKE_RE.findall(message)
    if files:
        candidate = _valid_path_candidate(files[-1])
        if _looks_like_path(candidate):
            return candidate
    return ""


def _extract_name(message: str, default: str = "") -> str:
    tail = _answer_tail(message)
    if tail:
        return _strip_name_fillers(re.split(r"\s+(?:و|با|در|توی|برای|که)\s+", tail, maxsplit=1)[0].strip(" .،,;"))[:120]
    quoted = QUOTED_RE.findall(message)
    if quoted:
        return _strip_name_fillers(quoted[0].strip())
    match = NAME_AFTER_RE.search(message)
    if match:
        value = _strip_name_fillers(match.group(1).strip(" .،,;"))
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


_DRIVE_PERSIAN_NAMES = {"دی": "D", "سی": "C", "ای": "E", "اف": "F", "جی": "G", "اچ": "H", "بی": "B", "آی": "I"}
_DRIVE_HINT_RE = re.compile(
    r"(?:(?:درایو|دیسک)\s*([A-Za-z])(?=[\s،,.;!؟?]|$)|(?:در|تو|توی|روی|رو|به)\s*(?:درایو\s*)?([A-Z])(?=[\s،,.;!؟?]|$)|(?:درایو|دیسک|در|تو|توی|روی|رو|به)\s*(دی|سی|ای|اف|جی|اچ|بی|آی)(?=[\s،,.;!؟?]|$))"
)
_PROJECT_STOP_NAMES = {"d", "c", "e", "f", "g", "h", "b", "تو", "توی", "در", "روی", "رو", "برای", "یه", "یک", "پروژه", "پروژهٔ", "project", "جدید", "new", "از", "با", "به", "هم", "نام", "اسم", "باشه", "بشه"}


def _extract_drive_root(message: str) -> str:
    raw = str(message or "")
    normalized = _normalize(raw)
    explicit = re.search(r"(?<![A-Za-z0-9])([A-Za-z]):(?!\S)", normalized)
    if explicit:
        prefix = normalized[max(0, explicit.start() - 5) : explicit.start()].lower()
        if not any(prefix.endswith(scheme) for scheme in ("http", "https", "ftp", "file")):
            return f"{explicit.group(1).upper()}:\\"
    rooted = re.search(r"(?<![A-Za-z0-9])([A-Za-z]):[\\/]", normalized)
    if rooted:
        prefix = normalized[max(0, rooted.start() - 5) : rooted.start()].lower()
        if not any(prefix.endswith(scheme) for scheme in ("http", "https", "ftp", "file")):
            return f"{rooted.group(1).upper()}:\\"
    match = _DRIVE_HINT_RE.search(raw) or _DRIVE_HINT_RE.search(normalized)
    if not match:
        match = re.search(r"(?:مسیر|ادرس|آدرس|path)\s*[:：]?\s*(?:درایو\s*|دیسک\s*)?([A-Za-z])(?=[\s،,.;!؟?:\\/]|$)", normalized, re.IGNORECASE)
    if not match:
        typo = _DRIVE_TYPO_RE.search(normalized)
        if typo:
            return f"{typo.group(1).upper()}:\\"
    if not match:
        return ""
    letter = next((group for group in match.groups() if group), "")
    if not letter:
        return ""
    if letter in _DRIVE_PERSIAN_NAMES:
        letter = _DRIVE_PERSIAN_NAMES[letter]
    if len(letter) != 1 or not letter.isalpha():
        return ""
    return f"{letter.upper()}:\\"


_PROJECT_GENERIC_NAMES = {
    "نرم افزار", "نرم‌افزار", "سایت", "سایت اختصاصی", "اپ", "اپلیکیشن", "برنامه", "برنامه کاربردی",
    "پروژه", "پروژه جدید", "پروژهٔ جدید", "پروژه‌ی جدید", "یه پروژه", "یک پروژه", "ورک اسپیس",
    "software", "app", "application", "website", "site", "web site", "web app", "project", "new project",
    "my project", "workspace",
}
_PROJECT_VERB_RE = re.compile(
    r"(?:^|\s)(?:بساز|بسازیم|بسازد|بسازش|بزنیم|بزن|بزنم|ایجاد|درست\s*کن|راه\s*اندازی|راه‌اندازی|کن|کنم|کنیم|"
    r"می‌خواهیم|می‌خوایم|میخوایم|میخواهیم|می‌خوام|میخوام|باید|درایو|دیسک|شروع)(?:\s|$)",
    re.IGNORECASE,
)
# A sentence fragment (a place, a purpose, a copula) is not a project name.
_PROJECT_REJECT_RE = re.compile(
    r"(?:^|\s)(?:تو|توی|در|روی|داخل|هست|است|بود|باشه|می‌خوام|میخوام|می‌خواهیم|میخواهیم|می‌خوایم|داره|دارم|برای|واسه|خودم|خودت|خودش|"
    r"فایل|پوشه|فولدر|درایو|دیسک)(?:\s|$)",
    re.IGNORECASE,
)
# «تو فایل D» / «تو پوشه D» is a spoken slip for «تو درایو D»: a place, not a file.
_DRIVE_TYPO_RE = re.compile(r"(?:تو|توی|در|روی|رو|به)\s+(?:فایل|فولدر|پوشه)\s*(?:درایو\s*|دیسک\s*)?([A-Za-z])(?=[\s،,.;!؟?]|$)", re.IGNORECASE)

# A real project word outside URLs/paths: "my-project" or "https://.../project-create" is not «پروژه».
_PROJECT_WORD_RE = re.compile(r"(?<![\w\u0600-\u06FF])پروژه|(?<![A-Za-z0-9_-])projects?(?![A-Za-z0-9_-])", re.IGNORECASE)
# Phrases that talk about the project we are already working in, not a brand-new project.
_EXISTING_PROJECT_REF_RE = re.compile(
    r"(?:(?:تو|توی|در|داخل|روی|برای|از|همین|این)\s+(?:همین\s+|این\s+)?(?:پروژه|project)(?![A-Za-z])"
    r"|(?:پروژه|project)\s*(?:ٔ|‌)?\s*(?:فعلی|حالی|current))",
    re.IGNORECASE,
)
_NEW_PROJECT_RE = re.compile(r"پروژه[ٔ‌\s]*(?:جدید|تازه|دیگه(?:ای|ی)?|دیگری|بعدی)|(?:new|fresh|another)\s+project", re.IGNORECASE)
_PROJECT_NAME_HINT_RE = re.compile(
    r"(?<![\w\u0600-\u06FF])(?:به\s*اسم|به\s*نام|با\s*نام|named|called)\s+[A-Za-z0-9\u0600-\u06FF]"
    r"|(?<![\w\u0600-\u06FF])اسمش\s*(?:رو|را)?\s*(?:(?:بذار|بگذار|بزار|بذاریم|بگذاریم)\s+)?[A-Za-z0-9\u0600-\u06FF][\w\u0600-\u06FF-]+"
    r"|(?<![\w\u0600-\u06FF])(?:اسم|نام)\s*(?:پروژه|project)\s*(?:هم|:|=)\s*[A-Za-z0-9\u0600-\u06FF][\w\u0600-\u06FF-]+",
    re.IGNORECASE,
)
_PROJECT_ROOM_TARGET_RE = re.compile(r"(?:برای|مخصوص|واسه)\s+(?:این\s+|همین\s+)?(?:اتاق|روم|room)(?![A-Za-z])", re.IGNORECASE)
_PROJECT_CREATE_VERBS = (
    "بساز", "بسازیم", "بسازید", "بزنیم", "بزن", "بزنم", "ایجاد", "create", "new project", "add ",
    "راه اندازی", "راه‌اندازی", "درست کن", "شروع", "make", "build",
)


def explicit_new_project_request(message: str) -> bool:
    """True only for an unambiguous request to create a BRAND-NEW project.

    Merely saying «پروژه» while asking for work in the current project ("تو همین پروژه یه صفحه بساز",
    "یه پروژه می‌خوام در این زمینه") or pasting a URL containing "project"/"create" is not a request
    to create a project. A new project needs a clear signal: «پروژه جدید», an explicit name
    («به اسم X» / «اسمش رو بذار X»), a drive/explicit path, or an explicit target room.
    """
    raw = URL_RE.sub(" ", str(message or ""))
    clean = _normalize(raw)
    if not clean or not _PROJECT_WORD_RE.search(clean):
        return False
    lowered = clean.lower()
    if not any(word in lowered for word in _PROJECT_CREATE_VERBS):
        return False
    # «پوشه جدید به نام X در پروژه Y بساز» is a folder inside an existing project, not a new project.
    folder_word = bool(re.search(r"پوشه|فولدر|folder|directory|mkdir", clean, re.IGNORECASE))
    if folder_word and not _NEW_PROJECT_RE.search(clean) and _EXISTING_PROJECT_REF_RE.search(clean):
        return False
    # A new-project phrase or an explicit project name wins even if the message also mentions
    # «این پروژه» while describing what the new project should be (e.g. «این پروژه یه سایت ... اسم پروژه هم X»).
    if _NEW_PROJECT_RE.search(clean) or _PROJECT_NAME_HINT_RE.search(clean):
        return True
    if _EXISTING_PROJECT_REF_RE.search(clean):
        return False
    if _PROJECT_ROOM_TARGET_RE.search(clean):
        return True
    if _extract_drive_root(clean) or _DRIVE_TYPO_RE.search(clean):
        return True
    path = _extract_path(clean)
    return bool(path and _looks_like_path(path))


def _valid_project_name(value: str) -> str:
    cleaned = re.sub(r"\s+", " ", str(value or "").strip(" \"“”«»'.,،؛:")).strip()
    cleaned = _strip_name_fillers(cleaned)
    cleaned = re.sub(r"\s+(?:بساز|بسازیم|بزنیم|بزن|درست\s*کن|ایجاد\s*کن|create|build)\s*$", "", cleaned, flags=re.IGNORECASE).strip()
    if len(cleaned) < 2:
        return ""
    if cleaned.lower() in _PROJECT_STOP_NAMES or cleaned.lower() in _PROJECT_GENERIC_NAMES:
        return ""
    if re.fullmatch(r"[A-Za-z]:?[\\/]?", cleaned):
        return ""
    if _PROJECT_VERB_RE.search(cleaned):
        return ""
    if _PROJECT_REJECT_RE.search(cleaned):
        return ""
    if len(cleaned.split()) > 8:
        return ""
    return cleaned[:120]


def _extract_project_name(message: str, default: str = "") -> str:
    raw = str(message or "")
    explicit = _valid_project_name(_extract_name(raw, default=""))
    if explicit:
        return explicit
    named = re.search(
        r"(?:به\s*اسم|به\s*نام|با\s*نام|اسمش(?:\s*رو)?|named|called)\s+[\"“«']?([^\"”»'\n،,]{2,70}?)[\"”»']?(?=\s+(?:باشه|بساز|ایجاد|در|توی|تو|روی|رو|با|و|برای|که|درایو)|[،,.;]|$)",
        raw,
        re.IGNORECASE,
    )
    if named:
        candidate = _valid_project_name(named.group(1))
        if candidate:
            return candidate
    for phrase in re.finditer(r"(?:برای|برایِ|for)\s+(?:یه\s+|یک\s+|a\s+|an\s+)?([^،,.;\n]{2,70})", raw, re.IGNORECASE):
        candidate_raw = re.split(
            r"\s+(?:بساز|بسازیم|بسازد|بزنیم|بزن|ایجاد|می‌خواهیم|می‌خوایم|میخوایم|میخواهیم|می‌خوام|میخوام|درایو|دیسک|رو\s+درایو|تو\s+درایو|در\s+درایو|که|تا)(?:\s|$)",
            phrase.group(1),
            maxsplit=1,
            flags=re.IGNORECASE,
        )[0]
        candidate = _valid_project_name(candidate_raw)
        if candidate:
            return candidate
    # "پروژه X بساز" where X is not a drive/stop token.
    generic = re.search(r"(?:پروژه|project)\s+(?:جدید\s+)?(?:به\s*اسم\s+|به\s*نام\s+)?([A-Za-z0-9_\-\u0600-\u06FF]{3,60})\s*(?:رو|را)?\s*(?:بساز|ایجاد|create)", raw, re.IGNORECASE)
    if generic:
        candidate = _valid_project_name(generic.group(1))
        if candidate:
            return candidate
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
    schedules: list[dict[str, Any]] | None = None,
    goals: list[dict[str, Any]] | None = None,
    current_room: dict[str, Any] | None = None,
) -> dict[str, Any]:
    message = _normalize(raw_message)
    lowered = message.lower()
    actions: list[dict[str, Any]] = []
    # Deterministic shortcuts are for short, direct commands. A pasted brief or engineering
    # specification belongs to the model/agent path: substring matches like "memory" + "list"
    # or a generic finance word matching a project name ("Portfolio") must never become app actions.
    if len(message) > 1600:
        return {"intent": "general", "actions": []}
    project = _find_named(message, projects)
    agent = _find_named(message, [a for a in agents if not (a.get("config") or {}).get("super")])
    room = _find_named(message, rooms)
    room_project_id = ""
    if current_room:
        current_room_id = str(current_room.get("id") or "")
        for item in rooms:
            if current_room_id and str(item.get("id") or "") == current_room_id:
                room_project_id = str(item.get("project_id") or "")
                break
    current_project_id = (project or {}).get("id") or room_project_id

    def add(action: str, args: dict[str, Any], title: str) -> None:
        actions.append({"action": action, "args": args, "title": title})

    create_words = ("بساز", "بسازیم", "بزنیم", "بزن", "بزنم", "ایجاد", "create", "new project", "add ", "راه اندازی", "راه‌اندازی", "درست کن", "شروع")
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
    # Only a short, direct "show/list memory" command is a memory query. Words like
    # "bounded memory" and "list all trades" inside a build request are not.
    memory_query_fa = bool(
        re.match(r"^\s*(?:کارن[\s،,]*|لطفا[\s،,]*|لطفاً[\s،,]*)?(?:حافظه|یادداشت(?:‌|\s)?های\s+پروژه)", message)
    ) and bool(re.search(r"نشان|لیست|بگو|مرور|چی\s+یادت|ببینم|نشون", message))
    memory_query_en = bool(
        re.match(
            r"^\s*(?:please\s+|karen[\s,]+)?(?:show|list|display|view|what\s+do\s+you\s+remember|what(?:'s| is)\s+(?:in|stored\s+in))\b",
            lowered,
        )
    ) and bool(re.search(r"\bmemory\b(?![\s-]*(?:usage|limit|limits|consumption|footprint|leak|leaks|heap|ram|size))", lowered))
    if len(message) <= 420 and not actions and (memory_query_fa or memory_query_en):
        add("memory.list", {"project_id": (project or {}).get("id") or room_project_id}, "Review memory")
        return {"intent": "memory.list", "actions": actions}

    # ------------------------------------------------------- reference learning
    ref_words = any(word in lowered for word in ("مرجع", "مرجع‌ها", "مرجع ها", "رفرنس", "رفرنس‌ها", "رفرنس ها", "references", "reference"))
    if ref_words and _contains(lowered, "نشان", "لیست", "بگو", "چند", "list", "show"):
        add("references.list", {"project_id": current_project_id}, "List learned references")
        return {"intent": "references.list", "actions": actions}
    folder_words = any(word in lowered for word in ("پوشه", "فولدر", "folder", "ریپو", "رپو", "repo", "مخزن", "سورس", "source"))
    ref_action_words = any(word in lowered for word in ("اضافه", "یاد بگیر", "یادگیری", "ثبت", "وصل", "add", "learn", "index", "بزن"))
    if ref_words and folder_words and ref_action_words:
        folder_path = _extract_path(message)
        if folder_path in {".", "./", ".\\"}:
            folder_path = ""
        scope_agent = ""
        if re.search(r"(?:برای|واسه)\s*(?:کارن|karen)", lowered):
            karen = next((item for item in agents if item.get("id") == "agt_karen" or item.get("name") == "Karen"), None)
            scope_agent = (karen or {}).get("id") or ""
        elif agent and agent.get("id"):
            scope_agent = str(agent["id"])
        if not folder_path:
            add("clarify", {"question": "مسیر کامل پوشه یا ریپو را بنویس؛ مثلاً `C:\\Projects\\my-repo` یا `D:\\Docs\\handbook`."}, "Ask for folder path")
        else:
            add("references.add_folder", {"path": folder_path, "title": "", "project_id": current_project_id, "agent_id": scope_agent}, f"Add reference folder: {folder_path}")
        return {"intent": "references.add_folder", "actions": actions}
    if ref_words and _contains(lowered, "اضافه", "یاد بگیر", "ثبت", "add", "learn") and _contains(lowered, "فایل", "file"):
        file_path = _extract_path(message)
        if file_path:
            add("references.add_file", {"path": file_path, "title": "", "project_id": current_project_id, "agent_id": ""}, f"Add reference file: {file_path}")
            return {"intent": "references.add_file", "actions": actions}

    # ---------------------------------------------------------- cron jobs
    schedule_management = any(word in lowered for word in ("زمان‌بندی", "زمانبندی", "زمان بندی", "scheduled jobs", "schedule", "کرون", "cron job", "cron"))
    parsed_schedule = scheduling.parse_schedule_text(raw_message)
    if parsed_schedule:
        if not parsed_schedule.get("prompt"):
            add("clarify", {"question": "این زمان‌بندی چه کاری را انجام بدهد؟ متن کار را بعد از زمان بنویس؛ مثلاً «هر روز ساعت ۹ گزارش وضعیت پروژه را بفرست»."}, "Ask scheduled task")
        else:
            args: dict[str, Any] = {"project_id": current_project_id, "agent_id": "agt_karen", **{key: value for key, value in parsed_schedule.items() if key != "matched"}}
            if not args.get("name"):
                args["name"] = str(parsed_schedule["prompt"])[:60]
            add("schedule.create", args, f"Schedule: {str(parsed_schedule['prompt'])[:50]}")
        return {"intent": "schedule.create", "actions": actions}
    if schedule_management and _contains(lowered, "نشان", "لیست", "بگو", "چند", "list", "show"):
        add("schedule.list", {"project_id": current_project_id}, "List scheduled jobs")
        return {"intent": "schedule.list", "actions": actions}
    if schedule_management:
        job = _find_named(message, schedules or [], key="name")
        if job:
            if any(word in lowered for word in ("موقت", "پاز", "pause", "غیرفعال", "خاموش", "disable")):
                add("schedule.pause", {"job_id": job["id"]}, f"Pause scheduled job: {job.get('name')}")
                return {"intent": "schedule.pause", "actions": actions}
            if any(word in lowered for word in ("فعال", "روشن", "resume", "ادامه", "enable")):
                add("schedule.resume", {"job_id": job["id"]}, f"Resume scheduled job: {job.get('name')}")
                return {"intent": "schedule.resume", "actions": actions}
            if any(word in lowered for word in ("حذف", "پاک", "delete", "remove")):
                add("schedule.delete", {"job_id": job["id"]}, f"Delete scheduled job: {job.get('name')}")
                return {"intent": "schedule.delete", "actions": actions}
            if any(word in lowered for word in ("اجرا", "run", "بزن")):
                add("schedule.run", {"job_id": job["id"]}, f"Run scheduled job now: {job.get('name')}")
                return {"intent": "schedule.run", "actions": actions}

    # -------------------------------------------------------- goal mode
    goal_req = goal_support.detect_goal_request(raw_message)
    if goal_req:
        goal_action = str(goal_req.get("action") or "start")
        if goal_action == "status":
            add("goal.status", {"project_id": current_project_id}, "Goal Mode status")
            return {"intent": "goal.status", "actions": actions}
        if goal_action == "pause":
            add("goal.pause", {"project_id": current_project_id}, "Pause Goal Mode")
            return {"intent": "goal.pause", "actions": actions}
        if goal_action == "resume":
            add("goal.resume", {"project_id": current_project_id}, "Resume Goal Mode")
            return {"intent": "goal.resume", "actions": actions}
        if goal_action == "stop":
            add("goal.stop", {"project_id": current_project_id}, "Stop Goal Mode")
            return {"intent": "goal.stop", "actions": actions}
        goal_text = str(goal_req.get("goal") or "").strip()
        if not goal_text:
            add("clarify", {"question": "چه نتیجه یا هدف مشخصی را باید تا رسیدنش پیگیری کنم؟ مثلاً: «حالت هدف: تست‌ها سبز شوند و باگ پرداخت رفع شود»."}, "Ask for Goal Mode target")
            return {"intent": "goal.start", "actions": actions}
        goal_args: dict[str, Any] = {"project_id": current_project_id, "goal": goal_text, "agent_id": "agt_karen", **goal_support.parse_goal_kwargs(raw_message)}
        add("goal.start", goal_args, f"Start Goal Mode: {goal_text[:50]}")
        return {"intent": "goal.start", "actions": actions}

    # --------------------------------------------------- infinity learning loop
    resume_words = ("ادامه بده", "ادامه بدهی", "از ادامه", "ادامه‌اش", "ادامه اش", "ادامش", "continue", "resume", "از سر بگیر")
    if INFINITY_RE.search(message):
        project_id = current_project_id
        if any(word in lowered for word in ("توقف موقت", "موقتا متوقف", "موقتاً", "پاز", "pause", "مکث")):
            add("infinity.pause", {"project_id": project_id}, "Pause Infinity Learning")
            return {"intent": "infinity.pause", "actions": actions}
        if any(word in lowered for word in resume_words):
            add("infinity.resume", {"project_id": project_id, "explicit": True}, "Resume Infinity Learning")
            return {"intent": "infinity.resume", "actions": actions}
        if any(word in lowered for word in ("توقف", "متوقف", "بس کن", "قطع", "stop", "بسش")) and not any(word in lowered for word in ("متوقف نشو", "نکن")):
            add("infinity.stop", {"project_id": project_id}, "Stop Infinity Learning")
            return {"intent": "infinity.stop", "actions": actions}
        start_words = (
            "شروع", "روشن", "بزن", "فعال", "start", "run", "begin", "راه بنداز", "بذار", "بزار", "بگذار",
            "میزارم", "میذارم", "میزارمت", "میذارمت", "می‌گذارم", "میگذارم", "می‌ذارم", "برو روی", "رو حالت",
        )
        if any(word in lowered for word in start_words):
            use_model = not any(word in lowered for word in ("بدون مدل", "without model", "no model"))
            add("infinity.start", {"project_id": project_id, "use_model": use_model}, "Start Infinity Learning")
            return {"intent": "infinity.start", "actions": actions}
        add("infinity.status", {"project_id": project_id}, "Infinity Learning status and ideas")
        return {"intent": "infinity.status", "actions": actions}
    if any(word in lowered for word in resume_words) and not actions:
        add("work.resume", {"project_id": current_project_id}, "Continue previous work")
        return {"intent": "work.resume", "actions": actions}

    # ------------------------------------------------- settings / tasks / run control / feature configure
    if re.search(r"(?:حافظه|memory|حالت\s*حافظه).*(?:خاموش|غیرفعال|disable|\boff\b)", lowered) and not _contains(lowered, "مرجع", "reference", "کتاب"):
        add("settings.update", {"memory_mode": False}, "Disable long-term memory")
        return {"intent": "settings.update", "actions": actions}
    if re.search(r"(?:حافظه|memory|حالت\s*حافظه).*(?:روشن|فعال|enable|\bon\b)", lowered) and _contains(lowered, "کن", "بده", "set", "turn") and not _contains(lowered, "مرجع", "reference", "کتاب", "نشان"):
        add("settings.update", {"memory_mode": True}, "Enable long-term memory")
        return {"intent": "settings.update", "actions": actions}
    if _contains(lowered, "تنظیمات", "settings") and _contains(lowered, "نشان", "بگو", "لیست", "show", "list"):
        add("settings.get", {}, "Show Studio settings")
        return {"intent": "settings.get", "actions": actions}
    task_match = re.search(r"(?:به|در|تو)\s*(?:تسک(?:‌ها|\s*ها|ها)?|تودو(?:ی)?|todo(?:\s*list)?|لیست\s*کار(?:ها)?|برنامه)\s*(?:اضافه|ثبت)\s*کن\s*[:،,]?\s*(.+)$", message, re.IGNORECASE)
    if not task_match:
        task_match = re.search(r"(?:یک\s+)?(?:تسک|کار|todo)\s*(?:جدید\s*)?(?:بساز|اضافه کن)\s*[:،,]?\s*(.+)$", message, re.IGNORECASE)
    if task_match and task_match.group(1).strip():
        task_text = task_match.group(1).strip(" .،,;؛")
        add("task.create", {"project_id": current_project_id, "title": task_text[:160], "description": task_text, "status": "backlog", "priority": "normal"}, f"Add task: {task_text[:50]}")
        return {"intent": "task.create", "actions": actions}
    if _contains(lowered, "تسک‌ها", "تسک ها", "تسکها", "تودوها", "تودو ها", "todo list", "task board") and _contains(lowered, "نشان", "لیست", "بگو", "list", "show"):
        add("task.list", {"project_id": current_project_id}, "List project tasks")
        return {"intent": "task.list", "actions": actions}
    stop_verbs = ("متوقف", "توقف", "کنسل", "لغو", "بس کن", "stop", "cancel", "ولش کن", "ادامه نده")
    stop_explicit = ("متوقفش", "توقفش", "کنسلش", "لغوش", "بسش", "ولش کن", "ادامه نده", "همین کار", "این کار", "کار فعلی", "عملیات فعلی", "کار در حال", "همینو", "همین رو", "همینو متوقف")
    if any(word in lowered for word in stop_verbs) and any(word in lowered for word in stop_explicit + ("اجرا", "run", "عملیات")) and not any(word in lowered for word in ("حالت", "اینفینیت", "inifinity", "infinity", "هدف", "goal", "زمان", "زمان‌بندی", "schedule", "متوقف نشو", "توقف نکن")):
        add("run.cancel_active", {"project_id": current_project_id, "room_id": (room or {}).get("id") or ""}, "Stop the active run")
        return {"intent": "run.cancel_active", "actions": actions}
    feature_enhancer = any(key in lowered for key in ("prompt enhancer", "prompt-enhancer", "prompt_enhancer", "پرامپت انهنسر", "پرامپت انهنسر", "پرامپت انهنسر", "بهبوددهنده پرامپت", "بهبود دهنده پرامپت", "prompt booster", "enhancer"))
    feature_consultant = _contains(lowered, "مشاور", "consultant") and not feature_enhancer
    if (feature_enhancer or feature_consultant) and any(word in lowered for word in ("روشن", "فعال", "خاموش", "غیرفعال", "enable", "disable", " on", " off", "تنظیم", "عوض", "تغییر", "بذار", "بزار")):
        target_agent = agent
        if not target_agent and ("کارن" in message or "karen" in lowered):
            target_agent = next((item for item in agents if item.get("id") == "agt_karen" or str(item.get("name", "")).lower() == "karen"), None)
        if not target_agent:
            target_agent = next((item for item in agents if item.get("id") == "agt_karen"), None)
        enabled = not any(word in lowered for word in ("خاموش", "غیرفعال", "disable", " off", "حذف"))
        feature = "prompt_enhancer" if feature_enhancer else "consultant"
        provider = _find_named(message, providers)
        model_match = re.search(r"(?:مدل|model)\s+([A-Za-z0-9_./:-]+)", message, re.IGNORECASE)
        model_name = model_match.group(1) if model_match else ""
        if not provider and target_agent:
            pid = (target_agent.get("config") or {}).get("brain_provider_id") or target_agent.get("provider_id") or ""
            provider = next((item for item in providers if item.get("id") == pid), None)
        if not provider and providers:
            provider = next((item for item in providers if item.get("kind") in {"openai-compatible", "ollama-local", "opencode", "claude-code", "codex"}), None)
        if enabled and (not provider or provider.get("kind") == "neuroforge"):
            add("clarify", {"question": "برای فعال‌کردن Prompt Enhancer یا مشاور، اول یک پرووایدر مدل (مثل OpenCode یا API) وصل کن و اسمش را بگو."}, "Ask for model provider")
            return {"intent": "agent.configure", "actions": actions}
        if enabled and not model_name and provider:
            models = provider.get("models") or []
            default_model = (provider.get("config") or {}).get("default_model") or (models[0] if models else "")
            model_name = str(default_model)
        if enabled and not model_name:
            add("clarify", {"question": "کدام مدل پرووایدر را برای این قابلیت انتخاب کنم؟"}, "Ask for model")
            return {"intent": "agent.configure", "actions": actions}
        configure_args: dict[str, Any] = {"agent_id": (target_agent or {}).get("id") or "agt_karen", "feature": feature, "enabled": enabled}
        if provider:
            configure_args["provider_id"] = str(provider.get("id") or "")
        if model_name:
            configure_args["model"] = model_name
        label = "Prompt Enhancer" if feature_enhancer else "Consultant"
        add("agent.configure", configure_args, f"{'Enable' if enabled else 'Disable'} {label}")
        return {"intent": "agent.configure", "actions": actions}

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

    # --------------------------------------------------------------- env vault
    if re.search(r"(?:^|[\s_/])env(?=$|[\s_/])|environment|متغیر\s*محیطی|متغیرهای\s*محیطی|مخزن\s*(?:کلید|env)", lowered):
        env_key_match = re.search(r"(?:^|[\s،,])([A-Za-z_][A-Za-z0-9_]{1,80})\s*(?:=|:)\s*[\"'`]?([^\s\"'`]+)", message)
        if not env_key_match:
            env_key_match = re.search(r"([A-Za-z_][A-Za-z0-9_]{1,80})\s+(?:رو|را)\s+(?:با\s+مقدار|به\s+مقدار|مقدار)\s+[\"'`]?([^\s\"'`]+)", message)
        if env_key_match and any(word in lowered for word in ("ذخیره", "اضافه", "ثبت", "بذار", "بزار", "save", "store", "add", "set")):
            env_project = project if project else _find_named(message, projects)
            add("env.set", {"key": env_key_match.group(1), "value": env_key_match.group(2), "project_id": (env_project or {}).get("id") or "", "description": ""}, f"Save env {env_key_match.group(1)}")
            return {"intent": "env.set", "actions": actions}
        if any(word in lowered for word in ("نشان", "لیست", "list", "show", "چیا", "چی داریم", "چه کلید")):
            add("env.list", {"project_id": current_project_id}, "List env keys")
            return {"intent": "env.list", "actions": actions}

    # ---------------------------------------------------------------- project rename
    project_word = _contains(lowered, "پروژه", "project")
    rename_target_words = ("اسم", "نام", "rename", "name")
    rename_verbs = ("تغییر", "عوض", "بذار", "بزار", "بگذار", "بشه", "بشود", "شود", "rename", "change")
    if project_word and any(word in lowered for word in rename_target_words) and any(word in lowered for word in rename_verbs) and not any(word in lowered for word in create_words):
        candidate = ""
        for pattern in (
            r"(?:بذار|بزار|بگذار|بذارید|بگذارید|بذارش|بزارش|بشه|بشود|شود)\s+[«\"']?([^\"»'\n،,]{2,60}?)[»\"']?(?=\s*(?:باشه|بشه|دیگه|دیگر|لطفا|لطفاً|خب|بعدش|$|[،,.;]))",
            r"(?:تغییر|عوض)\s*(?:بده|کن|کنید|بکن)?\s*(?:به|به‌)\s+[«\"']?([^\"»'\n،,]{2,60}?)[»\"']?\s*$",
            r"rename\s*(?:کن|کنید|بکن)?\s*(?:به|به‌|to)?\s+[«\"']?([^\"»'\n،,]{2,60}?)[»\"']?\s*$",
            r"(?:به|به‌)\s+[«\"']?([^\"»'\n،,]{2,60}?)[»\"']?\s*(?:تغییر|عوض|rename|change)",
            r"(?:rename|change)\s+(?:it\s+|the\s+project\s+)?(?:to\s+)?[«\"']?([A-Za-z0-9_\-\u0600-\u06FF][\w\-\u0600-\u06FF .]{1,60})",
        ):
            found = re.search(pattern, message, re.IGNORECASE)
            if found:
                candidate = found.group(1).strip(" .،,;«»\"'")
                break
        new_name = _valid_project_name(candidate)
        if not new_name:
            add("clarify", {"question": "نام جدید پروژه را دقیق بنویس؛ مثلاً «اسم پروژه Portfolio رو بذار landing»."}, "Ask for the new project name")
            return {"intent": "project.update", "actions": actions}
        if project:
            add("project.update", {"project_id": project["id"], "name": new_name}, f"Rename project: {project['name']}")
            return {"intent": "project.update", "actions": actions}
        room_is_personal = str((current_room or {}).get("kind") or "") == "personal" or str((current_room or {}).get("category") or "") == "Direct"
        if room_is_personal:
            names = "، ".join(str(item.get("name") or "") for item in projects[:8])
            add("clarify", {"question": f"کدام پروژه را تغییر نام بدهم؟ پروژه‌ها: {names}"}, "Ask which project to rename")
            return {"intent": "project.update", "actions": actions}
        add("project.update", {"project_id": "", "name": new_name}, "Rename the current project")
        return {"intent": "project.update", "actions": actions}

    # ---------------------------------------------------------------- projects
    # URLs must never take part in project-intent detection (https://.../project-create used to look like
    # the words "project" + "create" and even produced a bogus "s://..." folder path).
    project_text = URL_RE.sub(" ", message)
    folder_word = _contains(lowered, "پوشه", "فولدر", "folder", "directory", "mkdir")
    drive_root_now = _extract_drive_root(project_text)
    project_word = bool(_PROJECT_WORD_RE.search(project_text))
    inside_existing = bool(_EXISTING_PROJECT_REF_RE.search(project_text)) or bool(
        re.search(r"(?:داخل|توی|تو|در)\s+(?:پروژه|پوشه|فولدر)\s+\S+", project_text.lower())
    )
    explicit_new_project = explicit_new_project_request(raw_message)
    wants_new_project = explicit_new_project or (
        folder_word and any(word in lowered for word in create_words) and not inside_existing and (
            bool(drive_root_now)
            or "پروژه جدید" in project_text.lower() or "پروژهٔ جدید" in project_text.lower() or "پروژه‌ی جدید" in project_text.lower()
            or project_word
            or _contains(lowered, "نرم افزار", "نرم‌افزار", "سایت اختصاصی", "سایت", "اپلیکیشن", "برنامه", "ورک اسپیس", "workspace")
        )
    )
    if wants_new_project:
        name = _extract_project_name(message, default="")
        path = _extract_path(message)
        if path and not _looks_like_path(path):
            path = ""
        drive_root = drive_root_now
        if path and re.fullmatch(r"[A-Za-z]:[\\/]?", path):
            drive_root = drive_root or f"{path[0].upper()}:\\"
            path = ""
        add("project.create", {"name": name, "path": path, "drive_root": drive_root}, f"Create project: {name or 'new project'}")
        return {"intent": "project.create", "actions": actions}

    # ------------------------------------------------------------------- files
    if FILE_LIST_RE.search(lowered):
        add("file.list", {"project_id": (project or {}).get("id") or ""}, "List project files")
        return {"intent": "file.list", "actions": actions}
    if FILE_WORD_RE.search(lowered) and READ_WORD_RE.search(lowered) and not _DRIVE_TYPO_RE.search(lowered):
        rel = _extract_path(message)
        if not rel:
            add("clarify", {"question": "کدام فایل را بخوانم؟ مسیر فایل را داخل پروژه بنویس، مثلاً `src/app.py`."}, "Ask for file path")
        else:
            add("file.read", {"project_id": (project or {}).get("id") or "", "path": rel}, f"Read file: {rel}")
        return {"intent": "file.read", "actions": actions}
    if FILE_WORD_RE.search(lowered) and any(word in lowered for word in write_words) and not _DRIVE_TYPO_RE.search(lowered):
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
        if path and (path.strip().lower() in {"بساز", "بسازیم", "بزن", "بزنیم", "ایجاد", "کن", "جدید", "new", "create", "folder", "پوشه", "فولدر"} or len(path.strip(" .،,;")) < 2):
            path = ""
        if not path:
            add("clarify", {"question": "پوشه را با چه نامی و در کدام پروژه بسازم؟ اگر منظورتان پروژهٔ جدید است بگو «پروژه جدید به نام ... در درایو D بساز»."}, "Ask for folder name")
        else:
            add("folder.create", {"project_id": (project or {}).get("id") or "", "path": path}, f"Create folder: {path}")
        return {"intent": "folder.create", "actions": actions}

    # ------------------------------------------------------------------ agents
    agent_words = _contains(lowered, "ایجنت", "عامل", "agent", "subagent", "sub agent", "ساب ایجنت", "ساب‌ایجنت", "ساب‌ ایجنت")
    is_subagent = any(token in lowered for token in ("subagent", "sub agent", "ساب ایجنت", "ساب‌ایجنت", "ساب‌ ایجنت", "ساب ایجنت"))
    edit_words = ("ویرایش", "تغییر", "عوض", "آپدیت", "به‌روزرسانی", "update", "edit", "rename", "مدلش", "نقشش", "اسمش", "مشخصات")
    model_match = re.search(r"(?:با\s+مدل|مدل(?:ش)?|model)\b[^`\"'\n]{0,48}?(?:[:：=]|به|با|\bro\b|\bra\b|\bto\b)\s*[`\"']?([A-Za-z0-9_./:-]{2,80})", message, re.IGNORECASE)
    if not model_match:
        model_match = re.search(r"(?:با\s+مدل|مدل(?:ش)?|model)\s*[:：]?\s*[`\"']?([A-Za-z0-9_./:-]{2,80})", message, re.IGNORECASE)
    if not model_match:
        model_match = re.search(r"(?:مدل(?:ش)?|model)\s+(?:(?:رو|را|به|از|با)\s+)*[`\"']?([A-Za-z0-9_./:-]{2,80})", message, re.IGNORECASE)
    provider_match = _find_named(message, [p for p in providers if p.get("kind") != "neuroforge"])
    karen_agent = next((a for a in agents if a.get("id") == "agt_karen" or a.get("super_agent")), None)
    root_agents = [a for a in agents if not (a.get("config") or {}).get("super") and a.get("id") != "agt_karen" and not a.get("internal")]
    mentioned_agent = _find_named(message, root_agents)

    if agent_words and mentioned_agent and any(word in lowered for word in edit_words) and not _contains(lowered, "وضعیت", "status"):
        payload: dict[str, Any] = {"agent_id": mentioned_agent["id"]}
        new_name = re.search(r"(?:اسم(?:ش)?|نام(?:ش)?|name)\b[^`\"'\n]{0,60}?(?:[:：=]|به|\bto\b)\s*[«\"']?([A-Za-z0-9_\-\u0600-\u06FF]+(?:\s+[A-Za-z][A-Za-z0-9_\-\u0600-\u06FF]*)?)", message, re.IGNORECASE)
        if new_name:
            candidate = new_name.group(1).strip(" .،,;")
            if candidate and candidate != mentioned_agent.get("name") and candidate.lower() not in {"ایجنت", "agent", "عامل", "subagent", "ساب‌ایجنت", "رو", "را", "کن", "بکن", "بشه", "باشه", "عوض", "تغییر", "جدید", "new"}:
                payload["name"] = candidate
        role_match = re.search(r"(?:نقش(?:ش)?|role)\b[^`\"'\n]{0,48}?(?:[:：=]|به|\bto\b)\s*([A-Za-z\u0600-\u06FF][\w\u0600-\u06FF -]{1,36}?)(?=\s+(?:و|با|مدل|اسم|دستور|باشه|تغییر|عوض|بده|بکن|کن)\b|\s*$|[،,.;])", message, re.IGNORECASE)
        if role_match:
            candidate_role = role_match.group(1).strip(" .،,;")
            if candidate_role and candidate_role.lower() not in {"ایجنت", "agent", "عامل", "subagent"}:
                payload["role"] = candidate_role
        if model_match:
            extracted = model_match.group(1).strip("`\"' .،,;")
            if extracted.lower() != str(mentioned_agent.get("name") or "").lower():
                payload["model"] = extracted
        new_provider = provider_match
        extracted_model = str(payload.get("model") or "")
        if not new_provider and extracted_model:
            new_provider = next((p for p in providers if extracted_model in (p.get("models") or []) or extracted_model == str((p.get("config") or {}).get("default_model") or "")), None)
        if new_provider:
            payload["provider_id"] = new_provider["id"]
            if not extracted_model:
                default_model = str((new_provider.get("config") or {}).get("default_model") or "")
                payload["model"] = default_model or next((str(item) for item in (new_provider.get("models") or []) if str(item)), "")
        instruction_match = re.search(r"(?:دستور(?:ش)?|وظیفه(?:ش)?|instruction)\s*[:：]?\s*(.+)$", message, re.IGNORECASE)
        if instruction_match and len(instruction_match.group(1).strip()) >= 2:
            payload["instruction"] = instruction_match.group(1).strip(" .،,;")[:4000]
        if len(payload) == 1:
            add("clarify", {"question": f"برای ویرایش {mentioned_agent['name']} بگو چه چیزی عوض شود: نام، نقش، مدل/پرووایدر یا دستورش؟"}, "Ask what to edit")
            return {"intent": "agent.update", "actions": actions}
        add("agent.update", payload, f"Edit agent: {mentioned_agent['name']}")
        return {"intent": "agent.update", "actions": actions}

    if agent_words and any(word in lowered for word in (*create_words, "بسازش", "بساز", "درست کن", "اضافه کن", "new")) and not _contains(lowered, "وضعیت", "status"):
        name = _extract_name(message, default="")
        if not name:
            name_match = re.search(r"(?:اسم(?:ش)?|نام(?:ش)?|به\s*اسم|به\s*نام|named|called)\s+(?:رو\s+|را\s+)?[«\"']?([A-Za-z0-9_\-\u0600-\u06FF]{2,40}(?:\s+[A-Z][A-Za-z0-9_\-\u0600-\u06FF]*)?)", message, re.IGNORECASE)
            if name_match:
                candidate = name_match.group(1).strip(" .،,;")
                if candidate not in {"رو", "را", "باشه", "بساز", "بسازش", "جدید"}:
                    name = candidate
        if not name:
            # Creating an agent without an explicit name should still work; users can rename it later.
            existing_names = {str(a.get("name") or "").lower() for a in agents}
            number = 1
            base = "ایجنت" if reply_style.detect_language(message) == "fa" else "Agent"
            while f"{base} {number}".lower() in existing_names:
                number += 1
            name = f"{base} {number}"
        role = "Engineer"
        for words, label in [(("بازبین", "ریویو", "review"), "Reviewer"), (("محقق", "پژوهش", "research"), "Researcher"), (("امنیت", "security"), "Security"), (("تست", "test"), "Tester"), (("معمار", "architect"), "Architect"), (("برنامه‌نویس", "برنامه نویس", "developer", "کدنویس", "کدزن"), "Developer")]:
            if any(word in lowered for word in words):
                role = label
                break
        model_value = model_match.group(1).strip("`\"' .،,;") if model_match else ""
        if model_value in {"خودش", "خودم", "خود", "خودکار", "same", "self", "default"}:
            model_value = ""
        parent_agent = None
        if is_subagent:
            # Prefer an explicitly named owner ("برای Tester"), then Karen, then the first root agent.
            candidate_parent = next((a for a in root_agents if a.get("id") != mentioned_agent.get("id") and str(a.get("name") or "").lower() in lowered), None) if mentioned_agent else None
            parent_agent = mentioned_agent or candidate_parent or karen_agent or (root_agents[0] if root_agents else None)
        provider: dict[str, Any] | None = None
        if provider_match:
            provider = provider_match
        elif model_value:
            provider = next((p for p in providers if p.get("kind") != "neuroforge" and (model_value in (p.get("models") or []) or model_value == str((p.get("config") or {}).get("default_model") or ""))), None)
        if provider is None and parent_agent:
            parent_provider_id = str(parent_agent.get("provider_id") or (parent_agent.get("config") or {}).get("brain_provider_id") or "")
            if parent_provider_id:
                provider = next((p for p in providers if p.get("id") == parent_provider_id and p.get("kind") != "neuroforge"), None)
        if provider is None and karen_agent:
            brain_provider = next((p for p in providers if p.get("id") == str((karen_agent.get("config") or {}).get("brain_provider_id") or karen_agent.get("provider_id") or "") and p.get("kind") != "neuroforge"), None)
            provider = brain_provider
        if provider is not None and not model_value:
            model_value = str((provider.get("config") or {}).get("default_model") or "") or next((str(item) for item in (provider.get("models") or []) if str(item).startswith(("opencode-go/", "opencode/", "deepseek", "gpt-", "claude"))), "")
        args: dict[str, Any] = {"name": name, "role": role, "model": model_value, "instruction": "", "subagent": is_subagent}
        if provider is not None:
            args["provider_id"] = provider["id"]
        if parent_agent is not None and is_subagent:
            args["parent_agent_id"] = parent_agent["id"]
        add("agent.create", args, f"Create {'subagent' if is_subagent else 'agent'}: {name}")
        return {"intent": "agent.create", "actions": actions}

    # ------------------------------------------------------------------- rooms (delete)
    if _contains(lowered, "اتاق", "روم", "room") and any(word in lowered for word in ("حذف", "پاک", "بردار", "delete", "remove")):
        target_room = _find_named(message, rooms)
        if target_room:
            add("room.delete", {"room_id": target_room["id"]}, f"Delete room: {target_room['name']}")
            return {"intent": "room.delete", "actions": actions}
        if project:
            add("clarify", {"question": "کدام اتاق را حذف کنم؟ اسم دقیق اتاق را بگو."}, "Ask which room to delete")
        else:
            add("clarify", {"question": "اول یک پروژه را باز کن تا اتاق‌هایش قابل حذف باشند."}, "Need project")
        return {"intent": "room.delete", "actions": actions}

    if _contains(lowered, "اتاق", "روم", "room") and any(word in lowered for word in create_words):
        name = _extract_name(message, default="")
        if not name:
            add("clarify", {"question": "اسم اتاق جدید را چه بگذارم و برای کدام پروژه باشد؟"}, "Ask room name")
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
