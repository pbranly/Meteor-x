param([ValidateSet('x64', 'arm64')][string]$AppArch = 'x64')
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)

python -m PyInstaller --noconfirm --clean METEOR-X.spec
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed' }

# The public source archive contains Airspy and HackRF libraries.
# Optional RTL-SDR and Zadig binaries are included only when present.
New-Item -ItemType Directory -Force 'build/installer-drivers' | Out-Null
Copy-Item 'drivers/*' 'build/installer-drivers' -Recurse -Force

$compiler = @(
    'C:\Program Files (x86)\Inno Setup 6\ISCC.exe',
    'C:\Program Files\Inno Setup 6\ISCC.exe'
) | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $compiler) { throw 'Inno Setup compiler not found' }
$compilerArgs = @('installer.iss')
if ($AppArch -eq 'arm64') { $compilerArgs = @('/DAppArm64', 'installer.iss') }
& $compiler @compilerArgs
if ($LASTEXITCODE -ne 0) { throw 'Inno Setup compilation failed' }
$suffix = if ($AppArch -eq 'arm64') { 'win-arm64' } else { 'win64' }
if (-not (Get-ChildItem "dist/meteor-x_*_$suffix.exe")) { throw 'Installer not found' }
