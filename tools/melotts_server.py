# -*- coding: utf-8 -*-
r"""MeloTTS 本地语音服务（大肥鱼 v2.0.0）。

大肥鱼主程序只通过 HTTP 调用本服务，自己不导入 torch / melo。所以：

* 没装 MeloTTS 的机器上，其他语音后端（Piper / SAPI / CosyVoice2）完全不受影响；
* 想换回 Piper，只要在设置里切换引擎即可，不需要停掉本服务。

用法
----
::

    python tools/melotts_server.py --device cpu          # CPU 推理（默认）
    python tools/melotts_server.py --device cuda         # CUDA 推理
    python tools/melotts_server.py --mock                # 自检：不加载模型，返回提示音 WAV

接口
----
``GET  /health``  → ``{"ok": true, "engine": "MeloTTS", "device": "cpu",
                     "ready": bool, "loading": bool, "error": "...", "voices": [...]}``
``POST /tts``     → 请求体 ``{"text": "...", "voice": "ZH_FEMALE", "speed": 1.0}``，
                     返回 ``audio/wav``
``POST /stop``    → 优雅退出服务

启动时后台加载中文模型（首次会自动从 HuggingFace 镜像下载，约 200 MB）；
英文模型在第一次请求英文音色时按需加载。模型加载完成前 ``/health`` 的
``ready=false``；加载/合成异常会写入日志并反映在 ``/health`` 的 ``error``。
"""

from __future__ import annotations

import argparse
import inspect
import io
import json
import math
import os
import shutil
import struct
import sys
import tempfile
import threading
import time
import traceback
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DEFAULT_PORT = 50123
DEFAULT_HOST = "127.0.0.1"
DEFAULT_DEVICE = "cpu"
DEFAULT_HF_ENDPOINT = "https://hf-mirror.com"
ENGINE_NAME = "MeloTTS"
DEFAULT_VOICE = "ZH_FEMALE"

# 与 app/melotts.py 的 VOICES 保持一致（服务端独立运行，不 import 主程序）。
VOICES: list[dict] = [
    {"key": "ZH_FEMALE", "label": "中文·女声（ZH_FEMALE）",
     "language": "ZH", "speaker": "ZH"},
    {"key": "EN_FEMALE", "label": "英文·女声（EN_FEMALE）",
     "language": "EN", "speaker": "EN-US"},
]
VOICE_KEYS = tuple(item["key"] for item in VOICES)

_VOICE_ALIASES = {
    "ZH_FEMALE": "ZH_FEMALE", "ZH-FEMALE": "ZH_FEMALE",
    "ZH": "ZH_FEMALE", "ZH_CN": "ZH_FEMALE", "ZH-CN": "ZH_FEMALE",
    "ZH_MIX_EN": "ZH_FEMALE", "ZH-MIX-EN": "ZH_FEMALE",
    "CHINESE": "ZH_FEMALE", "CN": "ZH_FEMALE",
    "EN_FEMALE": "EN_FEMALE", "EN-FEMALE": "EN_FEMALE",
    "EN": "EN_FEMALE", "EN_US": "EN_FEMALE", "EN-US": "EN_FEMALE",
    "ENGLISH": "EN_FEMALE",
}
_LANG_LABELS = {"ZH": "中文", "EN": "英文"}


def normalize_voice(value) -> str:
    """把任意音色写法归一为 ``ZH_FEMALE`` 或 ``EN_FEMALE``。"""
    if isinstance(value, dict):
        value = value.get("key") or value.get("voice") or ""
    text = str(value or "").strip().upper().replace(" ", "_")
    return _VOICE_ALIASES.get(text, DEFAULT_VOICE)


def voice_language(value) -> str:
    return "EN" if normalize_voice(value) == "EN_FEMALE" else "ZH"


class MeloServiceError(RuntimeError):
    """MeloTTS 服务内部异常基类。"""


class NotReadyError(MeloServiceError):
    """服务未就绪 / 模型加载失败（HTTP 503）。"""


class SynthError(MeloServiceError):
    """合成阶段异常（HTTP 500）。"""


