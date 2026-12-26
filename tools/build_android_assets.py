#!/usr/bin/env python3
"""Build the Android WebView assets from the mobile design frames.

The mobile frames under design/UI/m-*.html are standalone, self-contained
mockups.  This script produces the runtime copies under
android/app/src/main/assets/www and applies the few deliberate product
differences for the Android v2.0.0 client:

* The host shell renders the real Android system bars, so the mock status bar
  is hidden by bf-platform.css.
* Local GGUF models are downloaded and loaded on the phone.  The local-mode
  card and the model-download page are restored from the design.
* The bottom navigation/design safe-area padding is adjusted for the native
  navigation bar.
* App version, device-side copy, and PC update instructions are refreshed.
* Main pages get bf-bridge.js/bf-runtime.js; the pet page also gets the
  generated pet-actions.js manifest, and the chat room gets the generated
  chat-stickers.js pack.  New images in the PC 表情图/其他 folder are synced
  on every full build.  Game pages keep their own demo game scripts, because
  those scripts are the actual playable mini-games.

Run from the repository root or from tools/:
    python tools/build_android_assets.py
"""
from __future__ import annotations

import base64
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from audit_android_copy import MODEL_DOWNLOAD_INTRO, audit_directory

ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT / "design" / "UI"
WEB_SRC = ROOT / "android" / "app" / "src" / "main" / "web"
ANDROID = ROOT / "android"
ASSETS = ANDROID / "app" / "src" / "main" / "assets"
WWW = ASSETS / "www"
RES = ANDROID / "app" / "src" / "main" / "res"
STICKER_TOOL = ROOT / "tools" / "build_chat_stickers.py"

MANAGED = [
    "m-pet.html",
    "m-chat.html",
    "m-chat-room.html",
    "m-settings.html",
    "m-reminder.html",
    "m-reminder-add.html",
    "m-voice.html",
    "m-persona.html",
    "m-persona-add.html",
    "m-proactive.html",
    "m-memory.html",
    "m-about.html",
    "m-license.html",
    "m-pair-scan.html",
    "m-pair-result.html",
    "m-model-download.html",
]

GAMES = [
    "m-game-rps.html",
    "m-game-dice.html",
    "m-game-ttt.html",
    "m-game-mines.html",
    "m-game-sudoku.html",
    "m-game-number.html",
]

def read_version() -> str:
    data = json.loads((ANDROID / "VERSION.json").read_text(encoding="utf-8"))
    return str(data["versionName"])


def strip_scripts(html: str) -> str:
    return re.sub(r"<script\b[^>]*>.*?</script>", "", html, flags=re.S | re.I)


def add_head_link(html: str, href: str) -> str:
    tag = f'<link rel="stylesheet" href="{href}">\n'
    if "</head>" in html:
        return html.replace("</head>", tag + "</head>", 1)
    return tag + html


def add_body_scripts(html: str, scripts: list[str]) -> str:
    tags = "".join(f'<script src="{src}"></script>\n' for src in scripts)
    if "</body>" in html:
        return html.replace("</body>", tags + "</body>", 1)
    return html + tags


def remove_between(html: str, start_marker: str, end_marker: str) -> str:
    start = html.find(start_marker)
    end = html.find(end_marker, start + len(start_marker)) if start >= 0 else -1
    if start < 0 or end < 0:
        print(f"  WARN: markers not found: {start_marker[:40]!r} .. {end_marker[:40]!r}")
        return html
    return html[:start] + html[end:]


def replace_checked(html: str, old: str, new: str, page: str) -> str:
    if old not in html:
        print(f"  WARN: replacement not found in {page}: {old[:80]!r}")
        return html
    return html.replace(old, new)


