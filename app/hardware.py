"""Windows hardware limits used by the local-model compute controls."""
from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
import threading
import time
import winreg
from ctypes import wintypes
from functools import lru_cache
from pathlib import Path


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


class _ProcessorInfo(ctypes.Structure):
    _fields_ = [
        ("ProcessorMask", ctypes.c_size_t),
        ("Relationship", wintypes.DWORD),
        ("Reserved", ctypes.c_ubyte * 16),
    ]


def cpu_logical() -> int:
    return max(1, int(os.cpu_count() or 1))


def cpu_physical() -> int:
    """Count physical cores via GetLogicalProcessorInformation (no WMI needed)."""
    try:
        kernel32 = ctypes.windll.kernel32
        length = wintypes.DWORD(0)
        kernel32.GetLogicalProcessorInformation(None, ctypes.byref(length))
        if length.value <= 0:
            return cpu_logical()
        buf = (ctypes.c_ubyte * length.value)()
        if not kernel32.GetLogicalProcessorInformation(ctypes.byref(buf), ctypes.byref(length)):
            return cpu_logical()
        count = length.value // ctypes.sizeof(_ProcessorInfo)
        cores = 0
        for i in range(count):
            info = _ProcessorInfo.from_buffer(buf, i * ctypes.sizeof(_ProcessorInfo))
            if info.Relationship == 0:  # RelationProcessorCore
                cores += 1
        return cores or cpu_logical()
    except Exception:
        return cpu_logical()


