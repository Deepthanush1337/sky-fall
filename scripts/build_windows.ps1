# Windows x64. Host Python 3.13, Rust, MSVC and .NET SDK required.
param([string] $HostPython = "python")
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Package = Join-Path $Root "clients\windows\packaging"
$Version = & $HostPython -c "import sys,tomllib; print(tomllib.load(open(sys.argv[1],'rb'))['project']['version'])" (Join-Path $Root "pyproject.toml")
if ($LASTEXITCODE -ne 0 -or $Version -notmatch '^\d+\.\d+\.\d+$') { throw "Invalid project version" }
& (Join-Path $Package "build-msi.ps1") -HostPython $HostPython -Version $Version
if ($LASTEXITCODE -ne 0) { throw "MSI build failed" }
$Dist = Join-Path $Root "dist"
New-Item -ItemType Directory -Force -Path $Dist | Out-Null
Copy-Item -LiteralPath (Join-Path $Package "out\Skyfall-$Version-x64.msi") -Destination (Join-Path $Dist "Skyfall-windows-x64.msi")
