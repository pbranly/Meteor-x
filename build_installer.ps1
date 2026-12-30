param(
    [string]$DriverSource = 'C:\METEOR-X\drivers',
    [string]$InnoCompiler = '',
    [string]$SignTool = '',
    [string]$CertificateThumbprint = '',
    [string]$TimestampUrl = 'http://timestamp.digicert.com'
)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$expectedVersion = '2027'
$expectedBuild = '2026.12.28.14'
$versionFile = Get-Content -LiteralPath (Join-Path $root 'meteorrx\__init__.py') -Raw
if ($versionFile -notmatch [regex]::Escape('__version__ = "' + $expectedVersion + '"')) {
    throw "Update the installer version number to match meteorrx.__version__."
}
if ($versionFile -notmatch [regex]::Escape('__build__ = "' + $expectedBuild + '"')) {
    throw "Update the installer build number to match meteorrx.__build__."
}
$installerSpec = Get-Content -LiteralPath (Join-Path $root 'installer.iss') -Raw
if ($installerSpec -notmatch [regex]::Escape('#define AppBuild "' + $expectedBuild + '"')) {
    throw 'Update installer.iss AppBuild to match meteorrx.__build__.'
}
$cleanConfig = Get-Content -LiteralPath (Join-Path $root 'meteorx.ini') -Raw
$requiredCleanDefaults = @(
    '(?m)^latitude\s*=\s*0(?:\.0)?\s*$',
    '(?m)^longitude\s*=\s*0(?:\.0)?\s*$',
    '(?m)^callsign\s*=\s*GROUND STATION\s*$',
    '(?m)^town\s*=\s*$',
    '(?m)^rtl_serial\s*=\s*$'
)
foreach ($pattern in $requiredCleanDefaults) {
    if ($cleanConfig -notmatch $pattern) {
        throw 'The installer configuration contains station-specific values. Restore the clean defaults before building.'
    }
}

if (-not $InnoCompiler) {
    $candidate = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($candidate) { $InnoCompiler = $candidate.Source }
}
if (-not $InnoCompiler) {
    $candidates = @(
        'C:\Program Files (x86)\Inno Setup 6\ISCC.exe',
        'C:\Program Files\Inno Setup 6\ISCC.exe'
    )
    $InnoCompiler = $candidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
}
if (-not $InnoCompiler) {
    $uninstallKeys = @(
        'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*',
        'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*',
        'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*'
    )
    $InnoCompiler = Get-ItemProperty $uninstallKeys -ErrorAction SilentlyContinue |
        Where-Object { $_.DisplayName -like 'Inno Setup*' -and $_.InstallLocation } |
        ForEach-Object { Join-Path $_.InstallLocation 'ISCC.exe' } |
        Where-Object { Test-Path -LiteralPath $_ } |
        Select-Object -First 1
}
if (-not $InnoCompiler -or -not (Test-Path -LiteralPath $InnoCompiler)) {
    throw 'Inno Setup ISCC.exe was not found. Pass its path with -InnoCompiler.'
}

