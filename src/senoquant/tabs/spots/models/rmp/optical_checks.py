"""Local checks for a measured expanding ring and a coaxial refocus."""

from __future__ import annotations

from collections.abc import Sequence
from functools import lru_cache
from typing import TYPE_CHECKING

import numpy as np
from scipy import ndimage as ndi
from scipy.signal import find_peaks
from scipy.spatial import cKDTree

from senoquant.tabs.spots.models.rmp.instances import Core

if TYPE_CHECKING:
    from senoquant.tabs.spots.models.rmp.fit import OpticalSource


class RingMeasurements:
    """Measure ring contrast around each candidate in adjacent Z planes."""

    def __init__(self, raw: np.ndarray, noise: float, radius: int) -> None:
        self.raw = raw
        self.noise = noise
        self.radius = radius
        self.angles = np.arange(64) * (2 * np.pi / 64)
        self.offsets = (
            np.array([np.sin(self.angles), np.cos(self.angles)])[:, None, :]
            * np.arange(radius + 1)[None, :, None]
        )

        self.sample = lru_cache(maxsize=512)(self._sample)

    def _sample(self, center: tuple[int, int], z: int) -> tuple[np.ndarray, np.ndarray]:
        xy = np.asarray(center)[:, None, None] + self.offsets
        valid = (
            (xy >= 0) & (xy <= np.asarray(self.raw.shape[1:])[:, None, None] - 1)
        ).all(0)
        values = ndi.map_coordinates(self.raw[z], xy, order=1)
        return values, valid

    def _profile(
        self, center: tuple[int, int], z: int, angular: np.ndarray
    ) -> dict[int, float]:
        samples, valid = self.sample(center, z)
        allowed = valid & angular
        rows = allowed.sum(axis=1) >= 24
        median = np.full(len(rows), -np.inf)
        median[rows] = np.nanmedian(
            np.where(allowed[rows], samples[rows], np.nan), axis=1
        )
        peaks, props = find_peaks(median, prominence=max(2 * self.noise, 0.004))
        result = {}
        for peak, prominence in zip(peaks, props["prominences"]):
            if not 2 <= peak <= self.radius - 2:
                continue
            observed = allowed[peak - 2] & allowed[peak] & allowed[peak + 2]
            if np.count_nonzero(observed) < 24:
                continue
            ridge = samples[peak, observed] - 0.5 * (
                samples[peak - 2, observed] + samples[peak + 2, observed]
            )
            coverage = np.mean(ridge > max(self.noise, 0.25 * prominence))
            if coverage >= 0.48:
                result[peak] = coverage
        return result

    def following_ring(
        self,
        parent: np.ndarray,
        candidate: np.ndarray,
        width: float,
        allowed_excess: float,
    ) -> bool:
        """Look for an expanding ring as Z moves away from the parent focus."""
        z = int(candidate[0])
        offset = candidate[1:] - parent[1:]
        center = tuple(parent[1:])
        if abs(z - parent[0]) < 2 or not 0 < z < len(self.raw) - 1:
            return False
        step = 1 if z > parent[0] else -1
        distance = np.linalg.norm(offset)
        angle = np.arctan2(*offset)
        difference = np.abs(np.angle(np.exp(1j * (self.angles - angle))))
        # The candidate sector does not contribute to evidence for its ring.
        angular = difference > np.arctan2(2 * width, distance)
        samples, valid = self.sample(center, z)
        radial = round(distance)
        visible = angular & valid[radial]
        if visible.sum() < 24:
            return False
        envelope = np.percentile(samples[radial, visible], 90)
        if self.raw[tuple(candidate)] > envelope + allowed_excess:
            return False
        middle = self._profile(center, z, angular)
        at_radius = [i for i in middle if abs(i - distance) <= max(1.6, 1.5 * width)]
        if not at_radius:
            return False
        after = self._profile(center, z + step, angular)
        before = self._profile(center, z - step, angular)
        for crest in at_radius:
            limit = max(3.0, 3 * width)
            outward = [i for i in after if 0 < i - crest <= limit]
            earlier = any(0 < crest - i <= limit for i in before)
            onset = middle[crest] >= 0.55 and any(
                i - crest >= 2 and after[i] >= 0.60 for i in outward
            )
            if outward and (earlier or onset):
                return True
        return False

    def expands_between(self, parent: np.ndarray, target_z: int, width: float) -> bool:
        center = tuple(parent[1:])
        angular = np.ones(len(self.angles), bool)
        step = 1 if target_z > parent[0] else -1
        for z in range(int(parent[0]) + 2 * step, int(target_z) + step, step):
            if not 0 <= z + step < len(self.raw):
                break
            first = self._profile(center, z, angular)
            if not first:
                continue
            second = self._profile(center, z + step, angular)
            if any(0 < b - a <= max(3.0, 3 * width) for a in first for b in second):
                return True
        return False


