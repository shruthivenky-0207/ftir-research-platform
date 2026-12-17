# Phase 2: Drive → S3 Bronze Migration and Databricks Integration

**Project:** lab-work, FTIR microplastics platform (Texas A&M)
**Executed:** 2026-11-09, 06:36 – 08:00 UTC
**Overall: ✅ PASS.** All 21,265 source files (139.94 GB) were migrated byte-exact, checksum-verified, and are readable from Databricks through Unity Catalog.

## 1. Acceptance criteria

| # | Criterion | Result | Evidence |
|---|---|---|---|
| 1 | Google Drive authentication succeeds | **PASS** | OAuth Desktop client (GCP project `ftir-lab-514206`), scope `drive.readonly`, identity `shruthi._.venky@tamu.edu` |
| 2 | All accessible source files inventoried | **PASS** | `reports/google_drive_inventory.csv`: 21,265 files, 139,944,980,422 bytes, 0 inaccessible |
| 3 | All transferable samples uploaded or already verified | **PASS** | `reports/s3_migration_report.csv`: 10,399 `UPLOADED_VERIFIED` + 10,866 `ALREADY_VERIFIED`, 0 failed |
| 4 | Original bytes preserved | **PASS** | Drive md5 matched the downloaded bytes for 21,265/21,265 files. No transformation in the code path. |
| 5 | S3 objects pass checksum validation | **PASS** | 21,265/21,265 PASS. 10,399 also had a full byte re-download and SHA-256 rehash from S3 (see §4). |
| 6 | Source files unchanged | **PASS** | `drive.readonly` scope and the account has view-only access. The folder etag and modifiedTime are unchanged (2026-11-02T21:24:38Z, by owner). |
| 7 | Databricks authentication succeeds | **PASS** | Profile `HOUSE_OF_MINDS_FREE`, OAuth U2M, `shruthivenkataraman07@gmail.com` |
| 8 | Databricks storage authorization configured | **PASS** | IAM role, storage credential, external location and volume (§5). Credential validation READ/LIST/PATH_EXISTS = PASS. |
| 9 | Databricks can list migrated S3 objects | **PASS** | All 222 directories listed via the UC volume. 21,265/21,265 files visible with matching sizes. |
| 10 | Actual file read succeeds | **PASS** | 6 files read via the Files API through the UC volume, SHA-256 identical to source, including an 11.5 MB OPUS `.0` (magic `0a0a fefe`). No compute used. |
| 11 | Migration and integration reports generated | **PASS** | This file, plus the CSVs, `phase2_reconciliation.json` and run logs |

Databricks connectivity is proven by actual listing and byte-exact reads through Unity Catalog storage authorization. CLI authentication alone isn't counted as evidence.

## 2. Source dataset (Google Drive `Riverbed_Example_Full_Data`)

Owner `jsmolen82@gmail.com`, shared view-only. There are three sample runs:

| Sample folder | Files | GB |
|---|---|---|
| `261005_RN0706-4_Snake_after_Boise_Owytee_Rep2` | 9,605 | 86.50 |
| `261009_RN0706-11_Rep1` | 8,641 | 42.44 |
| `261008_RN0706-5_Rep1` | 3,019 | 11.01 |

| Type | Files | GB | Notes |
|---|---|---|---|
| `.npz` | 3,057 | 49.51 | NumPy arrays (≤17 MB) |
| `.hdf5` | 252 | 45.98 | FPA hyperspectral cubes, the largest 8.94 GB |
| `.0` | 2,986 | 34.39 | Bruker OPUS raw spectra |
| `.png` / `.tif` / `.jpg` | 5,112 | 9.81 | images |
| `.csv` | 9,720 | 0.25 | positions and predictions |
| `.json` / `.yaml` | 138 | 0.01 | annotations and config |

- **Google-native files needing export:** none.
- **Shortcuts:** none.
- **Download-restricted files:** none.
- **Duplicate filenames:** 15,010 files share a name with another file. These are the same names reused across `reg*` folders. Paths are unique, so nothing collides.
- **Identical content:** 6,749 files in 2,755 md5 groups, 2.0 GB redundant. Every file was kept at its own path to preserve the directory structure, and the duplicates are flagged in the inventory (`identical_content_count`, `identical_content_paths`).

## 3. Destination

`s3://qsd-ftir-bronze/raw/ftir_samples/<original Drive relative path>`, in us-east-1. The bucket is versioned, encrypted with SSE-S3, and blocks all public access.

- 21,265 objects, 139,944,980,422 bytes. That exactly equals the inventory, and there are no extra objects.
- Each object carries metadata `sha256`, `drive-file-id`, `drive-md5`, `source-path` and `ingest-batch`. The multipart object also has `crc64nvme`.
- No objects were overwritten: uploads used `If-None-Match: *`. No conflicts were found.

## 4. Integrity method

