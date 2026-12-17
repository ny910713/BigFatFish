"""Entry point for 大肥鱼 · 蓝发鱼娘."""
from __future__ import annotations

import argparse
import ctypes
import os
import subprocess
import sys
import traceback
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

if not getattr(sys, "frozen", False):
    # Development runs must not leave __pycache__ inside the project tree.
    try:
        cache_root = Path(os.environ.get(
            "BLUEFISH_CACHE_DIR", str(BASE / ".cache")))
        (cache_root / "pycache").mkdir(parents=True, exist_ok=True)
        sys.pycache_prefix = str(cache_root / "pycache")
    except Exception:
        pass

from app.paths import log_dir  # noqa: E402
from app.win32_api import set_dpi_awareness, single_instance  # noqa: E402


def _install_logging() -> None:
    logs = log_dir()
    logs.mkdir(parents=True, exist_ok=True)
    path = logs / "app.log"
    try:
        stream = open(path, "a", encoding="utf-8", errors="replace", buffering=1)
    except OSError:
        stream = None
    if stream is not None:
        sys.stdout = stream
        sys.stderr = stream
        try:
            import faulthandler
            faulthandler.enable(stream)
        except Exception:
            pass
        stream.write(f"\n===== start {sys.argv} =====\n")
        stream.flush()

    def hook(exc_type, exc_value, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            return
        text = "".join(traceback.format_exception(exc_type, exc_value, tb))
        if stream is not None:
            try:
                stream.write(text + "\n")
                stream.flush()
            except Exception:
                pass
        try:
            sys.__stderr__.write(text)
        except Exception:
            pass

    sys.excepthook = hook


def main() -> int:
    # Run with normal user permissions; WeChat/QQ reject elevated clients.
    parser = argparse.ArgumentParser(description="大肥鱼 · 蓝发鱼娘桌宠")
    parser.add_argument("--autostart", action="store_true", help="由开机自启启动")
    parser.add_argument("--chat", action="store_true", help="启动后直接打开聊天窗口")
    parser.add_argument("--settings", action="store_true", help="启动后直接打开设置窗口")
    parser.add_argument("--webview2", action="store_true",
                        help="启动后直接打开 WebView2 设置窗口（兼容参数）")
    parser.add_argument("--load-model", default="", help="启动后在后台加载指定 GGUF 模型")
    args = parser.parse_args()

    set_dpi_awareness()
    if not single_instance():
        # Do not exit silently: a hidden/stuck previous instance is otherwise
        # indistinguishable from a launcher that does nothing.
        try:
            ctypes.windll.user32.MessageBoxW(
                None,
                "大肥鱼已经在运行。\n\n"
                "请查看桌面或任务栏通知区域；如果看不到它，请在任务管理器结束 "
                "BigFatFish.exe 和 BigFatFishWebHost.exe 后再启动。\n\n"
                "如果是刚更新过文件，请先确认旧版本已经完全退出，"
                "否则看到的仍可能是旧界面。",
                "大肥鱼",
                0x00000040,
            )
        except Exception:
            pass
        return 0
    _install_logging()
    try:
        from app.webview_host import cleanup_orphan_hosts
        removed = cleanup_orphan_hosts()
        if removed:
            print(f"[startup] closed {removed} orphan WebView2 host process(es)", flush=True)
    except Exception:
        pass

    import tkinter as tk
    from app.app import PetApp

    root = tk.Tk()
    root.withdraw()
    root.report_callback_exception = lambda exc, val, tb: sys.excepthook(exc, val, tb)
    app = PetApp(root, autostart=args.autostart, open_chat=args.chat,
                 preload_model=args.load_model, open_settings=args.settings)
    if args.webview2:
        root.after(1400, lambda: app.open_webview2_preview("settings"))
    root.mainloop()
    try:
        root.destroy()
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
