# lab-work: FTIR Microplastics Research Platform (Texas A&M)

Moves real laboratory FTIR data from Google Drive into an AWS S3 medallion lake, then processes and analyzes it in Databricks (Unity Catalog + Delta).

## Architecture
```
Google Drive folder 1SxpDtnnNDOHAfX95ot5bYo2_Td3KAJeq   (source of truth for legacy lab files)
        │  Drive API (readonly OAuth), byte-exact, SHA-256 verified, manifest
        ▼
S3 qsd-ftir-bronze   immutable originals + _manifests/      (us-east-1, versioned, SSE-S3, no public)
        │  Databricks (UC external location or volume) - Auto Loader binaryFile
        ▼
qsd-ftir-silver / UC ftir_silver   parsed, validated spectra (Delta)
        ▼
qsd-ftir-gold   / UC ftir_gold     features, polymer IDs, reporting
qsd-ftir-scripts                    versioned pipeline code / init artifacts
```

## Environments
| System | Identity | How to auth |
|---|---|---|
| AWS acct 877955776261, us-east-1 | IAM user `Shruthi` | `aws login --profile ftir-research` |
| Databricks `dbc-cf3e3b85-f118` (Free Edition, serverless, metastore us-east-2) | shruthivenkataraman07@gmail.com | profile `HOUSE_OF_MINDS_FREE` (OAuth) |
| Google Drive | user's Google account | Desktop OAuth -> `config/secrets/gdrive_token.json` |

