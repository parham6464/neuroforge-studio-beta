from __future__ import annotations

from pathlib import Path

from studio_backend import progress_plan


def _project(client, path: Path, name: str = "Memory Demo") -> str:
    res = client.post("/api/projects", json={"name": name, "path": str(path)})
    assert res.status_code == 200, res.text
    return res.json()["id"]


def _room(client, pid: str) -> dict:
    res = client.post(f"/api/projects/{pid}/rooms", json={"name": "Memory Room", "kind": "team"})
    assert res.status_code == 200, res.text
    return res.json()


def test_progress_plan_labels_memory_tools_as_memory_saved_or_search() -> None:
    # OpenCode MCP tool names (prefixed or bare) and generic memory tools
    for tool in ("neuroforge_record_decision", "record_decision", "record-decision", "memory_add", "memory.add", "add_memory", "save_memory", "remember", "neuroforge_memory", "memory_save"):
        assert progress_plan.memory_tool_kind(tool) == "save", tool
        ev = progress_plan.describe_tool_event(tool, {"title": "Use SQLite for local history", "decision": "Use SQLite"}, "completed", "en")
        assert ev["title"] == "Memory saved: Use SQLite for local history", (tool, ev)
        assert ev["status"] == "done"
        fa = progress_plan.describe_tool_event(tool, {"title": "Use SQLite"}, "completed", "fa")
        assert fa["title"].startswith("ذخیره در حافظه: Use SQLite"), (tool, fa)
    for tool in ("neuroforge_memory_search", "memory_search", "search_memory", "memory_list", "memory.list", "list_memory", "recall_memory", "memory_read", "read_memory"):
        assert progress_plan.memory_tool_kind(tool) == "read", tool
        ev = progress_plan.describe_tool_event(tool, {"query": "sqlite decision"}, "completed", "en")
        assert ev["title"] == "Memory search: sqlite decision", (tool, ev)
        fa = progress_plan.describe_tool_event(tool, {"query": "sqlite"}, "completed", "fa")
        assert fa["title"].startswith("جستجوی حافظه"), (tool, fa)
    # non-memory tools unchanged
    assert progress_plan.memory_tool_kind("read_file") is None
    assert progress_plan.memory_tool_kind("edit") is None
    assert progress_plan.describe_tool_event("read", {"filePath": "src/app.py"}, "completed", "en")["title"] == "Read a file: src/app.py"
    # failed status still maps
    ev = progress_plan.describe_tool_event("neuroforge_record_decision", {"title": "X"}, "error", "en")
    assert ev["status"] == "failed" and ev["title"] == "Memory saved: X"


def test_memory_overview_and_neuroforge_memory_endpoints(client, tmp_path: Path) -> None:
    proj_dir = tmp_path / "memproj"
    (proj_dir / ".neuroforge" / "memory" / "decisions").mkdir(parents=True)
    (proj_dir / ".neuroforge" / "memory" / "notes").mkdir(parents=True)
    (proj_dir / ".neuroforge" / "memory" / "decisions" / "0001-use-sqlite.md").write_text(
        '---\nid: ADR-0001\ntype: decision\ntitle: "Use SQLite for local history"\ndate: 2026-01-02T10:00:00Z\nstatus: active\n---\n# Use SQLite for local history\n\nWe store chat history in SQLite because it is embedded and transactional.\n', encoding="utf-8",
    )
    (proj_dir / ".neuroforge" / "memory" / "notes" / "20260103T120000Z-ui-note.md").write_text(
        '---\nid: notes-20260103T120000Z\ntype: note\ntitle: "UI spacing rule"\ndate: 2026-01-03T12:00:00Z\n---\n# UI spacing rule\n\nKeep 8px spacing on compact toolbars.\n', encoding="utf-8",
    )
    pid = _project(client, proj_dir, "Memory Demo")
    # Studio vault entry
    res = client.post(f"/api/projects/{pid}/memory", json={"kind": "decision", "title": "Vault-only entry", "content": "Kept in Studio DB"})
    assert res.status_code == 200, res.text

    nf = client.get(f"/api/projects/{pid}/memory/neuroforge").json()
    assert nf["ok"] is True and nf["count"] == 2
    kinds = {item["id"]: item["kind"] for item in nf["items"]}
    assert kinds["ADR-0001"] == "decisions" and "notes" in kinds.values()
    adr = next(item for item in nf["items"] if item["id"] == "ADR-0001")
    assert adr["title"] == "Use SQLite for local history" and "transactional" in adr["body"] and adr["date"].startswith("2026-01-02")
    assert adr["relative"] == "decisions/0001-use-sqlite.md" and adr["source"] == "neuroforge"

    # search filter (all terms must match)
    found = client.get(f"/api/projects/{pid}/memory/neuroforge", params={"q": "sqlite transactional"}).json()
    assert found["count"] == 1 and found["items"][0]["id"] == "ADR-0001"
    none = client.get(f"/api/projects/{pid}/memory/neuroforge", params={"q": "kubernetes"}).json()
    assert none["count"] == 0 and none["items"] == []

    # overview scoped to project: studio + neuroforge together
    ov = client.get("/api/memory/overview", params={"project_id": pid}).json()
    assert ov["ok"] is True and ov["counts"] == {"studio": 1, "neuroforge": 2, "total": 3}
    assert ov["studio"][0]["title"] == "Vault-only entry" and ov["studio"][0]["project_name"] == "Memory Demo"
    assert {d["id"] for d in ov["neuroforge"]} == {"ADR-0001", "notes-20260103T120000Z"}
    assert all(d["project_id"] == pid and d["project_name"] == "Memory Demo" for d in ov["neuroforge"])
    # global overview (no project filter) includes the same entries
    ov_all = client.get("/api/memory/overview").json()
    assert ov_all["ok"] is True and ov_all["counts"]["neuroforge"] >= 2 and ov_all["counts"]["studio"] >= 1
    # query filter across both sources
    filtered = client.get("/api/memory/overview", params={"project_id": pid, "q": "sqlite"}).json()
    assert filtered["counts"]["neuroforge"] == 1 and filtered["counts"]["studio"] == 0
    filtered2 = client.get("/api/memory/overview", params={"project_id": pid, "q": "vault-only"}).json()
    assert filtered2["counts"]["studio"] == 1 and filtered2["counts"]["neuroforge"] == 0
    # project without .neuroforge memory → empty list, no error
    empty_dir = tmp_path / "emptyproj"
    empty_dir.mkdir()
    pid2 = _project(client, empty_dir, "Empty")
    assert client.get(f"/api/projects/{pid2}/memory/neuroforge").json()["count"] == 0
    ov2 = client.get("/api/memory/overview", params={"project_id": pid2}).json()
    assert ov2["counts"]["neuroforge"] == 0 and ov2["counts"]["total"] == 0


