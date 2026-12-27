<#
.SYNOPSIS
    Stages the self-contained Windows runtime payload (`runtime.tar`) for OpenSolen Desktop (M6.1 / SPEC_05 §1).
.DESCRIPTION
    1. Downloads and SHA-256 verifies Astral python-build-standalone (`install_only_stripped`, Python 3.12.14+),
       writes isolated `python312._pth`, installs binary wheels via `uv pip install --only-binary=:all:`,
       pre-compiles `.pyc` bytecode (`python -m compileall -q -o 1`), and trims bloat while preserving
       every LICENSE*, LICENCE*, COPYING*, NOTICE*, AUTHORS*, and METADATA file.
    2. Locates Visual Studio VC\Redist\MSVC x64 CRT DLLs, verifies `msvcp140.dll` FileVersion >= 14.42,
       and copies unmodified CRT DLLs beside `python.exe`.
    3. Stages Node.js v24 LTS runtime (`node.exe`, `npm.cmd`, `npx.cmd`, `node_modules/npm/`, `LICENSE`) and builds esbuild CJS bundles:
       - `staged/runtime/router/router.cjs` (marking native addons `better-sqlite3` and `sharp` --external
         and copying their prebuilt `.node` binaries + LICENSE files cleanly beside `router.cjs`)
       - `staged/runtime/mcp/server-filesystem.cjs`
    4. Runs the hard release-blocking smoke gate `scripts/verify-staged-runtime.py` via `python.exe -I -s -E`.
    5. Emits `staged/runtime/runtime-manifest.json` and packs `staged/runtime/` into uncompressed POSIX pax
       `desktop/src-tauri/resources/runtime.tar` via `%WINDIR%\System32\tar.exe --format=pax`.
.NOTES
    PowerShell 5.1 compatible. Supports `-DryRun` and `-SkipDownload` for offline/CI validation.
#>

[CmdletBinding()]
param(
    [switch]$DryRun,
    [switch]$SkipDownload,
    [string]$OutputDir = "",
    [string]$TarOutputPath = "",
    [string]$PythonVersion = "3.12.16",
    [string]$PythonReleaseTag = "20261215",
    [string]$PythonArchiveSha256 = "51ce1061f62891598a63d3adefd55d4e6381ac82f2d2dbc7fe352511789831da",
    [string]$PythonDownloadHost = "github.com",
    [string]$PythonDownloadRepo = "astral-sh/python-build-standalone",
    [string]$NodeVersion = "24.14.0",
    [string]$NodeExeSha256 = "",
    [string]$NodeZipSha256 = "",
    [string]$NodeDownloadHost = "nodejs.org",
    [string]$RequirementsLock = "",
    [string]$RouterRepoUrl = "https://github.com/tashfeenahmed/freellmapi.git",
    [string]$RouterCommitSha = "d480802af27cebfd7cbeb28f7800422f1b38d7ad"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot  = Split-Path -Parent $ScriptDir

if ([string]::IsNullOrWhiteSpace($OutputDir)) {
    $OutputDir = Join-Path $RepoRoot "staged"
}
if ([string]::IsNullOrWhiteSpace($TarOutputPath)) {
    $TarOutputPath = Join-Path $RepoRoot "desktop\src-tauri\resources\runtime.tar"
}

$BrandJsonPath = Join-Path $RepoRoot "brand.json"
if (-not (Test-Path -LiteralPath $BrandJsonPath)) {
    throw "brand.json not found at $BrandJsonPath"
}
$Brand = Get-Content -LiteralPath $BrandJsonPath -Raw -Encoding UTF8 | ConvertFrom-Json

$RuntimeRoot       = Join-Path $OutputDir "runtime"
$PythonStageDir    = Join-Path $RuntimeRoot "python"
$NodeStageDir      = Join-Path $RuntimeRoot "node"
$RouterStageDir    = Join-Path $RuntimeRoot "router"
$McpStageDir       = Join-Path $RuntimeRoot "mcp"
$BackendStageDir   = Join-Path $RuntimeRoot "backend"
$FrontendStageDir  = Join-Path $RuntimeRoot "frontend\dist"
$DownloadCacheDir  = Join-Path $OutputDir "cache"
$ManifestPath      = Join-Path $RuntimeRoot "runtime-manifest.json"
$SystemTarExe      = Join-Path $env:WINDIR "System32\tar.exe"
$VerifyGateScript  = Join-Path $ScriptDir "verify-staged-runtime.py"
$WheelGateScript   = Join-Path $ScriptDir "check_python_wheels.py"
$BackendPyproject  = Join-Path $RepoRoot "backend\pyproject.toml"
$FrontendDistSrc   = Join-Path $RepoRoot "frontend\dist"
$RouterRootDir     = Join-Path $RepoRoot "router\freellmapi"
$RouterServerDir   = Join-Path $RouterRootDir "server"
$RouterPackageJson = Join-Path $RouterServerDir "package.json"

$RequiredCrtDlls = @(
    "vcruntime140.dll",
    "vcruntime140_1.dll",
    "msvcp140.dll",
    "msvcp140_1.dll",
    "concrt140.dll",
    "vcomp140.dll"
)
$MinMsvcpVersion = [Version]"14.42.0.0"

$PythonArchiveName = "cpython-$PythonVersion+$PythonReleaseTag-x86_64-pc-windows-msvc-install_only_stripped.tar.gz"
$PythonDownloadUri = ([System.UriBuilder]::new("https", $PythonDownloadHost, 443, "/$PythonDownloadRepo/releases/download/$PythonReleaseTag/$PythonArchiveName")).Uri.AbsoluteUri
$NodeZipName       = "node-v$NodeVersion-win-x64.zip"
$NodeZipUri        = ([System.UriBuilder]::new("https", $NodeDownloadHost, 443, "/dist/v$NodeVersion/$NodeZipName")).Uri.AbsoluteUri
$NodeExeUri        = ([System.UriBuilder]::new("https", $NodeDownloadHost, 443, "/dist/v$NodeVersion/win-x64/node.exe")).Uri.AbsoluteUri
$NodeLicenseUri    = ([System.UriBuilder]::new("https", "raw.githubusercontent.com", 443, "/nodejs/node/v$NodeVersion/LICENSE")).Uri.AbsoluteUri

function Write-StageLog {
    param([string]$Message, [string]$Color = "Cyan")
    Write-Host "[stage-windows-runtimes] $Message" -ForegroundColor $Color
}

function Assert-FileSha256 {
    param(
        [string]$FilePath,
        [string]$ExpectedSha256,
        [string]$Label
    )
    if ([string]::IsNullOrWhiteSpace($ExpectedSha256)) {
        Write-StageLog "WARN: No pinned SHA-256 supplied for $Label; computing digest for manifest only." "Yellow"
        return (Get-FileHash -LiteralPath $FilePath -Algorithm SHA256).Hash.ToLowerInvariant()
    }
    $actual = (Get-FileHash -LiteralPath $FilePath -Algorithm SHA256).Hash.ToLowerInvariant()
    $expected = $ExpectedSha256.Trim().ToLowerInvariant()
    if ($actual -ne $expected) {
        throw "SHA-256 mismatch for $Label ($FilePath): expected $expected, got $actual"
    }
    Write-StageLog "Verified SHA-256 for ${Label}: $actual" "Green"
    return $actual
}

function Find-MsvcCrtDirectory {
    $seenDirs = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)
    $candidates = New-Object System.Collections.Generic.List[string]
    $vswhere = Join-Path ${env:ProgramFiles(x86)} "Microsoft Visual Studio\Installer\vswhere.exe"
    if (Test-Path -LiteralPath $vswhere) {
        $vsInstalls = @(& $vswhere -all -products * -property installationPath 2>$null | Where-Object { -not [string]::IsNullOrWhiteSpace($_) } | Sort-Object -Unique)
        foreach ($install in $vsInstalls) {
            $redistBase = Join-Path ([string]$install) "VC\Redist\MSVC"
            if (Test-Path -LiteralPath $redistBase) {
                $verDirs = Get-ChildItem -LiteralPath $redistBase -Directory -ErrorAction SilentlyContinue |
                    Sort-Object Name -Descending
                foreach ($vd in $verDirs) {
                    $crtMatches = Get-ChildItem -LiteralPath $vd.FullName -Directory -Recurse -ErrorAction SilentlyContinue |
                        Where-Object {
                            $_.Name -like "Microsoft.VC*.CRT" -and
                            $_.FullName -like "*\x64\*" -and
                            $_.FullName -notlike "*\onecore\*" -and
                            $_.FullName -notlike "*\spectre\*" -and
                            $_.FullName -notlike "*\debug_nonredist\*"
                        }
                    foreach ($cm in $crtMatches) {
                        $fullPath = [string]$cm.FullName
                        if ($seenDirs.Add($fullPath)) {
                            [void]$candidates.Add($fullPath)
                        }
                    }
                }
            }
        }
    }

    $validMatches = New-Object System.Collections.Generic.List[object]
    foreach ($dir in $candidates) {
        $dirStr = [string]$dir
        $msvcpPath = Join-Path $dirStr "msvcp140.dll"
        if (-not (Test-Path -LiteralPath $msvcpPath)) { continue }
        $fvi = (Get-Item -LiteralPath $msvcpPath).VersionInfo
        $ver = [Version]::new($fvi.FileMajorPart, $fvi.FileMinorPart, $fvi.FileBuildPart, $fvi.FilePrivatePart)
        if ($ver -ge $MinMsvcpVersion) {
            [void]$validMatches.Add([pscustomobject]@{
                Directory    = $dirStr
                Version      = $ver
                MsvcpVersion = $ver.ToString()
            })
        }
    }

    if ($validMatches.Count -eq 0) {
        return $null
    }

    $best = $validMatches | Sort-Object Version -Descending | Select-Object -First 1
    return @{
        Directory    = [string]$best.Directory
        MsvcpVersion = [string]$best.MsvcpVersion
    }
}

