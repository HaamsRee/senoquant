# Cumulative RMP spot-detector validation

## Scope

This cumulative patch includes central-core segmentation, compact 3D instance
fitting, continuous-source axial reconciliation, cached parent-centered optical
ring classification, one-voxel owned-response matching, bounded slice-wise
wavelet concurrency, orientation micro-batching and even-kernel morphology
alignment. The optional execution overrides do not change scientific settings.

The runtime files are the exact validated local implementation, with tests
placed in the repository's matching spots/models test subtree. Defaults are
diameter 6, manual response threshold 0.100, Auto off, and both core options on.
The display label is **3D compact cores**.

## Regression evidence

The three new regression modules contain 91 standalone tests. They cover
threshold endpoints, faint real ring neighbors, coherent and incomplete rings,
thin tangential glints, asymmetric shoulders, independent 3D lobes, close lateral
pairs, real axial valleys, coordinate invariance, response ownership and
variable stack depths. They passed against both the staged and installed local
implementation before publication.

All 91 also passed from the GitHub checkout under pytest with a headless
numerical-module bootstrap on Python 3.11.18. A broader GUI/settings/batch
import-based run did not finish within the local 60-second guard and was
stopped. The full repository suite, global coverage gate and pinned uv/Python
development environment were not validated by this numerical check.

The explicit final-two-plane onset exclusion can remove genuine edge-onset
signals. It retains tails belonging to earlier identities; stacks with depth
one or two are empty in compact mode. This policy is distinct from an optical
artifact classifier.

## Native-volume checks

Selected cached microscopy volumes were tested separately from the synthetic
regressions. They are not a distributable, independently annotated ground-truth
dataset, and are not included in this public change.

- C167 lung, 24 x 1440 x 1920, diameter 6 / threshold .100: all three reported
  residual-fragment masks became empty; five checked nearby sources remained
  distinct. At diameter 5 / .150, two exact cursor positions were already absent
  and the remaining unwanted mask was removed.
- C167 image-wide preservation audit: 5,599/5,599 nonterminal compact fitted
  center checkpoints remained occupied. Across all planes, 5,639/5,640 remained;
  the exception was a terminal weak tail belonging to a removed noncompact
  identity. Checkpoints use previously retained fitted centers with lateral
  radii <=2.5 estimated PSF widths and lateral axis ratio <=1.5; several can
  belong to one identity. These are not counts of annotated biological spots.
- All 28 fully removed C167 baseline identities were reviewed in XY/XZ views.
  Output count changed from 5,192 to 5,162; that difference is not a biological
  false-positive estimate.
- Earlier C168 diameter-4/6 dim-spot, split-source, close-pair and terminal
  controls, A164 genuine-neighbor/ring controls, A185 Hippo/kidney controls and
  A186 .100/.065 halo/axial controls remained passing.

## Timing interpretation

Latest C167 cached segmentation-only runs took 16.26 s (diameter 6/.100) and
15.93 s (diameter 5/.150) on the validation workstation. They exclude loading,
upstream normalization/denoising/RMP, output writes and GUI work. These are not
matched speed comparisons or general speedup claims. Earlier matched and
end-to-end results must not be mixed with these segmentation-only numbers.

No exhaustive biological accuracy claim is made. Existing microscopy result
folders and separate DAPI post-processing were not rerun by package installation.
