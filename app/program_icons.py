"""Extract small program icons for the computer-control whitelist UI.

The settings window renders small PNG data URLs in front of every allowed
program.  Icons come straight from the executable through the Windows shell,
so no extra files are written to disk.
"""
from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes as w
import io
import os
from functools import lru_cache
from pathlib import Path

from PIL import Image

shell32 = ctypes.WinDLL("shell32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

SHGFI_ICON = 0x000000100
SHGFI_LARGEICON = 0x000000000
DI_NORMAL = 0x0003
DIB_RGB_COLORS = 0


class _SHFILEINFOW(ctypes.Structure):
    _fields_ = [
        ("hIcon", w.HICON),
        ("iIcon", ctypes.c_int),
        ("dwAttributes", w.DWORD),
        ("szDisplayName", w.WCHAR * 260),
        ("szTypeName", w.WCHAR * 80),
    ]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", w.DWORD), ("biWidth", w.LONG), ("biHeight", w.LONG),
        ("biPlanes", w.WORD), ("biBitCount", w.WORD),
        ("biCompression", w.DWORD), ("biSizeImage", w.DWORD),
        ("biXPelsPerMeter", w.LONG), ("biYPelsPerMeter", w.LONG),
        ("biClrUsed", w.DWORD), ("biClrImportant", w.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", w.DWORD * 3)]


shell32.SHGetFileInfoW.argtypes = [
    w.LPCWSTR, w.DWORD, ctypes.POINTER(_SHFILEINFOW), w.UINT, w.UINT]
shell32.SHGetFileInfoW.restype = ctypes.c_size_t
user32.DrawIconEx.argtypes = [
    w.HDC, ctypes.c_int, ctypes.c_int, w.HICON, ctypes.c_int, ctypes.c_int,
    w.UINT, w.HBRUSH, w.UINT]
user32.DrawIconEx.restype = w.BOOL
user32.GetDC.argtypes = [w.HWND]
user32.GetDC.restype = w.HDC
user32.ReleaseDC.argtypes = [w.HWND, w.HDC]
user32.DestroyIcon.argtypes = [w.HICON]
user32.DestroyIcon.restype = w.BOOL
gdi32.CreateCompatibleDC.argtypes = [w.HDC]
gdi32.CreateCompatibleDC.restype = w.HDC
gdi32.CreateDIBSection.argtypes = [
    w.HDC, ctypes.POINTER(_BITMAPINFO), w.UINT,
    ctypes.POINTER(ctypes.c_void_p), w.HANDLE, w.DWORD]
gdi32.CreateDIBSection.restype = w.HBITMAP
gdi32.SelectObject.argtypes = [w.HDC, w.HGDIOBJ]
gdi32.SelectObject.restype = w.HGDIOBJ
gdi32.DeleteObject.argtypes = [w.HGDIOBJ]
gdi32.DeleteDC.argtypes = [w.HDC]


def _extract_png(path: str, size: int) -> bytes:
    """Render the shell icon for *path* into a transparent PNG."""
    info = _SHFILEINFOW()
    result = shell32.SHGetFileInfoW(
        os.path.normpath(path), 0, ctypes.byref(info), ctypes.sizeof(info),
        SHGFI_ICON | SHGFI_LARGEICON)
    hicon = info.hIcon
    if not result or not hicon:
        return b""
    hdc_screen = user32.GetDC(None)
    hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
    bmi = _BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = size
    bmi.bmiHeader.biHeight = -size
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = 0
    bits = ctypes.c_void_p()
    hbmp = gdi32.CreateDIBSection(
        hdc_mem, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits), None, 0)
    if not hbmp or not bits:
        user32.DestroyIcon(hicon)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(None, hdc_screen)
        return b""
    old = gdi32.SelectObject(hdc_mem, hbmp)
    try:
        ctypes.memset(bits, 0, size * size * 4)
        user32.DrawIconEx(hdc_mem, 0, 0, hicon, size, size, 0, None, DI_NORMAL)
        raw = ctypes.string_at(bits, size * size * 4)
        image = Image.frombuffer(
            "RGBA", (size, size), raw, "raw", "BGRA", 0, 1).copy()
        buf = io.BytesIO()
        image.save(buf, "PNG")
        return buf.getvalue()
    finally:
        gdi32.SelectObject(hdc_mem, old)
        gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(None, hdc_screen)
        user32.DestroyIcon(hicon)


@lru_cache(maxsize=128)
def _cached_png(path: str, mtime_ns: int, size_bytes: int, size: int) -> bytes:
    return _extract_png(path, size)


def icon_data_url(exe: str, size: int = 32) -> str:
    """Return a PNG data URL for the executable icon, or ``""`` on failure."""
    try:
        target = Path(os.path.normpath(str(exe))).expanduser()
        if not target.is_file():
            return ""
        stat = target.stat()
        png = _cached_png(str(target), stat.st_mtime_ns, stat.st_size, int(size))
    except Exception:
        return ""
    if not png:
        return ""
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")
