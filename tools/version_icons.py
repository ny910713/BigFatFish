"""Generate the root version icon with a resolution suffix.

The immutable 512x512 source lives at icon[512x512].png.  Every release build
regenerates icon[256x256].ico from it; the filename always states the actual
resolution so root icons never use an ambiguous icon.ico name.
"""
from __future__ import annotations

import json
import os
import stat
import time
from hashlib import sha256
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "icon[512x512].png"
TARGET = ROOT / "icon[256x256].ico"
LOCK = ROOT / "SysAtlas" / "全图标库" / "PC" / "默认图标.lock.json"


def _hash(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def main() -> int:
    fallback = ROOT / "SysAtlas" / "全图标库" / "PC" / "默认图标源.png"
    if not SOURCE.is_file():
        if not fallback.is_file():
            raise SystemExit(f"missing immutable icon source: {SOURCE}")
        import shutil
        shutil.copy2(fallback, SOURCE)
        print(f"restored immutable icon source from {fallback}")
    try:
        os.chmod(SOURCE, stat.S_IREAD)
        if os.name == "nt":
            import subprocess
            subprocess.run(["attrib", "+R", "+S", str(SOURCE)],
                           capture_output=True, check=False)
    except OSError:
        pass
    with Image.open(SOURCE) as source:
        image = source.convert("RGBA")
    if image.size != (512, 512):
        raise SystemExit(f"icon source must be 512x512, got {image.size}")
    try:
        lock = json.loads(LOCK.read_text(encoding="utf-8"))
    except Exception:
        lock = {}
    expected = lock.get("root_source_sha256")
    actual = _hash(SOURCE)
    if expected and expected != actual:
        raise SystemExit("immutable icon source hash mismatch")
    try:
        os.chmod(TARGET, stat.S_IWRITE | stat.S_IREAD)
    except OSError:
        pass
    image.resize((256, 256), Image.LANCZOS).save(
        TARGET, format="ICO", sizes=[(256, 256)]
    )
    lock.update({
        "root_icon": TARGET.name,
        "root_icon_sha256": _hash(TARGET),
        "root_source_image": SOURCE.name,
        "root_source_sha256": actual,
        "root_source_locked": True,
        "root_source_immutable": True,
        "root_icon_generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    })
    LOCK.write_text(json.dumps(lock, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"version icon: {TARGET} ({TARGET.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
