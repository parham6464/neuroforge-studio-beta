from __future__ import annotations

import base64
import json
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from studio_backend import context_optimizer as ctxopt
from studio_backend import integrations as integration_hub
from studio_backend import remote as remote_mod
from studio_backend import retry as retry_mod
from studio_backend import vault


def _wait_for(predicate: Callable[[], Any], timeout: float = 40.0, interval: float = 0.15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    return None


class MockServer:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.router: Callable[[str, str, dict[str, str], Any], tuple[int, Any]] = self._default_router
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                return

            def _handle(self, method: str) -> None:
                length = int(self.headers.get("Content-Length", "0") or 0)
                raw = self.rfile.read(length) if length else b""
                try:
                    body = json.loads(raw.decode("utf-8")) if raw else None
                except Exception:
                    body = raw.decode("utf-8", "replace")
                headers = {key.lower(): value for key, value in self.headers.items()}
                outer.requests.append({"method": method, "path": self.path, "headers": headers, "body": body})
                path_only = self.path.split("?", 1)[0]
                try:
                    status, payload = outer.router(method, path_only, headers, body)
                except Exception as exc:  # pragma: no cover - test aid
                    status, payload = 500, {"error": f"{type(exc).__name__}: {exc}"}
                if isinstance(payload, bytes):
                    encoded = payload
                    content_type = "application/octet-stream"
                else:
                    encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                    content_type = "application/json"
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)

            def do_GET(self):
                self._handle("GET")

            def do_POST(self):
                self._handle("POST")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.root_url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.base_url = f"{self.root_url}/v1"

    @staticmethod
    def _default_router(method: str, path: str, _headers: dict[str, str], body: Any) -> tuple[int, Any]:
        if path.endswith("/models"):
            return 200, {"data": [{"id": "mock-coder"}, {"id": "mock-reviewer"}]}
        if path.endswith("/chat/completions"):
            return 200, {"model": (body or {}).get("model", "mock-coder"), "choices": [{"message": {"role": "assistant", "content": "Mock model reply."}}], "usage": {"prompt_tokens": 11, "completion_tokens": 7}}
        return 404, {"error": "not found"}

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture()
def mock_server():
    server = MockServer()
    try:
        yield server
    finally:
        server.close()


def _connect(client, mock_server: MockServer, *, name: str = "Mock Model", base_url: str | None = None, key: str = "test-key-value", model: str = "mock-coder") -> tuple[dict, dict]:
    connected = client.post("/api/providers/connect", json={"name": name, "kind": "openai-compatible", "base_url": base_url or mock_server.base_url, "api_key": key})
    assert connected.status_code == 200, connected.text
    provider = connected.json()["provider"]
    agent = client.post("/api/agents", json={"name": f"{name} Agent", "provider_id": provider["id"], "engine": "openai-compatible", "model": model, "role": "Developer"}).json()
    return provider, agent


def _capture_events(store):
    events: list[tuple[str, dict[str, Any]]] = []
    original = store.emit

    def emit(event_type: str, payload: dict[str, Any]) -> None:
        events.append((event_type, payload))
        original(event_type, payload)

    store.emit = emit
    return events, lambda: setattr(store, "emit", original)


def _karen_room(store, project_id: str) -> dict[str, Any]:
    return store.create_room(project_id, {"name": "Karen", "kind": "personal", "agent_ids": ["agt_karen"], "auto_dispatch": True})


def _karen_say(store, room_id: str, text: str):
    message = store.post_message(room_id, {"content": text, "recipient_id": "agt_karen", "dispatch": False})
    return store.dispatch_message(message["id"])


# --------------------------------------------------------------- super agent
def test_karen_super_agent_projects_files_agents_and_guard(store, sample_project: Path, tmp_path: Path) -> None:
    store.set_setting("workspace_root", str(tmp_path / "karen-workspace"))
    project = store.create_project({"name": "Sample", "path": str(sample_project)})
    room = _karen_room(store, project["id"])

    greeting = _karen_say(store, room["id"], "سلام کارن")
    assert greeting[0]["content"].startswith("سلام!")
    assert greeting[0]["artifact"]["evidence"]["karen"] is True
    assert greeting[0]["artifact"]["evidence"]["intent"] == "greeting"

    created = _karen_say(store, room["id"], "یک فایل notes.md بساز و بنویس: سلام دنیا")
    assert created[0]["artifact"]["ok"] is True
    assert (sample_project / "notes.md").read_text(encoding="utf-8") == "سلام دنیا"
    assert created[0]["attachments"] and created[0]["attachments"][0]["name"] == "notes.md"
    assert created[0]["artifact"]["evidence"]["actions"][0]["action"] == "file.write"

    escaped = _karen_say(store, room["id"], "یک فایل ../escape.txt بساز و بنویس: bad")
    assert escaped[0]["artifact"]["ok"] is False
    assert not (sample_project.parent / "escape.txt").exists()
    assert "خارج" in escaped[0]["content"]

    new_agent = _karen_say(store, room["id"], "یک ایجنت بساز به اسم Tester با نقش تست")
    assert new_agent[0]["artifact"]["ok"] is True
    tester = next(agent for agent in store.list_agents() if agent["name"] == "Tester")
    assert tester["role"] == "Tester"
    assert tester["neuroforge_assisted"] is True
    assert tester["config"]["created_by"] == "karen"

    from studio_backend.store import KAREN_ID

    new_project_reply = _karen_say(store, room["id"], "یک پروژه جدید بساز به اسم Alpha")
    assert new_project_reply[0]["artifact"]["ok"] is True, new_project_reply[0]["content"]
    alpha = next(item for item in store.list_projects() if item["name"] == "Alpha")
    expected_path = (tmp_path / "karen-workspace" / "Alpha").resolve()
    assert Path(alpha["path"]) == expected_path and expected_path.is_dir()
    assert any(item["name"] == "startup" for item in store.list_rooms(alpha["id"]))

    overview = _karen_say(store, room["id"], "وضعیت ایجنت‌های پروژه Sample را بگو")
    assert overview[0]["artifact"]["ok"] is True
    assert "Sample" in overview[0]["content"]
    assert "NeuroForge Core" not in overview[0]["content"]
    assert "Tester" in overview[0]["content"]

    listed = _karen_say(store, room["id"], "فایل‌های پروژه Sample را نشان بده")
    assert "notes.md" in listed[0]["content"] and "calc.py" in listed[0]["content"]

    brain = store._get_agent(KAREN_ID)
    assert brain["super_agent"] is True and brain["neuroforge_assisted"] is True
    run = store.list_runs(room_id=room["id"])[0]
    assert run["tasks"] and all(0 <= task["progress"] <= 100 for task in run["tasks"])
    summary = store.usage_summary()
    assert summary["total_tokens"] >= 0


def test_karen_asks_question_and_resumes_after_answer(store, sample_project: Path) -> None:
    project = store.create_project({"name": "Sample", "path": str(sample_project)})
    room = _karen_room(store, project["id"])
    replies = _karen_say(store, room["id"], "یک فایل بساز")
    reply = replies[0]
    assert reply["artifact"]["ok"] is True
    interactions = reply["artifact"]["evidence"].get("interactions") or []
    assert len(interactions) == 1 and interactions[0]["kind"] == "question"
    waiting_run = store.list_runs(room_id=room["id"])[0]
    assert waiting_run["status"] == "waiting_input"
    assert any(task["title"].startswith("Waiting for your input") and task["status"] == "in_progress" for task in waiting_run["tasks"])

    response = store.respond_interaction(interactions[0]["id"], response="notes/todo.md")
    assert response["interaction"]["status"] == "answered"
    assert response["continuation_queued"] is True
    done = _wait_for(lambda: (sample_project / "notes" / "todo.md").is_file())
    assert done is True
    latest = _wait_for(lambda: next((run for run in store.list_runs(room_id=room["id"]) if run["id"] != waiting_run["id"] and run["status"] == "completed"), None))
    assert latest is not None
    # The original waiting run was resolved when the user answered.
    assert store.get_run(waiting_run["id"])["status"] == "completed"


