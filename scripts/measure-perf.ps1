<#
.SYNOPSIS
    Local Windows performance measurement helper for OpenSolen Desktop (M5.2 / M7.1 / SPEC_06 s4).

.DESCRIPTION
    Measures:
      1. Cold-start time from launching OpenSolen.exe (or probing an active dev stack)
         until GET /api/health returns HTTP 200 (Target: < 3.0s).
      2. Combined Working Set and Private Bytes RAM across OpenSolen.exe,
         msedgewebview2.exe children, python.exe, and node.exe for:
           - Active-Idle (Target: < 300 MB)
           - Tray-Idle   (Target: < 200 MB)

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\scripts\measure-perf.ps1 -DryRun

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\scripts\measure-perf.ps1 -SkipLaunch -Mode ActiveIdle

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\scripts\measure-perf.ps1 -AppPath .\desktop\src-tauri\target\release\OpenSolen.exe -Mode Both
#>

[CmdletBinding()]
param(
    [string]$AppPath = "",
    [int]$Port = 8080,
    [string]$HealthUrl = "",
    [int]$ColdStartTimeoutSec = 15,
    [int]$PollIntervalMs = 50,
    [ValidateSet("ActiveIdle", "TrayIdle", "Both")]
    [string]$Mode = "ActiveIdle",
    [switch]$SkipLaunch,
    [switch]$DryRun
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$COLD_START_BUDGET_SEC = 3.0
$ACTIVE_IDLE_BUDGET_MB = 300.0
$TRAY_IDLE_BUDGET_MB = 200.0

$repoRoot = Split-Path -Parent $PSScriptRoot
if ([string]::IsNullOrWhiteSpace($AppPath)) {
    $AppPath = Join-Path $repoRoot "desktop\src-tauri\target\release\OpenSolen.exe"
}
if ([string]::IsNullOrWhiteSpace($HealthUrl)) {
    $HealthUrl = "http://127.0.0.1:$Port/api/health"
}

function Test-BackendHealth {
    param([string]$Url)
    try {
        $resp = Invoke-WebRequest -Uri $Url -Method Get -UseBasicParsing -TimeoutSec 1 -ErrorAction Stop
        return ($resp.StatusCode -eq 200)
    } catch {
        return $false
    }
}

function Get-OpenSolenProcessRows {
    param([string]$RootPath)

    $rootLower = $RootPath.ToLowerInvariant()
    $cimProcs = @{}
    try {
        Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | ForEach-Object {
            $cimProcs[[int]$_.ProcessId] = $_
        }
    } catch {
        # Fall back to Get-Process only if CIM is unavailable
    }

    $opensolenHostPids = New-Object System.Collections.Generic.HashSet[int]
    $allProcs = Get-Process -ErrorAction SilentlyContinue
    foreach ($p in $allProcs) {
        if ($p.ProcessName -ieq "OpenSolen") {
            [void]$opensolenHostPids.Add($p.Id)
        }
    }

    function Test-IsDescendantOfOpenSolen {
        param([int]$ProcessId)
        $current = $ProcessId
        $depth = 0
        while ($depth -lt 8 -and $cimProcs.ContainsKey($current)) {
            $parentId = [int]$cimProcs[$current].ParentProcessId
            if ($parentId -le 0 -or $parentId -eq $current) {
                return $false
            }
            if ($opensolenHostPids.Contains($parentId)) {
                return $true
            }
            $current = $parentId
            $depth++
        }
        return $false
    }

    $rows = @()
    foreach ($p in $allProcs) {
        $nameLower = $p.ProcessName.ToLowerInvariant()
        if ($nameLower -notin @("opensolen", "msedgewebview2", "python", "node")) {
            continue
        }

        $cmdLine = ""
        if ($cimProcs.ContainsKey($p.Id) -and $null -ne $cimProcs[$p.Id].CommandLine) {
            $cmdLine = [string]$cimProcs[$p.Id].CommandLine
        }
        $cmdLower = $cmdLine.ToLowerInvariant()

        $include = $false
        if ($nameLower -eq "opensolen") {
            $include = $true
        } elseif ($nameLower -eq "msedgewebview2") {
            $include = (Test-IsDescendantOfOpenSolen -ProcessId $p.Id) -or ($cmdLower.Contains("opensolen"))
        } elseif ($nameLower -eq "python") {
            $include = (Test-IsDescendantOfOpenSolen -ProcessId $p.Id) -or $cmdLower.Contains("app.main") -or $cmdLower.Contains($rootLower)
        } elseif ($nameLower -eq "node") {
            $include = (Test-IsDescendantOfOpenSolen -ProcessId $p.Id) -or $cmdLower.Contains("freellmapi") -or $cmdLower.Contains("server/dist/index.js") -or $cmdLower.Contains("server\dist\index.js")
        }

        if (-not $include) {
            continue
        }

        $wsMb = [Math]::Round(($p.WorkingSet64 / 1MB), 2)
        $privMb = [Math]::Round(($p.PrivateMemorySize64 / 1MB), 2)
        $rows += [PSCustomObject]@{
            Process        = $p.ProcessName
            PID            = $p.Id
            WorkingSetMB   = $wsMb
            PrivateBytesMB = $privMb
        }
    }

    return $rows | Sort-Object -Property Process, PID
}

function Show-RamBreakdown {
    param(
        [string]$Label,
        [double]$BudgetMB,
        [string]$RootPath
    )

    Write-Host ""
    Write-Host "=== RAM Sample: $Label (Budget: < $BudgetMB MB) ===" -ForegroundColor Cyan
    $rows = @(Get-OpenSolenProcessRows -RootPath $RootPath)
    if ($rows.Count -eq 0) {
        Write-Host "  No running OpenSolen / WebView2 / Python / Node processes detected." -ForegroundColor Yellow
        return
    }

    $rows | Format-Table -AutoSize Process, PID, WorkingSetMB, PrivateBytesMB

    $totalWs = [Math]::Round((($rows | Measure-Object -Property WorkingSetMB -Sum).Sum), 2)
    $totalPriv = [Math]::Round((($rows | Measure-Object -Property PrivateBytesMB -Sum).Sum), 2)
    $statusText = if ($totalWs -lt $BudgetMB) { "PASS" } else { "OVER BUDGET" }
    $color = if ($totalWs -lt $BudgetMB) { "Green" } else { "Yellow" }

    Write-Host ("  Combined Working Set  : {0:N2} MB  [{1} vs < {2:N0} MB]" -f $totalWs, $statusText, $BudgetMB) -ForegroundColor $color
    Write-Host ("  Combined Private Bytes: {0:N2} MB" -f $totalPriv)
}

Write-Host "OpenSolen Desktop Performance Benchmark Helper (M5.2 / M7.1 / SPEC_06)" -ForegroundColor Cyan
Write-Host "  Repo Root   : $repoRoot"
Write-Host "  App Binary  : $AppPath"
Write-Host "  Health URL  : $HealthUrl"
Write-Host "  Mode        : $Mode"
Write-Host "  Budgets     : Cold Start < $COLD_START_BUDGET_SEC s | Active-Idle < $ACTIVE_IDLE_BUDGET_MB MB | Tray-Idle < $TRAY_IDLE_BUDGET_MB MB"

if ($DryRun) {
    Write-Host ""
    Write-Host "[DryRun] Validation OK. Planned steps:" -ForegroundColor Green
    if (-not $SkipLaunch) {
        Write-Host "  1. Launch $AppPath and measure wall-clock time to HTTP 200 on $HealthUrl"
    } else {
        Write-Host "  1. SkipLaunch enabled - probe existing $HealthUrl"
    }
    Write-Host "  2. Sample combined WorkingSet64 + PrivateMemorySize64 across OpenSolen, msedgewebview2, python, node"
    Write-Host "  3. Report PASS/OVER BUDGET against M5.2 targets"
    exit 0
}

# 1. Cold-Start Measurement
if (-not $SkipLaunch) {
    if (-not (Test-Path -LiteralPath $AppPath)) {
        throw "OpenSolen executable not found at '$AppPath'. Build desktop first or pass -SkipLaunch / -AppPath."
    }
    Write-Host ""
    Write-Host "=== Cold-Start Measurement (Budget: < $COLD_START_BUDGET_SEC s) ===" -ForegroundColor Cyan
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $launched = Start-Process -FilePath $AppPath -PassThru
    $deadline = [DateTime]::UtcNow.AddSeconds($ColdStartTimeoutSec)
    $ready = $false
    while ([DateTime]::UtcNow -lt $deadline) {
        if (Test-BackendHealth -Url $HealthUrl) {
            $ready = $true
            break
        }
        Start-Sleep -Milliseconds $PollIntervalMs
    }
    $sw.Stop()
    $elapsedSec = [Math]::Round($sw.Elapsed.TotalSeconds, 3)
    if ($ready) {
        $csStatus = if ($elapsedSec -lt $COLD_START_BUDGET_SEC) { "PASS" } else { "OVER BUDGET" }
        $csColor = if ($elapsedSec -lt $COLD_START_BUDGET_SEC) { "Green" } else { "Yellow" }
        Write-Host ("  PID {0} -> GET /api/health 200 OK in {1:N3} s [{2} vs < {3:N1} s]" -f $launched.Id, $elapsedSec, $csStatus, $COLD_START_BUDGET_SEC) -ForegroundColor $csColor
    } else {
        Write-Host ("  TIMEOUT after {0:N3} s waiting for {1}" -f $elapsedSec, $HealthUrl) -ForegroundColor Red
    }
} else {
    $isUp = Test-BackendHealth -Url $HealthUrl
    Write-Host ("  Existing health check ({0}): {1}" -f $HealthUrl, ($(if ($isUp) { "200 OK" } else { "NOT REACHABLE" })))
}

# 2. RAM Breakdown Samples
if ($Mode -eq "ActiveIdle" -or $Mode -eq "Both") {
    Show-RamBreakdown -Label "Active-Idle" -BudgetMB $ACTIVE_IDLE_BUDGET_MB -RootPath $repoRoot
}

if ($Mode -eq "TrayIdle" -or $Mode -eq "Both") {
    if ($Mode -eq "Both") {
        Write-Host ""
        Write-Host "Close OpenSolen to the system tray (ensure no active stream/TTS), then press Enter to sample Tray-Idle..." -ForegroundColor Yellow
        [void](Read-Host)
    }
    Show-RamBreakdown -Label "Tray-Idle" -BudgetMB $TRAY_IDLE_BUDGET_MB -RootPath $repoRoot
}