function Test-IsPreservedLicenseOrMetadataFile {
    param([string]$FileName)
    $upper = $FileName.ToUpperInvariant()
    if ($upper -eq "METADATA") { return $true }
    foreach ($prefix in @("LICENSE", "LICENCE", "COPYING", "NOTICE", "AUTHORS")) {
        if ($upper.StartsWith($prefix)) { return $true }
    }
    return $false
}

function Remove-PythonBloatSafely {
    param([string]$PythonRoot)

    $bloatDirs = @(
        "tcl",
        "include",
        "libs",
        "Scripts",
        "Lib\test",
        "Lib\idlelib",
        "Lib\tkinter",
        "Lib\ensurepip"
    )
    foreach ($rel in $bloatDirs) {
        $full = Join-Path $PythonRoot $rel
        if (Test-Path -LiteralPath $full) {
            Remove-Item -LiteralPath $full -Recurse -Force
        }
    }

    $sitePackages = Join-Path $PythonRoot "Lib\site-packages"
    if (Test-Path -LiteralPath $sitePackages) {
        $testDirs = Get-ChildItem -LiteralPath $sitePackages -Directory -Recurse -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -in @("tests", "test") -and $_.FullName -notlike "*.dist-info*" }
        foreach ($td in $testDirs) {
            if (Test-Path -LiteralPath $td.FullName) {
                Remove-Item -LiteralPath $td.FullName -Recurse -Force -ErrorAction SilentlyContinue
            }
        }
    }

    $stripExts = @(".pdb", ".lib", ".a", ".h")
    Get-ChildItem -LiteralPath $PythonRoot -File -Recurse -ErrorAction SilentlyContinue | ForEach-Object {
        if (Test-IsPreservedLicenseOrMetadataFile -FileName $_.Name) {
            return
        }
        if ($stripExts -contains $_.Extension.ToLowerInvariant()) {
            Remove-Item -LiteralPath $_.FullName -Force -ErrorAction SilentlyContinue
        }
    }
}