# ----------------------------------------------- retries, usage, mandatory NF
def test_model_retries_usage_context_and_mandatory_neuroforge(client, mock_server: MockServer, sample_project: Path) -> None:
    store = client.app.state.store
    store.retry_policy = retry_mod.RetryPolicy(max_retries=3, base_delay=0.01, max_delay=0.02, deadline_seconds=5)
    calls = {"chat": 0}

    def router(method: str, path: str, _headers: dict[str, str], body: Any):
        if path.endswith("/models"):
            return 200, {"data": [{"id": "mock-coder"}]}
        if path.endswith("/chat/completions"):
            calls["chat"] += 1
            if calls["chat"] <= 2:
                return 503, {"error": "temporary overload"}
            return 200, {"model": "mock-coder", "choices": [{"message": {"role": "assistant", "content": "Stable answer after retries"}}], "usage": {"prompt_tokens": 123, "completion_tokens": 45, "prompt_cache_hit_tokens": 33}}
        return 404, {"error": "not found"}

    mock_server.router = router
    provider, agent = _connect(client, mock_server, name="Flaky Mock", key="dummy-flaky-key-value")
    project = client.post("/api/projects", json={"name": "Sample", "path": str(sample_project)}).json()
    room = client.post(f"/api/projects/{project['id']}/rooms", json={"name": "Retry room", "kind": "team", "agent_ids": [agent["id"]]}).json()
    events, restore = _capture_events(store)
    try:
        posted = client.post(f"/api/rooms/{room['id']}/messages", json={"content": "Explain the transaction state in calc.py", "recipient_id": agent["id"], "dispatch": False}).json()
        replies = store.dispatch_message(posted["id"])
    finally:
        restore()
    reply = replies[0]
    assert reply["artifact"]["ok"] is True
    assert reply["content"] == "Stable answer after retries"
    evidence = reply["artifact"]["evidence"]
    assert evidence["attempts"] == 3
    assert evidence["neuroforge_assisted"] is True
    assert evidence["neuroforge_advisory"]["ok"] is True
    assert evidence["context_metrics"]["tokens_estimate"] > 0
    assert evidence["usage"]["prompt_tokens"] == 123
    retry_events = [payload for event_type, payload in events if event_type == "agent.retry"]
    assert len(retry_events) == 2
    assert [item["attempt"] for item in retry_events] == [1, 2]
    assert retry_events[0]["max_retries"] == 3
    chat_requests = [item for item in mock_server.requests if item["path"].endswith("/chat/completions")]
    assert len(chat_requests) == 3
    system_prompt = chat_requests[-1]["body"]["messages"][0]["content"]
    user_prompt = chat_requests[-1]["body"]["messages"][1]["content"]
    assert "NeuroForge advisory analysis is mandatory" in system_prompt
    assert "[NeuroForge plan advisory" in user_prompt
    assert "Teammates in this room" in system_prompt
    run = store.list_runs(room_id=room["id"])[0]
    assert run["status"] == "completed" and run["progress"] == 100
    assert run["meta"]["retries"] == 2
    usage = client.get("/api/usage", params={"provider_id": provider["id"]}).json()
    assert usage["input_tokens"] == 123 and usage["output_tokens"] == 45 and usage["cached_tokens"] == 33
    assert usage["providers"][0]["requests"] == 1
    context = client.get("/api/context/usage", params={"room_id": room["id"], "provider_id": provider["id"]}).json()
    assert context["used_tokens"] > 0 and context["context_window"] >= 128000
    assert context["usage"]["total_tokens"] == 168 and context["selection"]["messages_included"] >= 1
    assert "dummy-flaky-key-value" not in settings_db_text(store)


def settings_db_text(store) -> str:
    return store.settings.db_path.read_bytes().decode("utf-8", "ignore")


def test_model_retry_exhaustion_stops_cleanly(client, mock_server: MockServer, sample_project: Path) -> None:
    store = client.app.state.store
    store.retry_policy = retry_mod.RetryPolicy(max_retries=2, base_delay=0.0, max_delay=0.0, deadline_seconds=5)

    def router(method: str, path: str, _headers: dict[str, str], _body: Any):
        if path.endswith("/models"):
            return 200, {"data": [{"id": "mock-coder"}]}
        if path.endswith("/chat/completions"):
            return 500, {"error": "provider down"}
        return 404, {"error": "not found"}

    mock_server.router = router
    _, agent = _connect(client, mock_server, name="Dead Mock")
    project = client.post("/api/projects", json={"name": "Sample", "path": str(sample_project)}).json()
    room = client.post(f"/api/projects/{project['id']}/rooms", json={"name": "Dead room", "kind": "team", "agent_ids": [agent["id"]]}).json()
    events, restore = _capture_events(store)
    try:
        posted = client.post(f"/api/rooms/{room['id']}/messages", json={"content": "Plan the fix", "recipient_id": agent["id"], "dispatch": False}).json()
        replies = store.dispatch_message(posted["id"])
    finally:
        restore()
    reply = replies[0]
    assert reply["artifact"]["ok"] is False
    assert "failed after 3 attempt(s)" in reply["artifact"]["evidence"]["raw_error"]
    assert "continue" in reply["content"].lower()
    assert "failed after" not in reply["content"]
    assert reply["artifact"]["evidence"]["attempts"] == 3
    assert sum(1 for event_type, _payload in events if event_type == "agent.retry") == 2
    run = store.list_runs(room_id=room["id"])[0]
    assert run["status"] == "failed"
    failed_task = next(task for task in run["tasks"] if task["status"] == "failed")
    assert "attempts=3" in failed_task["detail"]
    # The default policy is 30 retries inside a 10 minute window.
    default_policy = retry_mod.RetryPolicy()
    assert default_policy.max_retries == 30 and default_policy.deadline_seconds == 600
    assert sum(default_policy.delay_for(index) for index in range(1, 31)) == 531


# ------------------------------------------- peers, human questions & approval
def test_peer_directives_and_human_in_the_loop_approval(client, mock_server: MockServer, sample_project: Path) -> None:
    store = client.app.state.store
    state = {"chat": 0}

    def router(method: str, path: str, _headers: dict[str, str], body: Any):
        if path.endswith("/models"):
            return 200, {"data": [{"id": "mock-coder"}]}
        if path.endswith("/chat/completions"):
            state["chat"] += 1
            if state["chat"] == 1:
                text = (
                    "I reviewed the request.\n"
                    "[[to:NeuroForge Reviewer]] Please verify this security concern.\n"
                    "[[ask: Which version should I target?]]\n"
                    "[[run: Write-Output 'approved-command-ok']]"
                )
            else:
                text = "Continuing after your answer."
            return 200, {"choices": [{"message": {"role": "assistant", "content": text}}], "usage": {"prompt_tokens": 20, "completion_tokens": 10}}
        return 404, {"error": "not found"}

    mock_server.router = router
    _, agent = _connect(client, mock_server, name="Alpha Model")
    project = client.post("/api/projects", json={"name": "Sample", "path": str(sample_project)}).json()
    room = client.post(f"/api/projects/{project['id']}/rooms", json={"name": "Collab room", "kind": "team", "agent_ids": [agent["id"], "agt_reviewer"]}).json()
    posted = client.post(f"/api/rooms/{room['id']}/messages", json={"content": "Review the release plan.", "recipient_id": agent["id"], "dispatch": False}).json()
    replies = store.dispatch_message(posted["id"])
    assert replies[0]["sender_id"] == agent["id"]
    assert "[[to:" not in replies[0]["content"] and "[[ask:" not in replies[0]["content"] and "[[run:" not in replies[0]["content"]
    evidence = replies[0]["artifact"]["evidence"]
    interaction_ids = {item["kind"]: item["id"] for item in evidence["interactions"]}
    assert set(interaction_ids) == {"question", "approval"}

    # The peer directive caused a real agent-to-agent message and a real Reviewer turn.
    peer_out = next(item for item in replies if item.get("kind") == "peer_message" and item["sender_id"] == agent["id"])
    peer_back = next(item for item in replies if item.get("kind") == "peer_message" and item["sender_id"] == "agt_reviewer")
    assert peer_out["recipient_id"] == "agt_reviewer"
    assert peer_back["recipient_id"] == agent["id"] and peer_back["artifact"]["ok"] is True
    assert "security scan" in peer_back["content"].lower()
    waiting_run = store.list_runs(room_id=room["id"])[0]
    assert waiting_run["status"] == "waiting_input"

    # Approve the terminal command: it really runs and the result is posted.
    approval = store.respond_interaction(interaction_ids["approval"], decision="approve")
    assert approval["interaction"]["status"] == "approved"
    assert approval["continuation_queued"] is True
    assert "approved-command-ok" in approval["message"]["content"]
    continued = _wait_for(lambda: next((item for item in store.list_messages(room["id"]) if item["content"] == "Continuing after your answer."), None))
    assert continued is not None

    # Answer the question: the run resumes with the user's answer.
    answer = store.respond_interaction(interaction_ids["question"], response="v2")
    assert answer["interaction"]["status"] == "answered"
    assert answer["message"]["content"] == "v2"
    assert answer["continuation_queued"] is True
    answered_runs = _wait_for(lambda: next((run for run in store.list_runs(room_id=room["id"]) if run["trigger_message_id"] == answer["message"]["id"] and run["status"] == "completed"), None))
    assert answered_runs is not None
    second = _wait_for(lambda: [item for item in store.list_messages(room["id"]) if item["content"] == "Continuing after your answer." and item["id"] != continued["id"]])
    assert second


