# -*- coding: utf-8 -*-
"""Independent FunASR streaming ASR service for BigFatFish.

All model/cache files live in the v2.0 service deployment directory
(``FunASRsound`` next to the program, or ``FUNASR_HOME``).
The main pet program only calls this local HTTP service; it never imports
funasr, modelscope or torch.
"""
from __future__ import annotations

import argparse
import base64
import ctypes
import json
import os
import queue
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import numpy as np
import sounddevice as sd

def _default_home() -> Path:
    beside = Path(__file__).resolve().parents[2] / "FunASRsound"
    if beside.is_dir():
        return beside
    pet = Path(r"E:\Program\PetProgram\FunASRsound")
    return pet if pet.is_dir() else beside

HOME = Path(os.environ.get("FUNASR_HOME", "") or _default_home())
PORT = 50122
SAMPLE_RATE = 16000
BLOCK = 1600
CHUNK_SIZE = [0, 10, 5]
CHUNK_SAMPLES = 9600  # 600 ms
SEGMENT_SILENCE = 0.75

MODEL = None
READY = threading.Event()
SESSION_LOCK = threading.Lock()
SESSION_STOP = threading.Event()
INPUT_DEVICE = None
INPUT_NAME = ""
LOG_LOCK = threading.Lock()


def log(message: str) -> None:
    try:
        path = HOME / "logs" / "funasr.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        with LOG_LOCK:
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {message}\n")
    except OSError:
        pass


def minimize_console() -> None:
    try:
        hwnd = ctypes.windll.user32.GetConsoleWindow()
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 6)
    except Exception:
        pass


def detect_default_input() -> int | None:
    """Read the input device Windows is currently using."""
    global INPUT_DEVICE, INPUT_NAME
    try:
        default = sd.default.device[0]
    except Exception:
        default = None
    try:
        if default is not None:
            info = sd.query_devices(int(default))
            if int(info.get("max_input_channels", 0)) > 0:
                INPUT_DEVICE = int(default)
                INPUT_NAME = str(info.get("name", ""))
                log(f"system default input={INPUT_DEVICE} name={INPUT_NAME}")
                return INPUT_DEVICE
    except Exception:
        pass
    try:
        info = sd.query_devices(kind="input")
        INPUT_NAME = str(info.get("name", ""))
        INPUT_DEVICE = default
        log(f"system default input={INPUT_DEVICE} name={INPUT_NAME}")
        return INPUT_DEVICE
    except Exception as exc:
        log(f"default input detection failed: {exc}")
    return None


def pick_input(forced: str) -> int | None:
    # Device selection was removed from the pet UI; always use the device
    # Windows selected when the service started.
    return INPUT_DEVICE


def load_model() -> None:
    global MODEL
    from funasr import AutoModel
    model_name = os.environ.get("FUNASR_MODEL", "paraformer-zh-streaming")
    log(f"loading model={model_name}")
    MODEL = AutoModel(model=model_name, device="cpu", disable_update=True)
    log("model loaded")
    READY.set()
    minimize_console()


