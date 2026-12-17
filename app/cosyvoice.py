"""CosyVoice2 本地语音服务的客户端。

CosyVoice2 依赖 torch 与数 GB 权重，**不随主程序打包**：它作为独立进程运行
（见 ``tools/cosyvoice_server.py``），通过本机 HTTP 提供合成能力。

本模块刻意不导入 torch / cosyvoice 任何模块——主程序只做 HTTP 调用，
这样没装 CosyVoice 的机器上其他语音后端完全不受影响。
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path

DEFAULT_URL = "http://127.0.0.1:50121"

# 探活要快，合成可以慢一点
PROBE_TIMEOUT = 1.5
SYNTH_TIMEOUT = 60.0


class CosyVoiceError(RuntimeError):
    """CosyVoice 服务不可用或合成失败。"""


class CosyVoiceClient:
    """访问本地 CosyVoice2 HTTP 服务的极简客户端。"""

    def __init__(self, url: str = DEFAULT_URL, timeout: float = SYNTH_TIMEOUT) -> None:
        value = str(url or DEFAULT_URL).strip() or DEFAULT_URL
        if not value.startswith(("http://", "https://")):
            value = "http://" + value
        self.url = value.rstrip("/")
        self.timeout = float(timeout)

    # ------------------------------------------------------------------ 内部
    def _open(self, path: str, payload: dict | None = None,
              timeout: float | None = None) -> bytes:
        target = f"{self.url}{path}"
        data = None
        headers = {"Accept": "application/json, audio/wav"}
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        request = urllib.request.Request(target, data=data, headers=headers,
                                         method="POST" if data else "GET")
        with urllib.request.urlopen(request, timeout=timeout or self.timeout) as resp:
            return resp.read()

    # ------------------------------------------------------------------ 公开
    def health(self, timeout: float | None = None) -> dict | None:
        """服务在线时返回 `/health` 的自述信息，否则 None（不抛异常）。"""
        try:
            body = self._open("/health", timeout=timeout or PROBE_TIMEOUT)
            info = json.loads(body.decode("utf-8", "replace"))
            return info if isinstance(info, dict) else {}
        except (urllib.error.URLError, OSError, ValueError, TimeoutError):
            return None
        except Exception:
            return None

    @property
    def available(self) -> bool:
        return self.health() is not None

    def synthesize(self, text: str, speed: float = 1.0,
                   speaker: str = "") -> bytes:
        """合成语音，返回 WAV 字节；失败抛 :class:`CosyVoiceError`。"""
        text = (text or "").strip()
        if not text:
            raise CosyVoiceError("文本为空")
        payload = {
            "text": text,
            "speed": max(0.5, min(2.0, float(speed))),
        }
        if speaker:
            payload["speaker"] = speaker
        try:
            body = self._open("/tts", payload)
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", "replace")[:200]
            except Exception:
                pass
            raise CosyVoiceError(f"合成失败 HTTP {exc.code} {detail}".strip()) from exc
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            raise CosyVoiceError(f"无法连接 CosyVoice 服务：{exc}") from exc
        if len(body) < 44 or body[:4] != b"RIFF":
            raise CosyVoiceError("服务返回的不是 WAV 音频")
        return body

    def stream_synthesize(self, text: str, speed: float = 1.0,
                          speaker: str = "") -> Iterator[bytes]:
        """Yield WAV chunks as soon as the server generates them."""
        text = (text or "").strip()
        if not text:
            raise CosyVoiceError("文本为空")
        payload = {
            "text": text,
            "speed": max(0.5, min(2.0, float(speed))),
        }
        if speaker:
            payload["speaker"] = speaker
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            f"{self.url}/tts_stream", data=data,
            headers={"Content-Type": "application/json; charset=utf-8",
                     "Accept": "application/x-ndjson"},
            method="POST")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                for raw in response:
                    raw = raw.strip()
                    if not raw:
                        continue
                    try:
                        item = json.loads(raw.decode("utf-8"))
                    except Exception as exc:
                        raise CosyVoiceError(f"流式响应损坏：{exc}") from exc
                    if item.get("error"):
                        raise CosyVoiceError(str(item["error"]))
                    import base64
                    audio = base64.b64decode(item.get("audio") or "")
                    if len(audio) > 44 and audio[:4] == b"RIFF":
                        yield audio
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", "replace")[:200]
            except Exception:
                pass
            raise CosyVoiceError(f"流式合成失败 HTTP {exc.code} {detail}".strip()) from exc
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            raise CosyVoiceError(f"无法连接 CosyVoice 服务：{exc}") from exc


# ---------------------------------------------------------------- 服务拉起
# CosyVoice2 依赖 torch 与数 GB 权重，跑在独立 venv 里。这里只负责找到它、
# 拉起它、等它 ready，不在主程序进程内导入 torch。

def _base_dir() -> "Path":
    from .paths import BASE_DIR
    return BASE_DIR


def find_cosyvoice_home():
    """定位 CosyVoice2 部署目录（含 .venv 与 pretrained_models）。

    找不到返回 None。
    """
    import os
    from pathlib import Path

    candidates = []
    override = (os.environ.get("BLUEFISH_COSYVOICE_HOME")
                or os.environ.get("BLUEFISH_COSYVOICE_DIR"))
    if override:
        candidates.append(Path(override))
    try:
        appdata = os.environ.get("APPDATA")
        if appdata:
            candidates.append(Path(appdata) / "BlueFishPet" / "cosyvoice")
    except Exception:
        pass
    base = _base_dir()
    candidates.append(base / "runtime" / "cosyvoice")
    # 与本程序并列的部署目录（安装脚本默认就放这里）
    candidates.append(base.parent.parent / "PetProgram" / "CosyVoice2TTS")
    candidates.append(base.parent / "CosyVoice2TTS")
    try:
        import sys
        if getattr(sys, "frozen", False):
            candidates.append(Path(sys.executable).resolve().parent.parent / "PetProgram" / "CosyVoice2TTS")
            candidates.append(Path(sys.executable).resolve().parent.parent / "CosyVoice2TTS")
    except Exception:
        pass

    for path in candidates:
        try:
            if _find_python(path) is not None:
                return path
        except Exception:
            continue
    return None


def _find_python(home) -> "Path | None":
    from pathlib import Path
    if home is None:
        return None
    home = Path(home)
    for rel in ((".venv", "Scripts", "python.exe"),
                ("venv", "Scripts", "python.exe"),
                ("Scripts", "python.exe"),
                ("python.exe",)):
        candidate = home.joinpath(*rel)
        if candidate.is_file():
            return candidate
    return None


def find_cosyvoice_python(home=None) -> "Path | None":
    """Public helper: the venv python of a CosyVoice2 deployment."""
    return _find_python(find_cosyvoice_home() if home is None else home)


def find_cosyvoice_model(home) -> "Path | None":
    from pathlib import Path
    if home is None:
        return None
    home = Path(home)
    for rel in (("pretrained_models", "CosyVoice2-0.5B"),
                ("CosyVoice", "pretrained_models", "CosyVoice2-0.5B"),
                ("CosyVoice2-0.5B",)):
        candidate = home.joinpath(*rel)
        if candidate.is_dir():
            return candidate
    return None


class CosyVoiceLauncher:
    """管理本地 CosyVoice2 服务进程的启停。"""

    def __init__(self, client: CosyVoiceClient | None = None) -> None:
        self.client = client or CosyVoiceClient()
        self.proc = None

    # ---------------------------------------------------------- 状态查询
    @property
    def running(self) -> bool:
        return self.client.available

    def installed(self) -> bool:
        return find_cosyvoice_home() is not None

    def python_path(self):
        return _find_python(find_cosyvoice_home())

    # ---------------------------------------------------------- 启动
    def start(self, device: str = "cpu", wait: float = 90.0, *,
              progress=None, env_extra: dict | None = None,
              on_proc=None) -> tuple[bool, str]:
        """拉起服务并等待就绪。返回 (成功, 说明)。

        可选 ``progress(text, percent)``、``env_extra``（如
        ``CUDA_VISIBLE_DEVICES``）与 ``on_proc``（拿到 Popen 便于取消），
        均为关键字参数，默认行为与旧调用完全一致。
        """
        import os
        import subprocess
        import time
        from pathlib import Path

        if self.running:
            return True, "服务已在运行"
        home = find_cosyvoice_home()
        if home is None:
            return False, "未找到 CosyVoice2 部署目录"
        python = _find_python(home)
        if python is None:
            return False, f"部署目录缺少 Python 环境：{home}"
        model = find_cosyvoice_model(home)
        if model is None:
            return False, f"部署目录缺少模型权重：{home}"
        try:
            from .paths import cosyvoice_server_script, data_dir
            script = cosyvoice_server_script()
        except Exception as exc:
            return False, f"找不到服务脚本：{exc}"
        if not Path(script).is_file():
            return False, f"服务脚本不存在：{script}"

        src = home / "CosyVoice"
        env = dict(os.environ)
        if src.is_dir():
            env["BLUEFISH_COSYVOICE_DIR"] = str(src)
        env["BLUEFISH_COSYVOICE_HOME"] = str(home)
        try:
            env["BLUEFISH_DATA_DIR"] = str(data_dir())
        except Exception:
            pass
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        # CosyVoice 依赖 Matcha-TTS，后者 import matplotlib，还会用到 HF/diffusers。
        # 若不指路，matplotlib 在受限环境里会一路兜底到进程 cwd，把
        # matplotlib-xxxxxxxx 字体缓存丢进程序目录。统一收进
        # <CosyVoice2TTS>\cache\，与 speech_input.py / tts.py / app.py 保持一致。
        try:
            cache_root = home / "cache"
            mpl_cache = cache_root / "matplotlib"
            mpl_cache.mkdir(parents=True, exist_ok=True)
            env["MPLCONFIGDIR"] = str(mpl_cache)
            hf_cache = cache_root / "huggingface"
            hf_cache.mkdir(parents=True, exist_ok=True)
            env.setdefault("HF_HOME", str(hf_cache))
            temp_cache = cache_root / "tmp"
            temp_cache.mkdir(parents=True, exist_ok=True)
            env["TMP"] = str(temp_cache)
            env["TEMP"] = str(temp_cache)
            env["TMPDIR"] = str(temp_cache)
        except Exception:
            pass

        cmd = [str(python), str(script),
               "--device", "gpu" if str(device).lower() == "gpu" else "cpu",
               "--model", str(model)]
        if env_extra:
            for name, value in env_extra.items():
                if value is not None and str(value) != "":
                    env[str(name)] = str(value)
        flags = 0
        if os.name == "nt":
            flags = 0x08000000  # CREATE_NO_WINDOW
        log_path = home / "cache" / "cosyvoice_server.log"
        log_handle = None
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_handle = open(log_path, "a", encoding="utf-8", errors="replace")
            log_handle.write(
                f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} "
                f"CosyVoice2 device={device} =====\n")
            log_handle.flush()
            self.proc = subprocess.Popen(
                cmd, cwd=str(Path(script).parent.parent), env=env,
                stdin=subprocess.DEVNULL, stdout=log_handle,
                stderr=subprocess.STDOUT, creationflags=flags)
        except Exception as exc:
            return False, f"启动失败：{type(exc).__name__}: {exc}"
        finally:
            if log_handle is not None:
                try:
                    log_handle.close()
                except Exception:
                    pass

        if callable(on_proc):
            try:
                on_proc(self.proc)
            except Exception:
                pass
        self._emit_progress(progress, "正在加载 CosyVoice2 模型…", 5)
        deadline = time.time() + max(10.0, float(wait))
        started = time.time()
        last_note = started
        while time.time() < deadline:
            if self.proc.poll() is not None:
                return False, (f"服务进程已退出（代码 {self.proc.returncode}）"
                               + self._log_tail())
            if self.client.available:
                self._emit_progress(progress, "CosyVoice2 已就绪", 100)
                return True, "服务已就绪"
            elapsed = time.time() - started
            # Health polling is the only signal the server exposes; estimate a
            # moving percentage (typical first load 30–90 s) and never exceed 99.
            # ``wait`` is a timeout, not the expected startup time.
            percent = min(95, 5 + int(elapsed / 45.0 * 90))
            if time.time() - last_note > 2.0:
                last_note = time.time()
                self._emit_progress(progress, "正在加载 CosyVoice2 模型…", percent)
            sleep_for = 0.5 if elapsed > 15 else 1.0
            time.sleep(sleep_for)
        self._emit_progress(progress, "等待服务就绪超时", 0)
        return False, ("等待服务就绪超时（模型首次加载可能较慢）"
                       + self._log_tail())

    def _log_tail(self, chars: int = 600) -> str:
        try:
            home = find_cosyvoice_home()
            if home is None:
                return ""
            path = Path(home) / "cache" / "cosyvoice_server.log"
            if not path.is_file():
                return ""
            text = path.read_text(encoding="utf-8", errors="replace").strip()
            text = text[-chars:] if len(text) > chars else text
            return ("\n" + text) if text else ""
        except Exception:
            return ""

    @staticmethod
    def _emit_progress(callback, text: str, percent: int) -> None:
        if not callable(callback):
            return
        try:
            callback(text, int(percent))
        except Exception:
            pass

    def stop(self) -> None:
        proc, self.proc = self.proc, None
        if proc is None:
            return
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def stream_synthesize(self, text: str, speed: float = 1.0,
                          speaker: str = "") -> Iterator[bytes]:
        """Yield WAV chunks as soon as the server generates them."""
        text = (text or "").strip()
        if not text:
            raise CosyVoiceError("文本为空")
        payload = {
            "text": text,
            "speed": max(0.5, min(2.0, float(speed))),
        }
        if speaker:
            payload["speaker"] = speaker
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            f"{self.url}/tts_stream", data=data,
            headers={"Content-Type": "application/json; charset=utf-8",
                     "Accept": "application/x-ndjson"},
            method="POST")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                for raw in response:
                    raw = raw.strip()
                    if not raw:
                        continue
                    try:
                        item = json.loads(raw.decode("utf-8"))
                    except Exception as exc:
                        raise CosyVoiceError(f"流式响应损坏：{exc}") from exc
                    if item.get("error"):
                        raise CosyVoiceError(str(item["error"]))
                    import base64
                    audio = base64.b64decode(item.get("audio") or "")
                    if len(audio) > 44 and audio[:4] == b"RIFF":
                        yield audio
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", "replace")[:200]
            except Exception:
                pass
            raise CosyVoiceError(f"流式合成失败 HTTP {exc.code} {detail}".strip()) from exc
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            raise CosyVoiceError(f"无法连接 CosyVoice 服务：{exc}") from exc
