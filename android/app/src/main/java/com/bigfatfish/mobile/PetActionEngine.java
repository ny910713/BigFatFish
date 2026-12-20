package com.bigfatfish.mobile;

import android.content.Context;
import android.content.SharedPreferences;
import android.content.res.AssetManager;
import android.graphics.ImageDecoder;
import android.graphics.Matrix;
import android.graphics.Rect;
import android.graphics.drawable.AnimatedImageDrawable;
import android.graphics.drawable.Drawable;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;
import android.view.View;
import android.view.ViewGroup;
import android.widget.ImageView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.Set;

/**
 * Plays the converted PC action clips on the desktop overlay.
 *
 * Timing follows the PC ActionFrames player:
 *  - idle / selected-range actions are separated by the configured gap;
 *  - during the gap the blink clip plays every 7 seconds, otherwise the blink
 *    first frame is held;
 *  - clicking, dragging and the feeding actions force their clip immediately.
 */
final class PetActionEngine {
    private static final String TAG = "PetActionEngine";
    private static final String ASSET_ROOT = "pet_actions/";
    private static final String PREFS_NAME = "bf_state";
    private static final String STATE_KEY = "bf_state_v1";
    private static final long BLINK_INTERVAL_MS = 7000L;
    private static final long TICK_MS = 80L;

    private static final int MODE_NONE = 0;
    private static final int MODE_IDLE = 1;
    private static final int MODE_FORCED = 3;
    private static final int MODE_DRAG = 4;
    private static final int MODE_EXIT = 5;

    private static final int IDLE_NONE = 0;
    private static final int IDLE_PLAY = 1;
    private static final int IDLE_GAP = 2;
    private static final String HOLD_ID = "#hold";

    private static final class ActionDef {
        String id;
        String file;
        String role;
        long durationMs;
        int width;
        int height;
        int fps = 12;
        boolean loop;
        int[] topInsets;
    }

    private final Context context;
    private final ImageView targetView;
    private final AssetManager assets;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Random random = new Random();
    private final Map<String, ActionDef> defs = new HashMap<>();
    private final Map<String, String> stateIds = new HashMap<>();
    private final Map<String, List<String>> ranges = new LinkedHashMap<>();
    private final List<String> idleIds = new ArrayList<>();
    private final SharedPreferences statePrefs;
    private final SharedPreferences.OnSharedPreferenceChangeListener prefListener =
            new SharedPreferences.OnSharedPreferenceChangeListener() {
                @Override
                public void onSharedPreferenceChanged(SharedPreferences prefs, String key) {
                    if (STATE_KEY.equals(key)) {
                        handler.post(new Runnable() {
                            @Override
                            public void run() {
                                reloadSettings();
                            }
                        });
                    }
                }
            };

    private boolean ready = false;
    private boolean active = false;
    private int mode = MODE_NONE;
    private int idlePhase = IDLE_NONE;
    private String idleCurrent = "";
    private String blinkId = "";
    private String holdFile = "";
    // Canonical display geometry, emitted by tools/add_pet_action_tops.py from
    // the PC renderer: 340x350 canvas at 0.70 => 238x245 CSS px; every action
    // has a 203px visible height and is clipped to 94% of the canvas width.
    private float canvasWidth = 238f;
    private float canvasHeight = 245f;
    private float visibleHeight = 203f;
    private float maxWidth = 223.72f;
    private float bottomPad = 7.7f;
    private List<String> settingsCategories = new ArrayList<>();
    private List<String> rangePlaylist = new ArrayList<>();
    private String rangeSignature = "";
    private String idleLast = "";
    private long intervalMs = 60000L;
    private boolean autoAction = true;
    private long playEndsAt;
    private long gapEndsAt;
    private long nextBlinkAt;
    private long blinkUntil;
    private long forcedEndsAt;
    private boolean blinkPending;
    private long lastClickUptime;
    private int rapidClicks;
    private String lastClickAction = "";
    private String currentDisplayKey = "";
    private Drawable currentDrawable;
    private Drawable holdDrawable;
    private boolean exiting;
    private boolean tickPosted;
    private long exitEndsAt;
    private Runnable exitDone;
    private Runnable layoutListener;
    private long displayStartedAt;
    private float fitScale = 1f;
    private float fitDy = 0f;
    private int holdTopInset = 0;

