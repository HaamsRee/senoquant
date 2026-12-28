"""Check the Bio-Formats download and startup without network or Java."""

import hashlib
from io import BytesIO
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock, call
from urllib.error import URLError

import pytest

from senoquant.reader import bioformats_runtime as runtime
from senoquant.reader import core


@pytest.fixture
def cached_file(monkeypatch, tmp_path):
    monkeypatch.setattr(runtime, "sys", SimpleNamespace(prefix=tmp_path, base_prefix=tmp_path / "base"))
    monkeypatch.setattr(runtime, "BIOFORMATS_SHA256", hashlib.sha256(b"official JAR").hexdigest())
    return tmp_path / "senoquant-java" / "bioformats_package-8.5.0.jar"


def test_cache_verifies_and_repairs_jar(monkeypatch, cached_file):
    fetch = Mock(side_effect=lambda *args, **kwargs: BytesIO(b"official JAR"))
    monkeypatch.setattr(runtime, "urlopen", fetch)

    assert runtime._cache_jar() == cached_file
    assert runtime._cache_jar().read_bytes() == b"official JAR"
    fetch.assert_called_once_with(runtime.BIOFORMATS_URL, timeout=60)

    cached_file.write_bytes(b"corrupt")
    assert runtime._cache_jar().read_bytes() == b"official JAR"
    assert fetch.call_count == 2


def test_interrupted_download_restarts_from_ome(monkeypatch, cached_file):
    class Interrupted(BytesIO):
        def read(self, size=-1):
            if self.tell():
                raise TimeoutError("lost connection")
            return super().read(size)

    fetch = Mock(side_effect=[Interrupted(b"partial download"), BytesIO(b"official JAR")])
    monkeypatch.setattr(runtime, "urlopen", fetch)
    assert runtime._cache_jar().read_bytes() == b"official JAR"
    assert fetch.call_args_list == [
        call("https://github.com/ome/bioformats/releases/download/v8.5.0/bioformats_package.jar", timeout=60),
        call("https://downloads.openmicroscopy.org/bio-formats/8.5.0/artifacts/bioformats_package.jar", timeout=60),
    ]
    assert not list(cached_file.parent.glob("*.part"))


@pytest.mark.parametrize("fallback", [BytesIO(b"bad JAR"), URLError("both hosts unavailable")])
def test_failed_fallback_never_replaces_cache(monkeypatch, cached_file, fallback):
    fetch = Mock(side_effect=[URLError("unreachable"), fallback])
    monkeypatch.setattr(runtime, "urlopen", fetch)
    with pytest.raises((runtime.BioFormatsRuntimeError, URLError)):
        runtime._cache_jar()
    assert fetch.call_count == 2
    assert not cached_file.exists()
    assert not list(cached_file.parent.glob("*.part"))


@pytest.mark.parametrize("response", [BytesIO(b"bad JAR"), OSError("connection failed")])
def test_failed_download_does_not_publish_partial_jar(monkeypatch, cached_file, response):
    if isinstance(response, OSError):
        monkeypatch.setattr(runtime, "urlopen", Mock(side_effect=response))
    else:
        monkeypatch.setattr(runtime, "urlopen", Mock(return_value=response))

    with pytest.raises((runtime.BioFormatsRuntimeError, OSError)):
        runtime._cache_jar()

    assert runtime.urlopen.call_count == 1
    assert not cached_file.exists()
    assert not list(cached_file.parent.glob("*.part"))


def test_runtime_registers_jar_before_starting_jvm(monkeypatch):
    jar = Path("pinned.jar")
    java = Mock()
    java.jimport.return_value = SimpleNamespace(VERSION="6.7.0")
    monkeypatch.setitem(sys.modules, "scyjava", java)
    monkeypatch.setattr(runtime, "_cache_jar", lambda: jar)
    monkeypatch.setattr(runtime, "_ready", False)

    with pytest.raises(runtime.BioFormatsRuntimeError, match="loaded Bio-Formats 6.7.0"):
        runtime.ensure_bioformats()

    java.reset_mock()
    java.jimport.return_value = SimpleNamespace(VERSION="8.5.0")
    runtime.ensure_bioformats()
    runtime.ensure_bioformats()
    assert [call[0] for call in java.mock_calls] == ["config.add_classpath", "start_jvm", "jimport"]
    java.config.add_classpath.assert_called_once_with(jar)


def test_bioformats_initializes_before_plugin_detection(monkeypatch, tmp_path) -> None:
    """BioIO probes the Java reader before it returns its plugin entry."""
    sample_path = tmp_path / "sample.nrrd"
    sample_path.touch()
    calls = []
    reader = type("Reader", (), {"__module__": "bioio_bioformats.reader"})
    entry = SimpleNamespace(metadata=SimpleNamespace(get_reader=lambda: reader))

    class _BioImage:
        @staticmethod
        def determine_plugin(path):
            assert path == str(sample_path)
            calls.append("discover")
            return entry

        def __init__(self, path, *, reader, dask_tiles):
            assert path == str(sample_path)
            assert dask_tiles is True
            self.reader = reader

    def bioformats_for_path(path, *, match_extension):
        assert path == str(sample_path)
        assert match_extension is True
        return reader

    monkeypatch.setitem(sys.modules, "bioio", SimpleNamespace(BioImage=_BioImage))
    monkeypatch.setattr(core, "_bioformats_reader_class_for_path", bioformats_for_path)
    monkeypatch.setattr(core, "ensure_bioformats", lambda: calls.append("initialize"))

    assert core.get_reader(str(sample_path)) is core._read_senoquant
    assert core._open_bioimage(str(sample_path)).reader is reader
    assert calls == ["initialize", "discover", "initialize", "discover", "initialize"]


def test_unavailable_bioformats_does_not_block_fast_reader(monkeypatch, tmp_path) -> None:
    """Keep a usable TIFF reader and metadata when Java provisioning fails."""
    sample_path = tmp_path / "sample.tif"
    sample_path.touch()
    bioformats = type("Reader", (), {"__module__": "bioio_bioformats.reader"})

    class _TiffReader:
        @staticmethod
        def is_supported_image(path):
            return path == str(sample_path)

    def unavailable():
        raise core.BioFormatsRuntimeError("download failed")

    monkeypatch.setattr(core, "_candidate_fast_reader_classes", lambda path: (_TiffReader,))
    monkeypatch.setattr(core, "_bioformats_reader_class_for_path", lambda path, **kw: bioformats)
    monkeypatch.setattr(core, "ensure_bioformats", unavailable)
    monkeypatch.setitem(sys.modules, "bioio", SimpleNamespace(BioImage=SimpleNamespace(
        determine_plugin=lambda path: pytest.fail("the fast reader should handle discovery"),
    )))

    assert core.get_reader(str(sample_path)) is core._read_senoquant
    tiff = SimpleNamespace(reader=_TiffReader)
    assert core._open_metadata_bioimage(str(sample_path), fallback_image=tiff) is tiff
