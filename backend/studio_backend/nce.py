"""NCE — NeuroForge Code Environment backend services.

File explorer/editing primitives, project-wide search, static diagnostics/format,
Runtime & Toolchain Intelligence (auto-discovery, project-local interpreter priority,
manual overrides, no automatic installs), run configurations, real process runner,
Python pdb debug sessions and shell sessions for the integrated terminal.
"""
from __future__ import annotations

import ast
import base64
import difflib
import json
import mimetypes
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
SKIP_DIRS = {".git", ".hg", ".svn", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", ".venv", "venv", "env", "runtime-dist", "release", "build", "dist", ".next", ".nuxt", ".cache", ".neuroforge", ".idea", "AppData"}
TEXT_EXTS = {".py", ".pyw", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".json", ".jsonc", ".html", ".htm", ".css", ".scss", ".sass", ".less", ".md", ".mdx", ".txt", ".yml", ".yaml", ".toml", ".ini", ".cfg", ".env", ".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd", ".sql", ".xml", ".svg", ".vue", ".svelte", ".dart", ".go", ".rs", ".java", ".kt", ".kts", ".c", ".h", ".cpp", ".cc", ".cxx", ".hpp", ".cs", ".php", ".rb", ".swift", ".lua", ".r", ".pl", ".graphql", ".gql", ".proto", ".tf", ".dockerfile", ".gitignore", ".editorconfig", ".lock"}
LANG_BY_EXT = {".py": "python", ".pyw": "python", ".js": "javascript", ".mjs": "javascript", ".cjs": "javascript", ".jsx": "jsx", ".ts": "typescript", ".tsx": "tsx", ".json": "json", ".jsonc": "json", ".html": "html", ".htm": "html", ".css": "css", ".scss": "scss", ".sass": "scss", ".less": "less", ".md": "markdown", ".mdx": "markdown", ".txt": "text", ".yml": "yaml", ".yaml": "yaml", ".toml": "toml", ".ini": "ini", ".cfg": "ini", ".env": "text", ".sh": "shell", ".bash": "shell", ".zsh": "shell", ".ps1": "powershell", ".bat": "bat", ".cmd": "bat", ".sql": "sql", ".xml": "xml", ".svg": "xml", ".vue": "vue", ".svelte": "svelte", ".dart": "dart", ".go": "go", ".rs": "rust", ".java": "java", ".kt": "kotlin", ".kts": "kotlin", ".c": "c", ".h": "c", ".cpp": "cpp", ".cc": "cpp", ".cxx": "cpp", ".hpp": "cpp", ".cs": "csharp", ".php": "php", ".rb": "ruby", ".swift": "swift", ".lua": "lua", ".r": "r", ".pl": "perl", ".graphql": "graphql", ".gql": "graphql", ".proto": "protobuf", ".tf": "hcl"}
LANG_LABEL = {"python": "Python", "javascript": "JavaScript", "jsx": "JavaScript (JSX)", "typescript": "TypeScript", "tsx": "TypeScript (TSX)", "json": "JSON", "html": "HTML", "css": "CSS", "scss": "SCSS", "less": "Less", "markdown": "Markdown", "text": "Plain Text", "yaml": "YAML", "toml": "TOML", "ini": "INI/Config", "shell": "Shell", "powershell": "PowerShell", "bat": "Batch", "sql": "SQL", "xml": "XML", "vue": "Vue", "svelte": "Svelte", "dart": "Dart", "go": "Go", "rust": "Rust", "java": "Java", "kotlin": "Kotlin", "c": "C", "cpp": "C++", "csharp": "C#", "php": "PHP", "ruby": "Ruby", "swift": "Swift", "lua": "Lua", "graphql": "GraphQL", "protobuf": "Protocol Buffers", "hcl": "HCL/Terraform"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".svg"}
BINARY_EXTS = {".exe", ".dll", ".so", ".dylib", ".pyc", ".pyo", ".class", ".jar", ".zip", ".tar", ".gz", ".7z", ".rar", ".pdf", ".woff", ".woff2", ".ttf", ".otf", ".mp3", ".mp4", ".mov", ".avi", ".wav", ".ogg", ".db", ".sqlite", ".sqlite3", ".dat", ".bin", ".lockb"}


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def lang_for(path: str) -> str:
    p = Path(path)
    if p.name.lower() in {"dockerfile", "makefile", "cmakelists.txt"}:
        return "dockerfile" if p.name.lower() == "dockerfile" else ("makefile" if p.name.lower() == "makefile" else "cmake")
    return LANG_BY_EXT.get(p.suffix.lower(), "text")


def _safe_path(project: Path, raw_path: str, *, allow_root: bool = False) -> tuple[Path, str]:
    rel = str(raw_path or "").replace("\\", "/").strip()
    if not rel or rel in {".", "/"}:
        if allow_root:
            return project, "."
        raise ValueError("مسیر فایل مشخص نیست.")
    if re.match(r"^[A-Za-z]:", rel) or rel.startswith("/"):
        cand = Path(rel).resolve()
        if cand != project and project not in cand.parents:
            raise ValueError("مسیر خارج از پوشهٔ پروژه است.")
        return cand, (cand.relative_to(project).as_posix() if cand != project else ".")
    cand = (project / rel).resolve()
    if cand != project and project not in cand.parents:
        raise ValueError("مسیر خارج از پوشهٔ پروژه است.")
    rel_parts = Path(cand.relative_to(project)).parts if cand != project else ()
    if any(part in SKIP_DIRS for part in rel_parts):
        raise ValueError("این پوشه سیستمی/سنگین است و از ویرایشگر قابل تغییر نیست.")
    safe_rel = cand.relative_to(project).as_posix() if cand != project else "."
    return cand, safe_rel


def _iter_files(project: Path, *, max_files: int = 12000, include_hidden: bool = True) -> list[Path]:
    out: list[Path] = []
    for current, dirs, files in os.walk(project):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and (include_hidden or not d.startswith(".")))
        for name in sorted(files):
            if name.endswith((".pyc", ".pyo", ".lockb")):
                continue
            if not include_hidden and name.startswith("."):
                continue
            p = Path(current) / name
            out.append(p)
            if len(out) >= max_files:
                return out
    return out


def list_entries(project: str | Path, *, include_hidden: bool = True, limit: int = 6000) -> dict[str, Any]:
    project = Path(project).expanduser().resolve()
    if not project.is_dir():
        return {"ok": False, "error": "پوشهٔ پروژه روی دیسک موجود نیست."}
    entries: list[dict[str, Any]] = []
    truncated = False
    for current, dirs, files in os.walk(project):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and (include_hidden or not d.startswith(".")))
        rel_dir = Path(current).relative_to(project).as_posix()
        for d in dirs:
            entries.append({"path": (d if rel_dir in {"", "."} else rel_dir + "/" + d), "name": d, "type": "dir"})
        for name in sorted(files):
            if name.endswith((".pyc", ".pyo", ".lockb")):
                continue
            if not include_hidden and name.startswith("."):
                continue
            full = Path(current) / name
            rel = name if rel_dir in {"", "."} else rel_dir + "/" + name
            try:
                st = full.stat()
                size = st.st_size
                mtime = st.st_mtime
            except OSError:
                size, mtime = 0, 0
            entries.append({"path": rel, "name": name, "type": "file", "size": size, "mtime": mtime, "language": lang_for(name)})
            if len(entries) >= limit:
                truncated = True
                break
        if truncated:
            break
    return {"ok": True, "project": str(project), "name": project.name, "count": len(entries), "truncated": truncated, "entries": entries, "hidden_included": include_hidden, "skip_dirs": sorted(SKIP_DIRS)}


