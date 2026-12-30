# Stops every running copy of EDITH (and old OpenJarvis/OmniRoute leftovers), clears stale
# state, then starts ONE fresh EDITH. Log: %USERPROFILE%\.edith\clean-restart.log
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$cfg  = Join-Path $env:USERPROFILE '.edith'
$log  = Join-Path $cfg 'clean-restart.log'
"=== Clean restart $(Get-Date -Format s) ===" | Set-Content $log
function Log($m) { $m | Tee-Object -FilePath $log -Append | Out-Host }

$exe = 'python.exe','pythonw.exe','edith.exe','jarvis.exe','node.exe','cmd.exe','uv.exe','esbuild.exe','omniroute.exe'
function Get-EdithProcs {
  Get-CimInstance Win32_Process | Where-Object {
    $_.ProcessId -ne $PID -and ($exe -contains $_.Name.ToLower()) -and $_.CommandLine -and
    # anything started from this folder, plus known leftovers elsewhere
    ($_.CommandLine -like "*$root*" -or $_.CommandLine -match 'E\.D\.I\.T\.H|edith\.cli|edith_desktop|edith\.exe|openjarvis|jarvis(\.exe)?["\s]|omniroute') -and
    $_.CommandLine -notmatch 'Restart EDITH Clean'
  }
}
function Get-HudWindows {
  Add-Type -Namespace U -Name W -MemberDefinition @'
[DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc f, IntPtr p);
public delegate bool EnumProc(IntPtr h, IntPtr p);
[DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr h, System.Text.StringBuilder s, int n);
[DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetClassName(IntPtr h, System.Text.StringBuilder s, int n);
[DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l);
'@ -ErrorAction SilentlyContinue
  $script:found = New-Object System.Collections.ArrayList
  $cb = [U.W+EnumProc]{ param($h, $p)
    $t = New-Object System.Text.StringBuilder 64; $c = New-Object System.Text.StringBuilder 64
    [void][U.W]::GetWindowText($h, $t, 64); [void][U.W]::GetClassName($h, $c, 64)
    if ($t.ToString() -eq 'EDITH' -and $c.ToString() -eq 'Chrome_WidgetWin_1') { [void]$script:found.Add($h) }
    $true }
  [void][U.W]::EnumWindows($cb, [IntPtr]::Zero)
  return ,$script:found
}

Log "`n--- 1. What is running now ---"
$before = @(Get-EdithProcs)
foreach ($p in $before) { $cl = $p.CommandLine -replace '\s+', ' '; Log ("PID {0,-6} {1,-12} {2}" -f $p.ProcessId, $p.Name, $cl.Substring(0, [Math]::Min(180, $cl.Length))) }
Log ("EDITH-related processes: {0}" -f $before.Count)
$desk = @($before | Where-Object { $_.CommandLine -match 'edith_desktop' -and $_.CommandLine -notmatch '--child' }).Count
$srv  = @($before | Where-Object { $_.CommandLine -match 'edith\.cli.*serve' }).Count
$vite = @($before | Where-Object { $_.Name -eq 'node.exe' -and $_.CommandLine -match 'vite' }).Count
Log "Desktop apps: $desk   API servers: $srv   HUD web servers (vite): $vite"
$huds = Get-HudWindows
Log ("EDITH HUD windows open: {0}" -f $huds.Count)
foreach ($port in 8000, 5173, 20128, 11434) {
  $c = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($c) { Log "Port $port in use by PID $($c.OwningProcess) ($((Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue).ProcessName))" } else { Log "Port $port free" }
}
$run = Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -ErrorAction SilentlyContinue
foreach ($n in 'EDITH','OpenJarvis','Jarvis') { if ($run.$n) { Log "Autostart entry '$n': $($run.$n)" } }
Get-ScheduledTask -ErrorAction SilentlyContinue | Where-Object { $_.TaskName -match 'edith|jarvis' } | ForEach-Object { Log "Scheduled task: $($_.TaskPath)$($_.TaskName) [$($_.State)]" }

Log "`n--- 2. Stopping everything ---"
foreach ($h in $huds) { [void][U.W]::PostMessage($h, 0x0010, [IntPtr]::Zero, [IntPtr]::Zero) }   # WM_CLOSE
# the watchdog first, so it does not restart what we stop
$before | Where-Object { $_.CommandLine -match '_desktop' -and $_.CommandLine -notmatch '--child' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
for ($i = 0; $i -lt 4; $i++) {
  $left = @(Get-EdithProcs); if ($left.Count -eq 0) { break }
  $left | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
  Start-Sleep -Seconds 2
}
$left = @(Get-EdithProcs)
Log ("Still running after stop: {0}" -f $left.Count)
foreach ($p in $left) { Log ("  could not stop PID {0} {1}" -f $p.ProcessId, $p.Name) }

Log "`n--- 3. Clearing stale state ---"
$stale = Join-Path $cfg ('_stale_' + (Get-Date -Format 'yyyyMMdd_HHmmss'))
New-Item -ItemType Directory -Path $stale -Force | Out-Null
foreach ($f in 'server.json','server.pid','server.lock','server.identity.json','frontend.json','frontend.lock') {
  $p = Join-Path $cfg $f; if (Test-Path $p) { Move-Item $p $stale -Force; Log "moved $f" }
}
$prov = (Get-Content (Join-Path $cfg 'cloud-keys.env') | Where-Object { $_ -match '^EDITH_PROVIDER=|^EDITH_BRAIN_MODEL=' }) -join ', '
Log "Brain settings: $prov"

Log "`n--- 4. Starting ONE EDITH ---"
Start-Process -FilePath (Join-Path $root 'Start EDITH.cmd') -WorkingDirectory $root -WindowStyle Hidden
$ok = $false
for ($i = 0; $i -lt 150; $i++) {
  Start-Sleep -Seconds 2
  try { if ((Invoke-WebRequest 'http://127.0.0.1:8000/health' -UseBasicParsing -TimeoutSec 2).StatusCode -eq 200) { $ok = $true; break } } catch {}
}
Log ("API server up: {0} (after ~{1} s)" -f $ok, (($i + 1) * 2))
Start-Sleep -Seconds 20
$after = @(Get-EdithProcs)
$desk = @($after | Where-Object { $_.CommandLine -match 'edith_desktop' -and $_.CommandLine -notmatch '--child' }).Count
$srv  = @($after | Where-Object { $_.CommandLine -match 'edith\.cli.*serve' }).Count
$vite = @($after | Where-Object { $_.Name -eq 'node.exe' -and $_.CommandLine -match 'vite' }).Count
Log "`n--- 5. After restart ---"
Log "Desktop apps: $desk   API servers: $srv   HUD web servers (vite): $vite   HUD windows: $((Get-HudWindows).Count)"
Log "=== done $(Get-Date -Format s) ==="
