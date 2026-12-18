@echo off
rem Stops every copy of EDITH and starts one fresh copy. Double-click, or run from PowerShell.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Restart EDITH Clean.ps1"
echo.
pause
