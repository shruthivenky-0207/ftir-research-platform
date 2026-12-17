"""Gold v2 build (serverless spark_python_task): everything the dashboard displays, in workspace.ftir_gold.

Inputs (read-only):
  Gavin release snapshot  /Volumes/workspace/ftir_gold/sources/gavin_release/310f7e8/data  (+ MANIFEST.json)
  Bronze samples          /Volumes/workspace/ftir_bronze/raw_samples/<sample>/  (preds, COCO, BF_refl.yaml, ftir_*.csv, mosaics)
  Silver v2               /Volumes/workspace/ftir_silver/staging/silver_v2/fixture36/<table>  (Delta)
  Phase 4 history         /Volumes/workspace/ftir_silver/staging/dashboard/{population_qc,silver_tiles_v4,...}
Outputs:
  Delta tables workspace.ftir_gold.* (managed: s3://qsd-ftir-gold/delta/)
  Dashboard bundle /Volumes/workspace/ftir_gold/dashboard/bundles/<run_tag>/ + CURRENT.json
"""

import argparse
import hashlib
import json
import os
import shutil
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

CODE = "/Workspace/Users/shruthivenkataraman07@gmail.com/ftir/pipeline_v2"
ZIP = f"{CODE}/ftir_platform.zip"
sys.path.insert(0, ZIP)

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from pyspark.sql import SparkSession  # noqa: E402
from pyspark.sql import functions as F  # noqa: E402

from ftir_platform.gavin import GAVIN_COMMIT, RULES_VERSION  # noqa: E402
from ftir_platform.gold_v2 import GOLD_V2_VERSION  # noqa: E402
from ftir_platform.gold_v2.assemble import (  # noqa: E402
    assemble,
    default_views,
    load_release,
    locations_table,
    write_bundle,
)
from ftir_platform.gold_v2.gavin_bronze import NEW_SAMPLE_LOCATIONS, GridRegistry, process_sample  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--release", default="/Volumes/workspace/ftir_gold/sources/gavin_release/310f7e8")
ap.add_argument("--bronze", default="/Volumes/workspace/ftir_bronze/raw_samples")
ap.add_argument("--silver-v2", default="/Volumes/workspace/ftir_silver/staging/silver_v2/fixture36")
ap.add_argument("--history", default="/Volumes/workspace/ftir_silver/staging/dashboard")
ap.add_argument(
    "--manifest",
    default="/Volumes/workspace/ftir_silver/staging/silver_v2/manifests/fixture36_manifest.csv",
)
ap.add_argument("--bundle-root", default="/Volumes/workspace/ftir_gold/dashboard")
ap.add_argument(
    "--phase4-profile",
    default="/Volumes/workspace/ftir_gold/sources/phase4_profile/population_qc_full_phase4.parquet",
)
ap.add_argument("--schema", default="workspace.ftir_gold")
ap.add_argument("--label", default="gold-v2")
args = ap.parse_args()

spark = SparkSession.builder.getOrCreate()
spark.addArtifacts(ZIP, pyfile=True)
from pyspark.dbutils import DBUtils  # noqa: E402

dbutils = DBUtils(spark)
import importlib  # noqa: E402

ENV = {
    m: getattr(importlib.import_module(m), "__version__", "?")
    for m in ("numpy", "pandas", "scipy", "PIL", "yaml", "pyarrow")
}
print("environment:", ENV)
run_id = str(uuid.uuid4())
run_tag = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
started = datetime.now(UTC)
T: dict[str, float] = {}
checks: dict[str, dict] = {}
S = args.schema


def mark(k, t0):
    T[k] = round(time.perf_counter() - t0, 2)
    print(f"[timing] {k} = {T[k]} s", flush=True)
    return time.perf_counter()


def check(name, ok, value):
    checks[name] = {"pass": bool(ok), "value": value}
    print("PASS" if ok else "FAIL", name, value)


TMP = Path(args.bundle_root) / "_tmp" / run_id
_n = [0]


def to_spark(pdf: pd.DataFrame):
    """pandas -> Spark via a parquet file in the Gold volume (pyarrow keeps nullable booleans, dates and
    uint16 spectra arrays exactly; avoids pushing ~10^8 Python values through Spark Connect)."""
    TMP.mkdir(parents=True, exist_ok=True)
    _n[0] += 1
    path = TMP / f"f{_n[0]:03d}.parquet"
    pdf = pdf.copy()
    for c in pdf.columns:
        if isinstance(pdf[c].dtype, pd.StringDtype) or str(pdf[c].dtype) == "str":
            pdf[c] = pdf[c].astype(object).where(pdf[c].notna(), None)
    pdf.to_parquet(path, index=False)
    return spark.read.parquet(str(path))


