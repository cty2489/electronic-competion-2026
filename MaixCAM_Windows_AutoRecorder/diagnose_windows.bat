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
  pause
  exit /b 1
)
%PYTHON% "%~dp0main.py" --diagnose
echo.
pause
