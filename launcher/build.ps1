# Builds Comfy Planner.exe, comfy-planner-mcp.exe (the stdio bridge for AI agents) and the "Comfy Planner" Desktop shortcut.
#
# Uses the .NET Framework C# compiler that ships with Windows (C# 5) and one pinned NuGet package,
# Microsoft.Web.WebView2 (the SDK for the app window). The package is downloaded from api.nuget.org on
# the first build, checked against the SHA-256 below, and only two DLLs are taken out of it. Nothing
# in the package is run.
#
#   launcher\build.ps1
#
# Compiles launcher\Launcher.cs and launcher\AppWindow.cs with launcher\icon.ico (the brand mark, see
# launcher\make_icons.py) and launcher\app.manifest (per-monitor DPI awareness), copies the WebView2 DLLs
# next to the exe, and creates the Desktop shortcut that points at the exe.
#
# launcher\McpBridge.cs becomes comfy-planner-mcp.exe, a console program (same icon and version) that an AI agent
# starts as a local MCP server; it starts the app when needed (see the header of McpBridge.cs). It uses only
# assemblies that ship with .NET Framework.
#
# Stop Comfy Planner first (tray menu > Quit, or:  "Comfy Planner.exe" --quit): a running exe cannot be replaced.
# The same goes for comfy-planner-mcp.exe: an agent that is using it holds it open, so close the agent first.
#
# -NoShortcut skips the Desktop shortcut (scripts\build_release.ps1 uses it: the installer makes its own shortcuts).
# -Version 1.2.3 is the number stamped into the exe's file properties and shown in the tray menu. Without it the version in
# pyproject.toml is used (scripts\build_release.ps1 passes its own, so the exe, the installer and the app agree).

param(
    [switch]$NoShortcut,
    [string]$Version
)

$ErrorActionPreference = 'Stop'

$launcherDir = $PSScriptRoot
$root = Split-Path -Parent $launcherDir
$iconPath = Join-Path $launcherDir 'icon.ico'
$manifestPath = Join-Path $launcherDir 'app.manifest'
$exePath = Join-Path $root 'Comfy Planner.exe'
$bridgeExePath = Join-Path $root 'comfy-planner-mcp.exe'
$bridgeSourcePath = Join-Path $launcherDir 'McpBridge.cs'
$sourcePaths = @((Join-Path $launcherDir 'Launcher.cs'), (Join-Path $launcherDir 'AppWindow.cs'))
$csc = 'C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe'

# --- version ---------------------------------------------------------------

if (-not $Version) {
    $match = [regex]::Match((Get-Content -Raw -LiteralPath (Join-Path $root 'pyproject.toml')), '(?m)^version\s*=\s*"([^"]+)"')
    if (-not $match.Success) {
        throw 'no version found in pyproject.toml'
    }
    $Version = $match.Groups[1].Value
}
if ($Version -notmatch '^\d+\.\d+\.\d+$') {
    throw "version '$Version' is not in the form 1.2.3"
}

# The WebView2 SDK. To update: change the version and the hash (the hash is NuGet's .nupkg, sha256).
$webView2Version = '1.0.4258.31'
$webView2Sha256 = '56F7F4B8BF9AEE4B8EFEFBBDD4F67D5F74EBD1B100ED0806DA71BF76AF481AA9'
$webView2Url = "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$webView2Version/microsoft.web.webview2.$webView2Version.nupkg"
$sdkDir = Join-Path $launcherDir "webview2\$webView2Version"       # git-ignored
$packagePath = Join-Path $sdkDir "Microsoft.Web.WebView2.$webView2Version.nupkg"
# package entry -> file name. The x64 loader goes with the x64 build below.
$sdkFiles = [ordered]@{
    'lib/net462/Microsoft.Web.WebView2.Core.dll'   = 'Microsoft.Web.WebView2.Core.dll'
    'runtimes/win-x64/native/WebView2Loader.dll'   = 'WebView2Loader.dll'
}

if (-not (Test-Path $csc)) {
    throw "C# compiler not found: $csc (is .NET Framework 4.x installed?)"
}

# --- icon ------------------------------------------------------------------
# launcher\icon.ico (16 to 256 px) is generated with the brand mark by launcher\make_icons.py, which also writes the
# web icons in ui\public. Run it first when the mark changes:
#   uv run --with pillow python launcher\make_icons.py
if (-not (Test-Path $bridgeSourcePath)) {
    throw "bridge source not found: $bridgeSourcePath"
}
if (-not (Test-Path $iconPath)) {
    throw "icon not found: $iconPath (run launcher\make_icons.py)"
}
if (-not (Test-Path $manifestPath)) {
    throw "manifest not found: $manifestPath"
}

# --- WebView2 SDK ----------------------------------------------------------

function Test-PackageHash {
    $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $packagePath).Hash
    if ($actual -ne $webView2Sha256) {
        Remove-Item -LiteralPath $packagePath -Force
        throw "WebView2 package hash mismatch: expected $webView2Sha256 but got $actual. The file was deleted. Not using it."
    }
}

