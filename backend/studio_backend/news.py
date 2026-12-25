"""Fresh-news lookup for ordinary chat in Studio Beta.

Uses public RSS feeds (Google News search/top stories plus BBC/Euronews/NPR fallbacks, no API key, no
account, read-only GET) and returns a small structured digest. All network errors are reported honestly
and never raised into the chat loop.
"""

from __future__ import annotations

import html
import re
import time
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote_plus, urlparse

import httpx

GOOGLE_NEWS_RSS = "https://news.google.com/rss"
LOCALES: dict[str, tuple[str, str, str]] = {
    "fa": ("fa", "IR", "IR:fa"),
    "en": ("en-US", "US", "US:en"),
    "ar": ("ar", "SA", "SA:ar"),
    "tr": ("tr", "TR", "TR:tr"),
    "ru": ("ru", "RU", "RU:ru"),
    "hi": ("hi", "IN", "IN:hi"),
}
FALLBACK_FEEDS: dict[str, list[tuple[str, str]]] = {
    "fa": [("bbc-persian-rss", "https://feeds.bbci.co.uk/persian/rss.xml"), ("euronews-fa-rss", "https://parsi.euronews.com/rss")],
    "en": [("bbc-news-rss", "https://feeds.bbci.co.uk/news/rss.xml"), ("npr-news-rss", "https://feeds.npr.org/1001/rss.xml")],
    "ar": [("bbc-arabic-rss", "https://feeds.bbci.co.uk/arabic/rss.xml")],
    "tr": [("bbc-turkce-rss", "https://feeds.bbci.co.uk/turkce/rss.xml")],
    "ru": [("bbc-russian-rss", "https://feeds.bbci.co.uk/russian/rss.xml")],
    "hi": [("bbc-hindi-rss", "https://feeds.bbci.co.uk/hindi/rss.xml")],
}
SOURCE_LABELS: dict[str, str] = {
    "google-news-rss": "Google News",
    "bbc-persian-rss": "BBC Persian",
    "euronews-fa-rss": "Euronews فارسی",
    "bbc-news-rss": "BBC News",
    "npr-news-rss": "NPR",
    "bbc-arabic-rss": "BBC عربي",
    "bbc-turkce-rss": "BBC Türkçe",
    "bbc-russian-rss": "BBC Русский",
    "bbc-hindi-rss": "BBC हिंदी",
}
_NEWS_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; NeuroForgeStudio/2.0; news-reader)",
    "Accept": "application/rss+xml, application/xml, text/xml, */*",
}
PERSIAN_STOPWORDS = {
    "امروز", "امروزه", "امشب", "الان", "فعلا", "فعلاً", "لطفا", "لطفاً", "میشه", "می‌شه", "میتونی", "می‌تونی",
    "برام", "واسم", "برای", "من", "از", "در", "به", "رو", "را", "چه", "چی", "چیه", "چیست", "چیا", "خبر",
    "خبری", "خبرها", "خبرو", "خبرهای", "اخبار", "آخرین", "جدید", "جدیدترین", "تازه", "تازه‌ترین", "مهم", "مهم‌ترین",
    "مهمترین", "دنیا", "جهان", "ایران", "فوری", "رویداد", "رویدادها", "کن", "کنی", "کنید", "بگو", "بده", "بگیر",
    "بیار", "پیدا", "جمع", "گزارش", "یه", "یک", "این", "اون", "هست", "بوده", "شد", "چند", "تا", "اگه", "اگر",
    "درباره", "دربارهٔ", "راجع", "خلاصه", "بخوان", "بخوانی", "خبرت", "خبره", "دیگه", "هم", "و",
}
ENGLISH_STOPWORDS = {
    "whats", "what's", "what", "is", "are", "the", "news", "latest", "today", "current", "recent", "top", "headlines",
    "breaking", "find", "me", "some", "tell", "about", "on", "for", "in", "of", "world", "please", "give", "show",
    "get", "happened", "new", "update", "updates", "with", "and", "any", "headline", "now", "story", "stories",
}
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]+")
_TAG_RE = re.compile(r"<[^>]+>")


