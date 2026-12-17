@echo off
setlocal EnableExtensions
for %%I in ("%~dp0.") do set "COSY_HOME=%%~fI"
cd /d "%COSY_HOME%"
set "SERVER="
for %%P in (
    "%COSY_HOME%\..\BigFatFish_v2.0\tools\cosyvoice_server.py"
    "%COSY_HOME%\..\BigFatFish\tools\cosyvoice_server.py"
    "%COSY_HOME%\..\..\DSH\BigFatFish\tools\cosyvoice_server.py"
    "%COSY_HOME%\tools\cosyvoice_server.py"
) do if not defined SERVER if exist "%%~fP" set "SERVER=%%~fP"
if not defined SERVER (
    echo [X] BigFatFish\cosyvoice_server.py not found.
    echo     Keep CosyVoice2TTS next to the BigFatFish program folder.
    pause
    exit /b 1
)
if not exist "%COSY_HOME%\.venv\Scripts\python.exe" (
    echo [X] CosyVoice2 runtime not found. Run install_cosyvoice2.bat first.
    pause
    exit /b 1
)
set "BLUEFISH_COSYVOICE_HOME=%COSY_HOME%"
set "HF_HOME=%COSY_HOME%\cache\huggingface"
set "MPLCONFIGDIR=%COSY_HOME%\cache\matplotlib"
set "TMP=%COSY_HOME%\cache\tmp"
set "TEMP=%COSY_HOME%\cache\tmp"
if not exist "%HF_HOME%" mkdir "%HF_HOME%" >nul 2>nul
if not exist "%MPLCONFIGDIR%" mkdir "%MPLCONFIGDIR%" >nul 2>nul
if not exist "%TMP%" mkdir "%TMP%" >nul 2>nul
echo Starting CosyVoice2 on http://127.0.0.1:50121
echo Close this window to stop CosyVoice2.
echo.
"%COSY_HOME%\.venv\Scripts\python.exe" "%SERVER%"
set "CODE=%ERRORLEVEL%"
if not "%CODE%"=="0" (
    echo.
    echo [X] CosyVoice2 stopped with code %CODE%
)
exit /b %CODE%
