"""Phase 4 Gold validation (local, read-only against Silver).

    .venv/bin/python scripts/gold_validate.py [--store data/gold/delta] [--compare data/gold/delta_recovery_test]

Engineering checks (counts, keys, lineage, finiteness, determinism, Silver untouched) are reported
separately from scientific indicators (peak preservation), which are NOT a scientific acceptance.
Writes reports/phase4_gold_validation.json.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from deltalake import DeltaTable

from ftir_platform.gold.configuration import VARIANTS
from ftir_platform.gold.preprocessing import peak_preservation
from ftir_platform.silver_reader import silver_table

ROOT = Path(__file__).resolve().parents[1]
AXIS = np.linspace(3996.3595174737193, 1199.860125182737, 882)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--store", default=str(ROOT / "data/gold/delta"))
    ap.add_argument("--compare", default=str(ROOT / "data/gold/delta_recovery_test"))
    ap.add_argument("--variant", default="C_asls_l2")
    a = ap.parse_args()
    cfg = VARIANTS[a.variant]
    pilot = pd.read_parquet(ROOT / "data/gold/pilot_silver.parquet")
    qc = DeltaTable(f"{a.store}/gold_spectrum_qc").to_pandas()
    pre = DeltaTable(f"{a.store}/gold_preprocessed_spectra").to_pandas()
    ex = DeltaTable(f"{a.store}/gold_processing_exceptions").to_pandas()
    runs = DeltaTable(f"{a.store}/gold_processing_runs").to_pandas()
    pre = pre[pre.config_id == cfg.config_id]
    ex = ex[ex.config_id == cfg.config_id]
    eng, res = {}, {}

    def check(name, ok, value):
        eng[name] = {"pass": bool(ok), "value": value}
        print(("PASS" if ok else "FAIL"), name, value)

    check(
        "every_input_has_one_qc_row",
        set(qc.spectrum_id) == set(pilot.spectrum_id) and len(qc) == len(pilot),
        len(qc),
    )
    acc = len(pre) + len(ex)
    check("processed + exceptions == inputs (mutually exclusive)",
          acc == len(pilot) and not set(pre.spectrum_id) & set(ex.spectrum_id), {"processed": len(pre), "exceptions": len(ex)})  # fmt: skip
    check("no_duplicate_business_keys",
          not qc.duplicated(["spectrum_id", "qc_version"]).any() and not pre.duplicated(["spectrum_id", "config_id"]).any(), 0)  # fmt: skip
    lin = qc[["drive_file_id", "s3_version_id", "bronze_uri", "source_sha256"]].isna().sum().sum()
    check(
        "lineage_complete (Gold->Silver->Bronze->Drive)",
        lin == 0 and (qc.silver_spectra_version == 5).all(),
        int(lin),
    )
    arr = np.stack(pre.intensity.to_numpy())
    check("processed_outputs_finite", np.isfinite(arr).all(), int((~np.isfinite(arr)).sum()))
    if cfg.normalization.method == "l2":
        check(
            "l2_norm_is_1",
            np.allclose(np.linalg.norm(arr.astype(np.float64), axis=1), 1, atol=1e-5),
            "atol 1e-5 (float32)",
        )
    check("exceptions_have_reasons", (ex.explanation.str.len() > 0).all() and ex.category.isin(["INVALID", "EXCLUDED", "FAILED"]).all(),
          ex.category.value_counts().to_dict())  # fmt: skip
    check(
        "runs_committed", (runs.status == "COMMITTED").any(), runs.status.value_counts().to_dict()
    )
    # determinism across independent stores (normal run vs crash+resume)
    if Path(a.compare).exists():
        p2 = DeltaTable(f"{a.compare}/gold_preprocessed_spectra").to_pandas()
        p2 = p2[p2.config_id == cfg.config_id].set_index("spectrum_id").loc[pre.spectrum_id]
        same = np.array_equal(np.stack(p2.intensity.to_numpy()), arr)
        check("bitwise_identical_after_crash_and_resume", same, len(p2))
    # Silver untouched: latest versions unchanged since the Gold input snapshot was pinned
    sv = {n: silver_table(n).version() for n in ("spectra", "opus_tiles", "quarantine")}
    check("silver_versions_unchanged", sv == {"spectra": 5, "opus_tiles": 4, "quarantine": 3}, sv)

    # ---- scientific indicators (engineering tolerances, NOT scientific acceptance)
    raw = pilot.set_index("spectrum_id").loc[pre.spectrum_id]
    rab = np.stack(raw.absorbance.to_numpy()).astype(np.float64)
    noise = qc.set_index("spectrum_id").loc[pre.spectrum_id].noise_quiet.to_numpy()
    rng = np.random.default_rng(20261110)
    idx = rng.choice(len(pre), size=min(4000, len(pre)), replace=False)
    pp = pd.DataFrame(
        [
            peak_preservation(rab[i], arr[i].astype(np.float64), noise[i], abs(AXIS[1] - AXIS[0]))
            for i in idx
        ]
    )
    res = {
        "sampled_spectra": len(idx),
        "max_shift_cm1_p95": float(pp.max_shift_cm1.quantile(0.95)),
        "max_shift_cm1_max": float(pp.max_shift_cm1.max()),
        "spectra_with_lost_peaks_frac": float((pp.lost > 0).mean()),
        "lost_peaks_per_spectrum_mean": float(pp.lost.mean()),
        "new_peaks_per_spectrum_mean": float(pp.new.mean()),
        "rel_prominence_change_median": float(pp.median_rel_prom_change.median()),
        "clear_peaks_total": int(pp.n_clear_raw.sum()), "clear_peaks_lost": int(pp.lost_clear.sum()),
        "clear_peak_loss_rate": float(pp.lost_clear.sum() / max(pp.n_clear_raw.sum(), 1)),
        "tolerances_engineering": {"max_shift_cm1": 6.35, "clear_peak_loss_rate": 0.02,
                                   "rel_prominence_change_median": 0.05},
        "note": "Per-spectrum 'any peak lost' is dominated by marginal noise-level peaks near the detection threshold (diagnosed: 80% of lost peaks < 2x threshold, mostly 1800-2700 cm^-1), so acceptance uses the clear-peak loss rate. Engineering tolerances (2 grid points < 8 cm^-1 resolution). Scientific acceptance pending researcher review and a polymer reference library.",
    }  # fmt: skip
    res["within_engineering_tolerances"] = (
        res["max_shift_cm1_p95"] <= 6.35
        and res["rel_prominence_change_median"] <= 0.05
        and res["clear_peak_loss_rate"] <= 0.02
    )
    out = {
        "engineering": eng,
        "scientific_indicators": res,
        "variant": a.variant,
        "config_id": cfg.config_id,
    }
    (ROOT / "reports/phase4_gold_validation.json").write_text(
        json.dumps(out, indent=2, default=str)
    )
    print(json.dumps(res, indent=1))
    return 0 if all(v["pass"] for v in eng.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