def total_ram_mb() -> int:
    try:
        stat = _MemoryStatusEx()
        stat.dwLength = ctypes.sizeof(stat)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            return max(512, int(stat.ullTotalPhys // (1024 * 1024)))
    except Exception:
        pass
    return 8192


def floor_step(value: int, lo: int, step: int) -> int:
    if value <= lo:
        return lo
    return lo + ((value - lo) // step) * step


def clamp_step(value: int, lo: int, hi: int, step: int = 1) -> int:
    if hi < lo:
        return hi
    value = max(lo, min(hi, int(value)))
    if step > 1:
        value = lo + round((value - lo) / step) * step
        while value > hi:
            value -= step
        value = max(lo, value)
    return value



def _registry_cpu_name() -> str:
    try:
        key = winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
        try:
            name = str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
            return " ".join(name.split())
        finally:
            key.Close()
    except OSError:
        return ""


@lru_cache(maxsize=1)
def detailed_system_info() -> dict:
    ps = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                      "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    script = r"""$ErrorActionPreference='SilentlyContinue'
$cpu=Get-CimInstance Win32_Processor | Select-Object -First 1 Name,NumberOfCores,NumberOfLogicalProcessors,MaxClockSpeed
$mem=@(Get-CimInstance Win32_PhysicalMemory | Select-Object Capacity,Speed,ConfiguredClockSpeed,DeviceLocator,BankLabel,Manufacturer,PartNumber)
$gpu=@(Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM,DriverVersion,VideoProcessor,CurrentHorizontalResolution,CurrentVerticalResolution)
[PSCustomObject]@{cpu=$cpu;mem=$mem;gpu=$gpu} | ConvertTo-Json -Depth 6 -Compress
"""
    info = {"cpu": {}, "mem": [], "gpu": []}
    try:
        if os.path.isfile(ps):
            result = subprocess.run(
                [ps, "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True, text=True, timeout=20,
                creationflags=0x08000000)
            if result.stdout.strip():
                parsed = json.loads(result.stdout)
                info["cpu"] = parsed.get("cpu") or {}
                mem = parsed.get("mem") or []
                gpu = parsed.get("gpu") or []
                info["mem"] = mem if isinstance(mem, list) else [mem]
                info["gpu"] = gpu if isinstance(gpu, list) else [gpu]
    except Exception:
        pass
    cpu = info.get("cpu") or {}
    name = str(cpu.get("Name") or "").strip()
    if not name:
        name = _registry_cpu_name()
    try:
        max_clock = int(cpu.get("MaxClockSpeed") or 0)
    except Exception:
        max_clock = 0
    modules = [m for m in info.get("mem", []) if isinstance(m, dict)]
    frequency = 0
    for module in modules:
        try:
            frequency = max(frequency, int(module.get("ConfiguredClockSpeed")
                                           or module.get("Speed") or 0))
        except Exception:
            pass
    banks = []
    for module in modules:
        bank = str(module.get("BankLabel") or module.get("DeviceLocator") or "").strip()
        if bank and bank not in banks:
            banks.append(bank)
    gpus = [g for g in info.get("gpu", []) if isinstance(g, dict)]
    primary = next((g for g in gpus if "NVIDIA" in str(g.get("Name", "")).upper()),
                   next((g for g in gpus if "AMD" in str(g.get("Name", "")).upper()),
                        gpus[0] if gpus else {}))
    names = [str(g.get("Name") or "").strip() for g in gpus]
    # One entry per physical adapter for the "GPU 选择" list: ``display`` tells
    # whether Windows is currently driving a monitor with that adapter, which
    # the default picker uses to keep the desktop card free for rendering.
    gpu_list = []
    for item in gpus:
        name = str(item.get("Name") or "").strip()
        if not name:
            continue
        try:
            adapter_ram = int(item.get("AdapterRAM") or 0)
        except Exception:
            adapter_ram = 0
        try:
            width = int(item.get("CurrentHorizontalResolution") or 0)
            height = int(item.get("CurrentVerticalResolution") or 0)
        except Exception:
            width = height = 0
        gpu_list.append({
            "name": name,
            "vram_mb": max(0, adapter_ram // (1024 * 1024)) if adapter_ram > 0 else 0,
            "display": bool(width > 0 and height > 0),
        })
    return {
        "cpu_name": name or "未知处理器",
        "cpu_max_clock_mhz": max_clock,
        "memory_modules": len(modules),
        "memory_frequency_mhz": frequency,
        "memory_banks": banks,
        "gpu_name": str(primary.get("Name") or "未检测到独立显卡").strip(),
        "gpu_driver": str(primary.get("DriverVersion") or "未知").strip(),
        "gpu_names": [value for value in names if value],
        "gpu_list": gpu_list,
        "gpu_discrete": any(is_discrete_gpu_name(value) for value in names),
    }


def is_discrete_gpu_name(name: str) -> bool:
    """Return True only for a real discrete GPU, not an iGPU or virtual GPU."""
    value = str(name or "").strip().upper()
    if not value:
        return False
    if any(token in value for token in (
            "MICROSOFT BASIC", "BASIC DISPLAY", "REMOTE DISPLAY",
            "VMWARE", "VIRTUALBOX", "VBOX", "PARALLELS", "CITRIX",
            "HYPER-V", "VIRTUAL GPU", "VIRTUAL DISPLAY")):
        return False
    if "NVIDIA" in value:
        return True
    if "INTEL" in value:
        # Intel Arc A/B series are discrete; UHD/Iris/Xe are integrated.
        return bool(re.search(r"\bARC\b.*\b[AB]\s?\d{3,4}\b", value))
    if "AMD" in value or "RADEON" in value:
        if any(token in value for token in (
                "RX ", "PRO ", "FIREPRO", "INSTINCT", "RADEON VII",
                "VEGA 56", "VEGA 64")):
            return True
        return False
    return False


def has_discrete_gpu() -> bool:
    """True when WMI sees at least one physical discrete GPU."""
    try:
        return bool(detailed_system_info().get("gpu_discrete"))
    except Exception:
        return False


# ------------------------------------------------------------------ GPU 设备
# 「GPU 选择」下拉的数据源。index 与 llama.cpp 的 Vulkan 序号一致，因此加载
# 模型时可以直接拼 ``--device Vulkan{index}``。所有探测都做了缓存：UI 可以
# 在 Tk 主线程放心调用，最多只会在缓存过期时付出一次 <1.5s 的探测成本。
#
# gpu_devices() 每项字段：
#   index    int   llama.cpp 设备序号（Vulkan0 → 0）
#   name     str   显卡名称
#   vram_mb  int   显存总量（MB）
#   free_mb  int   当前空闲显存（MB，探测那一刻的值）
#   discrete bool  是否独立显卡（集显 / 虚拟显卡为 False）
#   display  bool  是否正在驱动显示器（默认选择会优先避开它）
#   backend  str   探测来源：vulkan / wmi

_GPU_CACHE: dict = {"ts": 0.0, "devices": []}
_GPU_CACHE_TTL = 15.0
_GPU_PROBE_LOCK = threading.Lock()
_NVIDIA_CACHE: dict = {"ts": 0.0, "rows": []}
_NVIDIA_CACHE_TTL = 30.0

_LIST_DEVICE_RE = re.compile(
    r"^\s*(?P<backend>[A-Za-z]+)(?P<index>\d+)\s*:\s*(?P<name>.+?)\s*"
    r"\((?P<total>\d+)\s*MiB,\s*(?P<free>\d+)\s*MiB\s+free\)\s*$")


def _gpu_runtime_exe() -> "Path | None":
    """Locate a bundled ``llama-server.exe`` without importing :mod:`app.llm`."""
    try:
        from .paths import llama_runtime_root
        root = llama_runtime_root()
    except Exception:
        return None
    try:
        tag_file = root / "current.txt"
        tag = tag_file.read_text(encoding="utf-8").strip() if tag_file.exists() else ""
        candidates = []
        if tag:
            candidates.append(root / tag / "llama-server.exe")
            candidates.append(root / f"{tag}-vulkan" / "llama-server.exe")
        try:
            found = list(root.rglob("llama-server.exe"))
        except OSError:
            found = []
        found.sort(key=lambda path: (0 if "vulkan" in str(path).lower() else 1,
                                     str(path)))
        candidates.extend(found)
        for candidate in candidates:
            if candidate.is_file():
                return candidate
    except Exception:
        return None
    return None


def _run_list_devices(exe: "Path", timeout: float = 12.0) -> str:
    flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [str(exe), "--list-devices"], capture_output=True, text=True,
        timeout=timeout, creationflags=flags, check=False)
    return (proc.stdout or "") + "\n" + (proc.stderr or "")


def _normalize_gpu_name(name: str) -> str:
    value = str(name or "").upper().replace("(R)", " ").replace("(TM)", " ")
    return " ".join(value.split())


def _wmi_gpu_rows() -> list[dict]:
    try:
        rows = detailed_system_info().get("gpu_list")
    except Exception:
        return []
    return [row for row in rows or [] if isinstance(row, dict) and row.get("name")]


def _attach_display_flags(devices: list[dict], rows: list[dict]) -> list[dict]:
    """Align ``--list-devices`` entries with WMI adapters to learn display use."""
    if not devices or not rows:
        return devices
    used: set[int] = set()
    matched: set[int] = set()
    for position, device in enumerate(devices):
        key = _normalize_gpu_name(device.get("name", ""))
        if not key:
            continue
        for row_index, row in enumerate(rows):
            if row_index in used:
                continue
            name = _normalize_gpu_name(row.get("name", ""))
            if not name:
                continue
            if key == name or key in name or name in key:
                used.add(row_index)
                matched.add(position)
                device["display"] = bool(row.get("display"))
                break
    # Driver strings can differ (e.g. "RTX 4080 SUPER" vs "NVIDIA GeForce RTX
    # 4080 SUPER"); both enumerations keep PCI order, so fill the leftovers in
    # order rather than leaving them at the unknown default.
    for position, device in enumerate(devices):
        if position in matched:
            continue
        for row_index, row in enumerate(rows):
            if row_index in used:
                continue
            used.add(row_index)
            device["display"] = bool(row.get("display"))
            break
    return devices


def parse_gpu_devices(text: str, wmi_rows: list[dict] | None = None) -> list[dict]:
    """Parse ``llama-server --list-devices`` output into device dicts.

    Exposed for tests: the real probe shells out to the bundled runtime, while
    unit tests feed synthetic multi-GPU output to prove the parser handles the
    cards this machine does not have.
    """
    devices: list[dict] = []
    seen: set[tuple[str, int]] = set()
    for line in str(text or "").splitlines():
        match = _LIST_DEVICE_RE.match(line)
        if not match:
            continue
        backend = match.group("backend").lower()
        index = int(match.group("index"))
        if (backend, index) in seen:
            continue
        seen.add((backend, index))
        name = " ".join(match.group("name").split())
        devices.append({
            "index": index,
            "name": name,
            "vram_mb": int(match.group("total")),
            "free_mb": int(match.group("free")),
            "discrete": is_discrete_gpu_name(name),
            "display": False,
            "backend": backend,
        })
    devices.sort(key=lambda item: (str(item.get("backend", "")),
                                   int(item.get("index", 0))))
    if devices and wmi_rows is None:
        wmi_rows = _wmi_gpu_rows()
    if wmi_rows:
        _attach_display_flags(devices, wmi_rows)
    return devices


def _devices_from_wmi(rows: list[dict]) -> list[dict]:
    """Degraded fallback when llama.cpp cannot be spawned (no free VRAM data)."""
    devices: list[dict] = []
    for row in rows:
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        devices.append({
            "index": len(devices),
            "name": name,
            "vram_mb": int(row.get("vram_mb") or 0),
            "free_mb": 0,
            "discrete": is_discrete_gpu_name(name),
            "display": bool(row.get("display")),
            "backend": "wmi",
        })
    return devices


def gpu_devices(force: bool = False) -> list[dict]:
    """Return the physical GPUs llama.cpp can use, cached for ~15 seconds.

    Never raises: a machine without a Vulkan runtime/GPU yields ``[]`` and the
    caller degrades to CPU mode silently.
    """
    try:
        if not force and _GPU_CACHE["devices"] \
                and time.time() - float(_GPU_CACHE["ts"]) < _GPU_CACHE_TTL:
            return [dict(item) for item in _GPU_CACHE["devices"]]
    except Exception:
        pass
    if not _GPU_PROBE_LOCK.acquire(blocking=False):
        # Another thread is probing right now: wait for its result instead of
        # reporting an empty list (startup warms the cache from two threads).
        if not _GPU_PROBE_LOCK.acquire(timeout=4.0):
            return [dict(item) for item in _GPU_CACHE.get("devices") or []]
        _GPU_PROBE_LOCK.release()
        try:
            if _GPU_CACHE["devices"] and \
                    time.time() - float(_GPU_CACHE["ts"]) < _GPU_CACHE_TTL:
                return [dict(item) for item in _GPU_CACHE["devices"]]
        except Exception:
            pass
        if not _GPU_PROBE_LOCK.acquire(blocking=False):
            return [dict(item) for item in _GPU_CACHE.get("devices") or []]
    try:
        rows = _wmi_gpu_rows()
        devices: list[dict] = []
        exe = _gpu_runtime_exe()
        if exe is not None:
            try:
                devices = parse_gpu_devices(_run_list_devices(exe), rows)
            except Exception:
                devices = []
        if not devices:
            devices = _devices_from_wmi(rows)
        _GPU_CACHE["devices"] = [dict(item) for item in devices]
        _GPU_CACHE["ts"] = time.time()
        return [dict(item) for item in devices]
    finally:
        _GPU_PROBE_LOCK.release()


def refresh_gpu_devices() -> list[dict]:
    """Drop the cache and probe again (used by the Settings refresh / switch)."""
    return gpu_devices(force=True)


def gpu_by_index(devices: list[dict] | None, index: int) -> dict | None:
    for device in devices or []:
        try:
            if int(device.get("index", -1)) == int(index):
                return dict(device)
        except Exception:
            continue
    return None


def gpu_default_index(devices: list[dict] | None = None) -> int:
    """Default card when the user has not chosen one.

    Prefer the largest idle (not driving a monitor) discrete GPU so the card
    behind the desktop stays free; otherwise the largest discrete GPU. A
    machine without a discrete GPU falls back to CPU (``-1``).
    """
    items = [dict(item) for item in
             (devices if devices is not None else gpu_devices())]
    discrete = [item for item in items if item.get("discrete")]
    if not discrete:
        return -1
    idle = [item for item in discrete if not item.get("display")]
    pool = idle or discrete
    best = max(pool, key=lambda item: (int(item.get("vram_mb") or 0),
                                       int(item.get("free_mb") or 0)))
    try:
        return int(best.get("index", -1))
    except Exception:
        return -1


def resolve_gpu_index(devices: list[dict] | None, wanted) -> int:
    """Validate a saved GPU index; ``-1`` / unknown cards mean "auto"."""
    items = list(devices or [])
    if not items:
        return -1
    try:
        wanted = int(wanted)
    except Exception:
        wanted = -1
    if wanted >= 0 and gpu_by_index(items, wanted) is not None:
        return wanted
    return gpu_default_index(items)


def _gpu_gb(vram_mb) -> str:
    try:
        value = float(vram_mb or 0) / 1024.0
    except Exception:
        value = 0.0
    return f"{max(1, int(round(value)))} GB" if value > 0 else "未知显存"


def _short_gpu_name(name: str) -> str:
    value = " ".join(str(name or "").split())
    for prefix in ("NVIDIA GeForce ", "NVIDIA ", "AMD Radeon ", "AMD ", "Intel "):
        if value.upper().startswith(prefix.upper()):
            return value[len(prefix):].strip() or value
    return value


_CN_GPU_COUNT = {2: "双", 3: "三", 4: "四"}


def gpu_summary_text(devices: list[dict] | None = None) -> str:
    """Short GPU blurb matching the design copy: ``GPU 双显卡 · 16 GB + 24 GB``."""
    items = list(devices if devices is not None else gpu_devices())
    discrete = [item for item in items if item.get("discrete")]
    if not discrete:
        return "未检测到独立显卡"
    if len(discrete) == 1:
        device = discrete[0]
        return (f"GPU · {_short_gpu_name(device.get('name', ''))} · "
                f"{_gpu_gb(device.get('vram_mb'))}")
    sizes = " + ".join(_gpu_gb(item.get("vram_mb")) for item in discrete)
    count = _CN_GPU_COUNT.get(len(discrete), f"{len(discrete)}")
    return f"GPU {count}显卡 · {sizes}"


def hardware_summary_line(limits: dict | None = None) -> str:
    """The single-line hardware blurb shown above the local-model controls."""
    limits = limits or {}
    try:
        cpu = max(1, int(limits.get("cpu_physical") or cpu_physical() or cpu_logical()))
    except Exception:
        cpu = cpu_logical()
    try:
        ram = int(limits.get("ram_total") or total_ram_mb())
    except Exception:
        ram = total_ram_mb()
    return f"CPU {cpu} 核 · Memory {ram} MB · {gpu_summary_text()}"


def _nvidia_smi_rows() -> list[dict]:
    """NVIDIA GPUs in CUDA enumeration order (for CUDA_VISIBLE_DEVICES)."""
    try:
        if _NVIDIA_CACHE["rows"] and \
                time.time() - float(_NVIDIA_CACHE["ts"]) < _NVIDIA_CACHE_TTL:
            return [dict(row) for row in _NVIDIA_CACHE["rows"]]
    except Exception:
        pass
    rows: list[dict] = []
    try:
        flags = 0x08000000 if os.name == "nt" else 0
        proc = subprocess.run(
            ["nvidia-smi", "--query-gpu=index,name,memory.total",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10,
            creationflags=flags, check=False)
        for line in (proc.stdout or "").splitlines():
            parts = [part.strip() for part in line.split(",")]
            if len(parts) < 3:
                continue
            try:
                index = int(parts[0])
            except Exception:
                continue
            try:
                vram = int(float(parts[2])) if parts[2] else 0
            except Exception:
                vram = 0
            rows.append({"index": index, "name": parts[1], "vram_mb": vram})
    except Exception:
        rows = []
    try:
        _NVIDIA_CACHE["rows"] = [dict(row) for row in rows]
        _NVIDIA_CACHE["ts"] = time.time()
    except Exception:
        pass
    return rows


def cuda_index_for(index: int) -> int:
    """Map a Vulkan/llama.cpp device index to a ``CUDA_VISIBLE_DEVICES`` ordinal.

    Speech synthesis / ComfyUI run on CUDA while llama.cpp uses Vulkan; both
    enumerations normally follow PCI order, so the device name is matched
    against ``nvidia-smi`` and the Vulkan index is kept when mapping is unknown.
    """
    try:
        index = int(index)
    except Exception:
        return -1
    if index < 0:
        return -1
    device = gpu_by_index(gpu_devices(), index)
    rows = _nvidia_smi_rows()
    if device is not None and rows:
        key = _normalize_gpu_name(device.get("name", ""))
        for row in rows:
            name = _normalize_gpu_name(row.get("name", ""))
            if key and name and (key == name or key in name or name in key):
                return int(row.get("index", index))
    return index


def describe_system(gpu_total_mb: int = 0) -> str:
    details = detailed_system_info()
    physical, logical = cpu_physical(), cpu_logical()
    clock = int(details.get("cpu_max_clock_mhz") or 0)
    cpu_line = str(details.get("cpu_name") or "未知处理器")
    cpu_spec = f"{physical} 物理核心 / {logical} 逻辑线程"
    if clock:
        cpu_spec += f" · 最高 {clock / 1000:.2f} GHz"
    memory = total_ram_mb()
    freq = int(details.get("memory_frequency_mhz") or 0)
    modules = int(details.get("memory_modules") or 0)
    banks = list(details.get("memory_banks") or [])
    mem_spec = f"{memory} MB"
    if freq:
        mem_spec += f" · {freq} MHz"
    if modules:
        mem_spec += f" · {modules} 条内存"
    if banks:
        mem_spec += f" · {len(banks)} 通道（{' / '.join(banks[:4])}）"
    gpu_name = str(details.get("gpu_name") or "未检测到独立显卡")
    devices = gpu_devices()
    discrete = [item for item in devices if item.get("discrete")]
    extra_line = ""
    if len(discrete) > 1:
        gpu_spec = gpu_summary_text(discrete)
        names = " / ".join(_short_gpu_name(item.get("name", "")) for item in discrete)
        if names:
            gpu_spec += f"（{names}）"
        extra_line = "\n     本地模型可选择其中一张显卡加速"
    else:
        gpu_spec = gpu_name
        selected = gpu_total_mb
        if not selected and len(discrete) == 1:
            selected = int(discrete[0].get("vram_mb") or 0)
        if selected:
            gpu_spec += f" · 显存 {selected} MB"
        driver = str(details.get("gpu_driver") or "")
        if driver and driver != "未知":
            gpu_spec += f" · 驱动 {driver}"
    return (f"CPU：{cpu_line}\n"
            f"     {cpu_spec}\n"
            f"内存：{mem_spec}\n"
            f"GPU：{gpu_spec}{extra_line}")
