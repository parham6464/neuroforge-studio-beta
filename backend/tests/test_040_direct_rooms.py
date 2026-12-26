from __future__ import annotations

from pathlib import Path

from studio_backend.config import Settings
from studio_backend.store import StudioStore


def _two_projects(store: StudioStore, sample_project: Path, tmp_path: Path) -> tuple[dict, dict]:
    other = tmp_path / "second-project"
    other.mkdir()
    (other / "main.py").write_text("print('hi')\n", encoding="utf-8")
    first = store.create_project({"name": "One", "path": str(sample_project)})
    second = store.create_project({"name": "Two", "path": str(other)})
    return first, second


def test_direct_rooms_move_to_the_hidden_project_and_merge(store: StudioStore, settings: Settings, sample_project: Path, tmp_path: Path) -> None:
    first, second = _two_projects(store, sample_project, tmp_path)
    room_one = store.create_room(first["id"], {"name": "Direct: Karen", "kind": "personal", "category": "Direct", "agent_ids": ["agt_karen"]})
    room_two = store.create_room(second["id"], {"name": "Direct: Karen", "kind": "personal", "category": "Direct", "agent_ids": ["agt_karen"]})
    store.post_message(room_one["id"], {"content": "old message", "dispatch": False})
    store.post_message(room_two["id"], {"content": "new message", "dispatch": False})

    restarted = StudioStore(settings)

    rooms = restarted.list_direct_rooms()
    assert len(rooms) == 1, [item["name"] for item in rooms]
    canonical = rooms[0]
    assert canonical["project_id"] not in {first["id"], second["id"]}
    assert canonical["id"] in {room_one["id"], room_two["id"]}, "the newest room is kept and the older one is merged into it"
    contents = [item["content"] for item in restarted.list_messages(canonical["id"], limit=50)]
    assert "old message" in contents and "new message" in contents
    assert sorted(item["name"] for item in restarted.list_projects()) == ["One", "Two"]
    for project in restarted.list_projects():
        assert all(room["category"] != "Direct" for room in restarted.list_rooms(project["id"]))
    assert list(settings.db_path.parent.glob("studio.db.bak-direct-rooms-*")), "the database is backed up before the migration"
    assert restarted.ensure_direct_room("agt_karen")["id"] == canonical["id"]

    again = StudioStore(settings)
    assert len(again.list_direct_rooms()) == 1
    assert len(list(settings.db_path.parent.glob("studio.db.bak-direct-rooms-*"))) == 1, "a second start must not migrate again"


def test_direct_room_is_global_for_every_project(store: StudioStore, sample_project: Path, tmp_path: Path) -> None:
    first, second = _two_projects(store, sample_project, tmp_path)
    room = store.ensure_direct_room("agt_karen", first["id"])
    assert store.ensure_direct_room("agt_karen", second["id"])["id"] == room["id"]
    assert store.ensure_direct_room("agt_karen")["id"] == room["id"]
    assert room["project_id"] not in {first["id"], second["id"]}
    sent = store.agent_message("agt_karen", "hello", first["id"])
    assert sent["room"]["id"] == room["id"]
    assert [item["id"] for item in store.list_direct_rooms()] == [room["id"]]


def test_direct_room_follows_an_agent_rename(store: StudioStore) -> None:
    agent = store.create_agent({"name": "Helper", "role": "Reviewer", "provider_id": "prov-openai", "engine": "openai-compatible", "model": "gpt-4.1-mini"})
    room = store.ensure_direct_room(agent["id"])
    store.update_agent(agent["id"], {"name": "Helper Two"})
    renamed = store.ensure_direct_room(agent["id"])
    assert renamed["id"] == room["id"]
    assert renamed["name"] == "Direct: Helper Two"


def test_direct_rooms_api(client, sample_project: Path) -> None:
    project = client.post("/api/projects", json={"name": "Work", "path": str(sample_project)}).json()
    room = client.post("/api/agents/agt_karen/room", json={"project_id": project["id"]}).json()
    listed = client.get("/api/direct-rooms").json()
    assert [item["id"] for item in listed] == [room["id"]]
    assert room["project_id"] != project["id"]
    assert [item["id"] for item in client.get("/api/projects").json()] == [project["id"]]
    assert all(item["category"] != "Direct" for item in client.get(f"/api/projects/{project['id']}/rooms").json())