def read_file(project: str | Path, raw_path: str, *, max_bytes: int = 2_000_000) -> dict[str, Any]:
    project = Path(project).expanduser().resolve()
    try:
        full, rel = _safe_path(project, raw_path)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    if not full.is_file():
        return {"ok": False, "error": f"فایل «{rel}» پیدا نشد."}
    raw = full.read_bytes()
    try:
        mtime = full.stat().st_mtime
    except OSError:
        mtime = 0.0
    ext = full.suffix.lower()
    language = lang_for(rel)
    if ext in IMAGE_EXTS and ext != ".svg":
        mime = mimetypes.guess_type(full.name)[0] or "image/png"
        return {"ok": True, "path": rel, "name": full.name, "kind": "image", "language": "image", "size": len(raw), "mtime": mtime, "mime": mime, "data_url": f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"}
    if ext in BINARY_EXTS or (b"\x00" in raw[:4096] and ext not in TEXT_EXTS):
        return {"ok": True, "path": rel, "name": full.name, "kind": "binary", "language": "binary", "size": len(raw), "mtime": mtime, "message": "این فایل باینری است و در ویرایشگر متنی باز نمی‌شود."}
    truncated = len(raw) > max_bytes
    text = raw[:max_bytes].decode("utf-8", errors="replace")
    return {"ok": True, "path": rel, "name": full.name, "kind": "text", "language": language, "language_label": LANG_LABEL.get(language, language), "size": len(raw), "mtime": mtime, "truncated": truncated, "content": text, "line_count": text.count("\n") + 1, "encoding": "utf-8"}


def save_file(project: str | Path, raw_path: str, content: str, *, expected_mtime: float | None = None, create: bool = False, max_bytes: int = 2_000_000) -> dict[str, Any]:
    project = Path(project).expanduser().resolve()
    try:
        full, rel = _safe_path(project, raw_path)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    ext = full.suffix.lower()
    if ext in BINARY_EXTS or ext in IMAGE_EXTS:
        return {"ok": False, "error": "فایل‌های باینری/تصویری از این مسیر ذخیره نمی‌شوند."}
    if full.is_dir():
        return {"ok": False, "error": "این مسیر یک پوشه است."}
    exists = full.is_file()
    if exists and not create and expected_mtime is not None:
        try:
            current_mtime = full.stat().st_mtime
        except OSError:
            current_mtime = 0.0
        if abs(current_mtime - float(expected_mtime)) > 0.02:
            return {"ok": False, "conflict": True, "error": "این فایل بیرون از ویرایشگر تغییر کرده است. برای جلوگیری از پاک‌شدن تغییرات دیگران، اول نسخهٔ روی دیسک را دوباره باز کن.", "current_mtime": current_mtime, "path": rel}
    data = str(content).encode("utf-8")
    if len(data) > max_bytes:
        return {"ok": False, "error": "فایل بیش از حد بزرگ است (حداکثر ۲ مگابایت)."}
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_bytes(data)
    try:
        mtime = full.stat().st_mtime
    except OSError:
        mtime = 0.0
    return {"ok": True, "path": rel, "size": len(data), "mtime": mtime, "saved_at": _now(), "created": not exists, "language": lang_for(rel)}


def create_entry(project: str | Path, raw_path: str, *, kind: str = "file", content: str = "") -> dict[str, Any]:
    project = Path(project).expanduser().resolve()
    try:
        full, rel = _safe_path(project, raw_path)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    if full.exists():
        return {"ok": False, "error": f"«{rel}» از قبل وجود دارد."}
    if kind == "dir":
        full.mkdir(parents=True, exist_ok=True)
        return {"ok": True, "path": rel, "type": "dir", "created": True}
    if Path(rel).suffix.lower() in BINARY_EXTS | IMAGE_EXTS:
        return {"ok": False, "error": "ساخت فایل جدید فقط برای فایل‌های متنی/کد است."}
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_text(str(content), encoding="utf-8")
    return {"ok": True, "path": rel, "type": "file", "created": True, "language": lang_for(rel)}


def rename_entry(project: str | Path, raw_old: str, raw_new: str) -> dict[str, Any]:
    project = Path(project).expanduser().resolve()
    try:
        old_full, old_rel = _safe_path(project, raw_old)
        new_full, new_rel = _safe_path(project, raw_new)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    if not old_full.exists():
        return {"ok": False, "error": f"«{old_rel}» پیدا نشد."}
    if new_full.exists():
        return {"ok": False, "error": f"«{new_rel}» از قبل وجود دارد؛ نام دیگری انتخاب کن."}
    new_full.parent.mkdir(parents=True, exist_ok=True)
    old_full.rename(new_full)
    return {"ok": True, "from": old_rel, "to": new_rel, "renamed": True}


def delete_entry(project: str | Path, raw_path: str, *, confirm: bool = False) -> dict[str, Any]:
    project = Path(project).expanduser().resolve()
    try:
        full, rel = _safe_path(project, raw_path)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    if rel == "." or not full.exists():
        return {"ok": False, "error": "فایل/پوشه پیدا نشد یا قابل حذف نیست."}
    size = 0
    count = 0
    if full.is_dir():
        for f in full.rglob("*"):
            if f.is_file():
                count += 1
                try:
                    size += f.stat().st_size
                except OSError:
                    pass
    else:
        count = 1
        size = full.stat().st_size
    if not confirm:
        return {"ok": False, "requires_confirmation": True, "path": rel, "type": "dir" if full.is_dir() else "file", "files": count, "size": size, "simple": f"«{rel}» به سبد بازیافت داخلی Studio منتقل می‌شود (پاک permanent نیست) و می‌توانی بعداً برگردانی."}
    trash_root = project / ".neuroforge" / "ide-trash" / time.strftime("%Y%m%d-%H%M%S") / str(uuid.uuid4())[:6]
    dest = trash_root / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        shutil.move(str(full), str(dest))
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"انتقال به سبد بازیافت ممکن نشد: {type(exc).__name__}: {exc}"}
    try:
        meta_path = trash_root / "trash-index.json"
        meta_path.write_text(json.dumps({"original": rel, "trashed_to": str(dest), "at": _now()}, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass
    return {"ok": True, "deleted": rel, "trashed_to": str(dest), "recoverable": True, "simple": f"«{rel}» به سبد بازیافت داخلی منتقل شد."}


def search(project: str | Path, query: str, *, regex: bool = False, case_sensitive: bool = False, include: str = "", limit: int = 200) -> dict[str, Any]:
    project = Path(project).expanduser().resolve()
    q = str(query or "")
    if not q:
        return {"ok": False, "error": "عبارت جست‌وجو خالی است."}
    flags = 0 if case_sensitive else re.IGNORECASE
    try:
        pattern = re.compile(q if regex else re.escape(q), flags)
    except re.error as exc:
        return {"ok": False, "error": f"الگوی جست‌وجوی نامعتبر: {exc}"}
    ext_filter = {e.strip().lower() for e in include.split(",") if e.strip()}
    matches: list[dict[str, Any]] = []
    files_scanned = 0
    truncated = False
    for p in _iter_files(project, max_files=6000):
        if len(matches) >= limit:
            truncated = True
            break
        if ext_filter and p.suffix.lower() not in {e if e.startswith(".") else "." + e for e in ext_filter}:
            continue
        if p.suffix.lower() in BINARY_EXTS or p.suffix.lower() in IMAGE_EXTS or p.stat().st_size > 600_000:
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        files_scanned += 1
        for lineno, line in enumerate(text.splitlines(), start=1):
            m = pattern.search(line)
            if m:
                rel = p.relative_to(project).as_posix()
                try:
                    col = m.start() + 1
                except Exception:
                    col = 1
                matches.append({"path": rel, "line": lineno, "col": col, "text": line.strip()[:240]})
                if len(matches) >= limit:
                    truncated = True
                    break
    return {"ok": True, "query": q, "regex": regex, "case_sensitive": case_sensitive, "files_scanned": files_scanned, "count": len(matches), "truncated": truncated, "matches": matches}


def _symbol_matches(project: Path, symbol: str, *, mode: str = "definition") -> dict[str, Any]:
    sym = str(symbol or "").strip()
    if not sym or not re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$.-]{0,80}", sym):
        return {"ok": False, "error": "نام نماد (تابع/کلاس/متغیر) معتبر نیست."}
    word = re.compile(rf"(?<![A-Za-z0-9_$]){re.escape(sym)}(?![A-Za-z0-9_$])")
    definition = re.compile(rf"(?m)^\s*(?:async\s+)?(?:def|class|function|interface|type|enum|struct|fn|func|const|let|var)\s+(?:[\w$]+\s+)?{re.escape(sym)}\b|^\s*{re.escape(sym)}\s*(?::|=[^=])")
    results: list[dict[str, Any]] = []
    for p in _iter_files(project, max_files=5000):
        if p.suffix.lower() not in TEXT_EXTS and p.suffix.lower() not in {".dart", ".go", ".rs", ".java", ".kt", ".php", ".rb", ".cs", ".c", ".h", ".cpp", ".hpp"}:
            continue
        if p.suffix.lower() in BINARY_EXTS or p.stat().st_size > 500_000:
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if sym not in text:
            continue
        rel = p.relative_to(project).as_posix()
        for lineno, line in enumerate(text.splitlines(), start=1):
            if mode == "definition":
                if definition.search(line):
                    results.append({"path": rel, "line": lineno, "col": max(1, line.find(sym) + 1), "text": line.strip()[:200]})
            elif word.search(line):
                results.append({"path": rel, "line": lineno, "col": line.find(sym) + 1, "text": line.strip()[:200]})
            if len(results) >= 80:
                break
        if len(results) >= 80:
            break
    return {"ok": True, "symbol": sym, "mode": mode, "count": len(results), "results": results[:80], "note": "جست‌وجوی نمادین متنی/الگویی است (بدون LSP کامل)؛ تعریف‌های رایج زبان‌ها را می‌شناسد."}


def definition(project: str | Path, symbol: str) -> dict[str, Any]:
    return _symbol_matches(Path(project).expanduser().resolve(), symbol, mode="definition")


def references(project: str | Path, symbol: str) -> dict[str, Any]:
    return _symbol_matches(Path(project).expanduser().resolve(), symbol, mode="references")


def diagnostics(project: str | Path, raw_path: str, content: str | None = None) -> dict[str, Any]:
    project = Path(project).expanduser().resolve()
    try:
        full, rel = _safe_path(project, raw_path)
    except ValueError as exc:
        return {"ok": False, "error": str(exc), "diagnostics": []}
    ext = full.suffix.lower()
    if content is None:
        if not full.is_file():
            return {"ok": True, "path": rel, "language": lang_for(rel), "diagnostics": [], "supports_full_lint": False, "note": "فایل هنوز روی دیسک نیست."}
        content = full.read_text(encoding="utf-8", errors="replace")
    text = str(content or "")
    diags: list[dict[str, Any]] = []
    language = lang_for(rel)
    full_lint = False
    note = "تشخیص خطای نحوی پایه؛ LSP کامل نصب نشده است."
    if ext == ".py":
        full_lint = True
        note = "تشخیص خطای نحوی Python با AST؛ خطاهای معنایی/تایپ نیاز به LSP دارند."
        try:
            ast.parse(text, filename=rel)
        except SyntaxError as exc:
            diags.append({"line": int(exc.lineno or 1), "col": int(exc.offset or 1), "end_col": int(exc.offset or 1) + max(1, len(str(exc.text or "").strip())), "severity": "error", "message": f"{exc.msg}", "source": "python-ast"})
    elif ext in {".json", ".jsonc"} and ext != ".jsonc":
        full_lint = True
        note = "اعتبارسنجی JSON."
        try:
            json.loads(text or "null")
        except json.JSONDecodeError as exc:
            diags.append({"line": int(exc.lineno), "col": int(exc.colno), "end_col": int(exc.colno) + 1, "severity": "error", "message": exc.msg, "source": "json"})
    elif ext in {".js", ".mjs", ".cjs"} and shutil.which("node"):
        full_lint = True
        note = "بررسی نحو JavaScript با node --check."
        tmp = Path(tempfile.gettempdir()) / f"nce-check-{uuid.uuid4().hex[:8]}{ext}"
        try:
            tmp.write_text(text, encoding="utf-8")
            res = subprocess.run([shutil.which("node") or "node", "--check", str(tmp)], capture_output=True, timeout=8, creationflags=CREATE_NO_WINDOW)
            if res.returncode != 0:
                err = res.stderr.decode("utf-8", "replace")
                m = re.search(rf"{re.escape(str(tmp))}:(\d+)", err)
                line = int(m.group(1)) if m else 1
                msg = next((ln.strip() for ln in err.splitlines() if "Error" in ln), err.strip()[:200])
                col_m = re.search(r":(\d+)\n", err)
                col = int(col_m.group(1)) if col_m else 1
                diags.append({"line": line, "col": col, "end_col": col + 1, "severity": "error", "message": msg[:220], "source": "node-check"})
        except Exception:
            note = "بررسی نحو JavaScript ممکن نشد."
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass
    elif ext in {".ts", ".tsx", ".jsx", ".vue", ".svelte", ".dart", ".go", ".rs", ".java", ".c", ".cpp", ".cs", ".php", ".rb", ".css", ".scss", ".html"}:
        # Lightweight bracket balance diagnostic (non-authoritative).
        note = "تعادل براکت‌ها/پرانتزها به‌صورت سبک بررسی شد؛ تحلیل کامل زبان به LSP نیاز دارد."
        pairs = {"(": ")", "[": "]", "{": "}"}
        stack: list[tuple[str, int, int]] = []
        in_str = ""
        for ln_no, line in enumerate(text.splitlines(), start=1):
            i = 0
            while i < len(line):
                ch = line[i]
                nxt = line[i + 1] if i + 1 < len(line) else ""
                if in_str:
                    if ch == "\\" and i + 1 < len(line):
                        i += 2
                        continue
                    if ch == in_str:
                        in_str = ""
                    i += 1
                    continue
                if ch == "/" and nxt == "/" and ext not in {".css", ".scss"}:
                    break
                if ch == "#" and ext in {".rb"}:
                    break
                if ch in {"\"", "'", "`"}:
                    if ch == "'" and ext in {".rs"}:
                        i += 1
                        continue
                    in_str = ch
                elif ch in pairs:
                    stack.append((ch, ln_no, i + 1))
                elif ch in pairs.values():
                    if stack and pairs[stack[-1][0]] == ch:
                        stack.pop()
                    elif stack:
                        diags.append({"line": ln_no, "col": i + 1, "end_col": i + 2, "severity": "error", "message": f"بستن «{ch}» بدون بازشدن متناظر.", "source": "brackets"})
                        stack.clear()
                i += 1
            if in_str and ext not in {".tsx", ".jsx", ".ts", ".js"}:
                in_str = ""
        for ch, ln_no, col in stack[:8]:
            diags.append({"line": ln_no, "col": col, "end_col": col + 1, "severity": "error", "message": f"«{ch}» بسته نشده است.", "source": "brackets"})
    else:
        note = "برای این نوع فایل تشخیص خطای نحوی تعریف نشده است."
    try:
        fw_names = [f["name"] for f in detect_frameworks(project)]
    except Exception:
        fw_names = []
    return {"ok": True, "path": rel, "language": language, "diagnostics": diags, "supports_full_lint": full_lint, "note": note, "frameworks": fw_names}


def format_code(project: str | Path, raw_path: str, content: str) -> dict[str, Any]:
    project = Path(project).expanduser().resolve()
    try:
        full, rel = _safe_path(project, raw_path)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    ext = full.suffix.lower()
    text = str(content or "")
    if ext in {".json", ".jsonc"}:
        try:
            formatted = json.dumps(json.loads(text), ensure_ascii=False, indent=2)
        except json.JSONDecodeError as exc:
            return {"ok": False, "error": f"JSON نامعتبر است (خط {exc.lineno}): {exc.msg}"}
        return {"ok": True, "path": rel, "content": formatted + ("\n" if formatted and not formatted.endswith("\n") else ""), "formatter": "json"}
    if ext == ".py":
        try:
            tree = ast.parse(text)
        except SyntaxError as exc:
            return {"ok": False, "error": f"خطای نحوی Python در خط {exc.lineno}: {exc.msg}"}
        try:
            formatted = ast.unparse(tree) if text.strip() else ""
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"فرمت‌دهی Python ممکن نشد: {exc}"}
        # ast.unparse is semantic-preserving but does not keep comments; refuse when comments exist to avoid data loss.
        if any(ln.strip().startswith("#") for ln in text.splitlines()):
            return {"ok": False, "error": "این فایل کامنت دارد؛ فرمت‌دهندهٔ داخلی AST کامنت‌ها را حذف می‌کند و برای جلوگیری از از دست رفتن آن‌ها فرمت انجام نشد. (black/ruff نصب نیست)"}
        return {"ok": True, "path": rel, "content": formatted + ("\n" if formatted and not formatted.endswith("\n") else ""), "formatter": "python-ast-unparse"}
    cleaned = "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")).rstrip("\n") + ("\n" if text.strip() else "")
    return {"ok": True, "path": rel, "content": cleaned, "formatter": "whitespace-trim", "note": "فرمت‌دهندهٔ اختصاصی این زبان نصب نیست؛ فقط فاصله‌های اضافی انتهای خطوط پاک شد."}


