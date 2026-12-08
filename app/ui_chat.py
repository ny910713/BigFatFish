"""The chat window: rounded bubbles drawn on canvases, streaming replies."""
from __future__ import annotations

import math
import os
import queue
import re
import threading
import time
import traceback
import tkinter as tk
from pathlib import Path

from PIL import Image, ImageTk

from . import theme
from .chat_log import ChatSessionLog
from .config import CHAT_HISTORY_MESSAGES, MAX_INPUT_CHARS
from .pet_menu import PetContextMenu
from .speech_input import FunASRSpeechInput, funasr_service_available
from .theme_light import LightTheme

# Layout and behaviour are unchanged; only the palette is swapped.
theme = LightTheme()

CHAT_OUTER = theme.BG
CHAT_CARD = theme.BG
CHAT_INPUT = theme.BG_SOFT
CHAT_BLUE = theme.ACCENT
CHAT_HINT = theme.MUTED
CHAT_FOOTER = theme.MUTED
CHAT_BORDER = theme.BORDER
CHAT_TEXT = theme.TEXT

DOC_BADGE_STYLES = {
    ".txt": ("TXT", "#2C7F9E"),
    ".docx": ("DOC", "#2B579A"),
    ".doc": ("DOC", "#2B579A"),
    ".pdf": ("PDF", "#C43C3C"),
    ".xlsx": ("XLS", "#2E7D32"),
    ".xls": ("XLS", "#2E7D32"),
    ".pptx": ("PPT", "#C65A1E"),
    ".ppt": ("PPT", "#C65A1E"),
}
SUMMARY_PAGE_CHARS = 600


class _ChatImageClip:
    """Animated chat sticker frames, already scaled for the chat window."""

    def __init__(self, photos: list[ImageTk.PhotoImage],
                 durations: list[float]) -> None:
        self.photos = photos
        self.durations = durations
        self.photo = photos[0]

    def delay(self, index: int) -> float:
        if not self.durations:
            return 0.08
        value = self.durations[index % len(self.durations)]
        return max(0.04, min(0.5, float(value or 0.08)))


def _document_path_key(value) -> str:
    """Case/separator-insensitive key for matching a selected document."""
    try:
        return os.path.normcase(os.path.abspath(os.path.normpath(os.fspath(value))))
    except Exception:
        return str(value)


def split_summary_pages(text: str, limit: int = SUMMARY_PAGE_CHARS) -> list[str]:
    """Split a long summary into readable pages without dropping content."""
    text = str(text or "").strip()
    if not text:
        return [""]
    if len(text) <= limit:
        return [text]
    parts = re.split(r"(?<=[。！？!?；;])|\n+", text)
    pages: list[str] = []
    current = ""
    for part in parts:
        part = part.strip()
        if not part:
            continue
        if current and len(current) + len(part) + 1 > limit:
            pages.append(current)
            current = ""
        if len(part) <= limit:
            current = part if not current else current + "\n" + part
            continue
        if current:
            pages.append(current)
            current = ""
        while len(part) > limit:
            pages.append(part[:limit])
            part = part[limit:]
        current = part
    if current:
        pages.append(current)
    return pages or [text]