def export(sdf, path: Path) -> None:
    pdf = sdf.toPandas()
    pdf.attrs = {}
    pdf.to_parquet(path)


def save(df, name, comment):
    (df.withColumn("gold_run_id", F.lit(run_id)).write.format("delta").mode("overwrite")
       .option("overwriteSchema", "true").saveAsTable(f"{S}.{name}"))  # fmt: skip
    spark.sql(f"COMMENT ON TABLE {S}.{name} IS '{comment.replace(chr(39), '')}'")


def sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# =========================================================== 1. sources: Gavin release snapshot integrity
t0 = time.perf_counter()
rel_root = Path(args.release)
import tarfile  # noqa: E402
import tempfile  # noqa: E402

WORK = Path(
    tempfile.mkdtemp(prefix="gold_v2_")
)  # driver-local temp (serverless: /local_disk0 is not writable)
man = json.loads((rel_root / "MANIFEST.json").read_text())
tar_local = WORK / "release.tar"
shutil.copyfile(
    rel_root / man["archive"]["path"], tar_local
)  # ONE sequential read through the volume
check("release snapshot: commit pinned", man["commit"] == GAVIN_COMMIT, man["commit"])
check(
    "release snapshot: archive SHA-256 matches manifest",
    sha(tar_local) == man["archive"]["sha256"],
    man["archive"]["sha256"][:16],
)
with tarfile.open(tar_local) as tf:
    tf.extractall(WORK / "release", filter="data")
tar_local.unlink()
rel_data = WORK / "release" / "data"
bad = [
    r["path"]
    for r in man["rows"]
    if not (WORK / "release" / r["path"]).is_file()
    or sha(WORK / "release" / r["path"]) != r["sha256"]
]
check("release snapshot: every one of the manifest files present with matching SHA-256", not bad,
      {"files": man["files"], "mismatch_or_missing": bad[:5]})  # fmt: skip
release = load_release(rel_data)
t0 = mark("release_load_s", t0)

# =========================================================== 2. new Bronze samples with Gavin's rules
grids = GridRegistry(release["grids"])
bronze = Path(args.bronze)
new = []
for sample in sorted(NEW_SAMPLE_LOCATIONS):
    new.append(process_sample(bronze / sample, grids, bronze))
    r = new[-1]
    print(
        f"{sample}: {len(r.particles)} particles, {len(r.regions)} regions, {len(r.ftir)} spectra, "
        f"{len(r.images)} images, tier={r.prediction_tier}, prior_shift={r.prior_shift_verified}"
    )
t0 = mark("bronze_rules_s", t0)

# =========================================================== 3. assemble + default views + locations
g = assemble(release, new)
views = default_views(g, release)
locs = locations_table(release, new)
rel_keys = release["particles"][["location", "sample", "region", "particle_id"]]
gold_rel = g["particles"][g["particles"].dataset.str.startswith("gavin_release")]
check("Gavin release particles carried verbatim (rows, keys, values)",
      len(gold_rel) == len(release["particles"]) and gold_rel.drop(columns="dataset").reset_index(drop=True)
      .astype(str).equals(release["particles"].reset_index(drop=True).astype(str)), len(gold_rel))  # fmt: skip
for r in new:
    n_pred = len(r.raw_preds)
    check(f"new sample {r.sample}: every prediction row -> one particle", len(r.particles) == n_pred,
          {"particles": len(r.particles), "prediction_rows": n_pred, "location": r.location})  # fmt: skip
t0 = mark("assemble_s", t0)

# =========================================================== 4. Gavin-rule Gold tables
P = g["particles"].assign(rules_version=RULES_VERSION)
P["default_view_included"] = views["filtered_mask"].reindex(P.index, fill_value=False).to_numpy()
save(
    to_spark(P),
    "particles",
    f"Particle-level results under Gavin dashboard rules ({RULES_VERSION}); release rows verbatim + new Bronze samples",
)
save(to_spark(g["samples"]), "samples", "Per-sample summary (Gavin build_sample_summary)")
save(
    to_spark(g["region_registry"]),
    "region_registry",
    "Imaged regions per sample (denominator for per-region views)",
)
save(
    to_spark(g["positions"]), "particle_positions", "Particle centroids on region mosaics (viewer)"
)
rp = g["raw_preds"]
id_cols = [
    c
    for c in (
        "location",
        "sample",
        "region",
        "run",
        "failed",
        "signal_dropped",
        "interpretable",
        "noisy",
    )
    if c in rp.columns
]
long = rp.melt(id_vars=id_cols, var_name="class_name", value_name="probability")
long["probability"] = pd.to_numeric(long["probability"], errors="coerce")
long = long.dropna(subset=["probability"])
save(
    to_spark(long),
    "class_probabilities",
    "Classifier probability per particle and class (long form of raw_preds)",
)
spec = []
for loc, f in release["ftir"].items():
    spec.append(f.assign(location=loc, dataset=f"gavin_release@{GAVIN_COMMIT[:7]}"))
