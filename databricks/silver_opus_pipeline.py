"""Bronze -> Silver: Bruker OPUS FPA tiles -> Delta (idempotent, incremental, lineage-preserving).

Args (spark_python_task parameters):
  --limit N            process at most N new tiles (0 = all)
  --fail-after-stage   recovery test: stop after staging, before MERGE (simulated crash)
  --path-like PATTERN  SQL LIKE filter on relative path (targeted tests)
  --run-label TEXT     free-text label stored in ingest_runs

Flow: discover (metadata only) -> anti-join already-processed -> parse (mapInArrow, NaN-preserving) ->
      overwrite _parse_stage -> MERGE into opus_tiles / spectra / quarantine -> ingest_runs.
A crash anywhere before MERGE leaves the target tables untouched; re-running is safe.
"""

import argparse
import json
import sys
import uuid
from datetime import UTC, datetime

CODE = "/Workspace/Users/shruthivenkataraman07@gmail.com/ftir/pipeline"
sys.path.insert(0, f"{CODE}/ftir_platform.zip")  # driver imports from the same zip

from pyspark.sql import SparkSession  # noqa: E402
from pyspark.sql import functions as F  # noqa: E402
from pyspark.sql import types as T  # noqa: E402

from ftir_platform.opus import PARSER_VERSION  # noqa: E402

BRONZE_VOL = "/Volumes/workspace/ftir_bronze/raw_samples"
MANIFEST_CSV = "/Volumes/workspace/ftir_silver/staging/manifest/s3_migration_report.csv"
DB = "workspace.ftir_silver"

ap = argparse.ArgumentParser()
ap.add_argument("--limit", type=int, default=0)
ap.add_argument("--path-like", default="", help="SQL LIKE filter on relative path (tests)")
ap.add_argument("--fail-after-stage", action="store_true")
ap.add_argument("--run-label", default="")
args = ap.parse_args()

spark = SparkSession.builder.getOrCreate()
spark.addArtifacts(f"{CODE}/ftir_platform.zip", pyfile=True)  # ship parser to executors
run_id, started = str(uuid.uuid4()), datetime.now(UTC)

ARR = T.ArrayType(T.FloatType(), False)
UNIFIED = T.StructType(
    [
        T.StructField("record_type", T.StringType()),
        T.StructField("bronze_path", T.StringType()),
        T.StructField("source_sha256", T.StringType()),
        T.StructField("file_length", T.LongType()),
        T.StructField("parser_version", T.StringType()),
        T.StructField("sample_name", T.StringType()),
        T.StructField("acquired_date", T.StringType()),
        T.StructField("acquired_time", T.StringType()),
        T.StructField("instrument", T.StringType()),
        T.StructField("detector", T.StringType()),
        T.StructField("resolution_cm1", T.DoubleType()),
        T.StructField("n_scans", T.IntegerType()),
        T.StructField("pixel_pitch_x_um", T.DoubleType()),
        T.StructField("pixel_pitch_y_um", T.DoubleType()),
        T.StructField("npx", T.IntegerType()),
        T.StructField("npy", T.IntegerType()),
        T.StructField("n_points", T.IntegerType()),
        T.StructField("first_wavenumber_cm1", T.DoubleType()),
        T.StructField("last_wavenumber_cm1", T.DoubleType()),
        T.StructField("params_json", T.StringType()),
        T.StructField("unparsed_blocks_json", T.StringType()),
        T.StructField("spectrum_id", T.StringType()),
        T.StructField("pixel_index", T.IntegerType()),
        T.StructField("pixel_row", T.IntegerType()),
        T.StructField("pixel_col", T.IntegerType()),
        T.StructField("cube_row", T.IntegerType()),
        T.StructField("absorbance", ARR),
        T.StructField("sample_single_channel", ARR),
        T.StructField("reference_single_channel", ARR),
        T.StructField("qc_flags", T.ArrayType(T.StringType())),
        T.StructField("quarantine_code", T.StringType()),
        T.StructField("quarantine_detail", T.StringType()),
    ]
)


