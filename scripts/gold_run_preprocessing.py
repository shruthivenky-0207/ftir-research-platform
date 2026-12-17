"""Phase 4 Gold preprocessing runner (configuration-driven, idempotent, run-tracked).

    .venv/bin/python scripts/gold_run_preprocessing.py --input data/gold/pilot_silver.parquet \
        --variant C_asls_l2 [--store data/gold/delta] [--fail-after-chunks N] [--chunk 2000]

Input: a parquet extract of Silver spectra@v5 rows (built by scripts/gold_build_pilot.py) with
spectrum_id, source_sha256, bronze_path, pixel_*, absorbance, qc_flags. Silver itself is never
written. Output: Gold Delta tables under --store (local by default; S3 only with explicit approval).
"""

from __future__ import annotations

import argparse
import json
import platform
import resource
import subprocess
import sys
import time
import uuid
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa

from ftir_platform.gold.configuration import GOLD_VERSION, VARIANTS, GoldConfig, QCConfig
from ftir_platform.gold.grid_alignment import grid_id, opus_axis
from ftir_platform.gold.lineage import attach_lineage
from ftir_platform.gold.preprocessing import run_batch
from ftir_platform.gold.store import GoldStore, dumps, now

ROOT = Path(__file__).resolve().parents[1]
SILVER_SPECTRA_V, SILVER_TILES_V = 5, 4
RETRYABLE = {"NORMALIZATION_UNSAFE": False, "NONFINITE_OUTPUT": False, "NONFINITE": False,
             "FLAT_SPECTRUM": False, "HIGH_AB_BROADBAND": False, "UNSUPPORTED_SOURCE": True,
             "INVALID_AXIS": False, "INVALID_LENGTH": False, "INSUFFICIENT_COVERAGE": False}  # fmt: skip


def qc_version(qc: QCConfig) -> str:
    import hashlib
    from dataclasses import asdict

    s = json.dumps({"qc": asdict(qc), "v": GOLD_VERSION}, sort_keys=True)
    return hashlib.sha256(s.encode()).hexdigest()[:16]


