# One-time switch from the previous install to EDITH (run once; safe to run again).
# 1. stops everything started from this folder (old names included) and closes the old window
# 2. moves the Windows autostart entry over to EDITH
# 3. re-registers the Python package (new "edith" command) and rebuilds the window's files
# 4. starts EDITH, which copies your settings, keys, history and voiceprint into ~\.edith
# This file names the previous install on purpose: it has to find it.
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$log  = Join-Path $root 'install-edith.log'
"=== Install EDITH $(Get-Date -Format s) ===" | Set-Content $log
function Log($m) { $m | Tee-Object -FilePath $log -Append | Out-Host }
$py = Join-Path $root '.venv\Scripts\python.exe'
$oldName = 'Ultron'   # previous name: window title and autostart entry

Log "--- 1. Stopping the previous install ---"
Add-Type -Namespace E -Name W -MemberDefinition @'
[DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc f, IntPtr p);
public delegate bool EnumProc(IntPtr h, IntPtr p);
[DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr h, System.Text.StringBuilder s, int n);
[DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetClassName(IntPtr h, System.Text.StringBuilder s, int n);
[DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l);
'@ -ErrorAction SilentlyContinue
$script:wins = New-Object System.Collections.ArrayList
$cb = [E.W+EnumProc]{ param($h, $p)
  $t = New-Object System.Text.StringBuilder 64; $c = New-Object System.Text.StringBuilder 64
  [void][E.W]::GetWindowText($h, $t, 64); [void][E.W]::GetClassName($h, $c, 64)
  if (($t.ToString() -eq $oldName -or $t.ToString() -eq 'EDITH') -and $c.ToString() -eq 'Chrome_WidgetWin_1') { [void]$script:wins.Add($h) }
  $true }
[void][E.W]::EnumWindows($cb, [IntPtr]::Zero)
foreach ($h in $script:wins) { [void][E.W]::PostMessage($h, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero) }
Log ("Closed {0} assistant window(s)" -f $script:wins.Count)

function Get-Ours {
  Get-CimInstance Win32_Process | Where-Object {
    $_.ProcessId -ne $PID -and $_.CommandLine -and $_.CommandLine -like "*$root*" -and
    $_.Name -match '^(python|pythonw|node|cmd|uv|esbuild|edith|ultron|openjarvis-eval)\.exe$' -and
    $_.CommandLine -notmatch 'Install EDITH'
  }
}
# the watchdog first, so it does not start again what we stop
Get-Ours | Where-Object { $_.CommandLine -match '_desktop' -and $_.CommandLine -notmatch '--child' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
for ($i = 0; $i -lt 5; $i++) {
  $left = @(Get-Ours); if ($left.Count -eq 0) { break }
  $left | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
  Start-Sleep -Seconds 2
}
Log ("Still running: {0}" -f @(Get-Ours).Count)

Log "`n--- 2. Autostart ---"
$run = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
$old = (Get-ItemProperty $run -ErrorAction SilentlyContinue).$oldName
if ($old) {
  Remove-ItemProperty -Path $run -Name $oldName -ErrorAction SilentlyContinue
  $pyw = Join-Path $root '.venv\Scripts\pythonw.exe'
  Set-ItemProperty -Path $run -Name 'EDITH' -Value ('"{0}" -m edith.edith_desktop' -f $pyw)
  Log "Autostart moved to 'EDITH'"
} else { Log "No old autostart entry (nothing to move)" }

Log "`n--- 3. Python package (edith command) ---"
$uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
foreach ($c in "$env:USERPROFILE\.local\bin\uv.exe", "$env:USERPROFILE\.cargo\bin\uv.exe", "$env:LOCALAPPDATA\Microsoft\WinGet\Links\uv.exe") {
  if (-not $uv -and (Test-Path $c)) { $uv = $c }
}
Push-Location $root
if ($uv) {
  & $uv pip install -e . --no-deps --python $py 2>&1 | ForEach-Object { Log "  $_" }
} else {
  & $py -m ensurepip --upgrade 2>&1 | Out-Null
  & $py -m pip install -e . --no-deps 2>&1 | ForEach-Object { Log "  $_" }
}
Pop-Location
$check = & $py -c "import edith, edith.cli; print('edith package OK')" 2>&1
Log "  $check"
Log ("  edith.exe present: {0}" -f (Test-Path (Join-Path $root '.venv\Scripts\edith.exe')))

Log "`n--- 4. Window files (frontend build) ---"
$npm = (Get-Command npm.cmd -ErrorAction SilentlyContinue).Source
if (-not $npm -and (Test-Path 'C:\Program Files\nodejs\npm.cmd')) { $npm = 'C:\Program Files\nodejs\npm.cmd' }
if ($npm) {
  Push-Location (Join-Path $root 'frontend')
  & $npm run build 2>&1 | Select-Object -Last 8 | ForEach-Object { Log "  $_" }
  Log ("  build exit code: {0}" -f $LASTEXITCODE)
  Pop-Location
} else { Log "  npm not found: skipped (the window still runs from its source)" }

Log "`n--- 5. Starting EDITH ---"
Start-Process -FilePath (Join-Path $root 'Start EDITH.cmd') -WorkingDirectory $root -WindowStyle Hidden
$ok = $false
for ($i = 0; $i -lt 150; $i++) {
  Start-Sleep -Seconds 2
  try { if ((Invoke-WebRequest 'http://127.0.0.1:8000/health' -UseBasicParsing -TimeoutSec 2).StatusCode -eq 200) { $ok = $true; break } } catch {}
}
Log ("Backend up: {0} (after ~{1} s)" -f $ok, (($i + 1) * 2))
Log ("Data folder: {0} exists: {1}" -f (Join-Path $env:USERPROFILE '.edith'), (Test-Path (Join-Path $env:USERPROFILE '.edith')))
Log "=== done $(Get-Date -Format s) ==="
