@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title MaixCAM Preview Diagnostic

echo ============================================================
echo   MaixCAM real-time preview diagnostic
echo ============================================================
echo.

if not exist "%~dp0bin\ffplay.exe" (
  echo ERROR: bin\ffplay.exe was not found.
  echo Run run_source_windows.bat once to prepare FFmpeg and FFplay.
  echo.
  pause
  exit /b 2
)

echo Select a test:
echo   1. Local relay while the main app is recording
echo   2. Direct MaixCAM stream while main-app recording is paused
echo.
choice /c 12 /n /m "Enter 1 or 2: "
if errorlevel 2 goto DIRECT_TEST

:RELAY_TEST
echo.
echo Keep the main app RECORDING, but close its FFplay preview window.
echo This test reads the local MPEG-TS relay on UDP port 23888.
echo.
set "STREAM_URL=udp://127.0.0.1:23888?fifo_size=1000000&overrun_nonfatal=1"
"%~dp0bin\ffplay.exe" -hide_banner -loglevel info -rw_timeout 5000000 -fflags nobuffer -flags low_delay -framedrop -probesize 131072 -analyzeduration 500000 -alwaysontop -left 40 -top 40 -window_title "MaixCAM Local Relay Test" -x 960 -y 540 -autoexit -an -f mpegts "%STREAM_URL%"
set "EXIT_CODE=%ERRORLEVEL%"
goto RESULT

:DIRECT_TEST
echo.
echo In the main app, click Pause Recording and close its FFplay window.
echo Also close every browser page showing /stream.
echo.
set "MAIXCAM_IP=%~1"
if not defined MAIXCAM_IP set /p "MAIXCAM_IP=Enter the actual MaixCAM IP, for example 192.168.43.20: "
if not defined MAIXCAM_IP (
  echo No IP was entered.
  pause
  exit /b 3
)
set "STREAM_URL=http://%MAIXCAM_IP%:8000/stream"
echo.
echo Opening: %STREAM_URL%
echo.
"%~dp0bin\ffplay.exe" -hide_banner -loglevel info -rw_timeout 5000000 -fflags nobuffer -flags low_delay -framedrop -probesize 131072 -analyzeduration 500000 -alwaysontop -left 40 -top 40 -window_title "MaixCAM Direct Preview Test" -x 960 -y 540 -autoexit -an "%STREAM_URL%"
set "EXIT_CODE=%ERRORLEVEL%"

:RESULT
echo.
echo FFplay exit code: %EXIT_CODE%
echo Save this window output and the newest logs\ffmpeg_*.log / logs\ffplay_*.log if the video is still blank.
echo.
pause
exit /b %EXIT_CODE%
