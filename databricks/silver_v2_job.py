"""Silver v2 Databricks entry point (serverless spark_python_task). Thin wrapper over ftir_platform.silver_v2.

--task process   Bronze manifest -> Silver v2 tables under --out (idempotent, incremental)
--task validate  read-back: counts, keys, lineage, physical S3 location, parity vs published Silver v1
                 and vs the lab-derived HDF5 cubes, dashboard-read benchmark; exports for local parity
--task evaluate  baseline vs enhanced detector on controlled synthetic defects (in memory only)
--task bench     cold v1 path vs v2 (common stage, full) on the same manifest/compute, fresh roots
--task optest    operational checks: unchanged rerun, one changed source, partial failure + retry,
                 corrupt file, missing subtraction reference (copies of real tiles in Silver staging)
Every task writes <out>/_reports/<task>_<label>.json and prints it.
"""

import argparse
import json
import os
import sys
import time

CODE = "/Workspace/Users/shruthivenkataraman07@gmail.com/ftir/pipeline_v2"
ZIP = f"{CODE}/ftir_platform.zip"
sys.path.insert(0, ZIP)

from pyspark.sql import SparkSession  # noqa: E402
from pyspark.sql import functions as F  # noqa: E402

BRONZE = "/Volumes/workspace/ftir_bronze/raw_samples"
LINEAGE_CSV = "/Volumes/workspace/ftir_silver/staging/manifest/s3_migration_report.csv"
V1_SPECTRA = "workspace.ftir_silver.spectra"  # published Silver v1 (READ ONLY)

ap = argparse.ArgumentParser()
ap.add_argument(
    "--task", required=True, choices=["process", "validate", "evaluate", "bench", "optest"]
)
ap.add_argument(
    "--manifest", required=True, help="CSV with a bronze_path column (relative to the source root)"
)
ap.add_argument(
    "--out", required=True, help="isolated output root (a UC volume path in the Silver bucket)"
)
ap.add_argument("--source-root", default=BRONZE)
ap.add_argument("--label", default="")
ap.add_argument("--fail-at", default="none", choices=["none", "after_stage", "after_spectra"])
ap.add_argument("--expect-tiles", type=int, default=36)
ap.add_argument("--expect-quarantine", type=int, default=1)
args = ap.parse_args()

spark = SparkSession.builder.getOrCreate()
spark.addArtifacts(ZIP, pyfile=True)
try:
    from pyspark.dbutils import DBUtils

    dbutils = DBUtils(spark)
except Exception:  # noqa: BLE001
    dbutils = None

from ftir_platform.silver_v2 import spark_job  # noqa: E402
from ftir_platform.silver_v2.config import SilverV2Config  # noqa: E402

paths = [
    r.bronze_path
    for r in spark.read.option("header", True).csv(args.manifest).select("bronze_path").collect()
]
OUT = args.out.rstrip("/")


def report(name: str, obj: dict) -> None:
    os.makedirs(f"{OUT}/_reports", exist_ok=True)
    with open(f"{OUT}/_reports/{name}_{args.label or 'run'}.json", "w") as fh:
        json.dump(obj, fh, indent=1, default=str)
    print(json.dumps(obj, indent=1, default=str))


def delta(table: str, root: str = OUT):
    return spark.read.format("delta").load(f"{root}/{table}")


def q1(sql: str):
    return spark.sql(sql).collect()[0][0]


# =============================================================================================== process
def task_process():
    res = spark_job.run(
        spark,
        source_root=args.source_root,
        manifest_paths=paths,
        out=OUT,
        label=args.label,
        lineage_csv=LINEAGE_CSV,
        fail_at=args.fail_at,
        dbutils=dbutils,
    )
    report("process", res)


