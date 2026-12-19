#!/usr/bin/env python3
"""Build the Android chat-sticker pack from the PC ``表情图/其他`` folder.

Only the PC sticker folder named ``其他`` is shipped to Android.  The source
folder can gain new images at any time; packaging runs this tool before the
WebView assets are assembled, so new files are picked up automatically.

* static PNG/JPEG images are re-encoded as smaller WebP files;
* GIF/WebP (including animations) are copied verbatim;
* sprite-sheet WebP files with a matching JSON metadata sidecar are cropped
  and re-encoded as animated WebP, like the pet action conversion tool.

Generates:

* ``android/app/src/main/assets/chat_stickers/`` (image files)
* ``android/app/src/main/web/chat-stickers.js`` (``window.BF_CHAT_STICKERS``)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

try:
    from PIL import Image, ImageOps
except Exception as exc:  # pragma: no cover
    raise SystemExit("Pillow is required (pip install pillow): %s" % exc)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = ROOT.parent / "BigFatFish_v2.0" / "SysAtlas" / "表情图" / "其他"
DEFAULT_ASSETS = ROOT / "android" / "app" / "src" / "main" / "assets" / "chat_stickers"
DEFAULT_WEB_JS = ROOT / "android" / "app" / "src" / "main" / "web" / "chat-stickers.js"
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
STATIC_WEBP_QUALITY = 90


def _read_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def _int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _sprite_metadata(json_path: Path) -> dict | None:
    if not json_path.is_file():
        return None
    try:
        raw = _read_json(json_path)
    except Exception as exc:
        print("WARN bad sticker json %s: %s" % (json_path, exc), file=sys.stderr)
        return None
    frame_w = _int(raw.get("FrameWidth") or raw.get("frame_width"), 0)
    frame_h = _int(raw.get("FrameHeight") or raw.get("frame_height"), 0)
    size = raw.get("frame_size")
    if (not frame_w or not frame_h) and isinstance(size, list) and len(size) == 2:
        frame_w, frame_h = _int(size[0]), _int(size[1])
    count = _int(raw.get("FrameCount") if raw.get("FrameCount") is not None
                 else raw.get("count", raw.get("frame_count")), 0)
    columns = _int(raw.get("Columns") or raw.get("columns"), 0)
    rows = _int(raw.get("Rows") or raw.get("rows"), 0)
    if not frame_w or not frame_h or not count or not columns:
        return None
    if not rows:
        rows = (count + columns - 1) // columns
    fps = _int(raw.get("SampleFps") if raw.get("SampleFps") is not None
               else raw.get("fps", 12), 12)
    return {
        "frameWidth": frame_w,
        "frameHeight": frame_h,
        "count": count,
        "columns": columns,
        "rows": rows,
        "fps": max(1, fps),
        "loop": bool(raw.get("loop", True)),
        "quality": _int(raw.get("EncodingQuality"), 50),
        "alphaQuality": _int(raw.get("AlphaQuality"), 50),
    }


def _convert_sprite(source: Path, dest: Path, meta: dict) -> dict:
    sheet = Image.open(source)
    sheet.load()
    sheet = sheet.convert("RGBA")
    fw, fh = meta["frameWidth"], meta["frameHeight"]
    cols, rows, count = meta["columns"], meta["rows"], meta["count"]
    if sheet.width < cols * fw or sheet.height < rows * fh:
        raise ValueError(
            "sprite sheet %dx%d is too small for %dx%d cells of %dx%d"
            % (sheet.width, sheet.height, cols, rows, fw, fh)
        )
    left = top = 10**9
    right = bottom = 0
    frames = []
    for index in range(count):
        col, row = index % cols, index // cols
        cell = sheet.crop((col * fw, row * fh, (col + 1) * fw, (row + 1) * fh))
        alpha = cell.getchannel("A").point(lambda value: 255 if value > 8 else 0)
        bbox = alpha.getbbox()
        if bbox:
            left = min(left, bbox[0])
            top = min(top, bbox[1])
            right = max(right, bbox[2])
            bottom = max(bottom, bbox[3])
        frames.append(cell)
    if left >= right or top >= bottom:
        left, top, right, bottom = 0, 0, fw, fh
    cropped = [frame.crop((left, top, right, bottom)) for frame in frames]
    width, height = right - left, bottom - top
    delay = max(20, int(round(1000.0 / max(1, meta["fps"]))))
    # Chat stickers are looping reactions; keep the source clip intact but make
    # the animated WebP self-looping in the chat list.
    save_kwargs = dict(
        save_all=True,
        append_images=cropped[1:],
        duration=delay,
        loop=0,
        quality=max(15, min(100, meta["quality"])),
        method=4,
        alpha_quality=max(0, min(100, meta["alphaQuality"])),
    )
    try:
        cropped[0].save(dest, **save_kwargs)
    except TypeError:
        save_kwargs.pop("alpha_quality", None)
        cropped[0].save(dest, **save_kwargs)
    return {
        "kind": "animation",
        "width": width,
        "height": height,
        "frames": count,
        "fps": meta["fps"],
        "durationMs": int(round(count * 1000.0 / max(1, meta["fps"]))),
    }


def _copy_static(source: Path, dest: Path) -> dict:
    image = Image.open(source)
    image.load()
    frames = getattr(image, "n_frames", 1)
    info = {
        "kind": "animation" if frames > 1 else "image",
        "width": image.width,
        "height": image.height,
        "frames": frames,
    }
    if frames > 1:
        duration = 0
        try:
            for index in range(frames):
                image.seek(index)
                duration += int(round(image.info.get("duration", 0) or 0))
        except Exception:
            duration = 0
        info["durationMs"] = duration
    shutil.copyfile(source, dest)
    return info


def _encode_static_webp(source: Path, dest: Path) -> dict:
    """Keep full resolution but store static PNG/JPEG stickers as WebP.

    The chat bubble renders stickers at 168 CSS px; full-size 832 px artwork at
    WebP quality 90 stays crisp on high-density screens while avoiding the
    very large lossless PNG files copied by the first implementation.
    """
    image = ImageOps.exif_transpose(Image.open(source))
    image.load()
    if getattr(image, "n_frames", 1) > 1:
        raise ValueError("animated image must stay an animation")
    has_alpha = image.mode in ("RGBA", "LA") or "transparency" in image.info
    encoded = image.convert("RGBA" if has_alpha else "RGB")
    encoded.save(dest, "WEBP", quality=STATIC_WEBP_QUALITY, method=4,
                 alpha_quality=STATIC_WEBP_QUALITY)
    return {
        "kind": "image",
        "width": encoded.width,
        "height": encoded.height,
        "frames": 1,
    }


def _collect_sources(source_dir: Path) -> list[Path]:
    if not source_dir.is_dir():
        return []
    return sorted(
        (path for path in source_dir.rglob("*")
         if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS),
        key=lambda path: path.relative_to(source_dir).as_posix().lower(),
    )


def build(source_dir: Path, assets_dir: Path, web_js: Path) -> int:
    if not source_dir.is_dir():
        print("WARN chat sticker source missing: %s; keeping existing generated pack"
              % source_dir, file=sys.stderr)
        return 0 if web_js.is_file() and assets_dir.is_dir() else 1
    sources = _collect_sources(source_dir)
    if assets_dir.exists():
        shutil.rmtree(assets_dir)
    assets_dir.mkdir(parents=True, exist_ok=True)
    stickers = []
    for source in sources:
        relative = source.relative_to(source_dir).as_posix()
        lower_suffix = source.suffix.lower()
        convert_static = False
        if lower_suffix in {".png", ".jpg", ".jpeg"}:
            with Image.open(source) as probe:
                convert_static = getattr(probe, "n_frames", 1) == 1
        output_ext = ".webp" if convert_static else lower_suffix
        digest = hashlib.sha1(relative.encode("utf-8")).hexdigest()[:16]
        output_name = "sticker-%s%s" % (digest, output_ext)
        output_path = assets_dir / output_name
        try:
            if lower_suffix == ".webp" and source.with_suffix(".json").is_file():
                meta = _sprite_metadata(source.with_suffix(".json"))
                if meta:
                    info = _convert_sprite(source, output_path, meta)
                else:
                    info = _copy_static(source, output_path)
            elif convert_static:
                info = _encode_static_webp(source, output_path)
            else:
                info = _copy_static(source, output_path)
            item = {
                "id": relative,
                "name": source.name,
                "src": "../chat_stickers/" + output_name,
                "bytes": output_path.stat().st_size,
            }
            item.update(info)
            if item.get("kind") == "animation":
                item["loop"] = True
            stickers.append(item)
            print("chat sticker %-40s -> %-30s %s %dx%d"
                  % (relative, output_name, item["kind"], item["width"], item["height"]))
        except Exception as exc:
            print("WARN skip chat sticker %s: %s" % (source, exc), file=sys.stderr)
    payload = {
        "version": 1,
        "folder": source_dir.name,
        "source": "PC SysAtlas/表情图/" + source_dir.name,
        "stickers": stickers,
    }
    web_js.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    web_js.write_text(
        "/* Generated by tools/build_chat_stickers.py. Do not edit by hand. */\n"
        "window.BF_CHAT_STICKERS = " + serialized + ";\n",
        encoding="utf-8",
    )
    print("chat stickers: %d from %s" % (len(stickers), source_dir))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", default=str(DEFAULT_SOURCE),
                        help="PC sticker folder to include (default: 表情图/其他)")
    parser.add_argument("--assets", default=str(DEFAULT_ASSETS))
    parser.add_argument("--web-js", default=str(DEFAULT_WEB_JS))
    args = parser.parse_args()
    return build(Path(args.source), Path(args.assets), Path(args.web_js))


if __name__ == "__main__":
    raise SystemExit(main())
