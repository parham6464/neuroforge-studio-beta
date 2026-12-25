"""Real API connectors for messaging, social publishing, hosting and SSH.

Credentials are stored only in the OS vault under ``integration-<id>-<field>``.
Every action talks to the real service endpoint (a configurable base URL can
point at a local mock for tests). Actions that require an authenticated
account are reported honestly when credentials or permissions are missing.
"""

from __future__ import annotations

import os
import posixpath
from pathlib import Path
from typing import Any

import httpx

from . import vault

KINDS: dict[str, dict[str, Any]] = {
    "telegram": {
        "label": "Telegram Bot",
        "description": "Telegram Bot API: profile, updates, chat info, send messages and photos.",
        "fields": [{"key": "token", "label": "Bot token", "secret": True, "required": True}, {"key": "base_url", "label": "API base URL (optional)", "secret": False, "placeholder": "https://api.telegram.org"}],
        "actions": ["get_me", "get_updates", "get_chat", "send_message", "send_photo"],
    },
    "discord": {
        "label": "Discord Bot",
        "description": "Discord REST API: bot profile, guilds, channels, recent messages, send messages.",
        "fields": [{"key": "token", "label": "Bot token", "secret": True, "required": True}, {"key": "base_url", "label": "API base URL (optional)", "secret": False, "placeholder": "https://discord.com/api/v10"}],
        "actions": ["get_me", "list_guilds", "list_channels", "get_messages", "send_message"],
    },
    "linkedin": {
        "label": "LinkedIn",
        "description": "LinkedIn REST API: OpenID profile and create posts with a member access token.",
        "fields": [{"key": "token", "label": "Access token", "secret": True, "required": True}, {"key": "base_url", "label": "API base URL (optional)", "secret": False, "placeholder": "https://api.linkedin.com"}],
        "actions": ["get_profile", "create_post"],
    },
    "instagram": {
        "label": "Instagram Graph",
        "description": "Instagram Graph API for Business/Creator accounts: profile, media list, publish image.",
        "fields": [{"key": "token", "label": "Long-lived access token", "secret": True, "required": True}, {"key": "ig_user_id", "label": "Instagram Business user id", "secret": False, "required": True}, {"key": "base_url", "label": "Graph API base URL (optional)", "secret": False, "placeholder": "https://graph.facebook.com/v23.0"}],
        "actions": ["get_profile", "list_media", "publish_image"],
    },
    "cpanel": {
        "label": "cPanel (UAPI)",
        "description": "cPanel API token: stats, domains, databases, files, folders and file writes.",
        "fields": [
            {"key": "host", "label": "cPanel host (e.g. server.example.com)", "secret": False, "required": True},
            {"key": "port", "label": "Port", "secret": False, "placeholder": "2083"},
            {"key": "username", "label": "cPanel username", "secret": False, "required": True},
            {"key": "token", "label": "API token", "secret": True, "required": True},
            {"key": "verify_ssl", "label": "Verify TLS certificate (true/false)", "secret": False, "placeholder": "true"},
        ],
        "actions": ["test", "list_domains", "list_databases", "list_files", "read_file", "write_file", "create_folder"],
    },
    "ssh": {
        "label": "SSH / SFTP",
        "description": "SSH commands and SFTP files on shared hosts or servers.",
        "fields": [
            {"key": "host", "label": "Host", "secret": False, "required": True},
            {"key": "port", "label": "Port", "secret": False, "placeholder": "22"},
            {"key": "username", "label": "Username", "secret": False, "required": True},
            {"key": "password", "label": "Password (stored in OS vault)", "secret": True, "required": False},
            {"key": "key_path", "label": "Private key file path (optional)", "secret": False, "required": False},
        ],
        "actions": ["test", "run_command", "list_files", "read_file", "write_file"],
    },
    "game_engine": {
        "label": "Game Engine Project (Unity / Unreal / Godot)",
        "description": "Detect Unity, Unreal Engine or Godot projects and inspect or edit their real project files. Agent CLIs can work directly in the same project folder.",
        "fields": [
            {"key": "project_path", "label": "Game project folder", "secret": False, "required": True},
            {"key": "editor_path", "label": "Editor executable path (optional)", "secret": False, "required": False},
            {"key": "engine", "label": "Engine: auto, unity, unreal or godot", "secret": False, "placeholder": "auto"},
        ],
        "actions": ["detect", "inspect", "list_files", "read_file", "write_file"],
    },
    "github": {
        "label": "GitHub",
        "description": "GitHub REST API: profile, repositories, issues, comments and pull requests. Use a personal access token or the shared GITHUB_TOKEN in the Env Vault.",
        "fields": [
            {"key": "token", "label": "Personal access token (optional if GITHUB_TOKEN is saved in Env Vault)", "secret": True, "required": False},
            {"key": "username", "label": "GitHub username (optional; defaults to the authenticated user)", "secret": False, "required": False},
            {"key": "base_url", "label": "API base URL (optional)", "secret": False, "placeholder": "https://api.github.com"},
        ],
        "actions": ["test", "get_user", "list_repos", "get_repo", "list_issues", "create_issue", "create_comment", "list_pull_requests", "create_pull_request", "get_file"],
    },
}


