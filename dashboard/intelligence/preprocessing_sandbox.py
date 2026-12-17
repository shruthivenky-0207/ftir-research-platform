"""Non-destructive preprocessing sandbox built on the Phase 4 Gold algorithms (experimental, NOT lab-approved).

Steps: baseline (none | AsLS | rubber band) → optional Savitzky–Golay smoothing → normalisation (none | L2 | SNV).
Configurations are GoldConfig objects, validated by GoldConfig.validate() and identified by GoldConfig.config_id.
Inputs are always copied; the source spectrum is never modified.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass

import numpy as np
from scipy.signal import savgol_filter

from ftir_platform.gold.baseline import estimate_baseline
from ftir_platform.gold.configuration import (
    GOLD_VERSION,
    BaselineConfig,
    GoldConfig,
    NormalizationConfig,
    QCConfig,
    SmoothingConfig,
)
from ftir_platform.gold.normalization import normalize
from ftir_platform.gold.preprocessing import peak_preservation, peaks
from ftir_platform.gold.spectral_qc import classify, spectrum_metrics

EXPERIMENTAL = "Experimental preprocessing sandbox: not laboratory-approved Gold output."


def make_config(name: str = "sandbox", baseline: str = "asls", lam: float = 1e6, p: float = 0.001,
                smoothing: str = "none", window: int = 7, polyorder: int = 2, normalization: str = "l2") -> GoldConfig:  # fmt: skip
    cfg = GoldConfig(name, baseline=BaselineConfig(baseline, float(lam), float(p)),
                     smoothing=SmoothingConfig(smoothing, int(window), int(polyorder)),
                     normalization=NormalizationConfig(normalization))  # fmt: skip
    cfg.validate()
    return cfg


@dataclass
class SandboxResult:
    config: GoldConfig
    raw: np.ndarray
    baseline: np.ndarray
    corrected: np.ndarray
    smoothed: np.ndarray
    final: np.ndarray
    normalisation_ok: bool
    noise: float
    preservation: dict

    @property
    def scaled_for_comparison(self) -> np.ndarray:
        """Final spectrum rescaled to the raw spectrum's peak-to-peak range (for overlay/difference only)."""
        f = self.final
        return (f - f.min()) / (np.ptp(f) or 1.0) * np.ptp(self.raw) + self.raw.min()


def run(y, axis, cfg: GoldConfig) -> SandboxResult:
    cfg.validate()
    raw = np.array(y, dtype=np.float64, copy=True)
    axis = np.asarray(axis, dtype=np.float64)
    if raw.ndim != 1 or raw.size != axis.size:
        raise ValueError("spectrum and axis lengths differ")
    if not np.isfinite(raw).all():
        raise ValueError("spectrum has missing values; preprocessing is not applied")
    base = np.asarray(estimate_baseline(raw, axis, cfg.baseline), dtype=np.float64)
    corr = raw - base
    sm = (
        savgol_filter(corr, cfg.smoothing.window, cfg.smoothing.polyorder, mode="interp")
        if cfg.smoothing.method == "savgol"
        else corr.copy()
    )
    zn, _, ok = normalize(sm[None], cfg.normalization.method)
    final = zn[0] if ok[0] else sm
    noise = float(spectrum_metrics(raw[None], axis)["noise_quiet"][0])
    pp = peak_preservation(raw, final, noise, float(abs(axis[1] - axis[0])))
    return SandboxResult(cfg, raw, base, corr, sm, final, bool(ok[0]), noise, pp)


def peak_table(r: SandboxResult, axis, tol_points: int = 2) -> list[dict]:
    """Every peak of the raw spectrum: position and relative height before/after, matched within ±tol points."""
    ri, rp = peaks(r.raw, r.noise)
    scale = np.ptp(r.final) / np.ptp(r.raw) if np.ptp(r.raw) > 0 else 1.0
    pi, pp = peaks(r.final, r.noise * abs(scale))
    rrel = rp / rp.max() if len(rp) else rp
    prel = pp / pp.max() if len(pp) else pp
    rows, used = [], set()
    for a, h in zip(ri, rrel, strict=True):
        j = int(np.argmin(np.abs(pi - a))) if len(pi) else -1
        if j >= 0 and abs(pi[j] - a) <= tol_points and j not in used:
            used.add(j)
            rows.append({"raw_cm1": float(axis[a]), "processed_cm1": float(axis[pi[j]]), "shift_cm1": float(abs(axis[pi[j]] - axis[a])),
                         "raw_rel_prominence": float(h), "processed_rel_prominence": float(prel[j]), "status": "kept"})  # fmt: skip
        else:
            rows.append({"raw_cm1": float(axis[a]), "processed_cm1": None, "shift_cm1": None,
                         "raw_rel_prominence": float(h), "processed_rel_prominence": None, "status": "lost"})  # fmt: skip
    for j in range(len(pi)):
        if j not in used:
            rows.append({"raw_cm1": None, "processed_cm1": float(axis[pi[j]]), "shift_cm1": None,
                         "raw_rel_prominence": None, "processed_rel_prominence": float(prel[j]), "status": "new"})  # fmt: skip
    return rows


