"""Pet behaviour: floating physics, interactions, stats and reminders."""
from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass

from .config import Config, Stats, SPEAK_INTERVALS


CLICK_LINES = [
    "嘿嘿，好痒呀～",
    "大肥鱼在这里陪你！",
    "今天也要开开心心的哦。",
    "摸摸头会长大的！",
    "咕噜咕噜……舒服～",
    "要不要一起偷个懒？",
]
HUNGRY_LINES = [
    "肚子咕咕叫了……有白米饭吗？",
    "饿饿，大肥鱼想吃白米饭。",
    "再不喂我，我就要饿扁啦！",
]
TIRED_LINES = [
    "眼皮好重……大肥鱼想睡觉了。",
    "呼……让我眯一会儿。",
]
BORED_LINES = [
    "有点无聊，陪我玩一下嘛～",
    "你可以跟我聊聊天呀。",
]
FEED_LINES = [
    "白米饭！啊呜——好吃！",
    "谢谢投喂，大肥鱼满血复活！",
    "呼噜呼噜，太香啦～",
]
WATER_LINES = [
    "咕噜咕噜，喝水啦～",
    "吨吨吨，水好甜！",
    "喝口水，继续陪你～",
]
PLAY_LINES = [
    "哇——飞起来啦！再来一次！",
    "好玩好玩！大肥鱼最厉害了！",
]
SLEEP_LINES = [
    "那我先睡一会儿，晚安……",
    "呼噜呼噜……",
]
WAKE_LINES = [
    "唔……我醒啦。",
    "睡饱啦，精神满满！",
]
GREETINGS = [
    "早上好呀，今天也要元气满满！",
    "欢迎回来，大肥鱼一直在这里等你。",
    "嗨！摸摸我嘛～",
]


@dataclass
class Motion:
    x: float
    y: float
    vx: float = 0.0
    vy: float = 0.0


SAFE_BOTTOM = 48

# Seven short-lived emotions layered on top of the persistent core mood.
EMOTION_LABELS = {
    "happy": "开心",
    "sad": "难过",
    "angry": "生气",
    "shy": "害羞",
    "surprised": "惊讶",
    "sleepy": "困倦",
    "curious": "好奇",
}
EMOTION_DURATION = 120.0

DEFAULT_CHAT_ACTION = "聊天-悠闲哼歌"
EMOTION_CHAT_ACTIONS = {
    "happy": "开心-得意炫耀转圈",
    "sad": "难过-心疼捂胸口",
    "angry": "生气-打滚原地",
    "shy": "害羞-感动抹泪",
    "surprised": "惊讶-梳理鲸鱼尾巴",
    "sleepy": "困倦-沙发打瞌睡",
    "curious": "好奇-轻快摇摆舞",
}


