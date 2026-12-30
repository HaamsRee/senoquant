"""Assemble the versioned runtime payload shared by the native installers."""

import argparse
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
from urllib.request import urlopen
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
UV_ARCHIVES = {
    "windows": ("uv-x86_64-pc-windows-msvc.zip", "a38b8d1902b7cfbc76b423ba1bb456f623f42064cdc72628b6075b89afd1019a"),
    "macos": ("uv-aarch64-apple-darwin.tar.gz", "743f85035a1996ecb350659e01cd9faea9709829be09b1b4b03c73eaf3c9cd73"),
}
MSVC_VERSION = "14.52.37029"
MSVC_SHA256 = "40d09d7e3ee369b84c7fb47cb76e773c54f2614e24d72fbcbf38a3821f67f86b"
MSVC_URL = (
    "https://download.visualstudio.microsoft.com/download/pr/aad09a18-fd5d-45d3-91e5-9fc87e932d9f/"
    f"{MSVC_SHA256}/Microsoft.VC.14.52.CRT.Redist.X64.base.vsix"
)
MSVC_REDIST_ROOT = "Contents/VC/Redist/MSVC/14.52.37025/x64"
MSVC_DLLS = {
    "Microsoft.VC145.CRT": (
        "concrt140.dll", "msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll",
        "msvcp140_atomic_wait.dll", "msvcp140_codecvt_ids.dll", "vccorlib140.dll",
        "vcruntime140.dll", "vcruntime140_1.dll", "vcruntime140_threads.dll",
    ),
    "Microsoft.VC145.OpenMP": ("vcomp140.dll",),
}
TORCH_HASHES = {
    "cu128": {
        "torch": "34c55443aafd31046a7963b63d30bc3b628ee4a704f826796c865fdfd05bb596",
        "torchvision": "70b3d8bfe04438006ec880c162b0e3aaac90c48b759aa41638dd714c732b182c",
        "torchaudio": "7a1eb6154e05b8056b34c7a41495e09d57f79eb0180eb4e7f3bb2a61845ca8ea",
    },
    "cpu": {
        "torch": "7631ef49fbd38d382909525b83696dc12a55d68492ade4ace3883c62b9fc140f",
        "torchvision": "51603eb071d0681abc4db98b10ff394ace31f425852e8de249b91c09c60eb19a",
        "torchaudio": "db37df7eee906f8fe0a639fdc673f3541cb2e173169b16d4133447eb922d1938",
    },
}


def download_verified(url: str, path: Path, sha256: str) -> None:
    with urlopen(url, timeout=120) as source, path.open("wb") as output:
        shutil.copyfileobj(source, output)
    with path.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != sha256:
            raise RuntimeError(f"Checksum verification failed for {path.name}.")


def bundle_uv(platform: str, version: str, tools: Path) -> None:
    archive_name, sha256 = UV_ARCHIVES[platform]
    url = f"https://github.com/astral-sh/uv/releases/download/{version}/{archive_name}"
    tools.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=tools) as directory:
        archive_path = Path(directory) / archive_name
        download_verified(url, archive_path, sha256)
        if platform == "windows":
            with ZipFile(archive_path) as archive, archive.open("uv.exe") as source:
                with (tools / "uv.exe").open("wb") as output:
                    shutil.copyfileobj(source, output)
        else:
            with tarfile.open(archive_path, "r:gz") as archive:
                source = archive.extractfile("uv-aarch64-apple-darwin/uv")
                with source, (tools / "uv").open("wb") as output:
                    shutil.copyfileobj(source, output)
            (tools / "uv").chmod(0o755)


def bundle_windows_crt(python_dir: Path) -> None:
    # The Windows loader searches the base interpreter's directory for both x64 profiles.
    with tempfile.TemporaryDirectory(dir=python_dir.parent) as directory:
        archive_path = Path(directory) / "msvc-x64.vsix"
        download_verified(MSVC_URL, archive_path, MSVC_SHA256)
        with ZipFile(archive_path) as archive:
            for group, names in MSVC_DLLS.items():
                for name in names:
                    (python_dir / name).write_bytes(archive.read(f"{MSVC_REDIST_ROOT}/{group}/{name}"))


def bundle_windows_python(tools: Path, version: str) -> None:
    # Inno Setup's Windows protections deny traversal of uv's patch-upgrade junction.
    # Package the real, exact-version directory from a uv installation made on the builder.
    request = f"cpython-{version}-windows-x86_64"
    uv = [str(tools / "uv.exe"), "--no-config", "--system-certs"]
    with tempfile.TemporaryDirectory() as directory:
        env = {**os.environ, "UV_PYTHON_INSTALL_DIR": directory}
        subprocess.run(uv + ["python", "install", "--no-bin", "--no-registry", request], env=env, check=True)
        executable = Path(subprocess.check_output(
            uv + ["python", "find", "--system", "--managed-python", "--no-project", request],
            env=env, text=True,
        ).strip()).resolve()
        if not executable.is_relative_to(Path(directory).resolve()):
            raise RuntimeError("uv did not install an isolated copy of Windows Python.")
        python_dir = tools / "python" / version
        shutil.copytree(executable.parent, python_dir)
    bundle_windows_crt(python_dir)
    write_windows_python_cleanup_metadata(tools.parent, python_dir)


