param([switch]$SmokeTest)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'runtime.ps1')

if ($SmokeTest) {
    Invoke-SenoQuantRuntime -AppDir $PSScriptRoot -Mode smoke
} else {
    Invoke-SenoQuantRuntime -AppDir $PSScriptRoot -Mode launch
}
exit $LASTEXITCODE
