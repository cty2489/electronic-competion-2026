param(
    [switch]$SkipFfmpegDownload
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

if ($env:OS -ne "Windows_NT") {
    throw "This script must be run on Windows 10/11 x64."
}

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $ProjectRoot

if (-not [Environment]::Is64BitOperatingSystem) {
    throw "This build targets 64-bit Windows 10/11."
}

$PythonCommand = $null
$PythonPrefix = @()
$PyLauncher = Get-Command py.exe -ErrorAction SilentlyContinue
if ($null -ne $PyLauncher) {
    & $PyLauncher.Source -3-64 -c "import struct, sys; assert sys.version_info >= (3, 10); assert struct.calcsize('P') * 8 == 64" *> $null
    if ($LASTEXITCODE -eq 0) {
        $PythonCommand = $PyLauncher.Source
        $PythonPrefix = @("-3-64")
    }
}
if ($null -eq $PythonCommand) {
    $PythonExe = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($null -ne $PythonExe) {
        & $PythonExe.Source -c "import struct, sys; assert sys.version_info >= (3, 10); assert struct.calcsize('P') * 8 == 64" *> $null
        if ($LASTEXITCODE -eq 0) {
            $PythonCommand = $PythonExe.Source
        }
    }
}
if ($null -eq $PythonCommand) {
    throw "Python 3 was not found. Install 64-bit Python 3.10 or newer, then run this script again."
}

& $PythonCommand @PythonPrefix -c "import struct, sys; assert sys.version_info >= (3, 10), sys.version; assert struct.calcsize('P') * 8 == 64, '64-bit Python is required'"
if ($LASTEXITCODE -ne 0) {
    throw "64-bit Python 3.10 or newer is required."
}

if (-not $SkipFfmpegDownload) {
    & powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "prepare_ffmpeg.ps1") -ProjectRoot $ProjectRoot
    if ($LASTEXITCODE -ne 0) {
        throw "FFmpeg preparation failed."
    }
} else {
    if (-not (Test-Path (Join-Path $ProjectRoot "bin\ffmpeg.exe"))) {
        throw "-SkipFfmpegDownload was used, but bin\ffmpeg.exe is missing."
    }
    if (-not (Test-Path (Join-Path $ProjectRoot "bin\ffplay.exe"))) {
        throw "-SkipFfmpegDownload was used, but bin\ffplay.exe is missing."
    }
}

$VenvDir = Join-Path $ProjectRoot ".venv-build"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    Write-Host "Creating local build environment..." -ForegroundColor Cyan
    & $PythonCommand @PythonPrefix -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create the Python virtual environment."
    }
}

& $VenvPython -c "import struct, sys; assert sys.version_info >= (3, 10); assert struct.calcsize('P') * 8 == 64"
if ($LASTEXITCODE -ne 0) {
    throw "The existing .venv-build is not a usable 64-bit Python 3.10+ environment. Delete .venv-build and run build_windows.bat again."
}

Write-Host "Installing/updating PyInstaller in the local build environment..." -ForegroundColor Cyan
& $VenvPython -m pip install --disable-pip-version-check --upgrade -r (Join-Path $ProjectRoot "requirements-build.txt")
if ($LASTEXITCODE -ne 0) {
    throw "Failed to install PyInstaller."
}

Write-Host "Running unit tests..." -ForegroundColor Cyan
& $VenvPython -m unittest discover -s tests -v
if ($LASTEXITCODE -ne 0) {
    throw "Unit tests failed; the Windows package was not built."
}

Write-Host "Building the Windows application..." -ForegroundColor Cyan
& $VenvPython -m PyInstaller --noconfirm --clean (Join-Path $ProjectRoot "MaixCAM_AutoRecorder.spec")
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller build failed."
}

$BuiltExe = Join-Path $ProjectRoot "dist\MaixCAM_AutoRecorder\MaixCAM_AutoRecorder.exe"
if (-not (Test-Path $BuiltExe)) {
    throw "PyInstaller reported success, but MaixCAM_AutoRecorder.exe was not found."
}

$ReleaseRoot = Join-Path $ProjectRoot "release"
$ReleaseDir = Join-Path $ReleaseRoot "MaixCAM_AutoRecorder_Windows_x64"
$ZipPath = Join-Path $ReleaseRoot "MaixCAM_AutoRecorder_Windows_x64.zip"
if (Test-Path $ReleaseDir) {
    Remove-Item -Recurse -Force $ReleaseDir
}
New-Item -ItemType Directory -Force -Path $ReleaseDir | Out-Null
Copy-Item -Recurse -Force (Join-Path $ProjectRoot "dist\MaixCAM_AutoRecorder\*") $ReleaseDir
New-Item -ItemType Directory -Force -Path (Join-Path $ReleaseDir "bin") | Out-Null
Copy-Item -Force (Join-Path $ProjectRoot "bin\ffmpeg.exe") (Join-Path $ReleaseDir "bin\ffmpeg.exe")
Copy-Item -Force (Join-Path $ProjectRoot "bin\ffplay.exe") (Join-Path $ReleaseDir "bin\ffplay.exe")
if (Test-Path (Join-Path $ProjectRoot "bin\ffprobe.exe")) {
    Copy-Item -Force (Join-Path $ProjectRoot "bin\ffprobe.exe") (Join-Path $ReleaseDir "bin\ffprobe.exe")
}
Copy-Item -Force (Join-Path $ProjectRoot "config.json") (Join-Path $ReleaseDir "config.json")
Copy-Item -Force (Join-Path $ProjectRoot "README.md") (Join-Path $ReleaseDir "README.md")
Copy-Item -Force (Join-Path $ProjectRoot "WINDOWS_TEST_CHECKLIST.md") (Join-Path $ReleaseDir "WINDOWS_TEST_CHECKLIST.md")
Copy-Item -Force (Join-Path $ProjectRoot "START_HERE.txt") (Join-Path $ReleaseDir "START_HERE.txt")
Copy-Item -Force (Join-Path $ProjectRoot "test_preview_windows.bat") (Join-Path $ReleaseDir "test_preview_windows.bat")
Copy-Item -Force (Join-Path $ProjectRoot "THIRD_PARTY_NOTICES.txt") (Join-Path $ReleaseDir "THIRD_PARTY_NOTICES.txt")
New-Item -ItemType Directory -Force -Path (Join-Path $ReleaseDir "logs") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $ReleaseDir "Recordings") | Out-Null

if (Test-Path $ZipPath) {
    Remove-Item -Force $ZipPath
}
Compress-Archive -Path $ReleaseDir -DestinationPath $ZipPath -CompressionLevel Optimal

Write-Host "" 
Write-Host "Build completed successfully." -ForegroundColor Green
Write-Host "Portable folder: $ReleaseDir" -ForegroundColor Green
Write-Host "ZIP package:     $ZipPath" -ForegroundColor Green
Write-Host "Run MaixCAM_AutoRecorder.exe from the portable folder." -ForegroundColor Green
