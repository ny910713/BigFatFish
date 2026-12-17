"""本地服务管理器：语音识别（FunASR）/ 语音合成（CosyVoice2、MeloTTS）/ 生图（ComfyUI）。

四个服务都是**独立进程**，主程序只负责「部署 / 启动 / 停止 / 探活」，
绝不 import torch / funasr / comfyui 的依赖。全部耗时操作都在后台线程里跑，
Tk 主线程只调用本模块的同步短方法。

UI 接口契约（settings 任务按此调用）
====================================
初始化：``app.local_services`` 就是 :class:`LocalServiceManager` 实例。

只读查询（任意线程、不阻塞、不联网，UI 可每帧调用）::

    mgr.specs()      -> [{"key","name","desc","port"}]        静态描述
    mgr.snapshot()   -> [{"key","name","desc","state","badge","action",
                          "percent","deployed","running","managed","message"}]
    mgr.refresh()    -> 启动一次后台探活（部署产物 + /health），立刻返回 snapshot()
    mgr.set_listener(fn)  # fn(snapshot) 在主线程被调用（可选）

``snapshot()`` 元素字段：

================  ==========================================================
key               ``asr`` / ``tts`` / ``melo`` / ``image``
name              ``语音识别`` / ``语音合成`` / ``语音合成（MeloTTS）`` / ``生图``
desc              设计稿原文副标题（含端口信息）
state             ``undeployed`` / ``deploying`` / ``stopped`` / ``loading``
                  / ``ready`` / ``error``
badge             未部署 / ``部署中 N%`` / 未启动 / ``加载中 N%`` / 已就绪 / 出错
action            部署 / 取消 / 启动 / 取消 / 停止（error 时给 部署/启动 重试）
percent           int 0..99，仅 deploying / loading 非零
deployed          bool 部署产物齐全
running           bool 探活通过（未探活前为 False）
managed           bool 本程序是否接管该服务（True=切换显卡时自动停止/重载；
                  False=ComfyUI，按设计稿「不在本程序管理」，切换后需手动重启）
message           str 最近一次错误/提示文案（正常时为空串）
================  ==========================================================

动作（任意线程可调用；立即返回，内部起后台线程；失败不抛异常）::

    mgr.deploy(key, progress=None, done=None) -> bool
    mgr.start(key, progress=None, done=None) -> bool
    mgr.stop(key, done=None) -> bool          # deploying/loading 时即「取消」
    mgr.deploy_all_pending(progress=None, done=None) -> int   # 返回待部署数量

回调约定（全部由 ``app.post`` 投递到 Tk 主线程后执行）::

    progress(text: str, percent: int)    # 文字在前、百分比在后，0..99 单调
    done(ok: bool, message: str)

失败反馈：``done(False, message)`` + ``snapshot()`` 里该行 ``state="error"``、
``badge="出错"``、``message=原因``；下一次 部署/启动/停止 会清除 error 状态。

退出：``mgr.shutdown()`` 只终止**本程序启动并跟踪**的进程（保留原有退出行为）。
"""
from __future__ import annotations

import os
import queue
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable

from . import comfyui, hardware, speech_input
from .cosyvoice import (
    CosyVoiceClient,
    CosyVoiceLauncher,
    find_cosyvoice_home,
    find_cosyvoice_model,
    find_cosyvoice_python,
)
from .paths import BASE_DIR, cosyvoice_server_script, log_dir, project_root
from .melotts import (
    MeloTTSClient,
    MeloTTSLauncher,
    find_melotts_home,
    melotts_installed,
)

CREATE_NO_WINDOW = 0x08000000
Progress = Callable[[str, int], None]
Done = Callable[[bool, str], None]

SERVICE_ORDER = ("asr", "tts", "melo", "image")
# ComfyUI is a separate portable project; the app can detect/start it but
# cannot install it.  Keep it out of pending counts and one-click deployment.
MANUAL_DEPLOY_KEYS = frozenset({"image"})
AUTO_DEPLOY_KEYS = frozenset(key for key in SERVICE_ORDER
                             if key not in MANUAL_DEPLOY_KEYS)

# 设计稿 settings-model.html「本地服务」面板的文案，原样保留。
SERVICE_SPECS: dict[str, dict] = {
    "asr": {
        "key": "asr",
        "name": "语音识别",
        "desc": "FunASR · paraformer-zh-streaming · CPU 推理 · 端口 50122",
        "port": 50122,
    },
    "tts": {
        "key": "tts",
        "name": "语音合成",
        "desc": "CosyVoice2 · 跟随上方 GPU 选择 · 首次加载约 30–90 秒",
        "port": 50121,
    },
    "melo": {
        "key": "melo",
        "name": "语音合成（MeloTTS）",
        "desc": "MeloTTS · 中英混读 · CPU 推理 · 首次加载自动下载中英模型（约 200 MB）· 端口 50123",
        "port": 50123,
    },
    "image": {
        "key": "image",
        "name": "生图",
        "desc": "ComfyUI · 跟随上方 GPU 选择 · 显存约 6 GB",
        "port": 8188,
    },
}

# 设计稿 GPU 切换弹窗：「生图服务 ComfyUI 不在本程序管理」——切换显卡时
# 只有 managed=True 的服务会随模型自动停止 / 重载。
MANAGED_KEYS = frozenset({"asr", "tts", "melo"})

# 安装脚本里的阶段标记，如 "[2/4] Installing PyTorch ..."。
_STAGE_RE = re.compile(r"\[\s*(\d+)\s*/\s*(\d+)\s*\]")
_INSTALL_BATS = {
    "tts": "install_cosyvoice2.bat",
    "asr": "install_funasr.bat",
    "melo": "install_melotts.bat",
}
# 首次部署可能要下载几 GB 依赖，给足时间；超时即视为失败并结束子进程。
_INSTALL_TIMEOUT = 5400.0
# MeloTTS 首次启动会自动下载中英模型（约 200 MB），给足 15 分钟。
_START_TIMEOUTS = {"asr": 420.0, "tts": 300.0, "melo": 900.0, "image": 480.0}
_EXPECTED_SECONDS = {"asr": 45.0, "tts": 75.0, "melo": 120.0, "image": 40.0}

_BADGE_READY = "已就绪"
_BADGE_OFF = "未部署"
_BADGE_IDLE = "未启动"
_BADGE_ERROR = "出错"