# ---------------------------------------------------------------------------------------------
# Runtime & Toolchain Intelligence
# ---------------------------------------------------------------------------------------------
TOOL_SPECS: list[dict[str, Any]] = [
    {"id": "python", "name": "Python", "commands": ["python", "python3"], "version_args": ["--version"], "install_hint": "https://www.python.org/downloads/ (یا از python.org/ویندوز؛ فقط پس از تأیید خودت نصب کن)"},
    {"id": "pip", "name": "pip", "commands": ["pip", "pip3"], "version_args": ["--version"], "install_hint": "python -m ensurepip --upgrade"},
    {"id": "node", "name": "Node.js", "commands": ["node"], "version_args": ["--version"], "install_hint": "https://nodejs.org/"},
    {"id": "npm", "name": "npm", "commands": ["npm"], "version_args": ["--version"], "install_hint": "همراه با Node.js نصب می‌شود"},
    {"id": "pnpm", "name": "pnpm", "commands": ["pnpm"], "version_args": ["--version"], "install_hint": "npm i -g pnpm (یا corepack enable)"},
    {"id": "yarn", "name": "Yarn", "commands": ["yarn"], "version_args": ["--version"], "install_hint": "npm i -g yarn"},
    {"id": "flutter", "name": "Flutter SDK", "commands": ["flutter"], "version_args": ["--version"], "install_hint": "https://docs.flutter.dev/get-started/install"},
    {"id": "dart", "name": "Dart SDK", "commands": ["dart"], "version_args": ["--version"], "install_hint": "همراه Flutter یا از dart.dev"},
    {"id": "git", "name": "Git", "commands": ["git"], "version_args": ["--version"], "install_hint": "https://git-scm.com/downloads"},
    {"id": "cargo", "name": "Cargo (Rust)", "commands": ["cargo"], "version_args": ["--version"], "install_hint": "https://rustup.rs/"},
    {"id": "rustc", "name": "Rust Compiler", "commands": ["rustc"], "version_args": ["--version"], "install_hint": "https://rustup.rs/"},
    {"id": "go", "name": "Go", "commands": ["go"], "version_args": ["version"], "install_hint": "https://go.dev/dl/"},
    {"id": "cmake", "name": "CMake", "commands": ["cmake"], "version_args": ["--version"], "install_hint": "https://cmake.org/download/"},
    {"id": "g++", "name": "C++ Compiler (g++)", "commands": ["g++"], "version_args": ["--version"], "install_hint": "MSYS2/MinGW-w64 یا Build Tools ویژوال استودیو"},
    {"id": "clang++", "name": "C++ Compiler (clang++)", "commands": ["clang++"], "version_args": ["--version"], "install_hint": "LLVM: https://llvm.org/"},
    {"id": "dotnet", "name": ".NET SDK", "commands": ["dotnet"], "version_args": ["--version"], "install_hint": "https://dotnet.microsoft.com/download"},
    {"id": "java", "name": "Java Runtime", "commands": ["java"], "version_args": ["-version"], "install_hint": "https://adoptium.net/"},
    {"id": "mvn", "name": "Maven", "commands": ["mvn"], "version_args": ["-version"], "install_hint": "https://maven.apache.org/download.cgi"},
    {"id": "gradle", "name": "Gradle", "commands": ["gradle"], "version_args": ["--version"], "install_hint": "https://gradle.org/install/"},
    {"id": "godot", "name": "Godot Engine", "commands": ["godot", "godot4"], "version_args": ["--version"], "install_hint": "https://godotengine.org/download"},
    {"id": "php", "name": "PHP", "commands": ["php"], "version_args": ["--version"], "install_hint": "https://www.php.net/downloads"},
    {"id": "composer", "name": "Composer", "commands": ["composer"], "version_args": ["--version"], "install_hint": "https://getcomposer.org/download/"},
    {"id": "ruby", "name": "Ruby", "commands": ["ruby"], "version_args": ["--version"], "install_hint": "https://www.ruby-lang.org/"},
    {"id": "docker", "name": "Docker", "commands": ["docker"], "version_args": ["--version"], "install_hint": "https://docs.docker.com/get-docker/"},
]
_TOOL_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_TOOL_LOCK = threading.Lock()


def _probe(command: list[str], timeout: int = 8) -> dict[str, Any]:
    try:
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "NO_COLOR": "1"}
        res = subprocess.run(command, capture_output=True, timeout=timeout, env=env, creationflags=CREATE_NO_WINDOW)
        out = (res.stdout + b"\n" + res.stderr).decode("utf-8", "replace")
        first = next((ln.strip() for ln in out.splitlines() if ln.strip()), "")
        return {"ok": True, "version": first[:160], "returncode": res.returncode}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "version": "", "error": f"{type(exc).__name__}"}


def _config_path(project: Path) -> Path:
    return project / ".neuroforge" / "nce" / "config.json"


