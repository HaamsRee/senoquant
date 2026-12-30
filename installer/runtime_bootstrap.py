"""Install and launch the bundled release with the app's private uv and Python."""

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import time
from uuid import uuid4


ROOT_MARKER = ".senoquant-managed-runtime"
ENV_MARKER = ".senoquant-managed-env"
ENVIRONMENT_NAME = re.compile(r"[0-9a-f]{16}-[0-9a-f]{12}")
WINDOWS = sys.platform == "win32"


def report_stage(stage: str) -> None:
    """Send a Windows setup stage alongside the regular worker output."""
    if WINDOWS and os.environ.get("SENOQUANT_INSTALLER_PROGRESS") == "1":
        print(f"[SenoQuant stage] {stage}", flush=True)


def redirected(path: Path) -> bool:
    try:
        entry = path.lstat()
    except FileNotFoundError:
        return False
    return path.is_symlink() or bool(
        getattr(entry, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def remove_tree(path: Path, *, ignore_errors: bool = False) -> None:
    if WINDOWS:
        # Scientific wheels can have paths longer than MAX_PATH in a custom install location.
        value = str(path.absolute())
        if not value.startswith("\\\\?\\"):
            value = "\\\\?\\UNC\\" + value[2:] if value.startswith("\\\\") else "\\\\?\\" + value
        path = Path(value)
    shutil.rmtree(path, ignore_errors=ignore_errors)


@contextmanager
def install_lock(path: Path):
    """Serialize provisioning and activation, including concurrent first launches."""
    if redirected(path):
        raise RuntimeError(f"Refusing to use a redirected install lock: {path}")
    with path.open("a+b") as handle:
        if WINDOWS:
            import msvcrt

            deadline = time.monotonic() + 1800
            while True:
                try:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise RuntimeError("Timed out waiting for another SenoQuant setup.") from None
                    time.sleep(0.25)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        # Closing the handle releases either platform's lock, including after failure.
        yield


def python_in(environment: Path) -> Path:
    return environment / ("Scripts/python.exe" if WINDOWS else "bin/python")


def app_environment(environment: Path, runtime: Path) -> dict[str, str]:
    env = os.environ.copy()
    for key in ("SSL_CERT_FILE", "SSL_CERT_DIR", "PYTHONHOME", "PYTHONPATH"):
        env.pop(key, None)
    env["VIRTUAL_ENV"] = str(environment)
    env["SENOQUANT_MODEL_DIR"] = str(runtime / "models")
    env["PATH"] = os.pathsep.join((str(python_in(environment).parent), env.get("PATH", "")))
    return env


def app_command(environment: Path, script: Path, *args: str) -> list[str]:
    return [str(python_in(environment)), "-E", "-s", "-B", str(script), *args]


def active_environment(runtime: Path) -> Path | None:
    try:
        name = (runtime / "active").read_text(encoding="ascii").strip()
    except (FileNotFoundError, UnicodeError):
        return None
    if ENVIRONMENT_NAME.fullmatch(name):
        environment = runtime / "envs" / name
        if not redirected(environment) and (environment / ENV_MARKER).is_file():
            return environment
    return None


def available(environment: Path, runtime: Path, bundle: Path) -> bool:
    if not python_in(environment).is_file():
        return False
    try:
        java = Path((environment / "java-launcher").read_text(encoding="utf-8").strip())
    except (FileNotFoundError, UnicodeError):
        return False
    if not java.is_file() or not java.resolve().is_relative_to(environment.resolve()):
        return False
    probe = subprocess.run(
        app_command(environment, bundle / "runtime_probe.py", "check", str(java)),
        env=app_environment(environment, runtime), check=False,
    )
    return probe.returncode == 0


def provision(runtime: Path, bundle: Path, wheel: Path, lock: Path, identity: str, profile: str) -> Path:
    uv = bundle / "tools" / ("uv.exe" if WINDOWS else "uv")
    environment = runtime / "envs" / f"{identity}-{uuid4().hex[:12]}"
    environment.mkdir()
    env = app_environment(environment, runtime)
    env["UV_CACHE_DIR"] = str(runtime / "cache")
    # Explicit paths avoid interpreter discovery in the current shell or checkout.
    command = [str(uv), "--no-config", "--system-certs"]
    options = ["--python", str(python_in(environment))]
    try:
        report_stage("Creating the Python environment...")
        print(f"[SenoQuant] Preparing {profile} runtime at {environment}", flush=True)
        subprocess.run(command + ["venv", "--python", sys._base_executable, str(environment)],
                       cwd=bundle, env=env, check=True)
        (environment / ENV_MARKER).touch()
        report_stage("Downloading and installing dependencies...")
        subprocess.run(command + ["pip", "sync", *options, "--require-hashes", "--only-binary", ":all:",
                                  "--default-index", "https://pypi.org/simple", str(lock)],
                       cwd=bundle, env=env, check=True)
        subprocess.run(command + ["pip", "install", *options, "--no-deps", str(wheel)],
                       cwd=bundle, env=env, check=True)
        report_stage("Checking the installed runtime...")
        subprocess.run(command + ["pip", "check", *options], cwd=bundle, env=env, check=True)
        subprocess.run(app_command(environment, bundle / "runtime_probe.py", "verify", profile),
                       cwd=bundle, env=env, check=True)
        pending = runtime / f"active-{environment.name}.tmp"
        pending.write_text(environment.name + "\n", encoding="ascii")
        pending.replace(runtime / "active")
    except BaseException:
        remove_tree(environment, ignore_errors=True)
        raise
    return environment


def ensure_environment(runtime: Path, bundle: Path, profile: str, launch: bool) -> Path:
    release = json.loads((bundle / "release.json").read_text(encoding="utf-8"))
    filename = release["wheel"]
    if not re.fullmatch(r"senoquant-[\w.-]+\.whl", filename):
        raise RuntimeError(f"Invalid bundled SenoQuant wheel name: {filename!r}")
    wheel = bundle / "wheels" / filename
    lock = bundle / f"{profile}.txt"
    revision = hashlib.sha256()
    for path in (wheel, lock, bundle / ".python-version", bundle / "release.json",
                 bundle / "runtime_bootstrap.py", bundle / "runtime_probe.py", bundle / "check_java.py",
                 bundle / "launch_napari.py"):
        with path.open("rb") as stream:
            revision.update(hashlib.file_digest(stream, "sha256").digest())
    identity = revision.hexdigest()[:16]
    current = active_environment(runtime)
    ready = current is not None and available(current, runtime, bundle)
    if ready and current.name.startswith(identity + "-"):
        return current
    try:
        return provision(runtime, bundle, wheel, lock, identity, profile)
    except (OSError, subprocess.CalledProcessError) as exc:
        if launch and ready:
            print(f"[SenoQuant] Setup failed ({exc}). Launching the previous verified runtime.",
                  file=sys.stderr, flush=True)
            return current
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app_data", type=Path)
    parser.add_argument("profile", choices=("windows-cu128", "windows-cpu", "macos"))
    parser.add_argument("mode", choices=("setup", "launch", "smoke"))
    args = parser.parse_args()
    app_data = args.app_data.absolute()
    bundle = Path(__file__).resolve().parent
    runtime = app_data / "runtime"
    if any(redirected(p) for p in (app_data, runtime, runtime / "envs", runtime / "models")):
        raise RuntimeError(f"Refusing to use redirected SenoQuant data at {app_data}.")
    if not (runtime / ROOT_MARKER).is_file():
        raise RuntimeError(f"Missing ownership marker for {runtime}.")
    private_python = bundle / "tools/python" if WINDOWS else runtime / "python"
    if not Path(sys.base_prefix).resolve().is_relative_to(private_python.resolve()):
        raise RuntimeError("The installer must use its private uv-managed Python.")
    report_stage("Checking the existing installation...")
    with install_lock(runtime / "setup.lock"):
        (runtime / "envs").mkdir(exist_ok=True)
        environment = ensure_environment(runtime, bundle, args.profile, args.mode == "launch")
        env = app_environment(environment, runtime)
        report_stage("Finishing runtime setup...")
        subprocess.run(app_command(environment, bundle / "runtime_probe.py", "cleanup", str(app_data)),
                       cwd=bundle, env=env, check=False)
        if args.mode == "setup":
            print(f"[SenoQuant] Runtime ready: {environment}", flush=True)
            return 0
        options = ("--smoke-test",) if args.mode == "smoke" else ("--with", "senoquant")
        app = subprocess.Popen(app_command(environment, bundle / "launch_napari.py", *options),
                               cwd=bundle, env=env)
    return app.wait()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f"[SenoQuant] {exc}")
