"""Estimate image noise, local maxima, and empirical spot widths for RMP."""

from __future__ import annotations

import numpy as np
from scipy import ndimage as ndi
from skimage.morphology import local_maxima


def _noise_sigma(reference: np.ndarray) -> float:
    """Estimate noise from the median absolute deviation of adjacent X differences."""
    # Use the same XY sample in each plane, including when Z is reversed.
    diff = np.diff(reference, axis=-1)
    stride = max(1, diff.size // 500000)
    sample = diff.reshape(len(reference), -1)[:, ::stride]
    sample = sample[np.isfinite(sample)]
    if not sample.size:
        return np.finfo(np.float32).eps
    med = np.median(sample)
    return max(
        float(1.4826 * np.median(np.abs(sample - med)) / np.sqrt(2)),
        np.finfo(np.float32).eps,
    )


def _plateau_seeds(response: np.ndarray, foreground: np.ndarray) -> np.ndarray:
    """Return the voxel nearest each eligible local maximum plateau centroid."""
    maxima = local_maxima(response, connectivity=response.ndim, allow_borders=True)
    plateaus, _ = ndi.label(
        maxima & foreground, structure=np.ones((3,) * response.ndim, bool)
    )
    points = []
    for label, roi in enumerate(ndi.find_objects(plateaus), 1):
        if roi is None:
            continue
        coords = np.argwhere(plateaus[roi] == label)
        # A flat top gets exactly one seed, nearest its centroid.
        distance = np.sum((coords - coords.mean(axis=0)) ** 2, axis=1)
        closest = coords[distance == distance.min()] + [s.start for s in roi]
        if response.ndim == 3 and len(closest) > 1:
            # A plateau straddling a margin should select the interior
            # plane regardless of which end of the stack was acquired first.
            z = closest[:, 0]
            points.append(closest[np.argmax(np.minimum(z, len(response) - 1 - z))])
        else:
            points.append(closest[0])
    return np.asarray(points, dtype=int).reshape(-1, response.ndim)


def _spot_widths(signal: np.ndarray, coords: np.ndarray) -> np.ndarray:
    """Robust half-height widths of compact bright peaks, in voxel units."""
    if not len(coords):
        return np.ones(signal.ndim)
    strength = signal[tuple(coords.T)]
    order = np.argsort(strength)[::-1][:256]
    estimates = []
    for index in order:
        point = coords[index]
        peak = float(strength[index])
        if peak <= 0:
            continue
        widths = []
        for axis in range(signal.ndim):
            distances = []
            for direction in (-1, 1):
                previous = peak
                for step in range(1, 7):
                    q = point.copy()
                    q[axis] += direction * step
                    if q[axis] < 0 or q[axis] >= signal.shape[axis]:
                        break
                    value = float(signal[tuple(q)])
                    if value <= peak * 0.5:
                        crossing = (
                            step
                            - 1
                            + (previous - peak * 0.5) / max(previous - value, 1e-12)
                        )
                        distances.append(crossing)
                        break
                    previous = value
            if len(distances) != 2:
                break
            widths.append(np.mean(distances) / np.sqrt(2 * np.log(2)))
        if len(widths) == signal.ndim:
            estimates.append(widths)
    if not estimates:
        return np.ones(signal.ndim)
    return np.clip(np.median(estimates, axis=0), 0.6, 2.5)
