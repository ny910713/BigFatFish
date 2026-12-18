"""Screenshot region picker matching design/UI/screenshot-*.html.

The capture itself is frozen into a screenshot before the overlay opens.  The
area outside the selection is dimmed and the selected pixels are shown
undimmed, as in the current design.  The hint card, selected-size action bar
and privacy pill use the same copy and geometry as the design frames.
"""
from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont

from PIL import Image, ImageDraw, ImageFilter, ImageGrab, ImageTk

from . import ui_kit
from .theme_light import LightTheme

LIGHT = LightTheme()

# Values from the screenshot-ready/selections design frames (light theme).
SELECT_LINE = "#3F73FF"
VEIL_RGB = (7, 13, 25)
VEIL_ALPHA = 0.62
CHIP_BG = "#1D232F"
CHIP_BORDER = "#354052"
CHIP_TEXT = "#F4F8FF"
CHIP_MUTED = "#C3CCD9"
SELECT_INNER = "#F4F7FF"


class RegionSelector:
    """Full-primary-screen screenshot region picker in the new design style."""

    HINT_IDLE = "拖动鼠标，框选要解析的画面"
    HINT_SELECTED = "截图解析 · 已框选"
    HINT_SUFFIX = "Enter确认截图，ESC关闭截图"
    PRIVACY_TEXT = "截图仅用于本次解析，不保存、不上传"
    TOO_SMALL_TEXT = "选区太小，请重新拖动框选"

    CARD_W = 588
    CARD_H = 76
    CARD_TOP = 22
    CARD_RADIUS = 16
    ACTION_H = 64
    ACTION_RADIUS = 16
    CHIP_H = 28
    CHIP_BOTTOM = 24

    def __init__(self, study, parent: tk.Misc, on_done) -> None:
        self.study = study
        self.parent = parent
        self.on_done = on_done
        self.bbox: tuple[int, int, int, int] | None = None
        self._start: tuple[int, int] | None = None
        self._drag_box: tuple[int, int, int, int] | None = None
        self._toast_job = None
        self._hitboxes: list[tuple[str, tuple[int, int, int, int]]] = []
        self._crop_photo = None
        self._shadow_photos = []
        self._mode = "ready"

        self.sw = int(parent.winfo_screenwidth())
        self.sh = int(parent.winfo_screenheight())
        self._screen = self._grab_screen()
        self._dimmed = Image.blend(
            self._screen,
            Image.new("RGB", (self.sw, self.sh), VEIL_RGB),
            VEIL_ALPHA,
        )

        self.win = tk.Toplevel(parent)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg="#070D19")
        self.win.geometry(f"{self.sw}x{self.sh}+0+0")
        self.canvas = tk.Canvas(
            self.win, bg="#070D19", highlightthickness=0, bd=0,
            cursor="crosshair",
        )
        self.canvas.pack(fill="both", expand=True)
        self._dim_photo = ImageTk.PhotoImage(self._dimmed)
        self._base_item = self.canvas.create_image(
            0, 0, anchor="nw", image=self._dim_photo,
            tags=("shot_base",),
        )
        self.canvas.tag_lower(self._base_item)

        self._fonts = self._make_fonts()
        self._render_ready()

        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.win.bind("<Escape>", lambda _event: self._cancel())
        self.win.bind("<Return>", lambda _event: self._confirm())
        self.win.focus_force()

    # ------------------------------------------------------------- fonts/art
    def _make_fonts(self) -> dict[str, tkfont.Font]:
        def ft(size: int, bold: bool = False, mono: bool = False) -> tkfont.Font:
            return tkfont.Font(
                root=self.win,
                family=(LIGHT.MONO_FAMILY if mono else LIGHT.FONT_FAMILY),
                size=-int(size), weight=("bold" if bold else "normal"),
            )

        return {
            "kicker": ft(11, True),
            "title": ft(15, True),
            "small": ft(11),
            "kbd": ft(11, mono=True),
            "bar_kicker": ft(11, True),
            "bar_size": ft(13, True, mono=True),
            "button": ft(12, True),
            "privacy": ft(11),
            "toast": ft(12),
        }

    def _grab_screen(self) -> Image.Image:
        try:
            image = ImageGrab.grab(
                bbox=(0, 0, self.sw, self.sh), all_screens=False,
            ).convert("RGB")
            if image.size != (self.sw, self.sh):
                image = image.resize((self.sw, self.sh), Image.LANCZOS)
            return image
        except Exception:
            return Image.new("RGB", (self.sw, self.sh), "#0B1220")

    def _rounded(self, x1, y1, x2, y2, radius, *, tags=("shot_ui",), **kw):
        return ui_kit.rounded_rect(
            self.canvas, x1, y1, x2, y2, radius, tags=tags, **kw,
        )

    def _shadow(self, x: int, y: int, w: int, h: int, radius: int) -> None:
        """Soft translucent card shadow using the design's two drop shadows."""
        pad, blur = 34, 16
        image = Image.new("RGBA", (w + pad * 2, h + pad * 2), (0, 0, 0, 0))
        shadow = Image.new("RGBA", image.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(shadow)
        draw.rounded_rectangle(
            (pad, pad + 12, pad + w, pad + h + 12), radius,
            fill=(3, 8, 18, 82),
        )
        shadow = shadow.filter(ImageFilter.GaussianBlur(blur))
        image.alpha_composite(shadow)
        photo = ImageTk.PhotoImage(image)
        self._shadow_photos.append(photo)
        self.canvas.create_image(
            x - pad, y - pad, anchor="nw", image=photo,
            tags=("shot_ui", "shot_shadow"),
        )

    def _draw_scan_icon(self, cx: float, cy: float, size: float) -> None:
        """Small corner-scan icon from the design (capture marker)."""
        half = size / 2.0
        arm = max(3.0, size * 0.28)
        width = max(1.0, size / 11.0)
        c = SELECT_LINE
        tags = ("shot_ui",)
        for sx, sy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
            x = cx + sx * half
            y = cy + sy * half
            self.canvas.create_line(
                x, y + (-sy * arm), x, y, x + (-sx * arm), y,
                fill=c, width=width, capstyle=tk.ROUND, joinstyle=tk.ROUND,
                tags=tags,
            )
        self.canvas.create_line(
            cx - half * 0.5, cy, cx + half * 0.5, cy,
            fill=c, width=width, capstyle=tk.ROUND, tags=tags,
        )

    def _draw_shield(self, cx: float, cy: float, size: float) -> None:
        half = size / 2.0
        pts = [
            cx, cy - half,
            cx + half * 0.8, cy - half * 0.62,
            cx + half * 0.8, cy + half * 0.05,
            cx, cy + half,
            cx - half * 0.8, cy + half * 0.05,
            cx - half * 0.8, cy - half * 0.62,
        ]
        self.canvas.create_polygon(
            pts, fill="", outline=CHIP_TEXT, width=1.25,
            joinstyle=tk.ROUND, tags=("shot_ui",),
        )
        self.canvas.create_line(
            cx - half * 0.38, cy, cx - half * 0.05, cy + half * 0.34,
            cx + half * 0.42, cy - half * 0.30,
            fill=CHIP_TEXT, width=1.25, capstyle=tk.ROUND,
            joinstyle=tk.ROUND, tags=("shot_ui",),
        )

    # --------------------------------------------------------------- painting
    def _clear_ui(self) -> None:
        self.canvas.delete("shot_ui")
        self._hitboxes = []
        self._shadow_photos = []

    def _render_ready(self) -> None:
        self._clear_ui()
        self._mode = "ready"
        self._draw_top_card()
        self._draw_privacy(False)

    def _render_dragging(self) -> None:
        self._clear_ui()
        self._mode = "dragging"
        self._draw_privacy(True)

    def _render_selected(self) -> None:
        self._clear_ui()
        self._mode = "selected"
        self._draw_privacy(True)
        self._draw_action_bar()

    def _draw_top_card(self) -> None:
        x = int((self.sw - self.CARD_W) // 2)
        y = self.CARD_TOP
        w, h = self.CARD_W, self.CARD_H
        self._shadow(x, y, w, h, self.CARD_RADIUS)
        self._rounded(x, y, x + w, y + h, self.CARD_RADIUS,
                      fill=LIGHT.PANEL, outline="")
        self._rounded(x + 1, y + 1, x + w - 1, y + h - 1,
                      self.CARD_RADIUS - 1, fill="", outline=LIGHT.BORDER, width=1)

        self._rounded(x + 14, y + 16, x + 58, y + 60, 12,
                      fill=LIGHT.ACCENT_SOFT, outline="")
        self._draw_scan_icon(x + 36, y + 38, 22)

        self.canvas.create_text(
            x + 71, y + 27, anchor="w", text="截图解析",
            fill=LIGHT.ACCENT, font=self._fonts["kicker"],
            tags=("shot_ui",),
        )
        self.canvas.create_text(
            x + 71, y + 46, anchor="w", text=self.HINT_IDLE,
            fill=LIGHT.TEXT, font=self._fonts["title"],
            tags=("shot_ui",),
        )

        # Right-hand Esc / 退出 control.
        exit_w, exit_h = 76, 30
        ex, ey = x + w - 14 - exit_w, y + 23
        self.canvas.create_rectangle(
            ex, ey, ex + exit_w, ey + exit_h, fill=LIGHT.PANEL,
            outline="", tags=("shot_ui",),
        )
        kw = self._kbd_width("Esc")
        kx = ex + 8
        self._draw_kbd(kx, ey + 4, "Esc", LIGHT.MUTED, fill=LIGHT.PANEL_2,
                       border=LIGHT.BORDER, font="kbd", height=22)
        self.canvas.create_text(
            kx + kw + 6, ey + exit_h / 2, anchor="w", text="退出",
            fill=LIGHT.MUTED, font=self._fonts["small"],
            tags=("shot_ui",),
        )
        self._hitboxes.append(("cancel", (ex, ey, ex + exit_w, ey + exit_h)))

    def _draw_privacy(self, selected: bool) -> None:
        f = self._fonts["privacy"]
        text_w = f.measure(self.PRIVACY_TEXT)
        w = int(12 + 12 + 6 + text_w + 12 + 1)
        h = self.CHIP_H
        x = 24 if selected else int((self.sw - w) // 2)
        y = int(self.sh - self.CHIP_BOTTOM - h)
        self._rounded(x, y, x + w, y + h, 14, fill=CHIP_BG,
                      outline="", tags=("shot_ui",))
        self._rounded(x + 1, y + 1, x + w - 1, y + h - 1, 13,
                      fill="", outline=CHIP_BORDER, width=1, tags=("shot_ui",))
        self._draw_shield(x + 18, y + h / 2, 12)
        self.canvas.create_text(
            x + 30, y + h / 2, anchor="w", text=self.PRIVACY_TEXT,
            fill=CHIP_MUTED, font=f, tags=("shot_ui",),
        )

    def _kbd_width(self, label: str) -> int:
        return max(24, int(self._fonts["kbd"].measure(label) + 12))

    def _draw_kbd(self, x: float, y: float, label: str, color: str, *,
                  fill: str, border: str, font: str = "kbd",
                  height: int = 22) -> int:
        w = self._kbd_width(label)
        self._rounded(x, y, x + w, y + height, 5, fill=fill, outline="")
        self._rounded(x + 0.5, y + 0.5, x + w - 0.5, y + height - 0.5,
                      5, fill="", outline=border, width=1)
        self.canvas.create_text(
            x + w / 2, y + height / 2, text=label, fill=color,
            font=self._fonts[font], tags=("shot_ui",),
        )
        return w

    def _button_width(self, label: str, key: str) -> int:
        f = self._fonts["button"]
        return int(11 + f.measure(label) + 6 + self._kbd_width(key) + 11 + 2)

    def _draw_action_button(self, x: int, y: int, label: str, key: str,
                            primary: bool) -> int:
        w = self._button_width(label, key)
        h = 36
        fill = LIGHT.ACCENT if primary else LIGHT.PANEL
        border = LIGHT.ACCENT if primary else LIGHT.BORDER
        text_color = LIGHT.ON_ACCENT if primary else LIGHT.TEXT
        self._rounded(x, y, x + w, y + h, 8, fill=fill, outline="")
        self._rounded(x + 0.5, y + 0.5, x + w - 0.5, y + h - 0.5, 8,
                      fill="", outline=border, width=1)
        tx = x + 11
        f = self._fonts["button"]
        self.canvas.create_text(
            tx, y + h / 2, anchor="w", text=label, fill=text_color,
            font=f, tags=("shot_ui",),
        )
        kx = tx + f.measure(label) + 6
        self._draw_kbd(
            kx, y + 8, key,
            (LIGHT.ON_ACCENT if primary else LIGHT.MUTED),
            fill=(LIGHT.ACCENT if primary else LIGHT.PANEL),
            border=(("#D9E4FF") if primary else LIGHT.BORDER),
            font="kbd", height=20,
        )
        return w

    def _draw_action_bar(self) -> None:
        if not self.bbox:
            return
        left, top, right, bottom = self.bbox
        size_text = f"{right - left} × {bottom - top}"
        kicker = self.HINT_SELECTED
        copy_w = max(
            self._fonts["bar_kicker"].measure(kicker),
            self._fonts["bar_size"].measure(size_text),
        )
        copy_w = int(copy_w)
        button_w_cancel = self._button_width("取消", "Esc")
        button_w_confirm = self._button_width("确认截图", "Enter")
        # Padding, icon, four flex gaps, copy margin and divider margins.
        bar_w = (12 + 34 + 10 + copy_w + 4 + 10 + 5 + 10 +
                 button_w_cancel + 10 + button_w_confirm + 10 + 2)
        bar_h = self.ACTION_H
        x = min(max(8, right - bar_w), max(8, self.sw - bar_w - 8))
        y = bottom + 12
        if y + bar_h > self.sh - 8:
            above = top - 12 - bar_h
            y = above if above >= 8 else max(8, self.sh - bar_h - 8)
        self._shadow(x, y, bar_w, bar_h, self.ACTION_RADIUS)
        self._rounded(x, y, x + bar_w, y + bar_h, self.ACTION_RADIUS,
                      fill=LIGHT.PANEL, outline="")
        self._rounded(x + 1, y + 1, x + bar_w - 1, y + bar_h - 1,
                      self.ACTION_RADIUS - 1, fill="", outline=LIGHT.BORDER,
                      width=1)
        ix = x + 12
        self._rounded(ix, y + 15, ix + 34, y + 49, 9,
                      fill=LIGHT.ACCENT_SOFT, outline="")
        self._draw_scan_icon(ix + 17, y + 32, 17)
        tx = ix + 34 + 10
        self.canvas.create_text(
            tx, y + 23, anchor="w", text=kicker,
            fill=LIGHT.MUTED, font=self._fonts["bar_kicker"],
            tags=("shot_ui",),
        )
        self.canvas.create_text(
            tx, y + 39, anchor="w", text=size_text,
            fill=LIGHT.TEXT, font=self._fonts["bar_size"],
            tags=("shot_ui",),
        )
        div_x = tx + copy_w + 4 + 10
        self.canvas.create_line(
            div_x, y + 18, div_x, y + 46,
            fill=LIGHT.BORDER, width=1, tags=("shot_ui",),
        )
        bx = div_x + 1 + 4 + 10
        cancel_x = bx
        bw_cancel = self._draw_action_button(cancel_x, y + 14, "取消", "Esc", False)
        confirm_x = cancel_x + bw_cancel + 10
        bw_confirm = self._draw_action_button(confirm_x, y + 14, "确认截图", "Enter", True)
        self._hitboxes.extend([
            ("bar", (x, y, x + bar_w, y + bar_h)),
            ("cancel", (cancel_x, y + 14, cancel_x + bw_cancel, y + 50)),
            ("confirm", (confirm_x, y + 14, confirm_x + bw_confirm, y + 50)),
        ])

    def _paint_selection(self, box: tuple[int, int, int, int]) -> None:
        self.canvas.delete("shot_sel")
        left, top, right, bottom = box
        w, h = right - left, bottom - top
        if w <= 0 or h <= 0:
            self._crop_photo = None
            return
        crop = self._screen.crop((left, top, right, bottom))
        self._crop_photo = ImageTk.PhotoImage(crop)
        image_item = self.canvas.create_image(
            left, top, anchor="nw", image=self._crop_photo,
            tags=("shot_sel", "shot_crop"),
        )
        self.canvas.tag_raise(image_item, self._base_item)
        outer = ui_kit.rounded_rect(
            self.canvas, left + 1, top + 1, right - 1, bottom - 1, 3,
            fill="", outline=SELECT_LINE, width=2, tags=("shot_sel",),
        )
        self.canvas.tag_raise(outer, image_item)
        inner = ui_kit.rounded_rect(
            self.canvas, left + 3, top + 3, right - 3, bottom - 3, 2,
            fill="", outline=SELECT_INNER, width=1, tags=("shot_sel",),
        )
        self.canvas.tag_raise(inner, outer)

    def _clear_selection_paint(self) -> None:
        self.canvas.delete("shot_sel")
        self._crop_photo = None

    def _show_toast(self, text: str) -> None:
        if self._toast_job is not None:
            try:
                self.win.after_cancel(self._toast_job)
            except Exception:
                pass
            self._toast_job = None
        self.canvas.delete("shot_toast")
        f = self._fonts["toast"]
        tw = int(f.measure(text))
        w = max(64, tw + 32)
        h = 36
        x = int((self.sw - w) // 2)
        y = int(self.sh - 66 - h)
        self._rounded(x, y, x + w, y + h, 10, fill=LIGHT.TOAST_BG,
                      outline="", tags=("shot_toast",))
        self.canvas.create_text(
            x + w / 2, y + h / 2, text=text, fill=LIGHT.ON_ACCENT,
            font=f, tags=("shot_toast",),
        )
        self._toast_job = self.win.after(
            2600, lambda: self.canvas.delete("shot_toast"))
        self.canvas.tag_raise("shot_toast")

    def _action_at(self, x: int, y: int) -> str:
        # Later entries are painted above earlier ones; the bar is a no-op
        # surface except for its two explicit buttons.
        for name, (x1, y1, x2, y2) in reversed(self._hitboxes):
            if x1 <= x <= x2 and y1 <= y <= y2:
                return name
        return ""

    # ---------------------------------------------------------------- events
    def _press(self, event) -> None:
        action = self._action_at(int(event.x), int(event.y))
        if action in ("cancel", "exit"):
            self._cancel()
            return
        if action == "confirm":
            self._confirm()
            return
        if action == "bar":
            return
        # Pointerdown always starts a fresh selection, matching the design.
        self._start = (int(event.x), int(event.y))
        self._drag_box = None
        self.bbox = None
        self._clear_selection_paint()
        self._render_ready()
        if self._toast_job is None:
            self.canvas.delete("shot_toast")

    def _drag(self, event) -> None:
        if not self._start:
            return
        x0, y0 = self._start
        x1, y1 = int(event.x), int(event.y)
        left, right = sorted((x0, x1))
        top, bottom = sorted((y0, y1))
        if right - left < 4 or bottom - top < 4:
            return
        box = (left, top, right, bottom)
        if self._mode != "dragging":
            self._render_dragging()
        self._drag_box = box
        self._paint_selection(box)

    def _release(self, event) -> None:
        if not self._start:
            return
        self._start = None
        box = self._drag_box
        self._drag_box = None
        if not box or (box[2] - box[0] < 20 or box[3] - box[1] < 20):
            self.bbox = None
            self._clear_selection_paint()
            self._render_ready()
            if box:
                self._show_toast(self.TOO_SMALL_TEXT)
            return
        self.bbox = box
        self._paint_selection(box)
        self._render_selected()

    def _confirm(self) -> None:
        if not self.bbox:
            return
        bbox = self.bbox
        self._close_window()
        self.parent.after(150, lambda: self.on_done(bbox))

    def _cancel(self) -> None:
        self._close_window()

    def _close_window(self) -> None:
        if self._toast_job is not None:
            try:
                self.win.after_cancel(self._toast_job)
            except Exception:
                pass
            self._toast_job = None
        try:
            self.win.grab_release()
        except Exception:
            pass
        try:
            self.win.destroy()
        except Exception:
            pass
