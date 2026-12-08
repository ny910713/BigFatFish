@echo off
setlocal EnableExtensions
for %%I in ("%~dp0.") do set "FUNASR_HOME=%%~fI"
cd /d "%FUNASR_HOME%"
set "MODELSCOPE_CACHE=%FUNASR_HOME%\cache\modelscope"
set "HF_HOME=%FUNASR_HOME%\cache\huggingface"
set "TORCH_HOME=%FUNASR_HOME%\cache\torch"
set "MPLCONFIGDIR=%FUNASR_HOME%\cache\matplotlib"
set "XDG_CACHE_HOME=%FUNASR_HOME%\cache"
set "NUMBA_CACHE_DIR=%FUNASR_HOME%\cache\numba"
set "TMP=%FUNASR_HOME%\cache\temp"
set "TEMP=%FUNASR_HOME%\cache\temp"
set "PYTHONIOENCODING=utf-8"
if not exist "%TEMP%" mkdir "%TEMP%" >nul 2>nul
if not exist "%FUNASR_HOME%\.venv\Scripts\python.exe" (
    echo [X] FunASR runtime not found. Run install_funasr.bat first.
    pause
    exit /b 1
)
echo Starting FunASR on http://127.0.0.1:50122
echo Close this window to stop FunASR.
echo.
"%FUNASR_HOME%\.venv\Scripts\python.exe" "%FUNASR_HOME%\tools\funasr_server.py" --port 50122
set "CODE=%ERRORLEVEL%"
if not "%CODE%"=="0" (
    echo.
    echo [X] FunASR stopped with code %CODE%
)
exit /b %CODE%
