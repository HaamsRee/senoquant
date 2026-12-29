from types import SimpleNamespace
import sys

import numpy as np
from scipy import ndimage as ndi

from senoquant.tabs.spots.backend import SpotsBackend


def _detector():
    backend = SpotsBackend()
    assert {"rmp", "RMP PST"} <= set(backend.list_detector_names())
    return backend.get_detector("RMP PST")


def test_pst_2d_distinguishes_nearby_core_from_ring(monkeypatch):
    y, x = np.ogrid[:96, :96]
    radius = np.hypot(y - 32, x - 32)

    def peak(cy, cx, sigma):
        return np.exp(-((y - cy)**2 + (x - cx)**2) / (2 * sigma**2))

    ring = .2 * np.exp(-.5 * ((radius - 7) / .9)**2)
    ring *= 1 + .12 * np.cos(3 * np.arctan2(y - 32, x - 32))
    image = np.clip(.05 + 1.60 * peak(32, 32, 1.45) + .4 * peak(34, 40, 1.15)
                    + .25 * peak(61, 58, 1.05) + ring, 0, 1).astype(np.float32)
    detector = _detector()
    module = sys.modules[type(detector).__module__]
    # Use candidates that include the ring, without the fixture's torch stub.
    monkeypatch.setattr(module, "_dask_available", lambda: False)
    monkeypatch.setattr(module, "wavelet_denoise_input", lambda array, **kwargs: array)
    monkeypatch.setattr(module, "_compute_top_hat_nd",
                        lambda array, *_args, **_kwargs:
                        np.clip((array - ndi.gaussian_filter(array, (0, 3, 3))) * 10, 0, 1))
    monkeypatch.setattr(module, "_normalize_top_hat_unit", lambda array: array)
    labels = detector.run(layer=SimpleNamespace(data=image))["mask"]
    assert labels.shape == image.shape
    assert labels[32, 32] and labels[34, 40] and labels[32, 32] != labels[34, 40]
    assert labels[61, 58] and len(np.unique(labels)) == 4
    assert not detector.run(layer=SimpleNamespace(data=image),
                            settings={"manual_threshold": 1})["mask"].any()


def test_pst_3d_keeps_axial_identity_and_excludes_late_onset():
    detector = _detector()
    fit = sys.modules[type(detector).__module__].fit_volume
    z, y, x = np.ogrid[:17, :64, :64]

    def peak(cz, cy, cx):
        return np.exp(-.5 * (((z - cz) / 1.2)**2 + ((y - cy) / 1.25)**2 + ((x - cx) / 1.25)**2))

    raw = (.03 + .8 * peak(6, 17, 17) + .35 * peak(15, 45, 45)).astype(np.float32)
    ref = ndi.gaussian_filter(raw, .45)
    response = np.clip((ref - ndi.gaussian_filter(ref, (2, 3, 3))) * 10, 0, 1)
    labels, _ = fit(raw, ref, response, .1, 5)
    assert labels.shape == raw.shape
    assert labels[5, 17, 17] == labels[6, 17, 17] == labels[7, 17, 17] > 0
    assert not labels[:, 40:50, 40:50].any()


def test_pst_high_setting_ranks_uncapped_responses(monkeypatch):
    detector = _detector()
    module = sys.modules[type(detector).__module__]
    data = np.linspace(0, 1, 81, dtype=np.float32).reshape(1, 9, 9)
    monkeypatch.setattr(module, "_normalize_image", lambda image: image)
    monkeypatch.setattr(module, "_dask_available", lambda: False)
    monkeypatch.setattr(module, "wavelet_denoise_input", lambda image, **kwargs: image)
    monkeypatch.setattr(module, "_compute_top_hat_nd", lambda image, *_args, **_kwargs: image)
    monkeypatch.setattr(module, "_normalize_top_hat_unit", lambda image: np.minimum(image * 4, 1))
    monkeypatch.setattr(module, "fit_volume",
                        lambda raw, ref, response, threshold, diameter, **kwargs:
                        ((response > threshold).astype(np.int32), []))
    counts = [np.count_nonzero(detector.run(layer=SimpleNamespace(data=data),
                                            settings={"manual_threshold": value})["mask"])
              for value in (0., .1, .5, .95, .999, 1.)]
    assert all(earlier > later for earlier, later in zip(counts, counts[1:]))
    assert counts[-1] == 0


def test_pst_3d_retains_independent_spot_near_moving_ring():
    detector = _detector()
    fit = sys.modules[type(detector).__module__].fit_volume
    rng = np.random.default_rng(2026)
    z, y, x = grid = np.ogrid[:21, :64, :64]
    first, second, third = (8, 27, 26), (10, 31, 35), (10, 42, 18)

    def peak(center, widths):
        return np.exp(-.5 * sum(((g - c) / w)**2 for g, c, w in zip(grid, center, widths)))

    radius = np.hypot(y - 27, x - 26)
    ring = .15 * np.exp(-.5 * ((radius - (4 + 1.2 * np.abs(z - 8))) / .85)**2)
    ring *= np.exp(-.5 * ((z - 8) / 4.5)**2)
    ring *= 1 + .14 * np.sin(3 * np.arctan2(y - 27, x - 26))
    raw = np.clip(.07 + .0004*x + .0003*y + .8*peak(first, (1.4, 1.25, 1.25))
                  + ring + .16*peak(second, (1.3, 1.2, 1.2))
                  + .14*peak(third, (1.3, 1.2, 1.2))
                  + rng.normal(0, .002, (21, 64, 64)), 0, 1).astype(np.float32)
    ref = ndi.gaussian_filter(raw, .45)
    proposals = np.clip((ref - ndi.gaussian_filter(ref, (2, 3, 3))) * 10, 0, 1)
    mask, _ = fit(raw, ref, proposals, .1, 5)
    assert len({int(mask[q]) for q in (first, second, third)}) == 3
    assert all(mask[q] > 0 for q in (first, second, third))
    assert len(np.unique(mask)) == 4


def test_pst_retains_compact_saturated_core_but_not_saturated_tissue():
    detector = _detector()
    fit_module = sys.modules[
        type(detector).__module__.rsplit(".", 1)[0] + ".fit"
    ]
    z, y, x = np.ogrid[:25, :48, :48]
    core = np.clip(.08 + 2.5 * np.exp(-.5 * (((z - 11) / 2.6)**2
                  + ((y - 16) / 2.7)**2 + ((x - 16) / 2.7)**2)), 0, 1).astype(np.float32)
    widths = np.array([1.6, 1.4, 1.4])
    seeds = np.array([(9, 16, 16), (14, 16, 16)])
    response = (core > .12).astype(np.float32)
    mask = fit_module.assemble_instances(core, ndi.gaussian_filter(core, .55),
                                         response, .1, widths, .002, seeds, [])
    assert mask[9, 16, 16] == mask[14, 16, 16] > 0
    assert len(np.unique(mask)) == 2
    broad = np.zeros_like(core)
    broad[6:15, 4:30, 4:30] = 1.
    assert not fit_module.assemble_instances(broad, broad, broad, .1, widths,
                                             .002, np.array([(10, 16, 16)]), []).any()
