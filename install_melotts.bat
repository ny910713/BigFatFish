@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
set "BFF=%~dp0"
for %%I in ("%BFF%.") do set "BFF=%%~fI"
for %%I in ("%BFF%\..") do set "PARENT=%%~fI"
set "TARGET=%PARENT%\MeloTTS"
if exist "%PARENT%\..\PetProgram" set "TARGET=%PARENT%\..\PetProgram\MeloTTS"
if defined BLUEFISH_MELOTTS_HOME set "TARGET=%BLUEFISH_MELOTTS_HOME%"
if defined BLUEFISH_MELOTTS_DIR set "TARGET=%BLUEFISH_MELOTTS_DIR%"
for %%I in ("%TARGET%") do set "TARGET=%%~fI"

echo ==================================================
echo   BigFatFish - MeloTTS installer
echo ==================================================
echo.
echo Target: %TARGET%
echo.
echo This installs:
echo   - Python virtual environment (bundled Python 3.11)
echo   - PyTorch CPU runtime (torch 2.3.1 / torchaudio 2.3.1)
echo   - MeloTTS official source (GitHub main) or pip package
echo   - MeloTTS dependencies and unidic dictionary
echo   - local HTTP service on port 50123
echo.
echo Uses the bundled Python 3.11 runtime; internet access and about 4 GB
echo free space are required.
echo Models (ZH + EN, about 200 MB) download automatically on first launch
echo from hf-mirror.com and are cached under %TARGET%\cache\huggingface.
echo.

set "PY=%~dp0runtime\python311\python.exe"
if not exist "%PY%" goto :no_python
"%PY%" -c "import sys; raise SystemExit(0 if (3,10)<=sys.version_info[:2]<=(3,12) else 1)" >nul 2>nul
if errorlevel 1 goto :bad_python

if not exist "%TARGET%" mkdir "%TARGET%"
if not exist "%TARGET%\cache\huggingface" mkdir "%TARGET%\cache\huggingface"
if not exist "%TARGET%\cache\matplotlib" mkdir "%TARGET%\cache\matplotlib"
if not exist "%TARGET%\cache\tmp" mkdir "%TARGET%\cache\tmp"
if not exist "%TARGET%\tools" mkdir "%TARGET%\tools"

if not exist "%TARGET%\.venv\Scripts\python.exe" (
    echo [1/6] Creating Python virtual environment...
    "%PY%" -m venv "%TARGET%\.venv"
    if errorlevel 1 goto :fail
) else (
    echo [1/6] Reusing existing virtual environment.
)
set "VPY=%TARGET%\.venv\Scripts\python.exe"
if not exist "%VPY%" goto :fail

if not defined HF_ENDPOINT set "HF_ENDPOINT=https://hf-mirror.com"
set "HF_HOME=%TARGET%\cache\huggingface"
set "MPLCONFIGDIR=%TARGET%\cache\matplotlib"
set "TMP=%TARGET%\cache\tmp"
set "TEMP=%TARGET%\cache\tmp"
set "PYTHONIOENCODING=utf-8"
set "PIP_DISABLE_PIP_VERSION_CHECK=1"

echo [2/6] Installing PyTorch CPU runtime...
"%VPY%" -m pip install torch==2.3.1 torchaudio==2.3.1 --index-url https://download.pytorch.org/whl/cpu --timeout 300 --retries 5 --disable-pip-version-check
if errorlevel 1 goto :fail

set "SRC=%TARGET%\MeloTTS"
set "ZIP=%TARGET%\MeloTTS-main.zip"
set "UNZIP=%TARGET%\_melo_src"
set "SRC_OK="
if exist "%SRC%\melo\api.py" set "SRC_OK=1"
if defined SRC_OK goto :source_ready
echo [3/6] Downloading MeloTTS source from GitHub...
if exist "%ZIP%" del /F /Q "%ZIP%" >nul 2>nul
if exist "%UNZIP%" rmdir /S /Q "%UNZIP%" >nul 2>nul
set "MELO_ZIP=%ZIP%"
set "MELO_UNZIP=%UNZIP%"
where curl >nul 2>nul
if not errorlevel 1 curl -L --fail --retry 3 --connect-timeout 20 --max-time 300 -o "%ZIP%" "https://codeload.github.com/myshell-ai/MeloTTS/zip/refs/heads/main"
if not exist "%ZIP%" powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $ProgressPreference='SilentlyContinue'; Invoke-WebRequest -Uri 'https://codeload.github.com/myshell-ai/MeloTTS/zip/refs/heads/main' -OutFile $env:MELO_ZIP -UseBasicParsing -TimeoutSec 300; exit 0 } catch { exit 1 }"
if not exist "%ZIP%" goto :source_pip
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $ProgressPreference='SilentlyContinue'; Expand-Archive -LiteralPath $env:MELO_ZIP -DestinationPath $env:MELO_UNZIP -Force; exit 0 } catch { exit 1 }"
if exist "%UNZIP%\MeloTTS-main\melo\api.py" (
    if exist "%SRC%" rmdir /S /Q "%SRC%" >nul 2>nul
    move "%UNZIP%\MeloTTS-main" "%SRC%" >nul
)
if exist "%UNZIP%" rmdir /S /Q "%UNZIP%" >nul 2>nul
if exist "%SRC%\melo\api.py" goto :source_ready
echo       GitHub source download failed; falling back to pip install melotts.

