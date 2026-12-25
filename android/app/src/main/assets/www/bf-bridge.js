/* JavaScript bridge between the mobile WebView pages and the Android shell.
 * In a desktop browser (used only for layout/testing) every native call has a
 * quiet local fallback so the pages still render and basic flows work.
 */
(function () {
  'use strict';

  var native = window.Android || null;
  var seq = 0;
  var pendingHttp = new Map();
  var pendingHttpStream = new Map();
  var pendingQr = new Map();
  var pendingTts = new Map();
  var pendingPrepare = new Map();
  var pendingLocal = new Map();
  var pendingContent = new Map();
  var pendingVision = new Map();
  var pendingVoice = new Map();
  var cachedLocalStateRaw = null;
  var cachedLocalStateValue = null;

  function nextId(prefix) {
    seq += 1;
    return prefix + seq;
  }

  function hasNative(name) {
    return !!(native && typeof native[name] === 'function');
  }

  function jsonParse(text, fallback) {
    try { return JSON.parse(text); } catch (err) { return fallback; }
  }

  function mockInfo() {
    return {
    version: '2.1.3',
    versionCode: 2010003,
      appName: '大肥鱼',
      deviceName: '浏览器预览',
      platform: 'Web',
      platformVersion: '',
      packageName: 'com.bigfatfish.mobile'
    };
  }

  function showBrowserToast(text) {
    var el = document.createElement('div');
    el.textContent = String(text || '');
    el.style.cssText = 'position:fixed;left:50%;bottom:86px;transform:translateX(-50%);' +
      'z-index:999999;max-width:80vw;padding:9px 14px;border-radius:14px;' +
      'background:rgba(15,23,42,.92);color:#fff;font:14px/1.4 system-ui;';
    document.body.appendChild(el);
    setTimeout(function () { el.remove(); }, 1800);
  }

  function toast(text) {
    if (hasNative('toast')) native.toast(String(text || ''));
    else showBrowserToast(text);
  }

  function storeGet(key, fallback) {
    try {
      if (hasNative('storeGet')) {
        var value = native.storeGet(String(key));
        return value == null ? fallback : value;
      }
      var local = window.localStorage.getItem('bf:' + key);
      return local == null ? fallback : local;
    } catch (err) {
      return fallback;
    }
  }

  function storeSet(key, value) {
    try {
      if (hasNative('storeSet')) {
        native.storeSet(String(key), String(value));
        return;
      }
      window.localStorage.setItem('bf:' + key, String(value));
    } catch (err) {
      /* storage is best-effort */
    }
  }

  function http(method, url, headers, body, timeoutMs) {
    return new Promise(function (resolve, reject) {
      var id = nextId('h');
      var timer = setTimeout(function () {
        pendingHttp.delete(id);
        reject(new Error('请求超时'));
      }, (Number(timeoutMs) || 30000) + 6000);
      pendingHttp.set(id, { resolve: resolve, reject: reject, timer: timer });
      if (hasNative('httpRequest')) {
        try {
          native.httpRequest(
            id, String(method || 'GET').toUpperCase(), String(url || ''),
            JSON.stringify(headers || {}),
            body == null ? '' : String(body),
            String(Number(timeoutMs) || 30000));
        } catch (err) {
          clearTimeout(timer);
          pendingHttp.delete(id);
          reject(new Error(String(err && err.message || err)));
        }
        return;
      }
      // Desktop preview fallback.
      var init = { method: String(method || 'GET').toUpperCase(), headers: headers || {} };
      if (body != null && init.method !== 'GET' && init.method !== 'HEAD')
        init.body = String(body);
      fetch(String(url || ''), init).then(function (resp) {
        return resp.text().then(function (text) {
          clearTimeout(timer);
          pendingHttp.delete(id);
          resolve({ status: resp.status, body: text });
        });
      }).catch(function (err) {
        clearTimeout(timer);
        pendingHttp.delete(id);
        reject(err instanceof Error ? err : new Error(String(err)));
      });
    });
  }

  window.__bfHttpResult = function (id, status, body, error) {
    var item = pendingHttp.get(String(id));
    if (!item) return;
    clearTimeout(item.timer);
    pendingHttp.delete(String(id));
    if (error) item.reject(new Error(String(error)));
    else item.resolve({ status: Number(status) || 0, body: String(body == null ? '' : body) });
  };

  /**
   * Incremental HTTP response. The onEvent callback receives
   * ('open', '', status), one or more ('chunk', text, status), then
   * ('end', '', status). On native Android each SSE line is a chunk; in the
   * browser preview the decoded fetch-reader pieces are forwarded as-is.
   */
  function httpStream(method, url, headers, body, timeoutMs, onEvent) {
    var streamId = null;
    var promise = new Promise(function (resolve, reject) {
      var id = nextId('hs');
      streamId = id;
      var item = {
        resolve: resolve, reject: reject, onEvent: onEvent,
        body: '', status: 0, done: false
      };
      var timer = setTimeout(function () {
        if (pendingHttpStream.get(id) !== item) return;
        pendingHttpStream.delete(id);
        reject(new Error('请求超时'));
      }, (Number(timeoutMs) || 30000) + 6000);
      item.timer = timer;
      pendingHttpStream.set(id, item);
      if (hasNative('httpStream')) {
        try {
          native.httpStream(id, String(method || 'GET').toUpperCase(), String(url || ''),
            JSON.stringify(headers || {}), body == null ? '' : String(body),
            String(Number(timeoutMs) || 30000));
        } catch (err) {
          clearTimeout(timer);
          pendingHttpStream.delete(id);
          reject(new Error(String(err && err.message || err)));
        }
        return;
      }
      var init = { method: String(method || 'GET').toUpperCase(), headers: headers || {} };
      if (body != null && init.method !== 'GET' && init.method !== 'HEAD') init.body = String(body);
      if (typeof AbortController === 'function') {
        item.abortController = new AbortController();
        init.signal = item.abortController.signal;
      }
      var emit = function (name, text, status) {
        if (pendingHttpStream.get(id) !== item) return;
        if (name === 'open') item.status = Number(status) || 0;
        if (name === 'chunk') item.body += String(text || '');
        if (typeof item.onEvent === 'function') {
          try { item.onEvent(name, String(text || ''), Number(status) || item.status); }
          catch (err) { /* page callback errors must not break the stream */ }
        }
        if (name === 'end') {
          clearTimeout(timer);
          pendingHttpStream.delete(id);
          resolve({ status: item.status || Number(status) || 0, body: item.body });
        }
      };
      fetch(String(url || ''), init).then(function (resp) {
        var status = Number(resp.status) || 0;
        emit('open', '', status);
        if (!resp.body || typeof resp.body.getReader !== 'function') {
          return resp.text().then(function (text) {
            emit('chunk', text, status);
            emit('end', '', status);
          });
        }
        var reader = resp.body.getReader();
        var decoder = new TextDecoder('utf-8');
        function pump() {
          return reader.read().then(function (part) {
            if (part.done) {
              var tail = decoder.decode();
              if (tail) emit('chunk', tail, status);
              emit('end', '', status);
              return;
            }
            var text = decoder.decode(part.value, { stream: true });
            if (text) emit('chunk', text, status);
            return pump();
          });
        }
        return pump();
      }).catch(function (err) {
        if (pendingHttpStream.get(id) !== item) return;
        clearTimeout(timer);
        pendingHttpStream.delete(id);
        reject(err instanceof Error ? err : new Error(String(err)));
      });
    });
    // Optional cooperative cancel; existing callers that only await the
    // promise keep the old interface unchanged.
    promise.cancel = function () {
      if (!streamId) return;
      var item = pendingHttpStream.get(streamId);
      if (!item || item.done) return;
      item.done = true;
      clearTimeout(item.timer);
      pendingHttpStream.delete(streamId);
      if (item.abortController) {
        try { item.abortController.abort(); } catch (err) { /* ignore */ }
      } else if (hasNative('httpStreamCancel')) {
        try { native.httpStreamCancel(streamId); } catch (err) { /* ignore */ }
      }
      item.reject(new Error('流式请求已取消'));
    };
    return promise;
  }

  window.__bfHttpStreamEvent = function (id, event, data, status) {
    var item = pendingHttpStream.get(String(id));
    if (!item) return;
    var name = String(event || '');
    if (name === 'chunk') item.body += String(data == null ? '' : data);
    if (name === 'open') item.status = Number(status) || 0;
    if (typeof item.onEvent === 'function') {
      try { item.onEvent(name, String(data == null ? '' : data), Number(status) || item.status); }
      catch (err) { /* ignore page callback failures */ }
    }
    if (name === 'end') {
      item.done = true;
      clearTimeout(item.timer);
      pendingHttpStream.delete(String(id));
      item.resolve({ status: item.status || Number(status) || 0, body: item.body });
    } else if (name === 'error') {
      clearTimeout(item.timer);
      pendingHttpStream.delete(String(id));
      item.reject(new Error(String(data || '流式请求失败')));
    }
  };

  function ttsSpeak(text, options, onEvent) {
    options = options || {};
    return new Promise(function (resolve, reject) {
      var id = nextId('t');
      var item = {
        resolve: resolve,
        reject: reject,
        onEvent: onEvent,
        preview: false,
        stage: '',
        paused: false,
        loadingTimer: null,
        playingTimer: null,
        doneTimer: null,
        remainingMs: 0,
        doneAt: 0
      };
      pendingTts.set(id, item);
      if (hasNative('ttsSpeak')) {
        try {
          native.ttsSpeak(
            id, String(text || ''), String(options.engine || 'piper'),
            String(options.voice || ''), String(options.rate == null ? 0 : options.rate),
            String(options.volume == null ? 55 : options.volume));
        } catch (err) {
          pendingTts.delete(id);
          reject(new Error(String(err && err.message || err)));
        }
        return;
      }
      // Desktop preview: emit the same lifecycle events without making noise.
      item.preview = true;
      item.stage = 'loading';
      function emit(event, detail) {
        if (pendingTts.get(id) !== item) return;
        if (typeof item.onEvent === 'function') {
          try { item.onEvent(String(event || ''), String(detail || '')); } catch (err) { /* ignore */ }
        }
      }
      function finishPreview(event, detail) {
        if (pendingTts.get(id) !== item) return;
        item.preview = false;
        clearTimeout(item.loadingTimer);
        clearTimeout(item.playingTimer);
        clearTimeout(item.doneTimer);
        pendingTts.delete(id);
        if (typeof item.onEvent === 'function') {
          try { item.onEvent(String(event || ''), String(detail || '')); } catch (err) { /* ignore */ }
        }
        if (event === 'error') item.reject(new Error(String(detail || '语音合成失败')));
        else item.resolve();
      }
      function scheduleDone(ms) {
        clearTimeout(item.doneTimer);
        item.remainingMs = Math.max(0, ms);
        item.doneAt = Date.now() + item.remainingMs;
        item.doneTimer = setTimeout(function () {
          if (pendingTts.get(id) !== item || item.paused) return;
          finishPreview('done', '');
        }, item.remainingMs);
      }
      function startPlaying() {
        if (pendingTts.get(id) !== item || item.paused) return;
        item.stage = 'playing';
        emit('playing', '');
        scheduleDone(item.remainingMs > 0 ? item.remainingMs : 380);
      }
      item.previewStartPlaying = startPlaying;
      item.previewFinish = finishPreview;
      item.loadingTimer = setTimeout(function () {
        if (pendingTts.get(id) !== item) return;
        emit('loading', '');
      }, 0);
      item.playingTimer = setTimeout(function () {
        if (pendingTts.get(id) !== item) return;
        item.stage = 'ready';
        startPlaying();
      }, 120);
    });
  }

  /**
   * One native read-aloud session shared by all pieces of a reply.
   * Real Android uses the queue methods on Android (same AudioTrack, synthesis
   * ahead of playback). Desktop preview simulates it with one harmless
   * lifecycle-only ttsSpeak at finish.
   */
  function ttsOpen(options, onEvent) {
    options = options || {};
    if (!hasNative('ttsQueueBegin')) {
      var pieces = [];
      var previewClosed = false;
      var previewResolve = null;
      var previewReject = null;
      var previewPromise = new Promise(function (resolve, reject) {
        previewResolve = resolve; previewReject = reject;
      });
      return {
        append: function (text) {
          if (previewClosed) return;
          if (String(text || '').trim()) pieces.push(String(text).trim());
        },
        appendPcm: function () { /* lifecycle-only preview has no audio sink */ },
        finish: function () {
          if (previewClosed) return;
          previewClosed = true;
          var previewText = pieces.join(' ') || '电脑端语音';
          ttsSpeak(previewText, options, onEvent).then(previewResolve, previewReject);
        },
        promise: previewPromise
      };
    }
    var id = nextId('tq');
    var resolvePromise = null;
    var rejectPromise = null;
    var promise = new Promise(function (resolve, reject) {
      resolvePromise = resolve; rejectPromise = reject;
    });
    var handle = { id: id, promise: promise, closed: false };
    pendingTts.set(id, {
      resolve: resolvePromise, reject: rejectPromise,
      onEvent: onEvent, preview: false
    });
    try {
      native.ttsQueueBegin(id, String(options.engine || 'piper'),
        String(options.voice || ''), String(options.rate == null ? 0 : options.rate),
        String(options.volume == null ? 55 : options.volume),
        String(options.sampleRate || 0));
    } catch (err) {
      pendingTts.delete(id);
      rejectPromise(err instanceof Error ? err : new Error(String(err)));
      handle.closed = true;
    }
    handle.append = function (text) {
      if (handle.closed || !String(text || '').trim()) return;
      try { native.ttsQueueText(id, String(text)); }
      catch (err) { handle.closed = true; rejectPromise(new Error(String(err && err.message || err))); }
    };
    handle.appendPcm = function (pcmBase64) {
      if (handle.closed || !pcmBase64) return;
      try { native.ttsQueuePcm(id, String(pcmBase64)); }
      catch (err) { handle.closed = true; rejectPromise(new Error(String(err && err.message || err))); }
    };
    handle.finish = function () {
      if (handle.closed) return;
      handle.closed = true;
      try { native.ttsQueueFinish(id); }
      catch (err) { rejectPromise(new Error(String(err && err.message || err))); }
    };
    return handle;
  }

  // PC-side CosyVoice2/MeloTTS is synthesized on the paired computer; the
  // native side only plays the returned mono PCM16 through the same AudioTrack
  // queue as local engines, so stop/pause/done/error behave identically.
  function ttsPlayPcm(pcmBase64, sampleRate, volume, onEvent) {
    return new Promise(function (resolve, reject) {
      if (!hasNative('ttsPlayPcm')) {
        if (native) {
          reject(new Error('当前客户端不支持播放电脑端语音'));
          return;
        }
        setTimeout(function () {
          if (typeof onEvent === 'function') {
            try { onEvent('playing', ''); onEvent('done', ''); } catch (err) { /* ignore */ }
          }
          resolve();
        }, 40);
        return;
      }
      var id = nextId('t');
      pendingTts.set(id, { resolve: resolve, reject: reject, onEvent: onEvent, preview: false });
      try {
        native.ttsPlayPcm(id, String(pcmBase64 || ''), String(sampleRate || 24000),
          String(volume == null ? 55 : volume));
      } catch (err) {
        pendingTts.delete(id);
        reject(new Error(String(err && err.message || err)));
      }
    });
  }

  window.__bfTtsEvent = function (id, event, detail) {
    var item = pendingTts.get(String(id));
    if (!item) return;
    if (typeof item.onEvent === 'function') {
      try { item.onEvent(String(event || ''), String(detail || '')); } catch (err) { /* ignore */ }
    }
    var name = String(event || '');
    if (name === 'error') {
      pendingTts.delete(String(id));
      item.reject(new Error(String(detail || '语音合成失败')));
    } else if (name === 'done') {
      pendingTts.delete(String(id));
      item.resolve();
    }
  };

  function prepareTts(engine, voice, onEvent) {
    if (typeof voice === 'function') {
      onEvent = voice;
      voice = '';
    }
    engine = String(engine || 'piper');
    voice = String(voice || '');
    return new Promise(function (resolve, reject) {
      var id = nextId('p');
      var item = {
        engine: engine,
        resolve: resolve,
        reject: reject,
        onEvent: onEvent
      };
      pendingPrepare.set(id, item);
      if (hasNative('ttsPrepare')) {
        try {
          native.ttsPrepare(id, engine, voice);
        } catch (err) {
          pendingPrepare.delete(id);
          reject(new Error(String(err && err.message || err)));
        }
        return;
      }
      // Desktop preview: the real engine is loaded by the Android bridge.
      setTimeout(function () {
        if (pendingPrepare.get(id) !== item) return;
        pendingPrepare.delete(id);
        if (typeof item.onEvent === 'function') {
          try { item.onEvent('ready', engine); } catch (err) { /* ignore */ }
        }
        item.resolve(engine);
      }, 60);
    });
  }

  window.__bfTtsPrepareEvent = function (id, event, detail) {
    var item = pendingPrepare.get(String(id));
    if (!item) return;
    var name = String(event || '');
    if (typeof item.onEvent === 'function') {
      try { item.onEvent(name, String(detail || '')); } catch (err) { /* ignore */ }
    }
    if (name === 'ready') {
      pendingPrepare.delete(String(id));
      item.resolve(String(detail || item.engine));
    } else if (name === 'error') {
      pendingPrepare.delete(String(id));
      item.reject(new Error(String(detail || '语音引擎加载失败')));
    }
  };

  function ttsStop() {
    if (hasNative('ttsStop')) {
      try { native.ttsStop(); } catch (err) { /* ignore */ }
      return;
    }
    pendingTts.forEach(function (item, id) {
      if (!item.preview) return;
      if (typeof item.previewFinish === 'function') {
        item.previewFinish('done', 'cancelled');
      } else {
        pendingTts.delete(id);
        item.resolve();
      }
    });
  }

  function ttsPause() {
    if (hasNative('ttsPause')) {
      try { native.ttsPause(); } catch (err) { /* ignore */ }
      return;
    }
    pendingTts.forEach(function (item) {
      if (!item.preview || item.paused) return;
      item.paused = true;
      if (item.stage === 'playing') {
        item.remainingMs = Math.max(0, item.doneAt - Date.now());
        clearTimeout(item.doneTimer);
      }
      if (typeof item.onEvent === 'function') {
        try { item.onEvent('paused', ''); } catch (err) { /* ignore */ }
      }
    });
  }

  function ttsResume() {
    if (hasNative('ttsResume')) {
      try { native.ttsResume(); } catch (err) { /* ignore */ }
      return;
    }
    pendingTts.forEach(function (item) {
      if (!item.preview || !item.paused) return;
      item.paused = false;
      if (typeof item.onEvent === 'function') {
        try { item.onEvent('resumed', ''); } catch (err) { /* ignore */ }
      }
      if (item.stage === 'playing' && typeof item.previewStartPlaying === 'function') {
        // Start a fresh timer for the remaining playback time.
        item.stage = 'ready';
        item.previewStartPlaying();
      } else if (item.stage === 'ready' && typeof item.previewStartPlaying === 'function') {
        item.previewStartPlaying();
      }
    });
  }

  function scanQr() {
    return new Promise(function (resolve, reject) {
      var id = nextId('q');
      pendingQr.set(id, { resolve: resolve, reject: reject });
      if (hasNative('scanQr')) {
        try { native.scanQr(id); }
        catch (err) {
          pendingQr.delete(id);
          reject(new Error(String(err && err.message || err)));
        }
        return;
      }
      var value = window.prompt('电脑端二维码链接（预览模式）', '');
      pendingQr.delete(id);
      if (value) resolve(String(value).trim());
      else reject(new Error('已取消扫码'));
    });
  }

  function startQrPreview(rect) {
    return new Promise(function (resolve, reject) {
      if (!hasNative('startQrPreview')) {
        reject(new Error('当前环境不支持相机预览扫码'));
        return;
      }
      var id = nextId('q');
      pendingQr.set(id, { resolve: resolve, reject: reject });
      try {
        native.startQrPreview(id, JSON.stringify(rect || {}));
      } catch (err) {
        pendingQr.delete(id);
        reject(new Error(String(err && err.message || err)));
      }
    });
  }

  function stopQrPreview() {
    if (hasNative('stopQrPreview')) {
      try { native.stopQrPreview(); } catch (err) { /* page may be leaving */ }
    }
  }

  function hideKeyboard() {
    if (hasNative('hideKeyboard')) {
      try { native.hideKeyboard(); } catch (err) { /* ignore */ }
    }
  }

  window.__bfQrResult = function (id, text, error) {
    var item = pendingQr.get(String(id));
    if (!item) return;
    pendingQr.delete(String(id));
    if (error) item.reject(new Error(String(error)));
    else item.resolve(String(text || ''));
  };

  function pickContent(kind) {
    return new Promise(function (resolve, reject) {
      if (!hasNative('pickContent')) {
        reject(new Error('当前预览环境不支持系统选择器，请在手机上使用'));
        return;
      }
      var id = nextId('c');
      pendingContent.set(id, { resolve: resolve, reject: reject });
      try {
        native.pickContent(id, String(kind || ''));
      } catch (err) {
        pendingContent.delete(id);
        reject(new Error(String(err && err.message || err)));
      }
    });
  }

  window.__bfContentResult = function (id, json, error) {
    var item = pendingContent.get(String(id));
    if (!item) return;
    pendingContent.delete(String(id));
    if (error) {
      item.reject(new Error(String(error)));
      return;
    }
    var parsed = jsonParse(json, null);
    if (!parsed || typeof parsed !== 'object') {
      item.reject(new Error('附件结果格式不正确'));
      return;
    }
    item.resolve(parsed);
  };

  function visionAnalysis(payload) {
    return new Promise(function (resolve, reject) {
      if (!hasNative('visionAnalysis')) {
        reject(new Error('当前预览环境不支持图片分析，请在手机上使用'));
        return;
      }
      var id = nextId('v');
      pendingVision.set(id, { resolve: resolve, reject: reject });
      try {
        native.visionAnalysis(id, JSON.stringify(payload || {}));
      } catch (err) {
        pendingVision.delete(id);
        reject(new Error(String(err && err.message || err)));
      }
    });
  }

  window.__bfVisionResult = function (id, text, error) {
    var item = pendingVision.get(String(id));
    if (!item) return;
    pendingVision.delete(String(id));
    if (error) item.reject(new Error(String(error)));
    else item.resolve(String(text || ''));
  };

  function voiceInput(onPartial) {
    return new Promise(function (resolve, reject) {
      if (!hasNative('startVoiceInput')) {
        var value = window.prompt('语音输入（预览模式）', '');
        if (value) resolve(String(value).trim());
        else reject(new Error('已取消语音输入'));
        return;
      }
      var id = nextId('s');
      pendingVoice.set(id, {
        resolve: resolve,
        reject: reject,
        onPartial: typeof onPartial === 'function' ? onPartial : null
      });
      try {
        native.startVoiceInput(id);
      } catch (err) {
        pendingVoice.delete(id);
        reject(new Error(String(err && err.message || err)));
      }
    });
  }

  function linkVoiceInput() {
    return new Promise(function (resolve, reject) {
      if (!hasNative('startLinkVoiceInput')) {
        reject(new Error('当前预览环境不支持电脑 FunASR 语音识别'));
        return;
      }
      var id = nextId('s');
      pendingVoice.set(id, { resolve: resolve, reject: reject, rawPcm: true });
      try {
        native.startLinkVoiceInput(id);
      } catch (err) {
        pendingVoice.delete(id);
        reject(new Error(String(err && err.message || err)));
      }
    });
  }

  window.__bfVoicePartial = function (id, text) {
    var item = pendingVoice.get(String(id));
    if (!item || typeof item.onPartial !== 'function') return;
    try { item.onPartial(String(text || '')); } catch (err) { /* ignore UI errors */ }
  };

  window.__bfVoiceResult = function (id, text, error) {
    var item = pendingVoice.get(String(id));
    if (!item) return;
    pendingVoice.delete(String(id));
    if (error) item.reject(new Error(String(error)));
    else if (item.rawPcm) item.resolve({ pcmBase64: String(text || ''), sampleRate: 16000, format: 'pcm_s16le' });
    else item.resolve(String(text || ''));
  };

  function prepareVoiceInput() {
    if (hasNative('prepareVoiceInput')) {
      try { native.prepareVoiceInput(); } catch (err) { /* ignore */ }
    }
  }

  function getOverlayState() {
    if (hasNative('getOverlayState')) {
      try { return String(native.getOverlayState() || 'off'); } catch (err) { return 'off'; }
    }
    return window.localStorage.getItem('bf:mockOverlay') === '1' ? 'on' : 'off';
  }

  function readAnalysisImage(ref) {
    if (hasNative('readAnalysisImage')) {
      var parsed = jsonParse(native.readAnalysisImage(String(ref || '')), null);
      if (!parsed || !parsed.ok) throw new Error(String(parsed && parsed.error || '读取图片失败'));
      return { ok: true, mime: String(parsed.mime || 'image/jpeg'), data: String(parsed.data || '') };
    }
    var value = String(ref || '');
    var match = value.match(/^data:(image\/[a-zA-Z0-9.+-]+);base64,(.+)$/);
    if (match) return { ok: true, mime: match[1].toLowerCase(), data: match[2] };
    throw new Error('当前预览环境不支持读取关联模式图片');
  }

  function setOverlay(enabled) {
    if (hasNative('setOverlay')) {
      try { return String(native.setOverlay(!!enabled) || 'off'); }
      catch (err) { return 'prompt'; }
    }
    window.localStorage.setItem('bf:mockOverlay', enabled ? '1' : '0');
    return enabled ? 'on' : 'off';
  }

  function overlayPetCommand(command, text, seconds) {
    if (!hasNative('overlayPetCommand')) return false;
    try {
      native.overlayPetCommand(String(command || ''), String(text || ''),
        seconds == null ? '' : String(seconds));
      return true;
    } catch (err) {
      return false;
    }
  }

  window.__bfOverlayState = function (state) {
    try {
      window.dispatchEvent(new CustomEvent('bf-overlay-state', { detail: { state: String(state || 'off') } }));
    } catch (err) { /* ignore */ }
  };

  function syncReminders(reminders) {
    try {
      if (hasNative('syncReminders')) native.syncReminders(JSON.stringify(reminders || []));
    } catch (err) { /* ignore */ }
  }

  function requestNotificationPermission() {
    if (hasNative('requestNotificationPermission')) {
      try { native.requestNotificationPermission(); } catch (err) { /* ignore */ }
    }
  }

  function requestExactAlarmPermission() {
    if (hasNative('requestExactAlarmPermission')) {
      try { native.requestExactAlarmPermission(); } catch (err) { /* ignore */ }
    }
  }

  function saveText(name, content) {
    if (hasNative('saveText')) {
      try {
        return native.saveText(String(name || ''), String(content || '')) !== false;
      } catch (err) {
        return false;
      }
    }
    return false;
  }

  function shareText(title, text) {
    if (hasNative('shareText')) {
      try { native.shareText(String(title || ''), String(text || '')); return; } catch (err) { /* ignore */ }
    }
    if (navigator.share) {
      navigator.share({ title: String(title || ''), text: String(text || '') }).catch(function () {});
    } else {
      copyText(String(text || ''));
      toast('已复制到剪贴板');
    }
  }

  function copyText(text) {
    if (hasNative('copyText')) {
      try { native.copyText(String(text || '')); return; } catch (err) { /* ignore */ }
    }
    if (navigator.clipboard) {
      navigator.clipboard.writeText(String(text || '')).catch(function () {});
    }
  }

  function saveImageToGallery(dataUrl) {
    var value = String(dataUrl || '');
    if (!/^data:image\/(png|jpe?g|webp|gif);base64,/i.test(value)) {
      toast('图片数据不可用，无法保存到相册');
      return false;
    }
    if (hasNative('saveImageToGallery')) {
      try {
        native.saveImageToGallery(value);
        return true;
      } catch (err) {
        toast('保存到相册失败，请重试');
        return false;
      }
    }
    // Desktop preview only: hand the image to the browser's normal download.
    // The installed Android app always uses the native MediaStore path above.
    try {
      var mime = value.slice(5, value.indexOf(';')).toLowerCase();
      var ext = mime === 'image/png' ? 'png' : (mime === 'image/webp' ? 'webp' :
        (mime === 'image/gif' ? 'gif' : 'jpg'));
      var link = document.createElement('a');
      link.href = value;
      link.download = '大肥鱼表情.' + ext;
      link.style.display = 'none';
      document.body.appendChild(link);
      link.click();
      setTimeout(function () { link.remove(); }, 0);
      toast('预览环境已下载图片；Android端将保存到相册');
      return true;
    } catch (err) {
      toast('当前环境无法保存到相册');
      return false;
    }
  }

  // ------------------------------------------------------------ local GGUF
  // Desktop preview only: a tiny in-memory simulation of the Android
  // LocalModelManager so that local-mode pages can be laid out and clicked.
  var MOCK_GROUPS = [
    { key: 'text', title: '文案类', subtitle: '聊天、角色扮演、文案分析、文案总结' },
    { key: 'vision', title: '视觉类', subtitle: '看图、图表、图文解析（含 mmproj）' }
  ];
  var MOCK_MODELS = [
    { id: 'text-01', name: 'Qwen3-0.6B Q4_K_M', desc: '超轻量聊天，低配设备首选', group: 'text', sizeBytes: 396705472, contextSize: 4096 },
    { id: 'text-02', name: 'Qwen2.5-1.5B-Instruct Q4_K_M', desc: '日常陪聊，轻快省内存', group: 'text', sizeBytes: 1117320736, contextSize: 3072 },
    { id: 'text-03', name: 'Qwen2.5-1.5B-Instruct Q6_K', desc: '中文更稳，推荐桌宠使用', group: 'text', sizeBytes: 1464178720, contextSize: 3072 },
    { id: 'text-04', name: 'Qwen2.5-Coder-1.5B Q8_0', desc: '代码补全与脚本生成', group: 'text', sizeBytes: 1894532160, contextSize: 2048 },
    { id: 'vision-01', name: 'Qwen3-VL-2B-Instruct Q4_K_M', desc: '轻量看图问答', group: 'vision', sizeBytes: 1926804800, contextSize: 2048 },
    { id: 'vision-02', name: 'Qwen3-VL-4B-Instruct Q5_K_M', desc: '图文理解，日常推荐', group: 'vision', sizeBytes: 3725695936, contextSize: 2048 }
  ];
  var mockLocal = null;
  var mockLocalTimers = {};

  function mockLoadLocal() {
    if (mockLocal) return mockLocal;
    var stored = null;
    try { stored = jsonParse(window.localStorage.getItem('bf:mockLocal'), null); } catch (err) { stored = null; }
    mockLocal = {
      downloaded: (stored && stored.downloaded) || { 'text-01': true },
      loadedId: (stored && stored.loadedId) || '',
      loadingId: '',
      visionLoadedId: (stored && stored.visionLoadedId) || '',
      visionLoadingId: '',
      visionError: ''
    };
    return mockLocal;
  }
  function mockSaveLocal() {
    if (!mockLocal) return;
    try {
      window.localStorage.setItem('bf:mockLocal', JSON.stringify({
        downloaded: mockLocal.downloaded,
        loadedId: mockLocal.loadedId,
        visionLoadedId: mockLocal.visionLoadedId,
        visionError: mockLocal.visionError || ''
      }));
    } catch (err) { /* ignore */ }
  }
  function mockModelStatus(id) {
    var local = mockLoadLocal();
    if (mockLocalTimers[id] && mockLocalTimers[id].kind === 'download') {
      var started = mockLocalTimers[id].started;
      var progress = Math.min(1, (Date.now() - started) / 1600);
      return { status: 'downloading', downloaded: false, progress: progress,
        downloadedBytes: Math.round(progress * (MOCK_MODELS.filter(function (m) { return m.id === id; })[0] || { sizeBytes: 0 }).sizeBytes) };
    }
    return local.downloaded[id]
      ? { status: 'downloaded', downloaded: true, progress: 1, downloadedBytes: null }
      : { status: 'missing', downloaded: false, progress: 0, downloadedBytes: 0 };
  }
  function mockLocalState() {
    var local = mockLoadLocal();
    var loaded = MOCK_MODELS.filter(function (m) { return m.id === local.loadedId; })[0] || null;
    return {
      supported: true,
      engineReady: true,
      engineVersion: 'browser-preview',
      engineError: '',
      loadedId: local.loadedId || '',
      loadedName: loaded ? loaded.name : '',
      loadingId: local.loadingId || '',
      visionSupported: true,
      visionLoadedId: local.visionLoadedId || '',
      visionLoadedName: (MOCK_MODELS.filter(function (m) {
        return m.id === local.visionLoadedId;
      })[0] || {}).name || '',
      visionLoadingId: local.visionLoadingId || '',
      visionError: local.visionError || '',
      visionPort: local.visionLoadedId ? 18999 : 0,
      busy: !!local.busy,
      externalDirOk: true,
      modelDir: '浏览器预览模拟目录',
      catalogError: '',
      groups: MOCK_GROUPS.map(function (group) {
        return {
          key: group.key, title: group.title, subtitle: group.subtitle,
          models: MOCK_MODELS.filter(function (m) { return m.group === group.key; })
            .map(function (m) { return { id: m.id, name: m.name, sizeBytes: m.sizeBytes }; })
        };
      }),
      models: MOCK_MODELS.map(function (m) {
        var status = mockModelStatus(m.id);
        return {
          id: m.id, name: m.name, desc: m.desc, group: m.group,
          contextSize: m.contextSize, sizeBytes: m.sizeBytes,
          downloadedBytes: status.downloadedBytes == null ? m.sizeBytes : status.downloadedBytes,
          progress: status.progress, status: status.status, error: '',
          downloaded: status.downloaded, loaded: local.loadedId === m.id,
          loading: local.loadingId === m.id
        };
      })
    };
  }
  function mockStartDownload(id) {
    var local = mockLoadLocal();
    if (local.downloaded[id] || mockLocalTimers[id]) return;
    mockLocalTimers[id] = { kind: 'download', started: Date.now() };
    setTimeout(function () {
      if (!mockLocalTimers[id]) return;
      delete mockLocalTimers[id];
      local.downloaded[id] = true;
      mockSaveLocal();
    }, 1650);
  }
  function mockCancelDownload(id) {
    delete mockLocalTimers[id];
  }
  function mockDeleteModel(id) {
    var local = mockLoadLocal();
    delete local.downloaded[id];
    if (local.loadedId === id) local.loadedId = '';
    if (local.visionLoadedId === id) local.visionLoadedId = '';
    if (local.visionLoadingId === id) local.visionLoadingId = '';
    mockCancelDownload(id);
    mockSaveLocal();
  }
  function mockLoadModel(id) {
    var local = mockLoadLocal();
    var model = MOCK_MODELS.filter(function (m) { return m.id === id; })[0];
    if (!model || !local.downloaded[id] || model.group !== 'text') return;
    if (local.loadedId === id) return;
    local.loadedId = '';
    local.loadingId = id;
    setTimeout(function () {
      if (local.loadingId !== id) return;
      local.loadingId = '';
      local.loadedId = id;
      mockSaveLocal();
    }, 700);
  }
  function mockUnloadModel() {
    var local = mockLoadLocal();
    local.loadedId = '';
    local.loadingId = '';
    mockSaveLocal();
  }
  function mockLoadVisionModel(id) {
    var local = mockLoadLocal();
    var model = MOCK_MODELS.filter(function (m) { return m.id === id; })[0];
    if (!model || !local.downloaded[id] || model.group !== 'vision') return;
    if (local.visionLoadedId === id) return;
    local.visionLoadedId = '';
    local.visionLoadingId = id;
    local.visionError = '';
    setTimeout(function () {
      if (local.visionLoadingId !== id) return;
      local.visionLoadingId = '';
      local.visionLoadedId = id;
      mockSaveLocal();
    }, 850);
  }
  function mockUnloadVisionModel() {
    var local = mockLoadLocal();
    local.visionLoadedId = '';
    local.visionLoadingId = '';
    local.visionError = '';
    mockSaveLocal();
  }
  function localState() {
    if (hasNative('localState')) {
      try {
        var raw = native.localState();
        if (raw === cachedLocalStateRaw && cachedLocalStateValue) {
          return cachedLocalStateValue;
        }
        var parsed = jsonParse(raw, null) ||
          { supported: false, engineError: '本地模型状态读取失败', groups: [], models: [] };
        cachedLocalStateRaw = raw;
        cachedLocalStateValue = parsed;
        return parsed;
      } catch (err) {
        return { supported: false, engineError: String(err && err.message || err), groups: [], models: [] };
      }
    }
    return mockLocalState();
  }
  function localDownload(id) {
    if (hasNative('localDownload')) {
      try { native.localDownload(String(id || '')); } catch (err) { /* ignore */ }
    } else {
      mockStartDownload(String(id || ''));
    }
  }
  function localCancel(id) {
    if (hasNative('localCancel')) {
      try { native.localCancel(String(id || '')); } catch (err) { /* ignore */ }
    } else {
      mockCancelDownload(String(id || ''));
    }
  }
  function localDelete(id) {
    if (hasNative('localDelete')) {
      try { native.localDelete(String(id || '')); } catch (err) { /* ignore */ }
    } else {
      mockDeleteModel(String(id || ''));
    }
  }
  function localLoad(id) {
    if (hasNative('localLoad')) {
      try { native.localLoad(String(id || '')); } catch (err) { /* ignore */ }
    } else {
      mockLoadModel(String(id || ''));
    }
  }
  function localUnload() {
    if (hasNative('localUnload')) {
      try { native.localUnload(); } catch (err) { /* ignore */ }
    } else {
      mockUnloadModel();
    }
  }
  function localLoadVision(id) {
    if (hasNative('localLoadVision')) {
      try { native.localLoadVision(String(id || '')); } catch (err) { /* ignore */ }
    } else {
      mockLoadVisionModel(String(id || ''));
    }
  }
  function localUnloadVision() {
    if (hasNative('localUnloadVision')) {
      try { native.localUnloadVision(); } catch (err) { /* ignore */ }
    } else {
      mockUnloadVisionModel();
    }
  }
  function localChat(messages, onDelta) {
    return new Promise(function (resolve, reject) {
      var id = nextId('l');
      pendingLocal.set(id, { resolve: resolve, reject: reject, onDelta: onDelta });
      if (hasNative('localChat')) {
        try {
          native.localChat(id, JSON.stringify(messages || []));
        } catch (err) {
          pendingLocal.delete(id);
          reject(new Error(String(err && err.message || err)));
        }
        return;
      }
      var local = mockLoadLocal();
      if (!local.loadedId) {
        pendingLocal.delete(id);
        reject(new Error('本地模型尚未加载'));
        return;
      }
      setTimeout(function () {
        var item = pendingLocal.get(id);
        if (!item) return;
        pendingLocal.delete(id);
        item.resolve('（桌面预览的本地模型模拟回复）我听见啦，等接入真实模型后会由手机本地推理。');
      }, 500);
    });
  }
  window.__bfLocalResult = function (id, ok, text, error) {
    var item = pendingLocal.get(String(id));
    if (!item) return;
    pendingLocal.delete(String(id));
    if (!ok) item.reject(new Error(String(error || '本地模型生成失败')));
    else item.resolve(String(text || ''));
  };
  window.__bfLocalToken = function (id, token) {
    var item = pendingLocal.get(String(id));
    if (!item || typeof item.onDelta !== 'function') return;
    try { item.onDelta(String(token == null ? '' : token)); } catch (err) { /* ignore */ }
  };

  window.BFNative = {
    isNative: !!native,
    info: function () {
      if (hasNative('getAppInfo')) {
        try { return jsonParse(native.getAppInfo(), mockInfo()) || mockInfo(); } catch (err) { return mockInfo(); }
      }
      return mockInfo();
    },
    storeGet: storeGet,
    storeSet: storeSet,
    http: http,
    httpStream: httpStream,
    ttsSpeak: ttsSpeak,
    ttsOpen: ttsOpen,
    ttsPlayPcm: ttsPlayPcm,
    prepareTts: prepareTts,
    ttsStop: ttsStop,
    ttsPause: ttsPause,
    ttsResume: ttsResume,
    scanQr: scanQr,
    hasQrPreview: hasNative('startQrPreview'),
    startQrPreview: startQrPreview,
    stopQrPreview: stopQrPreview,
    hideKeyboard: hideKeyboard,
    pickContent: pickContent,
    visionAnalysis: visionAnalysis,
    voiceInput: voiceInput,
    linkVoiceInput: linkVoiceInput,
    readAnalysisImage: readAnalysisImage,
    prepareVoiceInput: prepareVoiceInput,
    stopVoiceInput: function () {
      if (hasNative('stopVoiceInput')) {
        try { native.stopVoiceInput(); } catch (err) { /* ignore */ }
      }
    },
    getOverlayState: getOverlayState,
    setOverlay: setOverlay,
    overlayPetCommand: overlayPetCommand,
    syncReminders: syncReminders,
    requestNotificationPermission: requestNotificationPermission,
    requestExactAlarmPermission: requestExactAlarmPermission,
    shareText: shareText,
    copyText: copyText,
    saveImageToGallery: saveImageToGallery,
    saveText: saveText,
    localState: localState,
    localDownload: localDownload,
    localCancel: localCancel,
    localDelete: localDelete,
    localLoad: localLoad,
    localUnload: localUnload,
    localLoadVision: localLoadVision,
    localUnloadVision: localUnloadVision,
    localChat: localChat
  };
})();
