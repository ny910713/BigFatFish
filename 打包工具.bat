@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set "PYTHONIOENCODING=utf-8"
set "PY=C:\Users\Lee\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
if not exist "%PY%" set "PY=python"
if "%~1"=="" (
  "%PY%" "%~dp0tools\android_packager.py" --gui
) else (
  "%PY%" "%~dp0tools\android_packager.py" %*
)
if errorlevel 1 pause
endlocal
