@echo off
rem Adds what EDITH's learning mode needs (msgpack + OpenCV, about 40 MB).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Install EDITH Learning.ps1"
echo.
pause
