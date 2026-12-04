"""Remove the old flat foot-shadow strip while protecting the shoes."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
CHAR = ROOT / "SysAtlas" / "静态"


def strip(name: str) -> None:
    path = CHAR / f"{name}.png"
    im = Image.open(path).convert("RGBA")
    px = im.load()
    w, h = im.size

    dark = Image.new("L", (w, h), 0)
    dm = dark.load()
    for y in range(max(0, h - 80), h):
        for x in range(w):
            r, g, b, a = px[x, y]
            if a > 0 and r + g + b < 300:
                dm[x, y] = 255
    protect = dark.filter(ImageFilter.MaxFilter(19))
    pm = protect.load()

    cut = 0
    for y in range(max(0, h - 45), h):
        for x in range(w):
            r, g, b, a = px[x, y]
            if a > 0 and r + g + b > 450 and pm[x, y] == 0:
                px[x, y] = (r, g, b, 0)
                cut += 1
    im.save(path)
    print(name, im.size, "cut", cut)


def main() -> None:
    for name in ("front_idle", "front_smile", "front_blink", "feed_happy"):
        strip(name)


if __name__ == "__main__":
    main()
