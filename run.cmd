@echo off
setlocal
cd /d "%~dp0"

REM  run.cmd - start kinect2ha and append everything it prints to logs\kinect2ha.log in
REM  this folder. The redirect is here so that a console and a scheduled task write the
REM  same log with no extra arguments. Nothing trims that log.

if not exist Kinect2Ha.exe (
  echo [run] not built yet. Run build.cmd first.
  exit /b 1
)
if not exist kinect2ha.conf (
  echo [run] no kinect2ha.conf. Copying the example.
  copy /y kinect2ha.conf.example kinect2ha.conf >nul
)

if not exist "%~dp0logs" mkdir "%~dp0logs"

echo. >> "%~dp0logs\kinect2ha.log"
echo ==== run.cmd start %DATE% %TIME% session=%SESSIONNAME% ==== >> "%~dp0logs\kinect2ha.log"

Kinect2Ha.exe kinect2ha.conf >> "%~dp0logs\kinect2ha.log" 2>&1
endlocal
