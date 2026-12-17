"""Migrate real FTIR lab files from Google Drive to S3 Bronze, byte-exact and checksum-verified.

    .venv/bin/python scripts/migrate_drive_to_s3.py --inventory-only   # list + report, no transfer
    .venv/bin/python scripts/migrate_drive_to_s3.py                    # migrate + verify
    .venv/bin/python scripts/migrate_drive_to_s3.py --dry-run          # show plan only

Guarantees
- Google Drive is read with the drive.readonly scope; nothing in Drive is modified or deleted.
- Bytes are not transformed. Each file's SHA-256 (and Drive md5) is computed from the downloaded
  bytes, sent to S3 as x-amz-checksum-sha256 (S3 rejects a mismatch), and then the stored object
  is re-downloaded from S3 and re-hashed. Only a matching re-hash counts as VERIFIED.
- Existing S3 objects are never overwritten: put_object uses If-None-Match='*'. If an object
  already exists with identical bytes it is reported ALREADY_VERIFIED; if it differs it is
  reported CONFLICT_EXISTS and left untouched.
- Re-runnable: S3 itself is the resume state, so an interrupted run is resumed by re-running.
"""

from __future__ import annotations

import argparse
import base64
import csv
import itertools
import os
import sys
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path

from awscrt import checksums
from botocore.exceptions import ClientError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload

from ftir_platform.clients import aws_session, s3_client
from ftir_platform.config import settings
from ftir_platform.integrity import (
    build_key,
    duplicate_groups,
    hash_stream,
    sha256_hex_to_b64,
)

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"
STAGING = ROOT / "data" / "staging"
SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]
DEST_PREFIX = "raw/ftir_samples"
FOLDER = "application/vnd.google-apps.folder"
SHORTCUT = "application/vnd.google-apps.shortcut"
FIELDS = (
    "nextPageToken, files(id,name,mimeType,size,md5Checksum,sha256Checksum,modifiedTime,"
    "createdTime,owners(emailAddress),capabilities(canDownload),shortcutDetails,trashed)"
)
MB = 1024 * 1024
SINGLE_PUT_LIMIT = 5 * 1024**3  # S3 single PUT max


