"""Synthetic regression cases with known object identity; no biological claims."""
import numpy as np
from scipy import ndimage as ndi
from senoquant.tabs.spots.models.rmp.core_spots import segment_cores, CoreSettings

shape=(21,49,49)
grid=np.indices(shape,dtype=float)
def blob(center,sigma=(1.2,1,1),amp=1):
    return amp*np.exp(-sum(((g-c)/s)**2 for g,c,s in zip(grid,center,sigma))/2)
def run(image,threshold=.025,**kwargs):
    return segment_cores(image,threshold,reference_image=image,settings=CoreSettings(**kwargs),return_diagnostics=True)
def count(labels):return len(np.unique(labels))-1
def check_connected(labels):
    for idx,roi in enumerate(ndi.find_objects(labels),1):
        if roi is not None:assert ndi.label(labels[roi]==idx)[1]==1

def test_single_core_and_z():
    image=blob((10,24,24),sigma=(2,1.5,1.5))
    labels,d=run(image)
    assert count(labels)==1,d
    assert labels[10,24,24]>0 and labels[10,24,30]==0
    # Entire central lobe, not only FWHM: include a clear peripheral voxel.
    assert labels[10,24,27]>0
    assert np.unique(np.argwhere(labels>0)[:,0]).size>1
    check_connected(labels)

def test_small_and_dim():
    image=blob((10,15,15),sigma=(.6,.65,.65),amp=.12)+blob((10,32,32))
    labels,d=run(image)
    assert count(labels)==2,d
    assert labels[10,15,15]>0

def test_close_resolved_pair():
    image=blob((10,24,22),sigma=(1, .8,.8))+blob((10,24,25),sigma=(1,.8,.8),amp=.7)
    labels,d=run(image)
    assert count(labels)==2,d
    assert labels[10,24,22]!=labels[10,24,25]

def test_axially_resolved_pair():
    image=blob((7,24,24),sigma=(.8,1,1))+blob((11,24,24),sigma=(.8,1,1),amp=.75)
    labels,d=run(image)
    assert count(labels)==2,d
    assert labels[7,24,24]!=labels[11,24,24]

def test_axial_shoulder():
    image=blob((9,24,24),sigma=(1.2,1,1))+blob((12,24,24),sigma=(1.2,1,1))
    labels,d=run(image)
    assert count(labels)==1,d
    assert d['initial_seeds']==2 and d['consolidated_seeds']==1,d
    check_connected(labels)

def test_ring_rejection_and_real_neighbor():
    radius=np.hypot(grid[1]-24,grid[2]-24)
    ring=.16*np.exp(-((radius-6)/.6)**2/2)*np.exp(-((grid[0]-10)/1.2)**2/2)
    image=blob((10,24,24))+ring
    labels,d=run(image)
    assert count(labels)==1,d
    assert not np.any(labels[10][(radius[10]>4)&(radius[10]<8)])
    assert d['halo_seeds_rejected']>0,d
    image+=blob((10,24,30),amp=.45)
    labels,d=run(image)
    assert count(labels)==2,d
    assert labels[10,24,30]>0 and labels[10,24,30]!=labels[10,24,24]

def test_flat_top_blank_and_border():
    labels,d=run(np.zeros(shape));assert count(labels)==0
    image=blob((0,24,24)); labels,d=run(image);assert count(labels)==1
    image=np.zeros(shape);image[9:12,23:26,23:26]=1
    labels,d=run(image);assert count(labels)==1,d
    check_connected(labels)

def test_2d():
    image=blob((10,24,24))[10]
    labels,d=run(image);assert count(labels)==1 and labels.ndim==2

def test_growth_below_detection_threshold():
    image=blob((10,24,24),sigma=(1.5,1.5,1.5))
    labels,d=run(image,threshold=.3)
    assert labels[10,24,27]>0,'Central-lobe periphery lost at seed threshold'
    assert image[10,24,27]<.3

