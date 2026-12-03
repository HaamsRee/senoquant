from __future__ import annotations

from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
WINDOWS_INSTALLER = REPOSITORY_ROOT / "installer" / "windows"
UNINSTALL_SCRIPT = WINDOWS_INSTALLER / "uninstall.ps1"
MANAGED_INSTALL_MARKER = ".senoquant-managed-install"


def _powershell() -> str | None:
    return shutil.which("powershell") or shutil.which("pwsh")


def _run_uninstaller(
    app_dir: Path,
    *,
    check_only: bool = False,
) -> subprocess.CompletedProcess[str]:
    powershell = _powershell()
    if powershell is None:
        raise unittest.SkipTest("PowerShell is unavailable")

    command = [
        powershell,
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(UNINSTALL_SCRIPT),
        "-AppDir",
        str(app_dir),
    ]
    if check_only:
        command.append("-CheckOnly")
    return subprocess.run(command, capture_output=True, text=True, check=False)


class TestWindowsUninstaller(unittest.TestCase):
    def test_removes_only_managed_runtime_files(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_dir:
            app_dir = Path(temporary_dir) / "SenoQuant test install"
            environment_file = app_dir / "env" / "nested" / "runtime.dll"
            environment_file.parent.mkdir(parents=True)
            environment_file.write_text("runtime", encoding="utf-8")
            environment_file.chmod(0o444)
            (app_dir / MANAGED_INSTALL_MARKER).write_text("managed", encoding="utf-8")
            (app_dir / "installed_version").write_text("1.2.3", encoding="utf-8")
            (app_dir / "post_install.log").write_text("log", encoding="utf-8")
            runtime = app_dir / "runtime"
            (runtime / "models").mkdir(parents=True)
            (runtime / ".senoquant-managed-runtime").touch()
            (runtime / "models" / "weights.onnx").touch()
            if sys.platform == "win32":
                package = Path("\\\\?\\" + str(runtime)).joinpath(*("linked-wheels" * 6 for _ in range(4)))
                package.mkdir(parents=True)
                (package / "input.pb").touch()
            user_file = app_dir / "user-data.txt"
            user_file.write_text("preserve me", encoding="utf-8")

            result = _run_uninstaller(app_dir)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((app_dir / "env").exists())
            self.assertFalse(runtime.exists())
            self.assertFalse((app_dir / "installed_version").exists())
            self.assertFalse((app_dir / "post_install.log").exists())
            self.assertTrue((app_dir / MANAGED_INSTALL_MARKER).is_file())
            self.assertEqual(user_file.read_text(encoding="utf-8"), "preserve me")

    def test_refuses_cleanup_without_ownership_marker(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_dir:
            app_dir = Path(temporary_dir) / "SenoQuant"
            environment_file = app_dir / "env" / "runtime.dll"
            environment_file.parent.mkdir(parents=True)
            environment_file.write_text("runtime", encoding="utf-8")

            result = _run_uninstaller(app_dir)

            self.assertNotEqual(result.returncode, 0)
            self.assertTrue(environment_file.is_file())

    def test_check_only_does_not_remove_files(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_dir:
            app_dir = Path(temporary_dir) / "SenoQuant"
            environment_file = app_dir / "env" / "runtime.dll"
            environment_file.parent.mkdir(parents=True)
            environment_file.write_text("runtime", encoding="utf-8")
            (app_dir / MANAGED_INSTALL_MARKER).write_text("managed", encoding="utf-8")

            result = _run_uninstaller(app_dir, check_only=True)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(environment_file.is_file())

    def test_check_only_stops_for_managed_python_process(self) -> None:
        if sys.platform != "win32":
            self.skipTest("Windows process inspection is unavailable")

        with tempfile.TemporaryDirectory() as temporary_dir:
            app_dir = Path(temporary_dir) / "SenoQuant"
            environment_dir = app_dir / "tools" / "python" / "3.11.17"
            environment_dir.mkdir(parents=True)
            (app_dir / MANAGED_INSTALL_MARKER).write_text("managed", encoding="utf-8")
            managed_python = environment_dir / "python.exe"
            # A venv's python.exe is a launcher tied to its pyvenv.cfg.
            source_python = Path(sys._base_executable)
            shutil.copy2(source_python, managed_python)
            for pattern in ("python*.dll", "vcruntime*.dll"):
                for runtime_library in source_python.parent.glob(pattern):
                    shutil.copy2(runtime_library, environment_dir / runtime_library.name)

            process_environment = os.environ.copy()
            process_environment["PYTHONHOME"] = sys.base_prefix
            process = subprocess.Popen(
                [
                    str(managed_python), "-c",
                    "import time; print('ready', flush=True); time.sleep(30)",
                ],
                env=process_environment,
                stdout=subprocess.PIPE,
                text=True,
            )
            try:
                assert process.stdout is not None
                self.assertEqual(process.stdout.readline().strip(), "ready")
                result = _run_uninstaller(app_dir, check_only=True)
            finally:
                process.terminate()
                process.wait(timeout=10)
                if process.stdout is not None:
                    process.stdout.close()

            self.assertEqual(result.returncode, 20, result.stderr)
            self.assertTrue(managed_python.is_file())

    def test_does_not_follow_model_cache_junction_when_cleaning_runtime(self) -> None:
        if sys.platform != "win32" or not _powershell():
            self.skipTest("Windows junctions are unavailable")

        with tempfile.TemporaryDirectory() as temporary_dir:
            root = Path(temporary_dir)
            app_dir = root / "SenoQuant"
            runtime = app_dir / "runtime"
            runtime.mkdir(parents=True)
            (app_dir / MANAGED_INSTALL_MARKER).touch()
            (runtime / ".senoquant-managed-runtime").touch()
            outside = root / "external"
            outside.mkdir()
            data = outside / "user-data.txt"
            data.write_text("preserve me", encoding="utf-8")
            command = "New-Item -ItemType Junction -Path $env:SQ_LINK -Target $env:SQ_TARGET | Out-Null"
            subprocess.run([_powershell(), "-NoProfile", "-Command", command], check=True,
                           env={**os.environ, "SQ_LINK": str(runtime / "models"), "SQ_TARGET": str(outside)})

            result = _run_uninstaller(app_dir)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(runtime.exists())
            self.assertEqual(data.read_text(encoding="utf-8"), "preserve me")

    def test_preserves_files_behind_a_linked_bundled_python_cache(self) -> None:
        if sys.platform != "win32" or not _powershell():
            self.skipTest("Windows junctions are unavailable")

        with tempfile.TemporaryDirectory() as temporary_dir:
            root = Path(temporary_dir)
            app_dir = root / "SenoQuant"
            cache_file = Path("tools/python/3.11.17/Lib/http/__pycache__/server.cpython-311.pyc")
            linked_cache = app_dir / cache_file.parent
            linked_cache.parent.mkdir(parents=True)
            (app_dir / MANAGED_INSTALL_MARKER).touch()
            (app_dir / "windows-python-cache-files.txt").write_text(cache_file.as_posix() + "\n", encoding="utf-8")
            external = root / "external"
            external.mkdir()
            data = external / cache_file.name
            data.write_bytes(b"preserve me")
            command = "New-Item -ItemType Junction -Path $env:SQ_LINK -Target $env:SQ_TARGET | Out-Null"
            subprocess.run([_powershell(), "-NoProfile", "-Command", command], check=True,
                           env={**os.environ, "SQ_LINK": str(linked_cache), "SQ_TARGET": str(external)})

            result = _run_uninstaller(app_dir)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(data.read_bytes(), b"preserve me")

    def test_installer_packages_and_invokes_cleanup(self) -> None:
        build_script = (WINDOWS_INSTALLER / "build_windows_installer.ps1").read_text(
            encoding="utf-8"
        )
        inno_setup = (WINDOWS_INSTALLER / "senoquant.iss").read_text(encoding="utf-8")
        progress_ui = (WINDOWS_INSTALLER / "progress_ui.iss").read_text(encoding="utf-8")

        self.assertIn('".senoquant-managed-install"', build_script)
        self.assertIn('"uninstall.ps1"', build_script)
        self.assertIn('#include "progress_ui.iss"', inno_setup)
        self.assertIn('RunOnceId: "SenoQuantRuntimeCleanup"', inno_setup)
        self.assertIn("CurUninstallStepChanged", progress_ui)
        self.assertIn("-CheckOnly", progress_ui)
