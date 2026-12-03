param([string]$AppDir = $PSScriptRoot)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'runtime.ps1')

$transcribing = $false
try {
    try {
        Start-Transcript -LiteralPath (Join-Path $AppDir 'post_install.log') -Append | Out-Null
        $transcribing = $true
    } catch {
        Write-Warning "Cannot open the setup log: $($_.Exception.Message)"
    }
    Invoke-SenoQuantRuntime -AppDir $AppDir -Mode setup
    exit $LASTEXITCODE
} finally {
    if ($transcribing) { Stop-Transcript | Out-Null }
}
