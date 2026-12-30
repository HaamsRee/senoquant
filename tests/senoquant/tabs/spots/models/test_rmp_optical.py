"""Regression cases for the optical fit behind the rmp detector."""

from types import SimpleNamespace

import numpy as np
import pytest
from scipy import ndimage as ndi

from senoquant.tabs.spots.backend import SpotsBackend
from senoquant.tabs.spots.models.rmp import model, postprocess
from senoquant.tabs.spots.models.rmp.config import RMPSettings
from senoquant.tabs.spots.models.rmp.fit import fit_volume
from senoquant.tabs.spots.models.rmp.instances import assemble_instances
from senoquant.tabs.spots.models.rmp.optical_checks import RingMeasurements
from senoquant.tabs.spots.models.rmp.seeds import _noise_sigma, _plateau_seeds


def test_rmp_keeps_one_detector_and_matching_defaults() -> None:
    backend = SpotsBackend()
    names = backend.list_detector_names()
    assert "rmp" in names and "RMP PST" not in names
    defaults = RMPSettings()
    assert {
        s["key"]: s["default"] for s in backend.get_detector("rmp").list_settings()
    } == {
        "auto_threshold": defaults.auto_threshold,
        "manual_threshold": defaults.manual_threshold,
        "extraction_kernel_length": defaults.extraction_se_length,
    }


def test_rmp_2d_distinguishes_nearby_core_from_ring(monkeypatch) -> None:
    y, x = np.ogrid[:96, :96]
    radius = np.hypot(y - 32, x - 32)

    def peak(cy, cx, sigma):
        return np.exp(-((y - cy) ** 2 + (x - cx) ** 2) / (2 * sigma**2))

    ring = 0.2 * np.exp(-0.5 * ((radius - 7) / 0.9) ** 2)
    ring *= 1 + 0.12 * np.cos(3 * np.arctan2(y - 32, x - 32))
    image = np.clip(
        0.05
        + 1.60 * peak(32, 32, 1.45)
        + 0.4 * peak(34, 40, 1.15)
        + 0.25 * peak(61, 58, 1.05)
        + ring,
        0,
        1,
    ).astype(np.float32)
    detector = model.RMPDetector()
    # Use candidates that include the ring, without the fixture's torch stub.
    monkeypatch.setattr(model, "_dask_available", lambda: False)
    monkeypatch.setattr(model, "wavelet_denoise_input", lambda array, **kwargs: array)
    monkeypatch.setattr(
        model,
        "_compute_top_hat_nd",
        lambda array, *_args, **_kwargs: np.clip(
            (array - ndi.gaussian_filter(array, 3)) * 10, 0, 1
        ),
    )
    monkeypatch.setattr(postprocess, "_normalize_top_hat_unit", lambda array: array)
    labels = detector.run(layer=SimpleNamespace(data=image))["mask"]
    assert labels.shape == image.shape
    assert labels[32, 32] and labels[34, 40] and labels[32, 32] != labels[34, 40]
    assert labels[61, 58] and len(np.unique(labels)) == 4
    assert not detector.run(
        layer=SimpleNamespace(data=image), settings={"manual_threshold": 1}
    )["mask"].any()


def test_rmp_3d_keeps_axial_identity_and_excludes_both_margins() -> None:
    z, y, x = np.ogrid[:17, :64, :64]

    def peak(cz, cy, cx):
        return np.exp(
            -0.5
            * (((z - cz) / 1.2) ** 2 + ((y - cy) / 1.25) ** 2 + ((x - cx) / 1.25) ** 2)
        )

    raw = (
        0.03
        + 0.8 * peak(6, 17, 17)
        + 0.35 * peak(15, 45, 45)
        + 0.4 * peak(1, 14, 46)
        + 0.6 * peak(2, 44, 16)
    ).astype(np.float32)
    ref = ndi.gaussian_filter(raw, 0.45)
    response = np.clip((ref - ndi.gaussian_filter(ref, (2, 3, 3))) * 10, 0, 1)
    labels, _ = fit_volume(raw, ref, response, 0.1, 5)
    assert labels.shape == raw.shape
    assert labels[5, 17, 17] == labels[6, 17, 17] == labels[7, 17, 17] > 0
    assert not labels[:, 40:50, 40:50].any()
    assert not labels[:, 9:20, 40:52].any()
    assert labels[1, 44, 16] == labels[2, 44, 16] > 0
    reverse, _ = fit_volume(raw[::-1], ref[::-1], response[::-1], 0.1, 5)
    np.testing.assert_array_equal(labels, reverse[::-1])


