"""Path helpers for Blue Fish Pet."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

APP_NAME = "大肥鱼"
APP_TITLE = "大肥鱼 · 蓝发鱼娘"
APP_ID = "BlueFishPet"
APP_VERSION = "2.0.10"
DEVELOPER = "炒麵南瓜粥"

FROZEN = bool(getattr(sys, "frozen", False))

if FROZEN:
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parents[1]

_DATA_DIR: Path | None = None


def _writable(p: Path) -> bool:
    try:
        p.mkdir(parents=True, exist_ok=True)
        probe = p / ".write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def data_dir() -> Path:
    """Portable data root: keep config/history/models beside the program.

    The application folder wins when it is writable.  A read-only install
    (for example Program Files) still falls back to the roaming profile so
    the pet can start, but normal portable copies keep everything together.
    """
    global _DATA_DIR
    if _DATA_DIR is not None:
        return _DATA_DIR
    candidates: list[Path] = []
    override = os.environ.get("BLUEFISH_DATA_DIR")
    if override:
        candidates.append(Path(override))
    candidates.append(BASE_DIR)
    roaming = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    candidates.extend([
        Path(roaming) / APP_ID,
        Path(local) / APP_ID,
    ])
    try:
        candidates.append(Path(tempfile.gettempdir()) / APP_ID)
    except Exception:
        pass
    for p in candidates:
        if _writable(p):
            _DATA_DIR = p
            return p
    # Last resort: the application folder, which must exist even when the
    # process starts from C:\Windows\System32 at logon.
    _DATA_DIR = BASE_DIR / ".data"
    try:
        _DATA_DIR.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return _DATA_DIR


def json_dir() -> Path:
    """User JSON state lives in <data>/data, separate from executables."""
    path = data_dir() / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


V2_CACHE_DIR = Path(r"E:\Program\PetProgram\Cache")


def cache_root() -> Path:
    """Shared v2.0 cache root (screenshot study, icons, hardware, …).

    The 2.0 cache is deliberately kept beside the program folder instead of
    inside it.  ``BLUEFISH_CACHE_DIR`` remains available as an explicit
    override for tests and advanced users.
    """
    override = str(os.environ.get("BLUEFISH_CACHE_DIR", "") or "").strip()
    candidates: list[Path] = []
    if override:
        candidates.append(Path(override))
    else:
        candidates.append(V2_CACHE_DIR)
    # Last-resort fallback only if the shared cache directory cannot be
    # created (for example when the program is copied to a read-only drive).
    candidates.append(data_dir() / "cache")
    for path in candidates:
        try:
            path.mkdir(parents=True, exist_ok=True)
            return path
        except OSError:
            continue
    return data_dir() / "cache"


def study_dir() -> Path:
    """Screenshot-learning cache; lives in this program's cache folder."""
    path = cache_root() / "study"
    path.mkdir(parents=True, exist_ok=True)
    return path


def llama_runtime_root() -> Path:
    """Look for a bundled runtime next to the app, else use app data."""
    candidates = [BASE_DIR / "runtime" / "llama-cpp"]
    if FROZEN:
        candidates.insert(0, Path(sys.executable).resolve().parent / "runtime" / "llama-cpp")
    for c in candidates:
        if (c / "current.txt").exists():
            return c
    p = data_dir() / "runtime" / "llama-cpp"
    p.mkdir(parents=True, exist_ok=True)
    return p


def piper_runtime_dir() -> Path:
    """Locate the bundled Piper Plus runtime and voices."""
    override = os.environ.get("BLUEFISH_PIPER_DIR")
    if override:
        return Path(override)
    candidates = [BASE_DIR / "runtime" / "piper"]
    if FROZEN:
        candidates.insert(0, Path(sys.executable).resolve().parent / "runtime" / "piper")
    for candidate in candidates:
        if (candidate / "piper.exe").is_file():
            return candidate
    return candidates[0]


def piper_voice_path(voice_id: str) -> Path:
    names = {
        "huayan-medium": "zh_CN-huayan-medium",
    }
    stem = names.get(str(voice_id), "zh_CN-huayan-medium")
    return piper_runtime_dir() / "voices" / f"{stem}.onnx"


def cosyvoice_home() -> Path:
    r"""CosyVoice2 的独立运行目录（源码、权重、venv）。

    默认落点是 PetProgram\CosyVoice2TTS（与本程序并列），不随主程序打包：
    模型和 torch 动辄数 GB，真正的服务由 tools/cosyvoice_server.py 拉起。
    """
    override = os.environ.get("BLUEFISH_COSYVOICE_HOME") or os.environ.get("BLUEFISH_COSYVOICE_DIR")
    if override:
        return Path(override)
    candidates = [
        BASE_DIR.parent.parent / "PetProgram" / "CosyVoice2TTS",
        BASE_DIR.parent / "CosyVoice2TTS",
    ]
    if FROZEN:
        candidates.insert(0, Path(sys.executable).resolve().parent.parent / "PetProgram" / "CosyVoice2TTS")
        candidates.insert(1, Path(sys.executable).resolve().parent.parent / "CosyVoice2TTS")
    candidates.append(BASE_DIR / "runtime" / "cosyvoice")
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0]


