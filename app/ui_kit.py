"""大肥鱼 v2.0 统一 UI 组件库（设计稿风格）。

设计来源：``design/UI/tokens.css`` 与各 PC 设计帧。
**今后所有新增/改动的窗口控件都应优先使用本模块**，不要在窗口代码里
直接写 ``tk.Button(bg="#...")`` 之类的样式。窗口代码只负责布局，
颜色、字号、圆角、状态色、交互反馈都由这里统一。

用法速查::

    from .ui_kit import Button, Card, Switch, Slider, Badge, Dialog
    from .ui_kit import card, note, section_title, input_entry, select
    from .ui_kit import font, label, divider

组件清单
--------
- ``Button(kind="primary"|"secondary"|"ghost"|"soft"|"danger"|"danger_solid"|"icon")``
- ``Switch`` 设计稿 34×19 胶囊开关（无 关/开 文案）
- ``Slider`` 细轨道 + 圆形滑块的 Canvas 滑杆
- ``Checkbox`` 16px 圆角复选框
- ``Badge`` 圆角状态徽标（soft 底 + 语义色文字）
- ``Card`` / ``card()`` 白色卡片 + 1px 边框
- ``Select`` 下拉选择器（点击整行弹出列表）
- ``Dialog`` 统一 Toplevel 弹窗（浅色、居中、模态）
- ``input_entry()`` 设计稿输入框
- ``section_title()`` / ``page_header()`` / ``note()`` / ``divider()`` / ``label()``

风格规则（详见仓库根目录 ``UI_STYLE.md``）
------------------------------------------
1. 颜色只用 ``theme_light.LightTheme`` 的 token；不要在窗口里写死十六进制。
2. 字体用 ``font("page"|"h1"|"h2"|"title"|"body"|"small"|"tiny")``。
3. 间距用 4/6/8/10/12/14/16/18 阶梯（``SPACE_*``）。
4. 按钮层级：一屏最多一个 primary；危险操作 danger；其余 secondary/ghost。
5. 交互反馈：hover 变 ``HOVER_SOFT``、按下变 ``PRESSED_SOFT``、禁用变
   ``MUTED``；所有可点击控件使用 ``cursor="hand2"``。
6. 新窗口/弹窗必须套用 ``apply_window()``，保持浅色窗口、圆角(系统)与图标一致。
"""
from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from typing import Callable, Iterable

from .theme_light import LightTheme

theme = LightTheme()

# 常用 token 快捷方式（窗口代码可直接 from .ui_kit import theme）
BG = theme.BG
PANEL = theme.PANEL
PANEL_2 = theme.PANEL_2
BORDER = theme.BORDER
TEXT = theme.TEXT
MUTED = theme.MUTED
ACCENT = theme.ACCENT
DANGER = theme.DANGER
SPACE = {
    "xs": theme.SPACE_XS,
    "sm": theme.SPACE_SM,
    "md": theme.SPACE_MD,
    "lg": theme.SPACE_LG,
    "xl": theme.SPACE_XL,
}

# 设计稿字号是 CSS px；Tk 传负数字号即按像素渲染，和设计稿一一对应。
# 旧版用正数（point）会让 17pt 的页面标题渲染成约 23px，明显比设计稿大。
_ROLE_SIZES = {
    "page": -17,
    "h1": -14,
    "h2": -14,
    "title": -12,
    "body": -12,
    "small": -10,
    "tiny": -9,
}

_font_cache: dict[tuple, tkfont.Font] = {}


def font(role: str | int = "body", bold: bool = False) -> tuple:
    """语义字体：角色名见 ``_ROLE_SIZES``，也允许直接传字号。"""
    size = _ROLE_SIZES.get(str(role).lower(), role) if not isinstance(role, int) else role
    return theme.font(int(size), bold=bold)


def font_obj(role: str | int = "body", bold: bool = False) -> tkfont.Font:
    size = _ROLE_SIZES.get(str(role).lower(), role) if not isinstance(role, int) else role
    key = (int(size), bool(bold))
    obj = _font_cache.get(key)
    if obj is not None:
        # 字体对象绑定在创建它的 Tk root 上；测试/重启中销毁 root 后
        # 旧对象会失效，这里探测一次并自动重建。
        try:
            obj.measure("0")
        except Exception:
            _font_cache.pop(key, None)
            obj = None
    if obj is None:
        obj = theme.tkfont_new(int(size), bold=bold)
        _font_cache[key] = obj
    return obj


def clear_font_cache() -> None:
    """销毁/重建 Tk root 时清空字体缓存（生产环境通常不需要）。"""
    _font_cache.clear()


def mono_font(size: int | None = None, bold: bool = False) -> tuple:
    size = int(size if size is not None else theme.FONT_SMALL)
    return (theme.MONO_FAMILY, size, "bold") if bold else (theme.MONO_FAMILY, size)


def _parent_bg(master) -> str:
    try:
        return str(master.cget("bg"))
    except Exception:
        return theme.PANEL


