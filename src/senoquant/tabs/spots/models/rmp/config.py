"""Configuration constants for the RMP spot detector."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


Array2D = np.ndarray
KernelShape = tuple[int, int]

# Numeric stability guard used in divisions/variance computations.
EPS = 1e-6

# Robust normalization controls for top-hat response scaling.
# Larger NOISE_FLOOR_SIGMA suppresses more low-level background.
NOISE_FLOOR_SIGMA = 0.5
# Lower bound on dynamic-range scaling relative to estimated noise.
MIN_SCALE_SIGMA = 4.5
# High percentile used to set bright-signal scale for [0, 1] normalization.
SIGNAL_SCALE_QUANTILE = 99.9

# If True, maxima are extracted from Laplacian response instead of raw enhanced image.
USE_LAPLACE_FOR_PEAKS = False

# Peak quality gates before watershed seeding.
# Relative to robust high-intensity scale; higher => fewer weak peaks.
PEAK_RELATIVE_INTENSITY_MIN = 0.025
# Relative local prominence (vs 3x3 local minimum); higher => fewer plateau peaks.
PEAK_RELATIVE_PROMINENCE_MIN = 0.05
# Center-bias multiplier in distance-weighted response.
# Higher => prefer component-center peaks over boundary peaks.
PEAK_COMPONENT_DISTANCE_WEIGHT = 0.0
# Hard center-distance gate (0..1 in each component).
# Higher => keep only deeper interior peaks.
PEAK_MIN_COMPONENT_DISTANCE_RATIO = 0.15

# Fixed sigma passed to BayesShrink wavelet denoising.
# Set to None for automatic sigma estimation.
WAVELET_SIGMA = None

# Tile size used by tiled top-hat execution.
RMP_TILE_CHUNK_SIZE: tuple[int, int] = (512, 512)

# Anisotropy detection and correction knobs (3D only).
# Peak sampling percentile for candidate spots used in anisotropy estimation.
ANISO_DETECT_PERCENTILE = 99.2
# Minimum accepted number of valid spot patches for a stable anisotropy estimate.
ANISO_MIN_SPOTS = 12
# Max number of brightest local maxima evaluated for anisotropy estimation.
ANISO_MAX_SPOTS = 256
# Half-size of local patch in z around each candidate spot.
ANISO_PATCH_RADIUS_Z = 3
# Half-size of local patch in y/x around each candidate spot.
ANISO_PATCH_RADIUS_XY = 3
# Ratio bounds around isotropy (sigma_z / sigma_xy) where no correction is applied.
ANISO_RATIO_LOW = 0.8
ANISO_RATIO_HIGH = 1.2
# Maximum IQR of per-spot anisotropy ratios; larger IQR => estimate considered unreliable.
ANISO_RATIO_IQR_MAX = 0.6
# Clamp bounds for z resampling factor during isotropization.
ANISO_Z_SCALE_MIN = 0.2
ANISO_Z_SCALE_MAX = 2


@dataclass(slots=True)
class RMPSettings:
    """Configuration for the RMP detector."""

    extraction_se_length: int = 6
    angle_spacing: int = 10
    auto_threshold: bool = False
    manual_threshold: float = 0.100
    enable_denoising: bool = True
    core_only: bool = True
    compact3d: bool = True


# Core segmentation: native-volume seeds and whole central-lobe boundaries, stopped at local background or ring troughs.
# These settings apply when RMPSettings.core_only is True. Legacy PEAK_* and
# ANISO_* settings remain available when core mode is disabled.
CORE_SMOOTH_SIGMA = 0.5
CORE_BACKGROUND_SIGMA = 3.0
CORE_SEED_SNR = 3.0
CORE_FRACTION = 0.05
CORE_BOUNDARY_SNR = 2.0
CORE_GROWTH_THRESHOLD_FRACTION = 0.25
CORE_VALLEY_FRACTION = 0.25
# A shallow lateral saddle can separate resolvable puncta. Keep axial tolerance.
CORE_LATERAL_VALLEY_FRACTION = 0.10
CORE_AXIAL_SEARCH_SIGMA = 3.0
CORE_LATERAL_SEARCH_SIGMA = 1.5
CORE_HALO_RADIUS_SIGMA = 16.0
CORE_HALO_PARENT_RATIO = 1.1
CORE_HALO_EXCESS_RATIO = 1.5
CORE_HALO_ENABLED = True

# Per-object measured width bounds prevent growth along tissue ridges.
CORE_EXTENT_SIGMA = 3.0
CORE_MIN_XY_CURVATURE_RATIO = 0.08

# Model uneven and partial halos rather than only complete symmetric rings.
CORE_HALO_BACKGROUND_QUANTILE = 75.0
CORE_HALO_SUPPORT_FRACTION = 0.5
