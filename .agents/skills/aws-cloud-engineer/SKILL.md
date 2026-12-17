---
name: aws-cloud-engineer
description: AWS engineering for the FTIR platform - aws login auth on profile ftir-research, IAM permission checks, AWS CLI and boto3 usage, S3 Bronze/Silver/Gold/Scripts storage and transfers, cloud security and cost. Use for any task that touches AWS from this repo, including S3 uploads, bucket inspection, credential errors, or boto3 code.
---

# AWS Cloud Engineer (FTIR platform)

## Account facts (verified 2026-11-09)
- Account `877955776261`, IAM user `Shruthi`, region `us-east-1`
- CLI profile: `ftir-research`. Auth method: **`aws login`** (console sign-in, short-term auto-rotating creds, up to 12 h). There are no access keys and no IAM Identity Center.
- Buckets (all us-east-1, Block Public Access on, SSE-S3 (AES256), versioning on):
  `qsd-ftir-bronze`, `qsd-ftir-silver`, `qsd-ftir-gold`, `qsd-ftir-scripts`
- Also present: `tamu-microplastics-raw-877955776261` (legacy/raw; don't write to it unless asked)

## Authentication
- Expired session -> ask the user, then run `aws login --profile ftir-research` (see global skill `signing-in-to-aws`). Use `--remote` if the browser won't open.
- Verify: `aws sts get-caller-identity --profile ftir-research`.
- zsh does NOT word-split `$VAR`. Use `export AWS_PROFILE=ftir-research` rather than `P="--profile x"; aws ... $P`.
- boto3 needs `botocore[crt]` to read `aws login` creds (already in requirements.txt).
- Never create IAM users, access keys or roles without explicit approval. Never write credentials into the repo, chat or `.env`.

## Python
Always go through `src/ftir_platform/clients.py` (`aws_session()`, `s3_client()`). It uses the profile from `.env` and adaptive retries. Follow the global skill `aws-sdk-python-usage` for boto3 patterns: `ClientError` handling, paginators, `TransferConfig`.

## S3 conventions
- Bronze = immutable original bytes. Never overwrite: check `head_object` first, and versioning backs this up.
- Key layout: `s3://qsd-ftir-bronze/source=<system>/batch=<YYYYMMDD>/<original relative path>`, plus `_manifests/<batch>.jsonl`.
- On upload, set `ChecksumAlgorithm='SHA256'` and put the source sha256, source id and source path in object metadata (`x-amz-meta-*`). Metadata values must be ASCII; URL-encode them otherwise.
- Use `boto3.s3.transfer.TransferConfig(multipart_threshold=64MB)` for large files.
- Before writing, check the target with `head_object` / `list_objects_v2`. Bulk deletes need explicit user approval.

## Bronze bucket policy (live)
- `raw/*`: Delete/DeleteVersion denied for all; object-creating PUT/Copy/CompleteMultipartUpload denied unless `If-None-Match: *`
  (condition `s3:ObjectCreationOperation=true`); PutBucketVersioning/PutLifecycleConfiguration denied.
- Multipart >5 GiB must use `multipart_put_if_absent()` (boto3 TransferManager cannot send If-None-Match).
- `simulate-principal-policy --resource-policy` does NOT model multipart sub-operations - always live-test with disposable keys.

## Permission checks (read-only)
`aws iam list-attached-user-policies --user-name Shruthi`, and `aws iam simulate-principal-policy` for specific actions. The user currently has `AdministratorAccess`. Recommend a scoped policy (see `cloud-security-and-cost`) but don't change IAM unilaterally.

## Cost
- us-east-1 S3 Standard storage is cheap at lab scale. Cross-region transfer to the Databricks metastore region (us-east-2) costs about $0.02/GB. Keep bulk compute reads in mind.
- Use `aws-billing-and-cost-management` for spend questions.
