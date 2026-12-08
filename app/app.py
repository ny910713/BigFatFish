"""Application orchestrator: layered window + Tkinter UI + pet behaviour."""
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

from . import computer_control, hardware, theme, win32_api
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
)
from .llm import LLMService
from .memory import MemoryStore
from .mini_games import (
    DiceGame,
    MinesweeperGame,
    NumberGuessGame,
    RockPaperScissorsGame,
    SudokuGame,
    TicTacToeGame,
)
from .persona import default_persona_text
from .memes import DEFAULT_SECONDS as MEME_SECONDS
from .memes import MemePlayer
from .memes import scan as scan_memes
from .paths import (APP_TITLE, action_dir,
                    icon_path, log_dir, meme_dir, project_root, cosyvoice_home)
from .proactive import ProactiveChat
from .renderer import STATE_FRAMES, TOP_H, Renderer
from .pet_menu import PetContextMenu
from .sound import Sound
from .tts import VoiceService
from .study import StudyMode
from .ui_chat import ChatWindow
from .floating_tray import FloatingTray
from .ui_settings import SettingsWindow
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


def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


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
        self.user_scale = clamp(float(self.cfg.get("appearance.scale", 0.70)), 0.35, 1.05)
        eff = clamp(self.user_scale * self.dpi, 0.30, 1.8)
        self.renderer = Renderer(eff)
        self.renderer.set_bubble_scale(float(self.cfg.get("appearance.bubble_scale", 1.0)))
        self.renderer.set_action_interval(float(self.cfg.get("behavior.action_interval", 60.0)))
        self.renderer.set_action_ranges(list(self.cfg.get("behavior.action_ranges", []) or []))
        if not icon_path().exists():
            try:
                self.renderer.save_icon(icon_path())
            except Exception:
                pass
        self.llm = LLMService(self.cfg)
        self.chat: ChatWindow | None = None
        self.settings: SettingsWindow | None = None
        self._settings_opening = False
        self.game_window = None
        self.sound.enabled = bool(self.cfg.get("behavior.sound", True))

        self._ui_queue: queue.Queue = queue.Queue()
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

        sx, sy, sw, sh = virtual_screen()
        self.brain = PetBrain(self.cfg, self.stats, self.renderer, (sx, sy, sw, sh))
        self.proactive = ProactiveChat(self)
        self._action_categories_cache = None
        try:
            threading.Thread(target=self._warm_hardware, daemon=True).start()
        except Exception:
            pass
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

        tray_icon = project_root() / "icon[256x256].ico"
        if not tray_icon.exists():
            tray_icon = icon_path()
        self.win = LayeredWindow(w, h, int(self.brain.pos.x), int(self.brain.pos.y),
                                 icon=tray_icon, tooltip="大肥鱼 · 蓝发鱼娘")
        self.win.on_hit = self._on_hit
        self.win.on_mouse = self._on_mouse
        self.win.on_menu = self._on_menu
        self.tray = FloatingTray(
            self.root, tray_icon, on_show=self.show_pet,
            position=self.cfg.get("appearance.tray_pos"),
            on_move=self._save_tray_position)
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

    # ------------------------------------------------------------- plumbing
    @staticmethod
    def _hardware_cache_path() -> Path:
        return Path(r"E:\Program\DSH\Cache\hardware.json")

    def _load_hardware_cache(self) -> None:
        try:
            path = self._hardware_cache_path()
            if not path.is_file():
                return
            data = json.loads(path.read_text(encoding="utf-8"))
            limits = data.get("limits")
            if isinstance(limits, dict) and limits:
                self._hardware_limits = limits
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
                "summary": getattr(self, "_hardware_summary", ""),
            }, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _warm_hardware_cache(self) -> None:
        """Probe hardware in the background so first Settings open is fast."""
        if self._hardware_limits:
            return

        def work() -> None:
            try:
                limits = self.llm.hardware_limits()
                self._hardware_limits = limits
                try:
                    self._hardware_summary = hardware.describe_system(
                        int(limits.get("gpu_total", 0) or 0))
                except Exception:
                    pass
                self._save_hardware_cache()
            except Exception as exc:
                self._log(f"hardware cache warm failed: {type(exc).__name__}: {exc}")

        threading.Thread(target=work, daemon=True).start()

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
    def _present(self, force: bool = False) -> None:
        if not self.brain.visible or self._quitting:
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
        key = (state, idx, speech, round(self.renderer.scale, 3), int(t * 12), meme_key)
        if not force and key == self._last_key:
            return
        bmp = self.renderer.compose(state, t, speech, self.brain.facing,
                                    meme=meme_frame, meme_key=meme_key)
        self._bitmap = bmp
        self._last_key = key
        self.win.move(int(round(self.brain.pos.x)), int(round(self.brain.pos.y)))
        self.win.present(bmp)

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
        if now - self._last_save > 20:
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
        menu = getattr(self, "_pet_menu", None)
        if menu is not None:
            try:
                menu.close()
            except Exception:
                pass

    def _show_pet_menu(self, x: int, y: int) -> None:
        # Non-modal cascading menu. It has no grab and no nested event loop,
        # so the pet animation keeps running while it is open.
        try:
            self._close_pet_menu()
            menu = getattr(self, "_pet_menu", None)
            if menu is None:
                menu = PetContextMenu(self)
                self._pet_menu = menu
            center_x = self.brain.pos.x + self.renderer.size[0] / 2.0
        except Exception:
            center_x = x
        try:
            menu.show(x, y, center_x)
            try:
                self._present(force=True)
            except Exception:
                pass
        except Exception:
            self._log("popup menu error:\n" + traceback.format_exc())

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

    def _warm_hardware(self) -> None:
        """Warm the WMI/GPU probe off the UI thread before settings is opened."""
        try:
            limits = getattr(self, "_hardware_limits", None)
            if not limits:
                limits = self.llm.hardware_limits()
                self._hardware_limits = limits
            if not getattr(self, "_hardware_summary", ""):
                self._hardware_summary = hardware.describe_system(
                    int(limits.get("gpu_total", 0) or 0))
        except Exception:
            pass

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
            seconds = self.renderer.actions.duration("原地眨眼") or 1.8
        except Exception:
            seconds = 1.8
        self.brain.set_state("preview::原地眨眼", seconds + 0.35)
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
        """Show a test bubble using the configured size and dwell time."""
        self.brain.clear_speech()
        self.brain.say("吐字测试：大肥鱼今天也要清清楚楚地说话呀～")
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
        x, y = get_cursor_pos()
        try:
            menu = tk.Menu(self.root, tearoff=0, bg=theme.PANEL, fg=theme.TEXT,
                           activebackground=theme.ACCENT_DEEP, activeforeground="#061629",
                           disabledforeground=theme.MUTED, bd=0, relief="flat",
                           font=theme.font(9))
            for entry in self._menu_items(tray=True):
                cmd_id, label, checked = entry[0], entry[1], entry[2]
                if cmd_id == 0 or label == "-":
                    menu.add_separator()
                    continue
                if checked is None:
                    menu.add_command(label=label,
                                     command=lambda c=cmd_id: self._handle_menu(c))
                else:
                    var = tk.BooleanVar(value=bool(checked))
                    menu.add_checkbutton(label=label, variable=var,
                                         onvalue=True, offvalue=False,
                                         command=lambda c=cmd_id: self._handle_menu(c))
            menu.tk_popup(x, y)
            try:
                menu.grab_release()
            except Exception:
                pass
        except Exception:
            self._log("tray menu error:\n" + traceback.format_exc())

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

    # ------------------------------------------------------------------ menus
    def _menu_items(self, tray: bool) -> list:
        if not tray:
            return [
                (ID_CHAT, "和大肥鱼聊天…", None),
                (ID_SPEECH_TEST, "吐字测试", None),
                (ID_SETTINGS, "设置…", None),
                (ID_QUIT, "退出大肥鱼", None),
            ]

        items = []
        if self.brain.visible:
            items.append((ID_HIDE, "隐藏大肥鱼", None))
        else:
            items.append((ID_SHOW, "显示大肥鱼", None))
        items.append((ID_CHAT, "和大肥鱼聊天…", None))
        items.append((0, "-", None))
        items.append((ID_FEED, "喂一碗白米饭", None))
        items.append((ID_PET, "摸摸头", None))
        items.append((ID_PLAY, "陪它玩 · 小游戏", None, [
            (ID_GAME_RPS, "猜拳", None),
            (ID_GAME_DICE, "掷骰子", None),
            (ID_GAME_TTT, "井字棋", None),
            (ID_GAME_MINES, "扫雷", None),
            (ID_GAME_SUDOKU, "数独", None),
            (ID_GAME_NUMBER, "猜数字", None),
        ]))
        items.append((0, "-", None))
        items.append((ID_SETTINGS, "设置…", None))
        items.append((ID_NETWORK, "允许联网", bool(self.cfg.get("chat.network_enabled", True))))
        items.append((ID_AUTOSTART, "开机自启", bool(self.cfg.get("behavior.autostart", False))))
        items.append((ID_MUTE, "静音", not bool(self.cfg.get("behavior.sound", True))))
        items.append((0, "-", None))
        items.append((ID_QUIT, "退出大肥鱼", None))
        return items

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
            self.chat = ChatWindow(self)
        if log_session and (not was_visible or self.chat.session_log is None):
            self.chat.begin_session()
        self.chat.open()
        self.brain.clear_speech()

    def open_settings(self) -> None:
        self.post(self._open_settings_now)

    def _open_settings_now(self) -> None:
        if self._settings_opening:
            return
        if self.settings is None:
            self._settings_opening = True
            try:
                self.settings = SettingsWindow(self)
            finally:
                self._settings_opening = False
        self.settings.open()
        # Settings creation can keep Tk busy for a moment; repaint the
        # layered pet window immediately afterwards to avoid black areas.
        try:
            self._present(force=True)
        except Exception:
            pass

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
        """Move the pet back to the position it had when the app opened."""
        x, y = self._initial_pos
        self.brain.pos.x, self.brain.pos.y = float(x), float(y)
        self.brain.pos.vx = self.brain.pos.vy = 0.0
        self.brain.clamp()
        self.win.move(int(self.brain.pos.x), int(self.brain.pos.y))
        self.cfg.set("window.pos", [int(self.brain.pos.x), int(self.brain.pos.y)])
        self.cfg.save()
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
                if self.game_window.win.winfo_exists():
                    if kind in titles and getattr(self.game_window, "TITLE", "") != titles[kind]:
                        self.game_window.close()
                        self.game_window = None
                    else:
                        self.game_window.win.deiconify()
                        self.game_window.win.lift()
                        self.game_window.win.focus_force()
                        return
            except Exception:
                self.game_window = None
        if kind not in ("rps", "dice", "ttt", "mines", "sudoku", "number"):
            kind = random.choice(("rps", "dice", "ttt", "mines", "sudoku", "number"))
        try:
            if kind == "rps":
                self.game_window = RockPaperScissorsGame(self)
                line = "来猜拳！石头剪刀布～"
            elif kind == "dice":
                self.game_window = DiceGame(self)
                line = "来掷骰子！比谁点数大～"
            elif kind == "ttt":
                self.game_window = TicTacToeGame(self)
                line = "来井字棋！三子连线～"
            elif kind == "mines":
                self.game_window = MinesweeperGame(self)
                line = "来扫雷！7×7 里藏着 7 颗雷～"
            elif kind == "sudoku":
                self.game_window = SudokuGame(self)
                line = "来数独！9×9 慢慢填～"
            else:
                self.game_window = NumberGuessGame(self)
                line = "来猜数字！1 到 100，我藏好啦～"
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

    def request_chat(self, text: str, chat: ChatWindow) -> None:
        self.proactive.note_activity()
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
        memory_text = self.memory.recall_text(text)
        if memory_text:
            context["memory_text"] = memory_text
        persona = self.cfg.active_persona_data()
        if persona:
            context["persona_name"] = str(persona.get("name", ""))
            context["persona_detail"] = str(persona.get("detail", ""))
        else:
            context["persona_name"] = "默认人设"
            context["persona_detail"] = default_persona_text()

        def on_delta(chunk: str) -> None:
            self.post(lambda t=chunk: chat.stream_update(t) if self.chat else None)

        def on_done(reply: str) -> None:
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

        def on_error(err: str) -> None:
            def apply() -> None:
                if self.chat:
                    self.chat.stream_done("", error=err)
                self.refresh_backend_status()

            self.post(apply)

        self.llm.chat(history, text, context, on_delta, on_done, on_error)

    def request_vision_analysis(self, instruction: str, image_path: str,
                                chat: ChatWindow) -> None:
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
                                 chat: ChatWindow) -> None:
        """Ask the current LLM engine to summarize an attached document."""
        instruction = (instruction or "").strip()[:MAX_INPUT_CHARS] or "请总结这份文档的核心内容、关键结论和重要信息。"
        text = str(document.get("text") or "").strip()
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

        def on_delta(_chunk: str) -> None:
            return None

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

    def start_study_capture(self, chat: ChatWindow) -> None:
        self.study.select_region(
            self.root, lambda bbox: self._capture_region_for_vision(bbox, chat))

    def _capture_region_for_vision(self, bbox: tuple[int, int, int, int],
                                   chat: ChatWindow) -> None:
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

    def start_media_analysis(self, chat: ChatWindow) -> None:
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

    def start_document_study(self, chat: ChatWindow) -> None:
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

    def _attach_document_path(self, path: str, chat: ChatWindow,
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

    def start_file_study(self, chat: ChatWindow) -> None:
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

    def _learn_file_worker(self, path: str, chat: ChatWindow) -> None:
        try:
            text = self.study.learn_file(path)
        except Exception:
            self._log("file study failed:\n" + traceback.format_exc())
            text = "【文件学习失败】这个文件我没能读出来，换一个文件或先解压/转换格式再试试吧。"
        self.post(lambda: self._finish_file_learning(text, chat))

    def _finish_file_learning(self, text: str, chat: ChatWindow) -> None:
        try:
            if chat.win.winfo_exists():
                chat.post_learning(text)
        except Exception:
            pass
        self.brain.set_state("talk", 2.2)
        self.brain.say("文件看完啦，我把学到的内容发到聊天里了～", 5)

    def _learn_region(self, bbox: tuple[int, int, int, int], chat: ChatWindow) -> None:
        self.brain.say("让我读一下选区里的文字和画面…", 3)
        threading.Thread(target=self._learn_region_worker, args=(bbox, chat),
                         daemon=True).start()

    def _learn_region_worker(self, bbox: tuple[int, int, int, int], chat: ChatWindow) -> None:
        try:
            text = self.study.learn_region(bbox)
        except Exception:
            self._log("study failed:\n" + traceback.format_exc())
            text = "【学习失败】这次没能读取选中的画面，再点一次「学习」试试吧。"
        self.post(lambda: self._finish_region_learning(text, chat))

    def _finish_region_learning(self, text: str, chat: ChatWindow) -> None:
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
        value = clamp(float(value), 0.35, 1.05)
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
        value = clamp(float(self._scale_pending), 0.35, 1.05)
        self.user_scale = value
        self.cfg.set("appearance.scale", round(value, 2))
        self.cfg.save()
        eff = clamp(value * self.dpi, 0.30, 1.8)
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
        if raw in ("piper", "cosyvoice"):
            value = raw
        else:
            value = "sapi"
        self.cfg.set("voice.backend", value)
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

    def set_bubble_scale(self, value: float) -> None:
        value = clamp(float(value), 0.3, 2.0)
        self.cfg.set("appearance.bubble_scale", round(value, 2))
        self.cfg.save()
        self.renderer.set_bubble_scale(value)
        self._present(force=True)

    def set_bubble_seconds(self, value: float) -> None:
        value = clamp(float(value), 10.0, 200.0)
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
        limits = self.llm.hardware_limits()
        cpu = hardware.clamp_step(int(cpu), 1, limits["cpu_max"], 1)
        memory_mb = hardware.clamp_step(int(memory_mb), 1024, limits["ram_max"], 512)
        if int(gpu_mb) <= 0 or limits["gpu_max"] < 1024:
            gpu_mb = 0
        else:
            gpu_mb = hardware.clamp_step(int(gpu_mb), 1024, limits["gpu_max"], 512)
        self.cfg.set("chat.local.threads", cpu)
        self.cfg.set("chat.local.memory_mb", memory_mb)
        self.cfg.set("chat.local.gpu_mb", gpu_mb)
        self.cfg.set("chat.local.memory_auto", False)
        self.cfg.set("chat.local.gpu_auto", False)
        self.cfg.save()
        if self.settings:
            self.settings.set_compute_values(cpu, memory_mb, gpu_mb)
        path = (self.cfg.get("chat.local.gguf_path", "") or "").strip()
        if reload and path and self.llm.local_ready:
            if self.settings:
                self.settings.on_local_progress("正在应用新分配并重载模型…")
            self.load_local_model(path)
        elif self.settings:
            preview = self.llm.preview_allocation(path) if path else None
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

    def _stop_funasr_service(self) -> None:
        home = Path(os.environ.get("FUNASR_HOME", "")
                    or (project_root().parent / "FunASRsound"))
        self._stop_local_service(
            home / "logs" / "funasr_server.pid", 50122, "FunASR")

    def quit(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        self._save_state()
        try:
            self.llm.shutdown()
        except Exception:
            pass
        try:
            self.voice.close()
        except Exception:
            pass
        self._stop_cosyvoice_service()
        # FunASR is started manually, but exiting the pet stops it as part of
        # the application shutdown; opening the microphone is still manual.
        self._stop_funasr_service()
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
