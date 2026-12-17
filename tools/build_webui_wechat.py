"""Build the WebView2 live page for the WeChat reply panel."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEBUI = ROOT / "webui"

JS = r"""
(function(){
  const wv = window.chrome && window.chrome.webview;
  const post = (o) => { try { if (wv) wv.postMessage(o); } catch(e) {} };
  const $ = (id) => document.getElementById(id);
  let state = {status:'', mark:false, bound:false, sessions:[], active:null, sent:null};
  let local = {choice:null, allTabs:false, lastActive:null,
    msgKey:'', toastTimer:null, sentKey:'', maskTimer:null, maskContact:'',
    maskLeft:0, tabsSig:'', msgsSig:'', candsSig:''};
  const input = $('customInput');
  const fillBtn = $('fillBtn');
  const sendBtn = $('sendBtn');
  const markBtn = $('markBtn');
  const PREFIX = '[大肥鱼代回] ';
  const PREFIX_USER = '[大肥鱼代笔] ';

  function showToast(text){
    const t = $('toast'); const label = $('toastText');
    if (!t) return;
    if (label) label.textContent = String(text || '');
    t.classList.add('show');
    clearTimeout(local.toastTimer);
    local.toastTimer = setTimeout(() => t.classList.remove('show'), 2000);
  }
  function stopSentMask(){
    clearInterval(local.maskTimer);
    local.maskTimer = null;
    const mask = $('sentMask');
    if (mask) mask.hidden = true;
  }
  function startSentMask(contact, key){
    local.sentKey = key || '';
    local.maskContact = contact || '';
    local.maskLeft = 10;
    const mask = $('sentMask');
    const name = $('maskName');
    const left = $('maskLeft');
    const bar = $('maskBar');
    if (name) name.textContent = local.maskContact;
    if (left) left.textContent = String(local.maskLeft);
    if (bar) bar.style.transform = 'scaleX(1)';
    if (mask) mask.hidden = false;
    clearInterval(local.maskTimer);
    local.maskTimer = setInterval(() => {
      local.maskLeft -= 1;
      if (local.maskLeft < 0) local.maskLeft = 0;
      const leftEl = $('maskLeft');
      if (leftEl) leftEl.textContent = String(local.maskLeft);
      const barEl = $('maskBar');
      if (barEl) barEl.style.transform = 'scaleX(' + (local.maskLeft / 10) + ')';
      if (local.maskLeft <= 0) {
        const contact = local.maskContact;
        stopSentMask();
        sendAction('ignore', {contact});
        showToast('倒计时结束，该会话已关闭');
      }
    }, 1000);
  }
  function statusTone(text){
    const s = String(text || '');
    if (/失败|错误|没有找到/.test(s)) return 'var(--danger)';
    if (/已接管|已生成|已发送|已填入|已连接/.test(s)) return 'var(--success)';
    return 'var(--muted)';
  }
  function setStatus(text){
    const t = $('stateText'); const dot = $('dot');
    const raw = String(text || '');
    const shown = /^已接管/.test(raw) ? '已连接' : raw;
    if (t) { t.textContent = shown; t.title = raw; }
    if (dot) dot.style.background = statusTone(raw);
  }
  function customText(){ return input ? input.value.trim() : ''; }
  function choiceReady(){
    if (customText()) return true;
    return local.choice !== null && local.choice !== undefined;
  }
  function syncButtons(){
    const ok = choiceReady();
    if (fillBtn) fillBtn.disabled = !ok;
    if (sendBtn) sendBtn.disabled = !ok;
  }
  function syncCustomPfx(){
    const chip = $('customPfx');
    if (!chip) return;
    const on = !!state.mark && (customText() !== '' || document.activeElement === input);
    chip.hidden = !on;
  }
  function renderTabs(){
    const nav = $('tabs'); if (!nav) return;
    const sessions = (state.sessions || []).filter((s) => !s.is_group);
    const list = local.allTabs ? sessions : sessions.slice(0, 3);
    const sig = JSON.stringify([local.allTabs,
      list.map((s) => [s.contact || '', !!s.active, s.unread || 0,
        s.wait === '已回复'])]);
    if (sig === local.tabsSig) return;
    local.tabsSig = sig;
    nav.innerHTML = '';
    list.forEach((s) => {
      const b = document.createElement('div');
      b.className = 'tab';
      b.setAttribute('role', 'tab');
      b.tabIndex = 0;
      b.setAttribute('aria-selected', String(!!s.active));
      b.dataset.contact = s.contact || '';
      const name = document.createElement('span');
      name.textContent = s.contact || '';
      b.appendChild(name);
      if (s.unread > 0) {
        const badge = document.createElement('span');
        badge.className = 'badge'; badge.textContent = String(s.unread);
        b.appendChild(badge);
      } else if (s.wait === '已回复') {
        const done = document.createElement('span');
        done.className = 'done'; done.textContent = '已回复';
        b.appendChild(done);
      }
      const x = document.createElement('span');
      x.className = 'x';
      x.dataset.close = s.contact || '';
      x.setAttribute('role', 'button');
      x.setAttribute('aria-label', '暂时忽略');
      x.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round"><path d="M18 6L6 18M6 6l12 12"/></svg>';
      b.appendChild(x);
      nav.appendChild(b);
    });
    if (sessions.length > 3) {
      const more = document.createElement('button');
      more.type = 'button'; more.className = 'more';
      more.textContent = local.allTabs ? '收起' : ('+' + (sessions.length - 3));
      more.dataset.more = '1';
      nav.appendChild(more);
    }
  }
  function updateFade(el){
    if (!el) return;
    const atTop = el.scrollTop <= 2;
    const atBottom = el.scrollTop + el.clientHeight >= el.scrollHeight - 2;
    el.classList.toggle('at-top', atTop);
    el.classList.toggle('at-bottom', atBottom);
  }
  function renderMessages(){
    const box = $('msgs'); if (!box) return;
    const active = state.active;
    if (!active) {
      box.innerHTML = '';
      box.dataset.contact = '';
      local.msgsSig = '';
      local.msgKey = '';
      return;
    }
    const msgs = active.messages || [];
    const sig = JSON.stringify([active.contact || '',
      msgs.map((m) => [m.role || '', m.text || '', m.time || ''])]);
    if (sig !== local.msgsSig) {
      local.msgsSig = sig;
      box.innerHTML = '';
      msgs.forEach((m, i) => {
        const d = document.createElement('div');
        const manual = m.role === 'manual';
        d.className = 'bubble' + (i === msgs.length - 1 ? ' latest' : '') +
          (manual ? ' manual' : '');
        const text = document.createElement('span');
        text.textContent = m.text || '';
        d.appendChild(text);
        const meta = document.createElement('div');
        meta.className = 'bubble-meta';
        const who = document.createElement('span');
        who.textContent = manual ? '手动读取'
          : (m.role === 'self' ? '我' : (active.contact || ''));
        const when = document.createElement('span');
        when.textContent = m.time || '';
        meta.appendChild(who); meta.appendChild(when);
        d.appendChild(meta);
        box.appendChild(d);
      });
    }
    box.dataset.contact = active.contact || '';
    $('unreadTag').textContent = (active.unread || 0) + ' 条未回';
    $('waitText').textContent = active.wait || '';
    const key = (active.contact || '') + '|' + msgs.length + '|' +
      (msgs.length ? ((msgs[msgs.length - 1].text || '')) : '');
    if (key !== local.msgKey) {
      local.msgKey = key;
      box.scrollTop = box.scrollHeight;
    }
    updateFade(box);
  }
  function renderCandidates(){
    const box = $('cands'); if (!box) return;
    const active = state.active;
    if (!active) {
      box.innerHTML = '';
      local.candsSig = '';
      return;
    }
    const cands = active.candidates || [];
    const typing = customText() !== '';
    const sig = JSON.stringify([active.contact || '', !!state.mark, typing,
      local.choice, cands.map((c) => c.text || '')]);
    if (sig === local.candsSig) return;
    local.candsSig = sig;
    box.innerHTML = '';
    cands.forEach((item, i) => {
      const b = document.createElement('button');
      b.type = 'button'; b.className = 'cand'; b.dataset.index = String(i);
      b.setAttribute('aria-pressed', String(!typing && local.choice === i));
      const txt = document.createElement('span'); txt.className = 'txt';
      if (state.mark) {
        const pfx = document.createElement('span');
        pfx.className = 'pfx'; pfx.textContent = PREFIX;
        txt.appendChild(pfx);
      }
      txt.appendChild(document.createTextNode(item.text || ''));
      b.appendChild(txt);
      box.appendChild(b);
    });
  }
  function renderBody(){
    const active = state.active;
    const body = $('bodyWrap'); const empty = $('empty');
    if (body) body.hidden = false;
    document.querySelectorAll('.body > .card').forEach((c) => {
      c.hidden = !active;
      c.style.display = active ? '' : 'none';
    });
    if (empty) {
      empty.hidden = !!active;
      empty.style.display = active ? 'none' : '';
    }
    const visibleSessions = (state.sessions || []).filter((s) => !s.is_group);
    if (!local.allTabs && visibleSessions.length > 3 &&
        !visibleSessions.slice(0,3).some((s) => s.active)) {
      local.allTabs = true;
    }
    renderTabs();
    if (!active) return;
  }
  function applyState(data){
    if (!data) return;
    state = Object.assign({}, state, data);
    const active = state.active;
    const contact = active ? (active.contact || '') : '';
    if (contact !== local.lastActive) {
      local.lastActive = contact;
      if (input) input.value = '';
      local.choice = null;
    }
    if (input && customText() === '' && active) {
      local.choice = active.choice === undefined ? null : active.choice;
    }
    setStatus(state.status);
    if (markBtn) markBtn.setAttribute('aria-checked', String(!!state.mark));
    if (state.sent && state.sent.contact) {
      const key = String(state.sent.contact) + '|' + String(state.sent.at || '');
      if (key !== local.sentKey) {
        startSentMask(String(state.sent.contact), key);
      }
    }
    renderBody();
    renderMessages();
    renderCandidates();
    syncButtons();
    syncCustomPfx();
  }
  // State arrives every 500ms while the window is open.  Replacing a button
  // between pointerdown and pointerup loses the browser's click event, so
  // defer visual updates while the primary pointer is held.  The short hold
  // timer also recovers if Windows never delivers pointerup (for example when
  // the mouse is released outside the window).
  let pointerDown = false;
  let pendingState = null;
  let stateTimer = 0;
  let holdTimer = 0;
  function flushPendingState(){
    if (pointerDown || !pendingState) return;
    const data = pendingState;
    pendingState = null;
    applyState(data);
  }
  function queueState(data){
    pendingState = data;
    if (pointerDown) return;
    clearTimeout(stateTimer);
    stateTimer = setTimeout(flushPendingState, 0);
  }
  function releasePointer(){
    pointerDown = false;
    clearTimeout(holdTimer);
    if (!pendingState) return;
    clearTimeout(stateTimer);
    stateTimer = setTimeout(flushPendingState, 0);
  }
  document.addEventListener('pointerdown', (ev) => {
    if (ev.button !== 0) return;
    pointerDown = true;
    clearTimeout(holdTimer);
    holdTimer = setTimeout(() => {
      if (pointerDown) {
        pointerDown = false;
        flushPendingState();
      }
    }, 1800);
  }, true);
  document.addEventListener('pointerup', (ev) => {
    if (ev.button === 0) releasePointer();
  }, true);
  document.addEventListener('pointercancel', releasePointer, true);
  window.addEventListener('blur', releasePointer);
  function sendAction(action, payload){
    post(Object.assign({type:'wechat-action', action}, payload || {}));
  }
  document.addEventListener('DOMContentLoaded', () => {
    const msgsBox = $('msgs');
    if (msgsBox) msgsBox.addEventListener('scroll', () => updateFade(msgsBox));
    document.querySelectorAll('#tabs').forEach((nav) => {
      nav.addEventListener('click', (ev) => {
        const close = ev.target.closest('[data-close]');
        if (close) {
          ev.stopPropagation();
          sendAction('ignore', {contact: close.dataset.close || ''});
          showToast('已暂时忽略该会话');
          return;
        }
        const more = ev.target.closest('[data-more]');
        if (more) { local.allTabs = !local.allTabs; renderTabs(); return; }
        const tab = ev.target.closest('.tab');
        if (tab) { sendAction('select', {contact: tab.dataset.contact || ''}); }
      });
      nav.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter' || ev.key === ' ') {
          const tab = ev.target.closest('.tab');
          if (tab) { ev.preventDefault(); sendAction('select', {contact: tab.dataset.contact || ''}); }
        }
      });
    });
    const cands = $('cands');
    if (cands) cands.addEventListener('click', (ev) => {
      const cand = ev.target.closest('.cand');
      if (!cand) return;
      const index = Number(cand.dataset.index);
      if (input) input.value = '';
      local.choice = index;
      renderCandidates(); syncButtons(); syncCustomPfx();
      sendAction('candidate', {index});
    });
    if (input) {
      input.addEventListener('input', () => {
        if (input.value.trim()) local.choice = null;
        else if (state.active && state.active.choice !== undefined) local.choice = state.active.choice;
        else local.choice = null;
        renderCandidates(); syncButtons(); syncCustomPfx();
      });
      input.addEventListener('focus', syncCustomPfx);
      input.addEventListener('blur', () => setTimeout(syncCustomPfx, 120));
      input.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter' && choiceReady()) {
          ev.preventDefault();
          sendAction('fill', {custom: input.value, candidate: local.choice});
        }
      });
    }
    if (markBtn) markBtn.addEventListener('click', () => sendAction('mark'));
    if (fillBtn) fillBtn.addEventListener('click', () => {
      sendAction('fill', {custom: input ? input.value : '', candidate: local.choice});
    });
    if (sendBtn) sendBtn.addEventListener('click', () => {
      sendAction('send', {custom: input ? input.value : '', candidate: local.choice});
    });
  const readBtn = $('readBtn');
  if (readBtn) readBtn.addEventListener('click', () => {
    sendAction('read-selected');
  });
    const switchBtn = $('switchBtn');
    if (switchBtn) switchBtn.addEventListener('click', () => sendAction('switch'));
    const closeFeatureBtn = $('closeFeatureBtn');
    if (closeFeatureBtn) closeFeatureBtn.addEventListener('click', () => {
      stopSentMask();
      sendAction('close-feature');
    });
    const maskKeep = $('keepBtn'), maskClose = $('closeNowBtn');
    if (maskKeep) maskKeep.addEventListener('click', () => {
      stopSentMask();
      showToast('已保留该会话');
    });
    if (maskClose) maskClose.addEventListener('click', () => {
      const contact = local.maskContact;
      stopSentMask();
      if (contact) sendAction('ignore', {contact});
      showToast('已关闭该会话');
    });
    document.querySelectorAll('#tabs .tab').forEach((tab) => {
      tab.addEventListener('click', () => sendAction('select', {contact: tab.dataset.contact || ''}));
    });
    const head = document.querySelector('.head');
    if (head) head.addEventListener('mousedown', (ev) => {
      if (ev.target.closest('button, input')) return;
      post({type:'window', op:'drag'});
    });
    // ESC intentionally does nothing here: after choosing WeChat the reply
    // panel stays open until one of its own close controls is used.
    post({type:'wechat-ready'});
  });
  if (wv) {
    wv.addEventListener('message', (ev) => {
      let data = ev.data;
      if (typeof data === 'string') { try { data = JSON.parse(data); } catch(e) {} }
      if (!data) return;
    if (data.type === 'wechat-state') queueState(data);
    else if (data.type === 'wechat-toast') showToast(data.text || '');
    });
  }
})();
"""

GROUP_JS = r"""
(function(){
  const wv = window.chrome && window.chrome.webview;
  const post = (o) => { try { if (wv) wv.postMessage(o); } catch(e) {} };
  const $ = (id) => document.getElementById(id);
  let state = {status:'', mark:false, bound:false, sessions:[], active:null, sent:null};
  let local = {choice:null, lastActive:null, target:'不提醒', toastTimer:null,
    msgKey:'', tabsSig:'', msgsSig:'', targetsSig:'', candsSig:''};
  const input = $('customInput');
  const fillBtn = $('fillBtn');
  const sendBtn = $('sendBtn');
  const markBtn = $('markBtn');
  const PREFIX = '[大肥鱼代回] ';

  function showToast(text){
    const t = $('toast'); const label = $('toastText');
    if (!t) return;
    if (label) label.textContent = String(text || '');
    t.classList.add('show');
    clearTimeout(local.toastTimer);
    local.toastTimer = setTimeout(() => t.classList.remove('show'), 2000);
  }
  function setStatus(text){
    const box = document.querySelector('.status');
    if (!box) return;
    const raw = String(text || '');
    const shown = /^已接管/.test(raw) ? '已连接' : raw;
    const dot = box.querySelector('.dot');
    const label = box.querySelector('span:not(.dot)');
    if (label) label.textContent = shown;
    box.title = raw;
    if (dot) {
      const s = raw;
      dot.style.background = /失败|错误|没有找到/.test(s) ? 'var(--danger)'
        : (/已接管|已生成|已发送|已填入|已连接/.test(s) ? 'var(--success)'
          : 'var(--muted)');
    }
  }
  function activeGroups(){
    return (state.sessions || []).filter((s) => !!s.is_group);
  }
  function customText(){ return input ? input.value.trim() : ''; }
  function choiceReady(){
    if (customText()) return true;
    return local.choice !== null && local.choice !== undefined;
  }
  function syncButtons(){
    const ok = choiceReady();
    if (fillBtn) fillBtn.disabled = !ok;
    if (sendBtn) sendBtn.disabled = !ok;
  }
  function syncCustomPfx(){
    const chip = $('customPfx');
    if (!chip) return;
    const on = !!state.mark && (customText() !== '' || document.activeElement === input);
    chip.hidden = !on;
  }
  function syncHint(){
    const hint = $('hintText');
    if (!hint) return;
    hint.textContent = local.target && local.target !== '不提醒'
      ? ('填入后自动带 @' + local.target)
      : '填入后自己按回车';
  }
  function renderTabs(){
    const nav = $('tabs'); if (!nav) return;
    const sessions = activeGroups();
    const sig = JSON.stringify(sessions.map((s) => [s.contact || '',
      !!s.active, !!s.mentions_me, s.unread || 0]));
    if (sig === local.tabsSig) return;
    local.tabsSig = sig;
    nav.innerHTML = '';
    sessions.forEach((s) => {
      const b = document.createElement('div');
      b.className = 'tab';
      b.setAttribute('role', 'tab'); b.tabIndex = 0;
      b.setAttribute('aria-selected', String(!!s.active));
      b.dataset.contact = s.contact || '';
      const name = document.createElement('span');
      name.textContent = s.contact || '';
      b.appendChild(name);
      if (s.mentions_me) {
        const at = document.createElement('span');
        at.className = 'at'; at.textContent = '@我';
        b.appendChild(at);
      }
      if (s.unread > 0) {
        const badge = document.createElement('span');
        badge.className = 'badge'; badge.textContent = String(s.unread);
        b.appendChild(badge);
      }
      const x = document.createElement('span');
      x.className = 'x'; x.dataset.close = s.contact || '';
      x.setAttribute('role', 'button'); x.setAttribute('aria-label', '暂时忽略');
      x.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round"><path d="M18 6L6 18M6 6l12 12"/></svg>';
      b.appendChild(x);
      nav.appendChild(b);
    });
  }
  function appendMentionText(el, text){
    const raw = text == null ? '' : String(text);
    const re = /(@你|@我|@所有人)/g;
    let last = 0, match;
    while ((match = re.exec(raw)) !== null) {
      if (match.index > last) el.appendChild(document.createTextNode(raw.slice(last, match.index)));
      const span = document.createElement('span');
      span.className = 'mention'; span.textContent = match[0];
      el.appendChild(span);
      last = match.index + match[0].length;
    }
    if (last < raw.length) el.appendChild(document.createTextNode(raw.slice(last)));
  }
  function updateFade(el){
    if (!el) return;
    const atTop = el.scrollTop <= 2;
    const atBottom = el.scrollTop + el.clientHeight >= el.scrollHeight - 2;
    el.classList.toggle('at-top', atTop);
    el.classList.toggle('at-bottom', atBottom);
  }
  function renderMessages(){
    const box = $('msgs'); if (!box) return;
    const active = state.active;
    if (!active) {
      box.innerHTML = '';
      box.dataset.contact = '';
      local.msgsSig = '';
      local.msgKey = '';
      return;
    }
    const msgs = active.messages || [];
    const sig = JSON.stringify([active.contact || '',
      msgs.map((m) => [m.role || '', m.sender || '', m.text || '',
        m.time || ''])]);
    if (sig !== local.msgsSig) {
      local.msgsSig = sig;
      box.innerHTML = '';
      msgs.forEach((m, i) => {
        const d = document.createElement('div');
        const at = /@(?:你|我|所有人)/.test(String(m.text || ''));
        const last = i === msgs.length - 1;
        d.className = 'bubble' + (at ? ' at' : '') +
          (last && !at ? ' latest' : '');
        const who = document.createElement('div');
        who.className = 'who';
        const name = document.createElement('span');
        const role = m.role === 'self' ? 'self' : 'other';
        name.textContent = role === 'self' ? '我' : (m.sender || '群成员');
        const tm = document.createElement('span');
        tm.className = 'tm'; tm.textContent = m.time || '';
        who.appendChild(name); who.appendChild(tm);
        d.appendChild(who);
        appendMentionText(d, m.text || '');
        box.appendChild(d);
      });
    }
    const key = (active.contact || '') + '|' + msgs.length + '|' +
      (msgs.length ? (msgs[msgs.length - 1].text || '') : '');
    if (key !== local.msgKey) {
      local.msgKey = key;
      box.scrollTop = box.scrollHeight;
    }
    updateFade(box);
    $('unreadTag').textContent = (active.unread || 0) + ' 条';
    const wait = active.wait || '';
    $('waitText').textContent = active.mentions_me
      ? (wait.indexOf('已等待') === 0 ? ('@你 ' + wait) : wait)
      : wait;
  }
  function renderTargets(){
    const box = $('targets'); if (!box) return;
    const active = state.active;
    const senders = (active && active.targets) ? active.targets : [];
    const names = ['不提醒'];
    senders.forEach((name) => { if (name && !names.includes(name)) names.push(name); });
    if (!names.includes(local.target)) local.target = '不提醒';
    const sig = JSON.stringify([active ? (active.contact || '') : '',
      names, local.target]);
    if (sig === local.targetsSig) return;
    local.targetsSig = sig;
    box.innerHTML = '';
    const lb = document.createElement('span');
    lb.className = 'lb'; lb.textContent = '提醒谁';
    box.appendChild(lb);
    names.forEach((name) => {
      const b = document.createElement('button');
      b.type = 'button'; b.className = 'tchip';
      b.textContent = name; b.dataset.target = name;
      b.setAttribute('aria-pressed', String(name === local.target));
      box.appendChild(b);
    });
  }
  function renderCandidates(){
    const box = $('cands'); if (!box) return;
    const active = state.active;
    if (!active) {
      box.innerHTML = '';
      local.candsSig = '';
      return;
    }
    const typing = customText() !== '';
    const sig = JSON.stringify([active.contact || '', !!state.mark, typing,
      local.choice, local.target,
      (active.candidates || []).map((c) => c.text || '')]);
    if (sig === local.candsSig) return;
    local.candsSig = sig;
    box.innerHTML = '';
    (active.candidates || []).forEach((item, i) => {
      const b = document.createElement('button');
      b.type = 'button'; b.className = 'cand'; b.dataset.index = String(i);
      if (state.mark && local.target && local.target !== '不提醒') {
        b.setAttribute('aria-pressed', String(!typing && local.choice === i));
      } else {
        b.setAttribute('aria-pressed', String(!typing && local.choice === i));
      }
      const txt = document.createElement('span'); txt.className = 'txt';
      if (state.mark) {
        const pfx = document.createElement('span'); pfx.className = 'pfx';
        pfx.textContent = PREFIX; txt.appendChild(pfx);
      }
      if (local.target && local.target !== '不提醒') {
        const at = document.createElement('span'); at.className = 'pfx';
        at.textContent = '@' + local.target + ' '; txt.appendChild(at);
      }
      txt.appendChild(document.createTextNode(item.text || ''));
      b.appendChild(txt);
      box.appendChild(b);
    });
  }
  function renderBody(){
    const active = state.active;
    document.querySelectorAll('.body > .card').forEach((c) => {
      c.hidden = !active;
      c.style.display = active ? '' : 'none';
    });
    if (!active) return;
    renderTabs();
  }
  function applyState(data){
    if (!data) return;
    state = Object.assign({}, state, data);
    const active = state.active;
    const contact = active ? (active.contact || '') : '';
    if (contact !== local.lastActive) {
      local.lastActive = contact;
      if (input) input.value = '';
      local.choice = null;
      local.target = '不提醒';
    }
    if (input && customText() === '' && active) {
      local.choice = active.choice === undefined ? null : active.choice;
    }
    setStatus(state.status);
    if (markBtn) markBtn.setAttribute('aria-checked', String(!!state.mark));
    renderBody();
    renderMessages();
    renderTargets();
    renderCandidates();
    syncButtons();
    syncCustomPfx();
    syncHint();
  }
  // Keep clickable nodes alive between pointerdown and pointerup.  See the
  // single-chat script above for the same 500ms state-update guard.
  let pointerDown = false;
  let pendingState = null;
  let stateTimer = 0;
  let holdTimer = 0;
  function flushPendingState(){
    if (pointerDown || !pendingState) return;
    const data = pendingState;
    pendingState = null;
    applyState(data);
  }
  function queueState(data){
    pendingState = data;
    if (pointerDown) return;
    clearTimeout(stateTimer);
    stateTimer = setTimeout(flushPendingState, 0);
  }
  function releasePointer(){
    pointerDown = false;
    clearTimeout(holdTimer);
    if (!pendingState) return;
    clearTimeout(stateTimer);
    stateTimer = setTimeout(flushPendingState, 0);
  }
  document.addEventListener('pointerdown', (ev) => {
    if (ev.button !== 0) return;
    pointerDown = true;
    clearTimeout(holdTimer);
    holdTimer = setTimeout(() => {
      if (pointerDown) {
        pointerDown = false;
        flushPendingState();
      }
    }, 1800);
  }, true);
  document.addEventListener('pointerup', (ev) => {
    if (ev.button === 0) releasePointer();
  }, true);
  document.addEventListener('pointercancel', releasePointer, true);
  window.addEventListener('blur', releasePointer);
  function sendAction(action, payload){
    post(Object.assign({type:'wechat-action', action}, payload || {}));
  }
  document.addEventListener('DOMContentLoaded', () => {
    const msgsBox = $('msgs');
    if (msgsBox) msgsBox.addEventListener('scroll', () => updateFade(msgsBox));
    const nav = $('tabs');
    if (nav) {
      nav.addEventListener('click', (ev) => {
        const close = ev.target.closest('[data-close]');
        if (close) {
          ev.stopPropagation();
          sendAction('ignore', {contact: close.dataset.close || ''});
          showToast('已暂时忽略该会话');
          return;
        }
        const tab = ev.target.closest('.tab');
        if (tab) sendAction('select', {contact: tab.dataset.contact || ''});
      });
    }
    const targets = $('targets');
    if (targets) targets.addEventListener('click', (ev) => {
      const chip = ev.target.closest('.tchip');
      if (!chip) return;
      local.target = chip.dataset.target || '不提醒';
      renderTargets(); renderCandidates(); syncHint();
    });
    const cands = $('cands');
    if (cands) cands.addEventListener('click', (ev) => {
      const cand = ev.target.closest('.cand');
      if (!cand) return;
      const index = Number(cand.dataset.index);
      if (input) input.value = '';
      local.choice = index;
      renderCandidates(); syncButtons(); syncCustomPfx();
      sendAction('candidate', {index});
    });
    if (input) {
      input.addEventListener('input', () => {
        if (input.value.trim()) local.choice = null;
        else if (state.active && state.active.choice !== undefined) local.choice = state.active.choice;
        else local.choice = null;
        renderCandidates(); syncButtons(); syncCustomPfx();
      });
      input.addEventListener('focus', syncCustomPfx);
      input.addEventListener('blur', () => setTimeout(syncCustomPfx, 120));
      input.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter' && choiceReady()) {
          ev.preventDefault();
          sendAction('fill', {custom: input.value, candidate: local.choice, target: local.target});
        }
      });
    }
    if (markBtn) markBtn.addEventListener('click', () => sendAction('mark'));
    if (fillBtn) fillBtn.addEventListener('click', () => {
      sendAction('fill', {custom: input ? input.value : '', candidate: local.choice, target: local.target});
    });
    if (sendBtn) sendBtn.addEventListener('click', () => {
      sendAction('send', {custom: input ? input.value : '', candidate: local.choice, target: local.target});
    });
    const switchBtn = $('switchBtn');
    if (switchBtn) switchBtn.addEventListener('click', () => sendAction('switch'));
    const closeFeatureBtn = $('closeFeatureBtn');
    if (closeFeatureBtn) closeFeatureBtn.addEventListener('click', () => {
      sendAction('close-feature');
    });
    const head = document.querySelector('.head');
    if (head) head.addEventListener('mousedown', (ev) => {
      if (ev.target.closest('button, input')) return;
      post({type:'window', op:'drag'});
    });
    // ESC intentionally does nothing here: after choosing WeChat the reply
    // panel stays open until one of its own close controls is used.
    post({type:'wechat-ready'});
  });
  if (wv) {
    wv.addEventListener('message', (ev) => {
      let data = ev.data;
      if (typeof data === 'string') { try { data = JSON.parse(data); } catch(e) {} }
      if (!data) return;
    if (data.type === 'wechat-state') queueState(data);
    else if (data.type === 'wechat-toast') showToast(data.text || '');
    });
  }
})();
"""


def build(source_name: str, output_name: str, js: str) -> None:
    text = (WEBUI / source_name).read_text(encoding="utf-8")
    styles = re.findall(r"<style[^>]*>(.*?)</style>", text, re.S | re.I)
    start = text.lower().find("<body")
    end = text.lower().rfind("</body>")
    body_open = re.match(r"<body[^>]*>", text[start:], re.S | re.I).group(0)
    body = text[start + len(body_open):end]
    body = re.sub(r"<script[^>]*>.*?</script>", "", body, flags=re.S | re.I)
    html = (
        "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=900,height=480\">"
        "<title>微信回复助手</title><style>" + "\n".join(styles) +
        "</style><style>\n"
        "/* Keep the source label intact; wrap only the reply text. */\n"
        ".cand .txt { flex: 1 1 auto; min-width: 0; white-space: normal; overflow-wrap: anywhere; }\n"
        ".cand .pfx { white-space: nowrap; }\n"
        "</style></head>" + body_open + body +
        "<script>" + js + "</script></body></html>"
    )
    (WEBUI / output_name).write_text(html, encoding="utf-8")
    print("built", WEBUI / output_name)


if __name__ == "__main__":
    build("wechat-reply-panel.html", "wechat-live.html", JS)
    build("wechat-reply-group.html", "wechat-group-live.html", GROUP_JS)