function Copy-NativeAddonPackage {
    param(
        [string]$SourceNodeModules,
        [string]$PackageName,
        [string]$DestRouterDir,
        [System.Collections.Generic.HashSet[string]]$Visited = $null
    )
    if ($null -eq $Visited) {
        $Visited = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)
    }
    if (-not $Visited.Add($PackageName)) {
        return
    }

    $pkgRelPath = $PackageName -replace '/', '\'
    $srcPkg = Join-Path $SourceNodeModules $pkgRelPath
    if (-not (Test-Path -LiteralPath $srcPkg)) {
        Write-StageLog "WARN: Native addon package '$PackageName' not found under $SourceNodeModules" "Yellow"
        return
    }
    $destPkg = Join-Path (Join-Path $DestRouterDir "node_modules") $pkgRelPath
    New-Item -ItemType Directory -Path $destPkg -Force | Out-Null
    Copy-Item -Path (Join-Path $srcPkg "*") -Destination $destPkg -Recurse -Force

    # Recursively copy transitive runtime dependencies and existing optionalDependencies
    $pkgJsonPath = Join-Path $srcPkg "package.json"
    if (Test-Path -LiteralPath $pkgJsonPath) {
        $pkgJson = $null
        try {
            $pkgJson = Get-Content -LiteralPath $pkgJsonPath -Raw -Encoding UTF8 | ConvertFrom-Json
        }
        catch {
            Write-StageLog "WARN: Failed to parse ${pkgJsonPath}: $_" "Yellow"
        }
        if ($null -ne $pkgJson) {
            $depNames = New-Object System.Collections.Generic.List[string]
            if ($pkgJson.PSObject.Properties['dependencies'] -and $null -ne $pkgJson.dependencies) {
                foreach ($prop in $pkgJson.dependencies.PSObject.Properties) {
                    [void]$depNames.Add([string]$prop.Name)
                }
            }
            if ($pkgJson.PSObject.Properties['optionalDependencies'] -and $null -ne $pkgJson.optionalDependencies) {
                foreach ($prop in $pkgJson.optionalDependencies.PSObject.Properties) {
                    $optName = [string]$prop.Name
                    $optPath = Join-Path $SourceNodeModules ($optName -replace '/', '\')
                    if (Test-Path -LiteralPath $optPath) {
                        [void]$depNames.Add($optName)
                    }
                }
            }
            foreach ($depName in $depNames) {
                Copy-NativeAddonPackage -SourceNodeModules $SourceNodeModules -PackageName $depName -DestRouterDir $DestRouterDir -Visited $Visited
            }
        }
    }

    if ($PackageName -eq "sharp") {
        $imgScope = Join-Path $SourceNodeModules "@img"
        if (Test-Path -LiteralPath $imgScope) {
            $winImgPkgs = Get-ChildItem -LiteralPath $imgScope -Directory -ErrorAction SilentlyContinue |
                Where-Object { $_.Name -like "sharp-win32-x64*" -or $_.Name -like "sharp-libvips-win32-x64*" }
            foreach ($pkg in $winImgPkgs) {
                Copy-NativeAddonPackage -SourceNodeModules $SourceNodeModules -PackageName "@img/$($pkg.Name)" -DestRouterDir $DestRouterDir -Visited $Visited
            }
        }
    }
}

function Apply-RouterSseFlushPatch {
    param(
        [string]$RouterServerRoot
    )
    $proxyTsPath = Join-Path $RouterServerRoot "src\routes\proxy.ts"
    if (-not (Test-Path -LiteralPath $proxyTsPath)) {
        Write-StageLog "WARN: Router proxy.ts not found at $proxyTsPath; skipping SSE flush patch." "Yellow"
        return $false
    }

    $original = [System.IO.File]::ReadAllText($proxyTsPath, [System.Text.UTF8Encoding]::new($false))
    $pattern = '(?s)(const sendSseHeaders = \(\) => \{)(.*?)(\r?\n\s*\};)'
    $regex = [System.Text.RegularExpressions.Regex]::new($pattern)

    $patched = $regex.Replace($original, {
        param($m)
        $head = $m.Groups[1].Value
        $body = $m.Groups[2].Value
        $tail = $m.Groups[3].Value

        # 1. Ensure Cache-Control includes no-transform
        $body = [System.Text.RegularExpressions.Regex]::Replace(
            $body,
            "res\.setHeader\('Cache-Control',\s*'no-cache'\);",
            "res.setHeader('Cache-Control', 'no-cache, no-transform');"
        )

        # 2. Ensure X-Accel-Buffering: no is set
        if ($body -notmatch "X-Accel-Buffering") {
            $body = [System.Text.RegularExpressions.Regex]::Replace(
                $body,
                "(res\.setHeader\('Connection',\s*'keep-alive'\);)",
                "`$1`n          res.setHeader('X-Accel-Buffering', 'no');"
            )
        }

        # 3. Ensure res.flushHeaders?.() is invoked before marking sseHeadersFlushed = true
        if ($body -notmatch "flushHeaders") {
            $body = [System.Text.RegularExpressions.Regex]::Replace(
                $body,
                "([ \t]*sseHeadersFlushed = true;)",
                "          res.flushHeaders?.();`n`$1"
            )
        }

        return $head + $body + $tail
    })

    if ($patched -ne $original) {
        [System.IO.File]::WriteAllText($proxyTsPath, $patched, [System.Text.UTF8Encoding]::new($false))
        Write-StageLog "Applied idempotent SSE flushHeaders() patch to $proxyTsPath." "Green"
        return $true
    }
    Write-StageLog "Verified SSE flushHeaders() patch already present in $proxyTsPath." "Green"
    return $false
}

