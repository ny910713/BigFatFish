"""Local ComfyUI text-to-image bridge for BigFatFish.

The service is intentionally started by the user before the pet, just like
CosyVoice2.  Nothing here starts or stops ComfyUI; callers only use it when
``online()`` is true.
"""
from __future__ import annotations

import json
import os
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from .paths import cache_root, meme_dir

# Source checkout keeps psutil in vendor/pylibs; frozen builds bundle it.
_VENDOR = Path(__file__).resolve().parents[1] / "vendor" / "pylibs"
if _VENDOR.is_dir():
    import sys as _sys
    if str(_VENDOR) not in _sys.path:
        _sys.path.insert(0, str(_VENDOR))

BASE_URL = "http://127.0.0.1:8188"
OFFLINE_MESSAGE = "大肥鱼未启动ComfyUI服务，暂时无法完成你的请求。"
CHECKPOINT = "animagine-xl-4.0.safetensors"
LORA = "dafeiyu_v24.safetensors"
NEGATIVE = ("lowres, bad anatomy, bad hands, text, error, missing fingers, "
            "extra digit, watermark, signature, blurry")
EMOTIONS = ("开心", "难过", "生气", "害羞", "惊讶", "困倦", "好奇", "其他")
EMOTION_WORDS = {
    "开心": ("开心", "高兴", "快乐", "笑", "兴奋", "愉快"),
    "难过": ("难过", "伤心", "哭", "委屈", "失落"),
    "生气": ("生气", "愤怒", "恼火", "不爽", "气鼓鼓"),
    "害羞": ("害羞", "脸红", "不好意思", "腼腆"),
    "惊讶": ("惊讶", "震惊", "吃惊", "意外"),
    "困倦": ("困", "困倦", "睡", "疲惫", "打哈欠"),
    "好奇": ("好奇", "疑问", "疑惑", "探头"),
}
EMOTION_PROMPT = {
    "开心": "smile, happy, closed eyes, joyful, sparkling",
    "难过": "sad, crying, teary eyes, downcast",
    "生气": "angry, pouting, puffed cheeks, furrowed brows",
    "害羞": "shy, blushing, nervous smile, looking away",
    "惊讶": "surprised, wide eyes, open mouth",
    "困倦": "sleepy, half-closed eyes, yawning",
    "好奇": "curious, tilted head, sparkling eyes",
    "其他": "neutral expression, calm",
}


class ComfyUIError(RuntimeError):
    pass


@dataclass
class ImageRequest:
    mode: str          # "sticker" or "image"
    emotion: str
    prompt: str
    detail: str


PORT = 8188
_HOME_ENV_VARS = ("BLUEFISH_COMFYUI_HOME", "COMFYUI_HOME")


def find_comfyui_home() -> Path | None:
    """Locate the portable ComfyUI deployment (embedded python + main.py)."""
    candidates: list[Path] = []
    for name in _HOME_ENV_VARS:
        override = str(os.environ.get(name, "") or "").strip()
        if override:
            candidates.append(Path(override))
    try:
        from .paths import BASE_DIR
        candidates.extend([
            BASE_DIR.parent.parent / "PetProgram" / "ComfyUI-LoRA",
            BASE_DIR.parent / "ComfyUI-LoRA",
            BASE_DIR / "runtime" / "comfyui",
        ])
    except Exception:
        pass
    candidates.append(Path(r"E:\Program\PetProgram\ComfyUI-LoRA"))
    for candidate in candidates:
        try:
            if candidate.is_dir():
                return candidate
        except OSError:
            continue
    return candidates[0] if candidates else None


def comfyui_python(home: Path | None = None) -> Path | None:
    home = home or find_comfyui_home()
    if home is None:
        return None
    for relative in (("python_embeded", "python.exe"),
                     (".venv", "Scripts", "python.exe"),
                     ("venv", "Scripts", "python.exe")):
        candidate = home.joinpath(*relative)
        if candidate.is_file():
            return candidate
    return None


