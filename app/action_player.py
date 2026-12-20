"""A+ frame player for the user-editable action tree.

Expected layout::

    action/
      <category>/
        <action-id>/
          0000.png
          0001.png
          action.json   (optional)

Existing clips live under the eight standard categories. New category and
action directories are discovered automatically; no source edit is required.
"""
from __future__ import annotations

import json
import random
import threading
from pathlib import Path

from PIL import Image


class ActionFrames:
    """Loads action PNG sequences lazily and composites them on the pet canvas.

    Only the current frame is read from disk; frames seen once are cached.
    At most two clips remain in the active cache; the next planned idle/range
    action is decoded in one temporary background slot so the animation thread
    does not stall on its first frame.
    """

    IDLE_SECONDS = 10.0
    IDLE_ACTIONS = (
        "原地漂浮踏步",
        "原地小憩沉眠",
    )
    IDLE_BLINK_ACTION = "哈欠连天"
    # No separate hold clip: the first frame of the blink sheet is the
    # neutral gap pose. This keeps one source asset for both functions.
    IDLE_HOLD_ACTION = "哈欠连天#hold"
    BLINK_INTERVAL_SECONDS = 7.0
    STATE_ACTIONS = {
        "eat": "吃-白饭",
        "drink": "喝水",
        "drag": "拖拽悬空反馈",
        "pet_wave": "点击回应-元气挥手",
        "pet_shy": "点击回应-害羞惊讶",
        "pet_angry": "点击回应-傲娇生气",
        "start": "启动-蓝鲸现世",
        "exit": "退出-女仆屈膝礼仪",
        "happy": "开心跃动",
        "game_lose": "玩游戏气急败坏",
        "talk": "聊天-悠闲哼歌",
        "reminder": "定时提醒-轻快记录",
    }
    STATE_ROLES = {
        "rest": "idle",
        "swim": "idle",
        "eat": "eat",
        "drink": "drink",
        "drag": "drag",
    }

    def __init__(self, directories: Path | tuple[Path, ...] | list[Path]) -> None:
        if isinstance(directories, Path):
            directories = (directories,)
        self.directories = tuple(Path(p) for p in directories)
        # The action-range checkboxes belong to the user-editable action/
        # tree. Renderer passes (system, user, memes); using the last entry
        # here used to point at the meme directory, so every checked category
        # produced an empty playlist and the selection appeared to do nothing.
        self.user_action_dir = (
            self.directories[1] if len(self.directories) > 1
            else (self.directories[0] if self.directories else None)
        )
        self.meta: dict[str, dict] = {}
        self._paths: dict[str, Path] = {}
        self._sheets: dict[str, dict] = {}
        self._roles: dict[str, list[str]] = {}
        self._idle: list[str] = []
        self._idle_current: str | None = None
        self._idle_last: str | None = None
        self._idle_phase = ""
        self._idle_phase_until = 0.0
        self._idle_gap_end = 0.0
        self._idle_next_blink = 0.0
        self._idle_blink_until = 0.0
        self._idle_blink_pending = False
        self._idle_planned: str | None = None
        self._range_categories: set[str] = set()
        self._range_playlist: list[str] = []
        self._clips: dict[tuple[str, float], dict] = {}
        self._order: list[tuple[str, float]] = []
        self._bbox_cache: dict[str, tuple[int, int, int, int] | None] = {}
        self._prefetch_lock = threading.Lock()
        self._prefetch: dict | None = None
        self._prefetch_token = 0
        self._prefetch_thread: threading.Thread | None = None
        self._prefetch_failed: tuple | None = None
        for directory in self.directories:
            self._load_manifest(directory)
        for directory in self.directories:
            self._scan(directory)
        self._plan_next_idle()

    def _load_manifest(self, directory: Path) -> None:
        path = directory / "actions.json"
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for key, value in raw.items():
                    if not isinstance(value, dict):
                        continue
                    self.meta.setdefault(str(key), {}).update(value)
        except Exception:
            pass

    @staticmethod
    def _int_field(info: dict, *names: str, default: int = 0) -> int:
        for name in names:
            if name in info:
                try:
                    return int(info[name])
                except Exception:
                    pass
        return default

    def _register(self, action_id: str, path: Path, info: dict,
                  category: str, count: int) -> None:
        if action_id in self._paths:
            return
        info.setdefault("fps", 12)
        info.setdefault("loop", True)
        info["category"] = category
        info["count"] = count
        info["frames"] = count
        self.meta[action_id] = info
        self._paths[action_id] = path
        role = info.get("role", "idle")
        roles = role if isinstance(role, list) else [role]
        for item in roles:
            key = str(item).strip()
            if key:
                self._roles.setdefault(key, []).append(action_id)
                if key == "idle":
                    self._idle.append(action_id)

    def _scan(self, directory: Path) -> None:
        if not directory.is_dir():
            return
        for category in sorted(directory.iterdir(), key=lambda p: p.name):
            if not category.is_dir():
                continue
            # New mode: <category>/<action>.webp + <action>.json
            for sheet in sorted(category.glob("*.webp"), key=lambda p: p.name):
                json_path = sheet.with_suffix(".json")
                if not json_path.is_file():
                    continue
                info: dict = {}
                info.update(self.meta.get(sheet.stem, {}))
                try:
                    local = json.loads(json_path.read_text(encoding="utf-8-sig"))
                    if isinstance(local, dict):
                        info.update(local)
                except Exception:
                    continue
                frame_count = self._int_field(info, "FrameCount", "frame_count", "count")
                if frame_count <= 0:
                    continue
                action_id = str(info.get("id") or sheet.stem)
                info["format"] = "webp"
                info["fps"] = self._int_field(info, "SampleFps", "fps", default=12)
                info.setdefault("loop", True)
                sheet_info = {
                    "path": sheet,
                    "json": json_path,
                    "frame_w": self._int_field(info, "FrameWidth", "frame_width"),
                    "frame_h": self._int_field(info, "FrameHeight", "frame_height"),
                    "columns": self._int_field(info, "Columns", "columns", default=8),
                    "count": frame_count,
                    "fps": info["fps"],
                }
                self._sheets[action_id] = sheet_info
                self._register(action_id, sheet, info, category.name, frame_count)
                if action_id == self.IDLE_BLINK_ACTION and self.IDLE_HOLD_ACTION not in self._paths:
                    hold_info = dict(info)
                    hold_info["id"] = self.IDLE_HOLD_ACTION
                    hold_info["count"] = 1
                    hold_info["loop"] = True
                    self.meta[self.IDLE_HOLD_ACTION] = hold_info
                    self._paths[self.IDLE_HOLD_ACTION] = sheet
                    hold_sheet = dict(sheet_info)
                    hold_sheet["count"] = 1
                    self._sheets[self.IDLE_HOLD_ACTION] = hold_sheet
            # Legacy mode: <category>/<action>/0000.png ...
            for folder in sorted(category.iterdir(), key=lambda p: p.name):
                if not folder.is_dir():
                    continue
                files = sorted(folder.glob("*.png"))
                if not files:
                    continue
                info: dict = {}
                info.update(self.meta.get(folder.name, {}))
                action_json = folder / "action.json"
                if action_json.is_file():
                    try:
                        local = json.loads(action_json.read_text(encoding="utf-8"))
                        if isinstance(local, dict):
                            info.update(local)
                    except Exception:
                        pass
                action_id = str(info.get("id") or folder.name)
                info["format"] = "png"
                self._register(action_id, folder, info, category.name, len(files))

    def has(self, action: str) -> bool:
        path = self._paths.get(action)
        return path is not None and (path.is_file() or path.is_dir())

    def duration(self, action: str) -> float:
        """Duration of one full clip in seconds."""
        return float(self._action_duration(action))

    def _action_duration(self, action: str) -> float:
        info = self.meta.get(action, {})
        try:
            fps = max(1.0, float(info.get("fps", 12)))
            count = int(info.get("count", info.get("frames", 1)))
            if count <= 0:
                count = len(list(self._paths[action].glob("*.png")))
            return max(0.2, count / fps)
        except Exception:
            return 10.0

    def set_action_ranges(self, categories: list[str] | tuple[str, ...] | set[str]) -> None:
        new = {str(item) for item in (categories or ()) if str(item).strip()}
        if new == self._range_categories:
            return
        self._range_categories = new
        self._range_playlist = []
        self._clear_prefetch()
        self._idle_planned = None
        if not new:
            self._plan_next_idle()
            return
        # Any changed selection starts a fresh shuffled table containing every
        # action from every selected folder exactly once.
        self._rebuild_range_playlist()

    def _range_actions(self, category: str) -> list[str]:
        out: list[str] = []
        user_root = self.user_action_dir
        try:
            user_root = user_root.resolve() if user_root else None
        except Exception:
            user_root = None
        for action, info in self.meta.items():
            if action == self.IDLE_HOLD_ACTION:
                continue
            if str(info.get("category", "")) != category:
                continue
            if not self.has(action):
                continue
            # Range selection belongs to the user's action/ tree, not the
            # built-in SysAtlas fallback actions.
            if user_root is not None:
                try:
                    if not Path(self._paths[action]).resolve().is_relative_to(user_root):
                        continue
                except Exception:
                    pass
            if action not in out:
                out.append(action)
        # Some user actions intentionally share an id with a built-in SysAtlas
        # fallback. They were skipped by the duplicate guard in _scan, but still
        # belong to the selected folder, so include the shared id here.
        if user_root is not None:
            folder = user_root / category
            try:
                for sheet in sorted(folder.glob("*.webp"), key=lambda p: p.name):
                    action_id = sheet.stem
                    sidecar = sheet.with_suffix(".json")
                    if sidecar.is_file():
                        try:
                            info = json.loads(sidecar.read_text(encoding="utf-8-sig"))
                            action_id = str(info.get("id") or action_id)
                        except Exception:
                            pass
                    if self.has(action_id) and action_id not in out:
                        out.append(action_id)
                for folder_action in sorted(folder.iterdir(), key=lambda p: p.name):
                    if folder_action.is_dir() and list(folder_action.glob("*.png")):
                        if self.has(folder_action.name) and folder_action.name not in out:
                            out.append(folder_action.name)
            except OSError:
                pass
        return out

    def _collect_range_actions(self) -> list[str]:
        actions: list[str] = []
        for category in sorted(self._range_categories):
            actions.extend(self._range_actions(category))
        # One action id must occur at most once in a generated table.
        return list(dict.fromkeys(actions))

    def _rebuild_range_playlist(self) -> None:
        actions = self._collect_range_actions()
        random.shuffle(actions)
        # A completed table may not hand its last action to the next table as
        # its first action.  Swapping two entries keeps the table unique.
        if len(actions) > 1 and self._idle_last and actions[0] == self._idle_last:
            swap = random.randrange(1, len(actions))
            actions[0], actions[swap] = actions[swap], actions[0]
        self._range_playlist = actions

    def _next_range_action(self) -> str | None:
        if not self._range_categories:
            return None
        if not self._range_playlist:
            self._rebuild_range_playlist()
        while self._range_playlist:
            action = self._range_playlist.pop(0)
            if self.has(action):
                return action
        return None

    def _idle_candidates(self) -> list[str]:
        candidates = [action for action in self.IDLE_ACTIONS if self.has(action)]
        if not candidates:
            candidates = list(self._idle)
        return candidates

    def _plan_next_idle(self, candidates: list[str] | None = None) -> str | None:
        candidates = list(candidates) if candidates is not None else self._idle_candidates()
        if not candidates:
            self._idle_planned = None
            return None
        pool = [action for action in candidates if action != self._idle_last] or candidates
        self._idle_planned = random.choice(pool)
        return self._idle_planned

    def _choose_idle(self, t: float) -> str | None:
        if self._range_categories:
            choice = self._next_range_action()
            if choice:
                self._idle_current = choice
                self._idle_last = choice
                self._idle_phase = "play"
                self._idle_phase_until = t + self._action_duration(choice)
                if self._idle_next_blink <= 0.0:
                    self._idle_next_blink = t + self.BLINK_INTERVAL_SECONDS
                return choice
        candidates = self._idle_candidates()
        if not candidates:
            return None
        pool = [action for action in candidates if action != self._idle_last] or candidates
        choice = self._idle_planned
        if not choice or choice not in candidates or choice == self._idle_last:
            choice = random.choice(pool)
        self._idle_current = choice
        self._idle_last = choice
        self._idle_phase = "play"
        self._idle_phase_until = t + self._action_duration(choice)
        self._plan_next_idle(candidates)
        if self._idle_next_blink <= 0.0:
            self._idle_next_blink = t + self.BLINK_INTERVAL_SECONDS
        return choice

    def _idle_for(self, t: float, fixed: bool = False) -> str | None:
        if fixed:
            return self._idle_current or self._choose_idle(t)
        if not self._idle_phase:
            self._choose_idle(t)
        if self._idle_phase == "play":
            if t < self._idle_phase_until:
                # Never interrupt an idle action. Blink due during it is queued
                # and played immediately after the action ends.
                if t >= self._idle_next_blink:
                    self._idle_blink_pending = True
                return self._idle_current
            # Action has finished; wait IDLE_SECONDS before the next action.
            self._idle_phase = "gap"
            self._idle_gap_end = self._idle_phase_until + max(1.0, float(self.IDLE_SECONDS))
            self._idle_blink_until = 0.0
        if self._idle_phase == "gap":
            # Blink has priority when it and the next idle action become due
            # together; an active blink always completes first.
            # The built-in yawn lasts 10s, longer than the old 7s trigger
            # interval. Let it finish, then rest at least one interval/pose
            # duration; never retrigger and extend the same yawn forever.
            if t < self._idle_blink_until:
                return self.IDLE_BLINK_ACTION
            if t >= self._idle_gap_end:
                return self._choose_idle(t)
            if self._idle_blink_pending or t >= self._idle_next_blink:
                self._idle_blink_pending = False
                blink_duration = self._action_duration(self.IDLE_BLINK_ACTION) or 0.0
                self._idle_blink_until = t + blink_duration if blink_duration > 0.0 else 0.0
                self._idle_next_blink = (
                    t + blink_duration
                    + max(self.BLINK_INTERVAL_SECONDS, blink_duration)
                )
                if blink_duration > 0.0:
                    return self.IDLE_BLINK_ACTION
            return self.IDLE_HOLD_ACTION
        return self._idle_current

    def action_for(self, state: str, t: float) -> str | None:
        if state not in ("idle", "rest"):
            # Eat / click / drag / reminder / happy / talk interrupt blinking.
            self._idle_blink_until = 0.0
            self._idle_blink_pending = False
        if state.startswith("preview::"):
            preview = state.split("::", 1)[1]
            return preview if self.has(preview) else None
        if state == "idle":
            return self._idle_for(t)
        explicit = self.STATE_ACTIONS.get(state)
        if explicit and self.has(explicit):
            return explicit
        role = self.STATE_ROLES.get(state)
        if role is None:
            return None
        if role == "idle":
            return self._idle_for(t, fixed=True)
        candidates = self._roles.get(role, [])
        for action in candidates:
            if self.has(action):
                return action
        return None

    def frame(self, action: str, t: float, width: int, height: int,
              scale: float, bottom_pad: int = 11) -> Image.Image | None:
        info = self.meta.get(action)
        if not info or not self.has(action):
            return None
        key = (action, round(scale, 3))
        full_key = (action, round(scale, 3), int(width), int(height),
                    int(bottom_pad))
        clip = self._clips.get(key)
        if clip is None:
            prefetched = None
            with self._prefetch_lock:
                entry = self._prefetch
                if entry and entry.get("key") == full_key:
                    prefetched = entry.get("clip")
                    self._prefetch = None
            clip = prefetched
            if clip is None:
                clip = self._new_clip(action, info, width, height, scale,
                                      bottom_pad)
            if clip is None:
                return None
            self._clips[key] = clip
            self._order.append(key)
            while len(self._order) > 2:
                old = self._order.pop(0)
                if old != key:
                    self._clips.pop(old, None)
        count = clip["count"]
        if count <= 0:
            return None
        fps = max(1, int(info.get("fps", 12)))
        index = int(t * fps)
        if info.get("loop", True):
            index %= count
        else:
            index = min(index, count - 1)
        frame = clip["frames"].get(index)
        if frame is None:
            if clip.get("sheet") is not None:
                frame = self._render_sheet_frame(clip, index)
            else:
                if index >= len(clip["files"]):
                    return None
                frame = self._render_frame(clip, clip["files"][index])
            if frame is not None:
                clip["frames"][index] = frame
            # Once every frame of a packed sheet is cached, the huge source
            # sheet is no longer needed.  Dropping it releases 100-300 MB while
            # keeping the decoded frames hot for loops and the next action's
            # background prefetch.
            if (clip.get("sheet") is not None and count > 0
                    and len(clip["frames"]) >= count):
                clip["sheet"] = None
        self._maybe_prefetch_next(width, height, scale, bottom_pad)
        return frame

    # ------------------------------------------------------------ prefetching
    def _clear_prefetch(self) -> None:
        with self._prefetch_lock:
            self._prefetch_token += 1
            self._prefetch = None
            self._prefetch_failed = None

    def _maybe_prefetch_next(self, width: int, height: int,
                             scale: float, bottom_pad: int) -> None:
        """Prepare the next range action away from the animation thread.

        The large 5120px action sheets take hundreds of milliseconds to decode
        and scan.  Decoding the next action while the current one is playing
        removes that synchronous stall from the idle transition.  Only the
        next range action is prepared, so memory grows by at most one sheet.
        """
        if self._range_categories:
            if not self._range_playlist:
                return
            action = self._range_playlist[0]
        else:
            if not self._idle_planned:
                self._plan_next_idle()
            action = self._idle_planned
            if not action:
                return
        info = self.meta.get(action)
        if not info or not self.has(action):
            return
        key = (action, round(scale, 3))
        if key in self._clips:
            return
        full_key = (action, round(scale, 3), int(width), int(height),
                    int(bottom_pad))
        thread = self._prefetch_thread
        if thread is not None and thread.is_alive():
            return
        with self._prefetch_lock:
            if self._prefetch_failed == full_key:
                return
            entry = self._prefetch
            if entry is not None and entry.get("key") == full_key:
                return
            if entry is not None:
                self._prefetch = None
                self._prefetch_token += 1
            token = self._prefetch_token + 1
            self._prefetch_token = token
            self._prefetch = None

        def work() -> None:
            try:
                clip = self._new_clip(action, info, int(width), int(height),
                                      scale, int(bottom_pad))
            except Exception:
                clip = None
            with self._prefetch_lock:
                if token != self._prefetch_token:
                    return
                if clip is None:
                    self._prefetch_failed = full_key
                    return
                self._prefetch = {"key": full_key, "clip": clip}

        try:
            thread = threading.Thread(target=work, name="bf-action-prefetch",
                                      daemon=True)
            self._prefetch_thread = thread
            thread.start()
        except Exception:
            self._prefetch_thread = None

    def _new_clip(self, action: str, info: dict, width: int, height: int,
                  scale: float, bottom_pad: int) -> dict | None:
        source = self._paths.get(action)
        if source is None:
            return None
        if source.is_file() and source.suffix.lower() == ".webp":
            sheet_info = self._sheets.get(action)
            if not sheet_info:
                return None
            try:
                with Image.open(sheet_info["path"]) as source_image:
                    sheet = source_image.convert("RGBA")
            except Exception:
                return None
            fw = sheet_info["frame_w"] or max(1, sheet.width // max(1, sheet_info["columns"]))
            fh = sheet_info["frame_h"] or max(1, sheet.height)
            cols = max(1, sheet_info["columns"])
            count = min(sheet_info["count"], sheet_info["count"])
            bbox = self._clip_bbox_sheet(action, sheet, fw, fh, cols, count)
            return {
                "sheet": sheet,
                "bbox": bbox,
                "frame_w": fw,
                "frame_h": fh,
                "columns": cols,
                "count": count,
                "width": width,
                "height": height,
                "scale": scale,
                "bottom_pad": bottom_pad,
                "canvas_w": max(2, round(width * scale)),
                "canvas_h": max(2, round(height * scale)),
                "target_h": max(2, round((height - 60) * scale)),
                "max_w": max(2, round(width * 0.94 * scale)),
                "frames": {},
            }
        files = sorted(source.glob("*.png"))
        try:
            count = min(len(files), int(info.get("count", len(files))))
        except Exception:
            count = len(files)
        files = files[:count]
        if not files:
            return None
        bbox = self._clip_bbox(action, files)
        return {
            "files": files,
            "bbox": bbox,
            "count": count,
            "width": width,
            "height": height,
            "scale": scale,
            "bottom_pad": bottom_pad,
            "canvas_w": max(2, round(width * scale)),
            "canvas_h": max(2, round(height * scale)),
            "target_h": max(2, round((height - 60) * scale)),
            "max_w": max(2, round(width * 0.94 * scale)),
            "frames": {},
        }

    def _clip_bbox_sheet(self, action: str, sheet: Image.Image,
                         fw: int, fh: int, columns: int,
                         count: int) -> tuple[int, int, int, int] | None:
        if action in self._bbox_cache:
            return self._bbox_cache[action]
        left = top = 1 << 30
        right = bottom = 0
        for index in range(count):
            col, row = index % columns, index // columns
            box = (col * fw, row * fh, (col + 1) * fw, (row + 1) * fh)
            try:
                cell = sheet.crop(box)
                alpha = cell.getchannel("A")
                mask = alpha.point(lambda value: 255 if value > 8 else 0)
                content = mask.getbbox()
            except Exception:
                continue
            if content:
                left = min(left, content[0])
                top = min(top, content[1])
                right = max(right, content[2])
                bottom = max(bottom, content[3])
        bbox = (left, top, right, bottom) if right > left and bottom > top else None
        self._bbox_cache[action] = bbox
        return bbox

    @staticmethod
    def _composite_frame(clip: dict, src: Image.Image) -> Image.Image | None:
        canvas_w, canvas_h = clip["canvas_w"], clip["canvas_h"]
        bbox = clip.get("bbox")
        ref_w, ref_h = src.width, src.height
        if bbox:
            ref_w, ref_h = bbox[2] - bbox[0], bbox[3] - bbox[1]
            try:
                src = src.crop(bbox)
            except Exception:
                ref_w, ref_h = src.width, src.height
        if ref_w <= 0 or ref_h <= 0:
            return None
        # Every action is normalized by visible height only. The old width
        # cap shrank wide actions (startup / shy) and caused visible size jumps
        # when switching actions. Clip excess horizontal motion instead, so the
        # character height always matches the configured PC pet height.
        factor = clip["target_h"] / ref_h
        nw = max(1, round(ref_w * factor))
        nh = max(1, round(ref_h * factor))
        src = src.resize((nw, nh), Image.LANCZOS)
        if nw > canvas_w:
            cut = (nw - canvas_w) // 2
            src = src.crop((cut, 0, cut + canvas_w, nh))
            nw = src.width
        canvas = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
        x = (canvas_w - nw) // 2
        y = canvas_h - round(clip["bottom_pad"] * clip["scale"]) - nh
        canvas.alpha_composite(src, (x, y))
        return canvas

    @staticmethod
    def _render_sheet_frame(clip: dict, index: int) -> Image.Image | None:
        sheet = clip.get("sheet")
        if sheet is None:
            return None
        fw, fh = clip["frame_w"], clip["frame_h"]
        cols = clip["columns"]
        col, row = index % cols, index // cols
        try:
            src = sheet.crop((col * fw, row * fh, (col + 1) * fw, (row + 1) * fh))
        except Exception:
            return None
        return ActionFrames._composite_frame(clip, src)

    def _clip_bbox(self, action: str, files: list[Path]) -> tuple[int, int, int, int] | None:
        if action in self._bbox_cache:
            return self._bbox_cache[action]
        left = top = 1 << 30
        right = bottom = 0
        for path in files:
            try:
                with Image.open(path) as source:
                    alpha = source.convert("RGBA").getchannel("A")
                    mask = alpha.point(lambda value: 255 if value > 8 else 0)
                    box = mask.getbbox()
            except Exception:
                continue
            if box:
                left = min(left, box[0])
                top = min(top, box[1])
                right = max(right, box[2])
                bottom = max(bottom, box[3])
        bbox = (left, top, right, bottom) if right > left and bottom > top else None
        self._bbox_cache[action] = bbox
        return bbox

    @staticmethod
    def _render_frame(clip: dict, path: Path) -> Image.Image | None:
        try:
            src = Image.open(path).convert("RGBA")
        except Exception:
            return None
        return ActionFrames._composite_frame(clip, src)
