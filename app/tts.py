"""Native Windows text-to-speech through the SAPI COM voice.

The packaged app does not bundle pywin32/comtypes, so this module talks to the
SAPI SpVoice automation object directly with ctypes. It only speaks final chat
replies and due reminders; UI deltas and ambient chatter stay visual.
"""
from __future__ import annotations

import base64
import ctypes
import io
import os
import queue
import re
import shutil
import struct
import subprocess
import tempfile
import threading
import time
import wave
import winsound
from ctypes import wintypes
from pathlib import Path

ole32 = ctypes.OleDLL("ole32")
oleaut32 = ctypes.WinDLL("oleaut32")

VT_EMPTY = 0
VT_I4 = 3
VT_BSTR = 8
DISPATCH_METHOD = 1
DISPATCH_PROPERTYPUT = 4
DISPID_PROPERTYPUT = -3
SVSFlagsAsync = 1
SVSFPurgeBeforeSpeak = 2


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def _guid(text: str) -> GUID:
    text = text.strip("{}")
    data1, data2, data3, rest = text.split("-", 3)
    data4 = bytes.fromhex(rest.replace("-", ""))
    return GUID(int(data1, 16), int(data2, 16), int(data3, 16),
                (ctypes.c_ubyte * 8)(*data4))


CLSID_SpVoice = _guid("{96749377-3391-11D2-9EE3-00C04F797396}")
IID_IDispatch = _guid("{00020400-0000-0000-C000-000000000046}")
IID_NULL = GUID()


class _VARIANT_UNION(ctypes.Union):
    # A Windows x64 VARIANT is 24 bytes because the union includes DECIMAL.
    # Keeping this 16-byte (or larger) is required for IDispatch marshalling.
    _fields_ = [
        ("llVal", ctypes.c_longlong),
        ("lVal", wintypes.LONG),
        ("bstrVal", ctypes.c_void_p),
        ("punkVal", ctypes.c_void_p),
        ("pdispVal", ctypes.c_void_p),
        ("decimal", ctypes.c_byte * 16),
    ]


class VARIANT(ctypes.Structure):
    _fields_ = [
        ("vt", ctypes.c_ushort),
        ("wReserved1", ctypes.c_ushort),
        ("wReserved2", ctypes.c_ushort),
        ("wReserved3", ctypes.c_ushort),
        ("value", _VARIANT_UNION),
    ]


class DISPPARAMS(ctypes.Structure):
    _fields_ = [
        ("rgvarg", ctypes.POINTER(VARIANT)),
        ("rgdispidNamedArgs", ctypes.POINTER(wintypes.LONG)),
        ("cArgs", wintypes.UINT),
        ("cNamedArgs", wintypes.UINT),
    ]


class EXCEPINFO(ctypes.Structure):
    _fields_ = [
        ("wCode", wintypes.WORD),
        ("wReserved", wintypes.WORD),
        ("bstrSource", ctypes.c_void_p),
        ("bstrDescription", ctypes.c_void_p),
        ("bstrHelpFile", ctypes.c_void_p),
        ("dwHelpContext", wintypes.DWORD),
        ("pvReserved", ctypes.c_void_p),
        ("pfnDeferredFillIn", ctypes.c_void_p),
        ("scode", wintypes.LONG),
    ]


class IDispatchVtbl(ctypes.Structure):
    _fields_ = [
        ("QueryInterface", ctypes.c_void_p),
        ("AddRef", ctypes.c_void_p),
        ("Release", ctypes.c_void_p),
        ("GetTypeInfoCount", ctypes.c_void_p),
        ("GetTypeInfo", ctypes.c_void_p),
        ("GetIDsOfNames", ctypes.c_void_p),
        ("Invoke", ctypes.c_void_p),
    ]


GETIDS = ctypes.WINFUNCTYPE(
    wintypes.LONG, ctypes.c_void_p, ctypes.POINTER(GUID),
    ctypes.POINTER(ctypes.c_wchar_p), wintypes.UINT, wintypes.LCID,
    ctypes.POINTER(wintypes.LONG))
INVOKE = ctypes.WINFUNCTYPE(
    wintypes.LONG, ctypes.c_void_p, wintypes.LONG, ctypes.POINTER(GUID),
    wintypes.LCID, wintypes.WORD, ctypes.POINTER(DISPPARAMS),
    ctypes.POINTER(VARIANT), ctypes.POINTER(EXCEPINFO),
    ctypes.POINTER(wintypes.UINT))
