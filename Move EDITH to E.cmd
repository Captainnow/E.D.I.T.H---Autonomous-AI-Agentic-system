@echo off
rem Frees space on C: and moves EDITH to E:\E.D.I.T.H. Asks before every step.
rem Runs from a temporary copy, because this folder itself is what gets moved.
copy /y "%~dp0Move EDITH to E.ps1" "%TEMP%\move-edith.ps1" >nul
cd /d "%TEMP%"
start "Move EDITH to E" powershell -NoProfile -ExecutionPolicy Bypass -File "%TEMP%\move-edith.ps1"
