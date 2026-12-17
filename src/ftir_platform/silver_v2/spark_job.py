"""Silver v2 Databricks job: Bronze OPUS objects -> Silver v2 Delta tables under one isolated root.

Flow (each step idempotent; safe to retry after a failure at any point):
  1 discover  manifest paths -> binaryFile METADATA only (path, length, modificationTime); no content read
  2 diff      fingerprint (bronze_path, length, mtime) vs the committed `tiles` + `quarantine` tables ->
              only new or changed objects are read and decoded (unchanged rerun = zero decodes)
  3 process   binaryFile content of the changed objects -> mapInArrow(process_tile), one task per tile
              group, columnar Arrow batches -> ONE staged Delta write (scratch, under <out>/_stage/<run>)
  4 publish   per table, replaceWhere tile_id IN (changed tiles): rows of a changed tile are replaced,
              never duplicated; other tiles are untouched. Commit order puts `tiles` LAST, so a crash
              before it leaves the fingerprint unrecorded and the rerun replaces the partial rows.
  5 sample    leave-one-out tile-vs-sample outliers for the affected samples (replaceWhere sample_id)
  6 lineage   ingest_runs row: run id, label, versions, config id + canonical JSON, lab-decision state,
              counts, per-stage wall times
Tables (Delta, under <out>/): spectra, pixel_quality, pixel_decisions, corrected_spectra, tiles,
tile_summary, quarantine, sample_outliers, ingest_runs.
"""

from __future__ import annotations

import json
import time
import uuid
from datetime import UTC, datetime

PIXEL_KEYS = ["spectrum_id", "tile_id", "sample_id", "region", "tile_number", "bronze_path",
              "source_sha256", "pixel_index", "pixel_row", "pixel_col"]  # fmt: skip
SPECTRA_COLS = PIXEL_KEYS + ["cube_row", "n_points", "first_wavenumber_cm1", "last_wavenumber_cm1",
                             "absorbance", "sample_single_channel", "reference_single_channel", "qc_flags",
                             "parser_version", "silver_v2_version", "config_id"]  # fmt: skip
CORRECTED_COLS = PIXEL_KEYS + ["subtraction_status", "subtraction_reference_id", "subtraction_method",
                               "corrected_absorbance", "subtraction_change_rms", "config_id"]  # fmt: skip
TILE_COLS = ["tile_id", "sample_id", "region", "tile_number", "bronze_path", "source_sha256", "file_length",
             "source_mtime_ms", "sample_name", "acquired_date", "acquired_time", "instrument", "detector",
             "resolution_cm1", "n_scans", "pixel_pitch_x_um", "pixel_pitch_y_um", "npx", "npy", "n_points",
             "first_wavenumber_cm1", "last_wavenumber_cm1", "params_json", "unparsed_blocks_json",
             "parser_version", "silver_v2_version", "config_id", "decode_ms", "qc_ms", "arrow_ms"]  # fmt: skip
QUAR_COLS = ["tile_id", "sample_id", "bronze_path", "source_sha256", "file_length", "source_mtime_ms",
             "quarantine_code", "quarantine_detail", "parser_version", "silver_v2_version", "config_id"]  # fmt: skip
TABLES = ("spectra", "pixel_quality", "pixel_decisions", "corrected_spectra", "tile_summary", "quarantine",
          "tiles", "sample_outliers", "ingest_runs")  # fmt: skip


def _ddl(schema) -> str:
    import pyarrow as pa

    def t(x):
        if pa.types.is_string(x):
            return "STRING"
        if pa.types.is_int64(x):
            return "BIGINT"
        if pa.types.is_int32(x):
            return "INT"
        if pa.types.is_float64(x):
            return "DOUBLE"
        if pa.types.is_float32(x):
            return "FLOAT"
        if pa.types.is_boolean(x):
            return "BOOLEAN"
        if pa.types.is_list(x):
            return f"ARRAY<{t(x.value_type)}>"
        raise TypeError(x)

    return ", ".join(f"`{f.name}` {t(f.type)}" for f in schema)


