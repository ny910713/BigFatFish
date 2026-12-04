"""Local OCR via the Windows.Media.Ocr engine (no network, no extra runtime)."""
from __future__ import annotations

import io
import os
import re
import subprocess
import sys
import threading
from pathlib import Path

from PIL import Image

from .paths import data_dir

_PS = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$path = $args[0]
$bytes = [IO.File]::ReadAllBytes($path)
$null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.DataWriter, Windows.Storage.Streams, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Media.Ocr, ContentType=WindowsRuntime]
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
function AwaitOp($op, $type) {
  $task = $asTaskGeneric.MakeGenericMethod($type).Invoke($null, @($op))
  $task.Wait(-1) | Out-Null
  $task.Result
}
$stream = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
$writer = New-Object Windows.Storage.Streams.DataWriter($stream)
$null = $writer.WriteBytes($bytes)
$store = $writer.StoreAsync()
$task = $asTaskGeneric.MakeGenericMethod([UInt32]).Invoke($null, @($store))
$task.Wait(-1) | Out-Null
$null = $writer.DetachStream()
$stream.Seek(0)
$decoder = AwaitOp ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = AwaitOp ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) { Write-Output "NO_ENGINE"; return }
$result = AwaitOp ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
Write-Output $result.Text
"""


class Ocr:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._script = data_dir() / "study" / "ocr_win.ps1"
        self._available: bool | None = None

    def available(self) -> bool:
        if sys.platform != "win32":
            return False
        with self._lock:
            if self._available is not None:
                return self._available
            try:
                self._script.parent.mkdir(parents=True, exist_ok=True)
                self._script.write_text(_PS, encoding="utf-8")
                self._available = Path(
                    r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
                ).exists()
            except Exception:
                self._available = False
            return self._available

    def read(self, image: Image.Image) -> str:
        if not self.available():
            return ""
        with self._lock:
            try:
                img = image.convert("RGB")
                if img.width < 1000:
                    scale = 2.0
                elif img.width > 1800:
                    scale = 1800 / img.width
                else:
                    scale = 1.0
                if abs(scale - 1.0) > 0.01:
                    img = img.resize((max(1, int(img.width * scale)),
                                      max(1, int(img.height * scale))), Image.LANCZOS)
                buf = io.BytesIO()
                img.save(buf, "PNG")
                tmp = self._script.parent / f"ocr_{os.getpid()}_{threading.get_ident()}.png"
                try:
                    tmp.write_bytes(buf.getvalue())
                    proc = subprocess.run(
                        [r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe",
                         "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(self._script),
                         str(tmp)],
                        capture_output=True, timeout=40,
                    )
                finally:
                    try:
                        tmp.unlink()
                    except OSError:
                        pass
                text = proc.stdout.decode("utf-8", "ignore")
                if "NO_ENGINE" in text and len(text.strip()) <= 20:
                    return ""
                text = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", text)
                text = re.sub(r"[ \t]+", " ", text)
                lines = [line.strip() for line in text.splitlines() if line.strip()]
                return "\n".join(lines)
            except Exception:
                return ""
