<#
.SYNOPSIS
    One-command release builder for OpenSolen Desktop (OpenSolen.exe).
.DESCRIPTION
    1. Builds the React/Vite production bundle (frontend\dist) unless -SkipFrontend is passed.
    2. Runs isolated Rust unit tests (`cargo test`) in desktop\src-tauri unless -SkipTests is passed.
    3. Compiles the native Windows release binary `OpenSolen.exe` (or optional NSIS/MSI installer with -Installer).
    4. Prints the exact path and size of `OpenSolen.exe`.
#>

[CmdletBinding()]
param(
    [switch]$Installer,
    [switch]$SkipFrontend,
    [switch]$SkipTests
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$OpenSolenRoot    = Split-Path -Parent $MyInvocation.MyCommand.Path
$FrontendDir = Join-Path $OpenSolenRoot "frontend"
$TauriDir    = Join-Path $OpenSolenRoot "desktop\src-tauri"
$ReleaseExe  = Join-Path $TauriDir "target\release\OpenSolen.exe"

Write-Host ""
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "  OpenSolen Desktop v1.8 - Release Builder" -ForegroundColor White
Write-Host "==========================================" -ForegroundColor Cyan

# Ensure Cargo is available
if (-not (Get-Command cargo -ErrorAction SilentlyContinue)) {
    Write-Error "Rust/Cargo not found in PATH. Install Rust via https://rustup.rs and retry."
    exit 1
}

# 1. Build frontend production bundle
if (-not $SkipFrontend) {
    Write-Host ""
    Write-Host "[1/3] Building frontend production bundle (frontend\dist)..." -ForegroundColor Cyan
    Push-Location $FrontendDir
    try {
        npm run build
        if ($LASTEXITCODE -ne 0) {
            throw "Frontend production build failed with exit code $LASTEXITCODE."
        }
    }
    finally {
        Pop-Location
    }
}
else {
    Write-Host "[1/3] Skipping frontend build (-SkipFrontend)." -ForegroundColor DarkGray
}

# 2. Run Rust unit tests
if (-not $SkipTests) {
    Write-Host ""
    Write-Host "[2/3] Running Rust unit tests (cargo test)..." -ForegroundColor Cyan
    Push-Location $TauriDir
    try {
        cargo test
        if ($LASTEXITCODE -ne 0) {
            throw "Rust unit tests failed with exit code $LASTEXITCODE."
        }
    }
    finally {
        Pop-Location
    }
}
else {
    Write-Host "[2/3] Skipping Rust unit tests (-SkipTests)." -ForegroundColor DarkGray
}

# 3. Build release OpenSolen.exe (or full installer bundle)
Write-Host ""
Push-Location $TauriDir
try {
    if ($Installer) {
        Write-Host "[3/3] Building Windows installer bundle (NSIS/MSI)..." -ForegroundColor Cyan
        $hasCargoTauri = $false
        try {
            & cargo tauri --version *> $null
            if ($LASTEXITCODE -eq 0) { $hasCargoTauri = $true }
        }
        catch {
            $hasCargoTauri = $false
        }

        $bundleConfigArgs = @()
        $runtimeTarPath = Join-Path $TauriDir "resources\runtime.tar"
        $bundleConfigPath = Join-Path $TauriDir "tauri.bundle.conf.json"
        if ((Test-Path -LiteralPath $runtimeTarPath) -and (Test-Path -LiteralPath $bundleConfigPath)) {
            Write-Host "  Bundling staged runtime.tar via tauri.bundle.conf.json" -ForegroundColor DarkGray
            $bundleConfigArgs = @("--config", $bundleConfigPath)
        }
        else {
            Write-Host "  NOTE: resources\runtime.tar not staged; building installer without embedded runtime archive." -ForegroundColor Yellow
        }

        if ($hasCargoTauri) {
            cargo tauri build @bundleConfigArgs
        }
        else {
            npx --yes @tauri-apps/cli@2 build @bundleConfigArgs
        }
        if ($LASTEXITCODE -ne 0) {
            throw "Tauri installer build failed with exit code $LASTEXITCODE."
        }
    }
    else {
        Write-Host "[3/3] Compiling release binary (OpenSolen.exe)..." -ForegroundColor Cyan
        cargo build --release
        if ($LASTEXITCODE -ne 0) {
            throw "Release build failed with exit code $LASTEXITCODE."
        }
    }
}
finally {
    Pop-Location
}

if (-not (Test-Path $ReleaseExe)) {
    Write-Error "Expected binary not found at $ReleaseExe"
    exit 1
}

$exeInfo = Get-Item -LiteralPath $ReleaseExe
$sizeMb  = [Math]::Round($exeInfo.Length / 1MB, 2)

Write-Host ""
Write-Host "Build succeeded!" -ForegroundColor Green
Write-Host "  OpenSolen.exe : $($exeInfo.FullName)" -ForegroundColor Cyan
Write-Host "  Size     : $sizeMb MB ($($exeInfo.Length) bytes)" -ForegroundColor Cyan
Write-Host ""
Write-Host "Tip: Right-click OpenSolen.exe -> Pin to taskbar / Pin to Start, or re-run with -Installer for NSIS/MSI." -ForegroundColor DarkGray
