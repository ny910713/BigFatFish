"""Per-pixel transparent floating icon for the bottom-right corner.

The WebView2 page renderer could not expose a real alpha background through
the WinForms window; using a native layered window draws the supplied RGBA PNG
directly, so transparent pixels show the desktop instead of a white circle.
"""
from __future__ import annotations

import time
import tkinter as tk
from pathlib import Path

from PIL import Image

from .renderer import Renderer
from .win32_api import LayeredWindow, virtual_screen, work_area

WIN_SIZE = 44
ICON_SIZE = 36
TRAY_TOOLTIP_TEXT = "大肥鱼 · 蓝发鲸鱼娘\n双击显示宠物"


class NativeFloatingTray:
    """Small always-on-top icon layered onto the desktop with real alpha."""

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
        self._drag_origin = None
        self._drag_moved = False
        self._last_click_at = 0.0
        self.tip = None
        self._x, self._y = self._initial_position()
        self._bitmap = self._load_bitmap(icon)
        self.win = LayeredWindow(
            WIN_SIZE, WIN_SIZE, self._x, self._y,
            icon=None, tooltip="大肥鱼 · 蓝发鲸鱼娘")
        self.win.on_hit = self._hit
        self.win.on_mouse = self._on_mouse
        self.win.present(self._bitmap)

    @staticmethod
    def _load_bitmap(icon):
        image = Image.open(icon).convert("RGBA")
        if image.size != (ICON_SIZE, ICON_SIZE):
            image = image.resize((ICON_SIZE, ICON_SIZE), Image.LANCZOS)
        canvas = Image.new("RGBA", (WIN_SIZE, WIN_SIZE), (0, 0, 0, 0))
        canvas.alpha_composite(image, (
            (WIN_SIZE - ICON_SIZE) // 2, (WIN_SIZE - ICON_SIZE) // 2))
        return Renderer._to_bitmap(canvas)

    @staticmethod
    def _clamp_position(x, y) -> tuple[int, int]:
        try:
            sx, sy, sw, sh = virtual_screen()
        except Exception:
            return int(x), int(y)
        return (max(sx, min(int(x), sx + sw - WIN_SIZE)),
                max(sy, min(int(y), sy + sh - WIN_SIZE)))

    def _initial_position(self) -> tuple[int, int]:
        try:
            sx, sy, sw, sh = virtual_screen()
            wa = work_area()
        except Exception:
            return 1200, 700
        if self._saved_pos:
            return self._clamp_position(*self._saved_pos)
        return int(sx + sw - 56), int(wa[1] + wa[3] - 46)

    def _hit(self, x: int, y: int) -> bool:
        return bool(self._bitmap.hit(x, y))

    def _show_tooltip(self) -> None:
        if self.tip is not None:
            return
        tip = None
        try:
            master = getattr(self.app, "root", None)
            tip = tk.Toplevel(master) if master is not None else tk.Toplevel()
            tip.overrideredirect(True)
            tip.attributes("-topmost", True)
            tk.Label(tip, text=TRAY_TOOLTIP_TEXT,
                     bg="#fffdf5", fg="#16345c",
                     font=("Microsoft YaHei UI", 9),
                     padx=8, pady=4, justify="left").pack()
            self.tip = tip
            self._place_tooltip()
        except Exception:
            if tip is not None:
                try:
                    tip.destroy()
                except Exception:
                    pass
            self.tip = None

    def _place_tooltip(self) -> None:
        if self.tip is None:
            return
        try:
            self.tip.update_idletasks()
            tw = self.tip.winfo_reqwidth()
            th = self.tip.winfo_reqheight()
            sx, sy, sw, sh = virtual_screen()
            x = self._x + (WIN_SIZE - tw) // 2
            y = self._y - th - 8
            if y < sy:
                y = self._y + WIN_SIZE + 8
            x = max(sx, min(int(x), sx + sw - tw))
            y = max(sy, min(int(y), sy + sh - th))
            self.tip.geometry(f"+{int(x)}+{int(y)}")
        except Exception:
            pass

    def _hide_tooltip(self) -> None:
        tip = self.tip
        self.tip = None
        if tip is not None:
            try:
                tip.destroy()
            except Exception:
                pass

    def _on_mouse(self, kind: str, sx: int, sy: int) -> None:
        if kind == "down":
            self._hide_tooltip()
            self._drag_origin = (sx, sy, self._x, self._y)
            self._drag_moved = False
            return
        if kind == "move":
            if self._drag_origin is None:
                self._show_tooltip()
                return
            ox, oy, wx, wy = self._drag_origin
            dx, dy = sx - ox, sy - oy
            if abs(dx) + abs(dy) <= 2:
                return
            self._drag_moved = True
            nx, ny = self._clamp_position(wx + dx, wy + dy)
            if (nx, ny) != (self._x, self._y):
                self._x, self._y = nx, ny
                self.win.move(nx, ny)
            return
        if kind == "leave":
            self._hide_tooltip()
            return
        if kind != "up":
            return
        moved = self._drag_moved
        had_origin = self._drag_origin is not None
        self._drag_origin = None
        self._drag_moved = False
        if had_origin and moved:
            self._last_click_at = 0.0
            self._saved_pos = (self._x, self._y)
            if self.on_move is not None:
                try:
                    self.on_move(self._x, self._y)
                except Exception:
                    pass
            return
        # CS_DBLCLKS sends WM_LBUTTONDBLCLK (not a second down) for the second
        # click, but the following up still reaches us.  Pair the ups here.
        now = time.monotonic()
        if now - self._last_click_at <= 0.55:
            self._last_click_at = 0.0
            if self.on_show is not None:
                try:
                    self.on_show()
                except Exception:
                    pass
        else:
            self._last_click_at = now

    def place(self) -> None:
        self._hide_tooltip()
        self._x, self._y = self._initial_position()
        self.win.move(self._x, self._y)

    def tick(self) -> None:
        return None

    def poll(self) -> bool:
        return False

    def balloon(self, title: str, text: str) -> None:
        return None

    def close(self) -> None:
        self._hide_tooltip()
        try:
            self.win.close()
        except Exception:
            pass
