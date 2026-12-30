# Frees space on C: and moves EDITH to E:\E.D.I.T.H.
#
# The old place, %USERPROFILE%\E.D.I.T.H, becomes a link to the new one, so shortcuts,
# autostart, git and Python keep working unchanged. Your settings, keys and history stay
# in %USERPROFILE%\.edith: that folder is private to your Windows account, E: is not.
# The old copy is deleted only after EDITH has started from E: and you type DELETE.
param(
  [string]$Root = (Join-Path $env:USERPROFILE 'E.D.I.T.H'),
  [string]$Dest = 'E:\E.D.I.T.H',
  [string]$Data = (Join-Path $env:USERPROFILE '.edith')
)
$ErrorActionPreference = 'Stop'
$old = "${Root}_old"

function Size($path) {
  if (-not (Test-Path -LiteralPath $path)) { return 0 }
  $sum = (Get-ChildItem -LiteralPath $path -Recurse -Force -File -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum
  if ($sum) { [math]::Round($sum / 1GB, 2) } else { 0 }
}
function Is-Link($path) {
  $i = Get-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
  [bool]($i -and ($i.Attributes -band [IO.FileAttributes]::ReparsePoint))
}
function Finish($text) { Write-Host "`n$text"; [void](Read-Host "`nPress Enter to close"); exit }
function Edith-Procs {
  $exe = 'python.exe','pythonw.exe','edith.exe','node.exe','cmd.exe','esbuild.exe'
  Get-CimInstance Win32_Process | Where-Object {
    $_.ProcessId -ne $PID -and $_.CommandLine -and $_.CommandLine -notmatch 'move-edith|Move EDITH' -and (
      (($exe -contains $_.Name.ToLower()) -and $_.CommandLine -match 'E\.D\.I\.T\.H|edith\.cli|edith_desktop') -or
      ($_.Name -eq 'msedge.exe' -and $_.CommandLine -match '\.edith\\hud-profile'))   # only her own window
  }
}
function Stop-Edith {
  Write-Host 'Stopping EDITH...'
  # the desktop app first: it starts the others again
  Edith-Procs | Where-Object { $_.CommandLine -match 'edith_desktop' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
  for ($i = 0; $i -lt 5; $i++) {
    $left = @(Edith-Procs); if ($left.Count -eq 0) { return }
    $left | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Seconds 2
  }
  if (@(Edith-Procs).Count) { Finish 'EDITH could not be stopped. Nothing was changed. Restart Windows and try again.' }
}
function Copy-Tree($from, $to) { & robocopy $from $to /E /XJ /COPY:DAT /DCOPY:DAT /R:1 /W:1 /MT:8 /NFL /NDL /NP | Out-Host; $LASTEXITCODE }
function Compare-Tree($from, $to) { & robocopy $from $to /E /XJ /L /R:0 /W:0 /NFL /NDL /NJH /NJS /NP | Out-Null; $LASTEXITCODE }
function Link-Tree($link, $target) { & cmd /c mklink /J "$link" "$target" | Out-Null; $LASTEXITCODE }
function Unlink-Tree($link) { & cmd /c rmdir "$link" }
function Delete-Tree($path) { & cmd /c rmdir /s /q "$path" }   # does not follow links
function Start-Edith { Start-Process -FilePath (Join-Path $Root 'Start EDITH.cmd') -WorkingDirectory $Root -WindowStyle Hidden }
function Edith-Up {
  try { (Invoke-WebRequest 'http://127.0.0.1:8000/health' -UseBasicParsing -TimeoutSec 2).StatusCode -eq 200 } catch { $false }
}
function Offer-Delete {
  $gb = Size $old
  Write-Host "`nThe old copy is still in $old ($gb GB)."
  Write-Host 'Try EDITH first: talk to her and open an app. Deleting the old copy cannot be undone.'
  if ((Read-Host 'Type DELETE to delete the old copy, or press Enter to keep it for now') -ceq 'DELETE') {
    Delete-Tree $old
    if (Test-Path -LiteralPath $old) { Finish "Some files are still in use. Delete $old yourself after a restart." }
    Finish "Done. $gb GB freed on C:, and EDITH now lives in $Dest."
  }
  Finish 'Kept. Run this again any time to delete the old copy.'
}

# ---- already moved? ----
if (Is-Link $Root) {
  if (Test-Path -LiteralPath $old) { Offer-Delete }
  Finish "EDITH already lives in $Dest."
}
if (-not (Test-Path -LiteralPath (Join-Path $Root 'src\edith'))) { Finish "EDITH was not found in $Root." }

# ---- 1. leftovers ----
$junk = @('self-dev\jobs', 'desktop-services.log.1',
  'hud-profile\component_crx_cache', 'hud-profile\extensions_crx_cache', 'hud-profile\ProvenanceData',
  'hud-profile\BrowserMetrics', 'hud-profile\GPUPersistentCache', 'hud-profile\ShaderCache',
  'hud-profile\Default\Cache', 'hud-profile\Default\Code Cache', 'hud-profile\Default\GPUCache'
) | ForEach-Object { Join-Path $Data $_ } | Where-Object { Test-Path -LiteralPath $_ }
if ($junk) {
  Write-Host '=== Step 1: leftovers on C: ==='
  $junk | ForEach-Object { '{0,6} GB  {1}' -f (Size $_), $_ | Out-Host }
  Write-Host 'These are the unfinished copies from old self-dev jobs, an old log and browser caches.'
  Write-Host 'Your settings, keys, history and voice are not in this list.'
  if ((Read-Host 'Type YES to delete them for good, or press Enter to keep them') -ceq 'YES') {
    Stop-Edith
    foreach ($p in $junk) { Remove-Item -LiteralPath $p -Recurse -Force -ErrorAction SilentlyContinue }
    Write-Host 'Deleted.'
  }
}

# ---- 2. the move ----
Write-Host "`n=== Step 2: move EDITH to $Dest ==="
$need = Size $Root
$drive = New-Object IO.DriveInfo ([IO.Path]::GetPathRoot($Dest))
if (-not $drive.IsReady -or $drive.DriveFormat -ne 'NTFS') { Finish 'E: is not a ready NTFS drive, so EDITH stays on C:.' }
$free = [math]::Round($drive.AvailableFreeSpace / 1GB, 1)
Write-Host "EDITH's folder is $need GB. E: has $free GB free."
if ($free -lt $need * 1.2 + 1) { Finish 'There is not enough space on E:. Nothing was moved.' }
if (Test-Path -LiteralPath $old) { Finish "$old already exists. Rename or remove it first. Nothing was moved." }
if ((Test-Path -LiteralPath $Dest) -and -not (Test-Path -LiteralPath (Join-Path $Dest '.edith-moving')) -and @(Get-ChildItem -LiteralPath $Dest -Force).Count) {
  Finish "$Dest is not empty. Nothing was moved."
}
Write-Host 'Close the Claude app and any editor or terminal that has the EDITH folder open.'
if ((Read-Host 'Type MOVE to start (a few minutes), or press Enter to stop') -cne 'MOVE') { Finish 'Nothing was moved.' }
Stop-Edith
New-Item -ItemType Directory -Force -Path $Dest | Out-Null
$mark = Join-Path $Dest '.edith-moving'   # an interrupted copy can be continued
Set-Content -LiteralPath $mark 'copying'
if ((Copy-Tree $Root $Dest) -ge 8) { Finish 'Copying failed. EDITH is unchanged on C:. Run this again to continue.' }
if ((Compare-Tree $Root $Dest) -band 13) { Finish 'The copy does not match. EDITH is unchanged on C:. Run this again to continue.' }

try { Rename-Item -LiteralPath $Root -NewName (Split-Path $old -Leaf) }
catch { Finish "Another program is using $Root (often the Claude app). Close it and run this again; the copy is already done. EDITH is unchanged on C:." }
$ErrorActionPreference = 'Continue'   # from here a warning must not stop half-way
function Undo($why) {
  Stop-Edith
  Set-Content -LiteralPath $mark 'copying'
  if (Is-Link $Root) { Unlink-Tree $Root }
  Rename-Item -LiteralPath $old -NewName (Split-Path $Root -Leaf)
  if (-not (Test-Path -LiteralPath $Root)) { Finish "$why Please rename $old back to E.D.I.T.H yourself." }
  Finish "$why Everything is back on C: as before."
}
if ((Link-Tree $Root $Dest) -ne 0) { Undo 'The link could not be made.' }
$where = & (Join-Path $Root '.venv\Scripts\python.exe') -c 'import edith; print(edith.__file__)' 2>$null
if ($LASTEXITCODE -ne 0 -or -not $where) { Undo 'EDITH did not load from E:.' }
Remove-Item -LiteralPath $mark -Force
& git -C $Root worktree prune 2>$null

Write-Host "`nStarting EDITH from E: (up to 5 minutes the first time)..."
Start-Edith
for ($i = 0; $i -lt 150 -and -not (Edith-Up); $i++) { Start-Sleep -Seconds 2 }
if (-not (Edith-Up)) { Undo 'EDITH did not start from E:.' }
Write-Host 'EDITH is running from E:.'
Offer-Delete