# --------------------------------------------------------------- attachments
def test_attachments_any_file_type_upload_render_and_prompt(client, mock_server: MockServer, sample_project: Path) -> None:
    store = client.app.state.store
    store.retry_policy = retry_mod.RetryPolicy(max_retries=1, base_delay=0.0, max_delay=0.0, deadline_seconds=5)
    _, agent = _connect(client, mock_server, name="Attachment Model")
    project = client.post("/api/projects", json={"name": "Sample", "path": str(sample_project)}).json()
    room = client.post(f"/api/projects/{project['id']}/rooms", json={"name": "Files room", "kind": "team", "agent_ids": [agent["id"]]}).json()

    text_upload = client.post(f"/api/rooms/{room['id']}/attachments", files={"file": ("notes.txt", "Attachment body سلام".encode(), "text/plain")})
    assert text_upload.status_code == 200
    text_record = text_upload.json()
    assert text_record["kind"] == "file" and text_record["url"].startswith("/api/attachments/")
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    image_upload = client.post(f"/api/rooms/{room['id']}/attachments", files={"file": ("diagram.png", png_bytes, "image/png")})
    assert image_upload.status_code == 200
    image_record = image_upload.json()
    assert image_record["kind"] == "image"
    audio_upload = client.post(f"/api/rooms/{room['id']}/attachments", files={"file": ("voice.wav", b"RIFFfake-audio", "audio/wav")})
    assert audio_upload.json()["kind"] == "audio"
    pdf_upload = client.post(f"/api/rooms/{room['id']}/attachments", files={"file": ("brief.pdf", b"%PDF-1.4 fake", "application/pdf")})
    assert pdf_upload.json()["kind"] == "pdf"
    empty_upload = client.post(f"/api/rooms/{room['id']}/attachments", files={"file": ("empty.txt", b"", "text/plain")})
    assert empty_upload.status_code == 400

    attachment_ids = [text_record["id"], image_record["id"], audio_upload.json()["id"], pdf_upload.json()["id"]]
    posted = client.post(f"/api/rooms/{room['id']}/messages", json={"content": "Use the attached files.", "recipient_id": agent["id"], "dispatch": False, "attachment_ids": attachment_ids})
    assert posted.status_code == 200
    message = posted.json()
    assert len(message["attachments"]) == 4
    kinds = {item["kind"] for item in message["attachments"]}
    assert kinds == {"file", "image", "audio", "pdf"}
    fetched = client.get(text_record["url"])
    assert fetched.status_code == 200 and fetched.content.decode("utf-8") == "Attachment body سلام"
    download = client.get(text_record["url"], params={"download": 1})
    assert "attachment" in download.headers.get("content-disposition", "").lower()
    assert client.get(image_record["url"]).content == png_bytes

    replies = store.dispatch_message(message["id"])
    reply = replies[0]
    assert reply["artifact"]["ok"] is True
    assert reply["artifact"]["evidence"]["context_metrics"]["attachments_included"] == 4
    chat = [item for item in mock_server.requests if item["path"].endswith("/chat/completions")][-1]
    prompt = chat["body"]["messages"][1]["content"]
    assert "notes.txt" in prompt and "Attachment body سلام" in prompt
    assert "diagram.png" in prompt and "voice.wav" in prompt and "brief.pdf" in prompt
    assert "image/png" in prompt and "audio/wav" in prompt and "application/pdf" in prompt


# --------------------------------------------------------------- integrations
def test_integration_connectors_with_mock_apis_and_vault(client, mock_server: MockServer) -> None:
    def router(method: str, path: str, headers: dict[str, str], body: Any):
        if path.endswith("/getMe"):
            return 200, {"ok": True, "result": {"id": 1, "username": "mock_bot"}}
        if path.endswith("/sendMessage"):
            return 200, {"ok": True, "result": {"message_id": 42}}
        if path == "/users/@me":
            return 200, {"id": "bot-1", "username": "MockBot"}
        if path == "/users/@me/guilds":
            return 200, [{"id": "g1", "name": "Mock Guild"}]
        if path == "/v2/userinfo":
            return 200, {"sub": "li-1", "name": "Mock User"}
        if path == "/rest/posts":
            return 201, {"id": "urn:li:share:1"}
        if path.endswith("/1789") and method == "GET":
            return 200, {"id": "1789", "username": "ig_demo"}
        if path.endswith("/1789/media") and method == "POST":
            return 200, {"id": "creation-1"}
        if path.endswith("/1789/media_publish") and method == "POST":
            return 200, {"id": "media-1"}
        if path == "/execute/StatsBar/get_stats":
            return 200, {"status": 1, "data": {"ok": 1}}
        if path == "/execute/DomainInfo/list_domains":
            return 200, {"status": 1, "data": [{"domain": "example.test"}]}
        return 404, {"error": "not found", "path": path}

    mock_server.router = router
    root = mock_server.root_url

    telegram = client.post("/api/connectors", json={"name": "Telegram Test", "kind": "telegram", "token": "dummy-telegram-token", "base_url": root})
    assert telegram.status_code == 200, telegram.text
    tg = telegram.json()
    assert "dummy-telegram-token" not in telegram.text
    assert "dummy-telegram-token" not in settings_db_text(client.app.state.store)
    tested = client.post(f"/api/connectors/{tg['id']}/test").json()
    assert tested["result"]["ok"] is True and tested["integration"]["status"] == "available"
    sent = client.post(f"/api/connectors/{tg['id']}/action", json={"action": "send_message", "params": {"chat_id": "12345", "text": "سلام تست"}}).json()
    assert sent["ok"] is True and sent["status"] == 200
    send_request = next(item for item in mock_server.requests if item["path"].endswith("/sendMessage"))
    assert send_request["path"] == "/botdummy-telegram-token/sendMessage"
    assert send_request["body"]["chat_id"] == "12345" and send_request["body"]["text"] == "سلام تست"

    discord = client.post("/api/connectors", json={"name": "Discord Test", "kind": "discord", "token": "dummy-discord-token", "base_url": root}).json()
    assert client.post(f"/api/connectors/{discord['id']}/test").json()["result"]["ok"] is True
    guilds = client.post(f"/api/connectors/{discord['id']}/action", json={"action": "list_guilds", "params": {}}).json()
    assert guilds["ok"] is True and guilds["data"][0]["name"] == "Mock Guild"
    discord_request = next(item for item in mock_server.requests if item["path"] == "/users/@me/guilds")
    assert discord_request["headers"]["authorization"] == "Bot dummy-discord-token"

    linkedin = client.post("/api/connectors", json={"name": "LinkedIn Test", "kind": "linkedin", "token": "dummy-linkedin-token", "base_url": root}).json()
    assert client.post(f"/api/connectors/{linkedin['id']}/test").json()["result"]["ok"] is True
    post = client.post(f"/api/connectors/{linkedin['id']}/action", json={"action": "create_post", "params": {"author_urn": "urn:li:person:mock", "text": "Hello from Studio"}}).json()
    assert post["ok"] is True and post["status"] == 201
    li_request = next(item for item in mock_server.requests if item["path"] == "/rest/posts")
    assert li_request["headers"]["linkedin-version"] and li_request["body"]["commentary"] == "Hello from Studio"

    instagram = client.post("/api/connectors", json={"name": "Instagram Test", "kind": "instagram", "token": "dummy-instagram-token", "ig_user_id": "1789", "base_url": root}).json()
    assert client.post(f"/api/connectors/{instagram['id']}/test").json()["result"]["ok"] is True
    published = client.post(f"/api/connectors/{instagram['id']}/action", json={"action": "publish_image", "params": {"image_url": "https://example.test/pic.jpg", "caption": "Mock post"}}).json()
    assert published["ok"] is True and published["data"]["id"] == "media-1"
    assert any(item["path"].endswith("/1789/media_publish") for item in mock_server.requests)

    cpanel = client.post("/api/connectors", json={"name": "cPanel Test", "kind": "cpanel", "host": root, "port": "", "username": "cpuser", "token": "dummy-cpanel-token"}).json()
    cp_test = client.post(f"/api/connectors/{cpanel['id']}/test").json()
    assert cp_test["result"]["ok"] is True, cp_test
    domains = client.post(f"/api/connectors/{cpanel['id']}/action", json={"action": "list_domains", "params": {}}).json()
    assert domains["ok"] is True and domains["data"]["data"][0]["domain"] == "example.test"
    cp_request = next(item for item in mock_server.requests if item["path"] == "/execute/StatsBar/get_stats")
    decoded = base64.b64decode(cp_request["headers"]["authorization"].split(" ", 1)[1]).decode("utf-8")
    assert decoded == "cpuser:dummy-cpanel-token"
    assert "dummy-cpanel-token" not in settings_db_text(client.app.state.store)

    ssh = client.post("/api/connectors", json={"name": "SSH Test", "kind": "ssh", "host": "127.0.0.1", "port": "1", "username": "tester"}).json()
    ssh_result = client.post(f"/api/connectors/{ssh['id']}/action", json={"action": "test", "params": {}}).json()
    assert ssh_result["ok"] is False and "password" in ssh_result["error"].lower()

    # Catalog, update, unknown action and deletion.
    catalog = client.get("/api/connectors").json()
    assert {"telegram", "discord", "linkedin", "instagram", "cpanel", "ssh"}.issubset(set(catalog["kinds"]))
    bad = client.post(f"/api/connectors/{tg['id']}/action", json={"action": "delete_everything", "params": {}})
    assert bad.status_code == 400
    updated = client.patch(f"/api/connectors/{tg['id']}", json={"name": "Telegram Renamed"})
    assert updated.json()["name"] == "Telegram Renamed"
    deleted = client.delete(f"/api/connectors/{tg['id']}")
    assert deleted.status_code == 200
    assert vault.has_secret(integration_hub.secret_target(tg["id"], "token")) is False


