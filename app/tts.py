"""Text-to-speech engines used by the desktop pet.

The packaged app does not bundle pywin32/comtypes, so native fallback talks to
the SAPI SpVoice automation object directly with ctypes.  Piper, CosyVoice2
and MeloTTS replies can start playing as soon as a completed first sentence
has arrived from the LLM; ambient chatter stays visual.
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


class StreamSpeechChunker:
    """Incrementally cut a streaming reply into speakable pieces.

    The first sentence is emitted as soon as a natural boundary appears so
    TTS can start while the LLM is still writing.  Later pieces wait for a
    little more text so the local TTS engines' fixed per-request cost is not
    paid for every very short sentence.  The normal (non-streaming) speaking
    path keeps using ``_split_for_speech``.
    """

    _HARD = "。！？；!?;\n…"
    _SOFT = "，,、：:"
    _CLOSE = "”’」』）)]】》〉\"'"
    _FIRST_MAX = 28
    _FIRST_SOFT_AFTER = 16
    _FIRST_SOFT_MIN = 6
    _NEXT_MIN = 24
    _NEXT_MAX = 80

    def __init__(self) -> None:
        self._buffer = ""
        self._first = True
        self._in_code = False
        self._fence_tail = ""

    def feed(self, delta: str) -> list[str]:
        """Append a text delta and return any pieces now ready for speech."""
        text = self._filter_code_fences(str(delta or ""))
        if not text:
            return []
        self._buffer += text
        pieces: list[str] = []
        while True:
            piece = self._take(final=False)
            if piece is None:
                break
            pieces.append(piece)
        return pieces

    def flush(self) -> list[str]:
        """Flush the remainder when the reply has finished streaming."""
        pieces: list[str] = []
        while True:
            piece = self._take(final=True)
            if piece is None:
                break
            pieces.append(piece)
        self._buffer = ""
        # A held partial fence consists only of backticks, which the regular
        # text cleaner would remove anyway.  An unclosed code block is never
        # read aloud.
        self._fence_tail = ""
        return pieces

    def _filter_code_fences(self, delta: str) -> str:
        """Drop triple-backtick fenced blocks as they stream in.

        ``_clean_text`` strips complete fenced blocks from the final text.
        While streaming, a block may span several deltas, so track the fence
        state here and only pass its visible text to the sentence splitter.
        """
        if not self._in_code and not self._fence_tail and "`" not in delta:
            return delta
        data = self._fence_tail + delta
        self._fence_tail = ""
        visible: list[str] = []
        while data:
            if self._in_code:
                pos = data.find("```")
                if pos < 0:
                    tail = re.search(r"`+$", data)
                    if tail and len(tail.group(0)) < 3:
                        self._fence_tail = tail.group(0)
                    break
                data = data[pos + 3:]
                self._in_code = False
                visible.append(" ")
                continue
            pos = data.find("```")
            if pos < 0:
                tail = re.search(r"`+$", data)
                if tail and len(tail.group(0)) < 3:
                    self._fence_tail = tail.group(0)
                    data = data[:tail.start()]
                visible.append(data)
                break
            visible.append(data[:pos])
            data = data[pos + 3:]
            self._in_code = True
        return "".join(visible)

    def _sentence_ends(self, text: str, allow_trailing_dot: bool = False) -> list[int]:
        """Return exclusive end positions of complete sentence terminators."""
        ends: list[int] = []
        n = len(text)
        i = 0
        while i < n:
            ch = text[i]
            if ch in self._HARD:
                j = i + 1
                while j < n and (text[j] in self._HARD or text[j] in self._CLOSE):
                    j += 1
                ends.append(j)
                i = j
                continue
            if ch == ".":
                j = i + 1
                while j < n and text[j] in self._CLOSE:
                    j += 1
                # A dot is a sentence end only before whitespace (or at the
                # very end when flushing), so decimals and URLs are safe.
                if (j < n and text[j].isspace()) or (allow_trailing_dot and j == n):
                    ends.append(j)
                    i = j
                    continue
            i += 1
        return ends

    @staticmethod
    def _natural_cut(text: str, limit: int, floor: int) -> int:
        limit = max(1, min(len(text), int(limit)))
        for i in range(limit - 1, max(0, floor) - 1, -1):
            if text[i] in StreamSpeechChunker._SOFT or text[i].isspace():
                return i + 1
        return limit

    def _take(self, final: bool = False) -> str | None:
        text = self._buffer.lstrip()
        if not text:
            self._buffer = ""
            return None

        if final:
            if len(text) <= self._NEXT_MAX:
                end = len(text)
            else:
                ends = self._sentence_ends(text, allow_trailing_dot=True)
                if ends:
                    end = ends[0]
                else:
                    end = self._natural_cut(
                        text, self._NEXT_MAX, max(1, self._NEXT_MAX // 2))
            piece = text[:end]
            self._buffer = text[end:].lstrip()
            if piece.strip():
                self._first = False
                return piece.strip()
            return None

        ends = self._sentence_ends(text)
        if self._first:
            candidates = [e for e in ends if e >= 2]
            if candidates:
                end = candidates[0]
            elif len(text) >= self._FIRST_SOFT_AFTER:
                soft = -1
                for i, ch in enumerate(text):
                    if i + 1 >= self._FIRST_SOFT_MIN and ch in self._SOFT:
                        soft = i + 1
                        break
                if soft > 0:
                    end = soft
                elif len(text) >= self._FIRST_MAX:
                    end = self._natural_cut(
                        text, self._FIRST_MAX, max(1, self._FIRST_MAX // 2))
                else:
                    return None
            elif len(text) >= self._FIRST_MAX:
                end = self._natural_cut(
                    text, self._FIRST_MAX, max(1, self._FIRST_MAX // 2))
            else:
                return None
        else:
            candidates = [e for e in ends if e >= self._NEXT_MIN]
            if candidates:
                end = candidates[-1]
            elif len(text) >= self._NEXT_MAX:
                end = self._natural_cut(
                    text, self._NEXT_MAX, max(1, self._NEXT_MAX // 2))
            else:
                return None

        piece = text[:end]
        self._buffer = text[end:].lstrip()
        if piece.strip():
            self._first = False
            return piece.strip()
        return None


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


# ---------------------------------------------------------------------------
# Continuous PCM output
#
# ``winsound.PlaySound`` only accepts one buffer at a time.  Calling it for
# every sentence makes the playback device stop/restart at every boundary and
# adds the polling/file-switch delay between pieces.  Piper, MeloTTS and
# CosyVoice2 already synthesize the next piece in the background; these small
# winmm helpers let that background work feed one persistent output stream.
# ---------------------------------------------------------------------------

_WAVE_FORMAT_PCM = 1
_WAVE_MAPPER = 0xFFFFFFFF
_WHDR_DONE = 0x00000001
_WAVE_MAX_QUEUED_BLOCKS = 8
_WINMM_API = None
_WINMM_PROBED = False


class _WaveOutUnavailable(RuntimeError):
    """The waveOut API/WAV format cannot be used; caller may fall back."""


class _WaveFormatEx(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("wFormatTag", wintypes.WORD),
        ("nChannels", wintypes.WORD),
        ("nSamplesPerSec", wintypes.DWORD),
        ("nAvgBytesPerSec", wintypes.DWORD),
        ("nBlockAlign", wintypes.WORD),
        ("wBitsPerSample", wintypes.WORD),
        ("cbSize", wintypes.WORD),
    ]


class _WaveHdr(ctypes.Structure):
    _fields_ = [
        ("lpData", ctypes.c_void_p),
        ("dwBufferLength", wintypes.DWORD),
        ("dwBytesRecorded", wintypes.DWORD),
        ("dwUser", ctypes.c_size_t),
        ("dwFlags", wintypes.DWORD),
        ("dwLoops", wintypes.DWORD),
        ("lpNext", ctypes.c_void_p),
        ("reserved", ctypes.c_size_t),
    ]


def _winmm_api():
    """Load winmm once.  Return None when no playback device is available."""
    global _WINMM_API, _WINMM_PROBED
    if _WINMM_PROBED:
        return _WINMM_API
    _WINMM_PROBED = True
    try:
        api = ctypes.WinDLL("winmm")
        api.waveOutGetNumDevs.restype = wintypes.UINT
        api.waveOutOpen.argtypes = [
            ctypes.POINTER(ctypes.c_void_p), wintypes.UINT,
            ctypes.POINTER(_WaveFormatEx), ctypes.c_void_p,
            ctypes.c_void_p, wintypes.UINT,
        ]
        api.waveOutOpen.restype = wintypes.UINT
        for name in ("waveOutWrite", "waveOutPrepareHeader",
                     "waveOutUnprepareHeader", "waveOutReset", "waveOutClose"):
            fn = getattr(api, name)
            fn.restype = wintypes.UINT
        for name in ("waveOutWrite", "waveOutPrepareHeader",
                     "waveOutUnprepareHeader"):
            getattr(api, name).argtypes = [
                ctypes.c_void_p, ctypes.POINTER(_WaveHdr), wintypes.UINT,
            ]
        api.waveOutReset.argtypes = [ctypes.c_void_p]
        api.waveOutClose.argtypes = [ctypes.c_void_p]
        _WINMM_API = api if int(api.waveOutGetNumDevs() or 0) > 0 else None
    except Exception:
        _WINMM_API = None
    return _WINMM_API


class _WaveOutPcmStream:
    """Queue PCM16 buffers into a single waveOut device handle.

    ``write_wav`` only queues a block; playback continues while the caller
    synthesizes/pulls the next piece.  ``finish`` waits for queued blocks and
    ``close`` resets the handle when the user cancels an utterance.
    """

    def __init__(self, api=None) -> None:
        self._api = api if api is not None else _winmm_api()
        if self._api is None:
            raise _WaveOutUnavailable("waveOut 无可用音频输出设备")
        self._handle = ctypes.c_void_p()
        self._opened = False
        self._channels = 0
        self._rate = 0
        self._blocks: list[tuple[_WaveHdr, object, int]] = []

    @staticmethod
    def _decode_wav(data: bytes, volume: float):
        try:
            with wave.open(io.BytesIO(data), "rb") as src:
                if src.getcomptype() != "NONE":
                    raise ValueError("compressed WAV")
                channels = int(src.getnchannels())
                width = int(src.getsampwidth())
                rate = int(src.getframerate())
                frames = src.readframes(src.getnframes())
        except Exception as exc:
            raise _WaveOutUnavailable("无效的 WAV 音频") from exc
        if width != 2 or channels not in (1, 2) or not (8000 <= rate <= 96000):
            raise _WaveOutUnavailable("不支持的 WAV 音频格式")
        if volume < 0.999:
            frames = _scale_pcm(frames, width, volume)
        return channels, rate, frames

    def _open(self, channels: int, rate: int) -> None:
        fmt = _WaveFormatEx()
        fmt.wFormatTag = _WAVE_FORMAT_PCM
        fmt.nChannels = channels
        fmt.nSamplesPerSec = rate
        fmt.nBlockAlign = channels * 2
        fmt.nAvgBytesPerSec = rate * fmt.nBlockAlign
        fmt.wBitsPerSample = 16
        fmt.cbSize = 0
        rc = int(self._api.waveOutOpen(
            ctypes.byref(self._handle), _WAVE_MAPPER,
            ctypes.byref(fmt), None, None, 0))
        if rc != 0:
            raise _WaveOutUnavailable(f"waveOutOpen 失败 ({rc})")
        self._opened = True
        self._channels = channels
        self._rate = rate

    def _reap(self) -> None:
        if not self._opened:
            return
        remaining = []
        for header, buf, size in self._blocks:
            if header.dwFlags & _WHDR_DONE:
                try:
                    self._api.waveOutUnprepareHeader(
                        self._handle, ctypes.byref(header), ctypes.sizeof(header))
                except Exception:
                    pass
            else:
                remaining.append((header, buf, size))
        self._blocks = remaining

    def _close_handle(self) -> None:
        if not self._opened:
            self._blocks = []
            return
        try:
            self._api.waveOutReset(self._handle)
        except Exception:
            pass
        deadline = time.monotonic() + 0.3
        while self._blocks and time.monotonic() < deadline:
            self._reap()
            if self._blocks:
                time.sleep(0.005)
        for header, _buf, _size in self._blocks:
            try:
                self._api.waveOutUnprepareHeader(
                    self._handle, ctypes.byref(header), ctypes.sizeof(header))
            except Exception:
                pass
        self._blocks = []
        try:
            self._api.waveOutClose(self._handle)
        except Exception:
            pass
        self._handle = ctypes.c_void_p()
        self._opened = False

    def _wait_done(self, stop_event: threading.Event,
                   initial_seconds: float | None = None) -> bool:
        """Wait for all currently queued blocks. True unless stopped/timed out."""
        if not self._opened:
            return True
        if initial_seconds is None:
            bytes_per_second = max(1, self._rate * self._channels * 2)
            initial_seconds = sum(size for _, _, size in self._blocks) / bytes_per_second
        deadline = time.monotonic() + max(2.0, initial_seconds + 5.0)
        while self._blocks:
            self._reap()
            if not self._blocks:
                return True
            if stop_event.is_set():
                return True
            if time.monotonic() > deadline:
                raise _WaveOutUnavailable("waveOut 播放超时")
            time.sleep(0.005)
        return True

    def write_wav(self, wav: bytes, stop_event: threading.Event,
                  volume: float) -> None:
        if stop_event.is_set():
            return
        if volume <= 0.001:
            return
        channels, rate, frames = self._decode_wav(wav, volume)
        if not frames:
            return
        if self._opened and (channels != self._channels or rate != self._rate):
            # Different engine/format inside the same utterance: let queued
            # audio finish, then reopen the device with the new format.
            self._wait_done(stop_event)
            self._close_handle()
            if stop_event.is_set():
                return
        if not self._opened:
            self._open(channels, rate)
        while len(self._blocks) >= _WAVE_MAX_QUEUED_BLOCKS and not stop_event.is_set():
            self._reap()
            if len(self._blocks) >= _WAVE_MAX_QUEUED_BLOCKS:
                time.sleep(0.005)
        if stop_event.is_set():
            return
        buf = ctypes.create_string_buffer(frames, len(frames))
        header = _WaveHdr()
        header.lpData = ctypes.cast(buf, ctypes.c_void_p)
        header.dwBufferLength = len(frames)
        rc = int(self._api.waveOutPrepareHeader(
            self._handle, ctypes.byref(header), ctypes.sizeof(header)))
        if rc != 0:
            raise _WaveOutUnavailable(f"waveOutPrepareHeader 失败 ({rc})")
        rc = int(self._api.waveOutWrite(
            self._handle, ctypes.byref(header), ctypes.sizeof(header)))
        if rc != 0:
            try:
                self._api.waveOutUnprepareHeader(
                    self._handle, ctypes.byref(header), ctypes.sizeof(header))
            except Exception:
                pass
            raise _WaveOutUnavailable(f"waveOutWrite 失败 ({rc})")
        self._blocks.append((header, buf, len(frames)))

    def finish(self, stop_event: threading.Event) -> bool:
        return self._wait_done(stop_event)

    def close(self) -> None:
        self._close_handle()

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass


class _SpeechAudioSession:
    """One utterance's audio sink: continuous waveOut, winsound fallback.

    If waveOut cannot be opened before any audio is submitted, fall back to the
    previous per-piece ``winsound`` path.  After audio has actually started on
    waveOut a device error is surfaced instead of replaying pieces.
    """

    def __init__(self, service: "VoiceService", volume: float) -> None:
        self.service = service
        self.volume = float(volume)
        self._player: _WaveOutPcmStream | None = None
        self._fallback = False
        self._submitted = 0
        self._closed = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False

    def _ensure_player(self) -> bool:
        if self._player is not None:
            return True
        try:
            self._player = _WaveOutPcmStream()
            return True
        except _WaveOutUnavailable:
            self._fallback = True
            return False

    def submit(self, wav: bytes, stop_event: threading.Event) -> bool:
        if self._closed:
            return False
        if stop_event.is_set() or self.volume <= 0.001:
            return True
        if self._fallback:
            return self.service._play_wav_bytes(wav, stop_event, self.volume)
        if not self._ensure_player():
            return self.service._play_wav_bytes(wav, stop_event, self.volume)
        try:
            self._player.write_wav(wav, stop_event, self.volume)
            self._submitted += 1
            return True
        except _WaveOutUnavailable as exc:
            had_audio = self._submitted > 0
            self._player.close()
            self._player = None
            if had_audio:
                self.service.error = f"连续音频输出失败：{exc}"
                return False
            # No audio reached the device yet: keep the old playback path.
            self._fallback = True
            return self.service._play_wav_bytes(wav, stop_event, self.volume)
        except Exception as exc:  # noqa: BLE001
            self.service.error = f"{type(exc).__name__}: {exc}"
            self.close()
            return False

    def finish(self, stop_event: threading.Event) -> bool:
        player, self._player = self._player, None
        if player is None:
            return True
        try:
            return player.finish(stop_event)
        except _WaveOutUnavailable as exc:
            self.service.error = f"连续音频输出失败：{exc}"
            return False
        except Exception as exc:  # noqa: BLE001
            self.service.error = f"{type(exc).__name__}: {exc}"
            return False
        finally:
            player.close()

    def close(self) -> None:
        self._closed = True
        player, self._player = self._player, None
        if player is not None:
            player.close()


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


class SpeechStream:
    """Incremental speech handle returned by :meth:`VoiceService.begin_stream`.

    The UI pushes sentence pieces as they become available from the LLM
    stream, then calls :meth:`finish` with the stream sentinel.  Playback runs
    in the service's worker so the UI thread never blocks on model calls.
    """

    def __init__(self, service, stop_event: threading.Event, token: int,
                 on_done=None) -> None:
        self._service = service
        self._stop_event = stop_event
        self._token = token
        self._on_done = on_done
        self._queue: queue.Queue = queue.Queue()
        self._closed = False
        self._thread = threading.Thread(
            target=self._run, daemon=True, name="bf-speech-stream")

    def start(self) -> None:
        self._thread.start()

    def feed(self, piece: str) -> None:
        """Queue one already-split speakable piece."""
        if self._closed:
            return
        text = _clean_text(str(piece or ""))
        if text:
            self._queue.put(("piece", text))

    def finish(self) -> None:
        """Mark that no more text will arrive; queued audio still finishes."""
        if self._closed:
            return
        self._closed = True
        self._queue.put(("end", None))

    def pieces(self):
        """Yield queued pieces until finish() or cancellation."""
        while not self._stop_event.is_set():
            try:
                kind, payload = self._queue.get(timeout=0.1)
            except queue.Empty:
                continue
            if kind == "end":
                break
            if kind == "piece":
                yield payload

    def _run(self) -> None:
        self._service._run_stream_worker(self)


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
        # MeloTTS 探活短时缓存，与 CosyVoice 的 _cosy_cache 同一策略
        self._melo_cache: tuple[float, dict | None] = (0.0, None)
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
        if value == "melotts":
            cached = getattr(self, "_melo_cache", (0.0, None))[1]
            if cached and cached.get("ready") and not cached.get("error"):
                return "melotts"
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
        if value == "melotts":
            # 与 CosyVoice2 同策略：MeloTTS 服务在线且模型加载完成才用，
            # 否则回退 Piper / SAPI，避免第一句就失败。
            info = self.melotts_status(max_age=1.5)
            if info and info.get("ready") and not info.get("error"):
                return "melotts"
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

    def melotts_client(self):
        """返回一个按当前配置构造的 MeloTTS 客户端。"""
        from .melotts import MeloTTSClient, DEFAULT_URL
        try:
            url = str(self.cfg.get("voice.melotts_url", DEFAULT_URL) or DEFAULT_URL)
        except Exception:
            url = DEFAULT_URL
        return MeloTTSClient(url)

    @property
    def melotts_info(self) -> dict | None:
        """MeloTTS 服务的自述信息；离线时 None。"""
        try:
            return self.melotts_client().health()
        except Exception:
            return None

    def melotts_status(self, max_age: float = 3.0) -> dict | None:
        """界面用的探活结果：短时缓存，避免每次刷新都卡 0.5 秒。"""
        now = time.time()
        cached_ts, cached = getattr(self, "_melo_cache", (0.0, None))
        if now - cached_ts < max_age:
            return cached
        value = self.melotts_info
        self._melo_cache = (now, value)
        return value

    def invalidate_melotts_status(self) -> None:
        self._melo_cache = (0.0, None)

    @property
    def melotts_available(self) -> bool:
        """MeloTTS 服务是否已就绪（模型加载完成且无错误）。"""
        info = self.melotts_info
        return bool(info and info.get("ready") and not info.get("error"))

    @property
    def melotts_deployed(self) -> bool:
        """MeloTTS 是否已经部署（venv + melo 包 + 服务脚本），纯文件系统检查。"""
        try:
            from .melotts import melotts_installed
            return bool(melotts_installed())
        except Exception:
            return False

    def melotts_voice(self) -> str:
        """当前配置的 MeloTTS 音色：ZH_FEMALE / EN_FEMALE。"""
        from .melotts import DEFAULT_VOICE, normalize_voice
        try:
            value = self.cfg.get("voice.melotts_voice", DEFAULT_VOICE)
        except Exception:
            value = DEFAULT_VOICE
        return normalize_voice(value)

    @property
    def available(self) -> bool:
        backend = self._current_backend()
        if backend == "piper":
            return self.piper_available
        if backend == "cosyvoice":
            # 服务在线就直接用；不在线时只要本地 Piper 可用，
            # 仍然允许进入合成流程，由工作线程回退到 Piper 出声。
            return self.cosyvoice_available or self.piper_available
        if backend == "melotts":
            # 与 CosyVoice2 一致：服务未就绪时只要 Piper 可用，
            # 仍允许进入合成流程，由工作线程回退到 Piper 出声。
            return self.melotts_available or self.piper_available
        return bool(self._win32_ready)

    def streaming_enabled(self) -> bool:
        """Whether the selected voice backend can start before the reply ends."""
        if not self.enabled:
            return False
        try:
            value = str(self.cfg.get("voice.backend", "sapi") or "sapi").lower()
        except Exception:
            return False
        return value in ("piper", "cosyvoice", "melotts")

    def begin_stream(self, on_done=None) -> SpeechStream | None:
        """Start an incrementally-fed speech utterance.

        Text pieces are queued by the chat window while the LLM is still
        streaming.  Backend selection and any fallback happen inside the
        speech worker, so the UI thread is never blocked.
        """
        if not self.enabled:
            return None
        self.stop()
        stop_event = threading.Event()
        with self._state_lock:
            self._speech_generation += 1
            token = self._speech_generation
            self._active_stop = stop_event
            self.is_speaking = True
        stream = SpeechStream(self, stop_event, token, on_done)
        stream.start()
        return stream

    def _run_stream_worker(self, stream: SpeechStream) -> None:
        """Speech worker for an incremental (streaming) utterance."""
        stop_event = stream._stop_event
        token = stream._token
        with self._worker_lock:
            self.error = ""
            self.notice = ""
            try:
                if stop_event.is_set():
                    return
                backend = self._current_backend()
                pieces = stream.pieces()
                if backend == "cosyvoice":
                    self._speak_cosyvoice("", stop_event, pieces=pieces)
                elif backend == "melotts":
                    self._speak_melotts("", stop_event, pieces=pieces)
                elif backend == "piper":
                    self._speak_piper_pieces(pieces, stop_event)
                else:
                    self._speak_sapi_pieces(pieces, stop_event)
            except Exception as exc:  # noqa: BLE001
                self.error = f"{type(exc).__name__}: {exc}"
            finally:
                with self._state_lock:
                    if token == self._speech_generation:
                        self.is_speaking = False
                self._finish_callback(stream._on_done)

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
                if backend == "melotts":
                    if self._speak_melotts(text, stop_event):
                        return
                    if stop_event.is_set():
                        return
                    # MeloTTS 服务不可用时退回本地 Piper，保证还能出声
                    if self.piper_available and self._speak_piper(text, stop_event):
                        reason = self.error or "MeloTTS 服务不可用"
                        self.error = ""
                        self.notice = f"{reason}，已用 Piper 代读"
                        return
                    if not self.error:
                        self.error = "MeloTTS 合成失败，且无可用备用语音"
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
                         stop_event: threading.Event, pieces=None) -> bool:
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
            chunks = pieces if pieces is not None else _split_for_speech(text)
            if pieces is None and not chunks:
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
            with _SpeechAudioSession(self, volume) as session:
                deadline = time.monotonic() + 120
                while True:
                    if stop_event.is_set():
                        return True
                    try:
                        kind, payload = pipe.get(timeout=0.05)
                    except queue.Empty:
                        if time.monotonic() >= deadline:
                            self.error = "CosyVoice 合成超时"
                            return False
                        continue
                    deadline = time.monotonic() + 120
                    if kind == "end":
                        return session.finish(stop_event)
                    if kind == "error":
                        self.error = str(payload)
                        return False
                    if not session.submit(payload, stop_event):
                        return False
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {exc}"
            return False

    def _speak_melotts(self, text: str,
                       stop_event: threading.Event, pieces=None) -> bool:
        """调用本地 MeloTTS 服务合成并播放。

        按句切分（``_split_for_speech``）、磁盘缓存（key 带 ``melo:<voice>``
        前缀）后逐段交给 ``_play_wav_bytes``，可被 stop_event 随时打断。
        语速沿用 rate → speed 映射（0.6–1.6），与 CosyVoice2 保持一致。
        """
        try:
            from .melotts import MeloTTSError
        except Exception as exc:  # noqa: BLE001
            self.error = f"{type(exc).__name__}: {exc}"
            return False
        try:
            client = self.melotts_client()
            info = client.health()
            if info is None:
                self.error = "MeloTTS 服务不可用"
                return False
            if info.get("error"):
                self.error = f"MeloTTS 模型加载失败：{info.get('error')}"
                return False
            if not info.get("ready"):
                self.error = "MeloTTS 模型正在加载"
                return False
            if stop_event.is_set():
                return True
            speed = 1.0 + max(-10, min(10, int(self.rate))) * 0.05
            speed = max(0.6, min(1.6, speed))
            voice = self.melotts_voice()
            cache_prefix = f"melo:{voice}"
            volume = max(0, min(100, int(self.volume))) / 100.0
            chunks = pieces if pieces is not None else _split_for_speech(text)
            if pieces is None and not chunks:
                return True

            pipe: queue.Queue = queue.Queue()

            def produce() -> None:
                try:
                    for piece in chunks:
                        if stop_event.is_set():
                            break
                        key = _cache_key(piece, speed, cache_prefix)
                        audio = _cache_read(key)
                        if audio is not None:
                            self.cache_hits += 1
                        else:
                            audio = client.synthesize(
                                piece, speed=speed, voice=voice)
                            _cache_write(key, audio)
                        if stop_event.is_set():
                            break
                        pipe.put(("audio", audio))
                except MeloTTSError as exc:
                    pipe.put(("error", str(exc) or "MeloTTS 合成失败"))
                except Exception as exc:  # noqa: BLE001
                    pipe.put(("error", f"{type(exc).__name__}: {exc}"))
                finally:
                    pipe.put(("end", None))

            # Synthesise the next piece while the current one is playing.
            # This keeps sentence gaps small and works for the final
            # two-piece reply path as well as early streaming pieces.
            threading.Thread(target=produce, daemon=True).start()
            with _SpeechAudioSession(self, volume) as session:
                deadline = time.monotonic() + 180
                while True:
                    if stop_event.is_set():
                        return True
                    try:
                        kind, payload = pipe.get(timeout=0.05)
                    except queue.Empty:
                        if time.monotonic() >= deadline:
                            self.error = "MeloTTS 合成超时"
                            return False
                        continue
                    deadline = time.monotonic() + 180
                    if kind == "end":
                        return session.finish(stop_event)
                    if kind == "error":
                        self.error = str(payload)
                        return False
                    if not session.submit(payload, stop_event):
                        return False
        except MeloTTSError as exc:
            self.error = str(exc) or "MeloTTS 合成失败"
            return False
        except Exception as exc:  # noqa: BLE001
            self.error = f"{type(exc).__name__}: {exc}"
            return False

    def _speak_piper_pieces(self, pieces,
                            stop_event: threading.Event) -> bool:
        """Speak incrementally delivered pieces, prefetching the next one.

        Piper starts one short-lived process per piece.  A producer thread
        synthesises piece N+1 while the worker plays piece N, so the sentence
        boundary does not add the full Piper process startup to every gap.
        """
        try:
            pipe: queue.Queue = queue.Queue()
            volume = max(0, min(100, int(self.volume))) / 100.0

            def produce() -> None:
                try:
                    for piece in pieces:
                        if stop_event.is_set():
                            break
                        data = self._piper_synthesize(piece, stop_event)
                        if data is None:
                            if stop_event.is_set():
                                break
                            pipe.put(("error", self.error or "Piper 语音合成失败"))
                            return
                        if stop_event.is_set():
                            break
                        pipe.put(("audio", data))
                except Exception as exc:  # noqa: BLE001
                    pipe.put(("error", f"{type(exc).__name__}: {exc}"))
                finally:
                    pipe.put(("end", None))

            threading.Thread(target=produce, daemon=True).start()
            with _SpeechAudioSession(self, volume) as session:
                deadline = time.monotonic() + 180
                while True:
                    if stop_event.is_set():
                        return True
                    try:
                        kind, payload = pipe.get(timeout=0.05)
                    except queue.Empty:
                        if time.monotonic() >= deadline:
                            self.error = "Piper 合成超时"
                            return False
                        continue
                    deadline = time.monotonic() + 180
                    if kind == "end":
                        return session.finish(stop_event)
                    if kind == "error":
                        self.error = str(payload)
                        return False
                    if not session.submit(payload, stop_event):
                        return False
        except Exception as exc:  # noqa: BLE001
            self.error = f"{type(exc).__name__}: {exc}"
            return False

    def _speak_sapi_pieces(self, pieces,
                           stop_event: threading.Event) -> bool:
        """Fallback for an incremental utterance: SAPI / PowerShell."""
        try:
            for piece in pieces:
                if stop_event.is_set():
                    return True
                if self._speak_win32com_async(piece, stop_event):
                    continue
                if stop_event.is_set():
                    return True
                if self._speak_powershell(piece, stop_event):
                    self.error = ""
                    continue
                if not self.error:
                    self.error = "win32com SAPI 朗读失败"
                return False
            return True
        except Exception as exc:  # noqa: BLE001
            self.error = f"{type(exc).__name__}: {exc}"
            return False

    def _new_piper_workdir(self) -> Path:
        """Create a Piper work folder on the shared cache drive.

        The bundled 2023 Piper build can silently miss its output when given
        an absolute path on a different Windows drive than its working
        directory (for example TEMP on C: while Piper runs from E:).  Prefer
        the portable cache root; fall back to the system temp if unavailable.
        """
        try:
            from .paths import cache_root
            root = cache_root() / "tts-tmp"
            root.mkdir(parents=True, exist_ok=True)
            return Path(tempfile.mkdtemp(prefix="bf_piper_", dir=str(root)))
        except Exception:
            return Path(tempfile.mkdtemp(prefix="bf_piper_"))

    def _piper_synthesize(self, text: str,
                          stop_event: threading.Event) -> bytes | None:
        """Run Piper for one piece; return WAV bytes (None on stop/failure)."""
        workdir: Path | None = None
        try:
            from .paths import piper_runtime_dir, piper_voice_path
            runtime = piper_runtime_dir()
            exe = runtime / "piper.exe"
            model = piper_voice_path(self._piper_voice_id())
            config = Path(str(model) + ".json")
            if not exe.is_file() or not model.is_file() or not config.is_file():
                self.error = "Piper 运行时或音色文件缺失"
                return None
            if stop_event.is_set():
                return None
            rate = max(-10, min(10, int(self.rate)))
            length_scale = max(0.60, min(1.60, 1.0 - rate * 0.05))
            workdir = self._new_piper_workdir()
            raw_wav = workdir / "speech.wav"
            cmd = [
                str(exe), "-m", str(model), "-c", str(config),
                "-f", str(raw_wav),
                "--length_scale", f"{length_scale:.3f}",
                "--sentence_silence", "0.10",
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
            if stop_event.is_set():
                return None
            if code != 0:
                self.error = f"Piper 合成进程退出码 {code}"
                return None
            if not raw_wav.is_file():
                self.error = "Piper 未生成音频文件"
                return None
            return raw_wav.read_bytes()
        except Exception as exc:  # noqa: BLE001
            self.error = f"{type(exc).__name__}: {exc}"
            return None
        finally:
            self._piper_proc = None
            if workdir is not None:
                try:
                    shutil.rmtree(workdir, ignore_errors=True)
                except Exception:
                    pass

    def _speak_piper(self, text: str,
                     stop_event: threading.Event) -> bool:
        """Synthesize with the bundled Piper runtime and play the WAV."""
        try:
            data = self._piper_synthesize(text, stop_event)
            if data is None:
                return stop_event.is_set()
            volume = max(0, min(100, int(self.volume))) / 100.0
            return self._play_wav_bytes(data, stop_event, volume)
        except Exception as exc:  # noqa: BLE001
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
