"""Tests for batch spot size filtering."""

import numpy as np
import pytest

from senoquant.tabs.batch.config import (
    BatchJobConfig,
    BatchSpotsConfig,
)


def test_batch_config_serialization_with_spot_filters() -> None:
    """Test that spot size filters are correctly serialized/deserialized."""
    job = BatchJobConfig(
        input_path="/test/input",
        output_path="/test/output",
        spots=BatchSpotsConfig(
            enabled=True,
            detector="ufish",
            channels=["DAPI"],
            settings={"threshold": 0.5},
            min_size=10,
            max_size=500,
        ),
    )

    # Serialize to dict
    config_dict = job.to_dict()
    assert config_dict["spots"]["min_size"] == 10
    assert config_dict["spots"]["max_size"] == 500

    # Deserialize back
    restored = BatchJobConfig.from_dict(config_dict)
    assert restored.spots.min_size == 10
    assert restored.spots.max_size == 500


def test_batch_spots_config_defaults() -> None:
    """Test default values for spot size filters."""
    config = BatchSpotsConfig()
    assert config.min_size == 0
    assert config.max_size == 0
    assert not config.enabled


def test_batch_spots_config_with_filters() -> None:
    """Test creating BatchSpotsConfig with size filters."""
    config = BatchSpotsConfig(
        enabled=True,
        detector="ufish",
        channels=["Channel 0", "Channel 1"],
        settings={"threshold": 0.5},
        min_size=5,
        max_size=100,
    )
    assert config.enabled
    assert config.detector == "ufish"
    assert config.channels == ["Channel 0", "Channel 1"]
    assert config.settings == {"threshold": 0.5}
    assert config.min_size == 5
    assert config.max_size == 100


@pytest.mark.parametrize("detector", ["rmp", "ufish"])
def test_run_batch_applies_saved_diameter_limits(
    tmp_path, monkeypatch, detector: str
) -> None:
    """A diameter range of 2–3 px keeps only the four-pixel label."""
    from senoquant.tabs.batch import backend
    from senoquant.tabs.batch.frontend import BatchTab

    (tmp_path / "image.tif").touch()
    output = tmp_path / "output"
    tab = BatchTab()
    tab._input_path.setText(str(tmp_path))
    tab._output_path.setText(str(output))
    tab._process_scenes.setChecked(False)
    tab._nuclear_enabled.setChecked(False)
    tab._quant_enabled.setChecked(False)
    tab._spot_detector_combo.setCurrentText(detector)
    tab._spot_min_size_spin.setValue(2)
    tab._spot_max_size_spin.setValue(3)

    mask = np.zeros((8, 8), dtype=np.int32)
    mask[0, 0] = 1
    mask[2:4, 2:4] = 7
    mask[5:8, 5:8] = 9
    monkeypatch.setattr(backend, "load_channel_data", lambda *_: (mask, {}))
    model = tab._spots_backend.get_detector(detector)
    monkeypatch.setattr(model, "run", lambda **_: {"mask": mask.copy()})
    monkeypatch.setattr(
        tab, "_start_background_run", lambda worker, **_: worker._run_callable(None)
    )
    tab._run_batch()

    saved = BatchJobConfig.load(str(output / "senoquant_settings.json"))
    assert (saved.spots.min_size, saved.spots.max_size) == (2, 3)
    labels = np.load(output / "image" / f"0_{detector}_spot_labels.npy")
    np.testing.assert_array_equal(labels, np.where(mask == 7, 7, 0))
