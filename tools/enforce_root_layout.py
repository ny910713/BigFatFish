r"""Keep the project root at the documented PC layout.

Any directory created by development, test or runtime work outside the
expected set is moved to this project's .cache/stray/<timestamp>_<name>/.

Dot-entries are never touched: ``.git`` / ``.gitignore`` / ``.vscode`` /
``.idea`` and friends stay where they are, so a release build cannot destroy
the repository history again.
"""
from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE_ROOT = Path(os.environ.get("BLUEFISH_CACHE_DIR", str(ROOT / ".cache")))
EXPECTED = {
    "action",
    "app",
    "chat",
    "data",
    "design",
    "dist",
    "logs",
    "models",
    "runtime",
    "SysAtlas",
    "tools",
    "webui",
    "vendor",
    "_internal",
}
DEST = CACHE_ROOT / "stray"


def main() -> int:
    DEST.mkdir(parents=True, exist_ok=True)
    moved = []
    for path in sorted(ROOT.iterdir()):
        if not path.is_dir() or path.name in EXPECTED:
            continue
        # Never relocate version control or editor metadata.  Losing .git to a
        # release build is unrecoverable for the local history.
        if path.name.startswith("."):
            continue
        stamp = time.strftime("%Y%m%d-%H%M%S")
        target = DEST / f"{stamp}_{path.name}"
        n = 1
        while target.exists():
            target = DEST / f"{stamp}_{path.name}_{n}"
            n += 1
        try:
            shutil.move(str(path), str(target))
        except OSError as exc:
            print(f"skip busy folder {path.name}: {exc}")
            continue
        moved.append((path.name, str(target)))
        print(f"moved extra folder: {path.name} -> {target}")
    # Keep build metadata and signature sidecars out of the root as well.
    logs_build = CACHE_ROOT / "build"
    logs_build.mkdir(parents=True, exist_ok=True)
    for path in sorted(ROOT.iterdir()):
        if not path.is_file():
            continue
        if path.name.startswith("."):
            # .gitignore / .gitattributes / .env … stay in the root.
            continue
        target = None
        if path.suffix.lower() == ".spec":
            target = logs_build / path.name
        elif path.name.startswith("_") and path.suffix.lower() == ".log":
            target = logs_build / path.name
        if target is not None:
            try:
                if target.exists():
                    target.unlink()
                shutil.move(str(path), str(target))
                print(f"moved root file: {path.name} -> {target}")
            except OSError as exc:
                print(f"skip busy root file {path.name}: {exc}")
    if not moved:
        print(f"root layout OK: {len(EXPECTED)} folders")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