Databricks access to Bronze (created 2026-11-09, read-only): IAM role `databricks-uc-ftir-bronze-read` ->
UC storage credential `ftir_bronze_read` -> external location `ftir_bronze_raw` (s3://qsd-ftir-bronze/raw/ftir_samples/)
-> volume `/Volumes/workspace/ftir_bronze/raw_samples/`. List and read files through the Files API (`databricks fs ls/cp`) with no compute.

The `HOUSE_OF_MINDS` Databricks profile is a **different** workspace. Do not use it for FTIR.

## Layout
- `src/ftir_platform/`: library code (`config.py` settings, `clients.py` authenticated client factories)
- `scripts/`: runnable entry points (`verify_auth.py`)
- `tests/`: pytest. `-m "not cloud"` for offline runs.
- `reports/`: phase and audit reports (markdown plus CSV/JSONL)
- `data/`: local staging only, git-ignored. S3 is the system of record.
- `config/secrets/`: OAuth client and token files, git-ignored
- `.claude/skills/`: project skills (see below)

## Conventions
- Python 3.12 venv at `.venv` (`uv venv`, `uv pip install -r requirements.txt`). Pin versions in `requirements.lock`.
- Get AWS/Databricks clients only through `ftir_platform.clients`. Never hard-code credentials or profiles elsewhere.
- In zsh, use `export AWS_PROFILE=...` rather than `$FLAGS` string expansion, because zsh doesn't word-split.
- Bronze keys: `source=<system>/batch=<YYYYMMDD>/<original path>`. Bronze is write-once.
- Every data move is idempotent, checksum-verified (SHA-256) and reported in `reports/`.
- Units are explicit everywhere (cm^-1, absorbance, %T). Keep raw values and derive new columns.
- Lint and test before finishing: `.venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/pytest -q`.

## Bronze write rules (bucket policy `ftir-bronze-raw-protection-v2`, live since 2026-11-09)
- Under `raw/`, nobody can delete objects or versions, overwrite, or change versioning/lifecycle (applies to admins too).
- Every create under `raw/` MUST send `If-None-Match: *`. Use `scripts/migrate_drive_to_s3.py`; `aws s3 cp/sync` into raw/ is denied.
- Break-glass recovery: see `reports/phase3_bronze_protection.md` §4. Re-verify with `scripts/verify_bronze_protection.py`.

## Silver (Phase 3)
- UC: credential `ftir_silver_rw` (role `databricks-uc-ftir-silver-rw`, Silver bucket only), location `ftir_silver`,
  schema `workspace.ftir_silver` (Delta under `s3://qsd-ftir-silver/delta/`), staging volume `ftir_silver.staging`.
- Tables: `opus_tiles`, `spectra` (1 row per FPA pixel; raw float32 AB/ScSm/ScRf), `quarantine`, `ingest_runs`.
- Pipeline: `databricks/silver_opus_pipeline.py` (idempotent MERGE, staged), run via `scripts/run_silver_pipeline.sh`;
  validate with `scripts/run_silver_validate.sh`. Parser: `src/ftir_platform/opus.py` (stdlib + numpy).
- Sample 261005 has NO OPUS originals (cubes only; cube keeps only reference/0) -> excluded pending lab originals.

## Gold (Phase 4)
- Package `src/ftir_platform/gold/` (QC rules, AsLS/rubber-band, L2/SNV, config hash, Delta store). Read Silver locally via
  `ftir_platform.silver_reader.snapshot_dataset/snapshot_files` (pinned version, DV guard, fresh STS creds per call).
- Defaults are ENGINEERING only (`C_asls_l2`, smoothing off, water-vapour flag off). Lab decisions pending: see
  reports/phase4_scientific_validation.md section D. Full backfill and UC Gold tables need approval.

## Phase 5 (identification core)
- `src/ftir_platform/identification/`: references (provenance, validation, version), Pearson/cosine/SAM, deterministic Top-K,
  best-per-material aggregation, explicit UNKNOWN/AMBIGUOUS/UNCLASSIFIABLE outcomes. No probabilities, `validated=False`.
- `production_library()` is EMPTY until the lab approves a reference library (Q7). Fixtures can't be approved.
- Open dependencies: reports/phase4_dependency_closure.md.

## Security rules (non-negotiable)
- NEVER remove or detach `AdministratorAccess` from any IAM user (owner's standing rule).
- CloudTrail `ftir-audit-trail` audits Bronze and Silver object activity. Don't stop or alter it without approval.
- Never ask for, display, log or commit secrets. Credentials come only from CLI/OAuth login caches.
- Never create IAM users, access keys, roles, Databricks workspaces, clusters or warehouses, or start compute, without explicit approval.
- Never delete or overwrite Bronze objects. Never weaken S3 Block Public Access.
- Use only real lab data. Never fabricate or synthesize data that stands in for the dataset.
- Inspect any third-party script or skill before installing, and get approval.
- Confirm before outward-facing or hard-to-reverse actions (IAM, bucket policy, sharing, deletes).

## Skill usage
| Task | Skill(s) |
|---|---|
| AWS auth, S3, boto3 | `aws-cloud-engineer`; global `signing-in-to-aws`, `aws-sdk-python-usage`, `aws-iam`, `aws-storage` |
| Databricks, UC, Delta, pipelines | `databricks-data-engineer` -> vendor `databricks-core`, `databricks-unity-catalog`, `databricks-pipelines`, `databricks-jobs`, `databricks-dabs`, `databricks-serverless`, `databricks-dbsql`, `databricks-python-sdk`, `databricks-execution-compute`, `databricks-data-discovery`, `databricks-docs` |
| Drive -> S3 migration | `google-drive-ingestion` + `data-quality-and-validation` |
| Parsing and QC of spectra | `ftir-scientific-data` |
| Checksums, tests, audit reports | `data-quality-and-validation` |
| IAM, governance, cost changes | `cloud-security-and-cost`; global `aws-billing-and-cost-management` |

Vendor Databricks skills are v0.2.32 from `databricks aitools install --path`, inspected and approved on 2026-11-09.

## Phase status
- Phase 1 (auth, tooling, skills): complete. See `reports/phase1_environment_setup.md`.
- Phase 2 (Drive -> Bronze migration, Databricks connection): see `reports/phase2_completion_report.md`.
  COMPLETE: 21,265 files / 139.94 GB in `s3://qsd-ftir-bronze/raw/ftir_samples/`, all checksum-verified and visible in Databricks.
  Bulk transfers run inside AWS (`config/ec2_migration/`), because the local uplink is only ~1-3 MB/s. Always run `cleanup.sh` afterwards.