# ---------------------------------------------------------------- 日志
class _Logger:
    def __init__(self, path: str = "") -> None:
        text = str(path or "").strip()
        self.path = Path(text) if text else None
        self._lock = threading.Lock()
        self._fh = None
        if self.path is not None:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self._fh = open(self.path, "a", encoding="utf-8", errors="replace")
            except Exception:
                self._fh = None

    def _emit(self, level: str, message: str) -> None:
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        line = f"[{stamp}] [{level}] {message}"
        with self._lock:
            try:
                print(line, flush=True)
            except Exception:
                pass
            if self._fh is not None:
                try:
                    self._fh.write(line + "\n")
                    self._fh.flush()
                except Exception:
                    pass

    def info(self, message: str) -> None:
        self._emit("info", str(message))

    def warn(self, message: str) -> None:
        self._emit("warn", str(message))

    def error(self, message: str) -> None:
        self._emit("error", str(message))
        try:
            print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [error] {message}",
                  file=sys.stderr, flush=True)
        except Exception:
            pass

    def close(self) -> None:
        with self._lock:
            fh, self._fh = self._fh, None
        if fh is not None:
            try:
                fh.close()
            except Exception:
                pass


# ---------------------------------------------------------------- 目录 / 环境
def _home_dir(explicit: str = "") -> Path:
    """定位 MeloTTS 部署目录（含 .venv / MeloTTS 源码 / cache）。"""
    if explicit:
        return Path(explicit).expanduser()
    for name in ("BLUEFISH_MELOTTS_HOME", "BLUEFISH_MELOTTS_DIR"):
        value = str(os.environ.get(name, "") or "").strip()
        if value:
            return Path(value)
    here = Path(__file__).resolve()
    project = here.parent.parent if here.parent.name == "tools" else here.parent
    candidates: list[Path] = []
    if here.parent.name == "tools":
        parent = here.parents[1]
        try:
            if (parent / ".venv").is_dir() or (parent / "venv").is_dir():
                candidates.append(parent)
        except Exception:
            pass
    try:
        candidates.extend([
            project / "runtime" / "melotts",
            project.parent.parent / "PetProgram" / "MeloTTS",
            project.parent / "PetProgram" / "MeloTTS",
            project.parent / "MeloTTS",
        ])
    except Exception:
        pass
    for cand in candidates:
        try:
            if cand.is_dir():
                return cand
        except Exception:
            continue
    if candidates:
        return candidates[0]
    return project / "runtime" / "melotts"


def prepare_env(home=None) -> Path:
    """设置 HF 镜像 / 缓存目录等环境变量；必须在 import melo 之前调用。"""
    home_dir = Path(home) if home else _home_dir()
    try:
        os.environ.setdefault("BLUEFISH_MELOTTS_HOME", str(home_dir))
        os.environ.setdefault("HF_ENDPOINT", DEFAULT_HF_ENDPOINT)
        cache = home_dir / "cache"
        mapping = {
            "HF_HOME": cache / "huggingface",
            "HUGGINGFACE_HUB_CACHE": cache / "huggingface" / "hub",
            "MPLCONFIGDIR": cache / "matplotlib",
            "XDG_CACHE_HOME": cache,
            "TORCH_HOME": cache / "torch",
            "NLTK_DATA": cache / "nltk_data",
            "TMP": cache / "tmp",
            "TEMP": cache / "tmp",
        }
        for key, path in mapping.items():
            try:
                path.mkdir(parents=True, exist_ok=True)
            except OSError:
                pass
            os.environ[key] = str(path)
        try:
            import tempfile
            tempfile.tempdir = None
        except Exception:
            pass
        os.environ.setdefault("PYTHONIOENCODING", "utf-8")
        os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    except Exception:
        pass
    return home_dir


def _ensure_source_path(home=None) -> Path | None:
    """把 MeloTTS 源码目录（含 melo/ 包）加入 sys.path。"""
    home_dir = Path(home) if home else _home_dir()
    candidates: list[Path] = []
    env_src = str(os.environ.get("BLUEFISH_MELOTTS_SRC", "") or "").strip()
    if env_src:
        candidates.append(Path(env_src))
    candidates.extend([home_dir / "MeloTTS", home_dir])
    try:
        project = Path(__file__).resolve().parents[1]
        candidates.extend([
            project / "runtime" / "melotts" / "MeloTTS",
            project / "runtime" / "melotts",
        ])
    except Exception:
        pass
    for cand in candidates:
        try:
            if (cand / "melo" / "api.py").is_file():
                text = str(cand)
                if text not in sys.path:
                    sys.path.insert(0, text)
                return cand
        except Exception:
            continue
    return None


def _import_tts_class():
    prepare_env()
    _ensure_source_path()
    from melo.api import TTS
    return TTS


