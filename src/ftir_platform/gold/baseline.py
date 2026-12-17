"""Baseline estimation (returns the BASELINE; callers subtract it into a NEW array).

- none:       zeros (control)
- asls:       Asymmetric Least Squares, Eilers & Boelens (2005). Minimizes
              sum w_i (y_i - z_i)^2 + lam * sum (Delta^2 z_i)^2 with w_i = p if y_i > z_i else 1-p.
              Solved per spectrum with a symmetric pentadiagonal banded solver (scipy solveh_banded).
- rubberband: lower convex hull of (wavenumber, absorbance), linearly interpolated.

All functions operate along the last axis, are deterministic, and never modify their input.
"""

from __future__ import annotations

import numpy as np
from scipy.linalg import solveh_banded


def _d2tD2_bands(n: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Main, 1st and 2nd off-diagonals of D'D for the second-difference operator D (n-2 x n)."""
    d0 = np.full(n, 6.0)
    d0[[0, -1]] = 1.0
    d0[[1, -2]] = 5.0
    d1 = np.full(n - 1, -4.0)
    d1[[0, -1]] = -2.0
    d2 = np.ones(n - 2)
    return d0, d1, d2


def asls(y: np.ndarray, lam: float = 1e6, p: float = 0.001, n_iter: int = 10) -> np.ndarray:
    y = np.asarray(y, dtype=np.float64)
    single = y.ndim == 1
    Y = np.atleast_2d(y)
    n = Y.shape[1]
    d0, d1, d2 = _d2tD2_bands(n)
    out = np.empty_like(Y)
    ab = np.zeros((3, n))
    for k in range(Y.shape[0]):
        yk = Y[k]
        w = np.ones(n)
        z = yk
        for _ in range(n_iter):
            ab[2] = w + lam * d0
            ab[1, 1:] = lam * d1
            ab[0, 2:] = lam * d2
            z = solveh_banded(ab, w * yk, lower=False, check_finite=False)
            w_new = np.where(yk > z, p, 1.0 - p)
            if np.array_equal(w_new, w):
                break
            w = w_new
        out[k] = z
    return out[0] if single else out


def rubberband(y: np.ndarray, axis: np.ndarray) -> np.ndarray:
    """Lower convex hull baseline. axis may be ascending or descending."""
    y = np.asarray(y, dtype=np.float64)
    single = y.ndim == 1
    Y = np.atleast_2d(y)
    x = np.asarray(axis, dtype=np.float64)
    order = np.argsort(x)
    xs = x[order]
    out = np.empty_like(Y)
    for k in range(Y.shape[0]):
        ys = Y[k, order]
        hull = []  # Andrew's monotone chain, lower hull
        for i in range(len(xs)):
            while len(hull) >= 2:
                i1, i2 = hull[-2], hull[-1]
                cross = (xs[i2] - xs[i1]) * (ys[i] - ys[i1]) - (ys[i2] - ys[i1]) * (xs[i] - xs[i1])
                if cross <= 0:
                    hull.pop()
                else:
                    break
            hull.append(i)
        base_sorted = np.interp(xs, xs[hull], ys[hull])
        out[k, order] = base_sorted
    return out[0] if single else out


def estimate_baseline(y: np.ndarray, axis: np.ndarray, cfg) -> np.ndarray:
    if cfg.method == "none":
        return np.zeros_like(np.asarray(y, dtype=np.float64))
    if cfg.method == "asls":
        return asls(y, lam=cfg.lam, p=cfg.p, n_iter=cfg.n_iter)
    if cfg.method == "rubberband":
        return rubberband(y, axis)
    raise ValueError(f"unknown baseline method {cfg.method}")
