"""Controlled evaluation of the baseline (dashboard) detector vs the enhanced quality layer.

No lab-reviewed artifact examples exist in the project (searched reports/, dashboard/, Bronze evidence),
so this suite measures behaviour on CONTROLLED SYNTHETIC DEFECTS injected into in-memory copies of real
tiles. Defective spectra are evaluation inputs only: they are never written to Silver and never stand in
for the dataset. Conclusions are therefore limited to these defect models.

Positives (should be flagged as acquisition artifacts), one defect type per tile copy, several
non-adjacent instances per copy, targets drawn from background-like pixels (population z < 2):
  SPIKE_STRONG / SPIKE_WEAK   +20 / +8 local-noise sigma at one point (>= 1300 cm^-1)
  DEAD_ELEMENT                ScSm collapses to 1e-4 x its median (AB recomputed as log10(ScRf/ScSm))
  NAN_DROPOUT                 5 points NaN in AB and ScSm
  FLAT                        AB constant (pixel median)
  OFFSET_STRONG / OFFSET_WEAK broadband +0.10 / +0.02 AU
  DRIFT                       linear ramp, 0.10 AU end to end
  STRIPE_ROW / STRIPE_COL     +0.02 AU on every pixel of one detector row / column
Negatives (should NOT be flagged as artifacts):
  UNTOUCHED                   real pixels of the unmodified tile (defines the false-flag budget)
  PARTICLE_PATCH_3 / _5       coherent 3x3 / 5x5 block of REAL particle spectra transplanted from a
                              particle region of another real tile into a background area
  PARTICLE_PIXEL_1            one real particle spectrum (ambiguous: sub-pixel particle) - reported apart
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from ..gold.spectral_qc import spectrum_metrics
from .baseline import dashboard_score, robust_scale, spatial_reference
from .config import SilverV2Config
from .quality import tile_quality

POSITIVE = ("SPIKE_STRONG", "SPIKE_WEAK", "DEAD_ELEMENT", "NAN_DROPOUT", "FLAT", "OFFSET_STRONG",
            "OFFSET_WEAK", "DRIFT", "STRIPE_ROW", "STRIPE_COL")  # fmt: skip
NEGATIVE = ("PARTICLE_PATCH_3", "PARTICLE_PATCH_5", "PARTICLE_PIXEL_1")
EXPECTED_CODE = {"SPIKE_STRONG": "SPIKE", "SPIKE_WEAK": "SPIKE", "DEAD_ELEMENT": "DEAD_ELEMENT",
                 "NAN_DROPOUT": "NONFINITE", "FLAT": "FLAT", "OFFSET_STRONG": "ISOLATED_BROADBAND",
                 "OFFSET_WEAK": "ISOLATED_BROADBAND", "DRIFT": "DRIFT_OUTLIER",
                 "STRIPE_ROW": "STRIPE_ROW", "STRIPE_COL": "STRIPE_COL"}  # fmt: skip
INSTANCES = 4


def detect(ab, sm, rf, axis, rows, cols, cfg: SilverV2Config) -> dict:
    """Run both detectors on one (possibly modified) tile. Returns per-pixel arrays."""
    sref = spatial_reference(ab, rows, cols, cfg.baseline_detector.size)
    ok = np.isfinite(ab).all(1)
    rs = robust_scale(ab) if ok.sum() >= 10 else None
    out = {}
    for m in cfg.baseline_detector.methods:
        r = dashboard_score(ab, rows, cols, m, k=cfg.baseline_detector.k, threshold=cfg.baseline_detector.threshold,
                            spatial=sref, scale=rs)  # fmt: skip
        out[f"{m}_z"] = r["robust_z"]
        out[f"{m}_flag"] = r["flagged"]
    q = tile_quality(ab, sm, rf, axis, rows, cols, cfg.enhanced,
                     gold_metrics=spectrum_metrics(ab, axis), spatial_ref=sref, robust=rs)  # fmt: skip
    out["artifact_score"] = q["pixel"]["artifact_score"]
    out["artifact"] = q["pixel"]["artifact_candidate"]
    out["codes"] = q["codes"]
    out["population_z"] = q["pixel"]["population_z"]
    out["coherent"] = np.array(["COHERENT_REGION" in c for c in q["codes"]])
    return out


def _local_sigma(y: np.ndarray, j: int) -> float:
    lo, hi = max(1, j - 16), min(len(y) - 1, j + 16)
    d2 = np.diff(y[lo - 1 : hi + 1], 2)
    return float(1.4826 * np.median(np.abs(d2 - np.median(d2))) / np.sqrt(6.0)) or 1e-4


def _targets(rng, pop_z, rows, cols, k, exclude=None, margin=0):
    R, C = rows.max() + 1, cols.max() + 1
    cand = np.where((np.nan_to_num(pop_z, nan=9) < 2.0) & (rows >= margin) & (cols >= margin)
                    & (rows < R - margin) & (cols < C - margin))[0]  # fmt: skip
    if exclude is not None:
        cand = cand[~np.isin(cand, exclude)]
    rng.shuffle(cand)
    chosen = []
    for i in cand:
        if all(max(abs(rows[i] - rows[j]), abs(cols[i] - cols[j])) >= 4 for j in chosen):
            chosen.append(int(i))
        if len(chosen) == k:
            break
    return np.array(chosen, dtype=int)


def inject(kind: str, ab, sm, rf, axis, rows, cols, pop_z, rng, donor=None):
    """Return modified copies (ab, sm, rf) and the indices of the affected pixels."""
    ab, sm, rf = (
        ab.astype(np.float64).copy(),
        sm.astype(np.float64).copy(),
        rf.astype(np.float64).copy(),
    )
    hi_axis = np.where(axis >= 1300.0)[0]
    if kind in ("STRIPE_ROW", "STRIPE_COL"):
        line = rng.integers(2, (rows.max() if kind == "STRIPE_ROW" else cols.max()) - 1)
        tgt = np.where((rows if kind == "STRIPE_ROW" else cols) == line)[0]
        ab[tgt] += 0.02
        return ab, sm, rf, tgt
    if kind.startswith("PARTICLE_PATCH") or kind == "PARTICLE_PIXEL_1":
        size = {"PARTICLE_PATCH_3": 3, "PARTICLE_PATCH_5": 5, "PARTICLE_PIXEL_1": 1}[kind]
        d_ab, d_sm, d_rf, d_rows, d_cols, centre = donor
        h = size // 2
        t = _targets(rng, pop_z, rows, cols, 1, margin=h + 1)
        if not len(t):
            return ab, sm, rf, np.array([], int)
        tr, tc = rows[t[0]], cols[t[0]]
        dr, dc = d_rows[centre], d_cols[centre]
        tgt = []
        for a in range(-h, h + 1):
            for b in range(-h, h + 1):
                i = np.where((rows == tr + a) & (cols == tc + b))[0]
                j = np.where((d_rows == dr + a) & (d_cols == dc + b))[0]
                if len(i) and len(j):
                    ab[i[0]], sm[i[0]], rf[i[0]] = d_ab[j[0]], d_sm[j[0]], d_rf[j[0]]
                    tgt.append(int(i[0]))
        return ab, sm, rf, np.array(tgt, dtype=int)
    tgt = _targets(rng, pop_z, rows, cols, INSTANCES)
    for i in tgt:
        if kind.startswith("SPIKE"):
            j = int(rng.choice(hi_axis[2:-2]))
            ab[i, j] += (20.0 if kind == "SPIKE_STRONG" else 8.0) * _local_sigma(ab[i], j)
        elif kind == "DEAD_ELEMENT":
            sm[i] = np.full_like(sm[i], 1e-4 * np.median(sm[i]))
            with np.errstate(all="ignore"):
                ab[i] = np.log10(rf[i] / sm[i])
        elif kind == "NAN_DROPOUT":
            jj = rng.choice(len(axis), 5, replace=False)
            ab[i, jj] = np.nan
            sm[i, jj] = np.nan
        elif kind == "FLAT":
            ab[i] = np.median(ab[i])
        elif kind.startswith("OFFSET"):
            ab[i] += 0.10 if kind == "OFFSET_STRONG" else 0.02
        elif kind == "DRIFT":
            ab[i] += np.linspace(0.0, 0.10, len(axis))
    return ab, sm, rf, tgt


def find_donor(tiles: list[dict], cfg: SilverV2Config):
    """A real particle region: the tile/pixel with the most coherent neighbours and highest population z
    whose full 5x5 neighbourhood is also COHERENT_REGION or high-signal."""
    best = None
    for t in tiles:
        d = t["clean"]
        coh = d["coherent"]
        for i in np.where(coh)[0]:
            r, c = t["rows"][i], t["cols"][i]
            win = (np.abs(t["rows"] - r) <= 2) & (np.abs(t["cols"] - c) <= 2)
            if win.sum() < 25:
                continue
            frac = coh[win].mean()
            key = (frac, float(np.nan_to_num(d["population_z"][i])))
            if best is None or key > best[0]:
                best = (key, t, int(i))
    if best is None:
        return None
    _, t, i = best
    return (t["ab"], t["sm"], t["rf"], t["rows"], t["cols"], i), t["tile_id"], best[0]


def evaluate(
    tiles: list[dict], axis: np.ndarray, cfg: SilverV2Config | None = None, seed: int = 20261121
) -> dict:
    """tiles: [{tile_id, sample_id, ab, sm, rf, rows, cols}] of REAL decoded tiles. Returns instance-level
    records and summary tables (detection / false-flag rates by defect type and dataset)."""
    cfg = cfg or SilverV2Config()
    for t in tiles:
        t["clean"] = detect(t["ab"], t["sm"], t["rf"], axis, t["rows"], t["cols"], cfg)
    donor, donor_tile, donor_key = find_donor(tiles, cfg) or (None, None, None)
    recs = []
    methods = cfg.baseline_detector.methods
    for ti, t in enumerate(tiles):
        rng = np.random.default_rng(seed + ti)
        pz = t["clean"]["population_z"]
        # untouched real pixels: budget
        for i in range(len(t["rows"])):
            c = t["clean"]
            recs.append({"tile_id": t["tile_id"], "sample_id": t["sample_id"], "kind": "UNTOUCHED", "positive": False,
                         **{f"{m}_flag": bool(c[f"{m}_flag"][i]) for m in methods},
                         **{f"{m}_z": float(np.nan_to_num(c[f"{m}_z"][i], nan=-np.inf)) for m in methods},
                         "artifact": bool(c["artifact"][i]), "artifact_score": float(c["artifact_score"][i]),
                         "expected_code_hit": None, "coherent": bool(c["coherent"][i])})  # fmt: skip
        kinds = list(POSITIVE) + ([k for k in NEGATIVE] if donor is not None else [])
        for kind in kinds:
            if kind in NEGATIVE and t["tile_id"] == donor_tile:
                continue
            ab, sm, rf, tgt = inject(
                kind, t["ab"], t["sm"], t["rf"], axis, t["rows"], t["cols"], pz, rng, donor
            )
            if not len(tgt):
                continue
            d = detect(ab, sm, rf, axis, t["rows"], t["cols"], cfg)
            for i in tgt:
                recs.append({"tile_id": t["tile_id"], "sample_id": t["sample_id"], "kind": kind,
                             "positive": kind in POSITIVE,
                             **{f"{m}_flag": bool(d[f"{m}_flag"][i]) for m in methods},
                             **{f"{m}_z": float(np.nan_to_num(d[f"{m}_z"][i], nan=-np.inf)) for m in methods},
                             "artifact": bool(d["artifact"][i]), "artifact_score": float(d["artifact_score"][i]),
                             "expected_code_hit": (EXPECTED_CODE[kind] in d["codes"][i]) if kind in EXPECTED_CODE else None,
                             "coherent": bool(d["coherent"][i])})  # fmt: skip
    return {"records": recs, "donor_tile": donor_tile, "donor_key": donor_key, "seed": seed,
            "config_id": cfg.config_id}  # fmt: skip


def summarize(records: list[dict], methods=("robust", "pca", "spatial")) -> dict:
    """Rates at the default operating points and at matched false-flag budgets (on UNTOUCHED pixels)."""
    import pandas as pd

    df = pd.DataFrame(records)
    df["baseline_any_flag"] = df[[f"{m}_flag" for m in methods]].any(axis=1)
    un = df[df.kind == "UNTOUCHED"]
    budget_enh = float(un.artifact.mean())
    out = {"n_records": len(df), "untouched_pixels": len(un), "operating_points": {}}
    # matched budget: baseline robust-z threshold whose UNTOUCHED flag rate equals the enhanced rate
    matched = {}
    for m in methods:
        zz = un[f"{m}_z"].to_numpy()
        thr = (
            float(np.quantile(zz[np.isfinite(zz)], 1 - budget_enh))
            if budget_enh > 0
            else float("inf")
        )
        matched[m] = thr
        df[f"{m}_flag_matched"] = df[f"{m}_z"] > thr
    # and the enhanced artifact-score threshold matching the baseline robust default rate
    base_rate = float(un.robust_flag.mean())
    s = un.artifact_score.to_numpy()
    thr_e = float(np.quantile(s[np.isfinite(s)], 1 - base_rate))
    df["artifact_matched_to_robust"] = df.artifact_score > max(thr_e, 0.0)
    out["operating_points"] = {
        "baseline_default_threshold_z": 3.5,
        "enhanced_default": "artifact_candidate (rule thresholds in EnhancedQualityConfig)",
        "enhanced_untouched_flag_rate": budget_enh,
        "baseline_untouched_flag_rate": {m: float(un[f"{m}_flag"].mean()) for m in methods},
        "baseline_z_threshold_matched_to_enhanced_rate": matched,
        "enhanced_score_threshold_matched_to_robust_rate": thr_e,
    }
    cols = [f"{m}_flag" for m in methods] + ["baseline_any_flag", "artifact"] + \
           [f"{m}_flag_matched" for m in methods] + ["artifact_matched_to_robust"]  # fmt: skip
    by_kind = df.groupby("kind")[cols].mean()
    by_kind["n"] = df.groupby("kind").size()
    by_kind["expected_code_rate"] = df.groupby("kind").expected_code_hit.mean()
    by_ds = df.groupby(["sample_id", "kind"])[cols].mean()
    by_ds["n"] = df.groupby(["sample_id", "kind"]).size()
    out["by_kind"] = by_kind.reset_index().to_dict(orient="records")
    out["by_dataset"] = by_ds.reset_index().to_dict(orient="records")
    return out


__all__ = ["evaluate", "summarize", "detect", "inject", "POSITIVE", "NEGATIVE", "replace"]