def parse_batches(it):
    """mapInArrow: build Arrow arrays directly (from_pandas=False) so NaN/inf in the instrument
    data are preserved exactly. pandas->Arrow would silently turn NaN into null."""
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
        for path, content in zip(paths, contents, strict=True):  # one file -> one output batch
            recs = tile_to_records(bytes(content), path)
            cols = [
                pa.array([r[f] for r in recs], type=types.get(f, pa.string()), from_pandas=False)
                for f in UNIFIED_FIELDS
            ]
            yield pa.RecordBatch.from_arrays(cols, names=UNIFIED_FIELDS)


# ---------------------------------------------------------------- DDL (idempotent)
spark.sql(f"""CREATE TABLE IF NOT EXISTS {DB}.opus_tiles (
  bronze_path STRING NOT NULL COMMENT 'Path relative to /Volumes/workspace/ftir_bronze/raw_samples',
  source_sha256 STRING NOT NULL COMMENT 'SHA-256 of the Bronze file bytes (computed in Silver)',
  file_length BIGINT, sample_name STRING, acquired_date STRING, acquired_time STRING,
  instrument STRING, detector STRING, resolution_cm1 DOUBLE COMMENT 'cm^-1', n_scans INT,
  pixel_pitch_x_um DOUBLE COMMENT 'um', pixel_pitch_y_um DOUBLE COMMENT 'um', npx INT, npy INT,
  n_points INT, first_wavenumber_cm1 DOUBLE COMMENT 'FXV, cm^-1 (axis is descending)',
  last_wavenumber_cm1 DOUBLE COMMENT 'LXV, cm^-1',
  params_json STRING COMMENT 'All OPUS parameter blocks, verbatim',
  unparsed_blocks_json STRING COMMENT 'OPUS blocks present but not decoded (recorded)',
  drive_file_id STRING, s3_version_id STRING,
  phase2_sha256_match BOOLEAN COMMENT 'Silver-computed sha256 == Phase 2 migration sha256',
  parser_version STRING, run_id STRING, ingested_at TIMESTAMP)
  COMMENT 'One row per parsed Bruker OPUS FPA tile (LUMOS-II). Lineage to Bronze and Google Drive.'
  TBLPROPERTIES (delta.enableChangeDataFeed = true)""")
spark.sql(f"""CREATE TABLE IF NOT EXISTS {DB}.spectra (
  spectrum_id STRING NOT NULL COMMENT 'sha256(source_sha256:pixel_index) - deterministic',
  source_sha256 STRING NOT NULL, bronze_path STRING NOT NULL,
  pixel_index INT COMMENT 'Index in OPUS 3-D block (row-major)', pixel_row INT, pixel_col INT,
  cube_row INT COMMENT 'Row in derived *_FPA_trans.hdf5 cube (vertically flipped)',
  n_points INT, first_wavenumber_cm1 DOUBLE, last_wavenumber_cm1 DOUBLE,
  absorbance ARRAY<FLOAT> COMMENT 'OPUS AB block as recorded (absorbance units); descending axis',
  sample_single_channel ARRAY<FLOAT> COMMENT 'OPUS ScSm as recorded (arb. units)',
  reference_single_channel ARRAY<FLOAT> COMMENT 'OPUS ScRf as recorded (arb. units)',
  qc_flags ARRAY<STRING> COMMENT 'Flags only; values are never altered',
  parser_version STRING, run_id STRING, ingested_at TIMESTAMP)
  CLUSTER BY (source_sha256)
  COMMENT 'One row per FPA pixel spectrum. Wavenumbers = linspace(first, last, n_points) cm^-1.'
  TBLPROPERTIES (delta.enableChangeDataFeed = true)""")
spark.sql(f"""CREATE TABLE IF NOT EXISTS {DB}.quarantine (
  bronze_path STRING NOT NULL, source_sha256 STRING NOT NULL, file_length BIGINT,
  quarantine_code STRING, quarantine_detail STRING, parser_version STRING, run_id STRING,
  quarantined_at TIMESTAMP) COMMENT 'Bronze files that could not be parsed/validated'""")
