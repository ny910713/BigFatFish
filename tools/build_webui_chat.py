"""Generate the live WebView2 chat page from the chat design draft."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEBUI = ROOT / "webui"

CSS = """
.window.chat-window{width:100vw!important;height:100vh!important;
  max-width:none!important;max-height:none!important;min-width:0;min-height:0}
.message-image img{display:block;width:100%;height:auto;max-height:360px;object-fit:contain}
.attach-thumb img{display:block;width:100%;height:100%;object-fit:cover}
.attach-doc-thumb{width:76px;height:56px;border-radius:5px;border:1px solid var(--line);
  background:var(--card);display:flex;align-items:center;justify-content:center}
.attach-doc-thumb svg{width:30px;height:30px;color:var(--muted)}
.chat-profile-actions .btn[data-clear]{color:var(--muted)}
.msg-context{position:fixed;z-index:200;min-width:148px;padding:4px;
  background:var(--card);color:var(--text);border:1px solid var(--line);
  border-radius:8px;box-shadow:0 10px 28px rgba(0,0,0,.18);font-size:12px}
.msg-context button{display:block;width:100%;padding:7px 10px;border:0;
  background:transparent;color:var(--text);text-align:left;border-radius:5px;
  cursor:pointer;font-size:12px}
.msg-context button:hover{background:var(--card-soft);color:var(--accent)}
.msg-context button.danger:hover{background:var(--danger-soft);color:var(--danger)}
.msg-controls .msg-link:disabled{opacity:.4;cursor:default}
.msg-controls .msg-link.playing{color:var(--primary);font-weight:600}
"""

JS = r"""
(function(){
  const wv = window.chrome && window.chrome.webview;
  const post = (obj) => { try { if (wv) wv.postMessage(obj); } catch(e) {} };
  const messages = document.getElementById('messages');
  const input = document.getElementById('chatInput');
  const parseBtn = document.getElementById('parseBtn');
  const parseMenu = document.getElementById('parseMenu');
  const voiceBtn = document.getElementById('voiceBtn');
  const sendBtn = document.getElementById('sendBtn');
  if (voiceBtn) voiceBtn.style.display = 'none';
  const avatarSrc = () => window.__dshAvatarSrc ||
    (document.querySelector('#messages .msg.pet .avatar img') || {}).src || '';
  let typingRow = null, typingBubble = null, typingControls = null;
  let busy = false, attachment = null;
  let speakingText = null;
  const parseKinds = ['document', 'image', 'screenshot'];

  function esc(s){return String(s == null ? '' : s).replace(/[&<>"']/g, c => (
    {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
  function scrollBottom(){
    if (!messages) return;
    requestAnimationFrame(() => { messages.scrollTop = messages.scrollHeight; });
  }
  function nearBottom(){
    if (!messages) return true;
    return (messages.scrollHeight - messages.scrollTop - messages.clientHeight) < 80;
  }
  function svg(paths, size){
    const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    s.setAttribute('viewBox', '0 0 24 24');
    s.setAttribute('fill', 'none');
    s.setAttribute('stroke', 'currentColor');
    s.setAttribute('stroke-width', '1.8');
    s.setAttribute('stroke-linecap', 'round');
    s.setAttribute('stroke-linejoin', 'round');
    if (size) { s.setAttribute('width', size); s.setAttribute('height', size); }
    paths.forEach((d) => {
      const p = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      p.setAttribute('d', d); s.appendChild(p);
    });
    return s;
  }
  function addPetControls(row, text){
    if (!row) return;
    const body = row.querySelector('.msg-body');
    if (!body) return;
    let controls = row.querySelector('.msg-controls');
    if (!controls) {
      controls = document.createElement('div'); controls.className = 'msg-controls';
      body.appendChild(controls);
    }
    if (!controls.querySelector('[data-replay]')) {
      const btn = document.createElement('button');
      btn.className = 'msg-link'; btn.type = 'button';
      btn.dataset.replay = String(text || '');
      btn.textContent = '聆听';
      controls.appendChild(btn);
    }
  }
  function ensureControls(row){
    const body = row && row.querySelector('.msg-body');
    if (!body) return null;
    let controls = row.querySelector('.msg-controls');
    if (!controls) {
      controls = document.createElement('div'); controls.className = 'msg-controls';
      body.appendChild(controls);
    }
    return controls;
  }
  function refreshPager(row){
    const pages = row && row._pages;
    if (!pages || !pages.length) return;
    const index = row._pageIndex || 0;
    const bubble = row.querySelector('.bubble');
    if (bubble) bubble.textContent = pages[index];
    const pager = row.querySelector('.pager');
    if (pager) {
      const count = pager.querySelector('.page-count');
      if (count) count.textContent = (index + 1) + '/' + pages.length;
      pager.querySelectorAll('[data-page]').forEach((btn) => {
        btn.disabled = btn.dataset.page === 'prev' ? index <= 0 : index >= pages.length - 1;
      });
    }
    const replay = row.querySelector('[data-replay]');
    if (replay) replay.dataset.replay = pages[index];
  }
  function addPager(row, pages){
    if (!row || !pages || pages.length <= 1) return;
    const controls = ensureControls(row);
    if (!controls) return;
    row._pages = pages.slice();
    row._pageIndex = 0;
    const pager = document.createElement('span');
    pager.className = 'pager';
    const prev = document.createElement('button');
    prev.type = 'button'; prev.className = 'msg-link';
    prev.dataset.page = 'prev'; prev.textContent = '上一页';
    const count = document.createElement('span');
    count.className = 'page-count'; count.textContent = '1/' + pages.length;
    const next = document.createElement('button');
    next.type = 'button'; next.className = 'msg-link';
    next.dataset.page = 'next'; next.textContent = '下一页';
    pager.appendChild(prev); pager.appendChild(count); pager.appendChild(next);
    controls.appendChild(pager);
    refreshPager(row);
  }
  function addMessage(m){
    if (!messages) return null;
    const stick = nearBottom();
    const role = m.role === 'user' ? 'user' : 'pet';
    const row = document.createElement('div');
    row.className = 'msg ' + role;
    if (m.id) row.dataset.historyId = String(m.id);
    const petAvatar = role === 'pet' ? avatarSrc() : '';
    if (petAvatar) {
      const avatar = document.createElement('div'); avatar.className = 'avatar';
      const img = document.createElement('img'); img.src = petAvatar; img.alt = '';
      avatar.appendChild(img); row.appendChild(avatar);
    }
    const body = document.createElement('div'); body.className = 'msg-body';
    const pageList = Array.isArray(m.pages) ? m.pages : null;
    if (m.text) {
      const bubble = document.createElement('div'); bubble.className = 'bubble';
      bubble.textContent = (pageList && pageList.length) ? pageList[0] : m.text;
      bubble.style.whiteSpace = 'pre-wrap';
      body.appendChild(bubble);
    }
    if (m.image) {
      const wrap = document.createElement('div'); wrap.className = 'message-image';
      const img = document.createElement('img'); img.alt = '';
      img.addEventListener('load', () => {
        if (!messages || !messages.contains(img)) return;
        if (stick || messages.lastElementChild === row) {
          scrollBottom();
          setTimeout(scrollBottom, 80);
        }
      });
      img.src = m.image;
      wrap.appendChild(img); body.appendChild(wrap);
    }
    row.appendChild(body);
    if (role === 'pet' && m.text && !m.typing) addPetControls(row, m.text);
    if (pageList && pageList.length > 1) addPager(row, pageList);
    messages.appendChild(row);
    if (stick) scrollBottom();
    return row;
  }
  function typingBubbleText(text){
    if (!typingBubble) return;
    typingBubble.textContent = text == null ? '' : String(text);
    typingBubble.style.whiteSpace = 'pre-wrap';
  }
  function showTyping(){
    if (typingRow) return;
    typingRow = addMessage({role:'pet', text:'·', typing:true});
    typingBubble = typingRow ? typingRow.querySelector('.bubble') : null;
    scrollBottom();
  }
  function finishPet(text, id){
    if (typingRow) {
      typingBubbleText(text);
      typingRow.classList.remove('typing');
      if (id) typingRow.dataset.historyId = String(id);
      addPetControls(typingRow, text);
      typingRow = null; typingBubble = null; typingControls = null;
      scrollBottom();
      return;
    }
    addMessage({role:'pet', text, id});
  }
  function setBusy(value){
    busy = !!value;
    if (sendBtn) {
      sendBtn.disabled = busy;
      sendBtn.textContent = busy ? '…' : '发送';
    }
  }
  function sendText(){
    if (busy || !input) return;
    const text = input.value;
    if (!text.trim() && !attachment) return;
    post({type:'chat-send', text});
    if (parseMenu) parseMenu.classList.remove('is-open');
  }
  function setAttachment(a){
    const composer = document.querySelector('.chat-composer');
    if (!composer) return;
    const old = composer.querySelector('.attach-bar');
    if (old) old.remove();
    attachment = null;
    if (!a || !a.kind || a.kind === 'none') {
      document.querySelectorAll('#parseMenu .parse-item').forEach(
        (btn) => btn.classList.remove('selected'));
      if (input) input.placeholder = '请输入...';
      scrollBottom();
      return;
    }
    attachment = a;
    const bar = document.createElement('div'); bar.className = 'attach-bar';
    if (a.kind === 'image') {
      const thumb = document.createElement('div'); thumb.className = 'attach-thumb';
      if (a.preview) {
        const img = document.createElement('img'); img.src = a.preview; img.alt = '';
        thumb.appendChild(img);
      }
      bar.appendChild(thumb);
    } else if ((a.label || '').toUpperCase() === 'PDF') {
      const thumb = document.createElement('div');
      thumb.className = 'attach-thumb pdf-thumb';
      thumb.innerHTML = '<div class="pdf-page"><div class="pdf-lines"></div></div>';
      bar.appendChild(thumb);
    } else {
      const thumb = document.createElement('div'); thumb.className = 'attach-doc-thumb';
      thumb.appendChild(svg([
        'M7 3h7l4 4v14H7Z', 'M14 3v4h4', 'M9 12h6', 'M9 16h5'
      ]));
      bar.appendChild(thumb);
    }
    const meta = document.createElement('div'); meta.className = 'attach-meta';
    const strong = document.createElement('strong'); strong.textContent = a.name || '';
    const span = document.createElement('span');
    let sub = (a.label || '附件') + ' · ';
    if (a.kind === 'image') sub += '输入分析要求后发送';
    else sub += (a.ready ? '已读取' : (a.error ? '读取失败' : '读取中…')) + ' · 输入要求后发送';
    span.textContent = sub;
    meta.appendChild(strong); meta.appendChild(span); bar.appendChild(meta);
    if ((a.label || '').toUpperCase() === 'PDF') {
      const badge = document.createElement('span'); badge.className = 'badge primary';
      badge.textContent = 'PDF'; bar.appendChild(badge);
    }
    if (input) {
      if (a.kind === 'image') {
        input.placeholder = '输入图片说明，或直接发送使用默认分析要求…';
      } else if ((a.label || '').toUpperCase() === 'PDF') {
        input.placeholder = '输入 PDF 解析要求，或直接发送使用默认要求…';
      } else {
        input.placeholder = '输入文档学习要求，或直接发送使用默认要求…';
      }
    }
    const remove = document.createElement('button');
    remove.className = 'icon-btn'; remove.type = 'button';
    remove.dataset.removeAttachment = '1';
    remove.appendChild(svg(['M6 6l12 12M18 6L6 18'], 14));
    bar.appendChild(remove);
    composer.insertBefore(bar, composer.querySelector('textarea'));
    let selected = 0;
    if ((a.label || '') === '截图') selected = 2;
    else if (a.kind === 'image') selected = 1;
    document.querySelectorAll('#parseMenu .parse-item').forEach((btn, i) => {
      btn.classList.toggle('selected', i === selected);
    });
    scrollBottom();
  }
  function showToast(text){
    const el = document.getElementById('toast'); if (!el) return;
    el.textContent = text || '';
    el.classList.add('show');
    clearTimeout(window.__chatToast);
    window.__chatToast = setTimeout(() => el.classList.remove('show'), 1600);
  }
  function setVoiceState(listening){
    if (!voiceBtn) return;
    const wasListening = voiceBtn.classList.contains('listening');
    voiceBtn.classList.toggle('listening', !!listening);
    voiceBtn.textContent = listening ? '收音中' : '语音';
    if (input) {
      input.disabled = !!listening;
      if (!listening && wasListening) {
        try { input.focus(); } catch (e) {}
      }
    }
  }
  function applySpeakingState(){
    document.querySelectorAll('[data-replay]').forEach((btn) => {
      const on = speakingText !== null && btn.dataset.replay === speakingText;
      btn.classList.toggle('playing', on);
      btn.textContent = on ? '播放中' : '聆听';
    });
  }
  function setSpeaking(text, playing){
    if (playing) speakingText = String(text || '');
    else if (text == null || speakingText === String(text || '')) speakingText = null;
    applySpeakingState();
  }

  if (messages) messages.innerHTML = '';
  document.addEventListener('DOMContentLoaded', () => {
    if (messages) messages.innerHTML = '';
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
    if (parseBtn && parseMenu) {
      parseBtn.addEventListener('click', (ev) => {
        ev.stopPropagation();
        parseMenu.classList.toggle('is-open');
      });
      document.addEventListener('click', (ev) => {
        if (!ev.target.closest('.parse-wrap')) parseMenu.classList.remove('is-open');
      });
    }
    document.querySelectorAll('#parseMenu .parse-item').forEach((btn, i) => {
      btn.addEventListener('click', (ev) => {
        ev.preventDefault();
        post({type:'chat-parse', kind: parseKinds[i] || 'document'});
        if (parseMenu) parseMenu.classList.remove('is-open');
      });
    });
    if (sendBtn) sendBtn.addEventListener('click', sendText);
    if (input) input.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter' && !ev.ctrlKey && !ev.shiftKey && !ev.isComposing) {
        ev.preventDefault(); sendText();
      }
    });
    if (voiceBtn) voiceBtn.addEventListener('click', () => {
      post({type:'chat-voice-toggle', value: input ? input.value : ''});
    });
    document.querySelectorAll('.chat-profile-actions .btn').forEach((btn) => {
      const label = (btn.textContent || '').trim();
      if (label === '清空') {
        btn.addEventListener('click', () => post({type:'chat-clear'}));
      } else if (label === '设置') {
        btn.addEventListener('click', () => post({type:'chat-settings'}));
      }
    });
    if (messages) messages.addEventListener('click', (ev) => {
      const pageBtn = ev.target.closest('[data-page]');
      if (pageBtn) {
        const row = pageBtn.closest('.msg');
        if (row && row._pages) {
          const delta = pageBtn.dataset.page === 'next' ? 1 : -1;
          row._pageIndex = Math.max(0, Math.min(row._pages.length - 1,
            (row._pageIndex || 0) + delta));
          refreshPager(row);
        }
        return;
      }
      const replay = ev.target.closest('[data-replay]');
      if (replay) {
        const text = replay.dataset.replay || '';
        if (replay.classList.contains('playing')) {
          setSpeaking(text, false);
          post({type:'chat-stop-speech'});
        } else {
          setSpeaking(text, true);
          post({type:'chat-replay', text});
        }
      }
    });
    let msgContext = null;
    function hideMessageContext(){
      if (msgContext) { msgContext.remove(); msgContext = null; }
    }
    function copyText(text){
      const done = () => showToast('已复制到剪贴板');
      const fallback = () => {
        const ta = document.createElement('textarea');
        ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
        document.body.appendChild(ta); ta.select();
        try { document.execCommand('copy'); done(); } catch (e) {}
        ta.remove();
      };
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(done, fallback);
        return;
      }
      fallback();
    }
    function openMessageContext(ev, row){
      hideMessageContext();
      const id = row.dataset.historyId || '';
      const bubble = row.querySelector('.bubble');
      const text = bubble ? (bubble.textContent || '') : '';
      const selection = window.getSelection ? window.getSelection() : null;
      const selected = selection ? String(selection.toString() || '').trim() : '';
      const selectionInRow = selected && selection.anchorNode
        ? row.contains(selection.anchorNode) : false;
      const copyValue = selectionInRow ? selected : text;
      const menu = document.createElement('div');
      menu.className = 'msg-context';
      const item = (label, fn, danger) => {
        const b = document.createElement('button');
        b.type = 'button'; b.textContent = label;
        if (danger) b.className = 'danger';
        b.addEventListener('click', () => { hideMessageContext(); fn(); });
        menu.appendChild(b);
      };
      if (copyValue) {
        item(selectionInRow ? '复制选中文字' : '复制文字', () => copyText(copyValue));
      }
      if (row.classList.contains('pet') && text) {
        item('复读这条回复', () => post({type:'chat-replay', text}));
      }
      if (id) {
        item('删除这条消息', () => post({type:'chat-delete', id}), true);
      }
      if (!menu.children.length) return;
      document.body.appendChild(menu);
      const rect = menu.getBoundingClientRect();
      menu.style.left = Math.max(8, Math.min(ev.clientX,
        window.innerWidth - rect.width - 8)) + 'px';
      menu.style.top = Math.max(8, Math.min(ev.clientY,
        window.innerHeight - rect.height - 8)) + 'px';
      msgContext = menu;
    }
    if (messages) {
      messages.addEventListener('contextmenu', (ev) => {
        const row = ev.target.closest('.msg');
        if (!row) return;
        ev.preventDefault();
        openMessageContext(ev, row);
      });
      messages.addEventListener('scroll', hideMessageContext);
    }
    document.addEventListener('click', hideMessageContext);
    document.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape') hideMessageContext();
    });
    document.addEventListener('click', (ev) => {
      if (ev.target.closest && ev.target.closest('[data-remove-attachment]')) {
        post({type:'chat-attachment-remove'});
      }
    });
    post({type:'chat-ready'});
  });
  if (wv) {
    wv.addEventListener('message', (ev) => {
      let data = ev.data;
      if (typeof data === 'string') { try { data = JSON.parse(data); } catch (e) {} }
      if (!data) return;
      switch (data.type) {
        case 'chat-history':
          {
          const nearBottom = !messages || (messages.scrollTop + messages.clientHeight >= messages.scrollHeight - 4);
          const oldTop = messages ? messages.scrollTop : 0;
          if (messages) messages.innerHTML = '';
          typingRow = null; typingBubble = null;
          speakingText = null;
          (data.messages || []).forEach(addMessage);
          applySpeakingState();
          if (nearBottom) scrollBottom();
          else if (messages) requestAnimationFrame(() => {
            messages.scrollTop = Math.min(oldTop, messages.scrollHeight);
          });
          }
          break;
        case 'chat-message':
          if (data.role === 'pet' && Array.isArray(data.pages) && data.pages.length > 1) {
            if (typingRow) { typingRow.remove(); typingRow = null; typingBubble = null; }
            addMessage(data);
          } else if (data.role === 'pet' && typingRow && data.image) {
            typingRow.remove(); typingRow = null; typingBubble = null; addMessage(data);
          } else if (data.role === 'pet' && typingRow) {
            finishPet(data.text || '', data.id || '');
          } else {
            finishPetIfNeeded(); addMessage(data);
          }
          break;
        case 'chat-stream':
          showTyping(); typingBubbleText(data.text || '');
          break;
        case 'chat-typing':
          showTyping(); break;
        case 'chat-busy':
          setBusy(data.value);
          break;
        case 'chat-attachment':
          setAttachment(data);
          break;
        case 'chat-toast':
          showToast(data.text);
          break;
        case 'chat-scroll':
          scrollBottom(); break;
        case 'chat-voice-state':
          setVoiceState(data.listening); break;
        case 'chat-speaking':
          setSpeaking(data.text || '', !!data.playing); break;
        case 'chat-voice-available':
          if (voiceBtn) {
            voiceBtn.style.display = data.available ? '' : 'none';
            if (!data.available) setVoiceState(false);
          }
          break;
        case 'chat-voice-resume':
          if (input) post({type:'chat-voice-toggle', value: input.value});
          break;
        case 'chat-input-clear':
          if (input) input.value = '';
          if (input && !input.disabled) input.focus();
          break;
        case 'chat-input-text':
          if (input) {
            input.value = data.text || '';
            if (!input.disabled) {
              input.focus();
              try {
                const end = input.value.length;
                input.setSelectionRange(end, end);
              } catch (e) {}
            }
          }
          break;
      }
    });
  }
  function finishPetIfNeeded(){ typingRow = null; typingBubble = null; }
  window.DSH = {addMessage, setAttachment};
})();
"""


def main() -> int:
    source = WEBUI / "chat.html"
    if not source.is_file():
        raise SystemExit("missing generated chat.html")
    text = source.read_text(encoding="utf-8")
    styles = re.findall(r"<style[^>]*>(.*?)</style>", text, re.S | re.I)
    start = text.lower().find("<body")
    end = text.lower().rfind("</body>")
    if start < 0 or end < 0:
        raise SystemExit("missing body")
    body_match = re.match(r"<body[^>]*>", text[start:], re.S | re.I)
    body_open = body_match.group(0) if body_match else "<body>"
    body = text[start + len(body_open):end]
    body = re.sub(r"<script[^>]*>.*?</script>", "", body, flags=re.S | re.I)
    html = (
        "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=470,height=734\"><title>大肥鱼</title>"
        "<style>" + "\n".join(styles) + "</style><style>" + CSS + "</style></head>"
        + body_open + body + "<script>" + JS + "</script></body></html>"
    )
    target = WEBUI / "chat-live.html"
    target.write_text(html, encoding="utf-8")
    print("built", target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
