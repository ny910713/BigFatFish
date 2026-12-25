"""Application orchestrator: layered pet window + WebView2 UI + pet behaviour."""
from __future__ import annotations

import atexit
import json
import os
import queue
import random
import subprocess
import threading
import time
import traceback
import uuid
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

from PIL import Image, ImageTk

from . import comfyui, computer_control, hardware, win32_api
from .brain import (
    EMOTION_CHAT_ACTIONS,
    EMOTION_DURATION,
    EMOTION_LABELS,
    PetBrain,
)
from .config import (
    Config,
    History,
    Stats,
    CHAT_HISTORY_MESSAGES,
    DOCUMENT_MAX_CHARS,
    MAX_INPUT_CHARS,
    SCALE_BASE,
    SCALE_MAX,
    SCALE_MIN,
)
from .llm import LLMService
from .local_services import LocalServiceManager
from .link_mode import LinkService
from .memory import MemoryStore
from .persona import default_persona_text
from .memes import DEFAULT_SECONDS as MEME_SECONDS
from .memes import MemePlayer
from .memes import scan as scan_memes
from .paths import (APP_TITLE, action_dir, avatar_path,
                    cache_root, icon_path, log_dir, meme_dir, project_root, cosyvoice_home,
                    melotts_home, tray_icon_image_path)
from .proactive import ProactiveChat
from .renderer import BUBBLE_H, STATE_FRAMES, TOP_H, Renderer, W as PET_W
from .sound import Sound
from .tts import VoiceService
from .study import NoReadableTextError, StudyMode
from .webview_ui import WebUIManager
from .webview_settings import WebSettingsWindow
from .webview_pet_menu import WebPetMenu
from .webview_chat import WebChatWindow
from .webview_bubble import WebPetBubble
from .webview_games import (WebDiceGame, WebMinesweeperGame,
                            WebNumberGuessGame, WebRockPaperScissorsGame,
                            WebSudokuGame, WebTicTacToeGame)
from .native_tray import NativeFloatingTray
from .win32_api import (LayeredWindow, get_cursor_pos,
                        pump_messages, virtual_screen, work_area)

ID_CHAT = 101
ID_FEED = 102
ID_PET = 103
ID_PLAY = 104
ID_GAME_RPS = 120
ID_GAME_DICE = 121
ID_GAME_NUMBER = 122
ID_GAME_TTT = 123
ID_GAME_MINES = 124
ID_GAME_SUDOKU = 125
ID_SETTINGS = 106
ID_HIDE = 107
ID_AUTOSTART = 109
ID_MUTE = 110
ID_QUIT = 111
ID_SHOW = 112
ID_RESET = 113
ID_NETWORK = 114
ID_SPEECH_TEST = 115
ID_DRINK = 116


class _NullTray:
    """Placeholder used until the WebView2 tray has opened successfully."""

    def tick(self) -> None:
        pass

    def place(self) -> None:
        pass

    def balloon(self, _title: str, _text: str) -> None:
        pass

    def close(self) -> None:
        pass

    def poll(self) -> bool:
        return False


def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))




def parse_wechat_candidates(reply: str) -> list[dict]:
    """Parse the model's JSON, with a tolerant line fallback."""
    import json as _json
    import re as _re
    raw = str(reply or "").strip()
    if not raw:
        return []
    block = raw
    fence = _re.search(r"```(?:json)?\s*(.*?)```", raw, _re.S | _re.I)
    if fence:
        block = fence.group(1).strip()
    try:
        data = _json.loads(block)
        if isinstance(data, dict):
            data = data.get("candidates") or data.get("replies") or []
        out = []
        if isinstance(data, list):
            for item in data:
                if isinstance(item, dict):
                    text = str(item.get("text", "")).strip()
                    kind = "extra" if item.get("kind") == "extra" else "reply"
                else:
                    text = str(item).strip()
                    kind = "reply"
                if text:
                    out.append({"kind": kind, "text": text})
        if out:
            return out
    except Exception:
        pass
    out = []
    for line in raw.splitlines():
        line = line.strip().lstrip("-* ").strip()
        if not line or line.startswith("{"):
            continue
        if line.endswith(":"):
            continue
        if "再补一条" in line[:12]:
            text = _re.sub(r"^.*?再补一条[：:]\s*", "", line).strip()
            if text:
                out.append({"kind": "extra", "text": text})
            continue
        match = _re.match(r"^(?:\d+[.、)]|方案\d+[：:])\s*(.+)$", line)
        if match:
            out.append({"kind": "reply", "text": match.group(1).strip()})
    return out