def transform_page(html: str, version: str, page: str) -> str:
    # Mock status bar is replaced by the real Android status bar.
    html = add_head_link(html, "bf-platform.css")
    # The mobile frames carry placeholders from the abandoned 1.5.5 mockup.
    html = re.sub(r"v1\.5\.5", "v" + version, html)
    html = re.sub(r"(?<!v)1\.5\.5", version, html)

    if page == "m-chat.html":
        html = replace_checked(
            html,
            '<span>Key 只保存在本机 config.json 中，不会上传；「测试链接」只发一次最小请求确认可用。</span>',
            '<span>Key 只保存在手机本地，不会上传；「测试链接」只发一次最小请求确认可用。</span>',
            page,
        )
        html = replace_checked(
            html,
            '<p class="note">宠物模式与本地 / 在线互斥；本地和在线可以同时开，同时开时优先走在线。</p>',
            '<p class="note">宠物模式与本地 / 在线 / 关联互斥；本地、在线、关联可以同时开启，按「在线 &gt; 关联 &gt; 本地」处理。</p>',
            page,
        )
        html = replace_checked(
            html,
            '<span>不在同一 WiFi 时自动走在线中转，聊天不中断。</span>',
            '<span>关联模式使用同一 WiFi 局域网直连；断开或失败后自动回落到本地或离线陪伴。</span>',
            page,
        )
        html = replace_checked(
            html,
            '<span>同时开启时按「在线 &gt; 关联 &gt; 本地」的顺序处理；关联关闭会自动回落到本地。</span>',
            '<span>同时开启时按「在线 &gt; 关联 &gt; 本地」的顺序处理；在线和关联不可用时回落到本地或离线陪伴。</span>',
            page,
        )
        model_note = (
            '下拉只列<b>已下载</b>的模型：文案模型只列文案类，视觉主模型和 mmproj '
            '只列视觉类并成对选择。安卓端本地聊天使用文案模型；拍照、图片和图文分析'
            '使用视觉主模型与 mmproj。'
        )
        # Replace the whole guidance paragraph, never just its prefix.  The
        # old substring-based patch also matched the prefix already present in
        # the completed copy and appended another sentence on each build
        # (the 2–4 repeated lines seen above the Load Model button).  An
        # anchored element replacement is idempotent for old/new design
        # exports alike and leaves exactly one completed paragraph.
        note_style = '<p class="note" style="margin:12px 0 0">'
        if html.count(note_style) != 1:
            raise SystemExit(f"model guidance paragraph missing/ambiguous in {page}: {html.count(note_style)}")
        html, replaced = re.subn(
            r'<p class="note" style="margin:12px 0 0">.*?</p>',
            lambda _match: note_style + model_note + '</p>',
            html,
            count=1,
            flags=re.S,
        )
        if replaced != 1 or html.count(model_note) != 1:
            raise SystemExit(f"model guidance must occur exactly once in {page}: {html.count(model_note)}")

    elif page == "m-voice.html":
        html = re.sub(
            r'\s*<button class="select-option" type="button" role="option" '
            r'data-value="CosyVoice2"[^>]*>CosyVoice2</button>',
            "", html,
        )
        html = re.sub(
            r'\s*<p class="note" id="linkHint"[^>]*>.*?</p>',
            "", html, flags=re.S,
        )
        html = re.sub(
            r'\s*<div class="dl-row" id="ttsDl"[^>]*>[^\n]*</div>\s*',
            "", html,
        )
        html = replace_checked(
            html,
            "语音由本机合成，不联网也能出声。第一次使用会自动下载音色文件（约 60 MB）。",
            "Piper 与 MeloTTS 模型已随安装包内置，可离线合成；无需下载部署。",
            page,
        )

    # m-about.html：第32轮起直接采用设计稿的新版文案（尤其是页尾简介），
    # 不再用旧版长句覆盖。其余页面只做各自已确认的移动端适配。
    elif page == "m-settings.html":
        html = replace_checked(
            html,
            '<p class="footer-note">大肥鱼 · 本地运行，数据只留在本机</p>',
            '<p class="footer-note">大肥鱼 · 设置与聊天记录只保存在本机</p>',
            page,
        )

    elif page == "m-reminder.html":
        html = replace_checked(
            html,
            "到时间后，宠物会用气泡和语音提醒你。",
            "到时间后，大肥鱼会发系统通知提醒你。",
            page,
        )
        html = replace_checked(
            html,
            '<p>也可以直接和宠物说「<b>明天早上八点提醒我开会</b>」，它会自己建一条提醒。</p>',
            '<p>添加后会通过系统通知提醒你；如果没收到，请检查系统是否允许大肥鱼发送通知。</p>',
            page,
        )
        html = replace_checked(
            html,
            "提醒由本机计时，电脑关机时不会触发；开机后会补发错过的提醒。",
            "提醒由手机本机计时，手机关机时不会触发；重新开机后会恢复已启用的提醒。",
            page,
        )

    elif page == "m-proactive.html":
        html = replace_checked(
            html,
            "宠物只在你在电脑前时搭话；连续三次没回应会自动拉长间隔。",
            "宠物只在你打开手机时搭话；搭话记录会保存在本机。",
            page,
        )

    elif page == "m-memory.html":
        html = replace_checked(
            html,
            "记忆只存在本机的内存文件里，不会上传到任何服务器。",
            "记忆保存在手机本地；使用在线模型时，与当前对话相关的记忆会随提示词发送到你配置的模型服务。",
            page,
        )

    elif page in ("m-pair-scan.html", "m-pair-result.html"):
        html = html.replace("设置 → 人设模型", "设置 → 模型服务 → 关联手机")

    elif page == "m-model-download.html":
        # Replace the entire introductory paragraph from one canonical value.
        # The old prefix-to-prefix+sentence replacement was not idempotent:
        # once design already contained the completed sentence it matched that
        # prefix again and shipped 4 copies (v2.1.3 screenshot round40).
        intro_open = '<p class="dl-sub">'
        if html.count(intro_open) != 1:
            raise SystemExit(f"download intro paragraph missing/ambiguous in {page}: {html.count(intro_open)}")
        html, replaced = re.subn(
            r'<p class="dl-sub">.*?</p>',
            lambda _match: intro_open + MODEL_DOWNLOAD_INTRO + '</p>',
            html,
            count=1,
            flags=re.S,
        )
        if replaced != 1 or html.count(MODEL_DOWNLOAD_INTRO) != 1:
            raise SystemExit(f"download intro copy must occur exactly once in {page}: {html.count(MODEL_DOWNLOAD_INTRO)}")

    elif page == "m-pet.html":
        # The action-range chips are generated from the packaged manifest by
        # bf-runtime.js.  Keep the mockup's sample chips for the standalone
        # design preview, but never ship hard-coded options in the APK HTML:
        # an APK packaged with a subset must not contain unselected labels.
        before = html
        html = re.sub(
            r'(<div[^>]*\bdata-action-range-chips\b[^>]*>).*?(</div>)',
            r'\1\2',
            html,
            count=1,
            flags=re.S,
        )
        if html == before:
            print("WARN: action range chip container not found in m-pet.html")

    return html


