"""Frameless-window drop shadow using a per-pixel layered window.

Tk 的 ``overrideredirect`` 窗口没有 DWM 阴影；设计稿的窗口有
``0 1px 2px / 0 4px 10px / 0 16px 48px`` 的柔和投影。这里创建一个
点击穿透的 WS_EX_LAYERED 辅助窗口，用 ``UpdateLayeredWindow`` 画带
Alpha 的圆角阴影，并把它放在目标窗口的 Z 序正下方。
"""
from __future__ import annotations

import ctypes
import tkinter as tk
from ctypes import wintypes

from PIL import Image, ImageChops, ImageDraw, ImageFilter

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TRANSPARENT = 0x00000020
SW_SHOWNOACTIVATE = 4
SW_HIDE = 0
ULW_ALPHA = 0x00000002
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010

SHADOW_PAD = 26
SHADOW_BLUR = 16
SHADOW_ALPHA = 88
SHADOW_OFFSET_Y = 6
SHADOW_RADIUS = 13


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER),
                ("bmiColors", wintypes.DWORD * 3)]


class _BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte),
                ("AlphaFormat", ctypes.c_ubyte)]


def _shadow_image(width: int, height: int) -> Image.Image:
    size = (width + SHADOW_PAD * 2, height + SHADOW_PAD * 2)
    mask = Image.new("L", size, 0)
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle(
        (SHADOW_PAD, SHADOW_PAD + SHADOW_OFFSET_Y,
         SHADOW_PAD + width, SHADOW_PAD + height + SHADOW_OFFSET_Y),
        radius=SHADOW_RADIUS, fill=SHADOW_ALPHA)
    mask = mask.filter(ImageFilter.GaussianBlur(SHADOW_BLUR))
    rgba = Image.new("RGBA", size, (15, 23, 42, 0))
    rgba.putalpha(mask)
    r, g, b, a = rgba.split()
    # UpdateLayeredWindow 需要预乘 alpha。
    r = ImageChops.multiply(r, a)
    g = ImageChops.multiply(g, a)
    b = ImageChops.multiply(b, a)
    return Image.merge("RGBA", (r, g, b, a))


class WindowShadow:
    """点击穿透的窗口阴影，跟随目标窗口移动。"""

    def __init__(self, root: tk.Misc) -> None:
        self._win = tk.Toplevel(root)
        self._win.overrideredirect(True)
        self._win.geometry("1x1+0+0")
        self._win.withdraw()
        self._hwnd = 0
        self._size = (0, 0)
        self._visible = False
        try:
            self._win.update_idletasks()
            self._hwnd = (user32.GetAncestor(self._win.winfo_id(), 2)
                          or self._win.winfo_id())
            ex = user32.GetWindowLongW(self._hwnd, GWL_EXSTYLE)
            ex |= (WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
                   | WS_EX_TRANSPARENT)
            user32.SetWindowLongW(self._hwnd, GWL_EXSTYLE, ex)
        except Exception:
            self._hwnd = 0

    @property
    def available(self) -> bool:
        return bool(self._hwnd)

    def _apply_layered(self, image: Image.Image, x: int, y: int) -> bool:
        w, h = image.size
        screen = user32.GetDC(0)
        mem = gdi32.CreateCompatibleDC(screen)
        bi = _BITMAPINFO()
        bi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bi.bmiHeader.biWidth = w
        bi.bmiHeader.biHeight = -h
        bi.bmiHeader.biPlanes = 1
        bi.bmiHeader.biBitCount = 32
        bi.bmiHeader.biCompression = 0
        bits = ctypes.c_void_p()
        hbmp = gdi32.CreateDIBSection(screen, ctypes.byref(bi), 0,
                                      ctypes.byref(bits), None, 0)
        if not hbmp:
            gdi32.DeleteDC(mem)
            user32.ReleaseDC(0, screen)
            return False
        old = gdi32.SelectObject(mem, hbmp)
        raw = image.tobytes("raw", "BGRA")
        ctypes.memmove(bits, raw, len(raw))
        size = wintypes.SIZE(w, h)
        src = wintypes.POINT(0, 0)
        dst = wintypes.POINT(int(x), int(y))
        blend = _BLENDFUNCTION(0, 0, 255, 1)
        ok = bool(user32.UpdateLayeredWindow(
            self._hwnd, screen, ctypes.byref(dst), ctypes.byref(size),
            mem, ctypes.byref(src), 0, ctypes.byref(blend), ULW_ALPHA))
        gdi32.SelectObject(mem, old)
        gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(0, screen)
        return ok

    def follow(self, target_hwnd: int) -> None:
        """把阴影贴到目标窗口下方；窗口隐藏/最小化时自动隐藏。"""
        if not self._hwnd or not target_hwnd:
            return
        try:
            if (not user32.IsWindowVisible(target_hwnd)
                    or user32.IsIconic(target_hwnd)):
                self.hide()
                return
            rect = wintypes.RECT()
            user32.GetWindowRect(target_hwnd, ctypes.byref(rect))
            w = int(rect.right - rect.left)
            h = int(rect.bottom - rect.top)
            if w <= 1 or h <= 1:
                self.hide()
                return
            if self._size != (w, h):
                self._size = (w, h)
                image = _shadow_image(w, h)
                self._apply_layered(image, int(rect.left) - SHADOW_PAD,
                                    int(rect.top) - SHADOW_PAD)
            else:
                user32.SetWindowPos(
                    self._hwnd, target_hwnd,
                    int(rect.left) - SHADOW_PAD, int(rect.top) - SHADOW_PAD,
                    w + SHADOW_PAD * 2, h + SHADOW_PAD * 2,
                    SWP_NOACTIVATE | 0x0040)  # SWP_SHOWWINDOW
            user32.ShowWindow(self._hwnd, SW_SHOWNOACTIVATE)
            # 紧贴目标窗口下方，保证阴影只出现在窗口周围。
            user32.SetWindowPos(
                self._hwnd, target_hwnd, 0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
            self._visible = True
        except Exception:
            pass

    def hide(self) -> None:
        if not self._hwnd or not self._visible:
            return
        try:
            user32.ShowWindow(self._hwnd, SW_HIDE)
        except Exception:
            pass
        self._visible = False

    def close(self) -> None:
        try:
            self._win.destroy()
        except Exception:
            pass
        self._hwnd = 0