def test_same_cutoff_keeps_the_same_candidates_with_tied_peaks(monkeypatch) -> None:
    """A high score elsewhere must not add a second manual-only cutoff."""
    data = np.array([[0, 0.041, 0.0411, 0.6, 1]], dtype=np.float32)
    scores = np.array([[0, 0.41, 0.411, 1, 1]], dtype=np.float32)
    monkeypatch.setattr(postprocess, "_normalize_top_hat_unit", lambda _: scores.copy())
    monkeypatch.setattr(postprocess, "threshold_otsu", lambda _: 0.412109375)
    for config in (
        RMPSettings(auto_threshold=True, manual_threshold=1.0),
        RMPSettings(manual_threshold=0.41),
        RMPSettings(manual_threshold=0.412109375),
    ):
        response, threshold = postprocess._candidate_response(data, config)
        assert threshold == 0.41
        np.testing.assert_array_equal(response, scores)
        np.testing.assert_array_equal(response > threshold, [[0, 0, 1, 1, 1]])


def test_square_root_response_uses_the_robust_scale() -> None:
    """Cover weak, reference-level, bright and tied peaks on a known background."""
    data = np.resize(np.array([0, 0.01, 0.02], dtype=np.float32), (150, 150))
    # Median and MAD are both 0.01. The noise term sets the scale because
    # fewer than 0.1% of the positive responses are bright outliers.
    sigma = 1.4826 * 0.01
    ratios = np.array([0, 0.1, 0.5, 1, 2, 3, 3])
    data[0, :7] = 0.01 + 0.5 * sigma + ratios * (4.5 * sigma)
    before = data.copy()
    scores = postprocess._normalize_top_hat_unit(data)
    np.testing.assert_array_equal(data, before)
    assert scores.dtype == np.float32
    np.testing.assert_allclose(
        scores[0, :7], ratios / np.sqrt(1 + ratios**2), atol=1e-6
    )
    data[0, 6] = 1.0
    changed = postprocess._normalize_top_hat_unit(data)
    np.testing.assert_array_equal(changed[0, :6], scores[0, :6])
    assert changed[0, 6] > scores[0, 6]


def test_neighboring_float32_responses_remain_ordered() -> None:
    """Rounding the denominator too early can reverse adjacent peak scores."""
    data = np.resize(np.array([0, 0.01, 0.02], dtype=np.float32), (150, 150))
    start = np.float32(0.0828)
    data[0] = start + np.arange(data.shape[1]) * np.spacing(start)
    scores = postprocess._normalize_top_hat_unit(data)
    assert np.all(np.diff(scores[0]) >= 0)


def test_square_root_response_when_bright_percentile_sets_scale() -> None:
    """An isolated peak sets the signal scale even when the MAD is zero."""
    data = np.zeros((2, 32, 32), dtype=np.float32)
    data[:, 12, 13] = 0.8
    data[1, 3, :3] = [np.nan, np.inf, -np.inf]
    scores = postprocess._normalize_top_hat_unit(data)
    assert np.count_nonzero(scores) == 2
    np.testing.assert_allclose(scores[:, 12, 13], 1 / np.sqrt(2), atol=1e-6)


def test_bright_peaks_share_one_scale_in_auto_and_manual(monkeypatch) -> None:
    data = np.resize(np.array([0, 0.01, 0.02], dtype=np.float32), (150, 150))
    data[0, :6] = [0.04, 0.07, 0.12, 0.18, 0.27, 0.27]
    scores = postprocess._normalize_top_hat_unit(data)
    assert scores[0, 2] < 0.90 < scores[0, 3] < scores[0, 4] == scores[0, 5] < 1

    def otsu(response):
        np.testing.assert_array_equal(response, scores)
        return 0.902

    monkeypatch.setattr(postprocess, "threshold_otsu", otsu)
    for config in (
        RMPSettings(auto_threshold=True),
        RMPSettings(manual_threshold=0.90),
    ):
        response, threshold = postprocess._candidate_response(data, config)
        assert threshold == 0.90
        np.testing.assert_array_equal(response, scores)
        np.testing.assert_array_equal(response[0, :6] > threshold, [0, 0, 0, 1, 1, 1])


