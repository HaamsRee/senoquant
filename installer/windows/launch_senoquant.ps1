$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'runtime.ps1')

Invoke-SenoQuantRuntime -AppDir $PSScriptRoot -Mode launch
exit $LASTEXITCODE