class PetBrain:
    """Owns the pet's window position, expression state and needs."""

    def __init__(self, cfg: Config, stats: Stats, renderer, screen: tuple[int, int, int, int]) -> None:
        self.cfg = cfg
        self.stats = stats
        self.renderer = renderer
        self.screen = screen
        self.scale = float(cfg.get("appearance.scale", 1.0))
        w, h = renderer.size
        self.w, self.h = w, h
        self.pos = Motion(*self._initial_position(screen, w, h))
        self.state = "idle"
        self.state_until = 0.0
        self.sleeping = False
        self.dragging = False
        self._drag_offset = (0.0, 0.0)
        self._samples: list[tuple[float, float, float]] = []
        self.speech_text: str | None = None
        self.speech_until = 0.0
        self.last_interaction = time.time()
        self._last_click = 0.0
        self._rapid_clicks = 0
        self._last_click_action: str | None = None
        self._last_feed = 0.0
        self._last_play = 0.0
        self._next_rest = 0.0
        self._last_bark = 0.0
        self.bubble_seconds = max(10.0, min(200.0, float(cfg.get("appearance.bubble_seconds", 10.0))))
        self.do_not_disturb = bool(cfg.get("behavior.do_not_disturb", False))
        self.speak_interval = max(0, min(len(SPEAK_INTERVALS) - 1,
                                         int(cfg.get("behavior.speak_interval", 1))))
        low, high = self._speak_minutes()
        self._next_idle_chat = time.time() + random.uniform(low, high) * 60
        self._last_tick = time.time()
        self._throw_until = 0.0
        self.visible = True
        self.facing = -1
        self.messages: list[str] = []
        self.emotion_key = ""
        self.emotion_label = ""
        self.emotion_until = 0.0
        if self.pos is None:
            raise RuntimeError("no position")

    # ------------------------------------------------------------- geometry
    @staticmethod
    def _initial_position(screen, w, h):
        sx, sy, sw, sh = screen
        x = sx + sw - w - 60
        y = sy + sh - h - SAFE_BOTTOM
        return max(sx, x), max(sy, y)

    def set_screen(self, screen) -> None:
        self.screen = screen
        self.clamp()

    def set_scale(self, scale: float) -> None:
        old_center = (self.pos.x + self.w / 2, self.pos.y + self.h - self.renderer.pet_size[1] / 2)
        self.scale = scale
        self.w, self.h = self.renderer.size
        self.pos.x = old_center[0] - self.w / 2
        self.pos.y = old_center[1] - (self.h - self.renderer.pet_size[1] / 2)
        self.clamp()

    def center(self) -> tuple[float, float]:
        pet_h = self.renderer.pet_size[1]
        return self.pos.x + self.w / 2, self.pos.y + self.h - pet_h / 2

    def clamp(self) -> None:
        sx, sy, sw, sh = self.screen
        self.pos.x = min(max(self.pos.x, sx), sx + sw - self.w)
        self.pos.y = min(max(self.pos.y, sy), sy + sh - self.h - SAFE_BOTTOM)

    def hit(self, lx: int, ly: int, bitmap) -> bool:
        return bitmap.hit(lx, ly)

    # ------------------------------------------------------------- speech
    def say(self, text: str, duration: float | None = None) -> None:
        text = (text or "").strip()
        if not text:
            return
        self.speech_text = text
        # Explicit durations are used when animation timing must match the
        # bubble (e.g. reminders); otherwise the configured dwell time applies.
        dwell = self.bubble_seconds if duration is None else max(1.0, float(duration))
        self.speech_until = time.time() + dwell
        self.messages.append(text)

    def set_emotion(self, key: str, seconds: float = EMOTION_DURATION) -> None:
        key = str(key)
        if key not in EMOTION_LABELS:
            return
        self.emotion_key = key
        self.emotion_label = EMOTION_LABELS[key]
        self.emotion_until = time.time() + max(5.0, float(seconds))
        self.last_interaction = time.time()
        state = "happy" if key in ("happy", "curious") else ("rest" if key == "sleepy" else "talk")
        try:
            self.set_state(state, min(3.5, max(1.0, float(seconds))))
        except Exception:
            pass

    def clear_emotion(self) -> None:
        self.emotion_key = ""
        self.emotion_label = ""
        self.emotion_until = 0.0

    def current_emotion(self) -> str:
        if self.emotion_key and time.time() >= self.emotion_until:
            self.clear_emotion()
        return self.emotion_label

    def _speak_minutes(self) -> tuple[float, float]:
        _, low, high = SPEAK_INTERVALS[self.speak_interval]
        return float(low), float(high)

    def set_bubble_seconds(self, seconds: float) -> None:
        self.bubble_seconds = max(10.0, min(200.0, float(seconds)))
        if self.speech_text:
            self.speech_until = time.time() + self.bubble_seconds

    def set_do_not_disturb(self, enabled: bool) -> None:
        self.do_not_disturb = bool(enabled)
        if self.do_not_disturb:
            self.clear_speech()

    def set_speak_interval(self, index: int) -> None:
        self.speak_interval = max(0, min(len(SPEAK_INTERVALS) - 1, int(index)))
        low, high = self._speak_minutes()
        self._next_idle_chat = time.time() + random.uniform(low, high) * 60

    @property
    def current_speech(self) -> str | None:
        if self.speech_text and time.time() < self.speech_until:
            return self.speech_text
        return None

    def clear_speech(self) -> None:
        self.speech_text = None
        self.speech_until = 0

    # ------------------------------------------------------------ actions
    def wake(self) -> None:
        if not self.sleeping:
            return
        self.sleeping = False
        self.set_state("idle", 0.1)
        self.say(random.choice(WAKE_LINES))
        self.stats.add(mood=4)

    def sleep(self) -> None:
        if self.sleeping:
            return
        self.sleeping = True
        self.set_state("sleep", 1e9)
        self.say(random.choice(SLEEP_LINES))
        self.stats.add(mood=2)

    def toggle_sleep(self) -> None:
        if self.sleeping:
            self.wake()
        else:
            self.sleep()

    def pet_head(self) -> None:
        now = time.time()
        if self.sleeping:
            self.wake()
            return
        gap = now - self._last_click
        if self._last_click and gap < 60.0:
            self._rapid_clicks += 1
        else:
            self._rapid_clicks = 1
        self._last_click = now
        self.last_interaction = now

        wave = "点击回应-元气挥手"
        shy = "点击回应-害羞惊讶"
        angry = "点击回应-傲娇生气"
        if self._rapid_clicks >= 3:
            action, state = angry, "pet_angry"
        elif self._last_click_action in (wave, shy):
            action = shy if self._last_click_action == wave else wave
            state = "pet_shy" if action == shy else "pet_wave"
        else:
            action = random.choice((wave, shy))
            state = "pet_shy" if action == shy else "pet_wave"
        self._last_click_action = action
        self.set_state(state, 10.0)
        self.say(random.choice(CLICK_LINES))
        self.stats.add(mood=5, affection=1.0)

    def feed(self) -> bool:
        if self.sleeping:
            self.wake()
        self._last_feed = time.time()
        self.last_interaction = time.time()
        self.set_state("eat", 10.0)
        self.say(random.choice(FEED_LINES))
        self.stats.add(hunger=35, affection=0.5)
        return True

    def drink(self) -> bool:
        if self.sleeping:
            self.wake()
        self.last_interaction = time.time()
        self.set_state("drink", 9.5)
        self.say(random.choice(WATER_LINES), 3.0)
        self.stats.add(hunger=5, affection=0.1)
        return True

    def play(self) -> bool:
        if self.stats["hunger"] <= 0:
            self.say("大肥鱼没有力气陪你玩耍了", 3.0)
            return False
        now = time.time()
        if now - self._last_play < 12:
            self.say("休息一下再玩嘛，大肥鱼有点喘～", 3.0)
            return False
        if self.sleeping:
            self.wake()
        self._last_play = now
        self.last_interaction = now
        self.set_state("happy", 2.6)
        self.say(random.choice(PLAY_LINES))
        self.stats.add(mood=13, affection=0.8)
        return True

    def chat_reaction(self) -> None:
        self.last_interaction = time.time()
        self.current_emotion()  # Expire a finished short-term emotion first.
        action = EMOTION_CHAT_ACTIONS.get(self.emotion_key, DEFAULT_CHAT_ACTION)
        try:
            actions = self.renderer.actions
            if not actions.has(action):
                action = DEFAULT_CHAT_ACTION if actions.has(DEFAULT_CHAT_ACTION) else ""
        except Exception:
            action = DEFAULT_CHAT_ACTION
        if action:
            try:
                seconds = max(1.0, min(12.0, self.renderer.actions.duration(action)))
            except Exception:
                seconds = 2.4
            self.set_state(f"preview::{action}", seconds + 0.15)
        else:
            self.set_state("talk", 2.2)
        self.stats.add(affection=0.35)

    def set_state(self, state: str, seconds: float) -> None:
        self.state = state
        self.state_until = time.time() + seconds

    # ------------------------------------------------------------- dragging
    def start_drag(self, cursor: tuple[int, int]) -> None:
        self.dragging = True
        self.last_interaction = time.time()
        self._throw_until = 0
        self.pos.vx = self.pos.vy = 0
        self._drag_offset = (self.pos.x - cursor[0], self.pos.y - cursor[1])
        self._samples = [(time.time(), float(cursor[0]), float(cursor[1]))]
        self.set_state("drag", 1e9)
        self.clear_speech()

    def drag_to(self, cursor: tuple[int, int]) -> None:
        if not self.dragging:
            return
        if abs(cursor[0] - (self.pos.x + self._drag_offset[0])) > 4:
            self.facing = 1 if cursor[0] > self.pos.x + self.w / 2 else -1
        self.pos.x = cursor[0] + self._drag_offset[0]
        self.pos.y = cursor[1] + self._drag_offset[1]
        self._samples.append((time.time(), float(cursor[0]), float(cursor[1])))
        if len(self._samples) > 8:
            self._samples.pop(0)

    def end_drag(self) -> None:
        if not self.dragging:
            return
        self.dragging = False
        now = time.time()
        vx = vy = 0.0
        if self._samples:
            recent = [s for s in self._samples if now - s[0] < 0.18]
            if len(recent) >= 2:
                t0, x0, y0 = recent[0]
                t1, x1, y1 = recent[-1]
                dt = max(0.03, t1 - t0)
                vx = (x1 - x0) / dt
                vy = (y1 - y0) / dt
        speed = math.hypot(vx, vy)
        if speed > 260:
            cap = 2400.0
            factor = min(1.0, cap / speed)
            self.pos.vx = vx * factor
            self.pos.vy = vy * factor
            self._throw_until = now + 2.2
            self.set_state("idle", 0.1)
            self.say("哇啊啊——", 1.6)
        else:
            self.pos.vx = self.pos.vy = 0
            self.set_state("idle", 0.1)

    # ---------------------------------------------------------------- update
    def update(self, dt: float, now: float | None = None) -> None:
        now = now or time.time()
        dt = max(0.0, min(0.2, dt))
        if not self.dragging:
            self._physics(dt)
        if now >= self.state_until and not self.sleeping and not self.dragging:
            self.state = "idle"
        if (self.state == "idle" and not self.dragging and not self.current_speech
                and now - self.last_interaction > 25 and now >= self._next_rest):
            self.set_state("rest", 12.0)
            self._next_rest = now + 45.0
        if self.speech_text and now >= self.speech_until:
            self.speech_text = None
        if self.emotion_key and now >= self.emotion_until:
            self.clear_emotion()
        self._auto_barks(now)
        self._idle_chat(now)

    def _physics(self, dt: float) -> None:
        sx, sy, sw, sh = self.screen
        max_x = sx + sw - self.w
        max_y = sy + sh - self.h
        speed = math.hypot(self.pos.vx, self.pos.vy)

        if speed > 1 or self._throw_until > time.time():
            if abs(self.pos.vx) > 30:
                self.facing = 1 if self.pos.vx > 0 else -1
            self.pos.x += self.pos.vx * dt
            self.pos.y += self.pos.vy * dt
            damp = math.exp(-2.6 * dt)
            self.pos.vx *= damp
            self.pos.vy *= damp
            bounced = False
            if self.pos.x < sx:
                self.pos.x = sx
                self.pos.vx = abs(self.pos.vx) * 0.55
                bounced = True
            elif self.pos.x > max_x:
                self.pos.x = max_x
                self.pos.vx = -abs(self.pos.vx) * 0.55
                bounced = True
            if self.pos.y < sy:
                self.pos.y = sy
                self.pos.vy = abs(self.pos.vy) * 0.55
                bounced = True
            elif self.pos.y > max_y:
                self.pos.y = max_y
                self.pos.vy = -abs(self.pos.vy) * 0.55
                bounced = True
            return

        if self.sleeping:
            # gentle breathing drift
            cx, cy = self.center()
            self.pos.x += math.sin(time.time() * 0.5) * 3 * dt
            return

    # ------------------------------------------------------------- ambience
    def _auto_barks(self, now: float) -> None:
        if self.do_not_disturb or self.sleeping or self.dragging:
            return
        if now - self._last_bark < 600:
            return
        if self.current_speech:
            return
        if self.stats["hunger"] < 22:
            self.say(random.choice(HUNGRY_LINES), 6)
            self._last_bark = now
        elif self.stats["mood"] < 24:
            self.say(random.choice(BORED_LINES), 6)
            self._last_bark = now

    def _idle_chat(self, now: float) -> None:
        low, high = self._speak_minutes()
        # When the new proactive scheduler is enabled, let it own unprompted
        # openings instead of also firing the old canned greeting lines.
        if bool(self.cfg.get("proactive.enabled", False)):
            self._next_idle_chat = now + random.uniform(low, high) * 60
            return
        if self.do_not_disturb:
            self._next_idle_chat = now + random.uniform(low, high) * 60
            return
        if now < self._next_idle_chat:
            return
        self._next_idle_chat = now + random.uniform(low, high) * 60
        if self.sleeping or self.dragging or self.current_speech:
            return
        if random.random() < 0.55:
            self.say(random.choice(GREETINGS), 6)

    def greeting(self) -> None:
        if self.do_not_disturb:
            return
        hour = time.localtime().tm_hour
        if hour < 5:
            text = "这么晚还没睡呀？大肥鱼陪你。"
        elif hour < 11:
            text = random.choice(GREETINGS)
        elif hour < 18:
            text = "下午好！要不要摸摸鱼？"
        else:
            text = "晚上好呀，今天辛苦了。"
        self.say(text, 6)

    # ------------------------------------------------------------ reminders
    def due_reminders(self, now: float | None = None) -> list[dict]:
        return self.cfg.due_reminders(now)

    def context(self) -> dict:
        h = time.localtime().tm_hour
        part = "凌晨" if h < 5 else "早上" if h < 11 else "中午" if h < 13 else "下午" if h < 18 else "晚上"
        return {
            "hunger": round(self.stats["hunger"]),
            "mood": round(self.stats["mood"]),
            "affection": round(self.stats["affection"]),
            "emotion": self.current_emotion() or "平静",
            "emotion_key": self.emotion_key,
            "sleeping": self.sleeping,
            "time_of_day": part,
        }
