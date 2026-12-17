---
name: data-quality-and-validation
description: Data integrity and validation for the FTIR pipeline - SHA-256 checksums, source-to-S3 integrity verification, schema validation, duplicate detection, pytest pipeline testing, and audit/reconciliation reports. Use whenever data moves between systems or layers, or when writing tests or reports.
---

# Data Quality & Validation

## Integrity chain (every transfer)
1. Source checksum (Drive `md5Checksum`) -> verify after download.
2. Compute **SHA-256** locally in streaming 8 MB chunks (`hashlib.sha256`). This is the canonical file identity.
3. Upload with `ChecksumAlgorithm='SHA256'`. S3 validates server-side. Store hex sha256 in `x-amz-meta-sha256`.
4. Post-upload: `head_object(ChecksumMode='ENABLED')`, then compare size and checksum. Record the `VersionId`.
5. Reconcile: source count/bytes == manifest == S3 listing. Any mismatch fails the batch.

## Duplicates
- Exact: same sha256 means a duplicate. Keep one Bronze object and record all source paths pointing to it, or keep both and flag them. Ask the user which.
- Name collisions with different content: keep both. Never overwrite.
- Near-duplicate spectra (Silver): correlation > 0.999 on a shared grid, flagged and not removed.

## Schema validation
- Manifest rows: validate required fields and types with a small dataclass or pydantic-style check. pydantic is only added if approved.
- Silver spectra: enforce the column contract from `ftir-scientific-data`. Quarantine failures with the reason code.

## Testing (pytest)
- `tests/` runs offline unit tests by default. Live tests carry `@pytest.mark.cloud`, so `pytest -m "not cloud"` is safe for CI.
- Test checksum functions against known vectors, plus manifest round-trip, key-building and idempotency (a re-run uploads 0).
- Lint with `ruff check . && ruff format --check .`.

## Audit reports (`reports/`)
Markdown plus machine-readable CSV/JSONL. Include the batch id, UTC timestamps, operator identity (from STS / Databricks `me`), counts and bytes per status, failures with reasons, the checksum verification summary, tool versions and git SHA. Reports must not contain credentials or tokens.
