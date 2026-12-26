#!/usr/bin/env python3
"""Package the Android APK with a selected subset of action-range folders.

The full generated action library is kept in
``android/app/src/main/assets/pet_actions``.  At packaging time this tool
stages a filtered copy of that library into a temporary asset directory and
builds the APK against the staged directory, so the full library on disk is
never modified.

GUI usage:
    python tools/android_packager.py --gui

CLI usage:
    python tools/android_packager.py --list
    python tools/android_packager.py --ranges "吃喝,表演"
    python tools/android_packager.py --all
    python tools/android_packager.py --none

Only action-range folders listed in the generated package are selectable.
The built APK contains only the selected ranges' action files (plus the
always-required core actions); the WebView and native overlay both rebuild
their range UI/playlist from the packaged manifest.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence

from audit_android_copy import audit_apk_archive

ROOT = Path(__file__).resolve().parents[1]
ANDROID_DIR = ROOT / "android"
APP_ASSETS_DIR = ANDROID_DIR / "app" / "src" / "main" / "assets"
PET_ACTIONS_DIR = APP_ASSETS_DIR / "pet_actions"
PET_MANIFEST = PET_ACTIONS_DIR / "manifest.json"
WEB_PET_ACTIONS_JS = ANDROID_DIR / "app" / "src" / "main" / "web" / "pet-actions.js"
VERSION_FILE = ANDROID_DIR / "VERSION.json"
ASSET_BUILD_SCRIPT = ROOT / "tools" / "build_android_assets.py"
APK_BUILD_SCRIPT = ROOT / "tools" / "build_android.ps1"
LOCK_FILE = ANDROID_DIR / ".android_packager.lock"
STAGE_PREFIX = ".pack_stage_"
CORE_STATE_KEYS = (
    "start", "exit", "eat", "drink", "drag", "pet_wave", "pet_shy", "pet_angry",
)
SOURCE_ENCODING = "utf-8-sig"


class PackagingError(RuntimeError):
    """A user-facing packaging failure."""


@dataclass
class RangeInfo:
    name: str
    action_ids: list[str]

    @property
    def count(self) -> int:
        return len(self.action_ids)


@dataclass
class PackagePlan:
    all_ranges: list[str]
    selected_ranges: list[str]
    full_manifest: dict
    manifest: dict
    base_action_ids: set[str]
    required_action_ids: set[str]
    included_action_ids: set[str]
    payload_files: list[str]

    @property
    def included_count(self) -> int:
        return len(self.included_action_ids)

    @property
    def required_count(self) -> int:
        return len(self.required_action_ids)


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding=SOURCE_ENCODING))
    except FileNotFoundError:
        raise PackagingError("找不到动作库文件：%s" % path)
    except (OSError, ValueError) as exc:
        raise PackagingError("无法读取动作库文件 %s：%s" % (path, exc))
    if not isinstance(data, dict):
        raise PackagingError("动作库文件不是 JSON 对象：%s" % path)
    return data


def read_pet_actions_js(path: Path) -> dict | None:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    marker = text.find("window.BF_PET_ACTIONS")
    if marker < 0:
        return None
    start = text.find("{", marker)
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(text[start:end + 1])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def read_version_name() -> str:
    version = _read_json(VERSION_FILE)
    name = str(version.get("versionName") or "").strip()
    if not name:
        raise PackagingError("android/VERSION.json 缺少 versionName")
    return name


def _action_file(action_id: str, actions: dict, assets_dir: Path) -> Path | None:
    item = actions.get(action_id)
    if not isinstance(item, dict):
        return None
    name = item.get("file")
    if not isinstance(name, str) or not name:
        return None
    path = assets_dir / name
    return path if path.is_file() else None


def validate_full_manifest(manifest: dict, assets_dir: Path = PET_ACTIONS_DIR) -> list[RangeInfo]:
    """Validate the full library and return its action range folders."""
    if not isinstance(manifest, dict):
        raise PackagingError("完整动作库 manifest 格式错误")
    actions = manifest.get("actions")
    ranges = manifest.get("ranges")
    states = manifest.get("states")
    idle = manifest.get("idle")
    blink = manifest.get("blink")
    hold = manifest.get("hold")
    if not isinstance(actions, dict) or not actions:
        raise PackagingError("完整动作库没有动作")
    if not isinstance(ranges, dict):
        raise PackagingError("完整动作库缺少 ranges")
    if not isinstance(states, dict):
        raise PackagingError("完整动作库缺少 states")
    if not isinstance(idle, list) or not idle:
        raise PackagingError("完整动作库缺少 idle 基础动作")
    if not isinstance(blink, str) or not blink:
        raise PackagingError("完整动作库缺少 blink 基础动作")
    if not isinstance(hold, str) or not hold:
        raise PackagingError("完整动作库缺少 hold 文件")
    if not (assets_dir / hold).is_file():
        raise PackagingError("完整动作库缺少 hold 文件：%s" % (assets_dir / hold))

    missing_states = [key for key in CORE_STATE_KEYS if key not in states]
    if missing_states:
        raise PackagingError("完整动作库缺少核心状态：%s" % ", ".join(missing_states))

    for aid in states.values():
        if _action_file(str(aid), actions, assets_dir) is None:
            raise PackagingError("核心状态动作文件缺失：%s" % aid)
    for aid in idle:
        if _action_file(str(aid), actions, assets_dir) is None:
            raise PackagingError("基础 idle 动作文件缺失：%s" % aid)
    if _action_file(blink, actions, assets_dir) is None:
        raise PackagingError("基础 blink 动作文件缺失：%s" % blink)

    # Every action needed by a selectable range must be present.  This makes
    # a missing full-library file a clear packaging error instead of an APK
    # with holes.
    info: list[RangeInfo] = []
    for name, ids in ranges.items():
        if not isinstance(name, str) or not name:
            raise PackagingError("完整动作库包含空的动作范围名称")
        if not isinstance(ids, list) or not ids:
            raise PackagingError("完整动作库分类 %s 没有动作" % name)
        clean: list[str] = []
        for raw in ids:
            aid = str(raw or "")
            if not aid or _action_file(aid, actions, assets_dir) is None:
                raise PackagingError("动作范围 %s 包含缺失动作：%s" % (name, raw))
            if aid not in clean:
                clean.append(aid)
        if not clean:
            raise PackagingError("完整动作库分类 %s 没有有效动作" % name)
        info.append(RangeInfo(name=name, action_ids=clean))

    # Other full-library actions are not required to be enumerated here, but
    # the files referenced by the manifest must exist.
    for aid, definition in actions.items():
        if not isinstance(definition, dict) or not definition.get("file"):
            raise PackagingError("完整动作库动作 %s 缺少文件字段" % aid)
        if not (assets_dir / str(definition["file"])).is_file():
            raise PackagingError("完整动作库缺少动作文件：%s" % (assets_dir / str(definition["file"])))

    # A stale web wrapper does not block packaging (the packager writes a
    # matching wrapper for the selected subset), but it is useful to report.
    js_manifest = read_pet_actions_js(WEB_PET_ACTIONS_JS)
    if js_manifest is not None and js_manifest != manifest:
        print("WARN: 完整动作库 manifest.json 与 pet-actions.js 不一致；打包会使用 manifest.json", file=sys.stderr)
    return info


def selection_plan(manifest: dict, selected_names: Iterable[str]) -> PackagePlan:
    """Create a filtered manifest for exactly the selected range folders."""
    available = [
        name for name, ids in (manifest.get("ranges") or {}).items()
        if isinstance(name, str) and isinstance(ids, list) and ids
    ]
    requested = []
    seen = set()
    for raw in selected_names:
        name = str(raw or "")
        if name and name not in seen:
            requested.append(name)
            seen.add(name)
    unknown = [name for name in requested if name not in available]
    if unknown:
        raise PackagingError("未知动作范围：%s（可用：%s）" % (
            ", ".join(unknown), ", ".join(available) or "无"))
    selected = [name for name in available if name in seen]

    actions = manifest.get("actions") or {}
    ranges = manifest.get("ranges") or {}
    all_range_ids: set[str] = set()
    for ids in ranges.values():
        if isinstance(ids, list):
            all_range_ids.update(str(x) for x in ids)
    base_ids = {str(aid) for aid in actions} - all_range_ids
    states = manifest.get("states") or {}
    idle = [str(x) for x in (manifest.get("idle") or [])]
    blink = str(manifest.get("blink") or "")
    required_ids = set(base_ids)
    required_ids.update(str(x) for x in states.values())
    required_ids.update(idle)
    if blink:
        required_ids.add(blink)
    required_ids &= set(actions)
    if not required_ids:
        raise PackagingError("完整动作库缺少可打包的基础动作")

    selected_ids: set[str] = set()
    for name in selected:
        selected_ids.update(str(x) for x in ranges.get(name, []))
    included_ids = required_ids | selected_ids
    included_ids &= set(actions)

    filtered = copy.deepcopy(manifest)
    filtered["actions"] = {
        aid: copy.deepcopy(actions[aid])
        for aid in actions
        if str(aid) in included_ids
    }
    filtered["ranges"] = {
        name: [aid for aid in ranges[name] if str(aid) in included_ids]
        for name in selected
    }
    filtered["idle"] = [aid for aid in idle if aid in included_ids]
    filtered["blink"] = blink if blink in included_ids else ""
    filtered["states"] = {
        key: value for key, value in states.items()
        if str(value) in included_ids
    }
    hold = manifest.get("hold") or ""
    filtered["hold"] = hold if hold and (PET_ACTIONS_DIR / hold).is_file() else ""

    payload_files = [str(item.get("file")) for item in filtered["actions"].values() if item.get("file")]
    if filtered.get("hold"):
        payload_files.append(str(filtered["hold"]))
    payload_files = sorted(set(payload_files))
    return PackagePlan(
        all_ranges=available,
        selected_ranges=selected,
        full_manifest=manifest,
        manifest=filtered,
        base_action_ids=base_ids,
        required_action_ids=required_ids,
        included_action_ids=included_ids,
        payload_files=payload_files,
    )


def _link_or_copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def write_filtered_web_js(plan: PackagePlan, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    path.write_text(
        "/* Generated by tools/build_pet_actions.py. Do not edit by hand. */\n"
        "window.BF_PET_ACTIONS = " +
        json.dumps(plan.manifest, ensure_ascii=False, separators=(",", ":")) +
        ";\n",
        encoding="utf-8",
    )


def write_filtered_action_payload(plan: PackagePlan, out_dir: Path) -> list[str]:
    """Write the selected action webps + manifest into an empty directory."""
    out_dir.mkdir(parents=True, exist_ok=True)
    if not PET_ACTIONS_DIR.is_dir():
        raise PackagingError("完整动作库目录不存在：%s" % PET_ACTIONS_DIR)
    for item in plan.manifest["actions"].values():
        name = str(item.get("file") or "")
        src = PET_ACTIONS_DIR / name
        if not name or not src.is_file():
            raise PackagingError("要打包的动作文件缺失：%s" % src)
        _link_or_copy(src, out_dir / name)
    hold = plan.manifest.get("hold") or ""
    if hold:
        src = PET_ACTIONS_DIR / hold
        if not src.is_file():
            raise PackagingError("要打包的 hold 文件缺失：%s" % src)
        _link_or_copy(src, out_dir / hold)
    (out_dir / "manifest.json").write_text(
        json.dumps(plan.manifest, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    return sorted({
        str(item.get("file")) for item in plan.manifest["actions"].values()
        if item.get("file")
    } | ({str(hold)} if hold else set()))


def _mirror_asset_tree(source: Path, target: Path) -> None:
    if not source.is_dir():
        raise PackagingError("Android assets 目录不存在：%s" % source)
    if not (source / "www").is_dir():
        raise PackagingError("Android assets 中没有 www；请先运行 tools/build_android_assets.py")
    target.mkdir(parents=True, exist_ok=True)
    for current, dirnames, filenames in os.walk(source):
        current_path = Path(current)
        rel = current_path.relative_to(source)
        if rel == Path("."):
            dirnames[:] = [name for name in dirnames if name != "pet_actions"]
        dst_dir = target / rel
        if rel != Path("."):
            dst_dir.mkdir(parents=True, exist_ok=True)
        for filename in filenames:
            rel_file = rel / filename
            if rel_file.as_posix() == "www/pet-actions.js":
                continue
            _link_or_copy(current_path / filename, dst_dir / filename)


def make_stage(plan: PackagePlan, stage_root: Path) -> None:
    """Create the staged Android assets with a filtered action library."""
    _mirror_asset_tree(APP_ASSETS_DIR, stage_root)
    pet_dir = stage_root / "pet_actions"
    if pet_dir.exists():
        shutil.rmtree(pet_dir)
    pet_dir.mkdir(parents=True, exist_ok=True)
    write_filtered_action_payload(plan, pet_dir)
    write_filtered_web_js(plan, stage_root / "www" / "pet-actions.js")
    _verify_pet_assets_root(stage_root, plan)


def _verify_pet_assets_root(assets_root: Path, plan: PackagePlan) -> None:
    pet_dir = assets_root / "pet_actions"
    manifest_path = pet_dir / "manifest.json"
    if not manifest_path.is_file():
        raise PackagingError("暂存目录缺少 pet_actions/manifest.json")
    manifest = _read_json(manifest_path)
    if manifest != plan.manifest:
        raise PackagingError("暂存动作 manifest 与筛选计划不一致")
    js_path = assets_root / "www" / "pet-actions.js"
    js_manifest = read_pet_actions_js(js_path)
    if js_manifest != plan.manifest:
        raise PackagingError("暂存 pet-actions.js 与动作 manifest 不一致")
    actual_webp = {p.name for p in pet_dir.glob("*.webp")}
    expected_webp = {
        str(item.get("file")) for item in plan.manifest["actions"].values()
        if item.get("file")
    }
    hold = plan.manifest.get("hold") or ""
    if hold:
        expected_webp.add(str(hold))
    if actual_webp != expected_webp:
        missing = sorted(expected_webp - actual_webp)
        extra = sorted(actual_webp - expected_webp)
        raise PackagingError("暂存动作文件不一致：缺少=%s 多余=%s" % (missing[:6], extra[:6]))


def _run_command(
    command: Sequence[str],
    *,
    on_status: Callable[[str], None] | None = None,
    on_line: Callable[[str], None] | None = None,
) -> int:
    env = os.environ.copy()
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    try:
        proc = subprocess.Popen(
            list(command),
            cwd=str(ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
    except OSError as exc:
        raise PackagingError("无法启动命令 %s：%s" % (command[0], exc))
    tail: deque[str] = deque(maxlen=80)
    assert proc.stdout is not None
    for raw_line in proc.stdout:
        line = raw_line.rstrip("\r\n")
        tail.append(line)
        if on_line:
            try:
                on_line(line)
            except Exception:
                pass
    code = proc.wait()
    if code != 0:
        detail = "\n".join(tail)
        raise PackagingError("命令失败（退出码 %s）：%s\n%s" % (
            code, " ".join(str(x) for x in command), detail))
    return code


class _BuildLock:
    """A process-lifetime advisory lock so two builds cannot race."""

    def __init__(self, path: Path):
        self.path = path
        self._file = None
        self._flock = False

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            handle = open(self.path, "a+b")
        except OSError as exc:
            raise PackagingError("无法创建打包锁文件：%s" % exc)
        try:
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            try:
                import msvcrt  # type: ignore
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except ImportError:
                import fcntl  # type: ignore
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                self._flock = True
            self._file = handle
        except OSError as exc:
            handle.close()
            raise PackagingError("另一个打包任务正在运行，请先等待它结束。") from exc
        return self

    def __exit__(self, exc_type, exc, tb):
        if self._file is None:
            return False
        try:
            self._file.seek(0)
            try:
                import msvcrt  # type: ignore
                msvcrt.locking(self._file.fileno(), msvcrt.LK_UNLCK, 1)
            except (ImportError, OSError):
                if self._flock:
                    try:
                        import fcntl  # type: ignore
                        fcntl.flock(self._file.fileno(), fcntl.LOCK_UN)
                    except Exception:
                        pass
        finally:
            try:
                self._file.close()
            except Exception:
                pass
            self._file = None
        return False


def _remove_stale_stages() -> None:
    for item in ANDROID_DIR.glob(STAGE_PREFIX + "*"):
        if item.is_dir():
            try:
                shutil.rmtree(item, ignore_errors=True)
            except OSError:
                pass


def verify_built_apk(apk_path: Path, plan: PackagePlan, version_name: str) -> str:
    if not apk_path.is_file():
        raise PackagingError("打包结束但找不到 APK：%s" % apk_path)
    try:
        with zipfile.ZipFile(apk_path) as archive:
            names = set(archive.namelist())
            pet_manifest_name = "assets/pet_actions/manifest.json"
            web_js_name = "assets/www/pet-actions.js"
            if pet_manifest_name not in names:
                raise PackagingError("APK 中缺少动作库 manifest")
            if web_js_name not in names:
                raise PackagingError("APK 中缺少 www/pet-actions.js")
            embedded = json.loads(archive.read(pet_manifest_name).decode("utf-8"))
            if embedded != plan.manifest:
                raise PackagingError("APK 内动作 manifest 与筛选计划不一致")
            js_text = archive.read(web_js_name).decode("utf-8")
            marker = js_text.find("window.BF_PET_ACTIONS")
            if marker < 0:
                raise PackagingError("APK 内 pet-actions.js 格式错误")
            start = js_text.find("{", marker)
            end = js_text.rfind("}")
            js_manifest = json.loads(js_text[start:end + 1])
            if js_manifest != plan.manifest:
                raise PackagingError("APK 内 pet-actions.js 与动作 manifest 不一致")
            actual_webp = {
                n.split("/")[-1] for n in names
                if n.startswith("assets/pet_actions/") and n.lower().endswith(".webp")
            }
            expected_webp = {
                str(item.get("file")) for item in plan.manifest["actions"].values()
                if item.get("file")
            }
            hold = plan.manifest.get("hold") or ""
            if hold:
                expected_webp.add(str(hold))
            if actual_webp != expected_webp:
                missing = sorted(expected_webp - actual_webp)
                extra = sorted(actual_webp - expected_webp)
                raise PackagingError("APK 内动作文件不一致：缺少=%s 多余=%s" % (missing[:6], extra[:6]))
            if set(embedded.get("ranges", {})) != set(plan.selected_ranges):
                raise PackagingError("APK 内动作范围与选择不一致")
            # Mandatory copy gate: build_android_assets checks generated www,
            # then this second check runs on the bytes actually inside the APK
            # so a stale/injected duplicate cannot ship even if a caller used
            # an alternate build path.
            checked_copy, copy_failures = audit_apk_archive(archive)
            if copy_failures:
                preview = "；".join(copy_failures[:3])
                raise PackagingError(
                    "APK 文案重复审计失败（%d 项，检查 %d 单元）：%s"
                    % (len(copy_failures), checked_copy, preview)
                )
    except PackagingError:
        raise
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        raise PackagingError("校验 APK 失败：%s" % exc)

    digest = hashlib.sha256()
    with apk_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    digest = digest.hexdigest()
    build_info = apk_path.parent / "build-info.txt"
    if build_info.is_file():
        try:
            info_text = build_info.read_text(encoding="utf-8-sig")
            info_lower = info_text.lower()
            if ("sha256: %s" % digest).lower() not in info_lower:
                raise PackagingError("build-info.txt 中的 SHA-256 与 APK 不一致")
            if "versionName: %s" % version_name not in info_text:
                raise PackagingError("build-info.txt 版本与当前项目不一致")
        except OSError:
            pass
    return digest


def pack_apk(
    selected_names: Iterable[str],
    output_dir: Path,
    *,
    on_status: Callable[[str], None] | None = None,
    on_line: Callable[[str], None] | None = None,
) -> dict:
    """Validate, stage and build an APK with the requested action ranges."""
    start_time = time.time()
    manifest = _read_json(PET_MANIFEST)
    validate_full_manifest(manifest)
    plan = selection_plan(manifest, selected_names)
    version_name = read_version_name()
    output_dir = Path(output_dir).expanduser().resolve()
    if output_dir.exists() and not output_dir.is_dir():
        raise PackagingError("输出目录不是文件夹：%s" % output_dir)

    def status(text: str) -> None:
        if on_status:
            on_status(text)
        else:
            print(text, flush=True)

    def line(text: str) -> None:
        if on_line:
            on_line(text)
        else:
            print(text, flush=True)

    with _BuildLock(LOCK_FILE):
        _remove_stale_stages()
        status("检查完整动作库：%d 个始终保留的基础动作，%d 个可选动作范围" % (
            plan.required_count, len(plan.all_ranges)))
        status("准备网页和资源（tools/build_android_assets.py）...")
        _run_command(
            [sys.executable, str(ASSET_BUILD_SCRIPT)],
            on_status=status,
            on_line=line,
        )
        stage_root = Path(tempfile.mkdtemp(prefix=STAGE_PREFIX, dir=str(ANDROID_DIR)))
        try:
            status("暂存打包动作（%d 个动作 / %d 个范围）..." % (
                plan.included_count, len(plan.selected_ranges)))
            make_stage(plan, stage_root)
            status("构建 APK（使用暂存资源，约 1–3 分钟）...")
            _run_command(
                [
                    "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                    "-File", str(APK_BUILD_SCRIPT),
                    "-SkipAssets", "-AssetsDir", str(stage_root),
                    "-OutputDir", str(output_dir),
                ],
                on_status=status,
                on_line=line,
            )
            status("校验 APK 内的动作库和生成信息...")
            apk_path = output_dir / ("BigFatFish_Android_v%s.apk" % version_name)
            digest = verify_built_apk(apk_path, plan, version_name)
            size = apk_path.stat().st_size
            elapsed = time.time() - start_time
            result = {
                "apk": str(apk_path),
                "sha256": digest,
                "size": size,
                "version": version_name,
                "selected_ranges": plan.selected_ranges,
                "all_ranges": plan.all_ranges,
                "included_actions": plan.included_count,
                "base_actions": plan.required_count,
                "elapsed_seconds": round(elapsed, 1),
            }
            status("打包完成：%s" % apk_path)
            return result
        finally:
            try:
                shutil.rmtree(stage_root, ignore_errors=True)
            except Exception:
                pass


def _parse_cli_ranges(value: str) -> list[str]:
    return [part.strip() for part in re.split(r"[,，]", value or "") if part.strip()]


def _self_test() -> int:
    manifest = _read_json(PET_MANIFEST)
    ranges = validate_full_manifest(manifest)
    names = [item.name for item in ranges]
    checks: list[tuple[str, bool, str]] = []

    def check(name: str, condition: bool, detail: str = "") -> None:
        checks.append((name, bool(condition), detail))
        print(("PASS " if condition else "FAIL ") + name + ((" :: " + detail) if detail else ""))

    check("full library has action ranges", bool(names), ", ".join(names))
    all_plan = selection_plan(manifest, names)
    check("selecting every range reproduces the full manifest", all_plan.manifest == manifest,
          "%d actions" % all_plan.included_count)

    if len(names) >= 2:
        subset = [names[0], names[-1]]
        subset_plan = selection_plan(manifest, subset)
        check("subset keeps only selected range keys",
              list(subset_plan.manifest.get("ranges", {})) == subset,
              ", ".join(subset_plan.manifest.get("ranges", {})))
        check("subset keeps core state/idle/blink actions",
              all(str(v) in subset_plan.included_action_ids for v in manifest["states"].values()) and
              all(str(v) in subset_plan.included_action_ids for v in manifest["idle"]) and
              str(manifest["blink"]) in subset_plan.included_action_ids,
              "%d actions" % subset_plan.included_count)
        omitted = set(manifest["actions"]) - subset_plan.included_action_ids
        selected_ids = {
            str(aid) for name in subset for aid in manifest["ranges"].get(name, [])
        }
        unselected_ids = {
            str(aid) for name in names if name not in subset
            for aid in manifest["ranges"].get(name, [])
        }
        unselected_only = unselected_ids - subset_plan.required_action_ids - selected_ids
        check("subset drops unselected-only range actions",
              unselected_only <= omitted,
              "%d dropped" % len(omitted))
        with tempfile.TemporaryDirectory(prefix="packer-selftest-", dir=str(ANDROID_DIR)) as tmp:
            tmp_path = Path(tmp)
            payload = write_filtered_action_payload(subset_plan, tmp_path / "pet_actions")
            write_filtered_web_js(subset_plan, tmp_path / "pet-actions.js")
            manifest_copy = _read_json(tmp_path / "pet_actions" / "manifest.json")
            js_copy = read_pet_actions_js(tmp_path / "pet-actions.js")
            expected = set()
            for action in subset_plan.manifest["actions"].values():
                expected.add(str(action.get("file")))
            if subset_plan.manifest.get("hold"):
                expected.add(str(subset_plan.manifest["hold"]))
            check("subset payload manifest survives a round-trip", manifest_copy == subset_plan.manifest)
            check("subset payload web wrapper matches the manifest", js_copy == subset_plan.manifest)
            check("subset payload files match the manifest", set(payload) == expected)
    else:
        print("NOTE fewer than two ranges available; skipping subset checks")

    empty_plan = selection_plan(manifest, [])
    check("selecting no range drops all range keys", empty_plan.manifest.get("ranges") == {})
    check("selecting no range still keeps core states and idle actions",
          all(str(v) in empty_plan.included_action_ids for v in manifest["states"].values()) and
          all(str(v) in empty_plan.included_action_ids for v in manifest["idle"]))
    try:
        selection_plan(manifest, ["__missing_range__"])
    except PackagingError:
        check("unknown range names are rejected", True)
    else:
        check("unknown range names are rejected", False)

    failed = [name for name, ok, _ in checks if not ok]
    print("\nSUMMARY pass=%d fail=%d" % (len(checks) - len(failed), len(failed)))
    return 1 if failed else 0


def _run_gui(initial_output_dir: str | None = None, smoke_ms: int = 0) -> int:
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk
    except Exception as exc:  # pragma: no cover
        print("Tkinter is required for the GUI: %s" % exc, file=sys.stderr)
        return 1

    class PackagerApp:
        def __init__(self, root):
            self.root = root
            root.title("大肥鱼 Android APK 打包工具")
            root.geometry("820x740")
            root.minsize(720, 640)
            self.events: queue.Queue = queue.Queue()
            self.worker = None
            self.busy = False
            self.last_result = None
            try:
                self.full_manifest = _read_json(PET_MANIFEST)
                self.range_infos = validate_full_manifest(self.full_manifest)
            except Exception as exc:
                messagebox.showerror("无法读取动作库", str(exc), parent=root)
                self.range_infos = []
                self.full_manifest = {}
            self.range_vars: dict[str, tk.BooleanVar] = {}
            self.output_dir = tk.StringVar(value=str(initial_output_dir or ROOT))
            self.status = tk.StringVar(value="等待开始")
            self.summary = tk.StringVar(value="")
            self._build_ui()
            self._refresh_summary()
            self._schedule_events()
            if not self.full_manifest:
                self.start_button.configure(state="disabled")

        def _build_ui(self):
            header = ttk.Frame(self.root, padding=(18, 16, 18, 6))
            header.pack(fill="x")
            ttk.Label(header, text="大肥鱼 Android APK 打包工具",
                      font=("Microsoft YaHei UI", 16, "bold")).pack(anchor="w")
            ttk.Label(
                header,
                text="选择要打包进 APK 的动作范围文件夹。未选择的范围不会出现在安卓端，"
                     "其动作文件也不会进入安装包；启动、退出、吃、喝、点击、拖拽、站立/眨眼等基础动作始终保留。",
                wraplength=760, justify="left",
            ).pack(anchor="w", pady=(4, 0))
            ttk.Label(
                header,
                text="动作范围来自当前完整动作库（PC action/ 目录的转换结果）。"
                     "如果 PC 端新增了动作范围，请先用 tools/build_pet_actions.py 刷新完整动作库。",
                wraplength=760, justify="left", foreground="#5B6B82",
            ).pack(anchor="w", pady=(3, 0))

            range_box = ttk.LabelFrame(self.root, text="动作范围文件夹", padding=(12, 8))
            range_box.pack(fill="both", expand=False, padx=18, pady=(10, 6))
            controls = ttk.Frame(range_box)
            controls.pack(fill="x", pady=(0, 4))
            ttk.Button(controls, text="全选", command=self._select_all).pack(side="left")
            ttk.Button(controls, text="全不选", command=self._select_none).pack(side="left", padx=(8, 0))
            ttk.Label(controls, textvariable=self.summary, foreground="#2457F5").pack(side="right")

            canvas_frame = ttk.Frame(range_box)
            canvas_frame.pack(fill="both", expand=True)
            self.range_canvas = tk.Canvas(canvas_frame, height=176, highlightthickness=0)
            scroll = ttk.Scrollbar(canvas_frame, orient="vertical", command=self.range_canvas.yview)
            self.range_canvas.configure(yscrollcommand=scroll.set)
            self.range_canvas.pack(side="left", fill="both", expand=True)
            scroll.pack(side="right", fill="y")
            inner = ttk.Frame(self.range_canvas)
            self.range_window = self.range_canvas.create_window((0, 0), window=inner, anchor="nw")
            inner.bind("<Configure>", lambda _e: self.range_canvas.configure(scrollregion=self.range_canvas.bbox("all")))
            self.range_canvas.bind("<Configure>", lambda e: self.range_canvas.itemconfigure(self.range_window, width=e.width))
            if not self.range_infos:
                ttk.Label(inner, text="当前完整动作库没有可选的动作范围。仍可只打包基础动作。").pack(anchor="w", pady=8)
            for info in self.range_infos:
                var = tk.BooleanVar(value=True)
                self.range_vars[info.name] = var
                ttk.Checkbutton(
                    inner,
                    text="%s    （%d 个动作）" % (info.name, info.count),
                    variable=var,
                    command=self._refresh_summary,
                ).pack(anchor="w", pady=2)

            out_box = ttk.LabelFrame(self.root, text="输出目录", padding=(12, 8))
            out_box.pack(fill="x", padx=18, pady=(6, 6))
            row = ttk.Frame(out_box)
            row.pack(fill="x")
            ttk.Entry(row, textvariable=self.output_dir).pack(side="left", fill="x", expand=True)
            ttk.Button(row, text="浏览…", command=self._browse_output).pack(side="left", padx=(8, 0))

            action_row = ttk.Frame(self.root, padding=(18, 6, 18, 6))
            action_row.pack(fill="x")
            self.start_button = ttk.Button(action_row, text="开始打包 APK", command=self._start)
            self.start_button.pack(side="left")
            self.open_button = ttk.Button(action_row, text="打开输出目录", command=self._open_output, state="disabled")
            self.open_button.pack(side="left", padx=(8, 0))
            self.progress = ttk.Progressbar(action_row, mode="indeterminate", length=210)
            self.progress.pack(side="left", padx=(18, 0))
            ttk.Label(action_row, textvariable=self.status).pack(side="left", padx=(10, 0))

            log_box = ttk.LabelFrame(self.root, text="构建日志", padding=(6, 4))
            log_box.pack(fill="both", expand=True, padx=18, pady=(4, 14))
            self.log_text = tk.Text(log_box, height=12, wrap="word", state="disabled", font=("Consolas", 9))
            log_scroll = ttk.Scrollbar(log_box, orient="vertical", command=self.log_text.yview)
            self.log_text.configure(yscrollcommand=log_scroll.set)
            self.log_text.pack(side="left", fill="both", expand=True)
            log_scroll.pack(side="right", fill="y")
            self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        def _selection(self) -> list[str]:
            return [info.name for info in self.range_infos if self.range_vars[info.name].get()]

        def _refresh_summary(self):
            selection = self._selection()
            if not self.full_manifest:
                self.summary.set("动作库不可用")
                return
            try:
                plan = selection_plan(self.full_manifest, selection)
                if selection:
                    self.summary.set("已选择 %d/%d 个范围 · 将打包 %d 个动作（含基础动作）" % (
                        len(selection), len(self.range_infos), plan.included_count))
                else:
                    self.summary.set("未选择范围 · 只打包 %d 个基础动作" % plan.included_count)
            except PackagingError as exc:
                self.summary.set("选择无效：%s" % exc)
            if self.last_result:
                self.open_button.configure(state="normal")

        def _select_all(self):
            for var in self.range_vars.values():
                var.set(True)
            self._refresh_summary()

        def _select_none(self):
            for var in self.range_vars.values():
                var.set(False)
            self._refresh_summary()

        def _browse_output(self):
            folder = filedialog.askdirectory(parent=self.root, initialdir=self.output_dir.get() or str(ROOT))
            if folder:
                self.output_dir.set(folder)

        def _open_output(self):
            if not self.last_result:
                return
            folder = Path(self.last_result["apk"]).parent
            try:
                os.startfile(str(folder))  # type: ignore[attr-defined]
            except Exception as exc:
                messagebox.showerror("无法打开目录", str(exc), parent=self.root)

        def _start(self):
            if self.busy:
                return
            selection = self._selection()
            if self.full_manifest and not selection:
                if not messagebox.askyesno(
                    "未选择动作范围",
                    "没有选择任何动作范围。APK 将不显示动作范围选项，并只保留基础动作。\n\n是否继续打包？",
                    parent=self.root,
                ):
                    return
            output = self.output_dir.get().strip()
            if not output:
                messagebox.showerror("缺少输出目录", "请先选择输出目录。", parent=self.root)
                return
            output_path = Path(output).expanduser()
            try:
                if output_path.exists() and not output_path.is_dir():
                    raise PackagingError("输出路径不是文件夹：%s" % output_path)
                output_path.mkdir(parents=True, exist_ok=True)
            except (OSError, PackagingError) as exc:
                messagebox.showerror("输出目录不可用", str(exc), parent=self.root)
                return
            self._append_log("开始打包：选择 %s" % (", ".join(selection) if selection else "（仅基础动作）"))
            self.busy = True
            self.start_button.configure(state="disabled")
            self.open_button.configure(state="disabled")
            self.progress.start(12)
            self.status.set("准备中…")
            self.last_result = None
            self.worker = threading.Thread(
                target=self._worker,
                args=(selection, str(output_path)),
                daemon=True,
            )
            self.worker.start()

        def _worker(self, selection, output):
            def status(text):
                self.events.put(("status", text))

            def line(text):
                self.events.put(("line", text))

            try:
                result = pack_apk(selection, Path(output), on_status=status, on_line=line)
            except Exception as exc:
                self.events.put(("error", str(exc)))
            else:
                self.events.put(("done", result))

        def _poll_events(self):
            batch = []
            while True:
                try:
                    batch.append(self.events.get_nowait())
                except queue.Empty:
                    break
            for kind, payload in batch:
                if kind == "status":
                    self.status.set(payload)
                elif kind == "line":
                    self._append_log(payload)
                elif kind == "done":
                    self._build_done(payload)
                elif kind == "error":
                    self._build_error(payload)
            self.root.after(80, self._poll_events)

        def _schedule_events(self):
            self.root.after(80, self._poll_events)

        def _append_log(self, text):
            if not self.log_text:
                return
            self.log_text.configure(state="normal")
            self.log_text.insert("end", str(text) + "\n")
            # Keep the widget responsive even if a build emits many warnings.
            try:
                line_count = int(self.log_text.index("end-1c").split(".")[0])
                if line_count > 1200:
                    self.log_text.delete("1.0", "201.0")
            except Exception:
                pass
            self.log_text.see("end")
            self.log_text.configure(state="disabled")

        def _build_done(self, result):
            self.busy = False
            self.progress.stop()
            self.start_button.configure(state="normal")
            self.open_button.configure(state="normal")
            self.last_result = result
            self.status.set("打包完成")
            ranges = "、".join(result.get("selected_ranges") or []) or "（无动作范围，仅基础动作）"
            self._append_log("完成：%s" % result["apk"])
            messagebox.showinfo(
                "打包完成",
                "APK：%s\n\n动作范围：%s\n打包动作：%d\nSHA-256：%s" % (
                    result["apk"], ranges, result["included_actions"], result["sha256"]),
                parent=self.root,
            )

        def _build_error(self, message):
            self.busy = False
            self.progress.stop()
            self.start_button.configure(state="normal")
            self.status.set("打包失败")
            self._append_log("错误：%s" % message)
            messagebox.showerror("打包失败", str(message), parent=self.root)

        def _on_close(self):
            if self.busy:
                messagebox.showinfo("正在打包", "APK 正在构建，请等待本次打包完成后再关闭。", parent=self.root)
                return
            self.root.destroy()

    root = tk.Tk()
    PackagerApp(root)
    if smoke_ms:
        root.after(int(smoke_ms), root.destroy)
    root.mainloop()
    return 0


def _print_catalog(manifest: dict, infos: list[RangeInfo]) -> None:
    print("可用动作范围（完整动作库，共 %d 个）：" % len(infos))
    for info in infos:
        print("  - %s：%d 个动作" % (info.name, info.count))
    base_count = len(selection_plan(manifest, []).included_action_ids)
    print("始终保留的基础动作：%d 个" % base_count)
    print("完整动作库动作总数：%d 个" % len(manifest.get("actions") or {}))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="大肥鱼 Android APK 打包工具（可筛选动作范围）")
    parser.add_argument("--gui", action="store_true", help="打开图形界面")
    parser.add_argument("--list", action="store_true", help="列出可选动作范围")
    parser.add_argument("--ranges", default=None,
                        help="要打包的动作范围文件夹名称，用逗号分隔，例如：吃喝,表演")
    parser.add_argument("--all", action="store_true", help="打包全部动作范围")
    parser.add_argument("--none", action="store_true", help="不打包任何动作范围，只保留基础动作")
    parser.add_argument("--output-dir", default=None, help="APK 输出目录（默认主目录）")
    parser.add_argument("--self-test", action="store_true", help="运行打包器内部完整性检查，不构建 APK")
    parser.add_argument("--gui-smoke", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass

    try:
        if args.list:
            manifest = _read_json(PET_MANIFEST)
            infos = validate_full_manifest(manifest)
            _print_catalog(manifest, infos)
            return 0
        if args.self_test:
            return _self_test()
        if args.gui_smoke:
            return _run_gui(args.output_dir, smoke_ms=900)

        selection_modes = int(args.all) + int(args.none) + int(args.ranges is not None)
        if selection_modes > 1:
            raise PackagingError("--ranges、--all 和 --none 不能同时使用")
        if args.gui or selection_modes == 0:
            return _run_gui(args.output_dir)

        manifest = _read_json(PET_MANIFEST)
        infos = validate_full_manifest(manifest)
        if args.all:
            selected = [info.name for info in infos]
        elif args.none:
            selected = []
        else:
            selected = _parse_cli_ranges(args.ranges or "")
        output = Path(args.output_dir or ROOT)
        result = pack_apk(selected, output)
        print("")
        print("APK: %s" % result["apk"])
        print("SHA-256: %s" % result["sha256"])
        print("大小: %d 字节" % result["size"])
        print("动作范围: %s" % ("、".join(result["selected_ranges"]) or "（仅基础动作）"))
        print("打包动作: %d 个" % result["included_actions"])
        return 0
    except PackagingError as exc:
        print("打包失败：%s" % exc, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("已取消。", file=sys.stderr)
        return 130


def main_gui() -> int:
    return _run_gui()


if __name__ == "__main__":
    raise SystemExit(main())
