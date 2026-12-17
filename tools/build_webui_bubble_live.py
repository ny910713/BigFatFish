"""Build the WebView2 speech-bubble overlay page."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEBUI = ROOT / "webui"

CSS = """
html, body {
  width: calc(340px * var(--bubble-box-scale, 1));
  height: calc(170px * var(--bubble-box-scale, 1));
  min-height: 0 !important;
  max-height: none !important;
  margin: 0; overflow: hidden;
  background: transparent !important;
}
.bubble {
  position: fixed !important;
  left: 50% !important;
  top: auto !important;
  bottom: calc(18px * var(--bubble-scale, 1)) !important;
  margin: 0 !important;
  width: max-content !important;
  max-width: 312px;
  white-space: pre-wrap;
  word-break: break-word;
  transform: translateX(-50%) scale(var(--bubble-scale, 1)) !important;
  transform-origin: bottom center !important;
}
"""

JS = r"""
(function(){
  const wv = window.chrome && window.chrome.webview;
  const post = (o) => { try { if (wv) wv.postMessage(o); } catch(e) {} };
  const bubble = document.querySelector('.bubble');
  function apply(data){
    if (!data || !bubble) return;
    if (data.scale) document.documentElement.style.zoom = String(data.scale);
    if (data.bubble_scale) {
      const factor = Math.max(1, Number(data.bubble_scale) || 1);
      document.documentElement.style.setProperty(
        '--bubble-box-scale', String(factor));
      document.documentElement.style.setProperty(
        '--bubble-scale', String(data.bubble_scale));
    }
    if (data.text != null) bubble.textContent = String(data.text);
  }
  document.addEventListener('DOMContentLoaded', () => {
    if (!bubble) return;
    let dragging = false;
    bubble.addEventListener('mousedown', (ev) => {
      if (ev.button !== 0) return;
      dragging = true;
      try { bubble.setPointerCapture(ev.pointerId); } catch (e) {}
      post({type:'bubble-mouse', event:'down',
            x: Math.round(ev.screenX), y: Math.round(ev.screenY)});
      ev.preventDefault();
    });
    window.addEventListener('mousemove', (ev) => {
      if (!dragging) return;
      post({type:'bubble-mouse', event:'move',
            x: Math.round(ev.screenX), y: Math.round(ev.screenY)});
    });
    window.addEventListener('mouseup', (ev) => {
      if (!dragging) return;
      dragging = false;
      post({type:'bubble-mouse', event:'up',
            x: Math.round(ev.screenX), y: Math.round(ev.screenY)});
    });
    bubble.addEventListener('contextmenu', (ev) => {
      ev.preventDefault();
      post({type:'bubble-menu',
            x: Math.round(ev.screenX), y: Math.round(ev.screenY)});
    });
    post({type:'bubble-ready'});
  });
  if (wv) {
    wv.addEventListener('message', (ev) => {
      let data = ev.data;
      if (typeof data === 'string') { try { data = JSON.parse(data); } catch(e) {} }
      if (!data) return;
      if (data.type === 'bubble-state') apply(data);
    });
  }
})();
"""


def build() -> None:
    source = WEBUI / "pet-bubble-three.html"
    text = source.read_text(encoding="utf-8")
    styles = re.findall(r"<style[^>]*>(.*?)</style>", text, re.S | re.I)
    bubble = re.search(r'<div class="bubble">.*?</div>', text, re.S)
    if bubble is None:
        raise SystemExit("bubble markup not found")
    html = (
        "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=340,height=170\">"
        "<title>大肥鱼气泡</title><style>" + "\n".join(styles) +
        "</style><style>" + CSS + "</style></head><body>" +
        bubble.group(0) +
        "<script>" + JS + "</script></body></html>"
    )
    target = WEBUI / "pet-bubble-live.html"
    target.write_text(html, encoding="utf-8")
    print("built", target)


if __name__ == "__main__":
    build()
