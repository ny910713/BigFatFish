package com.bigfatfish.mobile;

import android.animation.ObjectAnimator;
import android.animation.ValueAnimator;
import android.app.AlarmManager;
import android.app.Notification;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.ServiceInfo;
import android.graphics.Color;
import android.graphics.PixelFormat;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.SystemClock;
import android.provider.Settings;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.view.animation.AccelerateDecelerateInterpolator;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;

import org.json.JSONObject;

import java.util.Calendar;
import java.util.Random;

/**
 * The system-wide desktop pet and its independently positioned speech bubble.
 *
 * The page's pet preview and this service share one set of settings:
 *  - appearance.scale / showBubbles / bubbleScale / bubbleSeconds
 *  - behavior.autoAction / actionInterval / actionRanges (via PetActionEngine)
 *  - behavior.speak_interval (idle greeting cadence)
 *  - behavior.do_not_disturb
 *  - proactive.enabled (the PC app lets the proactive scheduler own unprompted
 *    openings instead of the old canned greetings).
 */
public class PetOverlayService extends Service {
    private static volatile boolean running = false;
    private static volatile PetOverlayService instance = null;

    private static final String[] CLICK_LINES = {
            "嘿嘿，好痒呀～",
            "大肥鱼在这里陪你！",
            "今天也要开开心心的哦。",
            "摸摸头会长大的！",
            "咕噜咕噜……舒服～",
            "要不要一起偷个懒？"
    };
    private static final String[] GREETINGS = {
            "早上好呀，今天也要元气满满！",
            "欢迎回来，大肥鱼一直在这里等你。",
            "嗨！摸摸我嘛～"
    };
    /** The old service always displayed this line on startup; used only to
     *  migrate an existing overlay position to the new pet-only window. */
    private static final String LEGACY_START_LINE =
            "今天也在好好陪你哦，要不要一起玩一局？";

    private static final int[][] SPEAK_INTERVALS = {
            {3, 5}, {5, 10}, {10, 20}, {20, 35}, {35, 60}
    };
    // Unified PC canvas at its default 0.70 scale (340x350 * 0.70).
    // PetActionEngine normalizes every clip/static to this same box; changing
    // the display scale only multiplies these dimensions.
    private static final float BASE_PET_WIDTH_DP = 238f;
    private static final float BASE_PET_HEIGHT_DP = 245f;
    private static final float BASE_BUBBLE_MAX_WIDTH_DP = 190f;
    private static final float BASE_BUBBLE_FONT_DP = 13f;
    private static final float BASE_BUBBLE_PAD_X_DP = 13f;
    private static final float BASE_BUBBLE_PAD_Y_DP = 9f;
    /** Old default pet window's centre-X inset and pet-bottom inset. */
    private static final float DEFAULT_PET_CENTER_INSET_DP = 115f;
    private static final float DEFAULT_PET_BOTTOM_INSET_DP = 136f;
    private static final float OLD_ROOT_WIDTH_DP = 198f;      // 190dp pet + 2×4dp padding
    private static final float OLD_ROOT_EXTRA_HEIGHT_DP = 251f; // 2×4dp padding + 5dp gap + 238dp pet
    private static final long STARTUP_GREETING_DELAY_MS = 1600L;
    private static final long TASK_REMOVED_REARM_DELAY_MS = 1500L;

    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Random random = new Random();

    private WindowManager windowManager;
    private WindowManager.LayoutParams params;
    private LinearLayout root;
    private ImageView pet;
    private PetActionEngine petActions;
    private SharedPreferences prefs;
    private SharedPreferences statePrefs;
    private float density;

    private int petWidthPx;
    private int petHeightPx;
    private float anchorX;
    private float anchorY;
    private boolean positionInitialized;

    private int petScalePct = 100;
    private int bubbleScalePct = 100;
    private int bubbleSeconds = 60;
    private int speakInterval = 1;
    private boolean showBubbles = true;
    private boolean dnd = false;
    private boolean proactiveEnabled = false;

    private TextView bubbleView;
    private SpeechBubbleDrawable bubbleDrawable;
    private WindowManager.LayoutParams bubbleParams;
    private boolean bubbleAttached = false;
    private String speechText = "";
    private long speechUntil = 0L;
    private Runnable speechHideRunnable;
    private Runnable startupGreetingRunnable;
    private Runnable idleGreetingRunnable;

    private int downRawX;
    private int downRawY;
    private int startX;
    private int startY;
    private boolean moved;
    private boolean dragging;
    private boolean closing;
    private long lastTapMillis = 0L;
    private ObjectAnimator bob;

