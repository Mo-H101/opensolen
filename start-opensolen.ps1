<#
.SYNOPSIS
    One-command idempotent Windows launcher for OpenSolen.
.DESCRIPTION
    Default mode: starts FreeLLMAPI (:3001), OpenSolen Backend (:8080, with built-in Native
    Markdown Memory Engine), and OpenSolen Frontend (:5173) in cleanly titled PowerShell windows—
    skipping any service whose port is already listening—then waits for health checks and
    opens the local frontend URL.

    Remote / Phone Access mode (-Remote): builds frontend\dist if missing (or with -Rebuild),
    sets OPENSOLEN_SERVE_FRONTEND=true on :8080, binds to loopback by default (for tailscale serve),
    or 0.0.0.0:8080 only when BOTH -BindLan is passed and OPENSOLEN_ACCESS_TOKEN is configured.
#>

[CmdletBinding()]
param(
    [switch]$NoBrowser,
    [switch]$Remote,
    [switch]$Rebuild,
    [switch]$BindLan
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$OpenSolenRoot        = Split-Path -Parent $MyInvocation.MyCommand.Path
$FreeLLMDir      = Join-Path $OpenSolenRoot "router\freellmapi"
$MemoriesDir     = Join-Path $OpenSolenRoot "data\memories"
$BackendDir      = Join-Path $OpenSolenRoot "backend"
$FrontendDir     = Join-Path $OpenSolenRoot "frontend"
$FrontendDist    = Join-Path $FrontendDir "dist\index.html"
$BackendEnvFile  = Join-Path $BackendDir ".env"
$UvicornExe      = Join-Path $BackendDir ".venv\Scripts\uvicorn.exe"

$LoopbackHost    = "127.0.0.1"
$BackendHost     = $LoopbackHost
$BackendPort     = 8080
$FrontendPort    = 5173
$FrontendUrl     = "http://localhost:${FrontendPort}"
$BackendHealth   = "http://${LoopbackHost}:${BackendPort}/api/health"

$ShellExe = if (Get-Command pwsh -ErrorAction SilentlyContinue) { "pwsh" } else { "powershell.exe" }

function Get-ConfiguredAccessToken {
    if ($env:OPENSOLEN_ACCESS_TOKEN -and $env:OPENSOLEN_ACCESS_TOKEN.Trim().Length -gt 0) {
        return $env:OPENSOLEN_ACCESS_TOKEN.Trim()
    }
    if (Test-Path $BackendEnvFile) {
        try {
            $lines = Get-Content -LiteralPath $BackendEnvFile -ErrorAction Stop
            foreach ($line in $lines) {
                $trimmed = $line.Trim()
                if ($trimmed.StartsWith("#") -or -not $trimmed.Contains("=")) { continue }
                $parts = $trimmed -split "=", 2
                if ($parts[0].Trim() -eq "OPENSOLEN_ACCESS_TOKEN") {
                    $val = $parts[1].Trim().Trim('"').Trim("'")
                    if ($val.Length -gt 0) { return $val }
                }
            }
        }
        catch {
            # Ignore read errors
        }
    }
    return ""
}

function Get-PrimaryLanIp {
    try {
        $ips = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction Stop |
            Where-Object {
                $_.IPAddress -notlike "127.*" -and
                $_.IPAddress -notlike "169.254.*" -and
                $_.PrefixOrigin -ne "WellKnown"
            } |
            Select-Object -ExpandProperty IPAddress
        if ($ips) {
            return ($ips | Select-Object -First 1)
        }
    }
    catch {
        # Fallback below
    }
    return "<your-pc-lan-ip>"
}

function Test-SinglePort {
    param(
        [Parameter(Mandatory = $true)][int]$Port,
        [Parameter(Mandatory = $true)][string]$HostName,
        [int]$TimeoutMs = 350
    )
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect($HostName, $Port, $null, $null)
        if (-not $iar.AsyncWaitHandle.WaitOne($TimeoutMs, $false)) {
            return $false
        }
        $client.EndConnect($iar)
        return $true
    }
    catch {
        return $false
    }
    finally {
        $client.Dispose()
    }
}

