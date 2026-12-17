"""Generate the interactive WebView2 port of the pet right-click menu."""
from __future__ import annotations

import re
from pathlib import Path

from webui_css import strip_mobile_media

ROOT = Path(__file__).resolve().parents[1]
WEBUI = ROOT / "webui"
DESIGN = ROOT / "design" / "UI" / "context-menu.html"

CSS = """
html,body{width:100%;height:100%;min-height:0;max-width:none;margin:0;overflow:hidden;background:transparent}
body{position:relative}
.ctx{position:fixed!important;left:0!important;top:0!important;margin:0!important;
  width:198px!important;opacity:1!important;transform:none!important;
  pointer-events:auto!important;z-index:10!important}
.ctx-sub{display:none;position:fixed!important;left:206px;top:46px;margin:0!important;
  width:198px!important;max-height:calc(100vh - 8px);overflow-y:auto;z-index:20}
.ctx-sub.dsh-open{display:block}
.ctx-item{user-select:none}
.ctx-item.dsh-disabled{opacity:.55;pointer-events:none}
.ctx-stat .progress span{min-width:2px}
"""

JS = r"""
(function(){
  const wv = window.chrome && window.chrome.webview;
  const post = (obj) => { try { if (wv) wv.postMessage(obj); } catch(e) {} };
  window.addEventListener('error', (e) => post({type:'menu-error', message:String(e.message || e)}));
  let DATA = null;
  const panels = {};
  const SUB_TOP = {pet:46, game:81, meme:156, action:188};

  function esc(s){return String(s == null ? '' : s).replace(/[&<>"']/g, c => (
    {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}

  function resizeWindow(){
    const count = Object.keys(panels).length;
    let w = 404;
    if (count >= 3) w = 816; else if (count === 2) w = 610;
    let bottom = 0;
    Object.values(panels).forEach((p) => {
      const r = p.getBoundingClientRect();
      if (r.height) bottom = Math.max(bottom, r.bottom);
    });
    const h = Math.max(474, Math.min(720, Math.ceil(bottom + 18)));
    post({type:'window', op:'resize', w:w, h:h});
    postRegion();
  }

  function postRegion(){
    const nodes = [document.getElementById('ctxMenu'),
      ...document.querySelectorAll('.ctx-sub.dsh-open')].filter(Boolean);
    const rects = [];
    nodes.forEach((el) => {
      const r = el.getBoundingClientRect();
      if (r.width > 0 && r.height > 0) {
        rects.push({x: r.left, y: r.top, w: r.width, h: r.height, r: 10});
      }
    });
    post({type:'window', op:'region', rects,
          vw: window.innerWidth, vh: window.innerHeight});
  }

  function clearFrom(level, doResize){
    Object.keys(panels).map(Number).filter((n) => n >= level).forEach((n) => {
      panels[n].remove(); delete panels[n];
    });
    if (doResize !== false) resizeWindow();
  }

  function itemButton(item, level){
    if (item.type === 'separator') {
      const sep = document.createElement('div'); sep.className = 'ctx-sep'; return sep;
    }
    if (item.type === 'stats') {
      const value = Math.max(0, Math.min(100, Number(item.value) || 0));
      const row = document.createElement('div');
      row.className = 'ctx-stat' + (item.label === '心情' ? ' mood' : '');
      row.innerHTML = '<div class="ctx-stat-top"><span>' + esc(item.label) +
        '</span><b>' + Math.round(value) + ' / ' + Math.round(Number(item.max) || 100) +
        '</b></div><div class="progress"><span style="width:' + value + '%"></span></div>';
      return row;
    }
    if (item.type === 'info') {
      const row = document.createElement('div');
      row.className = 'ctx-item dsh-disabled';
      row.textContent = item.label || '';
      return row;
    }
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'ctx-item';
    btn.textContent = item.label || '';
    if (item.type === 'toggle') {
      btn.classList.add('ctx-toggle');
      btn.setAttribute('aria-pressed', item.checked ? 'true' : 'false');
      const check = document.createElement('span');
      check.className = 'check';
      btn.appendChild(check);
    }
    if (item.type === 'submenu') {
      const arrow = document.createElement('span'); arrow.className = 'sub-arrow';
      arrow.textContent = '›'; btn.appendChild(arrow);
      const open = (ev) => {
        if (ev) ev.preventDefault();
        clearFrom(level + 1, false);
        const r = btn.getBoundingClientRect();
        openPanel(item.children || [], level + 1, 206 * (level + 1), Math.max(6, r.top - 6));
      };
      btn.addEventListener('mouseenter', open);
      btn.addEventListener('click', open);
    } else {
      btn.addEventListener('mouseenter', () => clearFrom(level + 1));
      btn.addEventListener('click', (ev) => {
        ev.preventDefault();
        if (item.id) post({type:'menu-action', id:item.id});
      });
    }
    return btn;
  }

  function openPanel(items, level, left, top){
    const old = panels[level];
    if (old) { old.remove(); delete panels[level]; }
    const panel = document.createElement('div');
    panel.className = 'ctx-sub dsh-open';
    panel.dataset.level = String(level);
    panel.style.left = left + 'px';
    panel.style.top = top + 'px';
    (items || []).forEach((item) => panel.appendChild(itemButton(item, level)));
    document.body.appendChild(panel);
    panels[level] = panel;
    resizeWindow();
  }

  function applyData(data){
    DATA = data;
    const buttons = [...document.querySelectorAll('#ctxMenu > .ctx-item')];
    const actions = Array.isArray(data.main) ? data.main : [];
    if (buttons.length !== actions.length) {
      post({type:'menu-error', message:'main menu count mismatch ' +
        buttons.length + ' != ' + actions.length});
    }
    buttons.forEach((btn, i) => {
      const act = actions[i];
      if (!act) return;
      if (act.submenu) {
        btn.dataset.submenu = act.submenu;
        const open = (ev) => {
          if (ev) ev.preventDefault();
          clearFrom(1);
          openPanel((data.submenus || {})[act.submenu] || [], 1, 206,
            SUB_TOP[act.submenu] != null ? SUB_TOP[act.submenu] : btn.offsetTop);
        };
        btn.addEventListener('mouseenter', open);
        btn.addEventListener('click', open);
      } else {
        if (typeof act.checked === 'boolean')
          btn.setAttribute('aria-pressed', act.checked ? 'true' : 'false');
        btn.addEventListener('mouseenter', () => clearFrom(1));
        btn.addEventListener('click', (ev) => {
          ev.preventDefault();
          if (act.id) post({type:'menu-action', id:act.id});
        });
      }
    });
    postRegion();
  }

  document.addEventListener('DOMContentLoaded', () => {
    document.addEventListener('contextmenu', (e) => e.preventDefault());
    document.addEventListener('click', (e) => {
      if (e.target && !e.target.closest('.ctx, .ctx-sub'))
        post({type:'window', op:'close'});
    });
    post({type:'menu-ready'});
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') post({type:'window', op:'close'});
  });
  if (wv) {
    wv.addEventListener('message', (ev) => {
      let data = ev.data;
      if (typeof data === 'string') { try { data = JSON.parse(data); } catch (e) {} }
      if (!data) return;
      if (data.type === 'menu-data') applyData(data);
      else if (data.type === 'menu-close') post({type:'window', op:'close'});
    });
  }
  window.DSH = {applyData};
})();
"""


def main() -> int:
    source = WEBUI / "context-menu.html"
    if not source.is_file():
        raise SystemExit("missing generated context-menu.html")
    text = source.read_text(encoding="utf-8")
    design_text = DESIGN.read_text(encoding="utf-8")
    styles = re.findall(r"<style[^>]*>(.*?)</style>", design_text, re.S | re.I)
    styles = [strip_mobile_media(style) for style in styles]
    start = text.find('<div class="ctx is-open desktop-ctx" id="ctxMenu">')
    end = text.find('<div class="ctx-sub pet">')
    if start < 0 or end < 0 or end <= start:
        raise SystemExit("could not find context-menu main markup")
    main_markup = text[start:end].rstrip()
    html = (
        "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=404,height=474\">"
        "<title>大肥鱼</title><style>" + "\n".join(styles) + "</style>"
        "<style>" + CSS + "</style></head>"
        "<body data-dsh-page=\"pet-menu\">" + main_markup +
        "<script>" + JS + "</script></body></html>"
    )
    target = WEBUI / "pet-menu.html"
    target.write_text(html, encoding="utf-8")
    print("built", target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
