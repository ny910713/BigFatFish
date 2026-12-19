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
import base64
import binascii
import io
import json
import os
import re
import secrets
import socket
import tempfile
import threading
import time
import uuid
import wave
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlencode, urlparse

from . import hardware
from .paths import APP_VERSION

PAIR_SESSION_TTL = 180.0
PAIR_REQUEST_TTL = 180.0
DEVICE_ACTIVE_SECONDS = 90.0
MAX_BODY_BYTES = 64 * 1024
MAX_LINK_AUDIO_BYTES = 2 * 1024 * 1024
MAX_LINK_VISION_BYTES = 10 * 1024 * 1024
MAX_LINK_TEXT_CHARS = 1800
_DEFAULT_PORT = 51500
PC_TTS_LABELS = {
    "pc_cosyvoice": "CosyVoice2 (PC端)",
    "pc_melotts": "MeloTTS (PC端)",
}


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

    def _read_json(self, max_bytes: int = MAX_BODY_BYTES) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            raise ValueError("invalid_content_length")
        if length <= 0:
            return {}
        if length > max_bytes:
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
            if path == "/api/link/asr":
                body = self._read_json(MAX_LINK_AUDIO_BYTES)
                device_id, token = self._device_credentials(body)
                status, payload = self.service.asr_from_device(body, device_id, token)
                self._json(status, payload)
                return
            if path == "/api/link/tts":
                body = self._read_json(MAX_BODY_BYTES)
                device_id, token = self._device_credentials(body)
                status, payload = self.service.tts_from_device(body, device_id, token)
                self._json(status, payload)
                return
            if path == "/api/link/tts/stream":
                body = self._read_json(MAX_BODY_BYTES)
                device_id, token = self._device_credentials(body)
                self._stream_tts(body, device_id, token)
                return
            if path == "/api/link/tts/cancel":
                body = self._read_json(MAX_BODY_BYTES)
                device_id, token = self._device_credentials(body)
                status, payload = self.service.cancel_tts_stream(
                    body, device_id, token)
                self._json(status, payload)
                return
            if path == "/api/link/vision":
                body = self._read_json(MAX_LINK_VISION_BYTES)
                device_id, token = self._device_credentials(body)
                status, payload = self.service.vision_from_device(body, device_id, token)
                self._json(status, payload)
                return
            if path == "/api/link/image":
                body = self._read_json(MAX_BODY_BYTES)
                device_id, token = self._device_credentials(body)
                status, payload = self.service.image_from_device(body, device_id, token)
                self._json(status, payload)
                return
            if path == "/api/link/device/ping":
                body = self._read_json()
                device_id, token = self._device_credentials(body)
                status, payload = self.service.ping_device(device_id, token)
                self._json(status, payload)
                return
            if path == "/api/link/chat":
                body = self._read_json()
                device_id, token = self._device_credentials(body)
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

    def _device_credentials(self, body: dict) -> tuple[str, str]:
        """Read the paired-device credentials from JSON fields/headers."""
        device_id = str(
            body.get("deviceId") or body.get("id")
            or self.headers.get("X-Device-Id") or "")
        token = str(body.get("token") or "")
        auth = str(self.headers.get("Authorization") or "")
        if not token and auth.lower().startswith("bearer "):
            token = auth[7:].strip()
        return device_id, token

    def _stream_tts(self, body: dict, device_id: str, token: str) -> None:
        """Stream one reply as chunked NDJSON events carrying PCM16 slices."""
        status, spec = self.service.open_tts_stream(body, device_id, token)
        if status != 200:
            self._json(status, spec)
            return
        stream_id = str(spec["streamId"])
        stop_event = spec["stop"]
        iterator = None
        started = False

        def emit(event: dict) -> bool:
            line = (json.dumps(event, ensure_ascii=False, separators=(",", ":"))
                    + "\n").encode("utf-8")
            try:
                self.wfile.write(("%X\r\n" % len(line)).encode("ascii"))
                self.wfile.write(line)
                self.wfile.write(b"\r\n")
                self.wfile.flush()
                return True
            except (BrokenPipeError, ConnectionResetError, OSError):
                stop_event.set()
                return False

        try:
            iterator = self.service.iter_tts_stream_pcm(spec)
            try:
                sample_rate, first_pcm = next(iterator)
            except StopIteration:
                if stop_event.is_set():
                    self._json(409, {"ok": False, "error": "tts_cancelled"})
                else:
                    self._json(502, {"ok": False, "error": "tts_failed",
                                     "detail": "电脑端语音服务没有返回音频"})
                return
            except Exception as exc:  # noqa: BLE001
                self.service.log_exception("tts stream", exc)
                detail = str(exc or "语音合成失败").strip()[:400]
                self._json(502, {"ok": False, "error": "tts_failed",
                                 "detail": detail})
                return

            self.send_response(200)
            self.send_header("Content-Type",
                             "application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Connection", "close")
            self.end_headers()
            started = True

            def audio_event(seq: int, pcm: bytes) -> dict:
                return {
                    "type": "audio", "seq": seq,
                    "pcm": base64.b64encode(pcm).decode("ascii"),
                    "samples": len(pcm) // 2,
                    "durationMs": round(len(pcm) / 2 / max(1, sample_rate) * 1000, 1),
                }

            if not emit({"type": "start", "streamId": stream_id,
                         "engine": spec["engine"], "label": spec["label"],
                         "format": "pcm_s16le", "sampleRate": sample_rate,
                         "channels": 1, "seq": 0}):
                return
            seq = 1
            if not emit(audio_event(seq, first_pcm)):
                return
            for next_rate, pcm in iterator:
                if stop_event.is_set():
                    break
                if int(next_rate) != int(sample_rate):
                    raise RuntimeError("音频流的采样率发生了变化")
                seq += 1
                if not emit(audio_event(seq, pcm)):
                    return
            emit({"type": "done", "seq": seq, "chunks": seq,
                  "cancelled": bool(stop_event.is_set())})
        except Exception as exc:  # noqa: BLE001
            if not started:
                self.service.log_exception("tts stream", exc)
                detail = str(exc or "语音合成失败").strip()[:400]
                self._json(502, {"ok": False, "error": "tts_failed",
                                 "detail": detail})
            else:
                stop_event.set()
                emit({"type": "error", "seq": seq if "seq" in locals() else 0,
                      "error": "tts_failed",
                      "detail": str(exc or "语音合成失败").strip()[:400]})
        finally:
            if iterator is not None:
                try:
                    iterator.close()
                except Exception:
                    pass
            self.service.close_tts_stream(stream_id)
            if started:
                try:
                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass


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
        self._tts_streams_lock = threading.Lock()
        self._tts_streams: dict[str, dict] = {}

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

    # ------------------------------------------------------------ capabilities
    def capabilities_payload(self) -> dict:
        """Return the live subset of PC services a paired phone may use.

        This is intentionally built from the running managers rather than a
        cached version string.  In particular a local LLM may have a text
        server on one port and a dedicated vision server (vision GGUF +
        mmproj) on another; ``vision_ready`` covers both layouts.
        """
        services = getattr(self.app, "local_services", None)
        voice = getattr(self.app, "voice", None)

        def running(key: str) -> bool:
            try:
                return bool(services is not None and services.running(key))
            except Exception:
                return False

        asr_available = running("asr")
        cosy_available = running("tts")
        melo_available = running("melo")
        image_available = running("image")
        # The manager health cache can be behind a just-started service.
        # Direct probes are short and keep the phone menu truthful.
        try:
            if not asr_available:
                from . import speech_input
                asr_available = bool(speech_input.funasr_service_available(timeout=0.2))
        except Exception:
            pass
        try:
            if not cosy_available and voice is not None:
                cosy_available = bool(voice.cosyvoice_info)
        except Exception:
            pass
        try:
            if not melo_available and voice is not None:
                info = voice.melotts_info
                melo_available = bool(info and info.get("ready") and not info.get("error"))
        except Exception:
            pass
        try:
            if not image_available:
                from . import comfyui
                image_available = bool(comfyui.online(timeout=0.4))
        except Exception:
            pass

        tts_engines = [
            {
                "id": "pc_cosyvoice",
                "engine": "cosyvoice",
                "label": PC_TTS_LABELS["pc_cosyvoice"],
                "available": cosy_available,
                "streaming": True,
            },
            {
                "id": "pc_melotts",
                "engine": "melotts",
                "label": PC_TTS_LABELS["pc_melotts"],
                "available": melo_available,
                "streaming": True,
            },
        ]
        vision = {"available": False, "ready": False, "engine": "offline",
                  "source": "unavailable", "models": []}
        llm = getattr(self.app, "llm", None)
        if llm is not None:
            try:
                ready = bool(getattr(llm, "vision_ready", False))
                available = bool(llm.vision_available())
                engine = str(llm.engine_choice() or "offline")
                dedicated = bool(getattr(llm, "vision_server_ready", False))
                main_mmproj = bool(getattr(llm, "_vision_ready", False)
                                   and getattr(llm, "local_ready", False))
                if dedicated:
                    source = "dedicated_vision_server"
                elif main_mmproj:
                    source = "main_server_mmproj"
                elif engine == "online" and available:
                    source = "online"
                else:
                    source = "unavailable"
                models = []
                for label, value in (
                    ("vision", getattr(llm, "vision_model_path", None)
                     if dedicated else (getattr(llm, "model_path", None) if main_mmproj else None)),
                ):
                    if value:
                        models.append({"role": label, "name": os.path.splitext(
                            os.path.basename(str(value)))[0]})
                try:
                    projector = str(self._cfg().get("chat.local.mmproj_path", "") or "").strip()
                except Exception:
                    projector = ""
                if projector and ready and source != "online":
                    models.append({"role": "mmproj", "name": os.path.splitext(
                        os.path.basename(projector))[0]})
                vision = {
                    "available": bool(available or ready) and engine != "offline",
                    "ready": bool(ready or dedicated or main_mmproj),
                    "engine": engine,
                    "source": source,
                    "models": models,
                }
            except Exception as exc:
                self.log_exception("capabilities vision", exc)
        return {
            "protocol": 2,
            "version": APP_VERSION,
            "generatedAt": int(time.time() * 1000),
            "services": {
                "asr": {
                    "available": asr_available,
                    "engine": "funasr",
                    "label": "FunASR (PC端)",
                    "model": "paraformer-zh-streaming",
                },
                "tts": {
                    "available": bool(cosy_available or melo_available),
                    "engines": tts_engines,
                    "streaming": {
                        "supported": True,
                        "path": "/api/link/tts/stream",
                        "cancelPath": "/api/link/tts/cancel",
                        "transport": "http-chunked",
                        "events": "application/x-ndjson",
                        "audio": "pcm_s16le",
                    },
                },
                "image": {
                    "available": image_available,
                    "engine": "comfyui",
                    "label": "ComfyUI (PC端)",
                },
            },
            "vision": vision,
        }

    @staticmethod
    def _link_service_error(status: int, payload: dict) -> tuple[int, dict]:
        """Keep the stable auth error shape returned by ping_device."""
        code = str((payload or {}).get("error") or "unauthorized")
        return status, {"ok": False, "error": code}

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
            "protocol": 2,
            "device": payload_device,
            "pc": self.pc_info(),
            "pairingEnabled": bool(self._cfg().get("link.enabled", False)),
            "capabilities": self.capabilities_payload(),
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
        # A paired phone can ask the pet in natural language to draw.  Keep
        # the same ComfyUI intent rules as the PC chat window, including the
        # explicit “帮我画一张…” / “帮我生成一张…” openings, and return the
        # real generated PNG data instead of passing the request to the LLM.
        last_user = ""
        for item in reversed(messages):
            if isinstance(item, dict) and str(item.get("role") or "") == "user":
                last_user = str(item.get("content") or item.get("text") or "").strip()
                if last_user:
                    break
        try:
            from . import comfyui
            image_req = comfyui.parse_request(last_user) if last_user else None
        except Exception as exc:
            self.log_exception("chat intent", exc)
            image_req = None
        if image_req is not None:
            return self._chat_generation_payload(image_req, device_id)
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

    def _chat_generation_payload(self, image_req, device_id: str) -> tuple[int, dict]:
        """Run one linked-chat image/sticker request on the PC ComfyUI."""
        try:
            from . import comfyui
            if not comfyui.online(timeout=1.5):
                return 503, {"ok": False, "error": "service_unavailable",
                             "service": "comfyui",
                             "detail": "电脑端 ComfyUI 未开启或未就绪"}
            if image_req.mode == "sticker":
                path = comfyui.generate_sticker(image_req.emotion, image_req.detail)
                if hasattr(self.app, "_meme_menu_cache"):
                    self.app._meme_menu_cache = None
                reply = "画好了，新的%s表情包送给你～" % image_req.emotion
            else:
                path = comfyui.generate_image(image_req.prompt)
                reply = "画好了，这张图送给你～"
            raw = Path(path).read_bytes()
            if len(raw) > 8 * 1024 * 1024:
                return 502, {"ok": False, "error": "image_too_large",
                             "detail": "生成的图片过大，无法传回手机"}
            mime = "image/png" if str(path).lower().endswith(".png") else "image/jpeg"
            return 200, {
                "ok": True, "reply": reply, "deviceId": str(device_id),
                "generated": {
                    "kind": image_req.mode,
                    "mime": mime,
                    "data": base64.b64encode(raw).decode("ascii"),
                    "name": Path(path).name,
                    "emotion": image_req.emotion,
                },
            }
        except Exception as exc:
            self.log_exception("chat generation", exc)
            return 502, {"ok": False, "error": "image_failed",
                         "detail": str(exc or "ComfyUI 生成失败")[:400]}

    # ---------------------------------------------------- paired PC services
    def _authenticated_remote(self, device_id: str, token: str):
        status, payload = self.ping_device(device_id, token)
        if status != 200:
            return self._link_service_error(status, payload)
        if not bool(self._cfg().get("link.enabled", False)):
            return 403, {"ok": False, "error": "link_disabled"}
        return None

    @staticmethod
    def _wav_to_pcm16_bytes(wav_bytes: bytes) -> tuple[bytes, int]:
        """Decode the mono/stereo PCM16 WAV returned by local TTS services."""
        try:
            with wave.open(io.BytesIO(wav_bytes), "rb") as stream:
                channels = int(stream.getnchannels())
                width = int(stream.getsampwidth())
                rate = int(stream.getframerate())
                frames = stream.readframes(stream.getnframes())
        except Exception as exc:
            raise RuntimeError("电脑端语音服务返回的不是有效的 WAV 音频") from exc
        if channels not in (1, 2) or width != 2 or not (8000 <= rate <= 96000):
            raise RuntimeError("电脑端语音服务返回了不支持的音频格式")
        if channels == 2:
            count = len(frames) // 4
            mono = bytearray(count * 2)
            for index in range(count):
                left = int.from_bytes(frames[index * 4:index * 4 + 2], "little", signed=True)
                right = int.from_bytes(frames[index * 4 + 2:index * 4 + 4], "little", signed=True)
                value = max(-32768, min(32767, int((left + right) / 2)))
                mono[index * 2:index * 2 + 2] = value.to_bytes(2, "little", signed=True)
            frames = bytes(mono)
        if not frames:
            raise RuntimeError("电脑端语音服务没有返回音频")
        return bytes(frames), rate

    @staticmethod
    def _wav_to_pcm16(wav_bytes: bytes) -> tuple[str, int]:
        """Compatibility form used by the original whole-sentence endpoint."""
        frames, rate = LinkService._wav_to_pcm16_bytes(wav_bytes)
        return base64.b64encode(frames).decode("ascii"), rate

    def tts_from_device(self, body: dict, device_id: str, token: str) -> tuple[int, dict]:
        """Synthesize on the explicitly selected PC service and return PCM16.

        The request never falls back to another engine: a PC choice is only
        successful when that named service is running and produced audio.
        The Android AudioTrack can then play the same PCM format it uses for
        built-in Piper/MeloTTS without shipping a second audio stack.
        """
        denied = self._authenticated_remote(device_id, token)
        if denied is not None:
            return denied
        engine = str(body.get("engine") or "").strip().lower()
        if engine not in PC_TTS_LABELS:
            return 400, {"ok": False, "error": "unsupported_tts_engine"}
        text = str(body.get("text") or "").strip()
        if not text:
            return 400, {"ok": False, "error": "empty_text"}
        text = text[:MAX_LINK_TEXT_CHARS]
        try:
            rate_offset = max(-10, min(10, int(body.get("rate") or 0)))
        except (TypeError, ValueError):
            rate_offset = 0
        speed = max(0.6, min(1.6, 1.0 + rate_offset * 0.05))
        voice = getattr(self.app, "voice", None)
        if voice is None:
            return 503, {"ok": False, "error": "service_unavailable",
                         "detail": "电脑端语音服务尚未初始化"}
        try:
            if engine == "pc_cosyvoice":
                info = voice.cosyvoice_info
                if not info:
                    return 503, {"ok": False, "error": "service_unavailable",
                                 "service": "cosyvoice",
                                 "detail": "CosyVoice2 (PC端) 未开启或未就绪"}
                speaker = str(self._cfg().get("voice.cosyvoice_speaker", "") or "")
                wav = voice.cosyvoice_client().synthesize(
                    text, speed=speed, speaker=speaker)
            else:
                info = voice.melotts_info
                if not info or info.get("error") or not info.get("ready"):
                    return 503, {"ok": False, "error": "service_unavailable",
                                 "service": "melotts",
                                 "detail": "MeloTTS (PC端) 未开启或未就绪"}
                from .melotts import normalize_voice
                requested = str(body.get("voice") or "").strip()
                voice_name = normalize_voice(requested) if requested else voice.melotts_voice()
                wav = voice.melotts_client().synthesize(
                    text, speed=speed, voice=voice_name)
            pcm, sample_rate = self._wav_to_pcm16(wav)
        except Exception as exc:
            self.log_exception("tts", exc)
            detail = str(exc or "语音合成失败").strip()[:400]
            return 502, {"ok": False, "error": "tts_failed", "detail": detail}
        return 200, {
            "ok": True,
            "engine": engine,
            "label": PC_TTS_LABELS[engine],
            "format": "pcm_s16le",
            "sampleRate": sample_rate,
            "channels": 1,
            "pcm": pcm,
        }

    def open_tts_stream(self, body: dict, device_id: str,
                        token: str) -> tuple[int, dict]:
        """Validate a streaming TTS request and register its cancel token."""
        denied = self._authenticated_remote(device_id, token)
        if denied is not None:
            return denied
        engine = str(body.get("engine") or "").strip().lower()
        if engine not in PC_TTS_LABELS:
            return 400, {"ok": False, "error": "unsupported_tts_engine"}
        text = str(body.get("text") or "").strip()
        if not text:
            return 400, {"ok": False, "error": "empty_text"}
        text = text[:MAX_LINK_TEXT_CHARS]
        try:
            rate_offset = max(-10, min(10, int(body.get("rate") or 0)))
        except (TypeError, ValueError):
            rate_offset = 0
        speed = max(0.6, min(1.6, 1.0 + rate_offset * 0.05))
        voice = getattr(self.app, "voice", None)
        if voice is None:
            return 503, {"ok": False, "error": "service_unavailable",
                         "detail": "电脑端语音服务尚未初始化"}
        speaker = ""
        voice_name = ""
        try:
            if engine == "pc_cosyvoice":
                if not voice.cosyvoice_info:
                    return 503, {"ok": False, "error": "service_unavailable",
                                 "service": "cosyvoice",
                                 "detail": "CosyVoice2 (PC端) 未开启或未就绪"}
                speaker = str(self._cfg().get("voice.cosyvoice_speaker", "") or "")
            else:
                info = voice.melotts_info
                if not info or info.get("error") or not info.get("ready"):
                    return 503, {"ok": False, "error": "service_unavailable",
                                 "service": "melotts",
                                 "detail": "MeloTTS (PC端) 未开启或未就绪"}
                from .melotts import normalize_voice
                requested = str(body.get("voice") or "").strip()
                voice_name = (normalize_voice(requested) if requested
                              else voice.melotts_voice())
        except Exception as exc:  # noqa: BLE001
            self.log_exception("tts stream prepare", exc)
            return 502, {"ok": False, "error": "tts_failed",
                         "detail": str(exc or "语音合成失败").strip()[:400]}
        stream_id = uuid.uuid4().hex
        stop_event = threading.Event()
        spec = {
            "streamId": stream_id, "engine": engine,
            "label": PC_TTS_LABELS[engine], "text": text, "speed": speed,
            "speaker": speaker, "voice_name": voice_name,
            "device_id": str(device_id), "stop": stop_event,
            "created_at": time.time(),
        }
        now = time.time()
        with self._tts_streams_lock:
            for old_id, old in list(self._tts_streams.items()):
                if now - float(old.get("created_at") or 0) > 600:
                    old["stop"].set()
                    self._tts_streams.pop(old_id, None)
            self._tts_streams[stream_id] = spec
        return 200, spec

    def iter_tts_stream_pcm(self, spec: dict):
        """Yield ``(sample_rate, pcm16_bytes)`` for one linked voice reply.

        CosyVoice2 already streams WAV chunks from its local
        ``/tts_stream``.  MeloTTS has a whole-WAV endpoint, so split its text
        with the same first-short/later-grouped speech chunker used by PC
        playback, then yield each synthesized piece as soon as it is ready.
        """
        stop_event = spec["stop"]
        voice = getattr(self.app, "voice", None)
        if voice is None:
            raise RuntimeError("电脑端语音服务尚未初始化")
        engine = spec["engine"]
        if engine == "pc_cosyvoice":
            from .cosyvoice import CosyVoiceError
            client = voice.cosyvoice_client()
            emitted = False
            try:
                for wav in client.stream_synthesize(
                        spec["text"], speed=spec["speed"],
                        speaker=spec["speaker"]):
                    if stop_event.is_set():
                        return
                    pcm, rate = self._wav_to_pcm16_bytes(wav)
                    emitted = True
                    yield rate, pcm
            except CosyVoiceError:
                if emitted or stop_event.is_set():
                    raise
                # Older PC voice service has no /tts_stream: still return one
                # valid audio chunk instead of failing the new endpoint.
                wav = client.synthesize(
                    spec["text"], speed=spec["speed"],
                    speaker=spec["speaker"])
                pcm, rate = self._wav_to_pcm16_bytes(wav)
                yield rate, pcm
            return

        from .tts import StreamSpeechChunker
        chunker = StreamSpeechChunker()
        pieces = list(chunker.feed(spec["text"])) + list(chunker.flush())
        client = voice.melotts_client()
        for piece in pieces:
            if stop_event.is_set():
                return
            wav = client.synthesize(
                piece, speed=spec["speed"], voice=spec["voice_name"])
            if stop_event.is_set():
                return
            pcm, rate = self._wav_to_pcm16_bytes(wav)
            yield rate, pcm

    def cancel_tts_stream(self, body: dict, device_id: str,
                          token: str) -> tuple[int, dict]:
        """Cancel an in-flight linked TTS stream owned by this device."""
        denied = self._authenticated_remote(device_id, token)
        if denied is not None:
            return denied
        stream_id = str(body.get("streamId") or body.get("id") or "").strip()
        with self._tts_streams_lock:
            spec = self._tts_streams.get(stream_id)
        if spec is None or spec.get("device_id") != str(device_id):
            return 404, {"ok": False, "error": "stream_not_found"}
        spec["stop"].set()
        return 200, {"ok": True, "streamId": stream_id, "cancelled": True}

    def close_tts_stream(self, stream_id: str) -> None:
        """Stop and forget a linked TTS stream after its HTTP handler exits."""
        with self._tts_streams_lock:
            spec = self._tts_streams.pop(stream_id, None)
        if spec is not None:
            spec["stop"].set()

    def asr_from_device(self, body: dict, device_id: str, token: str) -> tuple[int, dict]:
        """Recognize phone microphone PCM16 through the PC FunASR service."""
        denied = self._authenticated_remote(device_id, token)
        if denied is not None:
            return denied
        try:
            sample_rate = int(body.get("sampleRate") or 16000)
        except (TypeError, ValueError):
            sample_rate = 0
        if sample_rate != 16000:
            return 400, {"ok": False, "error": "unsupported_sample_rate"}
        if str(body.get("format") or "pcm_s16le").lower() != "pcm_s16le":
            return 400, {"ok": False, "error": "unsupported_audio_format"}
        try:
            pcm = base64.b64decode(str(body.get("audio") or "").encode("ascii"),
                                   validate=True)
        except (ValueError, binascii.Error, UnicodeEncodeError):
            return 400, {"ok": False, "error": "invalid_audio"}
        if not pcm or len(pcm) < 2 or len(pcm) % 2:
            return 400, {"ok": False, "error": "invalid_audio"}
        if len(pcm) > 16000 * 2 * 35:
            return 413, {"ok": False, "error": "audio_too_large"}
        from . import speech_input
        try:
            if not speech_input.funasr_service_available(timeout=0.4):
                return 503, {"ok": False, "error": "service_unavailable",
                             "service": "asr",
                             "detail": "FunASR (PC端) 未开启或未就绪"}
            text = speech_input.funasr_transcribe_pcm(pcm, sample_rate=sample_rate)
        except Exception as exc:
            self.log_exception("asr", exc)
            detail = str(exc or "FunASR 识别失败").strip()[:400]
            return 502, {"ok": False, "error": "asr_failed", "detail": detail}
        return 200, {"ok": True, "engine": "funasr", "label": "FunASR (PC端)",
                     "text": str(text or "").strip(), "sampleRate": sample_rate}

    @staticmethod
    def _decode_image_data_url(value) -> tuple[bytes, str]:
        text = str(value or "").strip()
        match = re.match(r"^data:(image/(?:jpeg|jpg|png|webp));base64,(.+)$",
                         text, flags=re.I | re.S)
        if not match:
            raise ValueError("invalid_image")
        mime = match.group(1).lower().replace("image/jpg", "image/jpeg")
        try:
            raw = base64.b64decode(match.group(2).encode("ascii"), validate=True)
        except (ValueError, binascii.Error, UnicodeEncodeError) as exc:
            raise ValueError("invalid_image") from exc
        if not raw or len(raw) > 8 * 1024 * 1024:
            raise ValueError("invalid_image")
        return raw, mime

    @staticmethod
    def _once_generated_text(value) -> str:
        """Remove a whole answer that the local vision model emitted twice.

        Small quantized vision models occasionally repeat their complete reply
        (or the same non-empty paragraph) when the instruction itself contains
        a long persona prompt.  The request below is now short and explicit;
        this is a display safeguard for already generated duplicate text only,
        never a truncation of ordinary multi-paragraph answers.
        """
        text = re.sub(r"<think>[\s\S]*?</think>", "", str(value or "")).strip()
        if not text:
            return ""
        paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text)
                      if part.strip()]
        cleaned: list[str] = []
        for piece in paragraphs:
            if cleaned:
                compact_prev = re.sub(r"\s+", "", cleaned[-1])
                if compact_prev and compact_prev == re.sub(r"\s+", "", piece):
                    continue
            cleaned.append(piece)
        text = "\n\n".join(cleaned).strip()
        compact = re.sub(r"\s+", "", text)
        if len(compact) >= 12 and len(compact) % 2 == 0:
            half = len(compact) // 2
            if compact[:half] == compact[half:]:
                # Whitespace may have been inserted at the midpoint; recover
                # the first copy from the original formatted answer.
                seen = 0
                target = half
                for index, char in enumerate(text):
                    if not char.isspace():
                        seen += 1
                    if seen >= target:
                        first = text[:index + 1].strip()
                        if len(re.sub(r"\s+", "", first)) == half:
                            return first
                        break
        return text

    def vision_from_device(self, body: dict, device_id: str, token: str) -> tuple[int, dict]:
        """Analyze a phone image with the PC's actual loaded vision service."""
        denied = self._authenticated_remote(device_id, token)
        if denied is not None:
            return denied
        llm = getattr(self.app, "llm", None)
        if llm is None:
            return 503, {"ok": False, "error": "service_unavailable",
                         "detail": "电脑端视觉服务尚未初始化"}
        images = body.get("images")
        if not isinstance(images, list) or not images or len(images) > 2:
            return 400, {"ok": False, "error": "invalid_images"}
        decoded: list[tuple[bytes, str]] = []
        try:
            for item in images:
                decoded.append(self._decode_image_data_url(
                    item.get("data") if isinstance(item, dict) else item))
        except ValueError:
            return 400, {"ok": False, "error": "invalid_image"}
        instruction = str(body.get("instruction") or "").strip()[:6000] or (
            "请详细查看这张图片，提取其中的文字、图标、图表和关键数据，并用中文解释。")
        instruction += ("\n\n请只输出一次最终分析文案；不要复述或重复整段回答，"
                        "也不要输出分析过程、系统提示或用户请求原文。")
        files_note = []
        used = 0
        raw_files = body.get("files")
        if isinstance(raw_files, list):
            for item in raw_files:
                if not isinstance(item, dict):
                    continue
                text = str(item.get("text") or "").strip()
                if not text or used >= 10000:
                    continue
                piece = text[:max(0, 10000 - used)]
                used += len(piece)
                files_note.append("【附件：" + str(item.get("name") or "附件") +
                                  "】\n" + piece)
        prompt = instruction
        if files_note:
            prompt += "\n\n同时参考以下附件文字：\n" + "\n\n".join(files_note)
        system_prompt = str(body.get("system") or "").strip()[:3000]
        result = {"reply": "", "error": ""}
        done = threading.Event()
        temp = tempfile.TemporaryDirectory(prefix="bf-link-vision-")
        paths: list[str] = []
        try:
            for index, (raw, mime) in enumerate(decoded):
                suffix = ".png" if mime == "image/png" else (
                    ".webp" if mime == "image/webp" else ".jpg")
                path = os.path.join(temp.name, "phone-%d%s" % (index + 1, suffix))
                with open(path, "wb") as handle:
                    handle.write(raw)
                paths.append(path)

            def start() -> None:
                try:
                    context = self.app.brain.context()
                    if system_prompt:
                        context["persona_name"] = "手机端图片分析"
                        context["persona_detail"] = system_prompt
                    else:
                        persona = self.app.cfg.active_persona_data()
                        if persona:
                            context["persona_name"] = str(persona.get("name", ""))
                            context["persona_detail"] = str(persona.get("detail", ""))

                    def on_delta(_chunk: str) -> None:
                        return

                    def on_done(reply: str) -> None:
                        result["reply"] = str(reply or "")
                        done.set()

                    def on_error(error: str) -> None:
                        result["error"] = str(error or "图片分析失败")
                        done.set()

                    llm.vision_chat(paths, prompt, context, on_delta, on_done, on_error)
                except Exception as exc:
                    result["error"] = str(exc)
                    done.set()

            try:
                self.app.post(start)
            except Exception:
                start()
            if not done.wait(170.0):
                return 504, {"ok": False, "error": "vision_timeout",
                             "detail": "电脑端图片分析超时"}
            if result["error"]:
                return 502, {"ok": False, "error": "vision_failed",
                             "detail": result["error"][:400]}
            reply = self._once_generated_text(result["reply"])
            if not reply:
                return 502, {"ok": False, "error": "empty_reply",
                             "detail": "电脑端视觉模型没有返回分析内容"}
            return 200, {
                "ok": True,
                "reply": reply,
                "engine": "pc_vision",
                "source": self.capabilities_payload().get("vision", {}).get("source", ""),
            }
        finally:
            try:
                temp.cleanup()
            except Exception:
                pass

    def image_from_device(self, body: dict, device_id: str, token: str) -> tuple[int, dict]:
        """Generate with ComfyUI; parse the prompt exactly like PC chat.

        Thus “帮我生成一张…表情包” from the phone's ComfyUI action creates a
        real sticker (proper sticker prompt/storage) instead of a generic
        rectangular illustration, and ordinary draw requests still work.
        """
        denied = self._authenticated_remote(device_id, token)
        if denied is not None:
            return denied
        prompt = str(body.get("prompt") or "").strip()[:800]
        if not prompt:
            return 400, {"ok": False, "error": "empty_prompt"}
        try:
            from . import comfyui
            if not comfyui.online(timeout=0.8):
                return 503, {"ok": False, "error": "service_unavailable",
                             "service": "comfyui",
                             "detail": "ComfyUI (PC端) 未开启或未就绪"}
            image_req = comfyui.parse_request(prompt)
            if image_req is None:
                image_req = comfyui.ImageRequest("image", "其他", prompt, prompt)
            if image_req.mode == "sticker":
                path = comfyui.generate_sticker(image_req.emotion, image_req.detail)
                if hasattr(self.app, "_meme_menu_cache"):
                    self.app._meme_menu_cache = None
                reply = "画好了，新的%s表情包送给你～" % image_req.emotion
            else:
                path = comfyui.generate_image(image_req.prompt)
                reply = "画好了，这张图送给你～"
            raw = path.read_bytes()
            if len(raw) > 8 * 1024 * 1024:
                return 502, {"ok": False, "error": "image_too_large",
                             "detail": "生成的图片过大，无法传回手机"}
            mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
            return 200, {"ok": True, "engine": "comfyui",
                         "label": "ComfyUI (PC端)", "prompt": prompt,
                         "mime": mime,
                         "kind": image_req.mode, "emotion": image_req.emotion,
                         "reply": reply,
                         "data": base64.b64encode(raw).decode("ascii")}
        except Exception as exc:
            self.log_exception("image", exc)
            return 502, {"ok": False, "error": "image_failed",
                         "detail": str(exc or "ComfyUI 生成失败")[:400]}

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
            "protocol": 2,
            "pc": self.pc_info(),
            "host": self._advertise_host(),
            "port": self.port,
            "enabled": bool(self._cfg().get("link.enabled", False)),
            "capabilities": self.capabilities_payload(),
        }
