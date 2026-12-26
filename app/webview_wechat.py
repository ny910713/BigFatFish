"""WebView2 shell around the existing WeChat reply-panel logic."""
from __future__ import annotations

import json
import re
import time

from . import wechat
from .ui_wechat import HINT_PLACEHOLDER, WeChatPanel

WINDOW_ID = "wechat"
PICKER_ID = "wechat-picker"
REPLY_TITLE = "微信回复助手"
PICKER_TITLE = "选择微信窗口"
WIDTH, HEIGHT = 900, 480
MIN_WIDTH = 320


class WebWeChatPanel:
    def __init__(self, app) -> None:
        self.app = app
        self.legacy = WeChatPanel(app, headless=True)
        self._opened = False
        self._loaded = False
        self._closed = False
        self._visible = False
        self._tick_job = None
        self._last_payload = ""
        self._wait_since: dict[str, float] = {}
        self._ignored: dict[str, int] = {}
        self._mode = "single"
        self._picker_open = False
        self._picker_windows: list = []
        self._had_bound = False
        self._hidden_for_wechat = False
        self._window_width = WIDTH
        self._last_geometry: tuple[int, int, int] | None = None
        self._mirror_front: bool | None = None

    # ------------------------------------------------------------- lifecycle
    def show(self) -> None:
        if self._closed:
            return
        bound = self.legacy.bound
        bound_ready = bound is not None
        if bound_ready:
            try:
                bound_ready = wechat.window_state(bound) != "closed"
            except Exception:
                bound_ready = False
        if not bound_ready:
            # The first step is only the WeChat picker confirmation.  Do not
            # create/expose the reply panel until a window has been chosen.
            self._visible = False
            if self._opened:
                try:
                    self.app.webui.host.window(WINDOW_ID, "hide")
                except Exception:
                    pass
            self._open_picker()
            return
        active = self._wechat_is_active()
        if not self._opened:
            self._open_window()
        else:
            try:
                self.app.webui.host.window(
                    WINDOW_ID, "show", activate=bool(active))
                if active:
                    self.app.webui.host.focus(WINDOW_ID)
            except Exception:
                pass
            self._move_to_bound()
        self._visible = True
        self._schedule()
        if self._opened:
            self._move_to_bound()
            self._sync_reply_front()

    def _open_window(self) -> None:
        x, y, width = self._geometry()
        self._mode = self._desired_mode()
        page = ("wechat-group-live.html" if self._mode == "group"
                else "wechat-live.html")
        active = self._wechat_is_active()
        self._mirror_front = None
        try:
            self._opened = bool(self.app.webui.open(
                WINDOW_ID, page, x=x, y=y,
                width=width, height=HEIGHT, title=REPLY_TITLE,
                min_width=MIN_WIDTH, min_height=260,
                frameless=True, topmost=False, show_in_taskbar=True,
                shadow=True, close_on_blur=False,
                no_activate=True, no_activate_shadow=True,
                on_event=self._on_event))
        except Exception:
            self._opened = False
        self._loaded = False
        self._last_payload = ""
        self._had_bound = self.legacy.bound is not None
        self._hidden_for_wechat = False
        if self._opened:
            self._window_width = width
            self._last_geometry = (x, y, width)
            self._sync_reply_front(force=True)
            if active:
                try:
                    self.app.webui.host.focus(WINDOW_ID)
                except Exception:
                    pass

    def _desired_mode(self) -> str:
        active = getattr(self.legacy, "active", None)
        return "group" if (active is not None
                           and bool(getattr(active, "is_group", False))
                           ) else "single"

    def _host_process_id(self) -> int:
        try:
            host = getattr(self.app.webui, "host", None)
            return int(getattr(getattr(host, "_proc", None), "pid", 0) or 0)
        except Exception:
            return 0

    def _wechat_is_active(self) -> bool:
        """Whether WeChat (or this reply UI/picker) currently owns the foreground."""
        try:
            bound = getattr(self.legacy, "bound", None)
            if bound is None:
                return False
            hwnd, pid, title = wechat.foreground_window()
            if not hwnd:
                return False
            if int(hwnd) == int(bound.hwnd) or int(pid) == int(bound.pid):
                return True
            # Clicking the reply panel or choosing a WeChat window must keep
            # the pair active; do not treat the pet/settings windows as active.
            host_pid = self._host_process_id()
            return bool(host_pid and int(pid) == host_pid
                        and str(title).strip() in (REPLY_TITLE, PICKER_TITLE))
        except Exception:
            return False

    def _sync_reply_front(self, *, force: bool = False) -> None:
        """Mirror WeChat's foreground state onto the separate reply window."""
        if (self._closed or not self._opened or self.legacy.bound is None
                or self._hidden_for_wechat
                or bool(getattr(self.legacy, "_hidden_for_minimize", False))):
            return
        active = self._wechat_is_active()
        if not force and active == self._mirror_front:
            return
        host = getattr(self.app.webui, "host", None)
        if host is None:
            return
        previous = self._mirror_front
        try:
            host.window(WINDOW_ID, "layer",
                        value="front" if active else "back")
            self._mirror_front = active
        except Exception:
            self._mirror_front = previous

    def _switch_mode(self, mode: str) -> None:
        if mode == self._mode:
            return
        self._mode = mode
        self._loaded = False
        self._last_payload = ""
        page = ("wechat-group-live.html" if mode == "group"
                else "wechat-live.html")
        url = page + "?v=" + str(int(time.time() * 1000))
        try:
            self.app.webui.evaluate(
                WINDOW_ID, "location.replace(%s)" % json.dumps(url))
        except Exception:
            pass

    def _geometry(self):
        """Return (x, y, width); width follows the selected WeChat window."""
        try:
            from .win32_api import work_area, virtual_screen
            wa = work_area()
            vx, vy, vw, vh = virtual_screen()
        except Exception:
            wa = (0, 0, 1920, 1080)
            vx, vy, vw, vh = wa
        width = WIDTH
        bound = getattr(self.legacy, "bound", None)
        if bound is not None:
            try:
                left, top, right, bottom = bound.rect
                width = max(MIN_WIDTH, int(right) - int(left))
                # Match the 1.0 Tk panel: place directly below WeChat on the
                # monitor that owns it, including monitors left of primary.
                x = int(max(vx, min(left, vx + vw - width)))
                y = int(bottom + 6)
                if y + HEIGHT > vy + vh:
                    y = int(max(vy, top - HEIGHT - 6))
                return x, y, width
            except Exception:
                pass
        x = int(wa[0] + max(10, (wa[2] - width) // 2))
        y = int(wa[1] + max(10, (wa[3] - HEIGHT) // 2))
        return x, y, width

    def _position(self):
        """Backward-compatible two-value position helper."""
        x, y, _width = self._geometry()
        return x, y

    def _schedule(self) -> None:
        if self._closed or self._tick_job is not None:
            return
        try:
            self._tick_job = self.app.root.after(500, self._tick)
        except Exception:
            self._tick_job = None

    def _tick(self) -> None:
        self._tick_job = None
        if self._closed:
            return
        self._sync_wechat_window_lifecycle()
        if not bool(getattr(self.legacy, "_hidden_for_minimize", False)):
            self._move_to_bound()
        self._sync_reply_front()
        self._send_state()
        self._schedule()

    def _move_to_bound(self) -> None:
        """Keep the WebView panel at the same anchor as the 1.0 Tk panel."""
        if self._closed or not self._opened or self.legacy.bound is None:
            return
        x, y, width = self._geometry()
        geometry = (x, y, width)
        if geometry == self._last_geometry and width == self._window_width:
            return
        try:
            if width != self._window_width:
                self.app.webui.host.window(
                    WINDOW_ID, "resize", w=width, h=HEIGHT)
                self._window_width = width
            self.app.webui.host.window(WINDOW_ID, "move", x=x, y=y)
            self._last_geometry = geometry
        except Exception:
            pass

    def _sync_wechat_window_lifecycle(self) -> None:
        """Mirror the 1.0 panel's minimise/restore/close behaviour.

        The hidden legacy panel still performs the window watcher.  Its
        headless mode skips Tk window calls, so the WebView host has to apply
        the corresponding hide/show/move operations from the observed state.
        """
        if self._closed or not self._opened:
            return
        legacy = self.legacy
        bound = legacy.bound is not None
        if bound != self._had_bound:
            self._had_bound = bound
            if not bound:
                # 微信窗口已关闭：收起面板（1.0 用 Tk withdraw 完成这一步）。
                self._hidden_for_wechat = False
                try:
                    self.app.webui.host.window(WINDOW_ID, "hide")
                except Exception:
                    pass
                return
            self._move_to_bound()
        hidden = bound and bool(getattr(legacy, "_hidden_for_minimize", False))
        if hidden != self._hidden_for_wechat:
            self._hidden_for_wechat = hidden
            try:
                if hidden:
                    self.app.webui.host.window(WINDOW_ID, "hide")
                else:
                    self.app.webui.host.window(
                        WINDOW_ID, "show", activate=False)
                    self._move_to_bound()
            except Exception:
                pass

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._tick_job is not None:
            try:
                self.app.root.after_cancel(self._tick_job)
            except Exception:
                pass
            self._tick_job = None
        try:
            self.legacy.close()
        except Exception:
            pass
        if self._opened:
            try:
                self.app.webui.close(WINDOW_ID)
            except Exception:
                pass
        self._close_picker()
        self._opened = False
        try:
            if getattr(self.app, "wechat_panel", None) is self:
                self.app.wechat_panel = None
        except Exception:
            pass

    def _close_picker(self) -> None:
        if not self._picker_open:
            return
        self._picker_open = False
        try:
            self.app.webui.close(PICKER_ID)
        except Exception:
            pass
        self._picker_windows = []

    def _open_picker(self) -> None:
        if self._closed:
            return
        if self._picker_open:
            try:
                self.app.webui.host.focus(PICKER_ID)
            except Exception:
                pass
            self._send_picker_windows()
            return
        try:
            from .win32_api import work_area
            wa = work_area()
            x = int(wa[0] + max(10, (wa[2] - 560) // 2))
            y = int(wa[1] + max(10, (wa[3] - 400) // 2))
        except Exception:
            x, y = 520, 260
        try:
            self._picker_open = bool(self.app.webui.open(
                PICKER_ID, "wechat-picker.html", x=x, y=y,
                width=560, height=400, title=PICKER_TITLE,
                min_width=400, min_height=300,
                frameless=True, topmost=True, show_in_taskbar=False,
                shadow=True, close_on_blur=False,
                on_event=self._on_picker_event))
        except Exception:
            self._picker_open = False

    def _picker_payload(self) -> list[dict]:
        try:
            windows = [w for w in wechat.list_windows()
                       if wechat.window_state(w) == "visible"]
        except Exception:
            windows = []
        self._picker_windows = windows
        items = []
        for index, window in enumerate(windows):
            items.append({
                "index": index,
                "title": str(window.title or "微信"),
                "detail": "PID %s%s" % (
                    window.pid, ("  ·  " + str(window.path))
                    if window.path else ""),
            })
        return items

    def _send_picker_windows(self) -> None:
        if not self._picker_open:
            return
        items = self._picker_payload()
        try:
            self.app.webui.post(PICKER_ID, {
                "type": "wechat-picker", "items": items})
        except Exception:
            pass

    def _on_picker_event(self, event: dict) -> None:
        if event.get("event") == "closed":
            self._picker_open = False
            return
        if event.get("event") != "message":
            return
        payload = event.get("payload")
        if not isinstance(payload, dict):
            return
        typ = payload.get("type")
        if typ == "wechat-picker-ready":
            self._send_picker_windows()
        elif typ == "wechat-picker-refresh":
            self._send_picker_windows()
        elif typ == "wechat-picker-cancel":
            self._close_picker()
        elif typ == "wechat-picker-pick":
            try:
                index = int(payload.get("index", -1))
            except Exception:
                index = -1
            window = None
            if 0 <= index < len(self._picker_windows):
                window = self._picker_windows[index]
                try:
                    if wechat.window_state(window) != "visible":
                        window = None
                except Exception:
                    window = None
            if window is None:
                self._send_picker_windows()
                return
            self._close_picker()
            try:
                self.legacy.bind_window(window)
            except Exception:
                pass
            self._had_bound = self.legacy.bound is not None
            self._hidden_for_wechat = False
            self._mirror_front = None
            if not self._opened:
                self._open_window()
            else:
                try:
                    self.app.webui.host.window(WINDOW_ID, "show")
                    self.app.webui.host.focus(WINDOW_ID)
                except Exception:
                    pass
            self._visible = True
            self._schedule()
            self._move_to_bound()
            self._sync_reply_front(force=True)
            self._send_state(force=True)

    # --------------------------------------------------------------- bridge
    def _on_event(self, event: dict) -> None:
        if event.get("event") == "closed":
            self._opened = False
            self._loaded = False
            return
        if event.get("event") != "message":
            return
        payload = event.get("payload")
        if not isinstance(payload, dict):
            return
        typ = payload.get("type")
        if typ == "wechat-ready":
            self._loaded = True
            self._last_payload = ""
            self._send_state(force=True)
        elif typ == "wechat-action":
            self._dispatch(str(payload.get("action") or ""), payload)

    def _session_wait(self, session) -> str:
        unread = WeChatPanel._unread_count(session)
        now = time.time()
        if unread > 0:
            since = self._wait_since.setdefault(session.contact, now)
            minutes = int((now - since) // 60)
            return "已等待 %d 分钟" % minutes
        self._wait_since.pop(session.contact, None)
        if session.messages:
            return "已回复" if session.last_sent_count else "等待回复中"
        return "等待消息"

    def _mentions_me(self, session) -> bool:
        try:
            start = max(0, min(len(session.messages),
                               int(session.last_sent_count or 0)))
            for text, role in session.messages[start:]:
                if role == "other" and re.search(r"@(?:你|我|所有人)", str(text)):
                    return True
        except Exception:
            pass
        return False

    def _targets(self, session) -> list[str]:
        names: list[str] = []
        for raw in getattr(session, "message_senders", []) or []:
            name = "".join(str(raw or "").split())
            if name and name not in names:
                names.append(name)
        return names[:12]

    def _session_payload(self, session) -> dict:
        total = len(session.messages)
        start = max(0, total - 30)
        messages = []
        for index in range(start, total):
            text, role = session.messages[index]
            raw_text = str(text)
            sender = ""
            if index < len(getattr(session, "message_senders", []) or []):
                sender = str(session.message_senders[index] or "")
            display = raw_text
            if (bool(getattr(session, "is_group", False)) and sender
                    and raw_text.startswith(sender)):
                tail = raw_text[len(sender):].strip()
                if tail:
                    display = tail
            when = ""
            if index < len(session.message_times):
                when = session.message_times[index]
            messages.append({"text": display, "role": str(role),
                             "time": str(when), "sender": sender})
        choice = getattr(self.legacy, "_candidate_index", None)
        return {
            "contact": session.contact,
            "is_group": bool(getattr(session, "is_group", False)),
            "unread": int(WeChatPanel._unread_count(session)),
            "wait": self._session_wait(session),
            "mentions_me": self._mentions_me(session),
            "targets": self._targets(session),
            "messages": messages,
            "candidates": [{"text": str(item.get("text", ""))}
                           for item in session.candidates],
            "choice": choice if isinstance(choice, int) else None,
            "generating": bool(session.generating),
        }

    def _state(self) -> dict:
        legacy = self.legacy
        for contact, recorded in list(self._ignored.items()):
            session = next((s for s in legacy.sessions
                            if s.contact == contact), None)
            if session is None:
                del self._ignored[contact]
                continue
            if int(WeChatPanel._unread_count(session)) > int(recorded):
                del self._ignored[contact]
        active = legacy.active
        sessions = []
        for session in legacy.sessions:
            if session.contact in self._ignored:
                continue
            sessions.append({
                "contact": session.contact,
                "is_group": bool(getattr(session, "is_group", False)),
                "unread": int(WeChatPanel._unread_count(session)),
                "active": session is active,
                "wait": self._session_wait(session),
                "mentions_me": self._mentions_me(session),
            })
        sent = None
        if legacy._last_sent:
            age = time.time() - float(legacy._last_sent.get("at", 0))
            if 0 <= age < 2.5:
                sent = {"contact": str(legacy._last_sent.get("contact", "")),
                        "at": round(float(legacy._last_sent.get("at", 0)), 3)}
        return {
            "status": getattr(legacy, "_status_text", "未接管"),
            "mark": bool(legacy.mark_var.get()),
            "bound": bool(legacy.bound is not None),
            "sessions": sessions,
            "active": (self._session_payload(active)
                       if active is not None
                       and active.contact not in self._ignored else None),
            "sent": sent,
        }

    def _send_state(self, force: bool = False) -> None:
        if self._closed or not self._opened:
            return
        desired = self._desired_mode()
        if desired != self._mode and self._loaded:
            self._switch_mode(desired)
            return
        if not self._loaded:
            return
        try:
            state = self._state()
            payload = json.dumps(state, ensure_ascii=False, sort_keys=True)
        except Exception:
            return
        if not force and payload == self._last_payload:
            return
        self._last_payload = payload
        try:
            self.app.webui.post(WINDOW_ID, {"type": "wechat-state", **state})
        except Exception:
            pass

    def _dispatch(self, action: str, payload: dict) -> None:
        legacy = self.legacy
        try:
            if action == "select":
                contact = str(payload.get("contact") or "")
                session = next((s for s in legacy.sessions
                                if s.contact == contact), None)
                if session is not None:
                    legacy._select_session(session)
            elif action == "refresh":
                legacy.refresh()
            elif action == "read-selected":
                self._read_selected()
            elif action == "switch":
                self._open_picker()
            elif action == "mark":
                legacy._toggle_mark()
                self._toast("发送时会带上来源标注" if legacy.mark_var.get()
                            else "已关闭来源标注")
            elif action == "ignore":
                contact = str(payload.get("contact") or "")
                session = next((s for s in legacy.sessions
                                if s.contact == contact), None)
                if session is not None:
                    self._ignored[contact] = int(
                        WeChatPanel._unread_count(session))
                    if legacy.active is session:
                        remaining = [s for s in legacy.sessions
                                     if s.contact not in self._ignored]
                        if remaining:
                            legacy._select_session(remaining[0])
                        else:
                            legacy.active = None
            elif action == "candidate":
                try:
                    index = int(payload.get("index", -1))
                except Exception:
                    index = -1
                legacy.custom.delete(0, "end")
                legacy.custom.insert(0, HINT_PLACEHOLDER)
                legacy._select_candidate(index)
            elif action in ("fill", "send"):
                custom = str(payload.get("custom") or "")
                legacy.custom.delete(0, "end")
                if custom.strip():
                    legacy.custom.insert(0, custom)
                else:
                    legacy.custom.insert(0, HINT_PLACEHOLDER)
                choice = payload.get("candidate")
                if not custom.strip() and isinstance(choice, int):
                    legacy._select_candidate(choice)
                target = "".join(str(payload.get("target") or "").split())
                legacy.mention_target = ("" if target in ("", "不提醒")
                                         else target[:32])
                if action == "fill":
                    legacy.fill_selected()
                else:
                    legacy.send_selected()
                legacy.mention_target = ""
            elif action in ("close", "close-feature"):
                self.close()
                return
            else:
                return
        except Exception:
            return
        self._send_state(force=True)

    def _toast(self, text: str) -> None:
        try:
            self.app.webui.post(
                WINDOW_ID, {"type": "wechat-toast", "text": str(text or "")})
        except Exception:
            pass

    def _read_selected(self) -> None:
        text = ""
        try:
            text = wechat._get_clipboard()
        except Exception:
            text = ""
        if not str(text or "").strip():
            try:
                self.legacy._set_status(
                    "请先在微信中选中文字并按 Ctrl+C")
            except Exception:
                pass
            self._toast("请在微信中选中文字并按 Ctrl+C")
            return
        added = False
        try:
            added = bool(self.legacy.add_manual_message(text))
        except Exception:
            added = False
        if added:
            self._toast("已读取选中文本")
        else:
            self._toast("没有可读取的当前会话")
