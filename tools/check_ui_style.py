"""Guard the v2.0 UI design system (see UI_STYLE.md / app/ui_kit.py).

新增界面时运行::

    python tools/check_ui_style.py

检查项：
1. 十六进制颜色只能出现在 app/theme.py、app/theme_light.py、app/ui_kit.py；
   透明色键等少量技术常量在 ALLOW_MARKERS 中显式豁免。
2. 窗口代码不得直接 ``tk.Button(...)`` 自造按钮（统一用 ui_kit.Button）。
3. 窗口代码不得散落 ``theme.font(...)``（统一用 ui_kit.font(role) / font_obj）；
   小游戏里的 Segoe UI Emoji 是图标字体例外。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app"

HEX_FILES = {"theme.py", "theme_light.py", "ui_kit.py"}
HEX_MARKERS = set()

TK_BUTTON_FILES = {"ui_kit.py"}
THEME_FONT_FILES = {"ui_kit.py", "theme.py", "theme_light.py"}
RAW_FONT_FILES = {"ui_kit.py"}
# 有系统标题栏的窗口必须通过 ui_kit.apply_window()/apply_light_titlebar() 统一浅色标题栏
TITLEBAR_FILES = ("ui_wechat.py", "mini_games.py")

HEX_RE = re.compile(r"#[0-9A-Fa-f]{6}\b")
RAW_FONT_RE = re.compile(r"font\s*=\s*\(")


def scan() -> list[str]:
    problems: list[str] = []
    for name in TITLEBAR_FILES:
        path = APP / name
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        # 自绘无边框标题栏（overrideredirect + 自绘 window-bar）视为合规。
        custom_chrome = "overrideredirect(True)" in text and "window-bar" in text
        if ("apply_window(" not in text and "apply_light_titlebar(" not in text
                and not custom_chrome):
            problems.append(f"{name}: 未调用 ui_kit.apply_window()/apply_light_titlebar() 统一标题栏")
    for path in sorted(APP.glob("*.py")):
        name = path.name
        for lineno, line in enumerate(
                path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            if HEX_RE.search(line) and name not in HEX_FILES:
                if not any(marker in line for marker in HEX_MARKERS):
                    problems.append(
                        f"{name}:{lineno}: 硬编码颜色，请改用 theme token / ui_kit "
                        f"→ {stripped[:90]}")
            if "tk.Button(" in line and name not in TK_BUTTON_FILES:
                problems.append(
                    f"{name}:{lineno}: 直接创建 tk.Button，请改用 ui_kit.Button "
                    f"→ {stripped[:90]}")
            if "theme.font(" in line and name not in THEME_FONT_FILES:
                problems.append(
                    f"{name}:{lineno}: 散落 theme.font()，请改用 ui_kit.font(role) "
                    f"→ {stripped[:90]}")
            if RAW_FONT_RE.search(line) and name not in RAW_FONT_FILES:
                if "Segoe UI Emoji" not in line:
                    problems.append(
                        f"{name}:{lineno}: 散落 font=(...) 元组，请改用 ui_kit.font(role) "
                        f"→ {stripped[:90]}")
    return problems


def main() -> int:
    problems = scan()
    if problems:
        print(f"UI style check FAILED: {len(problems)} problem(s)")
        for item in problems:
            print(" -", item)
        return 1
    print("UI style check OK: tokens/components are used consistently")
    return 0


if __name__ == "__main__":
    sys.exit(main())