    private final Runnable tickRunnable = new Runnable() {
        @Override
        public void run() {
            tickPosted = false;
            if (!active) return;
            advance(SystemClock.uptimeMillis());
            if (layoutListener != null) layoutListener.run();
            if (active) scheduleTick();
        }
    };

    PetActionEngine(Context context, ImageView targetView) {
        this.context = context;
        this.targetView = targetView;
        this.assets = context.getAssets();
        this.statePrefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
        loadManifest();
        reloadSettings();
        // applyPetScaleToView() resizes this ImageView and posts refit(); the
        // post can run before the next layout pass reports the new bounds.
        // Refit once more from the real bounds so the currently playing clip
        // immediately adopts the slider's chosen size.
        targetView.addOnLayoutChangeListener(new View.OnLayoutChangeListener() {
            @Override
            public void onLayoutChange(View v, int left, int top, int right, int bottom,
                                       int oldLeft, int oldTop, int oldRight, int oldBottom) {
                if (currentDrawable != null
                        && (right - left != oldRight - oldLeft
                        || bottom - top != oldBottom - oldTop)) {
                    applyFit();
                }
            }
        });
        if (statePrefs != null) {
            statePrefs.registerOnSharedPreferenceChangeListener(prefListener);
        }
    }

    boolean isReady() {
        return ready;
    }

    int getVisibleTopInView() {
        int inset = 0;
        if (HOLD_ID.equals(currentDisplayKey)) {
            inset = holdTopInset;
        } else {
            ActionDef def = defs.get(currentDisplayKey);
            if (def != null && def.topInsets != null && def.topInsets.length > 0) {
                int frames = def.topInsets.length;
                long elapsed = Math.max(0L, SystemClock.uptimeMillis() - displayStartedAt);
                int index = (int) Math.floor(elapsed * Math.max(1, def.fps) / 1000.0);
                if (def.loop) index %= frames;
                else index = Math.min(frames - 1, index);
                inset = def.topInsets[index];
            }
        }
        return Math.max(0, Math.round(fitDy + inset * fitScale));
    }

    void setOnLayoutChangedListener(Runnable listener) {
        layoutListener = listener;
    }

    void refit() {
        if (targetView != null) targetView.post(fitRunnable);
    }

    void setActive(boolean on) {
        if (active == on) return;
        active = on;
        cancelTick();
        if (!active) {
            mode = MODE_NONE;
            exiting = false;
            currentDisplayKey = "";
            return;
        }
        startIntroInternal();
        scheduleTick();
    }

    void startIntro() {
        if (!ready) return;
        active = true;
        cancelTick();
        startIntroInternal();
        scheduleTick();
    }

    void playExit(final Runnable done) {
        if (!active) {
            if (done != null) done.run();
            return;
        }
        cancelTick();
        exiting = true;
        String exitId = stateIds.get("exit");
        if (!has(exitId)) {
            active = false;
            exiting = false;
            mode = MODE_NONE;
            if (done != null) done.run();
            return;
        }
        mode = MODE_EXIT;
        exitEndsAt = SystemClock.uptimeMillis() + durationOf(exitId);
        exitDone = done;
        blinkPending = false;
        blinkUntil = 0L;
        nextBlinkAt = 0L;
        gapEndsAt = 0L;
        showAction(exitId);
        scheduleTick();
    }

    void triggerState(String key) {
        if (!active || exiting) return;
        startForced(stateIds.get(key));
    }

    void triggerPet() {
        if (!active || exiting) return;
        long now = SystemClock.uptimeMillis();
        if (lastClickUptime != 0L && now - lastClickUptime < 60000L) {
            rapidClicks += 1;
        } else {
            rapidClicks = 1;
        }
        lastClickUptime = now;
        String wave = stateIds.get("pet_wave");
        String shy = stateIds.get("pet_shy");
        String angry = stateIds.get("pet_angry");
        String action = null;
        if (rapidClicks >= 3 && has(angry)) {
            action = angry;
        } else if (has(wave) && has(shy)) {
            if (wave.equals(lastClickAction)) action = shy;
            else if (shy.equals(lastClickAction)) action = wave;
            else action = random.nextBoolean() ? wave : shy;
        } else if (has(wave)) {
            action = wave;
        } else if (has(shy)) {
            action = shy;
        } else if (has(angry)) {
            action = angry;
        }
        if (!has(action)) return;
        lastClickAction = action;
        startForced(action);
    }