function Test-PortListening {
    param(
        [Parameter(Mandatory = $true)][int]$Port,
        [int]$TimeoutMs = 350
    )
    if (Test-SinglePort -Port $Port -HostName "127.0.0.1" -TimeoutMs $TimeoutMs) {
        return $true
    }
    if (Test-SinglePort -Port $Port -HostName "::1" -TimeoutMs $TimeoutMs) {
        return $true
    }
    return $false
}

function Wait-ForPortListening {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][int]$Port,
        [int]$TimeoutSeconds = 8
    )
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        if (Test-PortListening -Port $Port) {
            Write-Host "  [OK]   $Name listening on :$Port" -ForegroundColor Green
            return $true
        }
        Start-Sleep -Milliseconds 300
    }
    Write-Warning "  [WAIT] $Name not yet listening on :$Port after ${TimeoutSeconds}s (continuing)"
    return $false
}

function Start-ServiceWindow {
    param(
        [Parameter(Mandatory = $true)][string]$Title,
        [Parameter(Mandatory = $true)][int]$Port,
        [Parameter(Mandatory = $true)][string]$WorkingDirectory,
        [Parameter(Mandatory = $true)][string]$Command
    )

    if (Test-PortListening -Port $Port) {
        Write-Host "  [SKIP] $Title is already listening on :$Port" -ForegroundColor DarkGray
        return $true
    }

    if (-not (Test-Path $WorkingDirectory)) {
        Write-Warning "  [WARN] Directory not found for ${Title}: $WorkingDirectory"
        return $false
    }

    Write-Host "  [BOOT] Starting $Title on :$Port..." -ForegroundColor Cyan
    $escapedTitle = $Title.Replace("'", "''")
    $escapedDir   = $WorkingDirectory.Replace("'", "''")
    $fullCmd = "`$Host.UI.RawUI.WindowTitle = '$escapedTitle'; Set-Location -LiteralPath '$escapedDir'; $Command"

    Start-Process -FilePath $ShellExe -ArgumentList @(
        "-NoExit",
        "-ExecutionPolicy", "Bypass",
        "-Command", $fullCmd
    ) | Out-Null
    return $true
}

function Wait-ForHttpReady {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][string]$Url,
        [int]$TimeoutSeconds = 25
    )

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $resp = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2
            if ($resp.StatusCode -ge 200 -and $resp.StatusCode -lt 400) {
                Write-Host "  [OK]   $Name ready ($Url)" -ForegroundColor Green
                return $true
            }
        }
        catch {
            Start-Sleep -Milliseconds 500
        }
    }
    Write-Warning "  [WAIT] $Name did not respond within ${TimeoutSeconds}s ($Url)"
    return $false
}

Write-Host ""
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "  OpenSolen Local AI Assistant - Launcher" -ForegroundColor White
Write-Host "==========================================" -ForegroundColor Cyan

if (-not (Test-Path $MemoriesDir)) {
    New-Item -ItemType Directory -Path $MemoriesDir -Force | Out-Null
}

# Pre-flight checks
if (-not (Test-Path $UvicornExe)) {
    Write-Error "Backend virtual environment not found at $UvicornExe. Run 'python -m venv .venv' and 'pip install -e .' in $BackendDir."
    exit 1
}

if (-not (Test-Path (Join-Path $FrontendDir "node_modules"))) {
    Write-Warning "  [WARN] Frontend node_modules not found in $FrontendDir. Run 'npm install' if Vite fails to start."
}

$ConfiguredToken = ""
if ($Remote) {
    $ConfiguredToken = Get-ConfiguredAccessToken
    if (-not $ConfiguredToken) {
        Write-Warning "  [SECURITY] OPENSOLEN_ACCESS_TOKEN is not set in backend\.env!"
        Write-Warning "             Set OPENSOLEN_ACCESS_TOKEN=<strong-passphrase> in backend\.env before exposing OpenSolen off localhost."
        if ($BindLan) {
            Write-Warning "  [SECURITY] Refusing -BindLan (0.0.0.0) without OPENSOLEN_ACCESS_TOKEN. Binding safely to $LoopbackHost instead."
        }
    }
    elseif ($BindLan) {
        $BackendHost = "0.0.0.0"
    }

    if ($Rebuild -or -not (Test-Path $FrontendDist)) {
        Write-Host "  [BUILD] Building frontend production bundle (frontend\dist)..." -ForegroundColor Cyan
        Push-Location $FrontendDir
        try {
            npm run build
            if ($LASTEXITCODE -ne 0) {
                Write-Error "Frontend production build failed. Fix build errors and retry."
                exit 1
            }
        }
        finally {
            Pop-Location
        }
    }
    else {
        Write-Host "  [OK]   Using existing frontend\dist bundle (pass -Rebuild to refresh)" -ForegroundColor Green
    }
}

