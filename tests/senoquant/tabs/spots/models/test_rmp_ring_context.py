"""Parent-ring context must reject fragments without distance-only deletion."""
import numpy as np
from senoquant.tabs.spots.models.rmp.ring_context import reject_parent_ring_fragments
from senoquant.tabs.spots.models.rmp.compact3d import reject_flat_ring_models

Z,Y,X=np.indices((19,51,51));CY=CX=25
R=np.hypot(Y-CY,X-CX);T=np.arctan2(Y-CY,X-CX)

def model(z,y,x,amp):return (np.array([z,y,x],float),np.array([2.,1.6,1.6]),amp,0.)
def spot(z,y,x,amp):return amp*np.exp(-.5*((Z-z)**2/1.2**2+(Y-y)**2/.75**2+(X-x)**2/.75**2))
def scene(ring=True):
 a=spot(7,CY,CX,1.)
 if ring:a+=.12*np.exp(-.5*((R-8)/.8)**2)*np.exp(-.5*((Z-13)/2)**2)*(1+.15*np.cos(6*T))
 return a

def test_compact_ring_fragment_rejected_with_3d_parent_context():
 m=[model(7,CY,CX,1.),model(13,CY,CX+8,.12)]
 assert len(reject_flat_ring_models(m,np.ones(3)))==2
 kept,d=reject_parent_ring_fragments(m,scene(),np.ones(3),.001)
 assert len(kept)==1 and d['fragments_rejected']==1

def test_weak_true_neighbor_on_ring_is_retained():
 m=[model(7,CY,CX,1.),model(13,CY,CX+8,.04)]
 kept,d=reject_parent_ring_fragments(m,scene()+spot(13,CY,CX+8,.04),np.ones(3),.001)
 assert len(kept)==2 and d['fragments_rejected']==0

def test_true_neighbor_without_annulus_is_retained():
 m=[model(7,CY,CX,1.),model(13,CY,CX+8,.04)]
 kept,_=reject_parent_ring_fragments(m,scene(False)+spot(13,CY,CX+8,.04),np.ones(3),.001)
 assert len(kept)==2

def test_neighbor_off_ring_is_retained():
 m=[model(7,CY,CX,1.),model(13,CY,CX+13,.04)]
 kept,_=reject_parent_ring_fragments(m,scene()+spot(13,CY,CX+13,.04),np.ones(3),.001)
 assert len(kept)==2

def test_single_plane_annulus_is_insufficient_3d_evidence():
 a=scene(False);a[13]+=.12*np.exp(-.5*((R[13]-8)/.8)**2)
 m=[model(7,CY,CX,1.),model(13,CY,CX+8,.12)]
 assert len(reject_parent_ring_fragments(m,a,np.ones(3),.001)[0])==2

def test_parent_profile_is_reused_for_multiple_fragments():
 m=[model(7,CY,CX,1.),model(13,CY,CX+8,.12),model(13,CY+8,CX,.12),model(13,CY,CX-8,.12)]
 kept,d=reject_parent_ring_fragments(m,scene(),np.ones(3),.001)
 assert len(kept)==1 and d['parents_profiled']==1 and d['polar_planes_sampled']==3

def test_shifted_scene_uses_no_specimen_coordinates():
 from scipy.ndimage import shift
 m=[model(7,CY+3,CX-4,1.),model(13,CY+3,CX+4,.12)]
 kept,_=reject_parent_ring_fragments(m,shift(scene(),(0,3,-4),order=0),np.ones(3),.001)
 assert len(kept)==1

def test_partial_edge_annulus_does_not_delete_neighbor():
 from scipy.ndimage import shift
 a=shift(scene(),(0,-24,-24),order=0);m=[model(7,1,1,1.),model(13,1,9,.12)]
 assert len(reject_parent_ring_fragments(m,a,np.ones(3),.001)[0])==2

def test_thin_tangential_bump_on_supported_ring_is_rejected():
    # A broad arc can produce a compact-looking, one-plane label at its crest.
    bump=.025*np.exp(-.5*((Z-13)/.55)**2)*np.exp(-.5*((R-8)/.7)**2)*np.exp(-.5*(np.angle(np.exp(1j*T))/.30)**2)
    a=scene()+bump+.2
    m=[model(7,CY,CX,1.),(np.array([13,CY,CX+8.]),np.array([1.1,3.2,.88]),.025,.2)]
    kept,d=reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)
    assert len(kept)==1 and d['fragments_rejected']==1


