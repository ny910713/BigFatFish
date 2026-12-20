"""WebView2-backed settings window bridge (incremental migration)."""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
import re

from .brain import EMOTION_DURATION, EMOTION_LABELS
from . import computer_control, program_icons
from . import model_catalog
from .persona import default_persona_text
from .config import (SCALE_BASE, SCALE_MAX, SCALE_MAX_PCT, SCALE_MIN,
                     SCALE_MIN_PCT, SPEAK_INTERVALS, normalize_quiet_minute)
from .paths import APP_TITLE, APP_VERSION, cache_root, icon_path, system_atlas_dir
from .webview_assets import inject_canonical_assets

WINDOW_ID = "settings"
CONTROL_DIALOG_ID = "control-dialog"
PERSONA_DIALOG_ID = "persona-dialog"
PERSONA_PREVIEW_ID = "persona-preview"
REMINDER_DIALOG_ID = "reminder-dialog"
GPU_DIALOG_ID = "gpu-dialog"
PAIR_QR_ID = "pair-qr"
PAIR_CONFIRM_ID = "pair-confirm"
DIALOG_OFFSCREEN = 20000


class _LabelProxy:
    """Tiny shim for legacy ``settings.alloc_label.configure(text=...)`` calls."""

    def __init__(self, owner) -> None:
        self._owner = owner
        self._text = ""

    def configure(self, **kwargs) -> None:
        if "text" in kwargs:
            self._text = str(kwargs["text"])
            self._owner.toast(self._text)

    def cget(self, key):
        return self._text if key == "text" else ""


class _VarProxy:
    """Tiny shim for legacy ``settings.path_var.set(path)`` calls."""

    def __init__(self, owner, key: str) -> None:
        self._owner = owner
        self._key = key
        self._value = ""

    def set(self, value) -> None:
        self._value = str(value)
        self._owner.set_selector(self._key, self._value)

    def get(self) -> str:
        return self._value


