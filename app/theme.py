"""Shared visual theme for the Tkinter windows."""
from __future__ import annotations

import tkinter.font as tkfont

BG = "#0B1626"
BG_SOFT = "#0F1D30"
PANEL = "#122338"
PANEL_2 = "#16283F"
BORDER = "#23415F"
TEXT = "#E8F4FF"
MUTED = "#89A6C4"
ACCENT = "#4FC3F7"
ACCENT_DEEP = "#2E7BE0"
WARM = "#FFB86B"
DANGER = "#FF7A8A"
PET_BUBBLE = "#16283F"
PET_BUBBLE_BORDER = "#2A4A6B"
USER_BUBBLE = "#2E7BE0"
USER_BUBBLE_BORDER = "#4C93EA"

FONT_FAMILY = "Microsoft YaHei UI"


def font(size: int = 10, bold: bool = False) -> tuple:
    return (FONT_FAMILY, size, "bold") if bold else (FONT_FAMILY, size)


def tkfont_new(size: int = 10, bold: bool = False) -> tkfont.Font:
    return tkfont.Font(family=FONT_FAMILY, size=size, weight="bold" if bold else "normal")