def cosyvoice_server_script() -> Path:
    """随源码分发的 CosyVoice 服务启动脚本。"""
    candidates = [BASE_DIR / "tools" / "cosyvoice_server.py"]
    if FROZEN:
        candidates.insert(0, _exe_dir() / "tools" / "cosyvoice_server.py")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return candidates[0]


def melotts_home() -> Path:
    r"""MeloTTS 的独立运行目录（源码、模型缓存、venv）。

    默认落点是 PetProgram\MeloTTS（与本程序并列），不随主程序打包：
    模型首次下载与 torch 都落在该目录，真正的服务由 tools/melotts_server.py
    拉起。可用 BLUEFISH_MELOTTS_HOME / BLUEFISH_MELOTTS_DIR 覆盖。
    """
    override = os.environ.get("BLUEFISH_MELOTTS_HOME") or os.environ.get("BLUEFISH_MELOTTS_DIR")
    if override:
        return Path(override)
    candidates = [
        BASE_DIR.parent.parent / "PetProgram" / "MeloTTS",
        BASE_DIR.parent / "MeloTTS",
    ]
    if FROZEN:
        candidates.insert(0, Path(sys.executable).resolve().parent.parent / "PetProgram" / "MeloTTS")
        candidates.insert(1, Path(sys.executable).resolve().parent.parent / "MeloTTS")
    candidates.append(BASE_DIR / "runtime" / "melotts")
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0]


def melotts_server_script() -> Path:
    """随源码分发的 MeloTTS 服务启动脚本。"""
    candidates = [BASE_DIR / "tools" / "melotts_server.py"]
    if FROZEN:
        candidates.insert(0, _exe_dir() / "tools" / "melotts_server.py")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return candidates[0]


def _exe_dir() -> Path:
    return Path(sys.executable).resolve().parent


def _portable_root() -> Path | None:
    """The folder itself when it is a copied, self-contained package."""
    if not FROZEN:
        return None
    base = _exe_dir()
    if (base / "SysAtlas").is_dir() or (base / "action").is_dir():
        return base
    return None


def action_dir() -> Path:
    """Locate the user-editable extension action tree."""
    override = os.environ.get("BLUEFISH_ACTION_DIR")
    if override:
        return Path(override)
    portable = _portable_root()
    if portable is not None and (portable / "action").is_dir():
        return portable / "action"
    if FROZEN:
        project = _exe_dir().parent.parent / "action"
    else:
        project = BASE_DIR / "action"
    if project.is_dir():
        return project
    beside = BASE_DIR / "action"
    if beside.is_dir():
        return beside
    return project


def system_atlas_dir() -> Path:
    """Locate the program-owned SysAtlas resource tree."""
    override = os.environ.get("BLUEFISH_SYSATLAS_DIR")
    if override:
        return Path(override)
    portable = _portable_root()
    if portable is not None and (portable / "SysAtlas").is_dir():
        return portable / "SysAtlas"
    if FROZEN:
        project = _exe_dir().parent.parent / "SysAtlas"
    else:
        project = BASE_DIR / "SysAtlas"
    if project.is_dir():
        return project
    beside = BASE_DIR / "SysAtlas"
    if beside.is_dir():
        return beside
    return project


def project_root() -> Path:
    """The folder containing SysAtlas/action/chat (package root when frozen)."""
    portable = _portable_root()
    if portable is not None:
        return portable
    if FROZEN:
        return _exe_dir().parent.parent
    return BASE_DIR


def system_action_dir() -> Path:
    return system_atlas_dir() / "默认动作"


def meme_dir() -> Path:
    """Head-area sticker folders (SysAtlas/表情图/<emotion>)."""
    return system_atlas_dir() / "表情图"


def system_static_dir() -> Path:
    return system_atlas_dir() / "静态"


def icon_path() -> Path:
    return system_atlas_dir() / "全图标库" / "图标" / "pet.ico"


def tray_icon_image_path() -> Path:
    """512px PNG artwork for the floating bottom-right tray button."""
    return system_atlas_dir() / "全图标库" / "图标" / "icon.png"


def avatar_path() -> Path:
    """Canonical pet avatar used by every visible avatar/icon slot."""
    return system_atlas_dir() / "全图标库" / "PC" / "avatar.png"


def chat_dir() -> Path:
    """Local per-session chat transcripts in <project>/chat."""
    override = os.environ.get("BLUEFISH_CHAT_DIR")
    if override:
        path = Path(override)
        path.mkdir(parents=True, exist_ok=True)
        return path
    if FROZEN:
        project = project_root() / "chat"
    else:
        project = BASE_DIR / "chat"
    try:
        project.mkdir(parents=True, exist_ok=True)
        return project
    except OSError:
        beside = BASE_DIR / "chat"
        beside.mkdir(parents=True, exist_ok=True)
        return beside


def log_dir() -> Path:
    """Runtime logs belong to this program, never to an older installation."""
    override = str(os.environ.get("BLUEFISH_LOG_DIR", "") or "").strip()
    candidates: list[Path] = []
    if override:
        candidates.append(Path(override))
    candidates.append(BASE_DIR / "logs")
    candidates.append(data_dir() / "logs")
    for path in candidates:
        try:
            path.mkdir(parents=True, exist_ok=True)
            return path
        except OSError:
            continue
    return data_dir() / "logs"


def ensure_dirs() -> None:
    log_dir()
