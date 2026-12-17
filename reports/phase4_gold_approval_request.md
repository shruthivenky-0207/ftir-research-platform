# Phase 4 Gold: Two Separate Approval Requests

Approval A and Approval B are **independent**. Granting A doesn't authorize B.

**Status (2026-11-10):** the user instructed "do the rest". Approval A is **prepared and ready to run** as `config/databricks_gold_integration/create_gold.sh` (IAM policy validated: 0 Access Analyzer findings; Gold read/write allowed, Silver/Bronze denied). Claude Code's permission policy blocked Claude from creating it, so **the user runs the script**. Approval B remains **BLOCKED** on lab decisions.

## Approval A: Create Gold tables (metadata plus storage access; no processing)

| Item | Proposal |
|---|---|
| Catalog / schema | `workspace.ftir_gold` (follows the existing `workspace.ftir_bronze` / `ftir_silver` convention; workspace `dbc-cf3e3b85-f118`, metastore `metastore_aws_us_east_2`) |
| Storage | `s3://qsd-ftir-gold/delta/` (existing bucket, us-east-1, versioned, SSE-S3, Block Public Access on). Schema `MANAGED LOCATION`. |
| New IAM role | `databricks-uc-ftir-gold-rw`: List/Get/Put/Delete on `qsd-ftir-gold/*` only. Trusts the UC master role with ExternalId, the same pattern as the Silver role. **No Bronze or Silver permissions.** |
| New UC objects | storage credential `ftir_gold_rw`; external location `ftir_gold` (`s3://qsd-ftir-gold/`) |
| Tables (DDL from `src/ftir_platform/gold/store.py::SCHEMAS`) | `gold_spectrum_qc` (key spectrum_id + qc_version), `gold_preprocessed_spectra` (spectrum_id + config_id), `gold_processing_exceptions` (spectrum_id + config_id + stage), `gold_processing_runs` (run_id) |
| Access | Owner `shruthivenkataraman07@gmail.com`. Silver remains read-only to Gold jobs (existing `ftir_silver_rw` isn't used for reads by Gold; the Silver path is read via its table). |
| Lineage | Every row carries spectrum_id → source_sha256 / bronze_path / pixel → Silver versions → Drive id and S3 version |
| Non-destructive | Inserts only (MERGE insert-if-absent); new configs are new rows; no writes to Bronze or Silver |
| Storage footprint (measured per spectrum, extrapolated) | ~11 GB per preprocessing configuration + ~0.37 GB QC |
| Cost | S3 about $0.25 per month per configuration at Standard rates. UC objects have no cost. |
| Rollback | Drop the tables and schema; delete the external location, credential and IAM role (as in the Silver rollback in `phase3_processing_readiness.md`) |

## Approval B: Full Gold processing run. **BLOCKED**

| Item | Value |
|---|---|
| Input | Silver `spectra@v5`: **3,056,640 spectra; 3,056,302 processable** (2,820,041 ELIGIBLE + 236,261 WARNING), 338 recorded as exceptions (measured) |
| Stages | QC screening → baseline → (no smoothing) → normalization → Gold MERGE → run commit |
| Configuration | **Not selected.** Depends on lab Q1 (baseline), Q2 (mask), Q3 (threshold), Q5 (background) |
| Compute | Serverless job (STANDARD), or the temporary EC2 / local options in `phase4_cost_assessment.md` |
| Runtime (extrapolated) | ~29 core-minutes of AsLS processing (rubber-band ~62), measured at 1,775 spectra/s per process |
| Cost | **Billing VERIFIED** (system.billing, 2026-11-10). Premium workspace (not Free Edition). List rates: jobs serverless **$0.35/DBU**, SQL serverless **$0.70/DBU**, public connectivity data processed **$0.045/GB**, inter-region egress **$0.02/GB**. Phase 2–4 spend 2026-11-08 to 11-10: **$26.02** list, of which networking is $13.20 (357 GB on Nov 9 from the Phase 3 pipeline). **Estimate for B (extrapolated):** ~21 GB through networking (9.5 GB Silver absorbance read + ~11 GB Gold write), about $0.95 + $0.42; compute ~1–3 DBU ($0.35–1.05); predictive optimization ~$0.5–1.5. **Total ~$2–5.** |
| Proposed spending cap | **$10** list (about 2× the estimate), enforced by one job with `timeout_seconds` 3600 and a post-run `system.billing.usage` check |
| Scientific prerequisites | Lab answers to Q1–Q5; Q7 for Phase 5 |
| Validation gates | `scripts/gold_validate.py` checks (accounting, keys, lineage, finiteness, Silver unchanged) plus the clear-peak loss rate ≤ 2% on a stratified sample |
| Completion check | A `gold_processing_runs` row with status COMMITTED and n_input = 3,056,640 = processed + exceptions |
| Recovery | Resume is idempotent (tested: a crash then resume gives bitwise-identical output); `databricks jobs cancel-run` |

**Why B is blocked:** (1) the scientific configuration hasn't been approved by the lab (Q1–Q5); (2) Approval A hasn't been executed. Billing is now verified.

**Billing was verified (2026-11-10) with** (plus a join to `system.billing.list_prices` for USD):
```sql
SELECT usage_date, sku_name, SUM(usage_quantity) AS dbu
FROM system.billing.usage WHERE usage_date >= '2026-11-08' GROUP BY 1, 2 ORDER BY 1;
```
Alternatively, check the account console's Usage page.
