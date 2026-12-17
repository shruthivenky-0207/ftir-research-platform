"""Normalization with safe handling of zero-norm / constant spectra.

Returns (normalized, scale_info, ok_mask). Rows that cannot be normalized safely
(norm or std <= EPS, or non-finite input) are returned as NaN with ok_mask False,
so callers record a structured exception instead of emitting inf/NaN silently.
"""

from __future__ import annotations

import numpy as np

EPS = 1e-12


def normalize(x: np.ndarray, method: str) -> tuple[np.ndarray, dict, np.ndarray]:
    x = np.atleast_2d(np.asarray(x, dtype=np.float64))
    finite = np.isfinite(x).all(axis=1)
    if method == "none":
        return x.copy(), {"method": "none"}, finite
    if method == "l2":
        norm = np.sqrt(np.sum(np.where(np.isfinite(x), x, 0.0) ** 2, axis=1))
        ok = finite & (norm > EPS)
        out = np.full_like(x, np.nan)
        out[ok] = x[ok] / norm[ok, None]
        return out, {"method": "l2", "scale": norm}, ok
    if method == "snv":
        mean = np.nanmean(np.where(np.isfinite(x), x, np.nan), axis=1)
        std = np.nanstd(np.where(np.isfinite(x), x, np.nan), axis=1)
        ok = finite & (std > EPS)
        out = np.full_like(x, np.nan)
        out[ok] = (x[ok] - mean[ok, None]) / std[ok, None]
        return out, {"method": "snv", "offset": mean, "scale": std}, ok
    raise ValueError(f"unknown normalization {method}")