:source_pip
echo       Installing MeloTTS from PyPI (fallback)...
"%VPY%" -m pip install melotts --timeout 300 --retries 5 --disable-pip-version-check
if errorlevel 1 goto :fail
goto :source_ready

:source_ready
if exist "%SRC%\requirements.txt" (
    echo [4/6] Installing MeloTTS dependencies...
    "%VPY%" -m pip install -r "%SRC%\requirements.txt" --timeout 300 --retries 5 --disable-pip-version-check
    if errorlevel 1 goto :fail
    echo       Registering MeloTTS package...
    "%VPY%" -m pip install -e "%SRC%" --no-deps --timeout 300 --retries 5 --disable-pip-version-check
    if errorlevel 1 echo [warn] editable install failed; the service imports melo from %SRC% directly.
) else (
    echo [4/6] MeloTTS source is not present; dependencies were installed by pip.
)

echo [5/6] Downloading unidic dictionary...
"%VPY%" -m unidic download
if errorlevel 1 echo [warn] unidic download failed (only needed for Japanese); ZH/EN should still work.

echo [6/6] Preparing service files and start script...
if not exist "%~dp0tools\melotts_server.py" goto :missing_files
copy /Y "%~dp0tools\melotts_server.py" "%TARGET%\tools\melotts_server.py" >nul
if exist "%~dp0README-MeloTTS.md" copy /Y "%~dp0README-MeloTTS.md" "%TARGET%\README.md" >nul
set "MELO_START=%TARGET%\start_melotts.bat"
set "MELO_START_B64=QGVjaG8gb2ZmDQpzZXRsb2NhbCBFbmFibGVFeHRlbnNpb25zDQpjaGNwIDY1MDAxID5udWwNCmNkIC9kICIlfmRwMCINCnNldCAiU0VMRj0lfmRwMCINCnNldCAiU0VSVkVSPSINCmZvciAlJVAgaW4gKCIlU0VMRiUuLlxCaWdGYXRGaXNoX3YyLjBcdG9vbHNcbWVsb3R0c19zZXJ2ZXIucHkiICIlU0VMRiUuLlxCaWdGYXRGaXNoXHRvb2xzXG1lbG90dHNfc2VydmVyLnB5IiAiJVNFTEYlLi5cLi5cRFNIXEJpZ0ZhdEZpc2hcdG9vbHNcbWVsb3R0c19zZXJ2ZXIucHkiICIlU0VMRiV0b29sc1xtZWxvdHRzX3NlcnZlci5weSIpIGRvIGlmIG5vdCBkZWZpbmVkIFNFUlZFUiBpZiBleGlzdCAiJSV+ZlAiIHNldCAiU0VSVkVSPSUlfmZQIg0KaWYgZGVmaW5lZCBTRVJWRVIgZ290byA6Zm91bmQNCmVjaG8gW1hdIG1lbG90dHNfc2VydmVyLnB5IG5vdCBmb3VuZC4NCmVjaG8gICAgIFJlLXJ1biBCaWdGYXRGaXNoIGluc3RhbGxfbWVsb3R0cy5iYXQgZnJvbSB0aGUgcHJvZ3JhbSBmb2xkZXIuDQpwYXVzZQ0KZXhpdCAvYiAxDQo6Zm91bmQNCnNldCAiQkxVRUZJU0hfTUVMT1RUU19IT01FPSVTRUxGJS4uIg0KZm9yICUlSSBpbiAoIiVCTFVFRklTSF9NRUxPVFRTX0hPTUUlIikgZG8gc2V0ICJCTFVFRklTSF9NRUxPVFRTX0hPTUU9JSV+ZkkiDQppZiBub3QgZGVmaW5lZCBIRl9FTkRQT0lOVCBzZXQgIkhGX0VORFBPSU5UPWh0dHBzOi8vaGYtbWlycm9yLmNvbSINCnNldCAiSEZfSE9NRT0lQkxVRUZJU0hfTUVMT1RUU19IT01FJVxjYWNoZVxodWdnaW5nZmFjZSINCnNldCAiTVBMQ09ORklHRElSPSVCTFVFRklTSF9NRUxPVFRTX0hPTUUlXGNhY2hlXG1hdHBsb3RsaWIiDQpzZXQgIlRNUD0lQkxVRUZJU0hfTUVMT1RUU19IT01FJVxjYWNoZVx0bXAiDQpzZXQgIlRFTVA9JUJMVUVGSVNIX01FTE9UVFNfSE9NRSVcY2FjaGVcdG1wIg0Kc2V0ICJQWVRIT05JT0VOQ09ESU5HPXV0Zi04Ig0KaWYgbm90IGV4aXN0ICIlQkxVRUZJU0hfTUVMT1RUU19IT01FJVxjYWNoZVx0bXAiIG1rZGlyICIlQkxVRUZJU0hfTUVMT1RUU19IT01FJVxjYWNoZVx0bXAiDQppZiBub3QgZXhpc3QgIiVCTFVFRklTSF9NRUxPVFRTX0hPTUUlXGNhY2hlXGh1Z2dpbmdmYWNlIiBta2RpciAiJUJMVUVGSVNIX01FTE9UVFNfSE9NRSVcY2FjaGVcaHVnZ2luZ2ZhY2UiDQppZiBub3QgZXhpc3QgIiVCTFVFRklTSF9NRUxPVFRTX0hPTUUlXGNhY2hlXG1hdHBsb3RsaWIiIG1rZGlyICIlQkxVRUZJU0hfTUVMT1RUU19IT01FJVxjYWNoZVxtYXRwbG90bGliIg0KZWNobyBTdGFydGluZyBNZWxvVFRTIG9uIGh0dHA6Ly8xMjcuMC4wLjE6NTAxMjMgLi4uDQplY2hvIE1vZGVsIGZpbGVzIGFyZSBkb3dubG9hZGVkIGF1dG9tYXRpY2FsbHkgb24gZmlyc3QgdXNlIChhYm91dCAyMDAgTUIpLg0KIiVCTFVFRklTSF9NRUxPVFRTX0hPTUUlXC52ZW52XFNjcmlwdHNccHl0aG9uLmV4ZSIgLXUgIiVTRVJWRVIlIiAtLWRldmljZSBjcHUgLS1ob3N0IDEyNy4wLjAuMSAtLXBvcnQgNTAxMjMgLS1sb2cgIiVCTFVFRklTSF9NRUxPVFRTX0hPTUUlXGNhY2hlXG1lbG90dHNfc2VydmVyLmxvZyINCnBhdXNl"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$b=[Convert]::FromBase64String($env:MELO_START_B64); [IO.File]::WriteAllBytes($env:MELO_START, $b)"
if not exist "%TARGET%\start_melotts.bat" goto :fail