def load_project_config(project: Path) -> dict[str, Any]:
    try:
        data = json.loads(_config_path(project).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_project_config(project: Path, data: dict[str, Any]) -> None:
    path = _config_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _detect_stack(project: Path, files: list[Path], names: set[str]) -> dict[str, Any]:
    deps: set[str] = set()
    pkg_scripts: dict[str, str] = {}
    if (project / "package.json").is_file():
        try:
            pkg = json.loads((project / "package.json").read_text(encoding="utf-8"))
            deps = set((pkg.get("dependencies") or {}).keys()) | set((pkg.get("devDependencies") or {}).keys())
            pkg_scripts = {k: str(v) for k, v in (pkg.get("scripts") or {}).items()}
        except Exception:
            pass
    texts = ""
    for n in ("requirements.txt", "pyproject.toml", "Pipfile"):
        if (project / n).is_file():
            try:
                texts += (project / n).read_text(encoding="utf-8", errors="replace").lower()
            except OSError:
                pass
    has_py = any(f.suffix == ".py" for f in files) or bool(texts)
    stack: list[str] = []
    need: list[str] = []
    optional: list[str] = []
    if has_py:
        stack.append("python")
        need.append("python")
        if "django" in texts or "manage.py" in names:
            stack.append("django")
            need.append("pip")
        if "requirements.txt" in names:
            need.append("pip")
    if "package.json" in names:
        stack.append("node")
        need.append("node")
        if "pnpm-lock.yaml" in names and "pnpm" not in need:
            need.append("pnpm")
        elif "yarn.lock" in names:
            need.append("yarn")
        else:
            need.append("npm")
        for key, label in (("react", "react"), ("next", "next"), ("vue", "vue"), ("svelte", "svelte"), ("typescript", "typescript"), ("vite", "vite")):
            if key in deps:
                stack.append(label)
    if "pubspec.yaml" in names:
        pub = (project / "pubspec.yaml").read_text(encoding="utf-8", errors="replace") if (project / "pubspec.yaml").is_file() else ""
        if "flutter" in pub.lower() or (project / "lib").is_dir():
            stack.append("flutter")
            need += ["flutter", "dart"]
        else:
            stack.append("dart")
            need.append("dart")
    if "Cargo.toml" in names:
        stack.append("rust")
        need += ["cargo", "rustc"]
    if "go.mod" in names:
        stack.append("go")
        need.append("go")
    if "CMakeLists.txt" in names or any(f.suffix in {".cpp", ".cc", ".cxx"} for f in files):
        stack.append("cpp")
        need.append("cmake")
        optional += ["g++", "clang++"]
        need.append("g++" if shutil.which("g++") else ("clang++" if shutil.which("clang++") else "g++"))
    if any(f.suffix == ".csproj" for f in files) or any(f.suffix == ".sln" for f in files):
        stack.append("dotnet")
        need.append("dotnet")
    if "pom.xml" in names:
        stack += ["java", "maven"]
        need += ["java", "mvn"]
    if "build.gradle" in names or "build.gradle.kts" in names:
        stack += ["java", "gradle"]
        need += ["java", "gradle"]
    if "project.godot" in names:
        stack.append("godot")
        need.append("godot")
    if "composer.json" in names:
        stack.append("php")
        need.append("php")
        if "composer" in names or "composer.json" in names:
            optional.append("composer")
    if "Gemfile" in names:
        stack.append("ruby")
        need.append("ruby")
    if "Dockerfile" in names or "docker-compose.yml" in names or "compose.yml" in names:
        optional.append("docker")
    if ".git" in names:
        optional.append("git")
    if any(f.suffix == ".py" for f in files) and "python" not in stack:
        stack.append("python")
        need.append("python")
    stack = list(dict.fromkeys(stack))
    need = list(dict.fromkeys(need))
    optional = [o for o in dict.fromkeys(optional) if o not in need]
    if not need:
        need.extend([t for t in ("python", "git") if shutil.which(t)]) or ["python"]
    return {"stack": stack, "required": need, "optional": optional, "deps": sorted(deps)[:80], "pkg_scripts": pkg_scripts, "has_python": has_py}


def _project_python_candidates(project: Path) -> list[tuple[str, str]]:
    rels = [".venv/Scripts/python.exe", "venv/Scripts/python.exe", "env/Scripts/python.exe", ".venv/bin/python", "venv/bin/python", "env/bin/python"]
    out: list[tuple[str, str]] = []
    for rel in rels:
        p = project / rel
        if p.is_file():
            out.append((str(p), "project_venv"))
    # Poetry-managed env (best-effort; no installs): look for cached virtualenvs only if poetry is present.
    return out


def _versions_probe(path: str, args: list[str]) -> str:
    res = _probe([path, *args])
    return res.get("version", "") if res.get("ok") else ""


def discover_toolchain(project: str | Path, *, refresh: bool = False) -> dict[str, Any]:
    project = Path(project).expanduser().resolve()
    if not project.is_dir():
        return {"ok": False, "error": "پوشهٔ پروژه روی دیسک موجود نیست."}
    cfg = load_project_config(project)
    cfg_mtime = _config_path(project).stat().st_mtime if _config_path(project).is_file() else 0
    cache_key = f"{project}|{cfg_mtime}"
    with _TOOL_LOCK:
        hit = _TOOL_CACHE.get(cache_key)
        if hit and not refresh and time.time() - hit[0] < 40:
            return hit[1]
    files = _iter_files(project, max_files=4000)
    names = {f.name for f in files} | ({".git"} if (project / ".git").exists() else set())
    names |= {f.name for f in project.iterdir() if f.is_file()}
    stack = _detect_stack(project, files, names)
    overrides: dict[str, str] = {str(k): str(v) for k, v in (cfg.get("tool_paths") or {}).items() if v}
    tools: list[dict[str, Any]] = []
    by_id: dict[str, dict[str, Any]] = {}

    def add_tool(spec_id: str, name: str, path: str, source: str, version: str, note: str = "") -> None:
        item = {"id": spec_id, "name": name, "path": path, "source": source, "source_label": {"manual": "تنظیم دستی", "project_config": "تنظیم پروژه", "project_venv": "محیط مجازی خود پروژه", "project_local": "ابزار داخل پروژه", "system": "نصب‌شده در سیستم", "missing": "پیدا نشد"}.get(source, source), "version": version, "available": bool(path), "note": note}
        tools.append(item)
        by_id[spec_id] = item

    # Python: manual override > project-local venv > system
    py_spec = next(s for s in TOOL_SPECS if s["id"] == "python")
    manual = overrides.get("python", "")
    chosen_py, py_source, py_note = "", "missing", ""
    if manual and Path(manual).is_file():
        chosen_py, py_source = manual, "manual"
    else:
        cands = _project_python_candidates(project)
        if cands:
            chosen_py, py_source = cands[0]
        else:
            sys_py = shutil.which("python") or shutil.which("python3")
            if sys_py:
                chosen_py, py_source = sys_py, "system"
        if manual and not Path(manual).is_file():
            py_note = "مسیر دستی python معتبر نیست؛ به ترتیب محیط پروژه/سیستم استفاده شد."
    py_version = _versions_probe(chosen_py, ["--version"]) if chosen_py else ""
    add_tool("python", py_spec["name"], chosen_py, py_source, py_version, py_note or ("اولویت: محیط مجازی پروژه" if py_source == "project_venv" else ""))
    # pip from project python if available
    if chosen_py:
        pip_ver = ""
        r = _probe([chosen_py, "-m", "pip", "--version"])
        if r.get("ok"):
            pip_ver = r.get("version", "")
        add_tool("pip", "pip", f"{chosen_py} -m pip", "project_venv" if py_source == "project_venv" else py_source, pip_ver)
    else:
        add_tool("pip", "pip", "", "missing", "")
    for spec in TOOL_SPECS:
        if spec["id"] in {"python", "pip"}:
            continue
        sid = spec["id"]
        if sid in overrides and Path(overrides[sid]).is_file():
            p = overrides[sid]
            add_tool(sid, spec["name"], p, "manual", _versions_probe(p, spec["version_args"]))
            continue
        found = ""
        for cmd in spec["commands"]:
            found = shutil.which(cmd) or ""
            if found:
                break
        # project-local executables (node_modules/.bin, local tool folders)
        if not found:
            for rel in (f"node_modules/.bin/{spec['commands'][0]}.cmd", f"node_modules/.bin/{spec['commands'][0]}", f"tools/{spec['commands'][0]}.exe", f".tools/{spec['commands'][0]}.exe"):
                if (project / rel).is_file():
                    found = str(project / rel)
                    break
        if found:
            src = "project_local" if found.startswith(str(project)) else "system"
            add_tool(sid, spec["name"], found, src, _versions_probe(found, spec["version_args"]))
        else:
            add_tool(sid, spec["name"], "", "missing", "")
    # required tool satisfaction
    required = stack["required"]
    missing: list[str] = []
    for rid in required:
        tool = by_id.get(rid)
        if rid == "g++" and tool and not tool["available"]:
            alt = by_id.get("clang++")
            if alt and alt["available"]:
                continue
        if rid == "npm" and not (by_id.get("npm") or {}).get("available") and (by_id.get("pnpm") or {}).get("available"):
            continue
        if not tool or not tool["available"]:
            missing.append(rid)
    recommendations = []
    for mid in missing:
        spec = next((s for s in TOOL_SPECS if s["id"] == mid), None)
        if spec:
            recommendations.append({"tool": mid, "name": spec["name"], "message": f"برای اجرای این پروژه به {spec['name']} نیاز است ولی روی سیستم پیدا نشد.", "install_hint": spec["install_hint"], "auto_install": False, "actions": ["search_again", "set_manual_path", "install_guide"]})
    # selected interpreter precedence chain (transparent)
    precedence = [
        {"step": "project_venv", "found": py_source == "project_venv", "path": chosen_py if py_source == "project_venv" else ""},
        {"step": "project_config", "found": py_source in {"manual", "project_config"}, "path": chosen_py if py_source in {"manual", "project_config"} else ""},
        {"step": "system", "found": py_source == "system", "path": chosen_py if py_source == "system" else ""},
        {"step": "manual_override", "found": py_source == "manual", "path": chosen_py if py_source == "manual" else ""},
    ]
    run_configs = build_run_configs(project, stack, by_id, cfg.get("run_configs") or [])
    result = {
        "ok": True, "project": str(project), "project_name": project.name, "detected_at": _now(),
        "stack": stack["stack"], "required": required, "optional": stack["optional"], "missing": missing,
        "tools": tools, "run_configs": run_configs, "recommendations": recommendations, "manual_overrides": overrides,
        "python_precedence": precedence, "selected_python": {"path": chosen_py, "source": py_source, "source_label": {"manual": "تنظیم دستی", "project_config": "تنظیم پروژه", "project_venv": "محیط مجازی خود پروژه", "system": "نصب‌شده در سیستم", "missing": "پیدا نشد"}.get(py_source, py_source), "version": py_version},
        "config_path": str(_config_path(project)),
        "policy": {"auto_discovery": True, "auto_install": False, "auto_change_path": False, "note": "کشف و انتخاب خودکار است، اما نصب SDK/کامپایلر، تغییر PATH یا دانلود ابزار فقط با اطلاع و تأیید صریح کاربر انجام می‌شود."},
        "validation": {"ready": len(missing) == 0, "message": ("همهٔ ابزارهای لازم پیدا شدند و پروژه آمادهٔ اجراست." if not missing else "ابزارهای لازم پیدا نشد: " + "، ".join(missing))},
    }
    with _TOOL_LOCK:
        _TOOL_CACHE[cache_key] = (time.time(), result)
    return result


def save_toolchain_config(project: str | Path, payload: dict[str, Any]) -> dict[str, Any]:
    project = Path(project).expanduser().resolve()
    cfg = load_project_config(project)
    tool_paths = {str(k): str(v).strip() for k, v in (cfg.get("tool_paths") or {}).items() if str(v).strip()}
    updates = payload.get("tool_paths") if isinstance(payload.get("tool_paths"), dict) else {}
    for key, value in updates.items():
        key = str(key).strip()
        value = str(value or "").strip()
        if not key:
            continue
        if not value:
            tool_paths.pop(key, None)
            continue
        if not Path(value).is_file():
            return {"ok": False, "error": f"مسیر انتخاب‌شده برای «{key}» وجود ندارد: {value}"}
        tool_paths[key] = value
    cfg["tool_paths"] = tool_paths
    if isinstance(payload.get("custom_run_configs"), list):
        cfg["run_configs"] = payload["custom_run_configs"][:20]
    save_project_config(project, cfg)
    with _TOOL_LOCK:
        for k in [k for k in _TOOL_CACHE if k.startswith(str(project) + "|")]:
            _TOOL_CACHE.pop(k, None)
    return {"ok": True, "config": cfg, "toolchain": discover_toolchain(project, refresh=True)}


def build_run_configs(project: Path, stack: dict[str, Any], tools: dict[str, dict[str, Any]], custom: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    configs: list[dict[str, Any]] = []
    scripts: dict[str, str] = stack.get("pkg_scripts") or {}

    def add(cid: str, name: str, kind: str, command: list[str], requires: list[str], *, description: str = "", debug_supported: bool = False, source: str = "auto") -> None:
        missing = [r for r in requires if r != "npm" and not (tools.get(r) or {}).get("available")]
        if "npm" in requires and not ((tools.get("npm") or {}).get("available") or (tools.get("pnpm") or {}).get("available")):
            missing.append("npm")
        display = " ".join(command).replace("{python}", "python").replace("{npm}", (tools.get("pnpm") or {}).get("path") and "pnpm" or "npm")
        configs.append({"id": cid, "name": name, "kind": kind, "command": command, "command_display": display, "cwd": ".", "requires": requires, "missing_tools": sorted(set(missing)), "runnable": not missing, "description": description, "debug_supported": debug_supported, "language": "python" if "python" in requires else ("node" if "npm" in requires or "node" in requires else ("dart" if "flutter" in requires or "dart" in requires else "other")), "source": source})

    py = "python" in stack["required"] or stack["has_python"]
    if py:
        if "manage.py" in {f.name for f in project.iterdir() if f.is_file()} if project.is_dir() else False:
            add("django-run", "Django · اجرای سرور توسعه", "run", ["{python}", "manage.py", "runserver"], ["python"], description="python manage.py runserver")
            add("django-test", "Django · تست‌ها", "test", ["{python}", "manage.py", "test"], ["python"], description="python manage.py test")
        elif any(project.glob("*.py")):
            entry = next((n for n in ("main.py", "app.py", "run.py", "server.py", "bot.py") if (project / n).is_file()), "")
            if entry:
                add("python-main", f"Python · اجرای {entry}", "run", ["{python}", entry], ["python"], description=f"python {entry}", debug_supported=True)
        test_files = list(project.glob("test_*.py")) + list((project / "tests").glob("test_*.py")) if (project / "tests").is_dir() else list(project.glob("test_*.py"))
        if test_files:
            add("pytest", "Python · اجرای تست‌ها (pytest)", "test", ["{python}", "-m", "pytest", "-q"], ["python"], description="python -m pytest -q")
        if not any(c["language"] == "python" for c in configs):
            add("python-repl", "Python · بررسی نسخه/محیط", "check", ["{python}", "--version"], ["python"], description="python --version")
    if "package.json" in stack["required"] or scripts:
        npm_token = "pnpm" if "pnpm" in stack["required"] else ("yarn" if "yarn" in stack["required"] else "npm")
        for script_name, label, kind in (("dev", "اجرای حالت توسعه", "run"), ("start", "اجرای پروژه", "run"), ("test", "تست‌ها", "test"), ("build", "ساخت (Build)", "build"), ("lint", "بررسی کد (Lint)", "check")):
            if script_name in scripts:
                cmd = ["{npm}", script_name] if npm_token == "npm" else ["{npm}", script_name]
                add(f"node-{script_name}", f"Node · {label} ({script_name})", kind, cmd, ["node", npm_token], description=f"{npm_token} {script_name}")
        if not any(c["language"] == "node" for c in configs):
            add("node-version", "Node · بررسی نسخه", "check", ["{npm}", "--version"], ["node", npm_token], description="node --version")
    if "flutter" in stack["stack"]:
        add("flutter-run", "Flutter · اجرای برنامه", "run", ["flutter", "run"], ["flutter", "dart"], description="flutter run")
        add("flutter-test", "Flutter · تست‌ها", "test", ["flutter", "test"], ["flutter", "dart"], description="flutter test")
    if "dart" in stack["stack"] and "flutter" not in stack["stack"]:
        add("dart-run", "Dart · اجرای برنامه", "run", ["dart", "run"], ["dart"], description="dart run")
        add("dart-test", "Dart · تست‌ها", "test", ["dart", "test"], ["dart"], description="dart test")
    if "rust" in stack["stack"]:
        add("cargo-run", "Rust · اجرا", "run", ["cargo", "run"], ["cargo", "rustc"], description="cargo run")
        add("cargo-test", "Rust · تست‌ها", "test", ["cargo", "test"], ["cargo", "rustc"], description="cargo test")
        add("cargo-build", "Rust · Build", "build", ["cargo", "build"], ["cargo", "rustc"], description="cargo build")
    if "go" in stack["stack"]:
        add("go-run", "Go · اجرا", "run", ["go", "run", "."], ["go"], description="go run .")
        add("go-test", "Go · تست‌ها", "test", ["go", "test", "./..."], ["go"], description="go test ./...")
    if "cpp" in stack["stack"]:
        add("cmake-configure", "C++ · پیکربندی CMake", "build", ["cmake", "-S", ".", "-B", "build"], ["cmake"], description="cmake -S . -B build")
        add("cmake-build", "C++ · Build", "build", ["cmake", "--build", "build"], ["cmake"], description="cmake --build build")
    if "dotnet" in stack["stack"]:
        add("dotnet-run", ".NET · اجرا", "run", ["dotnet", "run"], ["dotnet"], description="dotnet run")
        add("dotnet-test", ".NET · تست‌ها", "test", ["dotnet", "test"], ["dotnet"], description="dotnet test")
        add("dotnet-build", ".NET · Build", "build", ["dotnet", "build"], ["dotnet"], description="dotnet build")
    if "maven" in stack["stack"]:
        add("mvn-run", "Java · اجرا (Maven)", "run", ["mvn", "-q", "compile", "exec:java"], ["java", "mvn"], description="mvn -q compile exec:java")
        add("mvn-test", "Java · تست‌ها (Maven)", "test", ["mvn", "-q", "test"], ["java", "mvn"], description="mvn -q test")
    if "gradle" in stack["stack"]:
        add("gradle-test", "Java · تست‌ها (Gradle)", "test", ["gradle", "test"], ["java", "gradle"], description="gradle test")
        add("gradle-run", "Java · اجرای برنامه (Gradle)", "run", ["gradle", "run"], ["java", "gradle"], description="gradle run")
    if "godot" in stack["stack"]:
        add("godot-run", "Godot · اجرای پروژه", "run", ["godot", "--path", ".", "--editor"], ["godot"], description="godot --path . --editor")
    if "php" in stack["stack"]:
        add("php-test", "PHP · تست‌ها", "test", ["php", "vendor/bin/phpunit"], ["php"], description="vendor/bin/phpunit")
    if "ruby" in stack["stack"]:
        add("ruby-test", "Ruby · تست‌ها", "test", ["ruby", "-Itest", "-e", "Dir.glob('test/**/*_test.rb').each { |f| require File.expand_path(f) }"], ["ruby"], description="ruby test suite")
    for i, c in enumerate(custom or []):
        if not isinstance(c, dict):
            continue
        cmd = c.get("command")
        if isinstance(cmd, str):
            cmd = shlex.split(cmd, posix=(os.name != "nt")) or [cmd]
        if not isinstance(cmd, list) or not cmd:
            continue
        req = [str(r) for r in (c.get("requires") or [])]
        configs.append({"id": str(c.get("id") or f"custom-{i+1}"), "name": str(c.get("name") or f"دستور دلخواه {i+1}"), "kind": str(c.get("kind") or "run"), "command": [str(x) for x in cmd], "command_display": str(c.get("command_display") or " ".join(str(x) for x in cmd)), "cwd": ".", "requires": req, "missing_tools": [r for r in req if not (tools.get(r) or {}).get("available")], "runnable": all((tools.get(r) or {}).get("available") for r in req), "description": str(c.get("description") or ""), "debug_supported": False, "language": "custom", "source": "custom"})
    return configs


FRAMEWORK_COMPLETIONS: dict[str, list[tuple[str, str, str]]] = {
    "django": [
        ("from django.shortcuts import render, redirect, get_object_or_404", "keyword", "Django shortcuts"),
        ("from django.http import HttpResponse, JsonResponse", "keyword", "Django HTTP responses"),
        ("from django.db import models", "keyword", "Django models"),
        ("from django.contrib import admin", "keyword", "Django admin"),
        ("from django.urls import path, include", "keyword", "Django URL routing"),
        ("from django.conf import settings", "keyword", "Django settings"),
        ("from django.contrib.auth.decorators import login_required", "keyword", "Django auth decorator"),
        ("from django.views.decorators.http import require_POST", "keyword", "Django HTTP decorator"),
        ("from django.core.exceptions import ValidationError", "keyword", "Django validation"),
        ("from django.core.management import call_command", "keyword", "Django management call"),
        ("models.Model", "class", "Django model base class"),
        ("models.CharField(max_length=255)", "snippet", "Django char field"),
        ("models.TextField(blank=True)", "snippet", "Django text field"),
        ("models.IntegerField(default=0)", "snippet", "Django integer field"),
        ("models.BooleanField(default=False)", "snippet", "Django boolean field"),
        ("models.DateTimeField(auto_now_add=True)", "snippet", "Django timestamp field"),
        ("models.ForeignKey(", "snippet", "on_delete=models.CASCADE"),
        ("models.CASCADE", "constant", "Django cascade delete"),
        ("models.SET_NULL", "constant", "Django set null on delete"),
        ("models.ImageField(upload_to='images/')", "snippet", "Django image field"),
        ("models.FileField(upload_to='files/')", "snippet", "Django file field"),
        ("models.SlugField(unique=True)", "snippet", "Django slug field"),
        ("models.EmailField()", "snippet", "Django email field"),
        ("models.URLField(blank=True)", "snippet", "Django URL field"),
        ("admin.ModelAdmin", "class", "Django admin model"),
        ("admin.site.register(", "function", "Register model in admin"),
        ("@admin.register", "keyword", "Register model decorator"),
        ("path('', views.index, name='index')", "snippet", "Django URL pattern"),
        ("include('app.urls')", "snippet", "Include app urls"),
        ("render(request, 'template.html', {'key': value})", "snippet", "Render a Django template"),
        ("redirect('name')", "function", "Redirect to a named URL"),
        ("get_object_or_404(Model, pk=pk)", "function", "Get object or raise 404"),
        ("JsonResponse({'ok': True})", "snippet", "JSON response"),
        ("HttpResponse(", "function", "Plain HTTP response"),
        ("urlpatterns = [", "snippet", "URL patterns list"),
        ("def __str__(self):", "function", "Model string representation"),
        ("@login_required", "keyword", "Require authenticated user"),
        ("@require_POST", "keyword", "Allow POST only"),
        ("settings.AUTH_USER_MODEL", "constant", "Django user model setting"),
        ("settings.MEDIA_URL", "constant", "Django media URL setting"),
        ("settings.MEDIA_ROOT", "constant", "Django media root setting"),
        ("objects.all()", "method", "QuerySet all"),
        ("objects.filter(", "method", "QuerySet filter"),
        ("objects.get(", "method", "QuerySet get"),
        ("objects.create(", "method", "QuerySet create"),
        ("self.save()", "method", "Save model instance"),
        ("get_absolute_url", "method", "Model canonical URL"),
        ("reverse_lazy(", "function", "Lazy URL reverse"),
        ("transaction.atomic", "function", "Atomic DB transaction"),
        ("class Meta:", "class", "Model metadata"),
        ("ordering = ['-created_at']", "property", "Default ordering"),
        ("manage.py runserver", "text", "Django dev server command"),
        ("manage.py makemigrations", "text", "Django make migrations"),
        ("manage.py migrate", "text", "Django apply migrations"),
        ("manage.py createsuperuser", "text", "Django superuser"),
        ("manage.py test", "text", "Django tests"),
    ],
    "flask": [
        ("from flask import Flask, render_template, request, redirect, url_for, jsonify, session", "keyword", "Flask imports"),
        ("Flask(__name__)", "class", "Flask app"),
        ("@app.route('/')", "keyword", "Flask route"),
        ("render_template('index.html')", "function", "Render template"),
        ("jsonify({'ok': True})", "function", "JSON response"),
        ("request.args.get('q')", "method", "Query parameter"),
        ("request.form.get('name')", "method", "Form field"),
        ("redirect(url_for('index'))", "function", "Redirect"),
        ("url_for('static', filename='style.css')", "function", "Static URL"),
        ("app.run(debug=True)", "method", "Run dev server"),
    ],
    "fastapi": [
        ("from fastapi import FastAPI, HTTPException, Depends", "keyword", "FastAPI imports"),
        ("from pydantic import BaseModel", "keyword", "Pydantic model"),
        ("app = FastAPI()", "snippet", "FastAPI app"),
        ("@app.get('/')", "keyword", "GET route"),
        ("@app.post('/')", "keyword", "POST route"),
        ("HTTPException(status_code=404, detail='Not found')", "snippet", "HTTP error"),
        ("uvicorn main:app --reload", "text", "Run FastAPI dev server"),
    ],
    "react": [
        ("import React, { useState, useEffect, useMemo, useCallback } from 'react'", "keyword", "React imports"),
        ("useState(", "function", "React state hook"),
        ("useEffect(() => {}, [])", "snippet", "React effect hook"),
        ("useMemo(() => {}, [])", "snippet", "React memo hook"),
        ("useCallback(() => {}, [])", "snippet", "React callback hook"),
        ("export default function App()", "class", "React component"),
        ("className=", "property", "React className"),
        ("onClick={() => {}}", "property", "Click handler"),
    ],
    "next": [
        ("'use client'", "keyword", "Next.js client component"),
        ("import Link from 'next/link'", "keyword", "Next Link"),
        ("import { useRouter } from 'next/navigation'", "keyword", "Next router"),
        ("export default function Page()", "class", "Next.js page"),
        ("export async function getServerSideProps()", "function", "Next.js SSR data"),
    ],
    "vue": [
        ("import { ref, computed, onMounted } from 'vue'", "keyword", "Vue imports"),
        ("<template>", "keyword", "Vue template"),
        ("<script setup>", "keyword", "Vue script setup"),
        ("defineProps", "function", "Vue props"),
        ("v-for=\"item in items\"", "property", "Vue list rendering"),
        ("v-model=\"value\"", "property", "Vue two-way binding"),
        ("@click=\"handler\"", "property", "Vue click handler"),
    ],
    "express": [
        ("const express = require('express')", "keyword", "Express import"),
        ("const app = express()", "snippet", "Express app"),
        ("app.use(express.json())", "snippet", "JSON body parser"),
        ("app.get('/', (req, res) => {})", "snippet", "Express GET route"),
        ("app.post('/', (req, res) => {})", "snippet", "Express POST route"),
        ("res.json({ ok: true })", "method", "JSON response"),
        ("app.listen(3000)", "snippet", "Listen on port"),
    ],
    "laravel": [
        ("Route::get('/', function () { return view('welcome'); });", "snippet", "Laravel route"),
        ("return view('welcome');", "snippet", "Laravel view"),
        ("$request->validate([...]);", "snippet", "Laravel validation"),
        ("return response()->json([]);", "snippet", "Laravel JSON response"),
        ("use Illuminate\\Http\\Request;", "keyword", "Laravel request"),
        ("php artisan serve", "text", "Laravel dev server"),
        ("php artisan migrate", "text", "Laravel migrations"),
        ("php artisan make:model Post -m", "text", "Laravel make model"),
        ("composer install", "text", "Install PHP dependencies"),
    ],
}

GENERIC_CODE_COMPLETIONS: dict[str, list[tuple[str, str, str]]] = {
    "python": [
        ("def ", "keyword", "Define function"),
        ("async def ", "keyword", "Define async function"),
        ("class ", "keyword", "Define class"),
        ("if __name__ == \"__main__\":", "snippet", "Script entry point"),
        ("try:\n    ...\nexcept Exception as exc:\n    ...", "snippet", "Error handling"),
        ("with open(", "function", "Open file context"),
        ("print(", "function", "Print value"),
        ("len(", "function", "Length"),
        ("range(", "function", "Range"),
        ("enumerate(", "function", "Enumerate"),
        ("isinstance(", "function", "Type check"),
    ],
    "javascript": [
        ("console.log(", "function", "Log to console"),
        ("async function ", "keyword", "Async function"),
        ("await ", "keyword", "Await promise"),
        ("export function ", "keyword", "Export function"),
        ("try {\n  ...\n} catch (error) {\n  ...\n}", "snippet", "Error handling"),
        ("document.querySelector(", "function", "Query DOM element"),
        ("addEventListener(", "method", "Event listener"),
    ],
    "typescript": [
        ("interface ", "keyword", "Interface"),
        ("type ", "keyword", "Type alias"),
        ("export type ", "keyword", "Export type"),
        ("async function ", "keyword", "Async function"),
        ("const ", "keyword", "Constant"),
    ],
}

_INTEL_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}


def _project_scan_files(project: Path, limit: int = 900) -> list[Path]:
    out: list[Path] = []
    heavy = {".git", ".neuroforge", "node_modules", ".venv", "venv", "env", "__pycache__", "dist", "build", ".next", ".nuxt", "target", "coverage", "media", "staticfiles"}
    for current, dirs, files in os.walk(project):
        dirs[:] = sorted(d for d in dirs if d not in heavy and not d.startswith(".git"))
        for name in sorted(files):
            out.append(Path(current) / name)
            if len(out) >= limit:
                return out
    return out


def detect_frameworks(project: str | Path) -> list[dict[str, Any]]:
    project = Path(project).expanduser().resolve()
    try:
        files = _project_scan_files(project)
    except Exception:
        files = []
    rels = {f.relative_to(project).as_posix().lower() for f in files if project in f.parents or f == project}
    py_texts: list[str] = []
    js_texts: list[str] = []
    css_texts: list[str] = []
    pkg: dict[str, Any] = {}
    composer_text = ""
    for f in files:
        low = f.name.lower()
        rel = f.relative_to(project).as_posix().lower() if project in f.parents else ""
        try:
            if low.startswith("requirements") or low in {"pyproject.toml", "pipfile"}:
                py_texts.append(f.read_text(encoding="utf-8", errors="replace")[:30000].lower())
            elif low == "manage.py":
                py_texts.append(f.read_text(encoding="utf-8", errors="replace")[:5000].lower())
            elif low == "package.json" and rel.count("/") == 0:
                try:
                    pkg = json.loads(f.read_text(encoding="utf-8", errors="replace"))
                except Exception:
                    pkg = {}
            elif low == "composer.json":
                composer_text = f.read_text(encoding="utf-8", errors="replace").lower()[:20000]
            elif f.suffix.lower() == ".py" and len(py_texts) < 70 and f.stat().st_size < 300_000:
                py_texts.append(f.read_text(encoding="utf-8", errors="replace")[:30000])
            elif f.suffix.lower() in {".js", ".jsx", ".ts", ".tsx", ".vue", ".svelte"} and len(js_texts) < 70 and f.stat().st_size < 300_000:
                js_texts.append(f.read_text(encoding="utf-8", errors="replace")[:24000])
            elif f.suffix.lower() in {".css", ".scss"} and len(css_texts) < 20 and f.stat().st_size < 200_000:
                css_texts.append(f.read_text(encoding="utf-8", errors="replace")[:16000])
        except Exception:
            continue
    py = "\n".join(py_texts)
    js = "\n".join(js_texts)
    css = "\n".join(css_texts)
    deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})} if isinstance(pkg, dict) else {}
    found: list[dict[str, Any]] = []

    def add(fid: str, name: str, language: str, evidence: list[str]) -> None:
        if evidence:
            found.append({"id": fid, "name": name, "language": language, "evidence": evidence[:3]})

    ev = []
    if "manage.py" in rels:
        ev.append("manage.py")
    if "django" in py:
        ev.append("django in requirements/imports")
    add("django", "Django", "python", ev)
    ev = []
    if re.search(r"\bfrom flask\b|\bimport flask\b|\bflask\s*\(", py):
        ev.append("flask import")
    add("flask", "Flask", "python", ev)
    ev = []
    if re.search(r"\bfrom fastapi\b|\bimport fastapi\b|\bfastapi\s*\(", py):
        ev.append("fastapi import")
    add("fastapi", "FastAPI", "python", ev)
    ev = []
    if "react" in deps or re.search(r"from ['\"]react['\"]|require\(['\"]react['\"]\)", js):
        ev.append("react dependency/import")
    add("react", "React", "javascript", ev)
    ev = []
    if "next" in deps or any(r.startswith("next.config") for r in rels):
        ev.append("next dependency/config")
    add("next", "Next.js", "javascript", ev)
    ev = []
    if "vue" in deps or any(r.endswith(".vue") for r in rels):
        ev.append("vue dependency/.vue SFC")
    add("vue", "Vue", "javascript", ev)
    ev = []
    if "express" in deps or re.search(r"require\(['\"]express['\"]\)|from ['\"]express['\"]", js):
        ev.append("express dependency/import")
    add("express", "Express", "javascript", ev)
    ev = []
    if "artisan" in rels or "laravel/framework" in composer_text or "laravel/framework" in py:
        ev.append("artisan / laravel/framework")
    add("laravel", "Laravel", "php", ev)
    ev = []
    if "tailwindcss" in deps or "@tailwind" in css or "tailwindcss" in css:
        ev.append("tailwind dependency/css")
    add("tailwind", "Tailwind CSS", "css", ev)
    return found


