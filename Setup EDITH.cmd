@echo off
rem One-time setup for EDITH. Safe to run again if something fails.
cd /d "%~dp0"
echo.
echo === Step 1/4: checking Node.js (needs 22 or newer) ===
where node >nul 2>nul || (echo Node.js not found. Installing with winget... & winget install --id OpenJS.NodeJS.LTS -e --accept-source-agreements --accept-package-agreements)
where node >nul 2>nul || (echo.& echo Node.js was just installed. Close this window and double-click "Setup EDITH.cmd" again. & pause & exit /b 1)
node -v
echo.
echo === Step 2/4: checking uv (Python package manager) ===
where uv >nul 2>nul || (echo uv not found. Installing with winget... & winget install --id astral-sh.uv -e --accept-source-agreements --accept-package-agreements)
where uv >nul 2>nul || (echo.& echo uv was just installed. Close this window and double-click "Setup EDITH.cmd" again. & pause & exit /b 1)
echo.
echo === Step 3/4: installing EDITH (this takes several minutes) ===
uv sync --extra desktop --extra voice --extra edith-desktop --extra browser || (echo. & echo Install failed. Take a screenshot of the error above and share it with Claude. & pause & exit /b 1)
pushd frontend
call npm install || (echo. & echo Frontend install failed. Take a screenshot of the error above and share it with Claude. & popd & pause & exit /b 1)
popd
echo.
echo === Step 4/4: your settings file ===
if not exist "%USERPROFILE%\.edith" mkdir "%USERPROFILE%\.edith"
if not exist "%USERPROFILE%\.edith\cloud-keys.env" (
  > "%USERPROFILE%\.edith\cloud-keys.env" echo # Paste your free NVIDIA key after the = sign below, then save and close Notepad.
  >> "%USERPROFILE%\.edith\cloud-keys.env" echo EDITH_PROVIDER=nvidia
  >> "%USERPROFILE%\.edith\cloud-keys.env" echo NVIDIA_API_KEY=
)
start notepad "%USERPROFILE%\.edith\cloud-keys.env"
echo.
echo Done. Paste your NVIDIA key into the Notepad window, save it,
echo then double-click "Start EDITH.cmd" to launch EDITH.
pause
