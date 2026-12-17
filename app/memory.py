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


_TOPIC_ALIASES = {
    "姓名": "名字",
    "名称": "名字",
    "称呼": "名字",
    "出生": "生日",
    "出生日期": "生日",
    "生辰": "生日",
    "住址": "所在地",
    "地址": "所在地",
    "住所": "所在地",
    "所在地": "所在地",
    "家": "所在地",
    "城市": "所在地",
    "手机号码": "手机号",
    "手机": "手机号",
    "电话号码": "手机号",
    "电话": "手机号",
    "联系方式": "手机号",
    "职业": "工作",
    "上班": "工作",
    "宠物": "宠物",
    "当前活动": "活动",
    "近期活动": "活动",
    "在做什么": "活动",
}

_FACT_QUERY_ALIASES = {
    "用户.名字": (
        "我的名字是什么", "我叫什么名字", "我叫什么", "我叫啥",
        "我是谁", "怎么称呼我", "我的姓名",
    ),
    "用户.生日": (
        "我的生日是什么时候", "我的生日是哪天", "我什么时候出生",
        "我的出生日期", "我生日是几号",
    ),
    "助手.生日": (
        "你的生日是什么时候", "你的生日是哪天", "你什么时候出生",
        "你的出生日期", "你生日是几号",
    ),
    "用户.所在地": (
        "我住在哪里", "我家在哪里", "我的所在地", "我住哪里",
        "我住哪儿", "我家在哪",
    ),
    "用户.宠物": (
        "我养了什么宠物", "我的宠物是什么", "我养了什么",
        "我养的宠物是什么",
    ),
    "用户.手机号": (
        "我的手机号是多少", "我的手机号是什么", "我的电话是多少",
        "我的联系方式是什么",
    ),
    "用户.工作": (
        "我的工作是什么", "我的职业是什么", "我做什么工作",
    ),
}


def _find_date(text: str) -> str:
    value = str(text or "")
    m = re.search(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]?", value)
    if m:
        return f"{int(m.group(1))}年{int(m.group(2))}月{int(m.group(3))}日"
    m = re.search(r"(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]?", value)
    if m:
        return f"{int(m.group(1))}月{int(m.group(2))}日"
    m = re.search(r"(?<!\d)(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?!\d)", value)
    if m:
        return f"{int(m.group(1))}年{int(m.group(2))}月{int(m.group(3))}日"
    return ""


def _clean_fact_value(value: str, topic: str = "") -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    text = text.strip(" \t\r\n，,。.!！?？;；:：\"'“”‘’")
    topic = _canonical_topic(topic)
    if topic in ("生日", "年龄") or "生日" in topic:
        date = _find_date(text)
        if date:
            return date
    text = re.split(r"[，,。！？!?；;\n]", text, 1)[0].strip()
    text = re.sub(r"(?:呀|啊|呢|吧|哦|呕|啦|哈|嘛|哟|了)$", "", text).strip()
    return text[:80]


def _canonical_topic(topic: str) -> str:
    clean = re.sub(r"\s+", "", str(topic or ""))
    clean = clean.strip("的 ")
    return _TOPIC_ALIASES.get(clean, clean)


def _fact_parts(fact_key: str) -> tuple[str, str]:
    key = str(fact_key or "")
    if "." in key:
        subject, topic = key.split(".", 1)
        return subject, topic
    return "", key