def test_cli_progress_posts_visible_memory_saved_message_once(client, tmp_path: Path) -> None:
    proj = tmp_path / "chatproj"
    proj.mkdir()
    pid = _project(client, proj, "Chat Memory")
    room = _room(client, pid)
    from studio_backend.store import KAREN_ID
    store = client.app.state.store

    state = {"room_id": room["id"], "agent_id": KAREN_ID, "agent_name": "Karen", "language": "fa", "activities": {}}
    tool_state = {"status": "completed", "input": {"title": "Use Redis for caching", "content": "Cache project metadata with a 5 min TTL"}, "output": "ADR-0004 created: Use Redis for caching"}

    # non-final statuses do not post yet
    store._record_memory_progress("run_x", None, state, "neuroforge_record_decision", tool_state, "pending", "call_1", "fa")
    assert not [m for m in store.list_messages(room["id"]) if (m.get("artifact") or {}).get("action") == "memory-saved"]
    # completed → visible Persian "memory saved" activity message
    store._record_memory_progress("run_x", None, state, "neuroforge_record_decision", tool_state, "completed", "call_1", "fa")
    msgs = [m for m in store.list_messages(room["id"]) if (m.get("artifact") or {}).get("action") == "memory-saved"]
    assert len(msgs) == 1
    msg = msgs[0]
    assert "حافظه ذخیره شد" in msg["content"] and "Use Redis for caching" in msg["content"]
    ev = msg["artifact"]["evidence"]
    assert ev["tool"] == "neuroforge_record_decision" and ev["kind"] == "save" and ev["title"] == "Use Redis for caching" and ev["run_id"] == "run_x"
    assert msg["artifact"]["ok"] is True and msg["sender_id"] == KAREN_ID
    # duplicate event for the same call id is ignored
    store._record_memory_progress("run_x", None, state, "neuroforge_record_decision", tool_state, "completed", "call_1", "fa")
    assert len([m for m in store.list_messages(room["id"]) if (m.get("artifact") or {}).get("action") == "memory-saved"]) == 1

    # English text and memory search (read) kind
    state2 = {"room_id": room["id"], "agent_id": KAREN_ID, "agent_name": "Karen", "language": "en", "activities": {}}
    store._record_memory_progress("run_x", None, state2, "neuroforge_memory_search", {"input": {"query": "caching"}, "output": "2 results found"}, "completed", "call_2", "en")
    msgs2 = [m for m in store.list_messages(room["id"]) if (m.get("artifact") or {}).get("action") == "memory-searched"]
    assert len(msgs2) == 1 and msgs2[0]["content"].startswith("🧠 Memory checked: caching") and "2 results found" in msgs2[0]["content"]
    # English save message
    state3 = {"room_id": room["id"], "agent_id": KAREN_ID, "agent_name": "Karen", "language": "en", "activities": {}}
    store._record_memory_progress("run_x", None, state3, "memory.add", {"input": {"title": "Dark mode contrast"}, "output": "saved"}, "completed", "call_3", "en")
    msgs3 = [m for m in store.list_messages(room["id"]) if (m.get("artifact") or {}).get("action") == "memory-saved" and "Dark mode contrast" in m["content"]]
    assert len(msgs3) == 1 and msgs3[0]["content"].startswith("🧠 Memory saved: Dark mode contrast")
    # failure → memory-failed
    state4 = {"room_id": room["id"], "agent_id": KAREN_ID, "agent_name": "Karen", "language": "en", "activities": {}}
    store._record_memory_progress("run_x", None, state4, "neuroforge_record_decision", {"input": {"title": "Broken"}, "error": "disk full"}, "error", "call_4", "en")
    msgs4 = [m for m in store.list_messages(room["id"]) if (m.get("artifact") or {}).get("action") == "memory-failed"]
    assert len(msgs4) == 1 and msgs4[0]["artifact"]["ok"] is False and "disk full" in msgs4[0]["content"]
    # non-memory tools never post
    before = len(store.list_messages(room["id"]))
    store._record_memory_progress("run_x", None, state4, "read_file", {"input": {"path": "a.py"}}, "completed", "call_5", "en")
    assert len(store.list_messages(room["id"])) == before