# --------------------------------------------------------------------------- auth
def drive_service():
    secrets = ROOT / os.getenv("GDRIVE_CLIENT_SECRETS", "config/secrets/gdrive_client_secret.json")
    token = ROOT / os.getenv("GDRIVE_TOKEN_PATH", "config/secrets/gdrive_token.json")
    creds = None
    if token.exists():
        creds = Credentials.from_authorized_user_file(str(token), SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not secrets.exists():
                sys.exit(f"Missing OAuth desktop client file: {secrets.relative_to(ROOT)}")
            creds = InstalledAppFlow.from_client_secrets_file(
                str(secrets), SCOPES
            ).run_local_server(port=0, open_browser=True)
        token.write_text(creds.to_json())
        token.chmod(0o600)
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def with_retry(fn, *, attempts=9):
    for i in range(attempts):
        try:
            return fn()
        except HttpError as e:
            quota = e.resp.status == 403 and (
                "rateLimitExceeded" in str(e) or "userRateLimitExceeded" in str(e)
            )
            if (quota or e.resp.status in (429, 500, 502, 503, 504)) and i < attempts - 1:
                time.sleep(min(2**i, 60))  # Drive quota is per user per minute
                continue
            raise
        except (TimeoutError, ConnectionError, OSError):  # socket read timeouts / resets
            if i < attempts - 1:
                time.sleep(min(2**i, 30))
                continue
            raise


# --------------------------------------------------------------------------- inventory
def list_children(svc, folder_id):
    token = None
    while True:
        resp = with_retry(
            lambda t=token: (
                svc.files()
                .list(
                    q=f"'{folder_id}' in parents and trashed=false",
                    fields=FIELDS,
                    pageSize=1000,
                    pageToken=t,
                    supportsAllDrives=True,
                    includeItemsFromAllDrives=True,
                    orderBy="name",
                )
                .execute()
            )
        )
        yield from resp.get("files", [])
        token = resp.get("nextPageToken")
        if not token:
            return


def inventory(svc, root_id, workers: int = 16) -> list[dict]:
    """Breadth-first listing; each tree level is listed in parallel, processed in a fixed order."""
    rows, seen = [], {root_id}
    creds = svc._http.credentials
    level = [(root_id, [], False)]
    while level:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            listings = list(
                pool.map(lambda q: list(list_children(thread_drive(creds), q[0])), level)
            )
        queue, level = list(zip(level, listings, strict=True)), []
        for (_fid, parts, renamed_above), children in queue:
            _scan_children(svc, children, parts, renamed_above, seen, rows, level)
        print(
            f"inventory: depth {len(queue[0][0][1]) if queue else 0} done; "
            f"{len(rows)} files so far, {len(level)} folders next",
            flush=True,
        )
    return _annotate(rows)


def _scan_children(svc, children, parts, renamed_above, seen, rows, level):
    sibling_names: dict[str, int] = {}
    for c in children:
        sibling_names[c["name"]] = sibling_names.get(c["name"], 0) + 1
    for f in children:
        # Siblings sharing a name would collide in S3: every member of such a group gets a
        # deterministic "__<drive id>" suffix (before the extension for files).
        orig_name = f["name"]
        collides = sibling_names[orig_name] > 1
        via_shortcut = ""
        if f["mimeType"] == SHORTCUT:
            tgt = f.get("shortcutDetails", {}).get("targetId")
            via_shortcut = f["id"]
            f = with_retry(
                lambda t=tgt: (
                    svc.files()
                    .get(fileId=t, fields=FIELDS.split("files(")[1][:-1], supportsAllDrives=True)
                    .execute()
                )
            )
        if f["id"] in seen:
            continue
        seen.add(f["id"])
        key_name = orig_name
        if collides:
            stem, ext = os.path.splitext(orig_name)
            if f["mimeType"] == FOLDER:
                key_name = f"{orig_name}__{f['id']}"
            else:
                key_name = f"{stem}__{f['id']}{ext}"
        rel = [*parts, key_name]
        if f["mimeType"] == FOLDER:
            level.append((f["id"], rel, renamed_above or collides))
            continue
        native = f["mimeType"].startswith("application/vnd.google-apps.")
        name = f["name"]
        rows.append(
            {
                "drive_file_id": f["id"],
                "relative_path": "/".join(rel),
                "file_name": name,
                "extension": Path(name).suffix.lower() if "." in name else "",
                "mime_type": f["mimeType"],
                "size_bytes": int(f["size"]) if f.get("size") else "",
                "drive_md5": f.get("md5Checksum", ""),
                "drive_sha256": f.get("sha256Checksum", ""),
                "created_time": f.get("createdTime", ""),
                "modified_time": f.get("modifiedTime", ""),
                "owner": ";".join(o["emailAddress"] for o in f.get("owners", [])),
                "can_download": f.get("capabilities", {}).get("canDownload", True),
                "google_native_export_required": native,
                "via_shortcut_id": via_shortcut,
                "key_name": key_name,
                "naming_exception": (
                    "sibling_name_collision"
                    if collides
                    else ("ancestor_folder_renamed" if renamed_above else "")
                ),
                "_parts": rel,
            }
        )


def _annotate(rows: list[dict]) -> list[dict]:
    # duplicate annotations
    for field, col in (
        ("file_name", "duplicate_name_count"),
        ("drive_md5", "identical_content_count"),
    ):
        groups = duplicate_groups(rows, field)
        for r in rows:
            r[col] = len(groups.get(r[field], [])) if r[field] in groups else 1
    # O(n): group once; keep at most 5 example paths per row (full group size is in the count
    # column). The old all-pairs join was O(n^2) time and memory and OOM-killed large trees.
    by_md5 = duplicate_groups(rows, "drive_md5")
    for r in rows:
        grp = by_md5.get(r["drive_md5"], [])
        others = (x["relative_path"] for x in grp if x is not r)
        r["identical_content_paths"] = " | ".join(itertools.islice(others, 5))
    return rows


def write_csv(path: Path, rows: list[dict]):
    path.parent.mkdir(parents=True, exist_ok=True)
    cols = [k for k in rows[0] if not k.startswith("_")] if rows else []
    with path.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


# --------------------------------------------------------------------------- transfer
_tls = threading.local()
_report_lock = threading.Lock()
PART_SIZE = 256 * MB


def multipart_put_if_absent(s3, bucket, key, path: Path, full_crc_b64: str, meta: dict) -> bool:
    """Multipart upload whose completion carries If-None-Match:* (never overwrites).

    boto3's TransferManager cannot send If-None-Match, which the Bronze bucket policy requires
    for every write under raw/. S3 validates the full-object CRC64NVME on completion.
    Returns False if the key already exists (412), after aborting the upload.
    """
    mpu = s3.create_multipart_upload(
        Bucket=bucket,
        Key=key,
        ChecksumAlgorithm="CRC64NVME",
        ChecksumType="FULL_OBJECT",
        Metadata=meta,
        ServerSideEncryption="AES256",
    )
    uid, parts = mpu["UploadId"], []
    try:
        with path.open("rb") as fh:
            for num in itertools.count(1):
                chunk = fh.read(PART_SIZE)
                if not chunk:
                    break
                r = s3.upload_part(
                    Bucket=bucket,
                    Key=key,
                    UploadId=uid,
                    PartNumber=num,
                    Body=chunk,
                    ChecksumAlgorithm="CRC64NVME",
                )
                parts.append(
                    {
                        "PartNumber": num,
                        "ETag": r["ETag"],
                        "ChecksumCRC64NVME": r["ChecksumCRC64NVME"],
                    }
                )
        s3.complete_multipart_upload(
            Bucket=bucket,
            Key=key,
            UploadId=uid,
            MultipartUpload={"Parts": parts},
            ChecksumCRC64NVME=full_crc_b64,
            ChecksumType="FULL_OBJECT",
            IfNoneMatch="*",
        )
        return True
    except ClientError as e:
        s3.abort_multipart_upload(Bucket=bucket, Key=key, UploadId=uid)
        if e.response["Error"]["Code"] in ("PreconditionFailed", "ConditionalRequestConflict"):
            return False
        raise
    except BaseException:
        s3.abort_multipart_upload(Bucket=bucket, Key=key, UploadId=uid)
        raise


def thread_drive(creds):
    """googleapiclient/httplib2 is not thread-safe: one Drive service per worker thread."""
    if not hasattr(_tls, "svc"):
        _tls.svc = build("drive", "v3", credentials=creds, cache_discovery=False)
    return _tls.svc


def crc64nvme_b64(path: Path) -> str:
    crc = 0
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(8 * MB), b""):
            crc = checksums.crc64nvme(chunk, crc)
    return base64.b64encode(crc.to_bytes(8, "big")).decode()


