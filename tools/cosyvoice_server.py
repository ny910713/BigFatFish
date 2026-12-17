# -*- coding: utf-8 -*-
r"""CosyVoice2 本地语音服务。

大肥鱼主程序只通过 HTTP 调用本服务，自己不导入 torch。所以：

* 没装 CosyVoice 的机器上，其他语音后端（Piper / SAPI）完全不受影响；
* 想换回 Piper，只要在设置里切换引擎即可，不需要停掉本服务。

用法
----
::

    python tools/cosyvoice_server.py --device cpu          # CPU 推理
    python tools/cosyvoice_server.py --device gpu          # GPU 推理（CUDA）
    python tools/cosyvoice_server.py --mock                # 自检：用 Piper 冒充，验证链路

接口
----
``GET  /health``  → ``{"ok": true, "model": "...", "device": "cpu", "sample_rate": 24000}``
``POST /tts``     → 请求体 ``{"text": "...", "speed": 1.0, "speaker": "..."}``，返回 ``audio/wav``

安装 CosyVoice2
---------------
本脚本不会替你装依赖，按官方仓库操作即可。大肥鱼默认使用：

::

    CosyVoice2TTS/（默认在 v2.0 程序旁的部署目录）
      CosyVoice\                        官方源码
      pretrained_models\CosyVoice2-0.5B 模型权重
      .venv\                            含 torch 的独立 Python 环境

也可以设置 ``BLUEFISH_COSYVOICE_HOME`` 指向同样结构的其他目录。
装好后 ``--model`` 指向上面的权重目录即可（默认会自动找）。
"""

from __future__ import annotations

import argparse
import base64
import ctypes
import io
import json
import os
import sys
import threading
import time
import traceback
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DEFAULT_PORT = 50121
DEFAULT_MODEL_NAME = "CosyVoice2-0.5B"
DEFAULT_HOME = Path(r"E:\Program\PetProgram\CosyVoice2TTS")


def _cosyvoice_home() -> Path:
    env = str(os.environ.get("BLUEFISH_COSYVOICE_HOME", "") or "").strip()
    return Path(env) if env else DEFAULT_HOME


def _prepare_runtime_dirs() -> None:
    """Keep torch/transformers temporary files inside the deployment.

    Some Windows accounts have an unusable or missing system TEMP directory.
    Transformers imports fail in that state, which made the service look like
    it had failed to start without any log entry.  The launcher also sets
    these variables; doing it here keeps the standalone .bat path working too.
    """
    try:
        cache = _cosyvoice_home() / "cache"
        tmp = cache / "tmp"
        mpl = cache / "matplotlib"
        hf = cache / "huggingface"
        for folder in (tmp, mpl, hf):
            folder.mkdir(parents=True, exist_ok=True)
        os.environ["TMP"] = str(tmp)
        os.environ["TEMP"] = str(tmp)
        os.environ["TMPDIR"] = str(tmp)
        os.environ.setdefault("MPLCONFIGDIR", str(mpl))
        os.environ.setdefault("HF_HOME", str(hf))
    except Exception:
        pass


def _pid_path() -> Path:
    return _cosyvoice_home() / "cache" / "cosyvoice_server.pid"


def _minimize_console() -> None:
    """Load finished: minimize the service console (cmd window)."""
    try:
        hwnd = ctypes.windll.user32.GetConsoleWindow()
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
    except Exception:
        pass


MODEL_CANDIDATES = [
    "pretrained_models/CosyVoice2-0.5B",
    "CosyVoice2-0.5B",
    "CosyVoice/pretrained_models/CosyVoice2-0.5B",
    "runtime/cosyvoice/pretrained_models/CosyVoice2-0.5B",
    "runtime/cosyvoice/CosyVoice/pretrained_models/CosyVoice2-0.5B",
]


def _project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _cosyvoice_src() -> Path | None:
    """找到 CosyVoice 源码目录（含 cosyvoice/ 包）。"""
    home = _cosyvoice_home()
    roots = [
        Path(os.environ.get("BLUEFISH_COSYVOICE_DIR", "")) if os.environ.get("BLUEFISH_COSYVOICE_DIR") else None,
        home / "CosyVoice",
        home,
        _project_root() / "runtime" / "cosyvoice" / "CosyVoice",
        _project_root() / "runtime" / "cosyvoice",
        _project_root() / "CosyVoice",
    ]
    for root in roots:
        if not root:
            continue
        if (root / "cosyvoice").is_dir():
            return root
        if (root / "CosyVoice" / "cosyvoice").is_dir():
            return root / "CosyVoice"
    return None