def comfyui_main_script(home: Path | None = None) -> Path | None:
    home = home or find_comfyui_home()
    if home is None:
        return None
    for relative in (("ComfyUI", "main.py"), ("main.py",)):
        candidate = home.joinpath(*relative)
        if candidate.is_file():
            return candidate
    return None


def installed(home: Path | None = None) -> bool:
    """True when the embedded runtime and ComfyUI sources are both present."""
    home = home or find_comfyui_home()
    return home is not None and comfyui_python(home) is not None \
        and comfyui_main_script(home) is not None


def deploy_hint() -> str:
    """Text shown when the ComfyUI deployment is missing (manual install)."""
    return ("未检测到 ComfyUI：请把 ComfyUI-LoRA（含 python_embeded 与 ComfyUI 目录）"
            "放到程序旁的 PetProgram 目录，或参考 README-ComfyUI.md 手动部署；"
            "部署完成后点「部署」重新检测。")




def stop_server() -> bool:
    """Stop a ComfyUI instance listening on this app's port, if present.

    Only processes whose command line or working directory contains ComfyUI
    are touched, so an unrelated service on port 8188 is never killed.
    """
    try:
        import psutil
    except Exception:
        return False
    try:
        connections = psutil.net_connections(kind="tcp")
    except Exception:
        return False
    pid = 0
    for conn in connections:
        try:
            if conn.status == psutil.CONN_LISTEN and conn.laddr and conn.laddr.port == 8188:
                pid = int(conn.pid or 0)
                break
        except Exception:
            continue
    if pid <= 0:
        return False
    try:
        proc = psutil.Process(pid)
        cmd = " ".join(proc.cmdline()).lower()
        cwd = ""
        try:
            cwd = str(proc.cwd()).lower()
        except Exception:
            pass
        if "comfyui" not in cmd and "comfyui" not in cwd:
            return False
        for child in proc.children(recursive=True):
            try:
                child.terminate()
            except Exception:
                pass
        proc.terminate()
        try:
            proc.wait(timeout=6)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        return True
    except Exception:
        return False

