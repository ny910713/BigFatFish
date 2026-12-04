"""Native Windows text-to-speech through the SAPI COM voice.

The packaged app does not bundle pywin32/comtypes, so this module talks to the
SAPI SpVoice automation object directly with ctypes. It only speaks final chat
replies and due reminders; UI deltas and ambient chatter stay visual.
"""
from __future__ import annotations

import base64
import ctypes
import os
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

    def _current_backend(self) -> str:
        try:
            value = str(self.cfg.get("voice.backend", "sapi") or "sapi").lower()
        except Exception:
            value = "sapi"
        return "piper" if value == "piper" else "sapi"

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

    @property
    def available(self) -> bool:
        if self._current_backend() == "piper":
            return self.piper_available
        return bool(self._win32_ready)

    def speak(self, text: str, force: bool = False, on_done=None) -> None:
        if (not self.enabled and not force) or not self.available:
            self._finish_callback(on_done)
            return
        text = _clean_text(text)
        if not text:
            self._finish_callback(on_done)
            return
        # Interrupt the previous reply before starting this one. Speech stays
        # asynchronous so the chat button can stop it and report completion.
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
            try:
                if stop_event.is_set():
                    return
                if self._current_backend() == "piper":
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