def _project_symbols(project: Path, frameworks: list[dict[str, Any]], limit: int = 260) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    exts = {".py", ".js", ".jsx", ".ts", ".tsx", ".vue", ".php", ".go", ".rs", ".java", ".cs", ".rb", ".kt", ".swift", ".dart"}
    for f in _project_scan_files(project, limit=500):
        if f.suffix.lower() not in exts or len(items) >= limit:
            continue
        try:
            if f.stat().st_size > 160_000:
                continue
            text = f.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        rel = f.relative_to(project).as_posix() if project in f.parents else f.name
        ext = f.suffix.lower()
        found: list[tuple[str, str, str]] = []
        if ext == ".py":
            for m in re.finditer(r"(?m)^\s*(?:async\s+)?def\s+([A-Za-z_]\w*)\s*\(", text):
                found.append((m.group(1), "function", "function"))
            for m in re.finditer(r"(?m)^\s*class\s+([A-Za-z_]\w*)", text):
                found.append((m.group(1), "class", "class"))
            for m in re.finditer(r"(?m)^([A-Z][A-Z0-9_]{2,})\s*=", text):
                found.append((m.group(1), "constant", "constant"))
            for m in re.finditer(r"(?m)^\s*([a-zA-Z_]\w*)\s*=\s*models\.(\w+)\(", text):
                found.append((m.group(1), "property", f"model field ({m.group(2)})"))
        elif ext in {".js", ".jsx", ".ts", ".tsx", ".vue"}:
            for m in re.finditer(r"(?m)^\s*(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)", text):
                found.append((m.group(1), "function", "function"))
            for m in re.finditer(r"(?m)^\s*(?:export\s+)?class\s+([A-Za-z_$][\w$]*)", text):
                found.append((m.group(1), "class", "class"))
            for m in re.finditer(r"(?m)^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=", text):
                found.append((m.group(1), "variable", "variable"))
            for m in re.finditer(r"(?m)^\s*(?:export\s+)?(?:interface|type)\s+([A-Za-z_$][\w$]*)", text):
                found.append((m.group(1), "type", "type"))
        elif ext == ".php":
            for m in re.finditer(r"(?m)^\s*(?:public\s+|private\s+|protected\s+)?function\s+([A-Za-z_]\w*)", text):
                found.append((m.group(1), "function", "method"))
            for m in re.finditer(r"(?m)^\s*class\s+([A-Za-z_]\w*)", text):
                found.append((m.group(1), "class", "class"))
        elif ext == ".go":
            for m in re.finditer(r"(?m)^func\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)", text):
                found.append((m.group(1), "function", "function"))
            for m in re.finditer(r"(?m)^type\s+([A-Za-z_]\w*)\s+(?:struct|interface)", text):
                found.append((m.group(1), "class", "type"))
        elif ext == ".rs":
            for m in re.finditer(r"(?m)^\s*(?:pub\s+)?(?:async\s+)?fn\s+([A-Za-z_]\w*)", text):
                found.append((m.group(1), "function", "function"))
            for m in re.finditer(r"(?m)^\s*(?:pub\s+)?(?:struct|enum|trait)\s+([A-Za-z_]\w*)", text):
                found.append((m.group(1), "class", "type"))
        elif ext == ".java":
            for m in re.finditer(r"(?m)^\s*(?:public|private|protected)\s+(?:static\s+)?(?:[\w<>\[\]]+)\s+([A-Za-z_]\w*)\s*\(", text):
                found.append((m.group(1), "function", "method"))
            for m in re.finditer(r"(?m)^\s*(?:public\s+)?class\s+([A-Za-z_]\w*)", text):
                found.append((m.group(1), "class", "class"))
        else:
            for m in re.finditer(r"(?m)\b(?:function|def|fn|fun)\s+([A-Za-z_]\w*)", text):
                found.append((m.group(1), "function", "function"))
        for label, typ, kind in found:
            if not label or len(label) < 2 or (label, typ) in seen:
                continue
            seen.add((label, typ))
            items.append({"label": label, "type": typ, "detail": f"{kind} · {rel}", "file": rel, "source": "project"})
            if len(items) >= limit:
                break
    return items


