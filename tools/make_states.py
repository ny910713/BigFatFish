"""Install the six standing/sitting states from the latest sheet."""
from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "SysAtlas" / "素材源图" / "Big fat fish形象图2.webp"
CHAR = ROOT / "SysAtlas" / "静态"


def keep_main(im: Image.Image, seed_xy=None) -> Image.Image:
    arr = np.array(im)
    mask = arr[:, :, 3] > 10
    h, w = mask.shape
    ys, xs = np.nonzero(mask)
    if not len(xs):
        return im
    if seed_xy is None:
        seed = (h // 2, w // 2)
    else:
        seed = (int(seed_xy[1]), int(seed_xy[0]))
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


def cut_seed(sheet: Image.Image, seed_xy) -> Image.Image:
    rgba = keep_main(sheet, seed_xy)
    box = rgba.getchannel("A").getbbox()
    if box:
        rgba = rgba.crop(box)
    pad = 12
    canvas = Image.new("RGBA", (rgba.width + pad * 2, rgba.height + pad * 2), (0, 0, 0, 0))
    canvas.alpha_composite(rgba, (pad, pad))
    return canvas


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
            r"C:\Users\Lee\.dsh\attachments\v1\objects\40\408d5fa1a117bb4f2b4faf44a53462c569f6e185cb603cf51ff71047fc58beea",
            SRC,
        )
    sheet = Image.open(SRC).convert("RGBA")
    seeds = {
        "front_smile": (350, 400),
        "front_blink": (1000, 400),
        "front_idle": (1650, 400),
        "sit_smile": (350, 1450),
        "sit_blink": (1000, 1450),
        "eat_open": (1650, 1450),
    }
    sprites = {}
    for name, seed in seeds.items():
        sprite = cut_seed(sheet, seed)
        sprites[name] = sprite
        sprite.save(CHAR / f"{name}.png")
        print(name, sprite.size)
    # The smiling sitting face is also the chewing frame; keep a copy for the eat state.
    shutil.copy2(CHAR / "sit_smile.png", CHAR / "eat_chew.png")

    icon = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
    front = sprites["front_idle"]
    scale = min(480 / front.width, 480 / front.height)
    fw, fh = max(1, int(front.width * scale)), max(1, int(front.height * scale))
    icon.alpha_composite(front.resize((fw, fh), Image.LANCZOS), ((512 - fw) // 2, (512 - fh) // 2))
    icon.save(CHAR / "icon.png")
    icon.save(ROOT / "SysAtlas" / "全图标库" / "图标" / "pet.ico", format="ICO",
              sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])

    cell_w, cell_h = 300, 390
    out = Image.new("RGB", (cell_w * 6, cell_h + 48), (9, 18, 32))
    d = ImageDraw.Draw(out)
    for i, name in enumerate(("front_smile", "front_blink", "front_idle",
                              "sit_smile", "sit_blink", "eat_open")):
        im = sprites[name]
        s = min((cell_w - 24) / im.width, (cell_h - 18) / im.height)
        sw, sh = max(1, int(im.width * s)), max(1, int(im.height * s))
        im2 = im.resize((sw, sh), Image.LANCZOS)
        out.paste(im2, (i * cell_w + (cell_w - sw) // 2, 48 + (cell_h - sh)), im2)
        d.text((i * cell_w + 8, 16), name, fill=(225, 240, 255))
    out.save(ROOT / "SysAtlas" / "预览" / "new_states.png")
    print("saved")


if __name__ == "__main__":
    main()
