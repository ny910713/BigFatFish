"""Generate WebView2 pages for desktop overlays and WeChat panels."""
from __future__ import annotations

import re
from pathlib import Path

from webui_css import strip_mobile_media

ROOT = Path(__file__).resolve().parent.parent
DESIGN = ROOT / "design" / "UI"
OUT = ROOT / "webui"

BRIDGE = r"""
<script>
(() => {
  const post = (data) => {
    try {
      if (window.chrome && window.chrome.webview) window.chrome.webview.postMessage(data);
      else console.log('[DSH]', data);
    } catch (e) {}
  };
  window.addEventListener('error', (e) => post({type:'error', message: String(e.message || e.error || e)}));
  window.DSH = {
    post,
    applyState(state) { window.dispatchEvent(new CustomEvent('dsh-apply-state', {detail: state})); }
  };
  if (window.chrome && window.chrome.webview) {
    window.chrome.webview.addEventListener('message', (ev) => {
      let data = ev.data;
      if (typeof data === 'string') { try { data = JSON.parse(data); } catch (e) {} }
      window.dispatchEvent(new CustomEvent('dsh-message', {detail: data}));
    });
  }
  document.addEventListener('DOMContentLoaded', () => {
    post({type:'ready', page: document.body.dataset.dshPage || ''});
  });
})();
</script>
"""


def styles_of(text: str) -> str:
    return strip_mobile_media(
        "\n".join(re.findall(r"<style[^>]*>(.*?)</style>", text, re.S | re.I)))


def body_and_scripts(text: str):
    m = re.search(r"<body[^>]*>", text)
    if not m:
        raise ValueError("no body")
    start = m.end()
    ss = text.find("<script", start)
    if ss < 0:
        ss = len(text)
    return m.group(0), text[start:ss], text[ss:]


def extract_balanced(text: str, start_marker: str) -> str:
    start = text.find(start_marker)
    if start < 0:
        raise ValueError("marker not found: " + start_marker)
    tag_re = re.compile(r"<(/?)([a-zA-Z0-9]+)(?:\s[^>]*)?>")
    depth = 0
    tag = None
    for m in tag_re.finditer(text, start):
        if m.start() != start and depth == 0:
            break
        if tag is None:
            tag = m.group(2).lower()
        if m.group(2).lower() != tag:
            continue
        if not m.group(1):
            depth += 1
        else:
            depth -= 1
            if depth == 0:
                return text[start:m.end()]
    raise ValueError("unbalanced")


def write_full_page(name: str, width: int, height: int) -> None:
    text = (DESIGN / f"{name}.html").read_text(encoding="utf-8")
    styles = styles_of(text)
    body_open, markup, scripts = body_and_scripts(text)
    override = f"""
html,body{{width:{width}px;height:{height}px;margin:0;overflow:hidden;background:var(--bg)}}
.wrap,.app{{width:{width}px;height:{height}px}}
"""
    body_open = body_open[:-1] + f' data-dsh-page="{name}">'
    html = (
        "<!doctype html>\n<html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        f"<meta name=\"viewport\" content=\"width={width},height={height}\">"
        f"<title>{name}</title><style>{styles}</style><style>{override}</style>"
        "</head>" + body_open + markup + scripts + BRIDGE + "</body></html>"
    )
    (OUT / f"{name}.html").write_text(html, encoding="utf-8")
    print("built", name, width, height)


def write_menu(name: str, kind: str, submenu_top: int,
               width: int = 404, height: int = 441) -> None:
    text = (DESIGN / f"{name}.html").read_text(encoding="utf-8")
    styles = styles_of(text)
    menu = extract_balanced(text, '<div class="ctx is-open desktop-ctx"')
    submenu = extract_balanced(text, f'<div class="ctx-sub {kind}"')
    override = f"""
html,body{{width:{width}px;height:{height}px;margin:0;overflow:hidden;background:transparent}}
body{{position:relative}}
.ctx{{position:fixed!important;left:0!important;top:0!important;margin:0!important;z-index:10}}
.ctx-sub{{position:fixed!important;left:206px!important;top:{submenu_top}px!important;margin:0!important;z-index:11}}
"""
    html = (
        "<!doctype html>\n<html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        f"<meta name=\"viewport\" content=\"width={width},height={height}\">"
        f"<title>{name}</title><style>{styles}</style><style>{override}</style>"
        "</head><body data-dsh-page=\"" + name + "\">" + menu + submenu
        + "<script>window.addEventListener('load',()=>{try{if(window.chrome&&window.chrome.webview)window.chrome.webview.postMessage({type:'ready',page:'"
        + name + "'})}catch(e){}});</script></body></html>"
    )
    (OUT / f"{name}.html").write_text(html, encoding="utf-8")
    print("built", name, width, height)


def write_bubble(name: str, width: int, height: int) -> None:
    text = (DESIGN / f"{name}.html").read_text(encoding="utf-8")
    styles = styles_of(text)
    bubble = extract_balanced(text, '<div class="bubble"')
    override = f"""
html,body{{width:{width}px;height:{height}px;margin:0;overflow:hidden;background:transparent}}
.bubble{{position:fixed!important;left:14px!important;top:14px!important;margin:0!important}}
"""
    html = (
        "<!doctype html>\n<html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        f"<meta name=\"viewport\" content=\"width={width},height={height}\">"
        f"<title>{name}</title><style>{styles}</style><style>{override}</style>"
        "</head><body data-dsh-page=\"" + name + "\">" + bubble
        + "<script>window.addEventListener('load',()=>{try{if(window.chrome&&window.chrome.webview)window.chrome.webview.postMessage({type:'ready',page:'"
        + name + "'})}catch(e){}});</script></body></html>"
    )
    (OUT / f"{name}.html").write_text(html, encoding="utf-8")
    print("built", name, width, height)


def write_desktop() -> None:
    text = (DESIGN / "desktop.html").read_text(encoding="utf-8")
    styles = styles_of(text)
    body_open, markup, scripts = body_and_scripts(text)
    override = """
html,body{width:1440px;height:900px;margin:0;overflow:hidden}
.stage{width:1440px;height:900px;max-width:none;margin:0}
"""
    body_open = body_open[:-1] + ' data-dsh-page="desktop">'
    html = (
        "<!doctype html>\n<html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=1440,height=900\">"
        "<title>desktop</title><style>" + styles + "</style><style>" + override
        + "</style></head>" + body_open + markup + scripts + BRIDGE
        + "</body></html>"
    )
    (OUT / "desktop.html").write_text(html, encoding="utf-8")
    print("built desktop 1440 900")


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    write_full_page("wechat-reply-panel", 900, 480)
    write_full_page("wechat-reply-group", 900, 480)
    write_menu("context-menu", "pet", 46)
    write_menu("context-menu-action", "action", 188)
    write_menu("context-menu-game", "game", 81)
    write_menu("context-menu-meme", "meme", 156)
    write_bubble("pet-bubble", 340, 120)
    write_bubble("pet-bubble-three", 340, 145)
    write_desktop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
