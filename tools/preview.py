"""Render a contact sheet for visual iteration. Run: python tools/preview.py"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image, ImageDraw, ImageFilter  # noqa: E402

from app.renderer import Renderer, font  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def backdrop(w: int, h: int) -> Image.Image:
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / h
        r = int(20 + 28 * t)
        g = int(44 + 34 * t)
        b = int(84 + 40 * t)
        d.line([(0, y), (w, y)], fill=(r, g, b))
    # soft desktop-like blobs
    blobs = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    bd = ImageDraw.Draw(blobs)
    bd.ellipse([w * 0.05, h * 0.1, w * 0.55, h * 0.55], fill=(80, 170, 255, 60))
    bd.ellipse([w * 0.55, h * 0.35, w * 1.05, h * 0.9], fill=(255, 130, 190, 36))
    blobs = blobs.filter(ImageFilter.GaussianBlur(40))
    img = Image.alpha_composite(img.convert("RGBA"), blobs).convert("RGB")
    return img


def main() -> int:
    r = Renderer(1.0)

    sheet = [
        ("idle", "你好呀！我是大肥鱼，一位住在你桌面上的蓝发鱼娘～"),
        ("happy", "好开心！再摸摸头嘛～"),
        ("eat", "白米饭！啊呜——"),
        ("drag", "哇啊啊～要飞起来啦！"),
        ("talk", "今天也要一起加油鸭！"),
    ]
    # Each cell must fit the full composed frame (bubble area + pet +
    # shadow).  Using only the pet height clipped the feet and let the next
    # row overlap the previous pet.
    cell_w, cell_h = r.size
    cols, rows = 3, 2
    pad = 24
    top = 56
    canvas = backdrop(cols * cell_w + pad * (cols + 1), top + rows * cell_h + pad * (rows + 1))
    d = ImageDraw.Draw(canvas)
    d.text((pad, 16), "大肥鱼 · 状态预览", font=font(26, bold=True), fill=(235, 245, 255))
    for idx, (state, text) in enumerate(sheet):
        col, row = idx % cols, idx // cols
        x = pad + col * (cell_w + pad)
        y = top + row * (cell_h + pad)
        frame = r.compose(state, 0.0, text)
        canvas.paste(frame.image, (x, y), frame.image)
        d.rounded_rectangle([x, y, x + cell_w, y + cell_h], radius=14, outline=(120, 200, 255, 110), width=2)
        d.text((x + 10, y + 8), state, font=font(15), fill=(160, 220, 255))
    out = ROOT / "预览.png"
    canvas.save(out)
    print("saved", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
