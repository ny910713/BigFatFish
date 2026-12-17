@echo off
cd /d "%~dp0"
if exist "BigFatFish.exe" (
    start "" "BigFatFish.exe"
    exit /b 0
)
if exist "dist\Big fat fish\Big fat fish.exe" (
    cd /d "dist\Big fat fish"
    start "" "Big fat fish.exe"
    exit /b 0
)
echo BigFatFish.exe not found. Run tools\build_release.ps1 first.
pause
exit /b 1
