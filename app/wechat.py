"""WeChat window capture, OCR layout and controlled send helpers.

This module deliberately uses only normal user permissions.  It never starts
or elevates WeChat, and capture uses PrintWindow so polling does not steal
focus.  Focus is taken only for the explicit 填入微信 / 直接发送 actions.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as w
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageChops, ImageGrab

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
WM_CLOSE = 0x0010
SW_RESTORE = 9
SW_SHOW = 5
PW_RENDERFULLCONTENT = 2
VK_CONTROL = 0x11
VK_A = 0x41
VK_V = 0x56
VK_RETURN = 0x0D
KEYEVENTF_KEYUP = 2
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 2

WNDENUMPROC = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)

# Clipboard/GDI signatures: handles must not be truncated to 32-bit ints.
user32.OpenClipboard.argtypes = [w.HWND]
user32.OpenClipboard.restype = w.BOOL
user32.EmptyClipboard.argtypes = []
user32.EmptyClipboard.restype = w.BOOL
user32.CloseClipboard.argtypes = []
user32.CloseClipboard.restype = w.BOOL
user32.SetClipboardData.argtypes = [w.UINT, w.HANDLE]
user32.SetClipboardData.restype = w.HANDLE
user32.GetClipboardData.argtypes = [w.UINT]
user32.GetClipboardData.restype = w.HANDLE
kernel32.GlobalAlloc.argtypes = [w.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = w.HANDLE
kernel32.GlobalLock.argtypes = [w.HANDLE]
kernel32.GlobalLock.restype = w.LPVOID
kernel32.GlobalUnlock.argtypes = [w.HANDLE]
kernel32.GlobalUnlock.restype = w.BOOL
kernel32.GlobalFree.argtypes = [w.HANDLE]
kernel32.GlobalFree.restype = w.HANDLE

# Foreground activation: in 2.0 the button click is handled in the separate
# WebView2 host process, so the main process may not own the foreground window.
# AttachThreadInput lets SetForegroundWindow follow that active thread.
user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = w.HWND
user32.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
user32.GetWindowThreadProcessId.restype = w.DWORD
user32.GetWindowTextLengthW.argtypes = [w.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.AttachThreadInput.argtypes = [w.DWORD, w.DWORD, w.BOOL]
user32.AttachThreadInput.restype = w.BOOL
user32.BringWindowToTop.argtypes = [w.HWND]
user32.BringWindowToTop.restype = w.BOOL
user32.SetForegroundWindow.argtypes = [w.HWND]
user32.SetForegroundWindow.restype = w.BOOL
user32.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
user32.ShowWindow.restype = w.BOOL
kernel32.GetCurrentThreadId.argtypes = []
kernel32.GetCurrentThreadId.restype = w.DWORD



@dataclass
class WindowInfo:
    hwnd: int
    pid: int
    title: str
    rect: tuple[int, int, int, int]
    path: str = ""

    @property
    def key(self) -> str:
        return f"{self.hwnd}:{self.pid}"


@dataclass
class ScreenState:
    contact: str = ""
    contact_top: str = ""
    contact_left: str = ""
    messages: list[tuple[str, str]] = field(default_factory=list)
    message_senders: list[str] = field(default_factory=list)
    is_group: bool = False
    title_raw: str = ""
    input_text: str = ""
    lines: list[dict] = field(default_factory=list)
    signature: str = ""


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


def list_windows() -> list[WindowInfo]:
    result: list[WindowInfo] = []
    own_pid = os.getpid()

    @WNDENUMPROC
    def callback(hwnd, _):
        try:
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
            path = _process_path(int(pid.value))
            name = Path(path).name.lower()
            cls_buf = ctypes.create_unicode_buffer(128)
            user32.GetClassNameW(hwnd, cls_buf, 128)
            cls = cls_buf.value.lower()
            if not (name in ("weixin.exe", "wechat.exe") or "qt" in cls):
                return True
            if name not in ("weixin.exe", "wechat.exe"):
                return True
            rect = w.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            if rect.right - rect.left < 300 or rect.bottom - rect.top < 300:
                return True
            result.append(WindowInfo(int(hwnd), int(pid.value), title,
                                     (rect.left, rect.top, rect.right, rect.bottom), path))
        except Exception:
            pass
        return True

    user32.EnumWindows(callback, 0)
    return result


def window_state(window: WindowInfo) -> str:
    try:
        if not user32.IsWindow(window.hwnd):
            return "closed"
        if user32.IsIconic(window.hwnd):
            return "minimized"
        if not user32.IsWindowVisible(window.hwnd):
            return "hidden"
        return "visible"
    except Exception:
        return "closed"


def foreground_window() -> tuple[int, int, str]:
    """Return the foreground top-level window's (hwnd, pid, title)."""
    try:
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return 0, 0, ""
        pid = w.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        length = max(0, int(user32.GetWindowTextLengthW(hwnd)))
        buf = ctypes.create_unicode_buffer(length + 1)
        if length:
            user32.GetWindowTextW(hwnd, buf, length + 1)
        return int(hwnd), int(pid.value), buf.value
    except Exception:
        return 0, 0, ""


