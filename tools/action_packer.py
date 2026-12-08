"""Action asset packing helpers: PNG sequence -> WebP sheet + JSON / WebM.

The runtime format is one WebP grid plus one JSON sidecar per action:

    <category>/<action>.webp
    <category>/<action>.json

Frames are stored row-major.  JSON keeps the upstream spritesheet keys
(FrameWidth/FrameHeight/Columns/Rows/FrameCount/SampleFps) so packs from the
''supplement'' folders can be used directly, plus runner keys (id/role/loop).
"""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image


def frame_files(folder: Path) -> list[Path]:
    return sorted(folder.glob("*.png"))


def _write_json(path: Path, payload: dict) -> None:
    try:
        os.chmod(path, 0o666)
    except OSError:
        pass
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                    encoding="utf-8")


def _choose_layout(count: int, cell_w: int, cell_h: int,
                   max_edge: int, columns: int | None = None) -> tuple[int, int, float]:
    """Return (columns, rows, scale) fitting max_edge when possible."""
    cols = columns or min(8, max(1, count))
    rows = max(1, math.ceil(count / cols))
    scale = min(1.0,
                max_edge / max(1, cols * cell_w),
                max_edge / max(1, rows * cell_h))
    return cols, rows, max(0.05, scale)


def pack_png_folder(folder: Path, output_parent: Path,
                    name: str | None = None,
                    role: str = "idle",
                    loop: bool = True,
                    category: str | None = None,
                    fps: int = 12,
                    columns: int | None = None,
                    max_edge: int = 16383,
                    lossless: bool = True,
                    quality: int = 92) -> tuple[Path, Path]:
    """Pack a PNG action folder into <name>.webp + <name>.json."""
    files = frame_files(folder)
    if not files:
        raise ValueError(f"no PNG frames in {folder}")
    images = []
    max_w = max_h = 0
    for path in files:
        with Image.open(path) as im:
            frame = im.convert("RGBA")
        images.append(frame)
        max_w = max(max_w, frame.width)
        max_h = max(max_h, frame.height)
    cols, rows, scale = _choose_layout(len(images), max_w, max_h, max_edge, columns)
    cw = max(1, round(max_w * scale))
    ch = max(1, round(max_h * scale))
    sheet = Image.new("RGBA", (cw * cols, ch * rows), (0, 0, 0, 0))
    for index, frame in enumerate(images):
        if frame.size != (cw, ch):
            frame = frame.resize((max(1, round(frame.width * scale)),
                                  max(1, round(frame.height * scale))), Image.LANCZOS)
        col = index % cols
        row = index // cols
        x = col * cw + (cw - frame.width) // 2
        y = row * ch + (ch - frame.height)
        sheet.alpha_composite(frame, (x, y))
    name = name or folder.name
    output_parent.mkdir(parents=True, exist_ok=True)
    webp_path = output_parent / f"{name}.webp"
    json_path = output_parent / f"{name}.json"
    for target in (webp_path, json_path):
        if target.exists():
            try:
                os.chmod(target, 0o666)
            except OSError:
                pass
    sheet.save(webp_path, "WEBP", lossless=lossless,
               quality=max(1, min(100, quality)), method=4)
    payload = {
        "id": name,
        "role": role,
        "loop": bool(loop),
        "category": category or output_parent.name,
        "source": folder.name,
        "FrameWidth": cw,
        "FrameHeight": ch,
        "Columns": cols,
        "Rows": rows,
        "FrameCount": len(images),
        "SampleFps": max(1, int(fps)),
        "Alpha": "RGBA",
        "ImageFormat": "webp",
        "Lossless": bool(lossless),
        "frame_size": [cw, ch],
    }
    _write_json(json_path, payload)
    return webp_path, json_path


def read_sheet_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def pack_png_folder_to_webm(folder: Path, output: Path | None = None,
                            fps: int = 12) -> Path:
    """Encode a PNG sequence back to an alpha VP9 WebM."""
    files = frame_files(folder)
    if not files:
        raise ValueError(f"no PNG frames in {folder}")
    try:
        import imageio_ffmpeg
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"ffmpeg unavailable: {exc}") from exc
    output = output or (folder.parent / f"{folder.name}.webm")
    if output.exists():
        try:
            os.chmod(output, 0o666)
        except OSError:
            pass
    with tempfile.TemporaryDirectory(prefix="_png2webm_") as tmp:
        tmp_dir = Path(tmp)
        for index, path in enumerate(files):
            shutil.copy2(path, tmp_dir / f"{index:04d}.png")
        cmd = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-framerate", str(max(1, int(fps))),
            "-start_number", "0",
            "-i", str(tmp_dir / "%04d.png"),
            "-c:v", "libvpx-vp9",
            "-pix_fmt", "yuva420p",
            "-b:v", "0", "-crf", "30",
            "-auto-alt-ref", "0",
            "-an", str(output),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True,
                                encoding="utf-8", errors="replace")
        if result.returncode != 0:
            raise RuntimeError((result.stderr or result.stdout or "ffmpeg failed")[-1000:])
    return output


def install_sheet_pair(webp_source: Path, json_source: Path,
                       target_dir: Path, target_name: str,
                       role: str, loop: bool, category: str) -> tuple[Path, Path]:
    """Copy an existing sheet pair and refresh runner metadata."""
    target_dir.mkdir(parents=True, exist_ok=True)
    webp_path = target_dir / f"{target_name}.webp"
    json_path = target_dir / f"{target_name}.json"
    shutil.copy2(webp_source, webp_path)
    payload = read_sheet_json(json_source)
    payload.update({
        "id": target_name,
        "role": role,
        "loop": bool(loop),
        "category": category,
        "source": json_source.name,
    })
    _write_json(json_path, payload)
    return webp_path, json_path


def delete_png_folder(folder: Path) -> None:
    """Remove an action folder after its sheet pair has been written."""
    for path in folder.rglob("*"):
        try:
            os.chmod(path, 0o666)
        except OSError:
            pass
    shutil.rmtree(folder)