def test_auto_cutoff_round_trips_as_manual_through_the_detector(monkeypatch) -> None:
    y, x = np.ogrid[:48, :48]
    image = np.exp(-((y - 24) ** 2 + (x - 24) ** 2) / 3.0).astype(np.float32)
    monkeypatch.setattr(model, "_process_plane", lambda plane, _: (plane, plane))
    detector = model.RMPDetector()
    for data in (image, np.zeros_like(image)):
        layer = SimpleNamespace(data=data)
        auto = detector.run(
            layer=layer, settings={"auto_threshold": True, "manual_threshold": 1}
        )
        threshold = auto["auto_threshold_used"]
        assert threshold == round(threshold, 2)
        if data.any():
            assert 0 < threshold < 1 and auto["mask"][24, 24] > 0
        else:
            assert threshold == 0 and not auto["mask"].any()
        manual = detector.run(layer=layer, settings={"manual_threshold": threshold})
        assert "auto_threshold_used" not in manual
        np.testing.assert_array_equal(auto["mask"], manual["mask"])


def test_reversing_z_preserves_noise_estimate_and_margin_plateau() -> None:
    data = np.random.default_rng(4).normal(size=(8, 513, 514)).astype(np.float32)
    assert _noise_sigma(data) == _noise_sigma(data[::-1])
    peak = np.zeros((8, 5, 5))
    peak[1:3, 2, 2] = 1
    for stack, z in ((peak, 2), (peak[::-1], 5)):
        np.testing.assert_array_equal(_plateau_seeds(stack, stack > 0), [[z, 2, 2]])


