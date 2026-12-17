"""WeChat reply panel: read the selected chat, draft replies and fill/send.

v2.0 起本窗口与聊天窗、设置窗、右键菜单共用设计稿的浅色体系：
颜色全部来自 :mod:`app.theme_light` 的 token，按钮/开关/徽标/卡片/字体
来自 :mod:`app.ui_kit`，本文件只负责布局与交互，不再写死颜色。
唯一保留深色蒙版的是全屏「选择微信窗口」遮罩
(:class:`WeChatSelectionOverlay`)：蒙版用 ``theme.OVERLAY_MASK``，
候选窗口高亮用 ``theme.ACCENT``。
"""
from __future__ import annotations

import threading
import time
import traceback
import tkinter as tk
from dataclasses import dataclass, field
from tkinter import messagebox

from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageGrab, ImageTk

from . import ui_kit, wechat
from .theme_light import LightTheme

# 设计 token（app/theme_light.py）与统一组件（app/ui_kit.py）。
theme = LightTheme()

PREFIX_SEND = "[大肥鱼代回] "
PREFIX_FILL = "[大肥鱼代笔] "
MAX_SESSIONS = 10
VISIBLE_TABS = 5
HINT_PLACEHOLDER = "也可以自己写一句…"
CANDIDATE_WRAP = 430


@dataclass
class Session:
    contact: str
    window: wechat.WindowInfo
    messages: list[tuple[str, str]] = field(default_factory=list)
    message_times: list[str] = field(default_factory=list)
    message_senders: list[str] = field(default_factory=list)
    is_group: bool = False
    seen: set[str] = field(default_factory=set)
    candidates: list[dict] = field(default_factory=list)
    signature: str = ""
    image_hash: str = ""
    generating: bool = False
    last_sent_count: int = 0


def _tint(widget, color: str) -> None:
    """给页签内部控件换底色（Badge 走 set_surface，其余走 configure bg）。"""
    try:
        if isinstance(widget, ui_kit.Badge):
            widget.set_surface(color)
        else:
            widget.configure(bg=color)
    except Exception:
        pass


class _CandidateCard(tk.Frame):
    """候选回复卡片：``ui_kit.card`` 的白底 + 1px 边框风格。

    设计稿 ``.cand``：白底、1px 边框、hover 主色边、选中主色浅底 +
    主色文字。Tk 的 ``tk.Button`` 不支持多行换行 + 自绘边框，因此这里用
    ``Frame + Label`` 组合（多行候选文案需要 wraplength）。
    """

    def __init__(self, master, text: str, command, wraplength: int = CANDIDATE_WRAP):
        super().__init__(master, bg=theme.PANEL, bd=0, highlightthickness=1,
                         highlightbackground=theme.BORDER,
                         highlightcolor=theme.BORDER, cursor="hand2")
        self._command = command
        self._selected = False
        self.label = tk.Label(self, text=text, bg=theme.PANEL, fg=theme.TEXT,
                              font=ui_kit.font("body"), anchor="w",
                              justify="left", wraplength=wraplength,
                              cursor="hand2", padx=10, pady=8)
        self.label.pack(fill="x")
        for widget in (self, self.label):
            widget.bind("<Button-1>", self._on_click)
            widget.bind("<Enter>", self._on_enter)
            widget.bind("<Leave>", self._on_leave)

    # ------------------------------------------------------------ helpers
    def text(self) -> str:
        return str(self.label.cget("text"))

    def set_selected(self, selected: bool) -> None:
        self._selected = bool(selected)
        if self._selected:
            bg, fg, border = theme.ACCENT_SOFT, theme.ACCENT, theme.ACCENT
        else:
            bg, fg, border = theme.PANEL, theme.TEXT, theme.BORDER
        self.configure(bg=bg, highlightbackground=border, highlightcolor=border)
        self.label.configure(bg=bg, fg=fg)

    # --------------------------------------------------------- interaction
    def _on_click(self, _event=None) -> None:
        if callable(self._command):
            try:
                self._command()
            except Exception:
                pass

    def _on_enter(self, _event=None) -> None:
        try:
            self.configure(highlightbackground=theme.ACCENT)
        except Exception:
            pass

    def _on_leave(self, _event=None) -> None:
        try:
            border = theme.ACCENT if self._selected else theme.BORDER
            self.configure(highlightbackground=border)
        except Exception:
            pass


