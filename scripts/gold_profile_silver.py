"""Phase 4A: full-population QC profile of Silver absorbance (local, read-only, no Databricks compute).

    .venv/bin/python scripts/gold_profile_silver.py [--workers 6]

Reads ONLY spectrum_id/source_sha256/absorbance of pinned Silver snapshot spectra@v5, one active
Parquet file at a time (resumable: finished files are skipped), computes per-spectrum metrics with
the shared Gold QC rules, and writes data/gold/profile_parts/<file>.parquet (git-ignored).
Credentials are re-minted on expiry (aws login rotates them ~every 15 min).
Cost: S3 egress for the absorbance column only (~$0.09/GB).
"""

from __future__ import annotations

import argparse
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from ftir_platform.gold.configuration import QCConfig
from ftir_platform.gold.spectral_qc import spectrum_metrics
from ftir_platform.silver_reader import s3fs, snapshot_files

SILVER_VERSION = 5
AXIS = np.linspace(3996.3595174737193, 1199.860125182737, 882)
PARTS = Path(__file__).resolve().parents[1] / "data/gold/profile_parts"


def profile_file(path: str, qc: QCConfig) -> int:
    out = PARTS / (Path(path).name + ".metrics.parquet")
    if out.exists():
        return pq.read_metadata(out).num_rows
    for attempt in range(3):
        try:
            tb = pq.read_table(path, columns=["spectrum_id", "source_sha256", "absorbance"],
                               filesystem=s3fs())  # fmt: skip
            break
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2)
    lens = pc.list_value_length(tb["absorbance"]).to_numpy(zero_copy_only=False)
    if not (lens == 882).all():
        raise RuntimeError(f"unexpected array length in {path}")  # never silently skip
    ab = pc.list_flatten(tb["absorbance"]).to_numpy(zero_copy_only=False).reshape(-1, 882)
    m = spectrum_metrics(ab, AXIS, high_ab=qc.high_ab_threshold)
    res = pa.table({"spectrum_id": tb["spectrum_id"], "source_sha256": tb["source_sha256"],
                    **{k: pa.array(v) for k, v in m.items()}})  # fmt: skip
    tmp = out.with_suffix(".tmp")
    pq.write_table(res, tmp)
    tmp.rename(out)  # atomic: a crash never leaves a half-written part
    return res.num_rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=6)
    a = ap.parse_args()
    PARTS.mkdir(parents=True, exist_ok=True)
    files, counts = snapshot_files("spectra", SILVER_VERSION)
    expected = sum(counts)
    qc, done, t0 = QCConfig(), 0, time.time()
    with ThreadPoolExecutor(a.workers) as pool:
        futs = {pool.submit(profile_file, f, qc): f for f in files}
        for i, fut in enumerate(as_completed(futs), 1):
            done += fut.result()
            if i % 25 == 0 or i == len(files):
                el = time.time() - t0
                print(
                    f"{i}/{len(files)} files  {done:,}/{expected:,} spectra  {el:.0f}s", flush=True
                )
    assert done == expected, f"profiled {done} != snapshot {expected}"
    print(f"DONE {done:,} spectra from {len(files)} files in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