def rows_to_df(spark, rows: list[dict]):
    """createDataFrame with an explicit schema: Python type per key from the non-null values
    (bool > int > float > str); all-null keys become DOUBLE; ints are widened when floats appear."""
    from pyspark.sql import types as T

    keys = sorted({k for r in rows for k in r})
    fields = []
    for k in keys:
        vals = [r.get(k) for r in rows if r.get(k) is not None]
        if vals and all(isinstance(v, datetime) for v in vals):
            t = T.TimestampType()
        elif vals and all(isinstance(v, bool) for v in vals):
            t = T.BooleanType()
        elif vals and all(isinstance(v, int) and not isinstance(v, bool) for v in vals):
            t = T.LongType()
        elif all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals):
            t = T.DoubleType()
        else:
            t = T.StringType()
        fields.append(T.StructField(k, t, True))
    conv = {f.name: f.dataType for f in fields}

    def cast(k, v):
        if v is None:
            return None
        t = conv[k]
        if isinstance(t, T.DoubleType):
            return float(v)
        if isinstance(t, T.StringType) and not isinstance(v, str):
            return json.dumps(v) if isinstance(v, (dict, list)) else str(v)
        return v

    data = [tuple(cast(k, r.get(k)) for k in keys) for r in rows]
    return spark.createDataFrame(data, T.StructType(fields))


def _quality_cols():
    from .tile import BASELINE_METHODS, ENHANCED_INTS, ENHANCED_METRICS, GOLD_METRICS

    return PIXEL_KEYS + ["n_nonfinite", *GOLD_METRICS,
                         *[f"{m}_{k}" for m in BASELINE_METHODS for k in ("score", "z")],
                         *ENHANCED_METRICS, *ENHANCED_INTS, "reason_codes", "config_id"]  # fmt: skip


def _decision_cols():
    from .tile import BASELINE_METHODS

    return PIXEL_KEYS + ["gold_status", "gold_flags", *[f"{m}_flag" for m in BASELINE_METHODS],
                         "artifact_candidate", "config_id"]  # fmt: skip


