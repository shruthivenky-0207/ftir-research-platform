"""Benchmark harness: the EXISTING Silver v1 path (databricks/silver_opus_pipeline.py) on a manifest,
redirected to isolated path-based Delta tables (never the published workspace.ftir_silver tables).

The transform is the v1 code unchanged: ftir_platform.silver.tile_to_records -> per-field pa.array
from Python lists (from_pandas=False) -> mapInArrow -> staged Delta -> MERGE INTO opus_tiles / spectra /
quarantine. Only table names became paths; SQL text is otherwise copied from the v1 script.
"""

from __future__ import annotations

import time


def _v1_schema():
    from pyspark.sql import types as T

    ARR = T.ArrayType(T.FloatType(), False)
    s, d, i = T.StringType(), T.DoubleType(), T.IntegerType()
    f = [("record_type", s), ("bronze_path", s), ("source_sha256", s), ("file_length", T.LongType()),
         ("parser_version", s), ("sample_name", s), ("acquired_date", s), ("acquired_time", s),
         ("instrument", s), ("detector", s), ("resolution_cm1", d), ("n_scans", i), ("pixel_pitch_x_um", d),
         ("pixel_pitch_y_um", d), ("npx", i), ("npy", i), ("n_points", i), ("first_wavenumber_cm1", d),
         ("last_wavenumber_cm1", d), ("params_json", s), ("unparsed_blocks_json", s), ("spectrum_id", s),
         ("pixel_index", i), ("pixel_row", i), ("pixel_col", i), ("cube_row", i), ("absorbance", ARR),
         ("sample_single_channel", ARR), ("reference_single_channel", ARR),
         ("qc_flags", T.ArrayType(T.StringType())), ("quarantine_code", s), ("quarantine_detail", s)]  # fmt: skip
    return T.StructType([T.StructField(n, t) for n, t in f])


def parse_batches(it):  # verbatim from databricks/silver_opus_pipeline.py
    import pyarrow as pa

    from ftir_platform.silver import UNIFIED_FIELDS, tile_to_records

    f32list = pa.list_(pa.field("element", pa.float32(), nullable=False))
    types = {
        "file_length": pa.int64(), "resolution_cm1": pa.float64(), "n_scans": pa.int32(),
        "pixel_pitch_x_um": pa.float64(), "pixel_pitch_y_um": pa.float64(), "npx": pa.int32(),
        "npy": pa.int32(), "n_points": pa.int32(), "first_wavenumber_cm1": pa.float64(),
        "last_wavenumber_cm1": pa.float64(), "pixel_index": pa.int32(), "pixel_row": pa.int32(),
        "pixel_col": pa.int32(), "cube_row": pa.int32(), "absorbance": f32list,
        "sample_single_channel": f32list, "reference_single_channel": f32list,
        "qc_flags": pa.list_(pa.string()),
    }  # fmt: skip
    for batch in it:
        paths = batch.column("rel_path").to_pylist()
        contents = batch.column("content").to_pylist()
        for path, content in zip(paths, contents, strict=True):
            recs = tile_to_records(bytes(content), path)
            cols = [
                pa.array([r[f] for r in recs], type=types.get(f, pa.string()), from_pandas=False)
                for f in UNIFIED_FIELDS
            ]
            yield pa.RecordBatch.from_arrays(cols, names=UNIFIED_FIELDS)