    void startDrag() {
        if (!active || exiting) return;
        String drag = stateIds.get("drag");
        if (!has(drag)) return;
        mode = MODE_DRAG;
        blinkPending = false;
        blinkUntil = 0L;
        showAction(drag);
        scheduleTick();
    }

    void endDrag() {
        if (!active || exiting || mode != MODE_DRAG) return;
        mode = MODE_IDLE;
        String id = idleDisplay(SystemClock.uptimeMillis());
        if (id != null) {
            if (HOLD_ID.equals(id)) showHold();
            else showAction(id);
        }
        scheduleTick();
    }

    void release() {
        active = false;
        exiting = false;
        cancelTick();
        handler.removeCallbacksAndMessages(null);
        if (statePrefs != null) {
            statePrefs.unregisterOnSharedPreferenceChangeListener(prefListener);
        }
        stopCurrentAnimation();
        currentDrawable = null;
        holdDrawable = null;
        currentDisplayKey = "";
    }

    private boolean has(String id) {
        return id != null && defs.containsKey(id);
    }

    private long durationOf(String id) {
        ActionDef def = id == null ? null : defs.get(id);
        return def == null ? 1L : Math.max(1L, def.durationMs);
    }

    private void startForced(String id) {
        if (!has(id)) return;
        mode = MODE_FORCED;
        forcedEndsAt = SystemClock.uptimeMillis() + durationOf(id);
        blinkPending = false;
        blinkUntil = 0L;
        showAction(id);
        scheduleTick();
    }

    private void advance(long now) {
        if (mode == MODE_EXIT) {
            if (now >= exitEndsAt) {
                active = false;
                exiting = false;
                mode = MODE_NONE;
                Runnable done = exitDone;
                exitDone = null;
                cancelTick();
                if (done != null) done.run();
            }
            return;
        }
        if (mode == MODE_FORCED) {
            if (now < forcedEndsAt) return;
            mode = MODE_IDLE;
        }
        if (mode == MODE_DRAG) return;
        if (mode != MODE_IDLE) return;
        String id = idleDisplay(now);
        if (id == null) return;
        if (HOLD_ID.equals(id)) showHold();
        else showAction(id);
    }

    private void startIntroInternal() {
        mode = MODE_FORCED;
        exiting = false;
        exitDone = null;
        currentDisplayKey = "";
        idlePhase = IDLE_NONE;
        idleCurrent = "";
        playEndsAt = 0L;
        gapEndsAt = 0L;
        nextBlinkAt = 0L;
        blinkUntil = 0L;
        blinkPending = false;
        long now = SystemClock.uptimeMillis();
        String intro = stateIds.get("start");
        if (has(intro)) {
            forcedEndsAt = now + durationOf(intro);
            showAction(intro);
        } else {
            mode = MODE_IDLE;
            String id = idleDisplay(now);
            if (id == null) return;
            if (HOLD_ID.equals(id)) showHold();
            else showAction(id);
        }
    }

    private void scheduleTick() {
        if (!active || tickPosted) return;
        tickPosted = true;
        handler.postDelayed(tickRunnable, TICK_MS);
    }

    private void cancelTick() {
        handler.removeCallbacks(tickRunnable);
        tickPosted = false;
    }

    private long gapMs() {
        long interval = Math.max(20000L, Math.min(200000L, intervalMs));
        // PC 版关闭「自动动作」时 IDLE_SECONDS 设为极大值。
        return autoAction ? interval : 1000000000000L;
    }

    private String chooseIdle(long now) {
        String id = chooseIdleAction();
        if (id == null) return null;
        idlePhase = IDLE_PLAY;
        idleCurrent = id;
        playEndsAt = now + durationOf(id);
        if (nextBlinkAt == 0L) nextBlinkAt = now + BLINK_INTERVAL_MS;
        return id;
    }

