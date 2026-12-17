"""Read-only local access to the Silver Delta tables in S3 (no Databricks compute).

Credentials: short-lived STS credentials from the `aws login` session, kept in memory only.
Table locations are the Unity Catalog managed-storage paths discovered from DESCRIBE DETAIL
(2026-11-10). If UC ever relocates a table, update SILVER_TABLES.
"""

from __future__ import annotations

from deltalake import DeltaTable

from .clients import aws_session

_ROOT = (
    "s3://qsd-ftir-silver/delta/__unitystorage/schemas/61f1643f-6bea-4207-b7c2-d5f929e75a2d/tables"
)
SILVER_TABLES = {
    "spectra": f"{_ROOT}/5271447c-552a-43ac-a5b5-799e4c8c8514",
    "opus_tiles": f"{_ROOT}/b974f927-0fc2-4d6f-83fe-958b9f505a8d",
    "quarantine": f"{_ROOT}/28be02f1-fd1e-4a6b-974b-d263b2ffdead",
    "ingest_runs": f"{_ROOT}/a34189bc-432a-4e8e-9af3-c6f396acd9c5",
}


def _storage_options() -> dict:
    """Fresh STS credentials each call (aws login credentials rotate ~every 15 min)."""
    c = aws_session().get_credentials().get_frozen_credentials()
    opts = {"AWS_ACCESS_KEY_ID": c.access_key, "AWS_SECRET_ACCESS_KEY": c.secret_key,
            "AWS_REGION": "us-east-1"}  # fmt: skip
    if c.token:
        opts["AWS_SESSION_TOKEN"] = c.token
    return opts


def silver_table(name: str, version: int | None = None) -> DeltaTable:
    """Open a Silver table read-only. Pin `version` for reproducible reads."""
    return DeltaTable(SILVER_TABLES[name], version=version, storage_options=_storage_options())


def snapshot_dataset(name: str, version: int):
    """Exact read of a pinned Silver snapshot via its active Parquet files.

    deltalake's Arrow reader refuses tables that *declare* deletion vectors. Silver only ever
    inserts (MERGE ... WHEN NOT MATCHED INSERT), so no file carries a DV. That is asserted here:
    if a DV ever appears this raises instead of returning a wrong snapshot.
    Returns (pyarrow.dataset.Dataset, expected_row_count).
    """
    import pyarrow as pa
    import pyarrow.dataset as ds
    from pyarrow import fs

    t = silver_table(name, version)
    adds = t.get_add_actions(flatten=True)
    adds = adds if isinstance(adds, pa.Table) else pa.table(adds)
    dv_cols = [c for c in adds.column_names if "deletion" in c.lower()]
    if any(adds.num_rows - adds[c].null_count for c in dv_cols):
        raise RuntimeError(f"{name} v{version} has deletion vectors; use a DV-aware reader")
    expected = sum(x for x in adds["num_records"].to_pylist() if x is not None)
    root = SILVER_TABLES[name].removeprefix("s3://")
    o = _storage_options()
    s3 = fs.S3FileSystem(access_key=o["AWS_ACCESS_KEY_ID"], secret_key=o["AWS_SECRET_ACCESS_KEY"],
                         session_token=o.get("AWS_SESSION_TOKEN"), region="us-east-1")  # fmt: skip
    files = [f"{root}/{p}" for p in adds["path"].to_pylist()]
    return ds.dataset(files, format="parquet", filesystem=s3), expected


def snapshot_files(name: str, version: int) -> tuple[list[str], list[int]]:
    """Active Parquet file paths (bucket/key) and their record counts for a pinned snapshot."""
    import pyarrow as pa

    t = silver_table(name, version)
    adds = t.get_add_actions(flatten=True)
    adds = adds if isinstance(adds, pa.Table) else pa.table(adds)
    if any(
        adds.num_rows - adds[c].null_count for c in adds.column_names if "deletion" in c.lower()
    ):
        raise RuntimeError(f"{name} v{version} has deletion vectors; use a DV-aware reader")
    root = SILVER_TABLES[name].removeprefix("s3://")
    return [f"{root}/{p}" for p in adds["path"].to_pylist()], adds["num_records"].to_pylist()


def s3fs():
    """pyarrow S3 filesystem with freshly minted credentials (recreate on expiry)."""
    from pyarrow import fs

    o = _storage_options()
    return fs.S3FileSystem(access_key=o["AWS_ACCESS_KEY_ID"], secret_key=o["AWS_SECRET_ACCESS_KEY"],
                           session_token=o.get("AWS_SESSION_TOKEN"), region="us-east-1")  # fmt: skip
