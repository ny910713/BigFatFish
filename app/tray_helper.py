"""Reliable notification-area helper for the packaged pet.

Some PyInstaller windowed processes are rejected by Explorer's
Shell_NotifyIcon registration (NIM_ADD returns 0).  A tiny hidden PowerShell /
WinForms NotifyIcon hosted in its own process is accepted consistently.  The
main app starts it at launch and polls a signal file for double-clicks.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from .paths import data_dir


class TrayHelper:
    def __init__(self, icon: Path, tooltip: str) -> None:
        self.icon = Path(icon)
        self.tooltip = tooltip
        self.signal = data_dir() / "tray_show.signal"
        self.script = data_dir() / "tray_helper.ps1"
        self.proc: subprocess.Popen | None = None
        try:
            self.signal.unlink()
        except OSError:
            pass
        self._write_script()
        self._start()

    def _write_script(self) -> None:
        def psq(value: str) -> str:
            return "'" + value.replace("'", "''") + "'"

        script = "\n".join([
            "param([int]$ParentPid, [string]$IconPath, [string]$Tooltip, [string]$SignalPath)",
            "$ErrorActionPreference = 'SilentlyContinue'",
            "Add-Type -AssemblyName System.Windows.Forms",
            "Add-Type -AssemblyName System.Drawing",
            "$form = New-Object System.Windows.Forms.Form",
            "$form.ShowInTaskbar = $false",
            "$form.WindowState = 'Minimized'",
            "$form.FormBorderStyle = 'None'",
            "$form.Opacity = 0",
            "$ni = New-Object System.Windows.Forms.NotifyIcon",
            "try { $ni.Icon = New-Object System.Drawing.Icon($IconPath) } catch { $ni.Icon = [System.Drawing.SystemIcons]::Application }",
            "$ni.Text = $Tooltip",
            "$ni.Visible = $true",
            "$ni.add_MouseDoubleClick({ try { [IO.File]::WriteAllText($SignalPath, 'show') } catch {} })",
            "$timer = New-Object System.Windows.Forms.Timer",
            "$timer.Interval = 1000",
            "$timer.add_Tick({ if (-not (Get-Process -Id $ParentPid -ErrorAction SilentlyContinue)) { $ni.Visible = $false; $form.Close() } })",
            "$timer.Start()",
            "[System.Windows.Forms.Application]::Run($form)",
        ])
        self.script.write_text(script, encoding="utf-8-sig")

    def _start(self) -> None:
        windir = os.environ.get("WINDIR", r"C:\Windows")
        powershell = Path(windir) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        if not powershell.is_file():
            powershell = Path("powershell.exe")
        flags = 0x08000000  # CREATE_NO_WINDOW
        try:
            self.proc = subprocess.Popen(
                [str(powershell), "-NoProfile", "-ExecutionPolicy", "Bypass",
                 "-WindowStyle", "Hidden", "-File", str(self.script),
                 str(os.getpid()), str(self.icon), self.tooltip, str(self.signal)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, creationflags=flags,
                close_fds=True,
            )
        except Exception:
            self.proc = None

    def poll(self) -> bool:
        """Return True when the helper reported a double-click."""
        try:
            if self.signal.is_file():
                self.signal.unlink()
                return True
        except OSError:
            pass
        if self.proc is not None and self.proc.poll() is not None:
            # Restart a dead helper (Explorer restarts, script failure, etc.).
            self.proc = None
            self._start()
        return False

    def balloon(self, title: str, text: str) -> None:
        # Optional balloon is not needed for the core show/hide behavior.
        return

    def close(self) -> None:
        if self.proc is not None:
            try:
                self.proc.terminate()
            except Exception:
                pass
            self.proc = None
