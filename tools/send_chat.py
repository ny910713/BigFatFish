"""Type a UTF-8 message into the running pet's chat window (dev helper)."""
from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes as w

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32")
u = user32

u.EnumWindows.argtypes = [ctypes.WINFUNCTYPE(ctypes.c_bool, w.HWND, w.LPARAM), w.LPARAM]
u.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
u.IsWindowVisible.argtypes = [w.HWND]
u.GetWindowRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
u.SetForegroundWindow.argtypes = [w.HWND]
u.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
u.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
u.GetForegroundWindow.restype = w.HWND
u.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
u.GetWindowThreadProcessId.restype = w.DWORD
u.AttachThreadInput.argtypes = [w.DWORD, w.DWORD, w.BOOL]
u.AttachThreadInput.restype = w.BOOL
u.GetWindowRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", w.WORD), ("wScan", w.WORD), ("dwFlags", w.DWORD),
                ("time", w.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("mouseData", w.DWORD), ("dwFlags", w.DWORD),
                ("time", w.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", w.DWORD), ("wParamL", w.WORD), ("wParamH", w.WORD)]


class INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]

    _anonymous_ = ("u",)
    _fields_ = [("type", w.DWORD), ("u", _U)]


INPUT_KEYBOARD = 1
INPUT_MOUSE = 0
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_KEYUP = 0x0002
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004


def find_window(substr: str) -> int | None:
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, w.HWND, w.LPARAM)
    def cb(hwnd, _):
        if not u.IsWindowVisible(hwnd):
            return True
        buf = ctypes.create_unicode_buffer(512)
        u.GetWindowTextW(hwnd, buf, 512)
        if substr in buf.value:
            found.append(hwnd)
        return True

    u.EnumWindows(cb, 0)
    return found[0] if found else None


def force_fg(hwnd: int) -> None:
    fg = u.GetForegroundWindow()
    tid_fg = u.GetWindowThreadProcessId(fg, None)
    tid_me = kernel32.GetCurrentThreadId()
    attached = False
    if tid_fg and tid_fg != tid_me:
        attached = bool(u.AttachThreadInput(tid_me, tid_fg, True))
    u.ShowWindow(hwnd, 9)
    u.SetForegroundWindow(hwnd)
    if attached:
        u.AttachThreadInput(tid_me, tid_fg, False)


def send_key(vk: int = 0, scan: int = 0, flags: int = 0, up: bool = False) -> None:
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    inp.ki = KEYBDINPUT(vk, scan, flags | (KEYEVENTF_KEYUP if up else 0), 0, 0)
    u.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def click(x: int, y: int) -> None:
    u.SetCursorPos(x, y)
    time.sleep(0.08)
    inp = INPUT()
    inp.type = INPUT_MOUSE
    inp.mi = MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTDOWN, 0, 0)
    u.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
    inp.mi = MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTUP, 0, 0)
    u.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def type_unicode(text: str) -> None:
    for ch in text:
        data = ch.encode("utf-16-le")
        for i in range(0, len(data), 2):
            scan = int.from_bytes(data[i:i + 2], "little")
            send_key(0, scan, KEYEVENTF_UNICODE)
            send_key(0, scan, KEYEVENTF_UNICODE, up=True)
        time.sleep(0.002)


def main() -> int:
    text = sys.argv[1] if len(sys.argv) > 1 else "你好呀，大肥鱼！"
    hwnd = find_window("聊天")
    if not hwnd:
        print("chat window not found")
        return 1
    rect = w.RECT()
    u.GetWindowRect(hwnd, ctypes.byref(rect))
    print("hwnd", hwnd, "rect", rect.left, rect.top, rect.right, rect.bottom)
    force_fg(hwnd)
    time.sleep(0.35)
    click((rect.left + rect.right) // 2, rect.bottom - 64)
    time.sleep(0.25)
    type_unicode(text)
    time.sleep(0.15)
    send_key(0x0D)
    print("sent", text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
