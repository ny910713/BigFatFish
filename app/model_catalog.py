"""Local catalog of real GGUF models and their download files."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from .paths import data_dir, project_root


def _catalog_candidates() -> list[Path]:
    return [
        project_root() / "models" / "model_catalog.json",
        data_dir() / "models" / "model_catalog.json",
    ]


@lru_cache(maxsize=1)
def load_catalog() -> dict:
    for path in _catalog_candidates():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(raw, dict) and isinstance(raw.get("groups"), list):
            return raw
    return {"groups": []}


def groups() -> list[dict]:
    found = load_catalog().get("groups", [])
    return [g for g in found if isinstance(g, dict)]


def iter_models():
    for group in groups():
        for model in group.get("models", []) or []:
            if isinstance(model, dict) and model.get("id"):
                yield group, model


def find_models(ids) -> list[tuple[dict, dict]]:
    wanted = {str(value) for value in (ids or [])}
    return [(g, m) for g, m in iter_models() if str(m.get("id")) in wanted]


def _safe_folder_name(name) -> str:
    text = re.sub(r'[<>:"/\\|?*]+', "_", str(name or "模型"))
    text = text.strip(" .")
    return text or "模型"


def _is_vision_model(model: dict) -> bool:
    return (str(model.get("group") or "") == "vision"
            or str(model.get("folder") or "") == "视觉模型")


def model_directory(model: dict) -> Path:
    """Visual models live in one named folder per model; text models stay flat."""
    folder = str(model.get("folder") or "文案模型")
    root = data_dir() / "models" / folder
    if not _is_vision_model(model):
        return root
    name = model.get("name") or model.get("id") or "模型"
    return root / _safe_folder_name(name)


def model_file_path(model: dict, file_entry: dict) -> Path:
    return model_directory(model) / str(file_entry.get("name") or "")


def legacy_model_file_path(model: dict, file_entry: dict) -> Path:
    """Old flat layout used before visual models got their own folders."""
    folder = str(model.get("folder") or "文案模型")
    return data_dir() / "models" / folder / str(file_entry.get("name") or "")


def _migrate_legacy_files(model: dict, entries: list[dict]) -> None:
    if not _is_vision_model(model):
        return
    for entry in entries:
        target = model_file_path(model, entry)
        legacy = legacy_model_file_path(model, entry)
        if target.is_file() or not legacy.is_file():
            continue
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            legacy.replace(target)
        except OSError:
            continue


def _valid_size(path: Path, entry: dict) -> bool:
    try:
        expected = int(entry.get("bytes") or 0)
        return expected > 0 and path.is_file() and path.stat().st_size == expected
    except (OSError, TypeError, ValueError):
        return False


def model_downloaded(model: dict) -> bool:
    files = [f for f in (model.get("files") or []) if isinstance(f, dict)]
    if not files:
        return False
    _migrate_legacy_files(model, files)
    for entry in files:
        path = model_file_path(model, entry)
        if _valid_size(path, entry):
            continue
        if _is_vision_model(model) and _valid_size(
                legacy_model_file_path(model, entry), entry):
            continue
        return False
    return True


def model_state(model: dict, downloading_ids=()) -> str:
    if str(model.get("id")) in {str(value) for value in (downloading_ids or ())}:
        return "downloading"
    return "downloaded" if model_downloaded(model) else "missing"
