"""PC-side LAN association mode.

The Android client is developed separately.  This module owns the PC half of
the protocol: a LAN HTTP service, short-lived QR pairing sessions, a PC-side
confirmation prompt, paired-device storage and a lightweight authenticated
ping endpoint for the future phone client.

Protocol v1
-----------
QR payload::

    http://<lan-ip>:<port>/api/link/pair?code=<6 digits>&token=<one-time token>

The phone reads that URL and may call ``GET /api/link/pair`` (same query
parameters) to fetch PC information before sending::

    POST /api/link/pair/request
    {"token": "...", "code": "123456", "device": {
       "id": "...", "name": "...", "platform": "Android",
       "platformVersion": "15", "appVersion": "1.5.5"}}

The PC displays the confirm dialog.  The approved device receives its device
token from::

    GET /api/link/pair/request/<request-id>

Devices can then authenticate with ``Authorization: Bearer <device-token>``
(or the simplified JSON fields) at ``POST /api/link/device/ping``.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import socket
import threading
import time
import uuid
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable
from urllib.parse import parse_qs, urlencode, urlparse

from . import hardware
from .paths import APP_VERSION

PAIR_SESSION_TTL = 180.0
PAIR_REQUEST_TTL = 180.0
DEVICE_ACTIVE_SECONDS = 90.0
MAX_BODY_BYTES = 64 * 1024
_DEFAULT_PORT = 51500


@dataclass
class _PairingSession:
    token: str
    code: str
    created_at: float
    expires_at: float
    host: str
    port: int
    payload: str


@dataclass
class _PairRequest:
    id: str
    code: str
    device: dict
    ip: str
    created_at: float
    expires_at: float
    status: str = "pending"
    reason: str = ""
    device_id: str = ""
    device_token: str = ""


class _LinkHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, handler, service: "LinkService") -> None:
        super().__init__(address, handler)
        self.service = service


class _LinkHTTPHandler(BaseHTTPRequestHandler):
    """Small JSON API used by the Android client."""

    server_version = "BigFatFishLink/1"
    protocol_version = "HTTP/1.1"

    @property
    def service(self) -> "LinkService":
        return self.server.service  # type: ignore[attr-defined]

    # ------------------------------------------------------------- responses
    def _json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers",
                         "Content-Type, Authorization, X-Device-Id")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass

    def _error(self, status: int, code: str, detail: str = "") -> None:
        payload = {"ok": False, "error": code}
        if detail:
            payload["detail"] = detail
        self._json(status, payload)

    def _read_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            raise ValueError("invalid_content_length")
        if length <= 0:
            return {}
        if length > MAX_BODY_BYTES:
            raise ValueError("body_too_large")
        raw = self.rfile.read(length)
        try:
            value = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ValueError("invalid_json")
        if not isinstance(value, dict):
            raise ValueError("json_object_required")
        return value

    def _client_ip(self) -> str:
        try:
            ip = str(self.client_address[0])
        except Exception:
            return ""
        if ip.startswith("::ffff:"):
            ip = ip[7:]
        return ip

    def log_message(self, fmt: str, *args) -> None:  # noqa: A002
        return

    # ---------------------------------------------------------------- routes
    def do_OPTIONS(self) -> None:
        self._json(204, {})

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        try:
            if path == "/api/link/health":
                self._json(200, self.service.health_payload())
                return
            if path == "/api/link/info":
                self._json(200, self.service.info_payload())
                return
            if path == "/api/link/pair":
                query = parse_qs(parsed.query)
                code = (query.get("code") or query.get("c") or [""])[0]
                token = (query.get("token") or query.get("t") or [""])[0]
                status, payload = self.service.pair_info(str(code), str(token))
                self._json(status, payload)
                return
            if path.startswith("/api/link/pair/request/"):
                request_id = path.rsplit("/", 1)[-1]
                status, payload = self.service.poll_request(request_id)
                self._json(status, payload)
                return
            self._error(404, "not_found")
        except Exception as exc:
            self.service.log_exception("link GET", exc)
            self._error(500, "internal_error")

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        try:
            if path == "/api/link/pair/request":
                body = self._read_json()
                status, payload = self.service.request_pairing(
                    body, self._client_ip())
                self._json(status, payload)
                return
            if path.startswith("/api/link/pair/request/") and path.endswith("/cancel"):
                parts = path.split("/")
                if len(parts) >= 6:
                    request_id = parts[-2]
                    status, payload = self.service.cancel_request(request_id)
                    self._json(status, payload)
                    return
            if path == "/api/link/device/ping":
                body = self._read_json()
                device_id = str(body.get("deviceId") or body.get("id")
                                or self.headers.get("X-Device-Id") or "")
                token = str(body.get("token") or "")
                auth = str(self.headers.get("Authorization") or "")
                if not token and auth.lower().startswith("bearer "):
                    token = auth[7:].strip()
                status, payload = self.service.ping_device(device_id, token)
                self._json(status, payload)
                return
            if path == "/api/link/chat":
                body = self._read_json()
                device_id = str(body.get("deviceId") or body.get("id")
                                or self.headers.get("X-Device-Id") or "")
                token = str(body.get("token") or "")
                auth = str(self.headers.get("Authorization") or "")
                if not token and auth.lower().startswith("bearer "):
                    token = auth[7:].strip()
                status, payload = self.service.chat_from_device(
                    body.get("messages"), device_id, token)
                self._json(status, payload)
                return
            self._error(404, "not_found")
        except ValueError as exc:
            self._error(400, str(exc) or "bad_request")
        except Exception as exc:
            self.service.log_exception("link POST", exc)
            self._error(500, "internal_error")


class LinkService:
    """Lifecycle, pairing state and paired-device storage for link mode."""

    def __init__(self, app, on_pair_request: Callable[[str], None] | None = None,
                 on_change: Callable[[], None] | None = None) -> None:
        self.app = app
        self._notify_pair_request = on_pair_request
        self._notify_change = on_change
        self._lock = threading.RLock()
        self._httpd: _LinkHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._port = 0
        self._error = ""
        self._session: _PairingSession | None = None
        self._requests: dict[str, _PairRequest] = {}
        self._last_seen: dict[str, float] = {}
        self._pc_cache: dict | None = None
        self._devices: list[dict] = self._load_devices()
        self._bind_host = os.environ.get("BLUEFISH_LINK_BIND", "0.0.0.0").strip()
        self._host_override = os.environ.get("BLUEFISH_LINK_HOST", "").strip()

    # --------------------------------------------------------------- helpers
    def _cfg(self):
        return self.app.cfg

    def _log(self, text: str) -> None:
        try:
            log = getattr(self.app, "_log", None)
            if callable(log):
                log(str(text))
        except Exception:
            pass

    def log_exception(self, where: str, exc: Exception) -> None:
        self._log(f"link {where} failed: {type(exc).__name__}: {exc}")

    @staticmethod
    def _clean_text(value, limit: int, fallback: str = "") -> str:
        text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or "")).strip()
        return (text[:limit] or fallback)

    @staticmethod
    def _clean_client_id(value) -> str:
        text = str(value or "").strip()
        text = re.sub(r"[^A-Za-z0-9_.:-]", "", text)[:64]
        return text

    def _device_cfg(self) -> list[dict]:
        raw = self._cfg().get("link.devices", [])
        return raw if isinstance(raw, list) else []

    def _load_devices(self) -> list[dict]:
        devices: list[dict] = []
        for item in self._device_cfg():
            if not isinstance(item, dict):
                continue
            did = str(item.get("id") or "").strip()
            if not did:
                did = uuid.uuid4().hex[:12]
            device = dict(item)
            device["id"] = did
            device["name"] = self._clean_text(device.get("name"), 80, "手机")
            device["platform"] = self._clean_text(
                device.get("platform"), 40, "Android")
            device["platform_version"] = self._clean_text(
                device.get("platform_version"), 40)
            device["app_version"] = self._clean_text(
                device.get("app_version"), 40)
            device["ip"] = self._clean_text(device.get("ip"), 64)
            device["client_id"] = self._clean_client_id(
                device.get("client_id"))
            device["token_hash"] = str(device.get("token_hash") or "")
            devices.append(device)
        return devices

    def _save_devices_locked(self) -> None:
        cfg = self._cfg()
        cfg.set("link.devices", [dict(item) for item in self._devices])
        cfg.save()

    def _notify_ui_change(self) -> None:
        callback = self._notify_change
        if callable(callback):
            try:
                callback()
            except Exception:
                pass

    def _purge_locked(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        session = self._session
        if session is not None and now >= session.expires_at:
            self._session = None
        for request in self._requests.values():
            if request.status == "pending" and now >= request.expires_at:
                request.status = "expired"
                request.reason = "pairing_expired"
        stale = [
            request_id for request_id, request in self._requests.items()
            if now > request.expires_at + 600.0
        ]
        for request_id in stale:
            self._requests.pop(request_id, None)

    def _preferred_port(self) -> int:
        try:
            port = int(self._cfg().get("link.port", _DEFAULT_PORT) or _DEFAULT_PORT)
        except Exception:
            port = _DEFAULT_PORT
        return port if 1024 <= port <= 65535 else _DEFAULT_PORT

    def _advertise_host(self) -> str:
        if self._host_override:
            return self._host_override
        bind = self._bind_host
        if bind and bind not in ("0.0.0.0", "::", ""):
            return "127.0.0.1" if bind in ("localhost",) else bind
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.settimeout(0.25)
                sock.connect(("8.8.8.8", 80))
                address = str(sock.getsockname()[0] or "")
            if address and not address.startswith("127."):
                return address
        except Exception:
            pass
        try:
            for address in socket.gethostbyname_ex(socket.gethostname())[2]:
                if address and not address.startswith("127."):
                    return address
        except Exception:
            pass
        return "127.0.0.1"

    def pc_info(self) -> dict:
        with self._lock:
            if self._pc_cache is not None:
                return dict(self._pc_cache)
        try:
            memory_mb = int(hardware.total_ram_mb() or 0)
        except Exception:
            memory_mb = 0
        gpu_name = ""
        try:
            devices = list(self.app.gpu_devices() or [])
            if devices:
                gpu_name = str(devices[0].get("name") or "")
        except Exception:
            pass
        info = {
            "name": socket.gethostname(),
            "os": "Windows",
            "gpu": gpu_name,
            "memoryMb": memory_mb,
            "version": APP_VERSION,
        }
        with self._lock:
            self._pc_cache = dict(info)
        return info

    # -------------------------------------------------------------- lifecycle
    def start(self) -> bool:
        with self._lock:
            if self._httpd is not None:
                return True
            preferred = self._preferred_port()
            httpd: _LinkHTTPServer | None = None
            last_error: Exception | None = None
            chosen = preferred
            for port in range(preferred, min(65535, preferred + 10) + 1):
                try:
                    httpd = _LinkHTTPServer(
                        (self._bind_host or "0.0.0.0", port),
                        _LinkHTTPHandler, self)
                    chosen = port
                    break
                except OSError as exc:
                    last_error = exc
            if httpd is None:
                self._error = (
                    "端口被占用" if last_error else "关联服务无法启动")
                self._log("link: start failed: " + repr(last_error))
                return False
            self._httpd = httpd
            self._port = chosen
            self._error = ""
            if chosen != preferred:
                try:
                    self._cfg().set("link.port", chosen)
                    self._cfg().save()
                except Exception:
                    pass
            self._thread = threading.Thread(
                target=httpd.serve_forever, daemon=True, name="bf-link-http")
            self._thread.start()
        self._log(f"link: listening on http://{self._advertise_host()}:{chosen}")
        self._notify_ui_change()
        return True

    def stop(self) -> None:
        with self._lock:
            httpd = self._httpd
            thread = self._thread
            self._httpd = None
            self._thread = None
            self._port = 0
            self._session = None
            for request in self._requests.values():
                if request.status == "pending":
                    request.status = "canceled"
                    request.reason = "link_stopped"
            self._requests.clear()
            self._error = ""
        if httpd is not None:
            try:
                httpd.shutdown()
            except Exception:
                pass
            try:
                httpd.server_close()
            except Exception:
                pass
        if thread is not None and thread is not threading.current_thread():
            try:
                thread.join(timeout=1.0)
            except Exception:
                pass
        self._notify_ui_change()

    @property
    def running(self) -> bool:
        with self._lock:
            return self._httpd is not None

    @property
    def port(self) -> int:
        with self._lock:
            return int(self._port)

    @property
    def error(self) -> str:
        with self._lock:
            return str(self._error or "")

    # ---------------------------------------------------------------- sessions
    def create_pairing_session(self) -> dict | None:
        if not bool(self._cfg().get("link.enabled", False)):
            return None
        if not self.running and not self.start():
            return None
        host = self._advertise_host()
        try:
            port = self.port
        except Exception:
            port = 0
        if port <= 0:
            return None
        code = f"{secrets.randbelow(1000000):06d}"
        token = secrets.token_urlsafe(16)
        now = time.time()
        expires_at = now + PAIR_SESSION_TTL
        query = urlencode({"code": code, "token": token})
        payload = f"http://{host}:{port}/api/link/pair?{query}"
        session = _PairingSession(
            token=token, code=code, created_at=now,
            expires_at=expires_at, host=host, port=port, payload=payload)
        with self._lock:
            self._purge_locked(now)
            self._session = session
        return {
            "token": token,
            "code": code,
            "qr_payload": payload,
            "host": host,
            "port": port,
            "created_at": now,
            "expires_at": expires_at,
            "expires_in": PAIR_SESSION_TTL,
        }

    def current_session_public(self) -> dict | None:
        now = time.time()
        with self._lock:
            self._purge_locked(now)
            session = self._session
            if session is None:
                return None
            return {
                "code": session.code,
                "qr_payload": session.payload,
                "host": session.host,
                "port": session.port,
                "expires_in": max(0, int(round(session.expires_at - now))),
                "expires_at": int(session.expires_at),
            }

    def invalidate_pairing_session(self) -> None:
        with self._lock:
            self._session = None

    def _valid_session_locked(self, code: str, token: str,
                              now: float, *,
                              allow_code_only: bool = False
                              ) -> _PairingSession | None:
        self._purge_locked(now)
        session = self._session
        if session is None:
            return None
        if not hmac.compare_digest(
                str(code).encode("utf-8"), str(session.code).encode("utf-8")):
            return None
        if str(token):
            if not hmac.compare_digest(
                    str(token).encode("utf-8"),
                    str(session.token).encode("utf-8")):
                return None
        elif not allow_code_only:
            return None
        if now >= session.expires_at:
            self._session = None
            return None
        return session

    # ---------------------------------------------------------------- pairing
    def pair_info(self, code: str, token: str) -> tuple[int, dict]:
        now = time.time()
        with self._lock:
            session = self._valid_session_locked(
                code, token, now, allow_code_only=True)
            if session is None:
                return 403, {"ok": False, "error": "invalid_or_expired_pairing"}
            remaining = max(0, int(round(session.expires_at - now)))
            payload = {
                "ok": True,
                "protocol": 1,
                "pc": self.pc_info(),
                "pairing": {
                    "code": session.code,
                    "expiresIn": remaining,
                    "connection": "lan",
                    "connectionText": "同一 WiFi 直连",
                },
                "lanAddress": session.host,
                "host": session.host,
                "port": session.port,
            }
        return 200, payload

    def request_pairing(self, body: dict, ip: str) -> tuple[int, dict]:
        now = time.time()
        token = str(body.get("token") or body.get("t") or "").strip()
        code = str(body.get("code") or body.get("c") or "").strip()
        device_raw = body.get("device")
        if not isinstance(device_raw, dict):
            device_raw = {}
        client_id = self._clean_client_id(
            device_raw.get("id") or body.get("deviceId") or body.get("device_id"))
        name = self._clean_text(
            device_raw.get("name") or body.get("name"), 80, "手机")
        platform = self._clean_text(
            device_raw.get("platform") or body.get("platform"), 40, "Android")
        platform_version = self._clean_text(
            device_raw.get("platformVersion")
            or device_raw.get("platform_version")
            or body.get("platformVersion"), 40)
        app_version = self._clean_text(
            device_raw.get("appVersion")
            or device_raw.get("app_version")
            or body.get("appVersion"), 40)
        if not bool(self._cfg().get("link.enabled", False)):
            return 403, {"ok": False, "error": "link_disabled"}
        callback: Callable[[str], None] | None = None
        with self._lock:
            session = self._valid_session_locked(
                code, token, now, allow_code_only=True)
            if session is None:
                return 403, {"ok": False, "error": "invalid_or_expired_pairing"}
            self._purge_locked(now)
            if any(request.status == "pending"
                   for request in self._requests.values()):
                return 409, {"ok": False, "error": "another_pairing_pending"}
            request_id = secrets.token_urlsafe(10)
            device = {
                "client_id": client_id,
                "name": name,
                "platform": platform,
                "platform_version": platform_version,
                "app_version": app_version,
                "ip": self._clean_text(ip, 64),
            }
            request = _PairRequest(
                id=request_id, code=session.code, device=device,
                ip=self._clean_text(ip, 64), created_at=now,
                expires_at=now + PAIR_REQUEST_TTL)
            self._requests[request_id] = request
            # One QR can start only one pairing handshake.
            self._session = None
            callback = self._notify_pair_request
        if callable(callback):
            try:
                callback(request_id)
            except Exception as exc:
                self.log_exception("notify pair request", exc)
        return 202, {
            "ok": True,
            "requestId": request_id,
            "status": "pending",
            "expiresIn": int(PAIR_REQUEST_TTL),
        }

    def get_request(self, request_id: str) -> dict | None:
        now = time.time()
        with self._lock:
            self._purge_locked(now)
            request = self._requests.get(str(request_id))
            if request is None:
                return None
            return self._request_public_locked(request, include_token=False)

    def _request_public_locked(self, request: _PairRequest,
                               *, include_token: bool = False) -> dict:
        payload = {
            "requestId": request.id,
            "status": request.status,
            "reason": request.reason,
            "code": request.code,
            "ip": request.ip,
            "createdAt": request.created_at,
            "expiresAt": request.expires_at,
            "device": dict(request.device),
        }
        if request.device_id:
            payload["deviceId"] = request.device_id
        if include_token and request.device_token:
            payload["deviceToken"] = request.device_token
        return payload

    def poll_request(self, request_id: str) -> tuple[int, dict]:
        now = time.time()
        with self._lock:
            self._purge_locked(now)
            request = self._requests.get(str(request_id))
            if request is None:
                return 404, {"ok": False, "error": "request_not_found"}
            payload = {
                "ok": True,
                "status": request.status,
                "requestId": request.id,
            }
            if request.status == "approved":
                payload.update({
                    "deviceId": request.device_id,
                    "deviceToken": request.device_token,
                    "deviceName": request.device.get("name", ""),
                    "expiresAt": request.expires_at,
                })
            elif request.reason:
                payload["reason"] = request.reason
        return 200, payload

    def approve_request(self, request_id: str) -> dict | None:
        now = time.time()
        device_public: dict | None = None
        with self._lock:
            self._purge_locked(now)
            request = self._requests.get(str(request_id))
            if request is None or request.status != "pending":
                return None
            data = request.device or {}
            client_id = self._clean_client_id(data.get("client_id"))
            existing = None
            if client_id:
                existing = next(
                    (item for item in self._devices
                     if item.get("client_id") == client_id), None)
            token = secrets.token_urlsafe(24)
            token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
            if existing is None:
                device_id = uuid.uuid4().hex[:12]
                while any(item.get("id") == device_id for item in self._devices):
                    device_id = uuid.uuid4().hex[:12]
                existing = {"id": device_id}
                self._devices.append(existing)
            existing.update({
                "client_id": client_id,
                "name": self._clean_text(data.get("name"), 80, "手机"),
                "platform": self._clean_text(data.get("platform"), 40, "Android"),
                "platform_version": self._clean_text(
                    data.get("platform_version"), 40),
                "app_version": self._clean_text(data.get("app_version"), 40),
                "ip": self._clean_text(data.get("ip"), 64),
                "paired_at": now,
                "token_hash": token_hash,
            })
            request.status = "approved"
            request.device_id = str(existing.get("id") or "")
            request.device_token = token
            request.reason = ""
            self._last_seen[request.device_id] = now
            self._save_devices_locked()
            device_public = self._device_public_locked(existing, now)
        self._notify_ui_change()
        return device_public

    def reject_request(self, request_id: str, reason: str = "rejected") -> bool:
        with self._lock:
            request = self._requests.get(str(request_id))
            if request is None or request.status != "pending":
                return False
            self._purge_locked()
            if request.status == "pending":
                request.status = "rejected"
                request.reason = str(reason or "rejected")
        return True

    def cancel_request(self, request_id: str) -> tuple[int, dict]:
        with self._lock:
            request = self._requests.get(str(request_id))
            if request is None:
                return 404, {"ok": False, "error": "request_not_found"}
            self._purge_locked()
            if request.status == "pending":
                request.status = "canceled"
                request.reason = "phone_canceled"
            return 200, {"ok": True, "status": request.status}

    # ---------------------------------------------------------------- devices
    def _device_public_locked(self, device: dict,
                              now: float | None = None) -> dict:
        now = time.time() if now is None else now
        did = str(device.get("id") or "")
        last = float(self._last_seen.get(did, 0.0) or 0.0)
        return {
            "id": did,
            "clientId": str(device.get("client_id") or ""),
            "name": str(device.get("name") or "手机"),
            "platform": str(device.get("platform") or "Android"),
            "platformVersion": str(device.get("platform_version") or ""),
            "appVersion": str(device.get("app_version") or ""),
            "ip": str(device.get("ip") or ""),
            "pairedAt": float(device.get("paired_at") or 0.0),
            "active": bool(last and now - last <= DEVICE_ACTIVE_SECONDS),
            "lastSeen": float(last),
        }

    def public_devices(self) -> list[dict]:
        now = time.time()
        with self._lock:
            return [self._device_public_locked(item, now)
                    for item in self._devices]

    def remove_device(self, device_id: str) -> bool:
        device_id = str(device_id or "")
        removed = False
        with self._lock:
            keep = []
            for item in self._devices:
                if str(item.get("id") or "") == device_id:
                    removed = True
                else:
                    keep.append(item)
            if removed:
                self._devices = keep
                self._last_seen.pop(device_id, None)
                self._save_devices_locked()
        if removed:
            self._notify_ui_change()
        return removed

    def ping_device(self, device_id: str, token: str) -> tuple[int, dict]:
        device_id = str(device_id or "")
        token = str(token or "")
        if not device_id or not token:
            return 401, {"ok": False, "error": "unauthorized"}
        want = hashlib.sha256(token.encode("utf-8")).hexdigest()
        now = time.time()
        with self._lock:
            device = next(
                (item for item in self._devices
                 if str(item.get("id") or "") == device_id), None)
            if device is None:
                return 401, {"ok": False, "error": "unknown_device"}
            stored = str(device.get("token_hash") or "")
            if not stored or not hmac.compare_digest(
                    stored.encode("ascii"), want.encode("ascii")):
                return 401, {"ok": False, "error": "unauthorized"}
            self._last_seen[device_id] = now
            payload_device = self._device_public_locked(device, now)
        return 200, {
            "ok": True,
            "device": payload_device,
            "pc": self.pc_info(),
            "pairingEnabled": bool(self._cfg().get("link.enabled", False)),
        }

    def chat_from_device(self, messages, device_id: str, token: str) -> tuple[int, dict]:
        """Relay one phone chat turn through the PC's active LLM engine."""
        status, payload = self.ping_device(device_id, token)
        if status != 200:
            return status, payload
        if not bool(self._cfg().get("link.enabled", False)):
            return 403, {"ok": False, "error": "link_disabled"}
        if not isinstance(messages, list) or not messages:
            return 400, {"ok": False, "error": "bad_messages"}
        try:
            reply = self.app.handle_link_chat(messages)
        except Exception as exc:
            self.log_exception("chat", exc)
            detail = str(exc or "chat_failed").strip()
            if len(detail) > 400:
                detail = detail[:400]
            return 502, {"ok": False, "error": "chat_failed", "detail": detail}
        if not str(reply or "").strip():
            return 502, {"ok": False, "error": "empty_reply"}
        return 200, {
            "ok": True,
            "reply": str(reply),
            "deviceId": str(device_id),
        }

    # ------------------------------------------------------------- public data
    def public_state(self) -> dict:
        enabled = bool(self._cfg().get("link.enabled", False))
        with self._lock:
            running = self._httpd is not None
            error = str(self._error or "")
            devices = [self._device_public_locked(item)
                       for item in self._devices]
            port = self.port if running else 0
            session = self._session is not None
        if not enabled:
            status = "未启用"
        elif running:
            status = f"已关联 {len(devices)} 台"
        elif error:
            status = "启动失败"
        else:
            status = "启动中"
        return {
            "enabled": enabled,
            "status": status,
            "devices": devices,
            "service": running,
            "error": error,
            "port": port,
            "host": self._advertise_host() if running else "",
            "pairing": session,
        }

    def health_payload(self) -> dict:
        return {
            "ok": True,
            "service": "bigfatfish-link",
            "protocol": 1,
            "enabled": bool(self._cfg().get("link.enabled", False)),
            "version": APP_VERSION,
        }

    def info_payload(self) -> dict:
        return {
            "ok": True,
            "protocol": 1,
            "pc": self.pc_info(),
            "host": self._advertise_host(),
            "port": self.port,
            "enabled": bool(self._cfg().get("link.enabled", False)),
        }
