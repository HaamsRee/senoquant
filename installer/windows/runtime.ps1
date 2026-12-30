. (Join-Path $PSScriptRoot 'platform.ps1')

function Invoke-SenoQuantRuntime {
    param(
        [Parameter(Mandatory = $true)][string]$AppDir,
        [Parameter(Mandatory = $true)][ValidateSet('setup', 'launch', 'smoke')][string]$Mode
    )

    $AppDir = [IO.Path]::GetFullPath($AppDir)
    $profile = 'windows-cu128'
    if (Test-SenoQuantWindowsArm64) {
        if ([Environment]::OSVersion.Version.Build -lt 26100) {
            throw 'Windows ARM64 requires Windows 11 24H2 (build 26100) or later for x64 emulation.'
        }
        $profile = 'windows-cpu'
        Write-Host '[SenoQuant] Using the x64 CPU runtime through Windows ARM64 emulation.'
    }
    $lock = Join-Path $AppDir "$profile.txt"
    if (!(Test-Path -LiteralPath $lock -PathType Leaf)) {
        throw "Bundled dependency manifest not found at $lock."
    }
    $runtime = Join-Path $AppDir 'runtime'
    $settings = @{
        UV_CACHE_DIR = Join-Path $runtime 'cache'
        UV_PYTHON_DOWNLOADS = 'never'
    }
    if ($Mode -eq 'setup') {
        $settings['UV_NO_PROGRESS'] = '1'
        $settings['SENOQUANT_INSTALLER_PROGRESS'] = '1'
    }
    foreach ($path in @($AppDir, $runtime, $settings.UV_CACHE_DIR)) {
        $entry = Get-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
        if ($entry -and ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "Refusing to use a linked or redirected install path: $path"
        }
    }
    if (!(Test-Path -LiteralPath (Join-Path $AppDir '.senoquant-managed-install') -PathType Leaf)) {
        throw "Missing the SenoQuant installation ownership marker in $AppDir."
    }
    $marker = Join-Path $runtime '.senoquant-managed-runtime'
    if (!(Test-Path -LiteralPath $marker -PathType Leaf)) {
        New-Item -ItemType Directory -Force -Path $runtime | Out-Null
        if (!(Test-Path -LiteralPath $marker -PathType Leaf)) {
            $contents = Get-ChildItem -LiteralPath $runtime -Force | Where-Object Name -ne '.senoquant-managed-runtime'
            if ($contents -and !(Test-Path -LiteralPath $marker -PathType Leaf)) {
                throw "Refusing to reuse a directory without a SenoQuant ownership marker: $runtime"
            }
            New-Item -ItemType File -Force -Path $marker | Out-Null
        }
    }

    $version = (Get-Content -LiteralPath (Join-Path $AppDir '.python-version') -Raw).Trim()
    if ($version -notmatch '^\d+\.\d+\.\d+$') { throw 'Invalid bundled Python version.' }
    $python = Join-Path $AppDir "tools\python\$version\python.exe"
    if (!(Test-Path -LiteralPath $python -PathType Leaf)) { throw "Bundled Python not found: $python" }
    $bootstrap = Join-Path $AppDir 'runtime_bootstrap.py'
    $previous = @{}
    foreach ($name in @($settings.Keys) + @('SSL_CERT_FILE', 'SSL_CERT_DIR')) {
        $previous[$name] = [Environment]::GetEnvironmentVariable($name)
        [Environment]::SetEnvironmentVariable($name, $settings[$name])
    }
    $preference = $ErrorActionPreference
    try {
        # PowerShell 5 treats stderr from Python and its uv children as errors when logged.
        $ErrorActionPreference = 'Continue'
        & $python -E -s -B $bootstrap $AppDir $profile $Mode `
            2>&1 | ForEach-Object { $_.ToString() } | Out-Host
    } finally {
        $ErrorActionPreference = $preference
        foreach ($name in $previous.Keys) {
            [Environment]::SetEnvironmentVariable($name, $previous[$name])
        }
    }
}
