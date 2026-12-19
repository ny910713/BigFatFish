"""LLM backends: online OpenAI-compatible API, local llama.cpp GGUF, offline."""
from __future__ import annotations

import base64
import io
import json
import re
import socket
import struct
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable

from . import offline
from .persona import default_persona_text
from . import hardware
from .config import (
    CHAT_CONTEXT_TOKENS,
    CHAT_HISTORY_MESSAGES,
    MAX_REPLY_TOKENS,
)
from .paths import data_dir, llama_runtime_root

Progress = Callable[[str], None]
Delta = Callable[[str], None]
Done = Callable[[str], None]
Error = Callable[[str], None]

CREATE_NO_WINDOW = 0x08000000
UA = {"User-Agent": "Mozilla/5.0 BlueFishPet/1.0"}


def build_system_prompt(context: dict) -> str:
    detail = str(context.get("persona_detail") or "").strip() or default_persona_text()
    name = str(context.get("persona_name") or "").strip() or "默认人设"
    prompt = (
        f"你现在使用以下人设：{name}。\n"
        f"{detail}\n"
        "通用规则：只使用简体中文；保持这个人设的身份、语气和相处方式；"
        "不要自称 AI、语言模型或助手；不要编造对方没说过的事。\n"
        f"你的状态：饥饿{context.get('hunger')}/100，心情{context.get('mood')}/100，"
        f"当前短时情绪：{context.get('emotion', '平静')}，"
        f"醒着，现在{context.get('time_of_day')}。"
    )
    memory_text = str(context.get("memory_text") or "").strip()
    memory_direct = bool(context.get("memory_direct"))
    memory_mode = str(context.get("memory_mode") or "")
    memory_answers = [
        str(item).strip() for item in (context.get("memory_answers") or [])
        if str(item).strip()
    ]
    if memory_text:
        if memory_direct:
            prompt += (
                "\n\n【你以前记住的信息】下面是你在过去对话里确认并保存的事实，带有日期；"
                "它们不是用户这一轮刚说的话。标【关于用户】的是对方的事，其中的“我”指对方；"
                "标【关于你自己】的是关于你自己的事。\n"
                + memory_text
            )
        else:
            prompt += (
                "\n\n【长期记忆】以下是你以前记住的内容，带有日期；它们可能已经过时，"
                "只在自然合适时参考，不要逐条复述，也不要把它们当成这一轮用户刚说的话：\n"
                + memory_text
            )
    if memory_direct:
        if memory_answers:
            if memory_mode == "list":
                prompt += (
                    "\n\n【你记得并向用户复述的事实清单】\n"
                    + "\n".join(f"- {item}" for item in memory_answers)
                )
            else:
                prompt += (
                    "\n\n【与本轮问题直接相关的准确事实】\n"
                    + "\n".join(f"- {item}" for item in memory_answers)
                )
        prompt += (
            "\n\n【记忆问答要求】用户正在询问你以前记住的信息。"
            "如果上面的记忆或准确事实中有对应内容，必须直接用自然的语气完整、明确地回答，"
            "保留姓名、日期、地点、号码等原值，不要含糊，不要只回答“我记得”，"
            "不要反问用户，也不要编造记忆里没有的信息。"
            "“用户…”的事实回答时用“你”，“你自己的…”或【关于你自己】的事实回答时用“我”。"
            "如果这些信息里确实没有相关记录，就诚实地说你不记得或对方没告诉过你，不要猜测。"
        )
        if memory_mode == "list":
            prompt += (
                "\n\n【复述记忆】用户是在问以前跟你讲过什么。请根据上面的记忆清单，"
                "用自然的语气逐条说出清单里的事项，不要漏项，"
                "不要只回答“记得”或“不记得”。"
            )
    if context.get("proactive"):
        prompt += (
            "\n\n【主动搭话】现在没有人对你说话。你可以主动找她搭一句话，"
            "结合当前时间、你的状态和你们最近聊过的事。只输出你要说的那句话，"
            "不要解释这条提示，不要提到“主动搭话”四个字。"
        )
    return prompt


def _gguf_scalar(f, vtype: int):
    if vtype == 0:
        return struct.unpack("<B", f.read(1))[0]
    if vtype == 1:
        return struct.unpack("<b", f.read(1))[0]
    if vtype == 2:
        return struct.unpack("<H", f.read(2))[0]
    if vtype == 3:
        return struct.unpack("<h", f.read(2))[0]
    if vtype == 4:
        return struct.unpack("<I", f.read(4))[0]
    if vtype == 5:
        return struct.unpack("<i", f.read(4))[0]
    if vtype == 6:
        return struct.unpack("<f", f.read(4))[0]
    if vtype == 7:
        return bool(f.read(1)[0])
    if vtype == 10:
        return struct.unpack("<Q", f.read(8))[0]
    if vtype == 11:
        return struct.unpack("<q", f.read(8))[0]
    if vtype == 12:
        return struct.unpack("<d", f.read(8))[0]
    raise ValueError("not a scalar")


def _gguf_string(f) -> str:
    n = struct.unpack("<Q", f.read(8))[0]
    if n > 16 * 1024 * 1024:
        raise ValueError("bad string length")
    return f.read(n).decode("utf-8", "replace")


def _gguf_skip(f, vtype: int) -> None:
    fixed = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
    if vtype in fixed:
        f.read(fixed[vtype])
        return
    if vtype == 8:
        n = struct.unpack("<Q", f.read(8))[0]
        if n > 16 * 1024 * 1024:
            raise ValueError("bad string length")
        f.seek(n, 1)
        return
    if vtype == 9:
        etype = struct.unpack("<I", f.read(4))[0]
        count = struct.unpack("<Q", f.read(8))[0]
        if count > 2_000_000:
            raise ValueError("bad array length")
        for _ in range(count):
            _gguf_skip(f, etype)
        return
    raise ValueError("bad gguf type")