def _fact_from_text(text: str) -> tuple[str, str]:
    """Derive a canonical (fact_key, value) from a stored statement.

    The extractor is intentionally conservative: only clear first/second
    person facts and date-of-birth style statements become structured facts.
    """
    original = _clean_text(text)
    if not original:
        return "", ""
    # Questions are handled by recall, never learned as facts.
    if any(k in original for k in (
            "什么", "怎么", "为什么", "哪里", "哪个", "哪些", "吗", "呢",
            "多少", "几点", "谁", "是否")) or original.endswith(("?", "？")):
        return "", ""
    body = re.sub(r"^(?:请)?(?:一定(?:要)?)?记住[：:，,\s]*", "", original)

    m = re.search(
        r"(?:我叫|我的?名字(?:是|叫)|以后叫我)\s*"
        r"([\u4e00-\u9fffA-Za-z0-9_·]{1,30})", body)
    if m:
        value = _clean_fact_value(m.group(1), "名字")
        if value:
            return "用户.名字", value

    m = re.search(r"(?:你的|你)\s*生日(?:是|在)?\s*([^\n，,。.!?！？;；]{1,40})", body)
    if m:
        value = _clean_fact_value(m.group(1), "生日")
        if value:
            return "助手.生日", value

    m = re.search(r"我(?:的)?\s*生日(?:是|在)?\s*([^\n，,。.!?！？;；]{1,40})", body)
    if m:
        value = _clean_fact_value(m.group(1), "生日")
        if value:
            return "用户.生日", value

    date = _find_date(body)
    if date:
        birthday_cue = any(k in body for k in (
            "生日", "出生", "每年", "这个日子", "增加1岁", "长一岁",
        ))
        if birthday_cue:
            has_you = "你" in body
            has_me = "我" in body
            if has_you and not has_me:
                return "助手.生日", date
            if has_me and not has_you:
                return "用户.生日", date

    m = re.search(
        r"我(?:现在)?(?:住在|家在|搬到了)\s*"
        r"([^\n，,。.!?！？;；]{1,40})", body)
    if m:
        value = _clean_fact_value(m.group(1), "所在地")
        if value:
            return "用户.所在地", value

    m = re.search(
        r"我(?:养了|有一只|有一条|家里有)\s*"
        r"([^\n，,。.!?！？;；]{1,40})", body)
    if m:
        value = _clean_fact_value(m.group(1), "宠物")
        if value:
            return "用户.宠物", value

    m = re.search(
        r"我(?:的)?(?:手机号|手机号码|电话号码|电话|联系方式)"
        r"(?:是|为)\s*([^\n，,。.!?！？;；]{1,40})", body)
    if m:
        value = _clean_fact_value(m.group(1), "手机号")
        if value:
            return "用户.手机号", value

    m = re.search(
        r"我(?:的)?(?:工作|职业)(?:是|为)\s*([^\n，,。.!?！？;；]{1,40})", body)
    if m:
        value = _clean_fact_value(m.group(1), "工作")
        if value:
            return "用户.工作", value

    m = re.search(
        r"我的\s*([\u4e00-\u9fffA-Za-z0-9_]{1,12}?)\s*(?:是|叫|为)\s*"
        r"([^\n，,。.!?！？;；]{1,80})", body)
    if m:
        topic = _canonical_topic(m.group(1))
        value = _clean_fact_value(m.group(2), topic)
        if topic and value:
            return f"用户.{topic}", value

    m = re.search(
        r"你的\s*([\u4e00-\u9fffA-Za-z0-9_]{1,12}?)\s*(?:是|叫|为)\s*"
        r"([^\n，,。.!?！？;；]{1,80})", body)
    if m:
        topic = _canonical_topic(m.group(1))
        value = _clean_fact_value(m.group(2), topic)
        if topic and value:
            return f"助手.{topic}", value
    return "", ""


def _normalize_fact_text(fact_key: str, value: str) -> str:
    subject, topic = _fact_parts(fact_key)
    value = str(value or "").strip()
    if not value:
        return ""
    if fact_key == "用户.名字":
        return f"我叫{value}"
    if fact_key == "用户.生日":
        return f"我的生日是{value}"
    if fact_key == "助手.生日":
        return f"你的生日是{value}"
    if fact_key == "用户.所在地":
        return f"我住在{value}"
    if fact_key == "用户.宠物":
        return f"我养了{value}"
    if fact_key == "用户.手机号":
        return f"我的手机号是{value}"
    if subject == "用户":
        return f"我的{topic}是{value}"
    if subject == "助手":
        return f"你的{topic}是{value}"
    return ""


def _memory_fact(mem: dict) -> tuple[str, str]:
    text = str(mem.get("text", "") or "")
    key = str(mem.get("fact_key", "") or "")
    value = str(mem.get("value", "") or "").strip()
    inferred_key, inferred_value = _fact_from_text(text)
    if not key:
        key = inferred_key
    if not value:
        if inferred_key == key:
            value = inferred_value
        elif key and _fact_parts(key)[1] == _fact_parts(inferred_key)[1]:
            value = inferred_value
    return key, value