def _check_runtime() -> None:
    """启动前确认 melo 包可导入；失败给出清晰、可操作的错误。"""
    try:
        _import_tts_class()
    except ImportError as exc:
        raise RuntimeError(
            "无法导入 MeloTTS（缺少 melo 包或依赖不完整）："
            f"{type(exc).__name__}: {exc}\n"
            "请先运行 install_melotts.bat 完成部署，并使用部署目录的 "
            ".venv\\Scripts\\python.exe 启动 tools/melotts_server.py。"
        ) from exc
    except Exception as exc:
        raise RuntimeError(
            f"加载 MeloTTS 依赖失败：{type(exc).__name__}: {exc}\n"
            "请运行 install_melotts.bat 重新部署；"
            "如使用 GPU 请确认安装了 CUDA 版 torch。"
        ) from exc


# ---------------------------------------------------------------- 引擎
def _extract_spk_map(model) -> dict:
    try:
        spk = model.hps.data.spk2id
        if hasattr(spk, "items"):
            return {str(key): value for key, value in spk.items()}
        return dict(spk)
    except Exception:
        return {}


def _speaker_id(spk_map, language: str):
    """按官方 config 的 spk2id 取音色 id；缺省时回落到第一个音色。"""
    candidates = (("ZH", "ZH_MIX_EN", "ZH-FEMALE", "ZH_FEMALE")
                  if language == "ZH"
                  else ("EN-US", "EN-Default", "EN", "EN_FEMALE"))
    if isinstance(spk_map, dict):
        for key in candidates:
            if key in spk_map:
                return spk_map[key]
        if spk_map:
            try:
                return next(iter(spk_map.values()))
            except StopIteration:
                pass
    return 1 if language == "ZH" else 0


def _mock_wav(text: str, language: str, speed: float = 1.0,
              sample_rate: int = 24000) -> bytes:
    """自检模式：生成一段短提示音 WAV（不依赖模型/numpy）。"""
    duration = max(0.25, min(1.5, len(text or "") * 0.05 / max(0.5, speed)))
    freq = 440.0 if language == "ZH" else 523.25
    frames = int(sample_rate * duration)
    pcm = bytearray()
    fade = max(1, int(sample_rate * 0.02))
    for i in range(frames):
        env = min(1.0, i / fade, (frames - i) / fade)
        value = int(8000 * env * math.sin(2 * math.pi * freq * i / sample_rate))
        pcm += struct.pack("<h", max(-32768, min(32767, value)))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(bytes(pcm))
    return buf.getvalue()


