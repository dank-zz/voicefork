@echo off
rem Install AI voice support (PyTorch + RVC deps) into Voicefork's bundled Python.
rem Shipped inside the install folder; run any time to add or repair AI voices.
rem Effects and the soundboard work without this; only AI voices need it.
setlocal
cd /d "%~dp0"
set "PY=%~dp0python\python.exe"
if not exist "%PY%" (
    echo Could not find Voicefork's Python at "%PY%".
    echo Run this from inside the Voicefork install folder.
    pause
    exit /b 1
)

echo  Voicefork - AI voice support
echo  ----------------------------
echo  This downloads PyTorch and the voice models (about 3 GB) and can take a while.
echo.

where nvidia-smi >nul 2>nul
if %errorlevel%==0 (
    echo  NVIDIA GPU detected: installing the CUDA build.
    "%PY%" -m pip install --no-warn-script-location torch==2.7.1 torchaudio==2.7.1 --index-url https://download.pytorch.org/whl/cu128 || goto fail
) else (
    echo  No NVIDIA GPU detected: installing the CPU build (Laptop mode).
    "%PY%" -m pip install --no-warn-script-location torch==2.7.1 torchaudio==2.7.1 --index-url https://download.pytorch.org/whl/cpu || goto fail
)

"%PY%" -m pip install --no-warn-script-location -r "%~dp0requirements-ai.txt" || goto fail

echo.
echo  Done. Open Voicefork and pick an AI voice.
pause
exit /b 0

:fail
echo.
echo  AI install failed. Check your internet connection and run this again.
pause
exit /b 1
