"""Provision and verify the managed JVM and Bio-Formats reader."""

import os
from pathlib import Path
import sys
import sysconfig
import tarfile
from zipfile import BadZipFile, ZipFile

JDK_BUILD = "21.0.13.1+2"
RELEASE_URL = (
    "https://github.com/adoptium/temurin21-binaries/releases/download/"
    f"jdk-{JDK_BUILD.replace('+', '%2B')}"
)
JDK_ARCHIVES = {
    ("win32", "amd64"): (
        "x64_windows", "zip",
        "bbebea1469996b276683c9299c227b294f85c847039c82633218186a4ad4fbf2",
    ),
    ("darwin", "arm64"): (
        "aarch64_mac", "tar.gz",
        "48067f2b7c958ed104a9d8a5749be7d25220b0a356b4d2d1bcfaab3e16ad0b14",
    ),
    ("linux", "x86_64"): (
        "x64_linux", "tar.gz",
        "bb8a93f9ae6e7a693b2b721e85dbeff26ae1a77447985a8d7afcdd9c7cf6222e",
    ),
}


def configure_java() -> Path:
    """Install Temurin in this virtualenv and select it for this process."""
    import cjdk
    from filelock import FileLock
    import scyjava

    # The Python build can be x64 even when the Windows host is ARM64.
    architecture = sysconfig.get_platform().rsplit("-", 1)[-1]
    archive = JDK_ARCHIVES.get((sys.platform, architecture))
    if archive is None:
        raise RuntimeError(f"No development JDK for {sys.platform} {architecture}.")
    target, extension, digest = archive
    version = JDK_BUILD.replace("+", "_")
    filename = f"OpenJDK21U-jdk_{target}_hotspot_{version}.{extension}"
    cache_dir = Path(sys.prefix) / "senoquant-java"
    install_dir = cache_dir / f"temurin-{JDK_BUILD}-{target}"
    java_home = install_dir / f"jdk-{JDK_BUILD}"
    if sys.platform == "darwin":
        java_home /= "Contents/Home"
    java_bin = java_home / "bin"
    java = java_bin / ("java.exe" if sys.platform == "win32" else "java")
    complete = install_dir / f"{digest}.complete"
    install_dir.mkdir(parents=True, exist_ok=True)
    with FileLock(install_dir / "install.lock", timeout=300):
        if not (complete.is_file() and java.is_file()):
            complete.unlink(missing_ok=True)
            package = cjdk.cache_file(
                f"Temurin OpenJDK {JDK_BUILD}",
                f"{RELEASE_URL}/{filename}",
                filename,
                sha256=digest,
                cache_dir=cache_dir,
            )
            if extension == "zip":
                with ZipFile(package) as zip_archive:
                    zip_archive.extractall(install_dir)
            else:
                with tarfile.open(package, "r:gz") as tar_archive:
                    tar_archive.extractall(install_dir, filter="data")
            if not java.is_file():
                raise RuntimeError(f"OpenJDK archive is missing its launcher at {java}.")
            complete.touch()
    os.environ["JAVA_HOME"] = str(java_home)
    path = os.environ.get("PATH", "")
    if path.split(os.pathsep, 1)[0] != str(java_bin):
        os.environ["PATH"] = os.pathsep.join((str(java_bin), path))
    scyjava.config.set_java_constraints(fetch="never", version="21")
    return java_home


def verify_java_and_bioformats(java_home: Path) -> None:
    """Check the selected JVM and read a calibrated image through Bio-Formats."""
    if sys.platform == "win32":
        # Import ONNX Runtime before the SenoQuant package can load Qt.
        import onnxruntime  # noqa: F401

    import scyjava
    from senoquant.reader.bioformats_runtime import ensure_bioformats, verify_bioformats

    ensure_bioformats()
    system = scyjava.jimport("java.lang.System")
    version = system.getProperty("java.version")
    loaded_home = Path(str(system.getProperty("java.home"))).resolve()
    if system.getProperty("java.specification.version") != "21" or loaded_home != java_home.resolve():
        raise RuntimeError(f"Expected the managed OpenJDK 21, found Java {version} at {loaded_home}.")
    print(f"Java {version} ({system.getProperty('os.arch')}) loaded through JPype at {loaded_home}.")
    verify_bioformats()


def main() -> None:
    import cjdk
    import jpype

    try:
        verify_java_and_bioformats(configure_java())
    except (
        BadZipFile, cjdk.CjdkError, OSError, RuntimeError, tarfile.TarError,
        jpype.JVMNotFoundException,
    ) as exc:
        raise SystemExit(f"Could not verify Java and Bio-Formats: {exc}") from exc


if __name__ == "__main__":
    main()
