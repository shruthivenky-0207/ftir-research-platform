"""Reconcile Drive inventory vs migration report vs S3 listing vs Databricks volume listing.

    .venv/bin/python scripts/reconcile_phase2.py [--dbx-full]

Read-only. Writes reports/phase2_reconciliation.json. The Databricks listing goes through
the Unity Catalog volume via the Files API, so no compute is started.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ftir_platform.clients import databricks_client, s3_client
from ftir_platform.config import settings

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "raw/ftir_samples/"
VOL = "/Volumes/workspace/ftir_bronze/raw_samples"
OK = {"UPLOADED_VERIFIED", "ALREADY_VERIFIED"}


def s3_listing() -> dict[str, int]:
    out: dict[str, int] = {}
    pag = s3_client().get_paginator("list_objects_v2")
    for page in pag.paginate(Bucket=settings.bronze_bucket, Prefix=PREFIX):
        for o in page.get("Contents", []):
            out[o["Key"][len(PREFIX) :]] = o["Size"]
    return out


def dbx_listing(dirs: list[str]) -> dict[str, int]:
    """List the given volume sub-directories (non-recursive each) in parallel."""
    w = databricks_client()

    def ls(d):
        res = {}
        for e in w.files.list_directory_contents(f"{VOL}/{d}".rstrip("/")):
            if not e.is_directory:
                res[e.path[len(VOL) + 1 :]] = e.file_size
        return res

    out: dict[str, int] = {}
    with ThreadPoolExecutor(16) as pool:
        for r in pool.map(ls, dirs):
            out.update(r)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dbx-full", action="store_true", help="list every directory via Databricks")
    args = ap.parse_args()

    inv = {
        r["relative_path"]: int(r["size_bytes"] or 0)
        for r in csv.DictReader((ROOT / "reports/google_drive_inventory.csv").open())
    }
    rep = {
        r["source_relative_path"]: r
        for r in csv.DictReader((ROOT / "reports/s3_migration_report.csv").open())
    }
    s3 = s3_listing()

    verified = {
        p
        for p, r in rep.items()
        if r["transfer_status"] in OK and r["checksum_verification"] == "PASS"
    }
    status_counts: dict[str, int] = {}
    for r in rep.values():
        status_counts[r["transfer_status"]] = status_counts.get(r["transfer_status"], 0) + 1
    full_rehash = sum("full_byte_rehash" in r["verification_method"] for r in rep.values())

    dirs = sorted({p.rsplit("/", 1)[0] if "/" in p else "" for p in verified})
    if not args.dbx_full:  # sample: every 10th directory
        dirs = dirs[::10]
    dbx = dbx_listing(dirs)
    dbx_expected = {p for p in verified if (p.rsplit("/", 1)[0] if "/" in p else "") in set(dirs)}

    result = {
        "inventory_files": len(inv),
        "inventory_bytes": sum(inv.values()),
        "report_rows": len(rep),
        "status_counts": status_counts,
        "verified_files": len(verified),
        "verified_bytes": sum(inv[p] for p in verified),
        "full_byte_rehash_files": full_rehash,
        "not_yet_migrated": len(set(inv) - verified),
        "s3_objects_under_prefix": len(s3),
        "s3_bytes_under_prefix": sum(s3.values()),
        "verified_missing_in_s3": sorted(verified - set(s3))[:20],
        "verified_size_mismatch_s3": sorted(p for p in verified if p in s3 and s3[p] != inv[p])[
            :20
        ],
        "s3_objects_not_in_inventory": sorted(set(s3) - set(inv))[:20],
        "dbx_dirs_listed": len(dirs),
        "dbx_dirs_scope": "all" if args.dbx_full else "every 10th directory (sample)",
        "dbx_files_expected_in_listed_dirs": len(dbx_expected),
        "dbx_files_visible": len(dbx),
        "dbx_expected_but_missing": sorted(dbx_expected - set(dbx))[:20],
        "dbx_size_mismatch": sorted(p for p in dbx_expected if p in dbx and dbx[p] != inv[p])[:20],
    }
    (ROOT / "reports/phase2_reconciliation.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))
    clean = not (
        result["verified_missing_in_s3"]
        or result["verified_size_mismatch_s3"]
        or result["dbx_expected_but_missing"]
        or result["dbx_size_mismatch"]
    )
    return 0 if clean else 1


if __name__ == "__main__":
    sys.exit(main())
