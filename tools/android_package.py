#!/usr/bin/env python3
"""Append dex files and native libraries to an aapt2-linked APK."""
from __future__ import annotations

import argparse
import os
import zipfile
from pathlib import Path


def recompress_stored_onnx(apk: Path) -> None:
    """Deflate bundled ONNX models that aapt2 stored uncompressed.

    aapt2's automatic heuristic leaves some ONNX models stored. Both Piper and
    the int8 MeloTTS English model benefit from deflate; the latter shrinks
    from about 53.5 MB to about 33.8 MB. The native readers use
    AssetManager.open() streams, so compressed entries are supported.
    Rewriting happens before zipalign/signing, so alignment and the signature
    remain valid.
    """
    targets = {
        "assets/tts/piper/zh_CN-huayan-medium.onnx",
        "assets/tts/melo_en/model.onnx",
    }
    tmp = apk.with_name(apk.name + ".compact.tmp")
    changed = 0
    try:
        with zipfile.ZipFile(apk, "r") as zin, zipfile.ZipFile(tmp, "w") as zout:
            for info in zin.infolist():
                data = zin.read(info.filename)
                compress_type = info.compress_type
                level = 9 if compress_type == zipfile.ZIP_DEFLATED else None
                if info.filename in targets and info.compress_type == zipfile.ZIP_STORED:
                    info.compress_type = zipfile.ZIP_DEFLATED
                    compress_type = zipfile.ZIP_DEFLATED
                    level = 9
                    changed += 1
                zout.writestr(info, data, compress_type=compress_type, compresslevel=level)
        if changed:
            with zipfile.ZipFile(tmp, "r") as check:
                bad = check.testzip()
                if bad is not None:
                    raise SystemExit(f"recompressed zip is corrupt: {bad}")
                with zipfile.ZipFile(apk, "r") as original:
                    before = sum(original.getinfo(n).compress_size for n in targets if n in original.namelist())
                after = sum(check.getinfo(n).compress_size for n in targets if n in check.namelist())
                saved = max(0, before - after)
            os.replace(tmp, apk)
            print(f"recompressed stored ONNX assets: {changed}, saved {saved} bytes")
    finally:
        if tmp.exists():
            tmp.unlink()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apk", required=True)
    parser.add_argument("--dex-dir")
    parser.add_argument("--libs-dir")
    parser.add_argument("--abis", default="arm64-v8a")
    parser.add_argument("--recompress-only", action="store_true")
    args = parser.parse_args()
    apk = Path(args.apk)
    if args.recompress_only:
        recompress_stored_onnx(apk)
        return 0
    if not args.dex_dir or not args.libs_dir:
        parser.error("--dex-dir and --libs-dir are required unless --recompress-only is used")
    dex_dir = Path(args.dex_dir)
    libs_dir = Path(args.libs_dir)
    abis = [x.strip() for x in args.abis.split(",") if x.strip()]

    dex_files = sorted(dex_dir.glob("classes*.dex"))
    if not dex_files:
        raise SystemExit(f"no classes*.dex in {dex_dir}")
    entries: list[tuple[Path, str]] = [(p, p.name) for p in dex_files]
    for abi in abis:
        jar_dir = libs_dir / "jni" / abi
        if not jar_dir.is_dir():
            raise SystemExit(f"missing ABI directory {jar_dir}")
        for so in sorted(jar_dir.glob("*.so")):
            entries.append((so, f"lib/{abi}/{so.name}"))

    with zipfile.ZipFile(apk, "a", compression=zipfile.ZIP_DEFLATED,
                         allowZip64=True) as archive:
        existing = set(archive.namelist())
        for source, name in entries:
            if name in existing:
                raise SystemExit(f"duplicate zip entry {name}")
            archive.write(source, name)
            print(f"add {name} ({source.stat().st_size})")
    print(f"packed {len(entries)} entries into {apk}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
