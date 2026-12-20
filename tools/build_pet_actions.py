#!/usr/bin/env python3
"""Convert the PC pet action sheets into Android animated WebP actions.

The PC build ships sprite sheets (``*.webp`` + ``*.json``) under
``SysAtlas/默认动作`` (built-in actions) and ``action`` (the editable action
library shown by the Android "动作范围" chips).  Android's WebView and the
native overlay both need compact, self-playing animations, so this tool:

* crops every clip to the union of its opaque pixels (same alpha threshold as
  the PC player);
* re-encodes each clip as an animated WebP;
* writes ``assets/pet_actions/manifest.json`` and the generated
  ``web/pet-actions.js`` wrapper used by the WebView runtime.

Run from the Android repository root after updating the PC action library::

    python tools/build_pet_actions.py --source ..\\BigFatFish_v2.0

The generated files are committed with the Android project; normal APK builds
only copy them into the package.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

try:
    from PIL import Image
except Exception as exc:  # pragma: no cover
    raise SystemExit("Pillow is required (pip install pillow): %s" % exc)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = ROOT.parent / "BigFatFish_v2.0"
DEFAULT_ASSETS = ROOT / "android" / "app" / "src" / "main" / "assets" / "pet_actions"
DEFAULT_WEB_JS = ROOT / "android" / "app" / "src" / "main" / "web" / "pet-actions.js"

# Built-in action roles used by the Android overlay / pet page.
DEFAULT_STATE_ACTIONS = {
    "start": "启动-蓝鲸现世",
    "exit": "退出-女仆屈膝礼仪",
    "eat": "吃-白饭",
    "drink": "喝水",
    "drag": "拖拽悬空反馈",
    "pet_wave": "点击回应-元气挥手",
    "pet_shy": "点击回应-害羞惊讶",
    "pet_angry": "点击回应-傲娇生气",
    # PC mini-games use these two state animations when a match finishes.
    "happy": "开心跃动",
    "game_lose": "玩游戏气急败坏",
}
IDLE_ACTIONS = ["原地漂浮踏步", "原地小憩沉眠"]
BLINK_ACTION = "哈欠连天"
RANGE_CATEGORY_ORDER = ["吃喝", "节日", "表演", "玩耍", "原地", "余额", "其他"]


def _int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _read_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def _action_info(json_path: Path, sheet_path: Path, category: str, is_default: bool) -> dict | None:
    try:
        raw = _read_json(json_path)
    except Exception as exc:
        print("WARN bad action json %s: %s" % (json_path, exc), file=sys.stderr)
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
    fps = _int(raw.get("SampleFps") if raw.get("SampleFps") is not None
               else raw.get("fps", 12), 12)
    if not frame_w or not frame_h or not count or not columns:
        print("WARN incomplete action metadata %s" % json_path, file=sys.stderr)
        return None
    action_id = str(raw.get("id") or json_path.stem)
    role = raw.get("role") or "idle"
    if isinstance(role, list):
        role = role[0] if role else "idle"
    loop = raw.get("loop")
    if loop is None:
        loop = True if not is_default else True
    return {
        "id": action_id,
        "category": category,
        "role": str(role),
        "loop": bool(loop),
        "fps": max(1, fps),
        "count": count,
        "columns": columns,
        "rows": rows,
        "frameWidth": frame_w,
        "frameHeight": frame_h,
        "durationMs": int(round(count * 1000.0 / max(1, fps))),
        "sheet": str(sheet_path),
        "json": str(json_path),
        "isDefault": bool(is_default),
    }


def _collect(source: Path) -> tuple[dict, dict]:
    """Return (actions_by_id, ranges_by_category).

    Duplicate ids keep the built-in SysAtlas clip (the PC scanner processes
    SysAtlas before the user action directory).  The id still remains listed in
    its user category for the action-range scheduler.
    """
    actions: dict[str, dict] = {}
    default_dir = source / "SysAtlas" / "默认动作"
    if default_dir.is_dir():
        for folder in sorted(p for p in default_dir.iterdir() if p.is_dir()):
            for sheet in sorted(folder.glob("*.webp")):
                json_path = sheet.with_suffix(".json")
                if not json_path.is_file():
                    continue
                info = _action_info(json_path, sheet, folder.name, True)
                if info and info["id"] not in actions:
                    actions[info["id"]] = info
    ranges: dict[str, list[str]] = {}
    user_dir = source / "action"
    if user_dir.is_dir():
        for folder in sorted(p for p in user_dir.iterdir() if p.is_dir()):
            ids: list[str] = []
            for sheet in sorted(folder.glob("*.webp")):
                json_path = sheet.with_suffix(".json")
                if not json_path.is_file():
                    continue
                info = _action_info(json_path, sheet, folder.name, False)
                if not info:
                    continue
                action_id = info["id"]
                if action_id not in ids:
                    ids.append(action_id)
                if action_id not in actions:
                    actions[action_id] = info
            if ids:
                ranges[folder.name] = ids
    # Keep the familiar chip order first; append any custom categories sorted.
    ordered_ranges = {}
    for name in RANGE_CATEGORY_ORDER:
        if name in ranges:
            ordered_ranges[name] = ranges[name]
    for name in sorted(ranges):
        if name not in ordered_ranges:
            ordered_ranges[name] = ranges[name]
    return actions, ordered_ranges


def _convert_action(job: dict) -> dict:
    action_id = job["id"]
    sheet_path = Path(job["sheet"])
    out_path = Path(job["out"])
    try:
        sheet = Image.open(sheet_path)
        sheet.load()
        sheet = sheet.convert("RGBA")
        fw, fh = job["frameWidth"], job["frameHeight"]
        cols, count = job["columns"], job["count"]
        left = top = 10**9
        right = bottom = 0
        frames = []
        for index in range(count):
            col, row = index % cols, index // cols
            box = (col * fw, row * fh, (col + 1) * fw, (row + 1) * fh)
            cell = sheet.crop(box)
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
        delay = max(10, int(round(1000.0 / job["fps"])))
        out_path.parent.mkdir(parents=True, exist_ok=True)
        save_kwargs = dict(
            save_all=True,
            append_images=cropped[1:],
            duration=delay,
            loop=0,
            quality=int(job.get("quality", 40)),
            method=4,
            alpha_quality=int(job.get("alphaQuality", 60)),
        )
        try:
            cropped[0].save(out_path, **save_kwargs)
        except TypeError:
            save_kwargs.pop("alpha_quality", None)
            cropped[0].save(out_path, **save_kwargs)
        return {
            "ok": True,
            "id": action_id,
            "file": out_path.name,
            "width": width,
            "height": height,
            "bytes": out_path.stat().st_size,
        }
    except Exception as exc:
        return {"ok": False, "id": action_id, "error": str(exc)}


def _extract_hold(action: dict, out_path: Path) -> bool:
    sheet = Image.open(action["sheet"]).convert("RGBA")
    fw, fh, cols, count = (action["frameWidth"], action["frameHeight"],
                           action["columns"], action["count"])
    if count <= 0 or cols <= 0 or fw <= 0 or fh <= 0:
        return False
    # The hold pose is the first frame on its own.  Cropping it to the union
    # bounds of the whole clip leaves transparent margins when the animated
    # expression stretches wider/taller than frame 0.  The WebView and native
    # overlay normalize a drawable by its intrinsic height to the same 203px
    # visible height, so those margins would make the idle pause visibly
    # smaller (and shift its top) compared with the animation/PC hold.
    first = sheet.crop((0, 0, fw, fh))
    alpha = first.getchannel("A").point(lambda value: 255 if value > 8 else 0)
    bbox = alpha.getbbox()
    if not bbox or bbox[0] >= bbox[2] or bbox[1] >= bbox[3]:
        return False
    hold = first.crop(bbox)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    hold.save(out_path, "WEBP", quality=90, method=4)
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", default=str(DEFAULT_SOURCE), help="PC BigFatFish_v2.0 directory")
    parser.add_argument("--assets-dir", default=str(DEFAULT_ASSETS), help="Android pet_actions assets directory")
    parser.add_argument("--web-js", default=str(DEFAULT_WEB_JS), help="generated WebView JS wrapper")
    parser.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 4))
    parser.add_argument("--quality", type=int, default=40)
    parser.add_argument("--alpha-quality", type=int, default=60)
    parser.add_argument("--only", default="", help="comma-separated action ids (debugging)")
    parser.add_argument("--stats-only", action="store_true")
    args = parser.parse_args(argv)

    source = Path(args.source).resolve()
    assets_dir = Path(args.assets_dir).resolve()
    web_js = Path(args.web_js).resolve()
    if not source.is_dir():
        print("PC source directory not found: %s" % source, file=sys.stderr)
        return 1

    actions, ranges = _collect(source)
    only = [part.strip() for part in args.only.split(",") if part.strip()]
    selected = {k: v for k, v in actions.items() if not only or k in only}
    print("discovered actions=%d ranges=%d selected=%d" % (len(actions), len(ranges), len(selected)))
    for category, ids in ranges.items():
        print("  range %s: %d actions" % (category, len(ids)))
    if not selected:
        print("no actions selected", file=sys.stderr)
        return 1
    if args.stats_only:
        total = sum(Path(a["sheet"]).stat().st_size for a in selected.values())
        print("source sheet bytes=%.1f MB" % (total / 1e6))
        return 0

    # Deterministic ASCII output names; the manifest carries the Chinese ids.
    ordered_ids = sorted(selected)
    if assets_dir.exists():
        for old in assets_dir.glob("*.webp"):
            old.unlink()
    assets_dir.mkdir(parents=True, exist_ok=True)
    jobs = []
    file_for_id = {}
    for index, action_id in enumerate(ordered_ids):
        info = selected[action_id]
        name = "a%03d.webp" % index
        file_for_id[action_id] = name
        jobs.append({
            "id": action_id,
            "sheet": info["sheet"],
            "out": str(assets_dir / name),
            "frameWidth": info["frameWidth"],
            "frameHeight": info["frameHeight"],
            "columns": info["columns"],
            "count": info["count"],
            "fps": info["fps"],
            "quality": args.quality,
            "alphaQuality": args.alpha_quality,
        })

    results = {}
    started = time.time()
    with ProcessPoolExecutor(max_workers=max(1, min(args.workers, len(jobs)))) as pool:
        futures = {pool.submit(_convert_action, job): job["id"] for job in jobs}
        done = 0
        for future in as_completed(futures):
            result = future.result()
            done += 1
            if result.get("ok"):
                results[result["id"]] = result
            else:
                print("FAILED %s: %s" % (result.get("id"), result.get("error")), file=sys.stderr)
            if done % 10 == 0 or done == len(jobs):
                print("converted %d/%d in %.1fs" % (done, len(jobs), time.time() - started), flush=True)
    if not results:
        print("no actions converted", file=sys.stderr)
        return 1

    hold_path = assets_dir / "hold.webp"
    hold_ok = False
    if BLINK_ACTION in actions:
        try:
            hold_ok = _extract_hold(actions[BLINK_ACTION], hold_path)
        except Exception as exc:
            print("WARN hold frame failed: %s" % exc, file=sys.stderr)

    manifest_actions = {}
    for action_id in ordered_ids:
        info = actions[action_id]
        result = results.get(action_id)
        if not result:
            continue
        manifest_actions[action_id] = {
            "file": result["file"],
            "durationMs": info["durationMs"],
            "fps": info["fps"],
            "frames": info["count"],
            "category": info["category"],
            "role": info["role"],
            "loop": info["loop"],
            "width": result["width"],
            "height": result["height"],
        }
    manifest = {
        "version": 1,
        "source": "PC SysAtlas/默认动作 + action",
        "fps": 12,
        "blinkIntervalMs": 7000,
        "idle": [action_id for action_id in IDLE_ACTIONS if action_id in manifest_actions],
        "blink": BLINK_ACTION if BLINK_ACTION in manifest_actions else "",
        "hold": "hold.webp" if hold_ok else "",
        "states": {key: value for key, value in DEFAULT_STATE_ACTIONS.items()
                   if value in manifest_actions},
        "ranges": {category: [action_id for action_id in ids if action_id in manifest_actions]
                   for category, ids in ranges.items()},
        "actions": manifest_actions,
    }
    manifest_path = assets_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    web_js.parent.mkdir(parents=True, exist_ok=True)
    web_js.write_text(
        "/* Generated by tools/build_pet_actions.py. Do not edit by hand. */\n"
        "window.BF_PET_ACTIONS = " + json.dumps(manifest, ensure_ascii=False, separators=(",", ":")) + ";\n",
        encoding="utf-8",
    )

    # Bubble positioning uses the current frame's opaque top, like the PC
    # renderer; record those per-frame insets next to the manifest.
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from add_pet_action_tops import update as update_action_tops
        update_action_tops(assets_dir, web_js)
    except Exception as exc:
        print("WARN could not record per-frame top insets: %s" % exc, file=sys.stderr)

    total_bytes = sum(p.stat().st_size for p in assets_dir.glob("*.webp"))
    print("done: actions=%d hold=%s output=%.1f MB" %
          (len(manifest_actions), hold_ok, total_bytes / 1e6))
    print("manifest: %s" % manifest_path)
    print("web js: %s" % web_js)
    if len(results) != len(jobs):
        print("WARN: %d actions failed to convert" % (len(jobs) - len(results)), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
