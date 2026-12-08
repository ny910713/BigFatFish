"""Download the recommended small GGUF model from hf-mirror."""
from __future__ import annotations

import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "models" / "qwen2.5-0.5b-instruct-q4_k_m.gguf"
URL = ("https://hf-mirror.com/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/"
       "qwen2.5-0.5b-instruct-q4_k_m.gguf")


def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    if OUT.exists() and OUT.stat().st_size > 100 * 1024 * 1024:
        print("already downloaded", OUT.stat().st_size, flush=True)
        return 0
    tmp = OUT.with_suffix(".part")
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0 BlueFishPet"})
    with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        last = 0.0
        while True:
            chunk = r.read(1024 * 1024)
            if not chunk:
                break
            f.write(chunk)
            got += len(chunk)
            now = time.time()
            if now - last > 4:
                last = now
                pct = got * 100 / total if total else 0
                print(f"{got/1048576:7.1f} / {total/1048576:7.1f} MB {pct:5.1f}%", flush=True)
    tmp.replace(OUT)
    print("done", OUT, OUT.stat().st_size, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
