r"""Ensure the release note exists for an Android release.

The Android 2.0 notes live in the shared version-record folder:

    E:\Program\PetProgram\版本记录\An发布说明-v<versionName>.txt

The file is created with a placeholder when it does not exist.  Existing
release text is never overwritten.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION_FILE = ROOT / "android" / "VERSION.json"
VERSION_DIR = Path(r"E:\Program\PetProgram\版本记录")
NOTE_PREFIX = "An发布说明-"


def current_version_name() -> str:
    data = json.loads(VERSION_FILE.read_text(encoding="utf-8"))
    return str(data.get("versionName", ""))


def release_note_path(version: str, record_dir: Path = VERSION_DIR) -> Path:
    return record_dir / f"{NOTE_PREFIX}v{version}.txt"


def ensure_release_note(version: str = "", record_dir: Path | None = None) -> Path:
    value = str(version or current_version_name()).strip().lstrip("vV")
    if not re.fullmatch(r"\d+\.\d+\.\d+", value):
        raise SystemExit("Android versionName must be X.Y.Z: " + value)

    directory = Path(record_dir) if record_dir else VERSION_DIR
    directory.mkdir(parents=True, exist_ok=True)
    path = release_note_path(value, directory)
    if not path.is_file():
        path.write_text(
            f"【大肥鱼 Android v{value}】\n"
            f"- 版本更新为 v{value}。\n"
            "- 本版本的具体修改内容请补充到该文件。\n",
            encoding="utf-8-sig",
        )
        print("created Android release note:", path)
    else:
        print("Android release note ready: v" + value)
    return path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", default="")
    parser.add_argument("--record-dir", default="")
    args = parser.parse_args()
    ensure_release_note(
        args.version,
        record_dir=(Path(args.record_dir) if args.record_dir else None),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