echo.
echo ==================================================
echo   MeloTTS installed successfully
echo ==================================================
echo.
echo Start service:
echo   %TARGET%\start_melotts.bat
echo   (or use BigFatFish -^> Settings -^> Model services -^> Local services)
echo.
echo The service listens on http://127.0.0.1:50123
echo The first start automatically downloads the ZH model (about 200 MB)
echo from https://hf-mirror.com into %TARGET%\cache\huggingface.
echo Keep the service window open while using MeloTTS.
echo.
pause
exit /b 0

:no_python
echo [X] Bundled Python runtime was not found.
echo     Run this installer from the complete BigFatFish program folder.
echo     Expected: %~dp0runtime\python311\python.exe
goto :fail

:bad_python
echo [X] Bundled Python runtime has an unsupported version.
echo     Expected Python 3.11 (MeloTTS's pinned transformers 4.27.4 /
echo     tokenizers 0.13.x dependencies require 3.10-3.12).
echo     Make sure the full runtime\python311 folder is present, then retry.
goto :fail

:missing_files
echo [X] BigFatFish\tools\melotts_server.py is missing.
echo     Download the complete BigFatFish repository, not only the installer.
goto :fail

:fail
echo.
echo [X] Installation did not complete.
echo     Check the message above, then run this file again.
echo     If pip failed, check network access to pypi.org, download.pytorch.org,
echo     github.com and hf-mirror.com.
pause
exit /b 1