def run_v1(
    spark, *, source_root: str, manifest_paths: list[str], out: str, code_zip: str | None = None
) -> dict:
    from pyspark.sql import functions as F

    t_start = time.perf_counter()
    timings = {}
    src = source_root.rstrip("/")
    if code_zip:
        spark.addArtifacts(code_zip, pyfile=True)
    for ddl in (
        f"""CREATE TABLE IF NOT EXISTS delta.`{out}/opus_tiles` (bronze_path STRING NOT NULL,
        source_sha256 STRING NOT NULL, file_length BIGINT, sample_name STRING, acquired_date STRING,
        acquired_time STRING, instrument STRING, detector STRING, resolution_cm1 DOUBLE, n_scans INT,
        pixel_pitch_x_um DOUBLE, pixel_pitch_y_um DOUBLE, npx INT, npy INT, n_points INT,
        first_wavenumber_cm1 DOUBLE, last_wavenumber_cm1 DOUBLE, params_json STRING,
        unparsed_blocks_json STRING, parser_version STRING, run_id STRING, ingested_at TIMESTAMP)""",
        f"""CREATE TABLE IF NOT EXISTS delta.`{out}/spectra` (spectrum_id STRING NOT NULL,
        source_sha256 STRING NOT NULL, bronze_path STRING NOT NULL, pixel_index INT, pixel_row INT,
        pixel_col INT, cube_row INT, n_points INT, first_wavenumber_cm1 DOUBLE, last_wavenumber_cm1 DOUBLE,
        absorbance ARRAY<FLOAT>, sample_single_channel ARRAY<FLOAT>, reference_single_channel ARRAY<FLOAT>,
        qc_flags ARRAY<STRING>, parser_version STRING, run_id STRING, ingested_at TIMESTAMP)
        CLUSTER BY (source_sha256)""",
        f"""CREATE TABLE IF NOT EXISTS delta.`{out}/quarantine` (bronze_path STRING NOT NULL,
        source_sha256 STRING NOT NULL, file_length BIGINT, quarantine_code STRING, quarantine_detail STRING,
        parser_version STRING, run_id STRING, quarantined_at TIMESTAMP)""",
    ):
        try:
            spark.sql(ddl)
        except Exception:  # noqa: BLE001 - liquid clustering DDL on a path table may be unsupported
            spark.sql(ddl.replace("CLUSTER BY (source_sha256)", ""))
    t0 = time.perf_counter()
    timings["ddl_s"] = round(t0 - t_start, 3)
    full = [f"{src}/{p.lstrip('/')}" for p in manifest_paths]
    content = spark.read.format("binaryFile").load(full)
    content = content.withColumn("rel_path", F.regexp_extract("path", r"/raw_samples/(.*)$", 1))
    staged = content.select("rel_path", "content").mapInArrow(parse_batches, _v1_schema())
    staged = staged.withColumn("run_id", F.lit("v1bench")).withColumn(
        "ingested_at", F.current_timestamp()
    )
    staged.write.format("delta").mode("overwrite").option("overwriteSchema", "true").save(
        f"{out}/_parse_stage"
    )
    timings["parse_stage_write_s"] = round(time.perf_counter() - t0, 3)
    t0 = time.perf_counter()
    spark.read.format("delta").load(f"{out}/_parse_stage").createOrReplaceTempView("stage")

    def merged(stmt):
        return int(spark.sql(stmt).collect()[0].asDict().get("num_inserted_rows", 0))

    n_t = merged(f"""MERGE INTO delta.`{out}/opus_tiles` t USING (SELECT * FROM stage WHERE record_type = 'tile') s
    ON t.bronze_path = s.bronze_path AND t.source_sha256 = s.source_sha256
    WHEN NOT MATCHED THEN INSERT (bronze_path, source_sha256, file_length, sample_name, acquired_date,
      acquired_time, instrument, detector, resolution_cm1, n_scans, pixel_pitch_x_um, pixel_pitch_y_um, npx,
      npy, n_points, first_wavenumber_cm1, last_wavenumber_cm1, params_json, unparsed_blocks_json,
      parser_version, run_id, ingested_at)
    VALUES (s.bronze_path, s.source_sha256, s.file_length, s.sample_name, s.acquired_date, s.acquired_time,
      s.instrument, s.detector, s.resolution_cm1, s.n_scans, s.pixel_pitch_x_um, s.pixel_pitch_y_um, s.npx,
      s.npy, s.n_points, s.first_wavenumber_cm1, s.last_wavenumber_cm1, s.params_json,
      s.unparsed_blocks_json, s.parser_version, s.run_id, s.ingested_at)""")
    n_s = merged(f"""MERGE INTO delta.`{out}/spectra` t
    USING (SELECT * FROM stage WHERE record_type = 'spectrum') s ON t.spectrum_id = s.spectrum_id
    WHEN NOT MATCHED THEN INSERT (spectrum_id, source_sha256, bronze_path, pixel_index, pixel_row, pixel_col,
      cube_row, n_points, first_wavenumber_cm1, last_wavenumber_cm1, absorbance, sample_single_channel,
      reference_single_channel, qc_flags, parser_version, run_id, ingested_at)
    VALUES (s.spectrum_id, s.source_sha256, s.bronze_path, s.pixel_index, s.pixel_row, s.pixel_col, s.cube_row,
      s.n_points, s.first_wavenumber_cm1, s.last_wavenumber_cm1, s.absorbance, s.sample_single_channel,
      s.reference_single_channel, s.qc_flags, s.parser_version, s.run_id, s.ingested_at)""")
    n_q = merged(f"""MERGE INTO delta.`{out}/quarantine` t
    USING (SELECT * FROM stage WHERE record_type = 'quarantine') s
    ON t.bronze_path = s.bronze_path AND t.source_sha256 = s.source_sha256
    WHEN NOT MATCHED THEN INSERT (bronze_path, source_sha256, file_length, quarantine_code, quarantine_detail,
      parser_version, run_id, quarantined_at)
    VALUES (s.bronze_path, s.source_sha256, s.file_length, s.quarantine_code, s.quarantine_detail,
      s.parser_version, s.run_id, s.ingested_at)""")
    timings["merge_s"] = round(time.perf_counter() - t0, 3)
    timings["total_s"] = round(time.perf_counter() - t_start, 3)
    return {"path": "v1", "new_tiles": n_t, "new_spectra": n_s, "new_quarantine": n_q, "timings": timings,
            "spectra_per_s": round(n_s / timings["total_s"], 1)}  # fmt: skip
