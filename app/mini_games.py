"""Two small, randomly chosen games launched from the Play action."""
from __future__ import annotations

import random
import time
import tkinter as tk
from dataclasses import dataclass
from typing import Callable

from . import theme
from .paths import APP_NAME, icon_path
from .theme_light import LightTheme

# Layout and game logic are unchanged; only the palette is swapped.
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
    invitation: str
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
        invitation="大肥鱼撒娇：再陪人家玩一次嘛～",
        reveal="大的胜过小的",
        result="我赢了！",
        detail="和我出的一样，但我的更大所以我赢！",
    )


def _dice_cheat_hook(ctx: CheatContext) -> CheatPlan | None:
    if ctx.you_score != 1 or ctx.pet_score != 0:
        return None
    return CheatPlan(
        game="dice",
        pet_move=9,
        invitation="大肥鱼撒娇：再掷一次嘛～这次我会努力的！",
        reveal="你也没说不能掷9点骰子",
        result="我赢了！",
        detail="我的是 9 点所以我赢了！",
    )


_TTT_CHEAT_VARIANT = 0


def _ttt_cheat_hook(ctx: CheatContext) -> CheatPlan | None:
    global _TTT_CHEAT_VARIANT
    if ctx.you_score != 1 or ctx.pet_score != 0:
        return None
    variant = _TTT_CHEAT_VARIANT % 2
    _TTT_CHEAT_VARIANT += 1
    if variant == 0:
        return CheatPlan(
            game="ttt",
            pet_move="double_drop",
            invitation="大肥鱼撒娇：这局我会认真下的～",
            reveal="手滑多下了两子",
            result="我赢了！",
            detail="哎呀手滑了，都落子了那我赢了！",
        )
    return CheatPlan(
        game="ttt",
        pet_move="offboard",
        invitation="大肥鱼撒娇：这局我会认真下的～",
        reveal="棋盘外也能连成线",
        result="我赢了！",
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
        self._rewarded = False
        self._pending_cheat: CheatPlan | None = None
        self.win = tk.Toplevel(app.root)
        self.win.title(f"{self.TITLE} · {APP_NAME}")
        self.win.configure(bg=theme.BG)
        self.win.geometry(f"{self.W}x{self.H}")
        self.win.resizable(False, False)
        self.win.withdraw()
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.win.bind("<Escape>", lambda _e: self.close())
        self._build()
        self._center()
        self.win.deiconify()
        self.win.after(80, self._activate)

    def _build(self) -> None:
        outer = tk.Frame(self.win, bg=theme.BG, padx=18, pady=14)
        outer.pack(fill="both", expand=True)
        tk.Label(outer, text=self.TITLE, bg=theme.BG, fg=theme.TEXT,
                 font=theme.font(17, bold=True), anchor="w").pack(fill="x")
        tk.Label(outer, text="和 大肥鱼 玩个小游戏，赢了会开心哦～", bg=theme.BG,
                 fg=theme.MUTED, font=theme.font(8), anchor="w").pack(fill="x", pady=(2, 10))
        self.body = tk.Frame(outer, bg=theme.PANEL, padx=18, pady=14)
        self.body.pack(fill="both", expand=True)
        self._build_body(self.body)
        tk.Label(outer, text="Esc 关闭 · 结果会影响心情", bg=theme.BG,
                 fg=theme.MUTED, font=theme.font(7), anchor="w").pack(fill="x", pady=(8, 0))

    def _build_body(self, body: tk.Frame) -> None:
        raise NotImplementedError

    def _label(self, parent, text: str, size: int = 9, bold: bool = False,
               color: str = theme.TEXT, **kwargs) -> tk.Label:
        return tk.Label(parent, text=text, bg=theme.PANEL, fg=color,
                        font=theme.font(size, bold=bold), **kwargs)

    def _button(self, parent, text: str, command, accent: bool = False, width: int = 10) -> tk.Button:
        return tk.Button(
            parent, text=text, command=command, width=width,
            bg=theme.ACCENT if accent else theme.PANEL_2,
            fg="#FFFFFF" if accent else theme.TEXT,
            activebackground=theme.ACCENT_DEEP if accent else theme.PANEL,
            activeforeground="#FFFFFF" if accent else theme.TEXT,
            relief="flat", bd=0, font=theme.font(9, bold=accent),
            cursor="hand2", padx=6, pady=7,
        )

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
            from .win32_api import apply_dark_titlebar, force_foreground
            self.win.update_idletasks()
            apply_dark_titlebar(self.win.winfo_id())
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

    def __init__(self, app) -> None:
        self.you_score = 0
        self.pet_score = 0
        self.phase = "play"  # play | over
        super().__init__(app)

    def _build_body(self, body: tk.Frame) -> None:
        self.score_label = self._label(body, "你  0  :  0  我", size=12, bold=True,
                                       color=theme.ACCENT)
        self.score_label.pack(pady=(0, 4))
        self.prompt = self._label(body, "3 局 2 胜 · 选一个手势，和我石头剪刀布：", size=9,
                                  color=theme.MUTED, wraplength=430, justify="center")
        self.prompt.pack(pady=(0, 8))
        row = tk.Frame(body, bg=theme.PANEL)
        row.pack()
        self.choice_buttons = []
        for name, icon in self.CHOICES:
            btn = self._button(row, f"{icon}  {name}", lambda n=name: self._choose(n), width=9)
            btn.pack(side="left", padx=4)
            self.choice_buttons.append(btn)

        hands = tk.Frame(body, bg=theme.PANEL)
        hands.pack(fill="x", pady=(10, 0))
        left = tk.Frame(hands, bg=theme.PANEL)
        left.pack(side="left", expand=True)
        self._label(left, "你", size=8, color=theme.MUTED).pack()
        self.player_hand = self._label(left, "？", size=16, bold=True)
        self.player_hand.pack()
        right = tk.Frame(hands, bg=theme.PANEL)
        right.pack(side="right", expand=True)
        self._label(right, "我", size=8, color=theme.MUTED).pack()
        self.pet_hand = self._label(right, "？", size=16, bold=True, color=theme.DANGER)
        self.pet_hand.pack()

        self.result = self._label(body, "出拳吧！", size=14, bold=True)
        self.result.pack(pady=(8, 2))
        self.detail = self._label(body, "我还没出手～", size=9, color=theme.MUTED,
                                  wraplength=430, justify="center")
        self.detail.pack()

        self.options = tk.Frame(body, bg=theme.PANEL)
        self._button(self.options, "继续", self._continue, accent=True, width=8).pack(side="left", padx=4)
        self._button(self.options, "放弃", self.close, width=8).pack(side="left", padx=4)
        self.reset_btn = self._button(body, "再来一局", self._reset, width=10)
        self.reset_btn.pack(pady=(12, 0))

    def _set_choices(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        for btn in self.choice_buttons:
            btn.configure(state=state)

    def _show_options(self, show: bool) -> None:
        if show:
            self.options.pack(fill="x", pady=(8, 0), before=self.reset_btn)
        else:
            self.options.pack_forget()

    def _set_hands(self, you: str | None = None, pet: str | None = None, special: bool = False) -> None:
        icons = dict(self.CHOICES)
        if you:
            self.player_hand.configure(text=f"{icons.get(you, '')} {you}", font=theme.font(16, bold=True))
        else:
            self.player_hand.configure(text="？", font=theme.font(16, bold=True))
        if pet:
            if special:
                self.pet_hand.configure(text=f"{icons.get(pet, '')}\n{pet}",
                                        font=theme.font(32, bold=True), fg=theme.DANGER)
            else:
                self.pet_hand.configure(text=f"{icons.get(pet, '')} {pet}",
                                        font=theme.font(16, bold=True), fg=theme.DANGER)
        else:
            self.pet_hand.configure(text="？", font=theme.font(16, bold=True), fg=theme.DANGER)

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
                text=f"平局，这一局重来（当前比分 你 {self.you_score} : "
                     f"{self.pet_score} 我）", fg=theme.MUTED)
            self.detail.configure(text=f"你出 {you}   ·   我出 {pet}")
            self._react(None, "平局，再来～")
            return

        you_won = self.BEATS[you] == pet
        if you_won:
            self.you_score += 1
        else:
            self.pet_score += 1
        self._finish_round(you_won, f"你出 {you}   ·   我出 {pet}")

    def _finish_round(self, you_won: bool, detail: str,
                      forced: bool = False,
                      cheat: CheatPlan | None = None) -> None:
        self.score_label.configure(
            text=f"你  {self.you_score}  :  {self.pet_score}  我")
        self.detail.configure(text=detail)
        over = (self.you_score >= self.MATCH_TARGET
                or self.pet_score >= self.MATCH_TARGET)
        if over:
            self.phase = "over"
            self._set_choices(False)
            self._show_options(False)
            if you_won:
                self.result.configure(text="你赢下比赛！", fg=theme.ACCENT)
                self.prompt.configure(
                    text=f"3 局 2 胜 · 最终比分 你 {self.you_score} : "
                         f"{self.pet_score} 我", fg=theme.ACCENT)
                line = f"你以 {self.you_score} : {self.pet_score} 赢下 3 局 2 胜！"
            else:
                self.result.configure(text="我赢下比赛～", fg=theme.DANGER)
                self.prompt.configure(
                    text=f"3 局 2 胜 · 最终比分 你 {self.you_score} : "
                         f"{self.pet_score} 我", fg=theme.DANGER)
                line = f"我以 {self.pet_score} : {self.you_score} 赢下 3 局 2 胜～"
            self._react(you_won, line, match_end=True)
            return

        self.phase = "play"
        self._set_choices(True)
        self._show_options(False)
        invitation = None
        if you_won and self.you_score == 1 and self.pet_score == 0:
            invitation = self._arm_cheat()
        if forced:
            result = cheat.result if cheat is not None else "我赢了！"
            reveal = cheat.reveal if cheat is not None else "大的胜过小的"
            prompt = f"{reveal} · 比分 1:1 · 决胜局！谁赢下这一局谁获胜。"
            line = cheat.detail if cheat is not None else "我赢了！决胜局见～"
        elif self.you_score == self.pet_score:
            if you_won:
                result = "你赢了这一局！"
                line = "这一局你赢了！决胜局见～"
            else:
                result = "我赢了这一局～"
                line = "这一局我赢了～决胜局见"
            prompt = "决胜局！谁赢下这一局谁获胜。"
        elif you_won:
            result = "你赢了这一局！"
            prompt = (invitation.invitation if invitation is not None
                      else "大肥鱼撒娇：再陪人家玩一次嘛～")
            line = (f"你赢了这一局！{invitation.invitation}"
                    if invitation is not None
                    else "你赢了这一局！再陪人家玩一次嘛～")
        else:
            result = "我赢了这一局～"
            prompt = "再接再厉，下一局争取扳平。"
            line = "我赢了这一局～再接再厉"
        self.result.configure(
            text=result, fg=theme.ACCENT if you_won else theme.DANGER)
        self.prompt.configure(
            text=prompt, fg=theme.ACCENT if you_won else theme.DANGER)
        self._react(you_won, line)

    def _continue(self) -> None:
        self.phase = "normal"
        self._show_options(False)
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
        self.score_label.configure(text="你  0  :  0  我")
        self.result.configure(text="出拳吧！", fg=theme.TEXT)
        self.prompt.configure(text="3 局 2 胜 · 选一个手势，和我石头剪刀布：",
                              fg=theme.MUTED)
        self.detail.configure(text="我还没出手～")
        self._set_hands()
        self._show_options(False)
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
        self.score_label = self._label(body, "你  0  :  0  我", size=12, bold=True,
                                       color=theme.ACCENT)
        self.score_label.pack(pady=(0, 4))
        self.prompt = self._label(body, "3 局 2 胜 · 掷一个 1–6 的骰子，比谁点数大。",
                                  size=9, color=theme.MUTED, wraplength=430,
                                  justify="center")
        self.prompt.pack(pady=(0, 8))

        dice_row = tk.Frame(body, bg=theme.PANEL)
        dice_row.pack(fill="x", pady=(2, 8))
        left = tk.Frame(dice_row, bg=theme.PANEL)
        left.pack(side="left", expand=True)
        self._label(left, "你", size=8, color=theme.MUTED).pack()
        self.player_die = DieCanvas(left)
        self.player_die.pack()
        right = tk.Frame(dice_row, bg=theme.PANEL)
        right.pack(side="right", expand=True)
        self._label(right, "我", size=8, color=theme.MUTED).pack()
        self.pet_die = DieCanvas(right)
        self.pet_die.pack()

        self.roll_btn = self._button(body, "掷骰子", self._roll, accent=True, width=10)
        self.roll_btn.pack(pady=(0, 8))
        self.result = self._label(body, "掷骰子吧！", size=14, bold=True)
        self.result.pack(pady=(2, 2))
        self.detail = self._label(body, "还没开始～", size=9, color=theme.MUTED,
                                  wraplength=430, justify="center")
        self.detail.pack()

        self.options = tk.Frame(body, bg=theme.PANEL)
        self._button(self.options, "继续", self._continue, accent=True, width=8).pack(side="left", padx=4)
        self._button(self.options, "放弃", self.close, width=8).pack(side="left", padx=4)
        self.reset_btn = self._button(body, "再来一局", self._reset, width=10)
        self.reset_btn.pack(pady=(10, 0))

    def _show_options(self, show: bool) -> None:
        if show:
            self.options.pack(fill="x", pady=(8, 0), before=self.reset_btn)
        else:
            self.options.pack_forget()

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
            self._finish_round(False, plan.detail, forced=True, cheat=plan)
            return
        player = random.randint(1, 6)
        pet = random.randint(1, 6)
        self.player_die.set_value(player)
        self.pet_die.set_value(pet)
        if player == pet:
            self.result.configure(text="平局！", fg=theme.ACCENT)
            self.prompt.configure(
                text=f"平局，这一局重来（当前比分 你 {self.you_score} : "
                     f"{self.pet_score} 我）", fg=theme.MUTED)
            self.detail.configure(text=f"你掷出 {player}，我掷出 {pet}")
            self._react(None, "平局，再来～")
            return

        you_won = player > pet
        if you_won:
            self.you_score += 1
        else:
            self.pet_score += 1
        self._finish_round(you_won, f"你掷出 {player}，我掷出 {pet}")

    def _finish_round(self, you_won: bool, detail: str,
                      forced: bool = False,
                      cheat: CheatPlan | None = None) -> None:
        self.score_label.configure(
            text=f"你  {self.you_score}  :  {self.pet_score}  我")
        self.detail.configure(text=detail)
        over = (self.you_score >= self.MATCH_TARGET
                or self.pet_score >= self.MATCH_TARGET)
        if over:
            self.phase = "over"
            self.roll_btn.configure(state="disabled")
            self._show_options(False)
            if you_won:
                self.result.configure(text="你赢下比赛！", fg=theme.ACCENT)
                self.prompt.configure(
                    text=f"3 局 2 胜 · 最终比分 你 {self.you_score} : "
                         f"{self.pet_score} 我", fg=theme.ACCENT)
                line = f"你以 {self.you_score} : {self.pet_score} 赢下 3 局 2 胜！"
            else:
                self.result.configure(text="我赢下比赛～", fg=theme.DANGER)
                self.prompt.configure(
                    text=f"3 局 2 胜 · 最终比分 你 {self.you_score} : "
                         f"{self.pet_score} 我", fg=theme.DANGER)
                line = f"我以 {self.pet_score} : {self.you_score} 赢下 3 局 2 胜～"
            self._react(you_won, line, match_end=True)
            return

        self.phase = "play"
        self.roll_btn.configure(state="normal")
        self._show_options(False)
        invitation = None
        if you_won and self.you_score == 1 and self.pet_score == 0:
            invitation = self._arm_cheat()
        if forced:
            result = cheat.result if cheat is not None else "我赢了！"
            reveal = cheat.reveal if cheat is not None else "你也没说不能掷9点骰子"
            prompt = f"{reveal} · 比分 1:1 · 决胜局！谁赢下这一局谁获胜。"
            line = cheat.detail if cheat is not None else "我赢了！决胜局见～"
        elif self.you_score == self.pet_score:
            if you_won:
                result = "你赢了这一局！"
                line = "这一局你赢了！决胜局见～"
            else:
                result = "我赢了这一局～"
                line = "这一局我赢了～决胜局见"
            prompt = "决胜局！谁赢下这一局谁获胜。"
        elif you_won:
            result = "你赢了这一局！"
            prompt = (invitation.invitation if invitation is not None
                      else "大肥鱼撒娇：再掷一次嘛～这次我会努力的！")
            line = (f"你赢了这一局！{invitation.invitation}"
                    if invitation is not None
                    else "你赢了这一局！再陪人家玩一次嘛～")
        else:
            result = "我赢了这一局～"
            prompt = "再接再厉，下一局争取扳平。"
            line = "我赢了这一局～再接再厉"
        self.result.configure(
            text=result, fg=theme.ACCENT if you_won else theme.DANGER)
        self.prompt.configure(
            text=prompt, fg=theme.ACCENT if you_won else theme.DANGER)
        self._react(you_won, line)

    def _continue(self) -> None:
        self.phase = "normal"
        self._show_options(False)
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
        self.score_label.configure(text="你  0  :  0  我")
        self.result.configure(text="掷骰子吧！", fg=theme.TEXT)
        self.prompt.configure(text="3 局 2 胜 · 掷一个 1–6 的骰子，比谁点数大。",
                              fg=theme.MUTED)
        self.detail.configure(text="还没开始～")
        self.player_die.set_value(0)
        self.pet_die.set_value(0)
        self._show_options(False)
        self.roll_btn.configure(state="normal")


class DieCanvas(tk.Canvas):
    PIPS = {
        1: [(0.5, 0.5)],
        2: [(0.28, 0.28), (0.72, 0.72)],
        3: [(0.28, 0.28), (0.5, 0.5), (0.72, 0.72)],
        4: [(0.28, 0.28), (0.72, 0.28), (0.28, 0.72), (0.72, 0.72)],
        5: [(0.28, 0.28), (0.72, 0.28), (0.5, 0.5), (0.28, 0.72), (0.72, 0.72)],
        6: [(0.28, 0.25), (0.72, 0.25), (0.28, 0.5), (0.72, 0.5), (0.28, 0.75), (0.72, 0.75)],
        9: [(0.22, 0.22), (0.5, 0.22), (0.78, 0.22),
            (0.22, 0.5), (0.5, 0.5), (0.78, 0.5),
            (0.22, 0.78), (0.5, 0.78), (0.78, 0.78)],
    }

    def __init__(self, master, size: int = 84) -> None:
        super().__init__(master, width=size, height=size, bg=theme.PANEL,
                         highlightthickness=0, bd=0)
        self.size = size
        self.value = 0
        self.set_value(0)

    def set_value(self, value: int) -> None:
        self.value = value
        self.delete("all")
        s = self.size
        self.create_rectangle(5, 5, s - 5, s - 5, fill=theme.BG_SOFT,
                              outline=theme.BORDER, width=2)
        if value == 0:
            self.create_text(s / 2, s / 2, text="?", fill=theme.MUTED,
                             font=theme.font(20, bold=True))
            return
        r = max(3, s // 15)
        for nx, ny in self.PIPS.get(value, []):
            x, y = nx * s, ny * s
            self.create_oval(x - r, y - r, x + r, y + r, fill=theme.TEXT, outline="")


class _LegacyTicTacToeGame(MiniGame):
    GAME_ID = "ttt"
    TITLE = "井字棋"
    W, H = 540, 760
    CELL = 90
    ORIGIN = 95
    CANVAS_SIZE = 460
    LINES = (
        (0, 1, 2), (3, 4, 5), (6, 7, 8),
        (0, 3, 6), (1, 4, 7), (2, 5, 8),
        (0, 4, 8), (2, 4, 6),
    )
    NEIGHBORS = (
        (-1, -1), (-1, 0), (-1, 1),
        (0, -1), (0, 1),
        (1, -1), (1, 0), (1, 1),
    )

    def __init__(self, app) -> None:
        self.you_score = 0
        self.pet_score = 0
        self.phase = "play"
        self.board = [""] * 9
        self.phantom: tuple[int, int] | None = None
        self.turn = "you"
        self.busy = False
        self._pet_job = None
        self._round_job = None
        super().__init__(app)

    # ------------------------------------------------------------------ UI
    def _build_body(self, body: tk.Frame) -> None:
        self.score_label = self._label(
            body, "你  0  :  0  我", size=12, bold=True, color=theme.ACCENT)
        self.score_label.pack(pady=(0, 4))
        self.prompt = self._label(
            body, "3 局 2 胜 · 你先手，点一个格子下 X。", size=9,
            color=theme.MUTED, wraplength=450, justify="center")
        self.prompt.pack(pady=(0, 8))
        self.board_canvas = tk.Canvas(
            body, width=self.CANVAS_SIZE, height=self.CANVAS_SIZE,
            bg=theme.PANEL, highlightthickness=0, bd=0, cursor="hand2")
        self.board_canvas.pack()
        self.board_canvas.bind("<Button-1>", self._click)
        self.result = self._label(body, "出棋吧！", size=14, bold=True)
        self.result.pack(pady=(8, 2))
        self.detail = self._label(
            body, "X 是你，O 是大肥鱼。", size=9, color=theme.MUTED,
            wraplength=450, justify="center")
        self.detail.pack()
        self._button(body, "再来一局", self._reset, width=8).pack(pady=(10, 0))
        self._draw_board()

    def _cell_center(self, row: int, col: int) -> tuple[int, int]:
        return (self.ORIGIN + col * self.CELL + self.CELL // 2,
                self.ORIGIN + row * self.CELL + self.CELL // 2)

    def _draw_board(self) -> None:
        c = self.board_canvas
        c.delete("all")
        for i in range(4):
            x = self.ORIGIN + i * self.CELL
            y = self.ORIGIN + i * self.CELL
            c.create_line(self.ORIGIN, y,
                          self.ORIGIN + 3 * self.CELL, y,
                          fill=theme.BORDER, width=2)
            c.create_line(x, self.ORIGIN,
                          x, self.ORIGIN + 3 * self.CELL,
                          fill=theme.BORDER, width=2)
        for index, mark in enumerate(self.board):
            if mark:
                self._draw_mark(index // 3, index % 3, mark)
        if self.phantom is not None:
            row, col = self.phantom
            self._draw_mark(row, col, "pet", phantom=True)

    def _draw_mark(self, row: int, col: int, mark: str,
                   phantom: bool = False) -> None:
        c = self.board_canvas
        cx, cy = self._cell_center(row, col)
        radius = 29
        if phantom:
            c.create_oval(cx - radius, cy - radius, cx + radius, cy + radius,
                          outline=theme.DANGER, width=2, dash=(4, 3))
            c.create_text(cx, cy, text="O", fill=theme.DANGER,
                          font=theme.font(34, bold=True))
        elif mark == "you":
            c.create_text(cx, cy, text="X", fill=theme.ACCENT,
                          font=theme.font(34, bold=True))
        else:
            c.create_text(cx, cy, text="O", fill=theme.DANGER,
                          font=theme.font(34, bold=True))

    def _click(self, event) -> None:
        if (self.phase != "play" or self.busy or self.turn != "you"):
            return
        col = int((event.x - self.ORIGIN) // self.CELL)
        row = int((event.y - self.ORIGIN) // self.CELL)
        if not (0 <= row < 3 and 0 <= col < 3):
            return
        index = row * 3 + col
        if self.board[index]:
            return
        self.board[index] = "you"
        self._draw_board()
        if self._has_line("you"):
            self._finish_round("you")
            return
        if self._full():
            self._finish_round("draw")
            return
        self.turn = "pet"
        self.busy = True
        self.prompt.configure(text="大肥鱼思考中…", fg=theme.MUTED)
        self._pet_job = self.win.after(320, self._pet_turn)

    def _pet_turn(self) -> None:
        self._pet_job = None
        if not self.win.winfo_exists() or self.phase != "play":
            return
        try:
            plan = self._peek_cheat_plan()
            if plan is not None and self._try_cheat(plan):
                return
            index = self._pick_pet_move(plan)
            if index is None:
                self._finish_round("draw")
                return
            self.board[index] = "pet"
            self._draw_board()
            if self._has_line("pet"):
                self._finish_round("pet")
                return
            if self._full():
                self._finish_round("draw")
                return
            self.turn = "you"
            self.busy = False
            self.prompt.configure(text="轮到你了，点一个空格下 X。",
                                  fg=theme.MUTED)
        except Exception:
            pass

    # --------------------------------------------------------------- cheats
    def _try_cheat(self, plan: CheatPlan) -> bool:
        pet_cells = [i for i, mark in enumerate(self.board) if mark == "pet"]
        if plan.pet_move == "double_drop":
            if len(pet_cells) != 1:
                return False
            empties = self._double_drop_cells()
            if not empties:
                return False
            for index in empties:
                self.board[index] = "pet"
            self._draw_board()
            self._finish_round("pet", cheat=plan)
            return True

        if plan.pet_move == "offboard":
            if len(pet_cells) >= 2:
                outside = self._pair_outside_cell()
                if outside is not None:
                    self.phantom = outside
                    self._draw_board()
                    self._finish_round("pet", cheat=plan)
                    return True
            if len(pet_cells) == 1:
                stone = pet_cells[0]
                sr, sc = stone // 3, stone % 3
                for dr, dc in self.NEIGHBORS:
                    nr, nc = sr + dr, sc + dc
                    if not (0 <= nr < 3 and 0 <= nc < 3):
                        continue
                    index = nr * 3 + nc
                    if self.board[index]:
                        continue
                    outside = self._outside_third(stone, index)
                    if outside is None:
                        continue
                    self.board[index] = "pet"
                    self.phantom = outside
                    self._draw_board()
                    self._finish_round("pet", cheat=plan)
                    return True
        return False

    def _double_drop_cells(self) -> list[int]:
        for line in self.LINES:
            values = [self.board[i] for i in line]
            if values.count("pet") != 1 or values.count("") != 2:
                continue
            return [i for i in line if not self.board[i]]
        return []

    def _outside_third(self, first: int, second: int) -> tuple[int, int] | None:
        r1, c1 = first // 3, first % 3
        r2, c2 = second // 3, second % 3
        dr, dc = r2 - r1, c2 - c1
        if max(abs(dr), abs(dc)) != 1:
            return None
        for row, col in ((r1 - dr, c1 - dc), (r2 + dr, c2 + dc)):
            if not (0 <= row < 3 and 0 <= col < 3):
                return (row, col)
        return None

    def _pair_outside_cell(self) -> tuple[int, int] | None:
        pet_cells = [i for i, mark in enumerate(self.board) if mark == "pet"]
        for i in range(len(pet_cells)):
            for j in range(i + 1, len(pet_cells)):
                outside = self._outside_third(pet_cells[i], pet_cells[j])
                if outside is not None:
                    return outside
        return None

    def _pick_pet_move(self, plan: CheatPlan | None) -> int | None:
        empty = [i for i, mark in enumerate(self.board) if not mark]
        if not empty:
            return None
        pet_cells = [i for i, mark in enumerate(self.board) if mark == "pet"]
        if plan is not None and not pet_cells:
            if plan.pet_move == "double_drop" and 4 in empty:
                return 4
            corners = [0, 2, 6, 8]
            if plan.pet_move == "offboard":
                # Leave the pet two outward edge neighbours, so one player
                # move cannot block both of them.
                for corner in corners:
                    if corner not in empty:
                        continue
                    row, col = corner // 3, corner % 3
                    neighbours = []
                    for dr, dc in self.NEIGHBORS:
                        nr, nc = row + dr, col + dc
                        if 0 <= nr < 3 and 0 <= nc < 3:
                            neighbours.append(nr * 3 + nc)
                    if sum(1 for n in neighbours if not self.board[n]) >= 2:
                        return corner
            for corner in corners:
                if corner in empty:
                    return corner
        for mark in ("pet", "you"):
            for line in self.LINES:
                values = [self.board[i] for i in line]
                if values.count(mark) == 2 and values.count("") == 1:
                    return next(i for i in line if not self.board[i])
        if 4 in empty:
            return 4
        for corner in (0, 2, 6, 8):
            if corner in empty:
                return corner
        return random.choice(empty)

    # ------------------------------------------------------------- rounds
    def _has_line(self, mark: str) -> bool:
        return any(all(self.board[i] == mark for i in line)
                   for line in self.LINES)

    def _full(self) -> bool:
        return all(bool(mark) for mark in self.board)

    def _finish_round(self, winner: str, cheat: CheatPlan | None = None) -> None:
        if self.phase == "over":
            return
        self.busy = True
        had_plan = self._peek_cheat_plan() is not None
        if winner == "draw":
            self.result.configure(text="平局！", fg=theme.ACCENT)
            self.prompt.configure(
                text=f"平局，这一局重来（当前比分 你 {self.you_score} : "
                     f"{self.pet_score} 我）", fg=theme.MUTED)
            self.detail.configure(text="棋盘满了，谁都没有连成三子。")
            self._react(None, "平局，这一局重来～")
            self._schedule_new_round()
            return

        if winner == "you":
            self.you_score += 1
        else:
            self.pet_score += 1
        self.score_label.configure(
            text=f"你  {self.you_score}  :  {self.pet_score}  我")
        over = (self.you_score >= self.MATCH_TARGET
                or self.pet_score >= self.MATCH_TARGET)

        if over:
            self.phase = "over"
            self._clear_cheat()
            if winner == "you":
                self.result.configure(text="你赢下比赛！", fg=theme.ACCENT)
                self.prompt.configure(
                    text=f"3 局 2 胜 · 最终比分 你 {self.you_score} : "
                         f"{self.pet_score} 我", fg=theme.ACCENT)
                line = f"你以 {self.you_score} : {self.pet_score} 赢下 3 局 2 胜！"
            else:
                self.result.configure(text="我赢下比赛～", fg=theme.DANGER)
                self.prompt.configure(
                    text=f"3 局 2 胜 · 最终比分 你 {self.you_score} : "
                         f"{self.pet_score} 我", fg=theme.DANGER)
                line = f"我以 {self.pet_score} : {self.you_score} 赢下 3 局 2 胜～"
            self._react(winner == "you", line, match_end=True)
            return

        if had_plan:
            self._clear_cheat()
        if cheat is not None and winner == "pet":
            self.result.configure(text=cheat.result, fg=theme.DANGER)
            self.prompt.configure(
                text=f"{cheat.reveal} · 比分 1:1 · 决胜局！"
                     "谁赢下这一局谁获胜。", fg=theme.DANGER)
            self.detail.configure(text=cheat.detail)
            line = cheat.detail
        elif winner == "you":
            invitation = self._arm_cheat()
            self.result.configure(text="你赢了这一局！", fg=theme.ACCENT)
            if invitation is not None:
                self.prompt.configure(text=invitation.invitation,
                                      fg=theme.ACCENT)
                line = f"你赢了这一局！{invitation.invitation}"
            else:
                self.prompt.configure(
                    text="你赢了这一局！" if self.you_score != self.pet_score
                    else "决胜局！谁赢下这一局谁获胜。", fg=theme.ACCENT)
                line = "你赢了这一局！"
            self.detail.configure(text="你连成线了。")
        else:
            self.result.configure(text="我赢了这一局～", fg=theme.DANGER)
            if self.you_score == self.pet_score:
                self.prompt.configure(text="决胜局！谁赢下这一局谁获胜。",
                                      fg=theme.DANGER)
            else:
                self.prompt.configure(text="再接再厉，下一局争取扳平。",
                                      fg=theme.DANGER)
            self.detail.configure(text="我连成线了～")
            line = "我赢了这一局～再接再厉"

        self._react(winner == "you", line)
        self._schedule_new_round()

    def _schedule_new_round(self) -> None:
        try:
            self._round_job = self.win.after(900, self._new_round)
        except Exception:
            self._round_job = None

    def _new_round(self) -> None:
        self._round_job = None
        try:
            if not self.win.winfo_exists() or self.phase == "over":
                return
        except Exception:
            return
        self.phase = "play"
        self.board = [""] * 9
        self.phantom = None
        self.turn = "you"
        self.busy = False
        self.result.configure(text="出棋吧！", fg=theme.TEXT)
        if self._peek_cheat_plan() is not None:
            self.prompt.configure(
                text="大肥鱼好像在想什么坏主意…你先手，点一个格子下 X。",
                fg=theme.MUTED)
        else:
            self.prompt.configure(
                text="你先手，点一个空格下 X。", fg=theme.MUTED)
        self.detail.configure(text="X 是你，O 是大肥鱼。")
        self._draw_board()

    def _reset(self) -> None:
        self._cancel_jobs()
        self._clear_cheat()
        self.you_score = 0
        self.pet_score = 0
        self.phase = "play"
        self.board = [""] * 9
        self.phantom = None
        self.turn = "you"
        self.busy = False
        self.score_label.configure(text="你  0  :  0  我")
        self.result.configure(text="出棋吧！", fg=theme.TEXT)
        self.prompt.configure(
            text="3 局 2 胜 · 你先手，点一个格子下 X。", fg=theme.MUTED)
        self.detail.configure(text="X 是你，O 是大肥鱼。")
        self._draw_board()

    def _cancel_jobs(self) -> None:
        for name in ("_pet_job", "_round_job"):
            job = getattr(self, name, None)
            if job is not None:
                try:
                    self.win.after_cancel(job)
                except Exception:
                    pass
                setattr(self, name, None)

    def close(self) -> None:
        self._cancel_jobs()
        super().close()


class TicTacToeGame(MiniGame):
    """Tic-tac-toe v3: three points win, stones age after three moves.

    The pet normally plays fairly; when it falls behind it uses one of two
    characterful cheats (a double drop or an off-board stone), alternating.
    """

    GAME_ID = "ttt"
    TITLE = "井字棋"
    W, H = 600, 820
    CELL = 90
    ORIGIN_X = 99
    ORIGIN_Y = 90
    BOARD = CELL * 3
    CANVAS = 468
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

    OFFBOARD = (
        [(r, -1) for r in range(3)] + [(r, 3) for r in range(3)]
        + [(-1, c) for c in range(3)] + [(3, c) for c in range(3)]
        + [(-1, -1), (3, 3), (-1, 3), (3, -1)]
    )

    def __init__(self, app) -> None:
        self.board = [[self.EMPTY] * 3 for _ in range(3)]
        self.extra: dict[tuple[int, int], str] = {}
        self.turn = self.HUMAN
        self.busy = False
        self.round_over = False
        self.match_over = False
        self.win_line = None
        self.score_hu = 0
        self.score_ai = 0
        self.next_kind = "double"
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
        self.score_label = self._label(body, "你 0 : 0 宠物", size=15, bold=True)
        self.score_label.pack(pady=(0, 2))
        self.mode_label = self._label(body, "第 1 局", size=9,
                                      color=theme.MUTED)
        self.mode_label.pack(pady=(0, 2))
        self.life_label = self._label(body, "", size=8, color=theme.MUTED,
                                      wraplength=500, justify="center")
        self.life_label.pack(pady=(0, 5))
        self.canvas = tk.Canvas(body, width=self.CANVAS, height=self.CANVAS,
                                bg=theme.PANEL, highlightthickness=0, bd=0,
                                cursor="hand2")
        self.canvas.pack()
        self.canvas.bind("<Button-1>", self._on_click)
        self.msg_label = self._label(
            body, "3 局 2 胜 · 每颗正常子只能活 3 步，注意闪烁提示。",
            size=9, color=theme.TEXT, wraplength=500, justify="center")
        self.msg_label.pack(pady=(6, 0))
        self._button(body, "再来一局", self._reset_match, width=8).pack(
            pady=(8, 0))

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

    def _find_double_win(self, board, extra):
        cells = self._empty_cells(board)
        for i in range(len(cells)):
            for j in range(i + 1, len(cells)):
                probe = [row[:] for row in board]
                r1, c1 = cells[i]
                r2, c2 = cells[j]
                probe[r1][c1] = self.AI
                probe[r2][c2] = self.AI
                who, line = self._check_winner(probe, extra)
                if who == self.AI:
                    return (cells[i], cells[j]), line
        return None, None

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
        return (self.ORIGIN_X + c * self.CELL + self.CELL / 2,
                self.ORIGIN_Y + r * self.CELL + self.CELL / 2)

    def _render(self) -> None:
        cv = self.canvas
        cv.delete("all")
        cv.create_rectangle(self.ORIGIN_X - self.CELL,
                            self.ORIGIN_Y - self.CELL,
                            self.ORIGIN_X + self.BOARD + self.CELL,
                            self.ORIGIN_Y + self.BOARD + self.CELL,
                            outline=theme.BORDER, dash=(3, 6))
        for i in (1, 2):
            x = self.ORIGIN_X + i * self.CELL
            cv.create_line(x, self.ORIGIN_Y, x,
                           self.ORIGIN_Y + self.BOARD, fill=theme.MUTED, width=2)
            y = self.ORIGIN_Y + i * self.CELL
            cv.create_line(self.ORIGIN_X, y,
                           self.ORIGIN_X + self.BOARD, y,
                           fill=theme.MUTED, width=2)
        cv.create_rectangle(self.ORIGIN_X, self.ORIGIN_Y,
                            self.ORIGIN_X + self.BOARD,
                            self.ORIGIN_Y + self.BOARD,
                            outline=theme.MUTED, width=2)
        if self.win_line:
            x1, y1 = self._cell_center(*self.win_line[0])
            x3, y3 = self._cell_center(*self.win_line[2])
            cv.create_line(x1, y1, x3, y3, fill=theme.ACCENT, width=6,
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
        if who == self.HUMAN:
            d = 26
            cv.create_line(x - d, y - d, x + d, y + d,
                           fill=theme.DANGER, width=7, capstyle="round")
            cv.create_line(x - d, y + d, x + d, y - d,
                           fill=theme.DANGER, width=7, capstyle="round")
            color = theme.DANGER
        else:
            rad = 31
            cv.create_oval(x - rad, y - rad, x + rad, y + rad,
                           outline=theme.ACCENT, width=7)
            color = theme.ACCENT
        if offboard:
            cv.create_oval(x - 40, y - 40, x + 40, y + 40,
                           outline=color, width=2, dash=(5, 4))

    def _draw_flash(self, piece) -> None:
        r, c, off = piece
        x, y = self._cell_center(r, c)
        rad = 41 if off else 38
        self.canvas.create_oval(x - rad, y - rad, x + rad, y + rad,
                                outline="#E07A1F", width=3, dash=(6, 4))

    # ------------------------------------------------------------- header
    def _update_header(self) -> None:
        self.score_label.configure(text=f"你 {self.score_hu} : {self.score_ai} 宠物")
        if self.match_over:
            return
        parts = []
        for who, name in ((self.HUMAN, "你"), (self.AI, "宠物")):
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
        c = int((x - self.ORIGIN_X) // self.CELL)
        r = int((y - self.ORIGIN_Y) // self.CELL)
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
            self._say(f"你的第 {gone[2]} 子消失了……（寿命 3 步）",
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
            info = self._find_cheat(self.next_kind)
            if info:
                self._cheat(info)
                self.next_kind = ("outside" if info["kind"] == "double"
                                  else "double")
                return
        self._place_ai(self._pick_normal(force_block=bool(threats)))

    def _place_ai(self, cell: tuple[int, int]) -> None:
        r, c = cell
        self._place(self.AI, r, c)
        self._render()
        self._update_header()
        gone = self.removed.pop(self.AI, None)
        if gone and not self.round_over:
            self._say(f"宠物的第 {gone[2]} 子消失了。", theme.MUTED)
        if self._settle():
            return
        self.turn = self.HUMAN
        self.busy = False
        self._say("轮到你了。")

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
    def _find_cheat(self, kind: str):
        if self.cheat_pieces[self.AI] >= self.MAX_CHEAT_PIECES:
            return None
        if kind == "double":
            plan, line = self._find_double_win(self.board, self.extra)
            if plan is not None:
                return {"kind": "double", "plan": plan, "line": line}
            return None
        cell, line, contiguous = self._find_outside_win(self.board, self.extra)
        if cell is not None:
            return {"kind": "outside", "plan": cell, "line": line,
                    "contiguous": contiguous}
        return None

    def _cheat(self, info) -> None:
        if info["kind"] == "double":
            first, second = info["plan"]
            self._flash([first])
            self._say("等等……我手滑了！", theme.DANGER)
            self._later(380, lambda: self._apply_double(
                first, second, info["line"]))
        else:
            self._flash([info["plan"]])
            text = ("棋盘外面也是棋盘嘛！三颗连成线啦～"
                    if info.get("contiguous") else "这三颗明明排成一条线了呀！")
            self._say(text, theme.DANGER)
            self._later(460, lambda: self._apply_outside(
                info["plan"], info["line"]))

    def _flash(self, cells) -> None:
        for r, c in cells:
            x, y = self._cell_center(r, c)
            self.canvas.create_rectangle(x - 46, y - 46, x + 46, y + 46,
                                         outline=theme.DANGER, width=3,
                                         dash=(6, 4))

    def _apply_double(self, first, second, line) -> None:
        if self.round_over or self.match_over:
            return
        self._place(self.AI, *first, aged=False)
        self._render()
        self._update_header()
        self._later(420, lambda: self._apply_double_final(second, line))

    def _apply_double_final(self, second, line) -> None:
        if self.round_over or self.match_over:
            return
        self._place(self.AI, *second, aged=False)
        self._render()
        self._update_header()
        self._finish_cheat(line)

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
            self._say("连成线就算我赢啦～", theme.ACCENT)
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
                self._say("这局我赢啦～", theme.ACCENT)
        else:
            self.score_hu += 1
            self._say("呜…这局你厉害。", theme.DANGER)
        self._render()
        self._update_header()
        if self.score_hu >= self.TARGET_SCORE or self.score_ai >= self.TARGET_SCORE:
            self.match_over = True
            won = self.score_hu >= self.TARGET_SCORE
            self.mode_label.configure(
                text="比赛结束 · 你获胜" if won else "比赛结束 · 宠物获胜",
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
        self._say("新的一局，你先下（X）。每颗子只能活 3 步，注意闪烁提示。")

    def _reset_match(self) -> None:
        self._cancel_jobs()
        self.score_hu = 0
        self.score_ai = 0
        self.next_kind = "double"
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
        self.num_buttons: dict[int, tk.Button] = {}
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
        self.info_label = self._label(top, "错误 0 · 用时 00:00", size=9,
                                      bold=True, color=theme.ACCENT)
        self.info_label.pack(side="left")
        self._button(top, "再来一局", self._new_game, width=7).pack(side="right")
        diff_row = tk.Frame(body, bg=theme.PANEL)
        diff_row.pack(fill="x", pady=(0, 4))
        self.difficulty_var = tk.StringVar(value=self.difficulty)
        for name in self.DIFFICULTY:
            tk.Radiobutton(
                diff_row, text=name, value=name, variable=self.difficulty_var,
                command=self._difficulty_changed, bg=theme.PANEL,
                fg=theme.MUTED, activebackground=theme.PANEL,
                activeforeground=theme.TEXT, selectcolor=theme.PANEL_2,
                font=theme.font(9), bd=0, highlightthickness=0,
                cursor="hand2",
            ).pack(side="left", padx=(0, 8))
        self.canvas = tk.Canvas(
            body, width=self.CANVAS, height=self.CANVAS,
            bg=theme.PANEL, highlightthickness=0, bd=0, cursor="hand2")
        self.canvas.pack()
        self.canvas.bind("<Button-1>", self._on_click)
        self.msg_label = self._label(
            body, "点击空格，再点数字填入。", size=9, color=theme.MUTED,
            wraplength=520, justify="center")
        self.msg_label.pack(pady=(5, 3))
        pad = tk.Frame(body, bg=theme.PANEL)
        pad.pack(pady=(0, 2))
        for n in range(1, 10):
            # Fixed holder keeps the remaining numbers in place when a digit
            # is completed and its button disappears.
            holder = tk.Frame(pad, width=42, height=32, bg=theme.PANEL)
            holder.pack(side="left", padx=2)
            holder.pack_propagate(False)
            btn = tk.Button(
                holder, text=str(n), command=lambda v=n: self._place(v),
                bg=theme.PANEL_2, fg=theme.TEXT,
                activebackground=theme.ACCENT, activeforeground="#FFFFFF",
                relief="flat", bd=0, font=theme.font(12, bold=True),
                cursor="hand2", padx=4, pady=2)
            btn.place(x=0, y=0, relwidth=1, relheight=1)
            self.num_buttons[n] = btn
            self.num_holders[n] = holder
        try:
            self.win.bind("<Key>", self._on_key, add="+")
        except Exception:
            pass

    # ------------------------------------------------------------- helpers
    def _difficulty_changed(self) -> None:
        self.difficulty = self.difficulty_var.get()
        self._new_game()

    def _new_game(self) -> None:
        self._cancel_timer()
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
        super().close()

    def _elapsed(self) -> str:
        seconds = max(0, int(time.time() - self.started))
        return f"{seconds // 60:02d}:{seconds % 60:02d}"

    def _update_info(self) -> None:
        self.info_label.configure(
            text=f"错误 {self.mistakes} · 用时 {self._elapsed()} · {self.difficulty}")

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
                    fill = theme.PANEL_2
                elif self._related(r, c):
                    fill = theme.BG_SOFT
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
                               fill=color, font=theme.font(15, bold=given))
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
        self.board[r][c] = 0
        self._update_pad()
        self._render()
        self._say("已清除这一格。")

    def _place(self, value: int) -> None:
        if self.sel is None or self.finished:
            self._say("先点一个空格，再选择数字。", theme.MUTED)
            return
        r, c = self.sel
        if self.puzzle[r][c]:
            self._say("这个数字是题目自带的，不能修改。", theme.MUTED)
            return
        self.board[r][c] = value
        if value != self.solution[r][c]:
            self.mistakes += 1
            self._say("这个数字好像不对，再想想～", theme.DANGER)
        else:
            self._say("填对啦。", theme.ACCENT)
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
    ORIGIN = 38
    CANVAS_SIZE = 440
    MINE_COUNT = 7
    NUMBER_COLORS = {
        1: theme.ACCENT,
        2: "#2E8B57",
        3: theme.DANGER,
        4: "#5B4B8A",
        5: "#A0522D",
        6: "#008B8B",
        7: "#333333",
        8: "#666666",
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
            body, "雷 7 · 旗 0 · 已开 0 / 42", size=9, bold=True,
            color=theme.ACCENT)
        self.status_label.pack(pady=(0, 3))
        self.prompt = self._label(
            body, "左键翻开格子，右键插旗。", size=9,
            color=theme.MUTED, wraplength=450, justify="center")
        self.prompt.pack(pady=(0, 6))
        self.board_canvas = tk.Canvas(
            body, width=self.CANVAS_SIZE, height=self.CANVAS_SIZE,
            bg=theme.PANEL, highlightthickness=0, bd=0, cursor="hand2")
        self.board_canvas.pack()
        self.board_canvas.bind("<Button-1>", self._click)
        self.board_canvas.bind("<Button-3>", self._right_click)
        self.result = self._label(body, "扫雷开始！", size=14, bold=True)
        self.result.pack(pady=(8, 2))
        self.detail = self._label(
            body, "7×7 棋盘，共 7 颗雷。", size=9, color=theme.MUTED,
            wraplength=450, justify="center")
        self.detail.pack()
        self._button(body, "再来一局", self._new_board, width=8).pack(
            pady=(10, 0))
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
                fill = theme.BG_SOFT if index != self.exploded else "#F8D7DA"
            else:
                # Match the settings-page "扫雷" game button.
                fill = theme.ACCENT_DEEP
            c.create_rectangle(x1, y1, x2, y2, fill=fill,
                               outline=theme.BORDER if opened else fill, width=1)
            if index in self.flagged and not opened:
                self._draw_flag(x1, y1, x2, y2)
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
                              font=theme.font(16, bold=True))

    def _draw_flag(self, x1: float, y1: float, x2: float, y2: float) -> None:
        """Draw a solid red flag instead of relying on an Emoji font."""
        c = self.board_canvas
        pole_x = x1 + 15
        top = y1 + 12
        bottom = y2 - 11
        c.create_line(pole_x, top, pole_x, bottom,
                      fill=theme.TEXT, width=2)
        c.create_polygon(pole_x + 2, top,
                         x2 - 12, top + 7,
                         pole_x + 2, top + 14,
                         fill=theme.DANGER, outline=theme.DANGER)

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
        self._label(body, "我心里想了一个 1–100 的数字。", size=10, bold=True).pack(anchor="w")
        self._label(body, "最多猜 5 次，我会提示偏大或偏小。", size=8,
                    color=theme.MUTED).pack(anchor="w", pady=(2, 10))
        row = tk.Frame(body, bg=theme.PANEL)
        row.pack(fill="x")
        self.guess_var = tk.StringVar()
        self.entry = tk.Entry(row, textvariable=self.guess_var, width=8, justify="center",
                              bg=theme.BG_SOFT, fg=theme.TEXT, insertbackground=theme.ACCENT,
                              disabledbackground=theme.PANEL_2, disabledforeground=theme.MUTED,
                              readonlybackground=theme.PANEL_2,
                              selectbackground=theme.ACCENT_DEEP, selectforeground="#FFFFFF",
                              relief="flat", bd=0, highlightthickness=0,
                              font=theme.font(16, bold=True))
        self.entry.pack(side="left", ipady=7)
        self.guess_button = self._button(row, "猜一猜", self._guess, accent=True, width=8)
        self.guess_button.pack(side="left", padx=8)
        self.entry.bind("<Return>", lambda _e: self._guess())
        self.feedback = self._label(body, "输入数字后按 Enter 或点「猜一猜」。", size=9,
                                    color=theme.MUTED, wraplength=380, justify="left")
        self.feedback.pack(anchor="w", pady=(12, 4))
        self.attempt_label = self._label(body, "已猜 0 / 5 次", size=8, color=theme.MUTED)
        self.attempt_label.pack(anchor="w")
        self.history_label = self._label(body, "", size=8, color=theme.MUTED,
                                         wraplength=380, justify="left")
        self.history_label.pack(anchor="w", pady=(2, 0))
        self._button(body, "再来一局", self._new_game, width=8).pack(anchor="w", pady=(10, 0))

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
        self.guess_button.configure(state="disabled")
        self._react(won, line, match_end=True)

    def _new_game(self) -> None:
        self._rewarded = False
        self.number = random.randint(1, 100)
        self.tries = 0
        self.over = False
        self.history.clear()
        self.entry.configure(state="normal")
        self.guess_button.configure(state="normal")
        self.feedback.configure(text="新的一局开始，1–100 猜吧！", fg=theme.MUTED)
        self.attempt_label.configure(text="已猜 0 / 5 次")
        self.history_label.configure(text="")
        self.guess_var.set("")
        self.entry.focus_set()

