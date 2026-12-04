"""Extract BigFish compat WebM alpha frames into Big fat fish action assets."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SRC = Path(r"E:\Program\DP Studio\Big-Fish\assets\fish\compat")
FFMPEG = ROOT / "vendor" / "pylibs" / "imageio_ffmpeg" / "binaries" / "ffmpeg-win-x86_64-v9.0.2.exe"
DST = ROOT / "SysAtlas" / "默认动作"
TMP = ROOT / "SysAtlas" / "预览" / "action_tmp"

CATEGORY = {
    "idle_breath": "原地", "idle_float": "原地", "idle_sway": "原地", "idle_bubbles": "原地",
    "blink": "点击回应", "pet": "点击回应", "hearts": "点击回应",
    "eat": "吃", "drink": "吃", "drag": "其他动作",
}

CLIPS = {
    "idle_breath": ("待机呼吸休闲", 120, True, 0),
    "idle_float": ("原地漂浮踏步", 120, True, 0),
    "idle_sway": ("轻快摇摆舞", 120, True, 0),
    "idle_bubbles": ("鲸鱼吐泡泡特效", 120, True, 0),
    "blink": ("待机呼吸休闲", 9, False, 17),
    "pet": ("点击回应-挠痒咯咯笑", 30, False, 42),
    "drag": ("被鼠标拖拽悬空反馈", 120, True, 0),
    "hearts": ("凭空生花", 36, False, 0),
    "eat": ("吃白饭", 48, False, 0),
    "drink": ("吃西瓜", 30, False, 0),
}


def extract(name: str, target: Path, limit: int, skip: int) -> None:
    tmp = TMP / name
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    cmd = [
        str(FFMPEG), "-hide_banner", "-loglevel", "error",
        "-c:v", "libvpx-vp9", "-i", str(SRC / (name + ".webm")),
        "-vf", "fps=12", "-pix_fmt", "rgba",
        str(tmp / "f_%04d.png"), "-y",
    ]
    subprocess.run(cmd, check=True)
    files = sorted(tmp.glob("f_*.png"))[skip:skip + limit]
    if not files:
        raise RuntimeError("no frames: " + name)

    # Union of visible alpha bounds, so the character/effects stay in frame.
    left = top = 10**6
    right = bottom = 0
    for p in files:
        im = Image.open(p).convert("RGBA")
        box = im.getchannel("A").point(lambda a: 255 if a >= 8 else 0).getbbox()
        if box:
            left = min(left, box[0])
            top = min(top, box[1])
            right = max(right, box[2])
            bottom = max(bottom, box[3])
    if left >= right or top >= bottom:
        raise RuntimeError("empty alpha: " + name)
    pad = 3
    left = max(0, left - pad)
    top = max(0, top - pad)
    right = min(640, right + pad)
    bottom = min(360, bottom + pad)

    target.mkdir(parents=True, exist_ok=True)
    for old in target.glob("*.png"):
        old.unlink()
    for i, p in enumerate(files):
        im = Image.open(p).convert("RGBA").crop((left, top, right, bottom))
        im.save(target / f"{i:04d}.png", "PNG", optimize=True)
    print(name, len(files), (right - left, bottom - top))


def main() -> None:
    DST.mkdir(parents=True, exist_ok=True)
    meta = {}
    for key, (name, limit, loop, skip) in CLIPS.items():
        target = DST / CATEGORY[key] / key
        extract(name, target, limit, skip)
        meta[key] = {
            "source": name,
            "fps": 12,
            "count": len(list(target.glob("*.png"))),
            "loop": loop,
            "category": CATEGORY[key],
            "role": "idle" if key.startswith("idle_") else key,
        }
    for key, info in meta.items():
        (DST / info["category"] / key / "action.json").write_text(
            json.dumps({"id": key, **info}, ensure_ascii=False, indent=2), encoding="utf-8")
    (DST / "actions.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    shutil.rmtree(TMP, ignore_errors=True)
    print("actions", len(meta))


if __name__ == "__main__":
    main()
