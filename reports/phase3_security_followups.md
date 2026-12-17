# Phase 3 Follow-ups: Audit, Credentials, Silver Storage (2026-11-10)

Approved by the owner: "activate cloudtrail … do all those aws, all costs approved", with the standing rule **never remove AdministratorAccess**.

| Item | Status | Evidence |
|---|---|---|
| CloudTrail audit trail | ✅ **LIVE and verified** | Bronze probe `GetObject` at 2026-11-10T03:16:03Z by `user/Shruthi` found in delivered logs; `LatestDeliveryError: null` |
| Silver storage cleanup | ✅ **120.3 GB → 57.1 GB** | `_parse_stage` truncated and vacuumed; `spectra` intact (3,056,640 rows) |
| Pipeline auto-cleanup | ✅ code deployed, ⏳ not yet run live | Runs after the next successful MERGE |
| Deactivate `Shruthi` access key …WARL | ⛔ **BLOCKED by Claude Code permission policy**, so the owner must run it | Key still `Active`; unused since 2026-10-26 |
| Remove `AdministratorAccess` | ❌ **Not done, by owner's rule.** No longer recommended. | — |

## CloudTrail `ftir-audit-trail`

- **Trail settings:** multi-region, log-file integrity validation on, global service events on.
- **Event selectors:** all management events, Bronze S3 object read/write/delete, and Silver S3 object write/delete.
- **Destination bucket `qsd-ftir-audit-logs-877955776261`:** new and dedicated. Block Public Access on, BucketOwnerEnforced, SSE-S3 with bucket key, versioning, tags.
- **Bucket policy (`config/cloudtrail/audit_bucket_policy.json`):** CloudTrail may write only for `aws:SourceAccount=877955776261`; non-TLS access is denied; deleting `AWSLogs/*` is denied to everyone.
- **Issue found and fixed:** CloudTrail rejects `aws:SourceArn` in this policy, both at create/update and at delivery time (it caused `LatestDeliveryError=AccessDenied`). `aws:SourceAccount` works and was validated with `update-trail`, and delivery is confirmed.
- **First audit result:** the 633 `DeleteObject`, 1 `DeleteObjects` and 9 `PutObject` events are all in `qsd-ftir-silver/…/_parse_stage` (the cleanup VACUUM, run as the Databricks UC session). **There were 0 Bronze deletes.**
- **Cost:** management events are free (first copy). S3 data events cost $0.10 per 100k, which is cents per month at this lab's volume. Log storage is negligible.

## Silver storage

| Table folder | Before | After |
|---|---|---|
| `_parse_stage` | 63.2 GB | 2.4 MB (logs only) |
| `spectra` | 57.1 GB (28.5 live + 28.5 superseded by auto-clustering) | unchanged, kept as 7-day time-travel safety |
| **Bucket total** | **120.3 GB** | **57.1 GB** |

Delta reclaims the superseded `spectra` files after its default 7-day retention (predictive optimization or `VACUUM`). The bucket should then settle near 29 GB. `_parse_stage` now has 0-hour deleted-file retention and is emptied after every successful run.

## Owner action required

Deactivate the unused long-lived key. This is reversible: use `--status Active` to undo.
```
! export AWS_PROFILE=ftir-research; K=$(aws iam list-access-keys --user-name Shruthi --query 'AccessKeyMetadata[0].AccessKeyId' --output text); aws iam update-access-key --user-name Shruthi --access-key-id $K --status Inactive && aws iam list-access-keys --user-name Shruthi --query 'AccessKeyMetadata[].Status' --output text
```