for r in new:
    spec.append(r.ftir.assign(location=r.location, dataset="bronze_new"))
save(to_spark(pd.concat(spec, ignore_index=True)), "particle_spectra",
     "Particle FTIR spectra, 16-bit quantized as Gavin pack: absorbance = offset + y*scale on grid_id")  # fmt: skip
save(to_spark(grids.frame().assign(wavenumber=lambda d: d.wavenumber.map(lambda a: np.asarray(a, np.float64)))),
     "spectrum_grids", "Wavenumber grids (cm^-1) for particle_spectra")  # fmt: skip
save(
    to_spark(locs),
    "locations",
    "Locations with coordinates (Gavin locations_geo) and Bronze assignments",
)
for k, comment in [("location_plastics", "Identified plastics per location and per kg (default filters)"),
                   ("sample_plastics", "Identified plastics per sample with mass denominator"),
                   ("polymer_composition", "Polymer composition: % of classified and plastics per kg"),
                   ("shape_breakdown", "Particle shape classes per location"),
                   ("rerun_candidates", "Samples flagged as re-run candidates (Data Quality page)")]:  # fmt: skip
    save(to_spark(views[k]), k, comment + f" ({RULES_VERSION})")
lin = [{"source": "gavin_release", "path": r["path"], "sha256": r["sha256"], "size_bytes": r["size_bytes"],
        "role": "release_asset", "sample": None} for r in man["rows"]]  # fmt: skip
for r in new:
    lin += [{"source": "bronze", "path": x["bronze_path"], "sha256": x["sha256"], "size_bytes": x["size_bytes"],
             "role": x["role"], "sample": r.sample} for x in r.lineage]  # fmt: skip
save(
    to_spark(pd.DataFrame(lin)),
    "source_lineage",
    "Every input file used by this Gold run, with SHA-256",
)
t0 = mark("gavin_tables_s", t0)

# =========================================================== 5. enhancements from Silver v2
sv = args.silver_v2
mf = spark.read.option("header", True).csv(args.manifest).select("bronze_path", "stratum")
sp = spark.read.format("delta").load(f"{sv}/spectra").join(mf, "bronze_path", "left")
save(
    sp,
    "pixel_spectra",
    "Decoded FPA pixel spectra (raw instrument measurement, from Silver v2), 36 fixture tiles",
)
pq_ = spark.read.format("delta").load(f"{sv}/pixel_quality").drop("run_id", "ingested_at")
pdcs = spark.read.format("delta").load(f"{sv}/pixel_decisions").select(
    "spectrum_id", "gold_status", "gold_flags", "robust_flag", "pca_flag", "spatial_flag", "artifact_candidate",
    "artifact_rule_status", "excluded")  # fmt: skip
save(pq_.join(pdcs, "spectrum_id"), "pixel_quality",
     "Per-pixel QC metrics, baseline anomaly scores, experimental reason codes and advisory decisions")  # fmt: skip
save(
    spark.read.format("delta").load(f"{sv}/tile_summary"),
    "tile_quality",
    "Tile quality summaries (Silver v2)",
)
save(
    spark.read.format("delta").load(f"{sv}/sample_outliers"),
    "sample_quality_outliers",
    "Tile-vs-sample outliers",
)
save(spark.read.format("delta").load(f"{sv}/corrected_spectra").drop("corrected_absorbance"), "subtraction_status",
     "Upstream particle-subtraction availability per pixel (corrected values unavailable)")  # fmt: skip


