"""Application-side manager for WebView2 windows (host process + HTTP pages)."""
from __future__ import annotations

from pathlib import Path
import time
from typing import Callable

from .paths import data_dir, icon_path, project_root
from .webui_server import WebUIServer
from .webview_host import WebViewHost


class WebUIManager:
    """Starts the WebView2 helper lazily and routes its events on the Tk thread."""

    def __init__(self, app) -> None:
        self.app = app
        self.server: WebUIServer | None = None
        self.host: WebViewHost | None = None
        self.handlers: dict[str, Callable[[dict], None]] = {}
        self.errors: list[str] = []

    def _ensure(self) -> bool:
        root = project_root()
        webui = root / "webui"
        if self.server is None and not webui.is_dir():
            self.errors.append(f"webui directory not found: {webui}")
            return False
        if self.server is None:
            try:
                self.server = WebUIServer(webui)
                self.server.start()
            except Exception as exc:
                self.errors.append(f"webui server failed: {exc}")
                self._log("webui server failed: " + repr(exc))
                return False
        if self.host is not None and not self.host.alive():
            self._log("webview host exited; a new host will be started")
            try:
                self.host.shutdown()
            except Exception:
                pass
            self.host = None
        if self.host is not None:
            return True
        try:
            user_data = data_dir() / ".webview2"
            self.host = WebViewHost(on_event=self._on_event,
                                    user_data_dir=user_data)
            if not self.host.start():
                self.errors.extend(self.host.errors)
                self._log("webview host failed: " + "; ".join(self.host.errors[-3:]))
                self.host = None
                return False
        except Exception as exc:
            self.errors.append(f"webview host failed: {exc}")
            self._log("webview host failed: " + repr(exc))
            self.host = None
            return False
        return True

    def _log(self, text: str) -> None:
        try:
            log = getattr(self.app, "_log", None)
            if callable(log):
                log(text)
        except Exception:
            pass

    def prewarm(self) -> bool:
        """Start WebView2's browser environment before the first window opens."""
        if not self._ensure():
            return False
        return bool(self.host and self.host.prewarm())

    def _on_event(self, event: dict) -> None:
        # Events arrive on the host reader thread; dispatch on Tk.
        try:
            self.app.post(lambda: self._dispatch(event))
        except Exception:
            pass

    def _dispatch(self, event: dict) -> None:
        kind = event.get("event")
        if kind == "error":
            message = str(event.get("message", ""))
            self.errors.append(message)
            self._log("webview error: " + message[:1500])
            return
        handler = self.handlers.get(str(event.get("id", "")))
        if handler is not None:
            try:
                handler(event)
            except Exception:
                pass

    def open(self, page_id: str, page: str | None = None, *,
             x: int = 200, y: int = 160, width: int = 960,
             height: int = 740, title: str = "大肥鱼", frameless: bool = True,
             topmost: bool = False, show_in_taskbar: bool = True,
             close_on_blur: bool = False, shadow: bool = True,
             transparent: bool = False, on_event=None,
             no_activate: bool = False,
             dynamic_region: bool = False, icon: str | None = None,
             min_width: int = 0, min_height: int = 0,
             hide_from_capture: bool = False) -> bool:
        if not self._ensure():
            return False
        if on_event is not None:
            self.handlers[page_id] = on_event
        url = self.server.url(page or f"{page_id}.html")
        url += ("&" if "?" in url else "?") + "v=" + str(int(time.time() * 1000))
        if icon is None:
            icon = str(icon_path())
        return self.host.open(
            page_id, url,
            x=x, y=y, width=width, height=height, title=title,
            frameless=frameless, topmost=topmost,
            show_in_taskbar=show_in_taskbar, close_on_blur=close_on_blur,
            shadow=shadow, transparent=transparent,
            no_activate=no_activate, dynamic_region=dynamic_region,
            min_width=min_width, min_height=min_height,
            icon=str(icon or ""), hide_from_capture=hide_from_capture)

    def close(self, page_id: str) -> None:
        if self.host is not None:
            self.host.close(page_id)
        self.handlers.pop(page_id, None)

    def focus(self, page_id: str) -> None:
        if self.host is not None:
            self.host.focus(page_id)

    def post(self, page_id: str, payload) -> None:
        if self.host is not None:
            self.host.post(page_id, payload)

    def evaluate(self, page_id: str, script: str) -> None:
        if self.host is not None:
            self.host.evaluate(page_id, script)

    def asset_url(self, path) -> str:
        if not self._ensure() or self.server is None:
            return ""
        try:
            return self.server.asset_url(path)
        except Exception:
            return ""

    def shutdown(self) -> None:
        if self.host is not None:
            self.host.shutdown()
            self.host = None
        if self.server is not None:
            self.server.stop()
            self.server = None