# =============================================================================================== validate
def task_validate():
    import numpy as np

    res, checks = {"out": OUT}, {}

    def check(name, ok, value):
        checks[name] = {"pass": bool(ok), "value": value}
        print("PASS" if ok else "FAIL", name, value)

    counts = {
        t: delta(t).count()
        for t in (
            "tiles",
            "quarantine",
            "spectra",
            "pixel_quality",
            "pixel_decisions",
            "corrected_spectra",
            "tile_summary",
            "sample_outliers",
        )
    }
    res["counts"] = counts
    exp_spectra = args.expect_tiles * 1024
    check("tiles == expected", counts["tiles"] == args.expect_tiles, counts["tiles"])
    check(
        "quarantine == expected",
        counts["quarantine"] == args.expect_quarantine,
        counts["quarantine"],
    )
    for t in ("spectra", "pixel_quality", "pixel_decisions", "corrected_spectra"):
        check(f"{t} == tiles*1024", counts[t] == exp_spectra, counts[t])
        d = delta(t)
        check(
            f"{t} spectrum_id unique",
            d.select("spectrum_id").distinct().count() == counts[t],
            "dupes=0",
        )
    check(
        "tile_summary == tiles", counts["tile_summary"] == counts["tiles"], counts["tile_summary"]
    )
    check(
        "tiles tile_id unique",
        delta("tiles").select("tile_id").distinct().count() == counts["tiles"],
        "",
    )
    bad = (delta("spectra").groupBy("tile_id").count().join(delta("tiles").select("tile_id", "npx", "npy"), "tile_id")
           .filter("count <> npx * npy").count())  # fmt: skip
    check("every tile has npx*npy spectra", bad == 0, f"incomplete={bad}")
    lin = delta("tiles").agg(F.count("s3_version_id").alias("with_version"), F.count("drive_file_id").alias("with_drive"),
                             F.sum(F.col("phase2_sha256_match").cast("int")).alias("sha_match"),
                             F.countDistinct("config_id").alias("configs"), F.countDistinct("parser_version").alias("parsers")
                             ).collect()[0].asDict()  # fmt: skip
    res["lineage"] = lin
    check(
        "lineage: s3 version + drive id on every tile",
        lin["with_version"] == counts["tiles"] == lin["with_drive"],
        lin,
    )
    check(
        "lineage: Bronze sha256 == Phase 2 migration sha256",
        lin["sha_match"] == counts["tiles"],
        lin["sha_match"],
    )
    check("single config_id and parser_version", lin["configs"] == 1 and lin["parsers"] == 1, lin)
    man = {
        r.bronze_path: r.sha256
        for r in spark.read.option("header", True).csv(args.manifest).collect()
    }
    got = {
        r.bronze_path: r.source_sha256
        for r in delta("tiles")
        .select("bronze_path", "source_sha256")
        .union(delta("quarantine").select("bronze_path", "source_sha256"))
        .collect()
    }
    check("manifest confirmed: every object decoded/quarantined, sha256 == manifest",
          got == man, {"manifest": len(man), "silver": len(got),
                       "sha_mismatch": sorted(p for p in man if got.get(p) != man[p])[:5]})  # fmt: skip
    # physical location of every table
    # a volume path resolves through the volume's storage location; prove it by listing the Delta log
    # at the physical s3:// URI (external location ftir_silver, credential ftir_silver_rw)
    vparts = OUT.split("/")  # /Volumes/<catalog>/<schema>/<volume>/<rel...>
    vol = ".".join(vparts[2:5])
    vroot = spark.sql(f"DESCRIBE VOLUME {vol}").collect()[0].asDict()
    storage = (vroot.get("storage_location") or "").rstrip("/")
    rel = "/".join(vparts[5:])
    locs = {}
    for t in (
        "spectra",
        "pixel_quality",
        "pixel_decisions",
        "corrected_spectra",
        "tiles",
        "tile_summary",
        "quarantine",
        "sample_outliers",
        "ingest_runs",
    ):
        detail = spark.sql(f"DESCRIBE DETAIL delta.`{OUT}/{t}`").collect()[0]["location"]
        phys = f"{storage}/{rel}/{t}"
        try:
            n_log = len(
                [f for f in dbutils.fs.ls(f"{phys}/_delta_log/") if f.name.endswith(".json")]
            )
        except Exception as e:  # noqa: BLE001
            n_log = f"ERROR {str(e)[:120]}"
        locs[t] = {
            "describe_detail": detail,
            "physical": phys,
            "delta_log_commits_listed_at_s3": n_log,
        }
    res["physical_locations"] = locs
    res["volume"] = {"name": vol, "storage_location": storage}
    check(
        "all tables physically under s3://qsd-ftir-silver/_staging/silver_v2/ (Delta log listed at s3://)",
        all(
            v["physical"].startswith("s3://qsd-ftir-silver/_staging/silver_v2/")
            and isinstance(v["delta_log_commits_listed_at_s3"], int)
            and v["delta_log_commits_listed_at_s3"] > 0
            for v in locs.values()
        ),
        locs["spectra"],
    )
    sub = (
        delta("corrected_spectra")
        .groupBy("subtraction_status")
        .agg(F.count("*").alias("n"), F.count("corrected_absorbance").alias("non_null"))
        .collect()
    )
    res["subtraction_status"] = [r.asDict() for r in sub]
    check(
        "corrected result NULL wherever reference unavailable",
        all(r.non_null == 0 for r in sub if r.subtraction_status != "COMPUTED_UNVERIFIED"),
        res["subtraction_status"],
    )

    # ---- parity vs published Silver v1 (identical inputs: same Bronze objects)
    v2 = delta("spectra").alias("a")
    v1 = spark.table(V1_SPECTRA).alias("b")
    j = v2.join(v1, F.col("a.spectrum_id") == F.col("b.spectrum_id"), "left")
    par = j.agg(
        F.count("*").alias("v2_rows"), F.count("b.spectrum_id").alias("matched_in_v1"),
        F.sum((F.col("a.pixel_index") != F.col("b.pixel_index")).cast("int")).alias("pixel_index_mismatch"),
        F.sum(((F.col("a.pixel_row") != F.col("b.pixel_row")) | (F.col("a.pixel_col") != F.col("b.pixel_col"))
               | (F.col("a.cube_row") != F.col("b.cube_row"))).cast("int")).alias("position_mismatch"),
        F.sum((F.col("a.absorbance") != F.col("b.absorbance")).cast("int")).alias("absorbance_mismatch"),
        F.sum((F.col("a.sample_single_channel") != F.col("b.sample_single_channel")).cast("int")).alias("scsm_mismatch"),
        F.sum((F.col("a.reference_single_channel") != F.col("b.reference_single_channel")).cast("int")).alias("scrf_mismatch"),
        F.sum((F.col("a.qc_flags") != F.col("b.qc_flags")).cast("int")).alias("qc_flag_mismatch"),
        F.sum(F.size(F.filter("a.absorbance", lambda x: F.isnan(x))).cast("long")).alias("v2_nan_points"),
        F.sum(F.size(F.filter("b.absorbance", lambda x: F.isnan(x))).cast("long")).alias("v1_nan_points"),
    ).collect()[0].asDict()  # fmt: skip
    nan_pos = j.filter(F.col("b.spectrum_id").isNotNull()).select(
        F.sum((F.transform("a.absorbance", lambda x: F.isnan(x)) != F.transform("b.absorbance", lambda x: F.isnan(x))
               ).cast("int"))).collect()[0][0]  # fmt: skip
    par["nan_position_mismatch"] = int(nan_pos or 0)
    res["parity_vs_silver_v1"] = par
    check(
        "v1 parity: every v2 spectrum exists in published v1",
        par["matched_in_v1"] == par["v2_rows"],
        par,
    )
    check(
        "v1 parity: positions, arrays (NaN-aware), flags identical",
        sum(par[k] or 0 for k in par if k.endswith("mismatch")) == 0,
        par,
    )

    # ---- parity vs lab-derived HDF5 cubes (independent export: sample/k == ScSm with vertical flip)
    import h5py

    cube = {
        "tiles": 0,
        "pixels": 0,
        "max_abs_diff": 0.0,
        "mismatched_pixels": 0,
        "nan_mismatch": 0,
        "missing_cube": [],
    }
    for r in delta("tiles").select("tile_id", "bronze_path", "npx", "npy", "tile_number").collect():
        region_dir = r.bronze_path.split("/FPA_trans/")[0]
        h5 = f"{args.source_root}/{region_dir}/{region_dir.split('/')[-1]}_FPA_trans.hdf5"
        if not os.path.exists(h5):
            cube["missing_cube"].append(h5)
            continue
        with h5py.File(h5, "r") as f:
            key = f"sample/{r.tile_number}"
            if key not in f:
                cube["missing_cube"].append(f"{h5}:{key}")
                continue
            c = f[key][()]  # (n_points, npy, npx) float64
        rows = (
            delta("spectra")
            .filter(F.col("tile_id") == r.tile_id)
            .select("pixel_row", "pixel_col", "sample_single_channel")
            .collect()
        )
        sm = np.full((c.shape[0], r.npy, r.npx), np.nan)
        for x in rows:
            sm[:, r.npy - 1 - x.pixel_row, x.pixel_col] = np.asarray(
                x.sample_single_channel, np.float64
            )
        d = np.abs(sm - c)
        both_nan = np.isnan(sm) & np.isnan(c)
        cube["nan_mismatch"] += int((np.isnan(sm) != np.isnan(c)).sum())
        cube["max_abs_diff"] = max(cube["max_abs_diff"], float(np.nanmax(np.where(both_nan, 0, d))))
        cube["mismatched_pixels"] += int((np.where(both_nan, 0, d) > 0).any(axis=0).sum())
        cube["tiles"] += 1
        cube["pixels"] += r.npx * r.npy
    res["parity_vs_hdf5_cube"] = cube
    check(
        "HDF5 cube parity: ScSm == sample/k exactly (flip verified)",
        cube["mismatched_pixels"] == 0 and cube["nan_mismatch"] == 0 and cube["tiles"] > 0,
        cube,
    )

    # ---- exports for local dashboard-parity check (small, columnar)
    exp = f"{OUT}/_exports"
    os.makedirs(exp, exist_ok=True)
    delta("pixel_quality").select(
        "spectrum_id",
        "tile_id",
        "pixel_index",
        "robust_score",
        "robust_z",
        "pca_score",
        "pca_z",
        "spatial_score",
        "spatial_z",
        "ab_max",
        "ab_min",
        "snr",
        "noise_quiet",
        "co2_excess",
        "baseline_drift",
    ).toPandas().to_parquet(f"{exp}/pixel_quality_baseline.parquet")
    delta("pixel_decisions").select(
        "spectrum_id",
        "gold_status",
        "gold_flags",
        "robust_flag",
        "pca_flag",
        "spatial_flag",
        "artifact_candidate",
    ).toPandas().to_parquet(f"{exp}/pixel_decisions.parquet")
    delta("tile_summary").toPandas().to_parquet(f"{exp}/tile_summary.parquet")
    delta("sample_outliers").toPandas().to_parquet(f"{exp}/sample_outliers.parquet")

    # ---- dashboard read benchmark: precomputed read vs on-the-fly compute for one tile (driver)
    from ftir_platform.silver_v2.baseline import dashboard_score, robust_scale, spatial_reference
    from ftir_platform.silver_v2.quality import tile_quality

    tid = delta("tiles").orderBy("tile_id").first().tile_id
    t0 = time.perf_counter()
    pq_ = delta("pixel_quality").filter(F.col("tile_id") == tid).toPandas()
    t_pre = time.perf_counter() - t0
    t0 = time.perf_counter()
    sp = (
        delta("spectra")
        .filter(F.col("tile_id") == tid)
        .orderBy("pixel_index")
        .select(
            "pixel_row",
            "pixel_col",
            "absorbance",
            "sample_single_channel",
            "reference_single_channel",
        )
        .toPandas()
    )
    t_read_sp = time.perf_counter() - t0
    ab = np.stack(sp.absorbance.to_numpy()).astype(np.float64)
    smx = np.stack(sp.sample_single_channel.to_numpy()).astype(np.float64)
    rfx = np.stack(sp.reference_single_channel.to_numpy()).astype(np.float64)
    ax = np.linspace(3996.3595174737193, 1199.860125182737, ab.shape[1])
    t0 = time.perf_counter()
    sref = spatial_reference(ab, sp.pixel_row, sp.pixel_col)
    rs = robust_scale(ab)
    for m in ("robust", "pca", "spatial"):
        dashboard_score(ab, sp.pixel_row, sp.pixel_col, m, spatial=sref, scale=rs)
    tile_quality(
        ab,
        smx,
        rfx,
        ax,
        sp.pixel_row,
        sp.pixel_col,
        SilverV2Config().enhanced,
        spatial_ref=sref,
        robust=rs,
    )
    t_compute = time.perf_counter() - t0
    res["dashboard_read_benchmark"] = {"tile_id": tid, "rows": len(pq_), "precomputed_read_s": round(t_pre, 3),
                                       "spectra_read_s": round(t_read_sp, 3), "on_the_fly_compute_s": round(t_compute, 3),
                                       "speedup": round((t_read_sp + t_compute) / t_pre, 2)}  # fmt: skip
    res["checks"] = checks
    res["all_pass"] = all(c["pass"] for c in checks.values())
    report("validate", res)
    if not res["all_pass"]:
        raise SystemExit(
            "validation failed: " + ", ".join(k for k, c in checks.items() if not c["pass"])
        )


