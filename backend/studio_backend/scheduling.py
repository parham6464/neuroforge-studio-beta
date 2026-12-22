"""Schedule parsing and next-run computation for Studio cron jobs.

No third-party scheduler is required: jobs are persisted in SQLite, ticks are
local, and ``next_run_at`` is always stored as a UTC ISO timestamp. Wall-clock
schedules (daily / weekly / cron) are evaluated in the computer's local
timezone; interval schedules are elapsed-time based.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any

WEEKDAYS_FA = {
    0: "دوشنبه",
    1: "سه‌شنبه",
    2: "چهارشنبه",
    3: "پنجشنبه",
    4: "جمعه",
    5: "شنبه",
    6: "یکشنبه",
}
WEEKDAYS_EN = {0: "Mon", 1: "Tue", 2: "Wed", 3: "Thu", 4: "Fri", 5: "Sat", 6: "Sun"}
WEEKDAY_WORDS_FA = [
    ("یکشنبه", 6),
    ("شنبه", 5),
    ("دوشنبه", 0),
    ("سه‌شنبه", 1),
    ("سه شنبه", 1),
    ("سه‌شنبه‌ها", 1),
    ("چهارشنبه", 2),
    ("پنجشنبه", 3),
    ("پنج‌شنبه", 3),
    ("جمعه", 4),
]
WEEKDAY_WORDS_EN = [
    ("monday", 0), ("mon", 0), ("tuesday", 1), ("tue", 1), ("tues", 1),
    ("wednesday", 2), ("wed", 2), ("thursday", 3), ("thu", 3), ("thur", 3), ("thurs", 3),
    ("friday", 4), ("fri", 4), ("saturday", 5), ("sat", 5), ("sunday", 6), ("sun", 6),
]
FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
NUMBER_WORDS_FA = {
    "نیم": 0.5, "یک": 1, "یه": 1, "دو": 2, "سه": 3, "چهار": 4, "پنج": 5,
    "شش": 6, "شیش": 6, "هفت": 7, "هشت": 8, "نه": 9, "ده": 10, "دوازده": 12,
    "بیست و چهار": 24, "بیست‌وچهار": 24,
}
PERIOD_SECONDS = {"second": 1, "minute": 60, "hour": 3600, "day": 86400}


def _local_tz():
    return datetime.now().astimezone().tzinfo or UTC


def to_iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat(timespec="seconds")


def parse_iso(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_local_tz())
    return dt.astimezone(UTC)


def _fa_to_en_digits(text: str) -> str:
    return (text or "").translate(FA_DIGITS)


def _normalize(text: str) -> str:
    return _fa_to_en_digits((text or "").replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ").strip())


def _parse_field(token: str, low: int, high: int) -> set[int]:
    values: set[int] = set()
    token = token.strip()
    if not token:
        raise ValueError("Empty cron field.")
    for part in token.split(","):
        part = part.strip()
        if not part:
            raise ValueError("Empty cron list item.")
        step = 1
        base = part
        if "/" in part:
            base, raw_step = part.split("/", 1)
            step = int(raw_step)
            if step < 1:
                raise ValueError("Cron step must be positive.")
        if base in {"*", "?"}:
            start, end = low, high
        elif "-" in base:
            raw_a, raw_b = base.split("-", 1)
            start, end = int(raw_a), int(raw_b)
        else:
            start = end = int(base)
        if start > end or start < low or end > high:
            raise ValueError(f"Cron field out of range: {part} (allowed {low}-{high}).")
        values.update(range(start, end + 1, step))
    return values


def parse_cron(expr: str) -> dict[str, Any]:
    fields = str(expr or "").split()
    if len(fields) != 5:
        raise ValueError("Cron expression must have 5 fields (minute hour day-of-month month day-of-week).")
    minute = _parse_field(fields[0], 0, 59)
    hour = _parse_field(fields[1], 0, 23)
    dom = _parse_field(fields[2], 1, 31)
    month = _parse_field(fields[3], 1, 12)
    raw_dow = _parse_field(fields[4].replace("7", "0") if fields[4] not in {"*", "?"} else fields[4], 0, 6) if fields[4] not in {"*", "?"} else set(range(0, 7))
    # Normalize Sunday=0..Saturday=6 (cron) into Python Monday=0..Sunday=6.
    dow = {(value - 1) % 7 for value in raw_dow}
    return {"minute": minute, "hour": hour, "dom": dom, "month": month, "dow": dow}


def _time_from_text(value: str) -> tuple[int, int] | None:
    match = re.match(r"^\s*([01]?\d|2[0-3])(?::([0-5]\d))?\s*$", str(value or ""))
    if not match:
        return None
    return int(match.group(1)), int(match.group(2) or 0)


def validate_time(value: str) -> str:
    parsed = _time_from_text(value)
    if parsed is None:
        raise ValueError("time_of_day must use 24-hour HH:MM format.")
    return f"{parsed[0]:02d}:{parsed[1]:02d}"


def _extract_clock(text: str) -> tuple[int, int] | None:
    normalized = _normalize(text)
    lowered = normalized.lower()
    # Explicit HH:MM first (also covers "18:30").
    match = re.search(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?!\d)", normalized)
    if match:
        return int(match.group(1)), int(match.group(2))
    # Persian "ساعت 9" / "ساعت ۹:۳۰".
    match = re.search(r"(?:ساعت|at)\s*([01]?\d|2[0-3])(?::([0-5]\d))?", lowered)
    if match:
        return int(match.group(1)), int(match.group(2) or 0)
    # 12-hour with صبح / عصر / شب / am / pm.
    match = re.search(r"(?<!\d)([1-9]|1[0-2])\s*(صبح|بعدازظهر|بعد از ظهر|ظهر|عصر|شب|am|pm)(?!\w)", lowered)
    if match:
        hour = int(match.group(1))
        marker = match.group(2)
        if marker in {"بعدازظهر", "بعد از ظهر", "عصر", "شب", "pm"}:
            if hour != 12:
                hour = (hour % 12) + 12
        elif marker in {"صبح", "am"} and hour == 12:
            hour = 0
        return hour, 0
    return None


def _extract_weekdays(text: str) -> list[int]:
    lowered = _normalize(text).lower()
    found: list[int] = []
    for word, value in sorted(WEEKDAY_WORDS_FA, key=lambda item: len(item[0]), reverse=True):
        if word in lowered and value not in found:
            found.append(value)
    for word, value in sorted(WEEKDAY_WORDS_EN, key=lambda item: len(item[0]), reverse=True):
        if re.search(rf"(?<![a-z]){re.escape(word)}(?![a-z])", lowered) and value not in found:
            found.append(value)
    return found


def _parse_amount(text: str) -> float | None:
    text = _normalize(text).strip()
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return float(text)
    for word, value in sorted(NUMBER_WORDS_FA.items(), key=lambda item: len(item[0]), reverse=True):
        if re.search(rf"(?<![\w\u0600-\u06FF]){re.escape(word)}(?![\w\u0600-\u06FF])", text):
            return float(value)
    return None


def _extract_interval(text: str) -> int | None:
    normalized = _normalize(text)
    lowered = normalized.lower()
    unit_map = [
        (r"ثانیه|ثانیه‌ای|sec(?:ond)?s?", 1),
        (r"دقیقه|دقیقه‌ای|min(?:ute)?s?|mins?", 60),
        (r"ساعت|ساعت‌ی|hour|hours|hrs?", 3600),
        (r"روز|روزانه|day|days", 86400),
    ]
    # Numeric: "هر 3 ساعت", "every 2 hours", "every 30 minutes".
    for unit_re, multiplier in unit_map:
        match = re.search(rf"(?:هر|every)\s+(\d+(?:\.\d+)?)\s*(?:{unit_re})(?:\s+یک\s+بار|\s+یه\s+بار)?", lowered)
        if match:
            amount = float(match.group(1))
            seconds = int(round(amount * multiplier))
            if seconds >= 1:
                return seconds
    # Word numbers: "هر دو ساعت", "هر نیم ساعت".
    for unit_re, multiplier in unit_map:
        match = re.search(rf"(?:هر|every)\s+([\u0600-\u06FF\s]+?)\s*(?:{unit_re})(?:\s+یک\s+بار|\s+یه\s+بار)?(?=\s|$|[،,.:؛;])", lowered)
        if match:
            amount = _parse_amount(match.group(1))
            if amount is not None:
                seconds = int(round(amount * multiplier))
                if seconds >= 1:
                    return seconds
    # "هر ساعت" / "ساعتی" / "هر دقیقه".
    if re.search(r"(?:^|\s)هر\s+ساعت(?:\s|$)", lowered) or "ساعتی" in lowered:
        return 3600
    if re.search(r"(?:^|\s)هر\s+دقیقه(?:\s|$)", lowered):
        return 60
    return None


def has_schedule_intent(text: str) -> bool:
    """Return True when the message asks to schedule recurring work.

    Prevents ordinary phrases such as «گزارش روزانه» (a daily report as a
    noun) from being misread as a cron request.
    """
    lowered = _normalize(text).lower()
    if not lowered:
        return False
    if re.search(r"cron|کرون", lowered):
        return True
    if re.search(
        r"هر\s+(?:روز(?:ه)?|هفته|ساعت|دقیقه|ثانیه|\d|نیم|یک|یه|دو|سه|چهار|پنج|شش|هفت|هشت|نه|ده|دوازده)|"
        r"ساعتی|روزانه\s+ساعت|هفتگی\s+ساعت|\bevery\s+(?:\d+|day|week|hour|minute)|\beach\s+day\b|\bdaily\s+at\b|\bweekly\s+at\b|"
        r"(?:^|[،,.;]\s*)(?:روزانه|هفتگی|daily|weekly)(?:\s+ساعت|\s+از|\s+در|\s+بعد)?",
        lowered,
    ):
        return True
    if re.search(r"^(?:لطفا\s+|لطفاً\s+|از\s+این\s+به\s+بعد\s+|از\s+حالا\s+|بعد\s+از\s+این\s+)?(?:روزانه|هفتگی|daily|weekly)(?:\s|$|[،,.:])", lowered):
        return True
    return False


def parse_schedule_text(message: str) -> dict[str, Any] | None:
    """Best-effort extraction of a recurring schedule from natural language.

    Returns normalized schedule fields plus ``prompt`` (the work left after the
    schedule phrase is removed) and ``matched``. Returns ``None`` when the text
    does not look like a recurring schedule.
    """
    raw = _normalize(message)
    lowered = raw.lower()
    if not raw or not has_schedule_intent(raw):
        return None

    cron_match = re.search(r"(?i)(?:cron|کرون)\s*[:\-]?\s*([0-9*,/\-?]+\s+[0-9*,/\-?]+\s+[0-9*,/\-?]+\s+[0-9*,/\-?]+\s+[0-9*,/\-?]+)", raw)
    weekly_re = r"هر\s+هفته|هفتگی|هفته\s+ای|weekly|every\s+week"
    daily_re = r"هر\s+روز|روزانه|هر\s+روزه|هر\s+صبح|هر\s+عصر|هر\s+شب|dayli|every\s+day|each\s+day|\bdaily\b"
    interval = _extract_interval(raw)

    schedule: dict[str, Any] | None = None
    remove_patterns: list[str] = []

    if cron_match and (cron_match.start() <= 2 or re.search(r"(?:^|\s)(?:هر|یک|بعد|لطفا|please)", lowered[: cron_match.start() + 8])):
        expr = re.sub(r"\s+", " ", cron_match.group(1)).strip()
        schedule = {"schedule_kind": "cron", "cron_expr": expr, "time_of_day": "", "weekdays": [], "interval_seconds": 0}
        remove_patterns.append(re.escape(cron_match.group(0)))
    elif re.search(weekly_re, lowered):
        clock = _extract_clock(raw) or (9, 0)
        days = _extract_weekdays(raw) or [5]  # Saturday (Iranian week start) by default.
        schedule = {"schedule_kind": "weekly", "cron_expr": "", "time_of_day": f"{clock[0]:02d}:{clock[1]:02d}", "weekdays": days, "interval_seconds": 0}
    elif re.search(daily_re, lowered):
        clock = _extract_clock(raw) or (9, 0)
        if not _extract_clock(raw):
            if "عصر" in lowered:
                clock = (18, 0)
            elif "شب" in lowered:
                clock = (21, 0)
            elif "صبح" in lowered:
                clock = (8, 0)
        schedule = {"schedule_kind": "daily", "cron_expr": "", "time_of_day": f"{clock[0]:02d}:{clock[1]:02d}", "weekdays": [], "interval_seconds": 0}
    elif interval is not None:
        schedule = {"schedule_kind": "interval", "cron_expr": "", "time_of_day": "", "weekdays": [], "interval_seconds": max(1, interval)}

    if schedule is None:
        return None

    # Build a cleaned task prompt by removing schedule tokens from the message.
    cleaned = raw
    if cron_match:
        cleaned = cleaned.replace(cron_match.group(0), " ")
    cleaned = re.sub(r"(?i)(?:هر|every)\s+\d+(?:\.\d+)?\s*(?:ثانیه|دقیقه|ساعت|روز|sec(?:ond)?s?|min(?:ute)?s?|mins?|hours?|hrs?|days?)(?:\s+یک\s+بار|\s+یه\s+بار)?", " ", cleaned)
    cleaned = re.sub(r"(?i)(?:هر|every)\s+(?:نیم|یک|یه|دو|سه|چهار|پنج|شش|شیش|هفت|هشت|نه|ده|دوازده|بیست\s+و\s+چهار)\s*(?:ثانیه|دقیقه|ساعت|روز|seconds?|minutes?|hours?|days?)(?:\s+یک\s+بار|\s+یه\s+بار)?", " ", cleaned)
    cleaned = re.sub(r"(?i)(?:هر\s+ساعت|هر\s+دقیقه|ساعتی)(?:\s+یک\s+بار|\s+یه\s+بار)?", " ", cleaned)
    cleaned = re.sub(r"(?i)هر\s+روز(?:ه)?|روزانه|هر\s+هفته|هفتگی|هفته\s+ای|هر\s+(?:صبح|عصر|شب)|\bevery\s+day\b|\beach\s+day\b|\bdaily\b|\bevery\s+week\b|\bweekly\b", " ", cleaned)
    # Time expressions (with optional صبح / عصر / am / pm marker).
    cleaned = re.sub(r"(?i)(?:ساعت|at)\s*[0-9۰-۹]{1,2}(?::[0-9۰-۹]{2})?\s*(?:صبح|بعدازظهر|بعد\s+از\s+ظهر|ظهر|عصر|شب|am|pm)?", " ", cleaned)
    cleaned = re.sub(r"(?<!\d)[01]?\d:[0-5]\d(?!\d)\s*(?:صبح|بعدازظهر|بعد\s+از\s+ظهر|ظهر|عصر|شب|am|pm)?", " ", cleaned)
    cleaned = re.sub(r"(?i)(?<!\d)(?:[1-9]|1[0-2])\s*(?:صبح|بعدازظهر|بعد\s+از\s+ظهر|ظهر|عصر|شب|am|pm)(?!\w)", " ", cleaned)
    cleaned = re.sub(r"(?i)(?:یک|یه)\s+بار|هر\s+بار|هر\s+دفعه|once\s+a", " ", cleaned)
    # Weekday names (only as standalone words, not inside a task phrase).
    cleaned = re.sub(r"(?i)(?:یکشنبه|شنبه|دوشنبه|سه\s*شنبه|چهارشنبه|پنج\s*شنبه|پنجشنبه|جمعه)(?:\s*ها[یي]?)?(?=\s|$|[،,.:؛;])", " ", cleaned)
    cleaned = re.sub(r"(?i)(?:روزهای?|هر)\s+(?:یکشنبه|شنبه|دوشنبه|سه\s*شنبه|چهارشنبه|پنج\s*شنبه|پنجشنبه|جمعه)(?:\s*ها[یي]?)?", " ", cleaned)
    cleaned = re.sub(r"(?i)\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|mon|tue|wed|thu|fri|sat|sun)\b", " ", cleaned)
    cleaned = re.sub(r"(?i)^\s*(?:لطفا|لطفاً|please|از\s+این\s+به\s+بعد|از\s+حالا|بعد\s+از\s+این)\s*[،,:；;]?\s*", "", cleaned)
    cleaned = re.sub(r"(?i)^\s*(?:این\s+کار(?:ی)?\s*(?:را|رو)?|کار\s+زیر\s*(?:را|رو)?|وظیفه\s*(?:را|رو)?|task|to\s+do|do\s+this)\s*(?:انجام\s+بده|بکن|اجرا\s+کن|را|رو)?\s*[،,:：]?\s*", "", cleaned)
    cleaned = re.sub(r"(?i)^\s*(?:را|رو|و|که)\s+", "", cleaned)
    cleaned = re.sub(r"(?i)^\s*(?:انجام\s+بده|اجرا\s+کن|run|do)\s*[:：]\s*", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" \t\r\n:،,؛;.-–—")
    cleaned = re.sub(r"\s+([،,؛;:])", r"\1", cleaned)
    schedule["prompt"] = cleaned[:2000]
    schedule["matched"] = True
    return schedule


def normalize_job(data: dict[str, Any], *, existing: dict[str, Any] | None = None) -> dict[str, Any]:
    """Validate and normalize schedule fields (without project/agent metadata)."""
    base = dict(existing or {})
    merged = {**base, **{key: value for key, value in (data or {}).items() if value is not None}}
    kind = str(merged.get("schedule_kind") or "interval").strip().lower()
    if kind not in {"interval", "daily", "weekly", "cron"}:
        raise ValueError("schedule_kind must be interval, daily, weekly or cron.")
    interval_seconds = 0
    time_of_day = ""
    weekdays: list[int] = []
    cron_expr = ""
    if kind == "interval":
        try:
            interval_seconds = int(float(merged.get("interval_seconds") or 3600))
        except (TypeError, ValueError) as exc:
            raise ValueError("interval_seconds must be a number.") from exc
        if interval_seconds < 1 or interval_seconds > 30 * 86400:
            raise ValueError("interval_seconds must be between 1 second and 30 days.")
    elif kind in {"daily", "weekly"}:
        time_of_day = validate_time(str(merged.get("time_of_day") or "09:00"))
        if kind == "weekly":
            raw_days = merged.get("weekdays") or [5]
            if not isinstance(raw_days, (list, tuple)):
                raw_days = [raw_days]
            for raw in raw_days:
                try:
                    value = int(raw)
                except (TypeError, ValueError) as exc:
                    raise ValueError("weekdays must be numbers 0 (Monday) to 6 (Sunday).") from exc
                if value < 0 or value > 6:
                    raise ValueError("weekdays must be numbers 0 (Monday) to 6 (Sunday).")
                if value not in weekdays:
                    weekdays.append(value)
            if not weekdays:
                raise ValueError("Choose at least one weekday for a weekly schedule.")
    else:
        cron_expr = re.sub(r"\s+", " ", str(merged.get("cron_expr") or "").strip())
        if not cron_expr:
            raise ValueError("cron_expr is required for a cron schedule.")
        parse_cron(cron_expr)
    return {
        "schedule_kind": kind,
        "interval_seconds": interval_seconds,
        "time_of_day": time_of_day,
        "weekdays": weekdays,
        "cron_expr": cron_expr,
    }


def compute_next_run(job: dict[str, Any], after: datetime | None = None) -> datetime:
    after_utc = (after or datetime.now(UTC))
    if after_utc.tzinfo is None:
        after_utc = after_utc.replace(tzinfo=UTC)
    after_utc = after_utc.astimezone(UTC)
    kind = str(job.get("schedule_kind") or "interval")
    if kind == "interval":
        seconds = max(1, int(job.get("interval_seconds") or 3600))
        return after_utc + timedelta(seconds=seconds)
    tz = _local_tz()
    local_now = after_utc.astimezone(tz)
    if kind in {"daily", "weekly"}:
        hour, minute = _time_from_text(str(job.get("time_of_day") or "09:00")) or (9, 0)
        if kind == "daily":
            candidate = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if candidate <= local_now:
                candidate = candidate + timedelta(days=1)
            return candidate.astimezone(UTC)
        allowed = {int(day) for day in (job.get("weekdays") or [5])}
        for offset in range(0, 9):
            day = local_now.date() + timedelta(days=offset)
            if day.weekday() not in allowed:
                continue
            candidate = datetime(day.year, day.month, day.day, hour, minute, tzinfo=tz)
            if candidate > local_now:
                return candidate.astimezone(UTC)
        raise ValueError("Unable to compute next weekly run.")
    if kind == "cron":
        cron = parse_cron(str(job.get("cron_expr") or ""))
        start_local = local_now.replace(second=0, microsecond=0) + timedelta(minutes=1)
        for day_offset in range(0, 370):
            day = start_local.date() + timedelta(days=day_offset)
            if day.month not in cron["month"] or day.day not in cron["dom"] or day.weekday() not in cron["dow"]:
                continue
            for hour in sorted(cron["hour"]):
                for minute in sorted(cron["minute"]):
                    candidate = datetime(day.year, day.month, day.day, hour, minute, tzinfo=tz)
                    if candidate >= start_local:
                        return candidate.astimezone(UTC)
        raise ValueError("Cron expression has no occurrence in the next year.")
    raise ValueError("Unknown schedule kind.")


def describe_schedule(job: dict[str, Any]) -> str:
    kind = str(job.get("schedule_kind") or "interval")
    if kind == "interval":
        seconds = int(job.get("interval_seconds") or 0)
        if seconds and seconds % 3600 == 0:
            return f"هر {seconds // 3600} ساعت"
        if seconds and seconds % 60 == 0:
            return f"هر {seconds // 60} دقیقه"
        return f"هر {seconds} ثانیه"
    if kind == "daily":
        return f"هر روز ساعت {job.get('time_of_day') or '09:00'}"
    if kind == "weekly":
        days = sorted(int(day) for day in (job.get("weekdays") or [5]))
        names = "، ".join(WEEKDAYS_FA.get(day, str(day)) for day in days)
        return f"هر هفته {names} ساعت {job.get('time_of_day') or '09:00'}"
    if kind == "cron":
        return f"Cron: {job.get('cron_expr') or ''}"
    return kind
