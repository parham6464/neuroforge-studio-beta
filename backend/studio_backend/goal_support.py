"""Goal Mode helpers: detect relentless-goal requests and parse agent verdicts.

Goal Mode keeps an agent working across attempts until the goal is genuinely
reached (with evidence and optional independent verification), the user stops
or pauses it, an external blocker is reported, or the explicit time guard is
hit. Helpers here are pure functions so they are easy to unit test.
"""

from __future__ import annotations

import re
from typing import Any

ANSWER_NEGATIONS = r"(?:جواب\s+نده|پاسخ\s+نده|تمام\s+نکن|متوقف\s+نشو|برنگرد|ادامه\s+بده|بس\s+نکن|کار\s+کن|تلاش\s+کن|ول\s+نکن)"
UNTIL_TRIGGER_RE = re.compile(
    r"(?:تا|تاوقتی|تا\s+وقتی|تا\s+زمانی\s+که|تا\s+اینکه)\s+.{2,200}?(?:نرسیدی|نرسید|نرسد|نرسه|نشد|نشه|نکردی|نکرده|نکرد|ندادی|نداده|نداد|نساختی|نساخته|نساخت|نوشتی|ننوشتی|پاس\s+نکردی|پاس\s+نشد|تست\s+نکردی|تست\s+نشده|حل\s+نکردی|حل\s+نشد|درست\s+نکردی|درست\s+نشد|انجام\s+ندادی|انجام\s+نشد|حاصل\s+نشد|محقق\s+نشد)[^.!؟?\n]{0,40}?(?:" + ANSWER_NEGATIONS + r")|"
    r"تا\s+(?:به\s+)?[^.!؟?\n]{1,160}?\s+(?:برسی|برسیم|برسد|برسونیم)\s*[،,]?\s*(?:" + ANSWER_NEGATIONS + r")",
    re.IGNORECASE,
)
GOAL_MODE_RE = re.compile(
    r"حالت\s*هدف(?:\s*مند)?|حالت\s*پیگیری|پیگیری\s*هدف|هدف\s*محور|goal\s*mode|mode\s*[:=]?\s*goal",
    re.IGNORECASE,
)
EN_UNTIL_RE = re.compile(
    r"(?:don'?t|do\s+not|never)\s+(?:answer|reply|stop|give\s+up)(?:\s+to\s+(?:me|the\s+user))?\s+until\s+(.+?)(?:[.!?]|$)|"
    r"(?:keep\s+(?:working|trying|going)|continue\s+working)\s+until\s+(.+?)(?:[.!?]|$)|"
    r"until\s+(.+?)\s*,?\s*(?:don'?t|do\s+not)\s+(?:answer|reply|stop|give\s+up)",
    re.IGNORECASE,
)
GENERIC_TARGETS = {
    "این نتیجه", "نتیجه", "این هدف", "هدف", "نتیجه ای", "یه نتیجه", "یک نتیجه",
    "این", "به این نتیجه", "به نتیجه", "به این هدف", "به هدف", "نتیجه‌ای", "هدفم",
}


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("ي", "ی").replace("ك", "ک")).strip()


def _strip_quotes(text: str) -> str:
    return (text or "").strip().strip("«»\"'“”`[]() ").strip(" .،,;؛:")


