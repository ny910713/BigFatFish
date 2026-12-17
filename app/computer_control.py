"""在聊天里通过明确的自然语言指令控制本机电脑。

安全约束：
- 不执行任意 shell 命令；
- 只支持打开网址/文件/文件夹、切换/关闭窗口、音量与媒体键；
- 每次执行前都由 UI 线程弹窗确认；
- 关闭窗口不会关闭大肥鱼自身。
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as w
import json
import os
import re
import subprocess
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from .paths import json_dir

user32 = ctypes.WinDLL("user32", use_last_error=True)
ole32 = ctypes.WinDLL("ole32", use_last_error=True)

WM_CLOSE = 0x0010
SW_RESTORE = 9
VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_PLAY_PAUSE = 0xB3
KEYEVENTF_KEYUP = 0x0002


@dataclass
class Command:
    kind: str
    label: str
    target: str = ""
    value: int | str | None = None


@dataclass
class ProgramEntry:
    name: str
    aliases: list[str]
    exe: str
    install_dir: str
    actions: set[str]
    window_titles: list[str]

    @property
    def available(self) -> bool:
        return Path(self.exe).is_file()

    def matches_path(self, path: str) -> bool:
        try:
            target = Path(path).resolve(strict=False)
            exe = Path(self.exe).resolve(strict=False)
            if target == exe:
                return True
            if self.install_dir:
                root = Path(self.install_dir).resolve(strict=False)
                try:
                    target.relative_to(root)
                    return True
                except ValueError:
                    return False
        except Exception:
            return False
        return False

    def allows(self, action: str) -> bool:
        return action in self.actions


def whitelist_path() -> Path:
    return json_dir() / "computer_whitelist.json"


def load_whitelist() -> list[ProgramEntry]:
    path = whitelist_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    entries: list[ProgramEntry] = []
    for item in (data.get("allow") or []):
        if not isinstance(item, dict):
            continue
        exe = str(item.get("exe", "") or "").strip()
        name = str(item.get("name", "") or Path(exe).stem).strip()
        if not exe or not name:
            continue
        aliases = [str(x).strip() for x in (item.get("aliases") or []) if str(x).strip()]
        if name not in aliases:
            aliases.insert(0, name)
        actions = {str(x).strip().lower() for x in (item.get("actions") or [])}
        titles = [str(x).strip() for x in (item.get("window_titles") or []) if str(x).strip()]
        entries.append(ProgramEntry(
            name=name, aliases=aliases, exe=exe,
            install_dir=str(item.get("install_dir", "") or ""),
            actions=actions or {"launch", "focus"},
            window_titles=titles,
        ))
    return entries


def save_whitelist(entries: list[ProgramEntry]) -> None:
    path = whitelist_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "allow": [
            {
                "name": entry.name,
                "aliases": entry.aliases,
                "exe": entry.exe,
                "install_dir": entry.install_dir,
                "actions": sorted(entry.actions),
                "window_titles": entry.window_titles,
            }
            for entry in entries
        ],
    }
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def find_entry(alias: str) -> ProgramEntry | None:
    target = (alias or "").strip().lower()
    if not target:
        return None
    entries = load_whitelist()
    for entry in entries:
        if any(target == a.lower() for a in entry.aliases):
            return entry
    for entry in entries:
        if any(target in a.lower() or a.lower() in target for a in entry.aliases):
            return entry
    return None


def _clean(text: str) -> str:
    return re.sub(r"[\s，。！？、,.!?]+$", "", (text or "").strip())


def _explicit(text: str) -> tuple[bool, str]:
    m = re.match(r"^\s*/(?:电脑|computer|pc)\s*[:：]?\s*", text, re.I)
    if m:
        return True, text[m.end():].strip()
    m = re.match(r"^\s*(?:电脑|computer)\s*[:：]\s*", text, re.I)
    if m:
        return True, text[m.end():].strip()
    return False, text.strip()


def _valid_url(value: str) -> bool:
    try:
        p = urlparse(value)
        return p.scheme in ("http", "https") and bool(p.netloc)
    except Exception:
        return False


def _path_from_text(text: str) -> str:
    quoted = re.search(r'[“"]([^”"]+)[”"]', text)
    candidates = [quoted.group(1)] if quoted else []
    candidates += re.findall(r"(?i)\b[A-Z]:\\[^\n\"“”]+", text)
    candidates += re.findall(r"(?i)(?:\.{1,2}[\\/]|\\\\)[^\s\"“”]+", text)
    for value in candidates:
        value = _clean(value)
        value = os.path.expandvars(os.path.expanduser(value))
        p = Path(value)
        if p.exists() or value.lower().endswith((".gguf", ".exe")):
            return str(p)
    return ""


def _target_after(text: str, verbs: list[str]) -> str:
    for verb in verbs:
        m = re.search(re.escape(verb) + r"\s*(.+)", text)
        if m:
            return _clean(m.group(1)).strip("：: ")
    return ""


def _targeted_media_command(body: str) -> Command | None:
    """句子里出现白名单程序的名称或别名，就针对它解析媒体与音量指令。

    名称前面有没有「调整 / 将 / 帮我」这类动词都不影响识别；别名（额外名称）
    与窗口标题同等对待。动作词在名称前后都能取到，因为按整句判断。
    """
    wants_volume = bool(re.search(r"音量|声音|静音|mute", body, re.I))
    action = ""
    if re.search(r"上一首|前一首", body):
        action = "prev"
    elif re.search(r"下一首|后一首|切歌", body):
        action = "next"
    elif re.search(r"继续播放|播放", body):
        action = "play"
    elif re.search(r"暂停", body):
        action = "pause"
    if not wants_volume and not action:
        return None

    for entry in load_whitelist():
        # 窗口标题也当作别名，但过长的标题（比如播放器显示完整歌名）不参与匹配
        names = set(entry.aliases) | {t for t in entry.window_titles if 0 < len(t) <= 24}
        names = sorted(names, key=len, reverse=True)
        for name in names:
            if not name:
                continue
            pattern = re.escape(name)
            if name.isascii():
                # 英文名称要求词边界，避免 "pot" 命中 "spotify"
                pattern = r"(?<![0-9A-Za-z])" + pattern + r"(?![0-9A-Za-z])"
            if not re.search(pattern, body, re.I):
                continue
            if not wants_volume:
                label = {"prev": "上一首", "next": "下一首", "play": "播放",
                         "pause": "暂停"}[action]
                return Command("app_media", f"{entry.name} {label}",
                               entry.name, value=action)
            pct = (re.search(r"(\d{1,3})\s*%", body)
                   or re.search(r"(?:调到|设为|设置为|调成|改成|到|成)\s*(\d{1,3})", body)
                   or re.search(r"音量\D{0,4}(\d{1,3})", body))
            if pct:
                value = max(0, min(100, int(pct.group(1))))
                return Command("app_volume", f"把 {entry.name} 的音量调到 {value}%",
                               entry.name, value=value)
            if re.search(r"静音|mute", body, re.I):
                return Command("app_volume", f"切换 {entry.name} 的静音",
                               entry.name, value=-1)
            if re.search(r"调大|大一点|大点|增大|提高|高一点|加音量|放大|响一点", body):
                return Command("app_volume", f"调大 {entry.name} 的音量",
                               entry.name, value="+10")
            if re.search(r"调小|小一点|小点|减小|降低|低一点|减音量|调低|关小|放小|小声", body):
                return Command("app_volume", f"调小 {entry.name} 的音量",
                               entry.name, value="-10")
            return Command("app_volume", f"调整 {entry.name} 的音量", entry.name)
    return None


def _program_action_command(body: str) -> Command | None:
    """Match a whitelisted program and an action in any word order.

    Media and volume are handled first because their action words (for
    example 下一首) should not be mistaken for opening or closing the app.
    """
    media = _targeted_media_command(body)
    if media is not None:
        return media

    for entry in load_whitelist():
        names = sorted(set(entry.aliases), key=len, reverse=True)
        found = False
        for name in names:
            if not name:
                continue
            pattern = re.escape(name)
            if name.isascii():
                pattern = r"(?<![0-9A-Za-z])" + pattern + r"(?![0-9A-Za-z])"
            if re.search(pattern, body, re.I):
                found = True
                break
        if not found:
            continue

        if re.search(r"关闭|关掉|退出|关一下|关掉一下|退一下", body):
            return Command("close_window", f"关闭窗口：{entry.name}", entry.name)
        if re.search(r"切换|切到|切回|激活|前台|拉到|放到", body):
            return Command("switch_window", f"切换到窗口：{entry.name}", entry.name)
        if re.search(r"打开|启动|运行|\bopen\b|\blaunch\b", body, re.I):
            return Command("open_program", f"打开程序：{entry.name}", entry.name)
    return None


def parse_command(text: str) -> Command | None:
    explicit, body = _explicit(text or "")
    if not body:
        return None

    # URL
    url = re.search(r"https?://[^\s，。！？、]+", body, re.I)
    if url and _valid_url(url.group(0)):
        return Command("open_url", f"打开网址\n{url.group(0)}", url.group(0))

    # Existing file/folder path, or explicit path-looking text.
    path = _path_from_text(body)
    if path:
        is_dir = Path(path).is_dir()
        return Command("open_path", f"打开{'文件夹' if is_dir else '文件'}\n{path}", path)

    # Whitelisted program + action words in any order.
    program_action = _program_action_command(body)
    if program_action is not None:
        return program_action

    # Whitelisted program by name / alias
    if re.search(r"打开|启动|运行|open\s|launch", body, re.I):
        target = _target_after(body, ["打开", "启动", "运行", "open", "launch"])
        target = re.sub(r"(?:应用|程序|窗口)$", "", target).strip()
        entry = find_entry(target)
        if entry and entry.available:
            return Command("open_program", f"打开程序：{entry.name}", entry.name)
        if explicit and target:
            return Command("open_program", f"打开程序：{target}", target)

    # Per-program media / volume, e.g. "PotPlayer 下一首".
    targeted = _targeted_media_command(body)
    if targeted is not None:
        return targeted

    # Volume
    if "静音" in body or re.search(r"\bmute\b", body, re.I):
        return Command("mute", "切换系统静音")
    if "音量" in body or "声音" in body:
        pct = re.search(r"(\d{1,3})\s*%", body)
        if not pct:
            pct = re.search(r"(?:调到|设为|设置为|到)\s*(\d{1,3})", body)
        if pct:
            value = max(0, min(100, int(pct.group(1))))
            return Command("volume_set", f"把系统音量调到 {value}%", value=value)
        if re.search(r"调大|大一点|大点|增大|提高|高一点|加音量", body):
            return Command("volume_up", "调大系统音量")
        if re.search(r"调小|小一点|小点|减小|降低|低一点|减音量", body):
            return Command("volume_down", "调小系统音量")

    # Media
    if re.search(r"上一首|前一首|切到上一首", body):
        return Command("media_prev", "切换到上一首")
    if re.search(r"下一首|后一首|切歌|切到下一首", body):
        return Command("media_next", "切换到下一首")
    if re.search(r"暂停|继续播放|播放音乐|播放歌曲|播放视频|\bplay\b|\bpause\b", body, re.I):
        if explicit or re.search(r"音乐|歌曲|视频|播放|暂停|继续", body):
            return Command("media_play_pause", "播放 / 暂停媒体")

    # Switch window
    if re.search(r"切换|切到|切回|调到|激活|拉到前台|放到前台", body):
        m = re.search(r"把\s*(?:我的)?(.+?)\s*(?:切换|切到|切回|拉到|放到)", body)
        target = _clean(m.group(1)) if m else _target_after(
            body, ["切换到", "切换至", "切回", "切到", "激活", "调到"])
        target = re.sub(r"^(?:我的|我)", "", target)
        target = re.sub(r"(?:窗口|程序)$", "", target).strip()
        if target and target not in ("前台", "最前面"):
            return Command("switch_window", f"切换到窗口：{target}", target)

    # Close window / whitelisted program
    if re.search(r"关闭|关掉|退出", body):
        target = _target_after(body, ["关闭", "关掉", "退出"])
        target = re.sub(r"(?:当前)?(?:应用|程序|窗口)$", "", target).strip()
        if target in ("当前", "这个", "它"):
            target = ""
        entry = find_entry(target) if target else None
        if entry or not target or re.search(r"窗口|程序", body) or (explicit and target):
            return Command("close_window", f"关闭窗口：{target or '当前前台窗口'}", target)

    return None


# ---------------------------------------------------------------- window helpers
WNDENUMPROC = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
user32.EnumWindows.argtypes = [WNDENUMPROC, w.LPARAM]
user32.EnumWindows.restype = w.BOOL
user32.IsWindowVisible.argtypes = [w.HWND]
user32.IsWindowVisible.restype = w.BOOL
user32.GetWindowTextLengthW.argtypes = [w.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
user32.GetWindowThreadProcessId.restype = w.DWORD
user32.GetForegroundWindow.restype = w.HWND
user32.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
user32.SetForegroundWindow.argtypes = [w.HWND]
user32.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
kernel32.OpenProcess.restype = w.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
kernel32.QueryFullProcessImageNameW.restype = w.BOOL
kernel32.CloseHandle.argtypes = [w.HANDLE]


def _process_path(pid: int) -> str:
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return ""
    try:
        size = w.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        kernel32.CloseHandle(handle)


def _foreground_window_info() -> tuple[int, str, str] | None:
    hwnd = int(user32.GetForegroundWindow() or 0)
    if not hwnd:
        return None
    pid = w.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    length = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return hwnd, buf.value.strip(), _process_path(int(pid.value))


def _find_window_for_entry(entry: ProgramEntry) -> tuple[int, str] | None:
    matches = []
    for hwnd, title, pid in _windows():
        path = _process_path(pid)
        if path and entry.matches_path(path):
            score = 0
            low = title.lower()
            for wanted in [entry.name, *entry.window_titles]:
                if wanted and wanted.lower() in low:
                    score = max(score, len(wanted))
            matches.append((score, hwnd, title))
    if not matches:
        return None
    matches.sort(key=lambda item: (-item[0], len(item[2])))
    return matches[0][1], matches[0][2]


def _windows() -> list[tuple[int, str, int]]:
    result: list[tuple[int, str, int]] = []
    own_pid = os.getpid()

    @WNDENUMPROC
    def callback(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if not title:
            return True
        pid = w.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if int(pid.value) == own_pid:
            return True
        result.append((int(hwnd), title, int(pid.value)))
        return True

    user32.EnumWindows(callback, 0)
    return result


def _switch_window(cmd: Command) -> str:
    entry = find_entry(cmd.target)
    if not entry:
        return f"“{cmd.target}”不在电脑控制白名单里。"
    if not entry.allows("focus"):
        return f"白名单没有允许切换 {entry.name}。"
    found = _find_window_for_entry(entry)
    if not found:
        return f"{entry.name} 当前没有打开的窗口。"
    hwnd, title = found
    try:
        user32.ShowWindow(hwnd, SW_RESTORE)
        user32.SetForegroundWindow(hwnd)
        return f"已切换到：{title}"
    except Exception as exc:
        return f"切换窗口失败：{exc}"


def _close_window(cmd: Command) -> str:
    if cmd.target:
        entry = find_entry(cmd.target)
        if not entry:
            return f"“{cmd.target}”不在电脑控制白名单里。"
        if not entry.allows("close"):
            return f"白名单没有允许关闭 {entry.name}。"
        found = _find_window_for_entry(entry)
        if not found:
            return f"{entry.name} 当前没有打开的窗口。"
        hwnd, title = found
    else:
        info = _foreground_window_info()
        if not info:
            return "没有可关闭的前台窗口。"
        hwnd, title, process_path = info
        if not process_path:
            return "无法确认当前窗口所属程序，已拒绝关闭。"
        pid = w.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if int(pid.value) == os.getpid():
            return "不能关闭大肥鱼自己的窗口。"
        entry = next((e for e in load_whitelist() if e.matches_path(process_path)), None)
        if not entry:
            return "当前窗口所属程序不在电脑控制白名单里。"
        if not entry.allows("close"):
            return f"白名单没有允许关闭 {entry.name}。"
    try:
        user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        return f"已向窗口发送关闭请求：{title}"
    except Exception as exc:
        return f"关闭窗口失败：{exc}"


# ---------------------------------------------------------------- audio helpers
class _GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16),
                ("Data3", ctypes.c_uint16), ("Data4", ctypes.c_ubyte * 8)]

    @classmethod
    def parse(cls, text: str):
        import uuid
        u = uuid.UUID(text)
        return cls(u.fields[0], u.fields[1], u.fields[2],
                   (ctypes.c_ubyte * 8)(*u.bytes[8:]))


CLSID_MM_DEVICE_ENUM = _GUID.parse("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
IID_IMM_DEVICE_ENUM = _GUID.parse("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
IID_IMM_DEVICE = _GUID.parse("{D666063F-1587-4E43-81F1-B948E807363F}")
IID_IAUDIO_ENDPOINT_VOLUME = _GUID.parse("{5CDF2C82-841E-4546-9722-0CF74078229A}")
CLSCTX_ALL = 23
HRESULT = ctypes.c_long


def _release(ptr):
    try:
        fn = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(
            ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents[2])
        fn(ptr)
    except Exception:
        pass


def _volume_interface():
    """Return IAudioEndpointVolume pointer, or None when Core Audio is unavailable."""
    try:
        ole32.CoInitializeEx(None, 2)
    except Exception:
        pass
    enum = ctypes.c_void_p()
    hr = ole32.CoCreateInstance(ctypes.byref(CLSID_MM_DEVICE_ENUM), None, CLSCTX_ALL,
                                ctypes.byref(IID_IMM_DEVICE_ENUM), ctypes.byref(enum))
    if hr != 0 or not enum:
        return None
    device = ctypes.c_void_p()
    try:
        vt = ctypes.cast(enum, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        get_default = ctypes.WINFUNCTYPE(HRESULT, ctypes.c_void_p, ctypes.c_int,
                                         ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(vt[4])
        hr = get_default(enum, 0, 1, ctypes.byref(device))
        if hr != 0 or not device:
            return None
        vt = ctypes.cast(device, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        activate = ctypes.WINFUNCTYPE(HRESULT, ctypes.c_void_p, ctypes.POINTER(_GUID),
                                      ctypes.c_uint32, ctypes.c_void_p,
                                      ctypes.POINTER(ctypes.c_void_p))(vt[3])
        volume = ctypes.c_void_p()
        hr = activate(device, ctypes.byref(IID_IAUDIO_ENDPOINT_VOLUME), CLSCTX_ALL,
                      None, ctypes.byref(volume))
        return volume if hr == 0 and volume else None
    finally:
        if device:
            _release(device)
        if enum:
            _release(enum)


def _set_volume(value: int) -> bool:
    volume = _volume_interface()
    if not volume:
        return False
    try:
        vt = ctypes.cast(volume, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        set_scalar = ctypes.WINFUNCTYPE(HRESULT, ctypes.c_void_p, ctypes.c_float,
                                        ctypes.c_void_p)(vt[7])
        return set_scalar(volume, ctypes.c_float(max(0, min(100, value)) / 100.0), None) == 0
    finally:
        _release(volume)


def _media_key(vk: int) -> str:
    user32.keybd_event(vk, 0, 0, 0)
    user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
    return "done"


def execute(cmd: Command) -> str:
    if cmd.kind in ("app_media", "app_volume"):
        entry = find_entry(cmd.target)
        if not entry:
            return f"“{cmd.target}”不在电脑控制白名单里。"
        if cmd.kind == "app_media":
            if not entry.allows("media"):
                return f"白名单没有允许控制 {entry.name} 的媒体。"
            from . import program_media
            return program_media.media_command(entry, str(cmd.value or "play_pause"))[1]
        if not entry.allows("volume"):
            return f"白名单没有允许调整 {entry.name} 的独立音量。"
        from . import program_media
        if isinstance(cmd.value, str) and cmd.value[:1] in "+-":
            ok, message = program_media.set_app_volume(entry, delta=int(cmd.value))
        elif cmd.value == -1:
            ok, message = program_media.set_app_volume(entry, mute_toggle=True)
        elif cmd.value is None:
            return f"请为 {entry.name} 指定音量百分比。"
        else:
            ok, message = program_media.set_app_volume(entry, percent=int(cmd.value))
        return message
    if cmd.kind == "open_program":
        entry = find_entry(cmd.target)
        if not entry:
            return f"“{cmd.target}”不在电脑控制白名单里。"
        if not entry.available:
            return f"白名单里的程序不存在：{entry.exe}"
        if not entry.allows("launch"):
            return f"白名单没有允许启动 {entry.name}。"
        found = _find_window_for_entry(entry) if entry.allows("focus") else None
        if found:
            hwnd, title = found
            try:
                user32.ShowWindow(hwnd, SW_RESTORE)
                user32.SetForegroundWindow(hwnd)
                return f"{entry.name} 已经在运行，已切换到：{title}"
            except Exception:
                pass
        try:
            # 大肥鱼以普通用户权限运行；经 explorer 启动可让聊天程序
            # 留在普通用户权限，避免 QQ / 微信等拒绝以管理员身份运行。
            # Explorer does not understand forward-slash executable paths
            # (the whitelist UI stores them that way), so normalize first.
            launch_path = str(Path(entry.exe).expanduser().resolve())
            subprocess.Popen(["explorer.exe", launch_path], close_fds=True)
            return f"已启动：{entry.name}"
        except Exception as exc:
            return f"启动 {entry.name} 失败：{exc}"
    if cmd.kind == "open_url":
        if not _valid_url(cmd.target):
            return "这个网址格式不安全，只支持 http/https。"
        webbrowser.open(cmd.target)
        return f"已在浏览器打开：{cmd.target}"
    if cmd.kind == "open_path":
        path = Path(cmd.target)
        if not path.exists():
            return f"路径不存在：{path}"
        os.startfile(str(path))
        return f"已打开：{path}"
    if cmd.kind == "switch_window":
        return _switch_window(cmd)
    if cmd.kind == "close_window":
        return _close_window(cmd)
    if cmd.kind == "mute":
        _media_key(VK_VOLUME_MUTE)
        return "已切换系统静音。"
    if cmd.kind == "volume_up":
        for _ in range(4):
            _media_key(VK_VOLUME_UP)
        return "已调大系统音量。"
    if cmd.kind == "volume_down":
        for _ in range(4):
            _media_key(VK_VOLUME_DOWN)
        return "已调小系统音量。"
    if cmd.kind == "volume_set":
        if _set_volume(int(cmd.value or 0)):
            return f"已把系统音量调到 {cmd.value}%。"
        return "系统不支持精确音量控制，可以说“音量调大/调小/静音”。"
    if cmd.kind == "media_play_pause":
        _media_key(VK_MEDIA_PLAY_PAUSE)
        return "已发送播放 / 暂停指令。"
    if cmd.kind == "media_next":
        _media_key(VK_MEDIA_NEXT_TRACK)
        return "已切换到下一首。"
    if cmd.kind == "media_prev":
        _media_key(VK_MEDIA_PREV_TRACK)
        return "已切换到上一首。"
    return "暂不支持这个电脑操作。"


def confirm(cmd: Command, parent=None) -> bool:
    from tkinter import messagebox
    try:
        return bool(messagebox.askyesno(
            "电脑操作确认",
            f"{cmd.label}\n\n确认执行这次电脑操作吗？",
            parent=parent,
        ))
    except Exception:
        return False


def handle(text: str, parent=None) -> tuple[bool, str]:
    cmd = parse_command(text)
    if cmd is None:
        return False, ""
    # Program-control commands execute directly now.  The whitelist and
    # parsed action are the only gate; there is deliberately no second popup.
    try:
        return True, execute(cmd)
    except Exception as exc:
        return True, f"电脑操作没有完成：{exc}"
