"""Verify the Databricks Unity Catalog access model through the Files API (no compute).

    .venv/bin/python scripts/verify_access_model.py

- Bronze volume: read a real tile and compare its SHA-256 with the Phase 2 report (read-only).
- Bronze volume: write and delete probes target NON-EXISTENT paths only and must be refused.
- Silver staging volume: write, read, compare and delete a disposable file.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from ftir_platform.clients import databricks_client

ROOT = Path(__file__).resolve().parents[1]
BRONZE = "/Volumes/workspace/ftir_bronze/raw_samples"
STAGING = "/Volumes/workspace/ftir_silver/staging"
REL = "261008_RN0706-5_Rep1/RN0706-5_Rep1_reg11/FPA_trans/RN0706-5_Rep1_reg11_0.0"
TS = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
w = databricks_client()
results = []


def outcome(fn):
    try:
        fn()
        return "OK"
    except Exception as e:  # noqa: BLE001
        return type(e).__name__


def check(name, expected, actual, detail=""):
    ok = actual == expected if not isinstance(expected, tuple) else actual in expected
    results.append(
        {"test": name, "expected": str(expected), "actual": actual, "pass": ok, "detail": detail}
    )
    print(f"{'PASS' if ok else 'FAIL'}  {name:<58} expected={expected} actual={actual} {detail}")


src_sha = next(
    r["source_sha256"]
    for r in csv.DictReader((ROOT / "reports/s3_migration_report.csv").open())
    if r["source_relative_path"] == REL
)
data = w.files.download(f"{BRONZE}/{REL}").contents.read()
got = hashlib.sha256(data).hexdigest()
check(
    "A1 Bronze read real tile via UC volume",
    "OK",
    "OK" if got == src_sha else "MISMATCH",
    f"{len(data)} B",
)

denied = ("PermissionDenied", "BadRequest", "Forbidden", "DatabricksError", "InvalidParameterValue")
probe = f"{BRONZE}/_nonexistent_access_probe_{TS}.txt"
check(
    "A2 Bronze WRITE probe (new, non-existent path) refused",
    denied,
    outcome(lambda: w.files.upload(probe, io.BytesIO(b"probe"), overwrite=False)),
)
check(
    "A3 Bronze DELETE probe (non-existent path) refused",
    denied + ("NotFound",),
    outcome(lambda: w.files.delete(probe)),
)
check(
    "A4 Bronze probe did not get created", "NotFound", outcome(lambda: w.files.get_metadata(probe))
)

body = f"silver access test {TS}\n".encode()
test = f"{STAGING}/_access_test/{TS}.txt"
check("B1 Silver staging WRITE", "OK", outcome(lambda: w.files.upload(test, io.BytesIO(body))))
back = w.files.download(test).contents.read()
check("B2 Silver staging READ back == written", "OK", "OK" if back == body else "MISMATCH")
check("B3 Silver staging DELETE (cleanup)", "OK", outcome(lambda: w.files.delete(test)))
check("B4 Silver test file gone", "NotFound", outcome(lambda: w.files.get_metadata(test)))

again = hashlib.sha256(w.files.download(f"{BRONZE}/{REL}").contents.read()).hexdigest()
check("C1 Bronze tile unchanged after tests", "OK", "OK" if again == src_sha else "CHANGED")

out = ROOT / "reports/phase3_access_model_tests.json"
out.write_text(json.dumps({"run": TS, "results": results}, indent=2))
print(f"\n{sum(r['pass'] for r in results)}/{len(results)} passed -> {out.relative_to(ROOT)}")
sys.exit(0 if all(r["pass"] for r in results) else 1)