def _capture_printwindow(hwnd: int, width: int, height: int) -> Image.Image | None:
    try:
        hdc = user32.GetWindowDC(hwnd)
        if not hdc:
            return None
        mdc = gdi32.CreateCompatibleDC(hdc)
        bmp = gdi32.CreateCompatibleBitmap(hdc, width, height)
        old = gdi32.SelectObject(mdc, bmp)
        ok = user32.PrintWindow(hwnd, mdc, PW_RENDERFULLCONTENT)
        if not ok:
            gdi32.SelectObject(mdc, old)
            gdi32.DeleteObject(bmp)
            gdi32.DeleteDC(mdc)
            user32.ReleaseDC(hwnd, hdc)
            return None

        class BIH(ctypes.Structure):
            _fields_ = [("biSize", w.DWORD), ("biWidth", w.LONG),
                        ("biHeight", w.LONG), ("biPlanes", w.WORD),
                        ("biBitCount", w.WORD), ("biCompression", w.DWORD),
                        ("biSizeImage", w.DWORD), ("biXPelsPerMeter", w.LONG),
                        ("biYPelsPerMeter", w.LONG), ("biClrUsed", w.DWORD),
                        ("biClrImportant", w.DWORD)]

        bi = BIH()
        bi.biSize = ctypes.sizeof(BIH)
        bi.biWidth = width
        bi.biHeight = -height
        bi.biPlanes = 1
        bi.biBitCount = 32
        bi.biCompression = 0
        buf = ctypes.create_string_buffer(width * height * 4)
        gdi32.GetDIBits(mdc, bmp, 0, height, buf, ctypes.byref(bi), 0)
        image = Image.frombuffer("RGBA", (width, height), buf, "raw", "BGRA", 0, 1).convert("RGB")
        gdi32.SelectObject(mdc, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mdc)
        user32.ReleaseDC(hwnd, hdc)
        return image
    except Exception:
        return None


def capture(window: WindowInfo) -> Image.Image | None:
    if window_state(window) != "visible":
        return None
    rect = w.RECT()
    user32.GetWindowRect(window.hwnd, ctypes.byref(rect))
    width, height = rect.right - rect.left, rect.bottom - rect.top
    if width < 300 or height < 300:
        return None
    image = _capture_printwindow(window.hwnd, width, height)
    if image is not None:
        return image
    try:
        # ImageGrab uses coordinates relative to the virtual desktop origin.
        vx = user32.GetSystemMetrics(76)
        vy = user32.GetSystemMetrics(77)
        return ImageGrab.grab(
            bbox=(rect.left - vx, rect.top - vy, rect.right - vx, rect.bottom - vy),
            all_screens=True).convert("RGB")
    except Exception:
        return None


