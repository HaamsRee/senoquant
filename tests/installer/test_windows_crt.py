from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest

from installer import prepare_runtime


def test_windows_python_cache_manifest_lists_only_caches_from_bundled_sources(tmp_path: Path) -> None:
    bundle = tmp_path / "senoquant"
    lib = bundle / "tools" / "python" / "3.11.17" / "Lib" / "http"
    lib.mkdir(parents=True)
    (lib / "server.py").touch()
    (lib / "user-data.txt").touch()

    prepare_runtime.write_windows_python_cleanup_metadata(bundle, lib.parent.parent)

    manifest = bundle / "windows-python-cache-files.txt"
    cache = "tools/python/3.11.17/Lib/http/__pycache__/server.cpython-311"
    assert set(manifest.read_text(encoding="utf-8").splitlines()) == {
        f"{cache}.pyc", f"{cache}.opt-1.pyc", f"{cache}.opt-2.pyc",
    }

    include = tmp_path / "windows-python-uninstall-dirs.iss"
    paths = [r"tools", r"tools\python", r"tools\python\3.11.17",
             r"tools\python\3.11.17\Lib", r"tools\python\3.11.17\Lib\http"]
    assert include.read_text(encoding="utf-8-sig").splitlines() == [
        f'Name: "{{app}}\\{path}"; Flags: uninsalwaysuninstall' for path in paths
    ]


def test_windows_crt_stages_only_x64_release_dlls(tmp_path, monkeypatch):
    python_dir = tmp_path / "python"
    python_dir.mkdir()
    (python_dir / "vcruntime140.dll").write_bytes(b"original Python runtime")
    expected = {name for names in prepare_runtime.MSVC_DLLS.values() for name in names}

    def download(url, path, sha256):
        assert url == prepare_runtime.MSVC_URL
        assert sha256 == prepare_runtime.MSVC_SHA256
        with ZipFile(path, "w") as archive:
            for group, names in prepare_runtime.MSVC_DLLS.items():
                for name in names:
                    archive.writestr(f"{prepare_runtime.MSVC_REDIST_ROOT}/{group}/{name}", name)
            archive.writestr("debug_nonredist/x64/Microsoft.VC145.DebugCRT/msvcp140d.dll", "debug")
            archive.writestr("arm64/Microsoft.VC145.CRT/msvcp140.dll", "ARM64")

    monkeypatch.setattr(prepare_runtime, "download_verified", download)

    prepare_runtime.bundle_windows_crt(python_dir)

    assert {dll.name for dll in python_dir.iterdir()} == expected
    assert (python_dir / "msvcp140.dll").read_bytes() == b"msvcp140.dll"
    assert (python_dir / "vcruntime140.dll").read_bytes() == b"vcruntime140.dll"


def test_windows_crt_does_not_extract_unverified_archive(tmp_path, monkeypatch):
    python_dir = tmp_path / "python"
    python_dir.mkdir()
    monkeypatch.setattr(prepare_runtime, "urlopen", lambda *_, **__: BytesIO(b"unverified"))

    with pytest.raises(RuntimeError, match="Checksum verification failed"):
        prepare_runtime.bundle_windows_crt(python_dir)

    assert not list(python_dir.iterdir())
