"""WebView2 speech bubble overlay for the desktop pet."""
from __future__ import annotations

import time

WINDOW_ID = "pet-bubble"


class WebPetBubble:
    def __init__(self, app) -> None:
        self.app = app
        self._opened = False
        self._ready = False
        self._visible = False
        self._unavailable = False
        self._retry_at = 0.0
        self._closed = False
        self._width = 0
        self._height = 0
        self._state = None
        self._pending_state = None
        self._pending_geom = None
        self._pending_show = False
        self._last_geom = None
        self._window_id = WINDOW_ID
        self._serial = 0
        self._capture_hidden = False

    @property
    def visible(self) -> bool:
        return self._visible

    def _open_window(self, width: int, height: int) -> bool:
        self._serial += 1
        self._window_id = (WINDOW_ID if self._serial == 1
                           else f"{WINDOW_ID}-{self._serial}")
        try:
            self._capture_hidden = bool(
                self.app.cfg.get("appearance.hide_from_capture", False))
        except Exception:
            self._capture_hidden = False
        try:
            self._opened = bool(self.app.webui.open(
                self._window_id, "pet-bubble-live.html",
                x=-32000, y=-32000, width=width, height=height,
                title="大肥鱼气泡", frameless=True,
                topmost=bool(self.app.cfg.get(
                    "appearance.always_on_top", True)),
                show_in_taskbar=False, close_on_blur=False,
                shadow=False, transparent=True, no_activate=True,
                hide_from_capture=self._capture_hidden,
                on_event=self._on_event))
        except Exception:
            self._opened = False
        if not self._opened:
            self._unavailable = True
            self._retry_at = time.time() + 3.0
            return False
        self._width, self._height = width, height
        self._ready = False
        self._visible = False
        self._state = None
        self._pending_state = None
        self._pending_geom = None
        self._pending_show = False
        self._last_geom = None
        return True

    def _drop_window(self) -> None:
        """Close the current window without reopening; used for a size change.

        A transparent WebView2 window does not re-transparentise correctly
        after a host resize, leaving black rectangles around the bubble.  We
        instead open a fresh window with the final size, so no resize happens.
        """
        if self._opened:
            try:
                self.app.webui.close(self._window_id)
            except Exception:
                pass
        self._opened = False
        self._ready = False
        self._visible = False
        self._state = None
        self._pending_state = None
        self._pending_geom = None
        self._pending_show = False
        self._last_geom = None

    def ensure_open(self, width: int, height: int,
                    bubble_scale: float = 1.0) -> bool:
        if self._closed:
            return False
        if self._unavailable:
            if time.time() < self._retry_at:
                return False
            self._unavailable = False
        # The host window must be created at its final scaled size.  Resizing
        # a transparent WebView2 window later leaves the newly exposed area
        # opaque black.
        factor = max(1.0, float(bubble_scale or 1.0))
        width = max(1, int(round(int(width) * factor)))
        height = max(1, int(round(int(height) * factor)))
        if self._opened and (width != self._width or height != self._height):
            self._drop_window()
        if not self._opened:
            return self._open_window(width, height)
        return True

    def set_topmost(self, topmost: bool) -> None:
        if not self._opened:
            return
        try:
            self.app.webui.host.window(
                self._window_id, "topmost", value=bool(topmost))
        except Exception:
            pass

    def set_capture_hidden(self, enabled: bool) -> None:
        self._capture_hidden = bool(enabled)
        if not self._opened:
            return
        try:
            self.app.webui.host.window(
                self._window_id, "capture", value=self._capture_hidden)
        except Exception:
            pass

    def show(self, text: str, rect, pos, scale: float,
             bubble_scale: float) -> bool:
        if not self._opened:
            return False
        state = {"type": "bubble-state", "text": str(text or ""),
                 "scale": round(float(scale), 3),
                 "bubble_scale": round(float(bubble_scale), 3)}
        factor = max(1.0, float(bubble_scale or 1.0))
        base_w = int(rect[2])
        base_h = int(rect[3])
        w = int(round(base_w * factor))
        h = int(round(base_h * factor))
        center_x = float(pos[0]) + float(rect[0]) + base_w / 2.0
        bottom = float(pos[1]) + float(rect[1]) + base_h
        x = int(round(center_x - w / 2.0))
        y = int(round(bottom - h))
        if w <= 0 or h <= 0:
            self.hide()
            return True
        if self._opened and (w != self._width or h != self._height):
            self._drop_window()
            if not self._open_window(w, h):
                return False
        self._pending_state = state
        self._pending_geom = (x, y, w, h)
        self._pending_show = True
        if self._ready:
            self._apply_pending()
        return True

    def hide(self) -> None:
        self._pending_show = False
        if self._visible and self._opened:
            self._visible = False
            try:
                self.app.webui.host.window(self._window_id, "hide")
            except Exception:
                pass

    def close(self) -> None:
        self._closed = True
        self._visible = False
        if self._opened:
            try:
                self.app.webui.close(self._window_id)
            except Exception:
                pass
        self._opened = False
        self._ready = False

    def _apply_pending(self) -> None:
        if not self._opened or not self._ready:
            return
        if self._pending_state is not None and self._pending_state != self._state:
            state = self._pending_state
            self._state = state
            try:
                self.app.webui.post(self._window_id, state)
            except Exception:
                pass
        if self._pending_geom is not None:
            geom = self._pending_geom
            if geom != self._last_geom:
                self._last_geom = geom
                x, y, w, h = geom
                try:
                    host = self.app.webui.host
                    if w != self._width or h != self._height:
                        # Should have been handled by ensure_open/show.  Do
                        # not resize: it would reintroduce black transparency.
                        self._pending_show = False
                        return
                    host.window(self._window_id, "move", x=x, y=y)
                except Exception:
                    pass
        if self._pending_show and not self._visible:
            try:
                self.app.webui.host.window(self._window_id, "show")
                self._visible = True
            except Exception:
                pass

    def _on_event(self, event: dict) -> None:
        event_id = str(event.get("id") or "")
        if event_id and self._window_id and event_id != self._window_id:
            return
        kind = event.get("event")
        if kind == "closed":
            self._opened = False
            self._ready = False
            self._visible = False
            return
        if kind != "message":
            return
        payload = event.get("payload")
        if not isinstance(payload, dict):
            return
        typ = payload.get("type")
        if typ == "bubble-ready":
            self._ready = True
            self._apply_pending()
        elif typ == "bubble-mouse":
            try:
                action = str(payload.get("event") or "")
                x = int(payload.get("x") or 0)
                y = int(payload.get("y") or 0)
                if action == "down":
                    self.app._bubble_press_override = True
                    self.app._on_mouse(action, x, y)
                    self.app._bubble_press_override = False
                else:
                    self.app._on_mouse(action, x, y)
            except Exception:
                try:
                    self.app._bubble_press_override = False
                except Exception:
                    pass
        elif typ == "bubble-menu":
            try:
                self.app._on_menu(int(payload.get("x") or 0),
                                  int(payload.get("y") or 0))
            except Exception:
                pass