def _is_assistant_identity(compact: str) -> bool:
    if re.search(r"我(?:叫|的名字|名字)", compact):
        return False
    if re.search(
            r"你(?:还)?(?:记得)?(?:叫|是)(?:什么|啥|谁|哪位)", compact):
        return True
    return bool(re.search(
        r"你(?:的)?名字(?:是|叫)?(?:什么|啥|谁)", compact))


def _asset_activity_text(text: str) -> bool:
    value = str(text or "")
    if not re.search(r"(?:^|[，。])我(?:现在|最近|目前|正在)?(?:在|正在)", value):
        return False
    return bool(re.search(
        r"(?:做|干|忙|搞|弄|写|开发|设计|学|准备|画|项目|原型)",
        value))


def _query_intent(query: str) -> dict:
    """Classify a chat turn as a memory lookup and identify the fact topic.

    The extractor is local and rule based.  It is deliberately conservative
    about statements ("我叫小明") but recognizes both explicit questions and
    natural memory prompts ("你还记得我的生日吗").
    """
    raw = str(query or "")
    compact = re.sub(r"\s+", "", _clean_text(raw))
    result: dict[str, Any] = {
        "keys": [],
        "direct": False,
        "broad": False,
        "activity": False,
        "preference": False,
        "skip": False,
    }
    if not compact:
        return result
    if _is_assistant_identity(compact):
        result["skip"] = True
        return result

    qmark = bool(re.search(r"[?？]|吗|呢", raw + compact))
    qword = bool(re.search(
        r"什么|啥|哪|多少|几|谁|怎么|几号|几时|哪天|哪里|哪儿", compact))
    cue = bool(re.search(
        r"记得|记住|知道|之前|以前|上次|说过|告诉过|跟你说|跟我说|"
        r"告诉我|说说|讲一下", compact))
    command = bool(re.search(r"告诉我|说说|讲一下", compact))
    asked = qword or (cue and qmark) or command
    if not asked:
        return result

    keys: list[str] = []

    def add_key(key: str) -> None:
        if key not in keys:
            keys.append(key)

    # --- explicit fact-question patterns ---------------------------------
    if re.search(
            r"我叫(?:什么|啥|谁|啥名|什么名)|我的?名字(?:是|叫)?(?:什么|啥|谁|哪)|"
            r"我的?姓名|怎么称呼我|我是谁", compact):
        add_key("用户.名字")
    if re.search(
            r"我(?:的)?生日(?:是|在)?(?:什么|哪|几|哪天|哪一天|几号|几月|几时)|"
            r"我(?:是)?(?:什么|哪)(?:时候|天|日)(?:过|是)?生日|"
            r"我(?:的)?出生(?:日期|日|时间)?(?:是)?(?:什么|哪|几)|"
            r"我(?:是)?(?:什么|哪)(?:时候|天|日)(?:出|过)生", compact):
        add_key("用户.生日")
    if re.search(
            r"你(?:的)?生日(?:是|在)?(?:什么|哪|几|哪天|哪一天|几号|几月|几时)|"
            r"你(?:是)?(?:什么|哪)(?:时候|天|日)(?:过|是)?生日|"
            r"你(?:的)?出生(?:日期|日|时间)?(?:是)?(?:什么|哪|几)|"
            r"你(?:是)?(?:什么|哪)(?:时候|天|日)(?:出|过)生", compact):
        add_key("助手.生日")
    if re.search(
            r"我(?:现在)?(?:住在?|家在?)(?:哪|哪里|哪儿|什么地方)|"
            r"我住哪(?:里|儿)?|我家(?:在)?哪(?:里|儿)?|"
            r"我(?:的)?(?:所在地|住址|地址)(?:是|在)?(?:什么|哪|哪里)", compact):
        add_key("用户.所在地")
    if re.search(
            r"我(?:的)?宠物(?:是|叫|养了)?(?:什么|啥|哪些|谁)|"
            r"我养了?(?:什么|啥|哪些)|我有什么宠物|"
            r"我养的(?:宠物|猫|狗)(?:是|叫)?(?:什么|啥|谁)", compact):
        add_key("用户.宠物")
    if re.search(
            r"我(?:的)?(?:手机号|手机号码|电话号码|电话|联系方式)"
            r"(?:是|为)?(?:什么|多少|几)", compact):
        add_key("用户.手机号")
    if re.search(
            r"我(?:的)?(?:工作|职业)(?:是|为)?(?:什么|啥)|"
            r"我(?:做|干)(?:什么|啥)工作", compact):
        add_key("用户.工作")
    if re.search(
            r"我(?:现在|最近|目前)?在(?:做|干|忙)(?:什么|啥|些什么|嘛)|"
            r"我在干嘛|我的项目(?:是)?(?:什么|啥)?", compact):
        result["activity"] = True
    if re.search(
            r"我(?:最|比较|很|超级|特别|平时|平常|一般)?(?:喜欢|爱|讨厌|害怕|怕)"
            r".{0,8}(?:什么|啥|哪些|哪)|"
            r"我(?:的)?(?:爱好|喜好|兴趣)(?:是|为)?(?:什么|啥|哪些)", compact):
        result["preference"] = True

    # --- natural "do you remember ..." prompts --------------------------
    if cue and not keys:
        if re.search(r"我(?:的)?(?:名字|姓名)|我叫", compact):
            add_key("用户.名字")
        if re.search(r"我(?:的)?生日|我.*出生", compact):
            add_key("用户.生日")
        if re.search(r"你的?生日|你.*出生", compact):
            add_key("助手.生日")
        if re.search(r"我住|我家|我(?:的)?(?:所在地|住址|地址)", compact):
            add_key("用户.所在地")
        if re.search(r"我(?:的)?宠物|我养|我的猫|我的狗", compact):
            add_key("用户.宠物")
        if re.search(
                r"我(?:的)?(?:手机号|手机号码|电话号码|电话|联系方式)", compact):
            add_key("用户.手机号")
        if re.search(r"我(?:的)?(?:工作|职业)", compact):
            add_key("用户.工作")
        if re.search(r"我(?:在|正在|最近在|现在在)", compact):
            result["activity"] = True
        if re.search(r"我.*(?:喜欢|爱|讨厌|害怕|怕)|我的(?:爱好|喜好|兴趣)", compact):
            result["preference"] = True

    if not keys and not result["activity"] and not result["preference"]:
        if re.search(
                r"(?:之前|以前|上次|刚刚|刚才).{0,12}(?:说|告诉|讲|聊|提)|"
                r"你(?:还)?(?:记得|记住)(?:了)?(?:什么|哪些|哪些事|我的哪些)|"
                r"我(?:都)?(?:跟|和|对)你说过(?:什么|哪些)|"
                r"我(?:都)?告诉过你(?:什么|哪些)|"
                r"关于我你(?:都)?(?:记得|记住)(?:什么|哪些)", compact):
            result["broad"] = True

    # Generic "我的 X 是什么/多少/叫什么" prompts cover arbitrary stored facts.
    if not keys and not result["activity"] and not result["preference"]:
        m = re.search(
            r"我的?([\u4e00-\u9fffA-Za-z0-9_]{1,12}?)"
            r"(?:是什么|是多少|叫啥|叫什么|是啥|怎么样|有几|多少|哪|谁)", compact)
        if m:
            topic = _canonical_topic(m.group(1))
            if topic:
                add_key(f"用户.{topic}")
    if not keys and not result["activity"] and not result["preference"]:
        m = re.search(
            r"你的([\u4e00-\u9fffA-Za-z0-9_]{1,12}?)"
            r"(?:是什么|是多少|叫啥|叫什么|是啥|怎么样|有几|多少|哪|谁)", compact)
        if m:
            topic = _canonical_topic(m.group(1))
            if topic:
                add_key(f"助手.{topic}")

    result["keys"] = keys
    result["direct"] = bool(
        keys or result["activity"] or result["preference"] or result["broad"])
    return result


