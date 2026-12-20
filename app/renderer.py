"""Sprite-based rendering for the blue-haired fish maid, plus speech bubbles.

The character artwork is the user-provided reference sheet; the animation is
driven by transforms (bob / sway / squash / tilt) and pre-made expression
sprites (blink / happy / rest / pray / eat). Bubbles and food effects are
procedural.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from .action_player import ActionFrames
from .config import SCALE_MIN
from .paths import (action_dir, meme_dir, system_action_dir, system_atlas_dir,
                    system_static_dir)
from .theme_light import LightTheme

W = 340          # logical canvas width
H = 350          # logical character canvas height
BUBBLE_H = 170   # logical speech bubble height (bottom of the head area)
TOP_H = 340      # logical head area above the pet (sticker + bubble)
SHADOW_PAD = 12  # transparent room below the feet for the ground shadow
SS = 2           # supersampling factor
BUBBLE_LIMIT = 300
BUBBLE_CYCLE = 2.76      # restored original rise cycle (speed = 1.0)
BUBBLE_START_Y = 176     # roughly mouth height in the 350px logical canvas
BUBBLE_TRAVEL = 118

NAVY = (18, 42, 88)
PINK = (255, 118, 164)

# The desktop speech bubble follows the light design frame even though the
# pet window itself is a transparent dark-canvas overlay.
_LIGHT = LightTheme()

FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
]


def _rgba(color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    """``#RRGGBB`` theme token -> PIL RGBA tuple."""
    text = str(color or "").lstrip("#")
    if len(text) != 6:
        return (255, 255, 255, alpha)
    return (int(text[0:2], 16), int(text[2:4], 16),
            int(text[4:6], 16), int(alpha))


@lru_cache(maxsize=64)
def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    candidates = list(FONT_CANDIDATES)
    if bold:
        candidates.insert(0, r"C:\Windows\Fonts\msyhbd.ttc")
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


@dataclass
class Pose:
    sprite: str = "front_idle"
    bob: float = 0.0
    angle: float = 0.0
    squash: float = 0.0
    bubbles: int = 0
    zzz: int = 0
    food: bool = False
    phase: float = 0.0


@dataclass
class Bitmap:
    image: Image.Image
    bgra: bytes
    alpha: bytes
    width: int
    height: int

    def hit(self, x: int, y: int) -> bool:
        if x < 0 or y < 0 or x >= self.width or y >= self.height:
            return False
        return self.alpha[y * self.width + x] > 28


STATE_FRAMES: dict[str, tuple[int, float]] = {
    "idle": (24, 0.115),
    "drink": (20, 0.11),
    "swim": (14, 0.08),
    "rest": (24, 0.15),
    "happy": (120, 0.083),
    "eat": (120, 0.083),
    "drag": (120, 0.083),
    "pet_wave": (120, 0.083),
    "pet_shy": (120, 0.083),
    "pet_angry": (120, 0.083),
    "talk": (120, 0.083),
    "reminder": (120, 0.083),
    "start": (120, 0.083),
    "exit": (120, 0.083),
}

SPRITES = {
    "front_idle": "front_idle.png",
    "front_smile": "front_smile.png",
    "pray_drag": "pray_drag.png",
    "back_idle": "back_idle.png",
    "side_left": "side_left.png",
    "side_right": "side_right.png",
    "sit_smile": "sit_smile.png",
    "feed_happy": "feed_happy.png",
    "drink_open": "drink_open.png",
    "drink_blink": "drink_blink.png",
    "eat_open": "eat_open.png",
    "eat_chew": "eat_chew.png",
    "eat_blink": "eat_blink.png",
}