class WebSettingsWindow:
    """The WebView2 settings window (the legacy Tk window was removed)."""

    def __init__(self, app) -> None:
        self.app = app
        self.win = None
        self._opened = False
        self._ready = False
        self._stats_job = None
        self._emotion_job = None
        self._services_job = None
        self._drag_locked = False
        self._unknown: list[dict] = []
        self._x = 200
        self._y = 120
        self._w = 960
        self._h = 740
        self._page = "overview"
        self._control_dialog_open = False
        self._control_edit_index: int | None = None
        self._persona_dialog_open = False
        self._persona_dialog_id: str | None = None
        self._persona_dialog_editing = False
        self._persona_preview_open = False
        self._persona_preview_default = False
        self._persona_preview_id: str | None = None
        self._reminder_dialog_open = False
        self._gpu_dialog_open = False
        self._gpu_target_index = -1
        self._pair_qr_open = False
        self._pair_confirm_open = False
        self._pair_confirm_request_id = ""
        self._pair_confirm_job = None
        self._dialog_bg: dict[str, str] = {}
        self._dialog_bg_ready: set[str] = set()
        self._dialog_bg_applied: dict[str, str] = {}
        self._dialog_ready: set[str] = set()
        self._dialog_revealed: set[str] = set()
        self._dialog_tokens: dict[str, int] = {}
        self._model_download_ids: set[str] = set()
        self._model_download_progress: dict[str, int] = {}
        self._local_progress_text = ""
        self._local_loading = False
        self._local_error_text = ""
        self._unload_running = False
        self._shortcut_running = False
        self._online_test_running = False
        self._voice_probe_running = False
        self._voice_probe_backend = ""
        self._voice_probe_at = 0.0
        self.path_var = _VarProxy(self, 'ggufPath')
        self.alloc_label = _LabelProxy(self)

    # ------------------------------------------------------------- lifecycle
    def open(self) -> None:
        if self._opened:
            self.app.webui.focus(WINDOW_ID)
            self.push_state()
            return
        try:
            from .win32_api import work_area
            wa = work_area()
            x = int(wa[0] + max(20, (wa[2] - 960) // 2))
            y = int(wa[1] + max(12, (wa[3] - 740) // 2))
        except Exception:
            x, y = 200, 120
        self._x, self._y = x, y
        self._w, self._h = 960, 740
        self._page = "overview"
        self._drag_locked = False
        self._opened = bool(self.app.webui.open(
            WINDOW_ID, "settings.html", x=x, y=y, width=960, height=740,
            min_width=720, min_height=560,
            title="设置", frameless=True, show_in_taskbar=True, shadow=True,
            on_event=self._on_event))
        self._sync_drag_lock()
        self._schedule_stats()
        self._schedule_services()

    def close(self) -> None:
        self.close_link_overlays()
        self._opened = False
        if self._stats_job is not None:
            try:
                self.app.root.after_cancel(self._stats_job)
            except Exception:
                pass
            self._stats_job = None
        if self._emotion_job is not None:
            try:
                self.app.root.after_cancel(self._emotion_job)
            except Exception:
                pass
            self._emotion_job = None
        if self._services_job is not None:
            try:
                self.app.root.after_cancel(self._services_job)
            except Exception:
                pass
            self._services_job = None
        try:
            self.app.webui.close(WINDOW_ID)
        except Exception:
            pass

    def refresh(self) -> None:
        self.push_state()

    def refresh_memory_panel(self) -> None:
        # A chat reply (or a proactive record) only changes the memory and
        # proactive panels.  Re-sending the whole page used to reset unsaved
        # inputs and rebuild every list after each reply.
        self._send_memory_list()
        self._send_proactive_state()

    def refresh_emotion_controls(self) -> None:
        self._send_emotion()

    def set_compute_values(self, cpu: int, memory_mb: int, gpu_mb: int) -> None:
        self._send_state({
            "css:input.slider[data-out='cpuCoreOut']": int(cpu),
            "css:input.slider[data-out='memoryOut']": int(memory_mb),
            "css:input.slider[data-out='gpuMemOut']": int(gpu_mb),
        })

    def on_local_progress(self, text: str) -> None:
        text = str(text or "")
        self._local_progress_text = text
        try:
            self._local_loading = bool(getattr(self.app.llm, "loading", False))
        except Exception:
            self._local_loading = False
        if ("正在加载" in text) or ("加载中" in text):
            self._local_loading = True
        self._local_error_text = ""
        self.toast(text)
        self._send({"type": "local-status", "text": text,
                    "loading": bool(self._local_loading)})

    def on_local_ready(self, text: str) -> None:
        self._local_progress_text = ""
        self._local_loading = False
        self._local_error_text = ""
        self.toast(str(text))
        self._send_local_state()

    def on_local_error(self, error: str) -> None:
        error = str(error or "")
        first_line = error.splitlines()[0] if error else "未知错误"
        self._local_progress_text = ""
        self._local_loading = False
        self._local_error_text = "失败：" + first_line[:160]
        self.toast(error)
        self._send_local_state()

    # ------------------------------------------------------------- bridge I/O
    def _on_event(self, event: dict) -> None:
        if event.get("event") == "captured":
            self._on_settings_captured(str(event.get("path") or ""))
            return
        if event.get("event") == "closed":
            self.close_link_overlays()
            self._opened = False
            self._ready = False
            if self._stats_job is not None:
                try:
                    self.app.root.after_cancel(self._stats_job)
                except Exception:
                    pass
                self._stats_job = None
            if self._services_job is not None:
                try:
                    self.app.root.after_cancel(self._services_job)
                except Exception:
                    pass
                self._services_job = None
            return
        kind = event.get("event")
        if kind in ("moved", "bounds"):
            for attr, keys in (("_x", ("x",)), ("_y", ("y",)),
                               ("_w", ("w", "width")), ("_h", ("h", "height"))):
                for key in keys:
                    if key in event:
                        try:
                            setattr(self, attr, int(event[key]))
                        except Exception:
                            pass
                        break
            if kind == "moved":
                self._follow_moved_dialogs()
            return
        if kind != "message":
            return
        payload = event.get("payload")
        if isinstance(payload, dict):
            self._on_message(payload)

    def _follow_moved_dialogs(self) -> None:
        """Keep open modal windows aligned if the settings window is moved."""
        dialogs = (
            (GPU_DIALOG_ID, self._gpu_dialog_open),
            (CONTROL_DIALOG_ID, self._control_dialog_open),
            (PERSONA_DIALOG_ID, self._persona_dialog_open),
            (PERSONA_PREVIEW_ID, self._persona_preview_open),
            (REMINDER_DIALOG_ID, self._reminder_dialog_open),
            (PAIR_QR_ID, self._pair_qr_open),
            (PAIR_CONFIRM_ID, self._pair_confirm_open),
        )
        try:
            host = self.app.webui.host
        except Exception:
            return
        if host is None:
            return
        for dialog_id, opened in dialogs:
            if not opened:
                continue
            try:
                host.window(dialog_id, "move", x=self._x, y=self._y)
                host.window(dialog_id, "resize", w=self._w, h=self._h)
            except Exception:
                pass

    def _sync_drag_lock(self) -> None:
        if not self._opened:
            return
        dialogs = (
            GPU_DIALOG_ID, CONTROL_DIALOG_ID, PERSONA_DIALOG_ID,
            PERSONA_PREVIEW_ID, REMINDER_DIALOG_ID, PAIR_QR_ID,
            PAIR_CONFIRM_ID,
        )
        locked = any(self._dialog_is_open(dialog_id) for dialog_id in dialogs)
        if locked == self._drag_locked:
            return
        try:
            host = self.app.webui.host
            if host is not None:
                host.window(WINDOW_ID, "dragLock", value=locked)
                self._drag_locked = locked
                if not locked:
                    # A dialog is always topmost while open; when the last one
                    # closes, hand focus back to the settings window instead
                    # of leaving it behind the desktop pet or another app.
                    self.app.root.after(0, self._restore_settings_focus)
        except Exception:
            pass

    def _restore_settings_focus(self) -> None:
        if not self._opened:
            return
        if any(self._dialog_is_open(dialog_id) for dialog_id in (
                GPU_DIALOG_ID, CONTROL_DIALOG_ID, PERSONA_DIALOG_ID,
                PERSONA_PREVIEW_ID, REMINDER_DIALOG_ID, PAIR_QR_ID,
                PAIR_CONFIRM_ID)):
            return
        try:
            self.app.webui.focus(WINDOW_ID)
        except Exception:
            pass

    # ------------------------------------------------ dialog real backgrounds
    def _prepare_dialog_bg(self, dialog_id: str) -> None:
        """Capture the live settings window before opening a dialog window."""
        self._dialog_bg.pop(dialog_id, None)
        self._dialog_bg_ready.discard(dialog_id)
        self._dialog_bg_applied.pop(dialog_id, None)
        self._dialog_ready.discard(dialog_id)
        self._dialog_revealed.discard(dialog_id)
        self._dialog_tokens[dialog_id] = self._dialog_tokens.get(dialog_id, 0) + 1
        if not self._opened:
            return
        try:
            folder = cache_root() / "settings"
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"dialog_bg_{dialog_id}.png"
            try:
                path.unlink()
            except OSError:
                pass
            self._dialog_bg[dialog_id] = str(path)
            self.app.webui.host.capture(WINDOW_ID, str(path))
        except Exception:
            self._dialog_bg.pop(dialog_id, None)

    def _on_settings_captured(self, path: str) -> None:
        if not path:
            return
        try:
            target = os.path.normcase(os.path.abspath(path))
        except Exception:
            return
        for dialog_id, bg_path in list(self._dialog_bg.items()):
            try:
                expected = os.path.normcase(os.path.abspath(bg_path))
            except Exception:
                continue
            if target == expected:
                self._dialog_bg_ready.add(dialog_id)
                if dialog_id in self._dialog_ready:
                    self._apply_dialog_bg(dialog_id)
                    self._schedule_dialog_reveal(dialog_id)

    def _dialog_is_open(self, dialog_id: str) -> bool:
        flags = {
            GPU_DIALOG_ID: self._gpu_dialog_open,
            CONTROL_DIALOG_ID: self._control_dialog_open,
            PERSONA_DIALOG_ID: self._persona_dialog_open,
            PERSONA_PREVIEW_ID: self._persona_preview_open,
            REMINDER_DIALOG_ID: self._reminder_dialog_open,
            PAIR_QR_ID: self._pair_qr_open,
            PAIR_CONFIRM_ID: self._pair_confirm_open,
        }
        return bool(flags.get(dialog_id, False))

    def _apply_dialog_bg(self, dialog_id: str) -> None:
        if dialog_id not in self._dialog_ready:
            return
        if dialog_id not in self._dialog_bg_ready:
            return
        if not self._dialog_is_open(dialog_id):
            return
        path = self._dialog_bg.get(dialog_id)
        if not path or self._dialog_bg_applied.get(dialog_id) == path:
            return
        try:
            url = self.app.webui.asset_url(path)
            if not url:
                return
            style = (
                "html,body{background:var(--bg)!important}"
                "body{background-image:url(" + json.dumps(url) + ")!"
                "important;background-size:100% 100%!important;"
                "background-position:center!important;"
                "background-repeat:no-repeat!important}"
                ".stage,.workbench{background:transparent!important}"
                ".window.settings-window{display:none!important}"
            )
            script = (
                "(()=>{let s=document.getElementById('dsh-dialog-bg');"
                "if(!s){s=document.createElement('style');"
                "s.id='dsh-dialog-bg';document.head.appendChild(s);}"
                "s.textContent=" + json.dumps(style) + ";})();"
            )
            self.app.webui.evaluate(dialog_id, script)
            self._dialog_bg_applied[dialog_id] = path
        except Exception:
            pass

    def _mark_dialog_ready(self, dialog_id: str) -> None:
        self._dialog_ready.add(dialog_id)
        self._apply_dialog_bg(dialog_id)
        self._inject_whitelist_path(dialog_id)
        self._inject_icon_assets(dialog_id)
        token = self._dialog_tokens.get(dialog_id, 0)
        if dialog_id in self._dialog_bg_ready:
            self._schedule_dialog_reveal(dialog_id)
        else:
            # Capture normally completes long before the page is ready.  If it
            # fails, still reveal the page instead of leaving it stuck offscreen.
            self.app.root.after(
                700,
                lambda d=dialog_id, t=token: self._reveal_dialog(
                    d, token=t, force=True))

    def _schedule_dialog_reveal(self, dialog_id: str, delay_ms: int = 90) -> None:
        """Show an already laid-out dialog after its captured background paints."""
        if dialog_id in self._dialog_revealed:
            return
        if (dialog_id not in self._dialog_ready
                or dialog_id not in self._dialog_bg_ready):
            return
        token = self._dialog_tokens.get(dialog_id, 0)
        self.app.root.after(
            delay_ms,
            lambda d=dialog_id, t=token: self._reveal_dialog(d, token=t))

    def _reveal_dialog(self, dialog_id: str, *, token: int | None = None,
                       force: bool = False) -> None:
        """Move a dialog from its loading position onto the settings window."""
        if token is not None and token != self._dialog_tokens.get(dialog_id, 0):
            return
        if dialog_id in self._dialog_revealed:
            return
        if not self._dialog_is_open(dialog_id):
            return
        if dialog_id not in self._dialog_ready:
            return
        if not force and dialog_id not in self._dialog_bg_ready:
            return
        if dialog_id not in self._dialog_bg_applied:
            self._apply_dialog_bg(dialog_id)
        try:
            host = self.app.webui.host
            if host is not None:
                # Re-assert the topmost band on reveal.  Child pages are
                # created offscreen for the live-background effect, so being
                # topmost only after they are moved onto Settings guarantees
                # they are visible above the settings window and desktop pet.
                host.window(dialog_id, "topmost", value=True)
                host.window(dialog_id, "move", x=self._x, y=self._y)
                self.app.webui.focus(dialog_id)
        except Exception:
            pass
        self._dialog_revealed.add(dialog_id)

    def _inject_whitelist_path(self, window_id: str) -> None:
        """Show this program's whitelist file, never the old source path."""
        try:
            path = str(computer_control.whitelist_path())
            script = (
                "(()=>{const t=" + json.dumps(path) + ";"
                "document.querySelectorAll('.control-file').forEach("
                "el=>{el.textContent=t;});})();"
            )
            self.app.webui.evaluate(window_id, script)
        except Exception:
            pass

    def _inject_icon_assets(self, window_id: str = WINDOW_ID) -> None:
        """Use the canonical SysAtlas artwork in a WebView2 page."""
        inject_canonical_assets(self.app.webui, window_id)

    def _on_message(self, payload: dict) -> None:
        kind = payload.get("type")
        if kind == "ready":
            self._ready = True
            self.push_state()
            self._inject_icon_assets()
            self._inject_whitelist_path(WINDOW_ID)
        elif kind == "error":
            self._unknown.append(payload)
        elif kind == "switch":
            self._on_switch(payload)
        elif kind == "slider":
            self._on_slider(payload)
        elif kind == "change":
            self._on_change(payload)
        elif kind == "click":
            self._on_click(payload)
        elif kind == "page":
            self._send_page_state(str(payload.get("page") or ""))
        elif kind == "online-save":
            self._online_action(payload, test=False)
        elif kind == "online-test":
            self._online_action(payload, test=True)
        elif kind == "local-field":
            self._local_field(payload)
        elif kind == "local-action":
            self._local_action(payload)
        elif kind == "model-catalog-open":
            self._send_model_catalog()
        elif kind == "model-download":
            self._download_models_from_modal(payload.get("ids") or [])
        elif kind == "service-action":
            self._service_action(payload)
        elif kind == "service-deploy-all":
            self._service_deploy_all()
        elif kind == "dialog-cancel":
            dialog = str(payload.get("dialog") or "")
            if dialog == "persona":
                self._close_persona_dialogs()
            elif dialog == "reminder":
                self._close_reminder_dialog()
            elif dialog == "gpu":
                self._close_gpu_dialog()
            else:
                self._close_control_dialog()

    def _send(self, payload: dict) -> None:
        if not self._opened:
            return
        self.app.webui.post(WINDOW_ID, payload)

    def _recommended_model_item(self) -> dict:
        try:
            from .llm import LLMService
            from .paths import data_dir
            name = str(LLMService.RECOMMENDED_NAME)
            path = data_dir() / "models" / name
            total = int(LLMService.RECOMMENDED_BYTES)
            downloaded = path.is_file() and path.stat().st_size > 400 * 1024 * 1024
            if downloaded:
                state = "downloaded"
            elif bool(getattr(self.app.llm, "download_running", False)):
                state = "downloading"
            else:
                state = "missing"
            size = path.stat().st_size if path.is_file() else total
            return {
                "id": "recommended", "file": name,
                "group": "文案模型",
                "name": "Qwen2.5-0.5B-Instruct Q4_K_M",
                "desc": "推荐模型 · 轻量文案模型",
                "size": f"{size / 1073741824:.2f} GB",
                "size_gb": round(size / 1073741824, 2),
                "state": state,
            }
        except Exception:
            return {"id": "recommended", "name": "推荐模型", "desc": "",
                    "size": "0.46 GB", "size_gb": 0.46, "state": "missing",
                    "group": "文案模型",
                    "file": "qwen2.5-0.5b-instruct-q4_k_m.gguf"}

    def _model_catalog_groups(self) -> list[dict]:
        groups: list[dict] = []
        flat: list[dict] = []
        for group in model_catalog.groups():
            items = []
            for model in group.get("models", []) or []:
                if not isinstance(model, dict):
                    continue
                size_gb = float(model.get("size_gb") or 0)
                item = {
                    "id": str(model.get("id") or ""),
                    "name": str(model.get("name") or ""),
                    "desc": str(model.get("desc") or ""),
                    "size": f"{size_gb:.2f} GB",
                    "size_gb": size_gb,
                    "progress": int(self._model_download_progress.get(
                        str(model.get("id") or ""), 0) or 0),
                    "state": model_catalog.model_state(
                        model, self._model_download_ids),
                }
                items.append(item)
                flat.append(dict(item, group=str(group.get("key") or "")))
            if not items:
                continue
            total = float(group.get("size_gb") or
                          sum(float(it.get("size_gb") or 0) for it in items))
            groups.append({
                "key": str(group.get("key") or ""),
                "title": str(group.get("title") or ""),
                "subtitle": str(group.get("subtitle") or ""),
                "folder": str(group.get("folder") or ""),
                "count": len(items),
                "size_gb": round(total, 2),
                "items": items,
            })
        return groups

    def _send_model_catalog(self, refresh: bool = False) -> None:
        groups = self._model_catalog_groups()
        self._send({
            "type": "model-catalog",
            "groups": groups,
            "items": [item for group in groups for item in group["items"]],
            "note": "",
            "refresh": bool(refresh),
        })

    def _download_models_from_modal(self, ids) -> None:
        try:
            if bool(getattr(self.app.llm, "download_running", False)):
                self.toast("模型正在下载中，请稍候。")
                return
            pairs = model_catalog.find_models(ids or [])
            selected = [model for _group, model in pairs
                        if not model_catalog.model_downloaded(model)]
            if not selected:
                self.toast("请选择尚未下载的模型。")
                return
            if not bool(getattr(self.app.llm, "network_on", True)):
                self.toast("网络功能已关闭，无法下载模型。")
                return
            chosen = {str(model.get("id") or "") for model in selected}
            self._model_download_ids.update(chosen)
            for model_id in chosen:
                self._model_download_progress[model_id] = 0
            self._send_model_catalog(refresh=True)
            self.toast(f"开始下载所选模型（{len(selected)} 个）…")

            def progress(text: str) -> None:
                self.app.post(lambda value=str(text or ""): self.toast(value))

            def on_progress(model_id: str, percent: int, text: str = "") -> None:
                def apply() -> None:
                    key = str(model_id or "")
                    value = max(0, min(100, int(percent or 0)))
                    if key in self._model_download_ids:
                        self._model_download_progress[key] = value
                        self._send({"type": "model-download-progress",
                                    "id": key, "percent": value})
                self.app.post(apply)

            def done(message: str = "") -> None:
                def finish() -> None:
                    self._model_download_ids.difference_update(chosen)
                    for key in chosen:
                        self._model_download_progress.pop(key, None)
                    self._send_model_catalog(refresh=True)
                    self.toast("模型下载完成，可在本地模式中选择并加载。")
                self.app.post(finish)

            def failed(error: str) -> None:
                def finish() -> None:
                    self._model_download_ids.difference_update(chosen)
                    for key in chosen:
                        self._model_download_progress.pop(key, None)
                    self._send_model_catalog(refresh=True)
                    self.toast("下载失败：" + str(error))
                self.app.post(finish)

            self.app.llm.download_catalog_models(
                selected, progress, done, failed, on_progress=on_progress)
        except Exception as exc:
            self.toast("下载失败：" + str(exc))

    def _send_state(self, controls: dict) -> None:
        self._send({"type": "state", "controls": controls})

    def toast(self, text: str) -> None:
        self._send({"type": "toast", "text": text})

    def set_selector(self, selector: str, value) -> None:
        self._send_state({selector: value})

    # ------------------------------------------------------------- initial state
    def push_state(self) -> None:
        if not self._opened:
            return
        cfg = self.app.cfg
        controls: dict[str, object] = {
            'css:button.switch[aria-label="开机自启宠物"]':
                bool(cfg.get("behavior.autostart", False)),
            'css:button.switch[aria-label="置顶宠物"]':
                bool(cfg.get("appearance.always_on_top", True)),
            'css:button.switch[aria-label="聊天表情包"]':
                bool(cfg.get("appearance.chat_stickers", True)),
            'css:button.switch[aria-label="截图隐藏宠物"]':
                bool(cfg.get("appearance.hide_from_capture", False)),
            'css:button.switch[aria-label="宠物免打扰"]':
                bool(cfg.get("behavior.do_not_disturb", False)),
            'css:button.switch[aria-label="显示气泡文案"]':
                bool(cfg.get("appearance.show_bubbles", True)),
            'css:button.switch[aria-label="自动动作"]':
                bool(cfg.get("behavior.auto_action", True)),
            'css:button.switch[aria-label="宠物语音"]':
                bool(cfg.get("voice.enabled", True)),
            'css:button.switch[aria-label="长期记忆"]':
                bool(cfg.get("memory.enabled", True)),
            'css:button.switch[aria-label="学习聊天"]':
                bool(cfg.get("memory.auto_learn", True)),
            'css:button.switch[aria-label="关时回忆"]':
                bool(cfg.get("memory.recall", True)),
            'css:button.switch[aria-label="主动搭话"]':
                bool(cfg.get("proactive.enabled", False)),
            'css:button.switch[aria-label="试运行"]':
                bool(cfg.get("proactive.dry_run", True)),
            "#longMemorySwitch":
                bool(cfg.get("memory.enabled", True)),
            "#proactiveSwitch":
                bool(cfg.get("proactive.enabled", False)),
            "#trialSwitch":
                bool(cfg.get("proactive.dry_run", True)),
            "#networkSwitch":
                bool(cfg.get("chat.network_enabled", True)),
            "#petModeSwitch":
                str(cfg.get("chat.engine", "auto")) == "offline",
            "#onlineModeSwitch":
                str(cfg.get("chat.engine", "auto")) in ("online", "auto"),
            "#localModeSwitch":
                str(cfg.get("chat.engine", "auto")) in ("local", "auto"),
        }
        scale = max(SCALE_MIN, min(SCALE_MAX, float(cfg.get("appearance.scale", SCALE_BASE))))
        scale_pct = max(SCALE_MIN_PCT, min(SCALE_MAX_PCT,
                                           int(round(scale / SCALE_BASE * 100 / 5)) * 5))
        memory_pct = int(cfg.get("appearance.bubble_scale", 1.0) * 100)
        volume = max(0, min(100, int(cfg.get("voice.volume", 55))))
        rate = max(-10, min(10, int(cfg.get("voice.rate", 0))))
        speak_index = max(0, min(len(SPEAK_INTERVALS) - 1,
                                 int(cfg.get("behavior.speak_interval", 1))))
        controls.update({
            "css:input.slider[data-out='scaleOut']": scale_pct,
            "css:input.slider[data-out='bubbleOut']": memory_pct,
            "css:input.slider[data-out='secondsOut']":
                max(10, min(120, int(round(float(cfg.get(
                    "appearance.bubble_seconds", 60.0)))))),
            "css:input.slider[data-out='actionOut']":
                int(round(float(cfg.get("behavior.action_interval", 60.0)))),
            "css:input.slider[data-out='volumeOut']": volume,
            "css:input.slider[data-out='rateOut']": rate,
            "css:input.slider[data-out='halfOut']":
                int(cfg.get("memory.half_life_days", 30)),
            "css:input.slider[data-out='dailyOut']":
                int(cfg.get("memory.daily_limit", 8)),
            "css:input.slider[data-out='recallOut']":
                int(cfg.get("memory.max_recall", 6)),
            "css:input.slider[data-out='intervalOut']":
                int(cfg.get("proactive.interval_min", 30)),
            "css:input.slider[data-out='cooldownOut']":
                int(cfg.get("proactive.cooldown_min", 20)),
            "css:input.slider[data-out='chanceOut']":
                int(cfg.get("proactive.base_chance", 35)),
            "css:input.slider[data-out='bonusOut']":
                int(cfg.get("proactive.miss_bonus", 10)),
            "css:input.slider[data-out='maxbonusOut']":
                int(cfg.get("proactive.max_bonus", 40)),
            "#speakInterval": SPEAK_INTERVALS[speak_index][0],
            "css:#voiceEngineSelect": self._engine_label(),
            "#cosyDeviceSelect": str(
                cfg.get("voice.cosyvoice_device", "cpu") or "cpu").upper(),
            "#piperVoiceSelect": str(
                cfg.get("voice.piper_voice", "huayan-medium") or "huayan-medium"),
            "#melottsVoiceSelect": self.app.voice.melotts_voice(),
            "#quietStartHour": f"{int(cfg.get('proactive.quiet_start', 1)):02d}",
            "#quietStartMinute": str(normalize_quiet_minute(
                cfg.get("proactive.quiet_start_minute", 0))),
            "#quietEndHour": f"{int(cfg.get('proactive.quiet_end', 8)):02d}",
            "#quietEndMinute": str(normalize_quiet_minute(
                cfg.get("proactive.quiet_end_minute", 0))),
        })
        self._send_state(controls)
        self._send({"type": "version", "version": f"v{APP_VERSION}"})
        self._send_stats()
        self._send_emotion()
        self._send_reminders()
        self._send_memory_list()
        self._send_control_list()
        self._send_personas()
        self._send_model_state()
        self._send_local_state()
        self._send_services(refresh=False)
        self._send_local_hardware()
        self._send_link_state()
        self._send_proactive_state()
        self._send_action_ranges()
        self._send_voice_status()
        self._probe_voice_status_async()

    def refresh_hardware_state(self) -> None:
        if not (self._opened and self._ready):
            return
        self._send_local_state()
        self._send_local_hardware()

    def _engine_label(self) -> str:
        backend = str(self.app.cfg.get("voice.backend", "piper") or "piper")
        backend = backend.lower()
        return {"piper": "Piper 语音", "cosyvoice": "CosyVoice2",
                "melotts": "MeloTTS"}.get(
            backend, "Piper 语音")

    def _send_stats(self) -> None:
        try:
            hunger = float(self.app.stats["hunger"])
            mood = float(self.app.stats["mood"])
        except Exception:
            return
        self._send({"type": "stats", "hunger": hunger, "mood": mood})

    def _send_emotion(self) -> None:
        try:
            key = self.app.brain.current_emotion()
            label = EMOTION_LABELS.get(str(key or ""), "")
        except Exception:
            label = ""
        self._send({"type": "emotion", "label": label})

    def _send_reminders(self) -> None:
        items = []
        try:
            for r in self.app.cfg.data.get("reminders", []):
                if str(r.get("mode") or "interval") == "fixed":
                    mode = "每天 " + str(r.get("time", "09:00"))
                else:
                    mode = "每 " + str(max(1, int(r.get("minutes", 45)))) + " 分钟"
                items.append({
                    "id": str(r.get("id", "")),
                    "title": str(r.get("label", "提醒")),
                    "mode": mode,
                    "enabled": bool(r.get("enabled", True)),
                })
        except Exception:
            pass
        self._send({"type": "reminders", "items": items})

    def _send_page_state(self, page: str) -> None:
        self._page = page or ""
        if page == "overview":
            self._send_stats()
            self._send_emotion()
            self._send_reminders()
        elif page == "appearance":
            self.push_state()
        elif page == "memory":
            self.push_state()
        elif page == "control":
            self._send_control_list()
        elif page == "model":
            self._send_personas()
            self._send_model_state()
            self._send_local_state()
            self._send_services(refresh=True)
            self._send_local_hardware()
            self._send_link_state()

    def _send_memory_list(self) -> None:
        items = []
        try:
            for mem in self.app.memory.recent(12):
                try:
                    created = float(mem.get("created_at", 0) or 0)
                    day = time.localtime(created)
                    today = time.localtime()
                    stamp = ("今天" if (day.tm_year, day.tm_yday) ==
                             (today.tm_year, today.tm_yday)
                             else time.strftime("%m月%d日", day))
                except Exception:
                    stamp = ""
                source = str(mem.get("source", "chat") or "chat")
                items.append({
                    "id": str(mem.get("id", "")),
                    "text": str(mem.get("text", "")),
                    "source": "手动" if source == "manual" else "聊天",
                    "date": stamp,
                })
        except Exception:
            pass
        stats = {}
        try:
            stats = {
                "count": int(self.app.memory.count()),
                "daily": int(self.app.memory.daily_count()),
                "hits": int(self.app.memory.recall_hits()),
            }
        except Exception:
            pass
        self._send({"type": "memory", "items": items, "stats": stats})

    def _send_proactive_state(self) -> None:
        """Send the 1.0-compatible proactive status and record list."""
        try:
            proactive = self.app.proactive
            enabled = bool(proactive.enabled)
            dry_run = bool(proactive.dry_run)
            if not enabled:
                label, dot = "未启用", "muted"
            elif dry_run:
                label, dot = "试运行", "warn"
            else:
                label, dot = "已启用", ""
            if not enabled:
                note_class = "proactive-mode-note"
            elif dry_run:
                note_class = "proactive-mode-note trial"
            else:
                note_class = "proactive-mode-note active"
            records = []
            for rec in proactive.records(10):
                try:
                    stamp = time.strftime(
                        "%m-%d %H:%M",
                        time.localtime(float(rec.get("at", 0) or 0)))
                except Exception:
                    stamp = ""
                result = str(rec.get("result", "") or "")
                chance = rec.get("chance", 0)
                records.append({
                    "time": stamp,
                    "text": f"{result}  ·  命中率 {chance}%",
                })
            self._send({
                "type": "proactive-state",
                "enabled": enabled,
                "dry_run": dry_run,
                "status_label": label,
                "status_dot": dot,
                "note": str(proactive.status_text() or ""),
                "note_class": note_class,
                "records": records,
            })
        except Exception:
            pass

    def _send_control_list(self) -> None:
        items = []
        try:
            for index, entry in enumerate(computer_control.load_whitelist()):
                items.append({
                    "index": index,
                    "name": entry.name,
                    "exe": entry.exe,
                    "perms": sorted(entry.actions),
                    "available": entry.available,
                    "icon": program_icons.icon_data_url(entry.exe),
                })
        except Exception:
            pass
        self._send({"type": "control-list", "items": items})

    def _send_personas(self) -> None:
        items = []
        try:
            for item in self.app.cfg.get("personas", []):
                try:
                    created = time.strftime("%Y-%m-%d %H:%M",
                                            time.localtime(float(item.get("created_at", 0))))
                except Exception:
                    created = ""
                items.append({
                    "id": str(item.get("id", "")),
                    "name": str(item.get("name", "人设")),
                    "created": created,
                })
        except Exception:
            pass
        self._send({"type": "personas", "active":
                    str(self.app.cfg.get("active_persona", "") or ""),
                    "items": items})

    def _send_model_state(self) -> None:
        cfg = self.app.cfg
        engine = str(cfg.get("chat.engine", "auto") or "auto")
        network = bool(cfg.get("chat.network_enabled", True))
        api_key = str(cfg.get("chat.online.api_key", "") or "")
        self._send_state({
            "#networkSwitch": network,
            "#petModeSwitch": engine == "offline",
            "#onlineModeSwitch": engine in ("online", "auto"),
            "#localModeSwitch": engine in ("local", "auto"),
            "#onlineBaseUrl": str(cfg.get("chat.online.base_url", "") or ""),
            "#onlineModel": str(cfg.get("chat.online.model", "") or ""),
            "#onlineApiKey": api_key,
        })
        local_on = engine in ("local", "auto")
        self._send({
            "type": "model-status",
            "network": network,
            "online": bool(api_key),
            "onlineText": "已配置" if api_key else "未配置",
            "local": local_on,
            "localText": "已启用" if local_on else "未启用",
            "onlineMode": engine in ("online", "auto"),
            "localMode": local_on,
        })

    def _online_action(self, p: dict, *, test: bool) -> None:
        cfg = self.app.cfg
        cfg.set("chat.online.base_url", str(p.get("base") or "").strip())
        cfg.set("chat.online.model", str(p.get("model") or "").strip())
        cfg.set("chat.online.api_key", str(p.get("key") or "").strip())
        cfg.save()
        try:
            self.app.refresh_backend_status()
        except Exception:
            pass
        if not test:
            self._send({"type": "online-result", "text": "已保存", "ok": True})
            self._send_model_state()
            return
        if self._online_test_running:
            self._send({"type": "online-result", "text": "正在测试…", "ok": True})
            return
        self._online_test_running = True
        self._send({"type": "online-result", "text": "正在测试…", "ok": True})
        def ok(text: str) -> None:
            self._online_test_running = False
            self._send({"type": "online-result", "text": "连接成功", "ok": True})
            self._send({"type": "toast", "text": "在线模型连接成功"})
        def bad(err: str) -> None:
            self._online_test_running = False
            self._send({"type": "online-result",
                        "text": "失败：" + str(err)[:40], "ok": False})
        try:
            self.app.test_online(ok, bad)
        except Exception as exc:
            bad(str(exc))

    # ------------------------------------------------------- local model
    @staticmethod
    def _model_file_bytes(value: object) -> int:
        text = str(value or "").strip()
        if not text:
            return 0
        try:
            path = Path(text).expanduser()
            return int(path.stat().st_size) if path.is_file() else 0
        except Exception:
            return 0

    def _local_usage_payload(self) -> dict:
        """Real sizes of the currently selected local model files.

        The settings page shows the selected files, not the model that may
        currently be loaded.  Orphaned mmproj files are ignored because the
        local loader ignores them without a vision main model.
        """
        cfg = self.app.cfg
        text_bytes = self._model_file_bytes(
            cfg.get("chat.local.gguf_path", ""))
        vision_bytes = self._model_file_bytes(
            cfg.get("chat.local.vision_gguf_path", ""))
        mmproj_bytes = (self._model_file_bytes(
            cfg.get("chat.local.mmproj_path", "")) if vision_bytes else 0)
        return {
            "type": "local-usage",
            "text_bytes": int(text_bytes),
            "vision_bytes": int(vision_bytes + mmproj_bytes),
        }

    def _send_local_state(self) -> None:
        cfg = self.app.cfg
        try:
            limits = self.app.cached_hardware_limits()
        except Exception:
            limits = {}
        cpu_max = max(1, int(limits.get("cpu_max", 16) or 16))
        ram_max = max(1024, int(limits.get("ram_max", 65536) or 65536))
        gpu_max = max(0, int(limits.get("gpu_max", 24576) or 24576))
        cpu = int(cfg.get("chat.local.threads", 0) or 0)
        if cpu <= 0:
            cpu = max(1, cpu_max // 2)
        cpu = max(1, min(cpu_max, cpu))
        memory = max(1024, min(ram_max,
                               int(cfg.get("chat.local.memory_mb", 2048) or 2048)))
        gpu = max(0, min(gpu_max if gpu_max else 24576,
                         int(cfg.get("chat.local.gpu_mb", 0) or 0)))
        gguf = str(cfg.get("chat.local.gguf_path", "") or "")
        vision_gguf = str(cfg.get("chat.local.vision_gguf_path", "") or "")
        mmproj = str(cfg.get("chat.local.mmproj_path", "") or "")
        try:
            gpu_index = int(self.app.safe_selected_gpu_index())
        except Exception:
            gpu_index = -1
        self._send_state({
            "ggufPath": gguf,
            "visionMainInput": vision_gguf,
            "mmprojInput": mmproj,
            "css:input.slider[data-out='cpuCoreOut']": cpu,
            "css:input.slider[data-out='memoryOut']": memory,
            "css:input.slider[data-out='gpuMemOut']": gpu,
            "#gpuAccelSwitch": gpu > 0,
            "#gpuSelect": gpu_index,
        })
        self._send({"type": "compute-info",
                    "text": f"CPU {cpu} 核心 · Memory {memory} MB · "
                            f"GPU {gpu} / {max(gpu_max, gpu)} MB"})
        self._send_local_status()
        self._send(self._local_usage_payload())

    def _send_local_hardware(self) -> None:
        try:
            limits = self.app.cached_hardware_limits()
        except Exception:
            limits = {}
        try:
            all_devices = list(self.app.cached_gpu_devices() or [])
        except Exception:
            all_devices = []
        # Match the 1.0 picker: only real discrete cards with usable VRAM can
        # host the local model.  Integrated GPUs remain in the hardware summary
        # but do not become selectable entries or enable the GPU switch.
        devices = [
            d for d in all_devices
            if bool(d.get("discrete", True))
            and int(d.get("vram_mb", 0) or 0) >= 1024
        ]
        try:
            selected = int(self.app.safe_selected_gpu_index())
        except Exception:
            selected = -1
        selected_vram_mb = 0
        for device in devices:
            try:
                if int(device.get("index", -1)) == selected:
                    selected_vram_mb = max(
                        0, int(device.get("vram_mb", 0) or 0))
                    break
            except Exception:
                continue
        try:
            summary = str(getattr(self.app, "_hardware_summary", "") or "")
        except Exception:
            summary = ""
        if not summary:
            cpu_max = int(limits.get("cpu_max", 16) or 16)
            ram_max = int(limits.get("ram_max", 65536) or 65536)
            if devices:
                parts = []
                for d in devices:
                    try:
                        gb = round(float(d.get("vram_mb", 0) or 0) / 1024.0)
                    except Exception:
                        gb = 0
                    parts.append(f"{d.get('name', 'GPU')} · {gb} GB")
                gpu_text = "GPU " + " + ".join(parts)
            else:
                gpu_text = "未检测到独立显卡"
            summary = (f"CPU {cpu_max} 核 · Memory {ram_max} MB · {gpu_text}\n"
                       "本地模型可选择其中一张显卡加速")
        self._send({
            "type": "local-hardware",
            "limits": {
                "cpu_max": int(limits.get("cpu_max", 16) or 0),
                "ram_max": int(limits.get("ram_max", 65536) or 0),
                "gpu_max": int(limits.get("gpu_max", 0) or 0),
            },
            "devices": devices,
            "selected": selected,
            "selected_vram_mb": selected_vram_mb,
            "summary": summary,
            "gpu_note": "已检测到独立显卡" if devices else "未检测到可用独立显卡",
        })

    def _send_link_state(self) -> None:
        try:
            service = self.app.link_mode
            state = dict(service.public_state())
        except Exception:
            state = {
                "enabled": bool(self.app.cfg.get("link.enabled", False)),
                "status": "启动失败", "devices": [], "service": False,
                "error": "关联服务不可用", "port": 0, "host": "",
                "pairing": False,
            }
        state["type"] = "link-state"
        self._send(state)

    def _send_action_ranges(self) -> None:
        selected = list(self.app.cfg.get("behavior.action_ranges", []) or [])
        self._send({"type": "action-ranges", "selected": selected})

    def _send_local_status(self) -> None:
        text = self._local_error_text
        if not text:
            text = self._local_progress_text
        if not text:
            try:
                text = str(self.app.llm.status_text())
            except Exception:
                text = ""
        self._send({"type": "local-status", "text": text,
                    "loading": bool(self._local_loading)})

    def _voice_status_spec(self) -> tuple[str, str]:
        """Read-only voice-engine status for the appearance panel."""
        try:
            voice = getattr(self.app, "voice", None)
            if voice is None:
                return "语音引擎不可用：语音服务未初始化", "error"
            cfg = self.app.cfg
            backend = str(cfg.get("voice.backend", "piper") or "piper").lower()
            if backend not in ("piper", "cosyvoice", "melotts"):
                backend = "piper"
            if backend == "melotts":
                info = None
                try:
                    ts, cached = getattr(voice, "_melo_cache", (0.0, None))
                    if (isinstance(cached, dict)
                            and time.time() - float(ts or 0.0) < 30.0):
                        info = cached
                except Exception:
                    info = None
                label = ("英文·女声"
                         if str(cfg.get("voice.melotts_voice", "ZH_FEMALE")
                                ).upper() == "EN_FEMALE"
                         else "中文·女声")
                if isinstance(info, dict):
                    if info.get("error"):
                        return (f"MeloTTS 加载失败："
                                f"{str(info.get('error'))[:60]}", "error")
                    if info.get("loading"):
                        return "MeloTTS 正在加载中英模型（约 200 MB）…", "warn"
                    if info.get("ready"):
                        return f"语音引擎：MeloTTS · {label} 就绪", "ok"
                if bool(getattr(voice, "melotts_deployed", False)):
                    return "MeloTTS 未启动，可在 模型服务 → 本地服务 启动", "error"
                return "MeloTTS 未部署，可在 模型服务 → 本地服务 部署", "error"
            if backend == "cosyvoice":
                info = None
                try:
                    ts, cached = getattr(voice, "_cosy_cache", (0.0, None))
                    if (isinstance(cached, dict)
                            and time.time() - float(ts or 0.0) < 30.0):
                        info = cached
                except Exception:
                    info = None
                want = ("GPU" if str(cfg.get(
                    "voice.cosyvoice_device", "cpu") or "cpu"
                ).lower() == "gpu" else "CPU")
                if isinstance(info, dict):
                    actual = str(info.get("device") or "?").upper()
                    model = str(info.get("model") or "CosyVoice2")
                    return (f"语音引擎：{model} · {actual} 就绪"
                            f"（已请求 {want}）", "ok")
                err = str(getattr(voice, "error", "") or "服务未启动")
                return f"CosyVoice 未连接（{want}）：{err[:70]}", "error"
            if bool(getattr(voice, "piper_available", False)):
                name = str(cfg.get("voice.piper_voice", "huayan-medium")
                           or "huayan-medium")
                return f"语音引擎：Piper · {name} 就绪", "ok"
            err = str(getattr(voice, "error", "")
                      or "运行时或音色文件缺失")
            return f"Piper 语音不可用：{err[:80]}", "error"
        except Exception as exc:
            return "语音引擎状态读取失败：" + str(exc)[:60], "error"

    def _send_voice_status(self) -> None:
        text, severity = self._voice_status_spec()
        self._send({"type": "voice-status", "text": text,
                    "severity": severity})

    def _probe_voice_status_async(self, force: bool = False) -> None:
        """Refresh CosyVoice/MeloTTS cache off the Tk thread."""
        if not self._opened:
            return
        try:
            backend = str(self.app.cfg.get("voice.backend", "piper")
                          or "piper").lower()
        except Exception:
            backend = "piper"
        if backend not in ("cosyvoice", "melotts"):
            return
        if self._voice_probe_running:
            return
        now = time.time()
        if (not force and backend == self._voice_probe_backend
                and now - float(self._voice_probe_at or 0.0) < 8.0):
            return
        voice = getattr(self.app, "voice", None)
        if voice is None:
            return
        self._voice_probe_running = True
        self._voice_probe_backend = backend
        self._voice_probe_at = now

        def work() -> None:
            try:
                if backend == "cosyvoice":
                    voice.cosyvoice_status(max_age=1.5)
                else:
                    voice.melotts_status(max_age=1.5)
            except Exception:
                pass

            def done() -> None:
                self._voice_probe_running = False
                self._send_voice_status()

            try:
                self.app.post(done)
            except Exception:
                self._voice_probe_running = False

        try:
            threading.Thread(target=work, daemon=True).start()
        except Exception:
            self._voice_probe_running = False

    def _local_field(self, p: dict) -> None:
        action = str(p.get("action") or "")
        field = str(p.get("field") or "")
        if field not in ("ggufPath", "visionMainInput", "mmprojInput"):
            return
        cfg = self.app.cfg
        if action == "browse":
            try:
                import tkinter.filedialog as filedialog
                if field == "mmprojInput":
                    title = "选择视觉模型 mmproj"
                    key = "chat.local.mmproj_path"
                    kind = "mmproj"
                elif field == "visionMainInput":
                    title = "选择视觉主模型"
                    key = "chat.local.vision_gguf_path"
                    kind = "vision"
                else:
                    title = "选择文案模型"
                    key = "chat.local.gguf_path"
                    kind = "text"
                current = str(cfg.get(key, "") or "").strip()
                opts = {"parent": self.app.root, "title": title,
                        "filetypes": [("GGUF 模型", "*.gguf"), ("所有文件", "*.*")]}
                if current:
                    try:
                        from pathlib import Path
                        parent = Path(current).expanduser().parent
                        if parent.is_dir():
                            opts["initialdir"] = str(parent)
                    except Exception:
                        pass
                path = filedialog.askopenfilename(**opts)
            except Exception:
                path = ""
            if not path:
                return
            cfg.set(key, path)
            if kind == "vision":
                self._pair_vision_file("main")
            elif kind == "mmproj":
                self._pair_vision_file("mmproj")
            cfg.save()
        elif action == "clear":
            key = {
                "ggufPath": "chat.local.gguf_path",
                "visionMainInput": "chat.local.vision_gguf_path",
                "mmprojInput": "chat.local.mmproj_path",
            }[field]
            cfg.set(key, "")
            cfg.save()
        else:
            return
        self._send_local_state()

    def _pair_vision_file(self, source: str) -> None:
        """Pair the vision main GGUF with its mmproj in the same folder."""
        cfg = self.app.cfg
        from pathlib import Path
        if source == "main":
            main = str(cfg.get("chat.local.vision_gguf_path", "") or "").strip()
            if not main:
                return
            try:
                folder = Path(main).parent
                candidates = [p for p in folder.glob("*mmproj*.gguf")
                              if p.is_file()]
            except Exception:
                candidates = []
            if not candidates:
                return
            candidates.sort(key=lambda item: item.name.lower())
            cfg.set("chat.local.mmproj_path", str(candidates[0]))
            return
        if source != "mmproj":
            return
        mmproj = str(cfg.get("chat.local.mmproj_path", "") or "").strip()
        if not mmproj:
            return
        try:
            folder = Path(mmproj).parent
            candidates = [p for p in folder.glob("*.gguf")
                          if p.is_file() and "mmproj" not in p.name.lower()]
        except Exception:
            candidates = []
        if not candidates:
            return
        try:
            candidates.sort(key=lambda item: item.stat().st_size, reverse=True)
        except OSError:
            pass
        cfg.set("chat.local.vision_gguf_path", str(candidates[0]))

    def _local_action(self, p: dict) -> None:
        action = str(p.get("action") or "")
        cfg = self.app.cfg
        # Persist paths typed directly into the design fields.
        if "gguf" in p:
            gguf = str(p.get("gguf") or "").strip()
            if gguf != str(cfg.get("chat.local.gguf_path", "") or ""):
                cfg.set("chat.local.gguf_path", gguf)
        if "mmproj" in p:
            mmproj = str(p.get("mmproj") or "").strip()
            if mmproj != str(cfg.get("chat.local.mmproj_path", "") or ""):
                cfg.set("chat.local.mmproj_path", mmproj)
        if "vision" in p:
            vision = str(p.get("vision") or "").strip()
            if vision != str(cfg.get("chat.local.vision_gguf_path", "") or ""):
                cfg.set("chat.local.vision_gguf_path", vision)
        title_map = {"loadModelBtn": "正在加载模型…",
                     "unloadModelBtn": "已卸载模型",
                     "downloadModelBtn": "准备下载推荐模型…",
                     "prepareRuntimeBtn": "检查运行时…",
                     "apply-compute": "已应用资源"}
        if action in ("loadModelBtn", "unloadModelBtn", "downloadModelBtn",
                      "prepareRuntimeBtn", "apply-compute"):
            cfg.save()
        if action == "unloadModelBtn":
            # proc.wait() can block for several seconds per llama-server.
            # Do that work off the Tk thread so the whole UI stays responsive.
            self._unload_local_async()
            return
        if action in ("loadModelBtn", "unloadModelBtn", "prepareRuntimeBtn",
                      "apply-compute"):
            self._local_progress_text = ""
            self._local_error_text = ""
        try:
            if action == "loadModelBtn":
                path = str(cfg.get("chat.local.gguf_path", "") or "").strip()
                vision_path = str(cfg.get("chat.local.vision_gguf_path", "") or "").strip()
                if not path and not vision_path:
                    self.toast("请先选择文案模型或视觉主模型")
                    return
                self.app.load_local_model(path)
            elif action == "downloadModelBtn":
                self.app.download_recommended_model()
            elif action == "prepareRuntimeBtn":
                self.app.prepare_runtime()
            elif action == "apply-compute":
                cpu = int(float(p.get("cpu") or 0))
                memory = int(float(p.get("memory") or 0))
                gpu = int(float(p.get("gpu") or 0))
                self.app.set_local_compute(cpu, memory, gpu, reload=True)
            else:
                return
        except Exception as exc:
            self._local_loading = False
            self.toast("操作失败：" + str(exc))
            self._record_unknown(p)
            return
        if action in ("loadModelBtn", "apply-compute"):
            try:
                self._local_loading = bool(getattr(self.app.llm, "loading", False))
            except Exception:
                self._local_loading = False
        self.toast(title_map.get(action, ""))
        self.root_later_send_local()

    def _unload_local_async(self) -> None:
        if self._unload_running:
            self.toast("正在卸载模型，请稍候…")
            return
        try:
            loading = bool(getattr(self.app.llm, "loading", False))
        except Exception:
            loading = False
        if loading:
            self.toast("模型正在加载，请稍后再卸载")
            return
        self._unload_running = True
        self._local_loading = False
        self._local_progress_text = "正在卸载模型…"
        self._local_error_text = ""
        self.toast("正在卸载模型…")
        self._send_local_status()

        def worker() -> None:
            error = ""
            try:
                self.app.llm.unload_local()
            except Exception as exc:  # noqa: BLE001
                error = str(exc)

            def done() -> None:
                self._unload_running = False
                if error:
                    self.on_local_error(error)
                    return
                try:
                    self.app.refresh_backend_status()
                except Exception:
                    pass
                try:
                    self.app.brain.say("本地模型先休息啦。", 4)
                except Exception:
                    pass
                self._local_progress_text = ""
                self._local_error_text = ""
                self._send_local_state()
                self.toast("已卸载模型")

            try:
                self.app.post(done)
            except Exception:
                done()

        threading.Thread(target=worker, daemon=True).start()

    def root_later_send_local(self) -> None:
        try:
            self.app.root.after(250, self._send_local_state)
        except Exception:
            pass

    def _switch_gpu(self, index: int) -> None:
        def done(ok: bool, message: str) -> None:
            try:
                self.toast(str(message))
            except Exception:
                pass
            try:
                self.app.root.after(150, self._send_local_state)
                self.app.root.after(150, self._send_local_hardware)
            except Exception:
                pass
        try:
            starter = getattr(self.app, "switch_model_gpu", None)
            if callable(starter):
                starter(int(index), progress=lambda *_args: None, done=done)
            else:
                self.app.cfg.set("chat.local.gpu_index", int(index))
                self.app.cfg.save()
                self._send_local_state()
                self._send_local_hardware()
        except Exception as exc:
            self.toast("切换显卡失败：" + str(exc))
            self._send_local_state()
            self._send_local_hardware()

    # ---------------------------------------------------------- GPU switch
    def _gpu_label(self, index: int) -> str:
        try:
            devices = list(self.app.cached_gpu_devices() or [])
        except Exception:
            devices = []
        if int(index) < 0:
            return "CPU 模式"
        for device in devices:
            try:
                if int(device.get("index")) == int(index):
                    gb = round(float(device.get("vram_mb", 0) or 0) / 1024.0)
                    return f"{index} · {device.get('name', 'GPU')} · {gb} GB"
            except Exception:
                continue
        return f"{index}"

    def _open_gpu_dialog(self, target_index: int) -> None:
        self._close_gpu_dialog()
        self._gpu_target_index = int(target_index)
        self._prepare_dialog_bg(GPU_DIALOG_ID)
        self._gpu_dialog_open = bool(self.app.webui.open(
            GPU_DIALOG_ID, "settings-gpu-switch.html",
            x=self._x - DIALOG_OFFSCREEN, y=self._y - DIALOG_OFFSCREEN,
            width=self._w, height=self._h, min_width=640, min_height=480, title="设置",
            frameless=True, show_in_taskbar=False, transparent=False,
            no_activate=True, topmost=True,
            on_event=self._on_gpu_dialog_event))
        self._sync_drag_lock()

    def _close_gpu_dialog(self) -> None:
        if not self._gpu_dialog_open:
            return
        self._gpu_dialog_open = False
        try:
            self.app.webui.close(GPU_DIALOG_ID)
        except Exception:
            pass
        self._sync_drag_lock()

    def _on_gpu_dialog_event(self, event: dict) -> None:
        kind = event.get("event")
        if kind == "closed":
            self._gpu_dialog_open = False
            self._sync_drag_lock()
            self._send_local_state()
            self._send_local_hardware()
            return
        if kind != "message":
            return
        payload = event.get("payload")
        if not isinstance(payload, dict):
            return
        typ = payload.get("type")
        if typ == "ready":
            self._mark_dialog_ready(GPU_DIALOG_ID)
            self._push_gpu_dialog_state()
        elif typ == "gpu-confirm":
            self._confirm_gpu_switch()
        elif typ == "dialog-cancel":
            self._close_gpu_dialog()
            self._send_local_state()
            self._send_local_hardware()

    def _push_gpu_dialog_state(self) -> None:
        if not self._gpu_dialog_open:
            return
        target = self._gpu_target_index
        try:
            current = int(self.app.safe_selected_gpu_index())
        except Exception:
            current = -1
        current_label = self._gpu_label(current)
        target_label = self._gpu_label(target)
        self.app.webui.post(GPU_DIALOG_ID, {
            "type": "gpu-dialog",
            "current": current_label,
            "target": target_label,
            "precheck": "正在检查目标显卡的可用显存…",
        })

        def work() -> None:
            text = ""
            try:
                info = self.app.gpu_switch_precheck(target)
                text = str(info.get("text", "") or "")
            except Exception:
                text = ""

            def apply() -> None:
                if not self._gpu_dialog_open:
                    return
                self.app.webui.post(GPU_DIALOG_ID, {
                    "type": "gpu-dialog",
                    "current": current_label,
                    "target": target_label,
                    "precheck": text,
                })

            self.app.post(apply)

        threading.Thread(target=work, daemon=True).start()

    def _confirm_gpu_switch(self) -> None:
        target = self._gpu_target_index
        def progress(text: str, percent: int = 0) -> None:
            try:
                value = str(text or "")
                if percent:
                    value += f" {int(percent)}%"
                if self._gpu_dialog_open:
                    self.app.webui.post(GPU_DIALOG_ID,
                                        {"type": "gpu-progress", "text": value})
            except Exception:
                pass
        def done(ok: bool, message: str) -> None:
            try:
                self.toast(str(message))
            except Exception:
                pass
            if ok:
                try:
                    self.app.brain.say(
                        "换好显卡啦，大肥鱼重新加载完成～", 5)
                except Exception:
                    pass
                self._close_gpu_dialog()
            else:
                try:
                    if self._gpu_dialog_open:
                        self.app.webui.post(GPU_DIALOG_ID,
                                            {"type": "gpu-progress", "text": str(message)})
                except Exception:
                    pass
            self._send_local_state()
            self._send_local_hardware()
        try:
            starter = getattr(self.app, "switch_model_gpu", None)
            if callable(starter):
                starter(int(target), progress=progress, done=done)
            else:
                self._switch_gpu(target)
        except Exception as exc:
            try:
                self.app.webui.post(GPU_DIALOG_ID,
                                    {"type": "gpu-progress", "text": "切换失败：" + str(exc)})
            except Exception:
                pass

    # ------------------------------------------------------- local services
    def _schedule_services(self) -> None:
        if self._services_job is not None or not self._opened:
            return
        self._services_job = self.app.root.after(1000, self._services_tick)

    def _services_tick(self) -> None:
        self._services_job = None
        if not self._opened:
            return
        # Health probes are only useful while the local-service panel is on
        # screen.  Other settings pages must not scan service files/ports in
        # the background every 1.6 seconds.
        if self._page == "model":
            self._send_services(refresh=True)
        self._services_job = self.app.root.after(1600, self._services_tick)

    def _send_services(self, *, refresh: bool = False) -> None:
        service = getattr(self.app, "local_services", None)
        if service is None or not callable(getattr(service, "snapshot", None)):
            self._send({"type": "services", "items": [],
                        "ready": 0, "pending": 0})
            return
        try:
            if refresh and callable(getattr(service, "refresh", None)):
                service.refresh()
            items = list(service.snapshot() or [])
            ready = int(service.ready_count() or 0)
            pending = int(service.pending_count() or 0)
        except Exception:
            items, ready, pending = [], 0, 0
        self._send({"type": "services", "items": items,
                    "ready": ready, "pending": pending})

    def _service_action(self, p: dict) -> None:
        service = getattr(self.app, "local_services", None)
        key = str(p.get("key") or "")
        label = str(p.get("label") or "")
        if service is None or not key:
            return
        if label == "说明":
            try:
                hint = service.hint(key) if callable(getattr(service, "hint", None)) else ""
            except Exception:
                hint = ""
            self.toast(hint or "ComfyUI 需要手动安装，请参考 README-ComfyUI.md。")
            try:
                self.app.root.after(250, lambda: self._send_services(refresh=True))
            except Exception:
                pass
            return
        action = {"部署": "deploy", "启动": "start",
                  "停止": "stop", "取消": "stop"}.get(label)
        if action is None:
            self._record_unknown(p)
            return
        try:
            if action == "deploy":
                service.deploy(key)
            elif action == "start":
                service.start(key)
            else:
                service.stop(key)
        except Exception as exc:
            self.toast("本地服务操作失败：" + str(exc))
            return
        self.toast("已执行：" + label)
        try:
            self.app.root.after(250, lambda: self._send_services(refresh=True))
        except Exception:
            pass

    def _service_deploy_all(self) -> None:
        service = getattr(self.app, "local_services", None)
        if service is None:
            return
        try:
            count = int(service.deploy_all_pending() or 0)
        except Exception as exc:
            self.toast("一键部署失败：" + str(exc))
            return
        self.toast("已开始部署" if count else "所有可自动部署的本地服务均已部署")
        try:
            self.app.root.after(250, lambda: self._send_services(refresh=True))
        except Exception:
            pass

    # ------------------------------------------------------- control dialog
    def _close_control_dialog(self) -> None:
        if not self._control_dialog_open:
            return
        self._control_dialog_open = False
        try:
            self.app.webui.close(CONTROL_DIALOG_ID)
        except Exception:
            pass
        self._sync_drag_lock()

    def _open_control_dialog(self, index: int | None = None) -> None:
        entries = []
        try:
            entries = computer_control.load_whitelist()
        except Exception:
            pass
        entry = None
        if index is not None and 0 <= index < len(entries):
            entry = entries[index]
        self._close_control_dialog()
        self._control_edit_index = index if entry is not None else None
        self._prepare_dialog_bg(CONTROL_DIALOG_ID)
        self._control_dialog_open = bool(self.app.webui.open(
            CONTROL_DIALOG_ID, "settings-control-add.html",
            x=self._x - DIALOG_OFFSCREEN, y=self._y - DIALOG_OFFSCREEN,
            width=self._w, height=self._h, min_width=640, min_height=480, title="设置",
            frameless=True, show_in_taskbar=False, transparent=False,
            no_activate=True, topmost=True,
            on_event=self._on_control_dialog_event))
        self._sync_drag_lock()

    def _on_control_dialog_event(self, event: dict) -> None:
        kind = event.get("event")
        if kind == "closed":
            self._control_dialog_open = False
            self._sync_drag_lock()
            return
        if kind != "message":
            return
        payload = event.get("payload")
        if not isinstance(payload, dict):
            return
        typ = payload.get("type")
        if typ == "ready":
            self._mark_dialog_ready(CONTROL_DIALOG_ID)
            self._push_control_dialog_state()
        elif typ == "control-save":
            self._save_control_dialog(payload)
        elif typ == "dialog-cancel":
            self._close_control_dialog()
        elif typ == "browse-control":
            self._browse_control_path()

    def _push_control_dialog_state(self) -> None:
        if not self._control_dialog_open:
            return
        entries = []
        try:
            entries = computer_control.load_whitelist()
        except Exception:
            pass
        index = self._control_edit_index
        entry = entries[index] if index is not None and 0 <= index < len(entries) else None
        if entry is None:
            data = {"editing": False, "name": "", "alias": "", "path": "",
                    "perms": ["launch", "focus", "close", "media", "volume"]}
        else:
            aliases = [a for a in entry.aliases if a and a != entry.name]
            data = {"editing": True, "name": entry.name,
                    "alias": "、".join(aliases), "path": entry.exe,
                    "perms": sorted(entry.actions)}
        self.app.webui.post(CONTROL_DIALOG_ID,
                            {"type": "control-dialog", **data})

    def _browse_control_path(self) -> None:
        try:
            import tkinter.filedialog as filedialog
            path = filedialog.askopenfilename(
                parent=self.app.root, title="选择允许控制的程序",
                filetypes=[("Windows 程序", "*.exe"), ("所有文件", "*.*")])
        except Exception:
            path = ""
        if not path:
            return
        controls = {"programPath": path}
        # Fill the path and, when empty, the program name (JS checks value).
        self.app.webui.post(CONTROL_DIALOG_ID, {
            "type": "state",
            "controls": controls,
        })
        self.app.webui.evaluate(CONTROL_DIALOG_ID, (
            "(function(){var p=document.getElementById('programPath');"
            "var n=document.getElementById('programName');"
            "if(p)p.value=" + repr(str(path)) + ";"
            "if(n&&!n.value){var v=" + repr(Path(path).stem) + ";n.value=v;}"
            "})();"))

    def _save_control_dialog(self, p: dict) -> None:
        name = str(p.get("name") or "").strip()
        exe = str(p.get("path") or "").strip()
        perms = {str(x) for x in (p.get("perms") or []) if str(x)}
        if not name or not exe:
            self.app.webui.post(CONTROL_DIALOG_ID,
                                {"type": "toast", "text": "请填写程序名称和可执行文件路径"})
            return
        if not perms:
            self.app.webui.post(CONTROL_DIALOG_ID,
                                {"type": "toast", "text": "至少允许一种操作"})
            return
        entries = []
        try:
            entries = computer_control.load_whitelist()
        except Exception:
            pass
        editing = bool(p.get("editing"))
        index = self._control_edit_index
        old = entries[index] if editing and index is not None and 0 <= index < len(entries) else None
        aliases = [name]
        for value in re.split(r"[,，、\s]+", str(p.get("alias") or "")):
            value = value.strip()
            if value and value not in aliases:
                aliases.append(value)
        titles = list(old.window_titles) if old is not None else []
        for value in [name, *aliases]:
            if value not in titles:
                titles.append(value)
        updated = computer_control.ProgramEntry(
            name=name, aliases=aliases, exe=exe,
            install_dir=str(Path(exe).parent),
            actions=perms, window_titles=titles,
        )
        if old is not None:
            entries[index] = updated
        else:
            entries.append(updated)
        try:
            computer_control.save_whitelist(entries)
        except Exception as exc:
            self.app.webui.post(CONTROL_DIALOG_ID,
                                {"type": "toast", "text": "保存失败：" + str(exc)})
            return
        self._close_control_dialog()
        self._send_control_list()
        self.toast("已保存白名单")

    # ------------------------------------------------------- persona dialogs
    def _close_persona_dialogs(self) -> None:
        if self._persona_dialog_open:
            self._persona_dialog_open = False
            try:
                self.app.webui.close(PERSONA_DIALOG_ID)
            except Exception:
                pass
        if self._persona_preview_open:
            self._persona_preview_open = False
            try:
                self.app.webui.close(PERSONA_PREVIEW_ID)
            except Exception:
                pass
        self._sync_drag_lock()

    def _open_persona_dialog(self, pid: str | None = None) -> None:
        self._close_persona_dialogs()
        self._persona_dialog_editing = pid is not None
        self._persona_dialog_id = pid
        self._prepare_dialog_bg(PERSONA_DIALOG_ID)
        self._persona_dialog_open = bool(self.app.webui.open(
            PERSONA_DIALOG_ID, "settings-persona-add.html",
            x=self._x - DIALOG_OFFSCREEN, y=self._y - DIALOG_OFFSCREEN,
            width=self._w, height=self._h, min_width=640, min_height=480, title="设置",
            frameless=True, show_in_taskbar=False, transparent=False,
            no_activate=True, topmost=True,
            on_event=self._on_persona_dialog_event))
        self._sync_drag_lock()

    def _open_persona_preview(self, pid: str | None = None) -> None:
        self._close_persona_dialogs()
        self._persona_preview_default = pid is None
        self._persona_preview_id = pid
        self._prepare_dialog_bg(PERSONA_PREVIEW_ID)
        self._persona_preview_open = bool(self.app.webui.open(
            PERSONA_PREVIEW_ID, "settings-persona-preview.html",
            x=self._x - DIALOG_OFFSCREEN, y=self._y - DIALOG_OFFSCREEN,
            width=self._w, height=self._h, min_width=640, min_height=480, title="设置",
            frameless=True, show_in_taskbar=False, transparent=False,
            no_activate=True, topmost=True,
            on_event=self._on_persona_preview_event))
        self._sync_drag_lock()

    def _on_persona_dialog_event(self, event: dict) -> None:
        kind = event.get("event")
        if kind == "closed":
            self._persona_dialog_open = False
            self._sync_drag_lock()
            return
        if kind != "message":
            return
        payload = event.get("payload")
        if not isinstance(payload, dict):
            return
        typ = payload.get("type")
        if typ == "ready":
            self._mark_dialog_ready(PERSONA_DIALOG_ID)
            self._push_persona_dialog_state()
        elif typ == "persona-save":
            self._save_persona_dialog(payload)
        elif typ == "dialog-cancel":
            self._close_persona_dialogs()

    def _push_persona_dialog_state(self) -> None:
        if not self._persona_dialog_open:
            return
        item = self.app.cfg.persona(self._persona_dialog_id or "")
        if item is None:
            data = {"editing": False, "name": "", "detail": ""}
        else:
            data = {"editing": True, "name": str(item.get("name", "")),
                    "detail": str(item.get("detail", ""))}
        self.app.webui.post(PERSONA_DIALOG_ID,
                            {"type": "persona-dialog", **data})

    def _save_persona_dialog(self, p: dict) -> None:
        name = str(p.get("name") or "").strip()
        detail = str(p.get("detail") or "").strip()
        if not name:
            self.app.webui.post(PERSONA_DIALOG_ID,
                                {"type": "toast", "text": "请填写人设名称"})
            return
        try:
            if self._persona_dialog_editing and self.app.cfg.persona(
                    self._persona_dialog_id or "") is not None:
                self.app.cfg.update_persona(self._persona_dialog_id or "",
                                            name, detail)
            else:
                self.app.cfg.add_persona(name, detail)
            self.app.cfg.save()
        except Exception as exc:
            self.app.webui.post(PERSONA_DIALOG_ID,
                                {"type": "toast", "text": "保存失败：" + str(exc)})
            return
        self._close_persona_dialogs()
        self._send_personas()
        self.toast("已保存人设")

    def _on_persona_preview_event(self, event: dict) -> None:
        kind = event.get("event")
        if kind == "closed":
            self._persona_preview_open = False
            self._sync_drag_lock()
            return
        if kind != "message":
            return
        payload = event.get("payload")
        if not isinstance(payload, dict):
            return
        typ = payload.get("type")
        if typ == "ready":
            self._mark_dialog_ready(PERSONA_PREVIEW_ID)
            self._push_persona_preview_state()
        elif typ == "persona-preview-save":
            self._save_persona_preview(payload)
        elif typ == "dialog-cancel":
            self._close_persona_dialogs()

    def _push_persona_preview_state(self) -> None:
        if not self._persona_preview_open:
            return
        if self._persona_preview_default:
            data = {"title": "默认人设预览", "name": "默认人设",
                    "detail": default_persona_text(), "editable": True}
        else:
            item = self.app.cfg.persona(self._persona_preview_id or "") or {}
            data = {"title": "人设预览",
                    "name": str(item.get("name", "人设")),
                    "detail": str(item.get("detail", "")), "editable": False}
        self.app.webui.post(PERSONA_PREVIEW_ID,
                            {"type": "persona-preview", **data})

    def _save_persona_preview(self, p: dict) -> None:
        if self._persona_preview_default:
            detail = str(p.get("detail") or "").strip()
            if not detail:
                self.app.webui.post(PERSONA_PREVIEW_ID,
                                    {"type": "toast", "text": "默认人设内容不能为空"})
                return
            try:
                path = system_atlas_dir() / "默认人设.txt"
                path.write_text(detail + "\n", encoding="utf-8")
                try:
                    default_persona_text.cache_clear()
                except Exception:
                    pass
            except Exception as exc:
                self.app.webui.post(PERSONA_PREVIEW_ID,
                                    {"type": "toast", "text": "保存失败：" + str(exc)})
                return
            self.toast("默认人设已保存")
        self._close_persona_dialogs()

    def _schedule_stats(self) -> None:
        if self._stats_job is not None:
            return
        if not self._opened:
            return
        self._stats_job = self.app.root.after(1300, self._stats_tick)

    def _stats_tick(self) -> None:
        self._stats_job = None
        if not self._opened:
            return
        self._send_stats()
        self._send_emotion()
        if self._page == "model":
            self._send_local_status()
        if self._page == "model" and bool(self.app.cfg.get("link.enabled", False)):
            self._send_link_state()
        self._stats_job = self.app.root.after(1500, self._stats_tick)

    # ------------------------------------------------------------- action mapping
    def _record_unknown(self, payload: dict) -> None:
        self._unknown.append(payload)
        if len(self._unknown) > 80:
            del self._unknown[:40]

    def _on_switch(self, p: dict) -> None:
        page = str(p.get("page") or "")
        label = str(p.get("label") or "")
        ident = str(p.get("id") or "")
        value = bool(p.get("value"))
        app = self.app
        try:
            if page == "model" and (p.get("kind") == "persona"
                                    or ident.startswith("personaSwitch")):
                rid = str(p.get("rid") or "")
                target = "" if rid in ("", "__default__") else rid
                if value:
                    app.cfg.set_active_persona(target)
                elif str(app.cfg.get("active_persona", "") or "") == target:
                    app.cfg.set_active_persona("")
                app.cfg.save()
                self._send_personas()
                return
            if page == "appearance":
                if label == "开机自启宠物":
                    app.set_autostart(value)
                elif label == "置顶宠物":
                    app.set_topmost(value)
                elif label == "聊天表情包":
                    app.set_chat_stickers(value)
                elif label == "截图隐藏宠物":
                    app.set_hide_from_capture(value)
                elif label == "宠物免打扰":
                    app.set_do_not_disturb(value)
                elif label == "显示气泡文案":
                    app.set_show_bubbles(value)
                elif label == "自动动作":
                    app.set_auto_action(value)
                elif label == "宠物语音":
                    app.set_voice_enabled(value)
                else:
                    self._record_unknown(p)
            elif page == "memory":
                key = {"longMemorySwitch": "memory.enabled",
                       "proactiveSwitch": "proactive.enabled",
                       "trialSwitch": "proactive.dry_run"}.get(ident)
                if key is None:
                    key = {"长期记忆": "memory.enabled",
                           "学习聊天": "memory.auto_learn",
                           "关时回忆": "memory.recall",
                           "主动搭话": "proactive.enabled",
                           "试运行": "proactive.dry_run"}.get(label)
                if key:
                    app.cfg.set(key, value)
                    app.cfg.save()
                    try:
                        if key.startswith("proactive."):
                            app.proactive.settings_changed()
                        else:
                            app.memory.settings_changed()
                    except Exception:
                        pass
                    if key.startswith("proactive."):
                        self._send_proactive_state()
                else:
                    self._record_unknown(p)
            elif page == "overview":
                if p.get("rid"):
                    app.cfg.set_reminder(str(p["rid"]), enabled=value)
                    app.cfg.save()
                else:
                    self._record_unknown(p)
            elif page == "model":
                engine = str(app.cfg.get("chat.engine", "auto") or "auto")
                if ident == "networkSwitch":
                    app.set_network_enabled(value)
                elif ident == "petModeSwitch":
                    if value:
                        app.set_engine("offline")
                    else:
                        # At least one of the three mutually exclusive modes
                        # must stay active.  Previously this silently snapped
                        # back to "on", which looked like an ignored click.
                        self.toast("请先开启「本地模式」或「在线模式」，再关闭宠物模式")
                elif ident == "onlineModeSwitch":
                    local_on = engine in ("local", "auto")
                    if value:
                        app.set_engine("auto" if local_on else "online")
                    else:
                        app.set_engine("local" if local_on else "offline")
                    try:
                        app.brain.say(
                            "大肥鱼可以使用网络模型了！" if value
                            else "大肥鱼已关闭网络模型功能。", 5)
                    except Exception:
                        pass
                elif ident == "localModeSwitch":
                    online_on = engine in ("online", "auto")
                    if value:
                        app.set_engine("auto" if online_on else "local")
                    else:
                        app.set_engine("online" if online_on else "offline")
                    try:
                        app.brain.say(
                            "大肥鱼可以读取本地模型了！" if value
                            else "大肥鱼已关闭本地模型功能。", 5)
                    except Exception:
                        pass
                elif ident == "gpuAccelSwitch":
                    # Applied together with 应用资源, matching the 1.0 page.
                    return
                elif ident == "linkModeSwitch":
                    ok = app.set_link_enabled(value)
                    if not ok:
                        self.toast("关联服务启动失败：" +
                                   (app.link_mode.error or "端口被占用"))
                    self._send_link_state()
                else:
                    self._record_unknown(p)
                self._send_model_state()
            else:
                self._record_unknown(p)
        except Exception:
            self._record_unknown(p)

    # ----------------------------------------------------------- link pairing
    @staticmethod
    def _format_pair_code(code: str) -> str:
        text = str(code or "")
        if len(text) == 6:
            return text[:3] + " " + text[3:]
        return text

    def _link_service(self):
        return getattr(self.app, "link_mode", None)

    def _open_pair_qr(self) -> None:
        if not self._opened:
            return
        if self._pair_confirm_open:
            return
        if not bool(self.app.cfg.get("link.enabled", False)):
            self.toast("请先开启关联模式")
            return
        service = self._link_service()
        if service is None:
            self.toast("关联服务不可用")
            return
        self._close_pair_qr()
        session = service.create_pairing_session()
        if not session:
            self.toast("关联服务启动失败：" +
                       (getattr(service, "error", "") or "端口被占用"))
            self._send_link_state()
            return
        self._prepare_dialog_bg(PAIR_QR_ID)
        self._pair_qr_open = bool(self.app.webui.open(
            PAIR_QR_ID, "settings-pair-qr.html",
            x=self._x - DIALOG_OFFSCREEN, y=self._y - DIALOG_OFFSCREEN,
            width=self._w, height=self._h, min_width=640, min_height=480,
            title="关联手机", frameless=True, show_in_taskbar=False,
            transparent=False, no_activate=True, topmost=True,
            on_event=self._on_pair_qr_event))
        if not self._pair_qr_open:
            service.invalidate_pairing_session()
            self.toast("二维码页面打开失败")
        self._sync_drag_lock()

    def _close_pair_qr(self, *, invalidate_session: bool = True) -> None:
        was_open = self._pair_qr_open
        self._pair_qr_open = False
        if was_open:
            try:
                self.app.webui.close(PAIR_QR_ID)
            except Exception:
                pass
        if invalidate_session:
            service = self._link_service()
            if service is not None:
                try:
                    service.invalidate_pairing_session()
                except Exception:
                    pass
        self._sync_drag_lock()

    def _on_pair_qr_event(self, event: dict) -> None:
        kind = event.get("event")
        if kind == "closed":
            if self._pair_qr_open:
                self._pair_qr_open = False
                service = self._link_service()
                if service is not None:
                    try:
                        service.invalidate_pairing_session()
                    except Exception:
                        pass
                self._sync_drag_lock()
            return
        if kind != "message":
            return
        payload = event.get("payload")
        if not isinstance(payload, dict):
            return
        typ = str(payload.get("type") or "")
        label = str(payload.get("label") or "")
        if typ == "ready":
            self._mark_dialog_ready(PAIR_QR_ID)
            self.app.root.after(80, self._send_pair_qr_state)
        elif typ in ("pair-qr-close",) or (
                typ == "click" and label in ("完成",)):
            self._close_pair_qr()
        elif typ in ("pair-qr-copy",) or (
                typ == "click" and label == "复制配对码"):
            self._copy_pair_code()

    def _send_pair_qr_state(self) -> None:
        if not self._pair_qr_open:
            return
        service = self._link_service()
        if service is None:
            return
        session = service.current_session_public()
        if session is None:
            payload = {"type": "pair-qr-state", "expired": True,
                       "expires_in": 0}
        else:
            payload = {"type": "pair-qr-state", "expired": False}
            payload.update(session)
        try:
            self.app.webui.post(PAIR_QR_ID, payload)
        except Exception:
            pass

    def _copy_pair_code(self) -> None:
        service = self._link_service()
        if service is None:
            return
        session = service.current_session_public()
        if not session:
            return
        try:
            self.app.root.clipboard_clear()
            self.app.root.clipboard_append(str(session.get("code") or ""))
            self.app.root.update_idletasks()
        except Exception:
            pass
        try:
            self.app.webui.post(PAIR_QR_ID, {"type": "pair-qr-copied"})
        except Exception:
            pass

    def show_link_pair_request(self, request_id: str) -> bool:
        if not self._opened:
            return False
        service = self._link_service()
        if service is None:
            return False
        request = service.get_request(request_id)
        if not request or request.get("status") != "pending":
            return False
        self._close_pair_qr()
        self._close_pair_confirm(reject_pending=True,
                                 reason="superseded_by_new_request")
        self._pair_confirm_request_id = str(request_id)
        self._prepare_dialog_bg(PAIR_CONFIRM_ID)
        self._pair_confirm_open = bool(self.app.webui.open(
            PAIR_CONFIRM_ID, "settings-pair-confirm.html",
            x=self._x - DIALOG_OFFSCREEN, y=self._y - DIALOG_OFFSCREEN,
            width=self._w, height=self._h, min_width=640, min_height=480,
            title="关联手机", frameless=True, show_in_taskbar=False,
            transparent=False, no_activate=True, topmost=True,
            on_event=self._on_pair_confirm_event))
        if not self._pair_confirm_open:
            self._pair_confirm_request_id = ""
            try:
                service.reject_request(request_id, "confirm_window_failed")
            except Exception:
                pass
            self.toast("关联确认窗口打开失败")
            self._sync_drag_lock()
            return False
        self._sync_drag_lock()
        self._schedule_pair_confirm_poll()
        return True

    def _close_pair_confirm(self, *, reject_pending: bool = True,
                            reason: str = "rejected_on_pc") -> None:
        job = self._pair_confirm_job
        self._pair_confirm_job = None
        if job is not None:
            try:
                self.app.root.after_cancel(job)
            except Exception:
                pass
        request_id = self._pair_confirm_request_id
        request_id = str(request_id or "")
        self._pair_confirm_request_id = ""
        was_open = self._pair_confirm_open
        self._pair_confirm_open = False
        if was_open:
            try:
                self.app.webui.close(PAIR_CONFIRM_ID)
            except Exception:
                pass
        if reject_pending and request_id:
            service = self._link_service()
            if service is not None:
                try:
                    service.reject_request(request_id, reason)
                except Exception:
                    pass
        self._sync_drag_lock()

    def close_link_overlays(self) -> None:
        self._close_pair_confirm(
            reject_pending=True, reason="settings_window_closed")
        self._close_pair_qr(invalidate_session=True)

    def _schedule_pair_confirm_poll(self) -> None:
        if self._pair_confirm_job is not None:
            return
        if not self._pair_confirm_open:
            return
        self._pair_confirm_job = self.app.root.after(
            1000, self._poll_pair_confirm)

    def _poll_pair_confirm(self) -> None:
        self._pair_confirm_job = None
        if not self._pair_confirm_open:
            return
        service = self._link_service()
        request_id = self._pair_confirm_request_id
        if service is None or not request_id:
            self._close_pair_confirm(reject_pending=False)
            return
        try:
            request = service.get_request(request_id)
        except Exception:
            request = None
        if request is None or request.get("status") != "pending":
            if request is not None:
                status = str(request.get("status") or "")
                if status != "approved":
                    self.toast("关联请求已结束：" + status)
            self._close_pair_confirm(reject_pending=False)
            self._send_link_state()
            return
        self._schedule_pair_confirm_poll()

    def _on_pair_confirm_event(self, event: dict) -> None:
        kind = event.get("event")
        if kind == "closed":
            if self._pair_confirm_open:
                request_id = str(self._pair_confirm_request_id or "")
                self._pair_confirm_open = False
                self._pair_confirm_request_id = ""
                job = self._pair_confirm_job
                self._pair_confirm_job = None
                if job is not None:
                    try:
                        self.app.root.after_cancel(job)
                    except Exception:
                        pass
                service = self._link_service()
                if request_id and service is not None:
                    try:
                        service.reject_request(
                            request_id, "confirm_window_closed")
                    except Exception:
                        pass
                self._sync_drag_lock()
                self._send_link_state()
            return
        if kind != "message":
            return
        payload = event.get("payload")
        if not isinstance(payload, dict):
            return
        typ = str(payload.get("type") or "")
        label = str(payload.get("label") or "")
        if typ == "ready":
            self._mark_dialog_ready(PAIR_CONFIRM_ID)
            self.app.root.after(80, self._send_pair_confirm_state)
        elif typ in ("pair-confirm-allow",) or (
                typ == "click" and label == "允许关联"):
            self._approve_link_request()
        elif typ in ("pair-confirm-reject", "pair-confirm-close") or (
                typ == "click" and label in ("拒绝", "")):
            self._reject_link_request()

    def _send_pair_confirm_state(self) -> None:
        if not self._pair_confirm_open:
            return
        service = self._link_service()
        request_id = str(self._pair_confirm_request_id or "")
        if service is None or not request_id:
            return
        request = service.get_request(request_id)
        if not request:
            return
        device = request.get("device") or {}
        if not isinstance(device, dict):
            device = {}
        platform = str(device.get("platform") or "").strip()
        pv = str(device.get("platform_version") or "").strip()
        av = str(device.get("app_version") or "").strip()
        meta_parts: list[str] = []
        if platform or pv:
            meta_parts.append((platform + " " + pv).strip())
        if av:
            meta_parts.append("大肥鱼 移动端 " + av)
        created = float(request.get("createdAt") or 0.0)
        age = max(0.0, time.time() - created)
        if age < 60:
            seen = "刚刚"
        else:
            try:
                seen = time.strftime("%H:%M", time.localtime(created))
            except Exception:
                seen = "刚刚"
        payload = {
            "type": "pair-confirm-state",
            "name": str(device.get("name") or "手机"),
            "meta": " · ".join(meta_parts),
            "ip": str(request.get("ip") or device.get("ip") or "—"),
            "code": self._format_pair_code(str(request.get("code") or "")),
            "time": seen,
            "mode": "同一 WiFi 直连",
        }
        try:
            self.app.webui.post(PAIR_CONFIRM_ID, payload)
        except Exception:
            pass

    def _approve_link_request(self) -> None:
        request_id = str(self._pair_confirm_request_id or "")
        service = self._link_service()
        if service is None or not request_id:
            return
        try:
            device = service.approve_request(request_id)
        except Exception:
            device = None
        self._close_pair_confirm(reject_pending=False)
        self._send_link_state()
        if device:
            self.toast("已关联手机：" + str(device.get("name") or "手机"))
        else:
            self.toast("关联请求已失效")

    def _reject_link_request(self) -> None:
        self._close_pair_confirm(reject_pending=True,
                                 reason="rejected_on_pc")
        self._send_link_state()

    def _on_slider(self, p: dict) -> None:
        out = str(p.get("out") or "")
        try:
            value = float(p.get("value"))
        except Exception:
            return
        app = self.app
        try:
            if out == "scaleOut":
                app.set_scale(SCALE_BASE * value / 100.0)
            elif out == "bubbleOut":
                app.set_bubble_scale(value / 100.0)
            elif out == "secondsOut":
                app.set_bubble_seconds(value)
            elif out == "actionOut":
                app.set_action_interval(value)
            elif out == "volumeOut":
                app.set_voice_volume(int(value))
            elif out == "rateOut":
                app.set_voice_rate(int(value))
            elif out == "halfOut":
                app.cfg.set("memory.half_life_days", int(value))
                app.cfg.save()
            elif out == "dailyOut":
                app.cfg.set("memory.daily_limit", int(value))
                app.cfg.save()
            elif out == "recallOut":
                app.cfg.set("memory.max_recall", int(value))
                app.cfg.save()
            elif out == "intervalOut":
                app.cfg.set("proactive.interval_min", int(value))
                app.cfg.save()
            elif out == "cooldownOut":
                app.cfg.set("proactive.cooldown_min", int(value))
                app.cfg.save()
            elif out == "chanceOut":
                app.cfg.set("proactive.base_chance", int(value))
                app.cfg.save()
            elif out == "bonusOut":
                app.cfg.set("proactive.miss_bonus", int(value))
                app.cfg.save()
            elif out == "maxbonusOut":
                app.cfg.set("proactive.max_bonus", int(value))
                app.cfg.save()
            else:
                self._record_unknown(p)
        except Exception:
            self._record_unknown(p)
        if out in ("intervalOut", "cooldownOut", "chanceOut",
                   "bonusOut", "maxbonusOut"):
            self._send_proactive_state()

    def _on_change(self, p: dict) -> None:
        ident = str(p.get("id") or "")
        label = str(p.get("label") or "")
        value = str(p.get("value") or "")
        page = str(p.get("page") or "")
        app = self.app
        try:
            if page == "model" and ident == "gpuSelect":
                try:
                    devices = list(app.cached_gpu_devices() or [])
                    current = int(app.safe_selected_gpu_index())
                    target = int(float(value))
                except Exception:
                    devices, current, target = [], -1, -1
                valid = any(int(d.get("index", -1)) == target
                            for d in devices)
                if len(devices) >= 2 and valid and target != current:
                    self._open_gpu_dialog(target)
                else:
                    self._send_local_state()
                    self._send_local_hardware()
            elif ident in ("ggufPath", "visionMainInput", "mmprojInput"):
                key = {
                    "ggufPath": "chat.local.gguf_path",
                    "visionMainInput": "chat.local.vision_gguf_path",
                    "mmprojInput": "chat.local.mmproj_path",
                }[ident]
                typed = value.strip()
                if typed != str(app.cfg.get(key, "") or ""):
                    app.cfg.set(key, typed)
                    app.cfg.save()
                if ident == "visionMainInput":
                    self._pair_vision_file("main")
                    app.cfg.save()
                    self._send_local_state()
                elif ident == "mmprojInput":
                    self._pair_vision_file("mmproj")
                    app.cfg.save()
                    self._send_local_state()
                else:
                    self._send_local_state()
            elif ident == "speakInterval":
                for index, item in enumerate(SPEAK_INTERVALS):
                    if item[0] == value:
                        app.set_speak_interval(index)
                        break
            elif ident == "voiceEngineSelect":
                backend = {"Piper 语音": "piper",
                           "CosyVoice2": "cosyvoice", "MeloTTS": "melotts"}.get(value)
                if backend:
                    app.set_voice_backend(backend)
                    self._send_voice_status()
                    self._probe_voice_status_async(force=True)
            elif ident == "cosyDeviceSelect":
                app.set_cosyvoice_device(value.lower())
                self._send_voice_status()
                self._probe_voice_status_async(force=True)
            elif ident == "piperVoiceSelect":
                app.set_piper_voice(value)
                self._send_voice_status()
            elif ident == "melottsVoiceSelect":
                app.set_melotts_voice(value)
                self._send_voice_status()
            elif ident in ("quietStartHour", "quietEndHour",
                           "quietStartMinute", "quietEndMinute"):
                key = {"quietStartHour": "proactive.quiet_start",
                       "quietEndHour": "proactive.quiet_end",
                       "quietStartMinute": "proactive.quiet_start_minute",
                       "quietEndMinute": "proactive.quiet_end_minute"}[ident]
                try:
                    new_value = int(value)
                    if ident in ("quietStartMinute", "quietEndMinute"):
                        new_value = normalize_quiet_minute(new_value)
                    app.cfg.set(key, new_value)
                    app.cfg.save()
                    if key.startswith("proactive."):
                        self._send_proactive_state()
                except Exception:
                    self._record_unknown(p)
            else:
                self._record_unknown(p)
        except Exception:
            self._record_unknown(p)

    def _on_click(self, p: dict) -> None:
        page = str(p.get("page") or "")
        label = str(p.get("label") or "")
        ident = str(p.get("id") or "")
        rid = str(p.get("rid") or "")
        app = self.app
        try:
            if page == "model" and ident == "showQrBtn":
                self._open_pair_qr()
                return
            if page == "model" and ident.startswith("link-unlink-"):
                device_id = ident[len("link-unlink-"):]
                try:
                    removed = bool(app.link_mode.remove_device(device_id))
                except Exception:
                    removed = False
                self._send_link_state()
                if removed:
                    self.toast("已解除手机关联")
                return
            if page == "overview":
                if label == "喂食":
                    app.menu_feed()
                elif label == "喝水":
                    app.menu_drink()
                elif label == "摸摸":
                    app.menu_pet()
                elif label in EMOTION_LABELS.values():
                    key = next(k for k, v in EMOTION_LABELS.items() if v == label)
                    app.set_emotion(key)
                    self._send_emotion()
                elif label in ("猜拳", "掷骰子", "井字棋", "扫雷", "数独", "猜数字"):
                    game = {"猜拳": "rps", "掷骰子": "dice", "井字棋": "ttt",
                            "扫雷": "mines", "数独": "sudoku", "猜数字": "number"}[label]
                    app.play_mini_game(game)
                elif label == "删除" and rid:
                    app.cfg.remove_reminder(rid)
                    app.cfg.save()
                    self._send_reminders()
                elif label == "添加":
                    self._open_reminder_dialog()
                else:
                    self._record_unknown(p)
            elif page == "about":
                if label == "隐藏宠物":
                    app.hide_to_tray()
                    self.toast("宠物已隐藏到右下角")
                elif label == "回到右下角":
                    app.reset_to_initial_position()
                    self.toast("宠物已回到右下角")
                elif label == "创建快捷方式":
                    self._create_shortcut()
                else:
                    self._record_unknown(p)
            elif page == "memory":
                if label == "记住":
                    text = str(p.get("value") or "").strip()
                    if text:
                        app.memory.manual_add(text)
                        self._send_memory_list()
                        self._send({"type": "toast", "text": "已记住"})
                elif label == "清空":
                    try:
                        if app.memory.recent(1):
                            app.memory.clear()
                            self._send_memory_list()
                            self._send({"type": "toast", "text": "已清空记忆"})
                    except Exception:
                        pass
                elif label == "删除" and rid:
                    try:
                        app.memory.delete(rid)
                        self._send_memory_list()
                    except Exception:
                        pass
                elif label in ("搭话测试", "立即试一次"):
                    try:
                        app.proactive.try_now()
                    except Exception:
                        pass
                    self._send_proactive_state()
                elif label == "清空记录":
                    try:
                        app.proactive.reset_records()
                    except Exception:
                        pass
                    self._send_proactive_state()
                else:
                    self._record_unknown(p)
            elif page == "control":
                if "添加程序" in label:
                    self._open_control_dialog()
                elif label == "编辑" and rid:
                    try:
                        self._open_control_dialog(int(rid))
                    except Exception:
                        pass
                elif label == "移除" and rid:
                    try:
                        entries = computer_control.load_whitelist()
                        index = int(rid)
                        if 0 <= index < len(entries):
                            del entries[index]
                            computer_control.save_whitelist(entries)
                            self._send_control_list()
                            self.toast("已从白名单移除")
                    except Exception:
                        pass
                else:
                    self._record_unknown(p)
            elif page == "model":
                if page == "model" and label == "添加" and not ident:
                    self._open_persona_dialog()
                elif label == "预览" and rid:
                    self._open_persona_preview(
                        None if rid in ("", "__default__") else rid)
                elif label == "编辑" and rid:
                    self._open_persona_dialog(rid)
                elif label == "删除" and rid:
                    try:
                        app.cfg.remove_persona(rid)
                        app.cfg.save()
                        self._send_personas()
                        self.toast("已删除人设")
                    except Exception:
                        pass
                else:
                    self._record_unknown(p)
            elif page == "appearance":
                if label in ("余额", "其他", "原地", "吃喝", "玩耍", "节日", "表演"):
                    current = list(app.cfg.get("behavior.action_ranges", []) or [])
                    if label in current:
                        current = [x for x in current if x != label]
                    else:
                        current.append(label)
                    app.set_action_ranges(current)
                    self._send_action_ranges()
                elif label == "气泡文案":
                    app.test_speech_bubble()
                elif label == "试听语音":
                    try:
                        app.speak_text("你好，我是大肥鱼～")
                    except Exception:
                        pass
                else:
                    self._record_unknown(p)
            else:
                self._record_unknown(p)
        except Exception:
            self._record_unknown(p)

    def _open_reminder_dialog(self) -> None:
        self._close_reminder_dialog()
        self._prepare_dialog_bg(REMINDER_DIALOG_ID)
        self._reminder_dialog_open = bool(self.app.webui.open(
            REMINDER_DIALOG_ID, "settings-reminder.html",
            x=self._x - DIALOG_OFFSCREEN, y=self._y - DIALOG_OFFSCREEN,
            width=self._w, height=self._h, min_width=640, min_height=480, title="设置",
            frameless=True, show_in_taskbar=False, transparent=False,
            no_activate=True, topmost=True,
            on_event=self._on_reminder_dialog_event))
        self._sync_drag_lock()

    def _close_reminder_dialog(self) -> None:
        if not self._reminder_dialog_open:
            return
        self._reminder_dialog_open = False
        try:
            self.app.webui.close(REMINDER_DIALOG_ID)
        except Exception:
            pass
        self._sync_drag_lock()

    def _on_reminder_dialog_event(self, event: dict) -> None:
        kind = event.get("event")
        if kind == "closed":
            self._reminder_dialog_open = False
            self._sync_drag_lock()
            return
        if kind != "message":
            return
        payload = event.get("payload")
        if not isinstance(payload, dict):
            return
        typ = payload.get("type")
        if typ == "ready":
            self._mark_dialog_ready(REMINDER_DIALOG_ID)
            self._push_reminder_dialog_state()
        elif typ == "reminder-save":
            self._save_reminder_dialog(payload)
        elif typ == "dialog-cancel":
            self._close_reminder_dialog()

    def _push_reminder_dialog_state(self) -> None:
        if not self._reminder_dialog_open:
            return
        now = time.localtime()
        hour = f"{now.tm_hour:02d}"
        minute = f"{(now.tm_min // 5) * 5:02d}"
        self.app.webui.post(REMINDER_DIALOG_ID, {
            "type": "reminder-dialog",
            "name": "喝水提醒",
            "mode": "interval",
            "interval": "每 60 分钟",
            "hour": hour,
            "minute": minute,
            "content": "该喝水啦，咕噜咕噜～",
        })

    def _save_reminder_dialog(self, p: dict) -> None:
        label = str(p.get("name") or "").strip() or "提醒"
        content = str(p.get("content") or "").strip() or "休息一下吧～"
        mode = "fixed" if str(p.get("mode") or "") == "fixed" else "interval"
        intervals = {
            "每 5 分钟": 5, "每 10 分钟": 10, "每 15 分钟": 15,
            "每 30 分钟": 30, "每 60 分钟": 60, "每 2 小时": 120,
            "每 4 小时": 240, "每 8 小时": 480, "每 24 小时": 1440,
        }
        try:
            if mode == "fixed":
                hour = max(0, min(23, int(p.get("hour") or 9)))
                minute = max(0, min(59, int(p.get("minute") or 0)))
                self.app.cfg.add_reminder(
                    label, 60, content, mode="fixed",
                    time_text=f"{hour:02d}:{minute:02d}")
            else:
                minutes = int(intervals.get(str(p.get("interval") or ""), 60))
                self.app.cfg.add_reminder(
                    label, minutes, content, mode="interval")
            self.app.cfg.save()
        except Exception as exc:
            try:
                self.app.webui.post(REMINDER_DIALOG_ID,
                                    {"type": "toast", "text": "保存提醒失败：" + str(exc)})
            except Exception:
                pass
            return
        self._close_reminder_dialog()
        self._send_reminders()
        self.toast("已添加提醒")

    def _create_shortcut(self) -> None:
        if self._shortcut_running:
            self.toast("快捷方式正在创建，请稍候…")
            return
        self._shortcut_running = True
        self.toast("正在创建桌面快捷方式…")

        def worker() -> None:
            message = ""
            try:
                message = self._create_shortcut_worker()
            except Exception:
                message = "创建快捷方式失败"

            def done() -> None:
                self._shortcut_running = False
                self.toast(message or "创建快捷方式失败")

            try:
                self.app.post(done)
            except Exception:
                done()

        threading.Thread(target=worker, daemon=True).start()

    def _create_shortcut_worker(self) -> str:
        try:
            import os
            import subprocess
            import sys
            from .paths import project_root
            candidates = []
            try:
                running = Path(sys.executable).resolve()
                if getattr(sys, "frozen", False) and running.is_file():
                    candidates.append(running)
                elif running.name.lower() in (
                        "big fat fish.exe", "bigfatfishbuild.exe", "bigfatfish.exe"):
                    candidates.append(running)
            except Exception:
                pass
            try:
                candidates.append(project_root() / "dist" / "Big fat fish" /
                                  "Big fat fish.exe")
            except Exception:
                pass
            exe = next((p for p in candidates if p and p.is_file()), None)
            if exe is None:
                return "创建失败：找不到程序文件"
            exe = exe.resolve()
            try:
                import winreg
                key = winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders")
                try:
                    value, _kind = winreg.QueryValueEx(key, "Desktop")
                finally:
                    winreg.CloseKey(key)
                desktop = Path(os.path.expandvars(str(value)))
            except Exception:
                desktop = Path.home() / "Desktop"
            if not desktop.is_dir():
                return "创建失败：找不到桌面文件夹"
            shortcut_name = "大肥鱼~鲸鲸"
            shortcut_path = desktop / f"{shortcut_name}.lnk"
            existed = shortcut_path.is_file()
            shortcut_icon = icon_path()
            if not shortcut_icon.is_file():
                shortcut_icon = exe

            def q(value) -> str:
                return str(value).replace("'", "''")

            errors = []
            ok = False
            ps = (
                "$ErrorActionPreference='Stop';"
                f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{q(shortcut_path)}');"
                f"$s.TargetPath='{q(exe)}';"
                f"$s.WorkingDirectory='{q(exe.parent)}';"
                f"$s.IconLocation='{q(shortcut_icon)},0';"
                "$s.Description='大肥鱼 · 蓝发鱼娘';"
                "$s.Save()"
            )
            ps_exe = (Path(os.environ.get("SystemRoot", r"C:\Windows")) /
                      "System32" / "WindowsPowerShell" / "v1.0" /
                      "powershell.exe")
            if not ps_exe.is_file():
                ps_exe = Path("powershell")
            try:
                result = subprocess.run(
                    [str(ps_exe), "-NoProfile", "-ExecutionPolicy", "Bypass",
                     "-Command", ps],
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, text=True, encoding="utf-8",
                    errors="replace", creationflags=0x08000000, timeout=20)
                if result.returncode == 0:
                    ok = True
                else:
                    detail = (result.stderr or result.stdout or "").strip()
                    errors.append(f"PowerShell 返回 {result.returncode}：{detail[:300]}")
            except Exception as error:
                errors.append("PowerShell：" + str(error))
            if not ok:
                # Restricted PowerShell setups still get a working shortcut
                # through the same shell automation object in-process.
                try:
                    import pythoncom
                    try:
                        pythoncom.CoInitialize()
                    except Exception:
                        pass
                    import win32com.client
                    shell = win32com.client.Dispatch("WScript.Shell")
                    shortcut = shell.CreateShortcut(str(shortcut_path))
                    shortcut.TargetPath = str(exe)
                    shortcut.WorkingDirectory = str(exe.parent)
                    shortcut.IconLocation = f"{shortcut_icon},0"
                    shortcut.Description = "大肥鱼 · 蓝发鱼娘"
                    shortcut.Save()
                    ok = True
                except Exception as error:
                    errors.append("COM：" + str(error))
            existing_ok = False
            if not ok and shortcut_path.is_file():
                # A restricted process may be unable to touch the desktop even
                # though the shortcut is already present.  Treat a correct
                # existing target as a successful result instead of showing a
                # false failure.
                try:
                    import pythoncom
                    try:
                        pythoncom.CoInitialize()
                    except Exception:
                        pass
                    import win32com.client
                    shell = win32com.client.Dispatch("WScript.Shell")
                    shortcut = shell.CreateShortcut(str(shortcut_path))
                    target = str(shortcut.TargetPath or "").strip()
                    if target:
                        same_target = (
                            os.path.normcase(os.path.abspath(target)) ==
                            os.path.normcase(os.path.abspath(str(exe))))
                        existing_ok = bool(same_target)
                except Exception as error:
                    errors.append("读取现有快捷方式：" + str(error))
            if not ok and not existing_ok:
                try:
                    self.app._log("create shortcut failed: " + " | ".join(errors))
                except Exception:
                    pass
                return "创建快捷方式失败，请检查桌面权限"
            if existing_ok:
                return "桌面快捷方式已存在并可用：" + shortcut_name
            return (("已更新桌面快捷方式：" if existed else
                     "已创建桌面快捷方式：") + shortcut_name)
        except Exception:
            return "创建快捷方式失败"