class MeloState:
    """MeloTTS 模型与运行状态（线程安全）。"""

    def __init__(self, device: str = DEFAULT_DEVICE, mock: bool = False,
                 tts_factory=None, logger: _Logger | None = None,
                 home=None) -> None:
        self.device = "cuda" if str(device).lower() in ("gpu", "cuda") else "cpu"
        self.mock = bool(mock)
        self._factory = tts_factory
        self._log = logger or _Logger()
        self._home = Path(home) if home else None
        self._state_lock = threading.Lock()
        self._load_lock = threading.Lock()
        self._synth_lock = threading.Lock()
        self._models: dict[str, tuple[object, dict]] = {}
        self._loading: set[str] = set()
        self._ready = bool(mock)
        self._error = ""
        self._last_error = ""
        self._ready_event = threading.Event()
        if mock:
            self._ready_event.set()

    # ------------------------------------------------------------ 状态
    @property
    def logger(self) -> _Logger:
        return self._log

    def log_info(self, message: str) -> None:
        self._log.info(message)

    def log_error(self, message: str) -> None:
        self._log.error(message)

    def snapshot(self) -> dict:
        with self._state_lock:
            ready = bool(self._ready)
            loading = bool(self._loading)
            error = str(self._error)
            last_error = str(self._last_error)
            loading_language = next(iter(sorted(self._loading)), "")
            loaded = sorted(self._models.keys())
        if self.mock:
            loaded = ["ZH", "EN"]
        return {
            "ok": True,
            "engine": ENGINE_NAME,
            "device": self.device,
            "ready": ready,
            "loading": loading,
            "error": error,
            "voices": [dict(item) for item in VOICES],
            "loading_language": loading_language,
            "loaded": loaded,
            "mock": self.mock,
            "last_error": last_error,
        }

    # ------------------------------------------------------------ 加载
    def _create_model(self, language: str):
        factory = self._factory
        if factory is None:
            factory = _import_tts_class()
        return factory(language=language, device=self.device)

    def ensure_model(self, language: str):
        language = "EN" if str(language).upper().startswith("EN") else "ZH"
        with self._load_lock:
            with self._state_lock:
                existing = self._models.get(language)
            if existing is not None:
                return existing
            with self._state_lock:
                self._loading.add(language)
            try:
                self._log.info(
                    f"开始加载 MeloTTS {language} 模型（device={self.device}）…")
                model = self._create_model(language)
                spk_map = _extract_spk_map(model)
                with self._state_lock:
                    self._models[language] = (model, spk_map)
                    self._error = ""
                self._log.info(f"MeloTTS {language} 模型加载完成")
                return self._models[language]
            except Exception as exc:
                detail = (f"加载{_LANG_LABELS.get(language, language)}模型失败："
                          f"{type(exc).__name__}: {exc}")
                with self._state_lock:
                    self._error = detail
                    self._last_error = detail
                self._log.error(detail)
                self._log.error(traceback.format_exc())
                raise
            finally:
                with self._state_lock:
                    self._loading.discard(language)

    def preload(self) -> None:
        """启动时后台加载中文模型；首次会自动下载。"""
        try:
            if self.mock:
                with self._state_lock:
                    self._ready = True
                return
            model, spk_map = self.ensure_model("ZH")
            # Pay the first-inference cost (jieba/BERT/tokenizer warm-up) once
            # at service startup, not on the user's first reply.  Synthesize
            # through the same lower-level path as real requests, but without
            # requiring the public /tts readiness gate.
            try:
                started = time.time()
                speaker_id = _speaker_id(spk_map, "ZH")
                with self._synth_lock:
                    self._tts_to_bytes(model, "你好。", speaker_id, 1.0)
                self._log.info(f"MeloTTS 启动预热完成 {time.time() - started:.1f}s")
            except Exception as exc:  # noqa: BLE001
                # A warm-up failure must not make an otherwise loaded service
                # permanently unusable; real requests still report details.
                self._log.warn(
                    f"MeloTTS 启动预热失败：{type(exc).__name__}: {exc}")
            with self._state_lock:
                self._ready = True
            self._log.info("MeloTTS 中文模型已就绪")
        except Exception as exc:
            detail = f"加载中文模型失败：{type(exc).__name__}: {exc}"
            with self._state_lock:
                self._error = detail
                self._last_error = detail
            self._log.error(detail)
            self._log.error(traceback.format_exc())
        finally:
            self._ready_event.set()

    # ------------------------------------------------------------ 合成
    def _tts_to_bytes(self, model, text: str, speaker_id, speed: float) -> bytes:
        tmp_root = None
        home = self._home or _home_dir()
        try:
            tmp_root = Path(home) / "cache" / "tmp"
            tmp_root.mkdir(parents=True, exist_ok=True)
        except Exception:
            tmp_root = None
        try:
            workdir = Path(tempfile.mkdtemp(
                prefix="melo_", dir=str(tmp_root) if tmp_root else None))
        except Exception:
            workdir = Path(tempfile.mkdtemp(prefix="melo_"))
        try:
            out = workdir / "out.wav"
            fn = model.tts_to_file
            kwargs: dict = {"speed": float(speed)}
            try:
                params = inspect.signature(fn).parameters
                if ("quiet" in params or
                        any(p.kind == inspect.Parameter.VAR_KEYWORD
                            for p in params.values())):
                    kwargs["quiet"] = True
            except (TypeError, ValueError):
                pass
            try:
                fn(text, speaker_id, str(out), **kwargs)
            except TypeError:
                if "quiet" in kwargs:
                    kwargs.pop("quiet", None)
                    fn(text, speaker_id, str(out), **kwargs)
                else:
                    raise
            if not out.is_file():
                fn(text, speaker_id, output_path=str(out), **kwargs)
            data = out.read_bytes() if out.is_file() else b""
            if len(data) < 44 or data[:4] != b"RIFF":
                raise RuntimeError("tts_to_file 未生成有效 WAV 音频")
            return data
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def synthesize(self, text: str, voice=DEFAULT_VOICE,
                   speed: float = 1.0) -> bytes:
        text = str(text or "").strip()
        if not text:
            raise NotReadyError("text 为空")
        voice_key = normalize_voice(voice)
        language = voice_language(voice_key)
        try:
            speed = max(0.5, min(2.0, float(speed)))
        except (TypeError, ValueError):
            speed = 1.0
        if self.mock:
            return _mock_wav(text, language, speed)
        if not self._ready_event.is_set():
            raise NotReadyError(
                "MeloTTS 模型正在加载（首次使用会自动下载模型），请稍候")
        with self._state_lock:
            ready = bool(self._ready)
            error = str(self._error)
        if not ready:
            if error:
                raise NotReadyError(f"MeloTTS 模型加载失败：{error}")
            raise NotReadyError(
                "MeloTTS 模型正在加载（首次使用会自动下载模型），请稍候")
        if language == "EN":
            try:
                self.ensure_model("EN")
            except Exception as exc:
                raise NotReadyError(
                    f"MeloTTS 英文模型加载失败：{type(exc).__name__}: {exc}"
                ) from exc
        with self._state_lock:
            entry = self._models.get(language)
            load_error = str(self._error)
        if entry is None:
            raise NotReadyError(
                f"MeloTTS {_LANG_LABELS.get(language, language)}模型未就绪："
                f"{load_error or '正在加载'}")
        model, spk_map = entry
        speaker_id = _speaker_id(spk_map, language)
        try:
            with self._synth_lock:
                audio = self._tts_to_bytes(model, text, speaker_id, speed)
        except Exception as exc:
            detail = f"{type(exc).__name__}: {exc}"
            with self._state_lock:
                self._last_error = f"合成失败：{detail}"
            self._log.error(f"MeloTTS 合成失败：{detail}")
            self._log.error(traceback.format_exc())
            raise SynthError(f"MeloTTS 合成失败：{detail}") from exc
        with self._state_lock:
            self._last_error = ""
        return audio