def _find_model(explicit: str) -> Path | None:
    if explicit:
        path = Path(explicit)
        return path if path.exists() else None
    home = _cosyvoice_home()
    for rel in MODEL_CANDIDATES:
        path = home / rel
        if path.is_dir():
            return path
        path = _project_root() / rel
        if path.is_dir():
            return path
    return None


# --------------------------------------------------------------------- 引擎
class Engine:
    """把「真实 CosyVoice2」和「自检用的 Piper」统一成同一接口。"""

    name = "unknown"
    sample_rate = 24000

    def synth(self, text: str, speed: float, speaker: str) -> bytes:
        raise NotImplementedError


class PiperEngine(Engine):
    """--mock：用主程序自带的 Piper 冒充，用于验证 HTTP 链路。"""

    name = "mock-piper"

    def __init__(self) -> None:
        root = _project_root()
        self.runtime = root / "runtime" / "piper"
        self.exe = self.runtime / "piper.exe"
        self.model = self.runtime / "voices" / "zh_CN-huayan-medium.onnx"
        if not self.exe.is_file() or not self.model.is_file():
            raise SystemExit("自检模式需要 runtime/piper 下的 Piper 运行时")
        self.sample_rate = 22050

    def synth(self, text: str, speed: float, speaker: str) -> bytes:
        import shutil, subprocess, tempfile
        # 注意：某些受限环境（含 DSH 文件沙箱）下子进程无法写系统临时目录，
        # 所以优先落在项目内，失败再退回 tempfile。
        workdir = None
        for base in (_project_root() / "runtime" / ".cosy_tmp", None):
            try:
                if base is not None:
                    base.mkdir(parents=True, exist_ok=True)
                    workdir = Path(tempfile.mkdtemp(prefix="mock_", dir=str(base)))
                else:
                    workdir = Path(tempfile.mkdtemp(prefix="cosy_mock_"))
                break
            except Exception:
                workdir = None
        if workdir is None:
            raise RuntimeError("无法创建临时目录")
        out = workdir / "out.wav"
        try:
            length_scale = max(0.6, min(1.6, 1.0 / max(0.6, min(1.6, speed))))
            cmd = [str(self.exe), "-m", str(self.model), "-f", str(out),
                   "--length_scale", f"{length_scale:.3f}",
                   "--espeak_data", str(self.runtime / "espeak-ng-data"), "--quiet"]
            # Piper 有时即使合成成功也返回非 0，所以看产物而不是退出码
            subprocess.run(cmd, input=text.encode("utf-8"), cwd=str(self.runtime),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           check=False, timeout=120)
            if not out.is_file() or out.stat().st_size <= 44:
                raise RuntimeError("Piper 未生成有效音频")
            return out.read_bytes()
        finally:
            shutil.rmtree(workdir, ignore_errors=True)


