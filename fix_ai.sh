#!/usr/bin/env bash
# Repair the AI install and download the female starter voices (CPU or NVIDIA build of PyTorch).
cd "$(dirname "${BASH_SOURCE[0]}")" || exit 1
if [ -x .venv/bin/python ]; then
    exec .venv/bin/python fix_ai.py
fi
exec python3 fix_ai.py
