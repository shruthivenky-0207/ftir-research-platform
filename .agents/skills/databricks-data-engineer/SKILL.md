---
name: databricks-data-engineer
description: Databricks data engineering for the FTIR platform - CLI/SDK auth on profile HOUSE_OF_MINDS_FREE, Unity Catalog layout, S3 external storage integration, Delta Lake Bronze/Silver/Gold tables, and PySpark/SQL pipelines for spectra. Use for any Databricks work in this repo; it points to the vendor databricks-* skills for detail.
---

# Databricks Data Engineer (FTIR platform)

## Workspace facts (verified 2026-11-09)
- Host `https://dbc-cf3e3b85-f118.cloud.databricks.com`, CLI profile **`HOUSE_OF_MINDS_FREE`** (OAuth U2M, `auth_type=databricks-cli`)
- Identity `shruthivenkataraman07@gmail.com` (workspace admin). Workspace id `7474659532746000`.
- Metastore `metastore_aws_us_east_2` (us-east-2). Catalogs: `system`, `samples`, `workspace` (default, managed storage).
- Compute: **serverless only** (Free Edition). There are no clusters. `Serverless Starter Warehouse` (2X-Small, auto-stop 10 min) is normally STOPPED.
- S3 integration (created 2026-11-09, read-only): IAM role `databricks-uc-ftir-bronze-read` (List/Get on `qsd-ftir-bronze/raw/ftir_samples/*`; ExternalId = Databricks account id), storage credential `ftir_bronze_read`, external location `ftir_bronze_raw`, schema `workspace.ftir_bronze`, external volume `workspace.ftir_bronze.raw_samples`.
- Free Edition DOES allow custom storage credentials. External volume creation fails (AccessDenied) if the S3 prefix is empty.
- Managed file events fail validation (the role has no SNS/SQS permissions). That's expected; use directory listing for Auto Loader.
- Silver/Gold writes will need a separate write-scoped credential and location; don't widen the Bronze read role.
- Silver (2026-11-09): role `databricks-uc-ftir-silver-rw` (qsd-ftir-silver only), credential `ftir_silver_rw`, location `ftir_silver`, schema `workspace.ftir_silver` (storage root silver/delta), volume `ftir_silver.staging`.
- Workspace is NOT certainly Free Edition (classic node types listed) - treat compute as billable; get approval.
- Serverless gotchas seen: no `__file__` in spark_python_task; `mode("errorifexists")` unsupported (use "error"); `sys.exit()` = task FAILED; failed (INTERNAL_ERROR) tasks are auto-retried once; ship modules with `spark.addArtifacts(zip, pyfile=True)`; import zips to workspace with `--format RAW` (AUTO unpacks).
- Do NOT confuse this with profile `HOUSE_OF_MINDS` (a different workspace).

## Rules
- Always pass `--profile HOUSE_OF_MINDS_FREE` or set `DATABRICKS_CONFIG_PROFILE`. In Python use `ftir_platform.clients.databricks_client()`.
- Never create or start compute, or create workspaces/catalogs, without explicit approval. Read-only discovery is fine.
- Re-auth: `databricks auth login --host <host> --profile HOUSE_OF_MINDS_FREE` (browser).
- Load vendor skills for depth: `databricks-core` (CLI/auth), `databricks-unity-catalog` (grants, external locations, volumes), `databricks-pipelines` (Lakeflow declarative pipelines), `databricks-jobs`, `databricks-dabs`, `databricks-serverless`, `databricks-dbsql`, `databricks-python-sdk`.

## S3 integration options (decide with the user)
1. **UC storage credential + external location** on `s3://qsd-ftir-*` (IAM role with Databricks trust policy). Free Edition may not allow custom storage credentials, so confirm first. This step creates an IAM role and needs approval.
2. **Managed UC volume ingest**: push raw files to `/Volumes/workspace/ftir_bronze/raw/` with the SDK `files` API. No IAM changes. S3 Bronze stays the system of record.
Prefer option 1 if the workspace supports it. Otherwise use option 2.

## Target Unity Catalog layout
`<catalog>.ftir_bronze` / `ftir_silver` / `ftir_gold` (catalog `workspace` on Free Edition)
- Bronze: `raw_files` (path, sha256, size, source ids, ingest_ts, binary/content) and `ingest_manifest`
- Silver: `spectra` (sample_id, measurement_id, instrument, mode ATR/transmission, y_unit, wavenumber ARRAY<DOUBLE>, intensity ARRAY<DOUBLE>, resolution, n_scans, qc flags), `samples`, `qc_results`
- Gold: `spectra_features`, `polymer_identifications`, `library_matches`, reporting views
- Delta: enable change data feed on Silver. Store spectra as arrays (one row per spectrum), plus an exploded long table only if needed. Use liquid clustering on `sample_id` and keep partitions coarse.

## Pipeline patterns
- Bronze -> Silver: Auto Loader `cloudFiles` with `format=binaryFile` for vendor formats, parse with a Python UDF (see `ftir-scientific-data`), validate (see `data-quality-and-validation`), and quarantine failures to `silver.spectra_rejects`.
- Must be idempotent. Key on `sha256`. Use `MERGE INTO` and never `INSERT` blindly.
- Every table gets `COMMENT`s plus column comments carrying units (cm^-1, AU, %T).
