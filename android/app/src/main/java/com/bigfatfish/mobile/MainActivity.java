package com.bigfatfish.mobile;

import android.Manifest;
import android.app.Activity;
import android.app.AlarmManager;
import android.app.AlertDialog;
import android.content.ClipData;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.graphics.Color;
import android.graphics.ImageFormat;
import android.graphics.Outline;
import android.graphics.RectF;
import android.graphics.SurfaceTexture;
import android.hardware.Camera;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.provider.MediaStore;
import android.provider.OpenableColumns;
import android.provider.Settings;
import android.text.InputType;
import android.util.Log;
import android.view.TextureView;
import android.view.Surface;
import android.view.View;
import android.view.ViewGroup;
import android.view.ViewOutlineProvider;
import android.view.Window;
import android.view.inputmethod.InputMethodManager;
import android.webkit.JsPromptResult;
import android.webkit.JsResult;
import android.webkit.ConsoleMessage;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.Toast;

import com.google.zxing.BinaryBitmap;
import com.google.zxing.DecodeHintType;
import com.google.zxing.PlanarYUVLuminanceSource;
import com.google.zxing.Result;
import com.google.zxing.common.HybridBinarizer;
import com.google.zxing.qrcode.QRCodeReader;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.OutputStream;
import java.lang.ref.WeakReference;
import java.nio.charset.StandardCharsets;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.EnumMap;
import java.util.Map;

/**
 * Android shell for the BigFatFish mobile WebView application.
 *
 * The UI itself comes from design/UI/m-*.html (built into assets/www).  This
 * activity owns the WebView, the JS bridge, system overlays, live QR preview and
 * the native speech manager.
 */
public class MainActivity extends Activity {
    public static final String EXTRA_OPEN_PAGE = "open_page";
    private static final String ASSET_BASE = "file:///android_asset/www/";
    private static final int REQUEST_NOTIFICATIONS = 7002;
    private static final int REQUEST_ANALYSIS_CAMERA = 7003;
    private static final int REQUEST_ANALYSIS_IMAGES = 7004;
    private static final int REQUEST_ANALYSIS_FILES = 7005;
    private static final int REQUEST_RECORD_AUDIO = 7006;
    private static final int REQUEST_CONTENT_PERMISSION = 7007;
    private static final int REQUEST_GALLERY_SAVE = 7008;
    private static final int REQUEST_QR_PREVIEW = 7009;
    // PC 2.0 document rules: one attachment per message, documents 100 MB,
    // image picker entries 300 MB, 16,000 extracted chars in total.
    private static final int MAX_ANALYSIS_IMAGES = 1;
    private static final int MAX_ANALYSIS_FILES = 1;
    private static final int MAX_TEXT_PER_FILE = 16000;
    private static final int MAX_TOTAL_TEXT = 16000;
    private static final long MAX_ANALYSIS_FILE_BYTES = 100L * 1024L * 1024L;
    private static final long MAX_ANALYSIS_IMAGE_BYTES = 300L * 1024L * 1024L;
    private static final String[] ALLOWED_PAGES = {
            "m-pet.html", "m-chat.html", "m-chat-room.html", "m-settings.html",
            "m-reminder.html", "m-reminder-add.html", "m-voice.html",
            "m-persona.html", "m-persona-add.html", "m-proactive.html",
            "m-memory.html", "m-about.html", "m-license.html",
            "m-pair-scan.html", "m-pair-result.html"
    };

    private WebView webView;
    private FrameLayout rootLayout;
    private WebBridge webBridge;
    private TtsManager ttsManager;
    private static WeakReference<MainActivity> currentActivity =
            new WeakReference<>(null);
    private final ArrayDeque<String> pendingReminderScripts = new ArrayDeque<>();
    private boolean exactAlarmSettingsRequested = false;
    private final Handler uiHandler = new Handler(Looper.getMainLooper());
    private final ExecutorService analysisExecutor = Executors.newSingleThreadExecutor();
    private String pendingQrCallback;
    private String qrPreviewRectJson;
    private TextureView qrPreviewView;
    private Camera qrCamera;
    private RectF qrPreviewRect;
    private float qrPreviewRadius;
    private int qrPreviewWidth;
    private int qrPreviewHeight;
    private byte[] qrFrameBuffer;
    private boolean qrPreviewActive;
    private boolean qrDecodeBusy;
    private long qrLastDecodeMs;
    private ExecutorService qrExecutor;
    private String pendingContentCallback;
    private String pendingContentKind;
    private final ExecutorService galleryExecutor = Executors.newSingleThreadExecutor();
    private String pendingGallerySaveData;
    private boolean gallerySaveBusy;
    private Uri analysisImageUri;
    private String pendingVoiceCallback;
    private LocalVoiceInput localVoiceInput;
    private RemoteVoiceCapture remoteVoiceInput;
    private boolean pendingVoiceRemote;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        currentActivity = new WeakReference<>(this);
        Notifications.ensureChannels(this);
        configureSystemBars();
        if ((getApplicationInfo().flags & android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE) != 0) {
            WebView.setWebContentsDebuggingEnabled(true);
        }
        rootLayout = new FrameLayout(this);
        rootLayout.setBackgroundColor(Color.rgb(245, 247, 251));
        webView = new WebView(this);
        webView.setBackgroundColor(Color.rgb(245, 247, 251));
        webView.setVerticalScrollBarEnabled(false);
        webView.setHorizontalScrollBarEnabled(false);
        configureWebView(webView);
        rootLayout.addView(webView, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        setContentView(rootLayout);
        qrExecutor = Executors.newSingleThreadExecutor();
        webBridge = new WebBridge(this);
        webView.addJavascriptInterface(webBridge, "Android");
        webView.setWebViewClient(new ShellWebViewClient());
        webView.setWebChromeClient(new ShellChromeClient());

        String page = allowedPage(getIntent() == null ? null
                : getIntent().getStringExtra(EXTRA_OPEN_PAGE));
        loadPage(page == null ? "m-pet.html" : page);
        maybeStartOverlayFromPrefs();
        cleanupAnalysisImages();
    }

    private void configureSystemBars() {
        Window window = getWindow();
        window.setStatusBarColor(Color.rgb(245, 247, 251));
        window.setNavigationBarColor(Color.rgb(255, 255, 255));
        int flags = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR
                | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
        window.getDecorView().setSystemUiVisibility(flags);
    }

    @SuppressWarnings("deprecation")
    private void configureWebView(WebView view) {
        WebSettings settings = view.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(true);
        settings.setAllowFileAccessFromFileURLs(true);
        settings.setAllowUniversalAccessFromFileURLs(false);
        settings.setAllowContentAccess(true);
        settings.setJavaScriptCanOpenWindowsAutomatically(false);
        settings.setSupportMultipleWindows(false);
        settings.setLoadWithOverviewMode(true);
        settings.setUseWideViewPort(true);
        settings.setTextZoom(100);
        settings.setSupportZoom(false);
        settings.setBuiltInZoomControls(false);
        settings.setDisplayZoomControls(false);
        settings.setMediaPlaybackRequiresUserGesture(false);
        settings.setCacheMode(WebSettings.LOAD_DEFAULT);
        try {
            settings.setForceDark(WebSettings.FORCE_DARK_OFF);
        } catch (Throwable ignored) {
        }
        try {
            settings.setAlgorithmicDarkeningAllowed(false);
        } catch (Throwable ignored) {
        }
    }