# =============================================================================================== evaluate
def task_evaluate():
    import numpy as np
    import pandas as pd

    from ftir_platform.silver_v2.evaluation import evaluate, summarize

    t0 = time.perf_counter()
    axes = (
        delta("tiles")
        .select("first_wavenumber_cm1", "last_wavenumber_cm1", "n_points")
        .distinct()
        .collect()
    )
    assert len(axes) == 1, "fixture must share one axis"
    a = axes[0]
    ax = np.linspace(a.first_wavenumber_cm1, a.last_wavenumber_cm1, int(a.n_points))
    tiles = []
    sp = delta("spectra")
    for tr in (
        delta("tiles").select("tile_id", "sample_id").orderBy("tile_id").collect()
    ):  # one tile at a time
        g = (
            sp.filter(F.col("tile_id") == tr.tile_id)
            .select(
                "pixel_index",
                "pixel_row",
                "pixel_col",
                "absorbance",
                "sample_single_channel",
                "reference_single_channel",
            )
            .toPandas()
            .sort_values("pixel_index")
        )
        tiles.append({"tile_id": tr.tile_id, "sample_id": tr.sample_id,
                      "ab": np.stack(g.absorbance.to_numpy()).astype(np.float32),
                      "sm": np.stack(g.sample_single_channel.to_numpy()).astype(np.float32),
                      "rf": np.stack(g.reference_single_channel.to_numpy()).astype(np.float32),
                      "rows": g.pixel_row.to_numpy(), "cols": g.pixel_col.to_numpy()})  # fmt: skip
    ev = evaluate(tiles, ax)
    summ = summarize(ev["records"])
    os.makedirs(f"{OUT}/_reports", exist_ok=True)
    pd.DataFrame(ev["records"]).to_parquet(f"{OUT}/_reports/evaluation_records.parquet")
    report("evaluate", {"donor_tile": ev["donor_tile"], "donor_key": ev["donor_key"], "seed": ev["seed"],
                        "config_id": ev["config_id"], "tiles": len(tiles), "elapsed_s": round(time.perf_counter() - t0, 1),
                        "lab_reviewed_examples": "NONE AVAILABLE (no lab-reviewed artifact labels exist)",
                        **summ})  # fmt: skip


