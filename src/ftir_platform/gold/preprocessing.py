"""Gold preprocessing engine: Stage 1 validity -> Stage 2 screening -> baseline -> smoothing ->
normalization. Non-destructive: inputs are never modified; outputs are new arrays.

Every input spectrum receives exactly one status (ELIGIBLE / WARNING / EXCLUDED / INVALID /
FAILED). Only ELIGIBLE and WARNING spectra are transformed; the rest carry structured reasons.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np
from scipy.signal import find_peaks, savgol_filter

from .baseline import estimate_baseline
from .configuration import EXCLUDED_SAMPLE_PREFIXES, GoldConfig
from .grid_alignment import is_uniform
from .normalization import normalize
from .spectral_qc import classify, spectrum_metrics, validate_axis


def validate_smoothing(window: int, polyorder: int, n_points: int) -> None:
    if window % 2 == 0:
        raise ValueError("Savitzky-Golay window must be odd")
    if polyorder >= window - 1:
        raise ValueError("polyorder must be < window - 1")
    if window < 5 or window > max(5, n_points // 20):
        raise ValueError(f"window {window} outside [5, n_points/20={n_points // 20}]")


@dataclass
class BatchResult:
    status: np.ndarray  # (n,) object
    gold_flags: list[list[str]]
    reasons: list[list[str]]  # structured reason codes for non-processed spectra
    processed: np.ndarray  # (n, p) float32, NaN rows where not processed
    baseline: np.ndarray  # (n, p) float32 baseline that was subtracted (NaN if not processed)
    metrics: dict[str, np.ndarray]
    stage_seconds: dict[str, float] = field(default_factory=dict)


def run_batch(ab: np.ndarray, axis: np.ndarray, cfg: GoldConfig,
              bronze_paths: list[str] | None = None) -> BatchResult:  # fmt: skip
    cfg.validate()
    t = {}
    src = np.asarray(ab)  # never written to
    n, p = src.shape
    t0 = time.perf_counter()
    axis_reasons = validate_axis(axis, p, cfg.qc.min_coverage_cm1)
    if cfg.smoothing.method == "savgol" and not is_uniform(axis):
        axis_reasons.append("NONUNIFORM_AXIS_FOR_SAVGOL")
    m = spectrum_metrics(src, axis, high_ab=cfg.qc.high_ab_threshold)
    status, gflags = classify(m, cfg.qc)
    reasons = [[] for _ in range(n)]
    for i in range(n):
        if axis_reasons:
            status[i] = "INVALID"
            reasons[i] += axis_reasons
        if bronze_paths is not None and bronze_paths[i].startswith(EXCLUDED_SAMPLE_PREFIXES):
            status[i] = "EXCLUDED"
            gflags[i].append("UNSUPPORTED_SOURCE")
        if status[i] in ("INVALID", "EXCLUDED"):
            reasons[i] += [f for f in gflags[i] if f in (
                "NONFINITE", "FLAT_SPECTRUM", "HIGH_AB_BROADBAND", "UNSUPPORTED_SOURCE")]  # fmt: skip
    t["qc"] = time.perf_counter() - t0

    work = np.isin(status, ["ELIGIBLE", "WARNING"])
    out = np.full((n, p), np.nan, dtype=np.float32)
    base_out = np.full((n, p), np.nan, dtype=np.float32)
    if work.any():
        y = src[work].astype(np.float64)  # copy
        t0 = time.perf_counter()
        base = estimate_baseline(y, axis, cfg.baseline)
        t["baseline"] = time.perf_counter() - t0
        z = y - base
        t0 = time.perf_counter()
        if cfg.smoothing.method == "savgol":
            z = savgol_filter(
                z, cfg.smoothing.window, cfg.smoothing.polyorder, axis=-1, mode="interp"
            )
        t["smoothing"] = time.perf_counter() - t0
        t0 = time.perf_counter()
        z, _, ok = normalize(z, cfg.normalization.method)
        t["normalization"] = time.perf_counter() - t0
        idx = np.where(work)[0]
        for j, i in enumerate(idx):
            if not ok[j] or not np.isfinite(z[j]).all():
                status[i] = "FAILED"
                reasons[i].append("NORMALIZATION_UNSAFE" if not ok[j] else "NONFINITE_OUTPUT")
            else:
                out[i] = z[j]
                base_out[i] = base[j]
    return BatchResult(status, gflags, reasons, out, base_out, m, t)


# ----------------------------------------------------------------- peak preservation metrics
def peaks(y: np.ndarray, noise: float, rel: float = 0.02) -> tuple[np.ndarray, np.ndarray]:
    """Peaks with prominence >= max(5*noise, rel*ptp). Returns (indices, prominences)."""
    y = np.asarray(y, dtype=np.float64)
    thr = max(5.0 * float(noise), rel * float(np.ptp(y)))
    idx, props = find_peaks(y, prominence=thr)
    return idx, props["prominences"]


def peak_preservation(raw: np.ndarray, proc: np.ndarray, noise_raw: float, spacing_cm1: float,
                      tol_points: int = 2) -> dict:  # fmt: skip
    """Compare peaks of the raw Silver spectrum with the processed one.

    Matching window: +-tol_points grid points (2 x 3.17 cm^-1 = 6.3 cm^-1, below the 8 cm^-1
    nominal resolution). Relative prominences (prom / max prom) are compared for matched peaks,
    which is invariant to the global scaling introduced by normalization.
    """
    ri, rp = peaks(raw, noise_raw)
    thr_raw = max(5.0 * float(noise_raw), 0.02 * float(np.ptp(raw)))
    clear = rp >= 2.0 * thr_raw  # "clear" peaks: prominence >= 2x detection threshold
    scale = np.ptp(proc) / np.ptp(raw) if np.ptp(raw) > 0 else 1.0
    pi, pp = peaks(proc, noise_raw * abs(scale))
    matched, shifts, rel_diff, used, lost_clear = 0, [], [], set(), 0
    rrel = rp / rp.max() if len(rp) else rp
    prel = pp / pp.max() if len(pp) else pp
    for a, ra, cl in zip(ri, rrel, clear, strict=True):
        j = int(np.argmin(np.abs(pi - a))) if len(pi) else -1
        if j < 0 or abs(pi[j] - a) > tol_points or j in used:
            lost_clear += int(cl)
            continue
        if True:
            used.add(j)
            matched += 1
            shifts.append(abs(pi[j] - a) * spacing_cm1)
            rel_diff.append(abs(prel[j] - ra))
    return {
        "n_peaks_raw": int(len(ri)), "n_peaks_proc": int(len(pi)), "matched": matched,
        "lost": int(len(ri) - matched), "new": int(len(pi) - len(used)),
        "n_clear_raw": int(clear.sum()), "lost_clear": int(lost_clear),
        "max_shift_cm1": float(max(shifts)) if shifts else 0.0,
        "median_rel_prom_change": float(np.median(rel_diff)) if rel_diff else 0.0,
    }  # fmt: skip
