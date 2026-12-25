"""GitFlow Intelligence (GFI) — beginner-friendly, safety-first real Git & GitHub engine.

Uses the real `git` CLI for all local/remote VCS work (never HTTP-simulated) and the official
GitHub REST API for PR data when an origin remote + token are available. Every mutating or
risky operation returns a preview/plan first and requires explicit confirmation; nothing here
ever force-pushes, rewrites history, changes global git config or silently discards work.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------------------------
# Learning mode dictionary (simple Persian first, technical term + git equivalent on demand)
# ---------------------------------------------------------------------------------------------
LEARNING_TERMS: list[dict[str, str]] = [
    {"term": "Branch", "fa": "شاخهٔ جداگانه از پروژه", "simple": "یک مسیر مستقل برای کار روی تغییرات، بدون دست‌زدن به نسخهٔ اصلی.", "technical": "A movable pointer to a commit; isolates work until merged.", "command": "git switch -c <name>"},
    {"term": "Merge", "fa": "ادغام تغییرات", "simple": "وارد کردن تغییرات یک شاخه در شاخهٔ دیگر؛ اول می‌توانی دقیقاً ببینی چه چیزی عوض می‌شود.", "technical": "Combines histories of two branches; may produce conflicts.", "command": "git merge <branch>"},
    {"term": "Commit", "fa": "ثبت یک نسخه از تغییرات", "simple": "ذخیرهٔ یک نقطهٔ مشخص از وضعیت کد همراه با پیام توضیحی؛ مثل نقطهٔ ذخیره در بازی.", "technical": "Immutable snapshot object pointed to by HEAD.", "command": "git commit -m \"message\""},
    {"term": "Push", "fa": "فرستادن تغییرات به GitHub", "simple": "ارسال کامیت‌های کامپیوتر تو به مخزن آنلاین تا دیگران ببینند.", "technical": "Uploads local branch commits to the remote tracking branch.", "command": "git push origin <branch>"},
    {"term": "Pull", "fa": "دریافت و اعمال تغییرات جدید", "simple": "گرفتن تغییرات دیگران از GitHub و وارد کردن آن‌ها به پروژهٔ تو.", "technical": "Fetch + integrate remote commits (fast-forward or merge).", "command": "git pull --ff-only"},
    {"term": "Fetch", "fa": "بررسی تغییرات جدید", "simple": "دیدن تغییرات آنلاین بدون تغییر دادن فایل‌های تو.", "technical": "Downloads remote refs/objects without updating working tree.", "command": "git fetch --prune"},
    {"term": "Revert", "fa": "برگرداندن یک تغییر", "simple": "خنثی کردن اثر یک کامیت با ساخت یک کامیت جدید؛ تاریخچه پاک نمی‌شود.", "technical": "Creates a new commit that inverses the given commit.", "command": "git revert <commit>"},
    {"term": "Reset", "fa": "بازگرداندن وضعیت پروژه", "simple": "بردن پروژه به یک نقطهٔ قبلی؛ می‌تواند تغییرات بعدی را کنار بگذارد، برای همین اول پیش‌نمایش و پشتیبان می‌گیریم.", "technical": "Moves branch pointer/working tree; --hard discards changes.", "command": "git reset --hard <commit>"},
    {"term": "Conflict", "fa": "تداخل تغییرات", "simple": "جایی که دو نفر یک خط را متفاوت عوض کرده‌اند و Git نمی‌داند کدام را نگه دارد.", "technical": "Overlapping changes that cannot be auto-merged.", "command": "git status (resolve markers, then git add)"},
    {"term": "Diff", "fa": "مقایسهٔ تغییرات", "simple": "دیدن اینکه دقیقاً چه خطوطی اضافه، حذف یا عوض شده‌اند.", "technical": "Line-based comparison between two trees/commits.", "command": "git diff <a>..<b>"},
    {"term": "Stash", "fa": "کنار گذاشتن موقت تغییرات", "simple": "نگه‌داشتن کارهای نیمه‌تمام در یک جای امن تا بعداً ادامه بدهی؛ فایل‌هایت پاک نمی‌شوند.", "technical": "Saves dirty working tree changes onto a stack.", "command": "git stash push -u"},
    {"term": "Pull Request", "fa": "درخواست بررسی و ادغام", "simple": "درخواست از هم‌تیمی‌ها برای بررسی تغییرات یک شاخه و ادغام آن در شاخهٔ اصلی.", "technical": "GitHub PR: reviewable proposal to merge head into base.", "command": "(GitHub web / API)"},
    {"term": "Remote", "fa": "مخزن آنلاین", "simple": "نسخهٔ آنلاین پروژه روی GitHub یا سرور دیگر.", "technical": "Named URL to another repository (origin).", "command": "git remote -v"},
    {"term": "Upstream", "fa": "شاخهٔ همتای آنلاین", "simple": "شاخه‌ای در GitHub که شاخهٔ محلی تو با آن مقایسه می‌شود.", "technical": "Remote-tracking branch configured for the local branch.", "command": "git branch -vv"},
    {"term": "Blame", "fa": "مالکیت خطوط", "simple": "دیدن اینکه هر خط فایل آخرین بار توسط چه کسی و در چه زمانی تغییر کرده.", "technical": "Annotates each line with the last commit/author.", "command": "git blame <file>"},
    {"term": "Blame", "fa": "مالکیت خطوط", "simple": "دیدن اینکه هر خط فایل آخرین بار توسط چه کسی و در چه زمانی تغییر کرده.", "technical": "Annotates each line with the last commit/author.", "command": "git blame <file>"},
]


def _git(project: Path, args: list[str], *, timeout: int = 40, check_path: bool = True, allow_fail: bool = False) -> dict[str, Any]:
    env = os.environ.copy()
    env.update({"GIT_TERMINAL_PROMPT": "0", "GIT_PAGER": "cat", "LC_ALL": "C"})
    try:
        proc = subprocess.run(["git", "-C", str(project), *args], capture_output=True, timeout=timeout, env=env)
    except FileNotFoundError:
        return {"ok": False, "returncode": 127, "stdout": "", "stderr": "git executable not found"}
    except subprocess.TimeoutExpired:
        return {"ok": False, "returncode": 124, "stdout": "", "stderr": "git command timed out"}
    out = proc.stdout.decode("utf-8", errors="replace")
    err = proc.stderr.decode("utf-8", errors="replace")
    result = {"ok": proc.returncode == 0, "returncode": proc.returncode, "stdout": out, "stderr": err, "args": args}
    if not result["ok"] and not allow_fail:
        result["error"] = (err or out).strip()[:500]
    return result


def _short(text: str, limit: int = 300) -> str:
    clean = " ".join(str(text or "").split())
    return clean if len(clean) <= limit else clean[: limit - 1] + "…"


def _friendly_error(err: str) -> str:
    low = str(err or "").lower()
    if "not a git repository" in low:
        return "این پوشه هنوز مخزن Git نیست؛ اول باید با «ساخت مخزن» یا git init آن را به Git بسپاری."
    if "please tell me who you are" in low or "unable to auto-detect email" in low:
        return "هویت Git تنظیم نشده است. نام و ایمیل خودت را در تنظیمات همین مخزن وارد کن؛ ما هیچ‌وقت هویت جعلی نمی‌سازیم."
    if "would be overwritten" in low or "local changes to the following files" in low:
        return "تغییرات ذخیره‌نشده‌ای داری که با این عملیات تداخل دارند. اول آن‌ها را ثبت (Commit) یا موقتاً کنار (Stash) بگذار."
    if "not possible to fast-forward" in low or "diverging branches" in low or "need to specify how to reconcile" in low:
        return "تاریخچهٔ محلی و آنلاین از هم جدا شده‌اند. با «ادغام تغییرات» مقایسه و ادغام کن؛ ما هرگز به‌زور چیزی را جابه‌جا نمی‌کنیم."
    if "conflict" in low:
        return "تداخل تغییرات وجود دارد. ابتدا در بخش «مقایسه و ادغام» فایل‌های متداخل را ببین و حل کن."
    if "couldn't find remote ref" in low or "does not appear to be a git repository" in low:
        return "شاخه یا مخزن آنلاین پیدا نشد؛ اتصال Remote و نام شاخه را بررسی کن."
    if "authentication failed" in low or "permission denied" in low or "could not read username" in low:
        return "دسترسی به مخزن آنلاین برقرار نشد. توکن GitHub را در Env Vault (GITHUB_TOKEN) ذخیره کن یا دسترسی remote را بررسی کن."
    if "no upstream branch" in low or "has no upstream branch" in low:
        return "این شاخه هنوز همتای آنلاین (Upstream) ندارد؛ با Push اولیه و ثبت upstream حل می‌شود."
    if "not fully merged" in low:
        return "این شاخه تغییرات ادغام‌نشده دارد. اول در «مقایسه و ادغام» بررسی/ادغام کن تا کاری از دست نرود."
    if "nothing to commit" in low:
        return "تغییری برای ثبت وجود ندارد؛ همه چیز قبلاً ثبت شده است."
    return _short(err, 260) or "عملیات Git انجام نشد."


def is_repo(project: str | Path) -> bool:
    project = Path(project).expanduser().resolve()
    res = _git(project, ["rev-parse", "--is-inside-work-tree"], allow_fail=True)
    return bool(res["ok"] and res["stdout"].strip() == "true")


def _ensure_repo(project: str | Path) -> tuple[Path, dict[str, Any] | None]:
    project = Path(project).expanduser().resolve()
    if not project.is_dir():
        return project, {"ok": False, "is_repo": False, "error": "پوشهٔ پروژه روی دیسک وجود ندارد."}
    if not is_repo(project):
        return project, {"ok": False, "is_repo": False, "error": _friendly_error("not a git repository")}
    return project, None


def _safe_rel(project: Path, rel_path: str) -> str:
    raw = str(rel_path or "").replace("\\", "/").strip()
    while raw.startswith("./"):
        raw = raw[2:]
    if not raw or re.match(r"^[A-Za-z]:", raw) or raw.startswith("/"):
        raise ValueError("مسیر فایل نامعتبر است.")
    target = (project / raw).resolve()
    if target != project and project not in target.parents:
        raise ValueError("مسیر خارج از پوشهٔ پروژه است.")
    return target.relative_to(project).as_posix()


def _current_branch(project: Path) -> str:
    res = _git(project, ["rev-parse", "--abbrev-ref", "HEAD"], allow_fail=True)
    branch = res["stdout"].strip()
    if branch == "HEAD":
        sym = _git(project, ["symbolic-ref", "--short", "HEAD"], allow_fail=True)["stdout"].strip()
        return sym or "HEAD"
    return branch or "HEAD"


def _base_branch(project: Path) -> str:
    names = {b["name"] for b in _branch_rows(project)}
    for candidate in ("main", "master", "develop"):
        if candidate in names:
            return candidate
    cur = _current_branch(project)
    return cur if cur in names else (sorted(names)[0] if names else cur)


def _porcelain(project: Path) -> list[dict[str, str]]:
    res = _git(project, ["status", "--porcelain=v1", "-z", "--untracked-files=all"], allow_fail=True)
    if not res["ok"]:
        return []
    parts = [p for p in res["stdout"].split("\0") if p]
    rows: list[dict[str, str]] = []
    i = 0
    while i < len(parts):
        entry = parts[i]
        i += 1
        if len(entry) < 4:
            continue
        code, path = entry[:2], entry[3:]
        original = ""
        if code[0] in {"R", "C"} and i < len(parts):
            original = parts[i]
            i += 1
        rows.append({"code": code, "path": path.replace("\\", "/"), "original": original.replace("\\", "/"), "status": _status_label(code)})
    return rows


def _status_label(code: str) -> str:
    if code == "??":
        return "فایل جدید ثبت‌نشده"
    if "D" in code:
        return "حذف‌شده"
    if "R" in code:
        return "تغییر نام/جابه‌جا شده"
    if "A" in code:
        return "اضافه‌شده"
    if "M" in code:
        return "تغییرکرده"
    if "U" in code:
        return "تداخل دارد"
    return "تغییرکرده"


def _commit_meta(project: Path, rev: str = "HEAD") -> dict[str, Any]:
    res = _git(project, ["log", "-1", "--format=%H%x00%h%x00%an%x00%ae%x00%cI%x00%s%x00%P", rev], allow_fail=True)
    if not res["ok"] or not res["stdout"].strip():
        return {}
    parts = (res["stdout"].rstrip("\n").split("\x00") + [""] * 7)[:7]
    return {"full_sha": parts[0], "sha": parts[1], "author": parts[2], "email": parts[3], "date": parts[4], "subject": parts[5], "parents": parts[6].split() if parts[6] else []}


def _ahead_behind(project: Path, left: str, right: str) -> tuple[int, int]:
    res = _git(project, ["rev-list", "--left-right", "--count", f"{left}...{right}"], allow_fail=True)
    if not res["ok"]:
        return 0, 0
    parts = res["stdout"].strip().split()
    if len(parts) != 2:
        return 0, 0
    try:
        return int(parts[0]), int(parts[1])
    except ValueError:
        return 0, 0


def _branch_rows(project: Path) -> list[dict[str, Any]]:
    res = _git(project, ["for-each-ref", "--sort=-committerdate", "--format=%(refname:short)%00%(objectname:short)%00%(upstream:short)%00%(committerdate:iso-strict)%00%(subject)%00%(authorname)%00%(HEAD)", "refs/heads"], allow_fail=True)
    rows: list[dict[str, Any]] = []
    if not res["ok"]:
        return rows
    for line in res["stdout"].splitlines():
        parts = (line.split("\x00") + [""] * 7)[:7]
        if not parts[0]:
            continue
        rows.append({"name": parts[0], "sha": parts[1], "upstream": parts[2], "last_commit_at": parts[3], "last_subject": parts[4], "last_author": parts[5], "current": parts[6].strip() == "*"})
    return rows



def _identity(project: Path) -> dict[str, Any]:
    def cfg(key: str, scope: str = "") -> str:
        args = ["config"] + ([f"--{scope}"] if scope else []) + ["--get", key]
        r = _git(project, args, allow_fail=True)
        return r["stdout"].strip() if r["ok"] else ""

    local_name, local_email = cfg("user.name", "local"), cfg("user.email", "local")
    name = cfg("user.name") or local_name or cfg("user.name", "global")
    email = cfg("user.email") or local_email or cfg("user.email", "global")
    agent_like = bool(re.search(r"(?i)(neuroforge|opencode|claude|anthropic|copilot|openai|chatgpt|noreply@anthropic)", name + " " + email))
    return {"configured": bool(name and email), "effective": {"name": name, "email": email}, "local": {"name": local_name, "email": local_email}, "agent_like_identity": agent_like, "identity_changed": False}


def terms() -> dict[str, Any]:
    seen: set[str] = set()
    unique: list[dict[str, str]] = []
    for item in LEARNING_TERMS:
        if item["term"] in seen:
            continue
        seen.add(item["term"])
        unique.append(item)
    return {"ok": True, "mode": "learning", "terms": unique, "note": "Simple Persian first; technical term and real git command stay available on demand (Technical Details on Demand)."}


def _origin(project: Path) -> str:
    return _git(project, ["remote", "get-url", "origin"], allow_fail=True)["stdout"].strip()


def parse_github_remote(url: str) -> dict[str, str] | None:
    text = str(url or "").strip()
    m = re.search(r"github\.com[:/]([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$", text)
    if not m:
        return None
    return {"owner": m.group(1), "repo": m.group(2), "full_name": f"{m.group(1)}/{m.group(2)}"}


def overview(project: str | Path, *, github_token: str = "") -> dict[str, Any]:
    project, err = _ensure_repo(project)
    if err:
        return err
    branch = _current_branch(project)
    head = _commit_meta(project)
    changes = _porcelain(project)
    branches = _branch_rows(project)
    base = _base_branch(project)
    remote_url = _origin(project)
    gh = parse_github_remote(remote_url)
    upstream = _git(project, ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"], allow_fail=True)
    upstream_name = upstream["stdout"].strip() if upstream["ok"] else ""
    ahead_up = behind_up = 0
    if upstream_name:
        ahead_up, behind_up = _ahead_behind(project, "HEAD", upstream_name)
    behind_base, ahead_base = _ahead_behind(project, base, "HEAD") if branch != base else (0, 0)
    stashes = _stash_rows(project)
    recent = history(project, limit=8)["commits"]
    contributors = contributors_summary(project, limit=5)
    return {
        "ok": True, "is_repo": True, "project": str(project), "branch": branch, "base_branch": base, "head": head,
        "upstream": upstream_name, "ahead_upstream": ahead_up, "behind_upstream": behind_up,
        "ahead_of_base": ahead_base, "behind_base": behind_base,
        "dirty": bool(changes), "clean": not changes, "changes": changes[:200], "changes_count": len(changes),
        "branches": branches, "stashes": stashes[:20], "stash_count": len(stashes), "recent_commits": recent,
        "contributors": contributors["contributors"], "remote_url": remote_url, "github": {"connected": gh is not None, "repo": gh, "token_available": bool(github_token), "note": "خواندن Pull Requestها با GitHub API رسمی انجام می‌شود؛ توکن از Env Vault (GITHUB_TOKEN) یا اتصال GitHub می‌آید."},
        "explanation": f"الان روی شاخهٔ «{branch}» هستی" + (f" و {len(changes)} تغییر ذخیره‌نشده داری." if changes else " و همهٔ تغییرات ثبت شده‌اند.") + (f" نسبت به شاخهٔ اصلی «{base}» {ahead_base} قدم جلوتر و {behind_base} قدم عقب‌تری." if branch != base else ""),
        "learning_terms": [t for t in terms()["terms"] if t["term"] in {"Branch", "Commit", "Push", "Pull"}],
    }


def branches(project: str | Path) -> dict[str, Any]:
    project, err = _ensure_repo(project)
    if err:
        return err
    base = _base_branch(project)
    rows = _branch_rows(project)
    for row in rows:
        if row["name"] != base:
            behind, ahead = _ahead_behind(project, base, row["name"])
            row["ahead_of_base"] = ahead
            row["behind_base"] = behind
        else:
            row["ahead_of_base"] = 0
            row["behind_base"] = 0
        row["is_base"] = row["name"] == base
    return {"ok": True, "current": _current_branch(project), "base": base, "branches": rows, "note": "«جلوتر» یعنی کامیت‌هایی دارد که در شاخهٔ اصلی نیست؛ «عقب‌تر» یعنی کامیت‌های جدید شاخهٔ اصلی را هنوز ندارد."}


def branch_action(project: str | Path, action: str, name: str = "", *, base: str = "", confirm: bool = False, force: bool = False) -> dict[str, Any]:
    project, err = _ensure_repo(project)
    if err:
        return err
    action = str(action or "").strip().lower()
    name = str(name or "").strip()
    if action in {"create", "rename"} and not name:
        return {"ok": False, "error": "نام شاخه را وارد کن."}
    if action in {"delete", "switch"} and not name:
        return {"ok": False, "error": "نام شاخه مشخص نیست."}
    if name and not _git(project, ["check-ref-format", "--branch", name], allow_fail=True)["ok"]:
        return {"ok": False, "error": "نام شاخه نامعتبر است؛ از حروف انگلیسی، عدد، / و - استفاده کن (بدون فاصله)."}
    current = _current_branch(project)
    if action == "create":
        start = base or "HEAD"
        if base and not _git(project, ["rev-parse", "--verify", base], allow_fail=True)["ok"]:
            return {"ok": False, "error": f"مبنای «{base}» پیدا نشد."}
        exists = any(b["name"] == name for b in _branch_rows(project))
        if exists:
            return {"ok": False, "error": f"شاخهٔ «{name}» از قبل وجود دارد؛ برای رفتن به آن از «رفتن به شاخه» استفاده کن."}
        res = _git(project, ["switch", "-c", name, start])
        if not res["ok"]:
            return {"ok": False, "error": _friendly_error(res.get("error", "")), "technical": res.get("error", "")}
        return {"ok": True, "created": name, "from": start or current, "current": name, "simple": f"شاخهٔ جدید «{name}» ساخته شد و الان داخل آن هستی. کارهایت اینجا امن است و به شاخهٔ قبلی دست نمی‌زند.", "learning": "Branch — شاخهٔ جداگانه از پروژه"}
    if action == "switch":
        if name == current:
            return {"ok": True, "current": current, "simple": f"الان همین شاخهٔ «{name}» هستی."}
        exists = any(b["name"] == name for b in _branch_rows(project))
        if not exists:
            return {"ok": False, "error": f"شاخهٔ «{name}» وجود ندارد."}
        res = _git(project, ["switch", name])
        if not res["ok"]:
            return {"ok": False, "error": _friendly_error(res.get("error", "")), "technical": res.get("error", "")}
        return {"ok": True, "current": name, "simple": f"به شاخهٔ «{name}» رفتی. تغییرات ذخیره‌شده‌ات همرایت آمدند.", "learning": "Branch — شاخهٔ جداگانه از پروژه"}
    if action == "delete":
        if name == current:
            return {"ok": False, "error": "شاخه‌ای که الان داخلش هستی را نمی‌شود حذف کرد؛ اول به شاخهٔ دیگری برو."}
        row = next((b for b in _branch_rows(project) if b["name"] == name), None)
        if not row:
            return {"ok": False, "error": f"شاخهٔ «{name}» وجود ندارد."}
        if name == _base_branch(project) and not force:
            return {"ok": False, "error": "حذف شاخهٔ اصلی بدون تأیید صریح مجاز نیست."}
        ahead, behind = _ahead_behind(project, _base_branch(project), name)
        if not confirm:
            return {"ok": False, "requires_confirmation": True, "branch": name, "unmerged_ahead": ahead, "preview": {"ahead_of_base": ahead, "behind_base": behind, "last_subject": row.get("last_subject", "")}, "simple": f"شاخهٔ «{name}» {ahead} کامیت دارد که در شاخهٔ اصلی نیست. حذف فقط وقتی امن است که مطمئن باشی لازمشان نداری؛ برای تأیید دوباره اقدام کن." + (" با force هم کامیت‌های ادغام‌نشده حذف می‌شوند." if force else ""), "command": ("git branch -D " if force else "git branch -d ") + name, "learning": "Branch — حذف شاخه"}
        res = _git(project, ["branch", "-D" if force else "-d", name])
        if not res["ok"]:
            return {"ok": False, "error": _friendly_error(res.get("error", "")), "technical": res.get("error", ""), "hint": "اگر واقعاً مطمئنی، گزینهٔ حذف با تأیید صریح (force) را بزن؛ ولی اول با مقایسه مطمئن شو چیزی از دست نمی‌رود."}
        return {"ok": True, "deleted": name, "forced": force, "simple": f"شاخهٔ «{name}» حذف شد." + (" (با force)" if force else "")}
    if action == "rename":
        old = str(base or current).strip()
        if not old:
            return {"ok": False, "error": "نام شاخهٔ قدیمی مشخص نیست."}
        res = _git(project, ["branch", "-m", old, name])
        if not res["ok"]:
            return {"ok": False, "error": _friendly_error(res.get("error", ""))}
        return {"ok": True, "renamed": {"from": old, "to": name}}
    return {"ok": False, "error": "عملیات شاخه پشتیبانی نمی‌شود (create/switch/delete/rename)."}


def _conflict_preview(project: Path, target: str, source: str) -> dict[str, Any]:
    # Prefer merge-tree --write-tree when supported; fall back to older merge-tree output.
    res = _git(project, ["merge-tree", "--write-tree", "--name-only", "--messages", target, source], allow_fail=True)
    if res["returncode"] == 129 or "usage:" in (res.get("stderr") or "").lower():
        res = _git(project, ["merge-tree", "--name-only", "--messages", target, source], allow_fail=True)
    text = (res.get("stdout") or "") + "\n" + (res.get("stderr") or "")
    conflicts = sorted(set(re.findall(r"(?m)^CONFLICT[^:]*:\s*(?:Merge conflict in\s+|.*?in\s+)?([^\s]+)", text)))
    if not conflicts:
        for line in text.splitlines():
            m = re.match(r"^\s*([^\s]+)\s+in both$", line.strip())
            if m:
                conflicts.append(m.group(1))
    # Some git versions print 'changed in both' fallback; treat any conflict markers in merge output.
    if "changed in both" in text:
        for line in text.splitlines():
            if line.strip().startswith("added in") or line.strip().startswith("removed in"):
                continue
        conflicts = sorted(set(conflicts) | set(re.findall(r"(?m)^\s+base\s+\d+:\s*([^\s]+)", text)))
    return {"clean": len(conflicts) == 0 and res["returncode"] in {0, 1}, "conflicts": sorted(set(c for c in conflicts if c and c != "both")), "raw_exit": res["returncode"], "supported": not (res["returncode"] == 129)}


def compare(project: str | Path, base: str = "", head: str = "", *, max_patch: int = 120_000) -> dict[str, Any]:
    project, err = _ensure_repo(project)
    if err:
        return err
    base = str(base or "").strip() or _base_branch(project)
    head = str(head or "").strip() or _current_branch(project)
    for ref in (base, head):
        if not _git(project, ["rev-parse", "--verify", f"{ref}^{{commit}}"], allow_fail=True)["ok"]:
            return {"ok": False, "error": f"مرجع «{ref}» پیدا نشد."}
    b_ahead, a_behind = _ahead_behind(project, base, head)
    a, b = a_behind, b_ahead
    ns = _git(project, ["diff", "--numstat", f"{base}...{head}"], allow_fail=True)
    st = _git(project, ["diff", "--name-status", f"{base}...{head}"], allow_fail=True)
    status_map: dict[str, str] = {}
    for line in st["stdout"].splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            code = parts[0]
            path = parts[-1]
            status_map[path] = {"A": "added", "M": "modified", "D": "deleted", "R": "renamed", "C": "copied", "T": "type_changed"}.get(code[0], code)
    files: list[dict[str, Any]] = []
    for line in ns["stdout"].splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        added, deleted, path = parts[0], parts[1], parts[2]
        files.append({"path": path, "status": status_map.get(path, "modified"), "additions": int(added) if added.isdigit() else None, "deletions": int(deleted) if deleted.isdigit() else None})
    patch = _git(project, ["diff", f"{base}...{head}"], allow_fail=True)["stdout"]
    log = _git(project, ["log", "--format=%h%x00%an%x00%cI%x00%s", f"{base}..{head}"], allow_fail=True)["stdout"]
    commits = []
    for line in log.splitlines():
        parts = (line.split("\x00") + ["", "", "", ""])[:4]
        if parts[0]:
            commits.append({"sha": parts[0], "author": parts[1], "date": parts[2], "subject": parts[3]})
    conflict = _conflict_preview(project, base, head)
    files.sort(key=lambda f: ({"modified": 0, "added": 1, "deleted": 2}.get(f["status"], 3), f["path"]))
    return {
        "ok": True, "base": base, "head": head, "ahead": a, "behind": b, "commits": commits, "files": files,
        "stats": {"files_changed": len(files), "additions": sum(f["additions"] or 0 for f in files), "deletions": sum(f["deletions"] or 0 for f in files)},
        "patch": patch[:max_patch], "patch_truncated": len(patch) > max_patch,
        "merge_preview": {"clean": conflict["clean"], "conflicts": conflict["conflicts"], "method": "git merge-tree (no working tree changes)"},
        "plain_summary": (f"شاخهٔ «{head}» نسبت به «{base}» {a} کامیت جلوتر و {b} کامیت عقب‌تر است؛ {len(files)} فایل تغییر کرده" + (" و تداخلی پیش‌بینی نمی‌شود." if conflict["clean"] else f" و احتمال تداخل در {len(conflict['conflicts'])} فایل هست: {', '.join(conflict['conflicts'][:5])}.")),
        "note": "مقایسه فقط‌خواندنی است و هیچ فایلی را تغییر نمی‌دهد (three-dot diff از نقطهٔ انشعاب).",
    }


def merge(project: str | Path, source: str, target: str = "", *, confirm: bool = False, message: str = "") -> dict[str, Any]:
    project, err = _ensure_repo(project)
    if err:
        return err
    source = str(source or "").strip()
    if not source:
        return {"ok": False, "error": "شاخهٔ مبدأ (منبع) را مشخص کن."}
    if not _git(project, ["rev-parse", "--verify", f"{source}^{{commit}}"], allow_fail=True)["ok"]:
        return {"ok": False, "error": f"شاخه یا مرجع «{source}» پیدا نشد."}
    current = _current_branch(project)
    target = str(target or "").strip() or current
    if target == source:
        return {"ok": False, "error": "مبدأ و مقصد یکی هستند."}
    if not _git(project, ["rev-parse", "--verify", f"{target}^{{commit}}"], allow_fail=True)["ok"]:
        return {"ok": False, "error": f"شاخهٔ مقصد «{target}» پیدا نشد."}
    changes = _porcelain(project)
    preview = compare(project, target, source)
    if not preview.get("ok"):
        return preview
    gitops_client = None  # placeholder to make the safety contract explicit
    _ = gitops_client
    if changes:
        return {"ok": False, "blocked": True, "reason": "dirty_working_tree", "requires_clean_tree": True, "changes": changes[:20], "preview": preview, "simple": "برای ادغام امن، اول تغییرات ذخیره‌نشده‌ات را ثبت (Commit) یا موقتاً کنار (Stash) بگذار تا هیچ کاری از دست نرود. هیچ فایلی تغییر نکرد."}
    if not confirm:
        return {"ok": False, "requires_confirmation": True, "preview": preview, "source": source, "target": target, "simple": preview["plain_summary"] + f" اگر تأیید کنی، «{source}» داخل «{target}» ادغام می‌شود؛ قبلش می‌توانی فایل‌های تغییرکرده را ببینی.", "conflicts": preview["merge_preview"]["conflicts"], "learning": "Merge — ادغام تغییرات"}
    if preview["merge_preview"]["conflicts"]:
        return {"ok": False, "blocked": True, "reason": "merge_conflict", "conflicts": preview["merge_preview"]["conflicts"], "preview": preview, "simple": "ادغام انجام نشد چون در این فایل‌ها تداخل وجود دارد: " + "، ".join(preview["merge_preview"]["conflicts"][:8]) + ". هیچ تغییری اعمال نشد؛ اول تداخل‌ها را حل کن.", "hint": "در بخش «مقایسه و مقایسهٔ دو نسخه» می‌توانی diff هر فایل را ببینی و نسخهٔ درست را انتخاب کنی."}
    if current != target:
        switched = _git(project, ["switch", target])
        if not switched["ok"]:
            return {"ok": False, "error": _friendly_error(switched.get("error", ""))}
    msg = str(message or "").strip() or f"Merge branch '{source}' into {target}"
    res = _git(project, ["merge", "--no-ff", "-m", msg, source], timeout=90)
    if not res["ok"]:
        raw = (res.get("error") or "") + "\n" + (res.get("stdout") or "")
        # Collect conflicted files then abort so the user's repo is never left half-merged by GFI.
        conflicted = [line.strip() for line in _git(project, ["diff", "--name-only", "--diff-filter=U"], allow_fail=True)["stdout"].splitlines() if line.strip()]
        _git(project, ["merge", "--abort"], allow_fail=True)
        return {"ok": False, "blocked": True, "reason": "merge_conflict", "conflicts": conflicted or preview["merge_preview"]["conflicts"], "error": _friendly_error(raw), "simple": "ادغام به دلیل تداخل متوقف و به حالت قبل برگشت؛ هیچ چیز نصفه‌نیمه نماند.", "technical": _short(raw, 400)}
    head = _commit_meta(project)
    return {"ok": True, "merged": {"source": source, "target": target}, "commit": head, "files_changed": len(preview["files"]), "simple": f"تغییرات «{source}» با موفقیت داخل «{target}» ادغام شد. اگر لازم شد بعداً می‌توانی همین ادغام را با «برگرداندن تغییر» خنثی کنی.", "learning": "Merge — ادغام تغییرات", "undo_hint": f"برای برگشت امن، کامیت {head.get('sha', '')} را Revert کن (تاریخچه پاک نمی‌شود)."}


def history(project: str | Path, *, limit: int = 30, file: str = "") -> dict[str, Any]:
    project, err = _ensure_repo(project)
    if err:
        return err
    limit = max(1, min(int(limit or 30), 200))
    args = ["log", f"-{limit}", "--format=%H%x00%h%x00%an%x00%ae%x00%cI%x00%s%x00%D"]
    if file:
        args += ["--follow", "--", _safe_rel(project, file)]
    res = _git(project, args, allow_fail=True)
    commits = []
    for line in res["stdout"].splitlines():
        parts = (line.split("\x00") + [""] * 7)[:7]
        if parts[0]:
            stats = _git(project, ["show", "--shortstat", "--format=", parts[0]], allow_fail=True)["stdout"].strip()
            commits.append({"full_sha": parts[0], "sha": parts[1], "author": parts[2], "email": parts[3], "date": parts[4], "subject": parts[5], "refs": parts[6], "stats": stats})
    return {"ok": True, "file": file, "count": len(commits), "commits": commits}


def blame(project: str | Path, file: str) -> dict[str, Any]:
    project, err = _ensure_repo(project)
    if err:
        return err
    try:
        rel = _safe_rel(project, file)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    if not (project / rel).is_file():
        return {"ok": False, "error": f"فایل «{rel}» پیدا نشد یا هنوز ثبت نشده است."}
    res = _git(project, ["blame", "--line-porcelain", "--", rel], allow_fail=True)
    if not res["ok"]:
        return {"ok": False, "error": _friendly_error(res.get("error", "")), "technical": res.get("error", "")}
    lines: list[dict[str, Any]] = []
    cur: dict[str, Any] = {}
    for raw in res["stdout"].splitlines():
        if re.match(r"^[0-9a-f]{40}\s+\d+\s+\d+", raw):
            parts = raw.split()
            cur = {"commit": parts[0], "line": int(parts[2])}
        elif raw.startswith("author "):
            cur["author"] = raw[7:]
        elif raw.startswith("author-mail "):
            cur["email"] = raw[12:].strip("<>")
        elif raw.startswith("author-time "):
            try:
                cur["date"] = datetime.fromtimestamp(int(raw[12:]), tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            except Exception:
                cur["date"] = raw[12:]
        elif raw.startswith("summary "):
            cur["summary"] = raw[8:]
        elif raw.startswith("\t"):
            cur["text"] = raw[1:]
            lines.append(cur)
            cur = {}
            if len(lines) >= 500:
                break
    grouped: dict[str, dict[str, Any]] = {}
    for item in lines:
        key = item.get("email") or item.get("author") or "?"
        g = grouped.setdefault(key, {"author": item.get("author", ""), "email": item.get("email", ""), "last_date": item.get("date", ""), "lines": 0, "commits": set()})
        g["lines"] += 1
        g["commits"].add(item.get("commit", ""))
        if str(item.get("date", "")) > g["last_date"]:
            g["last_date"] = item.get("date", "")
    summary = [{"author": g["author"], "email": g["email"], "lines": g["lines"], "commits": len(g["commits"]), "last_date": g["last_date"]} for g in grouped.values()]
    summary.sort(key=lambda g: (-g["lines"], g["author"]))
    top = summary[0] if summary else None
    return {"ok": True, "file": rel, "line_count": len(lines), "lines": lines, "by_author": summary, "last_changed_by": top, "simple": (f"بیشترین خطوط فایل «{rel}» ({top['lines']} خط) آخرین بار توسط {top['author']} تغییر کرده‌اند." if top else f"برای فایل «{rel}» اطلاعات Blame پیدا نشد."), "note": "ترتیب خطوط همان فایل فعلی است؛ محدود به ۵۰۰ خط اول."}


def contributors_summary(project: str | Path, *, limit: int = 12) -> dict[str, Any]:
    project, err = _ensure_repo(project)
    if err:
        return err
    res = _git(project, ["shortlog", "-sne", "--all"], allow_fail=True)
    people: list[dict[str, Any]] = []
    for line in res["stdout"].splitlines():
        m = re.match(r"^\s*(\d+)\s+(.+?)\s*<([^>]+)>\s*$", line.strip())
        if not m:
            continue
        count, name, email = int(m.group(1)), m.group(2).strip(), m.group(3).strip()
        last = _git(project, ["log", "--all", "-1", "--format=%cI%x00%s", f"--author={email}"], allow_fail=True)["stdout"].strip().split("\x00")
        people.append({"name": name, "email": email, "commits": count, "last_active": last[0] if last else "", "last_subject": last[1] if len(last) > 1 else ""})
    people.sort(key=lambda p: (-p["commits"], p["name"]))
    return {"ok": True, "count": len(people), "contributors": people[: max(1, min(limit, 50))]}


def contributor_detail(project: str | Path, who: str, *, limit: int = 20) -> dict[str, Any]:
    project, err = _ensure_repo(project)
    if err:
        return err
    who = str(who or "").strip()
    if not who:
        return {"ok": False, "error": "نام یا ایمیل مشارکت‌کننده را مشخص کن."}
    people = contributors_summary(project, limit=50)["contributors"]
    match = next((p for p in people if who.lower() in (p["name"] + " " + p["email"]).lower() or who.lower() == p["email"].split("@")[0].lower()), None)
    author = match["email"] if match else who
    log = _git(project, ["log", "--all", f"-{max(1, min(limit, 100))}", f"--author={author}", "--format=%H%x00%h%x00%an%x00%ae%x00%cI%x00%s"], allow_fail=True)
    commits = []
    for line in log["stdout"].splitlines():
        parts = (line.split("\x00") + [""] * 6)[:6]
        if parts[0]:
            commits.append({"full_sha": parts[0], "sha": parts[1], "author": parts[2], "email": parts[3], "date": parts[4], "subject": parts[5]})
    num = _git(project, ["log", "--all", f"--author={author}", "--numstat", "--format=@@%h"], allow_fail=True)["stdout"]
    files: dict[str, dict[str, int]] = {}
    cur_sha = ""
    for line in num.splitlines():
        if line.startswith("@@"):
            cur_sha = line[2:].strip()
            continue
        parts = line.split("\t")
        if len(parts) == 3 and parts[2]:
            entry = files.setdefault(parts[2], {"additions": 0, "deletions": 0, "commits": set()})
            if parts[0].isdigit():
                entry["additions"] += int(parts[0])
            if parts[1].isdigit():
                entry["deletions"] += int(parts[1])
            entry["commits"].add(cur_sha)
    file_rows = sorted(({"path": p, "additions": v["additions"], "deletions": v["deletions"], "commits": len(v["commits"])} for p, v in files.items()), key=lambda x: (-(x["additions"] + x["deletions"]), x["path"]))
    if not match and not commits:
        return {"ok": False, "error": f"مشارکت‌کننده‌ای با «{who}» پیدا نشد."}
    return {
        "ok": True, "contributor": match or {"name": who, "email": who}, "commit_count_shown": len(commits), "commits": commits,
        "total_added": sum(f["additions"] for f in file_rows), "total_deleted": sum(f["deletions"] for f in file_rows),
        "files": file_rows[:60],
        "plain_summary": ((match or {}).get("name") or who) + f" در {len(commits)} کامیت اخیر {sum(f['additions'] for f in file_rows)} خط اضافه و {sum(f['deletions'] for f in file_rows)} خط حذف کرده و {len(file_rows)} فایل را تغییر داده است.",
    }


def _stash_rows(project: Path) -> list[dict[str, Any]]:
    res = _git(project, ["stash", "list", "--format=%gd%x00%ci%x00%s"], allow_fail=True)
    rows = []
    for line in res["stdout"].splitlines():
        parts = (line.split("\x00") + [""] * 3)[:3]
        if parts[0]:
            rows.append({"ref": parts[0], "date": parts[1], "message": parts[2]})
    return rows


def stash_list(project: str | Path) -> dict[str, Any]:
    project, err = _ensure_repo(project)
    if err:
        return err
    rows = _stash_rows(project)
    return {"ok": True, "count": len(rows), "stashes": rows}


def stash_action(project: str | Path, action: str, *, message: str = "", index: int = 0, confirm: bool = False) -> dict[str, Any]:
    project, err = _ensure_repo(project)
    if err:
        return err
    action = str(action or "").strip().lower()
    rows = _stash_rows(project)
    if action == "push":
        if not _porcelain(project):
            return {"ok": False, "error": "تغییر ذخیره‌نشده‌ای برای کنار گذاشتن وجود ندارد."}
        if not confirm:
            changes = _porcelain(project)
            return {"ok": False, "requires_confirmation": True, "preview": {"changes": changes, "count": len(changes)}, "simple": f"{len(changes)} تغییر ذخیره‌نشده موقتاً کنار گذاشته می‌شود و بعداً می‌توانی برش گردانی؛ فایل‌ها پاک نمی‌شوند.", "learning": "Stash — کنار گذاشتن موقت تغییرات"}
        msg = str(message or "").strip() or f"GFI stash {time.strftime('%Y-%m-%d %H:%M')}"
        res = _git(project, ["stash", "push", "--include-untracked", "-m", msg])
        if not res["ok"]:
            return {"ok": False, "error": _friendly_error(res.get("error", ""))}
        return {"ok": True, "stashed": True, "message": msg, "count": len(_stash_rows(project)), "simple": "تغییراتت موقتاً در Stash نگه داشته شد و پوشهٔ کاری تمیز شد.", "learning": "Stash"}
    if action in {"pop", "apply"}:
        if not rows:
            return {"ok": False, "error": "هیچ Stash ذخیره‌شده‌ای وجود ندارد."}
        if index < 0 or index >= len(rows):
            return {"ok": False, "error": "شمارهٔ Stash نامعتبر است."}
        ref = f"stash@{{{index}}}"
        if not confirm:
            return {"ok": False, "requires_confirmation": True, "preview": {"stash": rows[index]}, "simple": f"تغییرات ذخیره‌شده در {ref} برمی‌گردد. اگر با فایل‌های فعلی تداخل کند، Git متوقف می‌شود و چیزی را زورکی جایگزین نمی‌کند.", "learning": "Stash"}
        res = _git(project, ["stash", action, ref])
        if not res["ok"]:
            return {"ok": False, "error": _friendly_error(res.get("error", "")), "technical": res.get("error", "")}
        return {"ok": True, "restored": ref, "kept": action == "apply", "count": len(_stash_rows(project)), "simple": ("تغییرات از Stash برگشت و نسخهٔ Stash هم نگه داشته شد." if action == "apply" else "تغییرات از Stash برگشت و از لیست Stash حذف شد.")}
    return {"ok": False, "error": "عملیات Stash پشتیبانی نمی‌شود (push/pop/apply)."}


def commit_action(project: str | Path, message: str = "", *, confirm: bool = False) -> dict[str, Any]:
    project, err = _ensure_repo(project)
    if err:
        return err
    changes = _porcelain(project)
    if not changes:
        return {"ok": False, "error": _friendly_error("nothing to commit")}
    if not confirm:
        return {"ok": False, "requires_confirmation": True, "preview": {"changes": changes, "files": len(changes), "all_files": True, "stat": _git(project, ["diff", "--stat", "HEAD"], allow_fail=True)["stdout"].strip()}, "simple": f"همهٔ {len(changes)} فایل تغییرکرده (git add -A) با هم در یک Commit ثبت می‌شوند؛ یک نسخهٔ قابل برگشت ساخته می‌شود.", "learning": "Commit — ثبت همهٔ تغییرات در یک نسخه"}
    msg = str(message or "").strip() or f"chore: save work ({time.strftime('%Y-%m-%d %H:%M')})"
    ident = _identity(project)
    if not ident.get("configured"):
        return {"ok": False, "error": "هویت Git تنظیم نشده است؛ در تنظیمات مخزن نام و ایمیل خودت را وارد کن.", "identity": ident}
    _git(project, ["add", "-A"])
    res = _git(project, ["commit", "-m", msg], timeout=60)
    if not res["ok"]:
        return {"ok": False, "error": _friendly_error((res.get("error") or "") + " " + (res.get("stdout") or "")), "technical": res.get("error", "")}
    head = _commit_meta(project)
    return {"ok": True, "committed": head, "author": ident.get("effective"), "simple": f"نسخهٔ جدید با پیام «{msg}» ثبت شد ({head.get('sha', '')}). این کامیت هنوز روی GitHub نرفته؛ برای فرستادن از «فرستادن تغییرات» استفاده کن.", "learning": "Commit — ثبت یک نسخه از تغییرات"}


def sync_preview(project: str | Path) -> dict[str, Any]:
    project, err = _ensure_repo(project)
    if err:
        return err
    branch = _current_branch(project)
    upstream = _git(project, ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"], allow_fail=True)
    up_name = upstream["stdout"].strip() if upstream["ok"] else ""
    changes = _porcelain(project)
    ahead = behind = 0
    if up_name:
        ahead, behind = _ahead_behind(project, "HEAD", up_name)
    unpushed = []
    if up_name:
        log = _git(project, ["log", "--format=%h%x00%s", f"{up_name}..HEAD"], allow_fail=True)["stdout"]
    else:
        log = _git(project, ["log", "--format=%h%x00%s", "HEAD"], allow_fail=True)["stdout"]
    unpushed = [{"sha": p[0], "subject": p[1] if len(p) > 1 else ""} for p in (line.split("\x00") for line in log.splitlines()) if p and p[0]][:100]
    return {
        "ok": True, "branch": branch, "upstream": up_name, "has_upstream": bool(up_name), "dirty": bool(changes), "changes": changes[:30], "changes_count": len(changes),
        "ahead_upstream": ahead, "behind_upstream": behind, "unpushed_commits": unpushed, "unpushed_count": len(unpushed),
        "needs_stash_or_commit_before_pull": bool(changes) and behind > 0,
        "pull_safe_now": not changes and bool(up_name) and behind > 0 and ahead == 0,
        "simple": ("تغییرات ذخیره‌نشده داری و شاخهٔ آنلاین هم جلوتر است؛ قبل از دریافت، اول ثبت یا Stash کن." if changes and behind > 0 else (f"{behind} تغییر جدید آنلاین برای دریافت هست." if behind else ("شاخهٔ آنلاین جلوتر نیست." if up_name else "این شاخه هنوز به شاخهٔ آنلاین وصل نیست؛ با اولین Push وصل می‌شود."))) + (f" {ahead} کامیت محلی هم آمادهٔ فرستادن است." if ahead else ""),
        "note": "وضعیت آنلاین بر اساس آخرین Fetch است؛ برای دیدن تازه‌ترین تغییرات اول «بررسی تغییرات جدید» را اجرا کن.",
    }


def sync_action(project: str | Path, action: str, *, confirm: bool = False, remote: str = "origin") -> dict[str, Any]:
    project, err = _ensure_repo(project)
    if err:
        return err
    action = str(action or "").strip().lower()
    remote = str(remote or "origin").strip() or "origin"
    branch = _current_branch(project)
    if action == "fetch":
        if not _git(project, ["remote"], allow_fail=True)["stdout"].strip():
            return {"ok": False, "error": "هیچ مخزن آنلاین (Remote) تنظیم نشده است. اول Remote را در GitHub وصل کن."}
        res = _git(project, ["fetch", "--prune", remote], timeout=90)
        if not res["ok"]:
            return {"ok": False, "error": _friendly_error(res.get("error", "")), "technical": res.get("error", ""), "simple": "ارتباط با مخزن آنلاین برای بررسی تغییرات برقرار نشد؛ فایل‌های محلی تو هیچ تغییری نکردند."}
        preview = sync_preview(project)
        return {"ok": True, "fetched": True, "remote": remote, "preview": preview, "simple": "تغییرات آنلاین بررسی شد و هیچ فایلی از تو تغییر نکرد. " + preview["simple"], "learning": "Fetch — بررسی تغییرات جدید"}
    preview = sync_preview(project)
    if action == "pull":
        changes = _porcelain(project)
        if not preview["has_upstream"]:
            return {"ok": False, "error": "این شاخه هنوز همتای آنلاین ندارد؛ اول Push کن تا ساخته شود."}
        if changes:
            return {"ok": False, "blocked": True, "reason": "dirty_working_tree", "preview": preview, "simple": "برای اینکه کارهای ذخیره‌نشده‌ات از بین نرود، اول آن‌ها را Commit یا در Stash نگه دار، بعد دوباره دریافت کن. هیچ فایلی تغییر نکرد."}
        if not confirm:
            return {"ok": False, "requires_confirmation": True, "preview": preview, "simple": f"قرار است {preview['behind_upstream']} تغییر جدید از مخزن آنلاین دریافت شود. کارهای ذخیره‌نشده‌ای نداری؛ با تأیید تو فقط اگر بتواند بدون ادغام و تمیز جلو برود اعمال می‌شود.", "learning": "Pull — دریافت و اعمال تغییرات جدید"}
        if preview["ahead_upstream"] > 0:
            return {"ok": False, "blocked": True, "reason": "diverged_history", "preview": preview, "simple": f"شاخهٔ تو {preview['ahead_upstream']} کامیت محلی دارد و شاخهٔ آنلاین هم جلوتر است؛ دریافت مستقیم امن نیست. از بخش «مقایسه و ادغام» استفاده کن تا چیزی از دست نرود."}
        res = _git(project, ["pull", "--ff-only", remote, branch], timeout=120)
        if not res["ok"]:
            return {"ok": False, "error": _friendly_error((res.get("error") or "") + " " + (res.get("stdout") or "")), "technical": res.get("error", ""), "preview": preview, "simple": "دریافت انجام نشد؛ تغییرات محلی تو دست‌نخورده ماندند."}
        new_preview = sync_preview(project)
        return {"ok": True, "pulled": True, "preview": new_preview, "output": _short(res.get("stdout", ""), 400), "simple": "آخرین تغییرات دریافت و وارد پروژه شد.", "learning": "Pull — دریافت و اعمال تغییرات جدید"}
    if action == "push":
        if not _git(project, ["remote"], allow_fail=True)["stdout"].strip():
            return {"ok": False, "error": "هیچ مخزن آنلاین (Remote) تنظیم نشده است."}
        if not confirm:
            return {"ok": False, "requires_confirmation": True, "preview": preview, "simple": (f"{preview['unpushed_count']} کامیت آمادهٔ فرستادن است" + (" و شاخه هنوز همتای آنلاین ندارد (اولین Push آن را می‌سازد)." if not preview["has_upstream"] else ".") + " با تأیید تو تغییرات به مخزن آنلاین فرستاده می‌شود؛ هیچ‌وقت Force Push نمی‌کنیم."), "learning": "Push — فرستادن تغییرات به GitHub", "warning": ("داری روی شاخهٔ اصلی push می‌کنی؛ بهتر است تغییراتت در یک شاخهٔ جدا باشد." if branch in {"main", "master"} else "")}
        args = ["push", "-u", remote, "HEAD"] if not preview["has_upstream"] else ["push", remote, "HEAD"]
        res = _git(project, args, timeout=120)
        if not res["ok"]:
            return {"ok": False, "error": _friendly_error((res.get("error") or "") + " " + (res.get("stdout") or "")), "technical": res.get("error", ""), "simple": "فرستادن انجام نشد. اگر مخزن آنلاین جلوتر است، اول دریافت و مقایسه کن؛ ما هیچ‌وقت Force Push نمی‌کنیم."}
        return {"ok": True, "pushed": True, "preview": sync_preview(project), "output": _short((res.get("stdout", "") + " " + (res.get("stderr", ""))).strip(), 400), "simple": "تغییراتت با موفقیت به GitHub فرستاده شد.", "learning": "Push — فرستادن تغییرات به GitHub"}
    return {"ok": False, "error": "عملیات همگام‌سازی پشتیبانی نمی‌شود (fetch/pull/push)."}


def recovery_action(project: str | Path, action: str, *, ref: str = "", path: str = "", confirm: bool = False, message: str = "", keep_backup: bool = True) -> dict[str, Any]:
    project, err = _ensure_repo(project)
    if err:
        return err
    action = str(action or "").strip().lower()
    if action == "revert":
        ref = str(ref or "").strip()
        if not ref:
            return {"ok": False, "error": "کامیت موردنظر برای برگرداندن را مشخص کن."}
        full = _git(project, ["rev-parse", "--verify", f"{ref}^{{commit}}"], allow_fail=True)
        if not full["ok"]:
            return {"ok": False, "error": f"کامیت «{ref}» پیدا نشد."}
        meta = _commit_meta(project, ref)
        stat = _git(project, ["show", "--stat", "--format=", ref], allow_fail=True)["stdout"].strip()
        if not confirm:
            return {"ok": False, "requires_confirmation": True, "preview": {"commit": meta, "stat": stat, "creates_new_commit": True, "rewrites_history": False}, "simple": f"اثر کامیت «{meta.get('sha', ref)} — {meta.get('subject', '')}» خنثی می‌شود و یک کامیت جدید ساخته می‌شود. تاریخچه پاک نمی‌شود و بقیهٔ کامیت‌ها دست‌نخورده می‌مانند.", "learning": "Revert — برگرداندن یک تغییر", "command": f"git revert {meta.get('sha', ref)}"}
        res = _git(project, ["revert", "--no-edit", ref], timeout=60)
        if not res["ok"]:
            confl = [ln.strip() for ln in _git(project, ["diff", "--name-only", "--diff-filter=U"], allow_fail=True)["stdout"].splitlines() if ln.strip()]
            _git(project, ["revert", "--abort"], allow_fail=True)
            return {"ok": False, "error": _friendly_error((res.get("error") or "") + "\n" + (res.get("stdout") or "")), "conflicts": confl, "simple": "برگرداندن به دلیل تداخل با تغییرات بعدی متوقف و لغو شد؛ پروژه به حالت قبل برگشت."}
        return {"ok": True, "reverted": meta.get("sha", ref), "head": _commit_meta(project), "simple": f"اثر کامیت «{meta.get('sha', ref)}» با یک کامیت جدید خنثی شد؛ تاریخچه سالم است.", "learning": "Revert — برگرداندن یک تغییر"}
    if action == "reset":
        ref = str(ref or "").strip()
        if not ref:
            return {"ok": False, "error": "نقطهٔ مقصد (کامیت) را مشخص کن."}
        resolved = _git(project, ["rev-parse", "--verify", f"{ref}^{{commit}}"], allow_fail=True)
        if not resolved["ok"]:
            return {"ok": False, "error": f"کامیت «{ref}» پیدا نشد."}
        target_full = resolved["stdout"].strip()
        current_full = _git(project, ["rev-parse", "HEAD"], allow_fail=True)["stdout"].strip()
        current_short = _git(project, ["rev-parse", "--short", "HEAD"], allow_fail=True)["stdout"].strip()
        changes = _porcelain(project)
        if target_full == current_full and not changes:
            return {"ok": True, "restored": False, "message": "همین حالا روی همین نقطه هستی و تغییر ذخیره‌نشده‌ای نداری."}
        count_txt = _git(project, ["rev-list", "--count", f"{target_full}..HEAD"], allow_fail=True)["stdout"].strip()
        preview = {"target": target_full[:12], "current_head": current_short, "branch": _current_branch(project), "commits_discarded_from_branch": int(count_txt) if count_txt.isdigit() else 0, "dirty_files": len(changes), "untracked_files": sum(1 for c in changes if c["code"] == "??"), "diff_stat": _git(project, ["diff", "--stat", target_full, "--"], allow_fail=True)["stdout"].strip()[:2000]}
        if not confirm:
            result = {"ok": False, "requires_confirmation": True, "error": "بازگردانی نیازمند تأیید صریح است.", "preview": preview}
            result["simple"] = "این عملیات تغییرات بعد از این نقطه را از شاخه برمی‌دارد؛ اول پیش‌نمایش را ببین و با تأیید صریح انجام بده. از کارهای ذخیره‌نشده‌ات هم نسخهٔ پشتیبان (Stash) گرفته می‌شود."
            result["learning"] = "Reset — بازگرداندن وضعیت پروژه (با پیش‌نمایش و پشتیبان)"
            return result
        backup_sha = ""
        if keep_backup and changes:
            stash = _git(project, ["stash", "push", "--include-untracked", "-m", f"neuroforge-safety-backup-{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}"], timeout=60, allow_fail=True)
            if not stash["ok"]:
                return {"ok": False, "error": "ساخت نسخهٔ پشتیبان ممکن نشد؛ برای امنیت، Reset انجام نشد: " + _friendly_error(stash.get("error", "")), "preview": preview}
            backup_sha = _git(project, ["rev-parse", "stash@{0}"], allow_fail=True)["stdout"].strip()
        r = _git(project, ["reset", "--hard", target_full], timeout=60)
        if not r["ok"]:
            return {"ok": False, "error": _friendly_error(r.get("error", "")), "backup_stash": backup_sha, "preview": preview}
        new_head = _git(project, ["rev-parse", "--short", "HEAD"], allow_fail=True)["stdout"].strip()
        result = {"ok": True, "restored": True, "restored_to": new_head, "target_full": target_full, "backup_stash": backup_sha, "safety_backup": bool(backup_sha), "preview": preview, "pushed": False, "note": "بازگردانی فقط محلی و با تأیید صریح انجام شد؛ تاریخچهٔ remote دست‌نخورده است."}
        result["simple"] = f"پروژه به {new_head} برگشت." + (" کارهای ذخیره‌نشده‌ات در Stash پشتیبان هستند." if backup_sha else "")
        result["learning"] = "Reset — بازگرداندن وضعیت پروژه"
        return result
    if action == "restore_file":
        try:
            rel = _safe_rel(project, path)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        tracked = _git(project, ["ls-files", "--error-unmatch", "--", rel], allow_fail=True)["ok"]
        if not tracked:
            return {"ok": False, "error": "این فایل هنوز در Git ثبت نشده؛ پس نسخهٔ قبلی برای برگرداندن ندارد. می‌توانی دستی پاکش کنی.", "technical": f"git clean -- {rel}"}
        diff = _git(project, ["diff", "--", rel], allow_fail=True)["stdout"]
        if not diff.strip():
            return {"ok": False, "error": "این فایل تغییری نسبت به آخرین نسخهٔ ثبت‌شده ندارد."}
        if not confirm:
            return {"ok": False, "requires_confirmation": True, "preview": {"file": rel, "diff": diff[:8000]}, "simple": f"تغییرات ذخیره‌نشدهٔ فایل «{rel}» کنار گذاشته و آخرین نسخهٔ ثبت‌شده برمی‌گردد. اول diff را ببین؛ پیش از اعمال هم یک نسخهٔ پشتیبان از تغییرات می‌گیریم.", "learning": "Discard changes — دور نریختن کار: با تأیید و پشتیبان"}
        backup = ""
        if keep_backup:
            stash = _git(project, ["stash", "push", "--include-untracked", "-m", f"GFI backup before restoring {rel}", "--", rel], allow_fail=True)
            backup = _git(project, ["rev-parse", "stash@{0}"], allow_fail=True)["stdout"].strip() if stash["ok"] else ""
        res = _git(project, ["checkout", "--", rel])
        if not res["ok"]:
            return {"ok": False, "error": _friendly_error(res.get("error", ""))}
        return {"ok": True, "restored_file": rel, "backup_stash": backup, "simple": f"فایل «{rel}» به آخرین نسخهٔ ثبت‌شده برگشت." + (f" تغییرات قبلی‌اش در Stash ({backup}) نگه داشته شد." if backup else ""), "learning": "Reset/Restore — بازگرداندن فایل"}
    return {"ok": False, "error": "عملیات بازیابی پشتیبانی نمی‌شود (revert/reset/restore_file)."}


def diff_file(project: str | Path, path: str, *, base: str = "", head: str = "") -> dict[str, Any]:
    project, err = _ensure_repo(project)
    if err:
        return err
    try:
        rel = _safe_rel(project, path)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    if base or head:
        args = ["diff", f"{base or _base_branch(project)}...{head or _current_branch(project)}", "--", rel]
    else:
        args = ["diff", "HEAD", "--", rel]
    text = _git(project, args, allow_fail=True)["stdout"]
    return {"ok": True, "path": rel, "diff": text[:80000], "truncated": len(text) > 80000, "has_changes": bool(text.strip())}


def file_diff_preview(project: Path, base: str, head: str, path: str) -> dict[str, Any]:
    rel = _safe_rel(project, path)
    res = _git(project, ["diff", f"{base}...{head}", "--", rel], allow_fail=True)
    return {"path": rel, "diff": res["stdout"][:60000]}


# ---------------------------------------------------------------------------------------------
# GitHub REST API (official) — read-only PR/contributor intelligence
# ---------------------------------------------------------------------------------------------
def normalize_github_url(raw: str) -> str:
    text = str(raw or "").strip().strip('"\'<>')
    if not text:
        return ""
    if text.startswith("git@") and "github.com" in text.lower():
        return text
    m = re.match(r"^(?:https?://)?(?:www\.)?github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$", text, re.I)
    if m:
        return f"https://github.com/{m.group(1)}/{m.group(2)}.git"
    return ""


def set_remote(project: str | Path, url: str = "", *, name: str = "origin", remove: bool = False) -> dict[str, Any]:
    project, err = _ensure_repo(project)
    if err:
        return err
    name = str(name or "origin").strip() or "origin"
    if remove:
        existed = _git(project, ["remote", "get-url", name], allow_fail=True)["ok"]
        if existed:
            _git(project, ["remote", "remove", name], allow_fail=True)
        return {"ok": True, "removed": existed, "remote": _origin(project), "simple": (f"ریموت «{name}» حذف شد. فایل‌ها و کامیت‌های محلی دست‌نخورده ماندند." if existed else "ریموت فعلی وجود نداشت.")}
    raw = str(url or "").strip()
    if not raw:
        return {"ok": False, "error": "لینک مخزن گیت‌هاب را وارد کن؛ مثلاً https://github.com/username/repo"}
    normalized = normalize_github_url(raw)
    if not normalized:
        return {"ok": False, "error": "لینک گیت‌هاب معتبر نیست. نمونهٔ درست: https://github.com/username/repo یا git@github.com:username/repo.git"}
    existing = _git(project, ["remote", "get-url", name], allow_fail=True)
    action = "set-url" if existing["ok"] else "add"
    res = _git(project, ["remote", action, name, normalized], allow_fail=True)
    if not res["ok"]:
        return {"ok": False, "error": _friendly_error((res.get("error") or "") + " " + (res.get("stdout") or "")), "technical": res.get("error")}
    return {
        "ok": True, "remote": normalized, "name": name, "changed": action == "set-url",
        "simple": f"ریموت «{name}» روی {normalized} تنظیم شد. حالا با دکمهٔ Push می‌توانی کامیت‌های محلی را به این مخزن بفرستی (بدون Force Push و بدون بازنویسی تاریخچه).",
        "next": "push", "learning": "Remote — نشانی مخزن آنلاین", "technical_details": {"command": f"git remote {action} {name} {normalized}"},
    }


def github_create_repo(project: str | Path, name: str, *, token: str = "", private: bool = False, description: str = "", http_post: Callable[..., tuple[int, Any]] | None = None) -> dict[str, Any]:
    """Create a GitHub repository with the user's token and point origin at it. Never pushes automatically."""
    project, err = _ensure_repo(project)
    if err:
        return err
    repo_name = str(name or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", repo_name):
        return {"ok": False, "error": "نام مخزن نامعتبر است؛ فقط حروف انگلیسی، عدد، نقطه، - و _ (بدون فاصله)."}
    if not token:
        return {"ok": False, "needs_token": True, "error": "برای ساخت مخزن گیت‌هاب به توکن GitHub نیاز است. توکن را در Env Vault با کلید GITHUB_TOKEN (دسترسی repo) ذخیره کن و دوباره امتحان کن.", "suggested_name": repo_name}
    payload = {"name": repo_name, "private": bool(private), "description": str(description or "")[:300], "auto_init": False}
    poster = http_post or _default_http_post
    try:
        status, data = poster("https://api.github.com/user/repos", token, payload)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"ارتباط با GitHub برقرار نشد: {type(exc).__name__}: {str(exc)[:160]}"}
    if status not in {200, 201} or not isinstance(data, dict):
        message = ""
        if isinstance(data, dict):
            message = str(data.get("message") or "")
            errs = data.get("errors")
            if isinstance(errs, list) and errs:
                message += " — " + "; ".join(str(item.get("message") or item) for item in errs if isinstance(item, dict))[:200]
        if status == 401:
            return {"ok": False, "error": "توکن گیت‌هاب نامعتبر یا منقضی است؛ آن را در Env Vault به‌روز کن."}
        if status == 422:
            return {"ok": False, "error": f"ساخت مخزن «{repo_name}» ممکن نشد (احتمالاً از قبل وجود دارد یا نام معتبر نیست): {message or 'Unprocessable'}", "remote": normalize_github_url(str((data or {}).get("html_url") or "")) if isinstance(data, dict) else ""}
        return {"ok": False, "error": f"GitHub خطا داد (HTTP {status}): {message or 'unknown error'}"}
    full_name = str(data.get("full_name") or f"{(data.get('owner') or {}).get('login') or ''}/{repo_name}")
    clone_url = str(data.get("clone_url") or "")
    html_url = str(data.get("html_url") or "")
    remote_url = clone_url or normalize_github_url(html_url)
    remote_res = set_remote(project, remote_url) if remote_url else {"ok": False, "error": "آدرس مخزن ساخته‌شده دریافت نشد."}
    ok_remote = bool(remote_res.get("ok"))
    return {
        "ok": True, "created": True, "repo": {"full_name": full_name, "html_url": html_url, "clone_url": clone_url, "private": bool(data.get("private"))},
        "remote": remote_res.get("remote") if ok_remote else "", "remote_set": ok_remote,
        "simple": f"مخزن «{full_name}» در گیت‌هاب ساخته شد" + (f" و Remote روی {remote_res.get('remote')} تنظیم شد. حالا با دکمهٔ Push کامیت‌ها را بفرست." if ok_remote else f"، اما تنظیم Remote انجام نشد: {remote_res.get('error')}"),
        "next": "push", "learning": "Repository — مخزن پروژه در گیت‌هاب",
        "technical_details": {"api": "POST https://api.github.com/user/repos", "remote": remote_res.get("technical_details") or {}},
    }