class PetApp:
    def __init__(self, root: tk.Tk, autostart: bool = False,
                 open_chat: bool = False, preload_model: str = "",
                 open_settings: bool = False) -> None:
        self.root = root
        self.autostart = autostart
        self.cfg = Config()
        self.stats = Stats()
        if not self.stats.loaded:
            saved = self.cfg.get("last_stats")
            if isinstance(saved, dict):
                self.stats.set_snapshot(saved)
                self.stats.save(force=True)
        self.stats.apply_elapsed()
        self.history = History()
        self.memory = MemoryStore(self.cfg)
        self.sound = Sound(self.cfg)
        self._hardware_summary = ""
        self._hardware_limits = None
        self._hardware_devices: list[dict] = []
        self._hardware_devices_known = False
        self._hardware_warm_running = False
        self._load_hardware_cache()
        self.voice = VoiceService(self.cfg)
        if not self.voice.available:
            print("TTS unavailable: " + (self.voice.error or "unknown"), flush=True)
        try:
            self.cfg.set("behavior.autostart", win32_api.is_autostart_enabled())
            if self.cfg.get("behavior.autostart"):
                # refresh the Run entry so it points at the renamed exe
                win32_api.set_autostart(True)
        except Exception:
            pass
        self.dpi = win32_api.dpi_scale()
        self.user_scale = clamp(
            float(self.cfg.get("appearance.scale", SCALE_BASE)), SCALE_MIN, SCALE_MAX)
        eff = clamp(self.user_scale * self.dpi, SCALE_MIN, 1.8)
        self.renderer = Renderer(eff)
        self.renderer.set_bubble_scale(float(self.cfg.get("appearance.bubble_scale", 1.0)))
        self.renderer.set_action_interval(float(self.cfg.get("behavior.action_interval", 60.0)))
        self.renderer.set_auto_action(bool(self.cfg.get("behavior.auto_action", True)))
        self.renderer.set_show_bubbles(bool(self.cfg.get("appearance.show_bubbles", True)))
        self.renderer.set_action_ranges(list(self.cfg.get("behavior.action_ranges", []) or []))
        if not icon_path().exists():
            try:
                self.renderer.save_icon(icon_path())
            except Exception:
                pass
        self.llm = LLMService(self.cfg)
        self.llm.seed_hardware_limits(self._hardware_limits)
        # 本地服务（FunASR / CosyVoice2 / ComfyUI）与多显卡切换的后端入口：
        # 设置界面通过 app.local_services / app.gpu_devices() / 本类里的
        # switch_model_gpu() 使用，具体契约见 app/local_services.py 顶部文档。
        self.local_services = LocalServiceManager(self)
        self._gpu_switch_lock = threading.Lock()
        self._gpu_switching = False
        self.chat: WebChatWindow | None = None
        self.settings: WebSettingsWindow | None = None
        self.webui = WebUIManager(self)
        self._webview_settings: WebSettingsWindow | None = None
        self._web_pet_menu: WebPetMenu | None = None
        self._pet_bubble_overlay: WebPetBubble | None = None
        self._bubble_press_override = False
        self.game_window = None
        self.sound.enabled = bool(self.cfg.get("behavior.sound", True))

        self._ui_queue: queue.Queue = queue.Queue()
        self.link_mode = LinkService(
            self, on_pair_request=self._on_link_pair_request,
            on_change=self._on_link_state_changed)
        self._start = time.time()
        self._last_tick = time.time()
        self._last_key: tuple | None = None
        self._bitmap = None
        self._last_save = time.time()
        self._last_reminder = time.time()
        self._last_tray_repair = 0.0
        self._last_click = 0.0
        self._press: dict | None = None
        self._dragging = False
        self._scale_job = None
        self._scale_pending = self.user_scale
        self._quitting = False
        self._exit_pending = False
        self._exit_job = None
        self._preview_job = None
        self._preview_blink_job = None
        self._meme = MemePlayer()
        self._meme_pending_text: str | None = None
        self._meme_menu_cache = None
        self._emotion_job = None
        self._preview_token = 0
        self.wechat_panel = None

        sx, sy, sw, sh = virtual_screen()
        self.brain = PetBrain(self.cfg, self.stats, self.renderer, (sx, sy, sw, sh))
        self.proactive = ProactiveChat(self)
        self._action_categories_cache = None
        w, h = self.renderer.size
        wa = work_area()
        pos = self.cfg.get("window.pos")
        if isinstance(pos, (list, tuple)) and len(pos) == 2:
            x, y = int(pos[0]), int(pos[1])
        else:
            x = wa[0] + wa[2] - w - 60
            y = wa[1] + wa[3] - h - 48
        # Layout v2 grew the head area to 340 logical px (was 170). Shift the
        # saved position once so the pet keeps its on-screen spot.
        if int(self.cfg.get("window.layout_version", 1) or 1) < 2:
            y -= round((TOP_H - 170) * self.renderer.scale)
            self.cfg.set("window.layout_version", 2)
            self.cfg.save()
        self.brain.pos.x, self.brain.pos.y = x, y
        self.brain.clamp()
        self._initial_pos = (int(self.brain.pos.x), int(self.brain.pos.y))

        # Prefer the user-editable SysAtlas icon (the same multi-size ICO the
        # EXE/shortcut uses); never derive or generate a new avatar image here.
        tray_icon = icon_path()
        if not tray_icon.exists():
            tray_icon = avatar_path()
        self.win = LayeredWindow(w, h, int(self.brain.pos.x), int(self.brain.pos.y),
                                 icon=tray_icon, tooltip="大肥鱼 · 蓝发鱼娘")
        self.win.on_hit = self._on_hit
        self.win.on_mouse = self._on_mouse
        self.win.on_menu = self._on_menu
        self.win.on_tray = self._on_tray
        # The floating icon is a native per-pixel-alpha layered window, so its
        # transparent PNG corners stay transparent instead of painting a white
        # circle from a WebView2 window.
        self.tray = _NullTray()
        try:
            self.win.set_capture_hidden(bool(self.cfg.get("appearance.hide_from_capture", False)))
        except Exception:
            pass
        try:
            if not bool(self.cfg.get("appearance.always_on_top", True)):
                self.win.set_topmost(False)
        except Exception:
            pass

        self.study = StudyMode(self)

        # startup always shows the pet (even if hidden before quitting)
        self.cfg.set("behavior.hidden", False)
        self.brain.visible = True
        # Opening animation: play once, then the idle action scheduler takes over.
        try:
            start_seconds = self.renderer.actions.duration("启动-蓝鲸现世") or 10.0
        except Exception:
            start_seconds = 10.0
        self.brain.set_state("start", start_seconds)
        self._present(force=True)
        self._apply_tk_scaling()
        self._set_window_icon()

        self.root.protocol("WM_DELETE_WINDOW", self.request_exit)
        self.root.after(16, self._tick)
        if not autostart:
            self.root.after(1600, self._startup_hello)
        else:
            self.root.after(2600, lambda: self.brain.say("上班啦，大肥鱼来陪你～", 5))
        if open_chat:
            self.root.after(900, lambda: self.open_chat(False))
        if open_settings:
            self.root.after(1100, self.open_settings)
        atexit.register(self._save_state)
        if preload_model:
            self.root.after(1400, lambda: self.load_local_model(preload_model))
        self.root.after(250, self._warm_hardware_cache)
        self.root.after(450, self._prewarm_webview)
        self.root.after(1450, self._ensure_webview_tray)
        self.root.after(750, self._start_link_service_if_enabled)

    # ------------------------------------------------------------- plumbing
    def _prewarm_webview(self) -> None:
        try:
            self.webui.prewarm()
        except Exception:
            pass

    def _ensure_webview_tray(self, attempt: int = 0) -> None:
        if self._quitting:
            return
        if isinstance(self.tray, NativeFloatingTray):
            return
        # The floating button consumes a PNG directly.  Using the 512px
        # master avoids ICO frame selection and guarantees this visible slot
        # shows the exact default icon image (not a small derived frame).
        tray_icon = tray_icon_image_path()
        if not tray_icon.exists():
            tray_icon = icon_path()
        if not tray_icon.exists():
            tray_icon = avatar_path()
        try:
            self.tray = NativeFloatingTray(
                self, tray_icon, on_show=self.show_pet,
                position=self.cfg.get("appearance.tray_pos"),
                on_move=self._save_tray_position,
                on_closed=self._retry_webview_tray)
            return
        except Exception:
            self._log("tray: native floating icon failed (attempt %d)\n%s"
                      % (attempt + 1, traceback.format_exc()))
        if attempt < 5:
            self.root.after(min(5000, 900 * (attempt + 1)),
                            lambda next_attempt=attempt + 1:
                            self._ensure_webview_tray(next_attempt))

    def _retry_webview_tray(self) -> None:
        if self._quitting:
            return
        try:
            self.tray.close()
        except Exception:
            pass
        self.tray = _NullTray()
        self.root.after(700, self._ensure_webview_tray)

    @staticmethod
    def _hardware_cache_path() -> Path:
        return cache_root() / "hardware.json"

    def _load_hardware_cache(self) -> None:
        try:
            path = self._hardware_cache_path()
            if not path.is_file():
                return
            data = json.loads(path.read_text(encoding="utf-8"))
            limits = data.get("limits")
            if isinstance(limits, dict) and limits:
                self._hardware_limits = limits
            devices = data.get("devices")
            if isinstance(devices, list):
                self._hardware_devices = [
                    dict(item) for item in devices if isinstance(item, dict)
                ]
                self._hardware_devices_known = True
            summary = str(data.get("summary", "") or "")
            if summary:
                self._hardware_summary = summary
        except Exception:
            pass

    def _save_hardware_cache(self) -> None:
        try:
            path = self._hardware_cache_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({
                "limits": self._hardware_limits or {},
                "devices": self._hardware_devices or [],
                "summary": getattr(self, "_hardware_summary", ""),
            }, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _warm_hardware_cache(self) -> None:
        """Fill the hardware cache off the Tk thread.

        The settings page refreshes this state when it becomes ready.  It must
        never start a WMI/Vulkan probe itself: those probes can take seconds
        and are what used to freeze the desktop pet while Settings opened.
        """
        if self._hardware_limits and self._hardware_devices_known:
            return
        if self._hardware_warm_running:
            return
        self._hardware_warm_running = True

        def work() -> None:
            try:
                limits = self._hardware_limits or {}
                try:
                    fresh = self.llm.hardware_limits()
                    if fresh:
                        limits = fresh
                except Exception:
                    pass
                devices: list[dict] = []
                known = False
                try:
                    devices = list(self.llm.gpu_devices() or [])
                    known = True
                except Exception:
                    pass
                summary = self._hardware_summary
                if not summary:
                    try:
                        summary = hardware.describe_system(
                            int(limits.get("gpu_total", 0) or 0))
                    except Exception:
                        pass
                if limits:
                    self._hardware_limits = dict(limits)
                if known:
                    self._hardware_devices = [
                        dict(item) for item in devices if isinstance(item, dict)
                    ]
                    self._hardware_devices_known = True
                if summary:
                    self._hardware_summary = summary
                self._save_hardware_cache()
                self.post(self._notify_hardware_cache_ready)
            except Exception as exc:
                self._log(f"hardware cache warm failed: {type(exc).__name__}: {exc}")
            finally:
                self._hardware_warm_running = False

        threading.Thread(target=work, daemon=True).start()

    def cached_hardware_limits(self) -> dict:
        """Return known hardware limits without touching WMI/Vulkan."""
        limits = self._hardware_limits
        if not limits:
            try:
                limits = getattr(self.llm, "_limits", None)
            except Exception:
                limits = None
        return dict(limits) if isinstance(limits, dict) else {}

    def cached_gpu_devices(self) -> list[dict]:
        """Return the last known GPU list without probing the machine."""
        if self._hardware_devices:
            return [dict(item) for item in self._hardware_devices
                    if isinstance(item, dict)]
        limits = self.cached_hardware_limits()
        try:
            name = str(limits.get("gpu_name") or "")
            vram = int(limits.get("gpu_total", 0) or 0)
            if name and vram >= 1024:
                return [{
                    "index": int(limits.get("gpu_index", 0) or 0),
                    "name": name,
                    "vram_mb": vram,
                    "free_mb": int(limits.get("gpu_free_mb", 0) or 0),
                    "discrete": bool(limits.get("gpu_discrete", True)),
                    "display": False,
                    "backend": "cache",
                }]
        except Exception:
            pass
        return []

    def safe_selected_gpu_index(self) -> int:
        """Resolve the selected GPU from cached data only."""
        limits = self.cached_hardware_limits()
        if limits.get("gpu_index") is not None:
            try:
                return int(limits.get("gpu_index"))
            except Exception:
                pass
        try:
            wanted = self.cfg.get("chat.local.gpu_index", -1)
            return hardware.resolve_gpu_index(self.cached_gpu_devices(), wanted)
        except Exception:
            return -1

    def _notify_hardware_cache_ready(self) -> None:
        """Refresh an open settings page after the background probe finishes."""
        settings = self._webview_settings
        if settings is None:
            return
        try:
            settings.refresh_hardware_state()
        except Exception:
            pass

    def _log(self, text: str) -> None:
        try:
            p = log_dir() / "app.log"
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "a", encoding="utf-8") as f:
                f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {text}\n")
        except OSError:
            pass

    def post(self, fn) -> None:
        self._ui_queue.put(fn)

    def _drain(self) -> None:
        for _ in range(40):
            try:
                fn = self._ui_queue.get_nowait()
            except queue.Empty:
                return
            try:
                fn()
            except Exception:
                self._log("UI callback error:\n" + traceback.format_exc())

    def _apply_tk_scaling(self) -> None:
        try:
            self.root.tk.call("tk", "scaling", max(1.0, self.dpi) * 96.0 / 72.0)
        except Exception:
            pass

    def _set_window_icon(self) -> None:
        try:
            img = self.renderer.icon().resize((64, 64), Image.LANCZOS)
            self._root_icon = ImageTk.PhotoImage(img)
            self.root.iconphoto(True, self._root_icon)
            self.root.title(APP_TITLE)
        except Exception:
            pass

    # --------------------------------------------------------------- render
    def _bubble_overlay_enabled(self) -> bool:
        return bool(getattr(self.renderer, "show_bubbles", True))

    def _sync_pet_bubble(self, overlay, use_overlay: bool, speech) -> None:
        if overlay is None:
            return
        if not use_overlay or not speech:
            overlay.hide()
            return
        rect = getattr(self.renderer, "last_speech_rect", None)
        if not rect:
            overlay.hide()
            return
        overlay.show(speech, rect,
                     (self.brain.pos.x, self.brain.pos.y),
                     self.renderer.scale, self.renderer.bubble_scale)

    def _present(self, force: bool = False) -> None:
        if not self.brain.visible or self._quitting:
            if self._pet_bubble_overlay is not None:
                self._pet_bubble_overlay.hide()
            return
        t = time.time() - self._start
        state = self.brain.state
        # preview::<action> is resolved by ActionFrames, not STATE_FRAMES;
        # do not collapse it to idle before it reaches the renderer.
        if state not in STATE_FRAMES and not state.startswith("preview::"):
            state = "idle"
        n, dur = STATE_FRAMES.get(state, STATE_FRAMES["idle"])
        idx = int(t / dur) % n
        speech = self.brain.current_speech
        meme_frame, meme_key = self._meme.frame()
        overlay = self._pet_bubble_overlay
        use_overlay = False
        if speech and self._bubble_overlay_enabled():
            if self._pet_bubble_overlay is None:
                self._pet_bubble_overlay = WebPetBubble(self)
            overlay = self._pet_bubble_overlay
            use_overlay = overlay.ensure_open(
                round(PET_W * self.renderer.scale),
                round(BUBBLE_H * self.renderer.scale),
                self.renderer.bubble_scale)
        key = (state, idx, speech, round(self.renderer.scale, 3),
               int(t * 12), meme_key, bool(use_overlay))
        if not force and key == self._last_key:
            self._sync_pet_bubble(overlay, use_overlay, speech)
            return
        bmp = self.renderer.compose(state, t, speech, self.brain.facing,
                                    meme=meme_frame, meme_key=meme_key,
                                    draw_speech=False)
        self._bitmap = bmp
        self._last_key = key
        self.win.move(int(round(self.brain.pos.x)), int(round(self.brain.pos.y)))
        self.win.present(bmp)
        self._sync_pet_bubble(overlay, use_overlay, speech)

    def _on_hit(self, lx: int, ly: int) -> bool:
        if not self.brain.visible or self._bitmap is None:
            return False
        return self._bitmap.hit(lx, ly)

    # ------------------------------------------------------------------ tick
    def _tick(self) -> None:
        if self._quitting:
            return
        self._drain()
        try:
            if self.win.hwnd:
                pump_messages(self.win.hwnd, 300)
        except Exception:
            self._log("message pump error:\n" + traceback.format_exc())
        self._drain()
        now = time.time()
        dt = now - self._last_tick
        self._last_tick = now
        pause_render = time.monotonic() < getattr(
            self, "_interaction_render_pause_until", 0.0)
        if getattr(self, "tray", None) and now - getattr(self, "_last_tray_repair", 0.0) > 1.0:
            self._last_tray_repair = now
            try:
                self.tray.tick()
            except Exception:
                self._log("tray tick error:\n" + traceback.format_exc())
        try:
            before_hunger = self.stats["hunger"]
            self.stats.tick(dt)
            self._check_hunger_alert(before_hunger, self.stats["hunger"])
            if self.brain.visible and not pause_render:
                self.brain.update(dt, now)
                self.win.move(int(round(self.brain.pos.x)), int(round(self.brain.pos.y)))
                self._present()
        except Exception:
            self._log("brain error:\n" + traceback.format_exc())
        if not pause_render:
            self._tick_meme(now)
        self._check_reminders(now)
        try:
            self.proactive.tick(now)
        except Exception:
            self._log("proactive tick error:\n" + traceback.format_exc())
        # Light periodic checkpoint.  Chat messages/history, reminders and
        # user actions already save themselves; writing config + stats +
        # history every 20 seconds was thousands of redundant disk writes a day.
        if now - self._last_save > 60:
            self._save_state()
            self._last_save = now
        self.root.after(16, self._tick)

    def _check_hunger_alert(self, before: float, after: float) -> None:
        if bool(self.cfg.get("behavior.do_not_disturb", False)):
            return
        if before > 0.0 and after <= 0.0:
            self.brain.say("大肥鱼已经饿扁了", 5)
        elif before >= 50.0 > after:
            self.brain.say("大肥鱼有点饿了", 5)

    def consume_game_hunger(self) -> float:
        before = float(self.stats["hunger"])
        self.stats.add(hunger=-5.0)
        after = float(self.stats["hunger"])
        self._check_hunger_alert(before, after)
        return after

    def _check_reminders(self, now: float) -> None:
        if now - self._last_reminder < 1.0:
            return
        self._last_reminder = now
        try:
            due = self.cfg.due_reminders(now)
        except Exception:
            return
        if not due:
            return
        text = "；".join((r.get("message") or "休息一下吧～") for r in due)
        self.brain.set_state("reminder", 10.0)
        self.brain.say(text, 10)
        self.speak_text(text)
        self.sound.play("remind")
        if not self.brain.visible or not (self.chat and self.chat.visible):
            try:
                self.tray.balloon("大肥鱼提醒", text[:200])
            except Exception:
                pass
        self.cfg.save()

    # ----------------------------------------------------------------- mouse
    def _on_mouse(self, kind: str, x: int, y: int) -> None:
        if kind == "down":
            self._mouse_down(x, y)
        elif kind == "move":
            self._mouse_move(x, y)
        elif kind == "up":
            self._mouse_up(x, y)
        elif kind == "leave":
            pass

    def _bubble_hit(self, x: int, y: int) -> bool:
        if getattr(self, "_bubble_press_override", False):
            return True
        if self._bitmap is None:
            return False
        lx, ly = x - self.win.x, y - self.win.y
        if ly >= TOP_H * self.renderer.scale:
            return False
        return self._bitmap.hit(lx, ly)

    def _pet_head(self) -> None:
        if self._exit_pending:
            return
        self.brain.pet_head()
        try:
            self.renderer.restart_action()
        except Exception:
            pass

    def _mouse_down(self, x: int, y: int) -> None:
        if self._exit_pending or not self.brain.visible:
            return
        self._press = {"x": x, "y": y, "t": time.time(), "bubble": self._bubble_hit(x, y)}
        self._dragging = False

    def _mouse_move(self, x: int, y: int) -> None:
        p = self._press
        if not p or p["bubble"]:
            return
        if not self._dragging and abs(x - p["x"]) + abs(y - p["y"]) > 5:
            self._dragging = True
            self.brain.start_drag((p["x"], p["y"]))
            try:
                self.renderer.restart_action()
            except Exception:
                pass
        if self._dragging:
            self.brain.drag_to((x, y))

    def _mouse_up(self, x: int, y: int) -> None:
        p = self._press
        self._press = None
        if self._dragging:
            self._dragging = False
            self.brain.end_drag()
            self._save_state()
            return
        if p and p["bubble"]:
            self.open_chat()
            return
        if p is None:
            return
        now = time.time()
        if now - self._last_click < 0.38:
            self._last_click = 0.0
            self.open_chat()
            return
        self._last_click = now
        self._pet_head()
        self.sound.play("click")

    def _on_menu(self, x: int, y: int) -> None:
        # Never build Tk windows/menus inside the ctypes WndProc. Defer to the
        # Tk event loop, otherwise Python can lose its thread state (GIL crash).
        self.post(lambda: self._show_pet_menu(x, y))

    def _close_pet_menu(self) -> None:
        web_menu = getattr(self, "_web_pet_menu", None)
        if web_menu is not None:
            try:
                web_menu.close()
            except Exception:
                pass

    def _show_pet_menu(self, x: int, y: int) -> None:
        # The WebView2 menu has no grab and no nested event loop, so the pet
        # animation keeps running while it is open.  There is no Tk menu
        # fallback: an old-style menu must never reappear.
        try:
            self._close_pet_menu()
            if self._web_pet_menu is None:
                self._web_pet_menu = WebPetMenu(self)
            if self._web_pet_menu.show(x, y):
                return
            self._log("pet menu: WebView2 menu could not open")
        except Exception:
            self._log("pet menu error:\n" + traceback.format_exc())

    def menu_feed(self) -> None:
        self._handle_menu(ID_FEED)

    def menu_drink(self) -> None:
        self._handle_menu(ID_DRINK)

    def menu_pet(self) -> None:
        self._handle_menu(ID_PET)

    @staticmethod
    def action_category_display_name(name: str) -> str:
        """Display an action category exactly as its folder under action/."""
        return str(name).strip() or "未命名分类"

    def action_menu_categories(self) -> list[tuple[str, list[str]]]:
        """Return [(category, [action ids])] for the user action tree."""
        if self._action_categories_cache is not None:
            return list(self._action_categories_cache)
        base = action_dir()
        result: list[tuple[str, list[str]]] = []
        if not base.is_dir():
            self._action_categories_cache = result
            return result
        for category in sorted(base.iterdir(), key=lambda p: p.name):
            if not category.is_dir() or category.name == "WebMToPNG":
                continue
            actions: list[str] = []
            for sheet in sorted(category.glob("*.webp"), key=lambda p: p.name):
                sidecar = sheet.with_suffix(".json")
                if not sidecar.is_file():
                    continue
                action_id = sheet.stem
                try:
                    meta = json.loads(sidecar.read_text(encoding="utf-8-sig"))
                    action_id = str(meta.get("id") or action_id)
                except Exception:
                    pass
                if action_id not in actions:
                    actions.append(action_id)
            result.append((category.name, actions))
        self._action_categories_cache = result
        return list(result)

    # ------------------------------------------------------------ GPU 选择
    def gpu_devices(self, force: bool = False) -> list[dict]:
        """可选显卡列表。

        每项字段：``index``(Vulkan 序号) / ``name`` / ``vram_mb`` / ``free_mb``
        / ``discrete`` / ``display``(是否正在驱动显示器)。结果在 hardware
        里缓存 ~15 秒；首次或过期时探测约 0.3–1.5 秒，应用启动时已在后台
        预热，因此设置页正常打开时基本是瞬时返回。
        """
        try:
            return hardware.gpu_devices(force=bool(force))
        except Exception as exc:
            self._log(f"gpu_devices failed: {type(exc).__name__}: {exc}")
            return []

    def refresh_gpu_devices(self, done=None) -> list[dict]:
        """强制重新探测显卡（清空显存/限制缓存）；``done(devices)`` 主线程回调。"""
        devices: list[dict] = []
        try:
            devices = hardware.refresh_gpu_devices()
        except Exception as exc:
            self._log(f"refresh_gpu_devices failed: {type(exc).__name__}: {exc}")
        self._invalidate_hardware_cache()
        if callable(done):
            self.post(lambda: done(devices))
        return devices

    def selected_gpu_index(self) -> int:
        """当前用于本地模型的显卡序号；``-1`` 表示没有可用独显（CPU）。"""
        try:
            return int(self.llm.selected_gpu_index())
        except Exception:
            return -1

    def selected_gpu_device(self) -> dict | None:
        try:
            return self.llm.selected_gpu()
        except Exception:
            return None

    def gpu_switch_precheck(self, index: int) -> dict:
        """切换显卡确认弹窗的预检信息（目标卡空闲 / 本次需要）。"""
        devices = self.gpu_devices()
        try:
            target_index = int(index)
        except Exception:
            target_index = -1
        target = hardware.gpu_by_index(devices, target_index)
        required_mb = 0
        try:
            if self.llm.local_ready and self.llm.allocation:
                required_mb = int(self.llm.allocation.get("gpu_mb") or 0)
                if (getattr(self.llm, "vision_server_ready", False)
                        and self.llm.vision_allocation):
                    required_mb += int(
                        self.llm.vision_allocation.get("gpu_mb") or 0)
            else:
                paths = [
                    str(self.cfg.get("chat.local.gguf_path", "") or "").strip(),
                    str(self.cfg.get("chat.local.vision_gguf_path", "") or "").strip(),
                ]
                seen = set()
                for path in paths:
                    if not path or path in seen:
                        continue
                    seen.add(path)
                    alloc = self.llm.preview_allocation(path) or {}
                    required_mb += int(alloc.get("gpu_mb") or 0)
        except Exception:
            required_mb = 0
        if required_mb <= 0:
            try:
                required_mb = int(self.llm.hardware_limits().get("gpu_max", 0) or 0)
            except Exception:
                required_mb = 0
        free_mb = int((target or {}).get("free_mb") or 0)
        ok = bool(target) and (required_mb <= 0 or free_mb >= required_mb)
        free_gb = free_mb / 1024.0
        need_gb = required_mb / 1024.0
        if ok:
            text = f"预检通过：目标卡空闲 {free_gb:.1f} GB，本次需要 {need_gb:.1f} GB"
        elif not target:
            text = f"预检失败：找不到显卡 {target_index}"
        else:
            text = f"显存不足：目标卡空闲 {free_gb:.1f} GB，本次需要 {need_gb:.1f} GB"
        return {
            "ok": ok,
            "target_index": target_index,
            "target_free_mb": free_mb,
            "required_mb": required_mb,
            "target": target,
            "text": text,
        }

    def _invalidate_hardware_cache(self) -> None:
        self._hardware_limits = None
        self._hardware_summary = ""
        try:
            self.llm.invalidate_gpu_cache()
        except Exception:
            pass

    def switch_model_gpu(self, index: int, progress=None, done=None) -> bool:
        """切换本地模型使用的显卡，并按设计稿顺序卸载 / 停服务 / 重载。

        后台线程执行；``progress(text, percent)``、``done(ok, message)`` 都会
        经 :meth:`post` 投递到 Tk 主线程。立即返回是否已开始切换。
        """
        try:
            target_index = int(index)
        except Exception:
            target_index = -1
        devices = self.gpu_devices()
        target = hardware.gpu_by_index(devices, target_index)
        if target is None:
            message = ("未检测到可用显卡，继续使用 CPU 模式" if not devices
                       else f"找不到显卡 {target_index}")
            self._switch_done(done, False, message)
            return False
        if self.selected_gpu_index() == target_index:
            self._switch_done(
                done, True,
                f"当前已经在使用 GPU {target_index} · {target.get('name', '')}，无需切换")
            return True
        with self._gpu_switch_lock:
            if self._gpu_switching:
                self._switch_done(done, False, "正在切换显卡，请稍候…")
                return False
            self._gpu_switching = True
        try:
            threading.Thread(target=self._switch_gpu_worker,
                             args=(target_index, target, progress, done),
                             daemon=True).start()
        except Exception as exc:  # noqa: BLE001
            with self._gpu_switch_lock:
                self._gpu_switching = False
            self._switch_done(done, False, f"切换显卡失败：{type(exc).__name__}: {exc}")
            return False
        return True

    def _switch_progress(self, progress, text: str, percent: int) -> None:
        if not callable(progress):
            return
        text = str(text or "")
        percent = max(0, min(100, int(percent)))

        def emit() -> None:
            try:
                progress(text, percent)
            except Exception:
                pass

        self.post(emit)

    def _switch_done(self, done, ok: bool, message: str) -> None:
        if not callable(done):
            return
        ok = bool(ok)
        message = str(message or "")

        def emit() -> None:
            try:
                done(ok, message)
            except Exception:
                pass

        self.post(emit)

    def _switch_gpu_worker(self, index: int, target: dict, progress, done) -> None:
        """切换显卡的实际步骤（后台线程，不碰 Tk）。"""
        try:
            target_name = str(target.get("name") or f"GPU {index}")
            current = self.selected_gpu_device()
            current_name = str((current or {}).get("name") or "CPU")
            notes: list[str] = []
            precheck = self.gpu_switch_precheck(index)
            self._switch_progress(
                progress, f"准备从 {current_name} 切换到 {target_name}…", 2)
            self._switch_progress(progress, precheck.get("text", ""), 5)

            was_loaded = False
            model_path = ""
            try:
                was_loaded = bool(self.llm.local_ready)
                model_path = str(self.llm.model_path or "")
                if not model_path:
                    model_path = str(self.cfg.get("chat.local.gguf_path", "") or "")
            except Exception:
                pass
            tts_running = False
            try:
                tts_running = bool(self.local_services.running("tts"))
            except Exception:
                pass

            # 1) 卸载 文案 + 视觉 模型（llama-server）
            self._switch_progress(progress, "卸载 文案 + 视觉 模型（llama-server）…", 8)
            try:
                self.llm.unload_local()
            except Exception as exc:  # noqa: BLE001
                notes.append(f"卸载模型失败：{type(exc).__name__}: {exc}")
            self._invalidate_hardware_cache()
            time.sleep(0.4)

            # 2) 停止 语音合成（CosyVoice2）
            self._switch_progress(progress, "停止 语音合成（CosyVoice2）…", 22)
            if tts_running:
                try:
                    self.local_services.stop("tts")
                    deadline = time.time() + 12.0
                    while time.time() < deadline and self.local_services.running("tts"):
                        time.sleep(0.4)
                except Exception as exc:  # noqa: BLE001
                    notes.append(f"停止语音合成失败：{type(exc).__name__}: {exc}")

            # 3) 等待显存释放，最长 15 秒
            required_mb = int(precheck.get("required_mb") or 0)
            self._switch_progress(progress, "等待显存释放，最长 15 秒…", 30)
            free_mb, released = self._switch_wait_vram(index, required_mb, progress)
            if required_mb > 0 and not released:
                notes.append(f"目标卡显存可能不足（空闲 {free_mb / 1024:.1f} GB / "
                             f"需要 {required_mb / 1024:.1f} GB）")

            # 4) 写入配置
            self._switch_progress(progress, "保存显卡设置…", 56)
            try:
                self.cfg.set_local_gpu(index, target_name)
                self.cfg.save()
            except Exception as exc:  # noqa: BLE001
                self._switch_done(
                    done, False, f"保存显卡设置失败：{type(exc).__name__}: {exc}")
                return
            self._invalidate_hardware_cache()

            reload_ok = True
            if was_loaded and model_path:
                self._switch_progress(
                    progress, f"用新卡重新加载，预计 30–90 秒…（GPU{index}）", 62)
                reload_ok, reload_message = self._switch_reload_model(model_path, progress)
                if not reload_ok:
                    notes.append("模型重载失败：" + str(reload_message))
            else:
                self._switch_progress(
                    progress, "当前没有已加载的模型，跳过重载", 84)

            if tts_running:
                self._switch_progress(
                    progress, "在新显卡上重新启动 语音合成（CosyVoice2）…", 88)
                tts_ok, tts_message = self._switch_restart_service("tts", progress)
                if not tts_ok:
                    notes.append("语音合成重启失败：" + str(tts_message))

            message = f"已切换到 GPU {index} · {target_name}"
            try:
                if comfyui.online(timeout=0.6):
                    message += ("。生图服务 ComfyUI 不在本程序管理，"
                                "需要手动重启才能改用新卡。")
            except Exception:
                pass
            if notes:
                message += "；" + "；".join(notes)
            try:
                self.post(self.refresh_backend_status)
            except Exception:
                pass
            self._switch_progress(progress, message, 100)
            self._switch_done(done, not notes, message)
        except Exception as exc:  # noqa: BLE001
            self._log("switch_model_gpu failed:\n" + traceback.format_exc())
            self._switch_done(
                done, False, f"切换显卡失败：{type(exc).__name__}: {exc}")
        finally:
            with self._gpu_switch_lock:
                self._gpu_switching = False

    def _switch_wait_vram(self, index: int, required_mb: int,
                          progress) -> tuple[int, bool]:
        started = time.time()
        free_mb = 0
        while True:
            try:
                devices = hardware.refresh_gpu_devices()
            except Exception:
                devices = []
            try:
                free_mb = int(
                    (hardware.gpu_by_index(devices, index) or {}).get("free_mb") or 0)
            except Exception:
                free_mb = 0
            ok = required_mb <= 0 or free_mb >= required_mb
            elapsed = time.time() - started
            percent = 30 + int(min(1.0, elapsed / 15.0) * 24)
            if ok:
                self._switch_progress(
                    progress, f"目标卡已空闲 {free_mb / 1024:.1f} GB", max(percent, 54))
                return free_mb, True
            if elapsed >= 15.0:
                self._switch_progress(
                    progress,
                    f"等待 15 秒后目标卡空闲 {free_mb / 1024:.1f} GB"
                    f"（需要 {required_mb / 1024:.1f} GB）", 54)
                return free_mb, False
            self._switch_progress(
                progress,
                f"等待显存释放…（目标卡空闲 {free_mb / 1024:.1f} GB / "
                f"需要 {required_mb / 1024:.1f} GB）", percent)
            time.sleep(1.0)

    def _switch_reload_model(self, model_path: str,
                             progress) -> tuple[bool, str]:
        """用新卡重载 llama-server；阻塞等待完成（仅在后台线程调用）。"""
        finished = threading.Event()
        outcome = {"ready": False, "error": "", "text": ""}
        started = time.time()

        def on_progress(text: str) -> None:
            outcome["text"] = str(text or "")

        def on_ready(text: str) -> None:
            outcome["ready"] = True
            outcome["text"] = str(text or "")
            finished.set()

        def on_error(error: str) -> None:
            outcome["error"] = str(error or "")
            finished.set()

        try:
            self.llm.ensure_local(model_path, on_progress, on_ready, on_error)
        except Exception as exc:  # noqa: BLE001
            return False, f"{type(exc).__name__}: {exc}"
        deadline = started + 360.0
        while not finished.wait(1.0):
            elapsed = time.time() - started
            if time.time() > deadline:
                try:
                    self.llm.unload_local()
                except Exception:
                    pass
                return False, "模型重载超时（360 秒）"
            percent = 62 + int(min(1.0, elapsed / 120.0) * 24)
            self._switch_progress(
                progress, outcome["text"] or "用新卡重新加载模型…", percent)
        if outcome["ready"]:
            self._switch_progress(
                progress, outcome["text"] or "模型已在新显卡上加载完成", 88)
            return True, outcome["text"] or "模型加载完成"
        return False, outcome["error"] or "模型重载失败"

    def _switch_restart_service(self, key: str,
                                progress) -> tuple[bool, str]:
        """按新配置重启一个本地服务并等待就绪（仅在后台线程调用）。"""
        services = self.local_services
        started = time.time()
        try:
            accepted = services.start(key)
        except Exception as exc:  # noqa: BLE001
            return False, f"{type(exc).__name__}: {exc}"
        deadline = time.time() + 320.0
        while time.time() < deadline:
            row = next((item for item in services.snapshot()
                        if item.get("key") == key), None)
            if row is None:
                time.sleep(1.0)
                continue
            percent = 88 + int(min(1.0, (time.time() - started) / 120.0) * 8)
            text = str(row.get("message") or row.get("badge") or "正在启动服务…")
            self._switch_progress(progress, text, percent)
            state = row.get("state")
            if state == "ready":
                return True, "语音合成已在新显卡上就绪"
            if state == "error":
                return False, str(row.get("message") or "启动失败")
            if not accepted and state != "loading":
                return False, str(row.get("message") or "无法启动服务")
            time.sleep(1.0)
        return False, "等待语音合成就绪超时"

    def _cancel_preview_sequence(self) -> None:
        self._preview_token += 1
        for attr in ("_preview_job", "_preview_blink_job"):
            job = getattr(self, attr, None)
            if job is not None:
                try:
                    self.root.after_cancel(job)
                except Exception:
                    pass
                setattr(self, attr, None)

    # ---------------------------------------------------------------- memes
    def show_meme(self, path) -> None:
        """Show a sticker above the head and mirror it into the chat."""
        try:
            seconds = float(self.cfg.get("appearance.meme_seconds", MEME_SECONDS))
        except Exception:
            seconds = MEME_SECONDS
        # The static image is for the chat transcript; the head keeps playing
        # the animated GIF/WebP.  Posting first also makes the auto-scroll use
        # the new row.
        if self.chat is not None and getattr(self.chat, "visible", False):
            try:
                self.chat.post_meme(path)
            except Exception:
                self._log("chat meme append error:\n" + traceback.format_exc())
        text = self.brain.speech_text
        self._meme_pending_text = text or None
        self.brain.clear_speech()
        self._meme.play(path, seconds)
        self._present(force=True)

    def _random_emotion_sticker(self, exclude: str = ""):
        # No active short-term emotion still gets a neutral "其他" sticker,
        # while the chat reaction falls back to the default chat action.
        label = EMOTION_LABELS.get(getattr(self.brain, "emotion_key", "")) or "其他"
        try:
            for folder, items in self.meme_menu_categories():
                if folder != label:
                    continue
                images = [path for _name, path, kind in items if kind == "image"]
                if exclude:
                    images = [
                        path for path in images
                        if os.path.normcase(os.path.abspath(str(path))) != exclude
                    ]
                if images:
                    return random.choice(images)
        except Exception:
            self._log("emotion sticker lookup error:\n" + traceback.format_exc())
        return None

    def show_emotion_sticker(self) -> None:
        """Send a random sticker, avoiding back-to-back images and repeats."""
        if not bool(self.cfg.get("appearance.chat_stickers", True)):
            return
        if self.chat is None or not getattr(self.chat, "visible", False):
            return
        try:
            if not self.chat.sticker_space_available():
                return
            exclude = self.chat.last_sticker_path()
        except Exception:
            return
        path = self._random_emotion_sticker(exclude)
        if path is not None:
            self.show_meme(path)

    def _chat_reaction_with_sticker(self) -> None:
        self.brain.chat_reaction()
        self.show_emotion_sticker()

    def _tick_meme(self, now: float) -> None:
        if not self._meme.expired(now):
            return
        text, self._meme_pending_text = self._meme_pending_text, None
        self._meme.stop()
        if text:
            self.brain.say(text)
            self._present(force=True)

    def meme_menu_categories(self):
        """[(emotion folder, [(label, path, kind)])] for the context menu."""
        if self._meme_menu_cache is None:
            self._meme_menu_cache = scan_memes(meme_dir())
        return list(self._meme_menu_cache)

    def play_action_preview(self, action: str) -> None:
        """Interrupt the current action, preview, blink once, then resume idle."""
        try:
            if not self.renderer.actions.has(action):
                return
            seconds = self.renderer.actions.duration(action)
            seconds = max(0.5, min(60.0, seconds))
        except Exception:
            seconds = 8.0
        self._cancel_preview_sequence()
        token = self._preview_token
        # Keep the state alive slightly longer than the clip; the scheduled
        # transition below switches to blink at the exact clip boundary.
        self.brain.set_state(f"preview::{action}", seconds + 0.35)
        try:
            self.renderer.restart_action()
        except Exception:
            pass
        self.brain.say(f"表演：{action}", min(seconds, 4.0))
        self._present(force=True)
        self._preview_job = self.root.after(
            max(120, round(seconds * 1000)), lambda: self._preview_blink(token))

    def _preview_blink(self, token: int) -> None:
        self._preview_job = None
        if token != self._preview_token:
            return
        try:
            seconds = self.renderer.actions.duration("哈欠连天") or 1.8
        except Exception:
            seconds = 1.8
        self.brain.set_state("preview::哈欠连天", seconds + 0.35)
        try:
            self.renderer.restart_action()
        except Exception:
            pass
        self._present(force=True)
        self._preview_blink_job = self.root.after(
            max(100, round(seconds * 1000)), lambda: self._preview_finished(token))

    def _preview_finished(self, token: int) -> None:
        self._preview_blink_job = None
        if token != self._preview_token:
            return
        self.brain.set_state("idle", 0.05)
        try:
            self.renderer.restart_action()
        except Exception:
            pass
        self._present(force=True)

    def test_speech_bubble(self) -> None:
        """Show a test bubble using the configured size and dwell time.

        The sample copy follows the design draft's 气泡文案 preview so the
        user can judge wrap/size against the same three-line reference text.
        """
        self.brain.clear_speech()
        self.brain.say(
            "气泡文案测试：你好，我是你的智能互动宠物大肥鱼，有什么要和我聊的吗？")
        self._present(force=True)

    def _on_tray(self, kind: str) -> None:
        if kind == "double":
            if not self.brain.visible:
                self.show_pet()
            else:
                self.open_chat()
        elif kind == "menu":
            self.post(self._show_tray_menu)
        elif kind == "display":
            self.post(self._on_display_changed)

    def _show_tray_menu(self) -> None:
        try:
            x, y = get_cursor_pos()
        except Exception:
            return
        # Route OS tray-icon right-clicks through the same WebView2 menu as
        # the pet; the old Tk menu has been removed.
        self._show_pet_menu(x, y)

    def _on_display_changed(self) -> None:
        sx, sy, sw, sh = virtual_screen()
        self.brain.set_screen((sx, sy, sw, sh))
        self.win.move(int(self.brain.pos.x), int(self.brain.pos.y))
        self._present(force=True)
        try:
            self.tray.place()
        except Exception:
            pass

    def _save_tray_position(self, x: int, y: int) -> None:
        self.cfg.set("appearance.tray_pos", [int(x), int(y)])
        self.cfg.save()

    def _handle_menu(self, cmd: int) -> None:
        if not cmd or (self._exit_pending and cmd != ID_QUIT):
            return
        # Any explicit non-preview menu action ends a preview sequence.
        if cmd != ID_SPEECH_TEST:
            self._cancel_preview_sequence()
        if cmd == ID_CHAT:
            self.open_chat()
        elif cmd == ID_SPEECH_TEST:
            self.test_speech_bubble()
        elif cmd == ID_FEED:
            if self.brain.feed():
                self.sound.play("feed")
            self._save_state()
        elif cmd == ID_DRINK:
            if self.brain.drink():
                self.sound.play("feed")
            self._save_state()
        elif cmd == ID_PET:
            self._pet_head()
            self.sound.play("click")
        elif cmd == ID_GAME_RPS:
            self.play_mini_game("rps")
        elif cmd == ID_GAME_DICE:
            self.play_mini_game("dice")
        elif cmd == ID_GAME_TTT:
            self.play_mini_game("ttt")
        elif cmd == ID_GAME_MINES:
            self.play_mini_game("mines")
        elif cmd == ID_GAME_SUDOKU:
            self.play_mini_game("sudoku")
        elif cmd == ID_GAME_NUMBER:
            self.play_mini_game("number")
        elif cmd == ID_PLAY:
            self.play_mini_game()
        elif cmd == ID_SETTINGS:
            self.open_settings()
        elif cmd == ID_HIDE:
            self.hide_pet()
        elif cmd == ID_SHOW:
            self.show_pet()
        elif cmd == ID_AUTOSTART:
            self.set_autostart(not bool(self.cfg.get("behavior.autostart", False)))
        elif cmd == ID_MUTE:
            self.set_sound(not bool(self.cfg.get("behavior.sound", True)))
        elif cmd == ID_NETWORK:
            self.set_network_enabled(not bool(self.cfg.get("chat.network_enabled", True)))
        elif cmd == ID_QUIT:
            self.request_exit()

    # ----------------------------------------------------------------- windows
    def open_chat(self, log_session: bool = True) -> None:
        self.post(lambda: self._open_chat_now(log_session))

    def _open_chat_now(self, log_session: bool = True) -> None:
        was_visible = bool(self.chat is not None and self.chat.visible)
        if self.chat is None:
            self.chat = WebChatWindow(self)
        if log_session and (not was_visible or self.chat.session_log is None):
            self.chat.begin_session()
        self.chat.open()
        self.brain.clear_speech()

    def open_settings(self) -> None:
        self.post(self._open_settings_now)

    def _open_settings_now(self) -> None:
        if self.open_webview2_preview():
            self._log("settings: opened with WebView2")
            return
        errors = [str(item) for item in (self.webui.errors or [])
                  if str(item).strip()]
        detail = "\n".join(errors[-4:]) or "WebView2 宿主未能启动"
        self._log("settings: WebView2 failed: " + detail)
        if self._webview_settings is not None:
            try:
                self._webview_settings.close()
            except Exception:
                pass
            self._webview_settings = None
        self.settings = None
        try:
            messagebox.showerror(
                "设置窗口启动失败",
                "设置窗口的 WebView2 页面启动失败。\n\n"
                + detail[:1200] +
                "\n\n请修复或重新安装 Microsoft Edge WebView2 Runtime，"
                "然后重新启动大肥鱼。",
                parent=self.root)
        except Exception:
            pass

    def open_webview2_preview(self, page: str = "settings") -> bool:
        """Open the only settings window (WebView2).  Retained for CLI/callers."""
        if self._webview_settings is None:
            self._webview_settings = WebSettingsWindow(self)
        self.settings = self._webview_settings
        self._webview_settings.open()
        return bool(self._webview_settings._opened)

    def show_pet(self) -> None:
        self.cfg.set("behavior.hidden", False)
        self.cfg.save()
        self.brain.visible = True
        self.win.show()
        try:
            self.win.set_topmost(bool(self.cfg.get("appearance.always_on_top", True)))
        except Exception:
            pass
        self._present(force=True)
        self.brain.greeting()

    def hide_pet(self) -> None:
        self.cfg.set("behavior.hidden", True)
        self.cfg.save()
        self.brain.clear_speech()
        self.brain.visible = False
        self.win.hide()
        if self._pet_bubble_overlay is not None:
            self._pet_bubble_overlay.hide()
        try:
            self.tray.balloon(
                "宠物已隐藏",
                "宠物已隐藏到右下角通知区域，双击宠物图标即可重新显示。",
            )
        except Exception:
            pass

    def hide_to_tray(self) -> None:
        """Hide the pet into the notification area; double-click the tray icon to restore."""
        self.hide_pet()

    def reset_to_initial_position(self) -> None:
        """Dock the pet at the bottom-right of the current work area."""
        try:
            wa = work_area()
            w, h = self.brain.w, self.brain.h
            x = wa[0] + wa[2] - w - 60
            y = wa[1] + wa[3] - h - 48
        except Exception:
            x, y = self._initial_pos
        self.brain.pos.x, self.brain.pos.y = float(x), float(y)
        self.brain.pos.vx = self.brain.pos.vy = 0.0
        self.brain.clamp()
        self.win.move(int(self.brain.pos.x), int(self.brain.pos.y))
        self.cfg.set("window.pos", [int(self.brain.pos.x), int(self.brain.pos.y)])
        self.cfg.save()
        if not self.brain.visible:
            self.show_pet()
        else:
            self._present(force=True)

    def _startup_hello(self) -> None:
        if self.chat and self.chat.visible:
            return
        if bool(self.cfg.get("behavior.do_not_disturb", False)):
            return
        self.brain.greeting()
        self.sound.play("chat")

    # --------------------------------------------------------------- actions
    def play_mini_game(self, kind: str | None = None) -> None:
        if float(self.stats["hunger"]) <= 0.0:
            self.brain.say("大肥鱼没有力气陪你玩耍了", 5)
            return
        titles = {"rps": "猜拳", "dice": "掷骰子", "ttt": "井字棋",
                  "mines": "扫雷", "sudoku": "数独", "number": "猜数字"}
        if self.game_window is not None:
            try:
                if kind in titles and getattr(self.game_window, "TITLE", "") != titles[kind]:
                    self.game_window.close()
                    self.game_window = None
                else:
                    self.game_window.focus()
                    return
            except Exception:
                self.game_window = None
        if kind not in ("rps", "dice", "ttt", "mines", "sudoku", "number"):
            kind = random.choice(("rps", "dice", "ttt", "mines", "sudoku", "number"))
        try:
            factories = {
                "rps": (WebRockPaperScissorsGame, "来猜拳！石头剪刀布～"),
                "dice": (WebDiceGame, "来掷骰子！比谁点数大～"),
                "ttt": (WebTicTacToeGame, "来井字棋！三子连线～"),
                "mines": (WebMinesweeperGame, "来扫雷！7×7 里藏着 7 颗雷～"),
                "sudoku": (WebSudokuGame, "来数独！9×9 慢慢填～"),
                "number": (WebNumberGuessGame, "来猜数字！1 到 100，我藏好啦～"),
            }
            factory, line = factories[kind]
            self.game_window = factory(self)
        except Exception:
            self.game_window = None
            self._log("mini game failed:\n" + traceback.format_exc())
            self.brain.say("小游戏没打开，再点一次试试～", 4)
            return
        self.brain.set_state("happy", 2.4)
        self.brain.say(line, 4)
        self.sound.play("happy")

    def quick_action(self, kind: str) -> str | None:
        if kind == "feed":
            if self.brain.feed():
                self.sound.play("feed")
        elif kind == "drink":
            if self.brain.drink():
                self.sound.play("click")
        elif kind == "pet":
            self._pet_head()
            self.sound.play("click")
        elif kind == "play":
            self.play_mini_game()
        elif kind == "status":
            c = self.brain.context()
            text = (f"肚子 {c['hunger']}/100，心情 {c['mood']}/100，"
                    f"当前情绪：{c.get('emotion', '平静')}。")
            if c["hunger"] < 25:
                text += "有点饿，想吃白米饭。"
            return text
        self.cfg.save()
        return self.brain.current_speech

    def _with_followup(self, reply: str, user_text: str, context: dict | None = None) -> str:
        reply = (reply or "").strip()
        if context and context.get("persona_detail"):
            # The persona file defines its own reply shape and ending.
            return reply
        if not reply or "?" in reply or "？" in reply:
            return reply
        text = user_text or ""
        if any(k in text for k in ("吃", "饭", "饿", "零食")):
            question = "你平时最喜欢吃什么呀？"
        elif any(k in text for k in ("工作", "上班", "学习", "考试", "项目")):
            question = "今天的工作或学习还顺利吗？"
        elif any(k in text for k in ("游戏", "玩", "电影", "剧", "视频")):
            question = "你平时还喜欢玩什么、看什么呀？"
        elif any(k in text for k in ("开心", "难过", "心情", "累", "烦")):
            question = "那你现在的心情怎么样呢？"
        else:
            question = random.choice((
                "那你呢？今天过得怎么样？",
                "你愿意再多说一点吗？",
                "你最近有什么开心的事吗？",
            ))
        return reply.rstrip() + " " + question

    def maybe_generate_image(self, text: str, chat: WebChatWindow) -> bool:
        """Handle an explicit image/sticker request locally via ComfyUI."""
        req = comfyui.parse_request(
            text, EMOTION_LABELS.get(getattr(self.brain, "emotion_key", ""), "其他"))
        if req is None:
            return False
        if not comfyui.online():
            def offline() -> None:
                chat.generated_image_done("", comfyui.OFFLINE_MESSAGE, error=True)
            self.post(offline)
            return True

        def worker() -> None:
            try:
                if req.mode == "sticker":
                    path = comfyui.generate_sticker(req.emotion, req.detail)
                    self._meme_menu_cache = None
                    message = f"画好了，新的{req.emotion}表情包：{path.name}"
                else:
                    path = comfyui.generate_image(req.prompt)
                    message = f"画好了：{path.name}"
                self.post(lambda p=path, m=message: chat.generated_image_done(
                    p, m, sticker=(req.mode == "sticker")))
            except Exception as exc:
                self._log("ComfyUI generation error:\n" + traceback.format_exc())
                def failed() -> None:
                    message = (comfyui.OFFLINE_MESSAGE if not comfyui.online()
                               else "生图失败：" + str(exc))
                    chat.generated_image_done("", message, error=True)
                self.post(failed)

        threading.Thread(target=worker, daemon=True).start()
        return True

    def open_wechat(self) -> None:
        self.post(self._open_wechat_now)

    def _open_wechat_now(self) -> None:
        if self.wechat_panel is None:
            from .webview_wechat import WebWeChatPanel
            self.wechat_panel = WebWeChatPanel(self)
        try:
            self.wechat_panel.show()
        except Exception:
            self._log("wechat panel open error:\n" + traceback.format_exc())

    def request_wechat_replies(self, messages: list[str], done, failed) -> None:
        """Ask for exactly three WeChat-only drafts, without persona/tone."""
        incoming = "\n".join(f"- {line}" for line in messages if line.strip())
        base_prompt = (
            "你是微信代回辅助工具，不是聊天角色。\n"
            "不要使用任何人设、语气词、表情、口头禅或大肥鱼身份。\n"
            "下面是对方连续发来的消息，其中可能有群聊消息：\n"
            f"{incoming}\n\n"
            "必须输出恰好 3 条可以直接发送的中文候选文案，不能只给 2 条。\n"
            "要求：每一条候选都要覆盖所有未读内容，不要把多条消息拆成互不相关的回复。\n"
            "如果最后两个问题彼此无关，三条候选中有一条 kind 为 extra，"
            "内容以“再补一条：”开头；其余两条 kind 为 reply。\n"
            "只输出一个包含 3 个对象的 JSON 数组，不要输出解释："
            '[{"kind":"reply","text":"..."},{"kind":"reply","text":"..."},'
            '{"kind":"extra","text":"再补一条：..."}]\n'
            "不要加 [大肥鱼代回] 或 [大肥鱼代笔] 前缀。"
        )

        def emit(candidates: list[dict]) -> None:
            seen = set()
            clean = []
            for item in candidates:
                text = str(item.get("text", "")).strip()
                if text and text not in seen:
                    seen.add(text)
                    clean.append({"kind": "extra" if item.get("kind") == "extra" else "reply",
                                  "text": text})
                if len(clean) == 3:
                    break
            fallbacks = [
                "收到，我先确认一下，稍后回复你。",
                "我看一下，确认后给你答复。",
            ]
            for text in fallbacks:
                if len(clean) >= 3:
                    break
                if text not in seen:
                    seen.add(text)
                    clean.append({"kind": "reply", "text": text})
            self.post(lambda: done(clean[:3]))

        def ask(prompt: str, retry: bool) -> None:
            def on_done(reply: str) -> None:
                candidates = parse_wechat_candidates(reply)
                if len(candidates) >= 3 or not retry:
                    emit(candidates)
                    return
                strict = (prompt + "\n上次返回不足 3 条。这次必须严格返回 3 个对象，"
                          "不能省略、不能只返回 2 条。")
                self.post(lambda: ask(strict, False))

            try:
                self.llm.chat(
                    [], prompt, {},
                    lambda _chunk: None,
                    on_done,
                    lambda error: self.post(lambda: failed(error)),
                )
            except Exception as exc:
                self.post(lambda: failed(str(exc)))

        ask(base_prompt, True)

    def handle_link_chat(self, messages: list[dict]) -> str:
        """Generate one reply for a paired phone using the PC's current engine.

        The phone sends the full prompt (including its persona and the memory it
        selected).  That prompt replaces the PC persona for this request; the
        PC still chooses the model/engine and its current on/offline state.
        This method blocks the HTTP thread until the model replies and never
        touches the PC chat window.
        """
        if not isinstance(messages, list):
            raise ValueError("消息格式不正确")
        system_prompt = ""
        conversation: list[dict] = []
        for item in messages[-40:]:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role") or "")
            text = str(item.get("content") or item.get("text") or "").strip()
            if not text:
                continue
            if role == "system":
                system_prompt = text[:8000]
            elif role in ("assistant", "pet"):
                conversation.append({"role": "pet", "text": text[:4000]})
            elif role == "user":
                conversation.append({"role": "user", "text": text[:4000]})
        last_user = ""
        for index in range(len(conversation) - 1, -1, -1):
            if conversation[index]["role"] == "user":
                last_user = conversation.pop(index)["text"]
                break
        if not last_user:
            raise ValueError("没有用户消息")
        if len(conversation) > CHAT_HISTORY_MESSAGES:
            conversation = conversation[-CHAT_HISTORY_MESSAGES:]
        result = {"reply": "", "error": ""}
        done = threading.Event()

        def start() -> None:
            try:
                context = self.brain.context()
                if system_prompt:
                    # build_system_prompt() wraps persona_detail with the common
                    # rules; the phone's prompt already contains its memory.
                    context["persona_name"] = "手机端人设"
                    context["persona_detail"] = system_prompt
                else:
                    memory_ctx = self.memory.recall_context(last_user)
                    if memory_ctx.get("text"):
                        context["memory_text"] = memory_ctx["text"]
                    persona = self.cfg.active_persona_data()
                    if persona:
                        context["persona_name"] = str(persona.get("name", ""))
                        context["persona_detail"] = str(persona.get("detail", ""))
                    else:
                        context["persona_name"] = "默认人设"
                        context["persona_detail"] = default_persona_text()

                def on_delta(_chunk: str) -> None:
                    return

                def on_done(reply: str) -> None:
                    result["reply"] = str(reply or "")
                    done.set()

                def on_error(error: str) -> None:
                    result["error"] = str(error or "生成回复失败")
                    done.set()

                self.llm.chat(list(conversation), last_user, context,
                              on_delta, on_done, on_error)
            except Exception as exc:
                result["error"] = str(exc)
                done.set()

        self.post(start)
        if not done.wait(115.0):
            raise RuntimeError("电脑端生成回复超时")
        if result["error"]:
            raise RuntimeError(result["error"])
        reply = result["reply"].strip()
        if not reply:
            raise RuntimeError("电脑端返回了空回复")
        return reply

    def request_chat(self, text: str, chat: WebChatWindow) -> None:
        self.proactive.note_activity()
        if self.maybe_generate_image(text, chat):
            return
        try:
            handled, reply = computer_control.handle(text, chat.win)
        except Exception:
            handled, reply = False, ""
            self._log("computer control error:\n" + traceback.format_exc())
        if handled:
            def apply_command() -> None:
                reply_text = (reply or "").strip() or "电脑操作已完成。"
                self.history.append("pet", reply_text)
                self.history.save()
                if self.chat:
                    self.chat.stream_done(reply_text)
                # Program-control replies are text + TTS only; no reaction
                # sticker/image or chat sound should be attached.
                if self.chat is not None:
                    self.chat.speak_reply(reply_text)
                else:
                    self.speak_text(reply_text)
                self.refresh_backend_status()

            apply_command()
            return
        history = self.history.recent(CHAT_HISTORY_MESSAGES)
        if history and history[-1].get("role") == "user" and history[-1].get("text") == text:
            history = history[:-1]
        context = self.brain.context()
        memory_ctx = self.memory.recall_context(text)
        if memory_ctx.get("text"):
            context["memory_text"] = memory_ctx["text"]
        if memory_ctx.get("direct"):
            context["memory_direct"] = True
        if memory_ctx.get("answers"):
            context["memory_answers"] = memory_ctx["answers"]
        if memory_ctx.get("mode"):
            context["memory_mode"] = memory_ctx["mode"]
        persona = self.cfg.active_persona_data()
        if persona:
            context["persona_name"] = str(persona.get("name", ""))
            context["persona_detail"] = str(persona.get("detail", ""))
        else:
            context["persona_name"] = "默认人设"
            context["persona_detail"] = default_persona_text()
        default_persona_active = not bool(persona)

        memory_direct = bool(memory_ctx.get("direct"))
        memory_mode = str(memory_ctx.get("mode") or "")
        memory_facts = [
            item for item in (memory_ctx.get("facts") or [])
            if isinstance(item, dict)
        ]
        memory_present = bool(
            str(memory_ctx.get("text") or "").strip()
            or memory_ctx.get("answers") or memory_facts
        )
        buffer_stream = (
            memory_direct and memory_mode == "fact" and bool(memory_facts)
        )

        def missing_memory_reply() -> str:
            if memory_mode == "activity":
                return "你最近在做什么，我还没有记住呢。"
            if memory_mode == "preference":
                return "你喜欢什么，我还没有记住呢。"
            if memory_mode == "list":
                return "你之前跟我说过什么，我还没记住呢。"
            return "这个我还没记住呢，你之前没告诉过我吧？"

        def style_memory_fallback(reply: str) -> str:
            text = str(reply or "").strip()
            if not text or not default_persona_active:
                return text
            body = text if text.startswith("老大") else "老大，" + text
            if body.endswith("。"):
                body = body[:-1]
            if not body.endswith("~鲸鲸"):
                body += "~鲸鲸"
            return body

        def fact_fallback_reply() -> str:
            parts: list[str] = []
            for item in memory_facts:
                reply = str(item.get("reply") or "").strip()
                if reply and reply not in parts:
                    parts.append(reply)
            if not parts:
                return missing_memory_reply()
            if len(parts) == 1:
                return "当然记得：" + parts[0] + "。"
            return "当然记得：" + "；".join(parts) + "。"

        def alternate_memory_reply() -> str:
            if memory_mode == "fact" and memory_facts:
                return fact_fallback_reply()
            raw_answers = [
                str(item).strip() for item in (memory_ctx.get("answers") or [])
                if str(item).strip()
            ]
            if not raw_answers:
                return missing_memory_reply()
            cleaned: list[str] = []
            for item in raw_answers:
                text = (
                    item.replace("用户之前说过：", "你之前说过：")
                    .replace("你自己的", "我的")
                    .replace("用户的名字", "你的名字")
                    .replace("用户的生日", "你的生日")
                    .replace("用户住在", "你住在")
                    .replace("用户养了", "你养了")
                    .replace("用户的手机号", "你的手机号")
                    .replace("用户的工作", "你的工作")
                    .replace("用户的", "你的")
                    .rstrip("。")
                )
                if text and text not in cleaned:
                    cleaned.append(text)
            if not cleaned:
                return missing_memory_reply()
            if memory_mode == "list":
                return "我记得这些：" + "；".join(cleaned) + "。"
            return "我记得：" + "；".join(cleaned) + "。"

        def reply_contains_facts(reply: str) -> bool:
            if not reply:
                return False
            for item in memory_facts:
                value = str(item.get("value") or "").strip()
                if value and value not in reply:
                    return False
            return True

        def finish_reply(reply: str) -> None:
            def apply() -> None:
                reply_text = (reply or "").strip() or "（吐了个泡泡）"
                reply_text = self._with_followup(reply_text, text, context)
                self.history.append("pet", reply_text)
                self.history.save()
                try:
                    self.memory.consider_turn(text, reply_text)
                except Exception:
                    self._log("memory learn error:\n" + traceback.format_exc())
                if self.chat:
                    self.chat.stream_done(reply_text)
                self._chat_reaction_with_sticker()
                if self.chat is not None:
                    self.chat.speak_reply(reply_text)
                else:
                    self.speak_text(reply_text)
                self.sound.play("chat")
                self.refresh_backend_status()
                if self.settings is not None:
                    try:
                        self.settings.refresh_memory_panel()
                    except Exception:
                        pass

            self.post(apply)

        def on_delta(chunk: str) -> None:
            if buffer_stream:
                return
            self.post(lambda t=chunk: chat.stream_update(t) if self.chat else None)

        def on_done(reply: str) -> None:
            reply_text = (reply or "").strip()
            if buffer_stream and not reply_contains_facts(reply_text):
                reply_text = style_memory_fallback(fact_fallback_reply())
            elif not reply_text and memory_direct:
                reply_text = style_memory_fallback(alternate_memory_reply())
            finish_reply(reply_text)

        def on_error(err: str) -> None:
            if memory_direct and (memory_facts or memory_ctx.get("answers")):
                finish_reply(style_memory_fallback(alternate_memory_reply()))
                return
            def apply() -> None:
                if self.chat:
                    self.chat.stream_done("", error=err)
                self.refresh_backend_status()

            self.post(apply)

        if memory_direct and not memory_present:
            finish_reply(style_memory_fallback(missing_memory_reply()))
            return

        try:
            memory_engine = self.llm.engine_choice()
        except Exception:
            memory_engine = ""
        if memory_direct and memory_present and memory_engine == "offline":
            # The offline companion replies are generic by design; exact
            # memory answers are better served locally in that mode.
            finish_reply(style_memory_fallback(alternate_memory_reply()))
            return

        self.llm.chat(history, text, context, on_delta, on_done, on_error)

    def request_vision_analysis(self, instruction: str, image_path: str,
                                chat: WebChatWindow) -> None:
        """Ask a vision model to analyze a captured screenshot."""
        instruction = (instruction or "").strip()[:MAX_INPUT_CHARS] or (
            "请详细查看这张截图，提取其中的文字、图标、图表和关键数据，并用中文解释。")
        try:
            if not self.llm.vision_available():
                chat.vision_analysis_done(
                    "", "当前对话模型不支持视觉。请加载支持视觉的 GGUF 主模型并配置 mmproj，"
                        "或使用支持图片输入的在线模型。")
                return
        except Exception:
            pass
        context = self.brain.context()
        persona = self.cfg.active_persona_data()
        if persona:
            context["persona_name"] = str(persona.get("name", ""))
            context["persona_detail"] = str(persona.get("detail", ""))
        else:
            context["persona_name"] = "默认人设"
            context["persona_detail"] = default_persona_text()
        prompt = (
            "【截图分析任务】\n"
            f"用户要求：{instruction}\n\n"
            "请仔细观察这张截图：\n"
            "1. 如果截图中有图表、表格或图标，请准确读出标题、图例、坐标、单位和关键数值；\n"
            "2. 概括截图中的主要信息、趋势、结论或异常；\n"
            "3. 结合用户要求进行必要的计算、对比或解释；\n"
            "4. 只描述截图中能看到的内容，不要编造；看不清楚就明确说明。\n"
            "请用中文直接输出详细结果。"
        )

        def on_delta(chunk: str) -> None:
            self.post(lambda: chat.stream_update(chunk))

        def on_done(reply: str) -> None:
            def apply() -> None:
                text = (reply or "").strip()
                if not text:
                    chat.vision_analysis_done("", "视觉模型没有返回分析内容。")
                    return
                try:
                    self.history.append("pet", text)
                    self.history.save()
                except Exception:
                    self._log("vision analysis history error:\n" + traceback.format_exc())
                chat.vision_analysis_done(text)
                self._chat_reaction_with_sticker()
                self.sound.play("chat")
                self.refresh_backend_status()

            self.post(apply)

        def on_error(err: str) -> None:
            self._log("vision analysis error: " + str(err))
            self.post(lambda: chat.vision_analysis_done("", str(err)))

        self.llm.vision_chat(image_path, prompt, context, on_delta, on_done, on_error)

    def request_document_summary(self, instruction: str, document: dict,
                                 chat: WebChatWindow) -> None:
        """Ask the current LLM engine to summarize an attached document."""
        instruction = (instruction or "").strip()[:MAX_INPUT_CHARS] or "请总结这份文档的核心内容、关键结论和重要信息。"
        text = str(document.get("text") or "").strip()
        images = [str(item) for item in (document.get("images") or [])
                  if str(item).strip()]
        if not text and images:
            self._request_pdf_vision_summary(instruction, document, images, chat)
            return
        if not text:
            chat.document_summary_done("", "文档没有可读取的文字内容。")
            return
        try:
            if self.llm.engine_choice() == "offline":
                chat.document_summary_done(
                    "", "文档总结需要本地 GGUF 模型或在线 API；离线陪伴模式无法完成。")
                return
        except Exception:
            pass
        max_chars = DOCUMENT_MAX_CHARS
        try:
            if self.llm.local_ready and self.llm.allocation:
                context_limit = int(self.llm.allocation.get("ctx", 0) or 0)
                if context_limit:
                    max_chars = max(1500, min(DOCUMENT_MAX_CHARS, context_limit))
        except Exception:
            pass
        truncated = len(text) > max_chars
        source = text[:max_chars]
        if truncated:
            source += (f"\n\n[文档内容较长，以上仅为前 {max_chars} 字；"
                       "请在总结中提醒用户。]")
        context = self.brain.context()
        persona = self.cfg.active_persona_data()
        if persona:
            context["persona_name"] = str(persona.get("name", ""))
            context["persona_detail"] = str(persona.get("detail", ""))
        else:
            context["persona_name"] = "默认人设"
            context["persona_detail"] = default_persona_text()
        prompt = (
            "【文档总结任务】\n"
            f"文件名：{document.get('name', '未命名文档')}\n"
            f"文档类型：{document.get('kind', '文档')}\n"
            f"用户要求：{instruction}\n\n"
            "请直接输出一份适合快速阅读的中文总结：先给出一句话核心结论，再列出关键要点；"
            "保留重要数字、结论、待办和风险；不要编造文档中没有的信息；"
            "不要使用 Markdown 代码块，不要询问用户问题。\n\n"
            "===== 文档内容开始 =====\n"
            f"{source}\n"
            "===== 文档内容结束 ====="
        )

        def on_delta(chunk: str) -> None:
            self.post(lambda: chat.stream_update(chunk))

        def on_done(reply: str) -> None:
            def apply() -> None:
                summary = (reply or "").strip()
                if not summary:
                    chat.document_summary_done("", "模型没有返回总结内容。")
                    return
                try:
                    self.history.append("pet", summary)
                    self.history.save()
                except Exception:
                    self._log("document summary history error:\n" + traceback.format_exc())
                chat.document_summary_done(summary)
                self._chat_reaction_with_sticker()
                self.sound.play("chat")
                self.refresh_backend_status()

            self.post(apply)

        def on_error(err: str) -> None:
            self._log("document summary error: " + str(err))
            self.post(lambda: chat.document_summary_done("", str(err)))

        self.llm.chat([], prompt, context, on_delta, on_done, on_error)

    def _request_pdf_vision_summary(self, instruction: str, document: dict,
                                    images: list[str], chat: WebChatWindow) -> None:
        """Summarize a scan-only PDF from extracted page images.

        Text PDFs keep the cheap text pipeline.  Image-only PDFs have no text
        layer for pypdf to return, so their pages are sent to the same vision
        model used by the chat's screenshot/image analysis path instead of
        reporting the file as unreadable.
        """
        state = {"finished": False}

        def cleanup() -> None:
            try:
                self.study.release_pdf_page_images(images)
            except Exception:
                pass

        def finish(reply: str = "", error: str | None = None) -> None:
            if state["finished"]:
                return
            state["finished"] = True
            cleanup()
            if error is not None:
                self._log("document vision error: " + str(error))
                message = str(error or "").strip() or "扫描 PDF 解析失败。"
                self.post(lambda: chat.document_summary_done("", message))
                return
            summary = str(reply or "").strip()

            def apply() -> None:
                if not summary:
                    chat.document_summary_done("", "视觉模型没有返回解析内容。")
                    return
                try:
                    self.history.append("pet", summary)
                    self.history.save()
                except Exception:
                    self._log("pdf vision summary history error:\n"
                              + traceback.format_exc())
                chat.document_summary_done(summary)
                self._chat_reaction_with_sticker()
                self.sound.play("chat")
                self.refresh_backend_status()

            self.post(apply)

        try:
            if not self.llm.vision_available():
                finish(error="这份 PDF 没有可提取的文字层（扫描/图片版），需要视觉模型才能解析。"
                             "请加载支持视觉的本地模型（主模型 + mmproj），"
                             "或切换到支持图片的在线模型；也可以把页面截图后用「图片解析」。")
                return
        except Exception as exc:  # noqa: BLE001
            finish(error=f"检查视觉模型失败：{exc}")
            return

        context = self.brain.context()
        persona = self.cfg.active_persona_data()
        if persona:
            context["persona_name"] = str(persona.get("name", ""))
            context["persona_detail"] = str(persona.get("detail", ""))
        else:
            context["persona_name"] = "默认人设"
            context["persona_detail"] = default_persona_text()
        prompt = (
            "【扫描 PDF 视觉解析任务】\n"
            f"文件名：{document.get('name', '未命名文档')}\n"
            f"用户要求：{instruction}\n\n"
            f"这份 PDF 没有可提取的文字层。下面按页顺序附上前 {len(images)} 页的页面图像。\n"
            "请像阅读原文一样逐页查看，再按用户要求直接输出中文结果：\n"
            "1. 如果是文档、票据或书页，尽量准确提取标题、正文、表格、数字和关键结论；\n"
            "2. 如果是漫画或图文页，说明画面内容、人物关系、关键动作和剧情进展；\n"
            "3. 只依据图片中确实可见的内容，不猜测看不清的文字，不编造未提供的页面；\n"
            "4. 如果只有部分页面无法完成完整总结，请明确说明看到的页数和范围。\n"
            "不要使用 Markdown 代码块，不要询问用户问题。"
        )

        def on_delta(chunk: str) -> None:
            self.post(lambda: chat.stream_update(chunk))

        def on_done(reply: str) -> None:
            finish(reply)

        def on_error(err: str) -> None:
            finish(error=str(err or "扫描 PDF 解析失败。"))

        try:
            self.llm.vision_chat(images, prompt, context, on_delta, on_done, on_error)
        except Exception as exc:  # noqa: BLE001
            finish(error=str(exc))

    def start_proactive_chat(self) -> None:
        """Ask the current model for one self-initiated opening line."""
        if self._quitting or getattr(self.llm, "_busy", False):
            return
        chat = self.chat if (self.chat is not None and getattr(self.chat, "visible", False)) else None
        if chat is not None and getattr(chat, "_busy", False):
            return
        history = self.history.recent(CHAT_HISTORY_MESSAGES)
        context = self.brain.context()
        persona = self.cfg.active_persona_data()
        if persona:
            context["persona_name"] = str(persona.get("name", ""))
            context["persona_detail"] = str(persona.get("detail", ""))
        else:
            context["persona_name"] = "默认人设"
            context["persona_detail"] = default_persona_text()
        context["proactive"] = True
        last_user = next((str(m.get("text") or "") for m in reversed(history)
                          if m.get("role") == "user" and m.get("text")), "")
        if last_user:
            memory_text = self.memory.recall_text(last_user)
            if memory_text:
                context["memory_text"] = memory_text

        def on_delta(_chunk: str) -> None:
            # Proactive lines are short; showing a typing bubble in the chat
            # window is optional and would complicate its busy state.
            return None

        def on_done(reply: str) -> None:
            def apply() -> None:
                text = (reply or "").strip()
                if not text:
                    return
                recorded = False
                if chat is not None and getattr(chat, "visible", False):
                    try:
                        chat.post_pet(text)
                        recorded = True
                    except Exception:
                        recorded = False
                if not recorded:
                    self.history.append("pet", text)
                    self.history.save()
                    self.brain.say(text, 8)
                self._chat_reaction_with_sticker()
                if chat is not None and getattr(chat, "visible", False):
                    chat.speak_reply(text)
                else:
                    self.speak_text(text)
                self.sound.play("chat")
            self.post(apply)

        def on_error(err: str) -> None:
            self._log("proactive chat error: " + str(err))

        trigger = "（现在没有人说话。你可以主动找她说一句话。）"
        self.llm.chat(history, trigger, context, on_delta, on_done, on_error)

    # ----------------------------------------------------------------- config
    def refresh_backend_status(self) -> None:
        if self.chat is not None:
            try:
                self.chat.refresh_status()
            except Exception:
                pass

    def set_network_enabled(self, enabled: bool) -> None:
        self.cfg.set("chat.network_enabled", bool(enabled))
        self.cfg.save()
        if self.chat is not None:
            # Older chat windows had a network switch; current ones do not.
            net_var = getattr(self.chat, "net_var", None)
            if net_var is not None:
                try:
                    net_var.set(bool(enabled))
                except Exception:
                    pass
            try:
                self.chat.refresh_status()
            except Exception:
                pass
        self.brain.say("网络打开啦，大肥鱼可以上网学习了～" if enabled else "网络关掉了，大肥鱼进入省电模式～", 4)

    def start_study_capture(self, chat: WebChatWindow) -> None:
        self.study.select_region(
            self.root, lambda bbox: self._capture_region_for_vision(bbox, chat))

    def _capture_region_for_vision(self, bbox: tuple[int, int, int, int],
                                   chat: WebChatWindow) -> None:
        self.brain.say("截图收到，鱼鱼看一下…", 3.0)

        def worker() -> None:
            try:
                path = self.study.capture_region(bbox)
            except Exception as exc:  # noqa: BLE001
                error = str(exc)
                self._log("screenshot capture failed:\n" + traceback.format_exc())
                self.post(lambda: chat.screenshot_failed(error))
                return
            self.post(lambda: chat.attach_screenshot(str(path)))

        threading.Thread(target=worker, daemon=True).start()

    def start_media_analysis(self, chat: WebChatWindow) -> None:
        """Pick one image or PDF for chat analysis with a preview."""
        if getattr(chat, "_busy", False):
            return
        path = filedialog.askopenfilename(
            parent=chat.win,
            title="选择要解析的图片或 PDF",
            filetypes=[
                ("图片或 PDF", "*.png *.jpg *.jpeg *.bmp *.gif *.webp "
                                "*.tif *.tiff *.jfif *.avif *.pdf"),
                ("图片", "*.png *.jpg *.jpeg *.bmp *.gif *.webp "
                         "*.tif *.tiff *.jfif *.avif"),
                ("PDF 文档", "*.pdf"),
                ("所有文件", "*.*"),
            ],
        )
        if not path:
            return
        p = Path(path)
        ext = p.suffix.lower()
        try:
            size_mb = p.stat().st_size / (1024 * 1024)
        except OSError as exc:
            messagebox.showerror("图片解析", f"无法读取文件：{exc}", parent=chat.win)
            return
        image_exts = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp",
                      ".tif", ".tiff", ".jfif", ".avif"}
        if ext in image_exts:
            if size_mb > 300:
                messagebox.showerror("图片解析", "图片不能超过 300 MB。",
                                     parent=chat.win)
                return
            self.brain.say("让我看看这张图片…", 3)
            self.post(lambda: chat.attach_screenshot(str(p), "图片"))
            return
        if ext == ".pdf":
            if size_mb > 100:
                messagebox.showerror("图片解析", "PDF 不能超过 100 MB。",
                                     parent=chat.win)
                return
            self.brain.say("让我看看这份 PDF…", 3)
            self._attach_document_path(str(p), chat, "PDF")
            return
        messagebox.showinfo("图片解析", "请选择图片或 PDF 文件。", parent=chat.win)

    def start_document_study(self, chat: WebChatWindow) -> None:
        if getattr(chat, "_busy", False):
            return
        path = filedialog.askopenfilename(
            parent=chat.win,
            title="选择要解析的文档",
            filetypes=[
                ("全部支持文档", "*.txt *.docx *.doc *.pdf *.xlsx *.xls *.pptx *.ppt"),
                ("文本文件", "*.txt"),
                ("Word 文档", "*.docx *.doc"),
                ("PDF 文档", "*.pdf"),
                ("Excel 表格", "*.xlsx *.xls"),
                ("PowerPoint 演示文稿", "*.pptx *.ppt"),
                ("所有文件", "*.*"),
            ],
        )
        if not path:
            return
        self._attach_document_path(path, chat, "文档")

    def _attach_document_path(self, path: str, chat: WebChatWindow,
                              label: str = "文档") -> None:
        try:
            if Path(path).stat().st_size > 100 * 1024 * 1024:
                messagebox.showerror(
                    "文档解析", "文档不能超过 100 MB。", parent=chat.win)
                return
        except OSError as exc:
            messagebox.showerror(
                "文档解析", f"无法读取文件：{exc}", parent=chat.win)
            return
        token = uuid.uuid4().hex
        chat.attach_document(path, token, label)
        started = time.monotonic()
        done = threading.Event()
        timer = None

        def finish(callback) -> None:
            if done.is_set():
                return
            done.set()
            if timer is not None:
                try:
                    timer.cancel()
                except Exception:
                    pass
            self.post(callback)

        def timeout() -> None:
            if done.is_set():
                return
            done.set()
            self._log(f"document read timeout: {path}")
            self.post(lambda: chat.document_attach_failed(
                path, f"文档读取超时（{int(read_timeout)} 秒），请换一个文件或拆分文档后再试。",
                token))

        def worker() -> None:
            try:
                text, kind = self.study.extract_document_for_summary(path)
            except Exception as exc:  # noqa: BLE001
                if (suffix == ".pdf"
                        and isinstance(exc, NoReadableTextError)):
                    try:
                        pages = self.study.extract_pdf_page_images(path)
                    except Exception as page_exc:  # noqa: BLE001
                        self._log(
                            "document PDF page extraction failed:\n"
                            + traceback.format_exc())
                        error = str(page_exc)
                    else:
                        self._log(
                            f"document PDF visual pages ok: {Path(path).name} "
                            f"pages={len(pages)} "
                            f"in {time.monotonic() - started:.2f}s")
                        finish(lambda p=pages: chat.document_pages_attached(
                            path, p, "PDF 文档 · 扫描图片", token))
                        return
                else:
                    error = str(exc)
                self._log("document study failed:\n" + traceback.format_exc())
                finish(lambda: chat.document_attach_failed(path, error, token))
                return
            self._log(f"document read ok: {Path(path).name} "
                      f"in {time.monotonic() - started:.2f}s")
            finish(lambda: chat.document_attached(path, text, kind, token))

        suffix = Path(path).suffix.lower()
        read_timeout = 60.0 if suffix in {".doc", ".xls", ".ppt"} else (
            30.0 if suffix == ".pdf" else 5.0)
        timer = threading.Timer(read_timeout, timeout)
        timer.daemon = True
        timer.start()
        threading.Thread(target=worker, daemon=True).start()

    def start_file_study(self, chat: WebChatWindow) -> None:
        path = filedialog.askopenfilename(
            parent=chat.win,
            title="选择要学习的文件（图片 / 视频 / 文档）",
            filetypes=[
                ("所有文件", "*.*"),
                ("图片", "*.png *.jpg *.jpeg *.bmp *.gif *.webp *.tif *.tiff *.ico"),
                ("视频", "*.mp4 *.mkv *.avi *.mov *.wmv *.flv *.webm *.m4v *.mpg *.mpeg"),
                ("文档", "*.pdf *.docx *.doc *.xlsx *.xls *.pptx *.ppt *.txt *.md *.csv *.json"),
            ],
        )
        if not path:
            return
        self.brain.say("让我看看这个文件里有什么…", 3)
        threading.Thread(target=self._learn_file_worker, args=(path, chat),
                         daemon=True).start()

    def _learn_file_worker(self, path: str, chat: WebChatWindow) -> None:
        try:
            text = self.study.learn_file(path)
        except Exception:
            self._log("file study failed:\n" + traceback.format_exc())
            text = "【文件学习失败】这个文件我没能读出来，换一个文件或先解压/转换格式再试试吧。"
        self.post(lambda: self._finish_file_learning(text, chat))

    def _finish_file_learning(self, text: str, chat: WebChatWindow) -> None:
        try:
            if chat.win.winfo_exists():
                chat.post_learning(text)
        except Exception:
            pass
        self.brain.set_state("talk", 2.2)
        self.brain.say("文件看完啦，我把学到的内容发到聊天里了～", 5)

    def _learn_region(self, bbox: tuple[int, int, int, int], chat: WebChatWindow) -> None:
        self.brain.say("让我读一下选区里的文字和画面…", 3)
        threading.Thread(target=self._learn_region_worker, args=(bbox, chat),
                         daemon=True).start()

    def _learn_region_worker(self, bbox: tuple[int, int, int, int], chat: WebChatWindow) -> None:
        try:
            text = self.study.learn_region(bbox)
        except Exception:
            self._log("study failed:\n" + traceback.format_exc())
            text = "【学习失败】这次没能读取选中的画面，再点一次「学习」试试吧。"
        self.post(lambda: self._finish_region_learning(text, chat))

    def _finish_region_learning(self, text: str, chat: WebChatWindow) -> None:
        try:
            if chat.win.winfo_exists():
                chat.post_learning(text)
        except Exception:
            pass
        self.brain.set_state("talk", 2.2)
        self.brain.say("截图里的文字和画面都看完啦，我已经发到聊天里～", 5)

    def set_engine(self, engine: str) -> None:
        self.cfg.set("chat.engine", engine)
        self.cfg.save()
        self.refresh_backend_status()

    def set_scale(self, value: float) -> None:
        value = clamp(float(value), SCALE_MIN, SCALE_MAX)
        self._scale_pending = value
        self.cfg.set("appearance.scale", round(value, 2))
        self.cfg.save()
        if self._scale_job:
            try:
                self.root.after_cancel(self._scale_job)
            except Exception:
                pass
        self._scale_job = self.root.after(240, self._apply_scale)

    def _apply_scale(self) -> None:
        self._scale_job = None
        value = clamp(float(self._scale_pending), SCALE_MIN, SCALE_MAX)
        self.user_scale = value
        self.cfg.set("appearance.scale", round(value, 2))
        self.cfg.save()
        eff = clamp(value * self.dpi, SCALE_MIN, 1.8)
        self.renderer.set_scale(eff)
        self.brain.set_scale(eff)
        self.win.move(int(self.brain.pos.x), int(self.brain.pos.y))
        self._present(force=True)

    def set_topmost(self, topmost: bool) -> None:
        self.cfg.set("appearance.always_on_top", bool(topmost))
        self.cfg.save()
        try:
            self.win.set_topmost(bool(topmost))
        except Exception:
            pass
        if self._pet_bubble_overlay is not None:
            self._pet_bubble_overlay.set_topmost(bool(topmost))

    def set_chat_stickers(self, enabled: bool) -> None:
        self.cfg.set("appearance.chat_stickers", bool(enabled))
        self.cfg.save()

    # ------------------------------------------------------------ link mode
    def _start_link_service_if_enabled(self) -> None:
        if not bool(self.cfg.get("link.enabled", False)):
            return
        if self.link_mode.start():
            return
        self._log("link: association service failed to start: " +
                  (self.link_mode.error or "unknown"))
        self.cfg.set("link.enabled", False)
        self.cfg.save()

    def _on_link_pair_request(self, request_id: str) -> None:
        self.post(lambda rid=request_id: self._present_link_pair_request(rid))

    def _present_link_pair_request(self, request_id: str) -> None:
        ws = self._webview_settings
        if ws is not None and getattr(ws, "_opened", False):
            try:
                ws.show_link_pair_request(request_id)
                return
            except Exception:
                self._log("link: show pair request failed:\n" +
                          traceback.format_exc())
        try:
            self.link_mode.reject_request(request_id, "pc_ui_not_open")
        except Exception:
            pass

    def _on_link_state_changed(self) -> None:
        self.post(self._push_link_state)

    def _push_link_state(self) -> None:
        ws = self._webview_settings
        if ws is not None and getattr(ws, "_opened", False):
            try:
                ws._send_link_state()
            except Exception:
                pass

    def set_link_enabled(self, enabled: bool) -> bool:
        enabled = bool(enabled)
        if enabled:
            self.cfg.set("link.enabled", True)
            if not self.link_mode.start():
                self.cfg.set("link.enabled", False)
                self.cfg.save()
                return False
            self.cfg.save()
            return True
        self.link_mode.stop()
        self.cfg.set("link.enabled", False)
        self.cfg.save()
        ws = self._webview_settings
        if ws is not None:
            try:
                ws.close_link_overlays()
            except Exception:
                pass
        return True

    def set_sound(self, enabled: bool) -> None:
        self.cfg.set("behavior.sound", bool(enabled))
        self.cfg.save()
        self.sound.enabled = bool(enabled)

    def speak_text(self, text: str, force: bool = False, on_done=None) -> None:
        try:
            self.voice.speak(text, force=force, on_done=on_done)
            if self.voice.error:
                self._log("tts error: " + self.voice.error)
        except Exception:
            self._log("tts failed:\n" + traceback.format_exc())
            if callable(on_done):
                try:
                    on_done()
                except Exception:
                    pass

    def start_speech_stream(self, on_done=None):
        """Start an incrementally-fed utterance for a streamed reply."""
        try:
            return self.voice.begin_stream(on_done=on_done)
        except Exception:
            self._log("tts stream failed:\n" + traceback.format_exc())
            if callable(on_done):
                try:
                    on_done()
                except Exception:
                    pass
            return None

    def stop_speech(self) -> None:
        try:
            self.voice.stop()
        except Exception:
            pass

    def set_voice_enabled(self, enabled: bool) -> None:
        self.cfg.set("voice.enabled", bool(enabled))
        self.cfg.save()
        self.voice.set_enabled(bool(enabled))

    def set_voice_backend(self, backend: str) -> None:
        raw = str(backend).lower()
        if raw in ("piper", "cosyvoice", "melotts"):
            value = raw
        else:
            value = "piper"
        self.cfg.set("voice.backend", value)
        self.cfg.save()
        try:
            self.voice.invalidate_cosyvoice_status()
        except Exception:
            pass
        try:
            self.voice.invalidate_melotts_status()
        except Exception:
            pass
        try:
            self.voice.stop()
        except Exception:
            pass
        try:
            self.voice.error = ""
        except Exception:
            pass

    def set_cosyvoice_device(self, device: str) -> None:
        """CosyVoice 的推理设备：cpu / gpu。"""
        value = "gpu" if str(device).lower() == "gpu" else "cpu"
        self.cfg.set("voice.cosyvoice_device", value)
        self.cfg.save()
        try:
            self.voice.invalidate_cosyvoice_status()
        except Exception:
            pass
        try:
            self.voice.stop()
        except Exception:
            pass
        try:
            self.voice.error = ""
        except Exception:
            pass

    def set_cosyvoice_url(self, url: str) -> None:
        value = str(url or "").strip() or "http://127.0.0.1:50121"
        self.cfg.set("voice.cosyvoice_url", value)
        self.cfg.save()
        try:
            self.voice.invalidate_cosyvoice_status()
        except Exception:
            pass

    def set_piper_voice(self, voice: str) -> None:
        value = "huayan-medium"
        self.cfg.set("voice.piper_voice", value)
        self.cfg.save()
        try:
            self.voice.stop()
        except Exception:
            pass
        try:
            self.voice.error = ""
        except Exception:
            pass

    def set_melotts_voice(self, voice: str) -> None:
        """MeloTTS 音色：ZH_FEMALE（中文·女声）/ EN_FEMALE（英文·女声）。"""
        from .melotts import normalize_voice
        value = normalize_voice(voice)
        self.cfg.set("voice.melotts_voice", value)
        self.cfg.save()
        try:
            self.voice.invalidate_melotts_status()
        except Exception:
            pass
        try:
            self.voice.stop()
        except Exception:
            pass
        try:
            self.voice.error = ""
        except Exception:
            pass
        try:
            self.voice.notice = ""
        except Exception:
            pass

    def set_melotts_url(self, url: str) -> None:
        value = str(url or "").strip() or "http://127.0.0.1:50123"
        self.cfg.set("voice.melotts_url", value)
        self.cfg.save()
        try:
            self.voice.invalidate_melotts_status()
        except Exception:
            pass

    def set_voice_volume(self, volume: int) -> None:
        value = max(0, min(100, int(volume)))
        self.cfg.set("voice.volume", value)
        self.cfg.save()
        self.voice.set_volume(value)

    def set_voice_rate(self, rate: int) -> None:
        value = max(-10, min(10, int(rate)))
        self.cfg.set("voice.rate", value)
        self.cfg.save()
        self.voice.set_rate(value)

    def set_hide_from_capture(self, enabled: bool) -> bool:
        self.cfg.set("appearance.hide_from_capture", bool(enabled))
        self.cfg.save()
        try:
            ok = bool(self.win.set_capture_hidden(bool(enabled)))
            bubble = getattr(self, "_pet_bubble_overlay", None)
            if bubble is not None:
                try:
                    bubble.set_capture_hidden(bool(enabled))
                except Exception:
                    pass
            self._present(force=True)
            return ok
        except Exception:
            return False

    def _play_emotion_action(self, key: str) -> None:
        action = EMOTION_CHAT_ACTIONS.get(str(key))
        if not action:
            return
        try:
            actions = self.renderer.actions
            if not actions.has(action):
                return
            seconds = max(1.0, min(12.0, actions.duration(action)))
        except Exception:
            seconds = 2.4
        self.brain.set_state(f"preview::{action}", seconds + 0.25)
        try:
            self.renderer.restart_action()
        except Exception:
            pass

    def set_emotion(self, key: str) -> None:
        if self._emotion_job is not None:
            try:
                self.root.after_cancel(self._emotion_job)
            except Exception:
                pass
            self._emotion_job = None
        if self.brain.current_emotion() and self.brain.emotion_key == key:
            self.brain.clear_emotion()
            self.brain.set_state("idle", 0.25)
            try:
                self.renderer.restart_action()
            except Exception:
                pass
        else:
            self.brain.set_emotion(key)
            self._play_emotion_action(key)
            self._emotion_job = self.root.after(
                int(EMOTION_DURATION * 1000) + 80, self._expire_emotion)
        self._present(force=True)
        if self.settings is not None:
            try:
                self.settings.refresh_emotion_controls()
            except Exception:
                pass

    def _expire_emotion(self) -> None:
        self._emotion_job = None
        self.brain.clear_emotion()
        self.brain.set_state("idle", 0.25)
        try:
            self.renderer.restart_action()
        except Exception:
            pass
        self._present(force=True)
        if self.settings is not None:
            try:
                self.settings.refresh_emotion_controls()
            except Exception:
                pass

    def set_do_not_disturb(self, enabled: bool) -> None:
        self.cfg.set("behavior.do_not_disturb", bool(enabled))
        self.cfg.save()
        self.brain.set_do_not_disturb(bool(enabled))

    def set_auto_action(self, enabled: bool) -> None:
        self.cfg.set("behavior.auto_action", bool(enabled))
        self.cfg.save()
        self.renderer.set_auto_action(bool(enabled))

    def set_show_bubbles(self, enabled: bool) -> None:
        self.cfg.set("appearance.show_bubbles", bool(enabled))
        self.cfg.save()
        self.renderer.set_show_bubbles(bool(enabled))
        self._present(force=True)

    def set_bubble_scale(self, value: float) -> None:
        value = clamp(float(value), 0.3, 2.0)
        self.cfg.set("appearance.bubble_scale", round(value, 2))
        self.cfg.save()
        self.renderer.set_bubble_scale(value)
        self._present(force=True)

    def set_bubble_seconds(self, value: float) -> None:
        value = clamp(float(value), 10.0, 120.0)
        self.cfg.set("appearance.bubble_seconds", round(value, 1))
        self.cfg.save()
        self.brain.set_bubble_seconds(value)
        self._present(force=True)

    def set_speak_interval(self, index: int) -> None:
        index = int(clamp(int(index), 0, 4))
        self.cfg.set("behavior.speak_interval", index)
        self.cfg.save()
        self.brain.set_speak_interval(index)

    def set_action_interval(self, seconds: float) -> None:
        seconds = clamp(float(seconds), 20.0, 200.0)
        self.cfg.set("behavior.action_interval", round(seconds, 1))
        self.cfg.save()
        self.renderer.set_action_interval(seconds)

    def set_action_ranges(self, categories: list[str]) -> None:
        clean = [str(name) for name in categories if str(name).strip()]
        self.cfg.set("behavior.action_ranges", clean)
        self.cfg.save()
        self.renderer.set_action_ranges(clean)

    def set_local_compute_fast(self, cpu: int, memory_mb: int, gpu_mb: int) -> None:
        """Save already-validated slider values without probing hardware."""
        self.cfg.set("chat.local.threads", int(cpu))
        self.cfg.set("chat.local.memory_mb", int(memory_mb))
        self.cfg.set("chat.local.gpu_mb", int(gpu_mb))
        self.cfg.set("chat.local.memory_auto", False)
        self.cfg.set("chat.local.gpu_auto", False)
        self.cfg.save()
        if self.settings:
            self.settings.set_compute_values(int(cpu), int(memory_mb), int(gpu_mb))

    def set_local_compute(self, cpu: int, memory_mb: int, gpu_mb: int, reload: bool = True) -> None:
        # This runs on Tk's UI thread.  Never call llm.hardware_limits() here:
        # when its cache is cold it may launch `llama-server --list-devices`
        # and WMI for several seconds, which made "应用资源" look frozen.
        # The sliders were already bounded from the background-warmed cache;
        # use that cache, and only refresh it asynchronously when unavailable.
        limits = self.cached_hardware_limits()
        if limits and limits.get("cpu_max") and limits.get("ram_max"):
            cpu = hardware.clamp_step(int(cpu), 1, int(limits["cpu_max"]), 1)
            memory_mb = hardware.clamp_step(
                int(memory_mb), 1024, int(limits["ram_max"]), 512)
            gpu_max = int(limits.get("gpu_max") or 0)
            if int(gpu_mb) <= 0 or gpu_max < 1024:
                gpu_mb = 0
            else:
                gpu_mb = hardware.clamp_step(int(gpu_mb), 1024, gpu_max, 512)
        else:
            cpu = max(1, int(cpu))
            memory_mb = max(1024, int(memory_mb))
            gpu_mb = max(0, int(gpu_mb))
            try:
                self._warm_hardware_cache()
            except Exception:
                pass
        self.cfg.set("chat.local.threads", cpu)
        self.cfg.set("chat.local.memory_mb", memory_mb)
        self.cfg.set("chat.local.gpu_mb", gpu_mb)
        self.cfg.set("chat.local.memory_auto", False)
        self.cfg.set("chat.local.gpu_auto", False)
        self.cfg.save()
        if self.settings:
            self.settings.set_compute_values(cpu, memory_mb, gpu_mb)
        path = (self.cfg.get("chat.local.gguf_path", "") or "").strip()
        vision_path = (self.cfg.get("chat.local.vision_gguf_path", "") or "").strip()
        if reload and (path or vision_path) and self.llm.local_ready:
            if self.settings:
                self.settings.on_local_progress("正在应用新分配并重载模型…")
            self.load_local_model(path)
        elif self.settings:
            preview_path = path or vision_path
            preview = self.llm.preview_allocation(preview_path) if preview_path else None
            self.settings.alloc_label.configure(text="计算模式：" + self.llm.allocation_text(preview))
        self.refresh_backend_status()

    def set_autostart(self, enabled: bool) -> bool:
        ok = win32_api.set_autostart(bool(enabled))
        if ok:
            self.cfg.set("behavior.autostart", bool(enabled))
            self.cfg.save()
        return ok

    # ----------------------------------------------------------------- models
    def load_local_model(self, path: str) -> None:
        if getattr(self.llm, "loading", False):
            message = "模型正在加载中，请稍候…"
            try:
                if self.settings:
                    self.settings.on_local_progress(message)
            except Exception:
                pass
            self.brain.say(message, 3)
            return
        self.cfg.set("chat.local.gguf_path", path)
        self.cfg.save()
        self.brain.say("正在加载聪明的大脑...", 3600)

        def progress(text: str) -> None:
            self.post(lambda: self.settings.on_local_progress(text) if self.settings else None)

        def ready(text: str) -> None:
            def apply() -> None:
                # Commit the success bubble first; settings-panel refreshes must
                # never prevent the loading bubble from being replaced.
                self.brain.say("大肥鱼的全新大脑加载完成，有什么问题都可以问我", 10)
                self._present(force=True)
                try:
                    if self.settings:
                        self.settings.on_local_ready(text)
                except Exception:
                    self._log("local ready settings error:\n" + traceback.format_exc())
                try:
                    self.refresh_backend_status()
                except Exception:
                    self._log("local ready status error:\n" + traceback.format_exc())
                self.sound.play("happy")

            self.post(apply)

        def failed(err: str) -> None:
            def apply() -> None:
                if self.settings:
                    self.settings.on_local_error(err)
                self.refresh_backend_status()
                self.brain.say("模型没加载成功，看看设置里的说明吧。", 5)

            self.post(apply)
            self._log("load local failed: " + err)

        self.llm.ensure_local(path, progress, ready, failed)

    def unload_local_model(self) -> None:
        self.llm.unload_local()
        self.refresh_backend_status()
        self.brain.say("本地模型先休息啦。", 4)

    def prepare_runtime(self) -> None:
        def worker():
            try:
                progress = lambda s: self.post(
                    lambda: self.settings.on_local_progress(s) if self.settings else None
                )
                # GPU mode only needs the Vulkan build. The packaged release
                # intentionally does not ship a separate CPU build, so asking
                # for CPU first made this button fail on a normal GPU install.
                gpu_mb = int(self.cfg.get("chat.local.gpu_mb", 0) or 0)
                backend = "vulkan" if gpu_mb > 0 else "cpu"
                try:
                    self.llm.ensure_runtime(progress, backend=backend)
                except Exception:
                    # If the preferred build is unavailable, use an already
                    # installed build rather than failing because a second
                    # backend is not bundled.
                    fallback = "cpu" if backend == "vulkan" else "vulkan"
                    if not self.llm.find_server(fallback):
                        raise
                    self.llm.ensure_runtime(progress, backend=fallback)
                self.post(lambda: self.settings.on_local_ready("推理运行时已就绪") if self.settings else None)
                self.post(lambda: (self.brain.say("推理运行时准备好啦～", 4),
                                   self._present(force=True)))
            except Exception as e:  # noqa: BLE001
                err = str(e)
                self.post(lambda: self.settings.on_local_error(err) if self.settings else None)
                self._log("runtime failed: " + err)

        threading.Thread(target=worker, daemon=True).start()

    def test_online(self, ok, bad) -> None:
        base = self.cfg.get("chat.online.base_url", "")
        key = self.cfg.get("chat.online.api_key", "")
        model = self.cfg.get("chat.online.model", "")
        self.llm.test_online(base, key, model,
                             lambda text: self.post(lambda: ok(text)),
                             lambda err: self.post(lambda: bad(err)))

    def download_recommended_model(self) -> None:
        def progress(text: str) -> None:
            self.post(lambda: self.settings.on_local_progress(text) if self.settings else None)

        def ready(path: str) -> None:
            def apply() -> None:
                self.cfg.set("chat.local.gguf_path", path)
                self.cfg.set("chat.local.gguf_dir", str(Path(path).parent))
                self.cfg.save()
                if self.settings:
                    self.settings.path_var.set(path)
                    self.settings.on_local_progress("模型下载完成，正在加载…")
                self.load_local_model(path)

            self.post(apply)

        def failed(err: str) -> None:
            self.post(lambda: self.settings.on_local_error(err) if self.settings else None)

        self.llm.download_recommended(progress, ready, failed)

    # ----------------------------------------------------------------- helpers
    def _save_state(self) -> None:
        try:
            snapshot = self.stats.snapshot()
            self.cfg.set("last_stats", snapshot)
            self.cfg.set("window.pos", [int(self.brain.pos.x), int(self.brain.pos.y)])
            self.cfg.save()
            self.stats.save(force=True)
            self.history.save()
        except Exception:
            self._log("save failed:\n" + traceback.format_exc())

    def request_exit(self) -> None:
        """Play the exit clip, then actually close the pet."""
        if self._quitting or self._exit_pending:
            return
        self._exit_pending = True
        self._cancel_preview_sequence()
        self.brain.clear_speech()
        duration = 10.0
        try:
            if self.renderer.actions.has("退出-女仆屈膝礼仪"):
                duration = self.renderer.actions.duration("退出-女仆屈膝礼仪") or 10.0
            else:
                duration = 0.1
        except Exception:
            duration = 0.1
        try:
            # Keep the completed final pose until the window closes.
            self.brain.set_state("exit", duration + 0.3)
        except Exception:
            pass
        self._exit_job = self.root.after(max(100, round((duration + 0.3) * 1000)), self.quit)

    def _service_pid(self, pid_file: Path, port: int) -> int:
        try:
            if pid_file.is_file():
                pid = int(pid_file.read_text(encoding="ascii").strip())
                if pid > 0 and pid != os.getpid():
                    return pid
        except Exception:
            pass
        # Older services may not have left a pid file; fall back to the
        # listening port and terminate the owner.
        try:
            proc = subprocess.run(
                ["netstat", "-ano", "-p", "tcp"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, encoding="mbcs", errors="replace",
                creationflags=0x08000000, timeout=5, check=False)
            needle = f":{port}"
            for line in (proc.stdout or "").splitlines():
                parts = line.split()
                if len(parts) < 5:
                    continue
                if not parts[1].endswith(needle):
                    continue
                if not parts[3].upper().startswith("LISTEN"):
                    continue
                pid = int(parts[4])
                if pid > 0 and pid != os.getpid():
                    return pid
        except Exception:
            pass
        return 0

    def _stop_local_service(self, pid_file: Path, port: int, label: str) -> None:
        """Close a local voice service only when it is actually running."""
        try:
            pid = self._service_pid(pid_file, port)
            try:
                pid_file.unlink(missing_ok=True)
            except Exception:
                pass
            if pid <= 0:
                return
            subprocess.run(
                ["taskkill", "/F", "/PID", str(pid)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=0x08000000, timeout=8, check=False)
            self._log(f"{label}: stopped pid={pid} on exit")
        except Exception as exc:
            self._log(f"{label}: stop failed {type(exc).__name__}: {exc}")

    def _stop_cosyvoice_service(self) -> None:
        self._stop_local_service(
            cosyvoice_home() / "cache" / "cosyvoice_server.pid",
            50121, "CosyVoice2")

    def _stop_melotts_service(self) -> None:
        self._stop_local_service(
            melotts_home() / "cache" / "melotts_server.pid",
            50123, "MeloTTS")

    def _stop_funasr_service(self) -> None:
        home = Path(os.environ.get("FUNASR_HOME", "") or "")
        if not home:
            pet = project_root().parent.parent / "PetProgram" / "FunASRsound"
            home = pet if pet.is_dir() else (project_root().parent / "FunASRsound")
        self._stop_local_service(
            home / "logs" / "funasr_server.pid", 50122, "FunASR")

    def quit(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        self._save_state()
        try:
            if self._pet_bubble_overlay is not None:
                self._pet_bubble_overlay.close()
        except Exception:
            pass
        try:
            if self._webview_settings is not None:
                self._webview_settings.close_link_overlays()
        except Exception:
            pass
        try:
            self.link_mode.stop()
        except Exception:
            pass
        try:
            self.webui.shutdown()
        except Exception:
            pass
        try:
            self.llm.shutdown()
        except Exception:
            pass
        # 先收掉本程序拉起并跟踪的本地服务，再执行下面的兜底清理
        # （保留原有退出行为：CosyVoice2 / FunASR / ComfyUI 都会被停掉）。
        try:
            self.local_services.shutdown()
        except Exception as exc:
            self._log(f"local services shutdown failed: {type(exc).__name__}: {exc}")
        try:
            self.voice.close()
        except Exception:
            pass
        self._stop_cosyvoice_service()
        self._stop_melotts_service()
        # FunASR is started manually, but exiting the pet stops it as part of
        # the application shutdown; opening the microphone is still manual.
        self._stop_funasr_service()
        try:
            if comfyui.stop_server():
                self._log("ComfyUI: stopped on exit")
        except Exception as exc:
            self._log(f"ComfyUI: stop failed {type(exc).__name__}: {exc}")
        try:
            if self.wechat_panel is not None:
                self.wechat_panel.close()
        except Exception:
            pass
        try:
            self.tray.close()
        except Exception:
            pass
        try:
            self.win.close()
        except Exception:
            pass
        try:
            self.root.quit()
        except Exception:
            pass