def intelligence(project: str | Path, raw_path: str = "") -> dict[str, Any]:
    """Framework-aware completions + project symbols for the code editor (Django/Flask/FastAPI/React/Next/Vue/Express/Laravel...)."""
    project = Path(project).expanduser().resolve()
    cache_key = str(project)
    now_ts = time.time()
    cached = _INTEL_CACHE.get(cache_key)
    if cached and now_ts - cached[0] < 25:
        data = dict(cached[1])
    else:
        frameworks = detect_frameworks(project)
        completions: list[dict[str, Any]] = []
        seen: set[str] = set()

        def push(label: str, typ: str, detail: str, source: str, boost: int, kind: str = "completion") -> None:
            key = f"{label}|{typ}"
            if key in seen:
                return
            seen.add(key)
            completions.append({"label": label, "type": typ, "detail": detail, "source": source, "boost": boost, "kind": kind})

        for fw in frameworks:
            for label, typ, detail in FRAMEWORK_COMPLETIONS.get(str(fw.get("id") or ""), []):
                push(label, typ, f"{fw['name']} · {detail}", fw["name"], 95, "framework")
        for sym in _project_symbols(project, frameworks):
            push(sym["label"], sym["type"], sym["detail"], "project", 72, "symbol")
        data = {"ok": True, "project": str(project), "frameworks": frameworks, "framework_ids": [f["id"] for f in frameworks], "completions": completions[:1400], "count": len(completions), "note": "Framework-aware suggestions combine detected project frameworks (Django, Flask, FastAPI, React, Next.js, Vue, Express, Laravel, Tailwind) with symbols found in this project; full type inference requires an LSP."}
        _INTEL_CACHE[cache_key] = (now_ts, data)
    language = lang_for(raw_path) if raw_path else ""
    result = dict(data)
    result["language"] = language
    if language in GENERIC_CODE_COMPLETIONS:
        extra = [{"label": label, "type": typ, "detail": detail, "source": "language", "boost": 40, "kind": "snippet"} for label, typ, detail in GENERIC_CODE_COMPLETIONS[language]]
        existing = {c["label"] for c in result.get("completions") or []}
        result["completions"] = list(result.get("completions") or []) + [item for item in extra if item["label"] not in existing]
    return result


