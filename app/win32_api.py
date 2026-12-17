"""Thin ctypes wrapper around the Win32 pieces the pet needs.

Creates a per-pixel-alpha layered popup window (no taskbar button, never
steals focus), a tray icon with a native popup menu, and autostart helpers.
"""
from __future__ import annotations

import ctypes
import os
import sys
import time
from ctypes import wintypes as w
from pathlib import Path
from typing import Callable

import winreg

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

user32.GetAncestor.argtypes = [w.HWND, w.UINT]
user32.GetAncestor.restype = w.HWND
user32.SetWindowLongPtrW.argtypes = [w.HWND, ctypes.c_int, ctypes.c_void_p]
user32.SetWindowLongPtrW.restype = ctypes.c_void_p
user32.CallWindowProcW.argtypes = [ctypes.c_void_p, w.HWND, w.UINT, w.WPARAM, w.LPARAM]
user32.CallWindowProcW.restype = ctypes.c_ssize_t
user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = w.HWND
user32.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
user32.GetWindowThreadProcessId.restype = w.DWORD


def app_is_foreground() -> bool:
    """True when the foreground window belongs to this process.

    Popups (dropdowns, the pet/chat menus) are unmanaged Toplevels, so no Tk
    binding fires when the user clicks the desktop or another application.
    Polling the Win32 foreground window is the only reliable way to notice.
    """
    try:
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return False
        pid = w.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return int(pid.value) == os.getpid()
    except Exception:
        return True

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

WM_NCHITTEST = 0x0084
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_MOUSEMOVE = 0x0200
WM_RBUTTONUP = 0x0205
WM_MOUSELEAVE = 0x02A3
WM_DISPLAYCHANGE = 0x007E
WM_APP = 0x8000
WM_TRAY = WM_APP + 1

HTTRANSPARENT = -1
HTCLIENT = 1

WS_POPUP = 0x80000000
WS_OVERLAPPEDWINDOW = 0x00CF0000
WS_EX_LAYERED = 0x00080000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
WS_EX_NOACTIVATE = 0x08000000

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SWP_NOOWNERZORDER = 0x0200

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
ULW_ALPHA = 0x02
AC_SRC_ALPHA = 0x01
DIB_RGB_COLORS = 0
BI_RGB = 0

SM_CXSCREEN = 0
SM_CYSCREEN = 1
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79
SM_CXSMICON = 49
SM_CYSMICON = 50
SPI_GETWORKAREA = 0x0030
LOGPIXELSX = 88

NIM_ADD = 0
NIM_MODIFY = 1
NIM_DELETE = 2
NIF_MESSAGE = 0x01
NIF_ICON = 0x02
NIF_TIP = 0x04
NIF_INFO = 0x10
NIF_STATE = 0x08
NIS_HIDDEN = 0x01
NIM_SETVERSION = 4
NOTIFYICON_VERSION_4 = 4
NIIF_INFO = 0x01
NIIF_RESPECT_QUIET_TIME = 0x80
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010
IDI_APPLICATION = 32512
IDC_ARROW = 32512

TPM_RIGHTBUTTON = 0x0002
TPM_RETURNCMD = 0x0100
MF_STRING = 0x0000
MF_POPUP = 0x0010
MF_SEPARATOR = 0x0800
MF_CHECKED = 0x0008

TME_LEAVE = 0x00000002


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", w.UINT),
        ("style", w.UINT),
        ("lpfnWndProc", ctypes.c_void_p),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", w.HINSTANCE),
        ("hIcon", w.HICON),
        ("hCursor", w.HANDLE),
        ("hbrBackground", w.HBRUSH),
        ("lpszMenuName", w.LPCWSTR),
        ("lpszClassName", w.LPCWSTR),
        ("hIconSm", w.HICON),
    ]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", w.HWND),
        ("message", w.UINT),
        ("wParam", w.WPARAM),
        ("lParam", w.LPARAM),
        ("time", w.DWORD),
        ("pt", w.POINT),
        ("lPrivate", w.DWORD),
    ]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_ubyte),
        ("BlendFlags", ctypes.c_ubyte),
        ("SourceConstantAlpha", ctypes.c_ubyte),
        ("AlphaFormat", ctypes.c_ubyte),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", w.DWORD),
        ("biWidth", w.LONG),
        ("biHeight", w.LONG),
        ("biPlanes", w.WORD),
        ("biBitCount", w.WORD),
        ("biCompression", w.DWORD),
        ("biSizeImage", w.DWORD),
        ("biXPelsPerMeter", w.LONG),
        ("biYPelsPerMeter", w.LONG),
        ("biClrUsed", w.DWORD),
        ("biClrImportant", w.DWORD),
    ]


