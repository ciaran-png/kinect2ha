@echo off
setlocal
cd /d "%~dp0"

REM  build.cmd - compile kinect2ha with the compiler that is already on the machine.
REM  No Visual Studio, no .NET SDK, no NuGet.

set "CSC=C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC%" (
  echo [build] in-box csc.exe not found at %CSC%
  echo [build] .NET Framework 4.x is missing. It is part of Windows 10 and 11.
  exit /b 1
)

set "SDK=%KINECTSDK20_DIR%"
if "%SDK%"=="" set "SDK=C:\Program Files\Microsoft SDKs\Kinect\v2.0_1409\"
set "ASM=%SDK%Assemblies\Microsoft.Kinect.dll"
if not exist "%ASM%" set "ASM=%SDK%\Assemblies\Microsoft.Kinect.dll"

if not exist "%ASM%" (
  echo [build] Microsoft.Kinect.dll not found. Expected under:
  echo         C:\Program Files\Microsoft SDKs\Kinect\v2.0_1409\Assemblies\
  echo [build] Install the Kinect for Windows SDK 2.0 first, then reopen this prompt so
  echo         KINECTSDK20_DIR is in the environment.
  exit /b 2
)

echo [build] compiler : %CSC%
echo [build] assembly  : %ASM%

"%CSC%" /nologo /target:exe /platform:x64 /optimize+ /out:Kinect2Ha.exe /r:"%ASM%" src\Kinect2Ha.cs
if errorlevel 1 (
  echo [build] FAILED
  exit /b 3
)

echo [build] ok -^> Kinect2Ha.exe
echo [build] next: run.cmd. It copies kinect2ha.conf.example to kinect2ha.conf if there is none
echo         and starts with dry_run = true, which publishes nothing. To publish, put
echo         user:pass on one line in mqtt_creds.txt and set dry_run = false.
endlocal
