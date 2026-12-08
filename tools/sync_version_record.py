r"""Ensure the release note exists for a PC release.

Version-record TXT files are retired from v1.7.9 onward.  Existing historical
records stay untouched; new releases only carry:

    E:\Program\大肥鱼 BigFatFish\版本记录\发布说明-v<version>.txt
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

VERSION_DIR = Path(r"E:\Program\大肥鱼 BigFatFish\版本记录")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", required=True)
    parser.add_argument("--notes", default="")
    parser.add_argument("--record-dir", default="")
    args = parser.parse_args()

    version = str(args.version).strip().lstrip("vV")
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)*", version):
        raise SystemExit("版本号格式无效：" + args.version)

    record_dir = Path(args.record_dir) if args.record_dir else VERSION_DIR
    record_dir.mkdir(parents=True, exist_ok=True)
    notes_path = Path(args.notes) if args.notes else record_dir / f"发布说明-v{version}.txt"
    if not notes_path.is_file():
        notes_path.write_text(
            f"【版本】\n- 版本更新为 v{version}。\n- 本版本的具体修改内容请补充到该文件。\n",
            encoding="utf-8-sig",
        )
        print("created release note:", notes_path)
    else:
        print("release note ready: v" + version)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