RANK_METRICS = {
    "clear_peaks_lost": ("Fewest clear peaks lost", lambda pp: (pp["lost_clear"], pp["lost"], pp["max_shift_cm1"])),
    "peaks_kept_pct": ("Highest share of peaks kept", lambda pp: (-pp["matched"] / max(pp["n_peaks_raw"], 1), pp["lost_clear"], pp["max_shift_cm1"])),
    "max_shift": ("Smallest largest peak shift", lambda pp: (pp["max_shift_cm1"], pp["lost_clear"], pp["lost"])),
    "rel_prominence_change": ("Smallest median change in relative peak height", lambda pp: (pp["median_rel_prom_change"], pp["lost_clear"])),
}  # fmt: skip


def compare_configs(
    y, axis, configs: list[GoldConfig], metric: str = "clear_peaks_lost"
) -> list[dict]:
    """Run each configuration on the same spectrum; rank by the chosen metric (ties broken by config id)."""
    key = RANK_METRICS[metric][1]
    rows = []
    for cfg in configs:
        r = run(y, axis, cfg)
        pp = r.preservation
        rows.append({"name": cfg.name, "config_id": cfg.config_id, "baseline": cfg.baseline.method,
                     "smoothing": cfg.smoothing.method if cfg.smoothing.method == "none" else f"savgol w={cfg.smoothing.window} p={cfg.smoothing.polyorder}",
                     "normalization": cfg.normalization.method, "peaks_raw": pp["n_peaks_raw"], "kept": pp["matched"],
                     "kept_pct": 100 * pp["matched"] / max(pp["n_peaks_raw"], 1), "lost": pp["lost"], "clear_lost": pp["lost_clear"],
                     "clear_total": pp["n_clear_raw"], "new": pp["new"], "max_shift_cm1": pp["max_shift_cm1"],
                     "median_rel_prom_change": pp["median_rel_prom_change"], "_key": (key(pp), cfg.config_id)})  # fmt: skip
    rows.sort(key=lambda d: d["_key"])
    for rank, d in enumerate(rows, 1):
        d["rank"] = rank
        d.pop("_key")
    return rows


def threshold_sensitivity(spectra, axis, thresholds, base: QCConfig | None = None) -> list[dict]:
    """QC status counts as the high-absorbance threshold varies (other rules fixed). Metrics computed once."""
    base = base or QCConfig()
    Y = np.array(spectra, dtype=np.float64, copy=True)
    out = []
    for t in thresholds:
        cfg = QCConfig(**{**asdict(base), "high_ab_threshold": float(t)})
        m = spectrum_metrics(Y, axis, high_ab=float(t))
        st, _ = classify(m, cfg)
        c = {k: int((st == k).sum()) for k in ("ELIGIBLE", "WARNING", "EXCLUDED", "INVALID")}
        out.append({"high_ab_threshold": float(t), **c, "n": len(st)})
    return out


def export_document(r: SandboxResult, axis, lineage: dict, others: list[dict] | None = None) -> str:
    cfg = r.config
    return json.dumps({
        "label": EXPERIMENTAL, "gold_version": GOLD_VERSION, "config_id": cfg.config_id, "config": json.loads(cfg.canonical()),
        "lineage": lineage, "noise_quiet_AU": r.noise, "normalisation_applied": r.normalisation_ok,
        "peak_preservation": r.preservation, "configuration_comparison": others or [],
        "axis_cm1": [round(float(x), 6) for x in axis], "raw_absorbance": [float(x) for x in r.raw],
        "baseline": [float(x) for x in r.baseline], "processed": [float(x) for x in r.final],
    }, indent=1)  # fmt: skip
