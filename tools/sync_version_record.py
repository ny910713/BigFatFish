r"""Ensure the release note exists for a PC release.

Version notes stay in the shared BigFatFish art folder even though the 2.0
program folder is otherwise self-contained:

    E:\Program\大肥鱼 BigFatFish\版本记录\PC发布说明-v<version>.txt
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

VERSION_DIR = Path(r"E:\Program\大肥鱼 BigFatFish\版本记录")
NOTE_PREFIX = "PC发布说明-"


def release_note_path(version: str, record_dir: Path = VERSION_DIR) -> Path:
    return record_dir / f"{NOTE_PREFIX}v{version}.txt"


def ensure_release_note(
    version: str,
    record_dir: Path | None = None,
    notes_path: Path | None = None,
) -> Path:
    version = str(version).strip().lstrip("vV")
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)*", version):
        raise SystemExit("版本号格式无效：" + version)

    directory = Path(record_dir) if record_dir else VERSION_DIR
    directory.mkdir(parents=True, exist_ok=True)
    path = Path(notes_path) if notes_path else release_note_path(version, directory)
    legacy = directory / f"发布说明-v{version}.txt"
    if not path.is_file() and legacy.is_file():
        legacy.rename(path)
        print("migrated legacy release note:", path)
    if not path.is_file():
        path.write_text(
            f"【版本】\n- 版本更新为 v{version}。\n- 本版本的具体修改内容请补充到该文件。\n",
            encoding="utf-8-sig",
        )
        print("created release note:", path)
    else:
        print("release note ready: v" + version)
    return path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", required=True)
    parser.add_argument("--notes", default="")
    parser.add_argument("--record-dir", default="")
    args = parser.parse_args()

    record_dir = Path(args.record_dir) if args.record_dir else VERSION_DIR
    ensure_release_note(
        args.version,
        record_dir=record_dir,
        notes_path=(Path(args.notes) if args.notes else None),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
