@echo off
cd /d "%~dp0dist\Big fat fish"
if not exist "Big fat fish.exe" (
    echo Big fat fish.exe not found.
    pause
    exit /b 1
)
start "" "Big fat fish.exe"
