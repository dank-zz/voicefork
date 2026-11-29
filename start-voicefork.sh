#!/usr/bin/env bash
# Voicefork launcher for Linux. First run creates a .venv and installs the app;
# after that it just starts. AI voices are optional (see requirements-ai.txt).
set -e
cd "$(dirname "$0")"

PY=python3
if ! command -v "$PY" >/dev/null 2>&1; then
  echo "Python 3 is required. Debian/Ubuntu: sudo apt install python3 python3-venv  |  Arch: sudo pacman -S python"
  exit 1
fi

if [ ! -d .venv ]; then
  echo "First-time setup: creating a virtual environment and installing Voicefork..."
  "$PY" -m venv .venv
  # shellcheck disable=SC1091
  . .venv/bin/activate
  python -m pip install --upgrade pip
  pip install -r requirements.txt
  echo "Done. (For AI voices later: pip install -r requirements-ai.txt )"
else
  # shellcheck disable=SC1091
  . .venv/bin/activate
fi

exec python -m voicefork gui "$@"
