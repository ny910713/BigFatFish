from __future__ import annotations

"""Repair alpha holes created by the old global colour-key matte.

The old converter made every pixel near the background colour transparent,
including pixels inside the character, clothes or props.  This script finds
transparent regions that are fully enclosed by opaque content and restores
them using a temporal median from other frames plus a nearest-neighbour
colour fill for pixels that are never visible.

Only fully enclosed transparent regions are touched; the outer transparent
background stays transparent.
"""

import argparse
import json
import os
import stat
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Iterable

import numpy as np
from PIL import Image, ImageDraw


def hole_mask(alpha: np.ndarray) -> np.ndarray:
    """True only for transparent pixels not connected to a border."""
    mask = Image.fromarray(np.where(alpha <= 8, 0, 255).astype(np.uint8), "L").copy()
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
    return np.array(mask) == 0


def channel_shift(values: np.ndarray, dy: int, dx: int) -> np.ndarray:
    out = np.zeros_like(values)
    h, w = values.shape[:2]
    ys = slice(max(0, dy), min(h, h + dy))
    xs = slice(max(0, dx), min(w, w + dx))
    yd = slice(max(0, -dy), min(h, h - dy))
    xd = slice(max(0, -dx), min(w, w - dx))
    out[yd, xd] = values[ys, xs]
    return out


def spatial_fill(colors: np.ndarray, known: np.ndarray, missing: np.ndarray) -> np.ndarray:
    """Fill missing colours from known neighbours, outward-in, vectorised."""
    colors = colors.copy()
    known = known.copy()
    missing = missing.copy()
    offsets = ((-1, 0), (1, 0), (0, -1), (0, 1),
               (-1, -1), (-1, 1), (1, -1), (1, 1))
    for _ in range(512):
        if not missing.any():
            break
        total = np.zeros_like(colors, dtype=np.float32)
        count = np.zeros(missing.shape, dtype=np.float32)
        for dy, dx in offsets:
            n_known = channel_shift(known, dy, dx)
            n_colors = channel_shift(colors, dy, dx)
            hit = missing & n_known
            total[hit] += n_colors[hit]
            count[hit] += 1.0
        fill = missing & (count > 0)
        if not fill.any():
            break
        colors[fill] = total[fill] / count[fill, None]
        known |= fill
        missing &= ~fill
    return np.clip(colors, 0, 255).astype(np.uint8)


def repair_clip(folder: Path, dry_run: bool = False) -> tuple[str, int, int]:
    files = sorted(folder.glob("*.png"))
    if not files:
        return str(folder), 0, 0
    rgbs: list[np.ndarray] = []
    alphas: list[np.ndarray] = []
    holes: list[np.ndarray] = []
    sizes: set[tuple[int, int]] = set()
    for path in files:
        with Image.open(path) as source:
            arr = np.array(source.convert("RGBA"))
        sizes.add((arr.shape[1], arr.shape[0]))
        rgbs.append(arr[:, :, :3].astype(np.float32))
        alphas.append(arr[:, :, 3])
        holes.append(hole_mask(arr[:, :, 3]))
    if len(sizes) != 1:
        return str(folder), 0, -1
    total_holes = int(sum(int(h.sum()) for h in holes))
    if total_holes == 0:
        return str(folder), 0, 0
    if dry_run:
        return str(folder), total_holes, 1

    valid = np.stack([a > 8 for a in alphas], axis=0)
    sample_count = min(len(files), 64)
    sample_idx = np.linspace(0, len(files) - 1, sample_count).round().astype(int)
    sampled_rgb = np.stack([rgbs[i] for i in sample_idx], axis=0)
    sampled_valid = valid[sample_idx]
    with np.errstate(invalid="ignore"):
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            temporal = np.nanmedian(
                np.where(sampled_valid[:, :, :, None], sampled_rgb, np.nan), axis=0
            ).astype(np.float32)
    temporal_known = np.isfinite(temporal[:, :, 0])

    changed = 0
    for idx, path in enumerate(files):
        hole = holes[idx]
        if not hole.any():
            continue
        colors = rgbs[idx].copy()
        known = alphas[idx] > 8
        use_temporal = hole & temporal_known
        colors[use_temporal] = temporal[use_temporal]
        known |= use_temporal
        missing = hole & ~known
        if missing.any():
            colors = spatial_fill(colors, known, missing)
        alpha = alphas[idx].copy()
        alpha[hole] = 255
        result = Image.fromarray(
            np.dstack([np.clip(colors, 0, 255).astype(np.uint8), alpha]).astype(np.uint8),
            "RGBA",
        )
        try:
            os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        except OSError:
            pass
        result.save(path, "PNG", compress_level=1)
        changed += 1
    meta_path = folder / "action.json"
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8-sig"))
            meta["alpha_repair"] = "temporal-spatial-hole-fill"
            os.chmod(meta_path, stat.S_IWRITE | stat.S_IREAD)
            meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2),
                                 encoding="utf-8")
        except Exception:
            pass
    return str(folder), total_holes, changed


def collect_folders(roots: Iterable[Path]) -> list[Path]:
    folders = set()
    for root in roots:
        for png in root.rglob("*.png"):
            if "WebMToPNG" in png.parts:
                continue
            folders.add(png.parent)
    return sorted(folders)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", action="append", default=[])
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    project = Path(__file__).resolve().parents[1]
    roots = [Path(p) for p in args.root] or [
        project / "action",
        project / "SysAtlas" / "默认动作",
    ]
    folders = collect_folders(roots)
    print(f"folders={len(folders)} workers={args.workers}", flush=True)
    results = []
    if args.workers <= 1:
        for folder in folders:
            results.append(repair_clip(folder, args.dry_run))
            print(results[-1], flush=True)
    else:
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            futures = {pool.submit(repair_clip, folder, args.dry_run): folder
                       for folder in folders}
            for fut in as_completed(futures):
                try:
                    result = fut.result()
                except Exception as exc:  # noqa: BLE001
                    result = (str(futures[fut]), 0, -2)
                    print("FAIL", result[0], exc, flush=True)
                results.append(result)
                print(result, flush=True)
    repaired = [r for r in results if r[2] not in (0, -1, -2)]
    print(f"done: clips={len(results)} repaired={len(repaired)} "
          f"holes={sum(r[1] for r in repaired)}", flush=True)
    report = project / "_alpha_repair_report.txt"
    report.write_text("\n".join(str(r) for r in sorted(results)), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
