"""Head-area stickers: scan SysAtlas\\表情图 and decode the GIF frames.

Display mode is "image first, bubble second": the app plays one clip in the
340x340 head area, then drops back to the speech bubble underneath it.
"""
from __future__ import annotations

import re
import threading
import time
from pathlib import Path

from PIL import Image

FOLDERS = ("开心", "难过", "生气", "害羞", "惊讶", "困倦", "好奇", "其他")
IMAGE_EXTS = {".gif", ".png", ".jpg", ".jpeg", ".webp", ".bmp"}
# "10N01_猫猫搓手" -> "猫猫搓手"
_PREFIX = re.compile(r"^[A-Za-z0-9]{2,6}_")
DEFAULT_SECONDS = 4.0


def display_name(stem: str, folder: str) -> str:
    name = _PREFIX.sub("", str(stem))
    prefix = f"{folder}-"
    if name.startswith(prefix):
        name = name[len(prefix):]
    return name or str(stem)


def scan(root: Path) -> list[tuple[str, list[tuple[str, Path, str]]]]:
    """Return [(emotion folder, [(label, path, kind)])] in canonical order.

    ``kind`` is ``"action"`` for a webp that has a sidecar json (body clip) and
    ``"image"`` for everything else (shown above the head).
    """
    result: list[tuple[str, list[tuple[str, Path, str]]]] = []
    if not root.is_dir():
        return result
    names = [p.name for p in root.iterdir() if p.is_dir()]
    ordered = [f for f in FOLDERS if f in names]
    ordered += sorted(n for n in names if n not in FOLDERS)
    for name in ordered:
        items: list[tuple[str, Path, str]] = []
        for path in sorted((root / name).iterdir(), key=lambda p: p.name):
            if not path.is_file():
                continue
            suffix = path.suffix.lower()
            if suffix not in IMAGE_EXTS:
                continue
            kind = "action" if (suffix == ".webp"
                                and path.with_suffix(".json").is_file()) else "image"
            items.append((display_name(path.stem, name), path, kind))
        result.append((name, items))
    return result


class MemeClip:
    """Decode one GIF/static image off the UI thread, frame by frame."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.frames: list[Image.Image] = []
        self.durations: list[float] = []
        self.error = ""
        self.done = False
        self._thread = threading.Thread(target=self._load, daemon=True)
        self._thread.start()

    def _load(self) -> None:
        try:
            with Image.open(self.path) as im:
                count = getattr(im, "n_frames", 1)
                for index in range(count):
                    im.seek(index)
                    frame = im.convert("RGBA")
                    self.frames.append(frame)
                    delay = float(im.info.get("duration", 0) or 0) / 1000.0
                    self.durations.append(min(0.5, max(0.04, delay or 0.08)))
        except Exception as exc:  # pragma: no cover - defensive
            self.error = str(exc)
        finally:
            self.done = True

    def ready(self) -> bool:
        return bool(self.frames)

    def frame_at(self, elapsed: float) -> Image.Image | None:
        if not self.frames:
            return None
        available = len(self.frames)
        durations = self.durations[:available]
        total = sum(durations)
        if total <= 0:
            return self.frames[0]
        position = max(0.0, elapsed) % total
        acc = 0.0
        for index, delay in enumerate(durations):
            acc += delay
            if position < acc:
                return self.frames[index]
        return self.frames[available - 1]


class MemePlayer:
    """Owns the current clip and its timing; the app only asks for a frame."""

    def __init__(self) -> None:
        self._clip: MemeClip | None = None
        self._start = 0.0
        self._until = 0.0
        self.path: Path | None = None

    def play(self, path: Path, seconds: float = DEFAULT_SECONDS) -> None:
        path = Path(path)
        if self._clip is not None and self._clip.path == path and time.time() < self._until:
            return
        self.stop()
        self._clip = MemeClip(path)
        self._start = time.time()
        self._until = self._start + max(0.5, float(seconds))
        self.path = path

    def stop(self) -> None:
        self._clip = None
        self._start = 0.0
        self._until = 0.0
        self.path = None

    def active(self, now: float | None = None) -> bool:
        if self._clip is None:
            return False
        now = time.time() if now is None else now
        return now < self._until

    def expired(self, now: float | None = None) -> bool:
        if self._clip is None:
            return False
        now = time.time() if now is None else now
        return now >= self._until

    def remaining(self, now: float | None = None) -> float:
        if self._clip is None:
            return 0.0
        now = time.time() if now is None else now
        return max(0.0, self._until - now)

    def frame(self, now: float | None = None) -> tuple[Image.Image | None, tuple]:
        """Return (frame, cache key fragment) for the renderer."""
        if self._clip is None:
            return None, ("", 0)
        now = time.time() if now is None else now
        elapsed = max(0.0, now - self._start)
        frame = self._clip.frame_at(elapsed)
        index = 0
        if frame is not None:
            try:
                index = self._clip.frames.index(frame)
            except ValueError:
                index = 0
        return frame, (str(self._clip.path), index)