# ---------------------------------------------------------------- HTTP
def _normalize_path(raw: str) -> str:
    path = str(raw or "/").split("?", 1)[0]
    if len(path) > 1:
        path = path.rstrip("/") or "/"
    return path


def make_handler(state: MeloState, holder: dict | None = None):
    holder = holder if holder is not None else {}

    class Handler(BaseHTTPRequestHandler):
        server_version = "BigFatFishMeloTTS/1.0"

        def log_message(self, fmt, *args):  # 安静一点；错误另走日志
            pass

        def _json(self, code: int, payload: dict) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            try:
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            except Exception:
                pass

        def do_GET(self):  # noqa: N802
            path = _normalize_path(self.path)
            if path in ("/", "/health"):
                self._json(200, state.snapshot())
                return
            if path == "/voices":
                self._json(200, {"ok": True, "voices": [dict(v) for v in VOICES]})
                return
            self._json(404, {"ok": False, "error": "not found"})

        def _read_json(self) -> dict:
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except Exception:
                length = 0
            if length <= 0:
                return {}
            if length > 2 * 1024 * 1024:
                raise ValueError("请求体过大")
            raw = self.rfile.read(length)
            text = raw.decode("utf-8-sig", "replace").strip()
            if not text:
                return {}
            data = json.loads(text)
            if not isinstance(data, dict):
                raise ValueError("请求体必须是 JSON 对象")
            return data

        def do_POST(self):  # noqa: N802
            try:
                self._handle_post()
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as exc:
                state.log_error(f"请求处理异常：{type(exc).__name__}: {exc}")
                self._json(500, {"ok": False,
                                 "error": f"{type(exc).__name__}: {exc}"})

        def _handle_post(self) -> None:
            path = _normalize_path(self.path)
            if path == "/stop":
                self._json(200, {"ok": True, "stopping": True})
                callback = holder.get("shutdown")

                def _shutdown() -> None:
                    time.sleep(0.05)
                    try:
                        if callable(callback):
                            callback()
                    except Exception:
                        pass

                threading.Thread(target=_shutdown, daemon=True).start()
                return
            if path != "/tts":
                self._json(404, {"ok": False, "error": "not found"})
                return
            try:
                data = self._read_json()
            except Exception as exc:
                self._json(400, {"ok": False, "error": f"无效的 JSON 请求：{exc}"})
                return
            text = str(data.get("text") or "").strip()
            if not text:
                self._json(400, {"ok": False, "error": "text 为空"})
                return
            voice = data.get("voice") or data.get("speaker") or DEFAULT_VOICE
            try:
                speed = float(data.get("speed") or 1.0)
            except (TypeError, ValueError):
                speed = 1.0
            speed = max(0.5, min(2.0, speed))
            try:
                audio = state.synthesize(text, voice=voice, speed=speed)
            except NotReadyError as exc:
                self._json(503, {"ok": False, "error": str(exc)})
                return
            except SynthError as exc:
                self._json(500, {"ok": False, "error": str(exc)})
                return
            except Exception as exc:
                state.log_error(f"合成异常：{type(exc).__name__}: {exc}")
                self._json(500, {"ok": False,
                                 "error": f"{type(exc).__name__}: {exc}"})
                return
            try:
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(audio)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(audio)
            except Exception:
                pass

    return Handler