$missing = @($sdkFiles.Values | Where-Object { -not (Test-Path (Join-Path $sdkDir "lib\$_")) })
if ($missing.Count -gt 0) {
    New-Item -ItemType Directory -Force -Path $sdkDir | Out-Null

    if (-not (Test-Path $packagePath)) {
        Write-Host "Downloading Microsoft.Web.WebView2 $webView2Version from api.nuget.org ..."
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        $part = "$packagePath.part"
        $savedProgress = $ProgressPreference
        $ProgressPreference = 'SilentlyContinue'
        try {
            Invoke-WebRequest -Uri $webView2Url -OutFile $part -UseBasicParsing
        }
        finally {
            $ProgressPreference = $savedProgress
        }
        Move-Item -LiteralPath $part -Destination $packagePath -Force
    }
    Test-PackageHash

    # A .nupkg is a zip. Read the wanted entries by exact name; nothing else is extracted or run.
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $libDir = Join-Path $sdkDir 'lib'
    New-Item -ItemType Directory -Force -Path $libDir | Out-Null
    $zip = [System.IO.Compression.ZipFile]::OpenRead($packagePath)
    try {
        foreach ($entryName in $sdkFiles.Keys) {
            $entry = $zip.GetEntry($entryName)
            if ($null -eq $entry) {
                throw "WebView2 package has no entry $entryName"
            }
            [System.IO.Compression.ZipFileExtensions]::ExtractToFile($entry, (Join-Path $libDir $sdkFiles[$entryName]), $true)
        }
    }
    finally {
        $zip.Dispose()
    }
}
elseif (Test-Path $packagePath) {
    Test-PackageHash
}
$coreDll = Join-Path $sdkDir 'lib\Microsoft.Web.WebView2.Core.dll'

# --- compile ---------------------------------------------------------------
# x64, to match the x64 WebView2Loader.dll.

# The version goes into the exe as assembly attributes (file properties: File version, Product version). They live in a
# generated file in the temp folder, so no version number is kept in the C# sources.
function New-VersionFile {
    param([string]$Title)
    $file = Join-Path ([IO.Path]::GetTempPath()) "comfy-planner-version-$PID-$([guid]::NewGuid().ToString('N')).cs"
    $source = @"
using System.Reflection;
[assembly: AssemblyTitle("$Title")]
[assembly: AssemblyProduct("Comfy Planner")]
[assembly: AssemblyVersion("$Version.0")]
[assembly: AssemblyFileVersion("$Version.0")]
[assembly: AssemblyInformationalVersion("$Version")]
"@
    [IO.File]::WriteAllText($file, $source, (New-Object Text.UTF8Encoding($false)))
    return $file
}

$versionFile = New-VersionFile 'Comfy Planner'
$bridgeVersionFile = New-VersionFile 'Comfy Planner MCP bridge'
try {
    & $csc /nologo /target:winexe /platform:x64 "/win32icon:$iconPath" "/win32manifest:$manifestPath" `
        /r:System.Windows.Forms.dll /r:System.Drawing.dll "/r:$coreDll" "/out:$exePath" $sourcePaths $versionFile
    if ($LASTEXITCODE -ne 0) {
        throw "csc failed with exit code $LASTEXITCODE"
    }

    # The bridge: a console program, no manifest, no WebView2.
    & $csc /nologo /target:exe /platform:x64 "/win32icon:$iconPath" `
        /r:System.Net.Http.dll /r:System.Web.Extensions.dll "/out:$bridgeExePath" $bridgeSourcePath $bridgeVersionFile
    if ($LASTEXITCODE -ne 0) {
        throw "csc failed for the bridge with exit code $LASTEXITCODE"
    }
}
finally {
    Remove-Item -LiteralPath $versionFile, $bridgeVersionFile -Force -ErrorAction SilentlyContinue
}
foreach ($built in @($exePath, $bridgeExePath)) {
    if (-not (Test-Path $built)) {
        throw "the compiler did not produce $built"
    }
}

# The exe finds the WebView2 DLLs in its own folder.
foreach ($name in $sdkFiles.Values) {
    $from = Join-Path $sdkDir "lib\$name"
    $to = Join-Path $root $name
    if (-not (Test-Path $to) -or ((Get-FileHash -LiteralPath $from).Hash -ne (Get-FileHash -LiteralPath $to).Hash)) {
        Copy-Item -LiteralPath $from -Destination $to -Force
    }
}

# --- Desktop shortcut ------------------------------------------------------

$lnkPath = $null
if (-not $NoShortcut) {
    $desktop = [Environment]::GetFolderPath('Desktop')
    $lnkPath = Join-Path $desktop 'Comfy Planner.lnk'
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut($lnkPath)
    $shortcut.TargetPath = $exePath
    $shortcut.WorkingDirectory = $root
    $shortcut.IconLocation = "$exePath,0"
    $shortcut.Description = 'Comfy Planner'
    $shortcut.Save()
    [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($shortcut)
    [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($shell)
}

Write-Host "Version:  $Version"
Write-Host "Icon:     $iconPath"
Write-Host "WebView2: $webView2Version"
Write-Host "Exe:      $exePath"
Write-Host "Bridge:   $bridgeExePath"
if ($lnkPath) { Write-Host "Shortcut: $lnkPath" }
