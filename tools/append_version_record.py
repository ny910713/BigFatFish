r"""Append a new release section to the cumulative 大肥鱼 changelog.

Usage:
    python tools/append_version_record.py --version 1.0.0 --date 2026-12-01 \
        --notes E:\temp\v1.0.0-notes.txt

The script never deletes old TXT files. It writes:
    E:\Program\大肥鱼 BigFatFish\版本记录\Big fat fish-版本记录-v<version>.txt
    E:\Program\大肥鱼 BigFatFish\版本记录\Big fat fish-版本记录.txt
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RECORD_DIR = Path(r"E:\Program\大肥鱼 BigFatFish\版本记录")
CURRENT = RECORD_DIR / "Big fat fish-版本记录.txt"
SEPARATOR = "=" * 64


def latest_versioned() -> Path:
    files = sorted(RECORD_DIR.glob("Big fat fish-版本记录-v*.txt"))
    if files:
        def key(p: Path):
            m = re.search(r"-v([0-9]+(?:\.[0-9]+)*)\.txt$", p.name)
            return tuple(int(x) for x in m.group(1).split(".")) if m else ()
        return max(files, key=key)
    if CURRENT.exists():
        return CURRENT
    raise SystemExit("未找到现有版本记录，请先放置 v1.0.0 的累积 TXT。")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", required=True, help="例如 1.0.0")
    parser.add_argument("--date", required=True, help="例如 2026-12-01")
    parser.add_argument("--notes", required=True, help="新版本修改内容，UTF-8 文本文件")
    args = parser.parse_args()

    notes = Path(args.notes).read_text(encoding="utf-8-sig").strip()
    if not notes:
        raise SystemExit("修改内容文件为空。")

    old_path = latest_versioned()
    old = old_path.read_text(encoding="utf-8-sig")
    if not old.startswith("大肥鱼 · 版本记录"):
        raise SystemExit(f"现有记录格式不正确：{old_path}")

    old = re.sub(r"当前版本：v[0-9.]+", f"当前版本：v{args.version}", old, count=1)
    old = re.sub(r"整理日期：[0-9-]+", f"整理日期：{args.date}", old, count=1)

    marker = "\n" + SEPARATOR + "\n"
    pos = old.find(marker)
    if pos < 0:
        raise SystemExit("现有记录缺少版本分隔线。")

    header = old[:pos].rstrip()
    history = old[pos + len(marker):].lstrip("\n")
    section = (
        f"{SEPARATOR}\n"
        f"v{args.version}（{args.date}）\n"
        f"{SEPARATOR}\n\n"
        f"{notes}\n\n"
    )
    merged = header + "\n\n" + section + history

    target = RECORD_DIR / f"Big fat fish-版本记录-v{args.version}.txt"
    if target.exists():
        raise SystemExit(f"目标文件已存在，不覆盖旧记录：{target}")
    target.write_text(merged, encoding="utf-8-sig")
    CURRENT.write_text(merged, encoding="utf-8-sig")
    print(f"已生成：{target}")
    print(f"已同步：{CURRENT}")
    print("旧版本 TXT 未删除。")


if __name__ == "__main__":
    main()
