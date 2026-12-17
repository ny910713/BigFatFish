"""Targeted media transport and per-application volume for whitelisted programs."""
from __future__ import annotations

import ctypes
import ctypes.wintypes as w
import json
import os
import subprocess
import sys
from pathlib import Path

# The source checkout keeps pycaw/comtypes in vendor/pylibs.  A PyInstaller
# build bundles them into _internal and does not need this path.
_VENDOR = Path(__file__).resolve().parents[1] / "vendor" / "pylibs"
if _VENDOR.is_dir() and str(_VENDOR) not in sys.path:
    sys.path.insert(0, str(_VENDOR))

user32 = ctypes.WinDLL("user32", use_last_error=True)
WM_APPCOMMAND = 0x0319


def _entry_windows(entry):
    from . import computer_control
    found = computer_control._find_window_for_entry(entry)
    return [found] if found else []


def _appcommand(entry, action: str) -> tuple[bool, str]:
    codes = {"play_pause": 14, "play": 46, "pause": 47, "next": 11, "prev": 12}
    code = codes.get(action, 14)
    found = _entry_windows(entry)
    if not found:
        return False, f"{entry.name} 当前没有打开的窗口。"
    hwnd, _title = found[0]
    user32.PostMessageW(hwnd, WM_APPCOMMAND, 0, (0 << 16) | code)
    return True, f"已向 {entry.name} 窗口发送媒体指令。"


def _smtc(entry, action: str) -> tuple[bool, str]:
    root = (Path(sys.executable).resolve().parent if getattr(sys, "frozen", False)
            else Path(__file__).resolve().parents[1])
    script = root / "tools" / "smtc_control.ps1"
    if not script.is_file():
        return False, "SMTC helper missing"
    exe = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if not exe.is_file():
        return False, "PowerShell missing"
    try:
        proc = subprocess.run(
            [str(exe), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
             "-Action", action, "-Aliases", ",".join(entry.aliases)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=20, creationflags=0x08000000,
        )
    except Exception as exc:
        return False, f"SMTC 调用失败：{exc}"
    data = None
    for line in (proc.stdout or "").splitlines()[::-1]:
        line = line.strip()
        if line.startswith("{"):
            try:
                data = json.loads(line)
                break
            except Exception:
                continue
    if data and data.get("ok"):
        return True, f"已通过系统媒体会话控制 {entry.name}。"
    detail = str(data.get("error", "") or "") if data else ""
    if data and data.get("sessions"):
        detail += " 当前媒体会话：" + "、".join(data["sessions"])
    return False, detail or "没有可用的系统媒体会话。"


def media_command(entry, action: str) -> tuple[bool, str]:
    ok, message = _smtc(entry, action)
    if ok:
        return True, message
    fallback_ok, fallback = _appcommand(entry, action)
    if fallback_ok:
        return True, fallback
    return False, message or fallback


def _audio_sessions():
    try:
        from pycaw.pycaw import AudioUtilities
    except Exception as exc:
        raise RuntimeError(f"缺少 pycaw 音频组件：{exc}") from exc
    return AudioUtilities.GetAllSessions()


def set_app_volume(entry, percent: int | None = None, mute: bool | None = None,
                   mute_toggle: bool = False,
                   delta: int | None = None) -> tuple[bool, str]:
    """只调这个程序自己的音频会话音量，不影响系统总音量。"""
    try:
        sessions = _audio_sessions()
    except Exception as exc:
        return False, str(exc)

    matched = []
    for session in sessions:
        process = getattr(session, "Process", None)
        volume = getattr(session, "SimpleAudioVolume", None)
        if process is None or volume is None:
            continue
        try:
            path = process.exe() or ""
        except Exception:
            path = ""
        hit = bool(path) and entry.matches_path(path)
        if not hit and not path:
            # 进程 exe 读不到（权限不足）时退回按进程名比较
            try:
                hit = (process.name() or "").lower() == Path(entry.exe).name.lower()
            except Exception:
                hit = False
        if not hit:
            continue
        # 同一进程可能同时挂多个音频会话，全部都要调，否则正在放声音的那个会漏掉
        matched.append(volume)

    if not matched:
        return False, (f"没有找到 {entry.name} 的音频会话。"
                       f"它正在播放声音时才能单独调音量。")

    applied = []
    for volume in matched:
        target = percent
        if delta is not None:
            try:
                current = int(round(float(volume.GetMasterVolume()) * 100))
            except Exception:
                current = 50
            target = max(0, min(100, current + int(delta)))
        if target is not None:
            volume.SetMasterVolume(max(0, min(100, int(target))) / 100.0, None)
            applied.append(int(target))
        if mute_toggle:
            current = 0
            try:
                current = int(volume.GetMute())
            except Exception:
                pass
            volume.SetMute(0 if current else 1, None)
        if mute is not None:
            volume.SetMute(1 if mute else 0, None)

    if mute_toggle:
        return True, f"已切换 {entry.name} 的静音状态。"
    if delta is not None:
        return True, f"已{'调大' if delta > 0 else '调小'} {entry.name} 的音量。"
    if mute is not None:
        return True, f"已{'静音' if mute else '取消静音'} {entry.name}。"
    value = applied[-1] if applied else int(percent or 0)
    return True, f"已把 {entry.name} 的音量调到 {value}%。"
