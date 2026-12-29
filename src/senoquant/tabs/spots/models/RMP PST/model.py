"""RMP candidate generation followed by an independent optical fit."""

from functools import partial

import numpy as np
from skimage.filters import threshold_otsu

from senoquant.utils import layer_data_asarray

from senoquant.tabs.spots.models.base import SenoQuantSpotDetector
from senoquant.tabs.spots.models.denoise import wavelet_denoise_input
from senoquant.tabs.spots.models.progress import advance_progress, spot_progress, spot_progress_span
from senoquant.tabs.spots.models.rmp.config import RMPSettings, RMP_TILE_CHUNK_SIZE, WAVELET_SIGMA
from senoquant.tabs.spots.models.rmp.normalization import _clamp_threshold, _normalize_image, _normalize_top_hat_unit
from senoquant.tabs.spots.models.rmp.shape_utils import _pad_xy_to_chunk_multiple
from senoquant.tabs.spots.models.rmp.top_hat import _compute_top_hat_nd, _dask_available
from .fit import fit_volume


class RMPPSTDetector(SenoQuantSpotDetector):
    """Compare compact sources against a measured optical background."""

    def __init__(self, models_root=None):
        super().__init__("RMP PST", models_root=models_root)

    def run(self, **kwargs):
        layer = kwargs.get("layer")
        if layer is None:
            return {"mask": None}
        data = layer_data_asarray(layer, squeeze=False)
        if getattr(layer, "rgb", False) or data.ndim not in (2, 3):
            raise ValueError("RMP PST expects a single-channel YX image or ZYX stack.")
        settings = kwargs.get("settings", {})
        diameter = int(settings.get("extraction_kernel_length", 5))
        if diameter < 3:
            raise ValueError("Spot diameter must be at least 3 pixels.")
        threshold = _clamp_threshold(float(settings.get("manual_threshold", .1)))
        auto = bool(settings.get("auto_threshold", False))
        with spot_progress(total=100, desc="Finding spots", unit="%") as bar:
            # An XY image uses only the in-plane terms of the optical fit.
            is_plane = data.ndim == 2
            volume = data[None, ...] if is_plane else data
            mask = self._find_spots(volume, diameter, threshold, auto, bar)
            if is_plane:
                mask = mask[0]
            count = np.unique(mask[mask != 0]).size
            advance_progress(bar, 100)
        print(f"[RMP PST] {count} labeled sources", flush=True)
        return {"mask": mask}

    def _find_spots(self, data, diameter, threshold, auto, bar):
        if threshold == 1 and not auto:
            return np.zeros(data.shape, np.int32)

        raw = _normalize_image(np.nan_to_num(np.asarray(data, dtype=np.float32),
                                             nan=0., posinf=0., neginf=0.))
        if len(raw) == 1 and not raw.any():
            return np.zeros(raw.shape, np.int32)
        advance_progress(bar, 3)
        with spot_progress_span(bar, 13):
            denoised = wavelet_denoise_input(raw, enabled=True, sigma=WAVELET_SIGMA)
        tiled = _dask_available()
        padded, crop = (
            _pad_xy_to_chunk_multiple(denoised, chunk_size=RMP_TILE_CHUNK_SIZE)
            if tiled else (denoised, None)
        )
        config = RMPSettings(extraction_se_length=diameter, angle_spacing=5)
        with spot_progress_span(bar, 37):
            response = _compute_top_hat_nd(padded, config, use_tiled=tiled, use_distributed=False)
        if crop is not None:
            response = np.asarray(response[crop], dtype=np.float32)
        with spot_progress_span(bar, 42):
            response = wavelet_denoise_input(response, enabled=True, sigma=WAVELET_SIGMA)
        top_hat = response
        response = _normalize_top_hat_unit(top_hat)
        advance_progress(bar, 45)
        if auto:
            threshold = float(threshold_otsu(response))
        elif threshold > .1:
            # Robust normalization clips a whole range of strengths to 1.
            # Recover selectivity above the default from those uncapped values.
            clipped = top_hat[response == 1.]
            if clipped.size:
                fraction = (threshold - .1) / .9
                floor = fraction * float(np.quantile(clipped, fraction))
                response[top_hat <= floor] = 0.
        del top_hat
        mask, _ = fit_volume(raw, denoised, response, threshold, diameter,
                             report=partial(advance_progress, bar))
        return mask