    private String idleDisplay(long now) {
        if (idlePhase == IDLE_NONE) {
            String initial = chooseIdle(now);
            if (initial == null) return null;
        }
        if (idlePhase == IDLE_PLAY) {
            if (now < playEndsAt) {
                if (nextBlinkAt != 0L && now >= nextBlinkAt) blinkPending = true;
                return idleCurrent;
            }
            idlePhase = IDLE_GAP;
            blinkUntil = 0L;
            gapEndsAt = playEndsAt + gapMs();
        }
        if (idlePhase == IDLE_GAP) {
            // 与页面实现一致：修改间隔/自动动作开关会作用于当前空档。
            gapEndsAt = playEndsAt + gapMs();
            // The migrated 哈欠连天 clip is 10s long, longer than the 7s
            // trigger interval. Let the running animation finish, then rest
            // for at least max(interval,duration) before scheduling another.
            // Retriggering during playback used to extend blinkUntil forever.
            if (has(blinkId) && now < blinkUntil) return blinkId;
            // 眨眼优先于下一动作；眨眼播放中即使空档到期也先等它播完。
            if (now >= gapEndsAt) return chooseIdle(now);
            if (blinkPending || (nextBlinkAt != 0L && now >= nextBlinkAt)) {
                blinkPending = false;
                long blinkDurationMs = has(blinkId) ? durationOf(blinkId) : 0L;
                blinkUntil = blinkDurationMs > 0L ? now + blinkDurationMs : 0L;
                nextBlinkAt = now + blinkDurationMs + Math.max(BLINK_INTERVAL_MS, blinkDurationMs);
                if (blinkDurationMs > 0L) return blinkId;
            }
            return holdFile.isEmpty() ? null : HOLD_ID;
        }
        return idleCurrent;
    }

    private String chooseIdleAction() {
        String rangeId = pickRangeAction();
        if (rangeId != null) {
            idleLast = rangeId;
            return rangeId;
        }
        List<String> candidates = new ArrayList<>();
        for (String id : idleIds) {
            if (has(id)) candidates.add(id);
        }
        if (!candidates.isEmpty()) {
            if (!idleLast.isEmpty() && candidates.size() > 1) {
                List<String> others = new ArrayList<>();
                for (String id : candidates) {
                    if (!id.equals(idleLast)) others.add(id);
                }
                if (!others.isEmpty()) candidates = others;
            }
            String chosen = candidates.get(random.nextInt(candidates.size()));
            idleLast = chosen;
            return chosen;
        }
        List<String> fallback = new ArrayList<>();
        for (ActionDef def : defs.values()) {
            if ("idle".equals(def.role) && !def.id.equals(idleLast)) fallback.add(def.id);
        }
        if (fallback.isEmpty()) return null;
        String chosen = fallback.get(random.nextInt(fallback.size()));
        idleLast = chosen;
        return chosen;
    }

    private List<String> selectedCategories() {
        List<String> selected = new ArrayList<>();
        for (String category : settingsCategories) {
            if (ranges.containsKey(category)) selected.add(category);
        }
        Collections.sort(selected);
        return selected;
    }

    private String pickRangeAction() {
        List<String> selected = selectedCategories();
        if (selected.isEmpty()) {
            rangePlaylist.clear();
            rangeSignature = "";
            return null;
        }
        String signature = join(selected, "\u0001");
        if (!signature.equals(rangeSignature) || rangePlaylist.isEmpty()) {
            rebuildRangePlaylist(signature);
        }
        if (rangePlaylist.isEmpty()) return null;
        return rangePlaylist.remove(0);
    }

    private void rebuildRangePlaylist(String signature) {
        List<String> pool = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        for (String category : selectedCategories()) {
            List<String> ids = ranges.get(category);
            if (ids == null) continue;
            for (String id : ids) {
                if (has(id) && seen.add(id)) pool.add(id);
            }
        }
        Collections.shuffle(pool, random);
        if (pool.size() > 1 && !idleLast.isEmpty() && idleLast.equals(pool.get(0))) {
            int swap = 1 + random.nextInt(pool.size() - 1);
            Collections.swap(pool, 0, swap);
        }
        rangePlaylist = pool;
        rangeSignature = signature;
    }

