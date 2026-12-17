"""Small games launched from the Play action.

视觉统一到 v2.0 设计体系（``design/UI/game-*.html``）：窗口、
标题/副标题、白色卡片面板、比分、说明与按钮都由 ``app/theme_light.py`` 的
token 和 ``app/ui_kit.py`` 的组件绘制。窗口尺寸、布局算法、作弊演出与全部
游戏规则保持不变。
"""
from __future__ import annotations

import random
import time
import tkinter as tk
from dataclasses import dataclass
from typing import Callable

from . import ui_kit
from .paths import APP_NAME, icon_path
from .theme_light import LightTheme

# Layout and game logic are unchanged; only the visual system is applied.
theme = LightTheme()


@dataclass(frozen=True)
class CheatContext:
    game: str
    you_score: int
    pet_score: int
    phase: str


@dataclass(frozen=True)
class CheatPlan:
    game: str
    pet_move: object | None
    reveal: str
    result: str
    detail: str


CheatHook = Callable[[CheatContext], CheatPlan | None]
GAME_CHEAT_HOOKS: dict[str, CheatHook] = {}


def register_cheat_hook(game_id: str, hook: CheatHook) -> None:
    """Register a best-of-three game's characterful cheat method.

    The hook only supplies the pet's move and its authored dialogue.  The game
    itself still validates the score flow and applies the single forced point.
    """
    GAME_CHEAT_HOOKS[str(game_id)] = hook


def _rps_cheat_hook(ctx: CheatContext) -> CheatPlan | None:
    if ctx.you_score != 1 or ctx.pet_score != 0:
        return None
    return CheatPlan(
        game="rps",
        pet_move="same",
        reveal="大的胜过小的",
        result="大肥鱼获胜！",
        detail="和我出的一样，但我的更大所以我赢！",
    )


def _dice_cheat_hook(ctx: CheatContext) -> CheatPlan | None:
    if ctx.you_score != 1 or ctx.pet_score != 0:
        return None
    return CheatPlan(
        game="dice",
        pet_move=9,
        reveal="你也没说不能掷9点骰子",
        result="大肥鱼获胜！",
        detail="我的是 9 点所以我赢了！",
    )


def _ttt_cheat_hook(ctx: CheatContext) -> CheatPlan | None:
    if ctx.you_score != 1 or ctx.pet_score != 0:
        return None
    return CheatPlan(
        game="ttt",
        pet_move="offboard",
        reveal="棋盘外也能连成线",
        result="大肥鱼赢啦！",
        detail="连成线就算赢，这里也能连成线！",
    )


register_cheat_hook("rps", _rps_cheat_hook)
register_cheat_hook("dice", _dice_cheat_hook)
register_cheat_hook("ttt", _ttt_cheat_hook)


