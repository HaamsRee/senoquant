"""Reader fallback tests that do not load native plugins or start Java."""

import sys
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from senoquant.reader import core


def test_unreadable_tiff_preserves_final_reader_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """Try the fast reader before detection, then surface BioIO's final error."""
    class TiffReader:
        pass

    class BioFormatsReader:
        pass

    path = "unreadable.tif"
    bio_image = Mock(side_effect=[ValueError("Invalid TIFF"), OSError("Cannot open image")])
    bio_image.determine_plugin.side_effect = ValueError("Unknown format")
    monkeypatch.setitem(sys.modules, "bioio", SimpleNamespace(BioImage=bio_image))
    monkeypatch.setattr(core, "_ensure_java_truststore", lambda: None)
    monkeypatch.setattr(core, "_bioformats_reader_class_for_path", lambda *a, **kw: None)

    readers = {"bioio_bioformats": BioFormatsReader, "bioio_tifffile": TiffReader}
    monkeypatch.setattr(core, "_reader_module_priority_for_path", lambda _path: tuple(readers))
    monkeypatch.setattr(core, "_load_reader_class", readers.get)

    with pytest.raises(OSError, match="Cannot open image"):
        core._open_bioimage(path)

    bio_image.determine_plugin.assert_called_once_with(path)
    # Only the non-Java reader is eligible for the fast path.
    assert bio_image.call_args_list == [call(path, reader=TiffReader), call(path)]
