"""Build transparent sprites + facial variants from the reference sheet."""
from __future__ import annotations

import shutil
import sys
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT / "SysAtlas" / "素材源图"
CHAR = ROOT / "SysAtlas" / "静态"
PREVIEW = ROOT / "SysAtlas" / "预览"

FRONT_HOLES = [
    (95, 700), (150, 735), (120, 760),
    (45, 1000), (105, 985), (150, 960),
    (895, 700), (985, 720), (1010, 780),
    (980, 820), (930, 880), (1000, 900),
    (865, 930), (1030, 960),
]
SIDE_HOLES = [
    (800, 600), (860, 690), (925, 745), (940, 900),
]

SKIN = (255, 239, 229)
LINE = (48, 36, 62)
EYE_L = (296, 500, 432, 602)
EYE_R = (556, 500, 704, 606)


def largest_component(im: Image.Image) -> Image.Image:
    a = np.asarray(im).astype(np.uint8).copy()
    alpha = a[:, :, 3] > 10
    h, w = alpha.shape
    seen = np.zeros_like(alpha, bool)
    best = None
    for y in range(h):
        for x in range(w):
            if alpha[y, x] and not seen[y, x]:
                q = deque([(y, x)])
                seen[y, x] = True
                pix = []
                while q:
                    cy, cx = q.popleft()
                    pix.append((cy, cx))
                    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        ny, nx = cy + dy, cx + dx
                        if 0 <= ny < h and 0 <= nx < w and alpha[ny, nx] and not seen[ny, nx]:
                            seen[ny, nx] = True
                            q.append((ny, nx))
                if best is None or len(pix) > len(best):
                    best = pix
    keep = np.zeros_like(alpha)
    if best:
        ys, xs = zip(*best)
        keep[np.array(ys), np.array(xs)] = True
    a[:, :, 3] = np.where(keep, a[:, :, 3], 0)
    return Image.fromarray(a, "RGBA")


def flood_white(im: Image.Image, seeds, thresh: int = 24) -> Image.Image:
    rgba = im.convert("RGBA")
    rgb = rgba.convert("RGB").copy()
    marker = (255, 0, 255)
    for sx, sy in seeds:
        if not (0 <= sx < rgb.width and 0 <= sy < rgb.height):
            continue
        r, g, b = rgb.getpixel((sx, sy))
        if min(r, g, b) < 235:
            continue
        ImageDraw.floodfill(rgb, (sx, sy), marker, thresh=thresh)
    arr = np.asarray(rgb)
    m = (np.abs(arr.astype(int) - np.array(marker)).max(axis=2) < 8)
    alpha = np.asarray(rgba)[:, :, 3]
    alpha = np.where(m, 0, alpha)
    out = np.dstack([np.asarray(rgba)[:, :, :3], alpha])
    return Image.fromarray(out.astype(np.uint8), "RGBA")


def drop_shadow(im: Image.Image) -> Image.Image:
    a = np.asarray(im).astype(int)
    h = a.shape[0]
    rgb = a[:, :, :3]
    alpha = a[:, :, 3]
    yy = np.arange(h)[:, None]
    sat = rgb.max(axis=2) - rgb.min(axis=2)
    bright = rgb.max(axis=2)
    mask = (yy > int(h * 0.94)) & (sat < 18) & (bright > 150) & (bright < 250)
    alpha = np.where(mask, 0, alpha)
    out = a.copy()
    out[:, :, 3] = alpha
    return Image.fromarray(out.astype(np.uint8), "RGBA")


def crop_alpha(im: Image.Image, pad: int = 3) -> Image.Image:
    bbox = im.getbbox()
    if not bbox:
        return im
    l, t, r, b = bbox
    return im.crop((max(0, l - pad), max(0, t - pad), min(im.width, r + pad), min(im.height, b + pad)))


def clean_front(ref: Image.Image) -> Image.Image:
    im = ref.crop((0, 0, 1105, ref.height)).convert("RGB")
    im = flood_white(im, [(0, 0), (im.width - 1, 0), (0, im.height - 1), (im.width - 1, im.height - 1)])
    im = flood_white(im, FRONT_HOLES)
    im = drop_shadow(im)
    im.putalpha(im.getchannel("A").filter(ImageFilter.GaussianBlur(0.6)))
    return crop_alpha(largest_component(im))


def clean_side(ref: Image.Image) -> Image.Image:
    im = ref.crop((1120, 0, 2070, ref.height)).convert("RGB")
    im = flood_white(im, [(0, 0), (im.width - 1, 0), (0, im.height - 1), (im.width - 1, im.height - 1)])
    im = flood_white(im, SIDE_HOLES)
    im = drop_shadow(im)
    im.putalpha(im.getchannel("A").filter(ImageFilter.GaussianBlur(0.6)))
    return crop_alpha(largest_component(im))