def prep(it):
    import json

    import numpy as np
    import pandas as pd

    from ftir_platform.gold.configuration import VARIANTS
    from ftir_platform.gold.preprocessing import run_batch

    cfg = VARIANTS["C_asls_l2"]
    axis = np.linspace(3996.3595174737193, 1199.860125182737, 882)
    for pdf in it:
        if pdf.empty:
            continue
        ab = np.stack(pdf["absorbance"].to_numpy()).astype(np.float64)
        res = run_batch(ab, axis, cfg)
        yield pd.DataFrame({
            "spectrum_id": pdf["spectrum_id"], "config_id": cfg.config_id, "config_name": cfg.name,
            "intensity": [list(map(float, r)) if np.isfinite(r).all() else None for r in res.processed],
            "baseline_method": cfg.baseline.method,
            "baseline_params": json.dumps({"lam": cfg.baseline.lam, "p": cfg.baseline.p, "n_iter": cfg.baseline.n_iter}),
            "normalization": cfg.normalization.method, "qc_status": [str(s) for s in res.status],
            "lab_approval": "PENDING_LAB_APPROVAL (engineering default C_asls_l2)"})  # fmt: skip


prep_schema = ("spectrum_id string, config_id string, config_name string, intensity array<float>, baseline_method string,"
               " baseline_params string, normalization string, qc_status string, lab_approval string")  # fmt: skip
pre = (spark.read.format("delta").load(f"{sv}/spectra").select("spectrum_id", "tile_id", "absorbance")
       .repartition(36, "tile_id").drop("tile_id").mapInPandas(prep, prep_schema))  # fmt: skip
save(
    pre,
    "preprocessed_spectra",
    "AsLS baseline + L2 normalisation (C_asls_l2), engineering default NOT lab-approved",
)
hist = Path(args.history)
pq_full = Path(args.phase4_profile)
if (
    pq_full.exists()
):  # all 13 Phase 4 per-spectrum QC metrics (needed by the Quality intelligence page)
    exp = (pq_full.parent / (pq_full.name + ".sha256")).read_text().strip()
    check("Phase 4 QC metrics file SHA-256 matches", sha(pq_full) == exp, exp[:16])
    hpq = spark.read.parquet(str(pq_full))
    hpq_note = "Phase 4 measurement: 13 QC metrics for all 3,056,640 Silver v5 spectra (historical context)"
else:
    hpq = to_spark(pd.read_parquet(hist / "population_qc.parquet"))
    hpq_note = "Phase 4 measurement: ab_max of all 3,056,640 Silver v5 spectra (historical context)"
save(hpq, "history_population_qc", hpq_note)
save(to_spark(pd.read_parquet(hist / "silver_tiles_v4.parquet")), "history_silver_tiles",
     "Silver v4 tile lineage (2,985 tiles) - historical context")  # fmt: skip
t0 = mark("enhancement_tables_s", t0)

# =========================================================== 6. dashboard bundle (from Gold), built on local disk -> ONE archive
# remove stale unpacked bundle folders / scratch left by earlier failed runs (archives + CURRENT.json kept)
stale = [p for p in (Path(args.bundle_root) / "bundles").glob("*") if p.is_dir()]
stale += [p for p in (Path(args.bundle_root) / "_tmp").glob("*") if p.is_dir() and p.name != run_id]
for p in stale:
    dbutils.fs.rm(str(p), True)
print(f"removed {len(stale)} stale folder(s): {[p.name for p in stale]}", flush=True)
bundle = WORK / "bundle"
info = write_bundle(bundle, rel_data, release, g, new, grids.frame(), run_id)
enh = bundle / "enhancements"
enh.mkdir(parents=True, exist_ok=True)
export(spark.table(f"{S}.pixel_spectra").select("spectrum_id", "source_sha256", "bronze_path", "pixel_index", "pixel_row",
                                                "pixel_col", "first_wavenumber_cm1", "last_wavenumber_cm1", "absorbance",
                                                "sample_single_channel", "reference_single_channel", "qc_flags", "stratum"),
       enh / "pilot_silver.parquet")  # fmt: skip
gp = spark.table(f"{S}.preprocessed_spectra").drop("gold_run_id", "lab_approval").toPandas()
gp.attrs = {}
for i, part in enumerate(np.array_split(np.arange(len(gp)), 4)):
    gp.iloc[part].to_parquet(enh / f"gold_pilot_part{i}.parquet")
export(spark.table(f"{S}.history_population_qc").drop("gold_run_id"), enh / "population_qc.parquet")
export(
    spark.table(f"{S}.history_silver_tiles").drop("gold_run_id"), enh / "silver_tiles_v4.parquet"
)
shutil.copy(hist / "phase4_silver_profile.json", enh / "phase4_silver_profile.json")
old_runs = pd.read_parquet(hist / "gold_runs.parquet")
this_run = {c: None for c in old_runs.columns}
this_run.update(run_id=run_id, config_name="gold_v2", code_version=GOLD_V2_VERSION, status="COMMITTED",
                started_at=started, finished_at=datetime.now(UTC), n_input=36864,
                input_selection="Silver v2 fixture36 + Gavin release + Bronze RN0706")  # fmt: skip