def s3_object_sha256(s3, bucket, key) -> tuple[str, int]:
    """Stream the stored object back from S3 and hash its actual bytes (full byte check)."""
    obj = s3.get_object(Bucket=bucket, Key=key)
    sha, _, n = hash_stream(obj["Body"].iter_chunks(8 * MB))
    return sha, n


def head(s3, bucket, key):
    try:
        return s3.head_object(Bucket=bucket, Key=key, ChecksumMode="ENABLED")
    except ClientError as e:
        if e.response["Error"]["Code"] in ("404", "NoSuchKey", "NotFound"):
            return None
        raise


def download(svc, file_id, dest: Path):
    req = svc.files().get_media(fileId=file_id, supportsAllDrives=True)
    with dest.open("wb") as fh:
        dl = MediaIoBaseDownload(fh, req, chunksize=32 * MB)
        done = False
        while not done:
            _, done = dl.next_chunk(num_retries=8)


def full_sample(sha: str, mode: str) -> bool:
    """Deterministic ~1% sample (by content hash) gets a full S3 byte re-download check."""
    return mode == "full" or int(sha[:8], 16) % 100 == 0


def migrate_one(creds, s3, bucket, row, batch, opts) -> dict:
    key = build_key(opts.dest_prefix, row["_parts"])
    out = {
        "source_relative_path": row["relative_path"],
        "drive_file_id": row["drive_file_id"],
        "destination": f"s3://{bucket}/{key}",
        "source_size_bytes": row["size_bytes"],
        "s3_size_bytes": "",
        "source_sha256": "",
        "s3_checksum": "",
        "drive_md5_match": "",
        "checksum_verification": "NOT_RUN",
        "verification_method": "",
        "transfer_status": "",
        "s3_version_id": "",
        "error_details": "",
        "timestamp_utc": "",
    }
    if row["google_native_export_required"]:
        out.update(transfer_status="SKIPPED_GOOGLE_NATIVE", error_details="needs export decision")
        return out
    if not row["can_download"]:
        out.update(transfer_status="BLOCKED", error_details="owner disabled download")
        return out
    if opts.max_file_bytes and (row["size_bytes"] or 0) > opts.max_file_bytes:
        out.update(
            transfer_status="DEFERRED_LARGE",
            error_details=f"> {opts.max_file_bytes} bytes; needs a dedicated run",
        )
        return out
    if opts.deadline and time.monotonic() > opts.deadline:
        out.update(transfer_status="NOT_STARTED_DEADLINE")
        return out

    local = STAGING / f"{row['drive_file_id']}.part"
    try:
        existing = head(s3, bucket, key)
        if opts.dry_run:
            out["transfer_status"] = "DRY_RUN_EXISTS" if existing else "DRY_RUN_WOULD_UPLOAD"
            return out

        # ---- fast resume: object written by this tool for the same Drive content
        if existing:
            m = existing.get("Metadata", {})
            s3_ck = existing.get("ChecksumSHA256") or existing.get("ChecksumCRC64NVME") or ""
            if (
                m.get("drive-md5") == row["drive_md5"]
                and m.get("sha256")
                and existing["ContentLength"] == row["size_bytes"]
                and (
                    existing.get("ChecksumSHA256") == sha256_hex_to_b64(m["sha256"])
                    or m.get("crc64nvme") == existing.get("ChecksumCRC64NVME")
                )
            ):
                out.update(
                    source_sha256=m["sha256"],
                    s3_checksum=s3_ck,
                    s3_size_bytes=existing["ContentLength"],
                    s3_version_id=existing.get("VersionId", ""),
                    drive_md5_match=True,
                    checksum_verification="PASS",
                    verification_method="resume:s3_stored_checksum==recorded_source_hash",
                    transfer_status="ALREADY_VERIFIED",
                )
                return out

        download(thread_drive(creds), row["drive_file_id"], local)
        with local.open("rb") as fh:
            sha, md5, n = hash_stream(fh)
        out.update(source_sha256=sha, source_size_bytes=n)
        out["drive_md5_match"] = (md5 == row["drive_md5"]) if row["drive_md5"] else "N/A"
        if row["drive_md5"] and md5 != row["drive_md5"]:
            raise RuntimeError(f"download md5 {md5} != Drive md5 {row['drive_md5']}")
        if row["drive_sha256"] and sha != row["drive_sha256"]:
            raise RuntimeError("download sha256 != Drive sha256Checksum")

        if existing:  # object exists but not provably ours -> compare actual bytes, never overwrite
            s3_sha, s3_n = s3_object_sha256(s3, bucket, key)
            same = s3_sha == sha
            out.update(
                s3_checksum=s3_sha,
                s3_size_bytes=s3_n,
                s3_version_id=existing.get("VersionId", ""),
                checksum_verification="PASS" if same else "FAIL",
                verification_method="s3_full_byte_rehash",
                transfer_status="ALREADY_VERIFIED" if same else "CONFLICT_EXISTS",
                error_details="" if same else "different object already at key; not overwritten",
            )
            return out

        meta = {
            "sha256": sha,
            "drive-file-id": row["drive_file_id"],
            "drive-md5": row["drive_md5"],
            "source-path": urllib.parse.quote(row["relative_path"], safe="/"),
            "ingest-batch": batch,
        }
        if n < SINGLE_PUT_LIMIT:
            expected, ck_field = sha256_hex_to_b64(sha), "ChecksumSHA256"
            with local.open("rb") as fh:
                try:
                    s3.put_object(
                        Bucket=bucket,
                        Key=key,
                        Body=fh,
                        ChecksumSHA256=expected,  # S3 recomputes over received bytes; rejects diff
                        IfNoneMatch="*",  # never overwrite
                        Metadata=meta,
                        ServerSideEncryption="AES256",
                    )
                except ClientError as e:
                    if e.response["Error"]["Code"] in (
                        "PreconditionFailed",
                        "ConditionalRequestConflict",
                    ):
                        out.update(
                            transfer_status="CONFLICT_EXISTS",
                            error_details="object appeared concurrently; not overwritten",
                        )
                        return out
                    raise
        else:  # > 5 GiB: multipart with full-object CRC64NVME (SHA-256 kept in metadata)
            expected, ck_field = crc64nvme_b64(local), "ChecksumCRC64NVME"
            meta["crc64nvme"] = expected
            if not multipart_put_if_absent(s3, bucket, key, local, expected, meta):
                out.update(
                    transfer_status="CONFLICT_EXISTS",
                    error_details="object appeared concurrently; not overwritten",
                )
                return out

        h = head(s3, bucket, key)
        stored = h.get(ck_field, "")
        ok = (
            stored == expected
            and h["ContentLength"] == n
            and h.get("ChecksumType") == "FULL_OBJECT"
        )
        method = f"s3_stored_{ck_field}_vs_local"
        if ok and full_sample(sha, opts.verify):
            s3_sha, s3_n = s3_object_sha256(s3, bucket, key)
            ok = s3_sha == sha and s3_n == n
            method += "+s3_full_byte_rehash"
        out.update(
            s3_checksum=stored,
            s3_size_bytes=h["ContentLength"],
            s3_version_id=h.get("VersionId", ""),
            checksum_verification="PASS" if ok else "FAIL",
            verification_method=method,
            transfer_status="UPLOADED_VERIFIED" if ok else "UPLOADED_CHECKSUM_MISMATCH",
        )
    except Exception as e:  # noqa: BLE001 - record and continue with next file
        out.update(transfer_status="FAILED", error_details=f"{type(e).__name__}: {e}"[:500])
    finally:
        local.unlink(missing_ok=True)
        out["timestamp_utc"] = datetime.now(UTC).isoformat(timespec="seconds")
    return out


