@echo off
setlocal
cd /d "%~dp0"
echo ============================================================
echo   MaixCAM AutoRecorder - Windows x64 Build
echo ============================================================
echo.
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\build_windows.ps1"
if errorlevel 1 (
  echo.
  echo BUILD FAILED. Read the error above.
  pause
  exit /b 1
)
echo.
pause
