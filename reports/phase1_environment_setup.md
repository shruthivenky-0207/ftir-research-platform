# Phase 1: Environment Setup Report

**Project:** lab-work, FTIR microplastics research platform (Texas A&M)
**Completed:** 2026-11-09 (UTC 06:33)
**Status:** ✅ All Phase 1 acceptance criteria met. Phase 2 may proceed.

## 1. Acceptance criteria

| # | Criterion | Result | Evidence |
|---|---|---|---|
| 1 | AWS CLI login succeeds | ✅ | `aws login --profile ftir-research` (browser sign-in) |
| 2 | AWS identity verified | ✅ | `sts get-caller-identity` → `arn:aws:iam::877955776261:user/Shruthi` |
| 3 | FTIR Bronze bucket accessible | ✅ | `head-bucket qsd-ftir-bronze` OK (CLI and boto3) |
| 4 | Databricks CLI login succeeds | ✅ | Existing OAuth U2M profile `HOUSE_OF_MINDS_FREE` valid |
| 5 | Databricks identity verified | ✅ | `current-user me` → shruthivenkataraman07@gmail.com |
| 6 | Python authenticates to AWS and Databricks | ✅ | `scripts/verify_auth.py` PASS; `pytest` 7/7 passed |
| 7 | Project dependencies installed | ✅ | `.venv` (Python 3.12.14), `requirements.lock` |
| 8 | Claude Code skills installed or created | ✅ | 6 custom + 11 vendor Databricks skills in `.claude/skills/` |
| 9 | Credentials excluded from Git | ✅ | `git check-ignore` confirms; secret scan of trackable files found none |

## 2. AWS

| Item | Value |
|---|---|
| Auth mechanism | **`aws login`** (IAM user console sign-in → short-term, auto-rotating credentials). There is no IAM Identity Center, and no access keys are stored. |
| CLI profile | `ftir-research` |
| Account | `877955776261` |
| Principal | IAM user `Shruthi` (`AIDA4Y2R574CQ464FX7TM`) |
| Region | `us-east-1` |
| Attached policies | AdministratorAccess, AmazonS3FullAccess, AmazonEC2FullAccess, IAMReadOnlyAccess, IAMUserChangePassword, AWSMarketplaceManageSubscriptions |
| Groups / inline policies | none |

### FTIR buckets (each verified individually)

| Bucket | Exists / access | Region | Block Public Access | Encryption | Versioning | Objects |
|---|---|---|---|---|---|---|
| `qsd-ftir-bronze` | ✅ | us-east-1 | all 4 on | SSE-S3 (AES256) | Enabled | 0 |
| `qsd-ftir-silver` | ✅ | us-east-1 | all 4 on | SSE-S3 (AES256) | Enabled | 0 |
| `qsd-ftir-gold` | ✅ | us-east-1 | all 4 on | SSE-S3 (AES256) | Enabled | 0 |
| `qsd-ftir-scripts` | ✅ | us-east-1 | all 4 on | SSE-S3 (AES256) | Enabled | 0 |

The expected bucket names were correct. One other bucket exists in the account: `tamu-microplastics-raw-877955776261` (created 2026-10-20). It was not touched.

**boto3:** `ftir_platform.clients.aws_session()` uses profile `ftir-research`. It needs `botocore[crt]` (`awscrt 0.38.0`) to read `aws login` credentials, and that package is included.

## 3. Databricks

| Item | Value |
|---|---|
| Workspace URL | `https://dbc-cf3e3b85-f118.cloud.databricks.com` (confirmed by user) |
| CLI profile | `HOUSE_OF_MINDS_FREE`, OAuth user-to-machine (`auth_type=databricks-cli`) |
| Identity | `shruthivenkataraman07@gmail.com`, user id 73842179176026, groups: `admins`, `users` |
| Workspace / account id | `7474659532746000` / `b257d881-b7af-442c-a8e1-b4ff922e2d7a` |
| Cloud | AWS |
| UC metastore | `metastore_aws_us_east_2` (`aa032722-e339-433c-80fa-5425a64afb4b`), region **us-east-2** |
| Catalogs | `system`, `samples`, `workspace` (default, Databricks-managed storage) |
| Schemas in `workspace` | `default`, `house_of_minds`, `information_schema` |
| SQL warehouses | `Serverless Starter Warehouse` (cf173e33d1a9762c), 2X-Small, serverless, auto-stop 10 min, **STOPPED** |
| Clusters | none (serverless-only, consistent with Free Edition) |
| Storage credentials | none user-defined |
| External locations | only `__databricks_managed_storage_location` (system) |

