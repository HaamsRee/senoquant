"""Shared denoising helpers for spot detectors."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import os
import warnings

import numpy as np
from .progress import spot_progress
from skimage.restoration import denoise_bilateral, denoise_wavelet

_ENV_WAVELET_WORKERS = "SENOQUANT_WAVELET_WORKERS"


def _available_ram_bytes() -> int | None:
    """Return currently available system RAM when psutil is available."""
    try:
        import psutil
        return int(psutil.virtual_memory().available)
    except Exception:
        return None


def _wavelet_workers(data: np.ndarray) -> int:
    """Choose a conservative worker count for independent z-plane wavelets."""
    if data.ndim != 3 or data.shape[0] <= 1:
        return 1
    override = os.getenv(_ENV_WAVELET_WORKERS, "").strip()
    if override:
        try:
            return max(1, min(int(override), int(data.shape[0])))
        except ValueError:
            warnings.warn(
                f"Invalid {_ENV_WAVELET_WORKERS}={override!r}; using Auto.",
                RuntimeWarning,
                stacklevel=2,
            )
    cpu = max(1, int(os.cpu_count() or 1))
    # Wavelet transforms are memory-bandwidth intensive. More than ~8 concurrent
    # 2k x 2k planes usually increases pressure without proportional speedup.
    workers = min(8, max(1, cpu // 3), int(data.shape[0]))
    available = _available_ram_bytes()
    if available is not None:
        plane_bytes = max(1, int(data.shape[1] * data.shape[2] * np.dtype(np.float32).itemsize))
        # Allow a generous 12x plane working-set per worker and keep 25% RAM free.
        ram_workers = max(1, int((available * 0.75) // max(plane_bytes * 12, 1)))
        workers = min(workers, ram_workers)
    return max(1, workers)


def _wavelet_plane(plane: np.ndarray, sigma_value: float | None) -> np.ndarray:
    return np.asarray(
        denoise_wavelet(
            plane,
            sigma=sigma_value,
            method="BayesShrink",
            mode="soft",
            rescale_sigma=True,
            channel_axis=None,
        ),
        dtype=np.float32,
    )


def wavelet_denoise_input(
    image: np.ndarray,
    *,
    enabled: bool,
    sigma: float | None = None,
) -> np.ndarray:
    """Optionally denoise image with a wavelet denoiser.

    For 3D z-first stacks each XY plane is scientifically independent. Auto
    therefore evaluates planes concurrently with a bounded thread pool while
    preserving the exact per-plane BayesShrink operation and z ordering.
    """
    if not enabled:
        return image.astype(np.float32, copy=False)
    data = image.astype(np.float32, copy=False)
    sigma_value = None if sigma is None else float(sigma)
    if sigma_value is not None and sigma_value <= 0:
        sigma_value = None
    if data.ndim == 3:
        out = np.empty_like(data, dtype=np.float32)
        workers = _wavelet_workers(data)
        if workers <= 1:
            for z in spot_progress(range(data.shape[0]), desc="Wavelet", unit="slice"):
                out[z] = _wavelet_plane(data[z], sigma_value)
            return out
        try:
            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="senoquant-wavelet") as pool:
                # executor.map preserves input order, so stack ordering is exact.
                for z, plane in enumerate(spot_progress(pool.map(
                    lambda p: _wavelet_plane(p, sigma_value),
                    (data[z] for z in range(data.shape[0])),
                ), total=data.shape[0], desc="Wavelet", unit="slice")):
                    out[z] = plane
            return out
        except Exception as exc:
            warnings.warn(
                f"Parallel wavelet denoising failed ({type(exc).__name__}: {exc}); retrying serially.",
                RuntimeWarning,
                stacklevel=2,
            )
            for z in spot_progress(range(data.shape[0]), desc="Wavelet", unit="slice"):
                out[z] = _wavelet_plane(data[z], sigma_value)
            return out

    return _wavelet_plane(data, sigma_value)


def bilateral_denoise_input(
    image: np.ndarray,
    *,
    enabled: bool,
    sigma_color: float = 0.12,
    sigma_spatial: float = 2.0,
) -> np.ndarray:
    """Optionally denoise image with bilateral filtering."""
    data = image.astype(np.float32, copy=False)
    if not enabled:
        return data
    if data.ndim == 2:
        return np.asarray(
            denoise_bilateral(
                data,
                sigma_color=float(sigma_color),
                sigma_spatial=float(sigma_spatial),
                channel_axis=None,
            ),
            dtype=np.float32,
        )
    if data.ndim == 3:
        out = np.empty_like(data, dtype=np.float32)
        for z in range(data.shape[0]):
            out[z] = np.asarray(
                denoise_bilateral(
                    data[z],
                    sigma_color=float(sigma_color),
                    sigma_spatial=float(sigma_spatial),
                    channel_axis=None,
                ),
                dtype=np.float32,
            )
        return out
    return data
