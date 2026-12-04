@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
cd /d "%~dp0"

echo ============================================
echo    大肥鱼 · 从源码运行
echo ============================================
echo.

rem ---------- 1. 找 Python ----------
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
    where python >nul 2>nul && set "PY=python"
)
if not defined PY (
    echo [X] 没有找到 Python。
    echo.
    echo     请先安装 Python 3.9 或更高版本：
    echo     https://www.python.org/downloads/
    echo.
    echo     安装时务必勾选 "Add Python to PATH"。
    echo.
    pause
    exit /b 1
)

for /f "delims=" %%v in ('%PY% -c "import sys;print(sys.version.split()[0])" 2^>nul') do set "PYVER=%%v"
if not defined PYVER (
    echo [X] 找到了 Python，但调用失败。
    pause
    exit /b 1
)
echo [OK] Python !PYVER!

rem ---------- 2. 检查运行依赖 ----------
%PY% -c "import tkinter, PIL, numpy" >nul 2>nul
if errorlevel 1 (
    echo.
    echo [注意] 缺少运行依赖（tkinter / Pillow / numpy）。
    echo.
    set /p "ANS=    现在自动安装吗? (Y/N): "
    if /i "!ANS!"=="Y" (
        echo.
        echo     正在安装，请稍候...
        %PY% -m pip install -r requirements.txt
        if errorlevel 1 (
            echo.
            echo [X] 安装失败。请手动执行：
            echo     %PY% -m pip install -r requirements.txt
            echo.
            pause
            exit /b 1
        )
        echo.
        echo [OK] 依赖安装完成。
    ) else (
        echo.
        echo     已取消。手动安装命令：
        echo     %PY% -m pip install -r requirements.txt
        echo.
        pause
        exit /b 1
    )
) else (
    echo [OK] 运行依赖齐全：tkinter / Pillow / numpy
)

rem ---------- 3. 检查素材 ----------
if not exist "SysAtlas\默认动作" (
    echo.
    echo [X] 缺少素材目录：SysAtlas\默认动作
    echo     请确认在完整的仓库目录里运行本脚本。
    echo.
    pause
    exit /b 1
)
echo [OK] 素材完整

rem ---------- 4. 运行库缺失提示（不影响启动）----------
if not exist "runtime\llama-cpp" (
    echo.
    echo [i] 未找到 runtime\llama-cpp —— 本地模型功能不可用。
    echo     需要 AI 聊天请补齐 runtime 目录，或在设置里改用在线 API。
)
if not exist "vendor" (
    echo [i] 未找到 vendor 目录 —— 源码模式下个别可选功能可能受限。
)
if not exist "models" (
    echo [i] 未找到 models 目录（模型文件需自行下载）。
)

echo.
echo ============================================
echo    启动中...  （关闭此窗口会结束程序）
echo ============================================
echo.

%PY% main.py
set "CODE=%ERRORLEVEL%"

echo.
if not "%CODE%"=="0" (
    echo [X] 程序退出，错误码 %CODE%
    echo     日志位置：%APPDATA%\BlueFishPet\logs\app.log
    echo.
    pause
)
exit /b %CODE%
