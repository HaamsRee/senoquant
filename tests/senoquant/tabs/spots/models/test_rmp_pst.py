from types import SimpleNamespace
import sys

import numpy as np
from scipy import ndimage as ndi

from senoquant.tabs.spots.backend import SpotsBackend


def _detector():
    backend = SpotsBackend()
    assert {"rmp", "RMP PST"} <= set(backend.list_detector_names())
    return backend.get_detector("RMP PST")


def test_pst_2d_distinguishes_nearby_core_from_ring():
    y, x = np.ogrid[:96, :96]
    radius = np.hypot(y - 32, x - 32)

    def peak(cy, cx, sigma):
        return np.exp(-((y - cy)**2 + (x - cx)**2) / (2 * sigma**2))

    ring = .2 * np.exp(-.5 * ((radius - 7) / .9)**2)
    image = .05 + .95 * peak(32, 32, 1.45) + .40 * peak(34, 40, 1.15) + ring
    detector = _detector()
    labels = detector.run(layer=SimpleNamespace(data=image))["mask"]
    assert labels.shape == image.shape
    assert labels[32, 32] and labels[34, 40] and labels[32, 32] != labels[34, 40]
    assert len(np.unique(labels)) == 3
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