    private String allowedPage(String value) {
        if (value == null) return null;
        for (String page : ALLOWED_PAGES) {
            if (page.equals(value)) return page;
        }
        return null;
    }

    private void loadPage(String page) {
        if (webView == null) return;
        webView.loadUrl(ASSET_BASE + page);
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        if (intent == null) return;
        String page = allowedPage(intent.getStringExtra(EXTRA_OPEN_PAGE));
        if (page != null) loadPage(page);
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (exactAlarmSettingsRequested) {
            AlarmManager manager = getSystemService(AlarmManager.class);
            if (Build.VERSION.SDK_INT >= 31 && manager != null
                    && manager.canScheduleExactAlarms()) {
                ReminderScheduler.rescheduleStored(getApplicationContext());
            }
            exactAlarmSettingsRequested = false;
        }
        maybeStartOverlayFromPrefs();
        uiHandler.postDelayed(this::emitOverlayStateToWeb, 700);
    }

    @Override
    protected void onPause() {
        if (webView != null) {
            try {
                webView.evaluateJavascript(
                        "(function(){try{window.dispatchEvent(new Event('pagehide'));}catch(e){}})();",
                        null);
            } catch (Throwable ignored) {
            }
        }
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        if (currentActivity.get() == this) {
            currentActivity = new WeakReference<>(null);
        }
        if (localVoiceInput != null) {
            localVoiceInput.release();
            localVoiceInput = null;
        }
        if (remoteVoiceInput != null) {
            remoteVoiceInput.release();
            remoteVoiceInput = null;
        }
        analysisExecutor.shutdownNow();
        galleryExecutor.shutdownNow();
        stopQrPreviewInternal(false);
        if (qrExecutor != null) qrExecutor.shutdownNow();
        removePendingAnalysisImage();
        if (isFinishing()) {
            try {
                LocalModelManager.get(getApplicationContext()).unloadModel();
            } catch (Throwable ignored) {
            }
            try {
                LocalModelManager.get(getApplicationContext()).unloadVisionModel();
            } catch (Throwable ignored) {
            }
            // Pinned overlay is independent from this Activity/task. If the
            // host is finishing (back, recents swipe, task removal) while the
            // user still wants the pet, make sure the foreground service is
            // requested again. Explicit unpin sets overlay_wanted=false first.
            try {
                if (nativePrefs().getBoolean("overlay_wanted", false)) {
                    maybeStartOverlayFromPrefs();
                }
            } catch (Throwable ignored) {
            }
        }
        if (ttsManager != null) {
            try {
                ttsManager.release();
            } catch (Throwable ignored) {
            }
            ttsManager = null;
        }
        if (webView != null) {
            try {
                webView.removeJavascriptInterface("Android");
                webView.stopLoading();
                webView.destroy();
            } catch (Throwable ignored) {
            }
            webView = null;
        }
        super.onDestroy();
    }

