"""Assemble the Chinese release folder (exe + runtime + docs)."""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "dist" / "BigFatFishBuild"
DST = ROOT / "dist" / "Big fat fish"


def pc_version() -> str:
    text = (ROOT / "app" / "paths.py").read_text(encoding="utf-8")
    match = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not match:
        raise RuntimeError("无法读取 app/paths.py 的 APP_VERSION")
    return match.group(1)


def sync_version_record() -> None:
    version = pc_version()
    sync = ROOT / "tools" / "sync_version_record.py"
    notes = Path(r"E:\Program\大肥鱼 BigFatFish\版本记录") / f"发布说明-v{version}.txt"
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

    ensure_tcl_tk_data(DST)

    for name, source in (("README.md", ROOT / "README.md"), ("预览.png", ROOT / "预览.png")):
        if source.exists():
            shutil.copy2(source, DST / name)

    # CosyVoice2 runs as a separate optional service. Keep its launcher and
    # HTTP bridge next to the release so the feature is not lost on repack.
    tools_dst = DST / "tools"
    tools_dst.mkdir(parents=True, exist_ok=True)
    for source in (ROOT / "tools" / "cosyvoice_server.py",
                   ROOT.parent / "CosyVoice2TTS" / "启动语音服务.bat",
                   ROOT.parent / "FunASRsound" / "启动语音识别服务.bat"):
        if source.exists():
            shutil.copy2(source, (tools_dst if source.suffix == ".py" else DST) / source.name)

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
    version_icons = ROOT / "tools" / "version_icons.py"
    if version_icons.exists():
        print("create version icon:", version_icons)
        made = subprocess.run([sys.executable, str(version_icons)])
        if made.returncode != 0:
            print("version icon creation FAILED")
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
