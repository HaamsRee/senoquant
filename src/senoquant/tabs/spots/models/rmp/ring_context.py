"""Reject compact fragments using reusable parent-centered 3D ring evidence.

Measured annular ridges or asymmetric source shoulders can suppress a fragment.
Proximity and brightness alone do not decide; independent 3D lobes are protected.
"""
from __future__ import annotations
import numpy as np
from scipy import ndimage as ndi
from scipy.signal import find_peaks, peak_widths
from scipy.spatial import cKDTree


def reject_parent_ring_fragments(models, reference, widths, noise, *, parent_anchors=None):
    """Return retained models and bounded-cost parent-ring diagnostics.

    Sample each eligible parent's polar neighborhood once per required Z plane.
    Reuse its radial ridges for all nearby candidates. A supported ridge must
    persist into an adjacent Z plane and around >=1/3 of the visible annulus,
    excluding the candidate's own angular sector. An independent reference
    excess above that surrounding ring remains eligible, even when faint.
    Batched PSF-relative probes protect locally supported 3D spots when other
    structures contaminate a distant parent's annular intensity percentile.
    """
    diagnostics = dict(parents_profiled=0, polar_planes_sampled=0,
                       candidate_links_tested=0, fragments_rejected=0,
                       axial_excess_checks=0, axial_excess_rejections=0,
                       context_only_parents=0, broad_lobe_checks=0,
                       broad_lobe_rejections=0, shoulder_checks=0,
                       shoulder_rejections=0, local_lobe_checks=0,
                       local_lobe_protections=0, thin_ridge_ring_rejections=0)
    if not models:
        return models, diagnostics
    reference = np.asarray(reference)
    candidate_count = len(models)
    models = list(models)
    # Retain context from bright sources that were not label-eligible. They
    # may explain diffraction rings, but must never bypass manual threshold.
    if parent_anchors is not None and len(parent_anchors):
        anchors = np.asarray(parent_anchors,dtype=int)
        scale = np.maximum(np.asarray(widths)[-2:],.5)
        tree_existing = cKDTree(np.asarray([m[0][-2:] for m in models])/scale)
        tree_anchors = cKDTree(anchors[:,-2:]/scale)
        anchor_values = reference[tuple(anchors.T)]
        allowed = np.ones(len(anchors),bool)
        for i in np.argsort(-anchor_values,kind='stable'):
            if not allowed[i]:continue
            neighbors = tree_existing.query_ball_point(anchors[i,-2:]/scale,2.)
            represented = any(models[j][2]>=.5*anchor_values[i] for j in neighbors)
            if not represented:
                models.append((anchors[i].astype(float),
                               np.maximum(np.asarray(widths),.5)*np.array([2.,1.6,1.6]),
                               float(anchor_values[i]),0.))
                diagnostics['context_only_parents'] += 1
            allowed[tree_anchors.query_ball_point(anchors[i,-2:]/scale,2.)] = False
    if len(models)<2:
        return models[:candidate_count],diagnostics
    centers = np.asarray([m[0] for m in models], dtype=float)
    amplitudes = np.asarray([m[2] for m in models], dtype=float)
    lateral_sigma = max(.5, float(np.mean(np.asarray(widths)[-2:])))
    search_radius = min(32., 16. * lateral_sigma)
    tree = cKDTree(centers[:, 1:])
    keep = np.ones(len(models), dtype=bool)
    angles = np.arange(64) * (2 * np.pi / 64)
    unit = np.array([np.sin(angles), np.cos(angles)])
    noise = max(float(noise), np.finfo(np.float32).eps)
    compact_excess = {}
    # A bright crest can sit on another source's shoulder. Require bilateral
    # lobe support across Z, not just curvature at its brightest voxel.
    scale = np.maximum(np.asarray(widths),.5)
    directions = np.column_stack((np.sin(np.arange(8)*np.pi/8),
                                  np.cos(np.arange(8)*np.pi/8)))
    offsets = np.arange(-4.,5.)
    # Closed 3D lobes need no distant ring veto. Allow one plane of focus phase.
    q = np.rint(centers[:candidate_count]).astype(int)
    probe_offsets = np.zeros((3,5,8,2))
    probe_offsets[0] = np.arange(-2.,3.)[:,None,None]
    probe_offsets[1:] = (directions*scale[1:]).T[:,None,:,None]*np.array([-1.5,1.5])[None,None,None,:]
    local_lobe = np.zeros(candidate_count,dtype=bool)
    bilateral_lobe = np.zeros(candidate_count,dtype=bool)
    broad_fit = np.array([max(np.asarray(m[1])[1:]/scale[1:])>2.5 for m in models[:candidate_count]])
    for first in range(0,candidate_count,1024):
        probes = q[first:first+1024].T[:,:,None,None,None]+probe_offsets[:,None]
        valid_probes = np.all((probes>=0)&(probes<np.asarray(reference.shape)[:,None,None,None,None]-1),axis=(0,2,3,4))
        indices = np.flatnonzero(valid_probes)+first
        if not len(indices):continue
        sides = ndi.map_coordinates(reference,probes[:,valid_probes],order=1,mode='nearest')
        sampled = q[indices]
        peaks = reference[sampled[:,0,None]+[-2,-1,0,1,2],sampled[:,1,None],sampled[:,2,None]]
        contrast = peaks[:,:,None]-sides.mean(3)
        # Averaged opposite sides can hide a ring slope on an axial flank.
        bilateral = (peaks[:,:,None,None]-sides).min(axis=(2,3))
        low,high = contrast.min(2),contrast.max(2)
        flank = np.exp(-.5/max(.5,.8*scale[0])**2)
        phase = np.exp(-.5/scale[0]**2)
        closed = low[:,2]>np.maximum(3*noise,.5*high[:,2])
        for focus in (1,2,3):
            # Weakest-direction contrasts combine several measured intensities.
            supported = (closed & (low[:,focus]>=phase*low[:,2])
                                    & (low[:,focus]>.5*high[:,focus])
                                    & (np.minimum(low[:,focus-1],low[:,focus+1])>noise)
                                    & (.5*(low[:,focus-1]+low[:,focus+1])+4*noise>=flank*low[:,focus]))
            local_lobe[indices] |= supported
            bilateral_lobe[indices] |= supported & (np.minimum(bilateral[:,focus-1],bilateral[:,focus+1])>3*noise)
        diagnostics['local_lobe_checks'] += len(indices)
        del sides, peaks, contrast, low, high
    diagnostics['local_lobe_protections'] = int(local_lobe.sum())
    del probes
    model_radii=np.asarray([m[1] for m in models[:candidate_count]])
    thin_ridges=(np.max(model_radii[:,1:]/scale[1:],axis=1)>2*model_radii[:,0]/scale[0]) & ~local_lobe
    for child in np.argsort(-amplitudes[:candidate_count],kind='stable'):
        radius = np.asarray(models[child][1])
        scaled = radius[1:]/scale[1:]
        shoulder_limit = 2. if max(radius[1:])>1.5*min(radius[1:]) else 2.5
        if scaled.max()<=shoulder_limit or local_lobe[child]:
            continue
        center = centers[child]
        positions = np.broadcast_to(center[:,None,None,None],(3,3,8,9)).copy()
        positions[0] += np.arange(-1.,2.)[:,None,None]
        positions[1:] += (directions*scale[1:]).T[:,None,:,None]*offsets[None,None,None,:]
        if np.any(positions<0) or np.any(positions>=np.asarray(reference.shape)[:,None,None,None]-1):
            continue
        diagnostics['shoulder_checks'] += 1
        values = ndi.map_coordinates(reference,positions,order=1,mode='nearest')
        drops = values[:,:,4,None]-np.stack((values[:,:,:4].min(2),values[:,:,5:].min(2)),axis=2)
        weak = np.argmin(drops[1],axis=1)
        for angle,direction in enumerate(directions):
            extent = 1/np.sqrt(np.sum((direction/scaled)**2))
            if extent<=shoulder_limit:
                continue
            side = weak[angle]; other = 1-side
            if drops[1,angle,other]<=3*noise or drops[1,angle,side]>=.5*drops[1,angle,other]:
                continue
            if drops[:,angle,side].sum()>=2/3*drops[:,angle,other].sum():
                continue
            toward = direction*scale[1:] * (-1 if side==0 else 1)
            for parent in tree.query_ball_point(center[1:],search_radius):
                if parent==child or not keep[parent] or amplitudes[parent]<=1.1*amplitudes[child]:
                    continue
                delta = centers[parent]-center
                if np.dot(delta[1:],toward)<=0:
                    continue
                combined = radius+np.asarray(models[parent][1])
                if np.sum((delta[1:]/combined[1:])**2)>1 or abs(delta[0])>combined[0]+scale[0]:
                    continue
                keep[child] = False
                diagnostics['shoulder_rejections'] += 1
                break
            if not keep[child]:
                break
    height, width = reference.shape[1:]
    # Keep the established shoulder protection; only ring-backed review needs
    # the stronger bilateral test for a broad fit.
    local_lobe &= ~broad_fit | bilateral_lobe
    corners = np.array([[0, 0], [0, width - 1],
                        [height - 1, 0], [height - 1, width - 1]])
    for parent in np.argsort(-amplitudes, kind='stable'):
        if not keep[parent]:
            continue
        center = centers[parent, 1:]
        inner_limit = max(2.5, float(min(models[parent][1][1:])))
        candidates = []
        for child in tree.query_ball_point(center, search_radius):
            if child >= candidate_count or child == parent or not keep[child] or local_lobe[child]:
                continue
            if amplitudes[parent] <= 2 * amplitudes[child]:
                continue
            distance = float(np.linalg.norm(centers[child, 1:] - center))
            if distance > inner_limit:
                candidates.append((child, distance))
        if not candidates:
            continue
        max_radius = min(search_radius + 2,
                         float(np.linalg.norm(corners - center, axis=1).max()))
        radii = np.arange(0, max_radius, 1.)
        if len(radii) < 5:
            continue
        positions = center[:, None, None] + unit[:, None, :] * radii[None, :, None]
        valid = ((positions[0] >= 0) & (positions[0] < height - 1) &
                 (positions[1] >= 0) & (positions[1] < width - 1))
        planes = sorted({z for child, _ in candidates
                         for z in range(max(0, int(round(centers[child, 0])) - (2 if thin_ridges[child] else 1)),
                                        min(reference.shape[0], int(round(centers[child, 0])) + (3 if thin_ridges[child] else 2)))})
        cache = {}
        minimum_prominence = 3 * noise
        for z in planes:
            polar = ndi.map_coordinates(reference[z], positions, order=1, mode='nearest')
            if valid.all():
                profile = np.percentile(polar, 75, axis=1)
            else:
                polar = np.where(valid, polar, np.nan)
                polar[~valid.any(axis=1)] = 0
                profile = np.nanpercentile(polar, 75, axis=1)
            peaks, props = find_peaks(profile, prominence=minimum_prominence)
            records = []
            if len(peaks):
                _, _, lefts, rights = peak_widths(
                    profile, peaks, rel_height=.8,
                    prominence_data=(props['prominences'], props['left_bases'], props['right_bases']))
                for peak, prominence, left, right in zip(peaks, props['prominences'], lefts, rights):
                    if radii[peak] <= inner_limit:
                        continue
                    lo = max(0, int(np.floor(left)))
                    hi = min(len(radii) - 1, int(np.ceil(right)))
                    visible = valid[peak] & valid[lo] & valid[hi]
                    bump = polar[peak] - .5 * (polar[lo] + polar[hi])
                    evidence = bump > max(2 * noise, .2 * prominence)
                    if visible.sum() >= 32 and np.mean(evidence[visible]) >= 1/3:
                        records.append((peak, lo, hi, float(prominence), evidence, visible))
            cache[z] = (polar, records)
        diagnostics['parents_profiled'] += 1
        diagnostics['polar_planes_sampled'] += len(planes)
        for child, distance in candidates:
            if not keep[child]:
                continue
            diagnostics['candidate_links_tested'] += 1
            z = int(round(centers[child, 0]))
            if z not in cache:
                continue
            polar, records = cache[z]
            theta = np.arctan2(*(centers[child, 1:] - center))
            delta = np.abs(np.angle(np.exp(1j * (angles - theta))))
            excluded_halfwidth = np.arctan2(
                max(2.5 * lateral_sigma, 1.5 * max(models[child][1][1:])), distance)
            outside = delta > excluded_halfwidth
            broad = max(models[child][1][1:]) > 2.5 * lateral_sigma
            assessed_ring = False
            for peak, lo, hi, prominence, evidence, visible in records:
                shoulder = max(.75, 1.5 * lateral_sigma) if broad else .75
                if not radii[lo] - shoulder <= distance <= radii[hi] + shoulder:
                    continue
                angular = outside & visible
                if angular.sum() < 24 or np.mean(evidence[angular]) < 1/3:
                    continue
                adjacent = any(
                    abs(radii[p[0]] - radii[peak]) <= max(3., 3 * lateral_sigma)
                    for zz in [z - 1, z + 1] if zz in cache for p in cache[zz][1])
                if not adjacent:
                    continue
                # Compare at the candidate's radius, not the brighter ring crest:
                # a faint real point on the radial shoulder must remain eligible.
                radial = np.flatnonzero(np.abs(radii - distance) <= .75)
                samples = polar[np.ix_(radial, outside)]
                samples = samples[np.isfinite(samples)]
                if not len(samples):
                    continue
                assessed_ring = True
                envelope = float(np.percentile(samples, 90))
                q = np.clip(np.rint(centers[child]).astype(int), 0,
                            np.array(reference.shape) - 1)
                value = float(reference[tuple(q)])
                independent_excess = value > envelope + max(3 * noise, .15 * prominence)
                # A small ripple on a broad ring shoulder is not an independent
                # spot unless it stays localized at the measured lateral PSF.
                if independent_excess and broad and value-envelope <= max(.5*envelope, prominence):
                    if child not in compact_excess:
                        diagnostics['broad_lobe_checks'] += 1
                        scale = np.maximum(np.asarray(widths),.5)
                        extent = np.ceil(3*scale).astype(int)+1
                        if (np.all(q[1:]>=extent[1:]) and np.all(q[1:]+extent[1:]<reference.shape[1:])
                                and 0 < z < reference.shape[0]-1):
                            lower = np.maximum(q-extent,0)
                            upper = np.minimum(q+extent+1,reference.shape)
                            roi = tuple(slice(int(a),int(b)) for a,b in zip(lower,upper))
                            patch = ndi.gaussian_filter(reference[roi],scale)
                            iz,iy,ix = q-lower
                            p = patch[iz,iy-1:iy+2,ix-1:ix+2]
                            yy = 2*p[1,1]-p[0,1]-p[2,1]
                            xx = 2*p[1,1]-p[1,0]-p[1,2]
                            xy = -(p[2,2]+p[0,0]-p[2,0]-p[0,2])/4
                            eig = np.linalg.eigvalsh([[yy,xy],[xy,xx]])
                            compact_excess[child] = eig[0] > max(.3*noise,.22*eig[1])
                        else:
                            compact_excess[child] = True
                    if not compact_excess[child]:
                        independent_excess = False
                        diagnostics['broad_lobe_rejections'] += 1
                # Thin fitted peaks need independent axial reference support.
                # The optical ring itself can create a one-plane round maximum;
                # a faint real point still has a PSF-consistent residual in the
                # adjacent planes, even if its thresholded mask is very small.
                thin = float(models[child][1][0]) < max(.5, float(widths[0]))
                if independent_excess and thin and 0 < z < reference.shape[0]-1:
                    diagnostics['axial_excess_checks'] += 1
                    neighbors = []
                    for zz in (z-1,z+1):
                        other_polar = cache[zz][0]
                        other_samples = other_polar[np.ix_(radial,outside)]
                        other_samples = other_samples[np.isfinite(other_samples)]
                        if not len(other_samples):break
                        other_envelope = float(np.percentile(other_samples,90))
                        neighbors.append(max(float(reference[zz,q[1],q[2]])-other_envelope,0.))
                    minimum_sigma = max(.5,.5*float(widths[0]))
                    expected_flank = np.exp(-.5/minimum_sigma**2)
                    if len(neighbors)==2 and np.mean(neighbors)+noise < expected_flank*max(value-envelope,0.):
                        independent_excess = False
                        diagnostics['axial_excess_rejections'] += 1
                # A weak bump may still be a thin arc on the supported ring.
                # Resolve its fitted extent in parent-radial/tangential axes;
                # amplitude alone must not turn that arc into a 3D point.
                direction = (centers[child, 1:] - center) / distance
                tangent = np.array([-direction[1], direction[0]])
                child_radii = np.maximum(np.asarray(models[child][1]), .1)
                radial_extent = 1 / np.sqrt(np.sum((direction / child_radii[1:])**2))
                tangent_extent = 1 / np.sqrt(np.sum((tangent / child_radii[1:])**2))
                ring_following_arc = (tangent_extent > 2 * radial_extent
                                      and child_radii[0] < max(.5, float(widths[0]))
                                      and value <= 1.2 * envelope + 3 * noise)
                if not independent_excess or ring_following_arc:
                    keep[child] = False
                    break
            # A ring can be occluded by the bright core in the crest plane.
            # A thin ridge still needs two nearby observed annular planes;
            # neither its shape nor proximity alone supplies ring evidence.
            # Never override independent excess already measured on this ring.
            if keep[child] and thin_ridges[child] and not assessed_ring:
                direction=(centers[child,1:]-center)/distance
                tangent=np.array([-direction[1],direction[0]])
                lateral=np.maximum(np.asarray(models[child][1])[1:],.1)
                radial_extent=1/np.sqrt(np.sum((direction/lateral)**2))
                tangent_extent=1/np.sqrt(np.sum((tangent/lateral)**2))
                if tangent_extent<=1.5*radial_extent:
                    continue
                supported=[]
                for zz in range(max(0,z-2),min(reference.shape[0],z+3)):
                    if zz==z or zz not in cache:continue
                    for peak,lo,hi,prominence,evidence,visible in cache[zz][1]:
                        angular=outside & visible
                        if (abs(radii[peak]-distance)<=max(3.,3*lateral_sigma)
                                and angular.sum()>=24 and np.mean(evidence[angular])>=1/3):
                            supported.append((zz,float(radii[peak])))
                            break
                if any(a[0]!=b[0] and abs(a[1]-b[1])<=max(3.,3*lateral_sigma)
                       for i,a in enumerate(supported) for b in supported[i+1:]):
                    keep[child]=False
                    diagnostics['thin_ridge_ring_rejections']+=1
    diagnostics['fragments_rejected'] = int((~keep[:candidate_count]).sum())
    return [model for i, model in enumerate(models[:candidate_count]) if keep[i]], diagnostics
