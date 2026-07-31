@echo off
setlocal
cd /d "%~dp0"
set "PYTHON="
where py.exe >nul 2>nul
if not errorlevel 1 (
  py.exe -3-64 -c "import struct, sys; assert sys.version_info >= (3, 10); assert struct.calcsize('P') * 8 == 64" >nul 2>nul
  if not errorlevel 1 set "PYTHON=py.exe -3-64"
)
if not defined PYTHON (
  where python.exe >nul 2>nul
  if not errorlevel 1 (
    python.exe -c "import struct, sys; assert sys.version_info >= (3, 10); assert struct.calcsize('P') * 8 == 64" >nul 2>nul
    if not errorlevel 1 set "PYTHON=python.exe"
  )
)
if not defined PYTHON (
  echo 64-bit Python 3.10 or newer was not found.
  echo Install 64-bit Python, enable PATH, then run this file again.
  pause
  exit /b 1
)
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\prepare_ffmpeg.ps1" -ProjectRoot "%~dp0."
if errorlevel 1 (
  echo FFmpeg preparation failed.
  pause
  exit /b 1
)
%PYTHON% "%~dp0main.py"
if errorlevel 1 pause
