$ErrorActionPreference = 'Stop'

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$distRoot = Join-Path $repoRoot 'dist\windows-installer'
$appDir = Join-Path $distRoot 'senoquant'

# Rebuild from a clean bundle to exclude stale wheels and scripts.
if (Test-Path -LiteralPath $appDir) {
    $entry = Get-Item -LiteralPath $appDir -Force
    if ($entry.FullName -ne $appDir -or ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        ((Get-Item -LiteralPath $distRoot -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        ((Get-Item -LiteralPath (Split-Path -Parent $distRoot) -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Refusing to rebuild through a redirected bundle directory: $appDir"
    }
    Remove-Item -LiteralPath $appDir -Recurse -Force
}
New-Item -ItemType Directory -Force -Path $appDir | Out-Null
Set-Content -LiteralPath (Join-Path $appDir ".senoquant-managed-install") `
    -Value 'SenoQuant installer-managed application root.' -Encoding ASCII

$pythonVersion = (Get-Content -LiteralPath (Join-Path $repoRoot '.python-version') -Raw).Trim()
& uv run --isolated --no-project --managed-python --python $pythonVersion --system-certs `
    python (Join-Path $repoRoot 'installer\prepare_runtime.py') windows $appDir
if ($LASTEXITCODE -ne 0) { throw 'Could not prepare the Windows runtime bundle.' }
$release = Get-Content -LiteralPath (Join-Path $appDir 'release.json') -Raw | ConvertFrom-Json
$versionIni = "[project]`r`nversion=$($release.version)"
Set-Content -LiteralPath (Join-Path $distRoot 'version.ini') -Value $versionIni -Encoding ASCII
Write-Host "[SenoQuant] Installer version: $($release.version)"

# Build icon (.ico) from SVG
$iconSvg = Join-Path $repoRoot "installer\senoquant_icon.svg"
$iconIco = Join-Path $appDir "senoquant_icon.ico"
if (!(Test-Path $iconSvg)) {
    throw "Icon SVG not found: $iconSvg"
}
$magickCmd = Get-Command magick -ErrorAction SilentlyContinue
if (-not $magickCmd) {
    $pf = [Environment]::GetFolderPath("ProgramFiles")
    $pf86 = [Environment]::GetFolderPath("ProgramFilesX86")
    $magickCandidates = @(
        (Join-Path $pf "ImageMagick-7.1.0-Q16-HDRI\magick.exe")
        (Join-Path $pf "ImageMagick-7.1.1-Q16-HDRI\magick.exe")
        (Join-Path $pf "ImageMagick-7.1.2-Q16-HDRI\magick.exe")
        (Join-Path $pf86 "ImageMagick-7.1.0-Q16-HDRI\magick.exe")
        (Join-Path $pf86 "ImageMagick-7.1.1-Q16-HDRI\magick.exe")
        (Join-Path $pf86 "ImageMagick-7.1.2-Q16-HDRI\magick.exe")
    )
    $magickPath = $magickCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $magickPath) {
        throw "ImageMagick (magick) not found. Install it or add magick.exe to PATH."
    }
} else {
    $magickPath = $magickCmd.Source
}
& $magickPath -background none $iconSvg -define icon:auto-resize=256,128,64,48,32,16 $iconIco
if ($LASTEXITCODE -ne 0 -or !(Test-Path $iconIco)) {
    throw "Icon conversion failed: $iconIco"
}

foreach ($name in @('launch_senoquant.ps1', 'launch_senoquant.bat', 'post_install.ps1',
                   'platform.ps1', 'runtime.ps1', "uninstall.ps1")) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $appDir
}
