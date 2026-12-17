"""Dataset-wide spectral similarity index (exploratory search, not identification).

Spectra recorded on slightly different wavenumber grids are linearly resampled onto one common grid, optional
regions are masked, and per-row statistics are precomputed so that a query is scored against every indexed
spectrum with two matrix-vector products. Scores are exactly those of spectral_matching._pair_scores
(Pearson, cosine, spectral angle); tests assert the equality.

None of the scores is a probability, and a high similarity is not a polymer identification.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass

import numpy as np

from .spectral_matching import EPS

INDEX_VERSION = (
    "ftir_platform.identification.similarity_index/1.0.1"  # 1.0.1: grid never extends past stop_cm1
)


@dataclass(frozen=True)
class IndexConfig:
    start_cm1: float = 1252.0
    stop_cm1: float = 3994.0
    step_cm1: float = 4.0
    # CO2 asymmetric stretch and its shoulders: atmospheric, not sample (see gold.spectral_qc REGIONS)
    mask_ranges: tuple[tuple[float, float], ...] = ((2270.0, 2430.0),)
    derivative: bool = (
        False  # Savitzky-Golay first derivative (removes offsets and linear baselines)
    )
    sg_window: int = 9
    sg_polyorder: int = 2

    def axis(self) -> np.ndarray:
        n = (
            int(np.floor((self.stop_cm1 - self.start_cm1) / self.step_cm1 + 1e-9)) + 1
        )  # never past stop_cm1
        return self.start_cm1 + self.step_cm1 * np.arange(n)

    def kept(self) -> np.ndarray:
        ax = self.axis()
        keep = np.ones(len(ax), dtype=bool)
        for lo, hi in self.mask_ranges:
            keep &= ~((ax >= lo) & (ax <= hi))
        return keep

    @property
    def config_id(self) -> str:
        blob = json.dumps({**asdict(self), "v": INDEX_VERSION}, sort_keys=True, default=list)
        return hashlib.sha256(blob.encode()).hexdigest()[:12]


def resample_weights(src_axis: np.ndarray, dst_axis: np.ndarray) -> np.ndarray:
    """Dense (len(dst), len(src)) linear-interpolation matrix. Rows outside the source range are all-NaN."""
    src = np.asarray(src_axis, dtype=np.float64)
    order = np.argsort(src)
    xs = src[order]
    W = np.zeros((len(dst_axis), len(src)), dtype=np.float64)
    j = np.clip(np.searchsorted(xs, dst_axis) - 1, 0, len(xs) - 2)
    x0, x1 = xs[j], xs[j + 1]
    t = (dst_axis - x0) / np.where(x1 > x0, x1 - x0, 1.0)
    rows = np.arange(len(dst_axis))
    W[rows, order[j]] = 1.0 - t
    W[rows, order[j + 1]] += t
    outside = (dst_axis < xs[0]) | (dst_axis > xs[-1])
    W[outside] = np.nan
    return W


def to_common(Y: np.ndarray, src_axis: np.ndarray, cfg: IndexConfig) -> np.ndarray:
    """Resample rows of Y (n, len(src_axis)) to the configured grid, apply derivative and mask."""
    out = np.asarray(Y, dtype=np.float64) @ resample_weights(src_axis, cfg.axis()).T
    if cfg.derivative:
        from scipy.signal import savgol_filter

        out = savgol_filter(out, cfg.sg_window, cfg.sg_polyorder, deriv=1, axis=1)
    return out[:, cfg.kept()]


@dataclass
class SimilarityIndex:
    cfg: IndexConfig
    X: np.ndarray  # (n, p) float32, finite rows only
    norm: np.ndarray  # ||x||
    cnorm: np.ndarray  # ||x - mean(x)||

    @classmethod
    def build(cls, X: np.ndarray, cfg: IndexConfig) -> SimilarityIndex:
        X = np.asarray(X, dtype=np.float32)
        if not np.isfinite(X).all():
            raise ValueError("index rows must be finite; drop non-finite spectra before building")
        x64 = X.astype(np.float64)
        norm = np.linalg.norm(x64, axis=1)
        cnorm = np.linalg.norm(x64 - x64.mean(axis=1, keepdims=True), axis=1)
        return cls(cfg, X, norm, cnorm)

    def scores(self, y: np.ndarray) -> dict[str, np.ndarray]:
        """Pearson, cosine and spectral angle (radians) of query y (already on the index grid) vs every row."""
        y = np.asarray(y, dtype=np.float64)
        if y.shape != (self.X.shape[1],) or not np.isfinite(y).all():
            raise ValueError("query must be a finite vector on the index grid")
        yc = y - y.mean()
        yn, ycn = np.linalg.norm(y), np.linalg.norm(yc)
        with np.errstate(all="ignore"):
            dot = (self.X @ y.astype(np.float32)).astype(np.float64)
            cdot = (self.X @ yc.astype(np.float32)).astype(
                np.float64
            )  # X·yc = Xc·yc because sum(yc) = 0
            cos = dot / (self.norm * yn)
            pr = cdot / (self.cnorm * ycn)
        cos[(self.norm <= EPS) | (yn <= EPS)] = np.nan
        pr[(self.cnorm <= EPS) | (ycn <= EPS)] = np.nan
        return {"pearson": pr, "cosine": cos, "sam": np.arccos(np.clip(cos, -1.0, 1.0))}

    def top(
        self, y: np.ndarray, method: str = "pearson", k: int = 25, exclude: np.ndarray | None = None
    ):
        """Indices of the k most similar rows (deterministic: ties broken by row order)."""
        s = self.scores(y)[method]
        key = -s if method in ("pearson", "cosine") else s.copy()
        key[~np.isfinite(key)] = np.inf
        if exclude is not None:
            key[exclude] = np.inf
        k = min(k, int(np.isfinite(key).sum()))
        if k <= 0:
            return np.array([], dtype=int), s
        part = np.argpartition(key, k - 1)[:k]
        return part[np.lexsort((part, key[part]))], s
