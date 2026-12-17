"""Validate Silver OPUS tables (read-only). Writes JSON results to the Silver staging volume.

Args: --expect-tiles N --expect-quarantine N --out NAME
"""

import argparse
import json

from pyspark.sql import SparkSession

DB = "workspace.ftir_silver"
ap = argparse.ArgumentParser()
ap.add_argument("--expect-tiles", type=int, required=True)
ap.add_argument("--expect-quarantine", type=int, required=True)
ap.add_argument("--out", default="validation")
args = ap.parse_args()
spark = SparkSession.builder.getOrCreate()
q = lambda sql: spark.sql(sql).collect()[0][0]  # noqa: E731
res = {}


def check(name, ok, value):
    res[name] = {"pass": bool(ok), "value": value}
    print(("PASS" if ok else "FAIL"), name, value)


tiles = q(f"SELECT count(*) FROM {DB}.opus_tiles")
spectra = q(f"SELECT count(*) FROM {DB}.spectra")
quar = q(f"SELECT count(*) FROM {DB}.quarantine")
check("tile_count", tiles == args.expect_tiles, tiles)
check("spectra_count == tiles*1024", spectra == tiles * 1024, spectra)
check("quarantine_count", quar == args.expect_quarantine, quar)
check("spectrum_id_unique",
      q(f"SELECT count(*) - count(DISTINCT spectrum_id) FROM {DB}.spectra") == 0, "dupes=0")  # fmt: skip
check("tile_path_unique",
      q(f"SELECT count(*) - count(DISTINCT bronze_path) FROM {DB}.opus_tiles") == 0, "dupes=0")  # fmt: skip
bad = q(f"""SELECT count(*) FROM (SELECT t.source_sha256, t.npx*t.npy AS exp, count(s.spectrum_id) n
  FROM {DB}.opus_tiles t LEFT JOIN {DB}.spectra s USING (source_sha256)
  GROUP BY t.source_sha256, t.npx, t.npy HAVING n <> exp)""")
check("every_tile_has_npx*npy_spectra", bad == 0, f"incomplete_tiles={bad}")
orphan = q(f"""SELECT count(*) FROM {DB}.spectra s LEFT ANTI JOIN {DB}.opus_tiles t
  USING (source_sha256)""")
check("no_orphan_spectra", orphan == 0, orphan)
both = q(f"""SELECT count(*) FROM {DB}.opus_tiles t JOIN {DB}.quarantine x USING (bronze_path)""")
check("no_file_in_both_tiles_and_quarantine", both == 0, both)
arr = q(f"""SELECT count(*) FROM {DB}.spectra WHERE size(absorbance) <> n_points
  OR size(sample_single_channel) <> n_points OR size(reference_single_channel) <> n_points""")
check("array_lengths_equal_n_points", arr == 0, arr)
nn = q(f"""SELECT count(*) FROM {DB}.opus_tiles WHERE drive_file_id IS NULL
  OR s3_version_id IS NULL OR phase2_sha256_match IS DISTINCT FROM true""")
check("lineage_complete_and_phase2_sha256_match", nn == 0, f"violations={nn}")
crashed = q(f"""SELECT count(*) FROM {DB}.spectra WHERE run_id IN
  (SELECT run_id FROM {DB}.ingest_runs WHERE status = 'FAILED_SIMULATED')""")
check("crashed_run_left_no_rows", crashed == 0, crashed)
# AB identity on a deterministic 1% sample, recomputed in SQL (finite points only; NaN/inf are
# preserved as recorded and reported separately below)
ab = spark.sql(f"""SELECT max(abs(d)) FROM (
  SELECT explode(filter(zip_with(absorbance,
    zip_with(sample_single_channel, reference_single_channel, (s, r) -> log10(r / s)),
    (a, c) -> a - c), d -> NOT isnan(d) AND abs(d) < double('inf'))) AS d
  FROM {DB}.spectra WHERE conv(substr(spectrum_id, 1, 4), 16, 10) % 100 = 0)""").collect()[0][0]
check("ab_equals_log10(ScRf/ScSm)_sample_finite", ab is not None and ab < 1e-5, ab)
nf = spark.sql(f"""SELECT count(*) spectra, count(DISTINCT source_sha256) tiles FROM {DB}.spectra
  WHERE array_contains(qc_flags, 'NONFINITE_VALUES')""").collect()[0]
res["nonfinite"] = {"spectra": nf[0], "tiles": nf[1]}
nf_check = q(f"""SELECT count(*) FROM {DB}.spectra WHERE NOT array_contains(qc_flags, 'NONFINITE_VALUES')
  AND exists(concat(absorbance, sample_single_channel, reference_single_channel),
             x -> isnan(x) OR abs(x) = float('inf'))""")
check("nonfinite_values_always_flagged", nf_check == 0, nf_check)
axis = q(f"""SELECT count(DISTINCT concat(n_points, ':', first_wavenumber_cm1, ':',
  last_wavenumber_cm1)) FROM {DB}.opus_tiles""")
check("single_spectral_axis", axis == 1, axis)
flags = {
    r[0]: r[1]
    for r in spark.sql(f"""SELECT f, count(*) FROM {DB}.spectra
  LATERAL VIEW explode(qc_flags) e AS f GROUP BY f""").collect()
}
res["qc_flag_counts"] = flags
res["quarantine"] = [
    r.asDict()
    for r in spark.sql(
        f"SELECT bronze_path, quarantine_code, file_length FROM {DB}.quarantine"
    ).collect()
]
res["runs"] = [r.asDict() for r in spark.sql(
    f"SELECT label, status, processed_files, new_tiles, new_spectra, new_quarantine "
    f"FROM {DB}.ingest_runs ORDER BY started_at").collect()]  # fmt: skip
res["per_sample"] = [
    r.asDict()
    for r in spark.sql(f"""SELECT split(bronze_path,'/')[0] sample,
  count(*) tiles FROM {DB}.opus_tiles GROUP BY 1 ORDER BY 1""").collect()
]
res["all_pass"] = all(v["pass"] for k, v in res.items() if isinstance(v, dict) and "pass" in v)
with open(f"/Volumes/workspace/ftir_silver/staging/{args.out}.json", "w") as fh:
    json.dump(res, fh, indent=2, default=str)
print(json.dumps(res, default=str))
if not res["all_pass"]:
    raise SystemExit("validation failed")
