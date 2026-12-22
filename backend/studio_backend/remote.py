"""End-to-end encrypted mobile relay for NeuroForge Studio Beta.

The desktop and the phone PWA exchange commands and events through a public
MQTT-over-WebSocket broker. Everything in the payload is encrypted with
AES-256-GCM using a 256-bit pairing secret that only exists in the desktop OS
vault, the QR code and the phone's local storage. The broker only sees a random
topic, timing and ciphertext sizes. Pairing survives desktop restarts because
the topic and key are stable until the user rotates the pairing.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import ssl
import threading
from typing import Any
from urllib.parse import urlparse

from .db import now

DEFAULT_BROKER = "wss://broker.emqx.io:8084/mqtt"
TOPIC_PREFIX = "nfstudio"


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def unb64u(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def derive_key(secret: str) -> bytes:
    return hashlib.sha256(b"neuroforge-studio-mobile-v1:" + secret.encode("utf-8")).digest()


def encrypt_payload(secret: str, pairing_id: str, direction: str, payload: dict[str, Any]) -> str:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = secrets.token_bytes(12)
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    aad = f"{pairing_id}|{direction}".encode()
    ciphertext = AESGCM(derive_key(secret)).encrypt(nonce, raw, aad)
    return b64u(nonce + ciphertext)


def decrypt_payload(secret: str, pairing_id: str, direction: str, token: str) -> dict[str, Any]:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    blob = unb64u(token)
    if len(blob) < 13:
        raise ValueError("Invalid encrypted envelope.")
    nonce, ciphertext = blob[:12], blob[12:]
    aad = f"{pairing_id}|{direction}".encode()
    raw = AESGCM(derive_key(secret)).decrypt(nonce, ciphertext, aad)
    payload = json.loads(raw.decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Invalid payload type.")
    return payload


def new_pairing_material() -> dict[str, str]:
    pairing_id = "pair_" + secrets.token_hex(10)
    topic = f"{TOPIC_PREFIX}/{secrets.token_hex(14)}"
    secret = secrets.token_urlsafe(32)
    return {"pairing_id": pairing_id, "topic": topic, "secret": secret}


def build_pair_url(mobile_url: str, *, broker: str, topic: str, pairing_id: str, secret: str, label: str) -> str:
    bundle = {"v": 1, "broker": broker, "topic": topic, "pair": pairing_id, "secret": secret, "label": label}
    token = b64u(json.dumps(bundle, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    base = mobile_url.rstrip("/") + "/"
    return f"{base}#pair={token}"


def _broker_parts(broker: str) -> tuple[str, int, str]:
    parsed = urlparse(broker)
    host = parsed.hostname or "broker.emqx.io"
    port = parsed.port or (8084 if parsed.scheme == "wss" else 8083)
    path = parsed.path or "/mqtt"
    return host, port, path


def _trim_event(event: dict[str, Any]) -> dict[str, Any] | None:
    allowed = {"message.created", "agent.reply", "run.updated", "agent.retry", "interaction.updated", "interaction.created", "agents.changed", "rooms.changed", "approvals.changed", "mobile.changed"}
    event_type = event.get("type")
    if event_type not in allowed:
        return None
    payload = event.get("payload") or {}
    if event_type in {"message.created", "agent.reply"} and isinstance(payload, dict) and "id" in payload and "room_id" in payload and "message" not in payload:
        payload = {"message": payload}
    text = json.dumps(payload, ensure_ascii=False)
    if len(text) > 12000:
        # Trim oversized payloads while keeping routing fields.
        if isinstance(payload, dict) and isinstance(payload.get("message"), dict):
            message = dict(payload["message"])
            message["content"] = str(message.get("content") or "")[:2500]
            payload = {"message": message}
        elif isinstance(payload, dict) and isinstance(payload.get("run"), dict):
            run = dict(payload["run"])
            run["tasks"] = (run.get("tasks") or [])[:12]
            payload = {"run": run}
        else:
            payload = {key: payload[key] for key in list(payload)[:8]} if isinstance(payload, dict) else {}
    return {"type": event_type, "payload": payload, "at": event.get("at") or now()}


class RemoteRelay:
    """MQTT relay worker. It never encrypts or decrypts with anything but the pairing secret."""

    def __init__(self, store: Any, *, broker: str = "") -> None:
        self.store = store
        self.broker = broker or os.environ.get("STUDIO_MOBILE_BROKER") or DEFAULT_BROKER
        self._lock = threading.Lock()
        self._client: Any = None
        self._thread: threading.Thread | None = None
        self._connected = False
        self._pairing: dict[str, Any] | None = None
        self._secret: str | None = None
        self._error = ""
        self._last_connected_at = ""
        self._started = False
        self._auto_start = os.environ.get("STUDIO_REMOTE_DISABLE", "") not in {"1", "true", "yes"}
        self._device_events = 0

    # ------------------------------------------------------------------ status
    def status(self) -> dict[str, Any]:
        pairing = self._pairing or {}
        return {
            "enabled": bool(self._client is not None),
            "connected": self._connected,
            "broker": self.broker,
            "pairing_id": pairing.get("id") or pairing.get("pairing_id") or "",
            "topic": pairing.get("topic") or "",
            "last_connected_at": self._last_connected_at,
            "error": self._error,
            "events_forwarded": self._device_events,
        }

    # ----------------------------------------------------------------- startup
    def refresh_pairing(self) -> None:
        pairing = self.store.get_active_mobile_pairing()
        if not pairing:
            self.stop()
            return
        secret = self.store.get_mobile_secret(pairing["id"])
        if not secret:
            return
        changed = (self._pairing or {}).get("topic") != pairing["topic"] or self._pairing.get("id") != pairing["id"] or self._secret != secret
        self._pairing = pairing
        self._secret = secret
        if self._auto_start and (changed or not self._started):
            self._restart_client()

    def start(self) -> None:
        if not self._auto_start:
            return
        pairing = self.store.get_active_mobile_pairing()
        if not pairing:
            return
        self.refresh_pairing()

    def _restart_client(self) -> None:
        self.stop()
        if not self._pairing or not self._secret:
            return
        try:
            import paho.mqtt.client as mqtt
        except Exception as exc:
            self._error = f"MQTT relay library is unavailable: {type(exc).__name__}"
            return
        try:
            client = mqtt.Client(
                mqtt.CallbackAPIVersion.VERSION2,
                client_id=f"nfstudio-desktop-{secrets.token_hex(6)}",
                transport="websockets",
                protocol=mqtt.MQTTv311,
                clean_session=True,
            )
            parsed = urlparse(self.broker)
            client.ws_set_options(path=parsed.path or "/mqtt")
            if parsed.scheme == "wss":
                try:
                    import certifi  # type: ignore

                    client.tls_set(ca_certs=certifi.where(), cert_reqs=ssl.CERT_REQUIRED)
                except Exception:
                    client.tls_set(cert_reqs=ssl.CERT_REQUIRED)
            client.reconnect_delay_set(min_delay=1, max_delay=30)
            client.on_connect = self._on_connect
            client.on_disconnect = self._on_disconnect
            client.on_message = self._on_message
            client.on_subscribe = self._on_subscribe
            host, port, _path = _broker_parts(self.broker)
            # Never block the app on a broker timeout: paho performs the TCP/TLS
            # handshake in its own network loop and retries with backoff.
            client.connect_async(host, port, keepalive=30)
            with self._lock:
                self._client = client
                self._started = True
                self._error = ""
            client.loop_start()
        except Exception:
            self._error = "Mobile relay is temporarily offline; retrying automatically in the background."
            self._client = None

    def stop(self) -> None:
        with self._lock:
            client = self._client
            self._client = None
            self._connected = False
            self._started = False
        if client is not None:
            try:
                client.disconnect()
                client.loop_stop()
            except Exception:
                pass

    # -------------------------------------------------------------- mqtt hooks
    def _topic_up(self) -> str:
        return f"{(self._pairing or {}).get('topic', '')}/up"

    def _topic_down(self) -> str:
        return f"{(self._pairing or {}).get('topic', '')}/down"

    def _on_connect(self, client: Any, _userdata: Any, _flags: Any, reason_code: Any, _properties: Any = None) -> None:
        ok = str(reason_code) in {"Success", "0", "Normal disconnection"} or getattr(reason_code, "value", None) == 0
        self._connected = bool(ok)
        if ok:
            self._last_connected_at = now()
            self._error = ""
            client.subscribe(self._topic_up(), qos=1)
            self._publish_encrypted({"type": "desktop_status", "online": True, "label": (self._pairing or {}).get("label") or "NeuroForge Studio Beta"}, retain=True)
        else:
            self._error = f"Relay connection refused: {reason_code}"

    def _on_subscribe(self, _client: Any, _userdata: Any, _mid: Any, _reason_codes: Any, _properties: Any = None) -> None:
        # Publish again once the uplink subscription is active so a phone that
        # connected first always sees the retained online status immediately.
        if self._connected:
            self._publish_encrypted({"type": "desktop_status", "online": True, "label": (self._pairing or {}).get("label") or "NeuroForge Studio Beta"}, retain=True)

    def _on_disconnect(self, _client: Any, _userdata: Any, _flags: Any, reason_code: Any, _properties: Any = None) -> None:
        self._connected = False
        # Transient broker/network loss is expected; paho retries automatically.
        self._error = ""

    def _publish_encrypted(self, payload: dict[str, Any], *, retain: bool = False) -> bool:
        client = self._client
        pairing = self._pairing
        secret = self._secret
        if not client or not pairing or not secret:
            return False
        try:
            envelope = encrypt_payload(secret, pairing["id"], "down", payload)
            info = client.publish(self._topic_down(), envelope, qos=1, retain=retain)
            return bool(getattr(info, "rc", 0) == 0)
        except Exception as exc:
            self._error = f"Relay publish failed: {type(exc).__name__}"
            return False

    def _on_message(self, _client: Any, _userdata: Any, message: Any) -> None:
        pairing = self._pairing
        secret = self._secret
        if not pairing or not secret:
            return
        try:
            payload = decrypt_payload(secret, pairing["id"], "up", bytes(message.payload).decode("ascii"))
        except Exception:
            # Wrong-key or tampered envelopes are ignored silently.
            return
        threading.Thread(target=self._handle_up, args=(pairing, payload), daemon=True).start()

    def _handle_up(self, pairing: dict[str, Any], payload: dict[str, Any]) -> None:
        kind = str(payload.get("type") or "")
        device_id = str(payload.get("device_id") or "").strip()[:80]
        device_name = str(payload.get("device_name") or "Phone")[:80]
        try:
            if kind == "hello":
                if not device_id:
                    self._publish_encrypted({"type": "error", "error": "device_id is required"})
                    return
                device = self.store.remote_register_device(pairing["id"], device_id, device_name, str(payload.get("user_agent") or ""))
                if not device or device.get("revoked"):
                    # A revoked phone must not receive a snapshot or any further workspace data.
                    self._publish_encrypted({"type": "revoked", "device_id": device_id})
                    return
                self._publish_encrypted({"type": "welcome", "device": device, "pairing_id": pairing["id"], "snapshot": self.store.remote_snapshot(pairing["id"])})
            elif kind == "ping":
                self._publish_encrypted({"type": "pong", "at": now()})
            elif kind == "get_snapshot":
                if device_id:
                    device = self.store.remote_register_device(pairing["id"], device_id, device_name, str(payload.get("user_agent") or ""))
                    if not device or device.get("revoked"):
                        self._publish_encrypted({"type": "revoked", "device_id": device_id})
                        return
                    self.store.remote_touch_device(pairing["id"], device_id)
                self._publish_encrypted({"type": "snapshot", "snapshot": self.store.remote_snapshot(pairing["id"])})
            elif kind == "command":
                if not device_id:
                    self._publish_encrypted({"type": "error", "request_id": payload.get("request_id"), "error": "device_id is required"})
                    return
                device = self.store.remote_register_device(pairing["id"], device_id, device_name, str(payload.get("user_agent") or ""))
                if not device or device.get("revoked"):
                    self._publish_encrypted({"type": "revoked", "device_id": device_id})
                    return
                result = self.store.remote_command(pairing["id"], device_id, payload)
                self._publish_encrypted({"type": "ack", "request_id": payload.get("request_id"), "result": result})
            else:
                self._publish_encrypted({"type": "error", "error": f"Unknown message type: {kind}"})
        except Exception as exc:
            error_text = str(exc) if isinstance(exc, ValueError) else f"{type(exc).__name__}: {exc}"
            self._publish_encrypted({"type": "error", "request_id": payload.get("request_id"), "error": error_text[:400]})

    # ----------------------------------------------------------- event fan-out
    def publish_event(self, event: dict[str, Any]) -> None:
        if not self._client or not self._connected or not self._pairing:
            return
        trimmed = _trim_event(event)
        if not trimmed:
            return
        message = trimmed.get("payload", {}).get("message") if isinstance(trimmed.get("payload"), dict) else None
        room_id = None
        if isinstance(message, dict):
            room_id = message.get("room_id")
        if trimmed["type"] == "run.updated" and isinstance(trimmed.get("payload"), dict):
            room_id = trimmed["payload"].get("run", {}).get("room_id") or room_id
        if self._publish_encrypted({"type": "event", "event": trimmed, "room_id": room_id}):
            self._device_events += 1
