"""Windows hardware limits used by the local-model compute controls."""
from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
import winreg
from ctypes import wintypes
from functools import lru_cache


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
$gpu=@(Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM,DriverVersion,VideoProcessor)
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
    return {
        "cpu_name": name or "未知处理器",
        "cpu_max_clock_mhz": max_clock,
        "memory_modules": len(modules),
        "memory_frequency_mhz": frequency,
        "memory_banks": banks,
        "gpu_name": str(primary.get("Name") or "未检测到独立显卡").strip(),
        "gpu_driver": str(primary.get("DriverVersion") or "未知").strip(),
        "gpu_names": [value for value in names if value],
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
    gpu_spec = gpu_name
    if gpu_total_mb:
        gpu_spec += f" · 显存 {gpu_total_mb} MB"
    driver = str(details.get("gpu_driver") or "")
    if driver and driver != "未知":
        gpu_spec += f" · 驱动 {driver}"
    return (f"CPU：{cpu_line}\n"
            f"     {cpu_spec}\n"
            f"内存：{mem_spec}\n"
            f"GPU：{gpu_spec}")