class WeChatSelectionOverlay:
    """Dim the desktop, highlight WeChat windows and wait for a click.

    这是唯一保留深色蒙版的窗口：桌面压暗 + ``OVERLAY_MASK`` 深色底 +
    ``ACCENT`` 高亮候选窗口，提示文字用 ``OVERLAY_TEXT``。
    """

    def __init__(self, root, windows, on_pick, on_cancel) -> None:
        self.root = root
        self.windows = list(windows)
        self.on_pick = on_pick
        self.on_cancel = on_cancel
        self.vx = int(wechat.user32.GetSystemMetrics(76))
        self.vy = int(wechat.user32.GetSystemMetrics(77))
        self.vw = int(wechat.user32.GetSystemMetrics(78))
        self.vh = int(wechat.user32.GetSystemMetrics(79))
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.geometry(f"{self.vw}x{self.vh}+{self.vx}+{self.vy}")
        self.win.configure(bg=theme.OVERLAY_MASK)
        self.win.bind("<Button-1>", self._click)
        self.win.bind("<Escape>", lambda _e: self.cancel())
        self.photo = None
        try:
            image = self._compose()
            self.photo = ImageTk.PhotoImage(image)
            tk.Label(self.win, image=self.photo, bd=0,
                     highlightthickness=0).pack(fill="both", expand=True)
        except Exception:
            self.photo = None
            tk.Label(self.win, text="点击要接管的微信窗口\nEsc 取消",
                     bg=theme.OVERLAY_MASK, fg=theme.OVERLAY_TEXT,
                     font=ui_kit.font("h1", bold=True)).pack(
                         fill="both", expand=True)
        self.win.lift()
        try:
            self.win.focus_force()
            self.win.grab_set()
        except Exception:
            pass

    def _compose(self) -> Image.Image:
        screen = ImageGrab.grab(all_screens=True).convert("RGB")
        dim = ImageEnhance.Brightness(screen).enhance(0.28)
        draw = ImageDraw.Draw(dim)
        try:
            font = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 22)
            small = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 15)
        except Exception:
            font = small = None
        for window in self.windows:
            left, top, right, bottom = window.rect
            x1, y1 = left - self.vx, top - self.vy
            x2, y2 = right - self.vx, bottom - self.vy
            source = wechat.capture(window)
            if source is not None:
                sx1 = max(0, x1)
                sy1 = max(0, y1)
                sx2 = min(dim.width, x2)
                sy2 = min(dim.height, y2)
                if sx2 > sx1 and sy2 > sy1:
                    dim.paste(source.crop((sx1 - x1, sy1 - y1,
                                           sx2 - x1, sy2 - y1)), (sx1, sy1))
            draw.rectangle((x1, y1, x2, y2), outline=theme.ACCENT, width=4)
            label_y = max(0, y1 - 30)
            draw.rectangle((x1, label_y, min(dim.width, x1 + 420), label_y + 27),
                           fill=theme.OVERLAY_MASK)
            draw.text((x1 + 8, label_y + 4),
                      f"点击接管：{window.title}", fill=theme.OVERLAY_TEXT,
                      font=small)
        draw.rectangle((24, 22, 520, 62), fill=theme.OVERLAY_MASK)
        draw.text((36, 28), "点击要接管的微信窗口 · Esc 取消",
                  fill=theme.OVERLAY_TEXT, font=font)
        return dim

    def _click(self, event) -> None:
        x, y = int(event.x_root), int(event.y_root)
        for window in self.windows:
            left, top, right, bottom = window.rect
            if left <= x <= right and top <= y <= bottom:
                self.close()
                self.on_pick(window)
                return
        try:
            self.win.configure(cursor="X_cursor")
        except Exception:
            pass

    def close(self) -> None:
        try:
            self.win.grab_release()
        except Exception:
            pass
        try:
            self.win.destroy()
        except Exception:
            pass

    def cancel(self) -> None:
        self.close()
        self.on_cancel()


