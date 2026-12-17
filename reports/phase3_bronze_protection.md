# Phase 3, Task 1: Bronze Raw-Data Protection

**Status:** ✅ APPLIED and VERIFIED on 2026-11-09 (v2 live since 19:51 UTC). 19/19 live tests pass.
**Scope:** `s3://qsd-ftir-bronze/raw/*` only. Silver, Gold and other Bronze paths are not affected.

## 1. Current state (inspected 2026-11-09)

| Control | qsd-ftir-bronze | Notes |
|---|---|---|
| Bucket policy | **none** | No resource-level protection |
| Versioning | Enabled | Overwrites and deletes are recoverable, **unless** someone runs `DeleteObjectVersion` or suspends versioning |
| Object Lock | not configured | |
| Lifecycle rules | none | |
| Replication | none | |
| Ownership | BucketOwnerEnforced (ACLs disabled) | Good |
| Block Public Access | bucket: all four on; account level: **not set** | |
| CloudTrail | **no trail** | Only the 90-day management-event history; S3 object deletes are not audited |
| Contents | 21,265 objects / 139.94 GB under `raw/ftir_samples/`; 0 noncurrent versions, 0 delete markers | Baseline is clean |

### Principals with access to Bronze `raw/` (IAM policy simulation)

| Principal | Delete | Delete version | Overwrite | Read | Basis |
|---|---|---|---|---|---|
| user `Shruthi` (ingestion, laptop) | allowed | allowed | allowed | allowed | AdministratorAccess + AmazonS3FullAccess (kept by owner's rule). Long-lived access key …WARL, last used 2026-10-26: deactivation pending, owner to run. |
| user `Gavin` | allowed | allowed | allowed | allowed | AdministratorAccess + AmazonS3FullAccess |
| user `Justin` | allowed | allowed | allowed | allowed | AdministratorAccess + AmazonS3FullAccess |
| role `databricks-uc-ftir-bronze-read` | denied | denied | denied | allowed | Phase 2 read-only role (UC credential `ftir_bronze_read`) |
| role `databricks-uc-7474646910520215-microplastics_raw` | n/a | n/a | n/a | n/a | Belongs to another workspace and is tag-scoped to `tamu-microplastics-raw` |
| role `ftir-migration-ec2` | — | — | — | — | Deleted after Phase 2 |

Future ingestion runs as user `Shruthi`, or as a temporary role, using `scripts/migrate_drive_to_s3.py`. That script already sends `If-None-Match: *` on every write.

## 2. Proposed bucket policy

File: `config/bronze_protection/bronze_bucket_policy.full.json`. Statements 1 and 2 also exist alone as `.core.json`.

| # | Sid | Effect | Purpose |
|---|---|---|---|
| 1 | `DenyDeleteOfRawObjectsAndVersions` | Deny `s3:DeleteObject`, `s3:DeleteObjectVersion` on `raw/*` for everyone | Blocks deletes, delete markers, and permanent removal of versions |
| 2 | `DenyRawWritesWithoutIfNoneMatch` | Deny `s3:PutObject` on `raw/*` when the `If-None-Match` header is absent | **Blocks overwrites.** New files are still allowed: S3 accepts `If-None-Match: *` only when the key doesn't exist and returns 412 otherwise. Applies to PutObject, CopyObject and CompleteMultipartUpload. |
| 3 *(optional)* | `DenyVersioningAndLifecycleChanges` | Deny `s3:PutBucketVersioning`, `s3:PutLifecycleConfiguration` on the bucket | Closes the two indirect deletion routes: suspending versioning, or an expiration rule. These are bucket-level settings, so they also freeze lifecycle changes for non-`raw/` prefixes until the policy is edited. |

```json
{"Version":"2012-10-17","Id":"ftir-bronze-raw-protection-v1","Statement":[
 {"Sid":"DenyDeleteOfRawObjectsAndVersions","Effect":"Deny","Principal":"*",
  "Action":["s3:DeleteObject","s3:DeleteObjectVersion"],"Resource":"arn:aws:s3:::qsd-ftir-bronze/raw/*"},
 {"Sid":"DenyRawWritesWithoutIfNoneMatch","Effect":"Deny","Principal":"*","Action":"s3:PutObject",
  "Resource":"arn:aws:s3:::qsd-ftir-bronze/raw/*","Condition":{"Null":{"s3:if-none-match":"true"}}},
 {"Sid":"DenyVersioningAndLifecycleChanges","Effect":"Deny","Principal":"*",
  "Action":["s3:PutBucketVersioning","s3:PutLifecycleConfiguration"],"Resource":"arn:aws:s3:::qsd-ftir-bronze"}]}
```

The policy contains no Allow statements, so it can't grant anyone new access.

## 3. Validation before applying

- **Syntax:** IAM Access Analyzer `validate-policy` (RESOURCE_POLICY, AWS::S3::Bucket) found **0 findings** for both `core` and `full`.
- **Simulation:** `simulate-principal-policy --resource-policy` with the full policy, run as user `Shruthi` and as the Databricks read role. All 13 cases matched expectations:

| Case | Expected | Result |
|---|---|---|
| admin DeleteObject raw/* | deny | explicitDeny ✅ |
| admin DeleteObjectVersion raw/* | deny | explicitDeny ✅ |
| admin PutObject raw/* without If-None-Match (overwrite) | deny | explicitDeny ✅ |
| admin PutObject raw/* with If-None-Match:* (new ingest) | allow | allowed ✅ |
| admin GetObject raw/* | allow | allowed ✅ |
| admin Delete/Put on bronze `other/*` (outside raw) | allow | allowed ✅ ✅ |
| admin ListBucket | allow | allowed ✅ |
| admin PutBucketPolicy (recovery path stays open) | allow | allowed ✅ |
| admin PutBucketVersioning / PutLifecycleConfiguration (stmt 3) | deny | explicitDeny ✅ ✅ |
| Databricks read role GetObject raw/* | allow | allowed ✅ |
| Databricks read role DeleteObject raw/* | deny | explicitDeny ✅ |

### Conflict analysis

- **Ingestion:** the migration script's single-PUT path already sends `If-None-Match: *`. Its multipart path (files over 5 GiB) used boto3's TransferManager, which can't send that header, and would have been **blocked**. It's now fixed: `multipart_put_if_absent()` performs a manual multipart upload and sends `If-None-Match: *` plus a full-object CRC64NVME on completion. This gets a live test after the policy is applied.
- **Databricks:** reads only, through a read-only UC location, so it's unaffected.
- **Other tools:** `aws s3 cp` / `aws s3 sync` into `raw/` will now fail because they don't send `If-None-Match`. That's intended: ingestion must go through the script. Reads such as `aws s3 cp s3://…/raw/… .` work normally.
- **No impact** on `qsd-ftir-silver`, `qsd-ftir-gold`, `qsd-ftir-scripts`, or any Bronze prefix other than `raw/`.

## 4. Administrative recovery path (documented break-glass)

The policy deliberately leaves `s3:PutBucketPolicy` and `s3:DeleteBucketPolicy` open to account administrators, so recovery doesn't need the root user. To recover:

1. **Back up the current policy:** `aws s3api get-bucket-policy --bucket qsd-ftir-bronze --query Policy --output text > /tmp/bronze_policy_backup.json`
2. **Lift protection,** either by removing the whole policy (`aws s3api delete-bucket-policy --bucket qsd-ftir-bronze`) or by applying a copy whose deny statements exempt the operator for a short time window. For the latter, add `"Condition": {"ArnNotEquals": {"aws:PrincipalArn": "arn:aws:iam::877955776261:user/<admin>"}}`.
3. **Recover:**
   - Undo an accidental delete by removing its delete marker: `aws s3api delete-object --bucket qsd-ftir-bronze --key <k> --version-id <marker-id>`
   - Roll back a bad overwrite: `aws s3api copy-object --bucket qsd-ftir-bronze --key <k> --copy-source "qsd-ftir-bronze/<k>?versionId=<good-version>"`
   - Find versions with `aws s3api list-object-versions --bucket qsd-ftir-bronze --prefix <k>`
4. **Re-apply the policy:** `aws s3api put-bucket-policy --bucket qsd-ftir-bronze --policy file://config/bronze_protection/bronze_bucket_policy.full.json`. Then re-run the simulation matrix from §3.
5. **Record** the action in `reports/` (who, when, why, which keys and versions).

**Full rollback of this change:** `aws s3api delete-bucket-policy --bucket qsd-ftir-bronze`. It's instant and fully reversible.

**Limitation:** any of the three administrators can lift the policy. That makes it protection against **accidental** or out-of-process deletion, not against a malicious administrator. See §5 for stronger options.

## 5. Versioning vs Object Lock

| Option | Protects against | Reversible | Recommendation |
|---|---|---|---|
| Versioning (already on) | Overwrites and simple deletes, which become recoverable | Can be suspended, never fully disabled | Keep |
| **This bucket policy** | Deletes, version purges, overwrites, and (with stmt 3) versioning or lifecycle tampering, for every non-break-glass caller | **Yes**, instantly | **Apply now** |
| Object Lock, Governance mode | Version deletion, even by admins, unless they hold `s3:BypassGovernanceRetention` and pass the bypass header | **Enabling Object Lock on a bucket can't be undone.** Retention per object version can be shortened only with the bypass permission. | Good next step. Existing 21,265 objects would need S3 Batch Operations to set retention (about $0.25/job plus $1 per million objects). |
| Object Lock, Compliance mode | Everything, including root, until retention expires | **No.** Objects can't be deleted or have retention shortened by anyone. | Only for regulatory needs, and with care. A wrong retention period locks in storage cost. |
| Also recommended | A CloudTrail trail with S3 data events for `qsd-ftir-bronze/raw/` gives an audit trail of who did what. About $0.10 per 100k events, negligible at lab scale. | Yes | Separate approval |

Object Lock is **not** being enabled, and no retention settings are changed, without a separate approval.

## 6. Post-approval verification plan (no real lab files touched)

Every test uses disposable objects under `raw/_protection_tests/`, never `raw/ftir_samples/`:

1. PUT a new probe with `If-None-Match: *`: expect 200 (ingestion still works)
2. PUT the same key without the header: expect AccessDenied
3. PUT the same key with `If-None-Match: *`: expect 412 PreconditionFailed
4. DELETE the probe: expect AccessDenied. DELETE its version: expect AccessDenied.
5. Multipart probe (6 MB) through `multipart_put_if_absent`: expect success, then 412 on a repeat
6. GET the probe and a real file (HEAD only): expect success. List and read through the Databricks volume: expect success.
7. Re-run `scripts/reconcile_phase2.py`: expect 21,265 objects, unchanged

The probe objects (about 6 MB) can't be deleted afterwards without the break-glass procedure. They stay as tagged evidence, or get removed during an optional recovery drill.

## 7. Result

**Approvals:** full policy (statements 1+2+3), approved by the user. The v2 revision of statement 2 was approved separately.

| Time (UTC) | Event |
|---|---|
| 19:50:15 | v1 applied. Live tests 1–7 PASS, but test 8 **found a conflict**: `CreateMultipartUpload` is authorized as `s3:PutObject` and can't carry `If-None-Match`, so v1 blocked **all** multipart ingestion. Pre-apply simulation can't model this. |
| 19:51:34 | **v2 applied** with user approval. Statement 2 gains `"Bool": {"s3:ObjectCreationOperation": "true"}`, so the If-None-Match requirement applies only to object-creating calls (PutObject, CopyObject, CompleteMultipartUpload). v1 is kept as `bronze_bucket_policy.full.v1_superseded.json`. |

**Live verification of v2** (`scripts/verify_bronze_protection.py` plus extra negative tests; evidence in `reports/phase3_bronze_protection_tests.json`):

| # | Test (disposable probes under `raw/_protection_tests/`) | Expected | Result |
|---|---|---|---|
| 1 | New object with If-None-Match (ingestion) | OK | ✅ OK |
| 2 | Overwrite without If-None-Match | AccessDenied | ✅ |
| 3 | Overwrite with If-None-Match | PreconditionFailed | ✅ |
| 4–6 | DeleteObject / DeleteObjectVersion / DeleteObjects | AccessDenied | ✅ ✅ ✅ |
| 7 | GetObject, bytes intact | OK | ✅ |
| 8–9 | Multipart ingest via `multipart_put_if_absent` + full-object CRC64NVME | OK | ✅ ✅ |
| 10–11 | Multipart repeat on existing key refused and aborted; no dangling uploads | 412 / 0 | ✅ ✅ |
| 12–13 | PutBucketVersioning / PutLifecycleConfiguration | AccessDenied | ✅ ✅ |
| 14–15 | HEAD real lab file, List raw/ | OK | ✅ ✅ |
| 16 | Multipart **overwrite** completed without If-None-Match | AccessDenied | ✅ |
| 17 | Multipart **new key** completed without If-None-Match | AccessDenied | ✅ |
| 18 | CopyObject onto existing key without If-None-Match | AccessDenied | ✅ |
| 19 | No dangling multipart uploads | 0 | ✅ |

- **Databricks:** Bronze read through the UC volume PASS; write and delete through UC refused (`reports/phase3_access_model_tests.json`).
- **Lab data unchanged:** `raw/ftir_samples/` still has 21,265 objects, 139,944,980,422 bytes, 0 noncurrent versions, 0 delete markers. This matches the Phase 2 baseline.
- **Probe objects left in place** (undeletable by design, about 6.3 MB): `raw/_protection_tests/20261109T195045Z/probe.txt`, `raw/_protection_tests/20261109T195140Z/{probe.txt, multipart_probe.bin}`.
- **Code change:** `scripts/migrate_drive_to_s3.py` now uploads files over 5 GiB through `multipart_put_if_absent()`, a manual multipart upload with If-None-Match plus full-object CRC64NVME, because boto3's TransferManager can't send the header.

**Remaining recommendations (separate approval):** Object Lock (Governance) for Bronze; a CloudTrail trail with S3 data events; account-level Block Public Access; deactivating the long-lived access key on `Shruthi`. (Removing `AdministratorAccess` is ruled out by the account owner and is not recommended.)
