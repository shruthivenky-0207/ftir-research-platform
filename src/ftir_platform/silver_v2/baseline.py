"""Exact reproductions of the EXISTING quality detectors, on plain arrays (the evaluation baseline).

1. Silver v1 per-spectrum flags        src/ftir_platform/silver.py::_qc_flags (vectorized here)
2. Gold QC status + flags               src/ftir_platform/gold/spectral_qc.py::spectrum_metrics/classify
                                        (imported and used unchanged)
3. Dashboard anomaly scores             dashboard/intelligence/anomaly.py::score  (robust, pca, spatial)
                                        ported from SpectralSet to (Y, rows, cols); the spatial method's
                                        per-pixel Python loop is vectorized with a NaN-padded stack.

Equivalence with the originals is asserted in tests/silver_v2/test_baseline_equivalence.py.
"""

from __future__ import annotations

import numpy as np

from ..silver import AB_HIGH, AB_LOW

MAD_K = 1.4826
FIT_PERCENTILE = 95
EPS_FRAC = 1e-6

V1_FLAGS = ("NONFINITE_VALUES", "AB_ABOVE_2_5", "AB_BELOW_NEG_0_1", "NONPOSITIVE_SINGLE_CHANNEL")


# --------------------------------------------------------------------------- 1. Silver v1 flags
def v1_flags(ab: np.ndarray, sm: np.ndarray, rf: np.ndarray) -> list[list[str]]:
    """Identical output to [silver._qc_flags(ab[i], sm[i], rf[i]) for i in range(n)]."""
    nonfinite = ~(np.isfinite(ab).all(1) & np.isfinite(sm).all(1) & np.isfinite(rf).all(1))
    with np.errstate(all="ignore"), _quiet():
        hi = np.nanmax(ab, axis=1) > AB_HIGH
        lo = np.nanmin(ab, axis=1) < AB_LOW
    nonpos = (sm <= 0).any(1) | (rf <= 0).any(1)
    cols = (nonfinite, hi, lo, nonpos)
    return [[f for f, m in zip(V1_FLAGS, c, strict=True) if m] for c in zip(*cols, strict=True)]


class _quiet:
    """Silence 'All-NaN slice' RuntimeWarnings exactly where v1 would also have produced NaN."""

    def __enter__(self):
        import warnings

        self._w = warnings.catch_warnings()
        self._w.__enter__()
        warnings.simplefilter("ignore", RuntimeWarning)

    def __exit__(self, *a):
        return self._w.__exit__(*a)


