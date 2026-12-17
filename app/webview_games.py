"""WebView2 windows for mini-games, reusing the existing headless game logic."""
from __future__ import annotations

from .mini_games import (DiceGame, MinesweeperGame, NumberGuessGame,
                         RockPaperScissorsGame, SudokuGame, TicTacToeGame)

WINDOW_ID = "game"


class WebMiniGame:
    TITLE = "小游戏"
    GAME_ID = ""
    PAGE = ""
    W, H = 520, 540
    NATIVE_CLASS = None
    REFRESH_STATE = False
    REFRESH_MS = 800

    def __init__(self, app) -> None:
        self.app = app
        self._closed = False
        self._tick_job = None
        previous = bool(getattr(app, "_web_headless_game", False))
        app._web_headless_game = True
        try:
            self.native = self.NATIVE_CLASS(app)
        finally:
            app._web_headless_game = previous
        self.win = self.native.win
        self._opened = False
        try:
            from .win32_api import work_area
            wa = work_area()
            x = int(wa[0] + max(20, (wa[2] - self.W) // 2))
            y = int(wa[1] + max(20, (wa[3] - self.H) // 2 - 30))
        except Exception:
            x, y = 200, 160
        try:
            self._opened = bool(self.app.webui.open(
                WINDOW_ID, self.PAGE, x=x, y=y, width=self.W, height=self.H,
                min_width=max(340, int(self.W * 0.6)),
                min_height=max(320, int(self.H * 0.6)),
                title=self.TITLE + " · 大肥鱼", frameless=True, topmost=True,
                show_in_taskbar=True, shadow=True, close_on_blur=False,
                on_event=self._on_event))
        except Exception:
            self._opened = False
        self.app.game_window = self

    def focus(self) -> None:
        try:
            self.app.webui.host.focus(WINDOW_ID)
        except Exception:
            pass

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._opened = False
        if self._tick_job is not None:
            try:
                self.app.root.after_cancel(self._tick_job)
            except Exception:
                pass
            self._tick_job = None
        try:
            self.native.close()
        except Exception:
            pass
        try:
            self.app.webui.close(WINDOW_ID)
        except Exception:
            pass
        if getattr(self.app, "game_window", None) is self:
            self.app.game_window = None

    def _on_event(self, event: dict) -> None:
        kind = event.get("event")
        if kind == "closed":
            if not self._closed:
                self._closed = True
                self._opened = False
                if self._tick_job is not None:
                    try:
                        self.app.root.after_cancel(self._tick_job)
                    except Exception:
                        pass
                    self._tick_job = None
                try:
                    self.native.close()
                except Exception:
                    pass
                if getattr(self.app, "game_window", None) is self:
                    self.app.game_window = None
            return
        if kind != "message":
            return
        payload = event.get("payload")
        if not isinstance(payload, dict):
            return
        typ = payload.get("type")
        if typ == "game-ready":
            self._send_snapshot()
            self._schedule_tick()
        elif typ == "game-action":
            action = str(payload.get("action") or "")
            if action in ("close", "abandon"):
                self.close()
                return
            try:
                self._handle(action, payload)
            except Exception:
                pass
            self._send_snapshot()

    def _send_snapshot(self) -> None:
        if not self._opened:
            return
        try:
            data = self.snapshot()
        except Exception:
            data = {}
        self.app.webui.post(WINDOW_ID, {"type": "game-state", **data})

    def _schedule_tick(self) -> None:
        if (not self.REFRESH_STATE or self._tick_job is not None
                or self._closed or not self._opened):
            return
        try:
            self._tick_job = self.app.root.after(self.REFRESH_MS, self._tick)
        except Exception:
            self._tick_job = None

    def _tick(self) -> None:
        self._tick_job = None
        if self._closed or not self._opened:
            return
        self._send_snapshot()
        self._schedule_tick()

    def snapshot(self) -> dict:
        raise NotImplementedError

    def _handle(self, action: str, payload: dict) -> None:
        raise NotImplementedError

    @staticmethod
    def _text(widget) -> str:
        try:
            return str(widget.cget("text"))
        except Exception:
            return ""


class WebRockPaperScissorsGame(WebMiniGame):
    TITLE = "猜拳"
    GAME_ID = "rps"
    PAGE = "game-rps-live.html"
    W, H = 520, 540
    NATIVE_CLASS = RockPaperScissorsGame

    def snapshot(self) -> dict:
        g = self.native
        hands = getattr(g, "last_hands", {}) or {}
        return {
            "game": "rps",
            "you": int(g.you_score), "pet": int(g.pet_score),
            "phase": str(g.phase),
            "prompt": self._text(g.prompt),
            "result": self._text(g.result),
            "detail": self._text(g.detail),
            "you_hand": self._text(g.player_hand),
            "pet_hand": self._text(g.pet_hand),
            "you_hand_name": str(hands.get("you") or ""),
            "pet_hand_name": str(hands.get("pet") or ""),
            "cheat": bool(hands.get("special")),
            "enabled": str(g.phase) != "over",
            "reset_enabled": str(g.phase) == "over",
        }

    def _handle(self, action: str, payload: dict) -> None:
        g = self.native
        if action == "choose":
            value = str(payload.get("value") or "")
            if g.phase != "over":
                g._choose(value)
        elif action == "continue":
            g._continue()
        elif action == "reset" and g.phase == "over":
            g._reset()


class WebDiceGame(WebMiniGame):
    TITLE = "掷骰子"
    GAME_ID = "dice"
    PAGE = "game-dice-live.html"
    W, H = 520, 560
    NATIVE_CLASS = DiceGame

    def snapshot(self) -> dict:
        g = self.native
        return {
            "game": "dice",
            "you": int(g.you_score), "pet": int(g.pet_score),
            "phase": str(g.phase),
            "prompt": self._text(g.prompt),
            "result": self._text(g.result),
            "detail": self._text(g.detail),
            "you_die": int(getattr(g.player_die, "value", 0) or 0),
            "pet_die": int(getattr(g.pet_die, "value", 0) or 0),
            "enabled": str(g.phase) != "over",
            "reset_enabled": str(g.phase) == "over",
        }

    def _handle(self, action: str, payload: dict) -> None:
        g = self.native
        if action == "roll":
            if g.phase != "over":
                g._roll()
        elif action == "continue":
            g._continue()
        elif action == "reset" and g.phase == "over":
            g._reset()


class WebNumberGuessGame(WebMiniGame):
    TITLE = "猜数字"
    GAME_ID = "number"
    PAGE = "game-number-live.html"
    W, H = 470, 420
    NATIVE_CLASS = NumberGuessGame

    def snapshot(self) -> dict:
        g = self.native
        return {
            "game": "number",
            "phase": "over" if g.over else "play",
            "feedback": self._text(g.feedback),
            "attempt": self._text(g.attempt_label),
            "history": self._text(g.history_label),
            "input": str(g.guess_var.get() or ""),
            "enabled": not bool(g.over),
            "reset_enabled": bool(g.over),
        }

    def _handle(self, action: str, payload: dict) -> None:
        g = self.native
        if action == "guess":
            if g.over:
                return
            g.guess_var.set(str(payload.get("value") or ""))
            g._guess()
        elif action == "continue":
            g._new_game()
        elif action == "reset" and g.over:
            g._new_game()


class WebMinesweeperGame(WebMiniGame):
    TITLE = "扫雷"
    GAME_ID = "mines"
    PAGE = "game-mines-live.html"
    W, H = 540, 720
    NATIVE_CLASS = MinesweeperGame

    def snapshot(self) -> dict:
        g = self.native
        cells = []
        for index in range(g.SIZE * g.SIZE):
            opened = index in g.revealed
            flagged = index in g.flagged and not opened
            mine = index in g.mines
            if opened:
                if mine:
                    cells.append({"state": "open", "text": "",
                                  "mine": True,
                                  "exploded": index == g.exploded})
                else:
                    count = g._adjacent_mines(index)
                    cells.append({"state": "open",
                                  "text": str(count) if count else "",
                                  "mine": False})
            elif flagged:
                cells.append({"state": "flag", "text": "",
                              "mine": mine,
                              "wrong": bool(g.over and not g.won and not mine)})
            elif g.over and g.won and mine:
                cells.append({"state": "open", "text": "", "mine": True})
            else:
                cells.append({"state": "closed", "text": "", "mine": mine})
        return {
            "game": "mines",
            "status": self._text(g.status_label),
            "prompt": self._text(g.prompt),
            "result": self._text(g.result),
            "detail": self._text(g.detail),
            "over": bool(g.over), "won": bool(g.won),
            "exploded": g.exploded if g.exploded is not None else -1,
            "cells": cells,
            "reset_enabled": bool(g.over),
        }

    def _handle(self, action: str, payload: dict) -> None:
        g = self.native
        if action == "reveal":
            g._reveal(int(payload.get("index", -1)))
        elif action == "flag":
            try:
                index = int(payload.get("index", -1))
            except Exception:
                return
            if g.over or not (0 <= index < g.SIZE * g.SIZE) or index in g.revealed:
                return
            if index in g.flagged:
                g.flagged.remove(index)
            else:
                g.flagged.add(index)
            g._draw()
            g._update_status()
        elif action == "reset" and g.over:
            g._new_board()


class WebSudokuGame(WebMiniGame):
    TITLE = "数独"
    GAME_ID = "sudoku"
    PAGE = "game-sudoku-live.html"
    W, H = 600, 820
    NATIVE_CLASS = SudokuGame
    REFRESH_STATE = True

    def snapshot(self) -> dict:
        g = self.native
        cells = []
        for r in range(9):
            for c in range(9):
                value = int(g.board[r][c])
                cells.append({
                    "value": value,
                    "given": bool(g.puzzle[r][c]),
                    "selected": g.sel == (r, c),
                    "wrong": bool(value and value != g.solution[r][c]),
                })
        return {
            "game": "sudoku",
            "cells": cells,
            "finished": bool(g.finished),
            "difficulty": str(g.difficulty),
            "mistakes": int(g.mistakes),
            "info": self._text(g.info_label),
            "message": self._text(g.msg_label),
            "done_digits": [d for d in range(1, 10) if g._digit_done(d)],
            "reset_enabled": bool(g.finished),
        }

    def _handle(self, action: str, payload: dict) -> None:
        g = self.native
        if action == "select":
            try:
                index = int(payload.get("index", -1))
            except Exception:
                return
            if not (0 <= index < 81):
                return
            r, c = divmod(index, 9)
            x, y = g._cell_center(r, c)
            import types
            g._on_click(types.SimpleNamespace(x=x, y=y))
        elif action == "digit":
            try:
                value = int(payload.get("value", 0))
            except Exception:
                return
            if 1 <= value <= 9:
                g._place(value)
        elif action == "clear":
            g._clear()
        elif action == "difficulty":
            g._set_difficulty(str(payload.get("value") or ""))
        elif action == "reset" and g.finished:
            g._new_game()


class WebTicTacToeGame(WebMiniGame):
    TITLE = "井字棋"
    GAME_ID = "ttt"
    PAGE = "game-ttt-live.html"
    W, H = 600, 820
    NATIVE_CLASS = TicTacToeGame
    REFRESH_STATE = True
    REFRESH_MS = 350

    def snapshot(self) -> dict:
        g = self.native
        extra = []
        for (r, c), who in getattr(g, "extra", {}).items():
            extra.append({"r": int(r), "c": int(c), "who": str(who)})
        flashes = []
        for who, item in (getattr(g, "flash", {}) or {}).items():
            if item:
                r, c, off = item
                flashes.append({"r": int(r), "c": int(c), "off": bool(off),
                                "who": str(who)})
        win_line = []
        if g.win_line:
            win_line = [{"r": int(r), "c": int(c)} for r, c in g.win_line]
        return {
            "game": "ttt",
            "board": [[str(cell) for cell in row] for row in g.board],
            "score": [int(g.score_hu), int(g.score_ai)],
            "round": int(g.round_no),
            "life": self._text(g.life_label),
            "message": self._text(g.msg_label),
            "extra": extra,
            "flash": flashes,
            "win_line": win_line,
            "turn": str(g.turn),
            "busy": bool(g.busy),
            "round_over": bool(g.round_over),
            "match_over": bool(g.match_over),
            "reset_enabled": bool(g.match_over),
        }

    def _handle(self, action: str, payload: dict) -> None:
        g = self.native
        if action == "cell":
            try:
                index = int(payload.get("index", -1))
            except Exception:
                return
            if not (0 <= index < 9):
                return
            r, c = divmod(index, 3)
            x, y = g._cell_center(r, c)
            import types
            g._on_click(types.SimpleNamespace(x=x, y=y))
        elif action == "reset" and g.match_over:
            g._reset_match()
