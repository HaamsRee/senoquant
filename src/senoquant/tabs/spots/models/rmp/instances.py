"""Measure saturated spot support and rasterize fitted RMP instances."""

from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np
from scipy import ndimage as ndi
from scipy.spatial import cKDTree

from senoquant.tabs.spots.models.rmp.axial import (
    AxialLobe,
    edge_margin,
    is_edge_plane,
    reconcile_continuous_cores,
)


@dataclass
class Core:
    """A compact fitted source in ZYX coordinates."""

    center: np.ndarray
    sigma: np.ndarray
    amplitude: float


@dataclass
class ClippedCore:
    """Measured support of a plateau and the fitted identity that owns it."""

    first: int
    last: int
    owner: int
    center: np.ndarray
    roi: tuple[slice, ...]
    support: np.ndarray


def _filter_edge_only_labels(labels: np.ndarray) -> None:
    """Retain both tails of any ID represented in the interior of the stack."""
    margin = edge_margin(len(labels))
    if labels.ndim != 3 or not margin:
        return
    interior = np.unique(labels[margin:-margin])
    for edge in (labels[:margin], labels[-margin:]):
        edge[~np.isin(edge, interior)] = 0


def _owner_root(owners: list[int], index: int) -> int:
    """Follow prior links before joining tracks from opposite directions."""
    while owners[index] != index:
        owners[index] = owners[owners[index]]
        index = owners[index]
    return index


def _perimeter(
    reference: np.ndarray, center: np.ndarray, radii: np.ndarray
) -> np.ndarray:
    angles = np.arange(16) * (2 * np.pi / 16)
    offsets = np.array([np.sin(angles), np.cos(angles)]) * radii[:, None]
    xy = center[1:, None] + offsets
    return ndi.map_coordinates(reference[center[0]], xy, order=1, mode="nearest")


def _compact_footprint(
    reference: np.ndarray,
    center: np.ndarray,
    lower: np.ndarray,
    roi: tuple[slice, ...],
    support: np.ndarray,
    background: float,
    widths: np.ndarray,
) -> np.ndarray:
    """Use the central intensity to scale each plane without tracing ripples."""
    local_y, local_x = center[1:] - lower[1:]
    valid = support[:, local_y, local_x]
    z, y, x = roi
    values = np.maximum(reference[z, center[1], center[2]] - background, 0.0)
    scale = np.clip(values / max(float(values.max()), 1e-6), 0.55, 1.0)
    yy, xx = np.ogrid[y, x]
    lateral = ((yy - center[1]) / widths[1]) ** 2 + ((xx - center[2]) / widths[2]) ** 2
    return valid[:, None, None] & (lateral[None] <= 1.5**2 * scale[:, None, None])


