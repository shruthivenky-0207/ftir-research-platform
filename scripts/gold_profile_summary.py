"""Summarize the full-population profile (MEASURED on all Silver spectra@v5) + pilot variability.

.venv/bin/python scripts/gold_profile_summary.py  ->  reports/phase4_silver_profile.json
"""

from __future__ import annotations

import collections
import json
from pathlib import Path

import numpy as np
import pandas as pd

from ftir_platform.gold.configuration import QCConfig
from ftir_platform.gold.spectral_qc import classify

ROOT = Path(__file__).resolve().parents[1]


def pct(s, q):
    s = s[np.isfinite(s)]
    return {f"p{x}": float(np.percentile(s, x)) for x in q}


def main() -> None:
    m = pd.concat(
        pd.read_parquet(p) for p in sorted((ROOT / "data/gold/profile_parts").glob("*.parquet"))
    )
    meta = pd.read_parquet(
        ROOT / "data/gold/silver_meta_v5.parquet",
        columns=["spectrum_id", "bronze_path", "qc_flags"],
    )
    m = m.merge(meta, on="spectrum_id", how="left", validate="one_to_one")
    m["sample"] = m.bronze_path.str.split("/").str[0]
    cols = [
        c
        for c in m.columns
        if c not in ("spectrum_id", "source_sha256", "bronze_path", "qc_flags", "sample")
    ]
    st, flags = classify({c: m[c].to_numpy() for c in cols}, QCConfig())
    m["status"] = st
    m["gold_flags"] = flags
    q = [1, 5, 25, 50, 75, 95, 99]
    out = {"measured_on": "ALL spectra in Silver spectra@v5", "n_spectra": len(m),
           "n_unique_ids": int(m.spectrum_id.nunique()), "n_tiles": int(m.source_sha256.nunique())}  # fmt: skip
    out["status_counts"] = m.status.value_counts().to_dict()
    out["status_by_sample"] = pd.crosstab(m["sample"], m.status).to_dict(orient="index")
    out["gold_flag_counts"] = dict(collections.Counter(f for x in flags for f in x).most_common())
    out["silver_flag_counts"] = dict(
        collections.Counter(f for x in m.qc_flags for f in list(x)).most_common()
    )
    hi = m.ab_max > 2.5
    out["high_absorbance"] = {
        "spectra_ab_max_gt_2_5": int(hi.sum()), "share": float(hi.mean()),
        "by_sample_share": m.groupby("sample").apply(lambda g: float((g.ab_max > 2.5).mean())).to_dict(),
        "tiles_with_any": int(m[hi].source_sha256.nunique()),
        "tile_share_distribution": pct(m.assign(h=hi).groupby("source_sha256").h.mean().to_numpy(), q),
        "frac_points_above_2_5_among_high": pct(m.loc[hi, "frac_above_high"].to_numpy(), q),
        "argmax_cm1_among_high_hist": pd.cut(m.loc[hi, "ab_argmax_cm1"], [1199, 1300, 1500, 1800, 2700, 2800, 3100, 3700, 4000]).value_counts().sort_index().astype(int).rename(str).to_dict(),
        "noisy_saturated_share_of_high": float((np.nan_to_num(m.loc[hi, "noise_saturated"]) > 5 * np.nan_to_num(m.loc[hi, "noise_quiet"])).mean()),
        "ab_max_dist": pct(m.ab_max.to_numpy(), q),
        "thresholds_sensitivity": {str(t): float((m.ab_max > t).mean()) for t in (1.5, 2.0, 2.5, 3.0, 3.5)},
    }  # fmt: skip
    out["noise_and_snr"] = {
        "noise_quiet_AU": pct(m.noise_quiet.to_numpy(), q),
        "snr": pct(m.snr.to_numpy(), q),
    }
    out["baseline_drift_AU(high_end - low_end)"] = pct(m.baseline_drift.to_numpy(), q)
    out["negative_ab"] = {
        "ab_min": pct(m.ab_min.to_numpy(), q),
        "share_min_lt_-0.1": float((m.ab_min < -0.1).mean()),
    }
    out["co2_excess_AU"] = pct(m.co2_excess.to_numpy(), q)
    out["nonfinite"] = {"spectra": int((m.n_nonfinite > 0).sum()), "points": int(m.n_nonfinite.sum()),
                        "tiles": int(m.loc[m.n_nonfinite > 0, "source_sha256"].nunique())}  # fmt: skip
    out["notes"] = [
        "h2o_roughness in this profile was computed on 1450-1750 cm^-1 (v1 region) and is NOT used: water-vapour flag disabled (see RULES).",
        "Sample 261005 has 0 spectra in Silver (cube-only, excluded in Phase 3).",
    ]  # fmt: skip
    # pilot variability (estimate from stratified pilot, not the full population)
    from deltalake import DeltaTable

    pre = DeltaTable(str(ROOT / "data/gold/delta/gold_preprocessed_spectra")).to_pandas(
        columns=["spectrum_id", "intensity", "sample_id", "source_sha256"]
    )
    rng = np.random.default_rng(20261110)
    s = pre.sample(min(1500, len(pre)), random_state=20261110)
    X = np.stack(s.intensity.to_numpy()).astype(np.float64)
    C = X @ X.T  # L2-normalized -> cosine similarity
    iu = np.triu_indices(len(s), 1)
    same_tile = (
        np.asarray(s.source_sha256, dtype=object)[:, None]
        == np.asarray(s.source_sha256, dtype=object)[None, :]
    )[iu]
    same_sample = (
        np.asarray(s.sample_id, dtype=object)[:, None]
        == np.asarray(s.sample_id, dtype=object)[None, :]
    )[iu]
    c = C[iu]
    out["pilot_variability_cosine_similarity_C_asls_l2"] = {
        "basis": "1,500 Gold-processed pilot spectra (estimate, not full population)",
        "within_tile_median": float(np.median(c[same_tile])),
        "within_sample_other_tiles_median": float(np.median(c[same_sample & ~same_tile])),
        "between_samples_median": float(np.median(c[~same_sample])),
    }  # fmt: skip
    del rng
    (ROOT / "reports/phase4_silver_profile.json").write_text(json.dumps(out, indent=2, default=str))
    print(
        json.dumps(
            {k: out[k] for k in ("n_spectra", "n_unique_ids", "status_counts", "gold_flag_counts")},
            indent=1,
        )
    )
    print(json.dumps(out["high_absorbance"], indent=1, default=str))
    print(json.dumps(out["pilot_variability_cosine_similarity_C_asls_l2"], indent=1))


if __name__ == "__main__":
    main()