    private final SharedPreferences.OnSharedPreferenceChangeListener stateListener =
            new SharedPreferences.OnSharedPreferenceChangeListener() {
                @Override
                public void onSharedPreferenceChanged(SharedPreferences sharedPreferences,
                                                      String key) {
                    if ("bf_state_v1".equals(key)) {
                        handler.post(new Runnable() {
                            @Override
                            public void run() {
                                reloadOverlaySettings(false);
                            }
                        });
                    }
                }
            };

    public static boolean isRunning() {
        return running;
    }

    /** Ask the running overlay to play its exit clip before removing itself. */
    public static void requestExit() {
        final PetOverlayService service = instance;
        if (service == null) return;
        service.handler.post(new Runnable() {
            @Override
            public void run() {
                service.requestOverlayExit();
            }
        });
    }

    /** Commands sent by the in-app pet page while this overlay is showing. */
    static void dispatchExternalCommand(String command, String text, String seconds) {
        final PetOverlayService service = instance;
        if (service == null) return;
        final String cmd = String.valueOf(command == null ? "" : command);
        final String message = String.valueOf(text == null ? "" : text);
        final String secs = String.valueOf(seconds == null ? "" : seconds);
        service.handler.post(new Runnable() {
            @Override
            public void run() {
                service.handleExternalCommand(cmd, message, secs);
            }
        });
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    /**
     * Every startForegroundService() call must be followed by startForeground,
     * including watchdog/sticky calls into a service that is already alive.
     * Otherwise Android 12+ throws ForegroundServiceDidNotStartInTimeException
     * about five seconds later (observed after recents removal in round32).
     */
    private boolean promoteToForeground() {
        try {
            Notification notification = Notifications.buildOverlay(this);
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                startForeground(Notifications.OVERLAY_NOTIFICATION_ID, notification,
                        ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
            } else {
                startForeground(Notifications.OVERLAY_NOTIFICATION_ID, notification);
            }
            return true;
        } catch (Throwable error) {
            return false;
        }
    }

    @Override
    public void onCreate() {
        super.onCreate();
        instance = this;
        density = getResources().getDisplayMetrics().density;
        prefs = getSharedPreferences("bf_native", Context.MODE_PRIVATE);
        statePrefs = getSharedPreferences("bf_state", Context.MODE_PRIVATE);
        Notifications.ensureChannels(this);
        if (!promoteToForeground()) {
            stopSelf();
            return;
        }
        // A sticky/null restart must never resurrect an overlay the user
        // explicitly turned off. startForeground was called first so the
        // system's foreground-service contract is still satisfied here.
        if (!prefs.getBoolean("overlay_wanted", false)) {
            stopSelf();
            return;
        }
        if (!Settings.canDrawOverlays(this)) {
            stopSelf();
            return;
        }
        windowManager = (WindowManager) getSystemService(Context.WINDOW_SERVICE);
        if (windowManager == null) {
            stopSelf();
            return;
        }
        reloadOverlaySettings(true);
        buildOverlay();
        statePrefs.registerOnSharedPreferenceChangeListener(stateListener);
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        // Watchdog/BootReceiver may call startForegroundService again while
        // this same Service instance is alive. Promote on every delivery,
        // before checking whether the user still wants the overlay.
        if (!promoteToForeground()) {
            stopSelf();
            return START_NOT_STICKY;
        }
        if (prefs == null || !prefs.getBoolean("overlay_wanted", false)
                || !Settings.canDrawOverlays(this)) {
            stopSelf();
            return START_NOT_STICKY;
        }
        return START_STICKY;
    }

    @Override
    public void onTaskRemoved(Intent rootIntent) {
        super.onTaskRemoved(rootIntent);
        if (prefs == null || !prefs.getBoolean("overlay_wanted", false)
                || !Settings.canDrawOverlays(this)) {
            return;
        }
        // The foreground service keeps running while the task is gone
        // (android:stopWithTask="false"). In addition, arm a system-owned
        // non-exact alarm: if an OEM kills this process right after recents
        // swipe, the PendingIntent still survives and BootReceiver re-starts
        // the sticky foreground service. It re-checks overlay_wanted and the
        // overlay permission, so pressing "收起" or force-stop is respected.
        try {
            Intent restore = new Intent(this, BootReceiver.class)
                    .setAction(BootReceiver.ACTION_RESTORE_OVERLAY);
            PendingIntent pending = PendingIntent.getBroadcast(this, 7120, restore,
                    PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
            AlarmManager alarms = (AlarmManager) getSystemService(Context.ALARM_SERVICE);
            if (alarms != null) {
                alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP,
                        System.currentTimeMillis() + TASK_REMOVED_REARM_DELAY_MS, pending);
            }
        } catch (Throwable ignored) {
            // START_STICKY and stopWithTask=false still keep the service.
        }
    }

    private int dp(float value) {
        return Math.round(value * density);
    }

    private int snapPercent(int value, int min, int max, int step) {
        int v = Math.max(min, Math.min(max, value));
        return min + Math.round((v - min) / (float) step) * step;
    }

    private boolean has(String id) {
        return id != null && !id.isEmpty();
    }

    // ------------------------------------------------------------ overlay view
    private void buildOverlay() {
        root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setGravity(Gravity.CENTER_HORIZONTAL);
        root.setPadding(dp(4), dp(4), dp(4), dp(4));
        root.setClickable(true);

        pet = new ImageView(this);
        pet.setImageResource(R.drawable.pet_overlay);
        pet.setScaleType(ImageView.ScaleType.FIT_CENTER);
        root.addView(pet, new LinearLayout.LayoutParams(petWidthPx, petHeightPx));

        View.OnTouchListener listener = new View.OnTouchListener() {
            @Override
            public boolean onTouch(View view, MotionEvent event) {
                return handleTouch(event);
            }
        };
        root.setOnTouchListener(listener);
        pet.setOnTouchListener(listener);

        params = new WindowManager.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
                WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                        | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
                PixelFormat.TRANSLUCENT);
        params.gravity = Gravity.TOP | Gravity.START;
        // Stay invisible until positionAfterLayout has resolved the saved anchor.
        params.x = -10000;
        params.y = -10000;
        try {
            windowManager.addView(root, params);
        } catch (Throwable error) {
            stopSelf();
            return;
        }
        try {
            petActions = new PetActionEngine(this, pet);
            if (petActions.isReady()) {
                petActions.setOnLayoutChangedListener(new Runnable() {
                    @Override
                    public void run() {
                        updateBubbleWindowPosition();
                    }
                });
                petActions.setActive(true);
            } else {
                petActions.release();
                petActions = null;
                startBob();
            }
        } catch (Throwable error) {
            petActions = null;
            startBob();
        }
        root.post(new Runnable() {
            @Override
            public void run() {
                positionAfterLayout();
            }
        });
        running = true;
    }

