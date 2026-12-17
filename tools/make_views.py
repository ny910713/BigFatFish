"""Build front/back/left/right transparent sprites from the four-view sheet."""
from __future__ import annotations

import shutil
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "SysAtlas" / "素材源图" / "Big fat fish形象图.webp"
CHAR = ROOT / "SysAtlas" / "静态"
PREVIEW = ROOT / "SysAtlas" / "预览"
MAGENTA = (255, 0, 255)


def keep_main_component(rgba: Image.Image) -> Image.Image:
    arr = np.array(rgba)
    mask = arr[:, :, 3] > 10
    h, w = mask.shape
    ys, xs = np.nonzero(mask)
    if not len(xs):
        return rgba
    cx, cy = w // 2, h // 2
    idx = int(np.argmin((xs - cx) ** 2 + (ys - cy) ** 2))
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
    # The source sheet already has a clean transparent background.
    rgba = keep_main_component(quad.convert("RGBA"))
    box = rgba.getchannel("A").getbbox()
    if box:
        rgba = rgba.crop(box)
    pad = 12
    canvas = Image.new("RGBA", (rgba.width + pad * 2, rgba.height + pad * 2), (0, 0, 0, 0))
    canvas.alpha_composite(rgba, (pad, pad))
    return canvas


def main() -> None:
    ROOT.joinpath("SysAtlas", "素材源图").mkdir(exist_ok=True)
    if not SRC.exists():
        shutil.copy2(
            r"C:\Users\Lee\.dsh\attachments\v1\objects\44\44c9f52e0285e63bd066d48175f9b2600705a0d79869b6dab4dc314913a3e402",
            SRC,
        )
    sheet = Image.open(SRC).convert("RGBA")
    w, h = sheet.size
    half_w, half_h = w // 2, h // 2
    quads = {
        "front_idle": sheet.crop((180, 0, 1010, half_h)),
        "side_left": sheet.crop((1200, 0, 1880, half_h)),
        "back_idle": sheet.crop((250, half_h, 980, h)),
        "side_right": sheet.crop((1140, half_h, 1800, h)),
    }
    sprites = {}
    for name, quad in quads.items():
        sprite = cut(quad)
        sprites[name] = sprite
        sprite.save(CHAR / f"{name}.png")
        print(name, sprite.size)

    # Icon from the front view, fitted into a square.
    front = sprites["front_idle"]
    icon = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
    scale = min(480 / front.width, 480 / front.height)
    fw, fh = max(1, int(front.width * scale)), max(1, int(front.height * scale))
    front = front.resize((fw, fh), Image.LANCZOS)
    icon.alpha_composite(front, ((512 - fw) // 2, (512 - fh) // 2))
    icon.save(CHAR / "icon.png")
    icon.save(ROOT / "SysAtlas" / "全图标库" / "图标" / "pet.ico", format="ICO",
              sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])

    # Four-view preview on a dark background.
    cell_w, cell_h = 340, 400
    canvas = Image.new("RGB", (cell_w * 4, cell_h + 56), (9, 18, 32))
    draw = ImageDraw.Draw(canvas)
    draw.text((16, 16), "大肥鱼 · 新四视图素材", fill=(225, 240, 255))
    for idx, name in enumerate(("front_idle", "back_idle", "side_left", "side_right")):
        sprite = sprites[name]
        scale = min((cell_w - 30) / sprite.width, (cell_h - 30) / sprite.height)
        sw, sh = max(1, int(sprite.width * scale)), max(1, int(sprite.height * scale))
        sprite = sprite.resize((sw, sh), Image.LANCZOS)
        x = idx * cell_w + (cell_w - sw) // 2
        y = 56 + (cell_h - sh)
        canvas.paste(sprite, (x, y), sprite)
        draw.text((idx * cell_w + 12, 44), name, fill=(130, 190, 235))
    canvas.save(PREVIEW / "new_views.png")
    print("saved")


if __name__ == "__main__":
    main()
