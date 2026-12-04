"""Build rest/pray/eat effect sprites from the function sheet."""
from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "SysAtlas" / "素材源图" / "Big fat fish功能形象图.webp"
CHAR = ROOT / "SysAtlas" / "静态"


def keep_main_component(rgba: Image.Image) -> Image.Image:
    arr = np.array(rgba)
    mask = arr[:, :, 3] > 10
    h, w = mask.shape
    ys, xs = np.nonzero(mask)
    if not len(xs):
        return rgba
    idx = int(np.argmin((xs - w // 2) ** 2 + (ys - h // 2) ** 2))
    seed = (int(ys[idx]), int(xs[idx]))
    keep = np.zeros_like(mask, dtype=bool)
    stack = [seed]
    keep[seed] = True
    while stack:
        y, x = stack.pop()
        for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
            if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not keep[ny, nx]:
                keep[ny, nx] = True
                stack.append((ny, nx))
    arr[:, :, 3] = np.where(keep, arr[:, :, 3], 0)
    return Image.fromarray(arr, "RGBA")


def cut(quad: Image.Image) -> Image.Image:
    rgba = keep_main_component(quad.convert("RGBA"))
    box = rgba.getchannel("A").getbbox()
    if box:
        rgba = rgba.crop(box)
    pad = 12
    canvas = Image.new("RGBA", (rgba.width + pad * 2, rgba.height + pad * 2), (0, 0, 0, 0))
    canvas.alpha_composite(rgba, (pad, pad))
    return canvas


def main() -> None:
    if not SRC.exists():
        shutil.copy2(
            r"C:\Users\Lee\.dsh\attachments\v1\objects\b6\b6effba7c844790db112ee2616d77695f510882a72e71d86ccf71dd02c20f4df",
            SRC,
        )
    sheet = Image.open(SRC).convert("RGBA")
    quads = {
        "rest_sit": sheet.crop((160, 0, 970, 1024)),
        "pray_stand": sheet.crop((1110, 0, 1830, 1024)),
        "eat_chew": sheet.crop((220, 1024, 940, 2048)),
        "eat_open": sheet.crop((1100, 1024, 1940, 2048)),
    }
    sprites = {}
    for name, quad in quads.items():
        sprite = cut(quad)
        sprites[name] = sprite
        sprite.save(CHAR / f"{name}.png")
        print(name, sprite.size)

    cell_w, cell_h = 340, 380
    out = Image.new("RGB", (cell_w * 4, cell_h + 44), (9, 18, 32))
    d = ImageDraw.Draw(out)
    for idx, name in enumerate(("rest_sit", "pray_stand", "eat_chew", "eat_open")):
        sprite = sprites[name]
        scale = min((cell_w - 26) / sprite.width, (cell_h - 20) / sprite.height)
        sw, sh = max(1, int(sprite.width * scale)), max(1, int(sprite.height * scale))
        sprite = sprite.resize((sw, sh), Image.LANCZOS)
        out.paste(sprite, (idx * cell_w + (cell_w - sw) // 2, 44 + (cell_h - sh)), sprite)
        d.text((idx * cell_w + 10, 12), name, fill=(220, 240, 255))
    out.save(ROOT / "SysAtlas" / "预览" / "new_effects.png")
    print("saved")


if __name__ == "__main__":
    main()