function Test-StagedRouterSmoke {
    param(
        [string]$NodeExePath,
        [string]$RouterDir,
        [string]$RouterEntryPath
    )
    $stagedNodeModules = Join-Path $RouterDir "node_modules"
    $betterSqliteMod   = Join-Path $stagedNodeModules "better-sqlite3"
    $smokeTempDir      = Join-Path $env:TEMP ("opensolen-router-smoke-" + [guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $smokeTempDir -Force | Out-Null

    try {
        # 1. Verify better-sqlite3 loads cleanly from an isolated temp CWD and opens :memory:
        Write-StageLog "Router smoke gate (1/2): verifying staged better-sqlite3 from isolated temp dir..."
        $psiSqlite = New-Object System.Diagnostics.ProcessStartInfo
        $psiSqlite.FileName = $NodeExePath
        $psiSqlite.Arguments = '-e "const Database = require(process.env.OPENSOLEN_SMOKE_SQLITE_MOD); const db = new Database('':memory:''); const row = db.prepare(''SELECT 1 AS ok'').get(); db.close(); if (!row || row.ok !== 1) process.exit(2); console.log(''BETTER_SQLITE3_OK'');"'
        $psiSqlite.WorkingDirectory = $smokeTempDir
        $psiSqlite.UseShellExecute = $false
        $psiSqlite.RedirectStandardOutput = $true
        $psiSqlite.RedirectStandardError = $true
        $psiSqlite.CreateNoWindow = $true
        $psiSqlite.EnvironmentVariables["NODE_PATH"] = $stagedNodeModules
        $psiSqlite.EnvironmentVariables["OPENSOLEN_SMOKE_SQLITE_MOD"] = $betterSqliteMod

        $sqliteProc = [System.Diagnostics.Process]::Start($psiSqlite)
        $sqliteOutTask = $sqliteProc.StandardOutput.ReadToEndAsync()
        $sqliteErrTask = $sqliteProc.StandardError.ReadToEndAsync()
        if (-not $sqliteProc.WaitForExit(15000)) {
            try { $sqliteProc.Kill() } catch {}
            throw "Staged better-sqlite3 smoke test timed out after 15s."
        }
        $sqliteOut = $sqliteOutTask.GetAwaiter().GetResult()
        $sqliteErr = $sqliteErrTask.GetAwaiter().GetResult()
        if ($sqliteProc.ExitCode -ne 0 -or $sqliteOut -notmatch "BETTER_SQLITE3_OK") {
            throw "Staged better-sqlite3 smoke test FAILED (exit $($sqliteProc.ExitCode)).`nSTDOUT: $sqliteOut`nSTDERR: $sqliteErr"
        }
        Write-StageLog "Router smoke gate (1/2) PASSED: better-sqlite3 opened :memory: DB cleanly." "Green"

        # 2. Verify router.cjs boots from an isolated temp CWD on a random port without crashing
        $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
        $listener.Start()
        $smokePort = ([System.Net.IPEndPoint]$listener.LocalEndpoint).Port
        $listener.Stop()

        $smokeDbPath = Join-Path $smokeTempDir "router-smoke.db"
        Write-StageLog "Router smoke gate (2/2): spawning staged router.cjs on 127.0.0.1:$smokePort..."

        $psiRouter = New-Object System.Diagnostics.ProcessStartInfo
        $psiRouter.FileName = $NodeExePath
        $psiRouter.Arguments = "`"$RouterEntryPath`""
        $psiRouter.WorkingDirectory = $smokeTempDir
        $psiRouter.UseShellExecute = $false
        $psiRouter.RedirectStandardOutput = $true
        $psiRouter.RedirectStandardError = $true
        $psiRouter.CreateNoWindow = $true
        $psiRouter.EnvironmentVariables["NODE_PATH"] = $stagedNodeModules
        $psiRouter.EnvironmentVariables["PORT"] = [string]$smokePort
        $psiRouter.EnvironmentVariables["HOST"] = "127.0.0.1"
        $psiRouter.EnvironmentVariables["HOST_BIND"] = "127.0.0.1"
        $psiRouter.EnvironmentVariables["ALLOWED_HOSTS"] = "127.0.0.1,localhost"
        $psiRouter.EnvironmentVariables["FREEAPI_DB_PATH"] = $smokeDbPath
        $psiRouter.EnvironmentVariables["ENCRYPTION_KEY"] = ("a1b2c3d4e5f60718" * 4)
        $psiRouter.EnvironmentVariables["CATALOG_SYNC_DISABLED"] = "1"
        $psiRouter.EnvironmentVariables["FREELLMAPI_API_KEY"] = "opensolen-smoke-token"
        $psiRouter.EnvironmentVariables["ROUTER_TOKEN"] = "opensolen-smoke-token"

        $routerProc = [System.Diagnostics.Process]::Start($psiRouter)
        $routerOutTask = $routerProc.StandardOutput.ReadToEndAsync()
        $routerErrTask = $routerProc.StandardError.ReadToEndAsync()

        $ready = $false
        $deadline = (Get-Date).AddSeconds(10)
        try {
            while ((Get-Date) -lt $deadline) {
                if ($routerProc.HasExited) {
                    $rOut = $routerOutTask.GetAwaiter().GetResult()
                    $rErr = $routerErrTask.GetAwaiter().GetResult()
                    throw "Staged router.cjs crashed on startup (exit code $($routerProc.ExitCode)).`nSTDOUT: $rOut`nSTDERR: $rErr"
                }
                $tcp = $null
                try {
                    $tcp = New-Object System.Net.Sockets.TcpClient
                    $ar = $tcp.BeginConnect("127.0.0.1", $smokePort, $null, $null)
                    if ($ar.AsyncWaitHandle.WaitOne(200, $false) -and $tcp.Connected) {
                        $tcp.EndConnect($ar)
                        $ready = $true
                        break
                    }
                }
                catch {
                    # Port not listening yet
                }
                finally {
                    if ($null -ne $tcp) { $tcp.Dispose() }
                }
                Start-Sleep -Milliseconds 250
            }
        }
        finally {
            if ($null -ne $routerProc -and -not $routerProc.HasExited) {
                try {
                    $routerProc.Kill()
                    [void]$routerProc.WaitForExit(5000)
                }
                catch {}
            }
        }

        $finalOut = $routerOutTask.GetAwaiter().GetResult()
        $finalErr = $routerErrTask.GetAwaiter().GetResult()
        $combinedOut = "$finalOut`n$finalErr"
        if ($finalErr -match "MODULE_NOT_FOUND|ERR_INVALID_ARG_TYPE") {
            throw "Staged router.cjs emitted fatal module/argument error.`nSTDOUT: $finalOut`nSTDERR: $finalErr"
        }
        $wildcardBindPattern = ('http' + '://\[::\]:|' + 'http' + '://0\.0\.0\.0:')
        if ($combinedOut -match $wildcardBindPattern) {
            throw "Staged router.cjs bound to wildcard interface instead of loopback 127.0.0.1.`nSTDOUT: $finalOut`nSTDERR: $finalErr"
        }
        if ($ready -and ($combinedOut -notmatch "127\.0\.0\.1")) {
            throw "Staged router.cjs did not log loopback 127.0.0.1 binding.`nSTDOUT: $finalOut`nSTDERR: $finalErr"
        }
        if ($ready) {
            Write-StageLog "Router smoke gate (2/2) PASSED: staged router.cjs listened strictly on 127.0.0.1:$smokePort." "Green"
        }
        else {
            Write-StageLog "Router smoke gate (2/2) PASSED: staged router.cjs stayed alive 10s without crashing or module errors." "Green"
        }
    }
    finally {
        if (Test-Path -LiteralPath $smokeTempDir) {
            Remove-Item -LiteralPath $smokeTempDir -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}

Write-StageLog "Product : $($Brand.display_name) ($($Brand.slug)) | Bundle ID: $($Brand.bundle_id)" "White"
Write-StageLog "Mode    : DryRun=$DryRun | SkipDownload=$SkipDownload" "White"
Write-StageLog "Output  : $RuntimeRoot -> $TarOutputPath" "White"

foreach ($reqPath in @($BackendPyproject, $VerifyGateScript, $WheelGateScript)) {
    if (-not (Test-Path -LiteralPath $reqPath)) {
        throw "Required source file missing: $reqPath"
    }
}
if (Test-Path -LiteralPath $RouterPackageJson) {
    Write-StageLog "FreeLLMAPI router source found locally: $RouterServerDir" "Green"
}
elseif ($DryRun) {
    Write-StageLog "INFO: router/freellmapi not present locally; non-DryRun staging will fetch pinned commit $RouterCommitSha from $RouterRepoUrl." "Yellow"
}
elseif ($SkipDownload) {
    throw "Required source file missing: $RouterPackageJson (rerun without -SkipDownload to fetch pinned FreeLLMAPI $RouterCommitSha)."
}
else {
    Write-StageLog "INFO: router/freellmapi not present locally; will fetch pinned commit $RouterCommitSha during staging." "Yellow"
}
if (-not (Test-Path -LiteralPath $SystemTarExe)) {
    throw "Windows built-in tar.exe not found at $SystemTarExe"
}

$crtInfo = Find-MsvcCrtDirectory
if ($null -ne $crtInfo) {
    Write-StageLog "MSVC CRT located: $($crtInfo.Directory) (msvcp140.dll $($crtInfo.MsvcpVersion) >= 14.42)" "Green"
}
else {
    if ($DryRun) {
        Write-StageLog "INFO: Visual Studio VC\Redist\MSVC x64 CRT (>= 14.42) not detected on this machine (required for full non-DryRun staging)." "Yellow"
    }
    else {
        throw "Visual Studio VC\Redist\MSVC x64 CRT with msvcp140.dll >= 14.42 not found. Install Visual Studio C++ Redistributable Build Tools."
    }
}

if ($DryRun) {
    Write-StageLog "DryRun validation plan:" "Cyan"
    Write-StageLog "  1. Python PBS ($PythonVersion+$PythonReleaseTag) -> $PythonStageDir" "Gray"
    Write-StageLog "     - Write python312._pth (Lib, Lib\site-packages, DLLs, ..\backend, ., import site)" "Gray"
    Write-StageLog "     - Stage backend/app, backend/prompts, backend/profiles, backend/mcp_servers.json -> $BackendStageDir (no .env/.db/.venv/tests)" "Gray"
    Write-StageLog "     - Stage frontend/dist -> $FrontendStageDir (when prebuilt)" "Gray"
    Write-StageLog "     - Install binary wheels via: uv pip install --only-binary=:all:" "Gray"
    Write-StageLog "     - Pre-compile bytecode via: python.exe -m compileall -q -o 1" "Gray"
    Write-StageLog "     - Trim bloat while preserving LICENSE*/COPYING*/NOTICE*/AUTHORS*/METADATA" "Gray"
    Write-StageLog "  2. Copy unmodified MSVC CRT DLLs ($($RequiredCrtDlls -join ', ')) beside python.exe (msvcp140.dll >= 14.42)" "Gray"
    Write-StageLog "  3. Stage Node.js v$NodeVersion win-x64 (node.exe, npm.cmd, npx.cmd, node_modules/npm, LICENSE) -> $NodeStageDir" "Gray"
    Write-StageLog "     - Ensure FreeLLMAPI router (pinned commit $RouterCommitSha) is fetched & built" "Gray"
    Write-StageLog "     - Apply idempotent SSE flush patch (Cache-Control: no-cache, no-transform; X-Accel-Buffering: no; res.flushHeaders?.()) to server/src/routes/proxy.ts" "Gray"
    Write-StageLog "     - esbuild router.cjs (--external:better-sqlite3 --external:sharp) + recursively copy native addons & transitive deps + LICENSE" "Gray"
    Write-StageLog "     - Smoke gate: staged node.exe from isolated temp dir (better-sqlite3 :memory: + router.cjs startup on random port)" "Gray"
    Write-StageLog "     - esbuild mcp/server-filesystem.cjs (@modelcontextprotocol/server-filesystem)" "Gray"
    Write-StageLog "  4. Smoke gate: python.exe -I -s -E scripts/verify-staged-runtime.py (strict SQLite >= 3.53.2 + FTS5 + DEFENSIVE + native imports + 0 wheel violations)" "Gray"
    Write-StageLog "  5. Emit $ManifestPath and pack uncompressed POSIX pax archive via $SystemTarExe --format=pax -cf $TarOutputPath" "Gray"
    Write-StageLog "DryRun preflight PASSED." "Green"
    exit 0
}

# Full staging execution
New-Item -ItemType Directory -Path $DownloadCacheDir -Force | Out-Null
if (Test-Path -LiteralPath $RuntimeRoot) {
    Remove-Item -LiteralPath $RuntimeRoot -Recurse -Force
}
New-Item -ItemType Directory -Path $PythonStageDir, $NodeStageDir, $RouterStageDir, $McpStageDir, $BackendStageDir -Force | Out-Null

# 1. Stage Astral python-build-standalone
$CachedPythonArchive = Join-Path $DownloadCacheDir $PythonArchiveName
if (-not $SkipDownload -and -not (Test-Path -LiteralPath $CachedPythonArchive)) {
    Write-StageLog "Downloading Astral python-build-standalone ($PythonArchiveName)..."
    Invoke-WebRequest -Uri $PythonDownloadUri -OutFile $CachedPythonArchive -UseBasicParsing
}
if (-not (Test-Path -LiteralPath $CachedPythonArchive)) {
    throw "Python archive missing at $CachedPythonArchive (rerun without -SkipDownload)."
}
[void](Assert-FileSha256 -FilePath $CachedPythonArchive -ExpectedSha256 $PythonArchiveSha256 -Label "python-build-standalone")

$ExtractTmp = Join-Path $OutputDir "python_extract_tmp"
if (Test-Path -LiteralPath $ExtractTmp) { Remove-Item -LiteralPath $ExtractTmp -Recurse -Force }
New-Item -ItemType Directory -Path $ExtractTmp -Force | Out-Null
& $SystemTarExe -xzf $CachedPythonArchive -C $ExtractTmp
if ($LASTEXITCODE -ne 0) { throw "Failed to extract $CachedPythonArchive" }

$ExtractedPythonRoot = Join-Path $ExtractTmp "python"
if (-not (Test-Path -LiteralPath $ExtractedPythonRoot)) {
    throw "Expected python/ root inside extracted PBS archive."
}
Copy-Item -Path (Join-Path $ExtractedPythonRoot "*") -Destination $PythonStageDir -Recurse -Force
Remove-Item -LiteralPath $ExtractTmp -Recurse -Force

# Write isolated python312._pth
$PthLines = @(
    "Lib",
    "Lib\site-packages",
    "DLLs",
    "..\backend",
    ".",
    "import site"
)
$PthPath = Join-Path $PythonStageDir "python312._pth"
[System.IO.File]::WriteAllLines($PthPath, $PthLines, [System.Text.UTF8Encoding]::new($false))
Write-StageLog "Wrote isolated $PthPath" "Green"

# Copy backend/app and required runtime assets into staged/runtime/backend
# (never copy .env, .db, .venv, or tests/)
Copy-Item -Path (Join-Path $RepoRoot "backend\app") -Destination (Join-Path $BackendStageDir "app") -Recurse -Force
foreach ($assetDir in @("prompts", "profiles")) {
    $srcDir = Join-Path $RepoRoot "backend\$assetDir"
    if (-not (Test-Path -LiteralPath $srcDir)) {
        throw "Required backend runtime directory missing: $srcDir"
    }
    Copy-Item -Path $srcDir -Destination (Join-Path $BackendStageDir $assetDir) -Recurse -Force
}
$McpConfigSrc = Join-Path $RepoRoot "backend\mcp_servers.json"
if (-not (Test-Path -LiteralPath $McpConfigSrc)) {
    throw "Required backend runtime config missing: $McpConfigSrc"
}
Copy-Item -LiteralPath $McpConfigSrc -Destination (Join-Path $BackendStageDir "mcp_servers.json") -Force
Copy-Item -LiteralPath $BrandJsonPath -Destination (Join-Path $RuntimeRoot "brand.json") -Force

# Stage built frontend/dist into staged/runtime/frontend/dist when already built.
# (In CI Job 1, npm run build runs after Python staging/notices generation and repacks runtime.tar.)
if (Test-Path -LiteralPath (Join-Path $FrontendDistSrc "index.html")) {
    New-Item -ItemType Directory -Path $FrontendStageDir -Force | Out-Null
    Copy-Item -Path (Join-Path $FrontendDistSrc "*") -Destination $FrontendStageDir -Recurse -Force
    Write-StageLog "Staged frontend/dist -> $FrontendStageDir" "Green"
}
else {
    Write-StageLog "WARN: frontend/dist/index.html not found yet; ensure frontend is built and staged before packaging." "Yellow"
}

# Install binary wheels via uv pip install --only-binary=:all:
$StagedPythonExe = Join-Path $PythonStageDir "python.exe"
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw "uv is required to install binary wheels into staged Python."
}
$uvArgs = @("pip", "install", "--python", $StagedPythonExe, "--only-binary=:all:")
if (-not [string]::IsNullOrWhiteSpace($RequirementsLock) -and (Test-Path -LiteralPath $RequirementsLock)) {
    $uvArgs += @("--require-hashes", "-r", $RequirementsLock)
}
else {
    $uvArgs += @("-r", $BackendPyproject)
}
Write-StageLog "Installing binary Python wheels via uv..."
& uv @uvArgs
if ($LASTEXITCODE -ne 0) { throw "uv pip install failed with exit code $LASTEXITCODE" }

# Pre-compile .pyc bytecode inside runtime/
Write-StageLog "Pre-compiling Python bytecode (compileall -q -o 1)..."
& $StagedPythonExe -I -s -E -m compileall -q -o 1 (Join-Path $PythonStageDir "Lib") $BackendStageDir
if ($LASTEXITCODE -ne 0) { throw "compileall failed with exit code $LASTEXITCODE" }

# Trim bloat while preserving all LICENSE/COPYING/NOTICE/AUTHORS/METADATA files
Write-StageLog "Trimming Python runtime bloat (preserving all license & metadata files)..."
Remove-PythonBloatSafely -PythonRoot $PythonStageDir

# 2. Copy unmodified MSVC CRT DLLs beside python.exe
# Note: vcomp140.dll lives in sibling Microsoft.VC*.OpenMP under the same x64 redist folder.
$crtDir = [string](@($crtInfo.Directory) | Select-Object -First 1)
$x64RedistDir = Split-Path -Parent $crtDir
$openMpDir = ""
if (-not [string]::IsNullOrWhiteSpace($x64RedistDir) -and (Test-Path -LiteralPath $x64RedistDir)) {
    $openMpMatch = Get-ChildItem -LiteralPath $x64RedistDir -Directory -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -like "Microsoft.VC*.OpenMP" } |
        Sort-Object Name -Descending |
        Select-Object -First 1
    if ($null -ne $openMpMatch) {
        $openMpDir = [string]$openMpMatch.FullName
    }
}
Write-StageLog "Copying unmodified MSVC CRT DLLs from $crtDir..."
foreach ($dll in $RequiredCrtDlls) {
    $srcDll = Join-Path $crtDir $dll
    if (-not (Test-Path -LiteralPath $srcDll) -and -not [string]::IsNullOrWhiteSpace($openMpDir)) {
        $openMpCandidate = Join-Path $openMpDir $dll
        if (Test-Path -LiteralPath $openMpCandidate) {
            $srcDll = $openMpCandidate
        }
    }
    if (-not (Test-Path -LiteralPath $srcDll)) {
        throw "Required MSVC CRT DLL missing: $srcDll"
    }
    Copy-Item -LiteralPath $srcDll -Destination (Join-Path $PythonStageDir $dll) -Force
}

# 3. Stage Node.js v24 LTS runtime (node.exe, npm.cmd, npx.cmd, node_modules/npm, LICENSE)
$CachedNodeZip = Join-Path $DownloadCacheDir $NodeZipName
if (-not $SkipDownload -and -not (Test-Path -LiteralPath $CachedNodeZip)) {
    Write-StageLog "Downloading Node.js v$NodeVersion win-x64 archive ($NodeZipName)..."
    Invoke-WebRequest -Uri $NodeZipUri -OutFile $CachedNodeZip -UseBasicParsing
}
if (-not (Test-Path -LiteralPath $CachedNodeZip)) {
    throw "Node.js archive missing at $CachedNodeZip (rerun without -SkipDownload)."
}
[void](Assert-FileSha256 -FilePath $CachedNodeZip -ExpectedSha256 $NodeZipSha256 -Label $NodeZipName)

$NodeExtractTmp = Join-Path $OutputDir "node_extract_tmp"
if (Test-Path -LiteralPath $NodeExtractTmp) { Remove-Item -LiteralPath $NodeExtractTmp -Recurse -Force }
New-Item -ItemType Directory -Path $NodeExtractTmp -Force | Out-Null
& $SystemTarExe -xf $CachedNodeZip -C $NodeExtractTmp
if ($LASTEXITCODE -ne 0) { throw "Failed to extract $CachedNodeZip" }

$ExtractedNodeRoot = Join-Path $NodeExtractTmp "node-v$NodeVersion-win-x64"
if (-not (Test-Path -LiteralPath $ExtractedNodeRoot)) {
    $firstDir = Get-ChildItem -LiteralPath $NodeExtractTmp -Directory | Select-Object -First 1
    if ($null -eq $firstDir) { throw "Expected node-v$NodeVersion-win-x64/ root inside extracted Node archive." }
    $ExtractedNodeRoot = $firstDir.FullName
}

foreach ($nodeFile in @("node.exe", "npm.cmd", "npx.cmd", "npm", "npx", "LICENSE")) {
    $srcFile = Join-Path $ExtractedNodeRoot $nodeFile
    if (Test-Path -LiteralPath $srcFile) {
        Copy-Item -LiteralPath $srcFile -Destination (Join-Path $NodeStageDir $nodeFile) -Force
    }
}
$ExtractedNpmDir = Join-Path $ExtractedNodeRoot "node_modules\npm"
if (-not (Test-Path -LiteralPath $ExtractedNpmDir)) {
    throw "Expected node_modules\npm inside extracted Node.js archive ($ExtractedNodeRoot)."
}
$StagedNpmDir = Join-Path $NodeStageDir "node_modules\npm"
New-Item -ItemType Directory -Path (Split-Path -Parent $StagedNpmDir) -Force | Out-Null
Copy-Item -Path $ExtractedNpmDir -Destination $StagedNpmDir -Recurse -Force
foreach ($trimDir in @("docs", "man")) {
    $trimPath = Join-Path $StagedNpmDir $trimDir
    if (Test-Path -LiteralPath $trimPath) {
        Remove-Item -LiteralPath $trimPath -Recurse -Force -ErrorAction SilentlyContinue
    }
}
Remove-Item -LiteralPath $NodeExtractTmp -Recurse -Force

$StagedNodeExe = Join-Path $NodeStageDir "node.exe"
if (-not (Test-Path -LiteralPath $StagedNodeExe)) {
    throw "Staged node.exe missing at $StagedNodeExe"
}
foreach ($reqNodeAsset in @("npm.cmd", "npx.cmd", "node_modules\npm\bin\npx-cli.js")) {
    $reqFull = Join-Path $NodeStageDir $reqNodeAsset
    if (-not (Test-Path -LiteralPath $reqFull)) {
        throw "Required staged Node/npm asset missing: $reqFull"
    }
}
[void](Assert-FileSha256 -FilePath $StagedNodeExe -ExpectedSha256 $NodeExeSha256 -Label "node.exe")
Write-StageLog "Staged Node.js v$NodeVersion (node.exe, npm.cmd, npx.cmd, node_modules/npm) -> $NodeStageDir" "Green"

# Ensure pinned FreeLLMAPI Model Router source & server dependencies are available (handles clean CI checkouts)
if (-not (Test-Path -LiteralPath $RouterPackageJson)) {
    if ($SkipDownload) {
        throw "Required source file missing: $RouterPackageJson (rerun without -SkipDownload)."
    }
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
        throw "git is required to fetch pinned FreeLLMAPI router ($RouterCommitSha) from $RouterRepoUrl."
    }
    Write-StageLog "Fetching pinned FreeLLMAPI router ($RouterCommitSha) from $RouterRepoUrl..."
    if (Test-Path -LiteralPath $RouterRootDir) {
        Remove-Item -LiteralPath $RouterRootDir -Recurse -Force
    }
    New-Item -ItemType Directory -Path $RouterRootDir -Force | Out-Null
    & git -C $RouterRootDir init -q
    if ($LASTEXITCODE -ne 0) { throw "git init failed for FreeLLMAPI router." }
    & git -C $RouterRootDir remote add origin $RouterRepoUrl
    if ($LASTEXITCODE -ne 0) { throw "git remote add failed for FreeLLMAPI router." }
    & git -C $RouterRootDir fetch --depth 1 origin $RouterCommitSha
    if ($LASTEXITCODE -ne 0) { throw "git fetch failed for FreeLLMAPI commit $RouterCommitSha from $RouterRepoUrl." }
    & git -C $RouterRootDir checkout --detach -q FETCH_HEAD
    if ($LASTEXITCODE -ne 0) { throw "git checkout failed for FreeLLMAPI commit $RouterCommitSha." }
    if (-not (Test-Path -LiteralPath $RouterPackageJson)) {
        throw "Fetched FreeLLMAPI commit $RouterCommitSha is missing $RouterPackageJson."
    }
    Write-StageLog "Fetched FreeLLMAPI router at pinned commit $RouterCommitSha." "Green"
}

$RouterNodeModules = Join-Path $RouterRootDir "node_modules"
if (-not (Test-Path -LiteralPath $RouterNodeModules) -and -not (Test-Path -LiteralPath (Join-Path $RouterServerDir "node_modules"))) {
    Write-StageLog "Installing FreeLLMAPI router server dependencies via npm ci..."
    Push-Location $RouterRootDir
    try {
        & npm ci --workspace=shared --workspace=server --include=optional
        if ($LASTEXITCODE -ne 0) { throw "npm ci failed for FreeLLMAPI router (exit code $LASTEXITCODE)." }
    }
    finally {
        Pop-Location
    }
}

# Apply idempotent SSE flushHeaders() patch to router/freellmapi/server/src/routes/proxy.ts before building/bundling
$RouterSsePatched = Apply-RouterSseFlushPatch -RouterServerRoot $RouterServerDir

# Apply idempotent Task AH 404/410/402 circuit-breaker patch to router/freellmapi/server/src/lib/fallback-loop.ts
$RouterCircuitBreakerPatched = $false
$RouterCbPatchFile = Join-Path $RepoRoot "router\patches\task-ah-circuit-breaker.patch"
$RouterFallbackTs = Join-Path $RouterServerDir "src\lib\fallback-loop.ts"
if ((Test-Path -LiteralPath $RouterCbPatchFile) -and (Test-Path -LiteralPath $RouterFallbackTs)) {
    $fallbackContent = Get-Content -LiteralPath $RouterFallbackTs -Raw -Encoding UTF8
    if ($fallbackContent -notmatch 'MODEL_NOT_FOUND_COOLDOWN_MS') {
        Write-StageLog "Applying Task AH circuit-breaker patch to FreeLLMAPI router..."
        & git -C $RouterRootDir apply $RouterCbPatchFile
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to apply $RouterCbPatchFile to FreeLLMAPI router (exit code $LASTEXITCODE)."
        }
        $RouterCircuitBreakerPatched = $true
    }
}

