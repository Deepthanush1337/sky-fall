# Windows x64. Host Python 3.13, Rust, MSVC and .NET SDK required.
param([string] $HostPython = "python")
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Package = Join-Path $Root "clients\windows\packaging"
& (Join-Path $Package "build-msi.ps1") -HostPython $HostPython
if ($LASTEXITCODE -ne 0) { throw "MSI build failed" }
$Dist = Join-Path $Root "dist"
New-Item -ItemType Directory -Force -Path $Dist | Out-Null
Copy-Item -LiteralPath (Join-Path $Package "out\Skyfall-0.2.0-x64.msi") -Destination (Join-Path $Dist "Skyfall-windows-x64.msi")
