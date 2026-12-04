"""Download the latest llama.cpp Windows CPU runtime into runtime/llama-cpp/."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEST_ROOT = ROOT / "runtime" / "llama-cpp"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) BlueFishPet/1.0"}


def api(url: str):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=45) as r:
        return json.load(r)


def pick_asset() -> tuple[str, str, int]:
    releases = api("https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=15")
    for rel in releases:
        for a in rel.get("assets", []):
            name = a["name"]
            if re.search(r"bin-win-cpu-x64\.zip$", name):
                return rel["tag_name"], a["browser_download_url"], a["size"]
    raise SystemExit("no win-cpu-x64 asset found")


def download(url: str, dest: Path, total: int) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".part")
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as f:
        got = 0
        last = 0.0
        while True:
            chunk = r.read(1024 * 512)
            if not chunk:
                break
            f.write(chunk)
            got += len(chunk)
            now = time.time()
            if now - last > 2:
                last = now
                pct = got * 100 / total if total else 0
                print(f"  {got/1048576:6.1f} / {total/1048576:6.1f} MB  {pct:5.1f}%", flush=True)
    tmp.replace(dest)
    print(f"downloaded -> {dest} ({dest.stat().st_size/1048576:.1f} MB)", flush=True)


def main() -> int:
    tag, url, size = pick_asset()
    print(f"asset: {tag} {url} {size/1048576:.1f} MB", flush=True)
    out_dir = DEST_ROOT / tag
    zip_path = out_dir / "llama.zip"
    if not (out_dir / "llama-server.exe").exists():
        download(url, zip_path, size)
        print("extracting...", flush=True)
        with zipfile.ZipFile(zip_path) as z:
            z.extractall(out_dir)
        zip_path.unlink(missing_ok=True)
    server = out_dir / "llama-server.exe"
    if not server.exists():
        found = list(out_dir.rglob("llama-server.exe"))
        if not found:
            raise SystemExit("llama-server.exe not found after extract")
        server = found[0]
    print(f"llama-server: {server}", flush=True)
    try:
        r = subprocess.run([str(server), "--version"], capture_output=True, text=True, timeout=60)
        print((r.stdout or r.stderr).strip()[:800], flush=True)
    except Exception as e:  # noqa: BLE001
        print("version check failed:", e, flush=True)
    (DEST_ROOT / "current.txt").write_text(tag, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