def _default_http_post(url: str, token: str, payload: dict[str, Any]) -> tuple[int, Any]:
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=body, method="POST", headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "Content-Type": "application/json", "User-Agent": "NeuroForge-Studio-Beta", "X-GitHub-Api-Version": "2022-11-28"})
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            raw = response.read().decode("utf-8", "replace")
            return response.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace") if hasattr(exc, "read") else ""
        try:
            data = json.loads(raw) if raw else {}
        except Exception:
            data = {"message": raw[:200]}
        return exc.code, data


def _default_http_get(url: str, token: str) -> tuple[int, Any]:
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "NeuroForge-Studio-GFI", **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return int(resp.status), json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read().decode("utf-8", "replace"))
        except Exception:
            body = {}
        return int(exc.code), {"message": str(body.get("message") or f"HTTP {exc.code}")[:200]}
    except Exception as exc:  # noqa: BLE001
        return 0, {"message": f"{type(exc).__name__}: {_short(str(exc), 160)}"}


def _github_context(project: Path, token: str) -> tuple[dict[str, str] | None, dict[str, Any] | None, bool]:
    gh = parse_github_remote(_origin(project))
    if not gh:
        return None, {"ok": False, "github_connected": False, "error": "این مخزن Remote مربوط به GitHub ندارد.", "simple": "برای دیدن Pull Requestها، مخزن باید روی GitHub باشد."}, False
    if not token:
        return gh, None, False
    return gh, None, True