RELEASE = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)

ole32.CoInitialize.argtypes = [ctypes.c_void_p]
ole32.CoInitialize.restype = wintypes.LONG
ole32.CoUninitialize.argtypes = []
ole32.CoUninitialize.restype = None
ole32.CoCreateInstance.argtypes = [
    ctypes.POINTER(GUID), ctypes.c_void_p, wintypes.DWORD,
    ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
ole32.CoCreateInstance.restype = wintypes.LONG
oleaut32.SysAllocString.argtypes = [ctypes.c_wchar_p]
oleaut32.SysAllocString.restype = ctypes.c_void_p
oleaut32.SysFreeString.argtypes = [ctypes.c_void_p]
oleaut32.SysFreeString.restype = None


# --------------------------------------------------------------- 分句与缓存
# CosyVoice2 每次调用有约 1.3 秒固定开销，长句还会按音频时长线性增长。
# 因此：短句整段合成（省开销），长答复只把首句拆出来先出声。

_SENT_END = "。！？；!?;\n"
_SOFT_BREAK = "，,、：:"


def _split_for_speech(text: str, split_over: int = 36,
                      first_max: int = 24) -> list[str]:
    """把文案切成待合成片段。

    * 不超过 ``split_over`` 字：整段一次合成（避免多付固定开销）
    * 超过时：把尽量短的首句拆出来先出声，其余仍整段（最多两段）
    """
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= split_over:
        return [text]
    # 首段：在 first_max 之内找最早的断点（句末优先，逗号也行）
    cut = -1
    for i in range(4, min(len(text), first_max)):
        if text[i] in _SENT_END:
            cut = i + 1
            break
    if cut < 0:
        for i in range(4, min(len(text), first_max)):
            if text[i] in _SOFT_BREAK:
                cut = i + 1
                break
    if cut <= 0 or cut >= len(text) - 2:
        return [text]
    head = text[:cut].strip()
    rest = text[cut:].strip()
    parts = [p for p in (head, rest) if p]
    return parts or [text]


def _tts_cache_dir() -> Path:
    from .paths import cosyvoice_home
    return cosyvoice_home() / "cache" / "TTS"


def _cache_key(text: str, speed: float, speaker: str) -> str:
    raw = f"{speaker}|{speed:.3f}|{text}".encode("utf-8")
    import hashlib
    return hashlib.sha256(raw).hexdigest()[:32]


def _cache_read(key: str) -> bytes | None:
    try:
        path = _tts_cache_dir() / f"{key}.wav"
        if path.is_file() and path.stat().st_size > 44:
            data = path.read_bytes()
            try:
                os.utime(path, None)
            except Exception:
                pass
            return data
    except Exception:
        pass
    return None


_CACHE_LIMIT_BYTES = 500 * 1024 * 1024


def _cache_write(key: str, data: bytes) -> None:
    try:
        folder = _tts_cache_dir()
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{key}.wav"
        tmp = folder / f"{key}.tmp"
        tmp.write_bytes(data)
        tmp.replace(path)
        _cache_prune(folder)
    except Exception:
        pass


def _cache_prune(folder: Path) -> None:
    """超过 500 MB 时按最近使用时间清掉最旧的缓存。"""
    try:
        files = [(p, p.stat()) for p in folder.glob("*.wav")]
        total = sum(st.st_size for _, st in files)
        if total <= _CACHE_LIMIT_BYTES:
            return
        files.sort(key=lambda kv: kv[1].st_mtime)
        for path, st in files:
            if total <= _CACHE_LIMIT_BYTES * 0.7:
                break
            try:
                path.unlink()
                total -= st.st_size
            except Exception:
                pass
    except Exception:
        pass


def _wav_join(chunks: list[bytes]) -> bytes:
    """Join per-chunk WAVs into one WAV so the full reply can be cached."""
    if not chunks:
        return b""
    if len(chunks) == 1:
        return chunks[0]
    params = None
    frames: list[bytes] = []
    for data in chunks:
        try:
            with wave.open(io.BytesIO(data), "rb") as src:
                if params is None:
                    params = src.getparams()
                frames.append(src.readframes(src.getnframes()))
        except Exception:
            continue
    if params is None or not frames:
        return chunks[0]
    buf = io.BytesIO()
    with wave.open(buf, "wb") as dst:
        dst.setnchannels(params.nchannels)
        dst.setsampwidth(params.sampwidth)
        dst.setframerate(params.framerate)
        dst.writeframes(b"".join(frames))
    return buf.getvalue()


def _scale_pcm(frames: bytes, sampwidth: int, volume: float) -> bytes:
    """按音量缩放 16bit PCM；优先用 numpy / audioop，退化到纯 Python。"""
    if sampwidth != 2 or volume >= 0.999:
        return frames
    try:
        import numpy as np
        arr = np.frombuffer(frames, dtype="<i2").astype(np.float32) * volume
        return np.clip(arr, -32768, 32767).astype("<i2").tobytes()
    except Exception:
        pass
    try:
        import audioop
        return audioop.mul(frames, 2, volume)
    except Exception:
        pass
    try:
        values = struct.unpack("<" + "h" * (len(frames) // 2), frames)
        scaled = [max(-32768, min(32767, round(v * volume))) for v in values]
        return struct.pack("<" + "h" * len(scaled), *scaled)
    except Exception:
        return frames


def _clean_text(text: str) -> str:
    text = re.sub(r"```.*?```", " ", text or "", flags=re.S)
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"[*_#>`~|]+", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


class _SpeechCfg:
    def __init__(self, volume: int, rate: int) -> None:
        self._values = {
            "voice.enabled": True,
            "voice.volume": volume,
            "voice.rate": rate,
        }

    def get(self, key, default=None):
        return self._values.get(key, default)


def _bootstrap_pywin32() -> None:
    """Make bundled pywin32 DLLs importable in both source and frozen runs."""
    try:
        import sys
        from pathlib import Path
        roots = []
        if getattr(sys, "frozen", False):
            exe_dir = Path(sys.executable).resolve().parent
            meipass = Path(getattr(sys, "_MEIPASS", exe_dir))
            roots.extend((exe_dir, exe_dir / "_internal", meipass))
        else:
            project = Path(__file__).resolve().parents[1]
            vendor = project / "vendor" / "pylibs"
            roots.append(vendor)
            for sub in (vendor / "win32", vendor / "win32" / "lib",
                        vendor / "win32comext"):
                if sub.is_dir():
                    sys.path.insert(0, str(sub))
        for root in roots:
            if not root.is_dir():
                continue
            sys.path.insert(0, str(root))
            for dll in (root, root / "pywin32_system32"):
                if dll.is_dir():
                    try:
                        os.add_dll_directory(str(dll))
                    except Exception:
                        pass
                    os.environ["PATH"] = str(dll) + os.pathsep + os.environ.get("PATH", "")
    except Exception:
        pass


class VoiceService:
    def __init__(self, cfg) -> None:
        self.cfg = cfg
        self.enabled = bool(cfg.get("voice.enabled", True))
        self.volume = max(0, min(100, int(cfg.get("voice.volume", 80))))
        self.rate = max(-10, min(10, int(cfg.get("voice.rate", 0))))
        self.voice = None
        self.vtbl = None
        self._getids = None
        self._invoke = None
        self._release = None
        self._coinitialized = False
        self.error = ""
        self._worker_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._active_proc = None
        self._piper_proc = None
        self._active_stop: threading.Event | None = None
        self._speech_generation = 0
        self.is_speaking = False
        self._win32_ready = False
        # 非错误的提示（例如 CosyVoice 掉线后自动改用 Piper）
        self.notice = ""
        # 统计：本次进程内命中磁盘缓存的片段数
        self.cache_hits = 0
        self._init_win32com()

    def _init(self) -> None:
        try:
            hr = ole32.CoInitialize(None)
            if hr < 0:
                raise OSError(f"CoInitialize 0x{hr & 0xFFFFFFFF:08X}")
            self._coinitialized = True
            ptr = ctypes.c_void_p()
            hr = ole32.CoCreateInstance(
                ctypes.byref(CLSID_SpVoice), None, 1,
                ctypes.byref(IID_IDispatch), ctypes.byref(ptr))
            if hr < 0 or not ptr.value:
                raise OSError(f"CoCreateInstance 0x{hr & 0xFFFFFFFF:08X}")
            self.voice = ptr
            vtable_p = ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p))[0]
            self.vtbl = ctypes.cast(
                vtable_p, ctypes.POINTER(IDispatchVtbl)).contents
            self._getids = GETIDS(self.vtbl.GetIDsOfNames)
            self._invoke = INVOKE(self.vtbl.Invoke)
            self._release = RELEASE(self.vtbl.Release)
            self._put("Volume", self.volume)
            self._put("Rate", self.rate)
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {exc}"
            self._release_voice()
            self.voice = None

    def _get_dispid(self, name: str) -> int:
        dispid = wintypes.LONG()
        names = (ctypes.c_wchar_p * 1)(name)
        hr = self._getids(self.voice, ctypes.byref(IID_NULL), names, 1, 0,
                          ctypes.byref(dispid))
        if hr < 0:
            raise OSError(f"GetIDsOfNames({name}) 0x{hr & 0xFFFFFFFF:08X}")
        return int(dispid.value)

    def _put(self, name: str, value: int) -> None:
        dispid = self._get_dispid(name)
        arg = VARIANT()
        arg.vt = VT_I4
        arg.value.lVal = wintypes.LONG(int(value))
        named = (wintypes.LONG * 1)(DISPID_PROPERTYPUT)
        params = DISPPARAMS(
            ctypes.cast(ctypes.pointer(arg), ctypes.POINTER(VARIANT)),
            ctypes.cast(named, ctypes.POINTER(wintypes.LONG)), 1, 1)
        hr = self._invoke(self.voice, dispid, ctypes.byref(IID_NULL), 0,
                          DISPATCH_PROPERTYPUT, ctypes.byref(params),
                          None, None, None)
        if hr < 0:
            raise OSError(f"put {name} 0x{hr & 0xFFFFFFFF:08X}")

    def _speak(self, text: str, flags: int = SVSFlagsAsync) -> None:
        dispid = self._get_dispid("Speak")
        bstr = oleaut32.SysAllocString(text)
        if not bstr:
            return
        try:
            args = (VARIANT * 2)()
            args[0].vt = VT_I4
            args[0].value.lVal = flags
            args[1].vt = VT_BSTR
            args[1].value.bstrVal = bstr
            params = DISPPARAMS(
                ctypes.cast(args, ctypes.POINTER(VARIANT)), None, 2, 0)
            hr = self._invoke(self.voice, dispid, ctypes.byref(IID_NULL), 0,
                              DISPATCH_METHOD, ctypes.byref(params),
                              None, None, None)
            if hr < 0:
                raise OSError(f"Speak 0x{hr & 0xFFFFFFFF:08X}")
        finally:
            oleaut32.SysFreeString(bstr)

    def _init_win32com(self) -> None:
        try:
            _bootstrap_pywin32()
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            voice = None
            try:
                voice = win32com.client.Dispatch("SAPI.SpVoice")
                voice.Volume = int(self.volume)
                voice.Rate = int(self.rate)
                self._win32_ready = True
            finally:
                voice = None
                pythoncom.CoUninitialize()
        except Exception as exc:
            self._win32_ready = False
            self.error = f"{type(exc).__name__}: {exc}"

    def cached_backend(self) -> str:
        """UI-only backend choice that never performs a network probe."""
        try:
            value = str(self.cfg.get("voice.backend", "sapi") or "sapi").lower()
        except Exception:
            value = "sapi"
        if value == "piper":
            return "piper"
        if value == "cosyvoice":
            cached = getattr(self, "_cosy_cache", (0.0, None))[1]
            if cached:
                return "cosyvoice"
            return "piper" if self.piper_available else "sapi"
        return "sapi"

    def _current_backend(self) -> str:
        try:
            value = str(self.cfg.get("voice.backend", "sapi") or "sapi").lower()
        except Exception:
            value = "sapi"
        if value == "piper":
            return "piper"
        if value == "cosyvoice":
            # Only use CosyVoice2 while its local service answers. If the
            # service was not started first, fall back instead of selecting a
            # backend that will fail on the first sentence.
            if self.cosyvoice_status(max_age=1.5):
                return "cosyvoice"
            return "piper" if self.piper_available else "sapi"
        return "sapi"

    def _piper_voice_id(self) -> str:
        return "huayan-medium"

    @property
    def piper_available(self) -> bool:
        try:
            from .paths import piper_runtime_dir, piper_voice_path
            exe = piper_runtime_dir() / "piper.exe"
            model = piper_voice_path(self._piper_voice_id())
            return bool(exe.is_file() and model.is_file()
                        and Path(str(model) + ".json").is_file())
        except Exception:
            return False

    def cosyvoice_client(self):
        """返回一个按当前配置构造的 CosyVoice 客户端。"""
        from .cosyvoice import CosyVoiceClient, DEFAULT_URL
        try:
            url = str(self.cfg.get("voice.cosyvoice_url", DEFAULT_URL) or DEFAULT_URL)
        except Exception:
            url = DEFAULT_URL
        return CosyVoiceClient(url)

    @property
    def cosyvoice_info(self) -> dict | None:
        """CosyVoice 服务的自述信息；离线时 None。"""
        try:
            return self.cosyvoice_client().health()
        except Exception:
            return None

    def cosyvoice_status(self, max_age: float = 3.0) -> dict | None:
        """界面用的探活结果：短时缓存，避免每次刷新都卡 1.5 秒。"""
        now = time.time()
        cached_ts, cached = getattr(self, "_cosy_cache", (0.0, None))
        if now - cached_ts < max_age:
            return cached
        value = self.cosyvoice_info
        self._cosy_cache = (now, value)
        return value

    def invalidate_cosyvoice_status(self) -> None:
        self._cosy_cache = (0.0, None)

    @property
    def cosyvoice_available(self) -> bool:
        return self.cosyvoice_info is not None

    def _cosyvoice_device(self) -> str:
        try:
            value = str(self.cfg.get("voice.cosyvoice_device", "cpu") or "cpu").lower()
        except Exception:
            value = "cpu"
        return "gpu" if value == "gpu" else "cpu"

    @property
    def available(self) -> bool:
        backend = self._current_backend()
        if backend == "piper":
            return self.piper_available
        if backend == "cosyvoice":
            # 服务在线就直接用；不在线时只要本地 Piper 可用，
            # 仍然允许进入合成流程，由工作线程回退到 Piper 出声。
            return self.cosyvoice_available or self.piper_available
        return bool(self._win32_ready)

    def speak(self, text: str, force: bool = False, on_done=None) -> None:
        if not self.enabled and not force:
            self._finish_callback(on_done)
            return
        text = _clean_text(text)
        if not text:
            self._finish_callback(on_done)
            return
        # Availability checks (including the CosyVoice HTTP probe) run in
        # the speech worker.  Never block the Tk thread when the user clicks
        # "试听语音".
        self.stop()
        stop_event = threading.Event()
        with self._state_lock:
            self._speech_generation += 1
            token = self._speech_generation
            self._active_stop = stop_event
            self.is_speaking = True
        threading.Thread(
            target=self._speak_worker,
            args=(text, stop_event, token, on_done),
            daemon=True).start()

    @staticmethod
    def _finish_callback(callback) -> None:
        if callable(callback):
            try:
                callback()
            except Exception:
                pass

    def _speak_worker(self, text: str, stop_event: threading.Event,
                      token: int, on_done=None) -> None:
        with self._worker_lock:
            self.error = ""
            self.notice = ""
            try:
                if stop_event.is_set():
                    return
                backend = self._current_backend()
                if backend == "cosyvoice":
                    if self._speak_cosyvoice(text, stop_event):
                        return
                    if stop_event.is_set():
                        return
                    # CosyVoice 服不可用时退回本地 Piper，保证还能出声
                    if self.piper_available and self._speak_piper(text, stop_event):
                        reason = self.error or "CosyVoice 服务不可用"
                        self.error = ""
                        self.notice = f"{reason}，已用 Piper 代读"
                        return
                    if not self.error:
                        self.error = "CosyVoice 合成失败，且无可用备用语音"
                    return
                if backend == "piper":
                    if self._speak_piper(text, stop_event):
                        return
                    if stop_event.is_set():
                        return
                    if not self.error:
                        self.error = "Piper 语音合成失败"
                    return
                if self._speak_win32com_async(text, stop_event):
                    return
                if stop_event.is_set():
                    return
                if self._speak_powershell(text, stop_event):
                    self.error = ""
                    return
                if not self.error:
                    self.error = "win32com SAPI 朗读失败"
            finally:
                with self._state_lock:
                    if token == self._speech_generation:
                        self.is_speaking = False
                self._finish_callback(on_done)

    def _play_wav_file(self, path: Path, stop_event: threading.Event,
                       volume: float) -> bool:
        """按音量缩放后异步播放，并等它播完（可被 stop_event 打断）。"""
        try:
            with wave.open(str(path), "rb") as audio:
                duration = audio.getnframes() / max(1, audio.getframerate())
            if volume <= 0.001:
                return True
            winsound.PlaySound(str(path),
                               winsound.SND_FILENAME | winsound.SND_ASYNC)
            deadline = time.time() + max(0.05, duration)
            while time.time() < deadline and not stop_event.is_set():
                time.sleep(0.05)
            try:
                winsound.PlaySound(None, winsound.SND_PURGE)
            except Exception:
                pass
            return True
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {exc}"
            return False

    def _play_wav_bytes(self, data: bytes, stop_event: threading.Event,
                        volume: float) -> bool:
        """把内存中的 WAV 落盘后异步播放（winsound 不支持内存+异步）。"""
        workdir = Path(tempfile.mkdtemp(prefix="bf_tts_"))
        try:
            if volume < 0.999:
                try:
                    with wave.open(io.BytesIO(data), "rb") as src:
                        params = src.getparams()
                        frames = src.readframes(src.getnframes())
                    frames = _scale_pcm(frames, params.sampwidth, volume)
                    buf = io.BytesIO()
                    with wave.open(buf, "wb") as dst:
                        dst.setnchannels(params.nchannels)
                        dst.setsampwidth(params.sampwidth)
                        dst.setframerate(params.framerate)
                        dst.writeframes(frames)
                    data = buf.getvalue()
                except Exception:
                    pass
            path = workdir / "speech.wav"
            path.write_bytes(data)
            return self._play_wav_file(path, stop_event, volume)
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {exc}"
            return False
        finally:
            try:
                shutil.rmtree(workdir, ignore_errors=True)
            except Exception:
                pass

    def _cosy_synth_cached(self, client, text: str, speed: float,
                           speaker: str) -> bytes:
        """带磁盘缓存的合成；命中时几乎无耗时。"""
        key = _cache_key(text, speed, speaker)
        cached = _cache_read(key)
        if cached is not None:
            self.cache_hits += 1
            return cached
        audio = client.synthesize(text, speed=speed, speaker=speaker)
        _cache_write(key, audio)
        return audio

    def _speak_cosyvoice(self, text: str,
                         stop_event: threading.Event) -> bool:
        """调用本地 CosyVoice2 服务合成并播放。

        流水线：生产者按片段合成（带缓存），消费者边取边播；
        长答复的首段很短，因此能很快开口，后面的片段在播放时并行合成。
        """
        try:
            from .cosyvoice import CosyVoiceError
            client = self.cosyvoice_client()
            if client.health() is None:
                self.error = "CosyVoice 服务未启动"
                return False
            if stop_event.is_set():
                return True
            speed = 1.0 + max(-10, min(10, int(self.rate))) * 0.05
            speed = max(0.6, min(1.6, speed))
            try:
                speaker = str(self.cfg.get("voice.cosyvoice_speaker", "") or "")
            except Exception:
                speaker = ""
            volume = max(0, min(100, int(self.volume))) / 100.0
            chunks = _split_for_speech(text)
            if not chunks:
                return True

            pipe: queue.Queue = queue.Queue()

            def produce() -> None:
                try:
                    for piece in chunks:
                        if stop_event.is_set():
                            break
                        key = _cache_key(piece, speed, speaker)
                        cached = _cache_read(key)
                        if cached is not None:
                            self.cache_hits += 1
                            pipe.put(("audio", cached))
                            continue
                        emitted: list[bytes] = []
                        complete = True
                        try:
                            for wav in client.stream_synthesize(
                                    piece, speed=speed, speaker=speaker):
                                if stop_event.is_set():
                                    complete = False
                                    break
                                emitted.append(wav)
                                pipe.put(("audio", wav))
                        except CosyVoiceError:
                            if emitted:
                                raise
                            # Older service without /tts_stream: use full WAV.
                            audio = client.synthesize(piece, speed=speed, speaker=speaker)
                            pipe.put(("audio", audio))
                            _cache_write(key, audio)
                            continue
                        if emitted and complete:
                            _cache_write(key, _wav_join(emitted))
                except CosyVoiceError as exc:
                    pipe.put(("error", f"CosyVoice：{exc}"))
                except Exception as exc:  # noqa: BLE001
                    pipe.put(("error", f"{type(exc).__name__}: {exc}"))
                finally:
                    pipe.put(("end", None))

            threading.Thread(target=produce, daemon=True).start()
            while True:
                if stop_event.is_set():
                    return True
                try:
                    kind, payload = pipe.get(timeout=120)
                except queue.Empty:
                    self.error = "CosyVoice 合成超时"
                    return False
                if kind == "end":
                    return True
                if kind == "error":
                    self.error = str(payload)
                    return False
                if not self._play_wav_bytes(payload, stop_event, volume):
                    return False
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {exc}"
            return False

    def _speak_piper(self, text: str,
                     stop_event: threading.Event) -> bool:
        """Synthesize with the bundled Piper Plus runtime and play the WAV."""
        try:
            from .paths import piper_runtime_dir, piper_voice_path
            runtime = piper_runtime_dir()
            exe = runtime / "piper.exe"
            model = piper_voice_path(self._piper_voice_id())
            config = Path(str(model) + ".json")
            if not exe.is_file() or not model.is_file() or not config.is_file():
                self.error = "Piper 运行时或音色文件缺失"
                return False
            if stop_event.is_set():
                return True
            rate = max(-10, min(10, int(self.rate)))
            length_scale = max(0.60, min(1.60, 1.0 - rate * 0.05))
            workdir = Path(tempfile.mkdtemp(prefix="bf_piper_"))
            raw_wav = workdir / "speech.wav"
            play_wav = workdir / "play.wav"
            try:
                cmd = [
                    str(exe), "-m", str(model), "-c", str(config),
                    "-f", str(raw_wav),
                    "--length_scale", f"{length_scale:.3f}",
                    "--sentence_silence", "0.18",
                    "--espeak_data", str(runtime / "espeak-ng-data"),
                    "--quiet",
                ]
                proc = subprocess.Popen(
                    cmd, cwd=str(runtime),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=0x08000000)
                self._piper_proc = proc
                try:
                    if proc.stdin is not None:
                        proc.stdin.write((text.replace("\r\n", "\n").strip() + "\n").encode("utf-8"))
                        proc.stdin.close()
                except Exception:
                    pass
                while proc.poll() is None:
                    if stop_event.is_set():
                        try:
                            proc.terminate()
                        except Exception:
                            pass
                        break
                    time.sleep(0.05)
                try:
                    code = proc.wait(timeout=30)
                except Exception:
                    code = -1
                self._piper_proc = None
                if stop_event.is_set() or not raw_wav.is_file():
                    return True
                if code != 0:
                    self.error = f"Piper 合成进程退出码 {code}"
                    return False
                volume = max(0, min(100, int(self.volume))) / 100.0
                if volume < 0.999:
                    with wave.open(str(raw_wav), "rb") as src:
                        params = src.getparams()
                        frames = src.readframes(src.getnframes())
                    if params.sampwidth == 2:
                        values = struct.unpack("<" + "h" * (len(frames) // 2), frames)
                        scaled = [max(-32768, min(32767, round(v * volume))) for v in values]
                        frames = struct.pack("<" + "h" * len(scaled), *scaled)
                    with wave.open(str(play_wav), "wb") as dst:
                        dst.setnchannels(params.nchannels)
                        dst.setsampwidth(params.sampwidth)
                        dst.setframerate(params.framerate)
                        dst.writeframes(frames)
                else:
                    play_wav = raw_wav
                with wave.open(str(play_wav), "rb") as audio:
                    duration = audio.getnframes() / max(1, audio.getframerate())
                if volume <= 0.001:
                    return True
                winsound.PlaySound(
                    str(play_wav),
                    winsound.SND_FILENAME | winsound.SND_ASYNC)
                deadline = time.time() + max(0.05, duration)
                while time.time() < deadline and not stop_event.is_set():
                    time.sleep(0.05)
                try:
                    winsound.PlaySound(None, winsound.SND_PURGE)
                except Exception:
                    pass
                return True
            finally:
                self._piper_proc = None
                try:
                    shutil.rmtree(workdir, ignore_errors=True)
                except Exception:
                    pass
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {exc}"
            return False

    def _speak_win32com_async(self, text: str,
                              stop_event: threading.Event) -> bool:
        """Prefer pywin32 SAPI, using async speech so Stop can purge it."""
        try:
            _bootstrap_pywin32()
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            voice = None
            try:
                if stop_event.is_set():
                    return True
                voice = win32com.client.Dispatch("SAPI.SpVoice")
                voice.Volume = int(self.volume)
                voice.Rate = int(self.rate)
                voice.Speak(text, SVSFlagsAsync)
                # Wait briefly for SAPI to transition into the speaking state.
                deadline = time.time() + 0.5
                state = 0
                while not stop_event.is_set() and time.time() < deadline:
                    try:
                        state = int(voice.Status.RunningState)
                    except Exception:
                        break
                    if state == 2:
                        break
                    pythoncom.PumpWaitingMessages()
                    time.sleep(0.04)
                stopped = False
                while not stop_event.is_set():
                    try:
                        state = int(voice.Status.RunningState)
                    except Exception:
                        break
                    if state != 2:
                        break
                    pythoncom.PumpWaitingMessages()
                    time.sleep(0.04)
                if stop_event.is_set():
                    stopped = True
                    try:
                        voice.Speak("", SVSFlagsAsync | SVSFPurgeBeforeSpeak)
                    except Exception:
                        pass
                if not stopped:
                    # Keep the completion callback tied to real playback end.
                    try:
                        while int(voice.Status.RunningState) == 2:
                            pythoncom.PumpWaitingMessages()
                            time.sleep(0.04)
                    except Exception:
                        pass
                return True
            finally:
                voice = None
                pythoncom.CoUninitialize()
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {exc}"
            return False

    def _speak_powershell(self, text: str,
                          stop_event: threading.Event | None = None) -> bool:
        """Fallback: synthesize in a hidden process, playable and stoppable."""
        try:
            root = os.environ.get("SystemRoot", r"C:\Windows")
            ps = Path(root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
            if not ps.is_file():
                return False
            encoded = base64.b64encode(text.encode("utf-8")).decode("ascii")
            script = (
                "$ErrorActionPreference='Stop';"
                "Add-Type -AssemblyName System.Speech;"
                "$v=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
                f"$v.Volume={int(self.volume)};$v.Rate={int(self.rate)};"
                "$zh=@($v.GetInstalledVoices()|Where-Object {$_.Enabled -and $_.VoiceInfo.Culture.Name -like 'zh*'})|Select-Object -First 1;"
                "if($zh){$v.SelectVoice($zh.VoiceInfo.Name)};"
                f"$t=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{encoded}'));"
                "$wav=[IO.Path]::Combine([IO.Path]::GetTempPath(),'bf_tts_'+[guid]::NewGuid().ToString('N')+'.wav');"
                "$v.SetOutputToWaveFile($wav);$v.Speak($t);$v.Dispose();"
                "$player=New-Object System.Media.SoundPlayer($wav);$player.PlaySync();$player.Dispose();"
                "Remove-Item $wav -Force -ErrorAction SilentlyContinue"
            )
            enc_cmd = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 0
            proc = subprocess.Popen(
                [str(ps), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                 "-EncodedCommand", enc_cmd],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, startupinfo=si,
                creationflags=0x08000000)
            self._active_proc = proc
            try:
                while proc.poll() is None:
                    if stop_event is not None and stop_event.is_set():
                        try:
                            proc.terminate()
                        except Exception:
                            pass
                        break
                    time.sleep(0.05)
                code = proc.wait(timeout=5)
            finally:
                self._active_proc = None
            return code == 0 and not (stop_event and stop_event.is_set())
        except Exception:
            return False

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)
        if not self.enabled:
            self.stop()

    def stop(self) -> None:
        with self._state_lock:
            event = self._active_stop
            if event is not None:
                event.set()
            self.is_speaking = False
        proc = self._active_proc
        if proc is not None:
            try:
                proc.terminate()
            except Exception:
                pass
        piper = self._piper_proc
        if piper is not None:
            try:
                piper.terminate()
            except Exception:
                pass
        try:
            winsound.PlaySound(None, winsound.SND_PURGE)
        except Exception:
            pass

    def set_volume(self, volume: int) -> None:
        self.volume = max(0, min(100, int(volume)))

    def set_rate(self, rate: int) -> None:
        self.rate = max(-10, min(10, int(rate)))

    def _call_noargs(self, name: str) -> None:
        dispid = self._get_dispid(name)
        params = DISPPARAMS(None, None, 0, 0)
        hr = self._invoke(self.voice, dispid, ctypes.byref(IID_NULL), 0,
                          DISPATCH_METHOD, ctypes.byref(params),
                          None, None, None)
        if hr < 0:
            raise OSError(f"{name} 0x{hr & 0xFFFFFFFF:08X}")

    def _release_voice(self) -> None:
        if self.voice is not None and self._release is not None:
            try:
                self._release(self.voice)
            except Exception:
                pass
        self.voice = None
        self.vtbl = None
        self._getids = None
        self._invoke = None
        self._release = None

    def close(self) -> None:
        self.stop()
        self.voice = None