    @Override
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) {
            webView.goBack();
            return;
        }
        super.onBackPressed();
    }

    /** Called by WebBridge for JS HTTP/JS callbacks. */
    public void runJs(String script) {
        uiHandler.post(() -> {
            if (webView != null) {
                try {
                    webView.evaluateJavascript(script, null);
                } catch (Throwable ignored) {
                }
            }
        });
    }

    /**
     * Called by ReminderReceiver when a scheduled reminder fires.  The event is
     * delivered to the page so the pet can show its bubble and speak the text;
     * the page keeps the handling logic and the receiver only owns the
     * notification/overlay side.
     */
    public static void notifyReminderFired(String id, String title, String message, String kind) {
        final MainActivity activity = currentActivity.get();
        if (activity == null) return;
        activity.runOnUiThread(() ->
                activity.deliverReminderToWeb(id, title, message, kind));
    }

    /** Called after the overlay pet changes a persisted stat (single tap). */
    public static void notifyNativeStatsChanged() {
        final MainActivity activity = currentActivity.get();
        if (activity == null) return;
        activity.runJs("window.dispatchEvent(new Event('bf-native-stats'));");
    }

    private void deliverReminderToWeb(String id, String title, String message, String kind) {
        String script = "window.__bfReminderDue && window.__bfReminderDue(" +
                JSONObject.quote(id == null ? "" : id) + "," +
                JSONObject.quote(title == null ? "" : title) + "," +
                JSONObject.quote(message == null ? "" : message) + "," +
                JSONObject.quote(kind == null ? "" : kind) + ");";
        if (webView == null) {
            pendingReminderScripts.addLast(script);
            return;
        }
        webView.evaluateJavascript("typeof window.__bfReminderDue === 'function'", value -> {
            if ("true".equals(value)) {
                runJs(script);
            } else {
                pendingReminderScripts.addLast(script);
            }
        });
    }

    private void flushPendingReminderScripts() {
        while (!pendingReminderScripts.isEmpty()) {
            runJs(pendingReminderScripts.removeFirst());
        }
    }

    public synchronized TtsManager getTtsManager() {
        if (ttsManager == null) {
            ttsManager = new TtsManager(getApplicationContext());
        }
        return ttsManager;
    }

    public void postToast(String text) {
        uiHandler.post(() -> {
            try {
                Toast.makeText(getApplicationContext(), String.valueOf(text),
                        Toast.LENGTH_SHORT).show();
            } catch (Throwable ignored) {
            }
        });
    }

    public String getAppInfoJson() {
        try {
            PackageInfo info = getPackageManager().getPackageInfo(getPackageName(), 0);
            JSONObject json = new JSONObject();
            json.put("version", info.versionName == null ? "" : info.versionName);
            json.put("versionCode", info.getLongVersionCode());
            json.put("appName", getString(R.string.app_name));
            String device = (Build.MANUFACTURER + " " + Build.MODEL).trim();
            json.put("deviceName", device);
            json.put("platform", "Android");
            json.put("platformVersion", Build.VERSION.RELEASE);
            json.put("apiLevel", Build.VERSION.SDK_INT);
            json.put("packageName", getPackageName());
            return json.toString();
        } catch (Throwable error) {
            return "{}";
        }
    }

    // --------------------------------------------------------------- overlay
    private SharedPreferences nativePrefs() {
        return getSharedPreferences("bf_native", MODE_PRIVATE);
    }

    public String getOverlayEnabledState() {
        boolean wanted = nativePrefs().getBoolean("overlay_wanted", false);
        return PetOverlayService.isRunning() && wanted ? "on" : "off";
    }

    /**
     * Called from the JS bridge thread.  The return value tells the page what
     * happened: "on" (started), "prompt" (system permission screen opened), or
     * "off" (stopped).
     */
    public String setOverlayEnabled(boolean enabled) {
        SharedPreferences prefs = nativePrefs();
        if (!enabled) {
            prefs.edit().putBoolean("overlay_wanted", false).apply();
            runOnUiThread(this::requestOverlayExit);
            uiHandler.postDelayed(this::emitOverlayStateToWeb, 300);
            return "off";
        }
        prefs.edit().putBoolean("overlay_wanted", true).apply();
        if (!Settings.canDrawOverlays(this)) {
            runOnUiThread(this::openOverlayPermissionSettings);
            return "prompt";
        }
        runOnUiThread(() -> {
            startOverlayService();
            uiHandler.postDelayed(this::emitOverlayStateToWeb, 800);
        });
        return "on";
    }

    private void openOverlayPermissionSettings() {
        try {
            Intent intent = new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                    Uri.parse("package:" + getPackageName()));
            startActivity(intent);
        } catch (Throwable error) {
            postToast("无法打开悬浮权限设置，请在系统设置中手动授权");
        }
    }

    private void maybeStartOverlayFromPrefs() {
        SharedPreferences prefs = nativePrefs();
        boolean wanted = prefs.getBoolean("overlay_wanted", false);
        boolean canDraw = Settings.canDrawOverlays(this);
        boolean running = PetOverlayService.isRunning();
        if (wanted && canDraw && !running) startOverlayService();
        if (running && (!wanted || !canDraw)) {
            if (!wanted && canDraw) requestOverlayExit();
            else stopOverlayService();
        }
    }

    private void startOverlayService() {
        if (!Settings.canDrawOverlays(this)) return;
        try {
            Intent service = new Intent(this, PetOverlayService.class);
            startForegroundService(service);
        } catch (Throwable error) {
            nativePrefs().edit().putBoolean("overlay_wanted", false).apply();
            postToast("无法启动桌面悬浮宠物");
        }
    }

    private void stopOverlayService() {
        try {
            stopService(new Intent(this, PetOverlayService.class));
        } catch (Throwable ignored) {
        }
    }

    private void requestOverlayExit() {
        if (PetOverlayService.isRunning()) {
            PetOverlayService.requestExit();
        } else {
            stopOverlayService();
        }
    }

    private void emitOverlayStateToWeb() {
        String state = getOverlayEnabledState();
        runJs("window.__bfOverlayState && window.__bfOverlayState(" +
                JSONObject.quote(state) + ");");
    }

    // ------------------------------------------------------- notification perm
    public void requestNotificationPermission() {
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS},
                    REQUEST_NOTIFICATIONS);
        }
    }

    public void requestExactAlarmPermission() {
        if (Build.VERSION.SDK_INT < 31) return;
        try {
            AlarmManager manager = getSystemService(AlarmManager.class);
            if (manager == null || manager.canScheduleExactAlarms()) return;
            exactAlarmSettingsRequested = true;
            Toast.makeText(this, "请允许「闹钟与提醒」，让提醒准时触发",
                    Toast.LENGTH_LONG).show();
            Intent intent = new Intent(Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM,
                    Uri.parse("package:" + getPackageName()));
            startActivity(intent);
        } catch (Throwable ignored) {
            exactAlarmSettingsRequested = false;
        }
    }

    // ------------------------------------------------- live QR camera preview
    public void startQrPreview(final String callbackId, final String rectJson) {
        if (pendingQrCallback != null) {
            deliverQrResult(callbackId, null, "已有扫码任务正在进行");
            return;
        }
        pendingQrCallback = callbackId;
        qrPreviewRectJson = rectJson;
        if (checkSelfPermission(Manifest.permission.CAMERA)
                != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.CAMERA}, REQUEST_QR_PREVIEW);
            return;
        }
        startQrPreviewFromRect();
    }

    private void startQrPreviewFromRect() {
        if (pendingQrCallback == null) return;
        if (rootLayout == null || webView == null) {
            failQrPreview("扫码页面还没有准备好");
            return;
        }
        try {
            JSONObject obj = new JSONObject(qrPreviewRectJson == null ? "{}" : qrPreviewRectJson);
            float dpr = (float) obj.optDouble("dpr", 1.0);
            if (dpr <= 0) dpr = getResources().getDisplayMetrics().density;
            float x = (float) obj.optDouble("x", 0) * dpr;
            float y = (float) obj.optDouble("y", 0) * dpr;
            float w = (float) obj.optDouble("width", 0) * dpr;
            float h = (float) obj.optDouble("height", 0) * dpr;
            if (w < 32 || h < 32) throw new IllegalArgumentException("bad rect");
            qrPreviewRadius = (float) obj.optDouble("radius", 22) * dpr;
            qrPreviewRect = new RectF(x, y, x + w, y + h);
        } catch (Throwable error) {
            failQrPreview("扫码区域尺寸无效");
            return;
        }
        TextureView preview = new TextureView(this);
        qrPreviewView = preview;
        preview.setOpaque(false);
        preview.setVisibility(View.INVISIBLE);
        preview.setClipToOutline(true);
        preview.setOutlineProvider(new ViewOutlineProvider() {
            @Override
            public void getOutline(View view, Outline outline) {
                float radius = Math.min(qrPreviewRadius,
                        Math.min(view.getWidth(), view.getHeight()) / 2f);
                outline.setRoundRect(0, 0, view.getWidth(), view.getHeight(), radius);
            }
        });
        preview.setSurfaceTextureListener(new TextureView.SurfaceTextureListener() {
            @Override
            public void onSurfaceTextureAvailable(SurfaceTexture surface, int width, int height) {
                if (qrPreviewActive && pendingQrCallback != null && qrCamera == null) {
                    openQrCamera(surface);
                }
            }

            @Override
            public void onSurfaceTextureSizeChanged(SurfaceTexture surface, int width, int height) {
            }

            @Override
            public boolean onSurfaceTextureDestroyed(SurfaceTexture surface) {
                return true;
            }

            @Override
            public void onSurfaceTextureUpdated(SurfaceTexture surface) {
            }
        });
        FrameLayout.LayoutParams params = new FrameLayout.LayoutParams(
                Math.round(qrPreviewRect.width()), Math.round(qrPreviewRect.height()));
        params.leftMargin = Math.round(qrPreviewRect.left);
        params.topMargin = Math.round(qrPreviewRect.top);
        rootLayout.addView(preview, 0, params);
        webView.setBackgroundColor(Color.TRANSPARENT);
        qrPreviewActive = true;
        qrDecodeBusy = false;
        qrLastDecodeMs = 0;
        preview.setVisibility(View.VISIBLE);
        if (preview.isAvailable()) openQrCamera(preview.getSurfaceTexture());
    }

    private int qrDisplayOrientation(int cameraId) {
        Camera.CameraInfo info = new Camera.CameraInfo();
        Camera.getCameraInfo(cameraId, info);
        int degrees = 0;
        try {
            switch (getWindowManager().getDefaultDisplay().getRotation()) {
                case Surface.ROTATION_90: degrees = 90; break;
                case Surface.ROTATION_180: degrees = 180; break;
                case Surface.ROTATION_270: degrees = 270; break;
                default: degrees = 0; break;
            }
        } catch (Throwable ignored) {
        }
        if (info.facing == Camera.CameraInfo.CAMERA_FACING_FRONT) {
            return (360 - ((info.orientation + degrees) % 360)) % 360;
        }
        return (info.orientation - degrees + 360) % 360;
    }

    private Camera.Size chooseQrPreviewSize(List<Camera.Size> sizes) {
        if (sizes == null || sizes.isEmpty()) return null;
        float viewRatio = qrPreviewRect == null ? 0.6f
                : qrPreviewRect.width() / Math.max(1f, qrPreviewRect.height());
        Camera.Size best = null;
        float bestScore = Float.MAX_VALUE;
        for (Camera.Size size : sizes) {
            if (size == null || size.width <= 0 || size.height <= 0) continue;
            long area = (long) size.width * size.height;
            if (area < 640L * 480L) continue;
            float longSide = Math.max(size.width, size.height);
            float shortSide = Math.min(size.width, size.height);
            float score = Math.abs(shortSide / longSide - viewRatio) * 4f
                    + Math.abs(area - 1280L * 720L) / (1280f * 720f) * 0.5f;
            if (score < bestScore) {
                bestScore = score;
                best = size;
            }
        }
        if (best == null && !sizes.isEmpty()) best = sizes.get(0);
        return best;
    }

    private void openQrCamera(SurfaceTexture surface) {
        if (!qrPreviewActive || pendingQrCallback == null || qrCamera != null) return;
        Camera camera = null;
        try {
            Camera.CameraInfo info = new Camera.CameraInfo();
            int chosen = -1;
            int count = Camera.getNumberOfCameras();
            for (int i = 0; i < count; i++) {
                Camera.getCameraInfo(i, info);
                if (info.facing == Camera.CameraInfo.CAMERA_FACING_BACK) {
                    chosen = i;
                    break;
                }
            }
            if (chosen < 0 && count > 0) chosen = 0;
            if (chosen < 0) throw new IllegalStateException("no camera");
            camera = Camera.open(chosen);
            Camera.Parameters parameters = camera.getParameters();
            parameters.setPreviewFormat(ImageFormat.NV21);
            Camera.Size best = chooseQrPreviewSize(parameters.getSupportedPreviewSizes());
            if (best != null) parameters.setPreviewSize(best.width, best.height);
            try {
                List<String> focusModes = parameters.getSupportedFocusModes();
                if (focusModes != null && focusModes.contains(
                        Camera.Parameters.FOCUS_MODE_CONTINUOUS_PICTURE)) {
                    parameters.setFocusMode(Camera.Parameters.FOCUS_MODE_CONTINUOUS_PICTURE);
                }
            } catch (Throwable ignored) {
            }
            camera.setParameters(parameters);
            camera.setDisplayOrientation(qrDisplayOrientation(chosen));
            camera.setPreviewTexture(surface);
            Camera.Size previewSize = camera.getParameters().getPreviewSize();
            qrPreviewWidth = previewSize.width;
            qrPreviewHeight = previewSize.height;
            qrFrameBuffer = new byte[qrPreviewWidth * qrPreviewHeight * 3 / 2];
            qrCamera = camera;
            qrDecodeBusy = false;
            qrLastDecodeMs = 0;
            camera.addCallbackBuffer(qrFrameBuffer);
            camera.setPreviewCallbackWithBuffer(new Camera.PreviewCallback() {
                @Override
                public void onPreviewFrame(byte[] data, Camera cam) {
                    handleQrFrame(data, cam);
                }
            });
            camera.startPreview();
        } catch (Throwable error) {
            if (camera != null) {
                try { camera.release(); } catch (Throwable ignored) {}
            }
            qrCamera = null;
            failQrPreview("无法打开相机扫码：没有可用的相机");
        }
    }

    private void handleQrFrame(final byte[] data, final Camera cam) {
        if (!qrPreviewActive || cam != qrCamera) return;
        long now = SystemClock.elapsedRealtime();
        if (qrDecodeBusy || now - qrLastDecodeMs < 120) {
            try { cam.addCallbackBuffer(data); } catch (Throwable ignored) {}
            return;
        }
        qrLastDecodeMs = now;
        qrDecodeBusy = true;
        final int width = qrPreviewWidth;
        final int height = qrPreviewHeight;
        try {
            qrExecutor.execute(new Runnable() {
                @Override
                public void run() {
                    final String decoded = decodeQrFromYuv(data, width, height);
                    runOnUiThread(new Runnable() {
                        @Override
                        public void run() {
                            qrDecodeBusy = false;
                            if (!qrPreviewActive || cam != qrCamera) return;
                            if (decoded != null && pendingQrCallback != null) {
                                String callback = pendingQrCallback;
                                pendingQrCallback = null;
                                stopQrPreviewInternal(false);
                                deliverQrResult(callback, decoded, null);
                            } else if (qrCamera != null) {
                                try { qrCamera.addCallbackBuffer(data); } catch (Throwable ignored) {}
                            }
                        }
                    });
                }
            });
        } catch (Throwable error) {
            qrDecodeBusy = false;
            try { cam.addCallbackBuffer(data); } catch (Throwable ignored) {}
        }
    }

    private String decodeQrFromYuv(byte[] data, int width, int height) {
        try {
            PlanarYUVLuminanceSource source = new PlanarYUVLuminanceSource(
                    data, width, height, 0, 0, width, height, false);
            BinaryBitmap bitmap = new BinaryBitmap(new HybridBinarizer(source));
            Map<DecodeHintType, Object> hints = new EnumMap<>(DecodeHintType.class);
            hints.put(DecodeHintType.TRY_HARDER, Boolean.TRUE);
            hints.put(DecodeHintType.CHARACTER_SET, "UTF-8");
            Result result = new QRCodeReader().decode(bitmap, hints);
            return result == null ? null : result.getText();
        } catch (Throwable error) {
            return null;
        }
    }

    private void failQrPreview(String message) {
        String callback = pendingQrCallback;
        pendingQrCallback = null;
        stopQrPreviewInternal(false);
        if (callback != null) deliverQrResult(callback, null, message);
    }

    public void stopQrPreview() {
        stopQrPreviewInternal(true);
    }

    private void stopQrPreviewInternal(boolean deliverCancel) {
        String callback = pendingQrCallback;
        pendingQrCallback = null;
        qrPreviewActive = false;
        qrDecodeBusy = false;
        qrFrameBuffer = null;
        if (qrCamera != null) {
            try { qrCamera.setPreviewCallbackWithBuffer(null); } catch (Throwable ignored) {}
            try { qrCamera.stopPreview(); } catch (Throwable ignored) {}
            try { qrCamera.release(); } catch (Throwable ignored) {}
            qrCamera = null;
        }
        if (qrPreviewView != null) {
            try { qrPreviewView.setSurfaceTextureListener(null); } catch (Throwable ignored) {}
            try {
                ViewGroup parent = (ViewGroup) qrPreviewView.getParent();
                if (parent != null) parent.removeView(qrPreviewView);
            } catch (Throwable ignored) {}
            qrPreviewView = null;
        }
        if (webView != null) {
            try { webView.setBackgroundColor(Color.rgb(245, 247, 251)); }
            catch (Throwable ignored) {}
        }
        qrPreviewWidth = 0;
        qrPreviewHeight = 0;
        if (deliverCancel && callback != null) {
            deliverQrResult(callback, null, "已取消扫码");
        }
    }

    public void hideKeyboard() {
        if (webView == null) return;
        try {
            InputMethodManager manager = (InputMethodManager) getSystemService(Context.INPUT_METHOD_SERVICE);
            if (manager != null) {
                manager.hideSoftInputFromWindow(webView.getWindowToken(), 0);
            }
        } catch (Throwable ignored) {
        }
        try { webView.clearFocus(); } catch (Throwable ignored) {}
    }

    private void deliverQrResult(String callbackId, String text, String error) {
        String js = "window.__bfQrResult && window.__bfQrResult(" +
                JSONObject.quote(callbackId == null ? "" : callbackId) + "," +
                JSONObject.quote(text == null ? "" : text) + "," +
                JSONObject.quote(error == null ? "" : error) + ");";
        runJs(js);
    }

    // ---------------------------------------------------------- chat content
    /** Opens the camera / image picker / document picker requested by the chat composer. */
    public void startContentPick(final String callbackId, final String kind) {
        if (pendingContentCallback != null) {
            deliverContentResult(callbackId, "", "上一个选择任务还没有结束");
            return;
        }
        String requestKind = kind == null ? "" : kind;
        if (!"camera".equals(requestKind) && !"images".equals(requestKind)
                && !"files".equals(requestKind)) {
            deliverContentResult(callbackId, "", "未知的附件类型");
            return;
        }
        pendingContentCallback = callbackId;
        pendingContentKind = requestKind;
        if (!hasContentPermission(requestKind)) {
            String[] permissions = contentPermissionsFor(requestKind);
            if (permissions.length > 0) {
                requestPermissions(permissions, REQUEST_CONTENT_PERMISSION);
                return;
            }
        }
        launchContentPick(requestKind);
    }

    private void launchContentPick(String requestKind) {
        String callbackId = pendingContentCallback;
        if (callbackId == null) return;
        try {
            if ("camera".equals(requestKind)) {
                removePendingAnalysisImage();
                ContentValues values = new ContentValues();
                values.put(MediaStore.Images.Media.DISPLAY_NAME,
                        "bf_analysis_" + System.currentTimeMillis() + ".jpg");
                values.put(MediaStore.Images.Media.MIME_TYPE, "image/jpeg");
                values.put(MediaStore.Images.Media.RELATIVE_PATH,
                        Environment.DIRECTORY_PICTURES + "/BigFatFish");
                analysisImageUri = getContentResolver().insert(
                        MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values);
                if (analysisImageUri == null) {
                    clearPendingContent();
                    deliverContentResult(callbackId, "", "无法创建分析照片");
                    return;
                }
                Intent capture = new Intent(MediaStore.ACTION_IMAGE_CAPTURE);
                capture.putExtra(MediaStore.EXTRA_OUTPUT, analysisImageUri);
                capture.setClipData(ClipData.newRawUri("", analysisImageUri));
                capture.addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION
                        | Intent.FLAG_GRANT_READ_URI_PERMISSION);
                startActivityForResult(capture, REQUEST_ANALYSIS_CAMERA);
                return;
            }
            Intent picker = new Intent(Intent.ACTION_OPEN_DOCUMENT);
            picker.addCategory(Intent.CATEGORY_OPENABLE);
            picker.setType("images".equals(requestKind) ? "image/*" : "*/*");
            picker.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, false);
            startActivityForResult(picker,
                    "images".equals(requestKind) ? REQUEST_ANALYSIS_IMAGES : REQUEST_ANALYSIS_FILES);
        } catch (Throwable error) {
            clearPendingContent();
            removePendingAnalysisImage();
            deliverContentResult(callbackId, "", "无法打开选择界面："
                    + shortMessage(error));
        }
    }

    private String[] contentPermissionsFor(String kind) {
        if ("camera".equals(kind)) {
            return new String[]{Manifest.permission.CAMERA};
        }
        if ("images".equals(kind)) {
            if (Build.VERSION.SDK_INT >= 34) {
                return new String[]{Manifest.permission.READ_MEDIA_IMAGES,
                        Manifest.permission.READ_MEDIA_VISUAL_USER_SELECTED};
            }
            if (Build.VERSION.SDK_INT >= 33) {
                return new String[]{Manifest.permission.READ_MEDIA_IMAGES};
            }
            return new String[]{Manifest.permission.READ_EXTERNAL_STORAGE};
        }
        if ("files".equals(kind) && Build.VERSION.SDK_INT <= 32) {
            return new String[]{Manifest.permission.READ_EXTERNAL_STORAGE};
        }
        return new String[0];
    }

    private boolean hasContentPermission(String kind) {
        if ("camera".equals(kind)) {
            return checkSelfPermission(Manifest.permission.CAMERA)
                    == PackageManager.PERMISSION_GRANTED;
        }
        if ("images".equals(kind)) {
            if (Build.VERSION.SDK_INT >= 34) {
                return checkSelfPermission(Manifest.permission.READ_MEDIA_IMAGES)
                        == PackageManager.PERMISSION_GRANTED
                        || checkSelfPermission(Manifest.permission.READ_MEDIA_VISUAL_USER_SELECTED)
                        == PackageManager.PERMISSION_GRANTED;
            }
            if (Build.VERSION.SDK_INT >= 33) {
                return checkSelfPermission(Manifest.permission.READ_MEDIA_IMAGES)
                        == PackageManager.PERMISSION_GRANTED;
            }
            return checkSelfPermission(Manifest.permission.READ_EXTERNAL_STORAGE)
                    == PackageManager.PERMISSION_GRANTED;
        }
        if ("files".equals(kind)) {
            // Android 13+ uses the system document picker's per-document grant.
            return Build.VERSION.SDK_INT >= 33
                    || checkSelfPermission(Manifest.permission.READ_EXTERNAL_STORAGE)
                    == PackageManager.PERMISSION_GRANTED;
        }
        return true;
    }

    private String contentPermissionMessage(String kind) {
        if ("camera".equals(kind)) return "需要相机权限才能拍照分析";
        if ("images".equals(kind)) return "需要相册权限才能选择图片";
        if ("files".equals(kind)) return "需要文件读取权限才能选择文件";
        return "需要权限才能继续";
    }

    /**
     * Long-press → 保存相册 for a PC-generated sticker/illustration.  Existing
     * gallery authorization saves immediately; otherwise the normal system
     * permission prompt is shown and a grant continues the same save.
     */
    public void saveGeneratedImageToGallery(final String dataUrl) {
        runOnUiThread(() -> {
            if (gallerySaveBusy || pendingGallerySaveData != null) {
                postToast("正在保存图片，请稍候");
                return;
            }
            if (dataUrl == null || !dataUrl.trim().startsWith("data:image/")) {
                postToast("图片数据不可用，无法保存到相册");
                return;
            }
            if (!hasContentPermission("images")) {
                pendingGallerySaveData = dataUrl;
                gallerySaveBusy = true;
                try {
                    requestPermissions(contentPermissionsFor("images"), REQUEST_GALLERY_SAVE);
                } catch (Throwable error) {
                    pendingGallerySaveData = null;
                    gallerySaveBusy = false;
                    postToast("无法打开相册授权");
                }
                return;
            }
            startGallerySave(dataUrl);
        });
    }

    private void startGallerySave(final String dataUrl) {
        gallerySaveBusy = true;
        try {
            galleryExecutor.execute(() -> {
                try {
                    GallerySaver.SavedImage image = GallerySaver.decodeDataUrl(dataUrl);
                    String name = GallerySaver.save(getApplicationContext(), image);
                    Log.d("BigFatFishGallery", "saved " + name + " bytes=" + image.bytes.length);
                    postToast("已保存到相册");
                } catch (Throwable error) {
                    postToast("保存到相册失败：" + shortMessage(error));
                } finally {
                    uiHandler.post(() -> { gallerySaveBusy = false; });
                }
            });
        } catch (Throwable error) {
            gallerySaveBusy = false;
            postToast("保存到相册失败：" + shortMessage(error));
        }
    }

    private void clearPendingContent() {
        pendingContentCallback = null;
        pendingContentKind = null;
    }

    private void removePendingAnalysisImage() {
        if (analysisImageUri != null) {
            try {
                getContentResolver().delete(analysisImageUri, null, null);
            } catch (Throwable ignored) {
            }
            analysisImageUri = null;
        }
    }

    private List<Uri> collectSelectedUris(Intent data) {
        List<Uri> uris = new ArrayList<>();
        if (data == null) return uris;
        ClipData clip = data.getClipData();
        if (clip != null) {
            for (int i = 0; i < clip.getItemCount(); i += 1) {
                Uri uri = clip.getItemAt(i).getUri();
                if (uri != null) uris.add(uri);
            }
        }
        Uri single = data.getData();
        if (single != null && !uris.contains(single)) uris.add(single);
        return uris;
    }

    private void handleAnalysisActivityResult(int requestCode, int resultCode, Intent data) {
        String callback = pendingContentCallback;
        String kind = pendingContentKind;
        clearPendingContent();
        if (callback == null) {
            if (requestCode == REQUEST_ANALYSIS_CAMERA) removePendingAnalysisImage();
            return;
        }
        List<Uri> uris = new ArrayList<>();
        Uri cleanupUri = null;
        if (requestCode == REQUEST_ANALYSIS_CAMERA) {
            cleanupUri = analysisImageUri;
            analysisImageUri = null;
            if (resultCode == RESULT_OK && cleanupUri != null) uris.add(cleanupUri);
        } else if (resultCode == RESULT_OK) {
            uris.addAll(collectSelectedUris(data));
        }
        if (uris.size() > 1) {
            uris = new ArrayList<>(uris.subList(0, 1));
        }
        if (uris.isEmpty()) {
            if (cleanupUri != null) deleteUriQuietly(cleanupUri);
            deliverContentResult(callback, "", requestCode == REQUEST_ANALYSIS_CAMERA
                    ? "已取消拍照" : "已取消选择");
            return;
        }
        final String requestKind = kind == null ? "" : kind;
        final List<Uri> selected = uris;
        final Uri captured = cleanupUri;
        analysisExecutor.execute(new Runnable() {
            @Override
            public void run() {
                processSelectedContent(callback, requestKind, selected, captured);
            }
        });
    }

    private void processSelectedContent(String callback, String kind,
                                        List<Uri> uris, Uri cleanupUri) {
        JSONArray images = new JSONArray();
        JSONArray files = new JSONArray();
        StringBuilder notice = new StringBuilder();
        boolean imageLimitHit = false;
        boolean fileLimitHit = false;
        int totalChars = 0;
        File imageDir = new File(getCacheDir(), "analysis_images");
        String stamp = String.valueOf(System.currentTimeMillis());
        int tokenIndex = 0;
        boolean cameraShot = "camera".equals(kind);
        try {
            for (int i = 0; i < uris.size(); i += 1) {
                Uri uri = uris.get(i);
                String name = queryDisplayName(uri, "附件" + (i + 1));
                String mime = resolveMime(uri, name);
                long size = querySize(uri);
                if (isImageType(mime, name)) {
                    if (images.length() >= MAX_ANALYSIS_IMAGES) {
                        imageLimitHit = true;
                        continue;
                    }
                    if (size > MAX_ANALYSIS_IMAGE_BYTES) {
                        appendNotice(notice, "图片「" + name + "」超过 300 MB，无法分析");
                        continue;
                    }
                    try {
                        String token = stamp + "_" + tokenIndex;
                        tokenIndex += 1;
                        AnalysisImageReader.Prepared prepared =
                                AnalysisImageReader.prepare(getApplicationContext(), uri, name, imageDir,
                                        token, cameraShot);
                        JSONObject item = new JSONObject();
                        item.put("name", prepared.name);
                        item.put("mime", prepared.mime);
                        item.put("ref", prepared.ref);
                        item.put("thumb", prepared.thumbDataUri);
                        if (cameraShot && !prepared.previewDataUri.isEmpty()) {
                            item.put("preview", prepared.previewDataUri);
                        }
                        item.put("width", prepared.width);
                        item.put("height", prepared.height);
                        item.put("bytes", prepared.bytes);
                        images.put(item);
                    } catch (Throwable error) {
                        appendNotice(notice, "图片「" + name + "」读取失败：" + shortMessage(error));
                    }
                    continue;
                }
                if (files.length() >= MAX_ANALYSIS_FILES) {
                    fileLimitHit = true;
                    continue;
                }
                JSONObject item = new JSONObject();
                item.put("name", name);
                item.put("mime", mime);
                item.put("bytes", size);
                if (size > MAX_ANALYSIS_FILE_BYTES) {
                    item.put("error", "文件太大（最多 100 MB）");
                    item.put("text", "");
                    item.put("truncated", false);
                    item.put("kind", "oversize");
                } else {
                    int remaining = MAX_TOTAL_TEXT - totalChars;
                    if (remaining <= 0) {
                        item.put("error", "本次附件可读取的文字已达上限");
                        item.put("text", "");
                        item.put("truncated", true);
                        item.put("kind", "limit");
                    } else {
                        int limit = Math.min(MAX_TEXT_PER_FILE, remaining);
                        DocumentTextExtractor.Result result = DocumentTextExtractor.extract(
                                getApplicationContext(), uri, name, mime, limit);
                        totalChars += result.text.length();
                        item.put("kind", result.kind);
                        item.put("text", result.text);
                        item.put("truncated", result.truncated);
                        item.put("error", result.error);
                    }
                }
                files.put(item);
            }
            if (imageLimitHit) appendNotice(notice, "每次最多分析 " + MAX_ANALYSIS_IMAGES + " 张图片");
            if (fileLimitHit) appendNotice(notice, "每次最多分析 " + MAX_ANALYSIS_FILES + " 个文件");
            JSONObject payload = new JSONObject();
            payload.put("kind", kind);
            payload.put("images", images);
            payload.put("files", files);
            payload.put("notice", notice.toString());
            if (images.length() == 0 && files.length() == 0) {
                deliverContentResult(callback, "", notice.length() > 0
                        ? notice.toString() : "没有选择可分析的内容");
            } else {
                deliverContentResult(callback, payload.toString(), "");
            }
        } catch (Throwable error) {
            deliverContentResult(callback, "", "读取附件失败：" + shortMessage(error));
        } finally {
            if (cleanupUri != null) deleteUriQuietly(cleanupUri);
        }
    }

    private void deliverContentResult(String callbackId, String payload, String error) {
        String js = "window.__bfContentResult && window.__bfContentResult(" +
                JSONObject.quote(callbackId == null ? "" : callbackId) + "," +
                JSONObject.quote(payload == null ? "" : payload) + "," +
                JSONObject.quote(error == null ? "" : error) + ");";
        runJs(js);
    }

    private void deliverVoiceResult(String callbackId, String text, String error) {
        String js = "window.__bfVoiceResult && window.__bfVoiceResult(" +
                JSONObject.quote(callbackId == null ? "" : callbackId) + "," +
                JSONObject.quote(text == null ? "" : text) + "," +
                JSONObject.quote(error == null ? "" : error) + ");";
        runJs(js);
    }

    private void deliverVoicePartial(String callbackId, String text) {
        String js = "window.__bfVoicePartial && window.__bfVoicePartial(" +
                JSONObject.quote(callbackId == null ? "" : callbackId) + "," +
                JSONObject.quote(text == null ? "" : text) + ");";
        runJs(js);
    }

    private void deliverVisionResult(String callbackId, String text, String error) {
        String js = "window.__bfVisionResult && window.__bfVisionResult(" +
                JSONObject.quote(callbackId == null ? "" : callbackId) + "," +
                JSONObject.quote(text == null ? "" : text) + "," +
                JSONObject.quote(error == null ? "" : error) + ");";
        runJs(js);
    }

    public void startVisionAnalysis(final String callbackId, final String payloadJson) {
        analysisExecutor.execute(new Runnable() {
            @Override
            public void run() {
                try {
                    String reply = VisionAnalysisClient.analyze(
                            getApplicationContext(), payloadJson);
                    deliverVisionResult(callbackId, reply, "");
                } catch (Throwable error) {
                    deliverVisionResult(callbackId, "", shortMessage(error));
                } finally {
                    cleanupAnalysisImages();
                }
            }
        });
    }

    private void cleanupAnalysisImages() {
        File[] files = new File(getCacheDir(), "analysis_images").listFiles();
        if (files == null) return;
        for (File file : files) {
            try {
                file.delete();
            } catch (Throwable ignored) {
            }
        }
    }

    private String queryDisplayName(Uri uri, String fallback) {
        try (Cursor cursor = getContentResolver().query(uri,
                new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (cursor != null && cursor.moveToFirst()) {
                int index = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                if (index >= 0) {
                    String name = cursor.getString(index);
                    if (name != null && !name.trim().isEmpty()) return name.trim();
                }
            }
        } catch (Throwable ignored) {
        }
        String segment = uri == null ? null : uri.getLastPathSegment();
        return segment == null || segment.trim().isEmpty() ? fallback : segment;
    }

    private long querySize(Uri uri) {
        try (Cursor cursor = getContentResolver().query(uri,
                new String[]{OpenableColumns.SIZE}, null, null, null)) {
            if (cursor != null && cursor.moveToFirst()) {
                int index = cursor.getColumnIndex(OpenableColumns.SIZE);
                if (index >= 0 && !cursor.isNull(index)) return cursor.getLong(index);
            }
        } catch (Throwable ignored) {
        }
        return -1L;
    }

    private String resolveMime(Uri uri, String name) {
        String mime = null;
        try {
            mime = getContentResolver().getType(uri);
        } catch (Throwable ignored) {
        }
        if (mime != null && !mime.trim().isEmpty()) return mime;
        String extension = extensionOf(name);
        switch (extension) {
            case "pdf": return "application/pdf";
            case "doc": return "application/msword";
            case "docx": return "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
            case "xls": return "application/vnd.ms-excel";
            case "xlsx": return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
            case "ppt": return "application/vnd.ms-powerpoint";
            case "pptx": return "application/vnd.openxmlformats-officedocument.presentationml.presentation";
            case "txt": case "md": case "log": case "csv": return "text/plain";
            case "json": return "application/json";
            case "xml": return "application/xml";
            case "png": return "image/png";
            case "jpg": case "jpeg": return "image/jpeg";
            case "webp": return "image/webp";
            case "gif": return "image/gif";
            case "heic": case "heif": return "image/heic";
            default: return "application/octet-stream";
        }
    }

    private static boolean isImageType(String mime, String name) {
        if (mime != null && mime.toLowerCase().startsWith("image/")) return true;
        String extension = extensionOf(name);
        return "png".equals(extension) || "jpg".equals(extension) || "jpeg".equals(extension)
                || "webp".equals(extension) || "gif".equals(extension) || "bmp".equals(extension)
                || "heic".equals(extension) || "heif".equals(extension);
    }

    private static String extensionOf(String name) {
        String value = String.valueOf(name == null ? "" : name);
        int dot = value.lastIndexOf('.');
        return dot >= 0 ? value.substring(dot + 1).toLowerCase() : "";
    }

    private static void appendNotice(StringBuilder notice, String text) {
        if (notice.length() > 0) notice.append("；");
        notice.append(text);
    }

    private void deleteUriQuietly(Uri uri) {
        if (uri == null) return;
        try {
            getContentResolver().delete(uri, null, null);
        } catch (Throwable ignored) {
        }
    }

    // ---------------------------------------------------------- voice input
    public void startVoiceInput(final String callbackId) {
        pendingVoiceRemote = false;
        if (pendingVoiceCallback != null) {
            deliverVoiceResult(callbackId, "", "已有语音输入正在进行");
            return;
        }
        pendingVoiceCallback = callbackId;
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO)
                != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, REQUEST_RECORD_AUDIO);
            return;
        }
        beginVoiceRecognition();
    }

    /** Record raw PCM16 for the paired PC FunASR service (no local model). */
    public void startLinkVoiceInput(final String callbackId) {
        if (pendingVoiceCallback != null) {
            deliverVoiceResult(callbackId, "", "已有语音输入正在进行");
            return;
        }
        pendingVoiceRemote = true;
        pendingVoiceCallback = callbackId;
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO)
                != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, REQUEST_RECORD_AUDIO);
            return;
        }
        beginVoiceRecognition();
    }

    /** Load the local streaming recognizer before the first microphone tap. */
    public void prepareVoiceInput() {
        if (localVoiceInput == null) {
            localVoiceInput = new LocalVoiceInput(getApplicationContext());
        }
        localVoiceInput.prepare();
    }

    /** Stop the current one-shot recognition and settle the pending JS request. */
    public void stopVoiceInput() {
        if (localVoiceInput != null) localVoiceInput.stop();
        if (remoteVoiceInput != null) remoteVoiceInput.stop();
        String callback = pendingVoiceCallback;
        pendingVoiceCallback = null;
        if (callback != null) {
            deliverVoiceResult(callback, "", "已关闭语音输入");
        }
    }

    private void beginVoiceRecognition() {
        if (pendingVoiceCallback == null) return;
        if (pendingVoiceRemote) {
            beginRemoteVoiceRecognition();
            return;
        }
        if (localVoiceInput == null) {
            localVoiceInput = new LocalVoiceInput(getApplicationContext());
        }
        final String callback = pendingVoiceCallback;
        boolean started = localVoiceInput.start(new LocalVoiceInput.Listener() {
            @Override
            public void onPartial(String text) {
                runOnUiThread(() -> {
                    if (callback == null || !callback.equals(pendingVoiceCallback)) return;
                    deliverVoicePartial(callback, text);
                });
            }

            @Override
            public void onResult(String text, String error) {
                runOnUiThread(() -> {
                    if (callback == null || !callback.equals(pendingVoiceCallback)) return;
                    if (error != null && !error.isEmpty()) {
                        finishVoiceResult("", error);
                    } else {
                        finishVoiceResult(text, "");
                    }
                });
            }
        });
        if (!started) {
            finishVoiceResult("", "语音输入正忙，请稍后再试");
        }
    }

    private void beginRemoteVoiceRecognition() {
        if (pendingVoiceCallback == null) return;
        if (remoteVoiceInput == null) {
            remoteVoiceInput = new RemoteVoiceCapture(getApplicationContext());
        }
        final String callback = pendingVoiceCallback;
        boolean started = remoteVoiceInput.start(new RemoteVoiceCapture.Listener() {
            @Override
            public void onResult(String pcmBase64, String error) {
                runOnUiThread(() -> {
                    if (callback == null || !callback.equals(pendingVoiceCallback)) return;
                    if (error != null && !error.isEmpty()) finishVoiceResult("", error);
                    else finishVoiceResult(pcmBase64, "");
                });
            }
        });
        if (!started) finishVoiceResult("", "语音输入正忙，请稍后再试");
    }

    private void finishVoiceResult(String text, String error) {
        String callback = pendingVoiceCallback;
        pendingVoiceCallback = null;
        pendingVoiceRemote = false;
        if (callback != null) deliverVoiceResult(callback, text, error);
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions,
                                           int[] grantResults) {
        if (requestCode == REQUEST_QR_PREVIEW) {
            if (grantResults.length > 0
                    && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
                startQrPreviewFromRect();
            } else {
                failQrPreview("需要相机权限才能扫码");
            }
            return;
        }
        if (requestCode == REQUEST_CONTENT_PERMISSION) {
            String callback = pendingContentCallback;
            String kind = pendingContentKind;
            if (callback == null || kind == null) return;
            if (hasContentPermission(kind)) {
                launchContentPick(kind);
            } else {
                clearPendingContent();
                removePendingAnalysisImage();
                deliverContentResult(callback, "", contentPermissionMessage(kind));
            }
            return;
        }
        if (requestCode == REQUEST_GALLERY_SAVE) {
            String data = pendingGallerySaveData;
            pendingGallerySaveData = null;
            if (data != null && hasContentPermission("images")) {
                startGallerySave(data);
            } else {
                gallerySaveBusy = false;
                postToast("未授予相册权限，无法保存到相册");
            }
            return;
        }
        if (requestCode == REQUEST_RECORD_AUDIO) {
            if (grantResults.length > 0
                    && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
                beginVoiceRecognition();
            } else {
                finishVoiceResult("", "需要麦克风权限才能语音输入");
            }
            return;
        }
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
    }

    private static String shortMessage(Throwable error) {
        String message = error == null ? null : error.getMessage();
        if (message == null || message.trim().isEmpty()) {
            return error == null ? "未知错误" : error.getClass().getSimpleName();
        }
        String value = message.replaceAll("\\s+", " ").trim();
        return value.length() > 180 ? value.substring(0, 180) + "…" : value;
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        if (requestCode == REQUEST_ANALYSIS_CAMERA
                || requestCode == REQUEST_ANALYSIS_IMAGES
                || requestCode == REQUEST_ANALYSIS_FILES) {
            handleAnalysisActivityResult(requestCode, resultCode, data);
            return;
        }
        super.onActivityResult(requestCode, resultCode, data);
    }

    // ------------------------------------------------------- export / files
    public boolean saveTextToDownloads(String requestedName, String content) {
        try {
            String name = requestedName == null ? "" : requestedName.trim();
            if (name.isEmpty()) name = "bigfatfish.txt";
            name = name.replaceAll("[\\\\/:*?\"<>|\\x00-\\x1f]", "_");
            if (name.length() > 120) name = name.substring(0, 120);
            if (!name.contains(".")) name = name + ".txt";
            String lower = name.toLowerCase(java.util.Locale.ROOT);
            String mime = lower.endsWith(".json") ? "application/json" : "text/plain";
            ContentValues values = new ContentValues();
            values.put(MediaStore.Downloads.DISPLAY_NAME, name);
            values.put(MediaStore.Downloads.MIME_TYPE, mime);
            values.put(MediaStore.Downloads.RELATIVE_PATH,
                    Environment.DIRECTORY_DOWNLOADS + "/BigFatFish");
            values.put(MediaStore.Downloads.IS_PENDING, 1);
            Uri uri = getContentResolver().insert(
                    MediaStore.Downloads.EXTERNAL_CONTENT_URI, values);
            if (uri == null) return false;
            try (OutputStream out = getContentResolver().openOutputStream(uri)) {
                if (out == null) throw new IllegalStateException("无法写入下载目录");
                out.write(String.valueOf(content == null ? "" : content)
                        .getBytes(StandardCharsets.UTF_8));
            }
            ContentValues done = new ContentValues();
            done.put(MediaStore.Downloads.IS_PENDING, 0);
            getContentResolver().update(uri, done, null, null);
            return true;
        } catch (Throwable error) {
            return false;
        }
    }

    // ----------------------------------------------------------- web clients
    private final class ShellWebViewClient extends WebViewClient {
        @Override
        public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
            try {
                Uri uri = request.getUrl();
                String scheme = uri.getScheme();
                String path = uri.getPath();
                if ("file".equalsIgnoreCase(scheme)) {
                    return path == null || !path.startsWith("/android_asset/www/");
                }
                if ("about".equalsIgnoreCase(scheme)) return false;
                if ("http".equalsIgnoreCase(scheme) || "https".equalsIgnoreCase(scheme)) {
                    Intent intent = new Intent(Intent.ACTION_VIEW, uri);
                    intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                    startActivity(intent);
                    return true;
                }
                Intent intent = new Intent(Intent.ACTION_VIEW, uri);
                intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                startActivity(intent);
            } catch (Throwable ignored) {
            }
            return true;
        }

        @Override
        public void onPageFinished(WebView view, String url) {
        super.onPageFinished(view, url);
        uiHandler.postDelayed(MainActivity.this::emitOverlayStateToWeb, 500);
        uiHandler.postDelayed(MainActivity.this::flushPendingReminderScripts, 350);
    }

        @Override
        public void onReceivedError(WebView view, WebResourceRequest request,
                                    WebResourceError error) {
            super.onReceivedError(view, request, error);
            if (request != null && request.isForMainFrame()) {
                postToast("页面加载失败");
            }
        }
    }

    private final class ShellChromeClient extends WebChromeClient {
        @Override
        public boolean onConsoleMessage(ConsoleMessage message) {
            try {
                Log.d("BigFatFishJS", message.message() + " @"
                        + message.sourceId() + ":" + message.lineNumber());
            } catch (Throwable ignored) {
            }
            return true;
        }

        @Override
        public boolean onJsAlert(WebView view, String url, String message,
                                 final JsResult result) {
            if (isFinishing()) { result.cancel(); return true; }
            new AlertDialog.Builder(MainActivity.this)
                    .setTitle(R.string.app_name)
                    .setMessage(message)
                    .setPositiveButton(android.R.string.ok,
                            (dialog, which) -> result.confirm())
                    .setOnCancelListener(dialog -> result.cancel())
                    .show();
            return true;
        }

        @Override
        public boolean onJsConfirm(WebView view, String url, String message,
                                   final JsResult result) {
            if (isFinishing()) { result.cancel(); return true; }
            new AlertDialog.Builder(MainActivity.this)
                    .setTitle(R.string.app_name)
                    .setMessage(message)
                    .setPositiveButton(android.R.string.ok,
                            (dialog, which) -> result.confirm())
                    .setNegativeButton(android.R.string.cancel,
                            (dialog, which) -> result.cancel())
                    .setOnCancelListener(dialog -> result.cancel())
                    .show();
            return true;
        }

        @Override
        public boolean onJsPrompt(WebView view, String url, String message,
                                  String defaultValue, final JsPromptResult result) {
            if (isFinishing()) { result.cancel(); return true; }
            final EditText input = new EditText(MainActivity.this);
            input.setSingleLine(true);
            input.setInputType(InputType.TYPE_CLASS_TEXT
                    | InputType.TYPE_TEXT_VARIATION_URI);
            if (defaultValue != null) input.setText(defaultValue);
            input.setSelection(input.getText().length());
            int pad = Math.round(20 * getResources().getDisplayMetrics().density);
            FrameLayout wrapper = new FrameLayout(MainActivity.this);
            wrapper.setPadding(pad, pad / 2, pad, 0);
            wrapper.addView(input, new FrameLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT));
            new AlertDialog.Builder(MainActivity.this)
                    .setTitle(R.string.app_name)
                    .setMessage(message)
                    .setView(wrapper)
                    .setPositiveButton(android.R.string.ok,
                            (dialog, which) -> result.confirm(input.getText().toString()))
                    .setNegativeButton(android.R.string.cancel,
                            (dialog, which) -> result.cancel())
                    .setOnCancelListener(dialog -> result.cancel())
                    .show();
            return true;
        }
    }
}
