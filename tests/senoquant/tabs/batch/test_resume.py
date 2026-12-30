"""Check release provenance when batch processing retains existing results."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import numpy as np
import pytest

from senoquant import __version__
from senoquant.tabs.batch import backend
from senoquant.utils.path_io import exists, join, mkdirs, read_json, write_json
from senoquant.utils.settings_bundle import build_settings_bundle


@pytest.fixture
def run_batch(tmp_path: Path, monkeypatch):
    """Run a batch with one previous input and one new input."""
    source = tmp_path / "input"
    source.mkdir()
    for stem in ("previous", "new"):
        (source / f"{stem}.tif").touch()

    pixels = np.ones((2, 2), dtype=np.uint16)
    monkeypatch.setattr(backend, "load_channel_data", lambda *_: (pixels, {}))
    model = SimpleNamespace(run=lambda **kwargs: {"masks": pixels})
    processor = backend.BatchBackend(
        segmentation_backend=SimpleNamespace(get_model=lambda name: model),
        spots_backend=object(),
    )

    def run(output: str | Path, *, overwrite: bool = False):
        return processor.process_folder(
            input_path=str(source),
            output_path=str(output),
            nuclear_model="test",
            nuclear_channel=0,
            overwrite=overwrite,
        )

    return run


@pytest.mark.parametrize("remote", [False, True])
@pytest.mark.parametrize("previous", ["0.9.0", None])
def test_incompatible_resume_leaves_results_and_settings_intact(
    tmp_path: Path, run_batch, remote: bool, previous: str | None
) -> None:
    """Preserve both versioned and legacy results on disk and remote storage."""
    if remote:
        pytest.importorskip("fsspec")
        root = f"memory://batch-{uuid4().hex}/out"
    else:
        root = str(tmp_path / "out")
    original = build_settings_bundle(
        batch_job={"input_path": "previous-input"}, senoquant_version=previous
    )
    settings = write_json(join(root, "senoquant_settings.json"), original)
    sentinel = write_json(join(root, "previous", "results.json"), {"objects": 5})

    with pytest.raises(ValueError, match="Choose a new output folder") as error:
        run_batch(root)

    assert (previous or "no readable SenoQuant version") in str(error.value)
    assert __version__ in str(error.value)
    assert read_json(settings) == original
    assert read_json(sentinel) == {"objects": 5}
    assert not exists(join(root, "new"))


def test_corrupt_batch_record_is_preserved(tmp_path: Path, run_batch) -> None:
    """Leave an unreadable settings file available for recovery."""
    root = tmp_path / "out"
    (root / "previous").mkdir(parents=True)
    settings = root / "senoquant_settings.json"
    settings.write_bytes(b'{"schema":')
    with pytest.raises(ValueError, match="no readable SenoQuant version"):
        run_batch(root)
    assert settings.read_bytes() == b'{"schema":'
    assert not (root / "new").exists()


def test_same_release_can_resume_and_skip_previous_results(
    tmp_path: Path, run_batch
) -> None:
    """Retain the usual skip behavior when the recorded release matches."""
    root = tmp_path / "out"
    mkdirs(root / "previous")
    settings = root / "senoquant_settings.json"
    write_json(settings, build_settings_bundle(batch_job={"input_path": "input"}))
    summary = run_batch(root)
    assert (summary.processed, summary.skipped, summary.failed) == (1, 1, 0)
    assert read_json(settings)["senoquant_version"] == __version__


@pytest.mark.parametrize("overwrite", [False, True])
def test_settings_only_or_explicit_overwrite_starts_a_new_run(
    tmp_path: Path, run_batch, overwrite: bool
) -> None:
    """An old profile alone is safe to replace, as is an explicit rerun."""
    root = tmp_path / "out"
    root.mkdir()
    if overwrite:
        (root / "previous").mkdir()
    settings = root / "senoquant_settings.json"
    settings.write_text(json.dumps({"input_path": "old"}), encoding="utf-8")
    summary = run_batch(root, overwrite=overwrite)
    assert (summary.processed, summary.skipped, summary.failed) == (2, 0, 0)
    assert read_json(settings)["senoquant_version"] == __version__
