---
name: cloud-security-and-cost
description: Security and cost guardrails for the FTIR platform across AWS, Databricks and Google - least-privilege IAM, credential protection, S3 bucket security, Unity Catalog governance, and cost controls. Use before any change to IAM, bucket policy, sharing or compute, and when reviewing spend.
---

# Cloud Security & Cost

## Credential protection (hard rules)
- Only short-lived interactive credentials: `aws login`, Databricks OAuth U2M, Google OAuth desktop flow.
- Never ask for, print, log or commit secrets. `.env` holds profile **names** only. Secrets live in `~/.aws`, `~/.databrickscfg`, `~/.databricks/token-cache.json` and `config/secrets/`, all outside Git or git-ignored.
- Before any commit, run `git status` and `git check-ignore -v .env config/secrets/*`, then grep the diff for `AKIA|ASIA|dapi|-----BEGIN|client_secret`.
- Never create IAM users, access keys or long-lived PATs. Never weaken Block Public Access.

## Least-privilege IAM (additive only)
**Never remove or detach `AdministratorAccess` from Shruthi, Gavin or Justin (standing user rule).** Least privilege is applied additively: scoped roles for automation and resource policies. Scoped pipeline policy for automation identities:
- `s3:ListBucket`, `s3:GetBucketLocation` on the 4 `qsd-ftir-*` buckets
- `s3:GetObject*`, `s3:PutObject` on `qsd-ftir-bronze/*` (no `DeleteObject`), and RW on silver/gold/scripts
- Plus `sts:GetCallerIdentity`. The Databricks UC role gets its own trust policy with an `sts:ExternalId` condition (see global `aws-iam` skill).
- Bronze bucket policy: deny `s3:DeleteObject*` except for the admin, deny non-TLS (`aws:SecureTransport=false`), and optionally deny unencrypted puts.

## Audit (live since 2026-11-10)
- CloudTrail `ftir-audit-trail`: multi-region, log-file validation, all management events, S3 data events for Bronze (read/write/delete) and Silver (write/delete). Logs go to `qsd-ftir-audit-logs-877955776261` (private, SSE-S3, versioned, TLS-only, log deletion denied).
- For this account, CloudTrail rejects an `aws:SourceArn` condition on the log-bucket policy, both at CreateTrail/UpdateTrail and at delivery time (LatestDeliveryError=AccessDenied). Use `aws:SourceAccount=877955776261`. Validate any policy change with `aws cloudtrail update-trail --name ftir-audit-trail --s3-bucket-name <bucket>` and then check `get-trail-status` for `LatestDeliveryError`.

## S3 baseline (verified on all 4 buckets)
Block Public Access all-on, SSE-S3, versioning on. Still to do: consider Object Lock (governance) on Bronze, lifecycle rules for noncurrent versions (transition or expire after N days), and server access logs or CloudTrail data events for audit.

## Databricks governance
- Use Unity Catalog grants on schemas, not workspace ACLs. Bronze is read-only for analysts. Only the pipeline identity writes.
- Never put credentials in notebooks. Use UC storage credentials or secret scopes.
- Tag tables with `data_classification` and `source`.

## Cost controls
- Serverless warehouse auto-stop of 10 min or less. No always-on clusters. Never start compute without approval.
- AWS Budgets: suggest a monthly budget with alerts at 50/80/100% (needs approval).
- S3: lifecycle noncurrent versions. Avoid repeated full re-downloads. Cross-region (us-east-1 S3 to us-east-2 Databricks) costs about $0.02/GB.
- Use `aws-billing-and-cost-management` for Cost Explorer queries.
