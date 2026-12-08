"""Custom non-modal cascading menu for the desktop pet.

The menu is built from plain Toplevel windows, not tk_popup / native menus, so
the Tk animation timers keep running while the menu is open.
"""
from __future__ import annotations

import time
import tkinter as tk

from . import theme
from .theme_light import LightTheme

# Same menu structure and behaviour; only the palette changes.
theme = LightTheme()

BG = theme.PANEL
BORDER = theme.BORDER
HOVER = theme.MENU_HOVER
BLUE = theme.ACCENT
RED = theme.DANGER
MUTED = theme.MUTED
INK = theme.TEXT
FONT = theme.font(9)


class PetContextMenu:
    def __init__(self, app) -> None:
        self.app = app
        self.root = app.root
        self.windows: list[dict] = []
        self._poll_job = None
        self._outside_since: float | None = None
        self._hover_row = None
        self.direction = "right"
        self.main_top = 0
        self.main_left = 0
        self.main_width = 142
        self.main_height = 0
        self._ignore_clicks_until = 0.0
        try:
            # These menu windows never take a grab, so dismissing on an
            # outside click has to be handled explicitly. The handler stays
            # bound for the life of the app and no-ops while nothing is open.
            self.root.bind_all("<Button-1>", self._on_any_click, add="+")
        except Exception:
            pass

    # ------------------------------------------------------------ lifecycle
    def show(self, x: int, y: int, pet_center_x: float | None = None) -> None:
        self.close()
        x, y = int(x), int(y)
        if pet_center_x is None:
            pet_center_x = x
        self.direction = "right" if x >= pet_center_x else "left"
        main_w, child_w = 172, 130
        required = main_w + (child_w - 1) * 2
        try:
            sw = self.root.winfo_screenwidth()
        except Exception:
            sw = 1920
        right_room = max(0, sw - x)
        left_room = max(0, x)
        if self.direction == "right" and right_room < required:
            self.direction = "left"
        elif self.direction == "left" and left_room < required:
            self.direction = "right"
        # If neither side is wide enough, keep the more spacious side.
        if (self.direction == "right" and right_room < required
                and left_room > right_room):
            self.direction = "left"
        if (self.direction == "left" and left_room < required
                and right_room > left_room):
            self.direction = "right"
        self.main_width = main_w
        self.child_width = child_w
        main_x = x if self.direction == "right" else x - main_w
        main_x = max(0, min(main_x, sw - main_w))
        self.main_left = main_x
        self._build(0, main_x, y, self._main_specs())
        self._start_poll(track_pointer=True)

    def _start_poll(self, track_pointer: bool) -> None:
        """Watch for the app losing focus, and optionally for pointer exit."""
        self._track_pointer = bool(track_pointer)
        self._outside_since = None
        try:
            from .win32_api import app_is_foreground
            self._fg_was_ours = app_is_foreground()
        except Exception:
            self._fg_was_ours = False
        if self._poll_job is None:
            self._poll_job = self.root.after(120, self._poll)

    def close(self) -> None:
        if self._poll_job is not None:
            try:
                self.root.after_cancel(self._poll_job)
            except Exception:
                pass
            self._poll_job = None
        for item in reversed(self.windows):
            try:
                item["win"].destroy()
            except Exception:
                pass
        self.windows = []
        self._hover_row = None
        self._outside_since = None

    def _on_any_click(self, event) -> None:
        """Dismiss the menu when the click lands outside every menu window."""
        if not self.windows:
            return
        # The click that opened the menu is still travelling to the "all"
        # binding; do not let it dismiss what it just created.
        if time.monotonic() < self._ignore_clicks_until:
            return
        try:
            px, py = int(event.x_root), int(event.y_root)
        except Exception:
            return
        for item in self.windows:
            win = item["win"]
            try:
                x, y = win.winfo_rootx(), win.winfo_rooty()
                w, h = win.winfo_width(), win.winfo_height()
            except Exception:
                continue
            if x <= px <= x + w and y <= py <= y + h:
                return
        self.close()

    def _poll(self) -> None:
        self._poll_job = None
        if not self.windows:
            return
        # Clicking the desktop or another application never reaches a Tk
        # binding, so watch the Win32 foreground window instead.
        if getattr(self, "_fg_was_ours", False):
            try:
                from .win32_api import app_is_foreground
                if not app_is_foreground():
                    self.close()
                    return
            except Exception:
                pass
        if not getattr(self, "_track_pointer", True):
            self._poll_job = self.root.after(140, self._poll)
            return
        px, py = self.root.winfo_pointerxy()
        inside = False
        for item in self.windows:
            win = item["win"]
            try:
                x, y = win.winfo_rootx(), win.winfo_rooty()
                w, h = win.winfo_width(), win.winfo_height()
            except Exception:
                continue
            if x <= px <= x + w and y <= py <= y + h:
                inside = True
                break
        now = time.monotonic()
        if inside:
            self._outside_since = None
        else:
            if self._outside_since is None:
                self._outside_since = now
            elif now - self._outside_since > 0.35:
                self.close()
                return
        self._poll_job = self.root.after(100, self._poll)

    # --------------------------------------------------------------- specs
    def _main_specs(self) -> list[dict]:
        app = self.app
        topmost = bool(app.cfg.get("appearance.always_on_top", True))
        hide_capture = bool(app.cfg.get("appearance.hide_from_capture", False))
        dnd = bool(app.cfg.get("behavior.do_not_disturb", False))
        return [
            {"type": "command", "label": "和大肥鱼聊天…", "color": BLUE,
             "command": app.open_chat},
            {"type": "separator"},
            {"type": "submenu", "label": "宠物", "children": self._pet_specs},
            {"type": "submenu", "label": "游戏", "children": self._game_specs},
            {"type": "separator"},
            {"type": "command", "label": "吐字测试",
             "command": app.test_speech_bubble},
            {"type": "submenu", "label": "宠物表情",
             "children": self._meme_specs},
            {"type": "submenu", "label": "播放动作",
             "children": self._action_specs},
            {"type": "separator"},
            {"type": "toggle", "label": "置顶宠物", "checked": topmost,
             "command": lambda: app.set_topmost(not topmost)},
            {"type": "toggle", "label": "截图隐藏宠物", "checked": hide_capture,
             "command": lambda: app.set_hide_from_capture(not hide_capture)},
            {"type": "toggle", "label": "宠物免打扰", "checked": dnd,
             "command": lambda: app.set_do_not_disturb(not dnd)},
            {"type": "separator"},
            {"type": "command", "label": "设置", "command": app.open_settings},
            {"type": "separator"},
            {"type": "command", "label": "退出宠物", "color": RED,
             "command": app.request_exit},
        ]

    def _pet_specs(self) -> list[dict]:
        hunger = max(0, min(100, round(float(self.app.stats["hunger"]))))
        mood = max(0, min(100, round(float(self.app.stats["mood"]))))
        return [
            {"type": "stats", "label": "饥饿", "value": hunger, "max": 100},
            {"type": "stats", "label": "心情", "value": mood, "max": 100},
            {"type": "separator"},
            {"type": "command", "label": "喂食", "command": self.app.menu_feed},
            {"type": "command", "label": "喝水", "command": self.app.menu_drink},
            {"type": "command", "label": "摸摸", "command": self.app.menu_pet},
        ]

    def _game_specs(self) -> list[dict]:
        return [
            {"type": "command", "label": "猜拳",
             "command": lambda: self.app.play_mini_game("rps")},
            {"type": "command", "label": "掷骰子",
             "command": lambda: self.app.play_mini_game("dice")},
            {"type": "command", "label": "井字棋",
             "command": lambda: self.app.play_mini_game("ttt")},
            {"type": "command", "label": "扫雷",
             "command": lambda: self.app.play_mini_game("mines")},
            {"type": "command", "label": "数独",
             "command": lambda: self.app.play_mini_game("sudoku")},
            {"type": "command", "label": "猜数字",
             "command": lambda: self.app.play_mini_game("number")},
        ]

    def _meme_specs(self) -> list[dict]:
        """情绪文件夹 -> 图片名，风格与播放动作一致。"""
        specs: list[dict] = []
        try:
            categories = self.app.meme_menu_categories()
        except Exception:
            categories = []
        for folder, items in categories:
            children: list[dict] = []
            for label, path, kind in items:
                if kind == "action":
                    children.append({
                        "type": "command", "label": label,
                        "command": lambda stem=path.stem: self.app.play_action_preview(stem),
                    })
                else:
                    children.append({
                        "type": "command", "label": label,
                        "command": lambda file=path: self.app.show_meme(file),
                    })
            if not children:
                children = [{"type": "info", "label": "暂无表情"}]
            specs.append({"type": "submenu", "label": folder,
                          "children": children, "scroll": True})
        if not specs:
            specs.append({"type": "info", "label": "暂无表情"})
        return specs

    def _action_specs(self) -> list[dict]:
        specs: list[dict] = []
        for category, actions in self.app.action_menu_categories():
            children = [
                {"type": "command", "label": action,
                 "command": lambda name=action: self.app.play_action_preview(name)}
                for action in actions
            ]
            if not children:
                children = [{"type": "info", "label": "暂无动作"}]
            specs.append({"type": "submenu",
                          "label": self.app.action_category_display_name(category),
                          "children": children, "scroll": True})
        if not specs:
            specs.append({"type": "info", "label": "暂无可播放动作"})
        return specs

    def show_items(self, x: int, y: int, specs: list[dict], *,
                   width: int = 220, above: bool = True) -> None:
        """Open a one-level menu using the same visual style as the pet menu."""
        self.close()
        self.main_width = max(120, int(width))
        self._build(0, int(x), int(y), list(specs), above=above)
        self._start_poll(track_pointer=False)

    # --------------------------------------------------------------- build
    def _build(self, level: int, x: int, y: int, specs: list[dict],
               parent_rect: tuple[int, int, int, int] | None = None,
               parent_row: tk.Frame | None = None,
               scroll: bool = False, above: bool = False) -> None:
        win = tk.Toplevel(self.root)
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=BORDER)
        body = tk.Frame(win, bg=BG)
        body.pack(padx=1, pady=1, fill="both", expand=True)
        canvas = None
        if scroll:
            canvas = tk.Canvas(body, bg=BG, highlightthickness=0, borderwidth=0,
                               yscrollincrement=24)
            content = tk.Frame(canvas, bg=BG)
            content_id = canvas.create_window((0, 0), window=content, anchor="nw")
            canvas.pack(fill="both", expand=True)
        else:
            content = body
            content_id = None

        rows: list[tuple[tk.Frame, dict]] = []
        for spec in specs:
            kind = spec.get("type")
            if kind == "separator":
                tk.Frame(content, bg=BORDER, height=1).pack(fill="x")
                continue
            if kind == "stats":
                row = tk.Frame(content, bg=BG)
                row.pack(fill="x")
                # Reserve the value area first so a narrow menu can clip the
                # label, never the numeric "current / max" text.
                value_box = tk.Frame(row, bg=BG)
                value_box.pack(side="right", padx=(3, 8), pady=5)
                tk.Label(value_box, text=str(spec["value"]), bg=BG, fg=BLUE,
                         font=FONT).pack(side="left")
                tk.Label(value_box, text=f" / {spec['max']}", bg=BG, fg=MUTED,
                         font=FONT).pack(side="left")
                tk.Label(row, text=str(spec["label"]), bg=BG, fg=INK,
                         font=FONT, anchor="w", padx=10).pack(
                             side="left", fill="x", expand=True, pady=5)
                continue
            if kind == "info":
                row = tk.Frame(content, bg=BG)
                row.pack(fill="x")
                tk.Label(row, text=str(spec["label"]), bg=BG, fg=MUTED,
                         font=FONT, anchor="w", padx=10, pady=5).pack(fill="x")
                continue

            row = tk.Frame(content, bg=BG)
            row.pack(fill="x")
            label = tk.Label(
                row, text=str(spec["label"]), bg=BG,
                fg=spec.get("color", INK), font=FONT,
                anchor="w", padx=10, pady=5)
            label.pack(side="left", fill="x", expand=True)
            extra = None
            if kind == "submenu":
                extra = tk.Label(row, text=">", bg=BG, fg=MUTED,
                                 font=FONT, padx=7, pady=5)
                extra.pack(side="right")
            elif kind == "toggle" and spec.get("checked"):
                extra = tk.Label(row, text="✓", bg=BG, fg=BLUE,
                                 font=("Microsoft YaHei UI", 12, "bold"),
                                 padx=7, pady=2)
                extra.pack(side="right")

            def enter(_event=None, r=row, s=spec, lv=level) -> None:
                self._enter(lv, r, s)

            def click(_event=None, r=row, s=spec, lv=level) -> None:
                if s.get("type") == "submenu":
                    self._open_submenu(lv, r, s)
                else:
                    self._activate(s)

            for widget in (row, label, extra):
                if widget is None:
                    continue
                widget.bind("<Enter>", enter)
                widget.bind("<Button-1>", click)
            rows.append((row, spec))

        win.update_idletasks()
        width = self.main_width if level == 0 else max(120, self.child_width)
        natural_h = max(20, content.winfo_reqheight())
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        margin = 4
        screen_room = max(40, sh - 2 * margin)
        if canvas is not None:
            # Cap scrolling submenus at 1.3x the main menu height.  The old
            # "half of the natural height" rule could still exceed the screen
            # for long action folders.
            base_h = int(round(float(self.main_height or 0) * 1.3))
            if base_h <= 0:
                base_h = max(84, sh // 2)
            max_visible = max(1, min(base_h, screen_room))
            visible_h = min(natural_h, max_visible)
            visible_h = max(1, visible_h)
            height = visible_h + 2
            canvas.configure(width=width - 2, height=visible_h,
                             scrollregion=(0, 0, width - 2, natural_h))
            canvas.itemconfigure(content_id, width=width - 2)
            content.configure(width=width - 2)

            def wheel(event, _canvas=canvas):
                if getattr(event, "delta", 0) > 0:
                    _canvas.yview_scroll(-1, "units")
                else:
                    _canvas.yview_scroll(1, "units")
                return "break"

            def bind_wheel(widget):
                widget.bind("<MouseWheel>", wheel)
                for child in widget.winfo_children():
                    bind_wheel(child)

            bind_wheel(canvas)
            bind_wheel(content)
            win.bind("<MouseWheel>", wheel)
        else:
            height = natural_h + 2

        if level == 0:
            if above:
                y = y - height - margin
            self.main_top = max(margin, min(y, sh - height - margin))
            y = self.main_top
            self.main_height = height
        else:
            # Keep the whole cascading menu on screen vertically.  Near the
            # bottom it opens upward; near the top it is pushed down.
            y = max(margin, min(y, sh - height - margin))
        x = max(0, min(x, sw - width))
        win.geometry(f"{width}x{height}+{x}+{y}")
        win.deiconify()
        win.lift()
        if level == 0:
            try:
                win.focus_force()
            except Exception:
                pass
        win.bind("<Escape>", lambda _e: self.close())
        self.windows.append({
            "win": win,
            "level": level,
            "rows": rows,
            "inner": body,
            "parent_row": parent_row,
        })
        self._ignore_clicks_until = time.monotonic() + 0.2

    def _enter(self, level: int, row: tk.Frame, spec: dict) -> None:
        if self._hover_row is not None and self._hover_row is not row:
            try:
                self._paint(self._hover_row, BG)
            except Exception:
                pass
        self._paint(row, HOVER)
        self._hover_row = row
        if spec.get("type") == "submenu":
            # Do not rebuild an already open submenu on every child-label
            # Enter event: that makes the submenu flicker under the cursor.
            if not any(w["level"] == level + 1 and w.get("parent_row") is row
                       for w in self.windows):
                self._close_above(level)
                self._open_submenu(level, row, spec)
        else:
            self._close_above(level)

    def _paint(self, widget, color: str) -> None:
        try:
            widget.configure(bg=color)
            for child in widget.winfo_children():
                self._paint(child, color)
        except Exception:
            pass

    def _close_above(self, level: int) -> None:
        keep = []
        for item in self.windows:
            if item["level"] > level:
                try:
                    item["win"].destroy()
                except Exception:
                    pass
            else:
                keep.append(item)
        self.windows = keep

    def _open_submenu(self, level: int, row: tk.Frame, spec: dict) -> None:
        if any(w["level"] == level + 1 and w.get("parent_row") is row
               for w in self.windows):
            return
        self._close_above(level)
        current = next((w for w in self.windows if w["level"] == level), None)
        if current is None:
            return
        parent = current["win"]
        try:
            parent.update_idletasks()
            px = parent.winfo_rootx()
            py = parent.winfo_rooty()
            pw = parent.winfo_width()
            ph = parent.winfo_height()
            ry = row.winfo_rooty()
        except Exception:
            return
        child_w = max(120, self.child_width)
        if self.direction == "right":
            child_x = px + pw - 1
        else:
            child_x = px - child_w + 1
        children = spec.get("children", [])
        if callable(children):
            try:
                children = children()
            except Exception:
                children = []
            spec["children"] = children
        self._build(level + 1, child_x, ry,
                    list(children),
                    parent_rect=(px, py, pw, ph), parent_row=row,
                    scroll=bool(spec.get("scroll")))

    def _activate(self, spec: dict) -> None:
        command = spec.get("command")
        self.close()
        if command is not None:
            try:
                command()
            except Exception:
                pass
