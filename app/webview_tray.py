"""WebView2 floating tray button for the desktop pet."""
from __future__ import annotations

import base64
import io

from PIL import Image

from .win32_api import virtual_screen, work_area

WINDOW_ID = "tray"
WIN_SIZE = 44


class WebFloatingTray:
    def __init__(self, app, icon, on_show, position=None,
                 on_move=None, on_closed=None) -> None:
        self.app = app
        self.on_show = on_show
        self.on_move = on_move
        self.on_closed = on_closed
        self._saved_pos = None
        if position:
            try:
                self._saved_pos = (int(position[0]), int(position[1]))
            except Exception:
                self._saved_pos = None
        self._x, self._y = self._initial_position()
        self._drag_origin = None
        self._opened = False
        self._ready = False
        self._closed = False
        self._icon_url = self._icon_data(icon)
        self._open()
        if not self._opened:
            raise RuntimeError("tray window could not be opened")

    def _icon_data(self, icon) -> str:
        try:
            image = Image.open(icon).convert("RGBA")
            image.thumbnail((72, 72), Image.LANCZOS)
            buf = io.BytesIO()
            image.save(buf, "PNG")
            return "data:image/png;base64," + base64.b64encode(
                buf.getvalue()).decode("ascii")
        except Exception:
            return ""

    def _initial_position(self) -> tuple[int, int]:
        try:
            sx, sy, sw, sh = virtual_screen()
            wa = work_area()
        except Exception:
            return 1200, 700
        if self._saved_pos:
            return self._clamp_position(*self._saved_pos)
        return int(sx + sw - 56), int(wa[1] + wa[3] - 46)

    @staticmethod
    def _clamp_position(x, y) -> tuple[int, int]:
        try:
            sx, sy, sw, sh = virtual_screen()
        except Exception:
            return int(x), int(y)
        return (max(sx, min(int(x), sx + sw - WIN_SIZE)),
                max(sy, min(int(y), sy + sh - WIN_SIZE)))

    def _open(self) -> None:
        try:
            self._opened = bool(self.app.webui.open(
                WINDOW_ID, "tray-live.html", x=self._x, y=self._y,
                width=WIN_SIZE, height=WIN_SIZE, title="大肥鱼",
                frameless=True, topmost=True, show_in_taskbar=False,
                close_on_blur=False, shadow=False, transparent=True,
                no_activate=True, dynamic_region=True,
                on_event=self._on_event))
        except Exception:
            self._opened = False
        if self._opened:
            try:
                self.app.webui.host.window(
                    WINDOW_ID, "resize", w=WIN_SIZE, h=WIN_SIZE)
            except Exception:
                pass

    def _send_state(self) -> None:
        if not self._opened or not self._ready:
            return
        try:
            self.app.webui.post(WINDOW_ID, {
                "type": "tray-state", "icon": self._icon_url})
        except Exception:
            pass

    def _on_event(self, event: dict) -> None:
        kind = event.get("event")
        if kind == "closed":
            self._opened = False
            self._ready = False
            if not self._closed:
                self._closed = True
                if self.on_closed is not None:
                    try:
                        self.on_closed()
                    except Exception:
                        pass
            return
        if kind != "message":
            return
        payload = event.get("payload")
        if not isinstance(payload, dict):
            return
        typ = payload.get("type")
        if typ == "tray-ready":
            self._ready = True
            self._send_state()
        elif typ == "tray-drag-start":
            self._drag_origin = (self._x, self._y)
        elif typ == "tray-drag-move":
            if self._drag_origin is None:
                return
            try:
                dx = int(payload.get("dx") or 0)
                dy = int(payload.get("dy") or 0)
            except Exception:
                return
            try:
                sx, sy, sw, sh = virtual_screen()
                x = max(sx, min(self._drag_origin[0] + dx,
                                sx + sw - WIN_SIZE))
                y = max(sy, min(self._drag_origin[1] + dy,
                                sy + sh - WIN_SIZE))
            except Exception:
                x = self._drag_origin[0] + dx
                y = self._drag_origin[1] + dy
            self._x, self._y = x, y
            try:
                self.app.webui.host.window(WINDOW_ID, "move", x=x, y=y)
            except Exception:
                pass
        elif typ == "tray-drag-end":
            self._drag_origin = None
            if bool(payload.get("moved")):
                self._saved_pos = (self._x, self._y)
                if self.on_move:
                    try:
                        self.on_move(self._x, self._y)
                    except Exception:
                        pass
        elif typ == "tray-show":
            if self.on_show:
                try:
                    self.on_show()
                except Exception:
                    pass

    def place(self) -> None:
        self._x, self._y = self._initial_position()
        if self._opened:
            try:
                self.app.webui.host.window(
                    WINDOW_ID, "move", x=self._x, y=self._y)
            except Exception:
                pass

    def tick(self) -> None:
        return None

    def poll(self) -> bool:
        return False

    def balloon(self, title: str, text: str) -> None:
        return None

    def close(self) -> None:
        self._closed = True
        if self._opened:
            try:
                self.app.webui.close(WINDOW_ID)
            except Exception:
                pass
        self._opened = False
        self._ready = False
