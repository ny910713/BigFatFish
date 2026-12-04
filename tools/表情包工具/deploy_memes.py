"""Deploy both sticker packs into SysAtlas\\表情图\\<emotion>\\ and move the
emotion actions there too.

Source layout (workspace):
  memes/nekowhale/gif/<pack>/<id>.gif      322 animated GIFs (25 emotions)
  memes/dafeiyu-001/memes/<cat>/*.jpg       24 static JPGs (19 categories)
  <project>/SysAtlas/默认动作/短时情绪/*.webp|json   8 reaction clips
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

PROJECT = Path(r"E:\Program\DSH\BigFatFish")
SYSATLAS = PROJECT / "SysAtlas"
TARGET = SYSATLAS / "表情图"
NEKO = PROJECT / "SysAtlas" / "素材源" / "memes" / "nekowhale"
DAFEIYU = PROJECT / "SysAtlas" / "素材源" / "memes" / "dafeiyu-001" / "memes"
SHORT = SYSATLAS / "默认动作" / "短时情绪"

FOLDERS = ("开心", "难过", "生气", "害羞", "惊讶", "困倦", "好奇", "其他")

# nekowhale emotion -> folder
NEKO_MAP = {
    "开心": "开心", "大笑": "开心", "喜欢": "开心", "得意": "开心",
    "兴奋": "开心", "打招呼": "开心", "感谢": "开心", "赞同": "开心",
    "害羞": "害羞", "卖萌": "害羞",
    "难过": "难过", "哭": "难过",
    "生气": "生气", "嘲讽": "生气",
    "惊讶": "惊讶", "害怕": "惊讶",
    "疲惫": "困倦",
    "疑惑": "好奇", "思考": "好奇",
    "其他": "其他", "无语": "其他", "搞怪": "其他", "拒绝": "其他",
    "道歉": "其他", "安慰": "其他",
}

# dafeiyu category -> folder
DAFEIYU_MAP = {
    "happy": "开心", "like": "开心", "morning": "开心", "meow": "开心",
    "shy": "害羞", "color": "害羞",
    "sad": "难过", "sigh": "难过",
    "angry": "生气",
    "surprised": "惊讶", "see": "惊讶",
    "sleep": "困倦",
    "confused": "好奇",
    "baka": "其他", "fool": "其他", "givemoney": "其他",
    "cpu": "其他", "daily": "其他", "work": "其他",
}

# 短时情绪 clip -> folder (chat clip is the default reaction -> 其他)
ACTION_MAP = {
    "开心-得意炫耀转圈": "开心",
    "难过-心疼捂胸口": "难过",
    "生气-打滚原地": "生气",
    "害羞-感动抹泪": "害羞",
    "惊讶-梳理鲸鱼尾巴": "惊讶",
    "困倦-沙发打瞌睡": "困倦",
    "好奇-轻快摇摆舞": "好奇",
    "聊天-悠闲哼歌": "其他",
}


def unique(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    for i in range(2, 100):
        candidate = path.with_name(f"{stem}-{i}{suffix}")
        if not candidate.exists():
            return candidate
    raise RuntimeError(f"too many duplicates: {path}")


def main() -> int:
    for name in FOLDERS:
        (TARGET / name).mkdir(parents=True, exist_ok=True)

    counts: dict[str, int] = {name: 0 for name in FOLDERS}
    report: list[dict] = []

    # 1) nekowhale animated GIFs
    index = json.loads((NEKO / "index.json").read_text(encoding="utf-8"))
    moved = 0
    for item in index["stickers"]:
        src = NEKO / item["local"]
        if not src.is_file():
            print(f"missing: {src}")
            continue
        folder = NEKO_MAP.get(item.get("emotion", ""), "其他")
        dest = unique(TARGET / folder / src.name)
        shutil.move(str(src), str(dest))
        counts[folder] += 1
        moved += 1
        report.append({"file": str(dest.relative_to(TARGET)).replace("\\", "/"),
                       "folder": folder, "kind": "gif",
                       "origin": f"nekowhale:{item['id']}",
                       "emotion": item.get("emotion", ""),
                       "tags": item.get("tags", []),
                       "desc": item.get("desc", "")})
    print(f"nekowhale gifs moved: {moved}")

    # 2) dafeiyu static JPGs
    moved = 0
    for category_dir in sorted(p for p in DAFEIYU.iterdir() if p.is_dir()):
        folder = DAFEIYU_MAP.get(category_dir.name, "其他")
        for src in sorted(category_dir.glob("*.jpg")):
            dest = unique(TARGET / folder / src.name)
            shutil.move(str(src), str(dest))
            counts[folder] += 1
            moved += 1
            report.append({"file": str(dest.relative_to(TARGET)).replace("\\", "/"),
                           "folder": folder, "kind": "jpg",
                           "origin": f"dafeiyu-001:{category_dir.name}/{src.name}",
                           "emotion": "", "tags": [], "desc": ""})
    print(f"dafeiyu jpgs moved: {moved}")

    # 3) emotion reaction clips (webp + json) -> emotion folders
    moved = 0
    for webp in sorted(SHORT.glob("*.webp")):
        stem = webp.stem
        folder = ACTION_MAP.get(stem, "其他")
        for src in (webp, webp.with_suffix(".json")):
            if not src.is_file():
                continue
            dest = unique(TARGET / folder / src.name)
            shutil.move(str(src), str(dest))
        counts[folder] += 1
        moved += 1
        report.append({"file": f"{folder}/{stem}.webp", "folder": folder,
                       "kind": "action", "origin": f"默认动作/短时情绪:{stem}",
                       "emotion": folder, "tags": [], "desc": ""})
    print(f"reaction clips moved: {moved}")

    # 4) drop the now-empty source folders
    for folder in (SHORT, NEKO / "gif", DAFEIYU):
        try:
            if folder.exists() and not any(folder.iterdir()):
                folder.rmdir()
                print(f"removed empty: {folder}")
        except OSError as exc:
            print(f"skip remove {folder}: {exc}")
    for parent in (NEKO / "gif", NEKO, DAFEIYU.parent):
        try:
            if parent.exists() and not any(parent.iterdir()):
                parent.rmdir()
                print(f"removed empty: {parent}")
        except OSError:
            pass

    (TARGET / "index.json").write_text(
        json.dumps({"folders": list(FOLDERS), "items": report},
                   ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print("counts:", counts, "total:", sum(counts.values()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
