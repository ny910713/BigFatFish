r"""Keep the version record in sync with the packaged app version.

Called automatically by the PC finalize step.
If the version changed, it creates the new cumulative/versioned TXT; repeated
builds of the same version are no-ops. A notes file is optional:

    E:\Program\大肥鱼 BigFatFish\版本记录\发布说明-v<version>.txt

Version records live at:
    E:\Program\大肥鱼 BigFatFish\版本记录
"""
from __future__ import annotations

import argparse
import re
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION_DIR = Path(r"E:\Program\大肥鱼 BigFatFish\版本记录")
RECORD_DIR = VERSION_DIR
SEPARATOR = "=" * 64


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", required=True)
    parser.add_argument("--notes", default="")
    parser.add_argument("--record-dir", default="")
    args = parser.parse_args()

    version = str(args.version).strip().lstrip("vV")
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)*", version):
        raise SystemExit("版本号格式无效：" + args.version)

    record_dir = Path(args.record_dir) if args.record_dir else RECORD_DIR
    current = record_dir / "Big fat fish-版本记录.txt"
    target = record_dir / f"Big fat fish-版本记录-v{version}.txt"
    if not current.is_file():
        raise SystemExit("缺少版本记录：" + str(current))

    text = current.read_text(encoding="utf-8-sig")
    if not text.startswith("大肥鱼 · 版本记录"):
        raise SystemExit("版本记录格式不正确：" + str(current))
    match = re.search(r"^当前版本：v([0-9.]+)$", text, re.MULTILINE)
    if not match:
        raise SystemExit("版本记录缺少“当前版本”行：" + str(current))
    old_version = match.group(1)

    if old_version == version:
        if not target.exists():
            target.write_text(text, encoding="utf-8-sig")
            print("created missing version record:", target)
        else:
            print("version record up to date: v" + version)
        return 0

    if target.exists():
        raise SystemExit(
            f"目标版本记录已存在，拒绝覆盖：{target}\n"
            "请检查版本号或先人工处理旧记录。"
        )

    notes_path = Path(args.notes) if args.notes else record_dir / f"发布说明-v{version}.txt"
    if notes_path.is_file():
        notes = notes_path.read_text(encoding="utf-8-sig").strip()
    else:
        notes = (
            "【自动记录】\n"
            f"- 版本号更新至 v{version}。\n"
            "- 本版本的具体修改内容请补充到该节。\n"
        )
    if not notes:
        raise SystemExit("版本说明为空：" + str(notes_path))

    now = time.strftime("%Y-%m-%d")
    text = re.sub(
        r"^当前版本：v[0-9.]+$",
        f"当前版本：v{version}",
        text,
        count=1,
        flags=re.MULTILINE,
    )
    text = re.sub(
        r"^整理日期：[0-9-]+$",
        f"整理日期：{now}",
        text,
        count=1,
        flags=re.MULTILINE,
    )

    marker = "\n" + SEPARATOR + "\n"
    pos = text.find(marker)
    if pos < 0:
        raise SystemExit("版本记录缺少版本分隔线：" + str(current))
    header = text[:pos].rstrip()
    history = text[pos + len(marker):].lstrip("\n")
    section = f"{SEPARATOR}\nv{version}（{now}）\n{SEPARATOR}\n\n{notes}\n\n"
    merged = header + "\n\n" + section + history

    target.write_text(merged, encoding="utf-8-sig")
    current.write_text(merged, encoding="utf-8-sig")
    print(f"version record updated: v{old_version} -> v{version}")
    print("created:", target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
