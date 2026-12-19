"""Version bookkeeping for the Android client.

Rules requested by the project owner:

* v2.0.0 is aligned with the PC v2.0.0 release.
* The owner restored sequential patch versions on 2026-12-18. Each confirmed
  release increments only the third segment (2.0.0 -> 2.0.1 -> 2.0.2).
  A build does not bump by itself, so rebuilding the same release never skips
  or duplicates a version number; the release step passes --confirm once.
* If the owner manually edits the second segment (for example 2.1.0), the new
  major/minor pair is recorded and later patch bumps continue from that minor
  (2.1.1, 2.1.2, ...).

The canonical human-edited value is "versionName" in android/VERSION.json.
The numeric major/minor/patch fields and versionCode are derived from it.
This script never bumps the patch unless --confirm is passed.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import sys
from pathlib import Path

from sync_version_record import ensure_release_note

ROOT = Path(__file__).resolve().parents[1]
VERSION_FILE = ROOT / "android" / "VERSION.json"


def load() -> dict:
    return json.loads(VERSION_FILE.read_text(encoding="utf-8"))


def save(data: dict) -> None:
    VERSION_FILE.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def parse_name(value: str) -> tuple[int, int, int]:
    text = str(value or "").strip().lstrip("vV")
    if not re.fullmatch(r"\d+\.\d+\.\d+", text):
        raise SystemExit(
            f"versionName 必须是三段式 vX.Y.Z，当前为 {value!r}")
    major, minor, patch = (int(x) for x in text.split("."))
    return major, minor, patch


def sync_from_name(data: dict) -> None:
    name = data.get("versionName", "")
    major, minor, patch = parse_name(name)
    history = data.get("history") or []
    last_name = ""
    if history and isinstance(history[-1], dict):
        last_name = str(history[-1].get("versionName") or "")
    numeric = None
    try:
        numeric = (int(data["major"]), int(data["minor"]), int(data["patch"]))
    except (KeyError, TypeError, ValueError):
        pass
    # versionName is the primary hand-edited value.  As a convenience, if the
    # numeric major/minor/patch fields were edited while versionName still
    # matches the last recorded version, treat the numeric fields as the
    # manual edit (for example editing "minor" from 0 to 1).
    if numeric is not None and last_name and name == last_name and numeric != (major, minor, patch):
        major, minor, patch = numeric
        data["versionName"] = f"{major}.{minor}.{patch}"
    data["major"], data["minor"], data["patch"] = major, minor, patch
    data["versionCode"] = major * 1_000_000 + minor * 10_000 + patch


def record_minor(data: dict) -> bool:
    """Record a manually selected major/minor pair. True if newly recorded."""
    major, minor = int(data["major"]), int(data["minor"])
    recorded = data.setdefault("recordedMinors", [])
    if any(int(x.get("major", -1)) == major and int(x.get("minor", -1)) == minor
           for x in recorded if isinstance(x, dict)):
        return False
    recorded.append({
        "major": major,
        "minor": minor,
        "recordedAt": _dt.date.today().isoformat(),
    })
    return True


def normalize(data: dict) -> bool:
    """Sync derived fields, recording a manual second-component change."""
    sync_from_name(data)
    return record_minor(data)


def main() -> int:
    parser = argparse.ArgumentParser(description="Android version bookkeeping")
    parser.add_argument("action", choices=("show", "record-minor", "bump-patch"))
    parser.add_argument(
        "--confirm", action="store_true",
        help="required to actually increment the third version component")
    parser.add_argument("--note", default="", help="history note for a bump")
    args = parser.parse_args()

    data = load()
    changed = normalize(data)

    if args.action == "show":
        if changed:
            save(data)
        print(f"{data['versionName']}  (versionCode {data['versionCode']})")
        print("recorded minors: " + ", ".join(
            f"{x['major']}.{x['minor']}" for x in data.get("recordedMinors", [])))
        print("patch bump requires --confirm")
        return 0

    if args.action == "record-minor":
        if changed:
            save(data)
            print(f"recorded minor {data['major']}.{data['minor']} "
                  f"({data['versionName']})")
        else:
            print(f"{data['major']}.{data['minor']} already recorded "
                  f"({data['versionName']})")
        return 0

    # bump-patch
    if not args.confirm:
        if changed:
            save(data)
        print(f"当前版本 {data['versionName']}；未提供 --confirm，不递增第三位。")
        return 2
    old = data["versionName"]
    data["patch"] = int(data["patch"]) + 1
    data["versionName"] = f"{data['major']}.{data['minor']}.{data['patch']}"
    data["versionCode"] = (int(data["major"]) * 1_000_000
                           + int(data["minor"]) * 10_000
                           + int(data["patch"]))
    data.setdefault("history", []).append({
        "versionName": data["versionName"],
        "at": _dt.date.today().isoformat(),
        "note": args.note or "经用户确认递增第三位版本号。",
    })
    save(data)
    ensure_release_note(data["versionName"])
    print(f"version: {old} -> {data['versionName']} "
          f"(versionCode {data['versionCode']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
