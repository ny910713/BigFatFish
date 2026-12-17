"""Build the WebView2 notification-area tray button page."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEBUI = ROOT / "webui"

PAGE = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=44,height=44">
<title>大肥鱼</title>
<style>
  html, body {
    width: 44px; height: 44px; margin: 0; padding: 0;
    overflow: hidden; background: #FFFFFF !important;
  }
  #tray {
    position: absolute; inset: 0; display: flex; align-items: center;
    justify-content: center; border-radius: 50%; cursor: pointer;
    background: #FFFFFF;
    box-shadow: inset 0 0 0 1px #D7E1F0;
    -webkit-user-select: none; user-select: none; touch-action: none;
  }
  #tray:hover {
    box-shadow: inset 0 0 0 1px #2457F5;
    background: #EDF2FF;
  }
  #icon { width: 36px; height: 36px; object-fit: contain; pointer-events: none; }
</style></head>
<body>
<div id="tray" title="大肥鱼 · 蓝发鱼娘&#10;双击显示宠物" aria-label="大肥鱼">
  <img id="icon" alt="" draggable="false">
</div>
<script>
(function(){
  const wv = window.chrome && window.chrome.webview;
  const post = (o) => { try { if (wv) wv.postMessage(o); } catch(e) {} };
  const tray = document.getElementById('tray');
  const icon = document.getElementById('icon');
  let drag = null;
  function postRegion(){
    post({type:'window', op:'region',
          rects:[{x:0, y:0, w:44, h:44, r:22}],
          vw: 44, vh: 44});
  }
  function apply(data){
    if (data && data.icon) icon.src = String(data.icon);
  }
  document.addEventListener('DOMContentLoaded', () => {
    postRegion();
    tray.addEventListener('pointerdown', (ev) => {
      if (ev.button !== 0) return;
      drag = {x: ev.screenX, y: ev.screenY};
      try { tray.setPointerCapture(ev.pointerId); } catch (e) {}
      post({type:'tray-drag-start'});
      ev.preventDefault();
    });
    tray.addEventListener('pointermove', (ev) => {
      if (!drag) return;
      post({type:'tray-drag-move',
            dx: Math.round(ev.screenX - drag.x),
            dy: Math.round(ev.screenY - drag.y)});
    });
    tray.addEventListener('pointerup', (ev) => {
      if (!drag) return;
      const dx = ev.screenX - drag.x;
      const dy = ev.screenY - drag.y;
      const moved = Math.abs(dx) + Math.abs(dy) > 2;
      drag = null;
      try { tray.releasePointerCapture(ev.pointerId); } catch (e) {}
      post({type:'tray-drag-end', moved});
    });
    tray.addEventListener('dblclick', (ev) => {
      ev.preventDefault();
      post({type:'tray-show'});
    });
    tray.addEventListener('contextmenu', (ev) => ev.preventDefault());
    post({type:'tray-ready'});
  });
  if (wv) {
    wv.addEventListener('message', (ev) => {
      let data = ev.data;
      if (typeof data === 'string') { try { data = JSON.parse(data); } catch(e) {} }
      if (!data) return;
      if (data.type === 'tray-state') apply(data);
    });
  }
})();
</script></body></html>
"""


def build() -> None:
    target = WEBUI / "tray-live.html"
    target.write_text(PAGE, encoding="utf-8")
    print("built", target)


if __name__ == "__main__":
    build()