def _framework_commands(frameworks: list[dict[str, Any]]) -> list[tuple[str, str]]:
    ids = {str(f.get("id")) for f in frameworks}
    out: list[tuple[str, str]] = []
    if "django" in ids:
        out += [("اجرای سرور توسعه", "python manage.py runserver"), ("ساخت مهاجرت‌ها", "python manage.py makemigrations"), ("اعمال مهاجرت‌ها", "python manage.py migrate"), ("تست‌ها", "python manage.py test"), ("ساخت کاربر ادمین", "python manage.py createsuperuser")]
    if "flask" in ids:
        out += [("اجرای سرور توسعه", "flask --app app run --debug"), ("تست‌ها", "pytest -q")]
    if "fastapi" in ids:
        out += [("اجرای سرور توسعه", "uvicorn main:app --reload"), ("تست‌ها", "pytest -q")]
    if ids & {"react", "next", "vue", "express"}:
        out += [("اجرای توسعه", "npm run dev"), ("ساخت نسخهٔ نهایی", "npm run build"), ("نصب وابستگی‌ها", "npm install")]
    if "laravel" in ids:
        out += [("اجرای سرور توسعه", "php artisan serve"), ("مهاجرت دیتابیس", "php artisan migrate"), ("نصب وابستگی‌ها", "composer install")]
    return out


def toolchain_assistant(project: str | Path, text: str) -> dict[str, Any]:
    project = Path(project).expanduser().resolve()
    tc = discover_toolchain(project, refresh=True)
    frameworks = detect_frameworks(project)
    low = str(text or "").lower()
    missing = tc.get("missing") or []
    ready = [t for t in tc["tools"] if t["available"] and (t["id"] in tc["required"] or t["id"] in {"python", "node"} or t["source"] in {"project_venv", "manual"})]
    runnable = [c for c in tc["run_configs"] if c.get("runnable")]
    blocks: list[dict[str, Any]] = []

    project_lines = [f"نام پروژه: {tc['project_name']}", f"فناوری‌های شناسایی‌شده: {', '.join(tc['stack']) or 'نامشخص'}"]
    if frameworks:
        project_lines.append("فریم‌ورک‌ها: " + "، ".join(f"{f['name']} ({'، '.join(f['evidence'][:2])})" for f in frameworks))
    else:
        project_lines.append("فریم‌ورک شناخته‌شده‌ای از روی فایل‌های پروژه تشخیص داده نشد.")
    blocks.append({"title": "شناسایی پروژه", "lines": project_lines, "commands": []})

    tool_lines = [f"• {t['name']} — {t['source_label']} — {t['version'][:46]}" for t in ready[:10]] or ["ابزار آماده‌ای در مسیرهای پروژه/سیستم پیدا نشد."]
    if tc["selected_python"]["path"]:
        source = tc["selected_python"].get("source_label") or tc["selected_python"].get("source") or ""
        tool_lines.append(f"مفسر Python انتخاب‌شده: {tc['selected_python']['path']} ({source})")
    blocks.append({"title": "ابزارهای آماده", "lines": tool_lines, "commands": []})

    if missing:
        miss_lines = [f"• {name}" for name in missing]
        hints = [f"{r.get('tool') or r.get('id') or ''}: {r.get('install_hint') or r.get('hint') or r.get('message') or ''}".strip(": ") for r in (tc.get("recommendations") or [])[:4]]
        if hints:
            miss_lines.append("راهنمای رفع کمبود: " + " | ".join(hints))
        miss_lines.append("هیچ ابزاری خودکار نصب نمی‌شود و PATH تغییر نمی‌کند؛ می‌توانی مسیر دستی بدهی.")
        blocks.append({"title": "ابزارهای کم", "lines": miss_lines, "commands": []})

    commands: list[str] = []
    if runnable:
        for c in runnable[:6]:
            commands.append(f"{c.get('command_display') or ' '.join(c.get('command') or [])}")
    fw_commands = _framework_commands(frameworks)
    for _label, cmd in fw_commands:
        if cmd not in commands:
            commands.append(cmd)
    if commands:
        detail_lines = []
        for c in runnable[:4]:
            detail_lines.append(f"• {c['name']} ← {c.get('command_display')}")
        for label, cmd in fw_commands:
            detail_lines.append(f"• {label} ← {cmd}")
        blocks.append({"title": "دستورهای آمادهٔ اجرا و تست", "lines": detail_lines[:12], "commands": commands[:12]})

    if "python" in tc["stack"] or tc["selected_python"]["path"]:
        blocks.append({"title": "نکتهٔ اجرای Python", "lines": ["از مفسر انتخاب‌شده (اول محیط مجازی پروژه، سپس تنظیم پروژه، سپس سیستم) استفاده کن. در ترمینال NCE دستور python خودکار به همین مفسر وصل می‌شود."], "commands": []})

    asks_tool_change = any(k in low for k in ("عوض", "تغییر", "change", "switch"))
    text_lines: list[str] = []
    for b in blocks:
        text_lines.append(f"▸ {b['title']}")
        text_lines.extend(str(line) for line in b["lines"])
        text_lines.append("")
    answer = "\n".join(text_lines).strip()
    return {
        "ok": True, "assistant": "toolchain", "answer": answer, "blocks": blocks, "frameworks": frameworks,
        "requires_confirmation_for_changes": True, "auto_install": False,
        "toolchain": {"stack": tc["stack"], "missing": missing, "selected_python": tc["selected_python"], "ready": [t["id"] for t in ready]},
        "plan": ({"actions": [{"action": "set_tool_path", "endpoint": "/api/projects/{id}/nce/toolchain/config", "payload_hint": {"tool_paths": {"python": "<مسیر python.exe موردنظر>"}}, "requires_confirm": True, "note": "تغییر نسخهٔ Python فقط با انتخاب دستی مسیر معتبر یا ساخت/تنظیم محیط مجازی پروژه انجام می‌شود؛ ما خودکار نسخهٔ سیستم را عوض نمی‌کنیم."}]} if asks_tool_change else None),
    }


# ---------------------------------------------------------------------------------------------
# Process runner (real commands) + Python debug sessions + shell session
# ---------------------------------------------------------------------------------------------
class RunProcess:
    def __init__(self, label: str, kind: str, command: Any, cwd: str, *, shell: bool = False) -> None:
        self.shell = shell
        self.id = "run_" + uuid.uuid4().hex[:10]
        self.label = label
        self.kind = kind
        self.command = command
        self.cwd = cwd
        self.started_at = _now()
        self.lines: deque[str] = deque(maxlen=600)
        self.status = "starting"
        self.exit_code: int | None = None
        self.proc: subprocess.Popen[str] | None = None
        self.lock = threading.Lock()

    def start(self) -> None:
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1", "NO_COLOR": "1", "FORCE_COLOR": "0"}
        self.proc = subprocess.Popen(self.command, cwd=self.cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", bufsize=1, env=env, shell=self.shell, creationflags=CREATE_NO_WINDOW)
        self.status = "running"
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self) -> None:
        assert self.proc is not None and self.proc.stdout is not None
        try:
            for line in self.proc.stdout:
                with self.lock:
                    self.lines.append(line.rstrip("\n"))
        except Exception:  # noqa: BLE001
            pass
        code = self.proc.wait()
        with self.lock:
            self.exit_code = code
            self.status = "exited" if code == 0 else "failed"

    def snapshot(self, from_index: int = 0) -> dict[str, Any]:
        with self.lock:
            lines = list(self.lines)
            return {"ok": True, "id": self.id, "label": self.label, "kind": self.kind, "command": self.command, "cwd": self.cwd, "started_at": self.started_at, "status": self.status, "running": self.status in {"starting", "running"}, "exit_code": self.exit_code, "output": "\n".join(lines), "new_output": "\n".join(lines[from_index:]), "line_count": len(lines), "pid": self.proc.pid if self.proc else None}

    def stop(self) -> dict[str, Any]:
        if self.proc and self.proc.poll() is None:
            try:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/pid", str(self.proc.pid), "/T", "/F"], capture_output=True, timeout=10, creationflags=CREATE_NO_WINDOW)
                else:
                    self.proc.terminate()
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
            self.status = "stopped"
        return self.snapshot()


class DebugSession:
    def __init__(self, project: Path, python_path: str, file: str, args: list[str]) -> None:
        self.id = "dbg_" + uuid.uuid4().hex[:8]
        self.project = project
        self.file = file
        self.lines: list[str] = []
        self.lock = threading.Lock()
        self.alive = True
        self.started_at = _now()
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1", "NO_COLOR": "1"}
        self.proc = subprocess.Popen([python_path, "-u", "-m", "pdb", file, *args], cwd=str(project), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", bufsize=1, env=env, creationflags=CREATE_NO_WINDOW)
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self) -> None:
        assert self.proc.stdout is not None
        try:
            for line in self.proc.stdout:
                with self.lock:
                    self.lines.append(line.rstrip("\n"))
        except Exception:  # noqa: BLE001
            pass
        try:
            self.proc.wait(timeout=3)
        except Exception:
            pass
        with self.lock:
            self.alive = False
            self.lines.append("— پایان نشست دیباگ —")

    def send(self, command: str, wait: float = 0.45) -> dict[str, Any]:
        start = len(self.lines)
        if self.alive and self.proc.stdin and command:
            try:
                self.proc.stdin.write(command + "\n")
                self.proc.stdin.flush()
            except Exception as exc:  # noqa: BLE001
                with self.lock:
                    self.lines.append(f"debug write error: {exc}")
        time.sleep(wait)
        with self.lock:
            new = self.lines[start:]
            return {"ok": True, "session_id": self.id, "command": command, "alive": self.alive, "exit_code": self.proc.poll(), "new_output": "\n".join(new), "output": "\n".join(self.lines[-120:])}

    def close(self) -> dict[str, Any]:
        try:
            if self.alive and self.proc.stdin:
                self.proc.stdin.write("q\n")
                self.proc.stdin.flush()
        except Exception:
            pass
        time.sleep(0.2)
        if self.proc.poll() is None:
            try:
                self.proc.kill()
            except Exception:
                pass
        self.alive = False
        return {"ok": True, "session_id": self.id, "closed": True, "output": "\n".join(self.lines[-80:])}


