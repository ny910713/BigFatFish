"""Per-session local chat transcript under the project chat folder."""
from __future__ import annotations

import time
from pathlib import Path

from .paths import chat_dir


class ChatSessionLog:
    """Create one timestamped TXT when a user starts a chat session."""

    def __init__(self, directory: Path | None = None) -> None:
        self.directory = Path(directory) if directory else chat_dir()
        self.directory.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d%H%M%S")
        path = self.directory / f"{stamp}.txt"
        suffix = 2
        while path.exists():
            path = self.directory / f"{stamp}_{suffix}.txt"
            suffix += 1
        self.path = path
        self._handle = None
        try:
            self._handle = path.open("w", encoding="utf-8-sig", newline="\n")
            started = time.strftime("%Y-%m-%d %H:%M:%S")
            self._handle.write("大肥鱼聊天记录\n")
            self._handle.write(f"开始时间：{started}\n")
            self._handle.write("参与：用户、大肥鱼\n")
            self._handle.write("=" * 48 + "\n")
            self._handle.flush()
        except OSError:
            self._handle = None

    def append(self, who: str, text: str) -> None:
        if self._handle is None or not (text or "").strip():
            return
        label = "用户" if who == "user" else "大肥鱼"
        body = str(text).replace("\r\n", "\n").replace("\r", "\n")
        body = body.replace("\n", "\n    ")
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        try:
            self._handle.write(f"[{stamp}] {label}：{body}\n")
            self._handle.flush()
        except OSError:
            pass

    def close(self) -> None:
        if self._handle is not None:
            try:
                self._handle.flush()
                self._handle.close()
            except OSError:
                pass
            self._handle = None
