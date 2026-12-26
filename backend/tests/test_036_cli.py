from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from studio_backend import cli


def _run(argv: list[str]) -> tuple[int, list[str]]:
    out: list[str] = []
    code = cli.run_cli(argv, out=out)
    return code, out


def _data_dir(tmp_path: Path) -> str:
    return str(tmp_path / "cli-data")


def test_cli_status_projects_and_raw_api_on_isolated_data_dir(tmp_path: Path) -> None:
    project_dir = tmp_path / "demo"
    project_dir.mkdir()
    (project_dir / "README.md").write_text("# demo\n", encoding="utf-8")
    data_dir = _data_dir(tmp_path)

    code, out = _run(["--data-dir", data_dir, "status"])
    assert code == 0, out
    assert any("ok" in line.lower() for line in out), out

    code, out = _run(["--data-dir", data_dir, "projects", "--json"])
    assert code == 0, out
    assert json.loads("\n".join(out)) == []

    payload = json.dumps({"name": "Demo", "path": str(project_dir)})
    code, out = _run(["--data-dir", data_dir, "api", "POST", "/api/projects", "--data", payload, "--json"])
    assert code == 0, out
    project = json.loads("\n".join(out))
    assert project["name"] == "Demo"

    code, out = _run(["--data-dir", data_dir, "projects", "--json"])
    assert code == 0, out
    assert [item["name"] for item in json.loads("\n".join(out))] == ["Demo"]

    code, out = _run(["--data-dir", data_dir, "project", "rename", "Demo", "Renamed", "--json"])
    assert code == 0, out
    assert json.loads("\n".join(out))["name"] == "Renamed"

    code, out = _run(["--data-dir", data_dir, "api", "GET", "/api/projects/prj_missing"])
    assert code == 1, out
    assert any("not found" in line.lower() for line in out), out


def test_cli_chat_waits_for_the_run_and_prints_new_messages(tmp_path: Path) -> None:
    project_dir = tmp_path / "demo"
    project_dir.mkdir()
    (project_dir / "README.md").write_text("# demo\n", encoding="utf-8")
    data_dir = _data_dir(tmp_path)

    code, out = _run(["--data-dir", data_dir, "project", "create", "--name", "Demo", "--path", str(project_dir), "--json"])
    assert code == 0, out
    project = json.loads("\n".join(out))

    code, out = _run(["--data-dir", data_dir, "room", "create", "--project", project["id"], "--name", "Room", "--agents", "agt_karen", "--json"])
    assert code == 0, out
    room = json.loads("\n".join(out))

    code, out = _run(["--data-dir", data_dir, "chat", room["id"], "سلام", "--wait", "60", "--json"])
    assert code == 0, out
    report = json.loads("\n".join(out))
    assert report["run"]["status"] in {"completed", "failed", "waiting_input", "cancelled"}, report
    assert report["messages"], report
    assert any(item["sender_type"] == "agent" for item in report["messages"]), report


def test_cli_events_and_terminal_over_websocket(tmp_path: Path) -> None:
    project_dir = tmp_path / "demo"
    project_dir.mkdir()
    (project_dir / "README.md").write_text("# demo\n", encoding="utf-8")
    server = cli.ServerHandle(tmp_path / "cli-data")
    server.start()
    try:
        client = cli.StudioClient(server.base_url, server.token)
        project = client.request("POST", "/api/projects", {"name": "Demo", "path": str(project_dir)})
        room = client.request("POST", f"/api/projects/{project['id']}/rooms", {"name": "Room", "kind": "team", "agent_ids": ["agt_karen"]})

        collected: list[dict] = []
        worker = threading.Thread(target=lambda: collected.extend(client.ws_events(6)), daemon=True)
        worker.start()
        time.sleep(0.6)
        client.request("POST", f"/api/rooms/{room['id']}/messages", {"content": "سلام"})
        worker.join(timeout=10)
        assert any(event.get("type") == "message.created" for event in collected), collected

        result = client.ws_terminal(project["id"], ["echo hello", "pwd"], timeout=20)
        assert any("hello" in line for line in result["output"]), result
        assert any(str(project_dir) in line for line in result["output"]), result
    finally:
        server.stop()