def skin_patch(base: Image.Image, boxes) -> Image.Image:
    im = base.copy()
    overlay = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    for (x0, y0, x1, y1) in boxes:
        d.ellipse([x0 + 5, y0 + 6, x1 - 5, y1 - 5], fill=(*SKIN, 255))
    overlay = overlay.filter(ImageFilter.GaussianBlur(3))
    im.alpha_composite(overlay)
    return im


def eye_line(draw: ImageDraw.ImageDraw, box, happy: bool = False) -> None:
    x0, y0, x1, y1 = box
    cx = (x0 + x1) // 2
    cy = (y0 + y1) // 2
    if happy:
        bbox = [x0 + 9, cy - 30, x1 - 9, cy + 24]
        draw.arc(bbox, start=200, end=340, fill=(*LINE, 255), width=9)
    else:
        bbox = [x0 + 9, cy - 22, x1 - 9, cy + 20]
        draw.arc(bbox, start=20, end=160, fill=(*LINE, 255), width=9)
    # small outer lash
    side = -1 if cx < 500 else 1
    sx = x1 - 14 if side > 0 else x0 + 14
    draw.line([(sx, cy - 6), (sx + side * 14, cy - 18)], fill=(*LINE, 255), width=6)


def close_mouth(base: Image.Image) -> Image.Image:
    im = base.copy()
    overlay = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    d.ellipse([448, 580, 556, 660], fill=(*SKIN, 255))
    overlay = overlay.filter(ImageFilter.GaussianBlur(4))
    im.alpha_composite(overlay)
    d = ImageDraw.Draw(im)
    d.arc([470, 616, 532, 642], start=15, end=165, fill=(130, 68, 78, 255), width=4)
    return im


def add_blush(base: Image.Image) -> Image.Image:
    im = base.copy()
    overlay = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    d.ellipse([300, 570, 402, 628], fill=(255, 125, 155, 70))
    d.ellipse([606, 570, 708, 628], fill=(255, 125, 155, 70))
    overlay = overlay.filter(ImageFilter.GaussianBlur(12))
    im.alpha_composite(overlay)
    return im


def make_expressions(front: Image.Image) -> dict[str, Image.Image]:
    blink = skin_patch(front, [EYE_L, EYE_R])
    d = ImageDraw.Draw(blink)
    eye_line(d, EYE_L, happy=False)
    eye_line(d, EYE_R, happy=False)

    happy = skin_patch(front, [EYE_L, EYE_R])
    d = ImageDraw.Draw(happy)
    eye_line(d, EYE_L, happy=True)
    eye_line(d, EYE_R, happy=True)
    happy = add_blush(happy)

    sleep = skin_patch(front, [EYE_L, EYE_R])
    d = ImageDraw.Draw(sleep)
    eye_line(d, EYE_L, happy=False)
    eye_line(d, EYE_R, happy=False)
    sleep = close_mouth(sleep)
    return {"front_idle": front, "front_blink": blink, "front_happy": happy, "front_sleep": sleep}


def make_icon(front: Image.Image) -> Image.Image:
    # square head crop
    side = 700
    cx, cy = 500, 360
    head = front.crop((cx - side // 2, cy - side // 2, cx + side // 2, cy + side // 2))
    icon = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
    d = ImageDraw.Draw(icon)
    for i in range(18, 0, -1):
        d.ellipse([256 - i * 12, 256 - i * 12, 256 + i * 12, 256 + i * 12],
                  fill=(32, 72, 140, 255) if i % 2 else (48, 100, 180, 255))
    d.ellipse([16, 16, 496, 496], fill=(26, 58, 120, 255), outline=(120, 196, 255, 255), width=10)
    head = head.resize((440, 440), Image.LANCZOS)
    icon.alpha_composite(head, (36, 48))
    return icon


def main() -> int:
    CHAR.mkdir(parents=True, exist_ok=True)
    DESIGN.mkdir(exist_ok=True)
    ref_path = DESIGN / "character_ref.png"
    if not ref_path.exists():
        print("missing", ref_path)
        return 1
    ref = Image.open(ref_path).convert("RGB")
    front = clean_front(ref)
    side = clean_side(ref)
    front.save(CHAR / "front_idle.png")
    side.save(CHAR / "side_swim.png")
    for name, im in make_expressions(front).items():
        im.save(CHAR / f"{name}.png")
    icon = make_icon(front)
    icon.save(CHAR / "icon.png")
    icon.save(ROOT / "SysAtlas" / "全图标库" / "图标" / "pet.ico", format="ICO",
              sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    # previews
    for name in ("front_idle", "front_blink", "front_happy", "front_sleep", "side_swim"):
        im = Image.open(CHAR / f"{name}.png").convert("RGBA")
        bg = Image.new("RGBA", im.size, (11, 22, 38, 255))
        bg.alpha_composite(im)
        bg.convert("RGB").save(PREVIEW / f"{name}_dark.png")
    print("front", front.size, "side", side.size, "icon", icon.size)
    return 0


if __name__ == "__main__":
    sys.exit(main())
