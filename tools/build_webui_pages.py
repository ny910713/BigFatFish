"""Generate standalone WebView2 pages from the PC design HTML files.

The design files are full desktop mockups (1440x900 stage with a floating
window).  Each generated page keeps the design's own CSS, DOM and scripts,
but crops the viewport to the window that will be hosted by
BigFatFishWebHost.exe.  This keeps the page pixel-identical to the design.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from webui_css import strip_mobile_media

ROOT = Path(__file__).resolve().parent.parent
DESIGN = ROOT / "design" / "UI"
OUT = ROOT / "webui"

# These pages are opened as transparent modal overlays on top of the live
# settings window.  Their design-draft settings page must stay hidden.
OVERLAY_PAGE_IDS = {
    "settings-gpu-switch",
    "settings-control-add",
    "settings-persona-add",
    "settings-persona-preview",
    "settings-reminder",
    "settings-pair-qr",
    "settings-pair-confirm",
}

# The design's custom <select> implementation builds its option list only once.
# Python changes several selects dynamically (GPU cards, voice engine, ...), so
# rebuild the visible dropdown from the native select whenever it is opened and
# keep its label in sync.  This also restores the 1.0 slider step rules.
CUSTOM_CONTROLS_SHIM = r"""<script>
(() => {
  const sliderSteps = {
    scaleOut: 5, bubbleOut: 5, secondsOut: 5, actionOut: 5, volumeOut: 5,
    rateOut: 1, halfOut: 1, dailyOut: 1, recallOut: 1,
    intervalOut: 5, cooldownOut: 5, chanceOut: 5, bonusOut: 5,
    maxbonusOut: 5, cpuCoreOut: 1, memoryOut: 512, gpuMemOut: 512,
  };
  let menu = null;
  let activeWrapper = null;

  function setupSliderRules() {
    document.querySelectorAll('input[type="range"][data-out]').forEach((el) => {
      const step = sliderSteps[el.dataset.out];
      if (step != null && el.step !== String(step)) el.step = String(step);
      if (el.dataset.out !== 'rateOut') return;
      const out = document.getElementById('rateOut');
      const format = () => {
        if (!out) return;
        const value = Number(el.value) || 0;
        out.textContent = (value >= 0 ? '+' : '') + String(value);
      };
      el.addEventListener('input', format);
      format();
    });
  }

  function ensureMenu() {
    if (menu) return menu;
    menu = document.createElement('div');
    menu.id = 'dsh-select-menu';
    menu.className = 'dropdown-panel custom-portal';
    menu.setAttribute('role', 'listbox');
    menu.style.display = 'none';
    menu.style.zIndex = '1200';
    document.body.appendChild(menu);
    return menu;
  }

  function syncOne(wrapper) {
    const select = wrapper.querySelector('select');
    const trigger = wrapper.querySelector(':scope > .custom-select-trigger');
    if (!select || !trigger) return;
    const label = trigger.querySelector('span');
    if (label) {
      const option = select.selectedIndex >= 0
        ? select.options[select.selectedIndex] : null;
      label.textContent = option ? option.textContent : '';
    }
    trigger.setAttribute('aria-expanded',
      menu && menu.style.display === 'block' && activeWrapper === wrapper
        ? 'true' : 'false');
  }

  function closeMenu() {
    if (menu) menu.style.display = 'none';
    if (activeWrapper) {
      const trigger = activeWrapper.querySelector(':scope > .custom-select-trigger');
      if (trigger) trigger.setAttribute('aria-expanded', 'false');
    }
    activeWrapper = null;
  }

  function openMenu(wrapper) {
    const select = wrapper.querySelector('select');
    const trigger = wrapper.querySelector(':scope > .custom-select-trigger');
    if (!select || !trigger) return;
    if (activeWrapper === wrapper && menu && menu.style.display === 'block') {
      closeMenu();
      return;
    }
    closeMenu();
    const panel = ensureMenu();
    panel.textContent = '';
    Array.from(select.options).forEach((option, index) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'dropdown-option' +
        (index === select.selectedIndex ? ' selected' : '');
      button.setAttribute('role', 'option');
      const text = document.createElement('span');
      text.textContent = option.textContent;
      const tick = document.createElement('span');
      tick.className = 'tick';
      tick.textContent = '✓';
      button.appendChild(text);
      button.appendChild(tick);
      button.addEventListener('click', (event) => {
        event.preventDefault();
        event.stopPropagation();
        select.selectedIndex = index;
        select.dispatchEvent(new Event('input', {bubbles: true}));
        select.dispatchEvent(new Event('change', {bubbles: true}));
        syncOne(wrapper);
        closeMenu();
      });
      panel.appendChild(button);
    });
    const rect = trigger.getBoundingClientRect();
    panel.style.width = rect.width + 'px';
    panel.style.left = rect.left + 'px';
    panel.style.maxHeight = '222px';
    panel.style.display = 'block';
    const height = Math.min(panel.offsetHeight, 222);
    const below = rect.bottom + 4;
    panel.style.top = (below + height > window.innerHeight - 8
      ? Math.max(8, rect.top - height - 4) : below) + 'px';
    activeWrapper = wrapper;
    trigger.setAttribute('aria-expanded', 'true');
  }

  function syncAll() {
    document.querySelectorAll('.custom-select').forEach(syncOne);
  }

  function initCustomSelects() {
    document.querySelectorAll('.custom-select').forEach((wrapper) => {
      const select = wrapper.querySelector('select');
      if (!select) return;
      if (!wrapper.dataset.dshCustomSelect) {
        wrapper.querySelectorAll(':scope > .custom-select-trigger')
          .forEach((old) => old.remove());
        const trigger = document.createElement('button');
        trigger.type = 'button';
        trigger.className = 'custom-select-trigger';
        trigger.setAttribute('aria-haspopup', 'listbox');
        trigger.setAttribute('aria-expanded', 'false');
        const label = document.createElement('span');
        const chev = document.createElement('span');
        chev.className = 'chev';
        chev.textContent = '▾';
        trigger.appendChild(label);
        trigger.appendChild(chev);
        trigger.addEventListener('click', (event) => {
          event.preventDefault();
          event.stopPropagation();
          openMenu(wrapper);
        });
        wrapper.appendChild(trigger);
        select.addEventListener('change', () => syncOne(wrapper));
        new MutationObserver(() => syncOne(wrapper)).observe(select, {
          childList: true, subtree: true, characterData: true,
        });
        wrapper.dataset.dshCustomSelect = '1';
      }
      syncOne(wrapper);
    });
  }

  window.__dshSyncCustomSelects = syncAll;
  function init() {
    setupSliderRules();
    initCustomSelects();
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
</script>"""

WINDOW_PAGES = [
    # (design file, selector, width, height, page id)
    ("settings-overview.html", ".window.settings-window", 960, 740, "settings-overview"),
    ("settings-appearance.html", ".window.settings-window", 960, 740, "settings-appearance"),
    ("settings-model.html", ".window.settings-window", 960, 740, "settings-model"),
    ("settings-model-gpu.html", ".window.settings-window", 960, 740, "settings-model-gpu"),
    ("settings-model-download.html", ".window.settings-window", 960, 740, "settings-model-download"),
    ("settings-gpu-switch.html", ".window.settings-window", 960, 740, "settings-gpu-switch"),
    ("settings-control.html", ".window.settings-window", 960, 740, "settings-control"),
    ("settings-control-add.html", ".window.settings-window", 960, 740, "settings-control-add"),
    ("settings-memory.html", ".window.settings-window", 960, 740, "settings-memory"),
    ("settings-about.html", ".window.settings-window", 960, 740, "settings-about"),
    ("settings-reminder.html", ".window.settings-window", 960, 740, "settings-reminder"),
    ("settings-reminder-fixed.html", ".window.settings-window", 960, 740, "settings-reminder-fixed"),
    ("settings-persona-add.html", ".window.settings-window", 960, 740, "settings-persona-add"),
    ("settings-persona-preview.html", ".window.settings-window", 960, 740, "settings-persona-preview"),
    ("settings-pair-qr.html", ".window.settings-window", 960, 740, "settings-pair-qr"),
    ("settings-pair-confirm.html", ".window.settings-window", 960, 740, "settings-pair-confirm"),
    ("chat.html", ".window.chat-window", 470, 734, "chat"),
    ("chat-parse.html", ".window.chat-window", 470, 734, "chat-parse"),
    ("chat-pdf.html", ".window.chat-window", 470, 734, "chat-pdf"),
    ("game-rps.html", ".window.game-window", 520, 540, "game-rps"),
    ("game-rps-result.html", ".window.game-window", 520, 540, "game-rps-result"),
    ("game-dice.html", ".window.game-window", 520, 560, "game-dice"),
    ("game-dice-result.html", ".window.game-window", 520, 560, "game-dice-result"),
    ("game-ttt.html", ".window.game-window", 600, 820, "game-ttt"),
    ("game-mines.html", ".window.game-window", 540, 720, "game-mines"),
    ("game-sudoku.html", ".window.game-window", 600, 820, "game-sudoku"),
    ("game-number.html", ".window.game-window", 470, 420, "game-number"),
]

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
  window.addEventListener('unhandledrejection', (e) => post({type:'error', message: String(e.reason || e)}));
  window.DSH = {
    post,
    applyState(state) { window.dispatchEvent(new CustomEvent('dsh-apply-state', {detail: state})); }
  };
  window.__dshLocalUsage = null;
  window.__dshSelectedGpuVramMb = null;
  if (window.chrome && window.chrome.webview) {
    window.chrome.webview.addEventListener('message', (ev) => {
      let data = ev.data;
      if (typeof data === 'string') { try { data = JSON.parse(data); } catch (e) {} }
      window.dispatchEvent(new CustomEvent('dsh-message', {detail: data}));
    });
  }
  document.addEventListener('DOMContentLoaded', () => {
    // The design binds its switch toggles once at load.  The host rebuilds
    // the reminder and persona lists later, so bind those inserted switches
    // as well; otherwise a click would post the old aria-pressed value.
    const bindDynamicSwitch = (sw) => {
      if (!sw || sw.dataset.dshDynamicSwitch === '1') return;
      sw.dataset.dshDynamicSwitch = '1';
      sw.addEventListener('click', () => {
        sw.setAttribute('aria-pressed',
          sw.getAttribute('aria-pressed') === 'true' ? 'false' : 'true');
      });
    };
    new MutationObserver((records) => {
      records.forEach((record) => {
        record.addedNodes.forEach((node) => {
          if (!(node instanceof Element)) return;
          if (node.matches('.switch')) bindDynamicSwitch(node);
          node.querySelectorAll('.switch').forEach(bindDynamicSwitch);
        });
      });
    }).observe(document.body, {childList: true, subtree: true});
    if (!document.getElementById('dsh-svc-progress-style')) {
      const style = document.createElement('style');
      style.id = 'dsh-svc-progress-style';
      style.textContent =
        '.svc-progress-track{position:absolute;left:0;right:0;bottom:0;' +
        'height:3px;background:color-mix(in srgb,var(--success) 16%,transparent);' +
        'pointer-events:none}' +
        '.svc-row .svc-progress{height:3px;bottom:0;border-radius:0}' +
        '.mdl-row{position:relative;overflow:hidden}' +
        '.mdl-row>.mdl-progress-track{position:absolute;left:-1px;right:-1px;' +
        'bottom:-1px;height:2px;display:none;pointer-events:none;' +
        'background:color-mix(in srgb,var(--success) 16%,transparent)}' +
        '.mdl-row.is-downloading>.mdl-progress-track{display:block}' +
        '.mdl-progress{display:block;height:100%;width:0;background:var(--success);' +
        'border-radius:0 2px 2px 0;transition:width .35s var(--ease,ease)}';
      document.head.appendChild(style);
    }
    const assignId = (el, id) => { if (el && !el.id) el.id = id; };
    const onlineFields = document.querySelectorAll('#onlineModeSettings .field-line input');
    assignId(onlineFields[0], 'onlineBaseUrl');
    assignId(onlineFields[1], 'onlineModel');
    const onlineButtons = document.querySelectorAll('#onlineModeSettings .online-actions .btn');
    assignId(onlineButtons[1], 'testOnlineBtn');
    const localFields = document.querySelectorAll('#localModeSettings .field-line input');
    ['ggufPath', 'visionMainInput', 'mmprojInput'].forEach((id, i) =>
      assignId(localFields[i], id));
    const reminderTimeSelects = document.querySelectorAll('#fixedPane select');
    assignId(reminderTimeSelects[0], 'reminderHour');
    assignId(reminderTimeSelects[1], 'reminderMinute');
    const quietTimeSelects = document.querySelectorAll('.quiet-row select');
    ['quietStartHour', 'quietStartMinute', 'quietEndHour', 'quietEndMinute']
      .forEach((id, i) => assignId(quietTimeSelects[i], id));
    const cosyRow = document.getElementById('cosyDeviceRow');
    if (cosyRow) assignId(cosyRow.querySelector('select'), 'cosyDeviceSelect');
    const piperRow = document.getElementById('piperVoiceRow');
    if (piperRow) assignId(piperRow.querySelector('select'), 'piperVoiceSelect');
    const voiceEngine = document.getElementById('voiceEngineSelect');
    if (voiceEngine && ![...voiceEngine.options].some((o) => o.textContent === 'MeloTTS')) {
      const option = document.createElement('option');
      option.textContent = 'MeloTTS';
      voiceEngine.appendChild(option);
    }
    let meloRow = document.getElementById('meloVoiceRow');
    if (!meloRow && piperRow) {
      meloRow = document.createElement('div');
      meloRow.className = 'switch-row text-row';
      meloRow.id = 'meloVoiceRow';
      meloRow.style.display = 'none';
      meloRow.innerHTML =
        '<div class="switch-copy"><strong>MeloTTS 音色</strong></div>' +
        '<div class="row-control"><select class="field" id="melottsVoiceSelect">' +
        '<option value="ZH_FEMALE">中文·女声（ZH_FEMALE）</option>' +
        '<option value="EN_FEMALE">英文·女声（EN_FEMALE）</option>' +
        '</select></div>';
      piperRow.insertAdjacentElement('afterend', meloRow);
    }
    if (meloRow) {
      const meloSelect = meloRow.querySelector('select');
      if (meloSelect) {
        meloSelect.id = 'melottsVoiceSelect';
        const values = ['ZH_FEMALE', 'EN_FEMALE'];
        [...meloSelect.options].forEach((opt, i) => {
          if (values[i] && (!opt.value || opt.value.includes('·'))) {
            opt.value = values[i];
          }
        });
      }
      const syncMeloRow = () => {
        meloRow.style.display = voiceEngine && voiceEngine.value === 'MeloTTS'
          ? 'flex' : 'none';
      };
      if (voiceEngine) {
        voiceEngine.addEventListener('change', syncMeloRow);
      }
      syncMeloRow();
    }
    const voiceEngineStatus = document.querySelector(
      '#voiceSettings .field-line .status');
    assignId(voiceEngineStatus, 'voiceEngineStatus');
    if (voiceEngineStatus) {
      voiceEngineStatus.innerHTML =
        '<span class="dot muted"></span>正在读取语音状态…';
      voiceEngineStatus.style.color = 'var(--muted)';
    }
    const localFieldButtons = document.querySelectorAll('#localModeSettings .field-line .btn');
    localFieldButtons.forEach((btn, i) => {
      if (!btn.dataset.field) btn.dataset.field = i % 2 === 0 ? 'browse' : 'clear';
    });
    document.querySelectorAll('#localModeSettings .btn').forEach((btn) => {
      const text = (btn.textContent || '').trim();
      if (text === '准备运行时') assignId(btn, 'prepareRuntimeBtn');
      else if (text === '应用资源') assignId(btn, 'applyComputeBtn');
    });
    const bar = document.querySelector('.window-bar');
    if (bar) {
      bar.addEventListener('mousedown', (ev) => {
        if (ev.target.closest && ev.target.closest('.window-action')) return;
        if (document.querySelector('.mdl-overlay.open')) return;
        post({type:'window', op:'drag'});
      });
    }
    document.querySelectorAll('.window-action').forEach((btn, i) => {
      btn.addEventListener('click', (ev) => {
        ev.preventDefault();
        post({type:'window', op: btn.getAttribute('aria-label') === '关闭' || i === 1 ? 'close' : 'minimize'});
      });
    });
    const pageOf = (el) => {
      const sec = el.closest && el.closest('.page-section');
      return (sec && sec.dataset.page) || document.body.dataset.dshPage
        || document.body.dataset.page || '';
    };
    document.addEventListener('click', (ev) => {
      const t = ev.target;
      const sw = t.closest && t.closest('.switch');
      if (sw) {
        setTimeout(() => post({type: 'switch', id: sw.id || '',
          label: (sw.getAttribute('aria-label')
            || (sw.closest('.switch-row, .switch-box') &&
                sw.closest('.switch-row, .switch-box').querySelector('.switch-copy strong')
                ? sw.closest('.switch-row, .switch-box').querySelector('.switch-copy strong').textContent.trim()
                : '')).trim(),
          value: sw.getAttribute('aria-pressed') === 'true',
          page: pageOf(sw),
          kind: sw.classList.contains('persona-switch') ? 'persona' : '',
          rid: (sw.closest('[data-rid]') || {dataset:{}}).dataset.rid || ''}), 0);
        return;
      }
      const nav = t.closest && t.closest('.nav-item');
      if (nav) {
        setTimeout(() => post({type: 'page', page: nav.dataset.target || ''}), 0);
        return;
      }
      const btn = t.closest && t.closest('button, [role="button"]');
      if (btn && !btn.classList.contains('window-action')) {
        const input = btn.closest('.field-line, .status-row')
          ? btn.closest('.field-line, .status-row').querySelector('input, textarea') : null;
        post({type: 'click', id: btn.id || '',
          label: (btn.textContent || '').trim().slice(0, 80),
          page: pageOf(btn),
          rid: (btn.closest('[data-rid]') || {dataset:{}}).dataset.rid || '',
          value: input ? input.value : ''});
      }
    });
    const sliderPayload = (el) => ({
      type: 'slider', id: el.id || '', out: el.dataset.out || '',
      label: (el.closest('.switch-row, .slider-row') &&
        el.closest('.switch-row, .slider-row').querySelector('.switch-copy strong')
        ? el.closest('.switch-row, .slider-row').querySelector('.switch-copy strong').textContent.trim() : ''),
      value: el.value, page: pageOf(el)
    });
    const sliderQueue = new WeakMap();
    const queueSlider = (el) => {
      let state = sliderQueue.get(el);
      if (!state) {
        state = {active: false, dirty: false};
        sliderQueue.set(el, state);
      }
      state.dirty = true;
      if (state.active) return;
      const tick = () => {
        if (!state.dirty) { state.active = false; return; }
        state.dirty = false;
        state.active = true;
        // Sliders fire dozens of input events per second.  Updating the
        // label locally stays instant; backend work is capped to ~12 Hz and
        // still receives the final value on release.
        post(sliderPayload(el));
        setTimeout(tick, 80);
      };
      tick();
    };
    document.addEventListener('input', (ev) => {
      const el = ev.target;
      if (!el || !el.matches || window.__DSH_APPLYING) return;
      if (el.matches('input[type="range"]')) {
        queueSlider(el);
        if (el.closest && el.closest('#localModeSettings')) {
          updateVramAllocation();
        }
      }
    });
    document.addEventListener('change', (ev) => {
      const el = ev.target;
      if (!el || !el.matches || window.__DSH_APPLYING) return;
      if (el.matches('input[type="range"]')) {
        post(sliderPayload(el));
      }
      if (el.matches('select, input, textarea')) {
        post({type: 'change', id: el.id || '', value: el.value,
          page: pageOf(el),
          label: (el.closest('.switch-row, .field-line') &&
            el.closest('.switch-row, .field-line').querySelector('.switch-copy strong')
            ? el.closest('.switch-row, .field-line').querySelector('.switch-copy strong').textContent.trim() : '')});
      }
    });
    const updateVramAllocation = () => {
      const root = document.getElementById('localModeSettings');
      if (!root) return;
      const accel = document.getElementById('gpuAccelSwitch');
      const gpuOn = !accel || accel.getAttribute('aria-pressed') === 'true';
      const readRange = (out) => {
        const el = root.querySelector('input[data-out="' + out + '"]');
        return el ? Number(el.value) || 0 : 0;
      };
      const capMb = gpuOn ? readRange('gpuMemOut') : readRange('memoryOut');
      const capGb = Math.round(capMb / 1024 * 10) / 10;
      const capText = (Number.isInteger(capGb) ? String(capGb)
        : capGb.toFixed(1)) + ' GB';
      const usage = window.__dshLocalUsage;
      const hasUsage = !!(usage && typeof usage === 'object' &&
        Number.isFinite(Number(usage.textBytes)) &&
        Number.isFinite(Number(usage.visionBytes)));
      const textBytes = hasUsage ? Math.max(0, Number(usage.textBytes)) : null;
      const visionBytes = hasUsage
        ? Math.max(0, Number(usage.visionBytes)) : null;
      const totalBytes = hasUsage ? textBytes + visionBytes : null;
      const fmtUsage = (bytes) => {
        if (bytes == null) return '—';
        const value = Math.round(bytes / 1073741824 * 10) / 10;
        return Number.isFinite(value) ? value.toFixed(1) : '—';
      };
      const pctOf = (bytes) => {
        if (bytes == null || !(capMb > 0)) return null;
        return bytes / 1048576 / capMb * 100;
      };
      root.querySelectorAll('.vram-line').forEach((line) => {
        let bytes = null;
        if (line.classList.contains('is-text')) bytes = textBytes;
        else if (line.classList.contains('is-vision')) bytes = visionBytes;
        else return;
        const b = line.querySelector('.vv b');
        if (b) b.textContent = fmtUsage(bytes);
        const em = line.querySelector('.vv em');
        if (em) em.textContent = ' / ' + capText + ' 分配';
        const pct = pctOf(bytes);
        const fill = line.querySelector('.vfill');
        if (fill) fill.style.width =
          (pct == null ? 0 : Math.min(100, Math.max(0, pct))).toFixed(1) + '%';
        line.classList.toggle('is-warn', !!(pct != null && pct > 100));
      });
      root.querySelectorAll('.vram-line .vk').forEach((el) => {
        el.textContent = gpuOn ? '显存占用' : '内存占用';
      });
      const leg = root.querySelector('.vram-leg');
      const capEl = leg ? leg.querySelector('.cap') : null;
      const totalPct = pctOf(totalBytes);
      if (leg) {
        const legend = [...leg.querySelectorAll('span')]
          .filter((el) => !el.classList.contains('cap'));
        const setLegend = (el, label, bytes) => {
          if (!el) return;
          const dot = el.querySelector('i');
          el.textContent = '';
          if (dot) el.appendChild(dot);
          el.appendChild(document.createTextNode(
            label + ' ' + (bytes == null ? '—' : fmtUsage(bytes) + ' GB')));
        };
        setLegend(legend[0], '文案模型', textBytes);
        setLegend(legend[1], '视觉主模型 + mmproj', visionBytes);
      }
      if (capEl) {
        if (totalPct == null) {
          capEl.innerHTML = '<b>—</b> · — / ' + capText;
        } else {
          capEl.innerHTML = '<b>' + Math.round(totalPct) + '%</b> · ' +
            fmtUsage(totalBytes) + ' / ' + capText;
        }
      }
      const totalBox = root.querySelector('.vram-total');
      if (totalBox) {
        totalBox.classList.remove('is-ok', 'is-warn', 'is-danger');
        const fill = totalBox.querySelector('.vbar .vfill');
        if (totalPct == null) {
          if (fill) fill.style.width = '0%';
        } else {
          if (fill) fill.style.width =
            Math.min(100, Math.max(0, totalPct)).toFixed(1) + '%';
          totalBox.classList.add(totalPct > 90 ? 'is-danger'
            : (totalPct >= 70 ? 'is-warn' : 'is-ok'));
        }
      }
      const tag = root.querySelector('.vram-tag');
      if (tag) {
        tag.classList.toggle('on', gpuOn);
        tag.classList.toggle('off', !gpuOn);
        tag.innerHTML = '<i></i>' + (gpuOn ? 'GPU 已开启' : 'GPU 未开启');
      }
      const vramMb = Number(window.__dshSelectedGpuVramMb) || 0;
      const totalText = vramMb >= 1024
        ? String(Math.max(1, Math.round(vramMb / 1024))) + ' GB' : '';
      const gpuTotal = (gpuOn && totalText)
        ? ' / 所选显卡共 ' + totalText : '';
      root.querySelectorAll('.note').forEach((note) => {
        const text = note.textContent || '';
        if (text.indexOf('计算资源分配') < 0 ||
            text.indexOf('当前分配') < 0) return;
        note.textContent = gpuOn
          ? '占用按「计算资源分配」中的分配量计算（当前分配 ' + capText +
            gpuTotal + '），不是按模型文件大小；显示「显存」表示已开启 GPU 加速，关闭后此处改为「内存占用」。'
          : '占用按「计算资源分配」中的分配量计算（当前分配 ' + capText +
            '），不是按模型文件大小；显示「内存」表示未开启 GPU 加速，开启后此处改为「显存占用」。';
      });
    };
    window.__dshUpdateVramAllocation = updateVramAllocation;
    const applyLocalUsage = (data) => {
      const bytes = (value) => {
        const num = Number(value);
        return Number.isFinite(num) && num >= 0 ? num : 0;
      };
      window.__dshLocalUsage = {
        textBytes: bytes(data && data.text_bytes),
        visionBytes: bytes(data && data.vision_bytes),
      };
      updateVramAllocation();
    };
    const applyVoiceStatus = (data) => {
      const el = document.getElementById('voiceEngineStatus');
      if (!el) return;
      const severity = data && data.severity;
      const dotClass = severity === 'error' ? 'dot danger'
        : (severity === 'warn' ? 'dot warn' : 'dot');
      el.innerHTML = '<span class="' + dotClass + '"></span>' +
        esc((data && data.text) || '');
      el.style.color = severity === 'error' ? 'var(--danger)'
        : (severity === 'warn' ? 'var(--warning)' : '');
    };
    const syncDerivedSwitchUi = () => {
      const switchOn = (selector) => {
        const el = document.querySelector(selector);
        return !!(el && el.getAttribute('aria-pressed') === 'true');
      };
      const setModuleBadge = (id, on) => {
        const el = document.getElementById(id);
        if (!el) return;
        el.classList.toggle('off', !on);
        el.innerHTML = on ? '<span class="dot"></span>已启用'
          : '<span class="dot muted"></span>已停用';
      };
      const bubbleSwitch = '.switch[aria-label="显示气泡文案"]';
      if (document.querySelector(bubbleSwitch)) {
        setModuleBadge('bubbleModuleStatus', switchOn(bubbleSwitch));
      }
      const actionSwitch = '.switch[aria-label="自动动作"]';
      if (document.querySelector(actionSwitch)) {
        setModuleBadge('actionModuleStatus', switchOn(actionSwitch));
      }
      const voiceSwitch = '.switch[aria-label="宠物语音"]';
      if (document.querySelector(voiceSwitch)) {
        setModuleBadge('voiceStatus', switchOn(voiceSwitch));
      }
      const longSwitch = document.getElementById('longMemorySwitch');
      if (longSwitch) {
        const on = longSwitch.getAttribute('aria-pressed') === 'true';
        const status = document.getElementById('longMemoryStatus');
        if (status) {
          status.classList.remove('tone-green', 'tone-gray');
          status.classList.add(on ? 'tone-green' : 'tone-gray');
          status.innerHTML = on ? '<span class="dot"></span>已启用'
            : '<span class="dot muted"></span>已停用';
        }
        const body = document.getElementById('longMemorySettings');
        if (body) body.style.display = on ? 'block' : 'none';
      }
      const pSwitch = document.getElementById('proactiveSwitch');
      const tSwitch = document.getElementById('trialSwitch');
      if (pSwitch && tSwitch) {
        const p = pSwitch.getAttribute('aria-pressed') === 'true';
        const t = tSwitch.getAttribute('aria-pressed') === 'true';
        const body = document.getElementById('proactiveSettings');
        if (body) body.style.display = (p || t) ? 'block' : 'none';
      }
    };
    const applyControls = (controls) => {
      window.__DSH_APPLYING = true;
      try {
        Object.keys(controls || {}).forEach((key) => {
          const el = key.indexOf('css:') === 0
            ? document.querySelector(key.slice(4))
            : (key[0] === '#' || key[0] === '.')
              ? document.querySelector(key) : document.getElementById(key);
          if (!el) return;
          const value = controls[key];
          if (el.classList.contains('switch')) {
            el.setAttribute('aria-pressed', value ? 'true' : 'false');
            if (el.id === 'gpuAccelSwitch') {
              const row = document.getElementById('gpuMemRow');
              if (row) row.style.display = value ? 'flex' : 'none';
            }
            const label = el.getAttribute('aria-label') || '';
            const moduleId = {'显示气泡文案': 'bubbleModuleBody',
              '自动动作': 'actionModuleBody', '宠物语音': 'voiceSettings'}[label];
            if (moduleId) {
              const moduleEl = document.getElementById(moduleId);
              if (moduleEl) moduleEl.style.display = value ? '' : 'none';
            }
          } else if (el.matches('input[type="checkbox"]')) {
            el.checked = !!value;
          } else if (el.matches('input, select, textarea')) {
            // Never overwrite a field the user is actively editing.  Page
            // state can arrive while a chat reply is being processed; the
            // focused input belongs to the user until they finish and save.
            if (el === document.activeElement) return;
            el.value = value;
            el.dispatchEvent(new Event('input', {bubbles: true}));
            el.dispatchEvent(new Event('change', {bubbles: true}));
          } else if ('textContent' in el) { el.textContent = value; }
        });
        if (window.__dshSyncCustomSelects) window.__dshSyncCustomSelects();
        syncDerivedSwitchUi();
        updateVramAllocation();
      } finally { window.__DSH_APPLYING = false; }
    };
    const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (ch) => (
      {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[ch]));
    const applyStats = (data) => {
      const lines = [...document.querySelectorAll('.page-section[data-page="overview"] .stat-line')];
      [data.hunger, data.mood].forEach((raw, i) => {
        const line = lines[i]; if (!line) return;
        const v = Math.max(0, Math.min(100, Number(raw) || 0));
        const value = line.querySelector('.value');
        const bar = line.querySelector('.bar-track span');
        if (value) value.textContent = Math.round(v) + ' / 100';
        if (bar) bar.style.width = v + '%';
      });
    };
    const applyEmotion = (label) => {
      document.querySelectorAll('.emotion-btn').forEach((btn) => {
        const on = !!label && btn.textContent.trim() === label;
        btn.classList.toggle('active', on);
        btn.setAttribute('aria-pressed', on ? 'true' : 'false');
      });
    };
    const applyReminders = (items) => {
      const body = document.querySelector('.page-section[data-page="overview"] .reminder-panel .panel-body');
      if (!body) return;
      const list = Array.isArray(items) ? items : [];
      body.innerHTML = list.length ? list.map((r) => (
        '<div class="reminder-row" data-rid="' + esc(r.id) + '">' +
        '<div class="reminder-copy"><strong>' + esc(r.title) + '</strong><span>' + esc(r.mode) + '</span></div>' +
        '<button class="reminder-delete" data-rid="' + esc(r.id) + '">删除</button>' +
        '<button class="switch" aria-pressed="' + (r.enabled ? 'true' : 'false') +
        '" aria-label="启用提醒" data-rid="' + esc(r.id) + '"></button></div>'
      )).join('') : '<div class="note">暂无提醒</div>';
    };
    const applyVersion = (version) => {
      if (!version) return;
      const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      let node;
      while ((node = walker.nextNode())) {
        if (node.nodeValue && node.nodeValue.indexOf('v1.9.7') >= 0)
          node.nodeValue = node.nodeValue.replace(/v1\.9\.7/g, version);
      }
    };
    const applyMemoryList = (items, stats) => {
      const box = document.getElementById('memoryList');
      const panel = document.querySelector('.memory-panel');
      const statsLine = panel ? Array.from(panel.querySelectorAll('.status'))
        .find((el) => (el.textContent || '').includes('已记住')) : null;
      if (statsLine && stats) {
        const count = Math.max(0, Number(stats.count) || 0);
        const daily = Math.max(0, Number(stats.daily) || 0);
        const hits = Math.max(0, Number(stats.hits) || 0);
        statsLine.innerHTML = '<span class="dot"></span>已记住 ' + count +
          ' 条 · 今天学习 ' + daily + ' 条 · 命中 ' + hits + ' 次';
      }
      if (!box) return;
      const list = Array.isArray(items) ? items : [];
      if (!list.length) {
        box.innerHTML = '<div class="note">还没有记住的内容；聊聊你的名字、喜好或近况试试。</div>';
        return;
      }
      box.innerHTML = list.map((m) => (
        '<div class="memory-row" data-rid="' + esc(m.id) + '">' +
        '<span class="text">' + esc(m.text) + '</span>' +
        '<span class="badge">' + esc(m.source) + '</span>' +
        '<span style="color:var(--muted)">' + esc(m.date) + '</span>' +
        '<button class="memory-delete" data-rid="' + esc(m.id) + '">删除</button></div>'
      )).join('');
    };
    const applyProactiveState = (data) => {
      const status = document.getElementById('proactiveStatus');
      if (status && data && data.status_label != null) {
        const dot = data.status_dot ? 'dot ' + data.status_dot : 'dot';
        status.innerHTML = '<span class="' + esc(dot) + '"></span>' +
          esc(data.status_label);
      }
      const note = document.getElementById('proactiveModeNote');
      if (note && data && data.note) {
        note.textContent = data.note;
        if (data.note_class) note.className = data.note_class;
      }
      const panel = document.querySelector('.proactive-panel');
      const body = panel ? panel.querySelector('.panel-body') : null;
      if (!body) return;
      body.querySelectorAll('.record-row').forEach((row) => row.remove());
      let box = document.getElementById('proactiveRecords');
      if (!box) {
        box = document.createElement('div');
        box.id = 'proactiveRecords';
        body.appendChild(box);
      }
      const records = Array.isArray(data && data.records) ? data.records : [];
      if (!records.length) {
        box.innerHTML = '<div class="note">还没有记录。</div>';
        return;
      }
      box.innerHTML = records.map((row) => (
        '<div class="record-row"><span class="time">' + esc(row.time) +
        '</span><span>' + esc(row.text) + '</span></div>'
      )).join('');
    };
    const controlPerms = [['launch', '启动'], ['focus', '切换'],
      ['close', '关闭'], ['media', '媒体'], ['volume', '音量']];
    const applyControlList = (items) => {
      const box = document.getElementById('controlList');
      if (!box) return;
      const list = Array.isArray(items) ? items : [];
      const count = document.getElementById('whitelistCount');
      if (count) count.textContent = String(list.length);
      if (!list.length) {
        box.innerHTML = '<div class="note">还没有白名单程序。点击右上角“添加程序”。</div>';
        return;
      }
      box.innerHTML = list.map((e) => {
        const perms = new Set(e.perms || []);
        const chips = controlPerms.map(([key, label]) =>
          '<span class="perm' + (perms.has(key) ? ' on' : '') + '">' + label + '</span>').join('');
        return '<div class="control-row" data-rid="' + esc(e.index) + '" data-name="' + esc(e.name) +
          '" data-path="' + esc(e.exe) + '"><div class="control-icon">' +
          (e.icon ? '<img src="' + esc(e.icon) + '" alt="">' :
            esc((e.name || '?').slice(0, 2).toUpperCase())) + '</div>' +
          '<div class="control-copy"><div class="control-name"><strong>' + esc(e.name) + '</strong>' +
          (e.available ? '' : '<span class="badge danger">文件不存在</span>') +
          '<span class="badge success">已允许</span><span class="control-perms">' + chips + '</span></div>' +
          '<div class="control-path" title="' + esc(e.exe) + '">' + esc(e.exe) + '</div></div>' +
          '<div class="control-actions"><button class="btn btn-sm" data-edit>编辑</button>' +
          '<button class="btn btn-sm danger" data-remove>移除</button></div></div>';
      }).join('');
    };
    const applyControlDialog = (data) => {
      const overlay = document.getElementById('programDialog');
      if (!overlay) return;
      window.__DSH_EDITING = !!(data && data.editing);
      const title = document.getElementById('programDialogTitle');
      if (title) title.textContent = window.__DSH_EDITING ? '编辑程序' : '添加程序';
      const set = (id, value) => { const el = document.getElementById(id); if (el) el.value = value == null ? '' : value; };
      set('programName', data && data.name);
      set('programAlias', data && data.alias);
      set('programPath', data && data.path);
      const perms = new Set((data && data.perms) || []);
      [['permLaunch', 'launch'], ['permFocus', 'focus'], ['permClose', 'close'],
       ['permMedia', 'media'], ['permVolume', 'volume']].forEach(([id, key]) => {
        const el = document.getElementById(id); if (el) el.checked = perms.has(key);
      });
      overlay.classList.add('open');
      overlay.setAttribute('aria-hidden', 'false');
    };
    const applyPersonas = (data) => {
      const body = document.querySelector('.persona-panel .panel-body');
      if (!body) return;
      const list = Array.isArray(data.items) ? data.items : [];
      const active = data.active || '';
      const out = [];
      out.push('<div class="persona-row" data-rid="__default__"><span class="name">默认人设</span>' +
        (!active ? '<span class="badge accent">使用中</span>' : '') +
        '<button class="btn btn-sm">预览</button>' +
        '<button class="switch persona-switch" id="personaSwitchDefault" aria-pressed="' +
        (!active ? 'true' : 'false') + '" aria-label="使用默认人设"></button></div>');
      list.forEach((p) => {
        const on = active === p.id;
        out.push('<div class="persona-row" data-rid="' + esc(p.id) + '"><span class="name">' +
          esc(p.name) + '</span>' + (on ? '<span class="badge accent">使用中</span>' : '') +
          '<span class="tiny">' + esc(p.created) + '</span>' +
          '<button class="btn btn-sm">编辑</button>' +
          '<button class="btn btn-sm" style="color:var(--danger)">删除</button>' +
          '<button class="switch persona-switch" aria-pressed="' + (on ? 'true' : 'false') +
          '" aria-label="' + esc(p.name) + '"></button></div>');
      });
      body.innerHTML = out.join('');
    };
    const applyPersonaDialog = (data) => {
      const modal = document.querySelector('.persona-modal');
      if (modal) modal.style.display = 'flex';
      window.__DSH_PERSONA_EDITING = !!(data && data.editing);
      const title = document.querySelector('.pd-head strong');
      if (title) title.textContent = window.__DSH_PERSONA_EDITING ? '编辑人设' : '添加人设';
      const name = document.getElementById('personaName');
      const detail = document.getElementById('personaDetail');
      if (name) name.value = (data && data.name) || '';
      if (detail) detail.value = (data && data.detail) || '';
    };
    const applyPersonaPreview = (data) => {
      const modal = document.querySelector('.persona-modal');
      if (modal) modal.style.display = 'flex';
      const title = document.querySelector('.pd-head strong');
      const name = document.querySelector('.pd-name');
      const detail = document.querySelector('.pd-text');
      if (title) title.textContent = (data && data.title) || '人设预览';
      if (name) name.textContent = (data && data.name) || '';
      if (detail) {
        detail.textContent = (data && data.detail) || '';
        window.__DSH_PERSONA_PREVIEW_EDITABLE = !!(data && data.editable);
        if (window.__DSH_PERSONA_PREVIEW_EDITABLE) detail.contentEditable = 'true';
      }
    };
    const applyModelStatus = (data) => {
      const setStatus = (id, text, on) => {
        const el = document.getElementById(id);
        if (!el) return;
        el.innerHTML = '<span class="dot' + (on ? '' : ' muted') + '"></span>' + esc(text || '');
      };
      if (data.network != null)
        setStatus('networkStatus', data.network ? '已启用' : '未启用', !!data.network);
      if (data.online != null)
        setStatus('onlineModeStatus', data.onlineText || '', !!data.online);
      if (data.local != null)
        setStatus('localModeStatus', data.localText || '', !!data.local);
      const onlineSet = document.getElementById('onlineModeSettings');
      if (onlineSet) onlineSet.style.display = data.onlineMode ? '' : 'none';
      const localSet = document.getElementById('localModeSettings');
      if (localSet) localSet.style.display = data.localMode ? '' : 'none';
    };
    const applyOnlineResult = (data) => {
      const el = document.querySelector('#onlineModeSettings .online-actions .status');
      if (el) {
        el.textContent = (data && data.text) || '';
        el.style.color = data && data.ok ? 'var(--accent)' : 'var(--danger)';
      }
      const testBtn = document.getElementById('testOnlineBtn');
      if (testBtn) testBtn.disabled = /正在测试/.test(String((data && data.text) || ''));
    };
    const applyLocalStatus = (text, loading) => {
      const el = document.querySelector('#localModeSettings .status strong');
      if (el) el.textContent = text || '';
      applyLocalModelProgress(!!loading);
    };
    let modelProgressActive = false;
    let modelProgressPct = 0;
    let modelProgressTimer = null;
    let modelProgressFinish = null;
    const modelProgressFields = () => Array.from(
      document.querySelectorAll('.model-name-field'));
    const activeModelProgressFields = () => modelProgressFields().filter((field) => {
      const input = field.querySelector('input');
      return !!(input && input.value.trim());
    });
    const paintModelProgress = (pct) => {
      activeModelProgressFields().forEach((field) => {
        const bar = field.querySelector('[data-model-progress]');
        if (!bar) return;
        bar.hidden = false;
        bar.style.width = pct + '%';
        field.classList.add('is-loading');
      });
    };
    const hideModelProgress = () => {
      modelProgressFields().forEach((field) => {
        const bar = field.querySelector('[data-model-progress]');
        if (bar) { bar.hidden = true; bar.style.width = '0%'; }
        field.classList.remove('is-loading');
      });
    };
    const finishModelProgress = () => {
      if (!modelProgressActive) return;
      modelProgressActive = false;
      if (modelProgressTimer) {
        clearInterval(modelProgressTimer); modelProgressTimer = null;
      }
      paintModelProgress(100);
      if (modelProgressFinish) clearTimeout(modelProgressFinish);
      modelProgressFinish = setTimeout(() => {
        modelProgressFinish = null;
        hideModelProgress();
      }, 360);
    };
    const startModelProgress = () => {
      if (modelProgressActive) return;
      if (modelProgressFinish) {
        clearTimeout(modelProgressFinish); modelProgressFinish = null;
      }
      modelProgressActive = true;
      modelProgressPct = 0;
      paintModelProgress(0);
      modelProgressTimer = setInterval(() => {
        modelProgressPct = Math.min(92, modelProgressPct + 7);
        paintModelProgress(modelProgressPct);
      }, 220);
    };
    const applyLocalModelProgress = (loading) => {
      if (loading) startModelProgress();
      else finishModelProgress();
    };
    let modelModal = null;
    let modelItems = [];
    const modelStateLabels = {missing: '未下载', downloading: '下载中',
      downloaded: '已下载'};
    function ensureModelModal() {
      if (modelModal) return modelModal;
      modelModal = document.createElement('div');
      modelModal.className = 'mdl-overlay';
      modelModal.id = 'realModelDownloadModal';
      modelModal.setAttribute('aria-hidden', 'true');
      modelModal.innerHTML =
        '<div class="mdl-modal" role="dialog" aria-modal="true" aria-labelledby="realMdlTitle">' +
        '<div class="mdl-head"><div><div class="mdl-title" id="realMdlTitle">下载模型</div>' +
        '<div class="mdl-sub">勾选需要的模型，可同时下载多个；下载后在本地模式中加载。</div></div>' +
        '<button class="mdl-close" id="realMdlClose" aria-label="关闭">×</button></div>' +
        '<div class="mdl-body" id="realMdlBody"></div>' +
        '<div class="mdl-foot"><div class="mdl-selected"><span>已选 ' +
        '<b id="realMdlCount">0</b> 个 · <span id="realMdlTotal">0 GB</span></span>' +
        '<span class="mdl-dest">保存至 models\\文案模型 / models\\视觉模型，缺少目录会自动创建</span></div>' +
        '<div class="mdl-actions"><button class="btn" id="realMdlCancel">取消</button>' +
        '<button class="btn btn-primary mdl-download" id="realMdlDownload" disabled>开始下载</button>' +
        '</div></div></div></div>';
      document.body.appendChild(modelModal);
      const close = (ev) => {
        if (ev) { ev.preventDefault(); ev.stopPropagation(); }
        modelModal.classList.remove('open');
        modelModal.setAttribute('aria-hidden', 'true');
      };
      modelModal.querySelector('#realMdlClose').addEventListener('click', close);
      modelModal.querySelector('#realMdlCancel').addEventListener('click', close);
      modelModal.addEventListener('click', (ev) => {
        if (ev.target === modelModal) close(ev);
      });
      modelModal.querySelector('#realMdlDownload').addEventListener('click', (ev) => {
        ev.preventDefault(); ev.stopPropagation();
        const ids = [...modelModal.querySelectorAll(
          '.mdl-row[data-state="missing"] .mdl-check:checked')].map((box) => {
            const row = box.closest('.mdl-row');
            return row ? (row.dataset.id || '') : '';
          }).filter(Boolean);
        if (!ids.length) return;
        post({type: 'model-download', ids});
      });
      modelModal.addEventListener('change', (ev) => {
        if (ev.target && ev.target.classList && ev.target.classList.contains('mdl-check')) {
          ev.stopPropagation();
          updateModelFooter();
        }
      });
      document.addEventListener('keydown', (ev) => {
        if (ev.key === 'Escape' && modelModal &&
            modelModal.classList.contains('open')) {
          ev.stopImmediatePropagation();
          close(ev);
        }
      }, true);
      return modelModal;
    }
    function updateModelFooter() {
      if (!modelModal) return;
      const boxes = [...modelModal.querySelectorAll(
        '.mdl-row[data-state="missing"] .mdl-check:checked')];
      const total = boxes.reduce((sum, box) => {
        const row = box.closest('.mdl-row');
        return sum + Number((row && row.dataset.size) || 0);
      }, 0);
      const count = modelModal.querySelector('#realMdlCount');
      const totalEl = modelModal.querySelector('#realMdlTotal');
      const button = modelModal.querySelector('#realMdlDownload');
      if (count) count.textContent = String(boxes.length);
      if (totalEl) totalEl.textContent = total.toFixed(2) + ' GB';
      if (button) button.disabled = boxes.length === 0;
    }
    const applyModelDownloadProgress = (data) => {
      if (!data || !modelModal) return;
      const id = String(data.id || '');
      const row = Array.from(modelModal.querySelectorAll('.mdl-row'))
        .find((item) => item.dataset.id === id);
      if (!row) return;
      if (row.dataset.state !== 'downloading') {
        row.classList.remove('is-missing', 'is-downloaded');
        row.classList.add('is-downloading');
        row.dataset.state = 'downloading';
        const check = row.querySelector('.mdl-check');
        if (check) { check.checked = false; check.disabled = true; }
        const stateLabel = row.querySelector('.mdl-state');
        if (stateLabel) stateLabel.textContent = '下载中';
        updateModelFooter();
      }
      const pct = Math.max(0, Math.min(100, Number(data.percent) || 0));
      const bar = row.querySelector('[data-mdl-progress]');
      if (bar) bar.style.width = pct + '%';
    };
    function renderModelCatalog(data) {
      if (!data) return;
      ensureModelModal();
      const groups = Array.isArray(data.groups) ? data.groups : [];
      modelItems = Array.isArray(data.items) ? data.items : [];
      const body = modelModal.querySelector('#realMdlBody');
      if (!body) return;
      const states = {missing: '未下载', downloading: '下载中', downloaded: '已下载'};
      let html = '';
      if (!groups.length) {
        html += '<div class="note">当前没有可显示的模型信息。</div>';
      } else {
        groups.forEach((group) => {
          const items = Array.isArray(group.items) ? group.items : [];
          const totalGb = Number(group.size_gb ||
            items.reduce((sum, it) => sum + Number(it.size_gb || 0), 0));
          html += '<div class="mdl-group"><div class="mdl-group-head"><div>' +
            '<strong>' + esc(group.title || '') + '</strong><span>' +
            esc(group.subtitle || '') + '</span></div>' +
            '<span class="mdl-group-meta">' +
            (Number(group.count || items.length)) + ' 个 · 约 ' +
            totalGb.toFixed(2) + ' GB</span></div>';
          items.forEach((it) => {
            const state = String(it.state || 'missing');
            const progress = Math.max(0, Math.min(100,
              Number(it.progress) || 0));
            const disabled = state !== 'missing';
            const checked = state === 'downloaded' ? ' checked' : '';
            html += '<label class="mdl-row is-' + esc(state) + '" data-state="' +
              esc(state) + '" data-id="' + esc(it.id || '') + '" data-size="' +
              esc(it.size_gb == null ? 0 : it.size_gb) + '">' +
              '<input class="mdl-check" type="checkbox"' + checked +
              (disabled ? ' disabled' : '') + '>' +
              '<span class="mdl-copy"><strong>' + esc(it.name || '') + '</strong>' +
              '<span>' + esc(it.desc || '') + '</span></span>' +
              '<span class="mdl-size">' + esc(it.size || '') + '</span>' +
              '<span class="mdl-state">' + esc(states[state] || state) + '</span>' +
              '<span class="mdl-progress-track" aria-hidden="true">' +
              '<span class="mdl-progress" data-mdl-progress style="width:' +
              progress + '%"></span></span>' +
              '</label>';
          });
          html += '</div>';
        });
      }
      const keepScroll = body.scrollTop;
      body.innerHTML = html;
      body.scrollTop = keepScroll;
      updateModelFooter();
      if (!data.refresh) {
        modelModal.classList.add('open');
        modelModal.setAttribute('aria-hidden', 'false');
      }
    }
    function openModelModal() {
      ensureModelModal();
      const body = modelModal.querySelector('#realMdlBody');
      if (body) body.innerHTML = '<div class="note" style="margin:12px 2px">正在读取模型信息…</div>';
      updateModelFooter();
      modelModal.classList.add('open');
      modelModal.setAttribute('aria-hidden', 'false');
      post({type: 'model-catalog-open'});
    }
    const applyServices = (data) => {
      const panel = document.getElementById('svcPanel');
      if (!panel) return;
      const body = panel.querySelector('.panel-body');
      if (!body) return;
      const items = Array.isArray(data.items) ? data.items : [];
      const anchor = body.querySelector('.svc-all') || body.querySelector('.note');
      // Update the existing rows in place.  The host polls this panel, and
      // replacing a row between mousedown and mouseup would swallow a real
      // click; the action button must stay the same DOM node.
      const rows = new Map();
      body.querySelectorAll('.svc-row[data-svc]').forEach((row) => {
        rows.set(row.dataset.svc, row);
      });
      const keep = new Set();
      items.forEach((r) => {
        const key = String(r.key || '');
        if (!key) return;
        keep.add(key);
        let row = rows.get(key) || null;
        if (!row) {
          row = document.createElement('div');
          row.className = 'svc-row';
          row.dataset.svc = key;
          row.innerHTML =
            '<div class="svc-copy"><strong></strong><span></span></div>' +
            '<span class="svc-badge idle" data-badge></span>' +
            '<button class="btn btn-sm" type="button" data-act></button>' +
            '<span class="svc-progress" data-prog></span>';
          if (anchor && anchor.parentNode === body) body.insertBefore(row, anchor);
          else body.appendChild(row);
        }
        const cls = r.state === 'ready' ? 'on'
          : (r.state === 'undeployed' ? 'off' : 'idle');
        const pct = Math.max(0, Math.min(99, Number(r.percent) || 0));
        const showBar = r.state === 'deploying' || r.state === 'loading';
        const nameEl = row.querySelector('.svc-copy strong');
        if (nameEl) nameEl.textContent = r.name == null ? '' : String(r.name);
        const descEl = row.querySelector('.svc-copy > span');
        if (descEl) descEl.textContent = r.desc == null ? '' : String(r.desc);
        const badge = row.querySelector('[data-badge]');
        if (badge) {
          badge.textContent = r.badge == null ? '' : String(r.badge);
          badge.className = 'svc-badge ' + cls;
        }
        const btn = row.querySelector('[data-act]');
        if (btn) {
          btn.textContent = r.action == null ? '' : String(r.action);
          btn.onclick = null;
        }
        const prog = row.querySelector('[data-prog]');
        let track = row.querySelector('[data-prog-track]');
        if (showBar && !track) {
          track = document.createElement('span');
          track.className = 'svc-progress-track';
          track.setAttribute('data-prog-track', '');
          if (prog) row.insertBefore(track, prog);
          else row.appendChild(track);
        } else if (!showBar && track) {
          track.remove();
        }
        if (prog) {
          prog.style.width = pct + '%';
          prog.style.display = showBar ? '' : 'none';
        }
      });
      rows.forEach((row, key) => {
        if (!keep.has(key)) row.remove();
      });
      const count = document.getElementById('svcCount');
      if (count) count.textContent = (data.ready || 0) + ' 个已就绪';
      const pending = Number(data.pending || 0);
      const pendingText = document.getElementById('svcPendingText');
      if (pendingText) pendingText.textContent = '待部署 ' + pending + ' 个';
      const deployAll = document.getElementById('svcDeployAll');
      if (deployAll) deployAll.style.display = pending > 0 ? '' : 'none';
    };
    const applyLocalHardware = (data) => {
      const range = (out) => document.querySelector('#localModeSettings input[data-out="' + out + '"]');
      const limits = data.limits || {};
      const setRange = (out, min, max, step) => {
        const el = range(out);
        if (!el) return;
        if (min != null) el.min = min;
        if (max != null) el.max = max;
        if (step != null) el.step = step;
      };
      if (limits.cpu_max) setRange('cpuCoreOut', 1, limits.cpu_max, 1);
      if (limits.ram_max) setRange('memoryOut', 1024, limits.ram_max, 512);
      if (limits.gpu_max) setRange('gpuMemOut', 1024, limits.gpu_max, 512);
      const devices = Array.isArray(data.devices) ? data.devices : [];
      const pickRow = document.querySelector('.gpu-pick');
      const pickNote = pickRow ? pickRow.nextElementSibling : null;
      if (pickRow) pickRow.style.display = devices.length ? '' : 'none';
      if (pickNote && pickNote.classList && pickNote.classList.contains('note')) {
        pickNote.style.display = devices.length ? '' : 'none';
      }
      const select = document.getElementById('gpuSelect');
      if (select) {
        const opts = devices.map((d) => {
          const gb = Math.max(1, Math.round((Number(d.vram_mb) || 0) / 1024));
          return '<option value="' + esc(d.index) + '">' + esc(d.name) + ' · ' + gb + ' GB</option>';
        });
        select.innerHTML = opts.join('');
        if (devices.length) {
          const wanted = Number(data.selected);
          const match = devices.find((d) => Number(d.index) === wanted);
          select.value = String(match ? match.index : devices[0].index);
        }
      }
      const toggle = document.getElementById('gpuAccelSwitch');
      const row = document.getElementById('gpuMemRow');
      const memory = range('gpuMemOut');
      if (toggle) {
        const hasGpu = devices.length > 0;
        toggle.disabled = !hasGpu;
        if (hasGpu) {
          toggle.removeAttribute('aria-disabled');
        } else {
          toggle.setAttribute('aria-disabled', 'true');
          toggle.setAttribute('aria-pressed', 'false');
        }
        if (!toggle.dataset.dshGpuSwitchBound) {
          toggle.dataset.dshGpuSwitchBound = '1';
          toggle.addEventListener('click', () => {
            if (toggle.disabled) return;
            const on = toggle.getAttribute('aria-pressed') === 'true';
            const mem = range('gpuMemOut');
            const gpuRow = document.getElementById('gpuMemRow');
            if (!on) {
              if (mem) {
                const current = Number(mem.value) || 0;
                if (current > 0) window.__dshGpuMemLast = current;
              }
              if (gpuRow) gpuRow.style.display = 'none';
              updateVramAllocation();
              return;
            }
            if (mem) {
              const min = Number(mem.min) || 0;
              const max = Number(mem.max) || 0;
              let value = Number(window.__dshGpuMemLast) || 0;
              if (value < min) value = Math.min(4096, Math.max(min, max));
              if (max && value > max) value = max;
              if (value > 0) {
                mem.value = String(value);
                mem.dispatchEvent(new Event('input', {bubbles: true}));
              }
            }
            if (gpuRow) gpuRow.style.display = 'flex';
            updateVramAllocation();
          });
        }
        if (row) {
          row.style.display = (hasGpu &&
            toggle.getAttribute('aria-pressed') === 'true') ? 'flex' : 'none';
        }
        if (hasGpu && memory &&
            toggle.getAttribute('aria-pressed') === 'true') {
          const current = Number(memory.value) || 0;
          if (current > 0) window.__dshGpuMemLast = current;
        }
      }
      if (memory && !memory.dataset.dshGpuMemBound) {
        memory.dataset.dshGpuMemBound = '1';
        memory.addEventListener('input', (event) => {
          if (!event.isTrusted) return;
          const value = Number(memory.value) || 0;
          if (value > 0) window.__dshGpuMemLast = value;
        });
      }
      const note = document.getElementById('gpuAccelNote');
      if (note) {
        note.textContent = devices.length
          ? (data.gpu_note || '已检测到独立显卡') : '未检测到独立显卡';
      }
      let pickedIndex = Number(data.selected);
      if (!Number.isFinite(pickedIndex) && select && select.value !== '') {
        pickedIndex = Number(select.value);
      }
      let selectedVramMb = Number(data.selected_vram_mb);
      if (!Number.isFinite(selectedVramMb) || selectedVramMb <= 0) {
        const picked = devices.find((d) => Number(d.index) === pickedIndex);
        selectedVramMb = Number(picked && picked.vram_mb) || 0;
      }
      window.__dshSelectedGpuVramMb =
        selectedVramMb > 0 ? selectedVramMb : null;
      document.body.dataset.gpu = devices.length ? 'true' : 'false';
      const info = document.querySelector('#localModeSettings .hw-info');
      if (info && data.summary) {
        info.innerHTML = String(data.summary).split('\n').map(esc).join('<br>');
      }
      if (window.__dshSyncCustomSelects) window.__dshSyncCustomSelects();
      updateVramAllocation();
    };
    const applyComputeInfo = (text) => {
      const el = document.querySelector('#localModeSettings .compute-info .status');
      if (el) el.innerHTML = '<span class="dot"></span>' + esc(text || '');
    };
    const applyReminderDialog = (data) => {
      const modal = document.getElementById('reminderModal');
      if (modal) modal.style.display = 'grid';
      const set = (id, value) => { const el = document.getElementById(id); if (el) el.value = value == null ? '' : value; };
      set('reminderName', (data && data.name) || '');
      set('reminderContent', (data && data.content) || '');
      set('reminderInterval', (data && data.interval) || '每 60 分钟');
      set('reminderHour', (data && data.hour) || '09');
      set('reminderMinute', (data && data.minute) || '00');
      const mode = (data && data.mode) === 'fixed' ? 'fixed' : 'interval';
      document.querySelectorAll('.reminder-dialog .segmented button').forEach((btn) => {
        btn.classList.toggle('active', btn.dataset.mode === mode);
      });
      const ip = document.getElementById('intervalPane');
      const fp = document.getElementById('fixedPane');
      if (ip) ip.style.display = mode === 'interval' ? '' : 'none';
      if (fp) fp.style.display = mode === 'fixed' ? '' : 'none';
      if (window.__dshSyncCustomSelects) window.__dshSyncCustomSelects();
    };
    const applyGpuDialog = (data) => {
      const overlay = document.querySelector('.gpu-overlay');
      if (overlay) overlay.style.display = 'grid';
      const strongs = document.querySelectorAll('.gpu-modal .gpu-swap strong');
      if (strongs[0]) strongs[0].textContent = (data && data.current) || '';
      if (strongs[1]) strongs[1].textContent = (data && data.target) || '';
      const check = document.querySelector('.gpu-modal .gpu-check');
      if (check) check.textContent = (data && data.precheck) || '';
    };
    const applyGpuProgress = (text) => {
      const check = document.querySelector('.gpu-modal .gpu-check');
      if (check) check.textContent = text || '';
    };
    const applyLinkState = (data) => {
      const enabled = !!(data && data.enabled);
      const serviceOn = !!(data && data.service);
      const status = document.getElementById('linkModeStatus');
      if (status) {
        status.innerHTML = '<span class="dot' + (enabled && serviceOn ? '' : ' muted') + '"></span>' +
          esc((data && data.status) || (enabled ? '已启用' : '未启用'));
      }
      const sw = document.getElementById('linkModeSwitch');
      if (sw) {
        sw.setAttribute('aria-pressed', enabled ? 'true' : 'false');
        sw.disabled = false;
        sw.removeAttribute('aria-disabled');
      }
      const settings = document.getElementById('linkModeSettings');
      if (settings) settings.style.display = enabled ? '' : 'none';
      const devices = Array.isArray(data && data.devices) ? data.devices : [];
      let box = document.getElementById('linkDeviceList');
      if (!box && settings) {
        box = document.createElement('div');
        box.id = 'linkDeviceList';
        const note = document.getElementById('linkEmptyNote');
        if (note) settings.insertBefore(box, note);
        else {
          const row = settings.querySelector('.button-row');
          if (row) settings.insertBefore(box, row);
          else settings.appendChild(box);
        }
      }
      if (box) {
        const phoneIcon = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="6" y="2.5" width="12" height="19" rx="3"/><path d="M10.5 18.5h3"/></svg>';
        const rows = new Map();
        box.querySelectorAll('.link-dev[data-device-key]').forEach((row) => {
          rows.set(row.dataset.deviceKey || '', row);
        });
        const keep = new Set();
        devices.forEach((d) => {
          const safeId = String(d.id || '').replace(/[^A-Za-z0-9_-]/g, '');
          if (!safeId) return;
          keep.add(safeId);
          let row = rows.get(safeId) || null;
          if (!row) {
            row = document.createElement('div');
            row.className = 'link-dev';
            row.dataset.deviceKey = safeId;
            row.innerHTML = '<span class="link-dev-icon">' + phoneIcon +
              '</span><div class="link-dev-copy"><strong></strong><span></span></div>' +
              '<span class="link-dev-badge"><i></i></span>' +
              '<button class="link-dev-x" type="button"></button>';
            box.appendChild(row);
          }
          const platform = [d.platform || 'Android', d.platformVersion || '']
            .filter(Boolean).join(' ');
          const metaParts = [];
          if (platform) metaParts.push(platform);
          if (d.ip) metaParts.push(d.ip);
          metaParts.push('同一 WiFi');
          const active = !!d.active;
          const title = row.querySelector('.link-dev-copy strong');
          if (title) title.textContent = d.name == null ? '手机' : String(d.name);
          const detail = row.querySelector('.link-dev-copy > span');
          if (detail) detail.textContent = metaParts.join(' · ');
          const badge = row.querySelector('.link-dev-badge');
          if (badge) {
            badge.className = 'link-dev-badge' + (active ? '' : ' off');
            badge.innerHTML = '<i></i>' + (active ? '活跃' : '离线');
          }
          const button = row.querySelector('.link-dev-x');
          if (button) {
            button.id = 'link-unlink-' + safeId;
            button.textContent = '解除关联';
          }
        });
        rows.forEach((row, key) => {
          if (!keep.has(key)) row.remove();
        });
      }
      const note = document.getElementById('linkEmptyNote');
      if (note) note.style.display = devices.length ? 'none' : '';
    };
    const applyActionRanges = (selected) => {
      const set = new Set(Array.isArray(selected) ? selected.map(String) : []);
      document.querySelectorAll('.range-card').forEach((btn) => {
        btn.classList.toggle('on', set.has((btn.textContent || '').trim()));
      });
    };
    const applyToast = (text) => {
      const el = document.getElementById('toast'); if (!el) return;
      el.textContent = text || '';
      el.classList.add('show');
      clearTimeout(window.__dshToastTimer);
      window.__dshToastTimer = setTimeout(() => el.classList.remove('show'), 1600);
    };
    window.addEventListener('dsh-message', (ev) => {
      const data = ev.detail;
      if (!data || typeof data !== 'object') return;
      if (data.type === 'state') applyControls(data.controls || {});
      else if (data.type === 'stats') applyStats(data);
      else if (data.type === 'emotion') applyEmotion(data.label || '');
      else if (data.type === 'reminders') applyReminders(data.items);
      else if (data.type === 'version') applyVersion(data.version);
      else if (data.type === 'toast') applyToast(data.text);
      else if (data.type === 'memory') applyMemoryList(data.items, data.stats);
      else if (data.type === 'control-list') applyControlList(data.items);
      else if (data.type === 'control-dialog') applyControlDialog(data);
      else if (data.type === 'personas') applyPersonas(data);
      else if (data.type === 'persona-dialog') applyPersonaDialog(data);
      else if (data.type === 'persona-preview') applyPersonaPreview(data);
      else if (data.type === 'model-status') applyModelStatus(data);
      else if (data.type === 'online-result') applyOnlineResult(data);
      else if (data.type === 'local-status') applyLocalStatus(data.text, data.loading);
      else if (data.type === 'model-catalog') renderModelCatalog(data);
      else if (data.type === 'model-download-progress') applyModelDownloadProgress(data);
      else if (data.type === 'services') applyServices(data);
      else if (data.type === 'local-hardware') applyLocalHardware(data);
      else if (data.type === 'local-usage') applyLocalUsage(data);
      else if (data.type === 'compute-info') applyComputeInfo(data.text);
      else if (data.type === 'reminder-dialog') applyReminderDialog(data);
      else if (data.type === 'gpu-dialog') applyGpuDialog(data);
    else if (data.type === 'gpu-progress') applyGpuProgress(data.text);
    else if (data.type === 'link-state') applyLinkState(data);
    else if (data.type === 'proactive-state') applyProactiveState(data);
    else if (data.type === 'action-ranges') applyActionRanges(data.selected);
    else if (data.type === 'voice-status') applyVoiceStatus(data);
  });
    document.addEventListener('click', (ev) => {
      const save = ev.target.closest && ev.target.closest('#programDialogSave');
      if (save) {
        ev.preventDefault();
        ev.stopImmediatePropagation();
        const val = (id) => { const el = document.getElementById(id); return el ? el.value : ''; };
        const perms = [];
        [['permLaunch', 'launch'], ['permFocus', 'focus'], ['permClose', 'close'],
         ['permMedia', 'media'], ['permVolume', 'volume']].forEach(([id, key]) => {
          const el = document.getElementById(id); if (el && el.checked) perms.push(key);
        });
        post({type: 'control-save', name: val('programName'), alias: val('programAlias'),
          path: val('programPath'), perms, editing: !!window.__DSH_EDITING});
        return;
      }
      if (ev.target.closest && ev.target.closest('#programDialogCancel, #programDialogClose')) {
        ev.preventDefault();
        ev.stopImmediatePropagation();
        post({type: 'dialog-cancel', dialog: 'control'});
        return;
      }
      const remSave = ev.target.closest && ev.target.closest('#reminderSave');
      if (remSave) {
        ev.preventDefault();
        ev.stopImmediatePropagation();
        const val = (id) => { const el = document.getElementById(id); return el ? el.value : ''; };
        const activeMode = document.querySelector('.reminder-dialog .segmented button.active');
        post({type: 'reminder-save',
          name: val('reminderName'), content: val('reminderContent'),
          mode: activeMode ? (activeMode.dataset.mode || 'interval') : 'interval',
          interval: val('reminderInterval'),
          hour: val('reminderHour'), minute: val('reminderMinute')});
        return;
      }
      if (ev.target.closest && ev.target.closest('#reminderCancel, #reminderClose')) {
        ev.preventDefault();
        ev.stopImmediatePropagation();
        post({type: 'dialog-cancel', dialog: 'reminder'});
        return;
      }
      if (ev.target.id === 'reminderModal') {
        ev.preventDefault();
        ev.stopImmediatePropagation();
        post({type: 'dialog-cancel', dialog: 'reminder'});
        return;
      }
      const gpuBtn = ev.target.closest && ev.target.closest('.gpu-overlay .btn');
      if (gpuBtn) {
        const text = (gpuBtn.textContent || '').trim();
        if (text.indexOf('切换') >= 0) post({type: 'gpu-confirm'});
        else post({type: 'dialog-cancel', dialog: 'gpu'});
        return;
      }
      if (ev.target.closest && ev.target.closest('.control-path-row .btn')) {
        post({type: 'browse-control'});
        return;
      }
      if (ev.target.classList && ev.target.classList.contains('control-dialog-overlay')) {
        ev.preventDefault();
        ev.stopImmediatePropagation();
        post({type: 'dialog-cancel', dialog: 'control'});
        return;
      }
      const pbtn = ev.target.closest && ev.target.closest('.persona-dialog .pd-foot button, .persona-dialog [data-close-persona]');
      if (pbtn) {
        ev.preventDefault();
        ev.stopImmediatePropagation();
        const txt = (pbtn.textContent || '').trim();
        const previewPage = !!document.querySelector('.persona-dialog.preview');
        if (txt === '保存') {
          if (previewPage) {
            const detailEl = document.querySelector('.pd-text');
            post({type: 'persona-preview-save',
              detail: detailEl ? detailEl.innerText : ''});
          } else {
            const nameEl = document.getElementById('personaName');
            const detailEl = document.getElementById('personaDetail');
            post({type: 'persona-save',
              name: nameEl ? nameEl.value : '',
              detail: detailEl ? detailEl.value : '',
              editing: !!window.__DSH_PERSONA_EDITING});
          }
        } else {
          post({type: 'dialog-cancel', dialog: 'persona'});
        }
        return;
      }
      if (ev.target.closest && ev.target.closest('#saveOnlineBtn, #testOnlineBtn')) {
        ev.preventDefault();
        ev.stopImmediatePropagation();
        const val = (id) => { const el = document.getElementById(id); return el ? el.value : ''; };
        post({type: ev.target.closest('#saveOnlineBtn') ? 'online-save' : 'online-test',
          base: val('onlineBaseUrl'), model: val('onlineModel'), key: val('onlineApiKey')});
        return;
      }
      const localField = ev.target.closest && ev.target.closest('#localModeSettings .field-line .btn');
      if (localField && localField.dataset.field) {
        const input = localField.closest('.field-line').querySelector('input');
        post({type: 'local-field', action: localField.dataset.field,
          field: input ? input.id : ''});
        return;
      }
      const modelOpen = ev.target.closest && ev.target.closest('#downloadModelBtn');
      if (modelOpen) {
        ev.preventDefault();
        ev.stopImmediatePropagation();
        openModelModal();
        return;
      }
      const localAction = ev.target.closest && ev.target.closest(
        '#loadModelBtn, #unloadModelBtn, #downloadModelBtn, #prepareRuntimeBtn, #applyComputeBtn');
      if (localAction) {
        const ggufEl = document.getElementById('ggufPath');
        const visionEl = document.getElementById('visionMainInput');
        const mmEl = document.getElementById('mmprojInput');
        const paths = {gguf: ggufEl ? ggufEl.value : '',
          vision: visionEl ? visionEl.value : '',
          mmproj: mmEl ? mmEl.value : ''};
        if (localAction.id === 'applyComputeBtn') {
          const readOut = (out) => {
            const el = document.querySelector('#localModeSettings input[data-out="' + out + '"]');
            return el ? el.value : '';
          };
          const accel = document.getElementById('gpuAccelSwitch');
          const gpu = accel && accel.getAttribute('aria-pressed') === 'true'
            ? readOut('gpuMemOut') : '0';
          post({type: 'local-action', action: 'apply-compute',
            cpu: readOut('cpuCoreOut'), memory: readOut('memoryOut'), gpu, ...paths});
        } else {
          post({type: 'local-action', action: localAction.id, ...paths});
        }
        return;
      }
      const serviceBtn = ev.target.closest && ev.target.closest('#svcPanel .svc-row .btn');
      if (serviceBtn) {
        const row = serviceBtn.closest('.svc-row');
        post({type: 'service-action', key: row ? (row.dataset.svc || '') : '',
          label: (serviceBtn.textContent || '').trim()});
        return;
      }
      if (ev.target.closest && ev.target.closest('#svcDeployBtn')) {
        post({type: 'service-deploy-all'});
        return;
      }
      const remove = ev.target.closest && ev.target.closest('#controlList [data-remove]');
      if (remove) {
        const row = remove.closest('.control-row');
        const nm = row ? (row.dataset.name || '') : '';
        if (!window.confirm('不再允许聊天控制“' + nm + '”？')) {
          ev.preventDefault(); ev.stopImmediatePropagation();
        }
      }
    }, true);
    document.addEventListener('keydown', (ev) => {
      if (ev.key !== 'Escape') return;
      if (document.getElementById('programDialog')) {
        post({type: 'dialog-cancel', dialog: 'control'});
      } else if (document.getElementById('reminderModal')) {
        post({type: 'dialog-cancel', dialog: 'reminder'});
      }
    });
    document.querySelectorAll('.reminder-dialog .segmented button').forEach((btn) => {
      btn.addEventListener('click', (ev) => {
        ev.preventDefault();
        const mode = btn.dataset.mode === 'fixed' ? 'fixed' : 'interval';
        document.querySelectorAll('.reminder-dialog .segmented button').forEach((other) => {
          other.classList.toggle('active', other === btn);
        });
        const ip = document.getElementById('intervalPane');
        const fp = document.getElementById('fixedPane');
        if (ip) ip.style.display = mode === 'interval' ? '' : 'none';
        if (fp) fp.style.display = mode === 'fixed' ? '' : 'none';
      });
    });
    const legacyModelModal = document.getElementById('modelDownloadModal');
    if (legacyModelModal) legacyModelModal.remove();
    // Design-draft records must never be shown as the user's data.  The
    // settings window is filled by the host after it reports ready, so remove
    // the mock rows here and keep the live modules empty until real state
    // arrives.
    if (document.querySelector('.settings-window')) {
      const dropSamples = (selector) => {
        document.querySelectorAll(selector).forEach((node) => node.remove());
      };
      dropSamples('.reminder-panel .panel-body .reminder-row');
      dropSamples('#memoryList .memory-row');
      dropSamples('.persona-panel .panel-body .persona-row');
      dropSamples('#controlList .control-row');
      dropSamples('.proactive-panel .record-row');
      dropSamples('#svcPanel .panel-body .svc-row[data-svc]');
      dropSamples('.link-dev');
      dropSamples('#visionPairOptions option');
      // Remove example URLs / model paths and the example GPU names.  The
      // host fills these from the real config immediately after "ready".
      ['onlineBaseUrl', 'onlineModel', 'onlineApiKey', 'ggufPath',
       'visionMainInput', 'mmprojInput'].forEach((id) => {
        const el = document.getElementById(id);
        if (el) el.value = '';
      });
      const setText = (id, text) => {
        const el = document.getElementById(id);
        if (el) el.textContent = text;
      };
      setText('whitelistCount', '0');
      setText('svcCount', '0 个已就绪');
      setText('svcPendingText', '待部署 0 个');
      const deployAll = document.getElementById('svcDeployAll');
      if (deployAll) deployAll.style.display = 'none';
      const legacyDeployAll = document.getElementById('svcDeployBtn');
      if (legacyDeployAll) legacyDeployAll.onclick = null;
      // GPU names along with the example picker must not masquerade as real
      // hardware.  The host fills this row once its background probe reports.
      const gpuSelect = document.getElementById('gpuSelect');
      if (gpuSelect) gpuSelect.innerHTML = '';
      const gpuPick = document.querySelector('.gpu-pick');
      if (gpuPick) gpuPick.style.display = 'none';
      const gpuNote = gpuPick ? gpuPick.nextElementSibling : null;
      if (gpuNote && gpuNote.classList && gpuNote.classList.contains('note')) {
        gpuNote.style.display = 'none';
      }
      const gpuAccel = document.getElementById('gpuAccelSwitch');
      if (gpuAccel) gpuAccel.disabled = true;
      const memStats = Array.from(
        document.querySelectorAll('.memory-panel .status')
      ).find((el) => (el.textContent || '').includes('已记住'));
      if (memStats) {
        memStats.innerHTML = '<span class="dot"></span>' +
          '已记住 0 条 · 今天学习 0 条 · 命中 0 次';
      }
      window.__dshLocalUsage = null;
      window.__dshSelectedGpuVramMb = null;
      if (document.getElementById('localModeSettings')) {
        updateVramAllocation();
      }
    }
    window.DSH.applyControls = applyControls;
    post({type:'ready', page: document.body.dataset.dshPage || ''});
  });
})();
</script>
"""


PAIR_QR_SHIM = r"""<script src="qrlib.js"></script>
<script>
(() => {
  const overlay = document.querySelector('.link-overlay');
  if (!overlay) return;
  const post = (data) => {
    try { if (window.DSH && window.DSH.post) window.DSH.post(data); } catch (e) {}
  };
  const qr = overlay.querySelector('.qr');
  const codeEl = overlay.querySelector('.link-code');
  const countEl = overlay.querySelector('.link-count');
  const hintEl = overlay.querySelector('.link-hint');
  const buttons = Array.from(overlay.querySelectorAll('.link-foot .btn'));
  const copyBtn = buttons.find((b) => (b.textContent || '').trim() === '复制配对码');
  const doneBtn = buttons.find((b) => (b.textContent || '').trim() === '完成');
  const closeBtn = overlay.querySelector('.link-close');
  const originalHint = hintEl ? hintEl.innerHTML : '';
  const originalCopy = copyBtn ? copyBtn.textContent : '复制配对码';
  let countdown = null;
  let deadline = 0;
  let copyReset = null;
  function pad(n) { return String(n).padStart(2, '0'); }
  function setCode(code) {
    if (!codeEl) return;
    const digits = String(code || '');
    const shown = digits.length === 6
      ? digits.slice(0, 3) + ' ' + digits.slice(3) : digits;
    codeEl.innerHTML = shown + '<small>配对码</small>';
  }
  function clearQr() { if (qr) qr.innerHTML = ''; }
  function drawQr(text) {
    if (!qr) return;
    if (!text || !window.__dshQR || !window.__dshQR.matrix) {
      clearQr();
      return;
    }
    let matrix = null;
    try { matrix = window.__dshQR.matrix(String(text)); } catch (e) { matrix = null; }
    if (!matrix || !matrix.length) {
      clearQr();
      return;
    }
    const n = matrix.length;
    const border = 2;
    const total = n + border * 2;
    let path = '';
    for (let y = 0; y < n; y++) {
      for (let x = 0; x < n; x++) {
        if (matrix[y][x]) {
          path += 'M' + (x + border) + ' ' + (y + border) + 'h1v1h-1z';
        }
      }
    }
    qr.setAttribute('viewBox', '0 0 ' + total + ' ' + total);
    qr.innerHTML = '<rect width="' + total + '" height="' + total +
      '" fill="#fff"/><path d="' + path + '" fill="#0f172a"/>';
  }
  function tick() {
    if (!countEl) return;
    const left = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
    if (left > 0) {
      countEl.innerHTML = '<i></i>有效期 ' + pad(Math.floor(left / 60)) + ':' + pad(left % 60);
      if (qr) qr.style.opacity = '';
      if (hintEl) hintEl.innerHTML = originalHint;
      return;
    }
    countEl.innerHTML = '<i></i>二维码已过期';
    if (qr) qr.style.opacity = '.35';
    if (hintEl) hintEl.textContent = '二维码已过期，请关闭后重新打开';
    if (countdown) { clearInterval(countdown); countdown = null; }
  }
  function startCountdown(seconds) {
    if (countdown) { clearInterval(countdown); countdown = null; }
    deadline = Date.now() + Math.max(0, Number(seconds) || 0) * 1000;
    tick();
    if (deadline > Date.now()) countdown = setInterval(tick, 1000);
  }
  function setExpired() {
    clearQr();
    if (codeEl) codeEl.innerHTML = '—<small>配对码</small>';
    if (countEl) countEl.innerHTML = '<i></i>二维码已过期';
    if (hintEl) hintEl.textContent = '二维码已过期，请关闭后重新打开';
  }
  if (copyBtn) copyBtn.addEventListener('click', (ev) => {
    ev.preventDefault();
    ev.stopImmediatePropagation();
    post({type: 'pair-qr-copy'});
  });
  if (doneBtn) doneBtn.addEventListener('click', (ev) => {
    ev.preventDefault();
    ev.stopImmediatePropagation();
    post({type: 'pair-qr-close'});
  });
  if (closeBtn) closeBtn.addEventListener('click', (ev) => {
    ev.preventDefault();
    ev.stopImmediatePropagation();
    post({type: 'pair-qr-close'});
  });
  overlay.addEventListener('click', (ev) => {
    if (ev.target === overlay) post({type: 'pair-qr-close'});
  });
  document.addEventListener('keydown', (ev) => {
    if (ev.key === 'Escape') post({type: 'pair-qr-close'});
  });
  window.addEventListener('dsh-message', (ev) => {
    const data = ev.detail || {};
    if (data.type === 'pair-qr-state') {
      if (data.expired || !data.qr_payload) {
        setExpired();
        return;
      }
      setCode(data.code || '');
      drawQr(data.qr_payload);
      startCountdown(Number(data.expires_in) || 0);
    } else if (data.type === 'pair-qr-copied' && copyBtn) {
      copyBtn.textContent = '已复制';
      clearTimeout(copyReset);
      copyReset = setTimeout(() => { copyBtn.textContent = originalCopy; }, 1200);
    }
  });
  clearQr();
  if (codeEl) codeEl.innerHTML = '—<small>配对码</small>';
  if (countEl) countEl.innerHTML = '<i></i>等待生成';
  if (hintEl) hintEl.innerHTML = originalHint;
})();
</script>"""


PAIR_CONFIRM_SHIM = r"""<script>
(() => {
  const overlay = document.querySelector('.link-overlay');
  if (!overlay) return;
  const post = (data) => {
    try { if (window.DSH && window.DSH.post) window.DSH.post(data); } catch (e) {}
  };
  const nameEl = overlay.querySelector('.link-dev2-copy strong');
  const metaEl = overlay.querySelector('.link-dev2-copy span');
  const rows = Array.from(overlay.querySelectorAll('.link-rows > div'));
  const values = rows.map((row) => row.querySelector('b'));
  const buttons = Array.from(overlay.querySelectorAll('.link-foot .btn'));
  const rejectBtn = buttons.find((b) => (b.textContent || '').trim() === '拒绝');
  const allowBtn = buttons.find((b) => (b.textContent || '').trim() === '允许关联');
  const closeBtn = overlay.querySelector('.link-close');
  function stop(ev) { ev.preventDefault(); ev.stopImmediatePropagation(); }
  function setValues(data) {
    if (nameEl) nameEl.textContent = data.name || '手机';
    if (metaEl) metaEl.textContent = data.meta || '';
    const vals = [
      data.ip || '—', data.code || '—', data.time || '—', data.mode || '—',
    ];
    values.forEach((el, i) => { if (el) el.textContent = vals[i] || '—'; });
  }
  if (allowBtn) allowBtn.addEventListener('click', (ev) => {
    stop(ev);
    post({type: 'pair-confirm-allow'});
  });
  if (rejectBtn) rejectBtn.addEventListener('click', (ev) => {
    stop(ev);
    post({type: 'pair-confirm-reject'});
  });
  if (closeBtn) closeBtn.addEventListener('click', (ev) => {
    stop(ev);
    post({type: 'pair-confirm-close'});
  });
  overlay.addEventListener('click', (ev) => {
    if (ev.target === overlay) post({type: 'pair-confirm-close'});
  });
  document.addEventListener('keydown', (ev) => {
    if (ev.key === 'Escape') post({type: 'pair-confirm-close'});
  });
  window.addEventListener('dsh-message', (ev) => {
    const data = ev.detail || {};
    if (data.type === 'pair-confirm-state') setValues(data);
  });
})();
</script>"""


def _remove_element_markup(html: str, class_token: str) -> str:
    """Remove the first balanced <div class="... class_token ..."> block."""
    match = re.search(
        r'<div\b[^>]*class="[^"]*\b' + re.escape(class_token) +
        r'\b[^"]*"[^>]*>', html, re.I)
    if not match:
        return html
    start = match.start()
    depth = 0
    cursor = start
    tag_re = re.compile(r"<div\b|</div\s*>", re.I)
    while True:
        token = tag_re.search(html, cursor)
        if not token:
            return html
        cursor = token.end()
        if token.group(0).lower().startswith("</"):
            depth -= 1
            if depth == 0:
                return html[:start] + html[cursor:]
        else:
            depth += 1


def _strip_legacy_settings_behavior(script: str) -> str:
    """Remove design-only model-status simulation that fights the host.

    The design page paints local/online status from fake variables and fills
    a hard-coded vision-pair list.  The real bridge supplies both values, so
    keeping that code only makes the status flicker and can overwrite a model
    path with an example path.
    """
    script = re.sub(
        r"function paintConfigStatus\(el,tone,text\)\{.*?\nsyncOnlineConfigStatus\(\);\s*\n",
        "", script, count=1, flags=re.S)
    start = script.find("const visionPairs=[")
    if start >= 0:
        end = script.find("];", start)
        if end >= 0:
            script = script[:start] + "const visionPairs=[];" + script[end + 2:]
    return script


def build_page(source: Path, selector: str, width: int, height: int,
               page_id: str) -> dict:
    text = source.read_text(encoding="utf-8")
    styles = re.findall(r"<style[^>]*>(.*?)</style>", text, re.S | re.I)
    styles = [strip_mobile_media(style) for style in styles]
    # The in-page 气泡文案 preview popup was a design-draft demo.  The real
    # button shows the live bubble above the desktop pet, so there must be no
    # extra modal (and no old black-backed avatar JPEG) in the shipped pages.
    styles = [re.sub(r"\.pet-demo-head\s*\{[^{}]*\}", "", style)
              for style in styles]
    body_match = re.search(r"<body[^>]*>", text)
    if not body_match:
        raise ValueError(f"no body in {source}")
    body_open = body_match.group(0)
    body_start = body_match.end()
    body_end = text.lower().rfind("</body>")
    if body_end < body_start:
        body_end = len(text)
    body_content = text[body_start:body_end]
    scripts = re.findall(r"<script[^>]*>.*?</script>", body_content,
                         re.S | re.I)
    # The design draft ships a self-contained fake local-service state
    # machine.  It is not wired to the host and its 一键部署 handler starts
    # fake timers that overwrite the live service rows and attach fake button
    # handlers.  The real panel is driven only by the bridge + host snapshot.
    scripts = [
        script for script in scripts
        if not re.search(r"var\s+DEPLOYED\s*=\s*\{\s*asr\s*:", script)
    ]
    # The new design ships a click-driven fake model-load progress script.
    # The live page derives the same bars from local-status.loading instead,
    # so drop the simulation or it would stop after ~3s regardless of load.
    scripts = [
        script for script in scripts
        if not ('data-model-progress' in script and 'var loadTimer' in script)
    ]
    if page_id == "settings-control-add":
        # The design page reopens its sample "添加程序" dialog after a fixed
        # delay.  The bridge fills the real editing state immediately on ready;
        # leaving this timer in place overwrote it a fraction of a second later.
        scripts = [
            re.sub(r"setTimeout\(\s*\(\s*\)\s*=>\s*openProgramDialog\(null\)\s*,\s*280\s*\)\s*;",
                   "", script)
            for script in scripts
        ]
    if page_id.startswith("settings"):
        scripts = [_strip_legacy_settings_behavior(script) for script in scripts]
    # Keep markup that some design drafts place after the first script tag
    # (modal overlays such as the GPU-switch dialog), while still executing
    # all scripts after the markup in the generated page.
    markup = re.sub(r"<script[^>]*>.*?</script>", "", body_content,
                    flags=re.S | re.I)
    markup = _remove_element_markup(markup, "pet-demo")
    overrides = f"""
/* WebView2 窗口适配：{page_id}，视口 {width}x{height}，只显示设计稿窗口本体 */
html,body{{width:100%;height:100%;min-height:0;max-width:none;margin:0;overflow:hidden;background:var(--bg)}}
.stage{{width:100%;height:100%;min-height:0;max-width:none;margin:0;overflow:hidden}}
.topbar{{display:none!important}}
{selector}{{left:0!important;top:0!important;right:auto!important;bottom:auto!important;
  position:fixed!important;z-index:30!important;
  transform:none!important;width:{width}px!important;max-width:none!important;
  height:{height}px!important;box-shadow:none!important}}
.emotion-btn.active{{background:var(--primary-soft);border-color:var(--primary);color:var(--primary)}}
"""
    if page_id in OVERLAY_PAGE_IDS:
        # The dialog runs in a transparent WebView2 window over the live
        # settings window.  Keep only the modal + its own dimming layer.
        overrides += """
html,body{background:var(--bg)!important}
.stage,.workbench{background:transparent!important;background-image:none!important}
.stage:before,.workbench:before{display:none!important}
.window.settings-window{display:none!important}
.mdl-overlay,.pet-demo{display:none!important}
.persona-modal{align-items:center!important;justify-content:center!important}
"""
    early = f"""
<script>
window.addEventListener('error', function(e) {{
  try {{
    var msg = String(e.message || e.error || e);
    if (window.chrome && window.chrome.webview)
      window.chrome.webview.postMessage({{type:'error', message: msg, page:'{page_id}'}});
  }} catch (_) {{}}
}});
</script>
"""
    # Make the page id available to the bridge without overriding body attrs.
    body_open = body_open[:-1] + f' data-dsh-page="{page_id}">'
    pair_scripts = ""
    if page_id == "settings-pair-qr":
        pair_scripts = PAIR_QR_SHIM
    elif page_id == "settings-pair-confirm":
        pair_scripts = PAIR_CONFIRM_SHIM
    html = (
        "<!doctype html>\n<html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        f"<meta name=\"viewport\" content=\"width={width},height={height}\">"
        f"<title>{page_id}</title><style>" + "\n".join(styles) + "</style>"
        "<style>" + overrides + "</style>" + early + "</head>" + body_open + markup
        + "\n".join(scripts) + BRIDGE + CUSTOM_CONTROLS_SHIM + pair_scripts
        + "</body></html>"
    )
    target = OUT / f"{page_id}.html"
    target.write_text(html, encoding="utf-8")
    return {"id": page_id, "file": target.name, "source": source.name,
            "width": width, "height": height}


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = []
    for name, selector, width, height, page_id in WINDOW_PAGES:
        source = DESIGN / name
        if not source.is_file():
            print("missing", source)
            continue
        manifest.append(build_page(source, selector, width, height, page_id))
        print("built", page_id, width, height)
    (OUT / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print("pages:", len(manifest))
    # Base settings page is the overview page with all design-draft page switching.
    overview = OUT / "settings-overview.html"
    if overview.is_file():
        (OUT / "settings.html").write_text(overview.read_text(encoding="utf-8"),
                                           encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