class RGBQUAD(ctypes.Structure):
    _fields_ = [("rgbBlue", ctypes.c_ubyte), ("rgbGreen", ctypes.c_ubyte),
                ("rgbRed", ctypes.c_ubyte), ("rgbReserved", ctypes.c_ubyte)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", RGBQUAD * 1)]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", w.DWORD),
        ("hWnd", w.HWND),
        ("uID", w.UINT),
        ("uFlags", w.UINT),
        ("uCallbackMessage", w.UINT),
        ("hIcon", w.HICON),
        ("szTip", w.WCHAR * 128),
        ("dwState", w.DWORD),
        ("dwStateMask", w.DWORD),
        ("szInfo", w.WCHAR * 256),
        ("uVersion", w.UINT),
        ("szInfoTitle", w.WCHAR * 64),
        ("dwInfoFlags", w.DWORD),
        ("guidItem", ctypes.c_byte * 16),
        ("hBalloonIcon", w.HICON),
    ]


class TRACKMOUSEEVENT(ctypes.Structure):
    _fields_ = [
        ("cbSize", w.DWORD),
        ("dwFlags", w.DWORD),
        ("hwndTrack", w.HWND),
        ("dwHoverTime", w.DWORD),
    ]


class RECT(ctypes.Structure):
    _fields_ = [("left", w.LONG), ("top", w.LONG), ("right", w.LONG), ("bottom", w.LONG)]