def secret_target(integration_id: str, field: str) -> str:
    return f"integration-{integration_id}-{field}"


def get_field(integration: dict[str, Any], field: str) -> str:
    if field in {"token", "password"}:
        secret = vault.get_secret(secret_target(integration["id"], field))
        if secret:
            return secret
        return str(integration.get("_env_token") or "") if field == "token" else ""
    return str((integration.get("config") or {}).get(field) or "")


def has_field(integration: dict[str, Any], field: str) -> bool:
    if field in {"token", "password"}:
        return vault.has_secret(secret_target(integration["id"], field)) or (field == "token" and bool(integration.get("_env_token")))
    return bool((integration.get("config") or {}).get(field))


def _scrub(text: str, secrets: list[str]) -> str:
    cleaned = str(text or "")
    for secret in secrets:
        if secret and len(secret) >= 4:
            cleaned = cleaned.replace(secret, "[redacted]")
    return cleaned[:700]


def _result(ok: bool, action: str, **payload: Any) -> dict[str, Any]:
    return {"ok": ok, "action": action, **payload}


def _http(method: str, url: str, *, headers: dict[str, str] | None = None, params: dict[str, Any] | None = None, json_body: Any = None, data: dict[str, Any] | None = None, timeout: int = 25, auth: tuple[str, str] | None = None, verify: bool = True) -> tuple[int, Any]:
    with httpx.Client(timeout=timeout, follow_redirects=True, verify=verify) as client:
        response = client.request(method, url, headers=headers, params=params, json=json_body, data=data, auth=auth)
    try:
        body = response.json()
    except Exception:
        body = response.text[:2000]
    return response.status_code, body


def _telegram(integration: dict[str, Any], action: str, params: dict[str, Any]) -> dict[str, Any]:
    token = get_field(integration, "token")
    if not token:
        return _result(False, action, error="Telegram bot token is not stored in the vault.")
    base = (get_field(integration, "base_url") or "https://api.telegram.org").rstrip("/")
    methods = {"get_me": "getMe", "get_updates": "getUpdates", "get_chat": "getChat", "send_message": "sendMessage", "send_photo": "sendPhoto"}
    method = methods.get(action)
    if action == "get_me":
        status, body = _http("GET", f"{base}/bot{token}/{method}")
    elif action == "get_updates":
        status, body = _http("GET", f"{base}/bot{token}/{method}", params={"timeout": 0, "limit": int(params.get("limit") or 20)})
    elif action == "get_chat":
        if not params.get("chat_id"):
            raise ValueError("chat_id is required.")
        status, body = _http("POST", f"{base}/bot{token}/{method}", json_body={"chat_id": params["chat_id"]})
    elif action == "send_message":
        if not params.get("chat_id") or not str(params.get("text") or "").strip():
            raise ValueError("chat_id and text are required.")
        payload = {"chat_id": params["chat_id"], "text": str(params["text"])[:4096]}
        if params.get("parse_mode"):
            payload["parse_mode"] = params["parse_mode"]
        status, body = _http("POST", f"{base}/bot{token}/{method}", json_body=payload)
    elif action == "send_photo":
        if not params.get("chat_id") or not params.get("photo"):
            raise ValueError("chat_id and photo URL are required.")
        status, body = _http("POST", f"{base}/bot{token}/{method}", json_body={"chat_id": params["chat_id"], "photo": params["photo"], "caption": str(params.get("caption") or "")[:1024]})
    else:
        raise ValueError(f"Unsupported Telegram action: {action}")
    ok = status < 400 and (not isinstance(body, dict) or body.get("ok", True) is not False)
    detail = _scrub(str(body.get("description") if isinstance(body, dict) else body), [token])
    return _result(ok, action, status=status, data=body, detail=detail)


