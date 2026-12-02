param(
    [Alias("EnvironmentName")]
    [string]$EnvironmentPath
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$repositoryRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw "uv was not found. Install the version specified in pyproject.toml first."
}

$pythonVersion = (Get-Content -LiteralPath (Join-Path $repositoryRoot ".python-version") -Raw).Trim()
$architectures = @(
    $env:PROCESSOR_ARCHITECTURE
    $env:PROCESSOR_ARCHITEW6432
    [System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString()
)
$isWindowsArm64 = [bool]($architectures | Where-Object {
    $_ -and $_.Replace("-", "").ToUpperInvariant() -in @("ARM64", "AARCH64")
})
if ($isWindowsArm64) {
    if ([Environment]::OSVersion.Version.Build -lt 26100) {
        throw "Windows ARM64 requires Windows 11 24H2 (build 26100) or later for the supported x64 emulation path."
    }
    $pythonVersion = "cpython-$pythonVersion-windows-x86_64"
    Write-Host "[SenoQuant] Using x64 Python through Windows ARM64 emulation."
}

$previousEnvironment = $env:UV_PROJECT_ENVIRONMENT
Push-Location $repositoryRoot
try {
    if ($EnvironmentPath) {
        $env:UV_PROJECT_ENVIRONMENT = $EnvironmentPath
    }
    & uv sync --locked --managed-python --system-certs --python $pythonVersion
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to sync the locked development environment."
    }
    & uv run --no-sync --python $pythonVersion python scripts/development/runtime/check_java.py
    if ($LASTEXITCODE -ne 0) {
        throw "Could not provision or start the development OpenJDK 21 runtime."
    }
} finally {
    $env:UV_PROJECT_ENVIRONMENT = $previousEnvironment
    Pop-Location
}
Write-Host "[SenoQuant] Development environment is ready."
