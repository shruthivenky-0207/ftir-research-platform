# Phase 4E: Cost Assessment and Full-Backfill Projection

**Spent in Phase 4 (measured):**
- **Databricks compute: none.** `test_20b` verified there were 0 job runs after the Phase 4 start (07:30:50 UTC).
- **AWS:** S3 GETs plus internet egress for the local profile (absorbance column only, about 9.5 GB) and the pilot extract (36 tiles × all channels). At about $0.09/GB that's roughly **$1**, an estimate, not billed figures.
- No new infrastructure was created.

## Measured basis

| Quantity | Measured |
|---|---|
| Throughput (`C_asls_l2`, 1 process) | 1,775 spectra/s (83% in AsLS) |
| Rubber-band variant | 828 spectra/s (Level 2) |
| Peak RSS | 2.63 GB per process at 4,096-spectrum chunks |
| Gold storage per processed spectrum | ~3.6 KB (`gold_preprocessed_spectra`) + ~122 B (`gold_spectrum_qc`) |
| Spectra to process (full Silver) | 3,056,302 processable (ELIGIBLE + WARNING), 338 accounted as exceptions |

## Projection for the full backfill (EXTRAPOLATED, not measured at full scale)

| Item | Estimate |
|---|---|
| CPU time | 3,056,302 / 1,775 ≈ **29 core-minutes** (AsLS). Rubber-band ≈ 62 core-minutes. |
| Wall time with 8 parallel workers | ~4–6 min of compute, plus reading ~9.5 GB of Silver absorbance |
| Gold size per configuration | ~3.06M × 3.6 KB ≈ **11 GB** arrays + 0.37 GB QC. Each additional variant adds ~11 GB. |
| Delta files | ~9 files per 36.8k spectra locally; at full scale, target 128–512 MB files (OPTIMIZE / auto-compaction) |

## Execution options (each needs explicit approval before running)

| Option | Compute | Data movement | Infrastructure | Cost estimate |
|---|---|---|---|---|
| **1. Local Mac** (no approval needed for compute) | free | ~9.5 GB S3 egress (~$0.9). Gold stays local, not shared or in Unity Catalog. | none | ~$1 |
| **2. Temporary EC2** in us-east-1 (Phase 2 pattern, Free-Tier `m7i-flex.large`) | ~15–30 min on 2 vCPU | in-region S3 reads are free; writes Gold Delta to `s3://qsd-ftir-gold/` | temporary IAM role + instance (as in Phase 2) | ≈ $0–0.10 plus S3 storage ~$0.26/month per config |
| **3. Databricks serverless job** (writes UC tables) | ~5–15 min | cross-region us-east-1 → us-east-2, ~9.5 GB × $0.02 ≈ $0.19 | **new**: UC credential and location for `qsd-ftir-gold` (IAM role like Silver), schema `workspace.ftir_gold` | DBU price **not verified** for this account. At typical list prices (~$0.35–0.70/DBU) expect **~$1–5**. Billing status still unconfirmed. |

**Recommendation:** run the full backfill **only after** the laboratory answers the questions in `phase4_scientific_validation.md` §D, because the preprocessing defaults are scientifically consequential. Use **Option 3** if Gold must be queryable in Databricks, otherwise Option 2. Run **one** approved configuration; avoid backfilling every variant (about 11 GB each).

**Stopping a run:**
- Local / EC2: kill the process. The run stays `RUNNING` / `FAILED` and never appears as `COMMITTED`.
- Databricks: `databricks jobs cancel-run <id>`, with a job `timeout_seconds` cap. A resume never duplicates rows.
