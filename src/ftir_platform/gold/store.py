"""Gold Delta store (delta-rs): idempotent, schema-enforced, run-tracked.

Tables (business keys):
  gold_spectrum_qc            (spectrum_id, qc_version)       one row per source spectrum per QC version
  gold_preprocessed_spectra   (spectrum_id, config_id)        processed arrays for ELIGIBLE/WARNING only
  gold_processing_exceptions  (spectrum_id, config_id, stage) structured reasons (INVALID/EXCLUDED/FAILED)
  gold_processing_runs        (run_id)                        RUNNING -> COMMITTED | FAILED

Atomicity: each table write is an atomic Delta commit; outputs are MERGE insert-if-absent on the
business key, and values are deterministic for (spectrum, config), so a retried or resumed run can
never duplicate or alter rows. A run is complete ONLY when its gold_processing_runs row is
COMMITTED (written last, with counts). Readers must filter on committed runs (see
`committed_coverage`). Arrays are stored once per (spectrum, config) - no duplication across
tables; the wavenumber grid is a reference (grid_id), not repeated per row.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa
from deltalake import DeltaTable, write_deltalake
from deltalake.exceptions import TableNotFoundError

F32 = pa.list_(pa.field("item", pa.float32(), nullable=False))
SCHEMAS = {
    "gold_spectrum_qc": pa.schema([
        ("spectrum_id", pa.string()), ("qc_version", pa.string()), ("source_sha256", pa.string()),
        ("bronze_path", pa.string()), ("bronze_uri", pa.string()), ("sample_id", pa.string()),
        ("region_id", pa.string()), ("pixel_index", pa.int32()), ("pixel_row", pa.int32()),
        ("pixel_col", pa.int32()), ("silver_spectra_version", pa.int32()),
        ("silver_tiles_version", pa.int32()), ("drive_file_id", pa.string()),
        ("s3_version_id", pa.string()), ("silver_qc_flags", pa.list_(pa.string())),
        ("gold_flags", pa.list_(pa.string())), ("qc_status", pa.string()),
        ("eligible_for_preprocessing", pa.bool_()), ("ab_max", pa.float64()), ("ab_min", pa.float64()),
        ("frac_above_high", pa.float64()), ("snr", pa.float64()), ("noise_quiet", pa.float64()),
        ("baseline_drift", pa.float64()), ("co2_excess", pa.float64()), ("run_id", pa.string()),
        ("processed_at", pa.timestamp("us", tz="UTC")),
    ]),
    "gold_preprocessed_spectra": pa.schema([
        ("spectrum_id", pa.string()), ("config_id", pa.string()), ("config_name", pa.string()),
        ("source_sha256", pa.string()), ("sample_id", pa.string()), ("grid_id", pa.string()),
        ("intensity", F32), ("baseline_method", pa.string()), ("baseline_params", pa.string()),
        ("smoothing", pa.string()), ("normalization", pa.string()), ("qc_status", pa.string()),
        ("gold_version", pa.string()), ("silver_spectra_version", pa.int32()), ("run_id", pa.string()),
        ("processed_at", pa.timestamp("us", tz="UTC")),
    ]),
    "gold_processing_exceptions": pa.schema([
        ("spectrum_id", pa.string()), ("config_id", pa.string()), ("stage", pa.string()),
        ("category", pa.string()), ("explanation", pa.string()), ("retry_eligible", pa.bool_()),
        ("source_sha256", pa.string()), ("run_id", pa.string()), ("recorded_at", pa.timestamp("us", tz="UTC")),
    ]),
    "gold_processing_runs": pa.schema([
        ("run_id", pa.string()), ("config_id", pa.string()), ("config_name", pa.string()),
        ("config_json", pa.string()), ("code_version", pa.string()), ("dependencies", pa.string()),
        ("silver_spectra_version", pa.int32()), ("silver_tiles_version", pa.int32()),
        ("input_selection", pa.string()), ("status", pa.string()),
        ("started_at", pa.timestamp("us", tz="UTC")), ("finished_at", pa.timestamp("us", tz="UTC")),
        ("n_input", pa.int64()), ("n_processed", pa.int64()), ("n_warning", pa.int64()),
        ("n_excluded", pa.int64()), ("n_invalid", pa.int64()), ("n_failed", pa.int64()),
        ("n_new_rows", pa.int64()), ("duration_s", pa.float64()), ("stage_seconds", pa.string()),
        ("peak_rss_mb", pa.float64()), ("error_summary", pa.string()),
    ]),
}  # fmt: skip
KEYS = {
    "gold_spectrum_qc": ["spectrum_id", "qc_version"],
    "gold_preprocessed_spectra": ["spectrum_id", "config_id"],
    "gold_processing_exceptions": ["spectrum_id", "config_id", "stage"],
    "gold_processing_runs": ["run_id"],
}


def now() -> datetime:
    return datetime.now(UTC)


class GoldStore:
    def __init__(self, root: str | Path, storage_options: dict | None = None):
        self.root = str(root)
        self.opts = storage_options

    def uri(self, table: str) -> str:
        return f"{self.root.rstrip('/')}/{table}"

    def table(self, name: str) -> DeltaTable | None:
        try:
            return DeltaTable(self.uri(name), storage_options=self.opts)
        except TableNotFoundError:
            return None

    def _ensure(self, name: str) -> DeltaTable:
        t = self.table(name)
        if t is None:
            write_deltalake(self.uri(name), SCHEMAS[name].empty_table(), mode="append",
                            storage_options=self.opts)  # fmt: skip
            t = DeltaTable(self.uri(name), storage_options=self.opts)
        return t

    def merge_insert(self, name: str, data: pa.Table) -> int:
        """Insert rows whose business key is absent. Returns number of inserted rows."""
        data = data.select(SCHEMAS[name].names).cast(SCHEMAS[name])  # schema enforcement
        if data.num_rows == 0:
            return 0
        t = self._ensure(name)
        pred = " AND ".join(f"t.{k} = s.{k}" for k in KEYS[name])
        res = (t.merge(data, predicate=pred, source_alias="s", target_alias="t")
               .when_not_matched_insert_all().execute())  # fmt: skip
        return int(res.get("num_target_rows_inserted", 0))

    def upsert_run(self, row: dict) -> None:
        data = pa.Table.from_pylist([row], schema=SCHEMAS["gold_processing_runs"])
        t = self._ensure("gold_processing_runs")
        (t.merge(data, predicate="t.run_id = s.run_id", source_alias="s", target_alias="t")
          .when_matched_update_all().when_not_matched_insert_all().execute())  # fmt: skip

    def count(self, name: str) -> int:
        t = self.table(name)
        return 0 if t is None else t.to_pyarrow_table(columns=KEYS[name][:1]).num_rows

    def committed_coverage(self, config_id: str) -> dict:
        runs = self.table("gold_processing_runs")
        if runs is None:
            return {"committed_runs": 0}
        r = runs.to_pyarrow_table().to_pylist()
        mine = [x for x in r if x["config_id"] == config_id]
        return {
            "committed_runs": sum(x["status"] == "COMMITTED" for x in mine),
            "failed_runs": sum(x["status"] == "FAILED" for x in mine),
            "running_runs": sum(x["status"] == "RUNNING" for x in mine),
        }


def dumps(o) -> str:
    return json.dumps(o, sort_keys=True, default=str)