class CosyVoiceEngine(Engine):
    """真实的 CosyVoice2 推理。"""

    name = DEFAULT_MODEL_NAME

    def __init__(self, model_dir: Path, device: str) -> None:
        src = _cosyvoice_src()
        if src is None:
            raise SystemExit(
                "找不到 CosyVoice 源码目录。\n"
                "请把仓库放到 runtime/cosyvoice/CosyVoice，"
                "或设置环境变量 BLUEFISH_COSYVOICE_DIR。")
        if str(src) not in sys.path:
            sys.path.insert(0, str(src))
            # CosyVoice 内部会 import matcha / cosyvoice 的子模块
            third = src / "third_party" / "Matcha-TTS"
            if third.is_dir() and str(third) not in sys.path:
                sys.path.insert(0, str(third))
        try:
            import torch  # noqa: F401
            from cosyvoice.cli.cosyvoice import CosyVoice2
        except Exception as exc:
            raise SystemExit(
                f"导入 CosyVoice2 失败：{type(exc).__name__}: {exc}\n"
                "请先按脚本开头的说明安装依赖。") from exc

        self.device = "cuda" if str(device).lower() == "gpu" else "cpu"
        if self.device == "cuda" and not torch.cuda.is_available():
            print("[warn] 请求了 GPU 但 CUDA 不可用，改用 CPU", flush=True)
            self.device = "cpu"
        self.model_dir = str(model_dir)
        use_jit = (
            self.device == "cuda"
            and str(os.environ.get("BLUEFISH_COSYVOICE_JIT", "0")).lower()
            not in ("0", "false", "no", "off")
        )
        print(f"[info] 加载 {model_dir}  device={self.device}  JIT={use_jit} …", flush=True)
        self.cosy = CosyVoice2(self.model_dir, load_jit=use_jit, load_trt=False,
                               fp16=(self.device == "cuda"))
        self.sample_rate = int(getattr(self.cosy, "sample_rate", 24000))
        try:
            self.speakers = list(self.cosy.list_available_spks())
        except Exception:
            self.speakers = []
        # CosyVoice2-0.5B ships without built-in speaker embeddings. Use the
        # official zero-shot prompt so SFT is not called with an empty speaker.
        self.prompt_wav = src / "asset" / "zero_shot_prompt.wav"
        self.prompt_text = "希望你以后能够做的比我还好呦。"
        if self.prompt_wav.is_file():
            # Warmup pays the first-call CUDA/kernel/JIT cost before the user's
            # first sentence. Keep the generated audio only in memory.
            try:
                started = time.time()
                print("[info] 预热模型 …", flush=True)
                for _ in self.cosy.inference_zero_shot(
                        "你好，我是大肥鱼。", self.prompt_text,
                        str(self.prompt_wav), stream=False):
                    pass
                print(f"[info] 预热完成 {time.time() - started:.1f}s", flush=True)
            except Exception as exc:
                print(f"[warn] 预热失败：{type(exc).__name__}: {exc}", flush=True)
        print(f"[info] 就绪，内置音色 {len(self.speakers)} 个，采样率 {self.sample_rate}",
              flush=True)

    def _wav_bytes(self, audio, speed: float) -> bytes:
        import numpy as np
        if speed and abs(speed - 1.0) > 1e-3:
            src_n = len(audio)
            dst_n = max(1, int(src_n / max(0.5, min(2.0, speed))))
            idx = np.linspace(0, src_n - 1, dst_n)
            audio = np.interp(idx, np.arange(src_n), audio).astype(np.float32)
        pcm = (np.clip(audio, -1.0, 1.0) * 32767.0).astype("<i2")
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self.sample_rate)
            w.writeframes(pcm.tobytes())
        return buf.getvalue()

    def synth(self, text: str, speed: float, speaker: str) -> bytes:
        import numpy as np
        import torch
        chunks = []
        if self.prompt_wav.is_file():
            iterator = self.cosy.inference_zero_shot(
                text, self.prompt_text, str(self.prompt_wav), stream=False)
        else:
            spk = speaker or (self.speakers[0] if self.speakers else "")
            if not spk:
                raise RuntimeError(
                    "CosyVoice2 没有内置音色，且缺少 asset/zero_shot_prompt.wav")
            iterator = self.cosy.inference_sft(text, spk, stream=False)
        for piece in iterator:
            speech = piece.get("tts_speech")
            if speech is not None:
                chunks.append(speech)
        if not chunks:
            raise RuntimeError("模型没有返回音频")
        audio = torch.cat(chunks, dim=1).squeeze(0).float().cpu().numpy()
        if speed and abs(speed - 1.0) > 1e-3:
            # 用重采样近似变速（不改变音高）
            src_n = len(audio)
            dst_n = max(1, int(src_n / max(0.5, min(2.0, speed))))
            idx = np.linspace(0, src_n - 1, dst_n)
            audio = np.interp(idx, np.arange(src_n), audio).astype(np.float32)
        return self._wav_bytes(audio, 1.0)

    def synth_stream(self, text: str, speed: float, speaker: str):
        """Yield one WAV per generated chunk so playback can start immediately."""
        if self.prompt_wav.is_file():
            iterator = self.cosy.inference_zero_shot(
                text, self.prompt_text, str(self.prompt_wav), stream=True)
        else:
            spk = speaker or (self.speakers[0] if self.speakers else "")
            if not spk:
                raise RuntimeError(
                    "CosyVoice2 没有内置音色，且缺少 asset/zero_shot_prompt.wav")
            iterator = self.cosy.inference_sft(text, spk, stream=True)
        for piece in iterator:
            speech = piece.get("tts_speech")
            if speech is None:
                continue
            audio = speech.squeeze(0).float().cpu().numpy()
            if len(audio):
                yield self._wav_bytes(audio, speed)


# --------------------------------------------------------------------- HTTP
ENGINE: Engine | None = None
LOCK = threading.Lock()


