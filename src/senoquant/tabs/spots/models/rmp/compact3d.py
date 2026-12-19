"""Experimental 3D compact-core detector with multiscale curvature evidence.

Uses RMP for eligibility, reference intensities for core shape, and competing
ellipsoidal central lobes for bounded, hole-free instance masks.
"""
import numpy as np
from scipy import ndimage as ndi
from scipy.spatial import cKDTree
from .core_spots import (_noise_sigma, _plateau_seeds, _spot_widths,
                        _consolidate, _consolidate_saturated_axial, _ring_trough_radius, CoreSettings)


def subtract_optical_rings(reference):
    """Subtract supported annular signal locally around bright 3D sources."""
    cleaned=reference.copy()
    components,_=ndi.label(reference>=.9)
    angles=np.arange(48)*2*np.pi/48
    unit=np.array([np.sin(angles),np.cos(angles)])
    radii=np.arange(0,17,.5)
    for label,roi in enumerate(ndi.find_objects(components),1):
        if roi is None:continue
        q=np.argwhere(components[roi]==label)
        if len(q)<3:continue
        q+=np.array([a.start for a in roi]);cy,cx=np.median(q[:,-2:],axis=0)
        lo=np.maximum(np.floor([cy-17,cx-17]).astype(int),0);hi=np.minimum(np.ceil([cy+18,cx+18]).astype(int),reference.shape[-2:])
        yy,xx=np.ogrid[lo[0]:hi[0],lo[1]:hi[1]];distance=np.hypot(yy-cy,xx-cx)
        positions=np.array([cy,cx])[:,None,None]+unit[:,None,:]*radii[None,:,None]
        for z in range(max(0,q[:,0].min()-5),min(reference.shape[0],q[:,0].max()+6)):
            plane=reference[z];profile=np.median(ndi.map_coordinates(plane,positions,order=1,mode='nearest'),axis=1)
            profile=ndi.gaussian_filter1d(profile,.6)
            trough=None
            for i in range(2,len(radii)-4):
                if profile[i]<=profile[i-1] and profile[i]<profile[i+1] and profile[i+1:].max()>profile[i]+.025:
                    trough=i;break
            if trough is None:continue
            floor=profile[trough];ring=np.maximum(profile-floor,0);ring[:trough+1]=0
            correction=np.interp(distance,radii,ring,left=0,right=0)
            local=plane[lo[0]:hi[0],lo[1]:hi[1]]
            cleaned[z,lo[0]:hi[0],lo[1]:hi[1]]=np.minimum(cleaned[z,lo[0]:hi[0],lo[1]:hi[1]],local-correction)
    return cleaned


def reconcile_censored_cores(models, depth):
    """Assign overlapping, weak boundary tails to their measured interior core.

    An edge maximum has only one measured axial flank. Require lateral
    coincidence, overlapping fitted lobes and a substantially stronger interior
    source; do not join fully observed axial peaks or lateral doublets.
    """
    owners=np.arange(len(models))
    if not models:return owners
    centers=np.asarray([m[0] for m in models])
    radii=np.asarray([m[1] for m in models])
    amplitudes=np.asarray([m[2] for m in models])
    interior=(centers[:,0]>0)&(centers[:,0]<depth-1)
    for i in np.flatnonzero(~interior):
        lateral=np.sum(((centers[:,1:]-centers[i,1:])/
                        np.minimum(radii[:,1:],radii[i,1:]))**2,axis=1)
        axial=np.abs(centers[:,0]-centers[i,0])
        possible=np.flatnonzero(interior & (amplitudes>2*amplitudes[i]) &
                                (lateral<=1.) & (axial<radii[:,0]+radii[i,0]))
        if len(possible):
            owners[i]=possible[np.argmin(axial[possible])]
    return owners


