"""Exercise native setup and removal exit codes with synthetic workers."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from uuid import uuid4


WINDOWS_INSTALLER = Path(__file__).resolve().parents[2] / "installer" / "windows"
ISCC = os.environ.get("SENOQUANT_ISCC") or shutil.which("ISCC.exe")
SETUP_WORKER = r"""param([string]$AppDir)
$ErrorActionPreference = 'Stop'
Write-Output '[SenoQuant stage] Installing test dependencies...'
if (Test-Path -LiteralPath (Join-Path $AppDir 'fail-setup')) {
    [Console]::Error.WriteLine('Simulated setup error')
    exit 7
}
if (-not (Test-Path -LiteralPath (Join-Path $AppDir 'skip-receipt'))) {
    $runtime = Join-Path $AppDir 'runtime'
    New-Item -ItemType Directory -Path $runtime | Out-Null
    New-Item -ItemType File -Path (Join-Path $runtime '.senoquant-managed-runtime') | Out-Null
    Set-Content -LiteralPath (Join-Path $runtime 'active') -Value 'verified'
}
"""
REMOVAL_WORKER = r"""param([string]$AppDir, [switch]$CheckOnly)
if (Test-Path -LiteralPath (Join-Path $AppDir 'app-running')) { exit 20 }
if ((-not $CheckOnly) -and (Test-Path -LiteralPath (Join-Path $AppDir 'fail-removal'))) {
    [Console]::Error.WriteLine('Simulated removal error')
    exit 9
}
& (Join-Path $PSScriptRoot 'cleanup.ps1') -AppDir $AppDir -CheckOnly:$CheckOnly
exit $LASTEXITCODE
"""


@unittest.skipUnless(sys.platform == "win32" and ISCC, "Windows and Inno Setup are required")
class TestWindowsInstallerUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        directory = tempfile.TemporaryDirectory(prefix="senoquant-ui-test-")
        cls.addClassCleanup(directory.cleanup)
        cls.root = Path(directory.name).resolve()
        (cls.root / "post_install.ps1").write_text(SETUP_WORKER, encoding="ascii")
        (cls.root / "uninstall.ps1").write_text(REMOVAL_WORKER, encoding="ascii")
        shutil.copy2(WINDOWS_INSTALLER / "uninstall.ps1", cls.root / "cleanup.ps1")
        (cls.root / ".senoquant-managed-install").touch()
        (cls.root / "payload.txt").touch()
        script = cls.root / "ui-test.iss"
        script.write_text(
            f"""[Setup]
AppId={{{{{uuid4()}}}}}
AppName=SenoQuant UI Test
AppVersion=0.0.0
DefaultDirName={{tmp}}\\SenoQuant UI Test
PrivilegesRequired=lowest
CreateUninstallRegKey=no
OutputDir=.
OutputBaseFilename=ui-test
WizardStyle=modern

[Files]
Source: "*.ps1"; DestDir: "{{app}}"
Source: ".senoquant-managed-install"; DestDir: "{{app}}"
Source: "payload.txt"; DestDir: "{{app}}"

[Code]
#include "{WINDOWS_INSTALLER / 'progress_ui.iss'}"
""",
            encoding="utf-8",
        )
        compile_result = cls.run_hidden([str(ISCC), "/Q", str(script)])
        if compile_result.returncode:
            raise RuntimeError(compile_result.stdout + compile_result.stderr)

    @staticmethod
    def run_hidden(command: list[str], *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        return subprocess.run(command, env=env, startupinfo=startup, capture_output=True,
                              text=True, errors="replace", timeout=90, check=False)

    def setUp(self) -> None:
        self.case = self.root / self._testMethodName
        self.case.mkdir()
        self.app = self.case / "Test installation"
        self.app.mkdir()
        self.logs = self.case / "logs"
        self.logs.mkdir()
        self.env = {**os.environ, "TEMP": str(self.logs), "TMP": str(self.logs)}

    def install(self) -> subprocess.CompletedProcess[str]:
        return self.run_hidden(
            [str(self.root / "ui-test.exe"), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/DIR={self.app}"],
            env=self.env,
        )

    def remove_app(self) -> subprocess.CompletedProcess[str]:
        return self.run_hidden(
            [str(self.app / "unins000.exe"), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], env=self.env,
        )

    def operation_log(self, operation: str) -> str:
        (log,) = self.logs.glob(f"SenoQuant-{operation}-*.log")
        return log.read_text(encoding="utf-8-sig")

    def test_setup_and_removal_report_stages(self) -> None:
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Installing test dependencies", self.operation_log("setup"))
        self.assertTrue((self.app / "runtime" / "active").is_file())
        (self.app / "user data.txt").touch()

        result = self.remove_app()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        log = self.operation_log("removal")
        self.assertIn("Checking for running SenoQuant processes", log)
        self.assertIn("Removing the runtime and model cache", log)
        self.assertIn("Removing app files", log)
        self.assertFalse((self.app / "runtime").exists())
        self.assertFalse((self.app / "payload.txt").exists())
        self.assertTrue((self.app / "user data.txt").is_file())

    def test_setup_reports_the_worker_error(self) -> None:
        (self.app / "fail-setup").touch()
        self.assertEqual(self.install().returncode, 70)
        log = self.operation_log("setup")
        self.assertIn("Simulated setup error", log)
        self.assertIn("exited with code 7", log)
        self.assertIn("setup incomplete", log)

    def test_setup_requires_an_active_runtime(self) -> None:
        (self.app / "skip-receipt").touch()
        self.assertEqual(self.install().returncode, 70)
        self.assertIn("did not leave a verified active runtime", self.operation_log("setup"))

    def test_removal_stops_before_deleting_app_files_if_worker_fails(self) -> None:
        self.assertEqual(self.install().returncode, 0)
        (self.app / "fail-removal").touch()
        self.assertNotEqual(self.remove_app().returncode, 0)
        log = self.operation_log("removal")
        self.assertIn("Simulated removal error", log)
        self.assertIn("Removal incomplete", log)
        self.assertNotIn("Removing app files", log)
        self.assertTrue((self.app / "payload.txt").is_file())
        self.assertTrue((self.app / "unins000.exe").is_file())

    def test_removal_stops_when_app_is_running(self) -> None:
        self.assertEqual(self.install().returncode, 0)
        (self.app / "app-running").touch()
        self.assertNotEqual(self.remove_app().returncode, 0)
        log = self.operation_log("removal")
        self.assertIn("SenoQuant is still running", log)
        self.assertNotIn("Removing the runtime and model cache", log)
        self.assertTrue((self.app / "runtime" / "active").is_file())


if __name__ == "__main__":
    unittest.main()
