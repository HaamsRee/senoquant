"""Detect compact spots using RMP proposals and a local optical fit."""

from __future__ import annotations

import sys
import threading
from pathlib import Path

import numpy as np
from tqdm import tqdm

from senoquant.tabs.spots.models.base import SenoQuantSpotDetector
from senoquant.tabs.spots.models.denoise import wavelet_denoise_input
from senoquant.tabs.spots.models.rmp.config import (
    RMP_TILE_CHUNK_SIZE,
    WAVELET_SIGMA,
    RMPSettings,
)
from senoquant.tabs.spots.models.rmp.normalization import (
    _clamp_threshold,
    _normalize_image,
)
from senoquant.tabs.spots.models.rmp.postprocess import _postprocess_top_hat
from senoquant.tabs.spots.models.rmp.shape_utils import _pad_xy_to_chunk_multiple
from senoquant.tabs.spots.models.rmp.top_hat import (
    _compute_top_hat_nd,
    _dask_available,
    _recommended_overlap,
)
from senoquant.utils import layer_data_asarray


def _denoise_plane(plane: np.ndarray) -> np.ndarray:
    """Keep empty planes finite before filtering across Z."""
    if plane.min() == plane.max():
        return plane
    filtered = wavelet_denoise_input(plane, enabled=True, sigma=WAVELET_SIGMA)
    # Automatic noise estimation can also fail on nonconstant sparse data
    # with zero wavelet detail coefficients.
    return np.where(np.isfinite(filtered), filtered, plane)


def _process_plane(
    plane: np.ndarray, config: RMPSettings
) -> tuple[np.ndarray, np.ndarray]:
    """Keep tile padding local to a single plane, including on large stacks."""
    reference = _denoise_plane(plane)
    if _dask_available():
        padded, crop = _pad_xy_to_chunk_multiple(
            reference, chunk_size=RMP_TILE_CHUNK_SIZE
        )
        # Dask cannot exchange an overlap wider than an entire array axis.
        if _recommended_overlap(config) <= min(padded.shape):
            tiled_response = _compute_top_hat_nd(
                padded, config, use_tiled=True, use_distributed=False
            )
            return reference, _denoise_plane(tiled_response[crop])
    response = _compute_top_hat_nd(
        reference, config, use_tiled=False, use_distributed=False
    )
    return reference, _denoise_plane(response)


def _finding_spots() -> tqdm:
    """Use napari progress only on its UI thread."""
    factory = tqdm
    if threading.current_thread() is threading.main_thread():
        factory = getattr(sys.modules.get("napari.utils"), "progress", tqdm)
    return factory(total=100, desc="Finding spots", unit="%", mininterval=0.5)


class RMPDetector(SenoQuantSpotDetector):
    """Return one integer label per optical source on the original pixel grid."""

    def __init__(self, models_root: Path | None = None) -> None:
        super().__init__("rmp", models_root=models_root)

    def run(self, **kwargs) -> dict:
        """Run a single-channel YX image or ZYX stack with the saved RMP settings."""
        layer = kwargs.get("layer")
        if layer is None:
            return {"mask": None, "points": None}
        if getattr(layer, "rgb", False):
            raise ValueError("RMP requires single-channel images.")
        data = layer_data_asarray(layer, squeeze=False)
        if data.ndim > 3:
            data = np.squeeze(data)
        if data.ndim not in (2, 3) or not data.size:
            raise ValueError("RMP expects a nonempty 2D image or 3D stack.")

        settings = kwargs.get("settings", {})
        defaults = RMPSettings()
        config = RMPSettings(
            extraction_se_length=int(
                settings.get("extraction_kernel_length", defaults.extraction_se_length)
            ),
            auto_threshold=bool(
                settings.get("auto_threshold", defaults.auto_threshold)
            ),
            manual_threshold=_clamp_threshold(
                float(settings.get("manual_threshold", defaults.manual_threshold))
            ),
        )
        if config.extraction_se_length < 3:
            raise ValueError("Spot diameter must be at least 3 pixels.")
        if not config.auto_threshold and config.manual_threshold == 1:
            return {"mask": np.zeros(data.shape, dtype=np.int32)}

        with _finding_spots() as bar:

            def report(percent: int) -> None:
                if percent > bar.n:
                    bar.update(percent - bar.n)

            raw = _normalize_image(
                np.nan_to_num(
                    np.asarray(data, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0
                )
            )
            report(3)
            if data.ndim == 2:
                reference, response = _process_plane(raw, config)
            else:
                reference = np.empty_like(raw)
                response = np.empty_like(raw)
                for z, plane in enumerate(raw):
                    reference[z], response[z] = _process_plane(plane, config)
                    report(3 + 39 * (z + 1) // len(raw))
            report(42)
            labels, threshold = _postprocess_top_hat(
                response,
                config,
                raw_image=raw,
                reference_image=reference,
                report=report,
            )
            report(100)
        if config.auto_threshold:
            return {"mask": labels, "auto_threshold_used": threshold}
        return {"mask": labels}
