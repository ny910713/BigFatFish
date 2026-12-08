"""Show the layered pet window for 8 seconds (development smoke test)."""
from __future__ import annotations

import sys
import time
import tkinter as tk
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.paths import icon_path  # noqa: E402
from app.renderer import Renderer  # noqa: E402
from app.win32_api import LayeredWindow, pump_messages, set_dpi_awareness  # noqa: E402

set_dpi_awareness()
root = tk.Tk()
root.withdraw()
r = Renderer(1.0)
w, h = r.size
win = LayeredWindow(w, h, 260, 220, icon=icon_path(), tooltip="大肥鱼测试")
bmp = r.compose("idle", 0.0, "你好呀，我是大肥鱼！")
win.on_hit = lambda x, y: bmp.hit(x, y)
win.present(bmp)
print("hwnd", win.hwnd, "size", w, h, flush=True)
start = time.time()
while time.time() - start < 8:
    bmp = r.compose("idle", time.time() - start, "你好呀，我是大肥鱼！")
    win.present(bmp)
    pump_messages(win.hwnd)
    root.update()
    time.sleep(0.033)
win.close()
root.destroy()
print("done", flush=True)
