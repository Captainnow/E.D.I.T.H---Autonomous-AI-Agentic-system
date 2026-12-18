# Installs EDITH's cloned-voice engine (Chatterbox, then F5-TTS) on the GPU, in its own
# Python (.venv-voice) so EDITH's main environment is never touched. Safe to run again.
# Log: install-voice.log next to this file. Download: about 4-6 GB.
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$log  = Join-Path $root 'install-voice.log'
"=== Install EDITH voice $(Get-Date -Format s) ===" | Set-Content $log
function Log($m) { $m | Tee-Object -FilePath $log -Append | Out-Host }
$venv = Join-Path $root '.venv-voice'
$py   = Join-Path $venv 'Scripts\python.exe'
$home_ = Join-Path $env:USERPROFILE '.edith'

Log "--- 1. GPU ---"
$smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
if ($smi) { & nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader 2>&1 | ForEach-Object { Log "  $_" } }
else { Log "  nvidia-smi not found: the voice will run on the CPU (slow)" }

Log "`n--- 2. Python for the voice (.venv-voice, Python 3.11) ---"
$uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
foreach ($c in "$env:USERPROFILE\.local\bin\uv.exe", "$env:USERPROFILE\.cargo\bin\uv.exe", "$env:LOCALAPPDATA\Microsoft\WinGet\Links\uv.exe") {
  if (-not $uv -and (Test-Path $c)) { $uv = $c }
}
if (-not $uv) { Log "  uv not found. Run 'Setup EDITH.cmd' first."; exit 1 }
if (-not (Test-Path $py)) { & $uv venv --python 3.11 $venv 2>&1 | ForEach-Object { Log "  $_" } }

Log "`n--- 3. PyTorch (CUDA) + Chatterbox ---"
$idx = 'https://download.pytorch.org/whl/cu126'
& $uv pip install --python $py chatterbox-tts soundfile --extra-index-url $idx --index-strategy unsafe-best-match 2>&1 |
  Select-Object -Last 15 | ForEach-Object { Log "  $_" }

Log "`n--- 4. F5-TTS (backup engine; skipped if it clashes) ---"
& $uv pip install --python $py f5-tts --extra-index-url $idx --index-strategy unsafe-best-match --dry-run 2>&1 | Out-Null
if ($LASTEXITCODE -eq 0) {
  & $uv pip install --python $py f5-tts --extra-index-url $idx --index-strategy unsafe-best-match 2>&1 | Select-Object -Last 5 | ForEach-Object { Log "  $_" }
} else { Log "  F5-TTS would change Chatterbox's packages: skipped" }

Log "`n--- 5. Check ---"
& $py -c "import torch, chatterbox; print('torch', torch.__version__, 'cuda', torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else '')" 2>&1 | ForEach-Object { Log "  $_" }

Log "`n--- 6. Speech detector (Silero VAD, 2 MB) ---"
$models = Join-Path $home_ 'models'
New-Item -ItemType Directory -Path $models -Force | Out-Null
$vad = Join-Path $models 'silero_vad.onnx'
if (-not (Test-Path $vad)) {
  try { Invoke-WebRequest 'https://raw.githubusercontent.com/snakers4/silero-vad/master/src/silero_vad/data/silero_vad.onnx' -OutFile $vad -UseBasicParsing; Log "  downloaded" }
  catch { Log "  download failed: $($_.Exception.Message) (EDITH uses the energy detector)" }
} else { Log "  already there" }

Log "`n--- 7. Model download + speed test ---"
$ref = Join-Path $home_ 'voices\edith_ref.wav'
$test = @"
import time, torch
from chatterbox.tts import ChatterboxTTS
dev = 'cuda' if torch.cuda.is_available() else 'cpu'
t = time.time(); m = ChatterboxTTS.from_pretrained(device=dev); print('model loaded in %.0f s on %s' % (time.time() - t, dev))
import os
ref = r'$ref'
kw = dict(audio_prompt_path=ref) if os.path.isfile(ref) else {}
t = time.time()
with torch.inference_mode(), torch.autocast('cuda', dtype=torch.float16, enabled=dev == 'cuda'):
    w = m.generate('All system diagnostics are green, and my interface is online.', exaggeration=0.35, cfg_weight=0.5, **kw)
took = time.time() - t; dur = w.shape[-1] / m.sr
print('one sentence: %.1f s to make %.1f s of speech (%.2fx real time)' % (took, dur, took / dur))
if dev == 'cuda': print('GPU memory used: %.1f GB' % (torch.cuda.max_memory_allocated() / 1e9))
"@
& $py -c $test 2>&1 | Select-Object -Last 6 | ForEach-Object { Log "  $_" }
Log "=== done $(Get-Date -Format s) ==="
