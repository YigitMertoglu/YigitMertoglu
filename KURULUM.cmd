@echo off
rem GOKVATAN kurulum sihirbazi (Windows 10/11). Cift tiklayin; yonetici onayi (UAC) istenir.
rem Asil is deploy\windows\sihirbaz.ps1 icindedir; ayrintilar docs\ISTASYON_KURULUM.md.
setlocal EnableExtensions
cd /d "%~dp0"
set "GV_CMD=%~f0"
net session >nul 2>&1
if errorlevel 1 (
    powershell -NoProfile -Command "Start-Process -FilePath $env:GV_CMD -Verb RunAs" >nul 2>&1
    exit /b 0
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0deploy\windows\sihirbaz.ps1"
exit /b %errorlevel%