def _clean_text(value: Any, limit: int = 200) -> str:
    text = html.unescape(_TAG_RE.sub(" ", str(value or "")))
    text = _CONTROL_RE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()[:limit]


def _safe_link(value: Any) -> str:
    url = str(value or "").strip()
    try:
        parsed = urlparse(url)
    except Exception:
        return ""
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    return url[:500]


def _locale(language: str) -> tuple[str, str, str]:
    code = (str(language or "fa").strip().lower()[:2]) or "fa"
    return LOCALES.get(code, LOCALES["en"])


def extract_news_query(message: str, language: str = "fa") -> str:
    """Pull a short topic query out of a conversational news request (empty = top headlines)."""
    raw = _CONTROL_RE.sub(" ", str(message or ""))
    raw = re.sub(r"[?؟!.,،؛;:\"'«»()\[\]{}]", " ", raw)
    lang = (str(language or "fa").strip().lower()[:2]) or "fa"
    stop = PERSIAN_STOPWORDS if lang == "fa" else ENGLISH_STOPWORDS
    tokens: list[str] = []
    for token in raw.split():
        key = token.strip("\u200c").lower()
        if lang != "fa" and key.endswith("'s"):
            key = key[:-2]
        if not key or key in stop or len(key) < 2:
            continue
        tokens.append(token.strip("\u200c"))
    return " ".join(tokens)[:100].strip()


def _parse_rss(text: str, limit: int = 5) -> list[dict[str, str]]:
    root = ET.fromstring(text.strip())
    items: list[dict[str, str]] = []
    seen: set[str] = set()
    for node in root.findall(".//item"):
        raw_title = _clean_text(node.findtext("title"), 220)
        if not raw_title:
            continue
        source = _clean_text(node.findtext("source"), 80)
        title = raw_title
        if " - " in raw_title:
            maybe_title, maybe_source = raw_title.rsplit(" - ", 1)
            if len(maybe_title.strip()) >= 8 and len(maybe_source.strip()) <= 60:
                title, tail_source = maybe_title.strip(), maybe_source.strip()
                source = source or tail_source
        if not title or title.lower() in seen:
            continue
        seen.add(title.lower())
        link = _safe_link(node.findtext("link"))
        if not source and link:
            source = urlparse(link).netloc.removeprefix("www.")
        items.append({
            "title": title[:180],
            "source": (source or "RSS")[:80],
            "published": _clean_text(node.findtext("pubDate"), 60),
            "link": link,
        })
        if len(items) >= max(1, min(int(limit or 5), 12)):
            break
    return items


def _fetch_feed(url: str, timeout: float) -> tuple[str | None, str]:
    try:
        response = httpx.get(url, timeout=timeout, follow_redirects=True, headers=_NEWS_HEADERS)
        response.raise_for_status()
        return response.text, ""
    except Exception as exc:  # noqa: BLE001
        return None, f"{type(exc).__name__}: {str(exc)[:120]}"


def _matches_query(items: list[dict[str, str]], query: str, language: str) -> list[dict[str, str]]:
    tokens = [tok for tok in query.lower().split() if len(tok) >= 2]
    if not tokens:
        return items
    if (language or "")[:2] == "fa":
        tokens = [tok.strip("\u200c") for tok in tokens if len(tok.strip("\u200c")) >= 3] or tokens
    return [item for item in items if any(tok in f"{item.get('title', '')} {item.get('source', '')}".lower() for tok in tokens)]


