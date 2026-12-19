package com.bigfatfish.mobile;

import android.content.Context;
import android.content.res.AssetManager;
import android.media.AudioAttributes;
import android.media.AudioFormat;
import android.media.AudioTrack;
import android.os.SystemClock;
import android.util.Base64;
import android.util.Log;

import com.k2fsa.sherpa.onnx.OfflineTts;
import com.k2fsa.sherpa.onnx.OfflineTtsConfig;
import com.k2fsa.sherpa.onnx.OfflineTtsKittenModelConfig;
import com.k2fsa.sherpa.onnx.OfflineTtsKokoroModelConfig;
import com.k2fsa.sherpa.onnx.OfflineTtsMatchaModelConfig;
import com.k2fsa.sherpa.onnx.OfflineTtsModelConfig;
import com.k2fsa.sherpa.onnx.OfflineTtsVitsModelConfig;
import kotlin.jvm.functions.Function1;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.Locale;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * Offline speech for the Android client.
 *
 * Piper and MeloTTS are both VITS models run by sherpa-onnx.  The models are
 * bundled as assets and copied into app-private storage on first use, then
 * loaded with OfflineTts(null, config).  The voice settings screen exposes
 * only these two bundled engines; Android system TTS is intentionally unused.
 * MeloTTS has two voices with separate weights: ZH_FEMALE uses the bundled
 * Chinese+English model, EN_FEMALE uses the official English five-female
 * speaker model with speaker 0 (EN-US, matching PC's EN_FEMALE).
 *
 * The selected engine is loaded ahead of the first utterance (the JS layer
 * calls prepare()).  Synthesis uses OfflineTts.generateWithCallback so audio
 * can be queued and played sentence by sentence on a separate playback thread
 * instead of waiting for the complete text.
 */
public final class TtsManager {
    private static final String TAG = "BigFatFishTTS";
    public interface Callback {
        void onEvent(String event, String detail);
    }

    private static final int MAX_TEXT_CHARS = 1800;
    private static final int MAX_SPEECH_SECONDS = 180;
    private static final int MAX_SESSION_CHARS = 3600;
    // Keep the player from running dry while the next sentence is still being
    // synthesized.  200 ms is enough to hide normal sentence boundaries while
    // remaining far shorter than waiting for a whole reply.
    private static final int PREBUFFER_MS = 200;
    private static final short[] END_OF_AUDIO = new short[0];

    private final Context context;
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final Object lock = new Object();

    private SpeakRequest active;
    private AudioTrack activeTrack;
    private boolean released;
    private long nextToken = 1;

    private OfflineTts offlineTts;
    private String loadedEngine;

    public TtsManager(Context context) {
        this.context = context.getApplicationContext();
    }

    public void speak(String id, String text, String engine, String voice,
                      float rate, float volume, Callback callback) {
        String normalizedEngine = normalizeEngine(engine);
        String normalizedVoice = normalizeVoice(normalizedEngine, voice);
        String modelEngine = effectiveEngine(normalizedEngine, normalizedVoice);
        String speechText = prepareSpeechText(text);
        if (speechText.isEmpty()) {
            deliver(callback, "done", "");
            return;
        }
        SpeakRequest request;
        synchronized (lock) {
            if (released) {
                deliver(callback, "error", "语音引擎已关闭");
                return;
            }
            request = new SpeakRequest(nextToken++, id, speechText, modelEngine,
                    normalizedVoice, speedFromRate(rate),
                    Math.max(0f, Math.min(1f, volume / 100f)), callback);
        }
        cancelActive();
        synchronized (lock) {
            if (released) {
                deliver(callback, "error", "语音引擎已关闭");
                return;
            }
            active = request;
        }
        Log.d(TAG, "speak " + normalizedEngine + " chars=" + speechText.length());
        try {
            worker.execute(() -> runOffline(request));
        } catch (RejectedExecutionException error) {
            complete(request, "error", "语音引擎已关闭");
        }
    }

    /**
     * Play PCM16 mono speech synthesized on a paired PC (CosyVoice2/MeloTTS).
     * The PC sends the same raw samples its own AudioTrack plays; the native
     * queue/volume/stop/completion contract is identical to local engines.
     */
    public void speakPcmBase64(String id, String pcmBase64, int sampleRate,
                               float volume, Callback callback) {
        short[] samples;
        try {
            if (sampleRate < 8000 || sampleRate > 96000) {
                throw new IllegalArgumentException("电脑端语音采样率无效");
            }
            byte[] raw = Base64.decode(String.valueOf(pcmBase64), Base64.DEFAULT);
            if (raw.length < 2 || (raw.length & 1) != 0) {
                throw new IllegalArgumentException("电脑端没有返回有效语音");
            }
            int count = Math.min(raw.length / 2, sampleRate * MAX_SPEECH_SECONDS);
            samples = new short[count];
            for (int i = 0; i < count; i += 1) {
                samples[i] = (short) ((raw[i * 2] & 0xff) | (raw[i * 2 + 1] << 8));
            }
        } catch (Throwable error) {
            deliver(callback, "error", error.getMessage() == null
                    ? "电脑端语音格式无效" : error.getMessage());
            return;
        }
        SpeakRequest request;
        synchronized (lock) {
            if (released) {
                deliver(callback, "error", "语音引擎已关闭");
                return;
            }
            request = new SpeakRequest(nextToken++, id, "", "pc_stream", "",
                    1f, Math.max(0f, Math.min(1f, volume / 100f)), callback);
        }
        cancelActive();
        synchronized (lock) {
            if (released) {
                deliver(callback, "error", "语音引擎已关闭");
                return;
            }
            active = request;
        }
        final int rate = sampleRate;
        final short[] audio = samples;
        try {
            worker.execute(() -> runRemotePcm(request, audio, rate));
        } catch (RejectedExecutionException error) {
            complete(request, "error", "语音引擎已关闭");
        }
    }

    /**
     * Start one logical read-aloud session.  Text pieces or remote PCM chunks
     * appended to the same id share one AudioTrack and one playback thread;
     * sentence boundaries never call stop() or recreate the audio device.
     *
     * <p>engine "pc_stream" selects raw PCM mode (sampleRateHint is required).
     * piper/melotts select the bundled offline synthesizers.  The returned
     * callback id is the same id used by appendText/appendPcm/finish below.</p>
     */
    public void beginSpeechQueue(String id, String engine, String voice,
                                 float rate, float volume, int sampleRateHint,
                                 Callback callback) {
        String rawEngine = String.valueOf(engine == null ? "" : engine)
                .trim().toLowerCase(Locale.ROOT);
        boolean remote = "pc_stream".equals(rawEngine);
        String normalizedEngine = remote ? "pc_stream" : normalizeEngine(rawEngine);
        String normalizedVoice = remote ? "" :
                normalizeVoice(normalizedEngine, voice);
        String modelEngine = remote ? "pc_stream" :
                effectiveEngine(normalizedEngine, normalizedVoice);
        SpeakRequest request;
        synchronized (lock) {
            if (released) {
                deliver(callback, "error", "语音引擎已关闭");
                return;
            }
            if (remote && (sampleRateHint < 8000 || sampleRateHint > 96000)) {
                deliver(callback, "error", "电脑端语音采样率无效");
                return;
            }
            request = new SpeakRequest(nextToken++, id, "", modelEngine,
                    normalizedVoice, speedFromRate(rate),
                    Math.max(0f, Math.min(1f, volume / 100f)), callback);
            request.queued = true;
            request.sampleRate = remote ? sampleRateHint : 0;
            request.inputs = new LinkedBlockingQueue<>();
            request.audioQueue = new ConcurrentLinkedQueue<>();
        }
        cancelActive();
        synchronized (lock) {
            if (released) {
                deliver(callback, "error", "语音引擎已关闭");
                return;
            }
            active = request;
        }
        Log.d(TAG, "queue begin " + normalizedEngine
                + (remote ? " sampleRate=" + sampleRateHint : ""));
        try {
            worker.execute(() -> runSpeechQueue(request));
        } catch (RejectedExecutionException error) {
            complete(request, "error", "语音引擎已关闭");
        }
    }

    /**
     * Append the next already-chunked text piece to an open local session.
     * A tiny first sentence can be sent early; later pieces can be larger.
     */
    public void appendSpeechQueueText(String id, String text) {
        String piece = text == null ? "" : text.trim();
        if (piece.isEmpty()) return;
        synchronized (lock) {
            SpeakRequest request = queuedRequest(id);
            if (request == null || "pc_stream".equals(request.engine)) return;
            int room = MAX_SESSION_CHARS - request.queuedChars;
            if (room <= 0) return;
            piece = prepareSpeechText(piece);
            if (piece.length() > room) piece = piece.substring(0, room);
            if (piece.trim().isEmpty()) return;
            request.queuedChars += piece.length();
            request.inputs.add(SessionInput.textInput(piece));
        }
    }

    /**
     * Append a PCM16 mono slice from the linked PC's NDJSON audio stream.
     * The pieces are decoded once and written back-to-back to one AudioTrack.
     */
    public void appendSpeechQueuePcm(String id, String pcmBase64) {
        SpeakRequest request;
        short[] samples;
        try {
            synchronized (lock) {
                request = queuedRequest(id);
                if (request == null || !"pc_stream".equals(request.engine)) return;
                int rate = request.sampleRate;
                byte[] raw = Base64.decode(String.valueOf(pcmBase64), Base64.DEFAULT);
                if (raw.length < 2 || (raw.length & 1) != 0) {
                    throw new IllegalArgumentException("电脑端没有返回有效语音");
                }
                int remaining = rate * MAX_SPEECH_SECONDS - request.queuedSamples;
                if (remaining <= 0) return;
                int count = Math.min(raw.length / 2, remaining);
                samples = new short[count];
                for (int i = 0; i < count; i += 1) {
                    samples[i] = (short) ((raw[i * 2] & 0xff) | (raw[i * 2 + 1] << 8));
                }
                request.queuedSamples += count;
                request.inputs.add(SessionInput.pcmInput(samples));
            }
        } catch (Throwable error) {
            synchronized (lock) {
                request = queuedRequest(id);
                if (request != null) request.inputs.add(SessionInput.errorInput(error));
            }
        }
    }

    /** Close the input side; playback finishes only after all buffered PCM ends. */
    public void finishSpeechQueue(String id) {
        synchronized (lock) {
            SpeakRequest request = queuedRequest(id);
            if (request != null) request.inputs.add(SessionInput.finishInput());
        }
    }

    private SpeakRequest queuedRequest(String id) {
        SpeakRequest request = active;
        if (request == null || request.completed || request.canceled) return null;
        if (!request.queued || request.id == null || !request.id.equals(String.valueOf(id))) {
            return null;
        }
        return request;
    }

    /**
     * Synthesis thread for a session.  The offline engine is still used by
     * only this thread.  It can synthesize piece N+1 into the audio FIFO while
     * the separate playback thread is still playing piece N.
     */
    private void runSpeechQueue(SpeakRequest request) {
        final boolean remote = "pc_stream".equals(request.engine);
        final ConcurrentLinkedQueue<short[]> audio = request.audioQueue;
        Thread playback = null;
        try {
            if (!isActive(request) || request.canceled) return;
            OfflineTts engine = null;
            int rate;
            if (remote) {
                rate = request.sampleRate;
                deliver(request.callback, "loading", "电脑端语音流已连接");
                Log.d(TAG, "queue remote ready sampleRate=" + rate);
            } else {
                deliver(request.callback, "loading", "正在准备语音模型");
                boolean needsLoad;
                synchronized (lock) {
                    needsLoad = offlineTts == null || !request.engine.equals(loadedEngine);
                }
                engine = ensureEngine(request.engine);
                if (!isActive(request) || request.canceled) return;
                rate = engine.sampleRate();
                if (rate <= 0) rate = 22050;
                synchronized (lock) { request.sampleRate = rate; }
                Log.d(TAG, "queue generate engine=" + request.engine + " rate=" + rate);
            }
            final int playbackRate = rate;
            playback = new Thread(() -> playQueuedSession(request, audio, playbackRate),
                    "BigFatFishTTS-queue-play");
            playback.start();
            int maxSamples = rate * MAX_SPEECH_SECONDS;
            int[] total = {0};
            while (isActive(request) && !request.canceled) {
                SessionInput input = request.inputs.take();
                if (input.kind == SessionInput.WAKE) continue;
                if (input.kind == SessionInput.FINISH) break;
                if (input.kind == SessionInput.ERROR) {
                    throw input.error == null ? new IOException("语音流失败") : input.error;
                }
                if (input.kind == SessionInput.PCM) {
                    if (!remote) continue;
                    audio.add(input.pcm);
                    Log.d(TAG, "queue pcm chunk samples=" + input.pcm.length
                            + " queued=" + (total[0] += input.pcm.length));
                    continue;
                }
                if (remote || input.value == null || input.value.isEmpty()) continue;
                Log.d(TAG, "queue text piece chars=" + input.value.length()
                        + " totalChars=" + request.queuedChars);
                final OfflineTts activeEngine = engine;
                Function1<float[], Integer> callback = new Function1<float[], Integer>() {
                    @Override
                    public Integer invoke(float[] samples) {
                        if (samples == null || samples.length == 0) {
                            return isActive(request) && !request.canceled ? 1 : 0;
                        }
                        if (!isActive(request) || request.canceled) return 0;
                        int already = total[0];
                        if (already >= maxSamples) return 0;
                        int count = Math.min(samples.length, maxSamples - already);
                        short[] pcm = new short[count];
                        for (int i = 0; i < count; i++) {
                            float value = samples[i];
                            if (value > 1f) value = 1f;
                            if (value < -1f) value = -1f;
                            pcm[i] = (short) (value * 32767f);
                        }
                        total[0] += count;
                        audio.add(pcm);
                        return count < samples.length || total[0] >= maxSamples ? 0 : 1;
                    }
                };
                activeEngine.generateWithCallback(input.value, 0, request.speed, callback);
                Log.d(TAG, "queue piece generated totalSamples=" + total[0]);
            }
            if (!isActive(request)) {
                audio.add(END_OF_AUDIO);
                joinQuietly(playback);
                return;
            }
            audio.add(END_OF_AUDIO);
            joinQuietly(playback);
            if (isActive(request)) {
                if (request.playbackError != null) {
                    complete(request, "error", friendlyError(request.playbackError));
                } else if (request.canceled) {
                    complete(request, "error", "语音播放已中断");
                } else {
                    complete(request, "done", "");
                }
            }
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
            request.canceled = true;
            audio.add(END_OF_AUDIO);
            stopActiveTrackFor(request);
            joinQuietly(playback);
            if (isActive(request)) complete(request, "error", "语音引擎已关闭");
        } catch (Throwable error) {
            Log.e(TAG, "queued TTS failed", error);
            request.canceled = true;
            if (request.playbackError == null) request.playbackError = error;
            audio.add(END_OF_AUDIO);
            stopActiveTrackFor(request);
            joinQuietly(playback);
            if (isActive(request)) complete(request, "error", friendlyError(error));
        }
    }

    private void runRemotePcm(SpeakRequest request, short[] samples, int sampleRate) {
        ConcurrentLinkedQueue<short[]> queue = new ConcurrentLinkedQueue<>();
        queue.add(samples);
        queue.add(END_OF_AUDIO);
        try {
            if (!isActive(request)) return;
            deliver(request.callback, "loading", "电脑端已合成，正在播放");
            playStream(request, queue, sampleRate);
            if (isActive(request)) {
                if (request.playbackError != null) {
                    complete(request, "error", friendlyError(request.playbackError));
                } else if (request.canceled) {
                    complete(request, "error", "语音播放已中断");
                } else {
                    complete(request, "done", "");
                }
            }
        } catch (Throwable error) {
            Log.e(TAG, "remote PCM playback failed", error);
            request.canceled = true;
            stopActiveTrackFor(request);
            if (isActive(request)) complete(request, "error", friendlyError(error));
        }
    }

    /**
     * Load (extract and construct) an engine without speaking.  The worker
     * keeps only the most recently chosen engine resident.  The callback gets
     * "loading" then "ready" (or "error"); callers that do not need progress
     * updates may pass null.
     */
    public void prepare(String engine, Callback callback) {
        prepare(engine, "", callback);
    }

    public void prepare(String engine, String voice, Callback callback) {
        final String normalizedEngine = normalizeEngine(engine);
        final String modelEngine = effectiveEngine(normalizedEngine,
                normalizeVoice(normalizedEngine, voice));
        boolean readyNow;
        synchronized (lock) {
            if (released) {
                deliver(callback, "error", "语音引擎已关闭");
                return;
            }
            readyNow = offlineTts != null && modelEngine.equals(loadedEngine);
        }
        if (readyNow) {
            deliver(callback, "ready", normalizedEngine);
            return;
        }
        deliver(callback, "loading", "正在加载语音模型");
        Log.d(TAG, "prepare " + modelEngine);
        try {
            worker.execute(() -> runPrepare(modelEngine, normalizedEngine, callback));
        } catch (RejectedExecutionException error) {
            deliver(callback, "error", "语音引擎已关闭");
        }
    }

    private void runPrepare(String modelEngine, String reportedEngine, Callback callback) {
        try {
            if (isReleased()) throw new IOException("语音引擎已关闭");
            ensureEngine(modelEngine);
            Log.d(TAG, "prepare ready " + modelEngine);
            deliver(callback, "ready", reportedEngine);
        } catch (Throwable error) {
            Log.e(TAG, "TTS preload failed", error);
            deliver(callback, "error", friendlyError(error));
        }
    }

    public void stop() {
        cancelActive();
    }

    /** Pause the current playback (or a request that is still being synthesized). */
    public void pause() {
        synchronized (lock) {
            SpeakRequest request = active;
            if (request == null || request.completed) return;
            request.paused = true;
            if (activeTrack != null && (!request.queued || request.playbackStarted)) {
                try {
                    activeTrack.pause();
                } catch (Throwable ignored) {
                }
            }
        }
    }

    /** Resume the current playback after pause(). */
    public void resume() {
        SpeakRequest request;
        boolean announce = false;
        synchronized (lock) {
            request = active;
            if (request == null || request.completed) return;
            request.paused = false;
            if (activeTrack != null) {
                try {
                    activeTrack.play();
                    request.playbackStarted = true;
                    if (!request.playingAnnounced) {
                        request.playingAnnounced = true;
                        announce = true;
                    }
                } catch (Throwable ignored) {
                }
            }
        }
        if (announce) deliver(request.callback, "playing", "");
    }

    public void release() {
        synchronized (lock) {
            if (released) return;
            released = true;
        }
        cancelActive();
        try {
            worker.execute(this::releaseEngine);
        } catch (Throwable ignored) {
        }
        // Let the cleanup task above run after any in-flight synthesis has
        // observed the cancellation, then stop accepting new requests.
        worker.shutdown();
    }

    private void releaseEngine() {
        OfflineTts engine;
        synchronized (lock) {
            engine = offlineTts;
            offlineTts = null;
            loadedEngine = null;
        }
        if (engine != null) {
            try {
                engine.release();
            } catch (Throwable ignored) {
            }
        }
    }

    private String normalizeEngine(String engine) {
        String value = engine == null ? "" : engine.trim().toLowerCase(Locale.ROOT);
        if ("melotts".equals(value) || "piper".equals(value)) {
            return value;
        }
        return "piper";
    }

    private String normalizeVoice(String engine, String voice) {
        if (!"melotts".equals(engine)) return "";
        String value = voice == null ? "" : voice.trim().toUpperCase(Locale.ROOT);
        if ("EN_FEMALE".equals(value) || "EN".equals(value)
                || "EN_US".equals(value) || "EN-US".equals(value)) {
            return "EN_FEMALE";
        }
        return "ZH_FEMALE";
    }

    /** A voice that needs different model weights is a separate load key. */
    private String effectiveEngine(String engine, String voice) {
        if ("melotts".equals(engine) && "EN_FEMALE".equals(voice)) return "melotts_en";
        return engine;
    }

    private float speedFromRate(float rate) {
        float speed = 1.0f + Math.max(-10f, Math.min(10f, rate)) * 0.05f;
        return Math.max(0.5f, Math.min(1.5f, speed));
    }

    private String prepareSpeechText(String text) {
        String value = text == null ? "" : text.trim();
        value = value.replace("\r", " ");
        if (value.length() > MAX_TEXT_CHARS) {
            int cut = value.lastIndexOf('。', MAX_TEXT_CHARS);
            if (cut < MAX_TEXT_CHARS / 2) cut = value.lastIndexOf('.', MAX_TEXT_CHARS);
            if (cut < MAX_TEXT_CHARS / 2) cut = MAX_TEXT_CHARS;
            value = value.substring(0, Math.max(1, cut + 1));
        }
        return value;
    }

    private void cancelActive() {
        SpeakRequest old;
        AudioTrack track;
        synchronized (lock) {
            old = active;
            active = null;
            if (old != null) {
                old.canceled = true;
                // A session may be waiting for the next streaming piece.
                // Wake it so its worker can observe the cancellation and let
                // the following request run instead of blocking the executor.
                if (old.inputs != null) old.inputs.offer(SessionInput.wakeInput());
            }
            track = activeTrack;
            activeTrack = null;
        }
        if (track != null) releaseTrack(track);
        if (old != null) finish(old, "done", "cancelled");
    }

    private boolean isActive(SpeakRequest request) {
        synchronized (lock) {
            return active == request && !request.completed;
        }
    }

    private boolean isReleased() {
        synchronized (lock) {
            return released;
        }
    }

    private void complete(SpeakRequest request, String event, String detail) {
        synchronized (lock) {
            if (active == request) active = null;
        }
        finish(request, event, detail);
    }

    private void finish(SpeakRequest request, String event, String detail) {
        synchronized (request) {
            if (request.completed) return;
            request.completed = true;
        }
        deliver(request.callback, event, detail);
    }

    private void deliver(Callback callback, String event, String detail) {
        if (callback == null) return;
        try {
            callback.onEvent(event, detail == null ? "" : detail);
        } catch (Throwable ignored) {
        }
    }

    private void runOffline(SpeakRequest request) {
        ConcurrentLinkedQueue<short[]> queue = new ConcurrentLinkedQueue<>();
        Thread playback = null;
        try {
            if (!isActive(request)) return;
            boolean needsLoad;
            synchronized (lock) {
                needsLoad = offlineTts == null || !request.engine.equals(loadedEngine);
            }
            if (needsLoad) deliver(request.callback, "loading", "正在准备语音模型");
            OfflineTts engine = ensureEngine(request.engine);
            if (!isActive(request)) return;

            int sampleRate = engine.sampleRate();
            if (sampleRate <= 0) sampleRate = 22050;
            final int rate = sampleRate;
            final int maxSamples = rate * MAX_SPEECH_SECONDS;
            final AtomicInteger total = new AtomicInteger();

            playback = new Thread(() -> playStream(request, queue, rate), "BigFatFishTTS-play");
            playback.start();
            Log.d(TAG, "generate streaming engine=" + request.engine
                    + " chars=" + request.text.length() + " rate=" + rate);

            Function1<float[], Integer> callback = new Function1<float[], Integer>() {
                @Override
                public Integer invoke(float[] samples) {
                    if (samples == null || samples.length == 0) {
                        return isActive(request) && !request.canceled ? 1 : 0;
                    }
                    if (!isActive(request) || request.canceled) return 0;
                    int already = total.get();
                    if (already >= maxSamples) return 0;
                    int count = Math.min(samples.length, maxSamples - already);
                    short[] pcm = new short[count];
                    for (int i = 0; i < count; i++) {
                        float value = samples[i];
                        if (value > 1f) value = 1f;
                        if (value < -1f) value = -1f;
                        pcm[i] = (short) (value * 32767f);
                    }
                    total.addAndGet(count);
                    queue.add(pcm);
                    Log.d(TAG, "stream chunk samples=" + count + " total=" + total.get());
                    return count < samples.length || total.get() >= maxSamples ? 0 : 1;
                }
            };
            engine.generateWithCallback(request.text, 0, request.speed, callback);
            Log.d(TAG, "generated streaming engine=" + request.engine
                    + " samples=" + total.get() + " rate=" + rate);

            queue.add(END_OF_AUDIO);
            playback.join();
            if (isActive(request)) {
                if (request.playbackError != null) {
                    complete(request, "error", friendlyError(request.playbackError));
                } else if (request.canceled) {
                    complete(request, "error", "语音播放已中断");
                } else {
                    complete(request, "done", "");
                }
            }
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
            request.canceled = true;
            queue.add(END_OF_AUDIO);
            stopActiveTrackFor(request);
            joinQuietly(playback);
            if (isActive(request)) complete(request, "error", "语音引擎已关闭");
        } catch (Throwable error) {
            Log.e(TAG, "offline TTS failed", error);
            request.canceled = true;
            queue.add(END_OF_AUDIO);
            stopActiveTrackFor(request);
            joinQuietly(playback);
            if (isActive(request)) complete(request, "error", friendlyError(error));
        }
    }

    /**
     * Playback thread.  The synthesis callback only converts and enqueues
     * samples; it never waits for playback.  A blocking-mode AudioTrack streams
     * the queue as soon as its first chunk arrives.  Completion is inferred
     * from the playback head so "done" fires after the last buffered frame has
     * actually played, not as soon as it has been written.
     */
    private void playStream(SpeakRequest request, ConcurrentLinkedQueue<short[]> queue, int sampleRate) {
        AudioTrack track = null;
        int writtenFrames = 0;
        boolean endOfStream = false;
        try {
            while (isActive(request) && !request.canceled) {
                short[] chunk = queue.poll();
                if (chunk == null) {
                    SystemClock.sleep(5);
                    continue;
                }
                if (chunk.length == 0) {
                    endOfStream = true;
                    break;
                }
                if (track == null) {
                    AudioTrack created = createAudioTrack(sampleRate, request.volume);
                    boolean announce = false;
                    synchronized (lock) {
                        if (active != request || request.completed || request.canceled) {
                            releaseTrack(created);
                            return;
                        }
                        activeTrack = created;
                        track = created;
                        if (!request.paused) {
                            created.play();
                            request.playbackStarted = true;
                            if (!request.playingAnnounced) {
                                request.playingAnnounced = true;
                                announce = true;
                            }
                        }
                    }
                    if (announce) deliver(request.callback, "playing", "");
                    Log.d(TAG, "playing streaming engine=" + request.engine
                            + " sampleRate=" + sampleRate);
                }
                writePcm(track, chunk);
                writtenFrames += chunk.length;
            }

            if (endOfStream && isActive(request) && !request.canceled) {
                if (track == null) {
                    request.playbackError = new IllegalStateException("没有生成语音");
                    request.canceled = true;
                    if (request.inputs != null) request.inputs.offer(SessionInput.wakeInput());
                    return;
                }
                long lastTick = SystemClock.elapsedRealtime();
                long activeWaitMs = 0L;
                int headAtEnd = track.getPlaybackHeadPosition();
                long remainingFrames = Math.max(0, writtenFrames - headAtEnd);
                // Playback-head position normally drives completion.  As a
                // safety net for an audio sink that stops reporting position,
                // do not leave the JS promise (and preview button) pending
                // forever; pauses never consume this active-time budget.
                long fallbackMs = Math.max(1000L,
                        remainingFrames * 1000L / Math.max(1, sampleRate) + 1500L);
                while (isActive(request) && !request.canceled) {
                    if (track.getPlaybackHeadPosition() >= writtenFrames) break;
                    long now = SystemClock.elapsedRealtime();
                    if (!request.paused) activeWaitMs += now - lastTick;
                    lastTick = now;
                    if (activeWaitMs >= fallbackMs) {
                        Log.w(TAG, "playback-head wait timed out; finishing utterance");
                        break;
                    }
                    SystemClock.sleep(10);
                }
            }
        } catch (Throwable error) {
            Log.e(TAG, "audio playback failed", error);
            if (isActive(request)) request.playbackError = error;
            request.canceled = true;
        } finally {
            boolean releaseLocal = false;
            synchronized (lock) {
                // If activeTrack no longer points at this track, stop()/cancel
                // already took and released it; releasing twice can be unsafe.
                if (track != null && activeTrack == track) {
                    activeTrack = null;
                    releaseLocal = true;
                }
            }
            if (releaseLocal) releaseTrack(track);
        }
    }

    /**
     * Session playback thread.  All local sentences and all linked-PC PCM
     * slices enter this one FIFO and the same AudioTrack.  It waits for a
     * short 200 ms reservoir before starting so a slow sentence boundary does
     * not immediately starve the sink; after that writes are blocking and the
     * buffers overlap naturally.
     */
    private void playQueuedSession(SpeakRequest request,
                                    ConcurrentLinkedQueue<short[]> queue,
                                    int sampleRate) {
        AudioTrack track = null;
        int writtenFrames = 0;
        boolean endOfStream = false;
        boolean playbackStarted = false;
        int prebufferSamples = Math.max(1, sampleRate * PREBUFFER_MS / 1000);
        short[] pendingChunk = null;
        int pendingOffset = 0;
        try {
            while (isActive(request) && !request.canceled) {
                if (!playbackStarted && request.playbackStarted) playbackStarted = true;
                if (pendingChunk == null) {
                    pendingChunk = queue.poll();
                    if (pendingChunk == null) {
                        if (!playbackStarted && track != null && writtenFrames >= prebufferSamples) {
                            playbackStarted = startQueuedTrack(request, track);
                        }
                        SystemClock.sleep(4);
                        continue;
                    }
                    if (pendingChunk.length == 0) {
                        endOfStream = true;
                        break;
                    }
                    pendingOffset = 0;
                    if (track == null) {
                        AudioTrack created = createAudioTrack(sampleRate, request.volume);
                        synchronized (lock) {
                            if (active != request || request.completed || request.canceled) {
                                releaseTrack(created);
                                return;
                            }
                            activeTrack = created;
                            track = created;
                        }
                    }
                }
                if (!playbackStarted) {
                    // AudioTrack.write may accept only the free buffer space
                    // and return 0 while the track is still stopped.  Fill
                    // what fits; once full (or the 200 ms target is reached)
                    // call play() and let subsequent writes drain normally.
                    int written = track.write(pendingChunk, pendingOffset,
                            pendingChunk.length - pendingOffset);
                    if (written < 0) {
                        throw new IllegalStateException("无法播放语音 (" + written + ")");
                    }
                    if (written > 0) {
                        pendingOffset += written;
                        writtenFrames += written;
                        if (pendingOffset >= pendingChunk.length) pendingChunk = null;
                    }
                    if (!playbackStarted && (written == 0 || writtenFrames >= prebufferSamples)) {
                        playbackStarted = startQueuedTrack(request, track);
                        if (!playbackStarted) SystemClock.sleep(6);
                    }
                    continue;
                }
                int written = track.write(pendingChunk, pendingOffset,
                        pendingChunk.length - pendingOffset);
                if (written < 0) {
                    throw new IllegalStateException("无法播放语音 (" + written + ")");
                }
                if (written > 0) {
                    pendingOffset += written;
                    writtenFrames += written;
                    if (pendingOffset >= pendingChunk.length) pendingChunk = null;
                } else {
                    // A paused / momentarily full sink may return 0.  Never
                    // treat that as fatal or spin hot; resume or playback-head
                    // progress will make room again.
                    SystemClock.sleep(6);
                }
            }

            if (endOfStream && isActive(request) && !request.canceled) {
                if (track == null) {
                    request.playbackError = new IllegalStateException("没有生成语音");
                    request.canceled = true;
                    return;
                }
                if (!playbackStarted) {
                    playbackStarted = startQueuedTrack(request, track);
                }
                long lastTick = SystemClock.elapsedRealtime();
                long activeWaitMs = 0L;
                int headAtEnd = track.getPlaybackHeadPosition();
                long remainingFrames = Math.max(0, writtenFrames - headAtEnd);
                long fallbackMs = Math.max(1000L,
                        remainingFrames * 1000L / Math.max(1, sampleRate) + 1500L);
                while (isActive(request) && !request.canceled) {
                    if (track.getPlaybackHeadPosition() >= writtenFrames) break;
                    long now = SystemClock.elapsedRealtime();
                    if (!request.paused) activeWaitMs += now - lastTick;
                    lastTick = now;
                    if (activeWaitMs >= fallbackMs) {
                        Log.w(TAG, "queued playback-head wait timed out");
                        break;
                    }
                    SystemClock.sleep(6);
                }
            }
        } catch (Throwable error) {
            Log.e(TAG, "queued audio playback failed", error);
            if (isActive(request)) request.playbackError = error;
            request.canceled = true;
            if (request.inputs != null) request.inputs.offer(SessionInput.wakeInput());
        } finally {
            boolean releaseLocal = false;
            synchronized (lock) {
                if (track != null && activeTrack == track) {
                    activeTrack = null;
                    releaseLocal = true;
                }
            }
            if (releaseLocal) releaseTrack(track);
        }
    }

    /** Called only by playQueuedSession; returns whether the track is playing. */
    private boolean startQueuedTrack(SpeakRequest request, AudioTrack track) {
        boolean announce = false;
        synchronized (lock) {
            if (active != request || request.completed || request.canceled) return false;
            if (request.paused) return request.playbackStarted;
            if (!request.playbackStarted) {
                track.play();
                request.playbackStarted = true;
                if (!request.playingAnnounced) {
                    request.playingAnnounced = true;
                    announce = true;
                }
            }
        }
        if (announce) {
            deliver(request.callback, "playing", "");
            Log.d(TAG, "playing queued engine=" + request.engine
                    + " sampleRate=" + request.sampleRate);
        }
        return true;
    }

    private AudioTrack createAudioTrack(int sampleRate, float volume) {
        int minBuffer = AudioTrack.getMinBufferSize(
                sampleRate, AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT);
        if (minBuffer <= 0) throw new IllegalStateException("无法播放语音");
        // About 500 ms of 16-bit mono audio, but never below the device's
        // minimum.  Playback starts as soon as the first chunk is written;
        // this buffer only gives the generator some room to stay ahead.
        int bufferBytes = Math.max(minBuffer, Math.max(4096, sampleRate));
        AudioAttributes attributes = new AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_MEDIA)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                .build();
        AudioFormat format = new AudioFormat.Builder()
                .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                .setSampleRate(sampleRate)
                .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                .build();
        AudioTrack track = new AudioTrack.Builder()
                .setAudioAttributes(attributes)
                .setAudioFormat(format)
                .setTransferMode(AudioTrack.MODE_STREAM)
                .setBufferSizeInBytes(bufferBytes)
                .build();
        track.setVolume(volume);
        return track;
    }

    private void writePcm(AudioTrack track, short[] chunk) {
        writePcm(track, chunk, 0);
    }

    private void writePcm(AudioTrack track, short[] chunk, int start) {
        int offset = start;
        while (offset < chunk.length) {
            int n = track.write(chunk, offset, chunk.length - offset);
            if (n <= 0) throw new IllegalStateException("无法播放语音");
            offset += n;
        }
    }

    private void stopActiveTrackFor(SpeakRequest request) {
        AudioTrack track = null;
        synchronized (lock) {
            if (active == request && activeTrack != null) {
                track = activeTrack;
                activeTrack = null;
            }
        }
        if (track != null) releaseTrack(track);
    }

    private void releaseTrack(AudioTrack track) {
        try {
            track.stop();
        } catch (Throwable ignored) {
        }
        try {
            track.release();
        } catch (Throwable ignored) {
        }
    }

    private void joinQuietly(Thread thread) {
        if (thread == null) return;
        boolean interrupted = false;
        try {
            thread.join();
        } catch (InterruptedException error) {
            interrupted = true;
        }
        if (interrupted) Thread.currentThread().interrupt();
    }

    private String friendlyError(Throwable error) {
        String message = error.getMessage();
        if (message == null || message.isEmpty()) message = error.getClass().getSimpleName();
        if (message.length() > 220) message = message.substring(0, 220);
        return "语音合成失败：" + message;
    }

    /**
     * Worker-thread engine access.  The old engine is released before the new
     * one is constructed, so both models are never resident together.  The
     * lock is not held during model construction: stop()/pause()/prepare()
     * must stay responsive while a 70 MB engine is loading.
     */
    private OfflineTts ensureEngine(String engine) throws IOException {
        synchronized (lock) {
            if (released) throw new IOException("语音引擎已关闭");
            if (offlineTts != null && engine.equals(loadedEngine)) return offlineTts;
        }
        File baseDir = ensureEngineAssets(engine);
        OfflineTts old;
        synchronized (lock) {
            if (released) throw new IOException("语音引擎已关闭");
            old = offlineTts;
            offlineTts = null;
            loadedEngine = null;
        }
        if (old != null) {
            try {
                old.release();
            } catch (Throwable ignored) {
            }
        }
        OfflineTts built = buildEngine(engine, baseDir);
        synchronized (lock) {
            if (released) {
                try {
                    built.release();
                } catch (Throwable ignored) {
                }
                throw new IOException("语音引擎已关闭");
            }
            offlineTts = built;
            loadedEngine = engine;
            Log.d(TAG, "engine ready " + engine);
        }
        return built;
    }

    private OfflineTts buildEngine(String engine, File baseDir) {
        String base = baseDir.getAbsolutePath();
        OfflineTtsVitsModelConfig vits;
        String ruleFsts = "";
        if ("melotts".equals(engine) || "melotts_en".equals(engine)) {
            boolean english = "melotts_en".equals(engine);
            vits = new OfflineTtsVitsModelConfig(
                    base + (english ? "/model.onnx" : "/model.int8.onnx"),
                    base + "/lexicon.txt",
                    base + "/tokens.txt",
                    "",
                    english ? "" : base + "/dict",
                    0.667f, 0.8f, 1.0f);
            if (!english) {
                ruleFsts = base + "/new_heteronym.fst,"
                        + base + "/phone.fst,"
                        + base + "/date.fst,"
                        + base + "/number.fst";
            }
        } else {
            vits = new OfflineTtsVitsModelConfig(
                    base + "/zh_CN-huayan-medium.onnx",
                    "",
                    base + "/tokens.txt",
                    base + "/espeak-ng-data",
                    "",
                    0.667f, 0.8f, 1.0f);
        }
        OfflineTtsModelConfig modelConfig = new OfflineTtsModelConfig(
                vits,
                new OfflineTtsMatchaModelConfig(),
                new OfflineTtsKokoroModelConfig(),
                new OfflineTtsKittenModelConfig(),
                2,
                false,
                "cpu");
        OfflineTtsConfig config = new OfflineTtsConfig(
                modelConfig, ruleFsts, "", 1, 0.2f);
        // Null selects OfflineTts.newFromFile; paths above are files in
        // app-private storage already.
        Log.d(TAG, "load engine " + engine + " from " + baseDir.getAbsolutePath());
        return new OfflineTts(null, config);
    }

    private File ensureEngineAssets(String engine) throws IOException {
        File dir = new File(context.getFilesDir(), "tts/" + engine);
        File marker = new File(dir, ".ready");
        if (marker.isFile() && modelExists(dir, engine)) return dir;
        if (!dir.exists() && !dir.mkdirs()) {
            throw new IOException("无法创建语音模型目录");
        }
        AssetManager assets = context.getAssets();
        // The APK ships the MeloTTS bundle under assets/tts/melo, while the
        // engine id (and the app-private target directory) is "melotts".
        String assetEngine = "melotts".equals(engine) ? "melo"
                : ("melotts_en".equals(engine) ? "melo_en" : engine);
        copyAssetTree(assets, "tts/" + assetEngine, dir);
        if (!modelExists(dir, engine)) {
            throw new IOException("语音模型文件不完整");
        }
        String version = "";
        try {
            version = context.getPackageManager()
                    .getPackageInfo(context.getPackageName(), 0).versionName;
        } catch (Throwable ignored) {
        }
        try (FileOutputStream out = new FileOutputStream(marker)) {
            out.write(String.valueOf(version).getBytes(StandardCharsets.UTF_8));
        }
        Log.d(TAG, "assets ready: " + engine + " at " + dir.getAbsolutePath());
        return dir;
    }

    private boolean modelExists(File dir, String engine) {
        if ("melotts".equals(engine)) {
            return new File(dir, "model.int8.onnx").isFile()
                    && new File(dir, "tokens.txt").isFile()
                    && new File(dir, "lexicon.txt").isFile()
                    && new File(dir, "dict").isDirectory()
                    && new File(dir, "new_heteronym.fst").isFile();
        }
        if ("melotts_en".equals(engine)) {
            return new File(dir, "model.onnx").isFile()
                    && new File(dir, "tokens.txt").isFile()
                    && new File(dir, "lexicon.txt").isFile();
        }
        return new File(dir, "zh_CN-huayan-medium.onnx").isFile()
                && new File(dir, "tokens.txt").isFile()
                && new File(dir, "espeak-ng-data").isDirectory();
    }

    private void copyAssetTree(AssetManager assets, String assetPath, File dest)
            throws IOException {
        String[] children = assets.list(assetPath);
        if (children == null || children.length == 0) {
            File parent = dest.getParentFile();
            if (parent != null && !parent.exists()) parent.mkdirs();
            try (InputStream in = assets.open(assetPath);
                 OutputStream out = new FileOutputStream(dest)) {
                byte[] buffer = new byte[64 * 1024];
                int n;
                while ((n = in.read(buffer)) > 0) out.write(buffer, 0, n);
            }
            return;
        }
        if (!dest.exists() && !dest.mkdirs()) {
            throw new IOException("无法创建目录 " + dest.getName());
        }
        for (String child : children) {
            copyAssetTree(assets, assetPath + "/" + child, new File(dest, child));
        }
    }

    private static final class SpeakRequest {
        final long token;
        final String id;
        final String text;
        final String engine;
        final String voice;
        final float speed;
        final float volume;
        final Callback callback;
        volatile boolean completed;
        volatile boolean paused;
        volatile boolean canceled;
        volatile boolean playingAnnounced;
        volatile Throwable playbackError;
        volatile boolean queued;
        volatile boolean playbackStarted;
        volatile int sampleRate;
        int queuedChars;
        int queuedSamples;
        LinkedBlockingQueue<SessionInput> inputs;
        ConcurrentLinkedQueue<short[]> audioQueue;

        SpeakRequest(long token, String id, String text, String engine, String voice,
                     float speed, float volume, Callback callback) {
            this.token = token;
            this.id = id;
            this.text = text;
            this.engine = engine;
            this.voice = voice;
            this.speed = speed;
            this.volume = volume;
            this.callback = callback;
        }
    }

    /** Input message for a queued speech session. */
    private static final class SessionInput {
        static final int WAKE = 0;
        static final int TEXT = 1;
        static final int PCM = 2;
        static final int FINISH = 3;
        static final int ERROR = 4;
        final int kind;
        final String value;
        final short[] pcm;
        final Throwable error;

        private SessionInput(int kind, String text, short[] pcm, Throwable error) {
            this.kind = kind;
            this.value = text;
            this.pcm = pcm;
            this.error = error;
        }

        static SessionInput wakeInput() { return new SessionInput(WAKE, null, null, null); }
        static SessionInput textInput(String value) { return new SessionInput(TEXT, value, null, null); }
        static SessionInput pcmInput(short[] value) { return new SessionInput(PCM, null, value, null); }
        static SessionInput finishInput() { return new SessionInput(FINISH, null, null, null); }
        static SessionInput errorInput(Throwable value) { return new SessionInput(ERROR, null, null, value); }
    }
}
