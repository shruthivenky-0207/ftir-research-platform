"""Copy every file under reports/ to the private bucket s3://qsd-ftir-scripts/reports/.

Idempotent and SHA-256 verified:
- Destination bucket must be versioned with all public access blocked (checked first); SSE-S3.
- Each object is uploaded with x-amz-checksum-sha256 (S3 rejects a corrupted upload); the file's
  SHA-256 is also stored in object metadata. Files whose remote SHA-256 matches are skipped.
- Files over 64 MB use multipart upload with per-part SHA-256 checksums.
- Writes reports/reports_s3_manifest.json (also uploaded): key, size, sha256, status, version id.

Usage: .venv/bin/python scripts/publish_reports_to_s3.py [--dry-run]
"""

from __future__ import annotations

import json
import mimetypes
import sys
from datetime import UTC, datetime
from pathlib import Path

from boto3.s3.transfer import TransferConfig

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from ftir_platform.clients import s3_client  # noqa: E402
from ftir_platform.integrity import hash_stream, sha256_hex_to_b64  # noqa: E402

BUCKET = "qsd-ftir-scripts"
PREFIX = "reports/"
MANIFEST = ROOT / "reports/reports_s3_manifest.json"
SINGLE_PUT_MAX = 64 * 1024 * 1024  # single PUT (with full-object SHA-256 checksum) up to 64 MB


def check_bucket(s3) -> None:
    pab = s3.get_public_access_block(Bucket=BUCKET)["PublicAccessBlockConfiguration"]
    if not all(pab.values()):
        raise SystemExit(f"refusing: public access is not fully blocked on {BUCKET}")
    if s3.get_bucket_versioning(Bucket=BUCKET).get("Status") != "Enabled":
        raise SystemExit(f"refusing: versioning is not enabled on {BUCKET}")


def remote_sha(s3, key: str) -> str | None:
    try:
        return s3.head_object(Bucket=BUCKET, Key=key)["Metadata"].get("sha256")
    except s3.exceptions.ClientError:
        return None


def upload(s3, path: Path, key: str, sha: str, size: int) -> str:
    fallback = "text/markdown" if path.suffix == ".md" else "application/octet-stream"
    ctype = mimetypes.guess_type(path.name)[0] or fallback
    meta = {"sha256": sha, "source": f"lab-work/{path.relative_to(ROOT)}"}
    if size <= SINGLE_PUT_MAX:
        with path.open("rb") as f:
            r = s3.put_object(
                Bucket=BUCKET,
                Key=key,
                Body=f,
                ContentType=ctype,
                Metadata=meta,
                ServerSideEncryption="AES256",
                ChecksumSHA256=sha256_hex_to_b64(sha),
            )
        return r.get("VersionId", "")
    cfg = TransferConfig(multipart_threshold=SINGLE_PUT_MAX, multipart_chunksize=16 * 1024 * 1024)
    s3.upload_file(
        str(path),
        BUCKET,
        key,
        Config=cfg,
        ExtraArgs={
            "ContentType": ctype,
            "Metadata": meta,
            "ServerSideEncryption": "AES256",
            "ChecksumAlgorithm": "SHA256",
        },
    )
    return s3.head_object(Bucket=BUCKET, Key=key).get("VersionId", "")


def main(dry_run: bool) -> int:
    s3 = s3_client()
    check_bucket(s3)
    files = sorted(
        p
        for p in (ROOT / "reports").rglob("*")
        if p.is_file() and p.name != MANIFEST.name and not p.name.startswith(".")
    )
    rows, failures = [], 0
    for p in files:
        rel = p.relative_to(ROOT / "reports").as_posix()
        key = PREFIX + rel
        with p.open("rb") as f:
            sha, _, size = hash_stream(f)
        status, vid = "unchanged", ""
        if remote_sha(s3, key) != sha:
            status = "would upload" if dry_run else "uploaded"
            if not dry_run:
                vid = upload(s3, p, key, sha, size)
                if remote_sha(s3, key) != sha:
                    status, failures = "VERIFY FAILED", failures + 1
        rows.append({"key": key, "bytes": size, "sha256": sha, "status": status, "version_id": vid})
        print(f"{status:>13}  {size:>11,}  s3://{BUCKET}/{key}")
    doc = {
        "generated_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "bucket": BUCKET,
        "prefix": PREFIX,
        "files": len(rows),
        "bytes": sum(r["bytes"] for r in rows),
        "failures": failures,
        "dry_run": dry_run,
        "objects": rows,
    }
    MANIFEST.write_text(json.dumps(doc, indent=1))
    if not dry_run:
        with MANIFEST.open("rb") as f:
            msha, _, msize = hash_stream(f)
        upload(s3, MANIFEST, PREFIX + MANIFEST.name, msha, msize)
    print(f"{len(rows)} files, {doc['bytes']:,} bytes, {failures} verification failures")
    print(f"manifest: {MANIFEST.relative_to(ROOT)}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main("--dry-run" in sys.argv))
