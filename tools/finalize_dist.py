"""Assemble the Chinese release folder (exe + runtime + docs)."""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import gzip
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "dist" / "BigFatFishBuild"
DST = ROOT / "dist" / "Big fat fish"

# Only pages that are actually opened by the runtime are shipped.  The design
# frames, preview screenshots and manifest in source/webui stay in the source
# tree for design work and UI checks.
RUNTIME_WEBUI_FILES = {
    "chat-live.html",
    "game-dice-live.html",
    "game-mines-live.html",
    "game-number-live.html",
    "game-rps-live.html",
    "game-sudoku-live.html",
    "game-ttt-live.html",
    "pet-bubble-live.html",
    "pet-menu.html",
    "qrlib.js",
    "settings-control-add.html",
    "settings-gpu-switch.html",
    "settings-pair-confirm.html",
    "settings-pair-qr.html",
    "settings-persona-add.html",
    "settings-persona-preview.html",
    "settings-reminder.html",
    "settings.html",
    "tray-live.html",
    "wechat-group-live.html",
    "wechat-live.html",
    "wechat-picker.html",
}


def pc_version() -> str:
    text = (ROOT / "app" / "paths.py").read_text(encoding="utf-8")
    match = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not match:
        raise RuntimeError("无法读取 app/paths.py 的 APP_VERSION")
    return match.group(1)


def sync_version_record() -> None:
    version = pc_version()
    sync = ROOT / "tools" / "sync_version_record.py"
    notes = Path(r"E:\Program\PetProgram\版本记录") / f"PC发布说明-v{version}.txt"
    cmd = [sys.executable, str(sync), "--version", version]
    if notes.is_file():
        cmd.extend(["--notes", str(notes)])
    print("release note check:", "v" + version)
    result = subprocess.run(cmd)
    if result.returncode != 0:
        raise RuntimeError("发布说明检查失败，停止发布")


def size_mb(p: Path) -> float:
    total = sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
    return total / (1024 * 1024)


def ensure_tcl_tk_data(dst: Path) -> None:
    """Guarantee Tcl/Tk script data in the frozen app.

    The vendored PyInstaller's tkinter hook is not always collecting these
    directories; without them the windowed exe only shows a Tcl init error.
    """
    internal = dst / "_internal"
    tcl_root = Path(sys.base_prefix) / "tcl"
    for src_name, dst_name in (("tcl8.6", "_tcl_data"), ("tk8.6", "_tk_data"), ("tcl8", "tcl8")):
        source = tcl_root / src_name
        target = internal / dst_name
        if not source.is_dir() or target.exists():
            continue
        shutil.copytree(source, target)
        print(f"tcl/tk data: {src_name} -> {dst_name}")


def pack_video_decoder(dst: Path) -> None:
    """Compress the optional 100 MB video-study decoder in the release.

    It accounts for a quarter of the shipped folder even though only video
    learning uses it.  The runtime decompresses it once into the shared cache
    on the first real video study, so the feature stays offline-capable while
    the program folder is much smaller.  Any failure leaves the executable in
    place and is non-fatal.
    """
    binaries = dst / "_internal" / "imageio_ffmpeg" / "binaries"
    if not binaries.is_dir():
        return
    for raw in sorted(binaries.glob("ffmpeg*.exe")):
        try:
            if not raw.is_file() or raw.stat().st_size < 1_000_000:
                continue
            packed = raw.with_name(raw.name + ".gz")
            temp = raw.with_name(raw.name + ".gz.tmp")
            try:
                with raw.open("rb") as source, gzip.open(
                        temp, "wb", compresslevel=6) as output:
                    shutil.copyfileobj(source, output, 1024 * 1024)
                os.replace(temp, packed)
            except Exception:
                try:
                    temp.unlink()
                except OSError:
                    pass
                raise
            raw.unlink()
            print(f"video decoder packed: {packed.name} "
                  f"({packed.stat().st_size / 1048576:.1f} MB)")
        except Exception as error:
            print(f"video decoder left uncompressed: {raw.name}: {error}")


def prune_service_runtime(dst: Path) -> None:
    """Remove GUI/IDE-only parts of the Python used by service installers.

    The service installers create virtual environments and run ASR/TTS
    servers; they never import tkinter or IDLE.  Keeping those files would add
    roughly 12 MB to every release for no runtime benefit.  pip/venv/ensurepip
    and the full build toolchain stay untouched.
    """
    runtime = dst / "runtime" / "python311"
    if not runtime.is_dir():
        return
    removed = 0
    for relative in (
            "tcl", "Lib/tkinter",
            "DLLs/tcl86t.dll", "DLLs/tk86t.dll", "DLLs/_tkinter.pyd",
            "libs/_tkinter.lib",
            "Lib/idlelib", "Lib/turtledemo", "Lib/pydoc_data", "Lib/lib2to3"):
        target = runtime / relative
        try:
            if target.is_dir():
                removed += sum(f.stat().st_size for f in target.rglob("*")
                               if f.is_file())
                shutil.rmtree(target)
            elif target.is_file():
                removed += target.stat().st_size
                target.unlink()
        except OSError:
            continue
    if removed:
        print(f"service runtime pruned: {removed / 1048576:.1f} MB")