class MiniGame:
    MATCH_TARGET = 2
    GAME_ID = ""
    TITLE = "小游戏"
    W, H = 470, 390

    def __init__(self, app) -> None:
        self.app = app
        self._headless = bool(getattr(app, "_web_headless_game", False))
        self._rewarded = False
        self._pending_cheat: CheatPlan | None = None
        self.win = tk.Toplevel(app.root)
        self.win.title(f"{self.TITLE} · {APP_NAME}")
        ui_kit.apply_window(self.win)
        self.win.geometry(f"{self.W}x{self.H}")
        self.win.resizable(False, False)
        self.win.withdraw()
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.win.bind("<Escape>", lambda _e: self.close())
        self._build()
        self._center()
        if not self._headless:
            self.win.deiconify()
            self.win.after(80, self._activate)
        else:
            self.win.withdraw()

    def _build(self) -> None:
        outer = tk.Frame(self.win, bg=theme.BG, padx=16, pady=14)
        outer.pack(fill="both", expand=True)
        tk.Label(outer, text=self.TITLE, bg=theme.BG, fg=theme.TEXT,
                 font=ui_kit.font("page", bold=True),
                 anchor="w").pack(fill="x")
        tk.Label(outer, text="和 大肥鱼 玩个小游戏，赢了会开心哦～", bg=theme.BG,
                 fg=theme.MUTED, font=ui_kit.font("small"),
                 anchor="w").pack(fill="x", pady=(2, 10))
        # 设计稿 .mini-panel：白色卡片 + 1px 边框。
        self.body = ui_kit.card(outer, padx=15, pady=13)
        self.body.pack(fill="both", expand=True)
        self._build_body(self.body)
        tk.Label(outer, text="Esc 关闭 · 结果会影响心情", bg=theme.BG,
                 fg=theme.MUTED, font=ui_kit.font("tiny"),
                 anchor="w").pack(fill="x", pady=(8, 0))

    def _build_body(self, body: tk.Frame) -> None:
        raise NotImplementedError

    def _label(self, parent, text: str, role: str = "body", bold: bool = False,
               color: str = theme.TEXT, **kwargs) -> tk.Label:
        """设计体系语义字体（角色见 ``ui_kit.font``）。"""
        return ui_kit.label(parent, text=text, role=role, bold=bold,
                            fg=color, bg=theme.PANEL, **kwargs)

    def _button(self, parent, text: str, command, kind: str = "secondary",
                width: int = 96, height: int = 30,
                font_role: str | int = "body", bold: bool = False):
        """设计体系按钮（``ui_kit.Button``）；宽度单位为像素。"""
        return ui_kit.Button(
            parent, text=text, command=command, kind=kind, width=width,
            height=height, bg=theme.PANEL, font_role=font_role, bold=bold,
        )

    def _build_score(self, parent,
                     pady: tuple[int, int] = (0, 4)) -> None:
        """设计稿比分行：用户（主色）· : · 大肥鱼（危险色）。"""
        row = tk.Frame(parent, bg=theme.PANEL)
        row.pack(pady=pady)
        self.you_score_label = tk.Label(
            row, text="用户  0", bg=theme.PANEL, fg=theme.ACCENT,
            font=ui_kit.font("h1", bold=True))
        self.you_score_label.pack(side="left")
        tk.Label(row, text="  :  ", bg=theme.PANEL, fg=theme.TEXT,
                 font=ui_kit.font("h1", bold=True)).pack(side="left")
        self.pet_score_label = tk.Label(
            row, text="0  大肥鱼", bg=theme.PANEL, fg=theme.DANGER,
            font=ui_kit.font("h1", bold=True))
        self.pet_score_label.pack(side="left")

    def _set_score(self, you: int, pet: int) -> None:
        """刷新三个游戏共用的 用户 / 大肥鱼 比分行。"""
        self.you_score_label.configure(text=f"用户  {int(you)}")
        self.pet_score_label.configure(text=f"{int(pet)}  大肥鱼")

    def _center(self) -> None:
        try:
            from .win32_api import work_area
            wa = work_area()
            x = wa[0] + max(20, (wa[2] - self.W) // 2)
            y = wa[1] + max(20, (wa[3] - self.H) // 2 - 30)
        except Exception:
            x, y = 200, 160
        self.win.geometry(f"{self.W}x{self.H}+{x}+{y}")

    def _activate(self) -> None:
        try:
            self.win.iconbitmap(str(icon_path()))
        except Exception:
            pass
        try:
            self.win.attributes("-topmost", True)
        except Exception:
            pass
        try:
            from .win32_api import apply_light_titlebar, force_foreground
            self.win.update_idletasks()
            apply_light_titlebar(self.win.winfo_id())
            force_foreground(self.win.winfo_id())
            self.win.lift()
            self.win.focus_force()
        except Exception:
            pass

    def close(self) -> None:
        if self.app.game_window is self:
            self.app.game_window = None
        try:
            self.win.destroy()
        except Exception:
            pass

    def _arm_cheat(self) -> CheatPlan | None:
        """Load the game's cheat hook only when the player leads 1:0."""
        self._pending_cheat = None
        if not (self.you_score == 1 and self.pet_score == 0):
            return None
        hook = GAME_CHEAT_HOOKS.get(str(self.GAME_ID))
        if hook is None:
            return None
        try:
            plan = hook(CheatContext(
                game=str(self.GAME_ID),
                you_score=int(self.you_score),
                pet_score=int(self.pet_score),
                phase=str(self.phase),
            ))
        except Exception:
            return None
        if plan is None or plan.game != self.GAME_ID:
            return None
        self._pending_cheat = plan
        return plan

    def _consume_cheat_plan(self) -> CheatPlan | None:
        plan = self._pending_cheat
        self._pending_cheat = None
        return plan

    def _peek_cheat_plan(self) -> CheatPlan | None:
        return self._pending_cheat

    def _clear_cheat(self) -> None:
        self._pending_cheat = None

    def _react(self, won: bool | None, line: str,
               match_end: bool = False) -> None:
        # Rewards and the hunger cost apply once per completed game:
        # NumberGuess: one 5-try game; RPS/Dice: one complete best-of-three.
        if match_end:
            if won is True:
                mood, affection = 15, 0.6
            elif won is False:
                mood, affection = 0, 0.3
            else:
                mood, affection = 0, 0.0
            try:
                self.app.brain.stats.add(mood=mood, affection=affection)
            except Exception:
                pass
            try:
                self.app.consume_game_hunger()
            except Exception:
                pass
        # The win/lose gesture is reserved for the finished match.  A single
        # intermediate round uses the neutral chat action, and a draw is never
        # treated as a win.
        if match_end and won is True:
            state = "happy"
        elif match_end and won is False:
            state = "game_lose"
        else:
            state = "talk"
        try:
            seconds = 2.0
            actions = self.app.renderer.actions
            action = actions.STATE_ACTIONS.get(state)
            if action and actions.has(action):
                seconds = max(2.0, min(12.0, actions.duration(action)))
            self.app.brain.set_state(state, seconds + 0.15)
        except Exception:
            try:
                self.app.brain.set_state(state, 2.0)
            except Exception:
                pass
        try:
            self.app.brain.say(line, 4.5)
            self.app.sound.play("happy" if won else "click")
        except Exception:
            pass
        try:
            self.app._save_state()
        except Exception:
            pass


class RockPaperScissorsGame(MiniGame):
    GAME_ID = "rps"
    TITLE = "猜拳"
    W, H = 520, 540
    CHOICES = [("石头", "✊"), ("剪刀", "✌"), ("布", "✋")]
    BEATS = {"石头": "剪刀", "剪刀": "布", "布": "石头"}
    HAND_FONT = 24          # 用户手：对应设计稿 40px 的手势图标
    CHEAT_HAND_SCALE = 2.5  # 设计稿 #petHand svg { transform: scale(2.5) }
    HAND_AREA_HEIGHT = 116  # 固定高度：放大后的手势不会顶乱下方结果/按钮

    def __init__(self, app) -> None:
        self.you_score = 0
        self.pet_score = 0
        self.phase = "play"  # play | over
        self.last_hands = {"you": None, "pet": None, "special": False}
        super().__init__(app)

    def _build_body(self, body: tk.Frame) -> None:
        self._build_score(body)
        self.prompt = self._label(body, "3 局 2 胜 · 选一个手势吧", role="body",
                                  color=theme.MUTED, wraplength=430, justify="center")
        self.prompt.pack(pady=(0, 8))
        row = tk.Frame(body, bg=theme.PANEL)
        row.pack()
        self.choice_buttons = []
        for name, icon in self.CHOICES:
            btn = self._button(row, f"{icon}  {name}",
                               lambda n=name: self._choose(n),
                               kind="secondary", width=96)
            btn.pack(side="left", padx=4)
            self.choice_buttons.append(btn)

        hands = tk.Frame(body, bg=theme.PANEL)
        hands.pack(fill="x", pady=(10, 0))
        left = tk.Frame(hands, bg=theme.PANEL)
        left.pack(side="left", expand=True)
        self._label(left, "用户", role="title", bold=True,
                    color=theme.MUTED).pack()
        self.player_hand = self._hand_label(left)
        right = tk.Frame(hands, bg=theme.PANEL)
        right.pack(side="right", expand=True)
        self._label(right, "大肥鱼", role="title", bold=True,
                    color=theme.MUTED).pack()
        self.pet_hand = self._hand_label(right, color=theme.DANGER)

        self.result = self._label(body, "出拳吧！", role="h1", bold=True)
        self.result.pack(pady=(8, 2))
        self.detail = self._label(body, "我还没出手～", role="body", color=theme.MUTED,
                                  wraplength=430, justify="center")
        self.detail.pack()

        self.reset_btn = self._button(body, "再来一局", self._reset,
                     kind="primary", width=112)
        self.reset_btn.pack(pady=(12, 0))

    def _hand_label(self, parent, color: str = theme.TEXT) -> tk.Label:
        """把一只手放进固定高度的容器，放大时不会顶动下方结果/按钮。"""
        holder = tk.Frame(parent, bg=theme.PANEL, width=200,
                          height=self.HAND_AREA_HEIGHT)
        holder.pack()
        holder.pack_propagate(False)
        label = tk.Label(holder, text="？", bg=theme.PANEL, fg=color,
                         font=ui_kit.font(self.HAND_FONT, bold=True))
        label.pack(expand=True)
        return label

    def _set_choices(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        for btn in self.choice_buttons:
            btn.configure(state=state)

    def _set_hands(self, you: str | None = None, pet: str | None = None, special: bool = False) -> None:
        icons = dict(self.CHOICES)
        normal = ui_kit.font(self.HAND_FONT, bold=True)
        # WebView2 games read this instead of trying to parse the styled Tk
        # labels.  It also carries the cheat-hook state used by the design's
        # enlarged 大肥鱼 hand.
        self.last_hands = {"you": you, "pet": pet, "special": bool(special)}
        if you:
            self.player_hand.configure(text=f"{icons.get(you, '')} {you}",
                                       font=normal, fg=theme.TEXT)
        else:
            self.player_hand.configure(text="？", font=normal, fg=theme.TEXT)
        if pet:
            if special:
                # 设计稿 #petHand svg scale(2.5)：只放大图标，名称放在下方结果文案里。
                big = int(self.HAND_FONT * self.CHEAT_HAND_SCALE)
                self.pet_hand.configure(text=str(icons.get(pet, "")),
                                        font=ui_kit.font(big, bold=True),
                                        fg=theme.DANGER)
            else:
                self.pet_hand.configure(text=f"{icons.get(pet, '')} {pet}",
                                        font=normal, fg=theme.DANGER)
        else:
            self.pet_hand.configure(text="？", font=normal, fg=theme.DANGER)

    def _choose(self, you: str) -> None:
        if self.phase == "over":
            return
        # The hook was armed when the player took the first round (1:0).
        # It supplies only the pet's move and authored dialogue; the game
        # itself still awards the single forced point and continues to 1:1.
        plan = self._consume_cheat_plan()
        if plan is not None:
            pet = you if plan.pet_move in (None, "same") else str(plan.pet_move)
            self.pet_score += 1
            self._set_hands(you, pet, special=True)
            self._finish_round(False, plan.detail, forced=True, cheat=plan)
            return
        pet = random.choice([n for n, _ in self.CHOICES])
        self._set_hands(you, pet)
        if you == pet:
            self.result.configure(text="平局！", fg=theme.ACCENT)
            self.prompt.configure(
                text=f"平局，这一局重来（当前比分 用户 {self.you_score} : "
                     f"{self.pet_score} 大肥鱼）", fg=theme.MUTED)
            self.detail.configure(text=f"用户出 {you}   ·   大肥鱼出 {pet}")
            self._react(None, "平局，再来～")
            return

        you_won = self.BEATS[you] == pet
        if you_won:
            self.you_score += 1
        else:
            self.pet_score += 1
        self._finish_round(you_won, f"用户出 {you}   ·   大肥鱼出 {pet}")

    def _finish_round(self, you_won: bool, detail: str,
                      forced: bool = False,
                      cheat: CheatPlan | None = None) -> None:
        self._set_score(self.you_score, self.pet_score)
        self.detail.configure(text=detail)
        over = (self.you_score >= self.MATCH_TARGET
                or self.pet_score >= self.MATCH_TARGET)
        if over:
            self.phase = "over"
            self._set_choices(False)
            if you_won:
                self.result.configure(text="用户赢下比赛！", fg=theme.ACCENT)
                self.prompt.configure(
                    text=f"3 局 2 胜 · 最终比分 用户 {self.you_score} : "
                         f"{self.pet_score} 大肥鱼", fg=theme.ACCENT)
                line = f"用户以 {self.you_score} : {self.pet_score} 赢下 3 局 2 胜！"
            else:
                self.result.configure(text="大肥鱼赢下比赛～", fg=theme.DANGER)
                self.prompt.configure(
                    text=f"3 局 2 胜 · 最终比分 用户 {self.you_score} : "
                         f"{self.pet_score} 大肥鱼", fg=theme.DANGER)
                line = f"大肥鱼以 {self.pet_score} : {self.you_score} 赢下 3 局 2 胜～"
            self._react(you_won, line, match_end=True)
            return

        self.phase = "play"
        self._set_choices(True)
        if you_won and self.you_score == 1 and self.pet_score == 0:
            self._arm_cheat()
        if forced:
            result = cheat.result if cheat is not None else "大肥鱼获胜！"
            reveal = cheat.reveal if cheat is not None else "大的胜过小的"
            prompt = f"{reveal} · 比分 1:1 · 决胜局！谁赢下这一局谁获胜。"
            line = cheat.detail if cheat is not None else "大肥鱼赢了！决胜局见～"
        elif self.you_score == self.pet_score:
            if you_won:
                result = "用户胜利！"
                line = "这一局用户赢了！决胜局见～"
            else:
                result = "大肥鱼获胜！"
                line = "这一局大肥鱼赢了～决胜局见"
            prompt = "决胜局！谁赢下这一局谁获胜。"
        elif you_won:
            result = "用户胜利！"
            prompt = "3 局 2 胜 · 继续下一局"
            line = "用户赢了这一局！"
        else:
            result = "大肥鱼获胜！"
            prompt = "再接再厉，下一局争取扳平。"
            line = "这一局大肥鱼赢了～再接再厉"
        self.result.configure(
            text=result, fg=theme.ACCENT if you_won else theme.DANGER)
        self.prompt.configure(
            text=prompt, fg=theme.ACCENT if you_won else theme.DANGER)
        self._react(you_won, line)

    def _continue(self) -> None:
        self.phase = "normal"
        self._set_choices(True)
        self._set_hands()
        self.result.configure(text="继续！", fg=theme.TEXT)
        self.prompt.configure(text="继续！再选一个手势吧。", fg=theme.MUTED)
        self.detail.configure(text="我还没出手～")

    def _reset(self) -> None:
        self._rewarded = False
        self._clear_cheat()
        self.you_score = 0
        self.pet_score = 0
        self.phase = "play"
        self._set_score(0, 0)
        self.result.configure(text="出拳吧！", fg=theme.TEXT)
        self.prompt.configure(text="3 局 2 胜 · 选一个手势吧",
                              fg=theme.MUTED)
        self.detail.configure(text="我还没出手～")
        self._set_hands()
        self._set_choices(True)


class DiceGame(MiniGame):
    GAME_ID = "dice"
    TITLE = "掷骰子"
    W, H = 520, 560

    def __init__(self, app) -> None:
        self.you_score = 0
        self.pet_score = 0
        self.phase = "play"  # play | over
        super().__init__(app)

    def _build_body(self, body: tk.Frame) -> None:
        self._build_score(body)
        self.prompt = self._label(body, "3 局 2 胜，比谁点数大。",
                                  role="body", color=theme.MUTED, wraplength=430,
                                  justify="center")
        self.prompt.pack(pady=(0, 8))

        dice_row = tk.Frame(body, bg=theme.PANEL)
        dice_row.pack(fill="x", pady=(2, 8))
        left = tk.Frame(dice_row, bg=theme.PANEL)
        left.pack(side="left", expand=True)
        self._label(left, "用户", role="title", bold=True,
                    color=theme.ACCENT).pack()
        self.player_die = DieCanvas(left, color=theme.ACCENT)
        self.player_die.pack()
        right = tk.Frame(dice_row, bg=theme.PANEL)
        right.pack(side="right", expand=True)
        self._label(right, "大肥鱼", role="title", bold=True,
                    color=theme.DANGER).pack()
        self.pet_die = DieCanvas(right, color=theme.DANGER)
        self.pet_die.pack()

        self.roll_btn = self._button(body, "掷骰子", self._roll,
                                     kind="primary", width=112)
        self.roll_btn.pack(pady=(0, 8))
        self.result = self._label(body, "掷骰子吧！", role="h1", bold=True)
        self.result.pack(pady=(2, 2))
        self.detail = self._label(body, "还没开始～", role="body", color=theme.MUTED,
                                  wraplength=430, justify="center")
        self.detail.pack()

        self.reset_btn = self._button(body, "再来一局", self._reset,
                     kind="primary", width=112)
        self.reset_btn.pack(pady=(10, 0))

    def _roll(self) -> None:
        if self.phase == "over":
            return
        # The hook was armed when the player took the first round (1:0).
        # The hook supplies the pet's die and authored dialogue; the game
        # still applies the one forced point and continues to 1:1.
        plan = self._consume_cheat_plan()
        if plan is not None:
            player = random.randint(1, 6)
            try:
                pet = int(plan.pet_move)
            except (TypeError, ValueError):
                pet = 9
            self.player_die.set_value(player)
            self.pet_die.set_value(pet)
            self.pet_score += 1
            # 设计稿结果帧的细节行是「用户掷出 5，大肥鱼掷出 9」；
            # 作弊台词仍由 CheatPlan.detail 通过 _react 说出来。
            self._finish_round(False, f"用户掷出 {player}，大肥鱼掷出 {pet}",
                               forced=True, cheat=plan)
            return
        player = random.randint(1, 6)
        pet = random.randint(1, 6)
        self.player_die.set_value(player)
        self.pet_die.set_value(pet)
        if player == pet:
            self.result.configure(text="平局！", fg=theme.ACCENT)
            self.prompt.configure(
                text=f"平局，这一局重来（当前比分 用户 {self.you_score} : "
                     f"{self.pet_score} 大肥鱼）", fg=theme.MUTED)
            self.detail.configure(text=f"用户掷出 {player}，大肥鱼掷出 {pet}")
            self._react(None, "平局，再来～")
            return

        you_won = player > pet
        if you_won:
            self.you_score += 1
        else:
            self.pet_score += 1
        self._finish_round(you_won, f"用户掷出 {player}，大肥鱼掷出 {pet}")

    def _finish_round(self, you_won: bool, detail: str,
                      forced: bool = False,
                      cheat: CheatPlan | None = None) -> None:
        self._set_score(self.you_score, self.pet_score)
        self.detail.configure(text=detail)
        over = (self.you_score >= self.MATCH_TARGET
                or self.pet_score >= self.MATCH_TARGET)
        if over:
            self.phase = "over"
            self.roll_btn.configure(state="disabled")
            if you_won:
                self.result.configure(text="用户赢下比赛！", fg=theme.ACCENT)
                self.prompt.configure(
                    text=f"3 局 2 胜 · 最终比分 用户 {self.you_score} : "
                         f"{self.pet_score} 大肥鱼", fg=theme.ACCENT)
                line = f"用户以 {self.you_score} : {self.pet_score} 赢下 3 局 2 胜！"
            else:
                self.result.configure(text="大肥鱼赢下比赛～", fg=theme.DANGER)
                self.prompt.configure(
                    text=f"3 局 2 胜 · 最终比分 用户 {self.you_score} : "
                         f"{self.pet_score} 大肥鱼", fg=theme.DANGER)
                line = f"大肥鱼以 {self.pet_score} : {self.you_score} 赢下 3 局 2 胜～"
            self._react(you_won, line, match_end=True)
            return

        self.phase = "play"
        self.roll_btn.configure(state="normal")
        if you_won and self.you_score == 1 and self.pet_score == 0:
            self._arm_cheat()
        if forced:
            result = cheat.result if cheat is not None else "大肥鱼获胜！"
            reveal = cheat.reveal if cheat is not None else "你也没说不能掷9点骰子"
            prompt = f"{reveal} · 比分 1:1 · 决胜局！谁赢下这一局谁获胜。"
            line = cheat.detail if cheat is not None else "大肥鱼赢了！决胜局见～"
        elif self.you_score == self.pet_score:
            if you_won:
                result = "用户赢下这一局！"
                line = "这一局用户赢了！决胜局见～"
            else:
                result = "大肥鱼获胜！"
                line = "这一局大肥鱼赢了～决胜局见"
            prompt = "决胜局！谁赢下这一局谁获胜。"
        elif you_won:
            result = "用户赢下这一局！"
            prompt = "3 局 2 胜 · 继续下一局"
            line = "用户赢了这一局！"
        else:
            result = "大肥鱼获胜！"
            prompt = "再接再厉，下一局争取扳平。"
            line = "这一局大肥鱼赢了～再接再厉"
        self.result.configure(
            text=result, fg=theme.ACCENT if you_won else theme.DANGER)
        self.prompt.configure(
            text=prompt, fg=theme.ACCENT if you_won else theme.DANGER)
        self._react(you_won, line)

    def _continue(self) -> None:
        self.phase = "normal"
        self.roll_btn.configure(state="normal")
        self.player_die.set_value(0)
        self.pet_die.set_value(0)
        self.result.configure(text="继续！", fg=theme.TEXT)
        self.prompt.configure(text="继续！再掷一次吧。", fg=theme.MUTED)
        self.detail.configure(text="还没开始～")

    def _reset(self) -> None:
        self._rewarded = False
        self._clear_cheat()
        self.you_score = 0
        self.pet_score = 0
        self.phase = "play"
        self._set_score(0, 0)
        self.result.configure(text="掷骰子吧！", fg=theme.TEXT)
        self.prompt.configure(text="3 局 2 胜，比谁点数大。", fg=theme.MUTED)
        self.detail.configure(text="还没开始～")
        self.player_die.set_value(0)
        self.pet_die.set_value(0)
        self.roll_btn.configure(state="normal")


class DieCanvas(tk.Canvas):
    """设计稿骰面：66px 方形、8px 圆点、3×3 九宫格点位（p1..p9）。

    点位规则照搬 game-dice-result.html：1 点是正中 p5，2/3 是对角线，
    4/5 是四角（5 点再加中心），6 点是两列，9 点（大肥鱼的作弊骰子）
    点亮整个九宫格。
    """

    SIZE = 66
    PIP_RADIUS = 4
    # 66px 骰面：点的圆心距边 16px、间距 17px，即 p1..p9 的 3×3 九宫格。
    GRID_MARGIN = 16.0
    SLOTS = {
        "p1": (0, 0), "p2": (1, 0), "p3": (2, 0),
        "p4": (0, 1), "p5": (1, 1), "p6": (2, 1),
        "p7": (0, 2), "p8": (1, 2), "p9": (2, 2),
    }
    PIPS = {
        1: ("p5",),
        2: ("p1", "p9"),
        3: ("p1", "p5", "p9"),
        4: ("p1", "p3", "p7", "p9"),
        5: ("p1", "p3", "p5", "p7", "p9"),
        6: ("p1", "p3", "p4", "p6", "p7", "p9"),
        9: ("p1", "p2", "p3", "p4", "p5", "p6", "p7", "p8", "p9"),
    }

    def __init__(self, master, size: int | None = None,
                 color: str = theme.ACCENT) -> None:
        face = int(size if size is not None else self.SIZE)
        super().__init__(master, width=face, height=face, bg=theme.PANEL,
                         highlightthickness=0, bd=0)
        self.size = face
        self.color = color
        self.value = 0
        self.set_value(0)

    def set_value(self, value: int) -> None:
        self.value = value
        self.delete("all")
        s = self.size
        # 设计稿 .die：白底骰面 + 1px LINE_STRONG 描边。
        self.create_rectangle(1, 1, s - 1, s - 1, fill=theme.PANEL,
                              outline=theme.LINE_STRONG, width=2)
        if value <= 0:
            self.create_text(s / 2, s / 2, text="?", fill=theme.MUTED,
                             font=ui_kit.font(max(12, s // 4), bold=True))
            return
        ratio = s / self.SIZE
        margin = self.GRID_MARGIN * ratio
        step = (s - 2 * margin) / 2
        r = max(2.0, self.PIP_RADIUS * ratio)
        centers = [margin + i * step for i in range(3)]
        for name in self.PIPS.get(int(value), ()):
            col, row = self.SLOTS[name]
            x, y = centers[col], centers[row]
            self.create_oval(x - r, y - r, x + r, y + r,
                             fill=self.color, outline="")


# 井字棋盘外点位：四边各 3 个边位（共 12 个）+ 4 个角位，合计 16 个。
# 12 个边位用于把行/列延伸到棋盘外，4 个角位用于把对角线延伸到棋盘外。
TTT_EDGE_OFFBOARD: tuple[tuple[int, int], ...] = (
    (0, -1), (1, -1), (2, -1),
    (0, 3), (1, 3), (2, 3),
    (-1, 0), (-1, 1), (-1, 2),
    (3, 0), (3, 1), (3, 2),
)
TTT_CORNER_OFFBOARD: tuple[tuple[int, int], ...] = (
    (-1, -1), (3, 3), (-1, 3), (3, -1),
)
TTT_OFFBOARD: tuple[tuple[int, int], ...] = (
    TTT_EDGE_OFFBOARD + TTT_CORNER_OFFBOARD)


@dataclass(frozen=True)
class TttLayout:
    """井字棋画布几何：3×3 棋盘 + 一圈盘外落点（由 compute_board_layout 计算）。

    所有尺寸都是画布内的像素值；``margin`` 是最外圈盘外棋子/标记到画布边缘
    的最小距离，``offboard_visible`` 用来判断 12 个边位 + 4 个角位是否完整可见。
    """

    canvas: float
    cell: float
    origin_x: float
    origin_y: float
    board: float
    offboard_radius: float
    stone_x_half: float
    stone_o_radius: float
    flash_half: float
    margin: float

    def cell_center(self, r: float, c: float) -> tuple[float, float]:
        """棋盘/盘外统一的格心坐标（r、c 允许 -1 或 3）。"""
        return (self.origin_x + c * self.cell + self.cell / 2,
                self.origin_y + r * self.cell + self.cell / 2)

    def offboard_centers(self) -> list[tuple[float, float]]:
        """全部 16 个盘外点位（12 个边位 + 4 个角位）在画布上的坐标。"""
        return [self.cell_center(r, c) for r, c in TTT_OFFBOARD]

    def edge_centers(self) -> list[tuple[float, float]]:
        """四边各 3 个（共 12 个）盘外边位的画布坐标。"""
        return [self.cell_center(r, c) for r, c in TTT_EDGE_OFFBOARD]

    def corner_centers(self) -> list[tuple[float, float]]:
        """4 个盘外角位的画布坐标。"""
        return [self.cell_center(r, c) for r, c in TTT_CORNER_OFFBOARD]

    @property
    def mark_extent(self) -> float:
        """盘外棋子/虚线框/闪烁标记的最大外延半径。"""
        return max(self.offboard_radius, self.flash_half)

    @property
    def offboard_visible(self) -> bool:
        """盘外位置（12 个边位 + 4 个角）是否都完整落在画布内、不被裁剪。"""
        ext = self.mark_extent
        limit = self.canvas - ext
        return all(ext <= x <= limit and ext <= y <= limit
                   for x, y in self.offboard_centers())


class TicTacToeGame(MiniGame):
    """Tic-tac-toe v3: three points win, stones age after three moves.

    The pet normally plays fairly; when it falls behind it may use one
    characterful off-board stone.  The old double-drop cheat is removed.
    """

    GAME_ID = "ttt"
    TITLE = "井字棋"
    W, H = 600, 820
    CELL = 90          # 设计稿棋盘格 90px（布局算法会按画布自动缩放）
    ORIGIN_X = 99      # 设计稿原点；边距不足时 compute_board_layout 会自动修正
    ORIGIN_Y = 90
    CANVAS = 468
    # 盘外标记尺寸（90px 格子的设计参考值），布局按比例缩放。
    MIN_MARGIN = 6.0        # 盘外棋子与画布边缘至少要留的间距
    OFFBOARD_RADIUS = 40.0  # 盘外棋子的虚线标识半径
    STONE_X_HALF = 29.5     # 用户 X：26px 端点 + 7px 线宽的一半
    STONE_O_RADIUS = 34.5   # 大肥鱼 O：31px 圆环 + 7px 线宽的一半
    FLASH_HALF = 46.0       # 作弊预闪方框的半边长
    HUMAN, AI, EMPTY = "X", "O", ""
    TARGET_SCORE = 2
    LIFETIME_FLASH = 2
    LIFETIME_GONE = 3
    MAX_CHEAT_PIECES = 2
    STALE_LIMIT = 160
    BLINK_MS = 420

    WIN_LINES: list[list[tuple[int, int]]] = []
    for _r in range(3):
        for _s in (-1, 0, 1):
            WIN_LINES.append([(_r, _s), (_r, _s + 1), (_r, _s + 2)])
    for _c in range(3):
        for _s in (-1, 0, 1):
            WIN_LINES.append([(_s, _c), (_s + 1, _c), (_s + 2, _c)])
    for _s in (-1, 0, 1):
        WIN_LINES.append([(_s, _s), (_s + 1, _s + 1), (_s + 2, _s + 2)])
        WIN_LINES.append([(_s, 2 - _s), (_s + 1, 1 - _s), (_s + 2, -_s)])
    del _r, _c, _s

    EDGE_OFFBOARD = TTT_EDGE_OFFBOARD      # 12 个盘外边位
    CORNER_OFFBOARD = TTT_CORNER_OFFBOARD  # 4 个盘外角位
    OFFBOARD = TTT_OFFBOARD                # 16 个盘外点位（12 边位 + 4 角位）

    @property
    def phase(self) -> str:
        return "over" if self.match_over else "play"

    @property
    def you_score(self) -> int:
        return self.score_hu

    @property
    def pet_score(self) -> int:
        return self.score_ai

    def __init__(self, app) -> None:
        # 先算好棋盘/盘外几何：画布边距不足时它会自动缩小并回落到居中。
        self.layout = self.compute_board_layout(
            self.CANVAS, origin=(self.ORIGIN_X, self.ORIGIN_Y))
        self.board = [[self.EMPTY] * 3 for _ in range(3)]
        self.extra: dict[tuple[int, int], str] = {}
        self.turn = self.HUMAN
        self.busy = False
        self.round_over = False
        self.match_over = False
        self.win_line = None
        self.score_hu = 0
        self.score_ai = 0
        self.round_no = 0
        self.live = {self.HUMAN: [], self.AI: []}
        self.flash = {self.HUMAN: None, self.AI: None}
        self.removed = {}
        self.step_no = {self.HUMAN: 0, self.AI: 0}
        self.cheat_pieces = {self.HUMAN: 0, self.AI: 0}
        self.total_moves = 0
        self.blink_on = True
        self._settled = False
        self._jobs: list[str] = []
        super().__init__(app)
        self._new_round()
        self._blink_tick()

    def _build_body(self, body: tk.Frame) -> None:
        self._build_score(body, pady=(0, 2))
        self.rules_label = self._label(
            body, "3 局 2 胜 · 每颗正常子只能活 3 步，注意闪烁提示。\n"
                  "X 是用户，O 是大肥鱼。",
            role="body", color=theme.MUTED, wraplength=500, justify="center")
        self.rules_label.pack()
        self.mode_label = self._label(body, "第 1 局", role="body",
                                      color=theme.MUTED)
        self.mode_label.pack()
        self.life_label = self._label(body, "", role="small", color=theme.MUTED,
                                      wraplength=500, justify="center")
        self.life_label.pack(pady=(0, 3))
        self.canvas = tk.Canvas(body, width=int(self.layout.canvas),
                                height=int(self.layout.canvas),
                                bg=theme.PANEL, highlightthickness=0, bd=0,
                                cursor="hand2")
        self.canvas.pack()
        self.canvas.bind("<Button-1>", self._on_click)
        self.msg_label = self._label(
            body, "轮到用户了。", role="body", color=theme.TEXT,
            wraplength=500, justify="center")
        self.msg_label.pack(pady=(4, 0))
        self._button(body, "再来一局", self._reset_match,
                     kind="primary", width=112).pack(pady=(5, 0))

    # ----------------------------------------------------------- board layout
    @classmethod
    def compute_board_layout(cls, canvas: float | None,
                             cell: float | None = None,
                             origin: tuple[float, float] | None = None,
                             min_margin: float | None = None) -> TttLayout:
        """计算棋盘 + 一圈盘外落点在画布里的几何，边距不够时自动缩放/居中。

        盘外落点共 16 个（四边各 3 个边位 + 4 个角位），它们比棋盘每边各多占
        ``cell / 2 + 外框半径`` 的空间；棋盘居中时每侧可用边距是
        ``(canvas - 3 * cell) / 2``。当它小于
        ``cell / 2 + 外框半径 + min_margin`` 时，按同一比例 k 同时缩小格子、
        棋子和盘外虚线框（``canvas / 2 - min_margin = k * (2 * cell + 外框半径)``），
        保证 12 个边位与 4 个角位的棋子/闪烁标记都完整落在画布内。
        传入的 origin 放不下最小边距时自动改用画布居中；反之保留调用方的原点。
        该函数是纯函数（不读写实例状态），便于单独测试。
        """
        width = float(canvas if canvas is not None else cls.CANVAS)
        base = float(cell if cell is not None else cls.CELL)
        gap = float(min_margin if min_margin is not None else cls.MIN_MARGIN)
        ratio = base / cls.CELL
        # 盘外标记的最大外延：虚线框、两种棋子、闪烁框里取最大者。
        base_ext = max(cls.OFFBOARD_RADIUS, cls.STONE_X_HALF,
                       cls.STONE_O_RADIUS, cls.FLASH_HALF) * ratio
        room = width / 2.0 - gap
        scale = room / (2.0 * base + base_ext) if base_ext > 0 else 1.0
        scale = max(0.05, min(1.0, scale))
        cell_px = base * scale
        board = cell_px * 3.0
        ext = base_ext * scale
        if origin is not None:
            ox, oy = float(origin[0]), float(origin[1])
            edge = min(ox, oy, width - ox - board, width - oy - board)
            if edge - cell_px / 2.0 < ext + gap:
                origin = None
        if origin is None:
            ox = oy = (width - board) / 2.0
            edge = min(ox, oy, width - ox - board, width - oy - board)
        margin = edge - cell_px / 2.0 - ext
        return TttLayout(
            canvas=width,
            cell=cell_px,
            origin_x=ox,
            origin_y=oy,
            board=board,
            offboard_radius=cls.OFFBOARD_RADIUS * ratio * scale,
            stone_x_half=cls.STONE_X_HALF * ratio * scale,
            stone_o_radius=cls.STONE_O_RADIUS * ratio * scale,
            flash_half=cls.FLASH_HALF * ratio * scale,
            margin=margin,
        )

    # ------------------------------------------------------------- scheduling
    def _later(self, ms: int, callback) -> None:
        try:
            self._jobs.append(self.win.after(ms, callback))
        except Exception:
            pass

    def _cancel_jobs(self) -> None:
        jobs, self._jobs = self._jobs, []
        for job in jobs:
            try:
                self.win.after_cancel(job)
            except Exception:
                pass

    def close(self) -> None:
        self._cancel_jobs()
        super().close()

    # ------------------------------------------------------------- pure rules
    @staticmethod
    def _stone_at(board, extra, r: int, c: int) -> str:
        if 0 <= r < 3 and 0 <= c < 3:
            return board[r][c]
        return extra.get((r, c), "")

    def _check_winner(self, board, extra):
        for line in self.WIN_LINES:
            values = [self._stone_at(board, extra, r, c) for r, c in line]
            if values[0] and values[0] == values[1] == values[2]:
                return values[0], line
        return None, None

    def _empty_cells(self, board) -> list[tuple[int, int]]:
        return [(r, c) for r in range(3) for c in range(3)
                if board[r][c] == self.EMPTY]

    def _board_full(self, board) -> bool:
        return not self._empty_cells(board)

    def _winning_cells(self, board, extra, player) -> list[tuple[int, int]]:
        result = []
        for r, c in self._empty_cells(board):
            probe = [row[:] for row in board]
            probe[r][c] = player
            who, _line = self._check_winner(probe, extra)
            if who == player:
                result.append((r, c))
        return result

    @staticmethod
    def _collinear(a, b, c) -> bool:
        return ((b[0] - a[0]) * (c[1] - a[1])
                - (b[1] - a[1]) * (c[0] - a[0])) == 0

    def _blocked_by(self, board, pts) -> bool:
        rows = [p[0] for p in pts]
        cols = [p[1] for p in pts]
        for r in range(3):
            for c in range(3):
                if board[r][c] != self.HUMAN or (r, c) in pts:
                    continue
                if not self._collinear(pts[0], pts[1], (r, c)):
                    continue
                if (min(cols) <= c <= max(cols)
                        and min(rows) <= r <= max(rows)):
                    return True
        return False

    def _find_outside_win(self, board, extra):
        for cell in self.OFFBOARD:
            probe = dict(extra)
            probe[cell] = self.AI
            who, line = self._check_winner(board, probe)
            if who == self.AI:
                return cell, line, True
        stones = [(r, c) for r in range(3) for c in range(3)
                  if board[r][c] == self.AI]
        for cell in self.OFFBOARD:
            for i in range(len(stones)):
                for j in range(i + 1, len(stones)):
                    pts = [cell, stones[i], stones[j]]
                    if (self._collinear(*pts)
                            and not self._blocked_by(board, pts)):
                        return cell, sorted(pts), False
        return None, None, False

    # ------------------------------------------------------------- placing
    def _place(self, who: str, r: int, c: int, offboard: bool = False,
               aged: bool = True) -> None:
        if offboard:
            self.extra[(r, c)] = who
        else:
            self.board[r][c] = who
        self.total_moves += 1
        if not aged:
            self.cheat_pieces[who] += 1
            self.live[who].append((r, c, None, offboard))
            return
        self.step_no[who] += 1
        step = self.step_no[who]
        self.live[who].append((r, c, step, offboard))
        self._age(who, step)

    def _age(self, who: str, step: int) -> None:
        gone_ok = step - self.LIFETIME_GONE
        flash_ok = step - self.LIFETIME_FLASH
        surviving = []
        for piece in self.live[who]:
            r, c, s, off = piece
            if s is not None and s == gone_ok:
                if off:
                    self.extra.pop((r, c), None)
                else:
                    self.board[r][c] = self.EMPTY
                self.removed[who] = (r, c, s)
            else:
                surviving.append(piece)
        self.live[who] = surviving
        self.flash[who] = None
        for r, c, s, off in self.live[who]:
            if s is not None and s == flash_ok:
                self.flash[who] = (r, c, off)
                break

    def _blink_tick(self) -> None:
        self.blink_on = not self.blink_on
        if not self.round_over and not self.match_over:
            try:
                self._render()
            except tk.TclError:
                return
        self._later(self.BLINK_MS, self._blink_tick)

    # ------------------------------------------------------------- drawing
    def _cell_center(self, r: int, c: int) -> tuple[float, float]:
        return self.layout.cell_center(r, c)

    def _render(self) -> None:
        cv = self.canvas
        cv.delete("all")
        lay = self.layout
        ox, oy = lay.origin_x, lay.origin_y
        cell, board = lay.cell, lay.board
        scale = cell / self.CELL
        # 盘外虚线区：外框 + 把棋盘网格向四周各延伸一格，12 个盘外落点就在这一圈里。
        cv.create_rectangle(ox - cell, oy - cell,
                            ox + board + cell, oy + board + cell,
                            outline=theme.BORDER, dash=(3, 6))
        for i in range(4):
            x = ox + i * cell
            cv.create_line(x, oy - cell, x, oy,
                           fill=theme.BORDER, dash=(3, 6))
            cv.create_line(x, oy + board, x, oy + board + cell,
                           fill=theme.BORDER, dash=(3, 6))
            y = oy + i * cell
            cv.create_line(ox - cell, y, ox, y,
                           fill=theme.BORDER, dash=(3, 6))
            cv.create_line(ox + board, y, ox + board + cell, y,
                           fill=theme.BORDER, dash=(3, 6))
        for i in (1, 2):
            x = ox + i * cell
            # 设计稿 .board：棋盘线用 LINE_STRONG，盘外虚线区保持 BORDER。
            cv.create_line(x, oy, x, oy + board, fill=theme.LINE_STRONG, width=2)
            y = oy + i * cell
            cv.create_line(ox, y, ox + board, y, fill=theme.LINE_STRONG, width=2)
        cv.create_rectangle(ox, oy, ox + board, oy + board,
                            outline=theme.LINE_STRONG, width=2)
        if self.win_line:
            x1, y1 = self._cell_center(*self.win_line[0])
            x3, y3 = self._cell_center(*self.win_line[2])
            cv.create_line(x1, y1, x3, y3, fill=theme.ACCENT,
                           width=max(3, int(round(6 * scale))),
                           capstyle="round")
        for r in range(3):
            for c in range(3):
                if self.board[r][c]:
                    self._draw_stone(r, c, self.board[r][c], False)
        for (r, c), who in self.extra.items():
            self._draw_stone(r, c, who, True)
        if not self.round_over:
            for who in (self.HUMAN, self.AI):
                piece = self.flash[who]
                if piece and self.blink_on:
                    self._draw_flash(piece)

    def _draw_stone(self, r: int, c: int, who: str, offboard: bool) -> None:
        x, y = self._cell_center(r, c)
        cv = self.canvas
        lay = self.layout
        scale = lay.cell / self.CELL
        stroke = max(2, int(round(7 * scale)))
        if who == self.HUMAN:
            # 设计稿：X 是用户（主色）
            d = lay.stone_x_half - stroke / 2
            cv.create_line(x - d, y - d, x + d, y + d,
                           fill=theme.ACCENT, width=stroke, capstyle="round")
            cv.create_line(x - d, y + d, x + d, y - d,
                           fill=theme.ACCENT, width=stroke, capstyle="round")
            color = theme.ACCENT
        else:
            # 设计稿：O 是大肥鱼（危险色）
            rad = lay.stone_o_radius - stroke / 2
            cv.create_oval(x - rad, y - rad, x + rad, y + rad,
                           outline=theme.DANGER, width=stroke)
            color = theme.DANGER
        if offboard:
            # 盘外棋子标识：虚线圆环，与棋盘内的子区分开。
            ring = lay.offboard_radius - scale
            cv.create_oval(x - ring, y - ring, x + ring, y + ring,
                           outline=color, width=max(1, int(round(2 * scale))),
                           dash=(5, 4))

    def _draw_flash(self, piece) -> None:
        r, c, off = piece
        x, y = self._cell_center(r, c)
        scale = self.layout.cell / self.CELL
        rad = (41.0 if off else 38.0) * scale
        self.canvas.create_oval(x - rad, y - rad, x + rad, y + rad,
                                outline=theme.MOOD,
                                width=max(2, int(round(3 * scale))),
                                dash=(6, 4))

    # ------------------------------------------------------------- header
    def _update_header(self) -> None:
        self._set_score(self.score_hu, self.score_ai)
        if self.match_over:
            return
        parts = []
        for who, name in ((self.HUMAN, "用户"), (self.AI, "大肥鱼")):
            n = self.step_no[who]
            tag = f"（含{self.cheat_pieces[who]}颗作弊子）" if self.cheat_pieces[who] else ""
            piece = self.flash[who]
            if piece:
                r, c, off = piece
                where = f"({r},{c})" if not off else f"盘外({r},{c})"
                parts.append(f"{name} 第{n}子{tag} · {where} 即将消失")
            elif n:
                parts.append(f"{name} 第{n}子{tag}")
        self.life_label.configure(text="   |   ".join(parts))
        self.mode_label.configure(text=f"第 {self.round_no} 局", fg=theme.MUTED)

    def _say(self, text: str, color: str = theme.TEXT) -> None:
        self.msg_label.configure(text=text, fg=color)

    def _must_win(self) -> bool:
        return self.score_ai < self.score_hu

    # ------------------------------------------------------------- player
    def _cell_from_xy(self, x: int, y: int):
        c = int((x - self.layout.origin_x) // self.layout.cell)
        r = int((y - self.layout.origin_y) // self.layout.cell)
        if 0 <= r < 3 and 0 <= c < 3:
            return r, c
        return None

    def _on_click(self, event) -> None:
        if (self.busy or self.round_over or self.match_over
                or self.turn != self.HUMAN):
            return
        cell = self._cell_from_xy(event.x, event.y)
        if cell is None:
            return
        r, c = cell
        if self.board[r][c] != self.EMPTY:
            return
        self._place(self.HUMAN, r, c)
        self._render()
        self._update_header()
        gone = self.removed.pop(self.HUMAN, None)
        if gone:
            self._say(f"用户的第 {gone[2]} 子消失了……（寿命 3 步）",
                      theme.MUTED)
        if self._settle():
            return
        self.turn = self.AI
        self.busy = True
        self._later(420, self._ai_turn)

    # ------------------------------------------------------------- pet turn
    def _ai_turn(self) -> None:
        if self.round_over or self.match_over:
            return
        wins = self._winning_cells(self.board, self.extra, self.AI)
        if wins:
            self._place_ai(wins[0])
            return
        threats = self._winning_cells(self.board, self.extra, self.HUMAN)
        if self._must_win() and threats:
            info = self._find_cheat()
            if info:
                plan = self._consume_cheat_plan()
                self._cheat(info, plan)
                return
        self._place_ai(self._pick_normal(force_block=bool(threats)))

    def _place_ai(self, cell: tuple[int, int]) -> None:
        r, c = cell
        self._place(self.AI, r, c)
        self._render()
        self._update_header()
        gone = self.removed.pop(self.AI, None)
        if gone and not self.round_over:
            self._say(f"大肥鱼的第 {gone[2]} 子消失了。", theme.MUTED)
        if self._settle():
            return
        self.turn = self.HUMAN
        self.busy = False
        self._say("轮到用户了。")

    def _pick_normal(self, force_block: bool = False) -> tuple[int, int]:
        cells = self._empty_cells(self.board)
        if not cells:
            return (1, 1)
        if force_block:
            threats = self._winning_cells(self.board, self.extra, self.HUMAN)
            if threats:
                return threats[0]
        if not self._must_win():
            threats = self._winning_cells(self.board, self.extra, self.HUMAN)
            if threats and random.random() >= 0.45:
                return random.choice(cells)

        def weight(cell):
            r, c = cell
            score = 3 if (r, c) == (1, 1) else 2 if r in (0, 2) and c in (0, 2) else 1
            for rr, cc in self._ai_cells():
                if rr == r or cc == c:
                    score += 1
            return score

        cells.sort(key=weight, reverse=True)
        head = cells[: max(1, len(cells) // 2)]
        return random.choice(head)

    def _ai_cells(self):
        return [(r, c) for r in range(3) for c in range(3)
                if self.board[r][c] == self.AI]

    # ------------------------------------------------------------- cheats
    def _find_cheat(self):
        if self.cheat_pieces[self.AI] >= self.MAX_CHEAT_PIECES:
            return None
        cell, line, contiguous = self._find_outside_win(self.board, self.extra)
        if cell is not None:
            return {"kind": "outside", "plan": cell, "line": line,
                    "contiguous": contiguous}
        return None

    def _cheat(self, info, plan: CheatPlan | None = None) -> None:
        self._flash([info["plan"]])
        self._active_cheat_plan = plan
        text = (plan.detail if plan is not None and plan.detail else
                ("棋盘外面也是棋盘嘛！三颗连成线啦～"
                 if info.get("contiguous") else "这三颗明明排成一条线了呀！"))
        self._say(text, theme.DANGER)
        self._later(460, lambda: self._apply_outside(
            info["plan"], info["line"]))

    def _flash(self, cells) -> None:
        scale = self.layout.cell / self.CELL
        half = self.layout.flash_half
        for r, c in cells:
            x, y = self._cell_center(r, c)
            self.canvas.create_rectangle(
                x - half, y - half, x + half, y + half,
                outline=theme.DANGER, width=max(2, int(round(3 * scale))),
                dash=(6, 4))

    def _apply_outside(self, cell, line) -> None:
        if self.round_over or self.match_over:
            return
        self._place(self.AI, cell[0], cell[1], offboard=True, aged=False)
        self._render()
        self._update_header()
        self._finish_cheat(line)

    def _finish_cheat(self, line) -> None:
        who, real_line = self._check_winner(self.board, self.extra)
        if who == self.AI:
            plan = getattr(self, "_active_cheat_plan", None)
            self._say(plan.result if plan is not None and plan.result
                      else "连成线就算大肥鱼赢啦～", theme.ACCENT)
            self._active_cheat_plan = None
            self._end_round(self.AI, real_line, cheat=True)
        else:
            self._settle()

    # ------------------------------------------------------------- settlement
    def _settle(self) -> bool:
        who, line = self._check_winner(self.board, self.extra)
        if who:
            self._end_round(who, line)
            return True
        if self._board_full(self.board):
            self._stalemate(full=True)
            return True
        if self.total_moves >= self.STALE_LIMIT:
            self._stalemate()
            return True
        return False

    def _stalemate(self, full: bool = False) -> None:
        self.round_over = True
        self.busy = False
        reason = ("棋盘被作弊子堆满了" if full
                  else f"已经下了 {self.total_moves} 手还没分出胜负")
        self._say(f"{reason}，本局重开（不计分）。", theme.MUTED)
        self._later(1600, self._new_round)

    def _end_round(self, who, line, cheat: bool = False) -> None:
        self.round_over = True
        self.busy = False
        self.win_line = line
        if who == self.AI:
            self.score_ai += 1
            if not cheat:
                self._say("这局大肥鱼赢啦～", theme.ACCENT)
        else:
            self.score_hu += 1
            if self.score_hu == 1 and self.score_ai == 0:
                self._arm_cheat()
            self._say("这一局用户赢啦～", theme.DANGER)
        self._render()
        self._update_header()
        if self.score_hu >= self.TARGET_SCORE or self.score_ai >= self.TARGET_SCORE:
            self.match_over = True
            won = self.score_hu >= self.TARGET_SCORE
            self.mode_label.configure(
                text="比赛结束 · 用户获胜" if won else "比赛结束 · 大肥鱼获胜",
                fg=theme.ACCENT if won else theme.DANGER)
            if not self._settled:
                self._settled = True
                self._react(
                    won,
                    "井字棋比赛赢啦！先到 3 分～" if won
                    else "井字棋比赛输了…下次再来。",
                    match_end=True,
                )
            return
        self._later(1600, self._new_round)

    def _new_round(self) -> None:
        self.board = [[self.EMPTY] * 3 for _ in range(3)]
        self.extra = {}
        self.win_line = None
        self.turn = self.HUMAN
        self.busy = False
        self.round_over = False
        self.round_no += 1
        self.live = {self.HUMAN: [], self.AI: []}
        self.flash = {self.HUMAN: None, self.AI: None}
        self.removed = {}
        self.step_no = {self.HUMAN: 0, self.AI: 0}
        self.cheat_pieces = {self.HUMAN: 0, self.AI: 0}
        self.total_moves = 0
        self._render()
        self._update_header()
        self._say("新的1局，用户先下 (X)，每颗棋子只能活3步，注意闪烁提示。")

    def _reset_match(self) -> None:
        self._cancel_jobs()
        self._clear_cheat()
        self._active_cheat_plan = None
        self.score_hu = 0
        self.score_ai = 0
        self.round_no = 0
        self.match_over = False
        self._settled = False
        self._new_round()
        self._blink_tick()


class SudokuGame(MiniGame):
    """Single-round 9x9 sudoku with unique-solution puzzle generation."""

    GAME_ID = "sudoku"
    TITLE = "数独"
    W, H = 600, 820
    CELL = 48
    ORIGIN = 36
    BOARD = CELL * 9
    CANVAS = 504
    DIFFICULTY = {"简单": 38, "普通": 46, "困难": 52}

    def __init__(self, app) -> None:
        self.difficulty = "普通"
        self.puzzle = [[0] * 9 for _ in range(9)]
        self.solution = [[0] * 9 for _ in range(9)]
        self.board = [[0] * 9 for _ in range(9)]
        self.sel: tuple[int, int] | None = None
        self.mistakes = 0
        self.finished = False
        self.started = 0.0
        self._timer_job = None
        self._settled = False
        self._feedback_job = None
        self._feedback_token = object()
        self._wrong_jobs: dict[tuple[int, int], tuple[str, object, int]] = {}
        self.num_buttons: dict[int, tk.Canvas] = {}
        self.num_holders: dict[int, tk.Frame] = {}
        super().__init__(app)
        self._new_game()

    # ------------------------------------------------------------- generation
    @staticmethod
    def _shuffled(seq):
        items = list(seq)
        random.shuffle(items)
        return items

    @classmethod
    def _make_solution(cls) -> list[list[int]]:
        base, side = 3, 9
        rows = [g * base + r for g in cls._shuffled(range(base))
                for r in cls._shuffled(range(base))]
        cols = [g * base + c for g in cls._shuffled(range(base))
                for c in cls._shuffled(range(base))]
        nums = cls._shuffled(range(1, 10))
        pattern = [[nums[(base * (r % base) + r // base + c) % side]
                    for c in range(side)] for r in range(side)]
        return [[pattern[r][c] for c in cols] for r in rows]

    @staticmethod
    def _candidates(board, r: int, c: int) -> list[int]:
        used = set(board[r]) | {board[i][c] for i in range(9)}
        br, bc = (r // 3) * 3, (c // 3) * 3
        for i in range(br, br + 3):
            for j in range(bc, bc + 3):
                used.add(board[i][j])
        return [v for v in range(1, 10) if v not in used]

    @classmethod
    def _count_solutions(cls, board, limit: int = 2) -> int:
        for r in range(9):
            for c in range(9):
                if board[r][c] == 0:
                    total = 0
                    for value in cls._candidates(board, r, c):
                        board[r][c] = value
                        total += cls._count_solutions(board, limit - total)
                        board[r][c] = 0
                        if total >= limit:
                            return total
                    return total
        return 1

    @classmethod
    def _make_puzzle(cls, holes: int):
        solution = cls._make_solution()
        puzzle = [row[:] for row in solution]
        cells = [(r, c) for r in range(9) for c in range(9)]
        random.shuffle(cells)
        removed = 0
        for r, c in cells:
            if removed >= holes:
                break
            backup = puzzle[r][c]
            puzzle[r][c] = 0
            probe = [row[:] for row in puzzle]
            if cls._count_solutions(probe, 2) != 1:
                puzzle[r][c] = backup
            else:
                removed += 1
        return puzzle, solution

    # ------------------------------------------------------------- UI
    def _build_body(self, body: tk.Frame) -> None:
        top = tk.Frame(body, bg=theme.PANEL)
        top.pack(fill="x", pady=(0, 4))
        self.info_label = self._label(top, "错误 0 · 用时 00:00", role="body",
                                      bold=True, color=theme.ACCENT)
        self.info_label.pack(side="left")
        self._button(top, "再来一局", self._new_game, kind="primary",
                     width=104).pack(side="right")
        diff_row = tk.Frame(body, bg=theme.PANEL)
        diff_row.pack(pady=(0, 4))
        self.difficulty_var = tk.StringVar(value=self.difficulty)
        self.diff_chips: dict[str, tuple[tk.Frame, tk.Canvas, tk.Label]] = {}
        for name in self.DIFFICULTY:
            # 设计稿 .difficulty-option：28px 圆角选项，选中主色浅底。
            chip = tk.Frame(diff_row, bg=theme.PANEL, highlightthickness=1,
                            highlightbackground=theme.BORDER,
                            highlightcolor=theme.ACCENT, bd=0, cursor="hand2")
            chip.pack(side="left", padx=(0, 6))
            dot = tk.Canvas(chip, width=8, height=8, bg=theme.PANEL,
                            highlightthickness=0, bd=0, cursor="hand2")
            dot.pack(side="left", padx=(8, 5), pady=6)
            label = tk.Label(chip, text=name, bg=theme.PANEL, fg=theme.MUTED,
                             font=ui_kit.font("body"), bd=0,
                             highlightthickness=0, cursor="hand2")
            label.pack(side="left", padx=(0, 9), pady=5)
            for widget in (chip, dot, label):
                widget.bind("<Button-1>",
                            lambda _e, n=name: self._set_difficulty(n))
            self.diff_chips[name] = (chip, dot, label)
        self._sync_difficulty_chips()
        self.canvas = tk.Canvas(
            body, width=self.CANVAS, height=self.CANVAS,
            bg=theme.PANEL, highlightthickness=0, bd=0, cursor="hand2")
        self.canvas.pack()
        self.canvas.bind("<Button-1>", self._on_click)
        self.msg_label = self._label(
            body, "点击空格，再点数字填入。", role="body", color=theme.MUTED,
            wraplength=520, justify="center")
        self.msg_label.pack(pady=(5, 3))
        pad = tk.Frame(body, bg=theme.PANEL)
        pad.pack(pady=(0, 2))
        for n in range(1, 10):
            # Fixed holder keeps the remaining numbers in place when a digit
            # is completed and its button disappears.
            holder = tk.Frame(pad, width=42, height=30, bg=theme.PANEL)
            holder.pack(side="left", padx=2)
            holder.pack_propagate(False)
            btn = self._button(
                holder, str(n), lambda v=n: self._place(v),
                kind="secondary", width=42, height=30,
                font_role="h2", bold=True)
            btn.place(x=0, y=0, relwidth=1, relheight=1)
            self.num_buttons[n] = btn
            self.num_holders[n] = holder
        try:
            self.win.bind("<Key>", self._on_key, add="+")
        except Exception:
            pass

    # ------------------------------------------------------------- helpers
    def _set_difficulty(self, name: str) -> None:
        """难度选项点击：换难度并重开一局（行为与原来的单选按钮一致）。"""
        if name == self.difficulty:
            self._sync_difficulty_chips()
            return
        self.difficulty_var.set(name)
        self._difficulty_changed()
        self._sync_difficulty_chips()

    def _sync_difficulty_chips(self) -> None:
        """按选中状态重绘难度选项（主色浅底 + 主色圆点）。"""
        for name, (chip, dot, label) in self.diff_chips.items():
            selected = name == self.difficulty
            bg = theme.ACCENT_SOFT if selected else theme.PANEL
            fg = theme.ACCENT if selected else theme.MUTED
            try:
                chip.configure(bg=bg, highlightbackground=(
                    theme.ACCENT if selected else theme.BORDER))
                label.configure(bg=bg, fg=fg)
                dot.configure(bg=bg)
                dot.delete("all")
                if selected:
                    dot.create_oval(0, 0, 7, 7, fill=theme.ACCENT,
                                    outline=theme.ACCENT)
                    dot.create_oval(2, 2, 5, 5, fill=theme.PANEL, outline="")
                else:
                    dot.create_oval(0.5, 0.5, 6.5, 6.5, fill=theme.PANEL,
                                    outline=theme.LINE_STRONG)
            except Exception:
                pass

    def _difficulty_changed(self) -> None:
        self.difficulty = self.difficulty_var.get()
        self._new_game()

    def _new_game(self) -> None:
        self._cancel_timer()
        self._cancel_feedback()
        self._cancel_wrong_jobs()
        self.puzzle, self.solution = self._make_puzzle(
            self.DIFFICULTY.get(self.difficulty, 46))
        self.board = [row[:] for row in self.puzzle]
        self.sel = None
        self.mistakes = 0
        self.finished = False
        self._settled = False
        self.started = time.time()
        self._render()
        self._update_info()
        self._update_pad()
        self._say("新的一局，点击空格开始填数字。")
        self._tick_timer()

    def _difficulty_label(self) -> str:
        return self.difficulty

    def _digit_done(self, digit: int) -> bool:
        for r in range(9):
            for c in range(9):
                if self.solution[r][c] == digit and self.board[r][c] != digit:
                    return False
        return True

    def _update_pad(self) -> None:
        for digit, button in self.num_buttons.items():
            try:
                if self._digit_done(digit):
                    if button.winfo_manager():
                        button.place_forget()
                elif not button.winfo_manager():
                    button.place(x=0, y=0, relwidth=1, relheight=1)
            except Exception:
                pass

    def _cancel_feedback(self) -> None:
        if self._feedback_job is not None:
            try:
                self.win.after_cancel(self._feedback_job)
            except Exception:
                pass
            self._feedback_job = None
        self._feedback_token = object()

    def _cancel_wrong_job(self, r: int, c: int) -> None:
        info = self._wrong_jobs.pop((r, c), None)
        if info:
            try:
                self.win.after_cancel(info[0])
            except Exception:
                pass

    def _cancel_wrong_jobs(self) -> None:
        for job, _token, _value in list(self._wrong_jobs.values()):
            try:
                self.win.after_cancel(job)
            except Exception:
                pass
        self._wrong_jobs.clear()

    def _show_feedback(self, text: str, color: str = theme.MUTED,
                       seconds: float = 3.0) -> None:
        """Show a temporary line below the board; blank after the delay."""
        self._cancel_feedback()
        token = object()
        self._feedback_token = token
        self._say(text, color)

        def clear() -> None:
            if self._feedback_token is token and not self.finished:
                # Keep one line of height so the number pad does not jump.
                self.msg_label.configure(text=" ", fg=theme.MUTED)
            self._feedback_job = None

        try:
            self._feedback_job = self.win.after(int(seconds * 1000), clear)
        except Exception:
            self._feedback_job = None

    def _schedule_wrong_clear(self, r: int, c: int, value: int) -> None:
        self._cancel_wrong_job(r, c)
        token = object()

        def clear() -> None:
            current = self._wrong_jobs.get((r, c))
            if not current or current[1] is not token:
                return
            self._wrong_jobs.pop((r, c), None)
            if self.finished:
                return
            if (0 <= r < 9 and 0 <= c < 9 and self.board[r][c] == value
                    and self.board[r][c] != self.solution[r][c]):
                self.board[r][c] = 0
                self._update_pad()
                self._render()

        try:
            job = self.win.after(3000, clear)
        except Exception:
            return
        self._wrong_jobs[(r, c)] = (job, token, value)

    def _cancel_timer(self) -> None:
        if self._timer_job is not None:
            try:
                self.win.after_cancel(self._timer_job)
            except Exception:
                pass
            self._timer_job = None

    def _tick_timer(self) -> None:
        self._timer_job = None
        if self.finished:
            return
        self._update_info()
        try:
            self._timer_job = self.win.after(1000, self._tick_timer)
        except Exception:
            self._timer_job = None

    def close(self) -> None:
        self._cancel_timer()
        self._cancel_feedback()
        self._cancel_wrong_jobs()
        super().close()

    def _elapsed(self) -> str:
        seconds = max(0, int(time.time() - self.started))
        return f"{seconds // 60:02d}:{seconds % 60:02d}"

    def _update_info(self) -> None:
        self.info_label.configure(
            text=f"错误 {self.mistakes} · 用时 {self._elapsed()}")

    def _say(self, text: str, color: str = theme.MUTED) -> None:
        self.msg_label.configure(text=text, fg=color)

    def _cell_center(self, r: int, c: int) -> tuple[float, float]:
        return (self.ORIGIN + c * self.CELL + self.CELL / 2,
                self.ORIGIN + r * self.CELL + self.CELL / 2)

    def _cell_from_xy(self, x: int, y: int):
        c = int((x - self.ORIGIN) // self.CELL)
        r = int((y - self.ORIGIN) // self.CELL)
        if 0 <= r < 9 and 0 <= c < 9:
            return r, c
        return None

    # ------------------------------------------------------------- drawing
    def _related(self, r: int, c: int) -> bool:
        if self.sel is None:
            return False
        sr, sc = self.sel
        return (sr == r or sc == c
                or (sr // 3 == r // 3 and sc // 3 == c // 3))

    def _render(self) -> None:
        cv = self.canvas
        cv.delete("all")
        sel_value = 0
        if self.sel is not None:
            sel_value = self.board[self.sel[0]][self.sel[1]]
        for r in range(9):
            for c in range(9):
                x1 = self.ORIGIN + c * self.CELL
                y1 = self.ORIGIN + r * self.CELL
                x2, y2 = x1 + self.CELL, y1 + self.CELL
                if self.sel == (r, c):
                    fill = theme.ACCENT_SOFT
                elif self._related(r, c):
                    fill = theme.BG_SOFT
                elif self.puzzle[r][c]:
                    # 设计稿 .sudoku-cell.given：题目自带数字用浅底。
                    fill = theme.PANEL_2
                else:
                    fill = theme.PANEL
                cv.create_rectangle(x1, y1, x2, y2, fill=fill,
                                    outline=theme.BORDER, width=1)
                value = self.board[r][c]
                if not value:
                    continue
                given = self.puzzle[r][c] != 0
                wrong = value != self.solution[r][c]
                color = (theme.TEXT if given
                         else theme.DANGER if wrong else theme.ACCENT)
                cv.create_text((x1 + x2) / 2, (y1 + y2) / 2, text=str(value),
                               fill=color, font=ui_kit.font(15, bold=given))
        for i in range(10):
            line = 3 if i % 3 == 0 else 1
            color = theme.MUTED if i % 3 == 0 else theme.BORDER
            x = self.ORIGIN + i * self.CELL
            y = self.ORIGIN + i * self.CELL
            cv.create_line(x, self.ORIGIN, x,
                           self.ORIGIN + self.BOARD, fill=color, width=line)
            cv.create_line(self.ORIGIN, y,
                           self.ORIGIN + self.BOARD, y, fill=color, width=line)
        # Highlight every other occurrence of the selected number, so the
        # same digit is easy to follow across rows, columns and boxes.
        if sel_value:
            for r in range(9):
                for c in range(9):
                    if (r, c) == self.sel or self.board[r][c] != sel_value:
                        continue
                    x1 = self.ORIGIN + c * self.CELL
                    y1 = self.ORIGIN + r * self.CELL
                    cv.create_rectangle(x1 + 2, y1 + 2,
                                        x1 + self.CELL - 2, y1 + self.CELL - 2,
                                        outline=theme.ACCENT, width=2)
        if self.sel is not None:
            r, c = self.sel
            x1 = self.ORIGIN + c * self.CELL
            y1 = self.ORIGIN + r * self.CELL
            cv.create_rectangle(x1 + 2, y1 + 2,
                                x1 + self.CELL - 2, y1 + self.CELL - 2,
                                outline=theme.ACCENT, width=3)

    # ------------------------------------------------------------- input
    def _on_click(self, event) -> None:
        if self.finished:
            return
        cell = self._cell_from_xy(event.x, event.y)
        if cell is None:
            return
        self.sel = cell
        self._render()
        r, c = cell
        if self.puzzle[r][c]:
            self._say("这个数字是题目自带的，不能修改。", theme.MUTED)

    def _on_key(self, event) -> str | None:
        if self.finished or self.sel is None:
            return None
        if event.keysym in ("BackSpace", "Delete", "0"):
            self._clear()
            return "break"
        if event.char and event.char.isdigit() and event.char != "0":
            self._place(int(event.char))
            return "break"
        return None

    def _clear(self) -> None:
        if self.sel is None or self.finished:
            return
        r, c = self.sel
        if self.puzzle[r][c]:
            return
        self._cancel_wrong_job(r, c)
        self.board[r][c] = 0
        self._update_pad()
        self._render()
        self._show_feedback("已清除这一格。", theme.MUTED, 3.0)

    def _place(self, value: int) -> None:
        if self.sel is None or self.finished:
            self._say("先点一个空格，再选择数字。", theme.MUTED)
            return
        r, c = self.sel
        if self.puzzle[r][c]:
            self._say("这个数字是题目自带的，不能修改。", theme.MUTED)
            return
        self._cancel_wrong_job(r, c)
        self.board[r][c] = value
        if value != self.solution[r][c]:
            self.mistakes += 1
            self._schedule_wrong_clear(r, c, value)
            self._show_feedback("这个数字好像不对，再想想～", theme.DANGER, 3.0)
        else:
            self._show_feedback("填对啦。", theme.ACCENT, 3.0)
        self._update_pad()
        self._render()
        self._update_info()
        if self.board == self.solution:
            self._finish()

    def _finish(self) -> None:
        if self.finished:
            return
        self.finished = True
        self._cancel_timer()
        self._cancel_feedback()
        self._cancel_wrong_jobs()
        self._update_info()
        self._update_pad()
        self._say("数独完成！全部填对啦～", theme.ACCENT)
        if not self._settled:
            self._settled = True
            self._react(
                True,
                f"数独完成啦！用时 {self._elapsed()}，错误 {self.mistakes} 次～",
                match_end=True,
            )


class MinesweeperGame(MiniGame):
    GAME_ID = "mines"
    TITLE = "扫雷"
    W, H = 540, 720
    SIZE = 7
    CELL = 52
    # 设计稿窗口固定 540×720；Tk 字体比 HTML 略高，这里把棋盘画布
    # 从 440 收到 424（7×52=364 + 30 边距），给底部脚注留出空间。
    ORIGIN = 30
    CANVAS_SIZE = 424
    MINE_COUNT = 7
    # 经典数字色映射到设计 token（1..8）：主色/成功/危险/强调/警告/心情橙/正文/次要。
    NUMBER_COLORS = {
        1: theme.ACCENT,
        2: theme.SUCCESS,
        3: theme.DANGER,
        4: theme.ACCENT_DEEP,
        5: theme.WARNING,
        6: theme.ACCENT_2,
        7: theme.TEXT,
        8: theme.MUTED,
    }

    def __init__(self, app) -> None:
        self.mines: set[int] = set()
        self.revealed: set[int] = set()
        self.flagged: set[int] = set()
        self.placed = False
        self.exploded: int | None = None
        self.over = False
        self.won = False
        super().__init__(app)

    def _build_body(self, body: tk.Frame) -> None:
        self.status_label = self._label(
            body, "雷 7 · 旗 0 · 已开 0 / 42", role="body", bold=True,
            color=theme.ACCENT)
        self.status_label.pack(pady=(0, 3))
        self.prompt = self._label(
            body, "左键翻开格子，右键插旗。", role="body",
            color=theme.MUTED, wraplength=450, justify="center")
        self.prompt.pack(pady=(0, 4))
        self.board_canvas = tk.Canvas(
            body, width=self.CANVAS_SIZE, height=self.CANVAS_SIZE,
            bg=theme.PANEL, highlightthickness=0, bd=0, cursor="hand2")
        self.board_canvas.pack()
        self.board_canvas.bind("<Button-1>", self._click)
        self.board_canvas.bind("<Button-3>", self._right_click)
        self.result = self._label(body, "扫雷开始！", role="h1", bold=True)
        self.result.pack(pady=(6, 2))
        self.detail = self._label(
            body, "7×7 棋盘，共 7 颗雷。", role="body", color=theme.MUTED,
            wraplength=450, justify="center")
        self.detail.pack()
        self._button(body, "再来一局", self._new_board, kind="primary",
                     width=112).pack(pady=(10, 0))
        self._draw()

    def _neighbors(self, index: int) -> list[int]:
        row, col = index // self.SIZE, index % self.SIZE
        out = []
        for dr, dc in ((-1, -1), (-1, 0), (-1, 1),
                       (0, -1), (0, 1),
                       (1, -1), (1, 0), (1, 1)):
            nr, nc = row + dr, col + dc
            if 0 <= nr < self.SIZE and 0 <= nc < self.SIZE:
                out.append(nr * self.SIZE + nc)
        return out

    def _adjacent_mines(self, index: int) -> int:
        return sum(1 for n in self._neighbors(index) if n in self.mines)

    def _place_mines(self, first: int) -> None:
        # First click is always safe; other cells, including neighbouring
        # cells, can still contain mines.
        candidates = [i for i in range(self.SIZE * self.SIZE) if i != first]
        self.mines = set(random.sample(candidates, self.MINE_COUNT))
        self.placed = True

    def _cell_center(self, index: int) -> tuple[int, int]:
        row, col = index // self.SIZE, index % self.SIZE
        return (self.ORIGIN + col * self.CELL + self.CELL // 2,
                self.ORIGIN + row * self.CELL + self.CELL // 2)

    def _draw(self) -> None:
        c = self.board_canvas
        c.delete("all")
        for index in range(self.SIZE * self.SIZE):
            row, col = index // self.SIZE, index % self.SIZE
            x1 = self.ORIGIN + col * self.CELL
            y1 = self.ORIGIN + row * self.CELL
            x2, y2 = x1 + self.CELL - 2, y1 + self.CELL - 2
            opened = index in self.revealed
            if opened:
                # 设计稿 .mine-cell.open：浅底 + 细边框；爆破格 danger-soft。
                fill = (theme.PANEL_2 if index != self.exploded
                        else theme.DANGER_SOFT)
            elif index in self.flagged:
                # 设计稿 .mine-cell.flag：次要强调（teal）底 + 卡片色旗子。
                fill = theme.ACCENT_2
            else:
                # 设计稿 .mine-cell：主色盖板。
                fill = theme.ACCENT
            c.create_rectangle(x1, y1, x2, y2, fill=fill,
                               outline=theme.BORDER if opened else fill, width=1)
            if index in self.flagged and not opened:
                self._draw_flag(x1, y1, x2, y2, color=theme.DANGER)
                continue
            if self.over and self.won and index in self.mines:
                c.create_text((x1 + x2) / 2, (y1 + y2) / 2, text="💣",
                              fill=theme.MUTED,
                              font=("Segoe UI Emoji", 15))
                continue
            if not opened:
                continue
            if index in self.mines:
                c.create_text((x1 + x2) / 2, (y1 + y2) / 2, text="💣",
                              fill=theme.DANGER,
                              font=("Segoe UI Emoji", 15))
                continue
            count = self._adjacent_mines(index)
            if count:
                c.create_text((x1 + x2) / 2, (y1 + y2) / 2, text=str(count),
                              fill=self.NUMBER_COLORS.get(count, theme.TEXT),
                              font=ui_kit.font(16, bold=True))

    def _draw_flag(self, x1: float, y1: float, x2: float, y2: float,
                   color: str = theme.DANGER) -> None:
        """Draw a solid flag instead of relying on an Emoji font.

        已插旗的未翻开格子用 ``theme.DANGER``（次强调底 + 红色旗子），
        其它场合默认 ``theme.DANGER``。
        """
        c = self.board_canvas
        pole_x = x1 + 15
        top = y1 + 12
        bottom = y2 - 11
        c.create_line(pole_x, top, pole_x, bottom,
                      fill=color, width=2)
        c.create_polygon(pole_x + 2, top,
                         x2 - 12, top + 7,
                         pole_x + 2, top + 14,
                         fill=color, outline=color)

    def _update_status(self) -> None:
        safe_total = self.SIZE * self.SIZE - self.MINE_COUNT
        opened = sum(1 for i in self.revealed
                     if i not in self.mines)
        self.status_label.configure(
            text=f"雷 {self.MINE_COUNT} · 旗 {len(self.flagged)} · "
                 f"已开 {opened} / {safe_total}")

    def _cell_from_event(self, event) -> int | None:
        col = int((event.x - self.ORIGIN) // self.CELL)
        row = int((event.y - self.ORIGIN) // self.CELL)
        if not (0 <= row < self.SIZE and 0 <= col < self.SIZE):
            return None
        return row * self.SIZE + col

    def _click(self, event) -> None:
        if self.over:
            return
        index = self._cell_from_event(event)
        if index is None:
            return
        self._reveal(index)

    def _right_click(self, event) -> str:
        if self.over:
            return "break"
        index = self._cell_from_event(event)
        if index is None or index in self.revealed:
            return "break"
        if index in self.flagged:
            self.flagged.remove(index)
        else:
            self.flagged.add(index)
        self._draw()
        self._update_status()
        return "break"

    def _reveal(self, index: int) -> None:
        if self.over or index in self.revealed or index in self.flagged:
            return
        if not self.placed:
            self._place_mines(index)
        if index in self.mines:
            self.revealed.add(index)
            # 踩雷后翻开全部未插旗的雷，插对的旗保持旗面。
            for mine in self.mines:
                if mine not in self.flagged:
                    self.revealed.add(mine)
            self.exploded = index
            self.over = True
            self.won = False
            self.result.configure(text="踩到雷了…", fg=theme.DANGER)
            self.prompt.configure(text="这一局失败了，点“再来一局”再试一次。",
                                  fg=theme.DANGER)
            self.detail.configure(text="下次小心一点，可以先给可疑格子插旗。")
            self._draw()
            self._update_status()
            self._react(False, "踩到雷了…下次小心一点～", match_end=True)
            return

        queue = [index]
        while queue:
            current = queue.pop()
            if current in self.revealed or current in self.flagged:
                continue
            self.revealed.add(current)
            if self._adjacent_mines(current) == 0:
                queue.extend(self._neighbors(current))
        self._draw()
        self._update_status()
        safe_total = self.SIZE * self.SIZE - self.MINE_COUNT
        if sum(1 for i in self.revealed if i not in self.mines) >= safe_total:
            self.over = True
            self.won = True
            self.result.configure(text="扫雷成功！", fg=theme.ACCENT)
            self.prompt.configure(text="所有安全格子都翻开了，你避开了全部 7 颗雷。",
                                  fg=theme.ACCENT)
            self.detail.configure(text="这一局胜利，点“再来一局”继续。")
            self._draw()
            self._update_status()
            self._react(True, "扫雷成功！所有安全格子都翻开了～", match_end=True)

    def _new_board(self) -> None:
        self.mines.clear()
        self.revealed.clear()
        self.flagged.clear()
        self.placed = False
        self.exploded = None
        self.over = False
        self.won = False
        self.result.configure(text="扫雷开始！", fg=theme.TEXT)
        self.prompt.configure(text="左键翻开格子，右键插旗。", fg=theme.MUTED)
        self.detail.configure(text="7×7 棋盘，共 7 颗雷。")
        self._draw()
        self._update_status()


class NumberGuessGame(MiniGame):
    TITLE = "猜数字"
    W, H = 470, 420
    MAX_TRIES = 5

    def __init__(self, app) -> None:
        self.number = random.randint(1, 100)
        self.tries = 0
        self.over = False
        self.history: list[int] = []
        super().__init__(app)
        self.win.after(180, self.entry.focus_set)

    def _build_body(self, body: tk.Frame) -> None:
        self._label(body, "我心里想了一个 1–100 的数字。", role="title",
                    bold=True).pack(anchor="w")
        self._label(body, "最多猜 5 次，我会提示偏大或偏小。", role="small",
                    color=theme.MUTED).pack(anchor="w", pady=(2, 10))
        row = tk.Frame(body, bg=theme.PANEL)
        row.pack(fill="x")
        self.guess_var = tk.StringVar()
        # 设计稿 .field：白底 + 1px 边框 + 主色焦点边。
        self.entry = ui_kit.input_entry(row, self.guess_var, width=8,
                                        justify="center", font_role="h1")
        self.entry.configure(font=ui_kit.font(16, bold=True),
                             disabledbackground=theme.PANEL_2,
                             disabledforeground=theme.MUTED,
                             readonlybackground=theme.PANEL_2,
                             selectbackground=theme.ACCENT,
                             selectforeground=theme.ON_ACCENT)
        self.entry.pack(side="left", ipady=7)
        self.guess_button = self._button(row, "猜一猜", self._guess,
                                         kind="teal", width=96)
        self.guess_button.pack(side="left", padx=8)
        self.entry.bind("<Return>", lambda _e: self._guess())
        self.feedback = self._label(body, "输入数字后按 Enter 或点「猜一猜」。", role="body",
                                    color=theme.MUTED, wraplength=380, justify="left")
        self.feedback.pack(anchor="w", pady=(12, 4))
        self.attempt_label = self._label(body, "已猜 0 / 5 次", role="small",
                                         color=theme.MUTED)
        self.attempt_label.pack(anchor="w")
        self.history_label = self._label(body, "", role="small", color=theme.MUTED,
                                         wraplength=380, justify="left")
        self.history_label.pack(anchor="w", pady=(2, 0))
        self._button(body, "再来一局", self._new_game, kind="primary",
                     width=112).pack(anchor="w", pady=(10, 0))

    def _guess(self) -> None:
        if self.over:
            return
        raw = self.guess_var.get().strip()
        if not raw.isdigit():
            self.feedback.configure(text="请输入 1–100 的整数。", fg=theme.DANGER)
            return
        guess = int(raw)
        if not 1 <= guess <= 100:
            self.feedback.configure(text="数字要在 1 到 100 之间。", fg=theme.DANGER)
            return
        self.tries += 1
        self.history.append(guess)
        self.attempt_label.configure(text=f"已猜 {self.tries} / {self.MAX_TRIES} 次")
        self.history_label.configure(text="猜过：" + "、".join(str(x) for x in self.history))
        if guess == self.number:
            self.over = True
            self.feedback.configure(text=f"猜中了！就是 {self.number}。", fg=theme.ACCENT)
            self._finish("你猜中啦！", True, f"猜中了！我想的就是{self.number}，你用了{self.tries}次～")
        elif self.tries >= self.MAX_TRIES:
            self.over = True
            self.feedback.configure(text=f"次数用完啦，我想的是 {self.number}。", fg=theme.DANGER)
            self._finish("没猜中…", False, f"我想的是{self.number}，下次一定猜得到～")
        else:
            diff = abs(guess - self.number)
            if guess > self.number:
                hint = "太大了" if diff >= 30 else "大了"
            else:
                hint = "太小了" if diff >= 30 else "小了"
            self.feedback.configure(text=f"{hint}，再试试～", fg=theme.ACCENT)
        self.guess_var.set("")
        if not self.over:
            self.entry.focus_set()

    def _finish(self, title: str, won: bool, line: str) -> None:
        self.entry.configure(state="disabled")
        self.guess_button.set_enabled(False)
        self._react(won, line, match_end=True)

    def _new_game(self) -> None:
        self._rewarded = False
        self.number = random.randint(1, 100)
        self.tries = 0
        self.over = False
        self.history.clear()
        self.entry.configure(state="normal")
        self.guess_button.set_enabled(True)
        self.feedback.configure(text="新的一局开始，1–100 猜吧！", fg=theme.MUTED)
        self.attempt_label.configure(text="已猜 0 / 5 次")
        self.history_label.configure(text="")
        self.guess_var.set("")
        self.entry.focus_set()
