package com.bigfatfish.mobile;

import android.content.Context;
import android.content.res.AssetManager;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.os.SystemClock;
import android.util.Log;

import com.k2fsa.sherpa.onnx.FeatureConfig;
import com.k2fsa.sherpa.onnx.OnlineModelConfig;
import com.k2fsa.sherpa.onnx.OnlineRecognizer;
import com.k2fsa.sherpa.onnx.OnlineRecognizerConfig;
import com.k2fsa.sherpa.onnx.OnlineRecognizerResult;
import com.k2fsa.sherpa.onnx.OnlineStream;
import com.k2fsa.sherpa.onnx.OnlineZipformer2CtcModelConfig;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayDeque;
import java.util.Arrays;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Local streaming Chinese speech input for the chat room.
 *
 * <p>The system SpeechRecognizer depends on whichever recognition service is
 * installed on the phone. Some phones (including this project's test device)
 * have no usable service, so a local sherpa-onnx streaming model keeps the
 * microphone button working without a network request or a third-party app.</p>
 *
 * <p>Audio is fed to {@link OnlineRecognizer} while the user is still speaking.
 * Partial transcripts are delivered through {@link Listener#onPartial(String)}
 * and the final transcript through {@link Listener#onResult(String, String)}.
 * Utterance boundaries are decided by the same small energy VAD that was used
 * for the previous offline recognizer so a long pause does not cut a sentence
 * short and a 30-second silence still times out.</p>
 */
final class LocalVoiceInput {
    interface Listener {
        void onPartial(String text);

        void onResult(String text, String error);
    }

    private static final String TAG = "BigFatFishAsr";
    private static final String ASSET_DIR = "asr/streaming-zipformer-small-ctc-zh";
    private static final String FILES_DIR = "asr/streaming-zipformer-small-ctc-zh";
    private static final String MODEL_MARKER =
            "streaming-zipformer-small-ctc-zh-int8-2025-04-01";
    private static final String[] MODEL_FILES = {
            "model.int8.onnx",
            "tokens.txt"
    };
    /** App-private caches from earlier voice releases; they are safe to drop. */
    private static final String[] LEGACY_MODEL_DIRS = {
            "asr/paraformer-zh-small"
    };

    private static final int SAMPLE_RATE = 16000;
    private static final int FRAME_SAMPLES = 320; // 20 ms
    private static final int PRE_ROLL_FRAMES = 15; // 300 ms before speech
    private static final int START_SPEECH_FRAMES = 2; // 40 ms above threshold
    private static final int END_SILENCE_MS = 900;
    private static final int MAX_SPEECH_MS = 30000;
    private static final int MAX_LISTEN_MS = 30000;
    private static final int PARTIAL_CHECK_MS = 90;
    private static final double INITIAL_NOISE_RMS = 180.0;
    private static final double MIN_NOISE_RMS = 60.0;
    private static final double MAX_NOISE_RMS = 700.0;
    private static final double MIN_START_RMS = 550.0;
    private static final double START_NOISE_FACTOR = 3.0;
    private static final double MIN_END_RMS = 400.0;
    private static final double END_NOISE_FACTOR = 1.9;

    private final Context context;
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final Object lock = new Object();
    private volatile AudioRecord audioRecord;
    private volatile long activeToken;
    private volatile boolean busy;
    private volatile boolean canceled;
    private volatile boolean released;
    private long nextToken;
    private OnlineRecognizer recognizer;

    LocalVoiceInput(Context context) {
        this.context = context.getApplicationContext();
    }

    /**
     * Start one utterance. Returns false if a previous utterance is still
     * closing or the manager has been released.
     */
    boolean start(Listener listener) {
        synchronized (lock) {
            if (released || busy) return false;
            busy = true;
            canceled = false;
            activeToken = ++nextToken;
            final long token = activeToken;
            worker.execute(() -> run(token, listener));
            return true;
        }
    }

    /**
     * Load the streaming model ahead of the first microphone tap. This runs on
     * the same worker as recognition so loading and decoding never race. Any
     * failure is retried synchronously when the user actually starts talking.
     */
    void prepare() {
        synchronized (lock) {
            if (released) return;
        }
        try {
            worker.execute(() -> {
                synchronized (lock) {
                    if (released) return;
                }
                try {
                    ensureRecognizer();
                } catch (Throwable failure) {
                    Log.w(TAG, "voice model preload failed", failure);
                }
            });
        } catch (Throwable ignored) {
        }
    }

    /** Stop recording and discard the pending result. */
    void stop() {
        AudioRecord record;
        synchronized (lock) {
            canceled = true;
            activeToken = 0;
            // Let the JS voice loop switch to the other microphone backend
            // immediately.  A late-finishing old run must not clear the new
            // session's busy flag (guarded by the token check in run()).
            busy = false;
            record = audioRecord;
        }
        if (record != null) {
            try {
                record.stop();
            } catch (Throwable ignored) {
            }
        }
    }

    /** Stop the worker and release the model after any in-flight work. */
    void release() {
        AudioRecord record;
        synchronized (lock) {
            if (released) return;
            released = true;
            canceled = true;
            activeToken = 0;
            record = audioRecord;
        }
        if (record != null) {
            try {
                record.stop();
            } catch (Throwable ignored) {
            }
        }
        try {
            worker.execute(this::releaseRecognizer);
        } catch (Throwable ignored) {
        }
        worker.shutdown();
    }

    private void run(long token, Listener listener) {
        String text = "";
        String error = "";
        try {
            if (isCanceled(token)) throw new CanceledException();
            ensureRecognizer();
            if (isCanceled(token)) throw new CanceledException();
            text = recordUtterance(token, listener);
            if (text.isEmpty()) error = "没有听清，请再说一次";
        } catch (CanceledException ignored) {
            // The JS layer has already settled this request when the user
            // turned the microphone button off.
        } catch (NoSpeechException ignored) {
            error = "没有检测到语音，请再说一次";
        } catch (Throwable failure) {
            Log.e(TAG, "voice input failed", failure);
            String message = failure.getMessage();
            error = message == null || message.trim().isEmpty()
                    ? "语音识别失败，请重试" : message;
        }

        boolean deliver;
        synchronized (lock) {
            deliver = !released && !canceled && activeToken == token;
            if (activeToken == token) {
                activeToken = 0;
                busy = false;
            }
        }
        if (deliver && listener != null) {
            listener.onResult(text, error);
        }
    }

    private boolean isCanceled(long token) {
        synchronized (lock) {
            return released || canceled || activeToken != token;
        }
    }

    private String recordUtterance(long token, Listener listener)
            throws IOException, CanceledException, NoSpeechException {
        int minBuffer = AudioRecord.getMinBufferSize(SAMPLE_RATE,
                AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT);
        if (minBuffer <= 0) {
            throw new IOException("录音失败，请检查麦克风");
        }
        int bufferSize = Math.max(minBuffer, FRAME_SAMPLES * 2 * 4);
        AudioRecord record = null;
        try {
            try {
                record = new AudioRecord(MediaRecorder.AudioSource.MIC, SAMPLE_RATE,
                        AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, bufferSize);
            } catch (Throwable failure) {
                throw new IOException("录音失败，请检查麦克风", failure);
            }
            if (record.getState() != AudioRecord.STATE_INITIALIZED) {
                throw new IOException("录音失败，请检查麦克风");
            }
            synchronized (lock) {
                if (released || canceled || activeToken != token) {
                    throw new CanceledException();
                }
                audioRecord = record;
            }
            try {
                record.startRecording();
                if (record.getRecordingState() != AudioRecord.RECORDSTATE_RECORDING) {
                    throw new IOException("录音失败，请检查麦克风");
                }
                return readSpeech(token, record, listener);
            } finally {
                synchronized (lock) {
                    if (audioRecord == record) audioRecord = null;
                }
                try {
                    record.stop();
                } catch (Throwable ignored) {
                }
            }
        } finally {
            if (record != null) {
                try {
                    record.release();
                } catch (Throwable ignored) {
                }
            }
        }
    }

    /**
     * Capture one spoken phrase using a small energy VAD. Audio from the
     * pre-roll onwards is pushed into the online recognizer as it arrives, so
     * the WebView can show temporary text while the user is still talking.
     */
    private String readSpeech(long token, AudioRecord record, Listener listener)
            throws IOException, CanceledException, NoSpeechException {
        short[] frame = new short[FRAME_SAMPLES];
        ArrayDeque<short[]> preRoll = new ArrayDeque<>();
        double noiseFloor = INITIAL_NOISE_RMS;
        int consecutiveStart = 0;
        int silenceFrames = 0;
        boolean speechStarted = false;
        long listenStarted = SystemClock.elapsedRealtime();
        long speechStartedAt = 0;
        long nextPartialAt = 0;
        String lastPartial = "";
        OnlineStream stream = null;

        try {
            while (true) {
                if (isCanceled(token)) throw new CanceledException();
                int read;
                try {
                    read = record.read(frame, 0, FRAME_SAMPLES, AudioRecord.READ_BLOCKING);
                } catch (IllegalStateException failure) {
                    if (isCanceled(token)) throw new CanceledException();
                    throw new IOException("录音失败，请检查麦克风", failure);
                }
                if (read < 0) {
                    if (isCanceled(token)) throw new CanceledException();
                    throw new IOException("录音失败，请检查麦克风");
                }
                if (read == 0) {
                    try {
                        Thread.sleep(5);
                    } catch (InterruptedException interrupted) {
                        Thread.currentThread().interrupt();
                        throw new CanceledException();
                    }
                    continue;
                }

                short[] chunk = Arrays.copyOf(frame, read);
                double rms = rms(chunk);
                if (!speechStarted) {
                    preRoll.addLast(chunk);
                    while (preRoll.size() > PRE_ROLL_FRAMES) preRoll.removeFirst();
                    if (SystemClock.elapsedRealtime() - listenStarted >= MAX_LISTEN_MS) {
                        throw new NoSpeechException();
                    }
                    double startThreshold = Math.max(MIN_START_RMS, noiseFloor * START_NOISE_FACTOR);
                    if (rms >= startThreshold) {
                        consecutiveStart += 1;
                        if (consecutiveStart >= START_SPEECH_FRAMES) {
                            speechStarted = true;
                            speechStartedAt = SystemClock.elapsedRealtime();
                            silenceFrames = 0;
                            stream = recognizer.createStream("");
                            for (short[] buffered : preRoll) {
                                feedStream(stream, buffered);
                            }
                            preRoll.clear();
                            nextPartialAt = speechStartedAt + PARTIAL_CHECK_MS;
                            lastPartial = maybeEmitPartial(token, stream, listener, lastPartial);
                        }
                    } else {
                        consecutiveStart = 0;
                        noiseFloor = Math.max(MIN_NOISE_RMS,
                                Math.min(MAX_NOISE_RMS, noiseFloor * 0.97 + rms * 0.03));
                    }
                    continue;
                }

                feedStream(stream, chunk);
                long now = SystemClock.elapsedRealtime();
                if (now >= nextPartialAt) {
                    nextPartialAt = now + PARTIAL_CHECK_MS;
                    lastPartial = maybeEmitPartial(token, stream, listener, lastPartial);
                }
                double endThreshold = Math.max(MIN_END_RMS, noiseFloor * END_NOISE_FACTOR);
                if (rms < endThreshold) {
                    silenceFrames += 1;
                } else {
                    silenceFrames = 0;
                }
                if (silenceFrames * 20 >= END_SILENCE_MS) break;
                if (now - speechStartedAt >= MAX_SPEECH_MS) break;
            }

            if (!speechStarted || stream == null) throw new NoSpeechException();
            stream.inputFinished();
            while (recognizer.isReady(stream)) recognizer.decode(stream);
            OnlineRecognizerResult result = recognizer.getResult(stream);
            return normalizeTranscript(result == null ? "" : result.getText());
        } finally {
            if (stream != null) {
                try {
                    stream.release();
                } catch (Throwable ignored) {
                }
            }
        }
    }

    private void feedStream(OnlineStream stream, short[] chunk) {
        float[] samples = new float[chunk.length];
        for (int i = 0; i < chunk.length; i += 1) {
            samples[i] = chunk[i] / 32768.0f;
        }
        stream.acceptWaveform(samples, SAMPLE_RATE);
        while (recognizer.isReady(stream)) recognizer.decode(stream);
    }

    private String maybeEmitPartial(long token, OnlineStream stream, Listener listener,
                                    String lastPartial) throws CanceledException {
        if (isCanceled(token)) throw new CanceledException();
        OnlineRecognizerResult result = recognizer.getResult(stream);
        String text = normalizeTranscript(result == null ? "" : result.getText());
        if (text.equals(lastPartial)) return lastPartial;
        if (listener != null) {
            try {
                listener.onPartial(text);
            } catch (Throwable ignored) {
            }
        }
        return text;
    }

    private static double rms(short[] samples) {
        if (samples.length == 0) return 0.0;
        double sum = 0.0;
        for (short sample : samples) {
            double value = sample;
            sum += value * value;
        }
        return Math.sqrt(sum / samples.length);
    }

    private static String normalizeTranscript(String raw) {
        if (raw == null) return "";
        String text = raw.trim().replaceAll("\\s+", " ");
        // Some streaming models return tokens separated by spaces. Join them
        // around CJK characters but keep English words separated.
        text = text.replaceAll("\\s+([\\u3400-\\u4dbf\\u4e00-\\u9fff])", "$1");
        text = text.replaceAll("([\\u3400-\\u4dbf\\u4e00-\\u9fff])\\s+", "$1");
        return text.trim();
    }

    private void ensureRecognizer() throws IOException {
        if (recognizer != null) return;
        long started = SystemClock.elapsedRealtime();
        File dir = ensureModelFiles();
        OnlineZipformer2CtcModelConfig ctc = new OnlineZipformer2CtcModelConfig();
        ctc.setModel(new File(dir, MODEL_FILES[0]).getAbsolutePath());

        OnlineModelConfig model = new OnlineModelConfig();
        model.setZipformer2Ctc(ctc);
        model.setTokens(new File(dir, MODEL_FILES[1]).getAbsolutePath());
        model.setNumThreads(2);
        model.setProvider("cpu");
        model.setDebug(false);

        OnlineRecognizerConfig config = new OnlineRecognizerConfig();
        config.setFeatConfig(new FeatureConfig());
        config.setModelConfig(model);
        config.setEnableEndpoint(false);
        try {
            recognizer = new OnlineRecognizer(null, config);
        } catch (Throwable failure) {
            throw new IOException("语音识别模型加载失败", failure);
        }
        Log.i(TAG, "local streaming ASR ready in "
                + (SystemClock.elapsedRealtime() - started) + " ms");
    }

    private File ensureModelFiles() throws IOException {
        File dir = new File(context.getFilesDir(), FILES_DIR);
        if (hasUsableModel(dir)) {
            cleanupLegacyModels();
            return dir;
        }
        if (!dir.exists() && !dir.mkdirs()) {
            throw new IOException("无法创建语音模型目录");
        }
        AssetManager assets = context.getAssets();
        for (String name : MODEL_FILES) {
            File target = new File(dir, name);
            File temp = new File(dir, name + ".part");
            try (InputStream in = assets.open(ASSET_DIR + "/" + name);
                 OutputStream out = new FileOutputStream(temp)) {
                byte[] buffer = new byte[64 * 1024];
                int count;
                while ((count = in.read(buffer)) > 0) {
                    out.write(buffer, 0, count);
                }
            }
            if (target.exists() && !target.delete()) {
                throw new IOException("无法更新语音模型文件");
            }
            if (!temp.renameTo(target)) {
                throw new IOException("无法保存语音模型文件");
            }
        }
        if (!hasAllModelFiles(dir)) {
            throw new IOException("语音模型文件不完整");
        }
        try (FileOutputStream marker = new FileOutputStream(new File(dir, ".ready"))) {
            marker.write(MODEL_MARKER.getBytes(StandardCharsets.UTF_8));
        }
        Log.i(TAG, "extracted local ASR model to " + dir.getAbsolutePath());
        cleanupLegacyModels();
        return dir;
    }

    private static boolean hasUsableModel(File dir) {
        if (!hasAllModelFiles(dir)) return false;
        File marker = new File(dir, ".ready");
        if (!marker.isFile()) return false;
        try (FileInputStream in = new FileInputStream(marker)) {
            byte[] raw = new byte[(int) Math.min(marker.length(), 256)];
            int read = 0;
            int count;
            while (read < raw.length && (count = in.read(raw, read, raw.length - read)) > 0) {
                read += count;
            }
            return MODEL_MARKER.equals(new String(raw, 0, read, StandardCharsets.UTF_8));
        } catch (IOException failure) {
            return false;
        }
    }

    private static boolean hasAllModelFiles(File dir) {
        if (!dir.isDirectory()) return false;
        for (String name : MODEL_FILES) {
            if (!new File(dir, name).isFile()) return false;
        }
        return true;
    }

    private void cleanupLegacyModels() {
        for (String legacy : LEGACY_MODEL_DIRS) {
            deleteRecursively(new File(context.getFilesDir(), legacy));
        }
    }

    private static void deleteRecursively(File file) {
        if (file == null || !file.exists()) return;
        if (file.isDirectory()) {
            File[] children = file.listFiles();
            if (children != null) {
                for (File child : children) deleteRecursively(child);
            }
        }
        // Best effort: these are app-private caches, so failures are harmless.
        //noinspection ResultOfMethodCallIgnored
        file.delete();
    }

    private void releaseRecognizer() {
        OnlineRecognizer current = recognizer;
        recognizer = null;
        if (current != null) {
            try {
                current.release();
            } catch (Throwable ignored) {
            }
        }
    }

    private static final class CanceledException extends Exception {
    }

    private static final class NoSpeechException extends Exception {
    }
}
