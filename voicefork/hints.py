"""Platform-specific wording for messages that tell the user how to fix something.

The app used to say "start it with Start Voicefork.bat" and "run .venv\\Scripts\\python -m pip ...".
Those commands don't exist on Linux, so the texts come from here.
"""
from __future__ import annotations

import sys

WINDOWS = sys.platform == "win32"

LAUNCHER = "Start Voicefork.bat" if WINDOWS else "start-voicefork.sh"
FIX_AI = "fix_ai.bat" if WINDOWS else "fix_ai.sh"
VENV_PYTHON = ".venv\\Scripts\\python" if WINDOWS else ".venv/bin/python"


def pip_install(package: str) -> str:
    """The command that installs `package` into Voicefork's own environment."""
    return f"{VENV_PYTHON} -m pip install {package}"
