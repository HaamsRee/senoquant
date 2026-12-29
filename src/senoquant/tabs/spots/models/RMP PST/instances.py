"""Measured 3D core support and axial identities for RMP PST."""

from dataclasses import dataclass

import numpy as np
from scipy import ndimage as ndi
from scipy.spatial import cKDTree

from senoquant.tabs.spots.models.rmp.compact3d import _filter_terminal_onsets

from .axial import reconcile_continuous_cores


@dataclass
class Core:
    center: np.ndarray
    sigma: np.ndarray
    amplitude: float


@dataclass
class ClippedCore:
    first: int
    last: int
    owner: int
    center: np.ndarray
    roi: tuple
    support: np.ndarray


def _perimeter(reference, center, radii):
    angles = np.arange(16) * (2 * np.pi / 16)
    offsets = np.array([np.sin(angles), np.cos(angles)]) * radii[:, None]
    xy = center[1:, None] + offsets
    return ndi.map_coordinates(reference[center[0]], xy, order=1, mode="nearest")


def _compact_footprint(reference, center, lower, roi, support, background, widths):
    # Use thresholded intensity to tell which planes support the central core,
    # not to draw their contours: clipped pixels and diffraction ripples can
    # otherwise turn one measured core into a large, jagged mask.
    local_y, local_x = center[1:] - lower[1:]
    valid = support[:, local_y, local_x]
    z, y, x = roi
    values = np.maximum(reference[z, center[1], center[2]] - background, 0.)
    scale = np.clip(values / max(float(values.max()), 1e-6), .55, 1.)
    yy, xx = np.ogrid[y, x]
    lateral = ((yy - center[1]) / widths[1])**2 + ((xx - center[2]) / widths[2])**2
    return valid[:, None, None] & (lateral[None] <= 1.5**2 * scale[:, None, None])


def _clipped_cores(raw, reference, response, threshold, widths, cores, owners):
    """Recover measured clipped lobes rather than fitting a Gaussian to a plateau."""
    clipped, count = ndi.label(raw >= .995)
    if not count:
        return []
    extents = ndi.find_objects(clipped)
    seen = set()
    footprints = []
    axis_limit = 1.5
    shape = np.asarray(raw.shape)
    for identity, bounds in enumerate(extents, 1):
        if bounds is None or identity in seen:
            continue
        lo = np.array([s.start for s in bounds])
        hi = np.array([s.stop for s in bounds])
        # Saturated tissue or blank borders can occupy a large contiguous area.
        # They are not point sources, even though many pixels clip together.
        if (len(raw) > 1 and hi[0] - lo[0] < 2) or np.any((hi - lo)[1:] > 10 * widths[1:]):
            continue
        points = np.argwhere(clipped[bounds] == identity) + lo
        if len(points) < 4:
            continue
        center = points[np.argmin(np.sum((points - np.median(points, axis=0)) ** 2, axis=1))]
        padding = np.ceil(widths * [2.5, 2., 2.]).astype(int)
        lower = np.maximum(lo - padding, 0)
        upper = np.minimum(hi + padding, shape)
        roi = tuple(slice(a, b) for a, b in zip(lower, upper))
        flanks = _perimeter(reference, center, np.maximum(2.5 * widths[1:], (hi-lo)[1:]))
        background = float(np.median(flanks))
        if background > .70:
            continue
        # A physical connected half-height core preserves clipped silhouettes
        # and joins plateaus across shallow dips without following dim rings.
        support, _ = ndi.label(raw[roi] >= .5 * (1. + background))
        component = support[tuple(center - lower)]
        support = support == component
        if len(raw) == 1 and np.any(ndi.binary_fill_holes(support[0]) & ~support[0]):
            continue
        local_clipped = clipped[roi]
        candidates = np.unique(local_clipped[support])
        aligned = [identity]
        for candidate in candidates:
            if not candidate or candidate == identity:
                continue
            peak = np.median(np.argwhere(local_clipped == candidate), axis=0) + lower
            if np.linalg.norm(peak[1:] - center[1:]) <= axis_limit:
                aligned.append(candidate)
        # If neighboring bright lobes touch at half height, partition their
        # shared pixels by distance to their measured clipped plateaus.
        own = np.isin(local_clipped, aligned)
        foreign = (local_clipped > 0) & ~own & support
        if foreign.any():
            support &= (ndi.distance_transform_edt(~own, sampling=1./widths)
                        <= ndi.distance_transform_edt(~foreign, sampling=1./widths))
        sections, _ = ndi.label(support)
        support = sections == sections[tuple(center - lower)]
        planes = np.flatnonzero(support.any(axis=(1, 2)))
        first, last = lower[0] + planes[[0, -1]]
        if (len(raw) > 1 and first >= len(raw) - 2) or not np.any(response[roi][support] > threshold):
            continue
        seen.update(np.unique(local_clipped[support & own]).tolist())
        # Only fuse existing fitted centers on the same measured core;
        # a neighboring faint point beyond the core stays independent.
        matches = []
        for i, core in enumerate(cores):
            at = core.center - lower
            if (np.all((at >= 0) & (core.center < upper)) and support[tuple(at)]
                    and np.linalg.norm(core.center[1:] - center[1:]) <= axis_limit):
                matches.append(i)
        if matches:
            owner = owners[matches[0]]
            for i in matches:
                owners[i] = owner
        else:
            owner = len(cores)
            cores.append(Core(center, widths, 1. - background))
            owners.append(owner)
        compact = _compact_footprint(reference, center, lower, roi, support, background, widths)
        footprints.append(ClippedCore(first, last, owner, center, roi, compact))
    return footprints


