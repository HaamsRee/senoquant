"""Exercise the native launch paths with a temporary, network-free runtime."""

import os
from pathlib import Path
import shutil
import subprocess

import pytest


INSTALLER = Path(__file__).resolve().parents[2] / "installer"


def test_macos_smoke_uses_packaged_startup_without_terminal(tmp_path):
    if os.name == "nt":
        git = shutil.which("git")
        bash = Path(git).parent.parent / "bin/bash.exe" if git else None
    else:
        bash = shutil.which("bash")
    if not bash or not Path(bash).is_file():
        pytest.skip("Bash unavailable")

    contents = tmp_path / "SenoQuant.app/Contents"
    resources = contents / "Resources"
    launcher = contents / "MacOS/launch_senoquant.sh"
    launcher.parent.mkdir(parents=True)
    shutil.copy2(INSTALLER / "macos" / launcher.name, launcher)

    def script(path, body):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/bash\n" + body + "\n", encoding="utf-8", newline="\n")
        path.chmod(0o755)

    script(tmp_path / "bin/uname", "echo arm64")
    script(resources / "post_install.sh", '[[ "$1" == */Resources && "$2" == smoke ]] || exit 9\nexit 23')
    result = subprocess.run(
        [str(bash), "-c", 'export PATH="$PWD/bin:$PATH"; exec bash '
         'SenoQuant.app/Contents/MacOS/launch_senoquant.sh --smoke-test'],
        cwd=tmp_path, timeout=30,
    )
    assert result.returncode == 23


@pytest.mark.parametrize("options,mode", [([], "launch"), (["-SmokeTest"], "smoke")])
def test_windows_passes_runtime_mode_and_exit_status(tmp_path, options, mode):
    shell = shutil.which("pwsh") or shutil.which("powershell")
    if not shell:
        pytest.skip("PowerShell unavailable")
    app = tmp_path / "Windows test app"
    app.mkdir()
    launcher = app / "launch_senoquant.ps1"
    shutil.copy2(INSTALLER / "windows" / launcher.name, launcher)
    (app / "runtime.ps1").write_text(
        "function Invoke-SenoQuantRuntime { param($AppDir, $Mode)\n"
        "  Write-Output $Mode\n  $global:LASTEXITCODE = 23\n}\n", encoding="utf-8",
    )
    result = subprocess.run(
        [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(launcher), *options],
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 23 and mode in result.stdout.splitlines()
