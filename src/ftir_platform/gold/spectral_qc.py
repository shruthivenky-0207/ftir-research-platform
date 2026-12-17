"""Spectral QC rules for Gold: vectorized metrics, validity checks (Stage 1), screening (Stage 2).

Every flag is defined by an explicit, documented rule (see RULES). Metrics are computed on the
Silver absorbance exactly as recorded; nothing here modifies input arrays.

Wavenumber regions (cm^-1), chosen for transmission FTIR of microplastics on this instrument
(LUMOS-II, ZnSe, 3996-1200 cm^-1):
  QUIET      1950-2150  few polymer bands, outside CO2 (2300-2380): used for noise
  CO2        2330-2370  atmospheric CO2 asymmetric stretch
  CO2_SHOULD 2270-2300 + 2400-2430  local reference for the CO2 band
  H2O_STRETCH 3700-3900 water-vapour rotational fine structure (O-H stretch); polymers rarely
             absorb here. v1 used 1450-1750 (H-O-H bend) but that region holds real polymer
             bands (C=O ~1715, aromatic ~1600, CH2 ~1460) and flagged 53% of the pilot: rejected.
  HIGH_END   3850-3990  baseline level at the high-wavenumber end
  LOW_END    1200-1300  baseline level at the low-wavenumber end
  CH_STRETCH 2800-3100  aliphatic/aromatic C-H stretch (most polymers)
  FINGERPRINT 1200-1800 carbonyl / fingerprint region
"""

from __future__ import annotations

import numpy as np

REGIONS = {
    "QUIET": (1950.0, 2150.0),
    "CO2": (2330.0, 2370.0),
    "CO2_SHOULDER_LO": (2270.0, 2300.0),
    "CO2_SHOULDER_HI": (2400.0, 2430.0),
    "H2O_STRETCH": (3700.0, 3900.0),
    "HIGH_END": (3850.0, 3990.0),
    "LOW_END": (1200.0, 1300.0),
    "CH_STRETCH": (2800.0, 3100.0),
    "FINGERPRINT": (1200.0, 1800.0),
}

# Screening thresholds (configurable via QCConfig; defaults documented in RULES)
RULES = {
    "INVALID_LENGTH": "len(absorbance) != n_points or != len(axis)",
    "INVALID_AXIS": "axis not strictly monotonic, or duplicate wavenumbers",
    "NONFINITE": "any NaN/inf in absorbance (count recorded); spectrum not processable",
    "INSUFFICIENT_COVERAGE": "axis span < min_coverage_cm1 (default 2000 cm^-1)",
    "UNSUPPORTED_SOURCE": "sample excluded from absorbance processing (e.g. 261005: cube-only, no per-tile reference)",
    "HIGH_AB_BROADBAND": "fraction of points with AB > high_ab_threshold >= broadband_frac (default 0.5): opaque/thick pixel",
    "HIGH_AB_BANDS": "max AB > high_ab_threshold but fraction < broadband_frac: saturated strong bands only",
    "NOISY_SATURATED": "points above high_ab_threshold with noise_sat > noisy_sat_factor * noise_quiet (detector floor)",
    "NEGATIVE_AB": "min AB < negative_ab_threshold (default -0.1): reference/background mismatch",
    "LOW_SNR": "snr < min_snr (default 10)",
    "CO2_INTERFERENCE": "co2_excess > co2_threshold (default 0.05 AU)",
    "WATER_VAPOUR": "DISABLED by default (water_flag=False). h2o_roughness (3700-3900) is recorded as a metric, but FPA noise there is ~5x the quiet-region noise, so a ratio threshold flags 95% of spectra. Needs a vapour reference spectrum.",
    "FLAT_SPECTRUM": "peak-to-peak AB < 1e-6 (constant/zero spectrum)",
}


def region_mask(axis: np.ndarray, region: str) -> np.ndarray:
    lo, hi = REGIONS[region]
    return (axis >= lo) & (axis <= hi)


def _nan_reduce(fn, x, mask):
    sub = x[:, mask]
    with np.errstate(all="ignore"):
        return fn(sub, axis=1)