class ProcessManager:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.runs: dict[str, RunProcess] = {}
        self.debugs: dict[str, DebugSession] = {}

    def start(self, project: Path, command: Any, *, label: str = "Run", kind: str = "run", cwd: str | None = None, shell: bool = False) -> dict[str, Any]:
        if shell:
            work_dir = project
            if cwd:
                cand = (project / cwd).resolve()
                if project in cand.parents or cand == project:
                    work_dir = cand
            try:
                run = RunProcess(str(label), kind, str(command), str(work_dir), shell=True)
                run.start()
            except Exception as exc:  # noqa: BLE001
                return {"ok": False, "error": f"اجرای دستور ممکن نشد: {type(exc).__name__}: {exc}"}
            with self.lock:
                self.runs[run.id] = run
            return run.snapshot()
        tc = discover_toolchain(project)
        tools = {t["id"]: t for t in tc["tools"]}
        resolved: list[str] = []
        req_missing: list[str] = []
        for i, token in enumerate(command):
            tok = str(token)
            if tok == "{python}":
                path = tc["selected_python"]["path"]
                if not path:
                    req_missing.append("python")
                    resolved.append("python")
                else:
                    resolved.append(path)
            elif tok == "{npm}":
                npm = tools.get("npm") or {}
                pnpm = tools.get("pnpm") or {}
                if npm.get("available"):
                    resolved.append(npm["path"])
                elif pnpm.get("available"):
                    resolved.append(pnpm["path"])
                else:
                    req_missing.append("npm")
                    resolved.append("npm")
            else:
                if i == 0:
                    t = tools.get(tok) or next((v for v in tools.values() if Path(v["path"]).name.lower() in {tok.lower(), tok.lower() + ".exe", tok.lower() + ".cmd"}), None)
                    if t:
                        if not t["available"]:
                            req_missing.append(tok)
                        elif t["path"]:
                            resolved.append(t["path"])
                            continue
                    elif not shutil.which(tok) and not (project / tok).exists():
                        req_missing.append(tok)
                resolved.append(tok)
        if req_missing:
            return {"ok": False, "error": "ابزار(های) لازم پیدا نشد: " + "، ".join(sorted(set(req_missing))) + ". در بخش «زنجیرهٔ ابزار» وضعیت را ببین یا مسیر دستی بده؛ نصب خودکار انجام نمی‌شود.", "missing": sorted(set(req_missing))}
        work_dir = project
        if cwd:
            cand = (project / cwd).resolve()
            if project in cand.parents or cand == project:
                work_dir = cand
        try:
            if resolved and resolved[0].lower().endswith((".cmd", ".bat")):
                resolved = ["cmd.exe", "/d", "/c", *resolved]
            run = RunProcess(str(label), kind, resolved, str(work_dir))
            run.start()
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"اجرای دستور ممکن نشد: {type(exc).__name__}: {exc}"}
        with self.lock:
            self.runs[run.id] = run
            # keep registry bounded
            for old_id in list(self.runs)[:-25]:
                if not self.runs[old_id].snapshot()["running"]:
                    self.runs.pop(old_id, None)
        return run.snapshot()

    def status(self, run_id: str, from_index: int = 0) -> dict[str, Any]:
        with self.lock:
            run = self.runs.get(run_id)
        if not run:
            return {"ok": False, "error": "نشست اجرا پیدا نشد (شاید سرور ری‌استارت شده باشد)."}
        return run.snapshot(from_index)

    def list_runs(self) -> list[dict[str, Any]]:
        with self.lock:
            runs = list(self.runs.values())[-12:]
        return [{k: v for k, v in r.snapshot().items() if k not in {"output", "new_output"}} for r in runs]

    def stop(self, run_id: str) -> dict[str, Any]:
        with self.lock:
            run = self.runs.get(run_id)
        return run.stop() if run else {"ok": False, "error": "نشست اجرا پیدا نشد."}

    def _resolve_cfg_command(self, tc: dict[str, Any], cfg: dict[str, Any]) -> list[str]:
        tools = {t["id"]: t for t in tc["tools"]}
        resolved: list[str] = []
        for i, token in enumerate(cfg.get("command") or []):
            tok = str(token)
            if tok == "{python}":
                resolved.append(str(tc["selected_python"].get("path") or "python"))
            elif tok == "{npm}":
                npm = tools.get("npm") or {}
                pnpm = tools.get("pnpm") or {}
                resolved.append(str(npm.get("path") or pnpm.get("path") or "npm"))
            else:
                if i == 0:
                    t = tools.get(tok)
                    if t and t.get("path"):
                        resolved.append(str(t["path"]))
                        continue
                resolved.append(tok)
        return resolved

    def start_debug(self, project: Path, file: str = "", *, breakpoints: list[dict[str, Any]] | None = None, args: list[str] | None = None, auto_continue: bool = True, run_id: str = "", custom_command: str = "") -> dict[str, Any]:
        """Debug a single Python file OR a whole project run configuration (e.g. Django `manage.py runserver`) under pdb."""
        project = Path(project).expanduser().resolve()
        tc = discover_toolchain(project)
        py = tc["selected_python"]["path"]
        if not py:
            return {"ok": False, "error": "Python پیدا نشد؛ در زنجیرهٔ ابزار وضعیت را ببین یا مسیر دستی بده."}
        entry = ""
        script_args: list[str] = [str(a) for a in (args or [])][:20]
        debug_mode = "file"
        if run_id or custom_command:
            cfg = next((c for c in tc["run_configs"] if c["id"] == run_id), None) if run_id else None
            if custom_command:
                command = str(custom_command).strip()
                parts = command.split()
                if not parts:
                    return {"ok": False, "error": "دستور خالی است."}
                if Path(parts[0]).name.lower().startswith(("python", "py")):
                    parts = parts[1:]
                if not parts:
                    return {"ok": False, "error": "دستور Python معتبر نیست."}
                entry, script_args = parts[0], parts[1:] + script_args
            elif cfg is None:
                return {"ok": False, "error": "پیکربندی اجرای انتخاب‌شده پیدا نشد."}
            else:
                resolved = self._resolve_cfg_command(tc, cfg)
                is_python = str(cfg.get("language") or "").lower() == "python" or (bool(resolved) and Path(resolved[0]).name.lower().startswith(("python", "py")))
                if not is_python or len(resolved) < 2:
                    return {"ok": False, "error": "دیباگ کامل پروژه با pdb برای اجراهای Python فعال است (مثل Django/Flask/FastAPI). برای اجراهای دیگر از تب Run استفاده کن."}
                entry, script_args = resolved[1], resolved[2:] + script_args
                cwd_rel = str(cfg.get("cwd") or ".")
                if cwd_rel not in {"", "."} and not Path(entry).is_absolute():
                    entry = (Path(cwd_rel) / entry).as_posix()
                debug_mode = "project"
        else:
            try:
                full, rel = _safe_path(project, file)
            except ValueError as exc:
                return {"ok": False, "error": str(exc)}
            if not full.is_file() or full.suffix.lower() != ".py":
                return {"ok": False, "error": "برای دیباگ یک فایل Python انتخاب کن یا یک پیکربندی پروژه را در حالت دیباگ کامل اجرا کن."}
            entry = rel
        full_entry = Path(entry) if Path(entry).is_absolute() else (project / entry)
        if not full_entry.is_file():
            return {"ok": False, "error": f"فایل ورودی پیدا نشد: {entry}"}
        if not str(entry).lower().endswith(".py"):
            return {"ok": False, "error": "دیباگ pdb فقط برای اسکریپت‌های Python است."}
        try:
            session = DebugSession(project, py, entry, script_args)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"نشست دیباگ ساخته نشد: {type(exc).__name__}: {exc}"}
        with self.lock:
            self.debugs[session.id] = session
            for old in list(self.debugs)[:-6]:
                self.debugs.pop(old, None)
        time.sleep(0.65)
        session.send("", 0.05)
        for bp in breakpoints or []:
            try:
                bp_file = str(bp.get("file") or "") if isinstance(bp, dict) else ""
                if isinstance(bp, dict):
                    _, bp_rel = _safe_path(project, bp_file or entry)
                    ln = max(1, int(bp.get("line") or 1))
                    session.send(f"b {bp_rel}:{ln}", 0.2)
            except Exception:
                continue
        if auto_continue:
            final = session.send("c", 0.7)
        else:
            final = session.send("", 0.1)
        final.update({"session_id": session.id, "file": entry, "python": py, "breakpoints_set": len(breakpoints or []), "debug_mode": debug_mode, "args": script_args[:12]})
        return final

    def stop_debug(self, session_id: str) -> dict[str, Any]:
        with self.lock:
            session = self.debugs.get(str(session_id or ""))
        if not session:
            return {"ok": False, "error": "نشست دیباگ پیدا نشد."}
        res = session.close()
        with self.lock:
            self.debugs.pop(session.id, None)
        return res

    def debug_command(self, session_id: str, command: str) -> dict[str, Any]:
        with self.lock:
            session = self.debugs.get(str(session_id or ""))
        if not session:
            return {"ok": False, "error": "نشست دیباگ پیدا نشد.", "alive": False}
        cmd = str(command or "").strip()
        if cmd == "stop":
            return session.close()
        if not cmd:
            return {"ok": False, "error": "دستور دیباگ خالی است.", "session_id": session.id, "alive": session.alive}
        if len(cmd) > 300:
            return {"ok": False, "error": "دستور طولانی است.", "session_id": session.id, "alive": session.alive}
        return session.send(cmd)


PROCESSES = ProcessManager()


def run_project(project: str | Path, run_id: str, *, custom_command: str = "") -> dict[str, Any]:
    project = Path(project).expanduser().resolve()
    tc = discover_toolchain(project, refresh=True)
    if custom_command.strip():
        return PROCESSES.start(project, custom_command.strip(), label="Custom command", kind="custom", shell=True)
    cfg = next((c for c in tc["run_configs"] if c["id"] == run_id), None)
    if not cfg:
        return {"ok": False, "error": f"پیکربندی اجرای «{run_id}» پیدا نشد."}
    if cfg.get("missing_tools"):
        return {"ok": False, "error": "ابزارهای لازم برای این دستور پیدا نشد: " + "، ".join(cfg["missing_tools"]), "missing": cfg["missing_tools"]}
    return PROCESSES.start(project, list(cfg["command"]), label=cfg["name"], kind=cfg["kind"])


def run_configs(project: str | Path) -> dict[str, Any]:
    tc = discover_toolchain(project, refresh=True)
    return {"ok": True, "project": tc["project"], "stack": tc["stack"], "run_configs": tc["run_configs"], "missing": tc["missing"], "validation": tc["validation"], "policy": tc["policy"], "active_runs": PROCESSES.list_runs()}


def compute_diff(old: str, new: str, path: str) -> str:
    return "".join(difflib.unified_diff(str(old).splitlines(keepends=True), str(new).splitlines(keepends=True), fromfile=f"a/{path}", tofile=f"b/{path}", n=3))[:120_000]
