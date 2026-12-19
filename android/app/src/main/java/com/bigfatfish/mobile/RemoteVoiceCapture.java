package com.bigfatfish.mobile;

import android.content.Context;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.os.SystemClock;
import android.util.Base64;
import android.util.Log;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.util.ArrayDeque;
import java.util.Arrays;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Captures one phone utterance as mono PCM16 for the paired PC's FunASR.
 *
 * <p>The built-in local recognizer keeps its own streaming sherpa model. This
 * recorder deliberately does NOT load or invoke that model: when link mode is
 * active and the PC advertises FunASR, the phone is only a microphone and the
 * PC's /api/link/asr route performs recognition. The same light energy VAD and
 * 30-second upper bound prevent sending silence or unbounded audio.</p>
 */
final class RemoteVoiceCapture {
    interface Listener {
        void onResult(String pcmBase64, String error);
    }

    private static final String TAG = "BigFatFishRemoteAsr";
    private static final int SAMPLE_RATE = 16000;
    private static final int FRAME_SAMPLES = 320;
    private static final int PRE_ROLL_FRAMES = 15;
    private static final int START_SPEECH_FRAMES = 2;
    private static final int END_SILENCE_MS = 900;
    private static final int MAX_SPEECH_MS = 30000;
    private static final int MAX_LISTEN_MS = 30000;
    private static final double INITIAL_NOISE_RMS = 180.0;
    private static final double MIN_NOISE_RMS = 60.0;
    private static final double MAX_NOISE_RMS = 700.0;
    private static final double MIN_START_RMS = 550.0;
    private static final double START_NOISE_FACTOR = 3.0;
    private static final double MIN_END_RMS = 400.0;
    private static final double END_NOISE_FACTOR = 1.9;

    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final Object lock = new Object();
    private volatile AudioRecord audioRecord;
    private volatile long activeToken;
    private volatile boolean busy;
    private volatile boolean canceled;
    private volatile boolean released;
    private long nextToken;

    RemoteVoiceCapture(Context context) {
        // Keep the application context convention for parity with LocalVoiceInput.
        context.getApplicationContext();
    }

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

    void stop() {
        AudioRecord record;
        synchronized (lock) {
            canceled = true;
            activeToken = 0;
            // Release the logical busy slot immediately on cancel.  The old
            // worker may still be unwinding from AudioRecord.stop(); start()
            // gets a fresh token, and the old run() must not clear its busy
            // flag when it finally exits (see token check below).
            busy = false;
            record = audioRecord;
        }
        if (record != null) {
            try { record.stop(); } catch (Throwable ignored) { }
        }
    }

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
            try { record.stop(); } catch (Throwable ignored) { }
        }
        worker.shutdown();
    }

    private void run(long token, Listener listener) {
        String encoded = "";
        String error = "";
        try {
            byte[] pcm = record(token);
            if (pcm.length < 2) error = "没有听清，请再说一次";
            else encoded = Base64.encodeToString(pcm, Base64.NO_WRAP);
        } catch (CanceledException ignored) {
            // Not an error to show to the user.  Still fall through to the
            // state cleanup below; an early return here used to leave busy
            // true forever after closing the microphone during capture, so
            // every later switch back to FunASR (PC端) said “语音输入正忙”.
        } catch (NoSpeechException ignored) {
            error = "没有检测到语音，请再说一次";
        } catch (Throwable failure) {
            Log.e(TAG, "remote voice capture failed", failure);
            String message = failure.getMessage();
            error = message == null || message.trim().isEmpty()
                    ? "录音失败，请检查麦克风" : message;
        }
        boolean deliver;
        synchronized (lock) {
            deliver = !released && !canceled && activeToken == token;
            // stop() already freed busy for a newer session; an older worker
            // exiting late must never clear the new session's busy flag.
            if (activeToken == token) {
                activeToken = 0;
                busy = false;
            }
        }
        if (deliver && listener != null) listener.onResult(encoded, error);
    }

    private boolean isCanceled(long token) {
        synchronized (lock) {
            return released || canceled || activeToken != token;
        }
    }

    private byte[] record(long token)
            throws IOException, CanceledException, NoSpeechException {
        int minBuffer = AudioRecord.getMinBufferSize(SAMPLE_RATE,
                AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT);
        if (minBuffer <= 0) throw new IOException("录音失败，请检查麦克风");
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
                if (released || canceled || activeToken != token) throw new CanceledException();
                audioRecord = record;
            }
            try {
                record.startRecording();
                if (record.getRecordingState() != AudioRecord.RECORDSTATE_RECORDING) {
                    throw new IOException("录音失败，请检查麦克风");
                }
                return readUtterance(token, record);
            } finally {
                synchronized (lock) {
                    if (audioRecord == record) audioRecord = null;
                }
                try { record.stop(); } catch (Throwable ignored) { }
            }
        } finally {
            if (record != null) {
                try { record.release(); } catch (Throwable ignored) { }
            }
        }
    }

    private byte[] readUtterance(long token, AudioRecord record)
            throws IOException, CanceledException, NoSpeechException {
        short[] frame = new short[FRAME_SAMPLES];
        ArrayDeque<short[]> preRoll = new ArrayDeque<>();
        ByteArrayOutputStream audio = new ByteArrayOutputStream();
        double noiseFloor = INITIAL_NOISE_RMS;
        int consecutiveStart = 0;
        int silenceFrames = 0;
        boolean speechStarted = false;
        long listenStarted = SystemClock.elapsedRealtime();
        long speechStartedAt = 0;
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
                try { Thread.sleep(5); } catch (InterruptedException interrupted) {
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
                        for (short[] buffered : preRoll) appendPcm(audio, buffered);
                        preRoll.clear();
                    }
                } else {
                    consecutiveStart = 0;
                    noiseFloor = Math.max(MIN_NOISE_RMS,
                            Math.min(MAX_NOISE_RMS, noiseFloor * 0.97 + rms * 0.03));
                }
                continue;
            }
            appendPcm(audio, chunk);
            long now = SystemClock.elapsedRealtime();
            double endThreshold = Math.max(MIN_END_RMS, noiseFloor * END_NOISE_FACTOR);
            if (rms < endThreshold) silenceFrames += 1;
            else silenceFrames = 0;
            if (silenceFrames * 20 >= END_SILENCE_MS) break;
            if (now - speechStartedAt >= MAX_SPEECH_MS) break;
        }
        if (!speechStarted || audio.size() < 2) throw new NoSpeechException();
        return audio.toByteArray();
    }

    private static void appendPcm(ByteArrayOutputStream out, short[] samples) {
        for (short sample : samples) {
            out.write(sample & 0xff);
            out.write((sample >>> 8) & 0xff);
        }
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

    private static final class CanceledException extends Exception { }

    private static final class NoSpeechException extends Exception { }
}
