"""Verify development JDK selection without network or a system JDK."""

import os
import sys
from contextlib import nullcontext
from io import BytesIO
import tarfile
from types import SimpleNamespace
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

from scripts.development.runtime import check_java


@pytest.mark.parametrize(
    ("platform", "python_platform", "asset", "extension", "digest"),
    [
        (
            "win32", "win-amd64", "x64_windows", "zip",
            "bbebea1469996b276683c9299c227b294f85c847039c82633218186a4ad4fbf2",
        ),
        (
            "darwin", "macosx-11.0-arm64", "aarch64_mac", "tar.gz",
            "48067f2b7c958ed104a9d8a5749be7d25220b0a356b4d2d1bcfaab3e16ad0b14",
        ),
        (
            "linux", "linux-x86_64", "x64_linux", "tar.gz",
            "bb8a93f9ae6e7a693b2b721e85dbeff26ae1a77447985a8d7afcdd9c7cf6222e",
        ),
    ],
)
def test_configure_java_selects_pinned_jdk_for_python(
    tmp_path, monkeypatch, platform, python_platform, asset, extension, digest,
) -> None:
    root = "jdk-21.0.13.1+2/Contents/Home" if platform == "darwin" else "jdk-21.0.13.1+2"
    java_name = "java.exe" if platform == "win32" else "java"
    launcher = f"{root}/bin/{java_name}"
    artifact = tmp_path / f"jdk.{extension}"
    if extension == "zip":
        with ZipFile(artifact, "w") as archive:
            archive.writestr(launcher, b"java")
    else:
        with tarfile.open(artifact, "w:gz") as archive:
            member = tarfile.TarInfo(launcher)
            member.size = 4
            member.mode = 0o755
            archive.addfile(member, BytesIO(b"java"))

    cached_file = Mock(return_value=artifact)
    constraints = Mock()
    monkeypatch.setitem(sys.modules, "cjdk", SimpleNamespace(cache_file=cached_file))
    monkeypatch.setitem(sys.modules, "filelock", SimpleNamespace(FileLock=lambda *a, **kw: nullcontext()))
    monkeypatch.setitem(
        sys.modules, "scyjava", SimpleNamespace(config=SimpleNamespace(set_java_constraints=constraints))
    )
    monkeypatch.setattr(check_java, "sys", SimpleNamespace(platform=platform, prefix=tmp_path))
    monkeypatch.setattr(
        check_java, "sysconfig", SimpleNamespace(get_platform=lambda: python_platform)
    )
    monkeypatch.setenv("PROCESSOR_ARCHITECTURE", "ARM64")
    monkeypatch.setenv("JAVA_HOME", "system-java")
    monkeypatch.setenv("PATH", "system-bin")

    jdk_home = tmp_path / "senoquant-java" / f"temurin-21.0.13.1+2-{asset}" / root
    assert check_java.configure_java() == jdk_home
    assert (jdk_home / "bin" / java_name).read_bytes() == b"java"
    # A second invocation uses the completed extraction instead of downloading again.
    assert check_java.configure_java() == jdk_home
    cached_file.assert_called_once_with(
        "Temurin OpenJDK 21.0.13.1+2",
        "https://github.com/adoptium/temurin21-binaries/releases/download/"
        f"jdk-21.0.13.1%2B2/OpenJDK21U-jdk_{asset}_hotspot_21.0.13.1_2.{extension}",
        f"OpenJDK21U-jdk_{asset}_hotspot_21.0.13.1_2.{extension}",
        sha256=digest,
        cache_dir=tmp_path / "senoquant-java",
    )
    assert os.environ["JAVA_HOME"] == str(jdk_home)
    assert os.environ["PATH"] == os.pathsep.join((str(jdk_home / "bin"), "system-bin"))
    constraints.assert_called_with(fetch="never", version="21")