    private void reloadSettings() {
        List<String> categories = new ArrayList<>();
        long interval = 60000L;
        boolean auto = true;
        try {
            String raw = statePrefs.getString(STATE_KEY, "");
            if (raw != null && !raw.isEmpty()) {
                JSONObject root = new JSONObject(raw);
                JSONObject pet = root.optJSONObject("pet");
                if (pet != null) {
                    JSONArray range = pet.optJSONArray("actionRange");
                    if (range != null) {
                        for (int i = 0; i < range.length(); i += 1) {
                            String name = range.optString(i, "");
                            if (!name.isEmpty()) categories.add(name);
                        }
                    }
                    double seconds = pet.optDouble("actionInterval", 60.0);
                    if (!Double.isNaN(seconds)) {
                        interval = Math.round(Math.max(20.0, Math.min(200.0, seconds)) * 1000.0);
                    }
                    auto = pet.optBoolean("autoAction", true);
                    // Match the one-time WebView migration: older builds had
                    // these two chips preselected while the setting did nothing.
                    boolean migrated = pet.optBoolean("actionModeV2", false);
                    if (!migrated && isLegacyDefault(categories)) categories.clear();
                }
            }
        } catch (Throwable error) {
            Log.w(TAG, "cannot read pet action settings", error);
        }
        boolean changed = !settingsCategories.equals(categories);
        settingsCategories = categories;
        intervalMs = interval;
        autoAction = auto;
        if (changed) {
            rangePlaylist.clear();
            rangeSignature = "";
        }
    }

    private static boolean isLegacyDefault(List<String> categories) {
        return categories.size() == 2 &&
                categories.contains("吃喝") &&
                categories.contains("节日");
    }

    private void loadManifest() {
        try {
            String text = readAsset(ASSET_ROOT + "manifest.json");
            JSONObject root = new JSONObject(text);
            JSONObject states = root.optJSONObject("states");
            if (states != null) {
                Iterator<String> keys = states.keys();
                while (keys.hasNext()) {
                    String key = keys.next();
                    stateIds.put(key, states.optString(key, ""));
                }
            }
            JSONArray idle = root.optJSONArray("idle");
            if (idle != null) {
                for (int i = 0; i < idle.length(); i += 1) {
                    String id = idle.optString(i, "");
                    if (!id.isEmpty()) idleIds.add(id);
                }
            }
            blinkId = root.optString("blink", "");
            holdFile = root.optString("hold", "");
            JSONObject display = root.optJSONObject("display");
            if (display != null) {
                canvasWidth = Math.max(1f, (float) display.optDouble("canvasWidth", canvasWidth));
                canvasHeight = Math.max(1f, (float) display.optDouble("canvasHeight", canvasHeight));
                visibleHeight = Math.max(1f, (float) display.optDouble("visibleHeight", visibleHeight));
                maxWidth = Math.max(1f, (float) display.optDouble("maxWidth", maxWidth));
                bottomPad = Math.max(0f, (float) display.optDouble("bottomPad", bottomPad));
            }
            JSONObject rangeObj = root.optJSONObject("ranges");
            if (rangeObj != null) {
                Iterator<String> keys = rangeObj.keys();
                while (keys.hasNext()) {
                    String category = keys.next();
                    JSONArray ids = rangeObj.optJSONArray(category);
                    if (ids == null) continue;
                    List<String> list = new ArrayList<>();
                    for (int i = 0; i < ids.length(); i += 1) {
                        String id = ids.optString(i, "");
                        if (!id.isEmpty()) list.add(id);
                    }
                    ranges.put(category, list);
                }
            }
            JSONObject actions = root.optJSONObject("actions");
            if (actions != null) {
                Iterator<String> keys = actions.keys();
                while (keys.hasNext()) {
                    String id = keys.next();
                    JSONObject obj = actions.optJSONObject(id);
                    if (obj == null) continue;
                    ActionDef def = new ActionDef();
                    def.id = id;
                    def.file = obj.optString("file", "");
                    def.role = obj.optString("role", "idle");
                    def.durationMs = obj.optLong("durationMs", 1L);
                    def.width = obj.optInt("width", 0);
                    def.height = obj.optInt("height", 0);
                    def.fps = Math.max(1, obj.optInt("fps", 12));
                    def.loop = obj.optBoolean("loop", true);
                    JSONArray tops = obj.optJSONArray("topInsets");
                    if (tops != null) {
                        def.topInsets = new int[tops.length()];
                        for (int i = 0; i < tops.length(); i += 1) {
                            def.topInsets[i] = tops.optInt(i, 0);
                        }
                    }
                    if (!def.file.isEmpty()) defs.put(id, def);
                }
            }
            ready = !defs.isEmpty();
            holdTopInset = Math.max(0, root.optInt("holdTop", 0));
        } catch (Throwable error) {
            ready = false;
            Log.w(TAG, "pet action manifest unavailable", error);
        }
    }