def test_strong_real_neighbor_is_not_rejected_for_elongated_shape():
    a=scene()+spot(13,CY,CX+8,.25)+.2
    m=[model(7,CY,CX,1.),(np.array([13,CY,CX+8.]),np.array([1.1,3.2,.88]),.25,.2)]
    assert len(reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)[0])==2


def test_small_isotropic_neighbor_is_not_rejected_for_one_plane_extent():
    a=scene()+spot(13,CY,CX+8,.04)+.2
    m=[model(7,CY,CX,1.),(np.array([13,CY,CX+8.]),np.array([1.1,.88,.88]),.04,.2)]
    assert len(reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)[0])==2


def test_round_single_plane_glint_on_3d_ring_is_rejected():
    bump=spot(13,CY,CX+8,.04)*np.exp(-.5*((Z-13)/.35)**2)
    a=scene()+bump+.2
    m=[model(7,CY,CX,1.),(np.array([13,CY,CX+8.]),np.array([1.1,1.0,1.0]),.04,.2)]
    kept,d=reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)
    assert len(kept)==1 and d['axial_excess_rejections']==1


def test_round_small_mask_with_true_axial_signal_is_retained():
    a=scene()+spot(13,CY,CX+8,.04)+.2
    m=[model(7,CY,CX,1.),(np.array([13,CY,CX+8.]),np.array([1.1,1.0,1.0]),.04,.2)]
    kept,d=reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)
    assert len(kept)==2


def test_context_only_parent_can_reject_ring_but_not_create_labels():
    m=[model(13,CY,CX+8,.12)]
    kept,d=reject_parent_ring_fragments(m,scene(),np.ones(3),.001,parent_anchors=np.array([[7,CY,CX]]))
    assert len(kept)==0 and d['context_only_parents']==1 and d['fragments_rejected']==1


def test_context_only_parent_cannot_create_output_without_candidate():
    kept,d=reject_parent_ring_fragments([],scene(),np.ones(3),.001,parent_anchors=np.array([[7,CY,CX]]))
    assert kept==[] and d['fragments_rejected']==0


def broad_ring_scene(radial=False, amplitude=.04):
    sy,sx=(.8,3.5) if radial else (3.5,.8)
    offset=10 if radial else 8
    bump=amplitude*np.exp(-.5*((Z-13)/.7)**2-.5*((Y-CY)/sy)**2-.5*((X-CX-offset)/sx)**2)
    radius=np.array([2.,1.6*sy,1.6*sx])
    models=[model(7,CY,CX,1.),(np.array([13,CY,CX+offset],float),radius,amplitude,.2)]
    return scene()+bump+.2,models


def test_tangential_line_with_non_thin_fit_is_rejected():
    a,m=broad_ring_scene()
    kept,d=reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)
    assert len(kept)==1 and d['broad_lobe_rejections']==1


def test_radial_line_on_supported_ring_is_rejected():
    a,m=broad_ring_scene(radial=True)
    kept,d=reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)
    assert len(kept)==1 and d['broad_lobe_rejections']==1


def test_long_oval_on_supported_ring_is_rejected():
    a,m=broad_ring_scene()
    m[1]=(m[1][0],np.array([2.,5.6,2.8]),m[1][2],m[1][3])
    kept,d=reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)
    assert len(kept)==1 and d['broad_lobe_rejections']==1


def test_broad_fit_with_independently_compact_excess_survives():
    _,m=broad_ring_scene()
    a=scene()+spot(13,CY,CX+8,.08)+.2
    assert len(reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)[0])==2


def test_strong_broad_independent_excess_survives():
    a,m=broad_ring_scene(amplitude=.4)
    assert len(reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)[0])==2


def test_broad_signal_without_ring_is_not_shape_filtered():
    a,m=broad_ring_scene()
    a-=scene()-scene(False)
    assert len(reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)[0])==2


def test_broad_lobe_psf_check_reused_between_parents():
    a,m=broad_ring_scene()
    m.insert(1,model(8,CY,CX,1.))
    _,d=reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)
    assert d['broad_lobe_checks']==1


def test_broad_ring_decision_is_invariant_to_lateral_axis_swap():
    a,m=broad_ring_scene()
    swapped=[(c[[0,2,1]],r[[0,2,1]],amp,base) for c,r,amp,base in m]
    kept,_=reject_parent_ring_fragments(swapped,a.transpose(0,2,1),np.ones(3)*1.4,.001)
    assert len(kept)==1


