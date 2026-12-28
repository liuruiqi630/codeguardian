@echo off
setlocal
chcp 65001 >nul
title CodeGuardian Startup
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*
if errorlevel 1 (
    echo.
    echo CodeGuardian startup failed. Check the message above.
    pause
)
