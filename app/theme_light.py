"""Light palette + design tokens shared by every PC window.

v2.0 起，PC 端所有窗口统一使用设计稿（design/UI/tokens.css）
的浅色设计体系。``app.theme`` 仍然只服务桌宠本体（深色气泡/托盘），
所有 Tk 窗口（设置、聊天、微信回复、小游戏、右键菜单、弹窗）都从这里
取色，保证「一套设计稿、一套 token、一套组件」。

约定：
- 新增颜色必须先在 ``tokens.css`` 找到对应语义，再在这里加 token；
  不要在窗口代码里写死十六进制颜色。
- 组件（按钮/开关/滑杆/输入框/卡片/弹窗）统一使用 ``app/ui_kit.py``，
  它只读取这里的 token。
"""
from __future__ import annotations

from . import theme as _dark_theme


class LightTheme:
    # ---- 基础色（tokens.css: :root） --------------------------------
    BG = "#F5F7FB"            # --bg
    BG_SOFT = "#EDF2F9"       # --bg-elevated
    PANEL = "#FFFFFF"         # --card
    PANEL_2 = "#F8FAFD"       # --card-soft
    BORDER = "#E2E8F0"        # --line
    LINE_STRONG = "#CBD5E1"   # --line-strong
    TEXT = "#0F172A"          # --text
    MUTED = "#55657D"         # --muted

    # ---- 主色 / 语义色 -------------------------------------------
    ACCENT = "#2457F5"        # --primary（主按钮、选中、链接）
    ACCENT_DEEP = "#1D46C8"   # 主色按下/深一级
    ACCENT_SOFT = "#EDF2FF"   # --primary-soft
    ACCENT_2 = "#0F8F8E"      # --accent（次要强调/继续）
    ACCENT_2_SOFT = "#E7F6F4"  # --accent-soft
    ON_ACCENT = "#FFFFFF"     # --primary-ink
    DANGER = "#D64545"        # --danger
    DANGER_SOFT = "#FEF2F2"   # --danger-soft
    WARNING = "#B7791F"       # --warning
    WARNING_SOFT = "#Fdf3e3"  # 警告浅底（设计稿 note 同款）
    SUCCESS = "#16876B"       # --success
    SUCCESS_SOFT = "#E3F4EE"  # 成功浅底
    MOOD = "#F5A623"          # 心情条专用橙（设计稿 f62af2e）
    MOOD_SOFT = "#FEF5E7"

    # ---- 气泡与聊天 ----------------------------------------------
    PET_BUBBLE = "#FFFFFF"
    PET_BUBBLE_BORDER = "#2457F5"
    PET_BUBBLE_TEXT = "#162C54"
    USER_BUBBLE = "#2457F5"
    USER_BUBBLE_BORDER = "#1D46C8"
    USER_BUBBLE_TEXT = "#FFFFFF"
    CHAT_BUBBLE_SOFT = "#F8FAFD"

    # ---- 控件状态 -------------------------------------------------
    NAV_SELECTED = "#EDF2FF"
    NAV_HOVER = "#F5F8FF"
    MENU_HOVER = "#EDF2FF"
    TRACK = "#E2E8F0"
    KNOB = "#FFFFFF"
    SWITCH_OFF = "#CBD5E1"
    CHECK_BORDER = "#CBD5E1"
    HOVER_SOFT = "#F1F5FD"
    PRESSED_SOFT = "#E7EEFB"

    # ---- 窗口 / 遮罩 ---------------------------------------------
    SIDEBAR_BG = "#FFFFFF"
    SIDEBAR_TITLE = "#0F172A"
    PAGE_TITLE = "#0F172A"
    CARD_BORDER = "#E2E8F0"
    HEADER_BG = "#FFFFFF"
    TOAST_BG = "#0F172A"
    TOAST_TEXT = "#FFFFFF"
    OVERLAY_MASK = "#0B1220"
    OVERLAY_TEXT = "#FFFFFF"

    # ---- 字体 -----------------------------------------------------
    FONT_FAMILY = "Microsoft YaHei UI"
    # Tk 的 font family 不支持 CSS 字体栈，写列表会回落到宋体；
    # Windows 自带 Consolas，用它作为等宽数字/提示字体。
    MONO_FAMILY = "Consolas"

    # ---- 版式（单位：Tk point，对应设计稿 px 层级） ----------------
    FONT_PAGE = 17       # 页面标题（设计 22px）
    FONT_H1 = 14         # 一级标题 / 卡片标题
    FONT_H2 = 11         # 二级标题 / 小标题
    FONT_TITLE = 10      # 区块标题
    FONT_BODY = 9        # 正文
    FONT_SMALL = 8       # 说明 / 次要
    FONT_TINY = 7        # 脚注 / 徽标

    # ---- 形状 / 间距（设计稿圆角；Tk 用 Canvas 绘制近似） ----------
    RADIUS = 8
    RADIUS_SM = 6
    RADIUS_LG = 16
    RADIUS_PILL = 999
    SPACE_XS = 4
    SPACE_SM = 6
    SPACE_MD = 10
    SPACE_LG = 14
    SPACE_XL = 18

    # ---- 兼容旧命名（v1.x 窗口仍在用） ----------------------------
    WARM = "#B7791F"

    font = staticmethod(_dark_theme.font)
    tkfont_new = staticmethod(_dark_theme.tkfont_new)