@pytest.mark.parametrize("depth", [3, 4, 5, 10])
def test_middle_plane_or_exact_half_plane_is_unbiased(depth) -> None:
    z, y, x = np.ogrid[:depth, :32, :32]
    raw = (
        0.07
        + 0.8
        * np.exp(
            -0.5
            * (
                ((z - (depth - 1) / 2) / 1.2) ** 2
                + ((y - 16) / 1.25) ** 2
                + ((x - 16) / 1.25) ** 2
            )
        )
    ).astype(np.float32)
    labels, _ = fit_volume(raw, raw, raw, 0.1, 5)
    assert labels[depth // 2, 16, 16] > 0
    np.testing.assert_array_equal(labels, labels[::-1])


def test_equal_strength_spot_ids_remain_stable_across_z_order() -> None:
    z, y, x = np.ogrid[:10, :48, :48]

    def peak(z0, xy):
        return np.exp(-((z - z0) ** 2 + (y - xy) ** 2 + (x - xy) ** 2) / 3)

    raw = (0.07 + 0.8 * (peak(3, 12) + peak(6, 30))).astype(np.float32)
    first, _ = fit_volume(raw, raw, raw, 0.1, 5)
    flip = raw[::-1]
    second, _ = fit_volume(flip, flip, flip, 0.1, 5)
    assert len(np.unique(first)) == 3
    np.testing.assert_array_equal(first, second[::-1])


@pytest.mark.parametrize("reverse", [False, True])
def test_ring_motion_tracks_distance_from_focus_in_either_direction(reverse) -> None:
    z, y, x = np.ogrid[:11, :64, :64]
    radius = np.hypot(y - 32, x - 32)
    raw = np.exp(-0.5 * ((radius - (4 + z)) / 0.6) ** 2)
    parent = np.array([2, 32, 32])
    candidate = np.array([6, 32, 42])
    if reverse:
        raw = raw[::-1]
        parent[0], candidate[0] = 8, 4
    ring = RingMeasurements(raw, 0.002, 20)
    assert ring.following_ring(parent, candidate, 1.0, 0.2)
    assert ring.expands_between(parent, candidate[0], 1.0)


def test_rmp_3d_retains_independent_spot_near_moving_ring() -> None:
    rng = np.random.default_rng(2026)
    z, y, x = grid = np.ogrid[:21, :64, :64]
    first, second, third = (8, 27, 26), (10, 31, 35), (10, 42, 18)

    def peak(center, widths):
        return np.exp(
            -0.5 * sum(((g - c) / w) ** 2 for g, c, w in zip(grid, center, widths))
        )

    radius = np.hypot(y - 27, x - 26)
    ring = 0.15 * np.exp(-0.5 * ((radius - (4 + 1.2 * np.abs(z - 8))) / 0.85) ** 2)
    ring *= np.exp(-0.5 * ((z - 8) / 4.5) ** 2)
    ring *= 1 + 0.14 * np.sin(3 * np.arctan2(y - 27, x - 26))
    raw = np.clip(
        0.07
        + 0.0004 * x
        + 0.0003 * y
        + 0.8 * peak(first, (1.4, 1.25, 1.25))
        + ring
        + 0.16 * peak(second, (1.3, 1.2, 1.2))
        + 0.14 * peak(third, (1.3, 1.2, 1.2))
        + rng.normal(0, 0.002, (21, 64, 64)),
        0,
        1,
    ).astype(np.float32)
    ref = ndi.gaussian_filter(raw, 0.45)
    proposals = np.clip((ref - ndi.gaussian_filter(ref, (2, 3, 3))) * 10, 0, 1)
    mask, _ = fit_volume(raw, ref, proposals, 0.1, 5)
    reverse, _ = fit_volume(raw[::-1], ref[::-1], proposals[::-1], 0.1, 5)
    np.testing.assert_array_equal(mask, reverse[::-1])
    assert len({int(mask[q]) for q in (first, second, third)}) == 3
    assert all(mask[q] > 0 for q in (first, second, third))
    assert len(np.unique(mask)) == 4


def test_rmp_retains_compact_saturated_core_but_not_saturated_tissue() -> None:
    z, y, x = np.ogrid[:25, :48, :48]
    core = np.clip(
        0.08
        + 2.5
        * np.exp(
            -0.5
            * (((z - 11) / 2.6) ** 2 + ((y - 16) / 2.7) ** 2 + ((x - 16) / 2.7) ** 2)
        ),
        0,
        1,
    ).astype(np.float32)
    widths = np.array([1.6, 1.4, 1.4])
    seeds = np.array([(9, 16, 16), (14, 16, 16)])
    response = (core > 0.12).astype(np.float32)
    mask = assemble_instances(
        core, ndi.gaussian_filter(core, 0.55), response, 0.1, widths, 0.002, seeds, []
    )
    assert mask[9, 16, 16] == mask[14, 16, 16] > 0
    assert len(np.unique(mask)) == 2
    broad = np.zeros_like(core)
    broad[6:15, 4:30, 4:30] = 1.0
    assert not assemble_instances(
        broad, broad, broad, 0.1, widths, 0.002, np.array([(10, 16, 16)]), []
    ).any()


def test_blank_plane_preserves_finite_signal_and_spot(monkeypatch) -> None:
    """Only replace the Torch morphology. Use real wavelets and the full fit."""
    z, y, x = np.ogrid[:9, :64, :64]
    image = 0.06 + 0.8 * np.exp(
        -0.5 * (((z - 3) / 1.2) ** 2 + ((y - 28) / 1.3) ** 2 + ((x - 28) / 1.3) ** 2)
    )
    image += np.random.default_rng(1).normal(0, 0.002, image.shape)
    image[-1] = 0
    image[0, 0, :3] = [np.nan, np.inf, -np.inf]

    def top_hat(plane, *_args, **_kwargs):
        assert np.isfinite(plane).all()
        return np.maximum(0, plane - ndi.gaussian_filter(plane, 3))

    monkeypatch.setattr(model, "_dask_available", lambda: False)
    monkeypatch.setattr(model, "_compute_top_hat_nd", top_hat)
    mask = model.RMPDetector().run(layer=SimpleNamespace(data=image))["mask"]
    assert mask[3, 28, 28] > 0
    assert not mask[-1].any()


def test_wavelet_fallback_is_local(monkeypatch) -> None:
    plane = np.arange(25, dtype=np.float32).reshape(5, 5)
    filtered = plane / 2
    filtered[2, 3] = np.nan
    monkeypatch.setattr(
        model, "wavelet_denoise_input", lambda *args, **kwargs: filtered
    )
    result = model._denoise_plane(plane)
    assert result[2, 3] == plane[2, 3]
    assert result[3, 2] == filtered[3, 2]


def test_oversized_tile_overlap_uses_whole_plane(monkeypatch) -> None:
    image = np.arange(64**2, dtype=np.float32).reshape(1, 64, 64)
    called = []

    def top_hat(plane, config, *, use_tiled, use_distributed):
        assert config.extraction_se_length == 257
        assert not use_tiled and not use_distributed
        called.append(plane.shape)
        return np.zeros_like(plane)

    monkeypatch.setattr(model, "_dask_available", lambda: True)
    monkeypatch.setattr(model, "_compute_top_hat_nd", top_hat)
    mask = model.RMPDetector().run(
        layer=SimpleNamespace(data=image), settings={"extraction_kernel_length": 257}
    )["mask"]
    assert called == [(64, 64)]
    assert mask.shape == image.shape


def test_auto_ignores_manual_one(monkeypatch) -> None:
    data = np.linspace(0, 1, 64, dtype=np.float32).reshape(8, 8)
    monkeypatch.setattr(postprocess, "_normalize_top_hat_unit", lambda array: array)
    response, threshold = postprocess._candidate_response(
        data, RMPSettings(manual_threshold=1.0, auto_threshold=True)
    )
    assert 0 < threshold < 1
    np.testing.assert_array_equal(response, data)
