"""Default persona resource loading."""
from __future__ import annotations

from functools import lru_cache

from .paths import system_atlas_dir


FALLBACK = "你是大肥鱼，一位蓝发女仆鱼娘：深蓝色长发、白色蕾丝女仆头饰、深蓝裙子、白色鲸鱼围裙，身后有一条蓝色的鲸鱼尾巴。"


@lru_cache(maxsize=1)
def default_persona_text() -> str:
    path = system_atlas_dir() / "默认人设.txt"
    try:
        text = path.read_text(encoding="utf-8-sig").strip()
        return text or FALLBACK
    except OSError:
        return FALLBACK
