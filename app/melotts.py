"""MeloTTS 本地语音服务的客户端。

MeloTTS 依赖 torch 与约 200 MB 模型（首次加载自动下载），**不随主程序打包**：
它作为独立进程运行（见 ``tools/melotts_server.py``），通过本机 HTTP 提供
合成能力。

本模块刻意不导入 torch / melo 任何模块——主程序只做 HTTP 调用，这样没装
MeloTTS 的机器上其他语音后端（Piper / SAPI / CosyVoice2）完全不受影响。
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_URL = "http://127.0.0.1:50123"
PORT = 50123

# 探活要快，合成可以慢一点（首次英文按需加载还会触发模型下载）
PROBE_TIMEOUT = 0.5
SYNTH_TIMEOUT = 180.0

DEFAULT_VOICE = "ZH_FEMALE"

# 设计稿 settings-appearance.html「MeloTTS 音色」：
# 中文·女声（ZH_FEMALE）、英文·女声（EN_FEMALE）；中文模型支持中英混读。
VOICES: list[dict] = [
    {"key": "ZH_FEMALE", "label": "中文·女声（ZH_FEMALE）",
     "language": "ZH", "speaker": "ZH"},
    {"key": "EN_FEMALE", "label": "英文·女声（EN_FEMALE）",
     "language": "EN", "speaker": "EN-US"},
]
VOICE_KEYS = tuple(item["key"] for item in VOICES)

# 兼容别名：配置 / 旧 UI / 服务端传入的语言或音色名。
_VOICE_ALIASES = {
    "ZH_FEMALE": "ZH_FEMALE", "ZH-FEMALE": "ZH_FEMALE",
    "ZH": "ZH_FEMALE", "ZH_CN": "ZH_FEMALE", "ZH-CN": "ZH_FEMALE",
    "ZH_MIX_EN": "ZH_FEMALE", "ZH-MIX-EN": "ZH_FEMALE",
    "CHINESE": "ZH_FEMALE", "CN": "ZH_FEMALE",
    "EN_FEMALE": "EN_FEMALE", "EN-FEMALE": "EN_FEMALE",
    "EN": "EN_FEMALE", "EN_US": "EN_FEMALE", "EN-US": "EN_FEMALE",
    "ENGLISH": "EN_FEMALE",
}


class MeloTTSError(RuntimeError):
    """MeloTTS 服务不可用或合成失败。"""


def normalize_voice(value) -> str:
    """把任意音色写法归一为 ``ZH_FEMALE`` 或 ``EN_FEMALE``。"""
    if isinstance(value, dict):
        value = value.get("key") or value.get("voice") or ""
    text = str(value or "").strip().upper().replace(" ", "_")
    return _VOICE_ALIASES.get(text, DEFAULT_VOICE)


def voice_info(value) -> dict:
    """返回音色描述字典；未知值回落到默认音色。"""
    key = normalize_voice(value)
    for item in VOICES:
        if item["key"] == key:
            return dict(item)
    return dict(VOICES[0])


def voice_label(value) -> str:
    return str(voice_info(value)["label"])


def language_for_voice(value) -> str:
    return str(voice_info(value)["language"])


def speaker_for_voice(value) -> str:
    return str(voice_info(value)["speaker"])


class MeloTTSClient:
    """访问本地 MeloTTS HTTP 服务的极简客户端。"""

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
    def health(self, timeout: float = PROBE_TIMEOUT) -> dict | None:
        """服务在线时返回 ``/health`` 自述信息，否则 None（不抛异常）。

        注意：服务进程在线但模型尚未加载完成时返回的字典里
        ``ready=False, loading=True``；``available`` 只表示 HTTP 可达，
        真正能否合成请看 ``ready`` / :attr:`ready`。
        """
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
        """HTTP 服务是否在线（不代表模型已经加载完成）。"""
        return self.health() is not None

    @property
    def ready(self) -> bool:
        """模型是否加载完成且没有错误，可以立即合成。"""
        info = self.health()
        return bool(info and info.get("ready") and not info.get("error"))

    def synthesize(self, text: str, speed: float = 1.0,
                   voice: str = DEFAULT_VOICE,
                   timeout: float | None = None) -> bytes:
        """合成语音，返回 WAV 字节；失败抛 :class:`MeloTTSError`。"""
        text = (text or "").strip()
        if not text:
            raise MeloTTSError("文本为空")
        payload = {
            "text": text,
            "voice": normalize_voice(voice),
            "speed": max(0.5, min(2.0, float(speed))),
        }
        try:
            body = self._open("/tts", payload, timeout=timeout)
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                raw = exc.read().decode("utf-8", "replace")[:300]
                try:
                    payload = json.loads(raw)
                    detail = str(payload.get("error") or raw)
                except Exception:
                    detail = raw
            except Exception:
                pass
            message = f"MeloTTS 合成失败（HTTP {exc.code}）"
            if detail:
                message += f"：{detail}"
            raise MeloTTSError(message) from exc
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            raise MeloTTSError(f"无法连接 MeloTTS 服务：{exc}") from exc
        if len(body) < 44 or body[:4] != b"RIFF":
            raise MeloTTSError("MeloTTS 服务返回的不是 WAV 音频")
        return body

    def shutdown(self, timeout: float = 2.0) -> bool:
        """请求服务退出（POST /stop）；服务未运行时返回 False。"""
        try:
            self._open("/stop", {"stop": True}, timeout=timeout)
            return True
        except Exception:
            return False


# ---------------------------------------------------------------- 服务拉起
# MeloTTS 跑在独立 venv 里，这里只负责找到它、拉起它、等它 ready，
# 不在主程序进程内导入 torch / melo。

def _base_dir() -> "Path":
    from .paths import BASE_DIR
    return BASE_DIR


def find_melotts_home() -> "Path | None":
    """定位 MeloTTS 部署目录（含 .venv、MeloTTS 源码）；找不到返回 None。"""
    try:
        from .paths import melotts_home
        home = Path(melotts_home())
    except Exception:
        return None
    try:
        return home if home.is_dir() else None
    except Exception:
        return None


def _find_python(home) -> "Path | None":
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


def find_melotts_python(home=None) -> "Path | None":
    """Public helper: the venv python of a MeloTTS deployment."""
    return _find_python(find_melotts_home() if home is None else home)


def _site_packages_dirs(home: Path) -> list[Path]:
    return [
        home / ".venv" / "Lib" / "site-packages",
        home / "venv" / "Lib" / "site-packages",
        home / "Lib" / "site-packages",
        home / "site-packages",
    ]


def _has_melo_package(home: Path) -> bool:
    """检查 MeloTTS 的 ``melo`` 包是否存在（源码或 site-packages 均可）。"""
    home = Path(home)
    for rel in (("MeloTTS", "melo", "api.py"), ("melo", "api.py")):
        try:
            if home.joinpath(*rel).is_file():
                return True
        except Exception:
            continue
    for site in _site_packages_dirs(home):
        try:
            if (site / "melo" / "api.py").is_file():
                return True
            if any(site.glob("melotts-*.dist-info")) or any(site.glob("melo-*.dist-info")):
                return True
            if any(site.glob("__editable__*melotts*")):
                return True
        except Exception:
            continue
    return False


def melotts_installed(home=None) -> bool:
    """部署产物是否齐全：venv python + melo 包 + 服务脚本。"""
    home = find_melotts_home() if home is None else Path(home)
    if home is None:
        return False
    try:
        if not home.is_dir():
            return False
        if _find_python(home) is None:
            return False
        if not _has_melo_package(home):
            return False
        from .paths import melotts_server_script
        return bool(melotts_server_script().is_file())
    except Exception:
        return False


class MeloTTSLauncher:
    """管理本地 MeloTTS 服务进程的启停。"""

    def __init__(self, client: MeloTTSClient | None = None) -> None:
        self.client = client or MeloTTSClient()
        self.proc = None

    # ---------------------------------------------------------- 状态查询
    @property
    def running(self) -> bool:
        """服务是否已就绪（HTTP 在线且模型加载完成、无错误）。"""
        info = self.client.health()
        return bool(info and info.get("ready") and not info.get("error"))

    def installed(self) -> bool:
        return melotts_installed()

    def home(self):
        return find_melotts_home()

    def python_path(self):
        return _find_python(find_melotts_home())

    def log_path(self) -> "Path | None":
        home = find_melotts_home()
        if home is None:
            return None
        return Path(home) / "cache" / "melotts_server.log"

    # ---------------------------------------------------------- 启动
    def start(self, device: str = "cpu", wait: float = 900.0, *,
              progress=None, env_extra: dict | None = None,
              on_proc=None, cancel_check=None) -> tuple[bool, str]:
        """拉起服务并等待模型就绪。返回 (成功, 说明)。

        可选 ``progress(text, percent)``、``env_extra``（额外环境变量）、
        ``on_proc``（拿到 Popen 便于取消/跟踪）与 ``cancel_check``（返回
        True 时提前结束等待），均为关键字参数。
        """
        import subprocess
        import time
        from pathlib import Path

        if self.running:
            return True, "服务已在运行"
        info = self.client.health()
        if info is not None:
            if info.get("ready") and not info.get("error"):
                return True, "服务已在运行"
            if info.get("error"):
                # 已有异常实例：先请它退出，再重新拉起（清理上一次加载失败）。
                self._shutdown_client()
                if not self._wait_gone(6.0):
                    return False, f"MeloTTS 服务异常：{info.get('error')}"
            elif info.get("loading") or not info.get("ready"):
                # 已有实例正在加载（例如手动启动）：等它就绪，不重复起进程。
                return self._wait_ready(
                    None, time.time() + max(10.0, float(wait)),
                    progress, cancel_check)
            else:
                self._shutdown_client()
                if not self._wait_gone(6.0):
                    return False, "已有 MeloTTS 服务占用端口，无法启动新实例"

        home = find_melotts_home()
        if home is None:
            return False, "未找到 MeloTTS 部署目录"
        python = _find_python(home)
        if python is None:
            return False, f"部署目录缺少 Python 环境：{home}"
        if not _has_melo_package(home):
            return False, (f"部署目录缺少 MeloTTS 源码或 melo 包：{home}"
                           "（请重新运行 install_melotts.bat）")
        try:
            from .paths import melotts_server_script
            script = melotts_server_script()
        except Exception as exc:
            return False, f"找不到服务脚本：{exc}"
        if not Path(script).is_file():
            return False, f"服务脚本不存在：{script}"

        env = dict(os.environ)
        cache = Path(home) / "cache"
        mpl_cache = cache / "matplotlib"
        hf_cache = cache / "huggingface"
        tmp_dir = cache / "tmp"
        for folder in (cache, mpl_cache, hf_cache, tmp_dir):
            try:
                folder.mkdir(parents=True, exist_ok=True)
            except OSError:
                pass
        env["BLUEFISH_MELOTTS_HOME"] = str(home)
        env.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
        env.setdefault("HF_HOME", str(hf_cache))
        env.setdefault("HUGGINGFACE_HUB_CACHE", str(hf_cache / "hub"))
        env.setdefault("MPLCONFIGDIR", str(mpl_cache))
        env.setdefault("XDG_CACHE_HOME", str(cache))
        env.setdefault("TMP", str(tmp_dir))
        env.setdefault("TEMP", str(tmp_dir))
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        try:
            from .paths import data_dir
            env.setdefault("BLUEFISH_DATA_DIR", str(data_dir()))
        except Exception:
            pass
        log_path = cache / "melotts_server.log"
        if env_extra:
            for name, value in env_extra.items():
                if value is not None and str(value) != "":
                    env[str(name)] = str(value)

        device_arg = "cuda" if str(device).lower() in ("gpu", "cuda") else "cpu"
        cmd = [str(python), "-u", str(script),
               "--device", device_arg,
               "--host", "127.0.0.1", "--port", str(PORT),
               "--log", str(log_path)]
        flags = 0
        if os.name == "nt":
            flags = 0x08000000  # CREATE_NO_WINDOW
        try:
            self.proc = subprocess.Popen(
                cmd, cwd=str(home), env=env,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, creationflags=flags)
        except Exception as exc:
            return False, f"启动失败：{type(exc).__name__}: {exc}"
        if callable(on_proc):
            try:
                on_proc(self.proc)
            except Exception:
                pass
        return self._wait_ready(
            self.proc, time.time() + max(10.0, float(wait)),
            progress, cancel_check)

    def _wait_ready(self, proc, deadline: float, progress, cancel_check=None
                    ) -> tuple[bool, str]:
        import time
        started = time.time()
        wait_total = max(10.0, deadline - started)
        self._emit_progress(progress, "正在加载 MeloTTS 模型（首次使用会自动下载，约 200 MB）…", 5)
        last_note = 0.0
        while time.time() < deadline:
            if callable(cancel_check):
                try:
                    if cancel_check():
                        return False, "已取消"
                except Exception:
                    pass
            if proc is not None:
                try:
                    if proc.poll() is not None:
                        # 进程已退出：不保留失效的 Popen 引用，避免调用方
                        # 误以为服务仍在运行/需要再 stop。
                        if proc is self.proc:
                            self.proc = None
                        return False, (f"服务进程已退出（代码 {proc.returncode}）"
                                       + self._log_tail())
                except Exception:
                    pass
            info = self.client.health(timeout=0.5)
            if info is not None:
                if info.get("error"):
                    return False, (f"MeloTTS 模型加载失败：{info.get('error')}"
                                   + self._log_tail())
                if info.get("ready"):
                    self._emit_progress(progress, "MeloTTS 已就绪", 100)
                    return True, "服务已就绪"
            elapsed = time.time() - started
            # ``wait`` is a timeout (15 minutes for a cold model download),
            # not the expected loading time.  Using it as the progress
            # denominator kept the UI parked at 8% for the whole startup.
            expected = max(15.0, min(45.0, wait_total))
            percent = min(95, 5 + int(elapsed / expected * 90))
            if time.time() - last_note > 2.0:
                last_note = time.time()
                note = "正在加载 MeloTTS 模型（首次使用会自动下载，约 200 MB）…"
                if info and info.get("loading_language"):
                    note = f"正在加载 MeloTTS 模型（{info.get('loading_language')}）…"
                self._emit_progress(progress, note, percent)
            time.sleep(0.5 if elapsed > 15 else 1.0)
        self._emit_progress(progress, "等待服务就绪超时", 0)
        return False, "等待服务就绪超时（模型首次下载可能较慢）"

    def _shutdown_client(self) -> None:
        try:
            self.client.shutdown(timeout=2.0)
        except Exception:
            pass

    def _wait_gone(self, seconds: float = 5.0) -> bool:
        import time
        deadline = time.time() + max(0.1, float(seconds))
        while time.time() < deadline:
            if self.client.health(timeout=0.3) is None:
                return True
            time.sleep(0.2)
        return self.client.health(timeout=0.3) is None

    def _log_tail(self, chars: int = 600) -> str:
        try:
            path = self.log_path()
            if path is None or not Path(path).is_file():
                return ""
            text = Path(path).read_text(encoding="utf-8", errors="replace").strip()
            text = text[-chars:] if len(text) > chars else text
            return ("\n" + text) if text else ""
        except Exception:
            return ""

    def stop(self) -> None:
        self._shutdown_client()
        proc, self.proc = self.proc, None
        if proc is not None:
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
            if proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=3)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
        else:
            # 手动启动的服务：等待 /stop 生效。
            self._wait_gone(5.0)

    @staticmethod
    def _emit_progress(callback, text: str, percent: int) -> None:
        if not callable(callback):
            return
        try:
            callback(text, int(percent))
        except Exception:
            pass
