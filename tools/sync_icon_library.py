"""Refresh SysAtlas/全图标库 from the current PC icon sources."""
from __future__ import annotations

import json
import os
import shutil
import stat
import time
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "SysAtlas" / "全图标库"
CACHE = Path(os.environ.get("BLUEFISH_CACHE_DIR", str(ROOT / ".cache"))) / "icons"
SOURCES = [
    (ROOT / "SysAtlas" / "全图标库" / "图标" / "icon.png", LIB / "PC" / "SysAtlas-icon.png"),
    (ROOT / "SysAtlas" / "全图标库" / "图标" / "icon.png", LIB / "PC" / "icon.png"),
    (ROOT / "SysAtlas" / "全图标库" / "图标" / "pet.ico", LIB / "PC" / "pet.ico"),
]


def main() -> int:
    (LIB / "PC").mkdir(parents=True, exist_ok=True)
    CACHE.mkdir(parents=True, exist_ok=True)
    icons = []
    for src, dst in SOURCES:
        if not src.is_file():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            try:
                os.chmod(dst, stat.S_IWRITE | stat.S_IREAD)
            except OSError:
                pass
        shutil.copy2(src, dst)
        icons.append({
            "source": str(src.relative_to(ROOT)),
            "library": str(dst.relative_to(ROOT)),
            "bytes": dst.stat().st_size,
            "sha256": sha256(dst.read_bytes()).hexdigest(),
        })
    # Dev/test preview icons that happen to appear in the root.
    for name in ("icon_preview.png", "pet_preview.png"):
        src = ROOT / name
        if src.is_file():
            dst = CACHE / name
            shutil.move(str(src), str(dst))
    # Keep generated launcher/avatar caches in the library cache, not root.
    for src in ROOT.glob("_*icon*.png"):
        if src.is_file():
            dst = CACHE / src.name
            if dst.exists():
                dst.unlink()
            shutil.move(str(src), str(dst))
    preserved = LIB / "PC" / "avatar.png"
    if preserved.is_file():
        icons.append({
            "source": str(preserved.relative_to(ROOT)),
            "library": str(preserved.relative_to(ROOT)),
            "bytes": preserved.stat().st_size,
            "sha256": sha256(preserved.read_bytes()).hexdigest(),
            "note": "default avatar derived from default icon",
        })
    for canonical in (LIB / "PC" / "icon.ico", LIB / "PC" / "默认图标源.png"):
        if canonical.is_file():
            icons.append({
                "source": str(canonical.relative_to(ROOT)),
                "library": str(canonical.relative_to(ROOT)),
                "bytes": canonical.stat().st_size,
                "sha256": sha256(canonical.read_bytes()).hexdigest(),
                "note": "locked default icon",
            })
    manifest = {
        "generated": time.strftime("%Y-%m-%d %H:%M:%S"),
        "icons": icons,
    }
    (LIB / "图标清单.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"icon library: {len(icons)} icons -> {LIB}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