def reconcile_continuous_cores(models, reference, owners, widths=None, noise=0.):
    """Review near-coaxial lobes across a PSF-sized gap before assigning IDs.

    Mask overlap is not required: a narrow fitted tail can leave a gap even
    when the reference contains one continuous source. A measured axial
    valley still preserves independent spots at the same XY position. Allow
    half-voxel center uncertainty and bounded terminal baseline uncertainty.
    """
    if not models:return owners
    centers=np.asarray([m[0] for m in models])
    if widths is None:
        widths=np.median(np.asarray([m[1] for m in models])/np.array([2.,1.6,1.6]),axis=0)
    widths=np.maximum(np.asarray(widths),.5)
    tree=cKDTree(centers[:,1:])
    def root(i):
        while owners[i]!=i:
            owners[i]=owners[owners[i]]
            i=owners[i]
        return i
    for i,(center,radius,amplitude,base) in enumerate(models):
        search=max(float(max(radius[1:])),float(max(1.5*widths[1:])))+.5
        for j in tree.query_ball_point(center[1:],search):
            if j<=i:continue
            other,other_radius,other_amp,other_base=models[j]
            delta=np.abs(center-other)
            if delta[0]<=np.linalg.norm(delta[1:]):continue
            # Integer centers each carry half a voxel of localization uncertainty.
            lateral=np.maximum(np.minimum(radius[1:],other_radius[1:]),1.5*widths[1:])+.5
            if np.sum((delta[1:]/lateral)**2)>1:continue
            if delta[0]>=radius[0]+other_radius[0]+2*widths[0]+.5:continue
            samples=np.linspace(center,other,max(5,int(np.linalg.norm(delta)*4)+1)).T
            values=ndi.map_coordinates(reference,samples,order=1,mode='nearest')
            first=max(float(values[0])-base,0.)
            second=max(float(values[-1])-other_base,0.)
            floor=max(base,other_base)+.5*min(first,second)
            terminal=max(center[0],other[0])>=reference.shape[0]-2
            # Near a censored endpoint, a tiny baseline mismatch is not a valley.
            uncertainty=(min(max(3*float(noise),.5*abs(base-other_base)),.1*min(first,second))
                         if terminal else 0.)
            if values.min()+uncertainty>=floor:
                a,b=root(i),root(j)
                if a!=b:owners[b]=a
    return np.array([root(i) for i in range(len(models))])


def reject_flat_ring_models(models, widths):
    """Reject broad, axially thin lobes in the vicinity of a stronger source.

    Compare shape in estimated PSF units so axial sampling anisotropy is not
    itself evidence of a ring. Isolated broad sources and compact neighbors
    remain eligible.
    """
    if not models:return models
    centers=np.asarray([m[0] for m in models])
    tree=cKDTree(centers[:,-2:])
    keep=[]
    for i,model in enumerate(models):
        center,radius,amplitude,base=model
        scaled=radius/np.maximum(widths,.5)
        flat=scaled[1:].max()>3*scaled[0] and scaled[1:].min()>1.5*scaled[0]
        reject=False
        if flat:
            for j in tree.query_ball_point(center[-2:],min(32.,16*float(np.mean(widths[-2:])))):
                if i==j:continue
                parent,parent_radius,parent_amp,_=models[j]
                distance=np.linalg.norm(center[-2:]-parent[-2:])
                if parent_amp>2*amplitude and distance>min(parent_radius[-2:]):
                    reject=True;break
        if not reject:keep.append(model)
    return keep


def _align_response_scores(points, direct, enhanced, threshold):
    """Assign a one-voxel RMP response only to its unique nearest reference peak."""
    keep=np.asarray(direct,dtype=bool).copy()
    if not len(points) or keep.all():return points[keep],0
    offsets=np.vstack((np.zeros((1,3),int),np.eye(3,dtype=int),-np.eye(3,dtype=int)))
    tree=cKDTree(points)
    shape=np.asarray(enhanced.shape)
    added=0
    pending=np.flatnonzero(~keep)
    for first in range(0,len(pending),2048):
        indices=pending[first:first+2048]
        probes=points[indices,None,:]+offsets[None,:,:]
        valid=np.all((probes>=0)&(probes<shape),axis=2)
        clipped=np.clip(probes,0,shape-1)
        values=np.asarray(enhanced[tuple(clipped.transpose(2,0,1))],dtype=float)
        values[~valid]=-np.inf
        best=np.argmax(values,axis=1)
        passed=values[np.arange(len(indices)),best]>threshold
        if not passed.any():continue
        witnesses=probes[np.arange(len(indices)),best][passed]
        distances,owners=tree.query(witnesses,k=2)
        unique=(owners[:,0]==indices[passed])&(distances[:,0]+1e-9<distances[:,1])
        accepted=indices[passed][unique]
        keep[accepted]=True;added+=len(accepted)
    return points[keep],added


