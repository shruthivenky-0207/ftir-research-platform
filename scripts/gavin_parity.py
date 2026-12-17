"""Parity: our port of Gavin's rules vs his dashboard's OWN computed outputs at the pinned commit.

Usage: .venv/bin/python scripts/gavin_parity.py <path to microplastic-dashboard-v4 checkout> [out.json]

Inputs read from the checkout (read-only): data/master_sheets/raw_preds.parquet (classifier input),
data/previews/**/BF_refl.yaml + *_coco.json (geometry, where present), sample_aliases.csv.
Reference outputs: data/.cache/particles.parquet and samples.parquet (built by his loader).
Tolerances: categorical/boolean/integer columns exact; float columns |diff| <= 1e-9 (relative 1e-12),
NaN placement exact.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from ftir_platform.gavin import GAVIN_COMMIT  # noqa: E402
from ftir_platform.gavin import rules as R  # noqa: E402

repo = Path(sys.argv[1])
out_path = Path(sys.argv[2]) if len(sys.argv) > 2 else None
ms = repo / "data/master_sheets"
ref = pd.read_parquet(repo / "data/.cache/particles.parquet")
ref_samples = pd.read_parquet(repo / "data/.cache/samples.parquet")
raw = pd.read_parquet(ms / "raw_preds.parquet")
aliases = (
    pd.read_csv(ms / "sample_aliases.csv", dtype=str).fillna("")
    if (ms / "sample_aliases.csv").exists()
    else None
)
amap = (
    {(r.old_location, r.old_sample): (r.location, r.sample) for r in aliases.itertuples()}
    if aliases is not None
    else {}
)
KEYS = ["location", "sample", "region", "particle_id"]
report: dict = {"gavin_commit": GAVIN_COMMIT, "reference_rows": len(ref), "raw_pred_rows": len(raw)}


def cmp(a: pd.DataFrame, b: pd.DataFrame, cols: list[str], name: str) -> dict:
    m = a.merge(b, on=KEYS, suffixes=("_port", "_ref"), how="inner")
    res = {"matched_rows": len(m)}
    for c in cols:
        x, y = m[f"{c}_port"], m[f"{c}_ref"]
        if pd.api.types.is_float_dtype(y) or pd.api.types.is_float_dtype(x):
            xf, yf = (
                pd.to_numeric(x, errors="coerce").to_numpy(float),
                pd.to_numeric(y, errors="coerce").to_numpy(float),
            )
            nan_mis = int((np.isnan(xf) != np.isnan(yf)).sum())
            both = ~np.isnan(xf) & ~np.isnan(yf)
            d = np.abs(xf[both] - yf[both])
            tol = 1e-9 + 1e-12 * np.abs(yf[both])
            res[c] = {
                "nan_placement_mismatch": nan_mis,
                "value_mismatch": int((d > tol).sum()),
                "max_abs_diff": float(d.max()) if d.size else 0.0,
            }
        else:
            xs = x.astype(object).where(x.notna(), None)
            ys = y.astype(object).where(y.notna(), None)
            res[c] = {"mismatch": int(sum(p != q for p, q in zip(xs, ys, strict=True)))}
    report[name] = res
    return res


# ---- 1. classification on every particle the classifier produced
frames = []
for (loc, smp), g in raw.groupby(["location", "sample"], sort=False):
    c = R.classify_polymers(g.drop(columns=["location", "sample"]))
    cl, cs = amap.get((loc, smp), (loc, smp))
    c.insert(0, "location", cl)
    c.insert(1, "sample", cs)
    frames.append(c)
port = pd.concat(frames, ignore_index=True)
port["region"] = port["region"].astype("int64")
port["particle_id"] = port["particle_id"].astype("int64")
cls_cols = ["failed", "signal_dropped", "polymer", "polymer_confidence", "is_plastic", "spectral_quality",
            "quality_available"]  # fmt: skip
r1 = cmp(port, ref, cls_cols, "classification")
ref_keys = set(map(tuple, ref[KEYS].to_numpy()))
port_keys = set(map(tuple, port[KEYS].to_numpy()))
report["classification_key_coverage"] = {
    "reference_rows_with_raw_prediction": len(ref_keys & port_keys),
    "reference_rows_without_raw_prediction(image_only/refined)": len(ref_keys - port_keys),
    "raw_rows_not_in_reference(dropped_by_refined_geometry_or_excluded)": len(port_keys - ref_keys),
}

# ---- 2. shape metrics for every region whose geometry is in the checkout
shape_frames, regions_used = [], 0
for region_dir in sorted((repo / "data/previews").glob("*/*/*_reg*")):
    if not region_dir.is_dir():
        continue
    m = R.REGION_DIR_RE.search(region_dir.name)
    name = R.find_region_coco_name([p.name for p in region_dir.iterdir()])
    if not m or not name:
        continue
    yml = region_dir / "BF_refl.yaml"
    px = R.read_pixel_calibration(yml.read_text() if yml.exists() else None)
    frame, _ = R.region_shape_metrics(
        json.loads((region_dir / name).read_text()), int(m.group(1)), px
    )
    loc, smp = region_dir.parent.parent.name, region_dir.parent.name
    loc, smp = amap.get((loc, smp), (loc, smp))
    frame.insert(0, "location", loc)
    frame.insert(1, "sample", smp)
    shape_frames.append(frame)
    regions_used += 1
shapes = pd.concat(shape_frames, ignore_index=True)
shapes["region"] = shapes["region"].astype("int64")
shapes["particle_id"] = shapes["particle_id"].astype("int64")
report["shape_regions_in_checkout"] = regions_used
cmp(shapes, ref, R.SHAPE_COLS[2:], "shape_metrics")

# ---- 3. sample summary from his particles table
summ = R.build_sample_summary(ref)
s_keys = ["location", "sample"]
mm = summ.merge(ref_samples, on=s_keys, suffixes=("_port", "_ref"), how="outer", indicator=True)
res = {
    "port_rows": len(summ),
    "ref_rows": len(ref_samples),
    "unmatched": int((mm["_merge"] != "both").sum()),
}
mm = mm[mm["_merge"] == "both"]
for c in [c for c in ref_samples.columns if c not in s_keys]:
    x, y = mm[f"{c}_port"], mm[f"{c}_ref"]
    if pd.api.types.is_float_dtype(y):
        xf, yf = x.to_numpy(float), y.to_numpy(float)
        both = ~np.isnan(xf) & ~np.isnan(yf)
        res[c] = {
            "nan_placement_mismatch": int((np.isnan(xf) != np.isnan(yf)).sum()),
            "max_abs_diff": float(np.abs(xf[both] - yf[both]).max()) if both.any() else 0.0,
        }
    else:
        res[c] = {"mismatch": int((x.astype(str) != y.astype(str)).sum())}
report["sample_summary"] = res


def total_mismatch(d):
    if isinstance(d, dict):
        return sum(
            total_mismatch(v)
            for k, v in d.items()
            if k not in ("max_abs_diff", "matched_rows", "port_rows", "ref_rows")
        )
    return d if isinstance(d, int) else 0


report["total_mismatches"] = {
    k: total_mismatch(report[k]) for k in ("classification", "shape_metrics", "sample_summary")
}
print(json.dumps(report, indent=1, default=str))
if out_path:
    out_path.write_text(json.dumps(report, indent=1, default=str))
