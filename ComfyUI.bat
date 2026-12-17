@echo off
setlocal
chcp 65001 >nul
title BigFatFish - ComfyUI

cd /d "%~dp0"
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\comfyui\install_comfyui.ps1" %*
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" pause
exit /b %RC%