# 1. FreeLLMAPI Router (:3001)
$freeLlmStarted = Start-ServiceWindow `
    -Title "OpenSolen - FreeLLMAPI (:3001)" `
    -Port 3001 `
    -WorkingDirectory $FreeLLMDir `
    -Command "node server/dist/index.js"

# Briefly wait for upstream router before starting Backend
if ($freeLlmStarted) {
    $null = Wait-ForPortListening -Name "FreeLLMAPI" -Port 3001 -TimeoutSeconds 6
}

# 3. OpenSolen FastAPI Backend (:8080)
if ($Remote) {
    $backendCmd = "`$env:OPENSOLEN_SERVE_FRONTEND = 'true'; .\.venv\Scripts\uvicorn.exe app.main:app --host $BackendHost --port $BackendPort"
}
else {
    $backendCmd = ".\.venv\Scripts\uvicorn.exe app.main:app --host $BackendHost --port $BackendPort --reload"
}

$null = Start-ServiceWindow `
    -Title "OpenSolen - Backend (:8080)" `
    -Port $BackendPort `
    -WorkingDirectory $BackendDir `
    -Command $backendCmd

if ($Remote) {
    $RemoteLocalUrl = "http://${LoopbackHost}:${BackendPort}"
    Write-Host ""
    Write-Host "Waiting for OpenSolen Single-Origin Server..." -ForegroundColor Yellow
    $backendReady = Wait-ForHttpReady -Name "OpenSolen Backend + SPA" -Url $BackendHealth -TimeoutSeconds 25

    Write-Host ""
    Write-Host "  Desktop URL : $RemoteLocalUrl" -ForegroundColor Cyan
    if ($BackendHost -eq "0.0.0.0") {
        $lanIp = Get-PrimaryLanIp
        $lanUrl = "http://${lanIp}:${BackendPort}"
        Write-Host "  Phone LAN   : $lanUrl" -ForegroundColor Green
    }
    else {
        Write-Host "  Tailscale   : Run 'tailscale serve --bg https / $RemoteLocalUrl' for private HTTPS phone access" -ForegroundColor Green
    }
    Write-Host "  Guide       : See REMOTE_ACCESS.md for iPhone/Android PWA installation steps." -ForegroundColor DarkGray

    if (-not $NoBrowser -and $backendReady) {
        Write-Host ""
        Write-Host "Opening $RemoteLocalUrl ..." -ForegroundColor Cyan
        Start-Process $RemoteLocalUrl
    }

    if ($backendReady) {
        Write-Host "OpenSolen remote launch sequence complete." -ForegroundColor Green
    }
    else {
        Write-Warning "OpenSolen remote launch sequence finished with warnings. Check service windows for details."
    }
}
else {
    # 4. OpenSolen Vite Frontend (:5173)
    $null = Start-ServiceWindow `
        -Title "OpenSolen - Frontend (:5173)" `
        -Port $FrontendPort `
        -WorkingDirectory $FrontendDir `
        -Command "npm run dev"

    Write-Host ""
    Write-Host "Waiting for OpenSolen Backend and Frontend..." -ForegroundColor Yellow
    $backendReady  = Wait-ForHttpReady -Name "OpenSolen Backend" -Url $BackendHealth -TimeoutSeconds 25
    $frontendReady = Wait-ForHttpReady -Name "OpenSolen Frontend" -Url $FrontendUrl -TimeoutSeconds 25

    if (-not $NoBrowser -and $frontendReady) {
        Write-Host ""
        Write-Host "Opening $FrontendUrl ..." -ForegroundColor Cyan
        Start-Process $FrontendUrl
    }
    elseif (-not $frontendReady) {
        Write-Warning "Skipping browser launch because OpenSolen Frontend is not ready yet."
    }

    if ($backendReady -and $frontendReady) {
        Write-Host "OpenSolen launch sequence complete." -ForegroundColor Green
    }
    else {
        Write-Warning "OpenSolen launch sequence finished with warnings. Check service windows for details."
    }
}
