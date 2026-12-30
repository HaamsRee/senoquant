"""Empirical point-spread templates and local multi-source fitting on raw ZYX data."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from scipy import ndimage as ndi
from scipy.spatial import cKDTree

from senoquant.tabs.spots.models.rmp.axial import is_edge_plane
from senoquant.tabs.spots.models.rmp.instances import Core, assemble_instances
from senoquant.tabs.spots.models.rmp.optical_checks import review_optical_fits
from senoquant.tabs.spots.models.rmp.seeds import (
    _noise_sigma,
    _plateau_seeds,
    _spot_widths,
)


@dataclass
class OpticalSource:
    """A bright source with an empirical profile indexed by Z, radius, and angle."""

    center: np.ndarray
    first_plane: int
    profile: np.ndarray

    def sample(self, points: np.ndarray) -> np.ndarray:
        """Evaluate the measured through-focus radial profile on voxel coordinates."""
        dy, dx = (points[:, 1:] - self.center[1:]).T
        radius = np.hypot(dy, dx)
        angle = np.mod(np.arctan2(dy, dx), 2 * np.pi)
        angle *= (self.profile.shape[2] - 1) / (2 * np.pi)
        return ndi.map_coordinates(
            self.profile, (points[:, 0] - self.first_plane, radius, angle), order=1
        )


def _gaussian(points: np.ndarray, center: np.ndarray, sigma: np.ndarray) -> np.ndarray:
    return np.exp(-0.5 * np.sum(((points - center) / sigma) ** 2, axis=1))


def _optical_sources(
    raw: np.ndarray,
    reference: np.ndarray,
    seeds: np.ndarray,
    widths: np.ndarray,
    noise: float,
    diameter: int,
    *,
    report: Callable[[int], None] | None = None,
) -> list[OpticalSource]:
    """Estimate each bright source's optical profile from angular samples."""
    strengths = reference[tuple(seeds.T)]
    # Combine an absolute floor in stack-normalized units with a relative
    # floor estimated from the upper tail of the stack's candidate population.
    bright = max(0.5, 0.82 * np.percentile(strengths, 99))
    selected: list[OpticalSource] = []
    limit = int(np.clip(4 * diameter, 16, 40))
    radius = np.arange(limit + 1)
    theta = np.arange(64) * (2 * np.pi / 64)
    directions = np.array([np.sin(theta), np.cos(theta)])
    depth = max(8, int(np.ceil(7 * widths[0])))
    shape = np.array(reference.shape)
    bright_count = np.count_nonzero(strengths >= bright)
    for i, idx in enumerate(np.argsort(-strengths, kind="stable")):
        center = seeds[idx]
        if strengths[idx] < bright:
            break
        if report is not None and bright_count:
            report(50 + 23 * i // bright_count)
        if any(
            np.linalg.norm((source.center - center) / widths) < 2.5
            for source in selected
        ):
            continue
        xy = center[1:, None, None] + directions[:, None, :] * radius[None, :, None]
        valid = ((xy >= 0) & (xy <= shape[1:, None, None] - 1)).all(axis=0)
        usable = valid.sum(axis=1) >= 16
        if not usable[limit - 4 : limit].any():
            continue
        z0 = max(0, int(center[0]) - depth)
        z1 = min(len(reference), int(center[0]) + depth + 1)
        profile = np.zeros((z1 - z0, limit + 1, len(theta)), dtype=np.float32)
        # Smooth angular variation is optical evidence. A compact outlier
        # occupies just a few sectors and should not shape the template.
        basis = np.column_stack(
            [np.ones(len(theta))]
            + [fn(order * theta) for order in (1, 2, 3) for fn in (np.sin, np.cos)]
        )
        polar = np.stack(
            [ndi.map_coordinates(raw[z], xy, order=1) for z in range(z0, z1)]
        )
        for radial in np.flatnonzero(usable):
            angles = valid[radial]
            design = basis[angles]
            values = polar[:, radial, angles]
            weight = np.ones(values.shape)
            # Batch the robust statistics across Z, keeping the independent
            # least-squares solves and their ordering within each profile.
            for iteration in range(3):
                coefficients = [
                    np.linalg.lstsq(design * w[:, None], v * w, rcond=None)[0]
                    for w, v in zip(weight, values)
                ]
                if iteration == 2:
                    break
                residual = values - np.stack([design @ coef for coef in coefficients])
                median = np.median(residual, axis=1, keepdims=True)
                scatter = np.maximum(
                    noise,
                    1.4826
                    * np.median(np.abs(residual - median), axis=1, keepdims=True),
                )
                weight = np.sqrt(
                    np.minimum(1.0, 1.5 * scatter / np.maximum(np.abs(residual), noise))
                )
            profile[:, radial] = np.stack([basis @ coef for coef in coefficients])
        floor = np.median(
            profile[:, limit - 4 : limit][:, usable[limit - 4 : limit]], axis=(1, 2)
        )
        profile = np.maximum(0.0, profile - floor[:, None, None] - noise)
        profile[:, -4:] *= np.linspace(1.0, 0.0, 4)[None, :, None]
        profile[:, -1] = 0
        profile = np.concatenate((profile, profile[:, :, :1]), axis=2)
        selected.append(OpticalSource(center, z0, profile))
    return selected


def _fit_core(
    raw: np.ndarray,
    center: np.ndarray,
    widths: np.ndarray,
    noise: float,
    parents: list[OpticalSource],
    neighbors: list[Core],
) -> Core | None:
    """Test one additional compact core in a joint fit of this raw neighborhood."""
    extent = np.ceil(3 * widths).astype(int)
    lower = np.maximum(center - extent, 0)
    upper = np.minimum(center + extent + 1, raw.shape)
    slices = tuple(slice(a, b) for a, b in zip(lower, upper))
    pos = np.indices(raw[slices].shape).reshape(3, -1).T + lower
    values = raw[slices].ravel().astype(np.float64)
    # Clipped peak pixels cannot supply a linear intensity measurement.
    valid = values < 0.995
    if np.count_nonzero(valid) < 20:
        return None
    pos, values = pos[valid], values[valid]
    relative = (pos - center) / widths
    background = np.column_stack((np.ones(len(pos)), relative))
    optics = [parent.sample(pos) for parent in parents]
    optics = [profile for profile in optics if np.max(profile) > 3 * noise]
    other_cores = [_gaussian(pos, c.center, c.sigma) for c in neighbors]
    design = np.column_stack((background, *optics, *other_cores))
    priors = [1.0] * len(optics) + [c.amplitude for c in neighbors]
    # A template measured outside the test neighborhood can be rescaled a
    # little, but an arbitrary rescale would absorb a neighboring real point.
    regularization = np.zeros((len(priors), design.shape[1]))
    for j in range(len(priors)):
        regularization[j, 4 + j] = 0.4 * np.linalg.norm(design[:, 4 + j])
    design = np.vstack((design, regularization))
    observed = np.r_[values, regularization[:, 4:] @ priors]
    basis, singular, _ = np.linalg.svd(design, full_matrices=False)
    basis = basis[:, singular > singular[0] * 1e-7]
    residual = observed - basis @ (basis.T @ observed)

    best = None
    for scale in (0.8, 1.0, 1.2):
        sigma = widths * scale
        kernel = _gaussian(pos, center, sigma)
        candidate = np.r_[kernel, np.zeros(len(priors))]
        unique = candidate - basis @ (basis.T @ candidate)
        leverage = float(unique @ unique)
        if leverage < 0.12 * float(candidate @ candidate):
            continue
        amplitude = float(unique @ residual) / leverage
        if amplitude < 4 * noise:
            continue
        remaining = residual - amplitude * unique
        within = kernel > 0.08
        errors = remaining[: len(pos)][within]
        scatter = 1.4826 * np.median(np.abs(errors - np.median(errors)))
        strength = amplitude * np.sqrt(leverage) / max(noise, scatter)
        # Penalize the added parameter when comparing the residuals.
        if strength**2 <= 4 * np.log(len(values)):
            continue
        if raw.shape[0] > 2:
            # A ring moving through the candidate's position can match one
            # plane. The fixed core must also improve a measured axial flank.
            gain = residual[: len(pos)] ** 2 - remaining[: len(pos)] ** 2
            z = center[0]
            flank = [
                np.sum(gain[(pos[:, 0] == zz) & within])
                for zz in (z - 1, z + 1)
                if 0 <= zz < raw.shape[0]
            ]
            if (
                not flank
                or max(flank) <= 0
                or min(flank) < -0.25 * strength * max(noise, scatter) ** 2
            ):
                continue
        if best is None or strength > best[0]:
            best = strength, Core(center, sigma, amplitude)
    if best is None:
        return None
    fitted = best[1]
    if len(raw) == 1:
        # In a single plane a ridge cannot be checked for axial motion.
        # Compare it directly with a compact peak in the same residual.
        xy = (pos[:, 1:] - center[1:]) / fitted.sigma[1:]
        compact = np.r_[_gaussian(pos, center, fitted.sigma), np.zeros(len(priors))]
        compact -= basis @ (basis.T @ compact)
        compact_gain = float(compact @ residual) / max(1e-8, np.linalg.norm(compact))
        for angle in np.arange(8) * (np.pi / 8):
            tangent = np.array([np.cos(angle), np.sin(angle)])
            normal = tangent[::-1] * [-1, 1]
            shape = np.exp(-0.5 * ((xy @ normal) ** 2 + ((xy @ tangent) / 2.2) ** 2))
            ridge = np.r_[shape, np.zeros(len(priors))]
            ridge -= basis @ (basis.T @ ridge)
            ridge_gain = float(ridge @ residual) / max(1e-8, np.linalg.norm(ridge))
            if ridge_gain >= 0.98 * compact_gain:
                return None
    # Test a patch of an annular ridge against the compact-source hypothesis.
    # This accounts for a locally brighter ring sector not predicted by the
    # smooth optical template. An actual compact spot wins this comparison.
    for parent in parents:
        displacement = (center - parent.center)[1:]
        radius = np.linalg.norm(displacement)
        if radius < 2.5 or parent.sample(center[None, :])[0] < 0.35 * fitted.amplitude:
            continue
        radial = displacement / radius
        tangent = radial[::-1] * [-1, 1]
        xy = pos[:, 1:] - center[1:]
        distances = np.hypot(*(pos[:, 1:] - parent.center[1:]).T) - radius
        alternative = np.exp(
            -0.5
            * (
                ((pos[:, 0] - center[0]) / fitted.sigma[0]) ** 2
                + (distances / np.linalg.norm(fitted.sigma[1:] * radial)) ** 2
                + ((xy @ tangent) / (2.2 * np.linalg.norm(fitted.sigma[1:] * tangent)))
                ** 2
            )
        )
        ridge = np.r_[alternative, np.zeros(len(priors))]
        ridge -= basis @ (basis.T @ ridge)
        compact = np.r_[_gaussian(pos, center, fitted.sigma), np.zeros(len(priors))]
        compact -= basis @ (basis.T @ compact)
        ridge_gain = max(0.0, float(ridge @ residual)) / max(
            1e-8, np.linalg.norm(ridge)
        )
        compact_gain = max(0.0, float(compact @ residual)) / max(
            1e-8, np.linalg.norm(compact)
        )
        if ridge_gain >= 0.98 * compact_gain:
            return None
    return fitted


def _side_proposals(
    signal: np.ndarray,
    eligible: np.ndarray,
    sources: list[OpticalSource],
    seeds: np.ndarray,
    widths: np.ndarray,
    noise: float,
) -> list[tuple[int, int, int]]:
    """Propose a focus lobe masked in Z by a brighter nearby source."""
    # Start with slice-local maxima, but require a matching peak on a
    # neighboring plane. The original RMP response remains mandatory.
    scale = float(np.mean(widths[1:]))
    radius = int(np.ceil(5 * scale))
    depth = int(np.ceil(2 * widths[0]))
    shape = np.array(signal.shape)
    seed_tree = cKDTree(seeds)
    extras = set()
    for source in sources:
        lower = np.maximum(source.center - [depth, radius, radius], 0)
        upper = np.minimum(source.center + [depth, radius, radius] + 1, shape)
        roi = tuple(slice(a, b) for a, b in zip(lower, upper))
        patch = signal[roi]
        valid = eligible[roi] & (patch > 5 * noise)
        rows = {}
        for z in range(len(patch)):
            candidates = _plateau_seeds(patch[z], valid[z]) + lower[1:]
            distance = np.linalg.norm(candidates - source.center[1:], axis=1)
            rows[z] = candidates[(distance >= 2.5 * scale) & (distance <= 5 * scale)]
        for z, points in rows.items():
            above = rows.get(z - 1, np.empty((0, 2), dtype=int))
            below = rows.get(z + 1, np.empty((0, 2), dtype=int))
            near = np.concatenate((above, below))
            if not len(near):
                continue
            for xy in points:
                center = (z + lower[0], *xy)
                if np.any(
                    np.linalg.norm(near - xy, axis=1) <= np.sqrt(2)
                ) and not seed_tree.query_ball_point(center, 1.5):
                    extras.add(center)
    return sorted(extras, key=lambda q: (-float(signal[q]), q[1:], q[0]))


def fit_volume(
    raw: np.ndarray,
    reference: np.ndarray,
    response: np.ndarray,
    threshold: float,
    diameter: int,
    *,
    report: Callable[[int], None] | None = None,
) -> tuple[np.ndarray, list[Core]]:
    """Fit eligible compact sources and return their labels and fitted cores.

    All arrays share the same ZYX grid, with a singleton Z for a 2D image.
    The threshold gates the RMP response. The denoised reference locates
    candidate peaks, and normalized raw intensities determine the fit.
    """
    if threshold >= 1 or not np.any(response > threshold):
        return np.zeros(raw.shape, np.int32), []
    noise = _noise_sigma(raw)
    smooth = ndi.gaussian_filter(reference, (0.55, 0.6, 0.6))
    signal = smooth - ndi.gaussian_filter(reference, (2.0, 3.0, 3.0))
    eligible = ndi.binary_dilation(response > threshold)
    seeds = _plateau_seeds(signal, eligible & (signal > 3 * noise))
    if not len(seeds):
        return np.zeros(raw.shape, np.int32), []
    # Break equal-strength ties by lateral position before acquisition order.
    if len(raw) > 1:
        seeds = seeds[np.lexsort((seeds[:, 2], seeds[:, 1]))]
    if len(signal) == 1:
        widths = np.r_[1.0, _spot_widths(signal[0], seeds[:, 1:])]
    else:
        widths = _spot_widths(signal, seeds)
    # The brightest spots sometimes set the empirical width too wide for
    # dim cores. The diameter setting supplies an upper scale for the fit.
    widths[1:] = np.minimum(widths[1:], max(0.85, diameter / 3.5))
    sources = _optical_sources(
        raw, smooth, seeds, widths, noise, diameter, report=report
    )
    tree = cKDTree(seeds / widths)
    anchor_tree = (
        cKDTree([source.center[1:] for source in sources]) if sources else None
    )

    def fit_seed(center: np.ndarray, neighbors: list[Core]) -> Core | None:
        parents = []
        if anchor_tree is not None:
            indices = anchor_tree.query_ball_point(
                center[1:], sources[0].profile.shape[1]
            )
            for i in sorted(
                indices,
                key=lambda i: np.linalg.norm(sources[i].center[1:] - center[1:]),
            ):
                source = sources[i]
                if np.linalg.norm((source.center - center) / widths) < 2.5:
                    continue
                if (
                    source.first_plane - 3
                    <= center[0]
                    < source.first_plane + len(source.profile) + 3
                ):
                    parents.append(source)
                    if len(parents) == 4:
                        break
        # Do not count an accepted bright core twice in the baseline model.
        if parents:
            parent_centers = np.array([source.center for source in parents])
            neighbors = [
                core
                for core in neighbors
                if np.min(
                    np.linalg.norm((parent_centers - core.center) / widths, axis=1)
                )
                >= 2.5
            ]
        return _fit_core(raw, center, widths, noise, parents, neighbors)

    accepted: dict[int, Core] = {}
    order = np.argsort(-signal[tuple(seeds.T)], kind="stable")
    for i, idx in enumerate(order):
        if report is not None:
            report(73 + 14 * i // len(order))
        center = seeds[idx]
        neighbors = [
            accepted[i]
            for i in tree.query_ball_point(center / widths, 6.0)
            if i in accepted
        ]
        if any(
            np.linalg.norm((core.center - center) / core.sigma) < 1.25
            for core in neighbors
        ):
            continue
        # Keep edge peaks as optical context, but exclude their centers
        # before an ellipsoid can reach into the interior.
        if is_edge_plane(center[0], len(raw)):
            continue
        core = fit_seed(center, neighbors)
        if core is not None:
            accepted[idx] = core
    if report is not None:
        report(87)
    cores, links = review_optical_fits(
        raw, smooth, widths, noise, diameter, list(accepted.values()), sources
    )
    if sources and cores:
        # Fit additional peaks while keeping all accepted first-pass cores fixed.
        core_tree = cKDTree(np.array([core.center for core in cores]) / widths)
        extras: list[Core] = []
        candidates = _side_proposals(signal, eligible, sources, seeds, widths, noise)
        for i, point in enumerate(candidates):
            if report is not None:
                report(89 + 5 * i // len(candidates))
            center = np.asarray(point, dtype=int)
            if is_edge_plane(center[0], len(raw)):
                continue
            nearby = [
                cores[i] for i in core_tree.query_ball_point(center / widths, 6.0)
            ]
            nearby.extend(
                core
                for core in extras
                if np.linalg.norm((core.center - center) / widths) < 6.0
            )
            if any(
                np.linalg.norm((core.center - center) / core.sigma) < 1.5
                for core in nearby
            ):
                continue
            recovered = fit_seed(center, nearby)
            if recovered is not None:
                extras.append(recovered)
        if extras:
            reviewed, extra_links = review_optical_fits(
                raw, smooth, widths, noise, diameter, cores + extras, sources
            )
            extra_ids = {id(core) for core in extras}
            additions = [core for core in reviewed if id(core) in extra_ids]
            positions = {id(core): i for i, core in enumerate(cores + additions)}
            for child, parent in extra_links:
                a, b = id(reviewed[child]), id(reviewed[parent])
                if a in extra_ids and a in positions and b in positions:
                    links.append((positions[a], positions[b]))
            cores.extend(additions)
    if report is not None:
        report(95)
    labels = assemble_instances(
        raw, smooth, response, threshold, widths, noise, seeds, cores, links
    )
    return labels, cores