def _clean_query_text(query: str) -> str:
    text = _clean_text(query).lower()
    text = re.sub(r"^(?:大肥鱼|鲸鲸|鱼鱼|老大)[，,、:：\s!！]*", "", text)
    for prefix in (
            "你还记得", "你记得", "还记得", "你知道", "你知不知道",
            "请问", "我想问", "我想知道", "问一下", "问你", "告诉我",
            "帮我看看", "帮我看下", "那个"):
        if text.startswith(prefix):
            text = text[len(prefix):].lstrip("，,、:： ")
    for word in (
            "现在", "目前", "最近", "之前", "以前", "刚才", "刚刚",
            "上次", "还", "呢", "吗", "呀", "啊", "吧", "哦", "嘛",
            "请", "请问", "究竟", "到底"):
        text = text.replace(word, "")
    for word in (
            "什么时候", "什么", "啥", "哪里", "哪儿", "哪个", "哪些",
            "多少", "几点", "几岁", "谁", "怎么", "为什么", "是不是",
            "有没有", "哪天", "哪一天"):
        text = text.replace(word, "")
    text = re.sub(r"[，,。.!！?？;；:：\"'“”‘’]+", " ", text)
    return text.strip()


def _memory_aliases(text: str, fact_key: str) -> list[str]:
    aliases: list[str] = []
    if fact_key:
        aliases.extend(_FACT_QUERY_ALIASES.get(fact_key, ()))
        subject, topic = _fact_parts(fact_key)
        if subject == "用户":
            aliases.extend((
                f"我的{topic}是什么", f"我的{topic}是多少",
                f"我的{topic}叫什么",
            ))
        elif subject == "助手":
            aliases.extend((f"你的{topic}是什么", f"你的{topic}是多少"))
    if _asset_activity_text(text):
        aliases.extend((
            "我在做什么", "我在干嘛", "我在忙什么",
            "我最近在做什么", "我的项目",
        ))
    return aliases


