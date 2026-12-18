"""Increment the patch (third) version component and update PC release files.

The third component is an unbounded integer and never carries into the
minor component: 1.3.9 -> 1.3.10, not 1.4.0.  Use --set only when the user
explicitly requests a particular version.
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

from sync_version_record import ensure_release_note

ROOT = Path(__file__).resolve().parents[1]


def read_text(path: Path, encoding: str = "utf-8") -> str:
    return path.read_text(encoding=encoding)


def write_text(path: Path, text: str, encoding: str = "utf-8") -> None:
    path.write_text(text, encoding=encoding)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--set", default="", help="use this explicit version instead of incrementing")
    args = parser.parse_args()

    paths_file = ROOT / "app" / "paths.py"
    text = read_text(paths_file)
    match = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not match:
        raise SystemExit("无法读取 APP_VERSION")
    old = match.group(1)
    if args.set:
        new = args.set.strip().lstrip("vV")
        if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)*", new):
            raise SystemExit("显式版本号格式无效：" + args.set)
    else:
        parts = [int(x) for x in old.split(".")]
        while len(parts) < 3:
            parts.append(0)
        # Deliberately add one to the third component only.  It may grow to
        # two or more digits; there is no 1.3.9 -> 1.4.0 rollover.
        parts[2] += 1
        new = ".".join(str(x) for x in parts[:3])
    print(f"version: {old} -> {new}" + (" (explicit)" if args.set else ""))
    if args.dry_run:
        return 0

    parts = [int(x) for x in new.split(".")]
    while len(parts) < 3:
        parts.append(0)
    v4 = tuple(parts + [0])[:4]

    # PC version constants.
    for rel in ("app/paths.py", "app/__init__.py"):
        path = ROOT / rel
        text = read_text(path)
        text = re.sub(r'(APP_VERSION\s*=\s*")[^"]+(")', rf'\g<1>{new}\g<2>', text)
        text = re.sub(r'(__version__\s*=\s*")[^"]+(")', rf'\g<1>{new}\g<2>', text)
        write_text(path, text)

    # Windows resource.
    path = ROOT / "tools" / "version_info.txt"
    text = read_text(path)
    tuple_text = "(" + ", ".join(str(x) for x in v4) + ")"
    text = re.sub(r"filevers=\([^)]*\)", f"filevers={tuple_text}", text)
    text = re.sub(r"prodvers=\([^)]*\)", f"prodvers={tuple_text}", text)
    text = re.sub(r"(StringStruct\('FileVersion', ')[^']+(')", rf"\g<1>{new}.0\g<2>", text)
    text = re.sub(r"(StringStruct\('ProductVersion', ')[^']+(')", rf"\g<1>{new}.0\g<2>", text)
    write_text(path, text)

    # Ensure the platform-specific release-note file exists as soon as the
    # version changes; the real release text is still filled in before release.
    ensure_release_note(new)

    print("next: rebuild the PC release")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
