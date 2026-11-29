<#
  Voicefork installer build — assembles build\payload (embeddable Python + core deps +
  the app + a branded Voicefork.exe) and compiles dist\VoiceforkSetup-<ver>.exe.

  Run on Windows with internet:
      powershell -ExecutionPolicy Bypass -File build.ps1

  Prereqs: Inno Setup 6 (iscc.exe on PATH or at the default location). Nothing else —
  Python is downloaded as the embeddable build, so the dev machine needs no Python.

  — Dank (Voicefork)
#>
param(
  [string]$PyVersion = "3.12.8",   # embeddable Python to bundle (3.12 recommended)
  [switch]$NoCompile               # assemble payload only, skip ISCC
)
$ErrorActionPreference = "Stop"
$here   = Split-Path -Parent $MyInvocation.MyCommand.Path
$repo   = Resolve-Path (Join-Path $here "..")
$build  = Join-Path $here "build"
$payload= Join-Path $build "payload"
$py     = Join-Path $payload "python"

function Step($m) { Write-Host "`n==> $m" -ForegroundColor Cyan }

# Version straight from the package, so the installer name always matches the app.
$verLine = Select-String -Path (Join-Path $repo "voicefork\__init__.py") -Pattern '__version__\s*=\s*"([^"]+)"'
$ver = $verLine.Matches[0].Groups[1].Value
Write-Host "Voicefork $ver — building installer" -ForegroundColor Green

Step "Clean build dir"
if (Test-Path $build) { Remove-Item $build -Recurse -Force }
New-Item -ItemType Directory -Force -Path $py | Out-Null

Step "Download Python $PyVersion embeddable"
$embZip = Join-Path $build "python-embed.zip"
Invoke-WebRequest -Uri "https://www.python.org/ftp/python/$PyVersion/python-$PyVersion-embed-amd64.zip" -OutFile $embZip
Expand-Archive -Path $embZip -DestinationPath $py -Force

Step "Enable site-packages in the embeddable (._pth)"
$pth = Get-ChildItem -Path $py -Filter "python3*._pth" | Select-Object -First 1
(Get-Content $pth.FullName) -replace '^\s*#\s*import site', 'import site' | Set-Content $pth.FullName

Step "Bootstrap pip"
$getpip = Join-Path $build "get-pip.py"
Invoke-WebRequest -Uri "https://bootstrap.pypa.io/get-pip.py" -OutFile $getpip
& "$py\python.exe" $getpip --no-warn-script-location
if ($LASTEXITCODE) { throw "pip bootstrap failed" }

Step "Install core dependencies into the bundled Python"
& "$py\python.exe" -m pip install --no-warn-script-location -r (Join-Path $repo "requirements.txt")
if ($LASTEXITCODE) { throw "pip install (core) failed" }

Step "Copy the Voicefork package into site-packages"
$dest = Join-Path $py "Lib\site-packages\voicefork"
# robocopy exit codes 0-7 are success; /XD excludes junk dirs, /XF excludes backups/pyc
robocopy (Join-Path $repo "voicefork") $dest /E /XD __pycache__ /XF *.bak *.pyc | Out-Null
if ($LASTEXITCODE -ge 8) { throw "copying the package failed (robocopy $LASTEXITCODE)" }

Step "Place icon.ico in the payload root"
Copy-Item (Join-Path $repo "voicefork\icon.ico") (Join-Path $payload "icon.ico") -Force

Step "Make the branded Voicefork.exe (renamed pythonw + its icon)"
# A copy of the embeddable interpreter, kept inside python\ so it finds pythonXX.dll + ._pth.
Copy-Item "$py\pythonw.exe" "$py\Voicefork.exe" -Force
$rcedit = Join-Path $build "rcedit-x64.exe"
Invoke-WebRequest -Uri "https://github.com/electron/rcedit/releases/latest/download/rcedit-x64.exe" -OutFile $rcedit
& $rcedit "$py\Voicefork.exe" --set-icon (Join-Path $payload "icon.ico")
if ($LASTEXITCODE) { Write-Warning "rcedit couldn't set the icon; shortcut IconFilename still applies." }

Step "Copy setup-ai.bat + AI requirements"
Copy-Item (Join-Path $here "setup-ai.bat") (Join-Path $payload "setup-ai.bat") -Force
Copy-Item (Join-Path $repo "requirements-ai.txt") (Join-Path $payload "requirements-ai.txt") -Force

if ($NoCompile) { Write-Host "`nPayload ready at $payload (skipped ISCC)." -ForegroundColor Green; exit 0 }

Step "Compile with Inno Setup (ISCC)"
$iscc = (Get-Command iscc.exe -ErrorAction SilentlyContinue).Source
if (-not $iscc) {
  foreach ($p in @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe")) {
    if (Test-Path $p) { $iscc = $p; break }
  }
}
if (-not $iscc) { throw "ISCC.exe not found. Install Inno Setup 6 from https://jrsoftware.org/isdl.php" }
& $iscc "/DMyAppVersion=$ver" (Join-Path $here "voicefork.iss")
if ($LASTEXITCODE) { throw "ISCC failed" }

Write-Host "`nDone. Installer is in $here\dist\VoiceforkSetup-$ver.exe" -ForegroundColor Green