# =============================================================================================== bench
def task_bench():
    from ftir_platform.silver_v2.v1_bench import run_v1

    tag = args.label or str(int(time.time()))
    root = f"{OUT}/_bench/{tag}"
    if dbutils is not None:
        dbutils.fs.rm(root, True)

    def n_valid(r, kind):
        t = "spectra"
        n = delta(t, f"{root}/{kind}").count()
        u = delta(t, f"{root}/{kind}").select("spectrum_id").distinct().count()
        return n, u

    out = {"manifest_objects": len(paths), "compute": "serverless jobs, performance_target STANDARD, env v3",
           "order": ["v1_cold", "v2_full_cold", "v2_common_cold", "v2_full_incremental_noop", "v1_cold_repeat",
                     "v2_full_cold_repeat"], "runs": {}}  # fmt: skip

    def timed(name, fn, kind):
        t0 = time.perf_counter()
        r = fn()
        wall = time.perf_counter() - t0
        n, u = n_valid(r, kind)
        out["runs"][name] = {**r, "wall_s": round(wall, 2), "validated_spectra": n, "unique_ids": u,
                             "validated_spectra_per_s": round(n / wall, 1) if wall else None}  # fmt: skip
        print(name, out["runs"][name]["wall_s"], "s", n, "spectra")

    timed("v1_cold", lambda: run_v1(spark, source_root=args.source_root, manifest_paths=paths, out=f"{root}/v1"),
          "v1")  # fmt: skip
    full_cfg = SilverV2Config()
    timed("v2_full_cold", lambda: spark_job.run(spark, source_root=args.source_root, manifest_paths=paths,
                                                out=f"{root}/v2_full", label="bench", lineage_csv=LINEAGE_CSV,
                                                cfg=full_cfg, dbutils=dbutils), "v2_full")  # fmt: skip
    from dataclasses import replace

    common_cfg = replace(SilverV2Config(), quality_enabled=False)
    timed("v2_common_cold", lambda: spark_job.run(spark, source_root=args.source_root, manifest_paths=paths,
                                                  out=f"{root}/v2_common", label="bench", lineage_csv=LINEAGE_CSV,
                                                  cfg=common_cfg, dbutils=dbutils), "v2_common")  # fmt: skip
    timed("v2_full_incremental_noop", lambda: spark_job.run(spark, source_root=args.source_root, manifest_paths=paths,
                                                            out=f"{root}/v2_full", label="bench-rerun",
                                                            cfg=full_cfg, dbutils=dbutils), "v2_full")  # fmt: skip
    timed("v1_cold_repeat", lambda: run_v1(spark, source_root=args.source_root, manifest_paths=paths,
                                           out=f"{root}/v1_r"), "v1_r")  # fmt: skip
    timed("v2_full_cold_repeat", lambda: spark_job.run(spark, source_root=args.source_root, manifest_paths=paths,
                                                       out=f"{root}/v2_full_r", label="bench", lineage_csv=LINEAGE_CSV,
                                                       cfg=full_cfg, dbutils=dbutils), "v2_full_r")  # fmt: skip
    R = out["runs"]
    v1 = min(R["v1_cold"]["wall_s"], R["v1_cold_repeat"]["wall_s"])
    v2f = min(R["v2_full_cold"]["wall_s"], R["v2_full_cold_repeat"]["wall_s"])
    n = R["v1_cold"]["validated_spectra"]
    out["summary"] = {"spectra": n, "v1_best_wall_s": v1, "v2_full_best_wall_s": v2f,
                      "v2_common_wall_s": R["v2_common_cold"]["wall_s"],
                      "speedup_common_stage": round(v1 / R["v2_common_cold"]["wall_s"], 2),
                      "speedup_full_vs_v1": round(v1 / v2f, 2),
                      "added_quality_cost_s": round(v2f - R["v2_common_cold"]["wall_s"], 2),
                      "noop_rerun_s": R["v2_full_incremental_noop"]["wall_s"]}  # fmt: skip
    report("bench", out)
    if dbutils is not None:  # bench outputs are scratch; keep only the report
        for k in ("v1", "v1_r", "v2_full", "v2_full_r", "v2_common"):
            dbutils.fs.rm(f"{root}/{k}", True)


