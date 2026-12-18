"""Persistent configuration, stats, reminders and chat history."""
from __future__ import annotations

import copy
import json
import os
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from .paths import json_dir

# 4: chat.local.gpu_index / gpu_name（多显卡选择）加入。
# 7: 内置两条默认提醒，只在首次安装或首次升级时补种一次。
# 旧配置只补新键并保留全部既有设置，迁移是无损的。
CONFIG_VERSION = 7
SCALE_BASE = 0.70
SCALE_MIN_PCT = 30
SCALE_MAX_PCT = 150
SCALE_MIN = SCALE_BASE * SCALE_MIN_PCT / 100.0
SCALE_MAX = SCALE_BASE * SCALE_MAX_PCT / 100.0


def normalize_quiet_minute(value: Any) -> int:
    """Map a minute value to the 10-minute, 0-60 quiet-time selector grid."""
    try:
        minute = max(0, min(60, int(value)))
    except (TypeError, ValueError):
        return 0
    return min(60, ((minute + 5) // 10) * 10)

# Maximum text-processing budgets. Keep these in one place so the chat,
# LLM, document reader and history archive stay in sync.
MAX_INPUT_CHARS = 2000
MAX_REPLY_TOKENS = 1024
CHAT_HISTORY_MESSAGES = 20
CHAT_CONTEXT_TOKENS = 16384
DOCUMENT_MAX_CHARS = 16000
HISTORY_ARCHIVE_LIMIT = 200

# 默认提醒模板。是否补种由 reminder_defaults.handled 控制：用户删掉后
# 后续版本不会自动加回；DEFAULTS["reminders"] 必须保持为空，避免数据损坏
# 或旧配置合并时绕过删除记录、反复复活默认提醒。
DEFAULT_REMINDERS: list[dict[str, Any]] = [
    {
        "id": "builtin-water",
        "label": "喝水提醒",
        "mode": "interval",
        "minutes": 30,
        "time": "",
        "message": "该喝水啦，咕噜咕噜～",
        "enabled": True,
    },
    {
        "id": "builtin-standup",
        "label": "活动提醒",
        "mode": "interval",
        "minutes": 60,
        "time": "",
        "message": "已经坐下很长时间了，该起立活动活动了～",
        "enabled": True,
    },
]

DEFAULTS: dict[str, Any] = {
    "version": CONFIG_VERSION,
    "appearance": {
        "scale": SCALE_BASE,
        "always_on_top": True,
        "hide_from_capture": False,
        "chat_stickers": True,
        "show_bubbles": True,
        "bubble_scale": 1.0,
        "bubble_seconds": 60.0,
        "tray_pos": None,
    },
    "voice": {
        "enabled": True,
        "volume": 55,
        "rate": 0,
        "backend": "piper",
        "piper_voice": "huayan-medium",
        # CosyVoice2：独立本地服务，通过 HTTP 调用
        "cosyvoice_device": "cpu",
        "cosyvoice_url": "http://127.0.0.1:50121",
        "cosyvoice_speaker": "",
        "cosyvoice_speed": 1.0,
        # MeloTTS：独立本地服务，通过 HTTP 调用；首次加载自动下载模型
        "melotts_voice": "ZH_FEMALE",
        "melotts_url": "http://127.0.0.1:50123",
    },
    "behavior": {
        "sound": True,
        "autostart": False,
        "hidden": False,
        "do_not_disturb": False,
        "auto_action": True,
        "speak_interval": 1,
        "action_interval": 60.0,
        "action_ranges": [],
    },
    "window": {
        "pos": None,
    },
    "chat": {
        "network_enabled": True,
        "engine": "auto",  # auto | online | local | offline
        "online": {
            "base_url": "https://api.deepseek.com/v1",
            "api_key": "",
            "model": "deepseek-chat",
        },
        "local": {
            "gguf_path": "",
            "gguf_dir": "",
            "vision_gguf_path": "",
            "mmproj_path": "",
            "port": 18080,
            "ctx": CHAT_CONTEXT_TOKENS,
            "threads": 0,
            "memory_mb": 2048,
            "gpu_mb": 0,
            "memory_auto": True,
            "gpu_auto": True,
            "gpu_layers": 0,
            # -1 = 自动：优先「不在驱动显示器」的独显，其次显存最大的独显。
            "gpu_index": -1,
            "gpu_name": "",
        },
    },
    "link": {
        # Desktop-side association mode.  The Android client is developed
        # separately; this side owns the LAN pairing service and device store.
        "enabled": False,
        "port": 51500,
        "devices": [],
    },
    "memory": {
        "enabled": True,
        "auto_learn": True,
        "recall": True,
        "half_life_days": 30,
        "daily_limit": 8,
        "max_recall": 6,
        "max_chars": 800,
    },
    "proactive": {
        "enabled": False,
        "dry_run": True,
        "interval_min": 30,
        "cooldown_min": 20,
        "base_chance": 35,
        "miss_bonus": 10,
        "max_bonus": 40,
        "quiet_start": 1,
        "quiet_end": 8,
        "quiet_start_minute": 0,
        "quiet_end_minute": 0,
    },
    "reminders": [],
    "reminder_defaults": {"handled": []},
    "personas": [],
    "active_persona": "",
    "stats": {
        "hunger": 99.0,
        "mood": 99.0,
        "affection": 12.0,
    },
}

STATS_FIELDS = ("hunger", "mood", "affection")

# Idle speech ranges in minutes; index 1 (5-10 min) is the default.
SPEAK_INTERVALS = (
    ("说话间隔3-5分钟", 3, 5),
    ("说话间隔5-10分钟", 5, 10),
    ("说话间隔10-20分钟", 10, 20),
    ("说话间隔20-35分钟", 20, 35),
    ("说话间隔35-60分钟", 35, 60),
)
SPEAK_INTERVAL_LABELS = tuple(item[0] for item in SPEAK_INTERVALS)


def _deep_merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _read_json(path: Path, default: Any) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write_json(path: Path, data: Any) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


class Config:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (json_dir() / "config.json")
        raw = _read_json(self.path, {})
        if not isinstance(raw, dict):
            raw = {}
        self.data = _deep_merge(DEFAULTS, raw)
        # Migrate the old defaults (0.8x, 20s action gap, 20-35 min speech)
        # to the new baseline without changing non-default user choices.
        try:
            old_version = int(raw.get("version", 1) or 1)
        except Exception:
            old_version = 1
        migrated = False
        if old_version < 3:
            self._migrate_v3_defaults()
            migrated = True
        if old_version < 5:
            self._migrate_v5_defaults()
            migrated = True
        if old_version < 6:
            self._migrate_v6_vision()
            migrated = True
        self._ensure_local_gpu()
        reminders_changed = self._normalize_reminders()
        reminders_changed = self._seed_default_reminders() or reminders_changed
        self._ensure_reminder_state()
        self._ensure_persona_state()
        # "Follow mouse" was removed; drop its old cached setting once.
        behavior = self.data.setdefault("behavior", {})
        removed_follow = "follow_cursor" in behavior
        behavior.pop("follow_cursor", None)
        if old_version < CONFIG_VERSION or migrated or reminders_changed or removed_follow:
            self.data["version"] = CONFIG_VERSION
            try:
                self.save()
            except Exception:
                pass

    def _migrate_v3_defaults(self) -> None:
        """Normalize the pre-v3 defaults (0.8x scale, 20s gap…) once."""
        appearance = self.data.setdefault("appearance", {})
        behavior = self.data.setdefault("behavior", {})
        try:
            if abs(float(appearance.get("scale", SCALE_BASE)) - 0.8) < 1e-6:
                appearance["scale"] = SCALE_BASE
        except Exception:
            appearance["scale"] = SCALE_BASE
        try:
            if abs(float(behavior.get("action_interval", 60.0)) - 20.0) < 1e-6:
                behavior["action_interval"] = 60.0
        except Exception:
            behavior["action_interval"] = 60.0
        if int(behavior.get("speak_interval", 1) or 1) == 3:
            behavior["speak_interval"] = 1
        voice = self.data.setdefault("voice", {})
        try:
            if int(voice.get("volume", 55)) == 80:
                voice["volume"] = 55
        except Exception:
            voice["volume"] = 55

    def _migrate_v5_defaults(self) -> None:
        """Apply the v5 defaults: 60s bubble dwell and no SAPI dropdown item."""
        appearance = self.data.setdefault("appearance", {})
        try:
            seconds = float(appearance.get("bubble_seconds", 60.0))
        except Exception:
            seconds = 60.0
        # 10 seconds was the old default; move it to the new 60-second default.
        if abs(seconds - 10.0) < 1e-6:
            seconds = 60.0
        appearance["bubble_seconds"] = max(10.0, min(120.0, seconds))
        voice = self.data.setdefault("voice", {})
        backend = str(voice.get("backend", "piper") or "piper").lower()
        if backend not in ("piper", "cosyvoice", "melotts"):
            backend = "piper"
        voice["backend"] = backend

    def _migrate_v6_vision(self) -> None:
        """Older vision setups stored their main GGUF in the text field."""
        local = self.data.setdefault("chat", {}).setdefault("local", {})
        if not isinstance(local, dict):
            return
        mmproj = str(local.get("mmproj_path") or "").strip()
        gguf = str(local.get("gguf_path") or "").strip()
        vision = str(local.get("vision_gguf_path") or "").strip()
        if mmproj and gguf and not vision:
            local["vision_gguf_path"] = gguf

    def _ensure_local_gpu(self) -> None:
        """Keep ``chat.local.gpu_index`` / ``gpu_name`` well-typed on load."""
        local = self.data.setdefault("chat", {}).setdefault("local", {})
        if not isinstance(local, dict):  # corrupt config: rebuild the node
            local = {}
            self.data["chat"]["local"] = local
        try:
            index = int(local.get("gpu_index", -1))
        except Exception:
            index = -1
        local["gpu_index"] = index if index >= -1 else -1
        try:
            name = str(local.get("gpu_name") or "").strip()
        except Exception:
            name = ""
        local["gpu_name"] = name[:120]

    # -- personas -------------------------------------------------------
    def _ensure_persona_state(self) -> None:
        if not isinstance(self.data.get("personas"), list):
            self.data["personas"] = []
        cleaned = []
        for item in self.data["personas"]:
            if not isinstance(item, dict):
                continue
            item.setdefault("id", uuid.uuid4().hex[:8])
            item.setdefault("name", "人设")
            item.setdefault("detail", "")
            item.setdefault("created_at", time.time())
            cleaned.append(item)
        self.data["personas"] = cleaned
        active = str(self.data.get("active_persona") or "")
        if active and not any(str(p.get("id")) == active for p in cleaned):
            active = ""
        self.data["active_persona"] = active

    def persona(self, pid: str) -> dict | None:
        for item in self.data.get("personas", []):
            if str(item.get("id")) == str(pid):
                return item
        return None

    def active_persona_data(self) -> dict | None:
        return self.persona(str(self.data.get("active_persona") or ""))

    def add_persona(self, name: str, detail: str) -> dict:
        item = {
            "id": uuid.uuid4().hex[:8],
            "name": str(name).strip() or "新人设",
            "detail": str(detail).strip(),
            "created_at": time.time(),
        }
        self.data.setdefault("personas", []).append(item)
        return item

    def update_persona(self, pid: str, name: str, detail: str) -> None:
        item = self.persona(pid)
        if item is None:
            return
        item["name"] = str(name).strip() or "新人设"
        item["detail"] = str(detail).strip()

    def remove_persona(self, pid: str) -> None:
        self.data["personas"] = [p for p in self.data.get("personas", [])
                                 if str(p.get("id")) != str(pid)]
        if str(self.data.get("active_persona") or "") == str(pid):
            self.data["active_persona"] = ""

    def set_active_persona(self, pid: str) -> None:
        self.data["active_persona"] = str(pid) if self.persona(str(pid)) else ""

    # -- generic access -------------------------------------------------
    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self.data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, dotted: str, value: Any) -> None:
        parts = dotted.split(".")
        node = self.data
        for part in parts[:-1]:
            nxt = node.get(part)
            if not isinstance(nxt, dict):
                nxt = {}
                node[part] = nxt
            node = nxt
        node[parts[-1]] = value

    def save(self) -> None:
        _write_json(self.path, self.data)

    # -- local GPU selection --------------------------------------------
    def local_gpu_index(self) -> int:
        """Saved card choice; ``-1`` means "auto" (largest idle discrete GPU)."""
        try:
            value = int(self.data.get("chat", {}).get("local", {})
                        .get("gpu_index", -1))
        except Exception:
            return -1
        return value if value >= -1 else -1

    def local_gpu_name(self) -> str:
        """Card name remembered alongside the index, for settings display."""
        try:
            value = self.data.get("chat", {}).get("local", {}).get("gpu_name", "")
        except Exception:
            return ""
        return str(value or "").strip()

    def set_local_gpu(self, index: int, name: str = "") -> None:
        """Persist the GPU choice safely (callers still call :meth:`save`)."""
        try:
            value = int(index)
        except Exception:
            value = -1
        self.data.setdefault("chat", {}).setdefault("local", {})["gpu_index"] = (
            value if value >= -1 else -1)
        if name:
            try:
                self.data["chat"]["local"]["gpu_name"] = str(name).strip()[:120]
            except Exception:
                self.data["chat"]["local"]["gpu_name"] = ""

    # -- reminders ------------------------------------------------------
    @staticmethod
    def _next_fixed_due(time_text: str, now: float | None = None) -> float:
        try:
            hour, minute = (int(part) for part in str(time_text).split(":", 1))
            hour = max(0, min(23, hour))
            minute = max(0, min(59, minute))
        except Exception:
            hour, minute = 9, 0
        now_dt = datetime.fromtimestamp(now if now is not None else time.time())
        target = now_dt.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if target <= now_dt:
            target += timedelta(days=1)
        return target.timestamp()

    def _ensure_reminder_state(self) -> None:
        now = time.time()
        for r in self.data["reminders"]:
            if not isinstance(r, dict):
                continue
            r.setdefault("id", uuid.uuid4().hex[:8])
            r.setdefault("label", "提醒")
            mode = str(r.get("mode") or "interval")
            r["mode"] = "fixed" if mode == "fixed" else "interval"
            r.setdefault("message", "休息一下吧～")
            r.setdefault("enabled", True)
            if r["mode"] == "fixed":
                r.setdefault("time", "09:00")
                if not r.get("next_due"):
                    r["next_due"] = self._next_fixed_due(str(r.get("time", "09:00")), now)
            else:
                r.setdefault("minutes", 45)
                if not r.get("next_due"):
                    r["next_due"] = now + max(1, int(r.get("minutes", 45))) * 60

    def _normalize_reminders(self) -> bool:
        """Drop malformed entries and the old built-in water/standup ids."""
        raw = self.data.get("reminders")
        was_list = isinstance(raw, list)
        items = raw if was_list else []
        legacy_ids = {"water", "standup"}
        cleaned = [
            r for r in items
            if isinstance(r, dict) and str(r.get("id", "")) not in legacy_ids
        ]
        changed = (not was_list) or len(cleaned) != len(items)
        self.data["reminders"] = cleaned
        return changed

    def _seed_default_reminders(self) -> bool:
        """Seed the built-in reminders once, without resurrecting deletes.

        An existing reminder with the same label counts as the default so
        installations that already have the two reminders are not duplicated.
        The handled marker is written even when an equivalent reminder already
        exists; deleting it later must not bring a default back.
        """
        meta = self.data.get("reminder_defaults")
        changed = False
        if not isinstance(meta, dict):
            meta = {}
            self.data["reminder_defaults"] = meta
            changed = True
        raw_handled = meta.get("handled")
        if isinstance(raw_handled, list):
            handled = {str(x) for x in raw_handled if isinstance(x, str)}
        else:
            handled = set()
            changed = True
        items = self.data.setdefault("reminders", [])
        ids = {str(r.get("id", "")) for r in items if isinstance(r, dict)}
        labels = {
            str(r.get("label", "")).strip().casefold()
            for r in items
            if isinstance(r, dict) and str(r.get("label", "")).strip()
        }
        for template in DEFAULT_REMINDERS:
            rid = str(template.get("id", ""))
            if not rid or rid in handled:
                continue
            handled.add(rid)
            changed = True
            label = str(template.get("label", "")).strip().casefold()
            if rid in ids or (label and label in labels):
                continue
            item = copy.deepcopy(template)
            items.append(item)
            ids.add(rid)
            if label:
                labels.add(label)
        normalized = sorted(handled)
        if meta.get("handled") != normalized:
            meta["handled"] = normalized
            changed = True
        return changed

    def due_reminders(self, now: float | None = None) -> list[dict]:
        now = now or time.time()
        due = []
        for r in self.data["reminders"]:
            if r.get("enabled") and float(r.get("next_due", 0)) <= now:
                due.append(r)
                if str(r.get("mode") or "interval") == "fixed":
                    r["next_due"] = self._next_fixed_due(
                        str(r.get("time", "09:00")), now)
                else:
                    r["next_due"] = now + max(1, int(r.get("minutes", 45))) * 60
        return due

    def set_reminder(self, rid: str, **changes: Any) -> None:
        for r in self.data["reminders"]:
            if r.get("id") == rid:
                r.update(changes)
                if "mode" in changes or "minutes" in changes or "time" in changes:
                    if str(r.get("mode") or "interval") == "fixed":
                        r["next_due"] = self._next_fixed_due(
                            str(r.get("time", "09:00")))
                    else:
                        r["next_due"] = time.time() + max(1, int(r.get("minutes", 45))) * 60
                return

    def add_reminder(self, label: str, minutes: int, message: str,
                     mode: str = "interval", time_text: str = "09:00") -> dict:
        fixed = str(mode) == "fixed"
        minutes = max(1, int(minutes))
        r = {
            "id": uuid.uuid4().hex[:8],
            "label": label,
            "mode": "fixed" if fixed else "interval",
            "minutes": minutes,
            "time": str(time_text) if fixed else "",
            "message": message,
            "enabled": True,
            "next_due": (self._next_fixed_due(time_text)
                         if fixed else time.time() + minutes * 60),
        }
        self.data["reminders"].append(r)
        return r

    def remove_reminder(self, rid: str) -> None:
        self.data["reminders"] = [r for r in self.data["reminders"] if r.get("id") != rid]


class Stats:
    """Hunger / mood / affection with an hourly discrete decay clock."""

    def __init__(self) -> None:
        self.path = json_dir() / "stats.json"
        self.backup_path = json_dir() / "stats.backup.json"
        self.loaded = False
        self.values = {k: float(DEFAULTS["stats"][k]) for k in STATS_FIELDS}
        self.last_ts = time.time()
        for source in (self.path, self.backup_path):
            raw = _read_json(source, {})
            if not isinstance(raw, dict) or not all(k in raw for k in STATS_FIELDS):
                continue
            try:
                values = {
                    k: max(0.0, min(100.0, float(raw[k]))) for k in STATS_FIELDS
                }
                last_ts = float(raw.get("last_ts") or time.time())
            except (TypeError, ValueError, OSError):
                continue
            self.values = values
            self.last_ts = last_ts
            self.loaded = True
            break
        self._dirty = False
        self._accum = 0.0

    def __getitem__(self, key: str) -> float:
        return self.values[key]

    def add(self, **deltas: float) -> None:
        changed = False
        for k, v in deltas.items():
            if k in self.values:
                self.values[k] = max(0.0, min(100.0, self.values[k] + v))
                self._dirty = True
                changed = True
        if changed:
            self.save()

    def tick(self, dt_seconds: float) -> None:
        self._accum += max(0.0, min(dt_seconds, 3600.0))
        changed = False
        while self._accum >= 3600.0:
            self._accum -= 3600.0
            self.values["hunger"] = max(0.0, self.values["hunger"] - 5.0)
            if self.values["hunger"] <= 0.0:
                loss = 20.0
            elif self.values["hunger"] < 50.0:
                loss = 10.0
            else:
                loss = 5.0
            self.values["mood"] = max(0.0, self.values["mood"] - loss)
            self._dirty = True
            changed = True
        if changed:
            self.save()

    def apply_elapsed(self, now: float | None = None) -> None:
        # Decay only while the pet program is running.
        self._accum = 0.0
        self.last_ts = now or time.time()

    def save(self, force: bool = False) -> None:
        if not force and not self._dirty:
            return
        payload = dict(self.values)
        payload["last_ts"] = time.time()
        _write_json(self.path, payload)
        try:
            _write_json(self.backup_path, payload)
        except OSError:
            pass
        self._dirty = False

    def set_snapshot(self, snapshot: dict) -> None:
        for key in STATS_FIELDS:
            if key in snapshot:
                try:
                    self.values[key] = max(0.0, min(100.0, float(snapshot[key])))
                except (TypeError, ValueError):
                    pass
        self._dirty = True

    def snapshot(self) -> dict[str, float]:
        return dict(self.values)


class History:
    def __init__(self, limit: int = HISTORY_ARCHIVE_LIMIT) -> None:
        self.path = json_dir() / "chat_history.json"
        raw = _read_json(self.path, [])
        self.messages: list[dict] = raw if isinstance(raw, list) else []
        self.messages = self.messages[-limit:]
        self.limit = limit
        self._dirty = False

    def append(self, role: str, text: str, image: str = "") -> dict:
        entry = {"role": role, "text": str(text), "ts": time.time()}
        if image:
            entry["image"] = str(image)
        self.messages.append(entry)
        self.messages = self.messages[-self.limit :]
        self._dirty = True
        return entry

    def remove(self, entry: dict) -> bool:
        """Drop one entry (by identity) so deleted bubbles stay deleted."""
        for index in range(len(self.messages) - 1, -1, -1):
            if self.messages[index] is entry:
                del self.messages[index]
                self._dirty = True
                return True
        return False

    def clear(self) -> None:
        self.messages = []
        self._dirty = True

    def recent(self, n: int = CHAT_HISTORY_MESSAGES) -> list[dict]:
        return self.messages[-n:]

    def save(self, force: bool = False) -> None:
        if not force and not self._dirty:
            return
        _write_json(self.path, self.messages)
        self._dirty = False