def _declare() -> None:
    user32.DefWindowProcW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    user32.DefWindowProcW.restype = LRESULT
    user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
    user32.RegisterClassExW.restype = w.ATOM
    user32.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int,
                                       ctypes.c_int, ctypes.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
    user32.CreateWindowExW.restype = w.HWND
    user32.UpdateLayeredWindow.argtypes = [w.HWND, w.HDC, ctypes.POINTER(w.POINT), ctypes.POINTER(w.SIZE),
                                           w.HDC, ctypes.POINTER(w.POINT), w.COLORREF,
                                           ctypes.POINTER(BLENDFUNCTION), w.DWORD]
    user32.UpdateLayeredWindow.restype = w.BOOL
    user32.GetDC.argtypes = [w.HWND]
    user32.GetDC.restype = w.HDC
    user32.ReleaseDC.argtypes = [w.HWND, w.HDC]
    user32.SetWindowPos.argtypes = [w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.UINT]
    user32.SetWindowPos.restype = w.BOOL
    user32.SetWindowDisplayAffinity.argtypes = [w.HWND, w.DWORD]
    user32.SetWindowDisplayAffinity.restype = w.BOOL
    user32.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
    user32.SetCapture.argtypes = [w.HWND]
    user32.GetCursorPos.argtypes = [ctypes.POINTER(w.POINT)]
    user32.ScreenToClient.argtypes = [w.HWND, ctypes.POINTER(w.POINT)]
    user32.TrackMouseEvent.argtypes = [ctypes.POINTER(TRACKMOUSEEVENT)]
    user32.CreatePopupMenu.restype = w.HMENU
    user32.AppendMenuW.argtypes = [w.HMENU, w.UINT, w.WPARAM, w.LPCWSTR]
    user32.AppendMenuW.restype = w.BOOL
    user32.TrackPopupMenu.argtypes = [w.HMENU, w.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.HWND, w.LPVOID]
    user32.TrackPopupMenu.restype = w.UINT
    user32.DestroyMenu.argtypes = [w.HMENU]
    user32.SetForegroundWindow.argtypes = [w.HWND]
    user32.LoadImageW.argtypes = [w.HINSTANCE, w.LPCWSTR, w.UINT, ctypes.c_int, ctypes.c_int, w.UINT]
    user32.LoadImageW.restype = w.HANDLE
    user32.LoadIconW.argtypes = [w.HINSTANCE, w.LPCWSTR]
    user32.LoadIconW.restype = w.HICON
    user32.LoadCursorW.argtypes = [w.HINSTANCE, w.LPCWSTR]
    user32.LoadCursorW.restype = w.HANDLE
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetSystemMetrics.restype = ctypes.c_int
    user32.GetWindowLongPtrW.argtypes = [w.HWND, ctypes.c_int]
    user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.SetWindowLongPtrW.argtypes = [w.HWND, ctypes.c_int, ctypes.c_ssize_t]
    user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.GetAncestor.argtypes = [w.HWND, w.UINT]
    user32.GetAncestor.restype = w.HWND
    user32.GetForegroundWindow.restype = w.HWND
    user32.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
    user32.GetWindowThreadProcessId.restype = w.DWORD
    user32.BringWindowToTop.argtypes = [w.HWND]
    user32.BringWindowToTop.restype = w.BOOL
    user32.AttachThreadInput.argtypes = [w.DWORD, w.DWORD, w.BOOL]
    user32.AttachThreadInput.restype = w.BOOL
    kernel32.GetCurrentThreadId.restype = w.DWORD
    user32.SystemParametersInfoW.argtypes = [w.UINT, w.UINT, w.LPVOID, w.UINT]
    user32.SystemParametersInfoW.restype = w.BOOL
    user32.PeekMessageW.argtypes = [ctypes.POINTER(MSG), w.HWND, w.UINT, w.UINT, w.UINT]
    user32.PeekMessageW.restype = w.BOOL
    user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
    user32.DispatchMessageW.restype = LRESULT
    user32.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    user32.DestroyWindow.argtypes = [w.HWND]

    gdi32.CreateCompatibleDC.argtypes = [w.HDC]
    gdi32.CreateCompatibleDC.restype = w.HDC
    gdi32.CreateDIBSection.argtypes = [w.HDC, ctypes.POINTER(BITMAPINFO), w.UINT,
                                       ctypes.POINTER(ctypes.c_void_p), w.HANDLE, w.DWORD]
    gdi32.CreateDIBSection.restype = w.HBITMAP
    gdi32.SelectObject.argtypes = [w.HDC, w.HGDIOBJ]
    gdi32.SelectObject.restype = w.HGDIOBJ
    gdi32.DeleteObject.argtypes = [w.HGDIOBJ]
    gdi32.DeleteObject.restype = w.BOOL
    gdi32.DeleteDC.argtypes = [w.HDC]
    gdi32.DeleteDC.restype = w.BOOL
    gdi32.GetDeviceCaps.argtypes = [w.HDC, ctypes.c_int]
    gdi32.GetDeviceCaps.restype = ctypes.c_int

    shell32.Shell_NotifyIconW.argtypes = [w.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
    shell32.Shell_NotifyIconW.restype = w.BOOL

    kernel32.CreateMutexW.argtypes = [w.LPVOID, w.BOOL, w.LPCWSTR]
    kernel32.CreateMutexW.restype = w.HANDLE
    kernel32.GetModuleHandleW.argtypes = [w.LPCWSTR]
    kernel32.GetModuleHandleW.restype = w.HMODULE


_declare()


def set_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        return
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass


def dpi_scale() -> float:
    try:
        hdc = user32.GetDC(None)
        dpi = gdi32.GetDeviceCaps(hdc, LOGPIXELSX)
        user32.ReleaseDC(None, hdc)
        return max(1.0, min(2.0, dpi / 96.0))
    except Exception:
        return 1.0


def get_cursor_pos() -> tuple[int, int]:
    pt = w.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def virtual_screen() -> tuple[int, int, int, int]:
    return (user32.GetSystemMetrics(SM_XVIRTUALSCREEN), user32.GetSystemMetrics(SM_YVIRTUALSCREEN),
            user32.GetSystemMetrics(SM_CXVIRTUALSCREEN), user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))


def work_area() -> tuple[int, int, int, int]:
    r = RECT()
    user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(r), 0)
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def _startup_fallback_path() -> Path | None:
    appdata = os.environ.get("APPDATA", "").strip()
    if not appdata:
        return None
    folder = Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    return folder / "BlueFishPet.cmd"


def is_autostart_enabled(app_id: str = "BlueFishPet") -> bool:
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Run")
        try:
            winreg.QueryValueEx(key, app_id)
            return True
        finally:
            key.Close()
    except OSError:
        pass
    fallback = _startup_fallback_path()
    return bool(fallback and fallback.is_file())


def autostart_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --autostart'
    base = Path(__file__).resolve().parents[1]
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    exe = pythonw if pythonw.exists() else Path(sys.executable)
    return f'"{exe}" "{base / "main.py"}" --autostart'