def _condition_to_goal(condition: str) -> str:
    text = _normalize(condition)
    text = re.sub(r"^(?:تا|تاوقتی|تا\s+وقتی|تا\s+زمانی\s+که|تا\s+اینکه)\s+", "", text, flags=re.IGNORECASE)
    text = re.sub(r"[،,؛;]?\s*" + ANSWER_NEGATIONS + r"\s*$", "", text, flags=re.IGNORECASE).strip(" .،,;؛:")
    replacements = [
        (r"(?:درست\s+نکردی|درست\s+نکرده|درست\s+نکرد|درست\s+نشد)$", "درست شود"),
        (r"(?:انجام\s+ندادی|انجام\s+نداده|انجام\s+نداد|انجام\s+نشد)$", "انجام شود"),
        (r"(?:حل\s+نکردی|حل\s+نکرده|حل\s+نکرد|حل\s+نشد)$", "حل شود"),
        (r"(?:نساختی|نساخته|نساخت|ساخته\s+نشد)$", "ساخته شود"),
        (r"(?:ننوشتی|ننوشته|نوشته\s+نشد|نوشتی)$", "نوشته شود"),
        (r"(?:پاس\s+نکردی|پاس\s+نشده|پاس\s+نشد)$", "پاس شود"),
        (r"(?:تست\s+نکردی|تست\s+نشده)$", "تست شود"),
        (r"(?:نکردی|نکرده|نکرد)$", "انجام شود"),
        (r"(?:ندادی|نداده|نداد)$", "انجام شود"),
        (r"(?:نرسیدی|نرسید|نرسه|نرسد)$", "محقق شود"),
        (r"(?:نشد|نشه)$", "شود"),
    ]
    for pattern, replacement in replacements:
        changed = re.sub(pattern, replacement, text)
        if changed != text:
            text = changed
            break
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _sub_intent(lowered: str) -> str | None:
    mode_present = bool(re.search(r"حالت\s*هدف|goal\s*mode|هدف\s*محور|پیگیری\s*هدف", lowered))
    if not mode_present:
        # Allow explicit commands aimed at the goal run without repeating "goal mode".
        if re.search(r"(?:هدف|goal)\s*(?:را|رو)?\s*(?:موقتا\s*)?(?:متوقف|توقف|بس|قطع|ادامه)\s*(?:کن|بده)?", lowered):
            pass
        else:
            return None
    if mode_present:
        if re.search(r"توقف\s*موقت|پاز|pause|مکث|(?:موقتا|موقت|موقتاً)\s*(?:متوقف|توقف|نگه|پاز)", lowered):
            return "pause"
        if re.search(r"(?:^|\s)(?:توقف|متوقف|بس|قطع|لغو|stop|cancel)(?:\s|$|کن|بده)", lowered) and not re.search(r"متوقف\s*نشو|نکن", lowered):
            return "stop"
        if re.search(r"ادامه\s*بده|از\s*سر\s*بگیر|resume|continue", lowered):
            return "resume"
        # Status/progress questions must be recognized before goal extraction; otherwise the
        # question tail ("تو چه مرحله‌ای و چقدر جلو رفته") is mistaken for a new goal.
        has_contract = bool(re.search(r"(?:حالت\s*هدف|goal\s*mode)\s*[:：]", lowered))
        status_words = r"وضعیت|چی\s*شد|چیکار|کجا\s*رسید|کجای|چه\s*مرحله|چقدر\s*(?:جلو|پیش)|چند\s*درصد|پیشرفت|تا\s*کجا|status|progress|how\s+far|what\s+stage|percent|چیه|چی\s*هست|چطوره|چطور\s*پیش"
        if re.search(status_words, lowered) and (not has_contract or re.search(r"[?؟]|چقدر|چند\s*درصد|چه\s*مرحله|پیشرفت|چی\s*شد|کجا", lowered)):
            return "status"
    return None