def fetch_news(query: str = "", *, language: str = "fa", limit: int = 5, timeout: float = 5.0) -> dict[str, Any]:
    """Fetch fresh headlines from public RSS feeds. Never raises."""
    lang = (str(language or "fa").strip().lower()[:2]) or "fa"
    hl, gl, ceid = _locale(lang)
    clean_query = " ".join(str(query or "").split())[:120]
    if clean_query:
        google_url = f"{GOOGLE_NEWS_RSS}/search?q={quote_plus(clean_query)}&hl={hl}&gl={gl}&ceid={ceid}"
    else:
        google_url = f"{GOOGLE_NEWS_RSS}?hl={hl}&gl={gl}&ceid={ceid}"
    result: dict[str, Any] = {
        "ok": False,
        "query": clean_query,
        "language": lang,
        "items": [],
        "source": "google-news-rss",
        "source_label": SOURCE_LABELS["google-news-rss"],
        "source_url": google_url,
        "fetched_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "error": "",
    }
    budget = max(2.5, float(timeout or 5.0))
    deadline = time.monotonic() + budget
    errors: list[str] = []
    cap = max(1, min(int(limit or 5), 8))
    attempts: list[tuple[str, str]] = [("google-news-rss", google_url)]
    local_feeds = FALLBACK_FEEDS.get(lang) or FALLBACK_FEEDS["en"]
    if lang != "en":
        # Persian/Arabic/Turkish/... top stories read much better from localized public feeds; Google News
        # search stays available for topic queries and as a fallback.
        attempts = [*local_feeds, ("google-news-rss", google_url)]
    else:
        attempts = [("google-news-rss", google_url), *local_feeds]
    for source_name, url in attempts:
        remaining = deadline - time.monotonic()
        if remaining < 0.7:
            errors.append("time budget exhausted")
            break
        body, error = _fetch_feed(url, max(1.0, min(4.5, remaining)))
        if not body:
            if error:
                errors.append(f"{source_name}: {error}")
            continue
        try:
            parsed = _parse_rss(body, limit=14)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{source_name}: parse {type(exc).__name__}")
            continue
        matched = _matches_query(parsed, clean_query, lang)
        if matched:
            result.update({
                "ok": True,
                "items": matched[:cap],
                "source": source_name,
                "source_label": SOURCE_LABELS.get(source_name, source_name),
                "source_url": url,
            })
            return result
        errors.append(f"{source_name}: {'no match' if clean_query else 'empty feed'}")
    result["error"] = " | ".join(errors)[:320] or "no fresh headlines available"
    return result


def format_news_digest(result: dict[str, Any], language: str = "fa") -> str:
    """Deterministic, readable fallback digest built from fetched headlines."""
    lang = (str(language or "fa").strip().lower()[:2]) or "fa"
    fa = lang == "fa"
    items = [item for item in (result.get("items") if isinstance(result.get("items"), list) else []) if isinstance(item, dict) and item.get("title")]
    query = _clean_text(result.get("query"), 100)
    source_label = _clean_text(result.get("source_label") or SOURCE_LABELS.get(str(result.get("source") or ""), ""), 40) or "Google News"
    if not items:
        if fa:
            return "🗞 الان نتوانستم خبر تازه‌ای بگیرم؛ اتصال به سرویس خبر برقرار نشد. هر وقت شبکه در دسترس بود دوباره بپرس تا خبرها را برایت بیاورم."
        return "🗞 I couldn't fetch fresh headlines right now; the news service wasn't reachable. Ask again once you're online."
    if fa:
        header = f"🗞 تازه‌ترین خبرها دربارهٔ «{query}» (منبع: {source_label}):" if query else f"🗞 تازه‌ترین خبرها (منبع: {source_label}):"
    else:
        header = f"🗞 Latest headlines about \"{query}\" (source: {source_label}):" if query else f"🗞 Latest headlines (source: {source_label}):"
    lines = [header]
    for index, item in enumerate(items[:6], 1):
        title = _clean_text(item.get("title"), 180)
        source = _clean_text(item.get("source"), 80)
        link = _safe_link(item.get("link"))
        lines.append(f"{index}. {title}" + (f" — {source}" if source else ""))
        if link:
            lines.append(f"   {link}")
    return "\n".join(lines)


__all__ = ["extract_news_query", "fetch_news", "format_news_digest"]