| Method | Files | What it proves |
|---|---|---|
| `s3_stored_ChecksumSHA256_vs_local+s3_full_byte_rehash` | 10,398 | S3 recomputed SHA-256 on receipt and would have rejected a mismatch. The stored checksum was compared with the local hash. **The object was then downloaded from S3 again and its bytes rehashed.** |
| `s3_stored_ChecksumCRC64NVME_vs_local+s3_full_byte_rehash` | 1 | The 8.94 GB file, uploaded as multipart with a full-object CRC64NVME checksum, plus a full SHA-256 rehash from S3 |
| `resume:s3_stored_checksum==recorded_source_hash` | 10,866 | Uploaded by the first, local run, where S3 verified the SHA-256 on upload and the stored checksum was compared with the local hash. On resume, the stored S3 SHA-256 equals the recorded source hash and the Drive md5 and size match. |

**Overall:** 100% of files are verified by S3's server-side SHA-256 of the stored bytes, and 49% (10,399) by an additional full byte re-download. To rehash the remaining 10,866 too, run `migrate_drive_to_s3.py --verify full` from AWS. That takes about 1 minute of data, since those are the small files.

## 5. Databricks integration (created with user approval)

| Layer | Resource | Scope |
|---|---|---|
| AWS IAM | role `databricks-uc-ftir-bronze-read` | `s3:ListBucket` (prefix-scoped) and `GetObject`/`GetObjectVersion` on `qsd-ftir-bronze/raw/ftir_samples/*` only. Trusts the UC master role with ExternalId equal to the Databricks account id. |
| UC | storage credential `ftir_bronze_read` | read-only |
| UC | external location `ftir_bronze_raw` | `s3://qsd-ftir-bronze/raw/ftir_samples/`, read-only |
| UC | schema `workspace.ftir_bronze` | container |
| UC | external volume `workspace.ftir_bronze.raw_samples` | `/Volumes/workspace/ftir_bronze/raw_samples/` |

- Unity Catalog is enabled. The metastore is `metastore_aws_us_east_2`, and the identity is a workspace admin and owner of the location.
- No pre-existing credential covered Bronze. The only other Databricks role in the account belongs to another workspace and targets `tamu-microplastics-raw`, and it was left untouched.
- **Compute:** none was started. Listing and reads used the Files API. The `Serverless Starter Warehouse` stayed STOPPED.
- **Validation note:** the managed file-events check fails because the role deliberately has no SNS/SQS permissions. That doesn't block anything; Auto Loader can use directory listing.
- No Delta tables were created and no spectra were preprocessed.

## 6. Execution timeline and decisions

1. **06:36 UTC:** AWS and Databricks auth re-verified. No Google auth existed, so the user created an OAuth Desktop client.
2. **06:56:** Inventory finished. The dataset turned out to be 140 GB, far larger than expected.
3. **06:58–07:10:** Local migration verified 10,751 files (0.8 GB). Measured upload bandwidth was about 0.35–3 MB/s, which would mean about 30 hours, so the run was stopped. Uploads are atomic and the script resumes.
4. **07:16:** With user approval, the migration moved inside AWS on a temporary `m7i-flex.large` (Free Tier eligible; the account's Free Tier plan rejected `c7i.xlarge`). The first launch failed on a credentials bug (empty `AWS_PROFILE`), which was fixed in `clients.py`.
5. **07:18–07:50:** The EC2 run completed all files in 31.4 minutes, averaging 74 MB/s and peaking at 114 MB/s. The instance then terminated itself.
6. **07:59:** Full reconciliation (S3 plus all Databricks directories) was clean.
7. **Cleanup, verified:** deleted the token SSM parameter, the `ftir-migration-ec2` role and instance profile, both instances (terminated), their EBS volumes and the code bundle. Run logs are kept at `s3://qsd-ftir-scripts/phase2/runs/`.

The 60-minute target was exceeded by about 24 minutes. The cause was the unexpected dataset size and the switch to AWS-side transfer, which the user explicitly approved.

## 7. Deliverables

- `scripts/migrate_drive_to_s3.py`: inventory and migration. Resumable, parallel, never overwrites, verifies checksums.
- `scripts/reconcile_phase2.py`: inventory ↔ report ↔ S3 ↔ Databricks reconciliation.
- `reports/google_drive_inventory.csv`, `reports/s3_migration_report.csv`, `reports/phase2_reconciliation.json`
- `reports/migration_run_ec2.log`, `reports/ec2_bootstrap.log`, `reports/migration_run.log` (local run), `reports/s3_migration_report.local_run1.csv`
- `config/databricks_s3_integration/` (IAM policies), `config/ec2_migration/` (launch, cleanup, user-data, policies; no secrets)
- `README.md`, plus updated `CLAUDE.md` and skills

## 8. Open items and recommendations

1. **Google OAuth app:** the client in `ftir-lab-514206` and the local token (`config/secrets/`, git-ignored) remain for future syncs. Revoke at https://myaccount.google.com/permissions when no longer needed.
2. **IAM:** user `Shruthi` still has `AdministratorAccess`. Consider the scoped policy in the `cloud-security-and-cost` skill.
3. **Bronze hardening:** add a deny-delete bucket policy on `raw/`, plus a noncurrent-version lifecycle rule.
4. **Next phase (Silver):** parse OPUS `.0` and FPA `.hdf5` from `/Volumes/workspace/ftir_bronze/raw_samples/`. That needs serverless compute (approval required) and a separate write-scoped credential for Silver.
5. **Storage cost:** 140 GB of S3 Standard costs about $3.20 per month.