class WeChatPanel:
    def __init__(self, app, headless: bool = False) -> None:
        self.app = app
        self._headless = bool(headless)
        self._status_text = "未接管"
        self._last_sent: dict | None = None
        self.mention_target = ""
        self.win = tk.Toplevel(app.root)
        self.win.title("微信代回")
        # 浅色标题栏 + 页面底色（与聊天窗/设置窗一致）。
        ui_kit.apply_window(self.win)
        self.win.geometry("820x480")
        self.win.minsize(360, 420)
        self.win.withdraw()
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.bound: wechat.WindowInfo | None = None
        self.sessions: list[Session] = []
        self.active: Session | None = None
        self._job = None
        self._watch_job = None
        self._capture_lock = threading.Lock()
        self._capture_running = False
        self._interval = 10
        self._hidden_for_minimize = False
        self._closed = False
        self._overlay = None
        self._build()
        self.win.bind("<Destroy>", self._on_destroy, add="+")

    # ------------------------------------------------------------- UI
    def _build(self) -> None:
        self.win.configure(bg=theme.BG)
        root_frame = tk.Frame(self.win, bg=theme.BG, padx=12, pady=10)
        root_frame.pack(fill="both", expand=True)

        # ---- 标题栏：品牌 mark + 标题 + 状态徽标 + 弱操作按钮 -----------------
        head = ui_kit.card(root_frame, padx=12, pady=9)
        head.pack(fill="x")
        self.mark = tk.Canvas(head, width=22, height=22, bg=theme.PANEL,
                              highlightthickness=0, bd=0)
        ui_kit.rounded_rect(self.mark, 1, 1, 21, 21, theme.RADIUS_SM,
                            fill=theme.ACCENT, outline="")
        self.mark.create_text(11, 11, text="微", fill=theme.ON_ACCENT,
                              font=ui_kit.font("tiny", bold=True))
        self.mark.pack(side="left", padx=(0, 8))
        ui_kit.label(head, "微信回复助手", role="h2", bold=True).pack(
            side="left")
        self.status = ui_kit.Badge(head, "● 未接管", tone="neutral",
                                   bg=theme.PANEL, height=20, padx=10,
                                   font_role="small")
        self.status.pack(side="left", padx=(10, 0))
        self._button(head, "切换窗口", self.choose_window,
                     kind="ghost").pack(side="right")
        self._button(head, "刷新", self.refresh,
                     kind="ghost").pack(side="right", padx=(0, 4))

        # ---- 页签：未选中 PANEL_2 + TEXT，选中 ACCENT_SOFT + ACCENT --------
        self.tabs = tk.Frame(root_frame, bg=theme.BG)
        self.tabs.pack(fill="x", pady=(8, 0))
        self.tabs_menu = tk.Menu(self.win, tearoff=False, bd=0, relief="flat",
                                 bg=theme.PANEL, fg=theme.TEXT,
                                 activebackground=theme.ACCENT_SOFT,
                                 activeforeground=theme.ACCENT,
                                 selectcolor=theme.ACCENT,
                                 font=ui_kit.font("small"))
        self.overflow_btn = self._button(self.tabs, "+更多", self._open_tabs_menu,
                                         kind="ghost", height=26,
                                         font_role="small")

        # ---- 主体：最新消息 4 : 候选回复 6 ----------------------------------
        body = tk.Frame(root_frame, bg=theme.BG)
        body.pack(fill="both", expand=True, pady=(6, 0))
        body.grid_columnconfigure(0, weight=4, uniform="wechat-cols")
        body.grid_columnconfigure(1, weight=6, uniform="wechat-cols")
        body.grid_rowconfigure(0, weight=1)

        left = ui_kit.card(body, padx=12, pady=10)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        left_head = tk.Frame(left, bg=theme.PANEL)
        left_head.pack(fill="x")
        ui_kit.label(left_head, "最新消息", role="tiny", bold=True,
                     fg=theme.ACCENT).pack(side="left")
        self.unread_tag = ui_kit.Badge(left_head, "0 条", tone="neutral",
                                       bg=theme.PANEL, height=18, padx=8)
        self.unread_tag.pack(side="right")
        ui_kit.divider(left, pady=(6, 4))
        text_holder = tk.Frame(left, bg=theme.PANEL)
        text_holder.pack(fill="both", expand=True)
        self.msg_scroll = tk.Scrollbar(left, orient="vertical",
                                       bg=theme.PANEL,
                                       troughcolor=theme.BG_SOFT,
                                       activebackground=theme.LINE_STRONG,
                                       width=8, bd=0, relief="flat",
                                       highlightthickness=0)
        self.messages = tk.Text(text_holder, bg=theme.PANEL, fg=theme.TEXT,
                                insertbackground=theme.ACCENT, wrap="word",
                                font=ui_kit.font("body"), relief="flat", bd=0,
                                padx=2, pady=6, height=10,
                                yscrollcommand=self.msg_scroll.set)
        self.msg_scroll.configure(command=self.messages.yview)
        self.msg_scroll.pack(side="right", fill="y", pady=(2, 0))
        self.messages.pack(side="left", fill="both", expand=True)
        self.messages.configure(state="disabled")
        self.messages.tag_configure("other", foreground=theme.TEXT,
                                    font=ui_kit.font("body"))
        self.messages.tag_configure("self", foreground=theme.MUTED,
                                    font=ui_kit.font("body"))
        self.messages.tag_configure("meta-other", foreground=theme.ACCENT,
                                    font=ui_kit.font("tiny", bold=True))
        self.messages.tag_configure("meta-self", foreground=theme.MUTED,
                                    font=ui_kit.font("tiny", bold=True))

        right = ui_kit.card(body, padx=12, pady=10)
        right.grid(row=0, column=1, sticky="nsew")
        right_head = tk.Frame(right, bg=theme.PANEL)
        right_head.pack(fill="x")
        ui_kit.label(right_head, "候选回复", role="tiny", bold=True,
                     fg=theme.ACCENT).pack(side="left")
        # 标注来源 switch (design wechat-reply-panel.html): off means the
        # reply is sent without the 大肥鱼代回/代笔 prefix.
        self.mark_var = tk.BooleanVar(value=True)
        self.mark_label = ui_kit.label(right_head, "标注来源", role="small",
                                       muted=True, cursor="hand2")
        self.mark_label.pack(side="right", padx=(6, 0))
        self.mark_switch = ui_kit.Switch(right_head, self.mark_var,
                                         command=self._on_mark_toggle,
                                         bg=theme.PANEL)
        self.mark_switch.pack(side="right", padx=(8, 4))
        ui_kit.label(right_head, "一条覆盖全部未读", role="small",
                     muted=True).pack(side="right", padx=(0, 6))
        self.mark_label.bind("<Button-1>", lambda _e: self._toggle_mark())
        self.cand_box = tk.Frame(right, bg=theme.PANEL)
        self.cand_box.pack(fill="both", expand=True, pady=(6, 4))
        self._candidate_index = None
        self._candidate_buttons = []

        # 输入框：白底 + 1px 边框，聚焦时边框变主色（设计稿 .entry）。
        self.entry = tk.Frame(right, bg=theme.PANEL, bd=0, highlightthickness=1,
                              highlightbackground=theme.BORDER,
                              highlightcolor=theme.ACCENT)
        self.entry.pack(fill="x", pady=(2, 6))
        self.custom_pfx = tk.Label(self.entry, text=PREFIX_FILL.strip(),
                                   bg=theme.PANEL, fg=theme.ACCENT,
                                   font=ui_kit.font("tiny", bold=True))
        self.custom_pfx.pack(side="left", padx=(10, 4))
        self.custom = tk.Entry(self.entry, bg=theme.PANEL, fg=theme.TEXT,
                               insertbackground=theme.ACCENT, relief="flat",
                               bd=0, highlightthickness=0,
                               font=ui_kit.font("body"))
        self.custom.pack(side="left", fill="x", expand=True, padx=(0, 10),
                         ipady=7)
        self.custom.insert(0, HINT_PLACEHOLDER)
        self.custom.bind("<FocusIn>", self._clear_placeholder)
        self.custom.bind("<FocusOut>", self._restore_placeholder)

        # 设计稿 .actions 上方有一条浅分割线，操作区与输入区分开。
        ui_kit.divider(right, pady=(2, 6))
        actions = tk.Frame(right, bg=theme.PANEL)
        actions.pack(fill="x")
        ui_kit.label(actions, "填入后自己按回车", role="small",
                     muted=True).pack(side="left")
        # Design marks 填入微信 as the primary action and 直接发送 as the
        # risky one (danger outline), so the two are not visually equal.
        self.send_button = self._button(actions, "直接发送", self.send_selected,
                                        kind="danger")
        self.send_button.pack(side="right")
        self.fill_button = self._button(actions, "填入微信", self.fill_selected,
                                        kind="primary")
        self.fill_button.pack(side="right", padx=(0, 6))

        self.sent_mask = tk.Frame(right, bg=theme.PANEL)
        self.sent_mask.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.sent_label = ui_kit.label(self.sent_mask, "", role="h2",
                                       bold=True, fg=theme.SUCCESS)
        self.sent_label.pack(expand=True)
        self.sent_mask.place_forget()
        self._sent_job = None

    def _button(self, parent, text, command, kind="secondary", **kwargs):
        """统一按钮：颜色/圆角/hover 由 ``ui_kit.Button`` 负责。"""
        return ui_kit.Button(parent, text=text, command=command, kind=kind,
                             **kwargs)

    def _clear_placeholder(self, _event=None):
        try:
            self.entry.configure(highlightbackground=theme.ACCENT)
        except Exception:
            pass
        if self.custom.get() == HINT_PLACEHOLDER:
            self.custom.delete(0, "end")

    def _restore_placeholder(self, _event=None):
        try:
            self.entry.configure(highlightbackground=theme.BORDER)
        except Exception:
            pass
        if not self.custom.get().strip():
            self.custom.insert(0, HINT_PLACEHOLDER)

    # ------------------------------------------------------------- 标注来源
    def _sync_mark_state(self) -> None:
        """Show/hide the [大肥鱼代笔] chip and repaint candidate prefixes."""
        on = bool(self.mark_var.get())
        try:
            if on:
                self.custom_pfx.pack(side="left", padx=(10, 4),
                                     before=self.custom)
            else:
                self.custom_pfx.pack_forget()
        except Exception:
            pass
        if self.active is not None:
            self._render_candidates(self.active)

    def _on_mark_toggle(self) -> None:
        """标注来源开关变化后同步视觉与状态栏（开关组件自己切换变量）。"""
        self._sync_mark_state()
        self._set_status("发送时会带上来源标注" if self.mark_var.get()
                         else "已关闭来源标注")

    def _toggle_mark(self) -> None:
        self.mark_var.set(not bool(self.mark_var.get()))
        self._on_mark_toggle()

    def _prefix_for(self, source: str) -> str:
        if not bool(self.mark_var.get()):
            return ""
        return PREFIX_FILL if source == "manual" else PREFIX_SEND

    # ------------------------------------------------------------- open/select
    def show(self) -> None:
        if self._closed:
            return
        if self.bound is None or wechat.window_state(self.bound) == "closed":
            self.choose_window()
        else:
            self._place_below()
            self.win.deiconify()
            self.win.lift()
            self._schedule(0)

    def choose_window(self) -> None:
        windows = [w for w in wechat.list_windows()
                   if wechat.window_state(w) == "visible"]
        if not windows:
            messagebox.showinfo("没有找到微信",
                                "请先恢复微信窗口，再点击选择。", parent=self.win)
            return
        if len(windows) == 1:
            # Still use the overlay: the user explicitly chooses by clicking.
            pass
        try:
            self._overlay = WeChatSelectionOverlay(
                self.app.root, windows, self._picked_window, self._cancel_select)
            self.win.withdraw()
        except Exception:
            self._fallback_dialog(windows)

    def _picked_window(self, window: wechat.WindowInfo) -> None:
        self._overlay = None
        self.bind_window(window)

    def _cancel_select(self) -> None:
        self._overlay = None
        self.win.withdraw()

    def _fallback_dialog(self, windows: list[wechat.WindowInfo]) -> None:
        dlg = ui_kit.Dialog(self.app.root, "选择要接管的微信", width=560,
                            height=360, bg=theme.BG)
        ui_kit.label(dlg.body,
                     "选择一个微信窗口，后续读取、填入和发送都以它为准。",
                     role="body").pack(fill="x", pady=(0, 8))
        box = tk.Listbox(dlg.body, bg=theme.PANEL, fg=theme.TEXT,
                         selectbackground=theme.ACCENT,
                         selectforeground=theme.ON_ACCENT,
                         font=ui_kit.font("body"), relief="flat", bd=0,
                         highlightthickness=1,
                         highlightbackground=theme.BORDER,
                         highlightcolor=theme.ACCENT,
                         activestyle="none", exportselection=False)
        box.pack(fill="both", expand=True)
        for item in windows:
            box.insert("end", f"{item.title}  ·  PID {item.pid}  ·  {item.path}")
        if windows:
            box.selection_set(0)

        def take() -> None:
            selection = box.curselection()
            if not selection:
                return
            chosen = windows[selection[0]]
            dlg.close()
            self.bind_window(chosen)

        dlg.add_footer_button("接管", take, kind="primary")
        dlg.add_footer_button("取消", dlg.close, kind="secondary")
        dlg.bind("<Return>", lambda _e: take())
        dlg.show()

    def bind_window(self, window: wechat.WindowInfo) -> None:
        self.bound = window
        self.sessions = []
        self.active = None
        self._interval = 10
        if not self._headless:
            self._place_below(window)
            self.win.deiconify()
            self.win.lift()
            try:
                self.win.attributes("-topmost", True)
            except Exception:
                pass
        self._set_status(f"已接管 · {window.title}")
        self._schedule(0)
        self._watch()

    # ------------------------------------------------------------- polling
    def _schedule(self, delay_ms: int | None = None) -> None:
        if self._closed:
            return
        if self._job is not None:
            try:
                self.win.after_cancel(self._job)
            except Exception:
                pass
        delay = self._interval * 1000 if delay_ms is None else max(0, delay_ms)
        try:
            self._job = self.win.after(delay, self._tick)
        except Exception:
            self._job = None

    def _place_below(self, window: wechat.WindowInfo | None = None) -> None:
        window = window or self.bound
        if window is None:
            return
        left, top, right, bottom = window.rect
        width = max(320, right - left)
        height = 480
        x, y = left, bottom + 6
        vx = int(wechat.user32.GetSystemMetrics(76))
        vy = int(wechat.user32.GetSystemMetrics(77))
        vw = int(wechat.user32.GetSystemMetrics(78))
        vh = int(wechat.user32.GetSystemMetrics(79))
        if y + height > vy + vh:
            y = max(vy, top - height - 6)
        x = max(vx, min(x, vx + vw - width))
        try:
            self.win.geometry(f"{width}x{height}+{x}+{y}")
        except Exception:
            pass
        self.win.update_idletasks()

    def _watch(self) -> None:
        """Track minimize/close independently of the OCR backoff."""
        if self._closed or self.bound is None:
            return
        state = wechat.window_state(self.bound)
        if state == "closed":
            self._on_wechat_closed()
            return
        if state in ("minimized", "hidden"):
            if not self._hidden_for_minimize:
                self._hidden_for_minimize = True
                if not self._headless:
                    self.win.withdraw()
            self._set_status("微信窗口已最小化，读取暂停")
        else:
            if self._hidden_for_minimize:
                self._hidden_for_minimize = False
                if not self._headless:
                    self._place_below()
                    self.win.deiconify()
                self._set_status("微信窗口已恢复，继续读取")
            elif not self._headless:
                self._place_below()
        try:
            self._watch_job = self.win.after(1000, self._watch)
        except Exception:
            self._watch_job = None

    def _tick(self) -> None:
        self._job = None
        if self._closed or self.bound is None:
            return
        if self._capture_running:
            self._schedule(1000)
            return
        self._capture_running = True
        threading.Thread(target=self._capture_worker, daemon=True).start()
        self._schedule(self._interval * 1000)

    def _capture_worker(self) -> None:
        try:
            image = wechat.capture(self.bound) if self.bound else None
            if image is None:
                return
            parsed = wechat.parse_screen(image)
            self.app.post(lambda: self._apply_capture(parsed))
        except Exception:
            self.app._log("wechat capture error:\n" + traceback.format_exc())
        finally:
            self._capture_running = False

    def _apply_capture(self, parsed: wechat.ScreenState) -> None:
        if self._closed or self.bound is None:
            return
        contact = parsed.contact or self.bound.title or "微信"
        session = next((s for s in self.sessions if s.contact == contact), None)
        if session is None:
            session = Session(contact=contact, window=self.bound)
            self.sessions.append(session)
            if len(self.sessions) > MAX_SESSIONS:
                self.sessions.pop(0)
        if parsed.is_group:
            session.is_group = True
        self.active = session
        changed = parsed.signature != session.signature
        session.signature = parsed.signature
        if changed:
            self._interval = 10
        else:
            self._interval = 30 if self._interval < 30 else 60
        new_messages = []
        for index, (text, role) in enumerate(parsed.messages):
            key = f"{role}:{text}"
            if key not in session.seen:
                session.seen.add(key)
                session.messages.append((text, role))
                session.message_times.append(time.strftime("%H:%M"))
                sender = ""
                if index < len(parsed.message_senders):
                    sender = str(parsed.message_senders[index] or "")
                session.message_senders.append(sender)
                if role == "other":
                    new_messages.append(text)
        if new_messages:
            self._render_messages(session)
            self._generate(session)
        self._refresh_unread(session)
        self._set_status(f"已接管 · {contact} · {self._interval} 秒轮询")

    def refresh(self) -> None:
        self._interval = 10
        self._schedule(0)

    def _on_wechat_closed(self) -> None:
        self.bound = None
        self.sessions = []
        self.active = None
        self.win.withdraw()
        self._set_status("微信已关闭，等待重新选择")

    # ------------------------------------------------------------- tabs/messages
    @staticmethod
    def _unread_count(session: Session) -> int:
        """Messages received since the last successful send (design badge)."""
        start = max(0, min(len(session.messages),
                           int(session.last_sent_count or 0)))
        return sum(1 for _text, role in session.messages[start:]
                   if role == "other")

    def _open_tabs_menu(self) -> None:
        """「+更多」页签菜单（替代 Menubutton，按钮本身用 ui_kit.Button）。"""
        if not self.sessions[VISIBLE_TABS:]:
            return
        try:
            x = self.overflow_btn.winfo_rootx()
            y = self.overflow_btn.winfo_rooty() + self.overflow_btn.winfo_height()
            self.tabs_menu.tk_popup(x, y)
        finally:
            try:
                self.tabs_menu.grab_release()
            except Exception:
                pass

    def _render_tabs(self) -> None:
        for child in self.tabs.winfo_children():
            if child is not self.overflow_btn:
                child.destroy()
        self.overflow_btn.pack_forget()
        for session in self.sessions[:VISIBLE_TABS]:
            active = session is self.active
            unread = self._unread_count(session)
            surface = theme.ACCENT_SOFT if active else theme.PANEL_2
            ink = theme.ACCENT if active else theme.TEXT
            edge = theme.ACCENT if active else theme.BORDER
            tab = tk.Frame(self.tabs, bg=surface, bd=0, highlightthickness=1,
                           highlightbackground=edge, highlightcolor=edge,
                           cursor="hand2")
            tab.pack(side="left", padx=(0, 6))
            widgets: list = [tab]
            name = tk.Label(tab, text=session.contact, bg=surface, fg=ink,
                            font=ui_kit.font("small", bold=True), padx=8,
                            pady=4, cursor="hand2")
            name.pack(side="left")
            widgets.append(name)
            if unread:
                badge = ui_kit.Badge(tab, str(unread), tone="danger", bg=surface,
                                     height=16, padx=5)
                try:
                    badge.configure(cursor="hand2")
                except Exception:
                    pass
                badge.pack(side="left", padx=(0, 6), pady=3)
                widgets.append(badge)
            for widget in widgets:
                widget.bind("<Button-1>",
                            lambda _e, s=session: self._select_session(s))

            def _enter(_event=None, tab=tab, widgets=widgets, active=active):
                if active:
                    return
                try:
                    tab.configure(highlightbackground=theme.ACCENT)
                except Exception:
                    pass
                for widget in widgets:
                    _tint(widget, theme.HOVER_SOFT)

            def _leave(_event=None, tab=tab, widgets=widgets, active=active):
                if active:
                    return
                try:
                    tab.configure(highlightbackground=theme.BORDER)
                except Exception:
                    pass
                for widget in widgets:
                    _tint(widget, theme.PANEL_2)

            tab.bind("<Enter>", _enter)
            tab.bind("<Leave>", _leave)
            name.bind("<Enter>", _enter)
            name.bind("<Leave>", _leave)
        rest = self.sessions[VISIBLE_TABS:]
        if rest:
            self.tabs_menu.delete(0, "end")
            for session in rest:
                self.tabs_menu.add_command(
                    label=session.contact,
                    command=lambda s=session: self._select_session(s))
            self.overflow_btn.configure(text=f"+{len(rest)} 更多")
            self.overflow_btn.pack(side="left")

    def _update_unread_tag(self, session: Session) -> None:
        count = self._unread_count(session)
        try:
            self.unread_tag.set_tone("danger" if count else "neutral",
                                     f"{count} 条未回")
        except Exception:
            pass

    def _refresh_unread(self, session: Session) -> None:
        try:
            if session is self.active:
                self._update_unread_tag(session)
            self._render_tabs()
        except Exception:
            pass

    def _select_session(self, session: Session) -> None:
        self.active = session
        self._render_tabs()
        self._render_messages(session)
        self._render_candidates(session)

    def _render_messages(self, session: Session) -> None:
        self.messages.configure(state="normal")
        self.messages.delete("1.0", "end")
        for text, role in session.messages[-30:]:
            who = "我" if role == "self" else session.contact
            meta_tag = "meta-self" if role == "self" else "meta-other"
            self.messages.insert("end", who + "\n", meta_tag)
            self.messages.insert("end", f"{text}\n\n", role)
        self.messages.configure(state="disabled")
        self.messages.see("end")
        self._update_unread_tag(session)

    def _render_candidates(self, session: Session) -> None:
        for child in list(self.cand_box.winfo_children()):
            child.destroy()
        self._candidate_buttons = []
        self._candidate_index = None
        mark = bool(self.mark_var.get())
        for index, item in enumerate(session.candidates):
            prefix = PREFIX_SEND if mark else ""
            card = _CandidateCard(
                self.cand_box,
                f"{index + 1}  {prefix}{item.get('text', '')}",
                lambda i=index: self._select_candidate(i))
            card.pack(fill="x", pady=(0, 6))
            self._candidate_buttons.append(card)
        if self._candidate_buttons:
            self._select_candidate(0)

    def _select_candidate(self, index: int) -> None:
        self._candidate_index = index
        for i, card in enumerate(getattr(self, "_candidate_buttons", [])):
            try:
                card.set_selected(i == index)
            except Exception:
                pass

    # ------------------------------------------------------------- generation
    def _generate(self, session: Session) -> None:
        if session.generating:
            return
        incoming = [text for text, role in session.messages
                    if role in ("other", "manual")]
        if not incoming:
            return
        session.generating = True
        self._set_status("正在生成代回方案…")

        def done(candidates: list[dict]) -> None:
            session.generating = False
            if not candidates:
                self._set_status("没有生成合适的代回方案")
                return
            session.candidates = candidates
            if session is self.active:
                self._render_candidates(session)
            self._set_status("代回方案已生成")

        def failed(error: str) -> None:
            session.generating = False
            self._set_status("生成失败：" + str(error)[:80])

        self.app.request_wechat_replies(incoming, done, failed)

    def add_manual_message(self, text: str) -> bool:
        """Add text copied from WeChat as an incoming message and regenerate."""
        session = self.active
        value = str(text or "").strip()
        if session is None or not value:
            return False
        session.messages.append((value, "manual"))
        session.message_times.append("刚刚")
        session.message_senders.append("")
        # Do not let the next OCR pass append the same text again as "other".
        session.seen.add("other:" + value)
        self._render_messages(session)
        self._generate(session)
        self._set_status("已读取选中文本")
        return True

    # ------------------------------------------------------------- fill/send
    def _selected_text(self) -> tuple[str, str]:
        custom = self.custom.get().strip()
        if custom and custom != HINT_PLACEHOLDER:
            return custom, "manual"
        index = self._candidate_index
        if index is not None and self.active and 0 <= index < len(self.active.candidates):
            return str(self.active.candidates[index].get("text", "")).strip(), "generated"
        return "", ""

    def _send_worker(self, text: str, send: bool, prefix: str) -> None:
        session = self.active
        if session is None or self.bound is None:
            return
        ok, message = wechat.send_text(
            self.bound, prefix + text, send=send, expected_contact=session.contact)
        self.app.post(lambda: self._after_send(ok, message, send))

    def _after_send(self, ok: bool, message: str, send: bool) -> None:
        self._set_status(message)
        # In the WebView2 panel the header alone changes too quietly; show the
        # design's toast for fill results and for send failures.  A successful
        # direct send gets its own 10-second mask from the live page.
        if not send or not ok:
            try:
                host = getattr(self.app, "wechat_panel", None)
                if host is not None and getattr(host, "legacy", None) is self:
                    host._toast(message)
            except Exception:
                pass
        if ok and send and self.active is not None:
            self._last_sent = {
                "contact": self.active.contact,
                "at": time.time(),
            }
            self.active.candidates = []
            self.active.last_sent_count = len(self.active.messages)
            self._render_candidates(self.active)
            self._refresh_unread(self.active)
            try:
                self.sent_label.configure(text=f"已发送给 {self.active.contact}")
                self.sent_mask.place(relx=0, rely=0, relwidth=1, relheight=1)
                if self._sent_job is not None:
                    self.win.after_cancel(self._sent_job)
                self._sent_job = self.win.after(2000, self.sent_mask.place_forget)
            except Exception:
                pass

    def fill_selected(self) -> None:
        text, source = self._selected_text()
        if not text:
            self._set_status("先选择一条候选回复，或自己写一句")
            return
        target = "".join(str(getattr(self, "mention_target", "") or "").split())
        if target:
            text = "@" + target[:32] + " " + text
        prefix = self._prefix_for(source)
        threading.Thread(target=self._send_worker,
                         args=(text, False, prefix), daemon=True).start()

    def send_selected(self) -> None:
        text, source = self._selected_text()
        if not text:
            self._set_status("先选择一条候选回复，或自己写一句")
            return
        target = "".join(str(getattr(self, "mention_target", "") or "").split())
        if target:
            text = "@" + target[:32] + " " + text
        prefix = self._prefix_for(source)
        threading.Thread(target=self._send_worker,
                         args=(text, True, prefix), daemon=True).start()

    # ------------------------------------------------------------- lifecycle
    def _set_status(self, text: str) -> None:
        """状态 chip 用 ``ui_kit.Badge``：成功/失败/普通分别用不同语义色。"""
        self._status_text = str(text)
        message = "● " + str(text)
        lowered = str(text)
        if any(key in lowered for key in ("失败", "错误", "没有找到")):
            tone = "danger"
        elif any(key in lowered for key in ("已接管", "已生成", "已发送", "已填入")):
            tone = "success"
        else:
            tone = "neutral"
        try:
            self.status.set_tone(tone, message)
        except Exception:
            pass

    def _on_destroy(self, event) -> None:
        if event.widget is self.win:
            self._closed = True

    def close(self) -> None:
        self._closed = True
        for attr in ("_job", "_watch_job", "_sent_job"):
            job = getattr(self, attr, None)
            if job is not None:
                try:
                    self.win.after_cancel(job)
                except Exception:
                    pass
                setattr(self, attr, None)
        if self._overlay is not None:
            try:
                self._overlay.close()
            except Exception:
                pass
            self._overlay = None
        try:
            self.win.destroy()
        except Exception:
            pass