    private void startBob() {
        if (pet == null) return;
        bob = ObjectAnimator.ofFloat(pet, View.TRANSLATION_Y, 0f, -dp(6));
        bob.setDuration(2000);
        bob.setRepeatCount(ValueAnimator.INFINITE);
        bob.setRepeatMode(ValueAnimator.REVERSE);
        bob.setInterpolator(new AccelerateDecelerateInterpolator());
        bob.start();
    }

    private void positionAfterLayout() {
        if (root == null || params == null || windowManager == null) return;
        if (!positionInitialized) {
            initializeAnchorPosition();
            positionInitialized = true;
        }
        applyAnchorToWindow();
        scheduleStartupGreeting();
        scheduleIdleGreeting();
    }

    private void initializeAnchorPosition() {
        int screenW = getResources().getDisplayMetrics().widthPixels;
        int screenH = getResources().getDisplayMetrics().heightPixels;
        if (prefs.getBoolean("overlay_anchor_v2", false)) {
            anchorX = prefs.getFloat("overlay_anchor_x",
                    screenW - dp(DEFAULT_PET_CENTER_INSET_DP));
            anchorY = prefs.getFloat("overlay_anchor_y",
                    screenH - dp(DEFAULT_PET_BOTTOM_INSET_DP));
            return;
        }
        int oldX = prefs.getInt("overlay_x", Integer.MIN_VALUE);
        int oldY = prefs.getInt("overlay_y", Integer.MIN_VALUE);
        if (oldX != Integer.MIN_VALUE && oldY != Integer.MIN_VALUE) {
            // The old service anchored its window by the top-left of a root that
            // also contained the bubble. Preserve the pet's centre and bottom.
            float oldRootWidth = dp(OLD_ROOT_WIDTH_DP);
            float oldRootHeight = dp(OLD_ROOT_EXTRA_HEIGHT_DP) + legacyBubbleHeightPx();
            anchorX = oldX + oldRootWidth / 2f;
            anchorY = oldY + oldRootHeight - dp(4);
        } else {
            anchorX = screenW - dp(DEFAULT_PET_CENTER_INSET_DP);
            anchorY = screenH - dp(DEFAULT_PET_BOTTOM_INSET_DP);
        }
        prefs.edit()
                .putFloat("overlay_anchor_x", anchorX)
                .putFloat("overlay_anchor_y", anchorY)
                .putBoolean("overlay_anchor_v2", true)
                .apply();
    }