def _memory_terms(mem: dict) -> set[str]:
    text = str(mem.get("text", "") or "")
    terms = set(mem.get("terms") or _tokens(text)) | _tokens(text)
    key, value = _memory_fact(mem)
    if value:
        terms |= _tokens(value)
    for alias in _memory_aliases(text, key):
        terms |= _tokens(alias)
    return terms


def _fact_answer_sentence(fact_key: str, value: str) -> str:
    subject, topic = _fact_parts(fact_key)
    value = str(value or "").strip()
    if not value:
        return ""
    if fact_key == "用户.名字":
        return f"用户的名字是「{value}」"
    if fact_key == "用户.生日":
        return f"用户的生日是「{value}」"
    if fact_key == "助手.生日":
        return f"你自己的生日是「{value}」"
    if fact_key == "用户.所在地":
        return f"用户住在「{value}」"
    if fact_key == "用户.宠物":
        return f"用户养了「{value}」"
    if fact_key == "用户.手机号":
        return f"用户的手机号是「{value}」"
    if subject == "用户":
        return f"用户的{topic}是「{value}」"
    if subject == "助手":
        return f"你自己的{topic}是「{value}」"
    return ""


def _fact_reply_fragment(fact_key: str, value: str) -> str:
    subject, topic = _fact_parts(fact_key)
    value = str(value or "").strip()
    if not value:
        return ""
    if fact_key == "用户.名字":
        return f"你叫{value}"
    if fact_key == "用户.生日":
        return f"你的生日是{value}"
    if fact_key == "助手.生日":
        return f"我的生日是{value}"
    if fact_key == "用户.所在地":
        return f"你住在{value}"
    if fact_key == "用户.宠物":
        return f"你养了{value}"
    if fact_key == "用户.手机号":
        return f"你的手机号是{value}"
    if fact_key == "用户.工作":
        return f"你的工作是{value}"
    if subject == "用户":
        return f"你的{topic}是{value}"
    if subject == "助手":
        return f"我的{topic}是{value}"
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
            fact_key: str = "", value: str = "", source: str = "chat",
            now: float | None = None, count_daily: bool = True) -> dict | None:
        text = _clean_text(text)
        if len(text) < 4:
            return None
        now = float(now or time.time())
        fact_key = str(fact_key or "").strip()[:60]
        value = _clean_fact_value(value, _fact_parts(fact_key)[1])
        inferred_key, inferred_value = _fact_from_text(text)
        if not fact_key:
            fact_key = inferred_key
        if not value:
            if inferred_key == fact_key:
                value = inferred_value
            elif fact_key and _fact_parts(fact_key)[1] == _fact_parts(inferred_key)[1]:
                value = inferred_value
        if fact_key and value:
            normalized = _normalize_fact_text(fact_key, value)
            if normalized:
                text = _clean_text(normalized)
                if len(text) < 4:
                    return None
        with self._lock:
            existing = next((m for m in self._data["memories"]
                             if _clean_text(m.get("text", "")) == text), None)
            if existing:
                existing["updated_at"] = now
                existing["importance"] = max(int(existing.get("importance", 2) or 2), int(importance))
                if fact_key:
                    existing["fact_key"] = fact_key
                if value:
                    existing["value"] = value
                self._save()
                return existing
            # Repeating the same structured fact should update the existing
            # entry rather than create a second copy.  Older memories may not
            # have stored fact_key/value yet; derive them from the text.
            if fact_key and value:
                for old in self._data["memories"]:
                    if old.get("superseded_by"):
                        continue
                    old_key, old_value = _memory_fact(old)
                    if old_key == fact_key and old_value == value:
                        old["text"] = text
                        old["fact_key"] = fact_key
                        old["value"] = value
                        old["updated_at"] = now
                        old["importance"] = max(
                            int(old.get("importance", 2) or 2), int(importance))
                        old["terms"] = sorted(_tokens(text))
                        self._save()
                        return old
            if fact_key:
                for old in self._data["memories"]:
                    if old.get("superseded_by"):
                        continue
                    old_key, _old_value = _memory_fact(old)
                    if old_key == fact_key:
                        old["superseded_by"] = "pending"
            mem = {
                "id": uuid.uuid4().hex[:12],
                "text": text,
                "created_at": now,
                "updated_at": now,
                "importance": max(1, min(5, int(importance))),
                "emotion": max(0.0, min(1.0, float(emotion))),
                "fact_key": fact_key,
                "value": value,
                "source": str(source or "chat"),
                "terms": sorted(_tokens(text)),
                "superseded_by": "",
                "recall_count": 0,
                "last_recalled": 0.0,
            }
            if fact_key:
                for old in self._data["memories"]:
                    if old.get("superseded_by") == "pending":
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

    def recall_hits(self) -> int:
        """Total number of times stored memories have been recalled."""
        total = 0
        for memory in self._data.get("memories", []):
            try:
                total += int(memory.get("recall_count", 0) or 0)
            except (TypeError, ValueError):
                continue
        return total

    # --------------------------------------------------------------- learning
    def _candidates(self, user_text: str) -> list[dict]:
        text = str(user_text or "").strip()
        if not text:
            return []
        found: list[dict] = []
        seen: set[str] = set()

        def push(sentence: str, key: str = "", imp: int | None = None) -> None:
            raw = _clean_text(sentence)
            if not raw or len(raw) < 4:
                return
            # Don't learn pure questions or commands; "记住..." is the
            # explicit exception handled below.
            if raw.endswith(("？", "?")) or any(
                    raw.startswith(p) for p in ("怎么", "为什么", "什么", "哪里", "能不能", "可以吗")):
                return
            if any(q in raw for q in ("什么", "怎么", "为什么", "哪里", "哪个",
                                      "吗", "呢", "多少", "几点", "谁", "是否")):
                return
            inferred_key, inferred_value = _fact_from_text(raw)
            final_key = str(key or inferred_key or "")
            final_value = ""
            if inferred_key and inferred_key == final_key:
                final_value = inferred_value
            elif not final_key:
                final_key, final_value = inferred_key, inferred_value
            final_text = raw
            if final_key and final_value:
                normalized = _normalize_fact_text(final_key, final_value)
                if normalized:
                    final_text = _clean_text(normalized)
            if not final_text or len(final_text) < 4 or final_text in seen:
                return
            seen.add(final_text)
            found.append({
                "text": final_text,
                "fact_key": final_key,
                "value": final_value,
                "importance": int(imp if imp is not None else _importance_for(final_text)),
                "emotion": _emotion_for(final_text),
            })

        # Explicit "remember this" has the highest priority.
        for m in re.finditer(r"记住(.+)", text):
            tail = m.group(1).strip().lstrip("，,。.!！?？:：;； \t")
            if not tail:
                continue
            if re.match(r"^(?:下次|以后|不要|别|千万|一定|记得)", tail):
                continue
            push(tail, "", 5)
        for m in re.finditer(r"([^，,。；;\n]{4,}?)[，,\s]+(?:一定(?:要)?)?记住", text):
            prefix = m.group(1).strip()
            if not prefix:
                continue
            inferred_key, _inferred_value = _fact_from_text(prefix)
            if inferred_key or any(k in prefix for k in (
                    "我喜欢", "我不喜欢", "我最喜欢", "我讨厌", "我害怕",
                    "我想要", "我最近在", "我正在", "我打算", "我在做")):
                push(prefix, "", 5)

        # Stable facts: name / location / birthday / pets.
        patterns = (
            (r"(?:我叫|我(?:的)?名字(?:是|叫)|以后叫我)\s*([\u4e00-\u9fffA-Za-z0-9_·]{1,20})", "用户.名字", 5),
            (r"我(?:现在)?(?:住在|家在|搬到了)\s*(.{1,30})", "用户.所在地", 4),
            (r"我(?:的)?生日(?:是|在)?\s*(.{1,30})", "用户.生日", 5),
            (r"(?:你的|你)\s*生日(?:是|在)?\s*(.{1,30})", "助手.生日", 5),
            (r"我(?:养了|有一只|有一条|家里有)\s*(.{1,40})", "用户.宠物", 4),
            (r"我(?:的)?(?:手机号|手机号码|电话|联系方式)(?:是|为)\s*(.{1,30})", "用户.手机号", 4),
            (r"我(?:的)?(?:工作|职业)(?:是|为)\s*(.{1,30})", "用户.工作", 3),
            (r"我的\s*[\u4e00-\u9fffA-Za-z0-9_]{1,12}?\s*(?:是|叫|为)\s*[^\n。；;]{1,40}", "", 3),
        )
        for pattern, key, imp in patterns:
            for m in re.finditer(pattern, text):
                push(m.group(0), key, imp)

        # Preferences and plans: keep the sentence, no fact key (multiple
        # likes/dislikes should coexist).
        for sentence in _split_sentences(text):
            if "记住" in sentence:
                continue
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
                    value=item.get("value", ""),
                    source="chat",
                )
                if mem:
                    added.append(mem)
        return added

    # ----------------------------------------------------------------- recall
    def _active_locked(self) -> list[dict]:
        return [m for m in self._data.get("memories", [])
                if not m.get("superseded_by")]

    @staticmethod
    def _sort_time(mem: dict) -> float:
        return float(mem.get("updated_at", mem.get("created_at", 0)) or 0)

    @staticmethod
    def _cap_memories(memories: list[dict], limit: int,
                      max_chars: int) -> list[dict]:
        selected: list[dict] = []
        seen: set[str] = set()
        used = 0
        for mem in memories:
            entry_id = str(mem.get("id", "") or "")
            if entry_id and entry_id in seen:
                continue
            text = str(mem.get("text", "")).strip()
            if not text:
                continue
            extra = len(text) + 3
            if selected and used + extra > max_chars:
                continue
            selected.append(mem)
            if entry_id:
                seen.add(entry_id)
            used += extra
            if len(selected) >= limit:
                break
        return selected

    def _lexical_recall_locked(
            self, active: list[dict], query: str, limit: int, max_chars: int,
            allow=None) -> list[dict]:
        q_tokens = _tokens(_clean_query_text(query))
        if not q_tokens:
            q_tokens = _tokens(query)
        if not q_tokens:
            return []
        now = time.time()
        scored: list[tuple[float, dict]] = []
        for mem in active:
            if allow is not None and not allow(mem):
                continue
            m_tokens = _memory_terms(mem)
            if not m_tokens:
                continue
            inter = q_tokens & m_tokens
            if not inter:
                continue
            evidence = len(inter) / max(1, len(q_tokens))
            # Long chat turns contain a lot of filler; after query cleaning
            # a small overlap can still be the one important fact.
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
        return self._cap_memories(
            [mem for _score, mem in scored], limit, max_chars)

    def recall(self, query: str, limit: int | None = None,
               max_chars: int | None = None) -> list[dict]:
        if not self.enabled or not self.recall_enabled:
            return []
        query = str(query or "").strip()
        if not query:
            return []
        limit = self.max_recall if limit is None else max(1, int(limit))
        max_chars = self.max_chars if max_chars is None else max(100, int(max_chars))
        with self._lock:
            return self._lexical_recall_locked(
                self._active_locked(), query, limit, max_chars)

    def recall_context(self, query: str, limit: int | None = None,
                       max_chars: int | None = None) -> dict:
        """Return accumulated memory plus an explicit memory-QA instruction.

        ``direct`` is true when the user is asking about something remembered.
        ``answers`` contains exact, subject-qualified facts for the question.
        """
        result = {"text": "", "direct": False, "answers": [], "mode": "",
                  "facts": []}
        if not self.enabled or not self.recall_enabled:
            return result
        query = str(query or "").strip()
        if not query:
            return result
        intent = _query_intent(query)
        if intent.get("skip"):
            return result
        limit = self.max_recall if limit is None else max(1, int(limit))
        max_chars = self.max_chars if max_chars is None else max(100, int(max_chars))
        direct = bool(intent.get("direct"))
        selected: list[dict] = []
        answers: list[str] = []
        mode = ""
        with self._lock:
            active = self._active_locked()
            keys = list(intent.get("keys") or [])
            if keys:
                mode = "fact"
                by_key: dict[str, dict] = {}
                for mem in active:
                    fk, _value = _memory_fact(mem)
                    if fk not in keys:
                        continue
                    old = by_key.get(fk)
                    if old is None or self._sort_time(mem) > self._sort_time(old):
                        by_key[fk] = mem
                selected = list(by_key.values())
                # Keep the question's key order, then add any fallback hits.
                ordered = [by_key[k] for k in keys if k in by_key]
                ordered_ids = {str(m.get("id", "")) for m in ordered}
                selected = ordered + [
                    m for m in selected
                    if str(m.get("id", "")) not in ordered_ids
                ]
                selected = self._cap_memories(selected, limit, max_chars)
                for mem in selected:
                    fk, value = _memory_fact(mem)
                    if fk not in keys:
                        continue
                    sentence = _fact_answer_sentence(fk, value)
                    if sentence and sentence not in answers:
                        answers.append(sentence)
            elif intent.get("activity"):
                mode = "activity"
                candidates = [
                    m for m in active
                    if _asset_activity_text(str(m.get("text", "") or ""))
                ]
                candidates.sort(key=self._sort_time, reverse=True)
                selected = self._cap_memories(candidates, limit, max_chars)
                if not selected:
                    selected = self._lexical_recall_locked(
                        active, query, limit, max_chars)
            elif intent.get("broad"):
                mode = "list"
                candidates = sorted(active, key=self._sort_time, reverse=True)
                selected = self._cap_memories(candidates, limit, max_chars)
            else:
                if intent.get("preference"):
                    mode = "preference"
                selected = self._lexical_recall_locked(
                    active, query, limit, max_chars)

        now = time.time()
        lines: list[str] = []
        for mem in selected:
            text = str(mem.get("text", "")).strip()
            if not text:
                continue
            fk, _value = _memory_fact(mem)
            prefix = ""
            if fk.startswith("用户."):
                prefix = "【关于用户】"
            elif fk.startswith("助手."):
                prefix = "【关于你自己】"
            elif _asset_activity_text(text):
                prefix = "【关于用户】"
            created = float(mem.get("created_at", now) or now)
            lines.append(
                f"- [{_age_label(created, now)}] {prefix}{text}")
        if direct and mode in ("activity", "preference", "list"):
            for mem in selected:
                fk, value = _memory_fact(mem)
                if fk and value:
                    sentence = _fact_answer_sentence(fk, value)
                    if sentence and sentence not in answers:
                        answers.append(sentence)
                else:
                    text = str(mem.get("text", "")).strip()
                    if not text:
                        continue
                    if fk.startswith("助手.") or _asset_activity_text(text):
                        if fk.startswith("助手."):
                            sentence = f"关于你自己：{text}"
                        else:
                            sentence = f"用户之前说过：「{text}」"
                    else:
                        sentence = f"用户之前说过：「{text}」"
                    if sentence not in answers:
                        answers.append(sentence)
        result["text"] = "\n".join(lines)
        result["direct"] = direct
        result["answers"] = answers
        result["mode"] = mode
        facts: list[dict] = []
        seen_facts: set[tuple[str, str]] = set()
        for mem in selected:
            fk, value = _memory_fact(mem)
            if not fk or not value:
                continue
            marker = (fk, value)
            if marker in seen_facts:
                continue
            seen_facts.add(marker)
            facts.append({
                "key": fk,
                "value": value,
                "reply": _fact_reply_fragment(fk, value),
            })
        result["facts"] = facts
        return result

    def recall_text(self, query: str) -> str:
        return str(self.recall_context(query).get("text") or "")

    def status_text(self) -> str:
        return f"已记住 {self.count()} 条，今天自动学习 {self._daily_count()}/{self.daily_limit} 条"