# --------------------------------------------------------------------------- 3. dashboard anomaly
def robust_scale(Y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Per-wavenumber median and floored 1.4826*MAD over the AB-complete spectra of a tile."""
    Y = np.asarray(Y, dtype=np.float64)
    return _robust_scale(Y[np.isfinite(Y).all(axis=1)])


def nanmedian_lastaxis(x: np.ndarray) -> np.ndarray:
    """np.nanmedian(x, axis=-1, keepdims=True) via one sort (NaN sort last); NaN where all-NaN."""
    s = np.sort(x, axis=-1)
    c = np.isfinite(s).sum(axis=-1, keepdims=True)
    lo = np.take_along_axis(s, np.maximum((c - 1) // 2, 0), -1)
    hi = np.take_along_axis(s, np.minimum(c // 2, s.shape[-1] - 1), -1)
    hi = np.where(c % 2 == 1, lo, hi)
    return np.where(c > 0, (lo + hi) / 2, np.nan)


def _robust_scale(Z: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    med = np.median(Z, axis=0)
    mad = MAD_K * np.median(np.abs(Z - med), axis=0)
    floor = EPS_FRAC * max(float(np.median(np.abs(Z))), 1e-12)
    return med, np.maximum(mad, floor)


def robust_z_of(scores: np.ndarray) -> np.ndarray:
    ok = np.isfinite(scores)
    out = np.full_like(scores, np.nan, dtype=np.float64)
    if ok.sum() < 3:
        return out
    m = np.median(scores[ok])
    mad = MAD_K * np.median(np.abs(scores[ok] - m))
    out[ok] = (scores[ok] - m) / (mad if mad > 0 else 1e-12)
    return out


def neighbour_stack(Y: np.ndarray, ok: np.ndarray, rows, cols, size: int = 3) -> np.ndarray:
    """(n_offsets, n, p) neighbour spectra in a size x size window (centre excluded); NaN where the
    neighbour is outside the image, unmeasured, or not a complete spectrum."""
    rows = np.asarray(rows, dtype=np.int64)
    cols = np.asarray(cols, dtype=np.int64)
    n, p = Y.shape
    R, C = int(rows.max()) + 1, int(cols.max()) + 1
    h = size // 2
    grid = np.full((R + 2 * h, C + 2 * h), -1, dtype=np.int64)
    grid[rows + h, cols + h] = np.arange(n)
    Yn = np.vstack([np.where(ok[:, None], Y, np.nan), np.full((1, p), np.nan)])  # row n = missing
    out = []
    for dr in range(-h, h + 1):
        for dc in range(-h, h + 1):
            if dr == 0 and dc == 0:
                continue
            j = grid[rows + h + dr, cols + h + dc]
            out.append(Yn[np.where(j >= 0, j, n)])
    return np.stack(out)


def masked_median(stack: np.ndarray, count: np.ndarray) -> np.ndarray:
    """Median over axis 0 ignoring NaN rows, given the per-column count of finite rows.

    np.sort places NaN last, so the valid values are the first `count` entries; the result equals
    np.median of the valid set (same middle elements, same (a + b) / 2), but is ~4x faster than
    np.nanmedian on (8, 1024, 882) stacks.
    """
    s = np.sort(stack, axis=0)
    c = count[:, None]
    lo = np.take_along_axis(s, ((c - 1) // 2)[None].repeat(s.shape[2], -1), 0)[0]
    hi = np.take_along_axis(s, (c // 2)[None].repeat(s.shape[2], -1), 0)[0]
    return np.where(c % 2 == 1, lo, (lo + hi) / 2)


def spatial_reference(Y: np.ndarray, rows, cols, size: int = 3):
    """(stack, count, ref): neighbour stack, complete-neighbour count and neighbour-median reference
    (NaN where < 3 complete neighbours), exactly as the dashboard spatial method defines them."""
    Y = np.asarray(Y, dtype=np.float64)
    ok = np.isfinite(Y).all(axis=1)
    nb = neighbour_stack(Y, ok, rows, cols, size)
    cnt = np.isfinite(nb[:, :, 0]).sum(axis=0)
    use = ok & (cnt >= 3)
    ref = np.full(Y.shape, np.nan)
    ref[use] = masked_median(nb[:, use, :], cnt[use])
    return nb, cnt, ref


def dashboard_score(Y: np.ndarray, rows=None, cols=None, method: str = "robust", *, k: int = 5,
                    size: int = 3, threshold: float = 3.5, shape_only: bool = False,
                    spatial=None, scale=None) -> dict:  # fmt: skip
    """Same scores / robust z / flags as dashboard.intelligence.anomaly.score on one tile.

    Y: (n, p) absorbance as recorded. rows/cols: recorded pixel positions (spatial method only).
    spatial: optional spatial_reference(Y, rows, cols, size) result to reuse (shape_only=False only).
    scale: optional robust_scale(Y) result (med, scale) to reuse (shape_only=False only).
    """
    Y = np.array(Y, dtype=np.float64, copy=True)
    n, p = Y.shape
    ok = np.isfinite(Y).all(axis=1)
    if shape_only:
        nrm = np.linalg.norm(np.where(ok[:, None], Y, 0.0), axis=1)
        ok &= nrm > 0
        Y[ok] = Y[ok] / nrm[ok, None]
    if ok.sum() < 10:
        raise ValueError("fewer than 10 complete spectra: anomaly scores would not be meaningful")
    scores = np.full(n, np.nan)
    Z = Y[ok]
    med, scale = scale if (scale is not None and not shape_only) else _robust_scale(Z)
    notes = []
    if method == "robust":
        scores[ok] = np.sqrt(np.mean(((Z - med) / scale) ** 2, axis=1))
    elif method == "pca":
        k = int(max(1, min(k, min(Z.shape) - 2)))
        rd = np.sqrt(np.mean(((Z - med) / scale) ** 2, axis=1))
        fit = rd <= np.percentile(rd, FIT_PERCENTILE)
        mu = Z[fit].mean(axis=0)
        _, S, Vt = np.linalg.svd(Z[fit] - mu, full_matrices=False)
        V = Vt[:k]
        res = Z - ((Z - mu) @ V.T @ V + mu)
        rms = np.sqrt(np.mean(res**2, axis=1))
        sigma = float(np.median(rms[fit])) or 1e-12
        scores[ok] = rms / sigma
        var = S**2 / np.sum(S**2)
        notes.append(f"pca k={k} fit_n={int(fit.sum())} explained={100 * var[:k].sum():.2f}%")
    elif method == "spatial":
        if rows is None or cols is None:
            raise ValueError("spatial method needs pixel coordinates")
        if spatial is not None and not shape_only:
            _, cnt, full_ref = spatial
            use = ok & (cnt >= 3)
            ref = full_ref[use]
        else:
            nb = neighbour_stack(Y, ok, rows, cols, size)
            cnt = np.isfinite(nb[:, :, 0]).sum(axis=0)
            use = ok & (cnt >= 3)
            ref = masked_median(nb[:, use, :], cnt[use])
        scores[use] = np.sqrt(np.mean(((Y[use] - ref) / scale) ** 2, axis=1))
        notes += [f"pixel index {i}: fewer than 3 complete neighbours, not scored"
                  for i in np.where(ok & ~use)[0]]  # fmt: skip
    else:
        raise ValueError(f"unknown method {method}")
    rz = robust_z_of(scores)
    return {
        "method": method,
        "score": scores,
        "robust_z": rz,
        "flagged": np.nan_to_num(rz, nan=-np.inf) > threshold,
        "notes": notes,
    }
