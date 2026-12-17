"""Live verification of the Bronze raw/ protection policy, using DISPOSABLE probe objects only.

    .venv/bin/python scripts/verify_bronze_protection.py

Probes are written under raw/_protection_tests/ (never raw/ftir_samples/). The policy makes them
undeletable, by design; remove them only through the documented break-glass procedure.
Real lab files are only read (HEAD).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from botocore.exceptions import ClientError

from ftir_platform.clients import s3_client
from ftir_platform.integrity import sha256_hex_to_b64

ROOT = Path(__file__).resolve().parents[1]
BUCKET = "qsd-ftir-bronze"
TS = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
PREFIX = f"raw/_protection_tests/{TS}"
spec = importlib.util.spec_from_file_location("mig", ROOT / "scripts/migrate_drive_to_s3.py")
mig = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mig)

s3 = s3_client()
results: list[dict] = []


def code(fn):
    try:
        fn()
        return "OK"
    except ClientError as e:
        return e.response["Error"]["Code"]


def check(name, expected, actual):
    ok = actual == expected
    results.append({"test": name, "expected": expected, "actual": actual, "pass": ok})
    print(f"{'PASS' if ok else 'FAIL'}  {name:<62} expected={expected:<18} actual={actual}")


body = f"FTIR Bronze protection probe {TS} - disposable, not lab data\n".encode()
key = f"{PREFIX}/probe.txt"
sha = hashlib.sha256(body).hexdigest()
put = dict(Bucket=BUCKET, Key=key, ChecksumSHA256=sha256_hex_to_b64(sha))

check(
    "1 new object WITH If-None-Match (ingest)",
    "OK",
    code(lambda: s3.put_object(Body=body, IfNoneMatch="*", **put)),
)
check(
    "2 overwrite WITHOUT If-None-Match",
    "AccessDenied",
    code(lambda: s3.put_object(Body=body, **put)),
)
check(
    "3 overwrite WITH If-None-Match (key exists)",
    "PreconditionFailed",
    code(lambda: s3.put_object(Body=body, IfNoneMatch="*", **put)),
)
vid = s3.head_object(Bucket=BUCKET, Key=key)["VersionId"]
check(
    "4 DeleteObject (would create delete marker)",
    "AccessDenied",
    code(lambda: s3.delete_object(Bucket=BUCKET, Key=key)),
)
check(
    "5 DeleteObjectVersion (permanent purge)",
    "AccessDenied",
    code(lambda: s3.delete_object(Bucket=BUCKET, Key=key, VersionId=vid)),
)
check(
    "6 DeleteObjects batch",
    "AccessDenied",
    (lambda r: r["Errors"][0]["Code"] if r.get("Errors") else "OK")(
        s3.delete_objects(Bucket=BUCKET, Delete={"Objects": [{"Key": key}]})
    ),
)
got = s3.get_object(Bucket=BUCKET, Key=key)["Body"].read()
check("7 GetObject probe bytes intact", "OK", "OK" if got == body else "MISMATCH")

# multipart path used for >5 GiB files (6 MiB disposable payload, 2 parts)
with tempfile.NamedTemporaryFile(delete=False) as tf:
    tf.write(os.urandom(6 * 1024 * 1024))
mp_key, mp_path = f"{PREFIX}/multipart_probe.bin", Path(tf.name)
crc = mig.crc64nvme_b64(mp_path)
mig.PART_SIZE = 5 * 1024 * 1024
check(
    "8 multipart upload completes WITH If-None-Match",
    "True",
    str(mig.multipart_put_if_absent(s3, BUCKET, mp_key, mp_path, crc, {"probe": TS})),
)
h = s3.head_object(Bucket=BUCKET, Key=mp_key, ChecksumMode="ENABLED")
check(
    "9 multipart full-object CRC64NVME stored == local",
    "OK",
    "OK" if h.get("ChecksumCRC64NVME") == crc and h.get("ChecksumType") == "FULL_OBJECT" else "BAD",
)
check(
    "10 multipart repeat on existing key -> refused, aborted",
    "False",
    str(mig.multipart_put_if_absent(s3, BUCKET, mp_key, mp_path, crc, {"probe": TS})),
)
open_mpu = s3.list_multipart_uploads(Bucket=BUCKET, Prefix=PREFIX).get("Uploads", [])
check("11 no dangling multipart uploads", "0", str(len(open_mpu)))
mp_path.unlink()

check(
    "12 PutBucketVersioning (no-op Enabled) blocked",
    "AccessDenied",
    code(
        lambda: s3.put_bucket_versioning(
            Bucket=BUCKET, VersioningConfiguration={"Status": "Enabled"}
        )
    ),
)
check(
    "13 PutLifecycleConfiguration (disabled rule) blocked",
    "AccessDenied",
    code(
        lambda: s3.put_bucket_lifecycle_configuration(
            Bucket=BUCKET,
            LifecycleConfiguration={
                "Rules": [
                    {
                        "ID": "probe",
                        "Status": "Disabled",
                        "Filter": {"Prefix": PREFIX},
                        "Expiration": {"Days": 3650},
                    }
                ]
            },
        )
    ),
)
real = "raw/ftir_samples/261008_RN0706-5_Rep1/RN0706-5_Rep1_reg11/FPA_trans/RN0706-5_Rep1_reg11_0.0"
check(
    "14 HEAD real lab file (read path unaffected)",
    "OK",
    code(lambda: s3.head_object(Bucket=BUCKET, Key=real)),
)
check(
    "15 ListObjectsV2 raw/ (read path unaffected)",
    "OK",
    code(lambda: s3.list_objects_v2(Bucket=BUCKET, Prefix="raw/", MaxKeys=1)),
)

out = ROOT / "reports" / "phase3_bronze_protection_tests.json"
out.write_text(json.dumps({"run": TS, "probe_prefix": PREFIX, "results": results}, indent=2))
print(f"\n{sum(r['pass'] for r in results)}/{len(results)} passed -> {out.relative_to(ROOT)}")
sys.exit(0 if all(r["pass"] for r in results) else 1)