class _MeloHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def build_server(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT,
                 state: MeloState | None = None,
                 shutdown_cb=None) -> ThreadingHTTPServer:
    """构造 HTTP 服务（端口可为 0，测试用临时端口）。"""
    if state is None:
        state = MeloState()
    holder: dict = {"server": None, "shutdown": shutdown_cb}
    handler = make_handler(state, holder)
    server = _MeloHTTPServer((host, int(port)), handler)
    holder["server"] = server
    if holder["shutdown"] is None:
        holder["shutdown"] = server.shutdown
    return server


# ---------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    # Windows 管道的默认编码是本地代码页（GBK），统一改为 UTF-8，保证日志/
    # 控制台/父进程读取到的中文错误信息一致。
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    parser = argparse.ArgumentParser(description="MeloTTS 本地语音服务（大肥鱼）")
    parser.add_argument("--device", default=DEFAULT_DEVICE,
                        choices=["cpu", "gpu", "cuda"],
                        help="推理设备：cpu（默认）/ cuda")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--log", default="", help="日志文件路径")
    parser.add_argument("--home", default="",
                        help="部署目录（默认读 BLUEFISH_MELOTTS_HOME 或自动探测）")
    parser.add_argument("--mock", action="store_true",
                        help="自检模式：不加载真实模型，返回提示音 WAV")
    args = parser.parse_args(argv)

    home = _home_dir(args.home)
    prepare_env(home)
    log_path = str(args.log or "").strip()
    if not log_path:
        try:
            candidate = Path(home) / "cache" / "melotts_server.log"
            candidate.parent.mkdir(parents=True, exist_ok=True)
            log_path = str(candidate)
        except Exception:
            log_path = ""
    logger = _Logger(log_path)
    logger.info(
        f"MeloTTS 服务启动：home={home} device={args.device} mock={bool(args.mock)}")
    device = "cuda" if str(args.device).lower() in ("gpu", "cuda") else "cpu"
    if not args.mock:
        try:
            _check_runtime()
            if device == "cuda":
                try:
                    import torch
                    if not torch.cuda.is_available():
                        logger.warn("请求了 CUDA 但当前 torch 不可用，改用 CPU 推理")
                        device = "cpu"
                except Exception:
                    pass
        except Exception as exc:
            detail = str(exc)
            logger.error(detail)
            try:
                print(detail, file=sys.stderr, flush=True)
            except Exception:
                pass
            logger.close()
            return 3

    state = MeloState(device=device, mock=bool(args.mock),
                      logger=logger, home=home)
    try:
        server = build_server(args.host, args.port, state)
    except OSError as exc:
        detail = (f"无法监听 {args.host}:{args.port}：{exc}"
                  "（端口可能已被占用）")
        logger.error(detail)
        try:
            print(detail, file=sys.stderr, flush=True)
        except Exception:
            pass
        logger.close()
        return 4

    pid_path = None
    try:
        pid_path = Path(home) / "cache" / "melotts_server.pid"
        pid_path.parent.mkdir(parents=True, exist_ok=True)
        pid_path.write_text(str(os.getpid()), encoding="ascii")
    except Exception:
        pid_path = None

    logger.info(
        f"监听 http://{args.host}:{args.port}（模型后台加载中；首次使用会自动下载）")
    threading.Thread(target=state.preload, name="melo-preload",
                     daemon=True).start()
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        logger.info("收到中断信号，退出")
    finally:
        try:
            server.server_close()
        except Exception:
            pass
        if pid_path is not None:
            try:
                if pid_path.read_text(encoding="ascii").strip() == str(os.getpid()):
                    pid_path.unlink()
            except Exception:
                pass
        logger.info("MeloTTS 服务已退出")
        logger.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
