$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $repoRoot
try {
    cargo run -p voicefork-desktop
    if ($LASTEXITCODE -ne 0) { throw "Voicefork desktop exited with an error" }
}
finally {
    Pop-Location
}
