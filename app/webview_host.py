"""Python <-> BigFatFishWebHost.exe (WebView2) bridge.

The host is a small .NET Framework WinForms process that owns WebView2
windows.  Python keeps all application logic and talks to the host over
line-delimited JSON on stdin/stdout.  Pages run in WebView2 and can use
``window.chrome.webview.postMessage({...})``; the host forwards messages
back to Python here.
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import sys
from pathlib import Path
from typing import Callable

_CREATE_NO_WINDOW = 0x08000000


def _host_executable() -> Path:
    from .paths import project_root

    root = project_root()
    candidates = [
        root / "tools" / "webview_host" / "BigFatFishWebHost.exe",
        Path(sys.executable).resolve().parent / "tools" / "webview_host" / "BigFatFishWebHost.exe",
        Path(sys.executable).resolve().parent / "webview_host" / "BigFatFishWebHost.exe",
    ]
    for path in candidates:
        if path.is_file():
            return path
    return candidates[0]


class WebViewHost:
    """Owns the WebView2 helper process."""

    def __init__(self, on_event: Callable[[dict], None] | None = None,
                 user_data_dir: str | Path | None = None) -> None:
        self._on_event = on_event
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._proc: subprocess.Popen | None = None
        self._reader: threading.Thread | None = None
        self._user_data_dir = user_data_dir
        self.errors: list[str] = []

    def start(self) -> bool:
        if self._proc is not None and self._proc.poll() is None:
            return True
        host = _host_executable()
        if not host.is_file():
            self.errors.append(f"WebView2 host not found: {host}")
            return False
        cmd = [str(host)]
        if self._user_data_dir:
            data_dir = Path(self._user_data_dir)
            data_dir.mkdir(parents=True, exist_ok=True)
            cmd += ["--user-data-dir", str(data_dir)]
        try:
            self._proc = subprocess.Popen(
                cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
                errors="replace", bufsize=1,
                creationflags=_CREATE_NO_WINDOW)
        except Exception as exc:
            self.errors.append(f"failed to start WebView2 host: {exc}")
            self._proc = None
            return False
        self._reader = threading.Thread(target=self._read_loop, daemon=True,
                                        name="webview-host-reader")
        self._reader.start()
        return True

    def alive(self) -> bool:
        proc = self._proc
        return proc is not None and proc.poll() is None

    def _read_loop(self) -> None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        try:
            for line in proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except Exception:
                    self.errors.append("bad host event: " + line[:200])
                    continue
                if event.get("event") == "ready":
                    self._ready.set()
                elif event.get("event") == "error":
                    self.errors.append(str(event.get("message", "")))
                if self._on_event is not None:
                    try:
                        self._on_event(event)
                    except Exception:
                        pass
        finally:
            self._ready.clear()

    def _send(self, payload: dict) -> bool:
        proc = self._proc
        if proc is None or proc.stdin is None or proc.poll() is not None:
            return False
        line = json.dumps(payload, ensure_ascii=False)
        with self._lock:
            try:
                proc.stdin.write(line + "\n")
                proc.stdin.flush()
                return True
            except Exception:
                return False

    def open(self, window_id: str, url: str, *, x: int = 200, y: int = 160,
             width: int = 960, height: int = 740, title: str = "BigFatFish",
             frameless: bool = True, topmost: bool = False,
             show_in_taskbar: bool = True, close_on_blur: bool = False,
             shadow: bool = True, transparent: bool = False,
             no_activate: bool = False, no_activate_shadow: bool = False,
             dynamic_region: bool = False,
             min_width: int = 0, min_height: int = 0,
             icon: str = "", hide_from_capture: bool = False) -> bool:
        return self._send({
            "cmd": "open", "id": str(window_id), "url": str(url),
            "x": int(x), "y": int(y), "w": int(width), "h": int(height),
            "minWidth": max(0, int(min_width)),
            "minHeight": max(0, int(min_height)),
            "title": title, "frameless": bool(frameless),
            "topmost": bool(topmost), "showInTaskbar": bool(show_in_taskbar),
        "closeOnBlur": bool(close_on_blur), "shadow": bool(shadow),
        "transparent": bool(transparent), "noActivate": bool(no_activate),
        "noActivateShadow": bool(no_activate_shadow),
        "dynamicRegion": bool(dynamic_region), "icon": str(icon),
        "hideFromCapture": bool(hide_from_capture),
        })

    def close(self, window_id: str) -> None:
        self._send({"cmd": "close", "id": str(window_id)})

    def focus(self, window_id: str) -> None:
        self._send({"cmd": "focus", "id": str(window_id)})

    def prewarm(self) -> bool:
        return self._send({"cmd": "prewarm"})

    def window(self, window_id: str, op: str, **kwargs) -> None:
        payload = {"cmd": "window", "id": str(window_id), "op": op}
        payload.update(kwargs)
        self._send(payload)

    def post(self, window_id: str, payload) -> None:
        self._send({"cmd": "post", "id": str(window_id), "payload": payload})

    def evaluate(self, window_id: str, script: str) -> None:
        self._send({"cmd": "eval", "id": str(window_id), "script": str(script)})

    def capture(self, window_id: str, path: str | Path) -> None:
        self._send({"cmd": "capture", "id": str(window_id),
                    "path": str(path)})

    def shutdown(self) -> None:
        proc = self._proc
        if proc is None:
            return
        try:
            self._send({"cmd": "quit"})
            proc.wait(timeout=2.5)
        except Exception:
            try:
                proc.terminate()
            except Exception:
                pass
        self._proc = None


def cleanup_orphan_hosts() -> int:
    """Close any BigFatFishWebHost.exe left behind by a dead main process."""
    try:
        vendor = Path(__file__).resolve().parents[1] / "vendor" / "pylibs"
        if vendor.is_dir() and str(vendor) not in sys.path:
            sys.path.insert(0, str(vendor))
        import psutil
    except Exception:
        return 0
    try:
        host = _host_executable().resolve()
    except Exception:
        host = _host_executable()
    killed = 0
    for proc in psutil.process_iter(["pid", "exe"]):
        try:
            if int(proc.info.get("pid") or 0) == os.getpid():
                continue
            exe = proc.info.get("exe")
            if not exe:
                continue
            if Path(exe).resolve() != host:
                continue
            proc.kill()
            killed += 1
        except Exception:
            continue
    return killed
