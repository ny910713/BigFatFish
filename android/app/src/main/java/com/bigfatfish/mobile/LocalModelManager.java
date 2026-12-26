package com.bigfatfish.mobile;

import android.app.DownloadManager;
import android.app.ActivityManager;
import android.content.Context;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.os.StatFs;
import android.util.Log;

import org.codeshipping.llamakotlin.LlamaNative;
import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.BufferedReader;
import java.io.File;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.IOException;
import java.net.HttpURLConnection;
import java.net.ServerSocket;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.TimeUnit;

/**
 * Owns the phone-side GGUF models: catalog, downloads, loading and
 * conversation generation.  Inference is provided by the llama.cpp JNI
 * library packaged in llama-kotlin-android (llama-android.so).
 *
 * All native operations run on one background executor so a model is never
 * loaded twice or generated while it is being unloaded.  JavaScript polls
 * {@link #stateJson()} for progress; the only asynchronous callback is chat.
 */
public final class LocalModelManager {
    private static final String TAG = "BigFatFishLocal";
    private static final String PREFS = "bf_local_models";
    private static final String CATALOG_ASSET = "local_models.json";
    // Written synchronously immediately before entering nativeLoadModel and
    // removed after it returns.  If the renderer/native library ever takes
    // the process down during a load, the next launch can recover and tell
    // the user the truth instead of looking like a random silent flash-exit.
    private static final String LOAD_MARKER = "native_text_load_inflight_v1";
    private static final long HEADROOM_BYTES = 64L * 1024L * 1024L;
    private static final int MAX_TOKENS = 512;
    private static final int CHAT_TIMEOUT_SECONDS = 300;
    private static final String VISION_LAUNCHER = "libllama_server.so";
    private static final int VISION_CONTEXT_SIZE = 4096;
    private static final int VISION_MAX_TOKENS_PER_IMAGE = 1024;
    private static final long VISION_LOAD_TIMEOUT_MS = 240000L;

    public interface ChatCallback {
        void onResult(boolean ok, String text, String error);
        /** Raw streamed model token; optional for callers that only need the final reply. */
        default void onToken(String token) {
        }
    }

    private static volatile LocalModelManager instance;

    public static LocalModelManager get(Context context) {
        LocalModelManager current = instance;
        if (current == null) {
            synchronized (LocalModelManager.class) {
                current = instance;
                if (current == null) {
                    current = new LocalModelManager(context.getApplicationContext());
                    instance = current;
                }
            }
        }
        return current;
    }

    private static final class FileDef {
        final String name;
        final String url;
        final long bytes;

        FileDef(String name, String url, long bytes) {
            this.name = name;
            this.url = url;
            this.bytes = bytes;
        }
    }

    private static final class ModelDef {
        final String id;
        final String name;
        final String desc;
        final String group;
        final int contextSize;
        final List<FileDef> files = new ArrayList<>();
        long sizeBytes;

        ModelDef(String id, String name, String desc, String group, int contextSize) {
            this.id = id;
            this.name = name;
            this.desc = desc;
            this.group = group;
            this.contextSize = contextSize;
        }

        boolean isText() {
            return "text".equals(group);
        }
    }

    private static final class GroupDef {
        final String key;
        final String title;
        final String subtitle;
        final List<ModelDef> models = new ArrayList<>();

        GroupDef(String key, String title, String subtitle) {
            this.key = key;
            this.title = title;
            this.subtitle = subtitle;
        }
    }

    private static final class DownloadInfo {
        int status;
        long bytes;
        long total;
        int reason;
    }

    private final Context context;
    private final SharedPreferences prefs;
    private final DownloadManager downloadManager;
    private final Object lock = new Object();
    private final Object libraryLock = new Object();

    private final List<GroupDef> groups = new ArrayList<>();
    private final List<ModelDef> models = new ArrayList<>();
    private final Map<String, ModelDef> modelById = new LinkedHashMap<>();
    private final Map<String, String> modelErrors = new HashMap<>();

    private final File modelDir;
    private final boolean externalDirOk;
    private final boolean abiSupported;
    private final boolean visionSupported;
    private final int threads;

    private final ExecutorService engine = Executors.newSingleThreadExecutor();
    private final ExecutorService visionEngine = Executors.newSingleThreadExecutor();
    private final ScheduledExecutorService scheduler =
            Executors.newSingleThreadScheduledExecutor();

    private volatile long nativeHandle = 0L;
    private volatile ModelDef loadedModel;
    private volatile String loadedId = "";
    private volatile String loadingId = "";
    private volatile String engineError = "";
    private volatile String chatError = "";
    private volatile String engineVersion = "";
    private volatile String libraryError = "";
    private volatile boolean libraryReady = false;
    private volatile boolean chatBusy = false;
    private boolean unloadRequestedWhileLoading = false;
    private volatile int loadedContextSize = 2048;

    private final Object visionLock = new Object();
    private volatile Process visionProcess;
    private volatile long visionGeneration = 0L;
    private volatile String visionLoadedId = "";
    private volatile String visionName = "";
    private volatile String visionLoadingId = "";
    private volatile String visionError = "";
    private volatile int visionPort = 0;
    private volatile String visionLogTail = "";

    private String catalogError = "";

