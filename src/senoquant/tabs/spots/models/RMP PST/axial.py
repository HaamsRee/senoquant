"""Associate genuine axial refocus lobes without changing legacy RMP."""

import numpy as np
from scipy import ndimage as ndi
from scipy.spatial import cKDTree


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
            valley=float(values.min())
            weak, strong = (j,i) if second<=first else (i,j)
            weak_model=models[weak]
            weak_contrast=min(first,second)
            same_axis = not np.any(delta[1:])
            short_refocus = same_axis and delta[0]<=3*widths[0] and weak_model[2]<models[strong][2]/3
            lateral_step = np.linalg.norm(delta[1:])
            offset_refocus = (lateral_step==1 and delta[0]<=2.25*widths[0]
                              and max(first,second)>=3*weak_contrast)
            prominence_limit = .625 if offset_refocus else .6 if short_refocus else 1/3
            axial_limit = (1.2 if offset_refocus else 1.)*widths[0]
            # A narrow, weak refocus bump can sit on the same axial tail.
            # Measure its prominence against the saddle, not the stronger
            # core's background, and require the saddle above local background.
            weak_tail=(lateral_step<=1.5
                       and weak_model[1][0]<=axial_limit
                       and weak_model[2]<.5*models[strong][2]
                       and weak_contrast>0
                       and valley>=weak_model[3]
                       and min(values[0],values[-1])-valley<=weak_contrast*prominence_limit)
            # A wide late fit can overlap the earlier compact core and paint
            # its sides with a different ID. Link only coaxial fits with a
            # shallow, background-supported saddle and one clearly weaker lobe.
            wide_refocus=(same_axis and weak_model[0][0]>models[strong][0][0]
                          and delta[0]<=2.25*widths[0] and weak_model[2]<.5*models[strong][2]
                          and weak_model[1][0]>=2*models[strong][1][0]
                          and weak_contrast>0 and valley>=max(base,other_base)+.25*weak_contrast
                          and min(values[0],values[-1])-valley<=.5*weak_contrast)
            # A clipped last-plane refocus lobe may paint backwards before
            # the onset cutoff. Require a weak, slightly wider repeat on
            # the same axis and measured oscillation above local background.
            strong_model=models[strong]
            boundary_echo=False
            if (weak_model[0][0]==reference.shape[0]-1 and strong_model[0][0]<weak_model[0][0]
                    and lateral_step<=1 and weak_model[2]<.3*strong_model[2]
                    and np.all(weak_model[1][1:]>=strong_model[1][1:])
                    and weak_contrast>0 and valley>=max(base,other_base)+.15*weak_contrast):
                profile=values if weak==j else values[::-1]
                steps=np.diff(profile)
                rebound=max(3*float(noise),.06*weak_contrast)
                troughs=np.flatnonzero((steps[:-1]<0)&(steps[1:]>0))+1
                boundary_echo=any(np.max(profile[t+1:-1],initial=profile[t])-profile[t]>=rebound
                                  and np.min(profile[t+1:-1],initial=profile[t])<profile[t]
                                  for t in troughs)
            if valley+uncertainty>=floor or weak_tail or boundary_echo or wide_refocus:
                a,b=root(i),root(j)
                if a!=b:owners[b]=a
    return np.array([root(i) for i in range(len(models))])
