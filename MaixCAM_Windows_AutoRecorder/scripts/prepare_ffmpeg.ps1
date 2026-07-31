param(
    [string]$ProjectRoot = "",
    [string]$ArchiveUrl = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

if ($env:OS -ne "Windows_NT") {
    throw "This script must be run on Windows 10/11 x64."
}

function Test-MediaTools {
    param(
        [string]$FfmpegPath,
        [string]$FfplayPath
    )

    if (-not (Test-Path $FfmpegPath) -or -not (Test-Path $FfplayPath)) {
        return $false
    }
    try {
        Unblock-File -Path $FfmpegPath -ErrorAction SilentlyContinue
        Unblock-File -Path $FfplayPath -ErrorAction SilentlyContinue
        $EncoderText = (& $FfmpegPath -hide_banner -encoders 2>&1 | Out-String)
        $FfmpegExitCode = $LASTEXITCODE
        & $FfplayPath -version *> $null
        $FfplayExitCode = $LASTEXITCODE
        return (
            $FfmpegExitCode -eq 0 -and
            $FfplayExitCode -eq 0 -and
            $EncoderText.Contains("libx264")
        )
    } catch {
        return $false
    }
}

# A quoted batch argument ending in a backslash can arrive with a literal
# trailing quote (for example C:\path\project"). Normalize it before
# Resolve-Path so source mode remains usable from any ordinary Windows path.
$ProjectRoot = $ProjectRoot.Trim().Trim([char]34)
if ([string]::IsNullOrWhiteSpace($ProjectRoot)) {
    $ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
} else {
    $ProjectRoot = (Resolve-Path -LiteralPath $ProjectRoot).Path
}

$BinDir = Join-Path $ProjectRoot "bin"
$FfmpegExe = Join-Path $BinDir "ffmpeg.exe"
$FfplayExe = Join-Path $BinDir "ffplay.exe"
if (Test-MediaTools -FfmpegPath $FfmpegExe -FfplayPath $FfplayExe) {
    Write-Host "FFmpeg and FFplay already exist in: $BinDir" -ForegroundColor Green
    exit 0
}

if (-not [Environment]::Is64BitOperatingSystem) {
    throw "This package requires 64-bit Windows."
}

$CacheDir = Join-Path $ProjectRoot ".build_cache"
$ExtractDir = Join-Path $CacheDir "ffmpeg"
$ArchivePath = Join-Path $CacheDir "ffmpeg-win64-gpl.zip"
New-Item -ItemType Directory -Force -Path $CacheDir | Out-Null
New-Item -ItemType Directory -Force -Path $BinDir | Out-Null

Write-Host "Downloading FFmpeg Windows x64 build..." -ForegroundColor Cyan
if (Get-Command curl.exe -ErrorAction SilentlyContinue) {
    & curl.exe -fL --retry 3 --connect-timeout 20 -o $ArchivePath $ArchiveUrl
    if ($LASTEXITCODE -ne 0) {
        throw "FFmpeg download failed with curl exit code $LASTEXITCODE"
    }
} else {
    Invoke-WebRequest -UseBasicParsing -Uri $ArchiveUrl -OutFile $ArchivePath
}

if (Test-Path $ExtractDir) {
    Remove-Item -Recurse -Force $ExtractDir
}
New-Item -ItemType Directory -Force -Path $ExtractDir | Out-Null
Write-Host "Extracting FFmpeg..." -ForegroundColor Cyan
Expand-Archive -Path $ArchivePath -DestinationPath $ExtractDir -Force

$FoundFfmpeg = Get-ChildItem -Path $ExtractDir -Recurse -Filter "ffmpeg.exe" | Select-Object -First 1
$FoundFfplay = Get-ChildItem -Path $ExtractDir -Recurse -Filter "ffplay.exe" | Select-Object -First 1
$FoundFfprobe = Get-ChildItem -Path $ExtractDir -Recurse -Filter "ffprobe.exe" | Select-Object -First 1
if ($null -eq $FoundFfmpeg -or $null -eq $FoundFfplay) {
    throw "The downloaded archive did not contain ffmpeg.exe and ffplay.exe."
}

Copy-Item -Force $FoundFfmpeg.FullName $FfmpegExe
Copy-Item -Force $FoundFfplay.FullName $FfplayExe
if ($null -ne $FoundFfprobe) {
    Copy-Item -Force $FoundFfprobe.FullName (Join-Path $BinDir "ffprobe.exe")
}

if (-not (Test-MediaTools -FfmpegPath $FfmpegExe -FfplayPath $FfplayExe)) {
    throw "FFmpeg validation failed or the downloaded build does not include libx264."
}

Write-Host "FFmpeg ready: $FfmpegExe" -ForegroundColor Green
Write-Host "FFplay ready: $FfplayExe" -ForegroundColor Green
