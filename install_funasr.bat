@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
set "BFF=%~dp0"
for %%I in ("%BFF%.") do set "BFF=%%~fI"
for %%I in ("%BFF%\..") do set "PARENT=%%~fI"
set "TARGET=%PARENT%\FunASRsound"
if defined FUNASR_HOME set "TARGET=%FUNASR_HOME%"

echo ==================================================
echo   BigFatFish - FunASR installer
echo ==================================================
echo.
echo Target: %TARGET%
echo.
echo This installs:
echo   - Python virtual environment
echo   - FunASR, ModelScope, sounddevice, PyTorch CPU
echo   - paraformer-zh-streaming model
echo   - local HTTP service on port 50122
echo.
echo Requires Python 3.10-3.12 and internet access.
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

for %%I in ("%TARGET%") do set "TARGET=%%~fI"
if not exist "%TARGET%" mkdir "%TARGET%"
if not exist "%TARGET%\cache\modelscope" mkdir "%TARGET%\cache\modelscope"
if not exist "%TARGET%\cache\huggingface" mkdir "%TARGET%\cache\huggingface"
if not exist "%TARGET%\cache\torch" mkdir "%TARGET%\cache\torch"
if not exist "%TARGET%\cache\temp" mkdir "%TARGET%\cache\temp"
if not exist "%TARGET%\logs" mkdir "%TARGET%\logs"
if not exist "%TARGET%\models" mkdir "%TARGET%\models"
if not exist "%TARGET%\tools" mkdir "%TARGET%\tools"

if not exist "%TARGET%\.venv\Scripts\python.exe" (
    echo [1/4] Creating Python virtual environment...
    %PY% -m venv "%TARGET%\.venv"
    if errorlevel 1 goto :fail
) else (
    echo [1/5] Reusing existing virtual environment.
)
set "VPY=%TARGET%\.venv\Scripts\python.exe"
if not exist "%VPY%" goto :fail

set "MODELSCOPE_CACHE=%TARGET%\cache\modelscope"
set "HF_HOME=%TARGET%\cache\huggingface"
set "TORCH_HOME=%TARGET%\cache\torch"
set "MPLCONFIGDIR=%TARGET%\cache\matplotlib"
set "XDG_CACHE_HOME=%TARGET%\cache"
set "NUMBA_CACHE_DIR=%TARGET%\cache\numba"
set "TMP=%TARGET%\cache\temp"
set "TEMP=%TARGET%\cache\temp"
set "PYTHONIOENCODING=utf-8"

echo [2/4] Installing PyTorch CPU runtime...
"%VPY%" -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu --timeout 300 --retries 5 --disable-pip-version-check
if errorlevel 1 goto :fail

echo [3/4] Installing FunASR and helpers...
"%VPY%" -m pip install -r "%~dp0tools\voice_install\funasr_requirements.txt" --timeout 300 --retries 5 --disable-pip-version-check
if errorlevel 1 goto :fail

echo [4/4] Preparing service files and streaming model...
if not exist "%~dp0tools\funasr_server.py" goto :missing_files
copy /Y "%~dp0tools\funasr_server.py" "%TARGET%\tools\funasr_server.py" >nul
copy /Y "%~dp0tools\voice_install\funasr_start.bat" "%TARGET%\start_funasr.bat" >nul
if exist "%~dp0README-FunASR.md" copy /Y "%~dp0README-FunASR.md" "%TARGET%\README.md" >nul
"%VPY%" -c "from funasr import AutoModel; AutoModel(model='paraformer-zh-streaming', device='cpu', disable_update=True); print('FunASR model ready')"
if errorlevel 1 goto :fail

echo.
echo ==================================================
echo   FunASR installed successfully
echo ==================================================
echo.
echo Start service:
echo   %TARGET%\start_funasr.bat
echo.
echo The service listens on http://127.0.0.1:50122
echo Keep the service window open while using voice input.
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
echo     FunASR installer requires Python 3.10, 3.11 or 3.12.
goto :fail

:missing_files
echo [X] tools\funasr_server.py is missing.
echo     Download the complete BigFatFish repository, not only the installer.
goto :fail

:fail
echo.
echo [X] Installation did not complete.
echo     Check the message above, then run this file again.
echo     If pip failed, check network access to pypi.org and modelscope.cn.
pause
exit /b 1
