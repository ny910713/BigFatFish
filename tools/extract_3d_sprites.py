from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "SysAtlas" / "预览" / "video_3d"
DST = ROOT / "SysAtlas" / "静态"


def cut_background(path: Path) -> Image.Image:
    img = Image.open(path).convert("RGBA")
    rgb = np.asarray(img.convert("RGB")).astype(np.int16)
    h, w = rgb.shape[:2]
    border = np.concatenate([
        rgb[:8].reshape(-1, 3), rgb[-8:].reshape(-1, 3),
        rgb[:, :8].reshape(-1, 3), rgb[:, -8:].reshape(-1, 3),
    ])
    bg = np.median(border, axis=0)
    dist = np.sqrt(((rgb - bg) ** 2).sum(axis=2))
    mask = Image.fromarray(np.where(dist < 27, 0, 255).astype(np.uint8), "L").copy()
    mask = mask.filter(ImageFilter.MaxFilter(5))
    for seed in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
        ImageDraw.floodfill(mask, seed, 128, thresh=0)
    base = (np.asarray(mask) != 128).astype(np.uint8) * 255

    # Close the white sock openings inside the shoes, then thin the outer edge again.
    closed = Image.fromarray(base, "L").filter(ImageFilter.MaxFilter(31)).filter(ImageFilter.MinFilter(31))
    alpha = np.asarray(closed).copy()

    lum = rgb.mean(axis=2)
    sat = rgb.max(axis=2) - rgb.min(axis=2)
    shoe = (sat > 18) & (lum < 145) & (np.arange(h)[:, None] > h * 0.55)
    ys = np.where(shoe.any(axis=1))[0]
    if len(ys):
        feet = int(ys.max())
        alpha[feet + 2:, :] = 0
        # The contact shadow is a wide ellipse. Keep the shoe span, drop everything
        # pale outside it and in the gap between the two shoes.
        gap_clear = None
        bottom_xs = np.where(shoe[min(h - 1, feet - 2)])[0]
        if len(bottom_xs):
            bgroups = []
            st = pr = int(bottom_xs[0])
            for x in bottom_xs[1:]:
                x = int(x)
                if x - pr > 6:
                    bgroups.append((st, pr))
                    st = x
                pr = x
            bgroups.append((st, pr))
            if len(bgroups) > 1:
                bgaps = [(bgroups[i][1], bgroups[i + 1][0]) for i in range(len(bgroups) - 1)]
                bg = max(bgaps, key=lambda g: g[1] - g[0])
                if bg[1] - bg[0] >= 9:
                    gap_clear = bg
        for y in range(max(0, feet - 70), min(h, feet + 3)):
            xs = np.where(shoe[y])[0]
            if not len(xs):
                continue
            groups = []
            start_x = prev_x = int(xs[0])
            for x in xs[1:]:
                x = int(x)
                if x - prev_x > 6:
                    groups.append((start_x, prev_x))
                    start_x = x
                prev_x = x
            groups.append((start_x, prev_x))
            left = max(0, groups[0][0] - 6)
            right = min(w, groups[-1][1] + 7)
            alpha[y, :left] = 0
            alpha[y, right:] = 0
        if gap_clear is not None:
            alpha[max(0, feet - 70):feet + 2, gap_clear[0] + 1:gap_clear[1]] = 0

    alpha_img = Image.fromarray(alpha, "L").filter(ImageFilter.GaussianBlur(0.55))
    img.putalpha(alpha_img)
    box = alpha_img.getbbox()
    if box:
        pad = 8
        img = img.crop((max(0, box[0] - pad), max(0, box[1] - pad),
                        min(w, box[2] + pad), min(h, max(box[1] + 1, box[3] - 2))))
    return img


def main() -> None:
    frames = {
        "front": "f_0_15.png",
        "side_l": "f_2_00.png",
        "back": "f_2_55.png",
        "side_r": "f_4_00.png",
        "three_quarter": "f_4_45.png",
        "closed": "f_4_95.png",
        "happy": "f_5_55.png",
    }
    sprites = {k: cut_background(SRC / v) for k, v in frames.items()}

    mapping = {
        "front_idle.png": "front",
        "front_smile.png": "happy",
        "front_blink.png": "closed",
        "sit_smile.png": "front",
        "sit_blink.png": "closed",
        "back_idle.png": "back",
        "side_left.png": "side_l",
        "side_right.png": "side_r",
        "feed_happy.png": "happy",
        "eat_open.png": "front",
        "eat_chew.png": "front",
        "eat_blink.png": "closed",
        "drink_open.png": "front",
        "drink_blink.png": "closed",
        "pray_drag.png": "three_quarter",
    }
    for name, key in mapping.items():
        sprites[key].save(DST / name, "PNG", optimize=True)

    # Square head avatar/icon from the happy face.
    happy = sprites["happy"]
    face = happy.crop((0, 0, happy.width, int(happy.height * 0.56)))
    side = min(face.width, face.height)
    fx = (face.width - side) // 2
    face = face.crop((fx, 0, fx + side, side))
    face = face.resize((512, 512), Image.LANCZOS)
    for name in ("avatar.png", "icon.png"):
        target = DST / name
        try:
            target.chmod(0o666)
        except OSError:
            pass
        face.save(target, "PNG", optimize=True)

    # Preview on the pet's dark desktop background.
    order = ["front", "closed", "happy", "three_quarter", "side_l", "back", "side_r"]
    cell = (360, 560)
    sheet = Image.new("RGB", (cell[0] * len(order), cell[1]), (9, 18, 32))
    for i, key in enumerate(order):
        s = sprites[key]
        s.thumbnail((cell[0] - 30, cell[1] - 30), Image.LANCZOS)
        sheet.paste(s, (i * cell[0] + (cell[0] - s.width) // 2,
                        cell[1] - s.height - 20), s)
    sheet.save(ROOT / "SysAtlas" / "预览" / "video_3d_sprites.png")
    print("written", len(mapping), "sprites", sprites["front"].size)


if __name__ == "__main__":
    main()
