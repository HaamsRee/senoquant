"""Tests for Settings tab save/load behavior."""

from __future__ import annotations

import json

from senoquant import __version__
from senoquant.tabs.batch.config import BatchJobConfig
from senoquant.tabs.settings.backend import SettingsBackend
from senoquant.tabs.settings.frontend import SettingsTab


class _SegmentationTabStub:
    """Segmentation tab stub for settings save/load tests."""

    def __init__(self) -> None:
        self.applied: dict | None = None

    def export_settings_state(self) -> dict:
        return {"nuclear": {"model": "default_2d", "settings": {"threshold": 0.2}}}

    def apply_settings_state(self, payload: dict) -> None:
        self.applied = dict(payload)


class _SpotsTabStub:
    """Spots tab stub for settings save/load tests."""

    def __init__(self) -> None:
        self.applied: dict | None = None

    def export_settings_state(self) -> dict:
        return {
            "detector": "ufish",
            "settings": {"threshold": 0.5},
            "size_filter": {"min_size": 2, "max_size": 10},
        }

    def apply_settings_state(self, payload: dict) -> None:
        self.applied = dict(payload)


class _BatchTabStub:
    """Batch tab stub for settings save/load tests."""

    def __init__(self) -> None:
        self.applied: BatchJobConfig | None = None

    def export_job_config(self) -> BatchJobConfig:
        return BatchJobConfig(input_path="/input", output_path="/output")

    def apply_job_config(self, job: BatchJobConfig) -> None:
        self.applied = job


def test_settings_tab_save_writes_unified_bundle(tmp_path, monkeypatch) -> None:
    """Save settings as a unified bundle with optional batch payload."""
    seg_tab = _SegmentationTabStub()
    spots_tab = _SpotsTabStub()
    batch_tab = _BatchTabStub()
    tab = SettingsTab(
        backend=SettingsBackend(),
        segmentation_tab=seg_tab,
        spots_tab=spots_tab,
        batch_tab=batch_tab,
    )

    output_path = tmp_path / "senoquant_settings.json"
    monkeypatch.setattr(
        "senoquant.tabs.settings.frontend.QFileDialog.getSaveFileName",
        lambda *_args, **_kwargs: (str(output_path), "JSON (*.json)"),
    )

    tab._save_settings()

    payload = json.loads(output_path.read_text(encoding="utf-8"))
    assert payload["schema"] == "senoquant.settings"
    assert payload["senoquant_version"] == __version__
    assert payload["tab_settings"]["segmentation"]["nuclear"]["model"] == "default_2d"
    assert payload["tab_settings"]["spots"]["detector"] == "ufish"
    assert payload["batch_job"]["input_path"] == "/input"


def test_settings_tab_load_applies_seg_spots_and_batch(tmp_path, monkeypatch) -> None:
    """Load settings and populate segmentation, spots, and batch tabs."""
    seg_tab = _SegmentationTabStub()
    spots_tab = _SpotsTabStub()
    batch_tab = _BatchTabStub()
    tab = SettingsTab(
        backend=SettingsBackend(),
        segmentation_tab=seg_tab,
        spots_tab=spots_tab,
        batch_tab=batch_tab,
    )

    payload = SettingsBackend().build_bundle(
        segmentation={"nuclear": {"model": "default_2d", "settings": {"a": 1}}},
        spots={"detector": "ufish", "settings": {"b": 2}},
        batch_job={"input_path": "/from-json", "output_path": "/out-json"},
    )
    payload["senoquant_version"] = "0.9.0"
    input_path = tmp_path / "settings.json"
    input_path.write_text(json.dumps(payload), encoding="utf-8")

    monkeypatch.setattr(
        "senoquant.tabs.settings.frontend.QFileDialog.getOpenFileName",
        lambda *_args, **_kwargs: (str(input_path), "JSON (*.json)"),
    )

    tab._load_settings()

    assert seg_tab.applied == {"nuclear": {"model": "default_2d", "settings": {"a": 1}}}
    assert spots_tab.applied == {"detector": "ufish", "settings": {"b": 2}}
    assert isinstance(batch_tab.applied, BatchJobConfig)
    assert batch_tab.applied.input_path == "/from-json"
    assert batch_tab.applied.output_path == "/out-json"


def test_rmp_settings_round_trip_in_spots_and_batch(tmp_path, monkeypatch):
    """Preserve two decimals in both tabs while the arrows move by 0.1."""
    from senoquant.tabs.batch.config import BatchSpotsConfig
    from senoquant.tabs.batch.frontend import BatchTab
    from senoquant.tabs.spots.frontend import QDoubleSpinBox, SpotsTab

    # The Qt stub accepts any float even if the displayed precision is wrong.
    decimals = {}
    steps = {}

    def record_decimals(widget, count):
        decimals[widget] = count

    def record_step(widget, value):
        steps[widget] = value

    monkeypatch.setattr(QDoubleSpinBox, "setDecimals", record_decimals)
    monkeypatch.setattr(QDoubleSpinBox, "setSingleStep", record_step)
    spots = SpotsTab()
    batch = BatchTab()
    batch._quant_tab.load_feature_configs = lambda _features: None
    defaults = {
        "extraction_kernel_length": 5,
        "manual_threshold": 0.10,
        "auto_threshold": False,
    }
    assert spots.export_settings_state()["settings"] == defaults
    assert batch.export_job_config().spots.settings == defaults
    interactive = dict(defaults, manual_threshold=0.13, auto_threshold=True)
    spots.apply_settings_state({"detector": "rmp", "settings": interactive})
    batch_spots = BatchSpotsConfig(
        enabled=True,
        detector="rmp",
        channels=["0"],
        settings=dict(defaults, extraction_kernel_length=7, manual_threshold=0.94),
        min_size=3,
        max_size=8,
    )
    batch.apply_job_config(BatchJobConfig(spots=batch_spots))
    tab = SettingsTab(spots_tab=spots, batch_tab=batch)
    path = tmp_path / "senoquant_settings.json"
    for dialog in ("getSaveFileName", "getOpenFileName"):
        monkeypatch.setattr(
            f"senoquant.tabs.settings.frontend.QFileDialog.{dialog}",
            lambda *_args: (str(path), "JSON (*.json)"),
        )
    tab._save_settings()
    spots.apply_settings_state({"detector": "ufish"})
    batch._spot_detector_combo.setCurrentText("ufish")
    tab._load_settings()

    restored = spots.export_settings_state()
    assert restored["detector"] == "rmp"
    assert restored["settings"] == interactive
    batch._open_settings_dialog("spot")
    for widgets in (spots._settings_widgets, batch._spot_settings_widgets):
        threshold = widgets["manual_threshold"]
        assert decimals[threshold] == 2
        assert steps[threshold] == 0.1
    assert not spots._settings_widgets["manual_threshold"].isEnabled()
    assert batch._spot_settings_widgets["manual_threshold"].isEnabled()
    assert batch.export_job_config().spots == batch_spots