pd.concat([old_runs, pd.DataFrame([this_run])], ignore_index=True).to_parquet(
    enh / "gold_runs.parquet"
)
for name in ("pixel_quality", "tile_quality", "sample_quality_outliers"):
    export(spark.table(f"{S}.{name}").drop("gold_run_id"), enh / f"{name}.parquet")
files = [f for f in bundle.rglob("*") if f.is_file()]
local_tar = WORK / f"gold_bundle_{run_tag}.tar"
with tarfile.open(local_tar, "w") as tf:
    for sub in ("data", "enhancements"):
        tf.add(bundle / sub, arcname=sub)
archive_sha = sha(local_tar)
(Path(args.bundle_root) / "bundles").mkdir(parents=True, exist_ok=True)
archive = Path(args.bundle_root) / "bundles" / f"{run_tag}.tar"
shutil.copyfile(local_tar, archive)  # ONE sequential write through the volume
check("bundle archive written intact", sha(archive) == archive_sha, archive_sha[:16])
current = {"run_id": run_id, "run_tag": run_tag, "archive": str(archive), "archive_sha256": archive_sha,
           "archive_bytes": archive.stat().st_size, "files": len(files), "bytes": sum(f.stat().st_size for f in files),
           "gavin_commit": GAVIN_COMMIT, "rules_version": RULES_VERSION, "gold_v2_version": GOLD_V2_VERSION,
           "written_at": datetime.now(UTC).isoformat()}  # fmt: skip
(Path(args.bundle_root) / "CURRENT.json").write_text(json.dumps(current, indent=1))
shutil.rmtree(TMP, ignore_errors=True)
t0 = mark("bundle_s", t0)

# =========================================================== 7. verification + run record
tables = [r.tableName for r in spark.sql(f"SHOW TABLES IN {S}").collect()]
locs_ok = {}
for t in tables:
    loc = spark.sql(f"DESCRIBE DETAIL {S}.{t}").collect()[0]["location"]
    locs_ok[t] = loc
check("all Gold tables stored under s3://qsd-ftir-gold/delta/",
      all(v.startswith("s3://qsd-ftir-gold/delta/") for v in locs_ok.values()), {"tables": len(tables)})  # fmt: skip
cnt = {
    t: spark.table(f"{S}.{t}").count()
    for t in ("particles", "samples", "pixel_spectra", "pixel_quality", "preprocessed_spectra")
}
check(
    "pixel tables complete (36 tiles x 1024)",
    cnt["pixel_spectra"] == cnt["pixel_quality"] == cnt["preprocessed_spectra"] == 36864,
    cnt,
)
check(
    "bundle particles == Gold particles",
    len(pd.read_parquet(bundle / "data/.cache/particles.parquet")) == cnt["particles"],
    cnt["particles"],
)
summary = {"run_id": run_id, "run_tag": run_tag, "label": args.label, "gold_v2_version": GOLD_V2_VERSION,
           "rules_version": RULES_VERSION, "gavin_commit": GAVIN_COMMIT, "counts": cnt, "bundle": current,
           "new_samples": [{"sample": r.sample, "location": r.location, "basis": r.location_basis,
                            "particles": len(r.particles), "regions": len(r.regions), "spectra": len(r.ftir),
                            "images": len(r.images), "prediction_tier": r.prediction_tier,
                            "prior_shift_verified": r.prior_shift_verified} for r in new],
           "table_locations": locs_ok, "timings": T, "environment": ENV, "checks": checks,
           "all_pass": all(c["pass"] for c in checks.values())}  # fmt: skip
spark.createDataFrame([{"run_id": run_id, "run_tag": run_tag, "label": args.label, "started_at": started,
                        "finished_at": datetime.now(UTC), "status": "COMMITTED" if summary["all_pass"] else "CHECKS_FAILED",
                        "summary_json": json.dumps(summary, default=str)}]).write.format("delta").mode("append").saveAsTable(f"{S}.gold_runs")  # fmt: skip
os.makedirs(Path(args.bundle_root) / "reports", exist_ok=True)
(Path(args.bundle_root) / "reports" / f"gold_{args.label}.json").write_text(
    json.dumps(summary, indent=1, default=str)
)
print(json.dumps(summary, indent=1, default=str)[:6000])
if not summary["all_pass"]:
    raise SystemExit(
        "Gold checks failed: " + ", ".join(k for k, c in checks.items() if not c["pass"])
    )