def _attach_refocus(reference, seeds, widths, noise, cores, owners, tracks):
    """Show a compact on-axis reappearance only under the earlier spot's ID."""
    if not tracks:
        return
    tree = cKDTree(seeds[:, 1:])
    for track in tracks:
        primary = track.center
        candidates = []
        for i in tree.query_ball_point(primary[1:], max(1., .65 * min(widths[1:]))):
            point = seeds[i]
            z, y, x = point
            if not track.last < z <= track.last + 3.5 * widths[0] or z >= len(reference) - 2:
                continue
            radial = _perimeter(reference, point, 1.7 * widths[1:])
            amplitude = float(reference[z, y, x] - np.median(radial))
            if amplitude < max(6 * noise, .1 * (1. - np.median(radial))):
                continue
            drop = reference[z, y, x] - radial
            if drop.min() < .4 * drop.max():
                continue
            # The saddle to the earlier source must retain measured contrast.
            # This excludes an independent axial peak separated by background.
            profile = reference[track.last:z+1, y, x]
            if profile.min() < np.median(radial) + .5 * amplitude:
                continue
            # A fitted late core can be the same source too. Only link
            # centers matched on-axis and in this measured focus lobe.
            matching = [j for j, core in enumerate(cores)
                        if abs(core.center[0] - z) <= 1
                        and np.linalg.norm(core.center[1:] - point[1:]) <= 1]
            candidates.append((amplitude, point, matching))
        if candidates:
            amplitude, point, matching = max(candidates, key=lambda item: item[0])
            if matching:
                for j in matching:
                    if owners[j] == j and j != track.owner:
                        owners[j] = track.owner
            else:
                cores.append(Core(point, .85 * widths, amplitude))
                owners.append(track.owner)


def assemble_instances(raw, reference, response, threshold, widths, noise, seeds, cores, links=()):
    """Apply compact-core identity and terminal-onset rules after the optical fit."""
    owners = list(range(len(cores)))
    for child, parent in links:
        owners[child] = parent
    tracks = _clipped_cores(raw, reference, response, threshold, widths, cores, owners)
    _attach_refocus(reference, seeds, widths, noise, cores, owners, tracks)
    models = [
        (core.center, 1.5 * core.sigma, core.amplitude,
         float(np.median(_perimeter(reference, core.center, 1.7 * widths[1:]))))
        for core in cores
    ]
    initial = np.asarray(owners, dtype=int)
    for i in range(len(initial)):
        while initial[i] != initial[initial[i]]:
            initial[i] = initial[initial[i]]
    proposed = reconcile_continuous_cores(models, reference, initial.copy(),
                                          widths=widths, noise=noise)
    owners = initial.copy()
    # Preserve the legacy saddle test, but do not let a chain of small
    # offsets fuse independently fitted sources drifting sideways in Z.
    for group in np.unique(proposed):
        roots = np.unique(initial[proposed == group])
        tracks_in_group = []
        for root in roots:
            xy = cores[root].center[1:]
            for members in tracks_in_group:
                if all(np.linalg.norm(xy - cores[j].center[1:]) <= 1.5 for j in members):
                    members.append(root)
                    owners[initial == root] = members[0]
                    break
            else:
                tracks_in_group.append([root])
    labels = np.zeros(raw.shape, np.int32)
    # Reserve measured saturated support before rasterizing overlapping tails.
    for track in tracks:
        mask = labels[track.roi]
        mask[track.support & (mask == 0)] = owners[track.owner] + 1
    for i, core in enumerate(cores):
        if any(owners[i] == owners[track.owner]
               and track.first <= core.center[0] <= track.last
               and np.linalg.norm(core.center[1:] - track.center[1:]) <= 1.5
               for track in tracks):
            continue
        extent = np.ceil(1.5 * core.sigma).astype(int)
        lower = np.maximum(core.center - extent, 0)
        upper = np.minimum(core.center + extent + 1, raw.shape)
        roi = tuple(slice(a, b) for a, b in zip(lower, upper))
        grid = np.ogrid[roi]
        distance = sum(((g - q) / sigma)**2 for g, q, sigma in zip(grid, core.center, core.sigma))
        region = labels[roi]
        region[(distance <= 1.5**2) & (region == 0)] = owners[i] + 1
    if labels.shape[0] > 2:
        _filter_terminal_onsets(labels)
    return labels
