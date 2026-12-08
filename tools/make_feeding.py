"""Install drinking/eating sprites from the feeding sheet."""
from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "SysAtlas" / "素材源图" / "Big fat fish形象图3.webp"
CHAR = ROOT / "SysAtlas" / "静态"


def keep_main(im: Image.Image) -> Image.Image:
    arr = np.array(im)
    mask = arr[:, :, 3] > 10
    h, w = mask.shape
    ys, xs = np.nonzero(mask)
    if not len(xs):
        return im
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
    rgba = quad.convert("RGBA")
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
            r"C:\Users\Lee\.dsh\attachments\v1\objects\af\afbfcbe1c597ae285b1d1c990a61d6f7dd7edb47136645507d163e632ccf7928",
            SRC,
        )
    sheet = Image.open(SRC).convert("RGBA")
    quads = {
        "feed_happy": sheet.crop((0, 0, 700, 1000)),
        "drink_blink": sheet.crop((700, 0, 1360, 1000)),
        "drink_open": sheet.crop((1360, 0, 2048, 1000)),
        "eat_chew": sheet.crop((0, 1040, 700, 2048)),
        "eat_blink": sheet.crop((700, 1040, 1360, 2048)),
        "eat_open": sheet.crop((1360, 1040, 2048, 2048)),
    }
    sprites = {}
    for name, quad in quads.items():
        sprite = cut(quad)
        sprites[name] = sprite
        sprite.save(CHAR / f"{name}.png")
        print(name, sprite.size)

    cell_w, cell_h = 300, 400
    out = Image.new("RGB", (cell_w * 6, cell_h + 48), (9, 18, 32))
    d = ImageDraw.Draw(out)
    for i, name in enumerate(("feed_happy", "drink_blink", "drink_open",
                              "eat_chew", "eat_blink", "eat_open")):
        im = sprites[name]
        s = min((cell_w - 24) / im.width, (cell_h - 18) / im.height)
        sw, sh = max(1, int(im.width * s)), max(1, int(im.height * s))
        im2 = im.resize((sw, sh), Image.LANCZOS)
        out.paste(im2, (i * cell_w + (cell_w - sw) // 2, 48 + (cell_h - sh)), im2)
        d.text((i * cell_w + 8, 16), name, fill=(225, 240, 255))
    out.save(ROOT / "SysAtlas" / "预览" / "new_feeding_states.png")
    print("saved")


if __name__ == "__main__":
    main()
