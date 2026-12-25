package com.bigfatfish.mobile;

import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Handler;
import android.os.Looper;
import android.util.Base64;
import android.webkit.JavascriptInterface;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.BufferedReader;
import java.io.File;
import java.io.FileInputStream;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.Iterator;
import java.util.Collections;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** The JavaScript interface exposed as window.Android. */
public final class WebBridge {
    private final MainActivity activity;
    private final SharedPreferences statePrefs;
    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final ExecutorService io = Executors.newCachedThreadPool();
    private final ConcurrentHashMap<String, HttpURLConnection> activeHttpStreams =
            new ConcurrentHashMap<>();
    private final Set<String> cancelledHttpStreams =
            Collections.newSetFromMap(new ConcurrentHashMap<String, Boolean>());

    WebBridge(MainActivity activity) {
        this.activity = activity;
        this.statePrefs = activity.getSharedPreferences("bf_state", Context.MODE_PRIVATE);
    }

    @JavascriptInterface
    public String getAppInfo() {
        return activity.getAppInfoJson();
    }

    @JavascriptInterface
    public String storeGet(String key) {
        try {
            return statePrefs.getString(key, null);
        } catch (Throwable ignored) {
            return null;
        }
    }

    @JavascriptInterface
    public void storeSet(String key, String value) {
        try {
            statePrefs.edit().putString(key, value).apply();
        } catch (Throwable ignored) {
        }
    }

    @JavascriptInterface
    public void toast(String text) {
        activity.postToast(text);
    }

    @JavascriptInterface
    public void httpRequest(final String id, final String method, final String url,
                            final String headersJson, final String body,
                            final String timeoutMillis) {
        io.execute(() -> {
            int status = 0;
            String responseBody = "";
            String error = "";
            HttpURLConnection connection = null;
            try {
                timeoutMillisSafe(timeoutMillis);
                int timeout = timeoutMillisSafe(timeoutMillis);
                URL target = new URL(String.valueOf(url));
                connection = (HttpURLConnection) target.openConnection();
                connection.setRequestMethod(method == null || method.isEmpty() ? "GET" : method);
                connection.setConnectTimeout(Math.min(timeout, 20000));
                connection.setReadTimeout(timeout);
                connection.setUseCaches(false);
                connection.setInstanceFollowRedirects(true);
                JSONObject headers = headersJson == null || headersJson.isEmpty()
                        ? new JSONObject() : new JSONObject(headersJson);
                Iterator<String> keys = headers.keys();
                while (keys.hasNext()) {
                    String key = keys.next();
                    String value = headers.optString(key, "");
                    if (!key.isEmpty()) connection.setRequestProperty(key, value);
                }
                if (body != null && !body.isEmpty()
                        && !"GET".equalsIgnoreCase(connection.getRequestMethod())
                        && !"HEAD".equalsIgnoreCase(connection.getRequestMethod())) {
                    connection.setDoOutput(true);
                    if (connection.getRequestProperty("Content-Type") == null) {
                        connection.setRequestProperty("Content-Type", "application/json");
                    }
                    try (OutputStream out = connection.getOutputStream()) {
                        out.write(body.getBytes(StandardCharsets.UTF_8));
                    }
                }
                status = connection.getResponseCode();
                InputStream stream = status >= 400
                        ? connection.getErrorStream() : connection.getInputStream();
                if (stream != null) {
                    try (InputStream in = stream;
                         ByteArrayOutputStream out = new ByteArrayOutputStream()) {
                        byte[] buffer = new byte[32 * 1024];
                        int total = 0;
                        int read;
                        while ((read = in.read(buffer)) > 0) {
                            total += read;
                            if (total > 12 * 1024 * 1024) {
                                throw new IllegalStateException("响应内容过大");
                            }
                            out.write(buffer, 0, read);
                        }
                        responseBody = out.toString("UTF-8");
                    }
                }
            } catch (Throwable failure) {
                error = failure.getClass().getSimpleName()
                        + (failure.getMessage() == null ? "" : ": " + failure.getMessage());
            } finally {
                if (connection != null) connection.disconnect();
            }
            final int finalStatus = status;
            final String finalBody = responseBody;
            final String finalError = error;
            String js = "window.__bfHttpResult(" + JSONObject.quote(id) + ","
                    + finalStatus + ","
                    + JSONObject.quote(finalBody) + ","
                    + JSONObject.quote(finalError) + ");";
            activity.runJs(js);
        });
    }

    private int timeoutMillisSafe(String value) {
        try {
            int ms = Integer.parseInt(String.valueOf(value));
            if (ms < 1000) ms = 1000;
            if (ms > 180000) ms = 180000;
            return ms;
        } catch (Throwable ignored) {
            return 30000;
        }
    }

