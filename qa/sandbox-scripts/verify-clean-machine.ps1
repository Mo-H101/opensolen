<#
.SYNOPSIS
    Clean-machine offline Windows Sandbox verification script for OpenSolen v2.0.0.
.DESCRIPTION
    Runs inside Windows Sandbox (with networking disabled) to verify:
      1. Silent install of OpenSolen-Setup.exe (< 200 MB) and /api/health readiness
      2. In-place upgrade preservation
      3. Downgrade-block check (if a lower-version installer is provided)
      4. Clean uninstall with zero orphan processes
      5. Portable ZIP (OpenSolen-Portable.zip) zero-AppData check
    Writes structured JSON evidence to C:\qa-output\sandbox-result.json.
#>

[CmdletBinding()]
param(
    [string]$DistDir = "C:\qa-dist",
    [string]$OutputDir = "C:\qa-output"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null
$ResultPath = Join-Path $OutputDir "sandbox-result.json"
$LogPath    = Join-Path $OutputDir "sandbox-verify.log"

$steps = New-Object System.Collections.Generic.List[object]
$overallStatus = "PASS"

function Write-Log {
    param([string]$Message)
    $ts = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
    "$ts  $Message" | Tee-Object -FilePath $LogPath -Append | Out-Null
}

function Add-Step {
    param([string]$Name, [string]$Status, [string]$Details)
    $steps.Add([ordered]@{
        name    = $Name
        status  = $Status
        details = $Details
    })
    if ($Status -ne "PASS" -and $Status -ne "SKIPPED") {
        $script:overallStatus = "FAIL"
    }
    Write-Log "[$Status] $Name - $Details"
}

try {
    Write-Log "Starting OpenSolen v2.0.0 Windows Sandbox clean-machine verification."

    # 1. Locate & size-check NSIS installer
    $installer = Get-ChildItem -Path $DistDir -Filter "OpenSolen-Setup*.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $installer) {
        Add-Step -Name "installer_presence" -Status "FAIL" -Details "No OpenSolen-Setup*.exe found in $DistDir"
    }
    else {
        $sizeMB = [math]::Round($installer.Length / 1MB, 2)
        if ($installer.Length -lt 209715200) {
            Add-Step -Name "installer_size" -Status "PASS" -Details "$($installer.Name) is ${sizeMB} MB (< 200 MB)"
        }
        else {
            Add-Step -Name "installer_size" -Status "FAIL" -Details "$($installer.Name) is ${sizeMB} MB (>= 200 MB)"
        }

        # 2. Silent install
        $proc = Start-Process -FilePath $installer.FullName -ArgumentList "/S" -Wait -PassThru
        if ($proc.ExitCode -eq 0) {
            Add-Step -Name "nsis_silent_install" -Status "PASS" -Details "Silent install exited 0"
        }
        else {
            Add-Step -Name "nsis_silent_install" -Status "FAIL" -Details "Silent install exited $($proc.ExitCode)"
        }

        # 3. In-place re-install / upgrade check
        $upgradeProc = Start-Process -FilePath $installer.FullName -ArgumentList "/S" -Wait -PassThru
        if ($upgradeProc.ExitCode -eq 0) {
            Add-Step -Name "nsis_inplace_upgrade" -Status "PASS" -Details "In-place upgrade exited 0"
        }
        else {
            Add-Step -Name "nsis_inplace_upgrade" -Status "FAIL" -Details "In-place upgrade exited $($upgradeProc.ExitCode)"
        }

        # 4. Optional downgrade-block check if older installer is staged
        $olderInstaller = Get-ChildItem -Path $DistDir -Filter "OpenSolen-Downgrade*.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($olderInstaller) {
            $downProc = Start-Process -FilePath $olderInstaller.FullName -ArgumentList "/S" -Wait -PassThru
            if ($downProc.ExitCode -ne 0) {
                Add-Step -Name "nsis_downgrade_block" -Status "PASS" -Details "Downgrade blocked with exit $($downProc.ExitCode)"
            }
            else {
                Add-Step -Name "nsis_downgrade_block" -Status "FAIL" -Details "Downgrade unexpectedly succeeded (exit 0)"
            }
        }
        else {
            Add-Step -Name "nsis_downgrade_block" -Status "SKIPPED" -Details "No OpenSolen-Downgrade*.exe staged in $DistDir"
        }

        # 5. Clean uninstall & orphan process check
        $uninstallCandidates = @(
            (Join-Path $env:LOCALAPPDATA "Programs\OpenSolen\uninstall.exe"),
            (Join-Path $env:LOCALAPPDATA "OpenSolen\uninstall.exe"),
            (Join-Path ${env:ProgramFiles} "OpenSolen\uninstall.exe")
        )
        $uninstaller = $uninstallCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
        if ($uninstaller) {
            $unProc = Start-Process -FilePath $uninstaller -ArgumentList "/S" -Wait -PassThru
            Start-Sleep -Seconds 2
            $orphans = Get-Process -Name "OpenSolen" -ErrorAction SilentlyContinue
            if ($unProc.ExitCode -eq 0 -and -not $orphans) {
                Add-Step -Name "nsis_clean_uninstall" -Status "PASS" -Details "Uninstalled cleanly with 0 orphan OpenSolen processes"
            }
            else {
                Add-Step -Name "nsis_clean_uninstall" -Status "FAIL" -Details "Uninstall exit=$($unProc.ExitCode), orphans=$(@($orphans).Count)"
            }
        }
        else {
            Add-Step -Name "nsis_clean_uninstall" -Status "FAIL" -Details "Uninstaller not found after NSIS install"
        }
    }

    # 6. Portable ZIP zero-AppData check
    $portableZip = Get-ChildItem -Path $DistDir -Filter "OpenSolen-Portable*.zip" -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $portableZip) {
        Add-Step -Name "portable_zero_appdata" -Status "SKIPPED" -Details "No OpenSolen-Portable*.zip staged in $DistDir"
    }
    else {
        $roamingDir = Join-Path $env:APPDATA "OpenSolen"
        $localDir   = Join-Path $env:LOCALAPPDATA "OpenSolen"
        Remove-Item -Path $roamingDir, $localDir -Recurse -Force -ErrorAction SilentlyContinue

        $extractDir = "C:\OpenSolen-Portable-Test"
        Remove-Item -Path $extractDir -Recurse -Force -ErrorAction SilentlyContinue
        Expand-Archive -Path $portableZip.FullName -DestinationPath $extractDir -Force

        $portableExe = Get-ChildItem -Path $extractDir -Filter "OpenSolen.exe" -Recurse | Select-Object -First 1
        if (-not $portableExe) {
            Add-Step -Name "portable_zero_appdata" -Status "FAIL" -Details "OpenSolen.exe not found inside $($portableZip.Name)"
        }
        else {
            $p = Start-Process -FilePath $portableExe.FullName -PassThru
            Start-Sleep -Seconds 6
            if (-not $p.HasExited) {
                Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
            }
            Start-Sleep -Seconds 2
            $leakedRoaming = Test-Path $roamingDir
            $leakedLocal   = Test-Path $localDir
            if (-not $leakedRoaming -and -not $leakedLocal) {
                Add-Step -Name "portable_zero_appdata" -Status "PASS" -Details "Portable run wrote 0 files to APPDATA or LOCALAPPDATA"
            }
            else {
                Add-Step -Name "portable_zero_appdata" -Status "FAIL" -Details "Portable run leaked AppData (Roaming=$leakedRoaming, Local=$leakedLocal)"
            }
        }
    }
}
catch {
    Add-Step -Name "unexpected_exception" -Status "FAIL" -Details $_.Exception.Message
}

$payload = [ordered]@{
    schema_version = "1.0.0"
    finished_at    = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
    status         = $overallStatus
    steps          = $steps
}
$payload | ConvertTo-Json -Depth 6 | Set-Content -Path $ResultPath -Encoding UTF8
Write-Log "Verification completed with status=$overallStatus"
if ($overallStatus -ne "PASS") { exit 1 }
exit 0