    private float legacyBubbleHeightPx() {
        TextView legacy = new TextView(this);
        legacy.setText(LEGACY_START_LINE);
        legacy.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f);
        legacy.setPadding(dp(9), dp(9), dp(13), dp(9));
        legacy.setLineSpacing(0f, 1.25f);
        legacy.setMaxWidth(dp(190));
        int widthSpec = View.MeasureSpec.makeMeasureSpec(dp(190), View.MeasureSpec.AT_MOST);
        int heightSpec = View.MeasureSpec.makeMeasureSpec(0, View.MeasureSpec.UNSPECIFIED);
        legacy.measure(widthSpec, heightSpec);
        return Math.max(0f, legacy.getMeasuredHeight());
    }

    private int rootWidthPx() {
        if (root == null) return petWidthPx;
        return petWidthPx + root.getPaddingLeft() + root.getPaddingRight();
    }

    private int rootHeightPx() {
        if (root == null) return petHeightPx;
        return petHeightPx + root.getPaddingTop() + root.getPaddingBottom();
    }

    private void applyAnchorToWindow() {
        if (root == null || params == null) return;
        params.x = Math.round(anchorX - root.getPaddingLeft() - petWidthPx / 2f);
        params.y = Math.round(anchorY - root.getPaddingTop() - petHeightPx);
        clampAndUpdate();
    }

    private void clampAndUpdate() {
        if (root == null || params == null || windowManager == null) return;
        int screenW = getResources().getDisplayMetrics().widthPixels;
        int screenH = getResources().getDisplayMetrics().heightPixels;
        int maxX = Math.max(0, screenW - rootWidthPx());
        int maxY = Math.max(0, screenH - rootHeightPx());
        params.x = Math.max(0, Math.min(params.x, maxX));
        params.y = Math.max(0, Math.min(params.y, maxY));
        try {
            windowManager.updateViewLayout(root, params);
        } catch (Throwable ignored) {
        }
        captureAnchorFromWindow();
        updateBubbleWindowPosition();
    }

    private void captureAnchorFromWindow() {
        if (root == null || params == null) return;
        anchorX = params.x + root.getPaddingLeft() + petWidthPx / 2f;
        anchorY = params.y + root.getPaddingTop() + petHeightPx;
    }

    private void saveAnchor() {
        if (prefs == null) return;
        prefs.edit()
                .putFloat("overlay_anchor_x", anchorX)
                .putFloat("overlay_anchor_y", anchorY)
                .putBoolean("overlay_anchor_v2", true)
                .apply();
    }

    private void updatePetDimensionsForScale() {
        float factor = Math.max(0.01f, petScalePct / 100f);
        petWidthPx = Math.max(1, Math.round(BASE_PET_WIDTH_DP * density * factor));
        petHeightPx = Math.max(1, Math.round(BASE_PET_HEIGHT_DP * density * factor));
    }

    private void applyPetScaleToView() {
        if (root == null || pet == null || params == null || !positionInitialized) {
            updatePetDimensionsForScale();
            return;
        }
        int oldW = petWidthPx;
        int oldH = petHeightPx;
        updatePetDimensionsForScale();
        if (oldW == petWidthPx && oldH == petHeightPx) return;
        ViewGroup.LayoutParams lp = pet.getLayoutParams();
        if (lp != null) {
            lp.width = petWidthPx;
            lp.height = petHeightPx;
            pet.setLayoutParams(lp);
        }
        root.requestLayout();
        applyAnchorToWindow();
        saveAnchor();
        if (petActions != null) petActions.refit();
        handler.post(new Runnable() {
            @Override
            public void run() {
                updateBubbleWindowPosition();
            }
        });
    }

    // -------------------------------------------------------------- touch/move
    private boolean handleTouch(MotionEvent event) {
        if (root == null || params == null) return false;
        if (closing) return true;
        switch (event.getActionMasked()) {
            case MotionEvent.ACTION_DOWN:
                downRawX = (int) event.getRawX();
                downRawY = (int) event.getRawY();
                startX = params.x;
                startY = params.y;
                moved = false;
                dragging = false;
                return true;
            case MotionEvent.ACTION_MOVE:
                int dx = (int) event.getRawX() - downRawX;
                int dy = (int) event.getRawY() - downRawY;
                if (!moved && Math.hypot(dx, dy) > dp(6)) moved = true;
                if (moved && !dragging) {
                    dragging = true;
                    if (petActions != null) petActions.startDrag();
                }
                if (moved) {
                    params.x = startX + dx;
                    params.y = startY + dy;
                    clampAndUpdate();
                }
                return true;
            case MotionEvent.ACTION_UP:
                if (moved) saveAnchor();
                else handleTap();
                if (dragging) {
                    dragging = false;
                    if (petActions != null) petActions.endDrag();
                }
                moved = false;
                return true;
            case MotionEvent.ACTION_CANCEL:
                if (moved) saveAnchor();
                if (dragging) {
                    dragging = false;
                    if (petActions != null) petActions.endDrag();
                }
                moved = false;
                return true;
            default:
                return false;
        }
    }

    private void handleTap() {
        long now = SystemClock.uptimeMillis();
        boolean doubleTap = now - lastTapMillis < 320L;
        lastTapMillis = doubleTap ? 0L : now;
        if (doubleTap) resetPosition();
        else applyTapStats();
        showSpeech(randomLine(CLICK_LINES), bubbleSeconds);
        if (petActions != null) petActions.triggerPet();
    }

    /** PC single-click pet_head(): mood +5, affection +1.0, hunger unchanged. */
    private void applyTapStats() {
        if (statePrefs == null) return;
        try {
            String raw = statePrefs.getString("bf_state_v1", "");
            if (raw == null || raw.isEmpty()) return;
            JSONObject root = new JSONObject(raw);
            JSONObject pet = root.optJSONObject("pet");
            if (pet == null) return;
            double mood = pet.optDouble("mood", 99.0);
            double affection = pet.optDouble("affection", 12.0);
            if (Double.isNaN(mood)) mood = 99.0;
            if (Double.isNaN(affection)) affection = 12.0;
            pet.put("mood", Math.max(0.0, Math.min(100.0, mood + 5.0)));
            pet.put("affection", Math.max(0.0, Math.min(100.0, affection + 1.0)));
            statePrefs.edit().putString("bf_state_v1", root.toString()).apply();
            MainActivity.notifyNativeStatsChanged();
        } catch (Throwable error) {
            // A malformed legacy state must not break clicking the floating pet.
        }
    }

    private void resetPosition() {
        int screenW = getResources().getDisplayMetrics().widthPixels;
        int screenH = getResources().getDisplayMetrics().heightPixels;
        anchorX = screenW - dp(DEFAULT_PET_CENTER_INSET_DP);
        anchorY = screenH - dp(DEFAULT_PET_BOTTOM_INSET_DP);
        saveAnchor();
        applyAnchorToWindow();
    }

    // ------------------------------------------------------------------ speech
    private String randomLine(String[] lines) {
        if (lines == null || lines.length == 0) return "";
        return lines[random.nextInt(lines.length)];
    }

    private String startupGreetingLine() {
        int hour = Calendar.getInstance().get(Calendar.HOUR_OF_DAY);
        if (hour < 5) return "这么晚还没睡呀？大肥鱼陪你。";
        if (hour < 11) return randomLine(GREETINGS);
        if (hour < 18) return "下午好！要不要摸摸鱼？";
        return "晚上好呀，今天辛苦了。";
    }

    private boolean currentSpeechActive() {
        return !speechText.isEmpty() && SystemClock.uptimeMillis() < speechUntil;
    }

    private void scheduleStartupGreeting() {
        if (closing) return;
        if (startupGreetingRunnable != null) handler.removeCallbacks(startupGreetingRunnable);
        startupGreetingRunnable = new Runnable() {
            @Override
            public void run() {
                startupGreetingRunnable = null;
                if (closing || dnd) return;
                showSpeech(startupGreetingLine(), 6.0);
            }
        };
        handler.postDelayed(startupGreetingRunnable, STARTUP_GREETING_DELAY_MS);
    }

    private int currentSpeakInterval() {
        return Math.max(0, Math.min(SPEAK_INTERVALS.length - 1, speakInterval));
    }

    private void scheduleIdleGreeting() {
        if (closing) return;
        if (idleGreetingRunnable != null) handler.removeCallbacks(idleGreetingRunnable);
        int[] range = SPEAK_INTERVALS[currentSpeakInterval()];
        double minutes = range[0] + random.nextDouble() * (range[1] - range[0]);
        long delay = Math.max(1000L, Math.round(minutes * 60000.0));
        idleGreetingRunnable = new Runnable() {
            @Override
            public void run() {
                idleGreetingRunnable = null;
                if (closing) return;
                boolean blocked = dnd || proactiveEnabled || dragging || currentSpeechActive();
                if (!blocked && random.nextDouble() < 0.55) {
                    showSpeech(randomLine(GREETINGS), 6.0);
                }
                scheduleIdleGreeting();
            }
        };
        handler.postDelayed(idleGreetingRunnable, delay);
    }

    private void showSpeech(String text, double seconds) {
        if (closing) return;
        String value = text == null ? "" : text.trim();
        if (value.isEmpty()) return;
        speechText = value;
        double duration = seconds > 0 ? seconds : bubbleSeconds;
        long now = SystemClock.uptimeMillis();
        speechUntil = now + Math.max(200L, Math.round(duration * 1000.0));
        if (speechHideRunnable != null) handler.removeCallbacks(speechHideRunnable);
        speechHideRunnable = new Runnable() {
            @Override
            public void run() {
                speechHideRunnable = null;
                clearSpeech();
            }
        };
        handler.postDelayed(speechHideRunnable, Math.max(1L, speechUntil - now));
        if (showBubbles) {
            renderSpeechBubble();
        } else {
            hideBubbleWindow();
        }
    }

    private void clearSpeech() {
        if (speechHideRunnable != null) {
            handler.removeCallbacks(speechHideRunnable);
            speechHideRunnable = null;
        }
        speechText = "";
        speechUntil = 0L;
        hideBubbleWindow();
    }

    private void extendCurrentSpeech() {
        if (!currentSpeechActive()) return;
        long now = SystemClock.uptimeMillis();
        speechUntil = now + Math.max(10000L, bubbleSeconds * 1000L);
        if (speechHideRunnable != null) handler.removeCallbacks(speechHideRunnable);
        speechHideRunnable = new Runnable() {
            @Override
            public void run() {
                speechHideRunnable = null;
                clearSpeech();
            }
        };
        handler.postDelayed(speechHideRunnable, Math.max(1L, speechUntil - now));
    }

    // ----------------------------------------------------------- bubble window
    private void ensureBubbleView() {
        if (bubbleView != null) return;
        bubbleDrawable = new SpeechBubbleDrawable(density, Color.WHITE,
                getColor(R.color.bubble_border));
        bubbleView = new TextView(this);
        bubbleView.setTextColor(Color.parseColor("#0F172A"));
        bubbleView.setGravity(Gravity.CENTER);
        bubbleView.setLineSpacing(0f, 1.5f);
        bubbleView.setBackground(bubbleDrawable);
    }

    private int bubbleMaxWidthPx(float factor) {
        int screenW = getResources().getDisplayMetrics().widthPixels;
        int base = Math.round(dp(BASE_BUBBLE_MAX_WIDTH_DP) * factor);
        return Math.max(dp(34), Math.min(base, screenW - dp(32)));
    }

    private void configureBubbleView() {
        ensureBubbleView();
        float factor = Math.max(0.1f, bubbleScalePct / 100f);
        bubbleDrawable.setScale(factor);
        bubbleView.setTextSize(TypedValue.COMPLEX_UNIT_DIP, BASE_BUBBLE_FONT_DP * factor);
        int tail = Math.round(dp(SpeechBubbleDrawable.BASE_TAIL_HEIGHT_DP) * factor);
        int px = Math.round(dp(BASE_BUBBLE_PAD_X_DP) * factor);
        int py = Math.round(dp(BASE_BUBBLE_PAD_Y_DP) * factor);
        bubbleView.setPadding(px, py, px, py + tail);
        bubbleView.setMaxWidth(bubbleMaxWidthPx(factor));
    }

    private void renderSpeechBubble() {
        if (!showBubbles || speechText.isEmpty() || closing) {
            hideBubbleWindow();
            return;
        }
        ensureBubbleView();
        configureBubbleView();
        bubbleView.setText(speechText);
        float factor = Math.max(0.1f, bubbleScalePct / 100f);
        int maxWidth = bubbleMaxWidthPx(factor);
        bubbleView.measure(
                View.MeasureSpec.makeMeasureSpec(maxWidth, View.MeasureSpec.AT_MOST),
                View.MeasureSpec.makeMeasureSpec(0, View.MeasureSpec.UNSPECIFIED));
        int width = Math.max(1, bubbleView.getMeasuredWidth());
        int height = Math.max(1, bubbleView.getMeasuredHeight());
        if (bubbleParams == null) {
            bubbleParams = new WindowManager.LayoutParams(
                    ViewGroup.LayoutParams.WRAP_CONTENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT,
                    WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                    WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                            | WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE
                            | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
                    PixelFormat.TRANSLUCENT);
            bubbleParams.gravity = Gravity.TOP | Gravity.START;
            bubbleParams.x = -10000;
            bubbleParams.y = -10000;
        }
        bubbleParams.width = width;
        bubbleParams.height = height;
        positionBubbleWindow();
        if (!bubbleAttached) {
            try {
                windowManager.addView(bubbleView, bubbleParams);
                bubbleAttached = true;
            } catch (Throwable error) {
                bubbleAttached = false;
            }
        } else {
            try {
                windowManager.updateViewLayout(bubbleView, bubbleParams);
            } catch (Throwable ignored) {
            }
        }
    }

    private void positionBubbleWindow() {
        if (bubbleParams == null || params == null || root == null) return;
        int gap = Math.max(1, Math.round(3f * (0.70f * petScalePct / 100f) * density));
        int petTop = params.y + root.getPaddingTop();
        int visibleTop = petTop + (petActions != null ? petActions.getVisibleTopInView() : 0);
        float centerX = params.x + root.getPaddingLeft() + petWidthPx / 2f;
        bubbleParams.x = Math.round(centerX - bubbleParams.width / 2f);
        bubbleParams.y = visibleTop - gap - bubbleParams.height;
    }

    private void updateBubbleWindowPosition() {
        if (!bubbleAttached || bubbleParams == null) return;
        int oldX = bubbleParams.x;
        int oldY = bubbleParams.y;
        positionBubbleWindow();
        if (oldX == bubbleParams.x && oldY == bubbleParams.y) return;
        try {
            windowManager.updateViewLayout(bubbleView, bubbleParams);
        } catch (Throwable ignored) {
        }
    }

    private void hideBubbleWindow() {
        if (!bubbleAttached) return;
        try {
            windowManager.removeView(bubbleView);
        } catch (Throwable ignored) {
        }
        bubbleAttached = false;
    }

    // -------------------------------------------------------- external commands
    private void handleExternalCommand(String command, String text, String seconds) {
        if (closing) return;
        double duration = -1.0;
        if (seconds != null && !seconds.trim().isEmpty()) {
            try {
                duration = Double.parseDouble(seconds.trim());
            } catch (Throwable ignored) {
            }
        }
        String cmd = command == null ? "" : command.trim().toLowerCase();
        if ("eat".equals(cmd) || "feed".equals(cmd)) {
            if (petActions != null) petActions.triggerState("eat");
            showSpeech(text, duration > 0 ? duration : bubbleSeconds);
        } else if ("drink".equals(cmd) || "water".equals(cmd)) {
            if (petActions != null) petActions.triggerState("drink");
            showSpeech(text, duration > 0 ? duration : bubbleSeconds);
        } else if ("pet".equals(cmd) || "pat".equals(cmd)) {
            if (petActions != null) petActions.triggerPet();
            showSpeech(text, duration > 0 ? duration : bubbleSeconds);
        } else if ("speak".equals(cmd) || "bubble".equals(cmd)) {
            showSpeech(text, duration > 0 ? duration : bubbleSeconds);
        } else if ("stop".equals(cmd) || "hush".equals(cmd)) {
            clearSpeech();
        }
        if (idleGreetingRunnable == null) scheduleIdleGreeting();
    }

    // ---------------------------------------------------------------- settings
    private void reloadOverlaySettings(boolean initial) {
        int newPetScale = 100;
        int newBubbleScale = 100;
        int newBubbleSeconds = 60;
        int newSpeakInterval = 1;
        boolean newShow = true;
        boolean newDnd = false;
        boolean newProactive = false;
        try {
            String raw = statePrefs.getString("bf_state_v1", "");
            if (raw != null && !raw.isEmpty()) {
                JSONObject root = new JSONObject(raw);
                JSONObject pet = root.optJSONObject("pet");
                if (pet != null) {
                    newPetScale = (int) Math.round(pet.optDouble("scale", 100.0));
                    newBubbleScale = (int) Math.round(pet.optDouble("bubbleScale", 100.0));
                    newBubbleSeconds = (int) Math.round(pet.optDouble("bubbleSeconds", 60.0));
                    boolean rulesV2 = pet.optBoolean("bubbleRulesV2", false);
                    if (!rulesV2 && newBubbleSeconds == 10) newBubbleSeconds = 60;
                    if (!pet.has("showBubbles")) newShow = true;
                    else newShow = pet.optBoolean("showBubbles", true);
                }
                JSONObject voice = root.optJSONObject("voice");
                if (voice != null) {
                    if (voice.has("speakInterval")) {
                        newSpeakInterval = voice.optInt("speakInterval", 1);
                    } else {
                        newSpeakInterval = speakIntervalFromLabel(voice.optString("interval", ""));
                    }
                }
                JSONObject settings = root.optJSONObject("settings");
                if (settings != null) newDnd = settings.optBoolean("dnd", false);
                JSONObject proactive = root.optJSONObject("proactive");
                if (proactive != null) newProactive = proactive.optBoolean("enabled", false);
            }
        } catch (Throwable ignored) {
        }
        newPetScale = snapPercent(newPetScale, 50, 150, 5);
        newBubbleScale = snapPercent(newBubbleScale, 30, 200, 5);
        newBubbleSeconds = snapPercent(newBubbleSeconds, 10, 120, 5);
        newSpeakInterval = Math.max(0, Math.min(SPEAK_INTERVALS.length - 1, newSpeakInterval));

        int oldPetScale = petScalePct;
        int oldBubbleScale = bubbleScalePct;
        int oldBubbleSeconds = bubbleSeconds;
        int oldSpeakInterval = speakInterval;
        boolean oldShow = showBubbles;
        boolean oldDnd = dnd;
        boolean oldProactive = proactiveEnabled;

        petScalePct = newPetScale;
        bubbleScalePct = newBubbleScale;
        bubbleSeconds = newBubbleSeconds;
        speakInterval = newSpeakInterval;
        showBubbles = newShow;
        dnd = newDnd;
        proactiveEnabled = newProactive;

        if (initial) {
            updatePetDimensionsForScale();
            return;
        }

        if (newPetScale != oldPetScale) applyPetScaleToView();
        if (newDnd && !oldDnd) clearSpeech();
        if (newShow != oldShow) {
            if (!newShow) {
                hideBubbleWindow();
            } else if (currentSpeechActive()) {
                renderSpeechBubble();
            }
        }
        if (newBubbleScale != oldBubbleScale && newShow && currentSpeechActive()) {
            renderSpeechBubble();
        }
        if (newBubbleSeconds != oldBubbleSeconds && currentSpeechActive()) {
            extendCurrentSpeech();
        }
        if (newSpeakInterval != oldSpeakInterval || newDnd != oldDnd ||
                newProactive != oldProactive) {
            scheduleIdleGreeting();
        }
    }

    private int speakIntervalFromLabel(String label) {
        String wanted = String.valueOf(label == null ? "" : label)
                .replace("说话间隔", "").replaceAll("\\s+", "");
        for (int i = 0; i < SPEAK_INTERVALS.length; i += 1) {
            int[] range = SPEAK_INTERVALS[i];
            String candidate = range[0] + "–" + range[1] + "分钟";
            String compact = candidate.replaceAll("\\s+", "");
            if (compact.equals(wanted)) return i;
        }
        return 1;
    }

    // ------------------------------------------------------------- exit/cleanup
    private void requestOverlayExit() {
        if (closing) return;
        closing = true;
        moved = false;
        dragging = false;
        clearSpeech();
        if (startupGreetingRunnable != null) {
            handler.removeCallbacks(startupGreetingRunnable);
            startupGreetingRunnable = null;
        }
        if (idleGreetingRunnable != null) {
            handler.removeCallbacks(idleGreetingRunnable);
            idleGreetingRunnable = null;
        }
        if (petActions != null && petActions.isReady()) {
            petActions.playExit(new Runnable() {
                @Override
                public void run() {
                    if (prefs != null && prefs.getBoolean("overlay_wanted", false)) {
                        closing = false;
                        if (petActions != null) petActions.startIntro();
                        scheduleStartupGreeting();
                        scheduleIdleGreeting();
                        return;
                    }
                    stopSelf();
                }
            });
            return;
        }
        stopSelf();
    }

    @Override
    public void onDestroy() {
        running = false;
        closing = false;
        if (instance == this) instance = null;
        if (statePrefs != null) {
            try {
                statePrefs.unregisterOnSharedPreferenceChangeListener(stateListener);
            } catch (Throwable ignored) {
            }
        }
        if (startupGreetingRunnable != null) {
            handler.removeCallbacks(startupGreetingRunnable);
            startupGreetingRunnable = null;
        }
        if (idleGreetingRunnable != null) {
            handler.removeCallbacks(idleGreetingRunnable);
            idleGreetingRunnable = null;
        }
        if (speechHideRunnable != null) {
            handler.removeCallbacks(speechHideRunnable);
            speechHideRunnable = null;
        }
        hideBubbleWindow();
        if (petActions != null) {
            petActions.release();
            petActions = null;
        }
        if (bob != null) {
            bob.cancel();
            bob = null;
        }
        handler.removeCallbacksAndMessages(null);
        if (root != null && windowManager != null) {
            try {
                windowManager.removeView(root);
            } catch (Throwable ignored) {
            }
        }
        root = null;
        pet = null;
        bubbleView = null;
        bubbleDrawable = null;
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {
                stopForeground(STOP_FOREGROUND_REMOVE);
            } else {
                stopForeground(true);
            }
        } catch (Throwable ignored) {
        }
        super.onDestroy();
    }
}