def rounded_rect(canvas: tk.Canvas, x1: float, y1: float, x2: float, y2: float,
                 r: float = theme.RADIUS, **kwargs) -> int:
    """在 Canvas 上画一个圆角矩形，返回 item id。

    用四段圆弧的采样点组成普通多边形（``smooth=False``）：1px 描边在
    窄按钮/徽标上也不会出现平滑多边形常见的缺边或色块。
    """
    import math

    r = max(0.0, min(float(r), (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    if r < 1.0:
        return canvas.create_rectangle(x1, y1, x2, y2, **kwargs)
    steps = 4
    points: list[float] = []

    def arc(cx: float, cy: float, start: float, end: float) -> None:
        for i in range(steps + 1):
            angle = math.radians(start + (end - start) * i / steps)
            points.extend((cx + r * math.cos(angle), cy + r * math.sin(angle)))

    arc(x2 - r, y1 + r, -90, 0)     # 右上
    arc(x2 - r, y2 - r, 0, 90)      # 右下
    arc(x1 + r, y2 - r, 90, 180)    # 左下
    arc(x1 + r, y1 + r, 180, 270)   # 左上
    return canvas.create_polygon(points, smooth=False, **kwargs)


# --------------------------------------------------------------------------- #
# Button
# --------------------------------------------------------------------------- #
_BUTTON_STYLES: dict[str, dict] = {
    # 主操作：实心主色
    "primary": dict(fill=theme.ACCENT, fg=theme.ON_ACCENT, border=theme.ACCENT,
                    hover=theme.ACCENT_DEEP, press=theme.ACCENT_DEEP),
    # 常规操作：白底细边框
    "secondary": dict(fill=theme.PANEL, fg=theme.TEXT, border=theme.BORDER,
                      hover=theme.HOVER_SOFT, press=theme.PRESSED_SOFT),
    # 弱操作：无边框，hover 才出现底色
    "ghost": dict(fill=None, fg=theme.MUTED, border=None,
                  hover=theme.PANEL_2, press=theme.ACCENT_SOFT),
    # 主色浅底
    "soft": dict(fill=theme.ACCENT_SOFT, fg=theme.ACCENT, border=theme.ACCENT_SOFT,
                 hover=theme.PANEL_2, press=theme.ACCENT_SOFT),
    # 次要强调（设计稿 --accent 青绿）：猜一猜 / 继续 等
    "teal": dict(fill=theme.ACCENT_2_SOFT, fg=theme.ACCENT_2,
                 border=theme.ACCENT_2_SOFT, hover=theme.ACCENT_2,
                 hover_fg=theme.ON_ACCENT, press=theme.ACCENT_2),
    # 危险操作：白底红字红边（设计稿「直接发送」）
    "danger": dict(fill=theme.PANEL, fg=theme.DANGER, border=theme.DANGER,
                   hover=theme.DANGER_SOFT, press=theme.DANGER_SOFT),
    # 危险主操作：实心红
    "danger_solid": dict(fill=theme.DANGER, fg="#FFFFFF", border=theme.DANGER,
                         hover="#BC3B3B", press="#A93232"),
    # 小图标按钮
    "icon": dict(fill=None, fg=theme.MUTED, border=None,
                 hover=theme.PANEL_2, press=theme.ACCENT_SOFT),
}


class Button(tk.Canvas):
    """设计稿风格的圆角按钮（Canvas 自绘，支持 hover/按下/禁用）。

    与原 ``tk.Button`` 的主要差异：``width`` 是像素宽度（而非字符数），
    不传则按文字自适应；``kind`` 决定视觉层级。
    """

    def __init__(self, master, text: str = "", command: Callable | None = None,
                 kind: str = "secondary", width: int | None = None,
                 height: int | None = None, padx: int | None = None,
                 font_role: str | int = "body", bold: bool = False,
                 radius: int | None = None, bg: str | None = None,
                 **kwargs):
        self._style = dict(_BUTTON_STYLES.get(kind, _BUTTON_STYLES["secondary"]))
        self._kind = kind
        self._text = str(text)
        self._command = command
        self._font = font_obj(font_role, bold=bold)
        self._radius = int(radius if radius is not None else theme.RADIUS_SM)
        self._padx = int(padx if padx is not None else (
            8 if kind in ("ghost", "icon") else 12))
        self._height = int(height if height is not None else (
            28 if kind in ("icon",) else 30))
        self._state = "normal"
        self._hover = False
        self._pressed = False
        self._surface = bg or _parent_bg(master)
        self._explicit_width = width
        width_px = int(width) if width is not None else self._measure_width()
        kwargs.setdefault("highlightthickness", 0)
        kwargs.setdefault("bd", 0)
        kwargs.setdefault("bg", self._surface)
        kwargs.setdefault("cursor", "hand2")
        super().__init__(master, width=width_px, height=self._height, **kwargs)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Configure>", lambda _e: self._draw())
        self._draw()

    # -------------------------------------------------- layout / painting
    def _measure_width(self) -> int:
        return int(self._font.measure(self._text) + self._padx * 2 + 4)

    def _draw(self) -> None:
        self.delete("all")
        w = max(8, self.winfo_width() if self.winfo_width() > 1 else self._measure_width())
        h = self._height
        style = self._style
        disabled = self._state == "disabled"
        fill = style["fill"] if style["fill"] is not None else self._surface
        fg = style["fg"]
        border = style["border"]
        if disabled:
            fill = self._surface if style["fill"] is None else theme.BG_SOFT
            fg = theme.MUTED
            border = theme.BORDER
        elif self._hover:
            fill = style["hover"] if style["hover"] else fill
            if style.get("hover_fg"):
                fg = style["hover_fg"]
            else:
                fg = style["fg"] if style["fg"] else theme.TEXT
        if self._pressed and not disabled:
            fill = style["press"] if style["press"] else fill
        if fill and fill != self._surface:
            # 先铺底色（不描边），再单独描边：平滑多边形同时 fill+outline
            # 在窄按钮上会出现边缘锯齿/色块。
            rounded_rect(self, 0.5, 0.5, w - 0.5, h - 0.5, self._radius,
                         fill=fill, outline="", width=0)
        if border:
            # 描边内缩 1px：避免画布最右/最下 1px 被裁掉时边框消失（尤其网格
            # 里贴边的按钮）。
            inset = 1.0
            rounded_rect(self, inset, inset, w - inset, h - inset,
                         max(1.0, self._radius - inset),
                         fill="", outline=border, width=1)
        self.create_text(w / 2.0, h / 2.0 + 1, text=self._text, fill=fg,
                         font=self._font, anchor="center")

    # --------------------------------------------------------- interaction
    def _on_enter(self, _event=None) -> None:
        if self._state == "disabled":
            return
        self._hover = True
        self._draw()

    def _on_leave(self, _event=None) -> None:
        self._hover = False
        self._pressed = False
        self._draw()

    def _on_press(self, _event=None) -> None:
        if self._state == "disabled":
            return
        self._pressed = True
        self._draw()

    def _on_release(self, _event=None) -> None:
        was_pressed = self._pressed
        self._pressed = False
        self._draw()
        if was_pressed and self._state != "disabled":
            self.invoke()

    def invoke(self) -> None:
        if self._state == "disabled" or not callable(self._command):
            return
        try:
            self._command()
        except Exception:
            pass

    # --------------------------------------------------------------- state
    def set_text(self, text: str) -> None:
        self._text = str(text)
        if self._explicit_width is None:
            self.configure(width=self._measure_width())
        self._draw()

    def set_state(self, state: str) -> None:
        self._state = "disabled" if str(state) == "disabled" else "normal"
        try:
            self.configure(cursor="arrow" if self._state == "disabled" else "hand2")
        except Exception:
            pass
        self._draw()

    def set_enabled(self, enabled: bool) -> None:
        self.set_state("normal" if enabled else "disabled")

    def set_command(self, command: Callable | None) -> None:
        self._command = command

    def set_surface(self, color: str) -> None:
        self._surface = str(color)
        try:
            self.configure(bg=self._surface)
        except Exception:
            pass
        self._draw()

    # compatible configure/cget surface
    def configure(self, cnf=None, **kwargs):  # type: ignore[override]
        text = kwargs.pop("text", None)
        state = kwargs.pop("state", None)
        command = kwargs.pop("command", None)
        bg = kwargs.pop("bg", None)
        width = kwargs.pop("width", None)
        if bg is not None:
            self._surface = str(bg)
            kwargs["bg"] = bg
        if width is not None:
            self._explicit_width = int(width)
            kwargs["width"] = int(width)
        if cnf:
            super().configure(cnf)
        if kwargs:
            super().configure(**kwargs)
        if text is not None:
            self._text = str(text)
        if state is not None:
            self._state = "disabled" if str(state) == "disabled" else "normal"
        if command is not None:
            self._command = command
        if text is not None or state is not None or command is not None:
            self._draw()

    config = configure

    def cget(self, key):  # type: ignore[override]
        if key == "text":
            return self._text
        if key == "state":
            return self._state
        return super().cget(key)


# --------------------------------------------------------------------------- #
# Switch / Checkbox / Slider
# --------------------------------------------------------------------------- #
class Switch(tk.Canvas):
    """设计稿胶囊开关：34×19 轨道 + 15px 圆形滑块（无 关/开 文案）。"""

    WIDTH = 34
    HEIGHT = 19
    KNOB = 15

    def __init__(self, master, variable: tk.BooleanVar, command: Callable | None = None,
                 bg: str | None = None, **kwargs):
        self._surface = bg or _parent_bg(master)
        kwargs.setdefault("highlightthickness", 0)
        kwargs.setdefault("bd", 0)
        kwargs.setdefault("cursor", "hand2")
        super().__init__(master, width=self.WIDTH, height=self.HEIGHT,
                         bg=self._surface, **kwargs)
        self.variable = variable
        self.command = command
        self.enabled = True
        self._trace = variable.trace_add("write", lambda *_: self._draw())
        self.bind("<Button-1>", self._on_click)
        self._draw()

    def _colors(self) -> tuple[str, str]:
        on = bool(self.variable.get())
        if not self.enabled:
            return theme.BORDER, theme.PANEL
        if on:
            return theme.ACCENT, theme.PANEL
        return theme.SWITCH_OFF, theme.PANEL

    def _draw(self) -> None:
        self.delete("all")
        w, h = self.WIDTH, self.HEIGHT
        track, knob = self._colors()
        rounded_rect(self, 0.5, 0.5, w - 0.5, h - 0.5, (h - 1) / 2.0,
                     fill=track, outline="")
        on = bool(self.variable.get())
        x = w - self.KNOB - 2 if on else 2
        r = self.KNOB / 2.0
        cy = h / 2.0
        self.create_oval(x, cy - r, x + self.KNOB, cy + r,
                         fill=knob, outline=theme.BORDER, width=1)

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)
        try:
            self.configure(cursor="hand2" if self.enabled else "arrow")
        except Exception:
            pass
        self._draw()

    def set_bg(self, color: str) -> None:
        self._surface = str(color)
        try:
            self.configure(bg=self._surface)
        except Exception:
            pass
        self._draw()

    def _on_click(self, _event=None) -> None:
        if not self.enabled:
            return
        self.variable.set(not bool(self.variable.get()))
        self._draw()
        if callable(self.command):
            try:
                self.command()
            except Exception:
                pass


class Checkbox(tk.Canvas):
    """16px 圆角复选框（设计稿开关样式）。"""

    SIZE = 16

    def __init__(self, master, variable: tk.BooleanVar, bg: str | None = None,
                 size: int | None = None, **kwargs):
        self.SIZE = int(size or self.SIZE)
        self._surface = bg or _parent_bg(master)
        kwargs.setdefault("highlightthickness", 0)
        kwargs.setdefault("bd", 0)
        kwargs.setdefault("cursor", "hand2")
        super().__init__(master, width=self.SIZE, height=self.SIZE,
                         bg=self._surface, **kwargs)
        self.variable = variable
        self._trace = variable.trace_add("write", lambda *_: self._draw())
        self.bind("<Button-1>", self._on_click)
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        size = self.SIZE
        checked = bool(self.variable.get())
        if checked:
            rounded_rect(self, 0.5, 0.5, size - 0.5, size - 0.5, 4,
                         fill=theme.ACCENT, outline=theme.ACCENT, width=1)
            self.create_line(size * 0.24, size * 0.52, size * 0.43, size * 0.70,
                             size * 0.76, size * 0.32, fill="#FFFFFF", width=2,
                             capstyle="round", joinstyle="round")
        else:
            rounded_rect(self, 0.5, 0.5, size - 0.5, size - 0.5, 4,
                         fill=theme.PANEL, outline=theme.CHECK_BORDER, width=1)

    def set_bg(self, color: str) -> None:
        self._surface = str(color)
        try:
            self.configure(bg=self._surface)
        except Exception:
            pass
        self._draw()

    def _on_click(self, _event=None) -> None:
        self.variable.set(not bool(self.variable.get()))
        self._draw()


class Slider(tk.Canvas):
    """设计稿滑杆：4px 轨道 + 主色填充 + 白底主色描边圆滑块。"""

    def __init__(self, master, variable: tk.IntVar, low: int, high: int,
                 step: int = 1, command: Callable | None = None,
                 bg: str | None = None, height: int = 24, **kwargs):
        self._surface = bg or _parent_bg(master)
        kwargs.setdefault("highlightthickness", 0)
        kwargs.setdefault("bd", 0)
        kwargs.setdefault("cursor", "hand2")
        super().__init__(master, height=height, bg=self._surface, **kwargs)
        self.variable = variable
        self.low = int(low)
        self.high = max(self.low, int(high))
        self.step = max(1, int(step))
        self.command = command
        self.enabled = True
        self._last_size = (0, 0)
        self._trace = variable.trace_add("write", lambda *_: self._draw())
        self.bind("<Configure>", self._on_configure)
        self.bind("<Button-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self._draw()

    def _on_configure(self, event) -> None:
        size = (int(event.width), int(event.height))
        if size == self._last_size:
            return
        self._last_size = size
        self._draw()

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)
        try:
            self.configure(cursor="hand2" if self.enabled else "arrow")
        except Exception:
            pass
        self._draw()

    def set_range(self, low: int, high: int, step: int | None = None) -> None:
        self.low = int(low)
        self.high = max(self.low, int(high))
        if step is not None:
            self.step = max(1, int(step))
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        w = max(60, self.winfo_width() if self.winfo_width() > 1 else 300)
        h = max(16, self.winfo_height() if self.winfo_height() > 1 else 24)
        y = h / 2.0
        left, right = 8, w - 8
        self.create_line(left, y, right, y, fill=theme.TRACK, width=4,
                         capstyle="round")
        try:
            value = max(self.low, min(self.high, int(self.variable.get())))
        except Exception:
            value = self.low
        span = max(1, self.high - self.low)
        ratio = (value - self.low) / float(span)
        knob_x = left + ratio * (right - left)
        if knob_x > left + 1:
            self.create_line(left, y, knob_x, y,
                             fill=theme.ACCENT if self.enabled else theme.BORDER,
                             width=4, capstyle="round")
        r = 7
        self.create_oval(knob_x - r, y - r, knob_x + r, y + r,
                         fill=theme.PANEL,
                         outline=theme.ACCENT if self.enabled else theme.BORDER,
                         width=2)

    def _set_from_x(self, x: int) -> None:
        if not self.enabled:
            return
        w = max(60, self.winfo_width() if self.winfo_width() > 1 else 300)
        left, right = 8, w - 8
        ratio = max(0.0, min(1.0, (x - left) / float(max(1, right - left))))
        raw = self.low + ratio * (self.high - self.low)
        value = self.low + int(round((raw - self.low) / self.step)) * self.step
        self.variable.set(max(self.low, min(self.high, value)))
        if callable(self.command):
            try:
                self.command(self.variable.get())
            except Exception:
                pass

    def _on_press(self, event) -> None:
        self._set_from_x(event.x)

    def _on_drag(self, event) -> None:
        self._set_from_x(event.x)


# --------------------------------------------------------------------------- #
# Badge
# --------------------------------------------------------------------------- #
_BADGE_TONES: dict[str, tuple[str, str, str]] = {
    "neutral": (theme.PANEL_2, theme.MUTED, theme.BORDER),
    "accent": (theme.ACCENT_SOFT, theme.ACCENT, theme.ACCENT_SOFT),
    "success": (theme.SUCCESS_SOFT, theme.SUCCESS, theme.SUCCESS_SOFT),
    "warning": (theme.WARNING_SOFT, theme.WARNING, theme.WARNING_SOFT),
    "danger": (theme.DANGER_SOFT, theme.DANGER, theme.DANGER_SOFT),
    "teal": (theme.ACCENT_2_SOFT, theme.ACCENT_2, theme.ACCENT_2_SOFT),
}


class Badge(tk.Canvas):
    """圆角状态徽标：soft 底色 + 语义色文字（如 未部署/未启动/已就绪）。"""

    def __init__(self, master, text: str = "", tone: str = "neutral",
                 bg: str | None = None, padx: int = 8, height: int = 18,
                 font_role: str | int = "tiny", **kwargs):
        self._surface = bg or _parent_bg(master)
        kwargs.setdefault("highlightthickness", 0)
        kwargs.setdefault("bd", 0)
        super().__init__(master, height=height, bg=self._surface, **kwargs)
        self._text = str(text)
        self._tone = tone
        self._padx = int(padx)
        self._height = int(height)
        self._font = font_obj(font_role, bold=False)
        self._width = self._measure()
        self.configure(width=self._width)
        self._draw()

    def _measure(self) -> int:
        return int(self._font.measure(self._text) + self._padx * 2 + 2)

    def _draw(self) -> None:
        self.delete("all")
        w = max(8, self.winfo_width() if self.winfo_width() > 1 else self._width)
        h = self._height
        fill, fg, border = _BADGE_TONES.get(self._tone, _BADGE_TONES["neutral"])
        rounded_rect(self, 0.5, 0.5, w - 0.5, h - 0.5, theme.RADIUS_SM,
                     fill=fill, outline=border, width=1)
        self.create_text(w / 2.0, h / 2.0 + 1, text=self._text, fill=fg,
                         font=self._font, anchor="center")

    def set_text(self, text: str) -> None:
        self._text = str(text)
        self._width = self._measure()
        self.configure(width=self._width)
        self._draw()

    def set_tone(self, tone: str, text: str | None = None) -> None:
        self._tone = str(tone)
        if text is not None:
            self._text = str(text)
            self._width = self._measure()
            self.configure(width=self._width)
        self._draw()

    def set_surface(self, color: str) -> None:
        self._surface = str(color)
        try:
            self.configure(bg=self._surface)
        except Exception:
            pass
        self._draw()


# --------------------------------------------------------------------------- #
# Layout helpers
# --------------------------------------------------------------------------- #
def card(parent, padx: int = theme.SPACE_LG, pady: int = theme.SPACE_LG,
         bg: str | None = None, **kwargs) -> tk.Frame:
    """设计稿卡片：白底 + 1px 边框 + 内边距。"""
    frame = tk.Frame(parent, bg=bg or theme.PANEL, padx=padx, pady=pady,
                     highlightthickness=1,
                     highlightbackground=theme.CARD_BORDER,
                     highlightcolor=theme.CARD_BORDER, bd=0, **kwargs)
    return frame


class RoundedCard(tk.Frame):
    """设计稿圆角卡片（Canvas 圆角背景 + 内容 Frame）。

    Tk 的 Frame 没有圆角；这里用 Canvas 画圆角矩形背景，再把 ``body``
    内嵌进去。内容统一放进 ``card.body``；需要卡片头/正文分区时搭配
    ``padx=0, pady=0`` 并把头部与正文各自加内边距，可实现设计稿那种
    横贯整张卡片的 1px 分隔线。

    注意：高度跟随 ``body`` 的请求高度自动变化；宽度跟随父容器。
    """

    def __init__(self, parent, *, padx: int = theme.SPACE_LG,
                 pady: int = theme.SPACE_LG, radius: int = theme.RADIUS,
                 bg: str | None = None, border: str | None = None,
                 surface: str | None = None, **kwargs):
        self._surface = surface or _parent_bg(parent)
        super().__init__(parent, bg=self._surface, **kwargs)
        self._radius = int(radius)
        self._bg = bg or theme.PANEL
        self._border = border or theme.BORDER
        self.canvas = tk.Canvas(self, bg=self._surface,
                                highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.body = tk.Frame(self.canvas, bg=self._bg, padx=padx, pady=pady)
        # 左右内缩 2px、上下内缩 radius：1px 边框必须完全露在正文之外，
        # 否则正文白色会盖住左右两条边（之前边框“时有时无”的根因）。
        # 正文仍横向通栏，卡片头的 1px 分隔线可横贯卡片。
        self._win = self.canvas.create_window(2, self._radius,
                                              anchor="nw",
                                              window=self.body)
        self._last_sync = (0, 0)
        self.body.bind("<Configure>", self._sync, add="+")
        self.canvas.bind("<Configure>", self._sync, add="+")

    def _sync(self, _event=None) -> None:
        try:
            width = self.canvas.winfo_width()
        except Exception:
            return
        if width <= 1:
            return
        pad = self._radius
        content_w = max(20, width - 4)
        content_h = max(1, self.body.winfo_reqheight())
        if (content_w, content_h) == self._last_sync:
            return
        self._last_sync = (content_w, content_h)
        try:
            self.canvas.itemconfigure(self._win, width=content_w,
                                      height=content_h)
            self.canvas.configure(height=content_h + 2 * pad)
            self.canvas.delete("cardbg")
            card_h = content_h + 2 * pad
            # Tk 的 Canvas 直线会把 x.5 坐标四舍五入到右侧/下侧像素，
            # 贴着画布边缘画描边会导致右边/下边整条不见；描边统一内缩 1px 并用
            # 整数坐标绘制。填充单独画一层，避免 fill+outline 互相影响。
            rounded_rect(self.canvas, -1, -1, width + 1, card_h + 1,
                         self._radius, fill=self._bg, outline="",
                         tags="cardbg")
            rounded_rect(self.canvas, 1, 1, width - 1, card_h - 1,
                         self._radius, fill="", outline=self._border,
                         width=1, tags="cardbg")
            self.canvas.tag_lower("cardbg")
        except Exception:
            pass


def round_corners(frame: tk.Frame, radius: int = theme.RADIUS,
                  surface: str | None = None,
                  bg: str | None = None,
                  border: str | None = None) -> None:
    """给带 1px 边框的矩形 Frame 加上「圆角」外观。

    Tk 的 Frame 不支持圆角；这里在四个角各叠一个 8×8 Canvas：先用页面底色
    盖住直角边框，再用 ``create_arc(..., style=PIESLICE)`` 画出圆角与边框。
    卡片内容区通常有 14px 内边距，角落不会挡住可点击控件。
    """
    r = max(2, int(radius))
    surface = surface or _parent_bg(frame)
    bg = bg or theme.PANEL
    border = border or theme.BORDER
    specs = (
        # name, relx/x, rely/y, bbox, start, end
        ("tl", 0, 0, (0, 0, 2 * r, 2 * r), 0, 90),
        ("tr", 1, 0, (-r, 0, r, 2 * r), 270, 360),
        ("bl", 0, 1, (0, -r, 2 * r, r), 90, 180),
        ("br", 1, 1, (-r, -r, r, r), 0, 90),
    )
    corners: list[tk.Canvas] = []
    for name, ax, ay, box, start, end in specs:
        try:
            corner = tk.Canvas(frame, width=r, height=r, bg=surface,
                               highlightthickness=0, bd=0,
                               cursor="arrow", takefocus=0)
            corner.create_arc(*box, start=start, end=end,
                              style=tk.PIESLICE, fill=bg, outline=border,
                              width=1)
            if ax == 0 and ay == 0:
                corner.place(x=0, y=0)
            elif ax == 1 and ay == 0:
                corner.place(relx=1.0, x=-r, y=0)
            elif ax == 0 and ay == 1:
                corner.place(x=0, rely=1.0, y=-r)
            else:
                corner.place(relx=1.0, x=-r, rely=1.0, y=-r)
            corner.lift()
            corners.append(corner)
        except Exception:
            pass
    if not corners:
        return

    def _lift() -> None:
        for corner in corners:
            try:
                if corner.winfo_exists():
                    corner.lift()
            except Exception:
                pass

    # 头部/正文稍后才会创建并铺满卡片，圆角覆盖层需要在它们之后重新置顶。
    try:
        frame.after(40, _lift)
        frame.after(200, _lift)
        frame.bind("<Configure>", lambda _e: _lift(), add="+")
    except Exception:
        pass


def avatar_photo(source, size: int, *, bg: str, circle_bg: str | None = None):
    """Return a Tk-safe, opaque avatar image for the legacy Tk windows.

    ``ImageTk.PhotoImage`` can expose the transparent pixels of an RGBA PNG as
    a black disc.  The WebView2 pages composite the very same alpha correctly;
    for Tk we composite it ourselves against the panel colour and the design
    ``primary-soft`` disc, then draw an antialiased circular edge.  The result
    has no per-pixel alpha, so Tk can no longer introduce a black background.
    """
    from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageTk

    size = max(8, int(size))
    image = source.resize((size, size), Image.LANCZOS).convert("RGBA")
    try:
        outer = ImageColor.getrgb(bg)
    except Exception:
        outer = (255, 255, 255)
    try:
        disc = ImageColor.getrgb(circle_bg or bg)
    except Exception:
        disc = outer

    # 4x supersampling keeps the circular edge close to the CSS rendering.
    scale = 4
    mask = Image.new("L", (size * scale, size * scale), 0)
    ImageDraw.Draw(mask).ellipse(
        (0, 0, size * scale - 1, size * scale - 1), fill=255)
    mask = mask.resize((size, size), Image.LANCZOS)

    canvas = Image.new("RGB", (size, size), outer)
    canvas.paste(Image.new("RGB", (size, size), disc), (0, 0), mask)
    clipped = image.copy()
    clipped.putalpha(ImageChops.multiply(image.getchannel("A"), mask))
    canvas.paste(clipped, (0, 0), clipped)
    return ImageTk.PhotoImage(canvas)


def label(parent, text: str = "", role: str | int = "body", muted: bool = False,
          bold: bool = False, bg: str | None = None, fg: str | None = None,
          **kwargs) -> tk.Label:
    return tk.Label(parent, text=text, font=font(role, bold=bold),
                    bg=bg if bg is not None else _parent_bg(parent),
                    fg=fg if fg is not None else (theme.MUTED if muted else theme.TEXT),
                    anchor=kwargs.pop("anchor", "w"), bd=0,
                    highlightthickness=0, **kwargs)


def page_header(parent, title: str, subtitle: str = "",
                padx: int = 26, pady=(24, 10),
                make_label: Callable | None = None) -> tk.Frame:
    """页面大标题 + 副标题（设置页、弹窗标题区统一使用）。"""
    make_label = make_label or label
    header = tk.Frame(parent, bg=_parent_bg(parent))
    header.pack(fill="x", padx=padx, pady=pady)
    make_label(header, text=title, role="page", bold=True,
               bg=_parent_bg(parent), fg=theme.PAGE_TITLE,
               anchor="w").pack(fill="x")
    if subtitle:
        make_label(header, text=subtitle, role="small",
                   bg=_parent_bg(parent), fg=theme.MUTED,
                   anchor="w").pack(fill="x", pady=(4, 0))
    return header


def section_title(parent, text: str, subtitle: str = "", pady=(6, 4)) -> tk.Frame:
    """卡片内小标题（设计稿 .subhead）。"""
    box = tk.Frame(parent, bg=_parent_bg(parent))
    box.pack(fill="x", pady=pady)
    label(box, text=text, role="h2", bold=True,
          bg=_parent_bg(parent)).pack(fill="x")
    if subtitle:
        label(box, text=subtitle, role="small", muted=True,
              bg=_parent_bg(parent)).pack(fill="x", pady=(1, 0))
    return box


def divider(parent, pady=(8, 6), color: str | None = None) -> tk.Frame:
    line = tk.Frame(parent, bg=color or theme.BORDER, height=1)
    line.pack(fill="x", pady=pady)
    return line


def note(parent, text: str, tone: str = "plain", wraplength: int = 520,
         role: str | int = "small") -> tk.Frame:
    """说明/警告条（设计稿 .note / .load-req 的浅底样式）。"""
    palette = {
        "plain": (theme.PANEL_2, theme.MUTED),
        "muted": (theme.PANEL_2, theme.MUTED),
        "warn": (theme.WARNING_SOFT, theme.WARNING),
        "danger": (theme.DANGER_SOFT, theme.DANGER),
        "success": (theme.SUCCESS_SOFT, theme.SUCCESS),
        "accent": (theme.ACCENT_SOFT, theme.ACCENT),
    }
    bg, fg = palette.get(tone, palette["plain"])
    box = tk.Frame(parent, bg=bg, padx=9, pady=6, bd=0)
    box.pack(fill="x", pady=(5, 0))
    tk.Label(box, text=text, bg=bg, fg=fg, font=font(role),
             justify="left", anchor="w", wraplength=wraplength).pack(
                 anchor="w", fill="x")
    return box


def input_entry(parent, textvariable: tk.StringVar | None = None,
                show: str | None = None, width: int = 30,
                font_role: str | int = "body", **kwargs) -> tk.Entry:
    """设计稿输入框：白底 + 1px 边框 + 主色焦点边。"""
    return tk.Entry(parent, textvariable=textvariable, bg=theme.PANEL,
                    fg=theme.TEXT, insertbackground=theme.ACCENT,
                    relief="flat", bd=0, font=font(font_role), width=width,
                    show=show or "", highlightthickness=1,
                    highlightbackground=theme.BORDER,
                    highlightcolor=theme.ACCENT, **kwargs)


def apply_window(window: tk.Toplevel | tk.Tk, *, light_titlebar: bool = True,
                 bg: str | None = None) -> None:
    """统一窗口底色 / 图标 / 浅色系统标题栏。"""
    try:
        window.configure(bg=bg or theme.BG)
    except Exception:
        pass
    if light_titlebar:
        try:
            from . import win32_api
            win32_api.apply_light_titlebar(window.winfo_id())
        except Exception:
            pass


# --------------------------------------------------------------------------- #
# Select（下拉选择）
# --------------------------------------------------------------------------- #
class Select(tk.Frame):
    """下拉选择器：白底细边框，点击整行弹出列表（设计稿 .field 风格）。"""

    def __init__(self, master, variable: tk.Variable, values: Iterable,
                 *, width: int = 12, command: Callable | None = None,
                 pad: bool = False, visible_rows: int = 12, **kwargs):
        super().__init__(master, bg=theme.PANEL, highlightthickness=1,
                         highlightbackground=theme.BORDER,
                         highlightcolor=theme.ACCENT, bd=0, cursor="hand2",
                         **kwargs)
        self.variable = variable
        self.values = [str(v) for v in values]
        self.command = command
        self.pad = bool(pad)
        self.visible_rows = max(1, min(24, int(visible_rows)))
        self._popup = None
        self.value_label = tk.Label(self, text="", bg=theme.PANEL,
                                    fg=theme.TEXT, font=font("body"),
                                    width=width, anchor="center", cursor="hand2")
        self.value_label.pack(side="left", fill="x", expand=True,
                              padx=(8, 0), pady=4)
        self.arrow = tk.Label(self, text="▾", bg=theme.PANEL, fg=theme.MUTED,
                              font=font("small"), padx=7, cursor="hand2")
        self.arrow.pack(side="right", fill="y")
        for widget in (self, self.value_label, self.arrow):
            widget.bind("<Button-1>", self._toggle)
        self._trace = variable.trace_add("write", lambda *_: self._sync())
        self._sync()

    def _text(self) -> str:
        raw = self.variable.get()
        if self.pad:
            try:
                return f"{int(raw):02d}"
            except (TypeError, ValueError):
                pass
        return str(raw)

    def _sync(self) -> None:
        try:
            self.value_label.configure(text=self._text())
        except Exception:
            pass

    def _index_for_current(self) -> int:
        current = self._text()
        try:
            return self.values.index(current)
        except ValueError:
            pass
        try:
            want = int(current)
            return min(range(len(self.values)),
                       key=lambda i: abs(int(self.values[i]) - want))
        except (TypeError, ValueError):
            return 0

    def _toggle(self, _event=None) -> None:
        if self._popup is not None:
            self._close()
        else:
            self._open()

    def _open(self) -> None:
        if self._popup is not None:
            return
        popup = tk.Toplevel(self)
        popup.withdraw()
        popup.overrideredirect(True)
        popup.configure(bg=theme.BORDER)
        try:
            popup.attributes("-topmost", True)
        except Exception:
            pass
        holder = tk.Frame(popup, bg=theme.PANEL, padx=1, pady=1)
        holder.pack(fill="both", expand=True)
        listbox = tk.Listbox(
            holder, height=min(self.visible_rows, len(self.values)),
            width=4, bg=theme.PANEL, fg=theme.TEXT,
            selectbackground=theme.ACCENT, selectforeground="#FFFFFF",
            activestyle="none", relief="flat", bd=0, highlightthickness=0,
            font=font("body"), exportselection=False)
        scrollbar = tk.Scrollbar(holder, orient="vertical",
                                 command=listbox.yview, bg=theme.PANEL,
                                 troughcolor=theme.BG_SOFT, width=8, bd=0)
        listbox.configure(yscrollcommand=scrollbar.set)
        listbox.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        for value in self.values:
            listbox.insert("end", value)
        listbox.selection_clear(0, "end")
        listbox.selection_set(self._index_for_current())
        listbox.see(self._index_for_current())
        self._popup = popup
        self._listbox = listbox
        popup.bind("<FocusOut>", lambda _e: self._close())
        popup.bind("<Escape>", lambda _e: self._close())
        listbox.bind("<<ListboxSelect>>", self._on_select)
        self.update_idletasks()
        x = self.winfo_rootx()
        y = self.winfo_rooty() + self.winfo_height()
        popup.geometry(f"{max(60, self.winfo_width())}x{min(220, 24 * (len(self.values) + 1))}+{x}+{y}")
        popup.deiconify()
        popup.lift()
        popup.grab_set()
        listbox.focus_set()

    def _on_select(self, _event=None) -> None:
        if self._listbox is None:
            return
        selection = self._listbox.curselection()
        if not selection:
            return
        value = self.values[selection[0]]
        self.variable.set(value)
        self._close()
        if callable(self.command):
            try:
                self.command(value)
            except Exception:
                pass

    def _close(self) -> None:
        popup = self._popup
        self._popup = None
        self._listbox = None
        if popup is not None:
            try:
                popup.grab_release()
            except Exception:
                pass
            try:
                popup.destroy()
            except Exception:
                pass


# --------------------------------------------------------------------------- #
# Dialog
# --------------------------------------------------------------------------- #
class Dialog(tk.Toplevel):
    """统一弹窗基类：浅色背景、设计稿标题/正文/底部按钮区。

    用法::

        dlg = Dialog(parent, "切换显卡", width=560)
        ... 在 dlg.body 里布局 ...
        dlg.add_footer_button("取消", dlg.close, kind="secondary")
        dlg.add_footer_button("切换并重载", self._confirm, kind="primary")
        dlg.show()
    """

    def __init__(self, parent, title: str, *, width: int = 560,
                 height: int | None = None, modal: bool = True,
                 resizable: bool = False, bg: str | None = None):
        super().__init__(parent)
        self.withdraw()
        self.title(str(title))
        self.configure(bg=bg or theme.BG)
        self.resizable(bool(resizable), bool(resizable))
        self.transient(parent if parent is not None else self)
        self._modal = bool(modal)
        self.body = tk.Frame(self, bg=theme.BG, padx=18, pady=14)
        self.body.pack(fill="both", expand=True)
        # tk.Frame 的 padx/pady 只接受单个距离（tuple 只适用于 pack/grid），
        # 底部留白放在 pack 参数里。
        self.footer = tk.Frame(self, bg=theme.BG, padx=18)
        self.footer.pack(fill="x", side="bottom", pady=(0, 16))
        # 按钮组整体右对齐，组内按添加顺序从左到右排（取消在左、主操作在右）。
        self._footer_actions = tk.Frame(self.footer, bg=theme.BG)
        self._footer_actions.pack(side="right")
        self._buttons: list[Button] = []
        apply_window(self)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda _e: self.close())
        self.update_idletasks()
        self.geometry(f"{int(width)}x{int(height) if height else self.winfo_reqheight()}")
        self._width = int(width)
        self._height = int(height) if height else 0

    def add_footer_button(self, text: str, command: Callable, *,
                          kind: str = "secondary") -> Button:
        btn = Button(self._footer_actions, text=text, command=command, kind=kind,
                     bg=theme.BG, font_role="body")
        btn.pack(side="left", padx=(8, 0))
        self._buttons.append(btn)
        return btn

    def show(self) -> None:
        parent = self.master
        try:
            self.update_idletasks()
            if self._height <= 0:
                h = max(120, self.winfo_reqheight())
                self.geometry(f"{self._width}x{h}")
            if parent is not None:
                px = parent.winfo_rootx()
                py = parent.winfo_rooty()
                pw = parent.winfo_width()
                ph = parent.winfo_height()
                w = self._width
                h = self.winfo_height()
                x = px + max(0, (pw - w) // 2)
                y = py + max(0, (ph - h) // 2)
                self.geometry(f"+{x}+{y}")
        except Exception:
            pass
        self.deiconify()
        self.lift()
        try:
            self.focus_force()
        except Exception:
            pass
        if self._modal:
            try:
                self.grab_set()
            except Exception:
                pass

    def close(self) -> None:
        try:
            self.grab_release()
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass
