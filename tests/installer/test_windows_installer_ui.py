"""Exercise native setup and removal with synthetic PowerShell workers."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from uuid import uuid4


WINDOWS_INSTALLER = Path(__file__).resolve().parents[2] / "installer" / "windows"
ISCC = os.environ.get("SENOQUANT_ISCC") or shutil.which("ISCC.exe")
CACHE_FILE = Path("tools/python/3.11.17/Lib/http/__pycache__/server.cpython-311.pyc")
DETAILS_PROBE = r"""param([string]$AppDir)
if ($env:SENOQUANT_TEST_DETAILS -ne '1') { return }

Write-Output 'Waiting for details clicks'
$receipt = Join-Path $AppDir 'details-verified'
$deadline = (Get-Date).AddSeconds(10)
while (-not (Test-Path -LiteralPath $receipt)) {
    if ((Get-Date) -ge $deadline) { throw 'The details button did not respond.' }
    Start-Sleep -Milliseconds 50
}
Remove-Item -LiteralPath $receipt
Write-Output 'Details button responded during the worker'
"""
SETUP_WORKER = r"""param([string]$AppDir)
$ErrorActionPreference = 'Stop'
Write-Output '[SenoQuant stage] Installing test dependencies...'
& (Join-Path $PSScriptRoot 'details_probe.ps1') -AppDir $AppDir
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
$ErrorActionPreference = 'Stop'
if (Test-Path -LiteralPath (Join-Path $AppDir 'app-running')) { exit 20 }
if (-not $CheckOnly) { & (Join-Path $PSScriptRoot 'details_probe.ps1') -AppDir $AppDir }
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
        cls.addClassCleanup(cls.cleanup_fixture, directory)
        cls.root = Path(directory.name).resolve()
        (cls.root / "post_install.ps1").write_text(SETUP_WORKER, encoding="ascii")
        (cls.root / "uninstall.ps1").write_text(REMOVAL_WORKER, encoding="ascii")
        (cls.root / "details_probe.ps1").write_text(DETAILS_PROBE, encoding="ascii")
        shutil.copy2(WINDOWS_INSTALLER / "uninstall.ps1", cls.root / "cleanup.ps1")
        (cls.root / ".senoquant-managed-install").touch()
        (cls.root / "payload.txt").touch()
        (cls.root / "server.py").touch()
        (cls.root / "windows-python-cache-files.txt").write_text(CACHE_FILE.as_posix() + "\n", encoding="utf-8")
        script = cls.root / "ui-test.iss"
        script.write_text(
            f"""[Setup]
AppId={{{{{uuid4()}}}}}
AppName=SenoQuant UI Test
AppVersion=0.0.0
DefaultDirName={{tmp}}\\SenoQuant UI Test
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CreateUninstallRegKey=no
OutputDir=.
OutputBaseFilename=ui-test
WizardStyle=modern

[Dirs]
Name: "{{app}}"; Flags: uninsalwaysuninstall
Name: "{{app}}\\tools"; Flags: uninsalwaysuninstall
Name: "{{app}}\\tools\\python"; Flags: uninsalwaysuninstall
Name: "{{app}}\\tools\\python\\3.11.17"; Flags: uninsalwaysuninstall
Name: "{{app}}\\tools\\python\\3.11.17\\Lib"; Flags: uninsalwaysuninstall
Name: "{{app}}\\tools\\python\\3.11.17\\Lib\\http"; Flags: uninsalwaysuninstall

[Files]
Source: "*.ps1"; DestDir: "{{app}}"
Source: ".senoquant-managed-install"; DestDir: "{{app}}"
Source: "payload.txt"; DestDir: "{{app}}"
Source: "server.py"; DestDir: "{{app}}\\tools\\python\\3.11.17\\Lib\\http"
Source: "windows-python-cache-files.txt"; DestDir: "{{app}}"

[Code]
#include "{WINDOWS_INSTALLER / 'progress_ui.iss'}"
#include "{Path(__file__).with_name('check_details_clicks.iss').resolve()}"

<event('CurUninstallStepChanged')>
procedure SignalUninstallComplete(Step: TUninstallStep);
begin
  if Step = usDone then
    SaveStringToFile(ExpandConstant('{{%TEMP}}\\uninstall-complete'), 'ok', False);
end;
""",
            encoding="utf-8",
        )
        compile_result = cls.run_hidden([str(ISCC), "/Q", str(script)])
        if compile_result.returncode:
            raise RuntimeError(compile_result.stdout + compile_result.stderr)

    @staticmethod
    def cleanup_fixture(directory: tempfile.TemporaryDirectory[str]) -> None:
        # Inno's second uninstaller process can still be closing its temp files.
        deadline = time.monotonic() + 3
        while True:
            try:
                directory.cleanup()
                return
            except PermissionError as error:
                if error.winerror != 32 or time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)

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
        result = self.run_hidden(
            [str(self.app / "unins000.exe"), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], env=self.env,
        )
        if result.returncode == 0:
            # The original Inno process exits before its temporary copy finishes deleting files.
            receipt = self.logs / "uninstall-complete"
            deadline = time.monotonic() + 10
            while not receipt.exists():
                self.assertLess(time.monotonic(), deadline, "The uninstaller's final phase did not finish")
                time.sleep(0.05)
        return result

    def operation_log(self, operation: str) -> str:
        (log,) = self.logs.glob(f"SenoQuant-{operation}-*.log")
        return log.read_text(encoding="utf-8-sig")

    def create_python_cache(self) -> Path:
        cache = self.app / CACHE_FILE
        cache.parent.mkdir(parents=True)
        cache.touch()
        return cache

    def test_setup_and_removal_report_stages(self) -> None:
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Installing test dependencies", self.operation_log("setup"))
        self.assertTrue((self.app / "runtime" / "active").is_file())
        cache = self.create_python_cache()
        user_file = self.app / "user data.txt"
        user_file.write_text("user data", encoding="utf-8")
        user_cache = cache.with_name("custom.cpython-311.pyc")
        user_cache.write_bytes(b"user cache")

        result = self.remove_app()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        log = self.operation_log("removal")
        self.assertIn("Checking for running SenoQuant processes", log)
        self.assertIn("Removing the runtime and model cache", log)
        self.assertIn("Removing app files", log)
        self.assertFalse((self.app / "runtime").exists())
        self.assertFalse((self.app / "payload.txt").exists())
        self.assertFalse(cache.exists())
        self.assertEqual(user_file.read_text(encoding="utf-8"), "user data")
        self.assertEqual(user_cache.read_bytes(), b"user cache")

    def test_removal_deletes_install_folder_when_empty(self) -> None:
        # A previous uninstall can leave cache files and their parent folders behind.
        self.create_python_cache()
        self.assertEqual(self.install().returncode, 0)

        result = self.remove_app()

        self.assertEqual(result.returncode, 0, self.operation_log("removal"))
        self.assertFalse(self.app.exists())

    def test_setup_reports_the_worker_error(self) -> None:
        (self.app / "fail-setup").touch()
        self.assertEqual(self.install().returncode, 70)
        log = self.operation_log("setup")
        self.assertIn("Simulated setup error", log)
        self.assertIn("exited with code 7", log)
        self.assertIn("setup incomplete", log)

    def test_details_respond_during_setup_and_removal(self) -> None:
        self.env["SENOQUANT_TEST_DETAILS"] = "1"
        result = self.install()
        log = self.operation_log("setup")
        self.assertEqual(result.returncode, 0, log)
        self.assertIn("Details button responded during the worker", log)

        result = self.remove_app()
        log = self.operation_log("removal")
        self.assertEqual(result.returncode, 0, log)
        self.assertIn("Details button responded during the worker", log)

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