def test_broad_signal_at_axial_boundary_remains_conservative():
    from scipy.ndimage import shift
    a,m=broad_ring_scene()
    shifted=[(c-np.array([13,0,0]),r,amp,base) for c,r,amp,base in m]
    shifted[0]=(np.array([0,CY,CX]),m[0][1],1.,0.)
    a=shift(a,(-13,0,0),order=0,mode='nearest')
    assert len(reject_parent_ring_fragments(shifted,a,np.ones(3)*1.4,.001)[0])==2


def shoulder_scene(real_point=False, amplitude=.2):
    parent=np.array([9.,25.,20.]);child=np.array([11.,25.,25.])
    source=.3*np.exp(-.5*((Z-parent[0])/1.4)**2-.5*((Y-25)/.8)**2-.5*((X-20)/.8)**2)
    if real_point:
        signal=amplitude*np.exp(-.5*((Z-11)/1.4)**2-.5*((Y-25)/.8)**2-.5*((X-25)/.8)**2)
    else:
        # An uneven optical shoulder has a bright crest but lacks a closed lobe.
        profile=np.interp(X,[18,20,21,22,23,24,25,26,27,28,30],
                          [0,.12,.17,.16,.15,.16,.20,.17,.09,.03,0])
        signal=profile*np.exp(-.5*((Z-11)/1.4)**2-.5*((Y-25)/.8)**2)
    models=[(parent,np.array([2.8,1.6,1.6]),.3,.05),
            (child,np.array([2.8,1.6,5.6]),amplitude,.05)]
    return .05+source+signal,models


def test_bright_elongated_shoulder_crest_is_rejected_without_brightness_escape():
    a,m=shoulder_scene()
    kept,d=reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)
    assert len(kept)==1 and d['shoulder_rejections']==1


def test_weak_real_neighbor_with_broad_fit_keeps_independent_lobe():
    a,m=shoulder_scene(real_point=True,amplitude=.04)
    kept,_=reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)
    assert len(kept)==2


def test_bright_real_neighbor_is_not_deleted_for_fitted_elongation():
    a,m=shoulder_scene(real_point=True)
    assert len(reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)[0])==2


def test_symmetric_elongated_real_signal_beside_source_is_retained():
    a,m=shoulder_scene(real_point=True)
    a-=.2*np.exp(-.5*((Z-11)/1.4)**2-.5*((Y-25)/.8)**2-.5*((X-25)/.8)**2)
    a+=.2*np.exp(-.5*((Z-11)/1.4)**2-.5*((Y-25)/.8)**2-.5*((X-25)/2.5)**2)
    assert len(reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)[0])==2


def test_elongated_shoulder_is_invariant_to_axis_swap():
    a,m=shoulder_scene()
    swapped=[(c[[0,2,1]],r[[0,2,1]],amp,base) for c,r,amp,base in m]
    kept,d=reject_parent_ring_fragments(swapped,a.transpose(0,2,1),np.ones(3)*1.4,.001)
    assert len(kept)==1 and d['shoulder_rejections']==1


def test_elongated_shoulder_is_invariant_to_translation():
    from scipy.ndimage import shift
    a,m=shoulder_scene();delta=np.array([0,3,-4])
    moved=[(c+delta,r,amp,base) for c,r,amp,base in m]
    assert len(reject_parent_ring_fragments(moved,shift(a,delta,order=0),np.ones(3)*1.4,.001)[0])==1


def test_elongated_signal_without_attached_stronger_source_is_retained():
    a,m=shoulder_scene()
    assert len(reject_parent_ring_fragments(m[1:],a,np.ones(3)*1.4,.001)[0])==1


def test_isolated_axial_source_does_not_remove_a_lateral_real_neighbor():
    a,m=shoulder_scene(real_point=True,amplitude=.04)
    m[0]=(m[0][0]-[7,0,0],m[0][1],m[0][2],m[0][3])
    assert len(reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)[0])==2


def contaminated_annulus(point=True,one_plane=False):
    a=scene()+.2
    # Brighter structures on the opposite annulus inflate a global percentile.
    a+=.35*np.exp(-.5*((R-8)/1.)**2)*np.exp(-.5*((Z-13)/2)**2)*(np.cos(T)<0)
    if point:
        bump=spot(13,CY,CX+8,.18)
        if one_plane:bump*=np.exp(-.5*((Z-13)/.25)**2)
        a+=bump
    return a,[model(7,CY,CX,1.),model(13,CY,CX+8,.18)]


def test_local_3d_point_survives_contaminated_parent_annular_percentile():
    a,m=contaminated_annulus()
    kept,d=reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)
    assert len(kept)==2 and d['local_lobe_protections']>0