def test_ridge_is_not_a_spot():
    ridge=.25*np.exp(-((grid[0]-10)/1.2)**2/2-((grid[2]-12)/1.2)**2/2)
    image=ridge+blob((10,24,32))
    labels,d=run(image)
    assert count(labels)==1,d
    assert d['ridge_seeds_rejected']>0,d
    assert labels[10,24,32]>0 and labels[10,24,12]==0

def test_defocus_ring_far_from_focal_plane():
    radius=np.hypot(grid[1]-24,grid[2]-24)
    ring=.16*np.exp(-((radius-6)/.6)**2/2)*np.exp(-((grid[0]-16)/1.2)**2/2)
    image=blob((6,24,24))+ring
    labels,d=run(image)
    assert count(labels)==1,d
    assert not np.any(labels[14:19]),'Out-of-focus ring counted as separate objects'
    assert d['halo_seeds_rejected']>0

def test_uneven_broad_defocus_ring():
    dy,dx=grid[1]-24,grid[2]-24
    radius=np.hypot(dy,dx);angle=np.arctan2(dy,dx)
    ring=.16*(1+.45*np.cos(3*angle))*np.exp(-((radius-6)/1.2)**2/2)*np.exp(-((grid[0]-16)/1.2)**2/2)
    image=blob((6,24,24))+ring
    labels,d=run(image)
    assert count(labels)==1,d
    assert not np.any(labels[14:19]),'Uneven broad ring produced extra spots'

def test_weak_neighbor_on_ring():
    radius=np.hypot(grid[1]-24,grid[2]-24)
    ring=.16*np.exp(-((radius-6)/.6)**2/2)*np.exp(-((grid[0]-10)/1.2)**2/2)
    image=blob((10,24,24))+ring+blob((10,24,30),amp=.2)
    labels,d=run(image)
    assert count(labels)==2,d
    assert labels[10,24,30]>0 and labels[10,24,30]!=labels[10,24,24]

def test_shallow_lateral_doublet_preserves_two_seeds():
    from senoquant.tabs.spots.models.rmp.core_spots import _consolidate
    signal = np.zeros((7, 7, 9), dtype=np.float32)
    signal[3, 3, 3:6] = [1., .84, 1.]
    points = np.array([[3, 3, 3], [3, 3, 5]])
    kept, removed = _consolidate(points, signal, np.full(3, 1.5), CoreSettings())
    assert len(kept) == 2 and removed == 0
    # The same shallow dip along Z remains one axial core.
    signal[:] = 0
    signal[2:5, 3, 4] = [1., .84, 1.]
    points = np.array([[2, 3, 4], [4, 3, 4]])
    kept, removed = _consolidate(points, signal, np.full(3, 1.5), CoreSettings())
    assert len(kept) == 1 and removed == 1

def test_shared_bright_core_identity():
    from senoquant.tabs.spots.models.rmp.core_spots import _join_shared_bright_cores
    reference = np.zeros((5, 9, 12), dtype=np.float32)
    reference[2, 3:6, 2:8] = 1
    labels = np.zeros(reference.shape, np.int32)
    labels[2, 3:6, 2:5] = 1
    labels[2, 3:6, 5:8] = 2
    result = _join_shared_bright_cores(labels, reference)
    assert np.unique(result[reference >= .98]).tolist() == [1]
    reference[2, :, 5] = .8
    result = _join_shared_bright_cores(labels, reference)
    assert result[2, 4, 3] != result[2, 4, 7]

def test_bright_source_without_enhancement_rejects_ring():
    radius = np.hypot(grid[1]-24, grid[2]-24)
    image = blob((10,24,24)) + .16*np.exp(-((radius-6)/.6)**2/2)*np.exp(-((grid[0]-10)/1.2)**2/2)
    enhanced = image.copy()
    enhanced[radius < 3] = 0
    labels = segment_cores(enhanced, .025, reference_image=image)
    assert np.count_nonzero(labels) == 0

if __name__=='__main__':
    tests=[(name,value) for name,value in list(globals().items()) if name.startswith('test_')]
    for name,test in tests:
        test();print('PASS',name,flush=True)
    print(len(tests),'regression cases passed.')