# ---------------------------------------------------------------------- mobile
def test_mobile_pairing_crypto_qr_and_remote_chat(client, sample_project: Path) -> None:
    store = client.app.state.store
    project = client.post("/api/projects", json={"name": "Sample", "path": str(sample_project)}).json()
    store.retry_policy = retry_mod.RetryPolicy(max_retries=1, base_delay=0.0, max_delay=0.0, deadline_seconds=5)

    initial = client.get("/api/mobile").json()
    assert initial["pairing"]["id"].startswith("pair_")
    # A published PWA URL is preconfigured for a fresh install.
    assert initial["setup_required"] is False and initial["pair_url"].startswith("https://")
    configured = client.put("/api/mobile/public-url", json={"url": "https://mobile.example.test/app/"}).json()
    assert configured["setup_required"] is False
    assert configured["pair_url"].startswith("https://mobile.example.test/app/#pair=")
    assert "<svg" in configured["qr_svg"]
    bundle = json.loads(remote_mod.unb64u(configured["pair_url"].split("#pair=", 1)[1]).decode("utf-8"))
    pairing_id = bundle["pair"]
    secret = bundle["secret"]
    assert bundle["v"] == 1 and bundle["topic"] == configured["pairing"]["topic"] and bundle["label"] == "NeuroForge Studio Beta"
    assert secret not in settings_db_text(store)
    assert secret not in json.dumps(client.get("/api/connectors").json())

    # AES-256-GCM envelope round-trip, tamper and wrong-direction rejection.
    from cryptography.exceptions import InvalidTag

    envelope = remote_mod.encrypt_payload(secret, pairing_id, "up", {"type": "ping", "device_id": "dev-smoke"})
    assert remote_mod.decrypt_payload(secret, pairing_id, "up", envelope)["type"] == "ping"
    with pytest.raises((InvalidTag, ValueError)):
        remote_mod.decrypt_payload(secret, pairing_id, "down", envelope)
    tampered = envelope[:-2] + ("AA" if not envelope.endswith("AA") else "BB")
    with pytest.raises((InvalidTag, ValueError)):
        remote_mod.decrypt_payload(secret, pairing_id, "up", tampered)

    relay = store._remote
    sent: list[dict[str, Any]] = []
    relay._publish_encrypted = lambda payload, retain=False: (sent.append(payload), True)[1]  # type: ignore[method-assign]
    pairing = store.get_active_mobile_pairing()
    relay._handle_up(pairing, {"type": "hello", "device_id": "dev-smoke", "device_name": "Smoke Phone"})
    welcome = sent[-1]
    assert welcome["type"] == "welcome"
    assert welcome["snapshot"]["studio"]["neuroforge_mandatory"] is True
    assert any(agent["name"] == "Karen" and agent["super_agent"] for agent in welcome["snapshot"]["agents"])
    assert welcome["snapshot"]["projects"][0]["name"] == "Sample"
    assert any(device["id"] == "dev-smoke" for device in client.get("/api/mobile").json()["devices"])

    relay._handle_up(pairing, {"type": "command", "device_id": "dev-smoke", "request_id": "req-1", "action": "chat", "agent_id": "agt_core", "project_id": project["id"], "content": "سلام، نقشه راه این پروژه را بده"})
    ack = sent[-1]
    assert ack["type"] == "ack" and ack["result"]["accepted"] is True
    room_id = ack["result"]["room_id"]
    reply = _wait_for(
        lambda: next(
            (
                item
                for item in store.list_messages(room_id)
                if item["sender_type"] == "agent" and item["sender_id"] == "agt_core" and item["kind"] != "message"
            ),
            None,
        ),
        timeout=60,
    ) or _wait_for(lambda: next((item for item in store.list_messages(room_id) if item["sender_type"] == "agent" and item["sender_id"] == "agt_core"), None), timeout=20)
    assert reply is not None and reply["artifact"]["ok"] is True
    assert "NeuroForge plan" in reply["content"] and "سلام" in reply["content"]
    trimmed_event = remote_mod._trim_event({"type": "message.created", "payload": reply})
    assert trimmed_event is not None and trimmed_event["payload"]["message"]["id"] == reply["id"]

    # Revoking the device blocks further commands; rotating the pairing invalidates the old key.
    revoked = client.delete("/api/mobile/devices/dev-smoke").json()
    assert revoked["revoked"] == "dev-smoke"
    for blocked in (
        {"type": "hello", "device_id": "dev-smoke", "device_name": "Phone"},
        {"type": "get_snapshot", "device_id": "dev-smoke"},
        {"type": "command", "device_id": "dev-smoke", "request_id": "req-2", "action": "chat", "agent_id": "agt_karen", "content": "hi"},
    ):
        relay._handle_up(pairing, blocked)
        assert sent[-1]["type"] == "revoked" and sent[-1]["device_id"] == "dev-smoke"
        assert sent[-1]["type"] not in {"welcome", "snapshot", "ack"}
    rotated = client.post("/api/mobile/reset").json()
    assert rotated["pairing"]["id"] != pairing_id
    assert store.get_mobile_secret(pairing_id) is None
    assert any(device["id"] == "dev-smoke" and device["revoked"] for device in rotated["devices"])


