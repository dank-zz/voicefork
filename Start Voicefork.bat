@echo off
rem Double-click to run Voicefork. First run sets everything up, 5-15 min with AI voices.
setlocal
cd /d "%~dp0"
title Voicefork
set "ROOT=%~dp0"
set "VPY=%ROOT%.venv\Scripts\python.exe"

rem .venv\.ready holds the package lists it was set up with. A newer version with
rem different lists re-runs the install, which is quick: pip skips what is already there.
copy /b /y "%ROOT%requirements.txt"+"%ROOT%requirements-ai.txt" "%TEMP%\voicefork-req.txt" >nul

rem An environment made with an unsupported Python, for example 3.13 from an older launcher,
rem can never install the AI packages. Throw it away and make a new one below.
if exist "%VPY%" call :checkvenv

set "READY="
if exist "%VPY%" if exist "%ROOT%.venv\.ready" set "READY=1"
if defined READY (
    fc /b "%TEMP%\voicefork-req.txt" "%ROOT%.venv\.ready" >nul && goto run
    call :visible
    echo.
    echo  Voicefork updated: checking packages ...
) else (
    call :visible
    echo.
    echo  Voicefork first-time setup
    echo  --------------------------
)

rem Find a usable Python. Voicefork needs 3.10 - 3.12, 3.12 recommended. 3.13 and newer
rem have no ready-made numpy 1.x, which the AI voices need. Try the py launcher versioned
rem shims first, then python and python3 on PATH, and confirm each one reports a supported
rem 3.1x before using it. The check runs in the trypy label so the inline Python stays out
rem of this for-block, which CMD would otherwise mis-parse.
set "PY="
for %%P in ("py -3.12" "py -3.11" "py -3.10" "python" "python3" "py -3") do call :trypy %%~P

rem New Python install manager present but no runtime installed. Install 3.12, then retry.
if not defined PY (
    where py >nul 2>nul && (
        echo  No Python 3.10-3.12 found; installing Python 3.12 next to your other versions ...
        py install 3.12 >nul 2>nul
        call :trypy py -3.12
    )
)

if not defined PY (
    echo.
    echo  Voicefork needs Python 3.10, 3.11 or 3.12 and none was found.
    echo  Python 3.13 and 3.14 do not work yet. You can keep them and add 3.12 next to them.
    echo  Get it from https://www.python.org/downloads/release/python-3128/
    echo  Use the Windows installer 64-bit, not the Microsoft Store version,
    echo  and tick the Add python.exe to PATH box. Then run this again.
    pause
    exit /b 1
)

if not exist "%ROOT%.venv" %PY% -m venv "%ROOT%.venv" || goto fail
"%VPY%" -m pip install -q --upgrade pip
echo  Installing the app ...
"%VPY%" -m pip install -q --only-binary=numpy,scipy -r "%ROOT%requirements.txt" || goto fail

rem Picks the PyTorch build for this PC: NVIDIA new or old (GTX 900/1000), AMD/Intel
rem through DirectML, or the processor. It explains any download error in plain words.
"%VPY%" -m voicefork._install || goto fail
copy /b /y "%TEMP%\voicefork-req.txt" "%ROOT%.venv\.ready" >nul
echo  Done.

:run
rem once per install: put Voicefork on the desktop and in the Start menu.
rem Only record success (&&) so a failed attempt is retried on the next launch.
if not exist "%ROOT%.venv\.shortcut" (
    "%VPY%" -m voicefork shortcut && echo made> "%ROOT%.venv\.shortcut"
)
rem no console window; if the app crashes the reason ends up in crash-log.txt
start "" "%ROOT%.venv\Scripts\pythonw.exe" -m voicefork gui
exit /b 0

:trypy
rem Keep the first candidate launcher that reports Python 3.10 to 3.12.
if defined PY exit /b 0
%* -c "import sys;sys.exit(0 if sys.version_info[:2] in ((3,10),(3,11),(3,12)) else 1)" >nul 2>nul
if not errorlevel 1 set "PY=%*"
exit /b 0

:checkvenv
rem Called with .venv present. Removes it if its Python is not 3.10 - 3.12.
"%VPY%" -c "import sys;sys.exit(0 if sys.version_info[:2] in ((3,10),(3,11),(3,12)) else 1)" >nul 2>nul
if not errorlevel 1 exit /b 0
echo.
echo  Your Voicefork environment was made with an unsupported Python version.
echo  Removing it so setup can start over with a supported one ...
rmdir /s /q "%ROOT%.venv"
exit /b 0

:checkvenv
rem Called with .venv present. Removes it if its Python is not 3.10 - 3.12.
"%VPY%" -c "import sys;sys.exit(0 if sys.version_info[:2] in ((3,10),(3,11),(3,12)) else 1)" >nul 2>nul
if not errorlevel 1 exit /b 0
echo.
echo  Your Voicefork environment was made with an unsupported Python version.
echo  Removing it so setup can start over with a supported one ...
rmdir /s /q "%ROOT%.venv"
exit /b 0

:visible
rem setup needs a window you can see: the desktop shortcut starts this file minimised
if defined VF_SHOWN exit /b 0
set "VF_SHOWN=1"
start "Voicefork setup" cmd /c ""%~f0""
exit

:fail
echo.
echo  Setup failed. If the lines above don't say what to do, ask in the Voicefork
echo  Discord, channel help, with a screenshot of this window: discord.gg/r2d7wHQtwB
pause
exit /b 1