def code_version() -> str:
    try:
        sha = subprocess.run(["/usr/bin/git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                             cwd=ROOT).stdout.strip()  # fmt: skip
    except Exception:  # noqa: BLE001
        sha = ""
    return f"{GOLD_VERSION}+git:{sha or 'uncommitted'}"


def deps() -> str:
    import deltalake
    import scipy

    return json.dumps({"python": platform.python_version(), "numpy": np.__version__,
                       "scipy": scipy.__version__, "pyarrow": pa.__version__,
                       "deltalake": deltalake.__version__})  # fmt: skip


def run(input_path: str, cfg: GoldConfig, store: GoldStore, chunk: int = 2000,
        fail_after_chunks: int = 0, run_id: str | None = None) -> dict:  # fmt: skip
    run_id = run_id or str(uuid.uuid4())
    qv = qc_version(cfg.qc)
    rows = pd.read_parquet(input_path)
    tiles = pd.read_parquet(ROOT / "data/gold/silver_tiles_v4.parquet")
    rows = attach_lineage(rows, tiles, SILVER_SPECTRA_V, SILVER_TILES_V)
    axis = opus_axis(rows.first_wavenumber_cm1.iloc[0], rows.last_wavenumber_cm1.iloc[0], 882)
    gid = grid_id(axis)
    # incremental: skip spectra this config already accounted for (output or exception)
    done = set()
    for name in ("gold_preprocessed_spectra", "gold_processing_exceptions"):
        t = store.table(name)
        if t is not None:
            tb = t.to_pyarrow_table(columns=["spectrum_id", "config_id"])
            df = tb.to_pandas()
            done |= set(df.loc[df.config_id == cfg.config_id, "spectrum_id"])
    todo = rows[~rows.spectrum_id.isin(done)].reset_index(drop=True)
    started = now()
    base_run = dict(run_id=run_id, config_id=cfg.config_id, config_name=cfg.name,
                    config_json=cfg.canonical(), code_version=code_version(), dependencies=deps(),
                    silver_spectra_version=SILVER_SPECTRA_V, silver_tiles_version=SILVER_TILES_V,
                    input_selection=json.dumps({"input": str(input_path), "rows": len(rows),
                                                "already_done": len(rows) - len(todo)}),
                    status="RUNNING", started_at=started, finished_at=None, n_input=len(rows),
                    n_processed=0, n_warning=0, n_excluded=0, n_invalid=0, n_failed=0,
                    n_new_rows=0, duration_s=None, stage_seconds=None, peak_rss_mb=None,
                    error_summary=None)  # fmt: skip
    store.upsert_run(base_run)
    counts = dict.fromkeys(["ELIGIBLE", "WARNING", "EXCLUDED", "INVALID", "FAILED"], 0)
    stage_t: dict[str, float] = {}
    new_rows, t0 = 0, time.time()
    try:
        for ci, s in enumerate(range(0, len(todo), chunk)):
            if fail_after_chunks and ci >= fail_after_chunks:
                raise RuntimeError(f"SIMULATED FAILURE after {ci} chunk(s)")
            part = todo.iloc[s : s + chunk]
            ab = np.stack(part.absorbance.to_numpy())
            src_hash = hash(ab.tobytes())
            res = run_batch(ab, axis, cfg, bronze_paths=part.bronze_path.tolist())
            assert hash(ab.tobytes()) == src_hash, "input mutated"  # non-destructive guarantee
            for k, v in res.stage_seconds.items():
                stage_t[k] = stage_t.get(k, 0.0) + v
            ts = now()
            for st in res.status:
                counts[st] += 1
            qc = pd.DataFrame({
                "spectrum_id": part.spectrum_id, "qc_version": qv, "source_sha256": part.source_sha256,
                "bronze_path": part.bronze_path, "bronze_uri": part.bronze_uri, "sample_id": part.sample_id,
                "region_id": part.region_id, "pixel_index": part.pixel_index, "pixel_row": part.pixel_row,
                "pixel_col": part.pixel_col, "silver_spectra_version": SILVER_SPECTRA_V,
                "silver_tiles_version": SILVER_TILES_V, "drive_file_id": part.drive_file_id,
                "s3_version_id": part.s3_version_id, "silver_qc_flags": part.qc_flags.map(list),
                "gold_flags": res.gold_flags, "qc_status": [
                    "FAILED" if x == "FAILED" else x for x in res.status],
                "eligible_for_preprocessing": np.isin(res.status, ["ELIGIBLE", "WARNING", "FAILED"]),
                **{k: res.metrics[k] for k in ("ab_max", "ab_min", "frac_above_high", "snr",
                                               "noise_quiet", "baseline_drift", "co2_excess")},
                "run_id": run_id, "processed_at": ts})  # fmt: skip
            new_rows += store.merge_insert(
                "gold_spectrum_qc", pa.Table.from_pandas(qc, preserve_index=False)
            )
            ok = np.isin(res.status, ["ELIGIBLE", "WARNING"])
            bl = cfg.baseline
            prep = pd.DataFrame({
                "spectrum_id": part.spectrum_id[ok].values, "config_id": cfg.config_id,
                "config_name": cfg.name, "source_sha256": part.source_sha256[ok].values,
                "sample_id": part.sample_id[ok].values, "grid_id": gid,
                "intensity": list(res.processed[ok]), "baseline_method": bl.method,
                "baseline_params": dumps({"lam": bl.lam, "p": bl.p, "n_iter": bl.n_iter} if bl.method == "asls" else {}),
                "smoothing": dumps(vars(cfg.smoothing)), "normalization": cfg.normalization.method,
                "qc_status": res.status[ok], "gold_version": GOLD_VERSION,
                "silver_spectra_version": SILVER_SPECTRA_V, "run_id": run_id, "processed_at": ts})  # fmt: skip
            new_rows += store.merge_insert(
                "gold_preprocessed_spectra", pa.Table.from_pandas(prep, preserve_index=False)
            )
            ex = [
                {"spectrum_id": part.spectrum_id.iloc[i], "config_id": cfg.config_id,
                 "stage": "processing" if res.status[i] == "FAILED" else "screening",
                 "category": res.status[i], "explanation": ";".join(res.reasons[i]) or "unspecified",
                 "retry_eligible": any(RETRYABLE.get(r, False) for r in res.reasons[i]),
                 "source_sha256": part.source_sha256.iloc[i], "run_id": run_id, "recorded_at": ts}
                for i in np.where(~ok)[0]
            ]  # fmt: skip
            if ex:
                new_rows += store.merge_insert(
                    "gold_processing_exceptions", pa.Table.from_pylist(ex)
                )
        status, err = "COMMITTED", None
    except Exception as e:  # noqa: BLE001
        status, err = "FAILED", f"{type(e).__name__}: {e}"[:500]
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024)  # macOS: bytes
    summary = dict(base_run, status=status, finished_at=now(), n_processed=counts["ELIGIBLE"] + counts["WARNING"],
                   n_warning=counts["WARNING"], n_excluded=counts["EXCLUDED"], n_invalid=counts["INVALID"],
                   n_failed=counts["FAILED"], n_new_rows=new_rows, duration_s=time.time() - t0,
                   stage_seconds=json.dumps(stage_t), peak_rss_mb=rss, error_summary=err)  # fmt: skip
    store.upsert_run(summary)
    return {k: summary[k] for k in ("run_id", "status", "n_input", "n_processed", "n_warning",
                                    "n_excluded", "n_invalid", "n_failed", "n_new_rows",
                                    "duration_s", "error_summary")} | {"todo": len(todo), "stage_seconds": stage_t}  # fmt: skip


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--variant", required=True, choices=sorted(VARIANTS))
    ap.add_argument("--store", default=str(ROOT / "data/gold/delta"))
    ap.add_argument("--chunk", type=int, default=2000)
    ap.add_argument("--fail-after-chunks", type=int, default=0)
    a = ap.parse_args()
    if a.store.startswith("s3://"):
        sys.exit("Writing Gold to S3 requires explicit approval; use a local --store for pilots.")
    out = run(a.input, VARIANTS[a.variant], GoldStore(a.store), a.chunk, a.fail_after_chunks)
    print(json.dumps(out, default=str))
    return 0 if out["status"] == "COMMITTED" else 1


if __name__ == "__main__":
    sys.exit(main())
