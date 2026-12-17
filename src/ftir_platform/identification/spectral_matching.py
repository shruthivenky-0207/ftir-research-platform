"""Spectral similarity: Pearson, cosine, Spectral Angle Mapper (SAM) + deterministic Top-K.

Score semantics (NONE of these is a probability):
  pearson  in [-1, 1], higher = more similar (shape after mean-centering)
  cosine   in [-1, 1], higher = more similar (vector direction, no centering)
  sam      in [0, pi] radians, LOWER = more similar (angle = arccos(cosine))

Each query/reference pair is compared only on points that are finite in both AND not masked.
Constant (pearson) or zero-norm (cosine/sam) vectors yield NaN with a reason; never a fake score.
Inputs are never modified.
"""

from __future__ import annotations

import numpy as np

from .configuration import MatchingConfig

HIGHER_IS_BETTER = {"pearson": True, "cosine": True, "sam": False}
EPS = 1e-12


def build_mask(axis: np.ndarray, mask_ranges) -> np.ndarray:
    m = np.ones(len(axis), dtype=bool)
    for lo, hi in mask_ranges:
        m &= ~((axis >= lo) & (axis <= hi))
    return m


def _pair_scores(X: np.ndarray, y: np.ndarray) -> dict[str, np.ndarray]:
    """X: (n, p) queries on the shared valid points, y: (p,) reference. Vectorized over n."""
    with np.errstate(all="ignore"):
        xn = np.linalg.norm(X, axis=1)
        yn = np.linalg.norm(y)
        cos = (X @ y) / (xn * yn)
        cos[(xn <= EPS) | (yn <= EPS)] = np.nan
        Xc = X - X.mean(axis=1, keepdims=True)
        yc = y - y.mean()
        xcn, ycn = np.linalg.norm(Xc, axis=1), np.linalg.norm(yc)
        pr = (Xc @ yc) / (xcn * ycn)
        pr[(xcn <= EPS) | (ycn <= EPS)] = np.nan
        sam = np.arccos(np.clip(cos, -1.0, 1.0))
    return {"pearson": pr, "cosine": cos, "sam": sam}


def score_matrix(
    queries: np.ndarray, ref_matrix: np.ndarray, axis: np.ndarray, cfg: MatchingConfig
):
    """Returns (scores {method: (n, R)}, overlap (n, R) int, query_reasons list[list[str]])."""
    Q = np.array(queries, dtype=np.float64, copy=True)  # never touch caller arrays
    n, p = Q.shape
    if p != len(axis):
        raise ValueError(f"query length {p} != axis length {len(axis)}")
    if ref_matrix.shape[1] != p:
        raise ValueError("reference matrix not aligned to query axis")
    base = build_mask(np.asarray(axis, float), cfg.mask_ranges)
    qfinite = np.isfinite(Q)
    reasons: list[list[str]] = [[] for _ in range(n)]
    for i in range(n):
        if not qfinite[i].all():
            reasons[i].append("QUERY_NONFINITE")
    R = ref_matrix.shape[0]
    scores = {m: np.full((n, R), np.nan) for m in cfg.methods}
    overlap = np.zeros((n, R), dtype=np.int32)
    ok_rows = np.array([not r for r in reasons])
    for j in range(R):
        m = base & np.isfinite(ref_matrix[j])
        if m.sum() < cfg.min_overlap_points:
            continue
        overlap[ok_rows, j] = m.sum()
        s = _pair_scores(Q[np.ix_(ok_rows, m)], ref_matrix[j, m])
        for meth in cfg.methods:
            scores[meth][ok_rows, j] = s[meth]
    for i in np.where(ok_rows)[0]:
        if R and np.isnan(scores[cfg.primary_method][i]).all():
            reasons[i].append("QUERY_CONSTANT_OR_ZERO_NORM")
    return scores, overlap, reasons


def top_k(scores_row: np.ndarray, ref_ids: list[str], method: str, k: int) -> list[int]:
    """Indices of the best <=k finite scores; ties broken by ref_id (deterministic)."""
    valid = [j for j in range(len(ref_ids)) if np.isfinite(scores_row[j])]
    sign = -1.0 if HIGHER_IS_BETTER[method] else 1.0
    valid.sort(key=lambda j: (sign * scores_row[j], ref_ids[j]))
    return valid[:k]
