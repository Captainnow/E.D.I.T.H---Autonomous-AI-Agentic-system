@echo off
rem Opens EDITH in its own window. Starts the background app first if it is not running
rem (tray icon near the clock; right-click for options).
cd /d "%~dp0"
if not defined EDITH_SELF_DEV set "EDITH_SELF_DEV=1"
if not defined EDITH_PROACTIVE set "EDITH_PROACTIVE=1"
start "" ".venv\Scripts\pythonw.exe" -m edith.edith_desktop --open