def _poor_local_support(
    smooth: np.ndarray, center: np.ndarray, widths: np.ndarray, noise: float
) -> bool:
    z, y, x = center
    if not 0 < z < len(smooth) - 1:
        return False
    directions = np.arange(16) * (2 * np.pi / 16)
    xy = np.array([y, x])[:, None] + 1.5 * widths[1:, None] * np.array(
        [np.sin(directions), np.cos(directions)]
    )
    flank_contrast = []
    for zz in (z - 1, z, z + 1):
        sides = ndi.map_coordinates(smooth[zz], xy, order=1, mode="nearest")
        drop = smooth[zz, y, x] - sides
        flank_contrast.append(float(drop.min()))
        if zz == z and drop.min() > max(2 * noise, 0.22 * drop.max()):
            return False
    # A real PSF can be asymmetric, but an expanding ridge becomes open
    # on a different side in each measured axial flank.
    return max(flank_contrast[0], flank_contrast[2]) < -0.5 * noise


def review_optical_fits(
    raw: np.ndarray,
    smooth: np.ndarray,
    widths: np.ndarray,
    noise: float,
    diameter: int,
    cores: list[Core],
    sources: Sequence[OpticalSource] = (),
) -> tuple[list[Core], list[tuple[int, int]]]:
    """Check overlapping compact fits against observed optical behavior."""
    if not cores:
        return [], []
    ring = RingMeasurements(raw, noise, int(np.clip(5 * diameter, 20, 45)))
    xy = np.array([core.center[1:] for core in cores])
    tree = cKDTree(xy)
    bright = np.array([raw[tuple(core.center)] for core in cores])
    width = float(np.mean(widths[1:]))
    # A clipped point can supply optical context even if its central fit was
    # omitted. It is not added as a counted spot by the ring review.
    clipped_sources = [
        source.center for source in sources if raw[tuple(source.center)] >= 0.995
    ]
    clipped_tree = (
        cKDTree([center[1:] for center in clipped_sources]) if clipped_sources else None
    )
    remove = set()
    links = []
    for i, core in enumerate(cores):
        center = core.center
        neighbors = tree.query_ball_point(center[1:], ring.radius - 2)
        weak_shape = _poor_local_support(smooth, center, widths, noise)
        if weak_shape and clipped_tree is not None:
            for j in clipped_tree.query_ball_point(center[1:], ring.radius - 2):
                parent_center = clipped_sources[j]
                distance = np.linalg.norm(center[1:] - parent_center[1:])
                if (
                    distance >= 6 * width
                    and 3 <= abs(center[0] - parent_center[0]) <= 14
                    and ring.following_ring(parent_center, center, width, 2 * noise)
                ):
                    remove.add(i)
                    break
            if i in remove:
                continue
        for j in sorted(neighbors, key=lambda j: -cores[j].amplitude):
            parent = cores[j]
            dz = abs(center[0] - parent.center[0])
            offset = center[1:] - parent.center[1:]
            distance = np.linalg.norm(offset)
            if (
                j == i
                or not 2 <= dz <= 14
                or bright[j] < 0.55
                or parent.amplitude < 3.5 * core.amplitude
            ):
                continue
            if (
                2.0 * width <= distance
                and weak_shape
                and ring.following_ring(
                    parent.center, center, width, max(3 * noise, 0.5 * core.amplitude)
                )
            ):
                remove.add(i)
                break
            if (
                distance <= 1.25
                and dz <= 3.5 * widths[0]
                and core.amplitude < 0.3 * parent.amplitude
            ):
                path = np.linspace(parent.center, center, int(dz) + 1).T
                levels = ndi.map_coordinates(smooth, path, order=1)
                theta = np.arange(16) * (2 * np.pi / 16)
                offsets = (
                    3 * widths[1:, None] * np.array([np.sin(theta), np.cos(theta)])
                )
                local = [
                    np.median(
                        ndi.map_coordinates(
                            smooth[int(z)], np.array([y, x])[:, None] + offsets, order=1
                        )
                    )
                    for z, y, x in path.T
                ]
                contrast = levels - local
                if (
                    contrast[-1] > 5 * noise
                    and contrast.min() > max(3 * noise, 0.10 * contrast[-1])
                    and levels[-1] - levels.min() <= 0.65 * contrast[-1]
                    and ring.expands_between(parent.center, center[0], width)
                ):
                    links.append((i, j))
                    break
    keep = [i for i in range(len(cores)) if i not in remove]
    remap = {old: new for new, old in enumerate(keep)}
    ring.sample.cache_clear()
    return [cores[i] for i in keep], [
        (remap[i], remap[j]) for i, j in links if i in remap and j in remap
    ]
