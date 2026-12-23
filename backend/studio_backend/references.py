"""Reference Learning: turn books and documents into durable agent knowledge.

Text is extracted locally (no model tokens), split into overlapping chunks with
lightweight keyword indexes, and retrieved lexically per agent/project scope
when a prompt shares relevant terms or explicitly mentions the reference.
"""

from __future__ import annotations

import html
import io
import re
import zipfile
from collections import Counter
from pathlib import Path

TEXT_EXTENSIONS = {".txt", ".md", ".markdown", ".rst", ".py", ".js", ".ts", ".tsx", ".jsx", ".json", ".csv", ".log", ".yaml", ".yml", ".toml", ".sql", ".xml", ".ini", ".cfg"}
DOCUMENT_EXTENSIONS = TEXT_EXTENSIONS | {".pdf", ".epub", ".docx", ".html", ".htm", ".rtf"}

STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "have", "will", "into", "your", "about", "which", "their", "there", "what", "when", "where", "were", "they", "them", "then", "than", "been", "being", "also", "more", "most", "some", "such", "only", "very", "just", "like", "over", "under", "between", "through", "should", "could", "would", "can", "not", "are", "was", "its", "you", "but", "all", "any", "each", "how", "who", "why", "use", "using", "used", "one", "two",
    "از", "به", "در", "که", "این", "آن", "را", "با", "برای", "است", "هست", "بود", "شد", "می", "های", "ها", "یک", "هم", "یا", "تا", "بر", "اگر", "اما", "چه", "چی", "خود", "کند", "کن", "کنی", "کنید", "شود", "شده", "دارد", "دارند", "ما", "من", "تو", "او", "هایش", "هایم", "روی", "بین", "بعد", "قبل", "همه", "هر", "نه", "بله", "مثل", "طور", "مورد", "درباره", "توسط", "دیگر", "بسیار", "خیلی",
}
WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9_\-]{2,}|[\u0600-\u06FF]{3,}")
CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean_text(text: str) -> str:
    """Remove NUL and non-printable control bytes from extracted/retrieved text.

    PDFs (and some OCR text layers) can contain NUL bytes inside words. They
    are harmless in SQLite but Windows process arguments cannot contain NUL,
    so they must never leak into prompts or reference context.
    """
    cleaned = str(text or "").replace("\x00", "")
    cleaned = CONTROL_CHARS_RE.sub("", cleaned)
    return cleaned.replace("\r\n", "\n").replace("\r", "\n")


def keywords(text: str, limit: int = 14) -> list[str]:
    words = [match.group(0).lower() for match in WORD_RE.finditer(text or "")]
    filtered = [word for word in words if word not in STOPWORDS and not word.isdigit()]
    counts = Counter(filtered)
    # Prefer tokens that are frequent and not overly short.
    scored = sorted(counts.items(), key=lambda pair: (pair[1] * (1 + min(len(pair[0]), 10) / 10.0), pair[0]), reverse=True)
    return [word for word, _count in scored[:limit]]


def _strip_html(raw: str) -> str:
    text = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", raw)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</(p|div|h[1-6]|li|tr|section|article)>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"[ \t]+", " ", text)