def extract_goal_text(message: str, *, mode_phrase_present: bool) -> str:
    raw = _normalize(message)
    # "حالت هدف: <goal>" / "goal mode: <goal>" / "با هدف <goal>".
    colon = re.search(r"(?:حالت\s*هدف|goal\s*mode)\s*(?:را\s*)?(?:برای|با\s+هدف)?\s*[:：]\s*(.+)$", raw, re.IGNORECASE)
    if colon:
        return _strip_quotes(colon.group(1))[:1200]
    after_mode = re.search(r"(?:حالت\s*هدف|goal\s*mode)\s*(?:برای|با\s+هدف|هدف)\s+(.+)$", raw, re.IGNORECASE)
    if after_mode:
        candidate = re.sub(r"\s*(?:را\s*)?(?:روشن|فعال|شروع|استارت)\s*کن.*$", "", after_mode.group(1), flags=re.IGNORECASE)
        candidate = re.sub(r"\s*(?:فعال|روشن)?\s*کن\s*$", "", candidate, flags=re.IGNORECASE)
        if candidate.strip():
            return _strip_quotes(candidate)[:1200]
    # "تا به نتیجه <X> نرسیدی ..." or "تا هدف <X> ...".
    target = re.search(
        r"تا\s+(?:به\s+)?(?:این\s+)?(?:نتیجه|هدف)\s*(?:که\s+|:)?\s*[«\"']?(.+?)[»\"']?\s*(?:نرسیدی|نرسید|نرسد|نرسه|نشده?|حاصل\s+نشد|محقق\s+نشد)",
        raw,
        re.IGNORECASE,
    )
    if target:
        candidate = _strip_quotes(target.group(1))
        if candidate and candidate not in GENERIC_TARGETS and len(candidate) > 1:
            return candidate[:1200]
    # "تا به این نتیجه رسیدی که <X> ..." / "... نرسیدی که <X> ..." (colloquial).
    reached_that = re.search(
        r"تا\s+به\s+این\s+(?:نتیجه|نتیجه‌ای|هدف)\s+(?:نرسیدی|نرسد|نرسید)\s+که\s+(.+?)(?=(?:\s+(?:" + ANSWER_NEGATIONS + r"))?\s*[.!؟?]?\s*$)",
        raw,
        re.IGNORECASE,
    )
    if reached_that:
        candidate = _strip_quotes(reached_that.group(1))
        if candidate:
            return candidate[:1200]
    # "تا <condition> <negation> ... جواب نده" (e.g. تا تست‌ها سبز نشد جواب نده).
    condition = re.search(
        r"(تا\s+[^.!؟?\n]{2,200}?\s*(?:نرسیدی|نرسید|نرسد|نرسه|نشد|نشه|نکردی|نکرده|نکرد|ندادی|نداده|نداد|نساختی|نساخته|نساخت|نوشتی|ننوشتی|پاس\s+نکردی|پاس\s+نشد|تست\s+نکردی|تست\s+نشده|حل\s+نکردی|حل\s+نشد|درست\s+نکردی|درست\s+نشد|انجام\s+ندادی|انجام\s+نشد|حاصل\s+نشد|محقق\s+نشد))(?=[،,؛;\s]*(?:" + ANSWER_NEGATIONS + r"|$))",
        raw,
        re.IGNORECASE,
    )
    if condition:
        condition_text = _normalize(condition.group(1))
        # Generic " تا به این نتیجه نرسیدی جواب نده" carries no concrete target.
        if re.search(r"(?:به\s+)?(?:این\s+)?(?:نتیجه|هدف)\s*(?:نرسیدی|نرسید|نشد|نشه|حاصل\s+نشد|محقق\s+نشد)\s*$", condition_text) and "که" not in condition_text:
            return ""
        return _strip_quotes(_condition_to_goal(condition_text))[:1200]
    # "تا به X برسی جواب نده" where the trigger makes it a goal condition.
    reach = re.search(
        r"تا\s+(?:به\s+)?(.{2,160}?)\s+(?:برسی|برسیم|برسد|برسونیم)(?=[،,؛;\s]*(?:" + ANSWER_NEGATIONS + r"|$))",
        raw,
        re.IGNORECASE,
    )
    if reach:
        candidate = _strip_quotes(reach.group(1))
        if candidate and candidate not in GENERIC_TARGETS:
            return ("رسیدن به " + candidate)[:1200]
    english = EN_UNTIL_RE.search(raw)
    if english:
        candidate = _strip_quotes(next((group for group in english.groups() if group), ""))
        if candidate:
            return candidate[:1200]
    if mode_phrase_present:
        # "حالت هدف <goal>" without colon.
        tail = re.search(r"(?:حالت\s*هدف|goal\s*mode)\s+(.+)$", raw, re.IGNORECASE)
        if tail:
            candidate = re.sub(r"\s*(?:را\s*)?(?:روشن|فعال|شروع|استارت)?\s*(?:کن|بزن)?\s*$", "", tail.group(1), flags=re.IGNORECASE)
            candidate = re.sub(r"^(?:را|رو)\s*", "", candidate).strip(" :،,؛;")
            if candidate and not re.fullmatch(r"(?:روشن|فعال|شروع|استارت)(?:\s*کن)?", candidate):
                return _strip_quotes(candidate)[:1200]
    return ""