def _partition_plateaus(
    clipped: np.ndarray,
    identity: int,
    support: np.ndarray,
    center: np.ndarray,
    widths: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Partition touching half-height lobes by distance to clipped plateaus."""
    aligned = [identity]
    for candidate in np.unique(clipped[support]):
        if not candidate or candidate == identity:
            continue
        peak = np.median(np.argwhere(clipped == candidate), axis=0)
        if np.linalg.norm(peak[1:] - center[1:]) <= 1.5:
            aligned.append(candidate)

    own = np.isin(clipped, aligned)
    foreign = (clipped > 0) & ~own & support
    if foreign.any():
        support &= ndi.distance_transform_edt(
            ~own, sampling=1.0 / widths
        ) <= ndi.distance_transform_edt(~foreign, sampling=1.0 / widths)
    sections, _ = ndi.label(support)
    return sections == sections[tuple(center)], own


def _clipped_cores(
    raw: np.ndarray,
    reference: np.ndarray,
    response: np.ndarray,
    threshold: float,
    widths: np.ndarray,
    cores: list[Core],
    owners: list[int],
) -> list[ClippedCore]:
    """Recover compact plateaus that lack usable intensities for Gaussian fits."""
    clipped, count = ndi.label(raw >= 0.995)
    if not count:
        return []
    seen: set[int] = set()
    footprints = []
    margin = edge_margin(len(raw))
    shape = np.asarray(raw.shape)
    padding = np.ceil(widths * [2.5, 2.0, 2.0]).astype(int)
    # Visit separate plateaus in XY order so reversing Z preserves their IDs.
    regions = enumerate(ndi.find_objects(clipped), 1)
    for identity, bounds in sorted(
        regions, key=lambda item: (item[1][1].start, item[1][2].start)
    ):
        if identity in seen:
            continue
        lo = np.array([s.start for s in bounds])
        hi = np.array([s.stop for s in bounds])
        size = hi - lo
        # Exclude broad saturated tissue and isolated single-plane artifacts.
        if (len(raw) > 1 and size[0] < 2) or np.any(size[1:] > 10 * widths[1:]):
            continue
        points = np.argwhere(clipped[bounds] == identity) + lo
        if len(points) < 4:
            continue
        distance = np.sum((points - np.median(points, axis=0)) ** 2, axis=1)
        # Prefer an interior voxel if the plateau has two equally central
        # planes. Choosing the first unconditionally biases reversed stacks.
        nearest = points[distance == distance.min()]
        edge_distance = np.minimum(nearest[:, 0], len(raw) - 1 - nearest[:, 0])
        center = nearest[np.argmax(edge_distance)]
        lower = np.maximum(lo - padding, 0)
        upper = np.minimum(hi + padding, shape)
        roi = tuple(slice(a, b) for a, b in zip(lower, upper))
        flanks = _perimeter(reference, center, np.maximum(2.5 * widths[1:], size[1:]))
        background = float(np.median(flanks))
        if background > 0.70:
            continue

        # Connected half-height support can join plateaus across shallow dips.
        local_center = center - lower
        components, _ = ndi.label(raw[roi] >= 0.5 * (1.0 + background))
        support = components == components[tuple(local_center)]
        if len(raw) == 1 and np.any(ndi.binary_fill_holes(support[0]) & ~support[0]):
            continue
        local_clipped = clipped[roi]
        support, own = _partition_plateaus(
            local_clipped, identity, support, local_center, widths
        )
        if not np.any(response[roi][support] > threshold):
            continue
        compact = _compact_footprint(
            reference, center, lower, roi, support, background, widths
        )
        planes = lower[0] + np.flatnonzero(compact.any(axis=(1, 2)))
        if not np.any((planes >= margin) & (planes < len(raw) - margin)):
            continue
        first, last = planes[[0, -1]]
        seen.update(np.unique(local_clipped[support & own]).tolist())

        # Leave a neighboring faint point beyond the measured core independent.
        matches = []
        for i, core in enumerate(cores):
            at = core.center - lower
            if (
                np.all((at >= 0) & (core.center < upper))
                and support[tuple(at)]
                and np.linalg.norm(core.center[1:] - center[1:]) <= 1.5
            ):
                matches.append(i)
        if matches:
            owner = _owner_root(owners, matches[0])
            for i in matches:
                owners[_owner_root(owners, i)] = owner
        else:
            owner = len(cores)
            cores.append(Core(center, widths, 1.0 - background))
            owners.append(owner)
        footprints.append(ClippedCore(first, last, owner, center, roi, compact))
    return footprints


def _attach_refocus(
    reference: np.ndarray,
    seeds: np.ndarray,
    widths: np.ndarray,
    noise: float,
    cores: list[Core],
    owners: list[int],
    tracks: list[ClippedCore],
) -> None:
    """Associate the strongest supported refocus on each side of a plateau."""
    if not tracks:
        return
    tree = cKDTree(seeds[:, 1:])
    reach = max(1.0, 0.65 * min(widths[1:]))
    for track in tracks:
        candidates: dict[bool, tuple[float, np.ndarray]] = {}
        for i in tree.query_ball_point(track.center[1:], reach):
            point = seeds[i]
            z, y, x = point
            if is_edge_plane(z, len(reference)) or track.first <= z <= track.last:
                continue
            before = bool(z < track.first)
            endpoint = track.first if before else track.last
            if abs(endpoint - z) > 3.5 * widths[0]:
                continue
            radial = _perimeter(reference, point, 1.7 * widths[1:])
            background = np.median(radial)
            amplitude = float(reference[z, y, x] - background)
            if amplitude < max(6 * noise, 0.1 * (1.0 - background)):
                continue
            drop = reference[z, y, x] - radial
            if drop.min() < 0.4 * drop.max():
                continue
            # The saddle to the plateau must retain measured contrast.
            profile = reference[min(z, endpoint) : max(z, endpoint) + 1, y, x]
            if profile.min() < background + 0.5 * amplitude:
                continue
            if before not in candidates or amplitude > candidates[before][0]:
                candidates[before] = (amplitude, point)

        for amplitude, point in candidates.values():
            matching = [
                j
                for j, core in enumerate(cores)
                if abs(core.center[0] - point[0]) <= 1
                and np.linalg.norm(core.center[1:] - point[1:]) <= 1
            ]
            owner = _owner_root(owners, track.owner)
            if matching:
                for j in matching:
                    if owners[j] == j:
                        owners[j] = owner
            else:
                cores.append(Core(point, 0.85 * widths, amplitude))
                owners.append(owner)


def _resolve_owners(
    cores: list[Core],
    owners: list[int],
    reference: np.ndarray,
    widths: np.ndarray,
    noise: float,
) -> np.ndarray:
    """Link supported axial pairs while limiting drift across a chain of fits."""
    models = [
        AxialLobe(
            core.center,
            1.5 * core.sigma,
            core.amplitude,
            float(np.median(_perimeter(reference, core.center, 1.7 * widths[1:]))),
        )
        for core in cores
    ]
    initial = np.array([_owner_root(owners, i) for i in range(len(owners))], dtype=int)
    proposed = reconcile_continuous_cores(
        models, reference, initial.copy(), widths, noise
    )

    # Visit each initial root once, preserving the original fit order. Require
    # every member to remain close to all the others in the lateral plane.
    groups: dict[int, list[list[int]]] = {}
    final = initial.copy()
    for root in np.unique(initial):
        tracks = groups.setdefault(proposed[root], [])
        xy = cores[root].center[1:]
        for members in tracks:
            if all(np.linalg.norm(xy - cores[j].center[1:]) <= 1.5 for j in members):
                members.append(root)
                final[root] = members[0]
                break
        else:
            tracks.append([root])
    return final[initial]


def _paint_core(
    labels: np.ndarray, core: Core, label: int, reference: np.ndarray
) -> None:
    """Paint the fitted ellipsoid only where no earlier spot has claimed voxels."""
    # Sampling needs an integer voxel, but an exactly tied peak on adjacent
    # planes should be drawn halfway between them in either acquisition order.
    center = core.center.astype(float)
    z, y, x = core.center
    profile = reference[:, y, x]
    if 0 < z < len(profile) - 1:
        left, peak, right = profile[z - 1 : z + 2]
        if left == peak > right and not is_edge_plane(z - 1, len(profile)):
            center[0] -= 0.5
        elif right == peak > left and not is_edge_plane(z + 1, len(profile)):
            center[0] += 0.5
    extent = np.ceil(1.5 * core.sigma).astype(int)
    lower = np.maximum(core.center - extent, 0)
    upper = np.minimum(core.center + extent + 1, labels.shape)
    roi = tuple(slice(a, b) for a, b in zip(lower, upper))
    distance = sum(
        ((coord - pos) / sigma) ** 2
        for coord, pos, sigma in zip(np.ogrid[roi], center, core.sigma)
    )
    region = labels[roi]
    region[(distance <= 1.5**2) & (region == 0)] = label


def assemble_instances(
    raw: np.ndarray,
    reference: np.ndarray,
    response: np.ndarray,
    threshold: float,
    widths: np.ndarray,
    noise: float,
    seeds: np.ndarray,
    cores: list[Core],
    links: Iterable[tuple[int, int]] = (),
) -> np.ndarray:
    """Add recovered cores to the fits and assign each source a single label."""
    owners = list(range(len(cores)))
    for child, parent in links:
        owners[_owner_root(owners, child)] = _owner_root(owners, parent)
    tracks = _clipped_cores(raw, reference, response, threshold, widths, cores, owners)
    _attach_refocus(reference, seeds, widths, noise, cores, owners, tracks)
    resolved = _resolve_owners(cores, owners, reference, widths, noise)

    # Reserve saturated support before rasterizing overlapping tails.
    labels = np.zeros(raw.shape, np.int32)
    by_owner: dict[int, list[ClippedCore]] = {}
    for track in tracks:
        owner = resolved[track.owner]
        by_owner.setdefault(owner, []).append(track)
        mask = labels[track.roi]
        mask[track.support & (mask == 0)] = owner + 1
    for core, owner in zip(cores, resolved):
        if any(
            track.first <= core.center[0] <= track.last
            and np.linalg.norm(core.center[1:] - track.center[1:]) <= 1.5
            for track in by_owner.get(owner, ())
        ):
            continue
        _paint_core(labels, core, owner + 1, reference)
    _filter_edge_only_labels(labels)
    return labels
