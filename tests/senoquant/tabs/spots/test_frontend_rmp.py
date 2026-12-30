"""RMP threshold feedback and hover properties on the final labels layer."""

import numpy as np
import pytest

from tests.conftest import DummyViewer, Image, Labels


@pytest.fixture
def pending_auto_run(monkeypatch):
    """Start an RMP run and let the test choose when the worker finishes."""
    from senoquant.tabs.spots import frontend

    monkeypatch.setattr(frontend, "Image", Image)
    viewer = DummyViewer([Image(np.zeros((8, 8)), name) for name in ("A", "B")])
    tab = frontend.SpotsTab(napari_viewer=viewer)
    tab._settings_widgets["auto_threshold"].setChecked(True)
    pending = {}
    monkeypatch.setattr(tab, "_start_background_run", lambda **kw: pending.update(kw))
    tab._run_detector()
    return tab, pending["on_success"]


@pytest.mark.parametrize("used", [0.0, 0.27])
def test_rmp_auto_updates_threshold_for_next_manual_run(pending_auto_run, used):
    tab, finish = pending_auto_run
    threshold = tab._settings_widgets["manual_threshold"]
    assert not threshold.isEnabled()
    finish({"mask": np.zeros((8, 8), dtype=np.int32), "auto_threshold_used": used})
    assert not threshold.isEnabled()
    assert threshold.value() == used
    tab._settings_widgets["auto_threshold"].setChecked(False)
    assert threshold.isEnabled()
    assert tab.export_settings_state()["settings"]["manual_threshold"] == used


@pytest.mark.parametrize(
    "change", ["layer", "replacement", "detector", "diameter", "edit"]
)
def test_rmp_auto_does_not_overwrite_later_changes(pending_auto_run, change):
    tab, finish = pending_auto_run
    if change == "layer":
        tab._layer_combo.setCurrentText("B")
    elif change == "replacement":
        tab._viewer = DummyViewer([Image(np.zeros((8, 8)), "A")])
    elif change == "detector":
        tab._detector_combo.setCurrentText("ufish")
    elif change == "diameter":
        tab._settings_widgets["extraction_kernel_length"].setValue(7)
    else:
        tab._settings_widgets["auto_threshold"].setChecked(False)
        tab._settings_widgets["manual_threshold"].setValue(0.53)
    edited = tab.export_settings_state()

    finish({"mask": np.zeros((8, 8), dtype=np.int32), "auto_threshold_used": 0.27})

    assert tab.export_settings_state() == edited
    layer = tab._viewer.layers["A_rmp_spot_labels"]
    recorded = layer.metadata["run_history"][-1]["settings"]
    assert recorded["auto_threshold"] is True
    assert recorded["manual_threshold"] == 0.27


@pytest.mark.parametrize("shape", [(8, 8), (2, 8, 8)])
def test_rmp_hover_uses_filtered_spot_ids_and_diameters(monkeypatch, shape):
    from senoquant.tabs.spots import frontend

    monkeypatch.setattr(frontend, "Labels", Labels)
    source = Image(np.zeros(shape), "channel")
    viewer = DummyViewer([source])
    viewer.add_layer = viewer.layers.append
    tab = frontend.SpotsTab(napari_viewer=viewer)
    tab._min_size_spin.setValue(2)
    mask = np.zeros(shape, dtype=np.int32)
    mask[..., :2, :3] = 2
    mask[..., 3, 3] = 3  # Removed by the diameter filter.
    mask[..., 5:, 5:] = 101

    tab._handle_run_result(source, "rmp", {}, {"mask": mask})

    layer = viewer.layers["channel_rmp_spot_labels"]
    np.testing.assert_array_equal(np.unique(layer.data), [0, 2, 101])
    np.testing.assert_array_equal(layer.features["index"], [0, 2, 101])
    diameters = layer.features["Detected diameter (px)"]
    assert np.isnan(diameters[0])
    if len(shape) == 2:
        expected = np.sqrt(4 * np.array([6, 9]) / np.pi)
    else:
        expected = np.cbrt(6 * np.array([12, 18]) / np.pi)
    np.testing.assert_allclose(diameters[1:], expected)

    tab._handle_run_result(source, "ufish", {}, {"mask": mask})
    assert not hasattr(viewer.layers["channel_ufish_spot_labels"], "features")
