"""Drag the pet window and report its rectangle before/after (dev helper)."""
from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes as w

u = ctypes.WinDLL("user32", use_last_error=True)
u.EnumWindows.argtypes = [ctypes.WINFUNCTYPE(ctypes.c_bool, w.HWND, w.LPARAM), w.LPARAM]
u.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
u.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
u.GetWindowRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
u.IsWindowVisible.argtypes = [w.HWND]
u.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]


def find_pet() -> int | None:
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, w.HWND, w.LPARAM)
    def cb(hwnd, _):
        if not u.IsWindowVisible(hwnd):
            return True
        buf = ctypes.create_unicode_buffer(256)
        u.GetClassNameW(hwnd, buf, 256)
        if buf.value == "BlueFishPetLayeredWindow":
            found.append(hwnd)
        return True

    u.EnumWindows(cb, 0)
    return found[0] if found else None


def rect(hwnd: int) -> tuple[int, int, int, int]:
    r = w.RECT()
    u.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def mouse(flag: int) -> None:
    u.mouse_event(flag, 0, 0, 0, 0)


def main() -> int:
    hwnd = find_pet()
    if not hwnd:
        print("pet window not found")
        return 1
    left, top, right, bottom = rect(hwnd)
    print("before", left, top, right, bottom)
    x = (left + right) // 2
    y = bottom - 120
    u.SetCursorPos(x, y)
    time.sleep(0.15)
    mouse(0x0002)  # left down
    time.sleep(0.1)
    for i in range(1, 21):
        u.SetCursorPos(x + i * 7, y - i * 2)
        time.sleep(0.012)
    time.sleep(0.05)
    mouse(0x0004)  # left up
    time.sleep(1.2)
    print("after ", *rect(hwnd))
    return 0


if __name__ == "__main__":
    sys.exit(main())
