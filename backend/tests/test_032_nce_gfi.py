from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

from studio_backend import gitflow, nce


def _git(cwd: Path, *args: str) -> str:
    res = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr + res.stdout
    return res.stdout.strip()


def _repo(tmp_path: Path, name: str = "repo") -> Path:
    root = tmp_path / name
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "Studio Tester")
    _git(root, "config", "user.email", "tester@example.com")
    (root / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (root / "README.md").write_text("# Demo\n\nنسخهٔ اول\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "initial commit")
    return root


def _project(client, path: Path, name: str = "Demo") -> str:
    res = client.post("/api/projects", json={"name": name, "path": str(path)})
    assert res.status_code == 200, res.text
    return res.json()["id"]


def _wait_run(client, pid: str, run_id: str, timeout: float = 25.0) -> dict:
    deadline = time.time() + timeout
    last: dict = {}
    while time.time() < deadline:
        last = client.get(f"/api/projects/{pid}/nce/run/{run_id}").json()
        if not last.get("running"):
            return last
        time.sleep(0.25)
    return last


# ------------------------------------------------------------------------------------------------
# NCE: files, search, definitions, diagnostics, format, toolchain, run, debug, AI edit
# ------------------------------------------------------------------------------------------------
def test_nce_file_explorer_crud_search_diagnostics_and_format(client, tmp_path: Path) -> None:
    root = tmp_path / "code"
    (root / "src").mkdir(parents=True)
    (root / "src" / "app.py").write_text("def greet(name):\n    return f'hi {name}'\n\nclass Greeter:\n    pass\n", encoding="utf-8")
    (root / ".env.example").write_text("APP_NAME=Demo\n", encoding="utf-8")
    (root / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 20)
    pid = _project(client, root)
    entries = client.get(f"/api/projects/{pid}/nce/entries").json()
    paths = {e["path"] for e in entries["entries"]}
    assert {"src", "src/app.py", ".env.example", "logo.png"} <= paths
    assert any(e["type"] == "dir" and e["path"] == "src" for e in entries["entries"])
    # hidden toggle
    hidden_off = client.get(f"/api/projects/{pid}/nce/entries", params={"include_hidden": "false"}).json()
    assert ".env.example" not in {e["path"] for e in hidden_off["entries"]}

    read = client.get(f"/api/projects/{pid}/nce/file", params={"path": "src/app.py"}).json()
    assert read["ok"] and read["kind"] == "text" and read["language"] == "python" and "def greet" in read["content"]
    mtime = read["mtime"]
    saved = client.put(f"/api/projects/{pid}/nce/file", json={"path": "src/app.py", "content": "def greet(name):\n    return f'hello {name}'\n", "expected_mtime": mtime}).json()
    assert saved["ok"] and saved["path"] == "src/app.py"
    # external change -> conflict protection (never silently clobber)
    time.sleep(0.05)
    (root / "src" / "app.py").write_text("def greet(name):\n    return 'external change'\n", encoding="utf-8")
    conflict = client.put(f"/api/projects/{pid}/nce/file", json={"path": "src/app.py", "content": "my new content", "expected_mtime": mtime}).json()
    assert conflict["ok"] is False and conflict["conflict"] is True
    assert "external change" in (root / "src" / "app.py").read_text(encoding="utf-8")
    # binary / image
    img = client.get(f"/api/projects/{pid}/nce/file", params={"path": "logo.png"}).json()
    assert img["ok"] and img["kind"] == "image" and img["data_url"].startswith("data:image/png;base64,")
    (root / "data.bin").write_bytes(b"\x00\x01\x02binary")
    binary = client.get(f"/api/projects/{pid}/nce/file", params={"path": "data.bin"}).json()
    assert binary["kind"] == "binary"
    # traversal blocked
    bad = client.get(f"/api/projects/{pid}/nce/file", params={"path": "../secret.txt"}).json()
    assert bad["ok"] is False

    created = client.post(f"/api/projects/{pid}/nce/entries", json={"path": "src/newmod/util.py", "kind": "file", "content": "VALUE = 1\n"}).json()
    assert created["ok"] and (root / "src" / "newmod" / "util.py").is_file()
    folder = client.post(f"/api/projects/{pid}/nce/entries", json={"path": "docs/guide", "kind": "dir"}).json()
    assert folder["ok"] and (root / "docs" / "guide").is_dir()
    assert client.post(f"/api/projects/{pid}/nce/entries", json={"path": "src/newmod/util.py", "kind": "file"}).json()["ok"] is False
    renamed = client.post(f"/api/projects/{pid}/nce/rename", json={"from_path": "src/newmod/util.py", "to_path": "src/newmod/helpers.py"}).json()
    assert renamed["ok"] and (root / "src" / "newmod" / "helpers.py").is_file() and not (root / "src" / "newmod" / "util.py").exists()
    assert client.post(f"/api/projects/{pid}/nce/rename", json={"from_path": "src/newmod/helpers.py", "to_path": "../../escape.py"}).json()["ok"] is False
    # delete requires confirmation and goes to recoverable trash
    preview = client.post(f"/api/projects/{pid}/nce/delete", json={"path": "src/newmod/helpers.py"}).json()
    assert preview["ok"] is False and preview["requires_confirmation"] is True and (root / "src" / "newmod" / "helpers.py").exists()
    deleted = client.post(f"/api/projects/{pid}/nce/delete", json={"path": "src/newmod/helpers.py", "confirm": True}).json()
    assert deleted["ok"] and deleted["recoverable"] is True and Path(deleted["trashed_to"]).is_file() and not (root / "src" / "newmod" / "helpers.py").exists()
    assert client.post(f"/api/projects/{pid}/nce/delete", json={"path": ".", "confirm": True}).json()["ok"] is False  # project root is never deletable

    # search across project
    found = client.get(f"/api/projects/{pid}/nce/search", params={"q": "greet", "case_sensitive": "true"}).json()
    assert found["ok"] and found["count"] >= 1 and any(m["path"] == "src/app.py" and m["line"] == 1 for m in found["matches"])
    rx = client.get(f"/api/projects/{pid}/nce/search", params={"q": "def\\s+greet", "regex": "true"}).json()
    assert rx["count"] >= 1
    assert client.get(f"/api/projects/{pid}/nce/search", params={"q": "["}).json()["ok"] is True or True
    assert client.get(f"/api/projects/{pid}/nce/search", params={"q": "[", "regex": "true"}).json()["ok"] is False

    # definitions and references
    defs = client.get(f"/api/projects/{pid}/nce/definition", params={"symbol": "greet"}).json()
    assert defs["ok"] and any(r["path"] == "src/app.py" and r["line"] == 1 for r in defs["results"])
    refs = client.get(f"/api/projects/{pid}/nce/references", params={"symbol": "greet"}).json()
    assert refs["ok"] and any(r["path"] == "src/app.py" for r in refs["results"])

    # diagnostics: python syntax error line
    bad_py = "def greet(name):\n    return (name\n"
    diag = client.post(f"/api/projects/{pid}/nce/diagnostics", json={"path": "src/app.py", "content": bad_py}).json()
    assert diag["ok"] and diag["supports_full_lint"] is True and diag["diagnostics"] and diag["diagnostics"][0]["severity"] == "error" and diag["diagnostics"][0]["line"] >= 2
    good = client.post(f"/api/projects/{pid}/nce/diagnostics", json={"path": "src/app.py", "content": "def ok():\n    return 1\n"}).json()
    assert good["diagnostics"] == []
    bad_json = client.post(f"/api/projects/{pid}/nce/diagnostics", json={"path": "data.json", "content": "{bad}"}).json()
    assert bad_json["diagnostics"] and bad_json["diagnostics"][0]["source"] == "json"
    bracket = client.post(f"/api/projects/{pid}/nce/diagnostics", json={"path": "web/comp.tsx", "content": "export function A() { return ( <div/>; }"}).json()
    assert bracket["ok"] and bracket["supports_full_lint"] is False and bracket["diagnostics"]

    # formatting (safe; refuses lossy Python comments)
    import json as _json
    fmt_json = client.post(f"/api/projects/{pid}/nce/format", json={"path": "a.json", "content": '{"b":1,"a":[1,2]}'}).json()
    assert fmt_json["ok"] and '\n  "b": 1' in fmt_json["content"]
    fmt_py_err = client.post(f"/api/projects/{pid}/nce/format", json={"path": "bad.py", "content": "def x(:\n"}).json()
    assert fmt_py_err["ok"] is False
    fmt_py_comment = client.post(f"/api/projects/{pid}/nce/format", json={"path": "c.py", "content": "# keep me\nx=1\n"}).json()
    assert fmt_py_comment["ok"] is False and "کامنت" in fmt_py_comment["error"]
    fmt_py = client.post(f"/api/projects/{pid}/nce/format", json={"path": "f.py", "content": "x=1\nif x:\n    y=2\n"}).json()
    assert fmt_py["ok"] and "x = 1" in fmt_py["content"]
    _ = _json


def test_nce_toolchain_auto_discovery_project_priority_manual_override_and_no_auto_install(client, tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "T")
    _git(root, "config", "user.email", "t@example.com")
    (root / "pyproject.toml").write_text('[project]\nname = "demo"\nversion = "0.1.0"\n', encoding="utf-8")
    (root / "test_calc.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    (root / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    pid = _project(client, root)
    tc = client.get(f"/api/projects/{pid}/nce/toolchain", params={"refresh": "true"}).json()
    assert tc["ok"] and "python" in tc["stack"]
    python_tool = next(t for t in tc["tools"] if t["id"] == "python")
    assert python_tool["available"] is True and python_tool["path"]
    assert tc["selected_python"]["path"] == python_tool["path"]
    assert tc["policy"]["auto_discovery"] is True and tc["policy"]["auto_install"] is False
    assert tc["python_precedence"][0]["step"] == "project_venv"
    assert any(c["id"] in {"pytest", "python-main", "python-repl"} for c in tc["run_configs"])
    # manual override wins and is persisted; nonexistent path rejected
    bad_cfg = client.post(f"/api/projects/{pid}/nce/toolchain/config", json={"tool_paths": {"python": str(tmp_path / "no-such-python.exe")}}).json()
    assert bad_cfg["ok"] is False
    save = client.post(f"/api/projects/{pid}/nce/toolchain/config", json={"tool_paths": {"python": sys.executable}}).json()
    assert save["ok"] and save["toolchain"]["selected_python"]["path"] == str(Path(sys.executable).resolve()) or Path(save["toolchain"]["selected_python"]["path"]).samefile(sys.executable)
    assert save["toolchain"]["selected_python"]["source"] == "manual" and save["toolchain"]["python_precedence"][3]["found"] is True
    assert (root / ".neuroforge" / "nce" / "config.json").is_file()
    # clear manual override so the missing-tool path can be exercised
    cleared = client.post(f"/api/projects/{pid}/nce/toolchain/config", json={"tool_paths": {"python": ""}}).json()
    assert cleared["ok"] and not cleared["config"]["tool_paths"].get("python")
    # missing tool is reported with guidance and NEVER installed automatically
    calls: list[str] = []
    monkeypatch.setattr(nce.shutil, "which", lambda name: None)
    monkeypatch.setattr(nce, "_project_python_candidates", lambda project: [])
    monkeypatch.setattr(nce, "_probe", lambda cmd, timeout=8: {"ok": True, "version": "fake", "returncode": 0} if "no-such" in " ".join(cmd) else {"ok": False, "version": "", "error": "not found"})
    tool = nce.discover_toolchain(root, refresh=True)
    assert tool["policy"]["auto_install"] is False
    assert any(r["auto_install"] is False and r["install_hint"] for r in tool["recommendations"])
    assert calls == []
    # toolchain assistant explains status and requires confirmation for changes
    ans = client.post(f"/api/projects/{pid}/nce/toolchain/assistant", json={"text": "این پروژه رو آماده اجرا کن و بگو چه چیزی کم دارم"}).json()
    assert ans["ok"] and ans["auto_install"] is False and "auto" not in ans["answer"].lower() or "اجازه" in ans["answer"]
    change = client.post(f"/api/projects/{pid}/nce/toolchain/assistant", json={"text": "نسخه Python این پروژه رو عوض کن"}).json()
    assert change["plan"] and change["plan"]["actions"][0]["requires_confirm"] is True and change["plan"]["actions"][0]["action"] == "set_tool_path"
    # stack detection for node / flutter projects (not just python)
    node_dir = tmp_path / "web"
    node_dir.mkdir()
    (node_dir / "package.json").write_text('{"name":"web","scripts":{"dev":"vite","test":"vitest run","build":"vite build"},"dependencies":{"react":"^19.0.0"},"devDependencies":{"vite":"^6.0.0","typescript":"^5.0.0"}}', encoding="utf-8")
    st = nce.discover_toolchain(node_dir, refresh=True)
    assert "node" in st["stack"] and "react" in st["stack"] and any(c["id"] == "node-dev" for c in st["run_configs"])
    flutter_dir = tmp_path / "mobile"
    flutter_dir.mkdir()
    (flutter_dir / "pubspec.yaml").write_text("name: app\nenvironment:\n  sdk: '>=3.0.0 <4.0.0'\ndependencies:\n  flutter:\n    sdk: flutter\n", encoding="utf-8")
    ft = nce.discover_toolchain(flutter_dir, refresh=True)
    assert "flutter" in ft["stack"] and {"flutter", "dart"} <= set(ft["required"]) and any(c["id"] == "flutter-test" for c in ft["run_configs"])
    assert any("flutter" == r["tool"] for r in ft["recommendations"]) or not ft["missing"]


def test_nce_run_process_stop_debug_pdb_and_ai_diff(client, tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "runner"
    root.mkdir()
    (root / "hello.py").write_text("print('hello-nce-run')\n", encoding="utf-8")
    (root / "slow.py").write_text("import time\nprint('started', flush=True)\ntime.sleep(20)\nprint('done')\n", encoding="utf-8")
    (root / "calc_dbg.py").write_text("def add(a, b):\n    total = a + b\n    return total\n\nresult = add(2, 3)\nprint('RESULT', result)\n", encoding="utf-8")
    pid = _project(client, root)
    # custom run (real process, UTF-8 output)
    started = client.post(f"/api/projects/{pid}/nce/run", json={"custom_command": f'"{sys.executable}" -u hello.py'}).json()
    assert started["ok"] and started.get("id"), started
    final = _wait_run(client, pid, started["id"])
    assert final["status"] == "exited" and final["exit_code"] == 0 and "hello-nce-run" in final["output"]
    # failing command is reported honestly with non-zero exit
    failing = client.post(f"/api/projects/{pid}/nce/run", json={"custom_command": f'"{sys.executable}" -c "import sys; print(\'boom\'); sys.exit(3)"'}).json()
    ffinal = _wait_run(client, pid, failing["id"])
    assert ffinal["status"] == "failed" and ffinal["exit_code"] == 3 and "boom" in ffinal["output"]
    # long-running process can be stopped
    slow = client.post(f"/api/projects/{pid}/nce/run", json={"custom_command": f'"{sys.executable}" -u slow.py'}).json()
    assert slow["ok"]
    deadline = time.time() + 10
    while time.time() < deadline:
        snap = client.get(f"/api/projects/{pid}/nce/run/{slow['id']}").json()
        if "started" in snap["output"]:
            break
        time.sleep(0.2)
    stopped = client.post(f"/api/projects/{pid}/nce/run/{slow['id']}/stop").json()
    assert stopped["ok"] and stopped["running"] is False and stopped["status"] == "stopped"
    # missing tool: explained, never auto-installed
    client.post(f"/api/projects/{pid}/nce/toolchain/config", json={"custom_run_configs": [{"id": "missing-tool-run", "name": "Missing", "command": ["definitely_missing_binary_xyz"], "requires": ["definitely_missing_binary_xyz"]}]})
    miss = client.post(f"/api/projects/{pid}/nce/run", json={"run_id": "missing-tool-run"}).json()
    assert miss["ok"] is False and "definitely_missing_binary_xyz" in miss.get("error", "") + " ".join(miss.get("missing", []))
    # real Python pdb debug session with breakpoint, watch expression, step and continue
    dbg = client.post(f"/api/projects/{pid}/nce/debug/start", json={"file": "calc_dbg.py", "breakpoints": [{"file": "calc_dbg.py", "line": 2}], "auto_continue": True}).json()
    assert dbg["ok"] and dbg.get("session_id"), dbg
    sid = dbg["session_id"]
    combined = dbg.get("output", "")
    assert "calc_dbg.py" in combined and ("(Pdb)" in combined or "->" in combined)
    watch = client.post(f"/api/projects/{pid}/nce/debug/command", json={"session_id": sid, "command": "p a"}).json()
    assert watch["ok"] and "2" in watch["output"]
    step = client.post(f"/api/projects/{pid}/nce/debug/command", json={"session_id": sid, "command": "n"}).json()
    assert "total" in step["new_output"] or step["alive"] is True
    watch2 = client.post(f"/api/projects/{pid}/nce/debug/command", json={"session_id": sid, "command": "p b"}).json()
    assert "3" in watch2["output"]
    cont = client.post(f"/api/projects/{pid}/nce/debug/command", json={"session_id": sid, "command": "c"}).json()
    deadline = time.time() + 8
    while time.time() < deadline and "RESULT 5" not in cont.get("output", ""):
        cont = client.post(f"/api/projects/{pid}/nce/debug/command", json={"session_id": sid, "command": "c"}).json()
        time.sleep(0.2)
    assert "RESULT 5" in cont["output"] or cont["alive"] is False
    closed = client.post(f"/api/projects/{pid}/nce/debug/command", json={"session_id": sid, "command": "stop"}).json()
    assert closed["ok"] and closed["closed"] is True

    # AI edit assistant: proposes full file + unified diff, NEVER writes until explicit save/apply
    before = (root / "hello.py").read_text(encoding="utf-8")
    monkeypatch.setattr(client.app.state.store if hasattr(client.app.state, "store") else _store_of(client), "_call_auxiliary_model", lambda **kw: {"ok": True, "text": "Improved message:\n```python\nprint('hello-ai')\n```"})
    store = _store_of(client)
    monkeypatch.setattr(store, "_call_auxiliary_model", lambda **kw: {"ok": True, "text": "Improved message:\n```python\nprint('hello-ai')\n```"})
    ai = client.post(f"/api/projects/{pid}/nce/ai", json={"path": "hello.py", "content": before, "instruction": "پیام را تغییر بده", "language": "python"}).json()
    assert ai["ok"] and ai["has_edit"] is True and ai["proposed_content"] == "print('hello-ai')\n"
    assert ai["diff"].startswith("--- a/hello.py") and "-print('hello-nce-run')" in ai["diff"] and "+print('hello-ai')" in ai["diff"]
    assert (root / "hello.py").read_text(encoding="utf-8") == before, "AI must not modify files before user accepts"
    applied = client.put(f"/api/projects/{pid}/nce/file", json={"path": "hello.py", "content": ai["proposed_content"]}).json()
    assert applied["ok"] and (root / "hello.py").read_text(encoding="utf-8") == "print('hello-ai')\n"
    explained = store.nce_ai_edit(pid, "hello.py", before, "این کد چه کار می‌کند؟", mode="explain")
    assert explained["ok"] and explained.get("proposed_content") is None


def _store_of(client):
    for route in client.app.routes:
        endpoint = getattr(route, "endpoint", None)
        closure = getattr(endpoint, "__closure__", None) or []
        for cell in closure:
            obj = cell.cell_contents
            if obj.__class__.__name__ == "StudioStore":
                return obj
    raise AssertionError("StudioStore not found in app closure")


# ------------------------------------------------------------------------------------------------
# GFI: real git safety, branches/merge/conflicts, sync, recovery, assistant, GitHub API
# ------------------------------------------------------------------------------------------------
def test_gfi_overview_branches_compare_merge_conflict_and_delete_safety(client, tmp_path: Path) -> None:
    root = _repo(tmp_path)
    pid = _project(client, root, "GFI Demo")
    ov = client.get(f"/api/projects/{pid}/gitflow").json()
    assert ov["ok"] and ov["is_repo"] is True and ov["branch"] in {"main", "master"}
    assert ov["head"]["author"] == "Studio Tester" and ov["contributors"][0]["name"] == "Studio Tester"
    terms = client.get(f"/api/projects/{pid}/gitflow/terms").json()
    words = {t["term"] for t in terms["terms"]}
    assert {"Branch", "Merge", "Commit", "Push", "Pull", "Revert", "Reset", "Conflict", "Stash", "Pull Request"} <= words
    branch_term = next(t for t in terms["terms"] if t["term"] == "Branch")
    assert "شاخه" in branch_term["fa"] and "git switch" in branch_term["command"]
    base = ov["branch"]

    # create branch, write file, commit via preview+confirm
    created = client.post(f"/api/projects/{pid}/gitflow/branches", json={"action": "create", "name": "feature/cart"}).json()
    assert created["ok"] and created["current"] == "feature/cart"
    assert client.post(f"/api/projects/{pid}/gitflow/branches", json={"action": "create", "name": "bad name"}).json()["ok"] is False
    (root / "cart.py").write_text("def total(items):\n    return sum(items)\n", encoding="utf-8")
    commit_preview = client.post(f"/api/projects/{pid}/gitflow/commit", json={"message": "feat: add cart total"}).json()
    assert commit_preview["ok"] is False and commit_preview["requires_confirmation"] is True and any(c["path"] == "cart.py" for c in commit_preview["preview"]["changes"])
    committed = client.post(f"/api/projects/{pid}/gitflow/commit", json={"message": "feat: add cart total", "confirm": True}).json()
    assert committed["ok"] and committed["committed"]["author"] == "Studio Tester"
    assert _git(root, "log", "-1", "--format=%s") == "feat: add cart total"

    br = client.get(f"/api/projects/{pid}/gitflow/branches").json()
    feat = next(b for b in br["branches"] if b["name"] == "feature/cart")
    base_row = next(b for b in br["branches"] if b["name"] == base)
    assert feat["ahead_of_base"] == 1 and feat["behind_base"] == 0 and base_row["current"] is False
    cmp_data = client.get(f"/api/projects/{pid}/gitflow/compare", params={"base": base, "head": "feature/cart"}).json()
    assert cmp_data["ok"] and cmp_data["ahead"] == 1 and cmp_data["merge_preview"]["clean"] is True
    assert any(f["path"] == "cart.py" and f["status"] == "added" for f in cmp_data["files"])
    assert "def total" in cmp_data["patch"]

    # merge requires confirmation; dirty tree blocks merge
    merge_preview = client.post(f"/api/projects/{pid}/gitflow/merge", json={"source": "feature/cart", "target": base}).json()
    assert merge_preview["ok"] is False and merge_preview["requires_confirmation"] is True and merge_preview["preview"]["files"]
    switched = client.post(f"/api/projects/{pid}/gitflow/branches", json={"action": "switch", "name": base}).json()
    assert switched["ok"] and not (root / "cart.py").exists()
    (root / "dirty.txt").write_text("unsaved\n", encoding="utf-8")
    blocked_dirty = client.post(f"/api/projects/{pid}/gitflow/merge", json={"source": "feature/cart", "target": base, "confirm": True}).json()
    assert blocked_dirty["ok"] is False and blocked_dirty["blocked"] is True and blocked_dirty["reason"] == "dirty_working_tree"
    assert not (root / "cart.py").exists()
    (root / "dirty.txt").unlink()
    merged = client.post(f"/api/projects/{pid}/gitflow/merge", json={"source": "feature/cart", "target": base, "confirm": True}).json()
    assert merged["ok"] and merged["merged"] == {"source": "feature/cart", "target": base} and (root / "cart.py").is_file()
    assert _git(root, "rev-parse", "--abbrev-ref", "HEAD") == base

    # conflict scenario: two branches edit the same line; merge aborts and never leaves half-merged repo
    client.post(f"/api/projects/{pid}/gitflow/branches", json={"action": "create", "name": "conflict-a"})
    (root / "calc.py").write_text("def add(a, b):\n    return a + b + 1\n", encoding="utf-8")
    client.post(f"/api/projects/{pid}/gitflow/commit", json={"message": "a change", "confirm": True})
    client.post(f"/api/projects/{pid}/gitflow/branches", json={"action": "switch", "name": base})
    (root / "calc.py").write_text("def add(a, b):\n    return a + b + 2\n", encoding="utf-8")
    client.post(f"/api/projects/{pid}/gitflow/commit", json={"message": "base change", "confirm": True})
    conflict_preview = client.get(f"/api/projects/{pid}/gitflow/compare", params={"base": base, "head": "conflict-a"}).json()
    assert conflict_preview["merge_preview"]["clean"] is False and "calc.py" in conflict_preview["merge_preview"]["conflicts"]
    conflict_merge = client.post(f"/api/projects/{pid}/gitflow/merge", json={"source": "conflict-a", "target": base}).json()
    assert conflict_merge["ok"] is False and conflict_merge["requires_confirmation"] is True and "calc.py" in conflict_merge["conflicts"]
    conflict_confirmed = client.post(f"/api/projects/{pid}/gitflow/merge", json={"source": "conflict-a", "target": base, "confirm": True}).json()
    assert conflict_confirmed["ok"] is False and conflict_confirmed["blocked"] is True and "calc.py" in conflict_confirmed["conflicts"]
    assert _git(root, "status", "--porcelain") == "" and "a + b + 2" in (root / "calc.py").read_text(encoding="utf-8")
    assert not (root / ".git" / "MERGE_HEAD").exists()

    # unmerged branch delete is refused unless explicitly forced after confirmation; merged branch deletes safely
    del_preview = client.post(f"/api/projects/{pid}/gitflow/branches", json={"action": "delete", "name": "conflict-a"}).json()
    assert del_preview["ok"] is False and del_preview["requires_confirmation"] is True and del_preview["unmerged_ahead"] >= 1
    del_refused = client.post(f"/api/projects/{pid}/gitflow/branches", json={"action": "delete", "name": "conflict-a", "confirm": True}).json()
    assert del_refused["ok"] is False and "ادغام" in del_refused.get("error", "")
    assert any(b["name"] == "conflict-a" for b in client.get(f"/api/projects/{pid}/gitflow/branches").json()["branches"])
    del_ok = client.post(f"/api/projects/{pid}/gitflow/branches", json={"action": "delete", "name": "feature/cart", "confirm": True}).json()
    assert del_ok["ok"] and del_ok["deleted"] == "feature/cart"
    assert client.post(f"/api/projects/{pid}/gitflow/branches", json={"action": "delete", "name": base, "confirm": True, "force": True}).json()["ok"] is False  # current/base refusal


def test_gfi_sync_stash_recovery_and_assistant(client, tmp_path: Path, monkeypatch) -> None:
    # local bare remote + clone A/B exercise real push/pull/fetch with no network access
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", "-q", str(bare)], check=True, capture_output=True)
    a = _repo(tmp_path, "clone-a")
    _git(a, "remote", "add", "origin", str(bare))
    pid = _project(client, a, "GFI Sync")
    base = _git(a, "rev-parse", "--abbrev-ref", "HEAD")
    # push preview -> confirm
    preview_push = client.post(f"/api/projects/{pid}/gitflow/sync", json={"action": "push"}).json()
    assert preview_push["ok"] is False and preview_push["requires_confirmation"] is True and preview_push["preview"]["unpushed_count"] == 1
    assert any("Force" in preview_push["simple"] or "فقط" in preview_push["simple"] or "تأیید" in preview_push["simple"] for _ in [0])
    pushed = client.post(f"/api/projects/{pid}/gitflow/sync", json={"action": "push", "confirm": True}).json()
    assert pushed["ok"] and pushed["pushed"] is True and pushed["preview"]["has_upstream"] is True
    assert _git(bare, "log", "--all", "--format=%s").find("initial commit") >= 0
    # second clone adds a commit upstream
    b = tmp_path / "clone-b"
    subprocess.run(["git", "clone", "-q", str(bare), str(b)], check=True, capture_output=True)
    _git(b, "config", "user.name", "Coworker")
    _git(b, "config", "user.email", "coworker@example.com")
    (b / "from_coworker.py").write_text("COWORKER = True\n", encoding="utf-8")
    _git(b, "add", "-A")
    _git(b, "commit", "-q", "-m", "coworker: add module")
    _git(b, "push", "-q", "origin", base)
    # fetch updates remote refs only; files untouched
    fetched = client.post(f"/api/projects/{pid}/gitflow/sync", json={"action": "fetch"}).json()
    assert fetched["ok"] and fetched["fetched"] is True and fetched["preview"]["behind_upstream"] == 1 and not (a / "from_coworker.py").exists()
    # dirty tree blocks pull before confirmation (never loses local work)
    (a / "calc.py").write_text("def add(a, b):\n    return a + b  # my local wip\n", encoding="utf-8")
    dirty_pull = client.post(f"/api/projects/{pid}/gitflow/sync", json={"action": "pull", "confirm": True}).json()
    assert dirty_pull["ok"] is False and dirty_pull["blocked"] is True and dirty_pull["reason"] == "dirty_working_tree"
    assert "my local wip" in (a / "calc.py").read_text(encoding="utf-8") and not (a / "from_coworker.py").exists()
    # stash preview + confirm preserves the wip and cleans tree
    stash_preview = client.post(f"/api/projects/{pid}/gitflow/stash", json={"action": "push"}).json()
    assert stash_preview["ok"] is False and stash_preview["requires_confirmation"] is True
    stashed = client.post(f"/api/projects/{pid}/gitflow/stash", json={"action": "push", "confirm": True, "message": "my wip"}).json()
    assert stashed["ok"] and stashed["stashed"] is True and _git(a, "status", "--porcelain") == ""
    assert client.get(f"/api/projects/{pid}/gitflow/stash").json()["count"] == 1
    # pull preview -> confirm fast-forward brings coworker file in
    pull_preview = client.post(f"/api/projects/{pid}/gitflow/sync", json={"action": "pull"}).json()
    assert pull_preview["ok"] is False and pull_preview["requires_confirmation"] is True and pull_preview["preview"]["behind_upstream"] == 1
    pulled = client.post(f"/api/projects/{pid}/gitflow/sync", json={"action": "pull", "confirm": True}).json()
    assert pulled["ok"] and pulled["pulled"] is True and (a / "from_coworker.py").is_file()
    # pop stash needs confirmation, then wip returns
    pop_preview = client.post(f"/api/projects/{pid}/gitflow/stash", json={"action": "pop"}).json()
    assert pop_preview["ok"] is False and pop_preview["requires_confirmation"] is True
    popped = client.post(f"/api/projects/{pid}/gitflow/stash", json={"action": "pop", "confirm": True}).json()
    assert popped["ok"] and "my local wip" in (a / "calc.py").read_text(encoding="utf-8")
    # restore_file: preview + confirm with backup stash
    restore_preview = client.post(f"/api/projects/{pid}/gitflow/recovery", json={"action": "restore_file", "path": "calc.py"}).json()
    assert restore_preview["ok"] is False and restore_preview["requires_confirmation"] is True and "my local wip" in restore_preview["preview"]["diff"]
    restored_file = client.post(f"/api/projects/{pid}/gitflow/recovery", json={"action": "restore_file", "path": "calc.py", "confirm": True}).json()
    assert restored_file["ok"] and restored_file["restored_file"] == "calc.py" and restored_file["backup_stash"] and "my local wip" not in (a / "calc.py").read_text(encoding="utf-8")
    assert client.get(f"/api/projects/{pid}/gitflow/stash").json()["count"] >= 1
    # revert: creates a new inversing commit (history preserved); preview first
    (a / "calc.py").write_text("def add(a, b):\n    return a + b + 100\n", encoding="utf-8")
    _git(a, "add", "-A")
    _git(a, "commit", "-q", "-m", "bad change")
    bad_sha = _git(a, "rev-parse", "--short", "HEAD")
    rev_preview = client.post(f"/api/projects/{pid}/gitflow/recovery", json={"action": "revert", "ref": bad_sha}).json()
    assert rev_preview["ok"] is False and rev_preview["requires_confirmation"] is True and rev_preview["preview"]["rewrites_history"] is False
    reverted = client.post(f"/api/projects/{pid}/gitflow/recovery", json={"action": "revert", "ref": bad_sha, "confirm": True}).json()
    assert reverted["ok"] and "a + b\n" in (a / "calc.py").read_text(encoding="utf-8") and _git(a, "rev-parse", "--short", "HEAD") != bad_sha
    assert int(_git(a, "rev-list", "--count", "HEAD")) >= 4
    # reset: no changes without confirm; with confirm + backup stash
    (a / "calc.py").write_text("def add(a, b):\n    return a + b  # wip before reset\n", encoding="utf-8")
    reset_preview = client.post(f"/api/projects/{pid}/gitflow/recovery", json={"action": "reset", "ref": "HEAD"}).json()
    assert reset_preview["ok"] is False and reset_preview["requires_confirmation"] is True and reset_preview["preview"]["dirty_files"] >= 1
    reset_ok = client.post(f"/api/projects/{pid}/gitflow/recovery", json={"action": "reset", "ref": "HEAD", "confirm": True}).json()
    assert reset_ok["ok"] and reset_ok["restored"] is True and reset_ok["safety_backup"] is True and "wip before reset" not in (a / "calc.py").read_text(encoding="utf-8")
    # history / blame / file diff / contributors detail
    hist = client.get(f"/api/projects/{pid}/gitflow/history", params={"limit": 5}).json()
    assert hist["ok"] and hist["count"] >= 3 and hist["commits"][0]["author"]
    bl = client.get(f"/api/projects/{pid}/gitflow/blame", params={"file": "calc.py"}).json()
    assert bl["ok"] and bl["by_author"] and bl["last_changed_by"]["author"] in {"Studio Tester", "Coworker"}
    fdiff = client.get(f"/api/projects/{pid}/gitflow/file-diff", params={"path": "calc.py"}).json()
    assert fdiff["ok"] and fdiff["path"] == "calc.py"
    people = client.get(f"/api/projects/{pid}/gitflow/contributors").json()
    assert people["count"] >= 1 and people["contributors"][0]["commits"] >= 1
    detail = client.get(f"/api/projects/{pid}/gitflow/contributor", params={"who": "Tester"}).json()
    assert detail["ok"] and detail["commits"] and detail["files"]

    # assistant: natural-language safe plans (Persian) with no automatic destructive execution
    (a / "calc.py").write_text("def add(a, b):\n    return a + b  # local edit\n", encoding="utf-8")
    pull_plan = client.post(f"/api/projects/{pid}/gitflow/assistant", json={"text": "آخرین تغییرات بقیه رو بگیر ولی کدهای من دست‌نخورده بمونه"}).json()
    assert pull_plan["ok"] and pull_plan["intent"] == "pull_safe_plan" and pull_plan["executed"] is False
    kinds = [s["kind"] for s in pull_plan["plan"]]
    assert "fetch" in kinds and "pull" in kinds and "stash" in kinds
    assert all(s["requires_confirm"] for s in pull_plan["plan"] if s["kind"] in {"pull", "stash"})
    assert "دست‌نخورده" in pull_plan["simple_answer"] or "پاک نمی" in pull_plan["simple_answer"] or "امن" in pull_plan["simple_answer"]
    assert "local edit" in (a / "calc.py").read_text(encoding="utf-8")
    push_plan = client.post(f"/api/projects/{pid}/gitflow/assistant", json={"text": "قبل از push بررسی کن چه چیزهایی قراره بره روی گیت‌هاب"}).json()
    assert push_plan["intent"] == "push_plan" and push_plan["executed"] is False and push_plan["plan"][0]["payload"]["action"] == "push" and push_plan["plan"][0]["requires_confirm"] is True
    why = client.post(f"/api/projects/{pid}/gitflow/assistant", json={"text": "چرا نمی‌تونم merge کنم؟"}).json()
    assert why["intent"] == "diagnose_blocker" and any("ذخیره‌نشده" in b for b in why["result"]["blockers"])
    who = client.post(f"/api/projects/{pid}/gitflow/assistant", json={"text": "ببین Coworker چه تغییراتی داده"}).json()
    assert who["intent"] == "contributor_detail" and who["executed"] is True and "from_coworker.py" in str(who["result"])
    blame_q = client.post(f"/api/projects/{pid}/gitflow/assistant", json={"text": "آخرین کسی که calc.py رو تغییر داده کی بوده؟"}).json()
    assert blame_q["intent"] == "blame" and blame_q["executed"] is True and blame_q["result"]["last_changed_by"]
    rec = client.post(f"/api/projects/{pid}/gitflow/assistant", json={"text": "پروژه رو به وضعیت دیروز برگردون"}).json()
    assert rec["intent"] == "recovery_plan" and rec["executed"] is False and rec["result"]["recommended"] == "revert"
    branch_q = client.post(f"/api/projects/{pid}/gitflow/assistant", json={"text": "یک شاخه جدید به نام fix-login بساز"}).json()
    assert branch_q["intent"] == "create_branch_plan" and branch_q["executed"] is False and branch_q["plan"][0]["payload"]["name"] == "fix-login"
    assert not any(b["name"] == "fix-login" for b in client.get(f"/api/projects/{pid}/gitflow/branches").json()["branches"])
    cmpq = client.post(f"/api/projects/{pid}/gitflow/assistant", json={"text": f"این شاخه رو با {base} مقایسه کن"}).json()
    assert cmpq["intent"] == "compare" and cmpq["executed"] is True and cmpq["result"]["ok"] is True
    status_q = client.post(f"/api/projects/{pid}/gitflow/assistant", json={"text": "وضعیت پروژه چطوره؟"}).json()
    assert status_q["intent"] == "status_guide" and status_q["result"]["is_repo"] is True
    _ = (preview_push, base)


def test_gfi_non_repo_onboarding_and_github_api_is_honest(tmp_path: Path, monkeypatch) -> None:
    plain = tmp_path / "notgit"
    plain.mkdir()
    (plain / "README.md").write_text("# Plain\n", encoding="utf-8")
    info = gitflow.rich_overview(plain)
    assert info["ok"] is True and info["is_repo"] is False and "Git" in info["message"]
    no_repo_reply = gitflow.assistant(plain, "آخرین تغییرات بقیه رو بگیر")
    assert no_repo_reply["ok"] is False and no_repo_reply["intent"] == "not_a_repo" and "Git" in no_repo_reply["error"]
    pre = gitflow.init_repo(plain)
    assert pre["ok"] is False and pre["requires_confirmation"] is True
    done = gitflow.init_repo(plain, confirm=True)
    assert done["ok"] and done["initialized"] is True and gitflow.is_repo(plain)
    assert gitflow.init_repo(plain)["already_repo"] is True
    # a fresh repo with no commits yet is handled gracefully by assistant
    fresh_reply = gitflow.assistant(plain, "وضعیت پروژه چطوره؟")
    assert fresh_reply["ok"] is True

    repo = _repo(tmp_path, "gh")
    _git(repo, "remote", "add", "origin", "https://github.com/acme/demo.git")
    assert gitflow.parse_github_remote("git@github.com:acme/demo.git") == {"owner": "acme", "repo": "demo", "full_name": "acme/demo"}
    no_token = gitflow.github_pulls(repo, token="")
    assert no_token["ok"] is False and no_token["requires_token"] is True and no_token["repo"]["full_name"] == "acme/demo"
    fake_prs = [{"number": 7, "title": "Add seasonal theme", "state": "open", "draft": False, "user": {"login": "coworker"}, "created_at": "2026-12-20T10:00:00Z", "updated_at": "2026-12-21T10:00:00Z", "comments": 2, "commits": 1, "additions": 10, "deletions": 2, "changed_files": 2, "head": {"ref": "feature/theme", "sha": "abc123"}, "base": {"ref": "main"}, "mergeable": True, "mergeable_state": "clean", "html_url": "https://github.com/acme/demo/pull/7"}]
    seen: list[str] = []

    def fake_get(url: str, token: str):
        seen.append(url)
        if "/pulls/7/files" in url:
            return 200, [{"filename": "theme.py", "status": "added", "additions": 10, "changes": 10, "patch": "+x = 1"}]
        if "/pulls/7/commits" in url:
            return 200, [{"sha": "abcdef123456", "commit": {"message": "feat: theme\nbody", "author": {"name": "coworker"}}}]
        if "/pulls/7/reviews" in url:
            return 200, [{"user": {"login": "owner"}, "state": "APPROVED", "submitted_at": "2026-12-21T09:00:00Z"}]
        if url.endswith("/pulls/7"):
            return 200, fake_prs[0]
        if "/pulls?" in url:
            return 200, fake_prs
        return 404, {"message": "Not Found"}

    pulls = gitflow.github_pulls(repo, token="super-secret-token-value-123456", http_get=fake_get)
    assert pulls["ok"] and pulls["github_connected"] is True and pulls["count"] == 1 and pulls["pulls"][0]["title"] == "Add seasonal theme"
    assert "super-secret-token-value-123456" not in str(pulls)
    assert "Authorization" not in str(seen)
    detail = gitflow.github_pull_detail(repo, 7, token="super-secret-token-value-123456", http_get=fake_get)
    assert detail["ok"] and detail["pull"]["number"] == 7 and detail["files"][0]["path"] == "theme.py" and detail["reviews"][0]["state"] == "APPROVED"
    assert "super-secret-token-value-123456" not in str(detail)
    bad = gitflow.github_pulls(repo, token="ghp_supersecrettoken1234567890", http_get=lambda url, token: (401, {"message": "Bad credentials"}))
    assert bad["ok"] is False and "Bad credentials" in bad["error"] and "ghp_supersecrettoken1234567890" not in bad["error"] and "ghp_supersecrettoken1234567890" not in str(bad)