def spectrum_metrics(
    ab: np.ndarray, axis: np.ndarray, high_ab: float = 2.5
) -> dict[str, np.ndarray]:
    """Vectorized per-spectrum metrics. ab: (n, p) float32/64 as recorded; axis: (p,) cm^-1."""
    ab = np.asarray(ab, dtype=np.float64)
    finite = np.isfinite(ab)
    n_nonfinite = (~finite).sum(axis=1)
    x = np.where(finite, ab, np.nan)
    q = region_mask(axis, "QUIET")
    # noise: std of 2nd difference in the quiet region / sqrt(6) (white-noise equivalent)
    d2 = np.diff(x[:, q], n=2, axis=1)
    with np.errstate(all="ignore"):
        noise = np.nanstd(d2, axis=1) / np.sqrt(6.0)
        mx = np.nanmax(x, axis=1)
        mn = np.nanmin(x, axis=1)
        above = np.nanmean(x > high_ab, axis=1) if x.size else np.zeros(len(x))
        ch = _nan_reduce(np.nanmax, x, region_mask(axis, "CH_STRETCH"))
        fp = _nan_reduce(np.nanmax, x, region_mask(axis, "FINGERPRINT"))
        quiet_med = _nan_reduce(np.nanmedian, x, q)
        signal = np.fmax(ch, fp) - quiet_med
        snr = signal / np.where(noise > 0, noise, np.nan)
        co2 = _nan_reduce(np.nanmean, x, region_mask(axis, "CO2")) - 0.5 * (
            _nan_reduce(np.nanmean, x, region_mask(axis, "CO2_SHOULDER_LO"))
            + _nan_reduce(np.nanmean, x, region_mask(axis, "CO2_SHOULDER_HI"))
        )
        h2o = np.nanstd(
            np.diff(x[:, region_mask(axis, "H2O_STRETCH")], n=2, axis=1), axis=1
        ) / np.sqrt(6.0)
        drift = _nan_reduce(np.nanmean, x, region_mask(axis, "HIGH_END")) - _nan_reduce(
            np.nanmean, x, region_mask(axis, "LOW_END")
        )
        # noise among saturated points (detector-floor diagnosis)
        sat = x > high_ab
        sat_rough = np.full(len(x), np.nan)
        rows = np.where(sat.sum(axis=1) >= 5)[0]
        for i in rows:  # only the (rare) saturated rows
            v = x[i, sat[i]]
            sat_rough[i] = np.std(np.diff(v, n=2)) / np.sqrt(6.0) if v.size >= 5 else np.nan
        argmax_wn = np.where(
            np.isfinite(mx), axis[np.nanargmax(np.where(finite, x, -np.inf), axis=1)], np.nan
        )
    return {
        "n_nonfinite": n_nonfinite.astype(np.int32),
        "ab_max": mx, "ab_min": mn, "ab_argmax_cm1": argmax_wn,
        "frac_above_high": above, "noise_quiet": noise, "signal": signal, "snr": snr,
        "co2_excess": co2, "h2o_roughness": h2o, "baseline_drift": drift,
        "noise_saturated": sat_rough, "ptp": mx - mn,
    }  # fmt: skip


def validate_axis(axis: np.ndarray, n_points: int, min_coverage_cm1: float = 2000.0) -> list[str]:
    """Stage-1 axis checks shared by all spectra on a grid. Returns reason codes ([] = valid)."""
    reasons = []
    axis = np.asarray(axis, dtype=np.float64)
    if axis.ndim != 1 or len(axis) != n_points:
        reasons.append("INVALID_LENGTH")
    d = np.diff(axis)
    if len(d) == 0 or not (np.all(d > 0) or np.all(d < 0)):
        reasons.append("INVALID_AXIS")
    if np.unique(axis).size != axis.size:
        reasons.append("INVALID_AXIS")
    if np.ptp(axis) < min_coverage_cm1:
        reasons.append("INSUFFICIENT_COVERAGE")
    return sorted(set(reasons))


def classify(m: dict[str, np.ndarray], cfg) -> tuple[np.ndarray, list[list[str]]]:
    """Stage-2 screening. Returns (status array, per-spectrum gold flag lists).

    status in {"INVALID", "EXCLUDED", "WARNING", "ELIGIBLE"} (mutually exclusive):
      INVALID  - cannot be processed numerically (NONFINITE, FLAT_SPECTRUM)
      EXCLUDED - processable but excluded from absorbance-dependent Gold processing by policy
                 (HIGH_AB_BROADBAND: no usable transmission across most of the axis)
      WARNING  - processed, with flags a researcher should see
      ELIGIBLE - processed, no Gold flags
    """
    n = len(m["ab_max"])
    flags: list[list[str]] = [[] for _ in range(n)]

    def add(mask, code):
        for i in np.where(mask)[0]:
            flags[i].append(code)

    nonfinite = m["n_nonfinite"] > 0
    flat = ~nonfinite & (np.nan_to_num(m["ptp"], nan=0.0) < 1e-6)
    hi = np.nan_to_num(m["ab_max"], nan=-np.inf) > cfg.high_ab_threshold
    broad = hi & (np.nan_to_num(m["frac_above_high"]) >= cfg.broadband_frac)
    add(nonfinite, "NONFINITE")
    add(flat, "FLAT_SPECTRUM")
    add(broad, "HIGH_AB_BROADBAND")
    add(hi & ~broad, "HIGH_AB_BANDS")
    noisy = np.nan_to_num(m["noise_saturated"]) > cfg.noisy_sat_factor * np.nan_to_num(
        m["noise_quiet"]
    )
    add(hi & noisy, "NOISY_SATURATED")
    add(np.nan_to_num(m["ab_min"]) < cfg.negative_ab_threshold, "NEGATIVE_AB")
    add(np.nan_to_num(m["snr"], nan=0.0) < cfg.min_snr, "LOW_SNR")
    add(np.nan_to_num(m["co2_excess"]) > cfg.co2_threshold, "CO2_INTERFERENCE")
    if cfg.water_flag:  # disabled by default: region noise confounds the ratio (see RULES)
        add(np.nan_to_num(m["h2o_roughness"]) > cfg.water_factor * np.nan_to_num(m["noise_quiet"]),
            "WATER_VAPOUR")  # fmt: skip

    status = np.full(n, "ELIGIBLE", dtype=object)
    for i, f in enumerate(flags):
        if "NONFINITE" in f or "FLAT_SPECTRUM" in f:
            status[i] = "INVALID"
        elif "HIGH_AB_BROADBAND" in f:
            status[i] = "EXCLUDED"
        elif f:
            status[i] = "WARNING"
    return status, flags