def set_autostart(enabled: bool, app_id: str = "BlueFishPet") -> bool:
    fallback = _startup_fallback_path()
    registry_ok = False
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Run",
                             0, winreg.KEY_SET_VALUE)
        try:
            if enabled:
                winreg.SetValueEx(key, app_id, 0, winreg.REG_SZ, autostart_command())
                registry_ok = True
            else:
                try:
                    winreg.DeleteValue(key, app_id)
                except FileNotFoundError:
                    pass
                registry_ok = True
        finally:
            key.Close()
    except OSError:
        registry_ok = False

    if enabled:
        if registry_ok:
            try:
                if fallback and fallback.exists():
                    fallback.unlink()
            except OSError:
                pass
            return True
        # Registry may be locked down by policy; a Startup-folder command is
        # the user-level fallback and works without administrator rights.
        if fallback is None:
            return False
        try:
            fallback.parent.mkdir(parents=True, exist_ok=True)
            body = "@echo off\nstart \"\" " + autostart_command() + "\n"
            try:
                fallback.write_text(body, encoding="mbcs")
            except (LookupError, UnicodeEncodeError):
                fallback.write_text(body, encoding="utf-8")
            return fallback.is_file()
        except OSError:
            return False

    try:
        if fallback and fallback.exists():
            fallback.unlink()
    except OSError:
        pass
    return True


def single_instance(name: str = "BlueFishPet.SingleInstance") -> bool:
    mutex = kernel32.CreateMutexW(None, False, name)
    if not mutex:
        return False
    return ctypes.get_last_error() != 183


_WINDOWS: dict[int, "LayeredWindow"] = {}
_CLASS_READY = False
_GLOBAL_PROC = None


def _global_wndproc(hwnd, msg, wparam, lparam):
    inst = _WINDOWS.get(hwnd)
    if inst is not None:
        try:
            return inst._dispatch(hwnd, msg, wparam, lparam)
        except Exception:
            import traceback
            traceback.print_exc()
    return user32.DefWindowProcW(hwnd, msg, wparam, lparam)


def _ensure_class() -> None:
    global _CLASS_READY, _GLOBAL_PROC
    if _CLASS_READY:
        return
    _GLOBAL_PROC = WNDPROC(_global_wndproc)
    wc = WNDCLASSEXW()
    wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
    wc.style = 0x0008  # CS_DBLCLKS
    wc.lpfnWndProc = ctypes.cast(_GLOBAL_PROC, ctypes.c_void_p)
    wc.hInstance = kernel32.GetModuleHandleW(None)
    wc.hCursor = user32.LoadCursorW(None, ctypes.cast(ctypes.c_void_p(IDC_ARROW), w.LPCWSTR))
    wc.lpszClassName = "BlueFishPetLayeredWindow"
    if not user32.RegisterClassExW(ctypes.byref(wc)):
        err = ctypes.get_last_error()
        if err not in (1410, 0):
            raise OSError(f"RegisterClassExW failed: {err}")
    _CLASS_READY = True


