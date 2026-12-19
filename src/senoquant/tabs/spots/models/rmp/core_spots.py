"""Core-only, volume-consistent postprocessing for RMP enhancement.

No size cutoff or distance-only merging is used. Separate maxima are consolidated
only when the signal between them has no sufficiently deep valley. A halo seed
is rejected only with evidence of an azimuthally coherent ring around a brighter
source; proximity to a bright source alone is insufficient.
"""
from __future__ import annotations

from dataclasses import dataclass
from ..progress import spot_progress
import numpy as np
from scipy import ndimage as ndi
from scipy.spatial import cKDTree
from skimage.morphology import local_maxima
from skimage.segmentation import watershed


@dataclass(frozen=True)
class CoreSettings:
    smooth_sigma: float = 0.5
    background_sigma: float = 3.0
    seed_snr: float = 3.0
    # A low floor admits the full central lobe; ring troughs set outer limits.
    core_fraction: float = 0.05
    boundary_snr: float = 2.0
    growth_threshold_fraction: float = 0.25
    extent_sigma: float = 3.0
    min_xy_curvature_ratio: float = 0.08
    valley_fraction: float = 0.25
    lateral_valley_fraction: float = 0.10
    axial_search_sigma: float = 3.0
    lateral_search_sigma: float = 1.5
    halo_radius_sigma: float = 16.0
    halo_parent_ratio: float = 1.1
    halo_excess_ratio: float = 1.5
    halo_background_quantile: float = 75.0
    halo_support_fraction: float = 0.5
    halo_enabled: bool = True