# ------------------------------------------------------------------------ voice
def test_voice_status_tts_and_local_stt_errors(client, monkeypatch) -> None:
    import edge_tts

    status = client.get("/api/voice/status").json()
    assert status["languages"] == ["fa", "en"]
    assert str(status["stt"]["engine"]).startswith(("faster-whisper", "vosk-local")) and status["stt"]["engine_installed"] is True
    if str(status["stt"]["engine"]).startswith("faster-whisper"):
        whisper_info = status["stt"]["whisper"]
        assert whisper_info["available"] is True and whisper_info["bundled"] is True
        assert set(whisper_info["bundled_models"]) >= {"base", "small"}
        assert status["stt"]["mode"] == "record_then_transcribe" and status["stt"]["ready_languages"] == ["fa", "en"]
    assert status["tts"]["available"] is True and status["tts"]["engine"] == "edge-tts"
    voices = {voice["id"]: voice for voice in status["tts"]["voices"]}
    assert voices["fa-IR-DilaraNeural"]["gender"] == "female"
    assert voices["en-US-AriaNeural"]["language"] == "en"
    assert status["tts"]["default_voices"]["fa"] == "fa-IR-DilaraNeural"
    assert status["server_transcription"]["available"] is False
    assert "browser_tts" in status and "browser_stt" in status

    seen: list[dict[str, Any]] = []

    class FakeCommunicate:
        def __init__(self, text: str, voice: str, rate: str = "+0%", pitch: str = "+0Hz", volume: str = "+0%"):
            self.text, self.voice = text, voice
            seen.append({"text": text, "voice": voice, "rate": rate, "pitch": pitch, "volume": volume})

        async def stream(self):
            yield {"type": "audio", "data": b"ID3-fake-mp3-" + self.voice.encode("utf-8")}

    monkeypatch.setattr(edge_tts, "Communicate", FakeCommunicate)
    tts = client.post("/api/voice/tts", json={"text": "سلام، من کارن هستم", "language": "fa"})
    assert tts.status_code == 200
    assert tts.headers["content-type"].startswith("audio/mpeg")
    assert tts.headers["x-voice-id"] == "fa-IR-DilaraNeural"
    assert tts.headers["x-voice-emotion"] == "auto"
    assert seen[-1]["pitch"] != "+0Hz"  # expressive prosody instead of flat monotone delivery
    assert tts.content.startswith(b"ID3-fake-mp3-fa-IR-DilaraNeural")
    long_reply = ("سلام! من وضعیت پروژه را بررسی کردم و همه چیز آماده است. " * 12).strip()
    concise = client.post("/api/voice/tts", json={"text": long_reply, "language": "fa", "concise": True})
    assert concise.status_code == 200 and concise.headers["x-spoken-concise"] == "1"
    assert len(seen[-1]["text"]) <= 345 and "خلاصه:" in seen[-1]["text"]
    english = client.post("/api/voice/tts", json={"text": "Hello from Karen", "language": "en"})
    assert english.status_code == 200 and english.headers["x-voice-id"] == "en-US-AriaNeural"
    custom = client.post("/api/voice/tts", json={"text": "صدای فرید", "language": "fa", "voice": "fa-IR-FaridNeural"})
    assert custom.headers["x-voice-id"] == "fa-IR-FaridNeural"
    assert client.post("/api/voice/tts", json={"text": "   "}).status_code == 400

    class BrokenCommunicate:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("offline")

    monkeypatch.setattr(edge_tts, "Communicate", BrokenCommunicate)
    failed = client.post("/api/voice/tts", json={"text": "پیام تازه برای آزمایش قطع شبکه", "language": "fa"})
    assert failed.status_code == 503
    assert failed.json()["fallback"] == "browser-speechSynthesis"

    bad_audio = client.post("/api/voice/transcribe", data={"language": "fa"}, files={"file": ("bad.wav", b"not-a-wav-file", "audio/wav")})
    assert bad_audio.status_code == 503
    payload = bad_audio.json()
    assert payload["engine"] in {"vosk-local", "faster-whisper-base", "faster-whisper-small"} and payload["status"] == "unavailable"


# ------------------------------------------------------ context optimization & memory
def test_context_optimizer_summary_budget_and_memory_mode(client, mock_server: MockServer, sample_project: Path) -> None:
    assert ctxopt.estimate_tokens("سلام دنیا") > 0
    assert ctxopt.compact_plan({"mode": "report", "blueprint": {"goal": "Fix login", "steps": [{"title": "Inspect auth"}], "acceptance_criteria": ["Tests pass"]}, "gate": {"status": "INCOMPLETE"}}).startswith("mode=report")
    older = [{"id": f"m{i}", "sender_name": "Agent" if i % 2 else "You", "recipient_id": "all", "kind": "decision" if i % 5 == 0 else "message", "content": ("Decision: keep it idempotent. " if i % 5 == 0 else "Some longer conversation detail about the implementation. ") * 4, "created_at": "2026-01-01"} for i in range(40)]
    selection = ctxopt.select_history(older, budget_tokens=90, keep_recent=10)
    assert selection["included"] < 10 and selection["skipped"] >= 1
    assert selection["baseline_tokens_estimate"] > selection["tokens_estimate"] * 2
    assert selection["compaction_ratio"] > 0.5 and "earlier message(s)" in selection["summary"]
    cleaned, peers = ctxopt.parse_peer_directives("Hello team\n[[to:Reviewer]] please check\n@Core: share the plan", ["Reviewer", "Core"])
    assert cleaned == "Hello team" and peers == [("Reviewer", "please check"), ("Core", "share the plan")]

    store = client.app.state.store
    store.retry_policy = retry_mod.RetryPolicy(max_retries=1, base_delay=0.0, max_delay=0.0, deadline_seconds=5)
    _, agent = _connect(client, mock_server, name="Memory Model")
    project = client.post("/api/projects", json={"name": "Sample", "path": str(sample_project)}).json()
    client.post(f"/api/projects/{project['id']}/memory", json={"kind": "rule", "title": "Persian replies", "content": "Always answer the user in Persian with short sentences.", "tags": ["language"]})
    room = client.post(f"/api/projects/{project['id']}/rooms", json={"name": "Memory room", "kind": "team", "agent_ids": [agent["id"]]}).json()

    first = client.post(f"/api/rooms/{room['id']}/messages", json={"content": "How should you answer me?", "recipient_id": agent["id"], "dispatch": False}).json()
    store.dispatch_message(first["id"])
    prompt = [item for item in mock_server.requests if item["path"].endswith("/chat/completions")][-1]["body"]["messages"][1]["content"]
    assert "[Long-term memory]" in prompt and "Always answer the user in Persian" in prompt

    settings_now = client.patch("/api/settings", json={"memory_mode": False}).json()
    assert settings_now["memory_mode"] is False
    second = client.post(f"/api/rooms/{room['id']}/messages", json={"content": "And now?", "recipient_id": agent["id"], "dispatch": False}).json()
    store.dispatch_message(second["id"])
    prompt2 = [item for item in mock_server.requests if item["path"].endswith("/chat/completions")][-1]["body"]["messages"][1]["content"]
    assert "[Long-term memory] none" in prompt2 and "Always answer the user in Persian" not in prompt2
    client.patch("/api/settings", json={"memory_mode": True})
    client.post(f"/api/projects/{project['id']}/memory", json={"kind": "note", "title": "Karen memory", "content": "Release checklist is ready.", "tags": []})
    karen_room = _karen_room(store, project["id"])
    reply = _karen_say(store, karen_room["id"], "حافظهٔ پروژه Sample را نشان بده")
    assert "Release checklist is ready" in reply[0]["content"]
    usage = client.get("/api/context/usage", params={"room_id": room["id"], "provider_id": agent["provider_id"]}).json()
    assert usage["estimated"] is False and usage["last_request"] is not None and usage["context_tokens_budget"] >= 200 and usage["used_tokens"] > 0
    assert usage["room_usage"]["total_tokens"] > 0 and usage["last_request"]["input_tokens"] == usage["used_tokens"]


