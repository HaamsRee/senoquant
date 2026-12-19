"""Regression tests for compact-core geometry and optical-ring rejection."""
import numpy as np
from senoquant.tabs.spots.models.rmp.compact3d import segment_compact3d, reconcile_censored_cores

z,y,x=np.indices((17,41,41))
def blob(cy,cx,amplitude=1):
    return amplitude*np.exp(-((z-8)**2/4+(y-cy)**2+(x-cx)**2)/2)

def test_single_dim_and_lateral_pair():
    for image,count in [(blob(20,20),1),(blob(20,18)+blob(20,23),2),(blob(20,20,.08),1)]:
        labels,diagnostics=segment_compact3d(image,image,.025)
        assert diagnostics['objects']==count
        assert np.any(labels)

def test_ring_rejection_preserves_neighbor_and_identity():
    radius=np.hypot(y-20,x-20)
    image=blob(20,20)+.18*np.exp(-((radius-7)/.8)**2/2)*np.exp(-((z-8)/2)**2/2)+blob(20,31,.3)
    labels,_=segment_compact3d(image,image,.025)
    assert labels[8,20,20]>0 and labels[8,20,31]>0
    assert labels[8,20,20]!=labels[8,20,31]
    assert np.count_nonzero(labels[(radius>5)&(radius<9)])==0
    assert len(np.unique(labels[5:12,20,20]))==1

def test_weak_localized_neighbor_on_ring():
    radius=np.hypot(y-20,x-20)
    image=blob(20,20)+.10*np.exp(-((radius-7)/.8)**2/2)*np.exp(-((z-8)/2)**2/2)+blob(20,27,.22)
    labels,_=segment_compact3d(image,image,.025)
    assert labels[8,20,27]>0 and labels[8,20,27]!=labels[8,20,20]

def test_censored_tail_preserves_resolved_neighbors():
    def model(z,y,x,amplitude=1):
        return np.array([z,y,x]),np.array([3.,2.,2.]),amplitude,0.
    models=[model(15,20,20),model(19,19,20,.2),model(19,20,25,.2),model(8,20,20,.2)]
    assert reconcile_censored_cores(models,20).tolist()==[0,0,2,3]
    assert reconcile_censored_cores([model(8,20,20),model(12,20,20,.2)],20).tolist()==[0,1]

def test_continuous_axial_core_and_true_axial_pair():
    from senoquant.tabs.spots.models.rmp.compact3d import reconcile_continuous_cores
    def model(z):
        return np.array([z,10,10]),np.array([4.,2.,2.]),.8,.1
    models=[model(5),model(10)]
    image=np.full((16,21,21),.1)
    image[5:11,10,10]=.9
    assert reconcile_continuous_cores(models,image,np.arange(2)).tolist()==[0,0]
    image[7:9,10,10]=.2
    assert reconcile_continuous_cores(models,image,np.arange(2)).tolist()==[0,1]

def test_axial_prominence_uses_same_signal_as_saddle():
    from senoquant.tabs.spots.models.rmp.compact3d import reconcile_continuous_cores
    models=[(np.array([5,10,10]),np.array([4.,2.,2.]),.8,.1),
            (np.array([9,10,10]),np.array([3.,2.,2.]),.3,.1)]
    image=np.full((15,21,21),.1)
    image[5:10,10,10]=[.7,.6,.35,.23,.3]
    assert reconcile_continuous_cores(models,image,np.arange(2)).tolist()==[0,0]
    image[8,10,10]=.12
    assert reconcile_continuous_cores(models,image,np.arange(2)).tolist()==[0,1]

def test_flat_ring_requires_stronger_neighbor_and_anisotropy():
    from senoquant.tabs.spots.models.rmp.compact3d import reject_flat_ring_models
    source=(np.array([10,20,20]),np.array([3.,2.,2.]),1.,.1)
    flat=(np.array([15,27,20]),np.array([1.,6.,3.]),.2,.1)
    compact=(np.array([15,20,27]),np.array([2.,2.,2.]),.2,.1)
    assert len(reject_flat_ring_models([source,flat,compact],np.ones(3)))==2
    assert len(reject_flat_ring_models([flat],np.ones(3)))==1
    assert len(reject_flat_ring_models([source,flat],np.array([.25,1.,1.])))==2

if __name__=='__main__':
    tests=[fn for name,fn in list(globals().items()) if name.startswith('test_')]
    for test in tests:
        test()
        print('PASS',test.__name__,flush=True)


