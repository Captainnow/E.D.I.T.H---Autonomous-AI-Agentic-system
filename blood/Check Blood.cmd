@echo off
title Check EDITH in Blood
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist edith.exe (
  echo edith.exe is missing. See PORTING.md to build it.
  pause
  exit /b 1
)
echo Asking the Blood and the Python versions the same questions...
"..\.venv\Scripts\python.exe" tools\compare.py 3000 > check-result.txt 2>&1
if errorlevel 1 (echo NOT the same. Details are in blood\check-result.txt) else (echo All the same: 0 different answers.)
type check-result.txt | findstr /c:"compared"
pause
