/* Shared mini-game settlement bridge.
 *
 * Active game pages keep their own self-contained game scripts.  This small
 * companion (loaded only after bf-bridge.js on those pages) applies the same
 * once-per-match rewards as PC MiniGame._react:
 *   win  -> mood +15, affection +0.6
 *   lose -> mood +0,  affection +0.3
 *   both -> hunger -5
 * The visible pet reaction is queued in state and consumed on m-pet.html.
 */
(function () {
  'use strict';
  var N = window.BFNative;
  if (!N || typeof N.storeGet !== 'function' || typeof N.storeSet !== 'function') return;
  var KEY = 'bf_state_v1';
  function clamp(value, fallback) {
    var n = Number(value);
    if (!isFinite(n)) n = fallback;
    return Math.max(0, Math.min(100, n));
  }
  function reactionLine(game, won, detail) {
    detail = detail || {};
    if (game === 'rps' || game === 'dice') {
      var you = Math.max(0, Math.floor(Number(detail.you) || 0));
      var pet = Math.max(0, Math.floor(Number(detail.pet) || 0));
      if (won) return '用户以 ' + you + ' : ' + pet + ' 赢下 3 局 2 胜！';
      return '大肥鱼以 ' + pet + ' : ' + you + ' 赢下 3 局 2 胜～';
    }
    if (game === 'ttt') {
      return won ? '井字棋比赛赢啦！先到 3 分～' : '井字棋比赛输了…下次再来。';
    }
    if (game === 'mines') {
      return won ? '扫雷成功！所有安全格子都翻开了～' : '踩到雷了…下次小心一点～';
    }
    if (game === 'sudoku') {
      if (detail.line) return String(detail.line);
      return '数独完成啦！';
    }
    if (game === 'number') {
      if (detail.line) return String(detail.line);
      return won ? '猜中啦！' : '没猜中…下次一定猜得到～';
    }
    return won ? '你赢啦！' : '这局大肥鱼赢啦～';
  }
  window.__bfGameSettled = function (game, won, detail) {
    try {
      var g = String(game || '');
      if (!g) return false;
      var raw = N.storeGet(KEY, '');
      var state = raw ? JSON.parse(raw) : {};
      if (!state || typeof state !== 'object') state = {};
      if (!state.pet || typeof state.pet !== 'object') state.pet = {};
      var pet = state.pet;
      var win = won === true;
      var hungerBefore = clamp(pet.hunger, 99);
      var moodBefore = clamp(pet.mood, 99);
      var affectionBefore = clamp(pet.affection, 12);
      pet.hunger = clamp(hungerBefore - 5, 99);
      pet.mood = clamp(moodBefore + (win ? 15 : 0), 99);
      pet.affection = clamp(affectionBefore + (win ? 0.6 : 0.3), 12);
      state.pendingGameReaction = {
        game: g,
        won: win,
        line: reactionLine(g, win, detail),
        ts: Date.now()
      };
      N.storeSet(KEY, JSON.stringify(state));
      return true;
    } catch (err) {
      return false;
    }
  };
})();