    private LocalModelManager(Context context) {
        this.context = context;
        this.prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        try {
            String interrupted = prefs.getString(LOAD_MARKER, "");
            if (interrupted != null && !interrupted.isEmpty()) {
                engineError = "上次加载本地模型时应用意外中断，残留加载状态已清理；请确认可用内存后重试";
                prefs.edit().remove(LOAD_MARKER).apply();
                Log.w(TAG, "recovered interrupted native model load marker=" + interrupted);
            }
        } catch (Throwable ignored) {
        }
        this.downloadManager = (DownloadManager) context.getSystemService(Context.DOWNLOAD_SERVICE);
        File base = context.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS);
        this.externalDirOk = base != null;
        this.modelDir = new File(base != null ? base : context.getFilesDir(), "models");
        try {
            if (!modelDir.isDirectory() && !modelDir.mkdirs()) {
                Log.w(TAG, "cannot create model directory " + modelDir);
            }
        } catch (Throwable ignored) {
        }
        this.threads = Math.max(2, Math.min(6,
                Runtime.getRuntime().availableProcessors() - 2));
        this.abiSupported = detectSupportedAbi();
        this.visionSupported = detectVisionSupport();
        cleanupLegacyDownloadNotifications(context);
        loadCatalog();
    }

    private boolean detectSupportedAbi() {
        try {
            String[] abis = Build.SUPPORTED_ABIS;
            if (abis == null) return false;
            for (String abi : abis) {
                if ("arm64-v8a".equals(abi) || "x86_64".equals(abi)) return true;
            }
        } catch (Throwable ignored) {
        }
        return false;
    }

    private boolean detectVisionSupport() {
        try {
            boolean arm64 = false;
            String[] abis = Build.SUPPORTED_ABIS;
            if (abis != null) {
                for (String abi : abis) {
                    if ("arm64-v8a".equals(abi)) {
                        arm64 = true;
                        break;
                    }
                }
            }
            if (!arm64) return false;
            File nativeDir = new File(context.getApplicationInfo().nativeLibraryDir);
            return new File(nativeDir, VISION_LAUNCHER).isFile();
        } catch (Throwable ignored) {
            return false;
        }
    }

    private void loadCatalog() {
        try (InputStream in = context.getAssets().open(CATALOG_ASSET)) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buffer = new byte[8192];
            int read;
            while ((read = in.read(buffer)) > 0) out.write(buffer, 0, read);
            JSONObject root = new JSONObject(out.toString("UTF-8"));
            JSONArray groupArray = root.optJSONArray("groups");
            if (groupArray == null) throw new IllegalStateException("模型目录缺少 groups");
            for (int gi = 0; gi < groupArray.length(); gi++) {
                JSONObject g = groupArray.optJSONObject(gi);
                if (g == null) continue;
                GroupDef group = new GroupDef(
                        g.optString("key", ""),
                        g.optString("title", ""),
                        g.optString("subtitle", ""));
                JSONArray modelArray = g.optJSONArray("models");
                if (modelArray != null) {
                    for (int mi = 0; mi < modelArray.length(); mi++) {
                        JSONObject mo = modelArray.optJSONObject(mi);
                        if (mo == null) continue;
                        ModelDef model = new ModelDef(
                                mo.optString("id", ""),
                                mo.optString("name", ""),
                                mo.optString("desc", ""),
                                group.key,
                                Math.max(512, mo.optInt("contextSize", 2048)));
                        JSONArray fileArray = mo.optJSONArray("files");
                        if (fileArray != null) {
                            for (int fi = 0; fi < fileArray.length(); fi++) {
                                JSONObject fo = fileArray.optJSONObject(fi);
                                if (fo == null) continue;
                                String name = fo.optString("name", "");
                                String url = fo.optString("url", "");
                                long bytes = fo.optLong("bytes", 0L);
                                if (name.isEmpty() || url.isEmpty()) continue;
                                model.files.add(new FileDef(name, url, bytes));
                                model.sizeBytes += Math.max(0L, bytes);
                            }
                        }
                        if (model.id.isEmpty() || model.files.isEmpty()) continue;
                        group.models.add(model);
                        models.add(model);
                        modelById.put(model.id, model);
                    }
                }
                groups.add(group);
            }
        } catch (Throwable failure) {
            catalogError = "本地模型目录读取失败：" + describe(failure);
            Log.e(TAG, "catalog load failed", failure);
        }
    }

    // ------------------------------------------------------------------ JSON state

    public String stateJson() {
        JSONObject root = new JSONObject();
        try {
            root.put("supported", abiSupported);
            root.put("engineReady", libraryReady);
            root.put("engineVersion", engineVersion);
            root.put("engineError", engineError.isEmpty() ? libraryError : engineError);
            root.put("loadedId", loadedId);
            root.put("loadedName", loadedModel == null ? "" : loadedModel.name);
            root.put("loadingId", loadingId);
            root.put("visionSupported", visionSupported);
            root.put("visionLoadedId", visionLoadedId);
            root.put("visionLoadedName", visionName);
            root.put("visionLoadingId", visionLoadingId);
            root.put("visionError", visionError);
            root.put("visionPort", visionPort);
            root.put("busy", chatBusy);
            root.put("catalogError", catalogError);
            root.put("externalDirOk", externalDirOk);
            root.put("modelDir", modelDir.getAbsolutePath());
            root.put("groups", groupsJson());
            JSONArray modelArray = new JSONArray();
            synchronized (lock) {
                for (ModelDef model : models) {
                    modelArray.put(modelJson(model));
                }
            }
            root.put("models", modelArray);
        } catch (Throwable failure) {
            try {
                root.put("error", describe(failure));
            } catch (Throwable ignored) {
            }
        }
        return root.toString();
    }

    private JSONArray groupsJson() throws Exception {
        JSONArray array = new JSONArray();
        for (GroupDef group : groups) {
            JSONObject item = new JSONObject();
            item.put("key", group.key);
            item.put("title", group.title);
            item.put("subtitle", group.subtitle);
            JSONArray items = new JSONArray();
            for (ModelDef model : group.models) {
                JSONObject mo = new JSONObject();
                mo.put("id", model.id);
                mo.put("name", model.name);
                mo.put("sizeBytes", model.sizeBytes);
                items.put(mo);
            }
            item.put("models", items);
            array.put(item);
        }
        return array;
    }

    private JSONObject modelJson(ModelDef model) throws Exception {
        boolean allComplete = !model.files.isEmpty();
        boolean anyActive = false;
        boolean anyFailed = false;
        long downloadedBytes = 0L;
        String failure = "";
        SharedPreferences.Editor editor = prefs.edit();
        boolean editorDirty = false;

        for (FileDef file : model.files) {
            File onDisk = fileFor(file);
            String key = downloadKey(model.id, file.name);
            long downloadId = prefs.getLong(key, -1L);
            if (downloadId > 0) {
                DownloadInfo info = queryDownload(downloadId);
                if (info == null) {
                    editor.remove(key);
                    editorDirty = true;
                    allComplete = false;
                    anyFailed = true;
                    failure = "下载记录已失效，请重新下载";
                    deleteQuietly(onDisk);
                } else if (info.status == DownloadManager.STATUS_SUCCESSFUL) {
                    editor.remove(key);
                    editorDirty = true;
                    if (onDisk.isFile() && onDisk.length() == file.bytes) {
                        downloadedBytes += file.bytes;
                    } else {
                        allComplete = false;
                        anyFailed = true;
                        failure = "下载完成但文件大小不一致";
                        deleteQuietly(onDisk);
                        removeDownloadQuietly(downloadId);
                    }
                } else if (info.status == DownloadManager.STATUS_FAILED) {
                    editor.remove(key);
                    editorDirty = true;
                    allComplete = false;
                    anyFailed = true;
                    failure = downloadFailureMessage(info.reason);
                    deleteQuietly(onDisk);
                    removeDownloadQuietly(downloadId);
                } else if (info.status == DownloadManager.STATUS_PAUSED
                        || info.status == DownloadManager.STATUS_PENDING
                        || info.status == DownloadManager.STATUS_RUNNING) {
                    allComplete = false;
                    anyActive = true;
                    downloadedBytes += Math.min(Math.max(0L, info.bytes), file.bytes);
                } else {
                    allComplete = false;
                    anyActive = true;
                }
                continue;
            }
            if (onDisk.isFile() && onDisk.length() == file.bytes) {
                downloadedBytes += file.bytes;
                continue;
            }
            allComplete = false;
            if (onDisk.isFile()) {
                downloadedBytes += Math.min(onDisk.length(), file.bytes);
            }
        }
        if (editorDirty) editor.apply();

        if (allComplete) {
            for (FileDef file : model.files) {
                String key = downloadKey(model.id, file.name);
                if (prefs.contains(key)) {
                    prefs.edit().remove(key).apply();
                }
            }
            downloadedBytes = model.sizeBytes;
            modelErrors.remove(model.id);
        } else if (anyFailed) {
            modelErrors.put(model.id, failure);
        } else if (anyActive) {
            modelErrors.remove(model.id);
        }

        if (downloadedBytes > model.sizeBytes) downloadedBytes = model.sizeBytes;
        String status;
        if (allComplete) status = "downloaded";
        else if (anyFailed) status = "error";
        else if (anyActive) status = "downloading";
        else if (modelErrors.containsKey(model.id)) status = "error";
        else status = "missing";

        JSONObject item = new JSONObject();
        item.put("id", model.id);
        item.put("name", model.name);
        item.put("desc", model.desc);
        item.put("group", model.group);
        item.put("contextSize", model.contextSize);
        item.put("sizeBytes", model.sizeBytes);
        item.put("downloadedBytes", downloadedBytes);
        item.put("progress", model.sizeBytes > 0
                ? Math.min(1.0, (double) downloadedBytes / (double) model.sizeBytes) : 0.0);
        item.put("status", status);
        item.put("error", modelErrors.containsKey(model.id) ? modelErrors.get(model.id) : "");
        item.put("downloaded", allComplete);
        item.put("loaded", model.id.equals(loadedId));
        item.put("loading", model.id.equals(loadingId));
        return item;
    }

    private String downloadKey(String modelId, String fileName) {
        return "dl:" + modelId + ":" + fileName;
    }

    private static String downloadFailureMessage(int reason) {
        if (reason == 429) return "下载失败：下载源繁忙，请稍后重试（HTTP 429）";
        if (reason == 403) return "下载失败：下载源拒绝访问（HTTP 403）";
        if (reason == 404) return "下载失败：模型地址已失效（HTTP 404）";
        return "下载失败" + (reason > 0 ? "（错误码 " + reason + "）" : "");
    }

    private File fileFor(FileDef file) {
        return new File(modelDir, file.name);
    }

    private boolean isComplete(ModelDef model) {
        if (model == null || model.files.isEmpty()) return false;
        for (FileDef file : model.files) {
            long downloadId = prefs.getLong(
                    downloadKey(model.id, file.name), -1L);
            if (downloadId > 0) {
                DownloadInfo info = queryDownload(downloadId);
                if (info == null
                        || info.status != DownloadManager.STATUS_SUCCESSFUL) {
                    return false;
                }
            }
            File onDisk = fileFor(file);
            if (!onDisk.isFile() || onDisk.length() != file.bytes) return false;
        }
        return true;
    }

    private void deleteQuietly(File file) {
        if (file == null) return;
        try {
            if (file.exists()) file.delete();
        } catch (Throwable ignored) {
        }
    }

    private void removeDownloadQuietly(long downloadId) {
        if (downloadId <= 0 || downloadManager == null) return;
        try {
            downloadManager.remove(downloadId);
        } catch (Throwable ignored) {
        }
    }

    /**
     * Old releases asked DownloadManager itself to show a persistent completed
     * notification.  Some Android providers replay those rows after reboot,
     * so dismissed notices came back (and could multiply).  New downloads are
     * silent in DownloadManager and post our own one-shot, dismissible notice.
     * Here we retire only already-finished rows created by this app.  A model
     * may have DownloadManager ownership semantics on remove(), so the file is
     * briefly renamed out of the row's destination and restored immediately;
     * a crash is repaired by recovering the same backup suffix next startup.
     */
    public static void cleanupLegacyDownloadNotifications(Context context) {
        if (context == null) return;
        final String suffix = ".bf-dmclean";
        try {
            DownloadManager manager = (DownloadManager) context.getSystemService(Context.DOWNLOAD_SERVICE);
            File base = context.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS);
            if (manager == null || base == null) return;
            File dir = new File(base, "models").getCanonicalFile();
            recoverLegacyDownloadBackups(dir, suffix);
            int removed = 0;
            try (Cursor cursor = manager.query(new DownloadManager.Query())) {
                if (cursor == null) return;
                int idCol = cursor.getColumnIndex(DownloadManager.COLUMN_ID);
                int statusCol = cursor.getColumnIndex(DownloadManager.COLUMN_STATUS);
                int titleCol = cursor.getColumnIndex(DownloadManager.COLUMN_TITLE);
                int uriCol = cursor.getColumnIndex(DownloadManager.COLUMN_LOCAL_URI);
                if (idCol < 0 || statusCol < 0 || titleCol < 0) return;
                while (cursor.moveToNext()) {
                    long id = cursor.getLong(idCol);
                    if (id <= 0L || cursor.getInt(statusCol) != DownloadManager.STATUS_SUCCESSFUL) continue;
                    String title = cursor.getString(titleCol);
                    if (title == null || !title.trim().startsWith("大肥鱼 · ")) continue;
                    String uri = uriCol >= 0 ? cursor.getString(uriCol) : "";
                    File original = null;
                    try {
                        if (uri != null && !uri.isEmpty()) original = new File(Uri.parse(uri).getPath());
                    } catch (Throwable ignored) {
                    }
                    if (original == null || !original.isFile() || original.getParentFile() == null
                            || !original.getParentFile().getCanonicalFile().equals(dir)) {
                        // No app model file belongs to this finished row: removing
                        // its stale record cannot touch the downloaded weights.
                        manager.remove(id);
                        removed++;
                        continue;
                    }
                    File backup = new File(original.getParentFile(), "." + original.getName() + suffix);
                    if (backup.exists()) recoverLegacyDownloadBackups(dir, suffix);
                    if (!original.renameTo(backup)) continue;
                    try {
                        manager.remove(id);
                        removed++;
                    } finally {
                        if (backup.exists()) backup.renameTo(original);
                    }
                }
            }
            if (removed > 0) Log.d(TAG, "retired legacy completed download notices=" + removed);
        } catch (Throwable error) {
            Log.w(TAG, "legacy completed download cleanup failed", error);
        }
    }

    private static void recoverLegacyDownloadBackups(File dir, String suffix) {
        try {
            File[] files = dir.listFiles();
            if (files == null) return;
            for (File file : files) {
                String name = file.getName();
                if (!name.startsWith(".") || !name.endsWith(suffix)) continue;
                String originalName = name.substring(1, name.length() - suffix.length());
                File original = new File(dir, originalName);
                if (!original.exists()) file.renameTo(original);
            }
        } catch (Throwable ignored) {
        }
    }

    private DownloadInfo queryDownload(long id) {
        if (downloadManager == null) return null;
        try (Cursor cursor = downloadManager.query(
                new DownloadManager.Query().setFilterById(id))) {
            if (cursor == null || !cursor.moveToFirst()) return null;
            DownloadInfo info = new DownloadInfo();
            int statusCol = cursor.getColumnIndex(DownloadManager.COLUMN_STATUS);
            int bytesCol = cursor.getColumnIndex(DownloadManager.COLUMN_BYTES_DOWNLOADED_SO_FAR);
            int totalCol = cursor.getColumnIndex(DownloadManager.COLUMN_TOTAL_SIZE_BYTES);
            int reasonCol = cursor.getColumnIndex(DownloadManager.COLUMN_REASON);
            info.status = statusCol >= 0 ? cursor.getInt(statusCol) : DownloadManager.STATUS_FAILED;
            info.bytes = bytesCol >= 0 ? cursor.getLong(bytesCol) : 0L;
            info.total = totalCol >= 0 ? cursor.getLong(totalCol) : -1L;
            info.reason = reasonCol >= 0 ? cursor.getInt(reasonCol) : 0;
            return info;
        } catch (Throwable failure) {
            Log.w(TAG, "query download " + id + " failed", failure);
            return null;
        }
    }

    // ---------------------------------------------------------------- downloads

    public void startDownload(String modelId) {
        ModelDef model = modelById.get(modelId);
        if (model == null) return;
        Log.d(TAG, "start download " + modelId);
        if (!abiSupported) {
            setModelError(modelId, "当前设备架构不支持本地模型");
            return;
        }
        if (!externalDirOk || downloadManager == null) {
            setModelError(modelId, "外部存储不可用，无法下载模型");
            return;
        }
        if (!modelDir.isDirectory() && !modelDir.mkdirs()) {
            setModelError(modelId, "无法创建模型目录");
            return;
        }
        synchronized (lock) {
            modelErrors.remove(modelId);
            long missing = 0L;
            for (FileDef file : model.files) {
                File onDisk = fileFor(file);
                if (!onDisk.isFile() || onDisk.length() != file.bytes) {
                    missing += Math.max(0L, file.bytes);
                }
            }
            try {
                StatFs stat = new StatFs(modelDir.getAbsolutePath());
                long available = stat.getAvailableBytes();
                if (available > 0 && available < missing + HEADROOM_BYTES) {
                    setModelError(modelId, "可用存储空间不足，还需要约 "
                            + formatGb(missing + HEADROOM_BYTES));
                    return;
                }
            } catch (Throwable ignored) {
            }
            for (FileDef file : model.files) {
                File onDisk = fileFor(file);
                String key = downloadKey(modelId, file.name);
                long oldId = prefs.getLong(key, -1L);
                if (oldId > 0) {
                    DownloadInfo info = queryDownload(oldId);
                    if (info != null && isActiveStatus(info.status)) continue;
                    if (info != null
                            && info.status == DownloadManager.STATUS_SUCCESSFUL
                            && onDisk.isFile()
                            && onDisk.length() == file.bytes) {
                        prefs.edit().remove(key).apply();
                        continue;
                    }
                    removeDownloadQuietly(oldId);
                    prefs.edit().remove(key).apply();
                } else if (onDisk.isFile() && onDisk.length() == file.bytes) {
                    // No tracked download: accept an existing complete file.
                    continue;
                }
                try {
                    if (onDisk.exists()) onDisk.delete();
                    DownloadManager.Request request = new DownloadManager.Request(
                            Uri.parse(file.url));
                    request.setTitle("大肥鱼 · " + model.name);
                    request.setDescription("本地模型：" + file.name);
                    request.setMimeType("application/octet-stream");
                    request.addRequestHeader("User-Agent", "BigFatFishAndroid/2.0");
                    request.setAllowedOverMetered(true);
                    request.setAllowedOverRoaming(false);
                    // VISIBILITY_VISIBLE (0) is valid on Android's
                    // DownloadProvider: it shows only while running and the
                    // provider removes that progress notice on completion.
                    // HIDDEN (2) is NOT accepted by the provider on API 29-34
                    // ("Invalid value for visibility: 2", Sony v2.1.3).
                    // NEVER restore VISIBLE_NOTIFY_COMPLETED (persistent
                    // rows replay after reboot) or HIDDEN (failed enqueue).
                    // DownloadCompleteReceiver posts our own one-shot,
                    // dismissible completion notice instead.
                    request.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE);
                    request.setDestinationInExternalFilesDir(
                            context, Environment.DIRECTORY_DOWNLOADS, "models/" + file.name);
                    long queued = downloadManager.enqueue(request);
                    prefs.edit().putLong(key, queued).apply();
                } catch (Throwable failure) {
                    setModelError(modelId, "无法开始下载：" + describe(failure));
                    return;
                }
            }
        }
    }

    private boolean isActiveStatus(int status) {
        return status == DownloadManager.STATUS_PENDING
                || status == DownloadManager.STATUS_RUNNING
                || status == DownloadManager.STATUS_PAUSED;
    }

    public void cancelDownload(String modelId) {
        ModelDef model = modelById.get(modelId);
        if (model == null) return;
        synchronized (lock) {
            if (modelId.equals(loadedId) || modelId.equals(visionLoadedId)
                    || modelId.equals(visionLoadingId)) {
                setModelError(modelId, "模型正在使用，请先卸载");
                return;
            }
            removeDownloadRecords(model);
            modelErrors.remove(modelId);
            for (FileDef file : model.files) {
                File onDisk = fileFor(file);
                try {
                    if (onDisk.exists()) onDisk.delete();
                } catch (Throwable ignored) {
                }
            }
        }
    }

    public void deleteModel(final String modelId) {
        final ModelDef model = modelById.get(modelId);
        if (model == null) return;
        boolean stopVision = false;
        synchronized (visionLock) {
            stopVision = modelId.equals(visionLoadedId)
                    || modelId.equals(visionLoadingId);
        }
        if (stopVision) unloadVisionModel();
        synchronized (lock) {
            removeDownloadRecords(model);
            modelErrors.remove(modelId);
        }
        engine.execute(() -> {
            try {
                if (modelId.equals(loadingId) || modelId.equals(loadedId)) {
                    unloadHandleOnEngine();
                }
                for (FileDef file : model.files) {
                    File onDisk = fileFor(file);
                    if (onDisk.exists()) onDisk.delete();
                }
            } catch (Throwable failure) {
                Log.w(TAG, "delete model failed", failure);
                setModelError(modelId, "删除模型失败：" + describe(failure));
            }
        });
    }

    private void removeDownloadRecords(ModelDef model) {
        for (FileDef file : model.files) {
            String key = downloadKey(model.id, file.name);
            long id = prefs.getLong(key, -1L);
            if (id > 0) {
                try {
                    if (downloadManager != null) downloadManager.remove(id);
                } catch (Throwable ignored) {
                }
                prefs.edit().remove(key).apply();
            }
        }
    }

    private void setModelError(String id, String error) {
        synchronized (lock) {
            modelErrors.put(id, error);
        }
    }

    // ------------------------------------------------------------------ loading

    public void loadModel(final String modelId) {
        final ModelDef model = modelById.get(modelId);
        if (model == null || !model.isText()) {
            setEngineError("这个模型不能用于本地对话");
            return;
        }
        if (!abiSupported) {
            setEngineError("当前设备架构不支持本地模型（需要 ARM64 或 x86_64）");
            return;
        }
        if (!isComplete(model)) {
            setEngineError("模型文件不完整，请先在「下载模型」中下载完成");
            return;
        }
        synchronized (lock) {
            if (chatBusy) {
                setEngineError("正在生成回复，暂时不能加载模型");
                return;
            }
            if (!loadingId.isEmpty()) return;
            if (modelId.equals(loadedId)) return;
            loadingId = modelId;
            unloadRequestedWhileLoading = false;
            engineError = "";
            chatError = "";
        }
        engine.execute(() -> {
            long contextHandle = 0L;
            try {
                ensureLibrary();
                if (nativeHandle != 0L) unloadHandleOnEngine();
                File modelFile = fileFor(model.files.get(0));
                if (!modelFile.isFile() || modelFile.length() != model.files.get(0).bytes) {
                    throw new IllegalStateException("模型文件不完整");
                }
                String lowMemory = nativeMemoryPreflight(model);
                if (!lowMemory.isEmpty()) {
                    throw new IllegalStateException(lowMemory);
                }
                contextHandle = LlamaNative.nativeCreateContext();
                if (contextHandle == 0L) {
                    throw new IllegalStateException("无法创建本地模型上下文");
                }
                boolean loaded;
                try {
                    // commit() (not apply()) so the unfinished marker survives
                    // even if the native loader terminates the process.
                    prefs.edit().putString(LOAD_MARKER,
                            model.id + "@" + System.currentTimeMillis()).commit();
                    loaded = LlamaNative.nativeLoadModel(
                            contextHandle, modelFile.getAbsolutePath(), buildConfig(model));
                } catch (Throwable failure) {
                    clearNativeLoadMarker();
                    String detail = failure.getMessage();
                    if (detail == null || detail.isEmpty()) detail = describe(failure);
                    throw new IllegalStateException("模型加载失败：" + detail);
                }
                clearNativeLoadMarker();
                if (!loaded) {
                    String detail = "";
                    try {
                        detail = LlamaNative.nativeGetLastError(contextHandle);
                    } catch (Throwable ignored) {
                    }
                    if (detail == null || detail.isEmpty()) detail = "模型加载失败";
                    throw new IllegalStateException(detail);
                }
                boolean discardLoaded;
                synchronized (lock) {
                    discardLoaded = unloadRequestedWhileLoading;
                    unloadRequestedWhileLoading = false;
                    if (!discardLoaded) {
                        nativeHandle = contextHandle;
                        loadedModel = model;
                        loadedId = model.id;
                        loadingId = "";
                        loadedContextSize = model.contextSize;
                    }
                }
                if (discardLoaded) {
                    // The Activity/page asked to unload while the native call
                    // was still running.  It could not safely cancel a load in
                    // flight, so dispose the just-finished context on this
                    // same engine thread and never publish a dangling handle.
                    try {
                        LlamaNative.nativeUnloadModel(contextHandle);
                    } catch (Throwable ignored) {
                    }
                    try {
                        LlamaNative.nativeDestroyContext(contextHandle);
                    } catch (Throwable ignored) {
                    }
                    synchronized (lock) {
                        loadingId = "";
                        engineError = "";
                        chatError = "";
                    }
                    Log.d(TAG, "model load completed after unload request; disposed " + model.id);
                    return;
                }
                Log.d(TAG, "model loaded " + model.id + " version=" + engineVersion
                        + " context=" + model.contextSize);
            } catch (Throwable failure) {
                clearNativeLoadMarker();
                if (contextHandle != 0L) {
                    try {
                        LlamaNative.nativeDestroyContext(contextHandle);
                    } catch (Throwable ignored) {
                    }
                }
                synchronized (lock) {
                    loadingId = "";
                    unloadRequestedWhileLoading = false;
                    engineError = describeLoadFailure(failure);
                }
                Log.e(TAG, "model load failed " + model.id, failure);
            }
        });
    }

    private String describeLoadFailure(Throwable failure) {
        String message = failure.getMessage();
        if (message != null && !message.isEmpty()) return message;
        return describe(failure);
    }

    private void clearNativeLoadMarker() {
        try {
            if (prefs.contains(LOAD_MARKER)) prefs.edit().remove(LOAD_MARKER).commit();
        } catch (Throwable ignored) {
        }
    }

    /**
     * Loading an unsupported/oversized GGUF can make the bundled llama.cpp
     * abort the whole process, which Java cannot catch.  Check reclaimable
     * RAM before entering native code rather than letting Android kill the
     * app a moment after the "loading finished" state.  The estimate covers
     * model pages, KV/compute workspace and a safety reserve.  If the system
     * does not expose memory figures, keep the original behaviour.
     */
    private String nativeMemoryPreflight(ModelDef model) {
        try {
            ActivityManager activityManager = (ActivityManager)
                    context.getSystemService(Context.ACTIVITY_SERVICE);
            if (activityManager == null) return "";
            ActivityManager.MemoryInfo memory = new ActivityManager.MemoryInfo();
            activityManager.getMemoryInfo(memory);
            long modelBytes = model.sizeBytes > 0L ? model.sizeBytes : 0L;
            if (modelBytes <= 0L) {
                for (FileDef file : model.files) modelBytes += Math.max(0L, file.bytes);
            }
            long workspace = Math.max(192L * 1024L * 1024L,
                    (long) Math.max(1024, model.contextSize) * 96L * 1024L);
            long required = modelBytes + workspace + HEADROOM_BYTES;
            long minimum = Math.max(required, memory.threshold + 128L * 1024L * 1024L);
            if (memory.availMem > 0L && memory.availMem < minimum) {
                return "可用内存不足（当前约" + formatGb(memory.availMem)
                        + "，加载并运行约需" + formatGb(minimum)
                        + "）。为避免加载模型时闪退，本次未加载；请关闭其他应用或模型后重试";
            }
        } catch (Throwable ignored) {
            // MemoryInfo is only a preventive gate; never block loading just
            // because an OEM lacks the query.
        }
        return "";
    }

    public void unloadModel() {
        synchronized (lock) {
            if (!loadingId.isEmpty()) {
                // Defer until nativeLoadModel returns; disposing concurrently
                // would race the loader. The worker checks this flag before
                // publishing the handle and disposes it on the engine thread.
                unloadRequestedWhileLoading = true;
                return;
            }
            long handle = nativeHandle;
            if (handle != 0L) {
                try {
                    LlamaNative.nativeCancelGeneration(handle);
                } catch (Throwable ignored) {
                }
            }
        }
        engine.execute(() -> {
            try {
                unloadHandleOnEngine();
                synchronized (lock) {
                    engineError = "";
                    chatError = "";
                }
            } catch (Throwable failure) {
                setEngineError("卸载模型失败：" + describe(failure));
            }
        });
    }

    private void unloadHandleOnEngine() {
        long handle = nativeHandle;
        if (handle != 0L) {
            try {
                LlamaNative.nativeCancelGeneration(handle);
            } catch (Throwable ignored) {
            }
            try {
                LlamaNative.nativeUnloadModel(handle);
            } catch (Throwable ignored) {
            }
            try {
                LlamaNative.nativeDestroyContext(handle);
            } catch (Throwable ignored) {
            }
        }
        synchronized (lock) {
            nativeHandle = 0L;
            loadedId = "";
            loadedModel = null;
            loadedContextSize = 2048;
        }
    }

    // ------------------------------------------------------------- local vision

    /**
     * Load a vision model (main GGUF + mmproj) into a dedicated llama-server
     * process.  The text model lives in this process's JNI context; keeping the
     * vision model in a separate process lets both be loaded at the same time.
     */
    public void loadVisionModel(final String modelId) {
        final ModelDef model = modelById.get(modelId);
        if (model == null || !"vision".equals(model.group)) {
            setVisionError("这个模型不能用于本地视觉推理");
            return;
        }
        if (!visionSupported) {
            setVisionError("当前设备或安装包不支持本地视觉模型（需要 arm64-v8a）");
            return;
        }
        if (!isComplete(model)) {
            setVisionError("模型文件不完整，请先在「下载模型」中下载完成");
            return;
        }
        File mainFile = null;
        File mmprojFile = null;
        for (FileDef file : model.files) {
            String lower = file.name.toLowerCase(java.util.Locale.ROOT);
            if (lower.contains("mmproj")) {
                mmprojFile = fileFor(file);
            } else if (mainFile == null) {
                mainFile = fileFor(file);
            }
        }
        if (mainFile == null || mmprojFile == null
                || !mainFile.isFile() || !mmprojFile.isFile()) {
            setVisionError("模型文件不完整（需要视觉主模型和 mmproj）");
            return;
        }
        final File mainPath = mainFile;
        final File projPath = mmprojFile;
        final long generation;
        synchronized (visionLock) {
            if (modelId.equals(visionLoadedId)
                    && visionProcess != null && visionProcess.isAlive()) {
                return;
            }
            if (!visionLoadingId.isEmpty()) return;
            visionGeneration += 1L;
            generation = visionGeneration;
            visionLoadingId = modelId;
            visionName = model.name;
            visionError = "";
            visionLoadedId = "";
            visionPort = 0;
            visionLogTail = "";
        }
        visionEngine.execute(() -> runVisionLoad(model, mainPath, projPath, generation));
    }

    public void unloadVisionModel() {
        Process process;
        synchronized (visionLock) {
            visionGeneration += 1L;
            visionLoadingId = "";
            visionLoadedId = "";
            visionName = "";
            visionPort = 0;
            visionError = "";
            process = visionProcess;
            visionProcess = null;
        }
        if (process != null) {
            try {
                process.destroy();
            } catch (Throwable ignored) {
            }
        }
        visionEngine.execute(this::stopVisionProcess);
    }

    private void setVisionError(String message) {
        synchronized (visionLock) {
            visionError = message == null ? "" : message;
        }
    }

    private boolean isVisionGeneration(long generation) {
        synchronized (visionLock) {
            return generation == visionGeneration;
        }
    }

    private void runVisionLoad(ModelDef model, File mainFile, File mmprojFile,
                               long generation) {
        Process process = null;
        try {
            if (!isVisionGeneration(generation)) return;
            stopVisionProcess();
            if (!isVisionGeneration(generation)) return;
            int port = findVisionPort();
            if (port <= 0) throw new IllegalStateException("无法分配本地视觉服务端口");
            ProcessBuilder builder = buildVisionProcess(mainFile, mmprojFile, port);
            process = builder.start();
            synchronized (visionLock) {
                if (generation != visionGeneration) {
                    process.destroy();
                    return;
                }
                visionProcess = process;
            }
            final Process startedProcess = process;
            Thread logReader = new Thread(
                    () -> readVisionLog(startedProcess, generation),
                    "bf-vision-log");
            logReader.setDaemon(true);
            logReader.start();

            long deadline = System.currentTimeMillis() + VISION_LOAD_TIMEOUT_MS;
            boolean ready = false;
            while (System.currentTimeMillis() < deadline) {
                if (!isVisionGeneration(generation)) break;
                if (!process.isAlive()) break;
                if (visionHealth(port)) {
                    ready = true;
                    break;
                }
                try {
                    Thread.sleep(400L);
                } catch (InterruptedException interrupted) {
                    Thread.currentThread().interrupt();
                    break;
                }
            }
            if (ready && isVisionGeneration(generation)) {
                synchronized (visionLock) {
                    if (generation == visionGeneration) {
                        visionPort = port;
                        visionLoadedId = model.id;
                        visionLoadingId = "";
                        visionError = "";
                        visionName = model.name;
                        return;
                    }
                }
            }
            String detail = visionFailureMessage(process);
            stopVisionProcess();
            synchronized (visionLock) {
                if (generation == visionGeneration) {
                    visionLoadingId = "";
                    visionLoadedId = "";
                    visionPort = 0;
                    visionName = "";
                    visionError = detail;
                }
            }
        } catch (Throwable failure) {
            if (process != null) {
                try {
                    process.destroy();
                } catch (Throwable ignored) {
                }
            }
            stopVisionProcess();
            synchronized (visionLock) {
                if (generation == visionGeneration) {
                    visionLoadingId = "";
                    visionLoadedId = "";
                    visionPort = 0;
                    visionName = "";
                    visionError = describeThrowable(failure);
                }
            }
            Log.e(TAG, "vision model load failed", failure);
        }
    }

    private ProcessBuilder buildVisionProcess(File mainFile, File mmprojFile, int port) {
        File nativeDir = new File(context.getApplicationInfo().nativeLibraryDir);
        File launcher = new File(nativeDir, VISION_LAUNCHER);
        if (!launcher.isFile()) {
            throw new IllegalStateException("缺少本地视觉运行库");
        }
        List<String> command = new ArrayList<>();
        command.add(launcher.getAbsolutePath());
        command.add("-m");
        command.add(mainFile.getAbsolutePath());
        command.add("--mmproj");
        command.add(mmprojFile.getAbsolutePath());
        command.add("--host");
        command.add("127.0.0.1");
        command.add("--port");
        command.add(String.valueOf(port));
        command.add("-c");
        command.add(String.valueOf(VISION_CONTEXT_SIZE));
        command.add("-t");
        command.add(String.valueOf(Math.max(2, Math.min(4, threads))));
        command.add("-ngl");
        command.add("0");
        command.add("-np");
        command.add("1");
        command.add("--no-webui");
        command.add("-lv");
        command.add("2");
        ProcessBuilder builder = new ProcessBuilder(command);
        builder.directory(context.getFilesDir());
        builder.redirectErrorStream(true);
        Map<String, String> env = builder.environment();
        String libraryPath = nativeDir.getAbsolutePath();
        String oldPath = env.get("LD_LIBRARY_PATH");
        if (oldPath != null && !oldPath.isEmpty()) libraryPath += ":" + oldPath;
        env.put("LD_LIBRARY_PATH", libraryPath);
        env.put("HOME", context.getFilesDir().getAbsolutePath());
        env.put("TMPDIR", context.getCacheDir().getAbsolutePath());
        return builder;
    }

    private int findVisionPort() {
        try (ServerSocket socket = new ServerSocket(0)) {
            return socket.getLocalPort();
        } catch (Throwable ignored) {
            return 0;
        }
    }

    private boolean visionHealth(int port) {
        HttpURLConnection connection = null;
        try {
            URL url = new URL("http://127.0.0.1:" + port + "/health");
            connection = (HttpURLConnection) url.openConnection();
            connection.setConnectTimeout(800);
            connection.setReadTimeout(800);
            connection.setUseCaches(false);
            connection.setRequestMethod("GET");
            int code = connection.getResponseCode();
            return code >= 200 && code < 300;
        } catch (Throwable ignored) {
            return false;
        } finally {
            if (connection != null) connection.disconnect();
        }
    }

    private void readVisionLog(Process process, long generation) {
        StringBuilder tail = new StringBuilder();
        try (BufferedReader reader = new BufferedReader(
                new InputStreamReader(process.getInputStream(), StandardCharsets.UTF_8))) {
            String line;
            while ((line = reader.readLine()) != null) {
                if (line.isEmpty()) continue;
                if (generation == visionGeneration) {
                    tail.append(line).append('\n');
                    if (tail.length() > 6000) {
                        tail.delete(0, tail.length() - 6000);
                    }
                    visionLogTail = tail.toString();
                }
            }
        } catch (Throwable ignored) {
        } finally {
            synchronized (visionLock) {
                if (generation == visionGeneration && process == visionProcess
                        && visionLoadingId.isEmpty()) {
                    visionProcess = null;
                    visionPort = 0;
                    visionLoadedId = "";
                    visionName = "";
                    visionError = "本地视觉服务已退出，请重新加载视觉模型";
                }
            }
        }
    }

    private void stopVisionProcess() {
        Process process;
        synchronized (visionLock) {
            process = visionProcess;
            visionProcess = null;
        }
        if (process == null) return;
        try {
            process.destroy();
            if (!process.waitFor(2, TimeUnit.SECONDS)) {
                process.destroyForcibly();
                process.waitFor(1, TimeUnit.SECONDS);
            }
        } catch (Throwable ignored) {
            try {
                process.destroyForcibly();
            } catch (Throwable second) {
            }
        }
    }

    private String visionFailureMessage(Process process) {
        String base;
        if (process == null) {
            base = "本地视觉模型启动失败";
        } else if (process.isAlive()) {
            base = "本地视觉模型加载超时";
        } else {
            base = "本地视觉服务启动失败";
        }
        String tail = visionLogTail == null ? "" : visionLogTail.trim();
        if (!tail.isEmpty()) {
            if (tail.length() > 700) {
                tail = tail.substring(tail.length() - 700);
            }
            base += "：" + tail.replace('\n', ' ');
        }
        return base.length() > 900 ? base.substring(0, 900) : base;
    }

    private void ensureLibrary() throws Exception {
        if (libraryReady) return;
        synchronized (libraryLock) {
            if (libraryReady) return;
            try {
                LlamaNative.INSTANCE.ensureLoaded();
                try {
                    engineVersion = LlamaNative.nativeGetVersion();
                } catch (Throwable ignored) {
                }
                libraryReady = true;
                libraryError = "";
            } catch (Throwable failure) {
                libraryError = "本地模型运行库加载失败：" + describe(failure);
                Log.e(TAG, libraryError, failure);
                throw new IllegalStateException(libraryError, failure);
            }
        }
    }

    private void setEngineError(String error) {
        engineError = error == null ? "" : error;
    }

    private LlamaNative.NativeConfig buildConfig(ModelDef model) {
        LlamaNative.NativeConfig config = new LlamaNative.NativeConfig();
        config.contextSize = model.contextSize;
        config.batchSize = 512;
        config.threads = threads;
        config.threadsBatch = threads;
        config.temperature = 0.7f;
        config.topP = 0.9f;
        config.topK = 40;
        config.repeatPenalty = 1.1f;
        config.maxTokens = MAX_TOKENS;
        config.useMmap = true;
        config.useMlock = false;
        config.gpuLayers = 0;
        config.seed = -1;
        return config;
    }

    // --------------------------------------------------------------------- chat

    public void chat(final String messagesJson, final ChatCallback callback) {
        final ModelDef model;
        final long handle;
        final int contextSize;
        synchronized (lock) {
            if (!abiSupported) {
                callback.onResult(false, "", "当前设备架构不支持本地模型");
                return;
            }
            if (chatBusy) {
                callback.onResult(false, "", "本地模型正在生成上一条回复");
                return;
            }
            if (nativeHandle == 0L || loadedId.isEmpty() || loadedModel == null) {
                callback.onResult(false, "", "本地模型尚未加载");
                return;
            }
            if (!loadingId.isEmpty()) {
                callback.onResult(false, "", "本地模型正在加载");
                return;
            }
            model = loadedModel;
            handle = nativeHandle;
            contextSize = loadedContextSize;
            chatBusy = true;
            chatError = "";
        }
        engine.execute(() -> {
            String reply = "";
            String failure = "";
            Log.d(TAG, "generate start model=" + model.id);
            try {
                ensureLibrary();
                if (nativeHandle != handle) throw new IllegalStateException("本地模型已被卸载");
                JSONArray messages = prepareMessages(messagesJson, model, contextSize);
                String prompt;
                try {
                    prompt = LlamaNative.nativeApplyChatTemplate(
                            handle, messages.toString(), true);
                } catch (Throwable templateFailure) {
                    prompt = "";
                }
                if (prompt == null || prompt.isEmpty()) {
                    prompt = fallbackChatMl(messages);
                }
                LlamaNative.NativeConfig config = buildConfig(model);
                ScheduledFuture<?> timer = scheduler.schedule(() -> {
                    try {
                        LlamaNative.nativeCancelGeneration(handle);
                    } catch (Throwable ignored) {
                    }
                }, CHAT_TIMEOUT_SECONDS, TimeUnit.SECONDS);
                String raw;
                final StringBuilder rawBuffer = new StringBuilder();
                try {
                    LlamaNative.NativeTokenCallback tokenCallback =
                            new LlamaNative.NativeTokenCallback() {
                                @Override
                                public void onToken(String token) {
                                    if (token == null || token.isEmpty()) return;
                                    rawBuffer.append(token);
                                    try {
                                        callback.onToken(token);
                                    } catch (Throwable ignored) {
                                        // A display callback must not break generation.
                                    }
                                }
                            };
                    LlamaNative.nativeGenerateStream(handle, prompt, tokenCallback, config);
                    raw = rawBuffer.toString();
                } finally {
                    timer.cancel(false);
                }
                reply = cleanReply(raw);
                if (reply.isEmpty()) throw new IllegalStateException("模型没有返回可用内容");
                if (nativeHandle != handle) throw new IllegalStateException("本地模型已被卸载");
                Log.d(TAG, "generate done chars=" + reply.length());
            } catch (Throwable throwable) {
                failure = describeThrowable(throwable);
                reply = "";
                Log.e(TAG, "generate failed model=" + model.id + " error=" + failure);
            } finally {
                synchronized (lock) {
                    chatBusy = false;
                    chatError = failure;
                }
            }
            callback.onResult(failure.isEmpty(), reply, failure);
        });
    }

    private JSONArray prepareMessages(String messagesJson, ModelDef model, int contextSize)
            throws Exception {
        JSONArray original = new JSONArray(messagesJson == null ? "[]" : messagesJson);
        if (original.length() == 0) throw new IllegalStateException("没有可发送的消息");
        int maxOutput = Math.min(MAX_TOKENS, Math.max(128, contextSize / 5));
        int budget = Math.max(512, contextSize - maxOutput - 256);
        List<JSONObject> system = new ArrayList<>();
        List<JSONObject> conversation = new ArrayList<>();
        for (int i = 0; i < original.length(); i++) {
            JSONObject message = original.optJSONObject(i);
            if (message == null) continue;
            String role = message.optString("role", "");
            String content = message.optString("content", "");
            if (content.isEmpty() && !"assistant".equals(role)) continue;
            JSONObject copy = new JSONObject();
            copy.put("role", role);
            copy.put("content", content);
            if ("system".equals(role)) system.add(copy);
            else conversation.add(copy);
        }
        JSONArray result = new JSONArray();
        int systemBudget = Math.max(128, budget / 2);
        for (JSONObject item : system) {
            JSONObject copy = new JSONObject();
            copy.put("role", "system");
            copy.put("content", truncate(item.optString("content", ""),
                    Math.max(64, systemBudget - 16)));
            systemBudget -= estimateTokens(copy.optString("content", "")) + 16;
            result.put(copy);
            if (systemBudget <= 0) break;
        }
        int systemUsed = 0;
        for (int i = 0; i < result.length(); i++) {
            systemUsed += estimateTokens(result.optJSONObject(i).optString("content", "")) + 16;
        }
        int remaining = budget - systemUsed;
        List<JSONObject> recent = new ArrayList<>();
        for (int i = conversation.size() - 1; i >= 0; i--) {
            JSONObject item = conversation.get(i);
            int cost = estimateTokens(item.optString("content", "")) + 16;
            if (cost <= remaining) {
                recent.add(item);
                remaining -= cost;
            } else if (recent.isEmpty()) {
                JSONObject copy = new JSONObject();
                copy.put("role", item.optString("role", "user"));
                copy.put("content", truncate(item.optString("content", ""),
                        Math.max(64, remaining - 16)));
                recent.add(copy);
                remaining = 0;
                break;
            } else {
                break;
            }
        }
        JSONArray conversationArray = new JSONArray();
        for (int i = recent.size() - 1; i >= 0; i--) {
            conversationArray.put(recent.get(i));
        }
        for (int i = 0; i < conversationArray.length(); i++) {
            JSONObject message = conversationArray.optJSONObject(i);
            if (message != null) result.put(message);
        }
        if (model.name.startsWith("Qwen3")) {
            for (int i = result.length() - 1; i >= 0; i--) {
                JSONObject message = result.optJSONObject(i);
                if (message != null && "user".equals(message.optString("role"))) {
                    message.put("content", message.optString("content", "") + " /no_think");
                    break;
                }
            }
        }
        return result;
    }

    private String fallbackChatMl(JSONArray messages) throws Exception {
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < messages.length(); i++) {
            JSONObject message = messages.optJSONObject(i);
            if (message == null) continue;
            sb.append("<|im_start|>").append(message.optString("role", "user")).append("\n")
                    .append(message.optString("content", "")).append("<|im_end|>\n");
        }
        sb.append("<|im_start|>assistant\n");
        return sb.toString();
    }

    private String cleanReply(String raw) {
        String text = raw == null ? "" : raw;
        text = text.replaceAll("(?s)<think>.*?</think>", "");
        int open = text.indexOf("<think>");
        if (open >= 0) text = text.substring(0, open);
        int close = text.lastIndexOf("</think>");
        if (close >= 0) text = text.substring(close + "</think>".length());
        text = text.replace("<|im_end|>", "").replace("<|im_start|>", "")
                .replace("<|endoftext|>", "").replace("<|begin_of_text|>", "");
        return text.trim();
    }

    private static int estimateTokens(String text) {
        if (text == null || text.isEmpty()) return 0;
        double count = 0;
        for (int i = 0; i < text.length(); i++) {
            char ch = text.charAt(i);
            if (ch < 128) count += 0.34;
            else if (Character.isHighSurrogate(ch)) {
                count += 1.5;
                i++;
            } else count += 1.0;
        }
        return (int) Math.ceil(count);
    }

    private static String truncate(String text, int maxTokens) {
        if (text == null) return "";
        if (estimateTokens(text) <= maxTokens) return text;
        StringBuilder sb = new StringBuilder();
        double count = 0;
        for (int i = 0; i < text.length(); i++) {
            char ch = text.charAt(i);
            double add = ch < 128 ? 0.34 : 1.0;
            if (count + add > maxTokens - 2) break;
            count += add;
            sb.append(ch);
        }
        return sb.toString() + "…";
    }

    private String describeThrowable(Throwable failure) {
        if (failure == null) return "未知错误";
        String message = failure.getMessage();
        if (message != null && !message.isEmpty()) return message;
        return describe(failure);
    }

    private static String describe(Throwable failure) {
        if (failure == null) return "未知错误";
        String message = failure.getMessage();
        if (message != null && !message.isEmpty()) return message;
        return failure.getClass().getSimpleName();
    }

    private static String formatGb(long bytes) {
        return String.format(java.util.Locale.US, "%.2f GB", bytes / 1073741824.0);
    }
}
