"""FunASR streaming microphone input for BigFatFish.

The Tk main process never talks to the microphone.  The independent FunASR
service (port 50122) owns the input device and streams partial/final text as
newline-delimited JSON; this module turns those events into callbacks for the
chat window.
"""
from __future__ import annotations

import json
import os
import threading
import urllib.request

FUNASR_URL = os.environ.get("BLUEFISH_FUNASR_URL", "http://127.0.0.1:50122").rstrip("/")


def funasr_service_available(timeout: float = 0.25) -> bool:
    try:
        with urllib.request.urlopen(FUNASR_URL + "/health", timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        return bool(data.get("ok")) and bool(data.get("ready", True))
    except Exception:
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
