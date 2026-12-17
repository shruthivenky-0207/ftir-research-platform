"""Calculation engine: cached, bounded access to local data for pages AND the Research Copilot.

No Streamlit and no network here. Everything reads files produced earlier in the project (see
data/local_loader.py). Derived tables are written only under data/derived/dashboard/, versioned by the QC
configuration hash, and never overwrite Bronze/Silver/Gold.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
from data import local_loader as L
from data.spectral_adapter import SpectralSet

from ftir_platform.gold.configuration import EXCLUDED_SAMPLE_PREFIXES, QCConfig
from ftir_platform.gold.spectral_qc import RULES, classify, spectrum_metrics

from .metric_registry import Scope
from .sample_registry import SampleRegistry, build_registry, opus_metadata

ROOT = L.ROOT
INVENTORY = ROOT / "reports/google_drive_inventory.csv"
PILOT_TILES = ROOT / "data/gold/pilot_tiles.csv"
DERIVED = ROOT / "data/derived/dashboard"
SILVER_SOURCE = "Silver workspace.ftir_silver.spectra@v5 (local read-only extract)"
PROFILE_SOURCE = (
    "Phase 4 per-spectrum QC metrics for all Silver spectra (data/gold/profile_parts, local)"
)
MAX_TILES_CACHED = 12
STORED_HIGH_AB = (
    2.5  # threshold at which Phase 4 measured frac_above_high / noise_saturated for all spectra
)


# ---------------------------------------------------------------------------- registry
@lru_cache(maxsize=1)
def registry() -> SampleRegistry:
    inv = pd.read_csv(INVENTORY, usecols=["relative_path", "extension", "modified_time"]) if INVENTORY.exists() \
        else pd.DataFrame(columns=["relative_path", "extension", "modified_time"])  # fmt: skip
    tiles = L.tiles_lineage()
    slice_ = (
        pd.read_csv(PILOT_TILES, usecols=["source_sha256", "stratum"])
        if PILOT_TILES.exists()
        else None
    )
    meta = {}
    if L.SAMPLES_DIR.exists():
        folders = (
            {
                r.bronze_path.rsplit("/", 1)[-1]: r.bronze_path.split("/")[0]
                for r in tiles.itertuples()
            }
            if len(tiles)
            else {}
        )
        for f in sorted(L.SAMPLES_DIR.glob("*.0")):
            m = opus_metadata(f)
            if m and f.name in folders:
                meta.setdefault(folders[f.name], m)
    return build_registry(inv, tiles, L.profile_summary(), slice_, meta, EXCLUDED_SAMPLE_PREFIXES)


def sample_of_tile(tile_id: str):
    hit = registry().find_tile(tile_id)
    return hit if hit else (None, None)


# ---------------------------------------------------------------------------- spectra
@lru_cache(maxsize=MAX_TILES_CACHED)
def tile_set(tile_id: str, channel: str = "absorbance") -> SpectralSet:
    return L.load_pilot_tile(tile_id, channel)


def tile_scope(tile_id: str) -> Scope:
    rec, t = sample_of_tile(tile_id)
    label = (
        f"Tile {t.file_name.removesuffix('.0')} (sample {rec.sample_id})"
        if t
        else f"Tile {tile_id[:12]}…"
    )
    return Scope("TILE", label, SILVER_SOURCE)


def pixel_index(s: SpectralSet, row: int, col: int) -> int | None:
    if not s.has_coordinates():
        return None
    hit = s.meta.index[(s.meta.pixel_row == row) & (s.meta.pixel_col == col)]
    return int(hit[0]) if len(hit) else None


# ---------------------------------------------------------------------------- QC
def qc_hash(cfg: QCConfig) -> str:
    return hashlib.sha256(json.dumps(asdict(cfg), sort_keys=True).encode()).hexdigest()[:12]


def population_tile_qc(cfg: QCConfig | None = None) -> pd.DataFrame:
    """Per-tile QC counts for ALL 2,985 Silver tiles, re-derived from the stored Phase 4 per-spectrum metrics.

    Cached as a derived, versioned file: data/derived/dashboard/tile_qc_<qc hash>.parquet.
    """
    cfg = cfg or QCConfig()
    if cfg.high_ab_threshold != STORED_HIGH_AB:
        raise ValueError(
            f"stored full-Silver metrics (frac_above_high, noise_saturated) were measured at a high-absorbance threshold of "
            f"{STORED_HIGH_AB:g}; they cannot be re-classified exactly at {cfg.high_ab_threshold:g}"
        )
    out = DERIVED / f"tile_qc_{qc_hash(cfg)}.parquet"
    if out.exists():
        return pd.read_parquet(out)
    return _build_population_tile_qc(cfg, out)


@lru_cache(maxsize=2)
def _build_population_tile_qc(cfg: QCConfig, out: Path) -> pd.DataFrame:
    if not L.available_sources()["qc_population"]:
        return pd.DataFrame()
    cols = ("n_nonfinite", "ab_max", "ab_min", "frac_above_high", "noise_quiet", "signal", "snr", "co2_excess",
            "h2o_roughness", "baseline_drift", "noise_saturated", "ptp")  # fmt: skip
    df = L.population_qc(cols)
    m = {c: df[c].to_numpy() for c in cols}
    status, flags = classify(m, cfg)
    t = pd.DataFrame({"source_sha256": df.source_sha256.to_numpy(), "status": status})
    for code in ("HIGH_AB_BANDS", "HIGH_AB_BROADBAND", "NOISY_SATURATED", "NEGATIVE_AB", "LOW_SNR", "CO2_INTERFERENCE",
                 "FLAT_SPECTRUM", "NONFINITE"):  # fmt: skip
        t[code] = np.fromiter((code in f for f in flags), bool, len(flags))
    ct = pd.crosstab(t.source_sha256, t.status).reindex(
        columns=["ELIGIBLE", "WARNING", "EXCLUDED", "INVALID"], fill_value=0
    )
    fl = t.groupby("source_sha256")[[c for c in t.columns if c.isupper() and c != "status"]].sum()
    res = pd.concat(
        [t.groupby("source_sha256").size().rename("n_spectra"), ct, fl], axis=1
    ).reset_index()
    lin = L.tiles_lineage()
    if len(lin):
        res = res.merge(lin[["source_sha256", "bronze_path"]], on="source_sha256", how="left")
        res["sample_folder"] = res.bronze_path.str.split("/").str[0]
        res["tile_file"] = res.bronze_path.str.rsplit("/", n=1).str[-1]
    res["warning_rate_pct"] = 100.0 * res.WARNING / res.n_spectra
    res["qc_config_hash"] = qc_hash(cfg)
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        res.to_parquet(out, index=False)
    except OSError:
        pass  # cache is optional
    return res


def status_counts(status) -> dict[str, int]:
    st = np.asarray(status)
    return {k: int((st == k).sum()) for k in ("ELIGIBLE", "WARNING", "EXCLUDED", "INVALID")}


@lru_cache(maxsize=96)
def tile_qc(tile_id: str, cfg: QCConfig) -> tuple[np.ndarray, list[list[str]], dict]:
    s = tile_set(tile_id, "absorbance")
    m = spectrum_metrics(np.asarray(s.spectra, np.float64), s.axis, high_ab=cfg.high_ab_threshold)
    status, flags = classify(m, cfg)
    return status, flags, m


def classify_set(s: SpectralSet, cfg: QCConfig):
    """QC on an in-memory set (uploads). Input is copied; never modified."""
    m = spectrum_metrics(
        np.array(s.spectra, dtype=np.float64, copy=True), s.axis, high_ab=cfg.high_ab_threshold
    )
    status, flags = classify(m, cfg)
    return status, flags, m


THRESHOLD_CHECKS = [  # (flag, metric key, comparison text, cfg attr)  - mirrors spectral_qc.classify
    ("NONFINITE", "n_nonfinite", "number of missing points > 0", None),
    ("FLAT_SPECTRUM", "ptp", "peak-to-peak absorbance < 0.000001", None),
    ("HIGH_AB_BANDS", "ab_max", "maximum absorbance > {high_ab_threshold}", "high_ab_threshold"),
    ("HIGH_AB_BROADBAND", "frac_above_high", "share of points above {high_ab_threshold} ≥ {broadband_frac}", "broadband_frac"),
    ("NEGATIVE_AB", "ab_min", "minimum absorbance < {negative_ab_threshold}", "negative_ab_threshold"),
    ("LOW_SNR", "snr", "signal-to-noise < {min_snr}", "min_snr"),
    ("CO2_INTERFERENCE", "co2_excess", "CO₂ band excess > {co2_threshold} absorbance units", "co2_threshold"),
    ("NOISY_SATURATED", "noise_saturated", "noise among saturated points > {noisy_sat_factor} × quiet-region noise", "noisy_sat_factor"),
]  # fmt: skip


def diagnose(m: dict, i: int, status, flags, cfg: QCConfig) -> dict:
    """Exact QC evidence for spectrum i: every rule, the measured value, the threshold and the outcome."""
    c = asdict(cfg)
    rows = []
    for code, key, text, _attr in THRESHOLD_CHECKS:
        val = m[key][i]
        rows.append({"rule": code, "test": text.format(**c), "measured": None if not np.isfinite(val) else float(val),
                     "triggered": code in flags[i], "definition": RULES.get(code, "")})  # fmt: skip
    return {"status": str(status[i]), "flags": list(flags[i]), "checks": rows,
            "ab_max_at_cm1": None if not np.isfinite(m["ab_argmax_cm1"][i]) else float(m["ab_argmax_cm1"][i]),
            "qc_config": c, "qc_config_hash": qc_hash(cfg)}  # fmt: skip


# ---------------------------------------------------------------------------- full Silver
def full_silver_scope() -> Scope:
    return Scope(
        "FULL_SILVER",
        "All Silver spectra (3 samples' decoded tiles)",
        "reports/phase4_silver_profile.json",
    )


def local_slice_scope() -> Scope:
    return Scope("LOCAL_SLICE", "Local 36-tile slice", SILVER_SOURCE)


def full_silver_counts() -> dict:
    p = L.profile_summary()
    return {k: int(v) for k, v in p.get("status_counts", {}).items()} if p else {}


def slice_counts(cfg: QCConfig | None = None) -> dict[str, int]:
    """QC status counts over the whole local slice, from the population metrics (no spectra loaded)."""
    cfg = cfg or QCConfig()
    if not PILOT_TILES.exists():
        return {}
    ids = set(pd.read_csv(PILOT_TILES, usecols=["source_sha256"]).source_sha256)
    if cfg.high_ab_threshold != STORED_HIGH_AB:  # recompute exactly from the local spectra
        tot = dict.fromkeys(("ELIGIBLE", "WARNING", "EXCLUDED", "INVALID"), 0)
        for sha in sorted(ids):
            for k_, v in status_counts(tile_qc(sha, cfg)[0]).items():
                tot[k_] += v
        return tot
    t = population_tile_qc(cfg)
    if not len(t):
        return {}
    sub = t[t.source_sha256.isin(ids)]
    return {k: int(sub[k].sum()) for k in ("ELIGIBLE", "WARNING", "EXCLUDED", "INVALID")}


# ---------------------------------------------------------------------------- anomaly (cached per tile + parameters)
@lru_cache(maxsize=24)
def tile_anomaly(
    tile_id: str,
    method: str,
    k: int = 5,
    size: int = 3,
    threshold: float = 3.5,
    shape_only: bool = False,
):
    from .anomaly import score

    return score(
        tile_set(tile_id, "absorbance"),
        method,
        k=k,
        size=size,
        threshold=threshold,
        shape_only=shape_only,
    )


def anomaly_for(s: SpectralSet, tile_id: str | None, method: str, **kw):
    """Cached for local-slice tiles; computed directly for uploads (never cached across files)."""
    from .anomaly import score

    if tile_id and not tile_id.startswith("upload:"):
        return tile_anomaly(tile_id, method, **kw)
    return score(s, method, **kw)


@lru_cache(maxsize=1)
def _population_ab_max() -> np.ndarray:
    return L.population_qc(("ab_max",)).ab_max.to_numpy()


def population_above(threshold: float) -> tuple[int, int]:
    """Exact count of full-Silver spectra whose stored maximum absorbance exceeds `threshold` (and the total)."""
    v = _population_ab_max()
    return int((np.nan_to_num(v, nan=-np.inf) > threshold).sum()), int(v.size)
