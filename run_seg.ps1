$ErrorActionPreference = "Stop"
$exe = if ($env:TPS_PYTHON) { $env:TPS_PYTHON } else { "D:\Comfy-Desktop\ComfyUI-Installs\ComfyUI\standalone-env\python.exe" }
& $exe -X utf8 -B (Join-Path $PSScriptRoot "run_seg.py") @args
exit $LASTEXITCODE