def _discord(integration: dict[str, Any], action: str, params: dict[str, Any]) -> dict[str, Any]:
    token = get_field(integration, "token")
    if not token:
        return _result(False, action, error="Discord bot token is not stored in the vault.")
    base = (get_field(integration, "base_url") or "https://discord.com/api/v10").rstrip("/")
    headers = {"Authorization": f"Bot {token}", "Content-Type": "application/json"}
    if action == "get_me":
        status, body = _http("GET", f"{base}/users/@me", headers=headers)
    elif action == "list_guilds":
        status, body = _http("GET", f"{base}/users/@me/guilds", headers=headers)
    elif action == "list_channels":
        if not params.get("guild_id"):
            raise ValueError("guild_id is required.")
        status, body = _http("GET", f"{base}/guilds/{params['guild_id']}/channels", headers=headers)
    elif action == "get_messages":
        if not params.get("channel_id"):
            raise ValueError("channel_id is required.")
        status, body = _http("GET", f"{base}/channels/{params['channel_id']}/messages", headers=headers, params={"limit": int(params.get("limit") or 20)})
    elif action == "send_message":
        if not params.get("channel_id") or not str(params.get("content") or "").strip():
            raise ValueError("channel_id and content are required.")
        status, body = _http("POST", f"{base}/channels/{params['channel_id']}/messages", headers={**headers, "Authorization": f"Bot {token}"}, json_body={"content": str(params["content"])[:2000]})
    else:
        raise ValueError(f"Unsupported Discord action: {action}")
    detail = ""
    if status >= 400:
        detail = _scrub(str(body.get("message") if isinstance(body, dict) else body), [token])
    return _result(status < 400, action, status=status, data=body, detail=detail)