def _normalize(text: str) -> str:
    text = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", text or "")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _ocr_layout(image: Image.Image) -> list[dict]:
    script = Path(sys.executable).resolve().parent / "tools" / "wechat_ocr.ps1"
    if not script.is_file():
        script = Path(__file__).resolve().parents[1] / "tools" / "wechat_ocr.ps1"
    if not script.is_file():
        return []
    scale = 2.0
    tmp = None
    try:
        # The polling OCR worker and the send-path contact verification can run
        # at the same time.  A shared PID-only temp file lets one call delete
        # or overwrite the other's image, which used to make the send check
        # read zero lines and see the fallback contact "微信".
        fd, tmp_name = tempfile.mkstemp(
            prefix=f"bff_wechat_ocr_{os.getpid()}_", suffix=".png")
        os.close(fd)
        tmp = Path(tmp_name)
        image.resize((image.width * 2, image.height * 2), Image.LANCZOS).save(tmp, "PNG")
        proc = subprocess.run(
            [str(Path(os.environ.get("SystemRoot", r"C:\Windows")) /
                  "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"),
             "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), str(tmp)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=30, creationflags=0x08000000)
        raw = (proc.stdout or "").strip()
        if not raw:
            return []
        start = raw.find("[")
        if start >= 0:
            raw = raw[start:]
        items = json.loads(raw)
        result = []
        for item in items:
            text = _normalize(str(item.get("text", "")))
            if not text:
                continue
            result.append({
                "text": text,
                "x": float(item.get("x", 0)) / scale,
                "y": float(item.get("y", 0)) / scale,
                "w": float(item.get("w", 0)) / scale,
                "h": float(item.get("h", 0)) / scale,
            })
        return result
    except Exception:
        return []
    finally:
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass


def _window_message_region(width: int, height: int) -> tuple[int, int, int, int]:
    return int(width * 0.31), int(height * 0.12), int(width * 0.98), int(height * 0.82)


def _title_region(width: int, height: int) -> tuple[int, int, int, int]:
    return int(width * 0.31), int(height * 0.04), int(width * 0.88), int(height * 0.13)


def _clean_title(text: str) -> str:
    text = re.sub(r"[（(]\s*\d+(?:\s*\d+)*\s*[)）]\s*$", "", text).strip()
    text = re.sub(r"\s+", " ", text)
    return text[:80] or "微信"


def _selected_left_contact(image: Image.Image, lines: list[dict],
                           width: int, height: int) -> str:
    """Read the highlighted row in the left conversation list."""
    try:
        x = max(1, int(width * 0.27))
        top = int(height * 0.10)
        bottom = int(height * 0.90)
        colors = []
        for y in range(top, bottom):
            colors.append(image.getpixel((x, y))[:3])
        if not colors:
            return ""
        base = max(set(colors), key=colors.count)
        runs = []
        start = None
        for index, color in enumerate(colors):
            sat = max(color) - min(color)
            different = sum(abs(color[i] - base[i]) for i in range(3)) > 28
            if sat > 18 and different:
                if start is None:
                    start = index
            elif start is not None:
                runs.append((start, index - 1))
                start = None
        if start is not None:
            runs.append((start, len(colors) - 1))
        if not runs:
            return ""
        first, last = max(runs, key=lambda pair: pair[1] - pair[0])
        if last - first < 12:
            return ""
        y1, y2 = top + first, top + last
        candidates = []
        for line in lines:
            line_top = line["y"]
            line_bottom = line["y"] + line["h"]
            if line["x"] >= width * 0.31 or line_bottom < y1 or line_top > y2:
                continue
            text = _normalize(line["text"])
            if not text or re.fullmatch(r"\d{1,3}", text):
                continue
            if re.fullmatch(r"\d{1,2}\s*[:：]\s*\d{2}", text):
                continue
            candidates.append((line["w"], text))
        if not candidates:
            return ""
        return candidates[0][1][:80]
    except Exception:
        return ""


def parse_screen(image: Image.Image) -> ScreenState:
    lines = _ocr_layout(image)
    w, h = image.size
    title_lines = [ln for ln in lines
                   if _title_region(w, h)[0] <= ln["x"] <= _title_region(w, h)[2]
                   and _title_region(w, h)[1] <= ln["y"] <= _title_region(w, h)[3]]
    contact_top = ""
    title_raw = ""
    if title_lines:
        best = max(title_lines, key=lambda ln: ln["w"])
        title_raw = _normalize(best["text"])
        contact_top = _clean_title(best["text"])
    is_group = bool(re.search(r"[（(]\s*\d+\s*[)）]\s*$", title_raw))
    contact_left = _selected_left_contact(image, lines, w, h)
    # The header and the highlighted left-list row are the same chat.
    # Prefer the left row for display so unread counts do not leak into
    # the contact name, but keep both OCR values for validation.
    contact = contact_left or contact_top or "微信"

    left, top, right, bottom = _window_message_region(w, h)
    mid = left + (right - left) * 0.52
    candidates = []
    for ln in lines:
        if not (top < ln["y"] < bottom and left < ln["x"] < right):
            continue
        text = ln["text"]
        if not text or len(text) < 1:
            continue
        low = text.lower()
        if re.fullmatch(r"\d{1,2}\s*[:：]\s*\d{2}", text):
            continue
        if re.fullmatch(r"\d{1,2}\s*/\s*\d{1,2}", text):
            continue
        if any(word in text for word in ("对方正在输入", "查看更多消息", "以下为新消息",
                                         "语音", "撤回", "加入群聊", "消息已发出")):
            continue
        if text in ("图片", "[图片]", "[表情]", "[动画表情]", "[语音]"):
            continue
        role = "self" if (ln["x"] + ln["w"] / 2) > mid else "other"
        candidates.append((ln, role))

    # Group OCR lines that belong to the same bubble by vertical proximity.
    groups: list[list[tuple[dict, str]]] = []
    for ln, role in sorted(candidates, key=lambda pair: pair[0]["y"]):
        if groups:
            prev = groups[-1][-1][0]
            same_side = groups[-1][-1][1] == role
            if same_side and abs(ln["y"] - (prev["y"] + prev["h"])) < max(14, prev["h"] * 1.1):
                groups[-1].append((ln, role))
                continue
        groups.append([(ln, role)])

    messages: list[tuple[str, str]] = []
    message_senders: list[str] = []
    for group in groups:
        text = _normalize(" ".join(ln["text"] for ln, _role in group))
        if not text or len(text) < 1:
            continue
        messages.append((text, group[0][1]))
        sender = ""
        if is_group and group[0][1] == "other" and len(group) >= 2:
            first = group[0][0]
            rest = [item[0] for item in group[1:]]
            first_text = _normalize(first["text"])
            first_h = float(first.get("h") or 0)
            rest_h = max((float(ln.get("h") or 0) for ln in rest), default=0.0)
            if (first_text and len(first_text) <= 16
                    and not re.search(r"[，。！？!?；;：:,.@#]", first_text)
                    and first_h > 0 and rest_h > 0
                    and first_h <= rest_h * 0.9):
                sender = first_text
        message_senders.append(sender)

    input_lines = [ln["text"] for ln in lines if ln["y"] > h * 0.83 and ln["x"] > w * 0.31]
    input_text = _normalize(" ".join(input_lines))
    signature = str(hash(tuple((t, r) for t, r in messages)))
    return ScreenState(contact=contact, contact_top=contact_top,
                       contact_left=contact_left, messages=messages,
                       message_senders=message_senders, is_group=is_group,
                       title_raw=title_raw,
                       input_text=input_text, lines=lines, signature=signature)


def _set_clipboard(text: str) -> bool:
    """Put Unicode text on the clipboard with 64-bit-safe Win32 handles."""
    opened = False
    for _attempt in range(10):
        if user32.OpenClipboard(None):
            opened = True
            break
        time.sleep(0.05)
    if not opened:
        return False
    handle = None
    try:
        user32.EmptyClipboard()
        data = (str(text) + "\0").encode("utf-16-le")
        handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not handle:
            return False
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return False
        ctypes.memmove(ptr, data, len(data))
        kernel32.GlobalUnlock(handle)
        if not user32.SetClipboardData(CF_UNICODETEXT, handle):
            return False
        handle = None  # ownership transferred to the clipboard
        return True
    except Exception:
        return False
    finally:
        if handle:
            kernel32.GlobalFree(handle)
        if opened:
            user32.CloseClipboard()


def _get_clipboard() -> str:
    """Read Unicode text from the clipboard with 64-bit-safe handles."""
    opened = False
    for _attempt in range(10):
        if user32.OpenClipboard(None):
            opened = True
            break
        time.sleep(0.05)
    if not opened:
        return ""
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return ""
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(handle)
    except Exception:
        return ""
    finally:
        if opened:
            user32.CloseClipboard()


def _key(vk: int, up: bool = False) -> None:
    user32.keybd_event(vk, 0, KEYEVENTF_KEYUP if up else 0, 0)


def _focus(window: WindowInfo) -> bool:
    try:
        user32.ShowWindow(window.hwnd, SW_RESTORE)
        if user32.GetForegroundWindow() == window.hwnd:
            return True
        fg = user32.GetForegroundWindow()
        tid_fg = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        tid_me = kernel32.GetCurrentThreadId()
        attached = False
        if tid_fg and tid_fg != tid_me:
            attached = bool(user32.AttachThreadInput(tid_me, tid_fg, True))
        user32.BringWindowToTop(window.hwnd)
        user32.SetForegroundWindow(window.hwnd)
        if attached:
            user32.AttachThreadInput(tid_me, tid_fg, False)
        return user32.GetForegroundWindow() == window.hwnd
    except Exception:
        return False


def _click(x: int, y: int) -> None:
    user32.SetCursorPos(int(x), int(y))
    user32.mouse_event(2, 0, 0, 0, 0)
    user32.mouse_event(4, 0, 0, 0, 0)


def send_text(window: WindowInfo, text: str, send: bool = True,
              expected_contact: str = "") -> tuple[bool, str]:
    """Fill the current chat input.  send=True presses Enter.

    The window is brought forward only for this explicit action.  Before
    typing, the title is checked when expected_contact is supplied.
    """
    text = str(text or "").strip()
    if not text:
        return False, "没有可填入的文案。"
    state = window_state(window)
    if state == "closed":
        return False, "微信窗口已经关闭。"
    if state == "minimized":
        return False, "微信窗口已最小化，请先恢复窗口。"
    if expected_contact:
        img = capture(window)
        if img is not None:
            now = parse_screen(img).contact
            if now and now != expected_contact:
                return False, f"当前微信会话已变成「{now}」，已停止填入，避免发错人。"
    if not _set_clipboard(text):
        return False, "无法写入剪贴板。"
    if not _focus(window):
        return False, "无法把微信窗口切到前台。"
    time.sleep(0.18)
    rect = w.RECT()
    user32.GetWindowRect(window.hwnd, ctypes.byref(rect))
    width, height = rect.right - rect.left, rect.bottom - rect.top
    # The input box occupies the lower right portion of WeChat 4.x.
    _click(rect.left + int(width * 0.62), rect.top + int(height * 0.89))
    time.sleep(0.12)
    _key(VK_CONTROL)
    _key(VK_A)
    _key(VK_A, True)
    _key(VK_CONTROL, True)
    time.sleep(0.05)
    _key(VK_CONTROL)
    _key(VK_V)
    _key(VK_V, True)
    _key(VK_CONTROL, True)
    if send:
        time.sleep(0.12)
        _key(VK_RETURN)
        _key(VK_RETURN, True)
    return True, "已填入微信输入框。" if not send else "已发送到微信。"