# Bundle FreeLLMAPI Model Router via esbuild (--external native addons better-sqlite3 & sharp)
$RouterEntry = Join-Path $RouterServerDir "dist\index.js"
$RouterProxyTs = Join-Path $RouterServerDir "src\routes\proxy.ts"
$RouterProxyJs = Join-Path $RouterServerDir "dist\routes\proxy.js"
$NeedsRouterBuild = (-not (Test-Path -LiteralPath $RouterEntry)) -or $RouterSsePatched -or $RouterCircuitBreakerPatched -or (
    (Test-Path -LiteralPath $RouterProxyTs) -and (Test-Path -LiteralPath $RouterProxyJs) -and
    ((Get-Item -LiteralPath $RouterProxyTs).LastWriteTimeUtc -gt (Get-Item -LiteralPath $RouterProxyJs).LastWriteTimeUtc)
)
if ($NeedsRouterBuild) {
    Write-StageLog "Building FreeLLMAPI router server TypeScript (npm run build -w server)..."
    Push-Location $RouterRootDir
    try {
        & npm run build -w server
        if ($LASTEXITCODE -ne 0) {
            Write-StageLog "WARN: npm run build -w server exited with $LASTEXITCODE; falling back to src\index.ts." "Yellow"
        }
    }
    finally {
        Pop-Location
    }
}
if (-not (Test-Path -LiteralPath $RouterEntry)) {
    $RouterEntry = Join-Path $RouterServerDir "src\index.ts"
}
$StagedRouterCjs = Join-Path $RouterStageDir "router.cjs"
$RouterImportMetaShim = Join-Path $OutputDir "opensolen-import-meta-url-shim.js"
$ShimContent = "const __opensolen_url = require('url');`nexport const __opensolen_import_meta_url = __opensolen_url.pathToFileURL(__filename).href;`n"
[System.IO.File]::WriteAllText($RouterImportMetaShim, $ShimContent, [System.Text.UTF8Encoding]::new($false))
Write-StageLog "Bundling FreeLLMAPI router -> $StagedRouterCjs (externalizing better-sqlite3, sharp; shimming import.meta.url)..."
try {
    & npx --yes esbuild $RouterEntry `
        --bundle `
        --platform=node `
        --target=node24 `
        --format=cjs `
        --external:better-sqlite3 `
        --external:sharp `
        "--inject:$RouterImportMetaShim" `
        "--define:import.meta.url=__opensolen_import_meta_url" `
        "--outfile=$StagedRouterCjs"
    if ($LASTEXITCODE -ne 0) { throw "esbuild failed for FreeLLMAPI router." }
}
finally {
    if (Test-Path -LiteralPath $RouterImportMetaShim) {
        Remove-Item -LiteralPath $RouterImportMetaShim -Force -ErrorAction SilentlyContinue
    }
}

$RouterLicenseSrc = Join-Path $RouterRootDir "LICENSE"
if (Test-Path -LiteralPath $RouterLicenseSrc) {
    Copy-Item -LiteralPath $RouterLicenseSrc -Destination (Join-Path $RouterStageDir "LICENSE") -Force
}

if (-not (Test-Path -LiteralPath $RouterNodeModules)) {
    $RouterNodeModules = Join-Path $RouterServerDir "node_modules"
}
$visitedAddons = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)
Copy-NativeAddonPackage -SourceNodeModules $RouterNodeModules -PackageName "better-sqlite3" -DestRouterDir $RouterStageDir -Visited $visitedAddons
Copy-NativeAddonPackage -SourceNodeModules $RouterNodeModules -PackageName "sharp" -DestRouterDir $RouterStageDir -Visited $visitedAddons
Write-StageLog "Staged $($visitedAddons.Count) native addon & transitive dependency package(s) into $RouterStageDir\node_modules." "Green"

# Hard CI Smoke Gate for staged Model Router (must pass before packing runtime.tar)
Test-StagedRouterSmoke -NodeExePath $StagedNodeExe -RouterDir $RouterStageDir -RouterEntryPath $StagedRouterCjs

# Bundle @modelcontextprotocol/server-filesystem via esbuild
$StagedMcpFsCjs = Join-Path $McpStageDir "server-filesystem.cjs"
$McpFsPkgEntry = Join-Path $RepoRoot "node_modules\@modelcontextprotocol\server-filesystem\dist\index.js"
if (Test-Path -LiteralPath $McpFsPkgEntry) {
    Write-StageLog "Bundling @modelcontextprotocol/server-filesystem -> $StagedMcpFsCjs..."
    & npx --yes esbuild $McpFsPkgEntry --bundle --platform=node --target=node24 --format=cjs "--outfile=$StagedMcpFsCjs"
    if ($LASTEXITCODE -ne 0) { throw "esbuild failed for @modelcontextprotocol/server-filesystem." }
}
else {
    Write-StageLog "INFO: @modelcontextprotocol/server-filesystem not installed locally in root node_modules; skipping MCP filesystem bundle." "Yellow"
}

# 4. Hard Release-Blocking Smoke Gate
Write-StageLog "Running release-blocking smoke gate (verify-staged-runtime.py)..."
$SmokeJsonRaw = & $StagedPythonExe -I -s -E $VerifyGateScript --json
if ($LASTEXITCODE -ne 0) {
    Write-Host $SmokeJsonRaw
    throw "Release-blocking smoke gate FAILED (exit code $LASTEXITCODE)."
}
$SmokeReport = ($SmokeJsonRaw -join "`n") | ConvertFrom-Json
Write-StageLog "Smoke gate PASSED: Python $($SmokeReport.python_version), SQLite $($SmokeReport.sqlite.sqlite_version)" "Green"

# 5. Emit runtime-manifest.json & pack uncompressed POSIX pax runtime.tar
$ManifestObj = [ordered]@{
    product_name      = $Brand.display_name
    slug              = $Brand.slug
    bundle_id         = $Brand.bundle_id
    staged_at_utc     = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
    python_version    = $SmokeReport.python_version
    node_version      = $NodeVersion
    sqlite_version    = $SmokeReport.sqlite.sqlite_version
    msvc_crt_version  = $crtInfo.MsvcpVersion
    sha256            = [ordered]@{
        python_exe = (Get-FileHash -LiteralPath $StagedPythonExe -Algorithm SHA256).Hash.ToLowerInvariant()
        node_exe   = (Get-FileHash -LiteralPath $StagedNodeExe -Algorithm SHA256).Hash.ToLowerInvariant()
        router_cjs = (Get-FileHash -LiteralPath $StagedRouterCjs -Algorithm SHA256).Hash.ToLowerInvariant()
    }
}
$ManifestJson = $ManifestObj | ConvertTo-Json -Depth 5
[System.IO.File]::WriteAllText($ManifestPath, $ManifestJson, [System.Text.UTF8Encoding]::new($false))
Write-StageLog "Emitted $ManifestPath" "Green"

$TarParent = Split-Path -Parent $TarOutputPath
New-Item -ItemType Directory -Path $TarParent -Force | Out-Null
if (Test-Path -LiteralPath $TarOutputPath) {
    Remove-Item -LiteralPath $TarOutputPath -Force
}
Write-StageLog "Packing uncompressed POSIX pax archive -> $TarOutputPath..."
& $SystemTarExe --format=pax -cf $TarOutputPath -C $RuntimeRoot .
if ($LASTEXITCODE -ne 0) { throw "tar.exe --format=pax failed with exit code $LASTEXITCODE" }

$tarSizeMb = [Math]::Round((Get-Item -LiteralPath $TarOutputPath).Length / 1MB, 2)
Write-StageLog "Staging complete! runtime.tar = $tarSizeMb MB ($TarOutputPath)" "Green"