def write_windows_python_cleanup_metadata(bundle: Path, python_dir: Path) -> None:
    """Record the bundled Python directories and generated bytecode paths."""
    major, minor, _ = python_dir.name.split(".")
    tag = f"cpython-{major}{minor}"
    paths = []
    for source in (python_dir / "Lib").rglob("*.py"):
        cache_dir = source.parent.relative_to(bundle) / "__pycache__"
        for suffix in ("", ".opt-1", ".opt-2"):
            paths.append((cache_dir / f"{source.stem}.{tag}{suffix}.pyc").as_posix())
    (bundle / "windows-python-cache-files.txt").write_text(
        "\n".join(sorted(paths)) + "\n", encoding="utf-8"
    )
    directories = [python_dir.parent.parent, python_dir.parent, python_dir]
    directories.extend(path for path in sorted(python_dir.rglob("*")) if path.is_dir())
    entries = []
    for directory in directories:
        relative = str(PureWindowsPath(directory.relative_to(bundle))).replace("{", "{{")
        entries.append(f'Name: "{{app}}\\{relative}"; Flags: uninsalwaysuninstall')
    (bundle.parent / "windows-python-uninstall-dirs.iss").write_text(
        "\n".join(entries) + "\n", encoding="utf-8-sig"
    )


def compile_requirements(bundle: Path, profile: str, python: str, pins: dict[str, str]) -> None:
    target = "aarch64-apple-darwin" if profile == "macos" else "x86_64-pc-windows-msvc"
    requirements = ["cjdk", "filelock", "pip", "torch", "torchvision", "torchaudio"]
    if profile != "macos":
        variant = profile.removeprefix("windows-")
        # Both Windows profiles use x64 CPython, including on ARM64 Windows.
        abi = "cp" + "".join(python.split(".")[:2])
        for name, digest in TORCH_HASHES[variant].items():
            wheel = f"{name}-{pins[name]}%2B{variant}-{abi}-{abi}-win_amd64.whl"
            requirements.remove(name)
            requirements.append(f"{name} @ https://download.pytorch.org/whl/{variant}/{wheel}#sha256={digest}")
    lock = bundle / f"{profile}.txt"
    subprocess.run(
        ["uv", "--no-config", "pip", "compile", "--system-certs", "--only-binary", ":all:",
         "--default-index", "https://pypi.org/simple", "--python-version", python,
         "--python-platform", target, "--extra", "all", "--constraint", "constraints.txt",
         "--generate-hashes", "--no-header", "--no-annotate", "--output-file", str(lock),
         "pyproject.toml", "-"],
        cwd=ROOT, env={**os.environ, "MACOSX_DEPLOYMENT_TARGET": "14.0"},
        input="\n".join(requirements) + "\n", text=True, stdout=subprocess.DEVNULL, check=True,
    )
    resolved = re.findall(r"^([\w-]+)(?:==| @ )", lock.read_text(encoding="utf-8"), re.MULTILINE)
    unpinned = set(resolved) - pins.keys()
    if unpinned:
        raise RuntimeError(f"Add installer dependency pins for {', '.join(sorted(unpinned))}.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("platform", choices=UV_ARCHIVES)
    parser.add_argument("bundle", type=Path)
    args = parser.parse_args()
    bundle = args.bundle.resolve()
    bundle.mkdir(parents=True, exist_ok=True)
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    python = (ROOT / ".python-version").read_text(encoding="utf-8").strip()
    pins = dict(re.findall(
        r"^([\w-]+)==([^\s;]+)", (ROOT / "constraints.txt").read_text(encoding="utf-8"), re.MULTILINE,
    ))
    wheels = bundle / "wheels"
    wheels.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=bundle) as directory:
        # uv builds the wheel from the sdist, so stale setuptools output stays out of releases.
        subprocess.run(
            ["uv", "build", "--managed-python", "--python", python, "--system-certs", "--out-dir", directory],
            cwd=ROOT, stdout=sys.stderr, check=True,
        )
        (built_wheel,) = Path(directory).glob("senoquant-*.whl")
        wheel = wheels / built_wheel.name
        shutil.copy2(built_wheel, wheel)
    bundle_uv(args.platform, pins["uv"], bundle / "tools")
    if args.platform == "windows":
        bundle_windows_python(bundle / "tools", python)
    profiles = ("windows-cu128", "windows-cpu") if args.platform == "windows" else ("macos",)
    for profile in profiles:
        compile_requirements(bundle, profile, python, pins)
    runtime = ROOT / "scripts" / "development" / "runtime"
    for source in (ROOT / "installer" / "runtime_bootstrap.py", ROOT / "installer" / "runtime_probe.py",
                   runtime / "check_java.py", runtime / "launch_napari.py", ROOT / ".python-version"):
        shutil.copy2(source, bundle)
    release = {"version": project["project"]["version"], "wheel": wheel.name, "uv": pins["uv"]}
    if args.platform == "windows":
        release["msvc"] = MSVC_VERSION
    (bundle / "release.json").write_text(json.dumps(release) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
