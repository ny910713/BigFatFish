#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 design/UI 抽取全部 PC 帧 → webui/，并剥掉设计稿里的演示壳。

两步自动化：
  1. 抽取：按依赖顺序运行 tools/build_webui_*.py，把 design/UI 的 PC 帧
     （settings-* / chat* / game-* / desktop / context-menu* / pet-bubble* /
     wechat-reply-*）以及由它们派生的 live 页面重新生成到 webui/。
  2. 去 demo：对 webui/*.html 应用固定规则，剥掉只在设计稿里存在的演示内容：
     - 舞台外壳：<header class="topbar">（品牌 + 主题切换按钮）、
       .desktop-note、.side-note
     - 主题切换：getElementById('themeBtn') 声明、click 监听、setTheme() 定义
     - 演示钩子：window.__setSvcState 赋值；window.__toastTimer → showToast._timer
     - 假提示：data-toast="…" 属性、[data-toast] 点击监听、.btn 兜底 toast 监听
     保留：开关 / 滑块 / 下拉 / 标签页 / 弹窗 / 页面切换 / 本地服务进度条等
     真实 UI 脚本，以及构建器注入的 DSH WebView2 bridge。

用法::

    python tools/extract_webui.py            # 全量：抽取 + 去 demo + 重建 manifest
    python tools/extract_webui.py --strip    # 只对现有 webui/ 去 demo
    python tools/extract_webui.py --check    # 只检查残留（不改文件）
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
WEBUI = ROOT / "webui"
DESIGN = ROOT / "design" / "UI"

# 抽取（设计稿 → webui）。顺序有依赖：窗口页 → 特殊页 → live 页 → manifest。
BUILDERS = [
    "build_webui_pages.py",
    "build_webui_special.py",
    "build_webui_chat.py",
    "build_webui_games.py",
    "build_webui_wechat.py",
    "build_webui_wechat_picker.py",
    "build_webui_bubble_live.py",
    "build_webui_pet_menu.py",
    "build_webui_tray.py",
    "build_webui_manifest.py",
]

# 检查残留用的关键字（按出现次数报告）
CHECK_TOKENS = [
    "data-toast",
    "[data-toast]",
    "themeBtn",
    "setTheme",
    "window.__setSvcState",
    "var DEPLOYED",
    "window.__toastTimer",
    '<header class="topbar"',
    'class="desktop-note"',
    'class="side-note"',
]

# 演示提示文案（设计稿 data-toast 的 7 组，剥属性即可让它们不再触发）
DEMO_TOAST_TEXTS = [
    "气泡文案预览",
    "设置已打开",
    "选择文档解析",
    "选择图片解析",
    "选择截图解析",
    "已移除附件",
    "文件选择由主程序打开",
]

# Pages that intentionally stay fixed-size (transparent bubble/tray/menu).
RESIZE_SKIP = {
    "pet-bubble.html",
    "pet-bubble-live.html",
    "pet-bubble-three.html",
    "pet-menu.html",
    "tray-live.html",
}
RESIZE_START = "<!-- dsh-resize:start -->"
RESIZE_END = "<!-- dsh-resize:end -->"
RESIZE_BLOCK = r"""<!-- dsh-resize:start -->
<style id="dsh-resize-style">
.dsh-resize-grip{position:fixed;z-index:2147483000;background:transparent;touch-action:none}
.dsh-resize-grip.n{top:0;left:12px;right:12px;height:6px;cursor:ns-resize}
.dsh-resize-grip.s{bottom:0;left:12px;right:12px;height:6px;cursor:ns-resize}
.dsh-resize-grip.w{left:0;top:12px;bottom:12px;width:6px;cursor:ew-resize}
.dsh-resize-grip.e{right:0;top:12px;bottom:12px;width:6px;cursor:ew-resize}
.dsh-resize-grip.nw{left:0;top:0;width:14px;height:14px;cursor:nwse-resize}
.dsh-resize-grip.ne{right:0;top:0;width:14px;height:14px;cursor:nesw-resize}
.dsh-resize-grip.sw{left:0;bottom:0;width:14px;height:14px;cursor:nesw-resize}
.dsh-resize-grip.se{right:0;bottom:0;width:14px;height:14px;cursor:nwse-resize}
html body .window.settings-window{width:100vw!important;height:100vh!important;
  min-width:0!important;max-width:none!important;min-height:0!important;
  max-height:none!important;left:0!important;top:0!important;transform:none!important}
html body .window.chat-window{width:100vw!important;height:100vh!important;
  min-width:0!important;max-width:none!important;min-height:0!important;
  max-height:none!important}
</style>
<script id="dsh-resize-script">
(function(){
  if (window.__dshResizeInstalled) return;
  window.__dshResizeInstalled = true;
  const post = (payload) => { try {
    if (window.chrome && window.chrome.webview) window.chrome.webview.postMessage(payload);
  } catch (e) {} };
  const edges = [["n",6],["s",6],["w",6],["e",6],
    ["nw",14],["ne",14],["sw",14],["se",14]];
  edges.forEach(([edge]) => {
    const grip = document.createElement("div");
    grip.className = "dsh-resize-grip " + edge;
    grip.addEventListener("mousedown", (ev) => {
      if (ev.button !== 0) return;
      ev.preventDefault();
      ev.stopPropagation();
      post({type:"window", op:"resizeStart", edge});
    });
    grip.addEventListener("contextmenu", (ev) => ev.preventDefault());
    document.body.appendChild(grip);
  });
  const meta = document.querySelector('meta[name="viewport"]');
  const match = meta
    ? /width=(\d+)[,;]\s*height=(\d+)/i.exec(meta.content || "") : null;
  const designW = match ? Number(match[1]) : 0;
  const designH = match ? Number(match[2]) : 0;
  const page = (document.body && document.body.dataset
    && document.body.dataset.dshPage) || "";
  const gameWindow = document.querySelector(".window.game-window");
  const wechatWrap = document.querySelector(
    'body[data-dsh-page^="wechat-reply"] .wrap');
  const pickerApp = (document.title || "").indexOf("选择微信窗口") >= 0
    ? document.querySelector(".app") : null;
  const dialogSelectors = {
    "settings-gpu-switch": ".gpu-modal",
    "settings-control-add": ".control-dialog",
    "settings-persona-add": ".persona-dialog",
    "settings-persona-preview": ".persona-dialog",
    "settings-reminder": ".reminder-dialog",
    "settings-pair-qr": ".link-modal",
    "settings-pair-confirm": ".link-modal"
  };
  const dialog = dialogSelectors[page]
    ? document.querySelector(dialogSelectors[page]) : null;
  function fitToViewport(el, w, h, setSize) {
    if (!el || !w || !h) return;
    const scale = Math.min(window.innerWidth / w, window.innerHeight / h);
    const left = Math.max(0, (window.innerWidth - w * scale) / 2);
    const top = Math.max(0, (window.innerHeight - h * scale) / 2);
    if (setSize) {
      el.style.setProperty("width", w + "px", "important");
      el.style.setProperty("height", h + "px", "important");
    }
    el.style.setProperty("position", "fixed", "important");
    el.style.setProperty("left", left + "px", "important");
    el.style.setProperty("top", top + "px", "important");
    el.style.setProperty("transform-origin", "0 0", "important");
    el.style.setProperty("transform", "scale(" + scale + ")", "important");
  }
  function fitDialog(el, w, h) {
    if (!el || !w || !h) return;
    const scale = Math.min(window.innerWidth / w, window.innerHeight / h);
    el.style.setProperty("transform-origin", "center center", "important");
    el.style.setProperty("transform", "scale(" + scale + ")", "important");
  }
  function applyLayout() {
    if (gameWindow) {
      fitToViewport(gameWindow, designW || gameWindow.offsetWidth,
        designH || gameWindow.offsetHeight, true);
    } else if (wechatWrap) {
      fitToViewport(wechatWrap, designW || 900, designH || 480, true);
    } else if (pickerApp) {
      fitToViewport(pickerApp, designW || 560, designH || 400, true);
    } else if (dialog) {
      fitDialog(dialog, designW || 960, designH || 740);
    }
  }
  window.addEventListener("resize", applyLayout);
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", applyLayout);
  }
  applyLayout();
})();
</script>
<!-- dsh-resize:end -->"""


def inject_resize_support(html: str, name: str) -> str:
    html = re.sub(
        re.escape(RESIZE_START) + r".*?" + re.escape(RESIZE_END),
        "", html, flags=re.S)
    if name in RESIZE_SKIP:
        return html
    end = html.lower().rfind("</body>")
    if end < 0:
        return html
    return html[:end] + RESIZE_BLOCK + html[end:]


def inject_resize_all(do_write: bool) -> int:
    files = sorted(WEBUI.glob("*.html"))
    changed = 0
    for path in files:
        original = path.read_text(encoding="utf-8")
        updated = inject_resize_support(original, path.name)
        if updated != original:
            changed += 1
            if do_write:
                path.write_text(updated, encoding="utf-8")
    print(f"  窗口缩放注入：{len(files)} 个页面，改动 {changed} 个")
    return 0


def _skip_js_literal(text: str, i: int) -> int:
    """i 指向引号（' " `）时返回字面量之后的位置；否则原样返回 i。"""
    ch = text[i]
    if ch not in "'\"`":
        return i
    j = i + 1
    n = len(text)
    while j < n:
        c = text[j]
        if c == "\\":
            j += 2
            continue
        if c == ch:
            return j + 1
        j += 1
    return n


def _balanced_end(text: str, i: int, open_ch: str, close_ch: str) -> int:
    """从 text[i]（必须是 open_ch）开始找配对的 close_ch，返回其后的位置。"""
    depth = 0
    j = i
    n = len(text)
    while j < n:
        c = text[j]
        if c in "'\"`":
            j = _skip_js_literal(text, j)
            continue
        if c == open_ch:
            depth += 1
        elif c == close_ch:
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return n


def _remove_statement(text: str, start: int, end: int) -> str:
    """删掉 text[start:end]，并顺带吃掉紧随其后的可选分号/空白。"""
    while end < len(text) and text[end] in " \t":
        end += 1
    if end < len(text) and text[end] == ";":
        end += 1
    while end < len(text) and text[end] in " \t":
        end += 1
    return text[:start] + text[end:]


def _strip_theme(text: str, stats: dict) -> str:
    """剥掉主题切换：声明 + click 监听 + setTheme() 定义。"""
    decl = re.compile(
        r"(?:const|let|var)\s+(\w+)\s*=\s*document\.getElementById\('themeBtn'\)\s*;"
    )
    while True:
        m = decl.search(text)
        if not m:
            break
        var = m.group(1)
        # 先删声明
        text = text[: m.start()] + text[m.end():]
        stats["theme_decl"] += 1
        # 再删该变量的 click 监听（可能带 if(var) 前缀）
        listener = re.compile(
            r"(?:if\s*\(\s*" + re.escape(var) + r"\s*\)\s*)?"
            r"" + re.escape(var) + r"\.addEventListener\('click',\s*"
            r"(?:\(\)\s*=>\s*(?:\{[^{}]*\}|[^;]*?))\);"
        )
        while True:
            lm = listener.search(text)
            if not lm:
                break
            text = _remove_statement(text, lm.start(), lm.end())
            stats["theme_listener"] += 1
    # setTheme() 仅在被剥掉的监听里被调用 → 定义也一并删除
    fn = re.compile(r"function\s+setTheme\s*\([^)]*\)\s*\{[^{}]*\}")
    while True:
        fm = fn.search(text)
        if not fm:
            break
        rest = text[: fm.start()] + text[fm.end():]
        if re.search(r"\bsetTheme\b", rest):
            break
        text = rest
        stats["setTheme_fn"] += 1
    return text


def _strip_svc_hook(text: str, stats: dict) -> str:
    """剥掉 window.__setSvcState = function (p) {...}; 演示钩子。"""
    marker = "window.__setSvcState"
    while True:
        i = text.find(marker)
        if i < 0:
            break
        eq = text.find("=", i + len(marker))
        fn = text.find("function", eq) if eq >= 0 else -1
        if eq < 0 or fn < 0:
            stats["svc_unparsed"] += 1
            break
        brace = text.find("{", fn)
        if brace < 0:
            stats["svc_unparsed"] += 1
            break
        end = _balanced_end(text, brace, "{", "}")
        end = _remove_statement(text, i, end)
        stats["svc_hook"] += 1
        text = end
    return text


def _strip_demo_toasts(text: str, stats: dict) -> str:
    """剥掉 data-toast 属性与两处假 toast 监听。"""
    # 1) 属性
    text, n = re.subn(r"\sdata-toast=\"[^\"]*\"", "", text)
    stats["data_toast_attr"] += n
    # 2) [data-toast] 点击监听（settings 用 toast()，chat/desktop 用 showToast()）
    click = re.compile(
        r"document\.addEventListener\('click',\s*e\s*=>\s*\{\s*"
        r"(?:const|let|var)\s+\w+\s*=\s*e\.target\.closest\('\[data-toast\]'\)\s*;\s*"
        r"if\s*\(\s*\w+\s*\)\s*(?:toast|showToast)\s*\(\s*\w+\.dataset\.toast\s*\)\s*;?\s*"
        r"\}\s*\)\s*;"
    )
    while True:
        m = click.search(text)
        if not m:
            break
        text = _remove_statement(text, m.start(), m.end())
        stats["toast_click_listener"] += 1
    # 3) .btn 兜底 toast（settings 页）
    btn = re.compile(
        r"document\.querySelectorAll\('\.btn'\)\.forEach\(\s*b\s*=>\s*"
        r"b\.addEventListener\('click',\s*\(\)\s*=>\s*\{\s*"
        r"if\s*\(\s*!b\.dataset\.toast\s*\)\s*toast\s*\(\s*b\.textContent\.trim\(\)\s*\)\s*"
        r"\}\s*\)\s*\)\s*;"
    )
    while True:
        m = btn.search(text)
        if not m:
            break
        text = _remove_statement(text, m.start(), m.end())
        stats["btn_toast_listener"] += 1
    return text


def strip_demo(text: str) -> tuple[str, dict]:
    """对单个页面执行去 demo 规则，返回 (新文本, 统计)。"""
    stats = {
        "topbar": 0,
        "desktop_note": 0,
        "side_note": 0,
        "theme_decl": 0,
        "theme_listener": 0,
        "setTheme_fn": 0,
        "svc_hook": 0,
        "svc_unparsed": 0,
        "data_toast_attr": 0,
        "toast_click_listener": 0,
        "btn_toast_listener": 0,
        "toast_timer_renamed": 0,
    }
    # 舞台外壳
    text, n = re.subn(r"<header[^>]*class=\"[^\"]*\btopbar\b[^\"]*\"[^>]*>.*?</header>", "", text, flags=re.S | re.I)
    stats["topbar"] += n
    text, n = re.subn(r"<div[^>]*class=\"[^\"]*\bdesktop-note\b[^\"]*\"[^>]*>.*?</div>", "", text, flags=re.S | re.I)
    stats["desktop_note"] += n
    text, n = re.subn(r"<div[^>]*class=\"[^\"]*\bside-note\b[^\"]*\"[^>]*>.*?</div>", "", text, flags=re.S | re.I)
    stats["side_note"] += n
    # 主题 / 钩子 / 假提示
    text = _strip_theme(text, stats)
    text = _strip_svc_hook(text, stats)
    text = _strip_demo_toasts(text, stats)
    # showToast 内部的 window.__toastTimer 改成函数自身属性，去掉 window.__ 全局
    if "function showToast" in text and "window.__toastTimer" in text:
        text = text.replace("window.__toastTimer", "showToast._timer")
        stats["toast_timer_renamed"] += 1
    text = strip_design_defaults(text)
    return text, stats


def strip_design_defaults(text: str) -> str:
    """Remove design-draft sample data from generated runtime pages.

    The design frames stay useful as mockups, but the live settings window
    must not show invented records.  The associated-phone section is the main
    offender: its three sample devices are pure design-draft data.  Other
    module lists are rendered from host state instead (the bridge clears the
    remaining draft rows before reporting ready).
    """
    text = text.replace(
        "bindModeCollapse('linkModeSwitch','linkModeSettings','linkModeStatus',"
        "'已关联 3 台','已停用');",
        "bindModeCollapse('linkModeSwitch','linkModeSettings','linkModeStatus',"
        "'已启用','未启用');",
    )
    while True:
        anchor = text.find('id="linkModeSettings"')
        if anchor < 0:
            break
        button = text.find('<div class="button-row">', anchor)
        if button < 0:
            break
        device = text.find('<div class="link-dev">', anchor)
        has_note = 'id="linkEmptyNote"' in text
        if 0 <= device < button:
            holder = ("" if 'id="linkDeviceList"' in text else
                      '<div id="linkDeviceList"></div>')
            note = "" if has_note else (
                '<div class="note" id="linkEmptyNote">暂无已关联手机</div>')
            text = text[:device] + holder + note + text[button:]
            continue
        if not has_note:
            holder = ("" if 'id="linkDeviceList"' in text else
                      '<div id="linkDeviceList"></div>')
            text = (text[:button] + holder +
                    '<div class="note" id="linkEmptyNote">暂无已关联手机</div>' +
                    text[button:])
        break
    text = text.replace("已关联 3 台", "未启用")
    text = text.replace(
        '<button class="switch" id="linkModeSwitch" aria-pressed="true">',
        '<button class="switch" id="linkModeSwitch" aria-pressed="false">',
    )
    text = text.replace(
        '<div class="mode-settings" id="linkModeSettings">',
        '<div class="mode-settings" id="linkModeSettings" style="display:none">',
    )
    text = text.replace(
        "已关联手机 · 共用同一模型，按设备分别回复",
        "关联设备 · 共用同一模型，按设备分别回复",
    )
    # Pairing overlays are design-only for now; keep their layout but never
    # show made-up device details, pairing codes or a false QR payload.
    text = text.replace(
        "<strong>小米 14</strong><span>Android 15 · 大肥鱼 移动端 1.5.5</span>",
        "<strong>—</strong><span></span>",
    )
    text = text.replace(
        '<b class="mono">192.168.1.23</b>', '<b class="mono">—</b>')
    text = text.replace(
        '<b class="mono">829 341</b>', '<b class="mono">—</b>')
    text = text.replace("<b>刚刚</b>", "<b>—</b>")
    text = text.replace("<b>同一 WiFi 直连</b>", "<b>—</b>")
    text = text.replace(
        '<div class="link-code">829 341<small>配对码</small></div>',
        '<div class="link-code">—<small>配对码</small></div>',
    )
    text = text.replace(
        '<span class="link-count"><i></i>有效期 01:48</span>',
        '<span class="link-count"><i></i>未生成</span>',
    )
    text = re.sub(
        r'<svg\b[^>]*class="[^"]*\blink-qr\b[^"]*"[^>]*>.*?</svg>',
        '<svg class="link-qr" viewBox="0 0 1 1" aria-hidden="true"></svg>',
        text,
        flags=re.S,
    )
    # The pairing QR image is generated at runtime from the live session.
    # Drop the static design sample so it can never be mistaken for the
    # current pairing payload.
    text = re.sub(
        r'(<svg\b[^>]*class="[^"]*\bqr\b[^"]*"[^>]*>).*?(</svg>)',
        r'\1\2',
        text,
        flags=re.S,
    )
    return text


def check_page(text: str) -> dict[str, int]:
    """统计页面里残留的 demo 关键字。"""
    return {tok: text.count(tok) for tok in CHECK_TOKENS if text.count(tok)}


def run_builders() -> int:
    """按顺序运行全部 build_webui_*.py。"""
    failed = 0
    for name in BUILDERS:
        script = TOOLS / name
        if not script.is_file():
            print(f"  [skip] 缺少构建器 {name}")
            continue
        print(f"  运行 {name} ...")
        proc = subprocess.run(
            [sys.executable, str(script)], cwd=str(TOOLS),
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        tail = (proc.stdout or "").strip().splitlines()
        if tail:
            print("    " + "\n    ".join(tail[-2:]))
        if proc.returncode != 0:
            failed += 1
            err = (proc.stderr or "").strip().splitlines()
            print(f"    [失败] exit={proc.returncode} " + ("; ".join(err[-3:]) if err else ""))
    return failed


def strip_all(do_write: bool) -> int:
    files = sorted(WEBUI.glob("*.html"))
    if not files:
        print("  webui/ 下没有 html 页面")
        return 1
    total = {}
    changed = 0
    for path in files:
        original = path.read_text(encoding="utf-8")
        stripped, stats = strip_demo(original)
        for k, v in stats.items():
            total[k] = total.get(k, 0) + v
        if stripped != original:
            changed += 1
            if do_write:
                path.write_text(stripped, encoding="utf-8")
    print(f"  页面 {len(files)} 个，改动 {changed} 个（{'已写回' if do_write else '仅统计'}）")
    if total:
        print("  去 demo 计数: " + ", ".join(f"{k}={v}" for k, v in sorted(total.items()) if v))
    return 0


def check_all() -> int:
    files = sorted(WEBUI.glob("*.html"))
    leftovers: dict[str, dict[str, int]] = {}
    for path in files:
        counts = check_page(path.read_text(encoding="utf-8"))
        if counts:
            leftovers[path.name] = counts
    if not leftovers:
        print(f"  检查 {len(files)} 个页面：无 demo 残留 OK")
        return 0
    print(f"  检查 {len(files)} 个页面：{len(leftovers)} 个仍有残留")
    for name, counts in leftovers.items():
        print("    " + name + "  " + ", ".join(f"{k}={v}" for k, v in counts.items()))
    return 1


def main(argv: list[str]) -> int:
    mode = "all"
    if "--check" in argv:
        mode = "check"
    elif "--strip" in argv:
        mode = "strip"

    print(f"[extract_webui] 设计稿: {DESIGN}")
    print(f"[extract_webui] 输出:   {WEBUI}")
    if mode == "check":
        return check_all()
    if mode in ("all", "strip"):
        if mode == "all":
            print("== 1/2 抽取（运行 build_webui_*.py）==")
            rc = run_builders()
            if rc:
                print(f"  有 {rc} 个构建器失败，去 demo 仍继续对现有产物执行")
        print("== 2/2 去 demo ==")
        rc2 = strip_all(do_write=True)
        if rc2:
            return rc2
        inject_resize_all(do_write=True)
        print("== 复查残留 ==")
        return check_all()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