def make_handler():
    class Handler(BaseHTTPRequestHandler):
        server_version = "BigFatFishCosyVoice/1.0"

        def log_message(self, fmt, *args):  # 安静一点
            pass

        def _json(self, code: int, payload: dict) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):  # noqa: N802
            if self.path.split("?")[0] in ("/health", "/"):
                eng = ENGINE
                self._json(200, {
                    "ok": eng is not None,
                    "model": getattr(eng, "name", "none"),
                    "device": getattr(eng, "device", "cpu"),
                    "sample_rate": getattr(eng, "sample_rate", 0),
                })
                return
            self._json(404, {"ok": False, "error": "not found"})

        def do_POST(self):  # noqa: N802
            path = self.path.split("?")[0]
            if path not in ("/tts", "/tts_stream"):
                self._json(404, {"ok": False, "error": "not found"})
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b"{}"
                # 容忍带 BOM 的请求体（某些客户端会加）
                data = json.loads(raw.decode("utf-8-sig") or "{}")
                text = str(data.get("text") or "").strip()
                if not text:
                    self._json(400, {"ok": False, "error": "text 为空"})
                    return
                speed = float(data.get("speed") or 1.0)
                speaker = str(data.get("speaker") or "")
                eng = ENGINE
                if eng is None:
                    self._json(503, {"ok": False, "error": "引擎未就绪"})
                    return
                if path == "/tts_stream":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    try:
                        with LOCK:
                            for wav in eng.synth_stream(text, speed, speaker):
                                line = json.dumps({
                                    "audio": base64.b64encode(wav).decode("ascii")
                                }) + "\n"
                                self.wfile.write(line.encode("utf-8"))
                                self.wfile.flush()
                    except Exception as exc:
                        detail = f"{type(exc).__name__}: {exc}"
                        traceback.print_exc()
                        try:
                            self.wfile.write((json.dumps({
                                "error": detail}, ensure_ascii=False) + "\n").encode("utf-8"))
                            self.wfile.flush()
                        except Exception:
                            pass
                    self.close_connection = True
                    return
                # 推理不是线程安全的，串行化
                with LOCK:
                    audio = eng.synth(text, speed, speaker)
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(audio)))
                self.end_headers()
                self.wfile.write(audio)
            except Exception as exc:
                detail = f"{type(exc).__name__}: {exc}"
                traceback.print_exc()
                self._json(500, {"ok": False, "error": detail})

    return Handler


def _pet_config_path() -> Path | None:
    """大肥鱼的配置文件位置（与 app/paths.py 的 json_dir 一致）。"""
    override = os.environ.get("BLUEFISH_DATA_DIR")
    if override:
        return Path(override) / "data" / "config.json"
    root = Path(__file__).resolve().parents[1]
    return root / "data" / "config.json"


def _device_from_pet_config() -> str | None:
    """读取大肥鱼设置里选的 CPU/GPU，让界面开关真正生效。"""
    path = _pet_config_path()
    if not path or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        value = str((data.get("voice") or {}).get("cosyvoice_device", "")).lower()
        if value in ("cpu", "gpu"):
            return value
    except Exception:
        pass
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="CosyVoice2 本地语音服务")
    parser.add_argument("--device", default="", choices=["", "cpu", "gpu"],
                        help="推理设备；不填则读大肥鱼设置里的「CosyVoice 设备」")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--model", default="", help="模型权重目录")
    parser.add_argument("--mock", action="store_true",
                        help="自检模式：用 Piper 冒充，验证大肥鱼到服务的链路")
    args = parser.parse_args()
    _prepare_runtime_dirs()

    device = args.device or _device_from_pet_config() or "cpu"
    if not args.device:
        source = "大肥鱼设置" if _device_from_pet_config() else "默认值"
        print(f"[info] 设备取自{source}：{device}", flush=True)

    global ENGINE
    if args.mock:
        ENGINE = PiperEngine()
        ENGINE.device = "cpu"
        print(f"[info] 自检模式（{ENGINE.name}），端口 {args.port}", flush=True)
    else:
        model = _find_model(args.model)
        if model is None:
            print("找不到 CosyVoice2 模型目录。用 --model 指定，或把权重放到：",
                  flush=True)
            for rel in MODEL_CANDIDATES:
                print("  " + rel, flush=True)
            return 2
        ENGINE = CosyVoiceEngine(model, device)

    server = ThreadingHTTPServer((args.host, args.port), make_handler())
    server.daemon_threads = True
    print(f"[info] 监听 http://{args.host}:{args.port}", flush=True)
    pid_path = _pid_path()
    try:
        pid_path.parent.mkdir(parents=True, exist_ok=True)
        pid_path.write_text(str(os.getpid()), encoding="ascii")
    except Exception:
        pid_path = None
    _minimize_console()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[info] 退出", flush=True)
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