class TrayIcon:
    """Tk-owned notification-area icon.

    PyInstaller windowed builds can fail Shell_NotifyIcon on a freshly-created
    native hidden window in some Explorer states.  A Tk top-level is a normal
    shell window, so use it as the icon owner and subclass its WndProc.
    """

    def __init__(self, tk_parent, icon: Path | None, tooltip: str,
                 on_event: Callable[[str], None] | None = None):
        import tkinter as tk

        self._tk = tk.Toplevel(tk_parent)
        self._tk.withdraw()
        self._tk.overrideredirect(True)
        self._tk.geometry("1x1+-32000+-32000")
        try:
            self._tk.attributes("-alpha", 0.0)
        except Exception:
            pass
        self._tk.update_idletasks()
        child = self._tk.winfo_id()
        self.hwnd = user32.GetAncestor(child, 2) or child  # GA_ROOT
        if not self.hwnd:
            raise OSError(f"Tk tray owner failed: {child}")
        self.icon = icon
        self.tooltip = tooltip
        self.on_event = on_event
        self._tray_icon = None
        self._nid: NOTIFYICONDATAW | None = None
        self._proc = WNDPROC(self._tray_wndproc)
        self._old_proc = user32.SetWindowLongPtrW(
            self.hwnd, -4, ctypes.cast(self._proc, ctypes.c_void_p))
        self._register()

    def _tray_wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_TRAY:
            evt = lparam & 0xFFFF
            if self.on_event:
                if evt in (0x0205, 0x007B):
                    self.on_event("menu")
                elif evt == 0x0203:
                    self.on_event("double")
            return 0
        if self._old_proc:
            return user32.CallWindowProcW(self._old_proc, hwnd, msg, wparam, lparam)
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _register(self) -> None:
        hicon = None
        if self.icon and Path(self.icon).exists():
            hicon = user32.LoadImageW(None, str(self.icon), IMAGE_ICON,
                                      user32.GetSystemMetrics(SM_CXSMICON),
                                      user32.GetSystemMetrics(SM_CYSMICON),
                                      LR_LOADFROMFILE)
        if not hicon:
            hicon = user32.LoadIconW(None, ctypes.cast(ctypes.c_void_p(IDI_APPLICATION), w.LPCWSTR))
        self._tray_icon = hicon
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self.hwnd
        nid.uID = (os.getpid() ^ int(time.time())) & 0xFFFF or 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAY
        nid.hIcon = hicon
        nid.szTip = self.tooltip[:127]
        ctypes.windll.kernel32.SetLastError(0)
        added = shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))
        print(f"[tray] tk NIM_ADD={added} hwnd={self.hwnd} uID={nid.uID}", flush=True)
        if added:
            self._nid = nid

    def ensure_icon(self) -> None:
        if not self.hwnd:
            return
        if not self._nid:
            self._register()

    def balloon(self, title: str, text: str) -> None:
        if not self._nid:
            return
        nid = NOTIFYICONDATAW()
        ctypes.memmove(ctypes.byref(nid), ctypes.byref(self._nid), ctypes.sizeof(nid))
        nid.uFlags = NIF_INFO
        nid.szInfoTitle = title[:63]
        nid.szInfo = text[:255]
        nid.dwInfoFlags = NIIF_INFO | NIIF_RESPECT_QUIET_TIME
        shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def close(self) -> None:
        if self._nid:
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._nid))
            self._nid = None
        try:
            if self.hwnd and self._old_proc:
                user32.SetWindowLongPtrW(self.hwnd, -4,
                                        ctypes.cast(self._old_proc, ctypes.c_void_p))
                self.hwnd = 0
        except Exception:
            pass
        try:
            self._tk.destroy()
        except Exception:
            pass