def _decode_line(raw: bytes) -> str:
    """Installer output mixes chcp 65001 and GBK (pause/echo); markers are ASCII."""
    if isinstance(raw, str):
        return raw
    try:
        return raw.decode("utf-8", "replace")
    except Exception:
        return str(raw)


def _tail(text: str, limit: int = 600) -> str:
    value = str(text or "").strip()
    return value[-limit:] if len(value) > limit else value


class LocalServiceManager:
    """本地服务生命周期管理器（部署 / 启动 / 停止 / 探活）。

    :param app: PetApp（用于 ``app.post``、``app.cfg``、``app.llm``、日志）
    :param config: 直接注入配置对象（测试用）
    :param llm: 直接注入 LLMService（测试用）
    :param post: 直接注入主线程投递函数（测试用；默认 ``app.post``）
    :param auto_refresh: 构造后是否立刻后台探活一次（默认 True）
    """

    def __init__(self, app: Any = None, *, config: Any = None, llm: Any = None,
                 post: Callable[[Callable], None] | None = None,
                 auto_refresh: bool = True) -> None:
        self._app = app
        self._cfg = config if config is not None else getattr(app, "cfg", None)
        self._llm_injected = llm
        self._post_fn = post
        self._lock = threading.RLock()
        self._jobs: dict[str, dict] = {}
        self._procs: dict[str, subprocess.Popen] = {}
        self._handles: dict[str, Any] = {}
        self._launchers: dict[str, Any] = {}
        self._health: dict[str, bool] = {key: False for key in SERVICE_ORDER}
        self._deployed_cache: dict[str, tuple[float, bool]] = {}
        self._errors: dict[str, str] = {}
        self._listener: Callable[[list[dict]], None] | None = None
        self._probing = False
        self._last_notify = 0.0
        self._cosy_client = CosyVoiceClient()
        self._melo_client = MeloTTSClient()
        if auto_refresh:
            try:
                self.refresh()
            except Exception:
                pass

    # ------------------------------------------------------------- 基础属性
    @property
    def _llm(self):
        if self._llm_injected is not None:
            return self._llm_injected
        return getattr(self._app, "llm", None)

    def _post(self, fn: Callable) -> None:
        """Run ``fn`` on the Tk main thread (or inline when nothing is wired)."""
        if fn is None:
            return
        poster = self._post_fn
        if poster is None:
            poster = getattr(self._app, "post", None)
        if callable(poster):
            try:
                poster(fn)
                return
            except Exception:
                pass
        try:
            fn()
        except Exception:
            pass

    def _log(self, message: str) -> None:
        logger = getattr(self._app, "_log", None)
        if callable(logger):
            try:
                logger(f"local_services: {message}")
            except Exception:
                pass

    @staticmethod
    def _spec(key: str) -> dict | None:
        return SERVICE_SPECS.get(str(key or ""))

    # ------------------------------------------------------------- 查询接口
    def specs(self) -> list[dict]:
        """Static rows: key / name / desc / port (no probing)."""
        return [dict(SERVICE_SPECS[key]) for key in SERVICE_ORDER]

    def snapshot(self) -> list[dict]:
        """Current rows for the service panel; cheap and never blocks."""
        return [self._row(key) for key in SERVICE_ORDER]

    def state(self, key: str) -> str:
        return str(self._row(key)["state"])

    def percent(self, key: str) -> int:
        return int(self._row(key)["percent"])

    def deployed(self, key: str) -> bool:
        return bool(self._row(key)["deployed"])

    def running(self, key: str) -> bool:
        return bool(self._row(key)["running"])

    def ready_count(self) -> int:
        return sum(1 for row in self.snapshot() if row["state"] == "ready")

    def pending_count(self) -> int:
        return sum(1 for row in self.snapshot()
                   if not row["deployed"] and row["key"] in AUTO_DEPLOY_KEYS)

    def set_listener(self, fn: Callable[[list[dict]], None] | None) -> None:
        """Register ``fn(snapshot)``; called on the Tk main thread on changes."""
        self._listener = fn

    def refresh(self) -> list[dict]:
        """Kick a background deploy/health probe; return the current cache."""
        with self._lock:
            if self._probing:
                return self.snapshot()
            self._probing = True
        threading.Thread(target=self._probe_worker, daemon=True).start()
        return self.snapshot()

    def _probe_worker(self) -> None:
        try:
            for key in SERVICE_ORDER:
                deployed = self._probe_deployed(key)
                with self._lock:
                    self._deployed_cache[key] = (time.time(), bool(deployed))
                if deployed:
                    health = self._probe_health(key)
                    with self._lock:
                        self._health[key] = bool(health)
                else:
                    with self._lock:
                        self._health[key] = False
            self._reap_dead_procs()
        except Exception as exc:
            self._log(f"probe failed: {type(exc).__name__}: {exc}")
        finally:
            with self._lock:
                self._probing = False
            self._notify(force=True)

    # ------------------------------------------------------------- 行数据
    def _row(self, key: str) -> dict:
        spec = self._spec(key)
        if spec is None:
            return {}
        with self._lock:
            job = dict(self._jobs[key]) if key in self._jobs else None
            error = self._errors.get(key, "")
        deployed = self._is_deployed(key)
        running = self._is_running(key)
        percent = 0
        message = error
        if job is not None:
            percent = int(job.get("percent", 0) or 0)
            message = str(job.get("text") or "")
            state = "deploying" if job.get("kind") == "deploy" else "loading"
        elif not deployed:
            state = "error" if error else "undeployed"
        elif running:
            state = "ready"
        elif error:
            state = "error"
        else:
            state = "stopped"
        if (key in MANUAL_DEPLOY_KEYS and not deployed and job is None):
            state = "undeployed"
            badge, action = "需手动安装", "说明"
        else:
            badge, action = self._badge_action(state, percent, deployed)
        return {
            "key": key,
            "name": spec["name"],
            "desc": spec["desc"],
            "port": int(spec["port"]),
            "state": state,
            "badge": badge,
            "action": action,
            "percent": max(0, min(99, percent)),
            "deployed": bool(deployed),
            "running": bool(running),
            "managed": key in MANAGED_KEYS,
            "message": message,
        }

    @staticmethod
    def _badge_action(state: str, percent: int, deployed: bool) -> tuple[str, str]:
        percent = max(0, min(99, int(percent)))
        if state == "deploying":
            return f"部署中 {percent}%", "取消"
        if state == "loading":
            return f"加载中 {percent}%", "取消"
        if state == "ready":
            return _BADGE_READY, "停止"
        if state == "undeployed":
            return _BADGE_OFF, "部署"
        if state == "stopped":
            return _BADGE_IDLE, "启动"
        # error：已部署就允许重试启动，未部署就重试部署。
        return _BADGE_ERROR, ("启动" if deployed else "部署")

    # ------------------------------------------------------------- 状态探测
    def _is_deployed(self, key: str) -> bool:
        with self._lock:
            cached = self._deployed_cache.get(key)
        if cached is not None and time.time() - cached[0] < 3.0:
            return bool(cached[1])
        value = self._probe_deployed(key)
        with self._lock:
            self._deployed_cache[key] = (time.time(), bool(value))
        return bool(value)

    def _probe_deployed(self, key: str) -> bool:
        """检测部署产物：venv + 模型/源码 + 服务脚本（纯文件系统，很快）。"""
        try:
            if key == "asr":
                return speech_input.funasr_installed()
            if key == "tts":
                home = find_cosyvoice_home()
                if home is None:
                    return False
                if find_cosyvoice_python(home) is None:
                    return False
                if find_cosyvoice_model(home) is None:
                    return False
                try:
                    if not cosyvoice_server_script().is_file():
                        return False
                except Exception:
                    return False
                # 源码目录用于 import cosyvoice，缺了就一定起不来。
                return (home / "CosyVoice" / "cosyvoice").is_dir()
            if key == "melo":
                # venv python + melo 包 + 服务脚本（见 app/melotts.py）
                return bool(melotts_installed())
            if key == "image":
                return bool(comfyui.installed())
        except Exception:
            return False
        return False

    def _probe_health(self, key: str) -> bool:
        """探活：/health（FunASR、CosyVoice2、MeloTTS）或 /system_stats（ComfyUI）。"""
        try:
            if key == "asr":
                return bool(speech_input.funasr_service_available(timeout=0.3))
            if key == "tts":
                return self._cosy_client.health(timeout=0.3) is not None
            if key == "melo":
                # /health 在模型加载完成前就会返回（ready=false），
                # 只有 ready=True 且无 error 才算真正可用。
                info = self._melo_client.health(timeout=0.3)
                return bool(info and info.get("ready") and not info.get("error"))
            if key == "image":
                return bool(comfyui.online(timeout=0.5))
        except Exception:
            return False
        return False

    def _is_running(self, key: str) -> bool:
        proc = self._live_proc(key)
        if proc is not None:
            # 本程序拉起的进程还活着：以探活缓存为准，但不要误判成没启动。
            with self._lock:
                return bool(self._health.get(key, False))
        with self._lock:
            return bool(self._health.get(key, False))

    def _live_proc(self, key: str) -> subprocess.Popen | None:
        with self._lock:
            proc = self._procs.get(key)
        if proc is None:
            return None
        try:
            if proc.poll() is None:
                return proc
        except Exception:
            pass
        self._forget_proc(key)
        return None

    def _forget_proc(self, key: str) -> None:
        with self._lock:
            self._procs.pop(key, None)
            self._launchers.pop(key, None)
            handle = self._handles.pop(key, None)
        if handle is not None:
            try:
                handle.close()
            except Exception:
                pass

    def _reap_dead_procs(self) -> None:
        for key in list(self._procs):
            if self._live_proc(key) is None:
                with self._lock:
                    self._health[key] = False

    # ------------------------------------------------------------- 回调工具
    def _notify(self, force: bool = False) -> None:
        listener = self._listener
        if listener is None:
            return
        now = time.time()
        if not force and now - self._last_notify < 0.35:
            return
        self._last_notify = now
        snapshot = self.snapshot()
        self._post(lambda: self._safe_listener(listener, snapshot))

    def _safe_listener(self, listener, snapshot) -> None:
        try:
            listener(snapshot)
        except Exception as exc:
            self._log(f"listener failed: {type(exc).__name__}: {exc}")

    def _emit_progress(self, callback: Progress | None, text: str, percent: int) -> None:
        if not callable(callback):
            return
        text = str(text or "")
        percent = max(0, min(99, int(percent)))
        self._post(lambda: self._safe_callback(callback, text, percent))

    def _emit_done(self, callback: Done | None, ok: bool, message: str) -> None:
        if not callable(callback):
            return
        ok = bool(ok)
        message = str(message or "")
        self._post(lambda: self._safe_callback(callback, ok, message))

    def _safe_callback(self, callback, first, second) -> None:
        try:
            callback(first, second)
        except Exception as exc:
            self._log(f"callback failed: {type(exc).__name__}: {exc}")

    # ------------------------------------------------------------- 任务状态
    def _register_job(self, key: str, kind: str) -> None:
        with self._lock:
            self._jobs[key] = {"kind": kind, "percent": 0, "text": "", "cancel": False}
            if kind == "start":
                self._health[key] = False
            self._errors.pop(key, None)
        self._notify(force=True)

    def _finish_job(self, key: str) -> None:
        with self._lock:
            self._jobs.pop(key, None)
        self._notify(force=True)

    def _job_cancelled(self, key: str) -> bool:
        with self._lock:
            job = self._jobs.get(key)
            return bool(job and job.get("cancel"))

    def _set_job_progress(self, key: str, text: str, percent: int) -> None:
        with self._lock:
            job = self._jobs.get(key)
            if job is None:
                return
            job["percent"] = max(int(job.get("percent", 0) or 0),
                                 max(0, min(99, int(percent))))
            job["text"] = str(text or "")
        self._notify()

    def _report(self, key: str, callback: Progress | None,
                text: str, percent: int) -> None:
        """Update the row progress and mirror it into the UI callback."""
        self._set_job_progress(key, text, percent)
        self._emit_progress(callback, text, percent)

    # ------------------------------------------------------------- 日志
    def _service_log_path(self, key: str) -> Path:
        try:
            folder = log_dir() / "services"
            folder.mkdir(parents=True, exist_ok=True)
            return folder / f"{key}.log"
        except Exception:
            return Path(os.devnull)

    def _open_service_log(self, key: str):
        try:
            path = self._service_log_path(key)
            handle = open(path, "a", encoding="utf-8", errors="replace")
            handle.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} {key} =====\n")
            handle.flush()
            return handle
        except Exception:
            return None

    def _log_tail(self, key: str, chars: int = 500) -> str:
        try:
            path = self._service_log_path(key)
            if not path.is_file():
                return ""
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                data = fh.read()
            text = _tail(data, chars)
            return ("\n" + text) if text else ""
        except Exception:
            return ""

    # ------------------------------------------------------------- 部署
    def deploy(self, key: str, progress: Progress | None = None,
               done: Done | None = None) -> bool:
        """部署单个服务；立即返回，后台执行（ComfyUI 只做检测并给部署指引）。"""
        key = str(key or "")
        if self._spec(key) is None:
            self._emit_done(done, False, "未知服务：" + key)
            return False
        with self._lock:
            if key in self._jobs:
                return False
        self._register_job(key, "deploy")
        name = str((self._spec(key) or {}).get("name") or key)
        self._set_job_progress(key, f"准备部署 {name}…", 1)
        threading.Thread(target=self._deploy_worker, args=(key, progress, done),
                         daemon=True).start()
        return True

    def _deploy_worker(self, key: str, progress: Progress | None,
                       done: Done | None) -> None:
        ok, message = False, ""
        try:
            ok, message = self._deploy_once(key, progress)
        except Exception as exc:  # noqa: BLE001
            ok, message = False, f"部署失败：{type(exc).__name__}: {exc}"
        cancelled = self._job_cancelled(key)
        self._finish_job(key)
        with self._lock:
            if ok:
                self._errors.pop(key, None)
                self._deployed_cache[key] = (time.time(), True)
            elif cancelled:
                self._errors[key] = ""
                message = "已取消部署"
            else:
                self._errors[key] = message
        self._notify(force=True)
        self._emit_done(done, ok, message)

    def _deploy_once(self, key: str, progress: Progress | None) -> tuple[bool, str]:
        spec = self._spec(key) or {}
        if key == "image":
            return self._deploy_image(progress)
        bat = self._install_bat(key)
        if bat is None:
            name = _INSTALL_BATS.get(key, "install_*.bat")
            return False, (f"找不到部署脚本 {name}：请确认程序目录完整"
                           "（install_cosyvoice2.bat / install_funasr.bat / "
                           "install_melotts.bat 应在主目录）")
        if self._is_deployed(key):
            self._report(key, progress, "已检测到部署产物", 99)
            return True, f"{spec.get('name', key)} 已部署"
        return self._run_installer(key, bat, progress)

    def _install_bat(self, key: str) -> Path | None:
        name = _INSTALL_BATS.get(key)
        if not name:
            return None
        candidates = []
        try:
            candidates.append(project_root() / name)
        except Exception:
            pass
        candidates.append(BASE_DIR / name)
        try:
            candidates.append(Path(__file__).resolve().parents[1] / name)
        except Exception:
            pass
        for candidate in candidates:
            try:
                if candidate.is_file():
                    return candidate
            except OSError:
                continue
        return None

    def _run_installer(self, key: str, bat: Path,
                       progress: Progress | None) -> tuple[bool, str]:
        name = str((self._spec(key) or {}).get("name") or key)
        self._report(key, progress,
                     f"正在部署 {name}（首次安装需要下载数 GB，请耐心等待）…", 2)
        # CosyVoice2 安装脚本会问 "CPU only / CUDA"，用 stdin 直接选：有独显就
        # 装 CUDA 版（服务要求「跟随 GPU」），否则 CPU 版。脚本末尾的 pause
        # 读到 EOF 会立即返回，不会卡住隐藏窗口。
        payload = b""
        if key == "tts":
            payload = b"2\r\n" if self._has_discrete_gpu() else b"1\r\n"
        flags = CREATE_NO_WINDOW if os.name == "nt" else 0
        stdin = subprocess.PIPE if payload else subprocess.DEVNULL
        try:
            proc = subprocess.Popen(
                ["cmd.exe", "/c", str(bat)], cwd=str(bat.parent),
                stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                creationflags=flags)
        except Exception as exc:
            return False, f"无法启动安装脚本：{type(exc).__name__}: {exc}"
        if payload and proc.stdin is not None:
            try:
                proc.stdin.write(payload)
                proc.stdin.close()
            except Exception:
                pass
        lines: queue.Queue = queue.Queue()

        def reader() -> None:
            try:
                for raw in proc.stdout or ():
                    lines.put(raw)
            except Exception:
                pass
            finally:
                lines.put(None)

        threading.Thread(target=reader, daemon=True).start()
        started = time.time()
        eof_at = 0.0
        percent = 2
        stage_cap = 8
        stage_floor = 2
        last_emit = started
        tail: list[str] = []
        eof = False
        while True:
            if self._job_cancelled(key):
                self._kill_process(proc)
                return False, "已取消部署"
            if time.time() - started > _INSTALL_TIMEOUT:
                self._kill_process(proc)
                return False, "部署超时（已超过 90 分钟），请检查网络后重试"
            try:
                raw = lines.get(timeout=0.5)
            except queue.Empty:
                raw = b""
            if raw is None:
                eof = True
                eof_at = time.time()
            elif raw:
                text = _decode_line(raw).strip()
                if text:
                    tail.append(text)
                    tail = tail[-25:]
                    match = _STAGE_RE.search(text)
                    if match:
                        stage = max(1, int(match.group(1)))
                        total = max(1, int(match.group(2)))
                        stage_floor = int((stage - 1) / total * 90)
                        stage_cap = max(stage_floor, int(stage / total * 90))
                        percent = max(percent, stage_floor)
                        self._report(key, progress, text[:180], percent)
                        last_emit = time.time()
                    elif "installed successfully" in text.lower():
                        percent = 99
                        self._report(key, progress, "安装脚本报告部署成功，正在校验…", 99)
                        last_emit = time.time()
                    elif time.time() - last_emit > 0.8:
                        self._report(key, progress, text[:180], percent)
                        last_emit = time.time()
            # 阶段内部缓慢爬升（真实阶段标记之间给用户可见的进度）。
            now = time.time()
            if now - last_emit > 3.0 and percent < stage_cap:
                percent = min(stage_cap, percent + 1)
                self._report(key, progress,
                             f"正在部署 {name}…（{percent}%）", percent)
                last_emit = now
            if eof and proc.poll() is not None:
                break
            if eof and eof_at and time.time() - eof_at > 10.0:
                break
        try:
            code = proc.wait(timeout=30)
        except Exception:
            code = proc.returncode if proc.returncode is not None else -1
        if code != 0:
            detail = next((line for line in reversed(tail)
                           if line and not line.startswith("请按")), "")
            return False, (f"部署失败（安装脚本退出码 {code}）" +
                           (f"：{detail[:200]}" if detail else ""))
        self._report(key, progress, "正在校验部署产物…", 99)
        # 安装脚本会复制 venv/模型，文件刚落地时再等一小会儿。
        for _ in range(10):
            if self._is_deployed(key):
                return True, f"{name} 部署完成"
            time.sleep(0.5)
        return False, (f"安装脚本已结束，但没有检测到完整部署产物；"
                       f"请手动运行 {bat.name} 查看日志")

    def _deploy_image(self, progress: Progress | None) -> tuple[bool, str]:
        self._report("image", progress, "正在检测 ComfyUI 部署…", 20)
        home = comfyui.find_comfyui_home()
        if comfyui.installed(home):
            self._report("image", progress, "已检测到 ComfyUI 部署", 99)
            return True, "ComfyUI 已部署"
        hint = comfyui.deploy_hint()
        doc = None
        for candidate in (BASE_DIR / "README-ComfyUI.md",
                          project_root() / "README-ComfyUI.md"):
            try:
                if candidate.is_file():
                    doc = candidate
                    break
            except OSError:
                continue
        if doc is not None:
            hint += f"（部署说明：{doc}）"
        self._report("image", progress, hint, 60)
        time.sleep(0.8)
        return False, hint

    def hint(self, key: str) -> str:
        """Short user-facing instruction for services installed outside the app."""
        if key == "image":
            return ("ComfyUI 需要手动安装：请参考程序目录的 README-ComfyUI.md "
                    "或 ComfyUI-LoRA 自带的部署说明；放置好后会自动识别。")
        return ""

    def deploy_all_pending(self, progress: Progress | None = None,
                           done: Done | None = None) -> int:
        """按 asr→tts→melo 顺序部署可自动安装的服务；返回排队的数量。"""
        pending = []
        for key in SERVICE_ORDER:
            if key not in AUTO_DEPLOY_KEYS:
                continue
            with self._lock:
                busy = key in self._jobs
            if not busy and not self._is_deployed(key):
                pending.append(key)
        if not pending:
            self._emit_done(done, True, "所有可自动部署的本地服务均已部署")
            return 0
        threading.Thread(target=self._deploy_all_worker,
                         args=(pending, progress, done), daemon=True).start()
        return len(pending)

    def _deploy_all_worker(self, pending: list[str], progress: Progress | None,
                           done: Done | None) -> None:
        total = len(pending)
        failures: list[str] = []
        for index, key in enumerate(pending):
            with self._lock:
                if key in self._jobs:
                    continue
            self._register_job(key, "deploy")
            name = str((self._spec(key) or {}).get("name") or key)

            def inner(text: str, percent: int, idx=index, key=key, name=name) -> None:
                overall = min(99, int((idx + min(99, percent) / 100.0) / total * 100))
                self._set_job_progress(key, text, percent)
                self._emit_progress(
                    progress, f"一键部署 {idx + 1}/{total} · {name}：{text}",
                    overall)

            ok, message = False, ""
            try:
                ok, message = self._deploy_once(key, inner)
            except Exception as exc:  # noqa: BLE001
                ok, message = False, f"部署失败：{type(exc).__name__}: {exc}"
            cancelled = self._job_cancelled(key)
            self._finish_job(key)
            with self._lock:
                if ok:
                    self._errors.pop(key, None)
                    self._deployed_cache[key] = (time.time(), True)
                elif not cancelled:
                    self._errors[key] = message
                    failures.append(f"{name}：{message}")
            self._notify(force=True)
            if cancelled:
                self._emit_done(done, False, "已取消一键部署")
                return
        if failures:
            self._emit_done(done, False, "；".join(failures))
        else:
            self._emit_done(done, True, "本地服务部署完成")

    # ------------------------------------------------------------- 启动
    def start(self, key: str, progress: Progress | None = None,
              done: Done | None = None) -> bool:
        """启动单个服务；立即返回，后台拉起 + 轮询探活。"""
        key = str(key or "")
        if self._spec(key) is None:
            self._emit_done(done, False, "未知服务：" + key)
            return False
        with self._lock:
            if key in self._jobs:
                return False
        if not self._is_deployed(key):
            message = "服务尚未部署，请先点「部署」"
            with self._lock:
                self._errors[key] = message
            self._notify(force=True)
            self._emit_done(done, False, message)
            return False
        if self._probe_health(key):
            with self._lock:
                self._health[key] = True
            self._emit_done(done, True, "服务已在运行")
            return True
        self._register_job(key, "start")
        name = str((self._spec(key) or {}).get("name") or key)
        self._set_job_progress(key, f"正在启动 {name}…", 1)
        threading.Thread(target=self._start_worker, args=(key, progress, done),
                         daemon=True).start()
        return True

    def _start_worker(self, key: str, progress: Progress | None,
                      done: Done | None) -> None:
        ok, message = False, ""
        try:
            ok, message = self._start_once(key, progress)
        except Exception as exc:  # noqa: BLE001
            ok, message = False, f"启动失败：{type(exc).__name__}: {exc}"
        cancelled = self._job_cancelled(key)
        self._finish_job(key)
        with self._lock:
            if ok:
                self._health[key] = True
                self._errors.pop(key, None)
            else:
                self._health[key] = False
                if cancelled:
                    self._errors[key] = ""
                    message = "已取消启动"
                else:
                    self._errors[key] = message
        self._notify(force=True)
        self._emit_done(done, ok, message)

    def _start_once(self, key: str, progress: Progress | None) -> tuple[bool, str]:
        if key == "asr":
            return self._start_funasr(progress)
        if key == "tts":
            return self._start_cosyvoice(progress)
        if key == "melo":
            return self._start_melotts(progress)
        if key == "image":
            return self._start_comfyui(progress)
        return False, "未知服务：" + key

    def _wait_ready(self, key: str, proc: subprocess.Popen,
                    check: Callable[[], bool], loading_text: str,
                    expected: float, timeout: float,
                    progress: Progress | None) -> tuple[bool, str]:
        percent = 8
        started = time.time()
        last_emit = 0.0
        self._report(key, progress, loading_text, percent)
        while True:
            if self._job_cancelled(key):
                self._terminate_proc(key, proc)
                return False, "已取消"
            try:
                code = proc.poll()
            except Exception:
                code = None
            if code is not None:
                self._forget_proc(key)
                return False, (f"服务进程已退出（代码 {code}）" + self._log_tail(key))
            try:
                if check():
                    self._report(key, progress, "服务已就绪", 99)
                    return True, "服务已就绪"
            except Exception:
                pass
            elapsed = time.time() - started
            if elapsed > timeout:
                self._terminate_proc(key, proc)
                return False, (f"等待服务就绪超时（{int(timeout)} 秒）"
                               + self._log_tail(key))
            if time.time() - last_emit > 3.0:
                last_emit = time.time()
                percent = max(percent, min(
                    96, 8 + int(elapsed / max(15.0, expected) * 88)))
                self._report(key, progress, loading_text, percent)
            time.sleep(0.5)

    def _track_proc(self, key: str, proc: subprocess.Popen,
                    handle=None) -> None:
        with self._lock:
            self._procs[key] = proc
            if handle is not None:
                self._handles[key] = handle

    # -- FunASR --------------------------------------------------------
    def _funasr_env(self, home: Path) -> dict:
        env = dict(os.environ)
        cache = home / "cache"
        temp = cache / "temp"
        values = {
            "FUNASR_HOME": str(home),
            "MODELSCOPE_CACHE": str(cache / "modelscope"),
            "HF_HOME": str(cache / "huggingface"),
            "TORCH_HOME": str(cache / "torch"),
            "MPLCONFIGDIR": str(cache / "matplotlib"),
            "XDG_CACHE_HOME": str(cache),
            "NUMBA_CACHE_DIR": str(cache / "numba"),
            "TMP": str(temp),
            "TEMP": str(temp),
            "PYTHONIOENCODING": "utf-8",
        }
        for name, value in values.items():
            try:
                Path(value).mkdir(parents=True, exist_ok=True)
            except OSError:
                pass
            env[name] = value
        return env

    def _start_funasr(self, progress: Progress | None) -> tuple[bool, str]:
        home = speech_input.find_funasr_home()
        python = speech_input.funasr_python(home)
        script = speech_input.funasr_server_script(home)
        if home is None or python is None or script is None:
            return False, "FunASR 部署不完整：缺少 .venv 或 tools/funasr_server.py"
        env = self._funasr_env(home)
        log = self._open_service_log("asr")
        flags = CREATE_NO_WINDOW if os.name == "nt" else 0
        cmd = [str(python), str(script), "--port", "50122"]
        try:
            proc = subprocess.Popen(
                cmd, cwd=str(home), env=env, stdin=subprocess.DEVNULL,
                stdout=log or subprocess.DEVNULL,
                stderr=subprocess.STDOUT, creationflags=flags)
        except Exception as exc:
            return False, f"启动 FunASR 失败：{type(exc).__name__}: {exc}"
        self._track_proc("asr", proc, log)
        self._report("asr", progress, "正在加载 FunASR 模型（CPU）…", 8)
        return self._wait_ready(
            "asr", proc,
            lambda: speech_input.funasr_service_available(timeout=0.5),
            "正在加载 FunASR 模型（CPU）…",
            _EXPECTED_SECONDS["asr"], _START_TIMEOUTS["asr"], progress)

    # -- CosyVoice2 ----------------------------------------------------
    def _selected_gpu_index(self) -> int:
        llm = self._llm
        getter = getattr(llm, "selected_gpu_index", None)
        if callable(getter):
            try:
                return int(getter())
            except Exception:
                pass
        app_getter = getattr(self._app, "selected_gpu_index", None)
        if callable(app_getter):
            try:
                return int(app_getter())
            except Exception:
                pass
        try:
            wanted = self._cfg.get("chat.local.gpu_index", -1) if self._cfg else -1
            return hardware.resolve_gpu_index(hardware.gpu_devices(), wanted)
        except Exception:
            return -1

    @staticmethod
    def _has_discrete_gpu() -> bool:
        try:
            return any(item.get("discrete") for item in hardware.gpu_devices())
        except Exception:
            return False

    @staticmethod
    def _cosyvoice_cuda_torch(home: Path | None = None) -> bool:
        """True when the CosyVoice2 venv ships a CUDA build of torch."""
        try:
            home = home or find_cosyvoice_home()
            if home is None:
                return False
            site = home / ".venv" / "Lib" / "site-packages"
            for path in site.glob("torch-*.dist-info"):
                if "+cu" in path.name.lower():
                    return True
        except Exception:
            return False
        return False

    def _cosyvoice_device(self) -> tuple[str, dict]:
        """(device, env_extra)：有可用独显 + CUDA torch 时跟随 GPU 选择。"""
        env_extra: dict[str, str] = {}
        if os.environ.get("BLUEFISH_COSYVOICE_DEVICE", "").lower() == "cpu":
            return "cpu", env_extra
        index = self._selected_gpu_index()
        if index < 0:
            return "cpu", env_extra
        if not self._cosyvoice_cuda_torch():
            return "cpu", env_extra
        cuda = hardware.cuda_index_for(index)
        if cuda >= 0:
            env_extra["CUDA_VISIBLE_DEVICES"] = str(cuda)
        return "gpu", env_extra

    def _start_cosyvoice(self, progress: Progress | None) -> tuple[bool, str]:
        launcher = CosyVoiceLauncher(client=self._cosy_client)
        device, env_extra = self._cosyvoice_device()
        gpu_index = self._selected_gpu_index()
        note = "（跟随 GPU）" if device == "gpu" else "（CPU）"
        self._report("tts", progress, f"正在加载 CosyVoice2 模型{note}…", 8)

        def on_progress(text: str, percent: int) -> None:
            self._report("tts", progress, text, percent)

        def on_proc(proc) -> None:
            self._track_proc("tts", proc)
            with self._lock:
                self._launchers["tts"] = launcher

        def worker() -> tuple[bool, str]:
            return launcher.start(
                device, wait=_START_TIMEOUTS["tts"], progress=on_progress,
                env_extra=env_extra, on_proc=on_proc)

        result: dict = {}

        def run() -> None:
            try:
                result["value"] = worker()
            except Exception as exc:  # noqa: BLE001
                result["value"] = (False, f"启动失败：{type(exc).__name__}: {exc}")

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        started = time.time()
        while thread.is_alive():
            if self._job_cancelled("tts"):
                try:
                    if launcher.proc is not None:
                        self._kill_process(launcher.proc)
                except Exception:
                    pass
                thread.join(timeout=5)
                if result.get("value", (False, ""))[0]:
                    try:
                        launcher.stop()
                    except Exception:
                        pass
                return False, "已取消"
            if time.time() - started > _START_TIMEOUTS["tts"] + 30:
                try:
                    if launcher.proc is not None:
                        self._kill_process(launcher.proc)
                except Exception:
                    pass
                thread.join(timeout=5)
                return False, "等待 CosyVoice2 就绪超时"
            thread.join(timeout=0.5)
        ok, message = result.get("value", (False, "启动失败"))
        if not ok:
            launcher.stop()
            self._forget_proc("tts")
            if device == "gpu":
                message += f"（GPU{max(0, gpu_index)} 加载失败，可在设置里改用 CPU 重试）"
            return False, message
        return True, message

    # -- MeloTTS --------------------------------------------------------
    def _melotts_log_tail(self, chars: int = 500) -> str:
        """MeloTTS 服务日志在 <home>/cache/melotts_server.log。"""
        try:
            home = find_melotts_home()
            if home is None:
                return ""
            path = Path(home) / "cache" / "melotts_server.log"
            if not path.is_file():
                return ""
            text = _tail(path.read_text(encoding="utf-8", errors="replace"), chars)
            return ("\n" + text) if text else ""
        except Exception:
            return ""

    def _start_melotts(self, progress: Progress | None) -> tuple[bool, str]:
        launcher = MeloTTSLauncher(client=self._melo_client)
        self._report("melo", progress,
                     "正在加载 MeloTTS 模型（首次使用会自动下载，约 200 MB）…", 8)

        def on_progress(text: str, percent: int) -> None:
            self._report("melo", progress, text, percent)

        def on_proc(proc) -> None:
            self._track_proc("melo", proc)
            with self._lock:
                self._launchers["melo"] = launcher

        def worker() -> tuple[bool, str]:
            return launcher.start(
                "cpu", wait=_START_TIMEOUTS["melo"], progress=on_progress,
                on_proc=on_proc,
                cancel_check=lambda: self._job_cancelled("melo"))

        result: dict = {}

        def run() -> None:
            try:
                result["value"] = worker()
            except Exception as exc:  # noqa: BLE001
                result["value"] = (False, f"启动失败：{type(exc).__name__}: {exc}")

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        started = time.time()
        while thread.is_alive():
            if self._job_cancelled("melo"):
                try:
                    if launcher.proc is not None:
                        self._kill_process(launcher.proc)
                except Exception:
                    pass
                thread.join(timeout=5)
                if result.get("value", (False, ""))[0]:
                    try:
                        launcher.stop()
                    except Exception:
                        pass
                return False, "已取消"
            if time.time() - started > _START_TIMEOUTS["melo"] + 30:
                try:
                    if launcher.proc is not None:
                        self._kill_process(launcher.proc)
                except Exception:
                    pass
                thread.join(timeout=5)
                return False, "等待 MeloTTS 就绪超时"
            thread.join(timeout=0.5)
        ok, message = result.get("value", (False, "启动失败"))
        if not ok:
            launcher.stop()
            self._forget_proc("melo")
            tail = self._melotts_log_tail()
            if tail.strip() and tail.strip() not in str(message):
                message = f"{message}{tail}"
            return False, message
        return True, message

    # -- ComfyUI -------------------------------------------------------
    def _comfyui_env(self, home: Path, gpu_index: int) -> dict:
        env = dict(os.environ)
        cache = home / "cache"
        folders = {
            "TORCHINDUCTOR_CACHE_DIR": cache / "torchinductor",
            "TRITON_CACHE_DIR": cache / "triton",
            "TORCH_EXTENSIONS_DIR": cache / "torch_extensions",
            "CUDA_CACHE_PATH": cache / "cuda",
            "TORCH_HOME": cache / "torch",
            "HF_HOME": cache / "huggingface",
            "HUGGINGFACE_HUB_CACHE": cache / "huggingface" / "hub",
            "PYTHONPYCACHEPREFIX": cache / "pycache",
            "MPLCONFIGDIR": cache / "matplotlib",
            "XDG_CACHE_HOME": cache / "xdg",
            "COMFY_TEMP": cache / "temp",
        }
        for name, path in folders.items():
            try:
                path.mkdir(parents=True, exist_ok=True)
            except OSError:
                pass
            env[name] = str(path)
        env["PYTHONIOENCODING"] = "utf-8"
        if gpu_index >= 0:
            cuda = hardware.cuda_index_for(gpu_index)
            if cuda >= 0:
                env["CUDA_VISIBLE_DEVICES"] = str(cuda)
        return env

    def _start_comfyui(self, progress: Progress | None) -> tuple[bool, str]:
        home = comfyui.find_comfyui_home()
        python = comfyui.comfyui_python(home)
        script = comfyui.comfyui_main_script(home)
        if home is None or python is None or script is None:
            return False, "ComfyUI 部署不完整：缺少 python_embeded 或 ComfyUI/main.py"
        gpu_index = self._selected_gpu_index()
        env = self._comfyui_env(home, gpu_index)
        log = self._open_service_log("image")
        flags = CREATE_NO_WINDOW if os.name == "nt" else 0
        cmd = [str(python), "-s", str(script), "--listen", "127.0.0.1",
               "--port", "8188", "--temp-directory", env.get("COMFY_TEMP", "")]
        note = f"（GPU{gpu_index}）" if gpu_index >= 0 else "（默认设备）"
        self._report("image", progress, f"正在加载 ComfyUI 模型{note}…", 8)
        try:
            proc = subprocess.Popen(
                cmd, cwd=str(home), env=env, stdin=subprocess.DEVNULL,
                stdout=log or subprocess.DEVNULL,
                stderr=subprocess.STDOUT, creationflags=flags)
        except Exception as exc:
            return False, f"启动 ComfyUI 失败：{type(exc).__name__}: {exc}"
        self._track_proc("image", proc, log)
        return self._wait_ready(
            "image", proc, lambda: comfyui.online(timeout=0.6),
            f"正在加载 ComfyUI 模型{note}…",
            _EXPECTED_SECONDS["image"], _START_TIMEOUTS["image"], progress)

    # ------------------------------------------------------------- 停止
    def stop(self, key: str, done: Done | None = None) -> bool:
        """停止（或取消正在进行的部署/启动）；立即返回，后台收尾。"""
        key = str(key or "")
        if self._spec(key) is None:
            self._emit_done(done, False, "未知服务：" + key)
            return False
        with self._lock:
            job = self._jobs.get(key)
        if job is not None:
            with self._lock:
                job = self._jobs.get(key)
                if job is not None:
                    job["cancel"] = True
            self._notify(force=True)
            self._log(f"{key}: cancel requested")
            self._emit_done(done, True, "已取消")
            return True
        if not self._is_running(key) and self._live_proc(key) is None:
            with self._lock:
                self._health[key] = False
                self._errors.pop(key, None)
            self._notify(force=True)
            self._emit_done(done, True, "服务未在运行")
            return True
        threading.Thread(target=self._stop_worker, args=(key, done),
                         daemon=True).start()
        return True

    def _stop_worker(self, key: str, done: Done | None = None) -> None:
        message = "服务已停止"
        try:
            self._stop_once(key)
        except Exception as exc:  # noqa: BLE001
            message = f"停止时出错：{type(exc).__name__}: {exc}"
            self._log(f"{key}: stop failed: {message}")
        with self._lock:
            self._health[key] = False
            self._errors.pop(key, None)
        self._notify(force=True)
        self._emit_done(done, True, message)

    def _stop_once(self, key: str) -> None:
        launcher = self._launchers.get(key)
        if launcher is not None:
            try:
                launcher.stop()
            except Exception:
                pass
        if key == "image":
            # ComfyUI 没有 pid 文件 / /stop，只能按监听端口 + 进程命令行停。
            try:
                comfyui.stop_server()
            except Exception:
                pass
        proc = self._procs.get(key)
        if proc is not None:
            self._terminate_proc(key, proc)
        # 兜底：pid 文件 / 监听端口，把「手动启动」的同类服务也停掉（保持原
        # quit 行为：退出程序时不停掉用户别的服务，只动这四个端口）。
        for pid in self._service_pids(key):
            self._kill_pid(pid)
        # 等待端口真正释放，最多 6 秒。
        deadline = time.time() + 6.0
        while time.time() < deadline:
            if not self._probe_health(key):
                break
            time.sleep(0.4)
        self._forget_proc(key)

    def _service_pids(self, key: str) -> list[int]:
        pids: list[int] = []
        pid_files = []
        try:
            if key == "tts":
                home = find_cosyvoice_home()
                if home is not None:
                    pid_files.append(home / "cache" / "cosyvoice_server.pid")
                port = 50121
            elif key == "melo":
                home = find_melotts_home()
                if home is not None:
                    pid_files.append(home / "cache" / "melotts_server.pid")
                port = 50123
            elif key == "asr":
                home = speech_input.find_funasr_home()
                if home is not None:
                    pid_files.append(home / "logs" / "funasr_server.pid")
                port = 50122
            else:
                port = 8188
            for path in pid_files:
                try:
                    if path.is_file():
                        pid = int(path.read_text(encoding="ascii").strip())
                        if pid > 0 and pid != os.getpid():
                            pids.append(pid)
                except Exception:
                    continue
        except Exception:
            pass
        try:
            port_pid = self._pid_listening_on(
                50121 if key == "tts"
                else 50122 if key == "asr"
                else 50123 if key == "melo"
                else 8188)
            if port_pid > 0 and port_pid != os.getpid() and port_pid not in pids:
                pids.append(port_pid)
        except Exception:
            pass
        return pids

    @staticmethod
    def _pid_listening_on(port: int) -> int:
        if os.name != "nt":
            return 0
        try:
            proc = subprocess.run(
                ["netstat", "-ano", "-p", "tcp"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                encoding="mbcs", errors="replace",
                creationflags=CREATE_NO_WINDOW, timeout=5, check=False)
            needle = f":{port}"
            for line in (proc.stdout or "").splitlines():
                parts = line.split()
                if len(parts) < 5:
                    continue
                if not parts[1].endswith(needle):
                    continue
                if not parts[3].upper().startswith("LISTEN"):
                    continue
                pid = int(parts[4])
                if pid > 0:
                    return pid
        except Exception:
            return 0
        return 0

    def _kill_pid(self, pid: int) -> None:
        try:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(int(pid))],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=CREATE_NO_WINDOW, timeout=8, check=False)
        except Exception:
            pass

    def _terminate_proc(self, key: str, proc: subprocess.Popen) -> None:
        try:
            if proc.poll() is None:
                self._kill_process(proc)
        finally:
            self._forget_proc(key)

    def _kill_process(self, proc: subprocess.Popen) -> None:
        if proc is None:
            return
        try:
            pid = proc.pid
        except Exception:
            pid = 0
        try:
            if pid:
                self._kill_pid(pid)
        except Exception:
            pass
        try:
            proc.wait(timeout=6)
            return
        except Exception:
            pass
        for action in ("terminate", "kill"):
            try:
                getattr(proc, action)()
                proc.wait(timeout=4)
                return
            except Exception:
                continue

    # ------------------------------------------------------------- 退出
    def shutdown(self) -> None:
        """终止本程序启动并跟踪的服务进程（退出程序时调用，很快返回）。"""
        with self._lock:
            for job in self._jobs.values():
                job["cancel"] = True
            procs = dict(self._procs)
        for key, proc in procs.items():
            try:
                pid = int(getattr(proc, "pid", 0) or 0)
            except Exception:
                pid = 0
            if pid:
                self._kill_pid(pid)
            try:
                proc.wait(timeout=2)
            except Exception:
                pass
            self._forget_proc(key)
        launchers = dict(self._launchers)
        for key in launchers:
            self._forget_proc(key)
        with self._lock:
            self._jobs.clear()
            self._health = {key: False for key in SERVICE_ORDER}
