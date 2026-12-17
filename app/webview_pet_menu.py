"""WebView2-rendered right-click menu for the desktop pet."""
from __future__ import annotations

import time
from typing import Callable


WINDOW_ID = "pet-menu"
MENU_WIDTH = 404
MENU_HEIGHT = 474


class WebPetMenu:
    """Builds the menu tree from the live app and drives the transparent page."""

    def __init__(self, app) -> None:
        self.app = app
        self._open = False
        self._dispatch: dict[str, Callable[[], None]] = {}
        self._data: dict = {}
        self._last_open = 0.0

    def close(self) -> None:
        self._open = False
        self._dispatch.clear()
        try:
            self.app.webui.close(WINDOW_ID)
        except Exception:
            pass

    def show(self, x: int, y: int) -> bool:
        if self._open:
            self.close()
        try:
            from .win32_api import work_area
            wa = work_area()
            left, top, width, height = int(wa[0]), int(wa[1]), int(wa[2]), int(wa[3])
        except Exception:
            left, top, width, height = 0, 0, 1920, 1080
        x = max(left, min(int(x), left + width - MENU_WIDTH))
        y = max(top, min(int(y), top + height - MENU_HEIGHT))
        self._data = self._build_menu()
        self._open = bool(self.app.webui.open(
            WINDOW_ID, "pet-menu.html", x=x, y=y,
            width=MENU_WIDTH, height=MENU_HEIGHT,
            title="大肥鱼", frameless=True, topmost=True,
            show_in_taskbar=False, close_on_blur=True,
            transparent=False, dynamic_region=True, shadow=True,
            on_event=self._on_event))
        self._last_open = time.time()
        return self._open

    def _on_event(self, event: dict) -> None:
        kind = event.get("event")
        if kind == "closed":
            self._open = False
            self._dispatch.clear()
            return
        if kind != "message":
            if kind == "error":
                try:
                    self.app._log("pet menu host error: " + str(event.get("message", "")))
                except Exception:
                    pass
            return
        payload = event.get("payload")
        if not isinstance(payload, dict):
            return
        typ = payload.get("type")
        if typ == "menu-ready":
            self.app.webui.post(WINDOW_ID, self._data)
        elif typ == "menu-error":
            try:
                self.app._log("pet menu page error: " + str(payload.get("message", "")))
            except Exception:
                pass
        elif typ == "menu-action":
            ident = str(payload.get("id") or "")
            command = self._dispatch.get(ident)
            if command is not None:
                try:
                    command()
                except Exception:
                    try:
                        self.app._log("pet menu command failed: " + ident)
                    except Exception:
                        pass
            self.close()

    # ------------------------------------------------------------- menu data
    def _command(self, items: list[dict], label: str, ident: str,
                 command: Callable[[], None]) -> None:
        items.append({"type": "command", "label": label, "id": ident})
        self._dispatch[ident] = command

    def _submenu_categories(self, categories, kinds: str) -> list[dict]:
        result: list[dict] = []
        serial = 0
        for label, children_source in categories:
            children: list[dict] = []
            for child in children_source:
                serial += 1
                ident = f"{kinds}:{serial}"
                if kinds == "action":
                    name = str(child)
                    children.append({"type": "command", "label": name, "id": ident})
                    self._dispatch[ident] = (
                        lambda name=name: self.app.play_action_preview(name))
                else:
                    item_label, path, child_kind = child
                    children.append({"type": "command", "label": str(item_label),
                                     "id": ident})
                    if child_kind == "action":
                        self._dispatch[ident] = (
                            lambda stem=path.stem: self.app.play_action_preview(stem))
                    else:
                        self._dispatch[ident] = (
                            lambda file=path: self.app.show_meme(file))
            if not children:
                children = [{"type": "info",
                             "label": "暂无表情" if kinds == "meme" else "暂无动作"}]
            result.append({"type": "submenu", "label": str(label),
                           "children": children})
        if not result:
            result = [{"type": "info",
                       "label": "暂无可播放动作" if kinds == "action" else "暂无表情"}]
        return result

    def _build_menu(self) -> dict:
        app = self.app
        dispatch: dict[str, Callable[[], None]] = {}
        self._dispatch = dispatch
        try:
            hunger = max(0, min(100, round(float(app.stats["hunger"]))))
            mood = max(0, min(100, round(float(app.stats["mood"]))))
        except Exception:
            hunger = mood = 0
        pet: list[dict] = [
            {"type": "stats", "label": "饥饿", "value": hunger, "max": 100},
            {"type": "stats", "label": "心情", "value": mood, "max": 100},
            {"type": "separator"},
        ]
        self._command(pet, "喂食", "pet:feed", app.menu_feed)
        self._command(pet, "喝水", "pet:drink", app.menu_drink)
        self._command(pet, "摸摸", "pet:pet", app.menu_pet)
        pet.append({"type": "separator"})
        if bool(app.brain.visible):
            self._command(pet, "隐藏宠物", "pet:hide", app.hide_pet)
        else:
            self._command(pet, "显示宠物", "pet:show", app.show_pet)

        def toggle(label: str, ident: str, checked: bool, command) -> None:
            pet.append({"type": "toggle", "label": label,
                        "checked": bool(checked), "id": ident})
            self._dispatch[ident] = command

        network_on = bool(app.cfg.get("chat.network_enabled", True))
        autostart_on = bool(app.cfg.get("behavior.autostart", False))
        sound_on = bool(app.cfg.get("behavior.sound", True))
        toggle("允许联网", "toggle:network", network_on,
               lambda: app.set_network_enabled(not network_on))
        toggle("开机自启", "toggle:autostart", autostart_on,
               lambda: app.set_autostart(not autostart_on))
        toggle("静音", "toggle:mute", not sound_on,
               lambda: app.set_sound(not sound_on))
        game: list[dict] = []
        for label, kind in (("猜拳", "rps"), ("掷骰子", "dice"),
                            ("井字棋", "ttt"), ("扫雷", "mines"),
                            ("数独", "sudoku"), ("猜数字", "number")):
            self._command(game, label, "game:" + kind,
                          lambda kind=kind: app.play_mini_game(kind))
        try:
            memes = app.meme_menu_categories()
        except Exception:
            memes = []
        try:
            actions = app.action_menu_categories()
        except Exception:
            actions = []
        try:
            memo_cats = [(folder, items) for folder, items in memes]
        except Exception:
            memo_cats = []
        action_cats = [(app.action_category_display_name(name), items)
                       for name, items in actions]
        submenus = {
            "pet": pet,
            "game": game,
            "meme": self._submenu_categories(memo_cats, "meme"),
            "action": self._submenu_categories(action_cats, "action"),
        }
        toggles = {
            "topmost": bool(app.cfg.get("appearance.always_on_top", True)),
            "chat_stickers": bool(app.cfg.get("appearance.chat_stickers", True)),
            "capture": bool(app.cfg.get("appearance.hide_from_capture", False)),
            "dnd": bool(app.cfg.get("behavior.do_not_disturb", False)),
        }
        def toggle_topmost() -> None:
            app.set_topmost(not bool(app.cfg.get("appearance.always_on_top", True)))
        def toggle_capture() -> None:
            app.set_hide_from_capture(
                not bool(app.cfg.get("appearance.hide_from_capture", False)))
        def toggle_chat_stickers() -> None:
            app.set_chat_stickers(
                not bool(app.cfg.get("appearance.chat_stickers", True)))
        def toggle_dnd() -> None:
            app.set_do_not_disturb(
                not bool(app.cfg.get("behavior.do_not_disturb", False)))
        dispatch["chat"] = app.open_chat
        dispatch["wechat"] = app.open_wechat
        dispatch["bubble"] = app.test_speech_bubble
        dispatch["settings"] = app.open_settings
        dispatch["exit"] = app.request_exit
        dispatch["toggle:topmost"] = toggle_topmost
        dispatch["toggle:chat_stickers"] = toggle_chat_stickers
        dispatch["toggle:capture"] = toggle_capture
        dispatch["toggle:dnd"] = toggle_dnd
        main = [
            {"id": "chat"},
            {"id": "wechat"},
            {"submenu": "pet"},
            {"submenu": "game"},
            {"id": "bubble"},
            {"submenu": "meme"},
            {"submenu": "action"},
            {"id": "toggle:topmost", "checked": toggles["topmost"]},
            {"id": "toggle:chat_stickers", "checked": toggles["chat_stickers"]},
            {"id": "toggle:capture", "checked": toggles["capture"]},
            {"id": "toggle:dnd", "checked": toggles["dnd"]},
            {"id": "settings"},
            {"id": "exit"},
        ]
        return {"type": "menu-data", "main": main, "submenus": submenus}