def main() -> int:
    if not SRC.exists():
        print("missing build output:", SRC)
        return 1
    try:
        sync_version_record()
    except Exception as error:
        print("version record check FAILED:", error)
        return 1
    if DST.exists():
        # Some Windows indexers hold a delete handle on the release folder; overwrite in place.
        shutil.copytree(SRC, DST, dirs_exist_ok=True)
    else:
        shutil.copytree(SRC, DST)

    old_exe = DST / "BigFatFishBuild.exe"
    new_exe = DST / "Big fat fish.exe"
    if new_exe.exists():
        new_exe.unlink()
    old_exe.rename(new_exe)

    runtime_dst = DST / "runtime" / "llama-cpp"
    if runtime_dst.exists():
        shutil.rmtree(runtime_dst)
    runtime_src = ROOT / "runtime" / "llama-cpp"
    if runtime_src.exists():
        shutil.copytree(runtime_src, runtime_dst)

    piper_dst = DST / "runtime" / "piper"
    if piper_dst.exists():
        shutil.rmtree(piper_dst)
    piper_src = ROOT / "runtime" / "piper"
    if piper_src.exists():
        shutil.copytree(piper_src, piper_dst)

    # Self-contained installer runtime.  The three service installers use this
    # Python 3.11 to create their virtual environments, so a clean Windows PC
    # does not need a working system Python installation first.
    python_dst = DST / "runtime" / "python311"
    if python_dst.exists():
        shutil.rmtree(python_dst)
    python_src = ROOT / "runtime" / "python311"
    if python_src.exists():
        shutil.copytree(python_src, python_dst)

    ensure_tcl_tk_data(DST)

    for name, source in (("README.md", ROOT / "README.md"),
                         ("UI_STYLE.md", ROOT / "UI_STYLE.md"),
                         ("预览.png", ROOT / "预览.png")):
        if source.exists():
            shutil.copy2(source, DST / name)
    # The catalogue and its two reference text files are tiny release
    # metadata; never copy the model weights from the developer's folder.
    for name in ("model_catalog.json", "文案模型下载地址.txt",
                 "视觉模型下载地址.txt"):
        source = ROOT / "models" / name
        if source.exists():
            target = DST / "models" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)

    # WebView2 front-end pages and the small .NET WebView2 host.
    webui_src = ROOT / "webui"
    if webui_src.is_dir():
        webui_dst = DST / "webui"
        shutil.copytree(webui_src, webui_dst, dirs_exist_ok=True)
        for item in webui_dst.iterdir():
            if item.name in RUNTIME_WEBUI_FILES:
                continue
            if item.is_dir():
                shutil.rmtree(item, ignore_errors=True)
            else:
                try:
                    item.unlink()
                except OSError:
                    pass
    host_src = ROOT / "tools" / "webview_host"
    host_dst = DST / "tools" / "webview_host"
    if host_src.is_dir():
        shutil.copytree(host_src, host_dst, dirs_exist_ok=True)
        # The release only needs the built host and its DLLs, not the C# source.
        try:
            (host_dst / "WebHost.cs").unlink()
        except OSError:
            pass

    # CosyVoice2 / MeloTTS run as separate optional services. Keep only their
    # HTTP bridges next to the release; the services' own start scripts stay
    # in their deployment folders (v2.0 根目录不再放「启动语音服务.bat」/
    # 「启动语音识别服务.bat」，统一从 设置 → 本地服务 启动/停止）。
    tools_dst = DST / "tools"
    tools_dst.mkdir(parents=True, exist_ok=True)
    for source in (ROOT / "tools" / "cosyvoice_server.py",
                   ROOT / "tools" / "melotts_server.py",
                   # v2.0.9: /transcribe supports phone microphones over link
                   # mode; ship it so fresh deployments have that endpoint.
                   ROOT / "tools" / "funasr_server.py",
                   ROOT / "tools" / "update_pc.ps1"):
        if source.exists():
            shutil.copy2(source, tools_dst / source.name)
    # Older builds may leave these launchers behind in the release folder.
    for stale in ("启动语音服务.bat", "启动语音识别服务.bat"):
        old = DST / stale
        if old.exists():
            old.unlink()

    # The launcher deliberately lives only at the project root, never inside
    # dist/Big fat fish. Remove any launcher left by an older release build.
    for inner_name in ("启动Big fat fish.bat", "启动Big fat fish.cmd", "启动Big fat fish.lnk", "启动Big fat fish.exe"):
        inner_launcher = DST / inner_name
        if inner_launcher.exists():
            inner_launcher.unlink()

    # keep only files a user needs
    for junk_dir in (DST / "BlueFishPet", DST / "BigFatFishBuild"):
        if junk_dir.exists():
            shutil.rmtree(junk_dir, ignore_errors=True)
    for junk in DST.rglob("__pycache__"):
        shutil.rmtree(junk, ignore_errors=True)

    # The video decoder is only needed when a user actually studies a video.
    pack_video_decoder(DST)
    prune_service_runtime(DST)

    # Remove PyInstaller's raw build output so a copied project has exactly one
    # launcher target (dist/Big fat fish), not two exe-bearing directories.
    if SRC.exists() and SRC.resolve() != DST.resolve():
        shutil.rmtree(SRC, ignore_errors=True)

    print("release:", DST)
    print("exe:", new_exe, f"{new_exe.stat().st_size / 1048576:.1f} MB")
    print("total:", f"{size_mb(DST):.1f} MB")

    smoke = ROOT / "tools" / "portable_smoke_test.ps1"
    launcher_script = ROOT / "tools" / "make_launcher.ps1"
    if launcher_script.exists():
        print("create launcher:", launcher_script)
        made = subprocess.run([
            "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", str(launcher_script), "-Root", str(ROOT),
        ])
        if made.returncode != 0:
            print("launcher creation FAILED")
            return 1
    if smoke.exists():
        print("portable smoke test:", smoke)
        result = subprocess.run([
            "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", str(smoke),
        ])
        if result.returncode != 0:
            print("portable smoke test FAILED")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