def gguf_info(path: str | Path) -> dict:
    """Read the few GGUF metadata fields used for compute planning."""
    info: dict = {}
    try:
        with open(path, "rb") as f:
            if f.read(4) != b"GGUF":
                return info
            struct.unpack("<I", f.read(4))
            _tensors, n_kv = struct.unpack("<QQ", f.read(16))
            for _ in range(min(n_kv, 200_000)):
                key = _gguf_string(f)
                vtype = struct.unpack("<I", f.read(4))[0]
                if key.endswith("block_count") or key.endswith("context_length") or key.endswith("embedding_length"):
                    value = _gguf_scalar(f, vtype)
                    if key.endswith("block_count"):
                        info["block_count"] = int(value)
                    elif key.endswith("context_length"):
                        info["context_length"] = int(value)
                    else:
                        info["embedding_length"] = int(value)
                else:
                    _gguf_skip(f, vtype)
    except Exception:
        return info
    return info


def _normalize_chat_messages(messages: list[dict]) -> list[dict]:
    """Make a conversation accepted by strict Jinja chat templates."""
    system = None
    body: list[dict] = []
    for item in messages:
        role = str(item.get("role") or "")
        content = str(item.get("content") or "").strip()
        if not content:
            continue
        if role == "system":
            system = content
            continue
        role = "assistant" if role in ("assistant", "pet") else "user"
        if body and body[-1]["role"] == role:
            body[-1]["content"] = body[-1]["content"].rstrip() + "\n" + content
        else:
            body.append({"role": role, "content": content})
    while body and body[0]["role"] == "assistant":
        body.pop(0)
    if not body:
        body = [{"role": "user", "content": "你好"}]
    result = [{"role": "system", "content": system}] if system else []
    result.extend(body)
    return result


def _single_user_messages(messages: list[dict]) -> list[dict]:
    """Fallback for templates that reject system/multi-turn role layouts."""
    parts: list[str] = []
    for item in messages:
        role = str(item.get("role") or "")
        content = str(item.get("content") or "").strip()
        if not content:
            continue
        if role == "system":
            parts.append(content)
        elif role in ("assistant", "pet"):
            parts.append("大肥鱼：" + content)
        else:
            parts.append("用户：" + content)
    return [{"role": "user", "content": "\n".join(parts) or "你好"}]