    /**
     * Incremental HTTP response for SSE chat. Each line is posted back to the
     * page as a JS event; the page's SSE parser owns content extraction. Plain
     * JSON bodies also arrive as normal chunk/end events, so providers that
     * ignore stream=true keep working through the same bridge.
     */
    @JavascriptInterface
    public void httpStream(final String id, final String method, final String url,
                           final String headersJson, final String body,
                           final String timeoutMillis) {
        io.execute(() -> {
            int status = 0;
            HttpURLConnection connection = null;
            try {
                cancelledHttpStreams.remove(id);
                int timeout = timeoutMillisSafe(timeoutMillis);
                connection = (HttpURLConnection) new URL(String.valueOf(url)).openConnection();
                activeHttpStreams.put(id, connection);
                if (cancelledHttpStreams.remove(id)) {
                    throw new IllegalStateException("流式请求已取消");
                }
                connection.setRequestMethod(method == null || method.isEmpty() ? "GET" : method);
                connection.setConnectTimeout(Math.min(timeout, 20000));
                connection.setReadTimeout(timeout);
                connection.setUseCaches(false);
                connection.setInstanceFollowRedirects(true);
                JSONObject headers = headersJson == null || headersJson.isEmpty()
                        ? new JSONObject() : new JSONObject(headersJson);
                Iterator<String> keys = headers.keys();
                while (keys.hasNext()) {
                    String key = keys.next();
                    String value = headers.optString(key, "");
                    if (!key.isEmpty()) connection.setRequestProperty(key, value);
                }
                if (body != null && !body.isEmpty()
                        && !"GET".equalsIgnoreCase(connection.getRequestMethod())
                        && !"HEAD".equalsIgnoreCase(connection.getRequestMethod())) {
                    connection.setDoOutput(true);
                    if (connection.getRequestProperty("Content-Type") == null) {
                        connection.setRequestProperty("Content-Type", "application/json");
                    }
                    try (OutputStream out = connection.getOutputStream()) {
                        out.write(body.getBytes(StandardCharsets.UTF_8));
                    }
                }
                status = connection.getResponseCode();
                emitHttpStream(id, "open", "", status);
                InputStream stream = status >= 400
                        ? connection.getErrorStream() : connection.getInputStream();
                if (stream != null) {
                    try (BufferedReader reader = new BufferedReader(
                            new InputStreamReader(stream, StandardCharsets.UTF_8));
                         ByteArrayOutputStream collected = new ByteArrayOutputStream()) {
                        String line;
                        while ((line = reader.readLine()) != null) {
                            byte[] encoded = (line + "\n").getBytes(StandardCharsets.UTF_8);
                            // NDJSON TTS may carry up to 180 seconds of PCM16
                            // as base64 (~23 MB for 24 kHz mono); keep enough
                            // room for the whole bounded audio session.
                            if (collected.size() + encoded.length > 36 * 1024 * 1024) {
                                throw new IllegalStateException("响应内容过大");
                            }
                            collected.write(encoded);
                            emitHttpStream(id, "chunk", line + "\n", status);
                        }
                    }
                }
                emitHttpStream(id, "end", "", status);
            } catch (Throwable failure) {
                emitHttpStream(id, "error", failure.getClass().getSimpleName()
                        + (failure.getMessage() == null ? "" : ": " + failure.getMessage()), status);
            } finally {
                if (connection != null) connection.disconnect();
                if (connection != null) activeHttpStreams.remove(id, connection);
                cancelledHttpStreams.remove(id);
            }
        });
    }

    /** Abort a streaming HTTP read (used when the user stops PC read-aloud). */
    @JavascriptInterface
    public void httpStreamCancel(String id) {
        if (id == null) return;
        cancelledHttpStreams.add(id);
        HttpURLConnection connection = activeHttpStreams.remove(id);
        if (connection != null) {
            try { connection.disconnect(); } catch (Throwable ignored) { }
        }
    }

    private void emitHttpStream(String id, String event, String data, int status) {
        String js = "window.__bfHttpStreamEvent && window.__bfHttpStreamEvent("
                + JSONObject.quote(id) + ","
                + JSONObject.quote(event == null ? "" : event) + ","
                + JSONObject.quote(data == null ? "" : data) + ","
                + status + ");";
        activity.runJs(js);
    }

