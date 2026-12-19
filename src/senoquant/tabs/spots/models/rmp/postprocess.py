"""Postprocessing helpers for RMP top-hat outputs."""

from __future__ import annotations

import time

import numpy as np
from skimage.filters import threshold_otsu

from .anisotropy import _spot_call_with_anisotropy_correction
from .config import RMPSettings
from . import config as constants
from .core_spots import CoreSettings, segment_cores
from .normalization import _clamp_threshold, _normalize_top_hat_unit


def _postprocess_top_hat(
    top_hat: np.ndarray,
    config: RMPSettings,
    *,
    reference_image: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Apply normalization, thresholding, marker extraction, and watershed."""
    t0 = time.perf_counter()
    top_hat_normalized = _normalize_top_hat_unit(top_hat)
    t_normalize = time.perf_counter() - t0
    reference = (
        np.asarray(reference_image, dtype=np.float32)
        if reference_image is not None
        else top_hat_normalized
    )
    if reference.shape != top_hat_normalized.shape:
        raise ValueError("Reference image shape must match top-hat shape.")
    threshold = (
        _clamp_threshold(float(threshold_otsu(top_hat_normalized)))
        if config.auto_threshold
        else config.manual_threshold
    )
    t0 = time.perf_counter()
    if config.core_only and config.compact3d and reference.ndim == 3:
        from .compact3d import segment_compact3d
        labels, diagnostics = segment_compact3d(reference, top_hat_normalized, threshold)
        print(f"[RMP][compact3d] {diagnostics}", flush=True)
    elif config.core_only:
        core_settings = CoreSettings(
            smooth_sigma=constants.CORE_SMOOTH_SIGMA,
            background_sigma=constants.CORE_BACKGROUND_SIGMA,
            seed_snr=constants.CORE_SEED_SNR,
            core_fraction=constants.CORE_FRACTION,
            boundary_snr=constants.CORE_BOUNDARY_SNR,
            growth_threshold_fraction=constants.CORE_GROWTH_THRESHOLD_FRACTION,
            extent_sigma=constants.CORE_EXTENT_SIGMA,
            min_xy_curvature_ratio=constants.CORE_MIN_XY_CURVATURE_RATIO,
            valley_fraction=constants.CORE_VALLEY_FRACTION,
            lateral_valley_fraction=constants.CORE_LATERAL_VALLEY_FRACTION,
            axial_search_sigma=constants.CORE_AXIAL_SEARCH_SIGMA,
            lateral_search_sigma=constants.CORE_LATERAL_SEARCH_SIGMA,
            halo_radius_sigma=constants.CORE_HALO_RADIUS_SIGMA,
            halo_parent_ratio=constants.CORE_HALO_PARENT_RATIO,
            halo_excess_ratio=constants.CORE_HALO_EXCESS_RATIO,
            halo_enabled=constants.CORE_HALO_ENABLED,
            halo_background_quantile=constants.CORE_HALO_BACKGROUND_QUANTILE,
            halo_support_fraction=constants.CORE_HALO_SUPPORT_FRACTION,
        )
        labels, diagnostics = segment_cores(
            top_hat_normalized, threshold, reference_image=reference,
            settings=core_settings, return_diagnostics=True,
        )
        print(f"[RMP][core] {diagnostics}", flush=True)
    else:
        labels = _spot_call_with_anisotropy_correction(
            top_hat_normalized, threshold, reference_image=reference,
        )
    t_call = time.perf_counter() - t0
    print(
        f"[RMP][postprocess-total] normalize_top_hat={t_normalize:.3f}s "
        f"spot_call={t_call:.3f}s",
        flush=True,
    )
    return labels, top_hat_normalized