class LayeredWindow:
    def __init__(self, width: int, height: int, x: int, y: int,
                 icon: Path | None = None, tooltip: str = "大肥鱼 · 蓝发鱼娘"):
        _ensure_class()
        self.width = int(width)
        self.height = int(height)
        self.x = int(x)
        self.y = int(y)
        self.hwnd = 0
        self.on_hit: Callable[[int, int], bool] | None = None
        self.on_mouse: Callable[[str, int, int], None] | None = None
        self.on_menu: Callable[[int, int], None] | None = None
        self.on_tray: Callable[[str], None] | None = None
        self._tracking = False
        self._dib = None
        self._memdc = None
        self._old_bmp = None
        self._bits = ctypes.c_void_p()
        self._screen_dc = user32.GetDC(None)
        self._blend = BLENDFUNCTION(0, 0, 255, AC_SRC_ALPHA)
        self._tray_icon = None
        self._nid: NOTIFYICONDATAW | None = None
        self.icon = icon
        self.tooltip = tooltip
        self._create()

    # ------------------------------------------------------------- creation
    def _create(self) -> None:
        ex = WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_TOPMOST | WS_EX_NOACTIVATE
        self.hwnd = user32.CreateWindowExW(ex, "BlueFishPetLayeredWindow", "大肥鱼", WS_POPUP,
                                           self.x, self.y, self.width, self.height,
                                           None, None, kernel32.GetModuleHandleW(None), None)
        if not self.hwnd:
            raise OSError(f"CreateWindowExW failed: {ctypes.get_last_error()}")
        _WINDOWS[self.hwnd] = self
        self._build_dib(self.width, self.height)
        user32.ShowWindow(self.hwnd, 4)  # SW_SHOWNOACTIVATE

    def _build_dib(self, width: int, height: int) -> None:
        if self._dib:
            try:
                gdi32.SelectObject(self._memdc, self._old_bmp)
                gdi32.DeleteObject(self._dib)
                gdi32.DeleteDC(self._memdc)
            except Exception:
                pass
            self._dib = None
        self._memdc = gdi32.CreateCompatibleDC(self._screen_dc)
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = width
        bmi.bmiHeader.biHeight = -height
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = BI_RGB
        bmi.bmiHeader.biSizeImage = width * height * 4
        bits = ctypes.c_void_p()
        self._dib = gdi32.CreateDIBSection(self._memdc, ctypes.byref(bmi), DIB_RGB_COLORS,
                                           ctypes.byref(bits), None, 0)
        if not self._dib:
            raise OSError(f"CreateDIBSection failed: {ctypes.get_last_error()}")
        self._old_bmp = gdi32.SelectObject(self._memdc, self._dib)
        self._bits = bits
        self.width, self.height = width, height

    def _register_tray(self) -> None:
        hicon = None
        if self.icon and Path(self.icon).exists():
            hicon = user32.LoadImageW(None, str(self.icon), IMAGE_ICON,
                                      user32.GetSystemMetrics(SM_CXSMICON),
                                      user32.GetSystemMetrics(SM_CYSMICON),
                                      LR_LOADFROMFILE)
        if not hicon:
            hicon = user32.LoadIconW(None, ctypes.cast(ctypes.c_void_p(IDI_APPLICATION), w.LPCWSTR))
        self._tray_icon = hicon
        print(f"[tray] register hwnd={self.hwnd} icon={self.icon} exists={Path(self.icon).exists() if self.icon else False} hicon={hicon}", flush=True)
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self.hwnd
        nid.uID = (os.getpid() ^ int(time.time())) & 0xFFFF or 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAY
        nid.hIcon = hicon
        nid.szTip = self.tooltip[:127]
        ctypes.windll.kernel32.SetLastError(0)
        added = shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))
        err = ctypes.windll.kernel32.GetLastError()
        print(f"[tray] NIM_ADD={added} err={err} uID={nid.uID} tip={nid.szTip!r}", flush=True)
        if added:
            self._nid = nid
            # Keep the owner as a normal visible tool window off-screen. A fully
            # hidden owner can make Explorer drop the icon when its tooltip is
            # queried (the icon then disappears on mouse-over).
            user32.ShowWindow(self.hwnd, 4)  # SW_SHOWNOACTIVATE
            user32.SetWindowPos(self.hwnd, 0, -32000, -32000, 200, 100,
                                0x0001 | 0x0002 | 0x0010 | 0x0020)  # NOSIZE|NOMOVE|NOACTIVATE|FRAMECHANGED

    def balloon(self, title: str, text: str) -> None:
        if not self._nid:
            return
        nid = NOTIFYICONDATAW()
        ctypes.memmove(ctypes.byref(nid), ctypes.byref(self._nid), ctypes.sizeof(nid))
        nid.uFlags = NIF_INFO
        nid.szInfoTitle = title[:63]
        nid.szInfo = text[:255]
        nid.dwInfoFlags = NIIF_INFO | NIIF_RESPECT_QUIET_TIME
        shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    # ---------------------------------------------------------------- window
    def present(self, bitmap) -> None:
        if bitmap.width != self.width or bitmap.height != self.height:
            self._build_dib(bitmap.width, bitmap.height)
            user32.SetWindowPos(self.hwnd, HWND_TOPMOST, self.x, self.y,
                                self.width, self.height, SWP_NOACTIVATE)
        ctypes.memmove(self._bits.value, bitmap.bgra, len(bitmap.bgra))
        src = w.POINT(0, 0)
        size = w.SIZE(self.width, self.height)
        dst = w.POINT(self.x, self.y)
        user32.UpdateLayeredWindow(self.hwnd, self._screen_dc, ctypes.byref(dst),
                                   ctypes.byref(size), self._memdc, ctypes.byref(src),
                                   0, ctypes.byref(self._blend), ULW_ALPHA)

    def move(self, x: int, y: int) -> None:
        x, y = int(x), int(y)
        if x == self.x and y == self.y:
            return
        self.x, self.y = x, y
        user32.SetWindowPos(self.hwnd, HWND_TOPMOST, x, y, 0, 0,
                            SWP_NOSIZE | SWP_NOACTIVATE)

    def set_topmost(self, topmost: bool) -> None:
        user32.SetWindowPos(self.hwnd, HWND_TOPMOST if topmost else HWND_NOTOPMOST,
                            self.x, self.y, 0, 0,
                            SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER)

    def set_capture_hidden(self, hidden: bool) -> bool:
        """Exclude the pet from screen capture on Windows 10 2004+.

        SetWindowDisplayAffinity rejects layered windows. Temporarily clear
        WS_EX_LAYERED, apply affinity, then restore the style; the affinity
        remains attached to the HWND.
        """
        if not self.hwnd:
            return False
        old_style = 0
        layered = False
        try:
            old_style = int(user32.GetWindowLongPtrW(self.hwnd, GWL_EXSTYLE) or 0)
            layered = bool(old_style & WS_EX_LAYERED)
            if layered:
                user32.SetWindowLongPtrW(self.hwnd, GWL_EXSTYLE,
                                         old_style & ~WS_EX_LAYERED)
            ok = bool(user32.SetWindowDisplayAffinity(
                self.hwnd, 0x11 if hidden else 0))
            if not ok and hidden:
                # Older capture paths support WDA_MONITOR (black in captures).
                ok = bool(user32.SetWindowDisplayAffinity(self.hwnd, 0x01))
            return ok
        except Exception:
            return False
        finally:
            if layered and old_style:
                try:
                    user32.SetWindowLongPtrW(self.hwnd, GWL_EXSTYLE, old_style)
                except Exception:
                    pass

    def show(self) -> None:
        user32.ShowWindow(self.hwnd, 4)
        user32.SetWindowPos(self.hwnd, HWND_TOPMOST, self.x, self.y, self.width, self.height,
                            SWP_NOACTIVATE | SWP_SHOWWINDOW)

    def hide(self) -> None:
        user32.ShowWindow(self.hwnd, 0)

    def close(self) -> None:
        if self._nid:
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._nid))
            self._nid = None
        if self.hwnd:
            _WINDOWS.pop(self.hwnd, None)
            user32.DestroyWindow(self.hwnd)
            self.hwnd = 0
        if self._dib:
            try:
                gdi32.SelectObject(self._memdc, self._old_bmp)
                gdi32.DeleteObject(self._dib)
                gdi32.DeleteDC(self._memdc)
            except Exception:
                pass
            self._dib = None
        if self._screen_dc:
            user32.ReleaseDC(None, self._screen_dc)
            self._screen_dc = None

    # --------------------------------------------------------------- messages
    def _dispatch(self, hwnd, msg, wparam, lparam):
        if msg == WM_NCHITTEST:
            x = ctypes.c_short(lparam & 0xFFFF).value
            y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
            pt = w.POINT(x, y)
            user32.ScreenToClient(hwnd, ctypes.byref(pt))
            hit = True
            if self.on_hit is not None:
                try:
                    hit = bool(self.on_hit(pt.x, pt.y))
                except Exception:
                    hit = True
            return HTCLIENT if hit else HTTRANSPARENT
        if msg == WM_LBUTTONDOWN:
            user32.SetCapture(hwnd)
            if self.on_mouse:
                x, y = get_cursor_pos()
                self.on_mouse("down", x, y)
            return 0
        if msg == WM_MOUSEMOVE:
            if not self._tracking:
                tme = TRACKMOUSEEVENT(ctypes.sizeof(TRACKMOUSEEVENT), TME_LEAVE, hwnd, 0)
                user32.TrackMouseEvent(ctypes.byref(tme))
                self._tracking = True
            if self.on_mouse:
                x, y = get_cursor_pos()
                self.on_mouse("move", x, y)
            return 0
        if msg == WM_LBUTTONUP:
            user32.ReleaseCapture()
            if self.on_mouse:
                x, y = get_cursor_pos()
                self.on_mouse("up", x, y)
            return 0
        if msg == WM_RBUTTONUP:
            if self.on_menu:
                x, y = get_cursor_pos()
                self.on_menu(x, y)
            return 0
        if msg == WM_MOUSELEAVE:
            self._tracking = False
            if self.on_mouse:
                self.on_mouse("leave", 0, 0)
            return 0
        if msg == WM_TRAY:
            evt = lparam & 0xFFFF
            if self.on_tray:
                if evt in (0x0205, 0x007B):
                    self.on_tray("menu")
                elif evt == 0x0203:
                    self.on_tray("double")
            return 0
        if msg == WM_DISPLAYCHANGE:
            if self.on_tray:
                self.on_tray("display")
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)