# ------------------------------------------------------------- game engines
def test_game_engine_connector_detects_unity_and_godot_projects(client, tmp_path: Path) -> None:
    unity = tmp_path / "unity_game"
    (unity / "Assets" / "Scripts").mkdir(parents=True)
    (unity / "ProjectSettings").mkdir(parents=True)
    (unity / "ProjectSettings" / "ProjectVersion.txt").write_text("m_EditorVersion: 6000.0.30f1\n", encoding="utf-8")
    (unity / "Assets" / "Scripts" / "Player.cs").write_text("public class Player {}\n", encoding="utf-8")
    (unity / "Assets" / "Main.unity").write_text("scene\n", encoding="utf-8")
    godot = tmp_path / "godot_game"
    godot.mkdir()
    (godot / "project.godot").write_text('config_version=5\nconfig/features=PackedStringArray("4.3")\n', encoding="utf-8")
    (godot / "main.gd").write_text("extends Node\nfunc _ready():\n\tpass\n", encoding="utf-8")

    unity_connector = client.post("/api/connectors", json={"name": "My Unity Game", "kind": "game_engine", "project_path": str(unity), "engine": "auto"}).json()
    tested = client.post(f"/api/connectors/{unity_connector['id']}/test").json()
    assert tested["result"]["ok"] is True
    assert tested["result"]["data"]["engine"] == "unity" and tested["result"]["data"]["version"] == "6000.0.30f1"
    inspect = client.post(f"/api/connectors/{unity_connector['id']}/action", json={"action": "inspect", "params": {}}).json()
    assert inspect["ok"] is True and inspect["data"]["engine"] == "unity"
    scripts = client.post(f"/api/connectors/{unity_connector['id']}/action", json={"action": "list_files", "params": {"category": "scripts"}}).json()
    assert [item["path"] for item in scripts["data"]["files"]] == ["Assets/Scripts/Player.cs"]
    read = client.post(f"/api/connectors/{unity_connector['id']}/action", json={"action": "read_file", "params": {"path": "Assets/Scripts/Player.cs"}}).json()
    assert "class Player" in read["data"]["content"]
    written = client.post(f"/api/connectors/{unity_connector['id']}/action", json={"action": "write_file", "params": {"path": "Assets/Scripts/Enemy.cs", "content": "public class Enemy {}\n"}}).json()
    assert written["ok"] is True and (unity / "Assets" / "Scripts" / "Enemy.cs").is_file()
    escape = client.post(f"/api/connectors/{unity_connector['id']}/action", json={"action": "read_file", "params": {"path": "../outside.txt"}})
    assert escape.status_code == 400

    godot_connector = client.post("/api/connectors", json={"name": "My Godot Game", "kind": "game_engine", "project_path": str(godot), "engine": "auto"}).json()
    detected = client.post(f"/api/connectors/{godot_connector['id']}/test").json()
    assert detected["result"]["ok"] is True and detected["result"]["data"]["engine"] == "godot"
    assert "4.3" in detected["result"]["data"]["version"]


# ----------------------------------------------------------- infinity loop
def test_infinity_learning_loop_persists_ideas_and_can_be_controlled_by_karen(client, sample_project: Path) -> None:
    store = client.app.state.store
    project = client.post("/api/projects", json={"name": "Sample", "path": str(sample_project)}).json()
    started = client.post(f"/api/projects/{project['id']}/infinity/start", json={"interval_seconds": 0.02, "use_model": False})
    assert started.status_code == 200, started.text
    run = started.json()
    assert run["status"] == "running" and run["use_model"] is False
    # Idempotent: starting again returns the same active run.
    assert client.post(f"/api/projects/{project['id']}/infinity/start", json={"interval_seconds": 0.02, "use_model": False}).json()["id"] == run["id"]
    progressed = _wait_for(lambda: (lambda current: current if current and current["iteration"] >= 2 and len(current["ideas"]) >= 2 else None)(client.get(f"/api/projects/{project['id']}/infinity").json()["run"]), timeout=180, interval=0.4)
    assert progressed is not None
    assert progressed["iteration"] >= 2 and len(progressed["ideas"]) >= 2
    titles = [idea["title"] for idea in progressed["ideas"]]
    assert len(set(titles)) == len(titles)  # no duplicate ideas
    assert any(idea["kind"] in {"improvement", "gap", "security", "architecture"} for idea in progressed["ideas"])
    stopped = client.post(f"/api/projects/{project['id']}/infinity/stop")
    assert stopped.status_code == 200
    final = stopped.json()["run"]
    assert final["status"] in {"stopped", "stopping"}
    if final["status"] == "stopping":
        final = _wait_for(lambda: (lambda current: current if current and current["status"] == "stopped" else None)(client.get(f"/api/projects/{project['id']}/infinity").json()["run"]), timeout=180, interval=0.4)
    assert final is not None and final["status"] == "stopped"
    output = Path(final["output_path"])
    assert output == sample_project / "INFINITY_LEARNING_IDEAS.md" and output.is_file()
    markdown = output.read_text(encoding="utf-8")
    assert "# Infinity Learning ideas" in markdown and final["ideas"][0]["title"] in markdown
    assert "## Cycle log" in markdown
    memory = client.get(f"/api/projects/{project['id']}/memory").json()
    assert any(item["title"].startswith("[Infinity]") and "infinity" in item["tags"] for item in memory)
    # Karen reported the final ideas in the Infinity Learning room with the markdown file attached.
    rooms = client.get(f"/api/projects/{project['id']}/rooms").json()
    infinity_room = next(room for room in rooms if room["name"] == "Infinity Learning")
    messages = client.get(f"/api/rooms/{infinity_room['id']}/messages").json()
    report = next(message for message in messages if message["sender_name"] == "Karen" and message["kind"] == "report")
    assert "یادگیری بی‌نهایت" in report["content"] and "INFINITY_LEARNING_IDEAS.md" in report["content"]
    assert report["attachments"] and report["attachments"][0]["name"] == "INFINITY_LEARNING_IDEAS.md"
    fetched = client.get(report["attachments"][0]["url"])
    assert fetched.status_code == 200 and "Infinity Learning ideas" in fetched.content.decode("utf-8")

    # Karen can control the loop with natural language too (fast deterministic settings for the test).
    store.set_setting("infinity_interval", 0.02)
    store.set_setting("infinity_use_model", False)
    room = _karen_room(store, project["id"])
    reply = _karen_say(store, room["id"], "اینفینیتی لرنینگ را برای پروژه Sample شروع کن")
    assert reply[0]["artifact"]["ok"] is True and "شروع شد" in reply[0]["content"]
    second = _wait_for(lambda: (lambda current: current if current and current["id"] != final["id"] and current["iteration"] >= 1 else None)(store.get_infinity(project["id"])), timeout=180, interval=0.4)
    assert second is not None
    status_reply = _karen_say(store, room["id"], "وضعیت اینفینیتی لرنینگ را بگو")
    assert "یادگیری بی‌نهایت" in status_reply[0]["content"] and "ایده" in status_reply[0]["content"]
    stop_reply = _karen_say(store, room["id"], "اینفینیتی لرنینگ را متوقف کن")
    assert stop_reply[0]["artifact"]["ok"] is True and ("متوقف شد" in stop_reply[0]["content"] or "توقف ثبت شد" in stop_reply[0]["content"])
    ended = _wait_for(lambda: (lambda current: current if current and current["status"] == "stopped" else None)(store.get_infinity(project["id"])), timeout=180, interval=0.4)
    assert ended is not None


def test_infinity_learning_pause_resume_and_crash_recovery(client, sample_project: Path) -> None:
    store = client.app.state.store
    project = client.post("/api/projects", json={"name": "Sample", "path": str(sample_project)}).json()
    run = client.post(f"/api/projects/{project['id']}/infinity/start", json={"interval_seconds": 0.02, "use_model": False}).json()
    progressed = _wait_for(lambda: (lambda current: current if current and current["iteration"] >= 1 and len(current["ideas"]) >= 1 else None)(store.get_infinity(project["id"])), timeout=120, interval=0.4)
    assert progressed is not None
    paused = client.post(f"/api/projects/{project['id']}/infinity/pause").json()["run"]
    if paused["status"] in {"running", "pausing", "stopping"}:
        # Pause takes effect after the in-flight real NeuroForge plan/analyze cycle finishes.
        paused = _wait_for(lambda: (lambda current: current if current and current["status"] == "paused" else None)(store.get_infinity(project["id"])), timeout=210, interval=0.4)
    assert paused is not None and paused["status"] == "paused"
    assert len(paused["ideas"]) >= 1 and paused["stopped_at"] is None
    paused_iteration = paused["iteration"]
    paused_ideas = len(paused["ideas"])
    assert Path(paused["output_path"]).is_file()  # checkpoint written safely on pause
    # "Continue from where it left off" resumes the same run with its ideas intact.
    resumed = client.post(f"/api/projects/{project['id']}/infinity/resume").json()
    assert resumed["id"] == run["id"] and resumed["status"] == "running"
    advanced = _wait_for(lambda: (lambda current: current if current and current["iteration"] > paused_iteration else None)(store.get_infinity(project["id"])), timeout=180, interval=0.4)
    assert advanced is not None and len(advanced["ideas"]) >= paused_ideas
    stopped = client.post(f"/api/projects/{project['id']}/infinity/stop", json={})
    assert stopped.status_code == 200
    final = _wait_for(lambda: (lambda current: current if current and current["status"] == "stopped" else None)(store.get_infinity(project["id"])), timeout=180, interval=0.4)
    assert final is not None
    # Simulate an app close / crash that left a run marked running, then run startup recovery.
    store.db.execute("UPDATE infinity_runs SET status = 'running', stopped_at = NULL WHERE id = ?", (final["id"],))
    store._recover_infinity_runs()
    recovered = store.get_infinity(project["id"])
    assert recovered["status"] == "paused" and Path(recovered["output_path"]).is_file() and len(recovered["ideas"]) == len(final["ideas"])
    # Resuming the recovered (paused) run continues the same run in place.
    recovered_resume = client.post(f"/api/projects/{project['id']}/infinity/resume").json()
    assert recovered_resume["id"] == final["id"] and recovered_resume["status"] == "running"
    client.post(f"/api/projects/{project['id']}/infinity/stop", json={})
    restarted_final = _wait_for(lambda: (lambda current: current if current and current["status"] == "stopped" else None)(store.get_infinity(project["id"])), timeout=180, interval=0.4)
    assert restarted_final is not None
    # "Continue" after a completed stop starts a fresh run but carries all previously collected ideas forward.
    continued = client.post(f"/api/projects/{project['id']}/infinity/resume").json()
    assert continued["id"] != restarted_final["id"] and continued["status"] == "running" and len(continued["ideas"]) >= len(restarted_final["ideas"])
    client.post(f"/api/projects/{project['id']}/infinity/stop", json={})
    _wait_for(lambda: (lambda current: current if current and current["status"] == "stopped" else None)(store.get_infinity(project["id"])), timeout=180, interval=0.4)