No compute was created or started. A second profile, `HOUSE_OF_MINDS` (`dbc-f153929c-62ed`), is a different workspace and is not used for FTIR.

## 4. Tooling

| Tool | Version | Notes |
|---|---|---|
| AWS CLI v2 | 2.39.4 | pre-installed (Homebrew); ≥ 2.32 required for `aws login` |
| Databricks CLI | 1.24.0 | pre-installed (Homebrew) |
| Git | 2.50.1 | repo initialized on `main` (no commits yet) |
| uv | 0.13.7 | venv/package manager |
| Python (venv) | 3.12.14 | chosen over system 3.15 for wheel and Databricks-runtime compatibility |

Python packages (`requirements.lock`): boto3 1.43.126, botocore 1.43.126 (+awscrt), databricks-sdk 0.163.0, google-api-python-client 2.201.0, google-auth 2.62.1, google-auth-oauthlib 1.5.0, python-dotenv 1.2.4, pandas 3.1.1, numpy 2.5.4, pytest 9.2.0, ruff 0.17.4. No large scientific or ML frameworks were installed.

## 5. Claude Code skills (`.claude/skills/`, project-scoped)

**Created** (custom, SKILL.md format): `aws-cloud-engineer`, `databricks-data-engineer`, `google-drive-ingestion`, `ftir-scientific-data`, `data-quality-and-validation`, `cloud-security-and-cost`.

**Installed** (official Databricks skills v0.2.32 via `databricks aitools install --path`, inspected and then approved by the user): `databricks-core`, `databricks-unity-catalog`, `databricks-python-sdk`, `databricks-pipelines`, `databricks-jobs`, `databricks-dbsql`, `databricks-serverless`, `databricks-execution-compute`, `databricks-dabs`, `databricks-data-discovery`, `databricks-docs`. The inspection found no auto-executing content. The only notable pattern was the documented official Databricks CLI curl installer.

**Already available globally** and referenced from CLAUDE.md: `signing-in-to-aws`, `aws-iam`, `aws-sdk-python-usage`, `aws-storage`, `aws-security`, `aws-billing-and-cost-management`.

No maintained skill exists for Drive ingestion, FTIR spectroscopy or data QA, so those were written as custom skills.

## 6. Repository and security

- `CLAUDE.md`: architecture, environments, conventions, security rules, skill-usage map
- `.gitignore`: excludes `.env*` (except `.env.example`), `config/secrets/*`, credential/token JSON, keys, `data/*`, instrument file extensions, `.venv`, `.databricks/`
- `.env` holds profile and bucket **names only**, with no secrets. Credentials remain in the CLI caches (`~/.aws/login`, `~/.databricks`).
- No IAM users, roles, access keys, PATs, workspaces or compute were created.

## 7. Findings and recommendations (for approval, not applied)

1. **Over-privileged IAM user.** `Shruthi` has `AdministratorAccess`. Recommend a scoped FTIR pipeline policy (see `cloud-security-and-cost` skill).
2. **Region mismatch.** S3 is in us-east-1 and the Databricks metastore is in us-east-2. Expect cross-region transfer of about $0.02/GB and slightly higher latency. That's acceptable at lab scale.
3. **Databricks ↔ S3 integration is missing.** There is no storage credential or external location for `qsd-ftir-*`. On Free Edition, custom storage credentials may not be allowed. Decide in Phase 2 between (a) a UC external location backed by an IAM role, which needs IAM role creation and approval, and (b) loading Bronze files into a managed UC volume.
4. **Bronze hardening.** Consider a deny-delete and TLS-only bucket policy, lifecycle rules for noncurrent versions, and an AWS Budget alert.
5. **Google Drive OAuth is not set up yet.** Phase 2 needs a Desktop OAuth client JSON, created by the user, at `config/secrets/gdrive_client_secret.json`, with scope `drive.readonly`.

## 8. Re-verify at any time
```bash
aws login --profile ftir-research          # if the AWS session expired (≤12 h)
.venv/bin/python scripts/verify_auth.py
.venv/bin/pytest -q                         # add -m "not cloud" for offline runs
```
