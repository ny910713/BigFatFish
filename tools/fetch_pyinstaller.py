"""Install PyInstaller into ./vendor without pip (pip temp writes are blocked).

Downloads universal/win_amd64 wheels straight from PyPI and unzips them.
"""
from __future__ import annotations

import json
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor"
UA = {"User-Agent": "Mozilla/5.0 BlueFishPet-build"}

WANTED = ["pyinstaller", "altgraph", "packaging", "pyinstaller-hooks-contrib"]


def pypi_json(name: str) -> dict:
    req = urllib.request.Request(f"https://pypi.org/pypi/{name}/json", headers=UA)
    with urllib.request.urlopen(req, timeout=45) as r:
        return json.load(r)


def pick_wheel(name: str) -> tuple[str, str]:
    data = pypi_json(name)
    version = data["info"]["version"]
    files = data["releases"][version]
    for f in files:
        fn = f["filename"]
        if not fn.endswith(".whl"):
            continue
        if "win_amd64" in fn or "py3-none-any" in fn or "py2.py3-none-any" in fn:
            return fn, f["url"]
    raise SystemExit(f"no usable wheel for {name} {version}")


def main() -> int:
    VENDOR.mkdir(parents=True, exist_ok=True)
    for name in WANTED:
        fn, url = pick_wheel(name)
        dest = VENDOR / fn
        if not dest.exists():
            print("download", fn, flush=True)
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as f:
                while True:
                    chunk = r.read(1024 * 256)
                    if not chunk:
                        break
                    f.write(chunk)
        print("extract", fn, flush=True)
        with zipfile.ZipFile(dest) as z:
            for member in z.namelist():
                if ".data/purelib/" in member or ".data/platlib/" in member:
                    target = member.split(".data/", 1)[1].split("/", 1)[1]
                elif ".data/" in member:
                    continue
                else:
                    target = member
                if not target or target.endswith("/"):
                    continue
                out = VENDOR / target
                out.parent.mkdir(parents=True, exist_ok=True)
                with z.open(member) as src, open(out, "wb") as dst:
                    dst.write(src.read())
        dest.unlink()  # keep only unpacked package data
    print("vendor ready:", VENDOR)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