def detect_goal_request(message: str) -> dict[str, Any] | None:
    raw = _normalize(message)
    lowered = raw.lower()
    mode_trigger = bool(GOAL_MODE_RE.search(raw))
    until_trigger = bool(UNTIL_TRIGGER_RE.search(raw)) or bool(EN_UNTIL_RE.search(raw))
    if not mode_trigger and not until_trigger:
        return None
    action = _sub_intent(lowered) or "start"
    result: dict[str, Any] = {"action": action, "goal": "", "mode_trigger": mode_trigger}
    if action != "start":
        return result
    goal = extract_goal_text(raw, mode_phrase_present=mode_trigger)
    if not goal and until_trigger:
        # Keep the full request as the goal contract only when it carries
        # concrete content beyond a generic trigger phrase or bare mode request.
        stripped = re.sub(r"^(?:لطفا|لطفاً|از\s+این\s+به\s+بعد|بعد\s+از\s+این|از\s+حالا)\s*", "", raw).strip()
        generic_until = re.fullmatch(
            r"تا\s+(?:به\s+)?(?:این\s+)?(?:نتیجه|هدف)\s+(?:نرسیدی|نرسید|نشه|نشد)\s*[،,]?\s*(?:جواب\s+نده|پاسخ\s+نده|تمام\s+نکن|متوقف\s+نشو|ادامه\s+بده)[.!؟?\s]*",
            stripped,
            re.IGNORECASE,
        )
        if stripped and not generic_until:
            goal = stripped[:1200]
    result["goal"] = goal
    return result


COMMAND_BASENAMES = {
    "adb", "bash", "bun", "cargo", "cmake", "cmd", "composer", "curl", "dart",
    "deno", "docker", "dotnet", "electron", "flutter", "git", "go", "gradle",
    "gradlew", "java", "javac", "jest", "make", "mvn", "node", "npm", "npx",
    "php", "pip", "pip3", "playwright", "pnpm", "powershell", "pytest", "pwsh",
    "py", "python", "python3", "ruby", "ruff", "rustc", "sh", "tsc", "uv",
    "vitest", "wget", "yarn", "zsh",
}


def is_command_like(value: Any) -> bool:
    """Return true only for values that look like an executable command.

    Goal Mode accepts a command in natural-language messages (for example
    ``verify: pytest -q``), so a conversational phrase after
    ``دستور تست مستقل:`` (like ``اتمام کن``) must not become a shell command.
    """
    text = str(value or "").strip().strip("`\"'")
    if not text or len(text) > 500 or "\n" in text or "\r" in text:
        return False
    if not re.search(r"[A-Za-z]", text):
        return False
    first = text.split()[0].strip()
    if not first:
        return False
    lower = first.lower()
    if re.match(r"^(?:[A-Za-z]:[\\/]|\.{0,2}[\\/]|~[\\/])", first):
        return True
    if re.search(r"\.(?:exe|cmd|bat|ps1|py|js|mjs|cjs|sh)$", lower):
        return True
    base = re.split(r"[\\/]", lower)[-1]
    return base in COMMAND_BASENAMES


def command_or_empty(value: Any) -> str:
    text = str(value or "").strip().strip("`\"'")
    return text[:500] if is_command_like(text) else ""


def parse_goal_kwargs(message: str) -> dict[str, Any]:
    """Extract optional acceptance criteria / verify command / time limit from text."""
    raw = _normalize(message)
    out: dict[str, Any] = {}
    criteria = re.search(r"(?:معیار\s*(?:پذیرش|موفقیت)?|acceptance(?:\s+criteria)?)\s*[:：]\s*(.+?)(?=(?:دستور\s*(?:تست|بررسی)|verify|سقف|حداکثر|$))", raw, re.IGNORECASE)
    if criteria:
        out["acceptance_criteria"] = criteria.group(1).strip(" .،,;؛:")[:1200]
    verify = re.search(r"(?:verify(?:\s+command)?|دستور\s*(?:تست|بررسی|تأیید|تایید))\s*[:：]?\s*`([^`]+)`", raw, re.IGNORECASE)
    if not verify:
        verify = re.search(r"(?:verify(?:\s+command)?|دستور\s*(?:تست|بررسی|تأیید|تایید))\s*[:：]\s*(.+?)(?=(?:سقف|حداکثر|$))", raw, re.IGNORECASE)
    if verify:
        command = command_or_empty(verify.group(1))
        if command:
            out["verify_command"] = command
    hours = re.search(r"(?:حداکثر|سقف(?:\s+زمان)?|تا)\s*(\d+(?:\.\d+)?)\s*ساعت", raw)
    if hours:
        out["max_runtime_seconds"] = int(float(hours.group(1)) * 3600)
    return out


