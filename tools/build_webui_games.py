"""Build live WebView2 pages for the RPS and dice games."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEBUI = ROOT / "webui"

COMMON_JS = r"""
(function(){
  const wv = window.chrome && window.chrome.webview;
  const post = (o) => { try { if (wv) wv.postMessage(o); } catch(e) {} };
  const bar = document.querySelector('.window-bar');
  if (bar) bar.addEventListener('mousedown', (ev) => {
    if (ev.target.closest && ev.target.closest('.window-action')) return;
    post({type:'window', op:'drag'});
  });
  document.querySelectorAll('.window-action').forEach((btn, i) => {
    btn.addEventListener('click', (ev) => {
      ev.preventDefault();
      post({type:'window', op: i === 1 ? 'close' : 'minimize'});
    });
  });
  document.addEventListener('keydown', (ev) => {
    if (ev.key === 'Escape') post({type:'window', op:'close'});
  });
  document.addEventListener('DOMContentLoaded', () => post({type:'game-ready'}));
"""

RPS_JS = COMMON_JS + r"""
  const $ = (s) => document.querySelector(s);
  function setText(sel, text){ const el = $(sel); if (el) el.textContent = text == null ? '' : String(text); }
  function colorFor(text){
    if (String(text || '').startsWith('用户')) return 'var(--primary)';
    if (String(text || '').includes('大肥鱼')) return 'var(--danger)';
    return 'var(--text)';
  }
  function applyState(s){
    setText('#userScore', s.you); setText('#petScore', s.pet);
    setText('.prompt', s.prompt); setText('#rpsResult', s.result);
    setText('#rpsDetail', s.detail);
    const youHand = $('#youHand'), petHand = $('#petHand');
    const setHand = (el, name, fallback) => {
      if (!el) return;
      if (name && RPS_ICONS[name]) el.innerHTML = RPS_ICONS[name];
      else el.textContent = fallback == null ? '' : String(fallback);
    };
    setHand(youHand, s.you_hand_name || '', s.you_hand);
    setHand(petHand, s.pet_hand_name || '', s.pet_hand);
    if (petHand) petHand.classList.toggle('cheat', !!s.cheat);
    const result = $('#rpsResult');
    if (result) result.style.color = colorFor(s.result);
    document.querySelectorAll('[data-rps]').forEach((btn) => {
      btn.disabled = !s.enabled;
    });
    const reset = $('.reset');
    if (reset) reset.disabled = !s.reset_enabled;
  }
  document.addEventListener('DOMContentLoaded', () => {
    const hookStyle = document.createElement('style');
    hookStyle.textContent =
      '#petHand.cheat svg{transform:scale(2.5);transform-origin:center center}';
    document.head.appendChild(hookStyle);
    document.querySelectorAll('[data-rps]').forEach((btn) => {
      btn.addEventListener('click', () => post({type:'game-action', action:'choose', value: btn.dataset.rps || ''}));
    });
    const reset = document.querySelector('.reset');
    if (reset) reset.addEventListener('click', () => post({type:'game-action', action:'reset'}));
  });
  if (wv) {
    wv.addEventListener('message', (ev) => {
      let data = ev.data;
      if (typeof data === 'string') { try { data = JSON.parse(data); } catch(e){} }
      if (!data) return;
      if (data.type === 'game-state') applyState(data);
    });
  }
})();
"""

DICE_JS = COMMON_JS + r"""
  const $ = (s) => document.querySelector(s);
  function setText(sel, text){ const el = $(sel); if (el) el.textContent = text == null ? '' : String(text); }
  function colorFor(text){
    if (String(text || '').startsWith('用户')) return 'var(--primary)';
    if (String(text || '').includes('大肥鱼')) return 'var(--danger)';
    return 'var(--text)';
  }
  function applyState(s){
    setText('#userScore', s.you); setText('#petScore', s.pet);
    setText('.prompt', s.prompt); setText('#diceResult', s.result);
    setText('#diceDetail', s.detail);
    const you = $('#youDie'), pet = $('#petDie');
    if (you) you.dataset.value = String(s.you_die == null ? 0 : s.you_die);
    if (pet) pet.dataset.value = String(s.pet_die == null ? 0 : s.pet_die);
    const result = $('#diceResult');
    if (result) result.style.color = colorFor(s.result);
    const roll = $('#rollBtn');
    if (roll) roll.disabled = !s.enabled;
    const reset = $('.reset');
    if (reset) reset.disabled = !s.reset_enabled;
  }
  document.addEventListener('DOMContentLoaded', () => {
    // Design result variant: the pet's hook die is a 3x3 nine-pip die.
    // The regular 1-6 pip rules do not cover data-value="9".
    const hookStyle = document.createElement('style');
    hookStyle.textContent =
      '.die[data-value="9"] .pip{display:block!important}';
    document.head.appendChild(hookStyle);
    const roll = $('#rollBtn');
    if (roll) roll.addEventListener('click', () => post({type:'game-action', action:'roll'}));
    const reset = document.querySelector('.reset');
    if (reset) reset.addEventListener('click', () => post({type:'game-action', action:'reset'}));
  });
  if (wv) {
    wv.addEventListener('message', (ev) => {
      let data = ev.data;
      if (typeof data === 'string') { try { data = JSON.parse(data); } catch(e){} }
      if (!data) return;
      if (data.type === 'game-state') applyState(data);
    });
  }
})();
"""

NUMBER_JS = COMMON_JS + r"""
  const $ = (s) => document.querySelector(s);
  function setText(sel, text){ const el = $(sel); if (el) el.textContent = text == null ? '' : String(text); }
  let attemptEl = null;
  function applyState(s){
    setText('#guessFeedback', s.feedback);
    if (attemptEl) attemptEl.textContent = s.attempt == null ? '' : String(s.attempt);
    setText('#guessHistory', s.history);
    const input = $('#guessInput');
    if (input) {
      input.value = s.input == null ? '' : String(s.input);
      input.disabled = !s.enabled;
    }
    const btn = $('#guessBtn');
    if (btn) btn.disabled = !s.enabled;
    const reset = $('.reset');
    if (reset) reset.disabled = !s.reset_enabled;
  }
  function sendGuess(){
    const input = $('#guessInput');
    if (!input) return;
    post({type:'game-action', action:'guess', value: input.value});
  }
  document.addEventListener('DOMContentLoaded', () => {
    const hist = $('#guessHistory');
    if (hist) attemptEl = hist.previousElementSibling;
    const btn = $('#guessBtn');
    if (btn) btn.addEventListener('click', sendGuess);
    const input = $('#guessInput');
    if (input) input.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter') { ev.preventDefault(); sendGuess(); }
    });
    const reset = document.querySelector('.reset');
    if (reset) reset.addEventListener('click', () => post({type:'game-action', action:'reset'}));
  });
  if (wv) {
    wv.addEventListener('message', (ev) => {
      let data = ev.data;
      if (typeof data === 'string') { try { data = JSON.parse(data); } catch(e){} }
      if (!data) return;
      if (data.type === 'game-state') applyState(data);
    });
  }
})();
"""

MINES_JS = COMMON_JS + r"""
  const $ = (s) => document.querySelector(s);
  function setText(sel, text){ const el = $(sel); if (el) el.textContent = text == null ? '' : String(text); }
  const cells = [...document.querySelectorAll('.mines-board .mine-cell')];
  const MINE_ICON = '<svg class="cell-icon" viewBox="0 0 24 24" aria-hidden="true">' +
    '<path d="M12 3v18M3 12h18M5.6 5.6l12.8 12.8M18.4 5.6L5.6 18.4" fill="none" ' +
    'stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>' +
    '<circle cx="12" cy="12" r="5" fill="currentColor"/>' +
    '<circle cx="10.4" cy="10.4" r="1.2" fill="var(--card)"/></svg>';
  const FLAG_ICON = '<svg class="cell-icon" viewBox="0 0 24 24" aria-hidden="true">' +
    '<path d="M7 3v18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>' +
    '<path d="M7 4h10l-2.5 3.5L17 11H7Z" fill="currentColor"/>' +
    '<path d="M4 21h9" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>';
  function applyState(s){
    setText('.score', s.status); setText('.prompt', s.prompt);
    setText('.result', s.result); setText('.detail', s.detail);
    const colors = ['', 'var(--accent)', 'var(--success)', 'var(--danger)',
      'var(--accent-deep)', 'var(--warning)', 'var(--accent-2)',
      'var(--text)', 'var(--muted)'];
    (s.cells || []).forEach((cell, i) => {
      const btn = cells[i]; if (!btn) return;
      const state = cell.state || 'closed';
      btn.className = 'mine-cell' + (state === 'open' ? ' open' : '') +
        (state === 'flag' ? ' flag' : '') +
        (cell.wrong ? ' wrong' : '') +
        (cell.exploded ? ' boom' : '');
      btn.style.color = '';
      if (state === 'open' && cell.mine) {
        btn.innerHTML = MINE_ICON;
        btn.setAttribute('aria-label', cell.exploded ? '踩中的雷' : '雷');
      } else if (state === 'flag') {
        btn.innerHTML = FLAG_ICON;
        btn.setAttribute('aria-label', cell.wrong ? '错误的旗' : '旗');
      } else {
        btn.textContent = cell.text || '';
        btn.setAttribute('aria-label', state === 'open' && cell.text
          ? '数字 ' + cell.text : '');
        if (state === 'open' && /^[1-8]$/.test(cell.text || ''))
          btn.style.color = colors[Number(cell.text)] || 'var(--text)';
      }
    });
    const reset = $('.reset');
    if (reset) reset.disabled = !s.reset_enabled;
  }
  document.addEventListener('DOMContentLoaded', () => {
    const style = document.createElement('style');
    style.textContent =
      '.mine-cell .cell-icon{width:26px;height:26px;display:block;pointer-events:none}' +
      '.mine-cell.open .cell-icon{color:var(--text)}' +
      '.mine-cell.boom{background:var(--danger-soft);border-color:var(--danger);color:var(--danger)}' +
      '.mine-cell.boom .cell-icon{color:var(--danger)}' +
      '.mine-cell.flag.wrong{background:var(--danger-soft);border-color:var(--danger);color:var(--danger)}';
    document.head.appendChild(style);
    // The design frame used an in-progress sample board.  Start from an empty
    // board so the first paint matches the real fresh game before the host
    // snapshot arrives.
    cells.forEach((btn) => {
      btn.className = 'mine-cell';
      btn.textContent = '';
      btn.removeAttribute('aria-label');
    });
    setText('.score', '雷 7 · 旗 0 · 已开 0 / 42');
    setText('.prompt', '左键翻开格子，右键插旗。');
    setText('.result', '扫雷开始！');
    setText('.detail', '7×7 棋盘，共 7 颗雷。');
    cells.forEach((btn, i) => {
      btn.addEventListener('click', () => post({type:'game-action', action:'reveal', index:i}));
      btn.addEventListener('contextmenu', (ev) => {
        ev.preventDefault();
        post({type:'game-action', action:'flag', index:i});
      });
    });
    const reset = document.querySelector('.reset');
    if (reset) reset.addEventListener('click', () => post({type:'game-action', action:'reset'}));
  });
  if (wv) {
    wv.addEventListener('message', (ev) => {
      let data = ev.data;
      if (typeof data === 'string') { try { data = JSON.parse(data); } catch(e){} }
      if (!data) return;
      if (data.type === 'game-state') applyState(data);
    });
  }
})();
"""

SUDOKU_JS = COMMON_JS + r"""
  const $ = (s) => document.querySelector(s);
  const cells = [...document.querySelectorAll('.sudoku-board .sudoku-cell')];
  const digitButtons = [...document.querySelectorAll('.number-pad button')];
  const difficultyButtons = [...document.querySelectorAll('.difficulty-option')];
  let messageEl = null;
  let currentState = null;
  function setText(sel, text){ const el = $(sel); if (el) el.textContent = text == null ? '' : String(text); }
  function applyState(s){
    currentState = s;
    setText('.score', s.info);
    if (messageEl) messageEl.textContent = s.message == null ? '' : String(s.message);
    const list = Array.isArray(s.cells) ? s.cells : [];
    let selectedIndex = -1;
    for (let i = 0; i < list.length; i += 1) {
      if (list[i] && list[i].selected) { selectedIndex = i; break; }
    }
    const selValue = selectedIndex >= 0 && list[selectedIndex]
      ? Number(list[selectedIndex].value || 0) : 0;
    const sr = selectedIndex >= 0 ? Math.floor(selectedIndex / 9) : -1;
    const sc = selectedIndex >= 0 ? selectedIndex % 9 : -1;
    list.forEach((cell, i) => {
      const el = cells[i]; if (!el) return;
      const r = Math.floor(i / 9), c = i % 9;
      let cls = 'sudoku-cell';
      if (cell.given) cls += ' given';
      if (i === selectedIndex) {
        cls += ' selected';
      } else if (selectedIndex >= 0 && (r === sr || c === sc ||
                 (Math.floor(r / 3) === Math.floor(sr / 3) &&
                  Math.floor(c / 3) === Math.floor(sc / 3)))) {
        cls += ' related';
      }
      if (selValue && i !== selectedIndex && Number(cell.value || 0) === selValue)
        cls += ' same-number';
      if (cell.wrong) cls += ' wrong';
      el.className = cls;
      el.textContent = cell.value ? String(cell.value) : '';
      el.style.color = '';
    });
    difficultyButtons.forEach((btn) => {
      const on = (btn.dataset.difficulty || '') === (s.difficulty || '');
      btn.setAttribute('aria-checked', on ? 'true' : 'false');
    });
    const done = new Set(s.done_digits || []);
    digitButtons.forEach((btn, i) => {
      const hidden = done.has(i + 1);
      btn.disabled = hidden;
      btn.style.visibility = hidden ? 'hidden' : 'visible';
    });
    const reset = $('.reset');
    if (reset) reset.disabled = !s.reset_enabled;
  }
  function placeDigit(value){
    post({type:'game-action', action:'digit', value});
  }
  document.addEventListener('DOMContentLoaded', () => {
    messageEl = document.querySelector('.mini-panel .sudoku-message');
    if (!messageEl) {
      const details = [...document.querySelectorAll('.mini-panel .detail')];
      messageEl = details.length ? details[details.length - 1] : null;
    }
    cells.forEach((cell, i) => {
      cell.addEventListener('click', () => post({type:'game-action', action:'select', index:i}));
    });
    digitButtons.forEach((btn, i) => {
      btn.addEventListener('click', () => placeDigit(i + 1));
    });
    difficultyButtons.forEach((btn) => {
      btn.addEventListener('click', () => post({type:'game-action', action:'difficulty', value: btn.dataset.difficulty || ''}));
    });
    const reset = document.querySelector('.reset');
    if (reset) reset.addEventListener('click', () => post({type:'game-action', action:'reset'}));
    document.addEventListener('keydown', (ev) => {
      if (ev.key >= '1' && ev.key <= '9') { placeDigit(Number(ev.key)); ev.preventDefault(); }
      else if (ev.key === 'Backspace' || ev.key === 'Delete' || ev.key === '0') {
        post({type:'game-action', action:'clear'}); ev.preventDefault();
      } else if (['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].includes(ev.key)) {
        let index = -1;
        const list = currentState && Array.isArray(currentState.cells)
          ? currentState.cells : [];
        for (let i = 0; i < list.length; i += 1) {
          if (list[i] && list[i].selected) { index = i; break; }
        }
        if (index < 0) {
          post({type:'game-action', action:'select', index: 0});
        } else {
          let r = Math.floor(index / 9), c = index % 9;
          if (ev.key === 'ArrowUp') r = (r + 8) % 9;
          else if (ev.key === 'ArrowDown') r = (r + 1) % 9;
          else if (ev.key === 'ArrowLeft') c = (c + 8) % 9;
          else c = (c + 1) % 9;
          post({type:'game-action', action:'select', index: r * 9 + c});
        }
        ev.preventDefault();
      }
    });
  });
  if (wv) {
    wv.addEventListener('message', (ev) => {
      let data = ev.data;
      if (typeof data === 'string') { try { data = JSON.parse(data); } catch(e){} }
      if (!data) return;
      if (data.type === 'game-state') applyState(data);
    });
  }
})();
"""

TTT_JS = COMMON_JS + r"""
  const $ = (s) => document.querySelector(s);
  const cells = [...document.querySelectorAll('.ttt-board .ttt-cell')];
  const SVG = 'http://www.w3.org/2000/svg';
  let lifeEl = null, msgEl = null, overlay = null;
  function svg(name, attrs, text) {
    const el = document.createElementNS(SVG, name);
    Object.entries(attrs || {}).forEach(([k, v]) => el.setAttribute(k, String(v)));
    if (text != null) el.textContent = text;
    return el;
  }
  function boardGeometry() {
    if (cells.length < 9) return null;
    const rects = cells.map((cell) => cell.getBoundingClientRect());
    const first = rects[0], topRight = rects[2], bottomLeft = rects[6];
    const stepX = (topRight.left - first.left) / 2;
    const stepY = (bottomLeft.top - first.top) / 2;
    if (!(stepX > 0 && stepY > 0)) return null;
    return {
      w: first.width, h: first.height,
      x0: first.left + first.width / 2, y0: first.top + first.height / 2,
      stepX, stepY,
      cols: [rects[0].left, rects[1].left, rects[2].left, rects[2].right],
      rows: [rects[0].top, rects[3].top, rects[6].top, rects[6].bottom],
      outer: {
        left: first.left - stepX, top: first.top - stepY,
        right: rects[2].right + stepX, bottom: rects[6].bottom + stepY,
      },
      center(r, c) { return {x: this.x0 + c * this.stepX, y: this.y0 + r * this.stepY}; },
    };
  }
  function drawHookLayer(s) {
    if (!overlay) return;
    overlay.innerHTML = '';
    const g = boardGeometry();
    if (!g) return;
    // PC 版只显示设计稿里的 3×3 棋盘；不再绘制盘外一格的虚线辅助框。
    // 盘外棋子的虚线圈、闪烁和连线仍在下面按实际状态绘制。
    const win = Array.isArray(s.win_line) ? s.win_line : [];
    if (win.length >= 2) {
      const a = g.center(win[0].r, win[0].c);
      const b = g.center(win[win.length - 1].r, win[win.length - 1].c);
      overlay.appendChild(svg('line', {
        x1:a.x, y1:a.y, x2:b.x, y2:b.y, stroke:'var(--accent)',
        'stroke-width': Math.max(3, Math.round(g.w * 0.06)),
        'stroke-linecap':'round', class:'ttt-win-line',
      }));
    }
    (s.extra || []).forEach((p) => {
      const c = g.center(p.r, p.c);
      const color = p.who === 'O' ? 'var(--danger)' : 'var(--accent)';
      const hook = svg('g', {
        class:'ttt-hook-piece', 'data-r':p.r, 'data-c':p.c, 'data-who':p.who,
      });
      hook.appendChild(svg('circle', {
        cx:c.x, cy:c.y, r:g.w * 0.44, fill:'none', stroke:color,
        'stroke-width':2, 'stroke-dasharray':'6 4',
      }));
      hook.appendChild(svg('text', {
        x:c.x, y:c.y, 'text-anchor':'middle', 'dominant-baseline':'central',
        fill:color, 'font-size': Math.round(g.w * 0.42),
        'font-weight': 600, 'font-family':'sans-serif',
      }, p.who));
      overlay.appendChild(hook);
    });
    (s.flash || []).filter((p) => p.off).forEach((p) => {
      const c = g.center(p.r, p.c);
      overlay.appendChild(svg('circle', {
        cx:c.x, cy:c.y, r:g.w * 0.50, fill:'none', stroke:'var(--warning)',
        'stroke-width':2, 'stroke-dasharray':'6 4', class:'ttt-hook-flash',
      }));
    });
  }
  function applyState(s){
    const su = $('.score-user'), sp = $('.score-pet');
    if (su) su.textContent = '用户  ' + (s.score ? s.score[0] : 0) + '  ';
    if (sp) sp.textContent = '  ' + (s.score ? s.score[1] : 0) + '  大肥鱼';
    const round = $('.ttt-round');
    if (round) round.textContent = '第 ' + (s.round == null ? 1 : s.round) + ' 局';
    if (lifeEl) lifeEl.textContent = s.life == null ? '' : String(s.life);
    if (msgEl) {
      const raw = s.message == null ? '' : String(s.message);
      const mainEl = msgEl.querySelector ? msgEl.querySelector('.ttt-msg') : null;
      const ruleEl = msgEl.querySelector ? msgEl.querySelector('.ttt-msg-rule') : null;
      if (mainEl && ruleEl) {
        // The design's two-line status: primary message + the standing rule.
        mainEl.textContent = raw.replace(/，?每颗棋子只能活3步，注意闪烁提示。?$/, '') || raw;
        ruleEl.textContent = '每颗棋子只能活3步，注意闪烁提示。';
      } else {
        msgEl.textContent = raw;
      }
    }
    const flashes = new Set((s.flash || []).filter((p) => !p.off)
      .map((p) => p.r + ',' + p.c));
    cells.forEach((btn, i) => {
      const r = Math.floor(i / 3), c = i % 3;
      const v = s.board && s.board[r] ? (s.board[r][c] || '') : '';
      btn.textContent = v;
      btn.classList.toggle('o', v === 'O');
      btn.classList.toggle('flash', flashes.has(r + ',' + c));
      btn.disabled = !!v || !!s.match_over || !!s.round_over || !!s.busy || s.turn !== 'X';
    });
    drawHookLayer(s);
    const reset = $('.reset');
    if (reset) reset.disabled = !s.reset_enabled;
  }
  document.addEventListener('DOMContentLoaded', () => {
    const direct = [...document.querySelectorAll('.mini-panel > .detail')];
    lifeEl = direct.find((el) => !el.classList.contains('ttt-round') &&
      !el.classList.contains('ttt-message')) || null;
    const board = document.querySelector('.ttt-board');
    if (board) {
      msgEl = document.querySelector('.mini-panel > .ttt-message');
      if (!msgEl) {
        msgEl = document.createElement('div');
        msgEl.className = 'detail ttt-message';
        msgEl.style.position = 'absolute'; msgEl.style.left = '0';
        msgEl.style.right = '0'; msgEl.style.bottom = '96px';
        msgEl.style.margin = '0'; msgEl.style.textAlign = 'center';
        msgEl.style.minHeight = '14px';
        board.parentElement.insertBefore(msgEl, board.nextSibling);
      }
      overlay = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      overlay.setAttribute('id', 'tttOverlay');
      overlay.style.position = 'fixed'; overlay.style.left = '0';
      overlay.style.top = '0'; overlay.style.width = '100vw';
      overlay.style.height = '100vh'; overlay.style.pointerEvents = 'none';
      overlay.style.zIndex = '50';
      document.body.appendChild(overlay);
    }
    const style = document.createElement('style');
    style.textContent = '.ttt-cell.flash{animation:tttflash .84s steps(2,end) infinite}' +
      '.ttt-hook-flash{animation:tttflash .84s steps(2,end) infinite}' +
      '.ttt-life{height:14px;line-height:14px;overflow:hidden;white-space:nowrap}' +
      '.ttt-message{position:absolute;left:0;right:0;bottom:96px;margin:0!important;' +
      'max-width:none!important;line-height:14px;min-height:14px;text-align:center;' +
      'white-space:nowrap}' +
      '@keyframes tttflash{50%{opacity:.35}}';
    document.head.appendChild(style);
    cells.forEach((btn) => { btn.textContent = ''; btn.classList.remove('o'); });
    cells.forEach((btn, i) => {
      btn.addEventListener('click', () => post({type:'game-action', action:'cell', index:i}));
    });
    const reset = document.querySelector('.reset');
    if (reset) reset.addEventListener('click', () => post({type:'game-action', action:'reset'}));
  });
  if (wv) {
    wv.addEventListener('message', (ev) => {
      let data = ev.data;
      if (typeof data === 'string') { try { data = JSON.parse(data); } catch(e){} }
      if (!data) return;
      if (data.type === 'game-state') applyState(data);
    });
  }
})();
"""


def build(name: str, live_name: str, js: str, width: int, height: int) -> None:
    text = (WEBUI / f"{name}.html").read_text(encoding="utf-8")
    styles = re.findall(r"<style[^>]*>(.*?)</style>", text, re.S | re.I)
    start = text.lower().find("<body")
    end = text.lower().rfind("</body>")
    if start < 0 or end < 0:
        raise SystemExit("missing body: " + name)
    body_open = re.match(r"<body[^>]*>", text[start:], re.S | re.I).group(0)
    body = text[start + len(body_open):end]
    body = re.sub(r"<script[^>]*>.*?</script>", "", body, flags=re.S | re.I)
    html = (
        "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        f"<meta name=\"viewport\" content=\"width={width},height={height}\"><title>大肥鱼</title>"
        "<style>" + "\n".join(styles) + "</style></head>"
        + body_open + body + "<script>" + js + "</script></body></html>"
    )
    target = WEBUI / live_name
    target.write_text(html, encoding="utf-8")
    print("built", target)


def extract_rps_icons() -> str:
    """Keep the design's inline SVG hand icons available to the live page."""
    text = (WEBUI / "game-rps.html").read_text(encoding="utf-8")
    match = re.search(r"const\s+icons\s*=\s*(\{.*?\});", text, re.S)
    if not match:
        raise SystemExit("RPS icon dictionary not found in design page")
    return "const RPS_ICONS = " + match.group(1) + ";"


def main() -> int:
    build("game-rps", "game-rps-live.html",
          extract_rps_icons() + "\n" + RPS_JS, 520, 540)
    build("game-dice", "game-dice-live.html", DICE_JS, 520, 560)
    build("game-number", "game-number-live.html", NUMBER_JS, 470, 420)
    build("game-mines", "game-mines-live.html", MINES_JS, 540, 720)
    build("game-sudoku", "game-sudoku-live.html", SUDOKU_JS, 600, 820)
    build("game-ttt", "game-ttt-live.html", TTT_JS, 600, 820)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