def force_foreground(tk_hwnd: int) -> None:
    """Best-effort foreground activation for a Tk toplevel under Windows' lock."""
    try:
        hwnd = user32.GetAncestor(tk_hwnd, 2) or tk_hwnd
        fg = user32.GetForegroundWindow()
        tid_fg = user32.GetWindowThreadProcessId(fg, None)
        tid_me = kernel32.GetCurrentThreadId()
        attached = False
        if tid_fg and tid_fg != tid_me:
            attached = bool(user32.AttachThreadInput(tid_me, tid_fg, True))
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        if attached:
            user32.AttachThreadInput(tid_me, tid_fg, False)
    except Exception:
        pass


def apply_dark_titlebar(tk_hwnd: int) -> None:
    """Ask DWM for a dark title bar / rounded corners on a Tk toplevel."""
    try:
        hwnd = user32.GetAncestor(tk_hwnd, 2) or tk_hwnd  # GA_ROOT
        dwmapi = ctypes.WinDLL("dwmapi")
        value = ctypes.c_int(1)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new/old)
            if dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)) == 0:
                break
        pref = ctypes.c_int(2)  # DWMWCP_ROUND
        try:
            dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
        except Exception:
            pass
    except Exception:
        pass


def apply_light_titlebar(tk_hwnd: int) -> None:
    """Ask DWM for a light title bar that matches the design system.

    v2.0 的所有窗口都使用设计稿的浅色体系，因此不再强制深色标题栏；
    在 Windows 11 上还会把标题栏颜色设为设计稿的 ``--bg``，让原生窗口
    边缘和窗口内容连成一体（Windows 10 上相关属性会被系统忽略，无副作用）。
    """
    try:
        hwnd = user32.GetAncestor(tk_hwnd, 2) or tk_hwnd  # GA_ROOT
        dwmapi = ctypes.WinDLL("dwmapi")
        dark = ctypes.c_int(0)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new/old)
            if dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(dark),
                                            ctypes.sizeof(dark)) == 0:
                break
        try:
            from .theme_light import LightTheme
            light = LightTheme()

            def colorref(value: str) -> int:
                text = str(value or "").lstrip("#")
                if len(text) != 6:
                    return 0
                r, g, b = int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
                return (b << 16) | (g << 8) | r

            # DWMWA_BORDER_COLOR=34, CAPTION_COLOR=35, TEXT_COLOR=36
            for attr, color in ((34, light.BORDER),
                                (35, light.BG),
                                (36, light.TEXT)):
                value = ctypes.c_int(colorref(color))
                try:
                    dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(value),
                                                 ctypes.sizeof(value))
                except Exception:
                    pass
        except Exception:
            pass
        pref = ctypes.c_int(2)  # DWMWCP_ROUND
        try:
            dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
        except Exception:
            pass
    except Exception:
        pass