def _extract_text_from_bytes_raw(data: bytes, filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader  # type: ignore
        except Exception as exc:
            raise RuntimeError("PDF reference extraction needs pypdf, which is not installed in this runtime.") from exc
        reader = PdfReader(io.BytesIO(data))
        pages = []
        for index, page in enumerate(reader.pages):
            try:
                pages.append(page.extract_text() or "")
            except Exception:
                pages.append("")
            if index > 4000:  # safety guard for pathological files
                break
        text = "\n".join(pages)
        if not text.strip():
            raise RuntimeError("No selectable text was found in this PDF (it may be a scanned image).")
        return text
    if suffix == ".epub":
        parts: list[str] = []
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = sorted(name for name in archive.namelist() if name.lower().endswith((".xhtml", ".html", ".htm", ".xml")))
            for name in names[:1500]:
                try:
                    parts.append(_strip_html(archive.read(name).decode("utf-8", "replace")))
                except Exception:
                    continue
        return "\n\n".join(parts)
    if suffix == ".docx":
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            raw = archive.read("word/document.xml").decode("utf-8", "replace")
        raw = raw.replace("</w:p>", "\n").replace("<w:tab/>", "\t").replace("<w:br/>", "\n")
        text = re.sub(r"<[^>]+>", "", raw)
        return html.unescape(text)
    if suffix in {".html", ".htm"}:
        return _strip_html(data.decode("utf-8", "replace"))
    if suffix == ".rtf":
        raw = data.decode("utf-8", "replace")
        raw = re.sub(r"\\par[d]?", "\n", raw)
        raw = re.sub(r"\\[a-zA-Z]+-?\d* ?", "", raw)
        raw = raw.replace("{", "").replace("}", "")
        return raw
    if suffix in TEXT_EXTENSIONS or not suffix:
        return data.decode("utf-8", "replace")
    # Best-effort fallback: printable text decode for unknown plain formats.
    decoded = data.decode("utf-8", "replace")
    return decoded if sum(1 for ch in decoded[:2000] if ch.isprintable()) / max(1, len(decoded[:2000])) > 0.85 else ""


def extract_text_from_bytes(data: bytes, filename: str) -> str:
    return clean_text(_extract_text_from_bytes_raw(data, filename))


def chunk_text(text: str, chunk_chars: int = 1500, overlap: int = 180) -> list[str]:
    normalized = re.sub(r"[ \t]+", " ", clean_text(text))
    normalized = re.sub(r"\n{3,}", "\n\n", normalized).strip()
    if not normalized:
        return []
    # Split into paragraphs, then sentences, to avoid cutting mid-sentence where possible.
    pieces = [piece.strip() for piece in re.split(r"\n{2,}|(?<=[.!?؟।])\s+", normalized) if piece.strip()]
    chunks: list[str] = []
    current = ""
    for piece in pieces:
        if len(piece) > chunk_chars:
            if current:
                chunks.append(current.strip())
                current = ""
            for start in range(0, len(piece), chunk_chars - overlap):
                part = piece[start : start + chunk_chars].strip()
                if part:
                    chunks.append(part)
                if start + chunk_chars >= len(piece):
                    break
            continue
        if current and len(current) + 1 + len(piece) > chunk_chars:
            chunks.append(current.strip())
            tail = current[-overlap:] if overlap and len(current) > overlap else ""
            current = (tail + "\n" + piece).strip()
        else:
            current = (current + "\n" + piece).strip() if current else piece
        if len(chunks) >= 6000:
            break
    if current:
        chunks.append(current.strip())
    return chunks[:6000]


def summarize(text: str, limit: int = 420) -> str:
    text = clean_text(text)
    sentences = [part.strip() for part in re.split(r"(?<=[.!?؟।])\s+|\n+", text or "") if len(part.strip()) > 25]
    if not sentences:
        return re.sub(r"\s+", " ", text or "")[:limit]
    terms = set(keywords(text, limit=30))
    pool = sentences[:400]

    def words_of(sentence: str) -> set[str]:
        return {match.group(0).lower() for match in WORD_RE.finditer(sentence)}

    chosen: list[tuple[int, str]] = []
    chosen_words: list[set[str]] = []
    while len(chosen) < 3:
        best: tuple[float, int, str] | None = None
        for index, sentence in enumerate(pool):
            if any(index == picked[0] for picked in chosen):
                continue
            sentence_words = words_of(sentence)
            if chosen_words:
                last = chosen_words[-1]
                jaccard = len(sentence_words & last) / max(1, len(sentence_words | last))
                if jaccard > 0.5:
                    continue
            score = len(sentence_words & terms) + (0.8 if index < 6 else 0.0) - min(len(sentence), 320) / 900.0
            if best is None or score > best[0]:
                best = (score, index, sentence)
        if best is None:
            break
        chosen.append((best[1], best[2]))
        chosen_words.append(words_of(best[2]))
    summary = " ".join(sentence for _index, sentence in sorted(chosen, key=lambda pair: pair[0]))
    return summary[: limit - 1] + "…" if len(summary) > limit else summary


def document_text_from_path(path: Path) -> str:
    return extract_text_from_bytes(path.read_bytes(), path.name)