    @JavascriptInterface
    public void ttsSpeak(final String id, String text, String engine, String voice,
                         String rate, String volume) {
        float rateValue = 0f;
        float volumeValue = 55f;
        try { rateValue = Float.parseFloat(String.valueOf(rate)); } catch (Throwable ignored) {
        }
        try { volumeValue = Float.parseFloat(String.valueOf(volume)); } catch (Throwable ignored) {
        }
        final String callbackId = id;
        TtsManager manager = activity.getTtsManager();
        manager.speak(callbackId, text, engine, voice, rateValue, volumeValue,
                (event, detail) -> {
                    String js = "window.__bfTtsEvent(" + JSONObject.quote(callbackId) + ","
                            + JSONObject.quote(event == null ? "" : event) + ","
                            + JSONObject.quote(detail == null ? "" : detail) + ");";
                    activity.runJs(js);
                });
    }

    /**
     * Open one shared-AudioTrack read-aloud session for streamed local text or
     * raw PCM slices arriving from the paired PC's TTS stream.  Events reuse
     * __bfTtsEvent (loading → playing → done/error, plus paused/resumed).
     */
    @JavascriptInterface
    public void ttsQueueBegin(final String id, String engine, String voice,
                              String rate, String volume, String sampleRate) {
        float rateValue = 0f;
        float volumeValue = 55f;
        int rateHz = 0;
        try { rateValue = Float.parseFloat(String.valueOf(rate)); } catch (Throwable ignored) { }
        try { volumeValue = Float.parseFloat(String.valueOf(volume)); } catch (Throwable ignored) { }
        try { rateHz = Integer.parseInt(String.valueOf(sampleRate)); } catch (Throwable ignored) { }
        final String callbackId = id;
        try {
            activity.getTtsManager().beginSpeechQueue(callbackId, engine, voice,
                    rateValue, volumeValue, rateHz, (event, detail) -> {
                        String js = "window.__bfTtsEvent(" + JSONObject.quote(callbackId) + ","
                                + JSONObject.quote(event == null ? "" : event) + ","
                                + JSONObject.quote(detail == null ? "" : detail) + ");";
                        activity.runJs(js);
                    });
        } catch (Throwable error) {
            String message = error.getMessage() == null ? "" : error.getMessage();
            String js = "window.__bfTtsEvent(" + JSONObject.quote(callbackId)
                    + ",\"error\"," + JSONObject.quote(message) + ");";
            activity.runJs(js);
        }
    }

    @JavascriptInterface
    public void ttsQueueText(final String id, String text) {
        try { activity.getTtsManager().appendSpeechQueueText(id, text); }
        catch (Throwable ignored) { }
    }

    @JavascriptInterface
    public void ttsQueuePcm(final String id, String pcmBase64) {
        try { activity.getTtsManager().appendSpeechQueuePcm(id, pcmBase64); }
        catch (Throwable ignored) { }
    }

    @JavascriptInterface
    public void ttsQueueFinish(final String id) {
        try { activity.getTtsManager().finishSpeechQueue(id); }
        catch (Throwable ignored) { }
    }

    /** Play PCM16 speech synthesized by the paired PC's selected TTS service. */
    @JavascriptInterface
    public void ttsPlayPcm(final String id, String pcmBase64, String sampleRate,
                           String volume) {
        int rate = 24000;
        float volumeValue = 55f;
        try { rate = Integer.parseInt(String.valueOf(sampleRate)); } catch (Throwable ignored) { }
        try { volumeValue = Float.parseFloat(String.valueOf(volume)); } catch (Throwable ignored) { }
        final String callbackId = id;
        try {
            activity.getTtsManager().speakPcmBase64(callbackId, pcmBase64, rate, volumeValue,
                    (event, detail) -> {
                        String js = "window.__bfTtsEvent(" + JSONObject.quote(callbackId) + ","
                                + JSONObject.quote(event == null ? "" : event) + ","
                                + JSONObject.quote(detail == null ? "" : detail) + ");";
                        activity.runJs(js);
                    });
        } catch (Throwable error) {
            String message = error.getMessage() == null ? "" : error.getMessage();
            String js = "window.__bfTtsEvent(" + JSONObject.quote(callbackId)
                    + ",\"error\"," + JSONObject.quote(message) + ");";
            activity.runJs(js);
        }
    }

    @JavascriptInterface
    public void ttsPrepare(final String id, String engine, String voice) {
        final String callbackId = id;
        try {
            activity.getTtsManager().prepare(engine, voice, (event, detail) -> {
                String js = "window.__bfTtsPrepareEvent(" + JSONObject.quote(callbackId) + ","
                        + JSONObject.quote(event == null ? "" : event) + ","
                        + JSONObject.quote(detail == null ? "" : detail) + ");";
                activity.runJs(js);
            });
        } catch (Throwable error) {
            String message = error.getMessage() == null ? "" : error.getMessage();
            String js = "window.__bfTtsPrepareEvent(" + JSONObject.quote(callbackId)
                    + ",\"error\"," + JSONObject.quote(message) + ");";
            activity.runJs(js);
        }
    }

