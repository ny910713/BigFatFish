"""Apply the locked default icon and derive PC icon sizes.

The source image is stored in SysAtlas/全图标库/PC/默认图标源.png.  The root
icon.ico and library canonical icon.ico are written once and made read-only;
build tooling must not overwrite them.
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import time
from hashlib import sha256
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "SysAtlas" / "全图标库"
CACHE = Path(os.environ.get("BLUEFISH_CACHE_DIR", r"E:\Program\DSH\Cache")) / "icons"
PC = LIB / "PC"
SOURCE = PC / "默认图标源.png"
ICON_PNG = ROOT / "SysAtlas" / "图标" / "icon.png"
PET_ICO = ROOT / "SysAtlas" / "图标" / "pet.ico"
ROOT_ICO = ROOT / "icon[256x256].ico"
ROOT_IMAGE = ROOT / "icon[512x512].png"
CANON_ICO = PC / "icon.ico"
ICO_SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def _writable(path: Path) -> None:
    try:
        if path.exists():
            os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    except OSError:
        pass


def _readonly(path: Path) -> None:
    try:
        os.chmod(path, stat.S_IREAD)
    except OSError:
        pass


def _hash(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def _save_ico(image: Image.Image, path: Path) -> None:
    _writable(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, format="ICO", sizes=ICO_SIZES)


def _save_png(image: Image.Image, path: Path, size: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image.resize((size, size), Image.LANCZOS).save(path, "PNG", optimize=True)


def main() -> int:
    PC.mkdir(parents=True, exist_ok=True)
    CACHE.mkdir(parents=True, exist_ok=True)
    if not SOURCE.is_file():
        raise SystemExit(f"missing canonical source: {SOURCE}")
    src = Image.open(SOURCE).convert("RGBA")
    if src.size != (512, 512):
        src = src.resize((512, 512), Image.LANCZOS)

    # Exact 512px master used by the app and library.
    _writable(ICON_PNG)
    ICON_PNG.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(SOURCE, ICON_PNG)
    _writable(PC / "icon.png")
    shutil.copy2(SOURCE, PC / "icon.png")
    _writable(PC / "SysAtlas-icon.png")
    shutil.copy2(SOURCE, PC / "SysAtlas-icon.png")

    # Immutable 512px root source image; never overwrite an existing copy.
    if ROOT_IMAGE.exists():
        if _hash(ROOT_IMAGE) != _hash(SOURCE):
            raise SystemExit("immutable root icon source hash mismatch")
    else:
        shutil.copy2(SOURCE, ROOT_IMAGE)
        _readonly(ROOT_IMAGE)

    # Resolution-suffixed root ICO; every release regenerates this file.
    _writable(ROOT_ICO)
    src.resize((256, 256), Image.LANCZOS).save(ROOT_ICO, format="ICO", sizes=[(256, 256)])
    _save_ico(src, PET_ICO)
    _save_ico(src, CANON_ICO)
    _writable(PC / "pet.ico")
    _save_ico(src, PC / "pet.ico")

    # PC avatar.
    _save_png(src, PC / "avatar.png", 256)

    # Reference copies of all generated sizes in the cache folder.
    for size in (16, 24, 32, 48, 64, 128, 256, 512):
        _save_png(src, CACHE / f"默认图标-{size}.png", size)

    lock = {
        "source": str(SOURCE.relative_to(ROOT)),
        "source_sha256": _hash(SOURCE),
        "root_icon": str(ROOT_ICO.relative_to(ROOT)),
        "root_icon_sha256": _hash(ROOT_ICO),
        "root_source_image": str(ROOT_IMAGE.relative_to(ROOT)),
        "root_source_sha256": _hash(ROOT_IMAGE),
        "root_source_locked": True,
        "canonical_icon": str(CANON_ICO.relative_to(ROOT)),
        "canonical_icon_sha256": _hash(CANON_ICO),
        "ico_sizes": [w for w, _ in ICO_SIZES],
        "locked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "note": "default icon; do not regenerate or replace during builds",
    }
    (PC / "默认图标.lock.json").write_text(
        json.dumps(lock, ensure_ascii=False, indent=2), encoding="utf-8")

    # The default icon is immutable; derived atlas files remain readable.
    _readonly(ROOT_ICO)
    _readonly(CANON_ICO)
    print("default icon applied", ROOT_ICO, lock["root_icon_sha256"][:16])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
