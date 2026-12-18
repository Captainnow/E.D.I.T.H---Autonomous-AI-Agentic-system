# Adds what EDITH's learning mode needs to EDITH's own Python (.venv): msgpack (the
# .eskill format) and OpenCV (finding learned controls by picture). About 40 MB.
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$log  = Join-Path $root 'install-learning.log'
"=== Install EDITH learning $(Get-Date -Format s) ===" | Set-Content $log
function Log($m) { $m | Tee-Object -FilePath $log -Append | Out-Host }
$py = Join-Path $root '.venv\Scripts\python.exe'
$uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
foreach ($c in "$env:USERPROFILE\.local\bin\uv.exe", "$env:USERPROFILE\.cargo\bin\uv.exe", "$env:LOCALAPPDATA\Microsoft\WinGet\Links\uv.exe") {
  if (-not $uv -and (Test-Path $c)) { $uv = $c }
}
if (-not $uv) { Log "uv not found. Run 'Setup EDITH.cmd' first."; exit 1 }
& $uv pip install --python $py "msgpack>=1.0" "opencv-python-headless>=4.9" 2>&1 | Select-Object -Last 6 | ForEach-Object { Log "  $_" }
& $py -c "import msgpack, cv2; print('learning mode ready: msgpack', msgpack.version, 'opencv', cv2.__version__)" 2>&1 | ForEach-Object { Log "  $_" }
Log "=== done $(Get-Date -Format s) ==="
