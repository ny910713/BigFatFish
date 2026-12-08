"""Local long-term memory for the desktop pet.

This is a deliberately small Python port of the ideas behind the
``dsh-fish-memory`` plugin: selective learning, activation decay, evidence
based recall, fact keys and a compact prompt injection.  It never calls a
network service; extraction is local and rule based.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from typing import Any

from .paths import json_dir

MEMORY_FILE_VERSION = 1
MAX_MEMORIES = 500
DEFAULT_HALF_LIFE_DAYS = 30.0
DEFAULT_DAILY_LIMIT = 8
DEFAULT_MAX_RECALL = 6
DEFAULT_MAX_CHARS = 800

# Very common Chinese bigrams/words should not count as "evidence" for a
# memory.  The list is intentionally small: it is a noise filter, not a
# complete tokenizer.
_STOPWORDS = {
    "今天", "明天", "昨天", "现在", "刚才", "最近", "以后", "以前",
    "什么", "怎么", "为什么", "哪里", "哪个", "这个", "那个", "这些",
    "那些", "可以", "可能", "应该", "需要", "就是", "还是", "然后",
    "因为", "所以", "但是", "不过", "而且", "如果", "时候", "东西",
    "事情", "问题", "我们", "你们", "他们", "自己", "一个", "一下",
    "没有", "知道", "觉得", "真的", "有点", "已经", "帮我", "告诉",
    "你是", "我是", "他是", "她是", "它是", "不是", "在吗", "好的",
    "嗯嗯", "哈哈", "谢谢", "你好", "您好", "请问", "一下", "一点",
    "今天", "现在", "最近", "时候", "什么样", "怎么办",
}


def _tokens(text: str) -> set[str]:
    """Cheap Chinese bigram + ASCII word tokenizer."""
    text = (text or "").lower()
    out: set[str] = set()
    for part in re.findall(r"[a-z0-9_]+|[\u4e00-\u9fff]+", text):
        if part.isascii():
            if len(part) >= 2 and part not in _STOPWORDS:
                out.add(part)
            continue
        if len(part) <= 4:
            if part not in _STOPWORDS:
                out.add(part)
        for i in range(len(part) - 1):
            bigram = part[i:i + 2]
            if bigram not in _STOPWORDS:
                out.add(bigram)
    return out


def _clean_text(text: str) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    text = text.strip(" \t\r\n，,。.!！?？;；:：\"'“”‘’")
    return text[:180]


def _split_sentences(text: str) -> list[str]:
    parts = re.split(r"[。！？!?；;，,\n]+", str(text or ""))
    return [_clean_text(p) for p in parts if _clean_text(p)]


def _importance_for(text: str) -> int:
    if any(k in text for k in ("记住", "我叫", "我的名字", "生日")):
        return 5
    if any(k in text for k in ("住在", "家在", "养了", "有一只", "工作在", "上学")):
        return 4
    if any(k in text for k in ("喜欢", "讨厌", "害怕", "想要", "最近在", "正在", "打算")):
        return 3
    return 2


def _emotion_for(text: str) -> float:
    hits = sum(1 for k in (
        "开心", "高兴", "喜欢", "爱", "难过", "伤心", "累", "烦",
        "害怕", "担心", "焦虑", "孤独", "生气", "委屈", "感动", "想念",
    ) if k in text)
    return min(1.0, hits / 3.0)


def _age_label(ts: float, now: float) -> str:
    try:
        return time.strftime("%Y-%m-%d", time.localtime(ts))
    except Exception:
        return ""


class MemoryStore:
    """JSON-backed long-term memory with decay and selective recall."""

    def __init__(self, cfg) -> None:
        self.cfg = cfg
        self.path = json_dir() / "pet_memory.json"
        self._lock = threading.RLock()
        self._data: dict[str, Any] = {}
        self._load()

    # ---------------------------------------------------------------- storage
    def _load(self) -> None:
        raw: Any = None
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                raw = json.load(f)
        except (OSError, ValueError):
            raw = None
        if not isinstance(raw, dict):
            raw = {}
        memories = raw.get("memories")
        if not isinstance(memories, list):
            memories = []
        self._data = {
            "version": MEMORY_FILE_VERSION,
            "memories": [m for m in memories if isinstance(m, dict) and m.get("text")],
            "daily": raw.get("daily") if isinstance(raw.get("daily"), dict) else {},
        }
        self._prune()

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
        except OSError:
            pass

    def _prune(self) -> None:
        memories = self._data.get("memories", [])
        if len(memories) > MAX_MEMORIES:
            # Keep important and recent memories; drop the least useful old ones.
            memories.sort(
                key=lambda m: (
                    int(m.get("importance", 2) or 2),
                    float(m.get("updated_at", m.get("created_at", 0)) or 0),
                ),
                reverse=True,
            )
            self._data["memories"] = memories[:MAX_MEMORIES]

    def _today(self) -> str:
        return time.strftime("%Y-%m-%d")

    def _daily_count(self) -> int:
        daily = self._data.setdefault("daily", {})
        if daily.get("date") != self._today():
            daily["date"] = self._today()
            daily["count"] = 0
        try:
            return int(daily.get("count", 0) or 0)
        except (TypeError, ValueError):
            return 0

    def _bump_daily(self) -> None:
        daily = self._data.setdefault("daily", {})
        if daily.get("date") != self._today():
            daily["date"] = self._today()
            daily["count"] = 0
        daily["count"] = int(daily.get("count", 0) or 0) + 1

    # ------------------------------------------------------------------ config
    @property
    def enabled(self) -> bool:
        return bool(self.cfg.get("memory.enabled", True))

    @property
    def auto_learn(self) -> bool:
        return bool(self.cfg.get("memory.auto_learn", True))

    @property
    def recall_enabled(self) -> bool:
        return bool(self.cfg.get("memory.recall", True))

    @property
    def half_life_days(self) -> float:
        try:
            return max(1.0, min(365.0, float(self.cfg.get("memory.half_life_days", DEFAULT_HALF_LIFE_DAYS))))
        except (TypeError, ValueError):
            return DEFAULT_HALF_LIFE_DAYS

    @property
    def daily_limit(self) -> int:
        try:
            return max(0, min(50, int(self.cfg.get("memory.daily_limit", DEFAULT_DAILY_LIMIT))))
        except (TypeError, ValueError):
            return DEFAULT_DAILY_LIMIT

    @property
    def max_recall(self) -> int:
        try:
            return max(1, min(20, int(self.cfg.get("memory.max_recall", DEFAULT_MAX_RECALL))))
        except (TypeError, ValueError):
            return DEFAULT_MAX_RECALL

    @property
    def max_chars(self) -> int:
        try:
            return max(100, min(3000, int(self.cfg.get("memory.max_chars", DEFAULT_MAX_CHARS))))
        except (TypeError, ValueError):
            return DEFAULT_MAX_CHARS

    # ------------------------------------------------------------------- CRUD
    def add(self, text: str, *, importance: int = 3, emotion: float = 0.0,
            fact_key: str = "", source: str = "chat", now: float | None = None,
            count_daily: bool = True) -> dict | None:
        text = _clean_text(text)
        if len(text) < 4:
            return None
        now = float(now or time.time())
        fact_key = str(fact_key or "").strip()[:60]
        with self._lock:
            existing = next((m for m in self._data["memories"]
                             if _clean_text(m.get("text", "")) == text), None)
            if existing:
                existing["updated_at"] = now
                existing["importance"] = max(int(existing.get("importance", 2) or 2), int(importance))
                self._save()
                return existing
            if fact_key:
                for old in self._data["memories"]:
                    if old.get("fact_key") == fact_key and not old.get("superseded_by"):
                        old["superseded_by"] = "pending"
            mem = {
                "id": uuid.uuid4().hex[:12],
                "text": text,
                "created_at": now,
                "updated_at": now,
                "importance": max(1, min(5, int(importance))),
                "emotion": max(0.0, min(1.0, float(emotion))),
                "fact_key": fact_key,
                "source": str(source or "chat"),
                "terms": sorted(_tokens(text)),
                "superseded_by": "",
                "recall_count": 0,
                "last_recalled": 0.0,
            }
            if fact_key:
                for old in self._data["memories"]:
                    if old.get("fact_key") == fact_key and old.get("superseded_by") == "pending":
                        old["superseded_by"] = mem["id"]
            self._data["memories"].append(mem)
            self._prune()
            if count_daily:
                self._bump_daily()
            self._save()
            return mem

    def manual_add(self, text: str) -> dict | None:
        return self.add(text, importance=4, emotion=_emotion_for(text),
                        source="manual", now=time.time(), count_daily=False)

    def delete(self, memory_id: str) -> bool:
        with self._lock:
            before = len(self._data["memories"])
            self._data["memories"] = [
                m for m in self._data["memories"] if str(m.get("id")) != str(memory_id)
            ]
            changed = len(self._data["memories"]) != before
            if changed:
                self._save()
            return changed

    def clear(self) -> None:
        with self._lock:
            self._data["memories"] = []
            self._data["daily"] = {"date": self._today(), "count": 0}
            self._save()

    def count(self) -> int:
        return len(self._data.get("memories", []))

    def active_count(self) -> int:
        return sum(1 for m in self._data.get("memories", []) if not m.get("superseded_by"))

    def recent(self, limit: int = 20) -> list[dict]:
        items = [m for m in self._data.get("memories", []) if not m.get("superseded_by")]
        items.sort(key=lambda m: float(m.get("created_at", 0) or 0), reverse=True)
        return items[:max(1, int(limit))]

    def daily_count(self) -> int:
        return self._daily_count()

    # --------------------------------------------------------------- learning
    def _candidates(self, user_text: str) -> list[dict]:
        text = str(user_text or "").strip()
        if not text:
            return []
        found: list[dict] = []
        seen: set[str] = set()

        def push(sentence: str, key: str = "", imp: int | None = None) -> None:
            value = _clean_text(sentence)
            if not value or len(value) < 4 or value in seen:
                return
            # Don't learn pure questions or commands; "记住..." is the
            # explicit exception handled below.
            if value.endswith(("？", "?")) or any(
                    value.startswith(p) for p in ("怎么", "为什么", "什么", "哪里", "能不能", "可以吗")):
                return
            if any(q in value for q in ("什么", "怎么", "为什么", "哪里", "哪个",
                                         "吗", "呢", "多少", "几点", "谁", "是否")):
                return
            seen.add(value)
            found.append({
                "text": value,
                "fact_key": key,
                "importance": int(imp if imp is not None else _importance_for(value)),
                "emotion": _emotion_for(value),
            })

        # Explicit "remember this" has the highest priority.
        for m in re.finditer(r"记住[：:\s]*(.+)", text):
            push(m.group(1), "", 5)

        # Stable facts: name / location / birthday / pets.
        patterns = (
            (r"(?:我叫|我的名字(?:是|叫)|以后叫我)\s*([\u4e00-\u9fffA-Za-z0-9_·]{1,20})", "用户.名字", 5),
            (r"我(?:现在)?(?:住在|家在|搬到了)\s*(.{1,30})", "用户.所在地", 4),
            (r"我的生日(?:是|在)?\s*(.{1,30})", "用户.生日", 5),
            (r"我(?:养了|有一只|有一条|家里有)\s*(.{1,40})", "用户.宠物", 4),
        )
        for pattern, key, imp in patterns:
            for m in re.finditer(pattern, text):
                push(m.group(0), key, imp)

        # Preferences and plans: keep the sentence, no fact key (multiple
        # likes/dislikes should coexist).
        for sentence in _split_sentences(text):
            if any(k in sentence for k in (
                "我喜欢", "我最喜欢", "我不喜欢", "我讨厌", "我害怕", "我怕",
                "我想要", "我想去", "我打算", "我最近在", "我正在",
                "我在做", "我在学", "我明天", "我周末", "这周我",
            )):
                push(sentence, "", _importance_for(sentence))

        # Generic but potentially useful factual statements, only when they
        # contain a concrete personal cue.  Keep at most one per turn.
        if not found:
            for sentence in _split_sentences(text):
                if len(sentence) < 8:
                    continue
                if any(k in sentence for k in (
                    "我是", "我在", "我有", "我的", "最近", "今天", "明天",
                    "工作", "上班", "学习", "考试", "项目", "搬家", "生病",
                    "医院", "旅行", "生日", "纪念日",
                )):
                    push(sentence, "", 2)
                    break
        return found[:2]

    def consider_turn(self, user_text: str, pet_text: str = "") -> list[dict]:
        """Learn at most a couple of stable facts from one user turn."""
        if not self.enabled or not self.auto_learn:
            return []
        if not str(user_text or "").strip():
            return []
        if self.daily_limit <= 0 or self._daily_count() >= self.daily_limit:
            return []
        added: list[dict] = []
        with self._lock:
            for item in self._candidates(user_text):
                if self._daily_count() >= self.daily_limit:
                    break
                # Avoid learning the assistant's own words.
                if pet_text and _clean_text(pet_text) == item["text"]:
                    continue
                mem = self.add(
                    item["text"],
                    importance=item["importance"],
                    emotion=item["emotion"],
                    fact_key=item["fact_key"],
                    source="chat",
                )
                if mem:
                    added.append(mem)
        return added

    # ----------------------------------------------------------------- recall
    def recall(self, query: str, limit: int | None = None,
               max_chars: int | None = None) -> list[dict]:
        if not self.enabled or not self.recall_enabled:
            return []
        query = str(query or "").strip()
        if not query:
            return []
        q_tokens = _tokens(query)
        if not q_tokens:
            return []
        limit = self.max_recall if limit is None else max(1, int(limit))
        max_chars = self.max_chars if max_chars is None else max(100, int(max_chars))
        now = time.time()
        scored: list[tuple[float, dict]] = []
        with self._lock:
            for mem in self._data.get("memories", []):
                if mem.get("superseded_by"):
                    continue
                text = str(mem.get("text", ""))
                m_tokens = set(mem.get("terms") or _tokens(text))
                if not m_tokens:
                    continue
                inter = q_tokens & m_tokens
                if not inter:
                    continue
                evidence = len(inter) / max(1, len(q_tokens))
                # One very specific hit is enough for short queries; longer
                # queries need a bit more overlap.
                if evidence < 0.15:
                    continue
                created = float(mem.get("created_at", now) or now)
                age_days = max(0.0, (now - created) / 86400.0)
                activation = 0.5 ** (age_days / max(1.0, self.half_life_days))
                importance = max(1, min(5, int(mem.get("importance", 2) or 2))) / 5.0
                emotion = max(0.0, min(1.0, float(mem.get("emotion", 0.0) or 0.0)))
                score = (0.55 * evidence + 0.25 * activation
                         + 0.12 * importance + 0.08 * emotion)
                scored.append((score, mem))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        selected: list[dict] = []
        used = 0
        for _score, mem in scored:
            text = str(mem.get("text", "")).strip()
            if not text:
                continue
            extra = len(text) + 3
            if selected and used + extra > max_chars:
                continue
            selected.append(mem)
            used += extra
            if len(selected) >= limit:
                break
        return selected

    def recall_text(self, query: str) -> str:
        memories = self.recall(query)
        if not memories:
            return ""
        lines = []
        now = time.time()
        for mem in memories:
            created = float(mem.get("created_at", now) or now)
            lines.append(f"- [{_age_label(created, now)}] {str(mem.get('text', '')).strip()}")
        return "\n".join(lines)

    def status_text(self) -> str:
        return f"已记住 {self.count()} 条，今天自动学习 {self._daily_count()}/{self.daily_limit} 条"
