"""Light palette shared by the settings, chat and pet-menu windows.

``app.theme`` stays the dark palette used by the pet itself (its bubble is
painted by the renderer).  Windows that use this palette simply shadow the
module name locally::

    from .theme_light import LightTheme
    theme = LightTheme()

after which every ``theme.PANEL`` / ``theme.TEXT`` reference in that module
resolves to the light value.  Keeping the tokens in one place means the
settings window, the chat window and the pet's right-click menu never drift
apart.
"""
from __future__ import annotations

from . import theme as _dark_theme


class LightTheme:
    BG = "#F6F8FC"
    BG_SOFT = "#F7F9FD"
    PANEL = "#FFFFFF"
    PANEL_2 = "#EDF3FC"
    BORDER = "#E2E9F3"
    TEXT = "#31405E"
    MUTED = "#708090"
    ACCENT = "#597CC8"
    ACCENT_DEEP = "#4A6BB5"
    WARM = "#E0A15A"
    DANGER = "#D9534F"
    PET_BUBBLE = "#FFFFFF"
    PET_BUBBLE_BORDER = "#E2E9F3"
    USER_BUBBLE = "#597CC8"
    USER_BUBBLE_BORDER = "#4C6FB8"
    FONT_FAMILY = "Microsoft YaHei UI"

    CARD_BORDER = "#E2E9F3"
    PAGE_TITLE = "#2A3853"
    SIDEBAR_BG = "#FFFFFF"
    SIDEBAR_TITLE = "#354C81"
    NAV_SELECTED = "#DCEAFF"
    NAV_HOVER = "#EDF3FC"
    MENU_HOVER = "#DCEAFF"
    TRACK = "#E2E9F3"
    KNOB = "#FFFFFF"
    SWITCH_OFF = "#A8B4C6"
    CHECK_BORDER = "#B7C3D6"

    # Full-screen scrim used by the screenshot region picker.
    OVERLAY_MASK = "#2A3853"
    OVERLAY_TEXT = "#FFFFFF"

    font = staticmethod(_dark_theme.font)
    tkfont_new = staticmethod(_dark_theme.tkfont_new)