    @JavascriptInterface
    public void ttsStop() {
        try {
            activity.getTtsManager().stop();
        } catch (Throwable ignored) {
        }
    }

    @JavascriptInterface
    public void ttsPause() {
        try {
            activity.getTtsManager().pause();
        } catch (Throwable ignored) {
        }
    }

    @JavascriptInterface
    public void ttsResume() {
        try {
            activity.getTtsManager().resume();
        } catch (Throwable ignored) {
        }
    }

    @JavascriptInterface
    public void startQrPreview(final String callbackId, final String rectJson) {
        activity.runOnUiThread(() -> activity.startQrPreview(callbackId, rectJson));
    }

    @JavascriptInterface
    public void stopQrPreview() {
        activity.runOnUiThread(activity::stopQrPreview);
    }

    @JavascriptInterface
    public void hideKeyboard() {
        activity.runOnUiThread(activity::hideKeyboard);
    }

    @JavascriptInterface
    public void pickContent(final String callbackId, final String kind) {
        activity.runOnUiThread(() -> activity.startContentPick(callbackId, kind));
    }

    /**
     * Read the prepared analysis image (already resized/rotated by the native
     * picker) as a data URL. Only files inside the app's private analysis
     * cache are readable, so link mode can send the real pixels to a paired PC.
     */
    @JavascriptInterface
    public String readAnalysisImage(String ref) {
        try {
            File root = new File(activity.getCacheDir(), "analysis_images").getCanonicalFile();
            File file = new File(String.valueOf(ref)).getCanonicalFile();
            if (!file.getPath().startsWith(root.getPath() + File.separator) || !file.isFile()) {
                return "{\"ok\":false,\"error\":\"图片缓存已失效，请重新选择\"}";
            }
            if (file.length() <= 0 || file.length() > 10L * 1024 * 1024) {
                return "{\"ok\":false,\"error\":\"图片过大，无法通过关联模式发送\"}";
            }
            byte[] bytes;
            try (FileInputStream in = new FileInputStream(file)) {
                ByteArrayOutputStream out = new ByteArrayOutputStream();
                byte[] buffer = new byte[32 * 1024];
                int read;
                while ((read = in.read(buffer)) > 0) out.write(buffer, 0, read);
                bytes = out.toByteArray();
            }
            String lower = file.getName().toLowerCase(java.util.Locale.ROOT);
            String mime = lower.endsWith(".png") ? "image/png"
                    : (lower.endsWith(".webp") ? "image/webp" : "image/jpeg");
            JSONObject result = new JSONObject();
            result.put("ok", true);
            result.put("mime", mime);
            result.put("data", Base64.encodeToString(bytes, Base64.NO_WRAP));
            return result.toString();
        } catch (Throwable error) {
            try {
                return new JSONObject().put("ok", false)
                        .put("error", String.valueOf(error.getMessage())).toString();
            } catch (Throwable ignored) {
                return "{\"ok\":false,\"error\":\"读取图片失败\"}";
            }
        }
    }

    @JavascriptInterface
    public void startVoiceInput(final String callbackId) {
        activity.runOnUiThread(() -> activity.startVoiceInput(callbackId));
    }

    /** Capture one utterance as base64 PCM16 for the paired PC's FunASR. */
    @JavascriptInterface
    public void startLinkVoiceInput(final String callbackId) {
        activity.runOnUiThread(() -> activity.startLinkVoiceInput(callbackId));
    }

    @JavascriptInterface
    public void prepareVoiceInput() {
        activity.runOnUiThread(activity::prepareVoiceInput);
    }

    @JavascriptInterface
    public void stopVoiceInput() {
        activity.runOnUiThread(activity::stopVoiceInput);
    }

    @JavascriptInterface
    public void visionAnalysis(final String callbackId, final String payloadJson) {
        activity.runOnUiThread(() -> activity.startVisionAnalysis(callbackId, payloadJson));
    }

    @JavascriptInterface
    public String getOverlayState() {
        return activity.getOverlayEnabledState();
    }

    @JavascriptInterface
    public String setOverlay(boolean enabled) {
        return activity.setOverlayEnabled(enabled);
    }

    @JavascriptInterface
    public void overlayPetCommand(String command, String text, String seconds) {
        PetOverlayService.dispatchExternalCommand(command, text, seconds);
    }

