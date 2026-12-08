@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
set "BFF=%~dp0"
for %%I in ("%BFF%.") do set "BFF=%%~fI"
for %%I in ("%BFF%\..") do set "PARENT=%%~fI"
set "TARGET=%PARENT%\CosyVoice2TTS"
if defined BLUEFISH_COSYVOICE_HOME set "TARGET=%BLUEFISH_COSYVOICE_HOME%"

echo ==================================================
echo   BigFatFish - CosyVoice2 installer
echo ==================================================
echo.
echo Target: %TARGET%
echo.
echo This installs:
echo   - Python virtual environment
echo   - PyTorch CPU or CUDA 12.1 runtime
echo   - CosyVoice official source and Matcha-TTS
echo   - CosyVoice2-0.5B model weights
echo   - local HTTP service on port 50121
echo.
echo Requires Python 3.10-3.12, internet access and about 10 GB free space.
echo.

set "PY="
py -3.12 -c "import sys" >nul 2>nul
if not errorlevel 1 set "PY=py -3.12"
if not defined PY py -3.11 -c "import sys" >nul 2>nul
if not defined PY if not errorlevel 1 set "PY=py -3.11"
if not defined PY py -3.10 -c "import sys" >nul 2>nul
if not defined PY if not errorlevel 1 set "PY=py -3.10"
if not defined PY (
    where python >nul 2>nul
    if not errorlevel 1 set "PY=python"
)
if not defined PY goto :no_python
%PY% -c "import sys; raise SystemExit(0 if (3,10)<=sys.version_info[:2]<=(3,12) else 1)" >nul 2>nul
if errorlevel 1 goto :bad_python

set "TORCH_CHOICE=1"
echo Select PyTorch runtime:
echo   [1] CPU only
echo   [2] NVIDIA GPU, CUDA 12.1
set /p "TORCH_CHOICE=Choice [1]: "
if "%TORCH_CHOICE%"=="" set "TORCH_CHOICE=1"

for %%I in ("%TARGET%") do set "TARGET=%%~fI"
if not exist "%TARGET%" mkdir "%TARGET%"
if not exist "%TARGET%\cache\huggingface" mkdir "%TARGET%\cache\huggingface"
if not exist "%TARGET%\cache\matplotlib" mkdir "%TARGET%\cache\matplotlib"
if not exist "%TARGET%\pretrained_models" mkdir "%TARGET%\pretrained_models"
if not exist "%TARGET%\tools" mkdir "%TARGET%\tools"

if not exist "%TARGET%\.venv\Scripts\python.exe" (
    echo [1/5] Creating Python virtual environment...
    %PY% -m venv "%TARGET%\.venv"
    if errorlevel 1 goto :fail
) else (
    echo [1/5] Reusing existing virtual environment.
)
set "VPY=%TARGET%\.venv\Scripts\python.exe"
if not exist "%VPY%" goto :fail

set "HF_HOME=%TARGET%\cache\huggingface"
set "MPLCONFIGDIR=%TARGET%\cache\matplotlib"
set "PYTHONIOENCODING=utf-8"

echo [2/5] Installing PyTorch...
if "%TORCH_CHOICE%"=="2" (
    "%VPY%" -m pip install torch==2.3.1 torchaudio==2.3.1 --index-url https://download.pytorch.org/whl/cu121 --timeout 300 --retries 5 --disable-pip-version-check
) else (
    "%VPY%" -m pip install torch==2.3.1 torchaudio==2.3.1 --index-url https://download.pytorch.org/whl/cpu --timeout 300 --retries 5 --disable-pip-version-check
)
if errorlevel 1 goto :fail

echo [3/5] Installing CosyVoice2 requirements...
"%VPY%" -m pip install -r "%~dp0tools\voice_install\cosyvoice_requirements.txt" --timeout 300 --retries 5 --disable-pip-version-check
if errorlevel 1 goto :fail

echo [4/5] Downloading CosyVoice source...
if not exist "%TARGET%\CosyVoice\cosyvoice\cli\cosyvoice.py" (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\voice_install\download_cosyvoice.ps1" -Target "%TARGET%"
    if errorlevel 1 goto :fail
) else (
    echo       CosyVoice source already present.
)

echo [5/5] Downloading CosyVoice2-0.5B model...
if not exist "%TARGET%\pretrained_models\CosyVoice2-0.5B\config.json" (
    "%VPY%" -c "import os; from modelscope import snapshot_download; snapshot_download('iic/CosyVoice2-0.5B', local_dir=os.path.join(os.environ['TARGET'],'pretrained_models','CosyVoice2-0.5B')); print('CosyVoice2 model ready')"
    if errorlevel 1 goto :fail
) else (
    echo       Model already present.
)

copy /Y "%~dp0tools\voice_install\cosyvoice_start.bat" "%TARGET%\start_cosyvoice2.bat" >nul
if exist "%~dp0README-CosyVoice2.md" copy /Y "%~dp0README-CosyVoice2.md" "%TARGET%\README.md" >nul
if not exist "%~dp0tools\cosyvoice_server.py" goto :missing_files

echo.
echo ==================================================
echo   CosyVoice2 installed successfully
echo ==================================================
echo.
echo Start service:
echo   %TARGET%\start_cosyvoice2.bat
echo.
echo The service listens on http://127.0.0.1:50121
echo Keep the service window open while using CosyVoice2.
echo.
pause
exit /b 0

:no_python
echo [X] Python was not found.
echo     Install Python 3.10, 3.11 or 3.12 from https://www.python.org/downloads/
echo     Select "Add Python to PATH" during installation.
goto :fail

:bad_python
echo [X] Unsupported Python version.
echo     CosyVoice2 installer requires Python 3.10, 3.11 or 3.12.
goto :fail

:missing_files
echo [X] BigFatFish\cosyvoice_server.py is missing.
echo     Download the complete BigFatFish repository.
goto :fail

:fail
echo.
echo [X] Installation did not complete.
echo     Check the message above, then run this file again.
echo     If pip failed, check network access to pypi.org, download.pytorch.org and modelscope.cn.
pause
exit /b 1