def test_same_xy_nonoverlapping_masks_review_continuous_reference():
    from senoquant.tabs.spots.models.rmp.compact3d import reconcile_continuous_cores
    models=[(np.array([5,10,10]),np.array([2.,1.5,1.5]),.8,.1),
            (np.array([12,10,10]),np.array([1.2,1.5,1.5]),.3,.1)]
    image=np.full((18,21,21),.1);image[5:13,10,10]=.65
    owners=reconcile_continuous_cores(models,image,np.arange(2),widths=np.array([2.,1.,1.]))
    assert owners.tolist()==[0,0]


def test_same_xy_real_axial_pair_with_valley_stays_separate():
    from senoquant.tabs.spots.models.rmp.compact3d import reconcile_continuous_cores
    models=[(np.array([5,10,10]),np.array([2.,1.5,1.5]),.8,.1),
            (np.array([12,10,10]),np.array([1.2,1.5,1.5]),.3,.1)]
    image=np.full((18,21,21),.1);image[5,10,10]=.9;image[12,10,10]=.4
    owners=reconcile_continuous_cores(models,image,np.arange(2),widths=np.array([2.,1.,1.]))
    assert owners.tolist()==[0,1]


def test_lateral_pair_is_not_merged_by_expanded_axial_review():
    from senoquant.tabs.spots.models.rmp.compact3d import reconcile_continuous_cores
    models=[(np.array([8,10,9]),np.array([3.,2.,2.]),.8,.1),
            (np.array([8,10,12]),np.array([3.,2.,2.]),.5,.1)]
    image=np.full((18,21,21),.6)
    assert reconcile_continuous_cores(models,image,np.arange(2),widths=np.ones(3)).tolist()==[0,1]


def test_maximum_threshold_rejects_saturated_reference_bypass():
    image=blob(20,20,1.1)
    labels,d=segment_compact3d(image,np.zeros_like(image),1.)
    assert d['objects']==0 and not np.any(labels)


def test_saturated_reference_score_still_must_exceed_threshold():
    image=blob(20,20,.985)
    labels,d=segment_compact3d(image,np.zeros_like(image),.99)
    assert d['objects']==0 and not np.any(labels)


def test_dim_candidate_does_not_bypass_manual_cutoff():
    image=blob(20,20,.15);enhanced=blob(20,20,.08)
    low,_=segment_compact3d(image,enhanced,.05)
    high,_=segment_compact3d(image,enhanced,.1)
    assert np.any(low) and not np.any(high)


def test_faint_neighbor_on_ring_reaches_3d_context_once():
    radius=np.hypot(y-20,x-20)
    image=blob(20,20)+.10*np.exp(-((radius-7)/.8)**2/2)*np.exp(-((z-8)/2)**2/2)+blob(20,27,.04)
    labels,d=segment_compact3d(image,image,.025)
    assert labels[8,20,27]>0 and labels[8,20,27]!=labels[8,20,20]


def test_axial_drift_uses_voxel_localization_tolerance():
    from senoquant.tabs.spots.models.rmp.compact3d import reconcile_continuous_cores
    models=[(np.array([5,10,10]),np.array([5.,2.,2.]),.6,.1),
            (np.array([9,12,11]),np.array([3.,2.,2.]),.8,.1)]
    image=np.full((16,25,25),.7)
    assert reconcile_continuous_cores(models,image,np.arange(2),widths=np.array([1.5,1.4,1.4])).tolist()==[0,0]


def test_axial_drift_still_preserves_a_real_reference_valley():
    from senoquant.tabs.spots.models.rmp.compact3d import reconcile_continuous_cores
    models=[(np.array([5,10,10]),np.array([5.,2.,2.]),.6,.1),
            (np.array([9,12,11]),np.array([3.,2.,2.]),.8,.1)]
    image=np.full((16,25,25),.7);image[7]=.1
    assert reconcile_continuous_cores(models,image,np.arange(2),widths=np.array([1.5,1.4,1.4])).tolist()==[0,1]


def test_weak_terminal_copy_accounts_for_background_estimation_uncertainty():
    from senoquant.tabs.spots.models.rmp.compact3d import reconcile_continuous_cores
    models=[(np.array([16,10,10]),np.array([2.75,2.,2.]),.31,.16),
            (np.array([23,9,9]),np.array([1.12,1.5,1.7]),.054,.1705)]
    image=np.full((24,21,21),.16)
    image[16:]=np.array([.42,.39,.28,.20,.22,.20,.187,.211])[:,None,None]
    assert reconcile_continuous_cores(models,image,np.arange(2),widths=np.ones(3)*1.55,noise=.0006).tolist()==[0,0]


