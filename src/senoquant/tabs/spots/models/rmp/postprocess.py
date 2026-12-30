"""Select RMP candidates and fit compact sources on the native image grid."""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
from skimage.filters import threshold_otsu

from senoquant.tabs.spots.models.rmp.config import RMPSettings
from senoquant.tabs.spots.models.rmp.fit import fit_volume
from senoquant.tabs.spots.models.rmp.normalization import _normalize_top_hat_unit


def _candidate_response(
    top_hat: np.ndarray, config: RMPSettings
) -> tuple[np.ndarray, float]:
    """Choose one cutoff at UI precision on the same response in both modes."""
    response = _normalize_top_hat_unit(top_hat)
    value = (
        threshold_otsu(response) if config.auto_threshold else config.manual_threshold
    )
    return response, round(float(value), 2)


def _postprocess_top_hat(
    top_hat: np.ndarray,
    config: RMPSettings,
    *,
    raw_image: np.ndarray,
    reference_image: np.ndarray,
    report: Callable[[int], None] | None = None,
) -> tuple[np.ndarray, float]:
    """Return fitted labels and the exact candidate threshold used in the fit."""
    if raw_image.shape != top_hat.shape or reference_image.shape != top_hat.shape:
        raise ValueError("Raw and reference images must match the top-hat shape.")
    response, threshold = _candidate_response(top_hat, config)
    if report is not None:
        report(45)

    is_plane = top_hat.ndim == 2
    if is_plane:
        raw_image = raw_image[None]
        reference_image = reference_image[None]
        response = response[None]
    labels, _ = fit_volume(
        raw_image,
        reference_image,
        response,
        threshold,
        config.extraction_se_length,
        report=report,
    )
    return (labels[0] if is_plane else labels), threshold
