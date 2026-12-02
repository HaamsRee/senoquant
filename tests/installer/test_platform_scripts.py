from __future__ import annotations

from pathlib import Path
import json
import os
import shutil
import subprocess
import tempfile
import unittest

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
WINDOWS_INSTALLER = REPOSITORY_ROOT / "installer" / "windows"
MACOS_INSTALLER = REPOSITORY_ROOT / "installer" / "macos"


def _powershell() -> str | None:
    return shutil.which("pwsh") or shutil.which("powershell")


class TestPlatformScripts(unittest.TestCase):
    def test_windows_arm64_detection_accepts_known_names(self) -> None:
        powershell = _powershell()
        if powershell is None:
            self.skipTest("PowerShell is unavailable")

        helper = str(WINDOWS_INSTALLER / "platform.ps1").replace("'", "''")
        for architecture in ("ARM64", "Arm64", "aarch64"):
            with self.subTest(architecture=architecture):
                command = (
                    f". '{helper}'; "
                    "if (-not (Test-SenoQuantWindowsArm64 "
                    f"-Architecture @('{architecture}'))) {{ exit 1 }}"
                )
                subprocess.run(
                    [
                        powershell,
                        "-NoProfile",
                        "-ExecutionPolicy",
                        "Bypass",
                        "-Command",
                        command,
                    ],
                    check=True,
                )

    def test_windows_arm64_detection_rejects_x64(self) -> None:
        powershell = _powershell()
        if powershell is None:
            self.skipTest("PowerShell is unavailable")

        helper = str(WINDOWS_INSTALLER / "platform.ps1").replace("'", "''")
        command = (
            f". '{helper}'; "
            "if (Test-SenoQuantWindowsArm64 -Architecture @('AMD64', 'x86_64')) "
            "{ exit 1 }"
        )
        subprocess.run(
            [
                powershell,
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                command,
            ],
            check=True,
        )

    def test_windows_installer_packages_arm_helper_and_cpu_path(self) -> None:
        build_script = (
            WINDOWS_INSTALLER / "build_windows_installer.ps1"
        ).read_text(encoding="utf-8")
        post_install = (WINDOWS_INSTALLER / "post_install.ps1").read_text(
            encoding="utf-8",
        )
        inno_setup = (WINDOWS_INSTALLER / "senoquant.iss").read_text(
            encoding="utf-8",
        )

        self.assertIn('"platform.ps1"', build_script)
        self.assertIn("Test-SenoQuantWindowsArm64", post_install)
        self.assertIn(
            "Installing CPU PyTorch for Windows ARM64 x64 emulation",
            post_install,
        )
        self.assertIn("https://download.pytorch.org/whl/cpu", post_install)
        self.assertIn("$windowsBuild -lt 26100", post_install)
        self.assertIn("CPUExecutionProvider", post_install)
        self.assertIn("& $uvExe pip install", post_install)
        self.assertIn("ForEach-Object { $_.ToString() }", post_install)
        self.assertIn('$ErrorActionPreference = "Continue"', post_install)
        self.assertNotIn("senoquant_uv_install.py", post_install)
        self.assertNotIn('"--force-reinstall"', post_install)
        self.assertIn("ArchitecturesAllowed=x64compatible", inno_setup)
        self.assertLess(
            post_install.index("Installing CPU PyTorch"),
            post_install.index("Installing napari"),
        )
        self.assertLess(
            post_install.index("Installing napari"),
            post_install.index("Installing SenoQuant wheel"),
        )

    def test_postinstall_requires_bundled_constraints_before_setup(self) -> None:
        powershell = _powershell()
        if powershell is None:
            self.skipTest("PowerShell is unavailable")

        with tempfile.TemporaryDirectory(prefix="senoquant constraints ") as app_dir:
            result = subprocess.run(
                [
                    powershell,
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(WINDOWS_INSTALLER / "post_install.ps1"),
                    "-AppDir",
                    app_dir,
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Constraints file not found", result.stdout + result.stderr)
            self.assertEqual(list(Path(app_dir).iterdir()), [])

    def test_windows_development_sync_stops_before_java_on_failure(self) -> None:
        powershell = _powershell()
        if powershell is None:
            self.skipTest("PowerShell is unavailable")

        with tempfile.TemporaryDirectory(prefix="senoquant uv setup ") as directory:
            checkout = Path(directory)
            script = checkout / "scripts" / "development" / "setup_windows.ps1"
            script.parent.mkdir(parents=True)
            shutil.copy2(REPOSITORY_ROOT / ".python-version", checkout)
            shutil.copy2(REPOSITORY_ROOT / "scripts" / "development" / script.name, script)
            script_path = str(script).replace("'", "''")
            version = (checkout / ".python-version").read_text().strip()
            for fail_sync in (False, True):
                with self.subTest(fail_sync=fail_sync):
                    command = f"""
$global:UvCalls = [System.Collections.Generic.List[object]]::new()
function uv {{
    $global:UvCalls.Add(@{{ args = @($args); environment = $env:UV_PROJECT_ENVIRONMENT }})
    $global:LASTEXITCODE = if (${str(fail_sync).lower()} -and $args[0] -eq 'sync') {{ 17 }} else {{ 0 }}
}}
$env:UV_PROJECT_ENVIRONMENT = 'original'
$failure = $null
try {{ & '{script_path}' -EnvironmentPath '.custom-venv' }} catch {{ $failure = $_.Exception.Message }}
@{{calls = @($global:UvCalls.ToArray()); failure = $failure; environment = $env:UV_PROJECT_ENVIRONMENT}} |
    ConvertTo-Json -Depth 5 -Compress
"""
                    result = subprocess.run(
                        [powershell, "-NoProfile", "-ExecutionPolicy", "Bypass",
                         "-Command", command],
                        cwd=checkout, capture_output=True, text=True, check=True,
                    )
                    receipt = json.loads(result.stdout.splitlines()[-1])
                    calls = receipt["calls"]
                    self.assertEqual(receipt["environment"], "original")
                    self.assertTrue(all(call["environment"] == ".custom-venv" for call in calls))
                    sync_args = calls[0]["args"]
                    self.assertEqual(sync_args[:5], [
                        "sync", "--locked", "--managed-python", "--system-certs", "--python",
                    ])
                    self.assertIn(sync_args[5], (version, f"cpython-{version}-windows-x86_64"))
                    if fail_sync:
                        self.assertIn("Failed to sync", receipt["failure"])
                        self.assertEqual(len(calls), 1)
                    else:
                        self.assertIsNone(receipt["failure"])
                        self.assertEqual(calls[1]["args"], [
                            "run", "--no-sync", "--python", sync_args[5], "python",
                            "scripts/development/runtime/check_java.py",
                        ])

    def test_unix_development_scripts_use_locked_uv_environment(self) -> None:
        bash = shutil.which("bash") if os.name != "nt" else None
        if os.name == "nt" and (git := shutil.which("git")):
            candidate = Path(git).parent.parent / "bin" / "bash.exe"
            if candidate.is_file():
                bash = str(candidate)
        if bash is None:
            self.skipTest("Bash is unavailable")

        with tempfile.TemporaryDirectory(prefix="senoquant uv setup ") as directory:
            checkout = Path(directory)
            scripts = checkout / "scripts" / "development"
            scripts.mkdir(parents=True)
            stubs = checkout / "test-bin"
            stubs.mkdir()
            for name, source in {
                "uname": """#!/usr/bin/env bash
case "$1" in
    -s) printf '%s\\n' "$SENOQUANT_TEST_OS" ;;
    -m) printf '%s\\n' "$SENOQUANT_TEST_ARCH" ;;
    *) exit 17 ;;
esac
""",
                "uv": """#!/usr/bin/env bash
printf '%s: %s\\n' "$UV_PROJECT_ENVIRONMENT" "$*" >> setup.log
if [[ "$SENOQUANT_TEST_FAIL" == true && "$1" == sync ]]; then
    exit 17
fi
""",
            }.items():
                executable = stubs / name
                executable.write_text(source, encoding="utf-8", newline="\n")
                executable.chmod(0o755)

            for system, arch, name in (
                ("Linux", "x86_64", "setup_linux.sh"),
                ("Darwin", "arm64", "setup_macos.sh"),
            ):
                script = scripts / name
                script.write_text(
                    (REPOSITORY_ROOT / "scripts" / "development" / name).read_text(encoding="utf-8"),
                    encoding="utf-8", newline="\n",
                )
                for fail_sync in (False, True):
                    with self.subTest(system=system, fail_sync=fail_sync):
                        log = checkout / "setup.log"
                        log.unlink(missing_ok=True)
                        environment = dict(
                            os.environ, SENOQUANT_TEST_OS=system, SENOQUANT_TEST_ARCH=arch,
                            SENOQUANT_TEST_FAIL=str(fail_sync).lower(),
                        )
                        environment.pop("BASH_ENV", None)
                        result = subprocess.run(
                            [bash, "-c", 'unset -f uv uname; '
                             'export PATH="$PWD/test-bin:$PATH"; exec bash "$1" .custom-venv',
                             "setup-test", f"scripts/development/{name}"],
                            cwd=checkout, env=environment, capture_output=True, text=True,
                        )
                        self.assertEqual(result.returncode, 17 if fail_sync else 0,
                                         result.stdout + result.stderr)
                        expected_calls = [".custom-venv: sync --locked --managed-python --system-certs"]
                        if not fail_sync:
                            expected_calls.append(
                                ".custom-venv: run --no-sync python scripts/development/runtime/check_java.py"
                            )
                        self.assertEqual(log.read_text().splitlines(), expected_calls)

    def test_native_launchers_keep_models_in_managed_environment(self) -> None:
        windows_launcher = (WINDOWS_INSTALLER / "launch_senoquant.ps1").read_text(
            encoding="utf-8"
        )
        macos_launcher = (MACOS_INSTALLER / "launch_senoquant.sh").read_text(
            encoding="utf-8"
        )

        self.assertIn(
            '$env:SENOQUANT_MODEL_DIR = Join-Path $envDir "models"',
            windows_launcher,
        )
        self.assertIn(
            'export SENOQUANT_MODEL_DIR="${ENV_DIR}/models"',
            macos_launcher,
        )