def test_broad_fit_does_not_hide_a_true_local_3d_point():
    a,m=contaminated_annulus()
    m[1]=(m[1][0],np.array([2.,5.6,2.8]),m[1][2],m[1][3])
    kept,d=reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)
    assert len(kept)==2 and d['local_lobe_protections']>0


def test_bright_one_plane_glint_does_not_gain_local_3d_protection():
    a,m=contaminated_annulus(one_plane=True)
    assert len(reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)[0])==1


def test_plain_ring_does_not_gain_local_3d_point_protection():
    a,m=contaminated_annulus(point=False)
    assert len(reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)[0])==1


def test_real_point_with_one_plane_fit_phase_still_has_3d_support():
    a,m=contaminated_annulus()
    m[1]=(m[1][0]+[1,0,0],m[1][1],m[1][2],m[1][3])
    kept,d=reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)
    assert len(kept)==2 and d['local_lobe_protections']>0


def test_one_plane_fit_phase_does_not_rescue_a_halo_glint():
    a,m=contaminated_annulus(one_plane=True)
    m[1]=(m[1][0]+[1,0,0],m[1][1],m[1][2],m[1][3])
    assert len(reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)[0])==1


def test_adjacent_plane_support_allows_measured_noise_uncertainty():
    a,m=contaminated_annulus()
    kept,d=reject_parent_ring_fragments(m,a,np.ones(3)*1.6,.001)
    assert len(kept)==2 and d['local_lobe_protections']>0


def occluded_crest_scene(two_planes=True,real_point=False):
    a=scene(False)+.2
    annulus=scene()-scene(False)
    a[14]+=annulus[14]
    if two_planes:a[15]+=annulus[15]
    a[13]+=.12*np.exp(-.5*(R[13]/10)**2)
    a[13]+=.03*np.exp(-.5*((Y[13]-CY)/3.5)**2-.5*((X[13]-CX-8)/.8)**2)
    if real_point:a+=spot(13,CY,CX+8,.08)
    models=[model(7,CY,CX,1.),(np.array([13,CY,CX+8.]),np.array([1.1,5.6,1.4]),.03,.2)]
    return a,models


def test_thin_ridge_on_occluded_ring_uses_two_observed_neighbor_planes():
    a,m=occluded_crest_scene()
    kept,d=reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)
    assert len(kept)==1 and d['thin_ridge_ring_rejections']==1


def test_one_neighbor_ring_plane_cannot_delete_an_occluded_crest():
    a,m=occluded_crest_scene(two_planes=False)
    assert len(reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)[0])==2


def test_real_3d_neighbor_survives_occluded_ring_context():
    a,m=occluded_crest_scene(real_point=True)
    assert len(reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)[0])==2


def test_moderately_thin_ridge_still_needs_observed_neighbor_rings():
    a,m=occluded_crest_scene()
    m[1]=(m[1][0],np.array([1.6,3.6,1.1]),m[1][2],m[1][3])
    kept,d=reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)
    assert len(kept)==1 and d['thin_ridge_ring_rejections']==1


def test_moderately_thin_ridge_with_only_one_ring_plane_is_retained():
    a,m=occluded_crest_scene(two_planes=False)
    m[1]=(m[1][0],np.array([1.6,3.6,1.1]),m[1][2],m[1][3])
    assert len(reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)[0])==2


def test_moderately_thin_ridge_rejection_is_axis_invariant():
    a,m=occluded_crest_scene()
    m[1]=(m[1][0],np.array([1.6,3.6,1.1]),m[1][2],m[1][3])
    swapped=[(c[[0,2,1]],r[[0,2,1]],amp,base) for c,r,amp,base in m]
    assert len(reject_parent_ring_fragments(swapped,a.transpose(0,2,1),np.ones(3)*1.4,.001)[0])==1


def test_radial_elongation_is_not_tangential_ring_evidence():
    a,m=occluded_crest_scene()
    m[1]=(m[1][0],np.array([1.6,1.1,3.6]),m[1][2],m[1][3])
    assert len(reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)[0])==2


def test_moderately_elongated_attached_shoulder_is_reviewed():
    a,m=shoulder_scene()
    m[1]=(m[1][0],np.array([2.8,1.6,3.4]),m[1][2],m[1][3])
    kept,d=reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)
    assert len(kept)==1 and d['shoulder_rejections']==1


def test_round_fit_does_not_get_new_moderate_shoulder_veto():
    a,m=shoulder_scene()
    m[1]=(m[1][0],np.array([2.8,3.4,3.4]),m[1][2],m[1][3])
    assert len(reject_parent_ring_fragments(m,a,np.ones(3)*1.4,.001)[0])==2
