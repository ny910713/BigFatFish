"""FunASR streaming microphone input for BigFatFish.

The Tk main process never talks to the microphone.  The independent FunASR
service (port 50122) owns the input device and streams partial/final text as
newline-delimited JSON; this module turns those events into callbacks for the
chat window.
"""
from __future__ import annotations

import base64
import json
import os
import threading
import urllib.error
import urllib.request
from pathlib import Path

FUNASR_URL = os.environ.get("BLUEFISH_FUNASR_URL", "http://127.0.0.1:50122").rstrip("/")
FUNASR_PORT = 50122
# 部署目录：本轮安装脚本默认放 <程序>\..\PetProgram\FunASRsound。
_FUNASR_HOME_ENV = "FUNASR_HOME"


def funasr_health(timeout: float = 0.3) -> dict | None:
    """Reach the service's ``/health`` endpoint; ``None`` when nothing listens.

    During the first model load the endpoint answers with ``ok=False`` but the
    HTTP server is already up, which lets the launcher tell "starting" apart
    from "not launched".
    """
    try:
        with urllib.request.urlopen(FUNASR_URL + "/health", timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return None


def funasr_service_available(timeout: float = 0.25) -> bool:
    data = funasr_health(timeout=timeout)
    if not data:
        return False
    return bool(data.get("ok")) and bool(data.get("ready", True))


def funasr_transcribe_pcm(pcm_bytes: bytes, sample_rate: int = 16000,
                          timeout: float = 100.0) -> str:
    """Transcribe a phone utterance with the running PC FunASR service.

    The service's /listen endpoint owns the PC microphone, which is of course
    not the phone's microphone.  /transcribe accepts one already-captured
    mono PCM16 utterance instead and runs the same loaded streaming model.
    """
    body = json.dumps({
        "audio": base64.b64encode(bytes(pcm_bytes)).decode("ascii"),
        "sampleRate": int(sample_rate),
        "format": "pcm_s16le",
    }, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        FUNASR_URL + "/transcribe", data=body,
        headers={"Content-Type": "application/json; charset=utf-8",
                 "Accept": "application/json"},
        method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            parsed = json.loads(exc.read().decode("utf-8", "replace"))
            detail = str(parsed.get("detail") or parsed.get("error") or "")
        except Exception:
            pass
        raise RuntimeError("FunASR 识别失败：" + (detail or ("HTTP %s" % exc.code)))
    except Exception as exc:
        raise RuntimeError("无法连接 FunASR 服务：" + str(exc))
    if not isinstance(data, dict) or not data.get("ok"):
        detail = str((data or {}).get("detail") or (data or {}).get("error")
                     or "FunASR 没有返回可用文字") if isinstance(data, dict) else "FunASR 没有返回可用文字"
        raise RuntimeError(detail)
    return str(data.get("text") or "").strip()


def find_funasr_home() -> Path | None:
    """Locate the deployed FunASR service folder (venv + tools + caches)."""
    candidates = []
    override = str(os.environ.get(_FUNASR_HOME_ENV, "") or "").strip()
    if override:
        candidates.append(Path(override))
    try:
        from .paths import BASE_DIR
        candidates.append(BASE_DIR.parent.parent / "PetProgram" / "FunASRsound")
        candidates.append(BASE_DIR.parent / "FunASRsound")
        candidates.append(BASE_DIR / "runtime" / "funasr")
    except Exception:
        pass
    candidates.append(Path(r"E:\Program\PetProgram\FunASRsound"))
    for candidate in candidates:
        try:
            if candidate.is_dir():
                return candidate
        except OSError:
            continue
    return candidates[0] if candidates else None


def funasr_python(home: Path | None = None) -> Path | None:
    home = home or find_funasr_home()
    if home is None:
        return None
    for relative in ((".venv", "Scripts", "python.exe"),
                     ("venv", "Scripts", "python.exe")):
        candidate = home.joinpath(*relative)
        if candidate.is_file():
            return candidate
    return None


def funasr_server_script(home: Path | None = None) -> Path | None:
    home = home or find_funasr_home()
    if home is not None:
        candidate = home / "tools" / "funasr_server.py"
        if candidate.is_file():
            return candidate
    try:
        from .paths import BASE_DIR
        project = BASE_DIR / "tools" / "funasr_server.py"
        if project.is_file():
            return project
    except Exception:
        pass
    return None


def funasr_installed(home: Path | None = None) -> bool:
    """True when the venv, service script and FunASR package are all present."""
    home = home or find_funasr_home()
    if home is None or funasr_python(home) is None \
            or funasr_server_script(home) is None:
        return False
    try:
        site = home / ".venv" / "Lib" / "site-packages"
        if any(site.glob("funasr-*.dist-info")):
            return True
        return (site / "funasr").is_dir()
    except OSError:
        return False


class FunASRSpeechInput:
    """Client for the independent FunASR streaming service."""

    def __init__(self, on_partial, on_final, on_state, on_error):
        self.on_partial = on_partial
        self.on_final = on_final
        self.on_state = on_state
        self.on_error = on_error
        self._thread = None
        self._resp = None
        self._stop = threading.Event()

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        if self.running:
            return True
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()
        try:
            urllib.request.urlopen(FUNASR_URL + "/stop", timeout=1).close()
        except Exception:
            pass
        resp = self._resp
        if resp is not None:
            try:
                resp.close()
            except Exception:
                pass
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=3)
        self._resp = None
        self._thread = None
        self._emit_state("stopped")

    def _run(self) -> None:
        try:
            # A manually opened microphone may stay silent for a long time.
            # Do not let the socket's read timeout close the stream; /stop or
            # closing the response is the only way it should end.
            resp = urllib.request.urlopen(FUNASR_URL + "/listen", timeout=None)
            self._resp = resp
            for raw in resp:
                if self._stop.is_set():
                    break
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except Exception:
                    continue
                kind = event.get("type")
                if kind == "ready":
                    self._emit_state("ready")
                elif kind == "hyp":
                    self._emit_partial(str(event.get("text", "") or ""))
                elif kind == "final":
                    self._emit_final(str(event.get("text", "") or ""))
                elif kind == "end":
                    reason = str(event.get("reason", "") or "closed")
                    self._emit_state("silence" if reason == "silence" else reason)
                    break
                elif kind == "error":
                    self.on_error(str(event.get("message", "") or "FunASR 识别失败"))
                    self._emit_state("error")
                    break
        except Exception as exc:
            if not self._stop.is_set():
                try:
                    self.on_error(f"FunASR 服务连接失败：{exc}")
                except Exception:
                    pass
                self._emit_state("error")
        finally:
            try:
                if self._resp is not None:
                    self._resp.close()
            except Exception:
                pass
            self._resp = None
            if not self._stop.is_set():
                self._emit_state("closed")

    def _emit_state(self, state: str) -> None:
        try:
            self.on_state(state)
        except Exception:
            pass

    def _emit_partial(self, text: str) -> None:
        if text:
            try:
                self.on_partial(text)
            except Exception:
                pass

    def _emit_final(self, text: str) -> None:
        if text:
            try:
                self.on_final(text)
            except Exception:
                pass