def test_media_generation_vision_and_values_layer(client, mock_server: MockServer, sample_project: Path, tmp_path: Path) -> None:
    store = client.app.state.store
    store.retry_policy = retry_mod.RetryPolicy(max_retries=1, base_delay=0.0, max_delay=0.0, deadline_seconds=5)
    project = client.post("/api/projects", json={"name": "Sample", "path": str(sample_project)}).json()

    # Local procedural image generation through Karen (works with no image model configured).
    karen_room = _karen_room(store, project["id"])
    image_reply = _karen_say(store, karen_room["id"], "یک عکس از غروب دریا و کوه بساز")
    assert image_reply[0]["artifact"]["ok"] is True, image_reply[0]["content"]
    image_attachment = image_reply[0]["attachments"][0]
    image_path = Path(image_attachment["path"])
    assert image_path.is_file() and image_path.parent == sample_project / "generated" and image_path.read_bytes().startswith(b"\x89PNG")
    from PIL import Image

    with Image.open(image_path) as generated:
        assert generated.size == (1024, 768)
    downloaded = client.get(image_attachment["url"])
    assert downloaded.status_code == 200 and downloaded.content.startswith(b"\x89PNG")
    # Local procedural video generation (MP4 when ffmpeg is available, animated GIF fallback otherwise).
    video = store.generate_media("video", "موج‌های آبی در شب", project=store.get_project(project["id"]))
    assert video["ok"] is True
    video_path = Path(video["path"])
    assert video_path.is_file() and video_path.stat().st_size > 2000
    assert video_path.suffix.lower() in {".mp4", ".gif"}
    assert video["engine"].startswith("local-procedural")

    # Non-vision model receives deterministic local visual analysis instead of raw pixels.
    _, text_agent = _connect(client, mock_server, name="Text Only Model", model="mock-coder")
    room = client.post(f"/api/projects/{project['id']}/rooms", json={"name": "Vision room", "kind": "team", "agent_ids": [text_agent["id"]]}).json()
    upload = client.post(f"/api/rooms/{room['id']}/attachments", files={"file": ("sunset.png", image_path.read_bytes(), "image/png")}).json()
    first = client.post(f"/api/rooms/{room['id']}/messages", json={"content": "Describe the attached image.", "recipient_id": text_agent["id"], "dispatch": False, "attachment_ids": [upload["id"]]}).json()
    replies = store.dispatch_message(first["id"])
    assert replies[0]["artifact"]["ok"] is True
    assert replies[0]["artifact"]["evidence"]["vision"]["fallback_local_analysis"] is True
    assert replies[0]["artifact"]["evidence"]["vision"]["sent_images"] == 0
    text_request = [item for item in mock_server.requests if item["path"].endswith("/chat/completions")][-1]["body"]["messages"]
    assert "Core values: truthfulness, compassion and love" in text_request[0]["content"]
    assert "respect for the user's faith and beliefs" in text_request[0]["content"]
    assert isinstance(text_request[1]["content"], str)
    assert "[Local visual analysis fallback" in text_request[1]["content"] and "Luminance layout" in text_request[1]["content"] and "average color rgb(" in text_request[1]["content"]

    # Vision-capable model receives real multimodal image_url content parts.
    _, vision_agent = _connect(client, mock_server, name="Vision Model", model="mock-vision-1")
    vision_room = client.post(f"/api/projects/{project['id']}/rooms", json={"name": "Vision pro room", "kind": "team", "agent_ids": [vision_agent["id"]]}).json()
    upload2 = client.post(f"/api/rooms/{vision_room['id']}/attachments", files={"file": ("sunset2.png", image_path.read_bytes(), "image/png")}).json()
    second = client.post(f"/api/rooms/{vision_room['id']}/messages", json={"content": "Describe the attached image.", "recipient_id": vision_agent["id"], "dispatch": False, "attachment_ids": [upload2["id"]]}).json()
    vision_replies = store.dispatch_message(second["id"])
    assert vision_replies[0]["artifact"]["evidence"]["vision"]["sent_images"] == 1
    vision_request = [item for item in mock_server.requests if item["path"].endswith("/chat/completions")][-1]["body"]["messages"]
    parts = vision_request[1]["content"]
    assert isinstance(parts, list) and parts[0]["type"] == "text"
    assert parts[1]["type"] == "image_url" and parts[1]["image_url"]["url"].startswith("data:image/png;base64,")


