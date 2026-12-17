"""WebM / WebP spritesheet -> continuous PNG action frames for the pet tree.

Output layout:
    action/<category>/<video-stem>/
        0000.png
        0001.png
        ...
        action.json

The action player defaults to 12 fps.  We deliberately use 12 fps and a
640px-wide frame so each 10 second source becomes 120 manageable PNG files.
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import stat
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import traceback
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageChops, ImageDraw
import numpy as np

try:
    from action_packer import pack_png_folder, pack_png_folder_to_webm
except Exception:  # PyInstaller sibling import
    from tools.action_packer import pack_png_folder, pack_png_folder_to_webm

# Local sprite sheets can exceed Pillow's default decompression-bomb limit.
Image.MAX_IMAGE_PIXELS = None

FPS = 12
WIDTH = 640
APP_TITLE = "Big fat fish · 动作资源转帧工具"
try:
    _TEMP_ROOT = Path(os.environ.get(
        "BLUEFISH_CACHE_DIR", str(Path(__file__).resolve().parents[1] / ".cache")
    )) / "webm"
    _TEMP_ROOT.mkdir(parents=True, exist_ok=True)
except Exception:
    _TEMP_ROOT = Path(__file__).resolve().parents[1]
LOG_PATH = _TEMP_ROOT / "big_fat_fish_webm_converter.log"
_LOG_LOCK = threading.Lock()

ROLE_BY_CATEGORY = {
    "点击回应": "pet",
    "吃喝": "eat",
    "玩耍": "hearts",
    "节日": "hearts",
}
DEFAULT_ROLE = "idle"


def default_action_dir() -> Path:
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        # Directory build lives in action/WebM转PNG帧/; its parent is the
        # actual action tree.  A one-file build would sit directly in action.
        if (exe_dir / "_internal").is_dir():
            return exe_dir.parent
        return exe_dir
    return Path(__file__).resolve().parents[1] / "action"


def scan_webm(action_dir: Path) -> list[Path]:
    found: list[Path] = []
    try:
        for current, dirnames, filenames in os.walk(action_dir):
            # Never walk into the converter's own bundled runtime.
            dirnames[:] = [d for d in dirnames if d not in {"WebMToPNG", "__pycache__"}]
            for name in filenames:
                if name.lower().endswith(".webm"):
                    found.append(Path(current) / name)
    except OSError:
        pass
    return sorted(found, key=lambda p: str(p).casefold())


def role_for_category(category: str) -> str:
    return ROLE_BY_CATEGORY.get(category, DEFAULT_ROLE)


def role_for(video: Path) -> str:
    return role_for_category(video.parent.name)


KEY_TOLERANCE = 14
KEY_FEATHER = 50
ATLAS_LIMIT_FALLBACK = (366, 314)
_ATLAS_LIMIT: tuple[int, int] | None = None


def atlas_frame_limit(action_dir: Path | None = None) -> tuple[int, int]:
    """Maximum crop size used by SysAtlas/默认动作 PNG clips."""
    global _ATLAS_LIMIT
    if _ATLAS_LIMIT is not None:
        return _ATLAS_LIMIT
    candidates = []
    if action_dir is not None:
        candidates.append(action_dir.resolve().parent / "SysAtlas" / "默认动作")
    candidates.extend([
        default_action_dir().resolve().parent / "SysAtlas" / "默认动作",
        Path(__file__).resolve().parents[1] / "SysAtlas" / "默认动作",
    ])
    max_w = max_h = 0
    for folder in candidates:
        if not folder.is_dir():
            continue
        for png in folder.rglob("*.png"):
            try:
                with Image.open(png) as im:
                    max_w = max(max_w, im.width)
                    max_h = max(max_h, im.height)
            except Exception:
                continue
        if max_w and max_h:
            _ATLAS_LIMIT = (max_w, max_h)
            return _ATLAS_LIMIT
    _ATLAS_LIMIT = ATLAS_LIMIT_FALLBACK
    return _ATLAS_LIMIT


def alpha_union(files: list[Path], threshold: int = 8) -> tuple[int, int, int, int] | None:
    left = top = 1 << 30
    right = bottom = 0
    for path in files:
        try:
            with Image.open(path) as im:
                alpha = im.convert("RGBA").getchannel("A")
                mask = alpha.point(lambda v: 255 if v > threshold else 0)
                box = mask.getbbox()
        except Exception:
            continue
        if box:
            left = min(left, box[0])
            top = min(top, box[1])
            right = max(right, box[2])
            bottom = max(bottom, box[3])
    if left >= right or top >= bottom:
        return None
    return left, top, right, bottom


def crop_sequence(files: list[Path], action_dir: Path | None = None) -> tuple[int, int]:
    """Crop one action clip to SysAtlas style, capped at the atlas maximum."""
    if not files:
        return 0, 0
    union = alpha_union(files)
    if union is None:
        return 0, 0
    left, top, right, bottom = union
    uw, uh = right - left, bottom - top
    limit_w, limit_h = atlas_frame_limit(action_dir)
    factor = min(1.0, limit_w / max(1, uw), limit_h / max(1, uh))
    out_w = max(1, round(uw * factor))
    out_h = max(1, round(uh * factor))
    for path in files:
        with Image.open(path) as source:
            frame = source.convert("RGBA").crop(union)
        if factor < 0.999:
            frame = frame.resize((out_w, out_h), Image.LANCZOS)
        try:
            os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        except OSError:
            pass
        frame.save(path, "PNG", compress_level=1)
    return out_w, out_h


def recrop_existing(action_dir: Path) -> tuple[int, int, int]:
    """Apply SysAtlas-style crop to already generated action folders."""
    folders = sorted(
        folder for folder in action_dir.rglob("*")
        if folder.is_dir() and (folder / "action.json").is_file()
        and "WebMToPNG" not in folder.parts
    )
    changed = failed = 0
    for index, folder in enumerate(folders, 1):
        files = sorted(folder.glob("*.png"))
        if not files:
            continue
        try:
            width, height = crop_sequence(files, action_dir)
            if width and height:
                meta_path = folder / "action.json"
                meta = json.loads(meta_path.read_text(encoding="utf-8-sig"))
                meta["frame_size"] = [width, height]
                try:
                    os.chmod(meta_path, stat.S_IWRITE | stat.S_IREAD)
                except OSError:
                    pass
                meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2),
                                     encoding="utf-8")
                changed += 1
        except Exception:
            failed += 1
        _say(f"[{index}/{len(folders)}] {folder.name}: recropped")
    _say(f"existing actions recropped: {changed}, failed={failed}")
    return len(folders), changed, failed


def _make_writable(path: Path) -> None:
    def fix(p: Path) -> None:
        try:
            os.chmod(p, stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC)
        except OSError:
            pass

    if not path.exists():
        return
    fix(path)
    for current, dirs, files in os.walk(path, topdown=False):
        for name in files:
            fix(Path(current) / name)
        for name in dirs:
            fix(Path(current) / name)


def remove_tree(path: Path) -> None:
    """Remove a generated folder even when old PNGs are read-only."""
    if not path.exists():
        return
    try:
        _make_writable(path)
        shutil.rmtree(path)
    except PermissionError as exc:
        raise PermissionError(
            f"拒绝访问：无法覆盖 {path}。请关闭正在占用该文件夹的图片查看器/"
            "资源管理器预览后重试。"
        ) from exc
    except OSError as exc:
        raise OSError(f"无法删除旧动作文件夹 {path}：{exc}") from exc


def has_transparency(img: Image.Image) -> bool:
    alpha = img.getchannel("A")
    hist = alpha.histogram()
    return sum(hist[:250]) > max(8, img.width * img.height // 1000)


def background_color(img: Image.Image) -> tuple[int, int, int]:
    from collections import Counter
    w, h = img.size
    samples: Counter = Counter()
    step_x = max(1, w // 80)
    step_y = max(1, h // 80)
    for x in range(0, w, step_x):
        for y in (0, h - 1):
            samples[img.getpixel((x, y))[:3]] += 1
    for y in range(0, h, step_y):
        for x in (0, w - 1):
            samples[img.getpixel((x, y))[:3]] += 1
    return samples.most_common(1)[0][0] if samples else (0, 0, 0)


def border_connected_background(img: Image.Image,
                                bg: tuple[int, int, int],
                                tolerance: int = KEY_TOLERANCE) -> np.ndarray:
    """Mask of background-coloured pixels connected to the image border.

    Only the outer background is removed.  Pixels with the same colour that
    are enclosed by the character, clothes or props stay opaque; this is what
    prevents the old global colour key from punching transparent holes in the
    subject.
    """
    rgb = np.asarray(img.convert("RGB"), dtype=np.int16)
    target = np.asarray(bg, dtype=np.int16)
    diff = np.abs(rgb - target).max(axis=2)
    candidates = diff <= int(tolerance)
    if not candidates.any():
        return np.zeros(candidates.shape, dtype=bool)
    mask = Image.fromarray(np.where(candidates, 0, 255).astype(np.uint8), "L").copy()
    w, h = mask.size
    seeds = []
    for x in range(w):
        for y in (0, h - 1):
            if mask.getpixel((x, y)) == 0:
                seeds.append((x, y))
    for y in range(h):
        for x in (0, w - 1):
            if mask.getpixel((x, y)) == 0:
                seeds.append((x, y))
    for seed in seeds:
        if mask.getpixel(seed) == 0:
            ImageDraw.floodfill(mask, seed, 128, thresh=0)
    return np.array(mask) == 128


def transparentize_frame(img: Image.Image,
                         bg: tuple[int, int, int] | None = None) -> tuple[Image.Image, bool]:
    """Remove only the border-connected background from an opaque frame.

    A global colour key is deliberately not used: if the character, clothing
    or an interactive object shares the background colour, those enclosed
    pixels must remain visible.
    """
    img = img.convert("RGBA")
    if has_transparency(img):
        return img, False
    if bg is None:
        bg = background_color(img)
    background = border_connected_background(img, bg)
    alpha = np.where(background, 0, 255).astype(np.uint8)
    img.putalpha(Image.fromarray(alpha, "L"))
    return img, True


def transparentize_file(path: Path, bg: tuple[int, int, int] | None = None) -> bool:
    with Image.open(path) as source:
        frame = source.convert("RGBA")
    frame, changed = transparentize_frame(frame, bg)
    if changed:
        try:
            os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        except OSError:
            pass
        frame.save(path, "PNG", compress_level=1)
    return changed


def transparentize_existing(action_dir: Path) -> tuple[int, int, int]:
    """Fix opaque backgrounds in already generated action folders."""
    folders = sorted(
        folder for folder in action_dir.rglob("*")
        if folder.is_dir() and (folder / "action.json").is_file()
        and "WebMToPNG" not in folder.parts
    )
    total_frames = changed_frames = failed = 0
    for index, folder in enumerate(folders, 1):
        files = sorted(folder.glob("*.png"))
        if not files:
            continue
        with Image.open(files[0]) as first:
            shared_bg = background_color(first.convert("RGBA"))
        changed_here = 0
        for frame_path in files:
            total_frames += 1
            try:
                if transparentize_file(frame_path, shared_bg):
                    changed_here += 1
            except Exception:
                failed += 1
        if changed_here:
            changed_frames += changed_here
            meta_path = folder / "action.json"
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8-sig"))
                meta["background"] = "border-connected"
                try:
                    os.chmod(meta_path, stat.S_IWRITE | stat.S_IREAD)
                except OSError:
                    pass
                meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2),
                                     encoding="utf-8")
            except Exception:
                failed += 1
        _say(f"[{index}/{len(folders)}] {folder.name}: {changed_here}/{len(files)} transparent")
    _say(f"existing actions: {changed_frames}/{total_frames} frames changed, failed={failed}")
    return total_frames, changed_frames, failed


def spritesheet_json(image_path: Path) -> Path:
    return image_path.with_suffix(".json")


def convert_spritesheet(image_path: Path, output_parent: Path,
                        overwrite: bool = True) -> tuple[int, Path]:
    """Crop a JSON-described WebP sprite sheet into action PNG frames.

    Supported metadata keys: FrameWidth, FrameHeight, Columns, Rows,
    FrameCount, SampleFps.  Frames are row-major, the format produced by the
    aboutme-pets spritesheet exporter.
    """
    image_path = image_path.resolve()
    json_path = spritesheet_json(image_path)
    _log(f"spritesheet start: {image_path} -> {output_parent}")
    if not json_path.is_file():
        raise FileNotFoundError("缺少同名 JSON：" + str(json_path))
    meta = json.loads(json_path.read_text(encoding="utf-8-sig"))
    fw = int(meta.get("FrameWidth") or 0)
    fh = int(meta.get("FrameHeight") or 0)
    cols = int(meta.get("Columns") or 0)
    rows = int(meta.get("Rows") or 0)
    count = int(meta.get("FrameCount") or 0)
    fps = max(1, min(60, int(meta.get("SampleFps") or FPS)))
    if min(fw, fh, cols, rows, count) <= 0:
        raise ValueError("JSON 缺少 FrameWidth/FrameHeight/Columns/Rows/FrameCount")
    if count > cols * rows:
        raise ValueError(f"FrameCount={count} 超过网格 {cols}×{rows}")
    output_parent = output_parent.resolve()
    output_parent.mkdir(parents=True, exist_ok=True)
    target = output_parent / image_path.stem
    if target.exists() and not overwrite:
        raise FileExistsError(str(target))
    tmp = output_parent / ("._" + image_path.stem + "_webp_tmp")
    remove_tree(tmp)
    tmp.mkdir(parents=True)
    try:
        with Image.open(image_path) as sheet:
            sheet = sheet.convert("RGBA")
            sheet_bg = background_color(sheet)
            for index in range(count):
                row, col = divmod(index, cols)
                box = (col * fw, row * fh, (col + 1) * fw, (row + 1) * fh)
                frame = sheet.crop(box)
                frame, _ = transparentize_frame(frame, sheet_bg)
                frame.save(tmp / f"{index:04d}.png", "PNG", optimize=True)
        sheet_frames = sorted(tmp.glob("*.png"))
        frame_w, frame_h = crop_sequence(sheet_frames, output_parent.parent)
        if target.exists():
            remove_tree(target)
        tmp.rename(target)
    except Exception:
        try:
            remove_tree(tmp)
        except Exception:
            pass
        raise
    category = output_parent.name
    action_meta = {
        "id": image_path.stem,
        "fps": fps,
        "loop": True,
        "count": count,
        "role": role_for_category(category),
        "category": category,
        "source": image_path.name,
        "source_json": json_path.name,
        "layout": {"frame_width": fw, "frame_height": fh,
                   "columns": cols, "rows": rows},
        "background": "border-connected",
        "frame_size": [frame_w, frame_h],
    }
    (target / "action.json").write_text(
        json.dumps(action_meta, ensure_ascii=False, indent=2), encoding="utf-8")
    _log(f"spritesheet ok: {target} frames={count} size={frame_w}x{frame_h}")
    return count, target


def ffmpeg_exe() -> str:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("找不到内置 ffmpeg：" + str(exc)) from exc


def convert_video(video: Path, overwrite: bool = True,
                  output_parent: Path | None = None) -> tuple[int, Path]:
    """Convert one WebM to an action folder and return (frame count, dir)."""
    video = video.resolve()
    target_parent = (output_parent or video.parent).resolve()
    target = target_parent / video.stem
    _log(f"video start: {video} -> {target}")
    if target.exists() and not overwrite:
        raise FileExistsError(str(target))
    tmp = target_parent / ("._" + video.stem + f"_{os.getpid()}_{time.time_ns()}_tmp")
    remove_tree(tmp)
    tmp.mkdir(parents=True)

    output_pattern = tmp / "%04d.png"
    cmd = [
        ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(video),
        "-vf", f"fps={FPS},scale={WIDTH}:-2:flags=lanczos",
        "-start_number", "0",
        str(output_pattern),
    ]
    try:
        kwargs = {"capture_output": True, "text": True,
                  "encoding": "utf-8", "errors": "replace"}
        if os.name == "nt":
            kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
        result = subprocess.run(cmd, **kwargs)
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "ffmpeg 失败").strip()
            raise RuntimeError(detail[-800:])
        frames = sorted(tmp.glob("*.png"))
        if not frames:
            raise RuntimeError("ffmpeg 没有生成任何 PNG 帧")
        with Image.open(frames[0]) as first:
            shared_bg = background_color(first.convert("RGBA"))
        for frame_path in frames:
            transparentize_file(frame_path, shared_bg)
        frame_w, frame_h = crop_sequence(frames, target_parent.parent)
        if target.exists():
            remove_tree(target)
        tmp.rename(target)
    except Exception:
        try:
            remove_tree(tmp)
        except Exception:
            pass
        raise

    frames = sorted(target.glob("*.png"))
    meta = {
        "id": video.stem,
        "fps": FPS,
        "loop": True,
        "count": len(frames),
        "role": role_for_category(target_parent.name),
        "category": target_parent.name,
        "source": video.name,
        "background": "border-connected",
        "frame_size": [frame_w, frame_h],
    }
    (target / "action.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    _log(f"video ok: {target} frames={len(frames)} size={frame_w}x{frame_h}")
    return len(frames), target


def _log(text: str) -> None:
    try:
        line = time.strftime("%Y-%m-%d %H:%M:%S ") + str(text) + "\n"
        with _LOG_LOCK:
            with open(LOG_PATH, "a", encoding="utf-8") as fh:
                fh.write(line)
    except Exception:
        pass


def _log_exception(context: str) -> None:
    _log(context + "\n" + traceback.format_exc())


def _say(text: str) -> None:
    """print() is unavailable in a windowed PyInstaller build."""
    _log(text)
    try:
        print(text, flush=True)
    except Exception:
        pass


def batch_convert(action_dir: Path, overwrite: bool = True) -> int:
    videos = scan_webm(action_dir)
    if not videos:
        _say("没有找到 .webm 文件：" + str(action_dir))
        return 0
    _say(f"发现 {len(videos)} 个 .webm，开始转换到 {action_dir}")
    failures = 0
    started = time.time()
    for index, video in enumerate(videos, 1):
        _say(f"[{index}/{len(videos)}] {video.relative_to(action_dir)}")
        try:
            count, target = convert_video(video, overwrite=overwrite)
            _say(f"    -> {target.name}: {count} 帧")
        except Exception as exc:  # noqa: BLE001
            failures += 1
            _log_exception(f"batch failed: {video}")
            _say(f"    !! 失败：{exc}")
    _say(f"完成：{len(videos) - failures}/{len(videos)}，耗时 {time.time() - started:.1f}s")
    return failures


class ConverterApp:
    def __init__(self, root: tk.Tk, action_dir: Path) -> None:
        self.root = root
        self.action_dir = action_dir
        self.videos: list[Path] = []
        self.events: queue.Queue = queue.Queue()
        self.running = False
        root.title(APP_TITLE)
        root.geometry("760x620")
        root.minsize(600, 440)
        self._build()
        _log(f"GUI start action_dir={self.action_dir} log={LOG_PATH}")
        self.refresh()
        self.root.after(80, self._poll)

    def _build(self) -> None:
        outer = tk.Frame(self.root, padx=16, pady=14)
        outer.pack(fill="both", expand=True)
        tk.Label(outer, text=APP_TITLE, font=("Microsoft YaHei UI", 14, "bold"),
                 anchor="w").pack(fill="x")
        tk.Label(outer, text="支持 WebM→PNG、WebP 精灵表→PNG、PNG→WebP+JSON、PNG→WebM",
                 fg="#666666", anchor="w").pack(fill="x", pady=(2, 8))
        limit_w, limit_h = atlas_frame_limit()
        tk.Label(outer, text=f"输出：{FPS} FPS · 自动裁切，最大 {limit_w}×{limit_h}（SysAtlas 默认动作尺寸）",
                 fg="#2c6fbb", anchor="w").pack(fill="x", pady=(0, 2))
        tk.Label(outer, text="背景处理：自动检测；不透明背景会自动抠成透明，已透明帧保持不变",
                 fg="#4f8f4f", anchor="w").pack(fill="x", pady=(0, 8))
        tk.Label(outer, text=str(self.action_dir), fg="#666666", anchor="w").pack(fill="x")
        sheet_row = tk.Frame(outer)
        sheet_row.pack(fill="x", pady=(6, 0))
        tk.Label(sheet_row, text="外部 WebM / WebP 输出位置：", anchor="w").pack(side="left")
        self.output_dir_var = tk.StringVar(value=str(self.action_dir / "其他动作"))
        self.output_entry = tk.Entry(sheet_row, textvariable=self.output_dir_var, width=30)
        self.output_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        tk.Button(sheet_row, text="浏览…", command=self.pick_output_dir,
                  relief="flat", padx=8, pady=1).pack(side="left")
        tk.Button(sheet_row, text="恢复默认", command=self.reset_output_dir,
                  relief="flat", padx=8, pady=1).pack(side="left", padx=(4, 0))
        tk.Label(outer, text="点「浏览…」可选择本机任意文件夹作为输出位置；默认是 action\\其他动作",
                 fg="#666666", anchor="w").pack(fill="x", pady=(2, 0))

        list_frame = tk.Frame(outer)
        list_frame.pack(fill="both", expand=True, pady=(8, 8))
        scroll = tk.Scrollbar(list_frame, orient="vertical")
        self.listbox = tk.Listbox(list_frame, yscrollcommand=scroll.set,
                                  activestyle="none", exportselection=False)
        scroll.configure(command=self.listbox.yview)
        scroll.pack(side="right", fill="y")
        self.listbox.pack(side="left", fill="both", expand=True)

        self.progress = ttk.Progressbar(outer, mode="determinate")
        self.progress.pack(fill="x")
        self.status = tk.Label(outer, text="", anchor="w", fg="#555555")
        self.status.pack(fill="x", pady=(4, 6))

        buttons = tk.Frame(outer)
        buttons.pack(fill="x")
        self.start_button = tk.Button(buttons, text="开始转换全部 WebM", command=self.start_all,
                                      bg="#2c6fbb", fg="white", relief="flat", padx=12, pady=4)
        self.start_button.pack(side="left")
        tk.Button(buttons, text="选择 WebM 文件…", command=self.pick_files,
                  relief="flat", padx=10, pady=4).pack(side="left", padx=6)
        tk.Button(buttons, text="选择文件夹…", command=self.pick_folder,
                  relief="flat", padx=10, pady=4).pack(side="left")
        tk.Button(buttons, text="刷新列表", command=self.refresh,
                  relief="flat", padx=10, pady=4).pack(side="left", padx=(6, 0))
        tk.Button(buttons, text="打开 action 文件夹", command=self.open_folder,
                  relief="flat", padx=10, pady=4).pack(side="left", padx=6)
        sheet_buttons = tk.Frame(outer)
        sheet_buttons.pack(fill="x", pady=(6, 0))
        self.sheet_button = tk.Button(sheet_buttons, text="转换 WebP 精灵表…",
                                      command=self.pick_spritesheets,
                                      bg="#2c6fbb", fg="white", relief="flat", padx=12, pady=4)
        self.sheet_button.pack(side="left")
        tk.Label(sheet_buttons, text="选择 640×360 精灵表 WebP（同名 JSON 自动读取）",
                 fg="#666666").pack(side="left", padx=8)
        reverse_buttons = tk.Frame(outer)
        reverse_buttons.pack(fill="x", pady=(6, 0))
        self.webp_pack_button = tk.Button(
            reverse_buttons, text="PNG 动作 → WebP+JSON…",
            command=lambda: self.pick_png_folders("webp"),
            bg="#4f8f4f", fg="white", relief="flat", padx=12, pady=4)
        self.webp_pack_button.pack(side="left")
        self.webm_pack_button = tk.Button(
            reverse_buttons, text="PNG 动作 → WebM…",
            command=lambda: self.pick_png_folders("webm"),
            bg="#4f8f4f", fg="white", relief="flat", padx=12, pady=4)
        self.webm_pack_button.pack(side="left", padx=6)
        tk.Label(reverse_buttons, text="选择包含 PNG 动作文件夹的目录",
                 fg="#666666").pack(side="left", padx=8)

        log_frame = tk.Frame(outer)
        log_frame.pack(fill="both", expand=False, pady=(8, 0))
        self.log = tk.Text(log_frame, height=7, state="disabled", wrap="word")
        log_scroll = tk.Scrollbar(log_frame, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=log_scroll.set)
        log_scroll.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)

    def _log(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _categories(self) -> list[str]:
        try:
            names = [p.name for p in self.action_dir.iterdir()
                     if p.is_dir() and p.name not in {"WebMToPNG"}
                     and not p.name.startswith(".")]
        except Exception:
            names = []
        if "其他动作" not in names:
            names.insert(0, "其他动作")
        return sorted(set(names))

    # ---------------------------------------------------------- 输出位置
    def _output_dir(self) -> Path:
        """当前选定的输出目录；不可用时回落到 action\\其他动作。"""
        default = self.action_dir / "其他动作"
        raw = ""
        try:
            raw = (self.output_dir_var.get() or "").strip()
        except Exception:
            raw = ""
        target = Path(raw) if raw else default
        try:
            target.mkdir(parents=True, exist_ok=True)
            return target
        except Exception:
            try:
                default.mkdir(parents=True, exist_ok=True)
            except Exception:
                pass
            return default

    def pick_output_dir(self) -> None:
        """选择本机任意文件夹作为输出位置。"""
        current = ""
        try:
            current = (self.output_dir_var.get() or "").strip()
        except Exception:
            current = ""
        initial = current if current and Path(current).is_dir() else str(self.action_dir)
        chosen = filedialog.askdirectory(
            parent=self.root, initialdir=initial, title="选择输出位置")
        if not chosen:
            return
        target = Path(chosen)
        if not self._writable_dir(target):
            messagebox.showwarning(
                "无法写入", f"这个文件夹没有写入权限：\n{target}", parent=self.root)
            return
        self.output_dir_var.set(str(target))
        _log(f"output dir -> {target}")

    def reset_output_dir(self) -> None:
        """回到默认的输出位置。"""
        default = self.action_dir / "其他动作"
        self.output_dir_var.set(str(default))
        _log(f"output dir reset -> {default}")

    def refresh(self) -> None:
        if self.running:
            return
        self.videos = scan_webm(self.action_dir)
        self.listbox.delete(0, "end")
        for video in self.videos:
            try:
                shown = str(video.relative_to(self.action_dir))
            except ValueError:
                shown = str(video)
            self.listbox.insert("end", shown)
        self.progress.configure(maximum=max(1, len(self.videos)), value=0)
        self.status.configure(text=f"发现 {len(self.videos)} 个 WebM")

    def open_folder(self) -> None:
        path = self.action_dir
        if not path.is_dir():
            messagebox.showerror("打开失败", f"动作目录不存在：\n{path}", parent=self.root)
            return
        errors = []
        # explorer.exe is more reliable than os.startfile for folders,
        # especially in a windowed PyInstaller build.
        try:
            explorer = Path(os.environ.get("WINDIR", r"C:\Windows")) / "explorer.exe"
            subprocess.Popen([str(explorer), str(path)])
            return
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))
        try:
            os.startfile(str(path))
            return
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))
        messagebox.showerror("打开失败", "\n".join(errors[-2:]), parent=self.root)

    def pick_files(self) -> None:
        if self.running:
            return
        names = filedialog.askopenfilenames(
            parent=self.root, initialdir=str(self.action_dir), title="选择 WebM 文件",
            filetypes=[("WebM 视频", "*.webm"), ("所有文件", "*.*")])
        if names:
            self._start([Path(n) for n in names])

    def pick_folder(self) -> None:
        if self.running:
            return
        name = filedialog.askdirectory(parent=self.root, initialdir=str(self.action_dir),
                                       title="选择包含 WebM 的文件夹")
        if name:
            folder = Path(name)
            videos = scan_webm(folder)
            if not videos:
                messagebox.showinfo("没有视频", "该文件夹中没有 .webm 文件。", parent=self.root)
                return
            self._start(videos)

    def pick_spritesheets(self) -> None:
        if self.running:
            return
        names = filedialog.askopenfilenames(
            parent=self.root, initialdir=str(self.action_dir),
            title="选择带同名 JSON 的 WebP 精灵表",
            filetypes=[("WebP 精灵表", "*.webp"), ("所有文件", "*.*")])
        if not names:
            return
        pairs = []
        missing = []
        for name in names:
            image = Path(name)
            if spritesheet_json(image).is_file():
                pairs.append(image)
            else:
                missing.append(image.name)
        if missing:
            messagebox.showwarning("缺少 JSON",
                                   "以下 WebP 缺少同名 JSON，未加入转换：\n" + "\n".join(missing),
                                   parent=self.root)
        if not pairs:
            return
        output = self._output_dir()
        existing = [p for p in pairs if (output / p.stem).exists()]
        if existing:
            answer = messagebox.askyesno(
                "替换已有动作",
                f"有 {len(existing)} 个同名动作文件夹已存在。\n"
                "继续会替换其中的 PNG 和 action.json，是否继续？",
                parent=self.root)
            if not answer:
                return
        self._start_spritesheets(pairs, output)

    @staticmethod
    def _writable_dir(path: Path) -> bool:
        try:
            path.mkdir(parents=True, exist_ok=True)
            probe = path / f"._write_probe_{os.getpid()}"
            probe.write_bytes(b"x")
            probe.unlink()
            return True
        except Exception:
            return False

    def _fallback_parent(self, folder: Path) -> Path:
        base = self.action_dir / "补充输出" / folder.parent.name
        base.mkdir(parents=True, exist_ok=True)
        return base

    def pick_png_folders(self, mode: str) -> None:
        if self.running:
            return
        chosen = filedialog.askdirectory(
            parent=self.root, initialdir=str(self.action_dir),
            title="选择包含 PNG 动作文件夹的目录（或单个动作文件夹）")
        if not chosen:
            return
        base = Path(chosen)
        folders = [p for p in base.iterdir()
                   if p.is_dir() and any(p.glob("*.png"))]
        if not folders and any(base.glob("*.png")):
            folders = [base]
        if not folders:
            messagebox.showinfo("没有 PNG 动作", "目录中没有包含 PNG 的动作文件夹。",
                                parent=self.root)
            return
        self._start_png_pack(folders, mode)

    def _start_png_pack(self, folders: list[Path], mode: str) -> None:
        if self.running or not folders:
            return
        self.running = True
        for button in (self.start_button, self.sheet_button,
                       self.webp_pack_button, self.webm_pack_button):
            button.configure(state="disabled")
        self.progress.configure(maximum=len(folders), value=0)
        self.status.configure(text="准备转换 PNG 动作…")
        threading.Thread(target=self._worker_png_pack,
                         args=(folders, mode), daemon=True).start()

    def _worker_png_pack(self, folders: list[Path], mode: str) -> None:
        failures = 0
        for index, folder in enumerate(folders, 1):
            self.events.put(("status", f"正在转换 PNG 动作 {index}/{len(folders)}：{folder.name}"))
            try:
                role, loop = "idle", True
                meta_path = folder / "action.json"
                if meta_path.is_file():
                    try:
                        meta = json.loads(meta_path.read_text(encoding="utf-8-sig"))
                        role = str(meta.get("role") or role)
                        loop = bool(meta.get("loop", loop))
                    except Exception:
                        pass
                target_parent = folder.parent
                fallback = None
                if not self._writable_dir(target_parent):
                    fallback = self._fallback_parent(folder)
                    target_parent = fallback
                    self.events.put((
                        "log",
                        f"  ! 目标目录不可写，改写到：{fallback}"))
                if mode == "webp":
                    webp, jpath = pack_png_folder(
                        folder, target_parent, name=folder.name,
                        role=role, loop=loop, category=target_parent.name,
                        max_edge=16383, lossless=True)
                    self.events.put(("log", f"  ✓ {folder.name} -> {webp} + {jpath.name}"))
                else:
                    out = pack_png_folder_to_webm(
                        folder, target_parent / f"{folder.name}.webm")
                    self.events.put(("log", f"  ✓ {folder.name} -> {out}"))
            except Exception as exc:  # noqa: BLE001
                failures += 1
                _log_exception(f"png pack failed: {folder} mode={mode}")
                self.events.put(("log", f"  ✗ {folder.name}：{exc}"))
            self.events.put(("progress", index))
        self.events.put(("done", failures))

    def start_all(self) -> None:
        if self.running:
            return
        if not self.videos:
            self.refresh()
        self._start(list(self.videos))

    def _output_parent(self, video: Path) -> Path:
        """action 内的文件留在自己的分类；外部文件输出到用户选定的位置。"""
        try:
            video.resolve().relative_to(self.action_dir.resolve())
            return video.parent
        except ValueError:
            return self._output_dir()

    def _start(self, videos: list[Path]) -> None:
        if self.running or not videos:
            return
        tasks = [(video, self._output_parent(video)) for video in videos]
        existing = [v for v, out in tasks if (out / v.stem).exists()]
        if existing:
            answer = messagebox.askyesno(
                "替换已有动作",
                f"有 {len(existing)} 个同名动作文件夹已存在。\n"
                "继续会替换其中的 PNG 和 action.json，是否继续？",
                parent=self.root)
            if not answer:
                return
        self.running = True
        self.start_button.configure(state="disabled")
        self.progress.configure(maximum=len(tasks), value=0)
        self.status.configure(text="准备转换…")
        threading.Thread(target=self._worker, args=(tasks,), daemon=True).start()

    def _worker(self, tasks: list[tuple[Path, Path]]) -> None:
        failures = 0
        for index, (video, out) in enumerate(tasks, 1):
            self.events.put(("log", f"→ {video.name} -> {out.name}"))
            self.events.put(("status", f"正在转换 {index}/{len(tasks)}：{video.name}"))
            try:
                count, target = convert_video(video, overwrite=True, output_parent=out)
                self.events.put(("log", f"  ✓ {target.name}：{count} 帧 -> {out.name}"))
            except Exception as exc:  # noqa: BLE001
                failures += 1
                _log_exception(f"convert failed: {video} -> {out}")
                self.events.put(("log", f"  ✗ {video.name}：{exc}"))
            self.events.put(("progress", index))
        self.events.put(("done", failures))

    def _start_spritesheets(self, images: list[Path], output: Path) -> None:
        if self.running or not images:
            return
        self.running = True
        self.start_button.configure(state="disabled")
        self.sheet_button.configure(state="disabled")
        self.progress.configure(maximum=len(images), value=0)
        self.status.configure(text="准备转换 WebP 精灵表…")
        threading.Thread(target=self._worker_spritesheets,
                         args=(images, output), daemon=True).start()

    def _worker_spritesheets(self, images: list[Path], output: Path) -> None:
        failures = 0
        for index, image in enumerate(images, 1):
            self.events.put(("log", f"→ {image.name}"))
            self.events.put(("status", f"正在裁帧 {index}/{len(images)}：{image.name}"))
            try:
                count, target = convert_spritesheet(image, output, overwrite=True)
                self.events.put(("log", f"  ✓ {target.name}：{count} 帧 -> {output.name}"))
            except Exception as exc:  # noqa: BLE001
                failures += 1
                _log_exception(f"spritesheet failed: {image} -> {output}")
                self.events.put(("log", f"  ✗ {image.name}：{exc}"))
            self.events.put(("progress", index))
        self.events.put(("done", failures))

    def _poll(self) -> None:
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "log":
                    self._log(str(value))
                elif kind == "status":
                    self.status.configure(text=str(value))
                elif kind == "progress":
                    self.progress.configure(value=int(value))
                elif kind == "done":
                    failures = int(value)
                    self.running = False
                    self.start_button.configure(state="normal")
                    self.sheet_button.configure(state="normal")
                    self.webp_pack_button.configure(state="normal")
                    self.webm_pack_button.configure(state="normal")
                    self.status.configure(
                        text="转换完成" if failures == 0 else f"完成，但有 {failures} 个失败")
                    self.refresh_list_only()
                    if failures == 0:
                        messagebox.showinfo("转换完成", "全部动作资源转换完成。",
                                            parent=self.root)
                    else:
                        messagebox.showwarning(
                            "部分失败",
                            f"有 {failures} 个文件转换失败。\n详细日志：{LOG_PATH}",
                            parent=self.root)
        except queue.Empty:
            pass
        self.root.after(80, self._poll)

    def refresh_list_only(self) -> None:
        self.videos = scan_webm(self.action_dir)
        self.status.configure(text=f"发现 {len(self.videos)} 个 WebM")


def run_gui(action_dir: Path) -> None:
    root = tk.Tk()
    try:
        icon = tk.PhotoImage(file=str(
            Path(__file__).resolve().parents[1] / "SysAtlas" / "全图标库" / "PC" / "avatar.png"))
        root.iconphoto(True, icon)
        root._dsh_icon = icon
    except Exception:
        pass
    ConverterApp(root, action_dir)
    root.mainloop()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--batch", action="store_true", help="convert all without GUI")
    parser.add_argument("--action-dir", default="", help="action folder")
    parser.add_argument("--spritesheet", default="", help="WebP sprite sheet with sibling JSON")
    parser.add_argument("--transparent-existing", action="store_true",
                        help="remove opaque backgrounds from generated action PNGs")
    parser.add_argument("--recrop-existing", action="store_true",
                        help="recrop generated action PNGs to SysAtlas maximum crop")
    parser.add_argument("--output-dir", default="", help="output category for spritesheet")
    parser.add_argument("--pack-webp", nargs="+", default=[], help="PNG action folder(s) -> WebP+JSON")
    parser.add_argument("--pack-webm", nargs="+", default=[], help="PNG action folder(s) -> WebM")
    parser.add_argument("--no-overwrite", action="store_true")
    args, _ = parser.parse_known_args()
    action_dir = Path(args.action_dir).expanduser() if args.action_dir else default_action_dir()
    if args.recrop_existing:
        total, changed, failed = recrop_existing(action_dir)
        print(f"recrop-existing: {changed}/{total} actions, failed={failed}")
        return 0 if failed == 0 else 1
    if args.transparent_existing:
        total, changed, failed = transparentize_existing(action_dir)
        print(f"transparent-existing: {changed}/{total} frames changed, failed={failed}")
        return 0 if failed == 0 else 1
    def writable_dir(path: Path) -> bool:
        try:
            path.mkdir(parents=True, exist_ok=True)
            probe = path / f"._write_probe_{os.getpid()}"
            probe.write_bytes(b"x")
            probe.unlink()
            return True
        except Exception:
            return False

    def fallback_parent(folder: Path) -> Path:
        base = action_dir / "补充输出" / folder.parent.name
        base.mkdir(parents=True, exist_ok=True)
        return base

    if args.pack_webp:
        failures = 0
        for raw in args.pack_webp:
            folder = Path(raw).expanduser()
            try:
                parent = folder.parent
                if not writable_dir(parent):
                    parent = fallback_parent(folder)
                    print(f"pack-webp: target unwritable, using {parent}")
                webp, jpath = pack_png_folder(folder, parent, name=folder.name,
                                              role="idle", loop=True,
                                              category=parent.name,
                                              max_edge=16383, lossless=True)
                print(f"pack-webp: {folder.name} -> {webp}, {jpath}")
            except Exception as exc:  # noqa: BLE001
                failures += 1
                print(f"pack-webp FAILED {folder}: {exc}")
        return 0 if failures == 0 else 1
    if args.pack_webm:
        failures = 0
        for raw in args.pack_webm:
            folder = Path(raw).expanduser()
            try:
                parent = folder.parent
                if not writable_dir(parent):
                    parent = fallback_parent(folder)
                    print(f"pack-webm: target unwritable, using {parent}")
                out = pack_png_folder_to_webm(folder, parent / f"{folder.name}.webm")
                print(f"pack-webm: {folder.name} -> {out}")
            except Exception as exc:  # noqa: BLE001
                failures += 1
                print(f"pack-webm FAILED {folder}: {exc}")
        return 0 if failures == 0 else 1
    if args.spritesheet:
        image = Path(args.spritesheet).expanduser()
        output = (Path(args.output_dir).expanduser() if args.output_dir
                  else action_dir / "其他动作")
        count, target = convert_spritesheet(image, output, overwrite=not args.no_overwrite)
        print(f"spritesheet: {image.name} -> {target} ({count} 帧)")
        return 0
    if args.batch:
        return batch_convert(action_dir, overwrite=not args.no_overwrite)
    run_gui(action_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