    @JavascriptInterface
    public void syncReminders(String json) {
        io.execute(() -> ReminderScheduler.sync(activity.getApplicationContext(), json));
    }

    @JavascriptInterface
    public void requestNotificationPermission() {
        activity.runOnUiThread(activity::requestNotificationPermission);
    }

    @JavascriptInterface
    public void requestExactAlarmPermission() {
        activity.runOnUiThread(activity::requestExactAlarmPermission);
    }

    @JavascriptInterface
    public String localState() {
        try {
            return LocalModelManager.get(activity).stateJson();
        } catch (Throwable failure) {
            return "{\"supported\":false,\"engineError\":"
                    + JSONObject.quote(String.valueOf(failure.getMessage())) + "}";
        }
    }

    @JavascriptInterface
    public void localDownload(final String modelId) {
        // The completion notice is now app-owned (and safely dismissible), so
        // make sure Android 13+ has the normal notification permission flow.
        mainHandler.post(activity::requestNotificationPermission);
        io.execute(() -> {
            try {
                LocalModelManager.get(activity).startDownload(String.valueOf(modelId));
            } catch (Throwable ignored) {
            }
        });
    }

    @JavascriptInterface
    public void localCancel(final String modelId) {
        io.execute(() -> {
            try {
                LocalModelManager.get(activity).cancelDownload(String.valueOf(modelId));
            } catch (Throwable ignored) {
            }
        });
    }

    @JavascriptInterface
    public void localDelete(final String modelId) {
        io.execute(() -> {
            try {
                LocalModelManager.get(activity).deleteModel(String.valueOf(modelId));
            } catch (Throwable ignored) {
            }
        });
    }

    @JavascriptInterface
    public void localLoad(final String modelId) {
        io.execute(() -> {
            try {
                LocalModelManager.get(activity).loadModel(String.valueOf(modelId));
            } catch (Throwable ignored) {
            }
        });
    }

    @JavascriptInterface
    public void localUnload() {
        io.execute(() -> {
            try {
                LocalModelManager.get(activity).unloadModel();
            } catch (Throwable ignored) {
            }
        });
    }

    @JavascriptInterface
    public void localLoadVision(final String modelId) {
        io.execute(() -> {
            try {
                LocalModelManager.get(activity).loadVisionModel(String.valueOf(modelId));
            } catch (Throwable ignored) {
            }
        });
    }

    @JavascriptInterface
    public void localUnloadVision() {
        io.execute(() -> {
            try {
                LocalModelManager.get(activity).unloadVisionModel();
            } catch (Throwable ignored) {
            }
        });
    }

    @JavascriptInterface
    public void localChat(final String callbackId, final String messagesJson) {
        LocalModelManager.get(activity).chat(messagesJson, new LocalModelManager.ChatCallback() {
            @Override
            public void onToken(String token) {
                String js = "window.__bfLocalToken && window.__bfLocalToken("
                        + JSONObject.quote(callbackId) + ","
                        + JSONObject.quote(token == null ? "" : token) + ");";
                activity.runJs(js);
            }

            @Override
            public void onResult(boolean ok, String text, String error) {
                String js = "window.__bfLocalResult("
                        + JSONObject.quote(callbackId) + ","
                        + (ok ? "true" : "false") + ","
                        + JSONObject.quote(text == null ? "" : text) + ","
                        + JSONObject.quote(error == null ? "" : error) + ");";
                activity.runJs(js);
            }
        });
    }

    @JavascriptInterface
    public boolean saveText(String name, String content) {
        return activity.saveTextToDownloads(name, content);
    }

    @JavascriptInterface
    public void shareText(String title, String text) {
        mainHandler.post(() -> {
            try {
                Intent send = new Intent(Intent.ACTION_SEND);
                send.setType("text/plain");
                send.putExtra(Intent.EXTRA_SUBJECT, title);
                send.putExtra(Intent.EXTRA_TEXT, text);
                activity.startActivity(Intent.createChooser(send, "分享大肥鱼内容"));
            } catch (Throwable ignored) {
            }
        });
    }

    @JavascriptInterface
    public void copyText(final String text) {
        mainHandler.post(() -> {
            try {
                ClipboardManager clipboard = (ClipboardManager)
                        activity.getSystemService(Context.CLIPBOARD_SERVICE);
                if (clipboard != null) {
                    clipboard.setPrimaryClip(ClipData.newPlainText("大肥鱼", text));
                }
            } catch (Throwable ignored) {
            }
        });
    }

    @JavascriptInterface
    public void saveImageToGallery(final String dataUrl) {
        activity.runOnUiThread(() -> activity.saveGeneratedImageToGallery(dataUrl));
    }

}