def _filter_terminal_onsets(labels):
    """Remove identities first appearing in the last two Z planes, in place."""
    cutoff=max(0,labels.shape[0]-2)
    early=np.unique(labels[:cutoff])
    late=labels[cutoff:]
    rejected=np.setdiff1d(np.unique(late),early,assume_unique=True)
    rejected=rejected[rejected>0]
    if len(rejected):late[np.isin(late,rejected)]=0
    return int(np.count_nonzero(early)),int(len(rejected))


def segment_compact3d(reference, enhanced, threshold=.1):
    r=np.asarray(reference,np.float32)
    if r.ndim != 3 or r.shape != enhanced.shape:
        raise ValueError('Matching ZYX arrays required')
    if threshold>=1.:
        return np.zeros(r.shape,np.int32),dict(seeds=0,objects=0,parent_ring_context={})
    r=np.nan_to_num(r)
    original=r
    r=subtract_optical_rings(r)
    noise=_noise_sigma(r)
    background=ndi.gaussian_filter(r,3.)
    smooth=ndi.gaussian_filter(r,.5)
    signal=np.maximum(smooth-background,0)
    eligible=enhanced>threshold
    if threshold<.98:eligible|=r>=.98
    else:eligible|=(r>=.98)&(r>threshold)
    # RMP morphology and the reference maximum can differ by one voxel.
    expanded=ndi.binary_dilation(eligible,structure=ndi.generate_binary_structure(3,1))
    points=_plateau_seeds(signal,(signal>3*noise)&expanded)
    direct=eligible[tuple(points.T)]
    widths=_spot_widths(signal,points[direct])
    points,aligned_response_seeds=_align_response_scores(points,direct,enhanced,threshold)
    del expanded,eligible
    # Curvature in both lateral directions distinguishes compact peaks from
    # tangential ridges. Multiple scales retain small and broad core evidence.
    original_smooth=ndi.gaussian_filter(original,.5)
    quality=np.zeros(len(points),np.float32)
    for scale in (.5,.9,1.4):
        filtered=ndi.gaussian_filter(original,scale) if scale!=.5 else original_smooth
        for i,q in enumerate(points):
            z,y,x=q
            if y<1 or x<1 or y>=r.shape[1]-1 or x>=r.shape[2]-1:continue
            patch=filtered[z,y-1:y+2,x-1:x+2]
            yy=2*patch[1,1]-patch[0,1]-patch[2,1]
            xx=2*patch[1,1]-patch[1,0]-patch[1,2]
            xy=-(patch[2,2]+patch[0,0]-patch[2,0]-patch[0,2])/4
            eig=np.linalg.eigvalsh([[yy,xy],[xy,xx]])
            if eig[0]>.3*noise:
                quality[i]=max(quality[i],eig[0]/max(eig[1],1e-8))
    points=points[quality>=.22]
    # Classify optical rings against the unmodified volume: subtraction must
    # not erase the surrounding evidence used to reject its residual peaks.
    original_signal=np.maximum(original_smooth-
                               ndi.gaussian_filter(original,3.),0)
    # A subtraction residual may become a maximum on a raw-signal slope.
    # Require an independently supported reference maximum within one voxel.
    supported=[]
    for q in points:
        lo=np.maximum(q-1,0);hi=np.minimum(q+2,r.shape)
        patch=original_signal[tuple(slice(a,b) for a,b in zip(lo,hi))]
        peak=np.array(np.unravel_index(np.argmax(patch),patch.shape))+lo
        a=np.maximum(peak-1,0);b=np.minimum(peak+2,r.shape)
        neighborhood=original_signal[tuple(slice(i,j) for i,j in zip(a,b))]
        if original_signal[tuple(peak)]>=neighborhood.max():supported.append(peak)
    points=np.unique(np.asarray(supported,dtype=int).reshape(-1,3),axis=0)
    anchors=_plateau_seeds(original_signal,(original>=.9)&(original_signal>3*noise))
    # Apply ring rejection once, after fitting, using shared 3D evidence.
    # Bright reference anchors provide context only, never extra detections.
    points,_=_consolidate(points,original_signal,widths,CoreSettings())
    points,_,groups=_consolidate_saturated_axial(points,original,widths,return_groups=True)
    # Reunite markers within the same connected near-ceiling source volume.
    bright,_=ndi.label(original>=.98)
    source={};merged=[]
    for group in groups:
        ids=[int(bright[tuple(q)]) for q in group if bright[tuple(q)]>0]
        key=min(ids) if ids else None
        if key is not None and key in source:merged[source[key]].extend(group)
        else:
            if key is not None:source[key]=len(merged)
            merged.append(group)
    models=[]
    for identity,group in enumerate(merged,1):
        # Select the most in-focus reference maximum and center a flat plateau.
        seed=max(group,key=lambda q:float(r[tuple(q)]))
        lo=np.maximum(seed-6,0);hi=np.minimum(seed+7,r.shape)
        roi=tuple(slice(int(a),int(b)) for a,b in zip(lo,hi));patch=r[roi]
        center=seed.astype(float)
        if r[tuple(seed)]>=.98:
            coords=np.argwhere(bright[roi]==bright[tuple(seed)])
            center=np.median(coords,axis=0)+lo
        center=np.rint(center).astype(int)
        peak=float(r[tuple(center)]);base=float(np.median(patch))
        amplitude=peak-base
        if amplitude<3*noise:continue
        sigma=[]
        for axis in range(3):
            distances=[]
            for sign in [-1,1]:
                previous=peak
                for step in range(1,10):
                    q=center.copy();q[axis]+=sign*step
                    if q[axis]<0 or q[axis]>=r.shape[axis]:break
                    value=float(r[tuple(q)])
                    if value<=base+.5*amplitude:
                        distances.append(step-1+(previous-base-.5*amplitude)/max(previous-value,1e-8));break
                    previous=value
            sigma.append(np.mean(distances)/1.17741 if distances else widths[axis])
        sigma=np.clip(sigma,.55,4.)
        radius=sigma*np.array([2.,1.6,1.6])
        models.append((center,radius,amplitude,base))
    models=reject_flat_ring_models(models,widths)
    from .ring_context import reject_parent_ring_fragments
    models,ring_context=reject_parent_ring_fragments(models,original_smooth,widths,noise,parent_anchors=anchors)
    owners=reconcile_censored_cores(models,r.shape[0])
    censored_owners=owners.copy()
    owners=reconcile_continuous_cores(models,original_smooth,owners,widths=widths,noise=noise)
    labels=np.zeros(r.shape,np.int32);cost=np.full(r.shape,np.inf,np.float32)
    terminal_duplicates=0
    for index,(center,radius,amplitude,base) in enumerate(models):
        identity=int(owners[index])+1
        parent=models[int(owners[index])]
        # Omit only a newly reconciled weak terminal copy, not an existing tail.
        if (center[0]>=r.shape[0]-2 and censored_owners[index]==index and owners[index]!=index
                and parent[0][0]<r.shape[0]-2 and amplitude<.5*parent[2]):
            terminal_duplicates+=1
            continue
        lo=np.maximum(np.floor(center-radius).astype(int),0);hi=np.minimum(np.ceil(center+radius).astype(int)+1,r.shape)
        roi=tuple(slice(int(a),int(b)) for a,b in zip(lo,hi))
        grid=np.ogrid[tuple(slice(int(a),int(b)) for a,b in zip(lo,hi))]
        distance=sum(((g-c)/rad)**2 for g,c,rad in zip(grid,center,radius))
        mask=(distance<=1)&(r[roi]>base+2*noise)
        # Clip each optical cross-section at its first supported radial trough.
        # Keep only the component attached to the central lobe; thresholding
        # must not leave disconnected ring islands inside a broad fitted PSF.
        for local_z,z in enumerate(range(lo[0],hi[0])):
            if not mask[local_z].any():continue
            point=np.array([z,center[1],center[2]])
            trough=(_ring_trough_radius(original,point,np.ones(3),noise,CoreSettings())
                    if max(radius[1:])>=3 and mask[local_z].sum()>=12 else float("inf"))
            if np.isfinite(trough):
                lateral=(grid[1]-center[1])**2+(grid[2]-center[2])**2
                mask[local_z]&=(lateral[0]<=trough**2)
            components,_=ndi.label(mask[local_z])
            cy,cx=center[1:]-lo[1:]
            component=components[cy,cx]
            mask[local_z]&=(components==component) if component else False
        score=distance/amplitude
        take=mask&(score<cost[roi]);labels[roi][take]=identity;cost[roi][take]=score[take]
    objects,terminal_onsets=_filter_terminal_onsets(labels)
    return labels,dict(seeds=len(points),objects=objects,parent_ring_context=ring_context,
                       terminal_duplicates_skipped=terminal_duplicates,terminal_onsets_filtered=terminal_onsets,
                       aligned_response_seeds=aligned_response_seeds)