def extract_pet_image() -> bytes | None:
    text = (DESIGN / "m-pet.html").read_text(encoding="utf-8", errors="replace")
    # The first big PNG in the pet stage is the full-body transparent test image.
    match = re.search(r'<div class="stage-figure">\s*<img src="data:image/png;base64,([^"]+)"', text)
    if not match:
        return None
    try:
        return base64.b64decode(match.group(1))
    except Exception:
        return None


def write_icons() -> None:
    try:
        from PIL import Image
    except Exception as exc:  # pragma: no cover
        print("WARN: Pillow missing; skip launcher icons:", exc)
        return
    icon = ROOT / "icon[512x512].png"
    if not icon.is_file():
        print("WARN: icon[512x512].png missing")
        return
    source = Image.open(icon).convert("RGBA")
    sizes = {
        "mipmap-mdpi": 48,
        "mipmap-hdpi": 72,
        "mipmap-xhdpi": 96,
        "mipmap-xxhdpi": 144,
        "mipmap-xxxhdpi": 192,
    }
    for folder, size in sizes.items():
        target_dir = RES / folder
        target_dir.mkdir(parents=True, exist_ok=True)
        source.resize((size, size), Image.LANCZOS).save(
            target_dir / "ic_launcher.png", format="PNG")
    pet = extract_pet_image()
    if pet:
        ((RES / "drawable-nodpi")).mkdir(parents=True, exist_ok=True)
        # The overlay's pre-action placeholder must match the normalized
        # action canvas. PC at slider 100%: 340x350 * 0.70 = 238x245, visible
        # height (350-60)*0.70 = 203, bottom pad 11*0.70 = 7.7, centred.
        import io
        raw_pet = Image.open(io.BytesIO(pet)).convert("RGBA")
        normalized = Image.new("RGBA", (238, 245), (0, 0, 0, 0))
        pet_target_h = 203
        pet_target_w = max(1, round(raw_pet.width * pet_target_h / raw_pet.height))
        resized_pet = raw_pet.resize((pet_target_w, pet_target_h), Image.LANCZOS)
        normalized.alpha_composite(
            resized_pet, ((238 - pet_target_w) // 2,
                          245 - round(7.7) - pet_target_h))
        png_out = io.BytesIO()
        normalized.save(png_out, format="PNG", optimize=True)
        (RES / "drawable-nodpi" / "pet_overlay.png").write_bytes(png_out.getvalue())
        print("extracted pet_overlay.png (normalized 238x245 canvas)", len(png_out.getvalue()))
    else:
        print("WARN: could not extract pet image from m-pet.html")