def test_true_terminal_axial_spot_with_deep_valley_is_not_joined():
    from senoquant.tabs.spots.models.rmp.compact3d import reconcile_continuous_cores
    models=[(np.array([16,10,10]),np.array([2.75,2.,2.]),.31,.16),
            (np.array([23,9,9]),np.array([1.12,1.5,1.7]),.054,.1705)]
    image=np.full((24,21,21),.16);image[16]=.42;image[23]=.211
    assert reconcile_continuous_cores(models,image,np.arange(2),widths=np.ones(3)*1.55,noise=.0006).tolist()==[0,1]


def test_genuine_spot_focused_on_last_plane_is_retained():
    zz,yy,xx=np.indices((24,41,41))
    image=np.exp(-.5*((zz-16)/1.5)**2-.5*((yy-20)/.8)**2-.5*((xx-10)/.8)**2)
    image+=.2*np.exp(-.5*((zz-23)/1.2)**2-.5*((yy-20)/.8)**2-.5*((xx-30)/.8)**2)
    labels,_=segment_compact3d(image,image,.025)
    assert labels[23,20,30]>0 and labels[16,20,10]>0
    assert labels[23,20,30]!=labels[16,20,10]


def test_terminal_background_uncertainty_cannot_erase_a_real_axial_valley():
    from senoquant.tabs.spots.models.rmp.compact3d import reconcile_continuous_cores
    models=[(np.array([16,10,10]),np.array([2.75,2.,2.]),.8,.1),
            (np.array([23,9,9]),np.array([1.12,1.5,1.7]),.05,.4)]
    image=np.full((24,21,21),.41);image[16]=.9;image[23]=.45
    assert reconcile_continuous_cores(models,image,np.arange(2),widths=np.ones(3)*1.55,noise=.0006).tolist()==[0,1]


def test_last_two_plane_onset_policy_uses_each_stack_depth():
    from senoquant.tabs.spots.models.rmp.compact3d import _filter_terminal_onsets
    for depth in (5,17,24,31):
        labels=np.zeros((depth,5,5),np.int32)
        labels[depth-2:,1,1]=2
        labels[-1,3,3]=3
        objects,removed=_filter_terminal_onsets(labels)
        assert objects==0 and removed==2 and not np.any(labels)


def test_last_two_plane_policy_keeps_an_earlier_spot_and_its_terminal_tail():
    from senoquant.tabs.spots.models.rmp.compact3d import _filter_terminal_onsets
    labels=np.zeros((24,5,5),np.int32)
    labels[19:,2,2]=7
    labels[22:,1,1]=9
    objects,removed=_filter_terminal_onsets(labels)
    assert objects==1 and removed==1 and np.all(labels[19:,2,2]==7)
    assert not np.any(labels==9)


def test_third_from_last_onset_is_outside_the_requested_exclusion():
    from senoquant.tabs.spots.models.rmp.compact3d import _filter_terminal_onsets
    labels=np.zeros((24,5,5),np.int32);labels[21:,2,2]=4
    objects,removed=_filter_terminal_onsets(labels)
    assert objects==1 and removed==0 and np.all(labels[21:,2,2]==4)


def test_terminal_onset_policy_is_explicit_for_one_or_two_plane_stacks():
    from senoquant.tabs.spots.models.rmp.compact3d import _filter_terminal_onsets
    for depth in (1,2):
        labels=np.ones((depth,3,3),np.int32)
        assert _filter_terminal_onsets(labels)==(0,1)
        assert not np.any(labels)


def test_one_voxel_shifted_response_recovers_the_same_reference_peak_at_cutoff():
    image=blob(20,20,.15)
    enhanced=np.zeros_like(image);enhanced[9,20,20]=.15
    labels,d=segment_compact3d(image,enhanced,.1)
    assert labels[8,20,20]>0 and d['aligned_response_seeds']>0


def test_alignment_cannot_borrow_a_stronger_neighbors_response():
    from senoquant.tabs.spots.models.rmp.compact3d import _align_response_scores
    points=np.array([[8,20,20],[8,20,21]])
    enhanced=np.zeros((17,41,41));enhanced[8,20,20]=.4;enhanced[8,20,21]=.08
    kept,added=_align_response_scores(points,np.array([True,False]),enhanced,.1)
    assert np.array_equal(kept,points[:1]) and added==0


def test_alignment_does_not_assign_an_ambiguous_shared_response_to_two_peaks():
    from senoquant.tabs.spots.models.rmp.compact3d import _align_response_scores
    points=np.array([[8,20,20],[8,20,22]])
    enhanced=np.zeros((17,41,41));enhanced[8,20,21]=.3
    kept,added=_align_response_scores(points,np.array([False,False]),enhanced,.1)
    assert len(kept)==0 and added==0
