"""Associate axial refocus lobes using the measured signal between fits."""

from typing import NamedTuple

import numpy as np
from scipy import ndimage as ndi
from scipy.spatial import cKDTree


def edge_margin(depth: int) -> int:
    """Number of planes reserved for tails at each end of a stack."""
    return 2 if depth >= 5 else 0


def is_edge_plane(z: int, depth: int) -> bool:
    """Return whether a new identity is excluded at this Z position."""
    margin = edge_margin(depth)
    return z < margin or z >= depth - margin


class AxialLobe(NamedTuple):
    """A fitted source with a local background estimate in ZYX coordinates."""

    center: np.ndarray
    radius: np.ndarray
    amplitude: float
    background: float


def _has_rebound(profile: np.ndarray, threshold: float) -> bool:
    """Check for a rise and a deeper dip before the clipped endpoint."""
    steps = np.diff(profile)
    troughs = np.flatnonzero((steps[:-1] < 0) & (steps[1:] > 0)) + 1
    for index in troughs:
        tail = profile[index + 1 : -1]
        if (
            tail.size
            and tail.max() - profile[index] >= threshold
            and tail.min() < profile[index]
        ):
            return True
    return False


def _continuous_pair(
    first: AxialLobe,
    second: AxialLobe,
    reference: np.ndarray,
    widths: np.ndarray,
    noise: float,
) -> bool:
    """Keep independent axial peaks separate when the signal falls between them."""
    delta = np.abs(first.center - second.center)
    lateral_step = np.linalg.norm(delta[1:])
    if delta[0] <= lateral_step:
        return False

    # Allow half a voxel of localization uncertainty for integer centers.
    lateral = np.minimum(first.radius[1:], second.radius[1:])
    lateral = np.maximum(lateral, 1.5 * widths[1:]) + 0.5
    if np.sum((delta[1:] / lateral) ** 2) > 1:
        return False
    if delta[0] >= first.radius[0] + second.radius[0] + 2 * widths[0] + 0.5:
        return False

    count = max(5, int(np.linalg.norm(delta) * 4) + 1)
    samples = np.linspace(first.center, second.center, count).T
    values = ndi.map_coordinates(reference, samples, order=1, mode="nearest")
    start = max(float(values[0]) - first.background, 0.0)
    end = max(float(values[-1]) - second.background, 0.0)
    contrast = min(start, end)
    background = max(first.background, second.background)
    valley = float(values.min())

    # Near a censored endpoint, a tiny baseline mismatch is not a valley.
    uncertainty = 0.0
    if is_edge_plane(first.center[0], len(reference)) or is_edge_plane(
        second.center[0], len(reference)
    ):
        mismatch = 0.5 * abs(first.background - second.background)
        uncertainty = min(max(3 * noise, mismatch), 0.1 * contrast)
    if valley + uncertainty >= background + 0.5 * contrast:
        return True

    weak, strong = (
        (second, first)
        if (end, second.amplitude) <= (start, first.amplitude)
        else (first, second)
    )
    if contrast <= 0 or weak.amplitude >= 0.5 * strong.amplitude:
        return False

    # A narrow, weak refocus bump can sit on the same axial tail. Measure
    # its prominence against the saddle above the local background.
    prominence = min(values[0], values[-1]) - valley
    same_axis = lateral_step == 0
    axial_limit = widths[0]
    prominence_limit = 1 / 3
    if (
        lateral_step == 1
        and delta[0] <= 2.25 * widths[0]
        and max(start, end) >= 3 * contrast
    ):
        axial_limit *= 1.2
        prominence_limit = 0.625
    elif (
        same_axis
        and delta[0] <= 3 * widths[0]
        and weak.amplitude < strong.amplitude / 3
    ):
        prominence_limit = 0.6
    if (
        lateral_step <= 1.5
        and weak.radius[0] <= axial_limit
        and valley >= weak.background
        and prominence <= contrast * prominence_limit
    ):
        return True

    # A wider fit can surround the compact core on either side of focus.
    if (
        same_axis
        and delta[0] <= 2.25 * widths[0]
        and weak.radius[0] >= 2 * strong.radius[0]
        and valley >= background + 0.25 * contrast
        and prominence <= 0.5 * contrast
    ):
        return True

    # Require a measured oscillation before accepting a clipped boundary echo.
    if (
        edge_margin(len(reference)) > 0
        and weak.center[0] in (0, len(reference) - 1)
        and lateral_step <= 1
        and weak.amplitude < 0.3 * strong.amplitude
        and np.all(weak.radius[1:] >= strong.radius[1:])
        and valley >= background + 0.15 * contrast
    ):
        profile = values if weak is second else values[::-1]
        return _has_rebound(profile, max(3 * noise, 0.06 * contrast))
    return False


def reconcile_continuous_cores(
    models: list[AxialLobe],
    reference: np.ndarray,
    owners: np.ndarray,
    widths: np.ndarray,
    noise: float,
) -> np.ndarray:
    """Link near-coaxial lobes even if their fitted masks do not touch."""
    if not models:
        return owners
    widths = np.maximum(widths, 0.5)
    tree = cKDTree([model.center[1:] for model in models])

    def root(i: int) -> int:
        while owners[i] != i:
            owners[i] = owners[owners[i]]
            i = owners[i]
        return i

    for i, model in enumerate(models):
        search = max(max(model.radius[1:]), max(1.5 * widths[1:])) + 0.5
        for j in tree.query_ball_point(model.center[1:], search):
            if j <= i:
                continue
            if _continuous_pair(model, models[j], reference, widths, noise):
                owners[root(j)] = root(i)
    return np.array([root(i) for i in range(len(models))])
