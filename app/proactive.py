"""Proactive small-talk scheduler.

A compact Python port of the useful parts of ``dsh-speak-up``: interval
rolling, quiet hours, cooldown, a "miss bonus" that raises the next chance,
and a dry-run preview bubble.  When a roll succeeds in live mode the pet asks
its existing LLM for a context-aware opening line.
"""
from __future__ import annotations

import json
import os
import random
import time
from typing import Any

from .paths import json_dir


# Local sample openers for trial mode.  They are shown as a speech bubble so
# the user can check the bubble/rhythm without calling a model or sending
# anything into the chat history.
_PREVIEW_LINES = (
    "大肥鱼想问问，今天过得怎么样呀？",
    "忙了这么久，要不要休息一下？",
    "大肥鱼刚刚吐了个泡泡，想你了～",
    "要不要陪大肥鱼聊一小会儿？",
    "今天也要好好吃饭、好好休息哦。",
    "大肥鱼在这里，想说话的时候随时叫我～",
)


class ProactiveChat:
    def __init__(self, app) -> None:
        self.app = app
        self.cfg = app.cfg
        self.path = json_dir() / "pet_proactive.json"
        self._state = self._load()
        self._last_check = 0.0
        # Don't fire immediately on the first launch after enabling: give the
        # user one interval of quiet, and treat startup as recent activity.
        now = time.time()
        if self._state["last_attempt"] <= 0:
            self._state["last_attempt"] = now
        if self._state["last_activity"] <= 0:
            self._state["last_activity"] = now
        self._save()

    # ---------------------------------------------------------------- storage
    def _load(self) -> dict[str, Any]:
        raw: Any = None
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                raw = json.load(f)
        except (OSError, ValueError):
            raw = None
        if not isinstance(raw, dict):
            raw = {}
        records = raw.get("records")
        if not isinstance(records, list):
            records = []
        return {
            "last_attempt": float(raw.get("last_attempt", 0) or 0),
            "last_spoke": float(raw.get("last_spoke", 0) or 0),
            "last_activity": float(raw.get("last_activity", 0) or 0),
            "misses": max(0, int(raw.get("misses", 0) or 0)),
            "records": records[-40:],
        }

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._state, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
        except OSError:
            pass

    # ------------------------------------------------------------------ config
    @property
    def enabled(self) -> bool:
        return bool(self.cfg.get("proactive.enabled", False))

    @property
    def dry_run(self) -> bool:
        return bool(self.cfg.get("proactive.dry_run", True))

    @property
    def interval_min(self) -> int:
        try:
            return max(1, min(1440, int(self.cfg.get("proactive.interval_min", 30))))
        except (TypeError, ValueError):
            return 30

    @property
    def cooldown_min(self) -> int:
        try:
            return max(0, min(1440, int(self.cfg.get("proactive.cooldown_min", 20))))
        except (TypeError, ValueError):
            return 20

    @property
    def base_chance(self) -> float:
        try:
            return max(0.0, min(100.0, float(self.cfg.get("proactive.base_chance", 35))))
        except (TypeError, ValueError):
            return 35.0

    @property
    def miss_bonus(self) -> float:
        try:
            return max(0.0, min(100.0, float(self.cfg.get("proactive.miss_bonus", 10))))
        except (TypeError, ValueError):
            return 10.0

    @property
    def max_bonus(self) -> float:
        try:
            return max(0.0, min(100.0, float(self.cfg.get("proactive.max_bonus", 40))))
        except (TypeError, ValueError):
            return 40.0

    @property
    def quiet_start(self) -> int:
        try:
            return max(0, min(23, int(self.cfg.get("proactive.quiet_start", 1))))
        except (TypeError, ValueError):
            return 1

    @property
    def quiet_end(self) -> int:
        try:
            return max(0, min(23, int(self.cfg.get("proactive.quiet_end", 8))))
        except (TypeError, ValueError):
            return 8

    @property
    def quiet_start_minute(self) -> int:
        try:
            return max(0, min(59, int(self.cfg.get("proactive.quiet_start_minute", 0))))
        except (TypeError, ValueError):
            return 0

    @property
    def quiet_end_minute(self) -> int:
        try:
            return max(0, min(59, int(self.cfg.get("proactive.quiet_end_minute", 0))))
        except (TypeError, ValueError):
            return 0

    # ------------------------------------------------------------------- state
    def hit_chance(self) -> float:
        return min(100.0, self.base_chance + min(self.max_bonus, self.miss_bonus * self._state["misses"]))

    def in_quiet_hours(self, now: float | None = None) -> bool:
        start = self.quiet_start * 60 + self.quiet_start_minute
        end = self.quiet_end * 60 + self.quiet_end_minute
        if start == end:
            return False
        local = time.localtime(now or time.time())
        current = local.tm_hour * 60 + local.tm_min
        if start < end:
            return start <= current < end
        return current >= start or current < end

    def _blocked(self, now: float) -> str:
        if not self.enabled:
            return "未启用"
        if self.app._quitting:
            return "正在退出"
        if bool(self.cfg.get("behavior.do_not_disturb", False)):
            return "免打扰"
        if getattr(self.app.brain, "sleeping", False):
            return "宠物在睡觉"
        if not getattr(self.app.brain, "visible", True):
            return "宠物隐藏"
        if self.in_quiet_hours(now):
            return "安静时段"
        chat = getattr(self.app, "chat", None)
        if chat is not None and getattr(chat, "visible", False) and getattr(chat, "_busy", False):
            return "正在回复"
        if getattr(self.app.llm, "_busy", False):
            return "模型忙碌"
        return ""

    def _record(self, result: str, chance: float, roll: float, detail: str = "") -> None:
        self._state["records"].append({
            "at": time.time(),
            "result": str(result),
            "chance": round(float(chance), 1),
            "roll": round(float(roll) * 100.0, 1),
            "misses": int(self._state["misses"]),
            "detail": str(detail)[:120],
        })
        self._state["records"] = self._state["records"][-40:]

    def _notify_ui(self) -> None:
        try:
            panel = getattr(self.app, "settings", None)
            if panel is not None:
                panel.refresh_memory_panel()
        except Exception:
            pass

    def note_activity(self, now: float | None = None) -> None:
        """A real conversation happened; restart the cooldown window."""
        self._state["last_activity"] = float(now or time.time())
        self._save()

    def _preview_text(self) -> str:
        return random.choice(_PREVIEW_LINES)

    def tick(self, now: float | None = None, force: bool = False,
             *, speak_preview: bool = False) -> bool:
        """Return True only when a real (non-dry-run) opening was requested."""
        now = float(now or time.time())
        if now - self._last_check < 1.0 and not force:
            return False
        self._last_check = now
        blocked = self._blocked(now)
        if blocked:
            if force:
                self._record("跳过：" + blocked, self.hit_chance(), 0.0, blocked)
                self._save()
                self._notify_ui()
            return False
        if not force:
            if now - self._state["last_attempt"] < self.interval_min * 60:
                return False
            last = max(self._state["last_spoke"], self._state["last_activity"])
            if self.cooldown_min > 0 and now - last < self.cooldown_min * 60:
                return False
        chance = self.hit_chance()
        roll = random.random()
        self._state["last_attempt"] = now
        if roll * 100.0 >= chance:
            self._state["misses"] += 1
            self._record("未命中", chance, roll)
            self._save()
            self._notify_ui()
            return False
        self._state["misses"] = 0
        if self.dry_run:
            self._record("试运行命中（预览气泡）", chance, roll, "主动搭话")
            preview = self._preview_text()
            try:
                self.app.brain.say(preview, 8)
            except Exception:
                pass
            try:
                # Manual "搭话测试" voices the same preview text as the bubble;
                # scheduled trial hits stay silent like 1.0.
                if speak_preview:
                    self.app.speak_text(preview)
            except Exception:
                pass
            self._save()
            self._notify_ui()
            return False
        self._state["last_spoke"] = now
        self._record("已触发", chance, roll, "主动搭话")
        self._save()
        self._notify_ui()
        try:
            self.app.start_proactive_chat()
        except Exception:
            pass
        return True

    def try_now(self) -> None:
        self._state["last_attempt"] = 0
        self.tick(force=True, speak_preview=True)

    def records(self, limit: int = 12) -> list[dict]:
        return list(self._state.get("records", []))[-max(1, int(limit)):][::-1]

    def status_text(self) -> str:
        if not self.enabled:
            return "主动搭话：未启用"
        mode = "试运行" if self.dry_run else "正式"
        return (f"主动搭话：{mode} · 下次判定约 {self.interval_min} 分钟 · "
                f"命中率 {self.hit_chance():.0f}% · 连未中 {self._state['misses']} 次")

    def reset_records(self) -> None:
        self._state["records"] = []
        self._state["misses"] = 0
        self._state["last_attempt"] = 0
        self._save()