def github_pulls(project: str | Path, *, token: str = "", state: str = "open", limit: int = 20, http_get: Callable[[str, str], tuple[int, Any]] | None = None) -> dict[str, Any]:
    project, err = _ensure_repo(project)
    if err:
        return err
    gh, problem, has_token = _github_context(project, token)
    if problem:
        return problem
    assert gh is not None
    if not has_token:
        return {"ok": False, "requires_token": True, "github_connected": False, "repo": gh, "simple": "برای دیدن Pull Requestها یک توکن GitHub لازم است. توکن را در Env Vault با نام GITHUB_TOKEN ذخیره کن (یا اتصال GitHub را فعال کن)؛ هیچ توکنی در نمایش/لاگ نشان داده نمی‌شود.", "local_commits_hint": "تا آن موقع می‌توانی تاریخچه و مشارکت‌کنندگان محلی را همین‌جا ببینی."}
    getter = http_get or _default_http_get
    q = urllib.parse.urlencode({"state": state if state in {"open", "closed", "all"} else "open", "per_page": max(1, min(limit, 50))})
    code, data = getter(f"https://api.github.com/repos/{gh['owner']}/{gh['repo']}/pulls?{q}", token)
    if code != 200 or not isinstance(data, list):
        msg = str((data or {}).get("message") if isinstance(data, dict) else "GitHub API error")[:200]
        return {"ok": False, "github_connected": False, "error": f"GitHub: {msg}", "simple": "دریافت Pull Requestها از GitHub ممکن نشد؛ توکن/دسترسی یا اتصال اینترنت را بررسی کن.", "http_status": code}
    prs = []
    for pr in data:
        prs.append({"number": pr.get("number"), "title": pr.get("title"), "state": pr.get("state"), "draft": bool(pr.get("draft")), "author": (pr.get("user") or {}).get("login"), "avatar": (pr.get("user") or {}).get("avatar_url"), "created_at": pr.get("created_at"), "updated_at": pr.get("updated_at"), "comments": pr.get("comments"), "commits": pr.get("commits"), "additions": pr.get("additions"), "deletions": pr.get("deletions"), "changed_files": pr.get("changed_files"), "head": {"ref": (pr.get("head") or {}).get("ref"), "sha": (pr.get("head") or {}).get("sha")}, "base": {"ref": (pr.get("base") or {}).get("ref")}, "mergeable": pr.get("mergeable"), "mergeable_state": pr.get("mergeable_state"), "html_url": pr.get("html_url")})
    return {"ok": True, "github_connected": True, "repo": gh, "count": len(prs), "pulls": prs, "note": "داده‌ها مستقیم از GitHub REST API خوانده شده‌اند؛ عملیات Merge همچنان محلی و با پیش‌نمایش/تأیید انجام می‌شود."}


