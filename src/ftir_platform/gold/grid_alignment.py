"""Wavenumber grid checks and (only if ever needed) harmonization.

Phase 4 audit: all 3,056,640 Silver spectra share ONE grid (882 pts, 3996.3595 -> 1199.8601 cm^-1),
so Gold uses the native grid and performs NO interpolation (`grid="native"`). `harmonize()` exists
for future multi-instrument data and refuses to extrapolate.
"""

from __future__ import annotations

import hashlib

import numpy as np


def opus_axis(first: float, last: float, n_points: int) -> np.ndarray:
    """OPUS axis definition (validated equal to the HDF5 cube's stored axis)."""
    return np.linspace(first, last, n_points)


def grid_id(axis: np.ndarray) -> str:
    a = np.asarray(axis, dtype=np.float64)
    return hashlib.sha256(f"{a[0]!r}:{a[-1]!r}:{len(a)}".encode()).hexdigest()[:12]


def is_uniform(axis: np.ndarray, rtol: float = 1e-9) -> bool:
    d = np.diff(np.asarray(axis, dtype=np.float64))
    return bool(np.all(np.abs(d - d.mean()) <= rtol * abs(d.mean())))


def harmonize(y: np.ndarray, src_axis: np.ndarray, dst_axis: np.ndarray) -> np.ndarray:
    """Linear interpolation onto dst_axis. Raises if dst extends beyond src (no extrapolation)."""
    src = np.asarray(src_axis, dtype=np.float64)
    dst = np.asarray(dst_axis, dtype=np.float64)
    lo, hi = src.min(), src.max()
    if dst.min() < lo - 1e-9 or dst.max() > hi + 1e-9:
        raise ValueError(
            f"extrapolation refused: target [{dst.min()}, {dst.max()}] outside source [{lo}, {hi}]"
        )
    order = np.argsort(src)
    y2 = np.atleast_2d(np.asarray(y, dtype=np.float64))
    return np.vstack([np.interp(dst, src[order], row[order]) for row in y2])
