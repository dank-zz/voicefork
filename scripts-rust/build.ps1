$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $repoRoot
try {
    Write-Host "[1/4] Checking Rust formatting..." -ForegroundColor Cyan
    cargo fmt --all -- --check
    if ($LASTEXITCODE -ne 0) { throw "cargo fmt failed" }

    Write-Host "[2/4] Running workspace tests..." -ForegroundColor Cyan
    cargo test --workspace
    if ($LASTEXITCODE -ne 0) { throw "cargo test failed" }

    Write-Host "[3/4] Running Clippy..." -ForegroundColor Cyan
    cargo clippy --workspace --all-targets -- -D warnings
    if ($LASTEXITCODE -ne 0) { throw "cargo clippy failed" }

    Write-Host "[4/4] Building the desktop application..." -ForegroundColor Cyan
    cargo build --release -p voicefork-desktop
    if ($LASTEXITCODE -ne 0) { throw "desktop build failed" }

    Write-Host "Build completed: target\release\voicefork-desktop.exe" -ForegroundColor Green
}
finally {
    Pop-Location
}
