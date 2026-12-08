"""Always-visible pet button near the Windows notification area.

Windows 10 rejects Shell_NotifyIcon registrations from this packaged process
(NIM_ADD returns 0 even for a normal Tk owner), so the fallback is a tiny
topmost borderless button above the taskbar.  It cannot be removed by hovering
and gives the user a reliable double-click target to restore the pet.
"""
from __future__ import annotations

import tkinter as tk
from pathlib import Path

from PIL import Image, ImageTk

from .win32_api import virtual_screen, work_area


class FloatingTray:
    def __init__(self, root: tk.Tk, icon: Path, on_show,
                 position=None, on_move=None) -> None:
        self.root = root
        self.on_show = on_show
        self.on_move = on_move
        self._saved_pos = None
        if position:
            try:
                self._saved_pos = (int(position[0]), int(position[1]))
            except Exception:
                self._saved_pos = None
        self._drag_start = None
        self._drag_moved = False
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg="#010203")
        try:
            self.win.attributes("-transparentcolor", "#010203")
        except Exception:
            pass
        self.win.geometry("44x44+-32000+-32000")

        # Tk draws nearly-transparent RGBA pixels as opaque black instead of
        # blending them with the window background. Flatten the icon onto the
        # transparency-key color first, then make that key color transparent;
        # this keeps the original icon untouched and removes the black square.
        key_rgb = (1, 2, 3)  # #010203
        image = Image.open(icon).convert("RGBA").resize((36, 36), Image.LANCZOS)
        canvas = Image.new("RGB", (44, 44), key_rgb)
        canvas.paste(image, (4, 4), image)
        self.photo = ImageTk.PhotoImage(canvas)
        self.button = tk.Label(self.win, image=self.photo, bg="#010203",
                               bd=0, cursor="hand2")
        self.button.place(relx=0.5, rely=0.5, anchor="center")
        for widget in (self.button, self.win):
            widget.bind("<ButtonPress-1>", self._press, add="+")
            widget.bind("<B1-Motion>", self._motion, add="+")
            widget.bind("<ButtonRelease-1>", self._release, add="+")
            widget.bind("<Double-Button-1>", self._double, add="+")
        self.win.bind("<Enter>", self._enter)
        self.win.bind("<Leave>", self._leave)
        self.tip = None
        self._last_place = 0.0
        self.place()
        self.win.deiconify()
        self.win.lift()

    def _press(self, event):
        self._drag_start = (event.x_root, event.y_root,
                            self.win.winfo_x(), self.win.winfo_y())
        self._drag_moved = False
        return None

    def _motion(self, event):
        if self._drag_start is None:
            return None
        sx, sy, wx, wy = self._drag_start
        dx, dy = event.x_root - sx, event.y_root - sy
        if abs(dx) + abs(dy) <= 3:
            return None
        self._drag_moved = True
        self._hide_tip()
        self.win.geometry(f"44x44+{wx + dx}+{wy + dy}")
        return "break"

    def _release(self, event):
        if self._drag_start is None:
            return None
        moved = self._drag_moved
        self._drag_start = None
        self._drag_moved = False
        if not moved:
            return None
        x, y = self.win.winfo_x(), self.win.winfo_y()
        self._saved_pos = (x, y)
        if self.on_move:
            try:
                self.on_move(x, y)
            except Exception:
                pass
        return "break"

    def _hide_tip(self):
        if self.tip is not None:
            try:
                self.tip.destroy()
            except Exception:
                pass
            self.tip = None

    def _double(self, _event=None):
        try:
            self.on_show()
        except Exception:
            pass
        return "break"

    def _enter(self, _event=None):
        if self.tip is not None:
            return
        try:
            self.tip = tk.Toplevel(self.win)
            self.tip.overrideredirect(True)
            self.tip.attributes("-topmost", True)
            tk.Label(self.tip, text="大肥鱼 · 蓝发鱼娘\n双击显示宠物",
                     bg="#fffdf5", fg="#16345c", font=("Microsoft YaHei UI", 9),
                     padx=8, pady=4, justify="left").pack()
            self._place_tip()
        except Exception:
            self.tip = None

    def _leave(self, _event=None):
        if self.tip is not None:
            try:
                self.tip.destroy()
            except Exception:
                pass
            self.tip = None

    def _place_tip(self) -> None:
        if self.tip is None:
            return
        try:
            self.tip.update_idletasks()
            x = self.win.winfo_x() - 110
            y = self.win.winfo_y() - 48
            self.tip.geometry(f"+{max(0, x)}+{max(0, y)}")
        except Exception:
            pass

    def place(self) -> None:
        sx, sy, sw, sh = virtual_screen()
        wa = work_area()
        if self._saved_pos:
            x, y = self._saved_pos
            x = max(sx, min(int(x), sx + sw - 44))
            y = max(sy, min(int(y), sy + sh - 44))
        else:
            # Default: just above the taskbar in the notification corner.
            x = sx + sw - 56
            y = wa[1] + wa[3] - 46
        try:
            self.win.geometry(f"44x44+{x}+{y}")
            self.win.lift()
        except Exception:
            pass
        self._place_tip()

    def tick(self) -> None:
        try:
            self.win.lift()
            self.win.attributes("-topmost", True)
        except Exception:
            pass

    def poll(self) -> bool:
        return False

    def balloon(self, title: str, text: str) -> None:
        return

    def close(self) -> None:
        self._leave()
        try:
            self.win.destroy()
        except Exception:
            pass
