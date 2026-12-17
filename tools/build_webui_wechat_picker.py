"""Build the WebView2 window picker used by the WeChat reply panel."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEBUI = ROOT / "webui"

PAGE = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=560,height=400">
<title>选择微信窗口</title>
<style>
  * { box-sizing: border-box; }
  html, body {
    margin: 0; width: 560px; height: 400px; overflow: hidden;
    background: #F5F7FB; color: #0F172A;
    font-family: "Segoe UI", "Microsoft YaHei UI", sans-serif;
  }
  .app {
    display: flex; flex-direction: column; height: 100%;
    background: #F5F7FB;
    border: 1px solid #CBD5E1;
    border-radius: 10px;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.10),
                0 4px 10px rgba(15, 23, 42, 0.10),
                0 16px 48px rgba(15, 23, 42, 0.14),
                0 0 0 1px rgba(15, 23, 42, 0.06);
    overflow: hidden;
  }
  .head {
    display: flex; align-items: flex-start; justify-content: space-between;
    gap: 12px; padding: 18px 20px 14px;
    background: #FFFFFF; border-bottom: 1px solid #E2E8F0;
    cursor: default;
  }
  .title { font-size: 16px; font-weight: 700; }
  .sub { margin-top: 4px; color: #55657D; font-size: 12px; }
  .close {
    width: 28px; height: 28px; border: 0; border-radius: 7px;
    background: transparent; color: #55657D; font-size: 20px; cursor: pointer;
  }
  .close:hover { background: #EDF2F9; color: #0F172A; }
  .list {
    flex: 1; min-height: 0; overflow: auto; padding: 12px 14px;
    display: flex; flex-direction: column; gap: 8px;
  }
  .item {
    display: flex; flex-direction: column; gap: 3px; width: 100%;
    text-align: left; padding: 11px 12px; border: 1px solid #E2E8F0;
    border-radius: 9px; background: #FFFFFF; color: #0F172A;
    cursor: pointer; font: inherit;
  }
  .item:hover { border-color: #2457F5; background: #F7FAFF; }
  .item strong { font-size: 13px; font-weight: 600; }
  .item span { font-size: 11px; color: #64748B; word-break: break-all; }
  .empty { padding: 26px 14px; color: #64748B; font-size: 13px; text-align: center; }
  .foot {
    display: flex; justify-content: flex-end; gap: 8px; padding: 11px 18px;
    border-top: 1px solid #E2E8F0; background: #FFFFFF;
  }
  .btn {
    min-width: 78px; height: 30px; padding: 0 14px; border-radius: 7px;
    border: 1px solid #CBD5E1; background: #FFFFFF; color: #0F172A;
    font: inherit; font-size: 12px; cursor: pointer;
  }
  .btn:hover { border-color: #2457F5; color: #2457F5; }
  .btn.primary { background: #2457F5; border-color: #2457F5; color: #FFFFFF; }
  .toast {
    position: fixed; left: 50%; bottom: 62px; transform: translate(-50%, 8px);
    padding: 7px 14px; border-radius: 7px; background: #0F172A; color: #FFFFFF;
    font-size: 12px; opacity: 0; transition: .18s; pointer-events: none;
  }
  .toast.show { opacity: 1; transform: translate(-50%, 0); }
</style></head>
<body><div class="app">
  <header class="head" id="head">
    <div><div class="title">选择要接管的微信窗口</div>
      <div class="sub">读取、填入和发送都会以选中的窗口为准</div></div>
    <button class="close" id="closeBtn" aria-label="关闭">×</button>
  </header>
  <main class="list" id="list"><div class="empty">正在查找微信窗口…</div></main>
  <footer class="foot">
    <button class="btn" id="refreshBtn" type="button">重新扫描</button>
    <button class="btn primary" id="cancelBtn" type="button">取消</button>
  </footer>
</div><div class="toast" id="toast"></div>
<script>
(function(){
  const wv = window.chrome && window.chrome.webview;
  const post = (o) => { try { if (wv) wv.postMessage(o); } catch(e) {} };
  const $ = (id) => document.getElementById(id);
  let items = [];
  function toast(text){
    const t = $('toast'); if (!t) return;
    t.textContent = String(text || ''); t.classList.add('show');
    clearTimeout(window.__wpToast);
    window.__wpToast = setTimeout(() => t.classList.remove('show'), 1800);
  }
  function render(){
    const list = $('list'); if (!list) return;
    list.innerHTML = '';
    if (!items.length) {
      const empty = document.createElement('div');
      empty.className = 'empty';
      empty.textContent = '没有找到微信窗口，请先打开微信并保持窗口可见。';
      list.appendChild(empty);
      return;
    }
    items.forEach((item) => {
      const b = document.createElement('button');
      b.type = 'button'; b.className = 'item';
      b.dataset.index = String(item.index);
      const title = document.createElement('strong');
      title.textContent = item.title || '微信';
      const detail = document.createElement('span');
      detail.textContent = item.detail || '';
      b.appendChild(title); b.appendChild(detail);
      list.appendChild(b);
    });
  }
  document.addEventListener('DOMContentLoaded', () => {
    const head = $('head');
    if (head) head.addEventListener('mousedown', (ev) => {
      if (ev.target.closest('button')) return;
      post({type:'window', op:'drag'});
    });
    const close = $('closeBtn'); const cancel = $('cancelBtn');
    if (close) close.addEventListener('click', () => post({type:'wechat-picker-cancel'}));
    if (cancel) cancel.addEventListener('click', () => post({type:'wechat-picker-cancel'}));
    const refresh = $('refreshBtn');
    if (refresh) refresh.addEventListener('click', () => {
      items = []; render();
      post({type:'wechat-picker-refresh'});
    });
    const list = $('list');
    if (list) list.addEventListener('click', (ev) => {
      const item = ev.target.closest('.item');
      if (!item) return;
      post({type:'wechat-picker-pick', index: Number(item.dataset.index)});
    });
    document.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape') post({type:'wechat-picker-cancel'});
    });
    post({type:'wechat-picker-ready'});
  });
  if (wv) {
    wv.addEventListener('message', (ev) => {
      let data = ev.data;
      if (typeof data === 'string') { try { data = JSON.parse(data); } catch(e) {} }
      if (!data) return;
      if (data.type === 'wechat-picker') {
        items = Array.isArray(data.items) ? data.items : [];
        render();
      }
    });
  }
})();
</script></body></html>
"""


def build() -> None:
    target = WEBUI / "wechat-picker.html"
    target.write_text(PAGE, encoding="utf-8")
    print("built", target)


if __name__ == "__main__":
    build()