def run(spark, *, source_root: str, manifest_paths: list[str], out: str, label: str = "",
        lineage_csv: str | None = None, fail_at: str = "none", cfg=None, code_zip: str | None = None,
        dbutils=None, files_per_task: int = 1) -> dict:  # fmt: skip
    from pyspark.sql import functions as F
    from pyspark.sql.utils import AnalysisException

    from ..opus import PARSER_VERSION
    from . import SILVER_V2_VERSION
    from .config import LAB_DECISIONS, SilverV2Config
    from .quality import sample_outliers
    from .tile import UNIFIED_SCHEMA

    cfg = cfg or SilverV2Config()
    run_id = str(uuid.uuid4())
    started = datetime.now(UTC)
    timings: dict[str, float] = {}
    t_start = time.perf_counter()

    def mark(name, t0):
        timings[name] = round(time.perf_counter() - t0, 3)
        return time.perf_counter()

    def exists(table):
        """Deterministic: a wrong 'missing' answer would turn a replace into an append (duplicates)."""
        if out.startswith("/Volumes/"):
            import os

            return os.path.isdir(f"{out}/{table}/_delta_log")
        try:
            spark.read.format("delta").load(f"{out}/{table}").limit(0).collect()
            return True
        except AnalysisException:
            return False

    def align(df, table):
        """Cast to the committed table's schema (types inferred from a few Python rows can drift)."""
        target = spark.read.format("delta").load(f"{out}/{table}").schema
        have = set(df.columns)
        return df.select(*[(F.col(f.name).cast(f.dataType) if f.name in have else F.lit(None).cast(f.dataType)).alias(f.name)
                           for f in target])  # fmt: skip

    def write(df, table, col, keys):
        """Replace exactly the rows of `keys` (no duplicates on rerun); create the table if missing."""
        if exists(table):
            df = align(df, table)
        w = df.write.format("delta").option("mergeSchema", "false")
        if exists(table) and keys:
            inlist = ",".join("'" + k.replace("'", "''") + "'" for k in sorted(keys))
            w.mode("overwrite").option("replaceWhere", f"{col} IN ({inlist})").save(
                f"{out}/{table}"
            )
        elif keys:
            w.mode("append").save(f"{out}/{table}")

    # ------------------------------------------------------------------ 1 discover (metadata only)
    t0 = time.perf_counter()
    src = source_root.rstrip("/")
    full = [f"{src}/{p.lstrip('/')}" for p in manifest_paths]
    if src.startswith(
        "/Volumes/"
    ):  # UC volumes are FUSE-mounted on the driver: drop absent objects
        import os

        full = [f for f in full if os.path.exists(f)]
    if not full:
        raise FileNotFoundError(
            f"none of the {len(manifest_paths)} manifest objects exist under {src}"
        )
    meta = (spark.read.format("binaryFile").load(full)
            .select("path", "length", F.unix_millis("modificationTime").alias("mtime_ms")).collect())  # fmt: skip
    src_prefix = src.split(":")[-1].rstrip("/") + "/"
    found = {}
    for r in meta:  # binaryFile returns dbfs:/Volumes/... ; normalize to the manifest-relative path
        found[r.path.split(src_prefix, 1)[-1]] = (r.path, int(r.length), int(r.mtime_ms))
    missing = sorted(set(p.lstrip("/") for p in manifest_paths) - set(found))
    t0 = mark("discover_s", t0)

    # ------------------------------------------------------------------ 2 diff vs committed state
    committed = {}
    for table in ("tiles", "quarantine"):
        if exists(table):
            for r in (
                spark.read.format("delta")
                .load(f"{out}/{table}")
                .select("bronze_path", "file_length", "source_mtime_ms", "config_id")
                .collect()
            ):
                committed[r.bronze_path] = (
                    int(r.file_length),
                    int(r.source_mtime_ms or 0),
                    r.config_id,
                )
    todo = sorted(p for p, (_, ln, mt) in found.items()
                  if committed.get(p) != (ln, mt, cfg.config_id))  # fmt: skip
    t0 = mark("diff_s", t0)
    from .tile import tile_keys

    todo_tile_ids = [tile_keys(p)["tile_id"] for p in todo]
    affected_samples = sorted({tile_keys(p)["sample_id"] for p in todo})
    result = {"run_id": run_id, "label": label, "out": out, "manifest_objects": len(manifest_paths),
              "found": len(found), "missing_from_source": missing, "to_process": len(todo),
              "unchanged_skipped": len(found) - len(todo), "config_id": cfg.config_id}  # fmt: skip

    def log_run(status, **kw):
        row = {"run_id": run_id, "label": label, "started_at": started, "finished_at": datetime.now(UTC),
               "status": status, "parser_version": PARSER_VERSION, "silver_v2_version": SILVER_V2_VERSION,
               "config_id": cfg.config_id, "config_json": cfg.canonical(),
               "lab_decisions_json": json.dumps(LAB_DECISIONS, sort_keys=True),
               "source_root": source_root, "manifest_objects": len(manifest_paths),
               "to_process": len(todo), "timings_json": json.dumps(timings),
               "detail_json": json.dumps({**result, **kw}, default=str)}  # fmt: skip
        rows_to_df(spark, [row]).write.format("delta").mode("append").option(
            "mergeSchema", "true").save(f"{out}/ingest_runs")  # fmt: skip

    if not todo:
        timings["total_s"] = round(time.perf_counter() - t_start, 3)
        result.update(status="NOOP", decoded_objects=0, timings=timings)
        log_run("NOOP", decoded_objects=0)
        return result

    # ------------------------------------------------------------------ 3 process -> stage
    if code_zip:
        spark.addArtifacts(code_zip, pyfile=True)
    try:  # one source object per input split so tiles spread across tasks
        spark.conf.set("spark.sql.files.maxPartitionBytes", str(12 * 1024 * 1024 * files_per_task))
        spark.conf.set("spark.sql.files.openCostInBytes", str(12 * 1024 * 1024))
    except Exception as e:  # noqa: BLE001 - not every key is settable on serverless
        result["conf_note"] = str(e)[:200]
    cfg_local = cfg

    def fn(batches):
        from ftir_platform.silver_v2.tile import process_tile

        for b in batches:
            for path, content, mt in zip(b.column("path").to_pylist(), b.column("content").to_pylist(),
                                         b.column("mtime_ms").to_pylist(), strict=True):  # fmt: skip
                rel = path.split(src_prefix, 1)[-1]
                yield from process_tile(bytes(content), rel, cfg_local, source_mtime_ms=mt)

    content = (spark.read.format("binaryFile").load([found[p][0] for p in todo])
               .select("path", "content", F.unix_millis("modificationTime").alias("mtime_ms")))  # fmt: skip
    staged = (
        content.mapInArrow(fn, _ddl(UNIFIED_SCHEMA))
        .withColumn("run_id", F.lit(run_id))
        .withColumn("ingested_at", F.current_timestamp())
    )
    stage_path = f"{out}/_stage/run_id={run_id}"
    staged.write.format("delta").mode("overwrite").save(stage_path)
    t0 = mark("decode_qc_stage_write_s", t0)
    st = spark.read.format("delta").load(stage_path)
    counts = {r.record_type: r["count"] for r in st.groupBy("record_type").count().collect()}
    result["staged"] = counts
    t0 = mark("stage_count_s", t0)
    if fail_at == "after_stage":
        log_run("FAILED_SIMULATED", failed_at="after_stage")
        raise RuntimeError("SIMULATED FAILURE after staging (targets untouched)")

    # ------------------------------------------------------------------ 4 publish (tiles last)
    lineage = None
    if lineage_csv:
        lineage = (spark.read.option("header", True).csv(lineage_csv)
                   .select(F.regexp_replace("source_relative_path", "^raw/ftir_samples/", "").alias("m_path"),
                           "drive_file_id", "s3_version_id", F.col("source_sha256").alias("m_sha"))
                   .dropDuplicates(["m_path"]))  # fmt: skip
    px = st.filter("record_type = 'pixel'")
    run_cols = ["run_id", "ingested_at"]
    write(px.select(*SPECTRA_COLS, *run_cols), "spectra", "tile_id", todo_tile_ids)
    t0 = mark("write_spectra_s", t0)
    if fail_at == "after_spectra":
        log_run("FAILED_SIMULATED", failed_at="after_spectra")
        raise RuntimeError("SIMULATED FAILURE after spectra write, before tiles commit")
    if cfg.quality_enabled:  # benchmark common-stage runs write the v1 contract tables only
        write(px.select(*_quality_cols(), *run_cols), "pixel_quality", "tile_id", todo_tile_ids)
        write(px.select(*_decision_cols(), *run_cols,
                        F.lit("EXISTING_RULES_REPRODUCED").alias("gold_and_baseline_rule_status"),
                        F.lit("EXPERIMENTAL_NOT_APPROVED").alias("artifact_rule_status"),
                        F.lit(False).alias("excluded"),
                        F.lit("silver_v2: decisions are advisory; Silver never removes a spectrum").alias("decision_policy")),
              "pixel_decisions", "tile_id", todo_tile_ids)  # fmt: skip
        write(px.select(*CORRECTED_COLS, *run_cols,
                        F.lit(cfg.subtraction.setting_id).alias("compat_setting_id"),
                        F.lit(cfg.subtraction.verified).alias("compat_verified"),
                        F.lit(float(cfg.subtraction.axis_low_cm1)).alias("corrected_axis_low_cm1")),
              "corrected_spectra", "tile_id", todo_tile_ids)  # fmt: skip
    t0 = mark("write_pixel_tables_s", t0)

    tl = st.filter("record_type = 'tile'")
    tile_rows = [r.asDict() for r in tl.select("tile_id", "sample_id", "bronze_path", "source_sha256", "npx", "npy",
                                               "n_points", "resolution_cm1", "tile_summary_json",
                                               "config_id").collect()]  # fmt: skip
    summ = []
    for r in tile_rows:
        s = json.loads(r.pop("tile_summary_json"))
        rc = s.pop("reason_counts", {})
        flat = {k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in s.items()}
        flat.update({f"n_{k.lower()}": v for k, v in rc.items()})
        summ.append({**r, **flat, "run_id": run_id})
    if cfg.quality_enabled and (summ or exists("tile_summary")):  # empty replace drops stale rows
        write(rows_to_df(spark, summ), "tile_summary", "tile_id", todo_tile_ids)
    write(st.filter("record_type = 'quarantine'").select(*QUAR_COLS, *run_cols), "quarantine", "tile_id",
          todo_tile_ids)  # fmt: skip
    tiles_df = tl.select(*TILE_COLS, *run_cols)
    if lineage is not None:
        tiles_df = (tiles_df.join(lineage, tiles_df.bronze_path == lineage.m_path, "left")
                    .withColumn("phase2_sha256_match", F.col("m_sha") == F.col("source_sha256"))
                    .drop("m_path", "m_sha"))  # fmt: skip
    write(tiles_df, "tiles", "tile_id", todo_tile_ids)  # COMMIT MARKER (last)
    t0 = mark("write_tile_tables_s", t0)

    # ------------------------------------------------------------------ 5 sample-level outliers
    ts = [] if not cfg.quality_enabled else (spark.read.format("delta").load(f"{out}/tile_summary")
          .filter(F.col("sample_id").isin(affected_samples)).collect())  # fmt: skip
    rows = []
    for r in ts:
        d = r.asDict()
        n = d.get("n_spectra") or 0
        rows.append({"sample_id": d["sample_id"], "tile_id": d["tile_id"],
                     "group_key": f"npx={d['npx']},npy={d['npy']},n_points={d['n_points']},res={d['resolution_cm1']}",
                     "artifact_frac": d.get("artifact_frac"),
                     "isolated_frac": (d.get("isolated_artifacts") or 0) / n if n else None,
                     "saturated_frac": (d.get("n_saturated") or 0) / n if n else None,
                     "nonfinite_frac": (d.get("n_nonfinite") or 0) / n if n else None,
                     "median_noise_quiet_ab": d.get("median_noise_quiet_ab"),
                     "median_quiet_level_ab": d.get("median_quiet_level_ab")})  # fmt: skip
    so = sample_outliers(rows, cfg.enhanced)
    if so:
        so_df = (
            rows_to_df(spark, so)
            .withColumn("run_id", F.lit(run_id))
            .withColumn("config_id", F.lit(cfg.config_id))
        )
        write(so_df, "sample_outliers", "sample_id", affected_samples)
    t0 = mark("sample_outliers_s", t0)

    if dbutils is not None:
        try:
            dbutils.fs.rm(stage_path, True)
        except Exception as e:  # noqa: BLE001 - scratch cleanup is best effort, recorded
            result["stage_cleanup_error"] = str(e)[:200]
    timings["total_s"] = round(time.perf_counter() - t_start, 3)
    n_spectra = int(counts.get("pixel", 0))
    result.update(status="SUCCESS", decoded_objects=len(todo), new_spectra=n_spectra,
                  quarantined=int(counts.get("quarantine", 0)), timings=timings,
                  spectra_per_s=round(n_spectra / timings["total_s"], 1),
                  affected_samples=affected_samples)  # fmt: skip
    log_run("SUCCESS")
    return result
