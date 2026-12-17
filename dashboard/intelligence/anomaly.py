"""Exploratory spectral anomaly scores on ONE tile (a comparable population: same instrument file, same axis).

Methods (all deterministic, numpy only):
  robust   - robust spectral distance: z_ij = (y_ij - median_j) / (1.4826 · MAD_j + ε); score_i = sqrt(mean_j z_ij²)
  pca      - PCA reconstruction error: fit the mean and k components (SVD) on the inlier population (robust
             distance ≤ 95th percentile, so a few strong outliers cannot define the subspace), reconstruct EVERY
             spectrum; score_i = RMS residual_i / median RMS residual of the fitted spectra (1 ≈ typical pixel)
  spatial  - spatial neighbourhood deviation: reference = median of the measured neighbours in a size×size
             window; z_ij = (y_ij − ref_ij) / (1.4826 · MAD_j + ε); score_i = sqrt(mean_j z_ij²)
Flagging: robust z of the scores, (score − median(score)) / (1.4826 · MAD(score)) > threshold (default 3.5).
Ranking: score descending, ties broken by pixel index ascending.
Only complete spectra (no missing points) are scored; others are listed as 'not scored'. Scores are measurements
of how different a spectrum is from its population; they are NOT probabilities and NOT material identifications.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from data.spectral_adapter import SpectralSet

from .hyperspectral import index_grid

MAD_K = 1.4826
FIT_PERCENTILE = (
    95  # PCA components are fitted on spectra with robust distance at or below this percentile
)
EPS_FRAC = (
    1e-6  # floor on MAD as a fraction of the tile's median absolute value (avoids divide-by-zero)
)
METHODS = {
    "robust": "Robust spectral distance",
    "pca": "PCA reconstruction error",
    "spatial": "Spatial neighbourhood deviation",
}
BANDS = [(1150, 1300), (1300, 1500), (1500, 1800), (1800, 2250), (2250, 2450), (2450, 2800), (2800, 3100),
         (3100, 3700), (3700, 4000)]  # fmt: skip
BAND_NAMES = {(2800, 3100): "C–H stretch", (3100, 3700): "O–H / N–H (broad)", (2250, 2450): "CO₂ region",
              (1500, 1800): "C=O / aromatic", (1150, 1300): "filter edge (≤ 1300)", (1300, 1500): "CH₂/CH₃ bend / fingerprint",
              (1800, 2250): "quiet region", (2450, 2800): "between bands", (3700, 4000): "high-wavenumber end"}  # fmt: skip


@dataclass
class AnomalyResult:
    method: str
    params: dict
    scores: np.ndarray  # (n,) NaN where not scored
    robust_z: np.ndarray  # (n,) robust z of the score
    flagged: np.ndarray  # bool (n,)
    contributions: (
        np.ndarray
    )  # (n, p) per-point squared deviation (sums to n_points · score² per row)
    reference: np.ndarray  # (n, p) reference spectrum used for each pixel
    not_scored: list[int] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def ranking(self) -> np.ndarray:
        ok = np.where(np.isfinite(self.scores))[0]
        return ok[np.lexsort((ok, -self.scores[ok]))]


def _prepare(s: SpectralSet, shape_only: bool) -> tuple[np.ndarray, np.ndarray]:
    if s.value_kind != "absorbance":
        raise ValueError("anomaly scoring is defined on absorbance spectra")
    Y = np.array(s.spectra, dtype=np.float64, copy=True)
    if Y.shape[1] != s.axis.size:
        raise ValueError("spectra are not aligned to the axis")
    ok = np.isfinite(Y).all(axis=1)
    if shape_only:
        nrm = np.linalg.norm(np.where(ok[:, None], Y, 0.0), axis=1)
        ok &= nrm > 0
        Y[ok] = Y[ok] / nrm[ok, None]
    return Y, ok


def _robust_scale(Z: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    med = np.median(Z, axis=0)
    mad = MAD_K * np.median(np.abs(Z - med), axis=0)
    floor = EPS_FRAC * max(float(np.median(np.abs(Z))), 1e-12)
    return med, np.maximum(mad, floor)


def robust_z_of(scores: np.ndarray) -> np.ndarray:
    ok = np.isfinite(scores)
    out = np.full_like(scores, np.nan)
    if ok.sum() < 3:
        return out
    m = np.median(scores[ok])
    mad = MAD_K * np.median(np.abs(scores[ok] - m))
    out[ok] = (scores[ok] - m) / (mad if mad > 0 else 1e-12)
    return out


def score(s: SpectralSet, method: str = "robust", *, k: int = 5, size: int = 3, threshold: float = 3.5,
          shape_only: bool = False) -> AnomalyResult:  # fmt: skip
    if method not in METHODS:
        raise ValueError(f"unknown method {method}")
    Y, ok = _prepare(s, shape_only)
    n, p = Y.shape
    if ok.sum() < 10:
        raise ValueError("fewer than 10 complete spectra: anomaly scores would not be meaningful")
    scores = np.full(n, np.nan)
    contrib = np.full((n, p), np.nan)
    ref = np.full((n, p), np.nan)
    notes = []
    Z = Y[ok]
    med, scale = _robust_scale(Z)
    if method == "robust":
        z = (Z - med) / scale
        scores[ok] = np.sqrt(np.mean(z**2, axis=1))
        contrib[ok] = z**2
        ref[ok] = med
    elif method == "pca":
        k = int(max(1, min(k, min(Z.shape) - 2)))
        rd = np.sqrt(np.mean(((Z - med) / scale) ** 2, axis=1))
        fit = rd <= np.percentile(
            rd, FIT_PERCENTILE
        )  # fit on inliers so outliers cannot define the subspace
        mu = Z[fit].mean(axis=0)
        U, S, Vt = np.linalg.svd(Z[fit] - mu, full_matrices=False)
        V = Vt[:k]
        R = (Z - mu) @ V.T @ V + mu
        res = Z - R
        rms = np.sqrt(np.mean(res**2, axis=1))
        sigma = float(np.median(rms[fit])) or 1e-12
        scores[ok] = rms / sigma
        contrib[ok] = (res / sigma) ** 2
        ref[ok] = R
        var = S**2 / np.sum(S**2)
        notes.append(f"{k} components fitted on {int(fit.sum())} of {len(Z)} complete spectra (robust distance ≤ "
                     f"{FIT_PERCENTILE}th percentile) explain {100 * var[:k].sum():.2f}% of their variance")  # fmt: skip
    else:
        if not s.has_coordinates():
            raise ValueError("spatial method needs pixel coordinates")
        g = index_grid(s)
        h = size // 2
        pos = {
            int(i): (int(r), int(c))
            for i, r, c in zip(range(n), s.meta.pixel_row, s.meta.pixel_col, strict=True)
        }
        for i in np.where(ok)[0]:
            r, c = pos[int(i)]
            block = g[max(0, r - h) : r + h + 1, max(0, c - h) : c + h + 1].ravel()
            nb = [int(j) for j in block if j >= 0 and j != i and ok[j]]
            if len(nb) < 3:
                notes.append(f"pixel index {i}: fewer than 3 complete neighbours, not scored")
                continue
            rf = np.median(Y[nb], axis=0)
            z = (Y[i] - rf) / scale
            scores[i] = float(np.sqrt(np.mean(z**2)))
            contrib[i] = z**2
            ref[i] = rf
    rz = robust_z_of(scores)
    flagged = np.nan_to_num(rz, nan=-np.inf) > threshold
    return AnomalyResult(method, {"k": k, "size": size, "threshold": threshold, "shape_only": shape_only}, scores, rz,
                         flagged, contrib, ref, [int(i) for i in np.where(~np.isfinite(scores))[0]], notes)  # fmt: skip


def band_contributions(res: AnomalyResult, i: int, axis: np.ndarray) -> list[dict]:
    """Share of pixel i's squared deviation that falls in each wavenumber band (sums to 100 %)."""
    c = res.contributions[i]
    if not np.isfinite(c).all():
        return []
    tot = float(c.sum()) or 1e-300
    out = []
    for lo, hi in BANDS:
        m = (axis >= lo) & (axis < hi)
        if m.any():
            j = np.where(m)[0][int(np.argmax(c[m]))]
            out.append({"band_cm1": f"{lo}–{hi}", "name": BAND_NAMES[(lo, hi)], "share_pct": 100 * float(c[m].sum()) / tot,
                        "points": int(m.sum()), "peak_at_cm1": float(axis[j])})  # fmt: skip
    return sorted(out, key=lambda d: -d["share_pct"])


def compare_methods(results: dict[str, AnomalyResult], top: int = 20) -> dict:
    """Agreement between methods: Spearman rank correlation and overlap of the top-N sets."""
    names = list(results)
    out = {"spearman": {}, "top_overlap": {}, "top": top}
    for a_i, a in enumerate(names):
        for b in names[a_i + 1 :]:
            sa, sb = results[a].scores, results[b].scores
            ok = np.isfinite(sa) & np.isfinite(sb)
            ra = np.argsort(np.argsort(sa[ok])).astype(float)
            rb = np.argsort(np.argsort(sb[ok])).astype(float)
            rho = float(np.corrcoef(ra, rb)[0, 1]) if ok.sum() > 2 else float("nan")
            ta, tb = (
                set(results[a].ranking()[:top].tolist()),
                set(results[b].ranking()[:top].tolist()),
            )
            out["spearman"][f"{a} vs {b}"] = rho
            out["top_overlap"][f"{a} vs {b}"] = len(ta & tb)
    return out
