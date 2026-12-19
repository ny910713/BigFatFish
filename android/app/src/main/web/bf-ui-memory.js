/* Per-page navigation memory shared by every mobile page.
 *
 * Two deliberately different lifetimes (round32):
 *
 *  - Scroll positions live in sessionStorage. They survive TAB switches and
 *    parent/child page links inside the same WebView/app session. When the
 *    user actively closes the app/task (or the process dies), the fresh
 *    WebView has an empty scroll map, so the three TAB roots reopen at the top.
 *  - Slider/switch snapshots live in localStorage across app restarts. They
 *    mirror the visible controls for navigation audit; displayed values remain
 *    driven by canonical persisted business state (bf_state_v1), so reopening
 *    the app keeps the chosen scale, volume, etc. and an older DOM snapshot can
 *    never undo a migration or reset.
 */
(function () {
  'use strict';
  var CONTROL_KEY = 'bf:ui_navigation_v1';
  var SCROLL_KEY = 'bf:ui_navigation_scroll_v1';
  var MAX_PAGES = 80;
  var initialized = false;
  var restoring = false;
  var saveTimer = null;
  var restoreTimers = [];

  function readMap(storage, key) {
    try {
      var value = JSON.parse(storage.getItem(key) || '{}');
      return value && typeof value === 'object' && !Array.isArray(value) ? value : {};
    } catch (err) {
      return {};
    }
  }

  function writeMap(storage, key, memory) {
    try {
      var keys = Object.keys(memory);
      if (keys.length > MAX_PAGES) {
        keys.sort(function (a, b) {
          return Number(memory[b] && memory[b].ts || 0) - Number(memory[a] && memory[a].ts || 0);
        });
        keys.slice(MAX_PAGES).forEach(function (entryKey) { delete memory[entryKey]; });
      }
      storage.setItem(key, JSON.stringify(memory));
      return true;
    } catch (err) {
      return false;
    }
  }

  function readMemory() { return readMap(window.localStorage, CONTROL_KEY); }
  function writeMemory(memory) { return writeMap(window.localStorage, CONTROL_KEY, memory); }
  function readScrollMemory() { return readMap(window.sessionStorage, SCROLL_KEY); }
  function writeScrollMemory(memory) { return writeMap(window.sessionStorage, SCROLL_KEY, memory); }

  function pageKey() {
    return (window.location.pathname.split('/').pop() || '') + (window.location.search || '');
  }

  function entryFor(memory) {
    var key = pageKey();
    var value = memory[key];
    if (!value || typeof value !== 'object') value = {};
    memory[key] = value;
    return value;
  }

  function scrollTargets() {
    var out = [];
    var root = document.scrollingElement || document.documentElement;
    if (root) out.push({ key: 'window', el: root });
    var main = document.querySelector('main.screen');
    if (main) out.push({ key: 'main.screen', el: main });
    var pet = document.getElementById('petScroll');
    if (pet) out.push({ key: '#petScroll', el: pet });
    return out;
  }

  function rangeKey(el, index) {
    var label = el.getAttribute('aria-label');
    if (label) return label;
    if (el.id) return '#' + el.id;
    return 'range-' + index;
  }

  function switchKey(el, index) {
    var label = el.getAttribute('aria-label');
    if (label) return label;
    if (el.id) return '#' + el.id;
    return 'switch-' + index;
  }

  function capture() {
    if (!initialized) return false;
    var now = Date.now();

    // Scroll: process/WebView-session scoped, never restored after a cold open.
    var scrollMemory = readScrollMemory();
    var scrollEntry = entryFor(scrollMemory);
    var scrolls = {};
    scrollTargets().forEach(function (target) {
      // Keep the old max alongside the position. If the page was at its
      // bottom and new content has since made it taller (for example a chat
      // history), "bottom" is an anchor, not the obsolete pixel number 0.
      scrolls[target.key] = [
        Math.max(0, target.el.scrollTop),
        Math.max(0, target.el.scrollLeft),
        Math.max(0, target.el.scrollHeight - target.el.clientHeight)
      ];
    });
    scrollEntry.scrolls = scrolls;
    scrollEntry.ts = now;
    var scrollSaved = writeScrollMemory(scrollMemory);

    // Controls: persistent visible-value snapshots for navigation audit.
    var memory = readMemory();
    var entry = entryFor(memory);
    var ranges = {};
    Array.prototype.forEach.call(document.querySelectorAll('input[type="range"]'), function (el, index) {
      ranges[rangeKey(el, index)] = String(el.value);
    });
    var switches = {};
    Array.prototype.forEach.call(document.querySelectorAll('button.switch'), function (el, index) {
      switches[switchKey(el, index)] = el.getAttribute('aria-pressed') === 'true';
    });
    var toggles = {};
    Array.prototype.forEach.call(document.querySelectorAll('input.sw-ctl'), function (el, index) {
      toggles[switchKey(el, index)] = !!el.checked;
    });
    if (Object.prototype.hasOwnProperty.call(entry, 'scrolls')) delete entry.scrolls;
    entry.ranges = ranges;
    entry.switches = switches;
    entry.toggles = toggles;
    entry.ts = now;
    var controlsSaved = writeMemory(memory);
    return scrollSaved && controlsSaved;
  }

  function scheduleSave(delay) {
    if (!initialized || restoring) return;
    if (saveTimer) window.clearTimeout(saveTimer);
    saveTimer = window.setTimeout(function () {
      saveTimer = null;
      capture();
    }, delay == null ? 80 : delay);
  }

  function stopRestore() {
    restoring = false;
    restoreTimers.forEach(function (timer) {
      if (timer && timer.cancel) timer.cancel();
      else window.clearTimeout(timer);
    });
    restoreTimers = [];
  }

  function restoreScrolls(entry) {
    if (!entry || !entry.scrolls) return;
    stopRestore();
    restoring = true;
    function apply() {
      if (!restoring) return;
      scrollTargets().forEach(function (target) {
        var saved = entry.scrolls[target.key];
        if (!Array.isArray(saved)) return;
        var currentMax = Math.max(0, target.el.scrollHeight - target.el.clientHeight);
        var top = Math.max(0, Number(saved[0]) || 0);
        var left = Math.max(0, Number(saved[1]) || 0);
        var savedMax = Number(saved[2]);
        if (isFinite(savedMax) && savedMax >= 0 && top >= savedMax - 1 && currentMax > savedMax + 1) {
          top = currentMax;
        }
        top = Math.min(top, currentMax);
        if (Math.abs(target.el.scrollTop - top) > 0.5) target.el.scrollTop = top;
        if (Math.abs(target.el.scrollLeft - left) > 0.5) target.el.scrollLeft = left;
      });
    }
    apply();
    if (window.requestAnimationFrame) {
      window.requestAnimationFrame(function () { apply(); window.requestAnimationFrame(apply); });
    }
    [40, 120, 280, 520].forEach(function (ms) { restoreTimers.push(window.setTimeout(apply, ms)); });
    restoreTimers.push(window.setTimeout(function () { restoring = false; restoreTimers = []; }, 620));
  }

  function bind() {
    ['wheel', 'touchstart', 'pointerdown', 'keydown'].forEach(function (name) {
      window.addEventListener(name, function () { if (restoring) stopRestore(); }, { passive: true });
    });
    document.addEventListener('scroll', function () { scheduleSave(80); }, true);
    document.addEventListener('input', function (ev) {
      if (ev.target && ev.target.matches && ev.target.matches('input[type="range"]')) scheduleSave(30);
    });
    document.addEventListener('change', function (ev) {
      if (ev.target && ev.target.matches && ev.target.matches('input[type="range"]')) scheduleSave(30);
    });
    document.addEventListener('click', function (ev) {
      var target = ev.target && ev.target.closest ? ev.target.closest('button.switch, input.sw-ctl, label.switch') : null;
      if (target) scheduleSave(0);
    });
    window.addEventListener('pagehide', function () { stopRestore(); capture(); });
    window.addEventListener('beforeunload', function () { stopRestore(); capture(); });
    window.addEventListener('pageshow', function (ev) {
      if (ev && ev.persisted && !restoring) {
        var latest = readScrollMemory();
        restoreScrolls(latest[pageKey()] || {});
      }
    });
  }

  function dropLegacyLocalScrolls() {
    var memory = readMemory();
    var changed = false;
    Object.keys(memory).forEach(function (key) {
      if (memory[key] && Object.prototype.hasOwnProperty.call(memory[key], 'scrolls')) {
        delete memory[key].scrolls;
        changed = true;
      }
    });
    if (changed) writeMemory(memory);
  }

  function init() {
    if (initialized) return;
    initialized = true;
    bind();
    document.__bfUiBound = true;
    dropLegacyLocalScrolls();
    var saved = readScrollMemory()[pageKey()];
    if (saved) restoreScrolls(saved);
    // Ensure the current session has a baseline record for subsequent links.
    capture();
  }

  window.BFUiMemory = {
    init: init,
    restoreNow: init,
    capture: capture,
    pageKey: pageKey
  };

  // Standalone pages (the games) don't load bf-runtime; restore them when
  // their own scripts have finished. Runtime pages call init() in boot()
  // before revealing data-bf-ready, which makes this a no-op.
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init, { once: true });
  } else {
    window.setTimeout(init, 0);
  }
})();