def build_goal_prompt(
    *,
    goal: str,
    acceptance_criteria: str,
    verify_command: str,
    project_name: str,
    project_path: str,
    iteration: int,
    attempts: list[dict[str, Any]],
    reference_block: str = "",
    max_runtime_seconds: int = 21600,
) -> str:
    lines = [
        f"[GOAL MODE — attempt {iteration}]",
        "You are in persistent Goal Mode. Do not simply answer the user and stop. Keep working with real tools and real tests until the goal below is actually achieved, or report BLOCKED only for a genuine external blocker.",
        "",
        f"Project: {project_name}",
        f"Working folder: {project_path}",
        f"Goal: {goal}",
    ]
    if acceptance_criteria:
        lines.append(f"Acceptance criteria (must all hold): {acceptance_criteria}")
    else:
        lines.append("Acceptance criteria: the goal must be demonstrably satisfied with concrete evidence from the project; define measurable checks yourself if needed.")
    if verify_command:
        lines.append(f"Independent verification command (Studio runs this after you report REACHED; it must exit 0): {verify_command}")
    lines += [
        f"Time guard for this Goal Mode run: {max_runtime_seconds} seconds of active work (the loop continues across attempts automatically until achieved, blocked, or stopped).",
        "",
        "Rules for this attempt:",
        "1. Actually do the work in the project folder: inspect files, make the required changes, run tests/commands, and try alternative approaches when something fails.",
        "2. Never give up because the task is hard or because one attempt failed. Make concrete progress every attempt.",
        "3. Never claim the goal is reached without real evidence (command output, test results, file changes, measurements).",
        "4. Use the reference library below automatically whenever it is relevant; do not wait for the user to mention it.",
        "5. Do not ask the user questions in the reply. If a genuine external blocker prevents progress (missing credentials/permissions/data only the user can provide), report BLOCKED with the exact blocker.",
        "6. End your response with exactly these four lines (no extra text after them, no code fence):",
        "GOAL_STATUS: REACHED | NOT_REACHED | BLOCKED",
        "GOAL_SUMMARY: one or two sentences about what you did this attempt",
        "GOAL_EVIDENCE: concrete evidence (tests/commands/files/numbers) or empty if none yet",
        "NEXT_STEP: the next concrete step if not reached, or empty if reached",
    ]
    if attempts:
        lines.append("")
        lines.append("Previous attempts (do not repeat the same failed step blindly):")
        for item in attempts[-6:]:
            lines.append(
                f"- Attempt {item.get('iteration')}: {item.get('status')}; summary: {str(item.get('summary') or '')[:260]}; "
                f"evidence: {str(item.get('evidence') or '')[:220]}; next: {str(item.get('next_step') or '')[:180]}"
            )
    if reference_block:
        lines.append("")
        lines.append(reference_block)
    lines.append("")
    lines.append("Start now. Make the best concrete progress toward the goal; when done, finish with the four-line GOAL_STATUS block.")
    return "\n".join(lines)


def parse_goal_attempt(text: str) -> dict[str, Any]:
    raw = str(text or "")
    status_match = re.search(r"GOAL_STATUS\s*[:：]\s*([A-Za-z_\-]+)", raw, re.IGNORECASE)
    status_raw = (status_match.group(1).strip().lower() if status_match else "")
    if status_raw in {"reached", "achieved", "done", "success", "complete", "completed"}:
        status = "reached"
    elif status_raw in {"blocked", "blocker"}:
        status = "blocked"
    else:
        status = "not_reached"

    def field(name: str) -> str:
        match = re.search(rf"{name}\s*[:：]\s*(.+?)(?=\n\s*(?:GOAL_STATUS|GOAL_SUMMARY|GOAL_EVIDENCE|NEXT_STEP)\s*[:：]|\Z)", raw, re.IGNORECASE | re.DOTALL)
        if not match:
            return ""
        value = match.group(1).strip()
        value = re.sub(r"^```+|```+$", "", value).strip()
        return value[:1600]

    return {
        "status": status,
        "summary": field("GOAL_SUMMARY")[:1200],
        "evidence": field("GOAL_EVIDENCE")[:1600],
        "next_step": field("NEXT_STEP")[:800],
        "had_marker": bool(status_match),
    }