def main() -> int:
    version = read_version()
    if not DESIGN.is_dir():
        print("design/UI missing", file=sys.stderr)
        return 1
    if STICKER_TOOL.is_file():
        result = subprocess.run([sys.executable, str(STICKER_TOOL)], cwd=str(ROOT))
        if result.returncode != 0:
            print("chat sticker generation failed", file=sys.stderr)
            return 1
    for required in ("bf-platform.css", "bf-bridge.js", "bf-ui-memory.js", "bf-runtime.js",
                     "pet-actions.js", "chat-stickers.js"):
        if not (WEB_SRC / required).is_file():
            print(f"missing web source {required}", file=sys.stderr)
            return 1
    if not (ASSETS / "pet_actions" / "manifest.json").is_file():
        print("missing generated pet action manifest; run tools/build_pet_actions.py", file=sys.stderr)
        return 1
    if WWW.exists():
        shutil.rmtree(WWW)
    WWW.mkdir(parents=True, exist_ok=True)
    for asset in ("bf-platform.css", "bf-bridge.js", "bf-ui-memory.js", "bf-runtime.js", "bf-game-bridge.js",
                  "pet-actions.js", "chat-stickers.js"):
        shutil.copy2(WEB_SRC / asset, WWW / asset)

    for page in MANAGED:
        src = DESIGN / page
        if not src.is_file():
            print("missing", src)
            return 1
        html = strip_scripts(src.read_text(encoding="utf-8"))
        html = transform_page(html, version, page)
        scripts = ["bf-bridge.js", "bf-ui-memory.js", "bf-runtime.js"]
        if page == "m-pet.html":
            scripts.insert(0, "pet-actions.js")
        elif page == "m-chat-room.html":
            scripts.insert(0, "chat-stickers.js")
        html = add_body_scripts(html, scripts)
        (WWW / page).write_text(html, encoding="utf-8")
        print("managed", page)

    for page in GAMES:
        src = DESIGN / page
        if not src.is_file():
            print("missing", src)
            return 1
        html = src.read_text(encoding="utf-8")
        html = add_head_link(html, "bf-platform.css")
        # Keep the game's own scripts: they implement the playable mini-games.
        # Add only the small settlement bridge after them; bf-runtime is not
        # injected into game pages and their gameplay code stays untouched.
        html = add_body_scripts(html, ["bf-bridge.js", "bf-ui-memory.js", "bf-game-bridge.js"])
        (WWW / page).write_text(html, encoding="utf-8")
        print("game", page)

    # Link integrity check against the files copied into www/.
    missing_links: dict[str, set[str]] = {}
    for path in list(WWW.glob("m-*.html")):
        text = path.read_text(encoding="utf-8", errors="replace")
        for href in re.findall(r'href="([^"#]+\.html(?:#[^"]*)?)"', text):
            if href not in {p.name for p in WWW.glob("*.html")}:
                missing_links.setdefault(path.name, set()).add(href)
    if missing_links:
        print("WARN: links to pages not shipped:")
        for page, hrefs in sorted(missing_links.items()):
            print(" ", page, "->", ", ".join(sorted(hrefs)))
    else:
        print("all local HTML links resolve")

    write_icons()
    checked, failures = audit_directory(WWW)
    if failures:
        print(f"Android copy audit FAILED: {len(failures)} defect(s) in generated WebView assets", file=sys.stderr)
        for failure in failures:
            print("  - " + failure, file=sys.stderr)
        return 1
    print(f"Android copy audit PASS: {checked} visible text/attribute/JS-string units, 0 repeated-copy defects")
    print("version", version, "| pages", len(MANAGED) + len(GAMES))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
