# Build a single-file voicefork.exe: effects, soundboard, hotkeys and the VB-CABLE
# setup. No AI voices (those stay a from-source install). Needs Python 3.10-3.13.
#   Usage:  powershell -ExecutionPolicy Bypass -File packaging\windows\build-windows.ps1
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..\..")

$py = (Get-Command py -ErrorAction SilentlyContinue)
$python = if ($py) { "py -3" } else { "python" }

& cmd /c "$python -m venv .build-venv"
& .\.build-venv\Scripts\python.exe -m pip install --upgrade pip
& .\.build-venv\Scripts\pip.exe install -r requirements.txt pyinstaller

& .\.build-venv\Scripts\pyinstaller.exe --noconfirm --clean --onefile --windowed `
  --name voicefork `
  --icon voicefork\icon.ico `
  --add-data "voicefork\icon.png;voicefork" `
  --add-data "voicefork\icon.ico;voicefork" `
  --collect-all sounddevice `
  --collect-all soundfile `
  --exclude-module torch --exclude-module torchaudio --exclude-module transformers `
  --exclude-module librosa --exclude-module faiss --exclude-module huggingface_hub `
  --exclude-module torchfcpe --exclude-module numba `
  run_voicefork.py

Write-Host "Built: dist\voicefork.exe"