    private String readAsset(String path) throws IOException {
        try (InputStream input = assets.open(path)) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buffer = new byte[8192];
            int read;
            while ((read = input.read(buffer)) != -1) out.write(buffer, 0, read);
            return new String(out.toByteArray(), StandardCharsets.UTF_8);
        }
    }

    private void showAction(String id) {
        if (!has(id)) return;
        if (id.equals(currentDisplayKey) && currentDrawable != null) return;
        ActionDef def = defs.get(id);
        try {
            Drawable drawable = decodeFile(def.file);
            display(id, drawable);
        } catch (Throwable error) {
            Log.w(TAG, "cannot decode action " + id, error);
        }
    }

    private void showHold() {
        if (holdFile.isEmpty()) return;
        String key = "#hold";
        if (key.equals(currentDisplayKey) && currentDrawable != null) return;
        try {
            if (holdDrawable == null) holdDrawable = decodeFile(holdFile);
            display(key, holdDrawable);
        } catch (Throwable error) {
            Log.w(TAG, "cannot decode hold frame", error);
        }
    }

    private Drawable decodeFile(String file) throws IOException {
        ImageDecoder.Source source = ImageDecoder.createSource(assets, ASSET_ROOT + file);
        return ImageDecoder.decodeDrawable(source);
    }

    private void display(String key, Drawable drawable) {
        stopCurrentAnimation();
        currentDisplayKey = key;
        currentDrawable = drawable;
        targetView.setScaleType(ImageView.ScaleType.MATRIX);
        targetView.setAdjustViewBounds(false);
        targetView.setImageDrawable(drawable);
        if (drawable instanceof AnimatedImageDrawable) {
            AnimatedImageDrawable animated = (AnimatedImageDrawable) drawable;
            animated.setRepeatCount(AnimatedImageDrawable.REPEAT_INFINITE);
            animated.start();
        }
        displayStartedAt = SystemClock.uptimeMillis();
        targetView.post(fitRunnable);
    }

    private final Runnable fitRunnable = new Runnable() {
        @Override
        public void run() {
            applyFit();
        }
    };

    private void applyFit() {
        if (targetView == null || currentDrawable == null) return;
        int viewW = targetView.getWidth();
        int viewH = targetView.getHeight();
        if (viewW <= 0 || viewH <= 0) {
            ViewGroup.LayoutParams lp = targetView.getLayoutParams();
            if (lp != null) {
                viewW = lp.width;
                viewH = lp.height;
            }
        }
        int drawableW = currentDrawable.getIntrinsicWidth();
        int drawableH = currentDrawable.getIntrinsicHeight();
        if (viewW <= 0 || viewH <= 0 || drawableW <= 0 || drawableH <= 0) return;
        // Every clip is already cropped to its opaque union. Normalize that
        // union to the same visible height and bottom anchor as PC's
        // ActionFrames._composite_frame, then center/clip overflow horizontally
        // to PC's 94%-of-canvas max width. Width never constrains the height:
        // wide actions no longer make the character smaller than idle/static.
        float targetH = viewH * visibleHeight / canvasHeight;
        float scale = targetH / drawableH;
        float dx = (viewW - drawableW * scale) / 2f;
        float dy = viewH - viewH * bottomPad / canvasHeight - targetH;
        float shownW = drawableW * scale;
        float limitW = viewW * maxWidth / canvasWidth;
        if (shownW > limitW + 0.001f) {
            int clipW = Math.min(viewW, Math.round(limitW));
            int left = Math.max(0, Math.round((viewW - clipW) / 2f));
            targetView.setClipBounds(new Rect(left, 0, Math.min(viewW, left + clipW), viewH));
        } else {
            targetView.setClipBounds(null);
        }
        fitScale = scale;
        fitDy = dy;
        Matrix matrix = new Matrix();
        matrix.setScale(scale, scale);
        matrix.postTranslate(dx, dy);
        targetView.setImageMatrix(matrix);
        if (layoutListener != null) layoutListener.run();
    }

    private void stopCurrentAnimation() {
        if (currentDrawable instanceof AnimatedImageDrawable) {
            try {
                ((AnimatedImageDrawable) currentDrawable).stop();
            } catch (Throwable ignored) {
            }
        }
    }

    private static String join(List<String> values, String separator) {
        StringBuilder builder = new StringBuilder();
        for (int i = 0; i < values.size(); i += 1) {
            if (i > 0) builder.append(separator);
            builder.append(values.get(i));
        }
        return builder.toString();
    }
}
