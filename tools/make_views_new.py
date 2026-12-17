"""Refresh front/back/side sprites from the latest six-panel sheet."""
from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "SysAtlas" / "素材源图" / "Big fat fish形象图1.webp"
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
    rgba = keep_main(quad.convert("RGBA"))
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
            r"C:\Users\Lee\.dsh\attachments\v1\objects\6c\6cd8404d68428b01fc8a0fff55cfb505cb74d498f648babefad4f7865608bbe4",
            SRC,
        )
    sheet = Image.open(SRC).convert("RGBA")
    front = cut(sheet.crop((30, 1080, 690, 2000)))
    back = cut(sheet.crop((700, 1080, 1340, 2000)))
    right = cut(sheet.crop((1360, 1080, 2020, 2000)))
    left = right.transpose(Image.FLIP_LEFT_RIGHT)
    for name, im in (("front_idle", front), ("back_idle", back),
                     ("side_right", right), ("side_left", left)):
        im.save(CHAR / f"{name}.png")
        print(name, im.size)

    icon = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
    scale = min(480 / front.width, 480 / front.height)
    fw, fh = max(1, int(front.width * scale)), max(1, int(front.height * scale))
    icon.alpha_composite(front.resize((fw, fh), Image.LANCZOS), ((512 - fw) // 2, (512 - fh) // 2))
    icon.save(CHAR / "icon.png")
    icon.save(ROOT / "SysAtlas" / "全图标库" / "图标" / "pet.ico", format="ICO",
              sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])

    cell_w, cell_h = 340, 420
    out = Image.new("RGB", (cell_w * 4, cell_h + 50), (9, 18, 32))
    d = ImageDraw.Draw(out)
    for i, (label, im) in enumerate((("front", front), ("back", back), ("right", right), ("left", left))):
        s = min((cell_w - 26) / im.width, (cell_h - 20) / im.height)
        sw, sh = max(1, int(im.width * s)), max(1, int(im.height * s))
        im2 = im.resize((sw, sh), Image.LANCZOS)
        out.paste(im2, (i * cell_w + (cell_w - sw) // 2, 50 + (cell_h - sh)), im2)
        d.text((i * cell_w + 10, 18), label, fill=(230, 245, 255))
    out.save(ROOT / "SysAtlas" / "预览" / "new_views.png")
    print("saved")


if __name__ == "__main__":
    main()