def _noise_sigma(reference: np.ndarray) -> float:
    # Subsample differences so the estimate has bounded temporary storage.
    diff = np.diff(reference, axis=-1)
    sample = diff.reshape(-1)[::max(1, diff.size // 500000)]
    sample = sample[np.isfinite(sample)]
    if not sample.size:
        return np.finfo(np.float32).eps
    med = np.median(sample)
    return max(float(1.4826 * np.median(np.abs(sample - med)) / np.sqrt(2)),
               np.finfo(np.float32).eps)


def _plateau_seeds(response: np.ndarray, foreground: np.ndarray) -> np.ndarray:
    maxima = local_maxima(response, connectivity=response.ndim, allow_borders=True)
    plateaus, count = ndi.label(maxima & foreground,
                                structure=np.ones((3,) * response.ndim, bool))
    points = []
    for label, roi in enumerate(ndi.find_objects(plateaus), 1):
        if roi is None:
            continue
        coords = np.argwhere(plateaus[roi] == label)
        # A flat top gets exactly one seed, nearest its centroid.
        chosen = coords[np.argmin(np.sum((coords - coords.mean(axis=0)) ** 2, axis=1))]
        points.append(chosen + np.array([s.start for s in roi]))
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
                    q = point.copy(); q[axis] += direction * step
                    if q[axis] < 0 or q[axis] >= signal.shape[axis]:
                        break
                    value = float(signal[tuple(q)])
                    if value <= peak * .5:
                        crossing = step - 1 + (previous - peak * .5) / max(previous - value, 1e-12)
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
    return np.clip(np.median(estimates, axis=0), .6, 2.5)


def _consolidate(coords: np.ndarray, signal: np.ndarray, widths: np.ndarray,
                 settings: CoreSettings) -> tuple[np.ndarray, int]:
    if not len(coords):
        return coords, 0
    values = signal[tuple(coords.T)]
    scaled = coords / widths
    tree = cKDTree(scaled)
    keep = np.ones(len(coords), bool)
    # Brightest-first, deterministic ordering. Only retained seeds suppress others.
    order = np.lexsort((*coords.T[::-1], -values))
    radius = max(settings.axial_search_sigma, settings.lateral_search_sigma)
    for index in order:
        if not keep[index]:
            continue
        for other in tree.query_ball_point(scaled[index], radius):
            if other == index or not keep[other] or values[other] > values[index]:
                continue
            delta = np.abs(scaled[index] - scaled[other])
            lateral = np.linalg.norm(delta[-2:])
            axial = delta[0] if signal.ndim == 3 else 0.
            if lateral > settings.lateral_search_sigma or axial > settings.axial_search_sigma:
                continue
            # Resolve nearby objects by their saddle, never just their separation.
            steps = max(5, int(np.linalg.norm(coords[index] - coords[other]) * 4) + 1)
            line = np.linspace(coords[index], coords[other], steps).T
            saddle = float(ndi.map_coordinates(signal, line, order=1, mode='nearest').min())
            # Lateral doublets need less prominence than repeated axial maxima.
            lateral_pair = lateral > axial
            valley = settings.lateral_valley_fraction if lateral_pair else settings.valley_fraction
            if saddle >= (1 - valley) * float(values[other]):
                keep[other] = False
    return coords[keep], int((~keep).sum())


def _reject_halos(coords: np.ndarray, signal: np.ndarray, widths: np.ndarray,
                  noise: float, settings: CoreSettings) -> tuple[np.ndarray, int]:
    if not settings.halo_enabled or len(coords) < 2:
        return coords, 0
    values = signal[tuple(coords.T)]
    tree = cKDTree(coords[:, -2:])
    angles = np.arange(32) * (2 * np.pi / 32)
    unit = np.array([np.sin(angles), np.cos(angles)])
    keep = np.ones(len(coords), bool)
    for index in spot_progress(np.argsort(values)[::-1], desc="Reject halos", unit="seed"):
        if not keep[index]:
            continue
        point = coords[index]
        parent_widths = _individual_widths(signal, point, widths)
        radius = min(32., settings.halo_radius_sigma * float(np.mean(parent_widths[-2:])))
        for other in tree.query_ball_point(point[-2:], radius):
            if other == index or not keep[other] or values[index] < settings.halo_parent_ratio * values[other]:
                continue
            q = coords[other]
            # Defocus rings can sit several Z planes away from the in-focus
            # source. Test ring geometry in the candidate's own plane; a short
            # axial-distance gate would incorrectly preserve those halos.
            r = float(np.linalg.norm(q[-2:] - point[-2:]))
            if r < 1.25 * float(np.mean(widths[-2:])):
                continue
            plane = signal[q[0]] if signal.ndim == 3 else signal
            center_xy = point[-2:]
            if signal.ndim == 3 and abs(q[0] - point[0]) >= 2 * widths[0]:
                # Follow small lateral shifts of the defocused core. Sampling
                # rings around the focal-plane seed can miss an uneven arc.
                lo = np.maximum(center_xy - 2, 0)
                hi = np.minimum(center_xy + 3, plane.shape)
                patch = plane[lo[0]:hi[0], lo[1]:hi[1]]
                local = np.array(np.unravel_index(np.argmax(patch), patch.shape)) + lo
                if plane[tuple(local)] > settings.halo_parent_ratio * values[other]:
                    center_xy = local
            r = float(np.linalg.norm(q[-2:] - center_xy))
            if r < 1.25 * float(np.mean(widths[-2:])):
                continue
            center = center_xy[:, None]
            # Sample all three annuli in one interpolation/quantile call.
            positions = center[:, None, :] + unit[:, None, :] * (r + np.array([-1., 0., 1.]))[None, :, None]
            if np.any(positions < 0) or np.any(positions >= np.array(plane.shape)[:, None, None] - 1):
                continue
            profiles = ndi.map_coordinates(plane, positions, order=1, mode='nearest')
            radial = np.percentile(profiles, settings.halo_background_quantile, axis=1)
            samples = profiles[1]
            ring = radial[1]
            # Uneven diffraction rings can have dim or interrupted sectors.
            # Require support over half the circumference, not three quarters.
            coherent = np.mean(samples > ring * .5) >= settings.halo_support_fraction
            # A ring must rise then fall radially, and have angular support.
            # Broad defocus rings may be almost flat over adjacent pixels; use
            # curvature above noise rather than demanding a 10% drop on both sides.
            ring_evidence = (ring > 2 * noise and coherent
                             and ring >= .98 * max(radial[0], radial[2])
                             and ring - .5 * (radial[0] + radial[2]) > noise)
            shoulder_evidence = (ring > 2 * noise and coherent
                                 and radial[0] >= .95 * ring
                                 and radial[2] <= 1.05 * ring)
            localized_excess = values[other] > max(settings.halo_excess_ratio * ring, ring + settings.seed_snr * noise)
            # Uneven rings can peak between the sampled radii and exceed the
            # angular baseline. A tangentially elongated maximum is an arc,
            # provided a supported annulus is present; compact neighbors keep
            # their independent maxima even when they lie on that annulus.
            arc_evidence = False
            defocused = signal.ndim == 3 and abs(q[0] - point[0]) >= 2 * widths[0]
            if defocused and coherent and ring > 2 * noise and values[other] <= 3 * max(radial):
                direction = (q[-2:] - center_xy) / r
                tangent = np.array([-direction[1], direction[0]])
                offsets = np.stack((direction, -direction, tangent, -tangent), axis=1)
                samples_xy = ndi.map_coordinates(plane, q[-2:, None] + offsets,
                                                 order=1, mode='nearest')
                radial_curvature = 2 * values[other] - samples_xy[:2].sum()
                tangential_curvature = 2 * values[other] - samples_xy[2:].sum()
                arc_evidence = (radial_curvature > settings.seed_snr * noise
                                and 0 <= tangential_curvature < .5 * radial_curvature)
            if ((ring_evidence or shoulder_evidence) and not localized_excess) or arc_evidence:
                keep[other] = False
    return coords[keep], int((~keep).sum())


def _ring_trough_radius(signal: np.ndarray, point: np.ndarray,
                        widths: np.ndarray, noise: float,
                        settings: CoreSettings) -> float:
    """First central-lobe trough preceding a supported radial rebound.

    Median angular profiles resist a nearby real spot. Without ring evidence,
    no radial size cutoff is imposed: the local background sets the boundary.
    """
    plane = signal[point[0]] if signal.ndim == 3 else signal
    radii = np.arange(.5, settings.halo_radius_sigma + .01, .25)
    angles = np.arange(32) * (2 * np.pi / 32)
    directions = np.array([np.sin(angles), np.cos(angles)]) * widths[-2:, None]
    positions = point[-2:, None, None] + directions[:, None, :] * radii[None, :, None]
    valid = ((positions >= 0) & (positions <= np.array(plane.shape)[:, None, None]-1)).all(axis=(0,2))
    if valid.sum() < 6:
        return float('inf')
    radii = radii[valid]; positions = positions[:, valid]
    profile = np.median(ndi.map_coordinates(plane, positions, order=1, mode='nearest'), axis=1)
    profile = ndi.gaussian_filter1d(profile, .65)
    peak = float(signal[tuple(point)])
    prominence = max(settings.seed_snr * noise, .03 * peak)
    for i in range(1, len(profile)-2):
        if radii[i] < 1.0 or profile[i] > .9 * peak:
            continue
        if profile[i] > profile[i-1] or profile[i] > profile[i+1]:
            continue
        rebound = float(profile[i+1:].max())
        if rebound > profile[i] + prominence and rebound > 1.1 * profile[i]:
            return float(radii[i])
    return float('inf')


def _reject_ridges(coords: np.ndarray, signal: np.ndarray,
                   settings: CoreSettings) -> tuple[np.ndarray, int]:
    """Reject peaks with essentially no curvature in one lateral direction."""
    if not len(coords): return coords, 0
    keep = np.ones(len(coords), bool)
    for i,point in enumerate(coords):
        y,x = point[-2:]
        plane = signal[point[0]] if signal.ndim == 3 else signal
        if y < 1 or x < 1 or y >= plane.shape[0]-1 or x >= plane.shape[1]-1:
            continue
        patch = plane[y-1:y+2,x-1:x+2]
        hyy = float(patch[0,1]+patch[2,1]-2*patch[1,1])
        hxx = float(patch[1,0]+patch[1,2]-2*patch[1,1])
        hxy = float(patch[2,2]-patch[2,0]-patch[0,2]+patch[0,0])/4
        curvature = -np.linalg.eigvalsh([[hyy,hxy],[hxy,hxx]])
        keep[i] = min(curvature) >= settings.min_xy_curvature_ratio * max(max(curvature),1e-12)
    return coords[keep], int((~keep).sum())


def _individual_widths(signal: np.ndarray, point: np.ndarray,
                        fallback: np.ndarray) -> np.ndarray:
    widths = fallback.copy()
    peak = float(signal[tuple(point)])
    for axis in range(signal.ndim):
        distances = []
        for direction in (-1,1):
            previous = peak
            for step in range(1,17):
                q=point.copy();q[axis]+=direction*step
                if q[axis]<0 or q[axis]>=signal.shape[axis]:break
                value=float(signal[tuple(q)])
                if value <= .5*peak:
                    distances.append(step-1+(previous-.5*peak)/max(previous-value,1e-12));break
                previous=value
        if len(distances)==2:
            widths[axis]=max(.6,float(np.mean(distances))/np.sqrt(2*np.log(2)))
        elif len(distances)==1:
            # A stack boundary censors one side; retain the measured half-width.
            widths[axis]=max(widths[axis],float(distances[0])/np.sqrt(2*np.log(2)))
    return widths


def _consolidate_saturated_axial(coords, reference, widths, return_groups=False):
    """Join axial maxima along a continuous saturated core, not by Z proximity."""
    groups=[[p.copy()] for p in coords]
    if reference.ndim != 3 or len(coords)<2:
        return (coords,0,groups) if return_groups else (coords,0)
    values=reference[tuple(coords.T)];keep=np.ones(len(coords),bool)
    tree=cKDTree(coords[:,-2:]/widths[-2:])
    for i in np.argsort(values)[::-1]:
        if not keep[i] or values[i]<.98:continue
        own=_individual_widths(reference,coords[i],widths)
        for j in tree.query_ball_point(coords[i,-2:]/widths[-2:],1.5):
            if i==j or not keep[j] or abs(coords[i,0]-coords[j,0])>3*own[0]:continue
            line=np.linspace(coords[i],coords[j],max(5,int(np.linalg.norm(coords[i]-coords[j])*4)+1)).T
            if ndi.map_coordinates(reference,line,order=1,mode='nearest').min()>=.55*min(values[i],values[j]):
                keep[j]=False
                groups[i].extend(groups[j])
    result=(coords[keep],int((~keep).sum()))
    return (*result,[g for g,k in zip(groups,keep) if k]) if return_groups else result


def _join_shared_bright_cores(labels, reference):
    """Reconcile labels that divide a connected near-ceiling 3D core.

    Require at least two bright voxels from each participating label. Merely
    touching low-intensity tails or a ring does not establish shared identity.
    """
    bright, _ = ndi.label(reference >= .98)
    parent = np.arange(int(labels.max()) + 1, dtype=np.int32)
    def root(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k
    shared = []
    for index, roi in enumerate(ndi.find_objects(bright), 1):
        if roi is None:
            continue
        mask = bright[roi] == index
        ids, counts = np.unique(labels[roi][mask], return_counts=True)
        ids = ids[(ids > 0) & (counts >= 2)]
        if len(ids) < 2:
            continue
        target = root(int(ids[0]))
        for value in ids[1:]:
            parent[root(int(value))] = target
        shared.append((roi, mask, target))
    for k in range(1, len(parent)):
        parent[k] = root(k)
    labels = parent[labels]
    for roi, mask, target in shared:
        labels[roi][mask] = parent[target]
    return labels


def segment_cores(enhanced: np.ndarray, threshold: float, *,
                  reference_image: np.ndarray | None = None,
                  settings: CoreSettings | None = None,
                  return_diagnostics: bool = False):
    settings = settings or CoreSettings()
    if not 0 <= settings.lateral_valley_fraction < 1:
        raise ValueError("Lateral valley fraction must be in [0,1).")
    if not 0 < settings.core_fraction <= 1 or not 0 <= settings.valley_fraction < 1:
        raise ValueError('Core fraction must be in (0,1]; valley fraction in [0,1).')
    if not 0 <= settings.smooth_sigma < settings.background_sigma or settings.seed_snr <= 0:
        raise ValueError('Require 0 <= smoothing < background sigma and positive seed SNR.')
    if settings.boundary_snr <= 0 or not 0 < settings.growth_threshold_fraction <= 1:
        raise ValueError('Boundary SNR must be positive and growth fraction in (0,1].')
    if settings.extent_sigma <= 0 or not 0 <= settings.min_xy_curvature_ratio < 1:
        raise ValueError('Extent must be positive and curvature ratio in [0,1).')
    if min(settings.axial_search_sigma, settings.lateral_search_sigma, settings.halo_radius_sigma) <= 0:
        raise ValueError('Search radii must be positive.')
    if settings.halo_parent_ratio <= 1 or settings.halo_excess_ratio <= 1:
        raise ValueError('Halo contrast ratios must exceed one.')
    if not 0 < settings.halo_support_fraction <= 1 or not 50 <= settings.halo_background_quantile < 100:
        raise ValueError('Halo support must be in (0,1] and background quantile in [50,100).')
    enhanced = np.asarray(enhanced, dtype=np.float32)
    reference = np.asarray(reference_image if reference_image is not None else enhanced, dtype=np.float32)
    if enhanced.ndim not in (2, 3) or reference.shape != enhanced.shape:
        raise ValueError('Expected matching 2D images or 3D ZYX stacks.')
    reference = np.nan_to_num(reference, nan=0., posinf=0., neginf=0.)
    noise = _noise_sigma(reference)
    smooth = ndi.gaussian_filter(reference, settings.smooth_sigma)
    background = ndi.gaussian_filter(reference, settings.background_sigma)
    signal = np.maximum(smooth - background, 0.)
    del smooth, background
    foreground = np.isfinite(enhanced) & (enhanced > threshold)
    eligible = foreground & (signal >= settings.seed_snr * noise)
    coords = _plateau_seeds(signal, eligible)
    initial_count = len(coords)
    widths = _spot_widths(signal, coords)
    # Broad bright cores can vanish from top-hat enhancement. They still
    # provide optical-source evidence for rejecting their diffraction rings.
    # Auxiliary anchors never become detections solely by being bright.
    anchors = _plateau_seeds(signal, (reference >= .98) & (signal >= settings.seed_snr * noise)) if settings.halo_enabled else np.empty((0, signal.ndim), int)
    candidates = np.unique(np.concatenate((coords, anchors)), axis=0) if len(anchors) else coords
    retained, _ = _reject_halos(candidates, signal, widths, noise, settings)
    original_keys = np.ravel_multi_index(coords.T, signal.shape)
    retained_keys = np.ravel_multi_index(retained.T, signal.shape)
    keep = np.isin(original_keys, retained_keys)
    halos = int(np.count_nonzero(~keep))
    coords = coords[keep]
    coords, ridges = _reject_ridges(coords, signal, settings)
    coords, consolidated = _consolidate(coords, signal, widths, settings)
    coords, axial_consolidated, seed_groups = _consolidate_saturated_axial(coords,reference,widths,return_groups=True)
    consolidated += axial_consolidated
    markers = np.zeros(enhanced.shape, np.int32)
    for label,group in enumerate(seed_groups,1):
        # Keep all supporting axial markers under one ID. Deleting a marker
        # lets an adjacent halo capture the core across a shallow Z saddle.
        markers[tuple(np.asarray(group).T)]=label
    # Hysteresis: seed detection is strict; central-lobe growth can include
    # dimmer peripheral voxels, stopping at local background or competing basins.
    # Enhancement selects seeds, not boundaries: a broad/saturated core can
    # have zero top-hat response even when the reference signal is strong.
    support = signal >= settings.boundary_snr * noise
    support[tuple(coords.T)] = True
    # Background subtraction depresses saturated centers relative to their
    # edges. Partition on the reference so a halo cannot capture that core.
    labels = watershed(-reference, markers, mask=support, connectivity=1).astype(np.int32)
    levels = np.zeros(len(coords) + 1, np.float32)
    if len(coords):
        levels[1:] = np.maximum(settings.core_fraction * signal[tuple(coords.T)], settings.boundary_snr * noise)
    labels[signal < levels[labels]] = 0
    # Retain only the component attached to each original seed. This removes
    # disconnected halo islands and guarantees one connected core per label.
    ring_limited = 0
    for label, roi in enumerate(spot_progress(ndi.find_objects(labels), desc="Grow spot cores", unit="spot"), 1):
        if roi is None: continue
        view = labels[roi]
        seed = coords[label - 1]
        own_widths = _individual_widths(signal,seed,widths)
        # Saturation flattens the core and creates an artificial central dip
        # after background subtraction. Measure its extent on the reference.
        if reference[tuple(seed)] >= .98:
            own_widths = np.maximum(own_widths, _individual_widths(reference,seed,widths))
        # Bound growth by this object's measured shape, rather than by a fixed
        # pixel diameter. This prevents low-threshold paths leaking along tissue.
        squared_radius = np.zeros(view.shape,np.float32)
        for axis,s in enumerate(roi):
            axis_shape=[1]*signal.ndim;axis_shape[axis]=s.stop-s.start
            distance=((np.arange(s.start,s.stop)-seed[axis])/own_widths[axis])**2
            squared_radius+=distance.reshape(axis_shape)
        view[(view==label)&(squared_radius>settings.extent_sigma**2)]=0
        radius = _ring_trough_radius(signal, seed, own_widths, noise, settings) if settings.halo_enabled else float('inf')
        if np.isfinite(radius):
            ring_limited += 1
            yy = (np.arange(roi[-2].start, roi[-2].stop) - seed[-2]) / own_widths[-2]
            xx = (np.arange(roi[-1].start, roi[-1].stop) - seed[-1]) / own_widths[-1]
            outside = yy[:,None]**2 + xx[None,:]**2 > radius**2
            # A saturated plateau may drift laterally across Z. Its actual
            # bright core takes precedence over a seed-centered radial bound.
            plateau = (reference[roi]>=.98) & (reference[tuple(seed)]>=.98)
            view[(view == label) & outside & ~plateau] = 0
        # Defocus rings change with Z: a clean focal plane does not establish
        # a safe boundary for every plane belonging to this volume label.
        if settings.halo_enabled and signal.ndim==3 and min(view.shape[-2:])>=7:
            for local_z,z in enumerate(range(roi[0].start,roi[0].stop)):
                mask=view[local_z]==label
                if np.count_nonzero(mask)<20:continue
                reach=1  # Stay inside the core; a wider search can jump onto its ring.
                y,x=seed[-2:]
                ys=slice(max(0,y-reach),min(reference.shape[-2],y+reach+1))
                xs=slice(max(0,x-reach),min(reference.shape[-1],x+reach+1))
                patch=reference[z,ys,xs]
                center=np.argwhere(patch>=.95*patch.max()).mean(axis=0)+[ys.start,xs.start]
                center=np.rint(center).astype(int)
                plane_radius=_ring_trough_radius(signal[z],center,widths[-2:],noise,settings)
                if not np.isfinite(plane_radius) and reference[tuple(seed)] >= .98:
                    # A defocus ring may become a shoulder for one plane.
                    # Borrow only a measured neighboring trough of this bright
                    # volume core, with slack for gradual axial broadening.
                    neighboring = [
                        _ring_trough_radius(signal[zz],center,widths[-2:],noise,settings)
                        for zz in (z-1,z+1) if 0 <= zz < signal.shape[0]
                    ]
                    if neighboring:
                        plane_radius = 1.25 * min(neighboring)
                if not np.isfinite(plane_radius):continue
                yy=(np.arange(roi[-2].start,roi[-2].stop)-center[0])/widths[-2]
                xx=(np.arange(roi[-1].start,roi[-1].stop)-center[1])/widths[-1]
                outside=yy[:,None]**2+xx[None,:]**2>plane_radius**2
                plateau=(reference[z,roi[-2],roi[-1]]>=.98)&(reference[tuple(seed)]>=.98)
                view[local_z][mask&outside&~plateau]=0
        components, count = ndi.label(view == label)
        if count > 1:
            point = coords[label - 1] - np.array([s.start for s in roi])
            seed_component = components[tuple(point)]
            view[(view == label) & (components != seed_component)] = 0
    labels = _join_shared_bright_cores(labels, reference)
    diagnostics = dict(initial_seeds=initial_count,consolidated_seeds=consolidated,
                       halo_seeds_rejected=halos,ring_limited_objects=ring_limited,
                       ridge_seeds_rejected=ridges,
                       objects=int(np.count_nonzero(np.bincount(labels.ravel())[1:])),noise_sigma=noise,
                       estimated_sigma_voxels=widths.tolist())
    return (labels, diagnostics) if return_diagnostics else labels
