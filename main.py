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
            "BLUEFISH_CACHE_DIR", r"E:\Program\DSH\Cache"))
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


def _ensure_admin() -> bool:
    """Relaunch elevated once; returns False when this process should exit."""
    if os.environ.get("BLUEFISH_NO_ELEVATE") == "1":
        # Used by the portable smoke test so it can verify startup without an
        # interactive UAC prompt.
        return True
    try:
        if ctypes.windll.shell32.IsUserAnAdmin():
            return True
    except Exception:
        # Non-Windows or restricted shell: leave normal startup untouched.
        return True
    try:
        if getattr(sys, "frozen", False):
            executable = sys.executable
            params = subprocess.list2cmdline(sys.argv[1:])
        else:
            executable = sys.executable
            params = subprocess.list2cmdline([str(Path(__file__).resolve())] + sys.argv[1:])
        result = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", executable, params, str(BASE), 1)
        if result <= 32:
            raise OSError(f"ShellExecuteW returned {result}")
    except Exception:
        try:
            ctypes.windll.user32.MessageBoxW(
                None,
                "大肥鱼需要以管理员身份运行，但提权启动失败。\n"
                "请右键程序，选择“以管理员身份运行”。",
                "大肥鱼 · 启动失败",
                0x10)
        except Exception:
            pass
    return False


def main() -> int:
    if not _ensure_admin():
        return 0
    parser = argparse.ArgumentParser(description="大肥鱼 · 蓝发鱼娘桌宠")
    parser.add_argument("--autostart", action="store_true", help="由开机自启启动")
    parser.add_argument("--chat", action="store_true", help="启动后直接打开聊天窗口")
    parser.add_argument("--settings", action="store_true", help="启动后直接打开设置窗口")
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
                "BigFatFish.exe 后再启动。",
                "大肥鱼",
                0x00000040,
            )
        except Exception:
            pass
        return 0
    _install_logging()

    import tkinter as tk
    from app.app import PetApp

    root = tk.Tk()
    root.withdraw()
    root.report_callback_exception = lambda exc, val, tb: sys.excepthook(exc, val, tb)
    app = PetApp(root, autostart=args.autostart, open_chat=args.chat,
                 preload_model=args.load_model, open_settings=args.settings)
    root.mainloop()
    try:
        root.destroy()
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
