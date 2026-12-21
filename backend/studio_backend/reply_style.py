"""Human-friendly reply style, language detection and safe error text helpers."""

from __future__ import annotations

import re

SYSTEM_STYLE_INSTRUCTION = (
    "Reply style: sound like a warm, sharp human teammate, not a robot or a log file. "
    "Use the user's language (Persian when they wrote Persian). Start with a one-line takeaway in plain words, "
    "then add only the useful details: what you did or found, what is left or next, and anything uncertain. "
    "When an answer has multiple parts, use short clear headings or short bullets and leave breathing room between sections. "
    "Never dump raw tool logs, JSON event streams, internal IDs, stack traces, or English system errors into the user-facing answer; "
    "if something failed, explain plainly what happened and what you will do next. "
    "When work is long, give a short 1-2 sentence progress update at natural checkpoints so the user knows what you are doing now. "
    "Do not repeat the user's request, do not add generic filler, and do not claim anything you did not verify."
)

SESSION_STYLE_REMINDER = (
    "[Reply style reminder] Sound like a warm human teammate in the user's language. Lead with the result, use short clear sections, "
    "never paste raw logs/JSON/internal tool errors, and state what step you are on when work continues."
)


def detect_language(text: str | None) -> str:
    """Return 'fa' when the text contains Persian/Arabic script, else 'en'."""
    return "fa" if re.search(r"[\u0600-\u06FF]", str(text or "")) else "en"


def friendly_failure_text(raw: str, language: str, *, agent_name: str = "کارن") -> str:
    """Turn technical failure text into a short, natural user-facing explanation."""
    lowered = str(raw or "").lower()
    fa = language == "fa"
    if any(token in lowered for token in ("timed out", "timeout", "deadline", "after 300s", "took too long")):
        if fa:
            return (
                f"زمان انجام این کار تمام شد و {agent_name} نتوانست آن را کامل کند. "
                "اگر بگویی «ادامه بده»، از همان مرحله ادامه می‌دهم."
            )
        return "I ran out of time before finishing this one. Say “continue” and I’ll pick it up from where it stopped."
    if any(token in lowered for token in ("not installed", "not found", "could not start command", "no such file", "no executable")) and ("cli" in lowered or "opencode" in lowered or "command" in lowered or "codex" in lowered or "claude" in lowered):
        if fa:
            return "ابزار CLI لازم برای این کار روی سیستم نصب نیست یا پیدا نشد. اگر بخواهی، بررسی می‌کنم کدام برنامه یا مسیر باید درست شود."
        return "The helper CLI needed for this job is not installed or could not be found, so I couldn’t run it. Install the CLI or check its path in provider settings."
    if any(token in lowered for token in ("connection failed", "model connection", "http 4", "http 5", "econn", "network", "unreachable", "api key", "unauthorized", "rate limit", "provider returned", "check the provider connection")):
        if fa:
            return (
                "ارتباط با مدل درست برقرار نشد و نتوانستم پاسخ را کامل کنم. "
                "لطفاً اتصال پرووایدر را بررسی کن؛ اگر بگویی «ادامه بده»، از همان مرحله دوباره تلاش می‌کنم."
            )
        return "I couldn’t reach the model cleanly, so I couldn’t finish the answer. Check the provider connection; say “continue” and I’ll retry from the same step."
    if fa:
        return (
            "نتوانستم این کار را کامل کنم. جزئیات فنی برای بررسی ثبت شد؛ "
            "اگر بگویی «ادامه بده»، از همان مرحله دوباره تلاش می‌کنم."
        )
    return "I couldn’t finish this one. I kept the technical details for review; say “continue” and I’ll retry from the same step."


def cancelled_text(language: str) -> str:
    if language == "fa":
        return "همین‌جا متوقفش کردم. هر وقت خواستی بگو «ادامه بده» تا از همین مرحله جلو برویم."
    return "I stopped it right here. Say “continue” whenever you want me to pick it up from this step."


def polish_reply_text(text: str | None) -> str:
    """Normalize whitespace in user-facing replies without changing their meaning."""
    normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in normalized.split("\n")]
    polished = "\n".join(lines)
    polished = re.sub(r"\n{3,}", "\n\n", polished)
    return polished.strip()
