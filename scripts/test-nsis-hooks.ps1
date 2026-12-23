<#
.SYNOPSIS
    Compiles desktop/src-tauri/nsis/installer-hooks.nsh and English.nsh with real makensis.exe (/WX).
.DESCRIPTION
    Generates a minimal temporary .nsi harness that mirrors Tauri v2's standard NSIS includes
    and invokes every lifecycle hook macro (NSIS_HOOK_PREINSTALL, NSIS_HOOK_POSTINSTALL,
    NSIS_HOOK_PREUNINSTALL, NSIS_HOOK_POSTUNINSTALL), then compiles it strictly with makensis /WX.
#>
[CmdletBinding()]
param(
    [string]$MakensisPath = ""
)

$ErrorActionPreference = "Stop"

function Resolve-Makensis {
    param([string]$Override)

    if (-not [string]::IsNullOrWhiteSpace($Override)) {
        if (Test-Path -LiteralPath $Override) {
            return (Resolve-Path -LiteralPath $Override).Path
        }
        throw "Specified -MakensisPath not found: $Override"
    }

    foreach ($cmdName in @("makensis.exe", "makensis")) {
        $cmd = Get-Command $cmdName -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($cmd -and $cmd.Source -and (Test-Path -LiteralPath $cmd.Source)) {
            return $cmd.Source
        }
    }

    $candidates = @(
        (Join-Path $env:LOCALAPPDATA "tauri\NSIS\makensis.exe"),
        "C:\Program Files (x86)\NSIS\makensis.exe",
        "C:\Program Files\NSIS\makensis.exe"
    )
    foreach ($path in $candidates) {
        if (-not [string]::IsNullOrWhiteSpace($path) -and (Test-Path -LiteralPath $path)) {
            return $path
        }
    }

    throw "makensis.exe not found on PATH, %LOCALAPPDATA%\tauri\NSIS\makensis.exe, or C:\Program Files (x86)\NSIS\makensis.exe. Install NSIS (e.g. 'choco install nsis -y' or 'winget install NSIS.NSIS') and retry."
}

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$hooksPath = Join-Path $repoRoot "desktop\src-tauri\nsis\installer-hooks.nsh"
$langPath = Join-Path $repoRoot "desktop\src-tauri\nsis\English.nsh"

if (-not (Test-Path -LiteralPath $hooksPath)) {
    throw "Missing NSIS hooks file: $hooksPath"
}
if (-not (Test-Path -LiteralPath $langPath)) {
    throw "Missing NSIS English language file: $langPath"
}

$makensis = Resolve-Makensis -Override $MakensisPath
Write-Host "Using makensis: $makensis"

$tempDir = Join-Path $env:TEMP ("opensolen-nsis-test-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $tempDir -Force | Out-Null

try {
    $harnessNsi = Join-Path $tempDir "test-hooks.nsi"
    $outputExe = Join-Path $tempDir "test-hooks.exe"

    $nsiContent = @"
Unicode true
Name "OpenSolen NSIS Hooks Compile Test"
OutFile "$outputExe"
InstallDir "`$LOCALAPPDATA\Programs\OpenSolen"

!define PRODUCTNAME "OpenSolen"
!define MAINBINARYNAME "OpenSolen"
!define VERSION "2.0.0"

!include "MUI2.nsh"
!include "FileFunc.nsh"
!include "LogicLib.nsh"
!include "nsDialogs.nsh"

Var ExistingVersionKind
Var Webview2DownloadResult
Var Webview2InstallExitCode
Var DeleteAppDataCheckboxState

!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
!include "$langPath"

!include "$hooksPath"

Section "Install"
  StrCpy `$ExistingVersionKind ""
  DetailPrint "`$ExistingVersionKind"
  StrCpy `$Webview2DownloadResult ""
  DetailPrint "`$Webview2DownloadResult"
  StrCpy `$Webview2InstallExitCode ""
  DetailPrint "`$Webview2InstallExitCode"
  StrCpy `$DeleteAppDataCheckboxState 0
  !insertmacro NSIS_HOOK_PREINSTALL
  !insertmacro NSIS_HOOK_POSTINSTALL
  WriteUninstaller "`$INSTDIR\uninstall.exe"
SectionEnd

Section "Uninstall"
  !insertmacro NSIS_HOOK_PREUNINSTALL
  !insertmacro NSIS_HOOK_POSTUNINSTALL
SectionEnd
"@

    Set-Content -LiteralPath $harnessNsi -Value $nsiContent -Encoding UTF8

    & $makensis /WX $harnessNsi
    $exitCode = $LASTEXITCODE
    if ($exitCode -ne 0) {
        Write-Error "makensis /WX failed with exit code $exitCode."
        exit $exitCode
    }

    if (-not (Test-Path -LiteralPath $outputExe)) {
        Write-Error "makensis exited 0 but did not emit expected output binary: $outputExe"
        exit 1
    }

    Write-Host "PASS: installer-hooks.nsh and English.nsh compiled cleanly with makensis /WX."
    exit 0
}
finally {
    if (Test-Path -LiteralPath $tempDir) {
        Remove-Item -LiteralPath $tempDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}