class LLMService:
    def __init__(self, cfg) -> None:
        self.cfg = cfg
        self.proc: subprocess.Popen | None = None
        self.port: int | None = None
        self.model_path: str | None = None
        self._log_handle = None
        self._busy = False
        self._lock = threading.Lock()
        self._local_ready = False
        self._vision_ready = False
        self._stop_requested = False
        self._download_running = False
        self._loading = False
        self._load_lock = threading.Lock()
        self.allocation: dict | None = None
        self._gpu_summary: str | None = None
        self._gpu_vram_mb: int | None = None
        self._limits: dict | None = None
        # A second local server can hold the dedicated vision model while the
        # main server keeps serving text chat.
        self.vision_proc: subprocess.Popen | None = None
        self.vision_port: int | None = None
        self.vision_model_path: str | None = None
        self.vision_allocation: dict | None = None
        self._vision_server_ready = False
        self._vision_log_handle = None

    # ------------------------------------------------------------- status
    @property
    def network_on(self) -> bool:
        return bool(self.cfg.get("chat.network_enabled", True))

    @property
    def local_ready(self) -> bool:
        return bool(self.proc and self.proc.poll() is None and self._local_ready)

    @property
    def loading(self) -> bool:
        return bool(self._loading)

    @property
    def vision_server_ready(self) -> bool:
        return bool(self.vision_proc and self.vision_proc.poll() is None
                    and self._vision_server_ready)

    @property
    def vision_ready(self) -> bool:
        return bool((self._vision_ready and self.local_ready)
                    or self.vision_server_ready)

    def vision_available(self) -> bool:
        kind = self.engine_choice()
        if kind == "local":
            return self.vision_ready
        if kind == "online":
            return bool(self.network_on and self.online_configured())
        return False

    def online_configured(self) -> bool:
        key = (self.cfg.get("chat.online.api_key", "") or "").strip()
        return bool(key)

    def engine_choice(self) -> str:
        mode = self.cfg.get("chat.engine", "auto")
        if mode in ("online", "local", "offline"):
            return mode
        if self.local_ready:
            return "local"
        if self.online_configured() and self.network_on:
            return "online"
        return "offline"

    def status_text(self) -> str:
        kind = self.engine_choice()
        if kind == "local" and self.local_ready:
            name = Path(self.model_path or "").stem
            if len(name) > 26:
                name = name[:24] + "…"
            gpu = self.allocation and self.allocation.get("backend") == "vulkan"
            return (f"本地 GGUF · {name}" + (" · GPU" if gpu else "")
                    + (" · 视觉" if self.vision_ready else ""))
        if kind == "online":
            if not self.network_on:
                return "在线引擎 · 网络已关闭"
            if not self.online_configured():
                return "在线引擎 · 未填 API Key"
            return f"在线 · {self.cfg.get('chat.online.model', '')}"
        if kind == "local" and not self.local_ready:
            return "本地 GGUF · 未加载模型"
        return offline.OFFLINE_NOTICE

    # ------------------------------------------------------------- runtime
    @staticmethod
    def find_server(backend: str = "cpu") -> Path | None:
        root = llama_runtime_root()
        tag_file = root / "current.txt"
        tag = tag_file.read_text(encoding="utf-8").strip() if tag_file.exists() else ""
        if backend == "vulkan":
            candidates = [root / f"{tag}-vulkan"] if tag else []
            candidates += [p.parent for p in root.rglob("llama-server.exe") if "vulkan" in str(p).lower()]
        else:
            candidates = [root / tag] if tag else []
            candidates += [p.parent for p in root.rglob("llama-server.exe") if "vulkan" not in str(p).lower()]
        for d in candidates:
            exe = d / "llama-server.exe"
            if exe.exists():
                return exe
        # The portable release ships only the Vulkan build. It still contains
        # the CPU backend (used with -ngl 0), so a CPU request must not trigger
        # a download when that build is already installed.
        if backend != "vulkan":
            for exe in root.rglob("llama-server.exe"):
                if exe.is_file():
                    return exe
        return None

    # ------------------------------------------------------- GPU selection
    # 「GPU 选择」由 hardware.gpu_devices() 提供（index 即 Vulkan 序号），
    # 这里只负责：缓存、按配置选择、把选择结果换算成显存上限和 --device。
    def gpu_devices(self) -> list[dict]:
        try:
            return hardware.gpu_devices()
        except Exception:
            return []

    def selected_gpu_index(self) -> int:
        """Resolved card index (``-1`` = no usable discrete GPU → CPU only)."""
        devices = self.gpu_devices()
        try:
            wanted = self.cfg.get("chat.local.gpu_index", -1)
        except Exception:
            wanted = -1
        return hardware.resolve_gpu_index(devices, wanted)

    def selected_gpu(self) -> dict | None:
        devices = self.gpu_devices()
        return hardware.gpu_by_index(devices, self.selected_gpu_index())

    def gpu_free_mb(self, fresh: bool = False) -> int:
        """Free VRAM of the selected card (fresh=True re-probes the runtime)."""
        try:
            devices = hardware.gpu_devices(force=bool(fresh))
        except Exception:
            devices = []
        device = hardware.gpu_by_index(devices, self.selected_gpu_index())
        try:
            return max(0, int((device or {}).get("free_mb") or 0))
        except Exception:
            return 0

    def invalidate_gpu_cache(self) -> None:
        """Forget cached VRAM/limits after the selected card was switched."""
        self._gpu_summary = None
        self._gpu_vram_mb = None
        self._limits = None

    @staticmethod
    def validate_gguf(path: str | Path) -> tuple[bool, str]:
        p = Path(path)
        if not p.exists() or not p.is_file():
            return False, "找不到这个 .gguf 文件"
        if p.stat().st_size < 1024 * 1024:
            return False, "文件太小，不像完整的 GGUF 模型"
        try:
            with open(p, "rb") as f:
                head = f.read(4)
        except OSError as e:
            return False, f"读取失败：{e}"
        if head != b"GGUF":
            return False, "不是有效的 GGUF 文件（缺少 GGUF 魔数）"
        return True, f"{p.name} · {p.stat().st_size / 1048576:.0f} MB"

    # ---------------------------------------------------- compute planning
    def compute_allocation(self, model_path: str | Path, force_cpu: bool = False,
                           *, threads: int | None = None,
                           memory_mb: int | None = None,
                           gpu_mb: int | None = None) -> dict:
        limits = self.hardware_limits()
        cpu_max = limits["cpu_max"]
        if threads is None:
            threads = int(self.cfg.get("chat.local.threads", 0) or 0)
        if threads <= 0:
            threads = max(1, cpu_max // 2)
        threads = max(1, min(cpu_max, int(threads)))

        if memory_mb is None:
            cfg_mem = int(self.cfg.get("chat.local.memory_mb", 2048) or 2048)
            if bool(self.cfg.get("chat.local.memory_auto", True)) and cfg_mem in (0, 2048):
                memory_mb = limits["ram_total"] // 2
            else:
                memory_mb = cfg_mem
        memory_mb = hardware.clamp_step(int(memory_mb), 1024, limits["ram_max"], 512)
        ctx = max(1024, min(32768, int(memory_mb * 2)))
        configured_ctx = int(self.cfg.get(
            "chat.local.ctx", CHAT_CONTEXT_TOKENS) or CHAT_CONTEXT_TOKENS)
        ctx = min(ctx, max(1024, configured_ctx))

        meta = gguf_info(model_path)
        if meta.get("context_length"):
            ctx = min(ctx, int(meta["context_length"]))
        layers = int(meta.get("block_count") or 24)
        try:
            model_mb = Path(model_path).stat().st_size / 1048576
        except OSError:
            model_mb = 512.0

        if gpu_mb is None:
            cfg_gpu = int(self.cfg.get("chat.local.gpu_mb", 0) or 0)
            if (bool(self.cfg.get("chat.local.gpu_auto", True)) and cfg_gpu == 0
                    and limits["gpu_max"] >= 1024):
                gpu_mb = limits["gpu_total"] // 2
            else:
                gpu_mb = cfg_gpu
        if force_cpu or int(gpu_mb) <= 0 or limits["gpu_max"] < 1024:
            gpu_mb = 0
        else:
            gpu_mb = hardware.clamp_step(int(gpu_mb), 1024, limits["gpu_max"], 512)
        ngl = 0
        if gpu_mb > 0 and not force_cpu:
            if gpu_mb >= model_mb * 1.08:
                ngl = layers
            else:
                per_layer = max(1.0, model_mb / max(1, layers))
                ngl = min(layers, max(0, int((gpu_mb * 0.85) // per_layer)))
        backend = "vulkan" if ngl > 0 and not force_cpu else "cpu"
        try:
            gpu_index = int(limits.get("gpu_index", -1)) if backend == "vulkan" else -1
        except Exception:
            gpu_index = -1
        return {
            "backend": backend,
            "threads": threads,
            "memory_mb": memory_mb,
            "ctx": ctx,
            "gpu_mb": gpu_mb if backend == "vulkan" else 0,
            "ngl": ngl if backend == "vulkan" else 0,
            "layers": layers,
            "model_mb": round(model_mb, 1),
            "gpu_index": gpu_index,
            "gpu_name": str(limits.get("gpu_name") or ""),
        }

    def allocation_text(self, alloc: dict | None = None) -> str:
        a = alloc or self.allocation
        if not a:
            return "加载模型后显示计算模式"
        if a.get("backend") == "vulkan":
            try:
                gpu_index = int(a.get("gpu_index", -1))
            except Exception:
                gpu_index = -1
            gpu_tag = f"Vulkan GPU{gpu_index}" if gpu_index >= 0 else "Vulkan GPU"
            return (f"{gpu_tag} · CPU {a['threads']} 线程 · 上下文 {a['ctx']}"
                    f"（内存预算 {a['memory_mb']} MB）· GPU {a['gpu_mb']} MB"
                    f"（{a['ngl']}/{a['layers']} 层）")
        return (f"CPU · {a['threads']} 线程 · 上下文 {a['ctx']}"
                f"（内存预算 {a['memory_mb']} MB）· GPU 0 MB（0/{a['layers']} 层）")

    def preview_allocation(self, model_path: str | None = None, *,
                           threads: int | None = None,
                           memory_mb: int | None = None,
                           gpu_mb: int | None = None) -> dict | None:
        if not model_path:
            return None
        return self.compute_allocation(model_path, threads=threads,
                                       memory_mb=memory_mb, gpu_mb=gpu_mb)

    def gpu_summary(self) -> str:
        if self._gpu_summary is not None:
            return self._gpu_summary
        device = self.selected_gpu()
        if device is not None:
            self._gpu_summary = (
                f"Vulkan{device.get('index', 0)}: {device.get('name', '')} "
                f"({device.get('vram_mb', 0)} MiB, {device.get('free_mb', 0)} MiB free)")
            return self._gpu_summary
        exe = self.find_server("vulkan")
        if not exe:
            self._gpu_summary = "Vulkan 运行时未安装（启用 GPU 时会自动下载）"
            return self._gpu_summary
        try:
            proc = subprocess.run([str(exe), "--list-devices"], capture_output=True, text=True,
                                  timeout=15, creationflags=CREATE_NO_WINDOW)
            lines = [l.strip() for l in (proc.stdout or "").splitlines() if "Vulkan" in l]
            self._gpu_summary = lines[0] if lines else "未检测到 Vulkan GPU，将使用 CPU"
        except Exception:
            self._gpu_summary = "GPU 检测失败，可在加载后查看计算模式"
        return self._gpu_summary

    def gpu_vram_mb(self) -> int:
        device = self.selected_gpu()
        if device is not None:
            try:
                return max(0, int(device.get("vram_mb") or 0))
            except Exception:
                return 0
        if self._gpu_vram_mb is not None:
            return self._gpu_vram_mb
        m = re.search(r"\((\d+)\s*MiB", self.gpu_summary())
        self._gpu_vram_mb = int(m.group(1)) if m else 0
        return self._gpu_vram_mb

    def hardware_limits(self) -> dict:
        if self._limits is not None:
            return dict(self._limits)
        logical = hardware.cpu_logical()
        physical = hardware.cpu_physical()
        cpu_max = max(1, physical or logical)
        ram_total = hardware.total_ram_mb()
        ram_max = max(1024, hardware.floor_step(ram_total, 1024, 512))
        device = self.selected_gpu()
        gpu_total = self.gpu_vram_mb()
        gpu_max = hardware.floor_step(gpu_total, 1024, 512) if gpu_total >= 1024 else 0
        try:
            gpu_index = int(device.get("index", -1)) if device else -1
        except Exception:
            gpu_index = -1
        self._limits = {
            "cpu_max": cpu_max,
            "cpu_logical": logical,
            "cpu_physical": physical,
            "ram_total": ram_total,
            "ram_max": ram_max,
            "gpu_total": gpu_total,
            "gpu_max": gpu_max,
            "gpu_discrete": hardware.has_discrete_gpu(),
            "gpu_index": gpu_index,
            "gpu_name": str((device or {}).get("name") or ""),
            "gpu_free_mb": int((device or {}).get("free_mb") or 0),
        }
        return dict(self._limits)

    def seed_hardware_limits(self, limits: dict | None) -> None:
        """Reuse the app-level hardware cache instead of probing on a UI thread."""
        if self._limits is None and isinstance(limits, dict) and limits:
            self._limits = dict(limits)

    def _github_asset(self, backend: str = "cpu") -> tuple[str, str, int]:
        url = "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=20"
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=45) as r:
            releases = json.load(r)
        pattern = r"bin-win-vulkan-x64\.zip$" if backend == "vulkan" else r"bin-win-cpu-x64\.zip$"
        for rel in releases:
            for a in rel.get("assets", []):
                if re.search(pattern, a["name"]):
                    return rel["tag_name"], a["browser_download_url"], a["size"]
        raise RuntimeError(f"GitHub 上暂时找不到 Windows {backend} 运行时")

    def _download_runtime(self, progress: Progress, backend: str = "cpu") -> Path:
        if not self.network_on:
            raise RuntimeError("网络功能已关闭，无法下载 llama.cpp 运行时")
        root = llama_runtime_root()
        tag, url, size = self._github_asset(backend)
        dest_dir = root / (f"{tag}-vulkan" if backend == "vulkan" else tag)
        dest_dir.mkdir(parents=True, exist_ok=True)
        zip_path = dest_dir / "llama.zip"
        progress(f"正在下载 llama.cpp {backend.upper()} 运行时 {tag}（{size / 1048576:.1f} MB）…")
        req = urllib.request.Request(url, headers=UA)
        tmp = zip_path.with_suffix(".part")
        with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as f:
            got = 0
            last = 0.0
            while True:
                chunk = r.read(1024 * 512)
                if not chunk:
                    break
                f.write(chunk)
                got += len(chunk)
                now = time.time()
                if now - last > 3:
                    last = now
                    progress(f"下载运行时 {got / 1048576:.1f} / {size / 1048576:.1f} MB")
        tmp.replace(zip_path)
        progress("正在解压运行时…")
        with zipfile.ZipFile(zip_path) as z:
            z.extractall(dest_dir)
        zip_path.unlink(missing_ok=True)
        if backend == "cpu":
            (root / "current.txt").write_text(tag, encoding="utf-8")
        else:
            (root / "current-vulkan.txt").write_text(tag, encoding="utf-8")
            self._gpu_summary = None
            self._gpu_vram_mb = None
            self._limits = None
        exe = dest_dir / "llama-server.exe"
        if not exe.exists():
            found = list(dest_dir.rglob("llama-server.exe"))
            if not found:
                raise RuntimeError("解压后没有找到 llama-server.exe")
            exe = found[0]
        progress("运行时准备完成")
        return exe

    def ensure_runtime(self, progress: Progress, backend: str = "cpu") -> Path:
        exe = self.find_server(backend)
        if exe:
            return exe
        return self._download_runtime(progress, backend)

    # ------------------------------------------------------------- loading
    def _open_server_log(self, model_path: str, suffix: str = ""):
        name = f"llama-server-{suffix}.log" if suffix else "llama-server.log"
        log_path = data_dir() / "logs" / name
        log_path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(log_path, "a", encoding="utf-8", errors="replace")
        handle.write(f"\n\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} {model_path} =====\n")
        handle.flush()
        return handle

    def _server_cmd(self, exe: Path, model_path: str, port: int, alloc: dict,
                    mmproj_path: str = "") -> list[str]:
        cmd = [
            str(exe), "-m", str(model_path),
            "--host", "127.0.0.1", "--port", str(port),
            "-c", str(alloc["ctx"]),
            "-t", str(alloc["threads"]),
            "-ngl", str(alloc["ngl"]),
            "-np", "1", "--no-webui",
        ]
        # Pin llama.cpp to the card picked in Settings. Without --device the
        # Vulkan backend may pick the display GPU (or split across cards).
        try:
            gpu_index = int(alloc.get("gpu_index", -1))
        except Exception:
            gpu_index = -1
        if gpu_index >= 0 and int(alloc.get("ngl") or 0) > 0 \
                and alloc.get("backend") == "vulkan":
            cmd.extend(["--device", f"Vulkan{gpu_index}"])
        if mmproj_path:
            cmd.extend(["--mmproj", str(mmproj_path)])
        return cmd

    @staticmethod
    def _stop_local_proc(proc, handle) -> None:
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if handle is not None:
            try:
                handle.close()
            except Exception:
                pass

    def _spawn_local_server(self, model_path: str, mmproj_path: str,
                            progress: Progress, log_suffix: str = ""):
        ok, msg = self.validate_gguf(model_path)
        if not ok:
            raise RuntimeError(msg)
        if mmproj_path and not Path(mmproj_path).is_file():
            raise RuntimeError("视觉投影 mmproj 文件不存在，请重新选择。")
        alloc = self.compute_allocation(model_path)
        last_error: Exception | None = None
        for _attempt in range(2):
            proc = None
            handle = None
            try:
                exe = self.ensure_runtime(progress, alloc["backend"])
                port = self._free_port(int(self.cfg.get("chat.local.port", 18080) or 18080))
                handle = self._open_server_log(model_path, log_suffix)
                device_note = ""
                if int(alloc.get("gpu_index", -1)) >= 0:
                    device_note = f" · GPU{alloc['gpu_index']}"
                label = "视觉模型" if log_suffix == "vision" else "模型"
                progress(f"正在加载{label}（{alloc['backend'].upper()} 后端{device_note}）…")
                proc = subprocess.Popen(
                    self._server_cmd(exe, model_path, port, alloc, mmproj_path),
                    cwd=str(exe.parent), stdout=handle, stderr=subprocess.STDOUT,
                    creationflags=CREATE_NO_WINDOW,
                )
                deadline = time.time() + 240
                last_note = 0.0
                while time.time() < deadline:
                    if proc.poll() is not None:
                        raise RuntimeError("llama-server 启动失败。\n" + self._log_tail(log_suffix))
                    if self._health(port):
                        alloc["port"] = port
                        return proc, port, alloc, handle
                    if time.time() - last_note > 6:
                        last_note = time.time()
                        progress("模型还在加载，请稍候…")
                    time.sleep(0.5)
                raise RuntimeError("加载模型超时（240 秒）。模型可能太大，换一个小一点的 Q4 模型试试。")
            except Exception as e:  # noqa: BLE001
                last_error = e
                self._stop_local_proc(proc, handle)
                if alloc["backend"] == "vulkan":
                    progress("Vulkan 启动失败，自动回退 CPU…")
                    alloc = self.compute_allocation(model_path, force_cpu=True)
                    continue
                break
        raise last_error or RuntimeError("本地模型加载失败")

    def ensure_local(self, model_path: str, progress: Progress, on_ready: Done, on_error: Error) -> None:
        with self._load_lock:
            if self._loading:
                already_loading = True
            else:
                self._loading = True
                already_loading = False
        if already_loading:
            on_error("模型正在加载中，请稍候…")
            return

        def worker():
            try:
                text_path = str(model_path or "").strip()
                vision_path = str(self.cfg.get("chat.local.vision_gguf_path", "") or "").strip()
                mmproj_path = str(self.cfg.get("chat.local.mmproj_path", "") or "").strip()
                main_path = text_path or vision_path
                if not main_path:
                    raise RuntimeError("请先选择文案模型或视觉主模型。")
                if text_path and vision_path:
                    if text_path == vision_path:
                        dual, main_mmproj = False, mmproj_path
                    else:
                        dual, main_mmproj = bool(mmproj_path), ""
                elif vision_path:
                    dual, main_mmproj = False, mmproj_path
                else:
                    # An orphaned mmproj belongs to the visual field only; do
                    # not attach it to an unrelated text model.
                    dual, main_mmproj = False, ""
                self._stop_server()
                self.proc, self.port, self.allocation, self._log_handle = (
                    self._spawn_local_server(main_path, main_mmproj, progress))
                self.model_path = str(main_path)
                self._local_ready = True
                self._vision_ready = bool(main_mmproj)
                self._vision_server_ready = False
                if dual:
                    progress("正在加载视觉模型…")
                    (self.vision_proc, self.vision_port, self.vision_allocation,
                     self._vision_log_handle) = self._spawn_local_server(
                        vision_path, mmproj_path, progress, "vision")
                    self.vision_model_path = str(vision_path)
                    self._vision_server_ready = True
                self._gpu_summary = None
                self._gpu_vram_mb = None
                self._limits = None
                progress("模型加载完成" + ("（视觉模型）" if self.vision_ready else ""))
                on_ready(f"本地模型已加载 · {Path(self.model_path or main_path).name}"
                         + (" · 视觉" if self.vision_ready else ""))
            except Exception as e:  # noqa: BLE001
                self._stop_server()
                on_error(str(e))
            finally:
                with self._load_lock:
                    self._loading = False

        try:
            threading.Thread(target=worker, daemon=True).start()
        except Exception:
            with self._load_lock:
                self._loading = False
            raise

    def _health(self, port: int) -> bool:
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(f"http://127.0.0.1:{port}/health", timeout=2) as r:
                return 200 <= r.status < 300
        except Exception:
            return False

    @staticmethod
    def _free_port(start: int) -> int:
        for port in range(start, start + 30):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                try:
                    s.bind(("127.0.0.1", port))
                    return port
                except OSError:
                    continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]

    def _log_tail(self, suffix: str = "", chars: int = 700) -> str:
        name = f"llama-server-{suffix}.log" if suffix else "llama-server.log"
        p = data_dir() / "logs" / name
        try:
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                data = f.read()
            return data[-chars:]
        except OSError:
            return ""

    def _throwaway(self, note: str) -> None:
        pass

    def _stop_server(self) -> None:
        self._local_ready = False
        self._vision_ready = False
        self._vision_server_ready = False
        self.allocation = None
        self._stop_local_proc(self.proc, self._log_handle)
        self.proc = None
        self._log_handle = None
        self.port = None
        self._stop_local_proc(self.vision_proc, self._vision_log_handle)
        self.vision_proc = None
        self._vision_log_handle = None
        self.vision_port = None
        self.vision_model_path = None
        self.vision_allocation = None

    def unload_local(self) -> None:
        self._stop_server()
        self.model_path = None

    def shutdown(self) -> None:
        self._stop_requested = True
        self._stop_server()

    # ------------------------------------------------------------- model dl
    RECOMMENDED_NAME = "qwen2.5-0.5b-instruct-q4_k_m.gguf"
    RECOMMENDED_URL = ("https://modelscope.cn/models/Qwen/Qwen2.5-0.5B-Instruct-GGUF/"
                       "resolve/master/qwen2.5-0.5b-instruct-q4_k_m.gguf")
    RECOMMENDED_BYTES = 491400032

    @property
    def download_running(self) -> bool:
        return bool(self._download_running)

    def download_recommended(self, progress: Progress, on_done: Done, on_error: Error) -> None:
        if self._download_running:
            on_error("模型正在下载中，请稍候。")
            return
        self._download_running = True

        def worker():
            try:
                if not self.network_on:
                    raise RuntimeError("网络功能已关闭，无法下载模型")
                dest_dir = data_dir() / "models"
                dest_dir.mkdir(parents=True, exist_ok=True)
                dest = dest_dir / self.RECOMMENDED_NAME
                if dest.exists() and dest.stat().st_size > 400 * 1024 * 1024:
                    on_done(str(dest))
                    return
                total = self.RECOMMENDED_BYTES
                tmp = dest.with_suffix(".part")
                progress("正在下载推荐模型（约 469 MB）…")
                req = urllib.request.Request(self.RECOMMENDED_URL, headers=UA)
                with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as f:
                    got = 0
                    last = 0.0
                    while True:
                        chunk = r.read(1024 * 1024)
                        if not chunk:
                            break
                        f.write(chunk)
                        got += len(chunk)
                        now = time.time()
                        if now - last > 3:
                            last = now
                            progress(f"下载模型 {got / 1048576:.0f} / {total / 1048576:.0f} MB")
                tmp.replace(dest)
                on_done(str(dest))
            except Exception as e:  # noqa: BLE001
                on_error(str(e))
            finally:
                self._download_running = False

        threading.Thread(target=worker, daemon=True).start()

    def download_catalog_models(self, models: list[dict],
                                progress: Progress, on_done: Done,
                                on_error: Error,
                                on_progress: Callable[[str, int, str], None] | None = None) -> None:
        """Download one or more real catalog entries, including mmproj files.

        ``on_progress(model_id, percent, text)`` is the optional fine-grained
        hook used by the model download list.  The original text-only
        ``progress`` callback stays unchanged for callers and toast messages.
        """
        if self._download_running:
            on_error("模型正在下载中，请稍候。")
            return
        selected = [m for m in (models or []) if isinstance(m, dict)]
        if not selected:
            on_error("请选择要下载的模型。")
            return
        self._download_running = True

        def worker():
            try:
                if not self.network_on:
                    raise RuntimeError("网络功能已关闭，无法下载模型")
                from .model_catalog import model_file_path
                for model in selected:
                    name = str(model.get("name") or "模型")
                    model_id = str(model.get("id") or "")
                    files = [f for f in (model.get("files") or [])
                             if isinstance(f, dict)]
                    model_total = sum(max(0, int(f.get("bytes") or 0))
                                      for f in files)
                    model_done = 0

                    def notify(percent: int, text: str = "") -> None:
                        if on_progress is None:
                            return
                        try:
                            on_progress(model_id, int(percent), str(text or ""))
                        except Exception:
                            # UI progress must never abort a model download.
                            pass

                    notify(0, f"准备下载 {name} …")
                    for entry in files:
                        url = str(entry.get("url") or "")
                        if not url:
                            raise RuntimeError(f"{name} 缺少下载地址")
                        dest = model_file_path(model, entry)
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        expected = int(entry.get("bytes") or 0)
                        try:
                            if (dest.is_file() and expected > 0 and
                                    dest.stat().st_size == expected):
                                progress(f"{name} 已存在，跳过")
                                model_done += max(0, expected)
                                if model_total > 0:
                                    notify(min(99, int(round(
                                        model_done * 100 / model_total))),
                                        f"正在下载 {name} …")
                                continue
                        except OSError:
                            pass
                        tmp = dest.with_suffix(dest.suffix + ".part")
                        progress(f"正在下载 {name} …")
                        req = urllib.request.Request(url, headers=UA)
                        with urllib.request.urlopen(req, timeout=120) as resp, \
                                open(tmp, "wb") as handle:
                            got = 0
                            last = 0.0
                            last_ui = 0.0
                            while True:
                                chunk = resp.read(1024 * 1024)
                                if not chunk:
                                    break
                                handle.write(chunk)
                                got += len(chunk)
                                now = time.time()
                                if (on_progress is not None and
                                        now - last_ui >= 0.25):
                                    last_ui = now
                                    if model_total > 0:
                                        pct = int(round(
                                            (model_done + got) * 100 / model_total))
                                    elif expected > 0:
                                        pct = int(round(got * 100 / expected))
                                    else:
                                        pct = 0
                                    notify(max(0, min(99, pct)),
                                           f"正在下载 {name} …")
                                if now - last > 3:
                                    last = now
                                    if expected > 0:
                                        progress(
                                            f"{name} {got / 1048576:.0f} / "
                                            f"{expected / 1048576:.0f} MB")
                        if expected > 0 and tmp.stat().st_size != expected:
                            raise RuntimeError(
                                f"{entry.get('name')} 下载文件大小不一致")
                        tmp.replace(dest)
                        model_done += got if expected <= 0 else expected
                        if model_total <= 0:
                            model_total = model_done
                        notify((min(99, int(round(
                            model_done * 100 / model_total)))
                                if model_total > 0 else 99),
                               f"正在下载 {name} …")
                    notify(100, f"{name} 下载完成")
                progress("模型下载完成")
                on_done("模型下载完成")
            except Exception as exc:  # noqa: BLE001
                on_error(str(exc))
            finally:
                self._download_running = False

        threading.Thread(target=worker, daemon=True).start()

    def chat(self, history: list[dict], user_text: str, context: dict,
             on_delta: Delta, on_done: Done, on_error: Error) -> None:
        with self._lock:
            if self._busy:
                on_error("大肥鱼还在回复上一条消息，等我一下～")
                return
            self._busy = True

        def worker():
            try:
                kind = self.engine_choice()
                messages = [{"role": "system", "content": build_system_prompt(context)}]
                for m in history[-CHAT_HISTORY_MESSAGES:]:
                    role = "assistant" if m.get("role") in ("pet", "assistant") else "user"
                    text = (m.get("text") or "").strip()
                    if text:
                        messages.append({"role": role, "content": text})
                messages.append({"role": "user", "content": user_text})
                messages = _normalize_chat_messages(messages)

                if kind == "offline":
                    text = offline.reply(user_text, context)
                    self._stream_text(text, on_delta, on_done)
                    return
                if kind == "local":
                    if not self.local_ready:
                        raise RuntimeError("本地模型还没有加载。请在设置里选择一个 .gguf 并点击“加载模型”。")
                    base_url = f"http://127.0.0.1:{self.port}/v1"
                    key = ""
                    model = Path(self.model_path or "local").stem
                else:
                    if not self.network_on:
                        raise RuntimeError("网络功能已关闭。可以在设置里打开网络，或使用本地 GGUF / 离线模式。")
                    if not self.online_configured():
                        raise RuntimeError("还没有填写在线 API Key。请在设置 → 对话引擎里填写，或加载本地 GGUF 模型。")
                    base_url = (self.cfg.get("chat.online.base_url", "") or "").strip()
                    key = (self.cfg.get("chat.online.api_key", "") or "").strip()
                    model = (self.cfg.get("chat.online.model", "") or "").strip()
                    if not base_url or not model:
                        raise RuntimeError("在线 API 地址或模型名没有填写完整。")
                try:
                    self._stream_completion(base_url, key, model, messages, on_delta, on_done)
                except RuntimeError as exc:
                    message = str(exc)
                    lowered = message.lower()
                    template_error = ("roles must alternate" in lowered
                                      or "unable to generate parser" in lowered
                                      or "http 400" in lowered)
                    empty_error = "没有返回内容" in message
                    if template_error:
                        # Some models expose a strict Jinja template that
                        # rejects system/multi-turn layouts. Retry as one user.
                        retry = _single_user_messages(messages)
                        try:
                            self._stream_completion(base_url, key, model, retry,
                                                    on_delta, on_done)
                            return
                        except RuntimeError as retry_exc:
                            if "没有返回内容" in str(retry_exc):
                                text = offline.reply(user_text, context)
                                self._stream_text(text, on_delta, on_done)
                                return
                            raise
                    if empty_error and kind != "offline":
                        # Last-resort graceful fallback: keep the pet in
                        # character instead of surfacing an empty-result error.
                        text = offline.reply(user_text, context)
                        self._stream_text(text, on_delta, on_done)
                        return
                    raise
            except Exception as e:  # noqa: BLE001
                on_error(str(e))
            finally:
                with self._lock:
                    self._busy = False

        threading.Thread(target=worker, daemon=True).start()

    @staticmethod
    def _stream_text(text: str, on_delta: Delta, on_done: Done) -> None:
        sent = ""
        for i in range(0, len(text), 2):
            chunk = text[i:i + 2]
            sent += chunk
            on_delta(sent)
            time.sleep(0.028)
        on_done(text)

    @staticmethod
    def _endpoint(base_url: str) -> str:
        base = base_url.strip().rstrip("/")
        if base.endswith("/chat/completions"):
            return base
        if base.endswith("/v1"):
            return base + "/chat/completions"
        return base + "/v1/chat/completions"

    def _stream_completion(self, base_url: str, key: str, model: str,
                           messages: list[dict], on_delta: Delta, on_done: Done,
                           max_tokens: int = MAX_REPLY_TOKENS) -> None:
        payload = {
            "model": model,
            "messages": messages,
            "stream": True,
            "temperature": 0.85,
            "top_p": 0.92,
            "max_tokens": max_tokens,
        }
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json", **UA}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        url = self._endpoint(base_url)
        local = "127.0.0.1" in url or "localhost" in url
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({})) if local else urllib.request.build_opener()
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with opener.open(req, timeout=180) as resp:
                ctype = (resp.headers.get("Content-Type") or "").lower()
                if "text/event-stream" not in ctype:
                    raw = resp.read().decode("utf-8", "replace")
                    obj = json.loads(raw)
                    text = obj["choices"][0].get("message", {}).get("content", "")
                    on_delta(text)
                    on_done(text)
                    return
                full = ""
                for raw_line in resp:
                    line = raw_line.decode("utf-8", "replace").strip()
                    if not line or not line.startswith("data:"):
                        continue
                    body = line[5:].strip()
                    if body == "[DONE]":
                        break
                    try:
                        obj = json.loads(body)
                    except json.JSONDecodeError:
                        continue
                    choices = obj.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    piece = delta.get("content") or ""
                    if piece:
                        full += piece
                        on_delta(full)
                if not full:
                    fallback = self._nonstream_completion(
                        base_url, key, model, messages, max_tokens=max_tokens)
                    if fallback:
                        on_delta(fallback)
                        on_done(fallback)
                        return
                    raise RuntimeError("模型没有返回内容，请稍后再试")
                on_done(full)
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", "replace")[:300]
            except Exception:
                pass
            raise RuntimeError(f"接口返回 HTTP {e.code}：{body or e.reason}") from e

    def _nonstream_completion(self, base_url: str, key: str, model: str,
                              messages: list[dict], max_tokens: int = MAX_REPLY_TOKENS) -> str:
        payload = {
            "model": model,
            "messages": messages,
            "stream": False,
            "temperature": 0.85,
            "top_p": 0.92,
            "max_tokens": max_tokens,
        }
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json", **UA}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        url = self._endpoint(base_url)
        local = "127.0.0.1" in url or "localhost" in url
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({})) if local else urllib.request.build_opener()
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        with opener.open(req, timeout=180) as resp:
            obj = json.loads(resp.read().decode("utf-8", "replace"))
        return str(obj.get("choices", [{}])[0].get("message", {}).get("content") or "").strip()

    @staticmethod
    def _image_data_url(image_path: str, max_side: int = 1600) -> str:
        from PIL import Image
        with Image.open(image_path) as image:
            image.thumbnail((max_side, max_side), Image.LANCZOS)
            if image.mode not in ("RGB", "RGBA"):
                image = image.convert("RGB")
            buffer = io.BytesIO()
            if image.mode == "RGBA":
                image.save(buffer, format="PNG", optimize=True)
                mime = "image/png"
            else:
                image.save(buffer, format="JPEG", quality=90, optimize=True)
                mime = "image/jpeg"
        encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
        return f"data:{mime};base64,{encoded}"

    def vision_chat(self, image_path, instruction: str, context: dict,
                    on_delta: Delta, on_done: Done, on_error: Error) -> None:
        """Analyze one image or a phone's image list with the current engine.

        PC screenshots pass one path.  Link-mode requests may pass several
        phone images; both layouts share the same vision readiness and the
        same loaded server (main server mmproj or dedicated vision server).
        """
        with self._lock:
            if self._busy:
                on_error("大肥鱼还在回复上一条消息，等我一下～")
                return
            self._busy = True

        def worker() -> None:
            try:
                kind = self.engine_choice()
                if kind == "offline":
                    raise RuntimeError("截图分析需要视觉模型；离线陪伴模式无法看图。")
                if kind == "local":
                    if not self.local_ready:
                        raise RuntimeError("本地模型还没有加载。")
                    if self.vision_server_ready:
                        base_url = f"http://127.0.0.1:{self.vision_port}/v1"
                        model = Path(self.vision_model_path or "vision").stem
                    elif self._vision_ready:
                        base_url = f"http://127.0.0.1:{self.port}/v1"
                        model = Path(self.model_path or "local").stem
                    else:
                        raise RuntimeError(
                            "当前本地模型没有视觉投影（mmproj）。请在设置中选择支持视觉的主模型和 mmproj 后重新加载。")
                    key = ""
                else:
                    if not self.network_on:
                        raise RuntimeError("网络功能已关闭。")
                    if not self.online_configured():
                        raise RuntimeError("还没有填写在线 API Key。")
                    base_url = (self.cfg.get("chat.online.base_url", "") or "").strip()
                    key = (self.cfg.get("chat.online.api_key", "") or "").strip()
                    model = (self.cfg.get("chat.online.model", "") or "").strip()
                    if not base_url or not model:
                        raise RuntimeError("在线 API 地址或模型名没有填写完整。")
                paths = list(image_path) if isinstance(image_path, (list, tuple)) else [image_path]
                image_parts = [
                    {"type": "image_url", "image_url": {"url": self._image_data_url(path)}}
                    for path in paths if path
                ]
                if not image_parts:
                    raise RuntimeError("没有可分析的图片。")
                messages = [
                    {"role": "system", "content": build_system_prompt(context)},
                    {"role": "user", "content": [
                        {"type": "text", "text": instruction},
                        *image_parts,
                    ]},
                ]
                self._stream_completion(base_url, key, model, messages,
                                        on_delta, on_done, max_tokens=MAX_REPLY_TOKENS)
            except Exception as exc:  # noqa: BLE001
                on_error(str(exc))
            finally:
                with self._lock:
                    self._busy = False

        threading.Thread(target=worker, daemon=True).start()

    def test_online(self, base_url: str, key: str, model: str, on_done: Done, on_error: Error) -> None:
        def worker():
            try:
                if not self.network_on:
                    raise RuntimeError("网络功能已关闭")
                payload = {
                    "model": model,
                    "messages": [{"role": "user", "content": "你好"}],
                    "stream": False,
                    "max_tokens": 12,
                }
                data = json.dumps(payload).encode("utf-8")
                headers = {"Content-Type": "application/json", **UA}
                if key:
                    headers["Authorization"] = f"Bearer {key}"
                req = urllib.request.Request(self._endpoint(base_url), data=data, headers=headers, method="POST")
                with urllib.request.urlopen(req, timeout=40) as r:
                    obj = json.load(r)
                text = obj["choices"][0].get("message", {}).get("content", "")
                on_done(text or "连接成功")
            except Exception as e:  # noqa: BLE001
                on_error(str(e))

        threading.Thread(target=worker, daemon=True).start()
