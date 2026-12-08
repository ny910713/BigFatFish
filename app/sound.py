"""Tiny synthesized blips for interactions (no audio assets needed)."""
from __future__ import annotations

import io
import math
import struct
import wave

try:
    import winsound
except Exception:  # pragma: no cover - non-Windows
    winsound = None

RATE = 22050


def _tone(freq: float, ms: int, volume: float, slide: float = 0.0) -> list[float]:
    n = max(1, int(RATE * ms / 1000))
    out = []
    attack = max(1, int(RATE * 0.008))
    release = max(1, int(RATE * 0.03))
    phase = 0.0
    for i in range(n):
        f = freq + slide * (i / n)
        phase += 2 * math.pi * f / RATE
        env = 1.0
        if i < attack:
            env = i / attack
        elif i > n - release:
            env = max(0.0, (n - i) / release)
        sample = (math.sin(phase) * 0.85 + math.sin(phase * 2) * 0.15) * volume * env
        out.append(sample)
    return out


def _wav(samples: list[float]) -> bytes:
    frames = b"".join(struct.pack("<h", int(max(-1.0, min(1.0, s)) * 32767)) for s in samples)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(frames)
    return buf.getvalue()


class Sound:
    def __init__(self, cfg) -> None:
        self.cfg = cfg
        self.enabled = bool(cfg.get("behavior.sound", True))
        self._cache: dict[str, bytes] = {}
        self._clip = {
            "click": [(880, 55, 0.10), (1180, 60, 0.09)],
            "feed": [(520, 60, 0.10), (680, 60, 0.10), (900, 95, 0.10)],
            "happy": [(660, 55, 0.09), (880, 55, 0.09), (1040, 95, 0.10)],
            "sleep": [(420, 140, 0.06), (310, 220, 0.05)],
            "chat": [(720, 45, 0.08), (980, 65, 0.08)],
            "remind": [(880, 70, 0.09), (660, 70, 0.08), (880, 90, 0.09)],
        }

    def _bytes(self, kind: str) -> bytes | None:
        if kind in self._cache:
            return self._cache[kind]
        if kind not in self._clip:
            return None
        samples: list[float] = []
        for i, (freq, ms, vol) in enumerate(self._clip[kind]):
            samples.extend(_tone(freq, ms, vol))
            if i < len(self._clip[kind]) - 1:
                samples.extend([0.0] * int(RATE * 0.012))
        data = _wav(samples)
        self._cache[kind] = data
        return data

    def play(self, kind: str) -> None:
        if not self.enabled or winsound is None:
            return
        data = self._bytes(kind)
        if not data:
            return
        try:
            winsound.PlaySound(data, winsound.SND_MEMORY | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        except Exception:
            pass
