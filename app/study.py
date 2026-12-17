"""One-shot screenshot learning with a user-selected screen region."""
from __future__ import annotations

import colorsys
import ctypes
import gzip
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from ctypes import wintypes
from pathlib import Path

from PIL import Image, ImageFilter, ImageGrab, ImageStat

from . import theme, ui_kit
from .config import DOCUMENT_MAX_CHARS
from .theme_light import LightTheme
from .ocr import Ocr
from .paths import cache_root, study_dir

# The region picker follows the light palette.
theme = LightTheme()

_VENDOR = Path(__file__).resolve().parents[1] / "vendor" / "pylibs"
if _VENDOR.exists():
    sys.path.insert(0, str(_VENDOR))

GRID_LABELS = ("左上", "中上", "右上", "左中", "中央", "右中", "左下", "中下", "右下")
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tif", ".tiff",
              ".ico", ".jfif", ".avif"}
VIDEO_EXTS = {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v",
              ".mpg", ".mpeg", ".ts", ".3gp", ".rmvb", ".mts", ".m2ts"}
TEXT_EXTS = {".txt", ".md", ".markdown", ".log", ".csv", ".tsv", ".json", ".xml",
             ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".html", ".htm",
             ".css", ".js", ".jsx", ".ts", ".tsx", ".py", ".pyw", ".java", ".c",
             ".h", ".cpp", ".hpp", ".cs", ".go", ".rs", ".php", ".rb", ".lua",
             ".sh", ".bat", ".ps1", ".sql", ".r", ".m", ".swift", ".kt", ".vue",
             ".svelte"}


SUMMARY_DOC_EXTS = {
    ".txt": "文本文件",
    ".docx": "Word 文档",
    ".doc": "Word 文档（2003）",
    ".pdf": "PDF 文档",
    ".xlsx": "Excel 表格",
    ".xls": "Excel 表格（2003）",
    ".pptx": "PowerPoint 演示文稿",
    ".ppt": "PowerPoint 演示文稿（2003）",
}
LEGACY_OFFICE_EXTS = {".doc", ".xls", ".ppt"}
MAX_SUMMARY_SOURCE_CHARS = DOCUMENT_MAX_CHARS
MAX_PDF_PAGES = 8
MAX_DOCX_PARAGRAPHS = 1200
MAX_XLSX_SHEETS = 2
MAX_XLSX_ROWS = 80
MAX_PPTX_SLIDES = 15
MAX_OOXML_XML_BYTES = 16 * 1024 * 1024
MAX_TEXT_BYTES = 1024 * 1024
MAX_PDF_BYTES = 100 * 1024 * 1024
MAX_XLSX_BYTES = 100 * 1024 * 1024


def _video_decoder_dirs() -> list[Path]:
    """Directories where the bundled imageio-ffmpeg binary can live."""
    dirs: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        dirs.append(Path(meipass) / "imageio_ffmpeg" / "binaries")
    try:
        import imageio_ffmpeg  # type: ignore
        module_file = str(getattr(imageio_ffmpeg, "__file__", "") or "")
        if module_file:
            dirs.append(Path(module_file).resolve().parent / "binaries")
    except Exception:
        pass
    dirs.append(Path(sys.executable).resolve().parent
                / "_internal" / "imageio_ffmpeg" / "binaries")
    unique: list[Path] = []
    seen: set[str] = set()
    for directory in dirs:
        key = str(directory)
        if key not in seen:
            seen.add(key)
            unique.append(directory)
    return unique


def _gzip_uncompressed_size(path: Path) -> int:
    """Read gzip's trailing ISIZE without unpacking the whole file."""
    try:
        with path.open("rb") as handle:
            handle.seek(-4, os.SEEK_END)
            return int.from_bytes(handle.read(4), "little")
    except Exception:
        return 0


def _extract_video_decoder(gz_path: Path) -> str:
    """Unpack the compressed study decoder into the shared cache once."""
    if not gz_path.is_file() or not gz_path.name.lower().endswith(".gz"):
        return ""
    target_dir = cache_root() / "ffmpeg"
    target = target_dir / gz_path.name[:-3]
    expected = _gzip_uncompressed_size(gz_path)
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        if target.is_file():
            actual = target.stat().st_size
            if expected <= 0 or actual == expected:
                return str(target)
    except OSError:
        pass
    temp = None
    try:
        with tempfile.NamedTemporaryFile(
                dir=target_dir, prefix=target.name + ".", suffix=".tmp",
                delete=False) as handle:
            temp = Path(handle.name)
        with gzip.open(gz_path, "rb") as source, temp.open("wb") as dest:
            shutil.copyfileobj(source, dest, 1024 * 1024)
        if expected > 0 and temp.stat().st_size != expected:
            raise OSError("视频解码器解压大小不符")
        os.replace(temp, target)
        temp = None
        return str(target)
    except Exception:
        try:
            if temp is not None:
                temp.unlink()
        except OSError:
            pass
        return ""


def _find_video_decoder() -> str:
    """Find or unpack ffmpeg for video learning, then fall back to PATH."""
    dirs = _video_decoder_dirs()
    for directory in dirs:
        if not directory.is_dir():
            continue
        for raw in sorted(directory.glob("ffmpeg*.exe")):
            try:
                if raw.is_file() and raw.stat().st_size > 1_000_000:
                    return str(raw)
            except OSError:
                continue
        for packed in sorted(directory.glob("ffmpeg*.exe.gz")):
            unpacked = _extract_video_decoder(packed)
            if unpacked:
                return unpacked
    try:
        import imageio_ffmpeg  # type: ignore
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).is_file():
            return str(exe)
    except Exception:
        pass
    return shutil.which("ffmpeg") or ""