spark.sql(f"""CREATE TABLE IF NOT EXISTS {DB}.ingest_runs (
  run_id STRING, label STRING, started_at TIMESTAMP, finished_at TIMESTAMP, status STRING,
  candidates BIGINT, processed_files BIGINT, new_tiles BIGINT, new_spectra BIGINT,
  new_quarantine BIGINT, parser_version STRING, detail STRING)""")

# lineage manifest from Phase 2 (Drive id, S3 version, sha256) - overwrite each run
man = (
    spark.read.option("header", True)
    .csv(MANIFEST_CSV)
    .select(
        F.col("source_relative_path").alias("m_path"),
        F.col("drive_file_id"),
        F.col("s3_version_id"),
        F.col("source_sha256").alias("m_sha"),
    )
)

# ---------------------------------------------------------------- discover (metadata only)
meta = (
    spark.read.format("binaryFile")
    .option("pathGlobFilter", "*.0")
    .option("recursiveFileLookup", "true")
    .load(BRONZE_VOL)
    .select("path", "length")
    .withColumn("rel_path", F.regexp_extract("path", r"/raw_samples/(.*)$", 1))
)
done = (
    spark.table(f"{DB}.opus_tiles")
    .select("bronze_path")
    .union(spark.table(f"{DB}.quarantine").select("bronze_path"))
)
todo = meta.join(done, meta.rel_path == done.bronze_path, "left_anti").orderBy("rel_path")
if args.path_like:
    todo = todo.filter(F.col("rel_path").like(args.path_like))
if args.limit:
    todo = todo.limit(args.limit)
todo_rows = todo.select("path", "rel_path").collect()
candidates = meta.count()
print(f"run {run_id}: {candidates} OPUS files in Bronze, {len(todo_rows)} to process")


def log_run(status, **kw):
    row = dict(run_id=run_id, label=args.run_label, started_at=started,
               finished_at=datetime.now(UTC), status=status, candidates=candidates,
               processed_files=len(todo_rows), parser_version=PARSER_VERSION)  # fmt: skip
    row.update(kw)
    spark.createDataFrame([row], spark.table(f"{DB}.ingest_runs").schema).write.mode(
        "append"
    ).saveAsTable(f"{DB}.ingest_runs")


