"""Phase 4 Level-2 benchmark: preprocessing variants A-D on a stratified real-data subset (local).

    .venv/bin/python scripts/gold_benchmark.py [--per-tile 60] [--seed 20261110]

Engineering comparison only: without a validated polymer reference library these numbers say
nothing about identification accuracy. Outputs reports/phase4_benchmark.json + overlay figures.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from ftir_platform.gold.configuration import VARIANTS  # noqa: E402
from ftir_platform.gold.preprocessing import peak_preservation, run_batch  # noqa: E402
from ftir_platform.gold.spectral_qc import region_mask  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
AXIS = np.linspace(3996.3595174737193, 1199.860125182737, 882)
SPACING = abs(AXIS[1] - AXIS[0])
FIG = ROOT / "reports/phase4_figures"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-tile", type=int, default=60)
    ap.add_argument("--seed", type=int, default=20261110)
    a = ap.parse_args()
    FIG.mkdir(parents=True, exist_ok=True)
    pilot = pd.read_parquet(ROOT / "data/gold/pilot_silver.parquet")
    sub = (pilot.groupby("source_sha256", group_keys=False)
           .apply(lambda g: g.sample(min(a.per_tile, len(g)), random_state=a.seed))
           .reset_index(drop=True))  # fmt: skip
    ab = np.stack(sub.absorbance.to_numpy()).astype(np.float32)
    quiet = region_mask(AXIS, "QUIET")
    res, out = {}, {"n_spectra": len(sub), "seed": a.seed, "per_tile": a.per_tile, "variants": {}}
    for name, cfg in VARIANTS.items():
        t0 = time.perf_counter()
        r = run_batch(ab, AXIS, cfg, bronze_paths=sub.bronze_path.tolist())
        el = time.perf_counter() - t0
        res[name] = r
        ok = np.isin(r.status, ["ELIGIBLE", "WARNING"])
        pp = [peak_preservation(ab[i].astype(np.float64), r.processed[i].astype(np.float64),
                                r.metrics["noise_quiet"][i], SPACING) for i in np.where(ok)[0]]  # fmt: skip
        ppd = pd.DataFrame(pp)
        corrected = r.processed[ok]
        # residual baseline (only meaningful before normalization): median level of quiet region
        resid = (
            np.nanmedian(corrected[:, quiet], axis=1)
            if cfg.normalization.method == "none"
            else None
        )
        noise_after = np.std(np.diff(corrected[:, quiet], n=2, axis=1), axis=1) / np.sqrt(6)
        out["variants"][name] = {
            "config_id": cfg.config_id, "seconds": round(el, 3), "spectra_per_s": round(len(sub) / el, 1),
            "stage_seconds": {k: round(v, 3) for k, v in r.stage_seconds.items()},
            "status_counts": pd.Series(r.status).value_counts().to_dict(),
            "processed": int(ok.sum()), "failed": int((r.status == "FAILED").sum()),
            "nonfinite_outputs": int((~np.isfinite(corrected)).sum()),
            "peaks_raw_median": float(ppd.n_peaks_raw.median()), "peaks_proc_median": float(ppd.n_peaks_proc.median()),
            "matched_frac_median": float((ppd.matched / ppd.n_peaks_raw.clip(lower=1)).median()),
            "lost_per_spectrum_mean": float(ppd.lost.mean()), "new_per_spectrum_mean": float(ppd.new.mean()),
            "max_shift_cm1_p95": float(ppd.max_shift_cm1.quantile(0.95)),
            "rel_prom_change_median": float(ppd.median_rel_prom_change.median()),
            "spectra_with_lost_peaks_frac": float((ppd.lost > 0).mean()),
            "residual_quiet_median_abs": float(np.nanmedian(np.abs(resid))) if resid is not None else None,
            "negative_points_frac_below_-0.02": float(np.mean(corrected < -0.02)) if cfg.normalization.method == "none" else None,
            "quiet_noise_median": float(np.median(noise_after)),
        }  # fmt: skip
        print(
            name,
            json.dumps(out["variants"][name]["status_counts"]),
            f"{out['variants'][name]['spectra_per_s']}/s",
        )
    # per-stratum peak preservation for the recommended candidate vs rubber-band
    strata = {}
    for name in ("B_asls", "B_rubberband", "C_asls_l2", "D_asls_sg_l2"):
        r = res[name]
        rows = []
        for i in np.where(np.isin(r.status, ["ELIGIBLE", "WARNING"]))[0]:
            p = peak_preservation(ab[i].astype(np.float64), r.processed[i].astype(np.float64),
                                  r.metrics["noise_quiet"][i], SPACING)  # fmt: skip
            rows.append({"stratum": sub.stratum.iloc[i], "lost": p["lost"], "new": p["new"],
                         "shift": p["max_shift_cm1"]})  # fmt: skip
        d = pd.DataFrame(rows).groupby("stratum").agg(n=("lost", "size"), lost_mean=("lost", "mean"),
                                                      new_mean=("new", "mean"), shift_p95=("shift", lambda s: s.quantile(.95)))  # fmt: skip
        strata[name] = d.round(3).to_dict(orient="index")
    out["per_stratum"] = strata
    out["status_by_stratum"] = pd.crosstab(sub.stratum, res["C_asls_l2"].status).to_dict(
        orient="index"
    )
    # ---- overlays: success + problem examples, deterministic picks
    r = res["B_asls"]
    picks = {}
    for st in ("clean", "random", "negative_ab", "high_ab", "nonfinite"):
        idx = np.where(sub.stratum.values == st)[0]
        if len(idx):
            picks[st] = idx[0]
    exc = np.where(r.status == "EXCLUDED")[0]
    if len(exc):
        picks["excluded_broadband"] = exc[0]
    warn_hi = [i for i in np.where(r.status == "WARNING")[0] if "HIGH_AB_BANDS" in r.gold_flags[i]]
    if warn_hi:
        picks["warning_high_ab_bands"] = warn_hi[0]
    fig, axes = plt.subplots(len(picks), 2, figsize=(14, 3.2 * len(picks)))
    for row, (label, i) in enumerate(picks.items()):
        ax0, ax1 = axes[row]
        ax0.plot(AXIS, ab[i], color="k", lw=0.8, label="Silver AB (as recorded)")
        for v, c in (("B_asls", "tab:blue"), ("B_rubberband", "tab:orange")):
            b = res[v].baseline[i]
            if np.isfinite(b).all():
                ax0.plot(AXIS, b, color=c, lw=0.8, ls="--", label=f"{v} baseline")
        ax0.invert_xaxis()
        ax0.set_title(f"{label}: status={r.status[i]} flags={r.gold_flags[i]}", fontsize=8)
        ax0.legend(fontsize=6)
        for v, c in (
            ("B_asls", "tab:blue"),
            ("B_rubberband", "tab:orange"),
            ("D_asls_sg_l2", "tab:green"),
        ):
            y = res[v].processed[i]
            if np.isfinite(y).all():
                yy = y / np.max(np.abs(y)) if v.startswith("D") else y
                ax1.plot(
                    AXIS, yy, color=c, lw=0.8, label=v + (" (scaled)" if v.startswith("D") else "")
                )
        ax1.invert_xaxis()
        ax1.set_title("processed (NaN-free variants only)", fontsize=8)
        ax1.legend(fontsize=6)
        ax1.set_xlabel("wavenumber (cm$^{-1}$)")
    fig.tight_layout()
    fig.savefig(FIG / "overlays_by_stratum.png", dpi=110)
    out["overlay_examples"] = {k: {"spectrum_id": sub.spectrum_id.iloc[v], "bronze_path": sub.bronze_path.iloc[v],
                                   "pixel_index": int(sub.pixel_index.iloc[v])} for k, v in picks.items()}  # fmt: skip
    (ROOT / "reports/phase4_benchmark.json").write_text(json.dumps(out, indent=2, default=str))
    print("wrote reports/phase4_benchmark.json and", FIG / "overlays_by_stratum.png")


if __name__ == "__main__":
    main()
