# lab-work: FTIR Microplastics Research Platform

Texas A&M FTIR microplastics data platform. Real lab files move from Google Drive to an AWS S3 medallion lake (Bronze/Silver/Gold) and are processed in Databricks (Unity Catalog + Delta).

See [CLAUDE.md](CLAUDE.md) for architecture, conventions and security rules, and `reports/` for phase reports.

## Setup
```bash
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt -e .
cp .env.example .env                      # names only, no secrets
aws login --profile ftir-research         # short-term AWS credentials
databricks auth login --host https://dbc-cf3e3b85-f118.cloud.databricks.com --profile HOUSE_OF_MINDS_FREE
.venv/bin/python scripts/verify_auth.py
```
Google Drive needs a Desktop OAuth client JSON at `config/secrets/gdrive_client_secret.json` (git-ignored). The first run opens a browser for read-only consent.

## Drive → S3 Bronze migration
```bash
.venv/bin/python scripts/migrate_drive_to_s3.py --inventory-only            # reports/google_drive_inventory.csv
.venv/bin/python scripts/migrate_drive_to_s3.py --reuse-inventory           # migrate + verify (resumable)
.venv/bin/python scripts/migrate_drive_to_s3.py --reuse-inventory --verify full   # re-download every object and hash it
```
- Destination: `s3://qsd-ftir-bronze/raw/ftir_samples/<original Drive path>`
- Bytes are unmodified. SHA-256 is computed from the downloaded bytes and the Drive md5 is checked.
- Files under 5 GiB use a single PUT with `x-amz-checksum-sha256`; S3 rejects any mismatch. Larger files use multipart with a full-object CRC64NVME checksum.
- After upload, the stored S3 checksum is read back and compared to the local hash. A deterministic ~1% sample is also downloaded from S3 again and hashed byte for byte.
- Existing objects are never overwritten (`If-None-Match: *`). Re-running resumes and skips objects already verified.
- Output: `reports/s3_migration_report.csv` (one row per file).

## Databricks access (Unity Catalog, read-only)
| Object | Name |
|---|---|
| IAM role (AWS) | `databricks-uc-ftir-bronze-read` (List/Get on `qsd-ftir-bronze/raw/ftir_samples/*` only) |
| Storage credential | `ftir_bronze_read` (read-only) |
| External location | `ftir_bronze_raw` → `s3://qsd-ftir-bronze/raw/ftir_samples/` (read-only) |
| Volume | `/Volumes/workspace/ftir_bronze/raw_samples/` |

List the files without compute: `databricks fs ls dbfs:/Volumes/workspace/ftir_bronze/raw_samples/ --profile HOUSE_OF_MINDS_FREE`

## Gold preprocessing (Phase 4, local; see reports/phase4_final_report.md)
```bash
.venv/bin/python scripts/gold_profile_silver.py && .venv/bin/python scripts/gold_profile_summary.py
.venv/bin/python scripts/gold_build_pilot.py
.venv/bin/python scripts/gold_benchmark.py
.venv/bin/python scripts/gold_run_preprocessing.py --input data/gold/pilot_silver.parquet --variant C_asls_l2
.venv/bin/python scripts/gold_validate.py
```
Silver is read read-only from its pinned Delta snapshot (spectra@v5). Gold Delta tables are written under `data/gold/delta/`. Writing to S3 / Unity Catalog needs approval.

## Tests
`.venv/bin/pytest -q -m "not cloud"` runs offline. Plain `pytest -q` also runs the live auth checks.