def json_line(handler: BaseHTTPRequestHandler, payload: dict) -> None:
    handler.wfile.write(
        (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
    handler.wfile.flush()


def _result_text(result) -> str:
    try:
        if isinstance(result, list) and result:
            return str(result[0].get("text", "") or "").strip()
        if isinstance(result, dict):
            return str(result.get("text", "") or "").strip()
    except Exception:
        pass
    return ""


def transcribe_pcm(pcm_bytes: bytes, sample_rate: int = 16000) -> str:
    """Transcribe one captured phone utterance using the loaded streaming model.

    AutoModel.generate keeps decoder state in a per-utterance ``cache``.  The
    live PC microphone loop and this request path therefore share SESSION_LOCK
    and never interleave one cache/chunk stream with another.
    """
    if not READY.is_set() or MODEL is None:
        raise RuntimeError("FunASR 模型尚未就绪")
    if int(sample_rate) != SAMPLE_RATE:
        raise ValueError("unsupported_sample_rate")
    if not pcm_bytes or len(pcm_bytes) < 2 or len(pcm_bytes) % 2:
        raise ValueError("invalid_audio")
    if len(pcm_bytes) > SAMPLE_RATE * 2 * 35:
        raise ValueError("audio_too_large")
    if not SESSION_LOCK.acquire(blocking=False):
        raise BlockingIOError("FunASR 正在处理另一路语音，请稍后再试")
    try:
        samples = np.frombuffer(pcm_bytes, dtype="<i2").astype(np.float32) / 32768.0
        cache: dict = {}
        text = ""
        position = 0
        while len(samples) - position >= CHUNK_SAMPLES:
            chunk = samples[position:position + CHUNK_SAMPLES]
            position += CHUNK_SAMPLES
            text += _result_text(MODEL.generate(
                input=chunk, cache=cache, is_final=False,
                chunk_size=CHUNK_SIZE,
                encoder_chunk_look_back=4, decoder_chunk_look_back=1))
        tail = samples[position:]
        if len(tail) < CHUNK_SAMPLES:
            tail = np.concatenate([tail, np.zeros(CHUNK_SAMPLES - len(tail),
                                                  dtype=np.float32)])
        text += _result_text(MODEL.generate(
            input=tail, cache=cache, is_final=True,
            chunk_size=CHUNK_SIZE,
            encoder_chunk_look_back=4, decoder_chunk_look_back=1))
        return text.strip()
    finally:
        SESSION_LOCK.release()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        pass

    def _send_json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/health":
            self._send_json(200, {
                "ok": READY.is_set(),
                "ready": READY.is_set(),
                "model": os.environ.get("FUNASR_MODEL", "paraformer-zh-streaming"),
                "device": "cpu",
                "input_device": INPUT_DEVICE,
                "input_name": INPUT_NAME,
            })
            return
        if parsed.path == "/listen":
            self._listen(parse_qs(parsed.query))
            return
        if parsed.path == "/stop":
            SESSION_STOP.set()
            self._send_json(200, {"ok": True})
            return
        self._send_json(404, {"ok": False, "error": "not found"})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path != "/transcribe":
            self._send_json(404, {"ok": False, "error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            length = 0
        if length <= 0 or length > 4 * 1024 * 1024:
            self._send_json(400, {"ok": False, "error": "invalid_body",
                                  "detail": "音频请求过大或为空"})
            return
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("json_object_required")
            if str(payload.get("format") or "pcm_s16le").lower() != "pcm_s16le":
                raise ValueError("unsupported_audio_format")
            raw = base64.b64decode(str(payload.get("audio") or "").encode("ascii"),
                                   validate=True)
            sample_rate = int(payload.get("sampleRate") or SAMPLE_RATE)
            text = transcribe_pcm(raw, sample_rate)
            self._send_json(200, {"ok": True, "text": text,
                                  "engine": "funasr", "sampleRate": sample_rate})
        except BlockingIOError as exc:
            self._send_json(409, {"ok": False, "error": "busy",
                                  "detail": str(exc) or "FunASR 正忙"})
        except RuntimeError as exc:
            if not READY.is_set():
                self._send_json(503, {"ok": False, "error": "model_loading",
                                      "detail": str(exc)})
            else:
                self._send_json(500, {"ok": False, "error": "asr_failed",
                                      "detail": str(exc)})
        except Exception as exc:
            log(f"transcribe failed: {type(exc).__name__}: {exc}")
            self._send_json(400, {"ok": False, "error": "invalid_audio",
                                  "detail": str(exc) or "音频格式不正确"})

    def _listen(self, query: dict) -> None:
        if not READY.is_set():
            self._send_json(503, {"ok": False, "error": "model loading"})
            return
        if not SESSION_LOCK.acquire(blocking=False):
            self._send_json(409, {"ok": False, "error": "busy"})
            return
        stop = threading.Event()
        SESSION_STOP.clear()
        audio_queue: queue.Queue = queue.Queue(maxsize=100)
        stream_box: list = []
        reader_thread = None
        try:
            device = (query.get("device") or [""])[0]
            input_device = pick_input(device)
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            json_line(self, {"type": "ready", "device": str(input_device)})

            def reader() -> None:
                try:
                    with sd.InputStream(device=input_device, samplerate=SAMPLE_RATE,
                                        channels=1, dtype="float32",
                                        blocksize=BLOCK) as stream:
                        stream_box.append(stream)
                        while not stop.is_set():
                            data, _ = stream.read(BLOCK)
                            audio_queue.put(data[:, 0].copy())
                except Exception as exc:
                    try:
                        audio_queue.put(exc)
                    except Exception:
                        pass
                finally:
                    stream_box.clear()

            reader_thread = threading.Thread(target=reader, daemon=True)
            reader_thread.start()

            cache: dict = {}
            pending = np.zeros(0, dtype=np.float32)
            pre_roll: list = []
            speaking = False
            calibrated = 0
            noise = 0.0005
            threshold = 0.0012
            last_voice = time.time()
            last_partial = ""
            segment_text = ""
            voiced_samples = 0

            def feed(chunk: np.ndarray, final: bool) -> str:
                result = MODEL.generate(
                    input=chunk, cache=cache, is_final=final,
                    chunk_size=CHUNK_SIZE,
                    encoder_chunk_look_back=4,
                    decoder_chunk_look_back=1,
                )
                return _result_text(result)

            while not stop.is_set():
                if SESSION_STOP.is_set():
                    json_line(self, {"type": "end", "reason": "closed"})
                    break
                try:
                    block = audio_queue.get(timeout=0.3)
                except queue.Empty:
                    block = None
                if isinstance(block, Exception):
                    json_line(self, {"type": "error", "message": str(block)})
                    break
                if block is not None:
                    level = float(np.sqrt(np.mean(np.square(block))))
                    if calibrated < 5:
                        noise = max(0.0002, noise * 0.8 + level * 0.2)
                        calibrated += 1
                        threshold = max(0.0010, noise * 2.2)
                    voiced = level >= threshold
                    if voiced:
                        if not speaking:
                            speaking = True
                            pending = np.concatenate(
                                [np.concatenate(pre_roll) if pre_roll else np.zeros(0),
                                 block])
                            pre_roll = []
                            voiced_samples = len(block)
                        else:
                            pending = np.concatenate([pending, block])
                            voiced_samples += len(block)
                        last_voice = time.time()
                        while len(pending) >= CHUNK_SAMPLES:
                            chunk = pending[:CHUNK_SAMPLES]
                            pending = pending[CHUNK_SAMPLES:]
                            text = feed(chunk, False)
                            if text:
                                segment_text += text
                                if segment_text != last_partial:
                                    last_partial = segment_text
                                    json_line(self, {"type": "hyp", "text": segment_text})
                    elif speaking:
                        pending = np.concatenate([pending, block])
                        if time.time() - last_voice >= SEGMENT_SILENCE:
                            audio = pending
                            if len(audio) < CHUNK_SAMPLES:
                                audio = np.concatenate([
                                    audio, np.zeros(CHUNK_SAMPLES - len(audio),
                                                    dtype=np.float32)])
                            text = feed(audio[:CHUNK_SAMPLES], True)
                            if text:
                                segment_text += text
                            if segment_text:
                                json_line(self, {"type": "final", "text": segment_text})
                            cache.clear()
                            pending = np.zeros(0, dtype=np.float32)
                            speaking = False
                            last_partial = ""
                            segment_text = ""
                            voiced_samples = 0
                            last_voice = time.time()
                    else:
                        pre_roll.append(block)
                        if len(pre_roll) > 8:
                            pre_roll.pop(0)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            log(f"listen failed: {type(exc).__name__}: {exc}")
            traceback.print_exc()
            try:
                json_line(self, {"type": "error", "message": str(exc)})
            except Exception:
                pass
        finally:
            stop.set()
            if stream_box:
                try:
                    stream_box[0].abort()
                except Exception:
                    pass
            if reader_thread is not None:
                try:
                    reader_thread.join(timeout=2)
                except Exception:
                    pass
            try:
                sd.stop()
            except Exception:
                pass
            SESSION_LOCK.release()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()
    HOME.mkdir(parents=True, exist_ok=True)
    (HOME / "logs").mkdir(parents=True, exist_ok=True)
    pid_path = HOME / "logs" / "funasr_server.pid"
    try:
        pid_path.write_text(str(os.getpid()), encoding="ascii")
    except Exception:
        pid_path = None
    detect_default_input()
    log(f"server starting port={args.port}")
    load_model()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.daemon_threads = True
    log(f"listening http://{args.host}:{args.port}")
    print(f"[info] FunASR listening http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        if pid_path is not None:
            try:
                if pid_path.read_text(encoding="ascii").strip() == str(os.getpid()):
                    pid_path.unlink()
            except Exception:
                pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
