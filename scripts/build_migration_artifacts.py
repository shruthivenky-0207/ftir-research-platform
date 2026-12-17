"""Build migration audit artifacts from the inventory, transfer report and a live S3 listing.

    python scripts/build_migration_artifacts.py --inventory INV.csv --report REPORT.csv \
        --bucket qsd-ftir-bronze --dest-prefix raw/ftir_samples/source=.../batch=... --out DIR \
        --started 2026-11-16T05:40:00Z

Writes source_inventory.jsonl, destination_inventory.jsonl, migration_manifest.csv,
transfer_errors.csv, verification_report.json, migration_summary.md into --out.
Reads only; never writes to Bronze.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from ftir_platform.clients import s3_client
from ftir_platform.integrity import build_key

OK = {"UPLOADED_VERIFIED", "ALREADY_VERIFIED"}


def read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open() as fh:
        return list(csv.DictReader(fh))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--inventory", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--bucket", required=True)
    ap.add_argument("--dest-prefix", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--started", default="")
    ap.add_argument("--instance-type", default="")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    inv = read_csv(Path(args.inventory))
    rep = {r["drive_file_id"]: r for r in read_csv(Path(args.report))}

    with (out / "source_inventory.jsonl").open("w") as fh:
        for r in inv:
            fh.write(json.dumps(r) + "\n")

    s3 = s3_client()
    dest: dict[str, dict] = {}
    for page in s3.get_paginator("list_objects_v2").paginate(
        Bucket=args.bucket, Prefix=args.dest_prefix.rstrip("/") + "/"
    ):
        for o in page.get("Contents", []):
            dest[o["Key"]] = {
                "key": o["Key"],
                "size_bytes": o["Size"],
                "etag": o["ETag"].strip('"'),
                "etag_note": "not necessarily MD5 (multipart/SSE)",
                "last_modified": o["LastModified"].isoformat(),
                "checksum_algorithm": ",".join(o.get("ChecksumAlgorithm", [])),
            }
    with (out / "destination_inventory.jsonl").open("w") as fh:
        for d in dest.values():
            fh.write(json.dumps(d) + "\n")

    manifest, errors, missing = [], [], []
    for r in inv:
        key = build_key(args.dest_prefix, r["relative_path"].split("/"))
        t = rep.get(r["drive_file_id"], {})
        status = t.get("transfer_status") or "PENDING_NOT_ATTEMPTED"
        d = dest.get(key)
        size_ok = bool(d) and str(d["size_bytes"]) == str(r["size_bytes"])
        row = {
            "drive_file_id": r["drive_file_id"],
            "source_relative_path": r["relative_path"],
            "naming_exception": r.get("naming_exception", ""),
            "source_size_bytes": r["size_bytes"],
            "drive_md5": r["drive_md5"],
            "s3_key": key,
            "s3_present": bool(d),
            "s3_size_bytes": d["size_bytes"] if d else "",
            "size_match": size_ok,
            "source_sha256": t.get("source_sha256", ""),
            "checksum_verification": t.get("checksum_verification", "NOT_RUN"),
            "verification_method": t.get("verification_method", ""),
            "transfer_status": status,
            "error_details": t.get("error_details", ""),
        }
        manifest.append(row)
        if status not in OK:
            errors.append(row)
        if status in OK and not size_ok:
            missing.append(row)

    cols = list(manifest[0]) if manifest else []
    for name, rows in (("migration_manifest.csv", manifest), ("transfer_errors.csv", errors)):
        with (out / name).open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)

    counts = Counter(m["transfer_status"] for m in manifest)
    src_bytes = sum(int(r["size_bytes"] or 0) for r in inv)
    ok_rows = [m for m in manifest if m["transfer_status"] in OK and m["size_match"]]
    ok_bytes = sum(int(m["source_size_bytes"] or 0) for m in ok_rows)
    keys = [m["s3_key"] for m in manifest]
    collisions = len(keys) - len(set(keys))
    # An empty/missing inventory means the source was never enumerated: never COMPLETE.
    verified_all = (
        bool(manifest) and len(ok_rows) == len(manifest) and not missing and collisions == 0
    )
    status = "COMPLETE" if verified_all else ("PARTIAL" if ok_rows else "BLOCKED")
    blocker = "" if inv else "source inventory did not complete (no files enumerated); see run log"
    report = {
        "generated_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "started_utc": args.started,
        "instance_type": args.instance_type,
        "bucket": args.bucket,
        "dest_prefix": args.dest_prefix,
        "source_files": len(inv),
        "source_bytes": src_bytes,
        "verified_files": len(ok_rows),
        "verified_bytes": ok_bytes,
        "status_counts": dict(counts),
        "destination_objects_under_prefix": len(dest),
        "destination_bytes_under_prefix": sum(d["size_bytes"] for d in dest.values()),
        "key_collisions": collisions,
        "verified_but_size_mismatch_or_missing": [m["s3_key"] for m in missing],
        "google_native_files": sum(r["google_native_export_required"] == "True" for r in inv),
        "naming_exceptions": sum(bool(r.get("naming_exception")) for r in inv),
        "final_status": status,
        "blocker": blocker,
    }
    (out / "verification_report.json").write_text(json.dumps(report, indent=2))

    lines = [
        "# Riverbed Sediment Data: Drive -> Bronze migration summary",
        "",
        f"- Final status: **{status}**" + (f" ({blocker})" if blocker else ""),
        f"- Destination: `s3://{args.bucket}/{args.dest_prefix}/`",
        f"- Started: {args.started}  Generated: {report['generated_utc']}",
        f"- Source: {len(inv)} files, {src_bytes:,} bytes",
        f"- Verified in S3: {len(ok_rows)} files, {ok_bytes:,} bytes",
        f"- Key collisions: {collisions}; naming exceptions: {report['naming_exceptions']}",
        "",
        "| transfer_status | files |",
        "|---|---|",
        *[f"| {k} | {v} |" for k, v in sorted(counts.items())],
        "",
        "Resume: re-run the same command; verified objects are skipped (If-None-Match, never"
        " overwrites). Pending/failed rows are listed in transfer_errors.csv.",
    ]
    (out / "migration_summary.md").write_text("\n".join(lines) + "\n")
    print(json.dumps({k: report[k] for k in ("final_status", "status_counts")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