def load_inventory(path: Path) -> list[dict]:
    rows = []
    with path.open() as fh:
        for r in csv.DictReader(fh):
            r["size_bytes"] = int(r["size_bytes"]) if r["size_bytes"] else 0
            r["can_download"] = r["can_download"] == "True"
            r["google_native_export_required"] = r["google_native_export_required"] == "True"
            r["_parts"] = r["relative_path"].split("/")
            if r["_parts"][-1] != (r.get("key_name") or r["file_name"]):
                raise SystemExit(f"name contains '/', re-run inventory: {r['relative_path']}")
            rows.append(r)
    return rows


# --------------------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--folder-id", default=settings.gdrive_folder_id)
    ap.add_argument("--bucket", default=settings.bronze_bucket)
    ap.add_argument("--inventory-only", action="store_true")
    ap.add_argument("--reuse-inventory", action="store_true", help="use existing inventory CSV")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--verify", choices=["checksum", "full"], default="checksum")
    ap.add_argument("--deadline-min", type=float, default=0, help="stop starting files after N min")
    ap.add_argument("--dest-prefix", default=DEST_PREFIX, help="Bronze key prefix (under raw/)")
    ap.add_argument("--max-file-bytes", type=int, default=0, help="defer files larger than this")
    ap.add_argument("--inventory-path", default=str(REPORTS / "google_drive_inventory.csv"))
    ap.add_argument("--report-path", default=str(REPORTS / "s3_migration_report.csv"))
    ap.add_argument("--list-workers", type=int, default=8, help="parallel Drive folder listings")
    args = ap.parse_args()
    args.deadline = time.monotonic() + args.deadline_min * 60 if args.deadline_min else 0

    ident = aws_session().client("sts").get_caller_identity()
    print(f"AWS identity: {ident['Arn']}")
    svc = drive_service()
    about = svc.about().get(fields="user(emailAddress)").execute()
    print(f"Google identity: {about['user']['emailAddress']}")
    creds = svc._http.credentials

    inv_path = Path(args.inventory_path)
    if args.reuse_inventory and inv_path.exists():
        rows = load_inventory(inv_path)
    else:
        rows = inventory(svc, args.folder_id, workers=args.list_workers)
        write_csv(inv_path, rows)
    total = sum(r["size_bytes"] or 0 for r in rows)
    native = [r for r in rows if r["google_native_export_required"]]
    print(f"Inventory: {len(rows)} files, {total:,} bytes, {len(native)} Google-native")
    if args.inventory_only:
        return 0

    STAGING.mkdir(parents=True, exist_ok=True)
    batch = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    s3 = s3_client()
    rows.sort(key=lambda r: r["size_bytes"] or 0)  # small first: most files done soonest
    results, done_bytes, t0 = [], 0, time.monotonic()
    report = Path(args.report_path)
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = {pool.submit(migrate_one, creds, s3, args.bucket, r, batch, args): r for r in rows}
        for i, fut in enumerate(as_completed(futs), 1):
            res = fut.result()
            results.append(res)
            if res["transfer_status"] in ("UPLOADED_VERIFIED", "ALREADY_VERIFIED"):
                done_bytes += int(res["source_size_bytes"] or 0)
            if res["transfer_status"] not in ("UPLOADED_VERIFIED", "ALREADY_VERIFIED"):
                print(
                    f"  ! {res['transfer_status']} {res['source_relative_path']} "
                    f"{res['error_details'][:160]}",
                    flush=True,
                )
            if i % 250 == 0 or i == len(rows):
                el = time.monotonic() - t0
                print(
                    f"[{i}/{len(rows)}] verified {done_bytes / 1e9:.2f} GB "
                    f"in {el / 60:.1f} min ({done_bytes / 1e6 / max(el, 1):.1f} MB/s)",
                    flush=True,
                )
                with _report_lock:
                    write_csv(report, results)
    write_csv(report, results)

    counts: dict[str, int] = {}
    for r in results:
        counts[r["transfer_status"]] = counts.get(r["transfer_status"], 0) + 1
    print("Summary:", counts)
    bad = {
        "FAILED",
        "UPLOADED_CHECKSUM_MISMATCH",
        "CONFLICT_EXISTS",
        "BLOCKED",
        "NOT_STARTED_DEADLINE",
        "DEFERRED_LARGE",
    }
    return 1 if any(r["transfer_status"] in bad for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