class StudyMode:
    def __init__(self, app) -> None:
        self.app = app
        self.dir = study_dir()
        self.dir.mkdir(parents=True, exist_ok=True)
        for old in self.dir.glob("*.png"):
            try:
                old.unlink()
            except OSError:
                pass
        self.state_path = self.dir / "state.json"
        self.knowledge_path = self.dir / "knowledge.json"
        self._state = self._load_json(self.state_path, {})
        self._knowledge = self._load_json(
            self.knowledge_path, {"samples": 0, "colors": {}, "apps": {}}
        )
        self.ocr = Ocr()

    @staticmethod
    def _load_json(path: Path, default: dict) -> dict:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else dict(default)
        except Exception:
            return dict(default)

    @staticmethod
    def _write_json(path: Path, data: dict) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    def select_region(self, parent: tk.Misc, on_done) -> None:
        RegionSelector(self, parent, on_done)

    def capture_region(self, bbox: tuple[int, int, int, int]) -> Path:
        """Capture a selected region as a PNG for vision-model chat."""
        left, top, right, bottom = bbox
        left, right = sorted((int(left), int(right)))
        top, bottom = sorted((int(top), int(bottom)))
        left = max(0, left)
        top = max(0, top)
        if right - left < 20 or bottom - top < 20:
            raise ValueError("选区太小")
        image = ImageGrab.grab(bbox=(left, top, right, bottom),
                               all_screens=True).convert("RGB")
        shot_dir = self.dir / "screenshots"
        shot_dir.mkdir(parents=True, exist_ok=True)
        for old in sorted(shot_dir.glob("*.png"), key=lambda item: item.stat().st_mtime,
                          reverse=True)[12:]:
            try:
                old.unlink()
            except OSError:
                pass
        path = shot_dir / time.strftime("shot-%Y%m%d-%H%M%S.png")
        image.save(path, "PNG", optimize=True)
        return path

    def learn_region(self, bbox: tuple[int, int, int, int]) -> str:
        left, top, right, bottom = bbox
        left, right = sorted((int(left), int(right)))
        top, bottom = sorted((int(top), int(bottom)))
        left = max(0, left)
        top = max(0, top)
        if right - left < 20 or bottom - top < 20:
            raise ValueError("选区太小")
        image = ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True).convert("RGB")

        w, h = image.size
        small = image.resize((128, 72), Image.BILINEAR)
        mean = ImageStat.Stat(small).mean
        brightness = sum(mean) / 3.0
        gray = small.convert("L")
        contrast = ImageStat.Stat(gray).stddev[0]
        detail = ImageStat.Stat(gray.filter(ImageFilter.FIND_EDGES)).mean[0]
        bucket: dict[tuple[int, int, int], int] = {}
        for count, (r, g, b) in (small.getcolors(maxcolors=128 * 72) or []):
            key = (r // 32 * 32, g // 32 * 32, b // 32 * 32)
            bucket[key] = bucket.get(key, 0) + count
        dominant = max(bucket.items(), key=lambda kv: kv[1])[0] if bucket else (0, 0, 0)
        color_hex = "#{:02X}{:02X}{:02X}".format(*dominant)
        color_name = self._color_name(dominant)

        cells: list[tuple[float, str]] = []
        for gy in range(3):
            for gx in range(3):
                cell = gray.crop((gx * 128 // 3, gy * 72 // 3,
                                  (gx + 1) * 128 // 3, (gy + 1) * 72 // 3))
                score = ImageStat.Stat(cell.filter(ImageFilter.FIND_EDGES)).mean[0]
                cells.append((score, GRID_LABELS[gy * 3 + gx]))
        regions = "、".join(label for _, label in sorted(cells, reverse=True)[:3])

        center_x, center_y = (left + right) // 2, (top + bottom) // 2
        active = self._window_at(center_x, center_y) or "桌面"
        scene = self._scene(active)
        if detail >= 30:
            texture = "文字、线条或图标等细节很多，信息密度比较高"
        elif detail >= 14:
            texture = "有一些文字、图标或图形细节"
        else:
            texture = "画面相对简洁，可能以图片、视频或大面积色块为主"
        bright = "偏暗" if brightness < 70 else "适中" if brightness < 150 else "偏亮"
        contrast_text = "明暗对比明显" if contrast >= 55 else "明暗比较柔和"
        ocr_text = self.ocr.read(image)
        text_part = self._text_fragment(ocr_text)
        text_understanding = self._text_insight(ocr_text)

        text = (
            f"【学习完成】我看了你框选的 {w}×{h} 画面。\n"
            f"文字内容：{text_part}\n"
            f"画面内容：主色约 {color_hex}（{color_name}），整体{bright}，{contrast_text}；"
            f"细节主要集中在{regions}，{texture}。\n"
            f"我的理解：从文字看，{text_understanding}；从画面看，这像{scene}，"
            f"{self._scene_detail(scene, detail)}最近的活动窗口是「{active}」。\n"
            "说明：整张选区内所有文字、图片、视频和动态画面都参与了本机识别与分析；"
            "不保存或上传截图。"
        )

        now = time.time()
        exclusions: list = []
        samples = int(self._knowledge.get("samples", 0)) + 1
        colors = self._knowledge.get("colors", {})
        colors[color_hex] = int(colors.get(color_hex, 0)) + 1
        apps = self._knowledge.get("apps", {})
        apps[active] = int(apps.get(active, 0)) + 1
        self._knowledge = {
            "samples": samples,
            "colors": dict(sorted(colors.items(), key=lambda kv: kv[1], reverse=True)[:10]),
            "apps": dict(sorted(apps.items(), key=lambda kv: kv[1], reverse=True)[:10]),
            "last": {"time": now, "size": [w, h], "color": color_hex,
                     "detail": round(detail, 1), "active": active, "excluded": len(exclusions)},
        }
        self._state = {
            "time": now,
            "samples": samples,
            "width": w,
            "height": h,
            "color": color_hex,
            "color_name": color_name,
            "bright_label": bright,
            "detail": round(detail, 1),
            "contrast": round(contrast, 1),
            "regions": regions,
            "active": active,
            "excluded": len(exclusions),
            "ocr": ocr_text[:2000],
            "text": text,
        }
        self._write_json(self.state_path, self._state)
        self._write_json(self.knowledge_path, self._knowledge)
        return text

    # ------------------------------------------------------------- file learning
    def learn_file(self, path: str) -> str:
        p = Path(path)
        if not p.is_file():
            raise FileNotFoundError(path)
        size_mb = p.stat().st_size / (1024 * 1024)
        suffix = p.suffix.lower()
        color = theme.MUTED
        detail = 0.0
        if suffix in VIDEO_EXTS:
            text = self._learn_video(p, size_mb)
            kind = "视频"
        elif suffix in IMAGE_EXTS or self._try_image(p) is not None:
            image = self._try_image(p)
            if image is None:
                raise ValueError("图片无法解码")
            text, color, detail = self._learn_image(p, image, size_mb)
            kind = "图片"
        else:
            text, color, detail = self._learn_document(p, size_mb)
            kind = "文档"
        self._record_file(p, kind, text, color, detail)
        return text

    @staticmethod
    def _try_image(path: Path) -> Image.Image | None:
        try:
            image = Image.open(path)
            image.seek(0)
            return image.convert("RGB")
        except Exception:
            return None

    def _features(self, image: Image.Image) -> dict:
        w, h = image.size
        small = image.resize((128, 72), Image.BILINEAR)
        mean = ImageStat.Stat(small).mean
        brightness = sum(mean) / 3.0
        gray = small.convert("L")
        contrast = ImageStat.Stat(gray).stddev[0]
        detail = ImageStat.Stat(gray.filter(ImageFilter.FIND_EDGES)).mean[0]
        bucket: dict[tuple[int, int, int], int] = {}
        for count, (r, g, b) in (small.getcolors(maxcolors=128 * 72) or []):
            key = (r // 32 * 32, g // 32 * 32, b // 32 * 32)
            bucket[key] = bucket.get(key, 0) + count
        dominant = max(bucket.items(), key=lambda kv: kv[1])[0] if bucket else (0, 0, 0)
        cells: list[tuple[float, str]] = []
        for gy in range(3):
            for gx in range(3):
                cell = gray.crop((gx * 128 // 3, gy * 72 // 3,
                                  (gx + 1) * 128 // 3, (gy + 1) * 72 // 3))
                score = ImageStat.Stat(cell.filter(ImageFilter.FIND_EDGES)).mean[0]
                cells.append((score, GRID_LABELS[gy * 3 + gx]))
        regions = "、".join(label for _, label in sorted(cells, reverse=True)[:3])
        return {
            "w": w, "h": h, "brightness": brightness, "contrast": contrast,
            "detail": detail, "color": "#{:02X}{:02X}{:02X}".format(*dominant),
            "color_name": self._color_name(dominant), "regions": regions,
        }

    def _learn_image(self, p: Path, image: Image.Image, size_mb: float) -> tuple[str, str, float]:
        f = self._features(image)
        bright = "偏暗" if f["brightness"] < 70 else "适中" if f["brightness"] < 150 else "偏亮"
        texture = ("文字、线条或图标等细节很多" if f["detail"] >= 30 else
                   "有一些文字、图标或图形细节" if f["detail"] >= 14 else
                   "画面比较简洁，以图片或大面积色块为主")
        ocr_text = self.ocr.read(image)
        text = (
            f"【文件学习完成】图片：{p.name}（{f['w']}×{f['h']} · {p.suffix.upper().lstrip('.')} · {size_mb:.2f} MB）\n"
            f"文字内容：{self._text_fragment(ocr_text)}\n"
            f"画面内容：主色约 {f['color']}（{f['color_name']}），整体{bright}；"
            f"细节主要集中在{f['regions']}，{texture}。\n"
            f"我的理解：从文字看，{self._text_insight(ocr_text)}；从画面看，"
            f"{'信息量较大，像截图、海报或图表。' if f['detail'] >= 30 else '更像照片、插画或简洁的界面画面。'}\n"
            "说明：图片中的文字与画面都参与了本机识别，不保存或上传原图。"
        )
        return text, f["color"], f["detail"]

    def _learn_video(self, p: Path, size_mb: float) -> str:
        frames, info = self._video_frames(p)
        duration = self._duration_text(info.get("duration", 0))
        dims = f"{info['width']}×{info['height']}" if info.get("width") else "分辨率未知"
        dialogue_parts: list[str] = []
        if frames:
            for frame in frames:
                dialogue_parts.append(self.ocr.read(frame))
        subtitles = self._video_subtitles(p)
        if subtitles:
            dialogue_parts.insert(0, subtitles)
        dialogue = self._unique_lines(dialogue_parts)
        if frames:
            f = self._features(frames[len(frames) // 2])
            bright = "偏暗" if f["brightness"] < 70 else "适中" if f["brightness"] < 150 else "偏亮"
            dialogue_text = (self._text_fragment(dialogue) if dialogue else
                             "没有读取到内嵌字幕或画面文字；如果视频对话只有语音，当前不做语音转写。")
            return (
                f"【文件学习完成】视频：{p.name}（{duration} · {dims} · {size_mb:.2f} MB）\n"
                f"视频画面：抽取了 {len(frames)} 个关键帧；中间帧主色约 {f['color']}（{f['color_name']}），"
                f"整体{bright}，细节主要集中在{f['regions']}。\n"
                f"对话/字幕文案：{dialogue_text}\n"
                f"我的理解：从画面看，这是一段 {duration} 的视频，以{f['color_name']}为主，"
                f"{'细节较多，可能有字幕、图表或复杂场景。' if f['detail'] >= 30 else '画面相对简洁，可能是动画、演示或实拍场景。'}"
                f"从文字看，{self._text_insight(dialogue)}。\n"
                "说明：视频画面只在本机抽取关键帧并识别，字幕优先读内嵌轨道；不保存视频或截图，不上传。"
            )
        return (
            f"【文件学习完成】视频：{p.name}（{duration} · {dims} · {size_mb:.2f} MB）\n"
            "视频画面：读取了视频文件信息和容器元数据；当前环境没有可用的视频解码器，"
            "无法抽取关键帧做画面细节分析。\n"
            "对话/字幕文案：未能读取内嵌字幕或视频画面文字。\n"
            "我的理解：这是一个视频文件，可能包含动态画面、字幕或音频；建议安装视频解码组件后重试，"
            "或把视频中的关键画面截图后用「截图学习」。\n"
            "说明：只读取文件元数据，不保存或上传视频。"
        )

    @staticmethod
    def _unique_lines(blocks: list[str], limit: int = 700) -> str:
        seen: set[str] = set()
        lines: list[str] = []
        for block in blocks:
            for raw in (block or "").splitlines():
                line = re.sub(r"\s+", " ", raw).strip()
                if len(line) < 1 or line in seen:
                    continue
                seen.add(line)
                lines.append(line)
                if sum(len(x) + 1 for x in lines) >= limit:
                    return "\n".join(lines)
        return "\n".join(lines)

    @staticmethod
    def _duration_text(seconds: float) -> str:
        try:
            seconds = max(0, float(seconds))
        except Exception:
            return "时长未知"
        m, s = divmod(int(seconds), 60)
        h, m = divmod(m, 60)
        return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"

    def _video_frames(self, p: Path) -> tuple[list[Image.Image], dict]:
        ffmpeg = _find_video_decoder()
        if not ffmpeg:
            return [], {}
        info: dict = {}
        try:
            probe = subprocess.run([ffmpeg, "-hide_banner", "-i", str(p)],
                                   capture_output=True, timeout=20)
            err = probe.stderr.decode("utf-8", "ignore")
            m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", err)
            if m:
                info["duration"] = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
            m = re.search(r",\s*(\d{2,5})x(\d{2,5})", err)
            if m:
                info["width"], info["height"] = int(m.group(1)), int(m.group(2))
            m = re.search(r"(\d+(?:\.\d+)?)\s*fps", err)
            if m:
                info["fps"] = float(m.group(1))
        except Exception:
            pass
        duration = float(info.get("duration", 0) or 0)
        times = ([duration * x for x in (0.08, 0.24, 0.40, 0.56, 0.72, 0.88)]
                 if duration > 1 else [0.0])
        frames: list[Image.Image] = []
        for t in times:
            try:
                cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-ss", f"{t:.2f}",
                       "-i", str(p), "-frames:v", "1", "-vf", "scale=960:-2",
                       "-f", "image2pipe", "-vcodec", "png", "-"]
                out = subprocess.run(cmd, capture_output=True, timeout=25)
                if out.stdout:
                    img = Image.open(io.BytesIO(out.stdout)).convert("RGB")
                    frames.append(img)
            except Exception:
                continue
        return frames, info

    @staticmethod
    def _video_subtitles(p: Path) -> str:
        ffmpeg = _find_video_decoder()
        if not ffmpeg:
            return ""
        try:
            proc = subprocess.run(
                [ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(p),
                 "-map", "0:s:0?", "-f", "srt", "-"],
                capture_output=True, timeout=25,
            )
            raw = proc.stdout.decode("utf-8", "ignore")
            lines = []
            for line in raw.splitlines():
                line = line.strip()
                if not line or "-->" in line or line.isdigit() or line.upper().startswith("NOTE"):
                    continue
                line = re.sub(r"<[^>]+>", "", line)
                line = re.sub(r"\{[^}]+\}", "", line).strip()
                if line:
                    lines.append(line)
            return "\n".join(lines)
        except Exception:
            return ""

    def _learn_document(self, p: Path, size_mb: float) -> tuple[str, str, float]:
        text, kind = self._extract_document(p)
        text = re.sub(r"[ \t]+", " ", text or "").strip()
        if len(text) > DOCUMENT_MAX_CHARS:
            text = text[:DOCUMENT_MAX_CHARS]
        if not text:
            return (
                f"【文件学习完成】文档：{p.name}（{kind} · {size_mb:.2f} MB）\n"
                "学习到的内容：没有提取到可读文字，可能是扫描件、压缩包、加密文件或二进制格式。\n"
                "我的理解：我读取了文件类型和基本信息，但正文内容无法直接解析；"
                "可以把关键页面截图后用「截图学习」，或换一个可复制文字的版本。\n"
                "说明：只在本机读取文件，不保存副本、不上传。"
            ), theme.MUTED, 0.0
        preview = text[:300].replace("\n", " ")
        return (
            f"【文件学习完成】文档：{p.name}（{kind} · {size_mb:.2f} MB）\n"
            f"学习到的内容：共读取到 {len(text)} 字。开头节选：「{preview}」\n"
            f"我的理解：这看起来是一份{kind}，内容主要围绕上述文字展开；"
            f"{self._doc_insight(kind, text)}；从文字看，{self._text_insight(text)}。\n"
            "说明：文档文字只在本机提取和分析，不保存副本、不上传。"
        ), theme.MUTED, min(45.0, len(text) / 200.0)

    def extract_document_for_summary(self, path: str) -> tuple[str, str]:
        """Extract a larger, clean text representation for an LLM summary."""
        p = Path(path)
        if not p.is_file():
            raise FileNotFoundError(path)
        ext = p.suffix.lower()
        kind = SUMMARY_DOC_EXTS.get(ext)
        if not kind:
            raise ValueError(
                "文档学习支持 txt、docx、doc、pdf、xlsx、xls、pptx、ppt。")
        size = p.stat().st_size
        if size > 100 * 1024 * 1024:
            raise ValueError("文档超过 100 MB，暂不适合直接总结。")
        text = ""
        try:
            if ext in LEGACY_OFFICE_EXTS:
                text = self._extract_legacy_office(p, ext)
            elif ext == ".pdf":
                if size > MAX_PDF_BYTES:
                    raise ValueError("PDF 文件超过 100 MB，暂不适合直接总结。")
                from pypdf import PdfReader  # type: ignore
                reader = PdfReader(str(p), strict=False)
                parts = []
                for page_number, page in enumerate(reader.pages, 1):
                    if page_number > MAX_PDF_PAGES:
                        break
                    parts.append(page.extract_text() or "")
                    if sum(len(x) for x in parts) >= MAX_SUMMARY_SOURCE_CHARS:
                        break
                text = "\n".join(parts)
            elif ext == ".docx":
                # Parse the OOXML body directly. python-docx loads the whole
                # package (including images) before returning any text, which
                # is often the reason a large Word file appears to hang.
                import zipfile
                from xml.etree import ElementTree as ET
                with zipfile.ZipFile(p) as archive:
                    info = archive.getinfo("word/document.xml")
                    if info.file_size > MAX_OOXML_XML_BYTES:
                        raise ValueError("Word 文档正文过大，请拆分后再试。")
                    data = archive.read("word/document.xml")
                root = ET.fromstring(data)
                parts = []
                for paragraph in root.iter():
                    if not paragraph.tag.endswith("}p"):
                        continue
                    values = [node.text for node in paragraph.iter()
                              if node.tag.endswith("}t") and node.text]
                    if values:
                        parts.append("".join(values))
                    if (len(parts) >= MAX_DOCX_PARAGRAPHS
                            or sum(len(x) for x in parts) >= MAX_SUMMARY_SOURCE_CHARS):
                        break
                text = "\n".join(parts)
            elif ext == ".xlsx":
                if size > MAX_XLSX_BYTES:
                    raise ValueError("Excel 文件超过 100 MB，暂不适合直接总结。")
                import openpyxl  # type: ignore
                workbook = openpyxl.load_workbook(
                    str(p), read_only=True, data_only=True)
                try:
                    parts = []
                    for worksheet in workbook.worksheets[:MAX_XLSX_SHEETS]:
                        parts.append(f"[工作表] {worksheet.title}")
                        for row in worksheet.iter_rows(
                                min_row=1, max_row=MAX_XLSX_ROWS, values_only=True):
                            values = [str(value) for value in row if value is not None]
                            if values:
                                parts.append(" | ".join(values))
                        if sum(len(x) for x in parts) >= MAX_SUMMARY_SOURCE_CHARS:
                            break
                    text = "\n".join(parts)
                finally:
                    workbook.close()
            elif ext == ".pptx":
                # Like docx, avoid constructing a full Presentation object.
                import zipfile
                from xml.etree import ElementTree as ET
                with zipfile.ZipFile(p) as archive:
                    names = [name for name in archive.namelist()
                             if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)]
                    names.sort(key=lambda name: int(
                        re.search(r"slide(\d+)\.xml", name).group(1)))
                    parts = []
                    for index, name in enumerate(names[:MAX_PPTX_SLIDES], 1):
                        info = archive.getinfo(name)
                        if info.file_size > MAX_OOXML_XML_BYTES:
                            continue
                        root = ET.fromstring(archive.read(name))
                        values = [node.text for node in root.iter()
                                  if node.tag.endswith("}t") and node.text]
                        if values:
                            parts.append(f"[第 {index} 页] " + " ".join(values))
                        if sum(len(x) for x in parts) >= MAX_SUMMARY_SOURCE_CHARS:
                            break
                    text = "\n".join(parts)
            else:
                # Read a bounded prefix. The previous implementation called
                # read_bytes() before slicing, which loaded a whole large file
                # into memory (and could block for a long time).
                with p.open("rb") as handle:
                    raw_bytes = handle.read(MAX_TEXT_BYTES)
                raw = None
                if raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
                    try:
                        raw = raw_bytes.decode("utf-16")
                    except Exception:
                        raw = None
                if raw is None:
                    for encoding in ("utf-8-sig", "gbk"):
                        try:
                            raw = raw_bytes.decode(encoding)
                            break
                        except Exception:
                            continue
                if raw is None:
                    # The bounded prefix may end in the middle of a UTF-8
                    # character; trim up to three bytes before falling back
                    # to replacement decoding.
                    for trim in (1, 2, 3):
                        try:
                            raw = raw_bytes[:-trim].decode("utf-8-sig")
                            break
                        except Exception:
                            continue
                if raw is None:
                    raw = raw_bytes.decode("utf-8", "replace")
                text = raw
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError(f"{kind}读取失败：{exc}") from exc
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        text = text[:MAX_SUMMARY_SOURCE_CHARS]
        if not text:
            raise ValueError("没有提取到可读文字，可能是扫描件、加密文件或空文档。")
        return text, kind

    @staticmethod
    def _legacy_office_script() -> str:
        return r'''
$ErrorActionPreference = 'Stop'
$src = $args[0]
$out = $args[1]
$ext = [IO.Path]::GetExtension($src).ToLowerInvariant()
$text = ''
$app = $null
$doc = $null
$wb = $null
$pres = $null
try {
    if ($ext -eq '.doc') {
        $app = New-Object -ComObject Word.Application
        $app.Visible = $false
        $app.DisplayAlerts = 0
        $doc = $app.Documents.Open($src, $false, $true, $false)
        $text = $doc.Content.Text
    } elseif ($ext -eq '.xls') {
        $app = New-Object -ComObject Excel.Application
        $app.Visible = $false
        $app.DisplayAlerts = $false
        $wb = $app.Workbooks.Open($src, 0, $true)
        $sb = New-Object System.Text.StringBuilder
        foreach ($ws in $wb.Worksheets) {
            [void]$sb.AppendLine('[工作表] ' + $ws.Name)
            $used = $ws.UsedRange
            $rows = [Math]::Min([int]$used.Rows.Count, 80)
            $cols = [Math]::Min([int]$used.Columns.Count, 20)
            for ($r = 1; $r -le $rows; $r++) {
                $vals = New-Object System.Collections.Generic.List[string]
                for ($c = 1; $c -le $cols; $c++) {
                    $v = $used.Cells.Item($r, $c).Text
                    if ($null -ne $v -and ([string]$v).Trim().Length -gt 0) {
                        $vals.Add(([string]$v).Trim())
                    }
                }
                if ($vals.Count -gt 0) {
                    [void]$sb.AppendLine(($vals -join ' | '))
                }
            }
        }
        $text = $sb.ToString()
    } elseif ($ext -eq '.ppt') {
        $app = New-Object -ComObject PowerPoint.Application
        $pres = $app.Presentations.Open($src, $true, $false, $false)
        $sb = New-Object System.Text.StringBuilder
        $n = 0
        foreach ($slide in $pres.Slides) {
            $n++
            [void]$sb.AppendLine("[第 $n 页]")
            foreach ($shape in $slide.Shapes) {
                try {
                    if ($shape.HasTextFrame -eq -1 -and $shape.TextFrame.HasText -eq -1) {
                        $t = $shape.TextFrame.TextRange.Text
                        if ($t -and $t.Trim().Length -gt 0) {
                            [void]$sb.AppendLine($t.Trim())
                        }
                    }
                } catch {}
            }
        }
        $text = $sb.ToString()
    } else {
        throw 'unsupported extension'
    }
} finally {
    if ($doc) { try { $doc.Close(0) } catch {} }
    if ($wb) { try { $wb.Close($false) } catch {} }
    if ($pres) { try { $pres.Close() } catch {} }
    if ($app) { try { $app.Quit() } catch {} }
}
[IO.File]::WriteAllText($out, $text, (New-Object System.Text.UTF8Encoding($false)))
'''

    @staticmethod
    def _extract_legacy_office(p: Path, ext: str) -> str:
        """Read .doc/.xls/.ppt through the installed Office COM automation."""
        root = os.environ.get("SystemRoot", r"C:\Windows")
        powershell = (Path(root) / "System32" / "WindowsPowerShell" /
                      "v1.0" / "powershell.exe")
        if not powershell.is_file():
            raise ValueError("当前系统没有 PowerShell，无法读取旧版 Office 文件。")
        with tempfile.TemporaryDirectory(prefix="bf_office_") as tmp:
            script_path = Path(tmp) / "read_legacy_office.ps1"
            out_path = Path(tmp) / "office_text.txt"
            script_path.write_text(StudyMode._legacy_office_script(),
                                   encoding="utf-8-sig")
            try:
                proc = subprocess.run(
                    [str(powershell), "-NoProfile", "-NonInteractive",
                     "-ExecutionPolicy", "Bypass", "-File", str(script_path),
                     str(p), str(out_path)],
                    capture_output=True, timeout=60, creationflags=0x08000000,
                )
            except subprocess.TimeoutExpired as exc:
                raise ValueError("旧版 Office 文件读取超时，请关闭文件后重试。") from exc
            text = ""
            try:
                text = out_path.read_text(encoding="utf-8-sig")
            except Exception:
                text = ""
            if proc.returncode != 0 or not text.strip():
                detail = (proc.stderr or b"").decode("utf-8", "ignore").strip()
                if len(detail) > 200:
                    detail = detail[-200:]
                hint = ("请在系统中安装 Microsoft Office（Word / Excel / PowerPoint）"
                        "或把文件另存为 docx / xlsx / pptx 后重试。")
                raise ValueError(
                    "旧版 Office 文件读取失败。" + hint +
                    (f"（{detail}）" if detail else "")
                )
            return text

    @staticmethod
    def _extract_document(p: Path) -> tuple[str, str]:
        ext = p.suffix.lower()
        if ext in LEGACY_OFFICE_EXTS:
            try:
                return (StudyMode._extract_legacy_office(p, ext),
                        SUMMARY_DOC_EXTS[ext])
            except Exception:
                return StudyMode._strings_from_bytes(p), SUMMARY_DOC_EXTS[ext]
        if ext == ".pdf":
            try:
                from pypdf import PdfReader  # type: ignore
                reader = PdfReader(str(p))
                parts = []
                for page in reader.pages[:12]:
                    parts.append(page.extract_text() or "")
                return "\n".join(parts), "PDF 文档"
            except Exception:
                return StudyMode._strings_from_bytes(p), "PDF 文档"
        if ext == ".docx":
            try:
                import docx  # type: ignore
                d = docx.Document(str(p))
                parts = [para.text for para in d.paragraphs]
                for table in d.tables:
                    for row in table.rows:
                        parts.append(" | ".join(c.text for c in row.cells))
                return "\n".join(parts), "Word 文档"
            except Exception:
                return StudyMode._strings_from_bytes(p), "Word 文档"
        if ext in (".xlsx", ".xlsm", ".xltx", ".xltm"):
            try:
                import openpyxl  # type: ignore
                wb = openpyxl.load_workbook(str(p), read_only=True, data_only=True)
                parts = []
                for ws in wb.worksheets[:3]:
                    parts.append(f"[工作表] {ws.title}")
                    for row in ws.iter_rows(min_row=1, max_row=30, values_only=True):
                        vals = [str(v) for v in row if v is not None]
                        if vals:
                            parts.append(" | ".join(vals))
                wb.close()
                return "\n".join(parts), "Excel 表格"
            except Exception:
                return StudyMode._strings_from_bytes(p), "Excel 表格"
        if ext == ".pptx":
            try:
                from pptx import Presentation  # type: ignore
                prs = Presentation(str(p))
                parts = []
                for idx, slide in enumerate(prs.slides, 1):
                    if idx > 12:
                        break
                    vals = []
                    for shape in slide.shapes:
                        if hasattr(shape, "text") and shape.text:
                            vals.append(shape.text)
                    if vals:
                        parts.append(f"[第 {idx} 页] " + " ".join(vals))
                return "\n".join(parts), "PowerPoint 演示文稿"
            except Exception:
                return StudyMode._strings_from_bytes(p), "PowerPoint 演示文稿"
        if ext in TEXT_EXTS or ext in ("", ".text"):
            try:
                return p.read_text(encoding="utf-8-sig"), "文本文件"
            except UnicodeDecodeError:
                for enc in ("gbk", "utf-16", "latin-1"):
                    try:
                        return p.read_text(encoding=enc), "文本文件"
                    except Exception:
                        continue
            except Exception:
                pass
        return StudyMode._strings_from_bytes(p), "文件"

    @staticmethod
    def _strings_from_bytes(p: Path) -> str:
        try:
            data = p.read_bytes()[:2_000_000]
        except Exception:
            return ""
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            try:
                return data.decode("gbk")
            except UnicodeDecodeError:
                pass
        chunks = re.findall(rb"[\x20-\x7e]{4,}", data)
        return "\n".join(c.decode("latin-1", "ignore") for c in chunks[:120])

    @staticmethod
    def _doc_insight(kind: str, text: str) -> str:
        if "代码" in kind or any(k in kind.lower() for k in ("python", "script")):
            return "里面可能有函数、变量或命令，适合按代码片段理解"
        if "Excel" in kind:
            return "里面可能是表格、统计或清单数据"
        if "PowerPoint" in kind:
            return "里面可能是分页的演示提纲、标题和要点"
        if "PDF" in kind:
            return "里面可能是排版文档、报告或扫描内容"
        if "Word" in kind:
            return "里面可能是带段落和标题的正式文档"
        return "里面像是一段连续的说明、记录或资料"

    def _record_file(self, p: Path, kind: str, text: str,
                     color: str, detail: float) -> None:
        now = time.time()
        samples = int(self._knowledge.get("samples", 0)) + 1
        colors = self._knowledge.get("colors", {})
        colors[color] = int(colors.get(color, 0)) + 1
        apps = self._knowledge.get("apps", {})
        apps[kind] = int(apps.get(kind, 0)) + 1
        self._knowledge = {
            "samples": samples,
            "colors": dict(sorted(colors.items(), key=lambda kv: kv[1], reverse=True)[:10]),
            "apps": dict(sorted(apps.items(), key=lambda kv: kv[1], reverse=True)[:10]),
            "last": {"time": now, "source": p.name, "kind": kind,
                     "detail": round(detail, 1)},
        }
        self._state = {
            "time": now,
            "samples": samples,
            "source": p.name,
            "kind": kind,
            "color": color,
            "detail": round(detail, 1),
            "text": text,
        }
        self._write_json(self.state_path, self._state)
        self._write_json(self.knowledge_path, self._knowledge)

    def _text_fragment(self, text: str) -> str:
        clean = re.sub(r"\s+", " ", text or "").strip()
        if not clean:
            if not self.ocr.available():
                return "当前环境没有加载 OCR，暂时没有读到文字。"
            return "没有识别到清晰文字（可能是纯图片、视频画面或文字太小）。"
        length = len(clean)
        preview = clean[:220]
        return f"识别到约 {length} 字：「{preview}」"

    def _text_insight(self, text: str) -> str:
        clean = re.sub(r"\s+", " ", text or "").strip()
        if not clean:
            return "画面里没有可读文字，主要只能依据图像内容来理解"
        low = clean.lower()
        if any(k in low for k in ("def ", "class ", "import ", "function ", "#include", "```", "const ")):
            kind = "内容偏代码或技术文档，能看到程序结构和命令"
        elif len(re.findall(r"\d+(?:\.\d+)?%?", clean)) >= 5:
            kind = "内容偏数据、报表或统计，包含不少数字"
        elif any(k in low for k in ("http://", "https://", "www.")):
            kind = "内容偏网页、链接或在线资料"
        elif "?" in clean or "？" in clean or clean.count("\n") >= 4:
            kind = "内容偏对话、问答或分条记录"
        elif len(clean) > 500:
            kind = "内容是一段较长的文章或说明，信息比较完整"
        else:
            kind = "内容偏短文案、界面提示或零散信息"
        return kind

    @staticmethod
    def _window_title(hwnd: int) -> str:
        buf = ctypes.create_unicode_buffer(512)
        ctypes.windll.user32.GetWindowTextW(hwnd, buf, 512)
        return buf.value

    def _window_at(self, x: int, y: int) -> str:
        try:
            user32 = ctypes.windll.user32
            point = wintypes.POINT(int(x), int(y))
            hwnd = user32.WindowFromPoint(point)
            if hwnd:
                root = user32.GetAncestor(hwnd, 2)
                if root:
                    hwnd = root
            title = self._window_title(hwnd) if hwnd else ""
            if any(k in title for k in ("聊天", "设置")):
                return "桌面"
            return title[:80] or "桌面"
        except Exception:
            return "桌面"

    @staticmethod
    def _color_name(rgb: tuple[int, int, int]) -> str:
        r, g, b = [v / 255.0 for v in rgb]
        h, s, v = colorsys.rgb_to_hsv(r, g, b)
        if s < 0.12:
            return "黑灰" if v < 0.25 else "白灰" if v > 0.75 else "灰色"
        h *= 360
        if h < 15 or h >= 345:
            return "红色"
        if h < 45:
            return "橙色"
        if h < 70:
            return "黄色"
        if h < 165:
            return "绿色"
        if h < 200:
            return "青色"
        if h < 260:
            return "蓝色"
        if h < 320:
            return "紫色"
        return "粉色"

    @staticmethod
    def _scene(title: str) -> str:
        low = title.lower()
        if any(k in low for k in ("visual studio", "vscode", "code", "pycharm", "cursor", "sublime")):
            return "代码或开发工具界面"
        if any(k in low for k in ("browser", "chrome", "edge", "firefox", "网页", "浏览器")):
            return "网页或浏览器画面"
        if any(k in low for k in ("chat", "deepseek", "微信", "qq", "discord", "聊天")):
            return "对话或聊天界面"
        if any(k in low for k in ("video", "播放", "bilibili", "youtube", "vlc", "potplayer")):
            return "视频或播放画面"
        if any(k in low for k in ("explorer", "files", "文件", "文件夹")):
            return "文件管理器画面"
        if any(k in low for k in ("settings", "设置", "preferences")):
            return "设置界面"
        if low in ("desktop", "桌面", "program manager"):
            return "桌面"
        return "应用界面或桌面画面"

    @staticmethod
    def _scene_detail(scene: str, detail: float) -> str:
        if "代码" in scene:
            return "画面里很可能是代码、日志或开发面板，文字结构会比较密集。"
        if "网页" in scene:
            return "画面里可能是网页正文、图片和导航栏的组合。"
        if "聊天" in scene:
            return "画面里可能是对话气泡、联系人列表或消息记录。"
        if "视频" in scene:
            return "画面可能是视频帧、播放器控制条或字幕。"
        if "文件" in scene:
            return "画面里可能是文件名、图标和目录结构。"
        if detail >= 30:
            return "画面信息量较大，像是文档、表格、代码或多窗口工作区。"
        return "画面信息量适中，更像普通应用窗口或桌面。"


class RegionSelector:
    """A dimmed, full-primary-screen overlay for dragging a screenshot region."""

    def __init__(self, study: StudyMode, parent: tk.Misc, on_done) -> None:
        self.study = study
        self.parent = parent
        self.on_done = on_done
        self.bbox: tuple[int, int, int, int] | None = None
        self._start: tuple[int, int] | None = None
        self._rect_id = None
        self._size_id = None

        self.sw = parent.winfo_screenwidth()
        self.sh = parent.winfo_screenheight()

        # Only the veil is translucent (design-system dark mask). The
        # hint/buttons card lives in its own opaque window so the light-theme
        # colours and ui_kit buttons stay readable.
        self.win = tk.Toplevel(parent)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-alpha", 0.30)
        self.win.configure(bg=theme.OVERLAY_MASK)
        self.win.geometry(f"{self.sw}x{self.sh}+0+0")
        self.win.focus_force()

        self.canvas = tk.Canvas(self.win, bg=theme.OVERLAY_MASK, highlightthickness=0, bd=0,
                                cursor="crosshair")
        self.canvas.pack(fill="both", expand=True)

        # The card follows the selection and sits above it, so it never covers
        # the pixels being captured.
        self.bar = tk.Toplevel(self.win)
        self.bar.overrideredirect(True)
        self.bar.attributes("-topmost", True)
        self.bar.configure(bg=theme.PANEL)
        # 设计体系卡片：白底 + 1px BORDER 边框。
        card = ui_kit.card(self.bar, padx=16, pady=10)
        card.pack(fill="both", expand=True)
        self.hint = tk.Label(
            card, text=self.HINT_IDLE,
            bg=theme.PANEL, fg=theme.ACCENT,
            font=ui_kit.font("title", bold=True))
        self.hint.pack()
        self.buttons = tk.Frame(card, bg=theme.PANEL)
        self.ok_button = ui_kit.Button(
            self.buttons, text="确认", command=self._confirm, kind="primary",
            width=88, height=32, bg=theme.PANEL, font_role="title", bold=True)
        self.ok_button.pack(side="left", padx=(0, 8))
        ui_kit.Button(
            self.buttons, text="取消", command=self._cancel, kind="ghost",
            width=76, height=32, bg=theme.PANEL,
            font_role="title").pack(side="left")
        self._set_ok_state(False)
        self._place_card()

        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        for window in (self.win, self.bar):
            window.bind("<Escape>", lambda _e: self._cancel())
            window.bind("<Return>", lambda _e: self._confirm())

    HINT_IDLE = "拖动鼠标框选要分析的画面 · Enter确认截图，ESC关闭截图"
    HINT_SUFFIX = "Enter确认截图，ESC关闭截图"

    def _place_card(self, bbox: tuple[int, int, int, int] | None = None) -> None:
        """Centre the card on the selection's right edge, just above it."""
        try:
            self.bar.update_idletasks()
            width = max(120, self.bar.winfo_reqwidth())
            height = max(30, self.bar.winfo_reqheight())
        except Exception:
            return
        if bbox is None:
            x = max(6, (self.sw - width) // 2)
            y = 24
        else:
            _left, top, right, bottom = bbox
            x = min(max(6, right - width), max(6, self.sw - width - 6))
            above = top - height - 8
            below = bottom + 8
            if above >= 6:
                y = above
            elif below + height <= self.sh - 6:
                y = below
            else:
                y = 6
        try:
            self.bar.geometry(f"{width}x{height}+{int(x)}+{int(y)}")
            self.bar.lift()
        except Exception:
            pass

    def _show_buttons(self, visible: bool) -> None:
        try:
            if visible:
                if not self.buttons.winfo_manager():
                    self.buttons.pack(pady=(9, 0))
            else:
                self.buttons.pack_forget()
        except Exception:
            pass

    def _set_hint(self, text: str) -> None:
        try:
            self.hint.configure(text=text)
        except Exception:
            pass

    def _set_ok_state(self, enabled: bool) -> None:
        """主按钮在有可用选区时可用，否则显示禁用态（由 ui_kit 统一绘制）。"""
        try:
            self.ok_button.set_enabled(bool(enabled))
        except Exception:
            pass

    def _press(self, event) -> None:
        self._start = (int(event.x), int(event.y))
        self.bbox = None
        self._set_ok_state(False)
        self._show_buttons(False)
        self._set_hint(self.HINT_IDLE)
        self._place_card()
        if self._rect_id is not None:
            self.canvas.delete(self._rect_id)
            self._rect_id = None
        self._clear_size_badge()

    def _drag(self, event) -> None:
        if not self._start:
            return
        x0, y0 = self._start
        x1, y1 = int(event.x), int(event.y)
        if self._rect_id is None:
            self._rect_id = self.canvas.create_rectangle(
                x0, y0, x1, y1, outline=theme.ACCENT, width=2,
                fill=theme.ACCENT_SOFT, stipple="gray25",
            )
        else:
            self.canvas.coords(self._rect_id, x0, y0, x1, y1)
        self._set_hint(f"选区 {abs(x1 - x0)} × {abs(y1 - y0)} · {self.HINT_SUFFIX}")
        box = (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        self._draw_size_badge(box)
        self._place_card(box)

    def _release(self, event) -> None:
        if not self._start:
            return
        x0, y0 = self._start
        x1, y1 = int(event.x), int(event.y)
        left, right = sorted((x0, x1))
        top, bottom = sorted((y0, y1))
        if right - left < 20 or bottom - top < 20:
            self.bbox = None
            self._set_ok_state(False)
            self._show_buttons(False)
            self._set_hint("选区太小，请重新拖动框选 · ESC关闭截图")
            self._place_card()
            self._clear_size_badge()
            return
        self.bbox = (left, top, right, bottom)
        self._show_buttons(True)
        self._set_ok_state(True)
        self._set_hint(f"选区 {right - left} × {bottom - top} · {self.HINT_SUFFIX}")
        self._draw_size_badge(self.bbox)
        self._place_card(self.bbox)

    # ------------------------------------------------------------- veil HUD
    def _draw_size_badge(self, bbox: tuple[int, int, int, int]) -> None:
        """在深色遮罩上直接显示选区尺寸（OVERLAY_TEXT 只用于蒙版上的文字）。"""
        self._clear_size_badge()
        left, top, right, bottom = bbox
        width, height = max(0, right - left), max(0, bottom - top)
        if width < 20 or height < 20:
            return
        x = min(max(8, left), max(8, self.sw - 120))
        y = max(8, top - 22)
        if top - 22 < 8:
            y = min(self.sh - 26, bottom + 8)
        try:
            self._size_id = self.canvas.create_text(
                x, y, anchor="nw", text=f"{width} × {height}",
                fill=theme.OVERLAY_TEXT,
                font=ui_kit.font("small", bold=True))
        except Exception:
            self._size_id = None

    def _clear_size_badge(self) -> None:
        if self._size_id is None:
            return
        try:
            self.canvas.delete(self._size_id)
        except Exception:
            pass
        self._size_id = None

    def _confirm(self) -> None:
        if not self.bbox:
            return
        bbox = self.bbox
        self.win.grab_release()
        self.win.destroy()
        self.parent.after(150, lambda: self.on_done(bbox))

    def _cancel(self) -> None:
        try:
            self.win.grab_release()
        except Exception:
            pass
        self.win.destroy()