def process():
    # ---------------------------------------------------------------- parse -> stage
    content = spark.read.format("binaryFile").load([r.path for r in todo_rows])
    content = content.withColumn("rel_path", F.regexp_extract("path", r"/raw_samples/(.*)$", 1))
    staged = content.select("rel_path", "content").mapInArrow(parse_batches, UNIFIED)
    staged = staged.withColumn("run_id", F.lit(run_id)).withColumn(
        "ingested_at", F.current_timestamp()
    )
    staged.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(
        f"{DB}._parse_stage"
    )
    st = spark.table(f"{DB}._parse_stage")
    stage_counts = {r.record_type: r["count"] for r in st.groupBy("record_type").count().collect()}
    print("staged:", stage_counts)
    if args.fail_after_stage:
        log_run("FAILED_SIMULATED", new_tiles=0, new_spectra=0, new_quarantine=0,
                detail=f"simulated crash after staging {json.dumps(stage_counts)}")  # fmt: skip
        raise SystemExit("SIMULATED FAILURE after staging (recovery test) - targets untouched")

    # ---------------------------------------------------------------- MERGE (idempotent)
    st.createOrReplaceTempView("stage")
    man.createOrReplaceTempView("manifest")

    def merged(stmt):
        m = spark.sql(stmt).collect()[0].asDict()
        return int(m.get("num_inserted_rows", 0))

    new_tiles = merged(f"""MERGE INTO {DB}.opus_tiles t USING (
      SELECT s.*, m.drive_file_id, m.s3_version_id, (m.m_sha = s.source_sha256) AS phase2_sha256_match
      FROM stage s LEFT JOIN manifest m ON m.m_path = concat('raw/ftir_samples/', s.bronze_path)
         OR m.m_path = s.bronze_path
      WHERE s.record_type = 'tile') s
    ON t.bronze_path = s.bronze_path AND t.source_sha256 = s.source_sha256
    WHEN NOT MATCHED THEN INSERT (bronze_path, source_sha256, file_length, sample_name,
      acquired_date, acquired_time, instrument, detector, resolution_cm1, n_scans, pixel_pitch_x_um,
      pixel_pitch_y_um, npx, npy, n_points, first_wavenumber_cm1, last_wavenumber_cm1, params_json,
      unparsed_blocks_json, drive_file_id, s3_version_id, phase2_sha256_match, parser_version,
      run_id, ingested_at)
    VALUES (s.bronze_path, s.source_sha256, s.file_length, s.sample_name, s.acquired_date,
      s.acquired_time, s.instrument, s.detector, s.resolution_cm1, s.n_scans, s.pixel_pitch_x_um,
      s.pixel_pitch_y_um, s.npx, s.npy, s.n_points, s.first_wavenumber_cm1, s.last_wavenumber_cm1,
      s.params_json, s.unparsed_blocks_json, s.drive_file_id, s.s3_version_id, s.phase2_sha256_match,
      s.parser_version, s.run_id, s.ingested_at)""")
    new_spectra = merged(f"""MERGE INTO {DB}.spectra t
    USING (SELECT * FROM stage WHERE record_type = 'spectrum') s ON t.spectrum_id = s.spectrum_id
    WHEN NOT MATCHED THEN INSERT (spectrum_id, source_sha256, bronze_path, pixel_index, pixel_row,
      pixel_col, cube_row, n_points, first_wavenumber_cm1, last_wavenumber_cm1, absorbance,
      sample_single_channel, reference_single_channel, qc_flags, parser_version, run_id, ingested_at)
    VALUES (s.spectrum_id, s.source_sha256, s.bronze_path, s.pixel_index, s.pixel_row, s.pixel_col,
      s.cube_row, s.n_points, s.first_wavenumber_cm1, s.last_wavenumber_cm1, s.absorbance,
      s.sample_single_channel, s.reference_single_channel, s.qc_flags, s.parser_version, s.run_id,
      s.ingested_at)""")
    new_q = merged(f"""MERGE INTO {DB}.quarantine t
    USING (SELECT * FROM stage WHERE record_type = 'quarantine') s
    ON t.bronze_path = s.bronze_path AND t.source_sha256 = s.source_sha256
    WHEN NOT MATCHED THEN INSERT (bronze_path, source_sha256, file_length, quarantine_code,
      quarantine_detail, parser_version, run_id, quarantined_at)
    VALUES (s.bronze_path, s.source_sha256, s.file_length, s.quarantine_code, s.quarantine_detail,
      s.parser_version, s.run_id, s.ingested_at)""")
    # staging is scratch, not data of record: empty it now so it never duplicates Silver storage
    spark.sql(
        f"ALTER TABLE {DB}._parse_stage SET TBLPROPERTIES ("
        "'delta.deletedFileRetentionDuration'='interval 0 hours',"
        "'delta.logRetentionDuration'='interval 1 days')"
    )
    spark.sql(f"TRUNCATE TABLE {DB}._parse_stage")
    spark.sql(f"VACUUM {DB}._parse_stage RETAIN 0 HOURS")
    log_run("SUCCESS", new_tiles=new_tiles, new_spectra=new_spectra, new_quarantine=new_q,
            detail=json.dumps(stage_counts))  # fmt: skip
    print(json.dumps({"run_id": run_id, "staged": stage_counts, "new_tiles": new_tiles,
                      "new_spectra": new_spectra, "new_quarantine": new_q}))  # fmt: skip


if todo_rows:
    process()
else:  # normal completion (sys.exit is reported as a failure on serverless)
    log_run("NOOP", new_tiles=0, new_spectra=0, new_quarantine=0, detail="nothing new")
    print("nothing new - idempotent no-op")
