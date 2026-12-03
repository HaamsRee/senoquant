param(
    [Parameter(Mandatory = $true)]
    [string]$AppDir,
    [switch]$CheckOnly
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$activeProcessExitCode = 20
$managedInstallMarker = ".senoquant-managed-install"

function Get-NormalizedPath {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Path
    )

    return [System.IO.Path]::GetFullPath($Path.Trim('"')).TrimEnd('\', '/')
}

function Test-PathWithinDirectory {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Path,
        [Parameter(Mandatory = $true)]
        [string]$Directory
    )

    $prefix = $Directory.TrimEnd('\', '/') + [System.IO.Path]::DirectorySeparatorChar
    return $Path.StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)
}

function Test-LocalDirectory {
    param([string]$Path, [string]$Root)

    if ($Path -eq $Root) {
        return $true
    }
    if (-not (Test-LocalDirectory -Path ([IO.Path]::GetDirectoryName($Path)) -Root $Root)) {
        return $false
    }
    $entry = [IO.DirectoryInfo]::new($Path)
    return $entry.Exists -and -not ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint)
}

function Remove-BundledPythonCaches {
    param([string]$AppRoot)

    $manifest = Get-Item -LiteralPath (Join-Path $AppRoot 'windows-python-cache-files.txt') `
        -Force -ErrorAction SilentlyContinue
    if (-not $manifest -or $manifest.PSIsContainer -or
        ($manifest.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        return
    }

    $pythonRoot = Join-Path $AppRoot 'tools/python'
    $cacheFiles = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
    $cacheDirectories = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
    foreach ($relativePath in [IO.File]::ReadLines($manifest.FullName)) {
        if ($relativePath -notmatch '^tools/python/\d+\.\d+\.\d+/Lib/') {
            continue
        }
        $path = [IO.Path]::GetFullPath((Join-Path $AppRoot $relativePath))
        $parent = [IO.Path]::GetDirectoryName($path)
        if ((Test-PathWithinDirectory -Path $path -Directory $pythonRoot) -and
            [IO.Path]::GetFileName($parent) -eq '__pycache__' -and [IO.Path]::GetExtension($path) -eq '.pyc') {
            [void]$cacheFiles.Add($path)
            [void]$cacheDirectories.Add($parent)
        }
    }

    foreach ($path in $cacheDirectories) {
        if (-not (Test-LocalDirectory -Path $path -Root $AppRoot)) {
            continue
        }
        $directory = [IO.DirectoryInfo]::new($path)
        foreach ($file in $directory.GetFiles('*.pyc')) {
            if ($cacheFiles.Contains($file.FullName) -and -not ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                if ($file.IsReadOnly) {
                    $file.IsReadOnly = $false
                }
                $file.Delete()
            }
        }
        if ($directory.GetFileSystemInfos().Count -eq 0) {
            $directory.Delete($false)
        }
    }
}

function Remove-ManagedDirectory {
    param([Parameter(Mandatory = $true)][string]$Path)

    foreach ($entry in [IO.DirectoryInfo]::new($Path).EnumerateFileSystemInfos()) {
        if ($entry.Attributes -band [IO.FileAttributes]::Directory) {
            if ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                [IO.Directory]::Delete($entry.FullName, $false)
            } else {
                Remove-ManagedDirectory -Path $entry.FullName
            }
        } else {
            if (($entry.Attributes -band [IO.FileAttributes]::ReadOnly) -and
                -not ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                $entry.IsReadOnly = $false
            }
            [IO.File]::Delete($entry.FullName)
        }
    }
    [IO.Directory]::Delete($Path, $false)
}

try {
    $appRoot = Get-NormalizedPath -Path $AppDir
    $volumeRoot = [System.IO.Path]::GetPathRoot($appRoot).TrimEnd('\', '/')
    if ([string]::IsNullOrWhiteSpace($appRoot) -or $appRoot -eq $volumeRoot) {
        throw "Refusing to clean an empty path or volume root: $appRoot"
    }

    $markerPath = Join-Path $appRoot $managedInstallMarker
    if (-not (Test-Path -LiteralPath $markerPath -PathType Leaf)) {
        throw "SenoQuant ownership marker not found at $markerPath. No runtime files were removed."
    }
    if ((Get-Item -LiteralPath $appRoot -Force).Attributes -band [System.IO.FileAttributes]::ReparsePoint) {
        throw "Refusing to clean a linked or redirected installation: $appRoot"
    }

    $managedDirectories = @()
    foreach ($directoryName in @('env', 'runtime')) {
        $directory = Get-NormalizedPath -Path (Join-Path $appRoot $directoryName)
        if (-not (Test-PathWithinDirectory -Path $directory -Directory $appRoot) -or
            [System.IO.Path]::GetFileName($directory) -ne $directoryName) {
            throw "Invalid managed runtime path: $directory"
        }

        $entry = Get-Item -LiteralPath $directory -Force -ErrorAction SilentlyContinue
        if ($entry) {
            if ($entry.Attributes -band [System.IO.FileAttributes]::ReparsePoint) {
                throw "Refusing to remove a linked or redirected runtime: $directory"
            }
            if ($directoryName -eq 'runtime' -and
                !(Test-Path -LiteralPath (Join-Path $directory '.senoquant-managed-runtime') -PathType Leaf)) {
                continue
            }
            $managedDirectories += $directory
        }
    }

    $activeProcesses = @()
    try {
        $processDirectories = $managedDirectories + @((Join-Path $appRoot 'tools\python'))
        $activeProcesses = @(
            Get-Process -Name "python", "pythonw", "uv" -ErrorAction SilentlyContinue |
                Where-Object {
                    if (-not [string]::IsNullOrWhiteSpace($_.Path)) {
                        $processPath = Get-NormalizedPath $_.Path
                        ($processPath -eq (Join-Path $appRoot 'tools\uv.exe')) -or
                            [bool]($processDirectories | Where-Object {
                                Test-PathWithinDirectory -Path $processPath -Directory $_
                            })
                    }
                }
        )
    } catch {
        Write-Warning "Could not inspect running processes: $($_.Exception.Message)"
    }

    if ($activeProcesses.Count -gt 0) {
        $processIds = ($activeProcesses | ForEach-Object { $_.Id }) -join ", "
        [Console]::Error.WriteLine(
            "SenoQuant is still running (managed Python process IDs: $processIds). Close it before uninstalling."
        )
        exit $activeProcessExitCode
    }

    if ($CheckOnly) {
        exit 0
    }

    foreach ($directory in $managedDirectories) {
        Write-Host "[SenoQuant] Removing managed runtime: $directory"
        # Only Windows needs the extended-length path syntax for deep wheel trees.
        $removalPath = if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT -or
            $directory.StartsWith('\\?\')) {
            $directory
        } elseif ($directory.StartsWith('\\')) {
            '\\?\UNC\' + $directory.Substring(2)
        } else {
            '\\?\' + $directory
        }
        Remove-ManagedDirectory -Path $removalPath
    }

    foreach ($fileName in @("installed_version", "post_install.log")) {
        $filePath = Join-Path $appRoot $fileName
        if (Test-Path -LiteralPath $filePath) {
            Write-Host "[SenoQuant] Removing managed file: $filePath"
            Remove-Item -LiteralPath $filePath -Force
        }
    }

    Remove-BundledPythonCaches -AppRoot $appRoot
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}
