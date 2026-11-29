#!/usr/bin/env bash
# Build a single-file `voicefork` binary: effects, soundboard, hotkeys and the
# virtual-mic setup. No AI voices (those stay a from-source install). At runtime
# the binary still needs the system PortAudio + libsndfile:
#   Debian/Ubuntu: sudo apt install libportaudio2 libsndfile1
#   Arch:          sudo pacman -S --needed portaudio libsndfile
set -e
cd "$(dirname "$0")/../.."   # repo root

PY=${PYTHON:-python3}
"$PY" -m venv .build-venv
# shellcheck disable=SC1091
. .build-venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt pyinstaller

pyinstaller --noconfirm --clean --onefile \
  --name voicefork \
  --add-data "voicefork/icon.png:voicefork" \
  --add-data "voicefork/icon.ico:voicefork" \
  --collect-all sounddevice \
  --collect-all soundfile \
  --exclude-module torch --exclude-module torchaudio --exclude-module transformers \
  --exclude-module librosa --exclude-module faiss --exclude-module huggingface_hub \
  --exclude-module torchfcpe --exclude-module numba \
  run_voicefork.py

echo "Built: dist/voicefork"