def online(timeout: float = 2.0) -> bool:
    try:
        with urllib.request.urlopen(BASE_URL + "/system_stats", timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def _get_json(path: str, timeout: float = 10.0):
    with urllib.request.urlopen(BASE_URL + path, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _post_json(path: str, payload: dict, timeout: float = 30.0):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        BASE_URL + path, data=data,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        raise ComfyUIError(f"ComfyUI HTTP {exc.code}: {body[:300]}") from exc


def online_text() -> str:
    try:
        stats = _get_json("/system_stats", timeout=2.0)
        devices = stats.get("devices") or []
        name = devices[0].get("name", "") if devices else ""
        return f"ComfyUI 已就绪{(' · ' + name) if name else ''}"
    except Exception as exc:
        return f"ComfyUI 未启动：{exc}"


def _workflow(prompt: str, use_lora: bool, seed: int,
              prefix: str, width: int, height: int) -> dict:
    nodes = {
        "1": {"class_type": "CheckpointLoaderSimple",
              "inputs": {"ckpt_name": CHECKPOINT}},
        "3": {"class_type": "CLIPTextEncode",
              "inputs": {"clip": ["1", 1], "text": prompt}},
        "4": {"class_type": "CLIPTextEncode",
              "inputs": {"clip": ["1", 1], "text": NEGATIVE}},
        "5": {"class_type": "EmptyLatentImage",
              "inputs": {"width": width, "height": height, "batch_size": 1}},
        "6": {"class_type": "KSampler",
              "inputs": {"model": ["1", 0], "positive": ["3", 0],
                         "negative": ["4", 0], "latent_image": ["5", 0],
                         "seed": seed, "steps": 20, "cfg": 5.5,
                         "sampler_name": "euler_ancestral",
                         "scheduler": "normal", "denoise": 1.0}},
        "7": {"class_type": "VAEDecode",
              "inputs": {"samples": ["6", 0], "vae": ["1", 2]}},
        "8": {"class_type": "SaveImage",
              "inputs": {"images": ["7", 0], "filename_prefix": prefix}},
    }
    if use_lora:
        nodes["2"] = {"class_type": "LoraLoader",
                      "inputs": {"model": ["1", 0], "clip": ["1", 1],
                                 "lora_name": LORA,
                                 "strength_model": 0.85,
                                 "strength_clip": 0.85}}
        nodes["3"]["inputs"]["clip"] = ["2", 1]
        nodes["4"]["inputs"]["clip"] = ["2", 1]
        nodes["6"]["inputs"]["model"] = ["2", 0]
    return nodes


def _wait_for_image(prompt_id: str, timeout: float = 240.0) -> dict:
    deadline = time.time() + timeout
    last_error = ""
    while time.time() < deadline:
        try:
            history = _get_json("/history/" + urllib.parse.quote(prompt_id), timeout=15)
        except Exception as exc:
            last_error = str(exc)
            time.sleep(1.0)
            continue
        entry = history.get(prompt_id)
        if entry:
            status = entry.get("status") or {}
            if status.get("status_str") == "error":
                messages = status.get("messages") or []
                raise ComfyUIError(str(messages)[:500])
            outputs = entry.get("outputs") or {}
            for node_output in outputs.values():
                images = node_output.get("images") or []
                if images:
                    return images[0]
            if status.get("completed"):
                raise ComfyUIError("ComfyUI 没有返回图片")
        time.sleep(0.5)
    raise ComfyUIError(last_error or "ComfyUI 生成超时")


def _download(image: dict) -> bytes:
    query = urllib.parse.urlencode({
        "filename": image.get("filename", ""),
        "subfolder": image.get("subfolder", ""),
        "type": image.get("type", "output"),
    })
    with urllib.request.urlopen(BASE_URL + "/view?" + query, timeout=60) as r:
        return r.read()


def _generate(prompt: str, use_lora: bool, prefix: str,
              width: int = 832, height: int = 832) -> bytes:
    if not online():
        raise ComfyUIError(OFFLINE_MESSAGE)
    seed = random.randint(0, 2_147_483_647)
    workflow = _workflow(prompt, use_lora, seed, prefix, width, height)
    result = _post_json("/prompt", {
        "prompt": workflow,
        "client_id": "bigfatfish-" + uuid.uuid4().hex,
    })
    prompt_id = result.get("prompt_id")
    if not prompt_id:
        raise ComfyUIError(str(result)[:500])
    image = _wait_for_image(prompt_id)
    return _download(image)


def detect_emotion(text: str, default: str = "其他") -> str:
    for emotion, words in EMOTION_WORDS.items():
        if any(word in text for word in words):
            return emotion
    return default if default in EMOTIONS else "其他"


def parse_request(text: str, current_emotion: str = "其他") -> ImageRequest | None:
    raw = str(text or "").strip()
    if not raw:
        return None
    explicit = bool(re.match(r"^/(?:生图|画图|表情包)\b", raw))
    body = re.sub(r"^/(?:生图|画图|表情包)\s*", "", raw).strip()
    sticker_noun = bool(re.search(r"表情包|表情图|贴图|表情", body))
    image_noun = bool(re.search(r"图片|图像|插画|壁纸|照片|画作|图", body))
    make = bool(re.search(r"生成|画|绘制|做|来|发|整|需要|换个|换一", body))
    # Explicit leading generation requests from phone chat.  Keep this tied to
    # the beginning of the sentence: merely mentioning “我画了一张图” in a
    # normal conversation must not invoke the image generator.
    leading_make = bool(re.match(
        r"^(?:(?:大肥鱼|鲸鲸)[，,：:\s]+)?"
        r"(?:(?:请|麻烦|可以|能不能|能|我想要|我要)\s*)?"
        r"(?:(?:帮我|帮忙|给我|替我)\s*)?"
        r"(?:画|绘制|生成|做|来|发|整)(?:一张|一幅|一个|一只|张|幅|个)",
        raw))

    if explicit and re.match(r"^/(?:表情包)\b", raw):
        mode = "sticker"
    elif sticker_noun and (make or leading_make):
        mode = "sticker"
    elif explicit:
        mode = "image"
    elif leading_make and not sticker_noun:
        mode = "image"
    elif image_noun and make:
        mode = "image"
    else:
        return None

    emotion = detect_emotion(body, current_emotion if mode == "sticker" else "其他")
    detail = body
    detail = re.sub(r"^(?:请|帮我|帮忙|给我|麻烦|可以|能|能不能|我想要|我要)+", "", detail)
    detail = re.sub(r"(?:生成|绘制|画|做|来|发|整|需要|换个|换一)+", " ", detail)
    detail = re.sub(r"(?:一张|一个|一幅|图片|图像|插画|壁纸|照片|画作|表情包|表情图|贴图|表情)", " ", detail)
    for word in EMOTION_WORDS.get(emotion, ()):
        detail = detail.replace(word, " ")
    detail = re.sub(r"\s+", " ", detail).strip(" ，。,.!！?？")
    if mode == "sticker":
        base = ("(1 dafeiyu:1.2), solo, single character, one girl, full body, centered, sticker, chibi, big head, short body, "
                "(solid royal blue hair:1.5), long wavy hair, ahoge, "
                f"{EMOTION_PROMPT.get(emotion, EMOTION_PROMPT['其他'])}, "
                "blue eyes, pale pinkish skin, blue whale fin ear ornaments, "
                "navy maid dress, (white apron:1.2), white maid headdress, "
                "large dark blue whale tail, blue tail fin, pure white background")
        if detail:
            base += ", " + detail
        return ImageRequest("sticker", emotion, base, detail)
    prompt = detail or "anime illustration, detailed, high quality"
    use_lora = bool(re.search(r"大肥鱼|鲸鲸|dafeiyu", prompt, re.I))
    return ImageRequest("image", "其他", prompt, prompt)


def _next_sticker_path(emotion: str) -> Path:
    folder = meme_dir() / (emotion if emotion in EMOTIONS else "其他")
    folder.mkdir(parents=True, exist_ok=True)
    today = date.today().isoformat()
    pattern = re.compile(rf"^{re.escape(today)}-{re.escape(emotion)}-(\d+)\.")
    highest = 0
    for path in folder.iterdir():
        if not path.is_file():
            continue
        match = pattern.match(path.name)
        if match:
            highest = max(highest, int(match.group(1)))
    return folder / f"{today}-{emotion}-{highest + 1:02d}.png"


def generate_sticker(emotion: str, detail: str = "") -> Path:
    emotion = emotion if emotion in EMOTIONS else "其他"
    request = ImageRequest("sticker", emotion, "", detail)
    base = ("(1 dafeiyu:1.2), solo, single character, one girl, full body, centered, sticker, chibi, big head, short body, "
            "(solid royal blue hair:1.5), long wavy hair, ahoge, "
            f"{EMOTION_PROMPT.get(emotion, EMOTION_PROMPT['其他'])}, "
            "blue eyes, pale pinkish skin, blue whale fin ear ornaments, "
            "navy maid dress, (white apron:1.2), white maid headdress, "
            "large dark blue whale tail, blue tail fin, pure white background")
    if detail:
        base += ", " + detail
    data = _generate(base, use_lora=True, prefix="bff_sticker")
    target = _next_sticker_path(emotion)
    tmp = target.with_suffix(".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, target)
    return target


def generate_image(prompt: str, use_lora: bool | None = None) -> Path:
    prompt = str(prompt or "").strip()
    if not prompt:
        raise ComfyUIError("缺少生图提示词")
    if use_lora is None:
        use_lora = bool(re.search(r"大肥鱼|鲸鲸|dafeiyu", prompt, re.I))
    data = _generate(prompt, use_lora=use_lora, prefix="bff_image")
    folder = cache_root() / "comfyui"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{datetime.now().strftime('%Y-%m-%d-%H%M%S')}.png"
    tmp = target.with_suffix(".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, target)
    return target
