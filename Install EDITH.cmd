@echo off
rem One-time switch to EDITH: stops the old copy, updates autostart, re-registers and starts EDITH.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Install EDITH.ps1"
echo.
pause