# =============================================================================================== optest
def task_optest():
    """Copies of REAL Bronze objects into Silver staging (Bronze itself is write-once and never touched)."""
    assert dbutils is not None, "dbutils required"
    root = OUT
    src_t, out_t = f"{root}/source", f"{root}/out"
    dbutils.fs.rm(root, True)
    tiles = [p for p in paths if not p.endswith("_13.0")]
    corrupt = [p for p in paths if p.endswith("_13.0")]
    use, spare = tiles[:3], tiles[3:5]
    for p in use + corrupt:
        dbutils.fs.cp(f"{args.source_root}/{p}", f"{src_t}/{p}")
    man = use + corrupt + ["261008_RN0706-5_Rep1/does_not_exist/FPA_trans/missing_reg1_0.0"]
    res, checks = {"source_copies": use + corrupt, "spares": spare}, {}

    def check(name, ok, value):
        checks[name] = {"pass": bool(ok), "value": value}
        print("PASS" if ok else "FAIL", name, value)

    def go(label, fail_at="none"):
        return spark_job.run(spark, source_root=src_t, manifest_paths=man, out=out_t, label=label,
                             fail_at=fail_at, dbutils=dbutils)  # fmt: skip

    def ver(t):
        return (
            spark.sql(f"DESCRIBE HISTORY delta.`{out_t}/{t}`").agg(F.max("version")).collect()[0][0]
        )

    def state():
        sp = delta("spectra", out_t)
        return {"spectra": sp.count(), "unique": sp.select("spectrum_id").distinct().count(),
                "by_tile": {r.bronze_path: (r.source_sha256, r.run_id) for r in
                            sp.select("bronze_path", "source_sha256", "run_id").distinct().collect()},
                "tiles": delta("tiles", out_t).count(), "quarantine": delta("quarantine", out_t).count(),
                "versions": {t: ver(t) for t in ("spectra", "pixel_quality", "tiles")}}  # fmt: skip

    a = go("A_cold")
    sa = state()
    check(
        "cold: 3 tiles, 1 quarantined, 3072 spectra",
        sa["tiles"] == 3 and sa["quarantine"] == 1 and sa["spectra"] == 3072,
        sa,
    )
    check(
        "missing source object reported, run continues",
        a["missing_from_source"] == [man[-1]],
        a["missing_from_source"],
    )
    q = delta("quarantine", out_t).collect()[0]
    check(
        "corrupt real file quarantined with stable code",
        q.quarantine_code == "NO_SPECTRAL_DATA",
        q.quarantine_code,
    )
    sub = (
        delta("corrected_spectra", out_t)
        .agg(
            F.countDistinct("subtraction_status").alias("k"),
            F.first("subtraction_status").alias("s"),
            F.count("corrected_absorbance").alias("nn"),
        )
        .collect()[0]
    )
    check(
        "missing subtraction reference -> explicit status, corrected NULL",
        sub.k == 1 and sub.s == "REFERENCE_UNAVAILABLE" and sub.nn == 0,
        sub.asDict(),
    )

    b = go("B_unchanged")
    sb = state()
    check(
        "unchanged rerun: zero decodes",
        b["status"] == "NOOP" and b["decoded_objects"] == 0,
        b["status"],
    )
    check(
        "unchanged rerun: no table versions added, zero duplicate rows",
        sb["versions"] == sa["versions"] and sb["spectra"] == sb["unique"] == 3072,
        sb["versions"],
    )

    changed = use[0]
    dbutils.fs.rm(f"{src_t}/{changed}")
    dbutils.fs.cp(
        f"{args.source_root}/{spare[0]}", f"{src_t}/{changed}"
    )  # real bytes of another tile
    c = go("C_one_changed")
    sc = state()
    others_same = all(sc["by_tile"][p] == sa["by_tile"][p] for p in use[1:])
    check(
        "one changed source: exactly 1 object decoded",
        c["decoded_objects"] == 1,
        c["decoded_objects"],
    )
    check("one changed source: its rows replaced (new sha), others untouched, no dupes",
          sc["by_tile"][changed][0] != sa["by_tile"][changed][0] and others_same and sc["spectra"] == sc["unique"] == 3072,
          {"changed_new_sha": sc["by_tile"][changed][0][:12], "others_same": others_same})  # fmt: skip

    dbutils.fs.rm(f"{src_t}/{use[1]}")
    dbutils.fs.cp(f"{args.source_root}/{spare[1]}", f"{src_t}/{use[1]}")
    try:
        go("D_fail_after_spectra", fail_at="after_spectra")
        check("partial failure raised", False, "no exception")
    except Exception as e:  # noqa: BLE001
        check("partial failure raised", "SIMULATED FAILURE" in str(e), str(e)[:120])
    sd = state()
    check("after partial failure: tiles fingerprint not committed", sd["by_tile"][use[1]][0] != sc["by_tile"][use[1]][0]
          and delta("tiles", out_t).filter(F.col("bronze_path") == use[1]).first().source_sha256 == sc["by_tile"][use[1]][0],
          "spectra replaced, tiles still old")  # fmt: skip
    e = go("E_retry")
    se = state()
    tile_sha = delta("tiles", out_t).filter(F.col("bronze_path") == use[1]).first().source_sha256
    pq_sha = {
        r.source_sha256
        for r in delta("pixel_quality", out_t)
        .filter(F.col("bronze_path") == use[1])
        .select("source_sha256")
        .distinct()
        .collect()
    }
    check("retry: 1 object decoded, all tables consistent, zero duplicates",
          e["decoded_objects"] == 1 and se["spectra"] == se["unique"] == 3072 and pq_sha == {tile_sha}
          and se["by_tile"][use[1]][0] == tile_sha, {"decoded": e["decoded_objects"], "spectra": se["spectra"]})  # fmt: skip
    f = go("F_unchanged_after_retry")
    check("rerun after retry: NOOP", f["status"] == "NOOP", f["status"])
    res.update(runs={"A": a, "B": b, "C": c, "E": e, "F": f}, checks=checks,
               all_pass=all(v["pass"] for v in checks.values()))  # fmt: skip
    report("optest", res)
    if not res["all_pass"]:
        raise SystemExit(
            "optest failed: " + ", ".join(k for k, v in checks.items() if not v["pass"])
        )


{
    "process": task_process,
    "validate": task_validate,
    "evaluate": task_evaluate,
    "bench": task_bench,
    "optest": task_optest,
}[args.task]()