def github_pull_detail(project: str | Path, number: int, *, token: str = "", http_get: Callable[[str, str], tuple[int, Any]] | None = None) -> dict[str, Any]:
    project, err = _ensure_repo(project)
    if err:
        return err
    gh, problem, has_token = _github_context(project, token)
    if problem:
        return problem
    assert gh is not None
    if not has_token:
        return {"ok": False, "requires_token": True, "github_connected": False, "repo": gh, "simple": "برای دیدن جزئیات Pull Request توکن GitHub لازم است."}
    getter = http_get or _default_http_get
    base_url = f"https://api.github.com/repos/{gh['owner']}/{gh['repo']}/pulls/{int(number)}"
    code, pr = getter(base_url, token)
    if code != 200 or not isinstance(pr, dict):
        return {"ok": False, "github_connected": False, "error": f"GitHub: {str((pr or {}).get('message') if isinstance(pr, dict) else 'error')[:180]}", "http_status": code, "simple": "این Pull Request پیدا نشد یا دسترسی نداریم."}
    _, files = getter(base_url + "/files?per_page=100", token)
    _, commits = getter(base_url + "/commits?per_page=50", token)
    _, reviews = getter(base_url + "/reviews?per_page=50", token)
    file_list = [{"path": f.get("filename"), "status": f.get("status"), "additions": f.get("additions"), "deletions": f.get("changes"), "patch": (f.get("patch") or "")[:4000]} for f in (files if isinstance(files, list) else [])]
    commit_list = [{"sha": (c.get("sha") or "")[:7], "message": str(((c.get("commit") or {}).get("message")) or "").splitlines()[0][:120], "author": ((c.get("commit") or {}).get("author") or {}).get("name", "")} for c in (commits if isinstance(commits, list) else [])]
    review_list = [{"reviewer": ((r.get("user") or {}).get("login")), "state": r.get("state"), "submitted_at": r.get("submitted_at")} for r in (reviews if isinstance(reviews, list) else [])]
    return {"ok": True, "github_connected": True, "pull": {"number": pr.get("number"), "title": pr.get("title"), "state": pr.get("state"), "draft": pr.get("draft"), "author": (pr.get("user") or {}).get("login"), "body": (pr.get("body") or "")[:3000], "head": (pr.get("head") or {}).get("ref"), "base": (pr.get("base") or {}).get("ref"), "mergeable": pr.get("mergeable"), "mergeable_state": pr.get("mergeable_state"), "additions": pr.get("additions"), "deletions": pr.get("deletions"), "changed_files": pr.get("changed_files"), "html_url": pr.get("html_url")}, "files": file_list, "commits": commit_list, "reviews": review_list}


