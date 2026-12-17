"""Build the reproducible, stratified real-data pilot from Silver spectra@v5 (read-only, local).

    .venv/bin/python scripts/gold_build_pilot.py [--tiles-per-stratum 4] [--seed 20261110]

Tile strata are defined from Silver's own qc_flags (per tile, per sample):
  clean          tiles with zero Silver flags
  high_ab        tiles with the highest share of AB_ABOVE_2_5 pixels
  nonfinite      tiles containing NONFINITE_VALUES pixels
  negative_ab    tiles with the highest share of AB_BELOW_NEG_0_1 pixels
  random         uniform random tiles
Output (git-ignored): data/gold/pilot_silver.parquet (all channels for every pixel of the
selected tiles) + data/gold/pilot_tiles.csv (selection manifest with strata and seed).
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.dataset as ds

from ftir_platform.silver_reader import s3fs, snapshot_files

ROOT = Path(__file__).resolve().parents[1]
META = ROOT / "data/gold/silver_meta_v5.parquet"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tiles-per-stratum", type=int, default=4)
    ap.add_argument("--seed", type=int, default=20261110)
    a = ap.parse_args()
    rng = np.random.default_rng(a.seed)
    m = pd.read_parquet(META, columns=["source_sha256", "bronze_path", "qc_flags"])
    m["sample"] = m.bronze_path.str.split("/").str[0]
    for f in ("AB_ABOVE_2_5", "AB_BELOW_NEG_0_1", "NONFINITE_VALUES"):
        m[f] = m.qc_flags.map(lambda x, f=f: f in list(x))
    m["any"] = m.qc_flags.map(len) > 0
    t = m.groupby(["sample", "source_sha256", "bronze_path"]).agg(
        hi=("AB_ABOVE_2_5", "mean"), neg=("AB_BELOW_NEG_0_1", "mean"),
        nf=("NONFINITE_VALUES", "sum"), anyf=("any", "sum")).reset_index().sort_values("bronze_path")  # fmt: skip
    k, picks = a.tiles_per_stratum, []
    for _sample, g in t.groupby("sample"):
        strata = {
            "clean": g[g.anyf == 0],
            "high_ab": g.nlargest(k * 3, "hi"),
            "nonfinite": g[g.nf > 0],
            "negative_ab": g.nlargest(k * 3, "neg"),
            "random": g,
        }
        chosen = set()
        for name, cand in strata.items():
            cand = cand[~cand.source_sha256.isin(chosen)]
            if len(cand) == 0:
                continue
            sel = cand.sample(min(k, len(cand)), random_state=int(rng.integers(1 << 31)))
            chosen |= set(sel.source_sha256)
            picks.append(sel.assign(stratum=name))
    sel = pd.concat(picks)
    sel.assign(seed=a.seed).to_csv(ROOT / "data/gold/pilot_tiles.csv", index=False)
    files, _ = snapshot_files("spectra", 5)
    dset = ds.dataset(files, format="parquet", filesystem=s3fs())
    cols = ["spectrum_id", "source_sha256", "bronze_path", "pixel_index", "pixel_row", "pixel_col",
            "first_wavenumber_cm1", "last_wavenumber_cm1", "absorbance", "sample_single_channel",
            "reference_single_channel", "qc_flags"]  # fmt: skip
    tb = dset.to_table(columns=cols, filter=ds.field("source_sha256").isin(list(sel.source_sha256)))
    df = tb.to_pandas()
    df = df.merge(sel[["source_sha256", "stratum"]], on="source_sha256")
    assert len(df) == 1024 * len(sel), f"expected {1024 * len(sel)} pixels, got {len(df)}"
    df.to_parquet(ROOT / "data/gold/pilot_silver.parquet")
    print(sel.groupby(["sample", "stratum"]).size().to_string())
    print(f"pilot: {len(sel)} tiles, {len(df):,} spectra -> data/gold/pilot_silver.parquet")


if __name__ == "__main__":
    main()
