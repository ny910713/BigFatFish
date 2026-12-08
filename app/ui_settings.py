"""Settings window: engine, network, GGUF model, appearance, reminders."""
from __future__ import annotations

import os
import re
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox
from pathlib import Path

from . import computer_control, hardware, theme
from .config import SCALE_BASE, SCALE_MAX_PCT, SCALE_MIN_PCT, SPEAK_INTERVALS
from .persona import default_persona_text
from .paths import (APP_NAME, APP_TITLE, APP_VERSION, DEVELOPER,
                    project_root, system_atlas_dir)
from .theme_light import LightTheme


# Every ``theme.X`` reference below this line resolves to the light palette.
theme = LightTheme()


def _rounded_polygon(canvas: tk.Canvas, x1, y1, x2, y2, r, **kwargs):
    """Draw a rounded rectangle on *canvas* as a smoothed polygon."""
    r = max(1, min(float(r), (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    points = [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, **kwargs)


class SelectableText(tk.Text):
    """Read-only label that still supports mouse selection and Ctrl+C."""
    def __init__(self, master, text: str = "", font=None, bg=None, fg=None,
                 wraplength: int = 0, justify: str = "left", padx: int = 0,
                 pady: int = 0, height: int | None = None, **kwargs):
        anchor = kwargs.pop("anchor", "w")
        requested_width = kwargs.pop("width", None)
        if anchor in ("e", "ne", "se"):
            justify = "right"
        elif anchor in ("center", "n", "s"):
            justify = "center"
        kwargs.setdefault("relief", "flat")
        kwargs.setdefault("bd", 0)
        kwargs.setdefault("highlightthickness", 0)
        self._text = str(text)
        self._wraplength = int(wraplength or 0)
        self._requested_width = requested_width
        self._padx_value = int(padx)
        self._pady_value = int(pady)
        self._font_obj = tkfont.Font(font=font or theme.font(9))
        line_count, width_chars = self._measure(self._text)
        if height is not None:
            line_count = max(1, int(height))
        super().__init__(master, height=line_count, width=width_chars,
                         wrap="word", bg=bg or theme.BG,
                         fg=fg or theme.TEXT, insertbackground=theme.ACCENT,
                         font=font or theme.font(9), padx=padx, pady=pady,
                         selectbackground=theme.ACCENT,
                         selectforeground="#FFFFFF",
                         inactiveselectbackground=theme.PANEL_2,
                         cursor="xterm", **kwargs)
        self.tag_configure("content", justify=justify)
        self.insert("1.0", self._text, "content")
        self.configure(state="disabled")
        self.bind("<Button-1>", lambda _e: self.focus_set(), add="+")

    def _measure(self, text: str) -> tuple[int, int]:
        text = str(text)
        line_count = max(1, text.count("\n") + 1)
        if self._wraplength > 0:
            avail = max(1, self._wraplength - 2 * self._padx_value)
            count = 0
            for line in text.split("\n"):
                count += max(1, (self._font_obj.measure(line) + avail - 1) // avail)
            line_count = max(1, count)
        char_width = max(1, self._font_obj.measure("0"))
        max_px = max((self._font_obj.measure(line) for line in text.split("\n")),
                     default=1)
        width_chars = max(1, (max_px + char_width - 1) // char_width + 1)
        if self._requested_width is not None:
            try:
                width_chars = max(width_chars, max(1, int(self._requested_width)))
            except Exception:
                pass
        return line_count, width_chars

    def cget(self, key):
        if key == "text":
            return self._text
        return super().cget(key)

    def configure(self, cnf=None, **kwargs):
        text = kwargs.pop("text", None)
        if cnf is not None:
            super().configure(cnf, **kwargs)
        else:
            super().configure(**kwargs)
        if text is not None:
            self._text = str(text)
            lines, width = self._measure(self._text)
            super().configure(height=lines, width=width)
            self.configure(state="normal")
            self.delete("1.0", "end")
            self.insert("1.0", self._text, "content")
            self.configure(state="disabled")

    config = configure


class FlatSlider(tk.Canvas):
    """Thin dark-theme slider with a circular thumb."""
    def __init__(self, master, variable: tk.IntVar, low: int, high: int, step: int = 1, command=None):
        super().__init__(master, height=30, bg=master.cget("bg"), highlightthickness=0, bd=0, cursor="hand2")
        self.variable=variable; self.low=int(low); self.high=max(self.low,int(high)); self.step=max(1,int(step))
        self.command=command; self.enabled=True
        self._last_size=(0,0)
        self._trace=variable.trace_add("write", lambda *_: self._draw())
        self.bind("<Configure>", self._on_configure)
        self.bind("<Button-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self._draw()
    def _on_configure(self, event) -> None:
        # Moving a window also emits Configure events for its children; only
        # repaint when the actual size changed.
        size=(int(event.width), int(event.height))
        if size == self._last_size:
            return
        self._last_size=size
        self._draw()
    def set_enabled(self, enabled: bool) -> None:
        self.enabled=bool(enabled); self.configure(cursor="hand2" if self.enabled else "arrow"); self._draw()
    def _draw(self) -> None:
        self.delete("all"); w=max(60, self.winfo_width() if self.winfo_width()>1 else 300); y=15; left,right=7,w-7
        self.create_line(left,y,right,y,fill=theme.TRACK,width=4,capstyle="round")
        try: value=max(self.low,min(self.high,int(self.variable.get())))
        except Exception: value=self.low
        ratio=(value-self.low)/float(max(1,self.high-self.low)); knob=left+ratio*(right-left)
        if knob>left+1: self.create_line(left,y,knob,y,fill=theme.ACCENT if self.enabled else theme.BORDER,width=4,capstyle="round")
        r=9; self.create_oval(knob-r,y-r,knob+r,y+r,fill=theme.ACCENT if self.enabled else theme.BORDER,outline=theme.KNOB,width=2)
    def _set_from_x(self, x: int) -> None:
        if not self.enabled: return
        w=max(60,self.winfo_width() if self.winfo_width()>1 else 300); left,right=7,w-7
        ratio=max(0.0,min(1.0,(x-left)/float(max(1,right-left)))); raw=self.low+ratio*(self.high-self.low)
        value=self.low+int(round((raw-self.low)/self.step))*self.step; self.variable.set(max(self.low,min(self.high,value)))
    def _on_press(self,event):
        self._set_from_x(event.x)
        if self.command: self.command(self.variable.get())
    def _on_drag(self,event):
        self._set_from_x(event.x)
        if self.command: self.command(self.variable.get())


class ToggleSwitch(tk.Canvas):
    """Small two-segment 关/开 switch used by the settings panel."""

    WIDTH = 68
    HEIGHT = 28

    def __init__(self, master, variable: tk.BooleanVar, command=None):
        bg = master.cget("bg")
        super().__init__(master, width=self.WIDTH, height=self.HEIGHT,
                         bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self.variable = variable
        self.command = command
        self.enabled = True
        self._trace = variable.trace_add("write", lambda *_: self._draw())
        self.bind("<Button-1>", self._on_click)
        self._draw()

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)
        try:
            self.configure(cursor="hand2" if self.enabled else "arrow")
        except Exception:
            pass
        self._draw()

    def _round_rect(self, x1, y1, x2, y2, r, **kwargs):
        points = [
            x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
            x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
            x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
        ]
        return self.create_polygon(points, smooth=True, **kwargs)

    def _draw(self) -> None:
        self.delete("all")
        w, h = self.WIDTH, self.HEIGHT
        on = bool(self.variable.get())
        enabled = bool(getattr(self, "enabled", True))
        radius = (h - 2) / 2.0
        # Empty half of the track, then the active half on top of it.
        self._round_rect(1, 1, w - 1, h - 1, radius,
                         fill=theme.PANEL_2, outline="")
        active_fill = theme.ACCENT if on else theme.SWITCH_OFF
        if not enabled:
            active_fill = theme.BORDER
        if on:
            self._round_rect(w // 2 - 1, 1, w - 1, h - 1, radius,
                             fill=active_fill, outline="")
            self.create_rectangle(w // 2 - 1, 1, w // 2 + 10, h - 1,
                                  fill=active_fill, outline="")
        else:
            self._round_rect(1, 1, w // 2 + 1, h - 1, radius,
                             fill=active_fill, outline="")
            self.create_rectangle(w // 2 - 10, 1, w // 2 + 1, h - 1,
                                  fill=active_fill, outline="")
        self._round_rect(1, 1, w - 1, h - 1, radius,
                         fill="", outline=theme.BORDER, width=1)
        label_font = theme.font(8, bold=True)
        self.create_text(w // 4 + 1, h // 2, text="关",
                         fill="#FFFFFF" if (not on and enabled) else theme.MUTED,
                         font=label_font)
        self.create_text(w * 3 // 4 - 1, h // 2, text="开",
                         fill="#FFFFFF" if (on and enabled) else theme.MUTED,
                         font=label_font)

    def _on_click(self, _event=None) -> None:
        if not getattr(self, "enabled", True):
            return
        self.variable.set(not bool(self.variable.get()))
        self._draw()
        if self.command:
            self.command()


class CheckMark(tk.Canvas):
    """An 18px hand-drawn checkbox.

    The native Tk indicator renders as a thin glyph at these sizes, which
    reads badly on the light palette; drawing it keeps the tick crisp and
    lets it invert on a selected tile.
    """

    SIZE = 18

    def __init__(self, master, variable: tk.BooleanVar):
        super().__init__(master, width=self.SIZE, height=self.SIZE,
                         bg=master.cget("bg"), highlightthickness=0, bd=0)
        self.variable = variable
        self._trace = variable.trace_add("write", lambda *_: self.redraw())
        self.redraw()

    def set_bg(self, color: str) -> None:
        try:
            self.configure(bg=color)
        except Exception:
            pass
        self.redraw()

    def redraw(self) -> None:
        self.delete("all")
        size = self.SIZE
        if bool(self.variable.get()):
            _rounded_polygon(self, 1, 1, size - 1, size - 1, 4,
                             fill="#FFFFFF", outline="")
            self.create_line(4.5, size * 0.52, size * 0.42, size * 0.70,
                             size * 0.76, size * 0.32,
                             fill=theme.ACCENT, width=2,
                             capstyle="round", joinstyle="round")
        else:
            _rounded_polygon(self, 1, 1, size - 1, size - 1, 4, fill="",
                             outline=theme.CHECK_BORDER, width=1.5)


class SegmentedControl(tk.Canvas):
    """A pill-shaped multi-segment switch (e.g. 循环 / 定时).

    Same visual language as :class:`ToggleSwitch`, but for a value list
    instead of a boolean, so dialogs no longer fall back to the native
    Windows radio buttons.
    """

    HEIGHT = 28

    def __init__(self, master, variable: tk.StringVar, options, command=None):
        self.options = [(str(label), str(value)) for label, value in options]
        measure = theme.tkfont_new(9)
        self._widths = [measure.measure(label) + 34 for label, _ in self.options]
        width = sum(self._widths) + 4
        super().__init__(master, width=width, height=self.HEIGHT,
                         bg=master.cget("bg"), highlightthickness=0, bd=0,
                         cursor="hand2")
        self.variable = variable
        self.command = command
        self._trace = variable.trace_add("write", lambda *_: self._draw())
        self.bind("<Button-1>", self._on_click)
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        h = self.HEIGHT
        radius = (h - 2) / 2.0
        total = sum(self._widths) + 4
        _rounded_polygon(self, 1, 1, total - 1, h - 1, radius,
                         fill=theme.PANEL_2, outline="")
        current = str(self.variable.get())
        label_font = theme.font(9, bold=True)
        x = 1
        for (label, value), width in zip(self.options, self._widths):
            if value == current:
                _rounded_polygon(self, x + 2, 3, x + width - 2, h - 3,
                                 radius - 2, fill=theme.ACCENT, outline="")
            self.create_text(x + width / 2, h / 2 + 1, text=label,
                             fill="#FFFFFF" if value == current else theme.TEXT,
                             font=label_font)
            x += width
        _rounded_polygon(self, 1, 1, total - 1, h - 1, radius,
                         fill="", outline=theme.BORDER, width=1)

    def _on_click(self, event) -> None:
        x = 1
        for (label, value), width in zip(self.options, self._widths):
            if x <= event.x <= x + width:
                if str(self.variable.get()) != value:
                    self.variable.set(value)
                    if self.command:
                        self.command()
                else:
                    self._draw()
                return
            x += width


_ACTIVE_PICKER: "DropdownPicker | None" = None


def _close_active_picker() -> None:
    """Close whichever dropdown is open.

    Popups are plain Toplevels, so they do not disappear when their page is
    hidden. Closing them here keeps a stale hour/minute list from floating
    over the next page the user visits.
    """
    global _ACTIVE_PICKER
    picker, _ACTIVE_PICKER = _ACTIVE_PICKER, None
    if picker is not None:
        try:
            picker._close()
        except Exception:
            pass


class DropdownPicker(tk.Frame):
    """A compact value + arrow picker with a scrollable popup list.

    Used by the reminder time controls and the proactive quiet-hours controls
    so both have the same clickable whole-row behavior.
    """

    def __init__(self, master, variable: tk.Variable, values, *,
                 width: int = 3, command=None, pad: bool = False,
                 visible_rows: int = 12):
        super().__init__(master, bg=theme.BG_SOFT,
                         highlightthickness=1, highlightbackground=theme.BORDER,
                         highlightcolor=theme.ACCENT, bd=0, cursor="hand2")
        self.variable = variable
        self.values = [str(v) for v in values]
        self.command = command
        self.pad = bool(pad)
        self.visible_rows = max(1, min(24, int(visible_rows)))
        self._popup = None
        self._listbox = None
        self._outside_target = None
        self._outside_id = None
        self._fg_was_ours = False

        self.value_label = tk.Label(
            self, text="", bg=theme.BG_SOFT, fg=theme.TEXT,
            font=theme.font(10), width=width, anchor="center", cursor="hand2")
        self.value_label.pack(side="left", fill="x", expand=True, padx=(5, 0), pady=4)
        self.arrow = tk.Label(
            self, text="▾", bg=theme.BG_SOFT, fg=theme.ACCENT,
            font=theme.font(10), padx=6, cursor="hand2")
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
            best = min(range(len(self.values)), key=lambda i: abs(int(self.values[i]) - want))
            return best
        except (TypeError, ValueError):
            return 0

    def _toggle(self, _event=None) -> None:
        if self._popup is not None:
            self._close()
        else:
            self._open()

    def _open(self) -> None:
        global _ACTIVE_PICKER
        if self._popup is not None:
            return
        # Only one dropdown may be open at a time.
        _close_active_picker()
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
            selectbackground=theme.ACCENT_DEEP, selectforeground="#FFFFFF",
            activestyle="none", relief="flat", bd=0, highlightthickness=0,
            font=theme.font(9), exportselection=False)
        scrollbar = tk.Scrollbar(
            holder, orient="vertical", command=listbox.yview,
            bg=theme.PANEL, troughcolor=theme.BG_SOFT, width=8, bd=0)
        listbox.configure(yscrollcommand=scrollbar.set)
        listbox.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        for value in self.values:
            listbox.insert("end", value)
        index = self._index_for_current()
        if 0 <= index < len(self.values):
            listbox.selection_set(index)
            listbox.activate(index)
            listbox.see(index)

        def close_popup(_event=None):
            self._close()

        def choose(_event=None):
            selection = listbox.curselection()
            if not selection:
                return
            value = self.values[selection[0]]
            try:
                if isinstance(self.variable, tk.IntVar):
                    self.variable.set(int(value))
                else:
                    self.variable.set(value)
            except Exception:
                self.variable.set(value)
            if self.command:
                try:
                    self.command()
                except Exception:
                    pass
            self._close()

        def wheel(event):
            listbox.yview_scroll(-1 if event.delta > 0 else 1, "units")
            return "break"

        listbox.bind("<ButtonRelease-1>", choose)
        listbox.bind("<Return>", choose)
        listbox.bind("<Escape>", close_popup)
        listbox.bind("<MouseWheel>", wheel)
        popup.bind("<MouseWheel>", wheel)
        popup.bind("<Escape>", close_popup)
        popup.bind("<Destroy>", lambda _e: None)

        popup.update_idletasks()
        width = max(62, self.winfo_width())
        height = popup.winfo_reqheight()
        x = self.winfo_rootx()
        y = self.winfo_rooty() + self.winfo_height()
        try:
            screen_w = self.winfo_screenwidth()
            screen_h = self.winfo_screenheight()
            if x + width > screen_w - 4:
                x = max(4, screen_w - width - 4)
            if y + height > screen_h - 4:
                y = max(4, self.winfo_rooty() - height)
        except Exception:
            pass
        popup.geometry(f"{width}x{height}+{x}+{y}")
        popup.deiconify()
        popup.lift()
        try:
            popup.focus_force()
            listbox.focus_set()
        except Exception:
            pass
        self._popup = popup
        self._listbox = listbox
        _ACTIVE_PICKER = self

        # Close on a click anywhere else in the owning window. Buttons reach
        # the toplevel through their bindtags, so this covers every child.
        try:
            self._outside_target = self.winfo_toplevel()
            self._outside_id = self._outside_target.bind(
                "<Button-1>", self._on_window_click, add="+")
        except Exception:
            self._outside_target = None
            self._outside_id = None
        # And close when the whole application loses focus.
        popup.bind("<FocusOut>", self._on_popup_focus_out)
        try:
            from .win32_api import app_is_foreground
            self._fg_was_ours = app_is_foreground()
        except Exception:
            self._fg_was_ours = False
        try:
            self.after(220, self._watch_focus)
        except Exception:
            pass

    def _on_window_click(self, event) -> None:
        if self._popup is None:
            return
        try:
            inside = (self.winfo_rootx() <= event.x_root
                      <= self.winfo_rootx() + self.winfo_width()
                      and self.winfo_rooty() <= event.y_root
                      <= self.winfo_rooty() + self.winfo_height())
        except Exception:
            inside = False
        if not inside:
            self._close()

    def _on_popup_focus_out(self, _event=None) -> None:
        if self._popup is None:
            return
        try:
            self.after(140, self._close_if_focus_left)
        except Exception:
            pass

    def _close_if_focus_left(self) -> None:
        if self._popup is None:
            return
        try:
            focused = self.focus_get()
        except Exception:
            focused = None
        if focused is None:
            self._close()
            return
        widget = focused
        while widget is not None:
            if widget is self._popup:
                return
            widget = getattr(widget, "master", None)
        self._close()

    def _watch_focus(self) -> None:
        """Close the popup once the whole application stops being foreground.

        Clicking the desktop or another application never reaches a Tk
        binding, so the Win32 foreground window is the only signal.
        """
        if self._popup is None:
            return
        if getattr(self, "_fg_was_ours", False):
            try:
                from .win32_api import app_is_foreground
                if not app_is_foreground():
                    self._close()
                    return
            except Exception:
                pass
        try:
            self.after(220, self._watch_focus)
        except Exception:
            pass

    def _close(self) -> None:
        global _ACTIVE_PICKER
        popup, self._popup = self._popup, None
        self._listbox = None
        target, bind_id = self._outside_target, self._outside_id
        self._outside_target = None
        self._outside_id = None
        if target is not None and bind_id:
            try:
                target.unbind("<Button-1>", bind_id)
            except Exception:
                pass
        if _ACTIVE_PICKER is self:
            _ACTIVE_PICKER = None
        if popup is not None:
            try:
                popup.destroy()
            except Exception:
                pass


class SettingsWindow:
    def __init__(self, app) -> None:
        self.app = app
        self.root = app.root
        self.win = tk.Toplevel(self.root)
        self.win.title(f"{APP_NAME}~鲸鲸 - 设置")
        self.win.configure(bg=theme.BG)
        self.win.geometry("880x700")
        self.win.minsize(700, 500)
        self.win.withdraw()
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self._current_section_body = None
        self._sections: list[tuple[tk.Frame, tk.Frame, tk.Label]] = []
        self._alloc_job = None
        self._emotion_ui_job = None
        self._config_save_job = None
        self._memory_status_job = None
        self._settle_job = None
        self._last_window_geom = None
        self._build()
        self.win.after(80, self._probe_cosyvoice_async)
        self.win.bind("<Configure>", self._on_window_configure, add="+")
        try:
            from PIL import Image, ImageTk
            icon = app.renderer.icon().resize((64, 64), Image.LANCZOS)
            self._icon = ImageTk.PhotoImage(icon)
            self.win.iconphoto(False, self._icon)
        except Exception:
            pass

    # ------------------------------------------------------------------ UI
    def _on_window_configure(self, event) -> None:
        """Pause pet repainting briefly while the settings window is moved."""
        if event.widget is not self.win:
            return
        try:
            geom = (self.win.winfo_x(), self.win.winfo_y(),
                    self.win.winfo_width(), self.win.winfo_height())
        except Exception:
            return
        if geom == self._last_window_geom:
            return
        self._last_window_geom = geom
        # Native title-bar dragging produces a stream of Configure events.  The
        # main tick keeps rendering the animated pet at 60 fps; skipping that
        # work for a short grace period keeps the drag responsive.
        self.app._interaction_render_pause_until = time.monotonic() + 0.20

    def _build(self) -> None:
        nav_width, item_height = 200, 38
        self._nav_width = nav_width
        self._nav_height = item_height

        self.shell = tk.Frame(self.win, bg=theme.SIDEBAR_BG)
        self.shell.pack(fill="both", expand=True)

        side = tk.Frame(self.shell, bg=theme.SIDEBAR_BG, width=nav_width)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        tk.Frame(self.shell, bg=theme.BORDER, width=1).pack(side="left", fill="y")

        self.content = tk.Frame(self.shell, bg=theme.BG)
        self.content.pack(side="left", fill="both", expand=True)
        # Wheel events on child widgets bubble up to the toplevel, so binding
        # here keeps every page scrollable without relying on canvas hover.
        self.win.bind("<MouseWheel>", self._wheel)

        head = tk.Frame(side, bg=theme.SIDEBAR_BG)
        head.pack(fill="x", padx=18, pady=(24, 0))
        tk.Label(head, text="设置", bg=theme.SIDEBAR_BG,
                 fg=theme.SIDEBAR_TITLE, font=theme.font(16, bold=True),
                 anchor="w").pack(fill="x", padx=5)
        tk.Label(head, text=f"v{APP_VERSION}", bg=theme.SIDEBAR_BG,
                 fg=theme.MUTED, font=theme.font(9), anchor="w").pack(
                     fill="x", padx=5, pady=(3, 0))

        nav = tk.Frame(side, bg=theme.SIDEBAR_BG)
        nav.pack(fill="x", padx=18, pady=(26, 18))

        # Profile card pinned to the bottom of the sidebar.
        profile = tk.Frame(side, bg=theme.SIDEBAR_BG)
        profile.pack(side="bottom", fill="x", padx=18, pady=(0, 20))
        self._avatar_photo = None
        try:
            from PIL import Image, ImageTk
            photo = ImageTk.PhotoImage(
                self.app.renderer.avatar().resize((40, 40), Image.LANCZOS))
            self._avatar_photo = photo
            tk.Label(profile, image=photo, bg=theme.SIDEBAR_BG, bd=0).pack(
                side="left", padx=(4, 9))
        except Exception:
            pass
        who = tk.Frame(profile, bg=theme.SIDEBAR_BG)
        who.pack(side="left", fill="x", expand=True)
        tk.Label(who, text="大肥鱼 ~ 鲸鲸", bg=theme.SIDEBAR_BG,
                 fg=theme.PAGE_TITLE, font=theme.font(10, bold=True),
                 anchor="w").pack(fill="x")
        tk.Label(who, text="蓝发鲸鱼娘", bg=theme.SIDEBAR_BG,
                 fg=theme.MUTED, font=theme.font(8), anchor="w").pack(
                     fill="x", pady=(1, 0))

        pages = [
            ("大肥鱼状态", "肚子饿不饿、开不开心", self._build_stats),
            ("样式设置", "调整鱼娘的大小、声音和陪伴方式", self._build_looks),
            ("对话与模型", "选择大脑、网络、在线 API 或本地 GGUF", self._build_engine),
            ("电脑控制", "管理允许聊天控制哪些程序", self._build_control),
            ("记忆控制", "长期记忆与主动搭话", self._build_memory),
            ("关于", "版本、快捷操作与素材署名", self._build_about),
        ]

        self._pages: list[dict] = []
        self._nav_items: list[tk.Canvas] = []
        for title, subtitle, builder in pages:
            holder = tk.Frame(self.content, bg=theme.BG)
            canvas = tk.Canvas(holder, bg=theme.BG, highlightthickness=0, bd=0)
            scroll = tk.Scrollbar(holder, orient="vertical", command=canvas.yview,
                                  bg=theme.BG, troughcolor=theme.BG, width=8, bd=0)
            canvas.configure(yscrollcommand=scroll.set)
            scroll.pack(side="right", fill="y")
            canvas.pack(side="left", fill="both", expand=True)
            inner = tk.Frame(canvas, bg=theme.BG)
            win_id = canvas.create_window((0, 0), window=inner, anchor="nw")
            canvas._win_id = win_id
            inner._last_size = (0, 0)
            inner.bind("<Configure>", lambda e, f=inner: self._on_inner_configure(f, e))
            canvas._last_size = (0, 0)
            canvas.bind("<Configure>", self._on_canvas_configure)
            canvas.bind("<Enter>", self._on_canvas_enter)
            canvas.bind("<Leave>", self._on_canvas_leave)

            # Build this page's controls inside its own scroll area.
            self.canvas, self.inner, self._win_id = canvas, inner, win_id
            self._section(title, subtitle)
            builder()
            tk.Frame(inner, bg=theme.BG, height=20).pack(fill="x")
            # Yield to Tk after each page.  The pet keeps repainting and
            # Windows does not mark the app as not responding while the
            # larger settings pages are being constructed.
            try:
                self.root.update()
            except Exception:
                pass
            try:
                self.app._present(force=True)
            except Exception:
                pass

            self._pages.append({"holder": holder, "canvas": canvas,
                                "inner": inner, "win_id": win_id,
                                "title": title})

        for index, page in enumerate(self._pages):
            page["holder"].grid(row=0, column=0, sticky="nsew")
            page["holder"].tkraise()
        self.content.grid_rowconfigure(0, weight=1)
        self.content.grid_columnconfigure(0, weight=1)
        for index, page in enumerate(self._pages):
            self._nav_items.append(self._nav_item(nav, index, page["title"]))
        self._install_copy_support()
        self._select_page(0)

    # ---------------------------------------------------------- navigation
    def _nav_item(self, parent, index: int, title: str) -> tk.Canvas:
        item = tk.Canvas(parent, height=self._nav_height, bg=theme.SIDEBAR_BG,
                         highlightthickness=0, bd=0, cursor="hand2")
        item.pack(fill="x", pady=(0, 6))
        item._selected = False
        item._hover = False
        item._title = title
        item._last_size = (0, 0)
        item.bind("<Configure>", lambda e, c=item: self._on_nav_configure(c, e))
        item.bind("<Button-1>", lambda _e, i=index: self._select_page(i))
        item.bind("<Enter>", lambda _e, c=item: self._nav_hover(c, True))
        item.bind("<Leave>", lambda _e, c=item: self._nav_hover(c, False))
        return item

    def _on_nav_configure(self, item: tk.Canvas, event) -> None:
        size = (int(event.width), int(event.height))
        if size == getattr(item, "_last_size", None):
            return
        item._last_size = size
        self._draw_nav(item)

    def _nav_hover(self, item: tk.Canvas, value: bool) -> None:
        item._hover = bool(value)
        self._draw_nav(item)

    def _draw_nav(self, item: tk.Canvas) -> None:
        item.delete("all")
        width = item.winfo_width()
        if width <= 1:
            width = max(120, self._nav_width - 36)
        height = self._nav_height
        selected = bool(getattr(item, "_selected", False))
        hover = bool(getattr(item, "_hover", False))
        if selected or hover:
            _rounded_polygon(item, 0, 0, width, height, 9,
                             fill=theme.NAV_SELECTED if selected
                             else theme.NAV_HOVER, outline="")
        item.create_text(14, height // 2, anchor="w",
                         text=getattr(item, "_title", ""),
                         font=theme.font(10, bold=selected),
                         fill=theme.SIDEBAR_TITLE if selected else theme.TEXT)

    def _select_page(self, index: int) -> None:
        if not getattr(self, "_pages", None):
            return
        # A dropdown belongs to the page it was opened from.
        _close_active_picker()
        index = max(0, min(len(self._pages) - 1, int(index)))
        self._page_index = index
        for position, page in enumerate(self._pages):
            if position == index:
                page["holder"].tkraise()
        active = self._pages[index]
        self.canvas = active["canvas"]
        self.inner = active["inner"]
        self._win_id = active["win_id"]
        for position, item in enumerate(self._nav_items):
            item._selected = position == index
            self._draw_nav(item)
        try:
            self._schedule_scroll_settle()
            if index == 0:
                self._refresh_stats()
            elif index == 3:
                self.refresh_memory_panel()
        except Exception:
            pass

    def _on_inner_configure(self, frame: tk.Frame, event) -> None:
        size = (int(event.width), int(event.height))
        if size == getattr(frame, "_last_size", None):
            return
        frame._last_size = size
        self._schedule_scroll_settle()

    def _on_canvas_configure(self, event) -> None:
        widget = event.widget
        size = (int(event.width), int(event.height))
        if size == getattr(widget, "_last_size", None):
            return
        widget._last_size = size
        win_id = getattr(widget, "_win_id", None)
        if win_id is not None:
            try:
                widget.itemconfigure(win_id, width=event.width)
            except Exception:
                pass
        if widget is self.canvas:
            self._schedule_scroll_settle()

    def _on_canvas_enter(self, _event=None) -> None:
        # Settle before accepting wheel events.  This avoids scrolling an
        # embedded frame that has not yet been repositioned after a section
        # expansion, which leaves a blank strip above section 1.
        self._settle_scroll()
        self.canvas.bind_all("<MouseWheel>", self._wheel)

    def _on_canvas_leave(self, _event=None) -> None:
        self.canvas.unbind_all("<MouseWheel>")
        self._settle_scroll()

    def _wheel(self, event) -> str:
        try:
            left = self.content.winfo_rootx()
            top = self.content.winfo_rooty()
            if not (left <= event.x_root < left + self.content.winfo_width()
                    and top <= event.y_root < top + self.content.winfo_height()):
                return "break"
        except Exception:
            pass
        bbox = self.canvas.bbox("all")
        if bbox:
            region_h = max(0, int(bbox[3] - bbox[1]))
            canvas_h = max(1, int(self.canvas.winfo_height()))
            if region_h <= canvas_h:
                self.canvas.yview_moveto(0.0)
                return "break"
        self.canvas.yview_scroll(int(-event.delta / 120), "units")
        self._schedule_scroll_settle()
        return "break"

    def _section(self, title: str, subtitle: str) -> tk.Frame:
        """Page heading plus the body frame that receives the controls."""
        header = tk.Frame(self.inner, bg=theme.BG)
        header.pack(fill="x", padx=26, pady=(24, 10))
        tk.Label(header, text=title, bg=theme.BG, fg=theme.PAGE_TITLE,
                 font=theme.font(17, bold=True), anchor="w").pack(fill="x")
        if subtitle:
            SelectableText(header, text=subtitle, bg=theme.BG, fg=theme.MUTED,
                           font=theme.font(9), anchor="w", height=1).pack(
                               fill="x", pady=(4, 0))
        body = tk.Frame(self.inner, bg=theme.BG)
        body.pack(fill="x")
        self._current_section_body = body
        self._sections.append((header, body, header))
        return body

    def _toggle_section(self, body: tk.Frame, arrow: tk.Label) -> None:
        if body.winfo_manager():
            body.pack_forget()
            arrow.configure(text="▶")
        else:
            body.pack(fill="x", after=arrow.master.master)
            arrow.configure(text="▼")
        self.inner.update_idletasks()
        if self._sections and body is self._sections[0][1] and body.winfo_manager():
            try:
                self.win.after(30, self._refresh_stats)
            except Exception:
                pass
        self._settle_scroll()
        if body is getattr(self, "memory_section_body", None):
            try:
                self.win.after(20, self.refresh_memory_panel)
            except Exception:
                pass

    def _switch_row(self, parent, title: str, subtitle: str,
                    variable: tk.BooleanVar, command) -> None:
        row = tk.Frame(parent, bg=theme.PANEL)
        row.pack(fill="x", pady=(5, 2))
        text_box = tk.Frame(row, bg=theme.PANEL)
        text_box.pack(side="left", fill="x", expand=True)
        SelectableText(text_box, text=title, bg=theme.PANEL, fg=theme.TEXT,
                 font=theme.font(9), anchor="w").pack(fill="x")
        if subtitle:
            SelectableText(text_box, text=subtitle, bg=theme.PANEL, fg=theme.MUTED,
                     font=theme.font(8), anchor="w").pack(fill="x", pady=(1, 0))
        ToggleSwitch(row, variable, command).pack(side="right", padx=(12, 0))
        tk.Frame(parent, bg=theme.BORDER, height=1).pack(fill="x", pady=(2, 1))

    def _panel(self, parent=None) -> tk.Frame:
        parent = parent or self._current_section_body or self.inner
        frame = tk.Frame(parent, bg=theme.PANEL, padx=18, pady=16,
                         highlightbackground=theme.CARD_BORDER,
                         highlightthickness=1, bd=0)
        frame.pack(fill="x", padx=26, pady=(0, 12))
        return frame

    def _label(self, parent, text: str, muted: bool = False, size: int = 9) -> tk.Label:
        return SelectableText(parent, text=text, bg=parent.cget("bg"),
                        fg=theme.MUTED if muted else theme.TEXT, font=theme.font(size))

    def _entry(self, parent, var: tk.StringVar, show: str | None = None,
               width: int = 40, font_size: int = 8) -> tk.Entry:
        e = tk.Entry(parent, textvariable=var, bg=theme.BG_SOFT, fg=theme.TEXT,
                     insertbackground=theme.ACCENT, relief="flat", bd=0,
                     font=theme.font(font_size), width=width, show=show or "",
                     highlightthickness=1, highlightbackground=theme.BORDER,
                     highlightcolor=theme.ACCENT)
        return e

    def _attach_placeholder(self, entry: tk.Entry, var: tk.StringVar,
                            text: str = "请选择模型") -> tk.Label:
        """Show a muted default label while the bound entry is empty."""
        hint = tk.Label(entry, text=text, bg=entry.cget("bg"), fg=theme.MUTED,
                        font=theme.font(8), bd=0, highlightthickness=0)

        def sync(*_args) -> None:
            try:
                empty = not (var.get() or "").strip()
                focused = entry.focus_get() is entry
                if empty and not focused:
                    hint.place(x=6, rely=0.5, anchor="w")
                    hint.lift()
                else:
                    hint.place_forget()
            except Exception:
                pass

        hint.bind("<Button-1>", lambda _e: (entry.focus_set(), "break")[1])
        entry.bind("<FocusIn>", lambda _e: sync(), add="+")
        entry.bind("<FocusOut>", lambda _e: sync(), add="+")
        var.trace_add("write", lambda *_args: sync())
        sync()
        return hint

    def _button(self, parent, text: str, command, accent: bool = False) -> tk.Button:
        return tk.Button(parent, text=text, command=command,
                         bg=theme.ACCENT_DEEP if accent else theme.PANEL_2,
                         fg="#FFFFFF" if accent else theme.TEXT,
                         activebackground=theme.ACCENT if accent else theme.BORDER,
                         activeforeground="#FFFFFF" if accent else theme.TEXT,
                         relief="flat", font=theme.font(9), cursor="hand2",
                         padx=12, pady=4, bd=0)

    # --------------------------------------------------------- computer control
    def _build_control(self) -> None:
        self._control_entries = computer_control.load_whitelist()
        p = self._panel()
        head = tk.Frame(p, bg=theme.PANEL)
        head.pack(fill="x")
        tk.Label(head, text="允许聊天控制的程序", bg=theme.PANEL, fg=theme.TEXT,
                 font=theme.font(10, bold=True), anchor="w").pack(side="left")
        self._button(head, "添加程序", self._add_control_program,
                     accent=True).pack(side="right")
        SelectableText(
            p,
            text="只有白名单中的程序才能通过聊天启动、切换或关闭；每次操作仍会弹窗确认。",
            bg=theme.PANEL, fg=theme.MUTED, font=theme.font(8),
            anchor="w", justify="left", wraplength=540,
        ).pack(fill="x", pady=(2, 4))
        self._control_count = SelectableText(
            p, text="", bg=theme.PANEL, fg=theme.MUTED, font=theme.font(8),
            anchor="w", height=1)
        self._control_count.pack(fill="x", pady=(0, 6))
        self._control_list = tk.Frame(p, bg=theme.PANEL)
        self._control_list.pack(fill="x")
        self._render_control_list()

        tip = self._panel()
        tk.Label(tip, text="聊天里可以这样说", bg=theme.PANEL, fg=theme.TEXT,
                 font=theme.font(9, bold=True), anchor="w").pack(fill="x")
        for line in ("/电脑 打开微信", "切换到 PotPlayer", "关闭 foobar2000"):
            SelectableText(tip, text=line, bg=theme.PANEL, fg=theme.ACCENT_DEEP,
                           font=("Consolas", 9), anchor="w").pack(
                               fill="x", pady=(2, 0))
        SelectableText(
            tip,
            text="白名单文件：" + str(computer_control.whitelist_path()),
            bg=theme.PANEL, fg=theme.MUTED, font=theme.font(8),
            anchor="w", justify="left", wraplength=540,
        ).pack(fill="x", pady=(7, 0))

    def _render_control_list(self) -> None:
        if not hasattr(self, "_control_list"):
            return
        for child in list(self._control_list.winfo_children()):
            child.destroy()
        entries = list(getattr(self, "_control_entries", []))
        try:
            self._control_count.configure(
                text=f"已允许 {len(entries)} 个程序")
        except Exception:
            pass
        if not entries:
            SelectableText(
                self._control_list, text="还没有白名单程序。点击右上角“添加程序”。",
                bg=theme.PANEL, fg=theme.MUTED, font=theme.font(8),
                anchor="w", height=2,
            ).pack(fill="x", pady=(8, 4))
            return
        for entry in entries:
            row = tk.Frame(self._control_list, bg=theme.PANEL)
            row.pack(fill="x", pady=(2, 0))
            left = tk.Frame(row, bg=theme.PANEL)
            left.pack(side="left", fill="x", expand=True)
            title = tk.Frame(left, bg=theme.PANEL)
            title.pack(fill="x")
            tk.Label(title, text=entry.name, bg=theme.PANEL, fg=theme.TEXT,
                     font=theme.font(9, bold=True), anchor="w").pack(side="left")
            if not entry.available:
                tk.Label(title, text="文件不存在", bg=theme.PANEL,
                         fg=theme.DANGER, font=theme.font(8), anchor="w").pack(
                             side="left", padx=(7, 0))
            tk.Label(left, text=entry.exe, bg=theme.PANEL, fg=theme.MUTED,
                     font=theme.font(8), anchor="w", justify="left",
                     wraplength=390).pack(fill="x", pady=(1, 0))
            actions = []
            for key, label in (("launch", "启动"), ("focus", "切换"),
                               ("close", "关闭")):
                if entry.allows(key):
                    actions.append(label)
            tk.Label(left, text=" · ".join(actions) if actions else "未授权操作",
                     bg=theme.PANEL, fg=theme.MUTED, font=theme.font(8),
                     anchor="w").pack(fill="x", pady=(1, 0))
            buttons = tk.Frame(row, bg=theme.PANEL)
            buttons.pack(side="right", padx=(8, 0), anchor="n")
            self._button(buttons, "编辑",
                         lambda e=entry: self._edit_control_program(e)).pack(
                             side="left", padx=(0, 4))
            self._button(buttons, "移除",
                         lambda e=entry: self._remove_control_program(e)).pack(
                             side="left")
            tk.Frame(self._control_list, bg=theme.BORDER, height=1).pack(
                fill="x", pady=(8, 0))

    def _control_dialog(self, entry=None) -> None:
        editing = entry is not None
        dlg = tk.Toplevel(self.win)
        dlg.title("编辑程序白名单" if editing else "添加程序白名单")
        dlg.configure(bg=theme.BG)
        dlg.geometry("600x450")
        dlg.transient(self.win)
        dlg.grab_set()
        page = tk.Frame(dlg, bg=theme.BG, padx=22, pady=16)
        page.pack(fill="both", expand=True)

        name_var = tk.StringVar(value=entry.name if editing else "")
        alias_var = tk.StringVar(
            value="、".join(entry.aliases[1:] if entry else []))
        exe_var = tk.StringVar(value=entry.exe if editing else "")
        launch_var = tk.BooleanVar(
            value=(not editing) or bool(entry and entry.allows("launch")))
        focus_var = tk.BooleanVar(
            value=(not editing) or bool(entry and entry.allows("focus")))
        close_var = tk.BooleanVar(
            value=(not editing) or bool(entry and entry.allows("close")))

        self._dialog_label(page, "程序名称")
        name_entry = self._entry(page, name_var, width=48)
        name_entry.pack(fill="x", ipady=5, pady=(0, 9))

        self._dialog_label(page, "聊天别名（用顿号或逗号分隔）")
        alias_entry = self._entry(page, alias_var, width=48)
        alias_entry.pack(fill="x", ipady=5, pady=(0, 9))

        self._dialog_label(page, "可执行文件")
        path_row = tk.Frame(page, bg=theme.BG)
        path_row.pack(fill="x", pady=(0, 9))
        exe_entry = self._entry(path_row, exe_var, width=42)
        exe_entry.pack(side="left", fill="x", expand=True, ipady=5)

        def browse() -> None:
            path = filedialog.askopenfilename(
                parent=dlg, title="选择允许控制的程序",
                filetypes=[("Windows 程序", "*.exe"), ("所有文件", "*.*")])
            if not path:
                return
            exe_var.set(path)
            if not name_var.get().strip():
                name_var.set(Path(path).stem)

        self._button(path_row, "浏览", browse).pack(side="left", padx=(6, 0))

        self._dialog_label(page, "允许的操作")
        permissions = tk.Frame(page, bg=theme.BG)
        permissions.pack(fill="x", pady=(1, 12))
        for text, variable in (("启动", launch_var), ("切换窗口", focus_var),
                               ("关闭窗口", close_var)):
            tk.Checkbutton(
                permissions, text=text, variable=variable,
                bg=theme.BG, fg=theme.TEXT, activebackground=theme.BG,
                activeforeground=theme.TEXT, selectcolor=theme.BG_SOFT,
                font=theme.font(9), bd=0, highlightthickness=0,
            ).pack(side="left", padx=(0, 14))

        note = SelectableText(
            page,
            text="保存后立即生效；白名单只控制程序操作，不限制打开网址、文件或调节音量。",
            bg=theme.BG, fg=theme.MUTED, font=theme.font(8),
            anchor="w", justify="left", wraplength=540, height=2,
        )
        note.pack(fill="x", pady=(0, 8))

        actions = tk.Frame(page, bg=theme.BG)
        actions.pack(fill="x", side="bottom")

        def save() -> None:
            name = name_var.get().strip()
            exe = exe_var.get().strip()
            if not name:
                messagebox.showinfo("缺少名称", "请填写程序名称。", parent=dlg)
                return
            if not exe:
                messagebox.showinfo("缺少路径", "请选择可执行文件。", parent=dlg)
                return
            selected = set()
            if launch_var.get():
                selected.add("launch")
            if focus_var.get():
                selected.add("focus")
            if close_var.get():
                selected.add("close")
            if not selected:
                messagebox.showinfo("没有权限", "至少允许一种操作。", parent=dlg)
                return
            aliases = [name]
            for value in re.split(r"[,，、\s]+", alias_var.get().strip()):
                value = value.strip()
                if value and value not in aliases:
                    aliases.append(value)
            titles = list(entry.window_titles) if entry else [name]
            for value in [name, *aliases]:
                if value not in titles:
                    titles.append(value)
            updated = computer_control.ProgramEntry(
                name=name, aliases=aliases, exe=exe,
                install_dir=str(Path(exe).parent),
                actions=selected, window_titles=titles,
            )
            entries = list(getattr(self, "_control_entries", []))
            if editing:
                for i, old in enumerate(entries):
                    if old is entry:
                        entries[i] = updated
                        break
            else:
                entries.append(updated)
            try:
                computer_control.save_whitelist(entries)
            except Exception as exc:
                messagebox.showerror("保存失败", str(exc), parent=dlg)
                return
            self._control_entries = computer_control.load_whitelist()
            self._render_control_list()
            dlg.destroy()

        self._button(actions, "保存", save, accent=True).pack(
            side="right", padx=(6, 0))
        self._button(actions, "取消", dlg.destroy).pack(side="right")
        dlg.protocol("WM_DELETE_WINDOW", dlg.destroy)
        dlg.wait_window()

    def _add_control_program(self) -> None:
        self._control_dialog()

    def _edit_control_program(self, entry) -> None:
        self._control_dialog(entry)

    def _remove_control_program(self, entry) -> None:
        if not messagebox.askyesno(
                "移除白名单",
                f"不再允许聊天控制“{entry.name}”？", parent=self.win):
            return
        entries = [e for e in getattr(self, "_control_entries", []) if e is not entry]
        try:
            computer_control.save_whitelist(entries)
        except Exception as exc:
            messagebox.showerror("保存失败", str(exc), parent=self.win)
            return
        self._control_entries = computer_control.load_whitelist()
        self._render_control_list()

    # --------------------------------------------------------------- engine
    # -------------------------------------------------------------- personas
    DEFAULT_PERSONA_DETAIL = default_persona_text()

    def _build_personas(self) -> None:
        p = self._panel()
        add_row = tk.Frame(p, bg=theme.PANEL)
        add_row.pack(fill="x")
        SelectableText(add_row, text="人设", bg=theme.PANEL, fg=theme.TEXT,
                 font=theme.font(10, bold=True), anchor="w").pack(side="left")
        tk.Button(add_row, text="添加", command=self._add_persona,
                  bg=theme.ACCENT_DEEP, fg="#FFFFFF",
                  activebackground=theme.ACCENT, activeforeground="#FFFFFF",
                  relief="flat", bd=0, font=theme.font(9), cursor="hand2",
                  padx=18, pady=3).pack(side="right")
        SelectableText(p, text="用户可以直观使用默认宠物人设，或者自行添加，每次只能开启一种人设。",
                 bg=theme.PANEL, fg=theme.MUTED, font=theme.font(8),
                 anchor="w", justify="left", wraplength=455).pack(fill="x", pady=(2, 5))
        self.persona_frame = tk.Frame(p, bg=theme.PANEL)
        self.persona_frame.pack(fill="x")
        self._render_personas()

    def _render_personas(self) -> None:
        for child in self.persona_frame.winfo_children():
            child.destroy()
        active = str(self.app.cfg.get("active_persona", "") or "")
        # Built-in default persona.
        row = tk.Frame(self.persona_frame, bg=theme.PANEL)
        row.pack(fill="x", pady=(2, 1))
        SelectableText(row, text="默认人设", bg=theme.PANEL, fg=theme.TEXT,
                 font=theme.font(9, bold=True), anchor="w").pack(side="left")
        if not active:
            SelectableText(row, text="使用中", bg=theme.PANEL, fg=theme.ACCENT,
                     font=theme.font(8)).pack(side="left", padx=(8, 0))
        tk.Button(row, text="预览", command=lambda: self._preview_persona(
                      "默认人设", self.DEFAULT_PERSONA_DETAIL, save_default=True),
                  bg=theme.PANEL, fg=theme.ACCENT, activebackground=theme.PANEL_2,
                  activeforeground=theme.TEXT, relief="flat", bd=0,
                  font=theme.font(8), cursor="hand2").pack(side="right")
        tk.Frame(self.persona_frame, bg=theme.BORDER, height=1).pack(fill="x", pady=(2, 1))
        for item in self.app.cfg.get("personas", []):
            pid = str(item.get("id", ""))
            selected = active == pid
            row = tk.Frame(self.persona_frame, bg=theme.PANEL)
            row.pack(fill="x", pady=(3, 1))
            top = tk.Frame(row, bg=theme.PANEL)
            top.pack(fill="x")
            SelectableText(top, text=str(item.get("name", "人设")), bg=theme.PANEL,
                     fg=theme.TEXT, font=theme.font(9, bold=True),
                     anchor="w").pack(side="left")
            tk.Button(top, text="删除", command=lambda i=pid: self._delete_persona(i),
                      bg=theme.PANEL, fg=theme.DANGER, activebackground=theme.PANEL_2,
                      activeforeground=theme.DANGER, relief="flat", bd=0,
                      font=theme.font(8), cursor="hand2").pack(side="right")
            tk.Button(top, text="编辑", command=lambda i=pid: self._edit_persona(i),
                      bg=theme.PANEL, fg=theme.ACCENT, activebackground=theme.PANEL_2,
                      activeforeground=theme.TEXT, relief="flat", bd=0,
                      font=theme.font(8), cursor="hand2").pack(side="right", padx=(0, 6))
            bottom = tk.Frame(row, bg=theme.PANEL)
            bottom.pack(fill="x", pady=(2, 0))
            try:
                created = time.strftime("%Y-%m-%d %H:%M",
                                        time.localtime(float(item.get("created_at", 0))))
            except Exception:
                created = ""
            SelectableText(bottom, text=created, bg=theme.PANEL, fg=theme.MUTED,
                     font=theme.font(8), anchor="w").pack(side="left")
            var = tk.BooleanVar(value=selected)
            ToggleSwitch(bottom, var,
                         lambda i=pid, v=var: self._persona_toggle(i, v)
                         ).pack(side="right")
            tk.Frame(self.persona_frame, bg=theme.BORDER, height=1).pack(fill="x", pady=(2, 1))

    def _persona_toggle(self, pid: str, var: tk.BooleanVar) -> None:
        if var.get():
            self.app.cfg.set_active_persona(pid)
        elif str(self.app.cfg.get("active_persona", "")) == pid:
            self.app.cfg.set_active_persona("")
        self.app.cfg.save()
        self._render_personas()

    def _delete_persona(self, pid: str) -> None:
        self.app.cfg.remove_persona(pid)
        self.app.cfg.save()
        self._render_personas()

    def _edit_persona(self, pid: str) -> None:
        item = self.app.cfg.persona(pid)
        if item:
            self._persona_dialog(item)

    def _add_persona(self) -> None:
        self._persona_dialog(None)

    def _preview_persona(self, name: str, detail: str,
                         *, save_default: bool = False) -> None:
        dlg = tk.Toplevel(self.win)
        dlg.title("默认人设预览" if save_default else "人设预览")
        dlg.configure(bg=theme.BG)
        dlg.geometry("460x460")
        dlg.minsize(360, 320)
        dlg.transient(self.win)
        dlg.grab_set()
        try:
            pass  # light theme: keep the native light title bar
        except Exception:
            pass
        page = tk.Frame(dlg, bg=theme.BG, padx=20, pady=16)
        page.pack(fill="both", expand=True)
        SelectableText(page, text=name, bg=theme.BG, fg=theme.ACCENT,
                       font=theme.font(11, bold=True), anchor="w").pack(fill="x")
        body = tk.Text(page, height=12, bg=theme.BG_SOFT, fg=theme.TEXT,
                       insertbackground=theme.ACCENT, relief="flat", bd=0,
                       highlightthickness=1, highlightbackground=theme.BORDER,
                       highlightcolor=theme.ACCENT,
                       font=theme.font(9), wrap="word", padx=8, pady=8)
        body.pack(fill="both", expand=True, pady=(8, 10))
        body.insert("1.0", detail)

        if save_default:
            def save() -> None:
                text = body.get("1.0", "end-1c").strip()
                if not text:
                    from tkinter import messagebox
                    messagebox.showwarning("无法保存", "默认人设内容不能为空。",
                                           parent=dlg)
                    return
                path = system_atlas_dir() / "默认人设.txt"
                try:
                    path.write_text(text + "\n", encoding="utf-8")
                except OSError as exc:
                    from tkinter import messagebox
                    messagebox.showerror("保存失败", f"无法写入默认人设：\n{exc}",
                                         parent=dlg)
                    return
                default_persona_text.cache_clear()
                type(self).DEFAULT_PERSONA_DETAIL = text
                self.DEFAULT_PERSONA_DETAIL = text
                dlg.destroy()
                self._render_personas()
                try:
                    self.inner.update_idletasks()
                    bbox = self.canvas.bbox("all")
                    if bbox:
                        self.canvas.configure(scrollregion=bbox)
                except Exception:
                    pass

            tk.Button(page, text="保存", command=save, bg=theme.ACCENT_DEEP,
                      fg="#FFFFFF", activebackground=theme.ACCENT,
                      activeforeground="#FFFFFF", relief="flat", bd=0,
                      font=theme.font(9), cursor="hand2", padx=28, pady=5).pack(
                          side="left", pady=(4, 0))
        else:
            body.configure(state="disabled")
            tk.Button(page, text="关闭", command=dlg.destroy, bg=theme.PANEL_2,
                      fg=theme.TEXT, activebackground=theme.BG_SOFT,
                      activeforeground=theme.ACCENT, relief="flat", bd=0,
                      font=theme.font(9), cursor="hand2", padx=24, pady=4).pack(
                          side="left", pady=(4, 0))
        self._place_dialog(dlg)

    def _persona_dialog(self, item: dict | None) -> None:
        editing = item is not None
        dlg = tk.Toplevel(self.win)
        dlg.title("编辑人设" if editing else "添加人设")
        dlg.configure(bg=theme.BG)
        dlg.geometry("430x620")
        dlg.resizable(False, False)
        dlg.transient(self.win)
        dlg.grab_set()
        try:
            pass  # light theme: keep the native light title bar
        except Exception:
            pass
        page = tk.Frame(dlg, bg=theme.BG, padx=20, pady=16)
        page.pack(fill="both", expand=True)
        SelectableText(page, text="人设名称", bg=theme.BG, fg=theme.TEXT,
                 font=theme.font(9, bold=True), anchor="w").pack(fill="x")
        name = tk.Entry(page, bg=theme.BG_SOFT, fg=theme.TEXT,
                        insertbackground=theme.ACCENT, relief="solid", bd=0,
                        highlightthickness=1, highlightbackground=theme.BORDER,
                        highlightcolor=theme.ACCENT, font=theme.font(9))
        name.pack(fill="x", ipady=5, pady=(3, 10))
        name.insert(0, str(item.get("name", "")) if editing else "")
        SelectableText(page, text="人设详情", bg=theme.BG, fg=theme.TEXT,
                 font=theme.font(9, bold=True), anchor="w").pack(fill="x")
        detail = tk.Text(page, height=10, bg=theme.BG_SOFT, fg=theme.TEXT,
                         insertbackground=theme.ACCENT, relief="flat", bd=0,
                         highlightthickness=1, highlightbackground=theme.BORDER,
                         highlightcolor=theme.ACCENT,
                         font=theme.font(9), padx=8, pady=8, wrap="word")
        detail.pack(fill="both", expand=True, pady=(3, 10))
        if editing:
            detail.insert("1.0", str(item.get("detail", "")))

        def save() -> None:
            label = name.get().strip() or "新人设"
            text = detail.get("1.0", "end-1c").strip()
            if editing and item is not None:
                self.app.cfg.update_persona(str(item.get("id")), label, text)
            else:
                self.app.cfg.add_persona(label, text)
            self.app.cfg.save()
            dlg.destroy()
            self._render_personas()

        buttons = tk.Frame(page, bg=theme.BG)
        buttons.pack(fill="x", pady=(2, 0))
        tk.Button(buttons, text="保存", command=save, bg=theme.ACCENT_DEEP,
                  fg="#FFFFFF", activebackground=theme.ACCENT,
                  activeforeground="#FFFFFF", relief="flat", bd=0,
                  font=theme.font(9), cursor="hand2", padx=28, pady=5).pack(side="left")
        tk.Button(buttons, text="取消", command=dlg.destroy, bg=theme.PANEL_2,
                  fg=theme.TEXT, activebackground=theme.BG_SOFT,
                  activeforeground=theme.ACCENT, relief="flat", bd=0,
                  font=theme.font(9), cursor="hand2", padx=20, pady=5).pack(side="left", padx=8)
        self._place_dialog(dlg)

    def _place_dialog(self, dlg: tk.Toplevel) -> None:
        try:
            dlg.update_idletasks()
            dw = dlg.winfo_width()
            dh = dlg.winfo_height()
            if dw <= 1:
                dw = dlg.winfo_reqwidth()
            if dh <= 1:
                dh = dlg.winfo_reqheight()
            sx = self.win.winfo_rootx()
            sy = self.win.winfo_rooty()
            sw = self.win.winfo_width()
            sh = self.win.winfo_height()
            screen_w = self.win.winfo_screenwidth()
            screen_h = self.win.winfo_screenheight()
            x = sx + sw + 12
            if x + dw > screen_w - 8:
                x = sx - dw - 12
            x = max(8, min(x, screen_w - dw - 8))
            y = sy + max(0, (sh - dh) // 2)
            y = max(8, min(y, screen_h - dh - 40))
            dlg.geometry(f"{dw}x{dh}+{x}+{y}")
            dlg.lift()
        except Exception:
            pass

    def _build_engine(self) -> None:
        self._build_personas()
        cfg = self.app.cfg
        mode = str(cfg.get("chat.engine", "auto"))
        self.engine_var = tk.StringVar(value=mode)
        self.net_var = tk.BooleanVar(value=bool(cfg.get("chat.network_enabled", True)))
        self.offline_mode_var = tk.BooleanVar(value=mode == "offline")
        self.local_mode_var = tk.BooleanVar(value=mode in ("local", "auto"))
        self.online_mode_var = tk.BooleanVar(value=mode in ("online", "auto"))

        top = self._panel()
        self._switch_row(top, "连接网络",
                         "联网用于查询网络信息，处理问题时仍需通过本地模型计算。",
                         self.net_var, self._network_changed)
        self._switch_row(top, "宠物模式（离线陪伴）",
                         "不加载本地模型，不使用在线 API，只作为宠物陪伴功能。",
                         self.offline_mode_var, self._pet_mode_changed)
        SelectableText(top, text="对话模式", bg=theme.PANEL, fg=theme.MUTED,
                 font=theme.font(8)).pack(anchor="w", pady=(3, 0))

        self.engine_area = tk.Frame(self._current_section_body or self.inner, bg=theme.BG)
        self.engine_area.pack(fill="x")

        # Local model.
        local = self._panel(self.engine_area)
        self.local_panel = local
        self._switch_row(local, "本地模式",
                         "可选择本地已下载的模型文件，不可与宠物模式同时使用。",
                         self.local_mode_var, self._local_mode_toggled)
        self.local_body = tk.Frame(local, bg=theme.PANEL)
        self.local_body.pack(fill="x")
        prow = tk.Frame(self.local_body, bg=theme.PANEL)
        prow.pack(fill="x", pady=(4, 0))
        SelectableText(prow, text="文案模型", bg=theme.PANEL, fg=theme.MUTED,
                       font=theme.font(8), anchor="w").pack(side="left")
        self.path_var = tk.StringVar(value=cfg.get("chat.local.gguf_path", ""))
        self.path_entry = self._entry(prow, self.path_var, width=24, font_size=8)
        self.path_entry.pack(side="left", fill="x", expand=True, padx=(6, 0))
        self._button(prow, "浏览", self._browse_model, accent=True).pack(side="left", padx=(8, 0))
        self._button(prow, "清空", self._clear_model).pack(side="left", padx=(6, 0))
        self.path_hint = self._attach_placeholder(self.path_entry, self.path_var)
        mmrow = tk.Frame(self.local_body, bg=theme.PANEL)
        mmrow.pack(fill="x", pady=(5, 0))
        SelectableText(mmrow, text="视觉模型", bg=theme.PANEL, fg=theme.MUTED,
                       font=theme.font(8), anchor="w").pack(side="left")
        self.mmproj_var = tk.StringVar(
            value=cfg.get("chat.local.mmproj_path", "") or "")
        self.mmproj_entry = self._entry(mmrow, self.mmproj_var, width=24, font_size=8)
        self.mmproj_entry.pack(side="left", fill="x", expand=True, padx=(6, 0))
        self._button(mmrow, "浏览", self._browse_mmproj,
                     accent=True).pack(side="left", padx=(8, 0))
        self._button(mmrow, "清空", self._clear_mmproj).pack(side="left", padx=(6, 0))
        self.mmproj_hint = self._attach_placeholder(self.mmproj_entry, self.mmproj_var)
        SelectableText(self.local_body,
                 text="截图学习需要支持视觉的主模型，并选择对应的视觉模型文件（mmproj）；加载后状态会显示“视觉”。",
                 bg=theme.PANEL, fg=theme.MUTED, font=theme.font(8),
                 justify="left", wraplength=470).pack(anchor="w", pady=(2, 0))
        brow = tk.Frame(self.local_body, bg=theme.PANEL)
        brow.pack(fill="x", pady=(8, 0))
        self._button(brow, "加载模型", self._load_model, accent=True).pack(side="left")
        self._button(brow, "卸载模型", self._unload_model).pack(side="left", padx=6)
        self._button(brow, "下载模型", self._download_model).pack(side="left")
        self._button(brow, "准备运行时", self._prepare_runtime).pack(side="left", padx=6)
        self.local_status = self._label(self.local_body, self.app.llm.status_text(), muted=True)
        self.local_status.pack(anchor="w", pady=(7, 0))
        SelectableText(self.local_body,
                 text="模型可以从 hf-mirror.com 或 ModelScope 下载；加载时会在后台启动 llama.cpp。",
                 bg=theme.PANEL, fg=theme.MUTED, font=theme.font(8),
                 justify="left", wraplength=470).pack(anchor="w", pady=(3, 0))

        self.limits = getattr(self.app, "_hardware_limits", None)
        if not self.limits:
            # Never run WMI/GPU probing on the Tk thread.  The app pre-warms
            # this cache in the background; this fallback only keeps the first
            # immediate open responsive.
            cpu = max(1, hardware.cpu_physical() or hardware.cpu_logical())
            ram = max(1024, hardware.total_ram_mb())
            self.limits = {
                "cpu_max": cpu, "cpu_logical": hardware.cpu_logical(),
                "cpu_physical": hardware.cpu_physical(), "ram_total": ram,
                "ram_max": ram, "gpu_total": 0, "gpu_max": 0,
                "gpu_discrete": False,
            }
        lim = self.limits
        self.gpu_discrete = bool(lim.get("gpu_discrete", False))
        self.gpu_available = (lim["gpu_max"] >= 1024
                              and self.gpu_discrete)
        tk.Frame(self.local_body, bg=theme.BORDER, height=1).pack(fill="x", pady=(10, 8))
        self._label(self.local_body, "本机硬件信息", size=10).pack(anchor="w")
        cached_info = str(getattr(self.app, "_hardware_summary", "") or "")
        self.gpu_info = SelectableText(
            self.local_body,
            text=cached_info or "正在检测硬件信息…",
            bg=theme.PANEL, fg=theme.MUTED, font=theme.font(8),
            justify="left", wraplength=450)
        self.gpu_info.pack(anchor="w", fill="x", pady=(2, 4))
        if not cached_info:
            self._load_hardware_summary_async()
        self._build_compute(self.local_body)

        # Online API.
        online = self._panel(self.engine_area)
        self.online_panel = online
        self._switch_row(online, "在线模式",
                         "可接入在线大模型，不可与宠物模式同时使用。",
                         self.online_mode_var, self._online_mode_toggled)
        self.online_body = tk.Frame(online, bg=theme.PANEL)
        self.online_body.pack(fill="x")
        self.base_var = tk.StringVar(value=cfg.get("chat.online.base_url", ""))
        self.model_var = tk.StringVar(value=cfg.get("chat.online.model", ""))
        self.key_var = tk.StringVar(value=cfg.get("chat.online.api_key", ""))
        for label, var, show in (("API 地址", self.base_var, None),
                                 ("模型名称", self.model_var, None),
                                 ("API Key", self.key_var, "*")):
            row = tk.Frame(self.online_body, bg=theme.PANEL)
            row.pack(fill="x", pady=(5, 0))
            SelectableText(row, text=label, bg=theme.PANEL, fg=theme.MUTED,
                     font=theme.font(8), width=9, anchor="w").pack(side="left")
            self._entry(row, var, show=show, width=36).pack(side="left", fill="x", expand=True)
        orow = tk.Frame(self.online_body, bg=theme.PANEL)
        orow.pack(fill="x", pady=(8, 0))
        self._button(orow, "保存", self._save_online, accent=True).pack(side="left")
        self._button(orow, "测试连接", self._test_online).pack(side="left", padx=6)
        self.online_status = self._label(orow, "未测试", muted=True)
        self.online_status.pack(side="left", padx=8)
        SelectableText(self.online_body,
                 text="未配置 Key 仅依赖网络；使用 API 聊天会自动发送到对应服务器。\n"
                      "Key 只保存在本机 data\\config.json 中。",
                 bg=theme.PANEL, fg=theme.MUTED, font=theme.font(8),
                 justify="left").pack(anchor="w", pady=(6, 0))
        self._update_engine_panels()

    def _load_hardware_summary_async(self) -> None:
        """Hardware WMI/GPU probing can take seconds; never block the dialog."""
        if getattr(self.app, "_hardware_summary", ""):
            return
        limits = dict(self.limits or {})

        def worker() -> None:
            try:
                text = hardware.describe_system(int(limits.get("gpu_total", 0) or 0))
            except Exception:
                text = "硬件信息检测失败；本地模型仍可正常加载。"
            self.app._hardware_summary = text
            try:
                self.app.post(lambda value=text: self._set_gpu_info(value))
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _set_gpu_info(self, text: str) -> None:
        try:
            if self.win.winfo_exists():
                self.gpu_info.configure(text=str(text))
                self._refresh_scroll()
        except Exception:
            pass

    def _update_engine_panels(self) -> None:
        # _switch_row already draws the divider below the switch. Keep that
        # single divider and collapse everything below it, so the following
        # panel moves up without adding another line.
        for frame_name, visible in (
                ("local_body", bool(self.local_mode_var.get())),
                ("online_body", bool(self.online_mode_var.get()))):
            frame = getattr(self, frame_name, None)
            if frame is None:
                continue
            if visible and not frame.winfo_manager():
                frame.pack(fill="x")
            elif not visible and frame.winfo_manager():
                frame.pack_forget()
        self.inner.update_idletasks()
        try:
            self._refresh_scroll()
        except Exception:
            pass
        try:
            bbox = self.canvas.bbox("all")
            if bbox:
                self.canvas.configure(scrollregion=bbox)
        except Exception:
            pass

    def _apply_modes(self) -> None:
        local = bool(self.local_mode_var.get())
        online = bool(self.online_mode_var.get())
        if self.offline_mode_var.get():
            mode = "offline"
        elif local and online:
            mode = "auto"
        elif local:
            mode = "local"
        elif online:
            mode = "online"
        else:
            mode = "offline"
        self.engine_var.set(mode)
        self.app.set_engine(mode)
        self.app.set_network_enabled(bool(self.net_var.get()))
        self._update_engine_panels()

    def _pet_mode_changed(self) -> None:
        if self.offline_mode_var.get():
            # Turning pet mode on closes both model modes.
            self.local_mode_var.set(False)
            self.online_mode_var.set(False)
        self._apply_modes()

    def _local_online_changed(self) -> None:
        if self.local_mode_var.get() or self.online_mode_var.get():
            # Turning either model mode on ends pet-only mode; local and online
            # are allowed to remain on together.
            self.offline_mode_var.set(False)
        self._apply_modes()

    def _local_mode_toggled(self) -> None:
        self._local_online_changed()
        on = bool(self.local_mode_var.get())
        self.app.brain.say(
            "大肥鱼可以读取本地模型了！" if on
            else "大肥鱼已关闭本地模型功能。", 5)

    def _online_mode_toggled(self) -> None:
        self._local_online_changed()
        on = bool(self.online_mode_var.get())
        self.app.brain.say(
            "大肥鱼可以使用网络模型了！" if on
            else "大肥鱼已关闭网络模型功能。", 5)

    def _network_changed(self) -> None:
        self.app.set_network_enabled(bool(self.net_var.get()))

    def _initial_compute_values(self) -> tuple[int, int, int]:
        lim = self.limits
        cfg = self.app.cfg
        cpu_max = max(1, lim["cpu_max"])
        ram_max = max(1024, lim["ram_max"])
        gpu_max = max(0, lim["gpu_max"])
        cpu = int(cfg.get("chat.local.threads", 0) or 0)
        if cpu <= 0:
            cpu = max(1, cpu_max // 2)
        cpu = hardware.clamp_step(cpu, 1, cpu_max, 1)
        cfg_mem = int(cfg.get("chat.local.memory_mb", 2048) or 2048)
        if bool(cfg.get("chat.local.memory_auto", True)) and cfg_mem in (0, 2048):
            mem = hardware.clamp_step(lim["ram_total"] // 2, 1024, ram_max, 512)
        else:
            mem = hardware.clamp_step(cfg_mem, 1024, ram_max, 512)
        cfg_gpu = int(cfg.get("chat.local.gpu_mb", 0) or 0)
        if (self.gpu_available and bool(cfg.get("chat.local.gpu_auto", True))
                and cfg_gpu == 0):
            gpu = hardware.clamp_step(lim["gpu_total"] // 2, 1024, gpu_max, 512)
        elif self.gpu_available and cfg_gpu > 0:
            gpu = hardware.clamp_step(cfg_gpu, 1024, gpu_max, 512)
        else:
            gpu = 0
        return cpu, mem, gpu

    def _build_compute(self, local: tk.Frame) -> None:
        tk.Frame(local, bg=theme.BORDER, height=1).pack(fill="x", pady=(10, 8))
        self._label(local, "计算资源分配", size=10).pack(anchor="w")
        SelectableText(local, text="加载模型后每次修改分配，都需要重新加载模型。",
                 bg=theme.PANEL, fg=theme.MUTED, font=theme.font(8)).pack(anchor="w", pady=(2, 2))

        lim = self.limits
        cpu_max = max(1, lim["cpu_max"])
        ram_max = max(1024, lim["ram_max"])
        gpu_max = max(1024, lim["gpu_max"]) if self.gpu_available else 0
        cpu, mem, gpu = self._initial_compute_values()
        gpu_on = bool(self.gpu_available and gpu >= 1024)
        self.gpu_on_var = tk.BooleanVar(value=gpu_on)
        if gpu_on:
            self._gpu_last = gpu
        elif self.gpu_available:
            self._gpu_last = min(4096, gpu_max)
        else:
            self._gpu_last = 0
        gpu_val = gpu if gpu_on else self._gpu_last

        self.cpu_var = tk.IntVar(value=cpu)
        self.mem_var = tk.IntVar(value=mem)
        self.gpu_var = tk.IntVar(value=gpu_val)
        self.cpu_value = self._slider_row(local, "CPU 内核", 1, cpu_max, 1,
                                          self.cpu_var, lambda _v: self._schedule_refresh_alloc(), " 核")
        self.mem_value = self._slider_row(local, "Memory 内存", 1024, ram_max, 512,
                                          self.mem_var, lambda _v: self._schedule_refresh_alloc(), " MB")
        gpu_row = tk.Frame(local, bg=theme.PANEL)
        gpu_row.pack(fill="x", pady=(8, 0))
        SelectableText(gpu_row, text="GPU 加速（Vulkan）", bg=theme.PANEL, fg=theme.TEXT,
                 font=theme.font(9)).pack(side="left")
        self.gpu_switch = ToggleSwitch(gpu_row, self.gpu_on_var, self._toggle_gpu)
        self.gpu_switch.pack(side="right")
        if not self.gpu_discrete:
            SelectableText(
                local, text="未检测到独立显卡，GPU 加速不可用。",
                bg=theme.PANEL, fg=theme.MUTED, font=theme.font(8),
            ).pack(anchor="w", pady=(3, 0))
        self.gpu_value = self._slider_row(local, "GPU 显存", 1024, max(1024, gpu_max), 512,
                                          self.gpu_var, lambda _v: self._schedule_refresh_alloc(), " MB")
        self.gpu_slider = self.gpu_value.slider
        self._update_gpu_state()

        row = tk.Frame(local, bg=theme.PANEL)
        row.pack(fill="x", pady=(9, 0))
        self._button(row, "应用资源", self._apply_compute, accent=True).pack(side="left")
        self.alloc_label = SelectableText(row, text="", bg=theme.PANEL, fg=theme.ACCENT,
                                    font=theme.font(8), justify="left", wraplength=330)
        self.alloc_label.pack(side="left", padx=10)
        SelectableText(local,
                 text="CPU 线程 → -t；内存预算 → 上下文 -c；GPU 显存 → 卸载层 -ngl。\n"
                      "超过本机上限会自动收回，内存和显存按 0.5 GB 步进。",
                 bg=theme.PANEL, fg=theme.MUTED, font=theme.font(8),
                 justify="left").pack(anchor="w", pady=(6, 0))
        self._refresh_alloc()

    # ------------------------------------------------------------------ looks
    def _build_looks(self) -> None:
        p = self._panel()
        current_scale = max(0.35, min(1.05, float(self.app.cfg.get("appearance.scale", SCALE_BASE))))
        scale_pct = max(SCALE_MIN_PCT, min(SCALE_MAX_PCT,
                                           int(round(current_scale / SCALE_BASE * 100 / 5.0)) * 5))
        self.scale_var = tk.IntVar(value=scale_pct)
        self.scale_value = self._slider_row(p, "缩放", SCALE_MIN_PCT, SCALE_MAX_PCT, 5,
                                            self.scale_var, self._scale_changed, "%")
        self.topmost_var = tk.BooleanVar(value=bool(self.app.cfg.get("appearance.always_on_top", True)))
        self.sound_var = tk.BooleanVar(value=bool(self.app.cfg.get("behavior.sound", True)))
        self.voice_var = tk.BooleanVar(value=bool(self.app.cfg.get("voice.enabled", True)))
        self.autostart_var = tk.BooleanVar(value=bool(self.app.cfg.get("behavior.autostart", False)))
        self.capture_var = tk.BooleanVar(value=bool(self.app.cfg.get("appearance.hide_from_capture", False)))
        self.dnd_var = tk.BooleanVar(value=bool(self.app.cfg.get("behavior.do_not_disturb", False)))
        switch_box = tk.Frame(p, bg=theme.PANEL)
        switch_box.pack(fill="x", pady=(6, 0))
        # Reference order from the supplied switch design.
        self._switch_row(switch_box, "开机自启宠物", "", self.autostart_var, self._toggle_autostart)
        self._switch_row(switch_box, "置顶宠物", "", self.topmost_var, self._toggle_topmost)
        self._switch_row(switch_box, "截图隐藏宠物", "同时包含宠物的气泡文字",
                         self.capture_var, self._toggle_capture)
        self._switch_row(switch_box, "宠物免打扰", "宠物不再有多余动作和气泡文字",
                         self.dnd_var, self._toggle_dnd)

        self.bubble_scale_var = tk.IntVar(
            value=round(float(self.app.cfg.get("appearance.bubble_scale", 1.0)) * 100))
        self.bubble_scale_value = self._slider_row(
            p, "气泡文字大小", 30, 200, 5, self.bubble_scale_var,
            self._bubble_scale_changed, "%")
        self.bubble_seconds_var = tk.IntVar(
            value=round(float(self.app.cfg.get("appearance.bubble_seconds", 10.0))))
        self.bubble_seconds_value = self._slider_row(
            p, "气泡驻留时间", 10, 200, 5, self.bubble_seconds_var,
            self._bubble_seconds_changed, " 秒")
        interval_index = max(0, min(len(SPEAK_INTERVALS) - 1,
                                    int(self.app.cfg.get("behavior.speak_interval", 1))))
        self.speak_var = tk.StringVar(value=SPEAK_INTERVALS[interval_index][0])
        srow = tk.Frame(p, bg=theme.PANEL)
        srow.pack(fill="x", pady=(6, 0))
        SelectableText(srow, text="说话间隔", bg=theme.PANEL, fg=theme.TEXT,
                 font=theme.font(9), width=10, anchor="w").pack(side="left")
        labels = [item[0] for item in SPEAK_INTERVALS]
        self.speak_picker = DropdownPicker(
            srow, self.speak_var, labels, width=18,
            command=lambda: self._speak_interval_changed(self.speak_var.get()))
        self.speak_picker.pack(side="left", fill="x", expand=True)
        self.action_interval_var = tk.IntVar(
            value=round(float(self.app.cfg.get("behavior.action_interval", 60.0))))
        self.action_interval_value = self._slider_row(
            p, "动作间隔时间", 20, 200, 5, self.action_interval_var,
            self._action_interval_changed, " 秒")

        # Action range: one card per category directory under action/.
        SelectableText(p, text="动作范围", bg=theme.PANEL, fg=theme.TEXT,
                 font=theme.font(10, bold=True), anchor="w").pack(fill="x", pady=(10, 0))
        SelectableText(p, text="宠物只表演所选分类中的动作；不选则按默认原地眨眼规则播放。",
                 bg=theme.PANEL, fg=theme.MUTED, font=theme.font(8),
                 anchor="w").pack(fill="x", pady=(1, 5))
        self.action_range_vars: dict[str, tk.BooleanVar] = {}
        self.action_range_cards: list[tuple] = []
        selected_ranges = set(self.app.cfg.get("behavior.action_ranges", []) or [])
        categories = self.app.action_menu_categories()
        cards = tk.Frame(p, bg=theme.PANEL)
        cards.pack(fill="x")
        for col in range(3):
            cards.columnconfigure(col, weight=1)
        for i, (category, _actions) in enumerate(categories):
            display = self.app.action_category_display_name(category)
            var = tk.BooleanVar(value=category in selected_ranges)
            card = tk.Frame(cards, bg=theme.PANEL,
                            highlightbackground=theme.BORDER,
                            highlightthickness=1, cursor="hand2")
            card.grid(row=i // 3, column=i % 3, sticky="ew", padx=(0, 6), pady=(0, 6))
            check = CheckMark(card, var)
            check.pack(side="left", padx=(9, 0), pady=7)
            label = tk.Label(card, text=display, bg=theme.PANEL, fg=theme.TEXT,
                             font=theme.font(9), anchor="w", padx=6,
                             cursor="hand2")
            label.pack(side="left", fill="x", expand=True, pady=5)
            for widget in (card, label, check):
                widget.bind("<Button-1>", lambda _e, v=var: self._toggle_action_range(v))
            self.action_range_vars[category] = var
            self.action_range_cards.append((category, card, label, check, var))
        if not categories:
            SelectableText(p, text="未找到 action 动作分类文件夹。", bg=theme.PANEL,
                     fg=theme.MUTED, font=theme.font(8), anchor="w").pack(fill="x")
        self._refresh_action_range_cards()

        self._switch_row(p, "宠物语音", "", self.voice_var, self._toggle_voice)
        self.voice_controls = tk.Frame(p, bg=theme.PANEL)
        self.voice_controls.pack(fill="x")
        engine_row = tk.Frame(self.voice_controls, bg=theme.PANEL)
        engine_row.pack(fill="x", pady=(2, 0))
        SelectableText(engine_row, text="语音引擎", bg=theme.PANEL,
                       fg=theme.MUTED, font=theme.font(8), anchor="w").pack(side="left")
        backend = str(self.app.cfg.get("voice.backend", "sapi") or "sapi")
        cosy_ready = self._cached_cosyvoice() is not None
        shown_backend = backend
        if backend == "cosyvoice" and not cosy_ready:
            shown_backend = "piper" if self.app.voice.piper_available else "sapi"
        engine_labels = {"sapi": "默认语音", "piper": "Piper 语音"}
        if cosy_ready:
            engine_labels["cosyvoice"] = "CosyVoice2"
        if shown_backend not in engine_labels:
            shown_backend = "sapi"
        self.voice_engine_var = tk.StringVar(value=engine_labels[shown_backend])
        self.voice_engine_picker = DropdownPicker(
            engine_row, self.voice_engine_var, list(engine_labels.values()),
            width=12, command=lambda: self._voice_engine_changed(
                self.voice_engine_var.get()))
        self.voice_engine_picker.pack(side="right", padx=(8, 0))
        self.voice_cosyvoice_row = tk.Frame(self.voice_controls, bg=theme.PANEL)
        SelectableText(self.voice_cosyvoice_row, text="CosyVoice 设备", bg=theme.PANEL,
                       fg=theme.MUTED, font=theme.font(8), anchor="w").pack(side="left")
        device = str(self.app.cfg.get("voice.cosyvoice_device", "cpu") or "cpu").lower()
        self.cosyvoice_device_var = tk.StringVar(
            value="GPU" if device == "gpu" else "CPU")
        self.cosyvoice_device_picker = DropdownPicker(
            self.voice_cosyvoice_row, self.cosyvoice_device_var, ["CPU", "GPU"],
            width=8, command=lambda: self._voice_cosyvoice_device_changed(
                self.cosyvoice_device_var.get()))
        self.cosyvoice_device_picker.pack(side="right", padx=(8, 0))
        self.voice_piper_row = tk.Frame(self.voice_controls, bg=theme.PANEL)
        SelectableText(self.voice_piper_row, text="Piper 音色", bg=theme.PANEL,
                       fg=theme.MUTED, font=theme.font(8), anchor="w").pack(side="left")
        piper_voice = str(self.app.cfg.get("voice.piper_voice", "huayan-medium")
                          or "huayan-medium")
        if piper_voice not in ("huayan-medium",):
            piper_voice = "huayan-medium"
        self.piper_voice_var = tk.StringVar(value=piper_voice)
        self.piper_voice_picker = DropdownPicker(
            self.voice_piper_row, self.piper_voice_var,
            ["huayan-medium"], width=14,
            command=lambda: self._voice_piper_changed(
                self.piper_voice_var.get()))
        self.piper_voice_picker.pack(side="right", padx=(8, 0))
        self.voice_volume_var = tk.IntVar(
            value=max(0, min(100, int(self.app.cfg.get("voice.volume", 55)))))
        self.voice_volume_value = self._slider_row(
            self.voice_controls, "语音音量", 0, 100, 5, self.voice_volume_var,
            self._voice_volume_changed, "%")
        rate = max(-10, min(10, int(self.app.cfg.get("voice.rate", 0))))
        self.voice_rate_var = tk.IntVar(value=rate)
        self.voice_rate_value = self._slider_row(
            self.voice_controls, "语音语速", -10, 10, 1, self.voice_rate_var,
            self._voice_rate_changed, "")
        self.voice_rate_value.configure(text=f"{rate:+d}")
        voice_row = tk.Frame(self.voice_controls, bg=theme.PANEL)
        voice_row.pack(fill="x", pady=(4, 0))
        self.voice_status = SelectableText(
            voice_row, text="", bg=theme.PANEL, fg=theme.MUTED,
            font=theme.font(8), anchor="w")
        self.voice_status.pack(side="left", fill="x", expand=True)
        tk.Button(voice_row, text="试听语音", command=self._test_voice,
                  bg=theme.PANEL_2, fg=theme.TEXT, activebackground=theme.BG_SOFT,
                  activeforeground=theme.ACCENT, relief="flat", font=theme.font(8),
                  cursor="hand2", padx=10, pady=2).pack(side="right")
        self._sync_voice_visibility()
        self._refresh_voice_status()

    def _cached_cosyvoice(self):
        try:
            ts, cached = getattr(self.app.voice, "_cosy_cache", (0.0, None))
            if cached and time.time() - float(ts) < 30.0:
                return cached
        except Exception:
            pass
        return None

    def _probe_cosyvoice_async(self) -> None:
        if getattr(self, "_cosy_probe_running", False):
            return
        self._cosy_probe_running = True

        def work() -> None:
            try:
                info = self.app.voice.cosyvoice_client().health()
            except Exception:
                info = None
            try:
                self.app.voice._cosy_cache = (time.time(), info)
            except Exception:
                pass
            self._cosy_probe_running = False
            try:
                self.app.post(lambda: self._apply_cosy_probe(info))
            except Exception:
                pass

        threading.Thread(target=work, daemon=True).start()

    def _apply_cosy_probe(self, info) -> None:
        try:
            if not self.win.winfo_exists():
                return
        except Exception:
            return
        picker = getattr(self, "voice_engine_picker", None)
        if picker is not None:
            values = ["默认语音", "Piper 语音"]
            if info:
                values.append("CosyVoice2")
            picker.values = values
            pref = str(self.app.cfg.get("voice.backend", "sapi") or "sapi")
            if pref == "cosyvoice" and info:
                self.voice_engine_var.set("CosyVoice2")
            elif pref == "cosyvoice" and not info:
                self.voice_engine_var.set(
                    "Piper 语音" if self.app.voice.piper_available else "默认语音")
        self._refresh_voice_status()

    def _voice_engine_changed(self, value: str) -> None:
        mapping = {"默认语音": ("sapi", "默认语音"),
                   "Piper 语音": ("piper", "Piper 语音"),
                   "CosyVoice2": ("cosyvoice", "CosyVoice2")}
        text = str(value)
        backend, label = ("sapi", "默认语音")
        for key, pair in mapping.items():
            if key in text:
                backend, label = pair
                break
        self.voice_engine_var.set(label)
        self.app.set_voice_backend(backend)
        self._sync_voice_visibility()
        self._refresh_voice_status()

    def _voice_cosyvoice_device_changed(self, value: str) -> None:
        text = "GPU" if "GPU" in str(value).upper() else "CPU"
        self.cosyvoice_device_var.set(text)
        self.app.set_cosyvoice_device("gpu" if text == "GPU" else "cpu")
        self._refresh_voice_status()

    def _voice_piper_changed(self, value: str) -> None:
        value = str(value)
        self.piper_voice_var.set(value)
        self.app.set_piper_voice(value)
        self._refresh_voice_status()

    def _sync_voice_visibility(self) -> None:
        if not hasattr(self, "voice_controls"):
            return
        visible = bool(self.voice_var.get())
        if visible and not self.voice_controls.winfo_manager():
            self.voice_controls.pack(fill="x", pady=(0, 2))
        elif not visible and self.voice_controls.winfo_manager():
            self.voice_controls.pack_forget()
        if hasattr(self, "voice_piper_row"):
            piper_selected = self.app.voice.cached_backend() == "piper"
            if visible and piper_selected and not self.voice_piper_row.winfo_manager():
                anchor = getattr(self, "voice_volume_value", None)
                before = anchor.master.master if anchor is not None else None
                if before is not None and before.winfo_exists():
                    self.voice_piper_row.pack(fill="x", pady=(2, 0), before=before)
                else:
                    self.voice_piper_row.pack(fill="x", pady=(2, 0))
            elif (not visible or not piper_selected) and self.voice_piper_row.winfo_manager():
                self.voice_piper_row.pack_forget()
        if hasattr(self, "voice_cosyvoice_row"):
            cosy_selected = self.app.voice.cached_backend() == "cosyvoice"
            if visible and cosy_selected and not self.voice_cosyvoice_row.winfo_manager():
                anchor = getattr(self, "voice_volume_value", None)
                before = anchor.master.master if anchor is not None else None
                if before is not None and before.winfo_exists():
                    self.voice_cosyvoice_row.pack(fill="x", pady=(2, 0), before=before)
                else:
                    self.voice_cosyvoice_row.pack(fill="x", pady=(2, 0))
            elif (not visible or not cosy_selected) and self.voice_cosyvoice_row.winfo_manager():
                self.voice_cosyvoice_row.pack_forget()
        self.inner.update_idletasks()
        try:
            bbox = self.canvas.bbox("all")
            if bbox:
                self.canvas.configure(scrollregion=bbox)
        except Exception:
            pass

    def _voice_backend_pref(self) -> str:
        # 用户选择的后端：不受服务是否在线影响
        try:
            value = str(self.app.cfg.get("voice.backend", "sapi") or "sapi").lower()
        except Exception:
            value = "sapi"
        return value if value in ("piper", "cosyvoice") else "sapi"

    def _refresh_voice_status(self) -> None:
        try:
            backend = self.app.voice.cached_backend()
            if backend == "piper":
                if self.app.voice.piper_available:
                    voice = self.app.cfg.get("voice.piper_voice", "huayan-medium")
                    self.voice_status.configure(
                        text=f"语音引擎：Piper · {voice} 就绪", fg=theme.MUTED)
                else:
                    err = (self.app.voice.error or "运行时或音色文件缺失")[:80]
                    self.voice_status.configure(
                        text=f"Piper 语音不可用：{err}", fg="#D98C8C")
            elif backend == "cosyvoice":
                info = self._cached_cosyvoice()
                want = "GPU" if str(self.app.cfg.get(
                    "voice.cosyvoice_device", "cpu")).lower() == "gpu" else "CPU"
                if info:
                    actual = str(info.get("device") or "?").upper()
                    model = str(info.get("model") or "CosyVoice2")
                    self.voice_status.configure(
                        text=f"语音引擎：{model} · {actual} 就绪（已请求 {want}）",
                        fg=theme.MUTED)
                else:
                    err = (self.app.voice.error or "服务未启动")[:70]
                    self.voice_status.configure(
                        text=f"CosyVoice 未连接（{want}）：{err}", fg="#D98C8C")
            elif backend == "sapi" and bool(getattr(self.app.voice, "_win32_ready", False)):
                self.voice_status.configure(
                    text="语音引擎：win32com SAPI 就绪", fg=theme.MUTED)
            else:
                err = (self.app.voice.error or "SAPI 不可用")[:80]
                self.voice_status.configure(text=f"语音引擎不可用：{err}", fg="#D98C8C")
            notice = getattr(self.app.voice, "notice", "")
            if notice and not self.app.voice.error:
                self.voice_status.configure(text=str(notice)[:90], fg=theme.ACCENT)
        except Exception:
            pass

    def _test_voice(self) -> None:
        # Keep the preview in lockstep with the two sliders even if a change
        # callback was skipped (for example while the user drags quickly).
        try:
            self.app.set_voice_volume(int(self.voice_volume_var.get()))
        except Exception:
            pass
        try:
            self.app.set_voice_rate(int(self.voice_rate_var.get()))
        except Exception:
            pass
        backend = self.app.voice.cached_backend()
        if backend == "cosyvoice":
            self.app.voice.invalidate_cosyvoice_status()
        # The availability probe and synthesis run in VoiceService's worker.
        # Returning immediately keeps the settings button responsive.
        try:
            self.voice_status.configure(text="正在试听…（请检查系统输出设备）",
                                       fg=theme.ACCENT)
        except Exception:
            pass
        self.app.speak_text("这是大肥鱼的语音试听。", force=True)
        try:
            delay = {"piper": 4500, "cosyvoice": 8000}.get(backend, 2500)
            self.win.after(delay, self._voice_test_result)
        except Exception:
            pass

    def _voice_test_result(self) -> None:
        try:
            backend = self.app.voice.cached_backend()
            if self.app.voice.error:
                self.voice_status.configure(
                    text="语音调用失败：" + self.app.voice.error[:80], fg="#D98C8C")
            elif backend == "piper":
                self.voice_status.configure(
                    text="Piper 已调用；若仍无声，请检查 Windows 音量合成器/输出设备。",
                    fg=theme.MUTED)
            elif backend == "cosyvoice":
                self.voice_status.configure(
                    text="CosyVoice2 已调用；若仍无声，请检查 Windows 音量合成器/输出设备。",
                    fg=theme.MUTED)
            else:
                self.voice_status.configure(
                    text="SAPI 已调用；若仍无声，请检查 Windows 音量合成器/输出设备。",
                    fg=theme.MUTED)
        except Exception:
            pass

    def _slider_row(self, parent, label: str, low: int, high: int, step: int,
                    var: tk.IntVar, command, suffix: str) -> tk.Label:
        box = tk.Frame(parent, bg=theme.PANEL)
        box.pack(fill="x", pady=(7, 0))
        head = tk.Frame(box, bg=theme.PANEL)
        head.pack(fill="x")
        SelectableText(head, text=label, bg=theme.PANEL, fg=theme.TEXT,
                 font=theme.font(9), anchor="w").pack(side="left")
        value = SelectableText(head, text=f"{var.get()}{suffix}", bg=theme.PANEL,
                         fg=theme.ACCENT, font=theme.font(9, bold=True), width=11)
        value.pack(side="right")
        def changed(v):
            value.configure(text=f"{int(v)}{suffix}")
            if command:
                command(v)

        slider = FlatSlider(box, var, low, high, step, command=changed)
        slider.pack(fill="x", pady=(1, 0))
        value.slider = slider
        return value

    # -------------------------------------------------------------- reminders
    def _build_stats(self) -> None:
        p = self._panel()
        self._stat_canvases: dict[str, tk.Canvas] = {}
        self._stat_values: dict[str, tk.Label] = {}
        rows = [
            ("hunger", "饥饿", "#7ED321"),
            ("mood", "心情", "#F5A623"),
        ]
        for key, label, color in rows:
            row = tk.Frame(p, bg=theme.PANEL)
            row.pack(fill="x", pady=5)
            SelectableText(row, text=label, bg=theme.PANEL, fg=theme.TEXT,
                     font=theme.font(10), width=6, anchor="w").pack(side="left")
            val = SelectableText(row, text="0 / 100", bg=theme.PANEL, fg=theme.ACCENT,
                           font=theme.font(9, bold=True), width=10, anchor="e")
            val.pack(side="right")
            c = tk.Canvas(row, height=10, bg=theme.BG_SOFT, highlightthickness=0,
                          bd=0)
            c.pack(side="left", fill="x", expand=True, padx=(2, 10))
            c.create_rectangle(0, 0, 0, 10, fill=color, outline="", tags="bar")
            self._stat_canvases[key] = c
            self._stat_values[key] = val
        actions = tk.Frame(p, bg=theme.PANEL)
        actions.pack(fill="x", pady=(9, 0))
        for text, command in (("喂食", self.app.menu_feed),
                              ("喝水", self.app.menu_drink),
                              ("摸摸", self.app.menu_pet)):
            tk.Button(actions, text=text, command=command,
                      bg=theme.ACCENT_DEEP, fg="#FFFFFF",
                      activebackground=theme.ACCENT, activeforeground="#FFFFFF",
                      relief="flat", bd=0, font=theme.font(9), cursor="hand2",
                      padx=18, pady=4).pack(side="left", expand=True,
                                           fill="x", padx=(0, 8))
        tk.Frame(p, bg=theme.BORDER, height=1).pack(fill="x", pady=(9, 0))
        SelectableText(p, text="短时情绪", bg=theme.PANEL, fg=theme.TEXT,
                 font=theme.font(10, bold=True), anchor="w").pack(fill="x", pady=(7, 0))
        SelectableText(p, text="心情长期变化；短时情绪持续 120 秒，点击已选情绪可取消。",
                 bg=theme.PANEL, fg=theme.MUTED, font=theme.font(8),
                 anchor="w").pack(fill="x", pady=(1, 4))
        emotion_grid = tk.Frame(p, bg=theme.PANEL)
        emotion_grid.pack(fill="x")
        for i in range(4):
            emotion_grid.columnconfigure(i, weight=1)
        self._emotion_buttons = {}
        emotions = (
            ("happy", "开心"), ("sad", "难过"), ("angry", "生气"),
            ("shy", "害羞"), ("surprised", "惊讶"), ("sleepy", "困倦"),
            ("curious", "好奇"),
        )
        for i, (key, label) in enumerate(emotions):
            button = tk.Button(
                emotion_grid, text=label,
                command=lambda k=key: self._set_emotion(k),
                bg=theme.PANEL_2, fg=theme.TEXT,
                activebackground=theme.ACCENT_DEEP, activeforeground="#FFFFFF",
                relief="flat", bd=0, font=theme.font(9), cursor="hand2",
                padx=5, pady=4)
            button.grid(row=i // 4, column=i % 4, sticky="ew",
                        padx=(0, 5), pady=(0, 5))
            self._emotion_buttons[key] = button
        self._refresh_emotion_controls()
        # Keep the compact interaction/reminder tools on the first page, below
        # the short-term emotions, instead of a separate navigation page.
        self._build_interactions()
        self._build_reminders()
        self.win.after(200, self._refresh_stats)

    def _set_emotion(self, key: str) -> None:
        if self._emotion_ui_job is not None:
            try:
                self.win.after_cancel(self._emotion_ui_job)
            except Exception:
                pass
            self._emotion_ui_job = None
        self.app.set_emotion(key)
        self._refresh_emotion_controls()
        if self.app.brain.current_emotion():
            from .brain import EMOTION_DURATION
            self._emotion_ui_job = self.win.after(
                int(EMOTION_DURATION * 1000) + 150, self._emotion_ui_expired)

    def _emotion_ui_expired(self) -> None:
        self._emotion_ui_job = None
        self.app.brain.current_emotion()
        self._refresh_emotion_controls()
        self._refresh_stats()

    def refresh_emotion_controls(self) -> None:
        self._refresh_emotion_controls()

    def _refresh_emotion_controls(self) -> None:
        if not hasattr(self, "_emotion_buttons"):
            return
        active = self.app.brain.current_emotion()
        for key, button in self._emotion_buttons.items():
            selected = active and active == getattr(self.app.brain, "emotion_label", "")
            # Compare by the known label rather than relying on stale state.
            from .brain import EMOTION_LABELS
            selected = active == EMOTION_LABELS.get(key)
            try:
                button.configure(
                    bg=theme.ACCENT_DEEP if selected else theme.PANEL_2,
                    fg="#FFFFFF" if selected else theme.TEXT)
            except Exception:
                pass

    def _refresh_stats(self) -> None:
        try:
            for key, canvas in self._stat_canvases.items():
                value = float(self.app.stats[key])
                width = max(1, canvas.winfo_width())
                canvas.coords("bar", 0, 0, width * max(0.0, min(100.0, value)) / 100.0, 10)
                self._stat_values[key].configure(text=f"{value:.0f} / 100")
            self._refresh_emotion_controls()
        except Exception:
            pass

    def _stats_tick(self) -> None:
        if not self.win.winfo_exists():
            return
        self._refresh_stats()
        self._stats_job = self.win.after(1500, self._stats_tick)

    # -------------------------------------------------------------- memory
    def _build_memory(self) -> None:
        self.memory_section_body = self._current_section_body
        p = self._panel()
        SelectableText(p, text="长期记忆", bg=theme.PANEL, fg=theme.TEXT,
                 font=theme.font(10, bold=True), anchor="w").pack(fill="x")
        SelectableText(
            p,
            text="聊天里值得记住的名字、喜好、约定和近况会存在本地；"
                 "下次聊到相关话题时才会拿出来参考，不会每轮都塞进上下文。",
            bg=theme.PANEL, fg=theme.MUTED, font=theme.font(8),
            wraplength=430, justify="left").pack(fill="x", pady=(1, 4))

        self.memory_enabled_var = tk.BooleanVar(value=bool(self.app.cfg.get("memory.enabled", True)))
        self.memory_auto_var = tk.BooleanVar(value=bool(self.app.cfg.get("memory.auto_learn", True)))
        self.memory_recall_var = tk.BooleanVar(value=bool(self.app.cfg.get("memory.recall", True)))
        box = tk.Frame(p, bg=theme.PANEL)
        box.pack(fill="x", pady=(4, 0))
        self._switch_row(box, "启用长期记忆", "关闭后不学习、也不回忆",
                         self.memory_enabled_var,
                         lambda: self._save_memory_switch("memory.enabled", self.memory_enabled_var))
        self._switch_row(box, "自动学习聊天", "只从你说的话里挑重点，每天有上限",
                         self.memory_auto_var,
                         lambda: self._save_memory_switch("memory.auto_learn", self.memory_auto_var))
        self._switch_row(box, "相关时回忆", "只有当前话题命中时才注入提示词",
                         self.memory_recall_var,
                         lambda: self._save_memory_switch("memory.recall", self.memory_recall_var))

        self.memory_half_var = tk.IntVar(value=int(self.app.cfg.get("memory.half_life_days", 30)))
        self.memory_half_value = self._slider_row(
            p, "记忆半衰期", 7, 90, 1, self.memory_half_var,
            lambda _v: self._save_memory_slider("memory.half_life_days", self.memory_half_var), " 天")
        self.memory_daily_var = tk.IntVar(value=int(self.app.cfg.get("memory.daily_limit", 8)))
        self.memory_daily_value = self._slider_row(
            p, "每天最多学习", 1, 20, 1, self.memory_daily_var,
            lambda _v: self._save_memory_slider("memory.daily_limit", self.memory_daily_var), " 条")
        self.memory_max_var = tk.IntVar(value=int(self.app.cfg.get("memory.max_recall", 6)))
        self.memory_max_value = self._slider_row(
            p, "一次最多回忆", 1, 10, 1, self.memory_max_var,
            lambda _v: self._save_memory_slider("memory.max_recall", self.memory_max_var), " 条")

        self.memory_status = SelectableText(
            p, text="", bg=theme.PANEL, fg=theme.MUTED, font=theme.font(8), anchor="w")
        self.memory_status.pack(fill="x", pady=(6, 2))

        add_row = tk.Frame(p, bg=theme.PANEL)
        add_row.pack(fill="x", pady=(4, 0))
        self.memory_manual_var = tk.StringVar()
        entry = self._entry(add_row, self.memory_manual_var, width=32)
        entry.pack(side="left", fill="x", expand=True, ipady=4)
        entry.bind("<Return>", lambda _e: (self._memory_add_manual(), "break")[1])
        self._button(add_row, "记住", self._memory_add_manual).pack(side="left", padx=(6, 0))
        list_head = tk.Frame(p, bg=theme.PANEL)
        list_head.pack(fill="x", pady=(8, 0))
        SelectableText(list_head, text="已记住的内容", bg=theme.PANEL, fg=theme.TEXT,
                 font=theme.font(9, bold=True), anchor="w").pack(side="left")
        self._button(list_head, "清空", self._memory_clear).pack(side="right")
        self.memory_list = tk.Frame(p, bg=theme.PANEL)
        self.memory_list.pack(fill="x", pady=(3, 0))
        self._render_memory_list()

        # ---- proactive ----
        p2 = self._panel()
        SelectableText(p2, text="主动搭话", bg=theme.PANEL, fg=theme.TEXT,
                 font=theme.font(10, bold=True), anchor="w").pack(fill="x")
        SelectableText(
            p2,
            text="到点先掷骰子，不花模型；命中后才让当前模型结合人格、状态和记忆主动开口。"
                 "建议先开着“试运行”观察预览气泡和记录。",
            bg=theme.PANEL, fg=theme.MUTED, font=theme.font(8),
            wraplength=430, justify="left").pack(fill="x", pady=(1, 4))

        self.proactive_enabled_var = tk.BooleanVar(
            value=bool(self.app.cfg.get("proactive.enabled", False)))
        self.proactive_dry_var = tk.BooleanVar(
            value=bool(self.app.cfg.get("proactive.dry_run", True)))
        pbox = tk.Frame(p2, bg=theme.PANEL)
        pbox.pack(fill="x", pady=(4, 0))
        self._switch_row(pbox, "启用主动搭话", "关闭后只有你找它，它不会先开口",
                         self.proactive_enabled_var,
                         lambda: self._save_proactive_switch("proactive.enabled", self.proactive_enabled_var))
        self._switch_row(pbox, "试运行", "只显示本地预览气泡，不真的发送；确认节奏后再关掉",
                         self.proactive_dry_var,
                         lambda: self._save_proactive_switch("proactive.dry_run", self.proactive_dry_var))

        self.proactive_interval_var = tk.IntVar(
            value=int(self.app.cfg.get("proactive.interval_min", 30)))
        self.proactive_interval_value = self._slider_row(
            p2, "判定间隔", 5, 180, 5, self.proactive_interval_var,
            lambda _v: self._save_proactive_slider("proactive.interval_min", self.proactive_interval_var),
            " 分钟")
        self.proactive_cooldown_var = tk.IntVar(
            value=int(self.app.cfg.get("proactive.cooldown_min", 20)))
        self.proactive_cooldown_value = self._slider_row(
            p2, "搭话冷却", 0, 180, 5, self.proactive_cooldown_var,
            lambda _v: self._save_proactive_slider("proactive.cooldown_min", self.proactive_cooldown_var),
            " 分钟")
        self.proactive_chance_var = tk.IntVar(
            value=int(self.app.cfg.get("proactive.base_chance", 35)))
        self.proactive_chance_value = self._slider_row(
            p2, "基础命中率", 5, 95, 5, self.proactive_chance_var,
            lambda _v: self._save_proactive_slider("proactive.base_chance", self.proactive_chance_var),
            "%")
        self.proactive_bonus_var = tk.IntVar(
            value=int(self.app.cfg.get("proactive.miss_bonus", 10)))
        self.proactive_bonus_value = self._slider_row(
            p2, "没中加成", 0, 30, 5, self.proactive_bonus_var,
            lambda _v: self._save_proactive_slider("proactive.miss_bonus", self.proactive_bonus_var),
            " 个百分点")
        self.proactive_maxbonus_var = tk.IntVar(
            value=int(self.app.cfg.get("proactive.max_bonus", 40)))
        self.proactive_maxbonus_value = self._slider_row(
            p2, "加成上限", 0, 80, 5, self.proactive_maxbonus_var,
            lambda _v: self._save_proactive_slider("proactive.max_bonus", self.proactive_maxbonus_var),
            " 个百分点")
        quiet_row = tk.Frame(p2, bg=theme.PANEL)
        quiet_row.pack(fill="x", pady=(8, 0))
        SelectableText(quiet_row, text="安静时段", bg=theme.PANEL, fg=theme.TEXT,
                 font=theme.font(9), anchor="w").pack(side="left")
        self.proactive_quiet_start_var = tk.IntVar(
            value=int(self.app.cfg.get("proactive.quiet_start", 1)))
        self.proactive_quiet_end_var = tk.IntVar(
            value=int(self.app.cfg.get("proactive.quiet_end", 8)))
        start_box = tk.Frame(quiet_row, bg=theme.PANEL)
        start_box.pack(side="right")
        start_picker = DropdownPicker(
            start_box, self.proactive_quiet_start_var,
            [f"{i:02d}" for i in range(24)], width=2,
            command=self._save_proactive_quiet, pad=True)
        start_picker.pack(side="left")
        self.proactive_quiet_start_picker = start_picker
        SelectableText(start_box, text=" 点 至 ", bg=theme.PANEL, fg=theme.MUTED,
                 font=theme.font(8)).pack(side="left")
        end_picker = DropdownPicker(
            start_box, self.proactive_quiet_end_var,
            [f"{i:02d}" for i in range(24)], width=2,
            command=self._save_proactive_quiet, pad=True)
        end_picker.pack(side="left")
        self.proactive_quiet_end_picker = end_picker
        SelectableText(start_box, text=" 点", bg=theme.PANEL, fg=theme.MUTED,
                 font=theme.font(8)).pack(side="left")
        SelectableText(p2, text="起止相同 = 不启用安静时段；跨午夜也支持（例如 23 点至 7 点）。",
                 bg=theme.PANEL, fg=theme.MUTED, font=theme.font(8),
                 anchor="w").pack(fill="x", pady=(1, 0))

        self.proactive_status = SelectableText(
            p2, text="", bg=theme.PANEL, fg=theme.MUTED, font=theme.font(8), anchor="w")
        self.proactive_status.pack(fill="x", pady=(6, 2))
        prow = tk.Frame(p2, bg=theme.PANEL)
        prow.pack(fill="x", pady=(2, 0))
        self._button(prow, "立即试一次", self._proactive_try).pack(side="left")
        self._button(prow, "清空记录", self._proactive_clear).pack(side="left", padx=(6, 0))
        SelectableText(p2, text="试运行 / 搭话记录", bg=theme.PANEL, fg=theme.TEXT,
                 font=theme.font(9, bold=True), anchor="w").pack(fill="x", pady=(8, 0))
        self.proactive_records_frame = tk.Frame(p2, bg=theme.PANEL)
        self.proactive_records_frame.pack(fill="x", pady=(3, 0))
        self._refresh_memory_status()
        self._refresh_proactive_status()
        self._render_proactive_records()

    def _save_memory_switch(self, key: str, var: tk.BooleanVar) -> None:
        self.app.cfg.set(key, bool(var.get()))
        self.app.cfg.save()
        self._refresh_memory_status()

    def _save_memory_slider(self, key: str, var: tk.IntVar) -> None:
        try:
            self.app.cfg.set(key, int(var.get()))
        except (TypeError, ValueError):
            return
        self._queue_config_save()
        self._schedule_memory_status()

    def _save_proactive_switch(self, key: str, var: tk.BooleanVar) -> None:
        self.app.cfg.set(key, bool(var.get()))
        self.app.cfg.save()
        self._refresh_proactive_status()

    def _save_proactive_slider(self, key: str, var: tk.IntVar) -> None:
        try:
            self.app.cfg.set(key, int(var.get()))
        except (TypeError, ValueError):
            return
        self._queue_config_save()
        self._schedule_memory_status()

    def _save_proactive_quiet(self) -> None:
        try:
            self.app.cfg.set("proactive.quiet_start", int(self.proactive_quiet_start_var.get()))
            self.app.cfg.set("proactive.quiet_end", int(self.proactive_quiet_end_var.get()))
        except (TypeError, ValueError):
            return
        self._queue_config_save()
        self._schedule_memory_status()

    def _queue_config_save(self) -> None:
        try:
            if self._config_save_job:
                self.win.after_cancel(self._config_save_job)
            self._config_save_job = self.win.after(240, self._flush_config_save)
        except Exception:
            self._flush_config_save()

    def _flush_config_save(self) -> None:
        self._config_save_job = None
        try:
            self.app.cfg.save()
        except Exception:
            pass

    def _schedule_memory_status(self) -> None:
        try:
            if self._memory_status_job:
                self.win.after_cancel(self._memory_status_job)
            self._memory_status_job = self.win.after(120, self._refresh_memory_status)
        except Exception:
            self._refresh_memory_status()

    def _refresh_memory_status(self) -> None:
        try:
            self.memory_status.configure(text=self.app.memory.status_text())
            self.memory_status.configure(fg=theme.ACCENT if self.app.memory.enabled else theme.MUTED)
        except Exception:
            pass

    def _render_memory_list(self) -> None:
        if not hasattr(self, "memory_list"):
            return
        for child in self.memory_list.winfo_children():
            child.destroy()
        memories = self.app.memory.recent(12)
        if not memories:
            SelectableText(self.memory_list, text="还没有记住的内容；聊聊你的名字、喜好或近况试试。",
                     bg=theme.PANEL, fg=theme.MUTED, font=theme.font(8),
                     anchor="w").pack(fill="x", pady=(3, 2))
            return
        for mem in memories:
            row = tk.Frame(self.memory_list, bg=theme.PANEL)
            row.pack(fill="x", pady=(3, 2))
            top = tk.Frame(row, bg=theme.PANEL)
            top.pack(fill="x")
            try:
                created = float(mem.get("created_at", 0) or 0)
                stamp = time.strftime("%Y-%m-%d", time.localtime(created))
            except Exception:
                stamp = ""
            SelectableText(top, text=f"{stamp} · 重要度 {mem.get('importance', 2)}",
                     bg=theme.PANEL, fg=theme.ACCENT, font=theme.font(8),
                     anchor="w").pack(side="left")
            if mem.get("fact_key"):
                SelectableText(top, text=" · " + str(mem.get("fact_key")),
                         bg=theme.PANEL, fg=theme.MUTED, font=theme.font(8),
                         anchor="w").pack(side="left")
            tk.Button(top, text="删除",
                      command=lambda mid=mem.get("id"): self._memory_delete(mid),
                      bg=theme.PANEL, fg=theme.MUTED, activebackground=theme.PANEL_2,
                      activeforeground=theme.DANGER, relief="flat", bd=0,
                      font=theme.font(8), cursor="hand2").pack(side="right")
            SelectableText(row, text=str(mem.get("text", "")), bg=theme.PANEL,
                     fg=theme.TEXT, font=theme.font(8), anchor="w",
                     wraplength=430, justify="left").pack(fill="x")
            tk.Frame(self.memory_list, bg=theme.BORDER, height=1).pack(fill="x", pady=(2, 1))

    def _memory_add_manual(self) -> None:
        text = self.memory_manual_var.get().strip()
        if not text:
            return
        self.app.memory.manual_add(text)
        self.memory_manual_var.set("")
        self._refresh_memory_status()
        self._render_memory_list()
        self._refresh_scroll()

    def _memory_delete(self, memory_id) -> None:
        self.app.memory.delete(str(memory_id or ""))
        self._refresh_memory_status()
        self._render_memory_list()
        self._refresh_scroll()

    def _memory_clear(self) -> None:
        if not messagebox.askyesno("清空记忆", "确定清空所有长期记忆吗？此操作不可撤销。",
                                   parent=self.win):
            return
        self.app.memory.clear()
        self._refresh_memory_status()
        self._render_memory_list()
        self._refresh_scroll()

    def _refresh_proactive_status(self) -> None:
        try:
            self.proactive_status.configure(text=self.app.proactive.status_text())
        except Exception:
            pass

    def _render_proactive_records(self) -> None:
        if not hasattr(self, "proactive_records_frame"):
            return
        for child in self.proactive_records_frame.winfo_children():
            child.destroy()
        records = self.app.proactive.records(10)
        if not records:
            SelectableText(self.proactive_records_frame, text="还没有记录。",
                     bg=theme.PANEL, fg=theme.MUTED, font=theme.font(8),
                     anchor="w").pack(fill="x", pady=(2, 0))
            return
        for rec in records:
            try:
                stamp = time.strftime("%m-%d %H:%M", time.localtime(float(rec.get("at", 0))))
            except Exception:
                stamp = ""
            text = f"{stamp}  {rec.get('result', '')}  ·  命中率 {rec.get('chance', 0)}%"
            color = theme.ACCENT if "命中" in str(rec.get("result", "")) else theme.MUTED
            SelectableText(self.proactive_records_frame, text=text, bg=theme.PANEL,
                     fg=color, font=theme.font(8), anchor="w").pack(fill="x", pady=(1, 0))

    def _proactive_try(self) -> None:
        self.app.proactive.try_now()
        self._refresh_proactive_status()
        self._render_proactive_records()

    def _proactive_clear(self) -> None:
        self.app.proactive.reset_records()
        self._refresh_proactive_status()
        self._render_proactive_records()

    def _refresh_scroll(self) -> None:
        self._settle_scroll()

    def _schedule_scroll_settle(self) -> None:
        try:
            if self._settle_job:
                return
            self._settle_job = self.win.after(20, self._run_scroll_settle)
        except Exception:
            self._settle_scroll()

    def _run_scroll_settle(self) -> None:
        self._settle_job = None
        self._settle_scroll()

    def _settle_scroll(self) -> None:
        """Keep the embedded frame aligned after content height changes.

        Without the extra idle pass, expanding a section can leave the inner
        frame visually offset for one paint, which looks like a large blank
        strip above the first section.
        """
        try:
            self.inner.update_idletasks()
            bbox = self.canvas.bbox("all")
            if not bbox:
                return
            canvas_h = max(1, int(self.canvas.winfo_height()))
            content_h = max(1, int(bbox[3] - bbox[1]))
            # When the content is shorter than the viewport, make the
            # scrollregion exactly one viewport tall so wheel events cannot
            # push the embedded frame down and expose a blank strip.
            region_h = max(content_h, canvas_h)
            self.canvas.configure(
                scrollregion=(bbox[0], bbox[1], bbox[2], bbox[1] + region_h))
            first, last = self.canvas.yview()
            if content_h <= canvas_h or first < 0.0:
                self.canvas.yview_moveto(0.0)
            elif last > 1.0:
                self.canvas.yview_moveto(1.0)
            self.canvas.update_idletasks()
        except Exception:
            pass

    # -------------------------------------------------------------- interactions
    def _build_interactions(self) -> None:
        p = self._panel()
        SelectableText(p, text="互动", bg=theme.PANEL, fg=theme.TEXT,
                 font=theme.font(10, bold=True), anchor="w").pack(fill="x")
        row = tk.Frame(p, bg=theme.PANEL)
        row.pack(fill="x", pady=(8, 0))
        games = (("猜拳", "rps"), ("掷骰子", "dice"),
                 ("井字棋", "ttt"), ("扫雷", "mines"),
                 ("数独", "sudoku"), ("猜数字", "number"))
        for i, (label, kind) in enumerate(games):
            tk.Button(row, text=label,
                      command=lambda k=kind: self.app.play_mini_game(k),
                      bg=theme.ACCENT_DEEP, fg="#FFFFFF",
                      activebackground=theme.ACCENT, activeforeground="#FFFFFF",
                      relief="flat", bd=0, font=theme.font(9), cursor="hand2",
                      padx=10, pady=5).pack(side="left", fill="x", expand=True,
                                           padx=(0, 8 if i < len(games) - 1 else 0))
        SelectableText(p, text="可以和宠物互动游玩", bg=theme.PANEL, fg=theme.MUTED,
                 font=theme.font(8), anchor="w").pack(fill="x", pady=(6, 0))

    # -------------------------------------------------------------- reminders
    def _build_reminders(self) -> None:
        p = self._panel()
        SelectableText(p, text="提醒", bg=theme.PANEL, fg=theme.TEXT,
                 font=theme.font(10, bold=True), anchor="w").pack(fill="x")
        SelectableText(p, text="到时间后宠物会提醒添加的内容。", bg=theme.PANEL,
                 fg=theme.MUTED, font=theme.font(8), anchor="w").pack(fill="x", pady=(1, 0))
        add_row = tk.Frame(p, bg=theme.PANEL)
        add_row.pack(fill="x", pady=(8, 0))
        tk.Button(add_row, text="添加", command=self._add_reminder,
                  bg=theme.ACCENT_DEEP, fg="#FFFFFF",
                  activebackground=theme.ACCENT, activeforeground="#FFFFFF",
                  relief="flat", bd=0, font=theme.font(9), cursor="hand2",
                  padx=22, pady=4).pack(side="left")
        self.reminders_frame = tk.Frame(p, bg=theme.PANEL)
        self.reminders_frame.pack(fill="x", pady=(8, 0))
        self._render_reminders()

    @staticmethod
    def _reminder_mode_text(r: dict) -> str:
        if str(r.get("mode") or "interval") == "fixed":
            return "每天 " + str(r.get("time", "09:00"))
        return "每 " + str(max(1, int(r.get("minutes", 45)))) + " 分钟"

    def _render_reminders(self) -> None:
        for child in self.reminders_frame.winfo_children():
            child.destroy()
        reminders = self.app.cfg.data.get("reminders", [])
        if not reminders:
            SelectableText(self.reminders_frame, text="暂未添加提醒内容...",
                     bg=theme.PANEL, fg=theme.MUTED, font=theme.font(8),
                     anchor="w").pack(fill="x", pady=(4, 2))
            return
        for r in reminders:
            row = tk.Frame(self.reminders_frame, bg=theme.PANEL)
            row.pack(fill="x", pady=(3, 2))
            var = tk.BooleanVar(value=bool(r.get("enabled", True)))
            ToggleSwitch(row, var,
                         lambda rid=r["id"], v=var: self._reminder_toggle(rid, v)
                         ).pack(side="right", padx=(8, 0))
            tk.Button(row, text="删除",
                      command=lambda rid=r["id"]: self._reminder_delete(rid),
                      bg=theme.PANEL, fg=theme.MUTED, activebackground=theme.PANEL_2,
                      activeforeground=theme.DANGER, relief="flat", bd=0,
                      font=theme.font(8), cursor="hand2").pack(side="right", padx=(6, 0))
            text_box = tk.Frame(row, bg=theme.PANEL)
            text_box.pack(side="left", fill="x", expand=True)
            top = tk.Frame(text_box, bg=theme.PANEL)
            top.pack(fill="x")
            SelectableText(top, text=str(r.get("label", "提醒")), bg=theme.PANEL,
                     fg=theme.TEXT, font=theme.font(9, bold=True),
                     anchor="w").pack(side="left")
            SelectableText(top, text=self._reminder_mode_text(r), bg=theme.PANEL,
                     fg=theme.ACCENT, font=theme.font(8),
                     anchor="w").pack(side="left", padx=(10, 0))
            SelectableText(text_box, text=str(r.get("message", "休息一下吧～")),
                     bg=theme.PANEL, fg=theme.MUTED, font=theme.font(8),
                     anchor="w", justify="left").pack(fill="x")
            tk.Frame(self.reminders_frame, bg=theme.BORDER, height=1).pack(fill="x", pady=(2, 1))

    def _reminder_toggle(self, rid: str, var: tk.BooleanVar) -> None:
        self.app.cfg.set_reminder(rid, enabled=bool(var.get()))
        self.app.cfg.save()

    def _reminder_delete(self, rid: str) -> None:
        self.app.cfg.remove_reminder(rid)
        self.app.cfg.save()
        self._render_reminders()

    def _add_reminder(self) -> None:
        dlg = tk.Toplevel(self.win)
        dlg.title("添加提醒")
        dlg.configure(bg=theme.BG)
        dlg.geometry("430x520")
        dlg.resizable(False, False)
        dlg.transient(self.win)
        dlg.grab_set()
        try:
            pass  # light theme: keep the native light title bar
        except Exception:
            pass
        page = tk.Frame(dlg, bg=theme.BG, padx=20, pady=16)
        page.pack(fill="both", expand=True)
        self._dialog_label(page, "提醒名称")
        name = tk.Entry(page, bg=theme.BG_SOFT, fg=theme.TEXT,
                        insertbackground=theme.ACCENT, relief="solid", bd=0,
                        highlightthickness=1, highlightbackground=theme.BORDER,
                        highlightcolor=theme.ACCENT, font=theme.font(9))
        name.pack(fill="x", ipady=5, pady=(3, 10))
        name.insert(0, "喝水提醒")
        self._dialog_label(page, "提醒模式")
        mode_var = tk.StringVar(value="interval")
        modes = tk.Frame(page, bg=theme.BG)
        modes.pack(fill="x", pady=(3, 8))
        mode_switch = SegmentedControl(
            modes, mode_var, [("循环", "interval"), ("定时", "fixed")])
        mode_switch.pack(side="left")

        interval_frame = tk.Frame(page, bg=theme.BG)
        interval_frame.pack(fill="x")
        self._dialog_label(interval_frame, "间隔时间")
        interval_options = (
            (5, "每 5 分钟"), (10, "每 10 分钟"), (15, "每 15 分钟"),
            (30, "每 30 分钟"), (60, "每 60 分钟"), (120, "每 2 小时"),
            (240, "每 4 小时"), (480, "每 8 小时"), (1440, "每 24 小时"))
        minutes_by_label = {label: minutes for minutes, label in interval_options}
        interval_var = tk.StringVar(value="每 60 分钟")
        interval_picker = DropdownPicker(
            interval_frame, interval_var,
            [label for _, label in interval_options], width=14,
            command=lambda: interval_frame.__setattr__(
                "selected_minutes",
                minutes_by_label.get(interval_var.get(), 60)))
        interval_picker.pack(fill="x", pady=(3, 10))
        interval_frame.selected_minutes = 60
        fixed_frame = tk.Frame(page, bg=theme.BG)
        self._dialog_label(fixed_frame, "提醒时间")
        time_row = tk.Frame(fixed_frame, bg=theme.BG)
        time_row.pack(fill="x", pady=(3, 10))
        hour_var = tk.StringVar(value=time.strftime("%H"))
        minute_var = tk.StringVar(value=f"{(int(time.strftime('%M')) // 5) * 5:02d}")

        # Same whole-row picker as the quiet-hours controls.  The hour list
        # shows 12 rows at a time (half of the old 24-row menu) and scrolls.
        hour_picker = DropdownPicker(
            time_row, hour_var, [f"{i:02d}" for i in range(24)],
            width=3, visible_rows=12)
        hour_picker.pack(side="left")
        SelectableText(time_row, text=" : ", bg=theme.BG, fg=theme.TEXT,
                 font=theme.font(10)).pack(side="left", padx=3)
        minute_picker = DropdownPicker(
            time_row, minute_var, [f"{i:02d}" for i in range(0, 60, 5)],
            width=3, visible_rows=12)
        minute_picker.pack(side="left")
        content_label = SelectableText(page, text="提醒内容", bg=theme.BG,
                                 fg=theme.TEXT, font=theme.font(9, bold=True),
                                 anchor="w")
        content_label.pack(fill="x")
        content = tk.Text(page, height=5, bg=theme.BG_SOFT, fg=theme.TEXT,
                          insertbackground=theme.ACCENT, relief="flat", bd=0,
                          highlightthickness=1, highlightbackground=theme.BORDER,
                          highlightcolor=theme.ACCENT,
                          font=theme.font(9), padx=8, pady=7, wrap="word")
        content.pack(fill="x", pady=(3, 10))
        content.insert("1.0", "该喝水啦，咕噜咕噜～")

        def update_mode() -> None:
            if mode_var.get() == "fixed":
                interval_frame.pack_forget()
                fixed_frame.pack(fill="x", before=content_label)
            else:
                fixed_frame.pack_forget()
                interval_frame.pack(fill="x", before=content_label)

        mode_switch.command = update_mode
        fixed_frame.pack_forget()
        interval_frame.pack_forget()
        interval_frame.pack(fill="x", before=content_label)

        def save() -> None:
            label = name.get().strip() or "提醒"
            message = content.get("1.0", "end-1c").strip() or "休息一下吧～"
            mode = mode_var.get()
            try:
                if mode == "fixed":
                    hour = max(0, min(23, int(hour_var.get())))
                    minute = max(0, min(59, int(minute_var.get())))
                    self.app.cfg.add_reminder(
                        label, 60, message, mode="fixed",
                        time_text=f"{hour:02d}:{minute:02d}")
                else:
                    minutes = int(getattr(interval_frame, "selected_minutes", 60))
                    self.app.cfg.add_reminder(label, minutes, message, mode="interval")
            except ValueError:
                return
            self.app.cfg.save()
            dlg.destroy()
            self._render_reminders()
            self.inner.update_idletasks()
            try:
                bbox = self.canvas.bbox("all")
                if bbox:
                    self.canvas.configure(scrollregion=bbox)
            except Exception:
                pass

        tk.Button(page, text="保存", command=save, bg=theme.ACCENT_DEEP,
                  fg="#FFFFFF", activebackground=theme.ACCENT,
                  activeforeground="#FFFFFF", relief="flat", bd=0,
                  font=theme.font(9), cursor="hand2", padx=28, pady=5).pack(
                      side="left", pady=(4, 0))
        tk.Button(page, text="取消", command=dlg.destroy, bg=theme.PANEL_2,
                  fg=theme.TEXT, activebackground=theme.BG_SOFT,
                  activeforeground=theme.ACCENT, relief="flat", bd=0,
                  font=theme.font(9), cursor="hand2", padx=20, pady=5).pack(
                      side="left", padx=8, pady=(4, 0))
        self._place_dialog(dlg)

    @staticmethod
    def _dialog_label(parent, text: str) -> None:
        SelectableText(parent, text=text, bg=theme.BG, fg=theme.TEXT,
                 font=theme.font(9, bold=True), anchor="w").pack(fill="x")

    # -------------------------------------------------------------- copy text
    def _install_copy_support(self) -> None:
        self.win.bind("<Button-3>", self._show_copy_menu, add="+")

    def _selected_text(self, widget) -> str:
        try:
            if isinstance(widget, tk.Text):
                ranges = widget.tag_ranges("sel")
                if ranges:
                    return widget.get(ranges[0], ranges[1])
            elif isinstance(widget, tk.Entry):
                return widget.selection_get() if widget.selection_present() else ""
            elif isinstance(widget, tk.Menubutton):
                var = widget.cget("textvariable")
                if var:
                    return str(widget.getvar(var) or "")
            elif hasattr(widget, "cget"):
                try:
                    return str(widget.cget("text") or "")
                except Exception:
                    pass
        except Exception:
            pass
        return ""

    def _copy_text(self, text: str) -> None:
        if not text:
            return
        try:
            self.win.clipboard_clear()
            self.win.clipboard_append(text)
            self.win.update_idletasks()
        except Exception:
            pass

    def _collect_setting_text(self, widget=None) -> list[str]:
        if widget is None:
            # Copy support covers every page, not just the one on screen.
            out: list[str] = []
            for page in getattr(self, "_pages", None) or []:
                out.extend(self._collect_setting_text(page["inner"]))
            return out
        out: list[str] = []
        try:
            children = widget.winfo_children()
        except Exception:
            return out
        for child in children:
            try:
                if isinstance(child, tk.Text):
                    body = child.get("1.0", "end-1c").strip()
                    if body:
                        out.append(body)
                elif isinstance(child, tk.Entry):
                    body = child.get().strip()
                    if body:
                        out.append(body)
                elif isinstance(child, tk.Menubutton):
                    try:
                        var = child.cget("textvariable")
                        body = str(child.getvar(var) or "").strip() if var else ""
                    except Exception:
                        body = ""
                    if body:
                        out.append(body)
                elif isinstance(child, (tk.Label, tk.Button, tk.Checkbutton,
                                        tk.Radiobutton)):
                    try:
                        body = str(child.cget("text") or "").strip()
                    except Exception:
                        body = ""
                    if body:
                        out.append(body)
            except Exception:
                pass
            out.extend(self._collect_setting_text(child))
        return out

    def _show_copy_menu(self, event) -> None:
        widget = event.widget
        selected = self._selected_text(widget)
        own = ""
        if not selected and isinstance(widget, (tk.Label, tk.Button, tk.Checkbutton,
                                                 tk.Radiobutton, tk.Entry, tk.Text,
                                                 tk.Menubutton)):
            own = self._selected_text(widget)
        menu = tk.Menu(self.win, tearoff=0, bg=theme.PANEL, fg=theme.TEXT,
                       activebackground=theme.ACCENT_DEEP, activeforeground="#FFFFFF",
                       font=theme.font(9), bd=0, relief="flat")
        if selected:
            menu.add_command(label="复制选中文字", command=lambda: self._copy_text(selected))
        elif own:
            menu.add_command(label="复制这段文案", command=lambda: self._copy_text(own))
        menu.add_command(label="选择全部文案…", command=self._open_copy_viewer)
        menu.add_separator()
        menu.add_command(label="复制全部设置文案",
                         command=lambda: self._copy_text("\n".join(self._collect_setting_text())))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            try:
                menu.grab_release()
            except Exception:
                pass

    def _open_copy_viewer(self) -> None:
        dlg = tk.Toplevel(self.win)
        dlg.title("选择复制文案")
        dlg.configure(bg=theme.BG)
        dlg.geometry("480x620")
        dlg.resizable(False, False)
        dlg.transient(self.win)
        dlg.grab_set()
        try:
            pass  # light theme: keep the native light title bar
        except Exception:
            pass
        page = tk.Frame(dlg, bg=theme.BG, padx=16, pady=14)
        page.pack(fill="both", expand=True)
        SelectableText(page, text="设置文案（可选择、复制）", bg=theme.BG,
                 fg=theme.TEXT, font=theme.font(10, bold=True), anchor="w").pack(fill="x")
        body = tk.Text(page, height=20, bg=theme.BG_SOFT, fg=theme.TEXT,
                       insertbackground=theme.ACCENT, relief="flat", bd=0,
                       highlightthickness=1, highlightbackground=theme.BORDER,
                       highlightcolor=theme.ACCENT,
                       font=theme.font(9), wrap="word", padx=8, pady=8)
        body.pack(fill="both", expand=True, pady=(6, 8))
        body.insert("1.0", "\n".join(self._collect_setting_text()))
        body.bind("<Control-a>", lambda _e: (body.tag_add("sel", "1.0", "end-1c"),
                                             "break")[1])
        buttons = tk.Frame(page, bg=theme.BG)
        buttons.pack(fill="x")
        tk.Button(buttons, text="全选", command=lambda: (body.tag_add("sel", "1.0", "end-1c"),
                                                         body.focus_set()),
                  bg=theme.PANEL_2, fg=theme.TEXT, activebackground=theme.BG_SOFT,
                  activeforeground=theme.ACCENT, relief="flat", bd=0,
                  font=theme.font(9), cursor="hand2", padx=18, pady=4).pack(side="left")
        tk.Button(buttons, text="复制全部", command=lambda: self._copy_text(body.get("1.0", "end-1c")),
                  bg=theme.ACCENT_DEEP, fg="#FFFFFF", activebackground=theme.ACCENT,
                  activeforeground="#FFFFFF", relief="flat", bd=0,
                  font=theme.font(9), cursor="hand2", padx=18, pady=4).pack(side="left", padx=8)
        tk.Button(buttons, text="关闭", command=dlg.destroy, bg=theme.PANEL_2,
                  fg=theme.TEXT, activebackground=theme.BG_SOFT,
                  activeforeground=theme.ACCENT, relief="flat", bd=0,
                  font=theme.font(9), cursor="hand2", padx=18, pady=4).pack(side="right")
        self._place_dialog(dlg)

    # ------------------------------------------------------------------ about
    def _credit_divider(self, parent) -> None:
        tk.Frame(parent, bg=theme.BORDER, height=1).pack(fill="x", pady=(10, 8))

    def _credit_heading(self, parent, text: str, accent: bool = False,
                        size: int = 9) -> None:
        SelectableText(
            parent, text=text, bg=theme.PANEL,
            fg=theme.ACCENT if accent else theme.TEXT,
            font=theme.font(size, bold=True),
            height=1).pack(anchor="w")

    def _credit_body(self, parent, text: str) -> None:
        SelectableText(
            parent, text=text, bg=theme.PANEL, fg=theme.MUTED,
            font=theme.font(8), wraplength=455,
            justify="left").pack(anchor="w", fill="x", pady=(4, 0))

    def _build_credits(self) -> None:
        """Attribution card shown below the About action buttons."""
        p = self._panel()
        SelectableText(
            p, text="署名与许可", bg=theme.PANEL, fg=theme.TEXT,
            font=theme.font(10, bold=True), height=1).pack(anchor="w")

        self._credit_heading(p, "功能模块来源")
        self._credit_body(
            p,
            "记忆、主动搭话与心情模块参考并移植自以下社区项目：\n"
            "记忆模块 · dsh-fish-memory\n"
            "作者：Yuuyuko-uu\n"
            "来源：github.com/Yuuyuko-uu/dsh-fish-memory\n"
            "搭话模块 · dsh-speak-up\n"
            "作者：Yuuyuko-uu\n"
            "来源：github.com/Yuuyuko-uu/dsh-speak-up\n"
            "心情模块 · dsh-feiyu-mood\n"
            "作者：Yuuyuko-uu\n"
            "来源：github.com/Yuuyuko-uu/dsh-feiyu-mood\n"
            "许可：请以对应 GitHub 仓库说明为准。")

        self._credit_divider(p)
        self._credit_heading(p, "表情图署名")
        self._credit_body(
            p,
            "本程序的两套表情素材均来自社区创作者，版权归原作者所有，仅限非商业使用；"
            "如再分发或二次创作，请保留以下署名。")

        self._credit_divider(p)
        self._credit_heading(p, "动态表情 · 322 张 GIF", accent=True)
        self._credit_body(
            p,
            "作者：B站 @可以叫我云大人（雾雪） · kiriyuki.com\n"
            "来源：github.com/Loping151/dsh-nekowhale-stickers\n"
            "许可：Apache-2.0 | CC BY-NC 4.0（非商用，需署名）")

        self._credit_divider(p)
        self._credit_heading(p, "静态表情 · 24 张 JPG", accent=True)
        self._credit_body(
            p,
            "来源：github.com/yyh-001/dsh-meme 内置图库 dafeiyu-001\n"
            "许可：personal（仅个人使用，不可再分发）")

        self._credit_divider(p)
        self._credit_heading(p, "素材位置")
        self._credit_body(
            p,
            "SysAtlas\\表情图\\<情绪>\\ —— 开心 / 难过 / 生气 / 害羞 / 惊讶 / 困倦 / 好奇 / 其他")

    def _build_about(self) -> None:
        p = self._panel()
        title = SelectableText(p, text=f"{APP_TITLE} v{APP_VERSION}",
                               bg=theme.PANEL, fg=theme.TEXT,
                               font=theme.font(10, bold=True), height=1)
        title.pack(anchor="w")
        desc = SelectableText(
            p,
            text="一只住在 PC 上的蓝发鱼娘。\n"
                 "立绘驱动动画 · 原生透明窗口 · 本地 GGUF / 在线 API 双引擎。",
            bg=theme.PANEL, fg=theme.MUTED, font=theme.font(8),
            wraplength=455, justify="left")
        desc.pack(anchor="w", fill="x", pady=(4, 8))
        dev = SelectableText(p, text=f"开发者：{DEVELOPER}", bg=theme.PANEL,
                             fg=theme.ACCENT, font=theme.font(9, bold=True), height=1)
        dev.pack(anchor="w", pady=(0, 8))
        row = tk.Frame(p, bg=theme.PANEL)
        row.pack(fill="x")
        self._button(row, "隐藏宠物", self._hide_to_tray).pack(side="left")
        self._button(row, "回到右下角", self._back_to_corner).pack(side="left", padx=6)
        self._button(row, "创建快捷方式", self._create_shortcut).pack(side="left", padx=(0, 6))

        # The attribution card is independent from the action-button card.
        self._build_credits()

    def _hide_to_tray(self) -> None:
        self.app.hide_to_tray()

    def _back_to_corner(self) -> None:
        self.app.reset_to_initial_position()

    @staticmethod
    def _desktop_dir() -> Path:
        try:
            import winreg
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders")
            try:
                value, _kind = winreg.QueryValueEx(key, "Desktop")
            finally:
                winreg.CloseKey(key)
            return Path(os.path.expandvars(str(value)))
        except Exception:
            return Path.home() / "Desktop"

    def _create_shortcut(self) -> None:
        candidates = []
        try:
            running = Path(sys.executable).resolve()
            # A frozen portable build is the program itself; accept it even if
            # the executable was renamed (e.g. BigFatFish.exe).
            if getattr(sys, "frozen", False) and running.is_file():
                candidates.append(running)
            elif running.name.lower() in (
                    "big fat fish.exe", "bigfatfishbuild.exe", "bigfatfish.exe"):
                candidates.append(running)
        except Exception:
            pass
        try:
            candidates.append(project_root() / "dist" / "Big fat fish" / "Big fat fish.exe")
        except Exception:
            pass
        try:
            candidates.append(Path.cwd() / "dist" / "Big fat fish" / "Big fat fish.exe")
        except Exception:
            pass
        exe = next((p for p in candidates if p and p.is_file()), None)
        if exe is None:
            first = candidates[0] if candidates else Path("dist/Big fat fish/Big fat fish.exe")
            messagebox.showerror(
                "创建失败",
                f"找不到程序文件：\n{first}\n\n请先完成打包，或从 dist\\Big fat fish 启动。",
                parent=self.win)
            return
        exe = exe.resolve()
        desktop = self._desktop_dir()
        if not desktop.is_dir():
            messagebox.showerror("创建失败", f"找不到桌面文件夹：\n{desktop}", parent=self.win)
            return
        shortcut_name = "大肥鱼~鲸鲸"
        shortcut_path = desktop / f"{shortcut_name}.lnk"
        if shortcut_path.exists():
            if not messagebox.askyesno(
                    "快捷方式已存在",
                    f"桌面上已经有“{shortcut_name}”快捷方式。\n要覆盖它吗？",
                    parent=self.win):
                return

        def q(value) -> str:
            return str(value).replace("'", "''")

        errors = []
        # PowerShell is the most reliable path in both source and packaged
        # builds; COM is kept as a fallback for restricted PowerShell setups.
        try:
            import subprocess
            ps = (
                "$ErrorActionPreference='Stop';"
                f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{q(shortcut_path)}');"
                f"$s.TargetPath='{q(exe)}';"
                f"$s.WorkingDirectory='{q(exe.parent)}';"
                f"$s.IconLocation='{q(exe)},0';"
                f"$s.Description='大肥鱼 · 蓝发鱼娘';"
                "$s.Save()"
            )
            subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                creationflags=0x08000000, check=True, timeout=20)
        except Exception as error:
            errors.append("PowerShell: " + str(error))
        if not shortcut_path.is_file():
            try:
                import win32com.client
                shell = win32com.client.Dispatch("WScript.Shell")
                shortcut = shell.CreateShortCut(str(shortcut_path))
                shortcut.TargetPath = str(exe)
                shortcut.WorkingDirectory = str(exe.parent)
                shortcut.IconLocation = f"{exe},0"
                shortcut.Description = "大肥鱼 · 蓝发鱼娘"
                shortcut.Save()
            except Exception as error:
                errors.append("COM: " + str(error))
        if not shortcut_path.is_file():
            messagebox.showerror(
                "创建失败",
                "无法创建快捷方式：\n" + "\n".join(errors or ["未知错误"]),
                parent=self.win)
            return
        messagebox.showinfo(
            "创建成功",
            f"已在桌面创建快捷方式：\n{shortcut_path}\n\n目标：{exe}",
            parent=self.win)

    # --------------------------------------------------------------- actions
    def _engine_changed(self) -> None:
        self._update_engine_panels()
        self.app.set_engine(self.engine_var.get())

    def _toggle_network(self) -> None:
        self.app.set_network_enabled(bool(self.net_var.get()))

    def _save_online(self) -> None:
        self.app.cfg.set("chat.online.base_url", self.base_var.get().strip())
        self.app.cfg.set("chat.online.model", self.model_var.get().strip())
        self.app.cfg.set("chat.online.api_key", self.key_var.get().strip())
        self.app.cfg.save()
        self.online_status.configure(text="已保存", fg=theme.ACCENT)
        self.app.refresh_backend_status()

    def _test_online(self) -> None:
        self._save_online()
        self.online_status.configure(text="正在测试…", fg=theme.MUTED)

        def ok(text: str) -> None:
            self.online_status.configure(text="连接成功", fg=theme.ACCENT)

        def bad(err: str) -> None:
            self.online_status.configure(text="失败：" + err[:60], fg=theme.DANGER)

        self.app.test_online(ok, bad)

    def _model_dialog_dir(self, kind: str) -> str:
        """Last chosen folder for this model type, else the root models dir."""
        current = (self.app.cfg.get(
            "chat.local.gguf_path" if kind == "gguf"
            else "chat.local.mmproj_path", "") or "").strip()
        if current:
            try:
                parent = Path(current).expanduser().parent
                if parent.is_dir():
                    return str(parent)
            except Exception:
                pass
        key = "chat.local.gguf_dir" if kind == "gguf" else "chat.local.mmproj_dir"
        saved = str(self.app.cfg.get(key, "") or "")
        if saved and Path(saved).is_dir():
            return saved
        try:
            models = project_root() / "models"
            if models.is_dir():
                return str(models)
            return str(project_root())
        except Exception:
            return ""

    def _remember_model_dir(self, path: str, kind: str) -> None:
        p = Path(path).expanduser()
        if not p.parent.is_dir():
            return
        key = "chat.local.gguf_dir" if kind == "gguf" else "chat.local.mmproj_dir"
        d = str(p.parent)
        if self.app.cfg.get(key, "") != d:
            self.app.cfg.set(key, d)
            self.app.cfg.save()

    def _clear_model(self) -> None:
        self.path_var.set("")
        self.app.cfg.set("chat.local.gguf_path", "")
        self.app.cfg.save()

    def _clear_mmproj(self) -> None:
        self.mmproj_var.set("")
        self.app.cfg.set("chat.local.mmproj_path", "")
        self.app.cfg.save()

    def _browse_model(self) -> None:
        opts = {
            "parent": self.win,
            "title": "选择文案模型",
            "filetypes": [("GGUF 文案模型", "*.gguf"), ("所有文件", "*.*")],
        }
        start = self._model_dialog_dir("gguf")
        if start:
            opts["initialdir"] = start
        current = (self.app.cfg.get("chat.local.gguf_path", "") or "").strip()
        if current and Path(current).expanduser().is_file():
            opts["initialfile"] = Path(current).name
        path = filedialog.askopenfilename(**opts)
        if path:
            self.path_var.set(path)
            self._remember_model_dir(path, "gguf")
            if not (self.mmproj_var.get() or "").strip():
                parent = Path(path).parent
                candidates = sorted(parent.glob("*mmproj*.gguf"),
                                    key=lambda item: item.name.lower())
                if candidates:
                    self.mmproj_var.set(str(candidates[0]))
                    self.app.cfg.set("chat.local.mmproj_path", str(candidates[0]))
                    self.app.cfg.save()
                    self._remember_model_dir(str(candidates[0]), "mmproj")

    def _browse_mmproj(self) -> None:
        opts = {
            "parent": self.win,
            "title": "选择视觉模型 mmproj",
            "filetypes": [("GGUF 视觉模型", "*.gguf"), ("所有文件", "*.*")],
        }
        start = self._model_dialog_dir("mmproj")
        if start:
            opts["initialdir"] = start
        current = (self.mmproj_var.get() or "").strip()
        if current and Path(current).expanduser().is_file():
            opts["initialfile"] = Path(current).name
        path = filedialog.askopenfilename(**opts)
        if path:
            self.mmproj_var.set(path)
            self.app.cfg.set("chat.local.mmproj_path", path)
            self.app.cfg.save()
            self._remember_model_dir(path, "mmproj")

    def _load_model(self) -> None:
        path = self.path_var.get().strip()
        if not path:
            messagebox.showinfo("选择模型", "请先选择一个 .gguf 模型文件。", parent=self.win)
            return
        if Path(path).expanduser().is_file():
            self._remember_model_dir(path, "gguf")
        mmproj = (self.mmproj_var.get() or "").strip()
        self.app.cfg.set("chat.local.mmproj_path", mmproj)
        self.app.cfg.save()
        # Save the already-normalized slider values directly.  The old path
        # called hardware_limits()/preview_allocation() here, which could run
        # WMI and a Vulkan probe on the Tk thread before loading even started.
        try:
            cpu, mem, gpu = self._read_compute()
            self.app.set_local_compute_fast(cpu, mem, gpu)
        except Exception:
            self.app._log("local compute save failed:\n" + traceback.format_exc())
        self._refresh_alloc()
        self.local_status.configure(text="准备加载…", fg=theme.MUTED)
        self.app.load_local_model(path)

    def _normalize_compute_var(self, var, lo: int, hi: int, step: int) -> int:
        try:
            value = int(var.get())
        except (TypeError, ValueError):
            value = lo
        value = hardware.clamp_step(value, lo, hi, step)
        var.set(value)
        return value

    def _read_compute(self) -> tuple[int, int, int]:
        lim = self.limits
        cpu = self._normalize_compute_var(self.cpu_var, 1, lim["cpu_max"], 1)
        mem = self._normalize_compute_var(self.mem_var, 1024, lim["ram_max"], 512)
        gpu = 0
        if self.gpu_available and self.gpu_on_var.get():
            gpu = self._normalize_compute_var(self.gpu_var, 1024, lim["gpu_max"], 512)
        return cpu, mem, gpu

    def _toggle_gpu(self) -> None:
        if not self.gpu_available:
            self.gpu_on_var.set(False)
            self._update_gpu_state()
            return
        if self.gpu_on_var.get():
            value = self._gpu_last if self._gpu_last >= 1024 else min(4096, self.limits["gpu_max"])
            self.gpu_var.set(str(value))
        else:
            try:
                current = int(self.gpu_var.get())
                if current >= 1024:
                    self._gpu_last = current
            except (TypeError, ValueError):
                pass
            self.gpu_var.set(str(self._gpu_last if self._gpu_last >= 1024 else min(4096, self.limits["gpu_max"])))
        self._update_gpu_state()
        self._refresh_alloc()

    def _update_gpu_state(self) -> None:
        if not self.gpu_available:
            self.gpu_on_var.set(False)
        on = bool(self.gpu_available and self.gpu_on_var.get())
        if hasattr(self, "gpu_switch"):
            self.gpu_switch.set_enabled(self.gpu_available)
        if hasattr(self, "gpu_slider"):
            self.gpu_slider.set_enabled(on)

    def set_compute_values(self, cpu: int, mem: int, gpu: int) -> None:
        self.cpu_var.set(int(cpu))
        self.mem_var.set(int(mem))
        if gpu >= 1024:
            self._gpu_last = gpu
            self.gpu_var.set(int(gpu))
        elif self.gpu_available:
            if self._gpu_last < 1024:
                self._gpu_last = min(4096, self.limits["gpu_max"])
            self.gpu_var.set(int(self._gpu_last))
        else:
            self.gpu_var.set(0)
        self.gpu_on_var.set(bool(self.gpu_available and gpu >= 1024))
        self._update_gpu_state()
        self._refresh_alloc()

    def _apply_compute(self, reload: bool = True) -> None:
        try:
            cpu, mem, gpu = self._read_compute()
        except ValueError:
            messagebox.showerror("参数错误", "CPU 核数、内存、显存需要是整数。", parent=self.win)
            return
        self.app.set_local_compute(cpu, mem, gpu, reload=reload)

    def _schedule_refresh_alloc(self) -> None:
        if self._alloc_job is not None:
            try:
                self.win.after_cancel(self._alloc_job)
            except Exception:
                pass
        self._alloc_job = self.win.after(140, self._refresh_alloc_after_drag)

    def _refresh_alloc_after_drag(self) -> None:
        self._alloc_job = None
        self._refresh_alloc()

    def _refresh_alloc(self) -> None:
        if not hasattr(self, "alloc_label"):
            return
        try:
            cpu, mem, gpu = self._read_compute()
        except Exception:
            cpu, mem, gpu = 0, 0, 0
        gpu_on = bool(getattr(self, "gpu_on_var", None)
                      and self.gpu_on_var.get() and gpu >= 1024)
        loaded = self.app.llm.local_ready
        alloc = self.app.llm.allocation if loaded else None
        if alloc:
            try:
                cpu = int(alloc.get("threads", cpu))
                mem = int(alloc.get("memory_mb", mem))
                gpu = int(alloc.get("gpu_mb", gpu))
                gpu_on = bool(gpu >= 1024 and alloc.get("backend") == "vulkan")
            except Exception:
                pass
        prefix = "已加载资源信息" if loaded else "已分配资源信息"
        text = (f"{prefix}：CPU {cpu} 核心，Memory {mem} MB，"
                f"GPU {gpu if gpu_on else 0} MB"
                f"（Vulkan 加速{'已开启' if gpu_on else '未开启'}）")
        self.alloc_label.configure(text=text)

    def _unload_model(self) -> None:
        self.app.unload_local_model()
        self.local_status.configure(text=self.app.llm.status_text(), fg=theme.MUTED)
        self._refresh_alloc()

    def _prepare_runtime(self) -> None:
        self.local_status.configure(text="检查运行时…", fg=theme.MUTED)
        self.app.prepare_runtime()

    def _download_model(self) -> None:
        self.local_status.configure(text="准备下载推荐模型…", fg=theme.MUTED)
        self.app.download_recommended_model()

    def _scale_changed(self, value) -> None:
        pct = max(SCALE_MIN_PCT, min(SCALE_MAX_PCT, int(float(value))))
        self.scale_value.configure(text=f"{pct}%")
        # 0.70x physical size is the 100% reference. 50%..150% maps to
        # 0.35x..1.05x, preserving the new reduced/expanded range.
        self.app.set_scale(SCALE_BASE * pct / 100.0)

    def _bubble_scale_changed(self, value) -> None:
        self.bubble_scale_value.configure(text=f"{int(float(value))}%")
        self.app.set_bubble_scale(float(value) / 100.0)

    def _bubble_seconds_changed(self, value) -> None:
        self.bubble_seconds_value.configure(text=f"{int(float(value))} 秒")
        self.app.set_bubble_seconds(float(value))

    def _speak_interval_changed(self, label: str) -> None:
        for index, item in enumerate(SPEAK_INTERVALS):
            if item[0] == label:
                self.app.set_speak_interval(index)
                break

    def _toggle_action_range(self, var: tk.BooleanVar) -> None:
        var.set(not bool(var.get()))
        self._action_range_changed()

    def _action_range_changed(self) -> None:
        selected = [name for name, var in self.action_range_vars.items() if var.get()]
        self.app.set_action_ranges(selected)
        self._refresh_action_range_cards()

    def _refresh_action_range_cards(self) -> None:
        for _name, card, label, check, var in getattr(self, "action_range_cards", []):
            selected = bool(var.get())
            bg = theme.ACCENT_DEEP if selected else theme.PANEL
            card.configure(bg=bg,
                           highlightbackground=theme.ACCENT if selected
                           else theme.BORDER)
            label.configure(bg=bg, fg="#FFFFFF" if selected else theme.TEXT)
            check.set_bg(bg)

    def _action_interval_changed(self, value) -> None:
        self.action_interval_value.configure(text=f"{int(float(value))} 秒")
        self.app.set_action_interval(float(value))

    def _toggle_capture(self) -> None:
        if not self.app.set_hide_from_capture(bool(self.capture_var.get())):
            messagebox.showwarning(
                "截图隐藏",
                "当前 Windows 版本或窗口状态不支持捕获排除，设置已保存，重启后重试。",
                parent=self.win,
            )

    def _toggle_dnd(self) -> None:
        self.app.set_do_not_disturb(bool(self.dnd_var.get()))

    def _toggle_topmost(self) -> None:
        self.app.set_topmost(bool(self.topmost_var.get()))

    def _toggle_sound(self) -> None:
        self.app.set_sound(bool(self.sound_var.get()))

    def _toggle_voice(self) -> None:
        self.app.set_voice_enabled(bool(self.voice_var.get()))
        self._sync_voice_visibility()

    def _voice_volume_changed(self, value) -> None:
        volume = max(0, min(100, int(float(value))))
        self.voice_volume_value.configure(text=f"{volume}%")
        self.app.set_voice_volume(volume)

    def _voice_rate_changed(self, value) -> None:
        rate = max(-10, min(10, int(float(value))))
        self.voice_rate_value.configure(text=f"{rate:+d}")
        self.app.set_voice_rate(rate)

    def _toggle_autostart(self) -> None:
        if not self.app.set_autostart(bool(self.autostart_var.get())):
            self.autostart_var.set(not self.autostart_var.get())
            messagebox.showerror("设置失败", "写入开机自启项失败。", parent=self.win)

    # ------------------------------------------------------------------ misc
    def on_local_progress(self, text: str) -> None:
        if self.win.winfo_exists():
            self.local_status.configure(text=text, fg=theme.MUTED)

    def on_local_ready(self, text: str) -> None:
        if self.win.winfo_exists():
            try:
                self.local_status.configure(text=text, fg=theme.ACCENT)
                self._refresh_alloc()
            except Exception:
                pass

    def on_local_error(self, text: str) -> None:
        if self.win.winfo_exists():
            self.local_status.configure(text="失败：" + text[:80], fg=theme.DANGER)
            self._refresh_alloc()
            messagebox.showerror("加载失败", text, parent=self.win)

    def refresh_memory_panel(self) -> None:
        if not hasattr(self, "memory_status"):
            return
        try:
            if not self.win.winfo_viewable():
                return
        except Exception:
            return
        body = getattr(self, "memory_section_body", None)
        if body is not None:
            try:
                if not body.winfo_manager():
                    self._refresh_memory_status()
                    return
            except Exception:
                pass
        self._refresh_memory_status()
        self._render_memory_list()
        self._refresh_proactive_status()
        self._render_proactive_records()
        self._refresh_scroll()

    def refresh(self) -> None:
        if not self.win.winfo_exists():
            return
        mode = str(self.app.cfg.get("chat.engine", "auto"))
        self.engine_var.set(mode)
        self.offline_mode_var.set(mode == "offline")
        self.local_mode_var.set(mode in ("local", "auto"))
        self.online_mode_var.set(mode in ("online", "auto"))
        self.net_var.set(bool(self.app.cfg.get("chat.network_enabled", True)))
        self._update_engine_panels()
        current_scale = max(0.35, min(1.05, float(self.app.cfg.get("appearance.scale", SCALE_BASE))))
        pct = max(SCALE_MIN_PCT, min(SCALE_MAX_PCT,
                                    int(round(current_scale / SCALE_BASE * 100 / 5.0)) * 5))
        self.scale_var.set(pct)
        self.scale_value.configure(text=f"{pct}%")
        self.topmost_var.set(bool(self.app.cfg.get("appearance.always_on_top", True)))
        self.sound_var.set(bool(self.app.cfg.get("behavior.sound", True)))
        self.voice_var.set(bool(self.app.cfg.get("voice.enabled", True)))
        backend = str(self.app.cfg.get("voice.backend", "sapi") or "sapi")
        if backend == "cosyvoice" and not self._cached_cosyvoice():
            backend = "piper" if self.app.voice.piper_available else "sapi"
        if hasattr(self, "voice_engine_var"):
            self.voice_engine_var.set({"piper": "Piper 语音",
                                       "cosyvoice": "CosyVoice2"}.get(
                                           backend, "默认语音"))
        if hasattr(self, "cosyvoice_device_var"):
            dev = str(self.app.cfg.get("voice.cosyvoice_device", "cpu") or "cpu").lower()
            self.cosyvoice_device_var.set("GPU" if dev == "gpu" else "CPU")
        piper_voice = str(self.app.cfg.get("voice.piper_voice", "huayan-medium")
                          or "huayan-medium")
        if hasattr(self, "piper_voice_var") and piper_voice in ("huayan-medium",):
            self.piper_voice_var.set(piper_voice)
        self._sync_voice_visibility()
        self.autostart_var.set(bool(self.app.cfg.get("behavior.autostart", False)))
        self.capture_var.set(bool(self.app.cfg.get("appearance.hide_from_capture", False)))
        self.dnd_var.set(bool(self.app.cfg.get("behavior.do_not_disturb", False)))
        bs = round(float(self.app.cfg.get("appearance.bubble_scale", 1.0)) * 100)
        self.bubble_scale_var.set(bs)
        self.bubble_scale_value.configure(text=f"{bs}%")
        secs = round(float(self.app.cfg.get("appearance.bubble_seconds", 10.0)))
        self.bubble_seconds_var.set(secs)
        self.bubble_seconds_value.configure(text=f"{secs} 秒")
        idx = max(0, min(len(SPEAK_INTERVALS) - 1,
                         int(self.app.cfg.get("behavior.speak_interval", 1))))
        self.speak_var.set(SPEAK_INTERVALS[idx][0])
        action = round(float(self.app.cfg.get("behavior.action_interval", 60.0)))
        self.action_interval_var.set(action)
        self.action_interval_value.configure(text=f"{action} 秒")
        volume = max(0, min(100, int(self.app.cfg.get("voice.volume", 55))))
        self.voice_volume_var.set(volume)
        self.voice_volume_value.configure(text=f"{volume}%")
        rate = max(-10, min(10, int(self.app.cfg.get("voice.rate", 0))))
        self.voice_rate_var.set(rate)
        self.voice_rate_value.configure(text=f"{rate:+d}")
        self._refresh_voice_status()
        self.path_var.set(self.app.cfg.get("chat.local.gguf_path", ""))
        if hasattr(self, "mmproj_var"):
            self.mmproj_var.set(self.app.cfg.get("chat.local.mmproj_path", "") or "")
        cpu, mem, gpu = self._initial_compute_values()
        self.set_compute_values(cpu, mem, gpu)
        self.local_status.configure(text=self.app.llm.status_text())
        self.online_status.configure(text="", fg=theme.MUTED)

        # Memory and proactive controls may have been changed elsewhere.
        try:
            self.memory_enabled_var.set(bool(self.app.cfg.get("memory.enabled", True)))
            self.memory_auto_var.set(bool(self.app.cfg.get("memory.auto_learn", True)))
            self.memory_recall_var.set(bool(self.app.cfg.get("memory.recall", True)))
            half = int(self.app.cfg.get("memory.half_life_days", 30))
            self.memory_half_var.set(half)
            self.memory_half_value.configure(text=f"{half} 天")
            daily = int(self.app.cfg.get("memory.daily_limit", 8))
            self.memory_daily_var.set(daily)
            self.memory_daily_value.configure(text=f"{daily} 条")
            max_recall = int(self.app.cfg.get("memory.max_recall", 6))
            self.memory_max_var.set(max_recall)
            self.memory_max_value.configure(text=f"{max_recall} 条")
            self.proactive_enabled_var.set(bool(self.app.cfg.get("proactive.enabled", False)))
            self.proactive_dry_var.set(bool(self.app.cfg.get("proactive.dry_run", True)))
            interval = int(self.app.cfg.get("proactive.interval_min", 30))
            self.proactive_interval_var.set(interval)
            self.proactive_interval_value.configure(text=f"{interval} 分钟")
            cooldown = int(self.app.cfg.get("proactive.cooldown_min", 20))
            self.proactive_cooldown_var.set(cooldown)
            self.proactive_cooldown_value.configure(text=f"{cooldown} 分钟")
            chance = int(self.app.cfg.get("proactive.base_chance", 35))
            self.proactive_chance_var.set(chance)
            self.proactive_chance_value.configure(text=f"{chance}%")
            bonus = int(self.app.cfg.get("proactive.miss_bonus", 10))
            self.proactive_bonus_var.set(bonus)
            self.proactive_bonus_value.configure(text=f"{bonus} 个百分点")
            max_bonus = int(self.app.cfg.get("proactive.max_bonus", 40))
            self.proactive_maxbonus_var.set(max_bonus)
            self.proactive_maxbonus_value.configure(text=f"{max_bonus} 个百分点")
            self.proactive_quiet_start_var.set(int(self.app.cfg.get("proactive.quiet_start", 1)))
            self.proactive_quiet_end_var.set(int(self.app.cfg.get("proactive.quiet_end", 8)))
            self.refresh_memory_panel()
        except Exception:
            pass

    def open(self) -> None:
        self.refresh()
        self.win.deiconify()
        self.win.lift()
        self.win.after(20, self._settle_scroll)
        self.win.after(40, self.refresh_memory_panel)
        try:
            from .win32_api import force_foreground, work_area
            wa = work_area()
            w, h = 880, 700
            x = wa[0] + max(20, (wa[2] - w) // 2 + 60)
            y = wa[1] + max(20, (wa[3] - h) // 2 - 10)
            self.win.geometry(f"{w}x{h}+{x}+{y}")
            self.win.update_idletasks()
            force_foreground(self.win.winfo_id())
        except Exception:
            pass
        try:
            self.win.focus_force()
        except Exception:
            pass
        try:
            self._refresh_stats()
            if getattr(self, "_stats_job", None):
                self.win.after_cancel(self._stats_job)
        except Exception:
            pass
        self._stats_job = self.win.after(1200, self._stats_tick)

    def close(self) -> None:
        _close_active_picker()
        try:
            if self._config_save_job:
                self.win.after_cancel(self._config_save_job)
                self._config_save_job = None
                self.app.cfg.save()
        except Exception:
            pass
        try:
            if self._memory_status_job:
                self.win.after_cancel(self._memory_status_job)
                self._memory_status_job = None
            if self._settle_job:
                self.win.after_cancel(self._settle_job)
                self._settle_job = None
        except Exception:
            pass
        try:
            self.win.attributes("-topmost", False)
        except Exception:
            pass
        self.win.withdraw()

    def _set_topmost(self, value: bool) -> None:
        try:
            self.win.attributes("-topmost", bool(value))
        except Exception:
            pass
