"""Hyperspectral geometry on a measured tile: pixel lookup, rectangular ROIs and neighbourhoods.

All positions use the recorded pixel_row / pixel_col (never record order). Missing pixels stay missing;
ROIs and neighbourhoods are clipped to the image boundary and report how many measured pixels they contain.
Nothing here modifies the input arrays.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from data.spectral_adapter import SpectralSet

from ftir_platform.gold.configuration import QCConfig
from ftir_platform.gold.spectral_qc import classify, spectrum_metrics


def grid_shape(s: SpectralSet) -> tuple[int, int]:
    return int(s.meta.pixel_row.max()) + 1, int(s.meta.pixel_col.max()) + 1


def index_grid(s: SpectralSet) -> np.ndarray:
    """(rows, cols) int array: spectrum index at each recorded position, -1 where no pixel was measured."""
    if not s.has_coordinates():
        raise ValueError("data set has no pixel coordinates")
    g = np.full(grid_shape(s), -1, dtype=np.int64)
    g[s.meta.pixel_row.to_numpy(int), s.meta.pixel_col.to_numpy(int)] = np.arange(s.n)
    return g


@dataclass(frozen=True)
class ROI:
    r0: int
    r1: int  # inclusive
    c0: int
    c1: int  # inclusive

    def clipped(self, rows: int, cols: int) -> ROI:
        r0, r1 = sorted((self.r0, self.r1))
        c0, c1 = sorted((self.c0, self.c1))
        return ROI(max(0, r0), min(rows - 1, r1), max(0, c0), min(cols - 1, c1))

    @property
    def label(self) -> str:
        return f"rows {self.r0}–{self.r1} × columns {self.c0}–{self.c1}"

    @property
    def area(self) -> int:
        return (self.r1 - self.r0 + 1) * (self.c1 - self.c0 + 1)


def roi_indices(s: SpectralSet, roi: ROI) -> tuple[np.ndarray, ROI, int]:
    """Spectrum indices inside the (clipped) ROI, the clipped ROI, and the number of unmeasured positions."""
    g = index_grid(s)
    r = roi.clipped(*g.shape)
    block = g[r.r0 : r.r1 + 1, r.c0 : r.c1 + 1].ravel()
    return np.sort(block[block >= 0]), r, int((block < 0).sum())


def neighbourhood(s: SpectralSet, row: int, col: int, size: int = 3) -> tuple[np.ndarray, int]:
    """Indices of measured pixels in the size×size window centred on (row, col), excluding the centre.

    Returns (indices, positions_outside_image_or_unmeasured). size must be odd and ≥ 3.
    """
    if size < 3 or size % 2 == 0:
        raise ValueError("neighbourhood size must be odd and at least 3")
    g = index_grid(s)
    h = size // 2
    idx, missing = [], 0
    for dr in range(-h, h + 1):
        for dc in range(-h, h + 1):
            if dr == 0 and dc == 0:
                continue
            r, c = row + dr, col + dc
            if 0 <= r < g.shape[0] and 0 <= c < g.shape[1] and g[r, c] >= 0:
                idx.append(int(g[r, c]))
            else:
                missing += 1
    return np.array(sorted(idx), dtype=np.int64), missing


def finite_rows(Y: np.ndarray) -> np.ndarray:
    return np.isfinite(Y).all(axis=1)


def group_stats(s: SpectralSet, idx: np.ndarray, cfg: QCConfig | None = None) -> dict:
    """Mean / median / std / 5–95 % band over complete spectra in idx, plus QC status counts (absorbance only)."""
    Y = np.asarray(s.spectra, dtype=np.float64)[idx]
    ok = finite_rows(Y)
    out = {
        "n_positions": int(len(idx)),
        "n_complete": int(ok.sum()),
        "n_with_missing": int((~ok).sum()),
    }
    if ok.any():
        Z = Y[ok]
        out.update(mean=Z.mean(axis=0), median=np.median(Z, axis=0), std=Z.std(axis=0, ddof=1) if len(Z) > 1 else np.zeros(Z.shape[1]),
                   p05=np.percentile(Z, 5, axis=0), p95=np.percentile(Z, 95, axis=0),
                   mean_abs=float(Z.mean()), max_val=float(Z.max()),
                   median_std=float(np.median(Z.std(axis=0, ddof=1))) if len(Z) > 1 else 0.0)  # fmt: skip
    if s.value_kind == "absorbance" and len(idx):
        cfg = cfg or QCConfig()
        status, _ = classify(spectrum_metrics(Y, s.axis, high_ab=cfg.high_ab_threshold), cfg)
        out["qc"] = {
            k: int((status == k).sum()) for k in ("ELIGIBLE", "WARNING", "EXCLUDED", "INVALID")
        }
    return out


def compare_to_group(s: SpectralSet, i: int, idx: np.ndarray) -> dict:
    """Pixel i against the median of a group: difference spectrum, RMS difference, largest difference and its wavenumber."""
    g = group_stats(s, idx)
    y = np.asarray(s.spectra[i], dtype=np.float64)
    if "median" not in g or not np.isfinite(y).all():
        return {"defined": False, **{k: v for k, v in g.items() if not isinstance(v, np.ndarray)}}
    d = y - g["median"]
    j = int(np.argmax(np.abs(d)))
    cos = float(np.dot(y, g["median"]) / (np.linalg.norm(y) * np.linalg.norm(g["median"]) + 1e-300))
    return {"defined": True, "diff": d, "reference": g["median"], "rms_diff": float(np.sqrt(np.mean(d**2))),
            "max_abs_diff": float(d[j]), "max_at_cm1": float(s.axis[j]), "cosine": cos,
            "n_reference": g["n_complete"], "band_lo": g["p05"], "band_hi": g["p95"]}  # fmt: skip
