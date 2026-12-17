"""Discover and load LOCAL project data only. No AWS / Databricks / network access.

Sources (all produced earlier in this project and stored under data/ and reports/):
  pilot   data/gold/pilot_silver.parquet       36,864 REAL Silver spectra (read-only extract of
                                               workspace.ftir_silver.spectra@v5, 36 stratified tiles)
  gold    data/gold/delta/gold_preprocessed_spectra  local Phase 4 pilot Gold (C_asls_l2) - NOT lab-approved
  qc_pop  data/gold/profile_parts/*.parquet    per-spectrum QC metrics for ALL 3,056,640 Silver spectra
  tiles   data/gold/silver_tiles_v4.parquet    tile lineage (Drive id, S3 version, sha256 match)
  opus    data/samples/*.0                     real OPUS tiles (parsed with the validated reader)
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.compute as pc
import pyarrow.parquet as pq

from .spectral_adapter import SpectralSet

ROOT = Path(__file__).resolve().parents[2]
PILOT = ROOT / "data/gold/pilot_silver.parquet"
GOLD_DIR = ROOT / "data/gold/delta"
PROFILE_PARTS = ROOT / "data/gold/profile_parts"
TILES = ROOT / "data/gold/silver_tiles_v4.parquet"
PROFILE_SUMMARY = ROOT / "reports/phase4_silver_profile.json"
SAMPLES_DIR = ROOT / "data/samples"
# Bundle mode (Databricks App): a directory with the compact files built from the same local data
BUNDLE = Path(os.environ["FTIR_BUNDLE_DIR"]) if os.environ.get("FTIR_BUNDLE_DIR") else None
if BUNDLE is not None:
    PILOT = BUNDLE / "pilot_silver.parquet"
    TILES = BUNDLE / "silver_tiles_v4.parquet"
    PROFILE_SUMMARY = BUNDLE / "phase4_silver_profile.json"
    SAMPLES_DIR = BUNDLE / "samples"
GOLD_BUNDLE = BUNDLE / "gold_pilot.parquet" if BUNDLE else None
POP_BUNDLE = BUNDLE / "population_qc.parquet" if BUNDLE else None
RUNS_BUNDLE = BUNDLE / "gold_runs.parquet" if BUNDLE else None
SILVER_AXIS = (3996.3595174737193, 1199.860125182737, 882)


def silver_axis() -> np.ndarray:
    return np.linspace(*SILVER_AXIS[:2], SILVER_AXIS[2])


def available_sources() -> dict[str, bool]:
    return {
        "pilot": PILOT.exists(),
        "gold": GOLD_BUNDLE.exists()
        if BUNDLE
        else (GOLD_DIR / "gold_preprocessed_spectra").exists(),
        "qc_population": POP_BUNDLE.exists()
        if BUNDLE
        else (PROFILE_PARTS.exists() and any(PROFILE_PARTS.glob("*.parquet"))),
        "qc_summary": PROFILE_SUMMARY.exists(),
        "tiles": TILES.exists(),
        "opus_samples": SAMPLES_DIR.exists() and any(SAMPLES_DIR.glob("*.0")),
    }


def _split_path(bronze_path: pd.Series) -> pd.DataFrame:
    parts = bronze_path.str.split("/")
    return pd.DataFrame({"sample": parts.str[0], "region": parts.str[1],
                         "tile": parts.str[-1].str.removesuffix(".0")})  # fmt: skip


def pilot_channels() -> list[str]:
    """Spectral channels present in the pilot file (the compact bundle holds absorbance only)."""
    names = pq.read_schema(PILOT).names
    return [
        c for c in ("absorbance", "sample_single_channel", "reference_single_channel") if c in names
    ]


def pilot_index() -> pd.DataFrame:
    """Lightweight metadata for the pilot (no spectral arrays)."""
    cols = ["spectrum_id", "source_sha256", "bronze_path", "pixel_index", "pixel_row", "pixel_col",
            "qc_flags", "stratum"]  # fmt: skip
    df = pq.read_table(PILOT, columns=cols).to_pandas()
    df["qc_flags"] = df.qc_flags.map(lambda x: list(x) if x is not None else [])
    return pd.concat([df, _split_path(df.bronze_path)], axis=1)


def load_pilot_tile(source_sha256: str, channel: str = "absorbance") -> SpectralSet:
    """All 1,024 pixels of one real tile from the pilot extract (bounded read via row filter)."""
    if channel not in ("absorbance", "sample_single_channel", "reference_single_channel"):
        raise ValueError(channel)
    t = pq.read_table(PILOT, columns=["spectrum_id", "source_sha256", "bronze_path", "pixel_index",
                                      "pixel_row", "pixel_col", "qc_flags", channel],
                      filters=[("source_sha256", "=", source_sha256)])  # fmt: skip
    if t.num_rows == 0:
        raise KeyError(f"tile {source_sha256} not in local pilot")
    arr = pc.list_flatten(t[channel]).to_numpy(zero_copy_only=False).reshape(t.num_rows, -1)
    meta = t.drop([channel]).to_pandas()
    meta["qc_flags"] = meta.qc_flags.map(lambda x: list(x) if x is not None else [])
    meta = pd.concat([meta, _split_path(meta.bronze_path)], axis=1).sort_values("pixel_index")
    arr = arr[meta.index.to_numpy()]
    meta = meta.reset_index(drop=True)
    kind = "absorbance" if channel == "absorbance" else "single_channel"
    return SpectralSet(f"{meta.tile.iloc[0]} ({channel})", silver_axis(), arr, meta, "VERIFIED_REAL",
                       kind, "raw instrument measurement",
                       "Silver workspace.ftir_silver.spectra@v5 (local read-only pilot extract)",
                       total_available=1024)  # fmt: skip


@lru_cache(maxsize=1)
def _gold_table():
    if BUNDLE is not None:
        import pyarrow as pa

        parts = sorted(BUNDLE.glob("gold_pilot_part*.parquet")) or (
            [GOLD_BUNDLE] if GOLD_BUNDLE.exists() else []
        )
        return pa.concat_tables([pq.read_table(p) for p in parts]) if parts else None
    from deltalake import DeltaTable

    p = GOLD_DIR / "gold_preprocessed_spectra"
    if not p.exists():
        return None
    cols = ["spectrum_id", "config_id", "config_name", "intensity", "baseline_method", "baseline_params",
            "normalization", "qc_status"]  # fmt: skip
    return DeltaTable(str(p)).to_pyarrow_table(columns=cols)  # ~130 MB, read once per process


def load_gold_for(spectrum_ids: list[str]) -> pd.DataFrame:
    """Local Phase 4 pilot Gold rows (processed derivatives) for the given spectra, if present."""
    tb = _gold_table()
    if tb is None or not spectrum_ids:
        return pd.DataFrame()
    import pyarrow as pa

    ids = pa.array([str(x) for x in spectrum_ids], type=pa.string())
    sid = tb["spectrum_id"].cast(pa.string())
    return tb.filter(pc.is_in(sid, value_set=ids)).to_pandas()


def gold_runs() -> pd.DataFrame:
    if BUNDLE is not None:
        return pd.read_parquet(RUNS_BUNDLE) if RUNS_BUNDLE.exists() else pd.DataFrame()
    from deltalake import DeltaTable

    p = GOLD_DIR / "gold_processing_runs"
    return DeltaTable(str(p)).to_pandas() if p.exists() else pd.DataFrame()


def population_qc(
    columns=("ab_max", "ab_min", "snr", "frac_above_high", "noise_quiet"),
) -> pd.DataFrame:
    """Per-spectrum QC metrics for ALL Silver spectra (measured in Phase 4). Small columns only."""
    if BUNDLE is not None:
        have = pq.read_schema(POP_BUNDLE).names
        want = (["source_sha256"] if "source_sha256" in have else []) + [
            c for c in columns if c in have
        ]
        return pq.read_table(POP_BUNDLE, columns=want).to_pandas()  # same columns as local mode
    files = sorted(PROFILE_PARTS.glob("*.parquet"))
    return pd.concat((pq.read_table(f, columns=["source_sha256", *columns]).to_pandas() for f in files),
                     ignore_index=True)  # fmt: skip


def profile_summary() -> dict:
    return json.loads(PROFILE_SUMMARY.read_text()) if PROFILE_SUMMARY.exists() else {}


def tiles_lineage() -> pd.DataFrame:
    return pd.read_parquet(TILES) if TILES.exists() else pd.DataFrame()