def popup_menu(hwnd: int, items: list, x: int, y: int) -> int:
    """items: (id,label,checked[,children]); use (0,'-',None) separators."""
    menu = user32.CreatePopupMenu()
    submenus: list = []

    def append(target, entries) -> None:
        for entry in entries:
            item_id, label, checked = entry[0], entry[1], entry[2]
            children = entry[3] if len(entry) > 3 else None
            if item_id == 0 and label == "-":
                user32.AppendMenuW(target, MF_SEPARATOR, 0, None)
            elif children:
                sub = user32.CreatePopupMenu()
                submenus.append(sub)
                append(sub, children)
                user32.AppendMenuW(target, MF_POPUP | MF_STRING, sub, label)
            else:
                flags = MF_STRING | (MF_CHECKED if checked else 0)
                user32.AppendMenuW(target, flags, item_id, label)

    try:
        append(menu, items)
        user32.SetForegroundWindow(hwnd)
        cmd = user32.TrackPopupMenu(menu, TPM_RETURNCMD | TPM_RIGHTBUTTON, x, y, 0, hwnd, None)
        user32.PostMessageW(hwnd, 0, 0, 0)
        return int(cmd)
    finally:
        for sub in reversed(submenus):
            try:
                user32.DestroyMenu(sub)
            except Exception:
                pass
        user32.DestroyMenu(menu)


def pump_messages(hwnd: int | None = None, max_msgs: int = 200) -> None:
    msg = MSG()
    PM_REMOVE = 0x0001
    count = 0
    while count < max_msgs and user32.PeekMessageW(ctypes.byref(msg), hwnd, 0, 0, PM_REMOVE):
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))
        count += 1