def _linkedin(integration: dict[str, Any], action: str, params: dict[str, Any]) -> dict[str, Any]:
    token = get_field(integration, "token")
    if not token:
        return _result(False, action, error="LinkedIn access token is not stored in the vault.")
    base = (get_field(integration, "base_url") or "https://api.linkedin.com").rstrip("/")
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json", "X-Restli-Protocol-Version": "2.0.0", "LinkedIn-Version": "202506"}
    if action == "get_profile":
        status, body = _http("GET", f"{base}/v2/userinfo", headers=headers)
    elif action == "create_post":
        author = str(params.get("author_urn") or "").strip()
        text = str(params.get("text") or "").strip()
        if not author or not text:
            raise ValueError("author_urn (for example urn:li:person:...) and text are required.")
        payload = {"author": author, "commentary": text[:3000], "visibility": params.get("visibility") or "PUBLIC", "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [], "thirdPartyDistributionChannels": []}, "lifecycleState": "PUBLISHED", "isReshareDisabledByAuthor": False}
        status, body = _http("POST", f"{base}/rest/posts", headers=headers, json_body=payload)
    else:
        raise ValueError(f"Unsupported LinkedIn action: {action}")
    return _result(status < 400, action, status=status, data=body, detail=_scrub(str(body) if status >= 400 else "", [token]))


def _instagram(integration: dict[str, Any], action: str, params: dict[str, Any]) -> dict[str, Any]:
    token = get_field(integration, "token")
    user_id = get_field(integration, "ig_user_id")
    if not token or not user_id:
        return _result(False, action, error="Instagram access token and ig_user_id are required.")
    base = (get_field(integration, "base_url") or "https://graph.facebook.com/v23.0").rstrip("/")
    auth = {"access_token": token}
    if action == "get_profile":
        status, body = _http("GET", f"{base}/{user_id}", params={"fields": "id,username,name,account_type,media_count,followers_count,follows_count,biography,profile_picture_url", **auth})
    elif action == "list_media":
        status, body = _http("GET", f"{base}/{user_id}/media", params={"fields": "id,caption,media_type,media_url,permalink,timestamp,thumbnail_url", "limit": int(params.get("limit") or 12), **auth})
    elif action == "publish_image":
        image_url = str(params.get("image_url") or "").strip()
        if not image_url:
            raise ValueError("image_url is required (must be publicly reachable).")
        status, body = _http("POST", f"{base}/{user_id}/media", data={"image_url": image_url, "caption": str(params.get("caption") or "")[:2200], **auth})
        if status >= 400 or not (isinstance(body, dict) and body.get("id")):
            return _result(False, action, status=status, data=body, detail="Instagram rejected the media container.")
        creation_id = body["id"]
        status, body = _http("POST", f"{base}/{user_id}/media_publish", data={"creation_id": creation_id, **auth})
        if status < 400 and not (isinstance(body, dict) and body.get("id")):
            return _result(False, action, status=status, data=body, detail="Instagram did not confirm publishing.")
    else:
        raise ValueError(f"Unsupported Instagram action: {action}")
    return _result(status < 400, action, status=status, data=body, detail=_scrub(str(body) if status >= 400 else "", [token]))


def _cpanel(integration: dict[str, Any], action: str, params: dict[str, Any]) -> dict[str, Any]:
    host = get_field(integration, "host").strip().rstrip("/")
    username = get_field(integration, "username").strip()
    token = get_field(integration, "token")
    if not host or not username or not token:
        return _result(False, action, error="cPanel host, username and API token are required.")
    port = get_field(integration, "port") or "2083"
    if host.startswith("http://") or host.startswith("https://"):
        base = host if (":" in host.split("//", 1)[1] and host.split("//", 1)[1].split("/", 1)[0].count(":") == 1) else f"{host}:{port}"
    else:
        base = f"https://{host}:{port}"
    verify_ssl = str(get_field(integration, "verify_ssl") or "true").strip().lower() not in {"false", "0", "no"}
    mapping = {
        "test": ("StatsBar", "get_stats", {}),
        "list_domains": ("DomainInfo", "list_domains", {}),
        "list_databases": ("Mysql", "list_databases", {}),
        "list_files": ("Fileman", "list_files", {"dir": params.get("path") or "/"}),
        "read_file": ("Fileman", "get_file_content", {"dir": posixpath.dirname(str(params.get("path") or "")) or "/", "file": posixpath.basename(str(params.get("path") or ""))}),
        "write_file": ("Fileman", "save_file_content", {"dir": posixpath.dirname(str(params.get("path") or "")) or "/", "filename": posixpath.basename(str(params.get("path") or "")), "content": str(params.get("content") or "")}),
        "create_folder": ("Fileman", "mkdir", {"dir": posixpath.dirname(str(params.get("path") or "")).rstrip("/") or "/", "name": posixpath.basename(str(params.get("path") or ""))}),
    }
    if action not in mapping:
        raise ValueError(f"Unsupported cPanel action: {action}")
    module, function, query = mapping[action]
    if action in {"read_file", "write_file", "create_folder"} and not params.get("path"):
        raise ValueError("path is required.")
    encoded = {key: value for key, value in query.items() if value not in (None, "")}
    try:
        status, body = _http("GET", f"{base}/execute/{module}/{function}", params=encoded, auth=(username, token), timeout=30, verify=verify_ssl)
    except Exception as exc:
        return _result(False, action, error=f"cPanel request failed: {type(exc).__name__}: {_scrub(str(exc), [token])}")
    ok = status < 400 and (not isinstance(body, dict) or body.get("status", 1) in (1, True, "ok"))
    detail = ""
    if not ok and isinstance(body, dict):
        detail = _scrub(str(body.get("errors") or body.get("messages") or ""), [token])
    return _result(ok, action, status=status, data=body, detail=detail)


def _ssh(integration: dict[str, Any], action: str, params: dict[str, Any]) -> dict[str, Any]:
    host = get_field(integration, "host").strip()
    username = get_field(integration, "username").strip()
    password = get_field(integration, "password")
    key_path = get_field(integration, "key_path").strip()
    if not host or not username:
        return _result(False, action, error="SSH host and username are required.")
    if not password and not key_path:
        return _result(False, action, error="SSH requires a password in the vault or a private key path.")
    try:
        import paramiko  # type: ignore
    except Exception:
        return _result(False, action, error="SSH support (paramiko) is not installed in this runtime.")
    port = int(get_field(integration, "port") or 22)
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        client.connect(hostname=host, port=port, username=username, password=password or None, key_filename=key_path or None, timeout=15, banner_timeout=15, auth_timeout=15, look_for_keys=not bool(password), allow_agent=False)
        if action == "test":
            return _result(True, action, detail=f"SSH connection established to {username}@{host}:{port}.", data={"host": host, "port": port, "username": username})
        if action == "run_command":
            command = str(params.get("command") or "").strip()
            if not command:
                raise ValueError("command is required.")
            _stdin, stdout, stderr = client.exec_command(command, timeout=int(params.get("timeout") or 30))
            out = stdout.read(20000).decode("utf-8", "replace")
            err = stderr.read(6000).decode("utf-8", "replace")
            code = stdout.channel.recv_exit_status()
            return _result(code == 0, action, data={"exit_code": code, "stdout": out, "stderr": err}, detail=("" if code == 0 else f"Remote command exited with {code}"))
        sftp = client.open_sftp()
        try:
            if action == "list_files":
                path = str(params.get("path") or ".")
                entries = [{"name": item.filename, "size": item.st_size, "is_dir": bool(item.st_mode & 0o170000 == 0o040000), "mtime": item.st_mtime} for item in sftp.listdir_attr(path)]
                return _result(True, action, data={"path": path, "entries": entries})
            if action == "read_file":
                path = str(params.get("path") or "").strip()
                if not path:
                    raise ValueError("path is required.")
                with sftp.open(path, "rb") as handle:
                    content = handle.read(131072).decode("utf-8", "replace")
                return _result(True, action, data={"path": path, "content": content})
            if action == "write_file":
                path = str(params.get("path") or "").strip()
                if not path:
                    raise ValueError("path is required.")
                with sftp.open(path, "wb") as handle:
                    handle.write(str(params.get("content") or "").encode("utf-8"))
                return _result(True, action, data={"path": path, "bytes": len(str(params.get("content") or "").encode("utf-8"))})
            raise ValueError(f"Unsupported SSH action: {action}")
        finally:
            sftp.close()
    except ValueError:
        raise
    except Exception as exc:
        return _result(False, action, error=_scrub(f"SSH request failed: {type(exc).__name__}: {exc}", [password]))
    finally:
        try:
            client.close()
        except Exception:
            pass


GAME_SKIP_DIRS = {".git", "Library", "Temp", "obj", "Intermediate", "Binaries", "Saved", ".vs", ".idea", "node_modules", ".godot/imported"}


def _game_engine(integration: dict[str, Any], action: str, params: dict[str, Any]) -> dict[str, Any]:
    raw_root = str(params.get("path_root") or get_field(integration, "project_path") or "").strip()
    if not raw_root:
        return _result(False, action, error="Game project folder is required.")
    root = Path(raw_root).expanduser().resolve()
    if not root.is_dir():
        return _result(False, action, error=f"Game project folder does not exist: {root}")
    hint = (get_field(integration, "engine") or "auto").strip().lower()
    editor_path = get_field(integration, "editor_path").strip()
    unity_version_file = root / "ProjectSettings" / "ProjectVersion.txt"
    uprojects = sorted(root.glob("*.uproject"))
    godot_file = root / "project.godot"
    detected = "unknown"
    version = ""
    if hint in {"auto", "unity"} and (unity_version_file.is_file() or (root / "Assets").is_dir()):
        detected = "unity"
        if unity_version_file.is_file():
            match = __import__("re").search(r"m_EditorVersion:\s*(\S+)", unity_version_file.read_text(encoding="utf-8", errors="replace"))
            version = match.group(1) if match else ""
    elif hint in {"auto", "unreal", "ue"} and uprojects:
        detected = "unreal"
        try:
            import json as _json

            info = _json.loads(uprojects[0].read_text(encoding="utf-8", errors="replace"))
            version = str(info.get("EngineAssociation") or "")
        except Exception:
            version = ""
    elif hint in {"auto", "godot"} and godot_file.is_file():
        detected = "godot"
        try:
            for line in godot_file.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("config/features"):
                    version = line.split("=", 1)[1].strip()
                    break
        except OSError:
            version = ""
    editor_exists = bool(editor_path) and Path(editor_path).expanduser().is_file()
    if action == "detect":
        setup_hints = {
            "unity": "Open this folder in Unity or use an MCP bridge (for example mcp-unity) inside Unity; Studio agents can also edit Assets/ scripts directly.",
            "unreal": "Open the .uproject with Unreal Editor or enable an Unreal MCP/editor scripting plugin; Studio agents can edit Source/ and Config/ files directly.",
            "godot": "Open project.godot in Godot or enable a Godot MCP plugin; Studio agents can edit GDScript and scene files directly.",
        }
        return _result(detected != "unknown", action, data={"engine": detected, "version": version, "project_path": str(root), "editor_path": editor_path, "editor_found": editor_exists, "uproject": uprojects[0].name if uprojects else "", "mcp_hint": setup_hints.get(detected, "No Unity, Unreal or Godot project markers were found in this folder.")})
    if action == "inspect":
        files = [item for item in _game_list(root, "")][:60]
        counts: dict[str, int] = {}
        for item in files:
            suffix = Path(item["path"]).suffix.lower() or "(none)"
            counts[suffix] = counts.get(suffix, 0) + 1
        return _result(True, action, data={"engine": detected, "version": version, "project_path": str(root), "file_count": len(files), "extensions": counts, "sample_files": [item["path"] for item in files[:15]]})
    if action == "list_files":
        files = _game_list(root, str(params.get("subdir") or ""))
        wanted = str(params.get("category") or "").strip().lower()
        if wanted == "scripts":
            patterns = (".cs", ".cpp", ".h", ".hpp", ".gd", ".py", ".ts", ".js")
            files = [item for item in files if Path(item["path"]).suffix.lower() in patterns]
        elif wanted == "scenes":
            patterns = (".unity", ".uasset", ".umap", ".tscn", ".tres", ".prefab")
            files = [item for item in files if Path(item["path"]).suffix.lower() in patterns]
        return _result(True, action, data={"engine": detected, "project_path": str(root), "files": files[:300], "count": len(files)})
    target_rel = str(params.get("path") or "").replace("\\", "/").strip()
    if not target_rel:
        raise ValueError("path is required.")
    target = (root / target_rel).resolve()
    if target != root and root not in target.parents:
        raise ValueError("Game file path escapes the project root.")
    if action == "read_file":
        if not target.is_file():
            return _result(False, action, error=f"File not found: {target_rel}")
        text = target.read_bytes()[:200_000].decode("utf-8", "replace")
        return _result(True, action, data={"engine": detected, "path": target_rel, "content": text})
    if action == "write_file":
        content = str(params.get("content") or "")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return _result(True, action, data={"engine": detected, "path": target_rel, "bytes": len(content.encode("utf-8"))})
    raise ValueError(f"Unsupported game engine action: {action}")


def _game_list(root: Path, subdir: str, limit: int = 400) -> list[dict[str, Any]]:
    base = (root / subdir).resolve() if subdir else root
    if base != root and root not in base.parents:
        raise ValueError("subdir escapes the game project.")
    items: list[dict[str, Any]] = []
    if not base.is_dir():
        return items
    for current, dirs, files in os.walk(base):
        dirs[:] = [name for name in dirs if name not in GAME_SKIP_DIRS]
        for name in files:
            full = Path(current) / name
            try:
                stat = full.stat()
            except OSError:
                continue
            items.append({"path": full.relative_to(root).as_posix(), "size": stat.st_size})
            if len(items) >= limit:
                return sorted(items, key=lambda item: item["path"])
    return sorted(items, key=lambda item: item["path"])


def _github(integration: dict[str, Any], action: str, params: dict[str, Any]) -> dict[str, Any]:
    token = get_field(integration, "token")
    if not token:
        return _result(False, action, error="GitHub token is not stored. Add a GitHub personal access token in Connectors or save GITHUB_TOKEN in the Env Vault.")
    base = (get_field(integration, "base_url") or "https://api.github.com").rstrip("/")
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "NeuroForge-Studio",
    }

    def repo_parts() -> tuple[str, str]:
        repo = str(params.get("repo") or "").strip("/")
        owner = str(params.get("owner") or "").strip()
        name = str(params.get("name") or params.get("repo_name") or "").strip()
        if "/" in repo:
            owner, name = repo.split("/", 1)
        if not owner or not name:
            raise ValueError("owner and repo are required (or repo='owner/name').")
        return owner, name

    if action in {"test", "get_user", "get_profile"}:
        status, body = _http("GET", f"{base}/user", headers=headers)
    elif action == "list_repos":
        username = str(params.get("username") or get_field(integration, "username") or "").strip()
        path = f"/users/{username}/repos" if username else "/user/repos"
        status, body = _http("GET", f"{base}{path}", headers=headers, params={"per_page": int(params.get("per_page") or 20), "sort": str(params.get("sort") or "updated")})
    elif action == "get_repo":
        owner, name = repo_parts()
        status, body = _http("GET", f"{base}/repos/{owner}/{name}", headers=headers)
    elif action == "list_issues":
        owner, name = repo_parts()
        status, body = _http("GET", f"{base}/repos/{owner}/{name}/issues", headers=headers, params={"state": str(params.get("state") or "open"), "per_page": int(params.get("per_page") or 20)})
    elif action == "create_issue":
        owner, name = repo_parts()
        title = str(params.get("title") or "").strip()
        if not title:
            raise ValueError("title is required.")
        payload: dict[str, Any] = {"title": title[:256], "body": str(params.get("body") or "")[:20000]}
        labels = params.get("labels")
        if isinstance(labels, list) and labels:
            payload["labels"] = [str(item) for item in labels[:10]]
        status, body = _http("POST", f"{base}/repos/{owner}/{name}/issues", headers=headers, json_body=payload)
    elif action == "create_comment":
        owner, name = repo_parts()
        number = params.get("number") or params.get("issue_number")
        text = str(params.get("body") or params.get("comment") or "").strip()
        if not number or not text:
            raise ValueError("number and body are required.")
        status, body = _http("POST", f"{base}/repos/{owner}/{name}/issues/{int(number)}/comments", headers=headers, json_body={"body": text[:20000]})
    elif action == "list_pull_requests":
        owner, name = repo_parts()
        status, body = _http("GET", f"{base}/repos/{owner}/{name}/pulls", headers=headers, params={"state": str(params.get("state") or "open"), "per_page": int(params.get("per_page") or 20)})
    elif action == "create_pull_request":
        owner, name = repo_parts()
        title = str(params.get("title") or "").strip()
        head = str(params.get("head") or "").strip()
        base_branch = str(params.get("base") or "").strip()
        if not title or not head or not base_branch:
            raise ValueError("title, head and base are required.")
        status, body = _http("POST", f"{base}/repos/{owner}/{name}/pulls", headers=headers, json_body={"title": title[:256], "head": head, "base": base_branch, "body": str(params.get("body") or "")[:20000]})
    elif action == "get_file":
        owner, name = repo_parts()
        path = str(params.get("path") or "").strip("/")
        if not path:
            raise ValueError("path is required.")
        status, body = _http("GET", f"{base}/repos/{owner}/{name}/contents/{path}", headers=headers, params={"ref": str(params["ref"])} if params.get("ref") else None)
    else:
        raise ValueError(f"Unsupported GitHub action: {action}")
    detail = ""
    if status >= 400:
        detail = _scrub(str(body.get("message") if isinstance(body, dict) else body), [token])
    return _result(status < 400, action, status=status, data=body, detail=detail)


DISPATCH = {"telegram": _telegram, "discord": _discord, "linkedin": _linkedin, "instagram": _instagram, "cpanel": _cpanel, "ssh": _ssh, "game_engine": _game_engine, "github": _github}


def perform(integration: dict[str, Any], action: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    kind = str(integration.get("kind") or "")
    handler = DISPATCH.get(kind)
    if not handler:
        raise ValueError(f"Unsupported integration kind: {kind}")
    action = action.strip()
    allowed = KINDS[kind]["actions"]
    if action not in allowed:
        raise ValueError(f"Unsupported {kind} action: {action}. Allowed: {', '.join(allowed)}")
    return handler(integration, action, params or {})