$drivers = @(
    @{ Relative = 'rtlsdr\rtlsdr.dll'; Hash = '9805b8c6195d12c43e670ea99462a62814e5953dfa8b3f113e3c9c702b0e5b54' },
    @{ Relative = 'zadig\zadig.exe'; Hash = '4ecaa95df3da3621486a043aef8b3050b8bafe7c901402871e816229ef82039b' }
)
$stage = Join-Path $root 'build\installer-drivers'
foreach ($driver in $drivers) {
    $source = Join-Path $DriverSource $driver.Relative
    if (-not (Test-Path -LiteralPath $source)) { throw "Missing driver: $source" }
    $actualHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $source).Hash.ToLowerInvariant()
    if ($actualHash -ne $driver.Hash) { throw "Driver hash mismatch: $source" }
    $target = Join-Path $stage $driver.Relative
    New-Item -ItemType Directory -Path (Split-Path -Parent $target) -Force | Out-Null
    Copy-Item -LiteralPath $source -Destination $target -Force
}
$receiverLibraries = @(
    @{ Relative = 'airspy\airspy.dll'; Hash = '83c7f6b3a12e5b4cfe22f9aa57c2d45d20061ee6158145501ebb60b4072d0823' },
    @{ Relative = 'airspy\libusb-1.0.dll'; Hash = 'dc12b8e1effe69118147cb44998233a4caf9668af042c6ec75824c31ff088bd6' },
    @{ Relative = 'airspy\pthreadVC3.dll'; Hash = '0752d13ff145d742fe47185c128aad86fb0939b967bbf08528285f4c900e9f6c' },
    @{ Relative = 'hackrf\hackrf.dll'; Hash = '0b9b732c6b6b4e62cee849a20dc5028a8062f5f566d03b95537294168e0c9f20' },
    @{ Relative = 'hackrf\libusb-1.0.dll'; Hash = 'dc12b8e1effe69118147cb44998233a4caf9668af042c6ec75824c31ff088bd6' },
    @{ Relative = 'hackrf\pthreadVC3.dll'; Hash = '0752d13ff145d742fe47185c128aad86fb0939b967bbf08528285f4c900e9f6c' }
)
foreach ($library in $receiverLibraries) {
    $source = Join-Path $root ('drivers\' + $library.Relative)
    if (-not (Test-Path -LiteralPath $source)) { throw "Missing receiver library: $source" }
    $actualHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $source).Hash.ToLowerInvariant()
    if ($actualHash -ne $library.Hash) { throw "Receiver library hash mismatch: $source" }
    $target = Join-Path $stage $library.Relative
    New-Item -ItemType Directory -Path (Split-Path -Parent $target) -Force | Out-Null
    Copy-Item -LiteralPath $source -Destination $target -Force
}
$zadigSettings = Join-Path $DriverSource 'zadig\zadig.ini'
$stagedSettings = Join-Path $stage 'zadig\zadig.ini'
if (Test-Path -LiteralPath $zadigSettings) {
    Copy-Item -LiteralPath $zadigSettings -Destination $stagedSettings -Force
} else {
    Set-Content -LiteralPath $stagedSettings -Value '[general]' -Encoding ascii
}

& py -3.12 -m PyInstaller --noconfirm --clean `
    --distpath (Join-Path $root 'dist') `
    --workpath (Join-Path $root 'build\pyinstaller') `
    (Join-Path $root 'METEOR-X.spec')
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed.' }

$appExe = Join-Path $root 'dist\METEOR-X\METEOR-X.exe'
if (-not (Test-Path -LiteralPath $appExe)) { throw "Application not found: $appExe" }
if ([bool]$SignTool -ne [bool]$CertificateThumbprint) {
    throw 'Pass both -SignTool and -CertificateThumbprint to sign the release.'
}
if ($SignTool) {
    if (-not (Test-Path -LiteralPath $SignTool)) { throw "SignTool not found: $SignTool" }
    & $SignTool sign /sha1 $CertificateThumbprint /fd SHA256 /tr $TimestampUrl /td SHA256 $appExe
    if ($LASTEXITCODE -ne 0) { throw 'Application signing failed.' }
    if ((Get-AuthenticodeSignature -LiteralPath $appExe).Status -ne 'Valid') {
        throw 'Application signature verification failed.'
    }
}

& $InnoCompiler (Join-Path $root 'installer.iss')
if ($LASTEXITCODE -ne 0) { throw 'Inno Setup compilation failed.' }

$installer = Join-Path $root "dist\METEOR-X-$expectedVersion-build-$expectedBuild-Clean-Setup-win64.exe"
if (-not (Test-Path -LiteralPath $installer)) { throw "Installer not found: $installer" }
if ($SignTool) {
    & $SignTool sign /sha1 $CertificateThumbprint /fd SHA256 /tr $TimestampUrl /td SHA256 $installer
    if ($LASTEXITCODE -ne 0) { throw 'Installer signing failed.' }
    if ((Get-AuthenticodeSignature -LiteralPath $installer).Status -ne 'Valid') {
        throw 'Installer signature verification failed.'
    }
}
Get-Item -LiteralPath $installer | Select-Object FullName, Length
Get-FileHash -Algorithm SHA256 -LiteralPath $installer
