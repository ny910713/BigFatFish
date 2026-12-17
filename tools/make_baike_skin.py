"""Build the Baike-illustration skin (transparent cutout + blink/sleep + icon)."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
CHAR = ROOT / "SysAtlas" / "静态"
DESIGN = ROOT / "SysAtlas" / "素材源图"
PREVIEW = ROOT / "SysAtlas" / "预览"
CLASSIC = DESIGN / "classic_sprites"

L_EYE = [(174, 190), (184, 179), (204, 177), (219, 185), (225, 198),
         (221, 212), (202, 219), (180, 217), (170, 204)]
R_EYE = [(254, 190), (264, 179), (284, 177), (304, 180), (322, 189),
         (327, 201), (321, 212), (303, 219), (281, 219), (260, 211), (250, 199)]


def make_icon(clean: Image.Image) -> Image.Image:
    head = clean.crop((75, 0, 355, 285))
    icon = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
    d = ImageDraw.Draw(icon)
    for i in range(20, 0, -1):
        shade = (36, 78, 150) if i % 2 else (48, 104, 186)
        d.ellipse([256 - i * 12, 256 - i * 12, 256 + i * 12, 256 + i * 12], fill=(*shade, 255))
    d.ellipse([14, 14, 498, 498], fill=(24, 54, 112, 255), outline=(130, 200, 255, 255), width=9)
    head = head.resize((440, 440), Image.LANCZOS)
    icon.alpha_composite(head, (36, 50))
    return icon


def _gradient(size, box, top, bottom):
    x0, y0, x1, y1 = box
    g = Image.new("RGB", (max(1, x1 - x0), max(1, y1 - y0)))
    d = ImageDraw.Draw(g)
    for y in range(g.height):
        t = y / max(1, g.height - 1)
        c = tuple(round(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
        d.line([(0, y), (g.width, y)], fill=c)
    out = Image.new("RGBA", size, (0, 0, 0, 0))
    out.paste(g, (x0, y0))
    return out


def _fill_eye(orig: Image.Image, poly, box) -> Image.Image:
    """Remove sclera/iris only; keep skin, lashes and brows."""
    im = orig.copy()
    arr = np.array(orig.convert("RGBA"))
    R, G, B = arr[:, :, 0].astype(int), arr[:, :, 1].astype(int), arr[:, :, 2].astype(int)
    h, w = arr.shape[:2]

    pm = Image.new("L", (w, h), 0)
    ImageDraw.Draw(pm).polygon(poly, fill=255)
    pm = pm.filter(ImageFilter.GaussianBlur(1.5))
    inside = np.array(pm) > 30

    white = (R > 232) & (G > 230) & (B > 226)
    blue = (B > R + 18) & (B > 95)
    dark = np.maximum(np.maximum(R, G), B) < 145
    lash = (np.maximum(np.maximum(R, G), B) < 190) & (B <= G + 22) & (R >= B - 12)
    target = inside & (white | blue | dark) & ~lash
    alpha = Image.fromarray((target * 255).astype("uint8"), "L").filter(ImageFilter.GaussianBlur(1.2))
    im.paste(_gradient(im.size, box, (246, 207, 197), (255, 231, 221)), (0, 0), alpha)

    # original warm/black lash line returns on top
    crop = orig.crop(box)
    a = np.array(crop)
    rr, gg, bb = a[:, :, 0].astype(int), a[:, :, 1].astype(int), a[:, :, 2].astype(int)
    lm = (np.maximum(np.maximum(rr, gg), bb) < 185) & (bb <= gg + 25) & (rr >= bb - 15)
    lm = Image.fromarray((lm * 255).astype("uint8"), "L").filter(ImageFilter.GaussianBlur(0.6))
    im.paste(crop, box[:2], lm)
    return im


def _close_mouth(im: Image.Image) -> Image.Image:
    im = im.copy()
    arr = np.array(im.convert("RGBA"))
    R, G, B = arr[:, :, 0].astype(int), arr[:, :, 1].astype(int), arr[:, :, 2].astype(int)
    h, w = arr.shape[:2]
    pm = Image.new("L", (w, h), 0)
    ImageDraw.Draw(pm).polygon([(222, 208), (290, 208), (288, 246), (224, 246)], fill=255)
    inside = np.array(pm.filter(ImageFilter.GaussianBlur(2))) > 30
    red = (R > 155) & (R > G + 55) & (R > B + 45)
    teeth = (R > 238) & (G > 235) & (B > 232)
    target = inside & (red | teeth)
    alpha = Image.fromarray((target * 255).astype("uint8"), "L").filter(ImageFilter.GaussianBlur(1.8))
    im.paste(_gradient(im.size, (220, 206, 292, 248), (255, 236, 226), (252, 214, 204)),
             (0, 0), alpha)
    d = ImageDraw.Draw(im)
    d.arc([238, 224, 272, 240], start=12, end=168, fill=(170, 92, 102, 255), width=3)
    return im


def closed_eyes(clean: Image.Image, close_mouth: bool = False) -> Image.Image:
    im = _fill_eye(clean, L_EYE, (168, 174, 230, 222))
    im = _fill_eye(im, R_EYE, (248, 174, 332, 222))
    if close_mouth:
        im = _close_mouth(im)
    return im


def main() -> int:
    clean = Image.open(DESIGN / "baike_cut_clean.png").convert("RGBA")
    blink = closed_eyes(clean, close_mouth=False)
    sleep = closed_eyes(clean, close_mouth=False)

    if not CLASSIC.exists():
        CLASSIC.mkdir(parents=True, exist_ok=True)
        for p in CHAR.iterdir():
            if p.is_file():
                shutil.copy2(p, CLASSIC / p.name)

    for name in ("front_idle", "front_happy", "side_swim"):
        clean.save(CHAR / f"{name}.png")
    blink.save(CHAR / "front_blink.png")
    sleep.save(CHAR / "front_sleep.png")

    icon = make_icon(clean)
    icon.save(CHAR / "icon.png")
    icon.save(ROOT / "SysAtlas" / "全图标库" / "图标" / "pet.ico", format="ICO",
              sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])

    for name, color in (("light", (245, 245, 245, 255)), ("dark", (11, 22, 38, 255))):
        for label, im in (("idle", clean), ("blink", blink), ("sleep", sleep)):
            w = round(im.width * 290 / im.height)
            r = im.resize((w, 290), Image.LANCZOS)
            bg = Image.new("RGBA", (360, 360), color)
            bg.alpha_composite(r, ((360 - w) // 2, 60))
            bg.convert("RGB").save(PREVIEW / f"baike_skin_{label}_{name}.png")
    print("new skin:", clean.size, "icon", icon.size)
    return 0


if __name__ == "__main__":
    sys.exit(main())
