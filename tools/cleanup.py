"""Remove dev/test artifacts from the workspace, keep the release intact."""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = Path(os.environ.get("BLUEFISH_CACHE_DIR", str(ROOT / ".cache")))
DIRS = [
    ROOT / "build",
    CACHE / "build" / "pyinstaller",
    ROOT / "dist" / "BigFatFishBuild",
    ROOT / "dist" / "BlueFishPetConsole",
]
for p in ROOT.glob(".appdata*"):
    DIRS.append(p)
for p in ROOT.glob(".pip*"):
    DIRS.append(p)
for name in ("piptmp2", ".data"):
    DIRS.append(ROOT / name)

for p in DIRS:
    if p.exists():
        shutil.rmtree(p, ignore_errors=True)
        print("removed", p)

preview = ROOT / "SysAtlas" / "预览"
if preview.exists():
    # Preview images now live at the project root as 预览.png.
    shutil.rmtree(preview, ignore_errors=True)
    print("removed", preview)
for name in ("idle_strip.png", "final_follow.png", "final_chat.png"):
    extra = ROOT / name
    if extra.exists():
        extra.unlink(missing_ok=True)
        print("removed", extra)

for p in ROOT.rglob("__pycache__"):
    shutil.rmtree(p, ignore_errors=True)

release = ROOT / "dist" / "大肥鱼"
print("release exists:", release.exists())
if release.exists():
    for p in sorted(release.iterdir()):
        print(" ", p.name)