# ---------------------------------------------------------------------------------------------
# AI Git Assistant — deterministic natural-language intents -> safe plans (Persian + English)
# ---------------------------------------------------------------------------------------------
def assistant(project: str | Path, text: str, *, branch: str = "main", github_token: str = "") -> dict[str, Any]:
    project, err = _ensure_repo(project)
    if err:
        return {**err, "intent": "not_a_repo", "assistant": True}
    raw = str(text or "").strip()
    low = raw.lower()
    if not raw:
        return {"ok": False, "error": "جمله‌ات را بنویس؛ مثلاً «آخرین تغییرات بقیه رو بگیر ولی کدهای من نمونن.»"}
    current = _current_branch(project)
    base = _base_branch(project)
    changes = _porcelain(project)
    people = contributors_summary(project, limit=20)["contributors"]
    # 0a) Connect / set GitHub remote (explicit URL in the request)
    url_match = re.search(r"((?:https?://|git@)[^\s\"'<>]*github\.com[:/][^\s\"'<>]+)", raw, re.I)
    if url_match is None:
        url_match = re.search(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", raw, re.I)
    if url_match:
        raw_url = url_match.group(1) if url_match.lastindex else url_match.group(0)
        norm = normalize_github_url(raw_url if "github.com" in raw_url.lower() else "github.com/" + raw_url)
        if norm:
            steps = [
                {"step": 1, "kind": "set_remote", "endpoint": "/api/projects/{id}/gitflow/remote", "payload": {"url": norm, "confirm": True}, "risk": "low", "requires_confirm": False, "note": f"ریموت origin روی {norm} تنظیم می‌شود؛ فایل‌ها دست‌نخورده می‌مانند."},
                {"step": 2, "kind": "push", "endpoint": "/api/projects/{id}/gitflow/sync", "payload": {"action": "push", "confirm": True}, "risk": "medium", "requires_confirm": True, "note": "بعد از تنظیم ریموت، ارسال کامیت‌ها به همین مخزن (بدون Force Push)."},
            ]
            return {"ok": True, "intent": "connect_github_plan", "executed": False, "simple_answer": f"مخزن گیت‌هاب شناسایی شد: {norm}. با اجرای مرحلهٔ اول Remote پروژه روی همین آدرس تنظیم می‌شود؛ بعد می‌توانی Push کنی." + (f" {len(changes)} فایل تغییر ذخیره‌نشده داری؛ اول Commit کن." if changes else ""), "plan": steps, "result": {"remote_url": norm, "current_remote": _origin(project), "changes": len(changes)}, "technical_details": {"command": f"git remote add origin {norm} (or set-url if it exists)"}, "learning_terms": ["Remote", "Push"]}
    # 0b) Ask to create a new GitHub repository (optionally then commit & push)
    create_repo_intent = bool(re.search(r"(?i)(?:مخزن|ریپو|رپو|repository|repo)", raw)) and bool(re.search(r"(?i)(بساز|ایجاد|درست|create|new|بسازم)", raw)) and not re.search(r"(?i)(شاخه|branch)", raw)
    if create_repo_intent:
        name_m = re.search(r"(?i)(?:به\s*نام|با\s*نام|بنام|named|called|name\s*[:=]?)\s*[\"'`]?([A-Za-z0-9._-]{2,80})", raw)
        repo_name = (name_m.group(1) if name_m else re.sub(r"[^A-Za-z0-9._-]+", "-", project.name).strip("-").lower() or "my-project")[:80]
        private = bool(re.search(r"(?i)(private|خصوصی|پرایوت)", raw))
        steps: list[dict[str, Any]] = []
        if changes:
            steps.append({"step": 1, "kind": "commit_all", "endpoint": "/api/projects/{id}/gitflow/commit", "payload": {"message": f"chore: initial commit for {repo_name}", "confirm": True}, "risk": "low", "requires_confirm": True, "note": f"همهٔ {len(changes)} فایل تغییرکرده قبل از ارسال در یک Commit ثبت می‌شوند."})
        steps.append({"step": len(steps) + 1, "kind": "create_github_repo", "endpoint": "/api/projects/{id}/gitflow/github/create", "payload": {"name": repo_name, "private": private, "confirm": True}, "risk": "medium", "requires_confirm": True, "note": f"یک مخزن {'خصوصی' if private else 'عمومی'} به نام {repo_name} در حساب GitHub ساخته و Remote تنظیم می‌شود."})
        steps.append({"step": len(steps) + 1, "kind": "push", "endpoint": "/api/projects/{id}/gitflow/sync", "payload": {"action": "push", "confirm": True}, "risk": "medium", "requires_confirm": True, "note": "ارسال کامیت‌ها به مخزن تازه‌ساخته‌شده (بدون Force Push)."})
        tok_note = "" if github_token else " توجه: برای ساخت مخزن، توکن GitHub را در Env Vault (کلید GITHUB_TOKEN) ذخیره کن."
        return {"ok": True, "intent": "create_github_repo_plan", "executed": False, "simple_answer": f"مخزن جدید «{repo_name}» ({'خصوصی' if private else 'عمومی'}) در گیت‌هاب ساخته می‌شود، Remote تنظیم می‌شود و در صورت تأیید کامیت‌ها Push می‌شوند.{tok_note}", "plan": steps, "result": {"name": repo_name, "private": private, "has_token": bool(github_token), "changes": len(changes)}, "technical_details": {"api": "POST https://api.github.com/user/repos"}, "learning_terms": ["Repository", "Remote", "Push"]}
    # 0c) Connect to GitHub without a URL (explain what is needed)
    connect_intent = bool(re.search(r"(?i)(وصل|لینک|اتصال|connect|link)", raw)) and bool(re.search(r"(?i)(github|گیت\s*هاب|گیت‌هاب)", raw))
    if connect_intent:
        current_remote = _origin(project)
        if current_remote:
            return {"ok": True, "intent": "remote_status", "executed": True, "simple_answer": f"این پروژه الان به این مخزن وصل است: {current_remote}. اگر می‌خواهی آدرسش عوض شود، لینک جدید را بنویس: «به https://github.com/username/new-repo وصل کن».", "plan": [], "result": {"remote_url": current_remote}, "technical_details": {"command": "git remote -v"}, "learning_terms": ["Remote"]}
        return {"ok": True, "intent": "connect_github_help", "executed": True, "simple_answer": "برای وصل کردن پروژه به گیت‌هاب، لینک مخزن را بفرست؛ مثلاً: «به https://github.com/username/repo وصل کن». اگر مخزن نداری بگو: «یک مخزن جدید به نام my-app بساز» تا خودم بسازم و وصل کنم. در کادر «اتصال به GitHub» همین صفحه هم می‌توانی لینک را مستقیم وارد کنی.", "plan": [], "result": {"remote_url": "", "has_token": bool(github_token)}, "technical_details": {"command": "git remote add origin <repo-url>"}, "learning_terms": ["Remote", "Repository"]}
    # 0d) Commit ALL dirty files in one step
    commit_all_intent = bool(re.search(r"(?i)(?:کامیت|commit|ثبت|ذخیره)\s*(?:همه|کل|تمام|all)|(?:همه|کل|تمام|all)\s*(?:فایل|فایل‌ها|تغییرات|تغییرها)\s*(?:رو|را)?\s*(?:کامیت|commit|ثبت)|^\s*(?:همه\s*)?(?:رو\s*|را\s*)?(?:کامیت|commit)\s*کن\s*[.!]?\s*$", raw))
    if commit_all_intent:
        if not changes:
            return {"ok": True, "intent": "commit_all_no_changes", "executed": True, "simple_answer": "الان هیچ تغییر ذخیره‌نشده‌ای برای Commit وجود ندارد.", "plan": [], "result": {"changes": []}, "technical_details": {}, "learning_terms": ["Commit"]}
        msg_m = re.search(r"(?i)(?:با\s*پیام|پیام|message)\s*[:：]?\s*[\"'`]?(.+?)[\"'`]?\s*$", raw)
        msg = (msg_m.group(1).strip() if msg_m and len(msg_m.group(1).strip()) >= 2 else f"chore: save all changes ({time.strftime('%Y-%m-%d %H:%M')})")[:200]
        return {"ok": True, "intent": "commit_all_plan", "executed": False, "simple_answer": f"{len(changes)} فایل تغییر کرده است. با تأیید تو همهٔ آن‌ها با پیام «{msg}» در یک Commit ثبت می‌شوند.", "plan": [{"step": 1, "kind": "commit_all", "endpoint": "/api/projects/{id}/gitflow/commit", "payload": {"message": msg, "confirm": True}, "risk": "low", "requires_confirm": True, "note": "همهٔ فایل‌های تغییرکرده (git add -A) در یک کامیت ثبت می‌شوند."}], "result": {"files": len(changes), "message": msg}, "technical_details": {"command": f'git add -A && git commit -m "{msg}"'}, "learning_terms": ["Commit"]}
    feats = [c["label"] for c in changes if c["path"].replace("\\", "/").startswith("backend\\")]
    # phrases from commit messages are ignored by assistant
    _ = feats if False else None
    # 1) contributor intent
    contrib_match = next((p for p in people if p["name"].lower() in low or p["email"].lower() in low or p["email"].split("@")[0].lower() in low), None)
    if contrib_match or re.search(r"(?i)(contributor|مشارکت|همکار|چه کسی|کی .*تغییر|تغییرات .* (داده|کرده)|کدهای .* (ببین|بررسی)|by )", raw):
        if contrib_match:
            detail = contributor_detail(project, contrib_match["email"], limit=12)
            return {"ok": True, "intent": "contributor_detail", "executed": True, "simple_answer": detail.get("plain_summary", "") + " در بخش «مشارکت‌کنندگان» می‌توانی فایل‌ها و تغییرات هر نفر را جدا ببینی.", "plan": [], "result": detail, "technical_details": {"action": "contributor_detail", "who": contrib_match["email"]}, "learning_terms": ["Commit", "Diff"]}
        summary = contributors_summary(project, limit=10)
        return {"ok": True, "intent": "contributors_list", "executed": True, "simple_answer": f"{summary['count']} مشارکت‌کننده در این پروژه هست. " + "، ".join(f"{p['name']} ({p['commits']} کامیت)" for p in summary["contributors"][:4]) + ". اسم هر کدام را بنویسی، تغییراتش را جدا نشان می‌دهم.", "plan": [], "result": summary, "technical_details": {"action": "git shortlog -sne --all"}, "learning_terms": ["Commit"]}
    # 2) explain why merge/update fails
    if re.search(r"(?i)(چرا|why).*(merge|ادغام|pull|push|update|merge نمی|نمی ?تونم)", low):
        blockers: list[str] = []
        if changes:
            blockers.append(f"{len(changes)} فایل تغییر ذخیره‌نشده داری (اول Commit یا Stash).")
        cmp_preview = compare(project, base, current) if current != base else {"ok": True, "merge_preview": {"clean": True, "conflicts": []}}
        conflicts = (cmp_preview.get("merge_preview") or {}).get("conflicts") or []
        if conflicts:
            blockers.append("در این فایل‌ها تداخل هست: " + "، ".join(conflicts[:5]))
        if not sync_preview(project)["has_upstream"]:
            blockers.append("شاخهٔ فعلی همتای آنلاین (Upstream) ندارد.")
        if not blockers:
            blockers.append("مانع مشخصی در وضعیت فعلی دیده نمی‌شود؛ اگر خطای مشخصی گرفتی همان را برایم بنویس.")
        return {"ok": True, "intent": "diagnose_blocker", "executed": True, "simple_answer": "علت‌های احتمالی: " + " ".join(blockers), "plan": [], "result": {"blockers": blockers, "dirty_files": [c["path"] for c in changes[:10]], "conflicts": conflicts, "upstream": sync_preview(project)["upstream"]}, "technical_details": {"compare_base": base, "compare_head": current}, "learning_terms": ["Conflict", "Merge"]}
    # 3) revert / reset / rollback / time machine
    if re.search(r"(?i)(برگردون|برگردان|بازگرد|revert|reset|rollback|undo|دیروز|زمان ?ماشین|کامیت قبل|previous commit|time machine)", raw):
        since_days = 2 if ("دیروز" in raw or "yesterday" in low) else 7
        since_iso = (datetime.now(UTC) - timedelta(days=since_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        recent = _git(project, ["log", f"--since={since_iso}", "--format=%h%x00%an%x00%cI%x00%s"], allow_fail=True)["stdout"]
        commits = [{"sha": p[0], "author": p[1], "date": p[2], "subject": p[3]} for p in (ln.split("\x00") for ln in recent.splitlines()) if len(p) >= 4 and p[0]]
        wants_reset = bool(re.search(r"(?i)(reset|ریست|کامل برگردون|to yesterday|hard)", raw))
        return {"ok": True, "intent": "recovery_plan", "executed": False, "simple_answer": ("برای برگشت امن، «برگرداندن تغییر (Revert)» بهتر است چون تاریخچه را پاک نمی‌کند و یک کامیت معکوس می‌سازد. " if not wants_reset else "«بازگرداندن وضعیت (Reset)» تغییرات بعد از آن نقطه را کنار می‌گذارد؛ برای همین اول پیش‌نمایش و پشتیبان می‌گیریم و باید صریح تأیید کنی. ") + (f"{len(commits)} کامیت در بازهٔ اخیر پیدا شد؛ یکی را انتخاب کن." if commits else "کامیت جدیدی در این بازه نبود؛ از بخش تاریخچه کامیت دلخواه را انتخاب کن."), "plan": [{"step": 1, "kind": "choose_commit", "endpoint": "/api/projects/{id}/gitflow/history", "risk": "read-only", "requires_confirm": False, "options": commits}, {"step": 2, "kind": "revert_or_reset", "endpoint": "/api/projects/{id}/gitflow/recovery", "risk": "medium/high", "requires_confirm": True, "hint": "Revert امن‌تر است؛ Reset فقط با تأیید صریح و پشتیبان Stash."}], "result": {"commits": commits, "recommended": "revert"}, "technical_details": {"revert": "git revert <sha>", "reset": "git reset --hard <sha> (after safety stash)", "listed_since": since_iso}, "learning_terms": ["Revert", "Reset", "Commit"]}
    # 4) compare / merge
    branch_names = [b["name"] for b in _branch_rows(project)]
    mentioned = [b for b in branch_names if b and b != current and re.search(rf"(?<![A-Za-z0-9_-]){re.escape(b)}(?![A-Za-z0-9_-])", raw)]
    wants_merge = bool(re.search(r"(?i)(merge|ادغام|وارد کن|واردش کن|بیار داخل)", raw))
    wants_compare = bool(re.search(r"(?i)(مقایسه|compare|تفاوت|diff|فرق|بررسی کن)", raw))
    if wants_merge or (wants_compare and (mentioned or re.search(r"(?i)(branch|شاخه|برنچ|اصلی|main)", raw))):
        src = mentioned[0] if mentioned else current
        tgt = base if src != base else current
        if current != base and not mentioned:
            src, tgt = current, base
        cmp_data = compare(project, tgt, src)
        if not cmp_data.get("ok"):
            return {"ok": True, "intent": "compare_failed", "executed": True, "simple_answer": str(cmp_data.get("error") or "مقایسه ممکن نشد."), "plan": [], "result": cmp_data, "technical_details": {"base": tgt, "head": src}}
        detail = " ".join(f"{f['path']} ({f['status']}, +{f['additions'] or 0}/-{f['deletions'] or 0})" for f in cmp_data["files"][:6])
        simple = cmp_data["plain_summary"] + (f" نمونهٔ فایل‌های تغییرکرده: {detail}." if detail else "")
        if wants_merge:
            simple += f" برای ادغام «{src}» داخل «{tgt}» دکمهٔ تأیید ادغام را بزن؛ " + ("اگر مطمئن شوی، عملیات با یک کامیت ادغام انجام می‌شود." if src != current or tgt == current else f"اول باید به شاخهٔ «{tgt}» بروی یا اجازه بدهی جابه‌جا شویم (فقط وقتی تغییر ذخیره‌نشده نداری).")
        plan = [{"step": 1, "kind": "merge", "endpoint": "/api/projects/{id}/gitflow/merge", "payload": {"source": src, "target": tgt, "confirm": True}, "risk": "medium", "requires_confirm": True, "requires_clean_tree": True}] if wants_merge else []
        return {"ok": True, "intent": "merge_intent" if wants_merge else "compare", "executed": True, "simple_answer": simple, "plan": plan, "result": cmp_data, "technical_details": {"compare": f"git diff {tgt}...{src}", "merge": f"git merge --no-ff {src} (on {tgt})"}, "learning_terms": ["Merge", "Diff", "Conflict"]}
    # 5) push
    if re.search(r"(?i)(push|پوش|بفرست|ارسال کن|بفرستش|بره روی github|بره گیت ?هاب|قبل از push)", raw):
        preview = sync_preview(project)
        simple = ("قبل از فرستادن: " + preview["simple"] + f" {preview['unpushed_count']} کامیت آمادهٔ ارسال است." + (" شاخه هنوز Upstream ندارد و اولین Push آن را می‌سازد." if not preview["has_upstream"] else "") + " اگر تأیید کنی فقط همین کامیت‌ها به GitHub می‌روند؛ هیچ Force Push یا تغییر تاریخچه‌ای انجام نمی‌شود.")
        return {"ok": True, "intent": "push_plan", "executed": False, "simple_answer": simple, "plan": [{"step": 1, "kind": "push", "endpoint": "/api/projects/{id}/gitflow/sync", "payload": {"action": "push", "confirm": True}, "risk": "medium", "requires_confirm": True}], "result": preview, "technical_details": {"preview_command": "git log @{u}..HEAD --oneline", "push_command": "git push origin " + current}, "learning_terms": ["Push", "Upstream"]}
    # 6) pull / fetch latest changes safely
    if re.search(r"(?i)(pull|fetch|بگیر|دریافت|آپدیت|بروزرسانی|update|تغییرات بقیه|تغییرات جدید|تغییرات دیگران|آخرین تغییرات|آخرین کد|همکارم فرستاده)", raw):
        preview = sync_preview(project)
        protect = bool(changes) or bool(re.search(r"(?i)(بدون|از بین|پاک نش|دست ?نخورده|دست نخور|keep my|without losing|stash)", raw))
        steps: list[dict[str, Any]] = [{"step": 1, "kind": "fetch", "endpoint": "/api/projects/{id}/gitflow/sync", "payload": {"action": "fetch"}, "risk": "read-only", "requires_confirm": False, "safe": True, "note": "فقط تغییرات آنلاین را بررسی می‌کند؛ فایل‌های تو تغییر نمی‌کنند."}]
        if changes:
            steps.append({"step": 2, "kind": "stash", "endpoint": "/api/projects/{id}/gitflow/stashes", "payload": {"action": "push", "confirm": True}, "risk": "low", "requires_confirm": True, "note": f"{len(changes)} تغییر ذخیره‌نشده داری؛ برای حفظ آن‌ها موقتاً Stash می‌شوند."})
        steps.append({"step": len(steps) + 1, "kind": "pull", "endpoint": "/api/projects/{id}/gitflow/sync", "payload": {"action": "pull", "confirm": True}, "risk": "medium", "requires_confirm": True, "note": "دریافت فقط وقتی انجام می‌شود که تمیز جلو برود یا بعد از بررسی ادغام با تأیید تو."})
        simple = "مرحله‌ها آماده است: ۱) بررسی تغییرات جدید آنلاین بدون دست‌زدن به فایل‌های تو ۲) " + (f"{len(changes)} تغییر ذخیره‌نشده‌ات با Stash امن کنار گذاشته می‌شود ۳) " if changes and protect else "") + f"دریافت تغییرات جدید ({max(preview['behind_upstream'], 0)} تغییر از آخرین بررسی). " + ("هیچ‌کدام از کارهای ذخیره‌نشده‌ات بدون اجازه پاک نمی‌شود." if protect else "برای دریافت باید مرحله‌ها را تأیید کنی.")
        return {"ok": True, "intent": "pull_safe_plan", "executed": False, "simple_answer": simple, "plan": steps, "result": preview, "technical_details": {"fetch": "git fetch --prune origin", "stash": "git stash push -u", "pull": "git pull --ff-only origin " + current, "policy": "never force; dirty work never discarded"}, "learning_terms": ["Fetch", "Pull", "Stash"]}
    # 7) blame / last file change
    path_match = re.search(r"([A-Za-z0-9_./\\-]+\.(?:py|tsx|ts|jsx|js|css|html|md|json|yaml|yml|dart|go|rs|java|php|rb|cs|txt))", raw)
    if path_match or re.search(r"(?i)(blame|مالکیت خط|آخرین کس|آخرین نفر|کی.*(فایل|file).*تغییر|last.*file)", raw):
        if path_match:
            candidate = path_match.group(1).replace("\\", "/")
            try:
                rel = _safe_rel(project, candidate)
            except ValueError:
                rel = candidate
            if (project / rel).is_file():
                data = blame(project, rel)
                if data.get("ok"):
                    return {"ok": True, "intent": "blame", "executed": True, "simple_answer": data["simple"] + " در بخش «تاریخچهٔ فایل» می‌توانی همهٔ خطوط و تغییرات قبلی را ببینی.", "plan": [], "result": data, "technical_details": {"command": f"git blame --line-porcelain -- {rel}"}, "learning_terms": ["Blame", "Diff"]}
                return {"ok": True, "intent": "blame_unavailable", "executed": True, "simple_answer": str(data.get("error") or "این فایل هنوز در Git ثبت نشده است."), "plan": [], "result": data, "technical_details": {}}
        files = history(project, limit=8)["commits"]
        return {"ok": True, "intent": "recent_file_changes", "executed": True, "simple_answer": "نام فایل را با پسوندش بنویس (مثلاً store.py) تا بگویم آخرین نفر که تغییرش داده چه کسی بوده. " + "برای شروع، جدیدترین کامیت‌ها: " + "؛ ".join(f"{c['sha']} {c['subject']}" for c in files[:3]), "plan": [], "result": {"recent": files}, "technical_details": {"command": "git log -8"}, "learning_terms": ["Blame", "Commit"]}
    # 8) branch intents
    if re.search(r"(?i)(branch|شاخه|برنچ)", raw):
        if re.search(r"(?i)(بساز|ایجاد|create|new)", raw):
            m = re.search(r"(?i)(?:branch|شاخه|برنچ)(?:\s+جدید|\s+new)?\s*(?:به نام|با نام|بنام|named|called|:)?\s*[\"'`]?([A-Za-z0-9_./-]{2,60})", raw)
            name = m.group(1) if m else ""
            steps = [{"step": 1, "kind": "create_branch", "endpoint": "/api/projects/{id}/gitflow/branches", "payload": {"action": "create", "name": name or "<نام شاخه>", "base": current}, "risk": "low", "requires_confirm": True, "note": "از وضعیت فعلی یک شاخهٔ جدا ساخته می‌شود؛ محتوای فعلی دست‌نخورده می‌ماند."}]
            return {"ok": True, "intent": "create_branch_plan", "executed": False, "simple_answer": (f"یک شاخهٔ جدید به نام «{name}» از وضعیت فعلی ({current}) ساخته می‌شود؛ برای تأیید دکمه را بزن." if name else "اسم شاخهٔ جدید را بنویس؛ مثلاً: «شاخهٔ جدید به نام fix-login بساز»."), "plan": steps if name else [], "result": branches(project), "technical_details": {"command": f"git switch -c {name or '<name>'} {current}"}, "learning_terms": ["Branch"]}
        data = branches(project)
        return {"ok": True, "intent": "branches", "executed": True, "simple_answer": f"الان روی شاخهٔ «{data['current']}» هستی و {len(data['branches'])} شاخه داری: " + "، ".join(f"{b['name']} ({b['last_subject'][:40]})" for b in data["branches"][:6]) + ".", "plan": [], "result": data, "technical_details": {"command": "git for-each-ref refs/heads"}, "learning_terms": ["Branch"]}
    # 9) default: status guide for "how is the project?" style questions, otherwise a free-form answer
    #    from the live repository state (+ optional LLM elaboration in the route for arbitrary questions).
    ov = overview(project, github_token=github_token)
    suggestions: list[str] = []
    default_plan: list[dict[str, Any]] = []
    if changes:
        suggestions.append(f"{len(changes)} فایل تغییر ذخیره‌نشده داری؛ می‌توانی بگویی «همه رو کامیت کن» تا یک‌جا ثبت شوند.")
        default_plan.append({"step": 1, "kind": "commit_all", "endpoint": "/api/projects/{id}/gitflow/commit", "payload": {"message": f"chore: save changes ({time.strftime('%Y-%m-%d %H:%M')})", "confirm": True}, "risk": "low", "requires_confirm": True, "note": f"همهٔ {len(changes)} فایل تغییرکرده را در یک Commit ثبت می‌کند."})
    if not ov.get("remote_url"):
        suggestions.append("برای اتصال به گیت‌هاب، لینک مخزن را بفرست (مثلاً «به https://github.com/user/repo وصل کن») یا بگو «مخزن جدید به نام my-app بساز».")
    elif not ov.get("upstream"):
        suggestions.append("ریموت تنظیم شده ولی این شاخه هنوز Upstream ندارد؛ بگو «Push کن» تا اولین Push انجام شود.")
    if not suggestions:
        suggestions.append("وضعیت مخزن پاک است. می‌توانی بگویی «همه رو کامیت کن»، «Push کن»، «آخرین تغییرات بقیه رو بگیر» یا هر سؤال دیگری دربارهٔ گیت بپرسی.")
    base_answer = (str(ov.get("explanation") or "").strip() + " " + " ".join(suggestions)).strip()
    status_intent = bool(re.search(r"(?i)(وضعیت|status|چطوره|چطور است|چه خبر|چخبر)", raw))
    return {"ok": True, "intent": "status_guide" if status_intent else "freeform_question", "executed": True, "needs_llm": True, "simple_answer": base_answer, "plan": default_plan, "result": ov, "technical_details": {"hint": "Status and free-form questions are answered from the live repo state; an available model provider may add a natural-language explanation."}, "learning_terms": ["Branch", "Commit", "Pull", "Push"]}


def rich_overview(project: str | Path, *, github_token: str = "") -> dict[str, Any]:
    """Overview with an error payload when the folder is not a repository yet (for UI onboarding)."""
    project = Path(project).expanduser().resolve()
    if not project.is_dir():
        return {"ok": False, "is_repo": False, "error": "پوشهٔ پروژه روی دیسک موجود نیست."}
    if not is_repo(project):
        return {"ok": True, "is_repo": False, "project": str(project), "message": "این پوشه هنوز مخزن Git نیست. با دکمهٔ «ساخت مخزن Git» می‌توانی نسخه‌بندی را شروع کنی؛ فایل‌هایت دست‌نخورده می‌مانند.", "terms": terms()["terms"]}
    data = overview(project, github_token=github_token)
    data["terms"] = terms()["terms"]
    return data


def init_repo(project: str | Path, *, confirm: bool = False) -> dict[str, Any]:
    project = Path(project).expanduser().resolve()
    if not project.is_dir():
        return {"ok": False, "error": "پوشهٔ پروژه روی دیسک وجود ندارد."}
    if is_repo(project):
        return {"ok": True, "already_repo": True, "simple": "این پوشه از قبل مخزن Git است."}
    if not confirm:
        return {"ok": False, "requires_confirmation": True, "simple": "یک مخزن Git محلی داخل این پوشه ساخته می‌شود (بدون آپلود جایی). فایل‌هایت دست‌نخورده می‌مانند؛ برای ثبت اولین نسخه باید نام و ایمیل Git را تنظیم کنی."}
    res = _git(project, ["init"])
    if not res["ok"]:
        return {"ok": False, "error": _friendly_error(res.get("error", ""))}
    return {"ok": True, "initialized": True, "simple": "مخزن Git ساخته شد. حالا می‌توانی اولین Commit را ثبت کنی یا Remote گیت‌هاب را وصل کنی."}