class Renderer:
    def __init__(self, scale: float = 1.0) -> None:
        self.scale = max(SCALE_MIN, min(1.8, float(scale)))
        self._sprite_cache: dict[tuple[str, int, float], Image.Image] = {}
        self._frame_cache: dict[tuple[str, int, float], list[Bitmap]] = {}
        self._compose_key: tuple | None = None
        self._compose_bitmap: Bitmap | None = None
        self._speech_cache: dict[tuple[str, float], Bitmap] = {}
        self.last_speech_rect: tuple[int, int, int, int] | None = None
        self.bubble_scale = 1.0
        self.show_bubbles = True
        self._action_interval = 60.0
        self._auto_action_enabled = True
        self._icon: Image.Image | None = None
        self._avatar: Image.Image | None = None
        self.actions = ActionFrames((system_action_dir(), action_dir(), meme_dir()))
        self._action_key: tuple[str, str] | None = None
        self._action_started = 0.0
        self._source: dict[str, Image.Image] = {}
        self._facing = -1
        self._last_base_state = ""

    # ---------------------------------------------------------------- sizes
    @property
    def size(self) -> tuple[int, int]:
        return (round(W * self.scale), round((H + TOP_H + SHADOW_PAD) * self.scale))

    @property
    def pet_size(self) -> tuple[int, int]:
        return (round(W * self.scale), round(H * self.scale))

    def set_scale(self, scale: float) -> None:
        scale = max(SCALE_MIN, min(1.8, float(scale)))
        if abs(scale - self.scale) < 0.001:
            return
        self.scale = scale
        self._sprite_cache.clear()
        self._frame_cache.clear()
        self._compose_key = None
        self._speech_cache.clear()

    def set_facing(self, direction: int) -> None:
        self._facing = -1 if direction < 0 else 1

    # -------------------------------------------------------------- sprites
    def _load(self, name: str) -> Image.Image:
        if name in self._source:
            return self._source[name]
        path = system_static_dir() / SPRITES[name]
        img = Image.open(path).convert("RGBA")
        self._source[name] = img
        return img

    def _sprite(self, name: str, facing: int) -> Image.Image:
        key = (name, facing, round(self.scale, 3))
        cached = self._sprite_cache.get(key)
        if cached is not None:
            return cached
        img = self._load(name)
        target_h = max(2, int((H - 60) * self.scale * SS))
        w = max(1, round(img.width * target_h / img.height))
        img = img.resize((w, target_h), Image.LANCZOS)
        self._sprite_cache[key] = img
        return img

    # --------------------------------------------------------------- drawing
    def _pose_for(self, state: str, i: int, n: int) -> Pose:
        phase = 2 * math.pi * i / n
        s = math.sin(phase)
        if state == "idle":
            return Pose(sprite="front_idle", bob=4 * s, angle=1.2 * math.sin(phase * 0.5),
                        squash=0.008 * math.sin(phase * 2), bubbles=2, phase=phase)
        if state == "rest":
            return Pose(sprite="sit_smile", bob=1.6 * s, angle=0.8 * math.sin(phase * 0.5),
                        bubbles=1, phase=phase)
        if state == "swim":
            return Pose(sprite="side_left", bob=5 * s, angle=3.0 * math.sin(phase * 2),
                        bubbles=3, phase=phase)
        if state == "happy":
            hop = -7 * abs(math.sin(phase))
            return Pose(sprite="front_smile", bob=hop, angle=2.0 * math.sin(phase * 2),
                        squash=0.014 * abs(math.sin(phase)), phase=phase)
        if state == "eat":
            if i < 3:
                sprite = "feed_happy"
            elif i < 9:
                sprite = "eat_open"
            elif i < 16:
                sprite = "eat_chew"
            elif i < 22:
                sprite = "eat_blink"
            else:
                sprite = "eat_chew"
            return Pose(sprite=sprite, bob=1.2 * s, squash=0.010 * math.sin(phase * 4),
                        phase=phase)
        if state == "drink":
            sprite = "drink_blink" if 6 <= i < 12 else "drink_open"
            return Pose(sprite=sprite, bob=1.4 * s, angle=0.6 * math.sin(phase),
                        phase=phase)
        if state == "drag":
            # 拖拽直接使用「拖拽悬空反馈」动作帧本身的表现：
            # 不叠加任何程序绘制的头顶特效。
            return Pose(sprite="pray_drag", bob=2.0 * math.sin(phase * 2),
                        angle=8.0 * math.sin(phase * 2), phase=phase)
        if state == "talk":
            return Pose(sprite="front_smile", bob=3 * s, angle=1.4 * math.sin(phase),
                        bubbles=2, phase=phase)
        return Pose(phase=phase)

    def _draw_effects(self, canvas: Image.Image, pose: Pose, k: float) -> None:
        d = ImageDraw.Draw(canvas)
        p = pose.phase / (2 * math.pi)
        for idx in range(pose.zzz):
            t = (p + idx / max(1, pose.zzz)) % 1.0
            x = (252 + t * 24 + math.sin(t * 4) * 5) * k
            y = (104 - t * 56) * k
            size = int((14 + t * 9) * k)
            if size > 2:
                d.text((x, y), "z", font=font(size, bold=True),
                       fill=(255, 255, 255, int(220 * (1 - t) + 20)))
        if pose.food:
            # a steaming bowl of white rice (DeepSeek "白米饭" = tokens)
            bx = 205 * k
            by = 314 * k + math.sin(pose.phase * 2) * 1.5 * k
            d.ellipse([bx - 40 * k, by + 8 * k, bx + 40 * k, by + 22 * k], fill=(0, 0, 0, 34))
            # bowl body
            d.polygon([(bx - 42 * k, by - 10 * k), (bx - 26 * k, by + 18 * k),
                       (bx + 26 * k, by + 18 * k), (bx + 42 * k, by - 10 * k)],
                      fill=(239, 247, 255, 255), outline=(108, 148, 198, 255),
                      width=max(1, int(2 * k / 2)))
            # rim
            d.ellipse([bx - 45 * k, by - 18 * k, bx + 45 * k, by - 4 * k],
                      fill=(252, 253, 255, 255), outline=(108, 148, 198, 255),
                      width=max(1, int(2 * k / 2)))
            d.ellipse([bx - 36 * k, by - 14 * k, bx + 36 * k, by - 6 * k],
                      fill=(246, 250, 255, 255))
            # rice mound
            d.ellipse([bx - 34 * k, by - 36 * k, bx + 34 * k, by - 8 * k],
                      fill=(252, 250, 239, 255), outline=(226, 219, 201, 255),
                      width=max(1, int(k)))
            for i in range(9):
                gx = bx + math.cos(i * 2.1) * (20 * k) * (0.35 + 0.1 * (i % 3))
                gy = by - 22 * k + math.sin(i * 1.7) * 7 * k
                d.ellipse([gx - 1.6 * k, gy - 1 * k, gx + 1.6 * k, gy + 1 * k],
                          fill=(255, 255, 250, 230))
            # chopsticks
            d.line([(bx + 16 * k, by - 34 * k), (bx + 40 * k, by - 2 * k)],
                   fill=(166, 112, 66, 255), width=max(1, int(2 * k)))
            d.line([(bx + 24 * k, by - 34 * k), (bx + 44 * k, by - 4 * k)],
                   fill=(196, 142, 92, 255), width=max(1, int(2 * k)))
            # blue wave band on the bowl
            d.arc([bx - 36 * k, by - 4 * k, bx + 36 * k, by + 12 * k],
                  start=200, end=340, fill=(120, 184, 255, 180), width=max(1, int(2 * k / 2)))
            # steam
            for i in range(2):
                t = (p + i * 0.5) % 1.0
                sx = bx + (i - 0.5) * 18 * k
                for j in range(3):
                    yy = by - 44 * k - j * 9 * k - t * 7 * k
                    xx = sx + math.sin((t + j * 0.2) * 6.0) * 3.5 * k
                    a = int(80 * (1 - t) + 20)
                    d.ellipse([xx - 2.5 * k, yy - 6 * k, xx + 2.5 * k, yy + 2 * k],
                              fill=(255, 255, 255, a))
    def _draw_ground_shadow(self, canvas: Image.Image, k: float, y_offset: float) -> None:
        layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        cx = W * k / 2
        cy = y_offset + (H - 6) * k
        d.ellipse([cx - 62 * k, cy - 9 * k, cx + 62 * k, cy + 9 * k],
                  fill=(224, 219, 250, 92))
        layer = layer.filter(ImageFilter.GaussianBlur(max(1, 2.5 * k)))
        canvas.alpha_composite(layer)

    def _draw_bubbles(self, canvas: Image.Image, count: int, k: float,
                      y_offset: float) -> None:
        if count <= 0:
            return
        d = ImageDraw.Draw(canvas)
        now = time.time()
        for idx in range(count):
            t = (now / BUBBLE_CYCLE + idx / max(1, count)) % 1.0
            x = (212 + math.sin(t * 7 + idx) * 11 + t * 8) * k
            y = y_offset + (BUBBLE_START_Y - t * BUBBLE_TRAVEL) * k
            r = (3.0 + t * 5.5) * k
            a = int(140 * (1 - t) + 30)
            d.ellipse([x - r, y - r, x + r, y + r], fill=(196, 238, 255, a),
                      outline=(255, 255, 255, min(230, a + 50)), width=max(1, int(2 * k / 2)))
            d.ellipse([x - r * 0.42, y - r * 0.42, x - r * 0.02, y - r * 0.02],
                      fill=(255, 255, 255, min(240, a + 80)))

    def _render_pose(self, pose: Pose, facing: int) -> Bitmap:
        k = SS * self.scale
        cw, ch = max(2, int(W * k)), max(2, int(H * k))
        canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        sprite = self._sprite(pose.sprite, facing)
        if abs(pose.squash) > 0.001:
            nh = max(1, int(sprite.height * (1 + pose.squash)))
            sprite = sprite.resize((sprite.width, nh), Image.LANCZOS)
        if abs(pose.angle) > 0.05:
            sprite = sprite.rotate(pose.angle, resample=Image.BICUBIC, expand=True)
        x = (cw - sprite.width) // 2
        y = ch - int(11 * k) - sprite.height + int(pose.bob * k)
        canvas.alpha_composite(sprite, (x, y))
        self._draw_effects(canvas, pose, k)
        img = canvas.resize((round(W * self.scale), round(H * self.scale)), Image.LANCZOS)
        return self._to_bitmap(img)

    @staticmethod
    def _to_bitmap(img: Image.Image) -> Bitmap:
        rgba = img.convert("RGBA")
        r, g, b, a = rgba.split()
        r = ImageChops.multiply(r, a)
        g = ImageChops.multiply(g, a)
        b = ImageChops.multiply(b, a)
        prem = Image.merge("RGBA", (r, g, b, a))
        return Bitmap(
            image=rgba,
            bgra=prem.tobytes("raw", "BGRA"),
            alpha=a.tobytes(),
            width=rgba.width,
            height=rgba.height,
        )

    # ------------------------------------------------------------- public API
    def frames(self, state: str, facing: int = -1) -> list[Bitmap]:
        state = state if state in STATE_FRAMES else "idle"
        use_facing = facing if state == "swim" else -1
        key = (state, use_facing, round(self.scale, 3))
        cached = self._frame_cache.get(key)
        if cached is not None:
            return cached
        n = STATE_FRAMES[state][0]
        def pose_at(index: int) -> Pose:
            pose = self._pose_for(state, index, n)
            if state == "swim":
                pose.sprite = "side_left" if use_facing < 0 else "side_right"
            return pose
        frames = [self._render_pose(pose_at(i), use_facing) for i in range(n)]
        self._frame_cache[key] = frames
        return frames

    def pet_bitmap(self, state: str, t: float, facing: int = -1) -> Bitmap:
        n, dur = STATE_FRAMES.get(state, STATE_FRAMES["idle"])
        idx = int(t / dur) % n
        return self.frames(state, facing)[idx]

    def set_bubble_scale(self, value: float) -> None:
        self.bubble_scale = max(0.3, min(2.0, float(value)))
        self._speech_cache.clear()

    def restart_action(self) -> None:
        """Force the next composed frame to start at frame 0 of the action."""
        self._action_key = None
        self._action_started = 0.0
        self._compose_key = None
        self._compose_bitmap = None

    def set_action_interval(self, seconds: float) -> None:
        self._action_interval = max(20.0, min(200.0, float(seconds)))
        self.actions.IDLE_SECONDS = (self._action_interval
                                     if self._auto_action_enabled else 1e9)

    def set_auto_action(self, enabled: bool) -> None:
        """设计稿「自动动作」：关闭后只保留默认原地哈欠，不再自动播放额外动作。"""
        self._auto_action_enabled = bool(enabled)
        self.actions.IDLE_SECONDS = (self._action_interval
                                     if self._auto_action_enabled else 1e9)

    def set_show_bubbles(self, enabled: bool) -> None:
        self.show_bubbles = bool(enabled)
        self._compose_bitmap = None

    def set_action_ranges(self, categories) -> None:
        self.actions.set_action_ranges(categories)

    def speech(self, text: str) -> Bitmap | None:
        text = (text or "").strip()
        if not text:
            return None
        key = (text, round(self.bubble_scale, 2))
        cached = self._speech_cache.get(key)
        if cached is not None:
            return cached
        img = self._render_speech(text)
        bitmap = self._to_bitmap(img.resize((round(W * self.scale), round(BUBBLE_H * self.scale)), Image.LANCZOS))
        if len(self._speech_cache) > 12:
            self._speech_cache.clear()
        self._speech_cache[key] = bitmap
        return bitmap

    def _wrap(self, text: str, f: ImageFont.FreeTypeFont, max_w: float) -> list[str]:
        lines: list[str] = []
        for raw in text.split("\n"):
            cur = ""
            for ch in raw:
                if f.getlength(cur + ch) <= max_w or not cur:
                    cur += ch
                else:
                    lines.append(cur)
                    cur = ch
            if cur:
                lines.append(cur)
        return lines[:4]

    def _render_speech(self, text: str) -> Image.Image:
        """Design pet bubble (pet-bubble.html / desktop.html).

        White card + 2px primary border + 20px radius, a centred down tail
        that keeps the outline, and centred dark-blue copy (theme token).  ``bubble_scale``
        still scales every metric; the wrap/line logic is unchanged.
        """
        cw, ch = W * SS, BUBBLE_H * SS
        bs = self.bubble_scale
        f = font(max(6, round(14 * bs * SS)))
        max_text_w = max(70 * SS, min((W - 28) * SS, (BUBBLE_LIMIT - 44) * bs * SS))
        lines = self._wrap(text, f, max_text_w)[:4]
        line_h = 23 * bs * SS
        pad_x = 20 * bs * SS
        pad_y = 15 * bs * SS
        text_w = max([f.getlength(l) for l in lines] or [40])
        bw = min((W - 16) * SS, BUBBLE_LIMIT * bs * SS,
                 max(150 * bs * SS, text_w + pad_x * 2))
        bh = max(54 * bs * SS,
                 min(BUBBLE_H * SS - 24 * SS,
                     len(lines) * line_h + pad_y * 2))
        bx = (cw - bw) / 2
        tail_h = 13 * bs * SS
        tail_half = 14.14 * bs * SS
        base_y = BUBBLE_H * SS - tail_h - 5 * SS
        by = base_y - bh
        cx = cw / 2
        radius = 20 * bs * SS
        border = _rgba(_LIGHT.PET_BUBBLE_BORDER)
        fill = _rgba(_LIGHT.PET_BUBBLE)
        edge_w = max(1, round(2 * bs * SS))

        shadow = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        sd = ImageDraw.Draw(shadow)
        shade = (8, 24, 52, 110)
        offset = 6 * SS
        sd.rounded_rectangle([bx, by + offset, bx + bw, by + bh + offset],
                             radius=radius, fill=shade)
        sd.polygon([(cx - tail_half, by + bh + offset),
                    (cx + tail_half, by + bh + offset),
                    (cx, by + bh + tail_h + offset)],
                   fill=shade)
        shadow = shadow.filter(
            ImageFilter.GaussianBlur(max(2, round(7 * bs * SS))))

        img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        img.alpha_composite(shadow)
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([bx, by, bx + bw, by + bh], radius=radius,
                            fill=fill, outline=border, width=edge_w)
        # Design inset ring: inset 0 0 0 2px rgba(196,232,255,.78).
        inset = max(2.0, 4.5 * bs * SS)
        d.rounded_rectangle(
            [bx + inset, by + inset, bx + bw - inset, by + bh - inset],
            radius=max(2.0, radius - inset),
            outline=_rgba(_LIGHT.ACCENT_SOFT, 210),
            width=max(1, round(1.6 * bs * SS)))
        # Tail: white diamond masks the card border, then only the two lower
        # edges are stroked so the outline stays continuous.
        d.polygon([(cx - tail_half, by + bh), (cx + tail_half, by + bh),
                   (cx, by + bh + tail_h), (cx, by + bh - tail_h)], fill=fill)
        d.line([(cx - tail_half, by + bh), (cx, by + bh + tail_h),
                (cx + tail_half, by + bh)], fill=border, width=edge_w,
               joint="curve")
        text_fill = _rgba(_LIGHT.PET_BUBBLE_TEXT)
        y = by + max(0, (bh - len(lines) * line_h) / 2 + 1 * SS * bs)
        for line in lines:
            lw = f.getlength(line)
            d.text(((cw - lw) / 2, y), line, font=f, fill=text_fill)
            y += line_h
        return img

    def compose(self, state: str, t: float, speech_text: str | None = None,
                facing: int | None = None, meme: Image.Image | None = None,
                meme_key: tuple = (), draw_speech: bool = True) -> Bitmap:
        self._last_base_state = state
        render_state = state
        # Static sprite fallback was removed: the current PC look is the
        # action-frame artwork.  If a role has no clip, use the idle clip.
        action = (self.actions.action_for(render_state, t)
                  or self.actions.action_for("idle", t))
        if action:
            key = (render_state, action)
            if key != self._action_key:
                self._action_key = key
                self._action_started = t
            action_t = max(0.0, t - self._action_started)
        else:
            action_t = 0.0
        n, dur = STATE_FRAMES.get(render_state, STATE_FRAMES["idle"])
        idx = int(t / dur) % n
        pose = self._pose_for(render_state, idx, n)
        tick = int(time.time() * 12)
        key = (render_state, action, int(action_t * 12), speech_text, tick,
               meme_key, bool(draw_speech))
        if key == self._compose_key and self._compose_bitmap is not None:
            return self._compose_bitmap
        self.last_speech_rect = None
        w, h = self.size
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        pet_img = None
        if action:
            pet_img = self.actions.frame(action, action_t, W, H, self.scale)
        if pet_img is not None:
            if state != "drag":
                self._draw_ground_shadow(img, self.scale, TOP_H * self.scale)
            img.alpha_composite(pet_img, (0, round(TOP_H * self.scale)))
            # Videos already contain their own character motion. Only draw
            # procedural accents that are not baked into the chosen clip.
            pose.bubbles = 0
            if state == "eat":
                pose.food = 0
            self._draw_effects(img, pose, self.scale)
        else:
            # Last-resort fallback: use the current avatar, never SysAtlas/静态.
            fallback = self.avatar()
            target_h = max(2, round((H - 60) * self.scale))
            target_w = max(2, round(fallback.width * target_h / fallback.height))
            fallback = fallback.resize((target_w, target_h), Image.LANCZOS)
            self._draw_ground_shadow(img, self.scale, TOP_H * self.scale)
            x = (w - target_w) // 2
            y = round(TOP_H * self.scale) + round((H - 60) * self.scale) - target_h
            img.alpha_composite(fallback, (x, y))
        if speech_text and self.show_bubbles:
            sp = self.speech(speech_text)
            if sp is not None:
                # 气泡尾巴对齐宠物可见头顶，而不是透明画布边界。宠物素材顶部
                # 有约 50–80 逻辑像素的透明留白；按素材边界放气泡会留下一条
                # 很宽的空白（设计稿里尾巴几乎贴着头顶）。
                pet_origin = round(TOP_H * self.scale)
                visible_top = pet_origin
                if pet_img is not None:
                    try:
                        alpha = pet_img.getchannel("A")
                        bbox = alpha.getbbox()
                        if bbox:
                            visible_top = pet_origin + int(bbox[1])
                    except Exception:
                        pass
                gap = max(1, round(3 * self.scale))
                # speech 位图最底 1px 是尾巴尖；把尾巴尖放到可见头顶上方 gap 处。
                speech_y = max(0, visible_top - gap - sp.height + 1)
                self.last_speech_rect = (0, int(speech_y),
                                         int(sp.width), int(sp.height))
                if draw_speech:
                    img.alpha_composite(sp.image, (0, speech_y))
        if meme is not None:
            self._paste_meme(img, meme)
        bitmap = self._to_bitmap(img)
        self._compose_key = key
        self._compose_bitmap = bitmap
        return bitmap

    def _paste_meme(self, img: Image.Image, meme: Image.Image) -> None:
        """Draw a head-area sticker: scale to fit, never crop."""
        try:
            top = round(TOP_H * self.scale)
            frame = meme
            if abs(self.scale - 1.0) > 0.01:
                frame = frame.resize(
                    (max(1, round(meme.width * self.scale)),
                     max(1, round(meme.height * self.scale))), Image.LANCZOS)
            if frame.width > top or frame.height > top:
                ratio = min(top / frame.width, top / frame.height)
                frame = frame.resize(
                    (max(1, round(frame.width * ratio)),
                     max(1, round(frame.height * ratio))), Image.LANCZOS)
            x = (img.width - frame.width) // 2
            y = max(0, (top - frame.height) // 2)
            img.alpha_composite(frame, (x, y))
        except Exception:
            pass

    def prewarm(self, states: tuple[str, ...] = ("idle", "happy", "eat")) -> None:
        for s in states:
            self.frames(s)

    # ------------------------------------------------------------------ icon
    def avatar(self) -> Image.Image:
        if self._avatar is not None:
            return self._avatar
        path = system_atlas_dir() / "全图标库" / "PC" / "avatar.png"
        if path.exists():
            self._avatar = Image.open(path).convert("RGBA").resize((256, 256), Image.LANCZOS)
        else:
            self._avatar = self.icon()
        return self._avatar

    def icon(self) -> Image.Image:
        if self._icon is not None:
            return self._icon
        path = system_atlas_dir() / "全图标库" / "图标" / "icon.png"
        img = Image.open(path).convert("RGBA")
        self._icon = img.resize((256, 256), Image.LANCZOS)
        return self._icon

    def save_icon(self, path: Path) -> None:
        icon = self.icon()
        path.parent.mkdir(parents=True, exist_ok=True)
        icon.save(path, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48),
                                             (64, 64), (128, 128), (256, 256)])