def _rounded_points(x1: float, y1: float, x2: float, y2: float, r: float) -> list[float]:
    pts: list[float] = []
    corners = [
        (x2 - r, y1 + r, -90),
        (x2 - r, y2 - r, 0),
        (x1 + r, y2 - r, 90),
        (x1 + r, y1 + r, 180),
    ]
    for cx, cy, start in corners:
        for i in range(0, 91, 15):
            a = math.radians(start + i)
            pts.extend((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


class Bubble(tk.Canvas):
    """A rounded bubble whose text can be selected, copied and replayed."""

    def __init__(self, master, text: str, who: str, width_hint: int = 260,
                 on_replay=None, on_delete=None, scale: float = 1.0):
        super().__init__(master, bg=CHAT_CARD, highlightthickness=0, bd=0,
                         takefocus=1, cursor="xterm")
        self.text = text
        self.who = who
        self.on_replay = on_replay
        self.on_delete = on_delete
        self._scale = max(0.6, float(scale))
        self.max_text_width = round(width_hint * self._scale)
        self._font = theme.tkfont_new(max(7, round(10 * self._scale)))
        self._line_h = self._font.metrics("linespace") + max(2, round(3 * self._scale))
        self._lines: list[str] = []
        self._line_starts: list[int] = []
        self._pad_x = max(5, round(11 * self._scale))
        self._pad_y = max(4, round(8 * self._scale))
        self._sel_anchor: int | None = None
        self._sel_end: int | None = None
        self._dragging = False
        self.bind("<Button-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Control-c>", self._on_copy)
        self.bind("<Button-3>", self._on_context)
        self.redraw()

    def set_text(self, text: str) -> None:
        self.text = text
        self.redraw()

    def _wrap(self) -> list[str]:
        lines: list[str] = []
        for para in (self.text or " ").split("\n"):
            cur = ""
            for ch in para:
                if self._font.measure(cur + ch) <= self.max_text_width or not cur:
                    cur += ch
                else:
                    lines.append(cur)
                    cur = ch
            lines.append(cur)
        return lines

    def _reset_selection(self) -> None:
        self._sel_anchor = None
        self._sel_end = None
        self._dragging = False

    def redraw(self) -> None:
        self.delete("all")
        self._reset_selection()
        self._lines = self._wrap()
        self._line_starts = []
        offset = 0
        for line in self._lines:
            self._line_starts.append(offset)
            offset += len(line) + 1
        pad_x, pad_y = self._pad_x, self._pad_y
        text_w = max([self._font.measure(l) for l in self._lines] + [8])
        w = min(self.max_text_width + pad_x * 2, text_w + pad_x * 2)
        h = len(self._lines) * self._line_h + pad_y * 2
        self.configure(width=w, height=h)
        if self.who == "user":
            fill, outline, fg = theme.USER_BUBBLE, theme.USER_BUBBLE_BORDER, "#FFFFFF"
        else:
            fill, outline, fg = theme.PET_BUBBLE, theme.PET_BUBBLE_BORDER, theme.TEXT
        self.create_polygon(_rounded_points(1, 1, w - 1, h - 1, 12), fill=fill,
                            outline=outline, width=1)
        y = pad_y
        for line in self._lines:
            self.create_text(pad_x, y, anchor="nw", text=line, font=self._font, fill=fg, tags=("txt",))
            y += self._line_h
        self._draw_selection()

    # ------------------------------------------------------- text selection
    def _index_at(self, x: float, y: float) -> int:
        if not self._lines:
            return 0
        row = int((y - self._pad_y) // self._line_h)
        row = max(0, min(len(self._lines) - 1, row))
        line = self._lines[row]
        rel_x = max(0.0, x - self._pad_x)
        char = len(line)
        for i in range(len(line) + 1):
            if self._font.measure(line[:i]) >= rel_x:
                char = i
                break
        return self._line_starts[row] + char

    def _ordered_selection(self) -> tuple[int, int] | None:
        if self._sel_anchor is None or self._sel_end is None:
            return None
        a, b = self._sel_anchor, self._sel_end
        if a == b:
            return None
        return (a, b) if a < b else (b, a)

    def _on_press(self, event) -> None:
        self.focus_set()
        idx = self._index_at(event.x, event.y)
        self._sel_anchor = idx
        self._sel_end = idx
        self._dragging = False
        self._draw_selection()

    def _on_drag(self, event) -> None:
        if self._sel_anchor is None:
            return
        idx = self._index_at(event.x, event.y)
        if idx != self._sel_anchor:
            self._dragging = True
        self._sel_end = idx
        self._draw_selection()

    def _on_release(self, _event=None) -> None:
        if self._dragging:
            return
        self._reset_selection()

    def _draw_selection(self) -> None:
        self.delete("sel")
        sel = self._ordered_selection()
        if not sel:
            return
        start, end = sel
        for i, line in enumerate(self._lines):
            line_start = self._line_starts[i]
            line_end = line_start + len(line)
            a = max(start, line_start) - line_start
            b = min(end, line_end) - line_start
            if b <= a:
                continue
            x1 = self._pad_x + self._font.measure(line[:a])
            x2 = self._pad_x + self._font.measure(line[:b])
            y = self._pad_y + i * self._line_h
            self.create_rectangle(x1, y, x2, y + self._line_h,
                                  fill=("#BBD3FF" if self.who == "pet" else "#3D6EDB"), stipple="gray25",
                                  outline="", tags=("sel",))
        self.tag_lower("sel", "txt")

    def _selected_text(self) -> str:
        sel = self._ordered_selection()
        if not sel:
            return ""
        text = "\n".join(self._lines)
        return text[sel[0]:sel[1]]

    def _copy(self) -> None:
        text = self._selected_text()
        if not text:
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
            self.update_idletasks()
        except Exception:
            pass

    def _on_copy(self, _event=None):
        self._copy()
        return "break"

    def _on_context(self, event):
        self.focus_set()
        menu = tk.Menu(self, tearoff=0, bg=theme.PANEL, fg=theme.TEXT,
                       activebackground=theme.ACCENT, activeforeground="#FFFFFF",
                       font=self._font, bd=0, relief="flat")
        state = "normal" if self._selected_text() else "disabled"
        menu.add_command(label="复制选中文字", command=self._copy, state=state)
        if self.who == "pet" and self.on_replay:
            menu.add_command(label="重播这一条语音",
                             command=lambda: self.on_replay(self.text))
        if self.on_delete is not None:
            menu.add_separator()
            menu.add_command(label="删除这条消息", command=self._request_delete)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            try:
                menu.grab_release()
            except Exception:
                pass
        return "break"


    def _request_delete(self) -> None:
        callback = self.on_delete
        if callable(callback):
            callback()


class MessageRow(tk.Frame):
    def __init__(self, master, who: str, text: str, avatar: ImageTk.PhotoImage | None,
                 on_replay=None, on_delete=None, scale: float = 1.0,
                 image_photo: ImageTk.PhotoImage | None = None,
                 image_frames: list[ImageTk.PhotoImage] | None = None,
                 image_durations: list[float] | None = None):
        super().__init__(master, bg=CHAT_CARD)
        self.who = who
        self.avatar_image = avatar
        self._image_frames = list(image_frames or
                                  ([] if image_photo is None else [image_photo]))
        self._image_durations = list(image_durations or [])
        self._image_index = 0
        self._image_job = None
        self.image_photo = self._image_frames[0] if self._image_frames else None
        self._scale = max(0.6, float(scale))
        self._replay_text = text
        self._on_delete_cb = on_delete
        self.history_entry = None
        self._pages: list[str] = []
        self._page_index = 0
        self._on_page_change = None
        if who == "pet":
            if avatar is not None:
                av = tk.Label(self, image=avatar, bg=CHAT_CARD, bd=0)
                av.image = avatar
                av.pack(side="left", anchor="n",
                        padx=(round(2 * self._scale), round(8 * self._scale)),
                        pady=(round(2 * self._scale), 0))
            self.content = tk.Frame(self, bg=CHAT_CARD)
            self.content.pack(side="left", anchor="n", fill="x", expand=True,
                              pady=round(2 * self._scale))
            self.image_label = None
            if self.image_photo is not None:
                self.image_label = tk.Label(
                    self.content, image=self.image_photo, bg=CHAT_CARD, bd=0,
                    cursor="hand2")
                self.image_label.image = self.image_photo
                self.image_label.pack(anchor="w", pady=(0, round(3 * self._scale)))
                self.image_label.bind("<Button-3>", self._image_context)
                if len(self._image_frames) > 1:
                    self._image_job = self.after(
                        round(self._image_delay(0) * 1000),
                        self._advance_image)
            self.bubble = Bubble(self.content, text, "pet",
                                 on_delete=self._request_delete if on_delete else None,
                                 scale=self._scale)
            if str(text or "").strip():
                self.bubble.pack(anchor="w")
            self.controls = tk.Frame(self.content, bg=CHAT_CARD)
            self.controls.pack(anchor="w", fill="x", pady=(1, 0))
            if on_replay and str(text or "").strip():
                self._replay_callback = on_replay
                self.listen = tk.Button(
                    self.controls, text="聆听", bg=CHAT_OUTER, fg=theme.ACCENT,
                    activebackground=theme.PANEL_2, activeforeground=theme.TEXT,
                    relief="flat", bd=0, highlightthickness=0,
                    font=self.bubble._font, cursor="hand2",
                    padx=round(6 * self._scale), pady=0,
                    command=self._replay)
                self.listen.pack(side="left", pady=(0, round(4 * self._scale)))
            self.pager = tk.Frame(self.content, bg=CHAT_CARD)
            self.prev_btn = tk.Button(
                self.pager, text="上一页", bg=CHAT_OUTER, fg=theme.ACCENT,
                activebackground=theme.PANEL_2, activeforeground=theme.TEXT,
                relief="flat", bd=0, highlightthickness=0,
                font=self.bubble._font, cursor="hand2",
                padx=round(5 * self._scale), pady=0,
                command=lambda: self._change_page(-1))
            self.prev_btn.pack(side="left")
            self.page_label = tk.Label(
                self.pager, text="1/1", bg=CHAT_CARD, fg=CHAT_HINT,
                font=self.bubble._font, padx=round(6 * self._scale))
            self.page_label.pack(side="left")
            self.next_btn = tk.Button(
                self.pager, text="下一页", bg=CHAT_OUTER, fg=theme.ACCENT,
                activebackground=theme.PANEL_2, activeforeground=theme.TEXT,
                relief="flat", bd=0, highlightthickness=0,
                font=self.bubble._font, cursor="hand2",
                padx=round(5 * self._scale), pady=0,
                command=lambda: self._change_page(1))
            self.next_btn.pack(side="left")
        else:
            self.bubble = Bubble(self, text, "user",
                                 on_delete=self._request_delete if on_delete else None,
                                 scale=self._scale)
            self.bubble.pack(side="right", anchor="n",
                             padx=(round(40 * self._scale), round(2 * self._scale)),
                             pady=round(2 * self._scale))

    def set_on_page_change(self, callback) -> None:
        self._on_page_change = callback

    def set_listen_state(self, playing: bool) -> None:
        try:
            self.listen.configure(text="播放中" if playing else "聆听",
                                  fg=theme.TEXT if playing else theme.ACCENT)
        except Exception:
            pass

    def _replay(self) -> None:
        callback = getattr(self, "_replay_callback", None)
        if callable(callback):
            callback(self._replay_text, self)

    def _request_delete(self) -> None:
        callback = getattr(self, "_on_delete_cb", None)
        if callable(callback):
            callback(self)

    def _image_delay(self, index: int) -> float:
        if not self._image_durations:
            return 0.08
        value = self._image_durations[index % len(self._image_durations)]
        return max(0.04, min(0.5, float(value or 0.08)))

    def _advance_image(self) -> None:
        self._image_job = None
        if not self._image_frames or self.image_label is None:
            return
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        self._image_index = (self._image_index + 1) % len(self._image_frames)
        photo = self._image_frames[self._image_index]
        try:
            self.image_label.configure(image=photo)
            self.image_label.image = photo
            self.image_photo = photo
            self._image_job = self.after(
                round(self._image_delay(self._image_index) * 1000),
                self._advance_image)
        except Exception:
            self._image_job = None

    def destroy(self) -> None:
        job = getattr(self, "_image_job", None)
        if job is not None:
            try:
                self.after_cancel(job)
            except Exception:
                pass
            self._image_job = None
        super().destroy()

    def _image_context(self, event):
        if self.image_photo is None:
            return "break"
        menu = tk.Menu(self, tearoff=0, bg=theme.PANEL, fg=theme.TEXT,
                       activebackground=theme.ACCENT, activeforeground="#FFFFFF",
                       font=theme.font(9), bd=0, relief="flat")
        if callable(getattr(self, "_on_delete_cb", None)):
            menu.add_command(label="删除这条消息", command=self._request_delete)
        else:
            menu.add_command(label="表情包", state="disabled")
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            try:
                menu.grab_release()
            except Exception:
                pass
        return "break"

    def set_text(self, text: str) -> None:
        self._replay_text = str(text)
        self.bubble.set_text(text)
        if str(text or "").strip() and not self.bubble.winfo_manager():
            self.bubble.pack(anchor="w")

    def set_pages(self, pages: list[str]) -> None:
        pages = [str(page).strip() for page in pages if str(page).strip()]
        if not pages:
            pages = [""]
        self._pages = pages
        self._page_index = 0
        if len(pages) <= 1:
            try:
                self.pager.pack_forget()
            except Exception:
                pass
            self.set_text(pages[0])
            return
        self.pager.pack(anchor="w", pady=(0, round(3 * self._scale)),
                        before=self.bubble)
        self._show_page(0)

    def _change_page(self, delta: int) -> None:
        if len(self._pages) <= 1:
            return
        index = max(0, min(len(self._pages) - 1, self._page_index + delta))
        if index != self._page_index:
            self._show_page(index)

    def _show_page(self, index: int) -> None:
        if not self._pages:
            return
        self._page_index = index
        page = self._pages[index]
        self._replay_text = page
        self.bubble.set_text(page)
        try:
            self.page_label.configure(text=f"{index + 1}/{len(self._pages)}")
            self.prev_btn.configure(state="normal" if index > 0 else "disabled")
            self.next_btn.configure(
                state="normal" if index < len(self._pages) - 1 else "disabled")
        except Exception:
            pass
        if callable(self._on_page_change):
            try:
                self.after_idle(self._on_page_change)
            except Exception:
                pass

    def text(self) -> str:
        return self.bubble.text


class ChatWindow:
    def __init__(self, app) -> None:
        self.app = app
        self.root = app.root
        app._log("chat: creating toplevel")
        self.win = tk.Toplevel(self.root)
        self.win.overrideredirect(False)
        self.win.title("大肥鱼~鲸鲸")
        self.win.configure(bg=CHAT_BORDER)
        self._ui_scale = 1.0
        self.win.geometry("430x650")
        self.win.minsize(380, 520)
        self.win.resizable(True, True)
        self.win.withdraw()
        self._drag_offset = None
        self._resize_origin = None
        self._resize_corner = ""
        self._resize_job = None
        self._grips: list[tk.Frame] = []
        self._placed_once = False
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self._avatar_img = None
        self._typing_row: MessageRow | None = None
        self._typing_job = None
        self._typing_dots = 0
        self._busy = False
        self._stream_last = 0.0
        self._pending_text = ""
        self._last_pet_row = None
        self._voice_row = None
        self._voice_token = None
        self._voice_poll_job = None
        self._document = None
        self._learn_menu = None
        self._screenshot = None
        self._screenshot_photo = None
        self._speech_input = None
        self._mic_active = False
        self._mic_available = False
        self._mic_probe_job = None
        self._mic_probe_busy = False
        self._mic_probe_generation = 0
        self._mic_base = ""
        self._mic_committed = ""
        self._mic_partial = ""
        self._mic_partial_target = ""
        self._mic_char_job = None
        self._mic_last_state = ""
        self._mic_queue: queue.Queue = queue.Queue()
        self._mic_poll_job = None
        self._mic_resume_after_reply = False
        self._mic_resume_job = None
        self._chat_image_cache: dict[str, tuple[int, int, _ChatImageClip]] = {}
        self._last_message_has_image = False
        self._last_sticker_path = ""
        self._vision_pending_path = None
        self.session_log: ChatSessionLog | None = None
        self._build()
        try:
            icon = app.renderer.icon().resize((64, 64), Image.LANCZOS)
            self._icon_photo = ImageTk.PhotoImage(icon)
            self.win.iconphoto(False, self._icon_photo)
        except Exception:
            pass

    # ------------------------------------------------------------------ UI
    def _s(self, value: float) -> int:
        return max(1, round(float(value) * self._ui_scale))

    def _f(self, size: int, bold: bool = False):
        return theme.font(max(7, round(int(size) * self._ui_scale)), bold=bold)

    def _build(self) -> None:
        self._update_placeholder = self._update_placeholder
        self.shell = tk.Frame(self.win, bg=CHAT_OUTER)
        self.shell.pack(fill="both", expand=True, padx=1, pady=1)
        shell = self.shell

        # Profile header.
        profile = tk.Frame(shell, bg=CHAT_CARD, height=self._s(66))
        profile.pack(fill="x")
        profile.pack_propagate(False)
        avatar = self.app.renderer.avatar().resize((self._s(40), self._s(40)), Image.LANCZOS)
        self._avatar_img = ImageTk.PhotoImage(avatar)
        tk.Label(profile, image=self._avatar_img, bg=CHAT_CARD, bd=0).pack(
            side="left", padx=(self._s(12), self._s(8)), pady=self._s(12))
        name_box = tk.Frame(profile, bg=CHAT_CARD)
        name_box.pack(side="left", fill="y", pady=self._s(9))
        tk.Label(name_box, text="大肥鱼~鲸鲸", bg=CHAT_CARD, fg=CHAT_TEXT,
                 font=self._f(11, bold=True)).pack(anchor="w")
        tk.Label(name_box, text="蓝发鲸鱼娘", bg=CHAT_CARD, fg=CHAT_HINT,
                 font=self._f(9)).pack(anchor="w")
        tk.Button(profile, text="设置", command=self.app.open_settings,
                  bg=CHAT_CARD, fg=CHAT_BLUE, activebackground=CHAT_CARD,
                  activeforeground=CHAT_BLUE, relief="flat", bd=0,
                  font=self._f(9), cursor="hand2", padx=self._s(4)
                  ).pack(side="right", padx=(0, self._s(12)), pady=self._s(12))
        tk.Frame(shell, bg=CHAT_BORDER, height=1).pack(fill="x")

        # Message area.
        body = tk.Frame(shell, bg=CHAT_CARD)
        body.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(body, bg=CHAT_CARD, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.messages = tk.Frame(self.canvas, bg=CHAT_CARD)
        self._messages_window = self.canvas.create_window((0, 0), window=self.messages, anchor="nw")
        self.messages.bind("<Configure>", self._on_messages_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind("<Enter>", self._bind_wheel)
        self.canvas.bind("<Leave>", self._unbind_wheel)

        # Composer is always visible.
        composer = tk.Frame(shell, bg=CHAT_OUTER)
        composer.pack(fill="x", side="bottom")
        self.composer = composer
        input_box = tk.Frame(composer, bg=CHAT_INPUT, highlightbackground=CHAT_BORDER,
                             highlightthickness=1)
        input_box.pack(fill="x", padx=self._s(12), pady=(self._s(8), 0))
        self.input_box = input_box
        self.attachment_bar = tk.Frame(
            composer, bg=CHAT_INPUT, highlightbackground=CHAT_BLUE,
            highlightthickness=1)
        self.attach_thumb = tk.Label(self.attachment_bar, bg=CHAT_INPUT, bd=0)
        self._attach_photo = None
        self.attach_badge = tk.Label(
            self.attachment_bar, text="TXT", bg="#2C7F9E", fg="#FFFFFF",
            font=self._f(8, bold=True), width=5, padx=self._s(3), pady=self._s(4))
        self.attach_badge.pack(side="left", padx=(self._s(8), self._s(7)),
                               pady=self._s(6))
        self.attach_name = tk.Label(
            self.attachment_bar, text="", bg=CHAT_INPUT, fg=CHAT_TEXT,
            font=self._f(9), anchor="w")
        self.attach_status = tk.Label(
            self.attachment_bar, text="", bg=CHAT_INPUT, fg=CHAT_HINT,
            font=self._f(8))
        self.attach_remove = tk.Button(
            self.attachment_bar, text="×", command=self._remove_attachment,
            bg=CHAT_INPUT, fg=CHAT_HINT, activebackground=theme.PANEL_2,
            activeforeground=CHAT_HINT, relief="flat", bd=0,
            highlightthickness=0, font=self._f(11), cursor="hand2",
            padx=self._s(7))
        # Pack the right-side controls first, so a long file name cannot
        # squeeze the "读取中/字数" status label out of view.
        self.attach_remove.pack(side="right", padx=(0, self._s(2)))
        self.attach_status.pack(side="right", padx=self._s(6))
        self.attach_name.pack(side="left", fill="x", expand=True)
        self.attachment_bar.pack(fill="x", padx=self._s(12),
                                 pady=(self._s(6), 0), before=input_box)
        self.attachment_bar.pack_forget()
        self.screenshot_bar = tk.Frame(
            composer, bg=CHAT_CARD, highlightbackground=CHAT_BLUE,
            highlightthickness=1)
        self.screenshot_thumb = tk.Label(
            self.screenshot_bar, bg=CHAT_INPUT, bd=0)
        self.screenshot_thumb.pack(side="left", padx=(self._s(6), self._s(8)),
                                   pady=self._s(5))
        shot_info = tk.Frame(self.screenshot_bar, bg=CHAT_CARD)
        shot_info.pack(side="left", fill="both", expand=True, pady=self._s(5))
        self.screenshot_name = tk.Label(
            shot_info, text="截图", bg=CHAT_CARD, fg=CHAT_TEXT,
            font=self._f(9, bold=True), anchor="w")
        self.screenshot_name.pack(anchor="w")
        self.screenshot_status = tk.Label(
            shot_info, text="输入分析要求后发送", bg=CHAT_CARD, fg=CHAT_HINT,
            font=self._f(8), anchor="w")
        self.screenshot_status.pack(anchor="w")
        self.screenshot_remove = tk.Button(
            self.screenshot_bar, text="×", command=self._remove_screenshot,
            bg=CHAT_CARD, fg=CHAT_HINT, activebackground=theme.PANEL_2,
            activeforeground=CHAT_HINT, relief="flat", bd=0,
            highlightthickness=0, font=self._f(11), cursor="hand2",
            padx=self._s(7))
        self.screenshot_remove.pack(side="right", padx=(0, self._s(2)))
        self.screenshot_bar.pack(fill="x", padx=self._s(12),
                                 pady=(self._s(6), 0), before=input_box)
        self.screenshot_bar.pack_forget()
        self.input = tk.Text(input_box, height=4, bg=CHAT_INPUT, fg=CHAT_TEXT,
                             insertbackground=CHAT_BLUE, relief="flat", bd=0,
                             font=self._f(10), wrap="word", padx=self._s(10), pady=self._s(8),
                             highlightthickness=0, selectbackground=CHAT_BLUE,
                             selectforeground="#FFFFFF")
        self.input.pack(fill="x")
        self.placeholder = tk.Label(input_box, text="请输入...", bg=CHAT_INPUT,
                                    fg=CHAT_HINT, font=self._f(10), cursor="xterm")
        self.placeholder.place(x=self._s(12), y=self._s(10), anchor="nw")
        self.placeholder.bind("<Button-1>", lambda _e: (self.input.focus_set(), self._update_placeholder()))
        self.input.bind("<FocusIn>", lambda _e: self._update_placeholder())
        self.input.bind("<FocusOut>", lambda _e: self._update_placeholder())
        self.input.bind("<Return>", self._on_return)
        self.input.bind("<KeyRelease>", self._update_counter)

        bottom = tk.Frame(composer, bg=CHAT_OUTER)
        bottom.pack(fill="x", padx=self._s(12), pady=(self._s(6), self._s(9)))
        self.hint = tk.Label(bottom, text="Enter 发送，Ctrl+Enter 换行",
                             bg=CHAT_OUTER, fg=CHAT_FOOTER, font=self._f(8))
        self.hint.pack(side="left")
        # Document mode uses a separate, short hint. The normal "发送/换行"
        # hint is hidden so it cannot crowd the 语音 button on narrow windows.
        self.doc_hint = tk.Label(bottom, text="", bg=CHAT_OUTER,
                                 fg=CHAT_FOOTER, font=self._f(8), anchor="w")
        self.send_btn = tk.Button(bottom, text="发送", command=self.send,
                                  bg=theme.ACCENT_DEEP, fg="#FFFFFF", activebackground=theme.ACCENT,
                                  activeforeground="#FFFFFF", relief="flat", bd=0,
                                  font=self._f(9, bold=True), cursor="hand2",
                                  padx=self._s(22), pady=self._s(4))
        self.send_btn.pack(side="right")
        self.learn_button = tk.Button(
            bottom, text="解析", command=self._open_learn_menu,
            bg=CHAT_CARD, fg=CHAT_TEXT,
            activebackground=theme.PANEL_2, activeforeground=theme.ACCENT,
            relief="solid", bd=1, highlightthickness=0,
            font=self._f(9), cursor="hand2", padx=self._s(10), pady=self._s(3),
            width=4)
        self.learn_button.pack(side="right", padx=(self._s(4), self._s(6)))
        self.mic_btn = tk.Button(
            bottom, text="语音", command=self._toggle_mic,
            bg=CHAT_CARD, fg=CHAT_TEXT, activebackground="#F5F5F5",
            activeforeground=CHAT_TEXT, relief="solid", bd=1,
            highlightthickness=0, font=self._f(9), cursor="hand2",
            padx=self._s(10), pady=self._s(3), width=4)
        self.mic_btn.pack(side="right", padx=self._s(4))
        # Hidden until the asynchronous FunASR probe confirms the service is
        # ready.  The probe never runs on the Tk thread.
        self.mic_btn.pack_forget()
        # Pack the fixed composer before the expanding message area. If the
        # message body is packed first, Tk can clip the bottom button row.
        body.pack_forget()
        composer.pack_forget()
        composer.pack(fill="x", side="bottom")
        body.pack(fill="both", expand=True)
        self._render_attachment()
        self._render_screenshot()
        self._update_placeholder()

    def _drag_start(self, event) -> None:
        self._drag_offset = (event.x_root - self.win.winfo_x(),
                             event.y_root - self.win.winfo_y())

    def _drag_move(self, event) -> None:
        if not self._drag_offset:
            return
        self.win.geometry(f"+{event.x_root - self._drag_offset[0]}+{event.y_root - self._drag_offset[1]}")

    def _update_placeholder(self) -> None:
        text = self.input.get("1.0", "end-1c") if hasattr(self, "input") else ""
        try:
            focused = self.win.focus_get() is self.input
        except Exception:
            focused = False
        if hasattr(self, "placeholder"):
            if self._screenshot is not None:
                if str(self._screenshot.get("label") or "") == "图片":
                    self.placeholder.configure(
                        text="输入图片说明，或直接发送使用默认分析要求…")
                else:
                    self.placeholder.configure(
                        text="输入截图分析要求，或直接发送使用默认要求…")
            elif self._document is not None:
                if str(self._document.get("label") or "") == "PDF":
                    self.placeholder.configure(
                        text="输入 PDF 解析要求，或直接发送使用默认要求…")
                else:
                    self.placeholder.configure(
                        text="输入总结要求，或直接发送使用默认要求…")
            else:
                self.placeholder.configure(text="请输入...")
        if text or focused:
            self.placeholder.place_forget()
        else:
            self.placeholder.place(x=self._s(12), y=self._s(10), anchor="nw")

    def _set_hint(self, text: str, color: str | None = None) -> None:
        fg = color or CHAT_FOOTER
        try:
            if self._document is not None:
                self.hint.pack_forget()
                self.doc_hint.configure(text=text, fg=fg)
                if not self.doc_hint.winfo_manager():
                    self.doc_hint.pack(side="left", fill="x", expand=True)
            else:
                self.doc_hint.pack_forget()
                self.hint.configure(text=text, fg=fg)
                if not self.hint.winfo_manager():
                    self.hint.pack(side="left")
        except Exception:
            pass

    def _pdf_thumbnail(self, doc: dict):
        """Small page-like PDF preview; no external PDF renderer required."""
        try:
            from PIL import Image, ImageDraw, ImageFont
            w, h = self._s(92), self._s(122)
            img = Image.new("RGB", (w, h), "#FFFFFF")
            draw = ImageDraw.Draw(img)
            draw.rectangle((0, 0, w - 1, h - 1), outline="#D6DFE8")
            draw.rectangle((0, 0, w, self._s(24)), fill="#C0392B")
            font = None
            for candidate in (r"C:\Windows\Fonts\msyh.ttc",
                              r"C:\Windows\Fonts\msyhbd.ttc"):
                try:
                    font = ImageFont.truetype(candidate, max(7, self._s(8)))
                    break
                except Exception:
                    continue
            if font is None:
                font = ImageFont.load_default()
            draw.text((self._s(7), self._s(6)), "PDF", fill="#FFFFFF", font=font)
            name = str(doc.get("name") or "PDF")
            if len(name) > 13:
                name = name[:11] + "…"
            draw.text((self._s(6), self._s(30)), name, fill="#38495A", font=font)
            for index in range(6):
                y = self._s(51 + index * 10)
                draw.line((self._s(8), y, w - self._s(8), y), fill="#DCE3EA")
            draw.text((self._s(7), h - self._s(18)), "PDF 文档", fill="#C0392B",
                      font=font)
            return ImageTk.PhotoImage(img)
        except Exception:
            return None

    def _render_doc_thumb(self, doc: dict) -> None:
        if not hasattr(self, "attach_thumb"):
            return
        try:
            if str(doc.get("ext") or "").lower() != ".pdf":
                self.attach_thumb.pack_forget()
                self._attach_photo = None
                return
            photo = self._pdf_thumbnail(doc)
            if photo is None:
                self.attach_thumb.pack_forget()
                return
            self._attach_photo = photo
            self.attach_thumb.configure(image=photo, text="")
            if not self.attach_thumb.winfo_manager():
                self.attach_thumb.pack(side="left", padx=(self._s(7), self._s(4)),
                                       pady=self._s(4), before=self.attach_badge)
        except Exception:
            pass

    def _render_attachment(self) -> None:
        if not hasattr(self, "attachment_bar"):
            return
        doc = self._document
        if not doc:
            try:
                self.attachment_bar.pack_forget()
                if hasattr(self, "attach_thumb"):
                    self.attach_thumb.pack_forget()
                    self._attach_photo = None
            except Exception:
                pass
            self._update_placeholder()
            return
        ext = str(doc.get("ext") or "")
        badge, color = DOC_BADGE_STYLES.get(ext, ("DOC", "#2B579A"))
        self._render_doc_thumb(doc)
        try:
            self.attach_badge.configure(text=badge, bg=color)
            name = str(doc.get("name") or "文档")
            if len(name) > 46:
                name = name[:43] + "..."
            self.attach_name.configure(text=name)
            if not doc.get("ready"):
                status = "读取中…"
            elif doc.get("error"):
                status = "读取失败"
            else:
                status = f"{doc.get('kind', '文档')} · {len(doc.get('text', ''))} 字"
            self.attach_status.configure(text=status)
        except Exception:
            pass
        if not self.attachment_bar.winfo_manager():
            try:
                self.attachment_bar.pack(fill="x", padx=self._s(12),
                                         pady=(self._s(6), 0), before=self.input_box)
            except Exception:
                try:
                    self.attachment_bar.pack(fill="x", padx=self._s(12),
                                             pady=(self._s(6), 0))
                except Exception:
                    pass
        self._update_placeholder()

    def attach_document(self, path: str, token: str = "",
                        label: str = "文档") -> None:
        if self._busy:
            return
        if self._screenshot:
            try:
                Path(str(self._screenshot.get("path"))).unlink(missing_ok=True)
            except Exception:
                pass
            self._screenshot = None
            self._render_screenshot()
        p = Path(path)
        self._document = {
            "path": str(p), "name": p.name, "ext": p.suffix.lower(),
            "kind": "", "text": "", "ready": False, "error": "",
            "read_id": token, "label": label,
        }
        self._render_attachment()
        self._set_hint("文档读取中，请稍候…")
        try:
            self.input.focus_set()
        except Exception:
            pass

    def document_attached(self, path: str, text: str, kind: str,
                          token: str = "") -> None:
        doc = self._document
        if not doc or _document_path_key(doc.get("path")) != _document_path_key(path):
            return
        # A stale read of the same path is harmless; accepting it is safer than
        # leaving the UI at “读取中” when the dialog returned another path form
        # (for example forward slashes on Windows).
        doc.update({"text": text, "kind": kind, "ready": True, "error": ""})
        self._render_attachment()
        self._set_hint("文档已读取，输入要求后发送")
        try:
            self.input.focus_set()
        except Exception:
            pass

    def document_attach_failed(self, path: str, error: str,
                               token: str = "") -> None:
        doc = self._document
        if not doc or _document_path_key(doc.get("path")) != _document_path_key(path):
            return
        doc.update({"ready": False, "error": str(error), "read_id": ""})
        self._render_attachment()
        self._set_hint("文档读取失败，请移除后重试")
        try:
            from tkinter import messagebox
            messagebox.showerror("文档读取失败", str(error)[:300], parent=self.win)
        except Exception:
            pass

    def _remove_attachment(self) -> None:
        self._document = None
        self._render_attachment()
        self._set_hint("Enter 发送，Ctrl+Enter 换行")

    def _render_screenshot(self) -> None:
        if not hasattr(self, "screenshot_bar"):
            return
        shot = self._screenshot
        if not shot:
            try:
                self.screenshot_bar.pack_forget()
            except Exception:
                pass
            self._screenshot_photo = None
            self._update_placeholder()
            return
        try:
            from PIL import Image
            with Image.open(str(shot.get("path"))) as image:
                thumb = image.convert("RGB")
                thumb.thumbnail((190, 120), Image.LANCZOS)
            self._screenshot_photo = ImageTk.PhotoImage(thumb)
            self.screenshot_thumb.configure(image=self._screenshot_photo, text="")
            self.screenshot_name.configure(text=str(shot.get("name") or "截图"))
        except Exception:
            self._screenshot_photo = None
            self.screenshot_thumb.configure(image="", text="截图")
        if not self.screenshot_bar.winfo_manager():
            try:
                self.screenshot_bar.pack(fill="x", padx=self._s(12),
                                         pady=(self._s(6), 0), before=self.input_box)
            except Exception:
                try:
                    self.screenshot_bar.pack(fill="x", padx=self._s(12),
                                             pady=(self._s(6), 0))
                except Exception:
                    pass
        self._update_placeholder()

    def attach_screenshot(self, path: str, label: str = "截图") -> None:
        if self._busy:
            return
        p = Path(path)
        self._document = None
        self._render_attachment()
        self._screenshot = {"path": str(p), "name": p.name, "label": label}
        self._render_screenshot()
        if label == "图片":
            self._set_hint("图片已就绪；在下方输入说明后发送给大肥鱼分析")
        else:
            self._set_hint("截图已就绪；在下方输入需要分析/总结的内容后发送")
        try:
            self.input.focus_set()
        except Exception:
            pass

    def screenshot_failed(self, error: str) -> None:
        self._set_hint("截图处理失败")
        try:
            from tkinter import messagebox
            messagebox.showerror("截图失败", str(error)[:300], parent=self.win)
        except Exception:
            pass

    def _remove_screenshot(self) -> None:
        if self._screenshot:
            try:
                Path(str(self._screenshot.get("path"))).unlink(missing_ok=True)
            except Exception:
                pass
        self._screenshot = None
        self._screenshot_photo = None
        self._render_screenshot()
        self._set_hint("Enter 发送，Ctrl+Enter 换行")

    def vision_analysis_done(self, summary: str, error: str | None = None) -> None:
        if self._vision_pending_path:
            try:
                Path(self._vision_pending_path).unlink(missing_ok=True)
            except Exception:
                pass
            self._vision_pending_path = None
        self.document_summary_done(summary, error)

    def _open_learn_menu(self) -> None:
        if self._learn_menu is None:
            self._learn_menu = PetContextMenu(self.app)
        self.learn_button.update_idletasks()
        x = max(0, self.learn_button.winfo_rootx()
                + self.learn_button.winfo_width() - 230)
        y = self.learn_button.winfo_rooty()
        self._learn_menu.show_items(
            x, y,
            [
                {"type": "command", "label": "文档解析 (100M内)",
                 "command": self._study_document},
                {"type": "command", "label": "截图总结 (需视觉模型)",
                 "command": self._study_screenshot},
                {"type": "command", "label": "图片解析 (300M内)",
                 "command": self._study_media},
            ],
            width=230, above=True)

    def _study_screenshot(self) -> None:
        self.app.start_study_capture(self)

    def _study_media(self) -> None:
        self.app.start_media_analysis(self)

    def _study_document(self) -> None:
        self.app.start_document_study(self)

    def _install_resize_grips(self) -> None:
        grips = (
            ("nw", 0.0, 0.0, "nw", "size_nw_se"),
            ("ne", 1.0, 0.0, "ne", "size_ne_sw"),
            ("sw", 0.0, 1.0, "sw", "size_ne_sw"),
            ("se", 1.0, 1.0, "se", "size_nw_se"),
        )
        for corner, relx, rely, anchor, cursor in grips:
            grip = tk.Frame(self.win, bg=CHAT_OUTER, width=self._s(10),
                            height=self._s(10), cursor=cursor)
            grip.place(relx=relx, rely=rely, anchor=anchor)
            grip.bind("<ButtonPress-1>", lambda e, c=corner: self._resize_start(e, c))
            grip.bind("<B1-Motion>", self._resize_move)
            grip.bind("<ButtonRelease-1>", self._resize_end)
            self._grips.append(grip)
        self._raise_resize_grips()

    def _raise_resize_grips(self) -> None:
        for grip in getattr(self, "_grips", []):
            try:
                grip.lift()
            except Exception:
                pass

    def _resize_start(self, event, corner: str) -> None:
        self._resize_origin = (self.win.winfo_x(), self.win.winfo_y(),
                               self.win.winfo_width(), self.win.winfo_height())
        self._resize_corner = corner

    def _resize_move(self, event) -> None:
        if not self._resize_origin:
            return
        ox, oy, ow, oh = self._resize_origin
        # Anchor coordinates are the window's opposite corner.
        if "w" in self._resize_corner:
            nw = max(300, ow - (event.x_root - ox))
            nx = ox + (ow - nw)
        else:
            nw = max(300, ow + (event.x_root - (ox + ow)))
            nx = ox
        if "n" in self._resize_corner:
            nh = max(420, oh - (event.y_root - oy))
            ny = oy + (oh - nh)
        else:
            nh = max(420, oh + (event.y_root - (oy + oh)))
            ny = oy
        self.win.geometry(f"{nw}x{nh}+{nx}+{ny}")
        if self._resize_job is None:
            self._resize_job = self.win.after(90, self._resize_live_apply)

    def _resize_live_apply(self) -> None:
        self._resize_job = None
        if not self._resize_origin:
            return
        width, height = self.win.winfo_width(), self.win.winfo_height()
        self._ui_scale = max(0.75, min(2.2, min(width / 360.0, height / 510.0)))
        self._rebuild_scaled()

    def _resize_end(self, _event=None) -> None:
        if not self._resize_origin:
            return
        self._resize_origin = None
        if self._resize_job is not None:
            try:
                self.win.after_cancel(self._resize_job)
            except Exception:
                pass
            self._resize_job = None
        width, height = self.win.winfo_width(), self.win.winfo_height()
        self._ui_scale = max(0.75, min(2.2, min(width / 360.0, height / 510.0)))
        self._rebuild_scaled()

    def _rebuild_scaled(self) -> None:
        if self._busy or not hasattr(self, "shell"):
            return
        if self._mic_active or self._speech_input is not None:
            self._finish_mic("rebuild")
        if self._learn_menu is not None:
            try:
                self._learn_menu.close()
            except Exception:
                pass
        text = self.input.get("1.0", "end-1c") if hasattr(self, "input") else ""
        self.shell.destroy()
        self._build()
        self._raise_resize_grips()
        self.input.insert("1.0", text)
        self._update_placeholder()
        self._render_history()
        self.after_scroll()

    def _on_messages_configure(self, _event=None) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event) -> None:
        self.canvas.itemconfigure(self._messages_window, width=event.width)

    def _bind_wheel(self, _event=None) -> None:
        self.canvas.bind_all("<MouseWheel>", self._on_wheel)

    def _unbind_wheel(self, _event=None) -> None:
        self.canvas.unbind_all("<MouseWheel>")

    def _on_wheel(self, event) -> None:
        self.canvas.yview_scroll(int(-event.delta / 120), "units")

    def _scroll_to_end(self) -> None:
        self.canvas.update_idletasks()
        self.canvas.yview_moveto(1.0)

    # ------------------------------------------------------------- lifecycle
    def open(self) -> None:
        self.app._log("chat: open()")
        wa = None
        try:
            from .win32_api import force_foreground, work_area
            wa = work_area()
        except Exception:
            pass
        # Render the conversation while the window is still hidden.  Showing
        # it first leaves Tk with an unpainted white surface while history and
        # sticker frames are decoded.
        try:
            self.win.update_idletasks()
        except Exception:
            pass
        if not self._busy and not self.messages.winfo_children():
            self._render_history()
        self._update_placeholder()
        self.win.deiconify()
        self.win.lift()
        try:
            if wa and not self._placed_once:
                w, h = 430, 650
                x = wa[0] + max(20, (wa[2] - w) // 2)
                y = wa[1] + max(30, (wa[3] - h) // 2 - 20)
                self.win.geometry(f"{w}x{h}+{x}+{y}")
            self._placed_once = True
            self.win.update_idletasks()
            force_foreground(self.win.winfo_id())
        except Exception:
            pass
        try:
            self.win.attributes("-topmost", True)
            self.win.bind("<FocusIn>", lambda e: self._set_topmost(True), add="+")
            self.win.bind("<FocusOut>", lambda e: self._set_topmost(False), add="+")
        except Exception:
            pass
        try:
            self.win.focus_force()
        except Exception:
            pass
        self._scroll_to_end()
        self._start_mic_watch()

    def close(self) -> None:
        self._stop_mic_watch()
        if self._mic_active or self._speech_input is not None:
            self._finish_mic("close")
        if self._learn_menu is not None:
            try:
                self._learn_menu.close()
            except Exception:
                pass
        self._stop_typing()
        # Closing must not leave a hidden chat stuck in "busy" state. The
        # old typing row is discarded, and the next open rebuilds from history.
        if self._typing_row is not None:
            try:
                self._typing_row.destroy()
            except Exception:
                pass
            self._typing_row = None
        # Keep the rendered conversation while hidden.  It is capped at
        # CHAT_HISTORY_MESSAGES, so reopening is instant instead of rebuilding
        # every bubble and decoding sticker frames again.
        self._pending_text = ""
        self._busy = False
        try:
            self.send_btn.configure(state="normal", text="发送")
        except Exception:
            pass
        try:
            self.win.attributes("-topmost", False)
        except Exception:
            pass
        self.win.withdraw()
        if self.session_log is not None:
            self.session_log.close()
            self.session_log = None

    def begin_session(self) -> None:
        """Called only when the user explicitly opens the chat window."""
        if self.session_log is not None:
            return
        try:
            self.session_log = ChatSessionLog()
        except Exception:
            self.session_log = None
            return
        try:
            if not self.app.history.recent(CHAT_HISTORY_MESSAGES):
                self._log_message("pet", "嗨~我是大肥鱼，你的桌面宠物！")
        except Exception:
            pass

    def _log_message(self, who: str, text: str) -> None:
        if self.session_log is not None:
            self.session_log.append(who, text)

    def _set_topmost(self, value: bool) -> None:
        try:
            self.win.attributes("-topmost", bool(value))
        except Exception:
            pass

    @property
    def visible(self) -> bool:
        try:
            return bool(self.win.winfo_exists()) and self.win.state() != "withdrawn"
        except Exception:
            return False

    def _render_history(self, scroll_to_end: bool = True) -> None:
        self._last_pet_row = None
        self._voice_row = None
        self._last_message_has_image = False
        self._last_sticker_path = ""
        for child in self.messages.winfo_children():
            try:
                child.destroy()
            except Exception:
                pass
        # Drop legacy empty/avatar-only entries and image-only entries whose
        # sticker file has since been removed. Only check file existence here;
        # decoding every historic GIF on every open is both slow and memory
        # heavy (especially while a local model is loaded).
        kept = []
        for entry in self.app.history.messages:
            try:
                text = str(entry.get("text", "") or "").strip()
                image = str(entry.get("image", "") or "")
            except Exception:
                continue
            if text:
                kept.append(entry)
            elif image and Path(image).is_file():
                kept.append(entry)
        if len(kept) != len(self.app.history.messages):
            self.app.history.messages = kept
            self.app.history._dirty = True
            try:
                self.app.history.save()
            except Exception:
                pass
        rows = self.app.history.recent(CHAT_HISTORY_MESSAGES)
        appended = 0
        for m in rows:
            try:
                row = self._append(
                    "pet" if m.get("role") in ("pet", "assistant") else "user",
                    m.get("text", ""), record=False, entry=m,
                    image_path=m.get("image"))
                if row is not None:
                    appended += 1
            except Exception:
                self.app._log("chat history row failed:\n" + traceback.format_exc())
        if appended == 0:
            self._append("pet", "嗨~我是大肥鱼，你的桌面宠物！", record=False,
                         auto_scroll=False)
        if scroll_to_end:
            self._scroll_to_end()

    # -------------------------------------------------------------- messages
    def _load_chat_image_clip(self, path) -> _ChatImageClip | None:
        """Load a chat sticker, including every frame of animated files."""
        try:
            p = Path(str(path))
            if not p.is_file():
                return None
            stat = p.stat()
            limit = self._s(190)
            key = os.path.normcase(os.path.abspath(str(p))) + f"|{limit}"
            cached = self._chat_image_cache.get(key)
            if cached and cached[0] == stat.st_mtime_ns and cached[1] == stat.st_size:
                return cached[2]
            photos: list[ImageTk.PhotoImage] = []
            durations: list[float] = []
            with Image.open(p) as source:
                try:
                    count = int(getattr(source, "n_frames", 1) or 1)
                except Exception:
                    count = 1
                for index in range(max(1, count)):
                    try:
                        source.seek(index)
                    except Exception:
                        break
                    image = source.convert("RGBA")
                    image.thumbnail((limit, limit), Image.LANCZOS)
                    photos.append(ImageTk.PhotoImage(image))
                    delay = float(source.info.get("duration", 0) or 0) / 1000.0
                    durations.append(min(0.5, max(0.04, delay or 0.08)))
            if not photos:
                return None
            clip = _ChatImageClip(photos, durations)
            self._chat_image_cache[key] = (stat.st_mtime_ns, stat.st_size, clip)
            return clip
        except Exception:
            return None

    def _load_chat_image(self, path) -> ImageTk.PhotoImage | None:
        """Backwards-compatible single-frame wrapper."""
        clip = self._load_chat_image_clip(path)
        return clip.photo if clip is not None else None

    def sticker_space_available(self) -> bool:
        """A pet sticker must not directly follow another image message."""
        return not self._last_message_has_image

    def last_sticker_path(self) -> str:
        return self._last_sticker_path

    def _append(self, who: str, text: str, record: bool = True,
                entry: dict | None = None,
                image_path=None, auto_scroll: bool = True) -> MessageRow | None:
        can_delete = bool(record or entry is not None)
        image_clip = self._load_chat_image_clip(image_path) if image_path else None
        # Never create an avatar-only row: a pet message needs text or a
        # decodable image.
        if not str(text or "").strip() and image_clip is None:
            return None
        row = MessageRow(self.messages, who, text, self._avatar_img,
                         on_replay=self.replay_voice if who == "pet" else None,
                         on_delete=self._delete_message if can_delete else None,
                         scale=self._ui_scale,
                         image_photo=image_clip.photo if image_clip else None,
                         image_frames=image_clip.photos if image_clip else None,
                         image_durations=image_clip.durations if image_clip else None)
        row.history_entry = entry
        row.set_on_page_change(lambda: self.scroll_to_row(row))
        row.pack(fill="x", pady=3, padx=2)
        if who == "pet" and image_clip is None:
            self._last_pet_row = row
        self._last_message_has_image = image_clip is not None
        if image_clip is not None and who == "pet":
            self._last_sticker_path = os.path.normcase(
                os.path.abspath(str(image_path)))
        if record:
            row.history_entry = self.app.history.append(
                who, text, image=str(image_path or ""))
            self.app.history.save()
            self._log_message(
                who, text if str(text or "").strip()
                else f"[表情] {Path(str(image_path)).name if image_path else ''}")
        if auto_scroll:
            self.after_scroll()
        return row

    def _scroll_anchor(self, deleted_row=None) -> dict:
        """Remember the visible row and offset before rebuilding history."""
        try:
            self.canvas.update_idletasks()
            view = self.canvas.yview()
            top = float(self.canvas.canvasy(0))
            viewport = max(1, self.canvas.winfo_height())
            bottom = top + viewport
            at_bottom = bool(view[1] >= 0.999)
            anchor = None
            anchor_y = 0
            for child in self.messages.winfo_children():
                if not isinstance(child, MessageRow) or child is deleted_row:
                    continue
                y = float(child.winfo_y())
                if y + child.winfo_height() < top or y > bottom:
                    continue
                if anchor is None or y < anchor_y:
                    anchor = child
                    anchor_y = y
            return {
                "entry": getattr(anchor, "history_entry", None),
                "offset": anchor_y - top,
                "at_bottom": at_bottom,
                "fraction": float(view[0]),
            }
        except Exception:
            return {"entry": None, "offset": 0.0, "at_bottom": False,
                    "fraction": 0.0}

    def _restore_scroll_anchor(self, info: dict) -> None:
        """Restore the pre-delete viewport instead of jumping to the bottom."""
        if not info:
            return
        try:
            self.canvas.update_idletasks()
            self._on_messages_configure()
            self.canvas.update_idletasks()
            if info.get("at_bottom"):
                self._scroll_to_end()
                return
            entry = info.get("entry")
            target = None
            if entry is not None:
                for child in self.messages.winfo_children():
                    if isinstance(child, MessageRow) and child.history_entry is entry:
                        target = child
                        break
            if target is not None:
                total = max(1, self.messages.winfo_height())
                y = max(0.0, float(target.winfo_y()) - float(info.get("offset", 0.0)))
                self.canvas.yview_moveto(max(0.0, min(1.0, y / total)))
            else:
                self.canvas.yview_moveto(
                    max(0.0, min(1.0, float(info.get("fraction", 0.0)))))
        except Exception:
            pass

    def _delete_message(self, row) -> None:
        """Remove one history bubble and rebuild the visible conversation.

        Tk must not destroy the bubble while its own context menu is still
        handling the command, so the rebuild is deferred to the next idle
        cycle.  Rebuilding (instead of only destroying one row) also avoids
        leaving the message canvas empty/stale after deleting old history.
        """
        anchor = self._scroll_anchor(row)
        entry = getattr(row, "history_entry", None)
        if getattr(self, "_last_pet_row", None) is row:
            self._last_pet_row = None
        if getattr(self, "_voice_row", None) is row:
            self._voice_row = None
        if entry is not None:
            try:
                if self.app.history.remove(entry):
                    self.app.history.save()
            except Exception:
                pass
        if getattr(self, "_busy", False):
            # Do not rebuild while a reply is streaming; just drop this row.
            try:
                row.destroy()
            except Exception:
                pass
            self._restore_scroll_anchor(anchor)
            return

        def rebuild() -> None:
            try:
                self._render_history(scroll_to_end=False)
                self._restore_scroll_anchor(anchor)
            except Exception:
                try:
                    row.destroy()
                except Exception:
                    pass
                self._restore_scroll_anchor(anchor)

        try:
            self.win.after_idle(rebuild)
        except Exception:
            rebuild()

    def after_scroll(self) -> None:
        self.win.after_idle(self._scroll_to_end)

    def scroll_to_row(self, row: MessageRow) -> None:
        def apply() -> None:
            try:
                self.canvas.update_idletasks()
                self._on_messages_configure()
                total = max(1, self.messages.winfo_height())
                y = max(0, row.winfo_y() - 8)
                self.canvas.yview_moveto(min(1.0, y / total))
            except Exception:
                pass

        try:
            self.win.after(35, apply)
        except Exception:
            apply()

    def set_status(self, text: str) -> None:
        # The reference layout keeps a fixed profile header and no dynamic
        # network status line.
        return

    def refresh_status(self) -> None:
        self._update_placeholder()

    def replay_voice(self, text: str, row: MessageRow | None = None) -> None:
        if row is None:
            self.app.speak_text(text)
            return
        if self._voice_row is row:
            self.app.stop_speech()
            self._voice_row = None
            self._voice_token = None
            if self._voice_poll_job is not None:
                try:
                    self.win.after_cancel(self._voice_poll_job)
                except Exception:
                    pass
                self._voice_poll_job = None
            row.set_listen_state(False)
            return
        self._start_voice(text, row)

    def speak_reply(self, text: str) -> None:
        """Auto-play a new pet reply and mirror its state on its listen button."""
        row = self._last_pet_row
        try:
            exists = row is not None and row.winfo_exists()
        except Exception:
            exists = False
        if not exists:
            self.app.speak_text(
                text,
                on_done=lambda: self.app.post(self._schedule_mic_resume),
            )
            return
        self._start_voice(text, row)

    def _start_voice(self, text: str, row: MessageRow) -> None:
        if self._voice_row is not None and self._voice_row is not row:
            try:
                self._voice_row.set_listen_state(False)
            except Exception:
                pass
        if self._voice_poll_job is not None:
            try:
                self.win.after_cancel(self._voice_poll_job)
            except Exception:
                pass
            self._voice_poll_job = None
        self.app.stop_speech()
        token = object()
        self._voice_row = row
        self._voice_token = token
        row.set_listen_state(True)
        self._voice_poll_job = self.win.after(
            150, lambda: self._poll_voice(row, token))
        try:
            self.app.speak_text(
                text, on_done=lambda: self._voice_finished(row, token))
        except Exception:
            self._voice_finished(row, token)

    def _poll_voice(self, row: MessageRow, token) -> None:
        self._voice_poll_job = None
        if self._voice_row is not row or self._voice_token is not token:
            return
        try:
            speaking = bool(self.app.voice.is_speaking)
        except Exception:
            speaking = False
        if speaking:
            self._voice_poll_job = self.win.after(
                150, lambda: self._poll_voice(row, token))
        else:
            self._voice_finished(row, token)

    def _voice_finished(self, row: MessageRow, token) -> None:
        def apply() -> None:
            if self._voice_row is not row or self._voice_token is not token:
                return
            self._voice_row = None
            self._voice_token = None
            try:
                if row.winfo_exists():
                    row.set_listen_state(False)
            except Exception:
                pass
            self._schedule_mic_resume()
        try:
            if self.win.winfo_exists():
                self.win.after(0, apply)
            else:
                apply()
        except Exception:
            apply()

    def post_meme(self, path, text: str = "") -> None:
        """Add a local sticker image to the chat and its persistent history."""
        try:
            self.win.deiconify()
            self.win.lift()
        except Exception:
            pass
        self._append("pet", text, record=True, image_path=path)
        self.after_scroll()

    def post_learning(self, text: str) -> None:
        self.win.deiconify()
        self.win.lift()
        self._append("pet", text, record=True)
        self.speak_reply(text)
        self.after_scroll()

    def post_pet(self, text: str) -> None:
        """Append a pet message generated outside the normal stream."""
        if not str(text or "").strip():
            return
        self._append("pet", text, record=True)
        self.after_scroll()

    def _update_counter(self, _event=None) -> None:
        self._update_placeholder()

    def document_summary_done(self, summary: str, error: str | None = None) -> None:
        try:
            if not self.win.winfo_exists():
                return
        except Exception:
            return
        self._stop_typing()
        row = self._typing_row
        if error:
            final_text = "呜…" + str(error)
            if row is not None:
                row.set_text(final_text)
            self._log_message("pet", final_text)
        else:
            summary = str(summary or "").strip()
            pages = split_summary_pages(summary)
            if row is not None:
                row.set_pages(pages)
            self._log_message("pet", summary)
            if summary:
                # Document and screenshot summaries are generated outside the
                # normal streaming path; read them aloud explicitly.
                self.speak_reply(summary)
        self._typing_row = None
        self._pending_text = ""
        self._busy = False
        try:
            self.send_btn.configure(state="normal", text="发送")
        except Exception:
            pass
        if row is not None and not error:
            self.scroll_to_row(row)
        else:
            self.after_scroll()
        self.refresh_status()

    def _on_return(self, event):
        if event.state & 0x0004:  # Ctrl: insert a newline
            return None
        self.send()
        return "break"

    # ---------------------------------------------------------------- actions
    def _quick(self, kind: str) -> None:
        line = self.app.quick_action(kind)
        if line:
            self._append("pet", line, record=True)
            self.speak_reply(line)

    # ------------------------------------------------------------- microphone
    def _start_mic_watch(self) -> None:
        self._stop_mic_watch()
        self._mic_probe_generation += 1
        self._apply_mic_availability(False)
        self._probe_mic_service()

    def _stop_mic_watch(self) -> None:
        self._mic_probe_generation += 1
        if self._mic_probe_job is not None:
            try:
                self.win.after_cancel(self._mic_probe_job)
            except Exception:
                pass
            self._mic_probe_job = None

    def _probe_mic_service(self) -> None:
        self._mic_probe_job = None
        if self._mic_probe_busy:
            return
        try:
            if not self.win.winfo_exists() or not self.visible:
                return
        except Exception:
            return
        self._mic_probe_busy = True
        generation = self._mic_probe_generation

        def worker() -> None:
            available = False
            try:
                available = funasr_service_available(0.35)
            finally:
                try:
                    self.app.post(
                        lambda: self._mic_probe_done(generation, available))
                except Exception:
                    pass

        threading.Thread(target=worker, daemon=True).start()

    def _mic_probe_done(self, generation: int, available: bool) -> None:
        self._mic_probe_busy = False
        if generation != self._mic_probe_generation:
            # A newer open/close cycle started while this probe was running.
            if self.visible and self._mic_probe_job is None:
                self._probe_mic_service()
            return
        try:
            if not self.win.winfo_exists():
                return
        except Exception:
            return
        self._apply_mic_availability(bool(available))
        if self.visible:
            try:
                self._mic_probe_job = self.win.after(2500, self._probe_mic_service)
            except Exception:
                self._mic_probe_job = None

    def _apply_mic_availability(self, available: bool) -> None:
        available = bool(available)
        self._mic_available = available
        try:
            shown = bool(self.mic_btn.winfo_manager())
            if available:
                if not shown:
                    self.mic_btn.pack(side="right", padx=self._s(4))
            else:
                if self._mic_active or self._speech_input is not None:
                    self._finish_mic("service")
                if shown:
                    self.mic_btn.pack_forget()
        except Exception:
            pass

    def _toggle_mic(self) -> None:
        if self._mic_active:
            self._finish_mic("user")
        else:
            self._start_mic()

    def _start_mic(self) -> None:
        self._cancel_mic_resume()
        self._mic_resume_after_reply = False
        try:
            current = self.input.get("1.0", "end-1c").strip()
        except Exception:
            current = ""
        self._mic_base = current
        self._mic_committed = current
        self._mic_partial = ""
        self._mic_partial_target = ""
        if self._mic_char_job is not None:
            try:
                self.win.after_cancel(self._mic_char_job)
            except Exception:
                pass
            self._mic_char_job = None
        self._mic_active = True
        self._mic_last_state = "starting"
        self._set_mic_style(True)
        try:
            self.input.configure(state="disabled")
        except Exception:
            pass
        self._set_hint("正在开启麦克风...", theme.DANGER)
        try:
            self.app._log("voice input: start")
        except Exception:
            pass
        if not self._mic_available:
            self._set_hint("请先启动 FunASR 语音识别服务", theme.DANGER)
            self._probe_mic_service()
            return
        speech_kwargs = dict(
            on_partial=lambda text: self._mic_post(
                lambda: self._mic_apply_text(text, False)),
            on_final=lambda text: self._mic_post(
                lambda: self._mic_apply_text(text, True)),
            on_state=lambda state: self._mic_post(
                lambda: self._mic_state_changed(state)),
            on_error=lambda message: self._mic_post(
                lambda: self._mic_error(message)))
        self._speech_input = FunASRSpeechInput(**speech_kwargs)
        self.app._log("voice input: FunASR service")
        if not self._speech_input.start():
            self._finish_mic("error")
        if self._mic_poll_job is None:
            self._mic_poll_job = self.win.after(80, self._mic_poll)

    def _mic_post(self, callback) -> None:
        # Tk is not safe to call from the PowerShell reader thread. Queue the
        # update and let the main thread drain it.
        try:
            self._mic_queue.put(callback)
        except Exception:
            pass

    def _mic_poll(self) -> None:
        self._mic_poll_job = None
        while True:
            try:
                callback = self._mic_queue.get_nowait()
            except queue.Empty:
                break
            try:
                callback()
            except Exception:
                traceback.print_exc()
        if self._mic_active or self._speech_input is not None:
            try:
                self._mic_poll_job = self.win.after(80, self._mic_poll)
            except Exception:
                self._mic_poll_job = None

    def _mic_joined(self) -> str:
        pieces = [p for p in (self._mic_committed, self._mic_partial) if p]
        return " ".join(pieces)

    def _mic_render(self) -> None:
        text = self._mic_joined()
        try:
            self.input.configure(state="normal")
            self.input.delete("1.0", "end")
            if text:
                self.input.insert("1.0", text)
            self.input.configure(state="disabled")
            self.input.see("end")
        except Exception:
            pass
        self._update_placeholder()
        try:
            self._update_counter()
        except Exception:
            pass

    def _mic_apply_text(self, text: str, final: bool) -> None:
        if not self._mic_active:
            return
        text = (text or "").strip()
        if not text:
            return
        if final:
            self._mic_cancel_char_animation()
            self._mic_partial_target = ""
            self._mic_committed = " ".join(
                p for p in (self._mic_committed, text) if p)
            self._mic_partial = ""
        else:
            # HYP is a whole-segment snapshot. Reveal the new characters
            # progressively instead of replacing the input in one jump.
            self._mic_partial_target = text
            self._start_char_animation()
            return
        self._mic_last_state = "text"
        self._mic_render()
        self._set_hint("正在识别…", theme.ACCENT_DEEP)

    def _mic_cancel_char_animation(self) -> None:
        if self._mic_char_job is not None:
            try:
                self.win.after_cancel(self._mic_char_job)
            except Exception:
                pass
            self._mic_char_job = None

    def _start_char_animation(self) -> None:
        if self._mic_char_job is None:
            self._mic_char_job = self.win.after(8, self._mic_char_tick)

    def _mic_char_tick(self) -> None:
        self._mic_char_job = None
        if not self._mic_active:
            return
        target = self._mic_partial_target
        shown = self._mic_partial
        if not target:
            return
        # FunASR may revise the sentence, so keep the common prefix and retype
        # the changed tail; otherwise append one character at a time.
        common = 0
        limit = min(len(shown), len(target))
        while common < limit and shown[common] == target[common]:
            common += 1
        if common < len(shown):
            shown = shown[:common]
        if len(shown) < len(target):
            shown = target[:len(shown) + 1]
        self._mic_partial = shown
        self._mic_last_state = "text"
        self._mic_render()
        self._set_hint("正在识别…", theme.ACCENT_DEEP)
        if len(shown) < len(target):
            self._mic_char_job = self.win.after(24, self._mic_char_tick)

    def _mic_state_changed(self, state: str) -> None:
        if not self._mic_active:
            return
        self._mic_last_state = state
        if state == "ready":
            self._set_hint("麦克风已开启，点击语音按钮结束", theme.ACCENT_DEEP)
            try:
                self.app._log("voice input: microphone ready")
            except Exception:
                pass
        elif state == "speech":
            self._set_hint("正在听…", theme.ACCENT_DEEP)
        elif state in ("silence", "timeout", "closed", "error"):
            self._finish_mic(state)

    def _mic_error(self, message: str) -> None:
        if not self._mic_active:
            return
        try:
            self.app._log(f"voice input error: {message}")
        except Exception:
            pass
        try:
            self._set_hint(str(message)[:80] or "麦克风启动失败", theme.DANGER)
        except Exception:
            pass
        self._finish_mic("error")

    def _set_mic_style(self, active: bool) -> None:
        try:
            if active:
                self.mic_btn.configure(
                    bg=theme.ACCENT_DEEP, fg="#FFFFFF",
                    activebackground=theme.ACCENT, activeforeground="#FFFFFF",
                    relief="flat", bd=0, font=self._f(9, bold=True),
                    padx=self._s(18))
                self.input_box.configure(
                    highlightbackground=theme.ACCENT_DEEP,
                    highlightcolor=theme.ACCENT_DEEP)
            else:
                self.mic_btn.configure(
                    bg=CHAT_CARD, fg=CHAT_TEXT,
                    activebackground="#F5F5F5", activeforeground=CHAT_TEXT,
                    relief="solid", bd=1, font=self._f(9),
                    padx=self._s(10))
                self.input_box.configure(
                    highlightbackground=CHAT_BORDER,
                    highlightcolor=CHAT_BORDER)
        except Exception:
            pass

    def _cancel_mic_resume(self) -> None:
        job = getattr(self, "_mic_resume_job", None)
        if job is not None:
            try:
                self.win.after_cancel(job)
            except Exception:
                pass
            self._mic_resume_job = None

    def _schedule_mic_resume(self) -> None:
        """Reopen the mic one second after the pet finishes speaking."""
        if not self._mic_resume_after_reply or self._mic_active:
            return
        self._cancel_mic_resume()
        try:
            self._mic_resume_job = self.win.after(1000, self._resume_mic_after_reply)
        except Exception:
            self._mic_resume_job = None

    def _resume_mic_after_reply(self) -> None:
        self._mic_resume_job = None
        if not self._mic_resume_after_reply:
            return
        self._mic_resume_after_reply = False
        if self._mic_active or not self._mic_available:
            return
        try:
            if not self.win.winfo_exists() or not self.visible:
                return
        except Exception:
            return
        self._start_mic()

    def _finish_mic(self, reason: str = "user") -> None:
        if not self._mic_active and self._speech_input is None:
            return
        if reason != "send":
            self._mic_resume_after_reply = False
            self._cancel_mic_resume()
        self._mic_active = False
        speech = self._speech_input
        self._speech_input = None
        if speech is not None:
            try:
                speech.stop()
            except Exception:
                pass
        self._mic_cancel_char_animation()
        if self._mic_partial_target:
            self._mic_partial = self._mic_partial_target
            self._mic_partial_target = ""
        if self._mic_partial:
            self._mic_committed = " ".join(
                p for p in (self._mic_committed, self._mic_partial) if p)
        self._mic_partial = ""
        try:
            self.input.configure(state="normal")
            self.input.delete("1.0", "end")
            if self._mic_committed:
                self.input.insert("1.0", self._mic_committed)
            self.input.focus_set()
        except Exception:
            pass
        self._set_mic_style(False)
        self._update_placeholder()
        try:
            self._update_counter()
        except Exception:
            pass
        if reason == "silence":
            self._set_hint("没有检测到语音，麦克风已自动关闭。")
        elif reason == "timeout":
            self._set_hint("语音输入已达最大时长，麦克风已关闭。")
        elif reason == "service":
            self._set_hint("FunASR 服务已停止，语音输入已关闭。", theme.DANGER)
        elif reason == "error":
            self._set_hint("麦克风不可用，请检查默认录音设备。", theme.DANGER)
        elif reason == "send":
            self._set_hint("语音输入已结束。")
        else:
            self._set_hint("语音输入已结束，可继续编辑后发送。")
        try:
            self.app._log(f"voice input: finish reason={reason}")
        except Exception:
            pass

    def send(self) -> None:
        if self._busy:
            return
        # A message sent while dictating temporarily closes the microphone.
        # It is reopened one second after the pet's spoken reply finishes.
        was_dictating = self._mic_active
        if was_dictating:
            self._mic_resume_after_reply = True
        else:
            self._mic_resume_after_reply = False
        self._cancel_mic_resume()
        if was_dictating:
            self._finish_mic("send")
        doc = self._document
        text = self.input.get("1.0", "end-1c").strip()
        if doc is not None and not doc.get("ready"):
            self._set_hint("文档读取中，请稍候…" if not doc.get("error") else
                           "文档读取失败，请移除后重试")
            if was_dictating:
                self._mic_resume_after_reply = False
                self._start_mic()
            return
        shot = self._screenshot
        if doc is None and shot is None and not text:
            if was_dictating:
                self._mic_resume_after_reply = False
                self._start_mic()
            return
        if len(text) > MAX_INPUT_CHARS:
            text = text[:MAX_INPUT_CHARS]
        if shot is not None:
            instruction = text or "请详细查看这张截图，提取其中的文字、图标、图表和关键数据，并用中文解释。"
            shot_path = str(shot.get("path") or "")
            shot_name = str(shot.get("name") or "截图")
            self.input.delete("1.0", "end")
            self._screenshot = None
            self._render_screenshot()
            self._update_placeholder()
            self._set_hint("Enter 发送，Ctrl+Enter 换行")
            shot_label = str(shot.get("label") or "截图")
            title = "图片解析" if shot_label == "图片" else "截图学习"
            self._append("user", f"【{title}】{shot_name}\n{instruction}", record=True)
            self._busy = True
            self.send_btn.configure(state="disabled", text="…")
            self._typing_row = self._append("pet", "·", record=False)
            self._start_typing()
            self._vision_pending_path = shot_path
            self.app.request_vision_analysis(instruction, shot_path, self)
            return
        if doc is not None:
            instruction = text or "请总结这份文档的核心内容、关键结论和重要信息。"
            doc_name = str(doc.get("name") or "文档")
            self.input.delete("1.0", "end")
            self._document = None
            self._render_attachment()
            self._update_placeholder()
            self._set_hint("Enter 发送，Ctrl+Enter 换行")
            doc_label = str(doc.get("label") or "文档")
            title = "PDF解析" if doc_label == "PDF" else "文档学习"
            self._append("user", f"【{title}】{doc_name}\n{instruction}", record=True)
            self._busy = True
            self.send_btn.configure(state="disabled", text="…")
            self._typing_row = self._append("pet", "·", record=False)
            self._start_typing()
            self.app.request_document_summary(instruction, doc, self)
            return
        self.input.delete("1.0", "end")
        self._update_placeholder()
        self._append("user", text, record=True)
        self._busy = True
        self.send_btn.configure(state="disabled", text="…")
        self._typing_row = self._append("pet", "·", record=False)
        self._start_typing()
        self.app.request_chat(text, self)

    def _start_typing(self) -> None:
        self._stop_typing()
        self._typing_dots = 1

        def tick():
            if not self._typing_row:
                return
            self._typing_dots = (self._typing_dots + 1) % 4
            self._typing_row.set_text("·" * max(1, self._typing_dots))
            self._typing_job = self.win.after(420, tick)

        self._typing_job = self.win.after(420, tick)

    def _stop_typing(self) -> None:
        if self._typing_job:
            try:
                self.win.after_cancel(self._typing_job)
            except Exception:
                pass
            self._typing_job = None

    # streaming callbacks (always called through app.post on the UI thread)
    def stream_update(self, text: str) -> None:
        if self._typing_row is None:
            return
        self._stop_typing()
        now = time.time()
        if now - self._stream_last > 0.05 or len(text) - len(self._pending_text) > 12:
            self._stream_last = now
            self._pending_text = text
            self._typing_row.set_text(text)
            self.after_scroll()

    def stream_done(self, text: str, error: str | None = None) -> None:
        self._stop_typing()
        final_text = text or "（吐了个泡泡）"
        if error:
            final_text = "呜…" + error
        if self._typing_row is not None:
            self._typing_row.set_text(final_text)
        self._log_message("pet", final_text)
        self._typing_row = None
        self._pending_text = ""
        self._busy = False
        self.send_btn.configure(state="normal", text="发送")
        self.after_scroll()
        self.refresh_status()
        if error and self._mic_resume_after_reply:
            # No spoken reply will follow an error; restore dictation after
            # the same short grace period.
            self._schedule_mic_resume()