def test_reference_learning_scoped_retrieval_and_chat_ingest(client, mock_server: MockServer, sample_project: Path) -> None:
    store = client.app.state.store
    store.retry_policy = retry_mod.RetryPolicy(max_retries=1, base_delay=0.0, max_delay=2.0, deadline_seconds=5)
    project = client.post("/api/projects", json={"name": "Sample", "path": str(sample_project)}).json()
    _, agent_a = _connect(client, mock_server, name="Librarian Model")
    _, agent_b = _connect(client, mock_server, name="Other Model")
    book = (
        "Chapter 1: Distributed Secrets.\n\n"
        "The Zephyr protocol requires three rotating keys and a cinnamon handshake before any node may join the cluster. "
        "Operators must rotate the keys every midnight and keep an offline backup in a sealed vault.\n\n"
        + ("General operational notes about logging, monitoring and deployment discipline. " * 90)
        + "\n\nChapter 2: Recovery.\n\nWhen a node loses its keys, the cinnamon handshake must be replayed with a new nonce and two witnesses."
    )
    created = client.post("/api/references", data={"title": "Zephyr Handbook", "agent_id": agent_a["id"], "project_id": project["id"]}, files={"file": ("zephyr_handbook.txt", book.encode("utf-8"), "text/plain")})
    assert created.status_code == 200, created.text
    ref = created.json()
    assert ref["status"] in {"processing", "ready"}
    ready = _wait_for(lambda: (lambda current: current if current and current["status"] == "ready" else None)(client.get(f"/api/references/{ref['id']}").json()), timeout=30, interval=0.2)
    assert ready is not None and ready["chunks_count"] >= 2 and "zephyr" in (ready["summary"] + " " + " ".join(ready["keywords"])).lower()
    search = client.post(f"/api/references/{ref['id']}/search", json={"query": "cinnamon handshake rotating keys", "limit": 3}).json()
    assert search["results"] and "cinnamon handshake" in search["results"][0]["content"]
    assert search["results"][0]["score"] > 0

    # Agent A (scoped learner) receives the relevant passage automatically; Agent B does not.
    room_a = client.post(f"/api/projects/{project['id']}/rooms", json={"name": "A room", "kind": "team", "agent_ids": [agent_a["id"]]}).json()
    first = client.post(f"/api/rooms/{room_a['id']}/messages", json={"content": "What does the Zephyr protocol require for a node to join?", "recipient_id": agent_a["id"], "dispatch": False}).json()
    replies_a = store.dispatch_message(first["id"])
    assert replies_a[0]["artifact"]["ok"] is True
    assert replies_a[0]["artifact"]["evidence"]["context_metrics"]["references_used"] >= 1
    prompt_a = [item for item in mock_server.requests if item["path"].endswith("/chat/completions")][-1]["body"]["messages"][1]["content"]
    assert "[Reference learning" in prompt_a and "cinnamon handshake" in prompt_a and "Zephyr Handbook" in prompt_a

    room_b = client.post(f"/api/projects/{project['id']}/rooms", json={"name": "B room", "kind": "team", "agent_ids": [agent_b["id"]]}).json()
    second = client.post(f"/api/rooms/{room_b['id']}/messages", json={"content": "What does the Zephyr protocol require for a node to join?", "recipient_id": agent_b["id"], "dispatch": False}).json()
    replies_b = store.dispatch_message(second["id"])
    assert replies_b[0]["artifact"]["evidence"]["context_metrics"]["references_used"] == 0
    prompt_b = [item for item in mock_server.requests if item["path"].endswith("/chat/completions")][-1]["body"]["messages"][1]["content"]
    assert "cinnamon handshake" not in prompt_b and "Zephyr Handbook" not in prompt_b

    # Attaching a book in chat with “learn this” ingests it automatically for that room's agent.
    notes = "The Bluebird checklist says every release needs two reviewers and a changelog entry."
    upload = client.post(f"/api/rooms/{room_b['id']}/attachments", files={"file": ("bluebird.md", notes.encode("utf-8"), "text/markdown")}).json()
    ingest = client.post(f"/api/rooms/{room_b['id']}/messages", json={"content": "این کتاب را یاد بگیر و به خاطر بسپار", "recipient_id": agent_b["id"], "dispatch": False, "attachment_ids": [upload["id"]]}).json()
    store.dispatch_message(ingest["id"])
    refs = client.get("/api/references").json()
    ingested = next((item for item in refs if item["title"] == "bluebird" and item["agent_id"] == agent_b["id"]), None)
    assert ingested is not None
    assert _wait_for(lambda: client.get(f"/api/references/{ingested['id']}").json()["status"] == "ready", timeout=20, interval=0.2) is True
    messages_b = client.get(f"/api/rooms/{room_b['id']}/messages").json()
    assert any(item["sender_name"] == "Reference Learning" and "bluebird.md" in item["content"] for item in messages_b)
    # A follow-up question uses the newly learned chat reference.
    third = client.post(f"/api/rooms/{room_b['id']}/messages", json={"content": "What does the Bluebird checklist require for every release?", "recipient_id": agent_b["id"], "dispatch": False}).json()
    store.dispatch_message(third["id"])
    prompt_b2 = [item for item in mock_server.requests if item["path"].endswith("/chat/completions")][-1]["body"]["messages"][1]["content"]
    assert "Bluebird checklist" in prompt_b2 and "two reviewers" in prompt_b2

    # Delete removes chunks and source file.
    deleted = client.delete(f"/api/references/{ref['id']}")
    assert deleted.status_code == 200
    assert all(item["id"] != ref["id"] for item in client.get("/api/references").json())
    assert client.get(f"/api/references/{ref['id']}").status_code == 404


# ---------------------------------------- hidden internals, model switch, voice v2
def test_internal_neuroforge_agents_are_backend_only_and_legacy_rooms_migrate(client, sample_project: Path) -> None:
    store = client.app.state.store
    project = client.post("/api/projects", json={"name": "Sample", "path": str(sample_project)}).json()
    legacy = store.create_room(project["id"], {"name": "startup legacy", "kind": "team", "category": "General", "agent_ids": ["agt_core", "agt_reviewer", "agt_scout"]})
    user_msg = store.post_message(legacy["id"], {"content": "سلام", "recipient_id": "all", "dispatch": False})
    hidden = store._insert_message(legacy["id"], sender_type="agent", sender_id="agt_core", sender_name="NeuroForge Core", recipient_id="all", kind="report", content="NeuroForge plan failed: raw internal traceback")
    store._migrate_internal_room_assignments()
    migrated = client.get(f"/api/rooms/{legacy['id']}").json()
    assert [agent["id"] for agent in migrated["agents"]] == ["agt_karen"]
    visible_messages = client.get(f"/api/rooms/{legacy['id']}/messages").json()
    assert any(item["id"] == user_msg["id"] for item in visible_messages)
    assert all(item["id"] != hidden["id"] for item in visible_messages)
    assert any(item["id"] == hidden["id"] for item in store.list_messages(legacy["id"]))
    # The internal rows are still available to backend workflows, just never exposed as user-facing agents.
    assert client.get("/api/agents").json() and all(agent["id"] == "agt_karen" for agent in client.get("/api/agents").json())
    all_agents = client.get("/api/agents", params={"include_internal": True}).json()
    assert {"agt_core", "agt_reviewer", "agt_scout"}.issubset({agent["id"] for agent in all_agents})
    assert next(agent for agent in all_agents if agent["id"] == "agt_core")["internal"] is True


def test_agent_provider_model_switch_and_karen_brain(client) -> None:
    created = client.post("/api/agents", json={"name": "Switchable", "provider_id": "prov-opencode", "engine": "opencode", "model": "opencode-go/deepseek-v4.1-flash", "role": "Developer"}).json()
    switched = client.patch(f"/api/agents/{created['id']}", json={"provider_id": "prov-ollama", "model": "llama3.2:1b"})
    assert switched.status_code == 200, switched.text
    data = switched.json()
    assert data["provider_id"] == "prov-ollama" and data["engine"] == "ollama-local" and data["model"] == "llama3.2:1b"
    back = client.patch(f"/api/agents/{created['id']}", json={"provider_id": "prov-opencode", "model": "opencode-go/deepseek-v4.1-flash"}).json()
    assert back["provider_id"] == "prov-opencode" and back["engine"] == "opencode"
    forbidden = client.patch(f"/api/agents/{created['id']}", json={"provider_id": "prov-neuroforge", "model": "neuroforge-2.0.0-beta.1"})
    assert forbidden.status_code == 400 and "automatically in the backend" in forbidden.json()["error"]
    karen = client.patch("/api/agents/agt_karen", json={"provider_id": "prov-opencode", "model": "opencode-go/deepseek-v4.1-flash"})
    assert karen.status_code == 200
    karen_data = karen.json()
    assert karen_data["super_agent"] is True and karen_data["brain_model"] == "opencode-go/deepseek-v4.1-flash"
    assert karen_data["provider_id"] == "prov-opencode"


def test_voice_streaming_socket_correction_and_spoken_gist(client, monkeypatch) -> None:
    from studio_backend.voice import detect_emotion, postprocess_transcript, spoken_summary

    assert postprocess_transcript("تایید", "fa", "online-trading") == "ترید"
    assert postprocess_transcript("این را تایید کنید", "fa", "online-trading") == "این را تایید کنید"
    assert postprocess_transcript("تایید", "fa", "") == "تایید"
    long_text = ("سلام! من وضعیت پروژه را بررسی کردم و همه چیز آماده است. " * 12).strip()
    gist = spoken_summary(long_text, "fa")
    assert gist.startswith("خلاصه:") and len(gist) <= 345
    assert detect_emotion("ممنون، عالیه!") == "cheerful"
    assert detect_emotion("متاسفم که این خطا پیش آمد") == "empathetic"
    assert spoken_summary("```python\nprint(1)\n```", "fa") == "جزئیات کامل در چت نوشته شده است."

    store = client.app.state.store
    received: list[bytes] = []

    class FakeSession:
        language = "fa"

        def accept(self, pcm: bytes) -> dict[str, Any]:
            received.append(pcm)
            return {"type": "partial", "text": "سلام ترید"}

        def final(self) -> str:
            return "سلام ترید"

    monkeypatch.setattr(store, "open_voice_stream", lambda language="fa", hints="": FakeSession())
    with client.websocket_connect("/api/voice/stream?token=test-token&language=fa&hints=online-trading") as ws:
        ws.send_bytes(b"\x00\x00" * 160)
        partial = ws.receive_json()
        assert partial["type"] == "partial" and "ترید" in partial["text"]
        ws.send_text("end")
        final = ws.receive_json()
        assert final["type"] == "final" and final["text"] == "سلام ترید"
    assert received and len(received[0]) == 320
